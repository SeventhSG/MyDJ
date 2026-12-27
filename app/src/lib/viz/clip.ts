// Transition clips: the picture of a short video around one switch. Every frame is drawn from the
// clip's own sound levels and beat grid, never from the clock on the wall, so a slow PC makes the
// same video as a fast one. The background is the visualizer's; the lights, the equalizer, the
// two songs and the MyDJ mark go on top.

import { SCENES } from "./shaders";
import { Renderer } from "./renderer";
import { Signal, slim, type Frame, type SlimTimeline } from "./signal";
import type { ClipData, Timeline } from "../engine";

export type Shape = "tall" | "wide";
export type Equalizer = "auto" | "bars" | "ring" | "wave" | "dots";
export const EQUALIZERS: { id: Equalizer; name: string }[] = [
  { id: "auto", name: "Automatic" }, { id: "bars", name: "Bars" }, { id: "ring", name: "Ring" },
  { id: "wave", name: "Wave" }, { id: "dots", name: "Dots" },
];
export const SIZE: Record<Shape, [number, number]> = { tall: [1080, 1920], wide: [1920, 1080] };

const REPO = "github.com/SeventhSG/MyDJ";
const INK = "#f2f0eb", DARK = "#0b0c0d", ORANGE = "#ff6a2b";
const FONT = '"Sora Variable", system-ui, sans-serif';
const MARK = "M170.27 30.79A106 106 0 1 0 191.05 42.79L162.39 92.43L141.61 80.43ZM128 110a18 18 0 1 0 0 36a18 18 0 1 0 0 -36z";
// The GitHub mark, from the Phosphor icon set the app uses.
const GITHUB = "M216,104v8a56.06,56.06,0,0,1-48.44,55.47A39.8,39.8,0,0,1,176,192v40a8,8,0,0,1-8,8H104a8,8,0,0,1-8-8V216H72a40,40,0,0,1-40-40A24,24,0,0,0,8,152a8,8,0,0,1,0-16,40,40,0,0,1,40,40,24,24,0,0,0,24,24H96v-8a39.8,39.8,0,0,1,8.44-24.53A56.06,56.06,0,0,1,56,112v-8a58.14,58.14,0,0,1,7.69-28.32A59.78,59.78,0,0,1,69.07,28,8,8,0,0,1,76,24a59.75,59.75,0,0,1,48,24h24a59.75,59.75,0,0,1,48-24,8,8,0,0,1,6.93,4,59.74,59.74,0,0,1,5.37,47.68A58,58,0,0,1,216,104Z";

const clamp = (x: number, a = 0, b = 1) => Math.min(b, Math.max(a, x));
const mix = (a: number, b: number, p: number) => a + (b - a) * p;
const out3 = (p: number) => 1 - (1 - clamp(p)) ** 3;
const css = (c: number[], a = 1) => `rgba(${c.map((v) => Math.round(clamp(v) * 255)).join(",")},${a})`;
const rnd = (n: number) => { const x = Math.sin(n * 127.1 + 11.7) * 43758.5453; return x - Math.floor(x); };

/** "Artist - Song (Official Video)" as two clean lines. */
export function credit(title: string): { artist: string; song: string } {
  let t = title.replace(/\s*[|｜].*$/, "")
    .replace(/\s*[([][^)\]]*\b(official|video|audio|lyrics?|visuali[sz]er|clip|4k|hd|hq|m\/?v|remaster(ed)?|feat\.?|ft\.?|with)\b[^)\]]*[)\]]?/gi, "")
    .replace(/^\d{1,3}\s*[-.]\s+/, "").replace(/\s{2,}/g, " ").trim();
  if (!t) t = title.trim();
  const i = t.indexOf(" - ");
  return i > 0 ? { artist: t.slice(0, i).trim(), song: t.slice(i + 3).trim() } : { artist: "", song: t };
}

export const clipName = (d: ClipData) => d.decks.map((x) => credit(x.title).song).join(" into ");

export class ClipPainter {
  readonly frames: number;
  /** The frame the switch lands on. */
  readonly switchFrame: number;
  private gl = document.createElement("canvas");
  private renderer: Renderer;
  private signal: Signal;
  private g: CanvasRenderingContext2D;
  private raw: Uint8Array;
  private at = 0;
  private quiet = new Float32Array(24);          // each band's own quiet and loud level in this clip
  private loud = new Float32Array(24);
  private bars = new Float32Array(24);
  private last = -1;
  private scenes: [number, number];
  private W: number; private H: number;
  private names: { artist: string; lines: string[]; size: number; height: number }[] = [];
  private mark = new Path2D(MARK);
  private hub = new Path2D(GITHUB);
  private tl: SlimTimeline;

