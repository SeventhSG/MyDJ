<script lang="ts">
  // String lights along the bottom edge of the top bar, for the holiday theme: a wire in three
  // swags with bulbs hanging off it. They twinkle slowly (opacity only, so the GPU does it);
  // `still` stops that, for light visuals. The berry bulbs are a deep wine, well apart from the red that means an error.
  let { still = false, N = 30 }: { still?: boolean; N?: number } = $props();

  const SWAGS = 3;
  const H = 18;        // px: the strip's height, also the wire's viewBox height
  const COLORS = ["var(--accent)", "var(--berry)", "#fff3d6", "var(--pine)"];
  const sag = (x: number) => 1.5 + 9 * Math.sin(Math.PI * ((x * SWAGS) % 1));

  // Each bulb sits on the wire, tipped a little one way or the other like a real string.
  const bulbs = $derived(Array.from({ length: N }, (_, i) => {
    const x = (i + 0.5) / N;
    return {
      left: x * 100,
      top: sag(x),
      tilt: (i % 2 ? 1 : -1) * (6 + ((i * 5) % 7)),
      color: COLORS[(i * 3) % COLORS.length],
      delay: -((i * 1.618) % 1) * 7,
      dur: 4.5 + ((i * 7) % 5) * 0.6,
    };
  }));
  const wire = Array.from({ length: 121 }, (_, k) => {
    const x = k / 120;
    return `${k ? "L" : "M"}${(x * 300).toFixed(1)} ${sag(x).toFixed(2)}`;
  }).join(" ");
</script>

<div class="lights" class:still aria-hidden="true">
  <svg class="wire" viewBox={`0 0 300 ${H}`} preserveAspectRatio="none"><path d={wire} /></svg>
  {#each bulbs as b}
    <i style:left={`${b.left}%`} style:top={`${b.top}px`} style:--c={b.color} style:--tilt={`${b.tilt}deg`}
      style:animation-delay={`${b.delay}s`} style:animation-duration={`${b.dur}s`}></i>
  {/each}
</div>

<style>
  .lights { position: absolute; left: 0; right: 0; top: 100%; height: 18px; pointer-events: none; z-index: 15; overflow: visible; }
  .wire { position: absolute; inset: 0; width: 100%; height: 100%; overflow: visible; }
  .wire path { fill: none; stroke: color-mix(in oklab, var(--muted) 55%, var(--bg)); stroke-width: 1px; vector-effect: non-scaling-stroke; }
  i {
    position: absolute; width: 5px; height: 8px; margin-left: -2.5px; border-radius: 45% 45% 50% 50% / 35% 35% 65% 65%;
    background: var(--c); transform-origin: 50% -2px; transform: rotate(var(--tilt)) translateY(2px);
    box-shadow: 0 0 6px 1px color-mix(in oklab, var(--c) 55%, transparent);
    animation: twinkle ease-in-out infinite;
  }
  /* The socket the bulb screws into. */
  i::before { content: ""; position: absolute; left: 1px; top: -2px; width: 3px; height: 2.5px; border-radius: 1px; background: color-mix(in oklab, var(--muted) 70%, var(--bg)); }
  @keyframes twinkle { 0%, 100% { opacity: 1; } 50% { opacity: 0.4; } }
  .still i { animation: none; }
  @media (prefers-reduced-motion: reduce) { i { animation: none; } }
</style>
