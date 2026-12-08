<script lang="ts">
  import PuzzlePieceIcon from "phosphor-svelte/lib/PuzzlePieceIcon";
</script>

<section class="addons">
  <h1 class="h1">Addons</h1>
  <p class="muted lead">Addons add a panel or a voice to MyDJ. They live in their own folder, declare what they need in a manifest, and only get the parts of MyDJ they asked for.</p>

  <div class="empty">
    <PuzzlePieceIcon size={28} />
    <div>
      <h2 class="h2">No addons installed</h2>
      <p class="muted">DEX, the party assistant, is the first one planned. Drop an addon folder into the MyDJ addons folder and it shows up here.</p>
    </div>
  </div>

  <div class="spec">
    <div class="label">MANIFEST</div>
    <pre class="mono">{`{
  "id": "dex",
  "name": "DEX",
  "version": "0.1.0",
  "panel": "panel.html",
  "permissions": ["now-playing", "request", "announce"]
}`}</pre>
  </div>
</section>

<style>
  .addons { flex: 1; overflow: auto; padding: 24px 32px; display: grid; align-content: start; gap: 18px; max-width: 860px; }
  .lead { margin: 0; max-width: 64ch; }
  .empty { display: flex; gap: 18px; align-items: start; padding: 28px; border: 1px dashed var(--line); border-radius: var(--radius); color: var(--muted); }
  .empty p { margin: 6px 0 0; max-width: 56ch; }
  .empty .h2 { color: var(--text); }
  .spec { background: var(--panel); border: 1px solid var(--line); border-radius: var(--radius); padding: 14px; }
  .label { font: 500 10px/1.2 var(--mono); letter-spacing: 0.08em; color: var(--muted); }
  pre { margin: 10px 0 0; font-size: 12px; color: var(--muted); }
</style>