  constructor(private canvas: HTMLCanvasElement, private data: ClipData, private shape: Shape, private eq: Equalizer, private scale = 1) {
    const [W, H] = SIZE[shape];
    this.W = W; this.H = H;
    canvas.width = this.gl.width = Math.round(W * scale / 2) * 2;
    canvas.height = this.gl.height = Math.round(H * scale / 2) * 2;
    this.g = canvas.getContext("2d", { alpha: false })!;
    this.raw = Uint8Array.from(atob(data.levels), (c) => c.charCodeAt(0));
    this.frames = data.frames;
    for (let b = 0; b < 24; b++) {
      const all = Array.from({ length: data.frames }, (_, n) => this.level(n, b)).sort((x, y) => x - y);
      this.quiet[b] = all[Math.floor(all.length * 0.12)];
      this.loud[b] = Math.max(this.quiet[b] + 14, all[Math.floor(all.length * 0.985)]);
    }
    this.switchFrame = Math.round((data.drop - data.t0) * data.fps);
    this.tl = slim({ duration: 0, decks: data.decks, transitions: [data.transition] } as unknown as Timeline)!;
    this.renderer = new Renderer(this.gl);
    if (this.renderer.failed) throw new Error(this.renderer.failed);
    this.signal = new Signal({
      timeline: () => this.tl, now: () => data.t0 + this.at / data.fps, playing: () => true, lite: () => false,
      bands: async () => Array.from({ length: 24 }, (_, b) => this.level(this.at, b)),
    }, false);
    // Two backgrounds that differ, so the switch shows in the whole picture.
    const ids = ["silk", "orbit", "aurora"], n = [...data.decks[0].title].reduce((s, c) => s + c.charCodeAt(0), 0) % 3;
    const find = (id: string) => Math.max(0, SCENES.findIndex((s) => s.id === id));
    this.scenes = [find(ids[n]), find(ids[(n + 1) % 3])];
    this.names = data.decks.map((d) => this.fit(credit(d.title)));
  }

  private level(frame: number, band: number) {
    const f = clamp(Math.round(frame), 0, this.frames - 1);
    return this.raw[f * 24 + band] / 255 * 90 - 90;
  }

  /** The largest size at which the song fits on two lines. */
  private fit(c: { artist: string; song: string }) {
    const g = this.g, room = this.shape === "tall" ? 920 : 860;
    g.save();
    let size = 0, lines: string[] = [];
    for (size of [112, 96, 82, 70, 60]) {
      g.font = `700 ${size}px ${FONT}`;
      lines = [""];
      for (const w of c.song.split(" ")) {
        const l = lines.at(-1)!, t = l ? `${l} ${w}` : w;
        if (!l || g.measureText(t).width <= room) lines[lines.length - 1] = t; else lines.push(w);
      }
      if (lines.length <= 2 && lines.every((l) => g.measureText(l).width <= room)) break;
    }
    lines = lines.slice(0, 2).map((l, i, a) => {
      const cut = i === a.length - 1 && a.join(" ").length < c.song.length;
      let s = l;
      while (s.length > 1 && g.measureText(s + (cut || s !== l ? "..." : "")).width > room) s = s.slice(0, -1);
      return cut || s !== l ? `${s.trimEnd()}...` : s;
    });
    let artist = c.artist;
    g.font = `500 44px ${FONT}`;
    while (artist.length > 1 && g.measureText(artist).width > room) artist = `${artist.slice(0, -5).trimEnd()}...`;
    g.restore();
    return { artist, lines, size, height: lines.length * size * 1.08 + (artist ? 62 : 0) };
  }

  /** Draw frame n. Frames must come in order; a preview may skip some. */
  async draw(n: number) {
    if (this.last < 0) for (let k = -36; k < 0; k++) await this.step(k, 1);      // settle before the first frame
    const from = this.last < 0 ? n : this.last + 1;
    // Never let one step cover more than three frames: the beat would be lost.
    for (let k = Math.max(from, n - 3); k < n; k++) await this.step(k, 1);
    this.paint(await this.step(n, 1), n);
    this.last = n;
  }

