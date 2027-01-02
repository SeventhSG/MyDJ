<script lang="ts">
  import { rearmMidnight } from "../viz/midnight.svelte";
  import Creativity from "../ui/Creativity.svelte";
  import Equalizer from "../ui/Equalizer.svelte";
  import { isMac, KEY_STORE, OWN_VOICE } from "../platform";
  import { app } from "../state.svelte";
  import { engine } from "../engine";
  import { THEMES } from "../themes";
  import ArrowsClockwiseIcon from "phosphor-svelte/lib/ArrowsClockwiseIcon";
  import type { TtsProvider } from "../state.svelte";
  import type { EdgeVoice } from "../engine";
  import { languages, voiceLabel, voiceParts, voicePlace } from "../voices";
  import { checkUpdate, currentVersion } from "../update";
  import { open as pickFolder } from "@tauri-apps/plugin-dialog";
  import { openUrl } from "@tauri-apps/plugin-opener";
  import PhoneSettings from "../ui/PhoneSettings.svelte";
  import CacheSettings from "../ui/CacheSettings.svelte";
  import YtSignIn from "../ui/YtSignIn.svelte";
  import { onPhone, phone } from "../phone.svelte";

  const ISSUES = "https://github.com/SeventhSG/MyDJ/issues/new";
  let version = $state("");
  let updMsg = $state("");
  let checking = $state(false);
  currentVersion().then((v) => (version = v));

  async function checkNow() {
    checking = true;
    updMsg = "";
    try {
      app.update = await checkUpdate();
      updMsg = app.update ? "" : "You have the latest version.";
      void app.autoUpdate();
    } catch {
      updMsg = "Could not reach GitHub. Check the connection and try again.";
    }
    checking = false;
  }

  async function report() {
    await engine.openLogs().catch((e) => app.toast(String(e), "error"));
    await openUrl(ISSUES).catch(() => {});
  }

  const PROVIDERS: { id: TtsProvider; name: string; note: string; key: boolean }[] = [
    { id: "edge", name: "Microsoft online voices (free)", note: `Natural voices in about 75 languages. Needs internet; offline, text in Latin letters falls back to the ${OWN_VOICE}.`, key: false },
    { id: "windows", name: `${OWN_VOICE} (offline)`, note: isMac ? "Always works, no internet." : "Always works, no internet. English only on most PCs: it cannot read Cyrillic.", key: false },
    { id: "openai", name: "OpenAI speech API", note: "Your own OpenAI API key. Billed by OpenAI.", key: true },
    { id: "elevenlabs", name: "ElevenLabs", note: "Not wired yet: the Microsoft online voices speak for now.", key: true },
    { id: "azure", name: "Azure Speech", note: "Not wired yet: the Microsoft online voices speak for now.", key: true },
    { id: "custom", name: "Custom (OpenAI-compatible)", note: "Any server that speaks the OpenAI /v1/audio/speech format, local or remote.", key: true },
  ];
  // Every Microsoft online voice, from the engine (kept on disk there, so this works offline).
  let voices = $state<EdgeVoice[]>([]);
  let voicesFrom = $state<"online" | "saved" | "builtin" | "">("");
  let voicesErr = $state("");
  async function loadVoices(refresh = false) {
    voicesErr = "";
    try {
      const r = await engine.voices(refresh);
      voices = r.voices;
      voicesFrom = r.source;
    } catch (e) {
      voicesErr = app.engineUp ? String(e) : "The voice list loads once the engine is running.";
    }
  }
  $effect(() => { if (app.engineUp && !voices.length) loadVoices(); });

  const langs = $derived(languages(voices));
  // The language menu follows the chosen voice; picking a language then picks its first voice.
  let lang = $state(voiceParts(app.settings.ttsVoiceEdge).lang || "en");
  const langVoices = $derived(
    voices.filter((v) => voiceParts(v.id).lang === lang)
      .sort((a, b) => voicePlace(a.id).localeCompare(voicePlace(b.id)) || a.id.localeCompare(b.id)),
  );

  function pickLang(code: string) {
    lang = code;
    const first = voices.filter((v) => voiceParts(v.id).lang === code)
      .sort((a, b) => Number(b.multilingual) - Number(a.multilingual) || a.id.localeCompare(b.id))[0];
    if (first) setVoice(first.id);
  }
  function setVoice(id: string) {
    app.settings.ttsVoiceEdge = id;
    app.save();
  }
  function setNum(k: "ttsRate" | "ttsPitch", v: number) {
    app.settings[k] = v;
    app.save();
  }

  let testText = $state("This is MyDJ. The music keeps going.");
  let testing = $state(false);
  async function test() {
    testing = true;
    await app.announcer.sayNow(testText, "Settings test").catch((e) => app.toast(String(e), "error"));
    testing = false;
  }

  const edgeVoices = $derived(["edge", "elevenlabs", "azure"].includes(app.settings.ttsProvider));
  const MOODS = [
    { id: "chill", label: "Chill" }, { id: "normal", label: "Normal" }, { id: "hype", label: "Hype" }, { id: "auto", label: "Auto" },
  ] as const;
  const holidayNow = $derived(app.themeNow() === "holiday");
  const needsKey = $derived(PROVIDERS.find((x) => x.id === app.settings.ttsProvider)?.key ?? false);
  let keyInput = $state("");
  let hasKey = $state(false);

  async function checkKey() {
    hasKey = needsKey ? await engine.ttsKeyHas(app.settings.ttsProvider).catch(() => false) : false;
  }
  async function saveKey() {
    try {
      await engine.ttsKeySet(app.settings.ttsProvider, keyInput);
      keyInput = "";
      app.toast(`Key saved to ${KEY_STORE}`);
    } catch (e) {
      app.toast(String(e), "error");
    }
    checkKey();
  }
  async function clearKey() {
    await engine.ttsKeyClear(app.settings.ttsProvider).catch((e) => app.toast(String(e), "error"));
    checkKey();
  }
  $effect(() => { void app.settings.ttsProvider; checkKey(); });

  async function refreshDevices() {
    app.devices = await engine.devices().catch(() => []);
  }

  // The index on the left: jump to a section, and follow along while scrolling.
  let scroller = $state<HTMLElement>();
  let here = $state("set-audio-output");
  function jump(id: string) {
    here = id;
    document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });
  }
  function spy() {
    if (!scroller) return;
    const top = scroller.getBoundingClientRect().top + 80;
    let cur = "set-audio-output";
    for (const g of scroller.querySelectorAll<HTMLElement>(".group[id]")) if (g.getBoundingClientRect().top <= top) cur = g.id;
    here = cur;
  }
  async function clipFolder() {
    const dir = await pickFolder({ directory: true, multiple: false, title: "Where should the videos go?", defaultPath: app.settings.clips.folder || undefined }).catch(() => null);
    if (typeof dir === "string") { app.settings.clips.folder = dir; app.save(); }
  }

  import PhoneSound from "$lib/ui/PhoneSound.svelte";
  import PhonePair from "$lib/ui/PhonePair.svelte";
  import { haptics } from "$lib/phoneNative.svelte";
  import { tour } from "$lib/phoneTour.svelte";
