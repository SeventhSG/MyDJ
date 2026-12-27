<script lang="ts">
  // The opening. It takes over from Android's splash screen with the mark in the same place and
  // size, lets it ring out once, and sets it down in the app bar while the page comes up around it.
  // It lies over the working app and never holds it up: taps go straight through.
  import { onMount } from "svelte";
  import Logo from "./Logo.svelte";

  /** `onpaint` runs as the app's own colours appear. */
  let { onpaint, ondone }: { onpaint: () => void; ondone: () => void } = $props();
  type Native = { opened?(): void; splashShift?(): string; bars?(top: string, bottom: string): void };
  const native = (window as unknown as { MyDJApp?: Native }).MyDJApp;
  const DARK = "#0b0c0d";                       // the splash colour (res/values/styles.xml)
  const SIZE = 171;                             // the splash icon's mark, in dp
  const [dx, dy] = (native?.splashShift?.() ?? "0,0").split(",").map((v) => +v || 0);

  let back: HTMLDivElement, mark: HTMLDivElement, rings: HTMLDivElement;

  onMount(() => {
    const anims: Animation[] = [];
    let over = false, painted = false;
    const paint = () => { if (!painted) { painted = true; onpaint(); } };
    const end = () => { if (over) return; over = true; paint(); for (const a of anims) a.cancel(); ondone(); };
    const run = (el: Element, frames: Keyframe[], o: KeyframeAnimationOptions) => { const a = el.animate(frames, { fill: "both", ...o }); anims.push(a); return a; };

    let begun = false;
    const begin = () => {
      if (begun || over) return;
      begun = true;
      if (matchMedia("(prefers-reduced-motion: reduce)").matches) {
        paint();
        run(mark, [{ opacity: 1 }, { opacity: 0 }], { duration: 160 });
        run(back, [{ opacity: 1 }, { opacity: 0 }], { duration: 200 }).onfinish = end;
        return;
      }
      const OUT = "cubic-bezier(0.16, 1, 0.3, 1)", MOVE = "cubic-bezier(0.3, 0, 0, 1)", TURN = 520;
      run(mark.firstElementChild!, [{ transform: "scale(1)" }, { transform: "scale(0.9)", offset: 0.3 }, { transform: "scale(1)" }], { duration: 420, easing: OUT });
      [...rings.children].forEach((r, i) => run(r, [{ transform: "scale(0.8)", opacity: 0 }, { opacity: 0.7, offset: 0.2 }, { transform: `scale(${1.7 + i * 0.75})`, opacity: 0 }], { duration: 820, delay: 110 + i * 80, easing: OUT }));
      setTimeout(paint, TURN);
      run(back, [{ opacity: 1 }, { opacity: 0 }], { duration: 300, delay: TURN, easing: "linear" });

      // Down into the app bar, or the get started cards' bar when they are up.
      const homes = document.querySelectorAll<HTMLElement>("[data-mark]"), home = homes[homes.length - 1];
      const from = mark.getBoundingClientRect(), to = home?.getBoundingClientRect();
      if (to) {
        run(home, [{ opacity: 0 }, { opacity: 0 }], { duration: TURN + 500 });
        run(mark, [{ transform: "none" }, { transform: `translate(${to.left + to.width / 2 - from.left - from.width / 2}px, ${to.top + to.height / 2 - from.top - from.height / 2}px) scale(${to.width / from.width})` }],
          { duration: 500, delay: TURN, easing: MOVE });
      } else run(mark, [{ opacity: 1 }, { opacity: 0 }], { duration: 200, delay: TURN });
      document.querySelectorAll(".papp main, .papp nav, .tour .track, .tour footer").forEach((el, i) =>
        run(el, [{ transform: "translateY(36px)", opacity: 0 }, { transform: "none", opacity: 1 }], { duration: 480, delay: TURN + 80 + (i % 2) * 70, easing: OUT }));
      Promise.all(anims.map((a) => a.finished)).then(end, () => {});
    };

    native?.bars?.(DARK, DARK);
    let late: ReturnType<typeof setTimeout> | undefined;
    if (native?.opened) {                       // starts when Android has really lifted its splash
      window.addEventListener("mydj-open", begin, { once: true });
      late = setTimeout(begin, 1500);
      native.opened();
    } else late = setTimeout(begin, 60);
    const stuck = setTimeout(end, 4500);
    return () => { over = true; clearTimeout(late); clearTimeout(stuck); window.removeEventListener("mydj-open", begin); for (const a of anims) a.cancel(); };
  });
</script>

<div class="intro" aria-hidden="true" style:--x={`${dx}px`} style:--y={`${dy}px`} style:--size={`${SIZE}px`}>
  <div class="back" bind:this={back} style:background={DARK}></div>
  <div class="rings" bind:this={rings}><i></i><i></i><i></i></div>
  <div class="mark" bind:this={mark}><div><Logo size={SIZE} /></div></div>
</div>

<style>
  .intro { position: fixed; inset: 0; z-index: 100; overflow: hidden; pointer-events: none; }
  .back { position: absolute; inset: 0; }
  .mark, .rings { position: absolute; left: calc(50% + var(--x) - var(--size) / 2); top: calc(50% + var(--y) - var(--size) / 2); width: var(--size); height: var(--size); }
  .mark { color: #ff6a2b; }
  .mark div { display: grid; }
  .rings i { position: absolute; inset: 9%; border: 2px solid #ff6a2b; border-radius: 50%; opacity: 0; }
</style>