  private async step(n: number, frames: number): Promise<Frame> {
    this.at = n;
    const f = this.signal.step(frames / this.data.fps, 1e6 + n * 1000 / this.data.fps);
    for (let i = 0; i < 6; i++) await null;                   // the levels arrive as a promise
    for (let b = 0; b < 24; b++) {
      const v = clamp((this.level(n, b) - this.quiet[b]) / (this.loud[b] - this.quiet[b]));
      this.bars[b] += (v - this.bars[b]) * (v > this.bars[b] ? 0.72 : 0.26);
    }
    this.renderer.sceneIndex = this.scenes[n < this.switchFrame ? 0 : 1];
    this.renderer.draw(f, frames / this.data.fps, false);
    if (this.renderer.failed) throw new Error(this.renderer.failed);
    return f;
  }

  private paint(f: Frame, n: number) {
    const { g, W, H } = this, tall = this.shape === "tall";
    const s = (n - this.switchFrame) / this.data.fps;         // seconds from the switch
    const bar = clamp(this.data.decks[0].bar_s || 2, 1, 4);
    const build = s < 0 ? clamp(1 + s / bar) ** 2 : 0;          // the bar before: the room goes dark
    const hit = s >= 0 ? Math.exp(-s * 4.5) : 0;                // the switch: one flash, no strobing
    const party = s >= 0 ? 0.55 + 0.45 * Math.exp(-s / 5) : 0.3 * (1 - build);
    const look = f.look;
    g.setTransform(this.canvas.width / W, 0, 0, this.canvas.height / H, 0, 0);
    g.globalAlpha = 1; g.globalCompositeOperation = "source-over";
    const z = 1.02 + 0.07 * hit - 0.02 * build;
    g.fillStyle = DARK; g.fillRect(0, 0, W, H);
    g.drawImage(this.gl, (W - W * z) / 2, (H - H * z) / 2, W * z, H * z);
    g.fillStyle = `rgba(8,9,10,${0.28 + 0.6 * build})`; g.fillRect(0, 0, W, H);

    this.lights(f, party, hit);

    const cx = tall ? W / 2 : 1390, cy = tall ? 745 : 560, R = tall ? 300 : 270;
    const shake = hit * 12;
    g.save();
    g.translate(cx + shake * Math.sin(n * 2.1), cy + shake * Math.cos(n * 2.7));
    const change = this.eq === "auto" ? out3(s / 0.35) : 1;
    const kinds: Equalizer[] = ["bars", "ring", "wave", "dots"];
    const kind = this.eq !== "auto" ? this.eq : s < 0 ? "bars" : "ring";
    const pump = 1 + 0.05 * f.beat + 0.16 * hit - 0.12 * build;
    g.scale(pump * mix(0.6, 1, s < 0 ? 1 : change), pump * mix(0.6, 1, s < 0 ? 1 : change));
    g.globalAlpha = 1 - 0.65 * build;
    if (kinds.includes(kind)) this.equalizer(kind, f, R, tall ? 460 : 420);
    g.restore();

    if (s >= 0 && s < 2.4) this.burst(cx, cy, R, s, look.c3, look.c5);
    if (hit > 0.02) { g.globalAlpha = 0.8 * Math.exp(-Math.max(0, s) * 9); g.fillStyle = css(look.c3.map((v) => 0.7 + 0.3 * v)); g.fillRect(0, 0, W, H); g.globalAlpha = 1; }

    this.titles(out3(s / 0.5), hit, look.c3, clamp((this.data.t0 + n / this.data.fps - this.data.transition.start) / 0.6));
    this.brand();
  }

