//! A live spectrum of what the player outputs, for the deck's spectrum display.
//!
//! Twenty-four band-pass filters, spaced evenly on a log scale from 40 Hz to 16 kHz, run on the
//! mono sum of the output (after the live FX, before the master volume, so the picture still
//! moves with the volume down). Each band has a fast-attack, slower-release level follower.
//! The callback publishes the levels once per buffer; the app reads them about 30 times a second.
//! Nothing here allocates once the stream runs.

use std::sync::atomic::{AtomicU32, Ordering};

pub const BANDS: usize = 24;

/// Band levels the callback writes and the app reads (f32 bits, dB below full scale).
pub struct SpectrumLevels {
    pub db: [AtomicU32; BANDS],
}

impl SpectrumLevels {
    pub fn new() -> Self {
        SpectrumLevels { db: std::array::from_fn(|_| AtomicU32::new((-90f32).to_bits())) }
    }
    pub fn read(&self) -> Vec<f32> {
        self.db.iter().map(|a| f32::from_bits(a.load(Ordering::Relaxed))).collect()
    }
}

#[derive(Clone, Copy, Default)]
struct Bp {
    b0: f32,
    b2: f32,
    a1: f32,
    a2: f32,
    z1: f32,
    z2: f32,
    env: f32,
}

pub struct Analyzer {
    bands: [Bp; BANDS],
    attack: f32,
    release: f32,
}

impl Analyzer {
    pub fn new(rate: u32) -> Self {
        let fs = rate.max(8000) as f32;
        let q = 4.0f32;
        let bands = std::array::from_fn(|i| {
            let f = 40.0 * (16000.0f32 / 40.0).powf(i as f32 / (BANDS - 1) as f32);
            let f = f.min(0.45 * fs);
            let w = 2.0 * std::f32::consts::PI * f / fs;
            let alpha = w.sin() / (2.0 * q);
            let a0 = 1.0 + alpha;
            Bp { b0: alpha / a0, b2: -alpha / a0, a1: -2.0 * w.cos() / a0, a2: (1.0 - alpha) / a0, ..Default::default() }
        });
        Analyzer {
            bands,
            attack: 1.0 - (-1.0 / (0.005 * fs)).exp(),
            release: 1.0 - (-1.0 / (0.12 * fs)).exp(),
        }
    }

    /// Feed interleaved stereo samples.
    pub fn process(&mut self, stereo: &[f32]) {
        for fr in stereo.chunks_exact(2) {
            let x = 0.5 * (fr[0] + fr[1]);
            for b in self.bands.iter_mut() {
                let y = b.b0 * x + b.z1;
                b.z1 = -b.a1 * y + b.z2;
                b.z2 = b.b2 * x - b.a2 * y;
                let a = y.abs();
                let k = if a > b.env { self.attack } else { self.release };
                b.env += (a - b.env) * k;
            }
        }
    }

    pub fn publish(&self, out: &SpectrumLevels) {
        for (b, a) in self.bands.iter().zip(out.db.iter()) {
            let db = 20.0 * (b.env + 1e-6).log10();
            a.store(db.max(-90.0).to_bits(), Ordering::Relaxed);
        }
    }

    /// Silence (paused or drained): let the display fall instead of freezing.
    pub fn decay(&mut self, out: &SpectrumLevels) {
        for b in self.bands.iter_mut() {
            b.env *= 0.6;
        }
        self.publish(out);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_tone_lights_its_band() {
        let mut an = Analyzer::new(48_000);
        let lv = SpectrumLevels::new();
        let f = 1000.0f32;
        let buf: Vec<f32> = (0..48_000)
            .flat_map(|n| {
                let v = (2.0 * std::f32::consts::PI * f * n as f32 / 48_000.0).sin() * 0.5;
                [v, v]
            })
            .collect();
        an.process(&buf);
        an.publish(&lv);
        let db = lv.read();
        let loudest = db.iter().enumerate().max_by(|a, b| a.1.partial_cmp(b.1).unwrap()).unwrap().0;
        let fc = 40.0 * (16000.0f32 / 40.0).powf(loudest as f32 / (BANDS - 1) as f32);
        assert!((fc / f).ln().abs() < 0.3, "band at {fc} Hz for a {f} Hz tone");
    }
}
