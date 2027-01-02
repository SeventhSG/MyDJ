"""What this PC has, and how much of it the engine may use right now.

One rule: while a set is playing, extra work stays on about half the cores so the music never
stutters; while nothing plays, it may use nearly all of them. A PC with little memory gets fewer
things side by side. Light to import: the engine process does.
"""

from __future__ import annotations

import ctypes
import os
import platform
import re
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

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
                ("available", ctypes.c_ulonglong), ("commit_limit", ctypes.c_ulonglong),
                ("commit_free", ctypes.c_ulonglong), ("rest", ctypes.c_ulonglong * 3)]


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


def commit_free_gb() -> float | None:
    """Memory Windows can still promise to programs, in GB: RAM plus page file, less what is taken.
    None where it cannot be read. This, not free RAM, is what runs out when the page file cannot grow."""
    if os.name != "nt":
        return None
    try:
        m = _MemoryStatus()
        m.length = ctypes.sizeof(m)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
            return m.commit_free / 2**30
    except (OSError, AttributeError):
        pass
    return None


def page_file() -> tuple[str, bool]:
    """(drive of the page file, such as "C:", whether Windows may grow it). ("", False) if there is none."""
    if os.name != "nt":
        return "", False
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SYSTEM\CurrentControlSet\Control\Session Manager\Memory Management") as k:
            asked = winreg.QueryValueEx(k, "PagingFiles")[0]
            try:
                made = winreg.QueryValueEx(k, "ExistingPageFiles")[0]
            except OSError:
                made = []
    except (OSError, ImportError):
        return "", False
    # "C:\pagefile.sys 0 0" and "?:\pagefile.sys" are sized by Windows; two real sizes are fixed.
    asked = [a for a in asked if a.strip()]
    if not asked:
        return "", False
    found = next((m.group(1) for a in [*made, *asked] if (m := re.search(r"([A-Za-z]:)\\", a))), "C:")
    sizes = asked[0].split()[1:]
    return found.upper(), len(sizes) < 2 or sizes[-2:] == ["0", "0"]


def memory_headroom_gb() -> float | None:
    """What programs can still get: free commit now, plus how far the page file can grow on its drive."""
    free = commit_free_gb()
    if free is None:
        return None
    drive, grows = page_file()
    if drive and grows:
        try:
            free += max(0.0, shutil.disk_usage(drive + "\\").free / 2**30 - 1.0)
        except OSError:
            pass
    return free


# --------------------------------------------------------------------------- room for a prep

AI_GB = 4.0             # the models at work: 3.1 GB on the CPU, 3.6 with a graphics card (measured)
SONG_GB = 0.06          # stems and maps one song leaves in the cache
SPARE_GB = 1.0          # kept free on the drive on top of that
STOP_GB = 0.3           # under this nothing is started: Windows itself is about to fail


class Room(NamedTuple):
    stop: bool          # there is no point in starting
    message: str


def _drive(path) -> str:
    d = os.path.splitdrive(os.path.abspath(path))[0]
    return f"Drive {d}" if d else "The disk"


def gb(n: float) -> str:
    return f"{n:.1f} GB"


def room_for(songs: int, folder) -> Room | None:
    """What is too small to listen to this many new songs, in words for the user, or None."""
    if songs <= 0:
        return None
    try:
        real = Path(folder).resolve()        # a cache moved with a junction: ask the drive it is on
        free = shutil.disk_usage(real).free / 2**30
    except OSError:
        real, free = Path(folder), None
    need = songs * SONG_GB + SPARE_GB
    if free is not None and free < need:
        short = max(0.1, need - free)
        stop = free < STOP_GB
        return Room(stop, f"{_drive(real)} is almost full ({gb(free)} left). MyDJ needs about {gb(need)} there for "
                          f"{songs} new song{'' if songs == 1 else 's'}. Free at least {gb(short)}"
                          + (", then prep again." if stop else ", or prep may slow down or stop."))
    room = memory_headroom_gb()
    if room is not None and room < AI_GB:
        return Room(False, low_memory_text(room))
    return None


def low_memory_text(room: float | None = None) -> str:
    """Windows is out of memory for programs: what to do about it."""
    room = memory_headroom_gb() if room is None else room
    left = f" (about {gb(max(0.0, room))} left, MyDJ needs about {gb(AI_GB)})" if room is not None and room < AI_GB else ""
    drive, grows = page_file()
    disk = ""
    if drive and grows:
        try:
            free = shutil.disk_usage(drive + "\\").free / 2**30
        except OSError:
            free = AI_GB * 2
        want = AI_GB + SPARE_GB - free
        if want > 0:
            disk = f" and free at least {gb(want)} on drive {drive}, which Windows uses as extra memory"
    return f"This PC is low on memory{left}. Close other programs{disk}, then prep again."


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


class Adapter(NamedTuple):
    index: int          # its place in DXGI's list, which is DirectML's device_id
    name: str
    vendor: int
    vram_gb: float
    driver: str
    discrete: bool


class _Luid(ctypes.Structure):
    _fields_ = [("low", ctypes.c_uint32), ("high", ctypes.c_int32)]


