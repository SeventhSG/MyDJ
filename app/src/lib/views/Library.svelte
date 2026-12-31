<script lang="ts">
  // The library works like a file explorer: playlists are folders you open, nest, rename and
  // delete. Each playlist can carry a genre; its songs are tagged with it, so MyDJ keeps a genre
  // together in the set and marks a change of genre with a clean move.
  import { open } from "@tauri-apps/plugin-dialog";
  import { app, titleFromPath, type Playlist } from "../state.svelte";
  import { engine, type Track } from "../engine";
  import { clock } from "../board";
  import PlaylistMenu from "../ui/PlaylistMenu.svelte";
  import FolderPlusIcon from "phosphor-svelte/lib/FolderPlusIcon";
  import FolderIcon from "phosphor-svelte/lib/FolderIcon";
  import FolderOpenIcon from "phosphor-svelte/lib/FolderOpenIcon";
  import PlaylistIcon from "phosphor-svelte/lib/PlaylistIcon";
  import MusicNotesIcon from "phosphor-svelte/lib/MusicNotesIcon";
  import MagnifyingGlassIcon from "phosphor-svelte/lib/MagnifyingGlassIcon";
  import DownloadSimpleIcon from "phosphor-svelte/lib/DownloadSimpleIcon";
  import MinusCircleIcon from "phosphor-svelte/lib/MinusCircleIcon";
  import CheckIcon from "phosphor-svelte/lib/CheckIcon";
  import PlusIcon from "phosphor-svelte/lib/PlusIcon";
  import PencilSimpleIcon from "phosphor-svelte/lib/PencilSimpleIcon";
  import TrashIcon from "phosphor-svelte/lib/TrashIcon";
  import CaretRightIcon from "phosphor-svelte/lib/CaretRightIcon";
  import CaretDownIcon from "phosphor-svelte/lib/CaretDownIcon";
  import MusicNotesPlusIcon from "phosphor-svelte/lib/MusicNotesPlusIcon";
  import SparkleIcon from "phosphor-svelte/lib/SparkleIcon";
  import ArrowUpIcon from "phosphor-svelte/lib/ArrowUpIcon";
  import ExportIcon from "phosphor-svelte/lib/ExportIcon";
  import ArchiveIcon from "phosphor-svelte/lib/ArchiveIcon";

  type Where = { kind: "all" } | { kind: "unsorted" } | { kind: "playlist"; id: string } | { kind: "disk"; dir: string };
  type SortKey = "order" | "title" | "artist" | "added" | "genre" | "bpm" | "key" | "time";
  const SORT_KEYS: SortKey[] = ["order", "title", "artist", "added", "genre", "bpm", "key", "time"];
  /** The sort the user picked last, kept between runs. The default, "order", is a playlist's own
   *  order inside a playlist and title A-Z everywhere else. */
  function loadSort(): { key: SortKey; dir: 1 | -1 } {
    try {
      const v = JSON.parse(localStorage.getItem("mydj.librarySort") ?? "null");
      if (v && SORT_KEYS.includes(v.key) && (v.dir === 1 || v.dir === -1)) return { key: v.key, dir: v.dir };
    } catch {
      // Storage can be blocked or hold junk: use the default.
    }
    return { key: "order", dir: 1 };
  }

  let where = $state<Where>({ kind: "all" });
  let query = $state("");
  let genreFilter = $state("");
  const savedSort = loadSort();
  let sortKey = $state<SortKey>(savedSort.key);
  let sortDir = $state<1 | -1>(savedSort.dir);
  let renaming = $state(false);
  let nameDraft = $state("");
  let confirmDelete = $state(false);
  let newName = $state("");
  let creating = $state<string | null | false>(false); // parent id (null = top level) while the new-playlist field is open
  let open_ = $state<Record<string, boolean>>({});
  let bulkGenre = $state("");

  // Remember the chosen sort between runs.
  $effect(() => {
    try {
      localStorage.setItem("mydj.librarySort", JSON.stringify({ key: sortKey, dir: sortDir }));
    } catch {
      // Storage full or blocked: the sort still works for this session.
    }
  });

  const cur = $derived(where.kind === "playlist" ? app.playlist(where.id) : undefined);
  // A deleted playlist (or one removed elsewhere) sends the view back to all songs.
  $effect(() => {
    if (where.kind === "playlist" && !cur) where = { kind: "all" };
  });

  // Adding songs to the open playlist: the whole library is listed, a tick means "in it".
  let adding = $state(false);
  let searchBox = $state<HTMLInputElement>();
  const have = $derived(new Set(adding && cur ? app.songsIn(cur.id) : []));
  /** The rows follow the playlist's own order. */
  const inOrder = $derived(where.kind === "playlist" && !adding);
  let menu = $state<{ paths: string[]; from: HTMLElement } | null>(null);

  const byPath = $derived(new Map(app.tracks.map((t) => [t.path, t])));
  const inAnyPlaylist = $derived(new Set(app.settings.playlists.flatMap((p) => p.songs)));

  /** Library folders and the sub-folders songs sit in: a read-only view of the disk. */
  const diskDirs = $derived.by(() => {
    const dirs = new Map<string, number>();
    for (const t of app.tracks) {
      const d = t.path.replace(/[\\/][^\\/]*$/, "");
      dirs.set(d, (dirs.get(d) ?? 0) + 1);
    }
    return [...dirs.entries()].sort((a, b) => a[0].localeCompare(b[0]));
  });

  const basePaths = $derived.by((): string[] => {
    if (where.kind === "playlist" && !adding) return cur ? app.songsIn(cur.id) : [];
    if (where.kind === "unsorted") return app.tracks.map((t) => t.path).filter((p) => !inAnyPlaylist.has(p));
    if (where.kind === "disk") {
      const dir = where.dir;
      return app.tracks.map((t) => t.path).filter((p) => p.replace(/[\\/][^\\/]*$/, "") === dir);
    }
    return app.tracks.map((t) => t.path);
  });

  /** The artist is the text before the first " - " in the title, or "" when there is none. */
  function artistOf(title: string): string {
    const i = title.indexOf(" - ");
    return i < 0 ? "" : title.slice(0, i).trim();
  }

  type Row = Track & { genre: string; guess: boolean; missing: boolean };
  const rows = $derived.by((): Row[] => {
    const q = query.trim().toLowerCase();
    const g = genreFilter.toLowerCase();
    const out: Row[] = [];
    for (const p of new Set(basePaths)) {
      const t = byPath.get(p);
      // Without a tag of its own or its playlist's, a song shows the genre MyDJ hears, as a guess.
      const tag = app.genreOf(p);
      const genre = tag || (app.heard[p] ?? ""), guess = !tag && !!genre;
      const row: Row = t ? { ...t, title: t.title || titleFromPath(p), genre, guess, missing: false } : { path: p, title: titleFromPath(p), genre, guess, missing: true };
      if (q && !row.title.toLowerCase().includes(q) && !genre.toLowerCase().includes(q)) continue;
      if (g && genre.toLowerCase() !== g) continue;
      out.push(row);
    }
    // "order" outside a playlist means title A-Z; inside a playlist it keeps the playlist's own order.
    const k = sortKey === "order" && !inOrder ? "title" : sortKey;
    if (k === "order") return out;
    const val = (r: Row): string | number | null => {
      switch (k) {
        case "title": return credit(r.title).title || null;
        case "artist": return artistOf(r.title) || null;
        case "added": return r.added ?? null;
        case "genre": return r.genre || null;
        case "bpm": return r.bpm ?? null;
        case "key": return r.camelot || null;
        default: return r.duration ?? null; // time
      }
    };
    const text = (a: string, b: string) => a.localeCompare(b, undefined, { sensitivity: "base", numeric: true });
    return out.sort((a, b) => {
      const va = val(a), vb = val(b);
      // Missing values go last in both directions, so they are settled before the direction applies.
      if (va === null || vb === null) return va === vb ? 0 : va === null ? 1 : -1;
      let c = typeof va === "string" && typeof vb === "string" ? text(va, vb) : (va as number) - (vb as number);
      if (c === 0 && k === "artist") c = text(credit(a.title).title, credit(b.title).title);
      return c * sortDir;
    });
  });

  const picked = $derived(new Set(app.selected));
  const pickedHere = $derived(rows.filter((r) => picked.has(r.path)).length);

  // Only the rows on screen are drawn, so a library of thousands stays light.
  let narrow = $state(false);
  $effect(() => {
    const mq = window.matchMedia("(max-width: 760px), (max-height: 500px)");
    const on = () => (narrow = mq.matches);
    on();
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  });
  const ROW_H = $derived(narrow ? 48 : 32);
  // "Artist - Title" split into two columns, like every DJ browser.
  function credit(t: string): { title: string; artist: string } {
    const i = t.indexOf(" - ");
    return i > 0 ? { artist: t.slice(0, i), title: t.slice(i + 3) } : { artist: "", title: t };
  }
  // Camelot keys on the wheel's hues, the same as the deck readout.
  function keyHue(k?: string | null) {
    const m = k?.match(/^(\d{1,2})([AB])$/);
    return m ? `hsl(${((+m[1] - 1) * 30) % 360} 70% ${m[2] === "B" ? 62 : 48}%)` : "transparent";
  }
  const inSet = $derived(new Set(app.timeline?.decks.map((d) => d.path) ?? []));
  let scrollTop = $state(0);
  let viewH = $state(600);
  const first = $derived(Math.max(0, Math.floor(scrollTop / ROW_H) - 8));
  const last = $derived(Math.min(rows.length, Math.ceil((scrollTop + viewH) / ROW_H) + 8));

  // Phones: the collection tree opens over the songs instead of beside them.
  let browsing = $state(false);
  const arriving = $derived(app.fetches.filter((x) => !["done", "error", "cancelled"].includes(x.status)).length);
  /** The Get songs window, set to the folder or playlist on screen. */
  function openYouTube() {
    app.getSongs = { folder: where.kind === "disk" ? where.dir : undefined, playlist: cur?.id ?? null };
  }

  function go(w: Where) {
    where = w;
    browsing = false;
    renaming = false;
    confirmDelete = false;
    if (adding) stopAdding();
    menu = null;
    toTop();
  }

  let table = $state<HTMLElement>();
  function toTop() {
    scrollTop = 0;
    if (table) table.scrollTop = 0;
  }

  function startAdding() {
    adding = true;
    creating = false;
    renaming = false;
    confirmDelete = false;
    query = "";
    genreFilter = "";
    toTop();
    setTimeout(() => searchBox?.focus());
  }

  function stopAdding() {
    adding = false;
    query = "";
    genreFilter = "";
    toTop();
  }

  function addOrTakeOut(path: string) {
    if (!cur) return;
    if (have.has(path)) app.takeOut(cur.id, [path]);
    else app.addToPlaylist(cur.id, [path]);
  }

  function openMenu(paths: string[], e: MouseEvent) {
    const from = e.currentTarget as HTMLElement;
    menu = menu?.from === from ? null : { paths, from };
  }

  function crumbs(): Playlist[] {
    const out: Playlist[] = [];
    let p = cur;
    for (let g = 0; p && g < 32; g++) {
      out.unshift(p);
      p = app.playlist(p.parent);
    }
    return out;
  }

  function sortBy(k: SortKey) {
    const now = sortKey === "order" && !inOrder ? "title" : sortKey;
    if (now === k) { sortKey = k; sortDir = sortDir === 1 ? -1 : 1; }
    else { sortKey = k; sortDir = 1; }
  }

  // The sort dropdown mirrors the header clicks: one value per key and direction.
  const sortValue = $derived(`${sortKey === "order" && !inOrder ? "title" : sortKey}:${sortDir}`);
  const sortLabel: Record<SortKey, string> = {
    order: "Playlist order", title: "Title", artist: "Artist", added: "Added",
    genre: "Genre", bpm: "BPM", key: "Key", time: "Time",
  };
  const sortOptions = $derived.by((): [string, string][] => {
    const opts: [string, string][] = [
      ["title:1", "Title A-Z"], ["title:-1", "Title Z-A"],
      ["artist:1", "Artist A-Z"], ["artist:-1", "Artist Z-A"],
      ["added:-1", "Newest first"], ["added:1", "Oldest first"],
      ["genre:1", "Genre A-Z"], ["genre:-1", "Genre Z-A"],
      ["bpm:1", "BPM low to high"], ["bpm:-1", "BPM high to low"],
      ["key:1", "Key"],
      ["time:1", "Shortest first"], ["time:-1", "Longest first"],
    ];
    if (inOrder) opts.unshift(["order:1", "Playlist order"]);
    if (!opts.some(([v]) => v === sortValue)) {
      const [k, d] = sortValue.split(":");
      opts.push([sortValue, `${sortLabel[k as SortKey]}${d === "-1" ? " (reversed)" : ""}`]);
    }
    return opts;
  });

  function pickSort(v: string) {
    const [k, d] = v.split(":");
    if (!SORT_KEYS.includes(k as SortKey)) return;
    sortKey = k as SortKey;
    sortDir = d === "-1" ? -1 : 1;
  }

  /** The tick box of row i. With Shift, every row from the last one ticked gets the same state. */
  let lastTick = "";
  function tick(path: string, i: number, e: MouseEvent) {
    const j = e.shiftKey && lastTick ? rows.findIndex((r) => r.path === lastTick) : -1;
    lastTick = path;
    const span = j < 0 ? [path] : rows.slice(Math.min(i, j), Math.max(i, j) + 1).map((r) => r.path);
    if (adding && cur) {
      if (span.length === 1) addOrTakeOut(path);
      else if (have.has(path)) app.takeOut(cur.id, span);
      else app.putIn(cur.id, span);
    } else if (span.length === 1) toggle(path);
    else app.selected = picked.has(path) ? app.selected.filter((p) => !span.includes(p)) : [...new Set([...app.selected, ...span])];
  }

  function toggle(path: string) {
    app.selected = picked.has(path) ? app.selected.filter((p) => p !== path) : [...app.selected, path];
  }

  function toggleAll() {
    const paths = rows.map((t) => t.path);
    const all = paths.length > 0 && paths.every((p) => picked.has(p));
    app.selected = all ? app.selected.filter((p) => !paths.includes(p)) : [...new Set([...app.selected, ...paths])];
  }

  let newGenre = $state("");
  function startCreate(parent: string | null) {
    creating = parent;
    newName = "";
    newGenre = "";
    browsing = false;
  }

  /** Make the playlist, put the picked songs in it and open it: one step. */
  function finishCreate() {
    if (creating === false) return;
    const name = newName.trim();
    if (!name) return;
    const p = app.createPlaylist(name, creating);
    if (newGenre.trim()) app.updatePlaylist(p.id, { genre: newGenre.trim() });
    const paths = app.selected.filter((x) => byPath.has(x));
    if (paths.length) {
      app.addToPlaylist(p.id, paths);
      app.selected = [];
      app.toast(`${name} made with ${paths.length} song${paths.length === 1 ? "" : "s"}`);
    }
    if (creating) open_[creating] = true;
    creating = false;
    go({ kind: "playlist", id: p.id });
    if (!paths.length && app.tracks.length) startAdding();      // an empty playlist: straight to choosing its songs
  }

  function startRename() {
    if (!cur) return;
    nameDraft = cur.name;
    renaming = true;
  }

  function finishRename() {
    if (cur && nameDraft.trim()) app.updatePlaylist(cur.id, { name: nameDraft });
    renaming = false;
  }

  function doDelete() {
    if (!cur) return;
    const parent = cur.parent;
    const n = app.subtree(cur.id).length;
    const undo = app.deletePlaylist(cur.id);
    app.toast(n > 1 ? `Deleted the playlist and ${n - 1} inside it. The songs stay in the library.` : "Playlist deleted. Its songs stay in the library.", "info", undo);
    go(parent ? { kind: "playlist", id: parent } : { kind: "all" });
  }

  function removePickedHere() {
    if (!cur) return;
    const paths = rows.filter((r) => picked.has(r.path)).map((r) => r.path);
    app.takeOut(cur.id, paths);
    app.selected = app.selected.filter((p) => !paths.includes(p));
  }

  function setPickedGenre() {
    const paths = rows.filter((r) => picked.has(r.path)).map((r) => r.path);
    if (!paths.length) return;
    app.setSongGenre(paths, bulkGenre);
    app.toast(bulkGenre.trim() ? `${paths.length} song${paths.length === 1 ? "" : "s"} tagged ${bulkGenre.trim()}` : "Song genres reset to their playlist's");
    bulkGenre = "";
  }

  /** A folder on disk becomes a playlist with the same songs (nothing on disk changes). */
  function importDir(dir: string) {
    const p = app.createPlaylist(titleFromPath(dir), null);
    app.addToPlaylist(p.id, basePathsOf(dir));
    go({ kind: "playlist", id: p.id });
    app.toast(`${p.name} is a playlist now. Give it a genre so MyDJ knows how to mix it.`);
  }

  function basePathsOf(dir: string): string[] {
    return app.tracks.map((t) => t.path).filter((p) => p.replace(/[\\/][^\\/]*$/, "") === dir);
  }

  /** Open the set setup with the songs you picked, or, with fewer than two picked, this view's songs. */
  const pickedList = $derived(app.selected.filter((p) => byPath.has(p)));
  function prepHere() {
    const paths = pickedList.length >= 2 ? pickedList : rows.map((r) => r.path).filter((p) => byPath.has(p));
    if (paths.length < 2) {
      app.toast("A set needs at least two songs", "error");
      return;
    }
    app.selected = paths;
    app.setupOpen = true;
  }

  async function addFolder() {
    const dir = await open({ directory: true, multiple: false, title: "Add a music folder" });
    if (typeof dir === "string") await app.addFolder(dir);
  }

  const title = $derived(
    where.kind === "playlist" ? cur?.name ?? "" : where.kind === "unsorted" ? "Not in a playlist" : where.kind === "disk" ? titleFromPath(where.dir) : "All songs",
  );
