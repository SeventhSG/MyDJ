<script lang="ts">
  import { canvasScale, watchVisible } from "./screen";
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
  // Only redraw while on screen (a phone scrolls the decks away).
  let shown = $state(true);
  $effect(() => { if (canvas) return watchVisible(canvas, (v) => (shown = v)); });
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
    if (!shown) return;
    const dpr = canvasScale();
    const S = Math.round(size * dpr);
    if (c.width !== S) { c.width = S; c.height = S; }
    const g = c.getContext("2d")!;
    g.clearRect(0, 0, S, S);
    const cx = S / 2, R0 = S * 0.445, R1 = S * 0.5 - 2 * dpr;
    const text = css("--text"), accent = css("--accent"), line = css("--line");
    const N = 120;

    // Track ring.
    g.strokeStyle = line;
    g.lineWidth = dpr;
    g.beginPath(); g.arc(cx, cx, R1, 0, Math.PI * 2); g.stroke();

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
      g.lineWidth = 1.6 * dpr;
      g.beginPath(); g.moveTo(cx + cos * R0, cx + sin * R0); g.lineTo(cx + cos * (R0 + len), cx + sin * (R0 + len)); g.stroke();
      if (b[5] > 0.35) {
        g.strokeStyle = accent;
        g.globalAlpha = (ahead ? 0.9 : 0.35) * lit;
        g.lineWidth = 2 * dpr;
        const r = R0 - 3 * dpr;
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
  <div class="well"></div>
  <!-- The platter turns as one piece: the strobe-dotted metal edge, the slipmat and the record. -->
  <div class="disc" style:transform={`rotate(${angle}deg)`}>
    <div class="record">
      <div class="label"><b>{side === "left" ? "A" : "B"}</b><span class="spindle"></span></div>
    </div>
    <div class="mark"></div>
  </div>
  <!-- Light falls on the record from above, so the sheen stays put while it spins. -->
  <div class="sheen"></div>
  <div class="ring"></div>
</div>

<style>
  /* Sized by the room the deck really has (its .mid is a size container), not by the window. */
  .platter { position: relative; width: min(460px, 100%, 100cqh); aspect-ratio: 1; touch-action: none; }
  .platter.grab .disc { cursor: grab; }
  .platter.held .disc { cursor: grabbing; }
  canvas { position: absolute; inset: 0; }
  /* The recess the platter sits in. */
  .well {
    position: absolute; inset: 9.5%; border-radius: 50%; background: var(--well);
    box-shadow: inset 0 0 0 1px var(--line), inset 0 6px 18px color-mix(in oklab, #000 60%, transparent);
  }
  /* Machined aluminium edge with two rows of strobe dots, like a direct-drive deck. */
  .disc {
    position: absolute; inset: 10.5%; border-radius: 50%; will-change: transform;
    background:
      repeating-conic-gradient(from 0deg, #9a9da3 0 0.9deg, transparent 0.9deg 3deg) center / 100% 100% no-repeat,
      conic-gradient(from 200deg, #2e3034, #5d6066, #26282b, #4a4d52, #2e3034);
    -webkit-mask: radial-gradient(circle closest-side, #000 0 95.2%, transparent 95.4% 96.2%, #000 96.4%);
            mask: radial-gradient(circle closest-side, #000 0 95.2%, transparent 95.4% 96.2%, #000 96.4%);
    box-shadow: 0 4px 14px color-mix(in oklab, #000 55%, transparent);
  }
  .record {
    position: absolute; inset: 4.5%; border-radius: 50%;
    background:
      radial-gradient(circle closest-side, transparent 0 34%, #050506 34.5% 36%, transparent 36.5% 70%, #08080a 70.3% 71%, transparent 71.3%),
      repeating-radial-gradient(circle at 50% 50%, #151518 0 1px, #0a0a0b 1px 2.5px);
    box-shadow: 0 0 0 1px #000, inset 0 0 0 1px color-mix(in oklab, #fff 4%, transparent);
  }
  .label {
    position: absolute; inset: 33%; border-radius: 50%;
    background: radial-gradient(circle at 50% 50%, var(--accent) 0 58%, color-mix(in oklab, var(--accent) 72%, #000) 59% 61%, var(--accent) 62% 88%, color-mix(in oklab, var(--accent) 60%, #000) 89%);
    display: grid; place-items: center;
  }
  .label b {
    position: absolute; top: 14%; font: 700 clamp(8px, 2.4cqh, 13px)/1 var(--sans); letter-spacing: 0.04em;
    color: color-mix(in oklab, var(--accent-ink, #000) 80%, transparent);
  }
  .spindle { width: 9%; aspect-ratio: 1; border-radius: 50%; background: linear-gradient(135deg, #d8dade, #6b6e73); box-shadow: 0 0 0 2px color-mix(in oklab, var(--accent) 55%, #000); }
  /* Cue mark on the platter edge, the dot a DJ watches while it spins. */
  .mark { position: absolute; left: 50%; top: 0.8%; width: 3px; height: 4.5%; margin-left: -1.5px; background: var(--text); border-radius: 2px; }
  .sheen {
    position: absolute; inset: 15%; border-radius: 50%; pointer-events: none;
    background: conic-gradient(from 20deg, transparent 0 6%, color-mix(in oklab, #fff 9%, transparent) 11%, transparent 17% 56%, color-mix(in oklab, #fff 6%, transparent) 61%, transparent 67%);
    -webkit-mask: radial-gradient(circle closest-side, transparent 0 40%, #000 41%); mask: radial-gradient(circle closest-side, transparent 0 40%, #000 41%);
  }
  .ring { position: absolute; inset: 9%; border-radius: 50%; border: 1px solid transparent; pointer-events: none; transition: border-color 160ms var(--ease-out); }
  .looping .ring, .held .ring { border-color: var(--accent); }
  :global([data-theme="daylight"]) .well, :global([data-theme="studio"]) .well { box-shadow: inset 0 0 0 1px var(--line), inset 0 6px 18px color-mix(in oklab, #000 18%, transparent); }

  /* Holiday: a peppermint label with a gold rim, on a record with a faint pine sheen. It turns
     with the record, so the stripes show the spin. */
  :global([data-theme="holiday"]) .record {
    background:
      radial-gradient(circle closest-side, transparent 0 34%, #050806 34.5% 36%, transparent 36.5% 70%, #060a08 70.3% 71%, transparent 71.3%),
      repeating-radial-gradient(circle at 50% 50%, #111a16 0 1px, #090f0c 1px 2.5px);
  }
  :global([data-theme="holiday"]) .label b { display: none; }
  :global([data-theme="holiday"]) .label {
    background:
      radial-gradient(circle at 50% 50%, transparent 0 60%, var(--accent) 61% 67%, transparent 68%),
      radial-gradient(circle at 50% 50%, var(--snow) 0 26%, transparent 27%),
      repeating-conic-gradient(from 0deg, var(--berry) 0 30deg, var(--snow) 30deg 60deg);
  }
  :global([data-theme="holiday"]) .spindle { box-shadow: 0 0 0 2px var(--accent); }
</style>
