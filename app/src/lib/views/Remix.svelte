<script lang="ts">
  import { onMount } from "svelte";
  import { app, titleFromPath } from "$lib/state.svelte";
  import { remix, MAX_SONGS } from "$lib/remix.svelte";
  import type { RemixInfo } from "$lib/engine";
  import MagnifyingGlassIcon from "phosphor-svelte/lib/MagnifyingGlassIcon";
  import PlayIcon from "phosphor-svelte/lib/PlayIcon";
  import PauseIcon from "phosphor-svelte/lib/PauseIcon";
  import TrashIcon from "phosphor-svelte/lib/TrashIcon";
  import FloppyDiskIcon from "phosphor-svelte/lib/FloppyDiskIcon";

  onMount(() => { void remix.start(); });
  $effect(() => { if (app.engineUp) void remix.start(); });
  // A new remix is shown where it landed, below the pairs it came from.
  let player = $state<HTMLElement>();
  let seen: string | undefined = remix.now?.id;
  $effect(() => {
    const id = remix.now?.id;
    if (id && player && id !== seen) player.scrollIntoView({ block: "nearest" });
    seen = id;
  });

  const SHOWN = 200;
  let query = $state("");
  let from = $state("");
  let asking = $state("");      // the remix whose delete button was pressed once

  const name = (path: string) => app.tracks.find((t) => t.path === path)?.title ?? titleFromPath(path);
  const pool = $derived.by(() => {
    const inside = from ? new Set(app.songsIn(from)) : null;
    const q = query.trim().toLowerCase();
    return app.tracks.filter((t) => (!inside || inside.has(t.path)) && (!q || (t.title ?? titleFromPath(t.path)).toLowerCase().includes(q)));
  });
  const on = $derived(new Set(remix.picked));
  const allOn = $derived(pool.length > 0 && pool.every((t) => on.has(t.path)));
  function pickAll() {
    const shown = new Set(pool.map((t) => t.path));
    remix.picked = allOn ? remix.picked.filter((p) => !shown.has(p)) : [...new Set([...remix.picked, ...shown])].slice(0, MAX_SONGS);
    remix.changed();
  }

  const clock = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
  const PART: Record<string, string> = { intro: "Intro", verse: "Verse", build: "Build", hook: "Hook", answer: "Other hook", break: "Break", outro: "Outro" };
  const bars = (r: RemixInfo) => r.peaks.map((p, i) => `M${i + 0.5} ${50 - p / 2.1}V${50 + p / 2.1}`).join("");
  function seekTo(e: MouseEvent, r: RemixInfo) {
    const box = (e.currentTarget as HTMLElement).getBoundingClientRect();
    remix.seek(Math.min(0.999, Math.max(0, (e.clientX - box.left) / box.width)) * r.duration);
  }
  function seekKey(e: KeyboardEvent, r: RemixInfo) {
    const d = e.key === "ArrowRight" ? 5 : e.key === "ArrowLeft" ? -5 : 0;
    if (d) { e.preventDefault(); remix.seek(Math.min(r.duration - 0.5, Math.max(0, remix.t + d))); }
  }
  const jobText = $derived.by(() => {
    const j = remix.job;
    if (!j) return "";
    if (j.stage === "learn") return j.path ? `Listening to ${name(j.path)}${j.n > 2 ? ` (${j.i + 1} of ${j.n})` : ""}` : j.kind === "pairs" ? "Comparing the songs" : "Getting the songs ready";
    return j.done < 0.2 ? "Opening both songs" : j.done < 0.85 ? "Putting voice and beat together" : "Setting the levels";
  });
  const share = $derived(remix.job ? (remix.job.stage === "learn" ? (remix.job.kind === "pairs" ? remix.job.i / Math.max(1, remix.job.n) : 0) : remix.job.done) : 0);
</script>

