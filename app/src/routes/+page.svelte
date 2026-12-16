<script lang="ts">
  import { onMount } from "svelte";
  import { app } from "$lib/state.svelte";
  import Deck from "$lib/views/Deck.svelte";
  import Library from "$lib/views/Library.svelte";
  import Settings from "$lib/views/Settings.svelte";
  import Addons from "$lib/views/Addons.svelte";
  import Announce from "$lib/views/Announce.svelte";
  import MegaphoneIcon from "phosphor-svelte/lib/MegaphoneIcon";
  import Lights from "$lib/ui/Lights.svelte";
  import Celebrate from "$lib/ui/Celebrate.svelte";
  import { season, countdown, celebrating, startSeasonClock } from "$lib/season.svelte";
  import AiSetup from "$lib/views/AiSetup.svelte";
  import EngineSetup from "$lib/views/EngineSetup.svelte";
  import Logo from "$lib/ui/Logo.svelte";
  import { openUrl } from "@tauri-apps/plugin-opener";
  import VinylRecordIcon from "phosphor-svelte/lib/VinylRecordIcon";
  import BooksIcon from "phosphor-svelte/lib/BooksIcon";
  import PuzzlePieceIcon from "phosphor-svelte/lib/PuzzlePieceIcon";
  import GearSixIcon from "phosphor-svelte/lib/GearSixIcon";
  import SpeakerHighIcon from "phosphor-svelte/lib/SpeakerHighIcon";

  onMount(async () => {
    if (import.meta.env.DEV && !("__TAURI_INTERNALS__" in window)) {
      (await import("$lib/demo/mock")).installDemo();
    }
    await app.init();
    startSeasonClock();
  });

  const NAV = [
    { id: "deck", label: "Decks", icon: VinylRecordIcon },
    { id: "library", label: "Library", icon: BooksIcon },
    { id: "announce", label: "Announce", icon: MegaphoneIcon },
    { id: "addons", label: "Addons", icon: PuzzlePieceIcon },
    { id: "settings", label: "Settings", icon: GearSixIcon },
  ] as const;

  function toggleAi() {
    if (app.aiMode) app.aiMode = false;
    else if (app.timeline) app.aiMode = true;
    else app.setupOpen = true;
  }

  function onKey(e: KeyboardEvent) {
    const tag = (e.target as HTMLElement)?.tagName;
    // A focused button already toggles on Space by itself; handling it here too would pause and resume at once.
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || tag === "BUTTON") return;
    if (e.code === "Space" && app.timeline) { e.preventDefault(); app.togglePause(); }
  }

  // Snow with the holiday theme: never over a playing deck (it would fight the waveforms for
  // attention and frames), never with light visuals, and never for reduced motion (see the CSS).
  const holiday = $derived(app.themeNow() === "holiday");
  const snowing = $derived(holiday && app.settings.snow && !app.lite && !(app.view === "deck" && app.playing));
  const ny = $derived(holiday && app.settings.newYear ? countdown(season.now) : null);
  const party = $derived(holiday && app.settings.newYear && celebrating(season.now));

  const deviceName = $derived(app.devices.find((d) => d.id === app.settings.device)?.name ?? "System default");
</script>

<svelte:window onkeydown={onKey} />

