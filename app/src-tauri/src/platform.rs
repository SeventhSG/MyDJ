//! What differs between Windows and macOS.

use std::path::{Path, PathBuf};
use std::process::Command;

/// On a Mac, MyDJ keeps its data in ~/Library/Application Support/MyDJ. The app and the engine
/// both find their folder through LOCALAPPDATA, so it is set once, before any thread starts.
pub fn init() {
    #[cfg(target_os = "macos")]
    if std::env::var_os("LOCALAPPDATA").is_none() {
        if let Some(home) = std::env::var_os("HOME") {
            // SAFETY: called first thing in run(), while this is the only thread.
            unsafe { std::env::set_var("LOCALAPPDATA", Path::new(&home).join("Library").join("Application Support")) };
        }
    }
}

/// The folder with Python and its tools inside the engine's private environment.
pub fn venv_bin(root: &Path) -> PathBuf {
    root.join(".venv").join(if cfg!(windows) { "Scripts" } else { "bin" })
}

pub fn venv_python(root: &Path) -> PathBuf {
    venv_bin(root).join(if cfg!(windows) { "python.exe" } else { "python" })
}

/// Show a folder in Explorer or Finder.
pub fn show_folder(dir: &Path) -> Result<(), String> {
    Command::new(if cfg!(windows) { "explorer.exe" } else { "open" })
        .arg(dir)
        .spawn()
        .map(|_| ())
        .map_err(|e| format!("Could not open the folder: {e}"))
}
