//! Live audio output.
//!
//! The AI sidecar renders the master in chunks (raw f32 stereo at 44.1 kHz) and writes them to
//! files. The feeder thread reads each chunk, resamples it to the device rate and pushes it into a
//! lock-free ring buffer. The audio callback only pops from that buffer, applies the master volume
//! and counts frames, so the play position comes straight from what the device has consumed.

use std::collections::VecDeque;
use std::path::PathBuf;
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, AtomicU32, AtomicU64, Ordering};
use std::sync::mpsc::{self, Receiver, Sender};
use std::thread;
use std::time::Duration;

use audioadapter_buffers::direct::InterleavedSlice;
use cpal::traits::{DeviceTrait, HostTrait, StreamTrait};
use rubato::{Fft, FixedSync, Resampler};
use serde::Serialize;

use crate::eq::{Eq, EqControls};
use crate::fx::{Fx, FxControls};

pub const SOURCE_RATE: u32 = 44_100;
const SCRATCH_S: f32 = 0.42;      // the scratch a jump comes in with
const VOICE_LEAD_S: f64 = 0.35;   // silence before an announcement while the music ducks
const VOICE_MAX_S: f32 = 40.0;    // longest announcement the voice ring holds
const DUCK: f32 = 0.28;           // music level under a voice, until Settings says otherwise
const SFX_DUCK: f32 = 0.7;        // music under a soundboard sound: about 3 dB, the sound sits on top
const SFX_MAX_S: f64 = 12.0;      // longest soundboard sound played

/// A soundboard sound to play: interleaved stereo at the device rate, after `delay` frames (so it
/// lands on the beat), at `gain`. The buffer is shared with the sound bank, so the audio thread
/// never frees it.
pub struct Sfx {
    buf: Arc<Vec<f32>>,
    rate: u32,
    when: When,
    /// Frames into the sound that belong on a moment of the clock.
    mark: usize,
    gain: f32,
}

/// A decoded soundboard sound at the device rate. `end`: seconds into it where it is over for the ear.
#[derive(Clone)]
pub struct Sound {
    pub buf: Arc<Vec<f32>>,
    pub rate: u32,
    pub end: f64,
}

/// When a sound is heard.
#[derive(Clone, Copy, Debug)]
pub enum When {
    /// This many seconds from now, counted with the music: both go through the same output, so a
    /// sound on a beat needs no thought about how late that output is.
    In(f64),
    /// At a moment of the clock, whatever the output's delay is. `to_end`: the sound ends there.
    At { at: std::time::Instant, to_end: bool },
}

impl When {
    /// From Unix milliseconds, at most half a minute ahead.
    pub fn clock(ms: f64, to_end: bool) -> Result<Self, String> {
        let now = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map_err(|e| e.to_string())?;
        let ahead = ms / 1000.0 - now.as_secs_f64();
        if !(0.0..=30.0).contains(&ahead) {
            return Err("That moment is gone or too far ahead".into());
        }
        Ok(Self::At { at: std::time::Instant::now() + Duration::from_secs_f64(ahead), to_end })
    }
}

struct Playing {
    buf: Arc<Vec<f32>>,
    pos: usize,  // in samples
    wait: usize, // frames until it starts
    gain: f32,
}

/// The soundboard in the audio callback. One sound plays at a time, and a new one replaces it at
/// the moment it starts, not while it still waits.
#[derive(Default)]
struct Board {
    now: Option<Playing>,
    next: Option<Playing>,   // a pad that waits for its beat
    stroke: Option<Playing>, // a sound that waits for a moment of the clock: no pad takes its place
}

impl Board {
    /// `now`: the time of this callback, `late`: seconds until what it writes is heard.
    fn add(&mut self, s: Sfx, now: std::time::Instant, late: f64) {
        if s.gain == 0.0 {
            *self = Self::default(); // how the UI says stop
            return;
        }
        let clock = matches!(s.when, When::At { .. });
        let (mut wait, mut skip) = (0, 0);
        match s.when {
            When::In(secs) => wait = (secs.clamp(0.0, 8.0) * s.rate as f64) as usize,
            When::At { at, .. } => {
                let left = at.checked_duration_since(now).map_or_else(|| -now.duration_since(at).as_secs_f64(), |d| d.as_secs_f64());
                // Frames from the first one of this callback to the start. Too late: join in the middle.
                let start = ((left - late) * s.rate as f64).round() as i64 - s.mark as i64;
                (wait, skip) = (start.max(0) as usize, (-start).max(0) as usize);
            }
        }
        let new = Playing { pos: (skip * 2).min(s.buf.len()), buf: s.buf, wait, gain: s.gain };
        match (wait, clock) {
            (0, _) => (self.now, self.next) = (Some(new), None),
            (_, false) => self.next = Some(new),
            (_, true) => self.stroke = Some(new),
        }
    }

    /// One frame: left, right, and whether a sound is on.
    fn frame(&mut self) -> (f32, f32, bool) {
        for waiting in [&mut self.next, &mut self.stroke] {
            match waiting {
                Some(w) if w.wait > 0 => w.wait -= 1,
                Some(_) => self.now = waiting.take(),
                None => {}
            }
        }
        let Some(p) = self.now.as_mut() else { return (0.0, 0.0, false) };
        if p.pos + 1 >= p.buf.len() {
            self.now = None;
            return (0.0, 0.0, false);
        }
        let (l, r) = (p.buf[p.pos] * p.gain, p.buf[p.pos + 1] * p.gain);
        p.pos += 2;
        (l, r, true)
    }
}
const DUCK_ATTACK_S: f32 = 0.18;
const DUCK_RELEASE_S: f32 = 0.7;