<section class="page">
  <aside class="panel songs" aria-label="Songs to remix">
    <div class="phead"><span class="ptitle">Songs</span><span class="pmeta">{remix.picked.length} picked</span></div>
    <div class="find">
      <label class="search"><MagnifyingGlassIcon size={14} /><input class="input" placeholder="Search songs" aria-label="Search songs" bind:value={query} /></label>
      <select class="input" aria-label="Songs from" bind:value={from}>
        <option value="">All songs</option>
        {#each app.settings.playlists as p (p.id)}<option value={p.id}>{p.name}</option>{/each}
      </select>
      <div class="both">
        <button class="btn sm" disabled={!pool.length} onclick={pickAll}>{allOn ? "Unpick these" : `Pick these ${Math.min(pool.length, MAX_SONGS)}`}</button>
        <button class="btn sm ghost" disabled={!remix.picked.length} onclick={() => { remix.picked = []; remix.changed(); }}>Clear picks</button>
      </div>
    </div>
    <div class="list">
      {#each pool.slice(0, SHOWN) as t (t.path)}
        <label class="song" class:on={on.has(t.path)}>
          <input type="checkbox" checked={on.has(t.path)} disabled={!on.has(t.path) && remix.picked.length >= MAX_SONGS} onchange={() => remix.toggle(t.path)} />
          <span class="cut">{t.title ?? titleFromPath(t.path)}</span>
          {#if t.bpm}<span class="mono muted">{Math.round(t.bpm)}</span>{/if}
        </label>
      {/each}
      {#if pool.length > SHOWN}<p class="hint">{pool.length - SHOWN} more. Search to find them.</p>{/if}
      {#if !pool.length}<p class="hint">{app.tracks.length ? "No song matches." : "Add a music folder in the Library first."}</p>{/if}
    </div>
  </aside>

  <div class="work">
    <header>
      <h1 class="h1">Remix <span class="chip">Beta</span></h1>
      <p class="muted">The voice of one song over the beat of another. Pick two songs, or pick many and MyDJ finds the pairs that fit best.</p>
    </header>

    {#if remix.error}<p class="err" role="alert">{remix.error}</p>{/if}

    {#if remix.job}
      <div class="panel job" role="status">
        <span class="cut">{jobText}</span>
        <button class="btn sm" onclick={() => remix.cancel()}>Stop</button>
        <div class="bar"><i style:transform={`scaleX(${share})`}></i></div>
      </div>
    {:else if remix.picked.length > 2 && !remix.pairs}
      <div class="panel ask">
        <p>{remix.picked.length} songs picked. Songs MyDJ has not heard yet are learned first, which takes longer.</p>
        <button class="btn primary" disabled={!app.engineUp} onclick={() => remix.find()}>Find pairs</button>
      </div>
    {:else if remix.picked.length < 2}
      <div class="panel ask"><p>{remix.picked.length ? "Pick one more song on the left." : "Pick songs on the left to start."}</p></div>
    {/if}

    {#if remix.pairs}
      <div class="panel">
        <div class="phead"><span class="ptitle">Best pairs</span><span class="pmeta">from {remix.searched} songs{remix.skipped ? `, ${remix.skipped} could not be read` : ""}</span></div>
        {#if remix.pairs.length}
          <div class="pairs">
            {#each remix.pairs as p (p.voice + "|" + p.beat)}
              <button class="pair" class:on={remix.pair?.a === p.voice && remix.pair?.b === p.beat} aria-pressed={remix.pair?.a === p.voice && remix.pair?.b === p.beat} onclick={() => remix.choose(p)}>
                <b class="mono">{Math.round(p.score)}</b>
                <span class="two"><span class="cut">{name(p.voice)}</span><span class="cut">over {name(p.beat)}</span></span>
                <span class="why">{p.why.slice(0, 2).join(", ")}</span>
              </button>
            {/each}
          </div>
        {:else}<p class="hint">None of these songs fit together: their tempos are too far apart, or there is no singing to use. Try other songs.</p>{/if}
      </div>
    {/if}

    {#if remix.pair}
      {@const p = remix.pair}
      <div class="panel setup">
        <fieldset><legend>Voice from</legend>
          <div class="seg voices">
            {#if remix.picked.length === 2 && !remix.pairs}<button aria-pressed={p.voice === ""} onclick={() => (remix.pair = { ...p, voice: "" })}>MyDJ decides</button>{/if}
            {#each [p.a, p.b] as s (s)}<button class="cut" aria-pressed={p.voice === s} title={name(s)} onclick={() => (remix.pair = { ...p, voice: s })}>{name(s)}</button>{/each}
          </div>
        </fieldset>
        <fieldset><legend>Length</legend>
          <div class="seg">
            <button aria-pressed={remix.length === "full"} onclick={() => (remix.length = "full")}>Full</button>
            <button aria-pressed={remix.length === "short"} onclick={() => (remix.length = "short")}>Short</button>
          </div>
        </fieldset>
        <button class="btn primary" disabled={!!remix.job || !app.engineUp} onclick={() => remix.make()}>Make remix</button>
      </div>
    {/if}

    {#if remix.now}
      {@const r = remix.now}
      <div class="panel player" bind:this={player}>
        <div class="top">
          <button class="btn primary play" disabled={app.playing} aria-label={remix.playing ? "Pause" : "Play"} onclick={() => remix.toggle_play()}>
            {#if remix.playing}<PauseIcon size={18} weight="fill" />{:else}<PlayIcon size={18} weight="fill" />{/if}
          </button>
          <div class="names"><h2 class="h2 cut" title={r.title}>{r.title}</h2><span class="muted cut">{r.voice_title} sings over {r.beat_title}</span></div>
          <span class="mono time">{clock(remix.t)} / {clock(r.duration)}</span>
        </div>
        {#if app.playing}<p class="hint flat">The set is playing. Pause it on the Decks to listen to a remix.</p>{/if}
        <!-- svelte-ignore a11y_click_events_have_key_events -->
        <div class="lcd wave" role="slider" tabindex="0" aria-label="Position" aria-valuemin="0" aria-valuemax={Math.round(r.duration)} aria-valuenow={Math.round(remix.t)} aria-valuetext={clock(remix.t)}
          onclick={(e) => seekTo(e, r)} onkeydown={(e) => seekKey(e, r)}>
          <svg viewBox="0 0 {r.peaks.length} 100" preserveAspectRatio="none" aria-hidden="true"><path d={bars(r)} /></svg>
          <svg class="done" viewBox="0 0 {r.peaks.length} 100" preserveAspectRatio="none" aria-hidden="true" style:clip-path={`inset(0 ${100 - (100 * remix.t) / r.duration}% 0 0)`}><path d={bars(r)} /></svg>
        </div>
        <div class="parts">{#each r.parts as q}<span class="cut" style:flex-grow={q.end - q.start} title={PART[q.name] ?? q.name}>{PART[q.name] ?? q.name}</span>{/each}</div>
        <div class="acts">
          <button class="btn primary" disabled={remix.saving} onclick={() => remix.save(r)}><FloppyDiskIcon size={15} /> {remix.saving ? "Saving" : "Save as file"}</button>
          <button class="btn" disabled={!!remix.job} onclick={() => remix.again(r)}>Another version</button>
          <button class="btn" disabled={!!remix.job} onclick={() => remix.swap(r)}>Swap voice and beat</button>
          {#if r.saved}<span class="muted cut saved" title={r.saved}>Saved as {r.saved.split(/[\\/]/).pop()}</span>{/if}
        </div>
      </div>
    {/if}

    {#if remix.list.length}
      <div class="panel">
        <div class="phead"><span class="ptitle">Your remixes</span><span class="pmeta">MyDJ keeps the last 12. Save the ones you like.</span></div>
        <div class="made">
          {#each remix.list as r (r.id)}
            <div class="one" class:on={remix.now?.id === r.id}>
              <button class="open" onclick={() => remix.show(r)}><span class="cut">{r.title}</span><span class="muted">{r.length === "short" ? "Short" : "Full"}{r.variant ? `, version ${r.variant + 1}` : ""}{r.saved ? ", saved" : ""}</span><span class="mono muted">{clock(r.duration)}</span></button>
              {#if asking === r.id}
                <button class="btn sm danger" onclick={() => { asking = ""; void remix.drop(r); }}>Delete</button>
                <button class="btn sm ghost" onclick={() => (asking = "")}>Keep</button>
              {:else}<button class="iconbtn" aria-label="Delete {r.title}" onclick={() => (asking = r.id)}><TrashIcon size={14} /></button>{/if}
            </div>
          {/each}
        </div>
      </div>
    {/if}
  </div>
</section>

<style>
  .page { flex: 1; min-height: 0; display: grid; grid-template-columns: minmax(260px, 340px) minmax(0, 1fr); gap: 12px; padding: 12px; }
  .cut { min-width: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .songs { display: grid; grid-template-rows: auto auto minmax(0, 1fr); min-height: 0; }
  .find { display: grid; gap: 8px; padding: 12px; border-bottom: 1px solid var(--line); }
  .search { position: relative; display: block; color: var(--muted); }
  .search :global(svg) { position: absolute; left: 10px; top: 9px; }
  .search .input { width: 100%; padding-left: 32px; }
  .both { display: flex; justify-content: space-between; gap: 8px; }
  .list { overflow: auto; padding: 4px; }
  .song { display: flex; align-items: center; gap: 10px; height: 30px; padding: 0 8px; border-radius: var(--radius-sm); color: var(--text-2); cursor: pointer; }
  .song .cut { flex: 1; }
  .song:hover, .song.on { background: var(--raise); color: var(--text); }
  .hint { margin: 0; padding: 12px; color: var(--muted); }
  .hint.flat { padding: 0; }
  .work { min-width: 0; overflow: auto; display: grid; align-content: start; gap: 12px; padding: 8px 4px 24px 8px; }
  header p { margin: 6px 0 0; max-width: 64ch; }
  .h1 { display: flex; align-items: center; gap: 10px; }
  .err { margin: 0; padding: 10px 12px; border: 1px solid color-mix(in oklab, var(--danger) 45%, var(--line)); border-radius: var(--radius); color: var(--text); overflow-wrap: anywhere; }
  .job { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: center; gap: 10px 12px; padding: 12px; }
  .bar { grid-column: 1 / -1; height: 3px; overflow: hidden; border-radius: 2px; background: var(--well); }
  .bar i { display: block; height: 100%; background: var(--accent); transform-origin: left; transition: transform 180ms var(--ease-out); }
  .ask { display: flex; align-items: center; justify-content: space-between; gap: 16px; padding: 12px; }
  .ask p { margin: 0; color: var(--text-2); }
  .pairs { max-height: 264px; overflow: auto; padding: 4px; }
  .pair { width: 100%; display: grid; grid-template-columns: 32px minmax(0, 1.2fr) minmax(0, 1fr); align-items: center; gap: 12px; padding: 7px 8px; border: 0; border-radius: var(--radius-sm); background: none; text-align: left; color: var(--text-2); }
  .pair:hover { background: var(--raise); }
  .pair.on { background: var(--raise); color: var(--text); box-shadow: inset 2px 0 0 var(--accent); }
  .pair b { font-size: 14px; color: var(--text); }
  .two { display: grid; min-width: 0; }
  .two span + span, .why { color: var(--muted); font-size: 12px; }
  .setup { display: flex; flex-wrap: wrap; align-items: end; gap: 12px 20px; padding: 12px; }
  .setup > .btn { margin-left: auto; }
  fieldset { border: 0; margin: 0; padding: 0; min-width: 0; }
  legend { padding: 0 0 6px; color: var(--muted); font-size: 12px; }
  .voices > button { max-width: 220px; }
  .player { display: grid; gap: 10px; padding: 12px; }
  .top { display: flex; align-items: center; gap: 12px; min-width: 0; }
  .play { width: 40px; height: 40px; padding: 0; flex: none; }
  .names { flex: 1; min-width: 0; display: grid; }
  .time { color: var(--text-2); }
  .wave { position: relative; height: 84px; overflow: hidden; cursor: pointer; }
  .wave svg { position: absolute; inset: 0; width: 100%; height: 100%; }
  .wave path { stroke: var(--muted); stroke-width: 0.8; opacity: 0.6; }
  .wave .done path { stroke: var(--accent); opacity: 1; }
  .parts { display: flex; gap: 2px; }
  .parts span { flex-basis: 0; padding-top: 4px; border-top: 2px solid var(--line-hi); color: var(--muted); font-size: 11px; }
  .acts { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
  .saved { flex: 1; }
  .made { padding: 4px; }
  .one { display: flex; align-items: center; gap: 6px; padding-right: 6px; border-radius: var(--radius-sm); }
  .one:hover, .one.on { background: var(--raise); }
  .open { flex: 1; min-width: 0; display: grid; grid-template-columns: minmax(0, 1fr) auto 44px; gap: 12px; height: 34px; align-items: center; padding: 0 8px; border: 0; background: none; text-align: left; }
  @media (max-width: 860px) { .page { grid-template-columns: minmax(0, 1fr); overflow: auto; } .songs { max-height: 340px; } .work { overflow: visible; } }
  @media (prefers-reduced-motion: reduce) { .bar i { transition: none; } }
</style>
