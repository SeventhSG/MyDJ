mod addon_programs;
mod addons;
mod eq;
mod fx;
mod platform;
mod player;
mod remote;
mod scratch;
mod setup;
mod spectrum;
mod sidecar;

use std::sync::atomic::Ordering;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use serde_json::{Value, json};
use tauri::{Emitter, Manager, State};

use player::{Chunk, OutputDevice, Player};
use sidecar::Sidecar;

/// Engine commands the UI may call. Anything else is refused, so a theme or an addon page
/// cannot drive the engine in ways the app does not expect.
const AI_COMMANDS: &[&str] = &[
    "ping",
    "library.scan",
    "library.analyze",
    "library.genres",
    "cache.size", "cache.clear",
    "set.prepare",
    "set.plan", "set.state", "set.fine",
    "set.request",
    "set.append",
    "set.focus", "set.move",
    "move.rate", "move.note", "move.noted", "move.skip",
    "sfx.list",
    "set.saved",
    "deck.export", "deck.import", "deck.cancel",
    "update.fetch",
    "set.clear",
    "engine.reload",
    "fetch", "fetch.cancel",
    "youtube.search", "youtube.find", "youtube.list", "youtube.signin", "soundcloud.search",
    "voice.list",
    "remix.pairs", "remix.make", "remix.list", "remix.save", "remix.drop", "remix.cancel",
    "clip.make", "clip.write", "clip.finish", "clip.drop",
    "offline.make", "offline.list", "offline.read", "offline.drop", "offline.cancel",
];

struct AppState {
    ai: Mutex<Option<Arc<Sidecar>>>,
    player: Arc<Player>,
    closing: std::sync::atomic::AtomicBool,
    /// Announcements spoken ahead of time and waiting for their cue (id, stereo samples at
    /// SOURCE_RATE). A few at most: the oldest goes when a new one would pass the cap.
    clips: Mutex<Vec<(u64, Vec<f32>)>>,
    clip_id: std::sync::atomic::AtomicU64,
    /// Soundboard sounds ready to fire, by file name, at the device rate.
    sounds: Mutex<std::collections::HashMap<String, player::Sound>>,
}

const MAX_CLIPS: usize = 6;

type RemoteState = Arc<remote::Remote>;

/// Phone mode (remote.rs): its on switch, address, pairing key and who is connected.
#[tauri::command]
fn remote_state(remote: State<'_, RemoteState>) -> Value {
    remote.state()
}

#[tauri::command]
fn remote_enable(remote: State<'_, RemoteState>, on: bool) -> Result<Value, String> {
    remote.set_enabled(on)?;
    Ok(remote.state())
}

/// A fresh pairing key: phones paired before must open the new link.
#[tauri::command]
fn remote_new_key(remote: State<'_, RemoteState>) -> Result<Value, String> {
    remote.new_pairing()?;
    Ok(remote.state())
}

/// Phone mode for the desktop window's link to phones: relay, room, secrets (see remote.rs).
#[tauri::command]
fn remote_link(remote: State<'_, RemoteState>) -> Result<Value, String> {
    remote.link()
}

/// A pairing code for a new phone, shown in Settings for a few minutes.
#[tauri::command]
fn remote_pair_code(remote: State<'_, RemoteState>) -> Result<Value, String> {
    remote.pair_code()
}

/// The desktop window's settings, so a phone opens with the same library and choices.
#[tauri::command]
fn remote_settings_push(remote: State<'_, RemoteState>, settings: Value) {
    remote.set_settings(settings);
}

/// Turn the PC's own speakers back on (or off) while a phone has the music.
#[tauri::command]
fn remote_pc_speakers(remote: State<'_, RemoteState>, on: bool) {
    remote.set_pc_speakers(on);
}

fn de<T: serde::de::DeserializeOwned>(v: Option<&Value>) -> Result<T, String> {
    serde_json::from_value(v.cloned().unwrap_or(Value::Null)).map_err(|e| format!("bad arguments: {e}"))
}

/// The voice a phone asks for. The address of a custom voice service comes from the PC's own
/// settings: the saved key is sent there, so a phone must not choose it.
fn phone_voice(h: &tauri::AppHandle, opts: Option<&Value>) -> Result<VoiceOpts, String> {
    let mut o: VoiceOpts = de(opts)?;
    o.endpoint = h.state::<RemoteState>().settings().get("ttsEndpoint").and_then(Value::as_str).unwrap_or_default().into();
    Ok(o)
}

