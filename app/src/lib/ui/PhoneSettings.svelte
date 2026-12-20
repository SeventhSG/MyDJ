<script lang="ts">
  // Settings, on the PC: let a phone use MyDJ from anywhere, with this PC doing the work.
  import { onMount } from "svelte";
  import { app } from "../state.svelte";
  import { remote, onRemoteChanged, type RemoteInfo } from "../engine";
  import { host } from "../link/host.svelte";

  let info = $state<RemoteInfo | null>(null);
  let busy = $state(false);
  let now = $state(Date.now());

  async function refresh() {
    info = await remote.state().catch(() => null);
  }

  onMount(() => {
    void refresh();
    const un = onRemoteChanged(() => void refresh());
    const tick = setInterval(() => {
      now = Date.now();
      if (host.code && now > host.code.until) host.code = null;
    }, 1000);
    return () => { clearInterval(tick); void un.then((f) => f()); };
  });

  async function toggle(on: boolean) {
    busy = true;
    try {
      info = await remote.enable(on);
      await host.refresh();
    } catch (e) {
      app.toast(String(e), "error");
    } finally {
      busy = false;
    }
  }

  async function newCode() {
    busy = true;
    try {
      await host.newCode();
    } catch (e) {
      app.toast(e instanceof Error ? e.message : String(e), "error");
    } finally {
      busy = false;
    }
  }

  async function unpairAll() {
    try {
      info = await remote.newKey();
      host.code = null;
      await host.refresh();
      app.toast("Every phone was signed out. Pair again with a new code.");
    } catch (e) {
      app.toast(String(e), "error");
    }
  }

  const left = $derived(host.code ? Math.max(0, Math.ceil((host.code.until - now) / 1000)) : 0);
  const shown = (c: string) => `${c.slice(0, 4)} ${c.slice(4, 7)} ${c.slice(7)}`;
</script>

<div class="ctl">
  <label class="switch">
    <input type="checkbox" checked={!!info?.enabled} disabled={busy || !info} onchange={(e) => toggle((e.currentTarget as HTMLInputElement).checked)} />
    <span class="tg"></span>
    <span>{info?.enabled ? "On" : "Off"}</span>
  </label>
  {#if info?.error}<p class="small err">{info.error}</p>{/if}

  {#if info?.enabled}
    <div class="status small">
      <span class="led" class:up={host.relay === "ready"}></span>
      {#if host.relay === "ready"}Ready for phones, at home or away
      {:else if host.relay === "error"}Cannot reach mydj.seventhmc.com. Trying again.
      {:else}Connecting{/if}
    </div>
    <p class="small muted">On the phone, open <span class="mono">mydj.seventhmc.com</span> (or the MyDJ Phone app) and pair once. The link is encrypted end to end between the phone and this PC: the website only introduces them and cannot hear or change anything.</p>

    <div class="pairing">
      {#if host.code}
        <div class="code mono" aria-label="Pairing code">{shown(host.code.code)}</div>
        <p class="small muted">Type this on the phone. It works once, for {Math.floor(left / 60)}:{String(left % 60).padStart(2, "0")} more.</p>
      {:else}
        <button class="btn primary" disabled={busy || host.relay !== "ready"} onclick={newCode}>Pair a phone</button>
      {/if}
    </div>

    {#if host.phones.length}
      <ul class="phones">
        {#each host.phones as p (p.pid)}
          <li><span class="led up"></span><span>Phone</span><span class="muted small">{p.listening ? (p.saver ? "listening, data saver" : "listening") : "connected"}</span></li>
        {/each}
      </ul>
    {:else}
      <p class="small muted">No phone connected.</p>
    {/if}

    {#if info.phones}
      <p class="small">This PC is silent while a phone is connected: the music plays only on the phone.</p>
    {:else if info.pcMuted}
      <div class="row">
        <span class="small">This PC's speakers are off while a phone has the music.</span>
        <button class="btn" onclick={() => remote.pcSpeakers(true).then(refresh)}>Turn them on</button>
      </div>
    {/if}

    <button class="btn ghost" onclick={unpairAll}>Sign out every phone</button>
  {/if}
</div>

<style>
  .status { display: flex; gap: 8px; align-items: center; }
  .pairing { display: grid; gap: 6px; justify-items: start; }
  .code { font-size: 30px; letter-spacing: 0.08em; color: var(--text); }
  .phones { list-style: none; margin: 0; padding: 0; display: grid; gap: 6px; }
  .phones li { display: flex; gap: 10px; align-items: center; }
  .row { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; }
</style>
