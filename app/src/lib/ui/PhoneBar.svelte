<script lang="ts">
  // On the phone: play the set here, and how the link to the PC is doing.
  import { phone } from "../phone.svelte";
  import { app } from "../state.svelte";
  import HeadphonesIcon from "phosphor-svelte/lib/HeadphonesIcon";
  import StopIcon from "phosphor-svelte/lib/StopIcon";

  let busy = $state(false);

  async function toggle() {
    busy = true;
    try {
      await phone.listen(!phone.listening, true);
    } catch (e) {
      app.toast(String(e), "error");
    } finally {
      busy = false;
    }
  }
</script>

<div class="pbar" class:live={phone.listening}>
  {#if phone.status === "offline"}
    <span class="state"><span class="led"></span>Your PC went offline</span>
  {:else if phone.status === "lost" || phone.status === "connecting"}
    <span class="state"><span class="led"></span>Reconnecting to the PC</span>
  {:else if phone.listening}
    <span class="state"><span class="led up"></span>On this phone<span class="muted mono">{phone.lag.toFixed(1)} s behind{phone.relayed ? ", via relay" : ""}</span></span>
  {:else}
    <span class="state muted">Not playing. Tap Listen here: the PC stays silent while you are connected.</span>
  {/if}
  <div class="acts">
    <label class="mini">
      <input type="checkbox" checked={phone.saver} onchange={(e) => phone.setSaver((e.currentTarget as HTMLInputElement).checked)} />
      Data saver
    </label>
    <button class="btn" class:primary={!phone.listening} disabled={busy || phone.status !== "live"} onclick={toggle}>
      {#if phone.listening}<StopIcon size={15} />Stop here{:else}<HeadphonesIcon size={15} />Listen here{/if}
    </button>
  </div>
</div>

<style>
  .pbar {
    position: fixed; left: 0; right: 0; bottom: 0; z-index: 60;
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
    padding: 8px 12px calc(8px + env(safe-area-inset-bottom));
    background: var(--panel, var(--bg)); border-top: 1px solid var(--line);
    font-size: 13px;
  }
  .state { display: flex; align-items: center; flex-wrap: wrap; column-gap: 8px; min-width: 0; line-height: 1.3; font-size: 12px; }
  .pbar { padding-left: max(12px, env(safe-area-inset-left)); padding-right: max(12px, env(safe-area-inset-right)); }
  @media (max-height: 500px) { .pbar { padding-top: 5px; padding-bottom: calc(5px + env(safe-area-inset-bottom)); } .btn { height: 32px; } }
  .acts { display: flex; align-items: center; gap: 10px; flex: none; }
  .mini { display: flex; align-items: center; gap: 6px; color: var(--muted); font-size: 12px; }
  .btn { display: inline-flex; align-items: center; gap: 6px; height: 36px; }
</style>
