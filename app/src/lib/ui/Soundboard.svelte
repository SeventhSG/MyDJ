<script lang="ts">
  // The soundboard: one-shot sounds (horns, sirens, booms) over the set. A press fires on the
  // next beat or bar of the song that leads (or straight away), so a horn always lands in time.
  // One sound at a time: a new press replaces the one playing. The music dips about 3 dB under it
  // in the audio core. Sounds are the files in MyDJ's sounds folder.
  import { onMount } from "svelte";
  import { engine, type Sound } from "../engine";
  import { app } from "../state.svelte";
  import { fxSpeed } from "./FxPad.svelte";

  let { beat, barS, phase0, t }: { beat: number; barS: number; phase0: number; t: number } = $props();

  type Snap = "now" | "beat" | "bar";
  const SNAPS: { id: Snap; label: string }[] = [{ id: "now", label: "NOW" }, { id: "beat", label: "BEAT" }, { id: "bar", label: "BAR" }];
  let snap = $state<Snap>((localStorage.getItem("mydj.soundSnap") as Snap) || "beat");
  let sounds = $state<Sound[]>([]);
  let folder = $state("");
  let lit = $state<string | null>(null);
  let waiting = $state<string | null>(null);
  let err = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  // Keys for the first twelve pads: the ones the launchpad and the deck leave free.
  let opened = false;
  const KEYS = ["5", "6", "7", "8", "9", "0", "t", "y", "g", "h", "b", "n"];

  function onKey(e: KeyboardEvent) {
    const tag = (e.target as HTMLElement)?.tagName;
    if (e.repeat || tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || e.ctrlKey || e.metaKey || e.altKey) return;
    const i = KEYS.indexOf(e.key.toLowerCase());
    if (i < 0 || i >= sounds.length) return;
    e.preventDefault();
    fire(sounds[i]);
  }

  function reload() {
    engine.sounds().then((r) => {
      sounds = r.sounds;
      folder = r.folder;
      app.autoSounds.setSounds(r.sounds);
      engine.soundsLoad(r.sounds.map((s) => s.id)).catch(() => {});   // first press instant
    }).catch(() => {});
  }
  onMount(() => {
    reload();
    return () => clearTimeout(timer);
  });

  function setSnap(s: Snap) {
    snap = s;
    localStorage.setItem("mydj.soundSnap", s);
  }

  /** Real seconds to the next beat or bar line of the song that leads. A line closer than a
   *  tenth of a beat counts as now: a press that late is meant for it. */
  function delay(): number {
    if (snap === "now" || !app.playing) return 0;
    const sp = fxSpeed() || 1;
    const unit = snap === "bar" ? barS : barS / 4;
    const into = (((t - phase0) % unit) + unit) % unit;
    const left = unit - into;
    return (left < 0.1 * (barS / 4) ? 0 : left) / sp;
  }

  async function fire(s: Sound) {
    const d = delay();
    clearTimeout(timer);
    waiting = d > 0.02 ? s.id : null;
    lit = d > 0.02 ? null : s.id;
    try {
      const secs = await engine.soundPlay(s.id, d);
      timer = setTimeout(() => { waiting = null; lit = s.id; timer = setTimeout(() => (lit = null), secs * 1000); }, d * 1000);
      err = false;
    } catch (e) {
      waiting = lit = null;
      if (!err) app.toast(`Sound: ${e}`, "error");
      err = true;
    }
  }
</script>

<!-- Back from Explorer after opening the folder: pick up the files added there. -->
<svelte:window onkeydown={onKey} onfocus={() => { if (opened) { opened = false; reload(); } }} />

<div class="sb">
  <div class="head">
    <button class="label open" onclick={() => engine.soundsFolder().then(() => (opened = true)).catch((e) => app.toast(`Sounds: ${e}`, "error"))}
      title={folder ? `Open the sounds folder: put audio files in ${folder}, then they show up here` : "Open the sounds folder"}>SOUNDS +</button>
    <span class="snaps" role="radiogroup" aria-label="When a sound fires">
      {#each SNAPS as s}
        <button class="snap mono" class:on={snap === s.id} role="radio" aria-checked={snap === s.id} onclick={() => setSnap(s.id)}
          title={s.id === "now" ? "Fire the moment you press" : `Fire on the next ${s.id}`}>{s.label}</button>
      {/each}
    </span>
  </div>
  {#if sounds.length}
    <div class="grid">
      {#each sounds as s, i (s.id)}
        <button class="pad mono" class:on={lit === s.id} class:wait={waiting === s.id} data-kind={s.kind}
          title={`${s.name}${KEYS[i] ? ` (${KEYS[i].toUpperCase()})` : ""}`} onpointerdown={() => fire(s)}>
          <span>{s.name.replace(/^MyDJ /, "")}</span>{#if KEYS[i]}<i>{KEYS[i].toUpperCase()}</i>{/if}
        </button>
      {/each}
    </div>
  {:else}
    <p class="muted small">No sounds yet.</p>
  {/if}
</div>

<style>
  .sb { display: grid; gap: 6px; }
  .head { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
  .label { font: 500 10px/1.2 var(--mono); letter-spacing: 0.1em; color: var(--muted); }
  .open { background: none; border: none; padding: 0; cursor: pointer; }
  .open:hover { color: var(--text); }
  .snaps { display: flex; gap: 2px; }
  .snap { font-size: 8px; letter-spacing: 0.06em; padding: 2px 5px; border-radius: 3px; border: 1px solid transparent; color: var(--muted); background: none; }
  .snap.on { color: var(--text); border-color: var(--line); background: var(--well); }
  .grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 4px; max-height: 74px; overflow-y: auto; scrollbar-width: thin; }
  .pad {
    height: 22px; border-radius: 4px; border: 1px solid var(--line); background: var(--well);
    color: color-mix(in oklab, var(--text) 78%, var(--panel)); font-size: 9px; letter-spacing: 0.02em;
    touch-action: none; user-select: none; padding: 0 4px; overflow: hidden; white-space: nowrap; text-overflow: ellipsis;
  }
  .pad { position: relative; }
  .pad span { display: block; overflow: hidden; text-overflow: ellipsis; padding-right: 6px; }
  .pad i { position: absolute; right: 3px; top: 2px; font-style: normal; font-size: 7px; opacity: 0.45; }
  .pad:hover { border-color: var(--muted); }
  .pad.wait { border-color: var(--accent); }
  .pad.on { background: var(--accent); color: var(--accent-ink); border-color: transparent; }
  .small { font-size: 11px; margin: 0; }
</style>
