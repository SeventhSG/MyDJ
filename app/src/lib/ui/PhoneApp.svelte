<script lang="ts">
  // The phone app's frame: app bar, the page, a mini player, and the navigation bar (a rail when
  // held sideways). Pages the PC app has too (Settings, Announce) are the same components.
  import { onMount } from "svelte";
  import "../material.css";
  import { app } from "../state.svelte";
  import { phone } from "../phone.svelte";
  import { offline } from "../offline.svelte";
  import { livePlayer } from "../phoneMedia.svelte";
  import { deckAt } from "../phonePlayer";
  import { appSource, vizUi } from "../viz/bridge.svelte";
  import { goBack, onBack } from "../phoneBack";
  import { startHaptics, wantsSaved } from "../phoneNative.svelte";
  import { openPhoneUpdate, phoneUpdate } from "../phoneUpdate.svelte";
  import Library from "../views/Library.svelte";
  import Settings from "../views/Settings.svelte";
  import Announce from "../views/Announce.svelte";
  import Visualizer from "./Visualizer.svelte";
  import PhoneDeck from "./PhoneDeck.svelte";
  import PhoneLibrary from "./PhoneLibrary.svelte";
  import PhoneGate from "./PhoneGate.svelte";
  import PhoneOutput from "./PhoneOutput.svelte";
  import PhoneIntro from "./PhoneIntro.svelte";
  import PhoneTour from "./PhoneTour.svelte";
  import PhoneSound from "./PhoneSound.svelte";
  import PhonePair from "./PhonePair.svelte";
  import PhoneSleep from "./PhoneSleep.svelte";
  import PhoneSheet from "./PhoneSheet.svelte";
  import Soundboard from "./Soundboard.svelte";
  import { boardAt, tempoAt } from "../board";
  import SpeakerHighIcon from "phosphor-svelte/lib/SpeakerHighIcon";
  import { sleep } from "../phoneSleep.svelte";
  import { tour } from "../phoneTour.svelte";
  import MoonIcon from "phosphor-svelte/lib/MoonIcon";
  import OfflineDecks from "./OfflineDecks.svelte";
  import Lights from "./Lights.svelte";
  import PhoneSnow from "./PhoneSnow.svelte";
  import WinterScene from "./WinterScene.svelte";
  import { countdown, season } from "../season.svelte";
  import Logo from "./Logo.svelte";
  import VinylRecordIcon from "phosphor-svelte/lib/VinylRecordIcon";
  import MusicNotesIcon from "phosphor-svelte/lib/MusicNotesIcon";
  import DownloadSimpleIcon from "phosphor-svelte/lib/DownloadSimpleIcon";
  import MegaphoneIcon from "phosphor-svelte/lib/MegaphoneIcon";
  import GearSixIcon from "phosphor-svelte/lib/GearSixIcon";
  import DeviceMobileIcon from "phosphor-svelte/lib/DeviceMobileIcon";
  import DesktopIcon from "phosphor-svelte/lib/DesktopIcon";
  import ArrowLeftIcon from "phosphor-svelte/lib/ArrowLeftIcon";
  import CheckIcon from "phosphor-svelte/lib/CheckIcon";
  import XIcon from "phosphor-svelte/lib/XIcon";
  import PlayIcon from "phosphor-svelte/lib/PlayIcon";
  import PauseIcon from "phosphor-svelte/lib/PauseIcon";
  import SkipForwardIcon from "phosphor-svelte/lib/SkipForwardIcon";
  import SparkleIcon from "phosphor-svelte/lib/SparkleIcon";
  import EjectIcon from "phosphor-svelte/lib/EjectIcon";

  /** The PC is paired and its data is here. Saved decks work without it. */
  let { ready }: { ready: boolean } = $props();

  const NAV = [
    { id: "deck", label: "Playing", icon: VinylRecordIcon },
    { id: "library", label: "Library", icon: MusicNotesIcon },
    { id: "saved", label: "Saved", icon: DownloadSimpleIcon },
    { id: "announce", label: "Announce", icon: MegaphoneIcon },
    { id: "settings", label: "Settings", icon: GearSixIcon },
  ] as const;
  type Tab = (typeof NAV)[number]["id"];
  const ENERGY = [["off", "Any energy"], ["vibe:chill", "Chill"], ["vibe:groove", "Groove"], ["vibe:hype", "Hype"], ["vibe:sad", "Sad"]] as const;

  const tab = $derived<Tab>(offline.open ? "saved" : app.view === "visuals" || app.view === "addons" || app.view === "remix" ? "deck" : app.view);
  function go(t: Tab) {
    manage = false;
    offline.open = t === "saved";
    if (t !== "saved") app.view = t;
  }
  // Anything that moves the app to another view (starting a set does) leaves the saved decks.
  let seen = app.view;
  $effect(() => { if (app.view !== seen) { seen = app.view; offline.open = false; } });

  // The holiday theme. Light visuals keep the snow lying and the lights on, but nothing moves.
  const holiday = $derived(app.themeNow() === "holiday");
  const still = $derived(app.settings.visuals === "light");
  const lights = $derived(holiday && app.settings.lights && !vizUi.immersive);
  const winter = $derived(holiday && app.settings.snow);
  const ny = $derived(holiday && app.settings.newYear ? countdown(season.now) : null);

  let wide = $state(innerWidth > 640);
  let output = $state(false);
  let manage = $state(false);
  let napping = $state(false);
  let pads = $state(false);
  let intro = $state(true);
  let lineEl = $state<HTMLElement>();

  // Reset asks once, as on the PC: a second tap within 4 s clears the decks.
  let armed = $state(false);
  let armTimer: ReturnType<typeof setTimeout> | undefined;
  function reset() {
    clearTimeout(armTimer);
    if (!armed) { armed = true; armTimer = setTimeout(() => (armed = false), 4000); return; }
    armed = false;
    void app.resetDecks();
  }

  const player = $derived(offline.current ? offline : livePlayer);
  const song = $derived(deckAt(player.timeline, player.t));
  // The song that leads, which the sound pads keep time with, as on the PC's deck.
  const lead = $derived.by(() => {
    if (!pads) return null;
    const { left: l, right: r } = boardAt(app.timeline, app.t);
    return (l.playing && (!r.playing || l.values.gain >= r.values.gain) ? l : r.playing ? r : l).deck;
  });
  const title = $derived(tab === "deck" ? (offline.current?.name ?? "MyDJ") : manage ? "Playlists" : NAV.find((n) => n.id === tab)!.label);
  const where = $derived(phone.status !== "live" ? "No PC" : phone.switching ? "Moving" : phone.mode === "remote" ? "PC" : phone.listening ? "This phone" : "Sound off");

  $effect(() => { if (tab !== "deck" || manage) return onBack(() => { if (manage) manage = false; else go("deck"); }); });
  $effect(() => { if (app.setupOpen) return onBack(() => { if (!app.preparing) app.setupOpen = false; }); });

  /** A theme colour as #rrggbb, for Android's strips behind the clock and the gesture bar. */
  function hex(el: Element): string {
    const c = document.createElement("canvas").getContext("2d", { willReadFrequently: true })!;
    c.fillStyle = getComputedStyle(el).backgroundColor;
    c.fillRect(0, 0, 1, 1);
    return "#" + [...c.getImageData(0, 0, 1, 1).data].slice(0, 3).map((v) => v.toString(16).padStart(2, "0")).join("");
  }
  let painted = false;   // the opening keeps the splash colour there first
  function strips() {
    const native = (window as unknown as { MyDJApp?: { bars?(top: string, bottom: string): void } }).MyDJApp;
    if (!painted || !native?.bars || !lineEl) return;
    native.bars(hex(document.body), hex(wide || tour.open ? document.body : lineEl));
  }
  $effect(() => { void wide; void tour.open; strips(); });

  onMount(() => {
    const root = document.documentElement.classList;
    root.add("phone");
    (window as unknown as { mydjBack?: () => boolean }).mydjBack = goBack;
    window.addEventListener("mydj-theme", strips);
    strips();
    const still = startHaptics();
    const saved = (e: Event) => { if ((e as CustomEvent).detail === "open") go("saved"); };
    window.addEventListener("mydj-save", saved);
    if (wantsSaved()) go("saved");
    return () => { still(); window.removeEventListener("mydj-save", saved); root.remove("phone"); window.removeEventListener("mydj-theme", strips); };
  });
