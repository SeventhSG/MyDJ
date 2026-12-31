<script lang="ts">
  import Creativity from "../ui/Creativity.svelte";
  import SetJourney from "../ui/SetJourney.svelte";
  import type { EnergyPoint } from "../engine";
  // The questions MyDJ asks before it takes over: the room, the order, the songs. Then it preps.
  import { app, titleFromPath, type Mood } from "../state.svelte";
  import XIcon from "phosphor-svelte/lib/XIcon";
  import Logo from "../ui/Logo.svelte";

  const MOODS: { id: Mood; name: string; text: string }[] = [
    { id: "chill", name: "Chill", text: "Long smooth blends, songs play out. Dinner, warm-up, talking." },
    { id: "normal", name: "Normal", text: "A party that moves. Mashups and loops, songs get their best part." },
    { id: "hype", name: "Hype", text: "Fast cuts to the hooks, drops on drops. The floor is full." },
    { id: "auto", name: "Let MyDJ read it", text: "Starts easy, builds, rests, builds again. Picks per transition." },
  ];

  let step = $state(0);
  app.prepNote = "";      // what was wrong the last time may not be any more
  const songs = $derived(app.selected.length >= 2 ? app.selected : app.tracks.map((t) => t.path));
  const key = "mydj.setJourney";
  function loadJourney(): { enabled: boolean; points: EnergyPoint[] } {
    try {
      const { enabled, points } = JSON.parse(localStorage.getItem(key) ?? "{}");
      if (Array.isArray(points) && points.length >= 2 && points.length <= 32 &&
          points.every((pair, i) => Array.isArray(pair) && pair.length === 2 &&
            pair.every(n => Number.isInteger(n) && n >= 0 && n <= 100) &&
            (!i || pair[0] > points[i - 1][0])) && points[0][0] === 0 && points.at(-1)[0] === 100) {
        return { enabled: enabled === true, points };
      }
    } catch { /* Start with a fresh curve if storage is unavailable. */ }
    return { enabled: false, points: [[0, 22], [35, 83], [55, 39], [83, 98], [100, 42]] };
  }
  let journey = $state(loadJourney());

  function next() {
    try { localStorage.setItem(key, JSON.stringify(journey)); } catch { /* Still usable for this set. */ }
    step = 1;
  }

  // How far prep is, with the song being worked on counted in parts: beats are about a tenth of it.
  const prep = $derived.by(() => {
    const p = app.progress;
    if (p?.task !== "analyze" || !p.n) return null;
    const i = p.i ?? 0, w = app.songWork;
    const file = (x?: string) => (x ?? "").split(/[\\/]/).pop() ?? "";
    const same = !!w && file(w.path) === file(p.path);
    const done = w?.stage === "run" && w.n ? w.i / w.n : 0;
    return {
      i, n: p.n, title: titleFromPath(p.path ?? ""),
      share: (i + (same ? (w!.kind === "stems" ? 0.1 + 0.85 * done : 0.1 * done) : 0)) / p.n,
      line: !w ? "" : w.stage === "download" ? "Getting an AI model"
        : w.stage === "load" ? "Loading an AI model"
        : w.stage === "check" ? "Checking that the graphics card gets it right (once)"
        : `${w.kind === "stems" ? "Separating voice and drums" : "Finding the beat"}, part ${w.i + 1} of ${w.n}${same ? "" : `, ${titleFromPath(w.path)}`}`,
      cpu: w?.stage === "run" && w.device === "cpu",
    };
  });

  async function go() {
    app.selected = songs;
    step = 3;
    const ok = await app.prepare(journey.enabled ? $state.snapshot(journey.points) : undefined);
    if (!ok) { step = 2; return; }
    app.aiMode = true;
    app.setupOpen = false;
    app.view = "deck";
    app.t = 0;
    // MyDJ takes over: the set starts by itself the moment the first song is rendered.
    if (app.ready.includes(0)) app.play(0);
    else app.autoStart = true;
  }
</script>

