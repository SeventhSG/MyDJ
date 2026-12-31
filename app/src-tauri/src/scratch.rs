//! Scratching for the live pads: one hand on the record, one on the crossfader. The same thing as
//! src/mydj/scratch.py, which the engine uses inside the set. Keep the two alike.
//!
//! The record is pressed from what just played: the sharpest hit or word of the last beats, with
//! silence in front of it, so every push starts with the attack. The hand then plays 16th-note
//! strokes with a speed that swells and dies on each one (the pitch sweeps, it is never a constant
//! reverse), and the fader makes the technique:
//!   baby   fader open all the time
//!   chirp  closes just before the push ends, opens again once the pull is moving
//! Strokes are counted back from the landing, so the last one ends on the beat.
//!
//! `start` runs inside the audio callback: nothing here allocates after `new`.

use crate::fx::Biquad;

pub const BABY: u32 = 0;

const REACH: f32 = 0.30; // longest stroke, record seconds
const PUSH: f32 = 1.75; // average record speed of a push; its peak is about 1.6 times that
const PULL_MAX: f32 = 2.6; // the most a short pull may average
const LEAD: f32 = 0.012; // the needle rests this far before the attack
const RECORD_S: f32 = REACH + 0.06;
const PAD_S: f32 = 0.05; // sound in front of the record, only to settle its filter
const FADER_S: f32 = 0.0025;
const OVER: usize = 2; // the record is read at twice the rate, so fast strokes do not alias
const HOP_S: f32 = 0.004; // attack search steps
const MAX_HOPS: usize = 800;
const MAX_STROKES: usize = 64;
const BREATH: f32 = 0.22;
const LEVEL: f32 = 0.7; // against the music it was pressed from: strokes lose some of it at every turn

#[derive(Clone, Copy, PartialEq)]
enum Fader {
    Open,
    Chirp,
    Click,
}
use Fader::{Chirp, Click, Open};

type Unit = &'static [(f32, Fader)]; // one beat: (length in beats, fader) per stroke, forward first
const TWO: Unit = &[(0.5, Open), (0.5, Open)];
const LEAN: Unit = &[(0.375, Open), (0.125, Open), (0.25, Open), (0.25, Open)];
const FOUR: Unit = &[(0.25, Open); 4];
const CHIRP2: Unit = &[(0.5, Chirp), (0.5, Chirp)];
const CHIRP4: Unit = &[(0.25, Chirp); 4];
const FLARE: Unit = &[(0.5, Click), (0.5, Click)];
// The phrases, last beat first.
const BABIES: [Unit; 4] = [FOUR, TWO, FOUR, LEAN];
const CHIRPS: [Unit; 4] = [CHIRP4, CHIRP2, CHIRP4, FLARE];

#[derive(Clone, Copy)]
struct Stroke {
    a: f32,
    b: f32,
    depth: f32,
    fader: Fader,
}

/// Fill `out` with the strokes of a scratch `dur` long, back to front, then put them in order.
/// Always an even number, so the record is back at its start when the music lands.
fn plan(out: &mut [Stroke; MAX_STROKES], dur: f32, beat: f32, style: u32) -> usize {
    let mut beat = beat.max(0.05);
    while beat > 0.80 {
        beat /= 2.0;
    }
    while beat < 0.32 {
        beat *= 2.0;
    }
    let phrase = if style == BABY { &BABIES } else { &CHIRPS };
    let st = |a, b, fader| Stroke { a, b, depth: 0.0, fader };
    let (mut n, mut k, mut end) = (0, 0, dur);
    while end >= beat * 0.999 && n + 6 <= MAX_STROKES {
        let mut b = end;
        for &(len, fader) in phrase[k % phrase.len()].iter().rev() {
            out[n] = st(b - len * beat, b, fader);
            b -= len * beat;
            n += 1;
        }
        end -= beat;
        k += 1;
    }
    if end >= 0.45 * beat || n == 0 {
        // a pair for the piece of a beat in front
        let fader = if style == BABY { Open } else { Chirp };
        out[n] = st(end / 2.0, end, fader);
        out[n + 1] = st(0.0, end / 2.0, fader);
        n += 2;
    } else {
        out[n - 1].a = 0.0; // too short for a stroke: a slower first push
    }
    out[..n].reverse();
    for i in (0..n).step_by(2) {
        let (push, pull) = (out[i].b - out[i].a, out[i + 1].b - out[i + 1].a);
        // no two pushes are exactly alike
        let hand = 0.93 + 0.12 * ((i as f32 * 0.309 + 0.37) % 1.0);
        let d = (PUSH * push).min(PULL_MAX * pull).min(REACH) * hand;
        out[i].depth = d;
        out[i + 1].depth = d;
    }
    n
}

