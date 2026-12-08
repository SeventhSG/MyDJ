<script lang="ts">
  // Where the deck is in its bar: four steps, the current beat lit.
  let { phase0 = 0, barS = 2, t = 0, on = false }: { phase0?: number; barS?: number; t?: number; on?: boolean } = $props();
  const beat = $derived(on && barS > 0 ? Math.floor((((t - phase0) / (barS / 4)) % 4 + 4) % 4) : -1);
</script>

<div class="beats" aria-hidden="true">
  {#each [0, 1, 2, 3] as i}<span class:on={beat === i} class:one={i === 0}></span>{/each}
</div>

<style>
  .beats { display: flex; gap: 4px; }
  span { width: 14px; height: 6px; border-radius: 1px; background: var(--well); box-shadow: inset 0 0 0 1px var(--line); }
  span.on { background: color-mix(in oklab, var(--text) 75%, var(--panel)); box-shadow: none; }
  span.on.one { background: var(--accent); }
</style>
