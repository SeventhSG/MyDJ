//! The listener's equalizer: six bands on this computer's own output.
//!
//! It is the last step before the speakers, after the volume of voices and sounds is settled and
//! after the phone's copy of the mix is taken, so a phone keeps its own equalizer and a set sounds
//! the same to it. Same bands and shapes as the phone app's: a shelf at each end, bells between.
//! With every band at 0 the samples pass through untouched.

use std::sync::atomic::{AtomicU32, Ordering};

pub const BANDS: usize = 6;
pub const MAX_DB: f32 = 12.0;
/// The two ends are shelves placed a little inside their band, so 60 Hz and 12 kHz get the full change.
const HZ: [f32; BANDS] = [95.0, 150.0, 400.0, 1000.0, 2400.0, 7500.0];
const Q: f32 = 0.9;
/// Frames between steps toward new settings, and the most a band moves in one: 12 dB in about 60 ms.
const STEP: usize = 64;
const STEP_DB: f32 = 0.25;

/// What the app sets and the audio callback reads (f32 bits). Off is the same as all bands at 0.
pub struct EqControls {
    gains: [AtomicU32; BANDS],
    /// Taken off the level first, in dB: as much as the bands add at their loudest point, so a
    /// boost never clips a loud mix.
    pre: AtomicU32,
}

impl EqControls {
    pub fn new() -> Self {
        EqControls { gains: std::array::from_fn(|_| AtomicU32::new(0f32.to_bits())), pre: AtomicU32::new(0f32.to_bits()) }
    }

    pub fn set(&self, on: bool, gains: [f32; BANDS]) {
        let g = gains.map(|v| if on && v.is_finite() { v.clamp(-MAX_DB, MAX_DB) } else { 0.0 });
        self.pre.store((-loudest(&g)).to_bits(), Ordering::Relaxed);
        for (a, v) in self.gains.iter().zip(g) {
            a.store(v.to_bits(), Ordering::Relaxed);
        }
    }

    fn target(&self) -> [f32; BANDS + 1] {
        std::array::from_fn(|i| f32::from_bits(if i < BANDS { &self.gains[i] } else { &self.pre }.load(Ordering::Relaxed)))
    }
}

#[derive(Clone, Copy, Default)]
struct Filter {
    b: [f32; 3],
    a: [f32; 2],
    z: [[f32; 2]; 2],
}

/// Coefficients of band `i` at `db` (the Audio EQ Cookbook shapes browsers use too).
fn coefficients(i: usize, rate: f32, db: f32) -> ([f32; 3], [f32; 2]) {
    let amp = 10f32.powf(db / 40.0);
    let (s, c) = (std::f32::consts::TAU * (HZ[i] / rate).min(0.45)).sin_cos();
    let (b, a) = if i == 0 || i == BANDS - 1 {
        let k = 2.0 * amp.sqrt() * s / 2.0 * std::f32::consts::SQRT_2;
        // The high shelf is the low one with the cosine turned around.
        let d = if i == 0 { 1.0 } else { -1.0 };
        let (p, m) = (amp + 1.0, amp - 1.0);
        (
            [amp * (p - d * m * c + k), d * 2.0 * amp * (m - d * p * c), amp * (p - d * m * c - k)],
            [p + d * m * c + k, d * -2.0 * (m + d * p * c), p + d * m * c - k],
        )
    } else {
        let al = s / (2.0 * Q);
        ([1.0 + al * amp, -2.0 * c, 1.0 - al * amp], [1.0 + al / amp, -2.0 * c, 1.0 - al / amp])
    };
    ([b[0] / a[0], b[1] / a[0], b[2] / a[0]], [a[1] / a[0], a[2] / a[0]])
}

/// Level change in dB of all bands together at `hz`.
fn response(gains: &[f32; BANDS], rate: f32, hz: f32) -> f32 {
    let w = std::f32::consts::TAU * hz / rate;
    let size = |k: [f32; 3]| (k[0] + k[1] * w.cos() + k[2] * (2.0 * w).cos()).hypot(k[1] * w.sin() + k[2] * (2.0 * w).sin());
    (0..BANDS)
        .map(|i| {
            let (b, a) = coefficients(i, rate, gains[i]);
            20.0 * (size(b) / size([1.0, a[0], a[1]])).log10()
        })
        .sum()
}

/// The most the bands add anywhere from 20 Hz to 20 kHz, at least 0.
fn loudest(gains: &[f32; BANDS]) -> f32 {
    (0..96).map(|k| response(gains, 48_000.0, 20.0 * 1000f32.powf(k as f32 / 95.0))).fold(0.0, f32::max)
}

/// The filters, owned by the audio callback. Nothing here allocates.
pub struct Eq {
    rate: f32,
    now: [f32; BANDS + 1], // band gains and the level before them, in dB
    pre: f32,
    f: [Filter; BANDS],
    wait: usize,
    idle: bool,
}

impl Eq {
    pub fn new(rate: u32, ctl: &EqControls) -> Self {
        let mut e = Eq { rate: rate.max(1) as f32, now: ctl.target(), pre: 1.0, f: [Filter::default(); BANDS], wait: 0, idle: false };
        e.shape();
        e
    }

