// Development only: run the UI in a plain browser with a real plan the engine produced, and a
// clock instead of audio. Never bundled into a release (imported behind import.meta.env.DEV).

import { mockIPC } from "@tauri-apps/api/mocks";
import { emit } from "@tauri-apps/api/event";
import bundled from "./demo.json";

// A plan made from your own library (tools/make_demo.py) wins over the bundled one. It holds your
// song paths, so it is git-ignored and never leaves this machine.
const local = Object.values(import.meta.glob("./demo.local.json", { eager: true, import: "default" }))[0] as
  (typeof bundled & { fine?: Record<string, number[][]> }) | undefined;
const demo = local ?? bundled;

let demoCache = 21.4 * 2 ** 30;

export function installDemo() {
  const saved = JSON.parse(localStorage.getItem("mydj.settings") ?? "{}");
  if (!saved.folders?.length) localStorage.setItem("mydj.settings", JSON.stringify({ ...saved, folders: ["C:/Music/New Year"] }));
  let t = 0, playing = false, timer: ReturnType<typeof setInterval> | undefined;
  const tl = demo.timeline;
  const tracks = demo.files.map((p: string) => {
    const d = tl.decks.find((x: { path: string }) => x.path === p);
    return { path: p, title: d?.title ?? p, bpm: d?.bpm, duration: d ? d.end - d.start : undefined };
  });
  const phoneDemo = new URLSearchParams(location.search).get("phone") === "demo";
  const speed = Number(new URLSearchParams(location.search).get("speed") ?? 1);

  mockIPC(async (cmd, args: any) => {
    if (cmd === "ai_call") {
      const c = args.cmd as string;
      if (c === "ping") return { pong: true, version: 1 };
      if (c === "library.scan") return { files: new URLSearchParams(location.search).has("twice") ? [...demo.files, demo.files[0]] : demo.files };
      if (c === "library.analyze") return new URLSearchParams(location.search).has("badsong")
        ? { tracks: (args.args.paths as string[]).map((path) => ({ path, error: "The disk is full" })) } : { tracks };
      if (c === "set.prepare") {
        await new Promise((r) => setTimeout(r, 2000));
        return { rendered: [args.args.index] };
      }
      if (c.startsWith("remix.")) return demoRemix(c, args.args, demo.files, (d) => emit("ai://event", { name: "remix", data: d }));
      if (c === "cache.size") return { bytes: demoCache, files: demoCache ? 6890 : 0, failed: 0, why: "" };
      if (c === "cache.clear") {
        await new Promise((r) => setTimeout(r, 1500));
        if (new URLSearchParams(location.search).has("slow")) throw "MyDJ is listening to a song. It pauses after this one: try again in a minute or two.";
        const bytes = demoCache; demoCache = 0;
        return { bytes, files: 6890, failed: 0, why: "" };
      }
      if (c === "library.genres") return { genres: Object.fromEntries((args.args.paths as string[]).map((p, i) => [p, ["Hip hop", "Pop folk", "Dance", "Pop"][i % 4]])) };
      // ?slow: a prep and a deck import that take their time, with everything the real engine sends.
      const slow = new URLSearchParams(location.search).get("slow");
      const tell = (name: string, data: object) => emit("ai://event", { name, data });
      const rest = (ms: number) => new Promise((r) => setTimeout(r, ms));
      if (c === "set.plan" && slow !== null) {
        const paths = args.args.paths as string[];
        if (slow === "low") { await tell("notice", { message: "Drive C: is almost full (0.9 GB left). MyDJ needs about 2.1 GB there for 19 new songs. Free at least 1.2 GB, or prep may slow down or stop." }); }
        for (let i = 0; i < paths.length; i++) {
          await tell("progress", { task: "analyze", i, n: paths.length, path: paths[i] });
          for (const [kind, n] of [["beats", 4], ["stems", 30]] as const) for (let k = 0; k < n; k++) {
            await tell("song_work", { path: paths[i], kind, stage: "run", i: k, n, device: slow === "low" ? "cpu" : "gpu" });
            await rest(150);
          }
          if (slow === "low" && i === 1) throw "This PC is low on memory (about 0.8 GB left, MyDJ needs about 4.0 GB). Close other programs and free at least 4.1 GB on drive C:, which Windows uses as extra memory, then prep again.";
        }
      }
      if (c === "deck.import") {
        const total = 9.1 * 2 ** 30, n = 97;
        for (let k = 0; k <= 60; k++) {
          const part = k < 40 ? "learned" : "songs", i = k < 40 ? 0 : Math.floor(((k - 40) / 20) * n);
          await tell("progress", { task: "deck", stage: "import", i, n, title: part === "songs" ? `Demo artist - Demo song ${i + 1}` : null, done: (total * k) / 60, total, part });
          await rest(150);
          if (slow === "low" && k === 30) throw "The disk filled up. Free some space on C: and import the deck again: it goes on where it stopped";
        }
        return { name: "New Year", folder: "C:/Music/New Year", mood: "normal", focus: "off", relearn: 0, songs: demo.files.slice(0, 5).map((p: string) => ({ path: p, title: p, genre: "" })) };
      }
      if (c === "set.plan" || c === "set.request") return tl;
      // The phone layout opens with the set already on the PC's decks.
      if (c === "set.state" && phoneDemo) return { timeline: tl, streaming: false, mood: "normal", ready: tl.decks.map((_: unknown, i: number) => i) };
      if (c === "clip.make") {
        const levels = new Uint8Array(900 * 24).map((_, k) => 90 + 120 * Math.abs(Math.sin(k * 0.37 + (k / 24) * 0.21)));
        let s = ""; for (const b of levels) s += String.fromCharCode(b);
        return { id: "demo", t0: 100, seconds: 30, fps: 30, drop: 118, frames: 900, levels: btoa(s), folder: "C:\\Users\\Demo\\Videos\\MyDJ",
          transition: { a: 0, b: 1, start: 108, end: 118, move: "blend" },
          decks: [0, 1].map((i) => ({ index: i, title: tracks[i]?.title ?? `Demo song ${i + 1}`, start: i * 108, end: 118 + i * 100, bpm: 124, bar_s: 1.935, phase0: 0, bars: [] })) };
      }
      if (c === "clip.write") return { size: args.args.at + atob(args.args.data).length };
      if (c === "clip.finish") return { file: "C:\\Users\\Demo\\Videos\\MyDJ\\Demo.mp4", size: 1 };
      if (c === "youtube.signin") {
        const browser = args.args.off ? "" : (args.args.browser ?? "");
        return { on: !!(browser || args.args.file), browser, file: args.args.file ?? "", missing: false, browsers: ["chrome", "firefox"] };
      }
      if (c === "soundcloud.search") {
        return { results: [{ url: "https://soundcloud.com/demo/one", title: `${args.args.query} (Demo upload)`, channel: "Demo artist", duration: 201 }] };
      }
      if (c === "youtube.list" || c === "youtube.search") {
        await new Promise((r) => setTimeout(r, 300));
        const songs = Array.from({ length: c === "youtube.list" ? 182 : 8 }, (_, i) => {
          const t = i < 3 ? (tracks[i]?.title ?? `Demo song ${i + 1}`) : `Demo artist ${1 + (i % 23)} - Demo song ${i + 1}`;
          return { id: `demo${String(i).padStart(7, "0")}`, title: t, name: t, channel: `Demo artist ${1 + (i % 23)}`, duration: 150 + ((i * 37) % 120), url: "", thumb: null };
        });
        return c === "youtube.list" ? { title: "Party 2026", by: "Demo", songs, hidden: 2, more: false } : { results: songs };
      }
      if (c === "fetch") {
        const { songs = [], batch } = args.args;
        songs.forEach((s: { title: string }, i: number) => void emit("ai://event", { name: "fetch", data: { batch, folder: "C:/Music", i, query: s.title, title: s.title, song: s, percent: i ? 0 : 42, files: [],
          status: i === 0 ? "downloading" : i === 2 || i === 3 ? "error" : "queued", blocked: i === 3,
          error: i === 2 ? "This video is unavailable. It may be removed or region-locked." : i === 3 ? "YouTube is blocking this download and asks to confirm you are not a bot." : "" } }));
        return new Promise(() => {});
      }
      if (c === "set.fine") {
        const fine: Record<string, number[][]> = {};
        for (const w of (args.args?.want ?? []) as { index: number; key: string }[]) {
          const d = (tl.decks as { path: string; wave_key?: string }[])[w.index];
          const rows = d && local?.fine?.[`${d.path}|${w.key}`];
          if (rows?.length) fine[String(w.index)] = rows;
        }
        return { fine };
      }
      if (c === "sfx.list") return { folder: "C:/Users/demo/AppData/Local/MyDJ/sounds", sounds: [
        ["Air horn", "horn"], ["Dub siren", "siren"], ["Sub drop boom", "boom"], ["Reverse cymbal", "sweep"],
        ["Crowd cheer", "crowd"], ["Laser", "laser"], ["Record scratch", "scratch"], ["Hey shout", "crowd"],
        ["Tape rewind", "rewind"], ["Noise riser", "sweep"], ["Air horn long", "horn"], ["Conga slap", "percussion"], ["Crowd yay", "crowd"],
        ["Explosion boom", "boom"], ["Finger snap", "percussion"], ["Group hey", "shout"], ["Hand clap", "percussion"], ["Live kick", "percussion"],
        ["Live snare", "percussion"], ["Rising siren", "siren"], ["Room applause", "crowd"], ["Stick swoosh", "sweep"], ["Vinyl stop", "scratch"],
        ["Whistle", "whistle"], ["Woo yeah shout", "shout"], ["Wood tambourine", "percussion"],
        ["MyDJ boom", "boom"], ["MyDJ horn", "horn"], ["MyDJ siren", "siren"]].map(([name, kind]) => ({ id: `${name}.mp3`, name, kind })) };
      // Saved decks: the demo plan with a silent sound file of the same length.
      if (c === "offline.make" || c === "offline.read") {
        const secs = Math.ceil(tl.duration), rate = 3000, wav = new Uint8Array(44 + secs * rate).fill(128);
        const v = new DataView(wav.buffer), tag = (o: number, s: string) => [...s].forEach((x, i) => (wav[o + i] = x.charCodeAt(0)));
        tag(0, "RIFF"); v.setUint32(4, 36 + secs * rate, true); tag(8, "WAVEfmt "); v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
        v.setUint32(24, rate, true); v.setUint32(28, rate, true); v.setUint16(32, 1, true); v.setUint16(34, 8, true); tag(36, "data"); v.setUint32(40, secs * rate, true);
        const files: Record<string, Uint8Array> = { mix: wav, plan: new TextEncoder().encode(JSON.stringify(tl)),
          bands: Uint8Array.from({ length: secs * 25 * 24 }, (_, i) => 40 + 150 * Math.exp(-((Math.floor(i / 24) % 12) / 4)) * (1 - (i % 24) / 30)) };
        if (c === "offline.make") {
          for (let i = 1; i <= 5; i++) { await new Promise((r) => setTimeout(r, 200)); void emit("ai://event", { name: "offline", data: { id: "d".repeat(32), stage: "mixing", done: i / 5 } }); }
          return { id: "d".repeat(32), name: args.args.name, duration: tl.duration, songs: tl.decks.length, made: Date.now() / 1000, fps: 25,
            sizes: Object.fromEntries(Object.entries(files).map(([k, f]) => [k, f.length])) };
        }
        const cut = files[args.args.part].subarray(args.args.offset, args.args.offset + 96 * 1024);
        return { data: btoa(Array.from(cut, (x) => String.fromCharCode(x)).join("")) };
      }
      if (c === "voice.list") {
        const v = (id: string, gender: string) => ({ id, locale: id.split("-").slice(0, -1).join("-"), gender, multilingual: id.includes("Multilingual"), styles: [] });
        return { source: "saved", voices: [
          v("en-US-AndrewNeural", "Male"), v("en-US-AndrewMultilingualNeural", "Male"), v("en-GB-SoniaNeural", "Female"),
          v("bg-BG-BorislavNeural", "Male"), v("bg-BG-KalinaNeural", "Female"), v("fr-FR-HenriNeural", "Male"),
          v("de-DE-KatjaNeural", "Female"), v("tr-TR-AhmetNeural", "Male"), v("sr-Latn-RS-NicholasNeural", "Male"),
          v("sr-RS-SophieNeural", "Female"), v("zh-CN-liaoning-XiaobeiNeural", "Female"), v("el-GR-NestorasNeural", "Male"),
        ] };
      }
    }
    // Voices are never spoken in the demo: it has no audio.
    if (cmd === "plugin:dialog|open") return "D:/New Year.mydjdeck";
    if (cmd === "voice_say") return { seconds: 2.4, voice: "demo", note: null };
    if (cmd === "voice_play") return 2.4;
    // The soundboard is silent in the demo, like the voices.
    if (cmd === "sfx_load") return (args.ids as string[]).length;
    if (cmd === "sfx_play") return 1.5;
    if (cmd === "sfx_folder") return;
    if (cmd === "voice_prepare") return { id: 1, seconds: 2.4, voice: "demo", note: null };
    if (cmd === "audio_devices") return [{ id: "demo", name: "Speakers (demo)", default: true }];
    // Made-up spectrum that follows the plan's own beat, so the visuals can be checked without audio.
    if (cmd === "player_bands") {
      const d = tl.decks.find((x: { start: number; end: number }) => x.start <= t && t < x.end) as { bar_s?: number; phase0?: number } | undefined;
      const step = (d?.bar_s ?? 2.3) / 4, ph = (((t - (d?.phase0 ?? 0)) / step) % 1 + 1) % 1;
      const kick = Math.exp(-ph * 5), hat = Math.exp(-((ph + 0.5) % 1) * 9);
      return Array.from({ length: 24 }, (_, i) => {
        const tilt = 1 - 0.65 * (i / 23);
        const v = 0.22 * tilt + 0.62 * kick * Math.max(0, 1 - i / 9) + 0.22 * tilt * (0.5 + 0.5 * Math.sin(t * (1.7 + i * 0.37) + i)) + (i > 15 ? 0.35 * hat : 0);
        return -66 + 54 * Math.min(1, Math.max(0, playing ? v : 0));
      });
    }
    if (cmd === "remix_play") {
      let at = args.t;
      playing = false;
      clearInterval(timer);
      timer = setInterval(() => { at += 0.033; emit("remix://position", at); }, 33);
      return;
    }
    if (cmd === "play_from") {
      t = args.t; playing = true;
      clearInterval(timer);
      timer = setInterval(() => { t += 0.033 * speed; emit("player://position", { t, underruns: 0 }); }, 33);
      return;
    }
    if (cmd === "player_state") return { playing, t };
    if (cmd === "stop") { playing = false; clearInterval(timer); return; }
    // A made-up voice helper, so the Addons page has something to show in the demo.
    if (cmd === "addons_state") return {
      folder: "C:/Users/demo/AppData/Roaming/MyDJ/addons", port: 47800, listen: "", allow: [], bound: ["127.0.0.1:47800"], errors: [],
      addons: [{ id: "voice-helper", name: "Voice helper", version: "1.2.0", description: "Ask for songs and skips by voice.", enabled: true, hasKey: true, program: false, page: false, running: false, badge: 0, permissions: ["deck.read", "deck.control", "library.request"] }],
      activity: [{ t: Date.now() / 1000 - 90, addon: "Voice helper", action: "deck.skip", ok: true }, { t: Date.now() / 1000 - 400, addon: "Voice helper", action: "library.request", ok: true }],
    };
    return null;
  }, { shouldMockEvents: true });
  void playing;
}

