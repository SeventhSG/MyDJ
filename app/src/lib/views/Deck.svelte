<script lang="ts">
  import { app } from "../state.svelte";
  import { boardAt, clock, CONTROLS, MOVE_NAMES, type Side } from "../board";
  import { engine, type DeckPlan } from "../engine";
  import Knob from "../ui/Knob.svelte";
  import Fader from "../ui/Fader.svelte";
  import Crossfader from "../ui/Crossfader.svelte";
  import Platter from "../ui/Platter.svelte";
  import Hands from "../ui/Hands.svelte";
  import Wave from "../ui/Wave.svelte";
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
  import ThumbsUpIcon from "phosphor-svelte/lib/ThumbsUpIcon";
  import ThumbsDownIcon from "phosphor-svelte/lib/ThumbsDownIcon";
  import FxPad from "../ui/FxPad.svelte";

  let host = $state<HTMLElement>();
  const reduce = typeof matchMedia !== "undefined" && matchMedia("(prefers-reduced-motion: reduce)").matches;

  // While you drag a waveform or turn a record, the board previews that moment; release jumps.
  let scrubT = $state<number | null>(null);
  const T = $derived(scrubT ?? app.t);
  const board = $derived(boardAt(app.timeline, T));
  const tl = $derived(app.timeline);
  const nowDeck = $derived.by(() => {
    if (!tl) return null;
    let cur = tl.decks[0];
    for (const d of tl.decks) if (d.start <= T) cur = d;
    return cur;
  });
  const upNext = $derived(tl && nowDeck ? tl.decks.slice(nowDeck.index + 1, nowDeck.index + 4) : []);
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
  let votes = $state<Record<string, 1 | -1>>({});
  let rateErr = $state("");
  function saveSet() {
    const p = app.saveSet();
    if (p) app.toast(`Saved "${p.name}" with ${p.songs.length} songs. Rename it in the library.`);
  }

  async function rate(v: 1 | -1) {
    if (!rateable) return;
    const key = voteKey(rateable.x);
    const prev = votes[key];
    const next = prev === v ? 0 : v;                 // pressing the same thumb again takes it back
    if (next === 0) delete votes[key]; else votes[key] = next;
    rateErr = "";
    try {
      await engine.rate(rateable.i, next);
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

  // The beat of the song that leads right now, at the speed it plays: FX follow it.
  const beat = $derived.by(() => {
    const l = board.left, r = board.right;
    const s = l.playing && (!r.playing || l.values.gain >= r.values.gain) ? l : r.playing ? r : l;
    return s.deck ? 60 / (s.deck.bpm * (s.rate || 1)) : 0.5;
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
    if (!tl) return;
    if (dir > 0) {
      const x = tl.transitions.find((x) => x.start > T + 1);
      if (x) seek(x.start - 2);
      return;
    }
    const d = nowDeck;
    if (!d) return;
    if (T - d.start > 6 || d.index === 0) seek(d.start);
    else seek(tl.decks[d.index - 1].start);
  }

  function onKey(e: KeyboardEvent) {
    const tag = (e.target as HTMLElement)?.tagName;
    if (!tl || tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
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
        <div class="ro"><span class="k">BPM</span><span class="v mono">{d ? d.bpm.toFixed(1) : "--.-"}</span></div>
        <div class="ro"><span class="k">KEY</span><span class="v mono">{d?.key ?? "--"}</span></div>
        <div class="ro wide"><span class="k">REMAIN</span><span class="v mono">{d ? `-${clock(s.playing ? s.remaining : d.end - d.start)}` : "-:--"}</span></div>
      </div>
    </header>

    <div class="zoom"><Wave deck={d} t={T} mode="zoom" span={22} height={92} onseek={seek} onscrub={scrub} /></div>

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
          <div class="ptrack" data-ctl={`${side}-pitch`}><i class="pzero"></i><b class="pcap" style:transform={`translateY(${Math.max(-46, Math.min(46, -pct / 8 * 46))}px)`}></b></div>
          <span class="mono pv">{pct >= 0 ? "+" : ""}{pct.toFixed(1)}%</span>
        </div>
        <Beats phase0={d?.phase0 ?? 0} barS={d?.bar_s ?? 2} t={T} on={s.playing && app.playing} />
        <div class="pbtns">
          <button class="cue mono" data-ctl={`${side}-cue`} disabled={!d} onclick={() => d && seek(d.start)} title="Jump to the start of this song">CUE</button>
          <button class="dplay" data-ctl={`${side}-play`} class:lit={s.playing && app.playing} class:press={s.pressing} disabled={!d} onclick={() => app.togglePause()} aria-label="Play or pause">
            {#if s.playing && app.playing}<PauseIcon size={16} weight="fill" />{:else}<PlayIcon size={16} weight="fill" />{/if}
          </button>
        </div>
      </div>
    </div>

    <div class="over"><Wave deck={d} t={T} mode="overview" height={34} onseek={seek} onscrub={scrub} /></div>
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
  <section class="deck" bind:this={host}>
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
      <div class="faders">
        <Fader id="left-gain" value={board.left.values.gain} active={app.aiMode && board.focus.left === "gain"} />
        <Meter value={lvlL} label="A" />
        <Meter value={Math.min(1, Math.max(lvlL, lvlR) * 0.92 + Math.min(lvlL, lvlR) * 0.3)} label="M" />
        <Meter value={lvlR} label="B" />
        <Fader id="right-gain" value={board.right.values.gain} active={app.aiMode && board.focus.right === "gain"} />
      </div>
      <Crossfader value={board.crossfade} active={!!board.live} />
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
            <button class="thumb" class:on={mine === 1} onclick={() => rate(1)} aria-pressed={mine === 1} aria-label="Thumbs up on this transition" title="Good mix: do more like this"><ThumbsUpIcon size={15} weight={mine === 1 ? "fill" : "regular"} /></button>
            <button class="thumb" class:on={mine === -1} onclick={() => rate(-1)} aria-pressed={mine === -1} aria-label="Thumbs down on this transition" title="Bad mix: do less like this"><ThumbsDownIcon size={15} weight={mine === -1 ? "fill" : "regular"} /></button>
          </div>
        {/if}
      </div>
    </div>

    {@render deck(board.right, "right")}

    {#if app.aiMode}<Hands {board} {host} {reduce} />{/if}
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
      <button class="reset" class:armed onclick={reset} title="Stop and take every song off the decks">
        <EjectIcon size={16} weight="bold" />{armed ? "Press again to clear" : "Reset decks"}
      </button>
    </div>

    <div class="info">
      <div class="card why">
        <div class="label">WHY THIS MOVE</div>
        {#if board.live ?? board.next}
          {@const x = (board.live ?? board.next)!}
          <p>{x.why.slice(0, 3).join(". ")}{x.why.length ? "." : ""}</p>
        {:else}
          <p class="muted">No more transitions in this set.</p>
        {/if}
      </div>
      <div class="card"><FxPad {beat} /></div>
      <div class="card queue">
        <div class="label">UP NEXT</div>
        {#each upNext as d, i}
          <div class="qrow"><span class="mono muted">{String(i + 1).padStart(2, "0")}</span><span class="qt">{d.title}</span><span class="mono muted">{d.bpm.toFixed(0)}</span><span class="mono muted">{d.key ?? ""}</span></div>
        {:else}
          <p class="muted">That is the last song. Add a request from the library.</p>
        {/each}
      </div>
    </div>
  </section>
{/if}

<style>
  .empty { flex: 1; display: grid; place-items: center; padding: 40px; }
  .empty-card { display: grid; grid-template-columns: 320px minmax(0, 420px); gap: 48px; align-items: center; }
  .empty-copy { display: grid; gap: 14px; }
  .empty-copy p { margin: 0; max-width: 52ch; }
  .row { display: flex; gap: 10px; margin-top: 6px; }

  .deck { position: relative; flex: 1; min-height: 0; display: grid; grid-template-columns: 1fr auto 1fr; gap: 12px; padding: 12px 12px 0; }

  .side {
    position: relative; min-width: 0; min-height: 0;
    display: grid; grid-template-rows: auto auto 1fr auto; gap: 10px; padding: 14px;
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
  .sub { font-size: 10px; letter-spacing: 0.08em; color: var(--muted); margin-top: 2px; }
  .sep { opacity: 0.5; margin: 0 6px; }
  .readout { display: flex; gap: 6px; }
  .ro { display: grid; gap: 1px; padding: 5px 9px; border-radius: var(--radius-sm); background: var(--well); box-shadow: inset 0 0 0 1px var(--line); min-width: 58px; }
  .ro.wide { min-width: 70px; }
  .k { font: 500 9px/1 var(--mono); letter-spacing: 0.1em; color: var(--muted); }
  .v { font-size: 15px; font-weight: 500; }
  .side.on .ro.wide .v { color: var(--accent); }

  .zoom, .over { background: var(--well); border-radius: var(--radius-sm); padding: 6px 8px 4px; box-shadow: inset 0 0 0 1px var(--line); }
  .over { padding: 4px 8px; }

  .mid { position: relative; min-height: 0; display: grid; grid-template-columns: 84px 1fr 70px; align-items: center; justify-items: center; }
  .stats { display: grid; gap: 12px; justify-self: start; font-size: 12px; }
  .stats div { display: grid; gap: 3px; }
  .stats span:not(.k) { color: color-mix(in oklab, var(--text) 80%, var(--panel)); }
  .stats .lit { color: var(--accent); }
  .ctlcol { justify-self: end; display: grid; justify-items: center; gap: 14px; }
  .pitch { display: grid; justify-items: center; gap: 6px; }
  .ptrack { position: relative; width: 22px; height: 110px; }
  .ptrack::before { content: ""; position: absolute; left: 9px; top: 0; bottom: 0; width: 4px; border-radius: 2px; background: var(--well); box-shadow: inset 0 0 0 1px var(--line); }
  .pzero { position: absolute; left: 0; right: 0; top: 54px; height: 1px; background: var(--muted); opacity: 0.6; }
  .pcap { position: absolute; left: 0; top: 49px; width: 22px; height: 12px; border-radius: 3px; background: var(--panel); border: 1px solid color-mix(in oklab, var(--text) 25%, var(--line)); transition: transform 120ms linear; }
  .pitch.active .pcap { border-color: var(--accent); }
  .pv { font-size: 10px; color: color-mix(in oklab, var(--text) 80%, var(--panel)); }
  .pbtns { display: grid; gap: 8px; justify-items: center; }
  .cue { width: 44px; height: 26px; border-radius: var(--radius-sm); border: 1px solid var(--line); background: var(--well); font-size: 10px; letter-spacing: 0.1em; color: var(--muted); }
  .cue:hover:not(:disabled) { color: var(--text); border-color: var(--muted); }
  .dplay { width: 44px; height: 44px; border-radius: 50%; border: 1px solid var(--line); background: var(--well); color: var(--muted); display: grid; place-items: center; transition: transform 90ms var(--ease-out), background 120ms var(--ease-out); }
  .dplay.lit { background: var(--accent); color: var(--accent-ink); border-color: transparent; }
  .dplay.press { transform: scale(0.9); box-shadow: 0 0 0 6px color-mix(in oklab, var(--accent) 25%, transparent); }

  .mixer {
    width: 244px; padding: 12px 14px; display: grid; justify-items: center; grid-template-rows: auto auto auto auto 1fr auto; gap: 14px; align-items: start;
    background: var(--panel); border: 1px solid var(--line); border-radius: var(--radius);
  }
  .mtitle { font-size: 10px; letter-spacing: 0.2em; color: var(--muted); }
  .chans { display: grid; grid-template-columns: 1fr 1fr; gap: 10px 34px; }
  .chan { display: grid; justify-items: center; gap: 6px; }
  .faders { display: flex; gap: 10px; align-items: end; }
  .move { align-self: end; }
  .move { width: 100%; text-align: center; display: grid; gap: 4px; padding: 10px; border-radius: var(--radius-sm); background: var(--well); box-shadow: inset 0 0 0 1px var(--line); }
  .move.live { box-shadow: inset 0 0 0 1px var(--accent); }
  .mname { font-size: 15px; font-weight: 600; }
  .cd { font-size: 13px; color: var(--accent); }
  .mbar { height: 3px; border-radius: 2px; background: var(--panel); overflow: hidden; margin-top: 4px; }
  .mbar div { height: 100%; background: var(--accent); transform-origin: left; }
  .rate { display: flex; align-items: center; gap: 6px; margin-top: 6px; padding-top: 8px; border-top: 1px solid var(--line); }
  .rq { flex: 1; text-align: left; font-size: 11px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .thumb { width: 30px; height: 30px; border-radius: var(--radius-sm); border: 1px solid var(--line); background: var(--panel); color: var(--muted); display: grid; place-items: center; transition: color 120ms var(--ease-out), border-color 120ms var(--ease-out), transform 90ms var(--ease-out); }
  .thumb:hover { color: var(--text); border-color: var(--muted); }
  .thumb:active { transform: scale(0.94); }
  .thumb.on { color: var(--accent); border-color: var(--accent); }
  .label { font: 500 10px/1.2 var(--mono); letter-spacing: 0.1em; color: var(--muted); }

  .lower { display: grid; gap: 10px; padding: 10px 12px 12px; }
  .transport { display: grid; grid-template-columns: auto 180px 1fr auto auto; gap: 14px; align-items: center; }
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
  .info { display: grid; grid-template-columns: 1fr 1.3fr 1fr; gap: 12px; }
  .card { background: var(--panel); border: 1px solid var(--line); border-radius: var(--radius); padding: 10px 14px; min-height: 84px; }
  .card p { margin: 6px 0 0; font-size: 13px; }
  .qrow { display: grid; grid-template-columns: 22px 1fr 32px 32px; gap: 10px; font-size: 13px; padding: 3px 0; }
  .qt { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
</style>
