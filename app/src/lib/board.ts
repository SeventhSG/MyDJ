// The board at a moment of the set: which song sits on each deck, where every control is, and
// which control each hand is working. Everything comes from the real mix plan, so what the hands
// do on screen is what the engine is doing to the audio.

import type { DeckPlan, Timeline, TransitionPlan } from "./engine";

export type Control = "gain" | "low" | "mid" | "high" | "fx" | "xfade" | "play" | "pitch" | "jog" | "pad";
export const CONTROLS = ["high", "mid", "low", "gain"] as const;

export type Side = {
  deck: DeckPlan | null;
  values: Record<"gain" | "low" | "mid" | "high" | "fx", number>; // 0..1, 1 = unity
  rate: number;                    // playback rate, 1 = original tempo
  pressing: boolean;               // PLAY is being pressed right now
  elapsed: number;                 // seconds into this deck's part of the set
  remaining: number;
  playing: boolean;
  scratching: boolean;
  looping: boolean;
};

export type Board = {
  left: Side;
  right: Side;
  live: TransitionPlan | null;     // transition under way
  next: TransitionPlan | null;     // the next transition after t
  crossfade: number;               // 0 = left only, 1 = right only
  focus: { left: Control | null; right: Control | null }; // what each hand is on
};

export function envAt(points: [number, number][] | undefined, t: number, fallback = 1): number {
  if (!points || points.length === 0) return fallback;
  if (t <= points[0][0]) return points[0][1];
  const last = points[points.length - 1];
  if (t >= last[0]) return last[1];
  let lo = 0, hi = points.length - 1;
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (points[mid][0] <= t) lo = mid; else hi = mid;
  }
  const [t0, v0] = points[lo], [t1, v1] = points[hi];
  return t1 === t0 ? v1 : v0 + ((v1 - v0) * (t - t0)) / (t1 - t0);
}

function inSpans(spans: [number, number, ...unknown[]][], t: number): boolean {
  return spans.some(([a, b]) => t >= a && t <= b);
}

function sideFor(deck: DeckPlan | null, t: number): Side {
  if (!deck) {
    return { deck: null, values: { gain: 0, low: 1, mid: 1, high: 1, fx: 0 }, rate: 1, pressing: false, elapsed: 0, remaining: 0, playing: false, scratching: false, looping: false };
  }
  const e = deck.env;
  const on = t >= deck.start && t <= deck.end;
  const fx = inSpans(deck.loops, t) || inSpans(deck.scratches, t) || (deck.echo !== null && t >= deck.echo && t <= deck.echo + 4) ? 1 : 0;
  return {
    deck,
    values: {
      gain: on ? envAt(e.gain, t) : 0,
      low: envAt(e.low, t),
      mid: envAt(e.mid, t),
      high: envAt(e.high, t),
      fx,
    },
    rate: rateAt(deck, t),
    pressing: Math.abs(t - deck.start) < 0.18,
    elapsed: Math.max(0, t - deck.start),
    remaining: Math.max(0, deck.end - t),
    playing: on,
    scratching: inSpans(deck.scratches, t),
    looping: inSpans(deck.loops, t),
  };
}

/** Playback rate of the bar playing at t (1 = original tempo). */
export function rateAt(deck: DeckPlan | null, t: number): number {
  if (!deck) return 1;
  let r = 1;
  for (const b of deck.bars) {
    if (b[0] > t) break;
    r = b[6] ?? 1;
  }
  return r;
}

/** Tempo in set time, before the audio device's master speed is applied. */
export function tempoAt(deck: DeckPlan, t: number): number {
  const baseline = deck.bpm * rateAt(deck, t);
  const beats = deck.grid?.beats;
  if (!beats || beats.length < 2) return baseline;
  const i = Math.max(0, Math.min(lastAtOrBefore(beats, t), beats.length - 2));
  const bpm = 60 / (beats[i + 1] - beats[i]);
  // An isolated missed/duplicate beat is not a tempo change.
  return bpm >= baseline * 0.6 && bpm <= baseline * 1.6 ? bpm : baseline;
}

function lastAtOrBefore(points: number[], time: number): number {
  let lo = 0, hi = points.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (points[mid] <= time) lo = mid + 1;
    else hi = mid;
  }
  return lo - 1;
}

/** Set-time delay to a detected beat or bar. Legacy plans use their regular grid. */
export function timeToGrid(deck: DeckPlan, time: number, snap: "beat" | "bar", lead = 0, count = 1): number | null {
  const points = snap === "bar" ? deck.grid?.bars : deck.grid?.beats;
  const after = time + lead;
  if (points?.length) {
    const first = lastAtOrBefore(points, after - 1e-6) + 1;
    const target = points[first + count - 1];
    return target === undefined ? null : Math.max(0, target - time);
  }
  const step = snap === "bar" ? deck.bar_s : deck.bar_s / 4;
  if (step <= 0) return null;
  const index = Math.ceil((after - deck.phase0) / step - 1e-6) + count - 1;
  return Math.max(0, deck.phase0 + index * step - time);
}

export function beatInBar(deck: DeckPlan, t: number): number {
  const grid = deck.grid;
  if (grid?.bars.length && grid.beats.length) {
    const bar = grid.bars[lastAtOrBefore(grid.bars, t)];
    if (bar !== undefined) {
      const start = lastAtOrBefore(grid.beats, bar + 0.02);
      const beat = lastAtOrBefore(grid.beats, t + 0.02);
      if (start >= 0 && Math.abs(grid.beats[start] - bar) <= 0.02 && beat >= start) {
        return Math.min(3, beat - start);
      }
    }
  }
  return deck.bar_s > 0 ? Math.floor((((t - deck.phase0) / (deck.bar_s / 4)) % 4 + 4) % 4) : -1;
}

