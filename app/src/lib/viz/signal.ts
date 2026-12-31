// The visualizer's ears. It turns what MyDJ knows about the set (beat grids, the plan, each
// song's key) and what the speakers are doing right now (24 band levels, about 30 times a second)
// into one set of smooth values for every drawn frame.
//
// The beat comes from the planned grid, not from guessing at the audio, so the pulses land exactly
// where the music's beats are. The live bands only supply amplitude and texture. When the set has
// no grid for this moment, a bass-flux detector stands in.

import type { DeckPlan, Timeline } from "../engine";
import { barFireworks, dropConfetti, midnightBursts, volley, type Burst } from "./bursts";

export type SlimDeck = {
  index: number; title: string; start: number; end: number; bpm: number; key?: string; vibe?: string; genre?: string;
  sections?: [number, number][];
  bar_s: number; phase0: number; beats?: number[]; bars?: number[];
  low?: number[];             // the song's own bass as it is mixed, LOW_HZ values a second from start, 0..100
};
/** A moment the music lands: when, how big (0..1), and where its build-up starts. */
export type Drop = [at: number, power: number, build: number];
export type SlimTransition = { a: number; b: number; start: number; end: number; move: string; variation?: number };
export type SlimTimeline = { decks: SlimDeck[]; transitions: SlimTransition[]; drops?: Drop[] };

export const LOW_HZ = 40;
const lows = new WeakMap<object, number[]>();

/** Level of an EQ or fader line at t; no line means untouched. */
function lineAt(points: [number, number][] | undefined, t: number): number {
  if (!points?.length) return 1;
  let i = 0;
  while (i < points.length && points[i][0] <= t) i++;
  if (i === 0) return points[0][1];
  if (i === points.length) return points[i - 1][1];
  const [t0, v0] = points[i - 1], [t1, v1] = points[i];
  return t1 === t0 ? v1 : v0 + ((v1 - v0) * (t - t0)) / (t1 - t0);
}

/** The bass of one song from its measured wave, with the mix's own fader and EQ moves on it. Each
 *  kick stands out from the bass note under it, so a sustained line does not flatten the picture. */
function bassLine(d: DeckPlan): number[] | undefined {
  const fine = d.fine;
  if (!fine?.length) return undefined;
  const kept = lows.get(fine);
  if (kept) return kept;
  const n = Math.max(1, Math.ceil((d.end - d.start) * LOW_HZ) + 1);
  const raw = new Float32Array(n).fill(-1);
  for (const [t, amp, low] of fine) {
    const i = Math.round((t - d.start) * LOW_HZ);
    if (i >= 0 && i < n) raw[i] = Math.max(raw[i], amp * low);
  }
  for (let i = 0; i < n; i++) if (raw[i] < 0) raw[i] = i ? raw[i - 1] : 0;
  const ref = Math.max(0.12, Array.from(raw).sort((a, b) => a - b)[Math.floor(n * 0.96)]);
  const w = Math.round(LOW_HZ * 0.45);
  const out = Array.from(raw, (v, i) => {
    let least = 1;
    for (let k = Math.max(0, i - w); k <= Math.min(n - 1, i + w); k++) if (raw[k] < least) least = raw[k];
    const bed = least * 0.78, t = d.start + i / LOW_HZ;
    const hit = clamp((v - bed) / Math.max(0.08, ref - bed));
    return Math.round(100 * hit * lineAt(d.env?.gain, t) * lineAt(d.env?.low, t) * lineAt(d.env?.inst, t));
  });
  lows.set(fine, out);
  return out;
}

// How hard each planned moment lands. The kinds come from the engine's remix plan (remix.py).
const POWER: Record<string, number> = { big_drop: 1, fake_drop: 1, run_back: 0.92, drop_out: 0.65, drum_break: 0.6, filter_build: 0.65, bass_ride: 0.6, roll_in: 0.6 };

/** Every real drop in the set: the ones MyDJ plans, the hook of an incoming song, and the places
 *  where a song's own bass comes back after a quiet stretch. */
function dropsOf(tl: Timeline): Drop[] {
  const all: Drop[] = [];
  for (const d of tl.decks) {
    for (const [at, kind, build] of d.remix ?? []) if (POWER[kind]) all.push([at, POWER[kind], build]);
    const b = d.bars ?? [];
    for (let i = 2; i + 1 < b.length; i++) {
      const before = (b[i - 1][3] + b[i - 2][3]) / 2, after = (b[i][3] + b[i + 1][3]) / 2;
      if (after - before > 0.32 && b[i][2] > 0.6 && b[i][2] - b[i - 1][2] > 0.12) {
        all.push([b[i][0], after - before > 0.6 ? 0.92 : 0.7, b[i - 2][0]]);
      }
    }
  }
  for (const x of tl.transitions) {
    const at = x.drop;
    if (at !== undefined && Number.isFinite(at)) all.push([at, /drop|^cut$|acapella/.test(x.move) ? 0.75 : 0.45, Math.min(at, x.start)]);
  }
  all.sort((a, b) => a[0] - b[0]);
  const out: Drop[] = [];
  for (const d of all) {
    const last = out[out.length - 1];
    if (!last || d[0] - last[0] > 3) out.push([...d]);
    else if (d[1] > last[1]) out[out.length - 1] = [d[0], d[1], Math.min(d[2], last[2])];
  }
  return out;
}