  /** Stage lights from above: they sweep slowly, breathe with the beat and open up at the switch. */
  private lights(f: Frame, power: number, hit: number) {
    const { g, W, H } = this, N = this.shape === "tall" ? 5 : 7;
    const colours = [f.look.c1, f.look.c3, f.look.c5];
    g.save();
    g.globalCompositeOperation = "lighter";
    for (let i = 0; i < N; i++) {
      const x = W * (i + 0.5) / N, side = (i + 0.5) / N - 0.5;
      const a = -side * 0.5 + Math.sin(f.clock * 0.9 + i * 1.9) * 0.34 + side * 1.1 * hit;
      const on = 0.35 + 0.65 * ((f.beatN + i) % 2 ? f.beat : 1 - 0.6 * f.beat);
      const alpha = clamp(power * on * 0.42 + hit * 0.3);
      const L = H * 1.05, wide = L * (0.075 + 0.05 * hit);
      g.save();
      g.translate(x, -30); g.rotate(a);
      const c = colours[i % 3], gr = g.createLinearGradient(0, 0, 0, L);
      gr.addColorStop(0, css(c, alpha)); gr.addColorStop(0.45, css(c, alpha * 0.32)); gr.addColorStop(1, css(c, 0));
      g.fillStyle = gr;
      for (const k of [1, 0.45]) {                              // a soft edge around a bright core
        g.beginPath(); g.moveTo(-7 * k, 0); g.lineTo(7 * k, 0); g.lineTo(wide * k, L); g.lineTo(-wide * k, L); g.fill();
      }
      g.restore();
    }
    g.restore();
  }

  private equalizer(kind: Equalizer, f: Frame, R: number, half: number) {
    const g = this.g, L = f.look;
    // Neighbouring bands share a little, so the shape reads as one line.
    const v = (p: number) => { const x = clamp(p) * 23, i = Math.floor(x), a = this.bars[i], b = this.bars[Math.min(23, i + 1)]; return clamp(mix(a, b, x - i)) ** 1.25; };
    const col = (p: number, a = 1) => css(L.c3.map((c, i) => mix(mix(c, L.c1[i], p), 1, 0.12)), a);
    if (kind === "bars") {
      const N = 21, step = (half * 2) / N, w = step * 0.62;
      for (let i = 0; i < N; i++) {
        const p = Math.abs(i - (N - 1) / 2) / ((N - 1) / 2), h = Math.max(w, v(p * 0.92) * R * 2.3);
        g.fillStyle = col(p);
        g.beginPath(); g.roundRect(-half + step * i + (step - w) / 2, -h / 2, w, h, w / 2); g.fill();
      }
    } else if (kind === "ring") {
      const N = 96, r = R * 0.78;
      g.lineCap = "round"; g.lineWidth = (2 * Math.PI * r) / N * 0.56;
      for (let i = 0; i < N; i++) {
        const p = Math.abs(i - N / 2) / (N / 2), a = (i / N) * Math.PI * 2 + Math.PI / 2 + Math.PI, h = 5 + v(1 - p) * R * 0.72;
        g.strokeStyle = col(1 - p);
        g.beginPath(); g.moveTo(Math.cos(a) * r, Math.sin(a) * r); g.lineTo(Math.cos(a) * (r + h), Math.sin(a) * (r + h)); g.stroke();
      }
      this.record(r - 26, f, L.c3);
    } else if (kind === "wave") {
      for (const [k, alpha] of [[1, 1], [0.66, 0.5], [0.36, 0.28]] as const) {
        g.beginPath();
        for (const dir of [-1, 1]) for (let i = 0; i <= 80; i++) {
          const q = dir < 0 ? i / 80 : 1 - i / 80, p = Math.abs(q - 0.5) * 2;
          const y = dir * v(p) * (1 - p ** 3) * R * 1.1 * k * (1 + 0.16 * Math.sin(q * 22 + f.clock * 5));
          const x = -half * 1.08 + q * half * 2.16;
          if (i === 0 && dir < 0) g.moveTo(x, y); else g.lineTo(x, y);
        }
        g.closePath();
        g.fillStyle = col(1 - k, 0.16 * alpha + 0.06); g.fill();
        g.lineWidth = 7 * k + 1; g.lineJoin = "round"; g.strokeStyle = col(1 - k, alpha); g.stroke();
      }
    } else {
      const N = 15, rows = 13, d = (half * 2) / N;
      for (let i = 0; i < N; i++) {
        const p = Math.abs(i - (N - 1) / 2) / ((N - 1) / 2), top = v(p * 0.92) * rows;
        for (let k = 0; k < rows; k++) {
          const lit = clamp(top - Math.abs(k - (rows - 1) / 2) * 2);
          g.fillStyle = lit > 0 ? col(p, 0.25 + 0.75 * lit) : css([1, 1, 1], 0.09);
          g.beginPath(); g.arc(-half + d * (i + 0.5), (k - (rows - 1) / 2) * d, d * (0.2 + 0.13 * lit), 0, 7); g.fill();
        }
      }
    }
  }