const RING_SECONDS: f32 = 4.0;
const SILENT_RATE: u32 = 48_000; // what MYDJ_NO_AUDIO pretends the device runs at
const TAP_SECONDS: f32 = 2.0; // the phone streamer empties it every few ms

#[derive(Serialize, Clone)]
pub struct OutputDevice {
    pub id: String,
    pub name: String,
    pub default: bool,
}

/// State shared between the audio callback, the feeder and the app.
pub struct Shared {
    pub played: AtomicU64,  // device frames consumed since the current start
    pub start_t: AtomicU64, // f64 bits: set position (seconds) at the current start
    pub out_rate: AtomicU32,
    pub effective_speed: AtomicU32, // f32 bits: master varispeed after the glide
    pub volume: AtomicU32, // f32 bits
    pub paused: AtomicBool,
    pub underruns: AtomicU64,
    pub generation: AtomicU64, // stream generation the player accepts chunks from
    pub drain: AtomicBool,
    pub remix: AtomicBool,     // a remix is being listened to, not the set
    pub scratch: AtomicBool,   // set by start(): open the new position with a short scratch
    pub fx: FxControls,        // live deck effects over the rendered set
    pub eq: EqControls,        // the listener's equalizer, on this computer's speakers only
    pub spectrum: crate::spectrum::SpectrumLevels, // live band levels of the output, for the display
    /// Spoken announcements (interleaved stereo at the device rate), mixed over the music with
    /// the music ducked under them. The callback owns the other end.
    pub voice: std::sync::Mutex<Option<rtrb::Producer<f32>>>,
    /// Soundboard triggers. One sound plays at a time: a new one replaces the one playing.
    pub sfx: std::sync::Mutex<Option<rtrb::Producer<Sfx>>>,
    pub duck: AtomicU32, // f32 bits: music level under a voice (0..1)
    /// Phone listening (remote.rs): while on, the callback copies the finished mix (before the
    /// PC volume) into the tap ring, whose other end the streamer takes from `tap`.
    pub tap_on: AtomicBool,
    pub tap: std::sync::Mutex<Option<rtrb::Consumer<f32>>>,
    pub tap_gen: AtomicU64, // bumped when a new device makes a new tap ring
    /// The PC's own speakers are silent (the music plays on a phone). Stays on until turned off.
    pub pc_mute: AtomicBool,
}

impl Shared {
    fn new() -> Self {
        Shared {
            played: AtomicU64::new(0),
            start_t: AtomicU64::new(0f64.to_bits()),
            out_rate: AtomicU32::new(48_000),
            effective_speed: AtomicU32::new(1f32.to_bits()),
            volume: AtomicU32::new(0.8f32.to_bits()),
            paused: AtomicBool::new(true),
            underruns: AtomicU64::new(0),
            generation: AtomicU64::new(0),
            drain: AtomicBool::new(false),
            remix: AtomicBool::new(false),
            scratch: AtomicBool::new(false),
            fx: FxControls::new(),
            eq: EqControls::new(),
            spectrum: crate::spectrum::SpectrumLevels::new(),
            voice: std::sync::Mutex::new(None),
            sfx: std::sync::Mutex::new(None),
            duck: AtomicU32::new(DUCK.to_bits()),
            tap_on: AtomicBool::new(false),
            tap: std::sync::Mutex::new(None),
            tap_gen: AtomicU64::new(0),
            pc_mute: AtomicBool::new(false),
        }
    }

    pub fn position(&self) -> f64 {
        let rate = self.out_rate.load(Ordering::Relaxed).max(1) as f64;
        f64::from_bits(self.start_t.load(Ordering::Relaxed))
            + self.played.load(Ordering::Relaxed) as f64 / rate
    }
}

pub struct Chunk {
    pub path: PathBuf,
    pub generation: u64,
}

enum Cmd {
    Open(Option<String>),
    Pause(bool),
    /// A voice is queued: run the output for this many seconds even with the deck stopped.
    Wake(f64),
}

pub struct Player {
    pub shared: Arc<Shared>,
    cmd: Sender<Cmd>,
    chunks: Sender<Chunk>,
    flush: Arc<AtomicBool>,
    device: std::sync::Mutex<Option<Option<String>>>, // None until the first open
}

pub fn list_devices() -> Vec<OutputDevice> {
    let host = cpal::default_host();
    let default_id = host
        .default_output_device()
        .and_then(|d| d.id().ok())
        .map(|i| i.to_string());
    let mut out = Vec::new();
    if let Ok(devs) = host.output_devices() {
        for d in devs {
            let (Ok(id), Ok(desc)) = (d.id(), d.description()) else {
                continue;
            };
            let id = id.to_string();
            out.push(OutputDevice {
                default: Some(&id) == default_id.as_ref(),
                id,
                name: desc.name().to_string(),
            });
        }
    }
    out
}

impl Player {
    pub fn new(on_error: impl Fn(String) + Send + Sync + 'static) -> Self {
        let shared = Arc::new(Shared::new());
        let (cmd_tx, cmd_rx) = mpsc::channel::<Cmd>();
        let (chunk_tx, chunk_rx) = mpsc::channel::<Chunk>();
        let flush = Arc::new(AtomicBool::new(false));
        let (prod_tx, prod_rx) = mpsc::channel::<rtrb::Producer<f32>>();
        let on_error = Arc::new(on_error);

        // The audio thread owns the device stream (cpal streams are not Send on every host).
        {
            let shared = shared.clone();
            let on_error = on_error.clone();
            thread::Builder::new()
                .name("audio".into())
                .spawn(move || audio_thread(cmd_rx, prod_tx, shared, on_error))
                .expect("audio thread");
        }
        {
            let shared = shared.clone();
            let flush = flush.clone();
            let on_error = on_error.clone();
            thread::Builder::new()
                .name("feeder".into())
                .spawn(move || feeder_thread(chunk_rx, prod_rx, shared, flush, on_error))
                .expect("feeder thread");
        }
        let p = Player {
            shared,
            cmd: cmd_tx,
            chunks: chunk_tx,
            flush,
            device: std::sync::Mutex::new(None),
        };
        p.open(None);
        p
    }