/** What the visualizer needs from a plan: small enough to send to the pop-out window. */
export function slim(tl: Timeline | null): SlimTimeline | null {
  if (!tl) return null;
  const r = (x: number) => Math.round(x * 1000) / 1000;
  const titles = new Map(tl.decks.map(d => [d.index, d.title]));
  let lastSpecial = -4;
  return {
    decks: tl.decks.map((d) => ({
      index: d.index, title: d.title, start: d.start, end: d.end, bpm: d.bpm, key: d.key, vibe: d.vibe, genre: d.genre,
      sections: d.bars?.map(([start, , energy]) => [r(start), r(energy)]),
      bar_s: d.bar_s, phase0: d.phase0,
      beats: d.grid?.beats?.length ? d.grid.beats.map(r) : undefined,
      bars: d.grid?.bars?.length ? d.grid.bars.map(r) : undefined,
      low: bassLine(d),
    })),
    drops: dropsOf(tl),
    transitions: tl.transitions.map((x, i) => {
      const id = JSON.stringify([titles.get(x.a), x.move, titles.get(x.b)]);
      // Leave at least two ordinary mixes between specials. Skip very short cuts.
      const special = x.end - x.start >= 1 && i - lastSpecial >= 3 && hash(id) < 0.3;
      if (special) lastSpecial = i;
      return { a: x.a, b: x.b, start: x.start, end: x.end, move: x.move,
        variation: special ? 1 + Math.floor(hash(id + "/encore") * 3) : 0 };
    }),
  };
}

export type VizSource = {
  now(): number;                       // the set clock, advancing between position reports
  playing(): boolean;
  timeline(): SlimTimeline | null;
  lite(): boolean;
  bands(): Promise<number[]>;          // dB per band, 24 of them
  /** What the DJ allows. A source without this (a transition video) gets the plain scenes. */
  prefs?(): { confetti: boolean; strobe: boolean };
  /** New Year's Eve: seconds to midnight (below zero once it has struck), or null when no show is on. */
  midnight?(): { left: number; year: number } | null;
};

/** How a transition move looks. Each family has its own treatment in fx(). */
export type Family = "smooth" | "trails" | "glitch" | "blur" | "impact";
export function familyOf(move: string): Family {
  if (/echo|roll_drop/.test(move)) return /roll_drop/.test(move) ? "impact" : "trails";
  if (/scratch|bend|spinback|brake|lyric_loop|loop_roll|vocal_over_loop/.test(move)) return "glitch";
  if (/filter|ease|fade|bass_swap/.test(move)) return "blur";
  if (/^cut$|acapella|drums_in|drop/.test(move)) return "impact";
  return "smooth";
}

export type Fx = { aber: number; blur: number; jit: number; trail: number; flash: number; desat: number; zoom: number };

export type Frame = {
  t: number;                // set time
  clock: number;            // animation time: runs faster when the music is bigger
  bands: Float32Array;      // 0..1, smoothed, normalised against the loudest recent level
  db: Float32Array;         // absolute filter levels, independent of the scene gain
  history: Float32Array;
  hit: number; hitAge: number; force: number;
  fresh: boolean;
  bass: number; mid: number; high: number; energy: number;
  beat: number;             // soft attack from the beat grid
  phase: number;            // 0..1 through the beat
  bar: number;              // soft attack from the bar line
  beatN: number;            // beat counter
  look: Look; rotation: number; shimmer: number; driftX: number; driftY: number; section: number;
  idle: number;             // 1 when nothing plays: the scene breathes on its own
  tr: number;               // transition envelope 0..1..0
  trP: number;              // progress through the transition, -1 when none
  family: Family;
  variation: number;
  changes: number;
  kick: number;             // an impact, rate limited
  title: string; next: string; deck: number;
  fx: Fx;
  trail: Float32Array;      // the bass of the last two seconds, newest first, TRAIL_HZ a second
  trailAt: number;          // 0..1 of the way to the next step of the trail
  beatClock: number;        // beats, counted without jumps
  drop: number; dropAge: number; dropPower: number;   // the drop's envelope, seconds since it, how big
  build: number;            // 0..1 through the build-up to the next drop
  show: number;             // seconds into the midnight show, -1 outside it
  year: number;
  fireworks: Burst[]; confetti: Burst[];
};

