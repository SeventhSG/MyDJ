<script lang="ts">
  // Settings: how much disk the files take that MyDJ can make again, and a button to clear them.
  import { app } from "../state.svelte";
  import { engine } from "../engine";

  let bytes = $state<number | null>(null);
  let stage = $state<"idle" | "ask" | "clearing">("idle");
  let done = $state("");
  let error = $state("");
  const size = (b: number) => (b >= 2 ** 30 ? `${(b / 2 ** 30).toFixed(1)} GB` : b >= 2 ** 20 ? `${Math.round(b / 2 ** 20)} MB` : b ? "Less than 1 MB" : "0 MB");

  async function measure() {
    try {
      bytes = (await engine.cacheSize()).bytes;
    } catch (e) {
      bytes = null;
      error = `Could not read the cache size: ${e}`;
    }
  }
  $effect(() => { if (app.engineUp) void measure(); });

  async function ask() {
    done = error = "";
    await measure();
    if (!error) stage = "ask";
  }

  async function clear() {
    stage = "clearing";
    try {
      const r = await engine.cacheClear();
      done = r.files ? `Freed ${size(r.bytes)}.` : "";
      if (r.failed) error = `${r.failed} ${r.failed === 1 ? "file" : "files"} could not be deleted: ${r.why}. Close other programs that use them and try again.`;
      await measure();
    } catch (e) {
      error = String(e).replace(/^Error: /, "");
    }
    stage = "idle";
  }
</script>

<div class="group" id="set-cache">
  <div class="gh"><h2 class="h2">Cache</h2><p class="muted">What MyDJ worked out about your songs (separated voices and drums, analysis) and mixes it already made.</p></div>
  <div class="ctl">
    <p class="size">{bytes === null ? (app.engineUp && !error ? "Measuring" : "Size not known") : `${size(bytes)} on this PC`}</p>
    {#if stage === "ask"}
      <p class="small">Clear {size(bytes ?? 0)}? MyDJ has to listen to every song again before it can mix it. That is slow: up to a few minutes a song. Your songs, playlists, settings and sounds stay.</p>
      <div class="row">
        <button class="btn primary" onclick={clear}>Clear the cache</button>
        <button class="btn ghost" onclick={() => (stage = "idle")}>Keep it</button>
      </div>
    {:else}
      <div class="row">
        <button class="btn" disabled={stage === "clearing" || !app.engineUp || bytes === 0} onclick={ask}>{stage === "clearing" ? "Clearing" : "Clear cache"}</button>
      </div>
    {/if}
    <div aria-live="polite">
      {#if done}<p class="small muted">{done}</p>{/if}
      {#if error}<p class="small err">{error}</p>{/if}
    </div>
  </div>
</div>

<style>
  .size { margin: 0; font-variant-numeric: tabular-nums; }
</style>
