//! The part of an addon that runs on this PC: a program in the addon's own folder, started with
//! MyDJ and stopped with it, and a page that MyDJ shows under Addons.
//!
//! The program and MyDJ talk in lines of JSON over the program's own input and output:
//!
//!   MyDJ to program   {"mydj": {"api": "http://127.0.0.1:47800", "key": "...", "version": "..."}}
//!                     {"page": <what the page sent>}
//!   program to MyDJ   {"page": <for the page>}      passed on as it is
//!                     {"badge": 3}                  the number on the Addons tab
//!
//! The end of its input means MyDJ is gone and the program has to stop. The page runs in a
//! sandboxed frame of its own: it can talk to its program through these lines and to nothing else.

use std::io::{BufRead, BufReader, Read, Write};
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Mutex, mpsc};
use std::time::{Duration, Instant};

use serde_json::{Value, json};

/// The longest line either side may send.
pub const MAX_LINE: usize = 1024 * 1024;
const QUEUE: usize = 64;
const GOODBYE: Duration = Duration::from_secs(3);

/// What the program says, already read as JSON. `None` when it stopped or started.
pub type Heard = Box<dyn Fn(Option<Value>) + Send + Sync>;

pub struct Program {
    pub file: PathBuf,
    pub badge: AtomicU64,
    up: AtomicBool,
    stop: AtomicBool,
    /// Lines waiting to be written. Gone while the program is not running.
    tx: Mutex<Option<mpsc::SyncSender<String>>>,
    child: Mutex<Option<Child>>,
}

/// One line of at most MAX_LINE bytes. None at the end, or when a line is longer than that.
fn line(r: &mut impl BufRead) -> Option<Vec<u8>> {
    let mut buf = Vec::new();
    let n = r.take(MAX_LINE as u64).read_until(b'\n', &mut buf).ok()?;
    (n > 0 && buf.ends_with(b"\n")).then_some(buf)
}

impl Program {
    /// Starts the program and keeps it running until `stop`. `hello` is its first line.
    pub fn start(file: PathBuf, hello: impl Fn() -> Value + Send + 'static, heard: Heard) -> Arc<Self> {
        let p = Arc::new(Program {
            file,
            badge: AtomicU64::new(0),
            up: AtomicBool::new(false),
            stop: AtomicBool::new(false),
            tx: Mutex::new(None),
            child: Mutex::new(None),
        });
        let me = p.clone();
        let _ = std::thread::Builder::new().name("addon program".into()).spawn(move || {
            let mut wait = 1;
            while !me.stop.load(Ordering::SeqCst) {
                let began = Instant::now();
                me.run(&hello, &heard);
                me.badge.store(0, Ordering::SeqCst);
                heard(None);
                // It stopped by itself: start it again, less and less often if it keeps failing.
                wait = if began.elapsed() > Duration::from_secs(60) { 1 } else { (wait * 2).min(60) };
                for _ in 0..wait * 10 {
                    if me.stop.load(Ordering::SeqCst) {
                        return;
                    }
                    std::thread::sleep(Duration::from_millis(100));
                }
            }
        });
        p
    }

    fn run(&self, hello: &impl Fn() -> Value, heard: &Heard) {
        let mut cmd = Command::new(&self.file);
        cmd.stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::null());
        if let Some(dir) = self.file.parent() {
            cmd.current_dir(dir);
        }
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            const CREATE_NO_WINDOW: u32 = 0x0800_0000;
            cmd.creation_flags(CREATE_NO_WINDOW);
        }
        let Ok(mut child) = cmd.spawn() else { return };
        let (Some(mut stdin), Some(stdout)) = (child.stdin.take(), child.stdout.take()) else { return };
        // A program that does not read may not hold MyDJ up: lines wait here, and overflow is dropped.
        let (tx, rx) = mpsc::sync_channel::<String>(QUEUE);
        let _ = std::thread::Builder::new().name("addon input".into()).spawn(move || {
            for l in rx {
                if stdin.write_all(l.as_bytes()).and_then(|()| stdin.write_all(b"\n")).and_then(|()| stdin.flush()).is_err() {
                    return;
                }
            }
        });
        let _ = tx.try_send(hello().to_string());
        *self.child.lock().unwrap() = Some(child);
        *self.tx.lock().unwrap() = Some(tx);
        if self.stop.load(Ordering::SeqCst) {
            self.tx.lock().unwrap().take(); // stopped while it was starting
        }
        self.up.store(true, Ordering::SeqCst);
        heard(None);
        let mut out = BufReader::new(stdout);
        while let Some(l) = line(&mut out) {
            if self.stop.load(Ordering::SeqCst) {
                continue;
            }
            let Ok(v) = serde_json::from_slice::<Value>(&l) else { continue };
            if let Some(n) = v["badge"].as_u64() {
                self.badge.store(n.min(999), Ordering::SeqCst);
            }
            heard(Some(v));
        }
        self.up.store(false, Ordering::SeqCst);
        self.tx.lock().unwrap().take();
        self.end(Instant::now() + GOODBYE);
    }

    /// Wait for the program to stop by itself, then make it.
    fn end(&self, until: Instant) {
        let Some(mut child) = self.child.lock().unwrap().take() else { return };
        while Instant::now() < until {
            if !matches!(child.try_wait(), Ok(None)) {
                return;
            }
            std::thread::sleep(Duration::from_millis(50));
        }
        let _ = child.kill();
        let _ = child.wait();
    }

    pub fn running(&self) -> bool {
        self.up.load(Ordering::SeqCst)
    }

    /// Never blocks. False when the program is not running or does not keep up.
    pub fn send(&self, v: &Value) -> bool {
        let text = v.to_string();
        text.len() < MAX_LINE && self.tx.lock().unwrap().as_ref().is_some_and(|tx| tx.try_send(text).is_ok())
    }

    /// Ends the program's input and returns at once. What does not leave by itself is killed.
    pub fn stop(self: &Arc<Self>) {
        self.stop.store(true, Ordering::SeqCst);
        self.tx.lock().unwrap().take();
        let me = self.clone();
        let _ = std::thread::Builder::new().name("addon goodbye".into()).spawn(move || me.end(Instant::now() + GOODBYE));
    }
}

/// The page of an addon, for the frame under Addons. It may run its own inline script and style
/// and nothing else: no network, no files, no windows, and no part of MyDJ.
const PAGE_POLICY: &str = "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; \
    font-src data:; base-uri 'none'; form-action 'none'; sandbox allow-scripts";

pub fn page_reply(page: Option<Vec<u8>>) -> tauri::http::Response<Vec<u8>> {
    let r = tauri::http::Response::builder()
        .header("Content-Security-Policy", PAGE_POLICY)
        .header("X-Content-Type-Options", "nosniff")
        .header("Referrer-Policy", "no-referrer")
        .header("Cache-Control", "no-store");
    match page {
        Some(body) => r.header("Content-Type", "text/html; charset=utf-8").body(body),
        None => r.status(404).header("Content-Type", "text/plain").body(b"This addon is off or has no page.".to_vec()),
    }
    .expect("fixed headers")
}

pub fn hello(port: u16, key: &str) -> Value {
    json!({ "mydj": { "api": format!("http://127.0.0.1:{port}"), "key": key, "version": env!("CARGO_PKG_VERSION") } })
}
