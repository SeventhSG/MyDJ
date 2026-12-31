//! Addons: helpers outside MyDJ, such as a voice assistant, that drive the deck over a small HTTP API.
//!
//! An addon is a folder in %LOCALAPPDATA%\MyDJ\addons\<id> with a manifest.json that names the
//! permissions it wants. Each addon gets its own secret key (addons\keys\<id>.key) and sends it
//! as `Authorization: Bearer <key>`. Nothing listens until the user turns an addon on.
//!
//! The server always listens on 127.0.0.1. It also listens on one extra address (a private
//! network such as ZeroTier or Tailscale) only if the user sets one, and then only accepts the
//! client addresses the user allows. Requests that carry a browser Origin header are refused,
//! so a web page cannot drive the deck through localhost.
//!
//! The server checks the key and the permission, then hands the action to the UI, which owns
//! the set and the library, and waits for its answer.
//!
//! An addon can also bring a program and a page of its own: see addon_programs.rs.

use std::collections::{HashMap, VecDeque};
use std::io::{BufRead, BufReader, Read, Write};
use std::net::{IpAddr, SocketAddr, TcpListener, TcpStream};
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, AtomicU64, AtomicUsize, Ordering};
use std::sync::{Arc, Mutex, mpsc};
use std::thread::JoinHandle;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use serde::{Deserialize, Serialize};
use serde_json::{Value, json};

use crate::addon_programs::{self as programs, Program};

pub const PORT: u16 = 47800;
const MAX_HEAD: usize = 16 * 1024;
const MAX_BODY: usize = 64 * 1024;
const MAX_CONNS: usize = 8;
#[cfg(not(test))]
const UI_TIMEOUT: Duration = Duration::from_secs(40);
#[cfg(test)]
const UI_TIMEOUT: Duration = Duration::from_secs(2); // the timeout test waits this long
const FAIL_WINDOW: Duration = Duration::from_secs(60);
const FAIL_LIMIT: usize = 5;

/// What an addon may ask for, and the actions each permission opens.
pub const PERMISSIONS: &[&str] = &["now-playing", "request", "deck", "announce", "set", "download"];
const ACTIONS: &[(&str, &str, &str)] = &[
    // (method, path, permission)
    ("GET", "/v1/status", "now-playing"),
    ("POST", "/v1/search", "request"),
    ("POST", "/v1/request", "request"),
    ("POST", "/v1/library", "request"),
    ("POST", "/v1/prepare", "set"),
    ("POST", "/v1/skip", "deck"),
    ("POST", "/v1/back", "deck"),
    ("POST", "/v1/pause", "deck"),
    ("POST", "/v1/resume", "deck"),
    ("POST", "/v1/volume", "deck"),
    ("POST", "/v1/announce", "announce"),
    ("POST", "/v1/find-online", "download"),
    ("POST", "/v1/download", "download"),
    ("POST", "/v1/download-stop", "download"),
    ("GET", "/v1/downloads", "download"),
];

#[derive(Clone, Serialize, Deserialize)]
pub struct Manifest {
    pub id: String,
    pub name: String,
    #[serde(default)]
    pub version: String,
    #[serde(default)]
    pub description: String,
    #[serde(default)]
    pub permissions: Vec<String>,
    /// A program in the addon's folder that runs while the addon is on.
    #[serde(default)]
    pub program: Option<String>,
    /// One HTML file in the addon's folder, shown under Addons. It talks to the program only.
    #[serde(default)]
    pub page: Option<String>,
}

#[derive(Clone, Default, Serialize, Deserialize)]
struct Config {
    #[serde(default)]
    enabled: Vec<String>,
    /// Addons turned on while they had a program. One that gains a program later is off until
    /// the user turns it on again: a changed file must not start a program by itself.
    #[serde(default)]
    programs: Vec<String>,
    /// One extra address to listen on besides 127.0.0.1, such as a VPN address. Empty: none.
    #[serde(default)]
    listen: String,
    /// Client addresses allowed on the extra address. Empty: nobody from outside this PC.
    #[serde(default)]
    allow: Vec<String>,
}

impl Config {
    fn on(&self, m: &Manifest) -> bool {
        self.enabled.contains(&m.id) && (m.program.is_none() || self.programs.contains(&m.id))
    }
}

struct Listener {
    addr: String,
    stop: Arc<AtomicBool>,
    thread: Option<JoinHandle<()>>,
}

/// Sends an event to the UI. Returns false if it could not be sent.
pub type Emit = Box<dyn Fn(&str, Value) -> bool + Send + Sync>;

pub struct Addons {
    emit: Emit,
    dir: PathBuf,
    port: u16,
    cfg: Mutex<Config>,
    manifests: Mutex<Vec<Manifest>>,
    listeners: Mutex<Vec<Listener>>,
    bind_errors: Mutex<Vec<String>>,
    pending: Mutex<HashMap<u64, mpsc::Sender<(bool, Value)>>>,
    next_id: AtomicU64,
    conns: AtomicUsize,
    failures: Mutex<HashMap<IpAddr, Vec<Instant>>>,
    activity: Mutex<VecDeque<Value>>,
    programs: Mutex<HashMap<String, Arc<Program>>>,
}

pub fn root() -> PathBuf {
    let base = std::env::var_os("LOCALAPPDATA")
        .map(PathBuf::from)
        .unwrap_or_else(std::env::temp_dir);
    base.join("MyDJ").join("addons")
}

/// Addon ids become file names, so only a short, plain set of characters is allowed.
fn valid_id(id: &str) -> bool {
    !id.is_empty()
        && id.len() <= 32
        && id.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-')
}

/// A plain file name, so a manifest cannot point outside the addon's own folder.
fn valid_file(name: &str) -> bool {
    !name.is_empty()
        && name.len() <= 64
        && !name.starts_with('.')
        && !name.ends_with('.')
        && !name.contains("..")
        && name.bytes().all(|b| b.is_ascii_alphanumeric() || matches!(b, b'-' | b'_' | b'.'))
}

