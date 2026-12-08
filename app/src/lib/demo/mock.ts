// Development only: run the UI in a plain browser with a real plan the engine produced, and a
// clock instead of audio. Never bundled into a release (imported behind import.meta.env.DEV).

import { mockIPC } from "@tauri-apps/api/mocks";
import { emit } from "@tauri-apps/api/event";
import demo from "./demo.json";

export function installDemo() {
  const saved = JSON.parse(localStorage.getItem("mydj.settings") ?? "{}");
  if (!saved.folders?.length) localStorage.setItem("mydj.settings", JSON.stringify({ ...saved, folders: ["C:/Music/New Year"] }));
  let t = 0, playing = false, timer: ReturnType<typeof setInterval> | undefined;
  const tl = demo.timeline;
  const tracks = demo.files.map((p: string) => {
    const d = tl.decks.find((x: { path: string }) => x.path === p);
    return { path: p, title: d?.title ?? p, bpm: d?.bpm, duration: d ? d.end - d.start : undefined };
  });
  const speed = Number(new URLSearchParams(location.search).get("speed") ?? 1);

  mockIPC((cmd, args: any) => {
    if (cmd === "ai_call") {
      const c = args.cmd as string;
      if (c === "ping") return { pong: true, version: 1 };
      if (c === "library.scan") return { files: demo.files };
      if (c === "library.analyze") return { tracks };
      if (c === "set.plan" || c === "set.request") return tl;
      if (c === "fetch") return { files: [] };
    }
    if (cmd === "audio_devices") return [{ id: "demo", name: "Speakers (demo)", default: true }];
    if (cmd === "play_from") {
      t = args.t; playing = true;
      clearInterval(timer);
      timer = setInterval(() => { t += 0.033 * speed; emit("player://position", { t, underruns: 0 }); }, 33);
      return;
    }
    if (cmd === "stop") { playing = false; clearInterval(timer); return; }
    return null;
  }, { shouldMockEvents: true });
  void playing;
}
