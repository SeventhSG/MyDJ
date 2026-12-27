<script lang="ts">
  // Live visuals for the set: ribbons, a halo and an aurora that move with the
  // music and change on the beat. They take their colour from each song's key and put a different
  // effect on each kind of transition. Runs in the main window (and full screen there) or in a
  // window of its own. The picture is drawn from the plan's beat grid and the live spectrum.
  import { onMount } from "svelte";
  import CornersOutIcon from "phosphor-svelte/lib/CornersOutIcon";
  import ArrowsInIcon from "phosphor-svelte/lib/ArrowsInIcon";
  import ArrowSquareOutIcon from "phosphor-svelte/lib/ArrowSquareOutIcon";
  import ScreencastIcon from "phosphor-svelte/lib/ScreencastIcon";
  import { SCENES } from "../viz/shaders";
  import { Renderer } from "../viz/renderer";
  import { ranges, Signal, spectrumStats, type VizSource } from "../viz/signal";
  import { openVisualizer, vizUi } from "../viz/bridge.svelte";
  import { app } from "../state.svelte";

  let { source, popout = false, mobile = false, bare = false }: {
    source: VizSource; popout?: boolean; mobile?: boolean; /** The picture only: no text, no controls. */ bare?: boolean } = $props();
  type Android = { visualsFull?(on: boolean): void; castVisuals?(on: boolean): void };
  const native = typeof window === "undefined" ? undefined : (window as Window & { MyDJApp?: Android }).MyDJApp;
  let output: BroadcastChannel | undefined;
  let casting = $state(false);
  let opening = $state(false);
  let lastSent = 0;

  function displayChanged(event: Event) {
    const channel = (event as CustomEvent).detail;
    output?.close();
    output = undefined;
    casting = false;
    if (typeof channel === "string" && /^[a-f0-9-]{36}$/.test(channel)) {
      output = new BroadcastChannel(channel);
      casting = true;
    }
    poke();
  }

  type Mode = "auto" | (typeof SCENES)[number]["id"];
  const saved = typeof localStorage !== "undefined" ? localStorage.getItem("mydj.viz.scene") : null;
  let mode = $state<Mode>(SCENES.some((s) => s.id === saved) || saved === "auto" ? (saved as Mode) : "auto");
  let canvas = $state<HTMLCanvasElement>();
  let failed = $state("");
  let title = $state("");
  let next = $state("");
  let hasSet = $state(false);
  let sounding = $state(false);
  let awake = $state(true);
  let fullWindow = $state(false);      // the pop-out window in full screen
  let sceneName = $state("");
  let readings = $state<ReturnType<typeof spectrumStats>>([]);
  let wake: ReturnType<typeof setTimeout> | undefined;

  const full = $derived(popout ? fullWindow : vizUi.immersive);

  function pick(m: Mode) {
    mode = m;
    try { localStorage.setItem("mydj.viz.scene", m); } catch { /* storage may be off */ }
  }

  function poke() {
    awake = true;
    clearTimeout(wake);
    wake = setTimeout(() => (awake = false), 3200);
  }

  async function setWindowFull(on: boolean) {
    if (mobile) {
      if (native?.visualsFull) native.visualsFull(on);
      else if (on) await document.documentElement.requestFullscreen?.().catch(() => {});
      else if (document.fullscreenElement) await document.exitFullscreen().catch(() => {});
      return;
    }
    try {
      const { getCurrentWindow } = await import("@tauri-apps/api/window");
      await getCurrentWindow().setFullscreen(on);
    } catch { /* a plain browser (the demo) has no window to enlarge */ }
  }

  function toggleFull(force?: boolean) {
    const on = force ?? !full;
    if (popout) fullWindow = on; else vizUi.immersive = on;
    void setWindowFull(on);
    poke();
  }

  async function popOut() {
    if (opening) return;
    opening = true;
    const err = await openVisualizer();
    opening = false;
    if (err) app.toast(`Could not open the visuals window: ${err}`, "error");
    else if (full) toggleFull(false);
  }

  function onKey(e: KeyboardEvent) {
    if (bare) return;
    const el = e.target as HTMLElement | null;
    if (el?.closest?.("input, textarea, select, [contenteditable]") || e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.key === "Escape" && full) { e.preventDefault(); toggleFull(false); return; }
    if (e.key === "f" || e.key === "F") { e.preventDefault(); toggleFull(); return; }
    const n = Number(e.key);
    if (n >= 1 && n <= SCENES.length + 1) { e.preventDefault(); pick(n === 1 ? "auto" : SCENES[n - 2].id); poke(); }
  }

  onMount(() => {
    if (bare) return;
    poke();
    function sceneChanged(e: StorageEvent) {
      if (e.key !== "mydj.viz.scene") return;
      mode = SCENES.find(s => s.id === e.newValue)?.id ?? "auto";
    }
    if (!mobile) window.addEventListener("storage", sceneChanged);
    const exitFull = () => { if (!document.fullscreenElement) { vizUi.immersive = false; poke(); } };
    if (mobile) {
      window.addEventListener("mydj-display", displayChanged);
      window.addEventListener("mydj-exit-full", exitFull);
      document.addEventListener("fullscreenchange", exitFull);
    }
    return () => {
      window.removeEventListener("storage", sceneChanged);
      window.removeEventListener("mydj-display", displayChanged);
      window.removeEventListener("mydj-exit-full", exitFull);
      document.removeEventListener("fullscreenchange", exitFull);
      if (mobile) native?.castVisuals?.(false);
      output?.close();
      clearTimeout(wake);
      if (!popout && vizUi.immersive) { vizUi.immersive = false; void setWindowFull(false); }
    };
  });

  $effect(() => {
    const c = canvas;
    if (!c) return;
    const r = new Renderer(c);
    if (r.failed) { failed = r.failed; return; }
    const sig = new Signal(source);
    const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
    let box = { w: c.clientWidth || 800, h: c.clientHeight || 450 };
    const ro = new ResizeObserver(([e]) => { box = { w: e.contentRect.width, h: e.contentRect.height }; });
    ro.observe(c);
    const rotation = ["halo", "silk", "halo", "aurora", "silk", "halo", "silk", "aurora"]
      .map(id => SCENES.findIndex(scene => scene.id === id));
    let fastFor = 0, lastReading = -Infinity;
    let raf = 0, last = performance.now(), ema = 1 / 60, slowFor = 0, shownDeck = -2;
    const lost = (e: Event) => e.preventDefault();
    c.addEventListener("webglcontextlost", lost);

    const tick = (now: number) => {
      raf = requestAnimationFrame(tick);
      if (document.visibilityState !== "visible") { last = now; return; }
      const lite = source.lite();
      if (lite && now - last < 31) return;               // light visuals: half rate
      const dt = Math.min(0.1, (now - last) / 1000);
      last = now;
      // Keep the frame rate: when frames run late for a moment, draw fewer pixels.
      ema += (dt - ema) * 0.08;
      if (ema > (lite ? 0.048 : 0.021) && r.quality > 0.45) {
        slowFor += dt;
        if (slowFor > 1.2) { r.quality = Math.max(0.45, r.quality - 0.1); slowFor = 0; ema = 1 / 60; }
      } else slowFor = 0;
      const base = lite ? 0.6 : 1;
      fastFor = ema <= (lite ? 0.037 : 0.018) && r.quality < base ? fastFor + dt : 0;
      if (fastFor >= 6) { r.quality += 0.1; fastFor = 0; }
      r.quality = Math.min(r.quality, base);
      r.resize(box.w, box.h, window.devicePixelRatio || 1);
      const f = sig.step(dt, now);
      const has = !!source.timeline();
      if (has !== hasSet) hasSet = has;
      const snd = source.playing();
      if (snd !== sounding) sounding = snd;
      if (f.deck !== shownDeck || f.next !== next) { shownDeck = f.deck; title = f.title; next = f.next; }
      // Count midpoints from the plan so a seek or a newly opened window stays in sync.
      const autoScene = f.changes ? rotation[(f.changes - 1) % rotation.length] : 0;
      r.sceneIndex = mode === "auto" ? autoScene : Math.max(0, SCENES.findIndex((s) => s.id === mode));
      const nm = SCENES[r.sceneIndex].name;
      if (mode === "spectrum" && (nm !== sceneName || now - lastReading >= 100)) {
        readings = f.fresh ? spectrumStats(f.db) : [];
        lastReading = now;
      }
      if (nm !== sceneName) sceneName = nm;
      r.draw(f, dt, reduce);
      if (output && now - lastSent >= 31) {
        lastSent = now;
        // Structured clone snapshots the reusable frame. No titles, plan or phone settings.
        output.postMessage({ scene: r.sceneIndex, frame: { ...f, title: "", next: "" }, reduce });
      }
      if (r.failed) { failed = r.failed; cancelAnimationFrame(raf); }
    };
    raf = requestAnimationFrame(tick);
    return () => { cancelAnimationFrame(raf); ro.disconnect(); c.removeEventListener("webglcontextlost", lost); r.dispose(); };
  });