    /// Switch the output device. Asking for the device already in use does nothing, so a
    /// reloaded UI restoring its settings never interrupts the music.
    pub fn open(&self, device_id: Option<String>) {
        let mut cur = self.device.lock().unwrap();
        if cur.as_ref() == Some(&device_id) {
            return;
        }
        *cur = Some(device_id.clone());
        let _ = self.cmd.send(Cmd::Open(device_id));
    }

    /// Start a new stream generation at set position `t`: drops everything buffered. With
    /// `scratch`, the new spot comes in with a short baby scratch, like a DJ dropping the needle
    /// there; the clock starts that long before `t` so the position stays exact.
    pub fn start(&self, generation: u64, t: f64, scratch: bool) {
        self.shared.generation.store(generation, Ordering::SeqCst);
        let t0 = if scratch { t - SCRATCH_S as f64 } else { t };
        self.shared.start_t.store(t0.to_bits(), Ordering::SeqCst);
        self.shared.scratch.store(scratch, Ordering::SeqCst);
        self.shared.drain.store(true, Ordering::SeqCst);
        self.shared.fx.reset.store(true, Ordering::SeqCst);
        self.flush.store(true, Ordering::SeqCst);
        self.set_paused(false);
    }

    pub fn push(&self, chunk: Chunk) {
        let _ = self.chunks.send(chunk);
    }

    pub fn set_paused(&self, paused: bool) {
        self.shared.paused.store(paused, Ordering::SeqCst);
        let _ = self.cmd.send(Cmd::Pause(paused));
    }

    /// Speak over the deck: `src` is interleaved stereo at `rate`. The music ducks a moment
    /// before the voice starts and comes back after it. Returns how long it will speak.
    pub fn say(&self, src: &[f32], rate: u32) -> Result<f64, String> {
        let out_rate = self.shared.out_rate.load(Ordering::SeqCst).max(1) as f64;
        if src.len() < 2 {
            return Err("nothing to say".into());
        }
        let buf = voice_frames(src, rate, out_rate);
        let frames_out = buf.len() / 2 - (out_rate * VOICE_LEAD_S) as usize;
        let mut slot = self.shared.voice.lock().unwrap();
        let prod = slot.as_mut().ok_or("no audio output is open")?;
        if prod.slots() < buf.len() {
            return Err("still speaking: try again when this announcement ends".into());
        }
        for v in buf {
            let _ = prod.push(v);
        }
        drop(slot);
        let secs = frames_out as f64 / out_rate + VOICE_LEAD_S;
        let _ = self.cmd.send(Cmd::Wake(secs));
        Ok(frames_out as f64 / out_rate)
    }

    /// The device rate sounds must be resampled to (see `resample`).
    pub fn out_rate(&self) -> u32 {
        self.shared.out_rate.load(Ordering::SeqCst).max(1)
    }

    /// Fire a soundboard sound. It must already be at `out_rate()`; a sound made for another rate
    /// (the device changed since) is refused, so the caller resamples again.
    pub fn sfx(&self, sound: &Sound, when: When, gain: f32) -> Result<f64, String> {
        let (buf, rate) = (sound.buf.clone(), sound.rate);
        let out_rate = self.out_rate();
        if rate != out_rate {
            return Err("rate".into());
        }
        let (delay_s, mark) = match when {
            When::In(s) => (s, 0),
            When::At { at, to_end } => (at.saturating_duration_since(std::time::Instant::now()).as_secs_f64(), if to_end { (sound.end * out_rate as f64) as usize } else { 0 }),
        };
        let secs = (buf.len() / 2) as f64 / out_rate as f64;
        let mut slot = self.shared.sfx.lock().unwrap();
        let prod = slot.as_mut().ok_or("no audio output is open")?;
        prod.push(Sfx { buf, rate, when, mark, gain: gain.clamp(0.0, 1.5) })
            .map_err(|_| "too many sounds at once".to_string())?;
        drop(slot);
        let _ = self.cmd.send(Cmd::Wake(delay_s + secs));
        Ok(secs)
    }

    /// How loud the music stays under an announcement: 0 silences it, 1 leaves it as it is.
    pub fn set_duck(&self, v: f32) {
        self.shared.duck.store(v.clamp(0.0, 1.0).to_bits(), Ordering::Relaxed);
    }

    pub fn set_volume(&self, v: f32) {
        self.shared
            .volume
            .store(v.clamp(0.0, 1.0).to_bits(), Ordering::Relaxed);
    }
}

/// Interleaved stereo at `rate` resampled to `out_rate`, at most SFX_MAX_S long (soundboard).
pub fn resample(src: &[f32], rate: u32, out_rate: u32) -> Vec<f32> {
    let cap = (rate as f64 * SFX_MAX_S) as usize * 2;
    let mut v = voice_frames(&src[..src.len().min(cap) & !1], rate, out_rate as f64);
    v.drain(..((out_rate as f64 * VOICE_LEAD_S) as usize * 2).min(v.len()));
    v
}

