<script lang="ts">
  import { app } from "../state.svelte";
  import { engine } from "../engine";
  import { THEMES } from "../themes";
  import ArrowsClockwiseIcon from "phosphor-svelte/lib/ArrowsClockwiseIcon";
  import type { TtsProvider } from "../state.svelte";
  import { checkUpdate, currentVersion } from "../update";
  import { openUrl } from "@tauri-apps/plugin-opener";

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
    { id: "edge", name: "Microsoft online voices (free)", note: "Natural voices in English and Bulgarian. Bulgarian text gets the Bulgarian voice on its own. Needs internet; offline, English falls back to the Windows voice.", key: false },
    { id: "windows", name: "Windows voice (offline)", note: "Always works, no internet. English only on most PCs: it cannot read Bulgarian.", key: false },
    { id: "openai", name: "OpenAI speech API", note: "Your own OpenAI API key. Billed by OpenAI.", key: true },
    { id: "elevenlabs", name: "ElevenLabs", note: "Not wired yet: the Microsoft online voices speak for now.", key: true },
    { id: "azure", name: "Azure Speech", note: "Not wired yet: the Microsoft online voices speak for now.", key: true },
    { id: "custom", name: "Custom (OpenAI-compatible)", note: "Any server that speaks the OpenAI /v1/audio/speech format, local or remote.", key: true },
  ];
  // Edge voices that exist (checked against the service's voice list).
  const EN_VOICES = ["en-US-AndrewNeural", "en-US-BrianNeural", "en-US-ChristopherNeural", "en-US-GuyNeural", "en-US-AvaNeural", "en-US-EmmaNeural", "en-US-JennyNeural", "en-US-AriaNeural", "en-GB-RyanNeural", "en-GB-ThomasNeural", "en-GB-SoniaNeural", "en-GB-LibbyNeural"];
  const BG_VOICES = ["bg-BG-BorislavNeural", "bg-BG-KalinaNeural"];
  const voiceLabel = (v: string) => {
    const [, region, name] = v.split("-");
    return `${name.replace("Neural", "")} (${region === "BG" ? "Bulgarian" : region === "GB" ? "British" : "American"})`;
  };
  const edgeVoices = $derived(["edge", "elevenlabs", "azure"].includes(app.settings.ttsProvider));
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
      app.toast("Key saved to Windows Credential Manager");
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
</script>

