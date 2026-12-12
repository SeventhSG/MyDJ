//! Live deck effects on the master, run inside the audio callback.
//!
//! The set itself is rendered ahead of time by the AI engine; these are the hands-on extras a DJ
//! plays over it. All of them work in "slip" mode: the set keeps running underneath, so when an
//! effect lets go the music is exactly where it would have been.
//!
//!   filter   one knob: below the middle a low-pass closes down, above it a high-pass opens up
//!   echo     beat-synced delay; switching it off lets the tail ring out instead of cutting it
//!   roll     repeats the last stretch of audio (a fraction of a beat to a bar) while held
//!   scratch  a hand scratch on the last beat: baby strokes, then chirps, with the record's tone
//!            following its speed (slow movement sounds duller and quieter, like vinyl)
//!   eq       three bands like a DJ isolator (low, mid, high): 0 kills a band, 1 leaves it, up
//!            to 1.5 lifts it. The bands are split and summed back, so all at 1 is the dry signal
//!   speed    the whole set's speed, pitch and tempo together like a turntable; the player
//!            glides to it. Below 1x a reverb comes in, fuller the slower it plays.
//!
//! Nothing here allocates once the stream runs: buffers are sized when the device opens.

use std::sync::atomic::{AtomicBool, AtomicU32, Ordering};

/// Settings the app writes and the callback reads (f32 values stored as bits).
pub struct FxControls {
    pub filter: AtomicU32,     // -1..1, 0 = off
    pub echo_on: AtomicBool,
    pub echo_s: AtomicU32,     // delay time in seconds
    pub roll_s: AtomicU32,     // 0 = off, else the looped length in seconds
    pub scratch_beat: AtomicU32, // > 0: start a scratch with this beat length (seconds); the callback clears it
    pub scratch_style: AtomicU32, // 0 baby, 1 chirp
    pub speed: AtomicU32,      // target playback speed, 1 = as rendered
    pub eq: [AtomicU32; 3],    // low, mid, high band levels: 0 kill, 1 flat, 1.5 most boost
    pub reset: AtomicBool,
}

impl FxControls {
    pub fn new() -> Self {
        FxControls {
            filter: AtomicU32::new(0f32.to_bits()),
            echo_on: AtomicBool::new(false),
            echo_s: AtomicU32::new(0.375f32.to_bits()),
            roll_s: AtomicU32::new(0f32.to_bits()),
            scratch_beat: AtomicU32::new(0f32.to_bits()),
            scratch_style: AtomicU32::new(0),
            speed: AtomicU32::new(1f32.to_bits()),
            eq: [AtomicU32::new(1f32.to_bits()), AtomicU32::new(1f32.to_bits()), AtomicU32::new(1f32.to_bits())],
            reset: AtomicBool::new(false),
        }
    }
}

fn load(a: &AtomicU32) -> f32 {
    f32::from_bits(a.load(Ordering::Relaxed))
}

#[derive(Clone, Copy, Default)]
struct Biquad {
    b0: f32,
    b1: f32,
    b2: f32,
    a1: f32,
    a2: f32,
    z1: [f32; 2],
    z2: [f32; 2],
}

impl Biquad {
    fn set(&mut self, rate: f32, fc: f32, high: bool) {
        self.set_q(rate, fc, high, 0.85);
    }

    fn set_q(&mut self, rate: f32, fc: f32, high: bool, q: f32) {
        let w = std::f32::consts::TAU * (fc / rate).min(0.45);
        let (s, c) = w.sin_cos();
        let alpha = s / (2.0 * q);
        let a0 = 1.0 + alpha;
        let (b0, b1, b2) = if high {
            ((1.0 + c) / 2.0, -(1.0 + c), (1.0 + c) / 2.0)
        } else {
            ((1.0 - c) / 2.0, 1.0 - c, (1.0 - c) / 2.0)
        };
        self.b0 = b0 / a0;
        self.b1 = b1 / a0;
        self.b2 = b2 / a0;
        self.a1 = -2.0 * c / a0;
        self.a2 = (1.0 - alpha) / a0;
    }