/// A voice clip (interleaved stereo at `rate`) resampled to the device rate, after a short
/// silence so the music has ducked before the first word. Linear resampling is plenty for a voice.
fn voice_frames(src: &[f32], rate: u32, out_rate: f64) -> Vec<f32> {
    let frames_in = src.len() / 2;
    let step = rate as f64 / out_rate;
    let frames_out = ((frames_in as f64) / step) as usize;
    let lead = (out_rate * VOICE_LEAD_S) as usize;
    let mut buf = Vec::with_capacity((lead + frames_out) * 2);
    buf.resize(lead * 2, 0.0);
    for i in 0..frames_out {
        let x = i as f64 * step;
        let j = x as usize;
        let f = (x - j as f64) as f32;
        let k = (j + 1).min(frames_in - 1);
        for ch in 0..2 {
            buf.push(src[j * 2 + ch] * (1.0 - f) + src[k * 2 + ch] * f);
        }
    }
    buf
}

/// Developer switch for tests: with MYDJ_NO_AUDIO=1 no sound device is ever opened. A timer runs
/// the same callback instead, so the play position, effects and levels behave as usual.
pub fn no_audio() -> bool {
    std::env::var_os("MYDJ_NO_AUDIO").is_some_and(|v| v == "1")
}

/// Where the mix goes: a sound device, or nowhere at all at the same speed (see `no_audio`).
enum Output {
    Device(cpal::Stream),
    Silent(SilentClock),
}

impl Output {
    fn play(&self) -> Result<(), String> {
        match self {
            Output::Device(s) => s.play().map_err(|e| e.to_string()),
            Output::Silent(c) => {
                c.running.store(true, Ordering::SeqCst);
                Ok(())
            }
        }
    }

    fn pause(&self) {
        match self {
            Output::Device(s) => drop(s.pause()),
            Output::Silent(c) => c.running.store(false, Ordering::SeqCst),
        }
    }
}

struct SilentClock {
    running: Arc<AtomicBool>,
    stop: Arc<AtomicBool>,
}

impl Drop for SilentClock {
    fn drop(&mut self) {
        self.stop.store(true, Ordering::SeqCst);
    }
}

impl SilentClock {
    fn start(rate: u32, mut callback: impl FnMut(&mut [f32]) + Send + 'static) -> Result<Self, String> {
        let clock = SilentClock { running: Arc::new(AtomicBool::new(false)), stop: Arc::new(AtomicBool::new(false)) };
        let (running, stop) = (clock.running.clone(), clock.stop.clone());
        thread::Builder::new()
            .name("silent clock".into())
            .spawn(move || {
                let mut out = vec![0f32; rate as usize / 100 * 2]; // 10 ms, stereo
                let mut due = std::time::Instant::now();
                while !stop.load(Ordering::SeqCst) {
                    if running.load(Ordering::SeqCst) {
                        callback(&mut out);
                    }
                    due += Duration::from_millis(10);
                    let now = std::time::Instant::now();
                    if now > due + Duration::from_secs(1) {
                        due = now; // the PC slept: do not race to catch up
                    }
                    thread::sleep(due.saturating_duration_since(now));
                }
            })
            .map_err(|e| e.to_string())?;
        Ok(clock)
    }
}

fn audio_thread(
    rx: Receiver<Cmd>,
    prod_tx: Sender<rtrb::Producer<f32>>,
    shared: Arc<Shared>,
    on_error: Arc<dyn Fn(String) + Send + Sync>,
) {
    let mut stream: Option<Output> = None;
    // With the deck stopped the output is paused, so a voice would wait in its ring unheard.
    // A voice wakes it until this moment; then it is paused again (a running output can keep
    // Windows from sleeping).
    let mut awake_until: Option<std::time::Instant> = None;
    loop {
        let cmd = match awake_until {
            Some(t) => match rx.recv_timeout(t.saturating_duration_since(std::time::Instant::now())) {
                Ok(c) => Some(c),
                Err(mpsc::RecvTimeoutError::Timeout) => None,
                Err(mpsc::RecvTimeoutError::Disconnected) => break,
            },
            None => match rx.recv() {
                Ok(c) => Some(c),
                Err(_) => break,
            },
        };
        let Some(cmd) = cmd else {
            // The voice is done: back to sleep if the deck is still stopped.
            awake_until = None;
            if shared.paused.load(Ordering::SeqCst) {
                if let Some(s) = &stream {
                    s.pause();
                }
            }
            continue;
        };
        match cmd {
            Cmd::Open(id) => {
                stream = None; // closes the old device first
                awake_until = None;
                match open_stream(id, &shared, on_error.clone()) {
                    Ok((s, producer)) => {
                        if !shared.paused.load(Ordering::SeqCst) {
                            let _ = s.play();
                        }
                        stream = Some(s);
                        let _ = prod_tx.send(producer);
                    }
                    Err(e) => on_error(format!("Could not open the audio output: {e}")),
                }
            }
            Cmd::Pause(p) => {
                if p {
                    awake_until.get_or_insert_with(std::time::Instant::now); // let a voice finish first
                    continue;
                }
                awake_until = None;
                if let Some(s) = &stream {
                    if let Err(e) = s.play() {
                        on_error(format!("Audio output: {e}"));
                    }
                }
            }
            Cmd::Wake(secs) => {
                if let Some(s) = &stream {
                    if shared.paused.load(Ordering::SeqCst) {
                        if let Err(e) = s.play() {
                            on_error(format!("Audio output: {e}"));
                        }
                    }
                    // Kept while the music plays too, so pausing mid-announcement lets it finish.
                    let until = std::time::Instant::now() + Duration::from_secs_f64(secs.max(0.0) + 1.0);
                    awake_until = Some(awake_until.map_or(until, |t| t.max(until)));
                }
            }
        }
    }
}

