// The phone's lock screen and headset buttons. The Android app shows what this reports, and
// sends every button press back as a "mydj-media" event. Also the live set as a PhonePlayer.

import { app } from "./state.svelte";
import { phone } from "./phone.svelte";
import { offline } from "./offline.svelte";
import { deckAt, type PhonePlayer } from "./phonePlayer";
import { appSource } from "./viz/bridge.svelte";

type Native = { nowPlaying?(json: string): void };
const ACTIONS = ["play", "pause", "next", "previous"];

/** The set on the PC. Its time is what is heard: here a moment behind the PC, there right now. */
export const livePlayer: PhonePlayer = {
  get timeline() { return app.timeline; },
  get t() { return Math.max(0, app.t - (phone.listening ? phone.lag : 0)); },
  get playing() { return app.playing; },
  get speed() { return app.outputSpeed; },
  toggle: () => void app.togglePause(),
  skip: (dir) => void app.skip(dir),
  seek: (t) => app.seek(t),
  source: appSource,
};

export function startPhoneMedia(): () => void {
  const native = (window as unknown as { MyDJApp?: Native }).MyDJApp;
  if (!native?.nowPlaying) return () => {};
  const player = () => (offline.current ? offline : livePlayer);

  const onAction = (e: Event) => {
    const a = (e as CustomEvent).detail;
    const p = player();
    if (!ACTIONS.includes(a) || !p.timeline) return;
    if (a === "next") p.skip(1);
    else if (a === "previous") p.skip(-1);
    else if ((a === "play") !== p.playing) p.toggle();
  };
  window.addEventListener("mydj-media", onAction);

  let sent = "", sentPos = 0, sentAt = 0;
  const report = () => {
    const p = player();
    const tl = p.timeline, d = deckAt(tl, p.t);
    const pos = d ? Math.max(0, p.t - d.start) : 0;
    const what = {
      title: d?.title ?? "MyDJ",
      subtitle: d && tl?.decks[d.index + 1] ? `Next: ${tl.decks[d.index + 1].title}` : offline.current ? "Saved on this phone" : "Playing from your PC",
      duration: d ? Math.max(0, d.end - d.start) : 0,
      playing: p.playing,
      speed: p.speed,
      canNext: !!tl?.transitions.some((x) => x.start > p.t + 1),
    };
    // Android moves the position by itself: tell it only about changes and jumps.
    const key = JSON.stringify(what);
    const expected = sentPos + (what.playing ? ((performance.now() - sentAt) / 1000) * what.speed : 0);
    if (key === sent && Math.abs(expected - pos) < 2) return;
    sent = key; sentPos = pos; sentAt = performance.now();
    native.nowPlaying!(JSON.stringify({ ...what, position: pos }));
  };
  const stop = $effect.root(() => {
    $effect(() => { if (phone.listening || offline.current) report(); });
  });
  return () => { stop(); window.removeEventListener("mydj-media", onAction); };
}
