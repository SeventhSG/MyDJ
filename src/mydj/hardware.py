"""What this PC has, and how much of it the engine may use right now.

One rule: while a set is playing, extra work stays on about half the cores so the music never
stutters; while nothing plays, it may use nearly all of them. A PC with little memory gets fewer
things side by side. Light to import: the engine process does.
"""

from __future__ import annotations

import ctypes
import os
import platform
import subprocess
from functools import lru_cache

LOW_RAM_GB = 8.5          # an "8 GB" laptop reports 7.4 to 8 GB

_playing = False


def set_playing(on: bool) -> None:
    global _playing
    _playing = bool(on)


def playing() -> bool:
    return _playing


def logical() -> int:
    return os.cpu_count() or 4


def _windows_cores() -> list[int]:
    """One entry per physical core: its efficiency class (higher is faster; hybrid CPUs differ)."""
    k = ctypes.windll.kernel32
    size = ctypes.c_ulong(0)
    k.GetLogicalProcessorInformationEx(0, None, ctypes.byref(size))      # 0 = processor cores
    buf = (ctypes.c_ubyte * size.value)()
    if not k.GetLogicalProcessorInformationEx(0, buf, ctypes.byref(size)):
        return []
    out, at = [], 0
    while at < size.value:
        step = int.from_bytes(bytes(buf[at + 4:at + 8]), "little")
        if step <= 0:
            break
        out.append(buf[at + 9])
        at += step
    return out


