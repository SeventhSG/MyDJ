// The midnight show. On 31 December, while a set plays, the last 60 seconds count down and at 00:00
// everything goes off at once: a build on the live effects and a riser, the sub drop on the stroke
// of midnight, the beat slamming back on its next beat, a cheer, and a minute of fireworks.
//
// The main window decides, and only it makes sound. Rules that must hold:
//   - nothing happens unless a set is playing right then, and unless the count was already running
//     before midnight (an app opened or a set started after the hour does not set it off);
//   - once a year: the year is written down before the first sound, so a reload cannot repeat it;
//   - more than two seconds late (the PC slept) means it is skipped;
//   - Stop ends it at once, lets go of the effects and keeps it off for the night.
// It plays over the set. It does not move the set, so a song's own drop is not lined up with midnight.

import { emit, listen, type UnlistenFn } from "@tauri-apps/api/event";
import { engine, type Sound } from "../engine";
import { boardAt, timeToGrid } from "../board";
import { clockNow, nextNewYear } from "../season.svelte";
import type { App } from "../state.svelte";
import { SHOW_S } from "./bursts";

export type Phase = "off" | "count" | "show";
/** `at` is midnight on this computer's own clock, so another window can count by itself. */
export const midnight = $state<{ phase: Phase; at: number; year: number; armed: boolean }>({ phase: "off", at: 0, year: 0, armed: false });

const COUNT_MS = 60_000, LATE_MS = 2_000, BUILD_S = 8;
const DONE = "mydj.midnight.done", HELD = "mydj.midnight.fx";
// The riser and the boom are handed to the audio core ahead of time with the moment they belong to.
// It knows where each sound is over and how late the output is, so the riser ends on the stroke and
// the boom starts on it. Nothing here needs to know how long a sound is.
const RISER_AHEAD_S = 13, BOOM_AHEAD_S = 1;

const read = (k: string) => { try { return localStorage.getItem(k); } catch { return null; } };
const write = (k: string, v: string | null) => { try { if (v === null) localStorage.removeItem(k); else localStorage.setItem(k, v); } catch { /* storage may be off */ } };

/** Seconds to midnight (below zero after it), for the visuals. */
export function midnightNow(): { left: number; year: number } | null {
  return midnight.phase === "off" ? null : { left: (midnight.at - Date.now()) / 1000, year: midnight.year };
}

class Midnight {
  private app!: App;
  private timer: ReturnType<typeof setTimeout> | undefined;
  private spent = 0;                 // the year already fired, kept here too in case storage is off
  private sounds: Sound[] = [];
  private did = new Set<string>();
  private holding = false;           // the live effects are ours right now
  private roll = 0;
  private releaseAt = 0;
  private subs: Promise<UnlistenFn>[] = [];

  start(app: App): () => void {
    this.app = app;
    if (read(HELD)) { write(HELD, null); this.letGo(); }      // the app was closed in the middle of the build
    this.subs = [
      listen("viz://hello", () => this.tell()),
      listen("viz://midnight-stop", () => this.stop()),
    ];
    this.tick();
    return () => {
      clearTimeout(this.timer);
      this.subs.forEach((p) => p.then((f) => f()).catch(() => {}));
      this.release();
    };
  }

  /** Tonight's show is over or was called off. */
  private isDone(year: number) { return this.spent === year || read(DONE) === String(year); }

  stop() {
    const before = midnight.phase !== "show";
    const year = midnight.year || new Date(nextNewYear(clockNow())).getFullYear();
    const sounding = this.did.size > 0;
    this.spent = year;
    write(DONE, String(year));
    this.release();
    this.to("off");
    midnight.armed = false;
    if (sounding) void this.hush();
    this.app.toast("The midnight show is off for tonight.", "info", before ? () => this.rearm() : undefined);
  }

  /** Turn it back on after a Stop. Only before midnight: the coming year cannot have fired yet. */
  rearm() {
    const year = new Date(nextNewYear(clockNow())).getFullYear();
    if (!this.isDone(year)) return;
    this.spent = 0;
    write(DONE, null);
    this.tick();
  }

