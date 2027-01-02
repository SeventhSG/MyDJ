"""The AI side of the MyDJ app: a sidecar process the Rust core talks to over stdin/stdout.

Protocol: one JSON object per line.
  in   {"id": 7, "cmd": "set.plan", "args": {...}}
  out  {"id": 7, "ok": true, "result": {...}}  or  {"id": 7, "ok": false, "error": "..."}
  out  {"event": "progress", "data": {...}}   (unsolicited)

Live playback: every deck of the planned set is rendered once, ahead of time, into a disk
cache (raw float32, memory mapped). Chunks of the master are summed from those decks and
limited, which takes milliseconds, and handed to the Rust core as files. The core reports
the play position; the streamer keeps CHUNK_AHEAD seconds rendered in front of it.

A request plays after the next song, so the song that is playing never changes under the
listener (that is also how a DJ takes requests).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import queue
import sys
import threading
import time
import traceback
from pathlib import Path

import numpy as np

from mydj import hardware

CHUNK_S = 10.0           # seconds per chunk handed to the player
AHEAD_S = 40.0           # keep this much audio rendered ahead of the play head
WARMUP_S = 0.5           # limiter context rendered before each chunk


def background_priority() -> None:
    """Run the calling thread below normal priority (Windows): learning songs, judging and other
    extras must never take the CPU from the thread that keeps the set playing."""
    if os.name != "nt":
        return
    try:
        import ctypes
        k = ctypes.windll.kernel32
        k.SetThreadPriority(k.GetCurrentThread(), -1)     # THREAD_PRIORITY_BELOW_NORMAL
    except Exception:  # noqa: BLE001
        pass


JUDGE_SLOTS = threading.Semaphore(1)   # one verdict at a time: many at once starved the stream


def cache_root() -> Path:
    return Path(os.getenv("LOCALAPPDATA", Path.home())) / "MyDJ" / "live"


LIVE_CAP = 2 * 1024 ** 3     # rendered decks kept on disk at most (oldest go first)


def cap_cache(keep: set[Path] = frozenset(), cap: int = LIVE_CAP) -> int:
    """Delete the oldest rendered decks until the cache is under the cap. Decks in `keep` (the
    playing set) always stay. Returns how many bytes were freed.

    Only decks are counted: chunk files wait there for the player to read them, and deleting
    one loses that stretch of audio. A deck written in the last two minutes also stays, since
    another render thread may not have recorded it in `keep` yet."""
    files = []
    fresh = time.time() - 120
    for f in cache_root().glob("deck_*.f32"):
        try:
            st = f.stat()
            if st.st_mtime > fresh:
                continue
            files.append((st.st_mtime, st.st_size, f))
        except OSError:
            pass
    total = sum(sz for _, sz, _ in files)
    freed = 0
    for _, sz, f in sorted(files):
        if total - freed <= cap:
            break
        if f in keep:
            continue
        try:
            f.unlink()
            f.with_suffix(".json").unlink(missing_ok=True)
            freed += sz
        except OSError:
            pass
    return freed


class Out:
    """Thread-safe JSON-lines writer on the real stdout. Library prints go to stderr."""

    def __init__(self, stream):
        self.stream = stream
        self.lock = threading.Lock()

    def send(self, obj: dict) -> None:
        line = json.dumps(obj, default=_jsonable)   # ASCII escapes: safe on any console encoding
        with self.lock:
            self.stream.write(line + "\n")
            self.stream.flush()

    def event(self, name: str, **data) -> None:
        self.send({"event": name, "data": data})


def _jsonable(o):
    if isinstance(o, (np.floating, np.integer)):
        return o.item()
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, Path):
        return str(o)
    raise TypeError(type(o).__name__)


# --------------------------------------------------------------------------- the session

# Decks rendering at once (each needs a few hundred MB), and how many of those are background
# workers; the rest is kept for jumps. Both follow the PC's cores and memory.
RENDER_SLOTS, BG_WORKERS = hardware.render_slots()


class Session:
    def __init__(self, out: Out):
        self.out = out
        self.compute = threading.Lock()          # one heavy job at a time (memory)
        self.tracks: dict[str, object] = {}      # path -> TrackAnalysis
        self.ctx: dict[str, object] = {}         # path -> TrackContext
        self.order: list[str] = []               # paths of the set, in play order
        self.mood = "normal"
        self.journey_moves: list[str] = []
        self.mix = None
        self.deck_files: dict[int, tuple[Path, int, int]] = {}   # deck -> (file, start sample, frames)
        self.play_t = 0.0                        # seconds, reported by the player
        self.next_chunk_t = 0.0
        self.streaming = False
        self.stream_gen = 0
        self.lock = threading.RLock()            # session state
        # Decks render in parallel (up to RENDER_SLOTS at once, never the same deck twice). The
        # background renderer uses BG_WORKERS of the slots, so a jump always finds one free.
        self.render_slots = threading.Semaphore(RENDER_SLOTS)
        self.deck_locks: dict[int, threading.Lock] = {}
        self.in_progress: set[int] = set()
        self._bg: list[threading.Thread] | None = None  # background renderers for the whole set
        self._bg_wake = threading.Event()
        self._bg_failed: dict[int, int] = {}
        self.started_at = 0.0
        self._append_q: list[str] = []           # songs to add to the end of the playing set
        self._appender: threading.Thread | None = None
        self._fp_memo: dict[tuple, str] = {}     # (path, size, mtime) -> audio fingerprint
        self._learn_q: list[str] = []            # library songs to learn while the app is idle
        self._warm_paths: tuple[str, ...] = ()
        self._warming = None
        self._learn_wake = threading.Event()
        self._learner: threading.Thread | None = None
        self.creativity = 50
        self.max_play_s = 0.0                    # full vibe mix: seconds each song plays at most (0 = off)
        self._lyrics = None
        self._optimize = False
        self._fixed: set[str] = set()            # queued songs whose place the set plan already chose
        self._recovered = set()
        self._plans: dict = {}                 # planned moves of the playing set, reused on replans
        self.genres: dict[str, str] = {}         # path -> genre, from the library's playlists
        self.focus: dict | None = None           # the deck's mood/genre focus: kind, value, mood, from (path)
        self._watch_mtimes: dict[str, float] = {}
        self.judged: dict[int, dict | None] = {}   # transition -> the judge's verdict on its render
        # Verdicts by what the transition is (songs, move, bars), so adding a song to the set
        # keeps the scores of the transitions it did not change instead of judging them again.
        self.verdicts: dict[tuple, dict] = {}
        cache_root().mkdir(parents=True, exist_ok=True)
        # Rendered decks are raw audio (about 60 MB a song) and take seconds to redo:
        # keep only the last day's, so the cache never fills the disk.
        old = time.time() - 24 * 3600
        for f in cache_root().iterdir():
            try:
                # Chunks are handed to the player once and deleted by it; any left over belong to
                # a stream that no longer exists.
                if f.is_file() and (f.name.startswith("chunk_") or f.stat().st_mtime < old):
                    f.unlink()
            except OSError:
                pass
        cap_cache()
        self._noticed = ("", 0.0)
        from . import gpu

        def step(label, kind, stage, done, total, device):
            # Which song the AI is on and how far, so a slow PC does not look like a hung one.
            out.event("song_work", path=label, kind=kind, stage=stage, i=done, n=total, device=device)

        gpu.on_step = step
        gpu.on_cpu = self.notice

    def notice(self, message: str) -> None:
        """Something is wrong with the PC (no memory, a full disk): tell the user, not on repeat."""
        last, at = self.__dict__.get("_noticed", ("", 0.0))
        if message == last and time.monotonic() - at < 600:
            return
        self._noticed = (message, time.monotonic())
        print(f"notice: {message}", file=sys.stderr, flush=True)
        self.out.event("notice", message=message)

    def _check_room(self, paths: list[str]) -> None:
        """Before a prep: is there disk space and memory to listen to the new songs? Warns, or
        raises when there is no point in starting. Songs already learned need nothing."""
        from . import stems

        new = 0
        for p in paths:
            try:
                new += not stems.vocals_path(p).exists()
            except OSError:
                pass
        room = hardware.room_for(new, stems.stems_dir())
        if room is None:
            return
        if room.stop:
            raise RuntimeError(room.message)
        self._noticed = ("", 0.0)            # asked for by hand: always say it
        self.notice(room.message)

    # ---- library

    @contextlib.contextmanager
    def _first(self, path: str):
        """While somebody waits for this song, background learning holds still and lets go of the PC."""
        from . import gpu

        done = threading.Event()

        def clear_the_way():                 # a job may only now get to the part that takes minutes
            while True:
                with self.lock:
                    wanted = list(waiting)
                gpu.make_way(*wanted)
                if done.wait(1.0):
                    return

        with self.lock:
            waiting = self.__dict__.setdefault("_waiting", [])
            waiting.append(path)
        threading.Thread(target=clear_the_way, daemon=True, name="first").start()
        try:
            yield
        finally:
            done.set()
            with self.lock:
                waiting.remove(path)

    @contextlib.contextmanager
    def _turn(self, first: bool = False):
        """The one heavy job at a time. Work for a waiting song goes in front of the rest."""
        while True:
            while not first and self.__dict__.get("_waiting"):
                time.sleep(0.1)
            self.compute.acquire()
            if first or not self.__dict__.get("_waiting"):
                break
            self.compute.release()
        try:
            yield
        finally:
            self.compute.release()

    def analyze(self, paths: list[str], first: bool = False) -> list[dict]:
        from .analysis import analyze_file
        from .gpu import LowMemory, Preempted, low_memory
        from .onnxrt import out_of_memory
        from .planner_vocal import load_context

        out = []
        for i, p in enumerate(paths):
            self.out.event("progress", task="analyze", i=i, n=len(paths), path=p)
            while True:
                try:
                    with self._turn(first):
                        ta = self.tracks.get(p) or analyze_file(p)
                        self.tracks[p] = ta
                        if p not in self.ctx:
                            self.ctx[p] = load_context(ta)
                    out.append(track_info(ta))
                except Preempted:
                    continue                 # a requested song went first: this one starts again
                except Exception as e:  # noqa: BLE001 - one bad file must not stop the library
                    # No memory or no disk left: the next song would fail the same way, so stop and say it.
                    if isinstance(e, LowMemory):
                        raise
                    if out_of_memory(e):
                        raise low_memory(repr(e)) from e
                    print(f"analyze: {Path(p).name} failed: {e!r}", file=sys.stderr, flush=True)
                    out.append({"path": p, "title": Path(p).stem, "error": str(e)})
                break
        self.out.event("progress", task="analyze", i=len(paths), n=len(paths), path=None)
        return out

    def analyze_first(self, paths: list[str]) -> list[dict]:
        """For songs somebody asked for: in front of everything that is only being learned."""
        t = time.time()
        with self._first(paths[0]):
            r = self.analyze(paths, first=True)
        print(f"request: learned in {time.time() - t:.1f} s", file=sys.stderr, flush=True)
        return r

    def learn_later(self, paths: list[str]) -> None:
        """Queue library songs to analyse in the background, so a set made from them later
        preps in seconds. Runs only while nothing plays or renders, one song at a time."""
        with self.lock:
            from .setprep import transcriptions
            self._warm_paths = tuple(dict.fromkeys(paths))
            self._lyrics = transcriptions(self, self._warm_paths)
            self._warming = None
            known = set(self._learn_q)
            self._learn_q += [p for p in paths if p not in self.ctx and p not in known]
            if self._learner is None or not self._learner.is_alive():
                self._learner = threading.Thread(target=self._learn_loop, daemon=True, name="learn")
                self._learner.start()
        self._learn_wake.set()

    def prune_cache(self, folders: list[str], files: list[str]) -> int:
        """Delete the vocal stems and analysis of songs no longer in the library. Skipped when
        a library folder is missing (an unplugged drive is not a removed song) or nothing was
        found. Songs in the playing set are always kept. Returns how many files were deleted."""
        from .analysis import fingerprint
        from .stems import stems_dir

        if not files or not all(Path(f).is_dir() for f in folders):
            return 0
        # A song taken out of the library may come back (a folder removed by mistake, a playlist
        # moved): its stems took minutes of GPU time, so only files untouched for a month go.
        old = time.time() - 30 * 24 * 3600
        keep: set[str] = set()
        with self.lock:
            paths = set(files) | set(self.order)
        for p in paths:
            try:
                st = Path(p).stat()
                k = (p, st.st_size, st.st_mtime)
                if k not in self._fp_memo:
                    self._fp_memo[k] = fingerprint(Path(p).resolve())
                keep.add(self._fp_memo[k])
            except OSError:
                pass
        if not keep:
            return 0
        gone = 0
        ana = Path(os.getenv("LOCALAPPDATA", Path.home())) / "MyDJ" / "analysis"
        for d in (stems_dir(), ana):
            if not d.is_dir():
                continue
            for f in d.iterdir():
                fp = f.name.split("_")[0].split(".")[0]
                if len(fp) == 32 and fp not in keep:
                    try:
                        if f.stat().st_mtime > old:
                            continue
                        f.unlink()
                        gone += 1
                    except OSError:
                        pass
        return gone

    def _prefetch_next(self, current: str) -> None:
        """Split the next queued song's vocals on the GPU while the CPU analyses this one, so
        the graphics card works steadily instead of in bursts."""
        from . import stems

        with self.lock:
            q = [p for p in self._learn_q if p != current]
            nxt = q[0] if q else None
            busy = getattr(self, "_prefetch", None)
        if nxt is None or (busy is not None and busy.is_alive()) or not hardware.can_prefetch():
            return
        try:
            if stems.vocals_path(nxt).exists():
                return
        except OSError:
            return

        def run():
            try:
                stems.separate_vocals(nxt)
            except Exception:  # noqa: BLE001 - the learner retries it in order
                pass

        self._prefetch = threading.Thread(target=run, daemon=True, name="prefetch")
        self._prefetch.start()

    def _idle(self) -> bool:
        return not self.streaming and not self.in_progress

    def _warm_step(self):
        from . import livemix
        from .ordercache import warm_pairs

        if not hasattr(livemix, "order_score"):
            with self.lock:
                self._warm_paths = ()     # nothing to warm: left in place, the loop never rests or reads lyrics
            return False     # pair warming belongs to the tuned planner; the 0.5.1 one does not use it

        with self.lock:
            if self._warming is None:
                paths = [p for p in self._warm_paths if p in self.ctx]
                self._warm_paths = ()
                self._warming = warm_pairs([self.ctx[p] for p in paths], self._genres(paths))
            work = self._warming
        try:
            return next(work)
        except StopIteration:
            pass
        except Exception:
            traceback.print_exc(file=sys.stderr)
        with self.lock:
            if self._warming is work:
                self._warming = None
        return False

    def _learn_loop(self) -> None:
        from .analysis import analyze_file
        from .gpu import LowMemory, Preempted
        from .onnxrt import out_of_memory
        from .planner_vocal import load_context

        background_priority()

        while True:
            # A new PC downloads the AI models in the background: keep the queue until they are
            # there, instead of failing every song.
            if not hardware.models_ready():
                time.sleep(5)
                continue
            with self.lock:
                self._learn_q = [p for p in self._learn_q if p not in self.ctx]
                p = self._learn_q[0] if self._learn_q else None
                lyrics = self._lyrics if not (p or self._warm_paths or self._warming) else None
                wait = p is None and not (self._warm_paths or self._warming or lyrics)
                if wait:
                    self._learn_wake.clear()
            if wait:
                self._learn_wake.wait(60)
                continue
            if lyrics and self._idle() and not self._held() and not self.__dict__.get("_waiting") and not self.compute.locked():
                if next(lyrics, None) is None:
                    with self.lock:
                        if self._lyrics is lyrics:
                            self._lyrics = None
                continue
            if lyrics or self._held() or self.__dict__.get("_waiting") or not self._idle() or not self.compute.acquire(blocking=False):
                time.sleep(2)                    # the user comes first
                continue
            if p is None:
                try:
                    worked = self._warm_step()
                finally:
                    self.compute.release()
                if worked:
                    time.sleep(0.1)
                continue
            self._prefetch_next(p)
            short, again = None, False
            try:
                ta = self.tracks.get(p) or analyze_file(p)
                self.tracks[p] = ta
                self.ctx[p] = load_context(ta)   # includes the vocal split, the slow part
            except Preempted:
                again = True
            except Exception as e:  # noqa: BLE001 - a bad file is reported when it is used
                if isinstance(e, LowMemory) or out_of_memory(e):
                    short = str(e) if isinstance(e, LowMemory) else hardware.low_memory_text()
            finally:
                self.compute.release()
                with self.lock:
                    if short is None and not again and p in self._learn_q:
                        self._learn_q.remove(p)
                    left = len(self._learn_q)
            if short is not None:            # the song stays queued: try again when the PC had time to recover
                self.notice(short)
                time.sleep(120)
                continue
            self.out.event("progress", task="learn", left=left)

    # ---- the cache

    def clear_cache(self) -> dict:
        """Delete what MyDJ can make again (see cachefolder.py). Refused while anything uses it."""
        from . import cachefolder

        with self.lock:
            if self.mix is not None or self.streaming or self.in_progress:
                raise ValueError("A set is on the decks. Take it off first (Reset decks), then clear the cache.")
            if any(self.__dict__.get("running", {}).values()):
                raise ValueError("MyDJ is importing, exporting, downloading or making a video. Clear the cache when that is done.")
            self._clearing = time.monotonic()        # the learner starts no new song from here on
            self._clear_on = True
        done = False
        try:
            pre = getattr(self, "_prefetch", None)
            if (pre is not None and pre.is_alive()) or not self.compute.acquire(timeout=3):
                raise ValueError("MyDJ is listening to a song. It pauses after this one: try again in a minute or two.")
            try:
                with self.lock:
                    if self.mix is not None:
                        raise ValueError("A set is on the decks. Take it off first (Reset decks), then clear the cache.")
                    self.tracks.clear()
                    self.ctx.clear()
                    self._warming, self._warm_paths, self._lyrics = None, (), None
                r = cachefolder.clear(os.path.exists(".models"))
                print(f"cache cleared: {r}", file=sys.stderr, flush=True)
                done = True
                return r
            finally:
                self.compute.release()
        finally:
            self._clear_on = False
            if done:
                self._clearing = None

    def _held(self) -> bool:
        """A clear is under way, or was refused moments ago and is about to be tried again."""
        at = self.__dict__.get("_clearing")
        return at is not None and time.monotonic() - at < 180

    # ---- planning

    def _genres(self, order: list[str]) -> list[str]:
        return [self.genres.get(p, "") for p in order]

    def _moods(self, order: list[str]) -> list[str | None] | None:
        """Mood per transition: the focus's mood from the song where the focus began, the set's before."""
        f = self.focus
        k = order.index(f["from"]) if f and f.get("mood") and f.get("from") in order else len(order)
        keep = {(a, b): tr.plan.extra.get("mood") for a, b, tr in
                zip(self.order, self.order[1:], self.mix.transitions)} if self.mix else {}
        def planned(i):
            return self.journey_moves[min(i, len(self.journey_moves) - 1)] if self.journey_moves else None

        return [(keep.get((a, b)) or planned(i)) if i < k else f["mood"]
                for i, (a, b) in enumerate(zip(order, order[1:]))]

    FOCUS_MOOD = {"sad": "chill", "chill": "chill", "groove": "normal", "hype": "hype"}

    def focus_set(self, kind: str, value: str) -> dict:
        """Regroup what is still to come around a mood (sad, chill, groove, hype) or a genre: the
        songs that fit play next, the rest wait at the end. The playing song and the next one
        (once it is close) never change. kind "off" clears the focus and keeps the order."""
        from .genre import fill as fill_genres, genre_gap, vibe
        from .livemix import build_live_mix, plan_order
        from .mood import track_energy

        with self.lock:
            if self.mix is None:
                raise ValueError("Start a set first, then pick a focus for what comes next.")
            now = self.play_t
            cur = max([i for i, d in enumerate(self.mix.decks) if d.g_start <= now] or [0])
            nxt = cur + 1
            if nxt < len(self.mix.decks) and self.mix.decks[nxt].g_start - now < self.REQUEST_LEAD_S:
                nxt += 1
            order = list(self.order)
            head, tail = order[:nxt + 1], order[nxt + 1:]
            mood = self.mood
        if kind == "off":
            with self.lock:
                self.focus = None
            fit, rest = tail, []
        else:
            tracks = [self.tracks[p] for p in order]
            ctx = [self.ctx[p] for p in order]
            if kind == "vibe":
                if value not in self.FOCUS_MOOD:
                    raise ValueError("The vibe is sad, chill, groove or hype")
                en = track_energy(tracks) if len(tracks) > 1 else np.zeros(len(tracks))
                tag = {p: vibe(self.tracks[p], self.ctx[p].vm, float(en[i])) for i, p in enumerate(order)}
                near = {"sad": ("chill",), "chill": ("sad",), "groove": (), "hype": ()}[value]
                fit = [p for p in tail if tag[p] == value]
                close = [p for p in tail if tag[p] in near]
            elif kind == "genre":
                gs = dict(zip(order, fill_genres(tracks, ctx, self._genres(order))))
                fit = [p for p in tail if gs[p].lower() == value.lower()]
                close = [p for p in tail if p not in fit and genre_gap(gs[p], value) == 0]
            else:
                raise ValueError("Focus on a vibe or a genre")
            fit = fit + close
            rest = [p for p in tail if p not in fit]
            if len(fit) >= 3:
                with self.compute:
                    idx = plan_order([self.tracks[p] for p in fit], [self.ctx[p] for p in fit],
                                     self.FOCUS_MOOD.get(value, mood) if kind == "vibe" else mood,
                                     log=lambda *_: None, genres=self._genres(fit), parallel=True)
                fit = [fit[i] for i in idx]
            with self.lock:
                self.focus = {"kind": kind, "value": value, "from": head[-1],
                              "mood": self.FOCUS_MOOD.get(value) if kind == "vibe" else None}
        order = head + fit + rest
        tracks, ctx = [self.tracks[p] for p in order], [self.ctx[p] for p in order]
        with self.compute:
            mix = build_live_mix(tracks, ctx, mood, reuse=self._plans, genres=self._genres(order),
                                 moods=self._moods(order), creativity=self.creativity, **self._whole(order))
        with self.lock:
            self.order = order
            self._adopt(mix)
        cur = max([i for i, d in enumerate(self.mix.decks) if d.g_start <= self.play_t] or [0])
        self.prerender(cur, 3)
        return {**self._tl(self.mix),
                "focus": {"kind": kind, "value": value, "next": len(fit), "later": len(rest)}}

    def plan(self, paths: list[str], mood: str, keep_order: bool, genres: dict | None = None,
             creativity: int = 50, vibe_mix: bool = False, journey=None) -> dict:
        from .livemix import VIBE_MIX_S, build_live_mix, plan_order

        from .setprep import take
        from .mood import MOODS, journey_moods, parse_journey
        curve = parse_journey(journey)
        if type(creativity) is not int or not 0 <= creativity <= 100:
            raise ValueError("Creativity must be an integer from 0 to 100.")
        if mood != "auto" and mood not in MOODS:
            raise ValueError("Unknown mood")
        paths = list(dict.fromkeys(paths))
        tags = dict(genres or {})
        # Commit the whole timeline once. Render workers can then run ahead without
        # an append replacing the decks under an active render.
        missing = [p for p in paths if p not in self.ctx]
        if missing:
            self._check_room(missing)
            why = {r["path"]: r.get("error") for r in self.analyze(missing)}
        # A damaged or missing file is left out; the set is made from the rest.
        skipped = [{"path": p, "title": Path(p).stem, "error": why.get(p) or "could not be read"} for p in paths if p not in self.ctx]
        paths = [p for p in paths if p in self.ctx]
        if len(paths) < 2:
            if skipped:
                raise ValueError(f"A set needs two songs that work. MyDJ could not read {skipped[0]['title']}"
                                 + (f" and {len(skipped) - 1} more" if len(skipped) > 1 else "") + f": {skipped[0]['error']}")
            raise ValueError("A set needs at least two songs.")
        fast = len(paths) > 5
        moves = journey_moods(curve, len(paths))
        if fast and not keep_order:
            paths = take(paths, self.ctx, tags, mood, len(paths), journey=curve)
        self.genres = tags
        with self.compute:
            tracks = [self.tracks[p] for p in paths]
            ctx = [self.ctx[p] for p in paths]
            if not keep_order and not fast:
                idx = plan_order(tracks, ctx, mood, log=lambda *_: None, genres=self._genres(paths),
                                 parallel=True, journey=curve)
                tracks, ctx, paths = [tracks[i] for i in idx], [ctx[i] for i in idx], [paths[i] for i in idx]
            # The whole order is chosen now. Only the opening songs get their moves before the set
            # can start; the rest keep their places and are planned in the background, in order.
            head = paths[:self.HORIZON]
            plans = {}
            max_play = VIBE_MIX_S if vibe_mix else 0.0
            mix = build_live_mix(tracks[:len(head)], ctx[:len(head)], mood, reuse=plans,
                                 genres=self._genres(head), creativity=creativity, set_length=len(paths), pool=tracks,
                                 max_play_s=max_play, moods=moves[:len(head) - 1] or None)
        with self.lock:
            self._plans, self.focus, self.creativity = plans, None, creativity
            self.max_play_s = max_play
            self.journey_moves = moves
            self._append_q = paths[len(head):]
            self._fixed = set(self._append_q)
            self._optimize = not keep_order
            self._recovered = set()
            self.play_t = 0.0
            self.order, self.mood = head, mood
            self._adopt(mix)
            if self._append_q and (self._appender is None or not self._appender.is_alive()):
                self._appender = threading.Thread(target=self._append_loop, daemon=True, name="append")
                self._appender.start()
            pending = len(self._append_q)
            tl = self._tl(mix)
        self.prerender()
        return {**tl, "pending": pending, "skipped": skipped}

    HORIZON = 6       # songs planned before a set can start; the rest join in the background
    CHUNK = 8         # queued songs planned per background step
    APPEND_TRIES = 3  # failed adds of one song before it is given up on (with a toast)

    def _whole(self, order: list[str]) -> dict:
        """The set a replan belongs to: the songs placed so far plus the queued ones, so energy
        and the arc position match the whole set however much of it is planned yet."""
        pool = [self.tracks[p] for p in dict.fromkeys(order + list(self._append_q)) if p in self.tracks]
        # The full vibe mix carries into every replan: added songs, requests, focus, moves.
        return {"pool": pool, "set_length": len(pool), "max_play_s": self.__dict__.get("max_play_s", 0.0)}

    def _tl(self, mix) -> dict:
        """The timeline plus the songs still waiting for their moves, so the queue shows whole."""
        return {**timeline(mix, self.ctx, self.genres), "queue": self._queue_info(),
                "custom_energy": bool(self.journey_moves)}

    def _queue_info(self) -> list[dict]:
        """Songs waiting to join the set, in the order they will play. Call with the lock held."""
        out = []
        placed = set(self.order)
        for p in self._append_q:
            if p in placed:
                continue
            ta = self.tracks.get(p)
            out.append({"path": p, "title": ta.title if ta else Path(p).stem,
                        "bpm": round(ta.bpm, 1) if ta else None, "key": ta.camelot_str if ta else None})
        return out

    def append_later(self, paths: list[str]) -> int:
        """Queue songs for the end of the playing set; each is learned, then added on its own,
        so a party set can grow forever. Returns how many are waiting."""
        with self.lock:
            if self.mix is None:
                raise ValueError("No set is playing.")
            have = set(self.order) | set(self._append_q)
            self._append_q += [p for p in dict.fromkeys(paths) if p not in have]
            n = len(self._append_q)
            if self._appender is None or not self._appender.is_alive():
                self._appender = threading.Thread(target=self._append_loop, daemon=True, name="append")
                self._appender.start()
        return n

    def _append_loop(self) -> None:
        from .gpu import LowMemory
        from .livemix import build_live_mix

        background_priority()
        while True:
            with self.lock:
                if not self._append_q or self.mix is None:
                    self._append_q.clear()
                    self._appender = None
                    return
                from .setprep import take
                plans = self._plans
                ready = [p for p in self._append_q if p in self.ctx and p not in self.order]
                run = []                       # the set plan already placed these: keep that order
                for p in self._append_q:
                    if p not in self._fixed or p not in self.ctx or len(run) >= self.CHUNK:
                        break
                    if p not in self.order:
                        run.append(p)
                if run:
                    batch = run
                elif ready and self._optimize:
                    batch = take(ready, self.ctx, self.genres, self.mood, 5, previous=self.order[-1],
                                 position=len(self.order), total=len(self.order) + len(self._append_q))
                else:
                    batch = [self._append_q[0]]
                path = batch[0]
            try:
                if path not in self.ctx:
                    self.analyze([path])
                if path not in self.ctx:
                    raise RuntimeError("could not be analyzed")   # was a silent drop
                if path in self.ctx:
                    with self.lock:
                        if plans is not self._plans or self.mix is None:
                            continue
                        before = self.mix
                        order = self.order + [p for p in batch if p not in self.order]
                        tracks, ctx, mood = [self.tracks[p] for p in order], [self.ctx[p] for p in order], self.mood
                    with self._turn():
                        mix = build_live_mix(tracks, ctx, mood, reuse=plans, genres=self._genres(order),
                                             moods=self._moods(order), creativity=self.creativity, **self._whole(order))
                    with self.lock:
                        if self.mix is not before:
                            print(f"append: the set changed during the build, {len(batch)} song(s) retried",
                                  file=sys.stderr, flush=True)
                            batch = []
                            continue
                        print(f"append: +{len(order) - len(self.order)} song(s), set is {len(order)}, "
                              f"{len(self._append_q) - len(batch)} waiting", file=sys.stderr, flush=True)
                        self.order = order
                        self._adopt(mix)
                        tl = self._tl(self.mix)
                        cur = max([i for i, d in enumerate(self.mix.decks) if d.g_start <= self.play_t] or [0])
                    self.prerender(cur, 3)
                    self.out.event("timeline", **tl)
            except Exception as e:  # retry a failed batch one song at a time
                print(f"append: batch of {len(batch)} failed at {Path(path).name}: {e!r}\n"
                      f"{traceback.format_exc(limit=6)}", file=sys.stderr, flush=True)
                if isinstance(e, LowMemory):
                    # Not the song's fault: say it once, let the PC recover, and keep the song.
                    self.notice(str(e))
                    with self.lock:
                        if plans is self._plans and path in self._append_q:
                            self._append_q = [p for p in self._append_q if p != path] + [path]
                    batch = []
                    time.sleep(30)
                elif len(batch) > 1:
                    with self.lock:
                        self._optimize = False
                        self._fixed = set()
                    batch = []
                else:
                    # A song is only given up on after a few tries; before that it goes to the
                    # back of the queue, so one bad moment (a reload, a busy machine) loses nothing.
                    tries = self.__dict__.setdefault("_append_tries", {})
                    tries[path] = tries.get(path, 0) + 1
                    if tries[path] < self.APPEND_TRIES:
                        with self.lock:
                            if plans is self._plans and path in self._append_q:
                                self._append_q = [p for p in self._append_q if p != path] + [path]
                        batch = []
                        time.sleep(2)
                    else:
                        self.out.event("progress", task="append_failed", path=path, error=str(e))
            finally:
                with self.lock:
                    if plans is self._plans:
                        self._append_q = [p for p in self._append_q if p not in batch]
                    left = len(self._append_q)
            self.out.event("progress", task="append", left=left)

    REQUEST_LEAD_S = 75.0   # time a requested song needs before it plays: replan and render

    def request(self, path: str) -> dict:
        """Put a song in the set right after the next one, or later if it could not be ready in time,
        and replan from there."""
        from .livemix import build_live_mix

        t0 = time.time()
        with self.__dict__.setdefault("_requests", threading.Lock()), self._first(path):
            if path not in self.ctx:
                row = self.analyze([path], first=True)[0]
                if path not in self.ctx:
                    raise ValueError(f"MyDJ could not learn this song: {row.get('error') or 'unknown reason'}")
            t1 = time.time()
            early = True                      # behind the next song even when that one is about to start
            for _ in range(6):
                with self.lock:
                    if self.mix is None:
                        raise ValueError("No set is playing.")
                    before, plans, now = self.mix, self._plans, self.play_t
                    decks = before.decks
                    cur = max([i for i, d in enumerate(decks) if d.g_start <= now] or [0])
                    nxt = cur + 1
                    # The next song once it is close: its audio is rendered or on its way to the player.
                    close = nxt < len(decks) and decks[nxt].g_start - now < self.REQUEST_LEAD_S
                    if close and not early:
                        nxt += 1
                    if path in self.order[: nxt + 1]:
                        after = self.order.index(path) - cur
                        if after < 0:
                            raise ValueError("This song has already played in this set.")
                        # Already playing or coming up next: nothing to move.
                        return {**self._tl(before), "request": {"after": after}}
                    order = [p for p in self.order if p != path]
                    at = min(nxt + 1, len(order))
                    # Its slot starts when the song now at that slot starts; push it back a song at a
                    # time until there is enough lead to render it (learning it was done above).
                    while at < len(order) and at < len(decks) and decks[at].g_start - now < self.REQUEST_LEAD_S:
                        at += 1
                    after = at - cur          # 1 = right after the playing song
                    order.insert(at, path)
                    tracks, ctx = [self.tracks[p] for p in order], [self.ctx[p] for p in order]
                    mood, mine = self.mood, plans.copy()
                with self._turn(first=True):
                    mix = build_live_mix(tracks, ctx, mood, reuse=mine, genres=self._genres(order),
                                         moods=self._moods(order), creativity=self.creativity, **self._whole(order))
                if close and early and not self._ready_ahead(before, mix, now + self.REQUEST_LEAD_S):
                    early = False             # it would change what is already on its way: one song later
                    continue
                with self.lock:
                    if self.mix is not before or plans is not self._plans:
                        continue              # a queued song joined, or a new set: place it in that one
                    if close and early and not self._seamless(before, mix):
                        early = False
                        continue
                    plans.update(mine)
                    self.order = order
                    self._adopt(mix)
                    cur = max([i for i, d in enumerate(mix.decks) if d.g_start <= self.play_t] or [0])
                    tl = self._tl(mix)
                break
            else:
                raise ValueError("The set kept changing. Ask for the song again.")
            self.prerender(cur, 3)
        print(f"request: learned in {t1 - t0:.1f} s, placed in {time.time() - t1:.1f} s, {after} songs ahead", file=sys.stderr, flush=True)
        return {**tl, "request": {"after": after}}

    def _changed(self, old, new, until: float) -> list[int]:
        """The decks of a new plan that sound before `until` and are not the same as in the old one."""
        def start(d):
            return min([d.g_start] + [x.start for x in (*d.loops, *d.platters)])

        return [i for i, d in enumerate(new.decks) if start(d) < until and
                (i >= len(old.decks) or old.decks[i].g_start != d.g_start or _deck_key(old.decks[i]) != _deck_key(d))]

    def _ready_ahead(self, old, new, until: float) -> bool:
        """Render the new version of what plays soon before the plan is swapped, so nothing waits."""
        for i in self._changed(old, new, until):
            if i >= len(old.decks) or old.decks[i].ta is not new.decks[i].ta:
                return False
            self._prepare_file(i, new.decks[i], trial=True)
        return True

    def _seamless(self, old, new) -> bool:
        """Whether the swap changes nothing up to where audio was already handed to the player:
        there the old and the new render of a song must be the same, sample for sample. Lock held."""
        from .render import SR

        limit = (max(self.play_t, self.next_chunk_t) if self.streaming else self.play_t) + 2.0
        for i in self._changed(old, new, limit):
            f = deck_file(new.decks[i])
            if i not in self.deck_files or not f.exists() or not f.with_suffix(".json").exists():
                return False
            (fa, sa, na), (fb, sb, nb) = self.deck_files[i], _deck_meta(f, new.decks[i])
            lo, hi = max(sa, sb, int((limit - 15) * SR)), min(int(limit * SR), sa + na, sb + nb)
            if sa != sb:
                return False
            if hi <= lo:
                continue
            a = np.memmap(fa, dtype=np.float32, mode="r", shape=(na, 2))
            b = np.memmap(fb, dtype=np.float32, mode="r", shape=(nb, 2))
            same = np.abs(a[lo - sa:hi - sa] - b[lo - sb:hi - sb]).max() < 1e-3
            del a, b
            if not same:
                return False
        return True

    def clear(self) -> None:
        """Take everything off the decks: stop the music, forget the set and the songs waiting to
        join it. Learned songs and rendered audio stay cached."""
        self.stop_stream()
        with self.lock:
            self.mix = None
            self.order = []
            self.deck_files = {}
            self._append_q.clear()
            self._fixed = set()
            self._plans = {}
            self._bg_failed = {}
            self.play_t = 0.0
            self.focus = None

    def _adopt(self, mix) -> None:
        """Take a new plan; keep rendered decks whose plan did not change."""
        self._bg_failed = {}
        old = {k: v for k, v in self.deck_files.items()}
        self.mix = mix
        self.deck_files = {}
        for i, d in enumerate(mix.decks):
            f = deck_file(d)
            if f.exists() and f.with_suffix(".json").exists():
                try:
                    self.deck_files[i] = _deck_meta(f, d)
                except (OSError, ValueError, KeyError):
                    pass
        for f, _, _ in old.values():
            if f not in [v[0] for v in self.deck_files.values()]:
                f.unlink(missing_ok=True)
                f.with_suffix(".json").unlink(missing_ok=True)
        self._carry_verdicts()
        for i in list(self.deck_files):
            self._judge_ready(i)

    def _upgrade(self) -> None:
        """Attributes added since this session started (serve.py swapped in live): defaults."""
        self.__dict__.setdefault("verdicts", {})
        self.__dict__.setdefault("creativity", 50)
        self.__dict__.setdefault("_lyrics", None)
        self.__dict__.setdefault("_optimize", False)
        self.__dict__.setdefault("_fixed", set())
        self.__dict__.setdefault("_recovered", set())
        self.__dict__.setdefault("_warm_paths", ())
        self.__dict__.setdefault("_warming", None)
        self.__dict__.setdefault("max_play_s", 0.0)
        self.__dict__.setdefault("journey_moves", [])

    # ---- the judge

    @staticmethod
    def _tr_id(mix, k: int) -> tuple:
        """What transition k is, independent of where it sits in the set."""
        tr = mix.transitions[k]
        p = tr.plan
        return (mix.decks[tr.a].ta.fingerprint, mix.decks[tr.b].ta.fingerprint, p.technique,
                int(p.a_start_bar), int(p.b_start_bar), getattr(p, "flavor", ""))

    def _carry_verdicts(self) -> None:
        """A new set (a song added or moved): keep every verdict whose transition is unchanged,
        under its new number, and tell the UI. Only new or changed transitions are judged."""
        with self.lock:
            mix = self.mix
            self.judged = {}
            if mix is None:
                return
            carried = []
            for k in range(len(mix.transitions)):
                v = self.verdicts.get(self._tr_id(mix, k))
                if v is not None:
                    self.judged[k] = v
                    carried.append((k, v))
        for k, v in carried:
            self.out.event("judged", index=k, move=mix.transitions[k].plan.technique, score=v["score"],
                           grade=v["grade"], verdict=v["verdict"], notes=v["notes"][:3])

    def _judge_ready(self, i: int) -> None:
        """Judge every transition whose two decks are now rendered (once each, in the background)."""
        with self.lock:
            mix, metas = self.mix, dict(self.deck_files)
            if mix is None:
                return
            todo = [k for k, tr in enumerate(mix.transitions)
                    if i in (tr.a, tr.b) and tr.a in metas and tr.b in metas and k not in self.judged]
            for k in todo:
                self.judged[k] = None
        for k in todo:
            threading.Thread(target=self._judge_one, args=(mix, k, metas), name=f"judge-{k}", daemon=True).start()

    def _judge_one(self, mix, k: int, metas: dict) -> None:
        background_priority()
        with JUDGE_SLOTS:
            self._judge_one_now(mix, k, metas)

    @staticmethod
    def _score(mix, k, metas):
        from .judge import judge
        from .movequality import judge_plan
        from .render import SR
        tr = mix.transitions[k]
        w0, w1 = max(0.0, tr.t_start - 12.0), tr.t_end + 20.0
        a0, a1 = int(w0 * SR), int(w1 * SR)
        ys = []
        for d in (tr.a, tr.b):
            f, s0, n = metas[d]
            y = np.zeros((2, a1 - a0), np.float32)
            lo, hi = max(a0, s0), min(a1, s0 + n)
            if hi > lo:
                mm = np.memmap(f, dtype=np.float32, mode="r", shape=(n, 2))
                y[:, lo - a0:hi - a0] = mm[lo - s0:hi - s0].T
                del mm
            ys.append(y)
        p = tr.plan
        v = judge(ys[0], ys[1], w0, tr.t_start, tr.t_end, tech=p.technique, t_drop=p.extra.get("t_drop"),
                  key_distance=p.key_distance)
        return judge_plan(v, p)

    def _judge_one_now(self, mix, k: int, metas: dict) -> None:
        from .judge import record

        try:
            tr = mix.transitions[k]
            p = tr.plan
            v = self._score(mix, k, metas)
            with self.lock:
                self.verdicts[self._tr_id(mix, k)] = v
                if self.mix is not mix:
                    # The set changed while this ran: the verdict still counts if the same
                    # transition is in the new set (a song added further along).
                    now = self.mix
                    tid = self._tr_id(mix, k)
                    k = next((j for j in range(len(now.transitions)) if self._tr_id(now, j) == tid), -1) if now else -1
                    if k < 0:
                        return
                self.judged[k] = v
                judged_mix = self.mix
            self.out.event("judged", index=k, move=p.technique, score=v["score"], grade=v["grade"],
                           verdict=v["verdict"], notes=v["notes"][:3])
            A, B = mix.decks[tr.a].ta, mix.decks[tr.b].ta
            record(A.fingerprint, B.fingerprint, p.technique, p.extra.get("mood", self.mood), v, source="live")
            if v["score"] < 65 and p.extra.get("backups") and not p.extra.get("manual_choice"):
                self._recover(judged_mix, k, v["score"])
        except Exception as e:  # noqa: BLE001 - a verdict is a nice extra, never a reason to stop
            print(f"judge {k} failed: {e}", file=sys.stderr)

    def _recover(self, mix, k, score):
        with self.lock:
            if not mix or self.mix is not mix or k >= len(mix.transitions):
                return
            pair = tuple(self.order[k:k + 2])
            if pair in self._recovered or mix.transitions[k].plan.extra.get("manual_choice"):
                return
            self._recovered.add(pair)
        for move in mix.transitions[k].plan.extra.get("backups", ()):
            try:
                if self.change_move(k, move, mix, score):
                    return
            except ValueError:
                continue

    def change_move(self, k, move, original, old_score=None):
        """Keep the live plan until a replacement is ready and still has enough lead."""
        from .livemix import build_live_mix
        with self.lock:
            if original is None or self.mix is not original or type(k) is not int or not 0 <= k < len(original.transitions):
                raise ValueError("The queue changed. Choose a move again.")
            tr = original.transitions[k]
            if not isinstance(move, str) or move not in (
                    *tr.plan.extra.get("alternatives", ()), *(tr.plan.extra.get("backups", ()) if old_score is not None else ())):
                raise ValueError("That move is unavailable.")
            order, plans = list(self.order), self._plans.copy()
            mood, moods = self.mood, self._moods(order)
            tags, creativity = self._genres(order), self.creativity
        with self.compute:
            candidate = build_live_mix([self.tracks[p] for p in order], [self.ctx[p] for p in order],
                                       mood, plans, tags, moods, creativity, (k, move), **self._whole(order))
        def safe():
            if self.mix is not original:
                return False
            if not self.streaming and self.play_t <= 0:
                return True
            limit = max(self.play_t + self.REQUEST_LEAD_S, self.next_chunk_t + 2)
            for a, b in zip(original.decks, candidate.decks):
                start = min([a.g_start, b.g_start] + [x.start for x in (*a.loops, *b.loops)])
                if start < limit and (a.g_start != b.g_start or _deck_key(a) != _deck_key(b)):
                    return False
            return True

        with self.lock:
            if not safe():
                return False
        if old_score is not None:
            metas = {}
            for i in (tr.a, tr.b):
                d = candidate.decks[i]
                with self.lock:
                    lk = self.deck_locks.setdefault(i, threading.Lock())
                with lk:
                    metas[i] = _deck_meta(self._prepare_file(i, d, trial=True), d)
            verdict = self._score(candidate, k, metas)
            # Good, or at least far better than what would have played.
            if verdict["score"] < min(max(70, old_score + 8), old_score + 20):
                return False
        else:
            candidate.transitions[k].plan.extra["manual_choice"] = True
        with self.lock:
            if not safe():
                return False
            if old_score is not None:
                candidate.transitions[k].plan.extra.pop("manual_choice", None)
                candidate.transitions[k].plan.reasons.insert(0, "A higher-scoring replacement for a weak transition")
            self._plans.update(plans)
            self._adopt(candidate)
            self.out.event("timeline", **self._tl(candidate))
            self.out.event("progress", task="rendered", ready=sorted(self.deck_files))
        self.prerender()
        return True

    # ---- rendering

    def prerender(self, *_ignored) -> None:
        """Wake the background renderer: it renders the whole set, nearest to the play position first."""
        with self.lock:
            self._bg = [t for t in (self._bg or []) if t.is_alive()]
            while len(self._bg) < BG_WORKERS:
                t = threading.Thread(target=self._render_all, name=f"render-{len(self._bg)}", daemon=True)
                t.start()
                self._bg.append(t)
        self._bg_wake.set()

    def _next_to_render(self) -> int | None:
        """The unrendered deck to do next: the one playing at play_t, then the ones after it, then earlier ones."""
        with self.lock:
            if self.mix is None:
                return None
            decks = self.mix.decks
            cur = max([i for i, d in enumerate(decks) if d.g_start <= self.play_t] or [0])
            order = list(range(cur, len(decks))) + list(range(cur - 1, -1, -1))
            for i in order:
                if i not in self.deck_files and i not in self.in_progress and self._bg_failed.get(i, 0) < 2:
                    return i
        return None

    def _render_all(self) -> None:
        while True:
            self._bg_wake.clear()
            i = self._next_to_render()
            if i is None:
                self._bg_wake.wait()
                continue
            try:
                self.render_deck(i)
            except Exception as e:  # the stream also renders on demand; keep going with the rest
                print(f"background render {i} failed: {e}", file=sys.stderr)
                self._bg_failed[i] = self._bg_failed.get(i, 0) + 1
                time.sleep(2)

    def render_deck(self, i: int) -> None:
        with self.lock:
            lk = self.deck_locks.setdefault(i, threading.Lock())
            self.in_progress.add(i)
        try:
            with lk:
                self._render_deck(i)
        finally:
            with self.lock:
                self.in_progress.discard(i)
        with self.lock:
            ready = sorted(self.deck_files)
        self.out.event("progress", task="rendered", deck=i, ready=ready)
        self._judge_ready(i)

    def _render_deck(self, i: int) -> None:
        with self.lock:
            if i in self.deck_files or self.mix is None or i >= len(self.mix.decks):
                return
            d = self.mix.decks[i]
        f = self._prepare_file(i, d)
        with self.lock:
            if self.mix is not None and i < len(self.mix.decks) and self.mix.decks[i] is d:
                self.deck_files[i] = _deck_meta(f, d)
            keep = {v[0] for v in self.deck_files.values()}
        cap_cache(keep)

    def _prepare_file(self, i, d, trial=False):
        from .render import SR, Mix, iter_parts
        f = deck_file(d)
        if not f.exists() or not f.with_suffix(".json").exists():
            if not trial:
                self.out.event("progress", task="render", deck=i, title=d.ta.title)
            with self.render_slots:
                parts = list(iter_parts(Mix([d], []), progress=lambda *_: None))
            spans = [(p.start, p.start + p.instrumental.shape[1]) for p in parts]
            spans += [(p.echo[0], p.echo[0] + p.echo[1].shape[1]) for p in parts if p.echo]
            s0, s1 = min(a for a, _ in spans), max(b for _, b in spans)
            _check_vocals(d, parts)
            y = np.zeros((s1 - s0, 2), dtype=np.float32)
            for p in parts:
                n = p.instrumental.shape[1]
                y[p.start - s0:p.start - s0 + n] += (p.instrumental + p.vocals).T
                if p.echo:
                    e0, e = p.echo
                    y[e0 - s0:e0 - s0 + e.shape[1]] += e.T
            tmp = f.with_suffix(".tmp")
            y.tofile(tmp)
            tmp.replace(f)
            g0 = int(round(float(d.g_start) * SR))
            f.with_suffix(".json").write_text(json.dumps({"start_rel": s0 - g0, "frames": len(y)}), encoding="utf-8")
        return f

    def chunk(self, t0: float, t1: float) -> np.ndarray:
        """Master audio for [t0, t1), limited, from the cached decks."""
        from .render import SR, limit

        a0, a1 = int(round((t0 - WARMUP_S) * SR)), int(round(t1 * SR))
        out = np.zeros((a1 - a0, 2), dtype=np.float32)
        with self.lock:
            metas = dict(self.deck_files)
            decks = list(self.mix.decks)
        for i, d in enumerate(decks):
            if not _in_window(d, t0, t1):
                continue
            if i not in metas:
                raise RuntimeError(f"deck {i} not rendered")
            f, s0, n = metas[i]
            lo, hi = max(a0, s0), min(a1, s0 + n)
            if hi <= lo:
                continue
            mm = np.memmap(f, dtype=np.float32, mode="r", shape=(n, 2))
            out[lo - a0:hi - a0] += mm[lo - s0:hi - s0]
            del mm
        y = limit(out.T).T
        return np.ascontiguousarray(y[int(round(WARMUP_S * SR)):])

    # ---- streaming

    def start_stream(self, from_t: float) -> None:
        with self.lock:
            self.stream_gen += 1
            self.play_t = from_t
            self.started_at = time.time()
            self.next_chunk_t = from_t
            self.streaming = True
            gen = self.stream_gen
        hardware.set_playing(True)          # extra work steps back while the music runs
        threading.Thread(target=self._stream, args=(gen,), daemon=True).start()
        self.prerender()  # a jump reprioritises the background renderer around the new spot

    def prepare_at(self, index: int, t: float) -> dict:
        """Render what a jump to t needs while the music goes on, so the jump itself has no gap."""
        background_priority()
        with self.lock:
            if self.mix is None or not 0 <= index < len(self.mix.decks):
                raise ValueError("That song is not in the set any more")
            need = [i for i in self._decks_needed(t, t + CHUNK_S) if i not in self.deck_files]
        for i in need:
            self.render_deck(i)
        return {"rendered": need}

    def stop_stream(self) -> None:
        with self.lock:
            self.streaming = False
            self.stream_gen += 1
        hardware.set_playing(False)

    def start_remix(self, ident, from_t: float) -> dict:
        """Play a finished remix (remixer.py) through the same player. Never over a playing set."""
        from .remixer import samples

        f, frames = samples(ident)
        with self.lock:
            if self.streaming:
                raise ValueError("The set is playing. Pause it to listen to a remix.")
            self.stream_gen += 1
            gen = self.stream_gen
        threading.Thread(target=self._stream_remix, args=(gen, f, frames, max(0.0, from_t)), daemon=True, name="remix").start()
        return {"gen": gen}

    def _stream_remix(self, gen: int, f: Path, frames: int, t: float) -> None:
        import soundfile as sf

        from .render import SR

        try:
            time.sleep(0.15)                      # the player takes chunks once it knows this stream
            at, began, first = min(int(t * SR), frames), time.monotonic(), t
            with sf.SoundFile(str(f)) as src:
                src.seek(at)
                while at < frames:
                    if gen != self.stream_gen:
                        return
                    if at / SR - first > time.monotonic() - began + 20.0:
                        time.sleep(0.2)           # enough in front of the player
                        continue
                    y = src.read(int(CHUNK_S * SR), dtype="float32", always_2d=True)
                    if not len(y):
                        break
                    out = cache_root() / f"chunk_{gen}_{int(at / SR * 1000):09d}.f32"
                    y.tofile(out)
                    self.out.event("chunk", path=str(out), t=at / SR, frames=len(y), sr=SR, gen=gen)
                    at += len(y)
            while gen == self.stream_gen and time.monotonic() - began < at / SR - first + 0.3:
                time.sleep(0.1)
            if gen == self.stream_gen:
                self.out.event("remix", stage="played")
        except Exception as e:  # noqa: BLE001
            self.out.event("error", where="stream.remix", message=str(e), trace=traceback.format_exc(limit=4))

    def _decks_needed(self, t0: float, t1: float) -> list[int]:
        return [i for i, d in enumerate(self.mix.decks) if _in_window(d, t0, t1)]

    def _stream(self, gen: int) -> None:
        from .render import SR

        try:
            while True:
                with self.lock:
                    if not self.streaming or gen != self.stream_gen:
                        return
                    t0, play, end = self.next_chunk_t, self.play_t, self.mix.duration
                if t0 >= end:
                    hardware.set_playing(False)
                    self.out.event("stream_end", t=end)
                    return
                if t0 > play + AHEAD_S:
                    # Ahead enough: use the time to render the next decks.
                    with self.lock:
                        todo = [i for i in self._decks_needed(play, play + AHEAD_S + 240) if i not in self.deck_files]
                    if todo:
                        self.render_deck(todo[0])
                    else:
                        time.sleep(0.2)
                    continue
                t1 = min(end, t0 + CHUNK_S)
                for i in self._decks_needed(t0, t1):
                    self.render_deck(i)
                y = self.chunk(t0, t1)
                with self.lock:
                    if gen != self.stream_gen:
                        return
                f = cache_root() / f"chunk_{gen}_{int(t0 * 1000):09d}.f32"
                y.tofile(f)
                self.out.event("chunk", path=str(f), t=t0, frames=len(y), sr=SR, gen=gen)
                with self.lock:
                    self.next_chunk_t = t1
        except Exception as e:  # noqa: BLE001
            self.out.event("error", where="stream", message=str(e), trace=traceback.format_exc(limit=4))


def _in_window(d, t0: float, t1: float) -> bool:
    """Previews can sound before the deck takes over the transport."""
    if d.t_last + 1 < t0 - WARMUP_S:
        return False
    if d.g_start - 1 <= t1:
        return True
    return any(x.start <= t1 and x.end >= t0 - WARMUP_S for x in (*d.loops, *d.platters))


def _deck_key(d) -> dict:
    """Everything that shapes a deck's audio, with times relative to the deck's own start, so
    a deck that only moved on the timeline (a song requested earlier in the set) keeps its file."""
    g0 = round(float(d.g_start), 4)

    def sh(t) -> float:
        return round(float(t) - g0, 4)

    def pts(points) -> list:
        return [[sh(t), round(float(v), 4)] for t, v in points]

    loops = []
    for lp in d.loops:
        v = {k: x for k, x in vars(lp).items() if k != "seam"}
        v["start"], v["hp"] = sh(lp.start), pts(lp.hp)
        loops.append(v)
    plats = []
    for pl in d.platters:
        v = dict(vars(pl))
        v["start"] = sh(pl.start)
        if pl.kind == "scratch":
            from .render import SCRATCH_LEVEL
            v["level"] = SCRATCH_LEVEL           # a cached deck keeps the loudness it was rendered at
        plats.append(v)
    return {
        "v": 6, "path": d.ta.path, "in": [round(d.in_start, 4), round(d.in_end, 4)],
        "anchors": [[round(float(t), 4), sh(g)] for t, g in d.anchors],
        "env": {k: pts(v) for k, v in d.env.items()},
        "echo": [sh(d.echo[0]), *d.echo[1:]] if d.echo else None, "stems": d.use_stems,
        "loops": loops, "platters": plats,
    }


def deck_file(d) -> Path:
    """Cache file for a deck, named by everything that shapes its audio (relative to its start)."""
    key = json.dumps(_deck_key(d), sort_keys=True, default=_jsonable)
    return cache_root() / f"deck_{hashlib.sha256(key.encode()).hexdigest()[:24]}.f32"


def _deck_meta(f: Path, d) -> tuple[Path, int, int]:
    """(file, global start sample, frames): the file stores its start relative to the deck's."""
    from .render import SR

    m = json.loads(f.with_suffix(".json").read_text(encoding="utf-8"))
    return f, int(round(float(d.g_start) * SR)) + int(m["start_rel"]), int(m["frames"])