</script>

<section class="prefs settings" bind:this={scroller} onscroll={spy}>
  <aside class="pnav" aria-label="Settings sections">
      <button class="pn" class:on={here === "set-audio-output"} onclick={() => jump("set-audio-output")}>Audio output</button>
      {#if !onPhone}<button class="pn" class:on={here === "set-equalizer"} onclick={() => jump("set-equalizer")}>Equalizer</button>{/if}
      {#if !onPhone}<button class="pn" class:on={here === "set-phone"} onclick={() => jump("set-phone")}>Phone</button>{/if}
      <button class="pn" class:on={here === "set-theme"} onclick={() => jump("set-theme")}>Theme</button>
      <button class="pn" class:on={here === "set-sets"} onclick={() => jump("set-sets")}>Sets</button>
      <button class="pn" class:on={here === "set-visuals"} onclick={() => jump("set-visuals")}>Visuals</button>
      {#if !onPhone}<button class="pn" class:on={here === "set-clips"} onclick={() => jump("set-clips")}>Transition videos</button>{/if}
      <button class="pn" class:on={here === "set-announcements"} onclick={() => jump("set-announcements")}>Announcements</button>
      <button class="pn" class:on={here === "set-non-commercial-use"} onclick={() => jump("set-non-commercial-use")}>Non-commercial use</button>
      {#if !onPhone}<button class="pn" class:on={here === "set-youtube"} onclick={() => jump("set-youtube")}>YouTube sign-in</button>{/if}
      <button class="pn" class:on={here === "set-ai-engine"} onclick={() => jump("set-ai-engine")}>AI engine</button>
      {#if !onPhone}<button class="pn" class:on={here === "set-cache"} onclick={() => jump("set-cache")}>Cache</button>{/if}
      <button class="pn" class:on={here === "set-about-and-help"} onclick={() => jump("set-about-and-help")}>About and help</button>
  </aside>
  <div class="prefs-in">
  <h1 class="h1">Settings</h1>

  {#if onPhone}
    <PhoneSound />
    <div class="group">
      <div class="gh"><h2 class="h2">Your PC</h2><p class="muted">{phone.status === "live" ? "Connected." : "Not connected right now."} To use another PC, press Pair a phone there, in Settings, Phone, and type the code.</p></div>
      <div class="ctl"><PhonePair onpaired={() => app.toast("Paired with your PC")} /></div>
    </div>
    {#if haptics.here}
      <div class="group">
        <div class="gh"><h2 class="h2">Haptic feedback</h2><p class="muted">Small vibrations when you tap or drag. If you feel nothing, turn on touch feedback in Android's sound and vibration settings.</p></div>
        <div class="ctl"><label class="switch">
          <input type="checkbox" checked={haptics.on} onchange={(e) => haptics.set((e.currentTarget as HTMLInputElement).checked)} />
          <span class="tg"></span><span>Vibrate on touch</span>
        </label></div>
      </div>
    {/if}
  {/if}
  <div class="group" id="set-audio-output">
    <div class="gh"><h2 class="h2">Audio output</h2><p class="muted">{onPhone ? "How loud the mix plays on this phone." : "Where the mix plays. Pick the speakers, the mixer, or the Bluetooth box."}</p></div>
    <div class="ctl">
      {#if onPhone}
        <label class="switch">
          <input type="checkbox" checked={phone.saver} onchange={(e) => phone.setSaver((e.currentTarget as HTMLInputElement).checked)} />
          <span class="tg"></span>
          <span>Use less data, with a little less detail in the sound</span>
        </label>
      {/if}
      {#if !onPhone}
      <div class="inline">
        <select class="input sel" value={app.settings.device ?? ""} onchange={(e) => app.setDevice((e.currentTarget as HTMLSelectElement).value || null)}>
          <option value="">System default</option>
          {#each app.devices as d}<option value={d.id}>{d.name}{d.default ? " (default)" : ""}</option>{/each}
        </select>
        <button class="btn" onclick={refreshDevices} aria-label="Refresh devices"><ArrowsClockwiseIcon size={15} /></button>
      </div>
      {/if}
      <label class="range">
        <span class="label">{onPhone ? "Volume" : "Master"}</span>
        <input type="range" min="0" max="1" step="0.01" value={app.settings.volume} oninput={(e) => app.setVolume(+(e.currentTarget as HTMLInputElement).value)} />
        <span class="mono muted">{Math.round(app.settings.volume * 100)}</span>
      </label>
    </div>
  </div>

  {#if !onPhone}
  <div class="group" id="set-equalizer">
    <div class="gh"><h2 class="h2">Equalizer</h2><p class="muted">Shape the sound for your speakers or headphones. The mix itself does not change.</p></div>
    <div class="ctl"><Equalizer /></div>
  </div>
  <div class="group" id="set-phone">
    <div class="gh"><h2 class="h2">Phone</h2><p class="muted">Use MyDJ on your phone, at home or away. This PC still does the mixing; the music plays on the phone.</p></div>
    <PhoneSettings />
  </div>
  {/if}

  <div class="group" id="set-theme">
    <div class="gh"><h2 class="h2">Theme</h2><p class="muted">Ten looks and a holiday one, one accent each.</p></div>
    <div class="ctl">
      <div class="themes">
        {#each THEMES as t}
          <button class="theme" class:on={app.settings.theme === t.id} onclick={() => app.setTheme(t.id)} style:background={t.bg} style:border-color={app.settings.theme === t.id ? t.accent : t.line}>
            <span class="sw" style:background={t.panel} style:border-color={t.line}><i style:background={t.accent}></i></span>
            <span class="tn" style:color={t.text}>{t.name}</span>
          </button>
        {/each}
      </div>
      <label class="switch">
        <input type="checkbox" checked={app.settings.seasonal} onchange={(e) => app.setSeasonal((e.currentTarget as HTMLInputElement).checked)} />
        <span class="tg"></span><span>Holiday theme from 1 December to 6 January</span>
      </label>
      {#if app.settings.seasonal && app.settings.theme !== "holiday"}
        <p class="small muted">{holidayNow ? `In season now. ${THEMES.find((t) => t.id === app.settings.theme)?.name ?? "Your theme"} comes back on 7 January.` : "Your theme stays until 1 December."}</p>
      {/if}
      {#if holidayNow}
        <div class="holiday">
          <label class="switch">
            <input type="checkbox" checked={app.settings.lights} onchange={(e) => { app.settings.lights = (e.currentTarget as HTMLInputElement).checked; app.save(); }} />
            <span class="tg"></span><span>String lights</span>
          </label>
          <label class="switch">
            <input type="checkbox" checked={app.settings.snow} onchange={(e) => { app.settings.snow = (e.currentTarget as HTMLInputElement).checked; app.save(); }} />
            <span class="tg"></span><span>Snow</span>
          </label>
          <label class="switch">
            <input type="checkbox" checked={app.settings.newYear} onchange={(e) => { app.settings.newYear = (e.currentTarget as HTMLInputElement).checked; app.save(); }} />
            <span class="tg"></span><span>New Year countdown</span>
          </label>
        </div>
        <p class="small muted">{#if onPhone}Snow falls and piles up. Tap a tab at the bottom to knock some off. The snowman dances to the beat while a set plays. With light visuals or reduced motion, nothing moves.{:else}Lights along the top bar. Snow stops on the deck while a set plays. From 26 December the top bar counts down to midnight, and at midnight confetti falls for a few seconds without getting in the way of the decks. With light visuals or reduced motion, nothing moves.{/if}</p>
      {/if}
    </div>
  </div>

  <div class="group" id="set-sets">
    <div class="gh"><h2 class="h2">Sets</h2><p class="muted">How a new set starts. You can still change both for each set.</p></div>
    <div class="ctl">
      <div class="field">
        <span class="label">Mood</span>
        <div class="seg">
          {#each MOODS as m}
            <button class:on={app.settings.mood === m.id} onclick={() => { app.settings.mood = m.id; app.save(); }}>{m.label}</button>
          {/each}
        </div>
      </div>
      <div class="field">
        <span class="label">Song order</span>
        <div class="seg">
          <button class:on={app.settings.letAiOrder} onclick={() => { app.settings.letAiOrder = true; app.save(); }}>MyDJ picks</button>
          <button class:on={!app.settings.letAiOrder} onclick={() => { app.settings.letAiOrder = false; app.save(); }}>Keep my order</button>
        </div>
      </div>
      <Creativity />
      <p class="small muted">Applies to your next set. Higher settings favor loops, vocal tricks and drops.</p>
      <label class="switch">
        <input type="checkbox" checked={app.settings.autoSounds} onchange={(e) => { app.settings.autoSounds = (e.currentTarget as HTMLInputElement).checked; app.save(); }} />
        <span class="tg"></span><span>MyDJ uses the soundboard</span>
      </label>
      <p class="small muted">Now and then a horn, a shout or a boom right on a big drop: on rap, party and dance songs, never in a chill set, never two within a minute. Your own pad presses always work.</p>
    </div>
  </div>

  <div class="group" id="set-visuals">
    <div class="gh"><h2 class="h2">Visuals</h2><p class="muted">How much the deck moves. The music plays the same either way.</p></div>
    <div class="ctl">
      <div class="seg">
        <button class:on={app.settings.visuals === "auto"} onclick={() => { app.settings.visuals = "auto"; app.save(); }}>Auto</button>
        <button class:on={app.settings.visuals === "full"} onclick={() => { app.settings.visuals = "full"; app.save(); }}>Full</button>
        <button class:on={app.settings.visuals === "light"} onclick={() => { app.settings.visuals = "light"; app.save(); }}>Light</button>
      </div>
      <p class="small muted">
        {#if app.settings.visuals === "auto"}{app.slowPc ? "Light right now: this PC could not keep the deck smooth." : "Full, and light by itself if this PC cannot keep the deck smooth."}
        {:else if app.settings.visuals === "light"}Half-rate deck, no animated hands or live spectrum. For older or busy PCs.
        {:else}Everything moves, whatever the PC.{/if}
      </p>
      {#if !onPhone}
        <label class="switch">
          <input type="checkbox" checked={app.settings.midnightShow} onchange={(e) => { app.settings.midnightShow = (e.currentTarget as HTMLInputElement).checked; app.save(); if (app.settings.midnightShow) rearmMidnight(); }} />
          <span class="tg"></span><span>Midnight show on 31 December</span>
        </label>
        <p class="small muted">Only while a set plays. The last 60 seconds count down with a build and a riser, then at 00:00 the sub drop, a cheer and a minute of fireworks. It has a Stop button the whole time. The set itself does not move, so a song's own drop is not lined up with midnight.</p>
        <label class="switch">
          <input type="checkbox" checked={app.settings.confetti} onchange={(e) => { app.settings.confetti = (e.currentTarget as HTMLInputElement).checked; app.save(); }} />
          <span class="tg"></span><span>Confetti on drops</span>
        </label>
        <label class="switch">
          <input type="checkbox" checked={app.settings.strobe} onchange={(e) => { app.settings.strobe = (e.currentTarget as HTMLInputElement).checked; app.save(); }} />
          <span class="tg"></span><span>Strobe on big drops</span>
        </label>
        <p class="small muted">Flashing light can trigger seizures in people with photosensitive epilepsy, so ask the room first. Never more than three flashes a second, and never with reduced motion.</p>
      {/if}
    </div>
  </div>

  {#if !onPhone}
    <div class="group" id="set-clips">
      <div class="gh"><h2 class="h2">Transition videos</h2><p class="muted">Where the videos you make from the deck are saved.</p></div>
      <div class="ctl">
        <div class="row" style="align-items: center">
          <span class="clipdir">{app.settings.clips.folder || `MyDJ, in your ${isMac ? "Movies" : "Videos"} folder`}</span>
          <button class="btn" onclick={clipFolder}>Choose folder</button>
          {#if app.settings.clips.folder}<button class="btn ghost" onclick={() => { app.settings.clips.folder = ""; app.save(); }}>Use the default</button>{/if}
        </div>
      </div>
    </div>
  {/if}

  <div class="group" id="set-announcements">
    <div class="gh">
      <h2 class="h2">Announcements</h2>
      <p class="muted">The voice that speaks announcements and song intros. Paid voice APIs need your own key, which stays in {KEY_STORE} on this computer.</p>
      <button class="btn ghost open" onclick={() => (app.view = "announce")}>Open announcements</button>
    </div>
    <div class="ctl">
      <div class="field">
        <span class="label">Voice source</span>
        <select class="input sel" value={app.settings.ttsProvider} onchange={(e) => { app.settings.ttsProvider = (e.currentTarget as HTMLSelectElement).value as TtsProvider; app.save(); checkKey(); }}>
          {#each PROVIDERS as pv}<option value={pv.id}>{pv.name}</option>{/each}
        </select>
        <p class="muted small">{PROVIDERS.find((x) => x.id === app.settings.ttsProvider)?.note}</p>
      </div>
      {#if needsKey}
        {#if app.settings.ttsProvider === "custom"}
          <div class="field">
            <span class="label">Endpoint</span>
            <input class="input sel" placeholder="https://your-server/v1/audio/speech" value={app.settings.ttsEndpoint}
              onchange={(e) => { app.settings.ttsEndpoint = (e.currentTarget as HTMLInputElement).value.trim(); app.save(); }} />
          </div>
        {/if}
        <div class="field">
          <span class="label">API key</span>
          <div class="inline">
            <input class="input sel" type="password" autocomplete="off" spellcheck="false" placeholder={hasKey ? "Saved. Paste a new key to replace it" : "Paste your key"} bind:value={keyInput} />
            <button class="btn" disabled={!keyInput.trim()} onclick={saveKey}>Save</button>
            {#if hasKey}<button class="btn ghost" onclick={clearKey}>Remove</button>{/if}
          </div>
          <p class="muted small">{hasKey ? "A key is saved for this provider." : "No key saved yet."} MyDJ can use the key but never shows it again.</p>
        </div>
      {/if}
      {#if edgeVoices}
        {#if voices.length}
          <div class="pair">
            <div class="field">
              <span class="label">Language</span>
              <select class="input" value={lang} onchange={(e) => pickLang((e.currentTarget as HTMLSelectElement).value)}>
                {#each langs as l}<option value={l.code}>{l.name} ({l.count})</option>{/each}
              </select>
            </div>
            <div class="field">
              <span class="label">Voice</span>
              <select class="input" value={app.settings.ttsVoiceEdge} onchange={(e) => setVoice((e.currentTarget as HTMLSelectElement).value)}>
                {#if !langVoices.some((v) => v.id === app.settings.ttsVoiceEdge)}<option value={app.settings.ttsVoiceEdge} disabled>Pick a voice</option>{/if}
                {#each langVoices as v}<option value={v.id}>{voiceLabel(v)}</option>{/each}
              </select>
            </div>
          </div>
          <p class="muted small">{voices.length} voices{voicesFrom === "builtin" ? ": the short list MyDJ ships with, until it can reach the voice service" : voicesFrom === "saved" ? ", saved on this PC" : ""}.
            <button class="link" onclick={() => loadVoices(true)}>Refresh the list</button></p>
        {:else}
          <p class="muted small">{voicesErr || "Loading the voices"}</p>
        {/if}
        <label class="range">
          <span class="label">Speed</span>
          <input type="range" min="-30" max="30" step="5" value={app.settings.ttsRate} oninput={(e) => setNum("ttsRate", +(e.currentTarget as HTMLInputElement).value)} />
          <span class="mono muted">{app.settings.ttsRate > 0 ? "+" : ""}{app.settings.ttsRate}%</span>
        </label>
        <label class="range">
          <span class="label">Pitch</span>
          <input type="range" min="-20" max="20" step="2" value={app.settings.ttsPitch} oninput={(e) => setNum("ttsPitch", +(e.currentTarget as HTMLInputElement).value)} />
          <span class="mono muted">{app.settings.ttsPitch > 0 ? "+" : ""}{app.settings.ttsPitch} Hz</span>
        </label>
      {:else if app.settings.ttsProvider !== "windows"}
        <div class="field">
          <span class="label">Voice name</span>
          <input class="input sel" placeholder="Default: onyx" value={app.settings.ttsVoice}
            onchange={(e) => { app.settings.ttsVoice = (e.currentTarget as HTMLInputElement).value.trim(); app.save(); }} />
        </div>
      {/if}
      <label class="range">
        <span class="label">Music under the voice</span>
        <input type="range" min="0" max="0.8" step="0.02" value={app.settings.duck} oninput={(e) => app.setDuck(+(e.currentTarget as HTMLInputElement).value)} />
        <span class="mono muted">{Math.round(app.settings.duck * 100)}%</span>
      </label>
      <p class="muted small">How loud the music stays while the voice speaks.</p>
      <div class="field">
        <span class="label">Try the voice</span>
        <div class="inline">
          <input class="input sel" maxlength="200" bind:value={testText} aria-label="Text to try the voice with" />
          <button class="btn" disabled={testing || !testText.trim()} onclick={test}>{testing ? "Speaking" : "Say it"}</button>
        </div>
        <p class="muted small">Plays through your speakers now. Turn the volume down first if you have headphones on.</p>
      </div>
      <p class="muted small">Addons speak with this voice too. MyDJ cleans the text first: links, emoji and symbols are never read out.</p>
    </div>
  </div>

  <div class="group" id="set-non-commercial-use">
    <div class="gh"><h2 class="h2">Non-commercial use</h2><p class="muted">MyDJ is free for personal use. YouTube downloads stay on only while this is on.</p></div>
    <label class="switch">
      <input type="checkbox" checked={app.settings.nonCommercial} onchange={(e) => { app.settings.nonCommercial = (e.currentTarget as HTMLInputElement).checked; app.save(); }} />
      <span class="tg"></span>
      <span>{app.settings.nonCommercial ? "On" : "Off"}</span>
    </label>
  </div>

  {#if !onPhone}
    <div class="group" id="set-youtube">
      <div class="gh"><h2 class="h2">YouTube sign-in</h2><p class="muted">Off unless you turn it on. For downloads YouTube blocks.</p></div>
      <div class="ctl"><YtSignIn /></div>
    </div>
  {/if}

  <div class="group" id="set-ai-engine">
    <div class="gh"><h2 class="h2">AI engine</h2><p class="muted">Runs on this computer. No account, no cloud.</p></div>
    <div class="ctl">
      <div class="status"><span class="led" class:up={app.engineUp}></span>{app.engineUp ? "Running" : "Not running"}</div>
      {#if app.engineError && !app.engineUp}<p class="small err">{app.engineError}</p>{/if}
      {#if app.underruns > 0}<p class="small muted mono">{app.underruns} audio dropouts this session</p>{/if}
    </div>
  </div>

  {#if !onPhone}<CacheSettings />{/if}

  <div class="group" id="set-about-and-help">
    <div class="gh"><h2 class="h2">About and help</h2><p class="muted">MyDJ {version}. Something went wrong? Report it with the log files attached.</p></div>
    <div class="ctl">
      <div class="row">
        {#if app.update && app.updateStage === "ready"}
          <button class="btn primary" disabled={app.playing} onclick={() => app.updateNow()}>Update to {app.update.version} now</button>
        {:else if app.update && app.updateStage === "fetching"}
          <button class="btn" disabled>Getting MyDJ {app.update.version}</button>
        {:else if app.update}
          <button class="btn primary" onclick={() => openUrl(app.update!.url)}>Get MyDJ {app.update.version}</button>
        {:else}
          <button class="btn" disabled={checking} onclick={checkNow}>{checking ? "Checking" : "Check for updates"}</button>
        {/if}
        <button class="btn ghost" onclick={report}>Report a problem</button>
        {#if onPhone}<button class="btn ghost" onclick={() => (tour.open = true)}>Show the get started cards</button>{/if}
      </div>
      {#if updMsg}<p class="small muted">{updMsg}</p>{/if}
      <label class="switch">
        <input type="checkbox" checked={app.settings.autoUpdate} onchange={(e) => { app.settings.autoUpdate = (e.currentTarget as HTMLInputElement).checked; app.save(); if (app.settings.autoUpdate) void app.autoUpdate(); }} />
        <span class="tg"></span><span>Update by itself</span>
      </label>
      <p class="small muted">{app.settings.autoUpdate ? "A new version downloads in the background and installs when nothing is playing." : "A new version is only announced at the top. You choose when to get it."}</p>
      <p class="small muted">Report a problem opens the logs folder and a new GitHub issue. Drag engine.log into the issue and say what you were doing.</p>
    </div>
  </div>

  <p class="muted tiny">MyDJ by SeventhSG</p>
  </div>
</section>

<style>
  .settings { display: grid; grid-template-columns: 200px minmax(0, 1fr); align-items: start; }
  .pnav { position: sticky; top: 0; display: grid; gap: 2px; padding: 24px 8px 24px 16px; }
  .pn { position: relative; height: 30px; padding: 0 10px; border: 0; border-radius: var(--radius-sm); background: none; color: var(--muted); font-size: 13px; text-align: left; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; transition: color 120ms var(--ease-out), background 120ms var(--ease-out); }
  .pn:hover { color: var(--text); background: var(--raise); }
  .pn.on { color: var(--text); background: var(--raise); }
  .pn.on::before { content: ""; position: absolute; left: 0; top: 8px; bottom: 8px; width: 2px; border-radius: 0 2px 2px 0; background: var(--accent); }
  .prefs-in { padding-left: 8px; }
  .themes { display: grid; grid-template-columns: repeat(auto-fill, minmax(112px, 1fr)); gap: 8px; }
  .theme { border: 1px solid; border-radius: var(--radius); padding: 8px; display: grid; gap: 8px; text-align: left; transition: transform 90ms var(--ease-out); }
  .theme:active { transform: translateY(1px); }
  .theme.on { box-shadow: 0 0 0 1px var(--accent); }
  .sw { display: block; height: 34px; border: 1px solid; border-radius: var(--radius-sm); position: relative; }
  .sw i { position: absolute; left: 8px; bottom: 8px; width: 12px; height: 12px; border-radius: 50%; }
  .tn { font-size: 12px; font-weight: 500; }
  .pair { display: grid; grid-template-columns: minmax(0, 220px) minmax(0, 1fr); gap: 8px; max-width: 620px; }
  .pair .input { width: 100%; }
  .open { margin-top: 12px; }
  .holiday { display: flex; flex-wrap: wrap; gap: 10px 24px; }
  .tiny { font-size: 11px; margin: 16px 0 0; }
  @media (max-width: 1100px) { .settings { grid-template-columns: 1fr; } .pnav { display: none; } }
</style>
