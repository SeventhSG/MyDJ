// Decks saved on this phone: finished mixes the PC made (src/mydj/offline.py), copied over the
// encrypted link in pieces and kept in the browser's own storage. Playing one needs neither the PC
// nor the internet. A copy cut short carries on where it stopped.

import { ai, onAi } from "./engine";
import { phone } from "./phone.svelte";
import { saveEnded, saving } from "./phoneNative.svelte";
import { sound } from "./phoneSound.svelte";
import { deckAt, type PhonePlayer, type PlayerTimeline } from "./phonePlayer";
import { slim, type SlimTimeline, type VizSource } from "./viz/signal";

type Part = "mix" | "bands" | "plan";
const PARTS: Part[] = ["plan", "bands", "mix"];
export type SavedDeck = { id: string; name: string; duration: number; songs: number; made: number; fps: number; sizes: Record<Part, number> };
type Want = { id?: string; name: string };

const WANT = "mydj.offline.want";
/** One read from the PC (READ_MAX in offline.py), and how many make one stored piece. */
const READ = 96 * 1024;
const READS_PER_PIECE = 32;
const PIECE = READ * READS_PER_PIECE;
const BANDS = 24;

const ask = <T>(r: IDBRequest<T>) => new Promise<T>((ok, no) => { r.onsuccess = () => ok(r.result); r.onerror = () => no(r.error); });
let opened: Promise<IDBDatabase> | null = null;
function db(): Promise<IDBDatabase> {
  return (opened ??= new Promise((ok, no) => {
    const r = indexedDB.open("mydj-offline", 1);
    r.onupgradeneeded = () => {
      r.result.createObjectStore("decks", { keyPath: "id" });   // finished copies
      r.result.createObjectStore("files");                      // [id, part] -> Blob
      r.result.createObjectStore("pieces");                     // [id, part, n] -> Blob, while copying
    };
    r.onsuccess = () => ok(r.result);
    r.onerror = () => { opened = null; no(r.error); };
  }));
}
/** Resolves once the change is really on disk. */
async function write(stores: string[], job: (tx: IDBTransaction) => void): Promise<void> {
  const d = await db();
  return new Promise((ok, no) => {
    const tx = d.transaction(stores, "readwrite");
    tx.oncomplete = () => ok();
    tx.onerror = tx.onabort = () => no(tx.error ?? new Error("Could not save on this phone"));
    job(tx);
  });
}
async function get<T>(store: string, key: IDBValidKey): Promise<T | undefined> {
  return ask((await db()).transaction(store).objectStore(store).get(key));
}
const range = (id: string) => IDBKeyRange.bound([id], [id, []]);

function bytes(b64: string): Uint8Array<ArrayBuffer> {
  const s = atob(b64);
  const out = new Uint8Array(s.length);
  for (let i = 0; i < s.length; i++) out[i] = s.charCodeAt(i);
  return out;
}

function valid(x: any): x is SavedDeck {
  return x && /^[0-9a-f]{32}$/.test(x.id) && typeof x.name === "string" && x.duration > 0
    && PARTS.every((p) => Number.isSafeInteger(x.sizes?.[p]) && x.sizes[p] > 0 && x.sizes[p] < 4e9);
}

const lostLink = () => phone.status !== "live";
const text = (e: unknown) => (e instanceof Error ? e.message : String(e));

class OfflineDecks implements PhonePlayer {
  /** The saved decks screen is showing. */
  open = $state(false);
  decks = $state<SavedDeck[]>([]);
  job = $state<{ name: string; stage: "mixing" | "copying" | "waiting"; done: number } | null>(null);
  error = $state("");
  /** The saved deck on the player. */
  current = $state.raw<SavedDeck | null>(null);

  timeline = $state.raw<PlayerTimeline | null>(null);
  t = $state(0);
  playing = $state(false);
  readonly speed = 1;

