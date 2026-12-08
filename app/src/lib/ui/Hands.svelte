<script lang="ts">
  // The AI's hands. Each one glides to the control the engine is about to move (reaching a moment
  // early, like a DJ does), follows it while it moves, and rocks on the platter while scratching.
  // A ripple marks each new touch. Targets come from the real mix plan.
  import { Spring } from "svelte/motion";
  import type { Board, Control } from "../board";

  let { board, host, reduce = false }: { board: Board; host: HTMLElement | undefined; reduce?: boolean } = $props();

  type P = { x: number; y: number; r: number };
  const opts = { stiffness: 0.12, damping: 0.78 };
  const left = new Spring<P>({ x: -200, y: 400, r: 0 }, opts);
  const right = new Spring<P>({ x: 2400, y: 400, r: 0 }, opts);
  let taps = $state<{ id: number; x: number; y: number }[]>([]);
  let tapId = 0;
  let lastKey = { left: "", right: "" };

  // Coordination: a hand stays on a control for a moment instead of twitching between two that
  // change together, and lingers briefly after a move before going back to rest.
  const HOLD_MS = 650, LINGER_MS = 700;
  let held = $state<{ left: Control | null; right: Control | null }>({ left: null, right: null });
  const since = { left: 0, right: 0 }, idleAt = { left: 0, right: 0 };

  function settle(side: "left" | "right", raw: Control | null): Control | null {
    const now = performance.now(), cur = held[side];
    if (raw === cur) { idleAt[side] = 0; return cur; }
    if (raw === null) {
      // Activity ended: linger, then rest.
      if (!idleAt[side]) idleAt[side] = now;
      if (now - idleAt[side] < LINGER_MS) return cur;
    } else {
      idleAt[side] = 0;
      // Already busy on something else: finish holding it first (play and fx cut in at once).
      if (cur !== null && now - since[side] < HOLD_MS && raw !== "play" && raw !== "fx") return cur;
    }
    since[side] = now;
    held[side] = raw;
    return raw;
  }

  function center(sel: string): { x: number; y: number } | null {
    if (!host) return null;
    const el = host.querySelector<HTMLElement>(`[data-ctl="${sel}"]`);
    if (!el) return null;
    const a = el.getBoundingClientRect(), b = host.getBoundingClientRect();
    return { x: a.left - b.left + a.width / 2, y: a.top - b.top + a.height / 2 };
  }

  function target(side: "left" | "right", c: Control | null): [P, string] | null {
    const s = side === "left" ? board.left : board.right;
    if (!s.deck) return null;
    if (c === "fx") {
      const p = center(`${side}-platter`);
      return p && [{ x: p.x + (side === "left" ? 60 : -60), y: p.y - 60, r: (side === "left" ? -14 : 14) + (s.scratching ? Math.sin(s.elapsed * 13.8) * 12 : 0) }, `${side}-platter`];
    }
    if (c === "gain") {
      const p = center(`${side}-gain`);
      return p && [{ x: p.x, y: p.y - 58 + (1 - s.values.gain) * 116, r: side === "left" ? 6 : -6 }, `${side}-gain`];
    }
    if (c === "xfade") {
      // The incoming deck's hand rides the crossfader cap across.
      const p = center("xfade");
      return p && [{ x: p.x - 89 + 14 + board.crossfade * 150, y: p.y - 2, r: side === "left" ? 10 : -10 }, "xfade"];
    }
    if (c === "play") {
      const p = center(`${side}-play`);
      return p && [{ x: p.x, y: p.y - 6 + (s.pressing ? 5 : 0), r: side === "left" ? 14 : -14 }, `${side}-play`];
    }
    if (c === "pitch") {
      const p = center(`${side}-pitch`);
      const pct = (s.rate - 1) * 100;
      return p && [{ x: p.x, y: p.y + Math.max(-46, Math.min(46, (-pct / 8) * 46)) - 4, r: side === "left" ? 18 : -18 }, `${side}-pitch`];
    }
    if (c === "jog") {
      // A beatmatch nudge: fingertip on the platter's rim, pushing it gently round.
      const p = center(`${side}-platter`);
      const ph = s.elapsed * Math.PI * 2 * 0.8;
      const R = 150;
      const a = (side === "left" ? -0.35 : Math.PI + 0.35) + Math.sin(ph) * 0.06;
      return p && [{ x: p.x + Math.cos(a) * R * 0.75, y: p.y + Math.sin(a) * R * 0.75, r: (side === "left" ? -20 : 20) + Math.sin(ph) * 6 }, `${side}-platter`];
    }
    if (c) {
      const p = center(`${side}-${c}`);
      return p && [{ x: p.x, y: p.y - 6, r: (-135 + 135 * s.values[c]) * 0.3 }, `${side}-${c}`];
    }
    // Resting: fingertips on the lower inner edge of its own record, out of the controls' way.
    const p = center(`${side}-platter`);
    const R = (host?.querySelector<HTMLElement>(`[data-ctl="${side}-platter"]`)?.offsetWidth ?? 300) / 2;
    const ra = side === "left" ? 0.55 : Math.PI - 0.55;
    return p && [{ x: p.x + Math.cos(ra) * R * 0.86, y: p.y + Math.sin(ra) * R * 0.86, r: side === "left" ? -24 : 24 }, "rest"];
  }

  $effect(() => {
    const hard = reduce ? { instant: true } : undefined;
    for (const side of ["left", "right"] as const) {
      const tg = target(side, settle(side, side === "left" ? board.focus.left : board.focus.right));
      if (!tg) continue;
      const [p, key] = tg;
      (side === "left" ? left : right).set(p, hard);
      if (key !== lastKey[side]) {
        lastKey[side] = key;
        if (key !== "rest" && !reduce) {
          const id = ++tapId;
          taps = [...taps, { id, x: p.x, y: p.y }];
          setTimeout(() => (taps = taps.filter((t) => t.id !== id)), 700);
        }
      }
    }
  });

  const lOn = $derived(!!board.left.deck), rOn = $derived(!!board.right.deck);