def _sysctl(name: str) -> int:
    try:
        return int(subprocess.run(["sysctl", "-n", name], capture_output=True, text=True, timeout=5).stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0


@lru_cache(maxsize=1)
def cores() -> tuple[int, int]:
    """(fast cores, efficient cores), physical. All cores are "fast" on a CPU that is not hybrid."""
    fast = slow = 0
    try:
        if os.name == "nt":
            classes = _windows_cores()
            fast = sum(c == max(classes) for c in classes) if classes else 0
            slow = len(classes) - fast
        elif platform.system() == "Darwin":
            fast = _sysctl("hw.perflevel0.physicalcpu") or _sysctl("hw.physicalcpu")
            slow = _sysctl("hw.perflevel1.physicalcpu")
        else:
            seen, phys = set(), None
            with open("/proc/cpuinfo", encoding="utf-8") as f:
                for line in f:
                    key, _, value = line.partition(":")
                    if key.strip() == "physical id":
                        phys = value.strip()
                    elif key.strip() == "core id":
                        seen.add((phys, value.strip()))
            fast = len(seen)
    except Exception:  # noqa: BLE001 - a guess below is good enough
        fast = slow = 0
    if fast <= 0:
        fast, slow = max(1, logical() // 2), 0
    return fast, slow


def usable_cores() -> int:
    """Physical cores' worth of computing: an efficient core counts for half."""
    fast, slow = cores()
    return max(1, fast + slow // 2)


class _MemoryStatus(ctypes.Structure):
    _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                ("available", ctypes.c_ulonglong), ("rest", ctypes.c_ulonglong * 5)]


def ram_gb() -> tuple[float, float]:
    """(installed, free right now) in GB. 8 and 4 where it cannot be read."""
    try:
        if os.name == "nt":
            m = _MemoryStatus()
            m.length = ctypes.sizeof(m)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
                return m.total / 2**30, m.available / 2**30
        else:
            page = os.sysconf("SC_PAGE_SIZE")
            total = os.sysconf("SC_PHYS_PAGES") * page / 2**30
            free = (os.sysconf("SC_AVPHYS_PAGES") * page / 2**30
                    if "SC_AVPHYS_PAGES" in os.sysconf_names else total / 2)    # macOS does not say
            return total, free
    except (OSError, ValueError, AttributeError):
        pass
    return 8.0, 4.0


def low_ram() -> bool:
    return ram_gb()[0] < LOW_RAM_GB


def cuda_count() -> int:
    """NVIDIA cards the lyrics model could use."""
    if os.environ.get("MYDJ_GPU", "1") == "0":
        return 0
    try:
        import ctranslate2
        return ctranslate2.get_cuda_device_count()
    except Exception:  # noqa: BLE001
        return 0


class _DisplayDevice(ctypes.Structure):
    _fields_ = [("cb", ctypes.c_ulong), ("name", ctypes.c_wchar * 32), ("string", ctypes.c_wchar * 128),
                ("flags", ctypes.c_ulong), ("id", ctypes.c_wchar * 128), ("key", ctypes.c_wchar * 128)]


@lru_cache(maxsize=1)
def gpu_names() -> tuple[str, ...]:
    """The graphics cards Windows lists (NVIDIA, AMD or Intel; integrated ones too)."""
    out: list[str] = []
    if os.name == "nt":
        try:
            device, i = _DisplayDevice(), 0
            device.cb = ctypes.sizeof(device)
            while ctypes.windll.user32.EnumDisplayDevicesW(None, i, ctypes.byref(device), 0):
                if device.string not in out and "Microsoft" not in device.string:
                    out.append(device.string)
                i += 1
        except (OSError, AttributeError):
            pass
    return tuple(out)


_models_ready = False


def models_ready() -> bool:
    """False while a new install is still downloading the AI models. A checkout run by hand
    (no ".installed" mark beside it) makes them when it first needs them."""
    global _models_ready
    if not _models_ready:            # asked often: looked up only until the answer is yes
        from . import onnxrt
        _models_ready = not os.path.exists(".installed") or (onnxrt.is_built("beat") and onnxrt.is_built("htdemucs"))
    return _models_ready


def apple_silicon() -> bool:
    return platform.system() == "Darwin" and platform.machine() == "arm64"


# --------------------------------------------------------------------------- how much to use

def ai_threads() -> int:
    """CPU threads for stem separation and beat tracking (the helper runs below normal priority).
    One per physical core is fastest; hyperthreads and more only get in each other's way (Ryzen
    3600, 40 s of audio split: 3 threads 28 s, 6 threads 18 s, 12 threads 23 s). While a set plays,
    two thirds of the cores: songs added then are being waited for, but the music comes first."""
    n = usable_cores()
    if _playing:
        return 1 if n <= 2 else min(6, n - n // 3)
    return max(2, min(8, n))


def lyric_threads() -> int:
    """Threads for transcription in the engine process. These run at normal priority and finish
    their song even if a set starts meanwhile, so one or two cores stay free."""
    return max(2, min(4, usable_cores() - 1))


def render_slots() -> tuple[int, int]:
    """(decks rendering at once, of those in the background). One slot is always kept for jumps."""
    if low_ram() or usable_cores() <= 2:
        return 2, 1
    if usable_cores() >= 8 and ram_gb()[0] >= 24:
        return 4, 3
    return 3, 2


def render_threads() -> int:
    """Time stretches side by side inside one deck (instrumental, vocals, drums)."""
    n = usable_cores()
    if low_ram() or n <= 2:
        return 1
    if _playing:
        return 2 if n >= 6 else 1
    return 3 if n >= 4 else 2


def order_workers() -> int:
    """Processes scoring song pairs. Each holds about 0.4 GB, so free memory limits them too."""
    n = usable_cores()
    want = n // 2 if _playing else min(6, n, logical() - 1)
    return max(0, min(want, int(ram_gb()[1] / 0.6)))


def can_prefetch() -> bool:
    """Split the next song while this one is analysed: worth it when the split runs on a
    graphics processor, or there are cores to spare, and there is memory for it."""
    big = any(k in n for n in gpu_names() for k in ("GeForce", "Radeon RX", "Intel(R) Arc", "Quadro", "RTX"))
    return not low_ram() and (big or cuda_count() > 0 or apple_silicon() or usable_cores() >= 8)


def summary() -> str:
    fast, slow = cores()
    total, free = ram_gb()
    return (f"{fast} fast + {slow} efficient cores, {logical()} threads, {total:.0f} GB RAM "
            f"({free:.0f} free), {', '.join(gpu_names()) or 'no graphics card listed'}" + (", Apple silicon" if apple_silicon() else ""))