    #[inline]
    fn run(&mut self, ch: usize, x: f32) -> f32 {
        let y = self.b0 * x + self.z1[ch];
        self.z1[ch] = self.b1 * x - self.a1 * y + self.z2[ch];
        self.z2[ch] = self.b2 * x - self.a2 * y;
        y
    }
}

/// One feedback comb of the reverb, with a one-pole low-pass in its loop (darker each pass).
struct Comb {
    buf: Vec<f32>,
    pos: usize,
    store: f32,
}

impl Comb {
    fn new(n: usize) -> Self {
        Comb { buf: vec![0.0; n.max(1)], pos: 0, store: 0.0 }
    }

    #[inline]
    fn run(&mut self, x: f32, feedback: f32, damp: f32) -> f32 {
        let y = self.buf[self.pos];
        self.store = y * (1.0 - damp) + self.store * damp;
        self.buf[self.pos] = x + self.store * feedback;
        self.pos = (self.pos + 1) % self.buf.len();
        y
    }
}

struct Allpass {
    buf: Vec<f32>,
    pos: usize,
}

impl Allpass {
    fn new(n: usize) -> Self {
        Allpass { buf: vec![0.0; n.max(1)], pos: 0 }
    }

    #[inline]
    fn run(&mut self, x: f32) -> f32 {
        let b = self.buf[self.pos];
        self.buf[self.pos] = x + b * 0.5;
        self.pos = (self.pos + 1) % self.buf.len();
        b - x
    }
}

/// A plate-like stereo reverb (the classic eight combs and four all-passes per side), long and
/// soft: the "slowed and reverb" wash.
struct Reverb {
    combs: [Vec<Comb>; 2],
    alls: [Vec<Allpass>; 2],
}

impl Reverb {
    fn new(rate: u32) -> Self {
        let k = rate as f32 / 44_100.0;
        let sz = |n: usize, side: usize| ((n + 23 * side) as f32 * k) as usize;
        let mk = |side: usize| -> (Vec<Comb>, Vec<Allpass>) {
            (
                [1116, 1188, 1277, 1356, 1422, 1491, 1557, 1617].iter().map(|&n| Comb::new(sz(n, side))).collect(),
                [556, 441, 341, 225].iter().map(|&n| Allpass::new(sz(n, side))).collect(),
            )
        };
        let (cl, al) = mk(0);
        let (cr, ar) = mk(1);
        Reverb { combs: [cl, cr], alls: [al, ar] }
    }

    #[inline]
    fn run(&mut self, ch: usize, x: f32) -> f32 {
        let mut y = 0.0;
        for c in self.combs[ch].iter_mut() {
            y += c.run(x, 0.86, 0.3);
        }
        for a in self.alls[ch].iter_mut() {
            y = a.run(y);
        }
        y
    }

    fn clear(&mut self) {
        for side in 0..2 {
            for c in self.combs[side].iter_mut() {
                c.buf.iter_mut().for_each(|x| *x = 0.0);
                c.store = 0.0;
            }
            for a in self.alls[side].iter_mut() {
                a.buf.iter_mut().for_each(|x| *x = 0.0);
            }
        }
    }
}

pub struct Fx {
    rate: f32,
    // filter
    filt: Biquad,
    filt_val: f32, // smoothed knob
    filt_mix: f32, // 0 bypass .. 1 filtered (crossfades in and out at the middle)
    filt_high: bool,
    // history of the dry master, for rolls and scratches
    hist: Vec<f32>,
    hpos: usize,
    // roll / scratch source, copied out of the history when one starts
    grab: Vec<f32>,
    grab_len: usize,
    roll_len: usize,
    roll_k: usize,
    roll_gain: f32,
    // scratch
    scr_n: usize,
    scr_k: usize,
    scr_beat: f32,
    scr_style: u32,
    scr_lp: [f32; 4],
    // echo
    dly: Vec<f32>,
    dpos: usize,
    echo_wet: f32,
    // reverb, following the set's speed
    rev: Reverb,
    rev_wet: f32,
    rev_tail: usize, // frames left to run after the reverb is turned off, so its tail rings out
    // eq: a 3-band Linkwitz-Riley crossover (each split is two cascaded Butterworth stages)
    eq: Crossover,
    eq_g: [f32; 3],  // smoothed band levels
}