</script>

<svelte:window onkeydown={onKey} />

<div class="viz" class:mobile class:full class:quiet={!awake && (!mobile || full)} onpointermove={poke} onpointerdown={poke} role="presentation">
  <canvas bind:this={canvas} aria-label="Live visuals"></canvas>

  {#if bare}<!-- the picture only -->
  {:else if failed}
    <div class="note" role="alert">
      <p>{failed}</p>
      <p class="sub">Update the graphics driver, or turn on hardware acceleration for MyDJ, then reopen this view.</p>
    </div>
  {:else}
    {#if mode === "spectrum"}
      <div class="meters" role="group" aria-label="Strongest filter in each frequency range">
        {#each ranges as range, i}
          {@const value = readings[i]}
          <div class="meter" style:left={`${8 + (range.start + range.end) * 1.75}%`}>
            <span>{range.name}</span>
            {#if value}
              <strong>{value.db} dBFS</strong>
              <small>{value.hz} Hz</small>
            {:else}
              <small>{sounding && !readings.length ? "No signal" : "Quiet"}</small>
            {/if}
          </div>
        {/each}
      </div>
    {/if}
    {#if title}
      <div class="now" class:dim={!sounding}>
        <span class="t">{title}</span>
        {#if next}<span class="n">Next: {next}</span>{/if}
      </div>
    {/if}

    {#if !hasSet}
      <div class="note">
        <p>No set is playing</p>
        <p class="sub">{popout ? "Plan a set in the main window and the visuals follow it." : "Plan a set on the Decks tab and the visuals follow it."}</p>
        {#if !popout}<button class="btn" onclick={() => (app.view = "deck")}>Open Decks</button>{/if}
      </div>
    {:else if !sounding}
      <div class="note low"><p>{title ? "Paused" : "Ready"}</p></div>
    {/if}

    <div class="bar" role="toolbar" aria-label="Visuals">
      {#if mobile}
        <select aria-label="Scene" value={mode} onchange={(e) => pick(e.currentTarget.value as Mode)}>
          <option value="auto">Auto / {sceneName}</option>
          {#each SCENES as s (s.id)}<option value={s.id}>{s.name}</option>{/each}
        </select>
      {:else}
      <div class="scenes" role="group" aria-label="Scene">
        <button class="chip" class:on={mode === "auto"} aria-pressed={mode === "auto"} onclick={() => pick("auto")}
          title="Changes scene during transitions (1)">Auto{#if mode === "auto" && sceneName}<span class="cur">{sceneName}</span>{/if}</button>
        {#each SCENES as s, i (s.id)}
          <button class="chip" class:on={mode === s.id} aria-pressed={mode === s.id} onclick={() => pick(s.id)} title={`${s.name} (${i + 2})`}>{s.name}</button>
        {/each}
      </div>
      {/if}
      <span class="sep"></span>
      {#if mobile && native?.castVisuals}
        <button class="cast" class:on={casting} aria-pressed={casting} onclick={() => native?.castVisuals?.(!casting)}>
          <ScreencastIcon size={18} />{casting ? "Stop cast" : "Cast"}
        </button>
      {/if}
      <button class="icon" onclick={() => toggleFull()} aria-label={full ? "Leave full screen" : "Full screen"} title={full ? "Leave full screen (Esc)" : "Full screen (F)"}>
        {#if full}<ArrowsInIcon size={16} />{:else}<CornersOutIcon size={16} />{/if}
      </button>
      {#if !popout && !mobile}
        <button class="icon" disabled={opening} onclick={popOut} aria-label="Open in its own window" title="Open in its own window"><ArrowSquareOutIcon size={16} /></button>
      {/if}
    </div>
  {/if}
</div>

<style>
  .viz { position: relative; flex: 1; min-height: 0; min-width: 0; overflow: hidden; background: var(--well); container-type: inline-size; }
  .viz.full { position: fixed; inset: 0; z-index: 70; }
  .viz.full.quiet { cursor: none; }
  canvas { position: absolute; inset: 0; width: 100%; height: 100%; display: block; }
  .meters { position: absolute; inset: 6% 0 auto; pointer-events: none; }
  .meter { position: absolute; transform: translateX(-50%); display: grid; justify-items: center; gap: 0.3em;
    color: #f2f0eb; white-space: nowrap; font: 500 clamp(11px, 1.05cqw, 18px)/1.2 var(--sans); }
  .meter strong, .meter small { font-family: var(--mono); font-variant-numeric: tabular-nums; }
  .meter strong { font-weight: 500; font-size: 1.12em; }
  .meter small { font-size: 0.9em; opacity: 0.78; }
  @container (max-width: 520px) {
    .meter { font-size: 2.45cqw; }
    .meter strong { font-size: 0.94em; }
  }

  /* The song, bottom left, over a floor of shade so it reads on any scene. */
  .now { position: absolute; left: 0; right: 0; bottom: 0; padding: 72px 28px 24px; display: grid; gap: 4px; justify-items: start; pointer-events: none;
    background: linear-gradient(to top, color-mix(in oklab, #000 46%, transparent), transparent); transition: opacity 600ms var(--ease-out); }
  .now.dim { opacity: 0.6; }
  .t { font-family: var(--sans); font-size: clamp(18px, 2.3vw, 30px); font-weight: 500; letter-spacing: -0.02em; color: #f2f0eb; max-width: min(70ch, 72%); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .n { font-family: var(--mono); font-size: 12px; color: color-mix(in oklab, #f2f0eb 62%, transparent); max-width: min(70ch, 72%); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

  .note { position: absolute; left: 50%; top: 42%; transform: translate(-50%, -50%); display: grid; justify-items: center; gap: 10px; text-align: center; max-width: 420px; padding: 0 24px; color: #f2f0eb; }
  .note p { margin: 0; font-size: 18px; font-weight: 500; letter-spacing: -0.01em; }
  .note .sub { font-size: 13px; font-weight: 400; color: color-mix(in oklab, #f2f0eb 66%, transparent); line-height: 1.5; }
  .note.low { top: auto; bottom: 96px; transform: translateX(-50%); }
  .note.low p { font-size: 13px; color: color-mix(in oklab, #f2f0eb 66%, transparent); font-weight: 400; }
  .note .btn { margin-top: 6px; }

  .bar { position: absolute; left: 50%; bottom: 20px; transform: translateX(-50%); display: flex; align-items: center; gap: 4px; padding: 4px; max-width: calc(100% - 24px);
    border: 1px solid var(--line-hi); border-radius: var(--radius); background: color-mix(in oklab, var(--panel) 90%, transparent);
    transition: opacity 240ms var(--ease-out), transform 240ms var(--ease-out); }
  .viz.quiet .bar:not(:focus-within):not(:hover) { opacity: 0; transform: translateX(-50%) translateY(8px); pointer-events: none; }
  .scenes { display: flex; gap: 2px; min-width: 0; overflow-x: auto; scrollbar-width: none; }
  .chip { height: 28px; padding: 0 12px; border: 0; border-radius: var(--radius-sm); background: none; color: var(--muted); font-size: 13px; font-weight: 500; white-space: nowrap; display: inline-flex; align-items: center; gap: 8px;
    transition: color 120ms var(--ease-out), background 120ms var(--ease-out); }
  .chip:hover { color: var(--text); background: var(--raise); }
  .chip.on { color: var(--accent); background: color-mix(in oklab, var(--accent) 14%, transparent); }
  .cur { font-size: 11px; font-weight: 400; color: var(--muted); }
  .sep { width: 1px; height: 18px; background: var(--line-hi); margin: 0 4px; flex: none; }
  .icon { width: 28px; height: 28px; display: inline-grid; place-items: center; border: 0; border-radius: var(--radius-sm); background: none; color: var(--text-2); flex: none;
    transition: color 120ms var(--ease-out), background 120ms var(--ease-out), transform 90ms var(--ease-out); }
  .icon:hover { color: var(--text); background: var(--raise); }
  .icon:active, .chip:active { transform: scale(0.96); }
  .mobile .bar { bottom: 10px; white-space: nowrap; }
  .mobile .note:not(.low) { width: min(90%, 340px); padding: 18px; border-radius: var(--radius);
    background: color-mix(in oklab, var(--panel) 90%, transparent); }
  .mobile select, .cast, .mobile .icon { height: 42px; min-width: 42px; color: var(--text); background: transparent; border: 0; }
  .mobile select { padding: 0 6px; max-width: 42vw; font: inherit; }
  .mobile option { background: var(--panel); }
  .cast { display: flex; align-items: center; gap: 6px; padding: 0 8px; }
  .cast.on { color: var(--accent); }
  .mobile.full.quiet .bar { opacity: 0; pointer-events: none; }
  .mobile.full.quiet .now { opacity: 0; }
  @media (max-height: 500px) { .mobile .now { display: none; } }
  @media (max-width: 720px) { .now { padding: 56px 16px 76px; } .cur { display: none; } }
  @media (prefers-reduced-motion: reduce) {
    .bar, .now, .chip, .icon { transition: none; }
    .icon:active, .chip:active { transform: none; }
  }
</style>
