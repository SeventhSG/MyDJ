// App state. Settings persist in localStorage; everything else is live.

import { engine, onAddonCall, addons, type AddonCall, onAi, onPlayerError, onPosition, type Device, type EngineSetup, type Timeline, type Track, type YtSong, remote, onRemoteChanged, onRemoteVolume } from "./engine";
import { onPhone, phone } from "./phone.svelte";
import { checkUpdate, type Update } from "./update";
import { matchSongs, sameSong, songId } from "./match";
import { outerFolders, within } from "./folders";
import { cleanPlaylists, onceBy } from "./lists";
import { BANDS, EQ_MAX, validGains } from "./eq";
import { boardAt } from "./board";
import { applyTheme, seasonalTheme } from "./themes";
import { AutoSounds } from "./autosound.svelte";
import { Announcer, type Announcement, type Intro } from "./announce.svelte";
import type { EnergyPoint, VoiceOpts } from "./engine";

export type View = "deck" | "library" | "remix" | "visuals" | "announce" | "settings" | "addons";
export type Mood = "chill" | "normal" | "hype" | "auto";

type Settings = {
  theme: string;
  folders: string[];
  device: string | null;
  volume: number;
  eq: { on: boolean; gains: number[] };   // this computer's speakers; a phone keeps its own
  mood: Mood;
  letAiOrder: boolean;
  creativity: number;
  vibeMix: boolean;      // full vibe mix (experimental): every song 20 to 30 seconds
  nonCommercial: boolean;
  ttsProvider: TtsProvider;
  ttsEndpoint: string;   // custom provider only: an OpenAI-compatible /v1/audio/speech URL
  ttsVoice: string;      // provider voice name for OpenAI-compatible voices; empty = the provider's default
  ttsVoiceEdge: string;  // Microsoft online voice, any language it speaks (Cyrillic text it cannot
                         // read goes to a Bulgarian voice of the same gender, in the engine)
  ttsRate: number;       // voice speed, percent (-50..50)
  ttsPitch: number;      // voice pitch, Hz (-50..50)
  duck: number;          // music level under an announcement, 0..1
  announcements: Announcement[];
  intro: Intro;          // MyDJ names the next song between songs
  playlists: Playlist[];
  songGenre: Record<string, string>;   // a song's own genre, over the playlist's
  visuals: "auto" | "full" | "light";  // light: half-rate deck, no animated hands or spectrum
  clips: { shape: "tall" | "wide"; eq: "auto" | "bars" | "ring" | "wave" | "dots"; folder: string };   // folder empty = Videos
  getFolder: string;     // where downloaded songs go; empty = the MyDJ folder
  autoUpdate: boolean;   // fetch and install new versions without asking
  seasonal: boolean;     // the holiday theme from 1 December to 6 January
  autoSounds: boolean;   // MyDJ fires a soundboard sound on some big drops
  snow: boolean;         // light snowfall over the app with the holiday theme
  lights: boolean;       // string lights along the top bar with the holiday theme
  newYear: boolean;      // the New Year countdown and the midnight moment with the holiday theme
  midnightShow: boolean; // 31 December, while a set plays: the countdown and the show at 00:00
  confetti: boolean;     // the visuals throw confetti on big drops
  strobe: boolean;       // the visuals strobe on big drops, at most three flashes a second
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
  eq: { on: false, gains: [0, 0, 0, 0, 0, 0] },
  mood: "normal",
  letAiOrder: true,
  creativity: 50,
  vibeMix: false,
  nonCommercial: true,
  ttsProvider: "edge",
  ttsEndpoint: "",
  ttsVoice: "",
  ttsVoiceEdge: "en-US-AndrewNeural",
  ttsRate: 0,
  ttsPitch: 0,
  duck: 0.28,
  announcements: [],
  intro: { on: false, every: 3, text: "Up next, {next}." },
  playlists: [],
  songGenre: {},
  visuals: "auto",
  clips: { shape: "tall", eq: "auto", folder: "" },
  getFolder: "",
  autoUpdate: true,
  seasonal: false,
  autoSounds: true,
  snow: true,
  lights: true,
  newYear: true,
  midnightShow: true,
  confetti: true,
  strobe: false,
};

function load(): Settings {
  try {
    const raw = JSON.parse(localStorage.getItem("mydj.settings") ?? "{}");
    const s = { ...DEFAULTS, ...raw };
    if (!Number.isInteger(s.creativity) || s.creativity < 0 || s.creativity > 100) s.creativity = 50;
    if (typeof s.vibeMix !== "boolean") s.vibeMix = false;
    s.eq = { on: s.eq?.on === true, gains: [...(validGains(s.eq?.gains) ?? BANDS.map(() => 0))] };
    s.playlists = cleanPlaylists(s.playlists);
    s.folders = Array.isArray(s.folders) ? outerFolders(s.folders) : [];     // one inside another was saved before 0.10.1
    if (!s.songGenre || typeof s.songGenre !== "object") s.songGenre = {};
    s.announcements = Array.isArray(s.announcements) ? onceBy(s.announcements.filter(Boolean), (a: Announcement) => a.id) : [];
    s.intro = { ...DEFAULTS.intro, ...(s.intro ?? {}) };
    // Before any language: an English and a Bulgarian voice, and a language switch between them.
    if (!raw.ttsVoiceEdge && (raw.ttsVoiceEn || raw.ttsVoiceBg)) {
      s.ttsVoiceEdge = (raw.voiceLang === "bg" ? raw.ttsVoiceBg : raw.ttsVoiceEn) || DEFAULTS.ttsVoiceEdge;
    }
    for (const k of ["voiceLang", "announce", "ttsVoiceEn", "ttsVoiceBg", "ttsVoiceCyrillic"]) delete s[k];
    return s;
  } catch {
    return { ...DEFAULTS };
  }
}

export type Toast = { id: number; kind: "info" | "error"; text: string; count: number; undo?: () => void };

export type FetchItem = {
  batch: string; i: number; query: string; folder?: string;
  status: "starting" | "queued" | "downloading" | "retrying" | "done" | "error" | "cancelled";
  percent: number; title: string; files: string[]; error: string;
  song?: YtSong;   // picked from a playlist or a search, so it can be tried again
  blocked?: boolean;   // YouTube's bot check, or the sign-in that could not be read
};

/** Engine errors can carry file paths (and with them the Windows user name). Addons get a plain
 *  sentence instead; the details stay in the engine log on this PC. */
function plain(e: unknown): string {
  const msg = (e instanceof Error ? e.message : String(e)).slice(0, 300);
  return /[A-Za-z]:[\\/]|\\\\|\/Users\/|\/home\/|Traceback|File "/.test(msg) ? "MyDJ could not do that. The details are in its engine log." : msg;
}

