<script lang="ts">
  // Get songs: paste a playlist, a link or song names, tick what you want, choose where it goes,
  // and watch it arrive.
  import { open as pickFolder } from "@tauri-apps/plugin-dialog";
  import { app, titleFromPath, type FetchItem } from "../state.svelte";
  import { onPhone } from "../phone.svelte";
  import { engine, type ScResult, type YtList, type YtResult } from "../engine";
  import YtSignIn from "./YtSignIn.svelte";
  import { words } from "../match";
  import { onceBy } from "../lists";
  import { CheckIcon, DownloadSimpleIcon, FolderOpenIcon, MagnifyingGlassIcon, MusicNotesPlusIcon, WarningIcon, XIcon } from "phosphor-svelte";

  type Row = YtResult & { name: string };
  const OVER = ["done", "error", "cancelled"];
  const want = app.getSongs ?? {};
  const allowed = $derived(app.settings.nonCommercial);
  const live = $derived(app.fetches.filter((x) => !OVER.includes(x.status)).length);
  const failed = $derived(app.fetches.filter((x) => x.status === "error").length);
  const blocked = $derived(app.fetches.some((x) => x.status === "error" && x.blocked));
  // The engine's words for YouTube's bot check (ytsignin.py).
  const isBlock = (m: string) => m.startsWith("YouTube is blocking") || m.startsWith("YouTube is still blocking") || m.startsWith("MyDJ could not read your YouTube sign-in");
  let tab = $state<"find" | "downloads">(app.fetches.some((x) => !OVER.includes(x.status)) ? "downloads" : "find");

  // --- what to look up ---
  let text = $state("");
  const lines = $derived(text.split("\n").map((s) => s.trim()).filter(Boolean));
  const isLink = (s: string) => /^https?:\/\//i.test(s);
  const isList = (s: string) => /^https?:\/\/([\w-]+\.)?(youtube\.com|youtu\.be)\//i.test(s)
    && /[?&]list=|\/browse\/|youtube\.com\/(@|channel\/|c\/|user\/)/i.test(s);
  const kind = $derived(!lines.length ? "none" : lines.length > 1 ? "many" : isList(lines[0]) ? "list" : isLink(lines[0]) ? "link" : "name");

  let list = $state<(Omit<YtList, "songs"> & { songs: Row[]; search: boolean }) | null>(null);
  let loading = $state(false);
  let problem = $state("");
  let ask = 0;
  let picked = $state<Set<string>>(new Set());
  let filter = $state("");
  let scrollTop = $state(0);
  let viewH = $state(400);
  let last = -1;

  // A song counts as "in your library" when a file has the same words in its name.
  const plain = (s: string) => words(s.replace(/[([](official|lyric|audio|video|visuali|hd|hq|4k|m\/?v)[^)\]]*[)\]]/gi, "")).sort().join(" ");
  const have = $derived(new Set(app.tracks.flatMap((t) => [plain(t.title), plain(titleFromPath(t.path))])));
  const owned = $derived(new Set((list?.songs ?? []).filter((r) => have.has(plain(r.name)) || (r.title.includes(" - ") && have.has(plain(r.title)))).map((r) => r.id)));

  async function look() {
    if (!allowed || loading) return;
    if (kind === "many" || kind === "link") return start(false, true);
    const q = lines[0], n = ++ask;
    loading = true; problem = ""; list = null; filter = ""; last = -1; scrollTop = 0;
    try {
      if (kind === "list") {
        const r = await engine.listYouTube(q);
        if (n !== ask) return;
        list = { ...r, search: false };
        picked = new Set(r.songs.filter((x) => !owned.has(x.id)).map((x) => x.id));
        sub = true;
        if (!r.songs.length) problem = "This playlist has no songs YouTube will show.";
      } else {
        const { results } = await engine.searchYouTube(q, 10);
        if (n !== ask) return;
        list = { title: q, by: "", hidden: 0, more: false, search: true, songs: onceBy(results, (x) => x.id).map((x) => ({ ...x, name: x.title })) };
        picked = new Set();
        sub = false;
        if (!results.length) problem = "Nothing found. Try the artist and the song name.";
      }
    } catch (e) {
      if (n === ask) problem = e instanceof Error ? e.message : String(e);
    } finally {
      if (n === ask) loading = false;
    }
  }

  const ROW = 52;
  const shown = $derived.by(() => {
    const q = words(filter);
    return (list?.songs ?? []).filter((r) => { const w = words(`${r.name} ${r.channel}`); return q.every((x) => w.some((y) => y.startsWith(x))); });
  });
  const from = $derived(Math.max(0, Math.floor(scrollTop / ROW) - 6));
  const to = $derived(Math.min(shown.length, Math.ceil((scrollTop + viewH) / ROW) + 6));
  const chosen = $derived((list?.songs ?? []).filter((r) => picked.has(r.id)));
  const allOn = $derived(shown.length > 0 && shown.every((r) => picked.has(r.id)));
  const secs = $derived(chosen.reduce((s, r) => s + (r.duration ?? 0), 0));

  function toggle(i: number, shift: boolean) {
    const on = !picked.has(shown[i].id), next = new Set(picked);
    const [a, b] = shift && last >= 0 && last < shown.length ? [Math.min(i, last), Math.max(i, last)] : [i, i];
    for (const r of shown.slice(a, b + 1)) on ? next.add(r.id) : next.delete(r.id);
    picked = next; last = i;
  }
  function all(on: boolean) {
    const next = new Set(picked);
    for (const r of shown) on ? next.add(r.id) : next.delete(r.id);
    picked = next;
  }
  const len = (s?: number | null) => (s ? `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}` : "");
  const long = (s: number) => (s >= 3600 ? `${Math.floor(s / 3600)} h ${Math.round((s % 3600) / 60)} min` : `${Math.max(1, Math.round(s / 60))} min`);

  // --- where it goes ---
  let folder = $state(want.folder ?? app.settings.getFolder);
  let sub = $state(false);
  let into = $state(want.playlist ?? "");
  const places = $derived([...new Set([...app.settings.folders, ...(folder ? [folder] : [])])]);
  async function choose() {
    const dir = await pickFolder({ directory: true, multiple: false, title: "Where should the songs go?", defaultPath: folder || undefined }).catch(() => null);
    if (typeof dir === "string") place(dir);
  }
  function place(dir: string) {
    folder = dir;
    app.settings.getFolder = dir;
    app.save();
  }

  function start(request: boolean, typed = false) {
    const songs = typed ? [] : chosen.map(({ id, title, channel }) => ({ id, title, channel }));
    if (!allowed || (typed ? !lines.length : !songs.length)) return;
    const real = !typed && list && !list.search;
    const playlist = into === "new" ? app.createPlaylist(real ? list!.title : "New songs", null).id : into || null;
    void app.download(typed ? text : "", { songs, request, playlist, folder: folder || undefined, sub: real && sub ? list!.title : undefined });
    if (typed) text = "";
    if (into === "new") into = playlist ?? "";
    picked = new Set();
    tab = "downloads";
  }

  // --- SoundCloud, offered for a song YouTube blocked ---
  let sc = $state<Record<string, { busy: boolean; found: ScResult[]; note: string }>>({});
  const key = (x: FetchItem) => `${x.batch}.${x.i}`;
  async function onSoundCloud(x: FetchItem) {
    const k = key(x);
    sc[k] = { busy: true, found: [], note: "" };
    try {
      const { results } = await engine.searchSoundCloud(x.title);
      sc[k] = { busy: false, found: onceBy(results, (r) => r.url), note: results.length ? "" : "Nothing on SoundCloud matches that name." };
    } catch (e) {
      sc[k] = { busy: false, found: [], note: e instanceof Error ? e.message : String(e) };
    }
  }

  const RANK: Record<string, number> = { downloading: 0, retrying: 1, starting: 2, queued: 2, error: 3, done: 4, cancelled: 5 };
  // Blocked songs need the user, so they sit near the top of a long list.
  const rank = (x: FetchItem) => (x.status === "error" && x.blocked ? 0.5 : RANK[x.status]);
  const jobs = $derived([...app.fetches].sort((a, b) => rank(a) - rank(b) || (a.batch === b.batch ? a.i - b.i : 0)));
  const LABEL: Record<string, string> = {
    starting: "Looking it up", queued: "Waiting", downloading: "Downloading", retrying: "Trying again",
    done: "In the library", error: "Failed", cancelled: "Cancelled",
  };
  const close = () => (app.getSongs = null);
  let box: HTMLTextAreaElement | undefined = $state();
  $effect(() => { if (!onPhone) box?.focus(); });