export const TRAIL = 64;
export const TRAIL_HZ = 32;
const NB = 24;
// Filter centres in app/src-tauri/src/spectrum.rs, grouped by frequency.
export const ranges = [
  { name: "Sub-bass", start: 0, end: 2 },
  { name: "Bass", start: 2, end: 8 },
  { name: "Low mids", start: 8, end: 10 },
  { name: "Mids", start: 10, end: 16 },
  { name: "Highs", start: 16, end: NB },
];

export function spectrumStats(db: Float32Array) {
  return ranges.map(({ start, end }) => {
    let peak = start;
    for (let i = start + 1; i < end; i++) if (db[i] > db[peak]) peak = i;
    const hz = Math.round(40 * 400 ** (peak / (NB - 1)));
    return db[peak] <= -89.5 ? null : { hz, db: Math.round(db[peak]) };
  });
}
const clamp = (x: number, a = 0, b = 1) => Math.min(b, Math.max(a, x));
const smooth = (a: number, b: number, x: number) => { const t = clamp((x - a) / (b - a)); return t * t * (3 - 2 * t); };

function hash(s: string): number {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); }
  return ((h >>> 0) % 10000) / 10000;
}

/** Camelot key to colour: neighbouring keys sit 15 degrees apart on a teal to magenta arc, so a
 *  harmonic mix glides between near hues. Red is left out on purpose: it means an error here. */
export function keyColour(key: string | undefined, title: string): { hue: number; minor: boolean } {
  const m = /^(\d{1,2})\s*([ABab])/.exec(key ?? "");
  if (m) return { hue: 164 + (((+m[1] - 1) % 12) + 12) % 12 * 15, minor: m[2].toUpperCase() === "A" };
  return { hue: 164 + hash(title) * 165, minor: hash(title + "m") > 0.5 };
}

type RGB = [number, number, number];
export const params = [
  "speed", "punch", "wave", "thick", "glow", "contrast", "layers", "bars", "barW",
  "spin", "seed", "stars", "twinkle", "drift", "weave", "petals", "ripple", "impact",
] as const;
export type Look = Record<typeof params[number], number> & { c1: RGB; c2: RGB; c3: RGB; c4: RGB; c5: RGB };

function rgb(h: number, s: number, v: number): RGB {
  const ch = (n: number) => v * (1 - s * clamp(2 - Math.abs((h / 60 + n) % 6 - 3)));
  return [ch(0), ch(4), ch(2)];
}

// Each family has a shadow, a dominant hue, an accent and a highlight.
// The key stays on the low end of the gradient across every family.
const palettes = [
  [256, 288, 322, 267], // violet
  [160, 126, 78, 105],  // lime
  [222, 201, 168, 183], // glacier
  [300, 324, 45, 315],  // orchid
  [185, 157, 121, 164], // jade
  [263, 232, 198, 218], // cobalt
  [38, 48, 82, 54],     // gold
  [234, 188, 152, 193], // lagoon
  [275, 311, 252, 300], // amethyst
  [132, 81, 46, 69],    // citron
] as const;

