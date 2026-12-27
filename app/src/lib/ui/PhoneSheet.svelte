<script lang="ts">
  // A sheet from the bottom edge. Closes with a tap outside, a pull down, or Android's back.
  import { onMount, type Snippet } from "svelte";
  import { onBack } from "../phoneBack";

  let { title, onclose, children }: { title: string; onclose: () => void; children: Snippet } = $props();
  let sheet: HTMLDivElement;
  let from = 0, pull = $state(0);

  onMount(() => { sheet.focus(); return onBack(() => onclose()); });
  function down(e: PointerEvent) { from = e.clientY; (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId); }
  function move(e: PointerEvent) { if (from) pull = Math.max(0, e.clientY - from); }
  function up() { from = 0; if (pull > 90) onclose(); else pull = 0; }
</script>

<div class="wrap">
  <button class="out" onclick={onclose} aria-label="Close"></button>
  <div class="sheet" class:held={pull > 0} role="dialog" aria-modal="true" aria-label={title} tabindex="-1" bind:this={sheet} style:transform={pull ? `translateY(${pull}px)` : null}>
    <div class="grab" role="presentation" onpointerdown={down} onpointermove={move} onpointerup={up} onpointercancel={up}><i></i><h2>{title}</h2></div>
    <div class="in">{@render children()}</div>
  </div>
</div>

<style>
  .wrap { position: fixed; inset: 0; z-index: 80; display: flex; flex-direction: column; justify-content: flex-end; align-items: center; }
  .out { position: absolute; inset: 0; border: 0; background: #0009; animation: fade 160ms var(--ease-out); }
  .sheet { position: relative; width: 100%; max-width: 640px; max-height: 88dvh; display: flex; flex-direction: column; border-radius: 28px 28px 0 0; background: var(--s1); outline: none;
    transition: transform 200ms var(--ease-out); animation: rise 260ms var(--ease-out); }
  .sheet.held { transition: none; }
  .grab { flex: none; padding: 12px 24px 12px; touch-action: none; }
  .grab i { display: block; width: 32px; height: 4px; margin: 0 auto 18px; border-radius: 2px; background: var(--outline); }
  h2 { margin: 0; font-size: 20px; font-weight: 600; letter-spacing: -0.01em; }
  .in { overflow-y: auto; padding: 0 16px 24px; }
  @keyframes fade { from { opacity: 0; } }
  @keyframes rise { from { transform: translateY(100%); } }
</style>
