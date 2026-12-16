<script lang="ts">
  // The AI's hands. Each one glides to the control the engine is about to move (reaching a moment
  // early, like a DJ does), follows it while it moves, and works it with its fingers: the index
  // finger presses buttons and pads, fingers pinch round a knob, two fingers ride a fader, the
  // hand rocks on the record while scratching. While a song plays the hands keep time with it, a
  // small nod on every beat. A ripple marks each new touch. Targets come from the real mix plan.
  import { Spring } from "svelte/motion";
  import type { Board, Control } from "../board";

  let { board, host, reduce = false, t = 0 }: { board: Board; host: HTMLElement | undefined; reduce?: boolean; t?: number } = $props();

  type P = { x: number; y: number; r: number };
  const opts = { stiffness: 0.12, damping: 0.78 };
  const left = new Spring<P>({ x: -200, y: 400, r: 0 }, opts);
  const right = new Spring<P>({ x: 2400, y: 400, r: 0 }, opts);
  let taps = $state<{ id: number; x: number; y: number }[]>([]);
  let tapId = 0;
  let lastKey = { left: "", right: "" };
  let touchedAt = $state({ left: 0, right: 0 });

  // Coordination: a hand stays on a control for a moment instead of twitching between two that
  // change together, and lingers briefly after a move before going back to rest.
  const HOLD_MS = 650, LINGER_MS = 700;
  let held = $state<{ left: Control | null; right: Control | null }>({ left: null, right: null });
  const since = { left: 0, right: 0 }, idleAt = { left: 0, right: 0 };

  function settle(side: "left" | "right", raw: Control | null): Control | null {
    const now = performance.now(), cur = held[side];
    if (raw === cur) { idleAt[side] = 0; return cur; }
    if (raw === null) {
      if (!idleAt[side]) idleAt[side] = now;
      if (now - idleAt[side] < LINGER_MS) return cur;
    } else {
      idleAt[side] = 0;
      if (cur !== null && now - since[side] < HOLD_MS && raw !== "play" && raw !== "fx" && raw !== "pad") return cur;
    }
    since[side] = now;
    held[side] = raw;
    return raw;
  }

  // Where each control sits, measured once and kept until the deck changes size: measuring it
  // 30 times a second forced the browser to lay the page out again on every frame.
  let spots = new Map<string, { x: number; y: number; w: number } | null>();
  $effect(() => {
    const h = host;
    if (!h) return;
    const ro = new ResizeObserver(() => (spots = new Map()));
    ro.observe(h);
    const drop = () => (spots = new Map());
    window.addEventListener("resize", drop);
    const every = setInterval(drop, 2000);   // a title that wraps can move a control without a resize
    return () => { ro.disconnect(); window.removeEventListener("resize", drop); clearInterval(every); };
  });
  const songs = $derived(`${board.left.deck?.index ?? -1}|${board.right.deck?.index ?? -1}`);   // changes only on a new song
  $effect(() => {
    void songs;
    spots = new Map();
  });

  function center(sel: string): { x: number; y: number; w: number } | null {
    if (!host) return null;
    if (spots.has(sel)) return spots.get(sel)!;
    const el = host.querySelector<HTMLElement>(`[data-ctl="${sel}"]`);
    if (!el) return null;                // not drawn yet: measure again next time
    const a = el.getBoundingClientRect(), b = host.getBoundingClientRect();
    // The deck view may be scaled down to fit a short window: measured in screen pixels, drawn in its own.
    const z = host.offsetWidth ? b.width / host.offsetWidth : 1;
    const c = { x: (a.left - b.left + a.width / 2) / z, y: (a.top - b.top + a.height / 2) / z, w: a.width / z };
    spots.set(sel, c);
    return c;
  }

  function target(side: "left" | "right", c: Control | null): [P, string] | null {
    const s = side === "left" ? board.left : board.right;
    if (!s.deck) return null;
    const sg = side === "left" ? 1 : -1;
    if (c === "fx") {
      const p = center(`${side}-platter`);
      return p && [{ x: p.x + 60 * sg, y: p.y - 60, r: -14 * sg + (s.scratching ? Math.sin(s.elapsed * 13.8) * 12 : 0) }, `${side}-platter`];
    }
    if (c === "pad") {
      const p = center("pads");
      return p && [{ x: p.x + 30 * sg, y: p.y + 8, r: 8 * sg }, "pads"];
    }
    if (c === "gain") {
      const p = center(`${side}-gain`);
      return p && [{ x: p.x, y: p.y - 58 + (1 - s.values.gain) * 116, r: 6 * sg }, `${side}-gain`];
    }
    if (c === "xfade") {
      const p = center("xfade");
      return p && [{ x: p.x - 89 + 14 + board.crossfade * 150, y: p.y - 2, r: 10 * sg }, "xfade"];
    }
    if (c === "play") {
      const p = center(`${side}-play`);
      return p && [{ x: p.x, y: p.y - 6 + (s.pressing ? 5 : 0), r: 14 * sg }, `${side}-play`];
    }
    if (c === "pitch") {
      const p = center(`${side}-pitch`);
      const pct = (s.rate - 1) * 100;
      return p && [{ x: p.x, y: p.y + Math.max(-46, Math.min(46, (-pct / 8) * 46)) - 4, r: 18 * sg }, `${side}-pitch`];
    }
    if (c === "jog") {
      const p = center(`${side}-platter`);
      const ph = s.elapsed * Math.PI * 2 * 0.8;
      const R = 150;
      const a = (side === "left" ? -0.35 : Math.PI + 0.35) + Math.sin(ph) * 0.06;
      return p && [{ x: p.x + Math.cos(a) * R * 0.75, y: p.y + Math.sin(a) * R * 0.75, r: -20 * sg + Math.sin(ph) * 6 }, `${side}-platter`];
    }
    if (c) {
      // A knob: the wrist turns with it.
      const p = center(`${side}-${c}`);
      return p && [{ x: p.x, y: p.y - 6, r: (-135 + 135 * s.values[c]) * 0.3 }, `${side}-${c}`];
    }
    const p = center(`${side}-platter`);
    const R = (p?.w ?? 300) / 2;
    const ra = side === "left" ? 0.55 : Math.PI - 0.55;
    return p && [{ x: p.x + Math.cos(ra) * R * 0.86, y: p.y + Math.sin(ra) * R * 0.86, r: -24 * sg }, "rest"];
  }

  // Re-aim when the window or layout changes size, even while nothing is playing.
  let layout = $state(0);
  $effect(() => {
    if (!host) return;
    const ro = new ResizeObserver(() => layout++);
    ro.observe(host);
    return () => ro.disconnect();
  });

  $effect(() => {
    void layout;
    const hard = reduce ? { instant: true } : undefined;
    for (const side of ["left", "right"] as const) {
      const tg = target(side, settle(side, side === "left" ? board.focus.left : board.focus.right));
      if (!tg) continue;
      const [p, key] = tg;
      (side === "left" ? left : right).set(p, hard);
      if (key !== lastKey[side]) {
        lastKey[side] = key;
        if (key !== "rest") touchedAt[side] = performance.now();
        if (key !== "rest" && !reduce) {
          const id = ++tapId;
          taps = [...taps, { id, x: p.x, y: p.y }];
          setTimeout(() => (taps = taps.filter((x) => x.id !== id)), 700);
        }
      }
    }
  });

  // Finger pose per hand: how far each finger (index, middle, ring, pinky) curls (degrees), the
  // thumb's swing, and the beat nod (px). Poses follow the control; the groove follows the song.
  type Pose = { f: [number, number, number, number]; th: number; bob: number; press: number };
  function pose(side: "left" | "right"): Pose {
    const s = side === "left" ? board.left : board.right;
    const c = held[side];
    let f: [number, number, number, number] = [0, 0, 0, 0], th = 0, press = 0;
    if (c === "low" || c === "mid" || c === "high") { f = [8, 14, 34, 40]; th = 16; }          // a pinch round the knob
    else if (c === "gain" || c === "xfade" || c === "pitch") { f = [0, 0, 40, 48]; th = 10; } // two fingers on the cap
    else if (c === "play" || c === "pad") { f = [0, 30, 42, 50]; th = 6; }                    // the index finger points
    else if (c === "fx" || c === "jog") { f = [4, 6, 10, 14]; th = -6; }                      // flat on the record
    else { f = [10, 12, 16, 20]; th = -4; }                                                  // resting, loose
    if (c === "play" || c === "pad") {
      // The press: the fingertip goes down right after it arrives, and on pads with the beat.
      const since = performance.now() - touchedAt[side];
      press = since < 260 ? Math.sin((since / 260) * Math.PI) : 0;
      if (s.pressing) press = 1;
    }
    let bob = 0;
    if (!reduce && s.playing && s.deck) {
      const beat = (s.deck.bar_s || 2) / 4;
      const ph = (((t - (s.deck.phase0 ?? 0)) / beat) % 1 + 1) % 1;
      const pulse = Math.exp(-ph * 7);
      bob = (c === null ? 3.5 : 1.5) * pulse;
      if (c === null) {
        // Resting fingers tap along: ring and pinky lift on alternate beats.
        const k = Math.floor((t - (s.deck.phase0 ?? 0)) / beat) % 2;
        f = [f[0], f[1], f[2] - (k === 0 ? 14 * pulse : 0), f[3] - (k === 1 ? 14 * pulse : 0)];
      }
    }
    return { f, th, bob, press };
  }
  const lp = $derived(pose("left"));
  const rp = $derived(pose("right"));
  const lOn = $derived(!!board.left.deck), rOn = $derived(!!board.right.deck);