fn new_key() -> Result<String, String> {
    let mut buf = [0u8; 32];
    getrandom::fill(&mut buf).map_err(|e| format!("no secure random source: {e}"))?;
    Ok(buf.iter().map(|b| format!("{b:02x}")).collect())
}


/// Equal-time comparison, so the time a wrong key takes to refuse says nothing about the key.
fn same(a: &[u8], b: &[u8]) -> bool {
    if a.len() != b.len() {
        return false;
    }
    a.iter().zip(b).fold(0u8, |acc, (x, y)| acc | (x ^ y)) == 0
}

fn now_s() -> u64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0)
}

impl Addons {
    pub fn new(emit: Emit, dir: PathBuf, port: u16) -> Arc<Self> {
        let cfg = std::fs::read_to_string(dir.join("config.json"))
            .ok()
            .and_then(|s| serde_json::from_str(&s).ok())
            .unwrap_or_default();
        let a = Arc::new(Addons {
            emit,
            dir,
            port,
            cfg: Mutex::new(cfg),
            manifests: Mutex::new(Vec::new()),
            listeners: Mutex::new(Vec::new()),
            bind_errors: Mutex::new(Vec::new()),
            pending: Mutex::new(HashMap::new()),
            next_id: AtomicU64::new(1),
            conns: AtomicUsize::new(0),
            failures: Mutex::new(HashMap::new()),
            activity: Mutex::new(VecDeque::new()),
            programs: Mutex::new(HashMap::new()),
        });
        a.rescan();
        // An addon left on without a key (a deleted key file) gets a new one, so it can pair again.
        let on = a.cfg.lock().unwrap().enabled.clone();
        for id in on {
            if a.manifest(&id).is_some() && a.read_key(&id).is_none() {
                let _ = a.new_key(&id);
            }
        }
        a.apply();
        a
    }

    fn key_path(&self, id: &str) -> PathBuf {
        self.dir.join("keys").join(format!("{id}.key"))
    }

    fn read_key(&self, id: &str) -> Option<String> {
        std::fs::read_to_string(self.key_path(id))
            .ok()
            .map(|s| s.trim().to_string())
            .filter(|s| s.len() >= 32)
    }

    /// Read every addon folder's manifest. Folders with a bad manifest are skipped.
    pub fn rescan(&self) {
        let mut found = Vec::new();
        if let Ok(dir) = std::fs::read_dir(&self.dir) {
            for e in dir.flatten() {
                let name = e.file_name().to_string_lossy().to_string();
                if !valid_id(&name) || name == "keys" {
                    continue;
                }
                let Ok(text) = std::fs::read_to_string(e.path().join("manifest.json")) else { continue };
                let Ok(mut m) = serde_json::from_str::<Manifest>(&text) else { continue };
                if m.id != name {
                    continue; // the folder name is the id: no two addons can claim one
                }
                m.name = m.name.chars().take(40).collect();
                m.description = m.description.chars().take(300).collect();
                m.permissions.retain(|p| PERMISSIONS.contains(&p.as_str()));
                let here = |f: &String| valid_file(f) && e.path().join(f).is_file();
                m.program = m.program.filter(here).filter(|f| !cfg!(windows) || f.to_ascii_lowercase().ends_with(".exe"));
                m.page = m.page.filter(here);
                found.push(m);
            }
        }
        found.sort_by(|a, b| a.name.to_lowercase().cmp(&b.name.to_lowercase()));
        *self.manifests.lock().unwrap() = found;
    }

    fn save(&self) -> Result<(), String> {
        let cfg = self.cfg.lock().unwrap().clone();
        std::fs::create_dir_all(&self.dir).map_err(|e| e.to_string())?;
        let text = serde_json::to_string_pretty(&cfg).map_err(|e| e.to_string())?;
        std::fs::write(self.dir.join("config.json"), text).map_err(|e| e.to_string())
    }

    fn manifest(&self, id: &str) -> Option<Manifest> {
        self.manifests.lock().unwrap().iter().find(|m| m.id == id).cloned()
    }

    fn is_on(&self, id: &str) -> bool {
        let m = self.manifest(id);
        let cfg = self.cfg.lock().unwrap();
        m.is_some_and(|m| cfg.on(&m))
    }

    pub fn state(&self) -> Value {
        let cfg = self.cfg.lock().unwrap().clone();
        let running: HashMap<String, (bool, u64)> = self.programs.lock().unwrap().iter()
            .map(|(id, p)| (id.clone(), (p.running(), p.badge.load(Ordering::SeqCst))))
            .collect();
        let addons: Vec<Value> = self
            .manifests
            .lock()
            .unwrap()
            .iter()
            .map(|m| {
                json!({
                    "id": m.id, "name": m.name, "version": m.version, "description": m.description,
                    "permissions": m.permissions,
                    "enabled": cfg.on(m),
                    "hasKey": self.read_key(&m.id).is_some(),
                    "program": m.program.is_some(),
                    "page": m.page.is_some(),
                    "running": running.get(&m.id).is_some_and(|r| r.0),
                    "badge": running.get(&m.id).map_or(0, |r| r.1),
                })
            })
            .collect();
        let bound: Vec<String> = self.listeners.lock().unwrap().iter().map(|l| l.addr.clone()).collect();
        json!({
            "folder": self.dir.to_string_lossy(),
            "port": self.port,
            "addons": addons,
            "listen": cfg.listen,
            "allow": cfg.allow,
            "bound": bound,
            "errors": *self.bind_errors.lock().unwrap(),
            "activity": self.activity.lock().unwrap().iter().cloned().collect::<Vec<_>>(),
        })
    }

    pub fn set_enabled(self: &Arc<Self>, id: &str, on: bool) -> Result<(), String> {
        let Some(m) = self.manifest(id) else {
            return Err("That addon is not installed".into());
        };
        if on && self.read_key(id).is_none() {
            self.new_key(id)?;
        }
        {
            let mut cfg = self.cfg.lock().unwrap();
            cfg.enabled.retain(|x| x != id);
            cfg.programs.retain(|x| x != id);
            if on {
                cfg.enabled.push(id.to_string());
                if m.program.is_some() {
                    cfg.programs.push(id.to_string());
                }
            }
        }
        self.save()?;
        self.apply();
        Ok(())
    }

