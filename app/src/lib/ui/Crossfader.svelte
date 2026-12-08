<script lang="ts">
  let { value = 0, active = false }: { value?: number; active?: boolean } = $props();
  const v = $derived(Math.max(0, Math.min(1, value)));
</script>

<div class="xf" class:active data-ctl="xfade">
  <div class="slot"></div>
  <div class="cap" style:transform={`translateX(${v * 150}px)`}></div>
</div>

<style>
  .xf { position: relative; width: 178px; height: 28px; }
  .slot { position: absolute; left: 12px; right: 12px; top: 12px; height: 4px; border-radius: 2px; background: var(--well); }
  .cap {
    position: absolute; left: 0; top: 4px; width: 28px; height: 20px; border-radius: 3px;
    background: var(--panel); border: 1px solid color-mix(in oklab, var(--text) 25%, var(--line));
  }
  .cap::after { content: ""; position: absolute; top: 4px; bottom: 4px; left: 13px; width: 1px; background: var(--text); opacity: 0.7; }
  .active .cap { border-color: var(--accent); }
</style>