pub struct Scratch {
    rate: f32,
    rec: Vec<f32>, // the record, interleaved stereo, starting LEAD before the attack
    breath: Vec<f32>,
    cut: usize, // frames of the record finished so far
    gain: f32,
    level: f32,
    strokes: [Stroke; MAX_STROKES],
    count: usize,
    now: usize, // stroke under the hand
    k: usize,   // frames played
    n: usize,   // frames in all, 0 when idle
    last: f32,  // record position at the last read, in frames
    fader: f32,
    anti: [Biquad; 4],
    top: Biquad,
}

impl Scratch {
    pub fn new(rate: u32) -> Self {
        let r = rate as f32;
        let mut anti = [Biquad::default(); 4];
        for (b, q) in anti.iter_mut().zip([0.5098, 0.6013, 0.9, 2.5629]) {
            b.set_q(r * OVER as f32, 15_000.0, false, q);
        }
        let mut top = Biquad::default();
        top.set_q(r, 11_000.0, false, std::f32::consts::FRAC_1_SQRT_2);
        let len = (RECORD_S * r) as usize;
        Scratch {
            rate: r,
            rec: vec![0.0; len * 2],
            breath: breath(len, r),
            cut: 0,
            gain: 0.0,
            level: 0.0,
            strokes: [Stroke { a: 0.0, b: 0.0, depth: 0.0, fader: Open }; MAX_STROKES],
            count: 0,
            now: 0,
            k: 0,
            n: 0,
            last: 0.0,
            fader: 1.0,
            anti,
            top,
        }
    }

    pub fn active(&self) -> bool {
        self.n > 0
    }

    pub fn stop(&mut self) {
        self.n = 0;
    }

    /// Press the record from `frames` of sound read through `at(frame, channel)` and start a
    /// scratch `dur` seconds long.
    pub fn start(&mut self, frames: usize, at: impl Fn(usize, usize) -> f32, dur: f32, beat: f32, style: u32) {
        self.press(frames, at);
        self.count = plan(&mut self.strokes, dur, beat, style);
        self.now = 0;
        self.k = 0;
        self.n = (dur * self.rate) as usize;
        self.last = 0.0;
        self.fader = 1.0;
        for b in self.anti.iter_mut().chain(std::iter::once(&mut self.top)) {
            b.clear();
        }
    }

