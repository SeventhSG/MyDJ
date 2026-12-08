// App state. Settings persist in localStorage; everything else is live.

import { engine, onAi, onPlayerError, onPosition, type Device, type EngineSetup, type Timeline, type Track } from "./engine";
import { checkUpdate, type Update } from "./update";
import { applyTheme } from "./themes";

export type View = "deck" | "library" | "settings" | "addons";
export type Mood = "chill" | "normal" | "hype" | "auto";

type Settings = {
  theme: string;
  folders: string[];
  device: string | null;
  volume: number;
  mood: Mood;
  letAiOrder: boolean;
  nonCommercial: boolean;
  voiceLang: "en" | "bg";
  announce: boolean;
  ttsProvider: TtsProvider;
  ttsEndpoint: string;   // custom provider only: an OpenAI-compatible /v1/audio/speech URL
  ttsVoice: string;      // provider voice name; empty = MyDJ's default for the language
  playlists: Playlist[];
  songGenre: Record<string, string>;   // a song's own genre, over the playlist's
};

/** A playlist is a folder in the library: it holds songs and other playlists. Its genre is
 *  what its songs are tagged with (a sub-playlist without one inherits its parent's). */
export type Playlist = { id: string; name: string; genre: string; parent: string | null; songs: string[] };

export const GENRES = ["Rap", "Pop", "Pop-folk", "Rock", "R&B", "House", "Electronic", "Latin", "Turkish", "Bulgarian", "Oldies", "Chill"];

export type TtsProvider = "edge" | "windows" | "openai" | "elevenlabs" | "azure" | "custom";

const DEFAULTS: Settings = {
  theme: "signal",
  folders: [],
  device: null,
  volume: 0.8,
  mood: "normal",
  letAiOrder: true,
  nonCommercial: true,
  voiceLang: "en",
  announce: false,
  ttsProvider: "edge",
  ttsEndpoint: "",
  ttsVoice: "",
  playlists: [],
  songGenre: {},
};

function load(): Settings {
  try {
    const s = { ...DEFAULTS, ...JSON.parse(localStorage.getItem("mydj.settings") ?? "{}") };
    if (!Array.isArray(s.playlists)) s.playlists = [];
    if (!s.songGenre || typeof s.songGenre !== "object") s.songGenre = {};
    return s;
  } catch {
    return { ...DEFAULTS };
  }
}

export type Toast = { id: number; kind: "info" | "error"; text: string };

class App {
  view = $state<View>("deck");
  settings = $state<Settings>(DEFAULTS);
  engineUp = $state(false);
  engineError = $state("");
  /** Set while the engine is being set up on a new PC, cleared when it is done. */
  engineSetup = $state<EngineSetup | null>(null);
  /** A newer MyDJ on GitHub, found at start. */
  update = $state<Update | null>(null);
  tracks = $state<Track[]>([]);
  scanning = $state(false);
  private lastScan = 0;
  progress = $state<{ task: string; i?: number; n?: number; title?: string; message?: string } | null>(null);
  aiMode = $state(false);
  setupOpen = $state(false);
  selected = $state<string[]>([]);
  adding = $state(0);                      // songs still being added to the playing set        // paths chosen for the set
  timeline = $state<Timeline | null>(null);
  preparing = $state(false);
  playing = $state(false);
  t = $state(0);
  underruns = $state(0);
  devices = $state<Device[]>([]);
  ready = $state<number[]>([]);           // decks rendered and ready to play instantly
  rendering = $state<string | null>(null); // song the engine is preparing right now
  autoStart = $state(false);              // AI mode: start playing as soon as the first song is ready
  toasts = $state<Toast[]>([]);
  private toastId = 0;

