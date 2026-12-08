<script lang="ts">
  // EQ knob. Value 0..1 where 1 is unity (12 o'clock) and 0 is a full kill (7 o'clock).
  let { value = 1, label = "", id = "", active = false }: { value?: number; label?: string; id?: string; active?: boolean } = $props();
  const angle = $derived(-135 + 135 * Math.max(0, Math.min(1, value)));
  const R = 17, C = 2 * Math.PI * R;
  const arc = $derived(Math.max(0, Math.min(1, value)) * 0.375 * C); // 135 of 360 degrees
</script>

<div class="knob" class:active data-ctl={id}>
  <svg viewBox="0 0 44 44" width="44" height="44" aria-hidden="true">
    <circle cx="22" cy="22" r={R} class="track" stroke-dasharray={`${0.75 * C} ${C}`} transform="rotate(135 22 22)" />
    <circle cx="22" cy="22" r={R} class="fill" stroke-dasharray={`${arc} ${C}`} transform="rotate(135 22 22)" />
    <g transform={`rotate(${angle} 22 22)`}>
      <circle cx="22" cy="22" r="12" class="cap" />
      <line x1="22" y1="12" x2="22" y2="17" class="tick" />
    </g>
  </svg>
  <span class="lbl">{label}</span>
</div>

<style>
  .knob { display: grid; justify-items: center; gap: 2px; }
  svg { display: block; }
  .track { fill: none; stroke: var(--line); stroke-width: 3; stroke-linecap: round; }
  .fill { fill: none; stroke: color-mix(in oklab, var(--text) 55%, var(--panel)); stroke-width: 3; stroke-linecap: round; }
  .active .fill { stroke: var(--accent); }
  .cap { fill: var(--well); stroke: var(--line); }
  .tick { stroke: var(--text); stroke-width: 2; stroke-linecap: round; }
  .lbl { font: 500 10px/1 var(--mono); color: var(--muted); letter-spacing: 0.06em; }
  .active .lbl { color: var(--accent); }
</style>
