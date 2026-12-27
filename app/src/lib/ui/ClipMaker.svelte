<script lang="ts">
  // Make a 30 second video of one transition: pick the shape and the equalizer, watch the preview,
  // save. The preview is silent, so it never plays over the set.
  import { onMount } from "svelte";
  import { open as pickFolder } from "@tauri-apps/plugin-dialog";
  import { revealItemInDir } from "@tauri-apps/plugin-opener";
  import { app } from "../state.svelte";
  import { engine, type ClipData } from "../engine";
  import { clipName, ClipPainter, credit, EQUALIZERS, renderClip } from "../viz/clip";
  import { CheckIcon, FilmStripIcon, FolderOpenIcon, XIcon } from "phosphor-svelte";

  let { want }: { want: { i: number; a: string; b: string } } = $props();
  const set = $derived(app.settings.clips);
  let data = $state.raw<ClipData | null>(null);
  let problem = $state("");
  let busy = $state(false);
  let part = $state(0);
  let saved = $state("");
  let canvas = $state<HTMLCanvasElement>();
  let stop = false, gone = false;

  onMount(() => {
    engine.clipMake(want.i, want.a, want.b).then((d) => {
      if (gone) void engine.clipDrop(d.id).catch(() => {});
      else data = d;
    }).catch((e) => (problem = message(e)));
    return () => {
      gone = stop = true;
      if (data && !busy) void engine.clipDrop(data.id).catch(() => {});
    };
  });
  const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

  // The preview: the same picture at a smaller size, in step with a clock of its own. It rests
  // while the video is being made, and stays a still for people who asked for less motion.
  $effect(() => {
    const c = canvas, d = data, shape = set.shape, eq = set.eq;
    if (!c || !d || busy) return;
    let painter: ClipPainter;
    try { painter = new ClipPainter(c, d, shape, eq, shape === "tall" ? 0.4 : 0.5); } catch (e) { problem = message(e); return; }
    const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
    let raf = 0, off = false;
    const first = Math.max(0, painter.switchFrame - d.fps * 4);      // begin close to the good part
    const t0 = performance.now();
    let shown = -1;
    const tick = async () => {
      if (off) return;
      const n = still ? painter.switchFrame + 24 : first + Math.floor((performance.now() - t0) / 1000 * d.fps);
      if (n >= painter.frames) { off = true; painter.dispose(); again++; return; }
      try {
        if (n !== shown) await painter.draw(n);
      } catch (e) { problem = message(e); return; }
      shown = n;
      if (!off && !still) raf = requestAnimationFrame(tick);
    };
    void again;
    void document.fonts.load('700 90px "Sora Variable"').finally(tick);
    return () => { cancelAnimationFrame(raf); if (!off) painter.dispose(); off = true; };
  });
  let again = $state(0);

  async function make() {
    const d = data;
    if (!d || busy) return;
    busy = true; stop = false; part = 0; problem = ""; saved = "";
    let at = 0;
    try {
      await renderClip(d, set.shape, set.eq, async (piece) => {
        let s = "";
        for (let i = 0; i < piece.length; i += 32768) s += String.fromCharCode(...piece.subarray(i, i + 32768));
        at = (await engine.clipWrite(d.id, at, btoa(s))).size;
      }, (p) => (part = p), () => stop);
      if (stop) return;
      const { file } = await engine.clipFinish(d.id, clipName(d), set.folder || undefined);
      saved = file;
      if (gone) app.toast("The transition video is saved");
    } catch (e) {
      problem = message(e);
    } finally {
      busy = false;
      if (gone) void engine.clipDrop(d.id).catch(() => {});
    }
  }

  async function choose() {
    const dir = await pickFolder({ directory: true, multiple: false, title: "Where should the videos go?", defaultPath: set.folder || data?.folder }).catch(() => null);
    if (typeof dir === "string") { app.settings.clips.folder = dir; app.save(); }
  }
  const close = () => (app.clip = null);
</script>

<svelte:window onkeydown={(e) => { if (e.key === "Escape") close(); }} />