def _check_vocals(d, parts) -> None:
    """A rendered deck must carry its singer: if the song has sung lines but its vocal stem came
    out (near) silent, the stem is broken (a GPU fault can leave zeros). Drop the bad stem, so
    the next render splits the song again, and fail this render rather than play it voiceless."""
    if not d.use_stems:
        return
    from .stems import vocals_path
    from .vocals import get_vocal_map

    vm = get_vocal_map(d.ta.path, d.ta)
    sung = sum(min(ln.end, d.in_end) - max(ln.start, d.in_start) for ln in vm.lines
               if ln.end > d.in_start and ln.start < d.in_end)
    if sung < 5.0:
        return
    v = max(float(np.abs(p.vocals).max()) if p.vocals.size else 0.0 for p in parts)
    if v < 1e-3:
        vocals_path(d.ta.path).unlink(missing_ok=True)
        raise RuntimeError(f"{d.ta.title}: the vocal stem is silent, splitting it again")


def file_added(path) -> float | None:
    """When the file arrived on this PC (Unix seconds): its birth time where the OS has it, else
    ctime. Not the modified time: a download keeps the upload date there."""
    try:
        st = os.stat(path)
        return round(float(getattr(st, "st_birthtime", st.st_ctime)), 0)
    except OSError:
        return None


