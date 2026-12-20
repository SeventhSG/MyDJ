<script lang="ts">
  import type { EnergyPoint } from "../engine";
  import PlusIcon from "phosphor-svelte/lib/PlusIcon";
  import TrashIcon from "phosphor-svelte/lib/TrashIcon";

  let { points = $bindable(), count, preview = false }: {
    points: EnergyPoint[]; count: number; preview?: boolean;
  } = $props();

  const presets: Record<string, EnergyPoint[]> = {
    "Build up": [[0, 20], [40, 45], [80, 85], [100, 100]],
    "Two peaks": [[0, 22], [35, 83], [55, 39], [83, 98], [100, 42]],
    "Cool down": [[0, 65], [28, 94], [65, 53], [100, 12]],
  };
  const limit = 32;
  let active = $state(0);
  let chart: HTMLDivElement;
  let dragging = $state<number | null>(null);
  const last = $derived(points.length - 1);
  const interior = $derived(active > 0 && active < last);
  const point = $derived(points[active]);
  const level = (v: number) => v < 34 ? "Chill" : v > 66 ? "Hype" : "Groove";
  const where = (i: number) => i === 0 ? "Start" : i === last ? "Finish" : `${points[i][0]}%`;
  const song = (x: number) => 1 + Math.round((count - 1) * x / 100);
  const clamp = (x: number, min: number, max: number) => Math.round(Math.max(min, Math.min(max, x)));

  // Horizontal control handles at thirds make x linear and energy smoothstep,
  // matching the planner between every pair of points.
  const path = $derived.by(() => {
    let d = `M0 ${100 - points[0][1]}`;
    for (let i = 1; i < points.length; i++) {
      const [x, y] = points[i], [prev, v] = points[i - 1], dx = (x - prev) / 3;
      d += ` C${prev + dx} ${100 - v} ${x - dx} ${100 - y} ${x} ${100 - y}`;
    }
    return d;
  });

  function move(x: number, y: number) {
    const position = interior ? clamp(x, points[active - 1][0] + 1, points[active + 1][0] - 1) : point[0];
    points[active] = [position, clamp(y, 0, 100)];
  }

  function add(x?: number, y?: number) {
    if (points.length >= limit) return;
    if (x === undefined) {
      let widest = 0, left = 0;
      for (let i = 0; i < last; i++) {
        const width = points[i + 1][0] - points[i][0];
        if (width > widest || (width === widest && i === active)) { left = i; widest = width; }
      }
      x = Math.round(points[left][0] + widest / 2);
      y = Math.round((points[left][1] + points[left + 1][1]) / 2);
    }
    const index = points.findIndex(([pos]) => pos >= x);
    if (points[index][0] !== x) points.splice(index, 0, [x, y ?? 50]);
    active = index;
  }

  function drag(e: PointerEvent) {
    if (dragging !== e.pointerId) return;
    const rect = chart.getBoundingClientRect();
    move(100 * (e.clientX - rect.left) / rect.width, 100 * (rect.bottom - e.clientY) / rect.height);
  }

  function keys(e: KeyboardEvent, i: number) {
    if (!["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Delete"].includes(e.key)) return;
    e.preventDefault();
    active = i;
    const step = e.shiftKey ? 5 : 1;
    if (e.key === "Delete") remove();
    else move(point[0] + (e.key === "ArrowRight" ? step : e.key === "ArrowLeft" ? -step : 0),
      point[1] + (e.key === "ArrowUp" ? step : e.key === "ArrowDown" ? -step : 0));
  }

  function remove() {
    if (!interior) return;
    points.splice(active, 1);
    active--;
  }
</script>

