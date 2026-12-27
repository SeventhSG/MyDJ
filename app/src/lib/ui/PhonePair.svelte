<script lang="ts">
  // The pairing code field: on the start page until the PC is connected, and always in Settings.
  import { phone } from "../phone.svelte";
  import { haptics } from "../phoneNative.svelte";

  let { onpaired }: { onpaired?: () => void } = $props();
  let code = $state("");
  let err = $state("");
  let busy = $state(false);

  async function submit(e: Event) {
    e.preventDefault();
    busy = true;
    err = await phone.pair(code);
    busy = false;
    haptics.play(err ? "bad" : "good");
    if (!err) { code = ""; onpaired?.(); }
  }
</script>

<form onsubmit={submit}>
  <label for="pair-code">Code from your PC</label>
  <input id="pair-code" class="input code mono" autocapitalize="characters" autocomplete="off" spellcheck="false" maxlength="16"
         enterkeyhint="go" placeholder="XXXX XXX XXX" bind:value={code} />
  {#if err}<p class="err" role="alert">{err}</p>{/if}
  <button class="btn primary" disabled={busy || code.replace(/[^0-9a-z]/gi, "").length !== 10}>{busy ? "Pairing" : "Pair"}</button>
</form>

<style>
  form { display: grid; gap: 12px; }
  label { font-size: 14px; font-weight: 600; }
  form .code { width: 100%; height: 72px; padding: 0 12px; font-size: 24px; letter-spacing: 0.06em; text-transform: uppercase; text-align: center; border-radius: 20px; }
  form .btn { height: 56px; border-radius: 28px; font-size: 16px; }
  .err { margin: 0; font-size: 15px; line-height: 1.5; color: var(--danger); }
</style>
