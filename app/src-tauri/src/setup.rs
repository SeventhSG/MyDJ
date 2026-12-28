//! First-launch setup of the AI engine on a PC that has never run MyDJ.
//!
//! The installer carries the engine's Python source, its lockfile and `uv.exe`, and downloads
//! nothing. On first start (and after an update) `uv sync` fetches Python 3.12 and the locked
//! packages into a private virtual environment in %LOCALAPPDATA%\MyDJ\engine, and the engine
//! starts. The AI models then download in the background (`background`), so the app can be used
//! as soon as possible. A PC with an NVIDIA card then also gets NVIDIA's libraries, so that lyrics
//! are transcribed on the card. Nothing is installed system-wide. Later starts find the stamp file
//! and skip the sync.
//!
//! Development builds run the engine from the checkout instead; MYDJ_ENGINE_DIR overrides both.

use std::fs;
use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Mutex, OnceLock};
use std::time::Duration;

use serde_json::{Value, json};
use tauri::{AppHandle, Emitter, Manager};

/// The latest setup status, for a window that opens after setup has started.
static STATUS: Mutex<Option<Value>> = Mutex::new(None);

/// Set while a setup runs, so a retry never starts a second one beside it.
static RUNNING: AtomicBool = AtomicBool::new(false);

/// The same for the background downloads.
static FETCHING: AtomicBool = AtomicBool::new(false);
static CLOSING: AtomicBool = AtomicBool::new(false);
/// Where the AI models go, once an installed app has looked for its engine.
static MODELS: OnceLock<PathBuf> = OnceLock::new();
/// The uv or Python process downloading right now, stopped when the app closes.
static CHILD: Mutex<Option<u32>> = Mutex::new(None);

pub fn status() -> Option<Value> {
    STATUS.lock().unwrap_or_else(|e| e.into_inner()).clone()
}

fn stage() -> Option<String> {
    status().and_then(|s| s.get("stage").and_then(Value::as_str).map(String::from))
}

/// True if the last setup failed and none is running: the UI may start it again.
pub fn can_retry() -> bool {
    !RUNNING.load(Ordering::SeqCst) && stage().as_deref() == Some("failed")
}

/// True if the background downloads gave up: the UI may start them again.
pub fn paused() -> bool {
    !FETCHING.load(Ordering::SeqCst) && stage().as_deref() == Some("paused")
}

/// True while the beat and stem models are not there yet, so songs cannot be analysed or mixed.
/// mydj.onnxrt writes each model's graph last: the file means the model is complete.
pub fn models_missing() -> bool {
    MODELS.get().is_some_and(|d| !(d.join("beat.onnx").is_file() && d.join("htdemucs.onnx").is_file()))
}

fn report(handle: &AppHandle, data: Value) {
    *STATUS.lock().unwrap_or_else(|e| e.into_inner()) = Some(data.clone());
    let _ = handle.emit("ai://event", json!({ "name": "setup", "data": data }));
}

/// Copy one file, trying again for a few seconds while another program (a virus scanner, an
/// engine left running by the old version) still holds the target open.
fn copy_file(from: &Path, to: &Path) -> std::io::Result<()> {
    let same = || match (fs::read(from), fs::read(to)) {
        (Ok(a), Ok(b)) => a == b,
        _ => false,
    };
    // A file that is already right needs no write, so a reader holding it open is harmless.
    if same() {
        return Ok(());
    }
    let mut last = None;
    for i in 0..12u64 {
        match fs::copy(from, to) {
            Ok(_) => return Ok(()),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Err(e),
            Err(e) => last = Some(e),
        }
        if same() {
            return Ok(());
        }
        std::thread::sleep(Duration::from_millis(250 * (i + 1)));
    }
    Err(last.unwrap_or_else(|| std::io::Error::other("copy failed")))
}

/// Hold the setup lock in `base` so two MyDJ windows (a double click, or the installer's
/// "launch" plus a manual start) never unpack over each other. Waits for the other one.
fn setup_lock(handle: &AppHandle, base: &Path) -> Result<fs::File, String> {
    fs::create_dir_all(base).map_err(|e| format!("Could not create the app data folder: {e}"))?;
    let path = base.join("setup.lock");
    let mut told = false;
    loop {
        let mut opts = fs::OpenOptions::new();
        opts.create(true).write(true).truncate(false);
        #[cfg(windows)]
        {
            use std::os::windows::fs::OpenOptionsExt;
            opts.share_mode(0);
        }
        match opts.open(&path) {
            Ok(f) => {
                #[cfg(unix)]
                f.lock().map_err(|e| format!("Could not start the engine setup: {e}"))?;
                return Ok(f);
            }
            Err(e) if e.raw_os_error() == Some(32) || e.raw_os_error() == Some(33) => {
                if !told {
                    report(
                        handle,
                        json!({ "stage": "copy", "line": "Another MyDJ window is setting up, waiting for it" }),
                    );
                    told = true;
                }
                std::thread::sleep(Duration::from_secs(2));
            }
            Err(e) => return Err(format!("Could not start the engine setup: {e}")),
        }
    }
}

