<script lang="ts">
  // The AI's hands, seen from above like a DJ's over the gear. Each hand glides to the control the
  // engine is about to move (a moment early, like a DJ does) and puts a fingertip on the part that
  // actually moves: the knob's pointer, the fader cap, the crossfader cap, the tempo cap, the play
  // button, the pad the AI is playing, the record. The cap positions are read from the real layout,
  // so the finger stays on the cap at any window size. The shadow tells the height: wide and soft
  // while a hand hovers, tight when a finger is on the control. Targets come from the real mix plan.
  import { Spring } from "svelte/motion";
  import type { Board, Control } from "../board";

  let { board, host, reduce = false, t = 0 }: { board: Board; host: HTMLElement | undefined; reduce?: boolean; t?: number } = $props();

  type Side = "left" | "right";
  type P = { x: number; y: number; r: number };
  // Pose: curl of index, middle, ring, pinky (0 straight, 1 curled under), thumb curl and swing,
  // and lift (0 touching, 1 hovering).
  type Pose = { c0: number; c1: number; c2: number; c3: number; tc: number; ta: number; h: number };
  const POSES: Record<string, Pose> = {
    point: { c0: 0, c1: 0.7, c2: 0.82, c3: 0.88, tc: 0.55, ta: 14, h: 0.08 },
    slide: { c0: 0, c1: 0.06, c2: 0.62, c3: 0.74, tc: 0.45, ta: 8, h: 0.06 },
    pinch: { c0: 0.12, c1: 0.42, c2: 0.66, c3: 0.76, tc: 0.25, ta: 30, h: 0.06 },
    flat: { c0: 0, c1: 0, c2: 0.04, c3: 0.1, tc: 0.1, ta: -6, h: 0.02 },
    rest: { c0: 0.3, c1: 0.34, c2: 0.4, c3: 0.46, tc: 0.35, ta: 2, h: 1 },
  };
  const poseOf = (c: Control | null) =>
    c === "low" || c === "mid" || c === "high" ? "pinch"
    : c === "gain" || c === "xfade" || c === "pitch" ? "slide"
    : c === "filter" ? "pinch"
    : c === "play" || c === "pad" || c === "echo" || c === "roll" || c === "scratch" || c === "tape" ? "point"
    : c === "fx" || c === "jog" ? "flat" : "rest";

  const isButton = (c: Control | null) => c === "pad" || c === "echo" || c === "roll" || c === "scratch" || c === "tape";
  const move = { stiffness: 0.12, damping: 0.8 };
  const hands = {
    left: { at: new Spring<P>({ x: -300, y: 900, r: 0 }, move), pose: new Spring<Pose>(POSES.rest, { stiffness: 0.2, damping: 0.85 }) },
    right: { at: new Spring<P>({ x: 3000, y: 900, r: 0 }, move), pose: new Spring<Pose>(POSES.rest, { stiffness: 0.2, damping: 0.85 }) },
  };
  let taps = $state<{ id: number; x: number; y: number }[]>([]);
  let tapId = 0;
  const lastKey: Record<Side, string> = { left: "", right: "" };
  let touchedAt = $state({ left: 0, right: 0 });

  // Coordination: a hand stays on a control for a moment instead of twitching between two that
  // change together, and lingers briefly after a move before going back to rest.
  const HOLD_MS = 650, LINGER_MS = 700;
  let held = $state<{ left: Control | null; right: Control | null }>({ left: null, right: null });
  const since = { left: 0, right: 0 }, idleAt = { left: 0, right: 0 };

  function settle(side: Side, raw: Control | null): Control | null {
    const now = performance.now(), cur = held[side];
    if (raw === cur) { idleAt[side] = 0; return cur; }
    if (raw === null) {
      if (!idleAt[side]) idleAt[side] = now;
      if (now - idleAt[side] < LINGER_MS) return cur;
    } else {
      idleAt[side] = 0;
      if (cur !== null && now - since[side] < HOLD_MS && raw !== "play" && raw !== "fx" && !isButton(raw) && raw !== "filter") return cur;
    }
    since[side] = now;
    held[side] = raw;
    return raw;
  }

  // Where each control sits, measured once and kept until the layout changes: measuring 30 times
  // a second would make the browser lay the page out again on every frame. Moving parts (caps,
  // pointers) are worked out from the control's box and its value, never measured.
  type R = { x: number; y: number; w: number; h: number };
  let spots = new Map<string, R | null>();
  let layout = $state(0);
  $effect(() => {
    const h = host;
    if (!h) return;
    const drop = () => { spots = new Map(); layout++; };
    const ro = new ResizeObserver(drop);
    ro.observe(h);
    window.addEventListener("resize", drop);
    const every = setInterval(() => (spots = new Map()), 2000);   // a title that wraps can move a control
    return () => { ro.disconnect(); window.removeEventListener("resize", drop); clearInterval(every); };
  });
  const songs = $derived(`${board.left.deck?.index ?? -1}|${board.right.deck?.index ?? -1}`);
  $effect(() => { void songs; spots = new Map(); });

  function box(sel: string, cache = true): R | null {
    if (!host) return null;
    if (cache && spots.has(sel)) return spots.get(sel)!;
    const el = host.querySelector<HTMLElement | SVGElement>(sel);
    if (!el) return null;
    const a = el.getBoundingClientRect(), b = host.getBoundingClientRect();
    // The deck view may be scaled down to fit a short window: measured in screen pixels, drawn in its own.
    const z = host.offsetWidth ? b.width / host.offsetWidth : 1;
    const r = { x: (a.left - b.left) / z, y: (a.top - b.top) / z, w: a.width / z, h: a.height / z };
    if (cache) spots.set(sel, r);
    return r;
  }
  const ctl = (id: string, inner = "") => box(`[data-ctl="${id}"]${inner ? " " + inner : ""}`);
  const clamp = (v: number, a = 0, b = 1) => Math.max(a, Math.min(b, v));

  /** The point the index fingertip goes to, and the wrist's turn (degrees). */
  function target(side: Side, c: Control | null): [P, string] | null {
    const s = side === "left" ? board.left : board.right;
    if (!s.deck) return null;
    const sg = side === "left" ? 1 : -1;
    if (c === "low" || c === "mid" || c === "high") {
      const k = ctl(`${side}-${c}`, "svg");
      if (!k) return null;
      // Fingertip on the knob's pointer, the wrist turning with it.
      const a = ((-135 + 135 * clamp(s.values[c])) * Math.PI) / 180, R = k.w * 0.26;
      return [{ x: k.x + k.w / 2 + Math.sin(a) * R, y: k.y + k.h / 2 - Math.cos(a) * R, r: (a * 180) / Math.PI * 0.3 + 6 * sg }, `${side}-${c}`];
    }
    if (c === "gain") {
      const f = ctl(`${side}-gain`);
      if (!f) return null;
      const ch = 22;
      return [{ x: f.x + f.w / 2, y: f.y + ch / 2 + (1 - clamp(s.values.gain)) * (f.h - ch) - 3, r: 4 * sg }, `${side}-gain`];
    }
    if (c === "xfade") {
      const x = ctl("xfade", ".rail");
      if (!x) return null;
      return [{ x: x.x + 14 + clamp(board.crossfade) * (x.w - 28), y: x.y + x.h / 2 - 3, r: 12 * sg }, "xfade"];
    }
    if (c === "pitch") {
      const p = ctl(`${side}-pitch`);
      if (!p) return null;
      const pt = (p.h - 20) / 2, pv = clamp(-((s.rate - 1) * 100) / 8, -1, 1);
      return [{ x: p.x + p.w / 2, y: p.y + pt + 10 + pt * pv - 3, r: 16 * sg }, `${side}-pitch`];
    }
    if (c === "play") {
      const p = ctl(`${side}-play`);
      if (!p) return null;
      return [{ x: p.x + p.w / 2, y: p.y + p.h / 2 - 2, r: 10 * sg }, `${side}-play`];
    }
    if (c === "pad") {
      const p = box('[data-ctl="ai-pad"]', false) ?? ctl("pads");
      if (!p) return null;
      return [{ x: p.x + p.w / 2, y: p.y + p.h / 2, r: 6 * sg }, "pad"];
    }
    if (c === "filter") {
      // On the slider's thumb, riding it along.
      const f = ctl("fx-filter");
      if (!f) return null;
      return [{ x: f.x + 7 + ((clamp(board.desk.filter, -1, 1) + 1) / 2) * (f.w - 14), y: f.y + f.h / 2, r: 8 * sg }, "fx-filter"];
    }
    if (isButton(c)) {
      // The same effect has a Live FX button and a pad: the left hand takes one, the right the other.
      const n = board.desk.roll?.beats;
      const ids = c === "echo" ? ["fx-echo", "pad-throw"]
        : c === "roll" ? (n ? [`fx-roll-${n}`, `pad-${{ 0.25: "s16", 0.5: "s8", 1: "s4", 2: "s2" }[n]}`] : [])
        : c === "scratch" ? ["fx-scratch", "pad-baby"] : ["pad-tape"];
      if (side === "right") ids.reverse();
      for (const id of ids) {
        const p = ctl(id);
        if (p?.w) return [{ x: p.x + p.w / 2, y: p.y + p.h / 2, r: 6 * sg }, id];
      }
      return null;
    }
    const pl = ctl(`${side}-platter`);
    if (!pl) return null;
    const cx = pl.x + pl.w / 2, cy = pl.y + pl.h / 2, R = Math.min(pl.w, pl.h) / 2;
    if (c === "fx" || c === "jog") {
      // Flat on the record towards the mixer side; a scratch rocks it back and forth.
      const rock = c === "fx" && s.scratching ? Math.sin(s.elapsed * 13.8) * 0.22 : c === "jog" ? Math.sin(s.elapsed * 5) * 0.05 : 0;
      const a = (side === "left" ? -0.5 : Math.PI + 0.5) + rock * sg;
      return [{ x: cx + Math.cos(a) * R * 0.62, y: cy + Math.sin(a) * R * 0.62, r: -18 * sg + rock * 40 }, `${side}-platter`];
    }
    // Fingertips resting on the outer rim of the jog, the hand hanging off its far side.
    const a = side === "left" ? Math.PI * 0.86 : Math.PI * 0.14;
    return [{ x: cx + Math.cos(a) * R * 0.9, y: cy + Math.sin(a) * R * 0.9, r: 14 * sg }, "rest"];
  }

  $effect(() => {
    void layout;
    const hard = reduce ? { instant: true } : undefined;
    for (const side of ["left", "right"] as const) {
      const c = settle(side, side === "left" ? board.focus.left : board.focus.right);
      const tg = target(side, c);
      if (!tg) continue;
      const [p, key] = tg;
      hands[side].at.set(p, hard);
      hands[side].pose.set(POSES[poseOf(c)], hard);
      if (key !== lastKey[side]) {
        lastKey[side] = key;
        if (key !== "rest") touchedAt[side] = performance.now();
        if (key !== "rest" && !reduce) {
          const id = ++tapId;
          taps = [...taps, { id, x: p.x, y: p.y }];
          setTimeout(() => (taps = taps.filter((x) => x.id !== id)), 600);
        }
      }
    }
  });

  // Beat: the hand nods on every beat of its own song, resting fingers tap along. The press: the
  // fingertip goes down right after it arrives on a button, and stays down while the engine presses.
  function live(side: Side) {
    const s = side === "left" ? board.left : board.right;
    const c = held[side];
    let press = 0, nod = 0, tap = [0, 0];
    if (c !== "play" && c !== "pad" && board.hold[side]) press = c === "filter" ? 0.6 : 1;
    if (c === "play" || c === "pad") {
      const ms = performance.now() - touchedAt[side];
      press = ms < 280 ? Math.sin((ms / 280) * Math.PI) : 0;
      if (s.pressing) press = 1;
    }
    if (!reduce && s.playing && s.deck) {
      const beat = (s.deck.bar_s || 2) / 4;
      const x = (t - (s.deck.phase0 ?? 0)) / beat;
      const pulse = Math.exp((((x % 1) + 1) % 1) * -7);
      nod = (c === null ? 3 : 1.2) * pulse;
      if (c === null) tap = Math.floor(x) % 2 === 0 ? [0.25 * pulse, 0] : [0, 0.25 * pulse];
    }
    return { press, nod, tap };
  }
  const lv = $derived(live("left"));
  const rv = $derived(live("right"));

  // The hand, drawn as a right hand with fingers up and the wrist at the bottom. Units are pixels
  // at scale 1. Index knuckle at (4, 68); fingers are capsules that shorten as they curl under.
  const FINGERS = [
    { k: [4, 68], L: 66, w: 15, a: -4 },    // index
    { k: [21, 64], L: 72, w: 16, a: 0 },    // middle
    { k: [37, 68], L: 66, w: 15, a: 4 },    // ring
    { k: [51, 77], L: 52, w: 13, a: 10 },   // pinky
  ] as const;
  const len = (L: number, c: number) => L * (1 - 0.58 * c);
  function tip(q: Pose) {
    const f = FINGERS[0], l = len(f.L, q.c0), a = (f.a * Math.PI) / 180;
    return [f.k[0] + Math.sin(a) * l, f.k[1] - Math.cos(a) * l];
  }

  const scale = $derived.by(() => {
    void layout;
    const p = ctl("left-platter") ?? ctl("right-platter");
    return p ? clamp(Math.min(p.w, p.h) / 280, 0.66, 1) : 0.8;
  });
  const lOn = $derived(!!board.left.deck), rOn = $derived(!!board.right.deck);
