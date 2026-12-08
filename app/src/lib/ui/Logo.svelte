<script lang="ts">
  // The MyDJ mark: a record with its cue point cut in at one o'clock. One colour, never rotated.
  let { size = 28, label = "" }: { size?: number; label?: string } = $props();
</script>

<svg viewBox="0 0 256 256" width={size} height={size} role={label ? "img" : undefined} aria-label={label || undefined} aria-hidden={label ? undefined : "true"}><path fill="currentColor" fill-rule="evenodd" d="M170.27 30.79A106 106 0 1 0 191.05 42.79L162.39 92.43L141.61 80.43ZM128 110a18 18 0 1 0 0 36a18 18 0 1 0 0 -36z" /></svg>
