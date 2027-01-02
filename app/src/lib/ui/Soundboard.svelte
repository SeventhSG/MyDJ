<script lang="ts">
  // The soundboard: one-shot sounds (horns, sirens, booms) over the set. A press fires on the
  // next beat or bar of the song that leads (or straight away), so a horn always lands in time.
  // One sound at a time: a new press replaces the one playing. The music dips about 3 dB under it
  // in the audio core. Sounds are the files in MyDJ's sounds folder.
  import { onMount } from "svelte";
  import { engine, type DeckPlan, type Sound } from "../engine";
  import { app } from "../state.svelte";
  import { timeToGrid } from "../board";

  /** touch: on a phone, every sound as a pad the size of a finger. */
  let { beat, deck, touch = false }: { beat: number; deck: DeckPlan | null; touch?: boolean } = $props();

  type Snap = "now" | "beat" | "bar";
  const SNAPS: { id: Snap; label: string }[] = [{ id: "now", label: "NOW" }, { id: "beat", label: "BEAT" }, { id: "bar", label: "BAR" }];
  let all = $state(false);       // every pad at once, in a panel over the deck
  let snap = $state<Snap>((localStorage.getItem("mydj.soundSnap") as Snap) || "beat");
  let sounds = $state<Sound[]>([]);
  let folder = $state("");
  let lit = $state<string | null>(null);
  let waiting = $state<string | null>(null);
  let err = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  // Keys for the first twelve pads: the ones the launchpad and the deck leave free.
  let request = 0;
  let press = 0;
  let loadFailed = $state(false);
  const KEYS = ["5", "6", "7", "8", "9", "0", "t", "y", "g", "h", "b", "n"];
  const shortNames = new Map([
    ["Woo yeah shout", "Woo yeah"], ["Crowd cheer", "Cheer"], ["Finger snap", "Snap"],
    ["Record scratch", "Scratch"], ["Sub drop boom", "Sub drop"], ["Air horn long", "Long horn"],
    ["Explosion boom", "Explosion"], ["Noise riser", "Riser"], ["Reverse cymbal", "Rev cymbal"],
    ["Rising siren", "Siren rise"], ["Room applause", "Applause"], ["Stick swoosh", "Swoosh"],
    ["Tape rewind", "Rewind"], ["Wood tambourine", "Tambourine"],
    ["MyDJ boom", "Synth boom"], ["MyDJ siren", "Synth siren"], ["MyDJ horn", "Synth horn"],
  ]);

  function onKey(e: KeyboardEvent) {
    const tag = (e.target as HTMLElement)?.tagName;
    if (e.defaultPrevented || e.repeat || (e.target as HTMLElement)?.isContentEditable
        || tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.key === "Escape" && all) { all = false; return; }
    const i = KEYS.indexOf(e.key.toLowerCase());
    if (i < 0 || i >= sounds.length) return;
    e.preventDefault();
    fire(sounds[i]);
  }

  async function refresh() {
    const token = ++request;
    try {
      const r = await engine.sounds();
      if (token !== request) return;
      const changed = loadFailed || r.sounds.length !== sounds.length || r.sounds.some((s, i) => sounds[i]?.id !== s.id);
      loadFailed = false;
      folder = r.folder;
      if (!changed) return;
      sounds = r.sounds;
      app.autoSounds.setSounds(r.sounds);
      await engine.soundsLoad(r.sounds.slice(0, 64).map((s) => s.id));
    } catch {
      if (token === request) loadFailed = true;
    }
  }
  onMount(() => {
    void refresh();
    window.addEventListener("focus", refresh);
    return () => {
      request++;
      press++;
      clearTimeout(timer);
      window.removeEventListener("focus", refresh);
    };
  });

  function setSnap(s: Snap) {
    snap = s;
    localStorage.setItem("mydj.soundSnap", s);
  }

  /** Real seconds to the next beat or bar line of the song that leads. A line closer than a
   *  tenth of a beat counts as now: a press that late is meant for it. */
  function delay(): number {
    if (snap === "now" || !app.playing || !deck || app.outputSpeed <= 0) return 0;
    const remaining = timeToGrid(deck, app.t, snap);
    if (remaining === null) return 0;
    const seconds = remaining / app.outputSpeed;
    return seconds < 0.1 * beat || seconds > 8 ? 0 : seconds;
  }

  async function fire(s: Sound) {
    const d = delay();
    const token = ++press;
    app.autoSounds.manual(d + 1);
    clearTimeout(timer);
    waiting = d > 0.02 ? s.id : null;
    lit = d > 0.02 ? null : s.id;
    try {
      const secs = await engine.soundPlay(s.id, d);
      if (token !== press) return;
      app.autoSounds.manual(d + secs);
      timer = setTimeout(() => { waiting = null; lit = s.id; timer = setTimeout(() => (lit = null), secs * 1000); }, d * 1000);
      err = false;
    } catch (e) {
      if (token !== press) return;
      app.autoSounds.manual(0);
      waiting = lit = null;
      if (!err) app.toast(`Sound: ${e}`, "error");
      err = true;
    }
  }
</script>

<!-- Back from Explorer after opening the folder: pick up the files added there. -->
<svelte:window onkeydown={onKey} />

