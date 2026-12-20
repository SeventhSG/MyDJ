// Announcements: said now, at a time of day, every few minutes, or between songs.
//
// A scheduled one is made a little ahead of its cue (voice_prepare) and started on the cue
// (voice_play), so it lands on time even though the online voice takes a second or two to
// answer. Between-song ones start as the transition begins, with the music ducked under them.
// Two that fall together wait for each other instead of failing.

import { engine, type VoiceOpts } from "./engine";
import type { App } from "./state.svelte";

export type AnnounceWhen =
  | { kind: "at"; time: string; date: string; daily: boolean } // time "HH:MM", date "YYYY-MM-DD" (once)
  | { kind: "every"; minutes: number }                          // while a set plays
  | { kind: "songs"; every: number }                            // in every Nth transition of the set
  | { kind: "next" };                                           // in the next transition, once

export type Announcement = {
  id: string;
  text: string;
  when: AnnounceWhen;
  on: boolean;
  last: number;      // ms: when it last played (0 = never)
  missed?: boolean;  // a one-time announcement whose time passed while MyDJ was closed
};

export type Intro = { on: boolean; every: number; text: string };

export type Spoken = { at: number; text: string; voice: string; error?: string; source: string };

const PREP_CLOCK_MS = 10_000;  // make a clock-time announcement this long before it is due
const PREP_MIX_S = 14;         // and a between-song one this long before its transition
const LATE_MS = 60_000;        // a clock-time one still plays this late (a busy voice, a slow service)

export const TOKENS = [
  { token: "{next}", label: "Next song" },
  { token: "{now}", label: "This song" },
  { token: "{time}", label: "Time" },
] as const;

/** A song title as a voice should read it: no "(Official Video)", "[Lyrics]" or underscores. */
export function spokenTitle(title: string): string {
  return title
    .replace(/[([{][^)\]}]*[)\]}]/g, " ")
    .replace(/_/g, " ")
    .replace(/\s+-\s+topic$/i, "")
    .replace(/\s+/g, " ")
    .trim();
}

