// MyDJ on the soundboard: now and then a sound on one of the set's big moments (a big drop, a
// fake drop, a run-back), timed to land exactly on the hit.
//
// Kept rare, the way DJs say it works (docs/hype-research.md): only every second big moment, never
// two within a minute, never in a chill set, and only where the genre takes it. Rap gets a horn,
// pop and party a short shout, dance a boom; rock, chill and sad songs get nothing.
import { engine, type Sound } from "./engine";
import type { App } from "./state.svelte";
import { fxSpeed } from "./ui/FxPad.svelte";

const BIG = new Set(["big_drop", "fake_drop", "run_back"]);
const LEAD_MIN = 0.25;        // s before the hit: closer than this and it is too late to fire
const LEAD_MAX = 1.5;         // s before the hit: the moment is picked up this far ahead
const MIN_GAP_S = 60;         // set seconds between two of MyDJ's sounds
const EVERY = 2;              // fire on every second big moment

/** Which kinds of sound suit a song, best first, or none. */
function kindsFor(genre: string | undefined, vibe: string | undefined): string[] {
  if (vibe === "sad" || vibe === "chill") return [];
  const g = (genre ?? "").toLowerCase();
  if (/rap|hip hop|trap|phonk|drill|dancehall|reggae/.test(g)) return ["horn", "siren"];
  if (/pop folk|chalga|turkish pop|greek|folk|kyuchek|balkan/.test(g)) return ["horn", "shout"];
  if (/dance|house|edm|techno|club|electro/.test(g)) return ["boom"];
  if (/pop/.test(g)) return ["shout", "boom"];
  if (/rock|chill|ballad/.test(g)) return [];
  return vibe === "hype" ? ["horn", "boom"] : [];
}

export class AutoSounds {
  private sounds: Sound[] = [];
  private done = new Set<string>();
  private seen = 0;                  // big moments passed, fired or not
  private lastAt = -Infinity;        // set time of the last sound MyDJ fired
  private turn = 0;
  private timer: ReturnType<typeof setInterval> | undefined;
  private lastT = 0;

  constructor(private app: App) {}

  start() {
    if (this.timer) return;
    this.timer = setInterval(() => this.tick(), 200);
  }

  /** The sounds folder changed (or was first read). */
  setSounds(s: Sound[]) {
    this.sounds = s;
  }

  private async ensureSounds() {
    if (this.sounds.length) return;
    try {
      this.sounds = (await engine.sounds()).sounds;
    } catch {
      /* engine not up yet: next tick */
    }
  }

  private pick(kinds: string[]): Sound | null {
    for (const k of kinds) {
      const of = this.sounds.filter((s) => s.kind === k);
      if (of.length) return of[this.turn++ % of.length];
    }
    return null;
  }

  private tick() {
    const a = this.app;
    const tl = a.timeline;
    const T = a.t;
    // A jump back (seek or a new set) starts the count again.
    if (T < this.lastT - 2) {
      this.done.clear();
      this.lastAt = -Infinity;
    }
    this.lastT = T;
    if (!a.settings.autoSounds || !a.playing || !tl || a.settings.mood === "chill") return;
    for (const d of tl.decks) {
      for (const [hit, kind] of d.remix ?? []) {
        if (!BIG.has(kind)) continue;
        const ahead = hit - T;
        if (ahead < LEAD_MIN || ahead > LEAD_MAX) continue;
        const key = `${d.index}:${hit}`;
        if (this.done.has(key)) continue;
        this.done.add(key);
        this.seen++;
        if (this.seen % EVERY !== 0 || hit - this.lastAt < MIN_GAP_S) continue;
        const kinds = kindsFor(d.genre, d.vibe);
        if (!kinds.length) continue;
        void this.fire(kinds, hit);
      }
    }
  }

  private async fire(kinds: string[], hit: number) {
    await this.ensureSounds();
    const s = this.pick(kinds);
    if (!s) return;
    const speed = fxSpeed();
    const delay = Math.max(0, (hit - this.app.t) / (speed || 1));
    this.lastAt = hit;
    try {
      await engine.soundPlay(s.id, delay, 0.85);
    } catch {
      /* a sound that will not play is not worth a toast in the middle of a set */
    }
  }
}
