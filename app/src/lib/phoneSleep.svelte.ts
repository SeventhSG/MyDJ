// The sleep timer: fades the music out and pauses it, after some minutes or as this song ends.

import { phone } from "./phone.svelte";
import { offline } from "./offline.svelte";
import { livePlayer } from "./phoneMedia.svelte";

const FADE_S = 4;
const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));

class PhoneSleep {
  /** Minutes chosen, "song", or 0 for off. */
  mode = $state<number | "song">(0);
  /** Seconds left, for a timer in minutes. */
  left = $state(0);
  readonly label = $derived(this.mode === "song" ? "This song" : this.left > 90 ? `${Math.ceil(this.left / 60)} min` : `${Math.max(0, Math.ceil(this.left))} s`);

  private until = 0;
  private lastT = 0;
  private tick: ReturnType<typeof setInterval> | undefined;

  private get player() { return offline.current ? offline : livePlayer; }

  set(mode: number | "song") {
    clearInterval(this.tick);
    this.mode = mode;
    if (!mode) return;
    this.lastT = this.player.t;
    if (typeof mode === "number") { this.left = mode * 60; this.until = Date.now() + mode * 60_000; }
    this.tick = setInterval(() => this.check(), 500);
  }

  private check() {
    if (this.mode !== "song") {
      this.left = (this.until - Date.now()) / 1000;
      if (this.left <= FADE_S) void this.stop();
      return;
    }
    // The moment just before the next song starts to come in. A jump over it (skipping) does not count.
    const p = this.player, t = p.t, was = this.lastT;
    this.lastT = t;
    if (t > was && t - was < 5 && p.timeline?.transitions.some((x) => x.start - FADE_S > was && x.start - FADE_S <= t)) void this.stop();
  }

  private async stop() {
    this.set(0);
    const p = this.player, saved = !!offline.current;
    if (!p.playing) return;
    const heard = saved || phone.listening;
    const level = (v: number) => (saved ? offline.level(v) : phone.level(v * phone.volume));
    try {
      for (let i = 19; heard && i >= 0; i--) { level(i / 20); await wait((FADE_S * 1000) / 20); }
      if (p.playing) p.toggle();
      // What the PC already sent is still on its way here: stay silent until it has passed.
      if (heard && !saved) await wait((phone.lag + 0.5) * 1000);
    } finally {
      if (heard) level(1);
    }
  }
}

export const sleep = new PhoneSleep();