def track_info(ta) -> dict:
    return {"path": ta.path, "title": ta.title, "duration": round(ta.duration, 2), "bpm": round(ta.bpm, 1),
            "key": ta.key, "camelot": ta.camelot_str, "lufs": round(ta.lufs, 1), "added": file_added(ta.path)}


def _lvl(db: float, floor: float = -30.0) -> float:
    """Loudness relative to the track's loud level (0 dB) as 0..1 for drawing."""
    return round(max(0.0, min(1.0, (float(db) - floor) / -floor)), 3)


def _wave_key(d) -> str:
    data = json.dumps([d.ta.fingerprint, d.in_start, d.in_end, d.offset, d.anchors], default=_jsonable)
    return hashlib.sha256(data.encode()).hexdigest()[:24]


def deck_shape(d, c) -> dict:
    """Per-bar picture of the part of a song this deck plays, in set time: loudness, bass,
    tonal content and vocals, plus the vocal lines. Drawn as the deck waveform and the vocal lane."""
    ta = d.ta
    db = list(ta.downbeats)
    act = list(getattr(c.vm, "bar_activity", []) or []) if c is not None else []
    bars = []
    for i in range(len(db) - 1):
        t0, t1 = db[i], db[i + 1]
        if t1 < d.in_start or t0 > d.in_end:
            continue
        g0, g1 = (float(x) for x in d.to_global([max(t0, d.in_start), min(t1, d.in_end)]))
        # Playback rate in this bar: track seconds per set second (1.0 = original tempo).
        rate = (min(t1, d.in_end) - max(t0, d.in_start)) / (g1 - g0) if g1 - g0 > 1e-3 else 1.0
        bars.append([round(g0, 3), round(g1, 3), _lvl(ta.bar_energy_db[i]), _lvl(ta.bar_bass_db[i]),
                     _lvl(ta.bar_harmonic_db[i]), round(float(act[i]), 3) if i < len(act) else 0.0,
                     round(float(rate), 4)])
    lines = []
    for ln in (getattr(c.vm, "lines", []) or []) if c is not None else []:
        if ln.end < d.in_start or ln.start > d.in_end:
            continue
        g0, g1 = (float(x) for x in d.to_global([max(ln.start, d.in_start), min(ln.end, d.in_end)]))
        lines.append([round(g0, 3), round(g1, 3)])
    sec = []
    for sg in ta.sections:
        if sg.end_bar - 1 >= len(db) or sg.start_bar >= len(db):
            continue
        t0, t1 = db[sg.start_bar], db[min(sg.end_bar, len(db) - 1)]
        if t1 < d.in_start or t0 > d.in_end:
            continue
        g0 = float(d.to_global(max(t0, d.in_start)))
        sec.append([round(g0, 3), sg.level, sg.density])
    def mapped_grid(points):
        return [round(float(t), 4) for t in d.to_global([p for p in points if d.in_start <= p <= d.in_end])]

    grid = {"beats": mapped_grid(ta.beats), "bars": mapped_grid(db)}
    beats = grid["bars"]
    return {"bars": bars, "lines": lines, "sections": sec, "grid": grid,
            # Median mapped bar, so one odd bar or a tempo glide at the start cannot skew it.
            "bar_s": round(float(np.median(np.diff(beats))), 4) if len(beats) >= 2 else round(240.0 / ta.bpm, 4),
            "phase0": round(beats[0], 4) if beats else round(float(d.g_start), 4)}


