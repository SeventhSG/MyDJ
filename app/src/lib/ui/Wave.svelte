<script lang="ts">
  import { color } from "../colors";
  // A deck's song drawn from the engine's per-bar analysis: loudness as the outer envelope,
  // tonal content inside it, bass as the core, and a lane underneath marking where the vocals are.
  // "zoom" scrolls past a fixed playhead with a beat grid; "overview" shows the whole part this
  // deck plays, with what has already played dimmed.
  import type { DeckPlan } from "../engine";

  let { deck, t, mode = "zoom", span = 24, height = 96, bassSwap, mixIn, mixOut, onseek, onscrub }:
    { deck: DeckPlan | null; t: number; mode?: "zoom" | "overview"; span?: number; height?: number;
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
  let width = $state(0);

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

  /** First index with points[i] >= x (the grid is sorted; a song can hold a thousand beats). */
  function lowerBound(points: number[], x: number): number {
    let lo = 0, hi = points.length;
    while (lo < hi) { const m = (lo + hi) >> 1; if (points[m] < x) lo = m + 1; else hi = m; }
    return lo;
  }

  type Range = { lo: number; span: number; iLo: number; iHi: number };
  const rangeCache = new WeakMap<number[][], Record<number, Range>>();
  /** Each song's quietest and loudest bar per layer, measured once per plan, not per frame. */
  function ranges(bars: number[][]): Record<number, Range> {
    let r = rangeCache.get(bars);
    if (r) return r;
    const range = (k: number): Range => {
      let lo = Infinity, hi = -Infinity, iLo = 0, iHi = 0;
      bars.forEach((row, i) => { if (row[k] < lo) { lo = row[k]; iLo = i; } if (row[k] > hi) { hi = row[k]; iHi = i; } });
      return { lo, span: Math.max(1e-3, hi - lo), iLo, iHi };
    };
    r = { 2: range(2), 3: range(3), 4: range(4) };
    rangeCache.set(bars, r);
    return r;
  }

  /** Per song, measured once: how loud it usually is, and how bass-led and bright its loudest
   *  moments get, so every song draws on its own scale (the reference look: mostly cream,
   *  breathing heights, peach and teal as accents). */
  type FineStats = { top: number; gamma: number; low0: number; low1: number; high0: number; high1: number };
  const fineStats = new WeakMap<number[][], FineStats>();
  function statsOf(fine: number[][]): FineStats {
    let st = fineStats.get(fine);
    if (st) return st;
    const amps: number[] = [], lows: number[] = [], highs: number[] = [];
    const every = Math.max(1, Math.floor(fine.length / 2000));
    for (let i = 0; i < fine.length; i += every) {
      amps.push(fine[i][1]);
      if (fine[i][1] > 0.1) { lows.push(fine[i][2]); highs.push(fine[i][4]); }
    }
    const q = (v: number[], f: number, fb: number) => v.length ? v.sort((x, y) => x - y)[Math.min(v.length - 1, Math.floor((v.length - 1) * f))] : fb;
    const top = Math.max(0.05, q(amps, 0.995, 1));
    const typical = Math.max(0.02, Math.min(0.97, q(amps, 0.5, 0.5) / top));
    // The typical moment lands at about 42% of the lane; only the hits reach the edge.
    const gamma = Math.max(0.8, Math.min(4, Math.log(0.42) / Math.log(typical)));
    const low0 = q(lows, 0.8, 0.6), low1 = Math.max(low0 + 0.04, q(lows, 0.97, 0.8));
    const high0 = q(highs, 0.9, 0.15), high1 = Math.max(high0 + 0.02, q(highs, 0.99, 0.3));
    st = { top, gamma, low0, low1, high0, high1 };
    fineStats.set(fine, st);
    return st;
  }
  const smooth = (e0: number, e1: number, x: number) => {
    const u = Math.max(0, Math.min(1, (x - e0) / (e1 - e0)));
    return u * u * (3 - 2 * u);
  };

  /** The song between t0 and t1 into g: grid, centre line, the three layers and the vocal lane.
   *  dim: drawn as already played (the overview keeps a dimmed copy). */
  function body(g: CanvasRenderingContext2D, W: number, H: number, dpr: number, t0: number, t1: number, dim: boolean) {
    const text = css("--text"), accent = css("--accent"), line = css("--line");
    const laneH = Math.round(12 * dpr), gap = Math.round(6 * dpr);
    const waveH = H - laneH - gap, mid = waveH / 2;
    const px = (x: number) => ((x - t0) / (t1 - t0)) * W;

    // Beat grid (zoom only): bar lines strong, beats faint.
    if (mode === "zoom" && deck && deck.bar_s > 0) {
      const { grid } = deck;
      if (grid) {
        g.fillStyle = line;
        g.globalAlpha = 0.22;
        for (let i = lowerBound(grid.beats, t0); i < grid.beats.length && grid.beats[i] <= t1; i++) {
          g.fillRect(Math.round(px(grid.beats[i])), 0, Math.max(1, dpr / 2), waveH);
        }
        g.globalAlpha = 0.65;
        for (let i = lowerBound(grid.bars, t0); i < grid.bars.length && grid.bars[i] <= t1; i++) {
          g.fillRect(Math.round(px(grid.bars[i])), 0, dpr, waveH);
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

    const step = Math.max(1, Math.round(2 * dpr));
    const i0 = firstBar(deck.bars, t0);
    const hint = { i: i0 };
    // Each song is measured against itself: its quietest bar is the floor, its loudest the top,
    // so a breakdown reads low and the drop reads high whatever the master level.
    const R = ranges(deck.bars);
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
    const fine = deck.fine;
    if (fine && fine.length > 1) {
      let lo = 0, hi = fine.length - 1;
      while (lo < hi) { const m = (lo + hi) >> 1; if (fine[m][0] < t0) lo = m + 1; else hi = m; }
      let j = lo;
      const st = statsOf(fine);
      const last = fine[fine.length - 1][0];
      const dt = (t1 - t0) / W;
      g.globalAlpha = dim ? 0.45 : 1;
      for (let x = 0; x < W; x++) {
        const ta = t0 + x * dt, tb = ta + dt;
        if (tb < fine[0][0] || ta > last) continue;
        let amp = 0, low = 0, high = 0, weight = 0;
        while (j < fine.length && fine[j][0] < tb) {
          const r = fine[j++];
          amp = Math.max(amp, r[1]);
          const power = r[1] * r[1];
          low += r[2] * power;
          high += r[4] * power;
          weight += power;
        }
        if (weight > 0) {
          low /= weight;
          high /= weight;
        } else if (j > 0 && j < fine.length) {
          const a = fine[j - 1], b = fine[j];
          const gap = b[0] - a[0];
          if (gap <= 0 || gap > 0.12) continue;
          const f = Math.max(0, Math.min(1, ((ta + tb) / 2 - a[0]) / gap));
          amp = a[1] + f * (b[1] - a[1]);
          low = a[2] + f * (b[2] - a[2]);
          high = a[4] + f * (b[4] - a[4]);
        }
        if (amp <= 0.005) continue;
        // Cream base (the reference's); peach for the song's most bass-led moments, teal for its
        // brightest, each blended in part so neither ever floods a whole section.
        const warm = 0.78 * smooth(st.low0, st.low1, low);
        const cool = 0.7 * smooth(st.high0, st.high1, high) * (1 - warm);
        const r = 240 - (240 - 226) * warm - (240 - 118) * cool;
        const gg = 224 - (224 - 146) * warm - (224 - 186) * cool;
        const bl = 184 - (184 - 120) * warm - (184 - 176) * cool;
        g.fillStyle = `rgb(${r | 0} ${gg | 0} ${bl | 0})`;
        const h = Math.max(1, Math.pow(Math.min(1, amp / st.top), st.gamma) * (mid - dpr) * 0.94);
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
    for (const [i, label, n] of [[R[2].iHi, "PEAK", 1], [R[2].iLo, "LOW", 0]] as [number, string, number][]) {
      const r = deck.bars[i];
      const xm = px((r[0] + r[1]) / 2);
      if (xm < 0 || xm > W) continue;
      g.fillStyle = heat(n);
      g.fillRect(Math.round(xm), 0, Math.max(1, dpr), waveH);
      const tw = g.measureText(label).width;
      g.fillStyle = css("--well");
      g.fillRect(Math.round(xm) + 2 * dpr, dpr, tw + 3 * dpr, 11 * dpr);
      g.fillStyle = heat(n);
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
    const dpr = window.devicePixelRatio || 1;
    const W = Math.round(width * dpr), H = Math.round(height * dpr);
    if (c.width !== W || c.height !== H) { c.width = W; c.height = H; }
    const g = c.getContext("2d")!;
    g.clearRect(0, 0, W, H);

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
        const lx = Math.min(x + 4 * dpr, W - textWidth - 2 * dpr);
        // A small backing so the label stays readable over the wave.
        g.fillStyle = css("--well");
        g.fillRect(lx - 2 * dpr, dpr, textWidth + 4 * dpr, 11 * dpr);
        g.fillStyle = css("--accent");
        g.fillText(label, lx, 2 * dpr);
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
  {#if mode === "zoom"}<span class="vox mono">VOX</span>{/if}
</div>

<style>
  .wave { position: relative; width: 100%; touch-action: none; }
  .wave.seekable { cursor: ew-resize; }
  /* Out of flow, so the canvas never holds the column open when the window gets narrower. */
  canvas { position: absolute; inset: 0; width: 100%; height: 100%; display: block; }
  .vox { position: absolute; left: 4px; bottom: -1px; font-size: 8px; letter-spacing: 0.1em; color: var(--muted); background: var(--well); padding: 0 3px; }
</style>
