<script lang="ts">
  // Height of the deck area: the layout tightens on shorter windows so it fits without scrolling.
  let boardH = $state(0);
  // Below this height even the tight layout would overlap, so the whole view scales down a little
  // instead (about 0.9 on a 1366x768 laptop); under 0.72 it scrolls rather than shrink text further.
  const FIT_H = 710;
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
  import Spectrum from "../ui/Spectrum.svelte";
  import SpeakerHighIcon from "phosphor-svelte/lib/SpeakerHighIcon";
  import SpeakerXIcon from "phosphor-svelte/lib/SpeakerXIcon";
  import ArrowsClockwiseIcon from "phosphor-svelte/lib/ArrowsClockwiseIcon";
  import { envAt } from "../board";

  let host = $state<HTMLElement>();
  const reduce = typeof matchMedia !== "undefined" && matchMedia("(prefers-reduced-motion: reduce)").matches;

  // While you drag a waveform or turn a record, the board previews that moment; release jumps.
  let scrubT = $state<number | null>(null);
  const T = $derived(scrubT ?? app.t);
  const board = $derived(boardAt(app.timeline, T));
  const handover = $derived(board.live ?? board.next);
  const phase = $derived(board.live && board.left.deck && board.right.deck
    ? beatOffset(board.left.deck, board.right.deck, T) : null);
  const tl = $derived(app.timeline);
  const nowDeck = $derived.by(() => {
    if (!tl) return null;
    let cur = tl.decks[0];
    for (const d of tl.decks) if (d.start <= T) cur = d;
    return cur;
  });
  const upNext = $derived(tl && nowDeck ? tl.decks.slice(nowDeck.index + 1, nowDeck.index + 4) : []);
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
  <div class="side" class:on={s.playing}>
    <header class="dhead">
      <span class="tag mono">{letter}</span>
      <div class="meta">
        <div class="title">{d ? d.title : "Empty"}</div>
        <div class="sub mono">
          {#if d}
            {#if s.playing}PLAYING{:else if T < d.start}CUED, IN {clock(d.start - T)}{:else}DONE{/if}
            <span class="sep">/</span>{section(s).toUpperCase()}
          {:else}WAITING FOR A SONG{/if}
        </div>
      </div>
      <div class="readout">
        <div class="ro tempo" title={d ? `Source ${d.bpm.toFixed(1)} BPM` : undefined}>
          <span class="k">{s.scratching ? "SCRATCH" : s.looping ? "LOOP BPM" : "BPM"}</span>
          <span class="v mono">{d && !s.scratching ? audibleBpm.toFixed(1) : "--.-"}</span>
          {#if app.playing && s.playing && !s.scratching && !s.looping && Math.abs(bpmChange) >= 0.3}
            <span class="bpm-next mono" title="Near-term tempo">
              {bpmChange > 0 ? "↑" : "↓"} {plannedBpm.toFixed(1)}
            </span>
          {/if}
        </div>
        <div class="ro" title={keyTip(d?.key)}><span class="k">KEY</span><span class="v mono">{#if d?.key}<i class="kdot" style:background={keyHue(d.key)}></i>{/if}{d?.key ?? "--"}</span></div>
        <div class="ro wide"><span class="k">REMAIN</span><span class="v mono">{d ? `-${clock(s.playing ? s.remaining : d.end - d.start)}` : "-:--"}</span></div>
      </div>
    </header>

    <div class="mid">
      <div class="stats mono">
        <div><span class="k">VOCAL</span><span class:lit={vocalNow(s)}>{vocalNow(s) ? "ON" : "OFF"}</span></div>
        <div><span class="k">ENERGY</span><span>{Math.round((bar(d, T)?.[2] ?? 0) * 100)}</span></div>
        <div><span class="k">BASS</span><span>{Math.round(s.values.low * 100)}</span></div>
        <div><span class="k">FX</span><span class:lit={s.looping || s.scratching}>{s.scratching ? "SCRATCH" : s.looping ? "LOOP" : "-"}</span></div>
      </div>
      <Platter {side} deck={d} t={T} onseek={seek} onscrub={scrub} gain={s.values.gain} playing={s.playing && app.playing} scratching={s.scratching} looping={s.looping} />
      <div class="ctlcol">
        <div class="pitch" class:active={app.aiMode && (side === "left" ? board.focus.left : board.focus.right) === "pitch"}>
          <span class="k">PITCH</span>
          <div class="ptrack" data-ctl={`${side}-pitch`}><i class="pzero"></i><b class="pcap" style:transform={`translateY(calc(var(--pt) * ${Math.max(-1, Math.min(1, -pct / 8))}))`}></b></div>
          <span class="mono pv">{pct >= 0 ? "+" : ""}{pct.toFixed(1)}%</span>
        </div>
        <Beats deck={d} t={T} on={s.playing && app.playing} />
        <div class="pbtns">
          <button class="cue mono" data-ctl={`${side}-cue`} disabled={!d} onclick={() => d && seek(d.start)} title="Jump to the start of this song">CUE</button>
          <button class="dplay" data-ctl={`${side}-play`} class:lit={s.playing && app.playing} class:press={s.pressing} disabled={!d} onclick={() => app.togglePause()} aria-label="Play or pause">
            {#if s.playing && app.playing}<PauseIcon size={16} weight="fill" />{:else}<PlayIcon size={16} weight="fill" />{/if}
          </button>
        </div>
      </div>
    </div>

    <div class="over"><Wave deck={d} t={T} mode="overview" height={44} onseek={seek} onscrub={scrub} /></div>
  </div>
{/snippet}

{#if !tl}
  <section class="empty">
    <div class="empty-card">
      <Platter still side="left" />
      <div class="empty-copy">
        <h1 class="h1">Nothing on the decks yet</h1>
        <p class="muted">Pick the songs for tonight in the library, or turn on AI mode and answer a few questions. MyDJ plans the order and every transition before the first beat.</p>
        <div class="row">
          <button class="btn primary" onclick={() => (app.setupOpen = true)}><SparkleIcon size={16} weight="bold" /> Start AI mode</button>
          <button class="btn" onclick={() => (app.view = "library")}><BooksIcon size={16} /> Open library</button>
        </div>
      </div>
    </div>
  </section>
{:else}
  <div class="board" bind:clientHeight={boardH}>
  <div class="stage" bind:this={host} class:compact={boardH > 0 && boardH < 1000} class:tight={boardH > 0 && boardH < 720}
       style:zoom={fit < 1 ? fit : null} style:height={fit < 1 ? `${boardH / fit}px` : null}>
  <section class="rhythm" aria-label="Aligned waveforms">
    <header>
      <span class="label">RHYTHM</span>
      {#if phase !== null}
        <span class="phase mono" title="Beat phase from the detected grids">
          {Math.abs(phase) < 0.02 ? "Beats aligned" : `B ${Math.round(Math.abs(phase) * 1000)} ms ${phase > 0 ? "late" : "early"}`}
        </span>
      {/if}
      <KeyWheel left={board.left.deck} right={board.right.deck} transition={handover} />
    </header>
    {#each [board.left, board.right] as s, i}
      {@const d = s.deck}
      {@const marks = d && handover && (handover.a === d.index || handover.b === d.index) ? handover : undefined}
      <div class="rhythm-row">
        <span class="tag mono" class:live={s.playing}>{i === 0 ? "A" : "B"}</span>
        <div class="zoom"><Wave deck={d} t={T} mode="zoom" span={22} height={boardH > 0 && boardH < 720 ? 72 : boardH > 0 && boardH < 1000 ? 84 : 100} bassSwap={marks?.bass_swap}
          mixIn={marks && d && d.index === marks.b ? Math.max(marks.start, d.start) : undefined}
          mixOut={marks && d && d.index === marks.a ? Math.min(marks.end, d.end) : undefined} onseek={seek} onscrub={scrub} /></div>
      </div>
    {/each}
  </section>
  <section class="deck">
    {@render deck(board.left, "left")}

    <div class="mixer">
      <div class="mtitle mono">MIXER</div>
      <div class="chans">
        {#each [board.left, board.right] as s, k}
          {@const side = k === 0 ? "left" : "right"}
          {@const focus = k === 0 ? board.focus.left : board.focus.right}
          <div class="chan">
            {#each CONTROLS.filter((c) => c !== "gain") as c}
              <Knob id={`${side}-${c}`} label={LABELS[c]} value={s.values[c]} active={app.aiMode && focus === c} />
            {/each}
          </div>
        {/each}
      </div>
      <div class="mstack">
      <div class="faders">
        <Fader id="left-gain" value={board.left.values.gain} active={app.aiMode && board.focus.left === "gain"} />
        <Meter value={lvlL} label="A" />
        <Meter value={Math.min(1, Math.max(lvlL, lvlR) * 0.92 + Math.min(lvlL, lvlR) * 0.3)} label="M" />
        <Meter value={lvlR} label="B" />
        <Fader id="right-gain" value={board.right.values.gain} active={app.aiMode && board.focus.right === "gain"} />
      </div>
      <Crossfader value={board.crossfade} active={!!board.live} />
      <div class="master">
        <div class="mrow">
          <button class="mute" class:on={muted} onclick={toggleMute} aria-pressed={muted} aria-label={muted ? "Unmute" : "Mute"} title={muted ? "Unmute" : "Mute the output"}>
            {#if muted}<SpeakerXIcon size={14} weight="bold" />{:else}<SpeakerHighIcon size={14} weight="bold" />{/if}
          </button>
          <input class="vol" type="range" min="0" max="1" step="0.01" value={app.settings.volume} aria-label="Master volume"
            title="Master volume (Up and Down keys)" oninput={(e) => vol(+(e.currentTarget as HTMLInputElement).value)} />
          <span class="mono vv">{Math.round(app.settings.volume * 100)}</span>
        </div>
        <div class="mrow">
          <span class="k">OUT</span>
          <select class="dev" value={app.settings.device ?? ""} aria-label="Output device" title="Where the mix plays"
            onchange={(e) => app.setDevice((e.currentTarget as HTMLSelectElement).value || null)}>
            <option value="">System default</option>
            {#each app.devices as dv}<option value={dv.id}>{dv.name}</option>{/each}
          </select>
          <button class="mute" onclick={refreshDevices} aria-label="Look for output devices again" title="Look for output devices again"><ArrowsClockwiseIcon size={13} /></button>
        </div>
      </div>
      </div>
      <div class="move" class:live={!!board.live}>
        {#if board.live}
          <div class="label">NOW MIXING</div>
          <div class="mname">{MOVE_NAMES[board.live.move] ?? board.live.move}</div>
          <div class="mbar"><div style:transform={`scaleX(${Math.min(1, Math.max(0, (T - board.live.start) / Math.max(0.1, board.live.end - board.live.start)))})`}></div></div>
        {:else if board.next}
          <div class="label">NEXT MOVE</div>
          <div class="mname">{MOVE_NAMES[board.next.move] ?? board.next.move}</div>
          <div class="mono cd">{clock(board.next.start - T)}</div>
        {:else}
          <div class="label">LAST SONG</div>
          <div class="mname">Riding it out</div>
        {/if}
        {#if rateable}
          {@const mine = votes[voteKey(rateable.x)]}
          <div class="rate">
            <span class="rq">{rateErr || (mine ? "Noted, thanks" : `Rate the ${(MOVE_NAMES[rateable.x.move] ?? rateable.x.move).toLowerCase()}`)}</span>
            {#if DEV}
              <button class="thumb" class:on={mine === 2} onclick={() => rate(2)} aria-pressed={mine === 2} aria-label="Super like this transition" title="Super like: loved this one"><StarIcon size={15} weight={mine === 2 ? "fill" : "regular"} /></button>
            {/if}
            <button class="thumb" class:on={mine === 1} onclick={() => rate(1)} aria-pressed={mine === 1} aria-label="Thumbs up on this transition" title="Good mix: do more like this"><ThumbsUpIcon size={15} weight={mine === 1 ? "fill" : "regular"} /></button>
            <button class="thumb" class:on={mine === -1} onclick={() => rate(-1)} aria-pressed={mine === -1} aria-label="Thumbs down on this transition" title="Bad mix: do less like this"><ThumbsDownIcon size={15} weight={mine === -1 ? "fill" : "regular"} /></button>
            {#if DEV}
              <button class="thumb" class:on={commenting || commented[voteKey(rateable.x)]} onclick={() => { commenting = !commenting; commentFor = commenting && rateable ? { i: rateable.i, key: voteKey(rateable.x) } : null; }} aria-pressed={commenting} aria-label="Comment on this transition" title="Leave a comment"><ChatTextIcon size={15} weight={commented[voteKey(rateable.x)] ? "fill" : "regular"} /></button>
            {/if}
          </div>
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
    </div>

    {@render deck(board.right, "right")}

  </section>

  <section class="lower">
    <div class="transport">
      <div class="tbtns">
      <button class="skip" onclick={() => skip(-1)} aria-label="Back to the start of this song" title="Back (Shift+Left)"><SkipBackIcon size={18} weight="fill" /></button>
      <button class="play" class:busy={waiting} onclick={() => app.togglePause()} aria-label={app.playing ? "Pause" : "Play"}>
        {#if app.playing}<PauseIcon size={22} weight="fill" />{:else}<PlayIcon size={22} weight="fill" />{/if}
      </button>
      <button class="skip" onclick={() => skip(1)} aria-label="Skip to the next mix" title="Next mix (Shift+Right)"><SkipForwardIcon size={18} weight="fill" /></button>
      </div>
      <div class="clock">
        <span class="mono big">{clock(T)}</span>
        {#if waiting}
          <span class="mono wait">GETTING {(app.rendering ?? nowDeck?.title ?? "THE SONG").toUpperCase()} READY</span>
        {:else}
          <span class="mono muted">of {clock(tl.duration)}, song {(nowDeck?.index ?? 0) + 1} of {tl.decks.length}</span>
        {/if}
      </div>
      <SetStrip {tl} t={T} ready={app.ready} onseek={seek} />
      <button class="reset save" onclick={saveSet} title="Save every song on the decks, requests included, as a playlist in play order">
        <FloppyDiskIcon size={16} weight="bold" />Save as playlist
      </button>
      <button class="reset save" disabled={!!app.deckJob}
        onclick={() => app.exportDeck(`Set ${new Date().toLocaleDateString("en-US", { month: "short", day: "numeric" })}`, [...new Set(tl.decks.map((d) => d.path))])}
        title="Write every song on the decks, with everything MyDJ learned about them, to one file you can import on another PC">
        <ExportIcon size={16} weight="bold" />{app.deckJob?.stage === "export" ? `Exporting ${Math.min(app.deckJob.i + 1, app.deckJob.n)} of ${app.deckJob.n}...` : "Export deck"}
      </button>
      <button class="reset" class:armed onclick={reset} title="Stop and take every song off the decks">
        <EjectIcon size={16} weight="bold" />{armed ? "Press again to clear" : "Reset decks"}
      </button>
    </div>

    <div class="info">
      <div class="card why">
        <div class="label">WHY THIS MOVE</div>
        {#if handover}
          <div>
            <p>{handover.why.slice(0, 3).map((w) => w.charAt(0).toUpperCase() + w.slice(1).replace(/\.$/, "")).join(". ")}{handover.why.length ? "." : ""}</p>
            {#if handover.bass_swap !== undefined}
              <button class="bass-cue mono" onclick={() => seek(handover.bass_swap!)}
                title="Seek to the marker where the outgoing lows cut and the incoming lows open">
                Bass swap at {clock(handover.bass_swap)}
              </button>
            {/if}
          </div>
        {:else}
          <p class="muted">No more transitions in this set.</p>
        {/if}
        {#if !app.lite && !(boardH > 0 && boardH < 720)}<div class="specwrap"><Spectrum height={40} /></div>{/if}
      </div>
      <div class="card"><FxPad {beat} /></div>
      <div class="card"><Launchpad {beat} deck={fxDeck} ai={aiPad} /></div>
      <div class="card"><Soundboard {beat} deck={fxDeck} /></div>
      <div class="card queue">
        <div class="qhead">
          <div class="label">UP NEXT</div>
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
          <div class="qrow" title={[d.genre, d.vibe].filter(Boolean).join(", ")}><span class="mono muted">{String(i + 1).padStart(2, "0")}</span><span class="qt">{d.title}</span><span class="mono muted">{d.bpm.toFixed(0)}</span><span class="mono muted">{d.key ?? ""}</span></div>
        {:else}
          <p class="muted">That is the last song. Add a request from the library.</p>
        {/each}
      </div>
    </div>
  </section>
  {#if app.aiMode && !app.lite}<Hands {board} {host} {reduce} t={T} />{/if}
  </div>
  </div>
{/if}

<style>
  .empty { flex: 1; display: grid; place-items: center; padding: 40px; }
  .empty-card { display: grid; grid-template-columns: 320px minmax(0, 420px); gap: 48px; align-items: center; }
  .empty-copy { display: grid; gap: 14px; }
  .empty-copy p { margin: 0; max-width: 52ch; }
  .row { display: flex; gap: 10px; margin-top: 6px; }

  /* The board fits the window: the decks take what the waves and the lower row leave, and the
     platters scale with them. It scrolls only on a window too short for any deck (under 560px). */
  .board { flex: 1; min-height: 0; overflow-y: auto; overflow-x: hidden; }
  .stage { position: relative; height: 100%; min-height: 560px; display: flex; flex-direction: column; }
  .master { width: 100%; display: grid; gap: 6px; padding: 8px; border-radius: var(--radius-sm); background: var(--well); box-shadow: inset 0 0 0 1px var(--line); }
  .mrow { display: grid; grid-template-columns: 26px 1fr 26px; gap: 6px; align-items: center; }
  .mute { width: 26px; height: 24px; border-radius: var(--radius-sm); border: 1px solid var(--line); background: var(--panel); color: var(--muted); display: grid; place-items: center; }
  .mute:hover { color: var(--text); border-color: var(--muted); }
  .mute.on { color: var(--accent); border-color: var(--accent); }
  .vol { width: 100%; accent-color: var(--accent); }
  .vv { font-size: 11px; text-align: right; color: color-mix(in oklab, var(--text) 80%, var(--panel)); }
  .dev { width: 100%; min-width: 0; height: 24px; font-size: 11px; border-radius: var(--radius-sm); border: 1px solid var(--line); background: var(--panel); padding: 0 4px; }
  .deck { position: relative; flex: 1 1 0; min-height: 0; display: grid; grid-template-columns: 1fr auto 1fr; gap: 12px; padding: 12px 12px 0; }
  .rhythm { display: grid; gap: 4px; padding: 10px 12px 0; }
  .rhythm header { display: flex; justify-content: space-between; align-items: center; padding: 0 6px 3px 2px; }
  .phase { font-size: 10px; color: var(--muted); margin-left: auto; margin-right: 14px; }
  .rhythm-row { display: grid; grid-template-columns: auto minmax(0, 1fr); align-items: center; gap: 8px; }
  .rhythm-row .tag.live { color: var(--accent); border-color: var(--accent); }

  .side {
    position: relative; min-width: 0; min-height: 0;
    display: grid; grid-template-rows: auto 1fr auto; gap: 10px; padding: 14px;
    background:
      radial-gradient(circle, color-mix(in oklab, var(--text) 7%, transparent) 1px, transparent 1.5px) 0 0 / 16px 16px,
      var(--panel);
    border: 1px solid var(--line); border-radius: var(--radius);
  }
  .side::before, .side::after { content: ""; position: absolute; width: 10px; height: 10px; border-color: var(--muted); border-style: solid; opacity: 0.5; }
  .side::before { top: 6px; left: 6px; border-width: 1px 0 0 1px; }
  .side::after { bottom: 6px; right: 6px; border-width: 0 1px 1px 0; }
  .side.on::before, .side.on::after { border-color: var(--accent); opacity: 1; }

  .dhead { display: grid; grid-template-columns: auto 1fr auto; gap: 12px; align-items: center; min-width: 0; }
  .tag { width: 30px; height: 30px; display: grid; place-items: center; border-radius: var(--radius-sm); border: 1px solid var(--line); color: var(--muted); font-size: 13px; font-weight: 600; }
  .side.on .tag { background: var(--accent); color: var(--accent-ink); border-color: transparent; }
  .meta { min-width: 0; }
  .title { font-size: 17px; font-weight: 600; letter-spacing: -0.015em; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .sub { font-size: 10px; letter-spacing: 0.08em; color: var(--muted); margin-top: 2px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .sep { opacity: 0.5; margin: 0 6px; }
  .readout { display: flex; gap: 6px; }
  .ro { display: grid; gap: 1px; padding: 5px 9px; border-radius: var(--radius-sm); background: var(--well); box-shadow: inset 0 0 0 1px var(--line); min-width: 58px; }
  .ro.wide { min-width: 70px; }
  .tempo { min-width: 68px; align-content: start; }
  .bpm-next { font-size: 9px; color: var(--accent); white-space: nowrap; }
  .kdot { display: inline-block; width: 7px; height: 7px; border-radius: 50%; margin-right: 5px; vertical-align: 1px; }
  .k { font: 500 9px/1 var(--mono); letter-spacing: 0.1em; color: var(--muted); }
  .v { font-size: 15px; font-weight: 500; }
  .side.on .ro.wide .v { color: var(--accent); }

  .zoom, .over { background: var(--well); border-radius: var(--radius-sm); padding: 6px 8px 4px; box-shadow: inset 0 0 0 1px var(--line); }
  .over { padding: 4px 8px; }

  .mid { position: relative; min-height: 0; container-type: size; display: grid; grid-template-columns: 84px 1fr 70px; align-items: center; justify-items: center; }
  .stats { display: grid; gap: 12px; justify-self: start; font-size: 12px; }
  .stats div { display: grid; gap: 3px; }
  .stats span:not(.k) { color: color-mix(in oklab, var(--text) 80%, var(--panel)); }
  .stats .lit { color: var(--accent); }
  .ctlcol { justify-self: end; display: grid; justify-items: center; gap: 14px; }
  .pitch { display: grid; justify-items: center; gap: 6px; }
  .ptrack { --pt: 46px; position: relative; width: 22px; height: calc(2 * var(--pt) + 18px); }
  .ptrack::before { content: ""; position: absolute; left: 9px; top: 0; bottom: 0; width: 4px; border-radius: 2px; background: var(--well); box-shadow: inset 0 0 0 1px var(--line); }
  .pzero { position: absolute; left: 0; right: 0; top: calc(var(--pt) + 8px); height: 1px; background: var(--muted); opacity: 0.6; }
  .pcap { position: absolute; left: 0; top: calc(var(--pt) + 3px); width: 22px; height: 12px; border-radius: 3px; background: var(--panel); border: 1px solid color-mix(in oklab, var(--text) 25%, var(--line)); transition: transform 120ms linear; }
  .pitch.active .pcap { border-color: var(--accent); }
  .pv { font-size: 10px; color: color-mix(in oklab, var(--text) 80%, var(--panel)); }
  .pbtns { display: grid; gap: 8px; justify-items: center; }
  .cue { width: 44px; height: 26px; border-radius: var(--radius-sm); border: 1px solid var(--line); background: var(--well); font-size: 10px; letter-spacing: 0.1em; color: var(--muted); }
  .cue:hover:not(:disabled) { color: var(--text); border-color: var(--muted); }
  .dplay { width: 44px; height: 44px; border-radius: 50%; border: 1px solid var(--line); background: var(--well); color: var(--muted); display: grid; place-items: center; transition: transform 90ms var(--ease-out), background 120ms var(--ease-out); }
  .dplay.lit { background: var(--accent); color: var(--accent-ink); border-color: transparent; }
  .dplay.press { transform: scale(0.9); box-shadow: 0 0 0 6px color-mix(in oklab, var(--accent) 25%, transparent); }

  .mixer {
    width: 244px; padding: 12px 14px; display: grid; grid-template-columns: minmax(0, 1fr); justify-items: center; grid-template-rows: auto auto auto auto auto 1fr; gap: 9px; align-items: start;
    background: var(--panel); border: 1px solid var(--line); border-radius: var(--radius);
  }
  .mtitle { font-size: 10px; letter-spacing: 0.2em; color: var(--muted); }
  .chans { display: grid; grid-template-columns: 1fr 1fr; gap: 10px 34px; }
  .chan { display: grid; justify-items: center; gap: 6px; }
  .faders { display: flex; gap: 10px; align-items: end; }
  .move { align-self: end; }
  .move { width: 100%; min-width: 0; text-align: center; display: grid; gap: 4px; padding: 10px; border-radius: var(--radius-sm); background: var(--well); box-shadow: inset 0 0 0 1px var(--line); }
  .move.live { box-shadow: inset 0 0 0 1px var(--accent); }
  .mname { font-size: 15px; font-weight: 600; }
  .cd { font-size: 13px; color: var(--accent); }
  .mbar { height: 3px; border-radius: 2px; background: var(--panel); overflow: hidden; margin-top: 4px; }
  .mbar div { height: 100%; background: var(--accent); transform-origin: left; }
  .rate { display: flex; align-items: center; gap: 4px; min-width: 0; margin-top: 6px; padding-top: 8px; border-top: 1px solid var(--line); }
  .rq { flex: 1; text-align: left; font-size: 11px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .thumb { flex: none; width: 28px; height: 28px; border-radius: var(--radius-sm); border: 1px solid var(--line); background: var(--panel); color: var(--muted); display: grid; place-items: center; transition: color 120ms var(--ease-out), border-color 120ms var(--ease-out), transform 90ms var(--ease-out); }
  .thumb:hover { color: var(--text); border-color: var(--muted); }
  .thumb:active { transform: scale(0.94); }
  .thumb.on { color: var(--accent); border-color: var(--accent); }
  .note { display: flex; gap: 6px; margin-top: 6px; min-width: 0; }
  .note input { flex: 1; width: 0; min-width: 0; height: 28px; padding: 0 8px; border-radius: var(--radius-sm); border: 1px solid var(--line); background: var(--panel); color: var(--text); font-size: 12px; }
  .note input:focus { outline: none; border-color: var(--accent); }
  .note button { flex: none; height: 28px; padding: 0 10px; border-radius: var(--radius-sm); border: 1px solid var(--accent); background: transparent; color: var(--accent); font-size: 12px; }
  .note button:disabled { opacity: 0.4; border-color: var(--line); color: var(--muted); }
  .noted { margin-top: 4px; font-size: 10px; color: var(--muted); text-align: right; }
  .label { font: 500 10px/1.2 var(--mono); letter-spacing: 0.1em; color: var(--muted); }
  .judge { display: flex; align-items: center; gap: 8px; text-align: left; min-width: 0; }
  .grade { width: 22px; height: 22px; flex: none; display: grid; place-items: center; border-radius: 4px; font-size: 12px; font-weight: 600; border: 1px solid var(--line); color: var(--muted); }
  .grade.good { color: var(--accent); border-color: var(--accent); }
  .jt { min-width: 0; font-size: 11px; color: var(--muted); display: -webkit-box; -webkit-line-clamp: 2; line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }

  /* Compact (most screens, 1080p included): the mixer lies across instead of standing up, its
     knobs in one row per channel, so the decks and their platters take the height. */
  .compact .rhythm { padding-top: 6px; }
  .compact .deck { padding-top: 8px; gap: 10px; }
  .compact .side { padding: 10px 12px; gap: 8px; }
  .compact .mixer { width: auto; padding: 10px 12px; grid-template-columns: auto auto minmax(180px, 220px); grid-template-rows: auto 1fr; column-gap: 16px; row-gap: 6px; align-items: center; align-self: start; }
  .compact .mtitle { grid-column: 1 / -1; }
  .compact .chans { grid-template-columns: auto; grid-template-rows: auto auto; gap: 8px; }
  .compact .chan { grid-auto-flow: column; gap: 4px 10px; }
  .mstack { display: contents; }
  .compact .mstack { display: grid; gap: 8px; justify-items: center; width: 200px; }
  .compact .move { align-self: stretch; align-content: center; }
  .compact .lower { padding-top: 8px; gap: 8px; }
  .compact .ptrack { --pt: 34px; }
  .compact .ctlcol { gap: 10px; }
  .compact .stats { gap: 9px; }
  /* Tight (laptops): smaller cards and readouts. */
  .tight .card { min-height: 0; padding: 8px 12px; }
  .tight .title { font-size: 15px; }
  .tight .ro { padding: 3px 7px; }
  .tight .v { font-size: 13px; }
  .tight .play { width: 44px; height: 44px; }
  .tight .lower { padding-bottom: 8px; }
  .tight .ptrack { --pt: 22px; }
  .tight .ctlcol { gap: 6px; }
  .tight .pbtns { gap: 5px; }
  .tight .dplay { width: 36px; height: 36px; }
  .tight .stats { gap: 5px; font-size: 11px; }
  .tight .stats div { gap: 1px; }

  .lower { flex: none; display: grid; gap: 10px; padding: 10px 12px 12px; }
  .transport { display: grid; grid-template-columns: auto 180px 1fr auto auto auto; gap: 14px; align-items: center; }
  .reset.save { min-width: 0; }
  .reset { display: inline-flex; align-items: center; gap: 8px; height: 38px; padding: 0 14px; border-radius: var(--radius-sm); border: 1px solid var(--line); background: var(--panel); font-size: 12px; white-space: nowrap; min-width: 168px; justify-content: center; }
  .reset:hover { border-color: var(--muted); }
  .reset.armed { border-color: var(--accent); color: var(--accent); }
  .play { width: 52px; height: 52px; border-radius: 50%; border: none; background: var(--accent); color: var(--accent-ink); display: grid; place-items: center; box-shadow: 0 0 0 4px color-mix(in oklab, var(--accent) 18%, transparent); }
  .play.busy { box-shadow: 0 0 0 4px color-mix(in oklab, var(--accent) 18%, transparent), 0 0 0 9px color-mix(in oklab, var(--accent) 8%, transparent); }
  .play:active, .skip:active { transform: scale(0.96); }
  .tbtns { display: flex; align-items: center; gap: 8px; }
  .skip { width: 38px; height: 38px; border-radius: 50%; border: 1px solid var(--line); background: var(--panel); color: var(--text); display: grid; place-items: center; }
  .skip:hover { border-color: var(--accent); color: var(--accent); }
  .clock { display: grid; gap: 2px; }
  .big { font-size: 26px; font-weight: 500; letter-spacing: -0.03em; line-height: 1; }
  .clock .muted { font-size: 11px; }
  .wait { font-size: 10px; letter-spacing: 0.08em; color: var(--accent); max-width: 180px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; animation: blink 1.4s ease-in-out infinite; }
  @keyframes blink { 50% { opacity: 0.45; } }
  .info { display: grid; grid-template-columns: 1fr 1.25fr 1.05fr 1fr 0.9fr; gap: 12px; }
  .card { background: var(--panel); border: 1px solid var(--line); border-radius: var(--radius); padding: 10px 14px; min-height: 84px; }
  .card p { margin: 6px 0 0; font-size: 13px; }
  .why { display: grid; grid-template-rows: auto 1fr auto; }
  .why p { display: -webkit-box; -webkit-line-clamp: 3; line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }
  .bass-cue { color: var(--accent); background: transparent; border: 0; padding: 5px 0; cursor: pointer; }
  .bass-cue:hover, .bass-cue:focus-visible { text-decoration: underline; }
  .specwrap { margin-top: 8px; }
  .qhead { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 4px; }
  .focus { height: 26px; max-width: 60%; padding: 0 6px; border-radius: var(--radius-sm); border: 1px solid var(--line); background: var(--well); color: var(--muted); font-size: 11px; transition: border-color 120ms var(--ease-out), color 120ms var(--ease-out); }
  .focus:hover:not(:disabled) { border-color: var(--muted); color: var(--text); }
  .focus.on { border-color: var(--accent); color: var(--accent); }
  .focus:disabled { opacity: 0.5; }
  .qrow { display: grid; grid-template-columns: 22px 1fr 32px 32px; gap: 10px; font-size: 13px; padding: 3px 0; }
  .qt { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
</style>
