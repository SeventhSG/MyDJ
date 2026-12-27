<script lang="ts">
  import { sleep } from "../phoneSleep.svelte";
  import PhoneSheet from "./PhoneSheet.svelte";
  import CheckIcon from "phosphor-svelte/lib/CheckIcon";

  let { onclose }: { onclose: () => void } = $props();
  const CHOICES: [number | "song", string][] = [[0, "Off"], [15, "15 minutes"], [30, "30 minutes"], [45, "45 minutes"], [60, "1 hour"], ["song", "When this song ends"]];
</script>

<PhoneSheet title="Sleep timer" {onclose}>
  <p>{sleep.mode && sleep.mode !== "song" ? `Stops in ${sleep.label}.` : "The music fades out, then pauses."}</p>
  <div role="group" aria-label="Sleep timer">
    {#each CHOICES as [v, name] (v)}
      <button aria-pressed={sleep.mode === v} onclick={() => { sleep.set(v); onclose(); }}>{name}{#if sleep.mode === v}<CheckIcon size={22} weight="bold" />{/if}</button>
    {/each}
  </div>
</PhoneSheet>

<style>
  p { margin: 0 8px 12px; color: var(--text-2); }
  div { display: grid; gap: 4px; }
  button { min-height: 56px; display: flex; align-items: center; justify-content: space-between; padding: 0 20px; border: 0; border-radius: 6px; background: var(--s2); color: var(--text); font-size: 16px; text-align: left; }
  button:first-child { border-radius: 24px 24px 6px 6px; }
  button:last-child { border-radius: 6px 6px 24px 24px; }
  button[aria-pressed="true"] { background: var(--tonal); color: var(--on-tonal); font-weight: 600; }
</style>
