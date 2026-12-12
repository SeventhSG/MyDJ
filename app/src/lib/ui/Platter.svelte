<script lang="ts">
  import { color } from "../colors";
  // A record on a platter, wrapped in a radial waveform of the song. 12 o'clock is now: the
  // ring shows the next stretch of the song coming round clockwise from the right and what just
  // played leaving on the left. Spoke length is the bar's loudness, the inner accent arcs are
  // vocals. The record turns at 33 1/3 with the real position and rocks while the engine scratches.
  import type { DeckPlan } from "../engine";

  let { deck = null, t = 0, playing = false, scratching = false, looping = false, gain = 1, side = "left", still = false, onseek, onscrub }:
    { deck?: DeckPlan | null; t?: number; playing?: boolean; scratching?: boolean; looping?: boolean; gain?: number; side?: "left" | "right"; still?: boolean;
      onseek?: (t: number) => void; onscrub?: (t: number | null) => void } = $props();

  // Grab the record and turn it: one full turn is 1.8 s of music, like real vinyl at 33 1/3.
  let spin: { a: number; t: number; cx: number; cy: number } | null = $state(null);
  function ang(e: PointerEvent, cx: number, cy: number) { return Math.atan2(e.clientY - cy, e.clientX - cx); }
  function pdown(e: PointerEvent) {
    if (!deck || !onseek) return;
    const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
    const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
    spin = { a: ang(e, cx, cy), t, cx, cy };
  }
  function pmove(e: PointerEvent) {
    if (!spin) return;
    const a = ang(e, spin.cx, spin.cy);
    let d = a - spin.a;
    if (d > Math.PI) d -= 2 * Math.PI;
    if (d < -Math.PI) d += 2 * Math.PI;
    spin.a = a;
    spin.t = Math.max(0, spin.t + (d / (2 * Math.PI)) * 1.8);
    onscrub?.(spin.t);
  }
  function pup() {
    if (!spin) return;
    const tt = spin.t;
    spin = null;
    onscrub?.(null);
    onseek?.(tt);
  }

  const SPAN = 36; // seconds once round the ring
  let canvas = $state<HTMLCanvasElement>();
  let size = $state(0);

  const elapsed = $derived(deck ? Math.max(0, t - deck.start) : 0);
  const angle = $derived.by(() => {
    if (spin) return (elapsed * 200) % 360;
    if (still || !playing) return 0;
    const base = (elapsed * 200) % 360;
    return scratching ? base + Math.sin(elapsed * 2 * Math.PI * 2.2) * 28 : base;
  });

  const css = color;

  function barAt(bars: number[][], x: number): number[] | null {
    let lo = 0, hi = bars.length - 1;
    if (hi < 0 || x < bars[0][0] || x > bars[hi][1]) return null;
    while (lo < hi) {
      const m = (lo + hi + 1) >> 1;
      if (bars[m][0] <= x) lo = m; else hi = m - 1;
    }
    return x <= bars[lo][1] + 0.01 ? bars[lo] : null;
  }

  $effect(() => {
    const c = canvas;
    if (!c || !size) return;
    const dpr = window.devicePixelRatio || 1;
    const S = Math.round(size * dpr);
    if (c.width !== S) { c.width = S; c.height = S; }
    const g = c.getContext("2d")!;
    g.clearRect(0, 0, S, S);
    const cx = S / 2, R0 = S * 0.405, R1 = S * 0.5 - 2 * dpr;
    const text = css("--text"), accent = css("--accent"), line = css("--line");
    const N = 120;

    // Track ring.
    g.strokeStyle = line;
    g.lineWidth = dpr;
    g.beginPath(); g.arc(cx, cx, R0 - 3 * dpr, 0, Math.PI * 2); g.stroke();

    if (!deck || !deck.bars.length) return;
    const lit = Math.max(0.25, Math.min(1, gain));
    g.lineCap = "round";
    for (let i = 0; i < N; i++) {
      const u = i / N;                         // 0 at 12 o'clock, clockwise
      const dt = (u <= 0.5 ? u : u - 1) * SPAN; // right half ahead, left half behind
      const b = barAt(deck.bars, t + dt);
      if (!b) continue;
      const a = u * Math.PI * 2 - Math.PI / 2;
      const len = (R1 - R0) * (0.12 + 0.88 * b[2]);
      const cos = Math.cos(a), sin = Math.sin(a);
      const ahead = dt >= 0;
      g.strokeStyle = text;
      g.globalAlpha = (ahead ? 0.55 : 0.2) * lit * (1 - Math.abs(dt) / SPAN * 0.9);
      g.lineWidth = 2 * dpr;
      g.beginPath(); g.moveTo(cx + cos * R0, cx + sin * R0); g.lineTo(cx + cos * (R0 + len), cx + sin * (R0 + len)); g.stroke();
      if (b[5] > 0.35) {
        g.strokeStyle = accent;
        g.globalAlpha = (ahead ? 0.9 : 0.35) * lit;
        g.lineWidth = 3 * dpr;
        const r = R0 - 7 * dpr;
        g.beginPath(); g.arc(cx, cx, r, a - Math.PI / N, a + Math.PI / N); g.stroke();
      }
    }
    g.globalAlpha = 1;
    // Now marker.
    g.fillStyle = accent;
    g.beginPath(); g.moveTo(cx - 5 * dpr, 1 * dpr); g.lineTo(cx + 5 * dpr, 1 * dpr); g.lineTo(cx, 8 * dpr); g.closePath(); g.fill();
  });