  /** The record in the middle of the ring, with the MyDJ mark as its label. */
  private record(r: number, f: Frame, c: number[]) {
    const g = this.g;
    g.fillStyle = "#101113"; g.beginPath(); g.arc(0, 0, r, 0, 7); g.fill();
    g.lineWidth = 1.5;
    for (let q = 0.5; q < 0.98; q += 0.055) { g.strokeStyle = "rgba(255,255,255,0.055)"; g.beginPath(); g.arc(0, 0, r * q, 0, 7); g.stroke(); }
    // Two glints turn with the record at 33 rpm.
    const a = (this.at / this.data.fps) * 3.49;
    const shine = g.createConicGradient(a, 0, 0), top = 0.2 + 0.14 * f.beat;
    for (const o of [0, 0.5]) { shine.addColorStop(o, css(c, 0)); shine.addColorStop(o + 0.09, css(c, top)); shine.addColorStop(o + 0.18, css(c, 0)); }
    g.fillStyle = shine; g.beginPath(); g.arc(0, 0, r * 0.98, 0, 7); g.fill();
    const k = (r * 0.92) / 256;
    g.save(); g.scale(k, k); g.translate(-128, -128); g.fillStyle = ORANGE; g.fill(this.mark, "evenodd"); g.restore();
  }

  private burst(cx: number, cy: number, R: number, s: number, a: number[], b: number[]) {
    const g = this.g;
    g.save();
    g.translate(cx, cy);
    g.globalCompositeOperation = "lighter";
    for (const [d, w] of [[0, 14], [0.12, 6]]) {
      const p = clamp((s - d) / 0.9);
      if (p <= 0 || p >= 1) continue;
      g.strokeStyle = css(a, 0.8 * (1 - p) ** 1.5); g.lineWidth = w * (1 - p) + 1;
      g.beginPath(); g.arc(0, 0, R + out3(p) * 900, 0, 7); g.stroke();
    }
    for (let i = 0; i < 90; i++) {
      const life = 0.9 + rnd(i) * 1.4, p = s / life;
      if (p >= 1) continue;
      const ang = rnd(i + 200) * Math.PI * 2, far = (260 + rnd(i + 400) * 760) * out3(p);
      const x = Math.cos(ang) * (R * 0.6 + far), y = Math.sin(ang) * (R * 0.6 + far) + 260 * p * p;
      g.fillStyle = css(i % 2 ? a : b, 1 - p);
      g.beginPath(); g.arc(x, y, (3 + rnd(i + 600) * 6) * (1 - p * 0.6), 0, 7); g.fill();
    }
    g.restore();
  }

  /** Both songs, always readable: the one you hear is large, and they trade places at the switch. */
  private titles(p: number, hit: number, light: number[], heard: number) {
    const { g, W, H } = this, tall = this.shape === "tall";
    const SMALL = 0.5, gap = 44, x = tall ? 80 : 110, bottom = tall ? 1590 : 960;
    const ks = [mix(1, SMALL, p), mix(SMALL, 1, p)];
    const total = this.names[0].height * ks[0] + gap + this.names[1].height * ks[1];
    const top = tall ? 1160 : 420;
    const shade = tall ? g.createLinearGradient(0, top - 120, 0, top + 180) : g.createLinearGradient(1040, 0, 640, 0);
    shade.addColorStop(0, "rgba(8,9,10,0)"); shade.addColorStop(1, "rgba(8,9,10,0.66)");
    g.fillStyle = shade;
    if (tall) g.fillRect(0, top - 120, W, H); else g.fillRect(0, 0, 1040, H);
    let y = bottom - total;
    this.names.forEach((t, i) => {
      const k = ks[i], on = i ? p : 1 - p;
      g.save();
      g.translate(x, y); g.scale(k, k);
      g.globalAlpha = mix(i ? mix(0.55, 0.95, heard) : 0.62, 1, on);        // the next song lights up once it joins in
      g.fillStyle = i && hit > 0.02 ? css(light.map((c) => mix(0.95, c, hit))) : INK;
      g.textBaseline = "alphabetic"; g.letterSpacing = "-2px";
      g.font = `700 ${t.size}px ${FONT}`;
      t.lines.forEach((l, j) => g.fillText(l, 0, t.size * (0.86 + j * 1.08)));
      if (t.artist) { g.letterSpacing = "0px"; g.font = `500 44px ${FONT}`; g.globalAlpha *= 0.8; g.fillText(t.artist, 0, t.lines.length * t.size * 1.08 + 38); }
      g.restore();
      y += t.height * k + gap;
    });
  }