    fn press(&mut self, frames: usize, at: impl Fn(usize, usize) -> f32) {
        let rate = self.rate;
        let len = self.rec.len() / 2;
        // ---- the sharpest attack: the biggest jump over the 40 ms before it that stays up.
        // Differenced, so bright sounds (snares, consonants) win over bass notes.
        let hop = (HOP_S * rate) as usize;
        let hops = (frames / hop).min(MAX_HOPS);
        let first = frames - hops * hop; // search the newest part
        let mut env = [0f32; MAX_HOPS];
        let (mut before, mut sum, mut peak) = (0f32, 0f32, 0f32);
        for (h, e) in env[..hops].iter_mut().enumerate() {
            let mut p = 0.0;
            for i in (0..hop).step_by(2) {
                // every other frame is enough to find a hit
                let j = first + h * hop + i;
                let (l, r) = (at(j, 0), at(j, 1));
                let m = 0.5 * (l + r);
                let d = m - before + 0.05 * m;
                before = m;
                p += d * d;
                sum += 0.5 * (l * l + r * r);
            }
            *e = (2.0 * p / hop as f32).sqrt();
            if h == 0 {
                *e = 0.0; // the first difference has nothing to start from
            }
            peak = peak.max(*e);
        }
        let level = (2.0 * sum / (hops * hop).max(1) as f32).sqrt();
        let mean = |a: usize, b: usize| env[a..b].iter().sum::<f32>() / (b - a) as f32;
        let floor = 0.03 * peak + 1e-9;
        let room = ((REACH + 0.02) / HOP_S) as usize; // a whole stroke must fit after the attack
        let (mut best, mut where_) = (0f32, 0usize);
        for h in 10..hops.saturating_sub(room) {
            let hit = mean(h, h + 5);
            let score = (hit / (mean(h - 10, h) + floor)).sqrt() * (0.5 * hit + 0.5 * mean(h, h + 30));
            if score > best {
                (best, where_) = (score, h);
            }
        }
        // ---- cut it: silence in front, bass out of the way, level with the music
        let lead = (LEAD * rate) as usize;
        let pad = (PAD_S * rate) as usize;
        let start = first as i64 + (where_ * hop) as i64 - lead as i64;
        let mut hp = Biquad::default();
        hp.set_q(rate, 140.0, true, std::f32::consts::FRAC_1_SQRT_2);
        let mut body = 0f32;
        for i in 0..pad + len {
            let j = start + i as i64 - pad as i64;
            let inside = j >= 0 && (j as usize) < frames;
            for ch in 0..2 {
                let y = hp.run(ch, if inside { at(j as usize, ch) } else { 0.0 });
                if i >= pad {
                    let k = i - pad;
                    let w = (k as f32 / lead as f32).min(1.0);
                    self.rec[2 * k + ch] = y * w * w;
                    if k >= lead && k < (0.2 * rate) as usize {
                        body += y * y;
                    }
                }
            }
        }
        let rms = (body / (2.0 * (0.2 * rate - lead as f32))).sqrt();
        self.gain = if rms > 1e-4 { 1.0 / rms } else { 0.0 };
        self.level = LEVEL * level;
        self.cut = 0;
    }

    /// Finish the record up to frame `to`: the breath, the drive and the level. Done just ahead of
    /// the needle, so starting a scratch does not cost one callback everything at once.
    #[inline]
    fn cut_to(&mut self, to: usize) {
        let lead = LEAD * self.rate;
        while self.cut < to.min(self.breath.len()) {
            let k = self.cut;
            let w = (k as f32 / lead).min(1.0);
            let b = BREATH * self.breath[k] * w * w;
            for ch in 0..2 {
                // a hot record: evens the sound out
                self.rec[2 * k + ch] = (0.8 * (self.rec[2 * k + ch] * self.gain + b)).tanh() / 0.8 * self.level;
            }
            self.cut += 1;
        }
    }

    #[inline]
    fn read(&self, pos: f32, ch: usize) -> f32 {
        // Catmull-Rom, silence before the record starts
        let n = self.rec.len() / 2;
        let p = pos.clamp(0.0, (n - 4) as f32);
        let i = p as usize;
        let f = p - i as f32;
        let s = |k: usize| self.rec[2 * k + ch];
        let p0 = if i > 0 { s(i - 1) } else { 0.0 };
        let (p1, p2, p3) = (s(i), s(i + 1), s(i + 2));
        p1 + 0.5 * f * (p2 - p0 + f * (2.0 * p0 - 5.0 * p1 + 4.0 * p2 - p3 + f * (3.0 * (p1 - p2) + p3 - p0)))
    }