</script>

<div class="platter" class:playing class:looping class:grab={!!onseek && !!deck} class:held={!!spin} data-ctl={`${side}-platter`} bind:clientWidth={size}
  onpointerdown={pdown} onpointermove={pmove} onpointerup={pup} onpointercancel={pup} role="slider" aria-label="Record, turn to scrub" aria-valuenow={Math.round(t)} tabindex="-1">
  <canvas bind:this={canvas} style:width={`${size}px`} style:height={`${size}px`}></canvas>
  <div class="rim"></div>
  <div class="record" style:transform={`rotate(${angle}deg)`}>
    <div class="label"><span class="spindle"></span></div>
    <div class="mark"></div>
  </div>
  <div class="ring"></div>
</div>

<style>
  /* Sized by the room the deck really has (its .mid is a size container), not by the window. */
  .platter { position: relative; width: min(380px, 100%, 100cqh); aspect-ratio: 1; touch-action: none; }
  .platter.grab .record { cursor: grab; }
  .platter.held .record { cursor: grabbing; }
  .platter.held .rim { box-shadow: inset 0 0 0 1px var(--accent), inset 0 10px 30px color-mix(in oklab, #000 45%, transparent); }
  canvas { position: absolute; inset: 0; }
  .rim {
    position: absolute; inset: 11%; border-radius: 50%;
    background: var(--well);
    box-shadow: inset 0 0 0 1px var(--line), inset 0 10px 30px color-mix(in oklab, #000 45%, transparent);
  }
  .record {
    position: absolute; inset: 14%; border-radius: 50%;
    background:
      conic-gradient(from 30deg, transparent 0 8%, color-mix(in oklab, #fff 7%, transparent) 12%, transparent 18% 58%, color-mix(in oklab, #fff 5%, transparent) 62%, transparent 68%),
      repeating-radial-gradient(circle at 50% 50%, #141416 0 1px, #0b0b0c 1px 3px);
    will-change: transform;
  }
  .label {
    position: absolute; inset: 33%; border-radius: 50%;
    background: radial-gradient(circle at 50% 50%, var(--accent) 0 62%, color-mix(in oklab, var(--accent) 70%, #000) 63% 66%, var(--accent) 67%);
    display: grid; place-items: center;
  }
  .spindle { width: 10%; aspect-ratio: 1; border-radius: 50%; background: var(--well); box-shadow: 0 0 0 2px color-mix(in oklab, var(--accent) 60%, #000); }
  .mark { position: absolute; left: 50%; top: 4%; width: 2px; height: 22%; margin-left: -1px; background: var(--text); opacity: 0.85; border-radius: 1px; }
  .ring { position: absolute; inset: 9%; border-radius: 50%; border: 1px solid transparent; transition: border-color 160ms var(--ease-out); }
  .looping .ring { border-color: var(--accent); }

  /* Holiday: a peppermint label with a gold rim, on a record with a faint pine sheen. It turns
     with the record, so the stripes show the spin. */
  :global([data-theme="holiday"]) .record {
    background:
      conic-gradient(from 30deg, transparent 0 8%, color-mix(in oklab, var(--snow) 8%, transparent) 12%, transparent 18% 58%, color-mix(in oklab, var(--accent) 7%, transparent) 62%, transparent 68%),
      repeating-radial-gradient(circle at 50% 50%, #111a16 0 1px, #090f0c 1px 3px);
  }
  :global([data-theme="holiday"]) .label {
    background:
      radial-gradient(circle at 50% 50%, transparent 0 60%, var(--accent) 61% 67%, transparent 68%),
      radial-gradient(circle at 50% 50%, var(--snow) 0 26%, transparent 27%),
      repeating-conic-gradient(from 0deg, var(--berry) 0 30deg, var(--snow) 30deg 60deg);
  }
  :global([data-theme="holiday"]) .spindle { box-shadow: 0 0 0 2px var(--accent); }
</style>
