<script lang="ts">
  // The visuals in a window of their own. This page never starts the app: no announcements, no
  // sounds, no phone link. It listens for the clock the audio core broadcasts and reads the
  // speakers' band levels itself; the plan comes from the main window.
  import { onMount } from "svelte";
  import Visualizer from "$lib/ui/Visualizer.svelte";
  import VisualDisplay from "$lib/ui/VisualDisplay.svelte";
  import { popoutSource } from "$lib/viz/bridge.svelte";
  import MidnightShow from "$lib/ui/MidnightShow.svelte";
  import { followMidnight } from "$lib/viz/midnight.svelte";
  import { applyTheme, seasonalTheme } from "$lib/themes";

  function theme() {
    try {
      const s = JSON.parse(localStorage.getItem("mydj.settings") ?? "{}");
      applyTheme(seasonalTheme(!!s.seasonal) ?? s.theme ?? "signal");
    } catch { applyTheme("signal"); }
  }

  const display = typeof location !== "undefined" ? new URLSearchParams(location.search).get("display") : null;
  const channel = display && /^[a-f0-9-]{36}$/.test(display) ? display : null;
  const popout = channel ? null : popoutSource();

  onMount(() => {
    theme();
    // A theme chosen in the main window shows here too.
    const on = (e: StorageEvent) => { if (e.key === "mydj.settings") theme(); };
    window.addEventListener("storage", on);
    document.title = "MyDJ Visuals";
    const unfollow = channel ? undefined : followMidnight();
    return () => { unfollow?.(); window.removeEventListener("storage", on); popout?.dispose(); };
  });
</script>

{#if channel}
  <VisualDisplay {channel} />
{:else if popout}
  <div class="page"><Visualizer source={popout.source} popout /></div>
  <MidnightShow visuals full />
{/if}

<style>
  .page { height: 100vh; height: 100dvh; display: flex; }
</style>
