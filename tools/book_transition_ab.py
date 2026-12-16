"""Render offline A/B transition experiments from Rock the Dancefloor, Step Three."""

import argparse
import copy
import math
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import soundfile as sf
from scipy.signal import butter, sosfiltfilt

from make_test_tracks import make_track
from mydj import render
from mydj.analysis import TrackAnalysis
from mydj.livemix import attach
from mydj.planner import TransitionPlan


SR = render.SR
CUE = 12.0
WINDOW = (3.0, 17.0)
BEAT = 0.5
VOCALS = SimpleNamespace(lines=[], phrases=[], breaks=[], bar_activity=[])


def fixture(name, bpm, tonic, layout):
    samples, _ = make_track(bpm, tonic, "minor", layout)
    samples *= 0.5
    step = 60.0 / bpm
    bars = sum(count for _, count in layout)
    track = TrackAnalysis(
        path=f"{name}.wav", fingerprint=name, title=name, duration=samples.shape[1] / SR,
        bpm=bpm, beat_stability=0.0, beats=[i * step for i in range(4 * bars + 1)],
        downbeats=[i * 4 * step for i in range(bars + 1)], key_pc=9, key_mode="minor",
        key_confidence=1.0, lufs=-14.0, bar_energy_db=[-2.0] * bars,
        bar_bass_db=[-3.0] * bars, bar_harmonic_db=[-6.0] * bars,
    )
    return track, samples


def baseline(a, b, move, length, b_entry, extra=None):
    outgoing = render.Deck(a, 0.0, a.duration)
    p = TransitionPlan(move, 6 - length if move == "blend" else 6, b_entry, length, 1.0, 0.0, 0, 0.0,
                       [], extra=extra or {})
    incoming, start, end = attach(outgoing, b, p, VOCALS, VOCALS, 1.0, 1.0, (0.0, b.duration), {})
    return render.Mix([outgoing, incoming], [render.Transition(0, 1, p, start, end)])


def render_case(mix, sources):
    with patch.object(render, "_deck_sources", side_effect=lambda d: (sources[d.ta.title], None)):
        return render.render(mix, window=WINDOW, progress=lambda *_: None)


def segment(samples, t0, t1):
    first = round((t0 - WINDOW[0]) * SR)
    last = round((t1 - WINDOW[0]) * SR)
    return samples[:, first:last]


def db_rms(samples):
    return 20 * math.log10(max(1e-8, float(np.sqrt(np.mean(np.square(samples))))))


def db_peak(samples):
    return 20 * math.log10(max(1e-8, float(np.max(np.abs(samples)))))


def write_pair(folder, name, reference, experiment):
    for suffix, audio in (("current", reference), ("experiment", experiment)):
        assert np.isfinite(audio).all()
        assert db_peak(audio) <= -0.99
        sf.write(folder / f"{name}-{suffix}.wav", audio.T, SR, subtype="PCM_24")