  async init() {
    this.settings = load();
    applyTheme(this.settings.theme);
    await onAi((e) => this.onEngine(e.name, e.data));
    await onPosition((t, u) => {
      this.underruns = u;
      // Right after a jump the audio core may still report the old spot for a moment: ignore it,
      // or the playhead snaps back to where you jumped from.
      if (performance.now() < this.seekUntil && Math.abs(t - this.seekTo) > 2) return;
      this.t = t;
    });
    await onPlayerError((m) => this.toast(m, "error"));
    if (!import.meta.env.DEV) checkUpdate().then((u) => (this.update = u)).catch(() => {});
    const st = await engine.setupStatus().catch(() => null);
    if (st && st.stage !== "done") this.engineSetup = st;
    try {
      await engine.ping();
      this.engineUp = true;
    } catch (e) {
      // The engine may still be starting; the "ready" event flips this.
      this.engineError = String(e);
    }
    await this.rejoin();
    if (this.engineUp) await this.importSavedSets();
    this.devices = await engine.devices().catch(() => []);
    if (this.settings.device) await engine.device(this.settings.device);
    await engine.volume(this.settings.volume);
    if (this.settings.folders.length) this.rescan();
    // New files show up on their own: when the window comes back, and every two minutes.
    const fresh = () => {
      if (this.settings.folders.length && !this.scanning && Date.now() - this.lastScan > 15_000) this.rescan();
    };
    window.addEventListener("focus", fresh);
    setInterval(fresh, 120_000);
  }

  /** After a reload, pick up the set the engine and the audio core are already playing. */
  // ---- playlists

  playlist(id: string | null): Playlist | undefined {
    return id ? this.settings.playlists.find((p) => p.id === id) : undefined;
  }

  children(id: string | null): Playlist[] {
    return this.settings.playlists.filter((p) => p.parent === id).sort((a, b) => a.name.localeCompare(b.name));
  }

  /** The playlist and everything under it. */
  subtree(id: string): Playlist[] {
    const out: Playlist[] = [];
    const walk = (pid: string) => {
      const p = this.playlist(pid);
      if (!p) return;
      out.push(p);
      for (const c of this.children(pid)) walk(c.id);
    };
    walk(id);
    return out;
  }

  /** Songs in a playlist, including its sub-playlists, without repeats, in their order. */
  songsIn(id: string): string[] {
    return [...new Set(this.subtree(id).flatMap((p) => p.songs))];
  }

  /** The genre a playlist gives its songs: its own, or the nearest parent's. */
  playlistGenre(id: string | null): string {
    let p = this.playlist(id);
    for (let guard = 0; p && guard < 32; guard++) {
      if (p.genre) return p.genre;
      p = this.playlist(p.parent);
    }
    return "";
  }

  /** A song's genre: its own tag, else the genre of the first playlist that holds it. */
  genreOf(path: string): string {
    const own = this.settings.songGenre[path];
    if (own) return own;
    for (const p of this.settings.playlists) if (p.songs.includes(path)) {
      const g = this.playlistGenre(p.id);
      if (g) return g;
    }
    return "";
  }

  genresFor(paths: string[]): Record<string, string> {
    const out: Record<string, string> = {};
    for (const p of paths) {
      const g = this.genreOf(p);
      if (g) out[p] = g;
    }
    return out;
  }

  private savePlaylists(next: Playlist[]) {
    this.settings.playlists = next;
    this.save();
  }

  createPlaylist(name: string, parent: string | null, genre = ""): Playlist {
    const p: Playlist = { id: crypto.randomUUID(), name: name.trim() || "New playlist", genre: genre.trim(), parent, songs: [] };
    this.savePlaylists([...this.settings.playlists, p]);
    return p;
  }

  updatePlaylist(id: string, patch: Partial<Pick<Playlist, "name" | "genre" | "parent">>) {
    if (patch.parent !== undefined && patch.parent !== null) {
      // A playlist cannot move into itself or into one of its own sub-playlists.
      if (this.subtree(id).some((p) => p.id === patch.parent)) return;
    }
    this.savePlaylists(this.settings.playlists.map((p) => (p.id === id ? { ...p, ...patch, name: (patch.name ?? p.name).trim() || p.name } : p)));
  }