/// One UI command sent by a phone: the same commands the window calls, minus those that only
/// make sense at the PC (installing, file dialogs, keys, devices, folders in Explorer).
async fn phone_call(h: tauri::AppHandle, cmd: String, a: Value) -> Result<Value, String> {
    if !remote::PHONE_COMMANDS.contains(&cmd.as_str()) {
        return Err("That works only on the PC".into());
    }
    let st = h.state::<AppState>();
    let g = |k: &str| a.get(k);
    let none = Value::Null;
    match cmd.as_str() {
        "ai_call" => {
            let c: String = de(g("cmd"))?;
            let args = remote::phone_ai(&h.state::<RemoteState>().settings(), &c, g("args").cloned().unwrap_or(json!({})))?;
            ai_call(st, c, args).await
        }
        "engine_setup" => Ok(json!(engine_setup())),
        // The PC's own volume, from a phone in Remote mode. The window shows it and saves it.
        "remote_pc_volume" => {
            let v: f32 = de(g("volume"))?;
            let v = v.clamp(0.0, 1.0);
            st.player.set_volume(v);
            let _ = h.emit("remote://volume", v);
            Ok(none)
        }
        "play_from" => play_from(st, de(g("t"))?, de(g("scratch"))?).await.map(|_| none),
        "stop" => stop(st).await.map(|_| none),
        "pause" => {
            pause(st, de(g("paused"))?);
            Ok(none)
        }
        "fx_set" => {
            fx_set(
                st, de(g("filter"))?, de(g("echo"))?, de(g("echoS"))?, de(g("rollS"))?,
                de(g("scratchBeat"))?, de(g("scratchStyle"))?, de(g("scratchLen"))?, de(g("speed"))?, de(g("eq"))?,
            );
            Ok(none)
        }
        "player_state" => Ok(player_state(st)),
        "player_bands" => Ok(json!(player_bands(st))),
        "tts_key_has" => tts_key_has(de(g("provider"))?).map(|b| json!(b)),
        "voice_say" => voice_say(st, de(g("text"))?, phone_voice(&h, g("opts"))?).await,
        "voice_prepare" => voice_prepare(st, de(g("text"))?, phone_voice(&h, g("opts"))?).await,
        "voice_play" => voice_play(st, de(g("id"))?).map(|v| json!(v)),
        "voice_drop" => {
            voice_drop(st, de(g("id"))?);
            Ok(none)
        }
        "voice_duck" => {
            voice_duck(st, de(g("level"))?);
            Ok(none)
        }
        "sfx_load" => sfx_load(st, de(g("ids"))?).await.map(|n| json!(n)),
        "sfx_play" => sfx_play(st, de(g("id"))?, de(g("delay"))?, de(g("gain"))?, de(g("at"))?, de(g("toEnd"))?).await.map(|v| json!(v)),
        "remote_settings" => Ok(h.state::<RemoteState>().settings()),
        "remote_pc_speakers" => {
            h.state::<RemoteState>().set_pc_speakers(de(g("on"))?);
            Ok(none)
        }
        "app_version" => Ok(json!(h.package_info().version.to_string())),
        _ => Err("That works only on the PC".into()),
    }
}

impl AppState {
    fn ai(&self) -> Result<Arc<Sidecar>, String> {
        self.ai
            .lock()
            .unwrap()
            .clone()
            .ok_or_else(|| "The AI engine is not running".to_string())
    }
}

#[tauri::command]
async fn ai_call(state: State<'_, AppState>, cmd: String, args: Value) -> Result<Value, String> {
    if !AI_COMMANDS.contains(&cmd.as_str()) {
        return Err(format!("unknown command {cmd}"));
    }
    // These listen to songs, which takes the AI models: without them each song would fail.
    if setup::models_missing()
        && matches!(cmd.as_str(), "library.analyze" | "set.plan" | "set.request" | "set.append")
    {
        return Err("MyDJ is still downloading its AI models. Mixing works as soon as that is done.".into());
    }
    let ai = state.ai()?;
    ai.call(&cmd, args).await
}