/// Splits stereo into low, mid and high with 4th-order Linkwitz-Riley filters. The low band also
/// goes through the upper split's all-pass, so the three bands add back to a flat (all-pass)
/// signal: with every band at 1 nothing changes but a little phase, which nobody hears.
struct Crossover {
    lp1: [Biquad; 2],
    hp1: [Biquad; 2],
    lp2: [Biquad; 2],
    hp2: [Biquad; 2],
    ap_lp: [Biquad; 2],
    ap_hp: [Biquad; 2],
}

impl Crossover {
    fn new(rate: f32, f1: f32, f2: f32) -> Self {
        let q = std::f32::consts::FRAC_1_SQRT_2;
        let mk = |fc: f32, high: bool| {
            let mut b = Biquad::default();
            b.set_q(rate, fc, high, q);
            [b, b]
        };
        Crossover { lp1: mk(f1, false), hp1: mk(f1, true), lp2: mk(f2, false), hp2: mk(f2, true),
                    ap_lp: mk(f2, false), ap_hp: mk(f2, true) }
    }

    #[inline]
    fn two(b: &mut [Biquad; 2], ch: usize, x: f32) -> f32 {
        let y = b[0].run(ch, x);
        b[1].run(ch, y)
    }

    #[inline]
    fn split(&mut self, ch: usize, x: f32) -> [f32; 3] {
        let low = Self::two(&mut self.lp1, ch, x);
        let up = Self::two(&mut self.hp1, ch, x);
        let mid = Self::two(&mut self.lp2, ch, up);
        let high = Self::two(&mut self.hp2, ch, up);
        let low = Self::two(&mut self.ap_lp, ch, low) + Self::two(&mut self.ap_hp, ch, low);
        [low, mid, high]
    }
}

const EQ_LOW_HZ: f32 = 250.0;
const EQ_HIGH_HZ: f32 = 2500.0;

impl Fx {
    pub fn new(rate: u32) -> Self {
        let r = rate as usize;
        Fx {
            rate: rate as f32,
            filt: Biquad::default(),
            filt_val: 0.0,
            filt_mix: 0.0,
            filt_high: false,
            hist: vec![0.0; r * 4 * 2],
            hpos: 0,
            grab: vec![0.0; r * 3 * 2],
            grab_len: 0,
            roll_len: 0,
            roll_k: 0,
            roll_gain: 0.0,
            scr_n: 0,
            scr_k: 0,
            scr_beat: 0.5,
            scr_style: 0,
            scr_lp: [0.0; 4],
            dly: vec![0.0; r * 3 * 2],
            dpos: 0,
            echo_wet: 0.0,
            rev: Reverb::new(rate),
            rev_wet: 0.0,
            rev_tail: 0,
            eq: Crossover::new(rate as f32, EQ_LOW_HZ, EQ_HIGH_HZ),
            eq_g: [1.0; 3],
        }
    }

    fn clear(&mut self) {
        self.roll_len = 0;
        self.roll_gain = 0.0;
        self.scr_n = 0;
        self.dly.iter_mut().for_each(|x| *x = 0.0);
        self.echo_wet = 0.0;
        self.filt.z1 = [0.0; 2];
        self.filt.z2 = [0.0; 2];
        self.rev.clear();
        self.rev_wet = 0.0;
        self.rev_tail = 0;
    }

    /// Copy the last `n` frames of history into the grab buffer (n is clamped to what fits).
    fn take(&mut self, n: usize) -> usize {
        let hn = self.hist.len() / 2;
        let n = n.min(self.grab.len() / 2).min(hn - 1).max(1);
        for k in 0..n {
            let j = (self.hpos + hn - n + k) % hn;
            self.grab[2 * k] = self.hist[2 * j];
            self.grab[2 * k + 1] = self.hist[2 * j + 1];
        }
        self.grab_len = n;
        n
    }

    #[inline]
    fn grab_at(&self, pos: f32, ch: usize) -> f32 {
        // Linear read with wrap inside the grabbed stretch.
        let n = self.grab_len.max(1);
        let p = pos.rem_euclid(n as f32);
        let i = p.floor() as usize;
        let f = p - i as f32;
        let a = self.grab[2 * (i % n) + ch];
        let b = self.grab[2 * ((i + 1) % n) + ch];
        a + (b - a) * f
    }

