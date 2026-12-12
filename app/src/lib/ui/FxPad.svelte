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
  import { engine } from "../engine";
  import { app } from "../state.svelte";

  let { beat: songBeat }: { beat: number } = $props();
  // A beat in real seconds: the song's beat at the set's speed.
  const beat = $derived(songBeat / speed);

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
    send({ scratchStyle: style, scratchBeat: beat });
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
  const filterLabel = $derived(filter === 0 ? "OFF" : filter < 0 ? `LOW ${Math.round(-filter * 100)}` : `HIGH ${Math.round(filter * 100)}`);
</script>

<svelte:window onpointerup={rollUp} onblur={rollUp} />

<div class="fx">
  <div class="head">
    <span class="label">LIVE FX</span>
    <span class="mono muted bpm">{beat > 0 ? `${(60 / beat).toFixed(0)} BPM` : "-"}</span>
  </div>

  <div class="frow">
    <span class="k mono">FILTER</span>
    <input class="slider" type="range" min="-1" max="1" step="0.01" value={filter} aria-label="Filter: left is low-pass, right is high-pass"
      oninput={(e) => setFilter(+(e.currentTarget as HTMLInputElement).value)}
      ondblclick={() => setFilter(0)} />
    <span class="v mono" class:lit={filter !== 0}>{filterLabel}</span>
  </div>

  <div class="frow">
    <span class="k mono">SPEED</span>
    <input class="slider" type="range" min="0.75" max="1.15" step="0.01" value={speed}
      aria-label="Speed of the whole set. It glides there; slower than 1x adds reverb. Double-click for 1x."
      title="The whole set glides to this speed, pitch and tempo together. Slower than 1x adds reverb. Double-click for 1x."
      oninput={(e) => setSpeed(+(e.currentTarget as HTMLInputElement).value)}
      ondblclick={() => setSpeed(1)} />
    <span class="v mono" class:lit={speed !== 1}>{speedLabel}</span>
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
    <button class="pad" class:on={echo} onclick={toggleEcho} title="Beat echo on the master. The tail rings out when you turn it off.">ECHO</button>
    {#each ROLLS as r}
      <button class="pad" class:on={roll === r.beats} title={`Hold to loop the last ${r.label} beat`}
        onpointerdown={(e) => { (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId); rollDown(r.beats); }}
        onpointerup={rollUp} onkeydown={(e) => (e.key === " " || e.key === "Enter") && !e.repeat && rollDown(r.beats)} onkeyup={rollUp}>
        ROLL {r.label}
      </button>
    {/each}
    <div class="scr">
      <button class="pad wide" onclick={scratch} title="Scratch the last beat over two beats, then back into the set">SCRATCH</button>
      <div class="seg" role="group" aria-label="Scratch style">
        <button class:on={style === 0} onclick={() => (style = 0)}>BABY</button>
        <button class:on={style === 1} onclick={() => (style = 1)}>CHIRP</button>
      </div>
    </div>
  </div>
</div>

<style>
  .fx { display: grid; gap: 10px; }
  .head { display: flex; justify-content: space-between; align-items: baseline; }
  .label { font: 500 10px/1.2 var(--mono); letter-spacing: 0.1em; color: var(--muted); }
  .bpm { font-size: 11px; }
  .frow { display: grid; grid-template-columns: 52px 1fr 64px; gap: 10px; align-items: center; }
  .k { font-size: 9px; letter-spacing: 0.1em; color: var(--muted); }
  .v { font-size: 10px; color: var(--muted); text-align: right; }
  .v.lit { color: var(--accent); }
  .slider { width: 100%; accent-color: var(--accent); }
  .eq { display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; }
  .band { display: grid; grid-template-columns: auto 1fr; grid-template-rows: auto auto; column-gap: 6px; align-items: center; }
  .band .v { grid-column: 1 / -1; text-align: left; font-size: 9px; }
  .kill {
    font-size: 9px; letter-spacing: 0.08em; padding: 3px 5px; border-radius: 3px;
    border: 1px solid var(--line); background: var(--well); color: var(--muted);
  }
  .kill:hover { border-color: var(--muted); }
  .kill.off { background: var(--accent); color: var(--accent-ink); border-color: transparent; }
  .pads { display: grid; grid-template-columns: repeat(5, 1fr) auto; gap: 6px; }
  .pad {
    height: 34px; border-radius: var(--radius-sm); border: 1px solid var(--line); background: var(--well);
    font: 500 10px/1 var(--mono); letter-spacing: 0.06em; color: color-mix(in oklab, var(--text) 80%, var(--panel));
    transition: background 90ms var(--ease-out), border-color 90ms var(--ease-out); touch-action: none; user-select: none;
  }
  .pad:hover { border-color: var(--muted); }
  .pad:active { transform: translateY(1px); }
  .pad.on { background: var(--accent); color: var(--accent-ink); border-color: transparent; }
  .scr { display: flex; gap: 6px; }
  .pad.wide { padding: 0 12px; }
  .seg { display: flex; border: 1px solid var(--line); border-radius: var(--radius-sm); overflow: hidden; }
  .seg button { border: none; background: var(--well); color: var(--muted); font: 500 9px/1 var(--mono); letter-spacing: 0.06em; padding: 0 8px; }
  .seg button.on { color: var(--text); background: color-mix(in oklab, var(--accent) 18%, var(--well)); }
</style>