/// Where the engine's Python code is: the installed copy in a release build, the checkout's
/// `src` otherwise.
pub fn src_dir(handle: &AppHandle, root: &Path) -> PathBuf {
    if std::env::var("MYDJ_ENGINE_DIR").is_err() && !cfg!(debug_assertions) {
        if let Ok(res) = handle.path().resource_dir() {
            return res.join("engine").join("src");
        }
    }
    root.join("src")
}

/// The engine's folder, set up first if this version has not been set up yet. Any failure is
/// reported as the "failed" stage, so the setup screen never waits on a step that has stopped
/// (a failed unpack used to leave it on "Unpacking the engine" for good).
pub fn ensure(handle: &AppHandle) -> Result<PathBuf, String> {
    if RUNNING.swap(true, Ordering::SeqCst) {
        return Err("The engine setup is already running".into());
    }
    let out = ensure_inner(handle);
    if let Err(msg) = &out {
        let shown = stage();
        if shown.is_some() && shown.as_deref() != Some("failed") {
            report(handle, json!({ "stage": "failed", "line": msg }));
        }
    }
    RUNNING.store(false, Ordering::SeqCst);
    out
}

fn ensure_inner(handle: &AppHandle) -> Result<PathBuf, String> {
    if let Ok(d) = std::env::var("MYDJ_ENGINE_DIR") {
        return Ok(PathBuf::from(d));
    }
    if cfg!(debug_assertions) {
        return Ok(PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("..").join(".."));
    }

    let res = handle
        .path()
        .resource_dir()
        .map_err(|e| format!("Could not find the app's files: {e}"))?
        .join("engine");
    let base = handle
        .path()
        .local_data_dir()
        .map_err(|e| format!("Could not find the local app data folder: {e}"))?
        .join("MyDJ");
    let root = base.join("engine");
    let _ = MODELS.set(base.join("models"));
    let stamp = root.join(".installed");
    let want = handle.package_info().version.to_string();
    let python = crate::platform::venv_python(&root);
    let ready = || python.is_file() && fs::read_to_string(&stamp).ok().as_deref() == Some(want.as_str());
    if ready() {
        return Ok(root);
    }

    let lock = setup_lock(handle, &base)?;
    // The other window may have finished the setup while this one waited.
    if ready() {
        return Ok(root);
    }

    report(handle, json!({ "stage": "copy", "line": "Unpacking the engine" }));
    let _ = fs::remove_file(&stamp);
    // The engine's code runs from where the installer put it (see `src_dir`); only the files
    // uv needs to build the private Python are copied here. Copying the code into AppData failed
    // on locked-down PCs, where a scanner removed or blocked the .py files.
    // The installer puts its files in %LOCALAPPDATA%\MyDJ, so `res` is usually `root` itself:
    // nothing here may delete what it is about to read (that emptied src/ in 0.6.1 and 0.6.2).
    fs::create_dir_all(&root).map_err(|e| format!("Could not create the engine folder: {e}"))?;
    if !res.join("src").join("mydj").join("serve.py").is_file() {
        return Err(
            "Some of MyDJ's files are missing from its install folder (a virus scanner may have removed them). Reinstall MyDJ, or allow it in the scanner."
                .into(),
        );
    }
    let same_dir = fs::canonicalize(&res).ok().is_some_and(|r| fs::canonicalize(&root).ok() == Some(r));
    for f in ["pyproject.toml", "uv.lock", ".python-version"] {
        if same_dir {
            break;
        }
        copy_file(&res.join(f), &root.join(f)).map_err(|e| format!("Could not unpack {f}: {e}"))?;
    }

    report(handle, json!({ "stage": "sync", "line": "Downloading Python and the engine's libraries" }));
    // An exact sync: an update from a MyDJ that ran on PyTorch removes it (gigabytes of it), and
    // the plain onnxruntime that shares its folder with the DirectML one.
    let extra: &[&str] = if has_package(&root, NVIDIA_PACKAGE) { &["--extra", "nvidia"] } else { &[] };
    if let Err(e) = sync(handle, &res, &base, &root, extra, "sync") {
        let msg = format!("The engine setup did not finish. Check the internet connection and try again. {e}");
        report(handle, json!({ "stage": "failed", "line": msg }));
        return Err(msg);
    }
    if !python.is_file() {
        return Err("The engine setup did not finish: Python is missing.".into());
    }
    fs::write(&stamp, &want).map_err(|e| format!("Could not finish the setup: {e}"))?;
    drop(lock);
    report(handle, json!({ "stage": "done", "line": "The engine is set up" }));
    Ok(root)
}