function songLook(d?: SlimDeck): Look {
  const title = d?.title || "Midnight";
  const seed = hash(title), variant = hash(title + "/light");
  const { hue, minor } = keyColour(d?.key, title);
  const rows = d?.sections;
  const power = rows?.length ? rows.reduce((sum, row) => sum + row[1], 0) / rows.length : 0.5;
  let bpm = d?.bpm || 108;
  if (bpm < 90 && power > 0.58) bpm *= 2;
  else if (bpm > 155 && power < 0.4) bpm /= 2;
  const pace = smooth(65, 165, bpm);
  const mood = ({ sad: 0, chill: 0.25, groove: 0.62, hype: 1 } as Record<string, number>)[d?.vibe ?? ""]
    ?? (0.12 + 0.46 * power + 0.32 * pace);
  const drive = clamp(0.72 * mood + 0.22 * pace + 0.06 * seed);
  const genre = d?.genre?.toLowerCase() ?? "";
  const rap = /rap|hip hop/.test(genre), dance = genre === "dance";
  const warm = /pop folk|turkish pop|greek/.test(genre);
  const sat = clamp(0.54 + mood * 0.38 + (minor ? 0.07 : 0));
  const pick = (variant + hash(title + "/palette") * 0.71 + seed * 0.41) % 1;
  const choices = mood < 0.12 ? [2, 5, 7, 8] : rap ? [5, 0, 6, 4, 8] : warm ? [3, 6, 9, 0]
    : dance ? [1, 2, 4, 5, 7, 8] : null;
  const family = choices ? choices[Math.floor(pick * choices.length)] : Math.floor(pick * palettes.length);
  const [shadow, body, accent, light] = palettes[family];
  const shift = (seed - 0.5) * 10;
  const tint = (h: number, s: number, v: number) => rgb(clamp(h + shift, 38, 331), s, v);
  return {
    c1: rgb(hue, sat, (minor ? 0.83 : 1) - (rap ? 0.11 : 0)),
    c2: tint(body, sat, 1),
    c3: tint(light, 0.38 + drive * 0.28, 1),
    c4: tint(shadow, clamp(sat + 0.12), minor ? 0.8 : 0.92),
    c5: tint(rap ? 48 : accent, sat, 1),
    speed: 0.46 + 0.92 * drive, punch: 0.34 + 0.85 * drive,
    wave: 0.72 + 0.45 * drive + 0.15 * variant, thick: 1.45 - 0.74 * drive,
    glow: 0.63 + 0.55 * drive + (dance ? 0.19 : 0), contrast: 0.82 + 0.33 * drive + (genre === "rock" ? 0.14 : 0),
    layers: 5 + Math.round(4 * (0.65 * drive + 0.35 * variant)),
    bars: 48 + 2 * Math.round(32 * (0.8 * drive + 0.2 * variant)), barW: 0.0056 - 0.0025 * drive,
    spin: (variant < 0.5 ? -1 : 1) * (0.005 + 0.012 * drive), seed,
    stars: 0.1 + 0.55 * drive, twinkle: 0.5 + drive, drift: 6.283185 * hash(title + "/sky"),
    weave: clamp(0.65 * drive + 0.65 * hash(title + "/fold") - 0.12),
    petals: smooth(0.18, 0.92, drive) * (0.5 + variant * 0.5),
    ripple: smooth(0.12, 0.85, hash(title + "/orbit")),
    impact: smooth(0.28, 0.8, mood),
  };
}

function morph(out: Look, a: Look, b: Look, p: number) {
  for (const k of params) out[k] = a[k] + (b[k] - a[k]) * p;
  for (const k of colours) {
    for (let i = 0; i < 3; i++) out[k][i] = a[k][i] + (b[k][i] - a[k][i]) * p;
  }
}
const colours = ["c1", "c2", "c3", "c4", "c5"] as const;

function section(d: SlimDeck | undefined, t: number) {
  const rows = d?.sections;
  if (!rows?.length) return 0.5;
  let lo = 0, hi = rows.length;
  while (lo + 1 < hi) {
    const mid = (lo + hi) >> 1;
    if (rows[mid][0] <= t) lo = mid; else hi = mid;
  }
  return clamp(rows[lo][1]);
}

// Start at the grid crossing, with a continuous tail at the next beat.
function pulse(p: number) {
  return 1.32 * (1 - Math.exp(-40 * p)) * (Math.exp(-3.2 * p) - Math.exp(-3.2));
}

function find(xs: number[], t: number): number {
  let lo = 0, hi = xs.length - 1;
  if (!xs.length || t < xs[0]) return -1;
  while (hi - lo > 1) { const m = (lo + hi) >> 1; if (xs[m] <= t) lo = m; else hi = m; }
  return t >= xs[hi] ? hi : lo;
}

/** Bar lines from four seconds ago to one second ahead. */
function barsNear(d: SlimDeck, t: number): number[] {
  const out: number[] = [];
  if (d.bars && d.bars.length > 2) {
    for (let i = Math.max(0, find(d.bars, t - 4)); i < d.bars.length && d.bars[i] < t + 1; i++) out.push(d.bars[i]);
  } else if (d.bar_s > 0.4 && Number.isFinite(d.phase0)) {
    for (let k = Math.ceil((t - 4 - d.phase0) / d.bar_s); d.phase0 + k * d.bar_s < t + 1; k++) out.push(d.phase0 + k * d.bar_s);
  }
  return out;
}

