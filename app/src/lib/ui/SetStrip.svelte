<script lang="ts">
  import { canvasScale } from "./screen";
  import { color } from "../colors";
  // The whole night on one line: each song's loudness envelope (times its fader) in two lanes like
  // the two decks, transitions as ticks, the playhead, and click-to-jump.
  import type { Timeline } from "../engine";
  import { envAt } from "../board";

  let { tl, t, ready = [], onseek, height = 64 }: { tl: Timeline; t: number; ready?: number[]; onseek?: (t: number) => void; height?: number } = $props();
  let canvas = $state<HTMLCanvasElement>();
  let width = $state(0);
  const H = $derived(height);

  const css = color;

  // The envelope only changes with the plan, so draw it once per plan and width.
  let base: HTMLCanvasElement | null = null;
  let baseKey = "";

  function drawBase(W: number, Hp: number, dpr: number): HTMLCanvasElement {
    const c = document.createElement("canvas");
    c.width = W; c.height = Hp;
    const g = c.getContext("2d")!;
    const text = css("--text"), accent = css("--accent"), line = css("--line");
    const D = Math.max(1, tl.duration);
    const lane = (Hp - 4 * dpr) / 2;
    g.fillStyle = line;
    g.fillRect(0, Math.round(Hp / 2), W, Math.max(1, dpr / 2));
    for (const d of tl.decks) {
      const y0 = d.index % 2 === 0 ? 0 : Hp / 2 + 2 * dpr;
      for (const b of d.bars) {
        const x0 = (b[0] / D) * W, x1 = Math.max(x0 + 1, (b[1] / D) * W);
        const gmid = envAt(d.env.gain, (b[0] + b[1]) / 2, 1);
        const h = Math.max(dpr, b[2] * gmid * (lane - 2 * dpr));
        g.fillStyle = text;
        g.globalAlpha = 0.28;
        g.fillRect(x0, d.index % 2 === 0 ? y0 + lane - h : y0, x1 - x0, h);
        if (b[5] > 0.35 && gmid > 0.2) {
          g.fillStyle = accent;
          g.globalAlpha = 0.55;
          g.fillRect(x0, d.index % 2 === 0 ? y0 + lane - 2 * dpr : y0, x1 - x0, 2 * dpr);
        }
      }
    }
    g.globalAlpha = 1;
    for (const x of tl.transitions) {
      const px = Math.round((x.start / D) * W);
      g.fillStyle = accent;
      g.globalAlpha = 0.85;
      g.fillRect(px, 0, Math.max(1, dpr), Hp);
    }
    g.globalAlpha = 1;
    return c;
  }

  $effect(() => {
    const c = canvas;
    if (!c || !width) return;
    const dpr = canvasScale();
    const W = Math.round(width * dpr), Hp = Math.round(H * dpr);
    if (c.width !== W || c.height !== Hp) { c.width = W; c.height = Hp; }
    const key = `${W}:${tl.duration}:${tl.decks.length}:${tl.transitions.length}:${document.documentElement.style.getPropertyValue("--accent")}`;
    if (!base || key !== baseKey) { base = drawBase(W, Hp, dpr); baseKey = key; }
    const g = c.getContext("2d")!;
    g.clearRect(0, 0, W, Hp);
    const px = (Math.min(Math.max(t, 0), tl.duration) / Math.max(1, tl.duration)) * W;
    g.drawImage(base, 0, 0);
    // Songs not rendered yet: hatched, so you can see where a jump is instant and where it waits.
    const D = Math.max(1, tl.duration);
    for (const d of tl.decks) {
      if (ready.includes(d.index)) continue;
      const x0 = (d.start / D) * W, x1 = (d.end / D) * W;
      const y0 = d.index % 2 === 0 ? 0 : Hp / 2, h = Hp / 2;
      g.save();
      g.beginPath(); g.rect(x0, y0, x1 - x0, h); g.clip();
      g.fillStyle = css("--well");
      g.globalAlpha = 0.6;
      g.fillRect(x0, y0, x1 - x0, h);
      g.globalAlpha = 0.5;
      g.strokeStyle = css("--muted");
      g.lineWidth = dpr;
      for (let x = x0 - h; x < x1; x += 6 * dpr) { g.beginPath(); g.moveTo(x, y0 + h); g.lineTo(x + h, y0); g.stroke(); }
      g.restore();
    }
    // What has played sits behind a veil.
    g.fillStyle = css("--well");
    g.globalAlpha = 0.55;
    g.fillRect(0, 0, px, Hp);
    g.globalAlpha = 1;
    g.fillStyle = css("--text");
    g.fillRect(Math.round(px - dpr), 0, Math.round(2 * dpr), Hp);
  });

  function click(e: MouseEvent) {
    const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
    onseek?.(Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * tl.duration);
  }
</script>

<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
<div class="strip" style:height={`${H}px`} bind:clientWidth={width} onclick={click} title="Jump to a point in the set">
  <canvas bind:this={canvas} style:height={`${H}px`}></canvas>
</div>

<style>
  .strip { position: relative; height: auto; background: var(--well); border-radius: var(--radius-sm); overflow: hidden; cursor: pointer; box-shadow: inset 0 0 0 1px var(--line); }
  canvas { position: absolute; left: 0; top: 0; width: 100%; display: block; }
</style>