fn open_stream(
    id: Option<String>,
    shared: &Arc<Shared>,
    on_error: Arc<dyn Fn(String) + Send + Sync>,
) -> Result<(Output, rtrb::Producer<f32>), String> {
    if no_audio() {
        let (mut callback, producer) = mix_callback(shared, SILENT_RATE, 2);
        return Ok((Output::Silent(SilentClock::start(SILENT_RATE, move |out| callback(out, 0.0))?), producer));
    }
    let host = cpal::default_host();
    let device = match id {
        Some(id) => {
            let parsed = id.parse().map_err(|_| "unknown device id".to_string())?;
            host.device_by_id(&parsed)
                .ok_or("that output device is not connected")?
        }
        None => host
            .default_output_device()
            .ok_or("no audio output device")?,
    };
    let supported = device.default_output_config().map_err(|e| e.to_string())?;
    if supported.sample_format() != cpal::SampleFormat::F32 {
        return Err(format!(
            "the device wants {:?} samples; only 32-bit float is supported",
            supported.sample_format()
        ));
    }
    let config = supported.config();
    let channels = config.channels as usize;
    let (mut callback, producer) = mix_callback(shared, config.sample_rate, channels);
    let stream = device
        .build_output_stream::<f32, _, _>(
            config,
            move |out: &mut [f32], info| {
                let time = info.timestamp();
                callback(out, time.playback.duration_since(time.callback).as_secs_f64())
            },
            move |e| on_error(format!("Audio output error: {e}")),
            None,
        )
        .map_err(|e| e.to_string())?;
    Ok((Output::Device(stream), producer))
}

/// Everything between the feeder's ring and the output: the rings for a new output at `rate`, and
/// the callback that fills its buffers, told how many seconds later what it writes is heard.
fn mix_callback(
    shared: &Arc<Shared>,
    rate: u32,
    channels: usize,
) -> (impl FnMut(&mut [f32], f64) + Send + 'static + use<>, rtrb::Producer<f32>) {
    shared.out_rate.store(rate, Ordering::SeqCst);
    let (producer, mut consumer) =
        rtrb::RingBuffer::<f32>::new((rate as f32 * RING_SECONDS) as usize * 2);
    let (voice_prod, mut voice) = rtrb::RingBuffer::<f32>::new((rate as f32 * VOICE_MAX_S) as usize * 2);
    *shared.voice.lock().unwrap() = Some(voice_prod); // a new device starts with no voice queued
    let (sfx_prod, mut sfx_in) = rtrb::RingBuffer::<Sfx>::new(8);
    *shared.sfx.lock().unwrap() = Some(sfx_prod);
    let (mut tap, tap_out) = rtrb::RingBuffer::<f32>::new((rate as f32 * TAP_SECONDS) as usize * 2);
    *shared.tap.lock().unwrap() = Some(tap_out);
    shared.tap_gen.fetch_add(1, Ordering::SeqCst);
    let mut board = Board::default();
    let mut sfx_duck = 1.0f32;
    let mut duck = 1.0f32;
    let attack = 1.0 - (-1.0 / (DUCK_ATTACK_S * rate as f32)).exp();
    let release = 1.0 - (-1.0 / (DUCK_RELEASE_S * rate as f32)).exp();
    let sh = shared.clone();
    // Effects and their scratch buffer are made here, before the stream runs: the callback
    // itself never allocates.
    let mut fx = Fx::new(rate);
    let mut eq = Eq::new(rate, &shared.eq);
    let mut analyzer = crate::spectrum::Analyzer::new(rate);
    const BLOCK: usize = 2048;
    let mut tmp = vec![0f32; BLOCK * 2];
    // Varispeed, like a turntable: the ring is read at `spd` frames per output frame with a cubic
    // (Hermite) interpolation over the last four frames, so pitch and tempo move together. The
    // set clock counts frames read from the ring, so it stays in set time at any speed.
    const GLIDE_PER_S: f64 = 0.05; // how fast the speed moves toward the target (5% per second)
    let mut spd = 1.0f64;
    shared.effective_speed.store(1f32.to_bits(), Ordering::Relaxed);
    let mut frac = 0.0f64;
    let mut hist = [[0f32; 2]; 4];
    let glide = GLIDE_PER_S / rate.max(1) as f64;
    let callback =
            move |out: &mut [f32], late: f64| {
                if sh.drain.load(Ordering::Acquire) {
                    out.fill(0.0);
                    while consumer.pop().is_ok() {}
                    hist = [[0f32; 2]; 4];
                    frac = 0.0;
                    sh.played.store(0, Ordering::Relaxed);
                    sh.drain.store(false, Ordering::Release);
                    return;
                }
                let vol = f32::from_bits(sh.volume.load(Ordering::Relaxed));
                let tap_on = sh.tap_on.load(Ordering::Relaxed);
                let mute = sh.pc_mute.load(Ordering::Relaxed);
                let duck_to = f32::from_bits(sh.duck.load(Ordering::Relaxed));
                while let Ok(t) = sfx_in.pop() {
                    if t.rate == rate {
                        board.add(t, std::time::Instant::now(), late.min(2.0));
                    }
                }
                let mut sfx_frame = || board.frame();
                if sh.paused.load(Ordering::Relaxed) {
                    analyzer.decay(&sh.spectrum);
                    out.fill(0.0); // the driver's buffer is not guaranteed to be silent
                    // An announcement still plays with the deck stopped.
                    for o in out.chunks_mut(channels) {
                        let (l, r) = if voice.slots() >= 2 {
                            (voice.pop().unwrap_or(0.0), voice.pop().unwrap_or(0.0))
                        } else {
                            (0.0, 0.0)
                        };
                        let (sl, sr, _) = sfx_frame();
                        let (el, er) = eq.run(l + sl, r + sr, &sh.eq);
                        o[0] = el * vol;
                        if channels > 1 {
                            o[1] = er * vol;
                        }
                        if tap_on && tap.slots() >= 2 {
                            let _ = tap.push(l + sl);
                            let _ = tap.push(r + sr);
                        }
                    }
                    if mute {
                        out.fill(0.0);
                    }
                    return;
                }
                let target = (f32::from_bits(sh.fx.speed.load(Ordering::Relaxed)) as f64).clamp(0.5, 1.5);
                let frames = out.len() / channels;
                out.fill(0.0); // whatever is not written below (underrun, extra channels) stays silent
                let mut read: u64 = 0;
                let mut starved = false;
                let mut done = 0;
                while done < frames {
                    let m = (frames - done).min(BLOCK);
                    for k in 0..m {
                        // step forward through the ring until the read point is between hist[1] and hist[2]
                        while frac >= 1.0 {
                            if consumer.slots() < 2 {
                                starved = true;
                                break;
                            }
                            let l = consumer.pop().unwrap_or(0.0);
                            let r = consumer.pop().unwrap_or(0.0);
                            hist = [hist[1], hist[2], hist[3], [l, r]];
                            read += 1;
                            frac -= 1.0;
                        }
                        if frac >= 1.0 {
                            tmp[2 * k] = 0.0; // underrun: silence, and wait for audio
                            tmp[2 * k + 1] = 0.0;
                            continue;
                        }
                        let t = frac as f32;
                        for ch in 0..2 {
                            let (y0, y1, y2, y3) = (hist[0][ch], hist[1][ch], hist[2][ch], hist[3][ch]);
                            let c1 = 0.5 * (y2 - y0);
                            let c2 = y0 - 2.5 * y1 + 2.0 * y2 - 0.5 * y3;
                            let c3 = 0.5 * (y3 - y0) + 1.5 * (y1 - y2);
                            tmp[2 * k + ch] = ((c3 * t + c2) * t + c1) * t + y1;
                        }
                        frac += spd;
                        spd += (target - spd).clamp(-glide, glide);
                    }
                    fx.process(&mut tmp[..2 * m], &sh.fx, spd as f32);
                    analyzer.process(&tmp[..2 * m]);
                    for k in 0..m {
                        let o = &mut out[(done + k) * channels..(done + k + 1) * channels];
                        let (vl, vr, speaking) = if voice.slots() >= 2 {
                            (voice.pop().unwrap_or(0.0), voice.pop().unwrap_or(0.0), true)
                        } else {
                            (0.0, 0.0, false)
                        };
                        duck += if speaking { (duck_to - duck) * attack } else { (1.0 - duck) * release };
                        let (sl, sr, sounding) = sfx_frame();
                        sfx_duck += if sounding { (SFX_DUCK - sfx_duck) * attack } else { (1.0 - sfx_duck) * release };
                        let m = duck.min(sfx_duck);
                        let (l, r) = (tmp[2 * k] * m + vl + sl, tmp[2 * k + 1] * m + vr + sr);
                        let (el, er) = eq.run(l, r, &sh.eq);
                        o[0] = el * vol;
                        if channels > 1 {
                            o[1] = er * vol;
                        }
                        if tap_on && tap.slots() >= 2 {
                            let _ = tap.push(l);
                            let _ = tap.push(r);
                        }
                    }
                    done += m;
                }
                analyzer.publish(&sh.spectrum);
                if mute {
                    out.fill(0.0); // the phone has the music; the tap above already took it
                }
                sh.effective_speed.store((spd as f32).to_bits(), Ordering::Relaxed);
                if starved {
                    sh.underruns.fetch_add(1, Ordering::Relaxed);
                }
                sh.played.fetch_add(read, Ordering::Relaxed);
            };
    (callback, producer)
}