  private audio: HTMLAudioElement | null = null;
  private url = "";
  private clock: ReturnType<typeof setInterval> | undefined;
  private levels: Uint8Array | null = null;
  private slimmed: SlimTimeline | null = null;
  private resumeLive = false;
  private copying = false;
  private want: Want | null = null;
  /** Goes up with every new save and every cancel: an answer from before that is ignored. */
  private turn = 0;

  get bytes() { return this.decks.reduce((n, d) => n + PARTS.reduce((m, p) => m + d.sizes[p], 0), 0); }

  async start() {
    // Android shows the progress as a notification and keeps the copy going in the background.
    $effect.root(() => { $effect(() => { if (this.job) saving(this.job); }); });
    window.addEventListener("mydj-save", (e) => { if ((e as CustomEvent).detail === "cancel" && this.job) void this.cancel(); });
    try { this.want = JSON.parse(localStorage.getItem(WANT) ?? "null"); } catch { this.want = null; }
    if (this.want) this.job = { name: this.want.name, stage: "waiting", done: 0 };
    await this.list().catch((e) => { this.error = text(e); });
    await onAi(({ name, data }) => {
      if (name !== "offline" || !this.want || !data?.id) return;
      if (!this.want.id && data.stage === "mixing") this.setWant({ ...this.want, id: data.id });
      if (data.id !== this.want.id) return;
      if (data.stage === "mixing") this.job = { name: this.want.name, stage: "mixing", done: +data.done || 0 };
      else if (data.stage === "ready" && valid(data.info)) void this.copy(data.info);
    });
  }

  private async list() {
    const all = await ask<SavedDeck[]>((await db()).transaction("decks").objectStore("decks").getAll());
    this.decks = all.sort((a, b) => b.made - a.made);
  }

  private setWant(w: Want | null) {
    this.want = w;
    if (w) localStorage.setItem(WANT, JSON.stringify(w)); else localStorage.removeItem(WANT);
    if (!w) this.job = null;
  }

  /** Have the PC mix the set on its decks into one file, then copy it here. */
  async save(name: string) {
    if (this.job) return;
    this.error = "";
    if (!phone.features.includes("offline")) { this.error = "Update MyDJ on the PC to save decks on this phone"; return; }
    void navigator.storage?.persist?.().catch(() => false);   // ask the system not to clear them
    const turn = ++this.turn;
    this.setWant({ name });
    this.job = { name, stage: "mixing", done: 0 };
    try {
      const info = await ai<SavedDeck>("offline.make", { name });
      if (turn !== this.turn) return void ai("offline.drop", { id: info?.id }).catch(() => {});
      if (valid(info)) await this.copy(info);
    } catch (e) {
      if (turn !== this.turn) return;   // cancelled: nothing went wrong
      if (lostLink()) { if (this.job) this.job = { ...this.job, stage: "waiting" }; return; }   // resume() picks it up
      this.fail(name, text(e));
    }
  }

  private fail(name: string, why: string) {
    this.setWant(null);
    this.error = why;
    saveEnded("failed", name, why);
  }

  /** The link to the PC is back: carry on with an unfinished save. */
  async resume() {
    if (!this.want || this.copying) return;
    try {
      const r = await ai<{ ready: SavedDeck[]; making: { id: string; done: number } | null }>("offline.list");
      if (!this.want) return;
      const mine = r.ready.find((d) => d.id === this.want?.id);
      if (mine && valid(mine)) return void (await this.copy(mine));
      if (r.making && (!this.want.id || r.making.id === this.want.id)) {
        this.setWant({ ...this.want, id: r.making.id });
        this.job = { name: this.want.name, stage: "mixing", done: r.making.done };
        return;
      }
      const name = this.want.name;
      this.fail(name, `"${name}" was not finished on the PC. Save it again.`);
    } catch { /* gone again: the next reconnect tries once more */ }
  }

  async cancel() {
    const id = this.want?.id;
    this.turn++;
    this.setWant(null);
    saveEnded("cancelled");
    await ai("offline.cancel").catch(() => {});
    if (id) {
      await ai("offline.drop", { id }).catch(() => {});
      await write(["pieces"], (tx) => tx.objectStore("pieces").delete(range(id))).catch(() => {});
    }
  }

