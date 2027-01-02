<script lang="ts">
  // A deck file being written or opened: how far it is in bytes and songs, and how it ended. A deck
  // is often many gigabytes, so this stays in view while the rest of the app is in use.
  import { app } from "../state.svelte";
  import XIcon from "phosphor-svelte/lib/XIcon";

  const job = $derived(app.deckJob);
  const end = $derived(app.deckResult);
  const share = $derived(job?.total ? Math.min(1, job.done / job.total) : 0);
  const size = (b: number) => (b >= 1 << 30 ? `${(b / 2 ** 30).toFixed(1)} GB` : `${Math.round(b / 2 ** 20)} MB`);
  const title = $derived(job ? (job.stage === "import" ? "Importing the deck" : "Exporting the deck") : (end?.title ?? ""));
  const line = $derived.by(() => {
    if (!job) return end?.text ?? "";
    if (!job.total) return job.stage === "import" ? "Opening the file" : "Looking up the songs";
    if (job.part === "learned") return "What MyDJ learned about the songs";
    return `Song ${Math.min(job.i + 1, job.n)} of ${job.n}${job.title ? `: ${job.title}` : ""}`;
  });
</script>

<aside class="job" class:raised={!!app.bgDownload} class:bad={!job && end && !end.ok} aria-label="Deck file">
  <div class="head">
    <strong role="status">{title}</strong>
    {#if job}
      <span class="pct">{Math.floor(share * 100)}%</span>
      <button class="x" aria-label={`Stop ${title.toLowerCase()}`} title="Stop" onclick={() => app.stopDeckJob()}><XIcon size={14} /></button>
    {:else}
      <button class="x" aria-label="Close" onclick={() => (app.deckResult = null)}><XIcon size={14} /></button>
    {/if}
  </div>
  {#if job}
    <div class="pbar" role="progressbar" aria-label={title} aria-valuemin="0" aria-valuemax="100" aria-valuenow={Math.floor(share * 100)}>
      <div style:transform={`scaleX(${share})`}></div>
    </div>
  {/if}
  <p class="line" title={line}>{line}</p>
  {#if job?.total}<p class="bytes">{size(job.done)} of {size(job.total)}</p>{/if}
</aside>

<style>
  .job { position: fixed; left: 16px; bottom: 16px; z-index: 31; width: min(340px, calc(100vw - 32px)); display: grid; gap: 8px; padding: 12px 14px; border-radius: var(--radius-sm); background: var(--raise); border: 1px solid var(--line-hi); box-shadow: 0 8px 24px #0008; font-size: 13px; }
  .job.raised { bottom: 148px; }
  .job.bad { border-color: color-mix(in oklab, var(--danger) 60%, var(--line)); }
  .head { display: flex; align-items: center; gap: 8px; }
  .head strong { margin-right: auto; }
  .pct, .bytes { font-variant-numeric: tabular-nums; color: var(--muted); font-size: 12px; }
  .x { display: grid; place-items: center; border: 0; background: none; color: var(--muted); padding: 2px; }
  .x:hover { color: var(--text); }
  p { margin: 0; }
  .line { font-size: 12px; color: var(--text-2); line-height: 1.4; overflow-wrap: anywhere; display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; line-clamp: 2; overflow: hidden; }
  .job:not(:has(.pbar)) .line { -webkit-line-clamp: 8; line-clamp: 8; }
  .pbar { height: 4px; border-radius: 2px; background: var(--well); overflow: hidden; }
  .pbar div { height: 100%; background: var(--accent); transform-origin: left; transition: transform 200ms linear; }
  @media (prefers-reduced-motion: reduce) { .pbar div { transition: none; } }
</style>