    /// The addon's key, made on first use. Only the MyDJ window can ask for it.
    pub fn key(&self, id: &str) -> Result<String, String> {
        if self.manifest(id).is_none() {
            return Err("That addon is not installed".into());
        }
        match self.read_key(id) {
            Some(k) => Ok(k),
            None => self.new_key(id),
        }
    }

    /// A fresh key: the old one stops working at once.
    pub fn new_key(&self, id: &str) -> Result<String, String> {
        if !valid_id(id) || self.manifest(id).is_none() {
            return Err("That addon is not installed".into());
        }
        let k = new_key()?;
        let p = self.key_path(id);
        std::fs::create_dir_all(p.parent().unwrap()).map_err(|e| e.to_string())?;
        std::fs::write(&p, &k).map_err(|e| format!("Could not save the key: {e}"))?;
        if let Some(p) = self.programs.lock().unwrap().get(id) {
            p.send(&programs::hello(self.port, &k)); // its own program needs no copy and paste
        }
        Ok(k)
    }

    pub fn set_network(self: &Arc<Self>, listen: String, allow: Vec<String>) -> Result<(), String> {
        let listen = listen.trim().to_string();
        if !listen.is_empty() {
            let ip: IpAddr = listen.parse().map_err(|_| format!("{listen} is not an IP address"))?;
            if ip.is_unspecified() {
                // 0.0.0.0 would open the deck to every network this PC joins, cafe Wi-Fi included.
                return Err("Pick one network's address, not 0.0.0.0".into());
            }
        }
        let mut ips = Vec::new();
        for a in allow.iter().map(|a| a.trim()).filter(|a| !a.is_empty()) {
            let ip: IpAddr = a.parse().map_err(|_| format!("{a} is not an IP address"))?;
            ips.push(ip.to_string());
        }
        {
            let mut cfg = self.cfg.lock().unwrap();
            cfg.listen = listen;
            cfg.allow = ips;
        }
        self.save()?;
        self.apply();
        Ok(())
    }

    /// Start or stop the listeners to match the settings.
    pub fn apply(self: &Arc<Self>) {
        let mut ls = self.listeners.lock().unwrap();
        for l in ls.iter_mut() {
            l.stop.store(true, Ordering::SeqCst);
            if let Some(t) = l.thread.take() {
                let _ = t.join();
            }
        }
        ls.clear();
        let mut errors = Vec::new();
        let cfg = self.cfg.lock().unwrap().clone();
        let any_on = self.manifests.lock().unwrap().iter().any(|m| cfg.on(m));
        if any_on {
            let mut addrs = vec!["127.0.0.1".to_string()];
            if !cfg.listen.is_empty() && cfg.listen != "127.0.0.1" {
                addrs.push(cfg.listen.clone());
            }
            for addr in addrs {
                let Ok(ip) = addr.parse::<IpAddr>() else { continue };
                match TcpListener::bind(SocketAddr::new(ip, self.port)) {
                    Ok(listener) => {
                        let stop = Arc::new(AtomicBool::new(false));
                        let me = self.clone();
                        let st = stop.clone();
                        let thread = std::thread::Builder::new()
                            .name(format!("addons {addr}"))
                            .spawn(move || me.accept_loop(listener, st))
                            .ok();
                        ls.push(Listener { addr: format!("{addr}:{}", self.port), stop, thread });
                    }
                    Err(e) => errors.push(format!("Could not listen on {addr}:{}: {e}", self.port)),
                }
            }
        }
        *self.bind_errors.lock().unwrap() = errors;
        drop(ls);
        self.run_programs();
        (self.emit)("addons://changed", Value::Null);
    }

    /// Start and stop programs to match what is installed and turned on. A new version has a new
    /// file name, so an update replaces the running program here.
    pub fn run_programs(self: &Arc<Self>) {
        // Without the port (another MyDJ has it) a program could not reach this MyDJ.
        let listening = !self.listeners.lock().unwrap().is_empty();
        let want: HashMap<String, PathBuf> = {
            let cfg = self.cfg.lock().unwrap().clone();
            self.manifests.lock().unwrap().iter().filter(|m| listening && cfg.on(m))
                .filter_map(|m| m.program.as_ref().map(|f| (m.id.clone(), self.dir.join(&m.id).join(f))))
                .collect()
        };
        let mut have = self.programs.lock().unwrap();
        have.retain(|id, p| {
            let keep = want.get(id) == Some(&p.file);
            if !keep {
                p.stop();
            }
            keep
        });
        for (id, file) in want {
            if have.contains_key(&id) {
                continue;
            }
            let (key_of, talk) = (Arc::downgrade(self), Arc::downgrade(self));
            let (id1, id2, port) = (id.clone(), id.clone(), self.port);
            let hello = move || {
                let key = key_of.upgrade().and_then(|a| a.read_key(&id1)).unwrap_or_default();
                programs::hello(port, &key)
            };
            let heard = move |v: Option<Value>| {
                let Some(a) = talk.upgrade() else { return };
                match v {
                    None => { (a.emit)("addons://changed", Value::Null); }
                    Some(v) => {
                        if let Some(n) = v["badge"].as_u64() {
                            (a.emit)("addon://badge", json!({ "id": id2, "badge": n.min(999) }));
                        }
                        if let Some(data) = v.get("page") {
                            (a.emit)("addon://page", json!({ "id": id2, "data": data }));
                        }
                    }
                }
            };
            have.insert(id, Program::start(file, hello, Box::new(heard)));
        }
    }

    /// MyDJ is closing.
    pub fn stop_programs(&self) {
        for (_, p) in self.programs.lock().unwrap().drain() {
            p.stop();
        }
    }

    /// Something the addon's page wants its program to know.
    pub fn from_page(&self, id: &str, data: Value) -> Result<(), String> {
        let p = self.programs.lock().unwrap().get(id).cloned();
        if p.is_some_and(|p| p.send(&json!({ "page": data }))) {
            Ok(())
        } else {
            Err("The addon is not running".into())
        }
    }