  private async copy(info: SavedDeck) {
    if (this.copying) return;
    this.copying = true;
    this.setWant({ id: info.id, name: info.name });
    const total = PARTS.reduce((n, p) => n + info.sizes[p], 0);
    let done = 0;
    const show = () => { this.job = { name: info.name, stage: "copying", done: done / total }; };
    const wanted = () => this.want?.id === info.id;
    show();
    try {
      const room = await navigator.storage?.estimate?.().catch(() => null);
      if (room?.quota && room.quota - (room.usage ?? 0) < total * 2) throw new Error("Not enough free space on this phone");
      for (const part of PARTS) {
        const size = info.sizes[part], pieces = Math.ceil(size / PIECE);
        const have = new Set((await ask((await db()).transaction("pieces").objectStore("pieces")
          .getAllKeys(IDBKeyRange.bound([info.id, part], [info.id, part, []])))).map((k) => (k as [string, string, number])[2]));
        for (let n = 0; n < pieces; n++) {
          const from = n * PIECE, to = Math.min(size, from + PIECE);
          if (!have.has(n)) {
            const got: Uint8Array<ArrayBuffer>[] = [];
            for (let at = from; at < to;) {
              if (!wanted()) return;
              // Fewer at once while the music comes over the same link, so it never stutters.
              const batch: number[] = [];
              for (let i = 0; i < (phone.listening ? 2 : 6) && at < to; i++, at += READ) batch.push(at);
              const r = await Promise.all(batch.map((offset) => ai<{ data: string }>("offline.read", { id: info.id, part, offset })));
              for (let i = 0; i < r.length; i++) {
                const b = bytes(r[i].data);
                if (b.length !== Math.min(READ, size - batch[i])) throw new Error("The copy came out damaged. Save it again.");
                got.push(b.length > to - batch[i] ? b.slice(0, to - batch[i]) : b);
                done += got[got.length - 1].length;
              }
              show();
            }
            await write(["pieces"], (tx) => tx.objectStore("pieces").put(new Blob(got), [info.id, part, n]));
          } else { done += to - from; show(); }
        }
      }
      const files: [Part, Blob][] = [];
      for (const part of PARTS) {
        const blobs = await ask<Blob[]>((await db()).transaction("pieces").objectStore("pieces")
          .getAll(IDBKeyRange.bound([info.id, part], [info.id, part, []])));
        const file = new Blob(blobs, { type: part === "mix" ? "audio/mp4" : "" });
        if (file.size !== info.sizes[part]) throw new Error("The copy came out damaged. Save it again.");
        files.push([part, file]);
      }
      if (!wanted()) return;
      // The deck shows up only together with all its files.
      await write(["decks", "files", "pieces"], (tx) => {
        for (const [part, f] of files) tx.objectStore("files").put(f, [info.id, part]);
        tx.objectStore("pieces").delete(range(info.id));
        tx.objectStore("decks").put($state.snapshot(info));
      });
      this.setWant(null);
      saveEnded("done", info.name);
      await this.list();
      void ai("offline.drop", { id: info.id }).catch(() => {});
    } catch (e) {
      if (!wanted()) return;
      if (lostLink()) { if (this.job) this.job = { ...this.job, stage: "waiting" }; return; }
      this.fail(info.name, text(e));
      await write(["pieces"], (tx) => tx.objectStore("pieces").delete(range(info.id))).catch(() => {});
    } finally {
      this.copying = false;
    }
  }

  async remove(id: string) {
    if (this.current?.id === id) this.close();
    await write(["decks", "files"], (tx) => {
      tx.objectStore("decks").delete(id);
      tx.objectStore("files").delete(range(id));
    });
    await this.list();
  }

  // ---- the player

