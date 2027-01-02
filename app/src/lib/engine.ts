// Thin typed layer over the Rust core: engine calls, playback, devices, and events.

import { convertFileSrc, invoke } from "@tauri-apps/api/core";
import { listen, type UnlistenFn } from "@tauri-apps/api/event";

export type EnergyPoint = [position: number, energy: number];

export type YtSong = { id: string; title: string; channel: string };
export type YtList = { title: string; by: string; songs: (YtResult & { name: string })[]; hidden: number; more: boolean };
export type YtSignIn = { on: boolean; browser: string; file: string; missing: boolean; browsers: string[] };
export type ScResult = { url: string; title: string; channel: string; duration?: number | null };
export type YtResult = { id: string; title: string; channel: string; duration?: number | null; url: string; thumb?: string | null };

export type Track = {
  path: string;
  title: string;
  duration?: number;
  bpm?: number;
  key?: string;
  camelot?: string;
  added?: number;      // when the file arrived on this PC (Unix seconds)
  error?: string;
};

export type Env = Record<string, [number, number][]>;

export type DeckPlan = {
  index: number;
  path: string;
  title: string;
  bpm: number;
  duration?: number;
  key?: string;
  start: number;
  musical_key?: string;
  end: number;
  env: Env;
  loops: [start: number, end: number, passes?: number[], highpass?: [number, number][]][];
  scratches: [number, number, string][];
  remix?: [number, string, number, string][];   // the AI's remix moments: [hit time, kind, build start, build style]
  echo: number | null;
  bars: number[][];      // [start, end, energy, bass, tonal, vocal, rate] in set time; levels 0..1
  fine?: number[][];     // [set time, amplitude 0..1, low, mid, high share], about 43 a second; empty until measured
  wave_key?: string;
  lines: number[][];     // vocal lines [start, end] in set time
  sections: [number, string, string][];
  grid?: { beats: number[]; bars: number[] }; // detected beat and downbeat times mapped to the set
  bar_s: number;
  phase0: number;
  genre?: string;        // the user's tag, or the one MyDJ hears
  vibe?: string;         // sad, chill, groove or hype
};

export type TransitionPlan = {
  alternatives?: string[];
  a: number;
  b: number;
  start: number;
  end: number;
  move: string;
  flavor: string;
  mood: string | null;
  switch?: [string, string] | null;
  drop?: number;
  bass_swap?: number;
  key_relation?: string | null;
  key_shift_hint?: [semitones: number, resultingKey: string] | null;
  why: string[];
};

/** A song placed in the set whose moves are still being planned. */
export type QueuedSong = { path: string; title: string; bpm: number | null; key: string | null };
export type Timeline = { duration: number; decks: DeckPlan[]; transitions: TransitionPlan[]; queue?: QueuedSong[]; custom_energy?: boolean };

export type Device = { id: string; name: string; default: boolean };

/** The engine setup on a new PC. copy, sync and failed hold the app behind the setup screen.
 *  The rest report the downloads that go on behind the running app (see setup.rs). */
export type EngineSetup = {
  stage: "copy" | "sync" | "done" | "failed" | "models" | "gpu" | "waiting" | "paused";
  line: string;
};

/** An addon installed in the addons folder, as the Rust core reports it. */
export type AddonInfo = {
  id: string; name: string; version: string; description: string;
  permissions: string[]; enabled: boolean; hasKey: boolean;
  /** It brings a program and a page of its own; `running` and `badge` are the program's. */
  program: boolean; page: boolean; running: boolean; badge: number;
};
export type AddonsState = {
  folder: string; port: number; addons: AddonInfo[]; listen: string; allow: string[];
  bound: string[]; errors: string[]; activity: { t: number; addon: string; action: string; ok: boolean }[];
};
/** A call from an addon, for the UI to carry out and answer. */
export type AddonCall = { id: number; addon: string; name: string; action: string; args: Record<string, unknown> };

/** One transition, cut for a video: the sound levels per frame and what the picture needs. */
export type ClipData = {
  id: string; t0: number; seconds: number; fps: number; drop: number; frames: number; levels: string;
  decks: DeckPlan[]; transition: { a: number; b: number; start: number; end: number; move: string }; folder: string;
};

export const addons = {
  state: () => invoke<AddonsState>("addons_state"),
  enable: (id: string, on: boolean) => invoke<void>("addon_enable", { id, on }),
  key: (id: string, fresh = false) => invoke<string>("addon_key", { id, fresh }),
  network: (listen: string, allow: string[]) => invoke<void>("addons_network", { listen, allow }),
  reply: (id: number, ok: boolean, data: unknown) => invoke<void>("addon_reply", { id, ok, data }),
  /** From an addon's page to its own program. */
  send: (id: string, data: unknown) => invoke<void>("addon_page_send", { id, data }),
  pageUrl: (id: string) => convertFileSrc(id, "mydj-addon"),
};

