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

use serde_json::{Value, json};
use tauri::{AppHandle, Emitter, Manager};

/// The latest setup status, for a window that opens after setup has started.
static STATUS: Mutex<Option<Value>> = Mutex::new(None);

pub fn status() -> Option<Value> {
    STATUS.lock().unwrap().clone()
}

fn report(handle: &AppHandle, data: Value) {
    *STATUS.lock().unwrap() = Some(data.clone());
    let _ = handle.emit("ai://event", json!({ "name": "setup", "data": data }));
}

fn copy_dir(from: &Path, to: &Path) -> std::io::Result<()> {
    fs::create_dir_all(to)?;
    for entry in fs::read_dir(from)? {
        let entry = entry?;
        let dest = to.join(entry.file_name());
        if entry.file_type()?.is_dir() {
            if entry.file_name() != "__pycache__" {
                copy_dir(&entry.path(), &dest)?;
            }
        } else {
            fs::copy(entry.path(), dest)?;
        }
    }
    Ok(())
}

/// The engine's folder, set up first if this version has not been set up yet.
pub fn ensure(handle: &AppHandle) -> Result<PathBuf, String> {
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
    let python = root.join(".venv").join("Scripts").join("python.exe");
    if python.is_file() && fs::read_to_string(&stamp).ok().as_deref() == Some(want.as_str()) {
        return Ok(root);
    }

    report(handle, json!({ "stage": "copy", "line": "Unpacking the engine" }));
    let _ = fs::remove_file(&stamp);
    let _ = fs::remove_dir_all(root.join("src"));
    copy_dir(&res.join("src"), &root.join("src"))
        .map_err(|e| format!("Could not unpack the engine: {e}"))?;
    for f in ["pyproject.toml", "uv.lock", ".python-version"] {
        fs::copy(res.join(f), root.join(f)).map_err(|e| format!("Could not unpack {f}: {e}"))?;
    }

    report(
        handle,
        json!({ "stage": "sync", "line": "Downloading Python and the AI models' libraries" }),
    );
    let cache = base.join("uv-cache");
    let mut cmd = Command::new(res.join("uv.exe"));
    cmd.args(["sync", "--frozen", "--no-dev", "--color", "never"])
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
    // The downloaded packages are installed now; their cache is a second copy (about 2 GB).
    let _ = fs::remove_dir_all(&cache);
    fs::write(&stamp, &want).map_err(|e| format!("Could not finish the setup: {e}"))?;
    report(handle, json!({ "stage": "done", "line": "The engine is set up" }));
    Ok(root)
}