#[cfg(windows)]
fn raise_priority() {
    #[link(name = "kernel32")]
    unsafe extern "system" {
        fn GetCurrentThread() -> *mut std::ffi::c_void;
        fn SetThreadPriority(thread: *mut std::ffi::c_void, priority: i32) -> i32;
    }
    const THREAD_PRIORITY_ABOVE_NORMAL: i32 = 1;
    // SAFETY: both calls act on the calling thread's own pseudo-handle and take no pointers.
    unsafe {
        SetThreadPriority(GetCurrentThread(), THREAD_PRIORITY_ABOVE_NORMAL);
    }
}

#[cfg(not(windows))]
fn raise_priority() {}

fn feeder_thread(
    rx: Receiver<Chunk>,
    prod_rx: Receiver<rtrb::Producer<f32>>,
    shared: Arc<Shared>,
    flush: Arc<AtomicBool>,
    on_error: Arc<dyn Fn(String) + Send + Sync>,
) {
    // This thread keeps the ring full: above normal priority, so learning a song (which can
    // load every core) never leaves the output waiting for audio.
    raise_priority();
    let mut producer: Option<rtrb::Producer<f32>> = None;
    let mut resampler: Option<(u32, Fft<f32>)> = None;
    let mut pending: VecDeque<f32> = VecDeque::new(); // resampled, waiting for ring space
    let mut input: Vec<f32> = Vec::new(); // source samples waiting for a full resampler block
    let mut pending_chunks: VecDeque<Chunk> = VecDeque::new();
    let mut scratch_due = false;
    loop {
        if let Ok(p) = prod_rx.try_recv() {
            producer = Some(p); // new device: its ring starts empty
            resampler = None;
        }
        if flush.swap(false, Ordering::SeqCst) {
            scratch_due = shared.scratch.swap(false, Ordering::SeqCst);
            pending.clear();
            input.clear();
            resampler = None;
            // Old chunks still queued in the channel belong to the old generation: drop them.
            while let Ok(c) = rx.try_recv() {
                if c.generation == shared.generation.load(Ordering::SeqCst) {
                    pending_chunks.push_back(c);
                } else {
                    let _ = std::fs::remove_file(&c.path);
                }
            }
            // Wait for the callback to empty the ring (bounded, in case the device is gone).
            for _ in 0..50 {
                if !shared.drain.load(Ordering::Acquire) {
                    break;
                }
                thread::sleep(Duration::from_millis(10));
            }
        }
        let rate = shared.out_rate.load(Ordering::SeqCst);

        // Move pending samples into the ring.
        if let Some(p) = producer.as_mut() {
            let n = p.slots().min(pending.len());
            for _ in 0..n {
                let _ = p.push(pending.pop_front().unwrap());
            }
        }
        if pending.len() > (rate as usize) * 2 {
            thread::sleep(Duration::from_millis(20));
            continue;
        }

        let next = match pending_chunks.pop_front() {
            Some(c) => Ok(c),
            None => rx.recv_timeout(Duration::from_millis(20)),
        };
        match next {
            Ok(chunk) => {
                if chunk.generation != shared.generation.load(Ordering::SeqCst) {
                    let _ = std::fs::remove_file(&chunk.path);
                    continue;
                }
                let data = match std::fs::read(&chunk.path) {
                    Ok(d) => d,
                    Err(e) => {
                        on_error(format!("Lost a chunk of audio: {e}"));
                        continue;
                    }
                };
                let _ = std::fs::remove_file(&chunk.path);
                let samples: Vec<f32> = data
                    .chunks_exact(4)
                    .map(|b| f32::from_le_bytes([b[0], b[1], b[2], b[3]]))
                    .collect();
                if scratch_due {
                    scratch_due = false;
                    input.extend(crate::scratch::intro(&samples, SOURCE_RATE, SCRATCH_S));
                }
                input.extend(samples);
                if rate == SOURCE_RATE {
                    pending.extend(input.drain(..));
                    continue;
                }
                if resampler.as_ref().map(|(r, _)| *r) != Some(rate) {
                    match Fft::<f32>::new(
                        SOURCE_RATE as usize,
                        rate as usize,
                        1024,
                        2,
                        FixedSync::Input,
                    ) {
                        Ok(r) => resampler = Some((rate, r)),
                        Err(e) => {
                            on_error(format!("Resampler: {e}"));
                            continue;
                        }
                    }
                }
                let (_, rs) = resampler.as_mut().unwrap();
                let mut out = vec![0f32; rs.output_frames_max() * 2];
                loop {
                    let need = rs.input_frames_next();
                    if input.len() < need * 2 {
                        break;
                    }
                    let block: Vec<f32> = input.drain(..need * 2).collect();
                    let cap = out.len() / 2;
                    let (Ok(inp), Ok(mut outp)) = (
                        InterleavedSlice::new(&block, 2, need),
                        InterleavedSlice::new_mut(&mut out, 2, cap),
                    ) else {
                        break;
                    };
                    match rs.process_into_buffer(&inp, &mut outp, None) {
                        Ok((_, written)) => pending.extend(out[..written * 2].iter().copied()),
                        Err(e) => {
                            on_error(format!("Resampler: {e}"));
                            break;
                        }
                    }
                }
            }
            Err(mpsc::RecvTimeoutError::Timeout) => {}
            Err(mpsc::RecvTimeoutError::Disconnected) => return,
        }
    }
}

