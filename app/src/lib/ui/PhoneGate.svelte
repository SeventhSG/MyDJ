<script lang="ts">
  // On the phone, before the deck: pair with the PC, or wait for it.
  import { phone } from "../phone.svelte";
  import Logo from "./Logo.svelte";

  let code = $state("");
  let err = $state("");
  let busy = $state(false);

  async function submit(e: Event) {
    e.preventDefault();
    busy = true;
    err = await phone.pair(code);
    busy = false;
  }
</script>

<div class="gate">
  <div class="card">
    <Logo />
    {#if phone.status === "pair"}
      <h1 class="h2">Pair with your PC</h1>
      <p class="muted">On the PC, open MyDJ, go to Settings, Phone, and press Pair a phone. Type the code it shows. It works from anywhere: the PC and this phone do not need the same Wi-Fi.</p>
      <form onsubmit={submit}>
        <input class="input code mono" autocapitalize="characters" autocomplete="off" spellcheck="false" maxlength="13" placeholder="XXXX XXX XXX"
               bind:value={code} aria-label="Pairing code" />
        <button class="btn primary" disabled={busy || code.replace(/[^0-9a-z]/gi, "").length !== 10}>{busy ? "Pairing" : "Pair"}</button>
      </form>
      {#if err}<p class="small err">{err}</p>{/if}
    {:else if phone.status === "offline"}
      <h1 class="h2">Your PC is not online</h1>
      <p class="muted">Open MyDJ on the PC and keep it connected to the internet. This page joins it by itself.</p>
      <button class="btn ghost" onclick={() => phone.forget()}>Pair with another PC</button>
    {:else if phone.status === "old"}
      <h1 class="h2">Update MyDJ on your PC</h1>
      <p class="muted">This phone app is newer than MyDJ on the PC. Update the PC (Settings, About), then reload this page.</p>
    {:else}
      <h1 class="h2">Connecting to your PC</h1>
      <p class="muted">Making an encrypted link to your PC. MyDJ must be open there, with Phone turned on in Settings.</p>
    {/if}
  </div>
</div>

<style>
  .gate { position: fixed; inset: 0; z-index: 100; display: grid; place-items: center; padding: 24px; background: var(--bg); }
  .card { width: min(380px, 100%); display: grid; grid-template-columns: minmax(0, 1fr); gap: 14px; }
  form { display: flex; gap: 8px; }
  .code { flex: 1; min-width: 0; font-size: 20px; letter-spacing: 0.08em; text-transform: uppercase; text-align: center; height: 48px; }
  form .btn { height: 48px; padding: 0 20px; }
  h1 { margin: 6px 0 0; }
  p { margin: 0; }
</style>
