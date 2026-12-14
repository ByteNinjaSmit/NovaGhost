import hmac
import hashlib
import json
import logging
import os
import time
from pathlib import Path

from helpers.crypto import get_or_create_local_hmac_key

logger = logging.getLogger("Security")

# Allow modest NTP clock adjustments without false-triggering Safe Mode.
MAX_CLOCK_DRIFT_SECONDS = 120


class SecurityManager:
    def __init__(self, data_dir: Path, max_drift_seconds: int = MAX_CLOCK_DRIFT_SECONDS):
        self.data_dir = data_dir
        self.max_drift_seconds = max(0, int(max_drift_seconds))
        self.integrity_file = data_dir / "sec.dat"
        self.config_file = data_dir / "settings.json"

    def _sign_timestamp(self, ts: int) -> str:
        key = get_or_create_local_hmac_key(self.data_dir)
        return hmac.new(key, f"last_run:{ts}".encode("utf-8"), hashlib.sha256).hexdigest()

    def check_clock_rollback(self) -> bool:
        current_time = int(time.time())
        if not self.integrity_file.exists():
            self.save_security_metadata(current_time)
            return False
        try:
            with open(self.integrity_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                return True
            last_run = int(data.get("last_run", 0))
            token = str(data.get("token", ""))
        except Exception:
            return True

        had_hmac_key = (self.data_dir / ".sec.key").exists()
        expected = self._sign_timestamp(last_run)
        if not token or not hmac.compare_digest(token, expected):
            legacy = hashlib.sha256(str(last_run).encode("utf-8")).hexdigest()
            if not had_hmac_key and token and hmac.compare_digest(token, legacy):
                logger.info("Upgrading legacy sec.dat token to HMAC-SHA256.")
            else:
                logger.warning("Security metadata integrity mismatch in sec.dat")
                return True

        if current_time + self.max_drift_seconds < last_run:
            return True

        self.save_security_metadata(max(current_time, last_run))
        return False

    def save_security_metadata(self, current_time: int):
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            payload = {
                "last_run": int(current_time),
                "token": self._sign_timestamp(int(current_time)),
            }
            tmp = self.data_dir / "sec.dat.tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=4)
            os.replace(tmp, self.integrity_file)
        except Exception as e:
            logger.error(f"Failed to save security metadata: {e}")

    def verify_config_integrity(self) -> bool:
        if not self.config_file.exists():
            return True
        try:
            with open(self.config_file, "r", encoding="utf-8-sig") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                return False
            if "API_KEYS" in data:
                keys = data["API_KEYS"]
                if not isinstance(keys, dict) or not all(
                    isinstance(k, str) and isinstance(v, str) for k, v in keys.items()
                ):
                    return False
            for num_key in ("TRIPLE_TAP_WINDOW", "RESPONSE_DURATION", "CODE_OVERLAY_OPACITY"):
                if num_key in data and not isinstance(data[num_key], (int, float)):
                    return False
            return True
        except (json.JSONDecodeError, OSError):
            return False
