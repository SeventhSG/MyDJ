//! First-launch setup of the AI engine on a PC that has never run MyDJ.
//!
//! The installer carries the engine's Python source, its lockfile and `uv.exe`. On first start
//! (and after an update) they are copied to %LOCALAPPDATA%\MyDJ\engine and `uv sync` fetches
//! Python 3.12 and the locked packages into a private virtual environment there. Nothing is
//! installed system-wide. Later starts find the stamp file and skip straight to the engine.
//!
//! Development builds run the engine from the checkout instead; MYDJ_ENGINE_DIR overrides both.

use std::fs;
use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::Mutex;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::Duration;

use serde_json::{Value, json};
use tauri::{AppHandle, Emitter, Manager};

/// The latest setup status, for a window that opens after setup has started.
static STATUS: Mutex<Option<Value>> = Mutex::new(None);

/// Set while a setup runs, so a retry never starts a second one beside it.
static RUNNING: AtomicBool = AtomicBool::new(false);

pub fn status() -> Option<Value> {
    STATUS.lock().unwrap_or_else(|e| e.into_inner()).clone()
}

/// True if the last setup failed and none is running: the UI may start it again.
pub fn can_retry() -> bool {
    !RUNNING.load(Ordering::SeqCst)
        && status().is_some_and(|s| s.get("stage").and_then(Value::as_str) == Some("failed"))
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
        let shown = status().and_then(|s| s.get("stage").and_then(Value::as_str).map(String::from));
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
    let stamp = root.join(".installed");
    let want = handle.package_info().version.to_string();
    let python = crate::platform::venv_python(&root);
    if python.is_file() && fs::read_to_string(&stamp).ok().as_deref() == Some(want.as_str()) {
        return Ok(root);
    }

    let _lock = setup_lock(handle, &base)?;
    // The other window may have finished the setup while this one waited.
    if python.is_file() && fs::read_to_string(&stamp).ok().as_deref() == Some(want.as_str()) {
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

    report(
        handle,
        json!({ "stage": "sync", "line": "Downloading Python and the AI models' libraries" }),
    );
    let cache = base.join("uv-cache");
    let mut cmd = Command::new(res.join(if cfg!(windows) { "uv.exe" } else { "uv" }));
    // The engine runs from src/ on PYTHONPATH, so only its libraries are installed: building
    // MyDJ itself as a package failed on some PCs ("Expected a Python module").
    cmd.args(["sync", "--frozen", "--no-dev", "--no-install-project", "--color", "never"])
        .current_dir(&root)
        .env("UV_PYTHON_INSTALL_DIR", base.join("python"))
        .env("UV_PYTHON_PREFERENCE", "only-managed")
        .env("UV_CACHE_DIR", &cache)
        .env("UV_LINK_MODE", "copy")
        .env_remove("VIRTUAL_ENV")
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::piped());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        cmd.creation_flags(CREATE_NO_WINDOW);
    }
    let mut child = cmd
        .spawn()
        .map_err(|e| format!("Could not start the engine setup: {e}"))?;
    let mut tail: Vec<String> = Vec::new();
    if let Some(err) = child.stderr.take() {
        for line in BufReader::new(err).lines().map_while(Result::ok) {
            let line = line.trim().to_string();
            if line.is_empty() {
                continue;
            }
            report(handle, json!({ "stage": "sync", "line": line }));
            tail.push(line);
            if tail.len() > 6 {
                tail.remove(0);
            }
        }
    }
    let ok = child.wait().map(|s| s.success()).unwrap_or(false);
    if !ok || !python.is_file() {
        let msg = format!(
            "The engine setup did not finish. Check the internet connection and start MyDJ again. {}",
            tail.join(" | ")
        );
        report(handle, json!({ "stage": "failed", "line": msg }));
        return Err(msg);
    }
    // The Windows installer fetches the models itself; on a Mac there is no installer to do it.
    // One that fails here is fetched when it is first needed.
    if !cfg!(windows) {
        prefetch(handle, &python, &res.join("src"), &root);
    }
    // The downloaded packages are installed now; their cache is a second copy (about 2 GB).
    let _ = fs::remove_dir_all(&cache);
    fs::write(&stamp, &want).map_err(|e| format!("Could not finish the setup: {e}"))?;
    report(handle, json!({ "stage": "done", "line": "The engine is set up" }));
    Ok(root)
}

fn prefetch(handle: &AppHandle, python: &Path, src: &Path, root: &Path) {
    let child = Command::new(python)
        .args(["-m", "mydj.prefetch"])
        .env("PYTHONPATH", src)
        .env("PYTHONIOENCODING", "utf-8")
        .env("PYTHONPYCACHEPREFIX", root.join("pycache"))
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn();
    let Ok(mut child) = child else { return };
    if let Some(out) = child.stdout.take() {
        for line in BufReader::new(out).lines().map_while(Result::ok) {
            report(handle, json!({ "stage": "sync", "line": line }));
        }
    }
    let _ = child.wait();
}