def timeline(mix, ctx: dict | None = None, genres: dict | None = None) -> dict:
    """What the UI needs to show the set and animate the hands on the board."""
    from .compat import key_shift_hint

    decks = []
    tags = [("", "")] * len(mix.decks)
    try:
        from .genre import fill as fill_genres, vibe
        from .mood import track_energy

        tas = [d.ta for d in mix.decks]
        cs = [(ctx or {}).get(t.path) for t in tas]
        gs = fill_genres(tas, cs, [(genres or {}).get(t.path, "") for t in tas])
        en = track_energy(tas) if len(tas) > 1 else np.zeros(len(tas))
        tags = [(g, vibe(t, c.vm if c else None, float(e))) for t, c, g, e in zip(tas, cs, gs, en)]
    except Exception as e:  # noqa: BLE001 - labels are extras
        print(f"genre labels failed: {e}", file=sys.stderr)
    for i, d in enumerate(mix.decks):
        c = (ctx or {}).get(d.ta.path)
        try:
            shape = deck_shape(d, c)
        except Exception as e:  # drawing data must never break playback
            shape = {"bars": [], "lines": [], "sections": [], "bar_s": round(240.0 / d.ta.bpm, 4), "phase0": float(d.g_start)}
            print(f"deck_shape failed for {d.ta.title}: {e}", file=sys.stderr)
        decks.append({
            **shape,
            "index": i, "path": d.ta.path, "title": d.ta.title, "bpm": round(d.ta.bpm, 1),
            "duration": round(d.ta.duration, 2), "key": d.ta.camelot_str,
            "musical_key": d.ta.key,
            "wave_key": _wave_key(d),
            "start": round(float(d.g_start), 3), "end": round(float(d.t_last), 3),
            "env": {k: [[round(float(t), 3), round(float(v), 3)] for t, v in pts] for k, pts in d.env.items()},
            # [start, end, seconds of each pass, high-pass points if any]: the UI's pads and filter read these.
            "loops": [[round(lp.start, 3), round(lp.end, 3), [round(float(p), 4) for p in lp.pattern]]
                      + ([[[round(float(t), 3), round(float(v), 3)] for t, v in lp.hp]] if lp.hp else [])
                      for lp in d.loops],
            "scratches": [[round(pl.start, 3), round(pl.end, 3), pl.kind] for pl in d.platters
                          if pl.kind not in ("riser", "impact", "throw", "reverse")],   # sounds, not hands on the record
            "echo": round(d.echo[0], 3) if d.echo else None,
            "remix": [list(r) for r in getattr(d, "remix", [])],     # [hit time, kind, build start]
            "genre": tags[i][0], "vibe": tags[i][1],
        })
    trans = [{"a": tr.a, "b": tr.b, "start": round(tr.t_start, 3), "end": round(tr.t_end, 3),
              "move": tr.plan.technique, "flavor": tr.plan.flavor, "mood": tr.plan.extra.get("mood"),
              "key_relation": tr.plan.extra.get("key_rel"),
              "key_shift_hint": key_shift_hint(mix.decks[tr.a].ta, mix.decks[tr.b].ta),
              "switch": tr.plan.extra.get("switch"), "drop": round(tr.plan.extra.get("t_drop", tr.t_end), 3),
              **({"bass_swap": round(tr.plan.extra["t_bass_swap"], 4)} if "t_bass_swap" in tr.plan.extra else {}),
              "alternatives": tr.plan.extra.get("alternatives", []),
              "why": tr.plan.reasons} for tr in mix.transitions]
    return {"duration": round(mix.duration, 3), "decks": decks, "transitions": trans}