export class App {
  view = $state<View>("deck");
  /** Announcements: said now, scheduled, and between songs. */
  announcer = new Announcer(this);
  autoSounds = new AutoSounds(this);
  settings = $state<Settings>(DEFAULTS);
  engineUp = $state(false);
  engineError = $state("");
  /** Set while the engine is being set up on a new PC, cleared when it is done. */
  engineSetup = $state<EngineSetup | null>(null);
  /** The downloads that go on while the app is in use. */
  bgDownload = $state<EngineSetup | null>(null);
  /** A newer MyDJ on GitHub, found at start. */
  update = $state<Update | null>(null);
  /** The automatic update: "" (none or not started), fetching the installer, ready to run, running. */
  updateStage = $state<"" | "fetching" | "ready" | "installing">("");
  private updatePath = "";
  tracks = $state<Track[]>([]);
  scanning = $state(false);
  private lastScan = 0;
  progress = $state<{ task: string; path?: string; i?: number; n?: number; title?: string; message?: string } | null>(null);
  aiMode = $state(false);
  setupOpen = $state(false);
  selected = $state<string[]>([]);
  adding = $state(0);                      // songs still being added to the playing set        // paths chosen for the set
  // Raw: replaced whole by every plan, never edited in place. A deep proxy made every waveform
  // and platter read of the per-bar data go through Svelte's tracking, 30 times a second.
  // Detailed waves by wave_key (same song, same part, same mapping): a re-plan (adding a song,
  // a request) keeps the waves already fetched instead of flashing back to the bar overview.
  private fineCache = new Map<string, number[][]>();
  private tl = $state.raw<Timeline | null>(null);
  get timeline(): Timeline | null { return this.tl; }
  set timeline(v: Timeline | null) {
    this.tl = v && this.fineCache.size && v.decks.some((d) => !d.fine?.length && d.wave_key && this.fineCache.has(d.wave_key))
      ? { ...v, decks: v.decks.map((d) => (!d.fine?.length && d.wave_key && this.fineCache.has(d.wave_key) ? { ...d, fine: this.fineCache.get(d.wave_key) } : d)) }
      : v;
  }
  private rememberFine(key: string, fine: number[][]) {
    this.fineCache.delete(key);
    this.fineCache.set(key, fine);
    while (this.fineCache.size > 8) this.fineCache.delete(this.fineCache.keys().next().value!);
  }
  preparing = $state(false);
  playing = $state(false);
  t = $state(0);
  underruns = $state(0);
  outputSpeed = $state(1);
  targetOutputSpeed = $state(1);
  devices = $state<Device[]>([]);
  ready = $state<number[]>([]);
  // The judge's verdict on each rendered transition (by index), as the engine hears it.
  judged = $state<Record<number, Verdict>>({});           // decks rendered and ready to play instantly
  rendering = $state<string | null>(null); // song the engine is preparing right now
  /** A deck file being written or opened: songs and bytes so far. part "learned" is what MyDJ knows
   *  about the songs, copied before them on an import. */
  deckJob = $state<{ stage: "export" | "import"; i: number; n: number; done: number; total: number; title: string | null; part: "learned" | "songs" } | null>(null);
  /** How the last deck file ended. Stays on screen until it is closed. */
  deckResult = $state<{ ok: boolean; title: string; text: string } | null>(null);
  /** The song the AI models are on right now, how far they are, and on what. */
  songWork = $state<{ path: string; kind: "stems" | "beats" | string; stage: string; i: number; n: number; device: string } | null>(null);
  /** Something about the PC that slows or stops a prep (a full drive, no memory left). */
  prepNote = $state("");
  /** Genres MyDJ hears by itself, by path: shown where a song has no tag of its own. */
  heard = $state<Record<string, string>>({});
  autoStart = $state(false);              // AI mode: start playing as soon as the first song is ready
  toasts = $state<Toast[]>([]);
  private toastId = 0;
  /** Auto visuals found this PC too busy to draw the deck smoothly (for this run). */
  slowPc = $state(false);
  /** Desktop window: a phone has the music (phone mode), and whether the PC's speakers are off. */
  phoneOnAir = $state(false);
  pcMuted = $state(false);
  /** Automatic sounds and announcements run in one place only: where the music is heard. */
  get ownsSound() { return onPhone ? phone.listening : !this.phoneOnAir; }
  /** Light visuals: the deck moves at half rate and the purely decorative parts are off. The
   *  music never depends on this: it plays from the audio core, not from the screen. */
  get lite(): boolean {
    // Phones run light unless the PC was set to Full: the screen there is small and slow.
    if (onPhone) return this.settings.visuals !== "full";
    return this.settings.visuals === "light" || (this.settings.visuals !== "full" && this.slowPc);
  }
  private lastT = 0;
  private tAt = 0;
  /** The set clock for drawing at the screen's own rate: the last position the audio core
   *  reported, advanced by the time since. Position reports can come ten times a second; this
   *  moves every frame, so a playhead glides instead of stepping. */
  smoothNow(): number {
    if (!this.playing || !this.tAt) return this.t;
    const dt = Math.min(0.5, (performance.now() - this.tAt) / 1000);
    return this.t + dt * this.outputSpeed;
  }