/** From an addon's program to its own page. */
export function onAddonPage(cb: (id: string, data: unknown) => void): Promise<UnlistenFn> {
  return listen<{ id: string; data: unknown }>("addon://page", (e) => cb(e.payload.id, e.payload.data));
}

export function onAddonBadge(cb: (id: string, badge: number) => void): Promise<UnlistenFn> {
  return listen<{ id: string; badge: number }>("addon://badge", (e) => cb(e.payload.id, e.payload.badge));
}

export function onAddonCall(cb: (c: AddonCall) => void): Promise<UnlistenFn> {
  return listen<AddonCall>("addon://call", (e) => cb(e.payload));
}

export function onAddonsChanged(cb: () => void): Promise<UnlistenFn> {
  return listen("addons://changed", () => cb());
}

export const ai = <T = unknown>(cmd: string, args: Record<string, unknown> = {}) => invoke<T>("ai_call", { cmd, args });

/** Two songs that would make a good remix: whose voice, whose beat, and why. */
export interface RemixPair { voice: string; beat: string; score: number; why: string[] }
/** A finished remix waiting in MyDJ's folder. Peaks are 0 to 100. */
export interface RemixInfo {
  id: string; title: string; made: number; duration: number; voice: string; beat: string; voice_title: string; beat_title: string;
  score: number; why: string[]; length: "full" | "short"; variant: number; saved: string; peaks: number[];
  parts: { name: string; start: number; end: number }[];
}

/** Files MyDJ can make again: how much, and what could not be deleted. */
export interface CacheReport { bytes: number; files: number; failed: number; why: string }

