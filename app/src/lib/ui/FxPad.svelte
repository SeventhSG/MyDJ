<script lang="ts" module>
  // The set's speed outlives the pad: it keeps playing slowed while you browse the library.
  let speed = $state(1);
  // The master EQ also outlives the pad: low, mid, high. 0 kills a band, 1 is flat, 1.5 lifts it.
  let eq = $state<[number, number, number]>([1, 1, 1]);
  /** The set speed the pad holds (the launchpad's tape stop comes back to it). */
  export function fxSpeed(): number {
    return speed;
  }
</script>

<script lang="ts">
  // Live performance FX on the master, played by hand over MyDJ's set: a filter sweep, a beat
  // echo, beat rolls (held), a scratch, and the speed of the whole set (slowed brings a reverb
  // in). Everything is in time with the song that leads, at whatever speed it plays.
  // The set keeps running underneath (slip mode): letting go drops you back where it would be.
  import { engine, type DeckPlan } from "../engine";
  import { scratchLen, type Desk } from "../board";
  import { app } from "../state.svelte";

  // desk: what the mix is doing by itself, shown on these controls. It is never sent to the player.
  let { beat, deck, desk }: { beat: number; deck: DeckPlan | null; desk: Desk } = $props();

  let filter = $state(0);
  let echo = $state(false);
  let roll = $state<number | null>(null);
  let style = $state<0 | 1>(0);
  let busy = $state(false);

  const ROLLS: { label: string; beats: number }[] = [
    { label: "1/4", beats: 0.25 },
    { label: "1/2", beats: 0.5 },
    { label: "1", beats: 1 },
    { label: "2", beats: 2 },
  ];

  function send(o: Parameters<typeof engine.fx>[0]) {
    engine.fx(o).catch((e) => {
      if (!busy) app.toast(`FX: ${e}`, "error");
      busy = true;
    });
  }

  // Your hand wins: while you hold the slider, or your filter is on, the mix's moves stay off it.
  let holding = $state(false);
  const aiFilter = $derived(!holding && filter === 0 ? desk.filter : 0);
  const shown = $derived(aiFilter || filter);

  function setFilter(v: number) {
    filter = Math.abs(v) < 0.04 ? 0 : v;
    send({ filter });
  }

  function setSpeed(v: number) {
    speed = Math.abs(v - 1) < 0.015 ? 1 : Math.round(v * 100) / 100;
    send({ speed });
  }

  const BANDS = ["LOW", "MID", "HIGH"] as const;
  // What a kill button brings back: the level the band had before it was killed.
  const before: [number, number, number] = [1, 1, 1];
  function setEq(i: number, v: number) {
    const next = [...eq] as [number, number, number];
    next[i] = Math.abs(v - 1) < 0.04 ? 1 : Math.round(v * 100) / 100;
    eq = next;
    send({ eq: next });
  }
  function kill(i: number) {
    if (eq[i] > 0) {
      before[i] = eq[i];
      setEq(i, 0);
    } else {
      setEq(i, before[i] || 1);
    }
  }
  const dbLabel = (v: number) => (v <= 0.001 ? "KILL" : v === 1 ? "0 dB" : `${v > 1 ? "+" : ""}${(20 * Math.log10(v)).toFixed(0)} dB`);

  function toggleEcho() {
    echo = !echo;
    send({ echo, echoS: beat * 0.75 });
  }

  function rollDown(beats: number) {
    roll = beats;
    send({ rollS: Math.max(0.03, beats * beat) });
  }

  function rollUp() {
    if (roll === null) return;
    roll = null;
    send({ rollS: 0 });
  }

  function scratch() {
    send({ scratchStyle: style, scratchBeat: beat, scratchLen: scratchLen(deck, app.t, beat, app.outputSpeed) });
  }

  // Echo follows the song's tempo while it is on.
  $effect(() => {
    if (echo) send({ echoS: beat * 0.75 });
  });

  // Everything off when the pad leaves the screen.
  $effect(() => () => {
    engine.fx({ filter: 0, echo: false, rollS: 0 }).catch(() => {});
  });

  const speedLabel = $derived(`${speed.toFixed(2)}x${speed < 0.99 ? " REV" : ""}`);
  const filterLabel = $derived(shown === 0 ? "OFF" : shown < 0 ? `LOW ${Math.round(-shown * 100)}` : `HIGH ${Math.round(shown * 100)}`);
</script>

<svelte:window onpointerup={() => { holding = false; rollUp(); }} onpointercancel={() => (holding = false)} onblur={() => { holding = false; rollUp(); }} />

