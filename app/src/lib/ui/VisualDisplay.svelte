<script lang="ts">
  import { onMount } from "svelte";
  import { Renderer } from "../viz/renderer";
  import { SCENES } from "../viz/shaders";
  import type { Frame } from "../viz/signal";

  // Android Presentation runs this in a local, bridge-free WebView. The phone
  // drives the clock and scene. Drop superseded frames if the TV draws slower.
  let { channel }: { channel: string } = $props();
  let canvas: HTMLCanvasElement;
  let status = $state("Waiting for visuals");

  onMount(() => {
    const renderer = new Renderer(canvas);
    if (renderer.failed) {
      status = renderer.failed;
      return () => renderer.dispose();
    }
    const bus = new BroadcastChannel(channel);
    type Snapshot = { scene: number; frame: Frame; reduce: boolean };
    let latest: Snapshot | undefined;
    let last = 0, raf = 0, stale: ReturnType<typeof setTimeout>;
    let interval = 1 / 30, slow = 0, fast = 0;
    function paint(now: number) {
      raf = 0;
      if (!latest) return;
      const { scene, frame, reduce } = latest;
      const dt = last ? Math.min(0.1, (now - last) / 1000) : 1 / 30;
      last = now;
      interval += (dt - interval) * 0.1;
      slow = interval > 0.048 ? slow + dt : 0;
      fast = interval < 0.038 ? fast + dt : 0;
      if (slow > 1.2) { renderer.quality = Math.max(0.45, renderer.quality - 0.1); slow = 0; }
      if (fast > 6) { renderer.quality = Math.min(1, renderer.quality + 0.1); fast = 0; }
      renderer.resize(canvas.clientWidth, canvas.clientHeight, devicePixelRatio);
      renderer.sceneIndex = scene;
      renderer.draw(frame, dt, reduce);
      status = renderer.failed;
      latest = undefined;
      clearTimeout(stale);
      stale = setTimeout(() => { status = "Waiting for visuals"; }, 3000);
    }
    bus.onmessage = ({ data }) => {
      if (!Number.isInteger(data?.scene) || !SCENES[data.scene] || data.frame?.bands?.length !== 24) return;
      latest = data;
      if (!raf) raf = requestAnimationFrame(paint);
    };
    return () => {
      clearTimeout(stale);
      cancelAnimationFrame(raf);
      bus.close();
      renderer.dispose();
    };
  });
</script>

<canvas bind:this={canvas} aria-label="MyDJ visuals"></canvas>
{#if status}<div role="status">{status}</div>{/if}

<style>
  canvas, div { position: fixed; inset: 0; width: 100%; height: 100%; }
  div { display: grid; place-items: center; color: var(--text); background: var(--well); }
</style>
