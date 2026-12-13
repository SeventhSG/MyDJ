"""Shared bits for the mix learning job: the data folder and the progress file.

Progress lives in %LOCALAPPDATA%/MyDJ/mixlearn/progress.json. Every step updates it, and
watch.py draws it as a live bar with an ETA. Overall progress is weighted by how long each
stage is expected to take, so the overall bar moves at a steady pace.

    python tools/mixlearn/common.py stage <name> [note]     mark a stage as running
    python tools/mixlearn/common.py done <name>              mark a stage as finished
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "MyDJ" / "mixlearn"
PROGRESS = ROOT / "progress.json"
# Stages of the whole job and their share of the total time (rough, from the plan).
STAGES = [("cleanup", "Free disk space", 3), ("catalog", "Find 2026 mixes", 7), ("vet", "Check they are real DJ mixes", 5),
          ("mine", "Download and analyse mixes", 45), ("learn", "Learn from the transitions", 10),
          ("integrate", "Teach MyDJ (order + moves)", 20), ("test", "Test on your library", 10)]
_lock = threading.Lock()


def _read() -> dict:
    try:
        return json.loads(PROGRESS.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - a missing or half-written file starts over
        return {"started": time.time(), "stages": {k: {"state": "waiting"} for k, _, _ in STAGES}}


def _write(d: dict) -> None:
    ROOT.mkdir(parents=True, exist_ok=True)
    tmp = PROGRESS.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, PROGRESS)


def update(stage: str, **kw) -> None:
    with _lock:
        d = _read()
        s = d["stages"].setdefault(stage, {"state": "waiting"})
        if kw.get("state") == "running" and s.get("state") != "running":
            s["since"] = time.time()
        if kw.get("state") == "done":
            s["ended"] = time.time()
        s.update(kw)
        d["now"] = stage if kw.get("state") != "done" else d.get("now")
        _write(d)


class _Bar:
    def __init__(self, stage: str, label: str, total: int):
        self.stage, self.label, self.total, self.done, self.t0 = stage, label, max(1, total), 0, time.time()
        update(stage, state="running", label=label, done=0, total=self.total, step_t0=self.t0)

    def step(self, n: int = 1, note: str = "") -> None:
        self.done += n
        update(self.stage, done=self.done, total=self.total, label=self.label, note=note, step_at=time.time())
        w = 30
        k = int(w * self.done / self.total)
        el = time.time() - self.t0
        eta = el / self.done * (self.total - self.done) if self.done else 0
        sys.stdout.write(f"\r{self.label} [{'#' * k}{'.' * (w - k)}] {self.done}/{self.total} ETA {fmt(eta)}  ")
        sys.stdout.flush()


@contextmanager
def progress(label: str, total: int, stage: str | None = None):
    stage = stage or label.split(":")[0].strip()
    b = _Bar(stage, label, total)
    try:
        yield b
    finally:
        sys.stdout.write("\n")


def fmt(s: float) -> str:
    s = int(max(0, s))
    return f"{s // 3600}h {s // 60 % 60:02d}m" if s >= 3600 else f"{s // 60}m {s % 60:02d}s"


if __name__ == "__main__":
    cmd, name = sys.argv[1], sys.argv[2]
    note = " ".join(sys.argv[3:])
    if cmd == "reset":
        _write({"started": time.time(), "stages": {k: {"state": "waiting"} for k, _, _ in STAGES}})
    elif cmd == "stage":
        update(name, state="running", note=note, done=0, total=0)
    elif cmd == "done":
        update(name, state="done", note=note)