#[cfg(test)]
mod board_tests {
    use super::*;
    use std::time::Instant;

    const RATE: u32 = 48_000;

    fn sound(value: f32, secs: f64) -> Arc<Vec<f32>> {
        Arc::new(vec![value; (secs * RATE as f64) as usize * 2])
    }

    fn sfx(buf: Arc<Vec<f32>>, when: When, mark_s: f64) -> Sfx {
        Sfx { buf, rate: RATE, when, mark: (mark_s * RATE as f64) as usize, gain: 1.0 }
    }

    /// Plays callbacks of 10 ms and gives every frame with the time it is heard, in seconds from `t0`.
    fn run(board: &mut Board, t0: Instant, from: f64, late: f64, secs: f64, mut queue: Vec<(f64, Sfx)>) -> Vec<(f64, f32)> {
        let mut out = Vec::new();
        for k in 0..(secs / 0.01) as usize {
            let now = from + k as f64 * 0.01;
            while queue.first().is_some_and(|q| q.0 <= now) {
                board.add(queue.remove(0).1, t0 + Duration::from_secs_f64(now), late);
            }
            out.extend((0..480).map(|i| (now + late + i as f64 / RATE as f64, board.frame().0)));
        }
        out
    }

    #[test]
    fn a_riser_ends_and_the_boom_lands_on_the_stroke() {
        // Midnight is 12 s after t0. The riser is 4.09 s long and over after 3.15 (measured on the
        // one MyDJ brings); the outputs are a fast one, a usual one and a slow wireless one.
        for late in [0.003, 0.022, 0.25] {
            let t0 = Instant::now();
            let midnight = t0 + Duration::from_secs(12);
            let mut riser = vec![0.5f32; (3.15 * RATE as f64) as usize * 2];
            riser.resize((4.09 * RATE as f64) as usize * 2, 0.1);
            let out = run(&mut Board::default(), t0, 0.0, late, 14.0, vec![
                (0.5, sfx(Arc::new(riser), When::At { at: midnight, to_end: true }, 3.15)),
                (10.9, sfx(sound(0.9, 1.0), When::At { at: midnight, to_end: false }, 0.0)),
            ]);
            let heard = |v: f32| (out.iter().find(|x| x.1 == v).unwrap().0, out.iter().rev().find(|x| x.1 == v).unwrap().0);
            let (start, end) = heard(0.5);
            assert!((start - 8.85).abs() < 1e-3, "starts at {start}");
            assert!((end - 12.0).abs() < 1e-3, "the riser is over at {end} with an output {late} s late");
            assert!((heard(0.9).0 - 12.0).abs() < 1e-3, "the boom lands at {}", heard(0.9).0);
            assert!(!out.iter().any(|x| x.1 == 0.1), "nothing of its tail is left under the boom");
            let gap = out.iter().filter(|x| x.0 > start && x.0 < 12.5 && x.1 == 0.0).count();
            assert!(gap <= 1, "{gap} silent frames between the two");
        }
    }