  /** Put a saved deck on. Call it from a tap: phones only start sound from one. */
  async load(d: SavedDeck) {
    const was = this.resumeLive;
    this.close(false);
    this.error = "";
    const a = (this.audio = new Audio());
    a.setAttribute("playsinline", "");
    try {
      const [mix, plan, levels] = await Promise.all([get<Blob>("files", [d.id, "mix"]), get<Blob>("files", [d.id, "plan"]), get<Blob>("files", [d.id, "bands"])]);
      if (!mix || !plan) throw new Error("This deck is missing from the phone. Delete it and save it again.");
      this.timeline = JSON.parse(await plan.text());
      this.slimmed = slim(this.timeline as Parameters<typeof slim>[0]);
      this.levels = levels ? new Uint8Array(await levels.arrayBuffer()) : null;
      this.current = d;
      phone.hold = true;                   // a PC that connects now must not play over this
      this.resumeLive = was || phone.listening;
      if (phone.listening) await phone.listen(false);
      this.url = URL.createObjectURL(mix);
      a.src = this.url;
      a.onplay = () => this.running(true);
      a.onpause = a.onended = () => this.running(false);
      a.onerror = () => { this.error = "This phone could not play the saved deck"; this.running(false); };
      await a.play();
      sound.saved(a);
      native()?.playing?.(true);           // lock screen controls, and sound with the screen off
    } catch (e) {
      this.error = text(e);
      this.close();
    }
  }

  private running(on: boolean) {
    this.playing = on;
    this.t = this.audio?.currentTime ?? 0;
    clearInterval(this.clock);
    if (on) this.clock = setInterval(() => { this.t = this.audio?.currentTime ?? 0; }, 100);
  }

  /** Take the saved deck off, and give the live set its sound back if it had it. */
  close(live = true) {
    clearInterval(this.clock);
    const a = this.audio;
    if (a) sound.saved(null);
    if (a) { a.onplay = a.onpause = a.onended = a.onerror = null; a.pause(); a.removeAttribute("src"); a.load(); }
    if (this.url) URL.revokeObjectURL(this.url);
    if (this.current) native()?.playing?.(false);
    this.audio = null;
    this.url = "";
    this.current = this.timeline = this.levels = this.slimmed = null;
    this.playing = false;
    this.t = 0;
    if (!live) return;
    phone.hold = false;
    if (this.resumeLive && phone.status === "live" && phone.mode === "listen") void phone.listen(true).catch(() => {});
    this.resumeLive = false;
  }

  /** 0 to 1, for the sleep timer's fade. */
  level(v: number) { if (this.audio) this.audio.volume = v; }

  toggle() {
    const a = this.audio;
    if (!a) return;
    if (a.paused) void a.play().catch((e) => { this.error = text(e); }); else a.pause();
  }

  seek(t: number) {
    if (!this.audio || !this.timeline) return;
    this.audio.currentTime = this.t = Math.max(0, Math.min(t, this.timeline.duration - 0.5));
  }

  /** The same jumps as the live deck: just before the next transition, or back a song. */
  skip(dir: 1 | -1) {
    const tl = this.timeline, d = deckAt(tl, this.t);
    if (!tl || !d) return;
    if (dir > 0) {
      const x = tl.transitions.find((x) => x.start > this.t + 1);
      if (x) this.seek(x.start - 2);
    } else this.seek(this.t - d.start > 6 || d.index === 0 ? d.start : tl.decks[d.index - 1].start);
  }

  source: VizSource = {
    now: () => this.audio?.currentTime ?? 0,
    playing: () => this.playing,
    timeline: () => this.slimmed,
    lite: () => true,
    bands: async () => {
      const at = Math.floor((this.audio?.currentTime ?? 0) * (this.current?.fps ?? 25)) * BANDS;
      if (!this.levels || !this.playing || at + BANDS > this.levels.length) return [];
      return Array.from(this.levels.subarray(at, at + BANDS), (v) => (v / 255) * 90 - 90);
    },
  };
}

const native = () => (window as unknown as { MyDJApp?: { playing?(on: boolean): void } }).MyDJApp;

export const offline = new OfflineDecks();
