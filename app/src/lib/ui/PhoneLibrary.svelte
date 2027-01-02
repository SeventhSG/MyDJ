<script lang="ts">
  // The library on a phone: find songs, pick them, mix them. Playlist editing stays in the full
  // library, one tap away.
  import { onMount } from "svelte";
  import { app } from "../state.svelte";
  import type { Track } from "../engine";
  import PhoneSheet from "./PhoneSheet.svelte";
  import MagnifyingGlassIcon from "phosphor-svelte/lib/MagnifyingGlassIcon";
  import XIcon from "phosphor-svelte/lib/XIcon";
  import CheckIcon from "phosphor-svelte/lib/CheckIcon";
  import SortAscendingIcon from "phosphor-svelte/lib/SortAscendingIcon";
  import FolderSimpleIcon from "phosphor-svelte/lib/FolderSimpleIcon";
  import QueueIcon from "phosphor-svelte/lib/QueueIcon";
  import SparkleIcon from "phosphor-svelte/lib/SparkleIcon";
  import PlusIcon from "phosphor-svelte/lib/PlusIcon";

  let { onmanage }: { onmanage: () => void } = $props();
  const ROW = 68;
  const SORTS = { title: "Title", artist: "Artist", added: "Newest first", bpm: "BPM, low to high", time: "Shortest first" };
  let query = $state("");
  let list = $state("");
  let sort = $state<keyof typeof SORTS>("title");
  let sorting = $state(false);
  let top = $state(0), viewH = $state(700);
  let box = $state<HTMLElement>();

  function split(t: string) {
    const i = t.indexOf(" - ");
    return i > 0 ? { artist: t.slice(0, i), title: t.slice(i + 3) } : { artist: "", title: t };
  }
  onMount(() => void app.followPc());
  const lists = $derived(app.children(null));
  $effect(() => { if (list && !app.playlist(list)) list = ""; });
  const rows = $derived.by(() => {
    const q = query.trim().toLowerCase();
    const inside = list ? new Set(app.songsIn(list)) : null;
    const out = app.tracks.filter((t) => (!inside || inside.has(t.path)) && (!q || t.title.toLowerCase().includes(q) || (app.genreOf(t.path) || (app.heard[t.path] ?? "")).toLowerCase().includes(q)));
    const text = (a: string, b: string) => a.localeCompare(b, undefined, { sensitivity: "base", numeric: true });
    const by: Record<keyof typeof SORTS, (a: Track, b: Track) => number> = {
      title: (a, b) => text(split(a.title).title, split(b.title).title),
      artist: (a, b) => text(split(a.title).artist || "\uffff", split(b.title).artist || "\uffff"),
      added: (a, b) => (b.added ?? 0) - (a.added ?? 0),
      bpm: (a, b) => (a.bpm ?? 999) - (b.bpm ?? 999),
      time: (a, b) => (a.duration ?? 1e9) - (b.duration ?? 1e9),
    };
    return out.sort(by[sort]);
  });
  const known = $derived(new Set(app.tracks.map((t) => t.path)));
  const picked = $derived(new Set(app.selected.filter((p) => known.has(p))));
  const inSet = $derived(new Set(app.timeline?.decks.map((d) => d.path) ?? []));
  const first = $derived(Math.max(0, Math.floor(top / ROW) - 6));
  const last = $derived(Math.min(rows.length, Math.ceil((top + viewH) / ROW) + 6));

  function show(id: string) { list = id; if (box) box.scrollTop = 0; }
  function toggle(p: string) { app.selected = picked.has(p) ? app.selected.filter((x) => x !== p) : [...app.selected, p]; }
  function mix() {
    if (picked.size < 2) app.selected = rows.map((r) => r.path);
    app.setupOpen = true;
  }
</script>

