<script lang="ts">
  // Now playing: the visuals, the song, big controls, then what comes next and how. The same
  // screen runs the live set and a deck saved on the phone.
  import type { Snippet } from "svelte";
  import { clock, MOVE_NAMES } from "../board";
  import { deckAt, type PhonePlayer } from "../phonePlayer";
  import { vizUi } from "../viz/bridge.svelte";
  import Visualizer from "./Visualizer.svelte";
  import WinterScene from "./WinterScene.svelte";
  import PlayIcon from "phosphor-svelte/lib/PlayIcon";
  import PauseIcon from "phosphor-svelte/lib/PauseIcon";
  import SkipBackIcon from "phosphor-svelte/lib/SkipBackIcon";
  import SkipForwardIcon from "phosphor-svelte/lib/SkipForwardIcon";
  import CornersOutIcon from "phosphor-svelte/lib/CornersOutIcon";

  let { p, action, chips, winter = false, still = false }: { p: PhonePlayer; action?: Snippet; chips?: Snippet; winter?: boolean; still?: boolean } = $props();

  const tl = $derived(p.timeline);
  const d = $derived(deckAt(tl, p.t));
  const next = $derived(tl && d ? tl.decks[d.index + 1] ?? null : null);
  const live = $derived(tl?.transitions.find((x) => p.t >= x.start && p.t <= x.end) ?? null);
  const coming = $derived(live ?? tl?.transitions.find((x) => x.start > p.t) ?? null);
  const later = $derived(tl && d ? tl.decks.slice(d.index + 2) : []);
  const len = $derived(d ? Math.max(1, d.end - d.start) : 1);

  // While a finger is on the bar it shows that spot; letting go jumps there.
  let drag = $state<number | null>(null);
  const pos = $derived(drag ?? (d ? Math.max(0, Math.min(len, p.t - d.start)) : 0));

  /** The song's loudness, one bar every 6 px. */
  let width = $state(0);
  const bars = $derived.by(() => {
    const n = Math.floor(width / 6);
    if (!d?.bars.length || n < 1) return [];
    let k = 0;
    return Array.from({ length: n }, (_, i) => {
      const at = d.start + ((i + 0.5) / n) * len;
      while (k < d.bars.length - 1 && d.bars[k][1] < at) k++;
      return Math.max(5, Math.min(1, d.bars[k][2]) * 44);
    });
  });
  const played = $derived((pos / len) * bars.length);

  function split(t: string) {
    const i = t.indexOf(" - ");
    return i > 0 ? { artist: t.slice(0, i), title: t.slice(i + 3) } : { artist: "", title: t };
  }

  let big = $state(false);
  function grow() {
    big = true;
    vizUi.immersive = true;
    (window as unknown as { MyDJApp?: { visualsFull?(on: boolean): void } }).MyDJApp?.visualsFull?.(true);
  }
  $effect(() => { if (big && !vizUi.immersive) big = false; });
</script>