#[tauri::command]
async fn play_from(state: State<'_, AppState>, t: f64, scratch: Option<bool>) -> Result<(), String> {
    let ai = state.ai()?;
    let res = ai.call("stream.start", json!({ "from": t })).await?;
    let generation = res
        .get("gen")
        .and_then(Value::as_u64)
        .ok_or("engine did not start a stream")?;
    state.player.shared.remix.store(false, Ordering::SeqCst);
    // Jumping into the middle of the set comes in with a scratch unless the UI says otherwise.
    state.player.start(generation, t, scratch.unwrap_or(t > 0.5));
    Ok(())
}

/// Listen to a finished remix through the same output as the set. The engine refuses while a set plays.
#[tauri::command]
async fn remix_play(state: State<'_, AppState>, id: String, t: f64) -> Result<(), String> {
    let t = t.max(0.0);
    let res = state.ai()?.call("remix.play", json!({ "id": id, "from": t })).await?;
    let generation = res.get("gen").and_then(Value::as_u64).ok_or("the engine did not start the remix")?;
    state.player.shared.remix.store(true, Ordering::SeqCst);
    state.player.start(generation, t, false);
    Ok(())
}

#[tauri::command]
async fn stop(state: State<'_, AppState>) -> Result<(), String> {
    state.player.set_paused(true);
    state.ai()?.call("stream.stop", json!({})).await.map(|_| ())
}

#[tauri::command]
fn pause(state: State<'_, AppState>, paused: bool) {
    state.player.set_paused(paused);
}

/// Live deck effects. Each field is optional: only what is given changes.
#[tauri::command]
fn fx_set(
    state: State<'_, AppState>,
    filter: Option<f32>,
    echo: Option<bool>,
    echo_s: Option<f32>,
    roll_s: Option<f32>,
    scratch_beat: Option<f32>,
    scratch_style: Option<u32>,
    scratch_len: Option<f32>,
    speed: Option<f32>,
    eq: Option<[f32; 3]>,
) {
    let fx = &state.player.shared.fx;
    if let Some(e) = eq {
        for (i, v) in e.into_iter().enumerate() {
            fx.eq[i].store(v.clamp(0.0, 1.5).to_bits(), Ordering::Relaxed);
        }
    }
    if let Some(v) = speed {
        fx.speed.store(v.clamp(0.7, 1.25).to_bits(), Ordering::Relaxed);
    }
    if let Some(v) = filter {
        fx.filter.store(v.clamp(-1.0, 1.0).to_bits(), Ordering::Relaxed);
    }
    if let Some(v) = echo_s {
        fx.echo_s.store(v.clamp(0.05, 2.5).to_bits(), Ordering::Relaxed);
    }
    if let Some(v) = echo {
        fx.echo_on.store(v, Ordering::Relaxed);
    }
    if let Some(v) = roll_s {
        fx.roll_s.store(v.clamp(0.0, 2.5).to_bits(), Ordering::Relaxed);
    }
    if let Some(v) = scratch_style {
        fx.scratch_style.store(v.min(1), Ordering::Relaxed);
    }
    if let Some(v) = scratch_beat {
        // the length first: the beat is what starts it
        fx.scratch_len.store(scratch_len.unwrap_or(0.0).clamp(0.0, 4.0).to_bits(), Ordering::Relaxed);
        fx.scratch_beat.store(v.clamp(0.0, 1.2).to_bits(), Ordering::Relaxed);
    }
}

/// Live band levels of the output (dB, 24 bands from 40 Hz to 16 kHz), for the spectrum display.
#[tauri::command]
fn player_bands(state: State<'_, AppState>) -> Vec<f32> {
    state.player.shared.spectrum.read()
}

/// Open the visuals in a window of its own (or bring it forward). It is built from the window
/// entry in tauri.conf.json so it shares the main window's WebView2 settings; creating it from
/// the page with other browser arguments can fail on Windows. Keep this command async:
/// WebView2 needs the UI thread free while it creates the second window.
#[tauri::command]
async fn open_visualizer(app: tauri::AppHandle) -> Result<(), String> {
    if let Some(w) = app.get_webview_window("visualizer") {
        let _ = w.unminimize();
        let _ = w.show();
        return w.set_focus().map_err(|e| e.to_string());
    }
    let cfg = app
        .config()
        .app
        .windows
        .iter()
        .find(|w| w.label == "visualizer")
        .ok_or("The visuals window is not set up in this build")?
        .clone();
    tauri::WebviewWindowBuilder::from_config(&app, &cfg)
        .map_err(|e| e.to_string())?
        .build()
        .map(|_| ())
        .map_err(|e| e.to_string())
}