/** B's nearest beat relative to A's during a comparable-tempo overlap. */
export function beatOffset(left: DeckPlan, right: DeckPlan, t: number): number | null {
  const a = left.grid?.beats, b = right.grid?.beats;
  if (!a?.length || !b?.length || t < Math.max(a[0], b[0])
    || t > Math.min(a[a.length - 1], b[b.length - 1])) return null;
  if (Math.abs(tempoAt(left, t) / tempoAt(right, t) - 1) > 0.04) return null;
  const nearest = (points: number[], time: number) => {
    const i = lastAtOrBefore(points, time);
    if (i < 0) return points[0];
    return i + 1 < points.length && points[i + 1] - time < time - points[i] ? points[i + 1] : points[i];
  };
  const first = nearest(a, t);
  return nearest(b, first) - first;
}

/**
 * What this deck's hand is doing at t, in priority order: tricks on the platter, pressing PLAY
 * as the song starts, the fader or crossfader (the incoming deck takes the crossfader during a
 * transition), the EQ knob that moves most in the next moment, the pitch fader when the tempo is
 * about to change, and a beatmatch nudge on the jog wheel right after the song comes in.
 */
function busyControl(deck: DeckPlan | null, t: number, incoming: boolean, look = 1.2): Control | null {
  if (!deck) return null;
  if (inSpans(deck.scratches, t) || inSpans(deck.loops, t)) return "fx";
  if (t >= deck.start - 1.0 && t <= deck.start + 0.3) return "play";
  let best: Control | null = null, size = 0.04;
  for (const c of ["gain", "low", "mid", "high"] as const) {
    const now = envAt(deck.env[c], t);
    const soon = envAt(deck.env[c], t + look);
    const d = Math.abs(soon - now);
    if (d > size) { size = d; best = c; }
  }
  if (best === "gain" && incoming) return "xfade";
  if (best) return best;
  // A remix moment on the stems (the beat drops out, a drum break): played on the pads.
  for (const c of ["inst", "rest"]) {
    const pts = deck.env[c];
    if (pts && pts.length && (envAt(pts, t) < 0.95 || envAt(pts, t + look) < 0.95)) return "pad";
  }
  if (Math.abs(rateAt(deck, t + look) - rateAt(deck, t)) > 0.002) return "pitch";
  if (t > deck.start + 0.3 && t < deck.start + Math.max(2, deck.bar_s * 1.5)) return "jog";
  return null;
}

export function boardAt(tl: Timeline | null, t: number): Board {
  const empty: Board = { left: sideFor(null, t), right: sideFor(null, t), live: null, next: null, crossfade: 0, focus: { left: null, right: null } };
  if (!tl || tl.decks.length === 0) return empty;
  const live = tl.transitions.find((x) => t >= x.start - 1.5 && t <= x.end + 0.5) ?? null;
  const next = tl.transitions.find((x) => x.start > t) ?? null;
  // Decks alternate sides like two turntables: even decks left, odd decks right.
  let cur = 0;
  for (const d of tl.decks) if (d.start <= t) cur = d.index;
  const pair = live ? [live.a, live.b] : [cur, cur + 1 < tl.decks.length ? cur + 1 : -1];
  let leftDeck: DeckPlan | null = null, rightDeck: DeckPlan | null = null;
  for (const i of pair) {
    if (i < 0) continue;
    if (i % 2 === 0) leftDeck = tl.decks[i]; else rightDeck = tl.decks[i];
  }
  const left = sideFor(leftDeck, t), right = sideFor(rightDeck, t);
  const gl = left.values.gain, gr = right.values.gain;
  return {
    left,
    right,
    live,
    next,
    crossfade: gl + gr > 0.001 ? gr / (gl + gr) : (cur % 2 === 0 ? 0 : 1),
    focus: {
      left: busyControl(leftDeck, t, !!live && leftDeck?.index === live.b),
      right: busyControl(rightDeck, t, !!live && rightDeck?.index === live.b),
    },
  };
}

export const MOVE_NAMES: Record<string, string> = {
  blend: "Blend",
  mashup: "Mashup",
  echo_out: "Echo out",
  loop_roll: "Loop roll",
  vocal_over_loop: "Vocal over loop",
  lyric_loop: "Lyric loop",
  scratch_in: "Scratch in",
  spinback: "Spinback",
  brake: "Brake",
  fade: "Fade",
  cut: "Cut on the one",
  echo_cut: "Echo cut",
  filter_swap: "Filter swap",
  bend: "Tempo bend",
  roll_drop: "Roll into drop",
  drums_in: "Drums in",
  drum_bridge: "Drum bridge",
  acapella_drop: "A cappella drop",
  trade: "Back and forth",
  ease: "Ease over",
  filter_out: "Filter out",
  bass_swap: "Bass swap",
  drop_swap: "Drop swap",
  vocal_throw: "Echo throw",
  reverse_in: "Reverse swell",
  stutter_in: "Stutter in",
  gate_chop: "Gate chop",
  scratch_out: "Scratch out",
  freeze_wash: "Reverb freeze",
  ride: "Tempo ride",
  double_drop: "Double drop",
  juggle: "Beat juggle",
};

export function clock(s: number): string {
  if (!isFinite(s) || s < 0) s = 0;
  const m = Math.floor(s / 60), r = Math.floor(s % 60);
  return `${m}:${r.toString().padStart(2, "0")}`;
}