    fn shape(&mut self) {
        self.pre = 10f32.powf(self.now[BANDS] / 20.0);
        for (i, f) in self.f.iter_mut().enumerate() {
            (f.b, f.a) = coefficients(i, self.rate, self.now[i]);
        }
    }

    #[inline]
    pub fn run(&mut self, l: f32, r: f32, ctl: &EqControls) -> (f32, f32) {
        if self.wait == 0 {
            self.wait = STEP;
            let to = ctl.target();
            if self.now != to {
                for (v, t) in self.now.iter_mut().zip(to) {
                    *v += (t - *v).clamp(-STEP_DB, STEP_DB);
                }
                self.shape();
                self.idle = false;
            } else if !self.idle && self.now.iter().all(|v| *v == 0.0) {
                self.idle = self.f.iter().all(|f| f.z.iter().flatten().all(|z| z.abs() < 1e-5));
                if self.idle {
                    self.f.iter_mut().for_each(|f| f.z = [[0.0; 2]; 2]);
                }
            }
        }
        self.wait -= 1;
        if self.idle {
            return (l, r);
        }
        let mut x = [l * self.pre, r * self.pre];
        for f in &mut self.f {
            for (ch, v) in x.iter_mut().enumerate() {
                let y = f.b[0] * *v + f.z[ch][0];
                f.z[ch][0] = f.b[1] * *v - f.a[0] * y + f.z[ch][1];
                f.z[ch][1] = f.b[2] * *v - f.a[1] * y;
                *v = y;
            }
        }
        (x[0], x[1])
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const RATE: u32 = 48_000;

    fn tone(eq: &mut Eq, ctl: &EqControls, hz: f32) -> f32 {
        let mut peak = 0f32;
        for i in 0..RATE as usize {
            let x = 0.1 * (std::f32::consts::TAU * hz * i as f32 / RATE as f32).sin();
            let (y, _) = eq.run(x, x, ctl);
            if i > RATE as usize / 2 {
                peak = peak.max(y.abs());
            }
        }
        20.0 * (peak / 0.1).log10()
    }

    #[test]
    fn flat_or_off_leaves_every_sample_alone() {
        let ctl = EqControls::new();
        ctl.set(false, [12.0; BANDS]);
        let mut eq = Eq::new(RATE, &ctl);
        for i in 0..2000 {
            let x = ((i * 7919) % 1000) as f32 / 1000.0 - 0.5;
            assert_eq!(eq.run(x, -x, &ctl), (x, -x));
        }
    }

    #[test]
    fn each_band_changes_its_own_part_of_the_sound() {
        for (i, hz) in [(0, 30.0), (1, 150.0), (2, 400.0), (3, 1000.0), (4, 2400.0), (5, 15_000.0)] {
            for db in [-12.0f32, 6.0, 12.0] {
                let ctl = EqControls::new();
                let mut g = [0.0; BANDS];
                g[i] = db;
                ctl.set(true, g);
                let got = tone(&mut Eq::new(RATE, &ctl), &ctl, hz) - f32::from_bits(ctl.pre.load(Ordering::Relaxed));
                assert!((got - db).abs() < 1.0, "{hz} Hz: asked {db}, got {got}");
            }
        }
    }

    #[test]
    fn no_setting_makes_any_tone_louder() {
        for g in [[12.0; BANDS], [12.0, 12.0, 0.0, -12.0, 12.0, 12.0], [-12.0; BANDS], [5.0, 3.0, -1.0, 0.0, 2.0, 4.0]] {
            let ctl = EqControls::new();
            ctl.set(true, g);
            for hz in [40.0, 100.0, 150.0, 300.0, 1000.0, 2400.0, 6000.0, 12_000.0] {
                let got = tone(&mut Eq::new(RATE, &ctl), &ctl, hz);
                assert!(got < 0.2, "{g:?} at {hz} Hz: {got} dB");
            }
        }
    }

    #[test]
    fn moving_a_band_does_not_click() {
        let ctl = EqControls::new();
        let mut eq = Eq::new(RATE, &ctl);
        let (mut last, mut jump) = (0f32, 0f32);
        for i in 0..RATE as usize {
            if i == 10_000 {
                ctl.set(true, [12.0, 6.0, 0.0, -12.0, 0.0, 12.0]);
            }
            if i == 30_000 {
                ctl.set(false, [0.0; BANDS]);
            }
            let x = 0.5 * (std::f32::consts::TAU * 100.0 * i as f32 / RATE as f32).sin();
            let (y, _) = eq.run(x, x, &ctl);
            jump = jump.max((y - last).abs());
            last = y;
        }
        // The tone itself moves 0.0065 a sample.
        assert!(jump < 0.02, "a jump of {jump}");
        assert!(eq.idle, "back to untouched samples");
    }

    #[test]
    fn a_bad_number_counts_as_flat() {
        let ctl = EqControls::new();
        ctl.set(true, [f32::NAN, f32::INFINITY, 0.0, 0.0, 0.0, 0.0]);
        assert_eq!(ctl.target(), [0.0; BANDS + 1]);
    }
}
