//! Phone mode: the PC is the server, a phone's browser is the deck.
//!
//! When the user turns it on in Settings, MyDJ serves its own interface on PORT to the phone's
//! browser. The page talks back over one WebSocket: the UI's calls go in (the same commands the
//! desktop window uses, minus the ones that only make sense at the PC), the engine's events come
//! out, and so does the finished mix, effects and pads included, as 16-bit PCM.
//!
//! Every WebSocket must open with the pairing key (`remote.key`, 32 random bytes) within a few
//! seconds. Wrong keys lock the address out for a minute. Only private addresses may connect
//! (this PC, the home network, and VPNs such as Tailscale), so a forwarded router port does not
//! put the deck on the open internet. The page itself is the app's public UI and carries no data.

use std::collections::HashMap;
use std::future::Future;
use std::io::{Read, Write};
use std::net::{IpAddr, Ipv4Addr, SocketAddr, TcpListener, TcpStream};
use std::path::PathBuf;
use std::pin::Pin;
use std::sync::atomic::{AtomicBool, AtomicU64, AtomicUsize, Ordering};
use std::sync::mpsc::{self, Receiver, SyncSender, TrySendError};
use std::sync::{Arc, Mutex};
use std::thread::JoinHandle;
use std::time::{Duration, Instant};

use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use tauri::{Emitter, Listener};
use tungstenite::handshake::server::{ErrorResponse, Request, Response};
use tungstenite::{Message, WebSocket};

use crate::player::Shared;

pub const PORT: u16 = 47810;
const MAX_HEAD: usize = 16 * 1024;
const MAX_CONNS: usize = 24;
const MAX_CLIENTS: usize = 4;
const AUTH_TIMEOUT: Duration = Duration::from_secs(8);
const FAIL_WINDOW: Duration = Duration::from_secs(60);
const FAIL_LIMIT: usize = 5;
/// A pairing code shown in Settings works once, for this long.
const CODE_LIFE: Duration = Duration::from_secs(300);
/// How long a new phone has to say whether it is a remote before it counts as the speaker.
const MODE_WAIT: Duration = Duration::from_secs(2);
/// Audio frames per packet: about 43 ms at 48 kHz, small enough to start fast.
const PACKET_FRAMES: usize = 2048;
/// Messages queued for one phone before audio is dropped for it (a slow link): about 3 s.
const QUEUE: usize = 96;

/// The engine and player events a phone needs. Addon calls stay with the desktop window.
const EVENTS: &[&str] = &["ai://event", "player://position", "player://error"];

/// Runs one UI command for a phone (see `dispatch` in lib.rs).
pub type Dispatch =
    Arc<dyn Fn(String, Value) -> Pin<Box<dyn Future<Output = Result<Value, String>> + Send>> + Send + Sync>;

#[derive(Clone, Default, Serialize, Deserialize)]
struct Config {
    #[serde(default)]
    enabled: bool,
    /// This PC's room on the relay: random, not secret (phones find it by it).
    #[serde(default)]
    pc: String,
}

/// The relay that introduces phones to PCs (relay/ in this repo).
pub const RELAY: &str = "wss://mydj.seventhmc.com";
/// Pairing codes: 4 characters the relay sees (to find the PC), 6 it never does. No 0/O, 1/I/L.
const CODE_CHARS: &[u8] = b"23456789ABCDEFGHJKMNPQRSTUVWXYZ";

enum Out {
    Text(String),
    Audio(Arc<Vec<u8>>),
}

struct Client {
    tx: SyncSender<Out>,
    ip: IpAddr,
    /// Listening: 1 for full quality, 2 for data saver (half the sample rate, mono-safe).
    listen: u32,
    dropped: u64,
    /// A phone's link (not this PC's own audio tap). While any is connected the PC stays silent.
    phone: bool,
    /// What a phone said it is: Some(true) a remote for the PC's speakers, Some(false) the speaker
    /// itself. None until it says so (older phone apps never do).
    remote: Option<bool>,
}

pub struct Remote {
    handle: tauri::AppHandle,
    shared: Arc<Shared>,
    dispatch: Dispatch,
    dir: PathBuf,
    cfg: Mutex<Config>,
    key: Mutex<String>,
    listener: Mutex<Option<(Arc<AtomicBool>, Option<JoinHandle<()>>)>>,
    bind_error: Mutex<Option<String>>,
    clients: Mutex<HashMap<u64, Client>>,
    next_id: AtomicU64,
    conns: AtomicUsize,
    failures: Mutex<HashMap<IpAddr, Vec<Instant>>>,
    /// The desktop window's settings, handed to a phone when it connects.
    settings: Mutex<Value>,
    /// The 6-digit code a phone can trade for the key, and when it was made.
    code: Mutex<Option<(String, Instant)>>,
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

/// This PC, home networks, and VPN ranges (Tailscale and other carrier-grade NAT space).
fn private(ip: IpAddr) -> bool {
    match ip {
        IpAddr::V4(v4) => {
            let o = v4.octets();
            v4.is_loopback()
                || v4.is_private()
                || v4.is_link_local()
                || (o[0] == 100 && (o[1] & 0xC0) == 64) // 100.64.0.0/10
        }
        IpAddr::V6(v6) => {
            if let Some(v4) = v6.to_ipv4_mapped() {
                return private(IpAddr::V4(v4));
            }
            let s = v6.segments();
            v6.is_loopback() || (s[0] & 0xfe00) == 0xfc00 || (s[0] & 0xffc0) == 0xfe80
        }
    }
}

fn mime(path: &str) -> &'static str {
    match path.rsplit('.').next().unwrap_or("") {
        "html" => "text/html; charset=utf-8",
        "js" | "mjs" => "text/javascript; charset=utf-8",
        "css" => "text/css; charset=utf-8",
        "json" => "application/json",
        "svg" => "image/svg+xml",
        "png" => "image/png",
        "ico" => "image/x-icon",
        "woff2" => "font/woff2",
        "woff" => "font/woff",
        "webmanifest" => "application/manifest+json",
        _ => "application/octet-stream",
    }
}

