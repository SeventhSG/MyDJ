<script lang="ts">
  // Channel fader, vertical. Value 0..1.
  let { value = 0, id = "", active = false }: { value?: number; id?: string; active?: boolean } = $props();
  const v = $derived(Math.max(0, Math.min(1, value)));
</script>

<div class="fader" class:active data-ctl={id}>
  <div class="slot">
    <div class="level" style:transform={`scaleY(${v})`}></div>
  </div>
  <div class="cap" style:transform={`translateY(${(1 - v) * 116}px)`}></div>
</div>

<style>
  .fader { position: relative; width: 34px; height: 140px; }
  .slot { position: absolute; left: 15px; top: 8px; width: 4px; height: 124px; border-radius: 2px; background: var(--well); overflow: hidden; }
  .level { position: absolute; inset: 0; transform-origin: bottom; background: color-mix(in oklab, var(--text) 35%, var(--well)); }
  .active .level { background: var(--accent); }
  .cap {
    position: absolute; left: 3px; top: 0; width: 28px; height: 16px; border-radius: 3px;
    background: var(--panel); border: 1px solid color-mix(in oklab, var(--text) 25%, var(--line));
    box-shadow: inset 0 -1px 0 color-mix(in oklab, var(--text) 10%, transparent);
  }
  .cap::after { content: ""; position: absolute; left: 4px; right: 4px; top: 7px; height: 1px; background: var(--text); opacity: 0.7; }
</style>