{#snippet pads()}
  {#each sounds as s, i (s.id)}
    <button class="pad mono" class:on={lit === s.id} class:wait={waiting === s.id} data-kind={s.kind}
      title={`${s.name}${KEYS[i] ? ` (${KEYS[i].toUpperCase()})` : ""}`}
      onpointerdown={(e) => { if (e.button === 0 && e.pointerType !== "touch") fire(s); }}
      onclick={(e) => { if (e.detail === 0 || (e instanceof PointerEvent && e.pointerType === "touch")) fire(s); }}>
      <span>{shortNames.get(s.name) ?? s.name}</span>{#if KEYS[i] && !touch}<i>{KEYS[i].toUpperCase()}</i>{/if}
    </button>
  {/each}
{/snippet}

<div class="sb" class:touch>
  <div class="head">
    {#if touch}<span class="label">{sounds.length} sounds</span>{:else}<button class="label open" onclick={() => engine.soundsFolder().catch((e) => app.toast(`Sounds: ${e}`, "error"))}
      title={folder ? `Open the sounds folder: put audio files in ${folder}, then they show up here` : "Open the sounds folder"}>Sounds +</button>{/if}
    {#if sounds.length > 12 && !touch}
      <button class="label open more" aria-expanded={all} onclick={() => (all = !all)} title="Show every sound at once">All {sounds.length}</button>
    {/if}
    <span class="snaps" role="radiogroup" aria-label="When a sound fires">
      {#each SNAPS as s}
        <button class="snap mono" class:on={snap === s.id} role="radio" aria-checked={snap === s.id} onclick={() => setSnap(s.id)}
          title={s.id === "now" ? "Fire the moment you press" : `Fire on the next ${s.id}`}>{s.label}</button>
      {/each}
    </span>
  </div>
  {#if loadFailed}
    <button class="label open" onclick={refresh}>Could not load sounds. Retry</button>
  {/if}
  {#if sounds.length}
    <div class={touch ? "wide" : "grid"}>{@render pads()}</div>
  {:else if !loadFailed}
    <p class="muted small">No sounds yet.</p>
  {/if}
  {#if all}
    <div class="every" role="group" aria-label="Every sound">
      <div class="head"><strong>All {sounds.length} sounds</strong><button class="label open" onclick={() => (all = false)}>Close</button></div>
      <div class="wide">{@render pads()}</div>
    </div>
  {/if}
</div>

<style>
  .sb { display: grid; gap: 6px; }
  .head { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
  .label { font-size: 12px; font-weight: 500; color: var(--muted); }
  .open { background: none; border: none; padding: 0; cursor: pointer; }
  .open:hover { color: var(--text); }
  .snaps { display: flex; gap: 2px; }
  .snap { font-size: 8px; letter-spacing: 0.06em; padding: 2px 5px; border-radius: 3px; border: 1px solid transparent; color: var(--muted); background: none; }
  .snap.on { color: var(--text); border-color: var(--line-hi); background: var(--raise); }
  .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(74px, 1fr)); gap: 4px; max-height: 100px; overflow-y: auto; scrollbar-width: thin; }
  .pad {
    height: 22px; border-radius: 4px; border: 1px solid var(--line); background: var(--raise);
    color: var(--text-2); font-size: 9px; letter-spacing: 0.02em;
    touch-action: pan-y; user-select: none; padding: 0 4px; overflow: hidden; white-space: nowrap; text-overflow: ellipsis;
  }
  .pad { position: relative; }
  .pad span { display: block; overflow: hidden; text-overflow: ellipsis; }
  .pad:has(i) span { padding-right: 6px; }
  .pad i { position: absolute; right: 3px; top: 2px; font-style: normal; font-size: 7px; opacity: 0.45; }
  .pad:hover { border-color: var(--line-hi); color: var(--text); }
  .pad.wait { border-color: color-mix(in oklab, var(--accent) 60%, var(--line)); }
  .pad.on { background: var(--accent); color: var(--accent-ink); border-color: transparent; }
  .small { font-size: 11px; margin: 0; }
  .more { margin-right: auto; font-variant-numeric: tabular-nums; white-space: nowrap; }
  .every { position: fixed; right: 16px; bottom: 16px; z-index: 25; width: min(560px, calc(100vw - 32px)); max-height: calc(100vh - 32px); overflow-y: auto;
    display: grid; gap: 10px; padding: 12px 14px 14px; border-radius: var(--radius-sm); background: var(--raise); border: 1px solid var(--line-hi); box-shadow: 0 8px 24px #0008; font-size: 13px; }
  .wide { display: grid; grid-template-columns: repeat(auto-fill, minmax(96px, 1fr)); gap: 6px; }
  .wide .pad { height: 34px; font-size: 11px; background: var(--panel); }
  .wide .pad.on { background: var(--accent); }
  .touch { gap: 16px; }
  .touch .label { font-size: 14px; }
  .touch .snap { min-width: 64px; height: 44px; font-size: 13px; letter-spacing: 0; border-radius: 22px; }
  .touch .wide { grid-template-columns: repeat(auto-fill, minmax(104px, 1fr)); gap: 8px; }
  .touch .pad { height: 60px; padding: 0 8px; border-radius: 16px; font-size: 13px; letter-spacing: 0; background: var(--raise); }
  .touch .pad span { white-space: normal; line-height: 1.25; }
  .touch .pad.on { background: var(--accent); }
</style>
