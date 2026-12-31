<script lang="ts">
  // The midnight moment: "Happy New Year" and a burst of confetti, once a year, for about twenty
  // seconds. Clicks go straight through it, so the decks stay usable at the busiest moment of
  // the night. With reduced motion or light visuals only the words show.
  import { onMount } from "svelte";

  let { year, still = false }: { year: number; still?: boolean } = $props();
  let canvas: HTMLCanvasElement | undefined = $state();

  onMount(() => {
    const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const c = canvas;
    const ctx = c?.getContext("2d");
    if (reduce || still || !c || !ctx) return;
    const css = getComputedStyle(document.documentElement);
    const v = (n: string, f: string) => css.getPropertyValue(n).trim() || f;
    const colors = [v("--accent", "#e6b94f"), v("--snow", "#f4eedf"), v("--berry", "#a8333f"), v("--pine", "#3f8a5e"), "#f6dc8a"];
    const dpr = Math.min(2, devicePixelRatio || 1);
    const resize = () => {
      c.width = innerWidth * dpr;
      c.height = innerHeight * dpr;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };
    resize();
    addEventListener("resize", resize);

    type P = { x: number; y: number; vx: number; vy: number; r: number; vr: number; w: number; h: number; c: string; life: number };
    const parts: P[] = [];
    // Bursts from a few spots near the top, a second apart, like fireworks going up.
    const burst = (cx: number, cy: number, n: number) => {
      for (let i = 0; i < n; i++) {
        const a = Math.random() * Math.PI * 2;
        const s = 3 + Math.random() * 7;
        parts.push({
          x: cx, y: cy, vx: Math.cos(a) * s, vy: Math.sin(a) * s - 2,
          r: Math.random() * Math.PI, vr: (Math.random() - 0.5) * 0.3,
          w: 4 + Math.random() * 5, h: 2 + Math.random() * 3,
          c: colors[(Math.random() * colors.length) | 0], life: 1,
        });
      }
    };
    const spots = [[0.5, 0.3], [0.22, 0.25], [0.78, 0.25], [0.35, 0.18], [0.65, 0.18], [0.5, 0.22]];
    const timers = spots.map(([fx, fy], i) => setTimeout(() => burst(innerWidth * fx, innerHeight * fy, 90), i * 900));

    let raf = 0;
    let last = performance.now();
    const end = last + 20_000;
    const frame = (now: number) => {
      const dt = Math.min(2.5, (now - last) / 16.7);
      last = now;
      ctx.clearRect(0, 0, innerWidth, innerHeight);
      const fade = Math.max(0, Math.min(1, (end - now) / 3000));
      for (let i = parts.length - 1; i >= 0; i--) {
        const p = parts[i];
        p.vx *= 0.985 ** dt;
        p.vy = p.vy * 0.985 ** dt + 0.12 * dt;     // air, then gravity
        p.x += p.vx * dt;
        p.y += p.vy * dt;
        p.r += p.vr * dt;
        if (p.y > innerHeight + 20) { parts.splice(i, 1); continue; }
        ctx.save();
        ctx.globalAlpha = fade;
        ctx.translate(p.x, p.y);
        ctx.rotate(p.r);
        ctx.scale(1, Math.cos(p.r * 3));            // a flake turning over as it falls
        ctx.fillStyle = p.c;
        ctx.fillRect(-p.w / 2, -p.h / 2, p.w, p.h);
        ctx.restore();
      }
      if (now < end) raf = requestAnimationFrame(frame);
      else ctx.clearRect(0, 0, innerWidth, innerHeight);
    };
    raf = requestAnimationFrame(frame);
    return () => {
      cancelAnimationFrame(raf);
      timers.forEach(clearTimeout);
      removeEventListener("resize", resize);
    };
  });
</script>

<div class="celebrate" aria-live="polite">
  <canvas bind:this={canvas}></canvas>
  <div class="banner">
    <span class="year mono">{year}</span>
    <span class="words">Happy New Year</span>
  </div>
</div>

<style>
  .celebrate { position: fixed; inset: 0; pointer-events: none; z-index: 40; }
  canvas { position: absolute; inset: 0; width: 100%; height: 100%; }
  .banner {
    position: absolute; left: 50%; top: 124px; transform: translateX(-50%);
    display: grid; justify-items: center; gap: 2px; padding: 14px 34px 16px;
    background: color-mix(in oklab, var(--panel) 92%, transparent); border: 1px solid var(--accent); border-radius: var(--radius);
    animation: rise 900ms var(--ease-out) both, leave 1200ms var(--ease-out) 20.5s forwards;
  }
  .year { font-size: 44px; font-weight: 600; color: var(--accent); letter-spacing: 0.02em; line-height: 1.05; }
  .words { font-size: 15px; font-weight: 600; letter-spacing: 0.01em; }
  @keyframes rise { from { opacity: 0; transform: translate(-50%, 10px) scale(0.97); } }
  @keyframes leave { to { opacity: 0; transform: translate(-50%, -6px); } }
</style>
