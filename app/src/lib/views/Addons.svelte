<script lang="ts">
  import { onMount, untrack } from "svelte";
  import PuzzlePieceIcon from "phosphor-svelte/lib/PuzzlePieceIcon";
  import { addons, onAddonsChanged, type AddonsState } from "../engine";
  import { app } from "../state.svelte";
  import { badges } from "../addonPages.svelte";
  import AddonFrame from "../ui/AddonFrame.svelte";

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
    download: "Look songs up on YouTube and download the ones it picks into your library",
  };
  const ACTIONS: Record<string, string> = {
    status: "checked the deck", search: "searched the library", request: "requested a song",
    skip: "skipped", back: "went back", pause: "paused", resume: "resumed", volume: "set the volume",
    announce: "made an announcement", library: "read the library", prepare: "started a new set",
    "find-online": "looked a song up on YouTube", download: "started a download", "download-stop": "stopped a download",
  };

  async function load(fillForm = false) {
    try {
      st = await addons.state();
      badges.take(st.addons);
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
    const un = onAddonsChanged(() => { if (app.view === "addons") load(); });
    return () => { un.then((f) => f()); };
  });

  // Back on this view: an addon may have been installed or updated in the meantime.
  $effect(() => { if (app.view === "addons") untrack(() => load(!st)); });

  // Addons with a page of their own come first, each under its name. "manage" is the list.
  const pages = $derived(st?.addons.filter((a) => a.enabled && a.page) ?? []);
  let picked = $state<string | null>(null);
  const tab = $derived(picked === "manage" || !pages.length ? "manage" : pages.some((p) => p.id === picked) ? picked! : pages[0].id);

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

{#if pages.length}
  <div class="tabs">
    <div class="seg" role="group" aria-label="Addons">
      {#each pages as p (p.id)}
        <button aria-pressed={tab === p.id} onclick={() => (picked = p.id)}>{p.name}{#if badges.by[p.id]}<b>{badges.by[p.id]}</b>{/if}</button>
      {/each}
      <button aria-pressed={tab === "manage"} onclick={() => (picked = "manage")}>Manage addons</button>
    </div>
  </div>
{/if}
{#each pages as p (`${p.id} ${p.version}`)}
  <div class="page" hidden={tab !== p.id}>
    {#if !p.running}<p class="stopped" role="status">{p.name} is not running. MyDJ keeps starting it. If this stays, turn it off and on under Manage addons.</p>{/if}
    <AddonFrame id={p.id} name={p.name} running={p.running} />
  </div>
{/each}
<section class="prefs addons" hidden={tab !== "manage"}>
  <div class="prefs-in">
  <h1 class="h1">Addons</h1>
  <p class="muted lead">Addons are helpers, such as a voice assistant, that run the deck for you. Each one gets its own key and only the parts of MyDJ it asked for.</p>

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
            <span class="tg"></span><span>{a.enabled ? "On" : "Off"}</span>
          </label>
          <div class="field">
            <span class="label">Can</span>
            <ul class="perms">
              {#each a.permissions as p}<li>{PERMS[p] ?? p}</li>{/each}
              {#if a.program}<li>Run its own program on this PC, with the rights of your Windows account. Only turn it on if you trust who made it</li>{/if}
              {#if !a.permissions.length && !a.program}<li class="muted">Nothing yet: its manifest asks for no permissions</li>{/if}
            </ul>
          </div>
          {#if a.enabled && !a.program}
            <div class="field">
              <span class="label">Key</span>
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
          <span class="label">Also listen on</span>
          <input class="input sel mono" placeholder="This PC only. Example: 10.0.0.5" bind:value={listen} />
          <p class="muted small">Use a ZeroTier or Tailscale address, never a public one.</p>
        </div>
        <div class="field">
          <span class="label">Allowed devices</span>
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
  </div>
</section>

<style>
  .tabs { flex: none; padding: 12px 32px; border-bottom: 1px solid var(--line); }
  .seg b { margin-left: 6px; padding: 0 5px; border-radius: 8px; background: var(--accent); color: var(--accent-ink); font-size: 11px; }
  .page { flex: 1; min-height: 0; display: flex; flex-direction: column; }
  .page[hidden], .prefs[hidden] { display: none; }
  .stopped { margin: 0; padding: 10px 32px; background: var(--panel); border-bottom: 1px solid var(--line); font-size: 13px; }
  .empty { display: flex; gap: 16px; align-items: start; padding: 24px; border: 1px dashed var(--line-hi); border-radius: var(--radius); color: var(--muted); }
  .empty p { margin: 6px 0 0; max-width: 56ch; }
  .empty .h2 { color: var(--text); }
  .skeleton { height: 120px; border-radius: var(--radius); background: var(--panel); }
  .ver { font-size: 11px; font-weight: 400; margin-left: 6px; }
  .perms, .activity { margin: 0; padding: 0; list-style: none; display: grid; gap: 6px; font-size: 13px; color: var(--text-2); }
  .perms li { display: flex; align-items: center; gap: 8px; }
  .perms li::before { content: ""; width: 4px; height: 4px; border-radius: 50%; background: var(--muted); flex: none; }
  .activity li { display: flex; gap: 12px; }
</style>
