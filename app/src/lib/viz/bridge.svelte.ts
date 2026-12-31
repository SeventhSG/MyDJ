// The visualizer in two places: inside the main window, and in a window of its own. The second
// window never starts the app (no announcer, no sounds, no phone link): it only listens for the
// clock the audio core already broadcasts, asks the speakers for band levels itself, and gets the
// plan from the main window.

import { emit, listen, type UnlistenFn } from "@tauri-apps/api/event";
import { invoke } from "@tauri-apps/api/core";
import { engine, onPosition } from "../engine";
import { app } from "../state.svelte";
import { onPhone, phone } from "../phone.svelte";
import { midnightNow } from "./midnight.svelte";
import { slim, type SlimTimeline, type VizSource } from "./signal";

/** Shared between the viewer and the controls: is the visuals view filling the whole window. */
export const vizUi = $state({ immersive: false });

/** The source for the visuals view in the main window: the live app state. */
export const appSource: VizSource = {
  now: () => Math.max(0, app.smoothNow() - (onPhone && phone.listening ? phone.lag : 0)),
  playing: () => app.playing,
  timeline: () => cachedSlim(),
  lite: () => app.lite,
  prefs: () => app.settings,
  midnight: midnightNow,
  bands: async () => {
    if (!onPhone || !phone.listening || !phone.lag) {
      delayed.length = 0;
      return engine.bands();
    }
    // The PC reports current levels before the phone's audio buffer drains.
    const sent = performance.now();
    const bands = await engine.bands();
    const now = performance.now();
    if (delayed.length && sent - delayed[delayed.length - 1].at > 500) delayed.length = 0;
    delayed.push({ at: (sent + now) / 2, bands });
    const target = now - phone.lag * 1000;
    while (delayed.length > 1 && (delayed[1].at <= target || delayed.length > 90)) delayed.shift();
    const age = target - delayed[0].at;
    return age < 0 || age > 400 ? [] : delayed[0].bands;
  },
};
const delayed: { at: number; bands: number[] }[] = [];

// Slimming a long plan costs a little, so do it once per plan, not once per frame.
let slimFor: unknown = null, slimmed: SlimTimeline | null = null;
function cachedSlim(): SlimTimeline | null {
  const tl = app.timeline;
  if (tl !== slimFor) { slimFor = tl; slimmed = slim(tl); }
  return slimmed;
}

let hostUp = false;
let popoutAsked = false;

/** Main window: answer the pop-out when it asks for the plan, and keep it current after that. */
export function startVizHost(): () => void {
  if (hostUp) return () => {};
  hostUp = true;
  let un: UnlistenFn | undefined;
  let stopped = false;
  const send = () => { void emit("viz://plan", cachedSlim()); };
  listen("viz://hello", () => { popoutAsked = true; send(); }).then((f) => { if (stopped) f(); else un = f; });
  const stopFx = $effect.root(() => {
    $effect(() => {
      void app.timeline;
      if (popoutAsked) send();
    });
  });
  return () => { stopped = true; hostUp = false; un?.(); stopFx(); };
}

/** Open the visuals window, or bring it forward when it is already open. */
export async function openVisualizer(): Promise<string | null> {
  try {
    await invoke("open_visualizer");
    return null;
  } catch (e) {
    return String(e);
  }
}

/** The pop-out window's own source: the clock from the audio core's events, the plan from the main window. */
export function popoutSource(): { source: VizSource; dispose: () => void } {
  let t = 0, at = 0, speed = 1, lastEvent = -Infinity;
  let plan: SlimTimeline | null = null;
  let answered = false;
  const subs: Promise<UnlistenFn>[] = [];
  // Outside the app (a plain browser) there are no events: the page then just shows its idle state.
  try {
    subs.push(onPosition((pt, _u, sp) => { t = pt; at = performance.now(); lastEvent = at; speed = sp; }));
    const ready = listen<SlimTimeline | null>("viz://plan", (e) => {
      plan = e.payload;
      answered = true;
    });
    subs.push(ready);
    // Install the listener before the main window can answer, even with no set loaded.
    void ready.then(() => emit("viz://hello")).catch(() => {});
  } catch { /* no event bridge here */ }
  // The main window may still be starting: ask again until a plan has arrived.
  const ask = setInterval(() => { if (!answered) void emit("viz://hello").catch(() => {}); }, 2000);
  // Settings are read when they change, not on every frame: the playlists in them can be long.
  let prefs = { lite: false, confetti: true, strobe: false };
  const readPrefs = () => {
    try {
      const s = JSON.parse(localStorage.getItem("mydj.settings") ?? "{}");
      prefs = { lite: s.visuals === "light", confetti: s.confetti !== false, strobe: s.strobe === true };
    } catch { /* keep the last ones */ }
  };
  const changed = (e: StorageEvent) => { if (e.key === "mydj.settings") readPrefs(); };
  readPrefs();
  window.addEventListener("storage", changed);
  const source: VizSource = {
    now: () => t + Math.min(0.5, (performance.now() - at) / 1000) * speed,
    // The audio core stops reporting while paused, so a gap in the reports means a pause.
    playing: () => performance.now() - lastEvent < 600,
    timeline: () => plan,
    lite: () => prefs.lite,
    prefs: () => prefs,
    midnight: midnightNow,
    bands: () => engine.bands(),
  };
  return { source, dispose: () => { window.removeEventListener("storage", changed); clearInterval(ask); subs.forEach((p) => p.then((f) => f()).catch(() => {})); } };
}