<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
<div class="scrim" onclick={() => !app.preparing && (app.setupOpen = false)}>
  <div class="dlg" role="dialog" tabindex="-1" aria-modal="true" aria-label="AI mode setup" onclick={(e) => e.stopPropagation()}>
    <header>
      <div class="persona"><span class="av"><Logo size={16} /></span><div class="name">Set up the AI DJ</div></div>
      <div class="steps"><span class="silk">Step {Math.min(step, 2) + 1} of 3</span>{#each [0, 1, 2] as i}<i class:on={step >= i}></i>{/each}</div>
      {#if !app.preparing}<button class="x" aria-label="Close" onclick={() => (app.setupOpen = false)}><XIcon size={16} /></button>{/if}
    </header>

    {#if step === 0}
      <div class="heading">
        <h2 class="q">Shape the set</h2>
        <div class="choice" role="group" aria-label="Energy planning">
          <button aria-pressed={!journey.enabled} onclick={() => journey.enabled = false}>Mood</button>
          <button aria-pressed={journey.enabled} onclick={() => journey.enabled = true}>Timeline</button>
        </div>
      </div>
      {#if journey.enabled}
        <SetJourney bind:points={journey.points} count={songs.length} />
      {:else}
      <div class="opts">
        {#each MOODS as m}
          <button class="opt" class:on={app.settings.mood === m.id} onclick={() => { app.settings.mood = m.id; app.save(); }}>
            <span class="on-name">{m.name}</span><span class="muted small">{m.text}</span>
          </button>
        {/each}
      </div>
      {/if}
      <button class="opt check" class:on={app.settings.vibeMix} aria-pressed={app.settings.vibeMix}
        onclick={() => { app.settings.vibeMix = !app.settings.vibeMix; app.save(); }}>
        <span class="on-name">Full vibe mix <span class="muted small">Experimental</span></span>
        <span class="muted small">Play 20 to 30 seconds of each song, using its best part when possible.</span>
      </button>
      <footer><span></span><button class="btn primary" onclick={next}>Next</button></footer>
    {:else if step === 1}
      <h2 class="q">Who picks the order?</h2>
      <div class="opts two">
        <button class="opt" class:on={app.settings.letAiOrder} onclick={() => { app.settings.letAiOrder = true; app.save(); }}>
          <span class="on-name">MyDJ does</span><span class="muted small">{journey.enabled ? "Match the songs and transitions to your energy timeline." : "Order songs for smooth handovers that fit the mood."}</span>
        </button>
        <button class="opt" class:on={!app.settings.letAiOrder} onclick={() => { app.settings.letAiOrder = false; app.save(); }}>
          <span class="on-name">Keep my order</span><span class="muted small">{journey.enabled ? "Keep the songs as picked. Only transitions follow your timeline." : "Play songs as picked and find the best transition for each pair."}</span>
        </button>
      </div>
      <Creativity />
      <footer><button class="btn ghost" onclick={() => (step = 0)}>Back</button><button class="btn primary" onclick={() => (step = 2)}>Next</button></footer>
    {:else if step === 2}
      <h2 class="q">Ready to prep {songs.length} songs?</h2>
      {#if app.prepNote}<p class="note" role="alert">{app.prepNote}</p>{/if}
      {#if songs.length < 2}
        <p class="muted">There are not enough songs yet. Add a music folder in the library first.</p>
        <footer><button class="btn ghost" onclick={() => (step = 1)}>Back</button><button class="btn primary" onclick={() => { app.setupOpen = false; app.view = "library"; }}>Open library</button></footer>
      {:else}
        {#if journey.enabled}
          <SetJourney points={journey.points} count={songs.length} preview />
          <p class="muted">{journey.points.length} points · {app.settings.letAiOrder ? "Song order and transitions" : "Transitions only"}</p>
        {/if}
        <p class="muted">Playback starts when the first song is ready. MyDJ prepares upcoming songs while you listen.</p>
        <footer><button class="btn ghost" onclick={() => (step = 1)}>Back</button><button class="btn primary" onclick={go}>Prep the set</button></footer>
      {/if}
    {:else}
      <h2 class="q">Listening to the songs</h2>
      {#if app.prepNote}<p class="note" role="alert">{app.prepNote}</p>{/if}
      {#if prep}
        <div class="pbar"><div style:transform={`scaleX(${prep.share})`}></div></div>
        <div class="work">
          <p class="small"><span class="mono">Song {Math.min(prep.i + 1, prep.n)} of {prep.n}</span> {prep.title}</p>
          <p class="muted small">{prep.line || "Reading the song"}</p>
          {#if prep.cpu}<p class="muted small">Running on the processor, not the graphics card. This is slower: a few minutes a song on some PCs.</p>{/if}
        </div>
      {:else}
        <div class="pbar busy"><div></div></div>
        <p class="muted small">Planning the order and every transition</p>
      {/if}
    {/if}
  </div>
</div>

<style>
  .scrim { position: fixed; inset: 0; z-index: 20; display: grid; place-items: center; background: color-mix(in oklab, #000 62%, transparent); animation: fade 160ms var(--ease-out); }
  .dlg { width: min(640px, calc(100vw - 48px)); background: var(--panel); border: 1px solid var(--line-hi); border-radius: 10px; padding: 0 24px 20px; display: grid; gap: 20px; box-shadow: 0 24px 64px #000a; animation: rise 220ms var(--ease-out); }
  header { display: flex; align-items: center; gap: 16px; height: 52px; margin: 0 -24px; padding: 0 12px 0 20px; border-bottom: 1px solid var(--line); }
  .persona { display: flex; gap: 10px; align-items: center; flex: 1; }
  .av { width: 28px; height: 28px; border-radius: var(--radius-sm); display: grid; place-items: center; background: var(--well); color: var(--accent); box-shadow: inset 0 0 0 1px var(--line); }
  .name { font-weight: 600; font-size: 14px; }
  .steps { display: flex; gap: 4px; align-items: center; }
  .steps .silk { margin-right: 8px; }
  .steps i { width: 16px; height: 3px; border-radius: 2px; background: var(--line-hi); }
  .steps i.on { background: var(--accent); }
  .x { border: 1px solid transparent; background: none; color: var(--muted); width: 28px; height: 28px; display: grid; place-items: center; border-radius: var(--radius-sm); }
  .x:hover { color: var(--text); background: var(--raise); border-color: var(--line); }
  .q { margin: 0; font-size: 22px; font-weight: 600; letter-spacing: -0.01em; }
  .heading { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; }
  .choice { display: flex; gap: 2px; padding: 3px; border-radius: var(--radius); background: var(--well); }
  .choice button { color: var(--muted); font-weight: 500; background: transparent; padding: 8px 13px; border: 0; border-radius: var(--radius-sm); }
  .choice [aria-pressed="true"] { color: var(--accent); background: var(--raise); }
  .opts { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
  .opt { position: relative; display: grid; gap: 4px; text-align: left; padding: 14px 14px 14px 40px; border-radius: var(--radius); border: 1px solid var(--line); background: var(--well); transition: border-color 120ms var(--ease-out), background 120ms var(--ease-out); }
  .opt::before { content: ""; position: absolute; left: 14px; top: 16px; width: 14px; height: 14px; border-radius: 50%; box-shadow: inset 0 0 0 1px var(--line-hi); background: var(--panel); }
  .opt:hover { border-color: var(--line-hi); }
  .opt.on { border-color: color-mix(in oklab, var(--accent) 55%, var(--line)); background: var(--raise); }
  .opt.on::before { box-shadow: inset 0 0 0 4px var(--accent); background: var(--accent-ink); }
  .on-name { font-weight: 600; }
  /* An on/off option next to the moods: a square box instead of a radio dot. */
  .opt.check { margin-top: 8px; width: 100%; }
  .opt.check::before { border-radius: 4px; }
  .small { font-size: 12px; }
  .work { display: grid; gap: 4px; font-variant-numeric: tabular-nums; }
  .work p { margin: 0; overflow-wrap: anywhere; }
  .work .mono { margin-right: 8px; color: var(--muted); }
  .note { margin: 0; padding: 10px 12px; border: 1px solid color-mix(in oklab, var(--danger) 60%, var(--line)); border-radius: var(--radius-sm); font-size: 13px; line-height: 1.45; }
  p { margin: 0; line-height: 1.55; }
  footer { display: flex; justify-content: space-between; padding-top: 16px; margin: 0 -24px; padding-left: 24px; padding-right: 24px; border-top: 1px solid var(--line); }
  .pbar { height: 4px; border-radius: 2px; background: var(--well); overflow: hidden; }
  .pbar div { height: 100%; background: var(--accent); transform-origin: left; transition: transform 300ms var(--ease-out); }
  .pbar.busy div { width: 30%; animation: slide 1.2s ease-in-out infinite; }
  @keyframes slide { from { transform: translateX(-100%); } to { transform: translateX(340%); } }
  /* Small screens and phones on their side: the dialog never runs past the screen. Its middle
     scrolls; the title and the Next button stay in view. It also covers the phone's bottom bar. */
  .scrim { z-index: 70; padding: 12px; box-sizing: border-box; }
  .dlg { max-height: calc(100dvh - 24px); overflow: auto; }
  header { position: sticky; top: 0; z-index: 2; background: var(--panel); }
  footer { position: sticky; bottom: -20px; z-index: 2; background: var(--panel); padding-bottom: 20px; margin-bottom: -20px; }
  @media (max-width: 640px), (max-height: 500px) {
    .dlg { width: 100%; padding: 0 16px 16px; gap: 14px; }
    header { margin: 0 -16px; padding: 0 8px 0 14px; gap: 10px; }
    footer { margin: 0 -16px -16px; padding: 12px 16px 16px; bottom: -16px; }
    .steps .silk { display: none; }
    .q { font-size: 19px; }
    .opt { padding: 12px 12px 12px 36px; }
    .opt::before { left: 12px; top: 14px; }
  }
  @media (max-width: 520px) { .opts { grid-template-columns: minmax(0, 1fr); } }
  @keyframes fade { from { opacity: 0; } }
  @keyframes rise { from { opacity: 0; transform: translateY(8px); } }
</style>
