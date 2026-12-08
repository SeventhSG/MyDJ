"""Tests for tools/check_vocals.py. Run with: uv run python tools/test_check_vocals.py"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

from check_vocals import evaluate, summarize, vocal_activity  # noqa: E402
from mydj.vocals import VocalLine  # noqa: E402

SR = 44100
DUR = 30.0  # every fake deck array covers global 0..30 s


class FakeDeck:
    """Track time = global time - offset (the contract's Deck.to_track)."""

    def __init__(self, offset: float = 0.0, track_path: str = "fake.wav"):
        self.offset = offset
        self.track_path = track_path
        self.in_end = float("inf")      # the song plays to its end

    def to_track(self, t: float) -> float:
        return float(t) - self.offset


def make_vocals(bursts: list[tuple[float, float, float]]) -> np.ndarray:
    """Stereo (2, n) array over global 0..DUR. Each burst is (start_s, end_s, amplitude) of a 440 Hz sine."""
    n = int(DUR * SR)
    mono = np.zeros(n, dtype=np.float64)
    for s, e, amp in bursts:
        i0, i1 = int(round(s * SR)), int(round(e * SR))
        t = np.arange(i1 - i0) / SR
        mono[i0:i1] += amp * np.sin(2 * np.pi * 440.0 * t)
    return np.vstack([mono, mono]).astype(np.float32)


def make_part(index: int, vocals: np.ndarray, deck: FakeDeck, start: int = 0):
    return SimpleNamespace(
        deck_index=index,
        title=f"deck {index}",
        start=start,
        vocals=vocals,
        instrumental=np.zeros_like(vocals),
        deck=deck,
    )


def make_transition(a: int, b: int, t_start: float, t_end: float, technique: str = "test"):
    return SimpleNamespace(a=a, b=b, t_start=t_start, t_end=t_end,
                           plan=SimpleNamespace(technique=technique))


def make_map(lines: list[tuple[float, float]]):
    # line_at only reads .lines, so a namespace with real VocalLine entries is enough.
    return SimpleNamespace(lines=[VocalLine(start=s, end=e, start_beat=0, end_beat=0) for s, e in lines])


def test_overlap_is_three_seconds():
    # A sings 10-23 s, B sings 20-25 s: both active 20-23 s, inside the window 18-32 s.
    a_vocals = make_vocals([(10.0, 23.0, 0.5)])
    b_vocals = make_vocals([(20.0, 25.0, 0.5)])
    parts = [make_part(0, a_vocals, FakeDeck()), make_part(1, b_vocals, FakeDeck())]
    vms = {0: make_map([(10.0, 23.0)]), 1: make_map([(20.0, 25.0)])}
    res = evaluate(parts, [make_transition(0, 1, 20.0, 24.0)], vms, sr=SR)
    assert abs(res[0]["overlap_s"] - 3.0) < 0.1, res[0]["overlap_s"]


def test_no_overlap_is_zero():
    # A sings 21-22 s, B sings 23-25 s: both inside the window, never at the same time.
    parts = [make_part(0, make_vocals([(21.0, 22.0, 0.5)]), FakeDeck()),
             make_part(1, make_vocals([(23.0, 25.0, 0.5)]), FakeDeck())]
    vms = {0: make_map([(21.0, 22.0)]), 1: make_map([(23.0, 25.0)])}
    res = evaluate(parts, [make_transition(0, 1, 20.0, 24.0)], vms, sr=SR)
    assert res[0]["overlap_s"] == 0.0, res[0]["overlap_s"]


def test_faded_line_end_is_a_mid_line_cut():
    # A's line runs 10-16 s. Loud until 14 s, then -40 dB until the line ends: the audible
    # vocal stops at 14 s, so 2 s of the line is cut off.
    a_vocals = make_vocals([(10.0, 14.0, 0.5), (14.0, 16.0, 0.005)])
    parts = [make_part(0, a_vocals, FakeDeck()), make_part(1, np.zeros((2, int(DUR * SR)), np.float32), FakeDeck())]
    vms = {0: make_map([(10.0, 16.0)]), 1: make_map([])}
    res = evaluate(parts, [make_transition(0, 1, 13.0, 15.0)], vms, sr=SR)
    assert abs(res[0]["a_cut_mid_line_s"] - 2.0) < 0.1, res[0]["a_cut_mid_line_s"]
    assert res[0]["b_enter_mid_line_s"] == 0.0


def test_vocals_ending_at_line_end_is_not_a_cut():
    # A's vocals stop exactly at the line end (16 s): nothing is cut.
    a_vocals = make_vocals([(10.0, 16.0, 0.5)])
    parts = [make_part(0, a_vocals, FakeDeck()), make_part(1, np.zeros((2, int(DUR * SR)), np.float32), FakeDeck())]
    vms = {0: make_map([(10.0, 16.0)]), 1: make_map([])}
    res = evaluate(parts, [make_transition(0, 1, 13.0, 15.0)], vms, sr=SR)
    assert res[0]["a_cut_mid_line_s"] == 0.0, res[0]["a_cut_mid_line_s"]


def test_entering_mid_line_is_reported():
    # B is offset by 5 s, so its track line 10-20 s sits at global 15-25 s, and its vocals
    # come in at global 16.5 s = track 11.5 s: 1.5 s into the line.
    b_deck = FakeDeck(offset=5.0)
    parts = [make_part(0, np.zeros((2, int(DUR * SR)), np.float32), FakeDeck()),
             make_part(1, make_vocals([(16.5, 25.0, 0.5)]), b_deck)]
    vms = {0: make_map([]), 1: make_map([(10.0, 20.0)])}
    res = evaluate(parts, [make_transition(0, 1, 15.0, 17.0)], vms, sr=SR)
    assert abs(res[0]["b_enter_mid_line_s"] - 1.5) < 0.1, res[0]["b_enter_mid_line_s"]
    assert res[0]["a_cut_mid_line_s"] == 0.0


def test_silent_vocals_no_activity_no_crash():
    silent = np.zeros((2, int(DUR * SR)), dtype=np.float32)
    times, act = vocal_activity(silent, SR)
    assert act.shape == times.shape and not act.any(), "silent array must have no activity"
    empty_times, empty_act = vocal_activity(np.zeros((2, 0), dtype=np.float32), SR)
    assert empty_act.size == 0
    parts = [make_part(0, silent, FakeDeck()), make_part(1, silent, FakeDeck())]
    vms = {0: make_map([]), 1: make_map([])}
    res = evaluate(parts, [make_transition(0, 1, 10.0, 12.0)], vms, sr=SR)
    assert res[0]["overlap_s"] == 0.0 and res[0]["a_cut_mid_line_s"] == 0.0
    assert res[0]["b_enter_mid_line_s"] == 0.0


def test_summarize_is_ascii_and_totals():
    results = [
        {"technique": "blend", "a": 0, "b": 1, "t_start": 10.0, "overlap_s": 3.0,
         "a_cut_mid_line_s": 2.0, "b_enter_mid_line_s": 0.0},
        {"technique": "cut", "a": 1, "b": 2, "t_start": 50.0, "overlap_s": 0.2,
         "a_cut_mid_line_s": 0.0, "b_enter_mid_line_s": 0.0},
    ]
    text = summarize(results)
    text.encode("ascii")  # raises if not plain ASCII
    assert "overlaps>0.5s=1" in text and "mid-line cuts=1" in text, text
    assert "overlap_s=3.20" in text, text


def main() -> None:
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"PASS {t.__name__}")
    print(f"{len(tests)} tests passed")


if __name__ == "__main__":
    main()