  private tick() {
    let wait = 5000;
    try { wait = this.step(); } catch { this.release(); }
    clearTimeout(this.timer);
    this.timer = setTimeout(() => this.tick(), wait);
  }

  private step(): number {
    const a = this.app, now = clockNow();
    if (midnight.phase === "show") {
      const age = now - this.wall;
      if (this.holding && Date.now() >= this.releaseAt) this.release();
      if (age >= SHOW_S * 1000 || age < -1000 || !a.playing || !a.timeline || !a.settings.midnightShow) { this.release(); this.to("off"); return 1000; }
      this.after(age / 1000);
      return this.holding ? 15 : 100;
    }
    const at = midnight.phase === "count" ? this.wall : nextNewYear(now), year = new Date(at).getFullYear(), left = at - now;
    const allowed = a.settings.midnightShow && !this.isDone(year);
    midnight.armed = allowed && left > 0 && left < 24 * 3600_000;
    const live = allowed && a.playing && !!a.timeline;

    if (midnight.phase === "count" && left <= 0) {
      if (live && left > -LATE_MS) { this.fire(year, at); return 15; }
      this.release(); this.to("off");
      if (this.did.has("riser") || this.did.has("boom")) void this.hush();
      return 1000;
    }
    if (live && left > 0 && left <= COUNT_MS) {
      if (midnight.phase !== "count") { this.did.clear(); this.wall = at; this.to("count", at, year); }
      this.lead(left / 1000);
      return left < 700 ? 12 : left < BUILD_S * 1000 + 500 ? 40 : 100;
    }
    if (midnight.phase !== "off") {                         // paused, or switched off, in the middle of the count
      this.release(); this.to("off");
      if (this.did.has("riser") || this.did.has("boom")) void this.hush();
    }
    return left <= COUNT_MS + 6000 ? 150 : Math.min(5000, left - COUNT_MS - 4000);
  }
  private wall = 0;                  // the midnight counted to, on the season clock

  private to(phase: Phase, at = this.wall, year = midnight.year) {
    midnight.phase = phase; midnight.year = year;
    midnight.at = Date.now() + (at - clockNow());
    this.tell();
  }
  private tell() {
    void emit("viz://midnight", { phase: midnight.phase, at: midnight.at, year: midnight.year }).catch(() => {});
  }

  private once(id: string): boolean { if (this.did.has(id)) return false; this.did.add(id); return true; }

  /** The first sound here from these names, else any of this kind. */
  private pick(names: string[], kind: string): Sound | undefined {
    for (const n of names) { const s = this.sounds.find((x) => x.id === n); if (s) return s; }
    return this.sounds.find((x) => x.kind === kind);
  }
  private play(s: Sound | undefined, delay = 0, gain = 1) {
    if (s && this.app.ownsSound) engine.soundPlay(s.id, delay, gain).catch(() => {});
  }
  /** A sound for the stroke of midnight: it starts there, or with toEnd is over there. */
  private onStroke(s: Sound | undefined, left: number, gain: number, toEnd: boolean) {
    if (!s || !this.app.ownsSound) return;
    const at = Date.now() + left * 1000;
    // Too late to hand over (a busy PC): the boom then comes as soon as it can.
    engine.soundAt(s.id, at, gain, toEnd).catch(() => { if (!toEnd) setTimeout(() => this.play(s, 0, gain), Math.max(0, at - Date.now())); });
  }
  /** One sound plays at a time and the newest wins, so a silent one ends whatever is sounding. */
  private async hush() {
    const quiet = this.pick(["Finger snap.wav", "Hand clap.wav"], "") ?? this.sounds[0];
    this.play(quiet, 0, 0);
  }

