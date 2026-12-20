<script lang="ts">
  import { app } from "../state.svelte";
  import { DownloadSimpleIcon, MusicNotesPlusIcon, CheckIcon, WarningIcon, XIcon, MagnifyingGlassIcon } from "phosphor-svelte";
  import { engine, type YtResult } from "../engine";

  let { folder, playlist = null, playlistName = "" }: { folder?: string; playlist?: string | null; playlistName?: string } = $props();

  let text = $state("");
  const lines = $derived(text.split("\n").map((s) => s.trim()).filter(Boolean).length);
  const allowed = $derived(app.settings.nonCommercial);
  const busy = $derived(app.fetches.some((x) => !["done", "error", "cancelled"].includes(x.status)));
  const finished = $derived(app.fetches.some((x) => ["done", "error", "cancelled"].includes(x.status)));

  // One song name: look it up and let the user pick the right video instead of trusting the first hit.
  const oneName = $derived(lines === 1 && !/^\s*https?:\/\//i.test(text.trim()) ? text.trim() : "");
  let found = $state<YtResult[] | null>(null);
  let finding = $state(false);
  let findErr = $state("");
  let findFor = $state("");
  async function find() {
    if (!oneName || finding) return;
    finding = true; findErr = ""; found = null; findFor = oneName;
    try {
      const r = await engine.searchYouTube(oneName, 6);
      found = r.results;
      if (!r.results.length) findErr = "Nothing found. Try the artist and the song name.";
    } catch (e) {
      findErr = `Search failed: ${e instanceof Error ? e.message : e}`;
    } finally {
      finding = false;
    }
  }
  function pick(r: YtResult, request: boolean) {
    found = null; text = "";
    void app.download(r.url, { request, playlist, folder });
  }
  const dur = (s?: number | null) => (s ? `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}` : "");
  $effect(() => { if (text.trim() !== findFor) { found = null; findErr = ""; } });

  function go(request: boolean) {
    if (!lines) return;
    const t = text;
    text = "";
    void app.download(t, { request, playlist, folder });
  }

  const LABEL: Record<string, string> = {
    starting: "Looking it up", queued: "Waiting", downloading: "Downloading", retrying: "Trying again",
    done: "In the library", error: "Failed", cancelled: "Cancelled",
  };
  const name = (x: (typeof app.fetches)[number]) => x.title || x.query;
</script>

<div class="yt">
  <p class="muted small">
    Paste links or type song names, one per line: YouTube, YouTube Music, SoundCloud, Spotify, Apple Music and more.
    Songs go into {folder ? "this folder" : "your MyDJ folder"}{playlistName ? ` and into ${playlistName}` : ""}.
  </p>
  <textarea class="input ta" rows="3" placeholder={"Artist - Song\nhttps://..."} bind:value={text} disabled={!allowed}
    onkeydown={(e) => {
      if (e.key !== "Enter") return;
      if (e.ctrlKey || e.metaKey) go(false);
      else if (oneName) { e.preventDefault(); void find(); }
    }}></textarea>
  {#if !allowed}<p class="small warn">Downloading needs non-commercial use on (Settings).</p>{/if}
  <div class="btns">
    {#if oneName}
      <button class="btn primary" onclick={find} disabled={!allowed || finding}>
        <MagnifyingGlassIcon size={16} /> {finding ? "Searching..." : "Find videos"}
      </button>
    {/if}
    <button class="btn" onclick={() => go(false)} disabled={!lines || !allowed}>
      <DownloadSimpleIcon size={16} /> Download{lines > 1 ? ` ${lines}` : ""}
    </button>
    <button class="btn primary" onclick={() => go(true)} disabled={!lines || !allowed || !app.timeline}
      title={app.timeline ? "Download, then play it after the next song" : "Start a set first"}>
      <MusicNotesPlusIcon size={16} /> Download and request
    </button>
  </div>
  {#if findErr}<p class="small warn">{findErr}</p>{/if}
  {#if found?.length}
    <ul class="res" aria-label="Pick the right video">
      {#each found as r (r.id)}
        <li>
          {#if r.thumb}<img src={r.thumb} alt="" loading="lazy" />{:else}<span class="noimg"></span>{/if}
          <span class="rt"><span class="nm" title={r.title}>{r.title}</span><span class="st">{r.channel}{r.duration ? ` - ${dur(r.duration)}` : ""}</span></span>
          <span class="ra">
            <button class="btn sm" onclick={() => pick(r, false)} title="Download this one"><DownloadSimpleIcon size={14} /></button>
            {#if app.timeline}<button class="btn sm primary" onclick={() => pick(r, true)} title="Download and play after the next song"><MusicNotesPlusIcon size={14} /></button>{/if}
          </span>
        </li>
      {/each}
    </ul>
  {/if}
  {#if !app.timeline && lines}<p class="tiny muted">Download and request works while a set is on the decks.</p>{/if}

  {#if app.fetches.length}
    <ul class="list" aria-live="polite">
      {#each app.fetches as x (x.batch + x.i)}
        <li class={x.status}>
          <span class="ic">
            {#if x.status === "done"}<CheckIcon size={13} weight="bold" />
            {:else if x.status === "error"}<WarningIcon size={13} weight="bold" />
            {:else if x.status === "cancelled"}<XIcon size={13} />
            {:else}<span class="spin" aria-hidden="true"></span>{/if}
          </span>
          <span class="txt">
            <span class="nm" title={x.query}>{name(x)}</span>
            <span class="st">
              {LABEL[x.status] ?? x.status}{x.status === "downloading" && x.percent > 0 ? ` ${Math.round(x.percent)}%` : ""}{x.error && x.status !== "done" ? `: ${x.error}` : ""}
            </span>
            {#if x.status === "downloading" || x.status === "queued" || x.status === "starting" || x.status === "retrying"}
              <span class="bar"><i style:transform={`scaleX(${Math.max(0.03, x.percent / 100)})`}></i></span>
            {/if}
          </span>
        </li>
      {/each}
    </ul>
    {#if finished && !busy}<button class="btn sm ghost clear" onclick={() => app.clearFetches()}>Clear the list</button>{/if}
  {/if}
  <p class="muted tiny">For personal, non-commercial use. Only download what you have the right to.</p>
</div>

<style>
  .yt { display: grid; gap: 8px; }
  .small { font-size: 12px; margin: 0; line-height: 1.45; }
  .tiny { font-size: 11px; margin: 0; }
  .warn { color: var(--danger); }
  .ta { height: auto; padding: 8px 10px; resize: vertical; font: 13px/1.4 var(--sans); width: 100%; box-sizing: border-box; }
  .btns { display: flex; gap: 6px; flex-wrap: wrap; }
  .btns .btn { flex: 1 1 auto; justify-content: center; }
  .list { list-style: none; margin: 0; padding: 0; display: grid; gap: 2px; max-height: 260px; overflow: auto; }
  .list li { display: grid; grid-template-columns: 16px minmax(0, 1fr); gap: 8px; align-items: start; padding: 6px 2px; border-bottom: 1px solid var(--line); font-size: 12px; }
  .list li:last-child { border-bottom: 0; }
  .ic { display: grid; place-items: center; height: 16px; color: var(--muted); }
  .done .ic { color: #5ad17a; }
  .error .ic { color: var(--danger); }
  .txt { display: grid; gap: 3px; min-width: 0; }
  .nm { color: var(--text); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .st { color: var(--muted); overflow-wrap: anywhere; }
  .error .st { color: var(--danger); }
  .bar { height: 3px; border-radius: 2px; background: var(--well); overflow: hidden; }
  .bar i { display: block; height: 100%; background: var(--accent); transform-origin: left; transition: transform 400ms var(--ease-out); }
  .spin { width: 10px; height: 10px; border-radius: 50%; border: 2px solid var(--line-hi); border-top-color: var(--accent); animation: spin 0.9s linear infinite; }
  .clear { justify-self: start; }
  .res { list-style: none; margin: 0; padding: 0; display: grid; gap: 4px; }
  .res li { display: grid; grid-template-columns: 64px minmax(0, 1fr) auto; gap: 8px; align-items: center; padding: 4px; border: 1px solid var(--line); border-radius: var(--radius-sm); background: var(--panel); }
  .res img, .noimg { width: 64px; height: 36px; object-fit: cover; border-radius: 3px; background: var(--well); display: block; }
  .rt { display: grid; gap: 2px; min-width: 0; font-size: 12px; }
  .ra { display: flex; gap: 4px; }
  @keyframes spin { to { transform: rotate(360deg); } }
  @media (prefers-reduced-motion: reduce) { .spin { animation: none; } .bar i { transition: none; } }
</style>
