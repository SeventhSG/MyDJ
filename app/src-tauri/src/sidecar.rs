//! The AI sidecar: the Python engine (`mydj.serve`) as a child process speaking JSON lines.
//!
//! Requests carry an id and resolve a waiting oneshot. Unsolicited events are routed: audio
//! chunks go straight to the player, everything else is emitted to the UI as `ai://event`.

use std::collections::HashMap;
use std::io::{BufRead, BufReader, Write};
use std::path::PathBuf;
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex};
use std::thread;

use serde_json::{Value, json};
use tokio::sync::oneshot;

type Pending = Arc<Mutex<HashMap<u64, oneshot::Sender<Result<Value, String>>>>>;

pub struct Sidecar {
    stdin: Mutex<ChildStdin>,
    child: Mutex<Child>,
    next_id: AtomicU64,
    pending: Pending,
}

/// %LOCALAPPDATA%\MyDJ\logs: the engine's error output, this run and the one before.
pub fn log_dir() -> PathBuf {
    let base = std::env::var("LOCALAPPDATA").map(PathBuf::from).unwrap_or_else(|_| std::env::temp_dir());
    base.join("MyDJ").join("logs")
}

/// Where this run's engine errors go. The previous run's log is kept as engine.prev.log.
fn engine_log() -> Stdio {
    let dir = log_dir();
    let _ = std::fs::create_dir_all(&dir);
    let cur = dir.join("engine.log");
    let _ = std::fs::rename(&cur, dir.join("engine.prev.log"));
    std::fs::File::create(&cur).map(Stdio::from).unwrap_or_else(|_| Stdio::null())
}

impl Sidecar {
    /// Start the engine in `root` (see `setup::ensure`), which holds `.venv/`; its code is in `src`.
    pub fn spawn(
        root: PathBuf,
        src: PathBuf,
        on_event: impl Fn(String, Value) + Send + 'static,
    ) -> Result<Arc<Self>, String> {
        let python = crate::platform::venv_python(&root);
        if !python.is_file() {
            return Err(format!("The AI engine was not found at {}", root.display()));
        }
        let mut cmd = Command::new(&python);
        cmd.args(["-m", "mydj.serve"])
            .current_dir(&root)
            .env("PYTHONPATH", &src)
            .env("PYTHONIOENCODING", "utf-8")
            // A Mac app is signed as a whole: Python must not write its caches inside it.
            .envs(cfg!(target_os = "macos").then(|| ("PYTHONPYCACHEPREFIX", root.join("pycache"))))
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(engine_log());
        // The installer carries the YT7th download engine beside MyDJ's own code; it runs on
        // the same private Python (yt-dlp and Deno are in the lock), with Deno on PATH.
        let yt = src.parent().map(|e| e.join("YT7th")).filter(|d| d.join("main.py").is_file());
        if let (Some(yt), None) = (yt, std::env::var_os("MYDJ_YT7TH_DIR")) {
            let scripts = crate::platform::venv_bin(&root);
            let path = std::env::var_os("PATH").unwrap_or_default();
            let mut paths = vec![scripts];
            paths.extend(std::env::split_paths(&path));
            if let Ok(joined) = std::env::join_paths(paths) {
                cmd.env("PATH", joined);
            }
            let plain = |p: &std::path::Path| p.display().to_string().trim_start_matches(r"\\?\").to_string();
            // Off Windows the command is split like a shell does, and "Application Support" has a space.
            let q = if cfg!(windows) { "" } else { "'" };
            cmd.env("YT7TH_ENGINE_CMD", format!("{q}{}{q} {q}{}{q} --serve", plain(&python), plain(&yt.join("main.py"))));
            cmd.env("MYDJ_YT7TH_DIR", yt);
        }
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            const CREATE_NO_WINDOW: u32 = 0x0800_0000;
            cmd.creation_flags(CREATE_NO_WINDOW);
        }
        let mut child = cmd
            .spawn()
            .map_err(|e| format!("Could not start the AI engine: {e}"))?;
        let stdin = child.stdin.take().ok_or("no stdin")?;
        let stdout = child.stdout.take().ok_or("no stdout")?;
        let pending: Pending = Arc::new(Mutex::new(HashMap::new()));
        let sc = Arc::new(Sidecar {
            stdin: Mutex::new(stdin),
            child: Mutex::new(child),
            next_id: AtomicU64::new(1),
            pending: pending.clone(),
        });

        thread::Builder::new()
            .name("sidecar-reader".into())
            .spawn(move || {
                for line in BufReader::new(stdout).lines() {
                    let Ok(line) = line else { break };
                    let Ok(msg) = serde_json::from_str::<Value>(&line) else {
                        continue;
                    };
                    if let Some(id) = msg.get("id").and_then(Value::as_u64) {
                        if let Some(tx) = pending.lock().unwrap().remove(&id) {
                            let res = if msg.get("ok").and_then(Value::as_bool) == Some(true) {
                                Ok(msg.get("result").cloned().unwrap_or(Value::Null))
                            } else {
                                Err(msg
                                    .get("error")
                                    .and_then(Value::as_str)
                                    .unwrap_or("engine error")
                                    .to_string())
                            };
                            let _ = tx.send(res);
                        }
                    } else if let Some(name) = msg.get("event").and_then(Value::as_str) {
                        on_event(
                            name.to_string(),
                            msg.get("data").cloned().unwrap_or(Value::Null),
                        );
                    }
                }
                // The engine exited: fail everything still waiting.
                for (_, tx) in pending.lock().unwrap().drain() {
                    let _ = tx.send(Err("The AI engine stopped".into()));
                }
                on_event("engine_exit".into(), Value::Null);
            })
            .map_err(|e| e.to_string())?;
        Ok(sc)
    }

    fn write(&self, msg: &Value) -> Result<(), String> {
        let mut w = self.stdin.lock().unwrap();
        writeln!(w, "{msg}")
            .and_then(|_| w.flush())
            .map_err(|e| format!("The AI engine is not responding: {e}"))
    }

    pub async fn call(&self, cmd: &str, args: Value) -> Result<Value, String> {
        let id = self.next_id.fetch_add(1, Ordering::Relaxed);
        let (tx, rx) = oneshot::channel();
        self.pending.lock().unwrap().insert(id, tx);
        if let Err(e) = self.write(&json!({"id": id, "cmd": cmd, "args": args})) {
            self.pending.lock().unwrap().remove(&id);
            return Err(e);
        }
        rx.await.map_err(|_| "The AI engine stopped".to_string())?
    }

    /// Fire and forget (position reports).
    pub fn notify(&self, cmd: &str, args: Value) {
        let _ = self.write(&json!({"id": null, "cmd": cmd, "args": args}));
    }

    pub fn shutdown(&self) {
        let _ = self.write(&json!({"cmd": "quit"}));
        let mut child = self.child.lock().unwrap();
        for _ in 0..20 {
            if let Ok(Some(_)) = child.try_wait() {
                return;
            }
            thread::sleep(std::time::Duration::from_millis(50));
        }
        // The venv's python.exe is a launcher that runs the real interpreter as its child, and
        // the engine has a GPU helper of its own: kill the whole tree, not only the launcher.
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            const CREATE_NO_WINDOW: u32 = 0x0800_0000;
            let _ = Command::new("taskkill")
                .args(["/T", "/F", "/PID", &child.id().to_string()])
                .creation_flags(CREATE_NO_WINDOW)
                .status();
        }
        let _ = child.kill();
    }
}