  /** Auto visuals: watch the frame rate while a set plays on the deck. When over a few seconds a
   *  quarter of the frames come late (under 20 per second), switch to light visuals for this run.
   *  Frames from a hidden or minimised window are skipped: those are slowed down on purpose. */
  private watchFrames() {
    let last = 0, n = 0, late = 0, since = 0;
    const step = (now: number) => {
      if (this.slowPc || this.settings.visuals !== "auto") { last = 0; requestAnimationFrame(step); return; }
      const on = this.playing && this.view === "deck" && document.visibilityState === "visible";
      if (on && last) {
        const dt = now - last;
        if (dt < 500) {                     // longer: the window was hidden or the PC slept
          n++;
          if (dt > 50) late++;
          if (!since) since = now;
          if (now - since > 4000 && n > 20) {
            if (late / n >= 0.25) {
              this.slowPc = true;
              this.toast("This PC is busy, so MyDJ switched to light visuals. The music is not affected. Change it in Settings.");
            }
            n = 0; late = 0; since = 0;
          }
        }
      }
      last = on ? now : 0;
      requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }

  /** The saved settings and theme, before anything else: a phone may wait long for its PC. */
  dress() {
    this.settings = load();
    applyTheme(this.themeNow());
  }

  async init() {
    this.settings = load();
    applyTheme(this.themeNow());
    await onAi((e) => this.onEngine(e.name, e.data));
    await onPosition((t, u, speed, targetSpeed) => {
      this.underruns = u;
      // Right after a jump the audio core may still report the old spot for a moment: ignore it,
      // or the playhead snaps back to where you jumped from.
      if (performance.now() < this.seekUntil && Math.abs(t - this.seekTo) > 2) return;
      // Light visuals: 15 updates a second instead of 30 (each one redraws the whole deck).
      const now = performance.now();
      if (this.lite && now - this.lastT < (onPhone ? 95 : 62) && Math.abs(t - this.t) < 1) return;
      this.lastT = now;
      this.t = t;
      this.tAt = now;
      this.outputSpeed = speed;
      this.targetOutputSpeed = targetSpeed;
    });
    await onPlayerError((m) => this.toast(m, "error"));
    this.watchFrames();
    await onAddonCall((c) => this.onAddon(c));
    if (!onPhone) {
      // A connected phone has the music, whether or not it is playing yet: the PC stays quiet.
      await onRemoteChanged((r) => { this.phoneOnAir = r.listening || !!r.phones; this.pcMuted = r.pcMuted; });
      remote.state().then((r) => { this.phoneOnAir = r.listening || !!r.phones; this.pcMuted = r.pcMuted; }).catch(() => {});
      await onRemoteVolume((v) => { this.settings.volume = v; this.save(); });
      remote.pushSettings(this.settings).catch(() => {});
    }
    if (!import.meta.env.DEV && !onPhone) checkUpdate().then((u) => { this.update = u; this.autoUpdate(); }).catch(() => {});
    const st = await engine.setupStatus().catch(() => null);
    if (st) this.onSetup(st);
    try {
      await engine.ping();
      this.engineUp = true;
    } catch (e) {
      // The engine may still be starting; the "ready" event flips this.
      this.engineError = String(e);
    }
    await this.rejoin();
    if (this.engineUp) await this.importSavedSets();
    this.devices = onPhone ? [] : await engine.devices().catch(() => []);
    if (this.settings.device && !onPhone) await engine.device(this.settings.device);
    await engine.volume(this.settings.volume);
    if (!onPhone) await engine.eq(this.settings.eq.on, $state.snapshot(this.settings.eq.gains)).catch(() => {});
    await engine.voiceDuck(this.settings.duck).catch(() => {});
    this.announcer.start();
    this.autoSounds.start();
    if (this.settings.folders.length) this.rescan();
    // New files show up on their own: when the window comes back, and every two minutes.
    const fresh = async () => {
      if (onPhone && await this.followPc()) return;
      if (this.settings.folders.length && !this.scanning && Date.now() - this.lastScan > 15_000) this.rescan();
    };
    window.addEventListener("focus", () => void fresh());
    if (onPhone) document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") void fresh(); });
    setInterval(() => void fresh(), 120_000);
    // Keep detail for the two visible decks. The bar overview is available as soon as the set is planned.
    let fineBusy = false;
    setInterval(async () => {
      let tl = this.timeline;
      if (!tl || fineBusy) return;
      // A deck that scrolls back into view takes its wave from the cache without asking the engine.
      if (tl.decks.some((d) => !d.fine?.length && d.wave_key && this.fineCache.has(d.wave_key))) {
        this.timeline = tl;
        tl = this.timeline!;
      }
      const { left, right } = boardAt(tl, this.t);
      const visible = [left.deck, right.deck];
      const want = visible.flatMap((deck) => deck?.wave_key && !deck.fine?.length
        ? [{ index: deck.index, key: deck.wave_key }] : []);
      if (!want.length) return;
      fineBusy = true;
      try {
        const r = await engine.fine(want);
        if (this.timeline !== tl || !Object.keys(r.fine).length) return;
        this.timeline = { ...tl, decks: tl.decks.map((d) => {
          const fine = r.fine[String(d.index)];
          if (fine && d.wave_key) this.rememberFine(d.wave_key, fine);
          if (fine) return { ...d, fine };
          // Only the cached waves (the 8 most recent) stay on the decks, so a long party set
          // does not keep a megabyte of samples for every song it has passed.
          return d.fine && (!d.wave_key || !this.fineCache.has(d.wave_key)) ? { ...d, fine: undefined } : d;
        }) };
      } catch {
        // Engine busy or restarting: try again on the next tick.
      } finally {
        fineBusy = false;
      }
    }, 2_000);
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

  private heardTimer: ReturnType<typeof setTimeout> | null = null;
  /** Ask for the genres MyDJ hears, a moment from now: many songs learned in a row ask once. */
  private hearSoon(ms = 15000) {
    if (this.heardTimer) return;
    this.heardTimer = setTimeout(async () => {
      this.heardTimer = null;
      const paths = this.tracks.map((t) => t.path);
      if (!paths.length) return;
      if (this.preparing) return this.hearSoon();      // prep comes first
      try {
        this.heard = (await engine.genres(paths)).genres ?? {};
      } catch { /* A guess is only a nicety: the column stays empty. */ }
    }, ms);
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

  /** Delete a playlist and its sub-playlists. The songs stay in the library. Returns the undo. */
  deletePlaylist(id: string): () => void {
    const was = this.subtree(id).map((p) => ({ ...p, songs: [...p.songs] }));
    const gone = new Set(was.map((p) => p.id));
    this.savePlaylists(this.settings.playlists.filter((p) => !gone.has(p.id)));
    return () => {
      const now = new Set(this.settings.playlists.map((p) => p.id));
      const back = was.filter((p) => !now.has(p.id));
      const known = new Set([...now, ...back.map((p) => p.id)]);
      this.savePlaylists([...this.settings.playlists, ...back.map((p) => (p.parent && !known.has(p.parent) ? { ...p, parent: null } : p))]);
    };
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

  /** A newer release is out: fetch its installer in the background (the engine checks it against
   *  the release's SHA-256), then install it once nothing is playing and no set is on the decks.
   *  A set on the decks waits for the next launch, when the checked installer is still there. */
  async autoUpdate() {
    if (!this.update?.auto || this.updateStage || !this.settings.autoUpdate) return;
    this.updateStage = "fetching";
    try {
      for (let i = 0; i < 120 && !this.engineUp; i++) await new Promise((r) => setTimeout(r, 5000));
      const r = await engine.updateFetch(this.update.version);
      this.updatePath = r.path;
      this.updateStage = "ready";
      this.installWhenIdle();
    } catch {
      this.updateStage = "";       // the notice and the release page still work by hand
      if (this.update) this.update = { ...this.update, auto: false };
    }
  }

  private installWhenIdle() {
    if (this.updateStage !== "ready") return;
    if (this.playing || this.timeline || this.preparing) {
      setTimeout(() => this.installWhenIdle(), 30_000);
      return;
    }
    void this.updateNow();
  }

  /** Run the checked installer now: MyDJ closes, updates and opens again. */
  async updateNow() {
    if (this.updateStage !== "ready" || this.playing) return;
    this.updateStage = "installing";
    this.toast(`Updating MyDJ to ${this.update?.version}. It opens again in a moment.`);
    await new Promise((r) => setTimeout(r, 2500));
    try {
      await engine.updateInstall(this.updatePath);
    } catch (e) {
      this.updateStage = "ready";
      this.toast(`Could not update: ${e instanceof Error ? e.message : String(e)}`, "error");
    }
  }

  /** Write songs, with everything MyDJ learned about them, to one .mydjdeck file for another PC.
   *  Asks where to save it. */
  async exportDeck(name: string, paths: string[]) {
    if (this.deckJob || !paths.length) return;
    try {
      const { save } = await import("@tauri-apps/plugin-dialog");
      const file = await save({
        title: "Export deck",
        defaultPath: `${name.replace(/[<>:"/\\|?*]+/g, " ").trim() || "Deck"}.mydjdeck`,
        filters: [{ name: "MyDJ deck", extensions: ["mydjdeck"] }],
      });
      if (!file || this.deckJob) return;
      this.deckStopped = false;
      this.deckResult = null;
      this.deckJob = { stage: "export", i: 0, n: paths.length, done: 0, total: 0, title: null, part: "songs" };
      const songs = paths.map((p) => ({ path: p, title: this.tracks.find((t) => t.path === p)?.title ?? titleFromPath(p), genre: this.genreOf(p) }));
      const r = await engine.deckExport(file, name, songs, this.settings.mood, this.focus);
      const mb = r.bytes / (1 << 20);
      const size = mb >= 1024 ? `${(mb / 1024).toFixed(1)} GB` : `${Math.round(mb)} MB`;
      const gone = r.missing.length ? ` ${r.missing.length} missing song${r.missing.length === 1 ? " was" : "s were"} left out.` : "";
      const fresh = r.songs - r.learned;
      const unlearned = fresh > 0 ? ` ${fresh} song${fresh === 1 ? " is" : "s are"} not learned yet and will be learned on the other PC.` : "";
      this.deckResult = { ok: true, title: "Deck exported", text: `${r.songs} songs, ${size}.${gone}${unlearned}` };
    } catch (e) {
      this.deckResult = this.deckStopped ? { ok: true, title: "Export stopped", text: "No file was written." }
        : { ok: false, title: "The export failed", text: e instanceof Error ? e.message : String(e) };
    } finally {
      this.deckJob = null;
    }
  }

  /** Open a .mydjdeck file: its songs land in the library under Decks, it becomes a playlist in
   *  play order with its genres, and its mood is picked. Returns the playlist. */
  async importDeck(): Promise<Playlist | null> {
    if (this.deckJob) return null;
    try {
      const { open } = await import("@tauri-apps/plugin-dialog");
      const file = await open({ title: "Import deck", multiple: false, directory: false, filters: [{ name: "MyDJ deck", extensions: ["mydjdeck"] }] });
      if (!file || Array.isArray(file) || this.deckJob) return null;
      this.deckStopped = false;
      this.deckResult = null;
      this.deckJob = { stage: "import", i: 0, n: 0, done: 0, total: 0, title: null, part: "learned" };
      const r = await engine.deckImport(file);
      // The songs are in the list at once; the import does not wait for the rescan behind it.
      void this.downloaded(r.folder, r.songs.map((s) => s.path));
      const p = this.createPlaylist(r.name, null);
      const paths = r.songs.map((s) => s.path);
      this.addToPlaylist(p.id, paths);
      const tags = { ...this.settings.songGenre };
      for (const s of r.songs) if (s.genre && s.genre !== this.genreOf(s.path)) tags[s.path] = s.genre;
      this.settings.songGenre = tags;
      if (r.mood === "chill" || r.mood === "normal" || r.mood === "hype") this.settings.mood = r.mood;
      this.save();
      const again = r.relearn ? ` ${r.relearn} song${r.relearn === 1 ? "" : "s"} will be learned again.` : "";
      this.deckResult = { ok: true, title: "Deck imported", text: `"${p.name}" has ${paths.length} songs and is ready to prep.${again}` };
      return { ...p, songs: paths };
    } catch (e) {
      this.deckResult = this.deckStopped ? { ok: true, title: "Import stopped", text: "Import the deck again to go on where it stopped." }
        : { ok: false, title: "The import failed", text: e instanceof Error ? e.message : String(e) };
      return null;
    } finally {
      this.deckJob = null;
    }
  }

  private deckStopped = false;
  /** Stop the deck file that is being written or opened. */
  stopDeckJob() {
    if (!this.deckJob) return;
    this.deckStopped = true;
    engine.deckCancel().catch((e) => { this.deckStopped = false; this.toast(String(e), "error"); });
  }

  addToPlaylist(id: string, paths: string[]) {
    this.savePlaylists(this.settings.playlists.map((p) => (p.id === id ? { ...p, songs: [...new Set([...p.songs, ...paths])] } : p)));
  }

  removeFromPlaylist(id: string, paths: string[]) {
    const drop = new Set(paths);
    this.savePlaylists(this.settings.playlists.map((p) => (p.id === id ? { ...p, songs: p.songs.filter((s) => !drop.has(s)) } : p)));
  }

  /** Add songs to a playlist and say so, with an undo. */
  putIn(id: string, paths: string[]) {
    const p = this.playlist(id);
    if (!p) return;
    const has = new Set(p.songs);
    const fresh = [...new Set(paths)].filter((x) => !has.has(x));
    if (!fresh.length) return this.toast(`Already in ${p.name}`);
    this.addToPlaylist(id, fresh);
    this.toast(`Added ${fresh.length === 1 ? this.songName(fresh[0]) : `${fresh.length} songs`} to ${p.name}`, "info",
      () => this.removeFromPlaylist(id, fresh));
  }

  /** Take songs out of a playlist (and, with deep, the playlists inside it), with an undo that
   *  puts each back where it was. Only the list changes, never the file. */
  takeOut(id: string, paths: string[], deep = true) {
    const top = this.playlist(id);
    if (!top) return;
    const drop = new Set(paths);
    const was = new Map((deep ? this.subtree(id) : [top]).filter((p) => p.songs.some((x) => drop.has(x)))
      .map((p) => [p.id, [...p.songs]] as const));
    if (!was.size) return;
    const n = new Set([...was.values()].flat().filter((x) => drop.has(x)));
    this.savePlaylists(this.settings.playlists.map((p) => (was.has(p.id) ? { ...p, songs: p.songs.filter((x) => !drop.has(x)) } : p)));
    this.toast(`Took ${n.size === 1 ? this.songName([...n][0]) : `${n.size} songs`} out of ${top.name}. Still in your library.`, "info", () =>
      this.savePlaylists(this.settings.playlists.map((p) => {
        const old = was.get(p.id);
        if (!old) return p;
        const now = new Set(p.songs), before = new Set(old);
        return { ...p, songs: [...old.filter((x) => now.has(x) || drop.has(x)), ...p.songs.filter((x) => !before.has(x))] };
      })));
  }

  private songName(path: string): string {
    return `"${this.tracks.find((t) => t.path === path)?.title ?? titleFromPath(path)}"`;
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
    this.forgetSet();
    this.toast("The decks are clear");
  }

  private forgetSet() {
    this.autoStart = false;
    this.playing = false;
    this.timeline = null;
    this.focus = "off";
    this.ready = [];
    this.judged = {};
    this.adding = 0;
    this.t = 0;
    this.aiMode = false;
  }

  private async rejoin() {
    try {
      const st = await engine.state();
      if (!st.timeline) return;
      const ps = await engine.playerState();
      this.timeline = st.timeline;
      this.ready = (st as { ready?: number[] }).ready ?? [];
      this.judged = (st as { judged?: Record<number, Verdict> }).judged ?? {};
      this.selected = st.timeline.decks.map((d) => d.path);
      this.t = ps.t;
      this.outputSpeed = ps.speed ?? 1;
      this.targetOutputSpeed = ps.targetSpeed ?? 1;
      this.playing = st.streaming && ps.playing;
      this.aiMode = true;
      this.learn();
    } catch {
      // Nothing playing yet, or the engine is still starting.
    }
  }

  save() {
    localStorage.setItem("mydj.settings", JSON.stringify(this.settings));
    if (!onPhone) remote.pushSettings(this.settings).catch(() => {});
  }

  /** Phone mode: catch up with the set after the connection to the PC came back. */
  async resync() {
    await this.rejoin();
    await this.followPc();
  }

  private pcMusic = "";
  /** On a phone: take over the PC's folders and playlists when they changed there. The app can
   *  stay open for days in the background, so reading them only at the start is not enough.
   *  True when something changed and the songs were read again. */
  async followPc(): Promise<boolean> {
    const pc = await remote.settings().catch(() => null);
    if (!pc || typeof pc !== "object" || !Array.isArray(pc.folders)) return false;
    const music = { folders: pc.folders as string[], playlists: cleanPlaylists(pc.playlists),
      songGenre: (pc.songGenre && typeof pc.songGenre === "object" ? pc.songGenre : {}) as Settings["songGenre"] };
    const now = JSON.stringify(music);
    if (now === this.pcMusic) return false;
    this.pcMusic = now;
    Object.assign(this.settings, music);
    this.save();
    await this.rescan();
    return true;
  }

  setTheme(id: string) {
    this.settings.theme = id;
    applyTheme(this.themeNow());
    this.save();
  }

  /** The theme to show: the holiday one in season when that is switched on, else the chosen one. */
  themeNow(): string {
    return seasonalTheme(this.settings.seasonal) ?? this.settings.theme;
  }

  setSeasonal(on: boolean) {
    this.settings.seasonal = on;
    applyTheme(this.themeNow());
    this.save();
  }

  /** The voice announcements are spoken with, as chosen in Settings. */
  voiceOpts(): VoiceOpts {
    const s = this.settings;
    return {
      provider: s.ttsProvider, voice: s.ttsVoice, endpoint: s.ttsEndpoint,
      edgeVoice: s.ttsVoiceEdge, rate: s.ttsRate, pitch: s.ttsPitch,
    };
  }

  async setDuck(level: number) {
    this.settings.duck = level;
    await engine.voiceDuck(level).catch(() => {});
    this.save();
  }

  toast(text: string, kind: Toast["kind"] = "info", undo?: () => void) {
    // A repeated message joins the toast already showing it (with a count) instead of stacking,
    // and at most three show at once, so a burst of errors never covers the deck.
    // One with an undo stays on its own: it takes back exactly what it says.
    const same = undo ? undefined : this.toasts.find((t) => t.text === text && t.kind === kind && !t.undo);
    const id = ++this.toastId;
    const rest = this.toasts.filter((t) => t !== same);
    this.toasts = [...rest, { id, kind, text, count: (same?.count ?? 0) + 1, undo }].slice(-3);
    setTimeout(() => (this.toasts = this.toasts.filter((t) => t.id !== id)), undo ? 10000 : kind === "error" ? 7000 : 3500);
  }

  private onSetup(s: EngineSetup) {
    const blocking = s.stage === "copy" || s.stage === "sync" || s.stage === "failed";
    this.engineSetup = blocking ? s : null;
    this.bgDownload = blocking || s.stage === "done" ? null : s;
  }

  private onEngine(name: string, data: any) {
    if (name === "fetch" && data && typeof data.i === "number") {
      this.onFetch(data as FetchItem);
    } else if (name === "setup") {
      this.onSetup(data);
    } else if (name === "ready") {
      this.engineUp = true;
      this.engineSetup = null;
      this.engineError = "";
      this.importSavedSets();
      // A restarted engine has forgotten which songs it still has to learn.
      if (this.lastScan && this.settings.folders.length) void this.rescan();
    } else if (name === "cleared") {
      this.intent++;
      this.forgetSet();
    } else if (name === "judged" && typeof data?.index === "number") {
      this.judged = { ...this.judged, [data.index]: { score: data.score, grade: data.grade, verdict: data.verdict, notes: data.notes ?? [] } };
    } else if (name === "timeline" && data?.decks) {
      // Keep the scores of transitions the new set did not change (a song added further along):
      // same two songs, same move. The engine sends any it judges again under the new numbers.
      const old = this.timeline;
      // A score can point past the old timeline (one judged on the engine's newer set, or left
      // from the set before): it matches nothing then, instead of stopping every update here.
      const idOf = (tl: Timeline, i: number) => {
        const x = tl.transitions[i];
        return x ? `${tl.decks[x.a]?.path}|${tl.decks[x.b]?.path}|${x.move}` : "";
      };
      const kept: Record<number, Verdict> = {};
      if (old) {
        const byId = new Map(Object.entries(this.judged).map(([i, v]) => [idOf(old, +i), v]));
        byId.delete("");
        (data as Timeline).transitions.forEach((_, i) => {
          const v = byId.get(idOf(data, i));
          if (v) kept[i] = v;
        });
      }
      this.timeline = data;
      this.judged = kept;
      this.learn();
    } else if (name === "progress" && data?.task === "lyrics_unavailable") {
      this.toast("Local speech model unavailable. Mixing without new word matches.");
    } else if (name === "progress" && data?.task === "append") {
      this.adding = data.left ?? 0;
      if (!this.adding) this.toast("Every queued song is in the set");
    } else if (name === "progress" && data?.task === "append_failed") {
      this.toast(`Could not add ${titleFromPath(data.path)}: ${data.error}`, "error");
    } else if (name === "progress" && data?.task === "deck") {
      // Only on the screen that started it, and never after its answer has come.
      if (this.deckJob) this.deckJob = { stage: data.stage, i: data.i ?? 0, n: data.n ?? 0, done: data.done ?? 0, total: data.total ?? 0, title: data.title ?? null, part: data.part ?? "songs" };
    } else if (name === "song_work" && data) {
      this.songWork = data;
    } else if (name === "notice" && data?.message) {
      this.prepNote = data.message;
      if (!this.preparing) this.toast(data.message, "error");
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
      if (data?.task === "learn" || data?.task === "analyze") this.hearSoon();
      this.progress = data.i !== undefined && data.n !== undefined && data.i >= data.n ? null : data;
    } else if (name === "stream_end") {
      this.playing = false;
    } else if (name === "remix") {
      void import("./remix.svelte").then((m) => m.remix.onEvent(data));
    } else if (name === "error" && /^(remix\.|deck\.|set\.plan$|library\.genres$|cache\.|set\.prepare$)/.test(data?.where ?? "")) {
      // The call itself failed too, and what made it shows the reason.
    } else if (name === "error") {
      this.toast(data?.message ?? "The AI engine hit an error", "error");
    } else if (name === "engine_exit" || name === "engine_error") {
      this.engineUp = false;
      this.engineError = data?.message ?? "The AI engine stopped";
      // An error while the setup screen is up ends the setup: show it there with a way out,
      // instead of leaving the screen on its last step.
      if (name === "engine_error" && this.engineSetup && this.engineSetup.stage !== "failed")
        this.engineSetup = { stage: "failed", line: this.engineError };
    }
  }

  async addFolder(path: string) {
    const now = outerFolders([...this.settings.folders, path]);
    if (now.join("|") !== this.settings.folders.join("|")) {
      this.settings.folders = now;
      this.save();
    }
    await this.rescan();
  }

  /** Downloads, newest first: one line per song, updated live by the engine (on the PC and on
   *  every phone). Only the screen that started a batch adds its songs to a playlist or the set. */
  fetches = $state<FetchItem[]>([]);
  private myBatches = new Map<string, { request: boolean; playlist: string | null; n: number }>();
  /** The Get songs window: open, and what it opened for. */
  /** The clip window: which transition of the set it is making a video of. */
  clip = $state<{ i: number; a: string; b: string } | null>(null);
  getSongs = $state<{ folder?: string; playlist?: string | null } | null>(null);

  /** Download songs (links or names, one per line). Each joins the library the moment it is
   *  there; with request on, each also goes into the running set after the next song. */
  async download(text: string, opts: { songs?: YtSong[]; request?: boolean; playlist?: string | null; folder?: string; sub?: string; batch?: string; strict?: boolean } = {}): Promise<string[]> {
    const batch = opts.batch ?? Math.random().toString(36).slice(2, 10);
    const queries = text.split("\n").filter((l) => l.trim());
    const n = queries.length + (opts.songs?.length ?? 0);
    this.myBatches.set(batch, { request: !!opts.request, playlist: opts.playlist ?? null, n });
    try {
      const { files, folder } = await engine.fetch(queries, opts.songs ?? [], opts.folder, opts.sub, batch, opts.strict);
      const inside = this.settings.folders.some((d) => within(folder, d));
      if (!inside && files.length) await this.addFolder(folder);
      else if (files.length) await this.rescan();   // the library list follows the disk, whatever the item events did
      const failed = this.fetches.filter((x) => x.batch === batch && x.status === "error").length;
      if (n > 3 && files.length) this.toast(`${files.length} of ${n} songs downloaded`);
      if (failed) this.toast(`${failed} song${failed === 1 ? "" : "s"} could not be downloaded. The list in Get songs says why.`, "error");
      return files;
    } catch (e) {
      this.toast(`Download failed: ${e instanceof Error ? e.message : e}`, "error");
      this.fetches = this.fetches.map((x) => x.batch === batch && !["done", "error", "cancelled"].includes(x.status) ? { ...x, status: "error", error: String(e) } : x);
      return [];
    }
  }

  /** Stop everything that is still waiting or downloading, or one song. */
  cancelFetch(x?: FetchItem) {
    const live = this.fetches.filter((f) => !["done", "error", "cancelled"].includes(f.status));
    const jobs = x ? [engine.fetchCancel(x.batch, x.i)] : [...new Set(live.map((f) => f.batch))].map((b) => engine.fetchCancel(b));
    Promise.all(jobs).catch((e) => this.toast(String(e), "error"));
  }

  /** Try the failed songs again, into the folder they were meant for. */
  retryFetches() {
    const bad = this.fetches.filter((x) => x.status === "error");
    this.fetches = this.fetches.filter((x) => x.status !== "error");
    // Songs that were meant for the same place go together: folder, playlist, and whether to play them next.
    const groups = new Map<string, FetchItem[]>();
    for (const x of bad) {
      const m = this.myBatches.get(x.batch), k = JSON.stringify([x.folder, m?.playlist ?? null, !!m?.request]);
      groups.set(k, [...(groups.get(k) ?? []), x]);
    }
    for (const f of groups.values()) {
      const m = this.myBatches.get(f[0].batch);
      void this.download(f.filter((x) => !x.song).map((x) => x.query).join("\n"),
        { songs: f.flatMap((x) => (x.song ? [x.song] : [])), folder: f[0].folder, playlist: m?.playlist, request: m?.request });
    }
  }

  /** A blocked song, taken from the SoundCloud match the user picked instead. */
  takeInstead(x: FetchItem, url: string) {
    this.fetches = this.fetches.filter((f) => f !== x);
    const mine = this.myBatches.get(x.batch);
    void this.download(url, { folder: x.folder, playlist: mine?.playlist, request: mine?.request });
  }

  clearFetches() {
    this.fetches = this.fetches.filter((x) => !["done", "error", "cancelled"].includes(x.status));
  }

  private onFetch(it: FetchItem) {
    const i = this.fetches.findIndex((x) => x.batch === it.batch && x.i === it.i);
    const was = i >= 0 ? this.fetches[i] : null;
    if (i >= 0) this.fetches[i] = it; else this.fetches = [it, ...this.fetches].slice(0, 2000);
    if (it.status !== "done" || was?.status === "done" || !it.files?.length) return;
    // In the library at once, analysed in the background.
    const have = new Set(this.tracks.map((t) => t.path));
    const fresh = [...new Set(it.files)].filter((p) => !have.has(p));
    if (fresh.length) {
      this.tracks = [...this.tracks, ...fresh.map((p) => ({ path: p, title: titleFromPath(p), added: Date.now() / 1000 }))];
      void this.analyze(fresh);
    }
    const mine = this.myBatches.get(it.batch);
    if (!mine) return;
    if (mine.playlist) this.addToPlaylist(mine.playlist, it.files);
    if (mine.request && this.timeline) {
      for (const p of it.files.slice(0, 1)) void this.request(p);
    } else if (mine.n <= 3) {
      this.toast(`Downloaded ${titleFromPath(it.files[0])}`);
    }
  }

  /** Songs fetched from YouTube: their folder joins the library if it is not inside one already,
   *  and the new files show up right away, before the rescan finishes. */
  async downloaded(folder: string, files: string[]) {
    const inside = this.settings.folders.some((d) => within(folder, d));
    const have = new Set(this.tracks.map((t) => t.path));
    this.tracks = [...this.tracks, ...[...new Set(files)].filter((p) => !have.has(p)).map((p) => ({ path: p, title: titleFromPath(p) }))];
    if (!inside) await this.addFolder(folder);
    else await this.rescan();
  }

  removeFolder(path: string) {
    this.settings.folders = this.settings.folders.filter((f) => f !== path);
    this.save();
    this.rescan();
  }

  private scans = 0;
  private scan: Promise<void> = Promise.resolve();
  /** Read the folders again. Several calls at once all wait for the newest look at the disk. */
  rescan(): Promise<void> {
    return (this.scan = this.readFolders());
  }
  private async readFolders() {
    const n = ++this.scans;
    this.scanning = true;
    this.lastScan = Date.now();
    try {
      const { files, added = {} } = await engine.scan(this.settings.folders);
      if (n !== this.scans) return this.scan;      // a newer look at the disk is on its way
      const known = new Map(this.tracks.map((t) => [t.path, t]));
      this.tracks = [...new Set(files)].map((p) => {
        const t = known.get(p) ?? { path: p, title: titleFromPath(p) };
        const a = added[p];
        return typeof a === "number" && t.added !== a ? { ...t, added: a } : t;
      });
      this.learn();
      this.hearSoon(500);
    } catch (e) {
      this.toast(`Could not read the library: ${e}`, "error");
    } finally {
      if (n === this.scans) this.scanning = false;
    }
  }

  async analyze(paths: string[]) {
    try {
      const { tracks } = await engine.analyze(paths);
      const byPath = new Map(tracks.map((t) => [t.path, t]));
      // A song that could not be analysed comes back without a title: it keeps the one it had. The
      // Library cannot draw a song without one, and then did not open at all.
      this.tracks = this.tracks.map((t) => {
        const n = byPath.get(t.path);
        return n ? { ...n, title: n.title || t.title, added: n.added ?? t.added } : t;
      });
      const bad = tracks.filter((t) => t.error);
      if (bad.length) this.toast(`${bad.length} song(s) could not be analysed`, "error");
    } catch (e) {
      this.toast(String(e), "error");
    }
  }

  /** Prep before the set: analyse, plan the order and the moves. */
  async prepare(journey?: EnergyPoint[]) {
    if (this.selected.length < 2) {
      this.toast("Pick at least two songs for the set", "error");
      return false;
    }
    this.preparing = true;
    this.prepNote = "";
    this.songWork = null;
    this.ready = [];
    this.playing = false;
    try {
      this.judged = {};   // the last set's scores belong to its own transition numbers
      const tl = await engine.plan(this.selected, journey ? "auto" : this.settings.mood, !this.settings.letAiOrder,
        this.genresFor(this.selected), this.settings.creativity, this.settings.vibeMix, journey);
      this.timeline = tl;
      const { pending = 0, skipped = [] } = tl as { pending?: number; skipped?: { title: string; error: string }[] };
      if (skipped.length) {
        this.toast(`Left out of the set: ${skipped.slice(0, 3).map((x) => x.title).join(", ")}${skipped.length > 3 ? ` and ${skipped.length - 3} more` : ""}. MyDJ could not read ${skipped.length === 1 ? "it" : "them"} (${skipped[0].error}).`, "error");
      }
      if (pending) {
        this.adding = pending;
        this.toast(`All ${tl.decks.length + pending} songs are queued. Transitions for the last ${pending} are planned while the first ones play.`);
      }
      this.learn();
      return true;
    } catch (e) {
      this.prepNote = e instanceof Error ? e.message : String(e);   // the setup window shows it and stays
      if (!this.setupOpen) this.toast(this.prepNote, "error");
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

  /** The song a double click in Up next asked for, while its audio is being made. */
  jumping = $state<string | null>(null);

  /** Go to a song of the set: into the coming mix for the next one, straight to where the song
   *  plays alone for a later one. The music goes on until the audio there is ready. */
  async jumpTo(path: string) {
    const spot = () => {
      const tl = this.timeline, now = this.nowDeck;
      const d = tl?.decks.find((d) => d.path === path && d.index > (now?.index ?? -1));
      if (!tl || !d) return null;
      const x = tl.transitions[d.index - 1];
      const t = !x ? d.start : d.index === (now?.index ?? 0) + 1 && x.start > this.t + 1 ? Math.max(0, x.start - 2) : x.end;
      return { index: d.index, t: Math.max(0, Math.min(t, tl.duration - 1)) };
    };
    let to = spot();
    if (!to || this.jumping === path) return;
    if (this.playing && !onPhone) {
      this.jumping = path;
      try {
        // The set can be planned anew meanwhile, which moves the song: then the new spot is prepared too.
        for (let tries = 0; tries < 3; tries++) {
          const { index, t } = to;
          await engine.prepareAt(index, t);
          if (this.jumping !== path) return;       // paused, or somewhere else by now
          const again = spot();
          if (!again) { this.jumping = null; return; }
          to = again;
          if (again.index === index && Math.abs(again.t - t) < 0.01) break;
        }
      } catch (e) {
        if (this.jumping !== path) return;
        this.jumping = null;
        this.toast(`Could not get that song ready: ${e instanceof Error ? e.message : e}`, "error");
        return;
      }
    }
    this.seek(to.t);
  }

  /** Jump the playhead (and the audio, when playing). */
  seek(t: number) {
    this.jumping = null;
    this.t = t;
    this.seekTo = t;
    this.seekUntil = performance.now() + 2500;
    if (this.playing) this.play(t);
  }

  async play(from = this.t) {
    if (!this.timeline) return;
    const mine = ++this.intent;
    this.playing = true;
    void import("./remix.svelte").then((m) => m.remix.yield());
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
    this.jumping = null;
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
    try {
      const r = await this.requestSong(path);
      this.toast(`${r.title} ${r.when}`);
    } catch (e) {
      this.toast(e instanceof Error ? e.message : String(e), "error");
    }
  }

  /** The deck's focus: "off", "vibe:sad|chill|groove|hype" or "genre:<name>". */
  focus = $state("off");

  /** Regroup what is still to come around a vibe or a genre. The playing song and the next one stay. */
  async setFocus(v: string) {
    if (!this.timeline) return;
    const prev = this.focus;
    const i = v.indexOf(":");
    const kind = (v === "off" ? "off" : v.slice(0, i)) as "vibe" | "genre" | "off";
    const value = v === "off" ? "" : v.slice(i + 1);
    this.focus = v;
    try {
      const tl = await engine.focus(kind, value);
      this.timeline = tl;
      this.learn();
      const f = tl.focus;
      if (kind === "off") this.toast("Focus off: the set keeps its order from here");
      else if (f && f.next === 0) this.toast(`No ${value} songs left in this set. Add some from the library.`);
      else if (f) this.toast(`${f.next} ${value} song${f.next === 1 ? "" : "s"} up next${f.later ? `, ${f.later} moved to the end` : ""}`);
    } catch (e) {
      this.focus = prev;
      this.toast(e instanceof Error ? e.message : String(e), "error");
    }
  }

  /** Put a song in the set right after the next one. Throws with a sentence a person can read. */
  private async requestSong(path: string): Promise<{ title: string; when: string; after: number }> {
    if (!this.timeline) throw new Error("Start a set first, then requests go in after the next song");
    const tl = await engine.request(path, this.genreOf(path));
    this.timeline = tl;
    this.learn();
    const n = tl.request?.after ?? 1;
    const when = n <= 0 ? "is playing now" : n === 1 ? "plays after this song"
      : n === 2 ? "plays after the next song" : `plays in ${n - 1} songs, so it is ready in time`;
    return { title: titleFromPath(path), when, after: n };
  }

  /** The song leading the mix at the playhead. */
  get nowDeck() {
    const tl = this.timeline;
    if (!tl || !tl.decks.length) return null;
    let cur = tl.decks[0];
    for (const d of tl.decks) if (d.start <= this.t) cur = d;
    return cur;
  }

  /** Next: drop in just before the next transition. Back: start of this song, or the one before. */
  skip(dir: 1 | -1): boolean {
    const tl = this.timeline;
    const d = this.nowDeck;
    if (!tl || !d) return false;
    if (dir > 0) {
      const x = tl.transitions.find((x) => x.start > this.t + 1);
      if (!x) return false;
      const current = tl.transitions.find((tr) => this.t >= tr.start && this.t <= tr.end);
      if (this.playing && current) {
        void engine.skipMove(current.a, current.move, [tl.decks[current.a].path, tl.decks[current.b].path]).catch(() => {});
      }
      this.seek(Math.max(0, x.start - 2));
      return true;
    }
    if (this.t - d.start > 6 || d.index === 0) this.seek(d.start);
    else this.seek(tl.decks[d.index - 1].start);
    return true;
  }

  // ---- songs that addons asked for. Only a video id comes in; the engine looks it up itself.
  private addonJobs: { id: string; addon: string; video: string; batch: string; status: "getting" | "preparing" | "ready" | "failed" | "stopped"; title: string; error: string; song: string | null }[] = [];

  /** A file as the library lists it, or null. */
  private inLibrary(file: string): string | null {
    const norm = (p: string) => p.replace(/\\/g, "/").toLowerCase().normalize("NFC");
    const name = (p: string) => norm(p).split("/").pop();
    const same = this.tracks.find((t) => t.path === file) ?? this.tracks.find((t) => norm(t.path) === norm(file));
    if (same) return same.path;
    const named = this.tracks.filter((t) => name(t.path) === name(file)).sort((a, b) => (b.added ?? 0) - (a.added ?? 0));
    return named[0]?.path ?? null;
  }

  private addonDownload(c: AddonCall, video: string) {
    const live = (s: string) => s === "getting" || s === "preparing";
    const same = this.addonJobs.find((j) => j.addon === c.addon && j.video === video && live(j.status));
    if (same) return same;
    if (this.addonJobs.filter((j) => j.addon === c.addon && live(j.status)).length >= 5) throw new Error("Five songs are on their way already. Wait for one of them");
    const batch = "a" + Math.random().toString(36).slice(2, 10);
    this.addonJobs = [{ id: batch, addon: c.addon, video, batch, status: "getting" as const, title: "", error: "", song: null }, ...this.addonJobs].slice(0, 100);
    const job = this.addonJobs[0];
    const run = async () => {
      const files = await this.download("", { songs: [{ id: video, title: "", channel: "" }], batch, strict: true });
      if (job.status === "stopped") return;
      const it = this.fetches.find((x) => x.batch === batch);
      job.title = it?.title || job.title;
      if (!files.length) throw new Error(it?.error || "The song could not be downloaded");
      job.status = "preparing";
      // The library can spell the path another way (a moved Music folder, other capitals), and a
      // request finds a song by the library's spelling: with the downloader's it was never placed.
      const path = this.inLibrary(files[0]);
      if (!path) throw new Error("The song was downloaded, but it is not in a library folder. Add the folder under Library");
      // Learned already or in the queue for it: this waits for the answer and costs nothing twice.
      const { tracks } = await engine.analyze([path], true).catch((e) => { throw new Error(`The song is in your library, but MyDJ could not learn it: ${plain(e)}`); });
      if (!tracks.length || tracks[0].error) throw new Error("The song is in your library, but MyDJ could not analyse it");
      if ((job.status as string) === "stopped") return;
      job.song = songId(path);
      job.status = "ready";
    };
    run().catch((e) => {
      if (job.status === "stopped") return;
      job.status = "failed";
      job.error = plain(e);
    });
    this.toast(`${c.name} is getting a song from YouTube`);
    return job;
  }

  private jobView(j: App["addonJobs"][number]) {
    const it = this.fetches.find((x) => x.batch === j.batch);
    return {
      job: j.id, video: j.video, status: j.status, title: j.title || it?.title || "", song: j.song, error: j.error || null,
      percent: j.status === "getting" ? Math.round(it?.percent ?? 0) : j.status === "failed" || j.status === "stopped" ? 0 : 100,
    };
  }

  // ---- addons. The Rust core has checked the addon's key and permission already.

  /** Songs in the library that match a spoken name, best first. */
  findSongs(query: string, limit = 5): { path: string; title: string }[] {
    return matchSongs(this.tracks.map((t) => ({ path: t.path, title: t.title, file: titleFromPath(t.path) })), query, limit);
  }

  /** An addon's set, built the way the AI setup builds one: mood, order, prep, then it starts by itself. */
  private async prepareFor(who: string, paths: string[], mood: Mood, aiOrder: boolean, play: boolean) {
    if (this.timeline) await this.resetDecks();
    this.setupOpen = false;
    this.settings.mood = mood;
    this.settings.letAiOrder = aiOrder;
    this.save();
    this.selected = paths;
    this.toast(`${who} is preparing a ${mood} set of ${paths.length} songs`);
    const ok = await this.prepare();
    if (!ok) return;
    this.aiMode = true;
    this.view = "deck";
    this.t = 0;
    if (!play) return;
    if (this.ready.includes(0)) this.play(0);
    else this.autoStart = true;
  }

  private async onAddon(c: AddonCall) {
    try {
      const data = await this.addonAction(c);
      await addons.reply(c.id, true, data);
    } catch (e) {
      await addons.reply(c.id, false, plain(e)).catch(() => {});
    }
  }

  private async addonAction(c: AddonCall): Promise<unknown> {
    const a = c.args ?? {};
    const str = (v: unknown, max = 300) => (typeof v === "string" ? v.trim().slice(0, max) : "");
    const tl = this.timeline;
    const now = this.nowDeck;
    switch (c.action) {
      case "status": {
        const songs = tl?.decks ?? [];
        return {
          set: !!tl,
          playing: this.playing,
          mood: this.settings.mood,
          volume: Math.round(this.settings.volume * 100) / 100,
          now: now ? {
            id: songId(now.path), title: now.title, bpm: Math.round(now.bpm), key: now.key ?? null,
            elapsed: Math.max(0, Math.round(this.t - now.start)),
            left: Math.max(0, Math.round(now.end - this.t)),
          } : null,
          upNext: now ? songs.slice(now.index + 1, now.index + 6).map((d) => d.title) : [],
          songsInSet: songs.length,
          // Every song still to come, in order, so an addon can tell a guest how many are left.
          queue: [...(now ? songs.slice(now.index + 1) : songs), ...(tl?.queue ?? [])].slice(0, 300).map((d) => ({ id: songId(d.path), title: d.title })),
          librarySize: this.tracks.length,
          preparing: this.preparing,
          progress: this.progress ? { task: this.progress.task, done: this.progress.i ?? null, of: this.progress.n ?? null, song: this.progress.title ?? null } : null,
          readyToPlay: this.ready.length,
          startsWhenReady: this.autoStart,
          stillAdding: this.adding,
        };
      }
      case "library": {
        const q = str(a.query, 120);
        const list = q
          ? matchSongs(this.tracks.map((t) => ({ path: t.path, title: t.title, file: titleFromPath(t.path) })), q, 200)
              .map((m) => this.tracks.find((t) => t.path === m.path)!)
          : this.tracks;
        const offset = Math.max(0, Math.floor(Number(a.offset) || 0));
        const limit = Math.min(200, Math.max(1, Math.floor(Number(a.limit) || 200)));
        return {
          total: list.length,
          offset,
          songs: list.slice(offset, offset + limit).map((t) => ({
            id: songId(t.path), title: t.title,
            bpm: t.bpm ? Math.round(t.bpm) : null, key: t.camelot ?? t.key ?? null,
            genre: this.genreOf(t.path) || null,
            minutes: t.duration ? Math.round(t.duration / 6) / 10 : null,
          })),
        };
      }
      case "prepare": {
        const MOODS: Mood[] = ["chill", "normal", "hype", "auto"];
        const mood = (str(a.mood, 10) || this.settings.mood) as Mood;
        if (!MOODS.includes(mood)) throw new Error("Mood is chill, normal, hype or auto");
        const wanted = Array.isArray(a.songs) ? a.songs.filter((x): x is string => typeof x === "string").slice(0, 200) : [];
        if (wanted.length < 2) throw new Error("Name at least two songs (ids from library, or titles)");
        if (this.preparing) throw new Error("A set is already being prepared: wait for it, then try again");
        if (this.timeline && a.replace !== true) {
          throw new Error(`A set is already on the decks${this.playing ? " and playing" : ""}. Send replace to swap it: the music stops`);
        }
        const byId = new Map(this.tracks.map((t) => [songId(t.path), t.path]));
        const paths: string[] = [];
        const unresolved: string[] = [];
        for (const w of wanted) {
          const p = byId.get(w.trim()) ?? this.findSongs(w, 1)[0]?.path;
          if (!p) unresolved.push(w);
          else if (!paths.includes(p)) paths.push(p);
        }
        if (paths.length < 2) throw new Error(`Fewer than two of those songs are in the library (not found: ${unresolved.slice(0, 5).join(", ")})`);
        const aiOrder = a.aiOrder !== false;
        const play = a.play === true;
        void this.prepareFor(c.name, paths, mood, aiOrder, play);
        return {
          accepted: true, songs: paths.length, unresolved, mood, aiOrder, play,
          note: "Preparing. Songs MyDJ has not heard before take about half a minute each. Check status for progress.",
        };
      }
      case "search": {
        const q = str(a.query, 120);
        if (!q) throw new Error("Say what to look for");
        // Ids, not paths: a file path would tell the addon the Windows user name and folders.
        return { results: this.findSongs(q, Math.min(Number(a.limit) || 5, 10)).map((f) => ({ id: songId(f.path), title: f.title })) };
      }
      case "request": {
        const q = str(a.query, 120), id = str(a.id, 16);
        if (!q && !id) throw new Error("Say which song");
        // An id from search or library names one exact song; words go to the best match.
        const exact = id && this.tracks.find((t) => songId(t.path) === id);
        if (id && !exact) throw new Error("That song is not in the library any more");
        const found = exact ? [{ path: exact.path, title: exact.title }] : this.findSongs(q, 3);
        if (!found.length) throw new Error(`No song matching "${q}" in the library`);
        const r = await this.requestSong(found[0].path);
        this.toast(`${c.name}: ${r.title} ${r.when}`);
        return { id: songId(found[0].path), title: r.title, when: r.when, after: r.after, others: found.slice(1).map((f) => f.title) };
      }
      case "find-online": {
        const q = str(a.query, 150), id = str(a.id, 20);
        if (!q && !id) throw new Error("Say which song");
        if (id && !/^[\w-]{11}$/.test(id)) throw new Error("That is not a YouTube video id");
        const { results } = await engine.findOnline(id ? "" : q, id, Math.min(8, Math.max(1, Math.floor(Number(a.limit) || 4))));
        const songs = this.tracks.map((t) => ({ path: t.path, title: t.title, file: titleFromPath(t.path), duration: t.duration }));
        return { results: results.map((r) => {
          const have = sameSong(songs, r);
          return { ...r, library: have ? { id: songId(have.path), title: have.title } : null };
        }) };
      }
      case "download": {
        const id = str(a.id, 20);
        if (!/^[\w-]{11}$/.test(id)) throw new Error("Give the id of one YouTube video");
        if (!this.settings.nonCommercial) throw new Error("Downloads are off. Turn on personal use under Settings first");
        return this.jobView(this.addonDownload(c, id));
      }
      case "downloads":
        return { downloads: this.addonJobs.filter((j) => j.addon === c.addon).map((j) => this.jobView(j)) };
      case "download-stop": {
        const j = this.addonJobs.find((j) => j.addon === c.addon && j.id === str(a.job, 20));
        if (!j) throw new Error("No such download");
        if (j.status === "getting" || j.status === "preparing") {
          if (j.status === "getting") await engine.fetchCancel(j.batch).catch(() => {});
          j.status = "stopped";
        }
        return this.jobView(j);
      }
      case "skip":
      case "back": {
        if (!tl) throw new Error("No set is loaded");
        const from = now?.title;
        if (!this.skip(c.action === "skip" ? 1 : -1)) throw new Error("This is the last song: there is nothing to skip to");
        this.toast(c.action === "skip" ? `${c.name} skipped ${from ?? "the song"}` : `${c.name} went back`);
        return { from, to: this.nowDeck?.title ?? null, playing: this.playing };
      }
      case "pause":
      case "resume": {
        if (!tl) throw new Error("No set is loaded");
        if ((c.action === "pause") === this.playing) await this.togglePause();
        this.toast(`${c.name} ${c.action === "pause" ? "paused" : "resumed"} the set`);
        return { playing: this.playing };
      }
      case "volume": {
        const v = Number(a.volume);
        if (!Number.isFinite(v)) throw new Error("Volume is a number from 0 to 1");
        await this.setVolume(Math.min(1, Math.max(0, v)));
        return { volume: this.settings.volume };
      }
      case "announce": {
        const text = str(a.text, 400);
        if (!text) throw new Error("Nothing to say");
        const said = await this.announcer.sayNow(text, c.name);
        this.toast(`${c.name}: "${text.length > 90 ? text.slice(0, 90) + "..." : text}"`);
        return { seconds: Math.round(said.seconds * 10) / 10, voice: said.voice, note: said.note || null };
      }
    }
    throw new Error("Unknown action");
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

  /** The equalizer: switched on or off, or new gains in dB (which also switches it on). */
  setEq(change: { on?: boolean; gains?: number[] }) {
    const eq = this.settings.eq;
    if (change.gains) eq.gains = change.gains.map((g) => Math.max(-EQ_MAX, Math.min(EQ_MAX, g)));
    eq.on = change.on ?? true;
    engine.eq(eq.on, $state.snapshot(eq.gains)).catch((e) => this.toast(String(e), "error"));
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

type Verdict = { score: number; grade: string; verdict: string; notes: string[] };

export const app = new App();