# --------------------------------------------------------------------------- dispatch

def handle(s: Session, cmd: str, a: dict):
    if cmd == "ping":
        return {"pong": True, "version": 1}
    if cmd == "library.scan":
        from .audio import find_audio_files

        with s.__dict__.setdefault("_scans", threading.Lock()):   # on its own thread: one at a time
            files = []
            for folder in a.get("folders", []):
                files += [str(p) for p in find_audio_files(folder)]
            # Two ways to one folder (a link, a second drive letter) list its songs twice too.
            real = {d: os.path.realpath(d) for d in {os.path.dirname(f) for f in files}}
        # A folder inside another one lists its songs twice, and a list with a song twice broke the Library.
        files = list({os.path.normcase(os.path.join(real[os.path.dirname(p)], os.path.basename(p))): p for p in reversed(files)}.values())[::-1]
        s.learn_later(files)
        folders = list(a.get("folders", []))
        threading.Thread(target=s.prune_cache, args=(folders, files), daemon=True, name="prune").start()
        # When each file arrived, so the library can sort newest first before a song is learned.
        return {"files": files, "added": {f: file_added(f) for f in files}}
    if cmd == "library.genres":
        # What MyDJ hears in the songs it has learned, for songs without a tag. Cached clues only.
        from .genre import guesses

        background_priority()
        return {"genres": guesses([str(p) for p in a.get("paths") or []][:20000])}
    if cmd == "cache.size":
        from .cachefolder import size

        return size(os.path.exists(".models"))
    if cmd == "cache.clear":
        return s.clear_cache()
    if cmd == "library.analyze":
        if a.get("first") is True and a["paths"]:
            return {"tracks": s.analyze_first(a["paths"][:1])}
        return {"tracks": s.analyze(a["paths"])}
    if cmd == "set.plan":
        return s.plan(a["paths"], a.get("mood", "normal"), bool(a.get("keep_order", False)), a.get("genres"), a.get("creativity", 50),
                      vibe_mix=a.get("vibe_mix") is True, journey=a.get("journey"))
    if cmd == "set.move":
        with s.lock:
            original = s.mix
            k = a.get("index")
            if (not original or type(k) is not int or not 0 <= k < len(original.transitions)
                    or original.transitions[k].plan.technique != a.get("current")
                    or s.order[k:k + 2] != a.get("paths")):
                raise ValueError("The queue changed. Choose a move again.")
        if not s.change_move(k, a.get("move"), original):
            raise ValueError("This mix is already buffered. Choose a later transition.")
        return {"changed": True}
    if cmd == "set.append":
        s.genres.update({str(k): str(v) for k, v in (a.get("genres") or {}).items() if v})
        return {"queued": s.append_later(a["paths"])}
    if cmd == "set.request":
        if a.get("genre"):
            s.genres[a["path"]] = str(a["genre"])
        return s.request(a["path"])
    if cmd == "set.focus":
        return s.focus_set(str(a.get("kind", "off")), str(a.get("value", "")))
    if cmd == "set.clear":
        s.clear()
        s.out.event("cleared")   # the other screens (PC or phone) clear their decks too
        return {"cleared": True}
    if cmd == "engine.reload":
        return {"reloaded": reload_engine(s, force=True)}
    if cmd == "set.state":
        # Lets a reloaded UI pick up the set that is already playing.
        with s.lock:
            return {"timeline": s._tl(s.mix) if s.mix is not None else None,
                    "streaming": bool(s.streaming), "mood": s.mood, "ready": sorted(s.deck_files),
                    "judged": {str(k): {kk: v[kk] for kk in ("score", "grade", "verdict", "notes")}
                               for k, v in s.judged.items() if v}}
    if cmd == "set.fine":
        # Only the visible decks need detailed waveforms.
        from . import finewave
        out = {}
        with s.lock:
            decks = list(s.mix.decks) if s.mix is not None else []
        requested = a.get("want")
        if isinstance(requested, list):
            targets = {}
            for entry in requested[:3]:
                if not isinstance(entry, dict):
                    continue
                i = entry.get("index")
                if type(i) is int and 0 <= i < len(decks) and entry.get("key") == _wave_key(decks[i]):
                    targets[i] = decks[i]
        else:
            have = a.get("have")
            known = {i for i in have if type(i) is int} if isinstance(have, list) else set()
            targets = dict([(i, d) for i, d in enumerate(decks) if i not in known][:3])
        for i, d in targets.items():
            try:
                rows = finewave.for_deck(d.ta.path, d.in_start, d.in_end, d.to_global)
            except Exception:
                rows = []
            if rows:
                out[str(i)] = rows
        return {"fine": out, "missing": len(targets) - len(out)}
    if cmd == "set.saved":
        # Sets saved on disk (saved_sets/*.json) that the app has not turned into playlists yet.
        # Each file is handed over once, then renamed to .imported.json.
        d = Path(os.getenv("LOCALAPPDATA", Path.home())) / "MyDJ" / "saved_sets"
        sets = []
        for f in sorted(d.glob("set_*.json")) if d.is_dir() else []:
            if f.name.endswith(".imported.json"):
                continue
            try:
                sets.append(json.loads(f.read_text(encoding="utf-8")))
                f.rename(f.with_name(f.stem + ".imported.json"))
            except (OSError, ValueError):
                continue
        return {"sets": sets}
    if cmd == "move.skip":
        from .ratings import record_skip
        with s.lock:
            i = a.get("index")
            if s.mix and type(i) is int and 0 <= i < len(s.mix.transitions):
                tr = s.mix.transitions[i]
                if (tr.plan.technique == a.get("move") and s.order[i:i + 2] == a.get("paths")
                        and tr.t_start - 1 <= s.play_t <= tr.t_end + 1):
                    record_skip(s.mix.decks[i].ta.fingerprint, s.mix.decks[i + 1].ta.fingerprint,
                                tr.plan.technique, tr.plan.extra.get("mood", s.mood))
        return {}
    if cmd in ("move.rate", "move.note"):
        # Thumbs up or down (2 super like, 0 takes the vote back), or a comment, on one transition
        # of the playing set. Super likes and comments keep the transition's details for training.
        from .ratings import note, record

        with s.lock:
            mix = s.mix
            i = int(a["index"])
            if mix is None or not 0 <= i < len(mix.transitions):
                raise ValueError("That transition is no longer in the set")
            tr = mix.transitions[i]
            da, db = mix.decks[tr.a], mix.decks[tr.b]
            fa, fb = da.ta.fingerprint, db.ta.fingerprint
            move, mood = tr.plan.technique, str(tr.plan.extra.get("mood") or s.mood)
            p = tr.plan
            ctx = {"a_title": da.ta.title, "b_title": db.ta.title, "a_bpm": round(float(da.ta.bpm), 2),
                   "b_bpm": round(float(db.ta.bpm), 2), "a_key": getattr(da.ta, "key", None),
                   "b_key": getattr(db.ta, "key", None), "a_bar": p.a_start_bar, "b_bar": p.b_start_bar,
                   "bars": p.length_bars, "tempo_ratio": p.tempo_ratio, "stretch_pct": p.stretch_pct,
                   "key_distance": p.key_distance, "score": round(float(p.score), 2), "reasons": list(p.reasons),
                   "extra": {k: v for k, v in p.extra.items() if isinstance(v, (str, int, float, bool))},
                   "length_s": round(float(tr.t_end - tr.t_start), 2), "judge": s.judged.get(i)}
        if cmd == "move.note":
            return note(fa, fb, move, mood, str(a.get("text", "")), ctx)
        return record(fa, fb, move, mood, int(a.get("vote", 0)), ctx)
    if cmd == "move.noted":
        from .ratings import noted
        return noted()
    if cmd == "stream.start":
        s.start_stream(float(a.get("from", 0.0)))
        return {"started": True, "gen": s.stream_gen}
    if cmd == "set.prepare":
        return s.prepare_at(int(a["index"]), float(a["t"]))
    if cmd == "stream.stop":
        s.stop_stream()
        return {"stopped": True}
    if cmd == "player.position":
        with s.lock:
            t = float(a["t"])
            # Just after a jump the player may still report where it was: keep the new spot.
            if time.time() - s.started_at > 1.5 or abs(t - s.play_t) < 3.0:
                s.play_t = t
        return None
    if cmd == "voice.say":
        # An announcement over the deck, from an addon (or later the DJ itself).
        from .voice import say

        return say(a, cache_root())
    if cmd == "sfx.list":
        # The soundboard's pads: every sound file in the sounds folder.
        from .sfx import board

        return board()
    if cmd == "sfx.decode":
        from .sfx import decode

        return decode(str(a.get("id") or ""), cache_root())
    if cmd == "voice.list":
        # Every online voice for the Settings menu; kept on disk, so it works offline too.
        from .voice import voices

        return voices(bool(a.get("refresh")))
    if cmd == "update.fetch":
        # The automatic update: fetch and check the newer installer (the app runs it when idle).
        from .selfupdate import fetch_installer

        return fetch_installer(str(a.get("version", "")),
                               lambda got, total: s.out.event("progress", task="update", got=got, total=total))
    if cmd == "deck.export":
        # The set (or a playlist) as one .mydjdeck file: songs, analysis and stems, for another PC.
        from .deckfile import export_deck

        def prog(i, n, title, done=0, total=0, part="songs"):
            s.out.event("progress", task="deck", stage="export", i=i, n=n, title=title, done=done, total=total, part=part)

        background_priority()                # a playing set comes first
        return export_deck(a["file"], str(a.get("name", "Deck")), list(a.get("songs") or []),
                           str(a.get("mood", "normal")), str(a.get("focus", "off")), prog)
    if cmd == "deck.cancel":
        from .deckfile import cancel

        cancel()
        return {"cancelled": True}
    if cmd == "deck.import":
        from .deckfile import import_deck
        from .ytsource import default_library

        def prog(i, n, title, done=0, total=0, part="songs"):
            s.out.event("progress", task="deck", stage="import", i=i, n=n, title=title, done=done, total=total, part=part)

        background_priority()
        return import_deck(a["file"], default_library(), prog)
    if cmd == "youtube.search":
        from .ytsource import search

        return {"results": search(str(a.get("query", "")), int(a.get("n", 6)), signin=bool(a.get("signin", True)))}
    if cmd == "youtube.find":
        # For addons: the right version of a typed song, or what one video is.
        from .ytfind import find, video, why

        if a.get("id"):
            return {"results": [video(str(a["id"]))]}
        try:
            return {"results": find(str(a.get("query", "")), int(a.get("n", 4)))}
        except Exception as e:  # noqa: BLE001
            raise RuntimeError(why(e)) from None
    if cmd == "youtube.list":
        from .ytsource import playlist

        return playlist(str(a.get("url", "")), signin=bool(a.get("signin", True)))
    if cmd == "youtube.signin":
        from .ytsignin import change

        return change(a)
    if cmd == "soundcloud.search":
        from .ytsource import soundcloud

        return {"results": soundcloud(str(a.get("query", "")))}
    if cmd == "fetch.cancel":
        from .ytsource import cancel

        i = a.get("i")
        cancel(str(a.get("batch") or ""), int(i) if i is not None else None)
        return {}
    if cmd == "fetch":
        from .ytsource import default_library, fetch, safe_name

        folder = Path(a["to"]) if a.get("to") else default_library()
        if a.get("sub"):
            folder = folder / safe_name(a["sub"], 80)
        batch = str(a.get("batch") or "")
        files = fetch(a.get("queries") or [], folder, songs=a.get("songs"), batch=batch, strict=bool(a.get("strict")), signin=bool(a.get("signin", True)), on_status=lambda m: s.out.event("progress", task="fetch", message=m),
                      on_item=lambda it: s.out.event("fetch", batch=batch, folder=str(folder.resolve()), **it))
        # The folder the songs landed in, so the UI adds it to the library (or rescans it) without
        # guessing it from a file path.
        return {"files": [str(f) for f in files], "folder": str(folder.resolve())}
    if cmd.startswith("clip."):
        # One transition as a short video to share (clip.py).
        from . import clip

        if cmd == "clip.make":
            return clip.make(s, int(a.get("i", -1)), str(a.get("a") or ""), str(a.get("b") or ""))
        if cmd == "clip.write":
            return clip.write(a.get("id"), a.get("at"), a.get("data"))
        if cmd == "clip.finish":
            return clip.finish(a.get("id"), str(a.get("name") or ""), a.get("folder"))
        if cmd == "clip.drop":
            return clip.drop(a.get("id"))
    if cmd.startswith("remix."):
        # Two songs made into one new track (remixer.py).
        from . import remixer

        if cmd == "remix.pairs":
            return remixer.pairs(s, list(a.get("paths") or []), a.get("genres"))
        if cmd == "remix.make":
            return remixer.make(s, a["a"], a["b"], str(a.get("voice") or ""), str(a.get("length") or "full"),
                                int(a.get("variant") or 0))
        if cmd == "remix.list":
            return {"remixes": remixer.listing()}
        if cmd == "remix.play":
            return s.start_remix(a.get("id"), float(a.get("from") or 0.0))
        if cmd == "remix.save":
            return remixer.save(a.get("id"), str(a.get("name") or ""), str(a.get("file") or ""))
        if cmd == "remix.drop":
            return remixer.drop(a.get("id"))
        if cmd == "remix.cancel":
            return remixer.cancel()
    if cmd.startswith("offline."):
        # The set as one finished mix for a phone to keep (offline.py).
        from . import offline

        if cmd == "offline.make":
            return offline.make(s, str(a.get("name", "")))
        if cmd == "offline.list":
            return offline.listing()
        if cmd == "offline.read":
            return offline.read(a.get("id"), a.get("part"), a.get("offset"))
        if cmd == "offline.drop":
            return offline.drop(a.get("id"))
        if cmd == "offline.cancel":
            return offline.cancel()
    raise ValueError(f"unknown command {cmd!r}")