impl Remote {
    pub fn new(handle: tauri::AppHandle, shared: Arc<Shared>, dispatch: Dispatch) -> Arc<Self> {
        let base = std::env::var_os("LOCALAPPDATA").map(PathBuf::from).unwrap_or_else(std::env::temp_dir);
        let dir = base.join("MyDJ");
        let cfg: Config = std::fs::read_to_string(dir.join("remote.json"))
            .ok()
            .and_then(|s| serde_json::from_str(&s).ok())
            .unwrap_or_default();
        let key = std::fs::read_to_string(dir.join("remote.key"))
            .ok()
            .map(|s| s.trim().to_string())
            .filter(|k| k.len() == 64 && k.bytes().all(|b| b.is_ascii_hexdigit()))
            .unwrap_or_default();
        let me = Arc::new(Remote {
            handle,
            shared,
            dispatch,
            dir,
            cfg: Mutex::new(cfg),
            key: Mutex::new(key),
            listener: Mutex::new(None),
            bind_error: Mutex::new(None),
            clients: Mutex::new(HashMap::new()),
            next_id: AtomicU64::new(1),
            conns: AtomicUsize::new(0),
            failures: Mutex::new(HashMap::new()),
            settings: Mutex::new(Value::Null),
            code: Mutex::new(None),
        });
        for name in EVENTS {
            let m = me.clone();
            let ev = name.to_string();
            me.handle.listen_any(*name, move |e| m.broadcast_event(&ev, e.payload()));
        }
        let m = me.clone();
        std::thread::Builder::new()
            .name("phone audio".into())
            .spawn(move || m.audio_loop())
            .expect("phone audio thread");
        me.apply();
        me
    }

    fn save(&self) -> Result<(), String> {
        std::fs::create_dir_all(&self.dir).map_err(|e| e.to_string())?;
        let cfg = self.cfg.lock().unwrap().clone();
        std::fs::write(self.dir.join("remote.json"), serde_json::to_vec_pretty(&cfg).unwrap())
            .map_err(|e| e.to_string())
    }

    /// This PC's room id and the secret that proves it owns the room (relay.key, beside remote.key).
    fn ensure_room(&self) -> Result<(String, String), String> {
        let mut cfg = self.cfg.lock().unwrap();
        if cfg.pc.len() != 32 {
            let mut b = [0u8; 16];
            getrandom::fill(&mut b).map_err(|e| format!("no secure random source: {e}"))?;
            cfg.pc = b.iter().map(|x| format!("{x:02x}")).collect();
            drop(cfg);
            self.save()?;
        } else {
            drop(cfg);
        }
        let path = self.dir.join("relay.key");
        let secret = match std::fs::read_to_string(&path) {
            Ok(s) if s.trim().len() == 64 => s.trim().to_string(),
            _ => {
                let s = new_key()?;
                std::fs::write(&path, &s).map_err(|e| e.to_string())?;
                s
            }
        };
        Ok((self.cfg.lock().unwrap().pc.clone(), secret))
    }

    /// What the desktop window needs to carry phones' links: the relay, the room and its
    /// secret, and the pairing key the phones prove they know. Empty while phone mode is off.
    pub fn link(&self) -> Result<Value, String> {
        if !self.cfg.lock().unwrap().enabled {
            return Ok(json!({ "enabled": false }));
        }
        let (pc, secret) = self.ensure_room()?;
        let relay = std::env::var("MYDJ_RELAY").unwrap_or_else(|_| RELAY.to_string());
        Ok(json!({ "enabled": true, "relay": relay, "pc": pc, "secret": secret, "key": self.ensure_key()? }))
    }

    fn ensure_key(&self) -> Result<String, String> {
        let mut k = self.key.lock().unwrap();
        if k.is_empty() {
            let fresh = new_key()?;
            std::fs::create_dir_all(&self.dir).map_err(|e| e.to_string())?;
            std::fs::write(self.dir.join("remote.key"), &fresh).map_err(|e| e.to_string())?;
            *k = fresh;
        }
        Ok(k.clone())
    }

    /// A new pairing key: every phone paired before must pair again, and is disconnected now.
    pub fn new_pairing(&self) -> Result<String, String> {
        self.key.lock().unwrap().clear();
        let _ = std::fs::remove_file(self.dir.join("remote.key"));
        self.clients.lock().unwrap().clear(); // dropping the senders closes each socket
        self.changed();
        self.ensure_key()
    }

    pub fn set_enabled(self: &Arc<Self>, on: bool) -> Result<(), String> {
        if on {
            self.ensure_key()?;
            self.ensure_room()?;
        }
        self.cfg.lock().unwrap().enabled = on;
        self.save()?;
        self.apply();
        Ok(())
    }

