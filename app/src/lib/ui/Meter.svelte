<script lang="ts">
  // Segmented level meter. The value comes from the engine's loudness analysis of the bar that is
  // playing, times the channel fader, so it moves with the music without decoding audio in the UI.
  let { value = 0, segments = 18, label = "" }: { value?: number; segments?: number; label?: string } = $props();
  let peak = $state(0);
  let held = 0;
  $effect(() => {
    const v = Math.max(0, Math.min(1, value));
    const now = performance.now();
    if (v >= peak) { peak = v; held = now; }
    else if (now - held > 900) peak = Math.max(v, peak - 0.02);
  });
  const lit = $derived(Math.round(Math.max(0, Math.min(1, value)) * segments));
  const pk = $derived(Math.round(peak * segments));
</script>

<div class="meter" aria-hidden="true">
  <div class="col">
    {#each Array(segments) as _, i}
      {@const n = segments - i}
      <span class:on={n <= lit} class:hot={n > segments - 3} class:pk={n === pk && n > lit}></span>
    {/each}
  </div>
  {#if label}<span class="lbl mono">{label}</span>{/if}
</div>

<style>
  .meter { display: grid; justify-items: center; gap: 4px; }
  .col { display: grid; gap: 2px; }
  span:not(.lbl) { display: block; width: 8px; height: 4px; border-radius: 1px; background: var(--well); }
  span.on { background: color-mix(in oklab, var(--text) 70%, var(--panel)); }
  span.on.hot { background: var(--accent); }
  span.pk { background: color-mix(in oklab, var(--text) 45%, var(--panel)); }
  .lbl { font-size: 9px; color: var(--muted); letter-spacing: 0.08em; }
</style>
