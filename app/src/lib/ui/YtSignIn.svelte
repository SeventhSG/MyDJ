<script lang="ts">
  // "Use my YouTube sign-in": for when YouTube asks to confirm you are not a bot. PC only; the
  // choice lives in the engine's settings, never in the ones a phone gets.
  import { open as pickFile } from "@tauri-apps/plugin-dialog";
  import { engine, type YtSignIn } from "../engine";
  import { isMac } from "../platform";

  const NAMES: Record<string, string> = { chrome: "Chrome", brave: "Brave", edge: "Edge", firefox: "Firefox" };
  let st = $state<YtSignIn | null>(null);
  let open = $state(false);
  let browser = $state("");
  let error = $state("");

  async function send(change: { browser?: string; file?: string; off?: boolean } = {}) {
    error = "";
    try {
      st = await engine.youTubeSignIn(change);
      // Firefox is the one that can usually be read, so it is offered first.
      if (!st.browsers.includes(browser)) browser = st.browsers.includes("firefox") ? "firefox" : (st.browsers[0] ?? "");
      if (change.browser || change.file) open = false;
    } catch (e) {
      error = e instanceof Error ? e.message : String(e);
    }
  }
  $effect(() => { void send(); });

  async function choose() {
    const file = await pickFile({ multiple: false, title: "Pick your cookies.txt file", filters: [{ name: "cookies.txt", extensions: ["txt"] }] }).catch(() => null);
    if (typeof file === "string") await send({ file });
  }
</script>

<div class="signin">
  <div class="line">
    {#if st?.on}
      <span class="now">{st.missing ? "YouTube sign-in: the cookies.txt file is gone." : `YouTube sign-in: on, from ${st.browser ? NAMES[st.browser] : "a cookies.txt file"}. Used only when YouTube refuses a download without it.`}</span>
      <button class="btn sm ghost" onclick={() => (open = !open)} aria-expanded={open}>Change</button>
      <button class="btn sm" onclick={() => send({ off: true })}>Stop using it</button>
    {:else}
      <button class="btn sm ghost" onclick={() => (open = !open)} aria-expanded={open}>Use my YouTube sign-in</button>
    {/if}
  </div>
  {#if open && st}
    <div class="box">
      <p>For when YouTube asks to confirm you are not a bot. MyDJ reads that browser's YouTube sign-in on this computer only, and uses it only when YouTube refuses a download without it. It goes to YouTube and nowhere else.</p>
      <p><b>A spare account is safer:</b> downloading this way can get an account restricted.</p>
      {#if isMac}<p>Your Mac may ask for your keychain password.</p>
      {:else}<p>On Windows, Chrome, Edge and Brave often cannot be read: they lock the sign-in while open and encrypt it. Firefox or a cookies.txt file works better.</p>{/if}
      <div class="line">
        {#if st.browsers.length}
          <select class="input" bind:value={browser} aria-label="Browser">
            {#each st.browsers as b (b)}<option value={b}>{NAMES[b]}</option>{/each}
          </select>
          <button class="btn" onclick={() => send({ browser })} disabled={!browser}>Use this browser</button>
        {:else}
          <span class="muted">No Chrome, Brave, Edge or Firefox profile found here.</span>
        {/if}
        <button class="btn" onclick={choose}>Pick a cookies.txt file</button>
      </div>
      <p class="muted">A cookies.txt file is a sign-in too: keep it to yourself. The downloader may update it.</p>
    </div>
  {/if}
  {#if error}<p class="bad" role="alert">{error}</p>{/if}
</div>

<style>
  .signin { display: grid; gap: 8px; min-width: 0; font-size: 13px; }
  .line { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
  .now { flex: 1; min-width: 200px; }
  .box { display: grid; gap: 8px; padding: 10px 12px; border-radius: var(--radius-sm); background: var(--well); box-shadow: inset 0 0 0 1px var(--line); }
  p { margin: 0; line-height: 1.5; }
  .bad { color: var(--danger); }
</style>
