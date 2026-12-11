<script lang="ts">
  // What is coming out of the speakers, live: a spectrogram that scrolls left (low notes at the
  // bottom, highs on top, brighter is louder) with the current level of each band on the right.
  // Read from the player about 30 times a second while the set plays; still when it is paused.
  import { engine } from "../engine";
  import { app } from "../state.svelte";

  let { height = 56 }: { height?: number } = $props();
  let canvas = $state<HTMLCanvasElement>();
  let ok = $state(true);

  $effect(() => {
    const c = canvas;
    if (!c) return;
    const g = c.getContext("2d");
    if (!g) return;
    const css = getComputedStyle(document.documentElement);
    const accent = css.getPropertyValue("--accent").trim() || "#ff6a2b";
    const well = css.getPropertyValue("--well").trim() || "#0a0b0d";
    let raf = 0, last = 0, busy = false, stopped = false;
    const BAR_W = 36;                       // the live bars on the right
    const tick = async (now: number) => {
      if (stopped) return;
      raf = requestAnimationFrame(tick);
      if (now - last < 33 || busy || !app.playing) return;
      last = now;
      busy = true;
      let db: number[] | undefined;
      try {
        db = await engine.bands();
      } catch {
        ok = false;                         // an older player without the analyzer: hide
        stopped = true;
        return;
      } finally {
        busy = false;
      }
      if (!Array.isArray(db) || !db.length) return;
      const w = c.width, h = c.height, n = db.length;
      const sw = w - BAR_W - 4;
      // Scroll the spectrogram one column left, then draw the newest column.
      g.drawImage(c, 2, 0, sw - 2, h, 0, 0, sw - 2, h);
      const bh = h / n;
      for (let i = 0; i < n; i++) {
        const v = Math.max(0, Math.min(1, (db[i] + 66) / 54));   // -66 dB..-12 dB
        g.fillStyle = well;
        g.fillRect(sw - 2, h - (i + 1) * bh, 2, bh + 0.5);
        g.globalAlpha = v * v;
        g.fillStyle = accent;
        g.fillRect(sw - 2, h - (i + 1) * bh, 2, bh + 0.5);
        g.globalAlpha = 1;
      }
      g.fillStyle = well;
      g.fillRect(sw, 0, w - sw, h);
      for (let i = 0; i < n; i++) {
        const v = Math.max(0, Math.min(1, (db[i] + 66) / 54));
        g.globalAlpha = 0.35 + 0.65 * v;
        g.fillStyle = accent;
        g.fillRect(sw + 4 + v * 0, h - (i + 1) * bh + 0.5, Math.max(1, v * BAR_W), bh - 1);
      }
      g.globalAlpha = 1;
    };
    g.fillStyle = well;
    g.fillRect(0, 0, c.width, c.height);
    raf = requestAnimationFrame(tick);
    return () => { stopped = true; cancelAnimationFrame(raf); };
  });
</script>

{#if ok}
  <div class="spec" title="The sound coming out right now: lows at the bottom, highs on top">
    <canvas bind:this={canvas} width="360" height={height * 2} style:height={`${height}px`}></canvas>
  </div>
{/if}

<style>
  .spec { border-radius: var(--radius-sm); overflow: hidden; box-shadow: inset 0 0 0 1px var(--line); background: var(--well); }
  canvas { display: block; width: 100%; image-rendering: pixelated; }
</style>
