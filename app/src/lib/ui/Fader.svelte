<script lang="ts">
  // Channel fader, vertical. Value 0..1. Height comes from --fh so the mixer can size it.
  let { value = 0, id = "", active = false }: { value?: number; id?: string; active?: boolean } = $props();
  const v = $derived(Math.max(0, Math.min(1, value)));
</script>

<div class="fader" class:active data-ctl={id} style:--v={v}>
  <div class="scale"></div>
  <div class="slot"><div class="level"></div></div>
  <div class="cap"></div>
</div>

<style>
  .fader { --fh: 140px; --ch: 22px; position: relative; width: 30px; height: var(--fh); }
  /* Printed scale beside the slot, ten steps, like the faceplate of a mixer. */
  .scale {
    position: absolute; left: 3px; right: 3px; top: calc(var(--ch) / 2); bottom: calc(var(--ch) / 2);
    background: repeating-linear-gradient(to bottom, var(--line-hi) 0 1px, transparent 1px calc(10% - 0.1px));
    -webkit-mask: linear-gradient(to right, #000 0 5px, transparent 5px calc(100% - 5px), #000 calc(100% - 5px));
            mask: linear-gradient(to right, #000 0 5px, transparent 5px calc(100% - 5px), #000 calc(100% - 5px));
  }
  .slot { position: absolute; left: 13px; top: calc(var(--ch) / 2); bottom: calc(var(--ch) / 2); width: 4px; border-radius: 2px; background: var(--well); box-shadow: inset 0 0 0 1px var(--line); overflow: hidden; }
  .level { position: absolute; inset: 0; transform-origin: bottom; transform: scaleY(var(--v)); background: color-mix(in oklab, var(--text) 30%, var(--well)); }
  .active .level { background: color-mix(in oklab, var(--accent) 70%, var(--well)); }
  .cap {
    position: absolute; left: 1px; top: 0; width: 28px; height: var(--ch); border-radius: 3px;
    transform: translateY(calc((1 - var(--v)) * (var(--fh) - var(--ch))));
    background: linear-gradient(to bottom, var(--raise) 0 45%, var(--panel) 55%);
    border: 1px solid var(--line-hi);
    box-shadow: 0 2px 4px #0009, inset 0 1px 0 color-mix(in oklab, var(--text) 10%, transparent);
  }
  .cap::after { content: ""; position: absolute; left: 3px; right: 3px; top: calc(50% - 1px); height: 2px; background: var(--text); opacity: 0.85; }
  .active .cap::after { background: var(--accent); opacity: 1; }
</style>