export const engine = {
  ping: () => ai<{ pong: boolean }>("ping"),
  openLogs: () => invoke<void>("open_logs"),
  setupStatus: () => invoke<EngineSetup | null>("engine_setup"),
  setupRetry: () => invoke<boolean>("engine_setup_retry"),
  scan: (folders: string[]) => ai<{ files: string[]; added?: Record<string, number | null> }>("library.scan", { folders }),
  /** The genre MyDJ hears in songs it has learned, by path. Reads its cache only. */
  genres: (paths: string[]) => ai<{ genres: Record<string, string> }>("library.genres", { paths }),
  /** first: somebody waits for this one song, so it goes in front of background learning. */
  analyze: (paths: string[], first = false) => ai<{ tracks: Track[] }>("library.analyze", first ? { paths, first } : { paths }),
  plan: (paths: string[], mood: string, keepOrder: boolean, genres: Record<string, string> = {}, creativity = 50,
         vibeMix = false, journey?: EnergyPoint[]) =>
    ai<Timeline>("set.plan", { paths, mood, keep_order: keepOrder, genres, creativity, vibe_mix: vibeMix, journey }),
  chooseMove: (index: number, current: string, move: string, paths: string[]) =>
    ai("set.move", { index, current, move, paths }),
  skipMove: (index: number, move: string, paths: string[]) => ai("move.skip", { index, move, paths }),
  append: (paths: string[], genres: Record<string, string> = {}) => ai<{ queued: number }>("set.append", { paths, genres }),
  request: (path: string, genre = "") => ai<Timeline & { request?: { after: number } }>("set.request", { path, genre }),
  clear: () => ai<{ cleared: boolean }>("set.clear"),
  focus: (kind: "vibe" | "genre" | "off", value = "") =>
    ai<Timeline & { focus?: { kind: string; value: string; next: number; later: number } }>("set.focus", { kind, value }),
  updateFetch: (version: string) => ai<{ path: string; version: string; cached: boolean }>("update.fetch", { version }),
  updateInstall: (path: string) => invoke<void>("update_install", { path }),
  deckExport: (file: string, name: string, songs: { path: string; title?: string; genre?: string }[], mood: string, focus: string) =>
    ai<{ file: string; songs: number; learned: number; missing: string[]; bytes: number }>("deck.export", { file, name, songs, mood, focus }),
  deckImport: (file: string) =>
    ai<{ name: string; folder: string; mood: string; focus: string; songs: { path: string; title: string; genre: string }[]; relearn: number }>("deck.import", { file }),
  deckCancel: () => ai<{ cancelled: boolean }>("deck.cancel"),
  savedSets: () => ai<{ sets: { saved: string; mood: string; songs: { path: string; title: string }[] }[] }>("set.saved"),
  rate: (index: number, vote: 2 | 1 | 0 | -1) =>
    ai<{ move: string; standing: number; votes: { up: number; down: number; super: number } } & Noted>("move.rate", { index, vote }),
  // Dev builds only: a comment on one transition, and how many are noted towards a fine tune.
  note: (index: number, text: string) => ai<Noted>("move.note", { index, text }),
  noted: () => ai<Noted>("move.noted"),
  fx: (o: { filter?: number; echo?: boolean; echoS?: number; rollS?: number; scratchBeat?: number; scratchStyle?: number; scratchLen?: number; speed?: number; eq?: [number, number, number] }) =>
    invoke<void>("fx_set", { filter: o.filter, echo: o.echo, echoS: o.echoS, rollS: o.rollS, scratchBeat: o.scratchBeat, scratchStyle: o.scratchStyle, scratchLen: o.scratchLen, speed: o.speed, eq: o.eq }),
  searchYouTube: (query: string, n = 6) => ai<{ results: YtResult[] }>("youtube.search", { query, n }),
  listYouTube: (url: string) => ai<YtList>("youtube.list", { url }),
  /** For addons: the best matches for a typed song, or the one video with this id. */
  findOnline: (query: string, id: string, n: number) => ai<{ results: { id: string; title: string; channel: string; duration: number }[] }>("youtube.find", { query, id, n }),
  youTubeSignIn: (change: { browser?: string; file?: string; off?: boolean } = {}) => ai<YtSignIn>("youtube.signin", { ...change }),
  searchSoundCloud: (query: string) => ai<{ results: ScResult[] }>("soundcloud.search", { query }),
  fetch: (queries: string[], songs: YtSong[], to?: string, sub?: string, batch?: string, strict?: boolean) =>
    ai<{ files: string[]; folder: string }>("fetch", { queries, songs, to, sub, batch, strict }),
  fetchCancel: (batch: string, i?: number) => ai<unknown>("fetch.cancel", { batch, i }),
  playFrom: (t: number, scratch?: boolean) => invoke<void>("play_from", { t, scratch }),
  fine: (want: { index: number; key: string }[]) => ai<{ fine: Record<string, number[][]> }>("set.fine", { want }),
  remixPairs: (paths: string[], genres: Record<string, string>) =>
    ai<{ pairs: RemixPair[]; skipped: { path: string; why: string }[]; cancelled?: boolean }>("remix.pairs", { paths, genres }),
  remixMake: (a: string, b: string, voice: string, length: string, variant: number) =>
    ai<RemixInfo | { cancelled: true }>("remix.make", { a, b, voice, length, variant }),
  remixList: () => ai<{ remixes: RemixInfo[] }>("remix.list"),
  remixSave: (id: string, name: string, file: string) => ai<{ file: string; folder: string }>("remix.save", { id, name, file }),
  remixDrop: (id: string) => ai<unknown>("remix.drop", { id }),
  remixCancel: () => ai<unknown>("remix.cancel"),
  remixPlay: (id: string, t: number) => invoke<void>("remix_play", { id, t }),
  clipMake: (i: number, a: string, b: string) => ai<ClipData>("clip.make", { i, a, b }),
  clipWrite: (id: string, at: number, data: string) => ai<{ size: number }>("clip.write", { id, at, data }),
  clipFinish: (id: string, name: string, folder?: string) => ai<{ file: string; size: number }>("clip.finish", { id, name, folder }),
  clipDrop: (id: string) => ai<unknown>("clip.drop", { id }),
  state: () => ai<{ timeline: Timeline | null; streaming: boolean; mood: string; ready: number[] }>("set.state"),
  playerState: () => invoke<{ playing: boolean; t: number; speed?: number; targetSpeed?: number }>("player_state"),
  ttsKeySet: (provider: string, key: string) => invoke<void>("tts_key_set", { provider, key }),
  ttsKeyHas: (provider: string) => invoke<boolean>("tts_key_has", { provider }),
  ttsKeyClear: (provider: string) => invoke<void>("tts_key_clear", { provider }),
  stop: () => invoke<void>("stop"),
  pause: (paused: boolean) => invoke<void>("pause", { paused }),
  eq: (on: boolean, gains: number[]) => invoke<void>("eq_set", { on, gains }),
  volume: (volume: number) => invoke<void>("set_volume", { volume }),
  bands: () => invoke<number[]>("player_bands"),
  devices: () => invoke<Device[]>("audio_devices"),
  device: (id: string | null) => invoke<void>("audio_device", { id }),
  say: (text: string, opts: VoiceOpts) =>
    invoke<{ seconds: number; voice: string | null; note: string | null }>("voice_say", { text, opts }),
  /** Make an announcement ahead of its cue; play it with voicePlay(id). */
  voicePrepare: (text: string, opts: VoiceOpts) =>
    invoke<{ id: number; seconds: number; voice: string | null; note: string | null }>("voice_prepare", { text, opts }),
  voicePlay: (id: number) => invoke<number>("voice_play", { id }),
  voiceDrop: (id: number) => invoke<void>("voice_drop", { id }),
  voiceDuck: (level: number) => invoke<void>("voice_duck", { level }),
  /** The soundboard: every sound file in the sounds folder. */
  prepareAt: (index: number, t: number) => ai<{ rendered: number[] }>("set.prepare", { index, t }),
  cacheSize: () => ai<CacheReport>("cache.size"),
  cacheClear: () => ai<CacheReport>("cache.clear"),
  sounds: () => ai<{ sounds: Sound[]; folder: string }>("sfx.list"),
  soundsFolder: () => invoke<void>("sfx_folder"),
  soundsLoad: (ids: string[]) => invoke<number>("sfx_load", { ids }),
  /** Fire a sound `delay` seconds from now; returns how long it plays. */
  soundPlay: (id: string, delay = 0, gain = 1) => invoke<number>("sfx_play", { id, delay, gain }),
  /** Have a sound heard at a moment of this PC's clock (Date.now() milliseconds), however late the
   *  output is: its start, or with toEnd the point where it is over. */
  soundAt: (id: string, at: number, gain = 1, toEnd = false) => invoke<number>("sfx_play", { id, delay: 0, gain, at, toEnd }),
  voices: (refresh = false) => ai<{ voices: EdgeVoice[]; source: "online" | "saved" | "builtin" }>("voice.list", { refresh }),
};

