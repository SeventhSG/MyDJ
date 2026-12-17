<script lang="ts">
  import { app } from "../state.svelte";
  const value = $derived(app.settings.creativity);
</script>

<label>
  <span>Creativity <strong>{value}%</strong></span>
  <input type="range" min="0" max="100" step="5" value={value}
    oninput={(e) => { app.settings.creativity = e.currentTarget.valueAsNumber; app.save(); }} />
  <span class="small muted"><span>Smooth</span><span>Balanced</span><span>Adventurous</span></span>
</label>

<style>
  label { display: grid; gap: 6px; margin: 12px 0; }
  label > span { display: flex; justify-content: space-between; }
  strong { color: var(--accent); font-variant-numeric: tabular-nums; }
  input { width: 100%; margin: 0; accent-color: var(--accent); cursor: pointer; }
</style>
