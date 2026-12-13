"""Live progress for the mix learning job: one bar per stage, an overall bar and ETAs.

    .venv/Scripts/python.exe tools/mixlearn/watch.py

The stage ETA comes from the stage's own pace so far. The overall ETA is rougher: it weighs
every stage by its expected share of the job, so treat it as a guide, not a promise.
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import STAGES, _read, fmt  # noqa: E402

ACC, DIM, OK, RST = "\x1b[38;5;215m", "\x1b[38;5;244m", "\x1b[38;5;114m", "\x1b[0m"
W = 34
TOTAL_MIXES = 142 + 24            # Mixcloud list plus SoundCloud mixes with tracklists
_seen: dict = {}


def bar(frac: float, w: int = W) -> str:
    frac = min(1.0, max(0.0, frac))
    k = frac * w
    full = int(k)
    part = " ▏▎▍▌▋▊▉"[int((k - full) * 8)] if full < w else ""
    return ACC + "█" * full + part + RST + DIM + "·" * (w - full - (1 if part else 0)) + RST


def frame() -> str:
    d = _read()
    now = time.time()
    lines = [f"{ACC}MyDJ{RST} learning from real DJ mixes", ""]
    tot_w = sum(w for _, _, w in STAGES)
    got = 0.0
    for key, name, w in STAGES:
        s = d["stages"].get(key, {})
        st = s.get("state", "waiting")
        done, total = s.get("done", 0), s.get("total", 0)
        if key == "mine" and st == "running":
            # Several miners can run at once: count the mixes saved on disk, at the pace seen
            # since this window opened.
            from common import ROOT
            done = sum(1 for f in (ROOT / "mixes").glob("*.json") if not f.name.startswith("sc_test"))
            total = TOTAL_MIXES
            _seen.setdefault("t0", (now, done))
            t0, d0 = _seen["t0"]
            if done != _seen.get("last"):
                _seen["last"], _seen["last_at"] = done, now
            if done > d0:
                per = (_seen["last_at"] - t0) / (done - d0)          # seconds per mix, all miners
                s = {**s, "step_t0": _seen["last_at"] - per * done, "step_at": _seen["last_at"]}
            else:
                s = {**s, "step_at": None, "measure": True}
        if st == "done":
            frac, tail = 1.0, f"{OK}done{RST} in {fmt(s.get('ended', now) - s.get('since', now))}"
        elif st == "running":
            el = now - s.get("step_t0", s.get("since", now))
            eta = el / done * (total - done) if done else None
            # Between finished items the bar creeps on at the pace so far (never past the next
            # item), so a stage whose items take minutes does not look frozen.
            live = float(done)
            if done and total and s.get("step_at"):
                per = (s["step_at"] - s.get("step_t0", s["step_at"])) / done
                if per > 0:
                    live += min(0.95, (now - s["step_at"]) / per)
                    eta = max(0.0, eta - (now - s["step_at"]))
            frac = live / total if total else 0.0
            if s.get("measure"):
                eta = None
            cnt = f"{done}/{total}  " if total else ""
            tail = f"{cnt}ETA {fmt(eta) if eta is not None else 'measuring'}"
        else:
            frac, tail = 0.0, f"{DIM}waiting{RST}"
        got += w * frac
        mark = ACC + "›" + RST if st == "running" else " "
        lines.append(f"{mark} {name:<30} {bar(frac, 20)}  {tail}")
        if st == "running" and s.get("note"):
            lines.append(f"    {DIM}{str(s['note'])[:70]}{RST}")
    frac = got / tot_w
    el = now - d.get("started", now)
    eta = el / frac - el if frac > 0.02 else None
    lines += ["", f"  Overall  {bar(frac)}  {100 * frac:4.1f}%",
              f"  Elapsed {fmt(el)}   ETA {fmt(eta) + ' (rough)' if eta is not None else 'measuring'}",
              "", f"{DIM}  Close this window any time: the job keeps running.{RST}"]
    return "\n".join(lines)


def main() -> None:
    os.system("")                      # turn on ANSI colours in the Windows console
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdout.write("\x1b[?25l\x1b[2J")
    try:
        while True:
            sys.stdout.write("\x1b[H" + "\n".join(ln + "\x1b[K" for ln in frame().split("\n")) + "\x1b[J")
            sys.stdout.flush()
            time.sleep(1.0)
    except KeyboardInterrupt:
        sys.stdout.write("\x1b[?25h\n")


if __name__ == "__main__":
    main()