/// A uv command with MyDJ's private Python and cache. uv retries a broken download itself and
/// picks it up where it stopped; a slow line needs the longer timeout.
fn uv(res: &Path, base: &Path, root: &Path) -> Command {
    let mut cmd = Command::new(res.join(if cfg!(windows) { "uv.exe" } else { "uv" }));
    cmd.current_dir(root)
        .env("UV_PYTHON_INSTALL_DIR", base.join("python"))
        .env("UV_PYTHON_PREFERENCE", "only-managed")
        .env("UV_CACHE_DIR", base.join("uv-cache"))
        .env("UV_LINK_MODE", "copy")
        .env("UV_HTTP_TIMEOUT", "120")
        .env("UV_HTTP_RETRIES", "8")
        .env_remove("VIRTUAL_ENV")
        .stdout(Stdio::null())
        .stderr(Stdio::piped());
    cmd
}

/// The engine runs from src/ on PYTHONPATH, so only its libraries are installed: building
/// MyDJ itself as a package failed on some PCs ("Expected a Python module").
fn sync(handle: &AppHandle, res: &Path, base: &Path, root: &Path, extra: &[&str], stage: &str) -> Result<(), String> {
    let mut cmd = uv(res, base, root);
    cmd.args(["sync", "--frozen", "--no-dev", "--no-install-project", "--color", "never"])
        .args(extra);
    run(handle, cmd, stage)
}

fn hidden(cmd: &mut Command) {
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        const BELOW_NORMAL_PRIORITY_CLASS: u32 = 0x0000_4000;
        cmd.creation_flags(CREATE_NO_WINDOW | BELOW_NORMAL_PRIORITY_CLASS);
    }
    #[cfg(not(windows))]
    let _ = cmd;
}

/// Run a download to its end, showing each line it prints (the piped one of stdout and stderr).
/// The error is its last few lines.
fn run(handle: &AppHandle, mut cmd: Command, stage: &str) -> Result<(), String> {
    hidden(&mut cmd);
    if CLOSING.load(Ordering::SeqCst) {
        return Err("MyDJ is closing".into());
    }
    let mut child = cmd
        .stdin(Stdio::null())
        .spawn()
        .map_err(|e| format!("Could not start the engine setup: {e}"))?;
    *CHILD.lock().unwrap_or_else(|e| e.into_inner()) = Some(child.id());
    let out: Option<Box<dyn std::io::Read>> = match (child.stdout.take(), child.stderr.take()) {
        (Some(o), _) => Some(Box::new(o)),
        (_, Some(e)) => Some(Box::new(e)),
        _ => None,
    };
    let mut tail: Vec<String> = Vec::new();
    if let Some(out) = out {
        for line in BufReader::new(out).lines().map_while(Result::ok) {
            let line = line.trim().to_string();
            if line.is_empty() {
                continue;
            }
            report(handle, json!({ "stage": stage, "line": line }));
            tail.push(line);
            if tail.len() > 6 {
                tail.remove(0);
            }
        }
    }
    let ok = child.wait().map(|s| s.success()).unwrap_or(false);
    *CHILD.lock().unwrap_or_else(|e| e.into_inner()) = None;
    if ok { Ok(()) } else { Err(tail.join(" | ")) }
}

/// The app is closing (or updating): stop a download, so nothing keeps writing or holds uv.exe.
pub fn stop() {
    CLOSING.store(true, Ordering::SeqCst);
    let Some(pid) = CHILD.lock().unwrap_or_else(|e| e.into_inner()).take() else { return };
    let mut cmd = Command::new(if cfg!(windows) { "taskkill" } else { "kill" });
    if cfg!(windows) {
        cmd.args(["/T", "/F", "/PID"]);
    }
    cmd.arg(pid.to_string());
    hidden(&mut cmd);
    let _ = cmd.status();
}

fn has_nvidia() -> bool {
    static FOUND: OnceLock<bool> = OnceLock::new();
    *FOUND.get_or_init(|| {
        let mut cmd = Command::new("nvidia-smi");
        cmd.arg("-L").stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null());
        hidden(&mut cmd);
        cfg!(windows) && cmd.status().is_ok_and(|s| s.success())
    })
}