    fn apply(self: &Arc<Self>) {
        if let Some((stop, thread)) = self.listener.lock().unwrap().take() {
            stop.store(true, Ordering::SeqCst);
            if let Some(t) = thread {
                let _ = t.join();
            }
        }
        *self.bind_error.lock().unwrap() = None;
        if !self.cfg.lock().unwrap().enabled {
            self.clients.lock().unwrap().clear();
            self.changed();
            return;
        }
        if self.ensure_key().is_err() {
            *self.bind_error.lock().unwrap() = Some("No pairing key could be made".into());
            self.changed();
            return;
        }
        // This PC only. Phones reach it through the desktop window's encrypted link (lib/link),
        // never over the network directly.
        match TcpListener::bind(SocketAddr::new(IpAddr::V4(Ipv4Addr::LOCALHOST), PORT)) {
            Ok(l) => {
                let stop = Arc::new(AtomicBool::new(false));
                let (me, st) = (self.clone(), stop.clone());
                let thread = std::thread::Builder::new()
                    .name("phone server".into())
                    .spawn(move || me.accept_loop(l, st))
                    .ok();
                *self.listener.lock().unwrap() = Some((stop, thread));
            }
            Err(e) => *self.bind_error.lock().unwrap() = Some(format!("Could not listen on port {PORT}: {e}")),
        }
        self.changed();
    }

    /// For Settings: whether it is on, where a phone can reach it, the pairing key, who is in.
    pub fn state(&self) -> Value {
        let on = self.cfg.lock().unwrap().enabled;
        let clients: Vec<Value> = self
            .clients
            .lock()
            .unwrap()
            .values()
            .map(|c| json!({ "ip": c.ip.to_string(), "listening": c.listen > 0, "saver": c.listen == 2 }))
            .collect();
        json!({
            "enabled": on,
            "port": PORT,
            "key": if on { self.key.lock().unwrap().clone() } else { String::new() },
            "clients": clients,
            "listening": self.listening(),
            "phones": self.phones(),
            "pcMuted": self.shared.pc_mute.load(Ordering::SeqCst),
            "error": *self.bind_error.lock().unwrap(),
        })
    }

    /// A new 6-digit pairing code (the old one stops working), valid for CODE_LIFE.
    pub fn pair_code(&self) -> Result<Value, String> {
        let mut b = [0u8; 10];
        getrandom::fill(&mut b).map_err(|e| format!("no secure random source: {e}"))?;
        // 256 is not a multiple of 31: redraw the few bytes that would favour some characters.
        let mut code = String::new();
        for mut x in b {
            while x as usize >= 248 {
                let mut one = [0u8; 1];
                getrandom::fill(&mut one).map_err(|e| format!("no secure random source: {e}"))?;
                x = one[0];
            }
            code.push(CODE_CHARS[x as usize % CODE_CHARS.len()] as char);
        }
        *self.code.lock().unwrap() = Some((code.clone(), Instant::now()));
        Ok(json!({ "code": code, "lookup": &code[..4], "seconds": CODE_LIFE.as_secs() }))
    }

    /// Trade a pairing code for the key: once, before it expires.
    fn redeem(&self, code: &str) -> Option<String> {
        let mut slot = self.code.lock().unwrap();
        let ok = matches!(&*slot, Some((c, at)) if at.elapsed() < CODE_LIFE && same(c.as_bytes(), code.as_bytes()));
        if !ok {
            return None;
        }
        *slot = None;
        drop(slot);
        self.ensure_key().ok()
    }

    /// Phones that have the music. A phone used as a remote does not count.
    pub fn phones(&self) -> usize {
        self.clients.lock().unwrap().values().filter(|c| c.phone && c.remote != Some(true)).count()
    }

    pub fn listening(&self) -> bool {
        self.clients.lock().unwrap().values().any(|c| c.listen > 0)
    }

    pub fn set_settings(&self, v: Value) {
        *self.settings.lock().unwrap() = v;
    }

    pub fn settings(&self) -> Value {
        self.settings.lock().unwrap().clone()
    }

    pub fn set_pc_speakers(&self, on: bool) {
        // Never while a phone has the music: then it plays on the phone only.
        let on = on && self.phones() == 0;
        self.shared.pc_mute.store(!on, Ordering::SeqCst);
        self.changed();
    }

    /// Tell the desktop window and every phone that who is connected or listening changed.
    fn changed(&self) {
        let st = json!({ "listening": self.listening(), "phones": self.phones(), "pcMuted": self.shared.pc_mute.load(Ordering::SeqCst) });
        let _ = self.handle.emit("remote://changed", st.clone());
        self.broadcast_event("remote://changed", &st.to_string());
    }

