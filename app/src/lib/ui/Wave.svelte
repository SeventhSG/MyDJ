<script lang="ts">
  import { canvasScale, watchVisible } from "./screen";
  import { color } from "../colors";
  import { onPhone } from "../phone.svelte";
  // A deck's song drawn from the engine's per-bar analysis: loudness as the outer envelope,
  // tonal content inside it, bass as the core, and a lane underneath marking where the vocals are.
  // "zoom" scrolls past a fixed playhead with a beat grid; "overview" shows the whole part this
  // deck plays, with what has already played dimmed.
  import type { DeckPlan } from "../engine";
  import { untrack } from "svelte";

  let { deck, t, mode = "zoom", span = 24, height = 96, bassSwap, mixIn, mixOut, onseek, onscrub, live }:
    { deck: DeckPlan | null; t: number; mode?: "zoom" | "overview"; span?: number; height?: number;
      /** The song time right now, read every frame (the phone's playhead glides on it). */
      live?: () => number;
      bassSwap?: number; mixIn?: number; mixOut?: number; onseek?: (t: number) => void;
      onscrub?: (t: number | null) => void } = $props();

  // Drag to scrub, release to jump. Zoom: drag the song like a strip of tape (drag left to go
  // forward), or click a spot to jump to it. Overview: point at any part of the song.
  let drag: { x0: number; t0: number; moved: boolean; t: number } | null = null;
  function timeAt(e: PointerEvent): number {
    const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
    const f = Math.max(0, Math.min(1, (e.clientX - r.left) / r.width));
    if (mode === "overview" && deck) return deck.start + f * (deck.end - deck.start);
    return t + (f - 0.5) * span;
  }
  function down(e: PointerEvent) {
    if (!deck || !onseek) return;
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
    drag = { x0: e.clientX, t0: t, moved: false, t: mode === "overview" ? timeAt(e) : t };
    if (mode === "overview") onscrub?.(drag.t);
  }
  function move(e: PointerEvent) {
    if (!drag) return;
    if (Math.abs(e.clientX - drag.x0) > 3) drag.moved = true;
    if (mode === "overview") drag.t = timeAt(e);
    else drag.t = drag.t0 + ((drag.x0 - e.clientX) / Math.max(1, width)) * span;
    if (drag.moved || mode === "overview") onscrub?.(drag.t);
  }
  function up(e: PointerEvent) {
    if (!drag) return;
    const target = drag.moved || mode === "overview" ? drag.t : timeAt(e);
    drag = null;
    onscrub?.(null);
    onseek?.(Math.max(0, target));
  }

  function keySeek(e: KeyboardEvent) {
    if (!deck || !onseek) return;
    const delta = deck.bar_s / 4 * (e.shiftKey ? 4 : 1);
    let target: number;
    if (e.key === "ArrowLeft") target = t - delta;
    else if (e.key === "ArrowRight") target = t + delta;
    else if (e.key === "Home") target = deck.start;
    else if (e.key === "End") target = deck.end;
    else return;
    e.preventDefault();
    e.stopPropagation();
    onseek(Math.max(deck.start, Math.min(deck.end, target)));
  }

  let canvas = $state<HTMLCanvasElement>();
  // Only redraw while on screen (a phone scrolls the decks away).
  let shown = $state(true);
  $effect(() => { if (canvas) return watchVisible(canvas, (v) => (shown = v)); });
  let width = $state(0);
  /** A phone draws a plain bar wave once and glides a playhead over it: no fine detail, no grid. */
  const simple = onPhone;
  let head = $state<HTMLElement>();
  let veil = $state<HTMLElement>();
  $effect(() => {
    if (!simple || mode !== "overview" || !head || !veil || !deck || !shown) return;
    let id = 0;
    const d = deck;
    const tick = () => {
      const tt = live ? live() : untrack(() => t);
      const f = Math.max(0, Math.min(1, (tt - d.start) / Math.max(1, d.end - d.start)));
      head!.style.transform = `translate3d(${(f * width).toFixed(1)}px,0,0)`;
      veil!.style.transform = `scaleX(${f.toFixed(4)})`;
      id = requestAnimationFrame(tick);
    };
    id = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(id);
  });

  const css = color;

  /** Value of one bar column (k: 2 energy, 3 bass, 4 tonal, 5 vocal) at set time x, eased between bar centres. */
  function sample(bars: number[][], x: number, k: number, hint: { i: number }): number {
    let i = hint.i;
    while (i < bars.length - 1 && bars[i][1] <= x) i++;
    while (i > 0 && bars[i][0] > x) i--;
    hint.i = i;
    const b = bars[i];
    if (!b || x < b[0] - 0.01 || x > b[1] + 0.01) return 0;
    const mid = (b[0] + b[1]) / 2, w = Math.max(0.001, b[1] - b[0]);
    const n = x < mid ? bars[i - 1] : bars[i + 1];
    if (!n || Math.abs(n[0] - b[1]) > 0.05 && Math.abs(n[1] - b[0]) > 0.05) return b[k];
    const f = Math.min(1, Math.abs(x - mid) / w);
    const s = f * f * (3 - 2 * f) * 0.5;
    return b[k] * (1 - s) + n[k] * s;
  }

  /** Index of the first bar that ends after x (binary search: the set can hold thousands). */
  function firstBar(bars: number[][], x: number): number {
    let lo = 0, hi = bars.length - 1;
    while (lo < hi) {
      const m = (lo + hi) >> 1;
      if (bars[m][1] <= x) lo = m + 1; else hi = m;
    }
    return lo;
  }

  /** The quietest stretch of a song: the lowest one-bar average of its fine wave, leaving out
   *  the first and last few seconds (a fade in or a tail is not the song's quiet part). */
  const quietCache = new WeakMap<number[][], number | null>();
  function quietest(fine: number[][], bars: number[][]): number | null {
    if (quietCache.has(fine)) return quietCache.get(fine)!;
    let best: number | null = null;
    if (bars.length && fine.length > 8) {
      const s = bars[0][0], e = bars[bars.length - 1][1];
      const barS = bars.map((b) => b[1] - b[0]).sort((a, b) => a - b)[bars.length >> 1] || 2;
      const rate = (fine.length - 1) / Math.max(1e-3, fine[fine.length - 1][0] - fine[0][0]);
      const n = Math.max(1, Math.round(barS * rate)), half = n >> 1;
      const edge = Math.max(4, 0.05 * (e - s));
      let sum = 0, low = Infinity;
      for (let i = 0; i < fine.length; i++) {
        sum += fine[i][1];
        if (i >= n) sum -= fine[i - n][1];
        if (i < n - 1) continue;
        const tc = fine[i - half][0];
        if (tc <= s + edge || tc >= e - edge) continue;
        if (sum < low) { low = sum; best = tc; }
      }
    }
    quietCache.set(fine, best);
    return best;
  }

  /** Per song, measured once: the level its loudest moments reach (top), the curve that puts its
   *  typical moment at about a quarter of the height (most columns low, the
   *  hits tall), and where its bass-led and bright moments start, so about a quarter of the
   *  columns lean peach and a few teal. */
  type Look = { top: number; gamma: number; lows: number[]; highs: number[] };
  const looks = new WeakMap<number[][], Look>();
  /** Where v ranks in the song (0 = least, 1 = most), ties counted at their middle, so a song
   *  whose bass share sits at 1.0 half the time still ranks its moments sensibly. */
  function rank(sorted: number[], v: number): number {
    if (!sorted.length) return 0;
    let lo = 0, hi = sorted.length;
    while (lo < hi) { const m = (lo + hi) >> 1; if (sorted[m] < v) lo = m + 1; else hi = m; }
    let up = lo, top = sorted.length;
    while (up < top) { const m = (up + top) >> 1; if (sorted[m] <= v) up = m + 1; else top = m; }
    return (lo + up) / 2 / sorted.length;
  }
  function lookOf(fine: number[][]): Look {
    let l = looks.get(fine);
    if (l) return l;
    const amps: number[] = [], lows: number[] = [], highs: number[] = [];
    const every = Math.max(1, Math.floor(fine.length / 3000));
    for (let i = 0; i < fine.length; i += every) {
      amps.push(fine[i][1]);
      if (fine[i][1] > 0.1) { lows.push(fine[i][2]); highs.push(fine[i][4]); }
    }
    const q = (v: number[], f: number, fb: number) =>
      v.length ? v.sort((x, y) => x - y)[Math.min(v.length - 1, Math.floor((v.length - 1) * f))] : fb;
    const top = Math.max(0.05, q(amps, 0.995, 1));
    const typical = Math.max(0.05, Math.min(0.95, q(amps, 0.5, 0.5) / top));
    const gamma = Math.max(1, Math.min(7, Math.log(0.26) / Math.log(typical)));
    lows.sort((x, y) => x - y);
    highs.sort((x, y) => x - y);
    l = { top, gamma, lows, highs };
    looks.set(fine, l);
    return l;
  }

  /** The song between t0 and t1 into g: grid, centre line, the three layers and the vocal lane.
   *  dim: drawn as already played (the overview keeps a dimmed copy). */
  function body(g: CanvasRenderingContext2D, W: number, H: number, dpr: number, t0: number, t1: number, dim: boolean) {
    const text = css("--text"), accent = css("--accent"), line = css("--line");
    const laneH = Math.round(10 * dpr), gap = Math.round(3 * dpr);
    const waveH = H - laneH - gap, mid = waveH / 2;
    const px = (x: number) => ((x - t0) / (t1 - t0)) * W;

    // Beat grid (zoom only): bar lines strong, beats faint.
    if (mode === "zoom" && deck && deck.bar_s > 0) {
      const { grid } = deck;
      if (grid) {
        g.fillStyle = line;
        g.globalAlpha = 0.22;
        for (const beat of grid.beats) {
          if (beat >= t0 && beat <= t1) g.fillRect(Math.round(px(beat)), 0, Math.max(1, dpr / 2), waveH);
        }
        g.globalAlpha = 0.65;
        for (const bar of grid.bars) {
          if (bar >= t0 && bar <= t1) g.fillRect(Math.round(px(bar)), 0, dpr, waveH);
        }
      } else {
        const beat = deck.bar_s / 4;
        const first = Math.ceil((t0 - deck.phase0) / beat);
        for (let k = first; deck.phase0 + k * beat <= t1; k++) {
          const x = Math.round(px(deck.phase0 + k * beat)) + 0.5;
          const bar = ((k % 4) + 4) % 4 === 0;
          const phrase = !deck.sections?.length && ((k % 64) + 64) % 64 === 0;
          g.globalAlpha = phrase ? 0.8 : bar ? 0.55 : 0.22;
          g.fillStyle = phrase ? accent : line;
          g.fillRect(x, 0, phrase ? 2 * dpr : bar ? dpr : Math.max(1, dpr / 2), waveH);
        }
      }
      g.fillStyle = accent;
      g.globalAlpha = 0.8;
      for (const [st] of deck.sections ?? []) {
        if (st < t0 || st > t1) continue;
        g.fillRect(Math.round(px(st)), 0, 2 * dpr, waveH);
      }
      g.globalAlpha = 1;
    }
    // Centre line.
    g.fillStyle = line;
    g.fillRect(0, Math.round(mid), W, Math.max(1, Math.round(dpr / 2)));
    if (!deck || !deck.bars.length) return;

    const step = Math.max(1, Math.round((simple ? 4 : 2) * dpr));
    const i0 = firstBar(deck.bars, t0);
    const hint = { i: i0 };
    // Each song is measured against itself: its quietest bar is the floor, its loudest the top,
    // so a breakdown reads low and the drop reads high whatever the master level.
    const range = (k: number) => {
      let lo = Infinity, hi = -Infinity, iLo = 0, iHi = 0;
      deck.bars.forEach((r, i) => { if (r[k] < lo) { lo = r[k]; iLo = i; } if (r[k] > hi) { hi = r[k]; iHi = i; } });
      return { lo, span: Math.max(1e-3, hi - lo), iLo, iHi };
    };
    const R: Record<number, ReturnType<typeof range>> = { 2: range(2), 3: range(3), 4: range(4) };
    const norm = (k: number, v: number) => Math.max(0, Math.min(1, (v - R[k].lo) / R[k].span));
    // Fallback colours (per-bar data, before the fine wave arrives): the same warm palette as
    // the fine wave, cream deepening slightly to peach at the loudest bars. No red.
    const heat = (n: number) => {
      const u = Math.max(0, Math.min(1, n));
      return `rgb(${Math.round(242 - 13 * u)} ${Math.round(224 - 70 * u)} ${Math.round(182 - 60 * u)})`;
    };
    const layers: [number, number][] = [[2, 0.55], [4, 0.28], [3, 0.85]];
    // Fine wave (when the engine has measured the song): one thin column per pixel step, height
    // from the loudest moment inside it, colour from its band mix: warm cream, peach where the
    // bass leads, teal where the highs lead.
    const fine = simple ? null : deck.fine;
    if (fine && fine.length > 1) {
      let lo = 0, hi = fine.length - 1;
      while (lo < hi) { const m = (lo + hi) >> 1; if (fine[m][0] < t0) lo = m + 1; else hi = m; }
      let j = lo;
      const L = lookOf(fine);
      const lv = (a: number) => Math.pow(Math.min(1, a / L.top), L.gamma);
      const silence = lv(0.005);
      const last = fine[fine.length - 1][0];
      const dt = (t1 - t0) / W;
      g.globalAlpha = dim ? 0.45 : 1;
      for (let x = 0; x < W; x++) {
        const ta = t0 + x * dt, tb = ta + dt;
        if (tb < fine[0][0] || ta > last) continue;
        // Keep short hits visible when multiple measurements fall in the same pixel.
        let v = 0, peak = 0, low = 0, high = 0, weight = 0, n = 0;
        while (j < fine.length && fine[j][0] < tb) {
          const r = fine[j++];
          const e = lv(r[1]);
          v += e; n++;
          peak = Math.max(peak, e);
          low += r[2] * e;
          high += r[4] * e;
          weight += e;
        }
        if (n > 0) {
          v = 0.7 * peak + 0.3 * (v / n);
          if (weight > 0) { low /= weight; high /= weight; }
        } else if (j > 0 && j < fine.length) {
          const a = fine[j - 1], b = fine[j];
          const gap = b[0] - a[0];
          if (gap <= 0 || gap > 0.12) continue;
          const f = Math.max(0, Math.min(1, ((ta + tb) / 2 - a[0]) / gap));
          v = lv(a[1] + f * (b[1] - a[1]));
          low = a[2] + f * (b[2] - a[2]);
          high = a[4] + f * (b[4] - a[4]);
        } else continue;
        if (v <= silence) continue;
        // Cream by default; peach as the bass takes over, teal on the brightest moments.
        const sm = (e0: number, e1: number, x: number) => { const u = Math.max(0, Math.min(1, (x - e0) / (e1 - e0))); return u * u * (3 - 2 * u); };
        const warm = 0.85 * sm(0.72, 0.92, rank(L.lows, low));
        const cool = 0.8 * sm(0.95, 0.995, rank(L.highs, high)) * (1 - warm);
        g.fillStyle = `rgb(${Math.round(240 - 14 * warm - 122 * cool)} ${Math.round(224 - 78 * warm - 38 * cool)} ${Math.round(184 - 64 * warm - 8 * cool)})`;
        const h = Math.max(0.5, v * (mid - dpr));
        g.fillRect(x, mid - h, 1, h * 2);
      }
    }
    for (const [k, alpha] of fine && fine.length > 1 ? [] : layers) {
      hint.i = i0;
      g.globalAlpha = dim ? alpha * 0.45 : alpha;
      if (k === 4) g.fillStyle = text;
      for (let x = 0; x < W; x += step) {
        const ts = t0 + (x / W) * (t1 - t0);
        const v = sample(deck.bars, ts, k, hint);
        if (v <= 0) continue;
        const n = norm(k, v);
        const amp = (0.06 + 0.94 * n) * (k === 3 ? 0.5 : k === 4 ? 0.8 : 1);
        if (k === 2) g.fillStyle = heat(n);
        // Bass core: same warm ramp, peach where the low end is heavy.
        else if (k === 3) g.fillStyle = heat(n);
        const h = Math.max(dpr, amp * (mid - dpr));
        g.fillRect(x, mid - h, step - (step > 1 ? Math.round(dpr * 0.5) : 0), h * 2);
      }
    }
    // Loudest and quietest point of the song, measured from its bars.
    g.globalAlpha = dim ? 0.4 : 1;
    g.font = `${Math.round(9 * dpr)}px ui-monospace, monospace`;
    g.textBaseline = "top";
    const low = fine && fine.length > 1 ? quietest(fine, deck.bars) : null;
    for (const [i, label, n] of (simple ? [] : [[R[2].iHi, "PEAK", 1], [R[2].iLo, "LOW", 0]]) as [number, string, number][]) {
      const r = deck.bars[i];
      const xm = px(label === "LOW" && low !== null ? low : (r[0] + r[1]) / 2);
      if (xm < 0 || xm > W) continue;
      g.fillStyle = heat(n);
      g.fillRect(Math.round(xm), 0, Math.max(1, dpr), waveH);
      g.fillText(label, Math.round(xm) + 3 * dpr, 2 * dpr);
    }
    g.globalAlpha = 1;

    // Vocal lane.
    const ly = waveH + gap;
    g.fillStyle = line;
    g.fillRect(0, ly + laneH / 2 - dpr / 2, W, Math.max(1, dpr / 2));
    g.fillStyle = accent;
    g.globalAlpha = dim ? 0.35 : 0.9;
    for (const [a, b] of deck.lines) {
      if (b < t0 || a > t1) continue;
      const x0 = Math.max(0, px(a)), x1 = Math.min(W, px(b));
      g.fillRect(x0, ly + 2 * dpr, Math.max(dpr, x1 - x0), laneH - 4 * dpr);
    }
    g.globalAlpha = 1;
  }

  // The overview only changes when the song or the size does: drawn once, played and unplayed,
  // then each frame just copies the two halves and the playhead (it used to redraw the whole song
  // 30 times a second).
  let still: { key: string; fresh: HTMLCanvasElement; played: HTMLCanvasElement } | null = null;
  function overviewLayers(W: number, H: number, dpr: number, t0: number, t1: number) {
    const key = `${deck?.path}|${deck?.start}|${deck?.end}|${deck?.bars.length}|${deck?.fine?.length ?? 0}|${W}x${H}|${css("--accent")}|${css("--text")}`;
    if (still?.key === key) return still;
    const make = (dim: boolean) => {
      const c = document.createElement("canvas");
      c.width = W; c.height = H;
      body(c.getContext("2d")!, W, H, dpr, t0, t1, dim);
      return c;
    };
    still = { key, fresh: make(false), played: make(true) };
    return still;
  }

  $effect(() => {
    const c = canvas;
    if (!c || !width) return;
    if (!shown) return;
    const dpr = canvasScale();
    const W = Math.round(width * dpr), H = Math.round(height * dpr);
    if (c.width !== W || c.height !== H) { c.width = W; c.height = H; }
    const g = c.getContext("2d")!;
    g.clearRect(0, 0, W, H);

    if (simple && mode === "overview") {
      // Once per song and size: the playhead is a separate layer, so time never redraws this.
      if (deck) {
        const L = overviewLayers(W, H, dpr, deck.start, Math.max(deck.end, deck.start + 1));
        g.drawImage(L.fresh, 0, 0);
      }
      return;
    }

    let t0: number, t1: number;
    if (mode === "zoom") { t0 = t - span / 2; t1 = t + span / 2; }
    else if (deck) { t0 = deck.start; t1 = Math.max(deck.end, deck.start + 1); }
    else { t0 = 0; t1 = 1; }
    const px = (x: number) => ((x - t0) / (t1 - t0)) * W;

    if (mode === "overview") {
      const L = overviewLayers(W, H, dpr, t0, t1);
      const xp = Math.max(0, Math.min(W, Math.round(px(t))));
      if (xp > 0) g.drawImage(L.played, 0, 0, xp, H, 0, 0, xp, H);
      if (xp < W) g.drawImage(L.fresh, xp, 0, W - xp, H, xp, 0, W - xp, H);
    } else {
      body(g, W, H, dpr, t0, t1, false);
    }

    if (mode === "zoom") {
      g.font = `${Math.round(9 * dpr)}px ui-monospace, monospace`;
      g.textBaseline = "top";
      g.fillStyle = css("--accent");
      for (const [ts, label] of [[mixIn, "IN"], [mixOut, "OUT"]] as const) {
        if (ts === undefined || ts < t0 || ts > t1) continue;
        const x = Math.round(px(ts));
        g.fillRect(x, 0, Math.max(1, dpr), H - 18 * dpr);
        const textWidth = g.measureText(label).width;
        g.fillText(label, Math.min(x + 4 * dpr, W - textWidth), 2 * dpr);
      }
    }

    // Playhead.
    if (deck) {
      const x = mode === "zoom" ? W / 2 : px(Math.min(Math.max(t, t0), t1));
      g.fillStyle = css("--text");
      g.fillRect(Math.round(x - dpr), 0, Math.round(2 * dpr), H);
    }

    if (mode === "zoom" && bassSwap !== undefined && bassSwap >= t0 && bassSwap <= t1) {
      const x = Math.min(W - 1, Math.round(px(bassSwap)));
      const size = 5 * dpr;
      g.fillStyle = css("--accent");
      g.fillRect(x, size, Math.max(1, dpr), H - size);
      g.beginPath();
      g.moveTo(x, 2 * size);
      g.lineTo(x - size, 0);
      g.lineTo(x + size, 0);
      g.closePath();
      g.fill();
    }
  });
