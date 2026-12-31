<script lang="ts">
  // A launchpad over the set: sixteen pads that play the master like a DJ's performance pads.
  // Top row stutters (held), then throws and sweeps (tapped), builds that land on the next bar
  // line, and hand moves. Keys 1-4, Q-R, A-F and Z-V play the rows. Everything runs on the live
  // FX in the player (slip mode: the set keeps running underneath).
  import { engine, type DeckPlan } from "../engine";
  import { app } from "../state.svelte";
  import { scratchLen, timeToGrid, type Desk } from "../board";
  import { fxSpeed } from "./FxPad.svelte";

  let { beat, deck, ai = null, desk }: { beat: number; deck: DeckPlan | null; ai?: string | null; desk: Desk } = $props();

  type Pad = { id: string; label: string; key: string; kind: "hold" | "tap"; tip: string };
  const PADS: Pad[] = [
    { id: "s16", label: "1/16", key: "1", kind: "hold", tip: "Hold: stutter on sixteenth notes" },
    { id: "s8", label: "1/8", key: "2", kind: "hold", tip: "Hold: stutter on eighth notes" },
    { id: "s4", label: "1/4", key: "3", kind: "hold", tip: "Hold: roll the last beat" },
    { id: "s2", label: "1/2", key: "4", kind: "hold", tip: "Hold: roll the last two beats" },
    { id: "throw", label: "THROW", key: "q", kind: "tap", tip: "Echo one beat and let it ring out" },
    { id: "up", label: "SWEEP UP", key: "w", kind: "tap", tip: "High-pass rises for two beats, snaps open on the bar line" },
    { id: "down", label: "SWEEP DN", key: "e", kind: "tap", tip: "Low-pass closes for two beats, snaps open on the bar line" },
    { id: "wash", label: "WASH", key: "r", kind: "tap", tip: "Echo and a rising high-pass, cleared on the next bar line" },
    { id: "b1", label: "BUILD 1", key: "a", kind: "tap", tip: "Roll 1/2, 1/4, 1/8 to the next bar line, high-pass rising" },
    { id: "b2", label: "BUILD 2", key: "s", kind: "tap", tip: "A two-bar build into the bar line after next" },
    { id: "break", label: "BREAK", key: "d", kind: "tap", tip: "Muffle everything until the next bar line, then slam back" },
    { id: "tape", label: "TAPE", key: "f", kind: "hold", tip: "Hold: the set slows like a tape machine; let go to come back" },
    { id: "baby", label: "BABY", key: "z", kind: "tap", tip: "Baby scratch, landing on the beat" },
    { id: "chirp", label: "CHIRP", key: "x", kind: "tap", tip: "Chirp scratch, landing on the beat" },
    { id: "gate", label: "GATE", key: "c", kind: "hold", tip: "Hold: the master chops on eighth notes" },
    { id: "kill", label: "CLEAR", key: "v", kind: "tap", tip: "Every pad effect off" },
  ];

  // The pad that matches what the AI is doing on its own, so its hand has a real pad to play.
  const aiId = $derived.by(() => {
    if (!ai) return null;
    if (ai.includes("BUILD")) return "b1";
    if (ai === "FAKE DROP" || ai === "DRUM BREAK") return "break";
    if (ai === "DROP") return "kill";
    if (ai === "RUN IT BACK") return "tape";
    if (ai === "BEAT ROLL") return desk.roll ? null : "s4";
    if (ai === "BEAT OUT" || ai === "BASS DOWN") return desk.filter ? null : "down";
    if (ai === "BASS UP") return desk.filter ? null : "up";
    return null;
  });
  // Pads lit for the effects heard in the mix. Display only: none of this is ever sent.
  const aiLit = $derived([
    aiId,
    desk.echo && "throw",
    desk.roll && { 0.25: "s16", 0.5: "s8", 1: "s4", 2: "s2" }[desk.roll.beats],
    desk.scratch && (desk.scratch.kind === "tape" ? "tape" : "baby"),
    desk.filter > 0 ? "up" : desk.filter < 0 ? "down" : null,
  ]);
  const aiName = $derived((desk.filter && (ai === "BASS DOWN" || ai === "BASS UP") ? null : ai) ?? (desk.echo ? "ECHO" : desk.roll ? "ROLL" : desk.scratch ? (desk.scratch.kind === "tape" ? "TAPE STOP" : "SCRATCH") : desk.filter ? "FILTER" : null));
  const sentence = (x: string) => x.charAt(0) + x.slice(1).toLowerCase();

  let lit = $state<Record<string, boolean>>({});
  let err = false;
  const timers = new Set<ReturnType<typeof setTimeout>>();
  let raf = 0;
  let gateTimer: ReturnType<typeof setInterval> | undefined;

  function send(o: Parameters<typeof engine.fx>[0]) {
    engine.fx(o).catch((e) => {
      if (!err) app.toast(`Pads: ${e}`, "error");
      err = true;
    });
  }
  function later(ms: number, f: () => void) {
    const h = setTimeout(() => { timers.delete(h); f(); }, ms);
    timers.add(h);
  }
  /** Real seconds to the next bar line (or the one after, when that is under a beat away). */
  function toBar(bars = 1, lead = beat): number {
    const speed = app.outputSpeed;
    const remaining = deck && timeToGrid(deck, app.t, "bar", lead * speed, bars);
    return remaining === null ? Math.max(lead, 4 * bars * beat) : remaining / speed;
  }
  /** Ramp the filter from a to b over secs, then hold; returns when done. */
  function ramp(a: number, b: number, secs: number, done?: () => void) {
    cancelAnimationFrame(raf);
    const t0 = performance.now();
    const step = () => {
      const u = Math.min(1, (performance.now() - t0) / (secs * 1000));
      send({ filter: a + (b - a) * u * u });
      if (u < 1) raf = requestAnimationFrame(step);
      else done?.();
    };
    raf = requestAnimationFrame(step);
  }
  function off(id: string) { lit[id] = false; }

  function down(p: Pad) {
    if (lit[p.id] && p.kind === "hold") return;
    lit[p.id] = true;
    const b = beat > 0 ? beat : 0.5;
    switch (p.id) {
      case "s16": send({ rollS: b / 4 }); break;
      case "s8": send({ rollS: b / 2 }); break;
      case "s4": send({ rollS: b }); break;
      case "s2": send({ rollS: 2 * b }); break;
      case "throw":
        send({ echo: true, echoS: b * 0.75 });
        later(b * 1000, () => { send({ echo: false }); off("throw"); });
        break;
      case "up": case "down": {
        const rampTime = 2 * b;
        const stopAt = performance.now() + toBar(1, rampTime) * 1000;
        ramp(0, p.id === "up" ? 0.85 : -0.85, rampTime, () =>
          later(Math.max(0, stopAt - performance.now()), () => { send({ filter: 0 }); off(p.id); }));
        break;
      }
      case "wash": {
        const T = toBar();
        send({ echo: true, echoS: b * 0.75 });
        ramp(0, 0.7, T, () => { send({ filter: 0, echo: false }); off("wash"); });
        break;
      }
      case "b1": case "b2": {
        const T = toBar(p.id === "b1" ? 1 : 2);
        const steps = [0.5, 0.25, 0.125, 0.0625];
        steps.forEach((x, k) => later((T * k / steps.length) * 1000, () => send({ rollS: x * b * 2 })));
        ramp(0, 0.6, T, () => { send({ rollS: 0, filter: 0 }); off(p.id); });
        break;
      }
      case "break": {
        send({ filter: -0.85 });
        later(toBar() * 1000, () => { send({ filter: 0 }); off("break"); });
        break;
      }
      case "tape": send({ speed: 0.75 }); break;
      case "baby": case "chirp":
        {
          const len = scratchLen(deck, app.t, b, app.outputSpeed);
          send({ scratchStyle: p.id === "baby" ? 0 : 1, scratchBeat: b, scratchLen: len });
          later(len * 1000, () => off(p.id));
        }
        break;
      case "gate": {
        let on = true;
        clearInterval(gateTimer);
        gateTimer = setInterval(() => { on = !on; send({ filter: on ? 0 : -0.97 }); }, (b / 2) * 1000);
        break;
      }
      case "kill": clearAll(); later(150, () => off("kill")); break;
    }
  }

  function up(p: Pad) {
    if (p.kind !== "hold" || !lit[p.id]) return;
    lit[p.id] = false;
    if (p.id.startsWith("s")) send({ rollS: 0 });
    else if (p.id === "tape") send({ speed: fxSpeed() || 1 });
    else if (p.id === "gate") { clearInterval(gateTimer); send({ filter: 0 }); }
  }

  function clearAll() {
    for (const h of timers) clearTimeout(h);
    timers.clear();
    cancelAnimationFrame(raf);
    clearInterval(gateTimer);
    send({ filter: 0, echo: false, rollS: 0, speed: fxSpeed() || 1 });
    for (const k of Object.keys(lit)) lit[k] = false;
  }

  function onKey(e: KeyboardEvent, isDown: boolean) {
    const tag = (e.target as HTMLElement)?.tagName;
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || e.ctrlKey || e.metaKey || e.altKey) return;
    const p = PADS.find((x) => x.key === e.key.toLowerCase());
    if (!p) return;
    e.preventDefault();
    if (isDown && !e.repeat) down(p);
    else if (!isDown) up(p);
  }

  $effect(() => () => clearAll());
