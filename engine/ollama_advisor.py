"""Hardware-aware offline Ollama model recommender for NovaGhost."""

from __future__ import annotations

import ctypes
import os
import platform
import shutil
import subprocess
from dataclasses import dataclass
from typing import Any, Dict, List, Optional


@dataclass
class HardwareProfile:
    cpu_name: str
    cpu_threads: int
    ram_gb: float
    gpu_name: str
    vram_gb: float


@dataclass
class OfflineModelSpec:
    model: str
    role: str          # "vision" | "dsa_coder" | "reasoning"
    size_gb: float
    min_vram_gb: float
    min_ram_gb: float
    summary: str


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def _detect_ram_gb() -> float:
    if os.name == "nt":
        try:
            mem = _MEMORYSTATUSEX()
            mem.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):
                return round(mem.ullTotalPhys / (1024 ** 3), 2)
        except Exception:
            pass
    try:
        pages = os.sysconf("SC_PHYS_PAGES")
        page_size = os.sysconf("SC_PAGE_SIZE")
        return round((pages * page_size) / (1024 ** 3), 2)
    except Exception:
        return 0.0


def _detect_cpu_name() -> str:
    if os.name == "nt":
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
            ) as key:
                val, _ = winreg.QueryValueEx(key, "ProcessorNameString")
                if val:
                    return str(val).strip()
        except Exception:
            pass
    return platform.processor() or "Unknown CPU"


def _detect_nvidia_gpu() -> tuple[str, float]:
    nvsmi = shutil.which("nvidia-smi")
    if not nvsmi:
        return ("Integrated / No NVIDIA GPU", 0.0)
    try:
        creationflags = 0x08000000 if os.name == "nt" else 0
        proc = subprocess.run(
            [nvsmi, "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=3,
            creationflags=creationflags,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            best_name = ""
            best_vram = 0.0
            for line in proc.stdout.strip().splitlines():
                parts = [p.strip() for p in line.split(",")]
                if len(parts) >= 2:
                    try:
                        vram = round(float(parts[1]) / 1024.0, 2)
                    except ValueError:
                        vram = 0.0
                    if vram >= best_vram:
                        best_name, best_vram = parts[0], vram
            if best_name:
                return (best_name, best_vram)
    except Exception:
        pass
    return ("GPU detection unavailable", 0.0)


def detect_hardware() -> HardwareProfile:
    gpu_name, vram_gb = _detect_nvidia_gpu()
    return HardwareProfile(
        cpu_name=_detect_cpu_name(),
        cpu_threads=os.cpu_count() or 1,
        ram_gb=_detect_ram_gb(),
        gpu_name=gpu_name,
        vram_gb=vram_gb,
    )


def recommend_ollama_models(hw: Optional[HardwareProfile] = None) -> Dict[str, Any]:
    """Selects optimal offline Ollama models tailored to detected GPU VRAM and RAM."""
    hw = hw or detect_hardware()
    vram = hw.vram_gb
    ram = hw.ram_gb

    recommended: List[OfflineModelSpec] = []
    if vram >= 11.5:
        recommended = [
            OfflineModelSpec("qwen3-vl:8b", "vision", 6.2, 7.0, 16.0, "Peak VLM accuracy (MCQ + diagrams + visual DSA)"),
            OfflineModelSpec("qwen2.5-coder:14b", "dsa_coder", 9.0, 10.5, 16.0, "Highest DSA accuracy via OCR + KB (100% GPU)"),
            OfflineModelSpec("qwen2.5vl:7b", "vision", 6.0, 7.0, 16.0, "Fast non-thinking JSON vision fallback"),
            OfflineModelSpec("gemma3:12b", "vision", 8.1, 9.5, 16.0, "Multimodal math/verbal alternative"),
        ]
        best_vision = "qwen3-vl:8b"
        best_dsa = "qwen2.5-coder:14b"
    elif vram >= 7.5:
        recommended = [
            OfflineModelSpec("qwen3-vl:8b", "vision", 6.2, 7.5, 16.0, "Best all-round VLM for 8 GB VRAM (MCQ + charts + DSA)"),
            OfflineModelSpec("qwen2.5vl:7b", "vision", 6.0, 7.2, 16.0, "Fast deterministic JSON VLM (100% 8 GB VRAM)"),
            OfflineModelSpec("qwen3-vl:4b", "vision", 3.3, 4.5, 8.0, "Ultra-fast VLM with generous KV-cache headroom"),
            OfflineModelSpec("qwen2.5-coder:7b", "dsa_coder", 4.7, 6.0, 16.0, "Fastest pure DSA coder (100% 8 GB VRAM via OCR)"),
            *(
                [OfflineModelSpec("qwen2.5-coder:14b", "dsa_coder", 9.0, 7.5, 24.0, "Max DSA accuracy (hybrid 80% GPU + 32 GB RAM)")]
                if ram >= 24.0 else []
            ),
            OfflineModelSpec("deepseek-r1:8b", "reasoning", 5.2, 6.5, 16.0, "Deep step-by-step math/logic reasoning (100% VRAM)"),
        ]
        best_vision = "qwen3-vl:8b"
        best_dsa = "qwen2.5-coder:14b" if ram >= 24.0 else "qwen2.5-coder:7b"
    elif vram >= 3.8:
        recommended = [
            OfflineModelSpec("qwen3-vl:4b", "vision", 3.3, 4.0, 8.0, "Best compact VLM for 4-6 GB VRAM"),
            OfflineModelSpec("qwen2.5vl:3b", "vision", 3.2, 4.0, 8.0, "Fast non-thinking OCR/MCQ vision model"),
            OfflineModelSpec(
                "qwen2.5-coder:7b" if ram >= 16.0 else "qwen2.5-coder:3b",
                "dsa_coder",
                4.7 if ram >= 16.0 else 1.9,
                3.8,
                8.0,
                "Dedicated DSA coder via OCR + LeetCode KB",
            ),
        ]
        best_vision = "qwen3-vl:4b"
        best_dsa = "qwen2.5-coder:7b" if ram >= 16.0 else "qwen2.5-coder:3b"
    else:
        recommended = [
            OfflineModelSpec("qwen3-vl:4b" if ram >= 16.0 else "qwen3-vl:2b", "vision", 3.3 if ram >= 16.0 else 1.9, 0.0, 8.0, "Best CPU-safe VLM"),
            OfflineModelSpec("qwen2.5-coder:7b" if ram >= 16.0 else "qwen2.5-coder:3b", "dsa_coder", 4.7 if ram >= 16.0 else 1.9, 0.0, 8.0, "Best CPU-safe DSA coder via OCR"),
        ]
        best_vision = recommended[0].model
        best_dsa = recommended[1].model

    return {
        "hardware": hw,
        "best_vision": best_vision,
        "best_dsa_coder": best_dsa,
        "recommended": recommended,
    }


def format_hardware_summary(hw: Optional[HardwareProfile] = None) -> str:
    hw = hw or detect_hardware()
    vram_str = f"{hw.vram_gb:.1f} GB VRAM" if hw.vram_gb > 0 else "No CUDA VRAM"
    return f"{hw.gpu_name} ({vram_str}) | {hw.ram_gb:.1f} GB RAM | {hw.cpu_threads}T CPU"