<div class="lib">
  <div class="search">
    <MagnifyingGlassIcon size={22} />
    <input placeholder="Search songs or genres" aria-label="Search songs or genres" enterkeyhint="search" bind:value={query} />
    {#if query}<button onclick={() => (query = "")} aria-label="Clear the search"><XIcon size={20} /></button>{/if}
    <button onclick={() => (sorting = true)} aria-label={`Sort, now by ${SORTS[sort]}`}><SortAscendingIcon size={22} /></button>
  </div>
  <div class="chips" role="group" aria-label="Playlists">
    <button class="mchip" aria-pressed={!list} onclick={() => show("")}>All songs</button>
    {#each lists as p (p.id)}<button class="mchip" aria-pressed={list === p.id} onclick={() => show(p.id)}>{p.name}</button>{/each}
    <button class="mchip" onclick={onmanage}><FolderSimpleIcon size={18} />Manage</button>
  </div>
  <div class="count" aria-live="polite">
    {#if picked.size}<span>{picked.size} picked</span><button onclick={() => (app.selected = [])}>Clear</button>{:else}<span>{rows.length} {rows.length === 1 ? "song" : "songs"}</span>{/if}
  </div>

  {#if rows.length}
    <div class="rows" bind:this={box} bind:clientHeight={viewH} onscroll={(e) => (top = e.currentTarget.scrollTop)}>
      <div style:height={`${rows.length * ROW}px`}>
        {#each rows.slice(first, last) as t, i (t.path)}
          {@const c = split(t.title)}
          {@const on = picked.has(t.path)}
          <div class="row" class:on style:transform={`translateY(${(first + i) * ROW}px)`}>
            <button class="pick" aria-pressed={on} onclick={() => toggle(t.path)}>
              <span class="lead mono">{#if on}<CheckIcon size={22} weight="bold" />{:else}{t.bpm ? Math.round(t.bpm) : "?"}{/if}</span>
              <span class="tx"><strong>{c.title}</strong><span>{t.error ? "Could not read this file" : [c.artist || "Unknown artist", t.camelot, inSet.has(t.path) ? "in the set" : ""].filter(Boolean).join(", ")}</span></span>
            </button>
            {#if app.timeline && !t.error}<button class="req" onclick={() => app.request(t.path)} aria-label={`Play ${c.title} after the next song`}><QueueIcon size={22} /></button>{/if}
          </div>
        {/each}
      </div>
    </div>
    {#if app.timeline && app.newPicks.length}
      <button class="fab" onclick={() => app.addToSet()}><PlusIcon size={22} weight="bold" />Add {app.newPicks.length} to the set</button>
    {:else if app.timeline && app.adding}
      <button class="fab" disabled>Adding {app.adding}</button>
    {:else if picked.size >= 2 || (!app.timeline && rows.length >= 2)}
      <button class="fab" onclick={mix}><SparkleIcon size={22} weight="fill" />Mix {picked.size >= 2 ? picked.size : rows.length} songs</button>
    {/if}
  {:else}
    <div class="none"><h2>{app.scanning ? "Reading your music" : query ? "No songs found" : "No songs here yet"}</h2>
      <p>{app.scanning ? "Songs show up here as MyDJ finds them." : query ? "Try another title, artist or genre." : "Add a music folder in MyDJ on your PC and the songs show up here."}</p></div>
  {/if}
</div>

{#if sorting}
  <PhoneSheet title="Sort by" onclose={() => (sorting = false)}>
    {#each Object.entries(SORTS) as [k, name] (k)}
      <button class="opt" aria-pressed={sort === k} onclick={() => { sort = k as keyof typeof SORTS; sorting = false; }}>{name}{#if sort === k}<CheckIcon size={22} weight="bold" />{/if}</button>
    {/each}
  </PhoneSheet>
{/if}

<style>
  .lib { position: relative; flex: 1; min-height: 0; display: flex; flex-direction: column; }
  .search { flex: none; display: flex; align-items: center; height: 56px; margin: 4px 16px 12px; padding: 0 4px 0 18px; border-radius: 28px; background: var(--s2); color: var(--text-2); }
  .search input { flex: 1; min-width: 0; height: 100%; margin-left: 14px; border: 0; background: none; outline: none; color: var(--text); font-size: 16px; }
  .search input::placeholder { color: var(--text-2); }
  .search:focus-within { box-shadow: inset 0 0 0 2px var(--accent); }
  .search button, .req { width: 48px; height: 48px; flex: none; display: grid; place-items: center; border: 0; border-radius: 50%; background: none; color: var(--text-2); }
  .count { flex: none; display: flex; align-items: center; justify-content: space-between; height: 44px; padding: 0 8px 0 20px; font-size: 14px; color: var(--text-2); }
  .count button { height: 44px; padding: 0 14px; border: 0; background: none; color: var(--on-tonal); font-weight: 600; }
  .rows { position: relative; flex: 1; min-height: 0; overflow-y: auto; padding-bottom: 88px; }
  .row { position: absolute; left: 8px; right: 8px; height: 64px; display: flex; align-items: center; padding: 0 4px 0 8px; border-radius: 16px; }
  .row.on { background: var(--tonal); }
  .pick { flex: 1; min-width: 0; height: 100%; display: flex; align-items: center; gap: 16px; padding: 0; border: 0; background: none; text-align: left; }
  .lead { flex: none; width: 48px; height: 48px; display: grid; place-items: center; border-radius: 14px; background: var(--s2); color: var(--text-2); font-size: 14px; }
  .on .lead { background: var(--accent); color: var(--accent-ink); }
  .tx { min-width: 0; display: grid; }
  .tx strong { font-size: 16px; font-weight: 500; }
  .tx span { font-size: 13px; color: var(--text-2); }
  .tx strong, .tx span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .fab { position: absolute; right: 16px; bottom: 16px; height: 56px; display: flex; align-items: center; gap: 12px; padding: 0 22px 0 18px; border: 0; border-radius: 18px; background: var(--accent); color: var(--accent-ink); font-size: 15px; font-weight: 600; box-shadow: 0 6px 18px color-mix(in oklab, var(--bg) 70%, transparent); transition: transform 90ms var(--ease-out); }
  .fab:active:not(:disabled) { transform: scale(0.97); }
  .none { padding: 48px 32px; }
  .none h2 { margin: 0 0 6px; font-size: 22px; font-weight: 600; }
  .none p { margin: 0; max-width: 36ch; font-size: 15px; color: var(--text-2); }
  .opt { width: 100%; height: 56px; display: flex; align-items: center; justify-content: space-between; padding: 0 20px; border: 0; border-radius: 16px; background: none; font-size: 16px; text-align: left; }
  .opt[aria-pressed="true"] { background: var(--tonal); color: var(--on-tonal); }
</style>