# Slow, but must not wait behind song analysis: an announcement is due now.
OWN_THREAD = {"remix.pairs", "remix.make", "remix.list", "remix.save", "remix.drop", "clip.make", "clip.write", "clip.finish", "clip.drop", "voice.say", "voice.list", "sfx.list", "sfx.decode", "deck.export", "deck.import", "library.genres", "library.scan", "cache.size", "cache.clear", "set.prepare", "update.fetch",
              "set.fine", "set.request", "fetch", "fetch.cancel", "youtube.search", "youtube.find", "youtube.list", "youtube.signin", "soundcloud.search", "offline.make", "offline.list", "offline.read", "offline.drop"}   # a download takes minutes: never block the deck behind it   # long file work must not wait behind analysis

# These write files the cache holds: it is not cleared under them, and they do not start while it is.
CACHE_USERS = {"remix.pairs", "remix.make", "deck.export", "deck.import", "clip.make", "clip.write", "clip.finish", "offline.make", "fetch"}

QUICK = {"ping", "remix.cancel", "remix.play", "deck.cancel", "player.position", "stream.stop", "stream.start", "set.state", "set.clear", "move.skip", "move.rate", "move.note", "move.noted", "offline.cancel"}


# Modules that hold no state worth keeping: reloaded in place when their source changes, so a
# fix to the mixing engine applies without restarting the app. Order matters (dependencies first).
RELOADABLE = ("tastemodel", "keys", "planner", "mood", "words", "tricks", "planner_vocal", "smooth", "scratch", "render", "ratings", "judge",
              "remix", "setprep", "movequality", "vocalreply", "movemodel", "ordercache", "ordermodel", "orderworkers", "livemix", "remixer", "ytsource", "ytsignin", "ytfind")


