<script lang="ts">
  // Holiday theme on the phone: snow that falls and stays lying on whatever has data-snow (the
  // navigation bar, the mini player, the big button). Tapping one knocks some of it off.
  // One canvas over the page, 30 frames a second, nothing at all while the app is hidden.
  import { onMount } from "svelte";

  let { still = false }: { still?: boolean } = $props();
  let canvas: HTMLCanvasElement;

  type Flake = { x: number; y: number; r: number; v: number; sway: number; at: number; puff?: number; vx?: number };
  type Ledge = { el: Element; x: number; y: number; w: number; round: number; h: Float32Array };
  const COL = 3;           // px per column of lying snow

  onMount(() => {
    const ctx = canvas.getContext("2d")!;
    const calm = still || matchMedia("(prefers-reduced-motion: reduce)").matches;
    let w = 0, h = 0, raf = 0, last = 0, looked = 0;
    const flakes: Flake[] = [], puffs: Flake[] = [];
    const kept = new WeakMap<Element, Float32Array>();
    let ledges: Ledge[] = [], snow = "#f4eedf";

    const flake = (y: number): Flake => {
      const near = Math.random() ** 1.6;
      return { x: Math.random() * (w + 40) - 20, y, r: 0.9 + near * 1.9, v: 26 + near * 46, sway: 6 + Math.random() * 12, at: Math.random() * 7 };
    };
    /** How high snow can lie at a column: uneven, and thin towards rounded ends. */
    const cap = (l: Ledge, i: number) => {
      const x = i * COL, edge = Math.min(x, l.w - x);
      const soft = l.round ? Math.min(1, Math.max(0, edge - l.round * 0.35) / (l.round * 1.1)) : 1;
      return (l.round ? 11 : 18) * (1 + 0.3 * Math.sin(x * 0.021 + l.w) + 0.14 * Math.sin(x * 0.067)) * Math.sqrt(soft);
    };
    const look = () => {
      snow = getComputedStyle(document.documentElement).getPropertyValue("--snow").trim() || snow;
      ledges = [...document.querySelectorAll("[data-snow]")].flatMap((el) => {
        const b = el.getBoundingClientRect();
        if (b.width < 40 || b.top <= 0 || b.top > h) return [];
        const n = Math.ceil(b.width / COL) + 1;
        const l: Ledge = { el, x: b.left, y: b.top, w: b.width, round: Math.min(b.height / 2, parseFloat(getComputedStyle(el).borderTopLeftRadius) || 0), h: kept.get(el)! };
        if (!l.h || l.h.length !== n) {
          l.h = new Float32Array(n);
          for (let i = 0; i < n; i++) l.h[i] = cap(l, i) * (calm ? 0.85 : 0.35);   // it was snowing before you came
          kept.set(el, l.h);
        }
        return [l];
      });
    };
    const size = () => {
      const d = Math.min(2, devicePixelRatio || 1);
      w = innerWidth; h = innerHeight;
      canvas.width = w * d; canvas.height = h * d;
      ctx.setTransform(d, 0, 0, d, 0, 0);
      look();
      if (calm) draw();
    };
    const land = (l: Ledge, x: number, r: number) => {
      const c = (x - l.x) / COL;
      for (let i = Math.max(0, Math.floor(c - 4)); i <= Math.min(l.h.length - 1, c + 4); i++) {
        const top = cap(l, i);
        if (top > 0) l.h[i] += r * 1.5 * Math.exp(-((i - c) ** 2) / 5) * Math.max(0, 1 - l.h[i] / top);
      }
    };
    const settle = (l: Ledge) => {   // steep edges slide until the drift is smooth
      for (let i = 1; i < l.h.length - 1; i++) l.h[i] += ((l.h[i - 1] + l.h[i + 1]) / 2 - l.h[i]) * 0.02;
    };
    function draw() {
      ctx.clearRect(0, 0, w, h);
      ctx.fillStyle = snow;
      for (const f of flakes) { ctx.globalAlpha = 0.35 + f.r * 0.18; ctx.beginPath(); ctx.arc(f.x + Math.sin(f.at) * f.sway, f.y, f.r, 0, 7); ctx.fill(); }
      for (const f of puffs) { ctx.globalAlpha = Math.max(0, f.puff!); ctx.beginPath(); ctx.arc(f.x, f.y, f.r, 0, 7); ctx.fill(); }
      ctx.globalAlpha = 1;
      for (const l of ledges) {
        ctx.beginPath();
        ctx.moveTo(l.x, l.y);
        for (let i = 0; i < l.h.length; i++) {
          // Follow the rounded corner, so the snow lies on it instead of floating above.
          const x = Math.min(l.w, i * COL), e = Math.min(x, l.w - x);
          const dip = e < l.round ? l.round - Math.sqrt(l.round ** 2 - (l.round - e) ** 2) : 0;
          ctx.lineTo(l.x + x, l.y + dip - l.h[i]);
        }
        for (let i = l.h.length - 1; i >= 0; i--) {
          const x = Math.min(l.w, i * COL), e = Math.min(x, l.w - x);
          const dip = e < l.round ? l.round - Math.sqrt(l.round ** 2 - (l.round - e) ** 2) : 0;
          ctx.lineTo(l.x + x, l.y + dip + Math.min(3, l.h[i] * 0.3) * (0.6 + 0.4 * Math.sin(x * 0.09)));
        }
        ctx.closePath();
        ctx.fill();
      }
    }
    const frame = (now: number) => {
      raf = requestAnimationFrame(frame);
      if (now - last < 31) return;
      const dt = Math.min(0.08, (now - last) / 1000);
      last = now;
      if (now - looked > 200) { looked = now; look(); for (const l of ledges) settle(l); }
      for (let i = 0; i < flakes.length; i++) {
        const f = flakes[i], was = f.y;
        f.y += f.v * dt;
        f.at += dt * 1.1;
        f.x += 5 * dt;
        const x = f.x + Math.sin(f.at) * f.sway;
        let down = f.y > h + 5;
        for (const l of ledges) {
          if (x < l.x || x > l.x + l.w) continue;
          const top = l.y - l.h[Math.round((x - l.x) / COL)];
          if (was <= top && f.y >= top) { land(l, x, f.r); down = true; break; }
        }
        if (down) flakes[i] = flake(-6);
      }
      for (let i = puffs.length - 1; i >= 0; i--) {
        const p = puffs[i];
        p.x += p.vx! * dt; p.y += p.v * dt; p.v += 260 * dt; p.puff! -= dt * 1.7;
        if (p.puff! <= 0) puffs.splice(i, 1);
      }
      draw();
    };
    const knock = (e: PointerEvent) => {
      const l = ledges.find((l) => l.el.contains(e.target as Node));
      if (!l) return;
      const c = (e.clientX - l.x) / COL;
      let fell = 0;
      for (let i = 0; i < l.h.length; i++) { const cut = l.h[i] * 0.8 * Math.exp(-((i - c) ** 2) / 70); l.h[i] -= cut; fell += cut; }
      for (let i = 0; i < Math.min(16, fell / 5); i++) {
        puffs.push({ x: e.clientX + (Math.random() - 0.5) * 44, y: l.y - 4, r: 0.8 + Math.random() * 1.8, v: -30 - Math.random() * 60, vx: (Math.random() - 0.5) * 90, sway: 0, at: 0, puff: 1 });
      }
    };

    size();
    addEventListener("resize", size);
    let watch: ReturnType<typeof setInterval> | undefined;
    if (calm) watch = setInterval(() => { look(); draw(); }, 1000);
    else {
      for (let i = 0, n = Math.round(Math.min(90, (w * h) / 5200)); i < n; i++) flakes.push(flake(Math.random() * h));
      document.addEventListener("pointerdown", knock);
      raf = requestAnimationFrame(frame);
    }
    return () => { cancelAnimationFrame(raf); clearInterval(watch); removeEventListener("resize", size); document.removeEventListener("pointerdown", knock); };
  });
</script>

<canvas bind:this={canvas} aria-hidden="true"></canvas>

<style>
  canvas { position: fixed; inset: 0; width: 100%; height: 100%; pointer-events: none; z-index: 12; }
</style>