export class Signal {
  private tgt = new Float32Array(NB).fill(0);
  private levels = new Float32Array(NB).fill(-90);
  private floor = 0;
  private hitAge = 1;
  private force = 0;
  private cur = new Float32Array(NB).fill(0);
  private peak = 0.6;
  private busy = false;
  private lastPoll = 0;
  private lastBands = -1e9;
  private live = 0;
  private clock = 0;
  private plan?: SlimTimeline | null;
  private looks = new Map<number, { deck: SlimDeck; look: Look }>();
  private fallback = songLook();
  private target = songLook();
  private settleUntil = 0;
  private kickEnv = 0; private kickShown = 0; private lastKick = -1e9; private trSeen = -1; private landed = false;
  private slow = 0; private lastFlux = -1e9; private fluxPulse = 0; private energy = 0;
  private deckHint = 0; private trHint = 0;
  private reduce = false;
  private bassNow = 0; private trailAcc = 0; private dropSeen = -1; private strobe = 0; private strobeBeat = -1;
  readonly out: Frame = {
    db: new Float32Array(NB).fill(-90), history: new Float32Array(NB * 8).fill(-90), fresh: false,
    hit: 0, hitAge: 1, force: 0,
    t: 0, clock: 0, bands: new Float32Array(NB), bass: 0, mid: 0, high: 0, energy: 0, beat: 0, phase: 0, bar: 0, beatN: 0,
    look: songLook(), rotation: 0, shimmer: 0, driftX: 0, driftY: 0, section: 0.5, idle: 1,
    tr: 0, trP: -1, family: "smooth", variation: 0, changes: 0, kick: 0, title: "", next: "", deck: -1,
    fx: { aber: 0, blur: 0, jit: 0, trail: 0.4, flash: 0, desat: 0, zoom: 0 },
    trail: new Float32Array(TRAIL), trailAt: 0, beatClock: 0, drop: 0, dropAge: -1, dropPower: 0, build: 0,
    show: -1, year: 0, fireworks: [], confetti: [],
  };

  constructor(private src: VizSource, reduce?: boolean) {
    if (reduce !== undefined) this.reduce = reduce;
    else if (typeof matchMedia !== "undefined") this.reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  }

  private poll(now: number, playing: boolean) {
    if (!playing || this.busy || now - this.lastPoll < 30) return;
    this.lastPoll = now;
    this.busy = true;
    this.src.bands().then((db) => {
      if (!Array.isArray(db) || db.length < NB) return;
      for (let i = 0; i < NB; i++) {
        this.levels[i] = Number.isFinite(db[i]) ? clamp(db[i], -90, 12) : -90;
        this.tgt[i] = clamp((this.levels[i] + 66) / 54);
      }
      this.lastBands = now;
    }).catch(() => {}).finally(() => { this.busy = false; });
  }

  private kick(amount: number, now: number) {
    if (now - this.lastKick < 340) return;       // at most about three a second: no strobing
    this.lastKick = now;
    this.kickEnv = Math.max(this.kickEnv, amount);
  }

