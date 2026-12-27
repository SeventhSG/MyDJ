<script lang="ts">
  // Settings for the sound on this phone: equalizer, mono, sleep timer.
  import { BANDS, EQ_MAX, PRESETS } from "../eq";
  import { sound } from "../phoneSound.svelte";
  import { sleep } from "../phoneSleep.svelte";
  import PhoneSleep from "./PhoneSleep.svelte";
  import MoonIcon from "phosphor-svelte/lib/MoonIcon";

  let picking = $state(false);
  const H = 184, THUMB = 28;
  // Points in a 600 wide box, one per band, joined by a smooth line.
  const pts = $derived(sound.gains.map((g, i) => [50 + i * 100, THUMB / 2 + (1 - (g + EQ_MAX) / (2 * EQ_MAX)) * (H - THUMB)]));
  const line = $derived(`M0 ${pts[0][1]}L${pts[0].join(" ")}` + pts.slice(1).map(([x, y], i) => `C${x - 50} ${pts[i][1]} ${x - 50} ${y} ${x} ${y}`).join("") + `L600 ${pts[5][1]}`);
</script>

<section class="card">
  <label class="switch"><input type="checkbox" checked={sound.on} onchange={(e) => sound.setOn(e.currentTarget.checked)} /><span class="tg"></span><h2>Equalizer</h2></label>
  <div class="chips presets" role="group" aria-label="Presets">
    {#each PRESETS as p (p.name)}<button class="mchip" aria-pressed={sound.on && sound.preset === p.name} onclick={() => sound.setGains(p.gains)}>{p.name}</button>{/each}
  </div>
  <div class="eq" class:off={!sound.on} style:--h={`${H}px`} style:--thumb={`${THUMB}px`}>
    <svg viewBox={`0 0 600 ${H}`} preserveAspectRatio="none" aria-hidden="true"><path class="fill" d={`${line}V${H}H0Z`} /><path class="zero" d={`M0 ${H / 2}H600`} /><path class="line" d={line} /></svg>
    <div class="bands">
      {#each BANDS as b, i (b.hz)}
        <label>
          <input class="seekin" type="range" min={-EQ_MAX} max={EQ_MAX} step="1" value={sound.gains[i]} aria-label={`${b.hz} hertz`} aria-valuetext={`${sound.gains[i]} decibels`}
            oninput={(e) => sound.setBand(i, e.currentTarget.valueAsNumber)} />
          <strong>{sound.gains[i] > 0 ? "+" : ""}{sound.gains[i]}</strong><span>{b.label}</span>
        </label>
      {/each}
    </div>
  </div>
  <p>Changes the sound on this phone only, not the PC speakers.</p>
</section>

<section class="card rows">
  <label class="switch"><input type="checkbox" checked={sound.mono} onchange={(e) => sound.setMono(e.currentTarget.checked)} /><span class="tg"></span><span>Mono sound<small>The same in both ears, for one earbud</small></span></label>
  <button onclick={() => (picking = true)}><span>Sleep timer<small>{sleep.mode === "song" ? "Stops as this song ends" : sleep.mode ? `Stops in ${sleep.label}` : "Off"}</small></span><MoonIcon size={24} /></button>
</section>
{#if picking}<PhoneSleep onclose={() => (picking = false)} />{/if}

<style>
  .card { padding: 12px 20px 20px; border-radius: 24px; background: var(--s1); min-width: 0; }
  h2 { margin: 0; font-size: 18px; font-weight: 600; }
  .presets { margin: 8px -20px 16px; padding: 0 20px !important; }
  .eq { position: relative; transition: opacity 160ms var(--ease-out); }
  .eq.off { opacity: 0.45; }
  svg { position: absolute; inset: 0 0 auto; width: 100%; height: var(--h); border-radius: 16px; background: var(--s2); }
  .line { fill: none; stroke: var(--accent); stroke-width: 3; vector-effect: non-scaling-stroke; }
  .fill { fill: var(--tonal); }
  .zero { stroke: var(--outline); stroke-width: 1; vector-effect: non-scaling-stroke; }
  .bands { position: relative; display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); }
  .bands label { display: grid; justify-items: center; }
  .bands strong { margin-top: 10px; font-size: 14px; font-weight: 600; font-variant-numeric: tabular-nums; }
  .bands span { font-size: 12px; color: var(--text-2); }
  .bands input { appearance: none; writing-mode: vertical-lr; direction: rtl; width: 100%; height: var(--h); margin: 0; padding: 0; border: 0; background: none; touch-action: none; }
  .bands input::-webkit-slider-runnable-track { width: var(--thumb); height: 100%; margin: 0 auto; background: none; border: 0; box-shadow: none; }
  .bands input::-webkit-slider-thumb { appearance: none; width: var(--thumb); height: var(--thumb); margin: 0; border: 6px solid var(--s2); border-radius: 50%; background: var(--accent); box-shadow: none; }
  .bands input:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; border-radius: 16px; }
  p { margin: 16px 0 0; font-size: 13px; color: var(--text-2); }
  .rows { padding: 8px 20px; }
  .rows small { display: block; font-size: 13px; color: var(--text-2); }
  .rows label, .rows button { min-height: 64px !important; }
  .rows button { width: 100%; display: flex; align-items: center; justify-content: space-between; padding: 0 12px 0 0; border: 0; background: none; color: var(--text); font-size: 15px; text-align: left; }
</style>
