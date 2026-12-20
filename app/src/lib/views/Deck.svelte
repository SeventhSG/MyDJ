<script lang="ts">
  import { phone, onPhone } from "$lib/phone.svelte";
  // Height of the deck area: the layout tightens on shorter windows so it fits without scrolling.
  let boardH = $state(0);
  // Below this height even the tight layout would overlap, so the whole view scales down a little
  // instead (about 0.9 on a 1366x768 laptop); under 0.72 it scrolls rather than shrink text further.
  const FIT_H = 770;
  const fit = $derived(boardH > 0 && boardH < FIT_H ? Math.max(0.72, boardH / FIT_H) : 1);
  import { app } from "../state.svelte";
  import { beatOffset, boardAt, clock, CONTROLS, MOVE_NAMES, tempoAt, type Side } from "../board";
  import { engine, type DeckPlan } from "../engine";
  import Knob from "../ui/Knob.svelte";
  import Fader from "../ui/Fader.svelte";
  import Crossfader from "../ui/Crossfader.svelte";
  import Platter from "../ui/Platter.svelte";
  import Hands from "../ui/Hands.svelte";
  import Wave from "../ui/Wave.svelte";
  import KeyWheel from "../ui/KeyWheel.svelte";
  import Meter from "../ui/Meter.svelte";
  import Beats from "../ui/Beats.svelte";
  import SetStrip from "../ui/SetStrip.svelte";
  import PlayIcon from "phosphor-svelte/lib/PlayIcon";
  import PauseIcon from "phosphor-svelte/lib/PauseIcon";
  import SparkleIcon from "phosphor-svelte/lib/SparkleIcon";
  import BooksIcon from "phosphor-svelte/lib/BooksIcon";
  import SkipBackIcon from "phosphor-svelte/lib/SkipBackIcon";
  import SkipForwardIcon from "phosphor-svelte/lib/SkipForwardIcon";
  import EjectIcon from "phosphor-svelte/lib/EjectIcon";
  import FloppyDiskIcon from "phosphor-svelte/lib/FloppyDiskIcon";
  import ExportIcon from "phosphor-svelte/lib/ExportIcon";
  import ThumbsUpIcon from "phosphor-svelte/lib/ThumbsUpIcon";
  import StarIcon from "phosphor-svelte/lib/StarIcon";
  import ChatTextIcon from "phosphor-svelte/lib/ChatTextIcon";
  import ThumbsDownIcon from "phosphor-svelte/lib/ThumbsDownIcon";
  import FxPad from "../ui/FxPad.svelte";
  import Soundboard from "../ui/Soundboard.svelte";
  import Launchpad from "../ui/Launchpad.svelte";
  import SpeakerHighIcon from "phosphor-svelte/lib/SpeakerHighIcon";
  import SpeakerXIcon from "phosphor-svelte/lib/SpeakerXIcon";
  import HeadphonesIcon from "phosphor-svelte/lib/HeadphonesIcon";
  import { envAt } from "../board";

  let host = $state<HTMLElement>();
  let showSounds = $state(false);
  const reduce = typeof matchMedia !== "undefined" && matchMedia("(prefers-reduced-motion: reduce)").matches;

  // While you drag a waveform or turn a record, the board previews that moment; release jumps.
  let scrubT = $state<number | null>(null);
  // On a phone the sound runs a moment behind the PC's clock: draw what is heard.
  const T = $derived(scrubT ?? Math.max(0, app.t - phone.lag));
  const board = $derived(boardAt(app.timeline, T));
  const handover = $derived(board.live ?? board.next);
  const phase = $derived(board.live && board.left.deck && board.right.deck
    ? beatOffset(board.left.deck, board.right.deck, T) : null);
  const tl = $derived(app.timeline);
  let changing = $state(false);
  async function choose(index: number, move: string) {
    if (!tl || changing) return;
    const tr = tl.transitions[index];
    if (!tr || move === tr.move) return;
    changing = true;
    try {
      await engine.chooseMove(index, tr.move, move, [tl.decks[index].path, tl.decks[index + 1].path]);
      app.toast("Transition updated");
    } catch (e) {
      app.toast(String(e), "error");
    } finally {
      changing = false;
    }
  }
  const nowDeck = $derived.by(() => {
    if (!tl) return null;
    let cur = tl.decks[0];
    for (const d of tl.decks) if (d.start <= T) cur = d;
    return cur;
  });
  const upNext = $derived(tl && nowDeck ? tl.decks.slice(nowDeck.index + 1) : []);
  // Focus: the vibes and genres still to come, with how many songs each has, for the picker.
  const VIBES = ["sad", "chill", "groove", "hype"];
  const ahead = $derived(tl && nowDeck ? tl.decks.slice(nowDeck.index + 1) : []);
  const vibeCount = $derived(Object.fromEntries(VIBES.map((v) => [v, ahead.filter((d) => d.vibe === v).length])));
  const genreCount = $derived.by(() => {
    const c: Record<string, number> = {};
    for (const d of ahead) if (d.genre) c[d.genre] = (c[d.genre] ?? 0) + 1;
    return Object.entries(c).sort((a, b) => b[1] - a[1]);
  });
  let focusing = $state(false);
  async function pickFocus(e: Event) {
    focusing = true;
    await app.setFocus((e.currentTarget as HTMLSelectElement).value);
    focusing = false;
  }
  const LABELS: Record<string, string> = { high: "HI", mid: "MID", low: "LOW", gain: "VOL" };

  // Thumbs up or down on the transition that is playing or just finished (up to 40 s after).
  // The planner learns from every vote: the move's standing, and this exact pair next time.
  const rateable = $derived.by(() => {
    if (!tl) return null;
    let k = -1;
    tl.transitions.forEach((x, i) => { if (T >= x.start && T <= x.end + 40) k = i; });
    return k < 0 ? null : { i: k, x: tl.transitions[k] };
  });
  const voteKey = (x: { a: number; b: number; move: string }) => `${tl?.decks[x.a]?.path}|${tl?.decks[x.b]?.path}|${x.move}`;
  let votes = $state<Record<string, 2 | 1 | -1>>({});
  let rateErr = $state("");
  // Dev builds only: super like and comments, saved with the transition's details for a fine tune.
  const DEV = import.meta.env.DEV;
  let noted = $state<{ noted: number; train_at: number } | null>(null);
  let commenting = $state(false);
  let comment = $state("");
  // Circle of fifths in Camelot numbers: each step round the wheel gets its own hue,
  // neighbours (same number, or one step either way) are the keys that mix cleanly.
  function camelotParts(k?: string | null) { const m = k?.match(/^(\d{1,2})([AB])$/); return m ? { n: +m[1], l: m[2] } : null; }
  function keyHue(k: string) { const c = camelotParts(k); return c ? `hsl(${((c.n - 1) * 30) % 360} 70% ${c.l === "B" ? 62 : 48}%)` : "transparent"; }
  function keyTip(k?: string | null) {
    const c = camelotParts(k); if (!c) return "Key";
    const w = (n: number) => ((n + 11) % 12) + 1;
    return `Mixes cleanly with ${w(c.n - 1)}${c.l}, ${w(c.n + 1)}${c.l}, ${c.n}${c.l === "A" ? "B" : "A"}. Energy boost: ${w(c.n + 2)}${c.l}`;
  }
  let commentFor = $state<{ i: number; key: string } | null>(null);
  let commented = $state<Record<string, true>>({});
  if (DEV) engine.noted().then((n) => (noted = n)).catch(() => {});
  async function sendComment() {
    const target = commentFor;
    if (!target || !comment.trim()) return;
    const key = target.key;
    try {
      noted = await engine.note(target.i, comment.trim());
      commented[key] = true;
      comment = "";
      commenting = false;
    } catch {
      rateErr = "Could not save that comment";
    }
  }
  function saveSet() {
    const p = app.saveSet();
    if (p) app.toast(`Saved "${p.name}" with ${p.songs.length} songs. Rename it in the library.`);
  }

  async function rate(v: 2 | 1 | -1) {
    if (!rateable) return;
    const key = voteKey(rateable.x);
    const prev = votes[key];
    const next = prev === v ? 0 : v;                 // pressing the same thumb again takes it back
    if (next === 0) delete votes[key]; else votes[key] = next;
    rateErr = "";
    try {
      const r = await engine.rate(rateable.i, next);
      if (DEV) noted = r;
    } catch {
      if (prev) votes[key] = prev; else delete votes[key];
      rateErr = "Could not save that vote";
    }
  }

  // "Artist - Title" as the deck shows it: the title large, the artist under it.
  function credit(t: string): { title: string; artist: string } {
    const i = t.indexOf(" - ");
    return i > 0 ? { artist: t.slice(0, i), title: t.slice(i + 3) } : { artist: "", title: t };
  }
  const SEG = 10;

  function bar(d: DeckPlan | null, t: number): number[] | null {
    if (!d) return null;
    for (const b of d.bars) if (t >= b[0] && t <= b[1]) return b;
    return null;
  }
  function level(s: Side): number {
    const b = bar(s.deck, T);
    return b && s.playing ? b[2] * s.values.gain : 0;
  }
  function vocalNow(s: Side): boolean {
    return !!s.deck && s.playing && s.deck.lines.some(([a, b]) => T >= a && T <= b);
  }
  function section(s: Side): string {
    if (!s.deck) return "-";
    let cur = "";
    for (const [t0, lvl, dens] of s.deck.sections) if (t0 <= T) cur = `${lvl} ${dens}`;
    return cur || "intro";
  }
  const lvlL = $derived(level(board.left)), lvlR = $derived(level(board.right));
  // Waiting for audio: MyDJ is told to play (or will start by itself) but this song is not rendered yet.
  const waiting = $derived(!!nowDeck && (app.playing || app.autoStart) && !app.ready.includes(nowDeck.index));

  function seek(t: number) {
    if (!tl) return;
    t = Math.max(0, Math.min(t, tl.duration - 1));
    app.seek(t);
  }
  const scrub = (t: number | null) => (scrubT = t);

  // Performance pads follow the real playhead even while a waveform is being scrubbed.
  const fxDeck = $derived.by(() => {
    const { left: l, right: r } = scrubT === null ? board : boardAt(tl, app.t);
    return (l.playing && (!r.playing || l.values.gain >= r.values.gain) ? l : r.playing ? r : l).deck;
  });
  const beat = $derived.by(() => {
    return fxDeck ? 60 / (tempoAt(fxDeck, app.t) * app.outputSpeed) : 0.5;
  });

  // Reset asks once, inline: a second press within 4 s clears the decks.
  let armed = $state(false);
  let armTimer: ReturnType<typeof setTimeout> | undefined;
  function reset() {
    if (!armed) {
      armed = true;
      clearTimeout(armTimer);
      armTimer = setTimeout(() => (armed = false), 4000);
      return;
    }
    clearTimeout(armTimer);
    armed = false;
    app.resetDecks();
  }

  /** Next: drop into the next transition. Back: to the start of this song, or the one before. */
  function skip(dir: 1 | -1) {
    app.skip(dir);
  }

  // Master out, right on the deck: volume (Up and Down keys too), mute, and where it plays.
  let unmuted = $state(0.8);
  const muted = $derived(app.settings.volume <= 0.001);
  function vol(v: number) {
    v = Math.max(0, Math.min(1, Math.round(v * 100) / 100));
    if (v > 0) unmuted = v;
    app.setVolume(v);
  }
  function toggleMute() {
    if (muted) vol(unmuted || 0.8);
    else { unmuted = app.settings.volume; vol(0); }
  }
  async function refreshDevices() {
    app.devices = await engine.devices().catch(() => []);
  }

  // What the AI is doing to a song on its own right now (its remix moments), for the pads.
  const aiPad = $derived.by(() => {
    for (const s of [board.left, board.right]) {
      const d = s.deck;
      if (!d || !s.playing) continue;
      for (const [hit, kind, from, style] of d.remix ?? []) {
        if (T < from || T > hit + d.bar_s) continue;
        const build = style ? `${style.toUpperCase()} BUILD` : "BUILD-UP";
        if (kind === "big_drop") return T < hit ? build : "DROP";
        if (kind === "fake_drop") return T < hit ? build : "FAKE DROP";
        if (kind === "run_back") return "RUN IT BACK";
      }
      if (envAt(d.env.rest, T) < 0.5) return "DRUM BREAK";
      if (envAt(d.env.inst, T) < 0.5) return "BEAT OUT";
      if (s.looping && !board.live) return "BEAT ROLL";
      if (!board.live && envAt(d.env.low, T) > 1.05) return "BASS UP";
      if (!board.live && envAt(d.env.low, T) < 0.6) return "BASS DOWN";
    }
    return null;
  });

  function onKey(e: KeyboardEvent) {
    const tag = (e.target as HTMLElement)?.tagName;
    if (!tl || tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
    if (e.key === "ArrowUp") { e.preventDefault(); vol(app.settings.volume + 0.05); return; }
    if (e.key === "ArrowDown") { e.preventDefault(); vol(app.settings.volume - 0.05); return; }
    const barS = nowDeck?.bar_s ?? 2;
    if (e.key === "ArrowRight") { e.preventDefault(); if (e.shiftKey) skip(1); else seek(T + 4 * barS); }
    else if (e.key === "ArrowLeft") { e.preventDefault(); if (e.shiftKey) skip(-1); else seek(T - 4 * barS); }
  }
</script>

<svelte:window onkeydown={onKey} />

{#snippet deck(s: Side, side: "left" | "right")}
  {@const d = s.deck}
  {@const letter = side === "left" ? "A" : "B"}
  {@const pct = (s.rate - 1) * 100}
  {@const setBpm = d ? (s.playing ? tempoAt(d, T) : d.bpm) : 0}
  {@const audibleBpm = s.playing ? setBpm * app.outputSpeed : setBpm}
  {@const plannedBpm = s.playing && d ? tempoAt(d, Math.min(d.end, T + 1.5)) * app.targetOutputSpeed : setBpm}
  {@const bpmChange = plannedBpm - audibleBpm}
  {@const showNext = app.playing && s.playing && !s.scratching && !s.looping && Math.abs(bpmChange) >= 0.3}
  {@const energy = s.playing ? (bar(d, T)?.[2] ?? 0) : 0}
  <div class="side" class:on={s.playing}>
    <header class="dhead">
      <span class="tag mono">{letter}</span>
      <div class="meta">
        {#if d}
          {@const c = credit(d.title)}
          <div class="title" title={d.title}>{c.title}</div>
          <div class="sub">
            <span class="state" class:live={s.playing}>{#if s.playing}On air{:else if T < d.start}Cued, in <span class="mono">{clock(d.start - T)}</span>{:else}Done{/if}</span>
            {#if c.artist}<span class="sep"></span><span class="artist">{c.artist}</span>{/if}
            <span class="sep"></span><span class="sect">{section(s)}</span>
          </div>
        {:else}
          <div class="title muted">Empty</div>
          <div class="sub">Waiting for a song</div>
        {/if}
      </div>
      <div class="readout lcd">
        <div class="ro tempo" title={d ? `Source ${d.bpm.toFixed(1)} BPM` : undefined}>
          <span class="silk">{s.scratching ? "Scratch" : s.looping ? "Loop BPM" : "BPM"}</span>
          <span class="v mono">{d && !s.scratching ? audibleBpm.toFixed(1) : "--.-"}</span>
          <span class="bpm-next mono" class:hide={!showNext} title="Near-term tempo" aria-hidden={!showNext}>
            {bpmChange > 0 ? "↑" : "↓"} {showNext ? plannedBpm.toFixed(1) : "000.0"}
          </span>
        </div>
        <div class="ro" title={keyTip(d?.key)}><span class="silk">Key</span><span class="v mono">{#if d?.key}<i class="kdot" style:background={keyHue(d.key)}></i>{/if}{d?.key ?? "--"}</span></div>
        <div class="ro wide"><span class="silk">Remain</span><span class="v mono">{d ? `-${clock(s.playing ? s.remaining : d.end - d.start)}` : "-:--"}</span></div>
      </div>
    </header>

    <div class="mid">
      <div class="stats">
        <div class="lamp" class:lit={vocalNow(s)} title="Vocals singing now"><i></i><span class="silk">Vocal</span></div>
        <div class="lamp" class:lit={s.looping || s.scratching} title="Loop or scratch"><i></i><span class="silk">{s.scratching ? "Scratch" : s.looping ? "Loop" : "FX"}</span></div>
        <div class="gauge" title={`Energy ${Math.round(energy * 100)}`}>
          <span class="silk">Energy</span>
          <span class="segs">{#each Array(SEG) as _, i}<i class:on={i < Math.round(energy * SEG)}></i>{/each}</span>
        </div>
        <div class="gauge" title={`Bass ${Math.round(s.values.low * 100)}`}>
          <span class="silk">Bass</span>
          <span class="segs">{#each Array(SEG) as _, i}<i class:on={i < Math.round(Math.min(1, s.values.low) * SEG)}></i>{/each}</span>
        </div>
      </div>
      <Platter {side} deck={d} t={T} onseek={seek} onscrub={scrub} gain={s.values.gain} playing={s.playing && app.playing} scratching={s.scratching} looping={s.looping} />
      <div class="ctlcol">
        <div class="pitch" class:active={app.aiMode && (side === "left" ? board.focus.left : board.focus.right) === "pitch"}>
          <span class="silk">Tempo</span>
          <div class="ptrack" data-ctl={`${side}-pitch`} style:--pv={Math.max(-1, Math.min(1, -pct / 8))}><i class="pzero"></i><b class="pcap"></b></div>
          <span class="mono pv">{pct >= 0 ? "+" : ""}{pct.toFixed(1)}%</span>
        </div>
        <Beats deck={d} t={T} on={s.playing && app.playing} />
      </div>
    </div>

    <div class="foot">
      <div class="pbtns">
        <button class="cue mono" data-ctl={`${side}-cue`} disabled={!d} onclick={() => d && seek(d.start)} title="Jump to the start of this song">Cue</button>
        <button class="dplay" data-ctl={`${side}-play`} class:lit={s.playing && app.playing} class:press={s.pressing} disabled={!d} onclick={() => app.togglePause()} aria-label="Play or pause">
          {#if s.playing && app.playing}<PauseIcon size={18} weight="fill" />{:else}<PlayIcon size={18} weight="fill" />{/if}
        </button>
      </div>
      <div class="over"><Wave deck={d} t={T} mode="overview" height={44} onseek={seek} onscrub={scrub} /></div>
    </div>
  </div>
{/snippet}

{#if !tl}
  <section class="empty">
    <div class="booth">
      <div class="slot"><Platter still side="left" /><span class="silk">Deck A</span></div>
      <div class="empty-copy">
        <span class="silk">No set loaded</span>
        <h1 class="h1">Nothing on the decks yet</h1>
        <p class="muted">Pick the songs for tonight in the library, or start the AI DJ and answer three questions. MyDJ plans the order and every transition before the first beat.</p>
        <div class="row">
          <button class="btn primary" onclick={() => (app.setupOpen = true)}><SparkleIcon size={16} weight="bold" /> Start the AI DJ</button>
          <button class="btn" onclick={() => (app.view = "library")}><BooksIcon size={16} /> Open library</button>
        </div>
      </div>
      <div class="slot"><Platter still side="right" /><span class="silk">Deck B</span></div>
    </div>
  </section>
{:else if onPhone && nowDeck}
  {@const nd = nowDeck}
  {@const nc = credit(nd.title)}
  <section class="pd" aria-label="Now playing">
    <div class="pd-now">
      <span class="pd-state" class:live={app.playing && !waiting}>{waiting ? "Getting ready" : app.playing ? "On air" : "Paused"}</span>
      <h1 class="pd-title">{nc.title}</h1>
      <div class="pd-artist">{nc.artist || "Unknown artist"}</div>
      <div class="pd-meta mono">{nd.bpm.toFixed(0)} BPM{nd.key ? `  ${nd.key}` : ""}  song {nd.index + 1} of {tl?.decks.length}</div>
    </div>
    <div class="pd-wave"><Wave deck={nd} t={T} mode="overview" height={72} onseek={seek} onscrub={scrub} live={() => scrubT ?? Math.max(0, app.smoothNow() - phone.lag)} /></div>
    <div class="pd-time mono"><span>{clock(Math.max(0, T - nd.start))}</span><span>-{clock(Math.max(0, nd.end - T))}</span></div>
    <div class="pd-btns">
      <button class="pd-skip" onclick={() => skip(-1)} aria-label="Back to the start of this song"><SkipBackIcon size={24} weight="fill" /></button>
      <button class="pd-play" class:busy={waiting} onclick={() => app.togglePause()} aria-label={app.playing ? "Pause" : "Play"}>
        {#if app.playing}<PauseIcon size={32} weight="fill" />{:else}<PlayIcon size={32} weight="fill" />{/if}
      </button>
      <button class="pd-skip" onclick={() => skip(1)} aria-label="Skip to the next mix"><SkipForwardIcon size={24} weight="fill" /></button>
    </div>
    <div class="pd-next">
      <span class="silk">Up next</span>
      {#each upNext.slice(0, 8) as d, i (d.path)}
        {@const dc = credit(d.title)}
        <div class="pd-row"><span class="mono muted">{i + 1}</span><span class="pd-rt"><span class="pd-r1">{dc.title}</span><span class="pd-r2">{dc.artist}</span></span></div>
      {:else}
        {#if !tl?.queue?.length}<p class="muted">That is the last song. Request one from the library.</p>{/if}
      {/each}
      {#if upNext.length > 8}<p class="muted">and {upNext.length - 8 + (tl?.queue?.length ?? 0)} more</p>{/if}
    </div>
  </section>
{:else}
  <div class="board" bind:clientHeight={boardH}>
  <div class="stage" bind:this={host} class:compact={boardH > 0 && boardH < 1000} class:tight={boardH > 0 && boardH < 720}
       style:zoom={fit < 1 ? fit : null} style:height={fit < 1 ? `${boardH / fit}px` : null}>
  <section class="top">
  <div class="transport console">
    <div class="tbtns">
    <button class="skip" onclick={() => skip(-1)} aria-label="Back to the start of this song" title="Back (Shift+Left)"><SkipBackIcon size={16} weight="fill" /></button>
    <button class="play" class:busy={waiting} onclick={() => app.togglePause()} aria-label={app.playing ? "Pause" : "Play"}>
      {#if app.playing}<PauseIcon size={18} weight="fill" />{:else}<PlayIcon size={18} weight="fill" />{/if}
    </button>
    <button class="skip" onclick={() => skip(1)} aria-label="Skip to the next mix" title="Next mix (Shift+Right)"><SkipForwardIcon size={16} weight="fill" /></button>
    </div>
    <div class="clock">
      <span class="mono big">{clock(T)}</span>
      {#if waiting}
        <span class="wait">Getting {app.rendering ?? nowDeck?.title ?? "the song"} ready</span>
      {:else}
        <span class="mono muted">of {clock(tl.duration)}, song {(nowDeck?.index ?? 0) + 1} of {tl.decks.length}</span>
      {/if}
    </div>
    <SetStrip {tl} t={T} ready={app.ready} onseek={seek} height={34} />
    {#if phase !== null}
      <span class="phase mono" title="Beat phase from the detected grids">
        {Math.abs(phase) < 0.02 ? "Beats aligned" : `B ${Math.round(Math.abs(phase) * 1000)} ms ${phase > 0 ? "late" : "early"}`}
      </span>
    {/if}
    <KeyWheel left={board.left.deck} right={board.right.deck} transition={handover} />
    <button class="reset save" onclick={saveSet} title="Save every song on the decks, requests included, as a playlist in play order">
      <FloppyDiskIcon size={15} /><span class="bl">Save as playlist</span>
    </button>
    <button class="reset save" disabled={!!app.deckJob}
      onclick={() => app.exportDeck(`Set ${new Date().toLocaleDateString("en-US", { month: "short", day: "numeric" })}`, [...new Set(tl.decks.map((d) => d.path))])}
      title="Write every song on the decks, with everything MyDJ learned about them, to one file you can import on another PC">
      <ExportIcon size={15} /><span class="bl">{app.deckJob?.stage === "export" ? `Exporting ${Math.min(app.deckJob.i + 1, app.deckJob.n)} of ${app.deckJob.n}...` : "Export deck"}</span>
    </button>
    <button class="reset" class:armed onclick={reset} title="Stop and take every song off the decks">
      <EjectIcon size={15} /><span class="bl" class:show={armed}>{armed ? "Press again to clear" : "Reset decks"}</span>
    </button>
  </div>

  </section>
  <section class="rhythm" aria-label="Aligned waveforms">
    {#each [board.left, board.right] as s, i}
      {@const d = s.deck}
      {@const marks = d && handover && (handover.a === d.index || handover.b === d.index) ? handover : undefined}
      <div class="rhythm-row">
        <span class="tag mono" class:live={s.playing}>{i === 0 ? "A" : "B"}</span>
        <div class="zoom"><Wave deck={d} t={T} mode="zoom" span={22} height={boardH > 0 ? Math.round(Math.max(56, Math.min(150, boardH * 0.085))) : 84} bassSwap={marks?.bass_swap}
          mixIn={marks && d && d.index === marks.b ? Math.max(marks.start, d.start) : undefined}
          mixOut={marks && d && d.index === marks.a ? Math.min(marks.end, d.end) : undefined} onseek={seek} onscrub={scrub} /></div>
      </div>
    {/each}
  </section>
  <section class="deck">
    {@render deck(board.left, "left")}

    <div class="mixer">
      <div class="strip">
        {#each [board.left, board.right] as s, k}
          {@const side = k === 0 ? "left" : "right"}
          {@const focus = k === 0 ? board.focus.left : board.focus.right}
          <div class="eq" style:order={k === 0 ? 0 : 4}>
            {#each CONTROLS.filter((c) => c !== "gain") as c}
              <Knob id={`${side}-${c}`} label={LABELS[c]} value={s.values[c]} active={app.aiMode && focus === c} size={36} />
            {/each}
          </div>
          <div class="chfader" style:order={k === 0 ? 1 : 3}>
            <Fader id={`${side}-gain`} value={s.values.gain} active={app.aiMode && focus === "gain"} />
            <span class="silk">{k === 0 ? "A" : "B"}</span>
          </div>
        {/each}
        <div class="meters" style:order="2">
          <Meter value={lvlL} label="A" />
          <Meter value={Math.min(1, Math.max(lvlL, lvlR) * 0.92 + Math.min(lvlL, lvlR) * 0.3)} label="M" />
          <Meter value={lvlR} label="B" />
        </div>
      </div>
      <Crossfader value={board.crossfade} active={!!board.live} />
      <div class="master">
        <button class="mute" class:on={muted} onclick={toggleMute} aria-pressed={muted} aria-label={muted ? "Unmute" : "Mute"} title={muted ? "Unmute" : "Mute the output"}>
          {#if muted}<SpeakerXIcon size={14} />{:else}<SpeakerHighIcon size={14} />{/if}
        </button>
        <input class="vol" type="range" min="0" max="1" step="0.01" value={app.settings.volume} aria-label="Master volume"
          title="Master volume (Up and Down keys)" oninput={(e) => vol(+(e.currentTarget as HTMLInputElement).value)} />
        <span class="mono vv">{Math.round(app.settings.volume * 100)}</span>
        <label class="mute dev" title={`Output: ${app.devices.find((x) => x.id === app.settings.device)?.name ?? "System default"}`}>
          <HeadphonesIcon size={14} />
          <select value={app.settings.device ?? ""} aria-label="Output device" onpointerdown={refreshDevices}
            onchange={(e) => app.setDevice((e.currentTarget as HTMLSelectElement).value || null)}>
            <option value="">System default</option>
            {#each app.devices as dv}<option value={dv.id}>{dv.name}</option>{/each}
          </select>
        </label>
      </div>
    </div>

    {@render deck(board.right, "right")}

  </section>

  <section class="lower">
    <div class="info">
      <div class="card why" class:live={!!board.live}>
        <div class="whyhead">
          <span class="ctitle">{board.live ? "Now mixing" : board.next ? "Next move" : "Last song"}</span>
          <span class="mname">{board.live ? (MOVE_NAMES[board.live.move] ?? board.live.move) : board.next ? (MOVE_NAMES[board.next.move] ?? board.next.move) : "Riding it out"}</span>
          {#if board.next && !board.live}<span class="mono cd">in {clock(board.next.start - T)}</span>{/if}
        </div>
        <div class="mbar">{#if board.live}<div style:transform={`scaleX(${Math.min(1, Math.max(0, (T - board.live.start) / Math.max(0.1, board.live.end - board.live.start)))})`}></div>{/if}</div>
        {#if handover}
          <p>{handover.why.slice(0, 3).map((w) => w.charAt(0).toUpperCase() + w.slice(1).replace(/\.$/, "")).join(". ")}{handover.why.length ? "." : ""}</p>
        {:else}
          <p class="muted">No more transitions in this set.</p>
        {/if}
        <div class="whyfoot">
          {#if handover?.bass_swap !== undefined}
            <button class="bass-cue mono" onclick={() => seek(handover.bass_swap!)}
              title="Seek to the marker where the outgoing lows cut and the incoming lows open">Bass swap {clock(handover.bass_swap)}</button>
          {/if}
          {#if rateable}
            {@const mine = votes[voteKey(rateable.x)]}
            <div class="rate">
              <span class="rq">{rateErr || (mine ? "Noted" : "Rate it")}</span>
              {#if DEV}
                <button class="thumb" class:on={mine === 2} onclick={() => rate(2)} aria-pressed={mine === 2} aria-label="Super like this transition" title="Super like: loved this one"><StarIcon size={14} weight={mine === 2 ? "fill" : "regular"} /></button>
              {/if}
              <button class="thumb" class:on={mine === 1} onclick={() => rate(1)} aria-pressed={mine === 1} aria-label="Thumbs up on this transition" title="Good mix: do more like this"><ThumbsUpIcon size={14} weight={mine === 1 ? "fill" : "regular"} /></button>
              <button class="thumb" class:on={mine === -1} onclick={() => rate(-1)} aria-pressed={mine === -1} aria-label="Thumbs down on this transition" title="Bad mix: do less like this"><ThumbsDownIcon size={14} weight={mine === -1 ? "fill" : "regular"} /></button>
              {#if DEV}
                <button class="thumb" class:on={commenting || commented[voteKey(rateable.x)]} onclick={() => { commenting = !commenting; commentFor = commenting && rateable ? { i: rateable.i, key: voteKey(rateable.x) } : null; }} aria-pressed={commenting} aria-label="Comment on this transition" title="Leave a comment"><ChatTextIcon size={14} weight={commented[voteKey(rateable.x)] ? "fill" : "regular"} /></button>
              {/if}
            </div>
          {/if}
        </div>
        {#if rateable}
          {#if DEV && commenting}
            <form class="note" onsubmit={(e) => { e.preventDefault(); sendComment(); }}>
              <!-- svelte-ignore a11y_autofocus -->
              <input bind:value={comment} maxlength="1000" placeholder="What made it work, or not?" aria-label="Comment on this transition" autofocus onkeydown={(e) => { if (e.key === "Escape") commenting = false; e.stopPropagation(); }} />
              <button type="submit" disabled={!comment.trim()}>Save</button>
            </form>
          {/if}
          {#if DEV && noted}
            <div class="noted mono" title="Votes and comments so far. At {noted.train_at} there is enough to fine tune on.">{Math.min(noted.noted, noted.train_at)}/{noted.train_at} noted{noted.noted >= noted.train_at ? ", ready to train" : ""}</div>
          {/if}
          {@const jv = app.judged[rateable.i]}
          {#if jv}
            <div class="judge" title={jv.notes.length ? jv.notes.join(". ") : jv.verdict}>
              <span class="grade mono" class:good={jv.score >= 80}>{jv.grade}</span>
              <span class="jt">Judge {jv.score}/100: {jv.verdict}</span>
            </div>
          {/if}
        {/if}
      </div>
      <div class="card"><FxPad {beat} /></div>
      <div class="card pads" class:away={showSounds}>
        <button class="swap-panel" onclick={() => (showSounds = true)}>Sounds</button>
        <Launchpad {beat} deck={fxDeck} ai={aiPad} />
      </div>
      <div class="card sounds" class:away={!showSounds}>
        <button class="swap-panel" onclick={() => (showSounds = false)}>Pads</button>
        <Soundboard {beat} deck={fxDeck} />
      </div>
      <div class="card queue">
        <div class="qhead">
          <div class="ctitle">Up next</div>
          <select class="focus" class:on={app.focus !== "off"} value={app.focus} onchange={pickFocus} disabled={focusing || !ahead.length}
                  aria-label="Focus the rest of the set on a vibe or a genre" title="Play songs of one vibe or genre next; the rest wait at the end">
            <option value="off">Any vibe</option>
            <optgroup label="Vibe">
              {#each VIBES as v}<option value={`vibe:${v}`} disabled={!vibeCount[v]}>{v[0].toUpperCase() + v.slice(1)} ({vibeCount[v]})</option>{/each}
            </optgroup>
            {#if genreCount.length}
              <optgroup label="Genre">
                {#each genreCount as [g, n]}<option value={`genre:${g}`}>{g} ({n})</option>{/each}
              </optgroup>
            {/if}
          </select>
        </div>
        {#each upNext as d, i}
          {@const tr = tl?.transitions[d.index - 1]}
          <div class="qrow" title={[d.genre, d.vibe].filter(Boolean).join(", ")}>
            <span class="mono muted">{String(i + 1).padStart(2, "0")}</span>
            <span class="qt">{d.title}</span>
            {#if tr && tr.alternatives?.length}
              <select class="move-choice" aria-label={`Transition into ${d.title}`} title="Choose a transition before the outgoing deck is buffered"
                disabled={changing || ((app.playing || T > 0) && (tl?.decks[tr.a]?.start ?? 0) < T + 75)}
                value={tr.move} onchange={(e) => { const move = e.currentTarget.value; e.currentTarget.value = tr.move; void choose(tr.a, move); }}>
                {#each [tr.move, ...tr.alternatives] as move}<option value={move}>{MOVE_NAMES[move] ?? move}</option>{/each}
              </select>
            {:else}
              <span class="mono muted">{d.bpm.toFixed(0)}</span><span class="mono muted">{d.key ?? ""}</span>
            {/if}
          </div>
        {:else}
          {#if !tl?.queue?.length}<p class="muted">That is the last song. Add a request from the library.</p>{/if}
        {/each}
        {#each tl?.queue ?? [] as q, i (q.path)}
          <div class="qrow waiting" title="In the set. Its transition is still being planned.">
            <span class="mono muted">{String(upNext.length + i + 1).padStart(2, "0")}</span>
            <span class="qt">{q.title}</span>
            <span class="mono muted">{q.bpm?.toFixed(0) ?? ""}</span><span class="mono muted">{q.key ?? ""}</span>
          </div>
        {/each}
      </div>
    </div>
  </section>
  {#if app.aiMode && !app.lite}<div class="hl"><Hands {board} {host} {reduce} t={T} /></div>{/if}
  </div>
  </div>
{/if}

<style>
  /* The phone: one calm column. The song, a wave that glides, three buttons, what comes next. */
  .pd { display: grid; gap: 14px; padding: 16px 16px 24px; align-content: start; max-width: 560px; margin: 0 auto; width: 100%; box-sizing: border-box; }
  .pd-now { display: grid; gap: 4px; min-width: 0; }
  .pd-state { font-size: 11px; letter-spacing: 0.1em; text-transform: uppercase; color: var(--muted); }
  .pd-state.live { color: var(--accent); }
  .pd-title { margin: 0; font-size: 24px; line-height: 1.15; font-weight: 600; letter-spacing: -0.02em; overflow-wrap: anywhere; display: -webkit-box; -webkit-line-clamp: 2; line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
  .pd-artist { font-size: 16px; color: var(--text-2); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .pd-meta { font-size: 12px; color: var(--muted); white-space: pre; }
  .pd-wave { border-radius: var(--radius); overflow: hidden; background: var(--well); }
  .pd-time { display: flex; justify-content: space-between; font-size: 12px; color: var(--text-2); margin-top: -8px; }
  .pd-btns { display: flex; align-items: center; justify-content: center; gap: 28px; padding: 4px 0; }
  .pd-skip { width: 56px; height: 56px; border-radius: 50%; border: 1px solid var(--line); background: var(--panel); color: var(--text); display: grid; place-items: center; }
  .pd-play { width: 76px; height: 76px; border-radius: 50%; border: 0; background: var(--accent); color: var(--accent-ink); display: grid; place-items: center; }
  .pd-play.busy { opacity: 0.6; }
  .pd-next { display: grid; gap: 2px; }
  .pd-next .silk { margin-bottom: 4px; }
  .pd-next p { margin: 6px 0 0; font-size: 12px; }
  .pd-row { display: grid; grid-template-columns: 22px minmax(0, 1fr); gap: 8px; align-items: center; padding: 8px 0; border-bottom: 1px solid var(--line); }
  .pd-rt { display: grid; gap: 2px; min-width: 0; }
  .pd-r1 { font-size: 14px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .pd-r2 { font-size: 12px; color: var(--text-2); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

  /* Empty booth: the two decks waiting either side, the invitation where the mixer would be. */
  .empty { flex: 1; display: grid; place-items: center; padding: 40px; }
  .booth { display: grid; grid-template-columns: minmax(160px, 280px) minmax(0, 400px) minmax(160px, 280px); gap: 48px; align-items: center; width: min(1200px, 100%); }
  .slot { display: grid; justify-items: center; gap: 16px; opacity: 0.7; }
  .empty-copy { display: grid; gap: 12px; justify-items: center; text-align: center; padding: 28px 24px; background: var(--panel); border: 1px solid var(--line); border-radius: var(--radius); }
  .empty-copy p { margin: 0; max-width: 44ch; line-height: 1.55; }
  @media (max-width: 640px) { .empty { padding: 16px; grid-template-columns: minmax(0, 1fr); } .empty-copy { flex-wrap: wrap; } }
  .row { display: flex; gap: 8px; margin-top: 8px; }
  @media (max-width: 1100px) { .booth { grid-template-columns: minmax(0, 420px); justify-content: center; } .slot { display: none; } }

  /* The board fits the window: the decks take what the waves and the lower row leave, and the
     platters scale with them. It scrolls only on a window too short for any deck (under 560px). */
  .board { flex: 1; min-height: 0; overflow-y: auto; overflow-x: hidden; }
  .stage { position: relative; height: 100%; min-height: 560px; display: flex; flex-direction: column; }

  /* Shared label roles: sentence case for the app's own panels, silkscreen for hardware. */

  /* Rhythm: the two zoomed waves, stacked like the top of every pro deck screen. */
  .rhythm { display: grid; gap: 4px; padding: 8px 12px 0; }
  .phase { font-size: 11px; color: var(--muted); white-space: nowrap; }
  /* Console bar: the set's transport, its map, beat phase and key wheel on one strip. */
  .top { flex: none; padding: 8px 12px 0; }
  .console { height: 48px; padding: 0 8px 0 6px; background: var(--panel); border: 1px solid var(--line); border-radius: var(--radius); }
  .rhythm-row { display: grid; grid-template-columns: 28px minmax(0, 1fr); align-items: center; gap: 8px; }
  .rhythm-row .tag.live { color: var(--accent); border-color: color-mix(in oklab, var(--accent) 45%, var(--line)); }
  .zoom, .over { background: var(--well); border-radius: var(--radius-sm); padding: 4px 8px; box-shadow: inset 0 0 0 1px var(--line); }

  .deck { position: relative; flex: 1 1 0; min-height: 0; display: grid; grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr); gap: 8px; padding: 8px 12px 0; }

  /* A deck: flat graphite, a hairline, and an on-air line across the top while it plays. */
  .side {
    position: relative; min-width: 0; min-height: 0;
    display: grid; grid-template-rows: auto minmax(0, 1fr) auto; gap: 8px; padding: 12px;
    background: var(--panel); border: 1px solid var(--line); border-radius: var(--radius);
  }
  .side::before { content: ""; position: absolute; left: 12px; right: 12px; top: -1px; height: 2px; border-radius: 0 0 2px 2px; background: var(--accent); opacity: 0; transition: opacity 200ms var(--ease-out); }
  .side.on::before { opacity: 1; }

  .dhead { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; gap: 12px; align-items: center; min-width: 0; }
  .tag { width: 28px; height: 28px; display: grid; place-items: center; border-radius: var(--radius-sm); border: 1px solid var(--line); background: var(--well); color: var(--muted); font-size: 13px; font-weight: 600; }
  .side.on .tag { color: var(--accent); border-color: color-mix(in oklab, var(--accent) 45%, var(--line)); }
  .meta { min-width: 0; }
  .title { font-size: 17px; font-weight: 600; letter-spacing: -0.02em; line-height: 1.15; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .sub { display: flex; align-items: center; font-size: 12px; color: var(--muted); margin-top: 4px; white-space: nowrap; overflow: hidden; min-width: 0; }
  .sub .state { color: var(--text-2); flex: none; }
  .sub .state.live { color: var(--accent); font-weight: 600; text-transform: uppercase; letter-spacing: 0.08em; font-size: 10px; }
  .artist { color: var(--text-2); overflow: hidden; text-overflow: ellipsis; min-width: 0; }
  .sect { flex: none; }
  .sep { flex: none; width: 3px; height: 3px; border-radius: 50%; background: var(--line-hi); margin: 0 8px; }

  /* The deck screen: one recessed display split into cells, like a CDJ readout. */
  .readout { display: flex; }
  .ro { display: grid; gap: 6px; padding: 8px 12px 7px; min-width: 70px; align-content: start; }
  .ro + .ro { box-shadow: -1px 0 0 var(--line); }
  .ro.wide { min-width: 84px; }
  .tempo { min-width: 84px; }
  .bpm-next { font-size: 10px; line-height: 12px; height: 12px; color: var(--text-2); white-space: nowrap; }
  .bpm-next.hide { visibility: hidden; }
  .kdot { display: inline-block; width: 6px; height: 6px; border-radius: 50%; margin-right: 6px; vertical-align: 2px; }
  .v { font-size: 20px; font-weight: 500; line-height: 1; letter-spacing: -0.03em; }
  .side.on .ro.wide .v { color: var(--accent); }

  .mid { position: relative; min-height: 0; container-type: size; display: grid; grid-template-columns: 64px 1fr 64px; align-items: center; justify-items: center; }
  /* Indicators: lamps for on or off, ten-segment gauges for levels, like a mixer's LEDs. */
  /* Fixed columns, so the record stays centred when the indicators hide on a short deck. */
  .stats { grid-column: 1; grid-row: 1; display: grid; gap: 12px; justify-self: start; align-content: center; }
  .mid > :global(.platter) { grid-column: 2; grid-row: 1; }
  .mid > .ctlcol { grid-column: 3; grid-row: 1; }
  .lamp { display: flex; align-items: center; gap: 8px; }
  .lamp i { width: 8px; height: 8px; border-radius: 2px; background: var(--well); box-shadow: inset 0 0 0 1px var(--line-hi); }
  .lamp.lit i { background: var(--accent); box-shadow: 0 0 0 2px color-mix(in oklab, var(--accent) 22%, transparent); }
  .lamp.lit .silk { color: var(--text); }
  .gauge { display: grid; gap: 6px; }
  .segs { display: flex; gap: 2px; }
  .segs i { width: 4px; height: 10px; border-radius: 1px; background: var(--well); box-shadow: inset 0 0 0 1px var(--line); }
  .segs i.on { background: color-mix(in oklab, var(--text) 70%, var(--panel)); box-shadow: none; }
  .segs i.on:nth-child(n + 9) { background: var(--accent); }
  .ctlcol { justify-self: end; align-self: stretch; display: grid; grid-template-rows: minmax(0, 1fr) auto; justify-items: center; align-items: center; gap: 8px; padding: 4px 0; }
  .pitch { display: grid; justify-items: center; gap: 6px; }
  .ptrack { --pt: clamp(14px, calc(50cqh - 54px), 130px); position: relative; width: 24px; height: calc(2 * var(--pt) + 20px); }
  .ptrack::before { content: ""; position: absolute; left: 10px; top: 0; bottom: 0; width: 4px; border-radius: 2px; background: var(--well); box-shadow: inset 0 0 0 1px var(--line); }
  .pzero { position: absolute; left: 0; right: 0; top: calc(var(--pt) + 10px); height: 1px; background: var(--line-hi); }
  .pcap {
    position: absolute; left: 0; top: calc(var(--pt) + 2px); width: 24px; height: 16px; border-radius: 3px;
    transform: translateY(calc(var(--pt) * var(--pv, 0))); transition: transform 120ms linear;
    background: linear-gradient(to bottom, var(--raise) 0 45%, var(--panel) 55%); border: 1px solid var(--line-hi); box-shadow: 0 2px 4px #0009;
  }
  .pcap::after { content: ""; position: absolute; left: 3px; right: 3px; top: calc(50% - 1px); height: 2px; background: var(--text); opacity: 0.85; }
  .pitch.active .pcap::after { background: var(--accent); opacity: 1; }
  .pv { font-size: 10px; color: var(--text-2); }
  /* Cue and play sit bottom left of the jog, where a CDJ has them, beside the track overview. */
  .foot { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: 10px; align-items: center; }
  .pbtns { display: flex; gap: 8px; }
  .cue { width: 44px; height: 44px; border-radius: 50%; border: 1px solid var(--line-hi); background: var(--raise); font: 500 10px/1 var(--mono); letter-spacing: 0.06em; text-transform: uppercase; color: var(--text-2); }
  .cue:hover:not(:disabled) { color: var(--text); border-color: var(--muted); }
  .dplay { width: 44px; height: 44px; border-radius: 50%; border: 1px solid var(--line-hi); background: radial-gradient(circle at 50% 35%, var(--raise), var(--panel)); color: var(--text-2); display: grid; place-items: center; transition: transform 90ms var(--ease-out), color 120ms var(--ease-out), border-color 120ms var(--ease-out); }
  .dplay:hover:not(:disabled) { color: var(--text); }
  .dplay.lit { color: var(--accent); border-color: color-mix(in oklab, var(--accent) 55%, var(--line)); }
  .dplay.press { transform: scale(0.92); }

  /* The mixer: a channel strip. EQ column, channel fader, meters, channel fader, EQ column,
     then the crossfader and the master row. Its size never changes; the decks take the rest. */
  .mixer {
    min-height: 0; display: grid; grid-template-rows: minmax(0, 1fr) auto auto; gap: 8px; padding: 12px;
    background: var(--panel); border: 1px solid var(--line); border-radius: var(--radius);
  }
  .strip { min-height: 0; max-height: 400px; display: flex; align-items: stretch; gap: 10px; }
  .eq { display: grid; align-content: space-around; gap: 4px; }
  /* The channel faders take the strip's full height: the cap travel is read from the container. */
  .chfader { width: 30px; container-type: size; display: grid; grid-template-rows: minmax(0, 1fr) auto; justify-items: center; gap: 4px; }
  .chfader :global(.fader) { --fh: clamp(96px, calc(100cqh - 16px), 280px); align-self: end; }
  .meters { display: flex; gap: 4px; align-self: end; padding: 0 2px; }
  .master { display: grid; grid-template-columns: 26px minmax(0, 1fr) 24px 26px; gap: 6px; align-items: center; }
  .mute { position: relative; width: 26px; height: 24px; border-radius: var(--radius-sm); border: 1px solid var(--line); background: var(--raise); color: var(--text-2); display: grid; place-items: center; cursor: pointer; }
  .mute:hover { color: var(--text); border-color: var(--line-hi); }
  .mute.on { color: var(--accent); border-color: color-mix(in oklab, var(--accent) 55%, var(--line)); }
  .dev select { position: absolute; inset: 0; opacity: 0; cursor: pointer; }
  .vol { width: 100%; }
  .vv { font-size: 11px; text-align: right; color: var(--text-2); }

  .lower { flex: none; display: grid; gap: 8px; padding: 8px 12px 12px; }
  .transport { display: grid; grid-template-columns: auto 150px minmax(0, 1fr) auto auto auto auto auto; gap: 12px; align-items: center; }
  .transport :global(details[open]) { position: relative; z-index: 5; }
  @media (max-width: 1520px) { .reset .bl:not(.show) { display: none; } .reset { padding: 0 9px; } }
  .tbtns { display: flex; align-items: center; gap: 8px; }
  .play { width: 36px; height: 36px; border-radius: 50%; border: none; background: var(--accent); color: var(--accent-ink); display: grid; place-items: center; transition: transform 90ms var(--ease-out); }
  .play.busy { outline: 1px solid color-mix(in oklab, var(--accent) 50%, transparent); outline-offset: 3px; }
  .play:active, .skip:active { transform: scale(0.96); }
  .skip { width: 28px; height: 28px; border-radius: 50%; border: 1px solid var(--line); background: var(--raise); color: var(--text-2); display: grid; place-items: center; transition: color 120ms var(--ease-out), border-color 120ms var(--ease-out); }
  .skip:hover { color: var(--text); border-color: var(--line-hi); }
  .clock { display: grid; gap: 2px; min-width: 0; }
  .big { font-size: 20px; font-weight: 500; letter-spacing: -0.02em; line-height: 1; }
  .clock .muted { font-size: 11px; }
  .wait { font-size: 11px; color: var(--accent); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; animation: blink 1.4s ease-in-out infinite; }
  @keyframes blink { 50% { opacity: 0.5; } }
  .reset { display: inline-flex; align-items: center; gap: 8px; height: 30px; padding: 0 12px; border-radius: var(--radius-sm); border: 1px solid var(--line); background: var(--raise); color: var(--text-2); font-size: 12px; white-space: nowrap; justify-content: center; transition: color 120ms var(--ease-out), border-color 120ms var(--ease-out); }
  .reset:hover:not(:disabled) { color: var(--text); border-color: var(--line-hi); }
  .reset:disabled { opacity: 0.5; cursor: default; }
  .reset.armed { border-color: var(--danger); color: var(--danger); }

  .info { height: clamp(158px, 19vh, 200px); display: grid; grid-template-columns: minmax(0, 1.25fr) minmax(0, 1.2fr) minmax(0, 1.05fr) minmax(0, 1fr) minmax(0, 0.9fr); gap: 8px; }
  .swap-panel { display: none; }
  .hl { display: contents; }
  /* Phones on their side: the board fits the height as on a small laptop; the AI's hands stay
     out of the way, there is no room for them next to the controls. */
  @media (max-height: 500px) { .hl { display: none; } }
  /* Phones held upright: one column you scroll. Transport, waveforms, deck A, deck B, the mixer,
     then the cards. Every part keeps its full controls, nothing is squeezed side by side. */
  @media (max-width: 640px) {
    .hl { display: none; }
    .stage { zoom: 1 !important; height: auto !important; min-height: 0; }
    .top, .rhythm { padding-left: 8px; padding-right: 8px; }
    .transport { display: flex; flex-wrap: wrap; gap: 8px 10px; height: auto; padding: 6px 8px; }
    .transport .clock { flex: 1 1 150px; min-width: 0; }
    .transport > :global(.keys) { margin-left: auto; }
    .transport > :global(.strip) { order: 9; flex: 1 1 100%; }
    .reset .bl { display: none; }
    .deck { flex: none; grid-template-columns: minmax(0, 1fr); padding: 8px 8px 0; }
    .deck > .side { height: 270px; }
    .deck > .mixer { order: 3; height: 330px; }
    .strip { justify-content: center; }
    .lower { padding: 8px 8px 16px; }
    .lower .info { height: auto; grid-template-columns: minmax(0, 1fr); }
    .lower .info > :global(*) { height: 230px; }
    .lower .info .away { display: block; }
    .swap-panel { display: none; }
    .info .pads :global(.head), .info .sounds :global(.head) { padding-right: 12px; }
  }
  /* Keep both keyboard handlers mounted when the pads share one column. */
  @media (max-width: 1520px) {
    .info { grid-template-columns: minmax(0, 1fr) minmax(0, 1.45fr) minmax(0, 1.1fr) minmax(0, 0.85fr); }
    .info .away { display: none; }
    .pads, .sounds { position: relative; }
    .info .pads :global(.head) { padding-right: 76px; }
    .info .sounds :global(.head) { padding-right: 54px; }
    .swap-panel {
      display: block; position: absolute; top: 5px; right: 7px; height: 22px;
      border: 1px solid var(--line-hi); border-radius: 4px; background: var(--raise);
      color: var(--text-2); padding: 0 7px; font-size: 11px;
    }
    .swap-panel:hover { color: var(--accent); }
  }
  /* Short decks: the side readouts give way before anything overlaps the record. */
  @container (max-height: 210px) { .stats div:nth-child(n + 3) { display: none; } }
  @container (max-height: 150px) { .stats { display: none; } .pv, .pitch .silk, .ctlcol > :global(.beats) { display: none; } .ctlcol { gap: 4px; } }
  .card { min-width: 0; min-height: 0; overflow: hidden; background: var(--panel); border: 1px solid var(--line); border-radius: var(--radius); padding: 0 12px 10px; }
  /* Every card opens with the same head strip: its name on the left, its tools on the right. */
  .card > .whyhead, .card .qhead, .card :global(.head) { height: 32px; margin: 0 -12px 8px; padding: 0 12px; border-bottom: 1px solid var(--line); display: flex; align-items: center; gap: 8px; }
  .ctitle, .card :global(.head .label) { font-size: 12px; font-weight: 600; letter-spacing: 0.02em; color: var(--text-2); white-space: nowrap; }
  .card p { margin: 0; font-size: 12px; color: var(--text-2); }

  /* Why this move: the move's name and clock, a progress line while it plays, the reasons, the vote. */
  .why { display: grid; grid-template-rows: auto auto auto 1fr auto; gap: 6px; align-content: start; }
  .card > .whyhead { margin-bottom: 4px; }
  .mname { font-size: 13px; font-weight: 600; color: var(--text); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .why.live .ctitle { color: var(--accent); }
  .cd { margin-left: auto; font-size: 12px; color: var(--text-2); }
  .mbar { height: 2px; border-radius: 1px; background: var(--well); overflow: hidden; }
  .mbar div { height: 100%; background: var(--accent); transform-origin: left; }
  .why p { display: -webkit-box; -webkit-line-clamp: 3; line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; line-height: 1.45; max-height: 4.35em; }
  .whyfoot { display: flex; align-items: center; gap: 8px; min-width: 0; min-height: 26px; }
  .bass-cue { font-size: 11px; color: var(--text-2); background: transparent; border: 0; padding: 0; }
  .bass-cue:hover, .bass-cue:focus-visible { color: var(--text); text-decoration: underline; }
  .rate { display: flex; align-items: center; gap: 4px; margin-left: auto; }
  .rq { font-size: 11px; color: var(--muted); margin-right: 4px; white-space: nowrap; }
  .thumb { flex: none; width: 26px; height: 26px; border-radius: var(--radius-sm); border: 1px solid var(--line); background: var(--raise); color: var(--text-2); display: grid; place-items: center; transition: color 120ms var(--ease-out), border-color 120ms var(--ease-out), transform 90ms var(--ease-out); }
  .thumb:hover { color: var(--text); border-color: var(--line-hi); }
  .thumb:active { transform: scale(0.94); }
  .thumb.on { color: var(--accent); border-color: color-mix(in oklab, var(--accent) 55%, var(--line)); }
  .note { display: flex; gap: 6px; min-width: 0; }
  .note input { flex: 1; width: 0; min-width: 0; height: 28px; padding: 0 8px; border-radius: var(--radius-sm); border: 1px solid var(--line); background: var(--well); color: var(--text); font-size: 12px; }
  .note input:focus { outline: none; border-color: var(--line-hi); }
  .note button { flex: none; height: 28px; padding: 0 10px; border-radius: var(--radius-sm); border: 1px solid var(--line-hi); background: var(--raise); font-size: 12px; }
  .note button:disabled { opacity: 0.4; }
  .noted { font-size: 10px; color: var(--muted); text-align: right; }
  .judge { display: flex; align-items: center; gap: 8px; min-width: 0; }
  .grade { width: 22px; height: 22px; flex: none; display: grid; place-items: center; border-radius: var(--radius-sm); font-size: 12px; font-weight: 600; border: 1px solid var(--line); color: var(--muted); }
  .grade.good { color: var(--accent); border-color: color-mix(in oklab, var(--accent) 55%, var(--line)); }
  .jt { min-width: 0; font-size: 11px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

  .card.queue { overflow-y: auto; min-height: 0; }
  .qhead { justify-content: space-between; position: sticky; top: -8px; background: var(--panel); z-index: 1; }
  .focus { height: 24px; max-width: 60%; padding: 0 6px; border-radius: var(--radius-sm); border: 1px solid var(--line); background: var(--raise); color: var(--text-2); font-size: 11px; transition: border-color 120ms var(--ease-out), color 120ms var(--ease-out); }
  .focus:hover:not(:disabled) { border-color: var(--line-hi); color: var(--text); }
  .focus.on { border-color: color-mix(in oklab, var(--accent) 55%, var(--line)); color: var(--text); }
  .focus:disabled { opacity: 0.5; }
  .qrow { display: grid; grid-template-columns: 20px minmax(0, 1fr) 28px 28px; gap: 8px; font-size: 12px; height: 24px; align-items: center; }
  .qrow .mono { font-size: 11px; text-align: right; }
  .move-choice { grid-column: 3 / 5; width: 100%; color: var(--accent); background: var(--raise); border: 0; border-radius: var(--radius-sm); font-size: 11px; height: 22px; }
  .move-choice:disabled { color: var(--text-2); }
  .qrow .mono:first-child { text-align: left; }
  .qt { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .qrow.waiting .qt { color: var(--muted); }

  /* Compact (most screens, 1080p included): a little less air. */
  .compact .side { padding: 10px 12px; }
  .compact .ctlcol { gap: 8px; }
  .compact .stats { gap: 8px; }
  /* Tight (laptops): the channel strip and readouts shrink, the decks keep their platters. */
  .tight .eq :global(svg) { width: 30px; height: 30px; }
  .tight .card { padding: 8px 12px; }
  .tight .title { font-size: 14px; }
  .tight .ro { padding: 4px 8px; }
  .tight .v { font-size: 13px; }
  .tight .ctlcol { gap: 6px; }
  .tight .stats { gap: 4px; font-size: 11px; }
  .tight .stats div { gap: 2px; }
  .tight .why p { -webkit-line-clamp: 2; line-clamp: 2; max-height: 2.9em; }
</style>