  /** Delete a playlist and its sub-playlists. The songs stay in the library. */
  deletePlaylist(id: string) {
    const gone = new Set(this.subtree(id).map((p) => p.id));
    this.savePlaylists(this.settings.playlists.filter((p) => !gone.has(p.id)));
  }

  /** Sets the engine saved to disk (for example the one playing when the app was closed)
   *  become playlists, once each. */
  private importing = false;
  async importSavedSets() {
    if (this.importing) return;
    this.importing = true;
    try {
      const { sets } = await engine.savedSets();
      for (const s of sets) {
        const paths = [...new Set(s.songs.map((x) => x.path))];
        if (!paths.length) continue;
        const m = /^(\d{4})-(\d{2})-(\d{2})_(\d{2})(\d{2})/.exec(s.saved);
        const when = m ? new Date(+m[1], +m[2] - 1, +m[3], +m[4], +m[5]).toLocaleString("en-US", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false }) : s.saved;
        const p = this.createPlaylist(`Set, ${when}`, null);
        this.addToPlaylist(p.id, paths);
        this.toast(`Your saved set is now the playlist "${p.name}" (${paths.length} songs)`);
      }
    } catch {
      // an older engine without saved sets: nothing to import
    } finally {
      this.importing = false;
    }
  }

  /** Save the set on the decks, requests and added songs included, as a new playlist in play
   *  order. Returns it, or null when the decks are empty. */
  saveSet(): Playlist | null {
    const paths = [...new Set((this.timeline?.decks ?? []).map((d) => d.path))];
    if (paths.length === 0) return null;
    const when = new Date().toLocaleString("en-US", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false });
    const p = this.createPlaylist(`Set, ${when}`, null);
    this.addToPlaylist(p.id, paths);
    return { ...p, songs: paths };
  }

  addToPlaylist(id: string, paths: string[]) {
    this.savePlaylists(this.settings.playlists.map((p) => (p.id === id ? { ...p, songs: [...new Set([...p.songs, ...paths])] } : p)));
  }

  removeFromPlaylist(id: string, paths: string[]) {
    const drop = new Set(paths);
    this.savePlaylists(this.settings.playlists.map((p) => (p.id === id ? { ...p, songs: p.songs.filter((s) => !drop.has(s)) } : p)));
  }

  setSongGenre(paths: string[], genre: string) {
    const next = { ...this.settings.songGenre };
    for (const p of paths) {
      if (genre.trim()) next[p] = genre.trim();
      else delete next[p];
    }
    this.settings.songGenre = next;
    this.save();
  }

  /** Every genre in use, then the common ones. */
  get genreList(): string[] {
    const used = [...this.settings.playlists.map((p) => p.genre), ...Object.values(this.settings.songGenre)].filter(Boolean);
    return [...new Set([...used, ...GENRES])];
  }

  /** Take everything off the decks: the music stops and the set is forgotten. */
  async resetDecks() {
    this.intent++;
    this.autoStart = false;
    this.playing = false;
    try {
      await engine.stop().catch(() => {});
      await engine.clear();
    } catch (e) {
      this.toast(String(e), "error");
      return;
    }
    this.timeline = null;
    this.ready = [];
    this.adding = 0;
    this.t = 0;
    this.aiMode = false;
    this.toast("The decks are clear");
  }

  private async rejoin() {
    try {
      const st = await engine.state();
      if (!st.timeline) return;
      const ps = await engine.playerState();
      this.timeline = st.timeline;
      this.ready = (st as { ready?: number[] }).ready ?? [];
      this.selected = st.timeline.decks.map((d) => d.path);
      this.t = ps.t;
      this.playing = st.streaming && ps.playing;
      this.aiMode = true;
      this.learn();
    } catch {
      // Nothing playing yet, or the engine is still starting.
    }
  }

  save() {
    localStorage.setItem("mydj.settings", JSON.stringify(this.settings));
  }

  setTheme(id: string) {
    this.settings.theme = id;
    applyTheme(id);
    this.save();
  }

  toast(text: string, kind: Toast["kind"] = "info") {
    const id = ++this.toastId;
    this.toasts = [...this.toasts, { id, kind, text }];
    setTimeout(() => (this.toasts = this.toasts.filter((t) => t.id !== id)), kind === "error" ? 7000 : 3500);
  }

  private onEngine(name: string, data: any) {
    if (name === "setup") {
      this.engineSetup = data?.stage === "done" ? null : data;
    } else if (name === "ready") {
      this.engineUp = true;
      this.engineSetup = null;
      this.engineError = "";
      this.importSavedSets();
    } else if (name === "timeline" && data?.decks) {
      this.timeline = data;
      this.learn();
    } else if (name === "progress" && data?.task === "append") {
      this.adding = data.left ?? 0;
      if (!this.adding) this.toast("New songs are in the set");
    } else if (name === "progress" && data?.task === "append_failed") {
      this.toast(`Could not add ${titleFromPath(data.path)}: ${data.error}`, "error");
    } else if (name === "progress" && data?.task === "render") {
      this.rendering = data.title ?? "the next song";
    } else if (name === "progress" && data?.task === "rendered") {
      this.ready = data.ready ?? this.ready;
      this.rendering = null;
      if (this.autoStart && this.ready.includes(0)) {
        this.autoStart = false;
        this.play(0);
      }
    } else if (name === "progress") {
      this.progress = data.i !== undefined && data.n !== undefined && data.i >= data.n ? null : data;
    } else if (name === "stream_end") {
      this.playing = false;
    } else if (name === "error") {
      this.toast(data?.message ?? "The AI engine hit an error", "error");
    } else if (name === "engine_exit" || name === "engine_error") {
      this.engineUp = false;
      this.engineError = data?.message ?? "The AI engine stopped";
    }
  }

  async addFolder(path: string) {
    if (!this.settings.folders.includes(path)) {
      this.settings.folders = [...this.settings.folders, path];
      this.save();
    }
    await this.rescan();
  }

  /** Songs fetched from YouTube: their folder joins the library if it is not inside one already,
   *  and the new files show up right away, before the rescan finishes. */
  async downloaded(folder: string, files: string[]) {
    const norm = (p: string) => p.replace(/[\/]+$/, "").replace(/\//g, "\\").toLowerCase();
    const f = norm(folder);
    const inside = this.settings.folders.some((d) => f === norm(d) || f.startsWith(norm(d) + "\\"));
    const have = new Set(this.tracks.map((t) => t.path));
    this.tracks = [...this.tracks, ...files.filter((p) => !have.has(p)).map((p) => ({ path: p, title: titleFromPath(p) }))];
    if (!inside) await this.addFolder(folder);
    else await this.rescan();
  }

  removeFolder(path: string) {
    this.settings.folders = this.settings.folders.filter((f) => f !== path);
    this.save();
    this.rescan();
  }

  async rescan() {
    this.scanning = true;
    this.lastScan = Date.now();
    try {
      const { files } = await engine.scan(this.settings.folders);
      const known = new Map(this.tracks.map((t) => [t.path, t]));
      this.tracks = files.map((p) => known.get(p) ?? { path: p, title: titleFromPath(p) });
      this.learn();
    } catch (e) {
      this.toast(`Could not read the library: ${e}`, "error");
    } finally {
      this.scanning = false;
    }
  }

  async analyze(paths: string[]) {
    try {
      const { tracks } = await engine.analyze(paths);
      const byPath = new Map(tracks.map((t) => [t.path, t]));
      this.tracks = this.tracks.map((t) => byPath.get(t.path) ?? t);
      const bad = tracks.filter((t) => t.error);
      if (bad.length) this.toast(`${bad.length} song(s) could not be analysed`, "error");
    } catch (e) {
      this.toast(String(e), "error");
    }
  }

  /** Prep before the set: analyse, plan the order and the moves. */
  async prepare() {
    if (this.selected.length < 2) {
      this.toast("Pick at least two songs for the set", "error");
      return false;
    }
    this.preparing = true;
    this.ready = [];
    this.playing = false;
    try {
      const tl = await engine.plan(this.selected, this.settings.mood, !this.settings.letAiOrder, this.genresFor(this.selected));
      this.timeline = tl;
      const pending = (tl as { pending?: number }).pending ?? 0;
      if (pending) {
        this.adding = pending;
        this.toast(`Starting with ${tl.decks.length} songs; the other ${pending} join the set in the background as they are learned`);
      }
      this.learn();
      return true;
    } catch (e) {
      this.toast(String(e), "error");
      return false;
    } finally {
      this.preparing = false;
      this.progress = null;
    }
  }

  // What the user last asked for. Starting can take a moment (the song may still be rendering),
  // so a Pause pressed meanwhile must win over the start that is still on its way.
  private intent = 0;
  private seekTo = 0;
  private seekUntil = 0;

  /** Jump the playhead (and the audio, when playing). */
  seek(t: number) {
    this.t = t;
    this.seekTo = t;
    this.seekUntil = performance.now() + 2500;
    if (this.playing) this.play(t);
  }

  async play(from = this.t) {
    if (!this.timeline) return;
    const mine = ++this.intent;
    this.playing = true;
    try {
      await engine.playFrom(from);
      if (mine !== this.intent) await engine.stop(); // paused while it was starting
    } catch (e) {
      if (mine === this.intent) this.playing = false;
      this.toast(String(e), "error");
    }
  }

  async togglePause() {
    if (!this.timeline) return;
    this.autoStart = false; // the user has taken over
    if (!this.playing) {
      await this.play(this.t);
      return;
    }
    this.intent++;
    this.playing = false;
    await engine.stop().catch((e) => this.toast(String(e), "error"));
  }

  /** Picked songs that are not in the playing set yet. */
  get newPicks(): string[] {
    const inSet = new Set(this.timeline?.decks.map((d) => d.path) ?? []);
    return this.selected.filter((p) => !inSet.has(p));
  }

  async addToSet() {
    const paths = this.newPicks;
    if (!paths.length) return;
    try {
      const { queued } = await engine.append(paths, this.genresFor(paths));
      this.adding = queued;
      this.toast(`Adding ${paths.length} song${paths.length === 1 ? "" : "s"} to the end of the set, one by one`);
    } catch (e) {
      this.toast(String(e), "error");
    }
  }

  async request(path: string) {
    if (!this.timeline) {
      this.toast("Start a set first, then requests go in after the next song");
      return;
    }
    try {
      const tl = await engine.request(path, this.genreOf(path));
      this.timeline = tl;
      this.learn();
      const n = tl.request?.after ?? 1;
      const when = n <= 0 ? "is playing now" : n === 1 ? "plays after this song"
        : n === 2 ? "plays after the next song" : `plays in ${n - 1} songs, so it is ready in time`;
      this.toast(`${titleFromPath(path)} ${when}`);
    } catch (e) {
      this.toast(String(e), "error");
    }
  }

  /** Fold what the plan learned about each song (BPM, length) back into the library list. */
  private learn() {
    const tl = this.timeline;
    if (!tl) return;
    const info = new Map(tl.decks.map((d) => [d.path, d]));
    this.tracks = this.tracks.map((t) => {
      const d = info.get(t.path);
      return d ? { ...t, title: d.title, bpm: t.bpm ?? d.bpm, duration: t.duration ?? d.duration, camelot: t.camelot ?? d.key } : t;
    });
  }

  async setVolume(v: number) {
    this.settings.volume = v;
    await engine.volume(v);
    this.save();
  }

  async setDevice(id: string | null) {
    this.settings.device = id;
    await engine.device(id);
    this.save();
  }
}

export function titleFromPath(p: string): string {
  const base = p.split(/[\\/]/).pop() ?? p;
  return base.replace(/\.[^.]+$/, "");
}

export const app = new App();