</script>

{#snippet hand(p: P, q: Pose, mirror: boolean, busy: boolean, id: string)}
  <svg class="hand" class:busy class:idle={!busy} viewBox="-70 -26 140 190" width="126" height="171" aria-hidden="true"
    style:transform={`translate(${p.x - 63}px, ${p.y - 9 + q.bob + q.press * 4}px) rotate(${p.r}deg) scaleX(${mirror ? -1 : 1})`}>
    <defs>
      <linearGradient id={`g-${id}`} x1="0" y1="0" x2="0" y2="1">
        <stop offset="0" class="s0" />
        <stop offset="1" class="s1" />
      </linearGradient>
    </defs>
    <g class="shadow" transform={`translate(${6 + q.press * 2} ${10 - q.press * 4})`}>
      <path d="M-22 44 Q-24 120 -8 150 L36 150 Q50 118 46 60 Z" />
    </g>
    <g fill={`url(#g-${id})`} class="skin">
      <!-- thumb swings from its root at the palm -->
      <g transform={`rotate(${q.th} -18 60)`}>
        <path d="M-20 70 Q-44 60 -52 40 Q-56 30 -48 27 Q-40 25 -34 36 Q-26 50 -14 54 Z" />
      </g>
      <!-- fingers curl from their knuckles (index, middle, ring, pinky); the index presses down -->
      <g transform={`rotate(${q.f[0]} 0 58) translate(0 ${q.press * 6})`}><rect x="-7" y="-14" width="14" height="76" rx="7" /></g>
      <g transform={`rotate(${4 + q.f[1]} 16 62)`}><rect x="9" y="-6" width="14" height="72" rx="7" /></g>
      <g transform={`rotate(${9 + q.f[2]} 31 66)`}><rect x="25" y="4" width="13" height="64" rx="6.5" /></g>
      <g transform={`rotate(${15 + q.f[3]} 46 70)`}><rect x="40" y="20" width="12" height="52" rx="6" /></g>
      <path d="M-20 48 Q-22 40 -10 38 L46 44 Q56 46 54 60 Q52 100 40 122 L-8 122 Q-22 100 -20 48 Z" />
      <rect x="-12" y="118" width="54" height="34" rx="6" class="cuff" />
    </g>
    <g class="joints">
      <path d="M-8 76 Q16 84 46 74" />
    </g>
    <rect x="-12" y="126" width="54" height="3" rx="1.5" class="band" />
    <circle class="tip" cx="0" cy={-8 + q.press * 6} r={4 + q.press * 1.5} />
  </svg>
{/snippet}

<div class="hands">
  {#each taps as tp (tp.id)}<span class="tap" style:left={`${tp.x}px`} style:top={`${tp.y}px`}></span>{/each}
  {#if lOn}{@render hand(left.current, lp, true, held.left !== null, "l")}{/if}
  {#if rOn}{@render hand(right.current, rp, false, held.right !== null, "r")}{/if}
</div>

<style>
  .hands { position: absolute; inset: 0; pointer-events: none; z-index: 3; overflow: hidden; }
  .hand { position: absolute; left: 0; top: 0; transform-origin: 63px 9px; overflow: visible; }
  .s0 { stop-color: color-mix(in oklab, var(--text) 16%, var(--panel)); stop-opacity: 0.92; }
  .s1 { stop-color: var(--panel); stop-opacity: 0.96; }
  .skin path, .skin rect { stroke: color-mix(in oklab, var(--text) 55%, transparent); stroke-width: 1.3; }
  .skin g { transition: transform 160ms cubic-bezier(0.16, 1, 0.3, 1); }
  .shadow path { fill: #000; opacity: 0.28; filter: blur(8px); }
  .cuff { fill: color-mix(in oklab, var(--text) 8%, var(--well)); }
  .joints path { fill: none; stroke: color-mix(in oklab, var(--text) 30%, transparent); stroke-width: 1; stroke-linecap: round; }
  .band { fill: color-mix(in oklab, var(--text) 30%, transparent); }
  .tip { fill: var(--muted); }
  .hand { transition: opacity 420ms ease-out; }
  .hand.idle { opacity: 0.35; }
  .hand.busy .band, .hand.busy .tip { fill: var(--accent); }
  .hand.busy .skin path, .hand.busy .skin rect { stroke: color-mix(in oklab, var(--accent) 70%, var(--text)); }
  /* Holiday: the hands wear berry gloves with a snow-white fur cuff and a gold trim. */
  :global([data-theme="holiday"]) .s0 { stop-color: var(--berry); stop-opacity: 0.95; }
  :global([data-theme="holiday"]) .s1 { stop-color: var(--berry-deep); stop-opacity: 0.97; }
  :global([data-theme="holiday"]) .skin path, :global([data-theme="holiday"]) .skin rect { stroke: color-mix(in oklab, var(--berry) 45%, var(--snow)); }
  :global([data-theme="holiday"]) .skin .cuff { fill: var(--snow); stroke: color-mix(in oklab, var(--snow) 70%, var(--muted)); }
  :global([data-theme="holiday"]) .joints path { stroke: color-mix(in oklab, var(--berry-deep) 60%, #000); }
  :global([data-theme="holiday"]) .band { fill: var(--accent); }
  :global([data-theme="holiday"]) .tip { fill: var(--snow); }
  .tap {
    position: absolute; width: 14px; height: 14px; margin: -7px 0 0 -7px; border-radius: 50%;
    border: 1.5px solid var(--accent); animation: ripple 700ms var(--ease-out) forwards;
  }
  @keyframes ripple { from { transform: scale(0.4); opacity: 1; } to { transform: scale(3.2); opacity: 0; } }
  @media (prefers-reduced-motion: reduce) {
    .skin g { transition: none; }
    .tap { animation: none; opacity: 0; }
  }
</style>
