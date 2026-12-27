<script lang="ts">
  // On the phone, before the deck: pair with the PC, or wait for it.
  import { phone } from "../phone.svelte";
  import { offline } from "../offline.svelte";
  import Logo from "./Logo.svelte";
  import PhonePair from "./PhonePair.svelte";

  let { onsaved }: { onsaved: () => void } = $props();
</script>

<div class="gate">
  <div class="card">
    <span class="mark"><Logo size={72} /></span>
    {#if phone.status === "pair" || phone.pairing}
      <h1 class="h2">Pair with your PC</h1>
      <p class="muted">On the PC, open MyDJ, go to Settings, Phone, and press Pair a phone. Type the code it shows. It works from anywhere: the PC and this phone do not need the same Wi-Fi.</p>
    {:else if phone.status === "offline"}
      <h1 class="h2">Your PC is not online</h1>
      <p class="muted">Open MyDJ on the PC and keep it connected to the internet. This page joins it by itself.</p>
      <p class="muted">New PC, or it does not connect? Press Pair a phone on the PC and type the code here.</p>
    {:else if phone.status === "old"}
      <h1 class="h2">Update MyDJ on your PC</h1>
      <p class="muted">This phone app is newer than MyDJ on the PC. Update the PC (Settings, About), then reload this page.</p>
    {:else}
      <h1 class="h2">Connecting to your PC</h1>
      <p class="muted">Making an encrypted link to your PC. MyDJ must be open there, with Phone turned on in Settings.</p>
      <p class="muted">Not connecting? Press Pair a phone on the PC and type the code here.</p>
    {/if}
    <PhonePair />
    {#if offline.decks.length}
      <button class="btn" onclick={onsaved}>Play a saved deck ({offline.decks.length})</button>
    {/if}
  </div>
</div>

<style>
  .gate { flex: 1; min-height: 0; overflow-y: auto; display: grid; align-items: center; padding: 24px; }
  .card { width: min(420px, 100%); margin: 0 auto; display: grid; gap: 16px; }
  .mark { color: var(--accent); margin-bottom: 8px; }
  .gate .btn { height: 56px; border-radius: 28px; font-size: 16px; }
  .gate h1 { margin: 0; font-size: 28px; line-height: 1.2; letter-spacing: -0.02em; }
  p { margin: 0; font-size: 15px; line-height: 1.5; }
</style>