    /// The addon's page, if it is on and has one.
    pub fn page(&self, id: &str) -> Option<Vec<u8>> {
        let m = self.manifest(id).filter(|_| self.is_on(id))?;
        let file = self.dir.join(&m.id).join(m.page?);
        (std::fs::metadata(&file).ok()?.len() < 4 * 1024 * 1024).then(|| std::fs::read(&file).ok())?
    }

    fn accept_loop(self: Arc<Self>, listener: TcpListener, stop: Arc<AtomicBool>) {
        // Non-blocking accept, so turning the addon off releases the port within a moment.
        if listener.set_nonblocking(true).is_err() {
            return;
        }
        while !stop.load(Ordering::SeqCst) {
            match listener.accept() {
                Ok((stream, peer)) => {
                    if self.conns.fetch_add(1, Ordering::SeqCst) >= MAX_CONNS {
                        self.conns.fetch_sub(1, Ordering::SeqCst);
                        continue; // dropped: too many at once
                    }
                    let me = self.clone();
                    let spawned = std::thread::Builder::new().name("addon call".into()).spawn(move || {
                        me.serve(stream, peer.ip());
                        me.conns.fetch_sub(1, Ordering::SeqCst);
                    });
                    if spawned.is_err() {
                        self.conns.fetch_sub(1, Ordering::SeqCst);
                    }
                }
                Err(ref e) if e.kind() == std::io::ErrorKind::WouldBlock => {
                    std::thread::sleep(Duration::from_millis(100));
                }
                Err(_) => std::thread::sleep(Duration::from_millis(100)),
            }
        }
    }

    fn peer_allowed(&self, ip: IpAddr) -> bool {
        if ip.is_loopback() {
            return true;
        }
        let ip = ip.to_string();
        self.cfg.lock().unwrap().allow.iter().any(|a| *a == ip)
    }

    fn locked_out(&self, ip: IpAddr) -> bool {
        let mut f = self.failures.lock().unwrap();
        let list = f.entry(ip).or_default();
        list.retain(|t| t.elapsed() < FAIL_WINDOW);
        list.len() >= FAIL_LIMIT
    }

    fn failed(&self, ip: IpAddr) {
        self.failures.lock().unwrap().entry(ip).or_default().push(Instant::now());
    }

    /// Which enabled addon this key belongs to. Every key is compared, so the time taken does
    /// not depend on which one matched.
    fn who(&self, supplied: &str) -> Option<Manifest> {
        let cfg = self.cfg.lock().unwrap().clone();
        let enabled: Vec<String> = self.manifests.lock().unwrap().iter().filter(|m| cfg.on(m)).map(|m| m.id.clone()).collect();
        let mut hit = None;
        for id in enabled {
            if let (Some(k), Some(m)) = (self.read_key(&id), self.manifest(&id)) {
                if same(k.as_bytes(), supplied.as_bytes()) && hit.is_none() {
                    hit = Some(m);
                }
            }
        }
        hit
    }

    fn serve(&self, stream: TcpStream, ip: IpAddr) {
        if !self.peer_allowed(ip) {
            return; // closed without a word: strangers learn nothing
        }
        let _ = stream.set_nonblocking(false);
        let _ = stream.set_read_timeout(Some(Duration::from_secs(10)));
        let _ = stream.set_write_timeout(Some(Duration::from_secs(10)));
        let mut out = match stream.try_clone() {
            Ok(s) => s,
            Err(_) => return,
        };
        let (code, body) = self.answer(stream, ip);
        let text = body.to_string();
        let reason = match code {
            200 => "OK",
            400 => "Bad Request",
            401 => "Unauthorized",
            403 => "Forbidden",
            404 => "Not Found",
            413 => "Payload Too Large",
            429 => "Too Many Requests",
            503 => "Service Unavailable",
            _ => "Error",
        };
        let head = format!(
            "HTTP/1.1 {code} {reason}\r\nContent-Type: application/json\r\nContent-Length: {}\r\n\
             X-Content-Type-Options: nosniff\r\nCache-Control: no-store\r\nConnection: close\r\n\r\n",
            text.len()
        );
        let _ = out.write_all(head.as_bytes());
        let _ = out.write_all(text.as_bytes());
        let _ = out.flush();
    }

    fn answer(&self, stream: TcpStream, ip: IpAddr) -> (u16, Value) {
        let mut r = BufReader::new(stream.take((MAX_HEAD + MAX_BODY) as u64));
        let mut line = String::new();
        if r.read_line(&mut line).is_err() || line.is_empty() {
            return (400, json!({"error": "bad request"}));
        }
        let mut parts = line.split_whitespace();
        let method = parts.next().unwrap_or("").to_string();
        let path = parts.next().unwrap_or("").to_string();
        let mut headers = HashMap::new();
        let mut head_len = line.len();
        loop {
            let mut h = String::new();
            match r.read_line(&mut h) {
                Ok(0) | Err(_) => return (400, json!({"error": "bad request"})),
                Ok(n) => head_len += n,
            }
            if head_len > MAX_HEAD {
                return (413, json!({"error": "headers too large"}));
            }
            let h = h.trim_end();
            if h.is_empty() {
                break;
            }
            if let Some((k, v)) = h.split_once(':') {
                headers.insert(k.trim().to_ascii_lowercase(), v.trim().to_string());
            }
        }
        // Browsers always send Origin on cross-site calls. Addons are programs, not web pages.
        if headers.contains_key("origin") {
            return (403, json!({"error": "browser requests are not accepted"}));
        }
        if self.locked_out(ip) {
            return (429, json!({"error": "too many wrong keys, wait a minute"}));
        }
        let supplied = headers
            .get("authorization")
            .and_then(|v| v.strip_prefix("Bearer "))
            .map(str::trim)
            .unwrap_or("");
        let Some(addon) = (!supplied.is_empty()).then(|| self.who(supplied)).flatten() else {
            // Only a wrong key counts toward the lockout. A call with no key at all (a web page
            // can make one through an image tag) must not lock the real addons out.
            if !supplied.is_empty() {
                self.failed(ip);
            }
            return (401, json!({"error": "unauthorized"}));
        };

        let size: usize = headers.get("content-length").and_then(|v| v.parse().ok()).unwrap_or(0);
        if size > MAX_BODY {
            return (413, json!({"error": "body too large"}));
        }
        let mut raw = vec![0u8; size];
        if r.read_exact(&mut raw).is_err() {
            return (400, json!({"error": "bad request"}));
        }
        let args: Value = if raw.is_empty() {
            json!({})
        } else {
            match serde_json::from_slice::<Value>(&raw) {
                Ok(v @ Value::Object(_)) => v,
                _ => return (400, json!({"error": "the body must be a JSON object"})),
            }
        };

        if method == "GET" && path == "/v1/hello" {
            return (200, json!({
                "app": "MyDJ", "version": env!("CARGO_PKG_VERSION"),
                "addon": addon.id, "permissions": addon.permissions,
            }));
        }
        let Some(&(_, _, perm)) = ACTIONS.iter().find(|(m, p, _)| *m == method && *p == path) else {
            return (404, json!({"error": "unknown route"}));
        };
        if !addon.permissions.iter().any(|p| p == perm) {
            return (403, json!({"error": format!("{} does not have the {perm} permission", addon.name)}));
        }
        let action = path.trim_start_matches("/v1/").to_string();
        let (ok, data) = self.ask_ui(&addon, &action, args);
        if !matches!(action.as_str(), "status" | "downloads") || !ok {
            self.note(&addon, &action, ok); // an addon may look every few seconds: that is no news
        }
        if ok { (200, data) } else { (if data.get("busy").is_some() { 503 } else { 400 }, data) }
    }