class _AdapterDesc(ctypes.Structure):       # DXGI_ADAPTER_DESC1
    _fields_ = [("name", ctypes.c_wchar * 128), ("vendor", ctypes.c_uint32), ("device", ctypes.c_uint32),
                ("subsys", ctypes.c_uint32), ("revision", ctypes.c_uint32), ("vram", ctypes.c_size_t),
                ("system", ctypes.c_size_t), ("shared", ctypes.c_size_t), ("luid", _Luid), ("flags", ctypes.c_uint32)]


def _is_discrete(name: str, vendor: int) -> bool:
    """A card of its own, not a graphics part inside the processor. By name: an integrated AMD chip
    can be given more memory than a small NVIDIA card has."""
    if vendor == 0x10DE:
        return True
    if vendor == 0x1002:         # integrated: "AMD Radeon(TM) Graphics", "Radeon RX Vega 10 Graphics", "Radeon 780M"
        return not (name.rstrip().endswith("Graphics") or ("RX" not in name and re.search(r"\b\d{3}M\b", name)))
    if vendor == 0x8086:         # cards: "Intel(R) Arc(TM) A770 Graphics", "Arc B580"
        return bool(re.search(r"Arc.*\b[AB]\d{2,3}", name))
    return False


def _dxgi_adapters() -> list[Adapter]:
    def guid(text: str):
        import uuid
        return (ctypes.c_ubyte * 16).from_buffer_copy(uuid.UUID(text).bytes_le)

    def method(obj, slot, *types):
        table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        return ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *types)(table[slot])

    def release(obj):
        method(obj, 2)(obj)

    factory = ctypes.c_void_p()
    make = ctypes.windll.dxgi.CreateDXGIFactory1
    make.restype = ctypes.c_long
    if make(guid("770aae78-f26f-4dba-a829-253c83d1b387"), ctypes.byref(factory)) != 0:
        return []
    out: list[Adapter] = []
    try:
        for i in range(16):
            card = ctypes.c_void_p()
            # IDXGIFactory1::EnumAdapters1
            if method(factory, 12, ctypes.c_uint, ctypes.c_void_p)(factory, i, ctypes.byref(card)) != 0:
                break
            try:
                d = _AdapterDesc()
                # IDXGIAdapter1::GetDesc1. Flag 2 is a software adapter, 0x1414 Microsoft's own renderer.
                if method(card, 10, ctypes.c_void_p)(card, ctypes.byref(d)) != 0 or d.flags & 2 or d.vendor == 0x1414:
                    continue
                v = ctypes.c_longlong()
                # IDXGIAdapter::CheckInterfaceSupport(IDXGIDevice) gives the driver version.
                ok = method(card, 9, ctypes.c_void_p, ctypes.c_void_p)(
                    card, guid("54ec77fa-1377-44e6-8c32-88fd5f44c84c"), ctypes.byref(v)) == 0
                n = v.value & (1 << 64) - 1
                driver = ".".join(str(n >> k & 0xFFFF) for k in (48, 32, 16, 0)) if ok else ""
                out.append(Adapter(i, d.name.strip(), d.vendor, d.vram / 2**30, driver, _is_discrete(d.name, d.vendor)))
            finally:
                release(card)
    finally:
        release(factory)
    return out


@lru_cache(maxsize=1)
def adapters() -> tuple[Adapter, ...]:
    """The graphics cards DirectX can use, the best one for the AI models first: a card of its own
    before a chip inside the processor, then by memory. Empty off Windows or if DXGI cannot say."""
    if os.name != "nt":
        return ()
    try:
        return tuple(sorted(_dxgi_adapters(), key=lambda a: (not a.discrete, -a.vram_gb)))
    except Exception:  # noqa: BLE001 - the list below still names the cards
        return ()


@lru_cache(maxsize=1)
def gpu_names() -> tuple[str, ...]:
    """The graphics cards in this PC (NVIDIA, AMD or Intel; integrated ones too), best first."""
    out: list[str] = [a.name for a in adapters()]
    if os.name == "nt" and not out:
        try:
            device, i = _DisplayDevice(), 0
            device.cb = ctypes.sizeof(device)
            while ctypes.windll.user32.EnumDisplayDevicesW(None, i, ctypes.byref(device), 0):
                if device.string not in out and "Microsoft" not in device.string:
                    out.append(device.string)
                i += 1
        except (OSError, AttributeError):
            pass
    return tuple(dict.fromkeys(out))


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
    if os.environ.get("MYDJ_GPU", "1") == "0":
        big = False
    elif adapters():
        big = any(a.discrete for a in adapters())
    else:
        big = any(k in n for n in gpu_names() for k in ("GeForce", "Radeon RX", "Intel(R) Arc", "Quadro", "RTX"))
    return not low_ram() and (big or cuda_count() > 0 or apple_silicon() or usable_cores() >= 8)


def summary() -> str:
    fast, slow = cores()
    total, free = ram_gb()
    return (f"{fast} fast + {slow} efficient cores, {logical()} threads, {total:.0f} GB RAM "
            f"({free:.0f} free), {', '.join(gpu_names()) or 'no graphics card listed'}" + (", Apple silicon" if apple_silicon() else ""))