<section class="settings">
  <h1 class="h1">Settings</h1>

  <div class="group">
    <div class="gh"><h2 class="h2">Audio output</h2><p class="muted">Where the mix plays. Pick the speakers, the mixer, or the Bluetooth box.</p></div>
    <div class="ctl">
      <div class="inline">
        <select class="input sel" value={app.settings.device ?? ""} onchange={(e) => app.setDevice((e.currentTarget as HTMLSelectElement).value || null)}>
          <option value="">System default</option>
          {#each app.devices as d}<option value={d.id}>{d.name}{d.default ? " (default)" : ""}</option>{/each}
        </select>
        <button class="btn" onclick={refreshDevices} aria-label="Refresh devices"><ArrowsClockwiseIcon size={15} /></button>
      </div>
      <label class="range">
        <span class="label">MASTER</span>
        <input type="range" min="0" max="1" step="0.01" value={app.settings.volume} oninput={(e) => app.setVolume(+(e.currentTarget as HTMLInputElement).value)} />
        <span class="mono muted">{Math.round(app.settings.volume * 100)}</span>
      </label>
    </div>
  </div>

  <div class="group">
    <div class="gh"><h2 class="h2">Theme</h2><p class="muted">Ten looks, one accent each.</p></div>
    <div class="themes">
      {#each THEMES as t}
        <button class="theme" class:on={app.settings.theme === t.id} onclick={() => app.setTheme(t.id)} style:background={t.bg} style:border-color={app.settings.theme === t.id ? t.accent : t.line}>
          <span class="sw" style:background={t.panel} style:border-color={t.line}><i style:background={t.accent}></i></span>
          <span class="tn" style:color={t.text}>{t.name}</span>
        </button>
      {/each}
    </div>
  </div>

  <div class="group">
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
    </div>
  </div>

  <div class="group">
    <div class="gh">
      <h2 class="h2">Announcements</h2>
      <p class="muted">MyDJ says what is coming up between songs. Pick a voice source; paid voice APIs need your own key, which stays in Windows Credential Manager on this PC.</p>
    </div>
    <div class="ctl">
      <label class="switch">
        <input type="checkbox" checked={app.settings.announce} onchange={(e) => { app.settings.announce = (e.currentTarget as HTMLInputElement).checked; app.save(); }} />
        <span class="knob"></span><span>{app.settings.announce ? "On" : "Off"}</span>
      </label>
      <div class="seg">
        <button class:on={app.settings.voiceLang === "en"} onclick={() => { app.settings.voiceLang = "en"; app.save(); }}>English</button>
        <button class:on={app.settings.voiceLang === "bg"} onclick={() => { app.settings.voiceLang = "bg"; app.save(); }}>Bulgarian</button>
      </div>
      <div class="field">
        <span class="label">VOICE SOURCE</span>
        <select class="input sel" value={app.settings.ttsProvider} onchange={(e) => { app.settings.ttsProvider = (e.currentTarget as HTMLSelectElement).value as TtsProvider; app.save(); checkKey(); }}>
          {#each PROVIDERS as pv}<option value={pv.id}>{pv.name}</option>{/each}
        </select>
        <p class="muted small">{PROVIDERS.find((x) => x.id === app.settings.ttsProvider)?.note}</p>
      </div>
      {#if needsKey}
        {#if app.settings.ttsProvider === "custom"}
          <div class="field">
            <span class="label">ENDPOINT</span>
            <input class="input sel" placeholder="https://your-server/v1/audio/speech" value={app.settings.ttsEndpoint}
              onchange={(e) => { app.settings.ttsEndpoint = (e.currentTarget as HTMLInputElement).value.trim(); app.save(); }} />
          </div>
        {/if}
        <div class="field">
          <span class="label">API KEY</span>
          <div class="inline">
            <input class="input sel" type="password" autocomplete="off" spellcheck="false" placeholder={hasKey ? "Saved. Paste a new key to replace it" : "Paste your key"} bind:value={keyInput} />
            <button class="btn" disabled={!keyInput.trim()} onclick={saveKey}>Save</button>
            {#if hasKey}<button class="btn ghost" onclick={clearKey}>Remove</button>{/if}
          </div>
          <p class="muted small">{hasKey ? "A key is saved for this provider." : "No key saved yet."} MyDJ can use the key but never shows it again.</p>
        </div>
      {/if}
      {#if edgeVoices}
        <div class="field">
          <span class="label">ENGLISH VOICE</span>
          <select class="input sel" value={app.settings.ttsVoiceEn} onchange={(e) => { app.settings.ttsVoiceEn = (e.currentTarget as HTMLSelectElement).value; app.save(); }}>
            {#each EN_VOICES as v}<option value={v}>{voiceLabel(v)}{v === "en-US-AndrewNeural" ? ", default" : ""}</option>{/each}
          </select>
        </div>
        <div class="field">
          <span class="label">BULGARIAN VOICE</span>
          <select class="input sel" value={app.settings.ttsVoiceBg} onchange={(e) => { app.settings.ttsVoiceBg = (e.currentTarget as HTMLSelectElement).value; app.save(); }}>
            {#each BG_VOICES as v}<option value={v}>{voiceLabel(v)}{v === "bg-BG-BorislavNeural" ? ", default" : ""}</option>{/each}
          </select>
        </div>
      {:else if app.settings.ttsProvider !== "windows"}
        <div class="field">
          <span class="label">VOICE NAME</span>
          <input class="input sel" placeholder="Default: onyx" value={app.settings.ttsVoice}
            onchange={(e) => { app.settings.ttsVoice = (e.currentTarget as HTMLInputElement).value.trim(); app.save(); }} />
        </div>
      {/if}
      <p class="muted small">Addons speak with this voice. MyDJ cleans the text first: links, emoji and symbols are never read out. Between-song announcements from MyDJ itself are not built yet.</p>
    </div>
  </div>

  <div class="group">
    <div class="gh"><h2 class="h2">Non-commercial use</h2><p class="muted">MyDJ is free for personal use. YouTube downloads stay on only while this is on.</p></div>
    <label class="switch">
      <input type="checkbox" checked={app.settings.nonCommercial} onchange={(e) => { app.settings.nonCommercial = (e.currentTarget as HTMLInputElement).checked; app.save(); }} />
      <span class="knob"></span>
      <span>{app.settings.nonCommercial ? "On" : "Off"}</span>
    </label>
  </div>

  <div class="group">
    <div class="gh"><h2 class="h2">AI engine</h2><p class="muted">Runs on this computer. No account, no cloud.</p></div>
    <div class="ctl">
      <div class="status"><span class="led" class:up={app.engineUp}></span>{app.engineUp ? "Running" : "Not running"}</div>
      {#if app.engineError && !app.engineUp}<p class="small err">{app.engineError}</p>{/if}
      {#if app.underruns > 0}<p class="small muted mono">{app.underruns} audio dropouts this session</p>{/if}
    </div>
  </div>

  <div class="group">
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
      </div>
      {#if updMsg}<p class="small muted">{updMsg}</p>{/if}
      <p class="small muted">MyDJ updates itself: a new version downloads in the background and installs when nothing is playing.</p>
      <p class="small muted">Report a problem opens the logs folder and a new GitHub issue. Drag engine.log into the issue and say what you were doing.</p>
    </div>
  </div>

  <p class="muted tiny">MyDJ by SeventhSG</p>
</section>

<style>
  .row { display: flex; gap: 8px; flex-wrap: wrap; }
  .settings { flex: 1; overflow: auto; padding: 24px 32px 40px; display: grid; align-content: start; gap: 8px; max-width: 980px; }
  .group { display: grid; grid-template-columns: 300px 1fr; gap: 32px; padding: 22px 0; border-top: 1px solid var(--line); }
  .group:first-of-type { border-top: none; }
  .gh p { margin: 6px 0 0; font-size: 13px; }
  .ctl { display: grid; gap: 12px; align-content: start; }
  .inline { display: flex; gap: 8px; }
  .sel { flex: 1; max-width: 420px; }
  .field { display: grid; gap: 6px; }
  .range { display: grid; grid-template-columns: 60px minmax(0, 320px) 36px; gap: 12px; align-items: center; }
  .range input { accent-color: var(--accent); }
  .label { font: 500 10px/1.2 var(--mono); letter-spacing: 0.08em; color: var(--muted); }
  .themes { display: grid; grid-template-columns: repeat(5, 1fr); gap: 10px; }
  .theme { border: 1px solid; border-radius: var(--radius); padding: 10px; display: grid; gap: 10px; text-align: left; }
  .theme.on { outline: 1px solid var(--accent); }
  .sw { display: block; height: 36px; border: 1px solid; border-radius: var(--radius-sm); position: relative; }
  .sw i { position: absolute; left: 8px; bottom: 8px; width: 14px; height: 14px; border-radius: 50%; }
  .tn { font-size: 12px; font-weight: 500; }
  .seg { display: inline-flex; border: 1px solid var(--line); border-radius: var(--pill); padding: 3px; width: max-content; }
  .seg button { border: none; background: none; padding: 6px 14px; border-radius: var(--pill); color: var(--muted); }
  .seg button.on { background: var(--accent); color: var(--accent-ink); }
  .switch { display: inline-flex; align-items: center; gap: 10px; cursor: pointer; width: max-content; }
  .switch input { position: absolute; opacity: 0; }
  .switch .knob { width: 38px; height: 22px; border-radius: var(--pill); background: var(--well); border: 1px solid var(--line); position: relative; transition: background 140ms var(--ease-out); }
  .switch .knob::after { content: ""; position: absolute; top: 2px; left: 2px; width: 16px; height: 16px; border-radius: 50%; background: var(--muted); transition: transform 140ms var(--ease-out), background 140ms var(--ease-out); }
  .switch input:checked + .knob { background: var(--accent); border-color: transparent; }
  .switch input:checked + .knob::after { transform: translateX(16px); background: var(--accent-ink); }
  .switch input:focus-visible + .knob { outline: 2px solid var(--accent); outline-offset: 2px; }
  .status { display: flex; align-items: center; gap: 8px; }
  .led { width: 8px; height: 8px; border-radius: 50%; background: var(--danger); }
  .led.up { background: var(--accent); }
  .small { font-size: 12px; margin: 0; }
  .tiny { font-size: 11px; margin-top: 24px; }
  .err { color: var(--danger); }
</style>
