mod addons;
mod fx;
mod player;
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
    "set.plan", "set.state",
    "set.request",
    "set.append",
    "set.focus",
    "move.rate",
    "set.saved",
    "deck.export", "deck.import",
    "update.fetch",
    "set.clear",
    "engine.reload",
    "fetch",
];

struct AppState {
    ai: Mutex<Option<Arc<Sidecar>>>,
    player: Arc<Player>,
    closing: std::sync::atomic::AtomicBool,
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
    // Jumping into the middle of the set comes in with a scratch unless the UI says otherwise.
    state.player.start(generation, t, scratch.unwrap_or(t > 0.5));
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
    speed: Option<f32>,
) {
    let fx = &state.player.shared.fx;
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
        fx.scratch_beat.store(v.clamp(0.0, 1.2).to_bits(), Ordering::Relaxed);
    }
}

/// Live band levels of the output (dB, 24 bands from 40 Hz to 16 kHz), for the spectrum display.
#[tauri::command]
fn player_bands(state: State<'_, AppState>) -> Vec<f32> {
    state.player.shared.spectrum.read()
}

#[tauri::command]
fn set_volume(state: State<'_, AppState>, volume: f32) {
    state.player.set_volume(volume);
}

/// Where playback is, so a reloaded UI can rejoin the set that is already running.
#[tauri::command]
fn player_state(state: State<'_, AppState>) -> Value {
    let sh = &state.player.shared;
    json!({ "playing": !sh.paused.load(Ordering::Relaxed), "t": sh.position() })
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
    addons.state()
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

/// Speak `text` over the deck with the voice chosen in Settings. Returns the seconds it speaks.
#[tauri::command]
async fn voice_say(
    state: State<'_, AppState>,
    text: String,
    provider: String,
    voice: String,
    endpoint: String,
    lang: String,
    voice_en: Option<String>,
    voice_bg: Option<String>,
) -> Result<Value, String> {
    let text: String = text.split_whitespace().collect::<Vec<_>>().join(" ").chars().take(400).collect();
    if text.is_empty() {
        return Err("Nothing to say".into());
    }
    // The key stays in Rust and the engine: the UI never sees it.
    let key = match provider.as_str() {
        "openai" | "custom" => tts_entry(&provider)?.get_password().unwrap_or_default(),
        _ => String::new(),
    };
    let ai = state.ai()?;
    let res = ai
        .call("voice.say", json!({ "text": text, "provider": provider, "voice": voice,
                                   "endpoint": endpoint, "lang": lang, "key": key,
                                   "voice_en": voice_en.unwrap_or_default(), "voice_bg": voice_bg.unwrap_or_default() }))
        .await?;
    let path = res.get("path").and_then(Value::as_str).ok_or("the engine made no audio")?;
    let bytes = std::fs::read(path).map_err(|e| e.to_string());
    let _ = std::fs::remove_file(path);
    let samples: Vec<f32> = bytes?
        .chunks_exact(4)
        .map(|b| f32::from_le_bytes([b[0], b[1], b[2], b[3]]))
        .collect();
    let seconds = state.player.say(&samples, player::SOURCE_RATE)?;
    Ok(json!({ "seconds": seconds, "voice": res.get("voice"), "note": res.get("note") }))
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
    std::process::Command::new("explorer.exe")
        .arg(&dir)
        .spawn()
        .map(|_| ())
        .map_err(|e| format!("Could not open the logs folder: {e}"))
}

/// Where the first-launch engine setup is, if it is running or has run in this session.
#[tauri::command]
fn engine_setup() -> Option<Value> {
    setup::status()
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
    match Sidecar::spawn(root, move |name, data| {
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
        Ok(sc) => *handle.state::<AppState>().ai.lock().unwrap() = Some(sc),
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
    if let Ok(ai) = state.ai() {
        ai.shutdown();
    }
    app.exit(0);
    Ok(())
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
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
            });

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
                        let _ = clock.emit(
                            "player://position",
                            json!({ "t": t, "underruns": sh.underruns.load(Ordering::Relaxed) }),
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
            if let tauri::WindowEvent::Destroyed = event {
                window.state::<AppState>().closing.store(true, Ordering::SeqCst);
                if let Ok(ai) = window.state::<AppState>().ai() {
                    ai.shutdown();
                }
            }
        })
        .invoke_handler(tauri::generate_handler![
            ai_call,
            engine_setup,
            open_logs,
            play_from,
            stop,
            pause,
            set_volume,
            fx_set,
            audio_devices,
            audio_device,
            player_state,
            player_bands,
            tts_key_set,
            tts_key_has,
            tts_key_clear,
            addons_state,
            addon_enable,
            addon_key,
            addons_network,
            addon_reply,
            voice_say,
            update_install
        ])
        .run(tauri::generate_context!())
        .expect("error while running MyDJ");
}
