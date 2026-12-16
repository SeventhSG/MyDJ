<script lang="ts">
  // Where the deck is in its bar: four steps, the current beat lit.
  import { beatInBar } from "../board";
  import type { DeckPlan } from "../engine";

  let { deck, t = 0, on = false }: { deck: DeckPlan | null; t?: number; on?: boolean } = $props();
  const beat = $derived(on && deck ? beatInBar(deck, t) : -1);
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