  step(dt: number, nowMs: number): Frame {
    dt = clamp(dt, 0.001, 0.1);
    const o = this.out;
    const playing = this.src.playing();
    this.poll(nowMs, playing);
    const t = this.src.now();
    const tl = this.src.timeline();

    // Live bands, smoothed between polls so a 60 Hz picture does not step at 30 Hz.
    const fresh = playing && nowMs - this.lastBands < 400;
    o.fresh = fresh;
    this.live += ((fresh ? 1 : 0) - this.live) * (1 - Math.exp(-dt * 2.5));
    let top = 0;
    for (let i = 0; i < NB; i++) {
      const db = fresh ? this.levels[i] : -90;
      o.db[i] += (db - o.db[i]) * (1 - Math.exp(-dt * (db > o.db[i] ? 20 : 5)));
      const breathe = 0.16 + 0.1 * Math.sin(this.clock * 0.7 + i * 0.5) + 0.06 * Math.sin(this.clock * 0.31 + i * 1.3);
      const goal = this.tgt[i] * this.live + breathe * (1 - this.live);
      const k = goal > this.cur[i] ? 1 - Math.exp(-dt * 20) : 1 - Math.exp(-dt * 5);
      this.cur[i] += (goal - this.cur[i]) * k;
      if (this.cur[i] > top) top = this.cur[i];
    }
    // The loudest recent level sets the scale, so a quiet song and a loud one both fill the picture.
    this.peak = Math.max(0.5, top, this.peak * Math.exp(-dt * 0.06));
    let b = 0, m = 0, h = 0;
    for (let i = 0; i < NB; i++) {
      const v = clamp(this.cur[i] / this.peak);
      o.bands[i] = v;
      if (i < 6) b += v; else if (i < 16) m += v; else h += v;
    }
    o.bass = b / 6; o.mid = m / 10; o.high = h / 8;
    const en = (o.bass * 1.2 + o.mid + o.high * 0.6) / 2.8;
    this.energy += (en - this.energy) * (1 - Math.exp(-dt * (en > this.energy ? 14 : 3)));
    o.energy = this.energy;
    o.idle = 1 - this.live;

    // Where we are in the plan.
    let deck: SlimDeck | null = null, next: SlimDeck | null = null;
    let tr: SlimTransition | null = null;
    o.changes = 0;
    if (tl && tl.decks.length) {
      const ds = tl.decks;
      let i = Math.min(this.deckHint, ds.length - 1);
      if (!(ds[i].start <= t) || (i + 1 < ds.length && ds[i + 1].start <= t)) {
        i = 0;
        while (i + 1 < ds.length && ds[i + 1].start <= t) i++;
      }
      this.deckHint = i;
      deck = ds[i]; next = ds[i + 1] ?? null;
      const ts = tl.transitions;
      let j = Math.min(this.trHint, Math.max(0, ts.length - 1));
      if (ts.length && !(ts[j].start <= t)) { j = 0; }
      while (j + 1 < ts.length && ts[j + 1].start <= t) j++;
      this.trHint = j;
      if (ts.length) o.changes = j + Number(t >= (ts[j].start + ts[j].end) * 0.5);
      if (ts.length && ts[j].start <= t && t <= ts[j].end) tr = ts[j];
    }

    o.deck = deck ? deck.index : -1;
    o.title = deck ? deck.title : "";
    o.next = next ? next.title : "";

    const seek = this.plan !== undefined && Math.abs(t - o.t) > 0.25;
    o.t = t;
    if (this.plan !== tl) {
      this.looks.clear();
      for (const d of tl?.decks ?? []) this.looks.set(d.index, { deck: d, look: songLook(d) });
      if (this.plan !== undefined) this.settleUntil = nowMs + 4000;
      else morph(o.look, this.fallback, this.looks.get(o.deck)?.look ?? this.fallback, 1);
      this.plan = tl;
    }
    const a = this.looks.get(tr?.a ?? o.deck), incoming = this.looks.get(tr?.b ?? o.deck);
    const p = tr ? smooth(0, 1, (t - tr.start) / Math.max(0.1, tr.end - tr.start)) : 0;
    morph(this.target, a?.look ?? this.fallback, incoming?.look ?? this.fallback, p);
    if (seek) this.settleUntil = nowMs + 4000;
    const catchUp = smooth(0, 4000, this.settleUntil - nowMs);
    const easing = 1 - Math.exp(-dt * 1.55);
    morph(o.look, o.look, this.target, tr ? 1 - catchUp * (1 - easing) : easing);
    const level = section(a?.deck, t) * (1 - p) + section(incoming?.deck, t) * p;
    o.section += (level - o.section) * (1 - Math.exp(-dt * 2.8));

    // A chain of short followers lets the trace flow into its own recent history.
    if (seek) { o.history.fill(-90); o.trail.fill(0); }
    const follow = 1 - Math.exp(-dt * 18);
    for (let i = o.history.length - 1; i >= 0; i--) {
      const before = i < NB ? o.db[i] : o.history[i - NB];
      o.history[i] += (before - o.history[i]) * follow;
    }

    // Compare 40-191 Hz against its own rolling floor. Sustained bass should
    // swell the picture once, then leave room for the next kick.
    let low = 0;
    for (let i = 0; i < 7; i++) low = Math.max(low, smooth(-55, -12, this.levels[i]));
    this.hitAge += dt;
    if (!fresh || seek || this.reduce) {
      this.floor = low;
      this.force = 0;
    } else {
      const onset = smooth(0.045, 0.33, low - this.floor) * smooth(0.32, 0.88, low);
      if (onset > 0.06 && this.hitAge > 0.26) {
        this.hitAge = 0;
        this.force = onset * o.look.impact;
      } else if (this.hitAge < 0.07) this.force = Math.max(this.force, onset * o.look.impact);
      this.floor += (low - this.floor) * (1 - Math.exp(-dt * 5));
    }
    const age = this.hitAge;
    o.hitAge = age;
    o.force = this.force;
    o.hit = this.force * 2.45 * (1 - Math.exp(-25 * age)) ** 2 * Math.exp(-8 * age);

    // Integrate rates separately. Changing a rate must never rescale elapsed time.
    const run = (0.42 + 0.58 * this.energy + 0.4 * o.section) * o.look.speed;
    const advance = dt * (o.idle * 0.32 + (1 - o.idle) * run) * (this.reduce ? 0.4 : 1);
    this.clock += advance;
    o.clock = this.clock;
    o.rotation += advance * o.look.spin;
    o.shimmer += advance * o.look.twinkle;
    o.driftX += advance * Math.cos(o.look.drift);
    o.driftY += advance * Math.sin(o.look.drift);

    // The beat, from the grid.
    let phase = 0, beatN = 0, barPhase = 0, haveGrid = false;
    if (deck && playing) {
      const d = deck;
      if (d.beats && d.beats.length > 8) {
        const i = find(d.beats, t);
        if (i >= 0 && i < d.beats.length - 1) {
          const len = d.beats[i + 1] - d.beats[i];
          phase = clamp((t - d.beats[i]) / len); beatN = i; haveGrid = true;
        }
      }
      if (!haveGrid && d.bar_s > 0.2 && Number.isFinite(d.phase0)) {
        const step = d.bar_s / 4;
        const ph = (t - d.phase0) / step;
        beatN = Math.floor(ph); phase = ph - beatN; haveGrid = true;
      }
      if (haveGrid) {
        if (d.bars && d.bars.length > 2) {
          const i = find(d.bars, t);
          barPhase = i >= 0 && i < d.bars.length - 1 ? clamp((t - d.bars[i]) / (d.bars[i + 1] - d.bars[i])) : (beatN & 3) / 4 + phase / 4;
        } else barPhase = (((beatN % 4) + 4) % 4) / 4 + phase / 4;
      }
    }
    if (playing && !haveGrid) {
      // No grid for this moment: a kick shows as a jump in the bass.
      const flux = o.bass - this.slow;
      this.slow += (o.bass - this.slow) * (1 - Math.exp(-dt * 3));
      if (flux > 0.14 && nowMs - this.lastFlux > 280) { this.lastFlux = nowMs; this.fluxPulse = 1; beatN++; }
      this.fluxPulse *= Math.exp(-dt * 5);
      o.beat = pulse(1 - this.fluxPulse) * o.look.punch; o.phase = clamp(1 - this.fluxPulse); o.bar = o.beat * 0.5;
    } else if (playing) {
      const strength = 0.55 + 0.45 * Math.min(1, o.bass * 1.2 + 0.2);
      o.beat = pulse(phase) * strength * o.look.punch;
      o.phase = phase;
      o.bar = pulse(barPhase) * strength;
    } else {
      o.beat *= Math.exp(-dt * 4); o.bar *= Math.exp(-dt * 4); o.phase = 0;
    }
    if (this.reduce) { o.beat *= 0.35; o.bar *= 0.35; }
    o.beatN = beatN;

    // Transitions: an envelope, and one effect per family of move.
    let trP = -1, env = 0, family: Family = "smooth";
    if (tr) {
      trP = clamp((t - tr.start) / Math.max(0.1, tr.end - tr.start));
      env = Math.sin(Math.PI * trP);
      family = familyOf(tr.move);
      const id = tr.start;
      if (this.trSeen !== id) {
        this.trSeen = id; this.landed = false;
        this.kick(family === "impact" ? 0.75 : 0.4, nowMs);          // the swell as it begins
      }
      if (!this.landed && trP > 0.72) { this.landed = true; this.kick(family === "impact" ? 1 : 0.55, nowMs); }
    } else {
      this.trSeen = -1;
    }
    o.tr = env; o.trP = trP; o.family = family;
    o.variation = this.reduce ? 0 : tr?.variation ?? 0;
    this.kickEnv *= Math.exp(-dt * 4.6);
    this.kickShown += (this.kickEnv - this.kickShown) * (1 - Math.exp(-dt * 38));   // eased in: no hard flash
    o.kick = this.kickShown;

    if (this.src.prefs) this.party(dt, nowMs, t, tl, deck, playing, fresh, low, haveGrid);

    const calm = this.reduce ? 0.3 : 1;
    const f = o.fx;
    f.aber = 0; f.blur = 0; f.jit = 0; f.desat = 0;
    f.trail = 0.42; f.zoom = 0;
    f.flash = 0;
    const e = env * 0.85 * calm;
    if (family === "trails") { f.trail += e * 0.46; f.aber += e * 0.003; f.zoom += e * 0.004; }
    else if (family === "glitch") { f.jit = e * (0.45 + 0.55 * o.beat) * calm; f.aber += e * 0.007 * calm; f.zoom += e * 0.006 * o.beat; }
    else if (family === "blur") { f.blur = e * 0.032; f.desat = e * 0.23; f.trail += e * 0.2; }
    else if (family === "impact") { f.aber += e * 0.004; f.blur = e * 0.02; }
    else { f.aber += e * 0.005 * calm; f.zoom += e * 0.016 * calm; f.blur = e * 0.025; }
    const kk = o.kick;
    f.zoom += kk * 0.022 * calm; f.aber += kk * 0.01 * calm; f.blur += kk * 0.035; f.flash = Math.min(0.26, kk * 0.26) * calm;
    // The build-up closes in slowly and the drop lets go of it.
    f.zoom += (o.build * o.build * 0.05 + o.drop * 0.02) * calm;
    f.desat = Math.min(0.5, f.desat + o.build * o.build * 0.22);
    f.flash = Math.max(f.flash, this.strobe * 0.7);
    return o;
  }