/** Remix in the demo: made-up pairs and a made-up waveform, with the real engine's steps. ?remix=fail shows an error. */
let demoRemixes: any[] = [];
let demoStop = false;
async function demoRemix(c: string, a: any, files: string[], tell: (d: object) => unknown) {
  const rest = (ms: number) => new Promise((r) => setTimeout(r, ms));
  const title = (p: string) => p.split(/[\\/]/).pop()!.replace(/\.[^.]+$/, "");
  if (c === "remix.list") return { remixes: demoRemixes };
  if (c === "remix.cancel") { demoStop = true; return {}; }
  if (c === "remix.drop") { demoRemixes = demoRemixes.filter((r) => r.id !== a.id); return {}; }
  if (c === "remix.save") { demoRemixes = demoRemixes.map((r) => (r.id === a.id ? { ...r, saved: a.file } : r)); return { file: a.file, folder: "" }; }
  demoStop = false;
  if (c === "remix.pairs") {
    const paths = a.paths as string[];
    for (let i = 0; i < Math.min(6, paths.length); i++) { if (demoStop) return { cancelled: true, pairs: [], skipped: [] }; await tell({ stage: "learn", i, n: paths.length, path: paths[i] }); await rest(250); }
    return { skipped: [], pairs: paths.slice(1, 9).map((p, i) => ({ voice: paths[i], beat: p, score: 96 - 5 * i, why: ["the same tempo", i % 2 ? "related keys" : "the same key"] })) };
  }
  for (let i = 1; i <= 20; i++) {
    if (demoStop) return { cancelled: true };
    await tell({ stage: "mix", done: i / 20 }); await rest(120);
    if (i === 8 && new URLSearchParams(location.search).get("remix") === "fail") throw "These two are too far apart in tempo (92 and 128 BPM). Try another pair.";
  }
  const voice = a.voice || a.a, beat = voice === a.a ? a.b : a.a;
  const shape: [string, number][] = a.length === "short" ? [["intro", 8], ["verse", 15], ["build", 8], ["hook", 30], ["outro", 8]]
    : [["intro", 15], ["verse", 30], ["build", 8], ["hook", 30], ["answer", 15], ["break", 15], ["hook", 30], ["outro", 15]];
  let at = 0;
  const parts = shape.map(([name, n]) => ({ name, start: at, end: (at += n) }));
  const LOUD: Record<string, number> = { intro: 45, verse: 62, build: 50, hook: 95, answer: 90, break: 48, outro: 50 };
  const peaks = Array.from({ length: 600 }, (_, i) => { const t = (i / 600) * at; return LOUD[parts.find((p) => t < p.end)!.name] * (0.72 + 0.28 * Math.abs(Math.sin(i * 1.7) * Math.cos(i * 0.37))); });
  const r = { id: Math.random().toString(16).slice(2), title: `${title(voice)} x ${title(beat)}`, made: Date.now() / 1000, duration: at + 4, voice, beat, voice_title: title(voice),
    beat_title: title(beat), score: 90, why: ["the same tempo"], length: a.length, variant: a.variant, saved: "", peaks, parts };
  demoRemixes = [r, ...demoRemixes].slice(0, 12);
  return r;
}