#[tauri::command]
fn set_volume(state: State<'_, AppState>, volume: f32) {
    state.player.set_volume(volume);
}

/// The equalizer on this computer's speakers: six bands in dB. A phone has its own.
#[tauri::command]
fn eq_set(state: State<'_, AppState>, on: bool, gains: [f32; eq::BANDS]) {
    state.player.shared.eq.set(on, gains);
}

/// Where playback is, so a reloaded UI can rejoin the set that is already running.
#[tauri::command]
fn player_state(state: State<'_, AppState>) -> Value {
    let sh = &state.player.shared;
    json!({
        "playing": !sh.paused.load(Ordering::Relaxed) && !sh.remix.load(Ordering::Relaxed), "t": sh.position(),
        "speed": f32::from_bits(sh.effective_speed.load(Ordering::Relaxed)),
        "targetSpeed": f32::from_bits(sh.fx.speed.load(Ordering::Relaxed)),
    })
}

// Voice provider API keys live in Windows Credential Manager, never in settings files. The UI
// can store, check for and remove a key; it can never read one back.
const TTS_PROVIDERS: &[&str] = &["openai", "elevenlabs", "azure", "custom"];

fn tts_entry(provider: &str) -> Result<keyring::Entry, String> {
    if !TTS_PROVIDERS.contains(&provider) {
        return Err(format!("unknown voice provider {provider}"));
    }
    keyring::Entry::new("MyDJ voice", provider).map_err(|e| e.to_string())
}

#[tauri::command]
fn tts_key_set(provider: String, key: String) -> Result<(), String> {
    let key = key.trim();
    if key.is_empty() || key.len() > 4096 {
        return Err("That key looks empty or too long".into());
    }
    tts_entry(&provider)?.set_password(key).map_err(|e| e.to_string())
}

#[tauri::command]
fn tts_key_has(provider: String) -> Result<bool, String> {
    match tts_entry(&provider)?.get_password() {
        Ok(_) => Ok(true),
        Err(keyring::Error::NoEntry) => Ok(false),
        Err(e) => Err(e.to_string()),
    }
}

#[tauri::command]
fn tts_key_clear(provider: String) -> Result<(), String> {
    match tts_entry(&provider)?.delete_credential() {
        Ok(()) | Err(keyring::Error::NoEntry) => Ok(()),
        Err(e) => Err(e.to_string()),
    }
}

// Addons: see addons.rs. The UI lists them, turns them on, shows their keys and
// answers the calls they make.
type AddonsState = Arc<addons::Addons>;

#[tauri::command]
fn addons_state(addons: State<'_, AddonsState>) -> Value {
    addons.rescan();
    addons.inner().run_programs();
    addons.state()
}

/// A message from an addon's page to its own program. MyDJ's window sends it on for the frame.
#[tauri::command]
fn addon_page_send(addons: State<'_, AddonsState>, id: String, data: Value) -> Result<(), String> {
    addons.from_page(&id, data)
}

#[tauri::command]
fn addon_enable(addons: State<'_, AddonsState>, id: String, on: bool) -> Result<(), String> {
    addons.inner().set_enabled(&id, on)
}

#[tauri::command]
fn addon_key(addons: State<'_, AddonsState>, id: String, fresh: Option<bool>) -> Result<String, String> {
    if fresh.unwrap_or(false) { addons.new_key(&id) } else { addons.key(&id) }
}

#[tauri::command]
fn addons_network(addons: State<'_, AddonsState>, listen: String, allow: Vec<String>) -> Result<(), String> {
    addons.inner().set_network(listen, allow)
}

#[tauri::command]
fn addon_reply(addons: State<'_, AddonsState>, id: u64, ok: bool, data: Value) {
    addons.reply(id, ok, data);
}