fn site_packages(root: &Path) -> PathBuf {
    let venv = root.join(".venv");
    if cfg!(windows) { venv.join("Lib").join("site-packages") } else { venv.join("lib").join("python3.12").join("site-packages") }
}

/// The package that says the "nvidia" extra is installed.
const NVIDIA_PACKAGE: &str = "nvidia_cublas_cu12-";

fn has_package(root: &Path, prefix: &str) -> bool {
    fs::read_dir(site_packages(root))
        .is_ok_and(|d| d.flatten().any(|e| e.file_name().to_string_lossy().starts_with(prefix)))
}

/// A lock on `path` if no other MyDJ window holds it.
fn try_lock(path: &Path) -> Option<fs::File> {
    let mut opts = fs::OpenOptions::new();
    opts.create(true).write(true).truncate(false);
    #[cfg(windows)]
    {
        use std::os::windows::fs::OpenOptionsExt;
        opts.share_mode(0);
    }
    let file = opts.open(path).ok()?;
    #[cfg(unix)]
    file.try_lock().ok()?;
    Some(file)
}

/// Fetch what the engine started without: the AI models and, on an NVIDIA PC, the libraries for
/// transcribing on the card. Call once the engine runs. Each part that is already there is
/// skipped, so a later start carries on where this one stopped.
pub fn background(handle: AppHandle) {
    if std::env::var_os("MYDJ_ENGINE_DIR").is_some() || cfg!(debug_assertions) || FETCHING.swap(true, Ordering::SeqCst) {
        return;
    }
    let spawned = std::thread::Builder::new().name("engine-fetch".into()).spawn(move || {
        for attempt in 1.. {
            let Err(e) = fetch_rest(&handle) else { break };
            if CLOSING.load(Ordering::SeqCst) {
                break;
            }
            if attempt >= 3 {
                let line = format!("Check your internet connection and free disk space, then try again. {e}");
                report(&handle, json!({ "stage": "paused", "line": line }));
                break;
            }
            report(&handle, json!({ "stage": "waiting", "line": format!("Trying again in a minute. {e}") }));
            std::thread::sleep(Duration::from_secs(60));
        }
        FETCHING.store(false, Ordering::SeqCst);
    });
    if spawned.is_err() {
        FETCHING.store(false, Ordering::SeqCst);
    }
}

fn fetch_rest(handle: &AppHandle) -> Result<(), String> {
    let res = handle.path().resource_dir().map_err(|e| e.to_string())?.join("engine");
    let base = handle.path().local_data_dir().map_err(|e| e.to_string())?.join("MyDJ");
    let root = base.join("engine");
    let python = crate::platform::venv_python(&root);
    let Some(_lock) = try_lock(&base.join("fetch.lock")) else { return Ok(()) };
    let mut worked = false;

    let want = handle.package_info().version.to_string();
    let models = root.join(".models");
    if models_missing() || fs::read_to_string(&models).ok().as_deref() != Some(want.as_str()) {
        worked = true;
        report(handle, json!({ "stage": "models", "line": "Getting the AI models" }));
        let mut cmd = Command::new(&python);
        cmd.args(["-m", "mydj.prefetch"])
            .current_dir(&root)
            .env("PYTHONPATH", src_dir(handle, &root))
            .env("PYTHONIOENCODING", "utf-8")
            .env("HF_HUB_DOWNLOAD_TIMEOUT", "60")
            // As in sidecar.rs: a signed Mac app must not get caches written inside it.
            .envs(cfg!(target_os = "macos").then(|| ("PYTHONPYCACHEPREFIX", root.join("pycache"))))
            .stdout(Stdio::piped())
            .stderr(Stdio::null());
        run(handle, cmd, "models")?;
        fs::write(&models, &want).map_err(|e| e.to_string())?;
    }

    // About 630 MB from NVIDIA, only used by the lyrics model; the other models run without it.
    if has_nvidia() && !has_package(&root, NVIDIA_PACKAGE) {
        worked = true;
        report(handle, json!({ "stage": "gpu", "line": "Getting NVIDIA's libraries" }));
        // --inexact: the engine is running, so nothing may be removed under it.
        sync(handle, &res, &base, &root, &["--inexact", "--extra", "nvidia"], "gpu")?;
    }

    // The downloaded packages are installed now; their cache is a second copy.
    let _ = fs::remove_dir_all(base.join("uv-cache"));
    if worked {
        report(handle, json!({ "stage": "done", "line": "Everything is downloaded" }));
    }
    Ok(())
}
