<script lang="ts">
  import { onMount } from "svelte";
  import { app } from "$lib/state.svelte";
  import Deck from "$lib/views/Deck.svelte";
  import Library from "$lib/views/Library.svelte";
  import Settings from "$lib/views/Settings.svelte";
  import Addons from "$lib/views/Addons.svelte";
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
  });

  const NAV = [
    { id: "deck", label: "Decks", icon: VinylRecordIcon },
    { id: "library", label: "Library", icon: BooksIcon },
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
    </header>

    {#if app.view === "deck"}<Deck />
    {:else if app.view === "library"}<Library />
    {:else if app.view === "settings"}<Settings />
    {:else}<Addons />{/if}
  </main>
</div>

{#if app.setupOpen}<AiSetup />{/if}
{#if app.engineSetup}<EngineSetup />{/if}

<div class="toasts" aria-live="polite">
  {#each app.toasts as t (t.id)}
    <div class="toast" class:error={t.kind === "error"}>{t.text}</div>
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
  .bar { height: 56px; flex: none; display: flex; align-items: center; justify-content: space-between; padding: 0 16px 0 20px; border-bottom: 1px solid var(--line); }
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
  @keyframes tin { from { opacity: 0; transform: translateY(6px); } }
</style>
