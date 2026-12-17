<script lang="ts">
  import type { DeckPlan, TransitionPlan } from "../engine";

  let { left, right, transition }: {
    left: DeckPlan | null; right: DeckPlan | null; transition: TransitionPlan | null;
  } = $props();

  // Like the Camelot wheel: 12 at the top, numbers running clockwise like a clock.
  const positions = Array.from({ length: 12 }, (_, i) => {
    const angle = (i + 1) * Math.PI / 6;
    return { n: i + 1, x: Math.sin(angle), y: -Math.cos(angle) };
  });
  const labels: Record<string, string> = {
    same: "Same key",
    relative: "Relative major and minor",
    adjacent: "Neighboring keys",
    boost: "Energy lift",
    diagonal: "Neighboring key and mode change",
    clash: "Harmonic clash",
    unknown: "Key match uncertain",
  };
  const pair = $derived(transition && left && right
    && [transition.a, transition.b].includes(left.index)
    && [transition.a, transition.b].includes(right.index) ? transition : null);
  const relation = $derived(pair?.key_relation ? labels[pair.key_relation] : undefined);
  const incoming = $derived(pair?.b === left?.index ? "A" : "B");
</script>

<details class="keys">
  <summary>Key wheel</summary>
  <div class="popover">
    <div class="deck-keys mono">
      <span>A <b>{left?.musical_key ?? left?.key ?? "--"}</b></span>
      <span>B <b>{right?.musical_key ?? right?.key ?? "--"}</b></span>
    </div>
    <div class="wheel" aria-hidden="true">
      {#each positions as { n, x, y } (n)}
        {#each ["B", "A"] as mode}
          {@const key = `${n}${mode}`}
          {@const radius = mode === "B" ? 41 : 31}
          <span class="key mono" class:left={left?.key === key} class:right={right?.key === key}
            style:left={`${50 + x * radius}%`} style:top={`${50 + y * radius}%`}>
            {key}
          </span>
        {/each}
      {/each}
      <div class="center">
        <span>Major outside</span>
        <span>Minor inside</span>
        <b>{left?.key ?? "--"} / {right?.key ?? "--"}</b>
      </div>
    </div>
    {#if relation}<div class="relation">{relation}</div>{/if}
    {#if pair?.key_shift_hint}
      {@const [shift, key] = pair.key_shift_hint}
      <div class="hint mono">Shift option for {incoming} · {shift > 0 ? "+" : ""}{shift} semitone to {key}</div>
    {/if}
  </div>
</details>

<style>
  .keys { position: relative; }
  summary { cursor: pointer; color: var(--muted); font: 600 9px/1 var(--sans); letter-spacing: 0.1em; text-transform: uppercase; padding: 4px 0; }
  summary:hover, details[open] summary { color: var(--text); }
  summary:focus-visible { outline: 1px solid var(--accent); outline-offset: 3px; }
  .popover {
    position: absolute; z-index: 4; right: 0; top: calc(100% + 10px);
    width: 256px; padding: 10px; background: var(--panel); border: 1px solid var(--line);
    border-radius: var(--radius); box-shadow: 0 8px 24px #0005;
  }
  .deck-keys { display: flex; justify-content: space-between; gap: 8px; color: var(--muted); font-size: 10px; }
  .deck-keys b { color: var(--text); }
  .wheel {
    position: relative; width: 100%; aspect-ratio: 1; margin: 4px 0;
    background: radial-gradient(circle, var(--well) 34%, var(--line) 34.5%, var(--well) 35%, var(--well) 64%, transparent 64.5%);
  }
  .key {
    position: absolute; transform: translate(-50%, -50%); min-width: 22px; text-align: center;
    padding: 2px; border: 1px solid transparent; border-radius: 4px; color: var(--muted); font-size: 10px;
  }
  .key.left { background: var(--accent); color: var(--accent-ink); }
  .key.right { border-color: var(--text); color: var(--text); }
  .key.left.right { color: var(--accent-ink); }
  .center { position: absolute; inset: 36% 25%; display: grid; align-content: center; gap: 4px; text-align: center; color: var(--muted); font-size: 10px; }
  .center b { color: var(--text); }
  .relation { padding: 4px 3px 2px; text-align: center; font-size: 11px; color: var(--text); }
  .hint { margin-top: 5px; text-align: center; color: var(--muted); font-size: 10px; }
</style>
