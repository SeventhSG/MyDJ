<script lang="ts">
  import { onMount } from "svelte";
  import { app } from "$lib/state.svelte";
  import Deck from "$lib/views/Deck.svelte";
  import Library from "$lib/views/Library.svelte";
  import Settings from "$lib/views/Settings.svelte";
  import Addons from "$lib/views/Addons.svelte";
  import { badges } from "$lib/addonPages.svelte";
  import Remix from "$lib/views/Remix.svelte";
  import { remix } from "$lib/remix.svelte";
  import IntersectIcon from "phosphor-svelte/lib/IntersectIcon";
  import Announce from "$lib/views/Announce.svelte";
  import MegaphoneIcon from "phosphor-svelte/lib/MegaphoneIcon";
  import Lights from "$lib/ui/Lights.svelte";
  import Visualizer from "$lib/ui/Visualizer.svelte";
  import { appSource, startVizHost, vizUi } from "$lib/viz/bridge.svelte";
  import ApertureIcon from "phosphor-svelte/lib/ApertureIcon";
  import Celebrate from "$lib/ui/Celebrate.svelte";
  import { season, countdown, celebrating, startSeasonClock } from "$lib/season.svelte";
  import MidnightShow from "$lib/ui/MidnightShow.svelte";
  import { midnight, startMidnight, stopMidnight } from "$lib/viz/midnight.svelte";
  import ClipMaker from "$lib/ui/ClipMaker.svelte";
  import GetSongs from "$lib/ui/GetSongs.svelte";
  import AiSetup from "$lib/views/AiSetup.svelte";
  import EngineSetup from "$lib/views/EngineSetup.svelte";
  import DownloadBar from "$lib/ui/DownloadBar.svelte";
  import DeckJobBar from "$lib/ui/DeckJobBar.svelte";
  import Logo from "$lib/ui/Logo.svelte";
  import { openUrl } from "@tauri-apps/plugin-opener";
  import VinylRecordIcon from "phosphor-svelte/lib/VinylRecordIcon";
  import BooksIcon from "phosphor-svelte/lib/BooksIcon";
  import PuzzlePieceIcon from "phosphor-svelte/lib/PuzzlePieceIcon";
  import GearSixIcon from "phosphor-svelte/lib/GearSixIcon";
  import SpeakerHighIcon from "phosphor-svelte/lib/SpeakerHighIcon";
  import XIcon from "phosphor-svelte/lib/XIcon";
  import DeviceMobileIcon from "phosphor-svelte/lib/DeviceMobileIcon";
  import { onPhone, phone } from "$lib/phone.svelte";
  import { remote } from "$lib/engine";
  import PhoneApp from "$lib/ui/PhoneApp.svelte";
  import { host } from "$lib/link/host.svelte";
  import { startPhoneMedia } from "$lib/phoneMedia.svelte";
  import { offline } from "$lib/offline.svelte";
  import { checkPhoneUpdate } from "$lib/phoneUpdate.svelte";

  // Phone mode: the deck shows once the PC took the pairing key.
  // Dev only: ?phone=demo shows the phone layout with the demo data, for checking layouts.
  const phoneDemo = import.meta.env.DEV && typeof location !== "undefined"
    && new URLSearchParams(location.search).get("phone") === "demo";
  let booted = $state(!onPhone || phoneDemo);

  onMount(async () => {
    if (onPhone && !phoneDemo) {
      app.dress();
      startSeasonClock();
      const ready = phone.install();
      // Saved decks and the lock screen work before, and without, a PC.
      await offline.start();
      startPhoneMedia();
      void checkPhoneUpdate();
      await ready;
      phone.whenBack(() => { void app.resync(); void offline.resume(); });
      void offline.resume();
      booted = true;
    } else if (import.meta.env.DEV && !("__TAURI_INTERNALS__" in window)) {
      (await import("$lib/demo/mock")).installDemo();
      if (phoneDemo) { phone.status = "live"; phone.features = ["mode", "offline"]; void offline.start(); }
    }
    await app.init();
    startSeasonClock();
    if (!onPhone) startMidnight(app);
    // Phone mode on the PC: keep the link for phones open (it does nothing while turned off).
    if ("__TAURI_INTERNALS__" in window && !onPhone && !import.meta.env.VITEST) { void host.start(); startVizHost(); void badges.start(); }
  });

  // Once opened, the Addons view stays: a half-written answer in an addon's page is not lost
  // when the DJ looks at the decks.
  let addonsSeen = $state(false);
  $effect(() => { if (app.view === "addons") addonsSeen = true; });

  const NAV = [
    { id: "deck", label: "Decks", icon: VinylRecordIcon },
    { id: "library", label: "Library", icon: BooksIcon },
    { id: "remix", label: "Remix", icon: IntersectIcon },
    { id: "visuals", label: "Visuals", icon: ApertureIcon },
    { id: "announce", label: "Announce", icon: MegaphoneIcon },
    { id: "addons", label: "Addons", icon: PuzzlePieceIcon },
    { id: "settings", label: "Settings", icon: GearSixIcon },
  ] as const;

  function toggleAi() {
    if (app.aiMode) app.aiMode = false;
    else if (app.timeline) app.aiMode = true;
    else app.setupOpen = true;
  }

  // Desktop behaviour: no browser menu on right click (text fields keep theirs), no page zoom.
  function onMenu(e: MouseEvent) {
    const el = e.target as HTMLElement;
    if (!el.closest("input, textarea, [contenteditable]")) e.preventDefault();
  }
  function onWheel(e: WheelEvent) { if (e.ctrlKey) e.preventDefault(); }

  function onKey(e: KeyboardEvent) {
    if (e.ctrlKey && ["=", "+", "-", "0"].includes(e.key)) { e.preventDefault(); return; }
    const tag = (e.target as HTMLElement)?.tagName;
    // A focused button already toggles on Space by itself; handling it here too would pause and resume at once.
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || tag === "BUTTON") return;
    if (e.code === "Space" && app.view === "remix" && remix.now && !app.playing) { e.preventDefault(); void remix.toggle_play(); return; }
    if (e.code === "Space" && app.timeline) { e.preventDefault(); app.togglePause(); }
  }

  // Snow with the holiday theme: never over a playing deck (it would fight the waveforms for
  // attention and frames), never with light visuals, and never for reduced motion (see the CSS).
  const holiday = $derived(app.themeNow() === "holiday");
  const snowing = $derived(!onPhone && holiday && app.settings.snow && !app.lite && app.view !== "visuals" && !(app.view === "deck" && app.playing));
  const ny = $derived(holiday && app.settings.newYear ? countdown(season.now) : null);
  // The midnight show brings its own confetti to the visuals; over the decks the banner does it.
  const party = $derived(midnight.phase === "show" ? app.view !== "visuals" && Date.now() - midnight.at < 22_000 + 0 * season.now
    : holiday && app.settings.newYear && celebrating(season.now) && midnight.phase === "off" && app.view !== "visuals");

  const deviceName = $derived(app.devices.find((d) => d.id === app.settings.device)?.name ?? "System default");