    #[test]
    fn a_late_riser_joins_in_the_middle_and_still_ends_in_time() {
        let t0 = Instant::now();
        let out = run(&mut Board::default(), t0, 0.0, 0.02, 4.0,
            vec![(0.0, sfx(sound(0.5, 3.0), When::At { at: t0 + Duration::from_secs(2), to_end: true }, 3.0))]);
        let end = out.iter().rev().find(|x| x.1 == 0.5).unwrap().0;
        assert!((end - 2.0).abs() < 1e-3, "{end}");
    }

    #[test]
    fn a_pad_on_the_next_beat_lets_the_last_one_play_until_then() {
        let t0 = Instant::now();
        let out = run(&mut Board::default(), t0, 0.0, 0.0, 2.0,
            vec![(0.0, sfx(sound(0.5, 1.5), When::In(0.0), 0.0)), (0.2, sfx(sound(0.9, 0.5), When::In(0.3), 0.0))]);
        assert!((out.iter().find(|x| x.1 == 0.9).unwrap().0 - 0.5).abs() < 1e-3);
        assert!((out.iter().rev().find(|x| x.1 == 0.5).unwrap().0 - 0.5).abs() < 1e-3);
        // A pad pressed meanwhile does not cost the boom at midnight, and Stop (gain 0) ends everything.
        let stroke = || sfx(sound(0.7, 0.5), When::At { at: t0 + Duration::from_secs(1), to_end: false }, 0.0);
        let mut b = Board::default();
        b.add(stroke(), t0, 0.0);
        let out = run(&mut b, t0, 0.0, 0.0, 2.0, vec![(0.5, sfx(sound(0.5, 2.0), When::In(0.0), 0.0))]);
        assert!((out.iter().find(|x| x.1 == 0.7).unwrap().0 - 1.0).abs() < 1e-3);
        let mut b = Board::default();
        for s in [sfx(sound(0.5, 1.0), When::In(0.0), 0.0), sfx(sound(0.9, 1.0), When::In(0.5), 0.0), stroke()] {
            b.add(s, t0, 0.0);
        }
        b.add(Sfx { gain: 0.0, ..sfx(sound(0.5, 0.1), When::In(0.0), 0.0) }, t0, 0.0);
        assert!((0..2 * RATE).all(|_| b.frame().0 == 0.0));
    }

    #[test]
    fn a_moment_that_is_gone_is_refused() {
        let now = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_secs_f64() * 1000.0;
        assert!(When::clock(now - 500.0, false).is_err() && When::clock(now + 60_000.0, false).is_err() && When::clock(f64::NAN, false).is_err());
        assert!(matches!(When::clock(now + 5000.0, true), Ok(When::At { to_end: true, .. })));
    }
}

#[cfg(test)]
mod voice_tests {
    use super::*;

    #[test]
    fn voice_is_resampled_after_a_lead_in() {
        // one second of a 441 Hz tone at 44.1 kHz, left only
        let src: Vec<f32> = (0..44_100)
            .flat_map(|i| [(i as f32 * 441.0 * std::f32::consts::TAU / 44_100.0).sin(), 0.0])
            .collect();
        let out = voice_frames(&src, 44_100, 48_000.0);
        let lead = (48_000.0 * VOICE_LEAD_S) as usize;
        assert_eq!(out.len() / 2, lead + 48_000, "length follows the device rate");
        assert!(out[..lead * 2].iter().all(|&v| v == 0.0), "silent lead-in");
        let body = &out[lead * 2..];
        assert!(body.iter().skip(1).step_by(2).all(|&v| v == 0.0), "channels stay apart");
        let peak = body.iter().step_by(2).fold(0f32, |m, v| m.max(v.abs()));
        assert!(peak > 0.98 && peak <= 1.0, "level kept: {peak}");
        // the tone still crosses zero 882 times a second: pitch unchanged
        let left: Vec<f32> = body.iter().step_by(2).copied().collect();
        let crossings = left.windows(2).filter(|w| (w[0] < 0.0) != (w[1] < 0.0)).count();
        assert!((878..=886).contains(&crossings), "{crossings}");
    }

    #[test]
    fn silent_clock_plays_in_real_time() {
        let shared = Arc::new(Shared::new());
        let (mut callback, mut producer) = mix_callback(&shared, SILENT_RATE, 2);
        for _ in 0..SILENT_RATE {
            let _ = producer.push(0.5);
            let _ = producer.push(-0.5);
        }
        shared.paused.store(false, Ordering::SeqCst);
        let clock = SilentClock::start(SILENT_RATE, move |out| callback(out, 0.0)).unwrap();
        thread::sleep(Duration::from_millis(100));
        assert_eq!(shared.played.load(Ordering::SeqCst), 0, "stands still until it is told to play");
        clock.running.store(true, Ordering::SeqCst);
        thread::sleep(Duration::from_millis(500));
        let t = shared.position();
        assert!((0.3..0.7).contains(&t), "{t}");
    }

    #[test]
    fn same_rate_is_untouched() {
        let src = vec![0.1, -0.1, 0.2, -0.2, 0.3, -0.3];
        let out = voice_frames(&src, 48_000, 48_000.0);
        let lead = (48_000.0 * VOICE_LEAD_S) as usize;
        assert_eq!(&out[lead * 2..], &src[..]);
    }
}
