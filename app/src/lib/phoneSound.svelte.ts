// The equalizer and mono sound for the music this phone plays itself (the live mix in Listen mode,
// and saved decks). With both off the players are left alone. With one on, the sound goes through
// the browser's audio graph, and back to the plain player if that graph ever stops.

const KEY = "mydj.phone.sound";
export const EQ_MAX = 12;
export const BANDS = [
  { hz: 60, label: "60" }, { hz: 150, label: "150" }, { hz: 400, label: "400" },
  { hz: 1000, label: "1k" }, { hz: 2400, label: "2.4k" }, { hz: 12000, label: "12k" },
] as const;
export const PRESETS: { name: string; gains: number[] }[] = [
  { name: "Flat", gains: [0, 0, 0, 0, 0, 0] },
  { name: "More bass", gains: [6, 4, 1, 0, 0, 0] },
  { name: "Less bass", gains: [-6, -4, -1, 0, 0, 0] },
  { name: "Vocals", gains: [-3, -1, 1, 4, 3, 0] },
  { name: "Bright", gains: [0, 0, 0, 1, 3, 5] },
  { name: "Party", gains: [5, 3, -1, 0, 2, 4] },
  { name: "Small speaker", gains: [-6, 2, 3, 2, 1, 2] },
];

type Chain = { input: GainNode; output: GainNode; set(gains: number[], mono: boolean, now?: boolean): void };

/** The filters. Boosts are taken off the level first, so they do not distort a loud mix. */
export function buildChain(ctx: BaseAudioContext): Chain {
  const make = () => BANDS.map((b, i) => {
    const f = ctx.createBiquadFilter();
    // The two ends are shelves placed a little inside their band, so 60 Hz and 12 kHz get the full change.
    f.type = i === 0 ? "lowshelf" : i === BANDS.length - 1 ? "highshelf" : "peaking";
    f.frequency.value = i === 0 ? 95 : i === BANDS.length - 1 ? 7500 : b.hz;
    f.Q.value = 0.9;
    return f;
  });
  const input = ctx.createGain(), output = ctx.createGain();
  const filters = make(), probe = make();
  [input, ...filters, output].reduce((a, b) => (a.connect(b), b));
  const at = Float32Array.from({ length: 96 }, (_, i) => 20 * 1000 ** (i / 95));
  const peak = (gains: number[]) => {
    const all = new Float32Array(at.length).fill(1), mag = new Float32Array(at.length), phase = new Float32Array(at.length);
    probe.forEach((f, i) => { f.gain.value = gains[i]; f.getFrequencyResponse(at, mag, phase); mag.forEach((m, k) => { all[k] *= m; }); });
    return Math.max(1, ...all);
  };
  return {
    input, output,
    set(gains, mono, now = false) {
      const to = (p: AudioParam, v: number) => { if (now) p.value = v; else p.setTargetAtTime(v, ctx.currentTime, 0.03); };
      filters.forEach((f, i) => to(f.gain, gains[i]));
      to(input.gain, 1 / peak(gains));
      output.channelCount = mono ? 1 : 2;
      output.channelCountMode = mono ? "explicit" : "max";
    },
  };
}

class PhoneSound {
  on = $state(false);
  gains = $state<number[]>([...PRESETS[0].gains]);
  mono = $state(false);
  readonly preset = $derived(PRESETS.find((p) => p.gains.every((g, i) => g === this.gains[i]))?.name ?? "Custom");

  private ctx: AudioContext | null = null;
  private chain: Chain | null = null;
  private liveEl: HTMLAudioElement | null = null;
  private liveStream: MediaStream | null = null;
  private liveSrc: MediaStreamAudioSourceNode | null = null;
  private liveGain: GainNode | null = null;
  private savedEl: HTMLAudioElement | null = null;
  private savedSrc: MediaElementAudioSourceNode | null = null;

  constructor() {
    try {
      const s = JSON.parse(localStorage.getItem(KEY) ?? "{}");
      this.on = s.on === true;
      this.mono = s.mono === true;
      if (Array.isArray(s.gains) && s.gains.length === BANDS.length && s.gains.every((g: unknown) => typeof g === "number" && Math.abs(g) <= EQ_MAX)) this.gains = s.gains;
    } catch { /* defaults */ }
  }

  private get active() { return this.mono || (this.on && this.gains.some((g) => g !== 0)); }

  setOn(on: boolean) { this.on = on; this.changed(); }
  setMono(on: boolean) { this.mono = on; this.changed(); }
  setGains(gains: number[]) { this.gains = [...gains]; this.on = true; this.changed(); }
  setBand(i: number, v: number) { this.gains[i] = Math.max(-EQ_MAX, Math.min(EQ_MAX, v)); this.on = true; this.changed(); }

  private changed() {
    localStorage.setItem(KEY, JSON.stringify({ on: this.on, gains: this.gains, mono: this.mono }));
    void this.route();
  }

  /** The live mix's player, or null when it stops. */
  live(el: HTMLAudioElement | null, stream: MediaStream | null) {
    if (this.liveEl && this.liveEl !== el) this.liveEl.muted = false;
    if (this.liveSrc && (!el || stream !== this.liveStream)) { this.liveSrc.disconnect(); this.liveSrc = null; }
    this.liveEl = el;
    this.liveStream = stream;
    void this.route();
  }
  /** The live volume. A player's own volume does not reach the graph. */
  level(v: number) { if (this.liveGain && this.ctx) this.liveGain.gain.setTargetAtTime(v, this.ctx.currentTime, 0.015); }

  /** A saved deck's player, or null when it is taken off. */
  saved(el: HTMLAudioElement | null) {
    this.savedSrc?.disconnect();
    this.savedSrc = null;
    this.savedEl = el;
    void this.route();
  }

  private async route() {
    const playing = this.liveEl || this.savedEl;
    if (!this.ctx) {
      if (!this.active || !playing) return;
      this.ctx = new AudioContext({ latencyHint: "playback" });
      this.chain = buildChain(this.ctx);
      this.chain.output.connect(this.ctx.destination);
      this.liveGain = this.ctx.createGain();
      this.liveGain.connect(this.chain.input);
      this.ctx.onstatechange = () => void this.route();
    }
    const ctx = this.ctx;
    this.chain!.set(this.on ? $state.snapshot(this.gains) : PRESETS[0].gains, this.mono);
    if (!playing) { if (ctx.state === "running") await ctx.suspend().catch(() => {}); return; }
    // A saved deck that was once connected stays connected (browsers cannot undo it), just flat.
    const need = this.active || !!this.savedSrc;
    if (need && ctx.state !== "running") void ctx.resume().catch(() => {});   // calls back here when it runs
    const run = need && ctx.state === "running";

    if (this.savedEl && run && !this.savedSrc) {
      this.savedSrc = ctx.createMediaElementSource(this.savedEl);
      this.savedSrc.connect(this.chain!.input);
    }
    if (this.liveEl) {
      const use = run && this.active && !!this.liveStream?.getAudioTracks().length;
      if (use && !this.liveSrc) {
        this.liveGain!.gain.value = this.liveEl.volume;
        this.liveSrc = ctx.createMediaStreamSource(this.liveStream!);
        this.liveSrc.connect(this.liveGain!);
      } else if (!use && this.liveSrc) { this.liveSrc.disconnect(); this.liveSrc = null; }
      // The player keeps running silently: Chrome only decodes a call's sound while one does.
      this.liveEl.muted = use;
    }
  }
}

export const sound = new PhoneSound();
