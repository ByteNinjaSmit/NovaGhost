import base64
import ctypes
import hashlib
import hmac
import logging
import os
import sys
from ctypes import wintypes
from pathlib import Path

logger = logging.getLogger(__name__)

_DPAPI_PREFIX = "dpapi:"
_IS_WIN32 = sys.platform == "win32"


if _IS_WIN32:
    class _DATA_BLOB(ctypes.Structure):
        _fields_ = [
            ("cbData", wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
        ]


def _dpapi_protect(raw_bytes: bytes) -> bytes:
    if not _IS_WIN32 or not raw_bytes:
        return raw_bytes
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    buf = ctypes.create_string_buffer(raw_bytes)
    in_blob = _DATA_BLOB(len(raw_bytes), ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte)))
    out_blob = _DATA_BLOB()
    # CRYPTPROTECT_UI_FORBIDDEN = 0x1
    if not crypt32.CryptProtectData(
        ctypes.byref(in_blob), None, None, None, None, 0x1, ctypes.byref(out_blob)
    ):
        raise OSError("CryptProtectData failed")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _dpapi_unprotect(cipher_bytes: bytes) -> bytes:
    if not _IS_WIN32 or not cipher_bytes:
        return cipher_bytes
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    buf = ctypes.create_string_buffer(cipher_bytes)
    in_blob = _DATA_BLOB(len(cipher_bytes), ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte)))
    out_blob = _DATA_BLOB()
    if not crypt32.CryptUnprotectData(
        ctypes.byref(in_blob), None, None, None, None, 0x1, ctypes.byref(out_blob)
    ):
        raise OSError("CryptUnprotectData failed")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def protect_secret(plaintext: str) -> str:
    """Encrypts a secret string via Windows DPAPI ('dpapi:<b64>'); leaves empty/'local' as-is."""
    if not plaintext or plaintext == "local":
        return plaintext
    if plaintext.startswith(_DPAPI_PREFIX):
        return plaintext
    if not _IS_WIN32:
        return plaintext
    try:
        protected = _dpapi_protect(plaintext.encode("utf-8"))
        return _DPAPI_PREFIX + base64.b64encode(protected).decode("ascii")
    except Exception as e:
        logger.warning(f"DPAPI protect failed; keeping existing value: {e}")
        return plaintext


def unprotect_secret(stored: str) -> str:
    """Decrypts a 'dpapi:<b64>' value via Windows DPAPI; passes legacy plaintext through."""
    if not stored or stored == "local":
        return stored
    if not stored.startswith(_DPAPI_PREFIX):
        return stored
    if not _IS_WIN32:
        return ""
    try:
        raw = base64.b64decode(stored[len(_DPAPI_PREFIX):].encode("ascii"))
        return _dpapi_unprotect(raw).decode("utf-8")
    except Exception as e:
        logger.warning(f"DPAPI unprotect failed (key cleared): {e}")
        return ""


def is_protected_secret(value: str) -> bool:
    return isinstance(value, str) and value.startswith(_DPAPI_PREFIX)


def get_or_create_local_hmac_key(data_dir: Path) -> bytes:
    """Returns a 32-byte per-user HMAC key persisted via DPAPI in data_dir/.sec.key."""
    key_file = data_dir / ".sec.key"
    try:
        if key_file.exists():
            stored = key_file.read_text(encoding="utf-8").strip()
            plain = unprotect_secret(stored)
            if plain:
                return bytes.fromhex(plain)
    except Exception:
        pass

    raw_hex = os.urandom(32).hex()
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        tmp = data_dir / ".sec.key.tmp"
        tmp.write_text(protect_secret(raw_hex), encoding="utf-8")
        os.replace(tmp, key_file)
    except Exception as e:
        logger.debug(f"Could not persist local HMAC key: {e}")
    return bytes.fromhex(raw_hex)


class CryptoHelper:
    def __init__(self, salt: str = "portal_core_default"):
        self.salt = salt

    def generate_digest(self, data: str) -> str:
        h = hashlib.sha512(self.salt.encode())
        h.update(data.encode())
        return h.hexdigest()

    def compare_digest(self, data: str, digest: str) -> bool:
        return hmac.compare_digest(self.generate_digest(data), digest)


class PayloadSigner:
    def __init__(self, key: str):
        self.key = key

    def sign(self, payload: dict) -> str:
        data = str(sorted(payload.items())).encode("utf-8")
        return hmac.new(self.key.encode("utf-8"), data, hashlib.sha256).hexdigest()

    def verify(self, payload: dict, signature: str) -> bool:
        return hmac.compare_digest(self.sign(payload), signature)
