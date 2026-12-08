// Thin typed layer over the Rust core: engine calls, playback, devices, and events.

import { invoke } from "@tauri-apps/api/core";
import { listen, type UnlistenFn } from "@tauri-apps/api/event";

export type Track = {
  path: string;
  title: string;
  duration?: number;
  bpm?: number;
  key?: string;
  camelot?: string;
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
  end: number;
  env: Env;
  loops: [number, number][];
  scratches: [number, number, string][];
  echo: number | null;
  bars: number[][];      // [start, end, energy, bass, tonal, vocal, rate] in set time; levels 0..1
  lines: number[][];     // vocal lines [start, end] in set time
  sections: [number, string, string][];
  bar_s: number;
  phase0: number;
};

export type TransitionPlan = {
  a: number;
  b: number;
  start: number;
  end: number;
  move: string;
  flavor: string;
  mood: string | null;
  switch?: [string, string] | null;
  drop?: number;
  why: string[];
};

export type Timeline = { duration: number; decks: DeckPlan[]; transitions: TransitionPlan[] };

export type Device = { id: string; name: string; default: boolean };

/** The first-launch engine setup on a new PC: copy, sync (downloading), done or failed. */
export type EngineSetup = { stage: "copy" | "sync" | "done" | "failed"; line: string };

export const ai = <T = unknown>(cmd: string, args: Record<string, unknown> = {}) => invoke<T>("ai_call", { cmd, args });

export const engine = {
  ping: () => ai<{ pong: boolean }>("ping"),
  openLogs: () => invoke<void>("open_logs"),
  setupStatus: () => invoke<EngineSetup | null>("engine_setup"),
  scan: (folders: string[]) => ai<{ files: string[] }>("library.scan", { folders }),
  analyze: (paths: string[]) => ai<{ tracks: Track[] }>("library.analyze", { paths }),
  plan: (paths: string[], mood: string, keepOrder: boolean, genres: Record<string, string> = {}) =>
    ai<Timeline>("set.plan", { paths, mood, keep_order: keepOrder, genres }),
  append: (paths: string[], genres: Record<string, string> = {}) => ai<{ queued: number }>("set.append", { paths, genres }),
  request: (path: string, genre = "") => ai<Timeline & { request?: { after: number } }>("set.request", { path, genre }),
  clear: () => ai<{ cleared: boolean }>("set.clear"),
  savedSets: () => ai<{ sets: { saved: string; mood: string; songs: { path: string; title: string }[] }[] }>("set.saved"),
  rate: (index: number, vote: 1 | 0 | -1) =>
    ai<{ move: string; standing: number; votes: { up: number; down: number } }>("move.rate", { index, vote }),
  fx: (o: { filter?: number; echo?: boolean; echoS?: number; rollS?: number; scratchBeat?: number; scratchStyle?: number; speed?: number }) =>
    invoke<void>("fx_set", { filter: o.filter, echo: o.echo, echoS: o.echoS, rollS: o.rollS, scratchBeat: o.scratchBeat, scratchStyle: o.scratchStyle, speed: o.speed }),
  fetch: (queries: string[], to?: string) => ai<{ files: string[]; folder: string }>("fetch", { queries, to }),
  playFrom: (t: number, scratch?: boolean) => invoke<void>("play_from", { t, scratch }),
  state: () => ai<{ timeline: Timeline | null; streaming: boolean; mood: string; ready: number[] }>("set.state"),
  playerState: () => invoke<{ playing: boolean; t: number }>("player_state"),
  ttsKeySet: (provider: string, key: string) => invoke<void>("tts_key_set", { provider, key }),
  ttsKeyHas: (provider: string) => invoke<boolean>("tts_key_has", { provider }),
  ttsKeyClear: (provider: string) => invoke<void>("tts_key_clear", { provider }),
  stop: () => invoke<void>("stop"),
  pause: (paused: boolean) => invoke<void>("pause", { paused }),
  volume: (volume: number) => invoke<void>("set_volume", { volume }),
  devices: () => invoke<Device[]>("audio_devices"),
  device: (id: string | null) => invoke<void>("audio_device", { id }),
};

export type AiEvent = { name: string; data: any };

export function onAi(cb: (e: AiEvent) => void): Promise<UnlistenFn> {
  return listen<AiEvent>("ai://event", (e) => cb(e.payload));
}

export function onPosition(cb: (t: number, underruns: number) => void): Promise<UnlistenFn> {
  return listen<{ t: number; underruns: number }>("player://position", (e) => cb(e.payload.t, e.payload.underruns));
}

export function onPlayerError(cb: (msg: string) => void): Promise<UnlistenFn> {
  return listen<string>("player://error", (e) => cb(e.payload));
}