    /// Hand the action to the UI and wait for its answer.
    fn ask_ui(&self, addon: &Manifest, action: &str, args: Value) -> (bool, Value) {
        let id = self.next_id.fetch_add(1, Ordering::Relaxed);
        let (tx, rx) = mpsc::channel();
        self.pending.lock().unwrap().insert(id, tx);
        let sent = (self.emit)(
            "addon://call",
            json!({ "id": id, "addon": addon.id, "name": addon.name, "action": action, "args": args }),
        );
        let res = if !sent {
            Err(())
        } else {
            rx.recv_timeout(UI_TIMEOUT).map_err(|_| ())
        };
        self.pending.lock().unwrap().remove(&id);
        match res {
            Ok((ok, data)) => {
                if ok { (true, data) } else { (false, json!({ "error": data.as_str().unwrap_or("failed") })) }
            }
            Err(()) => (false, json!({ "error": "MyDJ did not answer in time", "busy": true })),
        }
    }

    pub fn reply(&self, id: u64, ok: bool, data: Value) {
        if let Some(tx) = self.pending.lock().unwrap().remove(&id) {
            let _ = tx.send((ok, data));
        }
    }

    /// Recent calls, for the Addons page and a log file. Arguments are not kept.
    fn note(&self, addon: &Manifest, action: &str, ok: bool) {
        let entry = json!({ "t": now_s(), "addon": addon.name, "action": action, "ok": ok });
        {
            let mut a = self.activity.lock().unwrap();
            a.push_front(entry.clone());
            a.truncate(30);
        }
        if let Ok(mut f) = std::fs::OpenOptions::new()
            .create(true)
            .append(true)
            .open(self.dir.join("activity.log"))
        {
            let _ = writeln!(f, "{entry}");
        }
        (self.emit)("addons://changed", Value::Null);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::OnceLock;
    use std::sync::Weak;

    // ---- pure helpers

    #[test]
    fn ids_are_plain() {
        assert!(valid_id("bot"));
        assert!(valid_id("party-bot-2"));
        assert!(!valid_id(""));
        assert!(!valid_id("../keys"));
        assert!(!valid_id("Bot"));
        assert!(!valid_id("a\\b"));
        assert!(!valid_id(&"x".repeat(33)));
    }

    #[test]
    fn compare_is_exact() {
        assert!(same(b"abc", b"abc"));
        assert!(!same(b"abc", b"abd"));
        assert!(!same(b"abc", b"abcd"));
        assert!(!same(b"", b"a"));
    }

    #[test]
    fn keys_are_long_and_random() {
        let a = new_key().unwrap();
        let b = new_key().unwrap();
        assert_eq!(a.len(), 64);
        assert_ne!(a, b);
    }

    #[test]
    fn every_action_has_a_known_permission() {
        for (_, _, p) in ACTIONS {
            assert!(PERMISSIONS.contains(p));
        }
    }

    // ---- the whole server: real sockets, a temp addons folder, a fake UI answering calls

    static NEXT_PORT: AtomicU64 = AtomicU64::new(0);

    struct Rig {
        addons: Arc<Addons>,
        port: u16,
        dir: PathBuf,
        calls: Arc<Mutex<Vec<Value>>>,
    }

    impl Drop for Rig {
        fn drop(&mut self) {
            let _ = self.addons.set_network(String::new(), vec![]);
            for id in ["party-bot", "viewer"] {
                let _ = self.addons.set_enabled(id, false);
            }
            let _ = std::fs::remove_dir_all(&self.dir);
        }
    }

    fn write_manifest(dir: &PathBuf, folder: &str, body: Value) {
        let d = dir.join(folder);
        std::fs::create_dir_all(&d).unwrap();
        std::fs::write(d.join("manifest.json"), body.to_string()).unwrap();
    }

    /// The fake UI: answers like the app does. `skip` fails as with no set loaded, `pause` never
    /// answers (to test the timeout), everything else echoes what it was asked.
    fn rig() -> Rig {
        let n = NEXT_PORT.fetch_add(1, Ordering::SeqCst);
        let port = 47900 + n as u16;
        let dir = std::env::temp_dir().join(format!("mydj-addons-test-{}-{n}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        write_manifest(&dir, "party-bot", json!({"id": "party-bot", "name": "Party Bot", "version": "0.1.0",
            "permissions": ["now-playing", "request", "deck", "announce", "set", "root-shell"]}));
        write_manifest(&dir, "viewer", json!({"id": "viewer", "name": "Viewer", "permissions": ["now-playing"]}));
        write_manifest(&dir, "liar", json!({"id": "party-bot", "name": "Fake Party Bot", "permissions": ["deck"]}));
        write_manifest(&dir, "Bad.Name", json!({"id": "Bad.Name", "name": "x"}));
        std::fs::create_dir_all(dir.join("broken")).unwrap();
        std::fs::write(dir.join("broken").join("manifest.json"), "{not json").unwrap();

        let me: Arc<OnceLock<Weak<Addons>>> = Arc::new(OnceLock::new());
        let calls = Arc::new(Mutex::new(Vec::new()));
        let (me2, calls2) = (me.clone(), calls.clone());
        let emit: Emit = Box::new(move |name, data| {
            if name != "addon://call" {
                return true;
            }
            calls2.lock().unwrap().push(data.clone());
            let me = me2.clone();
            std::thread::spawn(move || {
                let Some(a) = me.get().and_then(Weak::upgrade) else { return };
                let id = data["id"].as_u64().unwrap();
                match data["action"].as_str().unwrap() {
                    "skip" => a.reply(id, false, json!("No set is loaded")),
                    "pause" => {}
                    action => a.reply(id, true, json!({"did": action, "args": data["args"], "by": data["addon"]})),
                }
            });
            true
        });
        let addons = Addons::new(emit, dir.clone(), port);
        me.set(Arc::downgrade(&addons)).ok();
        Rig { addons, port, dir, calls }
    }