</script>

{#snippet hand(p: P, mirror: boolean, busy: boolean, id: string)}
  <svg class="hand" class:busy class:idle={!busy} viewBox="-70 -26 140 190" width="126" height="171" aria-hidden="true"
    style:transform={`translate(${p.x - 63}px, ${p.y - 9}px) rotate(${p.r}deg) scaleX(${mirror ? -1 : 1})`}>
    <defs>
      <linearGradient id={`g-${id}`} x1="0" y1="0" x2="0" y2="1">
        <stop offset="0" class="s0" />
        <stop offset="1" class="s1" />
      </linearGradient>
    </defs>
    <g class="shadow" transform="translate(6 10)">
      <path d="M-22 44 Q-24 120 -8 150 L36 150 Q50 118 46 60 Z" />
    </g>
    <g fill={`url(#g-${id})`} class="skin">
      <!-- thumb -->
      <path d="M-20 70 Q-44 60 -52 40 Q-56 30 -48 27 Q-40 25 -34 36 Q-26 50 -14 54 Z" />
      <!-- fingers: index (contact), middle, ring, pinky -->
      <rect x="-7" y="-14" width="14" height="76" rx="7" />
      <rect x="9" y="-6" width="14" height="72" rx="7" transform="rotate(4 16 62)" />
      <rect x="25" y="4" width="13" height="64" rx="6.5" transform="rotate(9 31 66)" />
      <rect x="40" y="20" width="12" height="52" rx="6" transform="rotate(15 46 70)" />
      <!-- palm -->
      <path d="M-20 48 Q-22 40 -10 38 L46 44 Q56 46 54 60 Q52 100 40 122 L-8 122 Q-22 100 -20 48 Z" />
      <!-- cuff -->
      <rect x="-12" y="118" width="54" height="34" rx="6" class="cuff" />
    </g>
    <g class="joints">
      <path d="M-5 12 h10 M-5 34 h10 M11 18 h10 M11 40 h10 M27 26 h9 M27 46 h9 M42 40 h8 M42 56 h8" />
      <path d="M-8 76 Q16 84 46 74" />
    </g>
    <rect x="-12" y="126" width="54" height="3" rx="1.5" class="band" />
    <circle class="tip" cx="0" cy="-8" r="4" />
  </svg>
{/snippet}

<div class="hands">
  {#each taps as t (t.id)}<span class="tap" style:left={`${t.x}px`} style:top={`${t.y}px`}></span>{/each}
  {#if lOn}{@render hand(left.current, true, held.left !== null, "l")}{/if}
  {#if rOn}{@render hand(right.current, false, held.right !== null, "r")}{/if}
</div>

<style>
  .hands { position: absolute; inset: 0; pointer-events: none; z-index: 3; overflow: hidden; }
  .hand { position: absolute; left: 0; top: 0; transform-origin: 63px 9px; overflow: visible; }
  .s0 { stop-color: color-mix(in oklab, var(--text) 16%, var(--panel)); stop-opacity: 0.92; }
  .s1 { stop-color: var(--panel); stop-opacity: 0.96; }
  .skin > * { stroke: color-mix(in oklab, var(--text) 55%, transparent); stroke-width: 1.3; }
  .shadow path { fill: #000; opacity: 0.28; filter: blur(8px); }
  .cuff { fill: color-mix(in oklab, var(--text) 8%, var(--well)); }
  .joints path { fill: none; stroke: color-mix(in oklab, var(--text) 30%, transparent); stroke-width: 1; stroke-linecap: round; }
  .band { fill: color-mix(in oklab, var(--text) 30%, transparent); }
  .tip { fill: var(--muted); }
  .hand { transition: opacity 420ms ease-out; }
  .hand.idle { opacity: 0.2; }
  .hand.busy .band, .hand.busy .tip { fill: var(--accent); }
  .hand.busy .skin > * { stroke: color-mix(in oklab, var(--accent) 70%, var(--text)); }
  .tap {
    position: absolute; width: 14px; height: 14px; margin: -7px 0 0 -7px; border-radius: 50%;
    border: 1.5px solid var(--accent); animation: ripple 700ms var(--ease-out) forwards;
  }
  @keyframes ripple { from { transform: scale(0.4); opacity: 1; } to { transform: scale(3.2); opacity: 0; } }
</style>