</script>

{#snippet hand(side: Side, p: P, q: Pose, v: { press: number; nod: number; tap: number[] })}
  {@const m = side === "left" ? -1 : 1}
  {@const [tx, ty] = tip(q)}
  {@const lift = clamp(q.h - v.press * 0.1, 0, 1)}
  {@const k = scale * (1 + lift * 0.05 - v.press * 0.02)}
  {@const place = `translate(${p.x} ${p.y + v.nod + v.press * 2}) rotate(${p.r}) scale(${k * m} ${k}) translate(${-tx} ${-ty})`}
  {@const busy = held[side] !== null}
  <g class="hand" class:busy class:idle={!busy}>
    <!-- Shadow: offset and softness follow the lift, so a touch reads as a touch. -->
    <g class="shade" style:filter={`brightness(0) blur(${2 + lift * 7}px)`} style:opacity={0.55 - lift * 0.2}
       transform={`translate(${5 + lift * 14} ${8 + lift * 20})`}>
      <use href={`#mydj-hand-${side}`} transform={place} />
    </g>
    <g transform={place}><g id={`mydj-hand-${side}`}>
      <defs>
        <linearGradient id={`skin-${side}`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" class="s0" />
          <stop offset="1" class="s1" />
        </linearGradient>
        <linearGradient id={`sleeve-${side}`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" class="sl0" />
          <stop offset="1" class="sl1" />
        </linearGradient>
      </defs>
      <!-- sleeve, fading out towards the bottom -->
      <path class="sleeve" fill={`url(#sleeve-${side})`} d="M-4 142 L58 142 L62 196 L-8 196 Z" />
      <g class="skin" fill={`url(#skin-${side})`}>
        <!-- thumb: swings in from its root by the wrist, curls under -->
        <g transform={`translate(-2 118) rotate(${-40 + q.ta})`}>
          <rect x="-9" y={-len(62, q.tc)} width="18" height={len(62, q.tc) + 14} rx="9" />
          {#if q.tc < 0.5}<rect class="nail" x="-5" y={-len(62, q.tc) + 3} width="10" height="11" rx="5" />{/if}
        </g>
        {#each FINGERS as f, i}
          {@const c = [q.c0, q.c1, q.c2 + v.tap[0], q.c3 + v.tap[1]][i]}
          {@const l = len(f.L, c)}
          <g transform={`translate(${f.k[0]} ${f.k[1]}) rotate(${f.a})`}>
            <rect x={-f.w / 2} y={-l} width={f.w} height={l + 12} rx={f.w / 2} />
            <path class="crease" d={`M${-f.w * 0.28} ${-l * 0.36} h${f.w * 0.56} M${-f.w * 0.3} ${-l * 0.68} h${f.w * 0.6}`} />
            {#if c < 0.45}<rect class="nail" x={-f.w * 0.32} y={-l + 3} width={f.w * 0.64} height={Math.min(12, l * 0.2)} rx={f.w * 0.32} />{/if}
          </g>
        {/each}
        <!-- back of the hand -->
        <path d="M-6 66 C-9 92 -7 120 2 146 L54 146 C62 122 64 98 60 78 C58 70 52 66 44 66 L6 60 C-1 60 -5 62 -6 66 Z" />
      </g>
      <path class="knuckles" d="M-2 74 Q12 68 24 70 Q36 70 56 82" />
      <path class="tendon" d="M6 80 L12 132 M22 78 L24 134 M38 82 L36 134" />
      <rect class="band" x="-4" y="140" width="62" height="5" rx="2" />
      <circle class="tip" cx={tx} cy={ty + 6} r={busy ? 3 : 0} />
    </g></g>
  </g>
{/snippet}

<div class="hands">
  {#each taps as tp (tp.id)}<span class="tap" style:left={`${tp.x}px`} style:top={`${tp.y}px`}></span>{/each}
  <svg class="layer" aria-hidden="true">
    {#if lOn}{@render hand("left", hands.left.at.current, hands.left.pose.current, lv)}{/if}
    {#if rOn}{@render hand("right", hands.right.at.current, hands.right.pose.current, rv)}{/if}
  </svg>
</div>

<style>
  .hands { position: absolute; inset: 0; pointer-events: none; z-index: 3; overflow: hidden; }
  .layer { position: absolute; inset: 0; width: 100%; height: 100%; overflow: visible; }
  .hand { transition: opacity 400ms ease-out; }
  .hand.idle { opacity: 0.6; }
  /* A matte glove: lit from above, a hairline edge, the fingernails a step lighter. */
  .s0 { stop-color: color-mix(in oklab, var(--text) 24%, var(--panel)); }
  .s1 { stop-color: color-mix(in oklab, var(--text) 9%, var(--panel)); }
  .sl0 { stop-color: color-mix(in oklab, var(--text) 6%, var(--well)); stop-opacity: 1; }
  .sl1 { stop-color: var(--well); stop-opacity: 0; }
  .skin rect, .skin path { stroke: color-mix(in oklab, var(--text) 30%, transparent); stroke-width: 1; }
  .skin .nail { fill: color-mix(in oklab, var(--text) 30%, var(--panel)); stroke: none; }
  .crease, .knuckles, .tendon { fill: none; stroke: color-mix(in oklab, var(--bg) 55%, transparent); stroke-width: 1; stroke-linecap: round; }
  .skin .crease { fill: none; stroke: color-mix(in oklab, var(--bg) 55%, transparent); }
  .tendon { opacity: 0.6; }
  .sleeve { stroke: none; }
  .band { fill: color-mix(in oklab, var(--text) 22%, var(--panel)); }
  .tip { fill: var(--accent); }
  .hand.busy .band { fill: var(--accent); }
  /* Holiday: berry gloves with a snow-white cuff. */
  :global([data-theme="holiday"]) .s0 { stop-color: var(--berry); }
  :global([data-theme="holiday"]) .s1 { stop-color: var(--berry-deep); }
  :global([data-theme="holiday"]) .skin rect, :global([data-theme="holiday"]) .skin path { stroke: color-mix(in oklab, var(--berry) 45%, var(--snow)); }
  :global([data-theme="holiday"]) .skin .nail { fill: color-mix(in oklab, var(--berry) 70%, var(--snow)); }
  :global([data-theme="holiday"]) .band { fill: var(--snow); }
  :global([data-theme="holiday"]) .tip { fill: var(--snow); }
  .tap {
    position: absolute; width: 12px; height: 12px; margin: -6px 0 0 -6px; border-radius: 50%;
    border: 1px solid color-mix(in oklab, var(--text) 50%, transparent); animation: ripple 600ms var(--ease-out) forwards;
  }
  @keyframes ripple { from { transform: scale(0.5); opacity: 1; } to { transform: scale(2.6); opacity: 0; } }
  @media (prefers-reduced-motion: reduce) { .tap { animation: none; opacity: 0; } }
</style>
