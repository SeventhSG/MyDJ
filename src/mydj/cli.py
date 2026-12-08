"""Command line for the mixing engine.

  mydj analyze <folder or files...>       analyse and print what the engine hears
  mydj mix <track A> <track B> -o out.wav render one transition (with 30 s either side)
  mydj set <folder> -o out.wav            order a playlist and render a continuous mix
  mydj words <folder or files...>         transcribe the vocals, for word-match transitions
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from . import audio
from .analysis import TrackAnalysis, analyze_file
from .planner import order_set
from .mood import NAMES
from .render import Mix, build_mix, render


def _fmt(t: float) -> str:
    return f"{int(t // 60)}:{t % 60:05.2f}"


def _collect(paths: list[str]) -> list[Path]:
    files: list[Path] = []
    for p in map(Path, paths):
        files.extend(audio.find_audio_files(p) if p.is_dir() else [p])
    return files


def _analyze_all(files: list[Path]) -> list[TrackAnalysis]:
    out = []
    for i, f in enumerate(files, 1):
        t0 = time.time()
        try:
            ta = analyze_file(f)
        except (audio.AudioError, ValueError) as e:
            print(f"[{i}/{len(files)}] skipped {f.name}: {e}")
            continue
        print(f"[{i}/{len(files)}] {ta.title}: {ta.bpm:.1f} BPM, {ta.key} ({ta.camelot_str}), "
              f"{ta.n_bars} bars, {ta.lufs:.1f} LUFS  ({time.time() - t0:.1f}s)")
        out.append(ta)
    return out


def _describe(ta: TrackAnalysis) -> str:
    secs = ", ".join(f"{s.start_bar}-{s.end_bar} {s.level}/{s.density}" for s in ta.sections)
    return (f"{ta.title}\n  {ta.bpm:.2f} BPM (grid stability {ta.beat_stability}), key {ta.key} = {ta.camelot_str} "
            f"(confidence {ta.key_confidence}), {ta.lufs:.1f} LUFS, {ta.n_bars} bars\n  sections: {secs}")


def cue_sheet(mix: Mix) -> tuple[str, list[dict]]:
    lines, data = [], []
    for i, tr in enumerate(mix.transitions, 1):
        a, b = mix.decks[tr.a].ta, mix.decks[tr.b].ta
        p = tr.plan
        lines.append(f"{i}. {_fmt(tr.t_start)}  {a.title}  ->  {b.title}")
        extra = (f" ({p.flavor})" if p.flavor else "") + f", B enters at its {p.entry_label}" \
            + (", acapella over B's beat" if p.acapella else "")
        lines.append(f"   {p.technique}, {p.length_bars} bars, A from bar {p.a_start_bar}, B from bar {p.b_start_bar}{extra}")
        lines.extend(f"   - {r}" for r in p.reasons)
        data.append({"index": i, "at_seconds": round(tr.t_start, 2), "from": a.title, "to": b.title, **p.to_dict()})
    return "\n".join(lines), data


def _write_outputs(mix: Mix, out: Path, window=None) -> None:
    t0 = time.time()
    y = render(mix, window)
    audio.save_wav(out, y)
    text, data = cue_sheet(mix)
    if window:
        text = f"(excerpt from {_fmt(window[0])} to {_fmt(window[1])} of the full timeline)\n" + text
    out.with_suffix(".cues.txt").write_text(text + "\n", encoding="utf-8")
    out.with_suffix(".cues.json").write_text(json.dumps(data, indent=1), encoding="utf-8")
    print(f"\nwrote {out}  ({y.shape[1] / audio.SR / 60:.1f} min, rendered in {time.time() - t0:.0f}s)")
    print(f"wrote {out.with_suffix('.cues.txt')}\n\n{text}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="mydj", description="AI DJ mixing engine")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("analyze", help="analyse tracks and print what the engine hears")
    a.add_argument("paths", nargs="+")
    m = sub.add_parser("mix", help="render one transition from A into B")
    m.add_argument("a")
    m.add_argument("b")
    m.add_argument("-o", "--out", default="transition.wav")
    m.add_argument("--full", action="store_true", help="render both whole tracks, not just the transition")
    m.add_argument("--no-stems", action="store_true", help="skip vocal separation (faster, not vocal-aware)")
    s = sub.add_parser("set", help="order a folder of tracks and render a continuous mix")
    s.add_argument("paths", nargs="+")
    s.add_argument("-o", "--out", default="mix.wav")
    s.add_argument("--keep-order", action="store_true", help="play in the given order instead of optimising it")
    s.add_argument("--no-stems", action="store_true", help="skip vocal separation (faster, not vocal-aware)")
    s.add_argument("--mood", choices=NAMES, default="normal",
                   help="chill, normal, hype, or auto (the engine reads the room per transition)")
    w = sub.add_parser("words", help="transcribe the vocal stems (word timestamps) for word-match transitions")
    w.add_argument("paths", nargs="+")
    f = sub.add_parser("fetch", help="download songs from YouTube through YT7th (personal, non-commercial use)")
    f.add_argument("queries", nargs="+", help="YouTube links, or song names to search for")
    f.add_argument("--to", default=None, help="library folder (default: Music/MyDJ)")
    f.add_argument("--analyze", action="store_true", help="analyse the new songs right away")
    args = ap.parse_args(argv)

    if args.cmd == "fetch":
        from .ytsource import fetch

        try:
            files = fetch(args.queries, Path(args.to) if args.to else None)
        except RuntimeError as e:
            print(e)
            return 1
        print(f"{len(files)} file(s) in the library")
        if args.analyze and files:
            _analyze_all(files)
        return 0 if files else 1

    if args.cmd == "words":
        from faster_whisper import WhisperModel

        from .stems import separate_vocals
        from .words import MODEL, load_words, transcribe

        model = None
        for ta in _analyze_all(_collect(args.paths)):
            t0 = time.time()
            if load_words(ta) is None:
                separate_vocals(ta.path)
                model = model or WhisperModel(MODEL, device="cpu", compute_type="int8")
            words = transcribe(ta, model)
            print(f"  {ta.title}: {len(words)} words ({time.time() - t0:.0f}s): "
                  + " ".join(w.text for w in words[:12]))
        return 0

    if args.cmd == "analyze":
        for ta in _analyze_all(_collect(args.paths)):
            print(_describe(ta))
        return 0

    if args.cmd == "mix":
        tracks = _analyze_all([Path(args.a), Path(args.b)])
        if len(tracks) != 2:
            print("Both tracks need to analyse cleanly to mix them.")
            return 1
        mix = build_mix(tracks, stems=not args.no_stems)
        tr = mix.transitions[0]
        window = None if args.full else (max(0.0, tr.t_start - 30), tr.t_end + 45)
        _write_outputs(mix, Path(args.out), window)
        return 0

    if args.cmd == "set":
        tracks = _analyze_all(_collect(args.paths))
        if len(tracks) < 2:
            print("Need at least two tracks for a set.")
            return 1
        stems = not args.no_stems
        if not args.keep_order and not stems:
            tracks = [tracks[i] for i in order_set(tracks)]
        mix = build_mix(tracks, stems=stems, mood=args.mood, reorder=stems and not args.keep_order)
        print(f"\nMood: {args.mood}\nOrder: " + " | ".join(d.ta.title for d in mix.decks))
        _write_outputs(mix, Path(args.out))
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