function clock(d: Date): string {
  return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

export function fill(text: string, ctx: { next?: string; now?: string }): string {
  return text
    .replaceAll("{next}", ctx.next ? spokenTitle(ctx.next) : "the next song")
    .replaceAll("{now}", ctx.now ? spokenTitle(ctx.now) : "this song")
    .replaceAll("{time}", clock(new Date()));
}

export function today(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

/** When a clock-time announcement is next due (ms), or null if it never will be. */
export function dueAt(a: Announcement, now = Date.now()): number | null {
  if (a.when.kind !== "at") return null;
  const m = /^(\d{1,2}):(\d{2})$/.exec(a.when.time);
  if (!m) return null;
  const [h, min] = [Number(m[1]), Number(m[2])];
  if (a.when.daily) {
    const d = new Date(now);
    d.setHours(h, min, 0, 0);
    // Today's has played, or passed too long ago to play: tomorrow's is next.
    if (a.last >= d.getTime() || d.getTime() + LATE_MS < now) d.setDate(d.getDate() + 1);
    return d.getTime();
  }
  const day = /^(\d{4})-(\d{2})-(\d{2})$/.exec(a.when.date);
  if (!day) return null;
  return new Date(Number(day[1]), Number(day[2]) - 1, Number(day[3]), h, min, 0, 0).getTime();
}

/** What an announcement's schedule means, in words. */
export function describe(w: AnnounceWhen): string {
  switch (w.kind) {
    case "at": {
      if (w.daily) return `Every day at ${w.time}`;
      return w.date === today() ? `Today at ${w.time}` : `${new Date(`${w.date}T00:00`).toLocaleDateString([], { day: "numeric", month: "short" })} at ${w.time}`;
    }
    case "every": return `Every ${w.minutes} minute${w.minutes === 1 ? "" : "s"} while a set plays`;
    case "songs": return w.every === 1 ? "Between every song" : `Between songs, every ${ordinal(w.every)} song`;
    case "next": return "Before the next song";
  }
}

function ordinal(n: number): string {
  const s = n % 100 >= 11 && n % 100 <= 13 ? "th" : ({ 1: "st", 2: "nd", 3: "rd" } as Record<number, string>)[n % 10] ?? "th";
  return `${n}${s}`;
}

function minutes(ms: number): string {
  const m = Math.max(0, Math.round(ms / 60_000));
  if (m < 1) return "in under a minute";
  if (m < 60) return `in ${m} min`;
  const h = Math.floor(m / 60);
  if (h >= 48) return `in ${Math.round(h / 24)} days`;
  return `in ${h} h${m % 60 ? ` ${m % 60} min` : ""}`;
}

type Clip =
  | { state: "making" }
  | { state: "ready"; id: number; text: string; voice: string; note: string | null; source: string }
  | { state: "failed"; error: string };

export class Announcer {
  /** What was said this session, newest first. */
  log = $state<Spoken[]>([]);
  private clips = new Map<string, Clip>();
  private done = new Set<string>();       // cues already played (or given up on)
  private speakingUntil = 0;
  private playingSince = 0;
  private wasPlaying = false;
  private timer: ReturnType<typeof setInterval> | null = null;

  constructor(private app: App) {}

  start() {
    this.timer ??= setInterval(() => this.tick(), 250);
  }

  private get opts(): VoiceOpts {
    return this.app.voiceOpts();
  }

  private record(s: Spoken) {
    this.log = [s, ...this.log].slice(0, 40);
  }

  /** Say something now, over whatever is playing (or over silence). */
  async sayNow(text: string, source = "You"): Promise<{ seconds: number; voice: string | null; note: string | null }> {
    const t = this.context();
    const said = fill(text, t);
    try {
      const r = await engine.say(said, this.opts);
      this.speakingUntil = Date.now() + r.seconds * 1000 + 400;
      this.record({ at: Date.now(), text: said, voice: r.voice ?? "", source });
      if (r.note) this.app.toast(r.note);
      return r;
    } catch (e) {
      this.record({ at: Date.now(), text: said, voice: "", source, error: String(e) });
      throw e;
    }
  }

  /** The songs around the playhead, for {now} and {next}. */
  private context(): { now?: string; next?: string } {
    const tl = this.app.timeline;
    if (!tl) return {};
    const tr = tl.transitions.find((x) => x.start > this.app.t);
    return { now: this.app.nowDeck?.title, next: tr ? tl.decks[tr.b]?.title : undefined };
  }

  /** The next transition and which index it has in the set, if a set is playing. */
  private nextTransition() {
    const tl = this.app.timeline;
    if (!tl) return null;
    const i = tl.transitions.findIndex((x) => x.end > this.app.t + 0.5);
    if (i < 0) return null;
    const tr = tl.transitions[i];
    return { i, tr, a: tl.decks[tr.a]?.title, b: tl.decks[tr.b]?.title };
  }

  /** What will be said in transition i (0-based): one-time, every-N and the song intro, together. */
  private textsFor(i: number, ctx: { now?: string; next?: string }): { texts: string[]; ids: string[] } {
    const s = this.app.settings;
    const texts: string[] = [];
    const ids: string[] = [];
    for (const a of s.announcements) {
      if (!a.on || !a.text.trim()) continue;
      if (a.when.kind === "next" || (a.when.kind === "songs" && (i + 1) % Math.max(1, a.when.every) === 0)) {
        texts.push(fill(a.text, ctx));
        ids.push(a.id);
      }
    }
    if (s.intro.on && s.intro.text.trim() && (i + 1) % Math.max(1, s.intro.every) === 0) texts.push(fill(s.intro.text, ctx));
    return { texts, ids };
  }

  private prepare(key: string, text: string, source: string) {
    if (this.clips.has(key)) return;
    this.clips.set(key, { state: "making" });
    engine.voicePrepare(text, this.opts).then(
      (r) => this.clips.set(key, { state: "ready", id: r.id, text, voice: r.voice ?? "", note: r.note, source }),
      (e) => this.clips.set(key, { state: "failed", error: String(e) }),
    );
  }

  /** Play the clip for `key` if it is ready and nothing else is speaking. True once it is dealt with. */
  private fire(key: string, fallbackText: string, source: string): boolean {
    const c = this.clips.get(key);
    if (!c || c.state === "making") return false;
    if (c.state === "failed") {
      this.clips.delete(key);
      this.done.add(key);
      this.record({ at: Date.now(), text: fallbackText, voice: "", source, error: c.error });
      this.app.toast(`Announcement not said: ${c.error}`, "error");
      return true;
    }
    if (Date.now() < this.speakingUntil) return false;   // another announcement is still talking
    this.clips.delete(key);
    this.done.add(key);
    this.speakingUntil = Date.now() + 60_000;            // until the player says how long
    engine.voicePlay(c.id).then(
      (sec) => {
        this.speakingUntil = Date.now() + sec * 1000 + 400;
        this.record({ at: Date.now(), text: c.text, voice: c.voice, source: c.source });
        if (c.note) this.app.toast(c.note);
      },
      (e) => {
        this.speakingUntil = 0;
        this.record({ at: Date.now(), text: c.text, voice: c.voice, source: c.source, error: String(e) });
        this.app.toast(`Announcement not said: ${e}`, "error");
      },
    );
    return true;
  }

  private drop(key: string) {
    const c = this.clips.get(key);
    if (c?.state === "ready") void engine.voiceDrop(c.id).catch(() => {});
    this.clips.delete(key);
  }

  private tick() {
    if (!this.app.ownsSound) return; // only where the music is heard, never twice
    const s = this.app.settings;
    const now = Date.now();
    const playing = this.app.playing;
    if (playing && !this.wasPlaying) this.playingSince = now;
    this.wasPlaying = playing;
    let changed = false;

    // At a time of day: whether or not a set is playing (a voice still plays with the deck stopped).
    for (const a of s.announcements) {
      if (!a.on || a.when.kind !== "at") continue;
      const due = dueAt(a, now);
      if (due === null) continue;
      const key = `at:${a.id}:${due}`;
      if (!a.when.daily && now > due + LATE_MS && a.last < due) {
        a.on = false;
        a.missed = true;
        this.drop(key);
        changed = true;
        continue;
      }
      if (now >= due - PREP_CLOCK_MS && now <= due + LATE_MS && !this.done.has(key)) {
        this.prepare(key, fill(a.text, this.context()), "Scheduled");
        if (now >= due && this.fire(key, a.text, "Scheduled")) {
          a.last = due;
          if (!a.when.daily) a.on = false;
          changed = true;
        }
      }
    }

    // Every few minutes, counted from when the set started playing.
    if (playing) {
      for (const a of s.announcements) {
        if (!a.on || a.when.kind !== "every") continue;
        const every = Math.max(1, a.when.minutes) * 60_000;
        const due = Math.max(a.last, this.playingSince) + every;
        const key = `every:${a.id}:${due}`;
        if (now >= due - PREP_CLOCK_MS && !this.done.has(key)) {
          this.prepare(key, fill(a.text, this.context()), "Scheduled");
          if (now >= due && this.fire(key, a.text, "Scheduled")) {
            a.last = now;
            changed = true;
          }
        }
      }
    }

    // Between songs: start as the transition starts.
    const nt = playing ? this.nextTransition() : null;
    if (nt) {
      const key = `tr:${nt.i}:${nt.tr.start.toFixed(1)}`;
      const t = this.app.t;
      if (!this.done.has(key) && t >= nt.tr.start - PREP_MIX_S) {
        const { texts, ids } = this.textsFor(nt.i, { now: nt.a, next: nt.b });
        if (texts.length) {
          this.prepare(key, texts.join(" "), ids.length ? "Scheduled" : "Song intro");
          if (t >= nt.tr.start - 0.25) {
            // Too late to be any use once the mix is nearly over: let it go.
            if (t > nt.tr.end - 2) {
              this.drop(key);
              this.done.add(key);
            } else if (this.fire(key, texts.join(" "), ids.length ? "Scheduled" : "Song intro")) {
              for (const a of s.announcements) {
                if (ids.includes(a.id)) {
                  a.last = now;
                  if (a.when.kind === "next") a.on = false;
                }
              }
              changed = ids.length > 0;
            }
          }
        }
      }
    }
    if (changed) this.app.save();
  }

  /** When an announcement plays next, in words, for the schedule list. */
  hint(a: Announcement): string {
    if (a.missed) return "missed, MyDJ was closed at that time";
    if (!a.on) return a.last ? `played at ${clock(new Date(a.last))}` : "off";
    const now = Date.now();
    switch (a.when.kind) {
      case "at": {
        const due = dueAt(a, now);
        return due === null ? "check the time" : minutes(due - now);
      }
      case "every": {
        if (!this.app.playing) return "waits for a set to play";
        return minutes(Math.max(a.last, this.playingSince) + a.when.minutes * 60_000 - now);
      }
      case "songs":
      case "next": {
        const nt = this.app.playing ? this.nextTransition() : null;
        if (!nt) return "waits for a set to play";
        const tl = this.app.timeline!;
        const every = a.when.kind === "songs" ? Math.max(1, a.when.every) : 1;
        let k = nt.i;
        while ((k + 1) % every !== 0) k++;
        if (k >= tl.transitions.length) return "not in this set, it is too short";
        const left = tl.transitions[k].start - this.app.t;
        return left <= 0 ? "now" : minutes(left * 1000);
      }
    }
  }
}