</script>

{#snippet tree(parent: string | null, depth: number)}
  {#each app.children(parent) as p (p.id)}
    {@const kids = app.children(p.id).length > 0}
    {@const isOpen = open_[p.id] ?? false}
    {@const here = where.kind === "playlist" && where.id === p.id}
    <div class="node" class:on={here} style:padding-left={`${8 + depth * 14}px`}>
      <button class="caret" aria-label={isOpen ? "Collapse" : "Expand"} disabled={!kids} onclick={() => (open_[p.id] = !isOpen)}>
        {#if kids}{#if isOpen}<CaretDownIcon size={11} />{:else}<CaretRightIcon size={11} />{/if}{/if}
      </button>
      <button class="nlabel" onclick={() => go({ kind: "playlist", id: p.id })} title={p.name}>
        {#if here}<FolderOpenIcon size={15} weight="fill" />{:else}<FolderIcon size={15} />{/if}
        <span class="nname">{p.name}</span>
        {#if p.genre}<span class="chip">{p.genre}</span>{/if}
        <span class="count mono">{app.songsIn(p.id).length}</span>
      </button>
    </div>
    {#if isOpen && kids}{@render tree(p.id, depth + 1)}{/if}
  {/each}
{/snippet}

<datalist id="genres">
  {#each app.genreList as g}<option value={g}></option>{/each}
</datalist>

<section class="lib" class:browsing>
  <aside class="side">
    <div class="group">
      <div class="ghead"><span class="silk">Collection</span><button class="btn sm ghost closeb" onclick={() => (browsing = false)}>Done</button></div>
      <button class="node top" class:on={where.kind === "all"} onclick={() => go({ kind: "all" })}>
        <MusicNotesIcon size={15} /><span class="nname">All songs</span><span class="count mono">{app.tracks.length}</span>
      </button>
      <button class="node top" class:on={where.kind === "unsorted"} onclick={() => go({ kind: "unsorted" })}>
        <PlaylistIcon size={15} /><span class="nname">Not in a playlist</span><span class="count mono">{app.tracks.filter((t) => !inAnyPlaylist.has(t.path)).length}</span>
      </button>
    </div>

    <div class="group grow">
      <div class="ghead">
        <span class="silk">Playlists</span>
        <button class="iconbtn" title="Import a deck file made on another PC" aria-label="Import deck" disabled={!!app.deckJob}
          onclick={async () => { const p = await app.importDeck(); if (p) go({ kind: "playlist", id: p.id }); }}><ArchiveIcon size={14} /></button>
        <button class="iconbtn" title="New playlist" aria-label="New playlist" onclick={() => startCreate(null)}><PlusIcon size={14} /></button>
      </div>
      <div class="treebox">
        {@render tree(null, 0)}
        {#if !app.settings.playlists.length && creating === false}
          <p class="muted small pad">Make playlists like folders: Rap, Pop-folk, Rock... Give each a genre and MyDJ will know when the mood switches.</p>
        {/if}
      </div>
    </div>

    <div class="group">
      <div class="ghead">
        <span class="silk">Folders on disk</span>
        <button class="iconbtn" title="Add a music folder" aria-label="Add a music folder" onclick={addFolder}><FolderPlusIcon size={14} /></button>
      </div>
      <div class="diskbox">
        {#each diskDirs as [dir, n] (dir)}
          <div class="node disk" class:on={where.kind === "disk" && where.dir === dir}>
            <button class="nlabel" onclick={() => go({ kind: "disk", dir })} title={dir}>
              <FolderIcon size={14} /><span class="nname">{titleFromPath(dir)}</span><span class="count mono">{n}</span>
            </button>
          </div>
        {:else}
          <p class="muted small pad">No folders yet.</p>
        {/each}
      </div>
    </div>

    <button class="btn yt" onclick={openYouTube}><DownloadSimpleIcon size={15} /> {arriving ? `Getting ${arriving} song${arriving === 1 ? "" : "s"}` : "Get songs from YouTube"}</button>
  </aside>

  <div class="main">
    <header class="top">
      <div class="titleblock">
        <button class="btn sm browse" onclick={() => (browsing = true)}><FolderIcon size={14} /> Playlists and folders</button>
        <nav class="crumbs" aria-label="Where you are">
          <button class="crumb" onclick={() => go({ kind: "all" })}>Library</button>
          {#if where.kind === "playlist"}
            {#each crumbs() as c (c.id)}<CaretRightIcon size={10} /><button class="crumb" onclick={() => go({ kind: "playlist", id: c.id })}>{c.name}</button>{/each}
          {:else if where.kind === "disk"}<CaretRightIcon size={10} /><span class="muted" title={where.dir}>{where.dir}</span>{/if}
        </nav>
        {#if renaming && cur}
          <!-- svelte-ignore a11y_autofocus -->
          <input class="input renin" bind:value={nameDraft} autofocus
            onkeydown={(e) => { if (e.key === "Enter") finishRename(); if (e.key === "Escape") renaming = false; }} onblur={finishRename} />
        {:else}
          <h1 class="h1">{adding ? `Add songs to ${title}` : title}</h1>
        {/if}
        <p class="sub">
          {#if adding}Tick a song to put it in, tick it again to take it out. {have.size} in {title} now.{:else}
          {rows.length} song{rows.length === 1 ? "" : "s"}{app.selected.length ? `, ${app.selected.length} picked for the set` : ""}
          {#if cur}{#if app.playlistGenre(cur.id) && !cur.genre}, genre {app.playlistGenre(cur.id)} from its parent{/if}{/if}{/if}
        </p>
      </div>
      <div class="actions">
        {#if adding}
          <button class="btn" onclick={openYouTube}><DownloadSimpleIcon size={15} /> Get songs from YouTube</button>
          <button class="btn primary" onclick={stopAdding}><CheckIcon size={15} weight="bold" /> Done</button>
        {:else}
        {#if cur}
          <button class="btn" onclick={startAdding}><PlusIcon size={15} weight="bold" /> Add songs</button>
          {#if cur.parent}
            <button class="btn ghost" title="Up one level" onclick={() => go({ kind: "playlist", id: cur.parent! })}><ArrowUpIcon size={15} /></button>
          {/if}
          <label class="genre">
            <span class="label">Genre</span>
            <input class="input gin" list="genres" placeholder="None" value={cur.genre}
              onchange={(e) => app.updatePlaylist(cur.id, { genre: (e.currentTarget as HTMLInputElement).value })} />
          </label>
          <button class="btn" onclick={() => { open_[cur.id] = true; startCreate(cur.id); }}><PlusIcon size={15} /> Playlist inside</button>
          <button class="btn" onclick={startRename}><PencilSimpleIcon size={15} /> Rename</button>
          <button class="btn" disabled={!!app.deckJob || !app.songsIn(cur.id).length} onclick={() => app.exportDeck(cur.name, app.songsIn(cur.id))}
            title="Write this playlist, with everything MyDJ learned about its songs, to one file you can import on another PC">
            <ExportIcon size={15} /> {app.deckJob?.stage === "export" ? `Exporting ${Math.min(app.deckJob.i + 1, app.deckJob.n)} of ${app.deckJob.n}...` : "Export"}</button>
          {#if confirmDelete}
            <button class="btn danger" onclick={doDelete}><TrashIcon size={15} /> Delete {cur.name}?</button>
            <button class="btn ghost" onclick={() => (confirmDelete = false)}>Keep</button>
          {:else}
            <button class="btn" onclick={() => (confirmDelete = true)} title="Delete this playlist (songs stay in the library)"><TrashIcon size={15} /></button>
          {/if}
        {:else if where.kind === "disk"}
          <button class="btn" onclick={() => where.kind === "disk" && importDir(where.dir)}><PlaylistIcon size={15} /> Make it a playlist</button>
          {#if app.settings.folders.includes(where.dir)}
            <button class="btn ghost" onclick={() => { if (where.kind === "disk") { app.removeFolder(where.dir); go({ kind: "all" }); } }}>Remove from library</button>
          {/if}
        {:else}
          <button class="btn" onclick={() => startCreate(null)}><PlusIcon size={15} /> New playlist</button>
          <button class="btn" onclick={openYouTube}><DownloadSimpleIcon size={15} /> Get songs</button>
          <button class="btn" disabled={!!app.deckJob} onclick={async () => { const p = await app.importDeck(); if (p) go({ kind: "playlist", id: p.id }); }}
            title="Open a .mydjdeck file made on another PC: its songs and everything MyDJ learned about them">
            <ArchiveIcon size={15} /> {app.deckJob?.stage === "import" ? "Importing..." : "Import deck"}</button>
        {/if}
        {#if app.timeline && app.newPicks.length}
          <button class="btn primary" onclick={() => app.addToSet()}>Add {app.newPicks.length} to the set</button>
        {:else if app.timeline && app.adding}
          <button class="btn" disabled>Adding {app.adding}...</button>
        {:else}
          <button class="btn primary" disabled={rows.length < 2 && pickedList.length < 2} onclick={prepHere}><SparkleIcon size={15} weight="bold" /> {pickedList.length >= 2 ? `Prep ${pickedList.length} picked` : `Prep ${where.kind === "all" ? "set" : "this"}`}</button>
        {/if}
        {/if}
      </div>
    </header>

    <div class="tilewrap">
    {#if cur && !adding && app.children(cur.id).length}
      <div class="tiles">
        {#each app.children(cur.id) as c (c.id)}
          <button class="tile" onclick={() => go({ kind: "playlist", id: c.id })}>
            <FolderIcon size={18} weight="duotone" />
            <span class="tname">{c.name}</span>
            <span class="muted small">{app.songsIn(c.id).length} songs{c.genre ? `, ${c.genre}` : ""}</span>
          </button>
        {/each}
      </div>
    {:else if where.kind === "all" && app.children(null).length}
      <div class="tiles">
        {#each app.children(null) as c (c.id)}
          <button class="tile" onclick={() => go({ kind: "playlist", id: c.id })}>
            <FolderIcon size={18} weight="duotone" />
            <span class="tname">{c.name}</span>
            <span class="muted small">{app.songsIn(c.id).length} songs{c.genre ? `, ${c.genre}` : ""}</span>
          </button>
        {/each}
      </div>
    {/if}
    </div>

    {#if creating !== false}
      <form class="mk" onsubmit={(e) => { e.preventDefault(); finishCreate(); }}>
        <!-- svelte-ignore a11y_autofocus -->
        <input class="input mkname" placeholder={creating ? `Playlist inside ${app.playlist(creating)?.name ?? ""}` : "Playlist name"} bind:value={newName} autofocus
          onkeydown={(e) => e.key === "Escape" && (creating = false)} />
        <input class="input gin" list="genres" placeholder="Genre (optional)" bind:value={newGenre} />
        <button class="btn primary" type="submit" disabled={!newName.trim()}><PlusIcon size={15} /> {pickedList.length ? `Create with ${pickedList.length} picked` : "Create"}</button>
        <button class="btn ghost" type="button" onclick={() => (creating = false)}>Cancel</button>
      </form>
    {/if}

    <div class="tools">
      <label class="search">
        <MagnifyingGlassIcon size={15} />
        <input class="input" placeholder={adding ? "Search your library" : "Search songs or genres"} bind:value={query} bind:this={searchBox} oninput={toTop} />
      </label>
      <select class="input sel" bind:value={genreFilter} aria-label="Show one genre">
        <option value="">Every genre</option>
        {#each app.genreList as g}<option value={g}>{g}</option>{/each}
      </select>
      <select class="input sel" aria-label="Sort songs" value={sortValue}
        onchange={(e) => pickSort((e.currentTarget as HTMLSelectElement).value)}>
        {#each sortOptions as [v, label] (v)}<option value={v}>{label}</option>{/each}
      </select>
      {#if pickedHere && !adding}
        <div class="bulk">
          <span class="small">{pickedHere} picked</span>
          <button class="btn" aria-haspopup="dialog" onclick={(e) => openMenu(rows.filter((r) => picked.has(r.path) && !r.missing).map((r) => r.path), e)}><PlusIcon size={14} /> Add to playlist</button>
          {#if cur}<button class="btn" onclick={removePickedHere}><MinusCircleIcon size={14} /> Remove from {cur.name}</button>{/if}
          <input class="input gin" list="genres" placeholder="Genre" bind:value={bulkGenre} onkeydown={(e) => e.key === "Enter" && setPickedGenre()} />
          <button class="btn" onclick={setPickedGenre}>Tag</button>
          <button class="btn ghost" onclick={() => (app.selected = [])}>Clear picks</button>
        </div>
      {/if}
    </div>

    {#if app.settings.folders.length === 0}
      <div class="empty">
        <h2 class="h2">Point MyDJ at your music</h2>
        <p class="muted">Add a folder with MP3, FLAC, WAV or M4A files. Nothing is moved or changed; playlists live in MyDJ.</p>
        <button class="btn primary" onclick={addFolder}><FolderPlusIcon size={16} weight="bold" /> Add a music folder</button>
      </div>
    {:else if app.scanning && app.tracks.length === 0}
      <div class="rows">
        {#each Array(8) as _}<div class="row skel"><span></span><span></span><span></span></div>{/each}
      </div>
    {:else if rows.length === 0}
      <div class="empty">
        {#if query || genreFilter}
          <p class="muted">Nothing matches{query ? ` "${query}"` : ""}{genreFilter ? ` in ${genreFilter}` : ""}.</p>
          {#if adding}<button class="btn" onclick={openYouTube}><DownloadSimpleIcon size={15} /> Get it from YouTube</button>{/if}
        {:else if cur && !adding}
          <h2 class="h2">{cur.name} is empty</h2>
          <p class="muted">Choose songs from your library, or get new ones from YouTube.</p>
          <div class="actions">
            <button class="btn primary" onclick={startAdding}><PlusIcon size={15} weight="bold" /> Add songs</button>
            <button class="btn" onclick={openYouTube}><DownloadSimpleIcon size={15} /> Get songs from YouTube</button>
          </div>
        {:else}
          <p class="muted">No audio files here yet.</p>
        {/if}
      </div>
    {:else}
      <div class="rows" bind:this={table} bind:clientHeight={viewH} onscroll={(e) => { scrollTop = (e.currentTarget as HTMLElement).scrollTop; menu = null; }}>
        <div class="row head">
          {#if adding && cur}
            <button class="iconbtn all" title={`Add all ${rows.length} listed songs`} aria-label={`Add all ${rows.length} listed songs`} disabled={rows.every((t) => have.has(t.path))}
              onclick={() => app.putIn(cur.id, rows.map((t) => t.path))}><PlusIcon size={12} weight="bold" /></button>
          {:else}
            <input type="checkbox" aria-label="Pick all" checked={rows.every((t) => picked.has(t.path))} onchange={toggleAll} />
          {/if}
          <span class="hcell idx mh">#</span>
          {#each [["title", "Title"], ["artist", "Artist"], ["genre", "Genre"], ["bpm", "BPM"], ["key", "Key"], ["time", "Time"]] as [k, label]}
            <button class="hcell" class:mh={k === "artist" || k === "genre" || k === "time"} class:num={k === "bpm" || k === "time"} class:on={(sortKey === "order" && !inOrder ? "title" : sortKey) === k} onclick={() => sortBy(k as SortKey)}>{label}{#if (sortKey === "order" && !inOrder ? "title" : sortKey) === k}<i class="arrow">{sortDir === 1 ? "▴" : "▾"}</i>{/if}</button>
          {/each}
          <span></span>
        </div>
        <div style:height={`${rows.length * ROW_H}px`} class="space">
          {#each rows.slice(first, last) as t, i (t.path)}
            {@const c = credit(t.title)}
            <div class="row" class:sel={adding ? have.has(t.path) : picked.has(t.path)} class:onset={inSet.has(t.path)} style:transform={`translateY(${(first + i) * ROW_H}px)`}>
              <input type="checkbox" aria-label={adding ? `${t.title} in ${title}` : `Pick ${t.title}`} checked={adding ? have.has(t.path) : picked.has(t.path)} onclick={(e) => tick(t.path, first + i, e)} />
              <span class="mono idx mh">{first + i + 1}</span>
              <span class="ta" title={t.path}><span class="ta1">{c.title}{#if t.missing}<em class="err"> not on disk</em>{:else if t.error}<em class="err"> could not read</em>{/if}</span><span class="ta2">{c.artist || "Unknown artist"}</span></span>
              <span class="t mh" title={t.path}>{c.title}{#if t.missing}<em class="err"> not on disk</em>{:else if t.error}<em class="err"> could not read</em>{/if}</span>
              <span class="ar mh" title={c.artist}>{c.artist}</span>
              <input class="gcell mh" class:guess={t.guess && !app.settings.songGenre[t.path]} list="genres"
                title={t.guess ? "MyDJ's guess from listening. Type a genre to set your own." : undefined} value={app.settings.songGenre[t.path] ?? ""} placeholder={t.genre || "-"}
                aria-label={`Genre of ${t.title}${t.guess ? `, MyDJ's guess: ${t.genre}` : ""}`} onchange={(e) => app.setSongGenre([t.path], (e.currentTarget as HTMLInputElement).value)} />
              <span class="mono num">{t.bpm ? t.bpm.toFixed(0) : "-"}</span>
              <span class="mono key">{#if t.camelot}<i style:background={keyHue(t.camelot)}></i>{/if}{t.camelot ?? "-"}</span>
              <span class="mono num mh">{t.duration ? clock(t.duration) : "-"}</span>
              <span class="racts">
                {#if adding}
                  <button class="btn sm put" class:ghost={have.has(t.path)} aria-label={`${have.has(t.path) ? "Take out" : "Add"} ${t.title}`} onclick={() => addOrTakeOut(t.path)}>{#if have.has(t.path)}<CheckIcon size={13} weight="bold" /> Added{:else}<PlusIcon size={13} /> Add{/if}</button>
                {:else}
                {#if app.timeline && !t.missing}
                  <button class="btn sm ghost req" onclick={() => app.request(t.path)} title="Play after the next song"><MusicNotesPlusIcon size={14} /> Request</button>
                {/if}
                {#if !t.missing}
                  <button class="iconbtn" title="Add to playlist" aria-label={`Add ${t.title} to a playlist`} aria-haspopup="dialog" onclick={(e) => openMenu([t.path], e)}><PlusIcon size={14} /></button>
                {/if}
                {#if cur}
                  <button class="iconbtn" title={`Remove from ${cur.name} (the file stays)`} aria-label={`Remove ${t.title} from ${cur.name}`}
                    onclick={() => app.takeOut(cur.id, [t.path])}><MinusCircleIcon size={15} /></button>
                {/if}
                {/if}
              </span>
            </div>
          {/each}
        </div>
      </div>
    {/if}
  </div>
</section>

{#if menu}{#key menu}<PlaylistMenu paths={menu.paths} from={menu.from} onclose={() => (menu = null)} />{/key}{/if}

<style>
  /* A DJ browser: a full-height tree on the left, the track table filling the rest. */
  .lib { flex: 1; min-height: 0; display: grid; grid-template-columns: 248px minmax(0, 1fr); }
  .side { min-height: 0; display: grid; grid-template-rows: auto minmax(0, 1fr) auto auto; background: var(--panel); border-right: 1px solid var(--line); }
  .group { display: grid; gap: 2px; padding: 8px; min-height: 0; border-bottom: 1px solid var(--line); }
  .group.grow { grid-template-rows: auto minmax(0, 1fr); }
  .treebox { overflow: auto; min-height: 60px; }
  .diskbox { max-height: 150px; overflow: auto; }
  .ghead { display: flex; align-items: center; gap: 2px; height: 24px; padding: 0 0 0 8px; }
  .ghead .silk { margin-right: auto; }
  .ghead .iconbtn { width: 24px; height: 24px; }
  .node { display: flex; align-items: center; gap: 2px; border-radius: var(--radius-sm); min-width: 0; position: relative; color: var(--text-2); }
  .node.top { width: 100%; height: 30px; border: none; background: none; padding: 0 8px; gap: 8px; font-size: 13px; text-align: left; }
  .node:hover { background: var(--raise); color: var(--text); }
  .node.on { background: var(--raise); color: var(--text); box-shadow: inset 0 0 0 1px var(--line-hi); }
  .node.on::before { content: ""; position: absolute; left: -8px; top: 7px; bottom: 7px; width: 2px; border-radius: 0 2px 2px 0; background: var(--accent); }
  .node :global(svg) { color: var(--muted); flex: none; }
  .node.on :global(svg) { color: var(--accent); }
  .caret { width: 16px; height: 28px; border: none; background: none; color: var(--muted); padding: 0; display: grid; place-items: center; flex: none; }
  .nlabel { flex: 1; min-width: 0; height: 30px; border: none; background: none; display: flex; align-items: center; gap: 8px; padding: 0 6px 0 2px; font-size: 13px; text-align: left; color: inherit; }
  .node.disk .nlabel { padding-left: 8px; }
  .nname { flex: 1; min-width: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .count { font-size: 11px; color: var(--muted); }
  .chip { height: 18px; padding: 0 6px; font-size: 10px; max-width: 80px; overflow: hidden; text-overflow: ellipsis; }
  .newin { height: 28px; width: 100%; font-size: 13px; }
  .pad { padding: 4px 8px; margin: 0; }
  .yt { margin: 10px 12px; justify-content: center; }

  .main { min-width: 0; min-height: 0; display: flex; flex-direction: column; gap: 12px; padding: 16px 20px; }
  .main > .rows, .main > .empty { flex: 1 1 0; }
  .tilewrap:empty { display: none; }
  .top { display: flex; justify-content: space-between; align-items: end; gap: 16px; flex-wrap: wrap; }
  .titleblock { min-width: 0; display: grid; gap: 4px; }
  .crumbs { display: flex; align-items: center; gap: 4px; color: var(--muted); min-width: 0; font-size: 12px; }
  .crumbs span { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 420px; }
  .crumb { border: none; background: none; padding: 0; color: var(--muted); }
  .crumb:hover { color: var(--text); }
  .renin { font-size: 18px; font-weight: 600; height: 36px; width: 320px; }
  .sub { margin: 0; font-size: 12px; color: var(--muted); }
  .actions { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
  .genre { display: flex; align-items: center; gap: 8px; }
  .gin { width: 130px; }

  .mk { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; padding: 10px; border: 1px solid var(--line-hi); border-radius: var(--radius); background: var(--panel); }
  .mkname { flex: 1 1 200px; min-width: 0; }
  .tiles { display: grid; grid-template-columns: repeat(auto-fill, minmax(180px, 1fr)); gap: 8px; }
  .tile { display: grid; grid-template-columns: auto minmax(0, 1fr); grid-template-rows: auto auto; column-gap: 10px; row-gap: 2px; align-items: center; padding: 10px 12px; border-radius: var(--radius); border: 1px solid var(--line); background: var(--panel); text-align: left; transition: border-color 120ms var(--ease-out), background 120ms var(--ease-out); }
  .tile:hover { border-color: var(--line-hi); background: var(--raise); }
  .tile :global(svg) { grid-row: 1 / 3; color: var(--muted); }
  .tname { font-weight: 600; font-size: 13px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .tile .small { font-size: 11px; }

  .tools { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
  .search { position: relative; display: flex; align-items: center; color: var(--muted); }
  .search :global(svg) { position: absolute; left: 10px; pointer-events: none; }
  .search .input { padding-left: 32px; width: 260px; }
  .sel { padding: 0 8px; }
  .bulk { display: flex; gap: 8px; align-items: center; margin-left: auto; padding-left: 12px; border-left: 1px solid var(--line); font-size: 12px; color: var(--text-2); }

  /* The table: dense rows, hairlines, numbers right-aligned in mono, the key with its colour. */
  .rows { position: relative; overflow: auto; border: 1px solid var(--line); border-radius: var(--radius); background: var(--panel); min-height: 0; }
  .space { position: relative; }
  .row { display: grid; grid-template-columns: 16px 32px minmax(0, 1.4fr) minmax(0, 1fr) 120px 44px 52px 52px 148px; gap: 12px; align-items: center; padding: 0 12px; height: 32px; border-bottom: 1px solid color-mix(in oklab, var(--line) 70%, transparent); font-size: 13px; position: relative; }
  .space .row { position: absolute; left: 0; right: 0; top: 0; }
  .space .row:hover { background: color-mix(in oklab, var(--raise) 70%, var(--panel)); }
  .row.head { position: sticky; top: 0; height: 30px; background: var(--raise); border-bottom: 1px solid var(--line); z-index: 1; }
  .hcell { border: none; background: none; padding: 0; text-align: left; font: 600 9px/1 var(--sans); letter-spacing: 0.1em; text-transform: uppercase; color: var(--muted); white-space: nowrap; }
  button.hcell:hover, .hcell.on { color: var(--text); }
  .hcell.num { text-align: right; }
  .arrow { font-style: normal; margin-left: 4px; color: var(--accent); }
  .row.sel { background: color-mix(in oklab, var(--text) 4%, var(--panel)); }
  .row.onset::before { content: ""; position: absolute; left: 0; top: 8px; bottom: 8px; width: 2px; border-radius: 0 2px 2px 0; background: var(--accent); }
  .idx { font-size: 11px; color: var(--muted); text-align: right; }
  .ta { display: none; }
  .t { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; color: var(--text); font-weight: 500; }
  .ar { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; color: var(--text-2); }
  .num { font-size: 12px; color: var(--text-2); text-align: right; }
  .key { font-size: 12px; color: var(--text-2); display: flex; align-items: center; gap: 6px; }
  .key i { width: 6px; height: 6px; border-radius: 50%; flex: none; }
  .gcell { height: 24px; width: 100%; border: 1px solid transparent; background: transparent; border-radius: var(--radius-sm); padding: 0 6px; font-size: 12px; color: var(--text-2); outline: none; }
  .gcell:hover, .gcell:focus { border-color: var(--line); background: var(--well); color: var(--text); }
  .gcell::placeholder { color: var(--text-2); }
  .gcell.guess::placeholder { color: var(--muted); font-style: italic; opacity: 0.75; }
  .racts { display: flex; justify-content: end; align-items: center; gap: 2px; opacity: 0.85; }
  .err { color: var(--danger); font-style: normal; font-size: 12px; font-weight: 400; }
  .put { min-width: 78px; }
  .all { width: 20px; height: 20px; margin-left: -2px; }
  .skel span { height: 10px; border-radius: 3px; background: var(--well); }
  .skel { grid-template-columns: 1fr 80px 60px; }
  .empty { display: grid; align-content: center; justify-items: start; gap: 12px; padding: 40px; border: 1px dashed var(--line-hi); border-radius: var(--radius); }
  .empty p { margin: 0; max-width: 56ch; }
  .small { font-size: 12px; margin: 0; }
  .browse, .closeb { display: none; }
  /* Phones: one column. The tree is a page of its own, the songs scroll under their header. */
  @media (max-width: 760px), (max-height: 500px) {
    .lib { position: relative; grid-template-columns: minmax(0, 1fr); }
    .side { display: none; border-right: 0; }
    .lib.browsing .side { display: grid; grid-template-rows: auto auto auto auto; overflow: auto; align-content: start; }
    .lib.browsing .main { display: none; }
    .lib.browsing .treebox, .lib.browsing .diskbox { max-height: none; overflow: visible; }
    .browse { display: inline-flex; justify-self: start; margin-bottom: 4px; }
    .closeb { display: inline-flex; }
    .main { overflow: auto; padding: 12px; gap: 10px; }
    .main > .rows, .main > .empty { flex: none; }
    .rows { height: max(240px, calc(100dvh - 190px)); }
    .empty { padding: 20px; }
    .top { align-items: start; }
    .crumbs span { max-width: 60vw; }
    .renin { width: 100%; }
    .tiles { display: flex; overflow-x: auto; scrollbar-width: none; }
    .tile { flex: none; width: 170px; }
    .search { flex: 1 1 100%; }
    .search .input { width: 100%; }
    .tools .sel { flex: 1; min-width: 0; }
    .bulk { margin-left: 0; padding-left: 0; border-left: 0; flex-wrap: wrap; width: 100%; }
    /* The table keeps title, artist, BPM, key and the actions; number, genre and time drop. */
    .row { grid-template-columns: 18px minmax(0, 1fr) 30px 42px auto; gap: 8px; padding: 0 8px; height: 48px; }
    .row.head { height: 30px; }
    .row .mh { display: none; }
    .ta { display: grid; gap: 2px; min-width: 0; }
    .ta1 { color: var(--text); font-weight: 500; font-size: 14px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .ta2 { color: var(--text-2); font-size: 12px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .req { padding: 0 6px; }
    .row.skel { grid-template-columns: 1fr 80px 60px; }
    .row.skel > * { display: block !important; }
  }
  @media (max-width: 420px) {
    .row { grid-template-columns: 18px minmax(0, 1fr) 28px 40px auto; gap: 6px; }
    .req { font-size: 0; gap: 0; }
  }
</style>
