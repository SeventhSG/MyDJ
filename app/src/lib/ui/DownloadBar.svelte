<script lang="ts">
  // The AI models download while the app is in use: this shows how far they are.
  import { app } from "../state.svelte";
  import { engine } from "../engine";
  import XIcon from "phosphor-svelte/lib/XIcon";

  const d = $derived(app.bgDownload!);
  const title = $derived(
    d.stage === "models" ? "Downloading the AI models"
    : d.stage === "gpu" ? "Downloading graphics card support"
    : d.stage === "paused" ? "The download stopped"
    : "Waiting for the download",
  );
  const moving = $derived(d.stage === "models" || d.stage === "gpu");
  let hidden = $state("");   // closed for this stage only: the next one shows again
</script>

{#if hidden !== d.stage}
  <aside class="dl" aria-label="Downloads">
    <div class="head">
      <strong>{title}</strong>
      <button class="x" aria-label="Hide" onclick={() => (hidden = d.stage)}><XIcon size={14} /></button>
    </div>
    {#if moving}
      <div class="pbar" aria-hidden="true"><div></div></div>
    {/if}
    <p class="line" title={d.line}>{d.line}</p>
    {#if d.stage === "paused"}
      <div class="acts">
        <button class="btn sm primary" onclick={() => engine.setupRetry()}>Try again</button>
        <button class="btn sm" onclick={() => engine.openLogs()}>Open logs</button>
      </div>
    {/if}
  </aside>
{/if}

<style>
  .dl { position: fixed; left: 16px; bottom: 16px; z-index: 30; width: min(340px, calc(100vw - 32px)); display: grid; gap: 8px; padding: 12px 14px; border-radius: var(--radius-sm); background: var(--raise); border: 1px solid var(--line-hi); box-shadow: 0 8px 24px #0008; font-size: 13px; }
  .head { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
  .x { display: grid; place-items: center; border: 0; background: none; color: var(--muted); padding: 2px; }
  .x:hover { color: var(--text); }
  p { margin: 0; }
  .line { font-size: 12px; color: var(--muted); line-height: 1.4; overflow-wrap: anywhere; display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 3; line-clamp: 3; overflow: hidden; }
  .acts { display: flex; gap: 8px; }
  .pbar { height: 4px; border-radius: 2px; background: var(--well); overflow: hidden; }
  .pbar div { width: 30%; height: 100%; background: var(--accent); animation: slide 1.4s ease-in-out infinite; }
  @keyframes slide { from { transform: translateX(-100%); } to { transform: translateX(340%); } }
  @media (prefers-reduced-motion: reduce) { .pbar div { animation: none; width: 100%; opacity: 0.4; } }
</style>