  /** The bass running outwards, the drops, confetti and fireworks. All of it is worked out from the
   *  set's clock, so it stays on the music through seeks and matches in a second window. */
  private party(dt: number, nowMs: number, t: number, tl: SlimTimeline | null, deck: SlimDeck | null,
                playing: boolean, fresh: boolean, low: number, haveGrid: boolean) {
    const o = this.out, prefs = this.src.prefs!();

    // The bass: the songs' measured waves where MyDJ has them, else the live level. The live level
    // also gates the measured one, so a bass killed by hand goes flat here too.
    let bass = 0;
    if (playing) {
      let measured = -1;
      for (const d of tl?.decks ?? []) {
        if (!d.low || t < d.start || t > d.end) continue;
        const x = (t - d.start) * LOW_HZ, i = Math.floor(x);
        const a = d.low[i] ?? 0, b = d.low[i + 1] ?? a;
        measured = Math.max(measured, (a + (b - a) * (x - i)) / 100);
      }
      bass = measured >= 0 ? measured * (fresh ? smooth(0.02, 0.4, low) : 1)
        : clamp(0.3 * low * low + 2.4 * Math.max(0, low - this.floor));
    }
    if (this.reduce) bass *= 0.25;
    this.bassNow += (bass - this.bassNow) * (1 - Math.exp(-dt * (bass > this.bassNow ? 55 : 14)));
    const step = 1 / TRAIL_HZ;
    this.trailAcc += dt;
    while (this.trailAcc >= step) {
      this.trailAcc -= step;
      o.trail.copyWithin(2, 1, TRAIL - 1);
      o.trail[1] = this.bassNow;
    }
    o.trail[0] = this.bassNow;
    o.trailAt = this.trailAcc / step;

    // Beats without jumps: run at the song's tempo and lean onto its grid.
    if (playing && deck) {
      o.beatClock += dt / Math.max(0.2, deck.bar_s / 4);
      if (haveGrid) {
        let off = o.phase - (o.beatClock % 1);
        off -= Math.round(off);
        o.beatClock += off * (1 - Math.exp(-dt * 6));
      }
    } else o.beatClock += dt * 0.5;

    // The last drop and the next one.
    o.dropAge = -1; o.dropPower = 0; o.build = 0;
    const drops = tl?.drops ?? [];
    let i = 0;
    while (i < drops.length && drops[i][0] <= t) i++;
    const last = drops[i - 1], next = drops[i];
    if (playing && last && t - last[0] < 14) { o.dropAge = t - last[0]; o.dropPower = last[1]; }
    if (playing && next && t >= next[2] && next[0] > next[2]) {
      o.build = clamp((t - next[2]) / (next[0] - next[2])) * smooth(0.4, 0.9, next[1]);
    }
    let id = last ? last[0] : -1, seed = last ? hash(String(last[0])) : 0;

    const midnight = this.src.midnight?.() ?? null;
    o.show = -1;
    o.year = midnight?.year ?? 0;
    if (midnight && midnight.left > 0 && midnight.left <= 10) o.build = Math.max(o.build, 1 - midnight.left / 10);
    if (midnight && midnight.left <= 0) {
      o.show = -midnight.left; o.build = 0; seed = 0.5;
      if (o.show < 12) { o.dropAge = o.show; o.dropPower = 1.6; id = -2; }
    }
    if (this.reduce) o.build = 0;
    o.drop = o.dropAge >= 0 && !this.reduce ? o.dropPower * Math.exp(-1.7 * o.dropAge) : 0;
    if (id !== this.dropSeen) {
      this.dropSeen = id;
      if (o.dropAge >= 0 && o.dropAge < 0.25 && o.dropPower >= 0.55) this.kick(1, nowMs);
    }

    // The strobe is off unless the DJ turns it on. Even then it shares the flash limiter, which
    // allows one flash every 340 ms: never more than three in any second.
    if (prefs.strobe && !this.reduce && playing && o.dropPower >= 0.9 && o.dropAge >= 0 && o.dropAge < 8) {
      const beat = Math.floor(o.beatClock);
      if (beat !== this.strobeBeat && nowMs - this.lastKick >= 340) { this.lastKick = nowMs; this.strobe = 1; }
      this.strobeBeat = beat;
    }
    this.strobe *= Math.exp(-dt * 17);

    o.fireworks = []; o.confetti = [];
    if (this.reduce) return;
    if (prefs.confetti && o.dropAge >= 0 && o.show < 0) dropConfetti(o.dropAge, o.dropPower, seed, o.confetti);
    if (o.show >= 0) midnightBursts(o.show, o.fireworks);
    else if (playing && deck) {
      if (o.section > 0.3 && o.energy > 0.08) barFireworks(t, barsNear(deck, t), o.section, o.fireworks);
      const big = next && next[1] >= 0.9 && next[0] - t < 1 ? next : last && last[1] >= 0.9 ? last : null;
      if (big) volley(t - big[0], hash(String(big[0])), o.fireworks);
    }
    if (o.show >= 0) {
      o.confetti = o.fireworks.filter((b) => b.kind < 10);
      o.fireworks = o.fireworks.filter((b) => b.kind >= 10);
    }
  }
}