  private brand() {
    const { g, W } = this, tall = this.shape === "tall";
    const x = tall ? 80 : 110, y = tall ? 250 : 80;            // below the story's own buttons
    g.save();
    g.textBaseline = "middle"; g.letterSpacing = "0px";
    g.save(); g.translate(x, y); g.scale(84 / 256, 84 / 256); g.fillStyle = ORANGE; g.fill(this.mark, "evenodd"); g.restore();
    g.fillStyle = INK; g.font = `700 46px ${FONT}`; g.fillText("MyDJ", x + 102, y + 27);
    g.globalAlpha = 0.82; g.font = `500 24px ${FONT}`; g.fillText(REPO, x + 103, y + 66); g.globalAlpha = 1;
    g.font = `600 31px ${FONT}`;
    const label = "Add on GitHub", w = g.measureText(label).width + 124, bx = W - x - w;
    g.fillStyle = INK; g.beginPath(); g.roundRect(bx, y + 4, w, 76, 38); g.fill();
    g.save(); g.translate(bx + 28, y + 20); g.scale(44 / 256, 44 / 256); g.fillStyle = DARK; g.fill(this.hub); g.restore();
    g.fillStyle = DARK; g.fillText(label, bx + 88, y + 43);
    g.restore();
  }

  dispose() { this.renderer.dispose(); }
}

/** Let the app breathe between frames. Unlike a timer this is not slowed down in the background. */
const breathe = () => new Promise<void>((r) => { const c = new MessageChannel(); c.port1.onmessage = () => { c.port1.close(); r(); }; c.port2.postMessage(0); });

/** Draw and encode the whole clip. `send` gets the H.264 stream in order, in pieces. */
export async function renderClip(data: ClipData, shape: Shape, eq: Equalizer, send: (piece: Uint8Array) => Promise<void>,
  progress: (p: number) => void, stopped: () => boolean): Promise<void> {
  if (typeof VideoEncoder === "undefined") throw new Error("This computer's web view cannot make videos. Update it and try again.");
  const [width, height] = SIZE[shape];
  const base = { width, height, framerate: data.fps, bitrate: 12_000_000, avc: { format: "annexb" as const } };
  let config: VideoEncoderConfig | null = null;
  for (const codec of ["avc1.640028", "avc1.4d0028", "avc1.42e028"]) {
    for (const hardwareAcceleration of ["prefer-hardware", "no-preference"] as const) {
      const c = { ...base, codec, hardwareAcceleration };
      if (!config && (await VideoEncoder.isConfigSupported(c).catch(() => null))?.supported) config = c;
    }
  }
  if (!config) throw new Error("This computer has no H.264 video encoder.");
  await Promise.all(["700 90px", "500 40px", "600 31px"].map((f) => document.fonts.load(`${f} "Sora Variable"`)));
  let failed: Error | null = null, parts: Uint8Array[] = [], size = 0;
  const encoder = new VideoEncoder({
    output: (c) => { const b = new Uint8Array(c.byteLength); c.copyTo(b); parts.push(b); size += b.length; },
    error: (e) => { failed = e; },
  });
  const flush = async (all: boolean) => {
    if (!size || (!all && size < 1_500_000)) return;
    const b = new Uint8Array(size);
    let at = 0;
    for (const p of parts) { b.set(p, at); at += p.length; }
    parts = []; size = 0;
    await send(b);
  };
  const canvas = document.createElement("canvas");
  const painter = new ClipPainter(canvas, data, shape, eq);
  try {
    encoder.configure(config);
    for (let n = 0; n < painter.frames; n++) {
      if (stopped()) return;
      if (failed) throw failed;
      await painter.draw(n);
      const frame = new VideoFrame(canvas, { timestamp: Math.round(n * 1e6 / data.fps), duration: Math.round(1e6 / data.fps) });
      encoder.encode(frame, { keyFrame: n % (data.fps * 2) === 0 });
      frame.close();
      while (encoder.encodeQueueSize > 6 && !failed) await breathe();
      await flush(false);
      if (n % 3 === 0) { progress(n / painter.frames); await breathe(); }
    }
    await encoder.flush();
    if (failed) throw failed;
    await flush(true);
    progress(1);
  } finally {
    if (encoder.state !== "closed") encoder.close();
    painter.dispose();
  }
}
