<script lang="ts">
  // EQ knob. Value 0..1 where 1 is unity (12 o'clock) and 0 is a full kill (7 o'clock).
  let { value = 1, label = "", id = "", active = false, size = 40 }: { value?: number; label?: string; id?: string; active?: boolean; size?: number } = $props();
  const v = $derived(Math.max(0, Math.min(1, value)));
  const angle = $derived(-135 + 135 * v);
  const R = 19, C = 2 * Math.PI * R;
  const arc = $derived(v * 0.375 * C); // 135 of 360 degrees
</script>

<div class="knob" class:active data-ctl={id}>
  <svg viewBox="0 0 44 44" width={size} height={size} aria-hidden="true">
    <circle cx="22" cy="22" r={R} class="track" stroke-dasharray={`${0.75 * C} ${C}`} transform="rotate(135 22 22)" />
    <circle cx="22" cy="22" r={R} class="fill" stroke-dasharray={`${arc} ${C}`} transform="rotate(135 22 22)" />
    <circle cx="22" cy="23.5" r="14" class="drop" />
    <circle cx="22" cy="22" r="14" class="skirt" />
    <circle cx="22" cy="22" r="10.5" class="cap" />
    <g transform={`rotate(${angle} 22 22)`}>
      <line x1="22" y1="9" x2="22" y2="15" class="tick" />
    </g>
  </svg>
  <span class="silk lbl">{label}</span>
</div>

<style>
  .knob { display: grid; justify-items: center; gap: 1px; }
  svg { display: block; }
  .track { fill: none; stroke: var(--well); stroke-width: 2.5; stroke-linecap: round; }
  .fill { fill: none; stroke: color-mix(in oklab, var(--text) 45%, var(--panel)); stroke-width: 2.5; stroke-linecap: round; }
  .active .fill { stroke: var(--accent); }
  .drop { fill: #000; opacity: 0.45; }
  .skirt { fill: var(--panel); stroke: var(--line-hi); stroke-width: 1; }
  .cap { fill: var(--raise); }
  .tick { stroke: var(--text); stroke-width: 2.2; stroke-linecap: round; }
  .active .lbl { color: var(--text); }
</style>