  /** Before midnight: load the sounds, then build. */
  private lead(left: number) {
    const a = this.app;
    if (left < 45 && this.once("load")) {
      engine.sounds().then(({ sounds }) => {
        this.sounds = sounds;
        const ids = [this.riser(), this.boom(), this.cheer(), this.more()].flatMap((s) => (s ? [s.id] : []));
        return engine.soundsLoad(ids);
      }).catch(() => this.did.delete("load"));
    }
    if (!a.ownsSound) return;                               // a phone has the music: the picture only
    if (left < 12 && this.once("quiet")) a.autoSounds.manual(12 + 20);      // MyDJ's own pads keep out of it
    const riser = this.riser();
    if (riser && left <= RISER_AHEAD_S && left > BOOM_AHEAD_S + 0.5 && this.once("riser")) this.onStroke(riser, left, 0.9, true);
    if (left < BUILD_S) {
      this.holding = true;
      if (this.once("held")) write(HELD, "1");
      const u = 1 - left / BUILD_S, beat = this.beat();
      const roll = left < beat ? beat / 4 : left < 3 * beat ? beat / 2 : 0;
      const fx: Parameters<typeof engine.fx>[0] = { filter: 0.74 * u * u };
      if (roll !== this.roll) { this.roll = roll; fx.rollS = roll; }
      engine.fx(fx).catch(() => {});
    }
    if (left <= BOOM_AHEAD_S && this.once("boom")) this.onStroke(this.boom(), left, 1.15, false);
  }

  private fire(year: number, at: number) {
    this.spent = year;
    write(DONE, String(year));
    this.to("show", at, year);
    midnight.armed = false;
    const a = this.app;
    if (!a.ownsSound) return;
    if (this.once("boom")) this.play(this.boom(), 0, 1.15);
    // The beat comes back on its own next beat, at most 0.7 s into the boom.
    if (this.roll) { this.roll = 0; engine.fx({ rollS: 0 }).catch(() => {}); }
    const deck = this.deck(), t = a.smoothNow();
    const wait = deck ? timeToGrid(deck, t, "beat", 0.05) : null;
    this.releaseAt = Date.now() + 1000 * Math.min(0.7, wait === null ? 0 : wait / Math.max(0.5, a.outputSpeed));
  }

  private after(age: number) {
    if (age > 2.3 && age < 5 && this.once("cheer")) this.play(this.cheer(), 0, 1);
    if (age > 9 && age < 12 && this.once("more")) this.play(this.more(), 0, 0.85);
  }

  private riser() { return this.pick(["Noise riser.mp3", "Rising siren.mp3"], "sweep"); }
  private boom() { return this.pick(["Sub drop boom.mp3", "Explosion boom.mp3", "MyDJ boom.wav"], "boom"); }
  private cheer() { return this.pick(["Crowd cheer.mp3", "Crowd yay.wav"], "crowd"); }
  private more() { return this.pick(["Crowd yay.wav", "Room applause.wav", "Crowd cheer.mp3"], "crowd"); }
  private deck() {
    const a = this.app;
    const b = boardAt(a.timeline, a.t);
    return b.crossfade > 0.5 ? b.right.deck ?? b.left.deck : b.left.deck ?? b.right.deck;
  }
  private beat() {
    const d = this.deck();
    return Math.min(1, Math.max(0.25, (d?.bar_s ?? 2) / 4 / Math.max(0.5, this.app.outputSpeed)));
  }

  private release() {
    if (!this.holding) return;
    this.holding = false; this.roll = 0;
    write(HELD, null);
    this.letGo();
  }
  private letGo() {
    const off = () => engine.fx({ filter: 0, rollS: 0 });
    off().catch(() => setTimeout(() => off().catch(() => {}), 300));
  }
}

let show: Midnight | null = null;
export function startMidnight(app: App): () => void {
  if (show) return () => {};
  const s = (show = new Midnight());
  const stop = s.start(app);
  return () => { stop(); show = null; };
}
export function stopMidnight() {
  if (show) show.stop();
  else void emit("viz://midnight-stop").catch(() => {});        // the visuals window asks the main one
}

export function rearmMidnight() { show?.rearm(); }

/** The visuals window: follow what the main window decides. */
export function followMidnight(): () => void {
  const sub = listen<{ phase: Phase; at: number; year: number }>("viz://midnight", ({ payload }) => {
    midnight.phase = payload.phase; midnight.at = payload.at; midnight.year = payload.year;
  });
  // If the main window goes away, the show does not stay up for ever.
  const end = setInterval(() => { if (midnight.phase !== "off" && Date.now() > midnight.at + SHOW_S * 1000 + 3000) midnight.phase = "off"; }, 2000);
  return () => { clearInterval(end); sub.then((f) => f()).catch(() => {}); };
}
