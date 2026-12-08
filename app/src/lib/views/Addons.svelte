<script lang="ts">
  import { onMount } from "svelte";
  import PuzzlePieceIcon from "phosphor-svelte/lib/PuzzlePieceIcon";
  import { addons, onAddonsChanged, type AddonsState } from "../engine";
  import { app } from "../state.svelte";

  let st = $state<AddonsState | null>(null);
  let loadError = $state("");
  let shown = $state<Record<string, string>>({});   // keys the user asked to see, by addon id
  let listen = $state("");
  let allow = $state("");
  let netError = $state("");
  let netSaved = $state(false);

  const PERMS: Record<string, string> = {
    "now-playing": "See what is playing and what is up next",
    request: "Search the library and put requests in the set",
    deck: "Skip, go back, pause, resume and set the volume",
    announce: "Speak over the mix",
    set: "Build a new set from the library and start it",
  };
  const ACTIONS: Record<string, string> = {
    status: "checked the deck", search: "searched the library", request: "requested a song",
    skip: "skipped", back: "went back", pause: "paused", resume: "resumed", volume: "set the volume",
    announce: "made an announcement", library: "read the library", prepare: "started a new set",
  };

  async function load(fillForm = false) {
    try {
      st = await addons.state();
      loadError = "";
      if (fillForm) {
        listen = st.listen;
        allow = st.allow.join(", ");
      }
    } catch (e) {
      loadError = String(e);
    }
  }

  onMount(() => {
    load(true);
    const un = onAddonsChanged(() => load());
    return () => { un.then((f) => f()); };
  });

  async function toggle(id: string, on: boolean) {
    try {
      await addons.enable(id, on);
      if (!on) delete shown[id];
    } catch (e) {
      app.toast(String(e), "error");
    }
    await load();
  }

  async function reveal(id: string) {
    if (shown[id]) { delete shown[id]; return; }
    try { shown[id] = await addons.key(id); } catch (e) { app.toast(String(e), "error"); }
  }

  async function copyKey(id: string) {
    try {
      const k = shown[id] ?? (await addons.key(id));
      await navigator.clipboard.writeText(k);
      app.toast("Key copied. Give it to the addon, then clear your clipboard");
    } catch (e) {
      app.toast(String(e), "error");
    }
  }

  // A second press within 4 s makes the new key: the old one stops working at once.
  let armed = $state<string | null>(null);
  let armTimer: ReturnType<typeof setTimeout> | undefined;
  async function renew(id: string) {
    if (armed !== id) {
      armed = id;
      clearTimeout(armTimer);
      armTimer = setTimeout(() => (armed = null), 4000);
      return;
    }
    armed = null;
    try {
      const k = await addons.key(id, true);
      if (shown[id]) shown[id] = k;
      app.toast("New key made. The addon needs it before it can connect again");
    } catch (e) {
      app.toast(String(e), "error");
    }
    await load();
  }

  async function saveNetwork() {
    netError = "";
    netSaved = false;
    try {
      await addons.network(listen, allow.split(/[\s,]+/).filter(Boolean));
      netSaved = true;
      await load(true);
    } catch (e) {
      netError = String(e);
    }
  }

  const anyOn = $derived(!!st?.addons.some((a) => a.enabled));
  const remote = $derived(st?.bound.filter((b) => !b.startsWith("127.0.0.1")) ?? []);
  const fmt = (t: number) => new Date(t * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
</script>

<section class="addons">
  <h1 class="h1">Addons</h1>
  <p class="muted lead">Addons are helpers outside MyDJ, such as a voice assistant, that run the deck for you. Each one gets its own key and only the parts of MyDJ it asked for.</p>

  {#if loadError}
    <p class="err small">Could not read the addons: {loadError}</p>
  {:else if !st}
    <div class="skeleton"></div>
  {:else if !st.addons.length}
    <div class="empty">
      <PuzzlePieceIcon size={28} />
      <div>
        <h2 class="h2">No addons installed</h2>
        <p class="muted">Put an addon's folder in <span class="mono">{st.folder}</span> and it shows up here.</p>
      </div>
    </div>
  {:else}
    {#each st.addons as a (a.id)}
      <div class="group">
        <div class="gh">
          <h2 class="h2">{a.name} <span class="muted mono ver">{a.version}</span></h2>
          {#if a.description}<p class="muted">{a.description}</p>{/if}
        </div>
        <div class="ctl">
          <label class="switch">
            <input type="checkbox" checked={a.enabled} onchange={(e) => toggle(a.id, (e.currentTarget as HTMLInputElement).checked)} />
            <span class="knob"></span><span>{a.enabled ? "On" : "Off"}</span>
          </label>
          <div class="field">
            <span class="label">CAN</span>
            <ul class="perms">
              {#each a.permissions as p}<li>{PERMS[p] ?? p}</li>{/each}
              {#if !a.permissions.length}<li class="muted">Nothing yet: its manifest asks for no permissions</li>{/if}
            </ul>
          </div>
          {#if a.enabled}
            <div class="field">
              <span class="label">KEY</span>
              <div class="inline">
                <input class="input sel mono" readonly value={shown[a.id] ?? "Hidden"} aria-label="{a.name} key" />
                <button class="btn" onclick={() => reveal(a.id)}>{shown[a.id] ? "Hide" : "Show"}</button>
                <button class="btn" onclick={() => copyKey(a.id)}>Copy</button>
                <button class="btn ghost" onclick={() => renew(a.id)}>{armed === a.id ? "Press again" : "New key"}</button>
              </div>
              <p class="muted small">Give this key to {a.name} once. Anyone with it can run the deck, so keep it out of chats. It is saved in <span class="mono">{st.folder}\keys</span>.</p>
            </div>
          {/if}
        </div>
      </div>
    {/each}

    <div class="group">
      <div class="gh">
        <h2 class="h2">Connection</h2>
        <p class="muted">Addons on this PC connect to <span class="mono">127.0.0.1:{st.port}</span>. For a helper on another device, add this PC's address on your private network and the device's address.</p>
      </div>
      <div class="ctl">
        <div class="status">
          <span class="led" class:up={st.bound.length > 0}></span>
          <span class="small">
            {#if !anyOn}Off: turn an addon on to start listening
            {:else if st.bound.length}Listening on <span class="mono">{st.bound.join(", ")}</span>
            {:else}Not listening{/if}
          </span>
        </div>
        {#each st.errors as e}<p class="err small">{e}</p>{/each}
        <div class="field">
          <span class="label">ALSO LISTEN ON</span>
          <input class="input sel mono" placeholder="This PC only. Example: 10.0.0.5" bind:value={listen} />
          <p class="muted small">Use a ZeroTier or Tailscale address, never a public one.</p>
        </div>
        <div class="field">
          <span class="label">ALLOWED DEVICES</span>
          <input class="input sel mono" placeholder="Example: 10.0.0.7" bind:value={allow} />
          <p class="muted small">Only these addresses may connect from outside this PC, and they still need a key. Separate several with commas.</p>
        </div>
        <div class="inline">
          <button class="btn primary" onclick={saveNetwork}>Save</button>
          {#if netSaved && !netError}<span class="muted small saved">Saved{remote.length ? `. Listening on ${remote.join(", ")}` : ""}</span>{/if}
        </div>
        {#if netError}<p class="err small">{netError}</p>{/if}
      </div>
    </div>

    <div class="group">
      <div class="gh">
        <h2 class="h2">Recent calls</h2>
        <p class="muted">What addons asked MyDJ to do. The full log is <span class="mono">activity.log</span> in the addons folder.</p>
      </div>
      <div class="ctl">
        {#if st.activity.length}
          <ul class="activity">
            {#each st.activity.slice(0, 10) as c}
              <li><span class="mono muted">{fmt(c.t)}</span> <span>{c.addon} {ACTIONS[c.action] ?? c.action}</span>{#if !c.ok}<span class="err"> (failed)</span>{/if}</li>
            {/each}
          </ul>
        {:else}
          <p class="muted small">No calls yet.</p>
        {/if}
      </div>
    </div>
  {/if}
</section>

<style>
  .addons { flex: 1; overflow: auto; padding: 24px 32px 40px; display: grid; align-content: start; gap: 8px; max-width: 980px; }
  .lead { margin: 0 0 8px; max-width: 64ch; }
  .empty { display: flex; gap: 18px; align-items: start; padding: 28px; border: 1px dashed var(--line); border-radius: var(--radius); color: var(--muted); }
  .empty p { margin: 6px 0 0; max-width: 56ch; }
  .empty .h2 { color: var(--text); }
  .skeleton { height: 120px; border-radius: var(--radius); background: var(--panel); }
  .group { display: grid; grid-template-columns: 300px 1fr; gap: 32px; padding: 22px 0; border-top: 1px solid var(--line); }
  .gh p { margin: 6px 0 0; font-size: 13px; }
  .ver { font-size: 11px; font-weight: 400; margin-left: 6px; }
  .ctl { display: grid; gap: 12px; align-content: start; }
  .inline { display: flex; gap: 8px; align-items: center; }
  .sel { flex: 1; max-width: 420px; min-width: 0; }
  .field { display: grid; gap: 6px; }
  .label { font: 500 10px/1.2 var(--mono); letter-spacing: 0.08em; color: var(--muted); }
  .perms, .activity { margin: 0; padding: 0; list-style: none; display: grid; gap: 4px; font-size: 13px; }
  .activity li { display: flex; gap: 10px; }
  .switch { display: inline-flex; align-items: center; gap: 10px; cursor: pointer; width: max-content; }
  .switch input { position: absolute; opacity: 0; }
  .switch .knob { width: 38px; height: 22px; border-radius: var(--pill); background: var(--well); border: 1px solid var(--line); position: relative; transition: background 140ms var(--ease-out); }
  .switch .knob::after { content: ""; position: absolute; top: 2px; left: 2px; width: 16px; height: 16px; border-radius: 50%; background: var(--muted); transition: transform 140ms var(--ease-out), background 140ms var(--ease-out); }
  .switch input:checked + .knob { background: var(--accent); border-color: transparent; }
  .switch input:checked + .knob::after { transform: translateX(16px); background: var(--accent-ink); }
  .switch input:focus-visible + .knob { outline: 2px solid var(--accent); outline-offset: 2px; }
  .status { display: flex; align-items: center; gap: 8px; }
  .led { width: 8px; height: 8px; border-radius: 50%; background: var(--muted); flex: none; }
  .led.up { background: var(--accent); }
  .small { font-size: 12px; margin: 0; }
  .err { color: var(--danger); }
  @media (max-width: 760px) { .group { grid-template-columns: 1fr; gap: 12px; } }
</style>
