<script lang="ts">
  import { color } from "../colors";
  // A deck's song drawn from the engine's per-bar analysis: loudness as the outer envelope,
  // tonal content inside it, bass as the core, and a lane underneath marking where the vocals are.
  // "zoom" scrolls past a fixed playhead with a beat grid; "overview" shows the whole part this
  // deck plays, with what has already played dimmed.
  import type { DeckPlan } from "../engine";

  let { deck, t, mode = "zoom", span = 24, height = 96, onseek, onscrub }:
    { deck: DeckPlan | null; t: number; mode?: "zoom" | "overview"; span?: number; height?: number;
      onseek?: (t: number) => void; onscrub?: (t: number | null) => void } = $props();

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

  $effect(() => {
    const c = canvas;
    if (!c || !width) return;
    const dpr = window.devicePixelRatio || 1;
    const W = Math.round(width * dpr), H = Math.round(height * dpr);
    if (c.width !== W || c.height !== H) { c.width = W; c.height = H; }
    const g = c.getContext("2d")!;
    g.clearRect(0, 0, W, H);
    const text = css("--text"), accent = css("--accent"), line = css("--line");
    const laneH = Math.round(12 * dpr), gap = Math.round(6 * dpr);
    const waveH = H - laneH - gap, mid = waveH / 2;

    let t0: number, t1: number;
    if (mode === "zoom") { t0 = t - span / 2; t1 = t + span / 2; }
    else if (deck) { t0 = deck.start; t1 = Math.max(deck.end, deck.start + 1); }
    else { t0 = 0; t1 = 1; }
    const px = (x: number) => ((x - t0) / (t1 - t0)) * W;

    // Beat grid (zoom only): bar lines strong, beats faint.
    if (mode === "zoom" && deck && deck.bar_s > 0) {
      const beat = deck.bar_s / 4;
      const first = Math.ceil((t0 - deck.phase0) / beat);
      for (let k = first; deck.phase0 + k * beat <= t1; k++) {
        const x = Math.round(px(deck.phase0 + k * beat)) + 0.5;
        const bar = ((k % 4) + 4) % 4 === 0;
        g.globalAlpha = bar ? 0.55 : 0.22;
        g.fillStyle = line;
        g.fillRect(x, 0, bar ? dpr : Math.max(1, dpr / 2), waveH);
      }
      g.globalAlpha = 1;
    }
    // Centre line.
    g.fillStyle = line;
    g.fillRect(0, Math.round(mid), W, Math.max(1, Math.round(dpr / 2)));

    if (deck && deck.bars.length) {
      const step = Math.max(1, Math.round(2 * dpr));
      const hint = { i: 0 };
      const layers: [number, string, number][] = [[2, text, 0.16], [4, text, 0.34], [3, accent, 0.0]];
      for (const [k, color, alpha] of layers) {
        hint.i = 0;
        for (let x = 0; x < W; x += step) {
          const ts = t0 + (x / W) * (t1 - t0);
          const v = sample(deck.bars, ts, k, hint);
          if (v <= 0) continue;
          const played = mode === "overview" && ts < t;
          const amp = k === 3 ? v * 0.45 : k === 4 ? v * 0.75 : v;
          const h = Math.max(dpr, amp * (mid - dpr));
          if (k === 3) {
            g.fillStyle = text;
            g.globalAlpha = played ? 0.25 : 0.6;
          } else {
            g.fillStyle = color;
            g.globalAlpha = played ? alpha * 0.45 : alpha;
          }
          g.fillRect(x, mid - h, step - (step > 1 ? Math.round(dpr * 0.5) : 0), h * 2);
        }
      }
      g.globalAlpha = 1;

      // Vocal lane.
      const ly = waveH + gap;
      g.fillStyle = line;
      g.fillRect(0, ly + laneH / 2 - dpr / 2, W, Math.max(1, dpr / 2));
      for (const [a, b] of deck.lines) {
        if (b < t0 || a > t1) continue;
        const x0 = Math.max(0, px(a)), x1 = Math.min(W, px(b));
        g.fillStyle = accent;
        g.globalAlpha = mode === "overview" && b < t ? 0.35 : 0.9;
        g.fillRect(x0, ly + 2 * dpr, Math.max(dpr, x1 - x0), laneH - 4 * dpr);
      }
      g.globalAlpha = 1;
    }

    // Playhead.
    if (deck) {
      const x = mode === "zoom" ? W / 2 : px(Math.min(Math.max(t, t0), t1));
      g.fillStyle = text;
      g.fillRect(Math.round(x - dpr), 0, Math.round(2 * dpr), H);
    }
  });
</script>

<div class="wave" class:seekable={!!onseek && !!deck} bind:clientWidth={width} style:height={`${height}px`}
  onpointerdown={down} onpointermove={move} onpointerup={up} onpointercancel={() => { drag = null; onscrub?.(null); }}
  role="slider" aria-label="Song position" aria-valuenow={Math.round(t)} tabindex="-1">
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
