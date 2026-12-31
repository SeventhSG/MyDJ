<script lang="ts">
  // Put songs in a playlist from anywhere in the library: a small list of the playlists, with a
  // tick where the songs already are. A click adds, a click on a tick takes out again.
  import { untrack } from "svelte";
  import { app } from "../state.svelte";
  import CheckIcon from "phosphor-svelte/lib/CheckIcon";
  import PlusIcon from "phosphor-svelte/lib/PlusIcon";

  let { paths, from, onclose }: { paths: string[]; from: HTMLElement; onclose: () => void } = $props();

  const W = 264, H = 320;
  const pos = untrack(() => {
    const r = from.getBoundingClientRect();
    const below = r.bottom + 4 + H <= innerHeight || r.top < innerHeight / 2;
    return {
      left: Math.max(8, Math.min(r.right - W, innerWidth - W - 8)),
      top: below ? r.bottom + 4 : undefined,
      bottom: below ? undefined : innerHeight - r.top + 4,
      max: Math.min(H, (below ? innerHeight - r.bottom : r.top) - 12),
    };
  });

  let text = $state("");
  let naming = $state(false);
  let box = $state<HTMLElement>();
  let field = $state<HTMLInputElement>();
  $effect(() => field?.focus());

  type Item = { id: string; name: string; label: string; has: boolean };
  const all = $derived.by((): Item[] => {
    const out: Item[] = [];
    const walk = (parent: string | null, before: string) => {
      for (const p of app.children(parent)) {
        const own = new Set(p.songs);
        out.push({ id: p.id, name: p.name, label: before + p.name, has: paths.every((x) => own.has(x)) });
        walk(p.id, `${before}${p.name} / `);
      }
    };
    walk(null, "");
    return out;
  });
  const q = $derived(text.trim().toLowerCase());
  const shown = $derived(q && !naming ? all.filter((p) => p.label.toLowerCase().includes(q)) : all);
  const fresh = $derived(!!q && !all.some((p) => p.name.toLowerCase() === q));

  function close(back = true) {
    if (back) from.focus();      // before closing: the button is gone from the props after
    onclose();
  }
  function choose(p: Item) {
    if (p.has) app.takeOut(p.id, paths, false);
    else app.putIn(p.id, paths);
    close();
  }
  function make() {
    const p = app.createPlaylist(text, null);
    app.putIn(p.id, paths);
    close();
  }
  function enter(e: SubmitEvent) {
    e.preventDefault();
    if (naming ? q : fresh && !shown.length) make();
    else if (q && shown.length) choose(shown[0]);
  }
</script>

<svelte:window
  onpointerdown={(e) => { if (!box?.contains(e.target as Node) && !from.contains(e.target as Node)) close(false); }}
  onkeydown={(e) => { if (e.key === "Escape") { e.preventDefault(); close(); } }}
  onresize={() => close(false)} />

<div class="menu" role="dialog" aria-label="Add to playlist" bind:this={box} style:width={`${W}px`} style:left={`${pos.left}px`}
  style:top={pos.top === undefined ? "auto" : `${pos.top}px`} style:bottom={pos.bottom === undefined ? "auto" : `${pos.bottom}px`} style:max-height={`${pos.max}px`}>
  <p class="what">{paths.length === 1 ? "Add this song to" : `Add ${paths.length} songs to`}</p>
  <form onsubmit={enter}>
    <input class="input" bind:this={field} bind:value={text} aria-label={naming ? "Name of the new playlist" : "Find or name a playlist"}
      placeholder={naming || !all.length ? "Name the new playlist" : "Find a playlist"} />
  </form>
  {#if !naming}
    <div class="list">
      {#each shown as p (p.id)}
        <button class="it" onclick={() => choose(p)} title={p.has ? `Take out of ${p.label}` : p.label}>
          <span class="tick">{#if p.has}<CheckIcon size={13} weight="bold" />{/if}</span><span class="n">{p.label}</span>
          {#if p.has}<span class="in">Take out</span>{/if}
        </button>
      {/each}
    </div>
  {/if}
  {#if q && (fresh || naming)}
    <button class="it new" onclick={make}><span class="tick"><PlusIcon size={13} /></span><span class="n">New playlist "{text.trim()}"</span></button>
  {:else if !naming && all.length}
    <button class="it new" onclick={() => { naming = true; text = ""; field?.focus(); }}><span class="tick"><PlusIcon size={13} /></span><span class="n">New playlist</span></button>
  {/if}
</div>

<style>
  .menu { position: fixed; z-index: 25; display: flex; flex-direction: column; padding: 8px; gap: 6px; border: 1px solid var(--line-hi); border-radius: var(--radius); background: var(--panel); box-shadow: 0 12px 32px #0009; }
  .what { margin: 0; padding: 0 4px; font-size: 12px; color: var(--text-2); }
  .input { width: 100%; }
  .list { overflow: auto; min-height: 0; }
  .it { display: flex; align-items: center; gap: 6px; width: 100%; min-height: 30px; padding: 0 6px; border: 0; border-radius: var(--radius-sm); background: none; font-size: 13px; text-align: left; color: var(--text-2); }
  .it:hover, .it:focus-visible { background: var(--raise); color: var(--text); }
  .new { flex: none; color: var(--text); }
  .tick { width: 16px; flex: none; display: grid; place-items: center; color: var(--accent); }
  .n { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .in { font-size: 11px; color: var(--muted); }
  @media (max-width: 760px), (max-height: 500px) { .it { min-height: 42px; } }
</style>
