"""Offline decks, on made-up audio in a temporary folder: python tools/test_offline.py

Checks that the copy is the live mix sample for sample before encoding, that it decodes to the
right length, that nothing about this PC is in the plan, and that bad ids cannot read a file."""

import base64
import json
import os
import sys
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace as NS

TMP = tempfile.mkdtemp(prefix="mydj-offline-")
os.environ["LOCALAPPDATA"] = TMP          # before any mydj import: never the real cache
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import numpy as np

from mydj import audio, offline, serve

SR = 44100
rng = np.random.default_rng(1)


def deck(i, start, secs, hz):
    n = int(secs * SR)
    t = np.arange(n) / SR
    y = (np.stack([np.sin(2 * np.pi * hz * t), np.sin(2 * np.pi * hz * 1.01 * t)], 1) * 0.7 + rng.normal(0, 0.02, (n, 2))).astype("<f4")
    f = Path(TMP) / f"deck{i}.f32"
    y.tofile(f)
    return NS(g_start=start, t_last=start + secs, loops=[], platters=[]), (f, int(start * SR), n)


a, ma = deck(0, 0.0, 20, 110)
b, mb = deck(1, 14.0, 23.3, 1000)
metas = {0: ma, 1: mb}
mix = NS(decks=[a, b], duration=37.3)
events = []
tl = {"duration": 37.3, "decks": [{"title": "A", "path": r"C:\Users\x\a.mp3", "wave_key": "k"}, {"title": "B", "path": r"C:\Users\x\b.mp3"}],
      "transitions": [{"a": 0, "b": 1, "why": ["x"], "alternatives": []}]}
s = NS(lock=threading.RLock(), mix=mix, _append_q=[], _tl=lambda m: tl, streaming=False, next_chunk_t=0.0, play_t=0.0,
       deck_files=metas, out=NS(event=lambda name, **d: events.append((name, d))))

# the same samples as the live player
for t0, t1 in ((0.0, 10.0), (10.0, 20.0), (30.0, 37.3)):
    live = serve.Session.chunk(s, t0, t1)
    mine = offline._chunk(mix.decks, {i: metas[i] for i, d in enumerate(mix.decks) if serve._in_window(d, t0, t1)}, t0, t1)
    assert np.array_equal(live, mine), (t0, t1)

info = offline.make(s, "Test", prepare=lambda i, d: metas[i])
folder = offline.root() / info["id"]
code, raw, err = audio._run([audio._ffmpeg(), "-nostdin", "-loglevel", "error", "-i", str(folder / "mix.m4a"), "-f", "f32le", "-ac", "2", "-ar", str(SR), "-"])
secs = len(raw) / 8 / SR
assert code == 0 and abs(secs - 37.3) < 0.1, (secs, err)
bands = np.frombuffer((folder / "bands.bin").read_bytes(), np.uint8).reshape(-1, 24)
assert abs(len(bands) - 37.3 * 25) <= 1, len(bands)
peak = int(bands[int(30 * 25)].argmax())
assert abs(np.log(40 * 400 ** (peak / 23) / 1000)) < 0.3, peak
plan = (folder / "plan.json").read_text()
assert "Users" not in plan and "why" not in plan

got = b""
while len(got) < info["sizes"]["mix"]:
    got += base64.b64decode(offline.read(info["id"], "mix", len(got))["data"])
assert got == (folder / "mix.m4a").read_bytes()

for args in (("../" + info["id"], "mix", 0), (info["id"], "../plan.json", 0), (info["id"], "info", 0), (info["id"], None, 0),
             (info["id"], "mix", -1), (info["id"], "mix", "0"), ("0" * 32, "mix", 0), (info["id"] + "\n", "mix", 0)):
    try:
        offline.read(*args)
    except ValueError:
        continue
    raise AssertionError(f"read {args!r}")

assert [x["id"] for x in offline.listing()["ready"]] == [info["id"]]
offline.drop(info["id"])
assert not folder.exists()

# cancelling leaves nothing behind
def stop_soon(i, d):
    offline.cancel()
    return metas[i]
assert offline.make(s, "Stop", prepare=stop_soon) == {"cancelled": True}
assert offline.listing() == {"ready": [], "making": None} and not any(offline.root().iterdir())
print(f"ok: {secs:.2f} s mix, {len(bands)} spectrum frames, {len(events)} events")
