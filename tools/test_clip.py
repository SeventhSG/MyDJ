"""Checks for the transition videos: where the clip is cut, the levels, and saving. No sound is played."""
import base64
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from mydj import clip  # noqa: E402
from mydj.audio import _ffmpeg  # noqa: E402


def refused(f):
    try:
        f()
    except ValueError:
        return True
    return False


def plan(start, end, drop, total=600.0):
    bars = [round(2.0 * k, 3) for k in range(int(total / 2))]
    d = {"title": "One", "path": "C:/secret/one.mp3", "bar_s": 2.0, "grid": {"bars": bars, "beats": []}}
    return {"duration": total, "decks": [d, {**d, "title": "Two"}],
            "transitions": [{"a": 0, "b": 1, "start": start, "end": end, "move": "blend", "drop": drop}]}


for start, end, drop in ((100, 108, 108), (100, 101, 100.5), (100, 130, 130), (3, 9, 8), (585, 595, 592), (100, 160, 140)):
    t0, t1, hit = clip.cut(plan(start, end, drop), 0)
    assert abs((t1 - t0) - 30) < 0.01 and 0 <= t0 and t1 <= 600, (start, t0, t1)
    assert t0 < hit < t1 and t0 % 2 == 0, (start, t0, hit)
    if 30 < start < 500:
        assert t1 - hit >= 9, (start, t0, hit)               # the second song gets its time

with tempfile.TemporaryDirectory() as tmp:
    clip.root = lambda: Path(tmp) / "work"
    sr = clip.SR
    tone = lambda a, b: np.repeat(np.sin(np.arange(int((b - a) * sr)) * 0.05)[:, None] * 0.4, 2, axis=1)  # noqa: E731
    d = clip.build(plan(100, 108, 108), 0, tone)
    assert d["frames"] == 900 and len(base64.b64decode(d["levels"])) == 900 * 24
    assert "path" not in d["decks"][0]
    raw = subprocess.run([_ffmpeg(), "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=s=320x568:r=30:d=30", "-c:v", "libx264",
                          "-preset", "ultrafast", "-f", "h264", "-"], capture_output=True, check=True).stdout
    half = len(raw) // 2
    b64 = lambda b: base64.b64encode(b).decode()  # noqa: E731
    assert refused(lambda: clip.write(d["id"], 7, b64(raw[:half])))          # a gap
    assert refused(lambda: clip.write("../../x", 0, b64(raw[:half])))       # not one of ours
    clip.write(d["id"], 0, b64(raw[:half]))
    clip.write(d["id"], half, b64(raw[half:]))
    assert refused(lambda: clip.finish(d["id"], "x", "relative/folder"))
    out = Path(tmp) / "out"
    a = Path(clip.finish(d["id"], "One: into ..\\Two?", str(out))["file"])
    assert a.parent == out and a.stat().st_size > 10_000, a
    clip.write(d["id"], 0, b64(raw))                                         # save it again: a second file
    b = Path(clip.finish(d["id"], "One: into ..\\Two?", str(out))["file"])
    assert b != a and b.exists() and a.exists()
    info = subprocess.run([_ffmpeg(), "-i", str(a)], capture_output=True, text=True, errors="replace").stderr
    assert "Duration: 00:00:30.0" in info and "yuv420p(tv, bt709" in info and "Audio: aac" in info, info
    clip.drop(d["id"])
    assert not (clip.root() / d["id"]).exists()
print("ok")
