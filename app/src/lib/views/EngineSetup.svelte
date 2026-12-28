<script lang="ts">
  // First start on a new PC: the engine downloads Python and its libraries once. The AI models
  // come after it, behind the running app (DownloadBar).
  import { app } from "../state.svelte";
  import Logo from "../ui/Logo.svelte";

  import { engine } from "../engine";

  const failed = $derived(app.engineSetup?.stage === "failed");
  let retrying = $state(false);

  async function retry() {
    retrying = true;
    const started = await engine.setupRetry().catch(() => false);
    if (started) app.engineSetup = { stage: "copy", line: "Starting again" };
    retrying = false;
  }
</script>

<div class="scrim" role="dialog" aria-modal="true" aria-label="Setting up MyDJ">
  <div class="card">
    <div class="mark"><Logo size={44} /></div>
    {#if failed}
      <h2>The setup did not finish</h2>
      <p class="muted">{app.engineSetup?.line}</p>
      <p class="muted">Try again, or close MyDJ and open it again to pick up where it stopped.</p>
      <div class="acts">
        <button class="btn primary" onclick={retry} disabled={retrying}>{retrying ? "Starting..." : "Try again"}</button>
        <button class="btn" onclick={() => engine.openLogs()}>Open logs</button>
      </div>
    {:else}
      <h2>Setting up MyDJ</h2>
      <p class="muted">
        One time only. MyDJ is downloading its own copy of Python and the libraries it runs on.
        The AI models follow while you already use the app. Keep the app open.
      </p>
      <div class="pbar" aria-hidden="true"><div></div></div>
      <p class="line mono">{app.engineSetup?.line}</p>
    {/if}
  </div>
</div>

<style>
  .scrim { position: fixed; inset: 0; z-index: 40; display: grid; place-items: center; background: var(--bg); }
  .card { width: min(480px, calc(100vw - 48px)); display: grid; gap: 14px; justify-items: start; }
  .acts { display: flex; gap: 8px; margin-top: 4px; }
  .mark { color: var(--accent); margin-bottom: 6px; }
  h2 { margin: 0; font-size: 24px; font-weight: 600; letter-spacing: -0.01em; }
  p { margin: 0; line-height: 1.5; }
  .line { font-size: 12px; color: var(--muted); min-height: 1.5em; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 100%; }
  .pbar { width: 100%; height: 4px; border-radius: 2px; background: var(--well); overflow: hidden; }
  .pbar div { width: 30%; height: 100%; background: var(--accent); animation: slide 1.4s ease-in-out infinite; }
  @keyframes slide { from { transform: translateX(-100%); } to { transform: translateX(340%); } }
  @media (prefers-reduced-motion: reduce) { .pbar div { animation: none; width: 100%; opacity: 0.4; } }
</style>