/// The voice chosen in Settings, as the UI sends it with every announcement.
#[derive(serde::Deserialize)]
#[serde(rename_all = "camelCase")]
struct VoiceOpts {
    provider: String,
    #[serde(default)]
    voice: String,
    #[serde(default)]
    endpoint: String,
    #[serde(default)]
    edge_voice: String,     // the Edge voice, any language Edge speaks
    #[serde(default)]
    cyrillic_voice: String, // the Edge voice for Cyrillic text when the main one cannot read it
    #[serde(default)]
    rate: i32,              // speed, percent (-50..50)
    #[serde(default)]
    pitch: i32,             // pitch, Hz (-50..50)
}

/// Turn `text` into a clip (stereo at SOURCE_RATE) with the chosen voice, plus the engine's reply.
async fn synth(state: &AppState, text: &str, o: &VoiceOpts) -> Result<(Vec<f32>, Value), String> {
    let text: String = text.split_whitespace().collect::<Vec<_>>().join(" ").chars().take(400).collect();
    if text.is_empty() {
        return Err("Nothing to say".into());
    }
    // The key stays in Rust and the engine: the UI never sees it.
    let key = match o.provider.as_str() {
        "openai" | "custom" => tts_entry(&o.provider)?.get_password().unwrap_or_default(),
        _ => String::new(),
    };
    let ai = state.ai()?;
    let res = ai
        .call("voice.say", json!({ "text": text, "provider": o.provider, "voice": o.voice,
                                   "endpoint": o.endpoint, "key": key,
                                   "edge_voice": o.edge_voice, "cyrillic_voice": o.cyrillic_voice,
                                   "rate": o.rate.clamp(-50, 50), "pitch": o.pitch.clamp(-50, 50) }))
        .await?;
    let path = res.get("path").and_then(Value::as_str).ok_or("the engine made no audio")?;
    let bytes = std::fs::read(path).map_err(|e| e.to_string());
    let _ = std::fs::remove_file(path);
    let samples: Vec<f32> = bytes?
        .chunks_exact(4)
        .map(|b| f32::from_le_bytes([b[0], b[1], b[2], b[3]]))
        .collect();
    Ok((samples, res))
}

/// Speak `text` over the deck now. Returns the seconds it speaks.
#[tauri::command]
async fn voice_say(state: State<'_, AppState>, text: String, opts: VoiceOpts) -> Result<Value, String> {
    let (samples, res) = synth(&state, &text, &opts).await?;
    let seconds = state.player.say(&samples, player::SOURCE_RATE)?;
    Ok(json!({ "seconds": seconds, "voice": res.get("voice"), "note": res.get("note") }))
}

/// Make the announcement now but keep it for its cue (voice_play), so a scheduled one starts
/// on time instead of a second or two late while the voice service answers.
#[tauri::command]
async fn voice_prepare(state: State<'_, AppState>, text: String, opts: VoiceOpts) -> Result<Value, String> {
    let (samples, res) = synth(&state, &text, &opts).await?;
    let seconds = samples.len() as f64 / 2.0 / player::SOURCE_RATE as f64;
    let id = state.clip_id.fetch_add(1, Ordering::Relaxed);
    let mut clips = state.clips.lock().unwrap();
    clips.push((id, samples));
    while clips.len() > MAX_CLIPS {
        clips.remove(0);
    }
    Ok(json!({ "id": id, "seconds": seconds, "voice": res.get("voice"), "note": res.get("note") }))
}

/// Play a prepared announcement. Each one plays once.
#[tauri::command]
fn voice_play(state: State<'_, AppState>, id: u64) -> Result<f64, String> {
    let samples = {
        let mut clips = state.clips.lock().unwrap();
        let k = clips.iter().position(|(i, _)| *i == id).ok_or("That announcement is no longer ready")?;
        clips.remove(k).1
    };
    state.player.say(&samples, player::SOURCE_RATE)
}