{#if big}
  <Visualizer source={p.source} mobile />
{:else if d}
  {@const c = split(d.title)}
  <div class="pd">
    <div class="hero">
      <Visualizer source={p.source} bare />
      {#if winter}<WinterScene bpm={p.playing ? d.bpm * p.speed : 0} {still} />{/if}
      <button class="grow" onclick={grow} aria-label="Full screen visuals"><CornersOutIcon size={22} /></button>
    </div>

    <div class="side">
      <div class="song">
        <div><h1>{c.title}</h1><p>{c.artist || "Unknown artist"}</p></div>
        {@render action?.()}
      </div>

      <div class="seek">
        <svg bind:clientWidth={width} height="44" aria-hidden="true">
          {#each bars as h, i (i)}<rect x={i * 6 + 1} y={(44 - h) / 2} width="4" height={h} rx="2" class:done={i < played} />{/each}
        </svg>
        <input class="seekin" type="range" min="0" max={len} step="0.1" value={pos} aria-label="Position in this song" aria-valuetext={`${clock(pos)} of ${clock(len)}`}
               oninput={(e) => (drag = +e.currentTarget.value)}
               onchange={() => { if (drag !== null) p.seek(d.start + drag); drag = null; }} />
        <div class="times"><span>{clock(pos)}</span><span>{Math.round(d.bpm * p.speed)} BPM{d.key ? `, ${d.key}` : ""}</span><span>{clock(len)}</span></div>
      </div>

      <div class="ctl">
        <button onclick={() => p.skip(-1)} aria-label="Previous song"><SkipBackIcon size={26} weight="fill" /></button>
        <button class="play" class:on={p.playing} onclick={() => p.toggle()} aria-label={p.playing ? "Pause" : "Play"}>
          {#if p.playing}<PauseIcon size={34} weight="fill" />{:else}<PlayIcon size={34} weight="fill" />{/if}
        </button>
        <button onclick={() => p.skip(1)} disabled={!tl?.transitions.some((x) => x.start > p.t + 1)} aria-label="Next song"><SkipForwardIcon size={26} weight="fill" /></button>
      </div>

      {@render chips?.()}

      <section class="next" aria-label="Up next">
        {#if next && coming}
          {@const n = split(next.title)}
          <div class="first" class:now={!!live}>
            <span class="when">{live ? "Mixing in now" : `Next in ${clock(coming.start - p.t)}`}</span>
            <strong>{n.title}</strong>
            <span class="how">{n.artist ? `${n.artist}, ` : ""}{(MOVE_NAMES[coming.move] ?? coming.move).toLowerCase()}</span>
          </div>
        {:else}
          <div class="first"><span class="when">{clock(d.end - p.t)} left</span><strong>Last song of the set</strong></div>
        {/if}
        {#each later as q (q.index)}
          {@const s = split(q.title)}
          <button class="row" onclick={() => p.seek(q.start)}><span><strong>{s.title}</strong><span>{s.artist || "Unknown artist"}</span></span><span class="in">{clock(q.start - p.t)}</span></button>
        {/each}
        {#each tl?.queue ?? [] as q (q.path)}
          {@const s = split(q.title)}
          <div class="row"><span><strong>{s.title}</strong><span>{s.artist || "Unknown artist"}</span></span><span class="in">Planning</span></div>
        {/each}
      </section>
    </div>
  </div>
{/if}

<style>
  .pd { flex: 1; min-height: 0; overflow-y: auto; overscroll-behavior: contain; padding: 4px 0 16px; }
  .hero { position: relative; height: clamp(170px, 33dvh, 400px); margin: 0 16px; display: flex; overflow: hidden; border-radius: 28px; background: var(--s2); }
  .grow { position: absolute; top: 12px; right: 12px; width: 48px; height: 48px; display: grid; place-items: center; border: 0; border-radius: 50%; background: #0b0c0d99; color: #f2f0eb; }

  .song { display: flex; align-items: center; gap: 12px; padding: 20px 16px 4px 24px; }
  .song > div { flex: 1; min-width: 0; }
  h1 { margin: 0; font-size: 26px; font-weight: 600; line-height: 1.2; letter-spacing: -0.02em; display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; line-clamp: 2; overflow: hidden; overflow-wrap: anywhere; }
  .song p { margin: 2px 0 0; font-size: 16px; color: var(--text-2); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

  .seek { position: relative; padding: 12px 24px 0; }
  .seek svg { display: block; width: 100%; }
  rect { fill: var(--s3); }
  rect.done { fill: var(--accent); }
  .seekin { position: absolute; left: 24px; top: 8px; width: calc(100% - 48px); height: 52px; opacity: 0; touch-action: pan-y; }
  .seek:focus-within svg { outline: 2px solid var(--accent); outline-offset: 4px; border-radius: 6px; }
  .times { display: flex; justify-content: space-between; margin-top: 8px; font-size: 13px; color: var(--text-2); font-variant-numeric: tabular-nums; }

  .ctl { display: flex; gap: 8px; padding: 16px 24px 20px; }
  .ctl button { flex: 1; height: 76px; display: grid; place-items: center; border: 0; border-radius: 38px; background: var(--tonal); color: var(--on-tonal); transition: transform 90ms var(--ease-out), border-radius 200ms var(--ease-out); }
  .ctl button:active:not(:disabled) { transform: scale(0.97); border-radius: 22px; }
  .ctl button:disabled { opacity: 0.4; }
  .ctl .play { flex: 1.7; background: var(--accent); color: var(--accent-ink); }
  .ctl .play.on { border-radius: 26px; }

  .next { margin: 16px 16px 0; padding: 4px 0; border-radius: 24px; background: var(--s1); overflow: hidden; }
  .first { display: grid; padding: 14px 20px 16px; }
  .when { font-size: 13px; font-weight: 600; color: var(--text-2); font-variant-numeric: tabular-nums; }
  .now .when { color: var(--accent); }
  .first strong { margin-top: 2px; font-size: 18px; font-weight: 600; }
  .how { font-size: 14px; color: var(--text-2); }
  .row { width: 100%; min-height: 64px; display: flex; align-items: center; gap: 16px; padding: 8px 20px; border: 0; background: none; text-align: left; }
  button.row:active { background: var(--s2); }
  .row > span:first-child { flex: 1; min-width: 0; display: grid; }
  .row strong { font-size: 15px; font-weight: 500; }
  .row span span, .in { font-size: 13px; color: var(--text-2); font-variant-numeric: tabular-nums; }
  strong, .how, .row span span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

  /* Sideways: the picture on the left, everything else beside it. */
  @media (min-width: 641px) {
    .pd { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.15fr); overflow: hidden; padding: 0; }
    .hero { height: auto; margin: 0 0 16px 16px; }
    .side { min-height: 0; overflow-y: auto; padding-bottom: 16px; }
    .song { padding-top: 0; }
  }
</style>