    /// Process interleaved stereo frames in place. `speed` is the set's playback speed right
    /// now (the player glides it); below 1 it brings the reverb in.
    pub fn process(&mut self, buf: &mut [f32], ctl: &FxControls, speed: f32) {
        if ctl.reset.swap(false, Ordering::Relaxed) {
            self.clear();
        }
        let rate = self.rate;
        // ---- read controls once per callback
        let want_f = load(&ctl.filter).clamp(-1.0, 1.0);
        let echo_on = ctl.echo_on.load(Ordering::Relaxed);
        let echo_s = load(&ctl.echo_s).clamp(0.05, 2.5);
        let roll_s = load(&ctl.roll_s).max(0.0);
        let sb = load(&ctl.scratch_beat);
        if sb > 0.0 {
            ctl.scratch_beat.store(0f32.to_bits(), Ordering::Relaxed);
            self.scr_beat = sb.clamp(0.25, 1.2);
            self.scr_style = ctl.scratch_style.load(Ordering::Relaxed);
            // The record holds the last beat: strokes go over it for two beats.
            self.take((self.scr_beat * rate) as usize);
            self.scr_n = (2.0 * self.scr_beat * rate) as usize;
            self.scr_k = 0;
            self.roll_len = 0;
        }
        if roll_s > 0.0 && self.roll_len == 0 && self.scr_n == 0 {
            self.roll_len = self.take((roll_s * rate) as usize);
            self.roll_k = 0;
        } else if roll_s <= 0.0 && self.roll_len > 0 && self.roll_gain <= 0.0 {
            self.roll_len = 0;
        }
        let roll_target = if roll_s > 0.0 { 1.0 } else { 0.0 };
        // ---- filter coefficients, smoothed toward the knob
        let frames = buf.len() / 2;
        let step = (frames as f32 / (0.03 * rate)).min(1.0);
        self.filt_val += (want_f - self.filt_val) * step;
        let v = self.filt_val;
        let target_mix = ((v.abs() - 0.02) / 0.08).clamp(0.0, 1.0);
        if v.abs() > 0.005 {
            let high = v > 0.0;
            if high != self.filt_high && self.filt_mix < 0.05 {
                self.filt_high = high;
            }
            let x = v.abs();
            let fc = if self.filt_high { 20.0 * (6000.0f32 / 20.0).powf(x) } else { 20000.0 * (150.0f32 / 20000.0).powf(x) };
            self.filt.set(rate, fc, self.filt_high);
        }
        let eq_want = [0, 1, 2].map(|i| load(&ctl.eq[i]).clamp(0.0, 1.5));
        let eq_step = 1.0 / (0.015 * rate);   // a knob turn reaches the sound in about 15 ms
        let echo_d = ((echo_s * rate) as usize).min(self.dly.len() / 2 - 1).max(1);
        // reverb: none at 1x or faster, starting just below and full by 0.85x
        let rev_target = ((0.99 - speed) / 0.14).clamp(0.0, 1.0);
        let hn = self.hist.len() / 2;
        let dn = self.dly.len() / 2;

        for f in 0..frames {
            let (dl, dr) = (buf[2 * f], buf[2 * f + 1]);
            // history keeps the dry master
            self.hist[2 * self.hpos] = dl;
            self.hist[2 * self.hpos + 1] = dr;
            self.hpos = (self.hpos + 1) % hn;
            let (mut l, mut r) = (dl, dr);

            // ---- roll (slip): crossfades in and out over ~5 ms
            if self.roll_len > 0 {
                let rg = 1.0 / (0.005 * rate);
                self.roll_gain = if roll_target > self.roll_gain { (self.roll_gain + rg).min(1.0) } else { (self.roll_gain - rg).max(0.0) };
                let k = self.roll_k % self.roll_len;
                // a few ms fade at each seam so the loop never clicks
                let edge = (0.002 * rate) as usize;
                let seam = if k < edge { k as f32 / edge as f32 } else if self.roll_len - k < edge { (self.roll_len - k) as f32 / edge as f32 } else { 1.0 };
                let gl = self.grab[2 * k] * seam;
                let gr = self.grab[2 * k + 1] * seam;
                l = l * (1.0 - self.roll_gain) + gl * self.roll_gain;
                r = r * (1.0 - self.roll_gain) + gr * self.roll_gain;
                self.roll_k += 1;
                if self.roll_gain <= 0.0 && roll_target == 0.0 {
                    self.roll_len = 0;
                }
            }

            // ---- scratch (slip)
            if self.scr_n > 0 && self.scr_k < self.scr_n {
                let t = self.scr_k as f32 / rate;
                let beat = self.scr_beat;
                // one stroke per beat for the first beat, two per beat after
                let (period, t0) = if t < beat { (beat, 0.0) } else { (beat / 2.0, beat) };
                let u = ((t - t0) / period).fract();
                let depth = 0.22 * beat.min(0.5) * rate; // samples of record travel
                let fw = u < 0.45;
                let x = if fw { 0.5 * (1.0 - (std::f32::consts::PI * u / 0.45).cos()) } else { 0.5 * (1.0 + (std::f32::consts::PI * (u - 0.45) / 0.55).cos()) };
                let dxdu = if fw { 0.5 * std::f32::consts::PI / 0.45 * (std::f32::consts::PI * u / 0.45).sin() } else { -0.5 * std::f32::consts::PI / 0.55 * (std::f32::consts::PI * (u - 0.45) / 0.55).sin() };
                let speed = (dxdu * depth / (period * rate)).abs();
                let pos = x * depth;
                let mut gate = 1.0f32;
                if self.scr_style == 1 {
                    gate = ((0.42 - u) / 0.03).clamp(0.0, 1.0) * (u / 0.02).clamp(0.0, 1.0);
                }
                let fc = (16000.0 * speed).clamp(120.0, 18000.0);
                let a = 1.0 - (-std::f32::consts::TAU * fc / rate).exp();
                let lvl = if speed < 1.0 { speed.powf(0.6) } else { 1.0 };
                let mut out = [0.0f32; 2];
                for ch in 0..2 {
                    let s0 = self.grab_at(pos, ch);
                    self.scr_lp[ch] += a * (s0 - self.scr_lp[ch]);
                    self.scr_lp[ch + 2] += a * (self.scr_lp[ch] - self.scr_lp[ch + 2]);
                    out[ch] = self.scr_lp[ch + 2] * lvl * gate;
                }
                // in and out over 4 ms
                let e = (0.004 * rate) as usize;
                let w = if self.scr_k < e { self.scr_k as f32 / e as f32 } else if self.scr_n - self.scr_k < e { (self.scr_n - self.scr_k) as f32 / e as f32 } else { 1.0 };
                // the live set ducks under the scratch, as if the fader were on the scratch deck
                l = l * (1.0 - 0.85 * w) + out[0] * w;
                r = r * (1.0 - 0.85 * w) + out[1] * w;
                self.scr_k += 1;
                if self.scr_k >= self.scr_n {
                    self.scr_n = 0;
                }
            }

            // ---- filter (crossfaded in and out around the middle of the knob)
            self.filt_mix += (target_mix - self.filt_mix) * (1.0 / (0.02 * rate));
            if self.filt_mix > 1e-4 {
                let fl = self.filt.run(0, l);
                let fr = self.filt.run(1, r);
                l += (fl - l) * self.filt_mix;
                r += (fr - r) * self.filt_mix;
            } else {
                self.filt.z1 = [0.0; 2];
                self.filt.z2 = [0.0; 2];
            }

            // ---- echo: input only while on, the tail always rings out
            let target = if echo_on { 1.0 } else { 0.0 };
            self.echo_wet += (target - self.echo_wet) * (1.0 / (0.01 * rate));
            let j = (self.dpos + dn - echo_d) % dn;
            let el = self.dly[2 * j];
            let er = self.dly[2 * j + 1];
            // ping-pong feedback, a little darker each pass
            self.dly[2 * self.dpos] = l * self.echo_wet * 0.6 + er * 0.48;
            self.dly[2 * self.dpos + 1] = r * self.echo_wet * 0.6 + el * 0.48;
            self.dpos = (self.dpos + 1) % dn;
            l += el * 0.7;
            r += er * 0.7;

            // ---- reverb: smoothed in and out over ~50 ms, its tail rings out for 4 s
            self.rev_wet += (rev_target - self.rev_wet) * (1.0 / (0.05 * rate));
            if self.rev_wet > 1e-4 {
                self.rev_tail = (4.0 * rate) as usize;
            }
            if self.rev_tail > 0 {
                self.rev_tail -= 1;
                let w = self.rev_wet;
                let rl = self.rev.run(0, l * 0.015 * w);
                let rr = self.rev.run(1, r * 0.015 * w);
                // the dry signal steps back a little as the room opens, so the sum does not clip
                l = l * (1.0 - 0.3 * w) + rl * 1.6;
                r = r * (1.0 - 0.3 * w) + rr * 1.6;
            }

            // ---- eq: always running, so a knob turn never clicks
            for i in 0..3 {
                self.eq_g[i] += (eq_want[i] - self.eq_g[i]) * eq_step;
            }
            let bl = self.eq.split(0, l);
            let br = self.eq.split(1, r);
            l = bl[0] * self.eq_g[0] + bl[1] * self.eq_g[1] + bl[2] * self.eq_g[2];
            r = br[0] * self.eq_g[0] + br[1] * self.eq_g[1] + br[2] * self.eq_g[2];

            // never let an effect clip the output
            buf[2 * f] = l.clamp(-1.0, 1.0);
            buf[2 * f + 1] = r.clamp(-1.0, 1.0);
        }
    }
}