/// Decode a soundboard sound (engine) and keep it at the device rate, ready to fire at once.
async fn sound_ready(state: &AppState, id: &str) -> Result<player::Sound, String> {
    let rate = state.player.out_rate();
    if let Some(s) = state.sounds.lock().unwrap().get(id) {
        if s.rate == rate {
            return Ok(s.clone());
        }
    }
    let res = state.ai()?.call("sfx.decode", json!({ "id": id })).await?;
    let path = res.get("path").and_then(Value::as_str).ok_or("the engine made no audio")?;
    let src_rate = res.get("rate").and_then(Value::as_u64).unwrap_or(44_100) as u32;
    let bytes = std::fs::read(path).map_err(|e| e.to_string());
    let _ = std::fs::remove_file(path);
    let samples: Vec<f32> = bytes?
        .chunks_exact(4)
        .map(|b| f32::from_le_bytes([b[0], b[1], b[2], b[3]]))
        .collect();
    let buf = Arc::new(player::resample(&samples, src_rate, rate));
    let whole = (buf.len() / 2) as f64 / rate as f64;
    let end = res.get("end").and_then(Value::as_f64).unwrap_or(whole).clamp(0.0, whole);
    let sound = player::Sound { buf, rate, end };
    state.sounds.lock().unwrap().insert(id.to_string(), sound.clone());
    Ok(sound)
}

/// Load soundboard sounds ahead of time, so the first press of each pad is instant.
#[tauri::command]
async fn sfx_load(state: State<'_, AppState>, ids: Vec<String>) -> Result<usize, String> {
    let mut n = 0;
    for id in ids.iter().take(64) {
        if sound_ready(&state, id).await.is_ok() {
            n += 1;
        }
    }
    Ok(n)
}

/// Fire a soundboard sound `delay` seconds from now (the UI snaps it to the beat) at `gain`. With
/// `at` (Unix milliseconds) it is heard at that moment of the clock instead: its first sample, or
/// with `to_end` the point where it is over.
#[tauri::command]
async fn sfx_play(state: State<'_, AppState>, id: String, delay: f64, gain: f32, at: Option<f64>, to_end: Option<bool>) -> Result<f64, String> {
    let when = match at {
        Some(ms) => player::When::clock(ms, to_end == Some(true))?,
        None => player::When::In(delay),
    };
    let sound = sound_ready(&state, &id).await?;
    match state.player.sfx(&sound, when, gain) {
        Err(e) if e == "rate" => {
            state.sounds.lock().unwrap().remove(&id); // the device changed: decode again
            let sound = sound_ready(&state, &id).await?;
            state.player.sfx(&sound, when, gain)
        }
        r => r,
    }
}

/// Open MyDJ's sounds folder in Explorer, to add or remove soundboard sounds. Only that folder:
/// the path is fixed here, never taken from the UI.
#[tauri::command]
fn sfx_folder() -> Result<(), String> {
    let base = std::env::var("LOCALAPPDATA").map_err(|_| "no local app data folder".to_string())?;
    let dir = std::path::Path::new(&base).join("MyDJ").join("sounds");
    std::fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    platform::show_folder(&dir)
}

/// Forget a prepared announcement that will not play (its cue was skipped or it was cancelled).
#[tauri::command]
fn voice_drop(state: State<'_, AppState>, id: u64) {
    state.clips.lock().unwrap().retain(|(i, _)| *i != id);
}

/// How loud the music stays under an announcement (0..1).
#[tauri::command]
fn voice_duck(state: State<'_, AppState>, level: f32) {
    state.player.set_duck(level);
}

#[tauri::command]
fn audio_devices() -> Vec<OutputDevice> {
    player::list_devices()
}

/// Show the engine's log files in Explorer, for a problem report.
#[tauri::command]
fn open_logs() -> Result<(), String> {
    let dir = sidecar::log_dir();
    std::fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    platform::show_folder(&dir)
}

/// Where the first-launch engine setup is, if it is running or has run in this session.
#[tauri::command]
fn engine_setup() -> Option<Value> {
    setup::status()
}

/// Start a failed engine setup (or paused downloads) again, without restarting the app.
#[tauri::command]
fn engine_setup_retry(app: tauri::AppHandle, state: State<'_, AppState>) -> bool {
    if setup::paused() {
        setup::background(app);
        return true;
    }
    if !setup::can_retry() || state.ai.lock().unwrap().is_some() {
        return false;
    }
    let player = state.player.clone();
    std::thread::Builder::new()
        .name("engine-start".into())
        .spawn(move || start_engine(app, player, 0))
        .is_ok()
}