<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
<div class="scrim" onclick={(e) => e.target === e.currentTarget && !busy && close()}>
  <div class="dlg" role="dialog" aria-modal="true" aria-label="Transition video">
    <header>
      <h2 class="h2">Transition video</h2>
      <button class="iconbtn" onclick={close} aria-label="Close"><XIcon size={16} /></button>
    </header>
    <div class="body">
      <div class="view {set.shape}">
        {#if data}
          {#key `${set.shape}${set.eq}${again}`}<canvas bind:this={canvas} aria-label="Preview of the video, without sound"></canvas>{/key}
        {:else if !problem}<span class="muted">Cutting the transition</span>{/if}
      </div>
      <div class="side">
        {#if data}
          <p class="songs"><b>{credit(data.decks[0].title).song}</b><span class="muted">into</span><b>{credit(data.decks[1].title).song}</b></p>
        {/if}
        <div class="f"><span id="clip-shape">Shape</span>
          <div class="seg" role="group" aria-labelledby="clip-shape">
            <button aria-pressed={set.shape === "tall"} disabled={busy} onclick={() => { app.settings.clips.shape = "tall"; app.save(); }}>Vertical</button>
            <button aria-pressed={set.shape === "wide"} disabled={busy} onclick={() => { app.settings.clips.shape = "wide"; app.save(); }}>Horizontal</button>
          </div>
        </div>
        <div class="f"><span id="clip-eq">Equalizer</span>
          <div class="seg wrap" role="group" aria-labelledby="clip-eq">
            {#each EQUALIZERS as q (q.id)}<button aria-pressed={set.eq === q.id} disabled={busy} onclick={() => { app.settings.clips.eq = q.id; app.save(); }}>{q.name}</button>{/each}
          </div>
          {#if set.eq === "auto"}<small class="muted">Changes from bars to a record at the switch.</small>{/if}
        </div>
        <div class="f"><span>Save in</span>
          <div class="dir"><span class="mono" title={set.folder || data?.folder}>{set.folder || data?.folder || "Videos"}</span>
            <button class="btn sm" onclick={choose} disabled={busy}><FolderOpenIcon size={14} /> Choose</button></div>
        </div>
        <div class="end">
          {#if problem}<p class="bad" role="alert">{problem}</p>{/if}
          {#if saved && !busy}<p class="ok" role="status"><CheckIcon size={14} weight="bold" /> Saved. Ready for a story or a post.</p>{/if}
          {#if busy}
            <div class="pbar" role="progressbar" aria-label="Making the video" aria-valuenow={Math.round(part * 100)}><i style:transform={`scaleX(${part})`}></i></div>
            <div class="go"><span class="muted">{part < 1 ? `Drawing ${Math.round(part * 100)}%` : "Adding the sound"}</span><button class="btn" onclick={() => (stop = true)}>Cancel</button></div>
          {:else}
            <div class="go">
              {#if saved}<button class="btn" onclick={() => revealItemInDir(saved).catch((e) => (problem = message(e)))}><FolderOpenIcon size={15} /> Show in folder</button>{/if}
              <button class="btn" class:primary={!saved} onclick={make} disabled={!data}><FilmStripIcon size={15} /> {saved ? "Save another" : "Save video"}</button>
            </div>
          {/if}
          <small class="muted">30 seconds, 1080p, with sound. The preview is silent. Social apps may mute songs you have no rights to.</small>
        </div>
      </div>
    </div>
  </div>
</div>

<style>
  .scrim { position: fixed; inset: 0; z-index: 70; display: grid; place-items: center; padding: 12px; background: color-mix(in oklab, #000 62%, transparent); }
  .dlg { width: min(860px, 100%); max-height: calc(100dvh - 24px); overflow: auto; background: var(--panel); border: 1px solid var(--line-hi); border-radius: 10px; box-shadow: 0 24px 64px #000a; }
  header { display: flex; align-items: center; justify-content: space-between; height: 52px; padding: 0 12px 0 20px; border-bottom: 1px solid var(--line); }
  .h2 { font-size: 16px; margin: 0; }
  p { margin: 0; line-height: 1.5; }
  .body { display: grid; grid-template-columns: minmax(0, 1.25fr) minmax(0, 1fr); gap: 24px; padding: 20px; }
  .view { height: min(600px, calc(100dvh - 130px)); display: grid; place-items: center; border-radius: var(--radius); background: var(--well); box-shadow: inset 0 0 0 1px var(--line); overflow: hidden; }
  .view canvas { max-width: 100%; max-height: 100%; min-height: 0; display: block; }
  .view.tall canvas { height: 100%; aspect-ratio: 9 / 16; }
  .view.wide canvas { width: 100%; aspect-ratio: 16 / 9; }
  .side { display: flex; flex-direction: column; gap: 18px; min-width: 0; }
  .songs { display: grid; gap: 2px; font-size: 15px; overflow-wrap: anywhere; }
  .songs .muted { font-size: 12px; }
  .f { display: grid; gap: 6px; font-size: 12px; color: var(--muted); justify-items: start; }
  .wrap { flex-wrap: wrap; }
  .dir { display: flex; align-items: center; gap: 8px; width: 100%; min-width: 0; }
  .dir .mono { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--text-2); }
  .end { margin-top: auto; display: grid; gap: 10px; }
  .end small { line-height: 1.5; }
  .go { display: flex; align-items: center; justify-content: flex-end; gap: 8px; }
  .go .muted { margin-right: auto; font-variant-numeric: tabular-nums; }
  .bad { color: var(--danger); }
  .ok { display: flex; align-items: center; gap: 8px; }
  .ok :global(svg) { color: #5ad17a; }
  .pbar { height: 4px; border-radius: 2px; background: var(--well); overflow: hidden; }
  .pbar i { display: block; height: 100%; background: var(--accent); transform-origin: left; }
  @media (max-width: 700px) { .body { grid-template-columns: minmax(0, 1fr); } .view { height: 46dvh; } }
</style>