    /// One raw HTTP request. Returns (status, json body); status 0 when the server hung up.
    fn http(port: u16, raw: &str) -> (u16, Value) {
        http_from(None, port, raw)
    }

    fn http_from(ip: Option<&str>, port: u16, raw: &str) -> (u16, Value) {
        let addr = format!("{}:{port}", ip.unwrap_or("127.0.0.1"));
        let mut s = match TcpStream::connect_timeout(&addr.parse().unwrap(), Duration::from_secs(2)) {
            Ok(s) => s,
            Err(_) => return (0, Value::Null),
        };
        s.set_read_timeout(Some(Duration::from_secs(10))).unwrap();
        let _ = s.write_all(raw.as_bytes());
        let mut buf = String::new();
        let _ = s.read_to_string(&mut buf);
        let code = buf.split_whitespace().nth(1).and_then(|c| c.parse().ok()).unwrap_or(0);
        let body = buf.split_once("\r\n\r\n").map(|(_, b)| b).unwrap_or("");
        (code, serde_json::from_str(body).unwrap_or(Value::Null))
    }

    fn get(path: &str, key: &str) -> String {
        format!("GET {path} HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer {key}\r\n\r\n")
    }

    fn post(path: &str, key: &str, body: &str) -> String {
        format!("POST {path} HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer {key}\r\nContent-Type: application/json\r\nContent-Length: {}\r\n\r\n{body}", body.len())
    }

    #[test]
    fn nothing_listens_until_an_addon_is_on() {
        let r = rig();
        assert!(r.addons.state()["bound"].as_array().unwrap().is_empty());
        assert_eq!(http(r.port, &get("/v1/hello", "x")).0, 0, "port must be closed");
    }

    #[test]
    fn manifests_are_checked() {
        let r = rig();
        let st = r.addons.state();
        let ids: Vec<&str> = st["addons"].as_array().unwrap().iter().map(|a| a["id"].as_str().unwrap()).collect();
        assert_eq!(ids, vec!["party-bot", "viewer"], "folder name must match id; bad names and bad json skipped");
        let perms = &st["addons"][0]["permissions"];
        assert_eq!(perms, &json!(["now-playing", "request", "deck", "announce", "set"]), "unknown permissions dropped");
        assert!(r.addons.set_enabled("liar", true).is_err());
        assert!(r.addons.key("nope").is_err());
        assert!(r.addons.new_key("../keys").is_err());
    }

    #[test]
    fn calls_without_a_key_never_lock_out() {
        let r = rig();
        r.addons.set_enabled("party-bot", true).unwrap();
        let key = r.addons.key("party-bot").unwrap();
        for _ in 0..12 {
            assert_eq!(http(r.port, "GET /v1/hello HTTP/1.1\r\nHost: x\r\n\r\n").0, 401);
        }
        assert_eq!(http(r.port, &get("/v1/hello", &key)).0, 200, "key-less calls do not count as guesses");
    }

    #[test]
    fn keys_and_auth() {
        let r = rig();
        r.addons.set_enabled("party-bot", true).unwrap();
        let key = r.addons.key("party-bot").unwrap();
        assert_eq!(key.len(), 64);
        assert_eq!(r.addons.key("party-bot").unwrap(), key, "the key is stable until renewed");

        let (c, b) = http(r.port, &get("/v1/hello", &key));
        assert_eq!(c, 200);
        assert_eq!(b["addon"], "party-bot");
        assert_eq!(b["app"], "MyDJ");

        assert_eq!(http(r.port, "GET /v1/hello HTTP/1.1\r\nHost: x\r\n\r\n").0, 401);
        assert_eq!(http(r.port, &get("/v1/hello", "Bearer")).0, 401);
        assert_eq!(http(r.port, &format!("GET /v1/hello HTTP/1.1\r\nAuthorization: Basic {key}\r\n\r\n")).0, 401);
        assert_eq!(http(r.port, &get("/v1/hello", &key[..63])).0, 401, "a prefix of the key is not the key");

        // a fresh key: the old one stops working at once
        let new = r.addons.new_key("party-bot").unwrap();
        assert_ne!(new, key);
        // (four wrong tries so far: the fifth would lock this address out, see lockout test)
        assert_eq!(http(r.port, &get("/v1/hello", &new)).0, 200);
        assert_eq!(http(r.port, &get("/v1/hello", &key)).0, 401);
    }