<div class="shell">
  <nav class="rail">
    <div class="logo" role="img" aria-label="MyDJ">
      <Logo size={28} />
    </div>
    {#each NAV as n}
      <button class="nav" class:on={app.view === n.id} onclick={() => (app.view = n.id)} aria-label={n.label} title={n.label}>
        <n.icon size={20} weight={app.view === n.id ? "fill" : "regular"} />
        <span>{n.label}</span>
      </button>
    {/each}
  </nav>

  <main class="body">
    <header class="bar">
      <div class="ai">
        <button class="aiswitch" class:on={app.aiMode} onclick={toggleAi} aria-pressed={app.aiMode}>
          <span class="track"><span class="thumb"></span></span>
          AI mode
        </button>
        <span class="muted small">
          {#if app.aiMode}MyDJ is on the decks, {app.settings.mood === "auto" ? "reading the room" : `${app.settings.mood} mood`}
          {:else if app.timeline}Manual, the set is planned
          {:else}Off{/if}
        </span>
      </div>
      <div class="right">
        {#if ny}<span class="ny small" class:live={ny.live} title="New Year countdown"><span class:mono={ny.live}>{ny.text}</span>{#if ny.live}<span class="muted">{" "}to midnight</span>{/if}</span>{/if}
        {#if app.update}
          {#if app.updateStage === "ready"}
            <button class="upd small" onclick={() => app.updateNow()} disabled={app.playing} title={app.playing ? "Updates when the music stops" : "Close, update and open again"}>Update to {app.update.version}</button>
          {:else if app.updateStage === "fetching" || app.updateStage === "installing"}
            <span class="upd small">{app.updateStage === "installing" ? "Updating" : `Getting MyDJ ${app.update.version}`}</span>
          {:else}
            <button class="upd small" onclick={() => openUrl(app.update!.url)}>MyDJ {app.update.version} is out</button>
          {/if}
        {/if}
        <span class="out small muted"><SpeakerHighIcon size={14} /> {deviceName}</span>
        <span class="eng small" class:up={app.engineUp} title={app.engineError || "AI engine running"}>
          <span class="led"></span>{app.engineUp ? "Engine ready" : "Engine starting"}
        </span>
      </div>
      {#if holiday && app.settings.lights}<Lights still={app.lite} />{/if}
    </header>

    {#if app.view === "deck"}<Deck />
    {:else if app.view === "library"}<Library />
    {:else if app.view === "announce"}<Announce />
    {:else if app.view === "settings"}<Settings />
    {:else}<Addons />{/if}
  </main>
</div>

{#if snowing}<div class="snow" aria-hidden="true"><i class="far"></i><i class="near"></i></div>{/if}
{#if party}<Celebrate year={new Date(season.now).getFullYear()} still={app.lite} />{/if}

{#if app.setupOpen}<AiSetup />{/if}
{#if app.engineSetup}<EngineSetup />{/if}

<div class="toasts" aria-live="polite">
  {#each app.toasts as t (t.id)}
    <div class="toast" class:error={t.kind === "error"}>{t.text}{#if t.count > 1}<span class="n"> x{t.count}</span>{/if}</div>
  {/each}
</div>

<style>
  .shell { height: 100vh; display: grid; grid-template-columns: 76px 1fr; }
  .rail { border-right: 1px solid var(--line); display: flex; flex-direction: column; align-items: center; gap: 6px; padding: 14px 0; }
  .logo { color: var(--accent); margin-bottom: 14px; display: grid; place-items: center; height: 32px; }
  .nav { width: 60px; padding: 9px 0 7px; display: grid; justify-items: center; gap: 4px; border: none; background: none; border-radius: var(--radius); color: var(--muted); font-size: 10px; }
  .nav:hover { color: var(--text); }
  .nav.on { color: var(--text); background: var(--panel); box-shadow: inset 0 0 0 1px var(--line); }
  .nav.on :global(svg) { color: var(--accent); }
  .body { min-width: 0; min-height: 0; display: flex; flex-direction: column; }
  .ny { color: var(--accent); white-space: nowrap; }
  .ny.live { font-size: 13px; }
  .bar { position: relative; height: 56px; flex: none; display: flex; align-items: center; justify-content: space-between; padding: 0 16px 0 20px; border-bottom: 1px solid var(--line); }
  .ai { display: flex; align-items: center; gap: 14px; }
  .aiswitch { display: inline-flex; align-items: center; gap: 10px; border: 1px solid var(--line); background: var(--panel); border-radius: var(--pill); padding: 5px 14px 5px 6px; font-weight: 600; font-size: 13px; }
  .track { width: 34px; height: 20px; border-radius: var(--pill); background: var(--well); position: relative; transition: background 140ms var(--ease-out); }
  .thumb { position: absolute; top: 3px; left: 3px; width: 14px; height: 14px; border-radius: 50%; background: var(--muted); transition: transform 160ms var(--ease-out), background 160ms var(--ease-out); }
  .aiswitch.on { border-color: var(--accent); }
  .aiswitch.on .track { background: var(--accent); }
  .aiswitch.on .thumb { transform: translateX(14px); background: var(--accent-ink); }
  .small { font-size: 12px; }
  .right { display: flex; align-items: center; gap: 18px; }
  .out { display: inline-flex; align-items: center; gap: 6px; max-width: 280px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .upd { border: 1px solid var(--accent); color: var(--accent); background: none; border-radius: 999px; padding: 3px 10px; }
  .eng { display: inline-flex; align-items: center; gap: 7px; color: var(--muted); }
  .led { width: 7px; height: 7px; border-radius: 50%; background: var(--muted); }
  .eng.up .led { background: var(--accent); }
  .toasts { position: fixed; right: 18px; bottom: 18px; display: grid; gap: 8px; z-index: 30; }
  .toast { max-width: 380px; padding: 10px 14px; border-radius: var(--radius-sm); background: var(--panel); border: 1px solid var(--line); font-size: 13px; animation: tin 180ms var(--ease-out); }
  .toast.error { border-color: var(--danger); }
  .toast .n { color: var(--muted); font-variant-numeric: tabular-nums; }
  @keyframes tin { from { opacity: 0; transform: translateY(6px); } }

  /* Snow: two tiled layers of dots sliding down at different speeds, transform only (the GPU
     moves it, nothing is laid out again). Each layer moves by whole tiles, so the loop is seamless. */
  .snow { position: fixed; inset: 0; pointer-events: none; z-index: 20; overflow: hidden; }
  .snow i { position: absolute; left: 0; right: 0; will-change: transform; animation: fall linear infinite; }
  .snow .far {
    left: -283px; top: -1011px; height: calc(100% + 1011px); opacity: 0.4; animation-duration: 52s;
    background-size: 283px 337px;
    background-image:
      radial-gradient(1.0px 1.0px at 77px 202px, #fff 50%, transparent 54%),
      radial-gradient(1.2px 1.2px at 37px 274px, #fff 50%, transparent 54%),
      radial-gradient(0.9px 0.9px at 29px 259px, #fff 50%, transparent 54%),
      radial-gradient(0.9px 0.9px at 44px 222px, #fff 50%, transparent 54%),
      radial-gradient(1.1px 1.1px at 123px 46px, #fff 50%, transparent 54%),
      radial-gradient(1.1px 1.1px at 30px 289px, #fff 50%, transparent 54%),
      radial-gradient(0.9px 0.9px at 114px 322px, #fff 50%, transparent 54%),
      radial-gradient(1.2px 1.2px at 31px 295px, #fff 50%, transparent 54%),
      radial-gradient(1.2px 1.2px at 25px 113px, #fff 50%, transparent 54%);
    --dx: 283px; --fall: 1011px;
  }
  .snow .near {
    left: -419px; top: -922px; height: calc(100% + 922px); opacity: 0.55; animation-duration: 31s;
    background-size: 419px 461px;
    background-image:
      radial-gradient(1.5px 1.5px at 68px 148px, #fff 50%, transparent 54%),
      radial-gradient(1.8px 1.8px at 276px 60px, #fff 50%, transparent 54%),
      radial-gradient(2.0px 2.0px at 286px 417px, #fff 50%, transparent 54%),
      radial-gradient(2.0px 2.0px at 52px 297px, #fff 50%, transparent 54%),
      radial-gradient(2.0px 2.0px at 96px 190px, #fff 50%, transparent 54%),
      radial-gradient(1.6px 1.6px at 364px 32px, #fff 50%, transparent 54%);
    --dx: 419px; --fall: 922px;
  }
  @keyframes fall { to { transform: translate3d(var(--dx), var(--fall), 0); } }
  @media (prefers-reduced-motion: reduce) { .snow { display: none; } }
</style>