</script>

<svelte:window onkeydown={(e) => { if (e.key === "Escape") close(); }} />

<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
<div class="scrim" onclick={(e) => e.target === e.currentTarget && close()}>
  <div class="dlg" role="dialog" aria-modal="true" aria-label="Get songs">
    <header>
      <h2 class="h2">Get songs</h2>
      <div class="seg" role="group" aria-label="View">
        <button aria-pressed={tab === "find"} onclick={() => (tab = "find")}>Find</button>
        <button aria-pressed={tab === "downloads"} onclick={() => (tab = "downloads")}>Downloads{live ? ` (${live})` : ""}</button>
      </div>
      <button class="iconbtn" onclick={close} aria-label="Close"><XIcon size={16} /></button>
    </header>

    {#if tab === "find"}
      <div class="ask">
        <textarea class="input" rows={Math.min(5, Math.max(1, text.split("\n").length))} bind:this={box} bind:value={text} disabled={!allowed}
          aria-label="Playlist link, song link or song name" placeholder="Paste a playlist or song link, or type a song name"
          onkeydown={(e) => { if (e.key === "Enter" && !e.shiftKey && (lines.length < 2 || e.ctrlKey || e.metaKey)) { e.preventDefault(); void look(); } }}></textarea>
        <button class="btn primary" onclick={look} disabled={!allowed || kind === "none" || loading}>
          {#if kind === "many" || kind === "link"}<DownloadSimpleIcon size={15} /> Download{kind === "many" ? ` ${lines.length}` : ""}
          {:else}<MagnifyingGlassIcon size={15} /> {kind === "list" ? "Open playlist" : "Find"}{/if}
        </button>
      </div>
      {#if !allowed}<p class="note bad">Downloading needs non-commercial use on (Settings).</p>{/if}
      {#if problem}<p class="note bad" role="alert">{problem}</p>{/if}
      {#if isBlock(problem)}{@render help()}{/if}

      {#if loading}
        <div class="mid"><span class="spin" aria-hidden="true"></span><p class="muted">{kind === "list" ? "Reading the playlist. A long one takes a few seconds." : "Searching"}</p></div>
      {:else if list?.songs.length}
        <div class="top">
          <div class="what">
            <strong title={list.title}>{list.search ? `Results for "${list.title}"` : list.title}</strong>
            <span class="muted">{list.songs.length} songs{list.by ? `, ${list.by}` : ""}{list.more ? ". Only the first ones are shown" : ""}{list.hidden ? `. ${list.hidden} private or deleted` : ""}{owned.size ? `. ${owned.size} already in your library` : ""}</span>
          </div>
          {#if !list.search}<input class="input" type="search" bind:value={filter} placeholder="Filter" aria-label="Filter the songs" />{/if}
        </div>
        <div class="tools">
          <label class="tick"><input type="checkbox" checked={allOn} onchange={(e) => all(e.currentTarget.checked)} /> {filter ? "All shown" : "All"}</label>
          {#if owned.size}<button class="btn sm ghost" onclick={() => (picked = new Set([...picked].filter((id) => !owned.has(id))))}>Leave out songs I have</button>{/if}
          <span class="muted count">{chosen.length} chosen{secs ? `, ${long(secs)}` : ""}</span>
        </div>
        <div class="rows" bind:clientHeight={viewH} onscroll={(e) => (scrollTop = e.currentTarget.scrollTop)}>
          <div style:height={`${from * ROW}px`}></div>
          {#each shown.slice(from, to) as r, k (r.id)}
            <label class="row" class:on={picked.has(r.id)}>
              <input type="checkbox" checked={picked.has(r.id)} onclick={(e) => toggle(from + k, e.shiftKey)} />
              <img src={r.thumb} alt="" loading="lazy" />
              <span class="nm"><b title={r.name}>{r.name}</b><small>{r.channel}</small></span>
              {#if owned.has(r.id)}<span class="chip">In library</span>{/if}
              <span class="mono">{len(r.duration)}</span>
            </label>
          {:else}
            <p class="muted none">No song here matches "{filter}".</p>
          {/each}
          <div style:height={`${Math.max(0, shown.length - to) * ROW}px`}></div>
        </div>
      {:else if !problem}
        <div class="mid">
          <p>Playlists, albums and channels from YouTube and YouTube Music open here, so you can pick the songs you want.</p>
          <p class="muted">Links from SoundCloud, Spotify, Apple Music and more work for single songs. Several lines at once are fine too.</p>
        </div>
      {/if}

      <div class="dest">
        <label class="f"><span>Save in</span>
          <span class="pair">
            <select class="input" value={folder} onchange={(e) => place(e.currentTarget.value)}>
              <option value="">MyDJ folder</option>
              {#each places as d (d)}<option value={d}>{onPhone ? titleFromPath(d) : d}</option>{/each}
            </select>
            {#if !onPhone}<button class="btn" onclick={choose}><FolderOpenIcon size={15} /> Choose</button>{/if}
          </span>
        </label>
        <label class="f"><span>Add to playlist</span>
          <select class="input" bind:value={into}>
            <option value="">None</option>
            <option value="new">New playlist{list && !list.search ? `: ${list.title}` : ""}</option>
            {#each app.settings.playlists as p (p.id)}<option value={p.id}>{p.name}</option>{/each}
          </select>
        </label>
        {#if list && !list.search}<label class="tick wide"><input type="checkbox" bind:checked={sub} /> Put them in a folder named "{list.title}"</label>{/if}
      </div>
      {#if !onPhone && !isBlock(problem)}<YtSignIn />{/if}
      <footer>
        <span class="muted">For personal, non-commercial use. Only download what you have the right to.</span>
        {#if app.timeline && chosen.length === 1}
          <button class="btn" onclick={() => start(true)} title="Download, then play it after the next song"><MusicNotesPlusIcon size={15} /> Download and play next</button>
        {/if}
        <button class="btn primary" onclick={() => start(false)} disabled={!allowed || !chosen.length}>
          <DownloadSimpleIcon size={15} /> Download{chosen.length ? ` ${chosen.length} song${chosen.length === 1 ? "" : "s"}` : ""}
        </button>
      </footer>
    {:else}
      {#if blocked}{@render help()}{:else if !onPhone}<YtSignIn />{/if}
      {#if jobs.length}
        <ul class="rows jobs">
          {#each jobs as x (key(x))}
            <li class={x.status}>
              <span class="ic">
                {#if x.status === "done"}<CheckIcon size={14} weight="bold" />
                {:else if x.status === "error"}<WarningIcon size={14} weight="bold" />
                {:else if x.status === "downloading"}<span class="spin" aria-hidden="true"></span>{/if}
              </span>
              <span class="nm">
                <b title={x.query}>{x.title || x.query}</b>
                <small title={x.error}>{LABEL[x.status] ?? x.status}{x.status === "downloading" && x.percent > 0 ? ` ${Math.round(x.percent)}%` : ""}{x.error && x.status !== "done" ? `: ${x.error}` : ""}</small>
                {#if x.status === "error" && x.blocked && x.title}
                  {@const m = sc[key(x)]}
                  {#if !m?.found.length}
                    <span><button class="btn sm" disabled={m?.busy} onclick={() => onSoundCloud(x)}>{m?.busy ? "Looking on SoundCloud" : "Find it on SoundCloud"}</button></span>
                  {:else}
                    <span class="alt">From SoundCloud instead. Check it is the right version:</span>
                    {#each m.found as r (r.url)}
                      <span class="match">
                        <span class="nm"><b title={r.title}>{r.title}</b><small>{r.channel}{r.duration ? `, ${len(r.duration)}` : ""}</small></span>
                        <button class="btn sm" disabled={!allowed} onclick={() => app.takeInstead(x, r.url)}>Download this one</button>
                      </span>
                    {/each}
                  {/if}
                  {#if m?.note}<small class="alt">{m.note}</small>{/if}
                {/if}
                {#if x.status === "downloading"}<span class="bar"><i style:transform={`scaleX(${Math.max(0.03, x.percent / 100)})`}></i></span>{/if}
              </span>
              {#if !OVER.includes(x.status)}<button class="iconbtn" onclick={() => app.cancelFetch(x)} aria-label={`Cancel ${x.title || x.query}`}><XIcon size={14} /></button>{/if}
            </li>
          {/each}
        </ul>
      {:else}
        <div class="mid"><p class="muted">No downloads yet. Songs you pick show up here while they arrive.</p></div>
      {/if}
      <footer>
        <span class="muted" role="status">{live ? `${live} to go. You can close this window, they keep coming.` : ""}</span>
        {#if jobs.length > live}<button class="btn ghost" onclick={() => app.clearFetches()}>Clear finished</button>{/if}
        {#if failed && !live}<button class="btn" onclick={() => app.retryFetches()}>Try {failed} again</button>{/if}
        {#if live}<button class="btn" onclick={() => app.cancelFetch()}>Cancel all</button>{/if}
      </footer>
    {/if}
  </div>
</div>

{#snippet help()}
  <div class="help" role="alert">
    <strong>YouTube is asking to confirm you are not a bot.</strong>
    <p>It blocks some connections for a while. Try, in this order:</p>
    <ul>
      <li>Wait an hour, or switch network (a phone hotspot works). Turn a VPN off.</li>
      <li>Update MyDJ (Settings, About and help).</li>
      {#if onPhone}<li>On the computer, open Get songs and use your YouTube sign-in there.</li>
      {:else}<li>Use your YouTube sign-in (below), then try again.</li>{/if}
      <li>Take the song from SoundCloud: press "Find it on SoundCloud" under a blocked song.</li>
    </ul>
    {#if !onPhone}<YtSignIn />{/if}
  </div>
{/snippet}

<style>
  .scrim { position: fixed; inset: 0; z-index: 70; display: grid; place-items: center; padding: 12px; background: color-mix(in oklab, #000 62%, transparent); }
  .dlg { width: min(820px, 100%); height: min(780px, calc(100dvh - 24px)); display: flex; flex-direction: column; gap: 12px; padding: 0 20px 16px; background: var(--panel); border: 1px solid var(--line-hi); border-radius: 10px; box-shadow: 0 24px 64px #000a; overflow: auto; }
  header { display: flex; align-items: center; gap: 16px; height: 52px; flex: none; margin: 0 -20px; padding: 0 12px 0 20px; border-bottom: 1px solid var(--line); }
  header .iconbtn { margin-left: auto; }
  .h2 { font-size: 16px; margin: 0; }
  p { margin: 0; line-height: 1.5; }
  .ask { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 8px; align-items: start; }
  .ask textarea { min-height: 38px; width: 100%; resize: none; }
  .ask .btn { height: 38px; }
  .note { font-size: 13px; }
  .bad { color: var(--danger); }
  .mid { flex: 1; min-height: 0; display: grid; align-content: center; justify-items: center; gap: 10px; text-align: center; padding: 0 24px; }
  .mid p { max-width: 52ch; }
  .top { display: flex; gap: 16px; align-items: center; }
  .what { flex: 1; min-width: 0; display: grid; gap: 2px; font-size: 12px; }
  .what strong { font-size: 15px; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .top .input { width: 180px; flex: none; }
  .tools { display: flex; align-items: center; gap: 12px; font-size: 13px; }
  .count { margin-left: auto; font-size: 12px; font-variant-numeric: tabular-nums; }
  .tick { display: inline-flex; align-items: center; gap: 8px; cursor: pointer; font-size: 13px; }
  .rows { flex: 1; min-height: 110px; overflow: auto; margin: 0; padding: 0; list-style: none; border-radius: var(--radius-sm); background: var(--well); box-shadow: inset 0 0 0 1px var(--line); }
  .row { height: 52px; display: grid; grid-template-columns: 14px 64px minmax(0, 1fr) auto 44px; gap: 12px; align-items: center; padding: 0 12px; cursor: pointer; border-bottom: 1px solid var(--line); user-select: none; }
  .row:hover { background: color-mix(in oklab, var(--raise) 60%, transparent); }
  .row.on { background: var(--raise); }
  .row > input { grid-column: 1; }
  .row > .mono { grid-column: 5; text-align: right; font-size: 12px; color: var(--text-2); }
  .row img { width: 64px; height: 36px; object-fit: cover; border-radius: 3px; background: var(--panel); }
  .nm { display: grid; gap: 1px; min-width: 0; }
  .nm b { font-weight: 500; font-size: 13px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .nm small { font-size: 12px; color: var(--muted); overflow: hidden; text-overflow: ellipsis; }
  .row small { white-space: nowrap; }
  .none { padding: 24px; text-align: center; }
  .jobs li { display: grid; grid-template-columns: 16px minmax(0, 1fr) 28px; gap: 12px; align-items: center; min-height: 48px; padding: 6px 12px; border-bottom: 1px solid var(--line); }
  .ic { display: grid; place-items: center; }
  .done .ic { color: #5ad17a; }
  .error .ic, .error small { color: var(--danger); }
  .cancelled b { color: var(--muted); }
  .help { display: grid; gap: 6px; flex: none; max-height: 55%; overflow: auto; padding: 10px 12px; font-size: 13px; border-radius: var(--radius-sm); border: 1px solid var(--line-hi); }
  .help ul { margin: 0; padding-left: 18px; line-height: 1.6; }
  .alt { font-size: 12px; margin-top: 4px; }
  .jobs li small.alt, .jobs li .match small { color: var(--muted); }
  .match { display: flex; align-items: center; gap: 10px; padding: 3px 0; }
  .match .nm { flex: 1; }
  .bar { height: 3px; margin-top: 4px; border-radius: 2px; background: var(--line); overflow: hidden; }
  .bar i { display: block; height: 100%; background: var(--accent); transform-origin: left; transition: transform 400ms var(--ease-out); }
  .spin { width: 12px; height: 12px; border-radius: 50%; border: 2px solid var(--line-hi); border-top-color: var(--accent); animation: spin 0.9s linear infinite; }
  .dest { display: grid; grid-template-columns: minmax(0, 3fr) minmax(0, 2fr); gap: 10px 16px; }
  .f { display: grid; gap: 5px; font-size: 12px; color: var(--muted); min-width: 0; }
  .pair { display: flex; gap: 8px; }
  .f .input { flex: 1; width: 100%; min-width: 0; }
  .wide { grid-column: 1 / -1; min-width: 0; overflow-wrap: anywhere; }
  footer { display: flex; align-items: center; justify-content: flex-end; gap: 8px; flex: none; }
  footer .muted { flex: 1; font-size: 11px; line-height: 1.4; }
  @keyframes spin { to { transform: rotate(360deg); } }
  @media (prefers-reduced-motion: reduce) { .spin { animation: none; } .bar i { transition: none; } }
  @media (max-width: 640px) {
    .scrim { padding: 0; }
    .dlg { width: 100%; height: 100dvh; padding: 0 14px calc(14px + env(safe-area-inset-bottom)); border: 0; border-radius: 0; }
    header { margin: 0 -14px; padding: env(safe-area-inset-top) 8px 0 14px; height: calc(52px + env(safe-area-inset-top)); gap: 10px; }
    .top .input { width: 110px; }
    .row { grid-template-columns: 14px 48px minmax(0, 1fr) auto 38px; gap: 10px; }
    .row img { width: 48px; height: 28px; }
    .dest { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 8px 10px; }
    footer { flex-wrap: wrap; }
    footer .muted { flex: 1 1 100%; }
    footer .btn { flex: 1; justify-content: center; }
  }
  @media (max-height: 560px) { .dlg { overflow: auto; } .rows { flex: none; height: 240px; } }
</style>
