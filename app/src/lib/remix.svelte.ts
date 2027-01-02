/** Remix (beta): one new track out of two songs. The engine makes it (remixer.py); this keeps what
 *  was chosen and what came out, so switching tabs loses nothing. */
import { listen } from "@tauri-apps/api/event";
import { engine, type RemixInfo, type RemixPair } from "./engine";
import { app } from "./state.svelte";

export const MAX_SONGS = 300;   // the same limit as in remixer.py
const text = (e: unknown) => (e instanceof Error ? e.message : String(e));

class Remix {
  picked = $state<string[]>([]);
  /** Ranked pairs of the last search, and how many songs it was made from. */
  pairs = $state<RemixPair[] | null>(null);
  searched = $state(0);
  skipped = $state(0);
  pair = $state<{ a: string; b: string; voice: string } | null>(null);
  length = $state<"full" | "short">("full");
  job = $state<{ kind: "pairs" | "make"; stage: "learn" | "mix"; i: number; n: number; done: number; path: string } | null>(null);
  error = $state("");
  list = $state<RemixInfo[]>([]);
  now = $state<RemixInfo | null>(null);
  playing = $state(false);
  t = $state(0);
  saving = $state(false);
  private loaded = false;
  private turn = 0;

  async start() {
    if (this.loaded) return;
    this.loaded = true;
    await listen<number>("remix://position", (e) => {
      if (!this.playing || !this.now) return;
      this.t = e.payload;
      // The player goes on in silence after the last sample: this is where a remix ends, at any speed.
      if (this.t >= this.now.duration - 0.25) void this.pause().then(() => (this.t = 0));
    });
    await this.refresh();
  }

  async refresh() {
    try {
      this.list = (await engine.remixList()).remixes;
      if (!this.now || !this.list.some((r) => r.id === this.now!.id)) { this.now = this.list[0] ?? null; this.t = 0; }
    } catch { this.loaded = false; /* the engine is still starting: asked again when the tab opens */ }
  }

  onEvent(d: { stage?: string; i?: number; n?: number; done?: number; path?: string }) {
    if (this.job && (d?.stage === "learn" || d?.stage === "mix"))
      this.job = { ...this.job, stage: d.stage, i: d.i ?? 0, n: d.n ?? this.job.n, done: d.done ?? 0, path: d.path ?? "" };
  }

  /** From the library: two songs are the pair, more are a pool to find pairs in. */
  open(paths: string[]) {
    this.picked = paths.slice(0, MAX_SONGS);
    this.changed();
    app.view = "remix";
  }

  toggle(path: string) {
    this.picked = this.picked.includes(path) ? this.picked.filter((p) => p !== path) : [...this.picked, path].slice(0, MAX_SONGS);
    this.changed();
  }

  /** The choice changed: old pairs no longer belong to it. */
  changed() {
    this.pairs = null;
    this.error = "";
    this.pair = this.picked.length === 2 ? { a: this.picked[0], b: this.picked[1], voice: "" } : null;
  }

  choose(p: RemixPair) {
    this.pair = { a: p.voice, b: p.beat, voice: p.voice };
    this.error = "";
  }

  async find() {
    if (this.job || this.picked.length < 2) return;
    const paths = [...this.picked];
    this.error = "";
    this.job = { kind: "pairs", stage: "learn", i: 0, n: paths.length, done: 0, path: "" };
    try {
      const r = await engine.remixPairs(paths, app.genresFor(paths));
      if (r.cancelled || paths.join("|") !== this.picked.join("|")) return;
      this.pairs = r.pairs;
      this.searched = paths.length;
      this.skipped = r.skipped.length;
      if (r.pairs[0]) this.choose(r.pairs[0]);
    } catch (e) { this.error = text(e); } finally { this.job = null; }
  }

  async make(want: { a: string; b: string; voice: string } | null = this.pair, variant = 0, length = this.length) {
    if (this.job || !want) return;
    this.error = "";
    this.job = { kind: "make", stage: "learn", i: 0, n: 2, done: 0, path: "" };
    try {
      const r = await engine.remixMake(want.a, want.b, want.voice, length, variant);
      if ("cancelled" in r) return;
      await this.pause();
      this.now = r;
      this.t = 0;
      this.list = [r, ...this.list];
      void this.refresh();
    } catch (e) { this.error = text(e); } finally { this.job = null; }
  }

  again = (r: RemixInfo) => this.make({ a: r.voice, b: r.beat, voice: r.voice }, r.variant + 1, r.length);
  swap = (r: RemixInfo) => this.make({ a: r.voice, b: r.beat, voice: r.beat }, 0, r.length);

  cancel() { void engine.remixCancel().catch(() => {}); }

  async show(r: RemixInfo) {
    if (this.now?.id === r.id) return;
    await this.pause();
    this.now = r;
    this.t = 0;
  }

  async play(t = this.t) {
    const r = this.now;
    if (!r || app.playing) return;
    const mine = ++this.turn;
    this.t = t >= r.duration - 0.3 ? 0 : Math.max(0, t);
    this.playing = true;
    try {
      await engine.remixPlay(r.id, this.t);
      if (mine !== this.turn && !this.playing && !app.playing) await engine.stop();
    } catch (e) {
      if (mine === this.turn) this.playing = false;
      this.error = text(e);
    }
  }

  async pause() {
    this.turn++;
    if (!this.playing) return;
    this.playing = false;
    await engine.stop().catch(() => {});
  }

  /** The set takes the output: the remix only forgets that it was playing. */
  yield() { this.turn++; this.playing = false; }

  seek(t: number) { if (this.playing) void this.play(t); else this.t = t; }
  toggle_play = () => (this.playing ? this.pause() : this.play());

  async save(r: RemixInfo) {
    if (this.saving) return;
    try {
      const { save } = await import("@tauri-apps/plugin-dialog");
      const file = await save({
        title: "Save remix",
        defaultPath: `${r.title.replace(/[<>:"/\\|?*]+/g, " ").trim() || "Remix"} (MyDJ remix).mp3`,
        filters: [{ name: "MP3", extensions: ["mp3"] }, { name: "M4A", extensions: ["m4a"] }, { name: "FLAC", extensions: ["flac"] }, { name: "WAV", extensions: ["wav"] }],
      });
      if (!file) return;
      this.saving = true;
      const done = await engine.remixSave(r.id, r.title, file);
      const keep = (x: RemixInfo) => (x.id === r.id ? { ...x, saved: done.file } : x);
      this.list = this.list.map(keep);
      if (this.now) this.now = keep(this.now);
      app.toast("Remix saved");
    } catch (e) { this.error = text(e); } finally { this.saving = false; }
  }

  async drop(r: RemixInfo) {
    if (this.now?.id === r.id) await this.pause();
    try { await engine.remixDrop(r.id); } catch (e) { this.error = text(e); }
    if (this.now?.id === r.id) this.now = null;
    await this.refresh();
  }
}

export const remix = new Remix();