def run(folder):
    folder.mkdir(parents=True, exist_ok=True)
    a, music_a = fixture("Outgoing", 120.0, "A", [("main", 12)])
    b, music_b = fixture("Incoming", 120.0, "E", [("intro", 4), ("main", 8)])
    c, music_c = fixture("Different tempo", 96.0, "D", [("main", 8)])
    bass_b, music_bass_b = fixture("Bass entry", 120.0, "E", [("intro", 2), ("main", 10)])
    sources = {a.title: music_a, b.title: music_b, c.title: music_c, bass_b.title: music_bass_b}

    # End-to-End, pp. 126-128. A's source has a clean stop before B's first hit.
    natural = music_a.copy()
    stop = round((CUE - 0.04) * SR)
    release = round(0.06 * SR)
    natural[:, stop - release:stop] *= np.linspace(1.0, 0.0, release)
    natural[:, stop:] = 0.0
    ending_sources = {**sources, a.title: natural}
    cut = baseline(a, b, "cut", 0, 4)
    end_to_end = copy.deepcopy(cut)
    outgoing, incoming = end_to_end.decks
    outgoing.in_end = CUE
    outgoing.echo = None
    outgoing.env["gain"].clear()
    incoming.in_start = b.downbeats[4]
    current = render_case(cut, ending_sources)
    experiment = render_case(end_to_end, ending_sources)
    with patch.object(render, "_deck_sources", side_effect=lambda d: (ending_sources[d.ta.title], None)):
        current_tail = render.render_parts(cut, window=WINDOW)[0].echo
        experiment_tail = render.render_parts(end_to_end, window=WINDOW)[0].echo
    assert current_tail is not None and experiment_tail is None
    assert abs(incoming.g_start - CUE) < 1 / SR
    current_on = db_rms(segment(current, CUE, CUE + 0.25))
    experiment_on = db_rms(segment(experiment, CUE, CUE + 0.25))
    assert abs(experiment_on - current_on) < 2.0
    write_pair(folder, "01-end-to-end", current, experiment)

    # Fade, pp. 124-126. Signal the exit early and start B at full gain on its downbeat.
    with patch("mydj.levels.audible_span", return_value=(0.0, a.duration)):
        fade = baseline(a, c, "fade", 4, 0)
    early = copy.deepcopy(fade)
    outgoing, incoming = early.decks
    outgoing.in_end = CUE
    outgoing.env["low"].clear()
    outgoing.env["gain"] = [(4.0, 1.0), (4.5, 0.78), (CUE - 0.12, 0.56), (CUE, 0.0)]
    incoming.env["gain"].clear()
    incoming.env["low"].clear()
    current = render_case(fade, sources)
    experiment = render_case(early, sources)
    assert abs(incoming.g_start - CUE) < 1 / SR
    assert incoming.ta.bpm == 96.0 and outgoing.ta.bpm == 120.0
    fade_delta = db_rms(segment(experiment, 4.5, 6.5)) - db_rms(segment(current, 4.5, 6.5))
    fade_floor = min(db_rms(segment(experiment, t, t + BEAT)) for t in (10.5, 11.0, 11.5))
    fade_ref_floor = min(db_rms(segment(current, t, t + BEAT)) for t in (10.5, 11.0, 11.5))
    assert fade_delta < -1.0
    write_pair(folder, "02-early-fade", current, experiment)

    # Bassline Swap variation, pp. 136-137. Leave one beat of room before B's bass arrives.
    blend = baseline(a, bass_b, "blend", 4, 0, {"drop": 4, "bass_swap_b_bar": 2})
    break_mix = copy.deepcopy(blend)
    outgoing, incoming = break_mix.decks
    swap = blend.transitions[0].plan.extra["t_bass_swap"]
    assert abs(float(incoming.to_global(bass_b.downbeats[2])) - swap) < 1 / SR
    outgoing.env["low"] = [(swap - BEAT - 0.05, 1.0), (swap - BEAT, 0.0)]
    incoming.env["low"] = [(swap - 0.02, 0.0), (swap + 0.02, 1.0)]
    current = render_case(blend, sources)
    experiment = render_case(break_mix, sources)
    low_filter = butter(4, 150, "low", fs=SR, output="sos")
    current_low = sosfiltfilt(low_filter, current, axis=-1)
    experiment_low = sosfiltfilt(low_filter, experiment, axis=-1)
    break_delta = (db_rms(segment(experiment_low, swap - 0.45, swap - 0.08))
                   - db_rms(segment(current_low, swap - 0.45, swap - 0.08)))
    restored_delta = (db_rms(segment(experiment_low, swap + 0.18, swap + 0.55))
                      - db_rms(segment(current_low, swap + 0.18, swap + 0.55)))
    break_full = (db_rms(segment(experiment, swap - 0.45, swap - 0.08))
                  - db_rms(segment(current, swap - 0.45, swap - 0.08)))
    assert break_delta <= -6.0
    assert abs(restored_delta) < 1.0
    write_pair(folder, "03-one-beat-bass-break", current, experiment)

    report = f"""# Book transition A/B

Turn the output down before playing the files. Each pair uses the same synthetic audio and the same set-time window. The suffixes identify the current MyDJ move and the offline experiment.

| Experiment | Check | Result |
|---|---|---|
| End-to-end, printed pp. 126-128 | Start B on the downbeat after A stops | B enters at 0:09 in the clips. A has no added tail. First quarter-second level changes {experiment_on - current_on:+.2f} dB against the current cut. |
| Early fade, printed pp. 124-126 | Duck A early, then start B on its own downbeat | Early section changes {fade_delta:+.2f} dB. The quietest half-second before the handover measures {fade_floor:.2f} dBFS RMS versus {fade_ref_floor:.2f} dBFS RMS for the current fade. A is 120 BPM and B is 96 BPM. |
| One-beat bass break, printed pp. 136-137 | Briefly clear the lows before the bass swap | Swap at {swap - WINDOW[0]:.2f} s in the clips. Low band drops {abs(break_delta):.2f} dB during the break and comes back to within {abs(restored_delta):.2f} dB of the current blend. Full-band level during the break changes {break_full:+.2f} dB. |

- End-to-end ([current](01-end-to-end-current.wav), [experiment](01-end-to-end-experiment.wav))
- Early fade ([current](02-early-fade-current.wav), [experiment](02-early-fade-experiment.wav))
- Bass break ([current](03-one-beat-bass-break-current.wav), [experiment](03-one-beat-bass-break-experiment.wav))

These are timing and level checks on controlled material. The useful listening question is whether each change suits the music and preserves momentum.
"""
    (folder / "results.md").write_text(report, encoding="utf-8")
    print(report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    run(parser.parse_args().output)
