<script lang="ts">
  // Where the music plays: on this phone, or on the PC with the phone as its remote.
  import { phone } from "../phone.svelte";
  import { app } from "../state.svelte";
  import PhoneSheet from "./PhoneSheet.svelte";
  import DeviceMobileIcon from "phosphor-svelte/lib/DeviceMobileIcon";
  import DesktopIcon from "phosphor-svelte/lib/DesktopIcon";
  import CheckIcon from "phosphor-svelte/lib/CheckIcon";
  import SpeakerHighIcon from "phosphor-svelte/lib/SpeakerHighIcon";

  let { onclose }: { onclose: () => void } = $props();
  let busy = $state(false);
  const live = $derived(phone.status === "live");
  const off = $derived(busy || phone.switching || !live);
  const here = $derived(phone.mode === "listen");

  async function run(job: () => Promise<unknown>) {
    busy = true;
    try { await job(); } catch (e) { app.toast(e instanceof Error ? e.message : String(e), "error"); } finally { busy = false; }
  }
</script>

<PhoneSheet title="Play on" {onclose}>
  {#if !live}<p class="lost" role="status">{phone.status === "offline" ? "Your PC is offline. MyDJ reconnects when it is back." : "Connecting to your PC"}</p>{/if}
  <div class="list" role="group" aria-label="Play on">
    <button aria-pressed={here} disabled={off} onclick={() => run(() => phone.setMode("listen"))}>
      <DeviceMobileIcon size={24} />
      <span><strong>This phone</strong><span>{here ? (phone.listening ? `${phone.lag.toFixed(1)} s behind the PC${phone.relayed ? ", through the relay" : ""}` : "Sound is off") : "Move the music here"}</span></span>
      {#if here}<CheckIcon size={22} weight="bold" />{/if}
    </button>
    <button aria-pressed={!here} disabled={off} onclick={() => run(() => phone.setMode("remote"))}>
      <DesktopIcon size={24} />
      <span><strong>PC speakers</strong><span>{here ? "Use this phone as the remote" : "This phone is the remote"}</span></span>
      {#if !here}<CheckIcon size={22} weight="bold" />{/if}
    </button>
  </div>
  <label class="vol"><SpeakerHighIcon size={22} /><span class="sr">{here ? "Volume on this phone" : "PC volume"}</span>
    {#if here}<input class="mslider" type="range" min="0" max="1" step="0.01" value={app.settings.volume} oninput={(e) => app.setVolume(+e.currentTarget.value)} />
    {:else}<input class="mslider" type="range" min="0" max="1" step="0.01" value={phone.pcVolume} disabled={off} oninput={(e) => void phone.setPcVolume(+e.currentTarget.value).catch(() => {})} />{/if}
  </label>
  {#if here}
    <label class="switch"><input type="checkbox" checked={phone.listening} disabled={off} onchange={() => run(() => phone.listen(!phone.listening, true))} /><span class="tg"></span><span>Sound on this phone</span></label>
    <label class="switch"><input type="checkbox" checked={phone.saver} onchange={(e) => phone.setSaver(e.currentTarget.checked)} /><span class="tg"></span><span>Use less data</span></label>
  {/if}
</PhoneSheet>

<style>
  .lost { margin: 0 8px 12px; color: var(--text-2); }
  .list { display: grid; gap: 4px; }
  .list button { min-height: 72px; display: flex; align-items: center; gap: 16px; padding: 12px 20px; border: 0; border-radius: 6px; background: var(--s2); text-align: left; transition: background 160ms var(--ease-out); }
  .list button:first-child { border-radius: 24px 24px 6px 6px; }
  .list button:last-child { border-radius: 6px 6px 24px 24px; }
  .list button[aria-pressed="true"] { background: var(--tonal); color: var(--on-tonal); }
  .list button:disabled { opacity: 0.6; }
  .list span { flex: 1; min-width: 0; display: grid; }
  .list strong { font-size: 16px; font-weight: 600; }
  .list span span { font-size: 13px; color: var(--text-2); }
  .vol { display: flex; align-items: center; gap: 16px; padding: 16px 8px 8px; color: var(--text-2); }
  .vol input { flex: 1; min-width: 0; }
  .switch { padding: 0 8px; }
  .sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
</style>