#[tauri::command]
fn audio_device(state: State<'_, AppState>, id: Option<String>) {
    state.player.open(id);
}

fn start_engine(handle: tauri::AppHandle, player: Arc<Player>, attempt: u32) {
    let ev_handle = handle.clone();
    let ev_player = player.clone();
    let re_handle = handle.clone();
    let re_player = player.clone();
    let root = match setup::ensure(&handle) {
        Ok(r) => r,
        Err(e) => {
            let _ = handle.emit("ai://event", json!({ "name": "engine_error", "data": { "message": e } }));
            return;
        }
    };
    let started = std::time::Instant::now();
    let src = setup::src_dir(&handle, &root);
    match Sidecar::spawn(root, src, move |name, data| {
        if name == "chunk" {
            if let (Some(path), Some(generation)) = (
                data.get("path").and_then(Value::as_str),
                data.get("gen").and_then(Value::as_u64),
            ) {
                ev_player.push(Chunk {
                    path: path.into(),
                    generation,
                });
            }
            return;
        }
        let _ = ev_handle.emit("ai://event", json!({ "name": name, "data": data }));
        if name == "engine_exit" {
            // Closing the window shuts the engine down on purpose: no restart then.
            if re_handle.state::<AppState>().closing.load(Ordering::SeqCst) {
                return;
            }
            // A crash right after a crash means something is broken for good: stop after a few.
            let next = if started.elapsed() > Duration::from_secs(60) { 0 } else { attempt + 1 };
            if next >= 5 {
                return;
            }
            let h = re_handle.clone();
            let p = re_player.clone();
            std::thread::spawn(move || {
                std::thread::sleep(Duration::from_millis(800 * (next as u64 + 1)));
                start_engine(h, p, next);
            });
        }
    }) {
        Ok(sc) => {
            *handle.state::<AppState>().ai.lock().unwrap() = Some(sc);
            setup::background(handle);
        }
        Err(e) => {
            let _ = handle.emit(
                "ai://event",
                json!({ "name": "engine_error", "data": { "message": e } }),
            );
        }
    }
}

