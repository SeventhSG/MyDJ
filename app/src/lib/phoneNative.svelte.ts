// What the Android app adds to the page: haptic feedback, and saving a mix with the app in the
// background (SaveService.java). In a browser there is no native side and all of this does nothing.

type Native = { haptic?(kind: string): void; saving?(json: string): void; saved?(json: string): void; wantsSaved?(): boolean };
const native = () => (typeof window === "undefined" ? undefined : (window as unknown as { MyDJApp?: Native }).MyDJApp);
const KEY = "mydj.phone.haptics";

class Haptics {
  on = $state(typeof localStorage === "undefined" || localStorage.getItem(KEY) !== "0");
  get here() { return !!native()?.haptic; }
  set(on: boolean) { this.on = on; localStorage.setItem(KEY, on ? "1" : "0"); if (on) this.play("on"); }
  play(kind: "tap" | "on" | "off" | "tick" | "good" | "bad") { if (this.on) native()?.haptic?.(kind); }
}
export const haptics = new Haptics();

/** One place for the whole app: buttons and switches answer a tap, sliders tick while dragged. */
export function startHaptics(): () => void {
  const click = (e: Event) => {
    if (!e.isTrusted || !(e.target instanceof Element)) return;
    const box = e.target.closest<HTMLInputElement>("input[type=checkbox], input[type=radio]");
    if (box) { haptics.play(box.checked ? "on" : "off"); return; }
    if (e.target.closest("button, a[href], summary, select")) haptics.play("tap");
  };
  let slider: HTMLInputElement | null = null, notch = 0;
  const at = (r: HTMLInputElement) => {
    const min = +r.min || 0, max = +(r.max || 100), step = +r.step || 1;
    return Math.round((+r.value - min) / Math.max(step, (max - min) / 24));
  };
  const down = (e: Event) => {
    const r = e.target;
    slider = r instanceof HTMLInputElement && r.type === "range" ? r : null;
    if (slider) notch = at(slider);
  };
  const input = (e: Event) => {
    if (!slider || e.target !== slider || !e.isTrusted) return;
    const n = at(slider);
    if (n === notch) return;
    notch = n;
    // The ends, and the flat middle of an equalizer band, feel firmer.
    const v = +slider.value;
    haptics.play(v === +slider.min || v === +slider.max || (v === 0 && +slider.min < 0) ? "tap" : "tick");
  };
  document.addEventListener("click", click, true);
  document.addEventListener("pointerdown", down, true);
  document.addEventListener("input", input, true);
  return () => {
    document.removeEventListener("click", click, true);
    document.removeEventListener("pointerdown", down, true);
    document.removeEventListener("input", input, true);
  };
}

let last = "", lastAt = 0;
/** The notification's progress. Android drops updates that come too fast. */
export function saving(job: { name: string; stage: string; done: number }) {
  const percent = Math.floor(Math.max(0, Math.min(1, job.done)) * 100);
  const key = `${job.name}|${job.stage}`;
  if (key === last && (performance.now() - lastAt < 500)) return;
  last = key; lastAt = performance.now();
  native()?.saving?.(JSON.stringify({ name: job.name, stage: job.stage, percent }));
}
export function saveEnded(result: "done" | "failed" | "cancelled", name = "", why = "") {
  last = "";
  if (result !== "cancelled") haptics.play(result === "done" ? "good" : "bad");
  native()?.saved?.(JSON.stringify({ result, name, why }));
}
export const wantsSaved = () => native()?.wantsSaved?.() ?? false;
export const inApp = () => !!native()?.saving;
