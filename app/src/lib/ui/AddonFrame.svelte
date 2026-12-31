<script lang="ts">
  // An addon's own page. It is somebody else's code, so it lives in a sandboxed frame with no
  // origin, no network and no way into MyDJ: it can send messages to its own program, nothing more.
  import { onMount } from "svelte";
  import { addons, onAddonPage } from "../engine";
  import { app } from "../state.svelte";

  let { id, name, running }: { id: string; name: string; running: boolean } = $props();
  let frame = $state<HTMLIFrameElement>();

  const VARS = ["bg", "panel", "raise", "well", "line", "line-hi", "text", "text-2", "muted", "accent", "accent-ink", "danger"];
  // The frame has no origin to name, so "*". Its policy keeps it on the addon's page.
  const post = (m: unknown) => frame?.contentWindow?.postMessage(m, "*");

  function dress() {
    const css = getComputedStyle(document.documentElement);
    post({ mydj: {
      running,
      dark: document.documentElement.dataset.mode !== "light",
      theme: Object.fromEntries(VARS.map((v) => [v, css.getPropertyValue(`--${v}`).trim()])),
    } });
  }
  $effect(() => { app.themeNow(); running; requestAnimationFrame(dress); });

  onMount(() => {
    const hear = (e: MessageEvent) => {
      if (!frame || e.source !== frame.contentWindow) return;
      addons.send(id, e.data).catch(() => post({ mydj: { running: false } }));
    };
    window.addEventListener("message", hear);
    const un = onAddonPage((from, data) => { if (from === id) post({ program: data }); });
    return () => { window.removeEventListener("message", hear); un.then((f) => f()); };
  });
</script>

<iframe bind:this={frame} src={addons.pageUrl(id)} title={name} sandbox="allow-scripts" referrerpolicy="no-referrer" onload={dress}></iframe>

<style>
  iframe { flex: 1; min-height: 0; width: 100%; border: 0; background: var(--bg); }
</style>