</script>

<svelte:window onkeydown={onKey} oncontextmenu={onMenu} onwheel={onWheel} />

{#if onPhone}<PhoneApp ready={booted && phone.status !== "pair"} />{:else}
<div class="shell">
  <header class="bar">
    <div class="brand" role="img" aria-label="MyDJ">
      <Logo size={22} />
      <span class="word">MyDJ</span>
    </div>
    <nav class="tabs" aria-label="Views">
      {#each NAV as n}
        <button class="tab" class:on={app.view === n.id} onclick={() => (app.view = n.id)} aria-label={n.label} aria-current={app.view === n.id ? "page" : undefined}>
          <n.icon size={15} weight={app.view === n.id ? "fill" : "regular"} />
          <span>{n.label}</span>
          {#if n.id === "remix"}<span class="beta">Beta</span>{/if}
          {#if n.id === "addons" && badges.total}<b class="badge" aria-label="{badges.total} waiting">{badges.total}</b>{/if}
        </button>
      {/each}
    </nav>
    <div class="ai">
      <button class="aiswitch" class:on={app.aiMode} onclick={toggleAi} aria-pressed={app.aiMode}>
        <span class="tg"></span>
        AI DJ
      </button>
      <span class="aistate">
        {#if app.aiMode}On the decks, {app.timeline?.custom_energy ? "following your timeline" : app.settings.mood === "auto" ? "reading the room" : `${app.settings.mood} mood`}
        {:else if app.timeline}Manual, the set is planned
        {:else}Off{/if}
      </span>
    </div>
    <div class="right">
      {#if ny}<span class="ny" class:live={ny.live} title="New Year countdown"><span class:mono={ny.live}>{ny.text}</span>{#if ny.live}<span class="muted">{" "}to midnight</span>{/if}</span>{/if}
      {#if midnight.armed && midnight.phase === "off"}
        <button class="btn sm" onclick={stopMidnight} title="At 00:00, if a set is playing: a countdown, the sub drop and fireworks. Click to turn it off for tonight.">Stop midnight show</button>
      {/if}
      {#if app.update}
        {#if app.updateStage === "ready"}
          <button class="btn sm upd" onclick={() => app.updateNow()} disabled={app.playing} title={app.playing ? "Updates when the music stops" : "Close, update and open again"}>Update to {app.update.version}</button>
        {:else if app.updateStage === "fetching" || app.updateStage === "installing"}
          <span class="upd-text">{app.updateStage === "installing" ? "Updating" : `Getting MyDJ ${app.update.version}`}</span>
        {:else}
          <button class="btn sm upd" onclick={() => openUrl(app.update!.url)}>MyDJ {app.update.version} is out</button>
        {/if}
      {/if}
      {#if app.phoneOnAir || app.pcMuted}
        <span class="out on-phone"><DeviceMobileIcon size={14} /> <span>{app.phoneOnAir ? "Playing on a phone" : "PC speakers off"}</span></span>
        {#if app.pcMuted}<button class="btn sm" onclick={() => remote.pcSpeakers(true)}>Play here too</button>{/if}
      {:else}
        <span class="out" title="Output device"><SpeakerHighIcon size={14} /> <span>{deviceName}</span></span>
      {/if}
      <span class="eng" class:up={app.engineUp} title={app.engineError || "AI engine running"}>
        <span class="led"></span>{app.engineUp ? "Engine ready" : "Engine starting"}
      </span>
    </div>
    {#if holiday && app.settings.lights}<Lights still={app.lite} />{/if}
  </header>

  <main class="body">
    <!-- An error on one page stays on that page: the tabs and the music go on. -->
    {#key app.view}
      <svelte:boundary onerror={(e) => console.error(`${app.view}:`, e)}>
        {#if app.view === "deck"}<Deck />
        {:else if app.view === "library"}<Library />
        {:else if app.view === "remix"}<Remix />
        {:else if app.view === "visuals"}<Visualizer source={appSource} />
        {:else if app.view === "announce"}<Announce />
        {:else if app.view === "settings"}<Settings />{/if}
        {#snippet failed(error, reset)}
          <div class="broken" role="alert">
            <h1>This page could not be shown</h1>
            <p>The music is not affected, and the other tabs still work.</p>
            <p class="mono small">{(error instanceof Error ? error.message : String(error)).split("\n")[0].slice(0, 200)}</p>
            <button class="btn primary" onclick={reset}>Try again</button>
          </div>
        {/snippet}
      </svelte:boundary>
    {/key}
    {#if addonsSeen}<div class="keep" hidden={app.view !== "addons"}><Addons /></div>{/if}
  </main>
</div>
{/if}
{#if snowing}<div class="snow" aria-hidden="true"><i class="far"></i><i class="near"></i></div>{/if}
{#if party}<Celebrate year={new Date(season.now).getFullYear()} still={onPhone ? app.settings.visuals === "light" : app.lite} />{/if}

{#if !onPhone}<MidnightShow visuals={app.view === "visuals"} full={vizUi.immersive} onvisuals={() => (app.view = "visuals")} />{/if}
{#if app.setupOpen}<AiSetup />{/if}
{#if app.getSongs}<GetSongs />{/if}
{#if app.clip}{#key app.clip}<ClipMaker want={app.clip} />{/key}{/if}
{#if app.engineSetup}<EngineSetup />{/if}
{#if app.bgDownload && !onPhone}<DownloadBar />{/if}
{#if (app.deckJob || app.deckResult) && !onPhone}<DeckJobBar />{/if}

<div class="toasts" class:phone={onPhone} aria-live="polite">
  {#each app.toasts as t (t.id)}
    <div class="toast" class:error={t.kind === "error"}>{t.text}{#if t.count > 1}<span class="n"> x{t.count}</span>{/if}{#if t.undo}<button class="undo" onclick={() => { t.undo?.(); app.toasts = app.toasts.filter((x) => x.id !== t.id); }}>Undo</button>{/if}</div>
  {/each}
</div>

<style>
  .shell { height: 100vh; height: 100dvh; display: grid; grid-template-rows: 44px minmax(0, 1fr); }
  .out.on-phone { color: var(--accent); }
  /* A phone held upright: keep the views and the AI switch, drop what does not fit. */
  @media (max-width: 640px) {
    .bar { gap: 6px; padding: 0 6px; }
    .word, .right .out, .eng span:not(.led) { display: none; }
    .eng { font-size: 0; }
    .tab { padding: 0 9px; }
    .ai { padding-left: 8px; }
  }
  .body { min-width: 0; min-height: 0; display: flex; flex-direction: column; }

  /* The header: brand, the views as tabs, the AI switch, then status on the right. */
  .bar { position: relative; display: flex; align-items: stretch; gap: 16px; padding: 0 12px; background: var(--panel); border-bottom: 1px solid var(--line); min-width: 0; }
  .brand { display: flex; align-items: center; gap: 8px; color: var(--accent); padding-right: 4px; }
  .word { font-size: 15px; font-weight: 700; letter-spacing: -0.03em; color: var(--text); }
  .tabs { display: flex; align-items: stretch; gap: 2px; }
  .tab {
    position: relative; display: flex; align-items: center; gap: 8px; padding: 0 12px; border: 0; background: none;
    color: var(--muted); font-size: 13px; font-weight: 500; transition: color 120ms var(--ease-out);
  }
  .tab:hover { color: var(--text); }
  .tab.on { color: var(--text); }
  /* The on-air line: the one accent mark that says "this is where you are". */
  .tab.on::after { content: ""; position: absolute; left: 10px; right: 10px; bottom: -1px; height: 2px; border-radius: 2px 2px 0 0; background: var(--accent); }
  .tab.on :global(svg) { color: var(--accent); }

  .badge { min-width: 18px; padding: 0 5px; border-radius: 9px; background: var(--accent); color: var(--accent-ink); font-size: 11px; font-weight: 700; line-height: 18px; text-align: center; }
  .beta { padding: 0 5px; border-radius: var(--radius-sm); box-shadow: inset 0 0 0 1px var(--line-hi); color: var(--muted); font-size: 10px; line-height: 16px; }
  .keep { flex: 1; min-height: 0; display: flex; flex-direction: column; }
  .keep[hidden] { display: none; }

  .ai { display: flex; align-items: center; gap: 12px; padding-left: 16px; border-left: 1px solid var(--line); margin: 8px 0; min-width: 0; }
  .aiswitch { display: inline-flex; align-items: center; gap: 8px; height: 28px; padding: 0 10px 0 6px; border: 1px solid var(--line-hi); background: var(--raise); border-radius: var(--radius-sm); font-size: 12px; font-weight: 600; color: var(--text); white-space: nowrap; }
  .aiswitch:hover { border-color: var(--muted); }
  .aistate { font-size: 12px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .aiswitch.on + .aistate { color: var(--text-2); }

  .right { margin-left: auto; display: flex; align-items: center; gap: 16px; font-size: 12px; min-width: 0; }
  .ny { color: var(--accent); white-space: nowrap; }
  .upd { border-color: color-mix(in oklab, var(--accent) 55%, var(--line)); color: var(--text); }
  .upd-text { color: var(--text-2); white-space: nowrap; }
  .out { display: inline-flex; align-items: center; gap: 6px; color: var(--muted); max-width: 240px; min-width: 0; }
  .out span { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .eng { display: inline-flex; align-items: center; gap: 8px; color: var(--muted); white-space: nowrap; }
  .led { width: 6px; height: 6px; border-radius: 50%; background: var(--muted); }
  .eng.up .led { background: #5ad17a; box-shadow: 0 0 0 2px color-mix(in oklab, #5ad17a 20%, transparent); }
  @media (max-width: 1280px) { .out, .aistate { display: none; } .tab span { display: none; } .tab { padding: 0 12px; } }
  .toasts { position: fixed; right: 16px; bottom: 16px; display: grid; gap: 8px; z-index: 30; }
  /* On the phone: above the bottom bar and inside the screen's safe edges. */
  .toasts.phone { z-index: 95; left: 16px; right: 16px; bottom: calc(88px + env(safe-area-inset-bottom)); justify-items: center; }
  .toasts.phone .toast { max-width: 100%; padding: 14px 18px; border: 0; border-radius: 14px; background: var(--text); color: var(--bg); font-size: 14px; }
  .toast { max-width: 380px; padding: 10px 14px; border-radius: var(--radius-sm); background: var(--raise); border: 1px solid var(--line-hi); box-shadow: 0 8px 24px #0008; font-size: 13px; animation: tin 180ms var(--ease-out); }
  .toast.error { border-color: color-mix(in oklab, var(--danger) 60%, var(--line)); }
  .toast .undo { margin-left: 10px; padding: 0 2px; border: 0; background: none; font-weight: 600; text-decoration: underline; text-underline-offset: 3px; }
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
  .broken { place-self: center; margin: auto; max-width: 440px; padding: 24px; display: grid; gap: 10px; justify-items: start; }
  .broken h1 { font-size: 18px; margin: 0; }
  .broken p { margin: 0; color: var(--text-2); overflow-wrap: anywhere; }
</style>