def reload_engine(s: "Session", force: bool = False) -> list[str]:
    """Reload changed engine modules (all of RELOADABLE with force). The playing set keeps its
    plan and rendered audio; new plans, requests and renders use the new code."""
    import importlib

    reload_self(s)                        # serve.py itself first: it may bring a new reload_engine
    pkg = Path(__file__).parent
    changed = []
    for name in RELOADABLE:
        f = pkg / f"{name}.py"
        try:
            m = f.stat().st_mtime
        except OSError:
            continue
        if force or s._watch_mtimes.get(name, m) != m:
            changed.append(name)
        s._watch_mtimes[name] = m
    if not changed:
        return []
    with s.compute:
        for name in RELOADABLE if changed else ():
            mod = sys.modules.get(f"mydj.{name}")
            if mod is not None:
                importlib.reload(mod)
    s.out.event("engine_reloaded", modules=changed)
    return changed


def reload_self(s: "Session") -> bool:
    """serve.py itself changed: load the new source beside the running one and move its
    functions in, the Session's methods onto the live session's class and the module's
    functions and constants into this module. The live session keeps every bit of its state
    (the set, rendered decks, the player stream); a new attribute gets its default from the
    new class's `_upgrade`. Classes other than Session, and anything mutable, stay as they are."""
    import importlib.util
    import types

    f = Path(__file__)
    try:
        m = f.stat().st_mtime
    except OSError:
        return False
    last = s.__dict__.setdefault("_self_mtime", m)
    if m == last:
        return False
    s._self_mtime = m
    spec = importlib.util.spec_from_file_location("mydj._serve_live", f)
    new = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(new)          # a syntax error raises here and nothing is swapped
    live_cls = type(s)
    here = sys.modules[live_cls.__module__].__dict__   # the running module (__main__), not this copy
    with s.compute:
        for name, val in vars(new.Session).items():
            if isinstance(val, (types.FunctionType, staticmethod, classmethod, property)):
                setattr(live_cls, name, val)
        for name, val in vars(new).items():
            if name.startswith("__") or name in ("Session", "Out", "main", "_private_stdio"):
                continue
            if isinstance(val, types.FunctionType) and val.__module__ == new.__name__:
                here[name] = val
            elif name.isupper() and isinstance(val, (int, float, str, tuple, frozenset, set)):
                here[name] = val
        up = getattr(live_cls, "_upgrade", None)
        if up is not None:
            up(s)
    s.out.event("engine_reloaded", modules=["serve"])
    return True