/// The automatic update: run the installer the engine fetched and checked (update.fetch), then
/// quit so it can replace the app. Only an installer in MyDJ's own update folder, named like a
/// MyDJ release, is ever run. `/P /UPDATE /R`: a small progress window, keep the user's data,
/// and open MyDJ again afterwards.
#[tauri::command]
fn update_install(app: tauri::AppHandle, state: State<'_, AppState>, path: String) -> Result<(), String> {
    let dir = std::env::var_os("LOCALAPPDATA")
        .map(std::path::PathBuf::from)
        .ok_or("LOCALAPPDATA is not set")?
        .join("MyDJ")
        .join("update");
    let file = std::fs::canonicalize(&path).map_err(|e| format!("update not found: {e}"))?;
    let dir = std::fs::canonicalize(&dir).map_err(|e| format!("update folder missing: {e}"))?;
    let name = file.file_name().and_then(|n| n.to_str()).unwrap_or("");
    let version = name
        .strip_prefix("MyDJ_")
        .and_then(|n| n.strip_suffix("_x64-setup.exe"))
        .unwrap_or("");
    let looks_right = !version.is_empty()
        && version.split('.').count() == 3
        && version.split('.').all(|p| !p.is_empty() && p.chars().all(|c| c.is_ascii_digit()));
    if file.parent() != Some(dir.as_path()) || !looks_right {
        return Err("That is not a MyDJ update".into());
    }
    std::process::Command::new(&file)
        .args(["/P", "/UPDATE", "/R"])
        .spawn()
        .map_err(|e| format!("could not start the update: {e}"))?;
    state.closing.store(true, Ordering::SeqCst);
    setup::stop();
    if let Ok(ai) = state.ai() {
        ai.shutdown();
    }
    app.exit(0);
    Ok(())
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    platform::init();
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
        .register_uri_scheme_protocol("mydj-addon", |ctx, req| {
            let id = req.uri().path().trim_matches('/').to_string();
            addon_programs::page_reply(ctx.app_handle().state::<AddonsState>().page(&id))
        })
        .setup(|app| {
            let handle = app.handle().clone();
            let err_handle = handle.clone();
            let player = Arc::new(Player::new(move |msg| {
                let _ = err_handle.emit("player://error", msg);
            }));
            let emit_handle = handle.clone();
            app.manage::<AddonsState>(addons::Addons::new(
                Box::new(move |name, data| emit_handle.emit(name, data).is_ok()),
                addons::root(),
                addons::PORT,
            ));
            app.manage(AppState {
                ai: Mutex::new(None),
                player: player.clone(),
                closing: std::sync::atomic::AtomicBool::new(false),
                clips: Mutex::new(Vec::new()),
                clip_id: std::sync::atomic::AtomicU64::new(1),
                sounds: Mutex::new(std::collections::HashMap::new()),
            });
            let ph = handle.clone();
            let dispatch: remote::Dispatch = Arc::new(move |cmd, args| {
                let h = ph.clone();
                Box::pin(phone_call(h, cmd, args))
            });
            app.manage::<RemoteState>(remote::Remote::new(handle.clone(), player.shared.clone(), dispatch));

            // Start the AI engine; route its audio chunks to the player, the rest to the UI. If it
            // stops (a crash, a killed process), it is started again on its own.
            // On a new PC the first start sets the engine up (a large download), so off the main thread.
            let (eh, ep) = (handle.clone(), player.clone());
            std::thread::Builder::new()
                .name("engine-start".into())
                .spawn(move || start_engine(eh, ep, 0))?;

            // Play-head clock: 30 Hz to the UI (hands and waveforms), 2 Hz to the engine (render-ahead).
            let clock = handle.clone();
            std::thread::Builder::new()
                .name("clock".into())
                .spawn(move || {
                    let mut tick: u64 = 0;
                    loop {
                        std::thread::sleep(Duration::from_millis(33));
                        tick += 1;
                        let st = clock.state::<AppState>();
                        let sh = &st.player.shared;
                        if sh.paused.load(Ordering::Relaxed) {
                            continue;
                        }
                        let t = sh.position();
                        if sh.remix.load(Ordering::SeqCst) {
                            // A remix is not the set: the decks and the engine keep their place.
                            let _ = clock.emit("remix://position", t);
                            continue;
                        }
                        let _ = clock.emit(
                            "player://position",
                            json!({
                                "t": t, "underruns": sh.underruns.load(Ordering::Relaxed),
                                "speed": f32::from_bits(sh.effective_speed.load(Ordering::Relaxed)),
                                "targetSpeed": f32::from_bits(sh.fx.speed.load(Ordering::Relaxed)),
                            }),
                        );
                        if tick % 15 == 0 {
                            if let Ok(ai) = st.ai() {
                                ai.notify("player.position", json!({ "t": t }));
                            }
                        }
                    }
                })?;
            Ok(())
        })
        .on_window_event(|window, event| {
            // Only the main window closing ends the app. The visuals window can come and go; and
            // closing the main one takes it along, so no window is left running on its own.
            if let tauri::WindowEvent::Destroyed = event {
                if window.label() != "main" {
                    return;
                }
                if let Some(v) = window.app_handle().get_webview_window("visualizer") {
                    let _ = v.destroy();
                }
                window.state::<AppState>().closing.store(true, Ordering::SeqCst);
                window.state::<AddonsState>().stop_programs();
                setup::stop();
                if let Ok(ai) = window.state::<AppState>().ai() {
                    ai.shutdown();
                }
            }
        })
        .invoke_handler(tauri::generate_handler![
            ai_call,
            engine_setup,
            engine_setup_retry,
            open_logs,
            play_from,
            remix_play,
            stop,
            pause,
            set_volume,
            eq_set,
            fx_set,
            audio_devices,
            audio_device,
            player_state,
            player_bands,
            open_visualizer,
            tts_key_set,
            tts_key_has,
            tts_key_clear,
            addons_state,
            addon_enable,
            addon_key,
            addons_network,
            addon_reply,
            addon_page_send,
            voice_say,
            voice_prepare,
            voice_play,
            voice_drop,
            sfx_load,
            sfx_folder,
            sfx_play,
            voice_duck,
            update_install,
            remote_state,
            remote_enable,
            remote_new_key,
            remote_settings_push,
            remote_pc_speakers,
            remote_pair_code,
            remote_link
        ])
        .run(tauri::generate_context!())
        .expect("error while running MyDJ");
}