<div class="fx">
  <div class="head">
    <span class="label">Live FX</span>
    <span class="mono muted bpm">{beat > 0 ? `${(60 / beat).toFixed(0)} BPM` : "-"}</span>
  </div>

  <div class="fsl">
  <div class="frow">
    <span class="silk">Filter</span>
    <input class="slider" class:ai={aiFilter !== 0} data-ctl="fx-filter" type="range" min="-1" max="1" step="0.01" value={shown} aria-label="Filter: left is low-pass, right is high-pass"
      onpointerdown={() => (holding = true)}
      oninput={(e) => setFilter(+(e.currentTarget as HTMLInputElement).value)}
      ondblclick={() => setFilter(0)} />
    <span class="v mono" class:lit={shown !== 0}>{filterLabel}</span>
  </div>

  <div class="frow">
    <span class="silk">Speed</span>
    <input class="slider" type="range" min="0.75" max="1.15" step="0.01" value={speed}
      aria-label="Speed of the whole set. It glides there; slower than 1x adds reverb. Double-click for 1x."
      title="The whole set glides to this speed, pitch and tempo together. Slower than 1x adds reverb. Double-click for 1x."
      oninput={(e) => setSpeed(+(e.currentTarget as HTMLInputElement).value)}
      ondblclick={() => setSpeed(1)} />
    <span class="v mono" class:lit={speed !== 1}>{speedLabel}</span>
  </div>
  </div>

  <div class="eq" role="group" aria-label="Master EQ">
    {#each BANDS as b, i}
      <div class="band">
        <button class="kill mono" class:off={eq[i] === 0} onclick={() => kill(i)}
          title={eq[i] === 0 ? `Bring the ${b.toLowerCase()} back` : `Kill the ${b.toLowerCase()}`}>{b}</button>
        <input class="slider" type="range" min="0" max="1.5" step="0.01" value={eq[i]}
          aria-label={`${b.toLowerCase()} band of the master. Double-click for flat.`}
          oninput={(e) => setEq(i, +(e.currentTarget as HTMLInputElement).value)}
          ondblclick={() => setEq(i, 1)} />
        <span class="v mono" class:lit={eq[i] !== 1}>{dbLabel(eq[i])}</span>
      </div>
    {/each}
  </div>

  <div class="pads">
    <button class="pad" class:on={echo} class:ai={!!desk.echo} data-ctl="fx-echo" onclick={toggleEcho} title="Beat echo on the master. The tail rings out when you turn it off.">ECHO</button>
    {#each ROLLS as r}
      <button class="pad" class:on={roll === r.beats} class:ai={desk.roll?.beats === r.beats} data-ctl={`fx-roll-${r.beats}`} title={`Hold to loop the last ${r.label} beat`}
        onpointerdown={(e) => { (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId); rollDown(r.beats); }}
        onpointerup={rollUp} onkeydown={(e) => (e.key === " " || e.key === "Enter") && !e.repeat && rollDown(r.beats)} onkeyup={rollUp}>
        ROLL {r.label}
      </button>
    {/each}
    <div class="scr">
      <button class="pad wide" class:ai={desk.scratch?.kind === "scratch"} data-ctl="fx-scratch" onclick={scratch} title="Scratch the sharpest sound of the last beats, landing on the beat">SCRATCH</button>
      <div class="seg" role="group" aria-label="Scratch style">
        <button class:on={style === 0} onclick={() => (style = 0)}>BABY</button>
        <button class:on={style === 1} onclick={() => (style = 1)}>CHIRP</button>
      </div>
    </div>
  </div>
</div>

<style>
  .fx { display: grid; gap: 8px; min-width: 0; }
  .fsl { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
  .head { display: flex; justify-content: space-between; align-items: baseline; }
  .label { font-size: 12px; font-weight: 500; color: var(--muted); }
  .bpm { font-size: 11px; }
  .frow { display: grid; grid-template-columns: auto minmax(0, 1fr) 42px; gap: 8px; align-items: center; }
  .v { font-size: 10px; color: var(--muted); text-align: right; white-space: nowrap; }
  .v.lit { color: var(--text); }
  .slider { width: 100%; min-width: 0; }
  .eq { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; }
  .band { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; column-gap: 6px; align-items: center; min-width: 0; }
  .band .v { font-size: 9px; }
  .kill {
    font-size: 9px; letter-spacing: 0.08em; padding: 3px 5px; border-radius: 3px;
    border: 1px solid var(--line); background: var(--raise); color: var(--muted);
  }
  .kill:hover { border-color: var(--line-hi); color: var(--text); }
  .kill.off { color: var(--danger); border-color: color-mix(in oklab, var(--danger) 50%, var(--line)); }
  /* Wraps onto a second row in a narrow card instead of running out of it. */
  .pads { display: flex; flex-wrap: wrap; gap: 6px; }
  .pads > .pad { flex: 1 1 36px; min-width: 36px; padding: 0 4px; }
  .pad {
    height: 30px; border-radius: var(--radius-sm); border: 1px solid var(--line); background: var(--raise);
    font: 500 10px/1 var(--mono); letter-spacing: 0.04em; color: var(--text-2);
    transition: background 90ms var(--ease-out), border-color 90ms var(--ease-out); touch-action: none; user-select: none;
  }
  .pad:hover { border-color: var(--line-hi); color: var(--text); }
  .pad:active { transform: translateY(1px); }
  .pad.ai { border-color: var(--accent); background: color-mix(in oklab, var(--accent) 38%, var(--raise)); color: var(--text); }
  .slider.ai::-webkit-slider-thumb { border-color: var(--accent); }
  .pad.on { background: var(--accent); color: var(--accent-ink); border-color: transparent; }
  .scr { display: flex; gap: 6px; flex: 1 1 auto; }
  .pad.wide { padding: 0 12px; }
  .seg { display: flex; border: 1px solid var(--line); border-radius: var(--radius-sm); overflow: hidden; }
  .seg button { border: none; background: var(--raise); color: var(--muted); font: 500 9px/1 var(--mono); letter-spacing: 0.06em; padding: 0 8px; }
  .seg button.on { color: var(--text); background: var(--line-hi); }
</style>