def _watch(s: "Session") -> None:
    reload_engine(s)                      # records the start state
    s.__dict__.setdefault("_self_mtime", Path(__file__).stat().st_mtime)
    while True:
        time.sleep(3.0)
        try:
            reload_engine(s)
        except Exception as e:  # noqa: BLE001 - a broken edit must not kill the engine
            s.out.event("error", where="reload", message=str(e), trace=traceback.format_exc(limit=4))


def _private_stdio():
    """Move the protocol pipes to private handles; children get NUL as stdin and stderr as stdout.

    On Windows a thread that starts a child process (ffmpeg, the YT7th engine) blocks while
    the main thread sits in a read on an inheritable stdin pipe. Reading from a duplicate and
    pointing fd 0 at NUL removes that deadlock."""
    cmd_in = os.fdopen(os.dup(0), "r", encoding="utf-8", newline="\n")
    msg_out = os.fdopen(os.dup(1), "w", encoding="utf-8", newline="\n")
    nul = os.open(os.devnull, os.O_RDONLY)
    os.dup2(nul, 0)
    os.close(nul)
    os.dup2(2, 1)                      # library prints go to stderr, never into the protocol
    sys.stdin = open(os.devnull, encoding="utf-8")
    sys.stdout = sys.stderr
    return cmd_in, msg_out


def tracked(s: "Session", cmd: str, args: dict):
    """handle(), with the jobs that use the cache counted."""
    if cmd not in CACHE_USERS:
        return handle(s, cmd, args)
    with s.lock:
        if s.__dict__.get("_clear_on"):
            raise ValueError("MyDJ is clearing its cache. Try again in a moment.")
        n = s.__dict__.setdefault("running", {})
        n[cmd] = n.get(cmd, 0) + 1
    try:
        return handle(s, cmd, args)
    finally:
        with s.lock:
            n[cmd] -= 1


def main() -> None:
    cmd_in, real_out = _private_stdio()
    out = Out(real_out)
    s = Session(out)
    jobs: queue.Queue = queue.Queue()

    def worker():
        while True:
            rid, cmd, args = jobs.get()
            run(rid, cmd, args)

    def run(rid, cmd, args):
        try:
            res = tracked(s, cmd, args or {})
            if rid is not None:
                out.send({"id": rid, "ok": True, "result": res})
        except Exception as e:  # noqa: BLE001
            if rid is not None:
                out.send({"id": rid, "ok": False, "error": str(e)})
            out.event("error", where=cmd, message=str(e), trace=traceback.format_exc(limit=4))

    threading.Thread(target=worker, daemon=True).start()
    threading.Thread(target=_watch, args=(s,), daemon=True, name="watch").start()

    def warm_downloads():
        time.sleep(20)                       # MyDJ itself comes first
        from .ytsource import warm

        warm()

    threading.Thread(target=warm_downloads, daemon=True, name="warm").start()
    out.event("ready", version=1)
    for line in cmd_in:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            out.event("error", where="protocol", message="bad json")
            continue
        rid, cmd, args = msg.get("id"), msg.get("cmd", ""), msg.get("args") or {}
        if cmd == "quit":
            break
        if cmd in QUICK:
            run(rid, cmd, args)
        elif cmd in OWN_THREAD or (cmd == "library.analyze" and args.get("first") is True):
            threading.Thread(target=run, args=(rid, cmd, args), daemon=True, name=cmd).start()
        else:
            jobs.put((rid, cmd, args))


if __name__ == "__main__":
    main()
