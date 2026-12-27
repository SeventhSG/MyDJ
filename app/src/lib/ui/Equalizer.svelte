<script lang="ts">
  // The equalizer for this computer's speakers (eq.rs): presets, and one fader per band.
  import { app } from "../state.svelte";
  import { BANDS, EQ_MAX, PRESETS, presetName } from "../eq";

  const eq = $derived(app.settings.eq);
  const name = $derived(presetName(eq.gains));
  const H = 168, CAP = 12;
  // One point per fader in a 600 wide box, joined by a smooth line.
  const pts = $derived(eq.gains.map((g, i) => [50 + i * 100, CAP / 2 + (1 - (g + EQ_MAX) / (2 * EQ_MAX)) * (H - CAP)]));
  const line = $derived(`M0 ${pts[0][1]}L${pts[0].join(" ")}` + pts.slice(1).map(([x, y], i) => `C${x - 50} ${pts[i][1]} ${x - 50} ${y} ${x} ${y}`).join("") + `L600 ${pts[5][1]}`);
  const band = (i: number, v: number) => app.setEq({ gains: eq.gains.map((g, k) => (k === i ? v : g)) });
</script>

<div class="top">
  <label class="switch">
    <input type="checkbox" checked={eq.on} onchange={(e) => app.setEq({ on: e.currentTarget.checked })} />
    <span class="tg"></span><span>Equalizer</span>
  </label>
  <select class="input" aria-label="Preset" value={name} onchange={(e) => app.setEq({ gains: PRESETS.find((p) => p.name === e.currentTarget.value)!.gains })}>
    {#each PRESETS as p (p.name)}<option>{p.name}</option>{/each}
    {#if name === "Custom"}<option disabled>Custom</option>{/if}
  </select>
</div>
<div class="eq" class:off={!eq.on} style:--h={`${H}px`} style:--cap={`${CAP}px`}>
  <svg viewBox={`0 0 600 ${H}`} preserveAspectRatio="none" aria-hidden="true"><path class="zero" d={`M0 ${H / 2}H600`} /><path class="line" d={line} /></svg>
  <div class="bands">
    {#each BANDS as b, i (b.hz)}
      <label>
        <input type="range" min={-EQ_MAX} max={EQ_MAX} step="1" value={eq.gains[i]} aria-label={`${b.hz} hertz`} aria-valuetext={`${eq.gains[i]} decibels`}
          oninput={(e) => band(i, e.currentTarget.valueAsNumber)} ondblclick={() => band(i, 0)} />
        <span class="mono">{eq.gains[i] > 0 ? "+" : ""}{eq.gains[i]}</span><span class="hz">{b.label}</span>
      </label>
    {/each}
  </div>
</div>
<p class="muted small">Double-click a fader to set it back to 0. A phone has its own equalizer.</p>

<style>
  .top { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; max-width: 520px; }
  .eq { position: relative; max-width: 520px; transition: opacity 140ms var(--ease-out); }
  .eq.off { opacity: 0.5; }
  svg { position: absolute; inset: 0 0 auto; width: 100%; height: var(--h); border-radius: var(--radius-sm); background: var(--well); box-shadow: inset 0 0 0 1px var(--line); }
  .line { fill: none; stroke: var(--accent); stroke-width: 2; vector-effect: non-scaling-stroke; }
  .off .line { stroke: var(--muted); }
  .zero { stroke: var(--line-hi); stroke-width: 1; vector-effect: non-scaling-stroke; }
  .bands { position: relative; display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); }
  .bands label { display: grid; justify-items: center; }
  .bands .mono { margin-top: 8px; font-size: 12px; color: var(--text); }
  .hz { font-size: 11px; color: var(--muted); }
  .bands input { writing-mode: vertical-lr; direction: rtl; width: 32px; height: var(--h); }
  .bands input::-webkit-slider-runnable-track { width: 4px; height: 100%; margin: 0 auto; }
  .bands input::-webkit-slider-thumb { width: 28px; height: var(--cap); margin: 0 0 0 -12px; }
  .bands input:focus-visible { outline: 2px solid color-mix(in oklab, var(--accent) 80%, transparent); outline-offset: -2px; border-radius: var(--radius-sm); }
</style>