    #[test]
    fn lockout_after_wrong_keys() {
        let r = rig();
        r.addons.set_enabled("party-bot", true).unwrap();
        let key = r.addons.key("party-bot").unwrap();
        for _ in 0..FAIL_LIMIT {
            assert_eq!(http(r.port, &get("/v1/hello", "wrong-key-wrong-key-wrong-key-wrong-key")).0, 401);
        }
        let (c, _) = http(r.port, &get("/v1/hello", &key));
        assert_eq!(c, 429, "even the right key waits out the lockout");
    }

    #[test]
    fn browsers_are_refused() {
        let r = rig();
        r.addons.set_enabled("party-bot", true).unwrap();
        let key = r.addons.key("party-bot").unwrap();
        let raw = format!("POST /v1/skip HTTP/1.1\r\nOrigin: https://evil.example\r\nAuthorization: Bearer {key}\r\nContent-Length: 2\r\n\r\n{{}}");
        assert_eq!(http(r.port, &raw).0, 403);
        assert!(r.calls.lock().unwrap().is_empty(), "the UI never saw it");
    }

    #[test]
    fn calls_reach_the_ui_and_come_back() {
        let r = rig();
        r.addons.set_enabled("party-bot", true).unwrap();
        let key = r.addons.key("party-bot").unwrap();

        let (c, b) = http(r.port, &post("/v1/request", &key, r#"{"query":"Dua Lipa Houdini"}"#));
        assert_eq!(c, 200, "{b}");
        assert_eq!(b["did"], "request");
        assert_eq!(b["args"]["query"], "Dua Lipa Houdini");
        assert_eq!(b["by"], "party-bot");

        let (c, b) = http(r.port, &get("/v1/status", &key));
        assert_eq!((c, b["did"].as_str()), (200, Some("status")));

        for action in ["search", "library", "prepare", "back", "resume", "volume", "announce"] {
            let (c, b) = http(r.port, &post(&format!("/v1/{action}"), &key, "{}"));
            assert_eq!((c, b["did"].as_str()), (200, Some(action)));
        }

        // the UI said no: the reason comes through as a 400
        let (c, b) = http(r.port, &post("/v1/skip", &key, "{}"));
        assert_eq!((c, b["error"].as_str()), (400, Some("No set is loaded")));

        // recorded for the Addons page and the log, without arguments
        let st = r.addons.state();
        let act = st["activity"].as_array().unwrap();
        assert_eq!(act[0]["action"], "skip");
        assert_eq!(act[0]["ok"], false);
        assert!(act.iter().all(|a| a.get("args").is_none()));
        let log = std::fs::read_to_string(r.dir.join("activity.log")).unwrap();
        assert!(!log.contains("Houdini"), "arguments are not logged");
        assert!(!log.contains(&key), "the key is never logged");
    }

    #[test]
    fn a_silent_ui_times_out() {
        let r = rig();
        r.addons.set_enabled("party-bot", true).unwrap();
        let key = r.addons.key("party-bot").unwrap();
        let t = Instant::now();
        let (c, b) = http(r.port, &post("/v1/pause", &key, "{}"));
        assert_eq!(c, 503, "{b}");
        assert!(t.elapsed() >= UI_TIMEOUT && t.elapsed() < UI_TIMEOUT + Duration::from_secs(3));
        assert!(r.addons.pending.lock().unwrap().is_empty(), "no leftover waiters");
    }

    #[test]
    fn permissions_are_enforced() {
        let r = rig();
        r.addons.set_enabled("viewer", true).unwrap();
        let key = r.addons.key("viewer").unwrap();
        assert_eq!(http(r.port, &get("/v1/status", &key)).0, 200);
        for action in ["skip", "request", "library", "prepare", "announce", "volume"] {
            let (c, _) = http(r.port, &post(&format!("/v1/{action}"), &key, "{}"));
            assert_eq!(c, 403, "{action}");
        }
        assert!(r.calls.lock().unwrap().iter().all(|c| c["action"] == "status"));
        // one addon's key does not open another addon
        r.addons.set_enabled("party-bot", true).unwrap();
        assert_eq!(http(r.port, &get("/v1/hello", &key)).1["addon"], "viewer");
    }

    #[test]
    fn bad_requests() {
        let r = rig();
        r.addons.set_enabled("party-bot", true).unwrap();
        let key = r.addons.key("party-bot").unwrap();
        assert_eq!(http(r.port, &get("/v1/shutdown", &key)).0, 404);
        assert_eq!(http(r.port, &get("/v1/skip", &key)).0, 404, "wrong method");
        assert_eq!(http(r.port, &post("/v1/search", &key, "[1,2]")).0, 400);
        assert_eq!(http(r.port, &post("/v1/search", &key, "not json")).0, 400);
        let big = format!("POST /v1/search HTTP/1.1\r\nAuthorization: Bearer {key}\r\nContent-Length: {}\r\n\r\n", MAX_BODY + 1);
        assert_eq!(http(r.port, &big).0, 413);
        let fat = format!("GET /v1/hello HTTP/1.1\r\nX-Pad: {}\r\nAuthorization: Bearer {key}\r\n\r\n", "a".repeat(MAX_HEAD));
        assert_eq!(http(r.port, &fat).0, 413);
        assert_eq!(http(r.port, "garbage\r\n\r\n").0, 401);
        assert!(r.calls.lock().unwrap().is_empty());
    }

    #[test]
    fn turning_off_closes_the_port_and_drops_the_key() {
        let r = rig();
        r.addons.set_enabled("party-bot", true).unwrap();
        let key = r.addons.key("party-bot").unwrap();
        assert_eq!(http(r.port, &get("/v1/hello", &key)).0, 200);
        r.addons.set_enabled("viewer", true).unwrap();
        r.addons.set_enabled("party-bot", false).unwrap();
        assert_eq!(http(r.port, &get("/v1/hello", &key)).0, 401, "a turned-off addon's key stops working");
        r.addons.set_enabled("viewer", false).unwrap();
        assert_eq!(http(r.port, &get("/v1/hello", &key)).0, 0, "nothing on: nothing listens");
        let cfg: Value = serde_json::from_str(&std::fs::read_to_string(r.dir.join("config.json")).unwrap()).unwrap();
        assert_eq!(cfg["enabled"], json!([]));
    }

    #[test]
    fn settings_survive_a_restart() {
        let r = rig();
        r.addons.set_enabled("party-bot", true).unwrap();
        let key = r.addons.key("party-bot").unwrap();
        // a second server on the same folder, as after an app restart, on another port
        let port2 = r.port + 500;
        let again = Addons::new(Box::new(|_, _| true), r.dir.clone(), port2);
        assert_eq!(again.state()["addons"][0]["enabled"], true);
        assert_eq!(http(port2, &get("/v1/hello", &key)).0, 200);
        again.set_enabled("party-bot", false).unwrap();
    }

    #[test]
    fn network_settings_are_checked() {
        let r = rig();
        assert!(r.addons.set_network("0.0.0.0".into(), vec![]).is_err());
        assert!(r.addons.set_network("::".into(), vec![]).is_err());
        assert!(r.addons.set_network("my-pc.local".into(), vec![]).is_err());
        assert!(r.addons.set_network(String::new(), vec!["10.0.0.1; rm".into()]).is_err());
        r.addons.set_network(" 127.0.0.1 ".into(), vec![" 10.1.2.3 ".into(), "".into()]).unwrap();
        let st = r.addons.state();
        assert_eq!(st["listen"], "127.0.0.1");
        assert_eq!(st["allow"], json!(["10.1.2.3"]));
    }

    /// This PC's address on its main network, so the test can call from a non-loopback address.
    /// No packet is sent: a UDP "connect" only picks the route.
    fn lan_ip() -> Option<String> {
        let s = std::net::UdpSocket::bind("0.0.0.0:0").ok()?;
        s.connect("192.0.2.1:9").ok()?; // TEST-NET-1, never routed anywhere real
        let ip = s.local_addr().ok()?.ip();
        (!ip.is_loopback() && !ip.is_unspecified()).then(|| ip.to_string())
    }

    /// A caller from another address (not loopback) is dropped unless it is allowed.
    /// Skipped when this PC has no network address.
    #[test]
    fn outside_callers_need_the_allow_list() {
        let Some(ip) = lan_ip() else {
            eprintln!("no network address: skipped");
            return;
        };
        let r = rig();
        r.addons.set_enabled("party-bot", true).unwrap();
        let key = r.addons.key("party-bot").unwrap();
        r.addons.set_network(ip.clone(), vec![]).unwrap();
        let bound = r.addons.state()["bound"].clone();
        assert_eq!(bound, json!([format!("127.0.0.1:{}", r.port), format!("{ip}:{}", r.port)]));
        assert_eq!(http_from(Some(&ip), r.port, &get("/v1/hello", &key)).0, 0, "not allowed: hung up");
        r.addons.set_network(ip.clone(), vec![ip.clone()]).unwrap();
        assert_eq!(http_from(Some(&ip), r.port, &get("/v1/hello", &key)).0, 200);
        assert_eq!(http_from(Some(&ip), r.port, &get("/v1/hello", "wrong")).0, 401, "allowed still needs the key");
    }

    #[test]
    fn a_manifest_stays_in_its_own_folder() {
        for ok in ["page.html", "bot-1.2.0.exe"] {
            assert!(valid_file(ok), "{ok}");
        }
        for bad in ["", "..", "../x.exe", "a\\b.exe", "a/b", "C:x.exe", ".hidden", "x.exe.", "a..exe", "x.exe:y"] {
            assert!(!valid_file(bad), "{bad}");
        }
    }

    fn until(what: &str, f: impl Fn() -> bool) {
        let end = Instant::now() + Duration::from_secs(8);
        while !f() {
            assert!(Instant::now() < end, "{what}");
            std::thread::sleep(Duration::from_millis(50));
        }
    }

    /// An addon that gains a program goes off until the user turns it on again; then the program
    /// runs, a new version replaces it, and turning the addon off ends it.
    #[cfg(windows)]
    #[test]
    fn programs_need_a_yes_and_end_with_the_addon() {
        let r = rig();
        r.addons.set_enabled("viewer", true).unwrap();
        let key = r.addons.key("viewer").unwrap();
        let dir = r.dir.join("viewer");
        // sort.exe reads its input to the end and then leaves: the smallest polite program.
        let sort = PathBuf::from(std::env::var_os("SystemRoot").unwrap()).join("System32").join("sort.exe");
        let install = |file: &str| {
            std::fs::copy(&sort, dir.join(file)).unwrap();
            std::fs::write(dir.join("page.html"), "<p>hi</p>").unwrap();
            write_manifest(&r.dir, "viewer", json!({"id": "viewer", "name": "Viewer", "permissions": ["now-playing"],
                "program": file, "page": "page.html"}));
            r.addons.rescan();
            r.addons.run_programs();
        };
        let it = || r.addons.state()["addons"].as_array().unwrap().iter().find(|a| a["id"] == "viewer").unwrap().clone();

        install("viewer-1.exe");
        assert_eq!((it()["enabled"].clone(), it()["running"].clone()), (json!(false), json!(false)));
        assert!(r.addons.page("viewer").is_none());
        assert_eq!(http(r.port, &get("/v1/hello", &key)).0, 401, "its key is off too");

        r.addons.set_enabled("viewer", true).unwrap();
        until("starts", || it()["running"] == true);
        assert_eq!(r.addons.page("viewer").unwrap(), b"<p>hi</p>");
        r.addons.from_page("viewer", json!({"cmd": "hello"})).unwrap();
        assert!(r.addons.from_page("party-bot", json!(1)).is_err());

        install("viewer-2.exe");
        until("the new one runs", || it()["running"] == true && r.addons.programs.lock().unwrap()["viewer"].file.ends_with("viewer-2.exe"));
        until("the old one is gone", || std::fs::remove_file(dir.join("viewer-1.exe")).is_ok());

        r.addons.set_enabled("viewer", false).unwrap();
        assert!(r.addons.page("viewer").is_none());
        until("ends", || std::fs::remove_file(dir.join("viewer-2.exe")).is_ok());
    }
}