</script>

<svelte:window onkeydown={(e) => onKey(e, true)} onkeyup={(e) => onKey(e, false)} onblur={() => PADS.forEach(up)} />

<div class="lp">
  <div class="head">
    <span class="label">Pads</span>
    <span class="ai" class:on={!!aiName} data-ctl="pads">{aiName ? `AI: ${sentence(aiName)}` : "Keys 1-4, Q-R, A-F, Z-V"}</span>
  </div>
  <div class="grid">
    {#each PADS as p (p.id)}
      <button class="pad mono" class:on={lit[p.id]} class:aion={aiLit.includes(p.id)} data-ctl={aiId === p.id ? "ai-pad" : `pad-${p.id}`} class:hold={p.kind === "hold"} title={`${p.tip} (${p.key.toUpperCase()})`}
        onpointerdown={(e) => { (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId); down(p); }}
        onpointerup={() => up(p)} onpointercancel={() => up(p)}>
        <span>{p.label}</span><i>{p.key.toUpperCase()}</i>
      </button>
    {/each}
  </div>
</div>

<style>
  .lp { display: grid; gap: 6px; }
  .head { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; }
  .label { font-size: 12px; font-weight: 500; color: var(--muted); }
  .ai { font-size: 11px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .ai.on { color: var(--text-2); }
  .grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 4px; }
  .pad {
    position: relative; height: 22px; border-radius: 4px; border: 1px solid var(--line);
    background: var(--raise); color: var(--text-2);
    font-size: 9px; letter-spacing: 0.05em; touch-action: none; user-select: none;
    display: grid; place-items: center; padding: 0 4px;
  }
  .pad.hold { box-shadow: inset 0 -2px 0 var(--line-hi); }
  .pad.aion { border-color: var(--accent); background: color-mix(in oklab, var(--accent) 38%, var(--raise)); color: var(--text); }
  .pad i { position: absolute; right: 3px; top: 2px; font-style: normal; font-size: 7px; opacity: 0.45; }
  .pad:hover { border-color: var(--line-hi); color: var(--text); }
  .pad.on { background: var(--accent); color: var(--accent-ink); border-color: transparent; }
  .pad.on i { opacity: 0.7; }
</style>
