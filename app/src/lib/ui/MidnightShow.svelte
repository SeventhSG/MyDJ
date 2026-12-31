<script lang="ts">
  // The words of the midnight show, over whatever is on screen: the count, "Happy New Year" and the
  // Stop button. Clicks pass through everything but the buttons, so the decks stay usable.
  import { midnight, stopMidnight } from "../viz/midnight.svelte";

  let { visuals = false, full = false, onvisuals }: {
    /** The visuals fill the screen behind this: the numbers can be large. */ visuals?: boolean;
    /** Nothing above it: no top bar to keep clear of. */ full?: boolean;
    onvisuals?: () => void } = $props();

  let now = $state(Date.now());
  $effect(() => {
    if (midnight.phase === "off") return;
    now = Date.now();
    const h = setInterval(() => (now = Date.now()), 50);
    return () => clearInterval(h);
  });
  const left = $derived(Math.max(0, Math.ceil((midnight.at - now) / 1000)));
  const age = $derived((now - midnight.at) / 1000);
</script>

{#if midnight.phase !== "off"}
  <div class="mid" class:visuals class:full>
    {#if midnight.phase === "count" && left <= 10 && left > 0}
      {#key left}<div class="digit mono" aria-hidden="true">{left}</div>{/key}
    {:else if midnight.phase === "show" && visuals && age > 1.2 && age < 24}
      <div class="words"><span>Happy New Year</span></div>
    {/if}
    <div class="pill" class:quiet={midnight.phase === "show"} role="status">
      {#if midnight.phase === "count"}
        <span>Midnight in <b class="mono">{left}</b></span>
        {#if onvisuals && !visuals}<button class="btn sm" onclick={onvisuals}>Show visuals</button>{/if}
      {:else}
        <span>Happy {midnight.year}</span>
      {/if}
      <button class="btn sm stop" onclick={stopMidnight}>Stop the show</button>
    </div>
  </div>
{/if}

<style>
  .mid { position: fixed; inset: 0; z-index: 90; pointer-events: none; overflow: hidden; color: #f6f3ec; }
  .pill { position: absolute; top: 60px; left: 50%; transform: translateX(-50%); display: flex; align-items: center; gap: 14px; padding: 8px 8px 8px 16px;
    pointer-events: auto; white-space: nowrap; font-size: 14px; font-weight: 500; color: var(--text);
    background: color-mix(in oklab, var(--panel) 94%, transparent); border: 1px solid var(--line-hi); border-radius: var(--radius); transition: opacity 400ms var(--ease-out); }
  .full .pill { top: 20px; }
  .pill.quiet { opacity: 0.62; }
  .pill:hover, .pill:focus-within { opacity: 1; }
  .pill b { display: inline-block; min-width: 2ch; font-weight: 600; color: var(--accent); }
  .digit { position: absolute; left: 50%; top: 110px; font-size: 120px; line-height: 1; font-weight: 600; letter-spacing: -0.04em; text-shadow: 0 2px 28px #000a;
    animation: count 1000ms cubic-bezier(0.16, 1, 0.3, 1) both; }
  .visuals .digit { top: 50%; margin-top: -0.52em; font-size: min(62vh, 44vw); }
  @keyframes count { from { opacity: 0; transform: translateX(-50%) scale(1.35); } 22%, 72% { opacity: 1; transform: translateX(-50%) scale(1); } to { opacity: 0; transform: translateX(-50%) scale(0.94); } }
  .words { position: absolute; left: 0; right: 0; bottom: 13%; text-align: center; font-size: clamp(34px, 7vw, 132px); font-weight: 700; letter-spacing: -0.04em; line-height: 1.05; text-shadow: 0 2px 34px #000b;
    animation: words 1100ms var(--ease-out) both, gone 1600ms var(--ease-out) 21s forwards; }
  @keyframes words { from { opacity: 0; transform: translateY(24px); } }
  @keyframes gone { to { opacity: 0; } }
  @media (prefers-reduced-motion: reduce) {
    .digit { animation: none; transform: translateX(-50%); }
    .words { animation: none; }
  }
</style>
