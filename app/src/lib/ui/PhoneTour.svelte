<script lang="ts">
  // The get started cards: swipe through, or use the buttons. Android's back goes one card back.
  import { onMount } from "svelte";
  import { tour } from "../phoneTour.svelte";
  import { phone } from "../phone.svelte";
  import { onBack } from "../phoneBack";
  import Logo from "./Logo.svelte";
  import DesktopIcon from "phosphor-svelte/lib/DesktopIcon";
  import DeviceMobileIcon from "phosphor-svelte/lib/DeviceMobileIcon";
  import ArrowsLeftRightIcon from "phosphor-svelte/lib/ArrowsLeftRightIcon";
  import DownloadSimpleIcon from "phosphor-svelte/lib/DownloadSimpleIcon";
  import SpeakerHighIcon from "phosphor-svelte/lib/SpeakerHighIcon";
  import WifiSlashIcon from "phosphor-svelte/lib/WifiSlashIcon";

  const CARDS = [
    { id: "pc", title: "Your PC is the DJ", text: "MyDJ on your PC mixes the songs. This phone plays the mix, wherever you are." },
    { id: "set", title: "Pick a mood", text: "Start the AI DJ and it plans the whole set. Or choose the songs yourself in Library." },
    { id: "out", title: "Choose where it plays", text: "The button at the top moves the music between this phone and the PC speakers." },
    { id: "save", title: "Take a set with you", text: "Save a finished mix in Saved. It plays without your PC and without the internet." },
  ] as const;
  let at = $state(0);
  let track: HTMLDivElement;
  const last = $derived(at === CARDS.length - 1);

  function to(i: number) {
    const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
    track.children[i].scrollIntoView({ behavior: calm ? "auto" : "smooth", inline: "start", block: "nearest" });
  }
  onMount(() => {
    const seen = new IntersectionObserver((es) => { for (const e of es) if (e.isIntersecting) at = [...track.children].indexOf(e.target); }, { root: track, threshold: 0.6 });
    for (const c of track.children) seen.observe(c);
    return () => seen.disconnect();
  });
  $effect(() => { const i = at; return onBack(() => (i ? to(i - 1) : tour.close())); });
</script>

<div class="tour" role="dialog" aria-modal="true" aria-label="Get started">
  <header><span class="logo" data-mark><Logo size={26} /></span><h1>Get started</h1><button class="btn ghost" onclick={() => tour.close()}>Skip</button></header>
  <div class="track" bind:this={track}>
    {#each CARDS as c, i (c.id)}
      <article class:here={at === i} inert={at !== i}>
        <div class="art" aria-hidden="true">
          {#if c.id === "pc"}
            <div class="big"><DesktopIcon size={112} weight="light" /></div><div class="over br accent"><DeviceMobileIcon size={56} weight="fill" /></div>
          {:else if c.id === "set"}
            <div class="moods"><span>Chill</span><span class="accent">Groove</span><span>Hype</span></div>
          {:else if c.id === "out"}
            <div class="pair"><span><DeviceMobileIcon size={64} weight="light" /></span><span class="accent"><SpeakerHighIcon size={64} weight="fill" /></span><i><ArrowsLeftRightIcon size={28} weight="bold" /></i></div>
          {:else}
            <div class="big accent"><DownloadSimpleIcon size={112} weight="light" /></div><div class="over tl"><WifiSlashIcon size={48} /></div>
          {/if}
        </div>
        <div class="say"><h2>{c.title}</h2><p>{c.text}</p></div>
      </article>
    {/each}
  </div>
  <footer>
    <div class="dots" role="img" aria-label={`Card ${at + 1} of ${CARDS.length}`}>{#each CARDS as c, i (c.id)}<i class:on={at === i}></i>{/each}</div>
    <button class="btn primary" onclick={() => (last ? tour.close() : to(at + 1))}>{!last ? "Next" : phone.status === "pair" ? "Pair with your PC" : "Done"}</button>
  </footer>
</div>

<style>
  .tour { position: fixed; inset: 0; z-index: 85; display: flex; flex-direction: column; background: var(--bg); }
  header { flex: none; height: 64px; display: flex; align-items: center; gap: 12px; padding: 0 8px 0 20px; }
  h1 { flex: 1; margin: 0; font-size: 22px; font-weight: 600; letter-spacing: -0.02em; }
  .logo { display: grid; color: var(--accent); }
  .track { flex: 1; min-height: 0; display: flex; overflow-x: auto; scroll-snap-type: x mandatory; overscroll-behavior-x: contain; }
  article { flex: 0 0 100%; min-width: 0; scroll-snap-align: start; scroll-snap-stop: always; display: flex; flex-direction: column; gap: 28px; padding: 8px 16px 16px; }
  .art { flex: 1; min-height: 0; position: relative; display: grid; place-items: center; border-radius: 28px; background: var(--s1); overflow: hidden; }
  .art > * { opacity: 0; transform: translateY(20px) scale(0.94); transition: opacity 260ms var(--ease-out), transform 420ms var(--ease-out); }
  .here .art > * { opacity: 1; transform: none; }
  .here .art > :nth-child(2) { transition-delay: 90ms; }
  .big { width: 208px; height: 208px; display: grid; place-items: center; border-radius: 56px; background: var(--s3); }
  .over { position: absolute; width: 104px; height: 104px; display: grid; place-items: center; border-radius: 36px; background: var(--s3); box-shadow: 0 0 0 8px var(--s1); }
  .br { left: calc(50% + 36px); top: calc(50% + 32px); }
  .tl { right: calc(50% + 44px); top: calc(50% - 132px); }
  .art .accent { background: var(--accent); color: var(--accent-ink); }
  .moods { display: grid; gap: 10px; width: min(280px, 80%); }
  .moods span { height: 72px; display: flex; align-items: center; padding: 0 28px; border-radius: 36px; background: var(--s3); font-size: 26px; font-weight: 600; letter-spacing: -0.02em; }
  .moods span:nth-child(2) { margin: 0 -20px 0 20px; }
  .pair { position: relative; display: flex; gap: 8px; }
  .pair span { width: 132px; height: 176px; display: grid; place-items: center; border-radius: 40px; background: var(--s3); }
  .pair i { position: absolute; left: calc(50% - 32px); top: calc(50% - 32px); width: 64px; height: 64px; display: grid; place-items: center; border-radius: 50%; background: var(--text); color: var(--bg); box-shadow: 0 0 0 8px var(--s1); }
  .say { flex: none; padding: 0 8px; min-height: 128px; }
  h2 { margin: 0 0 10px; font-size: 30px; font-weight: 600; letter-spacing: -0.03em; line-height: 1.15; }
  p { margin: 0; max-width: 36ch; font-size: 16px; line-height: 1.5; color: var(--text-2); }
  footer { flex: none; display: flex; align-items: center; justify-content: space-between; padding: 8px 16px 20px 24px; }
  footer .btn { height: 56px !important; min-width: 128px; padding: 0 28px !important; border-radius: 28px !important; font-size: 16px !important; }
  .dots { display: flex; gap: 8px; }
  .dots i { width: 8px; height: 8px; border-radius: 4px; background: var(--outline); }
  .dots i.on { background: var(--accent); }
  @media (max-height: 500px) {
    article { flex-direction: row; align-items: stretch; gap: 24px; padding-block: 0; }
    .say { flex: 1; align-self: center; min-height: 0; }
    .art > * { zoom: 0.75; }
    footer { padding-block: 8px; }
  }
  @media (prefers-reduced-motion: reduce) { .art > * { transition: none; opacity: 1; transform: none; } }
</style>