    fn broadcast_event(&self, name: &str, payload: &str) {
        let clients = self.clients.lock().unwrap();
        if clients.is_empty() {
            return;
        }
        let msg = format!(r#"{{"t":"event","name":{},"payload":{}}}"#, json!(name), payload);
        for c in clients.values() {
            let _ = c.tx.try_send(Out::Text(msg.clone()));
        }
    }

    fn accept_loop(self: Arc<Self>, listener: TcpListener, stop: Arc<AtomicBool>) {
        if listener.set_nonblocking(true).is_err() {
            return;
        }
        while !stop.load(Ordering::SeqCst) {
            match listener.accept() {
                Ok((stream, peer)) => {
                    if !private(peer.ip()) {
                        continue; // closed without a word
                    }
                    if self.conns.fetch_add(1, Ordering::SeqCst) >= MAX_CONNS {
                        self.conns.fetch_sub(1, Ordering::SeqCst);
                        continue;
                    }
                    let me = self.clone();
                    let spawned = std::thread::Builder::new().name("phone conn".into()).spawn(move || {
                        me.serve(stream, peer.ip());
                        me.conns.fetch_sub(1, Ordering::SeqCst);
                    });
                    if spawned.is_err() {
                        self.conns.fetch_sub(1, Ordering::SeqCst);
                    }
                }
                Err(_) => std::thread::sleep(Duration::from_millis(80)),
            }
        }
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

    /// One connection: a WebSocket upgrade on /ws, otherwise a file of the UI.
    fn serve(self: &Arc<Self>, mut stream: TcpStream, ip: IpAddr) {
        let _ = stream.set_nonblocking(false);
        let _ = stream.set_read_timeout(Some(Duration::from_secs(10)));
        let _ = stream.set_write_timeout(Some(Duration::from_secs(10)));
        let _ = stream.set_nodelay(true);
        // Look at the request head without taking it, so the WebSocket handshake can read it.
        let mut buf = vec![0u8; MAX_HEAD];
        let started = Instant::now();
        let head_len = loop {
            let n = match stream.peek(&mut buf) {
                Ok(0) | Err(_) => return,
                Ok(n) => n,
            };
            if let Some(i) = buf[..n].windows(4).position(|w| w == b"\r\n\r\n") {
                break i + 4;
            }
            if n >= MAX_HEAD || started.elapsed() > Duration::from_secs(10) {
                return;
            }
            std::thread::sleep(Duration::from_millis(5));
        };
        let head = String::from_utf8_lossy(&buf[..head_len]).to_string();
        let mut lines = head.split("\r\n");
        let first = lines.next().unwrap_or("");
        let mut parts = first.split(' ');
        let (method, target) = (parts.next().unwrap_or(""), parts.next().unwrap_or(""));
        let path = target.split(['?', '#']).next().unwrap_or("/");
        let upgrade = lines.any(|l| {
            let l = l.to_ascii_lowercase();
            l.starts_with("upgrade:") && l.contains("websocket")
        });
        if path == "/ws" && upgrade {
            self.websocket(stream, ip);
            return;
        }
        let mut sink = vec![0u8; head_len];
        if stream.read_exact(&mut sink).is_err() {
            return;
        }
        if method != "GET" && method != "HEAD" {
            let _ = stream.write_all(b"HTTP/1.1 405 Method Not Allowed\r\nContent-Length: 0\r\nConnection: close\r\n\r\n");
            return;
        }
        let (code, body, kind, csp) = match self.asset(path) {
            Some((b, m, csp)) => (200, b, m, csp),
            None => (404, b"Not found".to_vec(), "text/plain".to_string(), None),
        };
        let cache = if kind.starts_with("text/html") || code != 200 {
            "no-store"
        } else if path.starts_with("/_app/immutable/") {
            "public, max-age=31536000, immutable"
        } else {
            "no-cache"
        };
        let mut h = format!(
            "HTTP/1.1 {code} {}\r\nContent-Type: {kind}\r\nContent-Length: {}\r\nCache-Control: {cache}\r\n\
             X-Content-Type-Options: nosniff\r\nX-Frame-Options: DENY\r\nReferrer-Policy: no-referrer\r\nConnection: close\r\n",
            if code == 200 { "OK" } else { "Not Found" },
            body.len()
        );
        if let Some(c) = csp {
            h.push_str(&format!("Content-Security-Policy: {c}\r\n"));
        }
        h.push_str("\r\n");
        let _ = stream.write_all(h.as_bytes());
        if method == "GET" {
            let _ = stream.write_all(&body);
        }
        let _ = stream.flush();
    }

    /// A file of the built UI: the one embedded in the app (or, in a dev build, the build folder).
    /// Paths with no file extension are app routes and get the page itself.
    fn asset(&self, path: &str) -> Option<(Vec<u8>, String, Option<String>)> {
        let p = path.trim_start_matches('/');
        if p.split('/').any(|seg| seg == ".." || seg.contains('\\')) {
            return None;
        }
        let p = if p.is_empty() || !p.rsplit('/').next().unwrap_or("").contains('.') { "index.html" } else { p };
        let a = self.handle.asset_resolver().get(p.to_string())?;
        let kind = if a.mime_type.is_empty() || a.mime_type == "application/octet-stream" {
            mime(p).to_string()
        } else {
            a.mime_type.clone()
        };
        let csp = if p.ends_with(".html") { a.csp_header.clone() } else { None };
        Some((a.bytes, kind, csp))
    }

    fn websocket(self: &Arc<Self>, stream: TcpStream, ip: IpAddr) {
        if self.locked_out(ip) {
            return;
        }
        // A page on another site could open a socket here too; only our own page may (its
        // Origin is this server). The key is still needed either way.
        let check = |req: &Request, resp: Response| -> Result<Response, ErrorResponse> {
            let host = req.headers().get("host").and_then(|h| h.to_str().ok()).unwrap_or("");
            let origin = req.headers().get("origin").and_then(|h| h.to_str().ok());
            let ok = match origin {
                None => true,
                // The desktop window (release and dev builds) carries the phones' link.
                Some("http://tauri.localhost") | Some("https://tauri.localhost") | Some("tauri://localhost") => true,
                Some("http://localhost:1420") if cfg!(debug_assertions) => true,
                Some(o) => o.strip_prefix("http://").or_else(|| o.strip_prefix("https://")) == Some(host),
            };
            if ok {
                Ok(resp)
            } else {
                let mut e = ErrorResponse::new(Some("origin refused".into()));
                *e.status_mut() = tungstenite::http::StatusCode::FORBIDDEN;
                Err(e)
            }
        };
        let Ok(mut ws) = tungstenite::accept_hdr(stream, check) else { return };
        // The first message must be the key.
        let _ = ws.get_mut().set_read_timeout(Some(AUTH_TIMEOUT));
        let first = match ws.read() {
            Ok(Message::Text(t)) => serde_json::from_str::<Value>(&t).unwrap_or(Value::Null),
            _ => return,
        };
        let field = |k: &str| first.get(k).and_then(Value::as_str).unwrap_or("").to_string();
        if field("t") == "pair" {
            // A new phone: the code from Settings buys the key, then this socket closes.
            let reply = match self.redeem(&field("code")) {
                Some(key) => json!({ "t": "paired", "ok": true, "key": key }),
                None => {
                    self.failed(ip);
                    json!({ "t": "paired", "ok": false })
                }
            };
            let _ = ws.send(Message::text(reply.to_string()));
            let _ = ws.close(None);
            let _ = ws.flush();
            return;
        }
        let authed = field("t") == "auth" && {
            let want = self.key.lock().unwrap().clone();
            !want.is_empty() && same(want.as_bytes(), field("key").as_bytes())
        };
        if !authed {
            self.failed(ip);
            let _ = ws.send(Message::text(r#"{"t":"auth","ok":false}"#));
            let _ = ws.close(None);
            let _ = ws.flush();
            return;
        }
        let (tx, rx) = mpsc::sync_channel::<Out>(QUEUE);
        let id = self.next_id.fetch_add(1, Ordering::SeqCst);
        {
            let mut cs = self.clients.lock().unwrap();
            if cs.len() >= MAX_CLIENTS {
                drop(cs);
                let _ = ws.send(Message::text(r#"{"t":"auth","ok":false,"full":true}"#));
                let _ = ws.close(None);
                return;
            }
            cs.insert(id, Client { tx: tx.clone(), ip, listen: 0, dropped: 0, phone: field("role") == "phone", remote: None });
        }
        let hello = json!({
            "t": "auth", "ok": true,
            "version": self.handle.package_info().version.to_string(),
            "settings": self.settings(),
            "rate": self.shared.out_rate.load(Ordering::SeqCst),
            "features": ["mode", "offline"],
        });
        if ws.send(Message::text(hello.to_string())).is_ok() {
            self.changed();
            self.session(&mut ws, id, tx, rx);
        }
        let was_listening = self.clients.lock().unwrap().remove(&id).map(|c| c.listen > 0).unwrap_or(false);
        let _ = ws.close(None);
        let _ = ws.flush();
        self.changed();
        if was_listening && !self.listening() {
            self.shared.tap_on.store(false, Ordering::SeqCst);
        }
    }

    /// The conversation with one phone: its calls in, events and audio out, on one thread.
    fn session(self: &Arc<Self>, ws: &mut WebSocket<TcpStream>, id: u64, tx: SyncSender<Out>, rx: Receiver<Out>) {
        let _ = ws.get_mut().set_read_timeout(Some(Duration::from_millis(4)));
        let mut last_heard = Instant::now();
        // Unless it is a remote, a connected phone has the music and the PC stays silent until every
        // such phone is gone and someone turns the speakers back on. A phone says which it is right
        // away; one that does not is an older app, and those always take the music.
        let joined = Instant::now();
        let mut settled = false;
        loop {
            if !settled && joined.elapsed() > MODE_WAIT {
                settled = true;
                let silent = self.clients.lock().unwrap().get(&id).is_some_and(|c| c.phone && c.remote.is_none());
                if silent {
                    self.shared.pc_mute.store(true, Ordering::SeqCst);
                    self.changed();
                }
            }
            match ws.read() {
                Ok(Message::Text(t)) => {
                    last_heard = Instant::now();
                    if let Ok(v) = serde_json::from_str::<Value>(&t) {
                        self.on_message(id, v, &tx);
                    }
                }
                Ok(Message::Close(_)) => return,
                Ok(_) => last_heard = Instant::now(),
                Err(tungstenite::Error::Io(e))
                    if matches!(e.kind(), std::io::ErrorKind::WouldBlock | std::io::ErrorKind::TimedOut) => {}
                Err(_) => return,
            }
            // The phone pings every few seconds; a silent one has lost its connection.
            if last_heard.elapsed() > Duration::from_secs(20) {
                return;
            }
            let mut wrote = false;
            loop {
                match rx.try_recv() {
                    Ok(Out::Text(s)) => {
                        if ws.write(Message::text(s)).is_err() {
                            return;
                        }
                        wrote = true;
                    }
                    Ok(Out::Audio(b)) => {
                        if ws.write(Message::binary(b.as_ref().clone())).is_err() {
                            return;
                        }
                        wrote = true;
                    }
                    Err(mpsc::TryRecvError::Empty) => break,
                    Err(mpsc::TryRecvError::Disconnected) => return, // a new pairing key, or turned off
                }
            }
            if wrote && ws.flush().is_err() {
                return;
            }
            if !self.clients.lock().unwrap().contains_key(&id) {
                return;
            }
        }
    }

    fn on_message(self: &Arc<Self>, id: u64, v: Value, tx: &SyncSender<Out>) {
        match v.get("t").and_then(Value::as_str) {
            Some("call") => {
                let call_id = v.get("id").cloned().unwrap_or(Value::Null);
                let cmd = v.get("cmd").and_then(Value::as_str).unwrap_or("").to_string();
                let args = v.get("args").cloned().unwrap_or(json!({}));
                let fut = (self.dispatch)(cmd, args);
                let tx = tx.clone();
                tauri::async_runtime::spawn(async move {
                    let msg = match fut.await {
                        Ok(data) => json!({ "t": "reply", "id": call_id, "ok": true, "data": data }),
                        Err(e) => json!({ "t": "reply", "id": call_id, "ok": false, "error": e }),
                    };
                    // A reply is never dropped for audio: wait for room, briefly.
                    let mut msg = Out::Text(msg.to_string());
                    for _ in 0..200 {
                        match tx.try_send(msg) {
                            Ok(()) => return,
                            Err(TrySendError::Full(m)) => {
                                msg = m;
                                tokio::time::sleep(Duration::from_millis(10)).await;
                            }
                            Err(TrySendError::Disconnected(_)) => return,
                        }
                    }
                });
            }
            Some("listen") => {
                let on = v.get("on").and_then(Value::as_bool).unwrap_or(false);
                let saver = v.get("saver").and_then(Value::as_bool).unwrap_or(false);
                if let Some(c) = self.clients.lock().unwrap().get_mut(&id) {
                    c.listen = if !on { 0 } else if saver { 2 } else { 1 };
                }
                // Music on the phone: the PC's speakers go quiet, and stay quiet until someone
                // turns them back on (a dropped phone must not blast the room at home).
                if on && v.get("pcOff").and_then(Value::as_bool).unwrap_or(true) {
                    self.shared.pc_mute.store(true, Ordering::SeqCst);
                }
                self.shared.tap_on.store(self.listening(), Ordering::SeqCst);
                self.changed();
            }
            Some("mode") => {
                let is_remote = v.get("remote").and_then(Value::as_bool).unwrap_or(false);
                match self.clients.lock().unwrap().get_mut(&id) {
                    Some(c) if c.phone => c.remote = Some(is_remote),
                    _ => return,
                }
                self.set_pc_speakers(is_remote);
            }
            Some("ping") => {
                let _ = tx.try_send(Out::Text(r#"{"t":"pong"}"#.into()));
            }
            _ => {}
        }
    }

    /// Takes the finished mix from the player's tap and sends it to every listening phone.
    /// Packet: "MDJ1", rate u32, set time f64 of the packet's last frame, then i16 stereo.
    fn audio_loop(self: Arc<Self>) {
        let mut tap: Option<rtrb::Consumer<f32>> = None;
        let mut tap_gen = u64::MAX;
        let mut acc: Vec<f32> = Vec::with_capacity(PACKET_FRAMES * 2);
        let mut half: Vec<f32> = Vec::with_capacity(PACKET_FRAMES);
        let mut halver = Halver::new();
        loop {
            std::thread::sleep(Duration::from_millis(8));
            if !self.shared.tap_on.load(Ordering::Relaxed) {
                acc.clear();
                continue;
            }
            let g = self.shared.tap_gen.load(Ordering::SeqCst);
            if g != tap_gen || tap.is_none() {
                tap = self.shared.tap.lock().unwrap().take();
                tap_gen = g;
                acc.clear();
            }
            let Some(t) = tap.as_mut() else { continue };
            while let Ok(s) = t.pop() {
                acc.push(s);
                if acc.len() < PACKET_FRAMES * 2 {
                    continue;
                }
                let rate = self.shared.out_rate.load(Ordering::Relaxed);
                // The tap is emptied every few ms, so the set clock is within a few ms of this frame.
                let t_end = self.shared.position();
                let (full, saver) = {
                    let cs = self.clients.lock().unwrap();
                    (cs.values().any(|c| c.listen == 1), cs.values().any(|c| c.listen == 2))
                };
                let full_pkt = full.then(|| Arc::new(packet(rate, t_end, &acc)));
                let saver_pkt = saver.then(|| {
                    half.clear();
                    halver.run(&acc, &mut half);
                    Arc::new(packet(rate / 2, t_end, &half))
                });
                let mut cs = self.clients.lock().unwrap();
                for c in cs.values_mut() {
                    let pkt = match c.listen {
                        1 => full_pkt.clone(),
                        2 => saver_pkt.clone(),
                        _ => None,
                    };
                    if let Some(p) = pkt {
                        if c.tx.try_send(Out::Audio(p)).is_err() {
                            c.dropped += 1; // the link is slower than the music: the phone hears a gap
                        }
                    }
                }
                drop(cs);
                acc.clear();
            }
        }
    }
}

/// Data saver: half the sample rate. A windowed-sinc half-band low-pass first, so nothing above
/// the new limit folds back as noise.
struct Halver {
    taps: Vec<f32>,
    hist: Vec<[f32; 2]>,
    pos: usize,
    odd: bool,
}

impl Halver {
    const N: usize = 31;

    fn new() -> Self {
        let m = (Self::N / 2) as f32;
        let taps: Vec<f32> = (0..Self::N)
            .map(|i| {
                let n = i as f32 - m;
                let sinc = if n == 0.0 { 0.5 } else { (std::f32::consts::FRAC_PI_2 * n).sin() / (std::f32::consts::PI * n) };
                let w = 0.42 - 0.5 * (std::f32::consts::TAU * i as f32 / (Self::N - 1) as f32).cos()
                    + 0.08 * (2.0 * std::f32::consts::TAU * i as f32 / (Self::N - 1) as f32).cos();
                sinc * w
            })
            .collect();
        let sum: f32 = taps.iter().sum();
        Halver { taps: taps.iter().map(|t| t / sum).collect(), hist: vec![[0.0; 2]; Self::N], pos: 0, odd: false }
    }

    fn run(&mut self, input: &[f32], out: &mut Vec<f32>) {
        for f in input.chunks_exact(2) {
            self.hist[self.pos] = [f[0], f[1]];
            self.pos = (self.pos + 1) % Self::N;
            self.odd = !self.odd;
            if self.odd {
                continue;
            }
            let (mut l, mut r) = (0.0, 0.0);
            for (k, t) in self.taps.iter().enumerate() {
                let h = self.hist[(self.pos + k) % Self::N];
                l += h[0] * t;
                r += h[1] * t;
            }
            out.push(l);
            out.push(r);
        }
    }
}

fn packet(rate: u32, t_end: f64, samples: &[f32]) -> Vec<u8> {
    let mut b = Vec::with_capacity(16 + samples.len() * 2);
    b.extend_from_slice(b"MDJ1");
    b.extend_from_slice(&rate.to_le_bytes());
    b.extend_from_slice(&t_end.to_le_bytes());
    for &s in samples {
        let v = (s.clamp(-1.0, 1.0) * 32767.0).round() as i16;
        b.extend_from_slice(&v.to_le_bytes());
    }
    b
}

/// The UI commands a phone may run, as lib.rs names them. Anything else is refused.
pub const PHONE_COMMANDS: &[&str] = &[
    "ai_call", "engine_setup", "play_from", "stop", "pause", "fx_set", "player_state", "player_bands",
    "tts_key_has", "voice_say", "voice_prepare", "voice_play", "voice_drop", "voice_duck",
    "sfx_load", "sfx_play", "remote_settings", "remote_pc_speakers", "app_version", "remote_pc_volume",
];

/// The engine commands a phone may run. Anything else stays at the PC: what installs, or reads and
/// writes files anywhere (deck files, transition videos).
pub const PHONE_AI: &[&str] = &[
    "ping", "library.scan", "library.analyze", "library.genres", "set.plan", "set.state", "set.fine", "set.request", "set.append",
    "set.focus", "set.saved", "set.clear", "move.rate", "move.note", "move.noted", "sfx.list", "voice.list",
    "fetch", "fetch.cancel", "youtube.search", "youtube.list", "soundcloud.search",
    "offline.make", "offline.list", "offline.read", "offline.drop", "offline.cancel",
];

/// The folders with music on this PC: the ones in its settings, and where downloads go.
fn music_folders(settings: &Value) -> Vec<String> {
    let mut out: Vec<String> = settings.get("folders").and_then(Value::as_array).into_iter().flatten()
        .chain(settings.get("getFolder"))
        .filter_map(Value::as_str).filter(|f| !f.trim().is_empty()).map(str::to_string).collect();
    // The engine's own download folder (ytsource.default_library).
    let own = std::env::var_os("LOCALAPPDATA")
        .and_then(|d| std::fs::read_to_string(PathBuf::from(d).join("MyDJ").join("settings.json")).ok())
        .and_then(|s| serde_json::from_str::<Value>(&s).ok())
        .and_then(|v| v.get("library").and_then(Value::as_str).map(PathBuf::from))
        .or_else(|| std::env::home_dir().map(|h| h.join("Music").join("MyDJ")));
    out.extend(own.map(|p| p.to_string_lossy().into_owned()));
    out
}

/// Whether a path is one of these folders or lies in one. Compared as text: nothing is opened.
fn inside(path: &str, folders: &[String]) -> bool {
    let plain = |p: &str| if cfg!(windows) { p.replace('/', "\\").to_lowercase() } else { p.to_string() };
    let sep = if cfg!(windows) { '\\' } else { '/' };
    let p = plain(path);
    !p.split(sep).any(|part| part == "..")
        && folders.iter().any(|f| {
            let f = plain(f);
            let f = f.trim_end_matches(sep);
            !f.is_empty() && p.strip_prefix(f).is_some_and(|rest| rest.is_empty() || rest.starts_with(sep))
        })
}

/// Check an engine command from a phone against the PC's settings, and give the arguments to run
/// it with. A phone can name only songs and folders of the PC's own library.
pub fn phone_ai(settings: &Value, cmd: &str, mut args: Value) -> Result<Value, String> {
    if !PHONE_AI.contains(&cmd) {
        return Err("That works only on the PC".into());
    }
    let strings = |v: &Value| -> Option<Vec<String>> {
        v.as_array()?.iter().map(|x| x.as_str().map(str::to_string)).collect()
    };
    match cmd {
        "library.scan" => {
            let mine = settings.get("folders").and_then(strings).ok_or("MyDJ on the PC is still starting")?;
            let all = music_folders(settings);
            // Always with the PC's own folders: a scan also clears what the engine no longer needs.
            let mut list = mine;
            for f in args.get("folders").and_then(strings).unwrap_or_default() {
                if inside(&f, &all) && !list.contains(&f) {
                    list.push(f);
                }
            }
            args = json!({ "folders": list });
        }
        "library.analyze" | "library.genres" | "set.plan" | "set.append" | "set.request" => {
            let songs = match cmd {
                "set.request" => args.get("path").and_then(Value::as_str).map(|p| vec![p.to_string()]),
                _ => args.get("paths").and_then(strings),
            }
            .ok_or("bad arguments")?;
            let all = music_folders(settings);
            if !songs.iter().all(|p| inside(p, &all)) {
                return Err("That song is not in a folder of MyDJ on the PC".into());
            }
        }
        "fetch" => match args.get("to") {
            None | Some(Value::Null) => {}
            Some(Value::String(t)) if t.is_empty() || inside(t, &music_folders(settings)) => {}
            _ => return Err("Pick a folder that is already in MyDJ on the PC".into()),
        },
        _ => {}
    }
    // The PC owner's YouTube sign-in stays at the PC: "youtube.signin" is not a phone command, and
    // nothing a phone asks for uses it.
    if matches!(cmd, "fetch" | "youtube.search" | "youtube.list") {
        args.as_object_mut().ok_or("bad arguments")?.insert("signin".into(), Value::Bool(false));
    }
    Ok(args)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_private_peers() {
        for ok in ["127.0.0.1", "192.168.1.20", "10.0.0.5", "172.20.1.1", "100.101.102.103", "::1", "fd7a:115c:a1e0::1"] {
            assert!(private(ok.parse().unwrap()), "{ok}");
        }
        for bad in ["8.8.8.8", "100.128.0.1", "172.32.0.1", "2001:4860::8888", "1.1.1.1"] {
            assert!(!private(bad.parse().unwrap()), "{bad}");
        }
    }

    #[test]
    fn packet_layout() {
        let p = packet(48_000, 12.5, &[0.0, 1.0, -1.0, 2.0]);
        assert_eq!(&p[..4], b"MDJ1");
        assert_eq!(u32::from_le_bytes(p[4..8].try_into().unwrap()), 48_000);
        assert_eq!(f64::from_le_bytes(p[8..16].try_into().unwrap()), 12.5);
        let s: Vec<i16> = p[16..].chunks_exact(2).map(|b| i16::from_le_bytes([b[0], b[1]])).collect();
        assert_eq!(s, vec![0, 32767, -32767, 32767]);
    }

    #[test]
    fn data_saver_halves_and_keeps_level() {
        let mut h = Halver::new();
        let input: Vec<f32> = (0..4096).flat_map(|_| [0.5f32, -0.5]).collect();
        let mut out = Vec::new();
        h.run(&input, &mut out);
        assert_eq!(out.len(), input.len() / 2);
        let tail = &out[out.len() - 20..];
        for f in tail.chunks_exact(2) {
            assert!((f[0] - 0.5).abs() < 1e-3 && (f[1] + 0.5).abs() < 1e-3, "{f:?}");
        }
        // a tone near the old Nyquist is gone after halving
        let hi: Vec<f32> = (0..4096).flat_map(|i| { let v = if i % 2 == 0 { 0.5 } else { -0.5 }; [v, v] }).collect();
        let mut out2 = Vec::new();
        h.run(&hi, &mut out2);
        let peak = out2[200..].iter().fold(0f32, |m, v| m.max(v.abs()));
        assert!(peak < 0.01, "{peak}");
    }

    #[test]
    fn phones_stay_in_the_music_folders() {
        let root = if cfg!(windows) { "D:\\Music" } else { "/Music" };
        let sep = if cfg!(windows) { "\\" } else { "/" };
        let at = |p: &[&str]| format!("{root}{sep}{}", p.join(sep));
        let s = json!({ "folders": [root], "getFolder": "" });
        let song = at(&["Party", "a.mp3"]);
        for cmd in ["set.plan", "library.analyze", "set.append"] {
            assert!(phone_ai(&s, cmd, json!({ "paths": [song] })).is_ok());
            for bad in [at(&["..", "x.mp3"]), format!("{root}2{sep}a.mp3"), "C:\\x.mp3".into(), "\\\\host\\share\\a.mp3".into()] {
                assert!(phone_ai(&s, cmd, json!({ "paths": [song, bad] })).is_err(), "{bad}");
            }
            assert!(phone_ai(&s, cmd, json!({ "paths": [1] })).is_err());
            assert!(phone_ai(&s, cmd, json!({})).is_err());
        }
        assert!(phone_ai(&s, "set.request", json!({ "path": song })).is_ok());
        assert!(phone_ai(&s, "set.request", json!({ "path": "C:\\x.mp3" })).is_err());
        // A scan always covers the PC's folders, and drops the ones the phone made up.
        let sub = at(&["New"]);
        let got = phone_ai(&s, "library.scan", json!({ "folders": ["C:\\", sub] })).unwrap();
        assert_eq!(got, json!({ "folders": [root, sub] }));
        assert!(phone_ai(&Value::Null, "library.scan", json!({ "folders": [root] })).is_err());
        for ok in [json!({}), json!({ "to": null }), json!({ "to": "" }), json!({ "to": sub })] {
            assert!(phone_ai(&s, "fetch", ok.clone()).is_ok(), "{ok}");
        }
        for bad in [json!({ "to": "C:\\Windows" }), json!({ "to": [root] })] {
            assert!(phone_ai(&s, "fetch", bad.clone()).is_err(), "{bad}");
        }
        // The YouTube sign-in: a phone cannot read or change it, or have it used.
        assert!(phone_ai(&s, "youtube.signin", json!({})).is_err());
        assert!(phone_ai(&s, "youtube.signin", json!({ "browser": "firefox" })).is_err());
        for cmd in ["fetch", "youtube.search", "youtube.list"] {
            assert_eq!(phone_ai(&s, cmd, json!({ "signin": true })).unwrap()["signin"], json!(false));
            assert!(phone_ai(&s, cmd, json!([1])).is_err());
        }
        for cmd in ["clip.finish", "clip.write", "deck.export", "deck.import", "deck.cancel", "update.fetch", "engine.reload", "made.up"] {
            assert!(phone_ai(&s, cmd, json!({})).is_err(), "{cmd}");
        }
    }

    #[test]
    fn keys_compare_exactly() {
        assert!(same(b"abc", b"abc"));
        assert!(!same(b"abc", b"abd"));
        assert!(!same(b"abc", b"ab"));
    }
}