<section class:preview aria-label="Set energy timeline">
  {#if !preview}
    <div class="presets">
      {#each Object.entries(presets) as [name, shape]}
        <button class="btn sm" onclick={() => { points = shape.map(([x, y]) => [x, y]); active = 0; }}>{name}</button>
      {/each}
    </div>
  {/if}
  <div class="plot">
    <div class="axis"><span>Hype</span><span>Groove</span><span>Chill</span></div>
    <div class="graph" bind:this={chart}>
      <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
        <defs>
          <linearGradient id="energyFill" x1="0" x2="0" y1="0" y2="1">
            <stop stop-color="var(--accent)" stop-opacity=".33" />
            <stop offset="1" stop-color="var(--accent)" stop-opacity=".025" />
          </linearGradient>
        </defs>
        <path class="grid" d="M0 0 H100 M0 50 H100 M0 100 H100 M25 0 V100 M50 0 V100 M75 0 V100" />
        <path d={path + " L100 100 H0 Z"} fill="url(#energyFill)" />
        <path d={path} class="curve" />
      </svg>
      {#if !preview}
        <button class="surface" tabindex="-1" aria-label="Add a point here" disabled={points.length >= limit}
          onclick={(e) => {
            const rect = chart.getBoundingClientRect();
            add(clamp((e.clientX - rect.left) * 100 / rect.width, 1, 99),
              clamp((rect.bottom - e.clientY) * 100 / rect.height, 0, 100));
          }}></button>
        {#each points as [x, y], i}
          <button class="handle" class:chosen={active === i} style:left={x + "%"} style:top={100 - y + "%"}
            aria-label={`${where(i)}, energy ${y}, ${level(y)}`} aria-pressed={active === i}
            onclick={() => active = i} onkeydown={(e) => keys(e, i)}
            onpointerdown={(e) => {
              if (!e.isPrimary || e.button !== 0) return;
              active = i;
              dragging = e.pointerId;
              e.currentTarget.setPointerCapture(e.pointerId);
            }} onpointermove={drag} onlostpointercapture={() => dragging = null}></button>
        {/each}
      {/if}
      <div class="ticks"><span>Start</span><span>25%</span><span>50%</span><span>75%</span><span>Finish</span></div>
    </div>
  </div>
  {#if !preview}
    <div class="tools">
      <select aria-label="Selected point" bind:value={active}>
        {#each points as p, i}<option value={i}>{where(i)} / {level(p[1])}</option>{/each}
      </select>
      <button class="btn sm" disabled={points.length >= limit} onclick={() => add()}><PlusIcon size={15} />Add point</button>
      <button class="btn sm" disabled={!interior} aria-label="Remove point" title="Remove point" onclick={remove}><TrashIcon size={15} /></button>
    </div>
    <div class="sliders">
      <label><span>Position <b>{point[0]}%</b></span>
        <input type="range" min={interior ? points[active - 1][0] + 1 : 0} max={interior ? points[active + 1][0] - 1 : 100}
          disabled={!interior} value={point[0]} oninput={(e) => move(e.currentTarget.valueAsNumber, point[1])} />
      </label>
      <label><span>Energy <b>{point[1]}%</b></span>
        <input type="range" min="0" max="100" value={point[1]} oninput={(e) => move(point[0], e.currentTarget.valueAsNumber)} />
      </label>
    </div>
    <p class="muted">{count >= 2 ? `Near song ${song(point[0])} of ${count}. ` : ""}{points.length === limit ? "Remove a point to add another." : "Drag a point or tap the chart to add one."}</p>
    {#if count >= 2 && points.length > count}
      <p class="muted">With {count} songs, some changes may fall between songs.</p>
    {/if}
  {/if}
</section>

<style>
  section { display: grid; gap: 12px; min-width: 0; }
  .presets, .tools { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
  .plot { position: relative; padding: 22px 22px 38px 70px; border: 1px solid var(--line); background: var(--well); border-radius: var(--radius); }
  .graph { position: relative; height: clamp(110px, 20vh, 185px); }
  .preview .graph { height: 85px; }
  .graph svg, .surface { position: absolute; inset: 0; height: 100%; width: 100%; }
  .grid, .curve { fill: none; vector-effect: non-scaling-stroke; stroke: var(--line-hi); }
  .grid { stroke-dasharray: 3 4; }
  .curve { stroke: var(--accent); stroke-width: 2.5; }
  .axis, .ticks { position: absolute; display: flex; justify-content: space-between; color: var(--muted); font: 11px var(--mono); pointer-events: none; }
  .axis { top: 16px; bottom: 32px; left: 12px; flex-direction: column; }
  .ticks { left: -12px; right: -14px; bottom: -27px; }
  .surface, .handle { padding: 0; background: transparent; border: none; cursor: crosshair; }
  .handle { position: absolute; width: 34px; height: 34px; transform: translate(-50%, -50%); touch-action: none; cursor: grab; display: grid; place-items: center; }
  .handle::before { content: ""; height: 11px; width: 11px; border-radius: 50%; border: 2px solid var(--accent); background: var(--well); }
  .handle.chosen, .handle:focus-visible { z-index: 1; }
  .handle.chosen::before { background: var(--accent); box-shadow: 0 0 0 6px color-mix(in oklab, var(--accent) 22%, transparent); }
  .handle:active { cursor: grabbing; }
  select { margin-right: auto; min-width: 0; max-width: 48%; height: 34px; padding: 0 7px; color: var(--text);
    border: 1px solid var(--line-hi); border-radius: var(--radius-sm); background: var(--well); font: 500 12px var(--sans); }
  .tools .btn.sm { min-height: 34px; }
  .sliders { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 22px; }
  label { display: grid; gap: 4px; font-size: 13px; }
  label span { display: flex; justify-content: space-between; }
  b { color: var(--accent); font-variant-numeric: tabular-nums; }
  input { margin: 0; width: 100%; accent-color: var(--accent); }
  input:disabled { opacity: 0.45; }
  p { font-size: 12px; margin: 0; line-height: 1.45; }
  @media (max-width: 480px) {
    .plot { padding-left: 55px; }
    .axis { left: 7px; }
    .ticks, .axis { font-size: 10px; }
    .btn.sm { padding: 0 7px; font-size: 12px; min-height: 34px; }
    .sliders { gap: 14px; }
  }
</style>