</script>

<svelte:window onresize={() => (wide = innerWidth > 640)} />

<div class="papp" class:wide>
  <div class="page">
      <header class:lit={lights}>
        {#if manage}<button class="ib" onclick={() => (manage = false)} aria-label="Back"><ArrowLeftIcon size={24} /></button>
        {:else if tab === "deck" && !offline.current}<span class="logo" data-mark><Logo size={26} />{#if holiday}<svg class="santa" viewBox="0 0 30 22" aria-hidden="true"><path class="felt" d="M4 16 Q5 3 17 2 Q24 2 27 11 Q22 8 20 9 Q23 12 24 16Z" /><rect class="fur" x="1" y="14.500" width="25" height="6" rx="3" /><circle class="fur" cx="27" cy="12" r="2.800" /></svg>{/if}</span>{/if}
        <h1>{title}{#if ny && tab === "deck"}<small class:mono={ny.live}>{ny.text}</small>{/if}</h1>
        {#if song && tab === "deck"}
          {#if sleep.mode}<button class="outchip" onclick={() => (napping = true)} aria-label={`Sleep timer, ${sleep.label}`}><MoonIcon size={20} weight="fill" />{sleep.label}</button>
          {:else}<button class="ib" onclick={() => (napping = true)} aria-label="Sleep timer"><MoonIcon size={24} /></button>{/if}
        {/if}
        {#if tab === "deck" && offline.current}
          <button class="ib" onclick={() => offline.close()} aria-label="Close this saved deck"><XIcon size={24} /></button>
        {:else if ready}
          <button class="outchip" onclick={() => (output = true)} aria-label={`Play on, now ${where}`}>
            {#if phone.mode === "remote"}<DesktopIcon size={20} />{:else}<DeviceMobileIcon size={20} />{/if}{where}
          </button>
        {/if}
        {#if lights}<Lights N={16} {still} />{/if}
      </header>
    {#if phoneUpdate.version}
      <div class="upd"><button onclick={openPhoneUpdate}><strong>Version {phoneUpdate.version} is out</strong><span>Tap to get it</span></button><button class="ib" onclick={() => (phoneUpdate.version = "")} aria-label="Hide until the next start"><XIcon size={20} /></button></div>
    {/if}

    <main>
      {#if tab === "saved"}<OfflineDecks onplay={() => go("deck")} />
      {:else if tab === "deck" && offline.current}<PhoneDeck p={offline} {winter} {still} />
      {:else if !ready && tab === "settings"}<div class="alone"><section><h2>Pair with your PC</h2><p>On the PC, open Settings, Phone, and press Pair a phone.</p><PhonePair onpaired={() => go("deck")} /></section><PhoneSound /></div>
      {:else if !ready}<PhoneGate onsaved={() => go("saved")} />
      {:else if tab === "library"}
        {#if manage}<Library />{:else}<PhoneLibrary onmanage={() => (manage = true)} />{/if}
      {:else if tab === "announce"}<Announce />
      {:else if tab === "settings"}<Settings />
      {:else if app.view === "visuals"}<Visualizer source={appSource} mobile />
      {:else if app.timeline}
        <PhoneDeck p={livePlayer} {winter} {still}>
          {#snippet action()}<button class="save" onclick={() => go("saved")} aria-label="Save this set to the phone"><DownloadSimpleIcon size={24} /></button>{/snippet}
          {#snippet chips()}
            <div class="chips" role="group" aria-label="What MyDJ plays next">
              <button class="mchip" aria-pressed={app.aiMode} onclick={() => (app.aiMode = !app.aiMode)}>{#if app.aiMode}<CheckIcon size={18} weight="bold" />{/if}AI DJ</button>
              <button class="mchip" onclick={() => (pads = true)}><SpeakerHighIcon size={18} />Sounds</button>
              <i></i>
              {#each ENERGY as [v, name] (v)}<button class="mchip" aria-pressed={app.focus === v} onclick={() => void app.setFocus(v)}>{#if app.focus === v}<CheckIcon size={18} weight="bold" />{/if}{name}</button>{/each}
              <i></i>
              <button class="mchip" aria-pressed={armed} onclick={reset}><EjectIcon size={18} />{armed ? "Tap again to clear" : "Reset decks"}</button>
            </div>
          {/snippet}
        </PhoneDeck>
      {:else}
        <div class="start">
          <div class="disc" class:winter><Logo size={winter ? 112 : 148} />{#if winter}<WinterScene {still} bank />{/if}</div>
          <h2>Start a set</h2>
          <p>Pick a mood and MyDJ mixes your songs into one set, or choose the songs yourself.</p>
          <button class="btn primary" data-snow onclick={() => (app.setupOpen = true)}><SparkleIcon size={20} weight="fill" />Start the AI DJ</button>
          <button class="btn" onclick={() => go("library")}>Choose songs</button>
        </div>
      {/if}
    </main>

    {#if song && tab !== "deck"}
      <div class="mini" data-snow>
        <button class="mt" onclick={() => go("deck")}><span class="mlogo"><Logo size={24} /></span><span><strong>{song.title}</strong><span>{!player.playing ? "Paused" : offline.current ? "Saved deck" : phone.mode === "remote" ? "On the PC speakers" : phone.listening ? "On this phone" : "Sound off on this phone"}</span></span></button>
        <button class="ib" onclick={() => player.toggle()} aria-label={player.playing ? "Pause" : "Play"}>{#if player.playing}<PauseIcon size={26} weight="fill" />{:else}<PlayIcon size={26} weight="fill" />{/if}</button>
        <button class="ib" onclick={() => player.skip(1)} aria-label="Next song"><SkipForwardIcon size={24} weight="fill" /></button>
        <i style:transform={`scaleX(${Math.max(0, Math.min(1, (player.t - song.start) / Math.max(1, song.end - song.start)))})`}></i>
      </div>
    {/if}
  </div>

  {#if !vizUi.immersive}
    <nav bind:this={lineEl} data-snow aria-label="Pages">
      {#each NAV as n (n.id)}
        <button aria-current={tab === n.id ? "page" : undefined} onclick={() => go(n.id)}>
          <span class="pill"><n.icon size={24} weight={tab === n.id ? "fill" : "regular"} /></span>{n.label}
        </button>
      {/each}
    </nav>
  {/if}
</div>
{#if winter && !vizUi.immersive}{#key still}<PhoneSnow {still} />{/key}{/if}
{#if output}<PhoneOutput onclose={() => (output = false)} />{/if}
{#if pads}<PhoneSheet title="Sounds" onclose={() => (pads = false)}><Soundboard touch deck={lead} beat={lead ? 60 / (tempoAt(lead, app.t) * app.outputSpeed) : 0.5} /></PhoneSheet>{/if}
{#if napping}<PhoneSleep onclose={() => (napping = false)} />{/if}
{#if tour.open}<PhoneTour />{/if}
{#if intro}<PhoneIntro onpaint={() => { painted = true; strips(); }} ondone={() => (intro = false)} />{/if}

<style>
  .papp { height: 100dvh; display: flex; flex-direction: column; background: var(--bg); font-size: 14px;
    padding: env(safe-area-inset-top) env(safe-area-inset-right) env(safe-area-inset-bottom) env(safe-area-inset-left); }
  .page { flex: 1; min-width: 0; min-height: 0; display: flex; flex-direction: column; }
  main { flex: 1; min-height: 0; min-width: 0; display: flex; flex-direction: column; }

  header { position: relative; flex: none; height: 64px; display: flex; align-items: center; gap: 12px; padding: 0 16px 0 20px; }
  header h1 { flex: 1; min-width: 0; margin: 0; font-size: 22px; font-weight: 600; letter-spacing: -0.02em; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .logo { position: relative; color: var(--accent); display: grid; }
  .santa { position: absolute; left: -9px; top: -11px; width: 27px; transform: rotate(-16deg); }
  .felt { fill: var(--berry); }
  .fur { fill: var(--snow); }
  header.lit { margin-bottom: 16px; }
  h1 small { display: block; margin-top: -2px; font-size: 13px; font-weight: 500; letter-spacing: 0; color: var(--text-2); }
  .ib { flex: none; width: 48px; height: 48px; display: grid; place-items: center; border: 0; border-radius: 50%; background: none; color: var(--text); }
  .ib:active { background: var(--s3); }
  header .ib:first-child { margin-left: -14px; }
  .outchip { height: 40px; display: flex; align-items: center; gap: 8px; padding: 0 16px 0 12px; border: 0; border-radius: 20px; background: var(--s2); color: var(--text); font-size: 14px; font-weight: 600; white-space: nowrap; }

  .upd { flex: none; display: flex; align-items: center; margin: 0 16px 12px; padding-right: 4px; border-radius: 16px; background: var(--tonal); color: var(--on-tonal); }
  .upd button:first-child { flex: 1; display: grid; min-height: 60px; align-content: center; padding: 0 20px; border: 0; background: none; text-align: left; }
  .upd strong { font-weight: 600; }

  nav { flex: none; height: 72px; display: flex; padding: 0 4px; background: var(--s1); }
  nav button { flex: 1; min-width: 0; display: grid; justify-items: center; align-content: center; gap: 4px; padding: 0; border: 0; background: none; color: var(--text-2); font-size: 12px; font-weight: 500; }
  .pill { width: 58px; height: 32px; display: grid; place-items: center; border-radius: 16px; transition: background 160ms var(--ease-out); }
  nav button[aria-current] { color: var(--text); font-weight: 600; }
  nav button[aria-current] .pill { background: var(--tonal); color: var(--on-tonal); }
  nav button:active .pill { background: var(--s3); }

  .wide.papp { flex-direction: row-reverse; }
  .wide nav { height: auto; width: 84px; flex-direction: column; padding: 8px 0; }
  .wide header { height: 56px; }

  .mini { flex: none; position: relative; overflow: hidden; display: flex; align-items: center; height: 64px; margin: 0 8px 8px; padding: 0 4px 0 8px; border-radius: 18px; background: var(--s3); }
  .mt { flex: 1; min-width: 0; height: 100%; display: flex; align-items: center; gap: 12px; padding: 0; border: 0; background: none; text-align: left; }
  .mt > span:last-child { min-width: 0; display: grid; }
  .mlogo { flex: none; width: 48px; height: 48px; display: grid; place-items: center; border-radius: 12px; background: var(--tonal); color: var(--accent); }
  .mt strong { font-size: 15px; font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .mt span span { font-size: 13px; color: var(--text-2); }
  .mini i { position: absolute; left: 0; right: 0; bottom: 0; height: 3px; background: var(--accent); transform-origin: left; }

  .papp :global(.chips) { flex: none; display: flex; gap: 8px; align-items: center; overflow-x: auto; padding: 0 16px; }
  .papp :global(.chips i) { flex: none; width: 1px; height: 20px; background: var(--outline); }
  .papp :global(.mchip) { flex: none; height: 40px; display: inline-flex; align-items: center; gap: 8px; padding: 0 16px; border: 1px solid var(--outline); border-radius: 20px; background: none; color: var(--text); font-size: 14px; font-weight: 500; white-space: nowrap; }
  .papp :global(.mchip[aria-pressed="true"]) { border-color: transparent; background: var(--tonal); color: var(--on-tonal); }
  .save { flex: none; width: 52px; height: 52px; display: grid; place-items: center; border: 0; border-radius: 50%; background: var(--s2); color: var(--text); }

  .alone { flex: 1; min-height: 0; overflow-y: auto; display: grid; align-content: start; gap: 12px; padding: 4px 16px 24px; }

  .alone section { display: grid; gap: 12px; padding: 20px; border-radius: 24px; background: var(--s1); }
  .alone h2 { margin: 0; font-size: 16px; font-weight: 600; }
  .alone p { margin: 0; font-size: 14px; line-height: 1.5; color: var(--text-2); }

  .start { flex: 1; min-height: 0; overflow-y: auto; display: flex; flex-direction: column; justify-content: flex-end; gap: 12px; padding: 16px 24px 24px; }
  .disc { flex: 1; min-height: 170px; display: grid; place-items: center; color: var(--accent); }
  .disc.winter { position: relative; margin: 0 -24px; padding-bottom: 104px; overflow: hidden; }
  @media (max-height: 500px) { .disc.winter { min-height: 124px; padding: 0; } .disc.winter > :global(svg:first-child) { display: none; } }
  .start h2 { margin: 0; font-size: 32px; font-weight: 600; letter-spacing: -0.03em; line-height: 1.15; }
  .start p { margin: 0 0 12px; font-size: 16px; color: var(--text-2); line-height: 1.5; max-width: 36ch; }
  .start .btn { height: 56px; border-radius: 28px; font-size: 16px; }
</style>
