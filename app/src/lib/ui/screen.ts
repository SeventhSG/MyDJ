import { onPhone } from "../phone.svelte";

/** Pixels per CSS pixel for the deck's canvases. Phones have 2.5 to 4: drawing at that density
 *  costs a lot and nobody can tell 1.5 from 3 on a moving waveform. */
export function canvasScale(): number {
  const d = window.devicePixelRatio || 1;
  return onPhone ? Math.min(1.5, d) : d;
}

/** Calls back with true while the element is on screen, false while it is scrolled away or
 *  hidden, so a canvas only redraws when someone can see it. Returns the cleanup. */
export function watchVisible(el: Element, cb: (on: boolean) => void): () => void {
  if (typeof IntersectionObserver === "undefined") return () => {};
  const io = new IntersectionObserver((es) => cb(es.some((e) => e.isIntersecting)));
  io.observe(el);
  return () => io.disconnect();
}