/** The voice an announcement is spoken with (see voice.py for how a voice is picked). */
export type Sound = { id: string; name: string; kind: string };

export type VoiceOpts = {
  provider: string;
  voice: string;          // OpenAI-compatible providers
  endpoint: string;
  edgeVoice: string;      // Microsoft online voices: any language
  rate: number;           // percent, -50..50
  pitch: number;          // Hz, -50..50
};

export type EdgeVoice = { id: string; locale: string; gender: string; multilingual: boolean; styles: string[] };

export type AiEvent = { name: string; data: any };

export function onAi(cb: (e: AiEvent) => void): Promise<UnlistenFn> {
  return listen<AiEvent>("ai://event", (e) => cb(e.payload));
}

export function onPosition(cb: (t: number, underruns: number, speed: number, targetSpeed: number) => void): Promise<UnlistenFn> {
  return listen<{ t: number; underruns: number; speed?: number; targetSpeed?: number }>("player://position", ({ payload }) => {
    cb(payload.t, payload.underruns, payload.speed ?? 1, payload.targetSpeed ?? 1);
  });
}

export function onPlayerError(cb: (msg: string) => void): Promise<UnlistenFn> {
  return listen<string>("player://error", (e) => cb(e.payload));
}

export type Noted = { noted: number; super: number; train_at: number };

/** Phone mode (remote.rs): where a phone reaches this PC, its pairing key, and who is connected. */
export type RemoteInfo = {
  enabled: boolean; port: number; key: string; error: string | null;
  clients: { ip: string; listening: boolean; saver: boolean }[];
  listening: boolean; pcMuted: boolean; phones?: number;
};

export const remote = {
  state: () => invoke<RemoteInfo>("remote_state"),
  enable: (on: boolean) => invoke<RemoteInfo>("remote_enable", { on }),
  newKey: () => invoke<RemoteInfo>("remote_new_key"),
  pushSettings: (settings: unknown) => invoke<void>("remote_settings_push", { settings }),
  /** On a phone: the PC's settings as they are now. */
  settings: () => invoke<Record<string, unknown> | null>("remote_settings"),
  pcSpeakers: (on: boolean) => invoke<void>("remote_pc_speakers", { on }),
  pairCode: () => invoke<{ code: string; seconds: number }>("remote_pair_code"),
};

/** On the PC: a phone in Remote mode moved this PC's volume. */
export function onRemoteVolume(cb: (v: number) => void): Promise<UnlistenFn> {
  return listen<number>("remote://volume", (e) => cb(e.payload));
}

export function onRemoteChanged(cb: (s: { listening: boolean; pcMuted: boolean; phones?: number }) => void): Promise<UnlistenFn> {
  return listen<{ listening: boolean; pcMuted: boolean; phones?: number }>("remote://changed", (e) => cb(e.payload));
}
