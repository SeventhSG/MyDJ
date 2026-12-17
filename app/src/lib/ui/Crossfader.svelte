<script lang="ts">
  let { value = 0, active = false }: { value?: number; active?: boolean } = $props();
  const v = $derived(Math.max(0, Math.min(1, value)));
</script>

<div class="xf" class:active data-ctl="xfade" style:--v={v}>
  <span class="silk end">A</span>
  <div class="rail">
    <div class="slot"></div>
    <div class="cap"></div>
  </div>
  <span class="silk end">B</span>
</div>

<style>
  .xf { display: grid; grid-template-columns: auto 1fr auto; align-items: center; gap: 8px; width: 100%; }
  .rail { position: relative; height: 24px; container-type: inline-size; }
  .slot { position: absolute; left: 14px; right: 14px; top: 10px; height: 4px; border-radius: 2px; background: var(--well); box-shadow: inset 0 0 0 1px var(--line); }
  .slot::before { content: ""; position: absolute; left: 50%; top: -6px; bottom: -6px; width: 1px; background: var(--line-hi); }
  .cap {
    position: absolute; left: 0; top: 1px; width: 28px; height: 22px; border-radius: 3px;
    transform: translateX(calc(var(--v) * (100cqw - 28px)));
    background: linear-gradient(to right, var(--raise) 0 45%, var(--panel) 55%);
    border: 1px solid var(--line-hi); box-shadow: 0 2px 4px #0009;
  }
  .cap::after { content: ""; position: absolute; top: 3px; bottom: 3px; left: calc(50% - 1px); width: 2px; background: var(--text); opacity: 0.85; }
  .active .cap::after { background: var(--accent); opacity: 1; }
</style>