    /// One frame of the scratch, and how far the music should step back for it (0..1).
    #[inline]
    pub fn next(&mut self) -> ([f32; 2], f32) {
        if self.n == 0 {
            return ([0.0; 2], 0.0);
        }
        // ---- the two hands, once per frame
        let t = self.k as f32 / self.rate;
        while self.now + 1 < self.count && t >= self.strokes[self.now].b {
            self.now += 1;
        }
        let s = self.strokes[self.now];
        let push = self.now % 2 == 0;
        let u = ((t - s.a) / (s.b - s.a).max(1e-4)).clamp(0.0, 1.0);
        // The push is thrown a little early, the pull is even. Speed is zero at both ends.
        let x = 0.5 * (1.0 - (std::f32::consts::PI * if push { u.powf(0.88) } else { u }).cos());
        let pos = s.depth * if push { x } else { 1.0 - x } * self.rate;
        let step = pos - self.last;
        let open = match s.fader {
            Open => true,
            Chirp => if push { u < 0.72 } else { u > 0.28 },
            Click => (u - 0.5).abs() > 0.09,
        };
        let slew = 1.0 / (FADER_S * self.rate);
        self.fader += ((if open { 1.0 } else { 0.0 }) - self.fader).clamp(-slew, slew);
        // The cartridge puts out more the faster the groove goes by, nothing standing still.
        let g = step.abs().min(1.6).powf(0.7) * self.fader;
        // ---- the needle
        self.cut_to(pos as usize + 4);
        let mut out = [0f32; 2];
        for o in 1..=OVER {
            let p = self.last + step * o as f32 / OVER as f32;
            for (ch, y) in out.iter_mut().enumerate() {
                let mut v = self.read(p, ch) * g;
                for b in self.anti.iter_mut() {
                    v = b.run(ch, v);
                }
                *y = v;
            }
        }
        self.last = pos;
        let e = 0.004 * self.rate;
        let w = (self.k as f32 / e).min((self.n - self.k) as f32 / e).min(1.0);
        for (ch, y) in out.iter_mut().enumerate() {
            *y = self.top.run(ch, *y) * w;
        }
        self.k += 1;
        if self.k >= self.n {
            self.n = 0;
        }
        (out, w)
    }
}

/// The hiss of a hard consonant, printed on the record under the sound: noise around the formants of
/// an open vowel. It gives soft sounds the edge a scratch is heard by, and it sweeps with the hand.
fn breath(n: usize, rate: f32) -> Vec<f32> {
    let mut seed = 0x9E37_79B9u32;
    let bands = [(650.0, 1100.0, 1.0f32), (1100.0, 1700.0, 0.8), (2300.0, 3400.0, 0.9), (3800.0, 6000.0, 0.6)];
    let mut f = bands.map(|(lo, hi, g)| {
        let (mut a, mut b) = (Biquad::default(), Biquad::default());
        a.set_q(rate, lo, true, 0.7);
        b.set_q(rate, hi, false, 0.7);
        (a, b, g)
    });
    let warm = 2000;
    let mut y = Vec::with_capacity(n);
    for i in 0..n + warm {
        seed ^= seed << 13;
        seed ^= seed >> 17;
        seed ^= seed << 5;
        let w = seed as f32 / u32::MAX as f32 * 2.0 - 1.0;
        let v: f32 = f.iter_mut().map(|(a, b, g)| {
            let h = a.run(0, w);
            b.run(0, h) * *g
        }).sum();
        if i >= warm {
            let t = (i - warm) as f32 / rate;
            y.push(v * (t / 0.004).min(1.0) * (0.45 + 0.55 * (-t / 0.05).exp()));
        }
    }
    let rms = (y.iter().map(|v| v * v).sum::<f32>() / n.max(1) as f32).sqrt() + 1e-9;
    y.iter_mut().for_each(|v| *v /= rms);
    y
}

