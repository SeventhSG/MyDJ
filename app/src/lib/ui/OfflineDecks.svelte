<script lang="ts">
  // Decks saved on this phone: save the set on the PC, play one, delete one. Works without the PC.
  import { offline, type SavedDeck } from "../offline.svelte";
  import { phone } from "../phone.svelte";
  import { app } from "../state.svelte";
  import { inApp } from "../phoneNative.svelte";
  import { clock } from "../board";
  import PhoneSheet from "./PhoneSheet.svelte";
  import DownloadSimpleIcon from "phosphor-svelte/lib/DownloadSimpleIcon";
  import PlayIcon from "phosphor-svelte/lib/PlayIcon";
  import TrashIcon from "phosphor-svelte/lib/TrashIcon";

  let { onplay }: { onplay: () => void } = $props();
  const MB = 1 << 20;
  const size = (b: number) => (b >= 1024 * MB ? `${(b / 1024 / MB).toFixed(1)} GB` : `${Math.max(1, Math.round(b / MB))} MB`);
  const total = (d: SavedDeck) => d.sizes.mix + d.sizes.bands + d.sizes.plan;
  const today = () => new Date().toLocaleDateString("en-US", { month: "short", day: "numeric" });

  const set = $derived(phone.status === "live" ? app.timeline : null);
  let name = $state("");
  let removing = $state<SavedDeck | null>(null);

  async function play(d: SavedDeck) { await offline.load(d); if (offline.current) onplay(); }
  function remove() {
    const d = removing;
    removing = null;
    if (d) offline.remove(d.id).catch((e) => { offline.error = String(e); });
  }
</script>

<div class="page">
  {#if offline.error}<p class="err" role="alert">{offline.error}</p>{/if}

  {#if offline.job}
    <section class="card" aria-live="polite">
      <h2>{offline.job.name}</h2>
      <p>{offline.job.stage === "mixing" ? "Your PC is mixing it" : offline.job.stage === "copying" ? "Copying to this phone" : "Waiting for your PC"}{#if offline.job.stage !== "waiting"}, {Math.floor(offline.job.done * 100)}%{/if}</p>
      <progress max="1" value={offline.job.done}></progress>
      {#if inApp()}<p>You can leave the app. The progress shows in your notifications.</p>{/if}
      <button class="btn" onclick={() => offline.cancel()}>Cancel</button>
    </section>
  {:else if set}
    <form class="card" onsubmit={(e) => { e.preventDefault(); void offline.save(name.trim() || `Set, ${today()}`); name = ""; }}>
      <h2>Save the current set</h2>
      <p>{app.adding ? "Songs are still being added. Save it when they are in." : `${set.decks.length} songs, ${clock(set.duration)}, about ${size(set.duration * 24_500)}. It then plays without your PC or the internet.`}</p>
      <input class="input" maxlength="80" aria-label="Name" placeholder={`Set, ${today()}`} bind:value={name} />
      <button class="btn primary" disabled={app.adding > 0}><DownloadSimpleIcon size={20} weight="bold" />Save to this phone</button>
    </form>
  {/if}

  {#if offline.decks.length}
    <div class="head"><h2>On this phone</h2><span>{size(offline.bytes)}</span></div>
    <ul>
      {#each offline.decks as d (d.id)}
        <li class:on={offline.current?.id === d.id}>
          <button class="open" onclick={() => play(d)}>
            <span class="ic"><PlayIcon size={22} weight="fill" /></span>
            <span class="tx"><strong>{d.name}</strong><span>{d.songs} songs, {clock(d.duration)}, {size(total(d))}</span></span>
          </button>
          <button class="del" onclick={() => (removing = d)} aria-label={`Delete ${d.name}`}><TrashIcon size={22} /></button>
        </li>
      {/each}
    </ul>
  {:else if !offline.job && !set}
    <div class="none"><h2>Take a set with you</h2><p>Make a set with your PC connected, then save it here. It plays anywhere, without the PC or the internet.</p></div>
  {/if}
</div>

{#if removing}
  <PhoneSheet title={`Delete ${removing.name}?`} onclose={() => (removing = null)}>
    <p class="ask">This removes it from this phone and frees {size(total(removing))}. Your songs on the PC are not touched.</p>
    <div class="two"><button class="btn" onclick={() => (removing = null)}>Keep</button><button class="btn danger" onclick={remove}>Delete</button></div>
  </PhoneSheet>
{/if}

<style>
  .page { flex: 1; min-height: 0; overflow-y: auto; padding: 4px 16px 24px; }
  .err { margin: 0 0 12px; padding: 14px 20px; border-radius: 16px; background: color-mix(in oklab, var(--danger) 16%, var(--bg)); color: var(--text); }
  .card { display: grid; gap: 12px; padding: 20px; border-radius: 24px; background: var(--s1); }
  .card .input { background: var(--s3); }
  h2 { margin: 0; font-size: 18px; font-weight: 600; letter-spacing: -0.01em; }
  p { margin: 0; color: var(--text-2); line-height: 1.5; }
  progress { appearance: none; width: 100%; height: 6px; border: 0; border-radius: 3px; overflow: hidden; }
  progress::-webkit-progress-bar { background: var(--s3); }
  progress::-webkit-progress-value { background: var(--accent); border-radius: 3px; }
  .head { display: flex; justify-content: space-between; align-items: baseline; padding: 28px 8px 8px; }
  .head span { font-size: 14px; color: var(--text-2); }
  ul { list-style: none; margin: 0 -8px; padding: 0; }
  li { display: flex; align-items: center; border-radius: 16px; }
  li.on { background: var(--tonal); }
  .open { flex: 1; min-width: 0; min-height: 72px; display: flex; align-items: center; gap: 16px; padding: 0 0 0 8px; border: 0; background: none; text-align: left; }
  .ic { flex: none; width: 48px; height: 48px; display: grid; place-items: center; border-radius: 14px; background: var(--tonal); color: var(--on-tonal); }
  .on .ic { background: var(--accent); color: var(--accent-ink); }
  .tx { min-width: 0; display: grid; }
  .tx strong { font-size: 16px; font-weight: 500; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .tx span { font-size: 13px; color: var(--text-2); }
  .del { width: 56px; height: 56px; flex: none; display: grid; place-items: center; border: 0; background: none; color: var(--text-2); }
  .none { padding: 40px 16px; display: grid; gap: 8px; }
  .none h2 { font-size: 24px; }
  .none p { max-width: 36ch; font-size: 15px; }
  .ask { padding: 0 8px 20px; font-size: 15px; }
  .two { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
</style>
