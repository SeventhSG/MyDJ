<script lang="ts">
  // Holiday theme on the phone: a snowy hill with pines and a snowman. He sways once every two
  // beats while a set plays (transform only), and stands still otherwise.
  let { bpm = 0, still = false, bank = false }: { bpm?: number; still?: boolean; /** Lying free on the page: the snow gets an uneven lower edge. */ bank?: boolean } = $props();
  const PINES = [[26, 78, 1], [62, 86, 0.66], [246, 84, 0.72], [282, 80, 1.08], [316, 90, 0.6]];
</script>

<svg class="scene" viewBox="0 0 340 120" preserveAspectRatio="xMidYMax meet" aria-hidden="true">
  <path class="far" d="M-700 84 C-400 66 -200 100 -60 92 C10 66 70 74 130 88 S250 62 400 90 S800 70 1040 86 V112 H-700Z" />
  {#each PINES as [x, y, s]}
    <g transform={`translate(${x} ${y}) scale(${s})`}>
      <rect class="trunk" x="-2.5" y="8" width="5" height="9" />
      <path class="pine" d="M0 -40 L11 -20 H6 L15 -5 H9 L19 11 H-19 L-9 -5 H-15 L-6 -20 H-11Z" />
      <path class="frost" d="M0 -40 L7.700 -26 Q3 -22 0 -26 T-7.700 -26Z M-9 -5 L-6 -10 Q0 -5 6 -10 L9 -5 Q4 -1 0 -4 T-9 -5Z" />
    </g>
  {/each}
  <path class="near" d={`M-700 98 C-400 88 -200 106 -60 100 C20 84 90 100 170 96 S290 90 400 102 S800 92 1040 100 ${bank ? "V113 C900 120 760 108 600 115 S420 109 320 116 S180 108 110 115 S-40 109 -120 116 S-500 108 -700 114Z" : "V122 H-700Z"}`} />
  <g transform="translate(186 98)">
    <g class="man" class:dance={bpm > 0 && !still} style:--beat={`${bpm > 0 ? (120 / bpm).toFixed(3) : 1}s`}>
      <path class="stick" d="M-13 -31 L-27 -41 M-22 -37.500 L-24 -45 M13 -31 L27 -38 M22 -35.500 L27 -31" />
      <circle class="ball" cx="0" cy="-9" r="17" />
      <circle class="ball" cx="0" cy="-32" r="13" />
      <circle class="ball" cx="0" cy="-51" r="10" />
      <path class="shade" d="M10 5 A17 17 0 0 0 13 -20 A20 20 0 0 1 10 5Z M9 -23 A13 13 0 0 0 10 -40 A15 15 0 0 1 9 -23Z" />
      <circle class="coal" cx="0" cy="-34" r="1.500" /><circle class="coal" cx="0" cy="-28" r="1.500" /><circle class="coal" cx="0" cy="-14" r="1.600" />
      <circle class="coal" cx="-3.600" cy="-53" r="1.400" /><circle class="coal" cx="3.600" cy="-53" r="1.400" />
      <path class="smile" d="M-4 -46.500 Q0 -43.500 4 -46.500" />
      <path class="carrot" d="M0 -51.500 L-11 -48.500 L0 -48.800Z" />
      <path class="scarf" d="M-9.500 -44 Q0 -38 9.500 -44 L10 -39.500 Q0 -34 -10 -39.500Z M4 -39 L10 -40 L12.500 -26 L6.500 -25Z" />
      <path class="hat" d="M-12.500 -58.500 Q0 -55 12.500 -58.500 L12.500 -60.500 L8 -61 L7.500 -74 Q0 -76 -7.500 -74 L-8 -61 L-12.500 -60.500Z" />
      <path class="band" d="M-8 -61 Q0 -58.500 8 -61 L7.800 -65 Q0 -62.500 -7.800 -65Z" />
    </g>
  </g>
</svg>

<style>
  .scene { position: absolute; left: 0; right: 0; bottom: 0; width: 100%; height: 120px; overflow: visible; pointer-events: none; }
  .far { fill: color-mix(in oklab, var(--snow) 34%, var(--bg)); }
  .near { fill: var(--snow); }
  .pine { fill: color-mix(in oklab, var(--pine) 62%, var(--bg)); }
  .trunk { fill: color-mix(in oklab, var(--accent) 30%, var(--bg)); }
  .frost, .ball { fill: var(--snow); }
  .frost { opacity: 0.85; }
  .ball { stroke: color-mix(in oklab, var(--snow) 72%, var(--pine)); stroke-width: 0.8; }
  .shade { fill: color-mix(in oklab, var(--snow) 78%, var(--pine)); }
  .coal { fill: var(--well); }
  .smile, .stick { fill: none; stroke-linecap: round; }
  .smile { stroke: var(--well); stroke-width: 1.2; }
  .stick { stroke: color-mix(in oklab, var(--accent) 38%, var(--bg)); stroke-width: 2; }
  .carrot { fill: #dd8138; }
  .scarf, .band { fill: var(--berry); }
  .hat { fill: var(--well); stroke: color-mix(in oklab, var(--snow) 35%, var(--well)); stroke-width: 0.7; }
  .man { transform-origin: 0 6px; }
  .dance { animation: sway var(--beat) ease-in-out infinite alternate; }
  @keyframes sway { from { transform: rotate(-4deg); } to { transform: rotate(4deg); } }
  @media (prefers-reduced-motion: reduce) { .dance { animation: none; } }
</style>