/// A short baby scratch on the first sharp sound of `src` (interleaved stereo at `rate`), for
/// dropping the needle somewhere new: two pushes and two pulls, `secs` long, silent at the end so
/// the music slams in right after.
pub fn intro(src: &[f32], rate: u32, secs: f32) -> Vec<f32> {
    let n = (secs * rate as f32) as usize;
    let frames = (src.len() / 2).min((0.9 * rate as f32) as usize);
    let mut s = Scratch::new(rate);
    s.start(frames, |i, ch| src[2 * i + ch], n as f32 / rate as f32, secs, BABY);
    let mut out = Vec::with_capacity(n * 2);
    for _ in 0..n {
        out.extend(s.next().0);
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    const RATE: u32 = 48_000;

    /// Silence, then a 1 kHz tone that starts sharply at `at` seconds.
    fn tone(at: f32, secs: f32) -> Vec<f32> {
        (0..(secs * RATE as f32) as usize).flat_map(|i| {
            let t = i as f32 / RATE as f32;
            let v = if t >= at { 0.4 * (std::f32::consts::TAU * 1000.0 * t).sin() } else { 0.0 };
            [v, v]
        }).collect()
    }

    fn run(src: &[f32], dur: f32, beat: f32, style: u32) -> (Scratch, Vec<f32>) {
        let mut s = Scratch::new(RATE);
        s.start(src.len() / 2, |i, c| src[2 * i + c], dur, beat, style);
        let mut out = vec![];
        while s.active() {
            out.push(s.next().0[0]);
        }
        (s, out)
    }

    #[test]
    fn strokes_cover_the_scratch_and_land_together() {
        for style in [0, 1] {
            for beat in [0.25, 0.33, 0.5, 0.79, 1.2] {
                for beats in [0.3, 1.0, 1.3, 1.5, 2.0, 2.25, 3.0] {
                    let mut st = [Stroke { a: 0.0, b: 0.0, depth: 0.0, fader: Open }; MAX_STROKES];
                    let dur = beat * beats;
                    let n = plan(&mut st, dur, beat, style);
                    assert!(n >= 2 && n % 2 == 0);
                    assert_eq!(st[0].a, 0.0);
                    assert!((st[n - 1].b - dur).abs() < 1e-4);
                    for w in st[..n].windows(2) {
                        assert!((w[0].b - w[1].a).abs() < 1e-4 && w[0].b > w[0].a);
                    }
                    assert!(st[..n].iter().all(|s| s.depth > 0.0 && s.depth <= REACH * 1.06));
                }
            }
        }
    }

    #[test]
    fn the_record_starts_at_the_attack() {
        let (s, _) = run(&tone(0.7, 1.4), 1.0, 0.5, 0);
        let lead = (LEAD * RATE as f32) as usize;
        let e = |a: usize, b: usize| s.rec[2 * a..2 * b].iter().map(|v| v * v).sum::<f32>() / (b - a) as f32;
        assert!(e(lead, 3 * lead) > 20.0 * e(0, lead / 2), "silence first, then the sound");
    }

    #[test]
    fn the_pitch_sweeps_through_every_stroke() {
        // Zero crossings in 10 ms windows: a hand scratch goes from slow to well over normal speed
        // and back, a plain reverse would sit at 1 kHz.
        let (_, y) = run(&tone(0.7, 1.4), 1.0, 0.5, 0);
        let w = RATE as usize / 100;
        let hz: Vec<usize> = y.chunks(w).map(|c| c.windows(2).filter(|p| (p[0] < 0.0) != (p[1] < 0.0)).count() * 50).collect();
        let fast = hz.iter().max().unwrap();
        assert!(*fast > 2000, "peak pitch {fast} Hz from a 1 kHz record");
        assert!(hz.iter().filter(|&&h| h < 900).count() > 5, "{hz:?}");
    }

    #[test]
    fn silence_and_short_input_are_safe() {
        for n in [0usize, 10, 5000, 96_000] {
            let (_, y) = run(&vec![0.0; n * 2], 0.8, 0.4, 1);
            assert!(y.iter().all(|v| v.abs() < 1e-6));
            assert_eq!(intro(&vec![0.0; n * 2], 44_100, 0.42).len(), 2 * (0.42f32 * 44_100.0) as usize);
        }
    }
}
