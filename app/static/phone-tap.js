// Desktop window, phone mode: turns the PC's mix (PCM packets from remote.rs) into an audio
// track for WebRTC. The packets reach this window in bursts (Windows slows a window that is
// minimised or covered), so a jitter buffer evens them out. It aims at TARGET seconds and keeps
// there by playing a hair faster or slower (inaudible), instead of jumping, which you would hear.
// Only a huge backlog (the PC slept) is skipped. Counters go to the window for diagnostics.
const TARGET = 0.3;   // seconds buffered while playing
const PRIME = 0.25;   // seconds gathered before sound starts (again)
const SKIP = 2.0;     // past this backlog, jump back to TARGET

class MydjTap extends AudioWorkletProcessor {
  constructor() {
    super();
    this.cap = sampleRate * 6;
    this.buf = new Float32Array(this.cap * 2);
    this.w = 0;   // write position (frames)
    this.r = 0;   // read position (frames, fractional)
    this.ratio = 1;
    this.primed = false;
    this.underruns = 0;
    this.skips = 0;
    this.fill = 0;
    this.lastReport = 0;
    this.port.onmessage = (e) => {
      const { rate, pcm } = e.data;
      this.ratio = rate / sampleRate;
      for (let i = 0; i < pcm.length; i += 2) {
        const k = (this.w % this.cap) * 2;
        this.buf[k] = pcm[i];
        this.buf[k + 1] = pcm[i + 1];
        this.w++;
      }
      if (this.w - this.r > this.cap) this.r = this.w - TARGET * rate; // never read overwritten frames
    };
  }

  process(_inputs, outputs) {
    const out = outputs[0];
    const L = out[0], R = out[1] || out[0];
    const perS = sampleRate * this.ratio;      // source frames per second
    const have = this.w - this.r;
    this.fill = have / perS;
    if (currentTime - this.lastReport > 2) {
      this.lastReport = currentTime;
      this.port.postMessage({ underruns: this.underruns, skips: this.skips, fill: Math.round(this.fill * 1000) });
    }
    if (!this.primed) {
      if (have < PRIME * perS) { L.fill(0); R.fill(0); return true; }
      this.primed = true;
    }
    if (have > SKIP * perS) { this.r = this.w - TARGET * perS; this.skips++; }
    // Drift control: up to 0.4% faster when the buffer is long, slower when short.
    const err = this.fill - TARGET;
    const step = this.ratio * (1 + Math.max(-0.004, Math.min(0.004, err * 0.01)));
    for (let i = 0; i < L.length; i++) {
      if (this.w - this.r < 2) {
        L[i] = 0; R[i] = 0;
        if (this.primed) { this.primed = false; this.underruns++; }
        continue;
      }
      const f = Math.floor(this.r), t = this.r - f;
      const a = (f % this.cap) * 2, b = ((f + 1) % this.cap) * 2;
      L[i] = this.buf[a] + (this.buf[b] - this.buf[a]) * t;
      R[i] = this.buf[a + 1] + (this.buf[b + 1] - this.buf[a + 1]) * t;
      this.r += step;
    }
    return true;
  }
}
registerProcessor("mydj-tap", MydjTap);