</script>

<div class="wave" class:seekable={!!onseek && !!deck} bind:clientWidth={width} style:height={`${height}px`}
  onpointerdown={down} onpointermove={move} onpointerup={up} onpointercancel={() => { drag = null; onscrub?.(null); }} onkeydown={keySeek}
  role="slider" aria-label="Song position" aria-valuemin={Math.round(deck?.start ?? 0)}
  aria-valuemax={Math.round(deck?.end ?? 0)}
  aria-valuenow={Math.round(deck ? Math.max(deck.start, Math.min(t, deck.end)) : 0)}
  tabindex={deck && onseek ? 0 : -1}>
  <canvas bind:this={canvas}></canvas>
  {#if simple && mode === "overview"}
    <div class="veil" bind:this={veil}></div>
    <div class="head" bind:this={head}></div>
  {/if}
  {#if mode === "zoom"}<span class="vox mono">VOX</span>{/if}
</div>

<style>
  .wave { position: relative; width: 100%; touch-action: none; }
  .wave.seekable { cursor: ew-resize; }
  /* Out of flow, so the canvas never holds the column open when the window gets narrower. */
  canvas { position: absolute; inset: 0; width: 100%; height: 100%; display: block; }
  .veil { position: absolute; inset: 0; transform-origin: left; transform: scaleX(0); background: color-mix(in oklab, var(--panel) 60%, transparent); pointer-events: none; will-change: transform; }
  .head { position: absolute; top: 0; bottom: 0; left: -1px; width: 2px; background: var(--text); pointer-events: none; will-change: transform; }
  .vox { position: absolute; left: 4px; bottom: -1px; font-size: 8px; letter-spacing: 0.1em; color: var(--muted); background: var(--well); padding: 0 3px; }
</style>