#[cfg(test)]
mod eq_tests {
    use super::*;

    fn sine(hz: f32, rate: f32, n: usize) -> Vec<f32> {
        (0..n).flat_map(|i| {
            let v = (std::f32::consts::TAU * hz * i as f32 / rate).sin() * 0.5;
            [v, v]
        }).collect()
    }

    fn rms(x: &[f32]) -> f32 {
        (x.iter().map(|v| v * v).sum::<f32>() / x.len() as f32).sqrt()
    }

    fn run(eq: [f32; 3], hz: f32) -> (Vec<f32>, Vec<f32>) {
        let rate = 48_000u32;
        let ctl = FxControls::new();
        for i in 0..3 {
            ctl.eq[i].store(eq[i].to_bits(), Ordering::Relaxed);
        }
        let mut fx = Fx::new(rate);
        let dry = sine(hz, rate as f32, rate as usize);
        let mut wet = dry.clone();
        for c in wet.chunks_mut(1024) {
            fx.process(c, &ctl, 1.0);
        }
        // judge the second half, after the knobs have settled
        let h = dry.len() / 2;
        (dry[h..].to_vec(), wet[h..].to_vec())
    }

    #[test]
    fn bands_sum_back_to_the_dry_signal() {
        // A hair off 1 forces the split path; it must still sound like the input.
        // All bands at 1: the same level at every frequency (only the phase moves).
        for hz in [40.0, 250.0, 900.0, 2500.0, 9000.0] {
            let (dry, wet) = run([1.0, 1.0, 1.0], hz);
            let k = rms(&wet) / rms(&dry);
            assert!((k - 1.0).abs() < 0.02, "{hz} Hz comes out at {k}");
        }
    }

    #[test]
    fn low_kill_removes_the_bass_and_keeps_the_rest() {
        let (dry, wet) = run([0.0, 1.0, 1.0], 50.0);
        assert!(rms(&wet) < 0.15 * rms(&dry), "bass left: {}", rms(&wet) / rms(&dry));
        let (dry, wet) = run([0.0, 1.0, 1.0], 1000.0);
        assert!(rms(&wet) > 0.85 * rms(&dry), "mids lost: {}", rms(&wet) / rms(&dry));
    }

    #[test]
    fn high_kill_removes_the_highs() {
        let (dry, wet) = run([1.0, 1.0, 0.0], 8000.0);
        assert!(rms(&wet) < 0.2 * rms(&dry), "highs left: {}", rms(&wet) / rms(&dry));
    }
}
