// Phone mode: this page runs on a phone (mydj.seventhmc.com, or the MyDJ Phone app).
//
// The UI is the same app as on the PC. Its calls to the Rust core go to the user's own PC over an
// encrypted WebRTC data channel instead of Tauri's bridge, the PC's events come back the same way,
// and the mix arrives as an Opus audio track. The PC does all the work. The relay only introduces
// the two; see lib/link/proto.ts for why it can neither listen in nor pose as either side.

import { sound } from "./phoneSound.svelte";
import { mockIPC } from "@tauri-apps/api/mocks";
import { emit } from "@tauri-apps/api/event";
import { LINK_VERSION, hmac, musicOpus, sendFramed, sign, same, unframer } from "./link/proto";

const LINK = "mydj.link";
const PREFS = "mydj.phone";
const PING_MS = 5000;
/** The server that introduces phones to PCs. The phone app carries the UI itself and only uses this. */
const RELAY = "wss://mydj.seventhmc.com";
const CODE = /^[23456789ABCDEFGHJKMNPQRSTUVWXYZ]{10}$/;
/** Seconds the PC adds before the mix leaves it (its jitter buffer, phone-tap.js). */
const PC_SIDE_S = 0.35;
/** Seconds of sound this phone keeps in hand. */
const BUFFER_S = 1;

type Pending = { resolve: (v: unknown) => void; reject: (e: unknown) => void };
type Saved = { pc: string; key: string };

/** True when this page is not inside the desktop app. */
export const onPhone: boolean = typeof window !== "undefined"
  && !("__TAURI_INTERNALS__" in window)
  && (!import.meta.env.DEV || new URLSearchParams(location.search).has("phone"));

class PhoneLink {
  status = $state<"pair" | "connecting" | "offline" | "live" | "lost" | "old">("connecting");
  listening = $state(false);
  saver = $state(false);
  /** listen: the music plays on this phone. remote: it plays on the PC and this phone controls it. */
  mode = $state<"listen" | "remote">("listen");
  /** The mode is changing hands: both sides sound for a moment. */
  switching = $state(false);
  /** The PC's own volume, for Remote. */
  pcVolume = $state(0.8);
  /** What the PC's MyDJ can do for a phone (older versions send nothing). */
  features: string[] = [];
  /** A saved deck is playing here: a PC that connects must not start the live set over it. */
  hold = false;
  pcMuted = $state(false);
  /** Stop was pressed: do not start the music again by ourselves on the next reconnect. */
  private userStopped = false;
  private audioStats = { recv: 0, concealed: 0, lost: 0, jitter: 0 };
  private statTick = 0;
  /** Frames over 100 ms since the last report: the screen was too busy. */
  slowFrames = 0;
  /** Seconds the sound here runs behind the PC (the deck draws the playhead that far back). */
  lag = $state(0);
  version = $state("");
  /** Over the relay instead of direct: only for networks that block direct links. */
  relayed = $state(false);

  private saved: Saved | null = null;
  private relayWs: WebSocket | null = null;
  private peer: RTCPeerConnection | null = null;
  private dc: RTCDataChannel | null = null;
  private stream: MediaStream | null = null;
  private audio: HTMLAudioElement | null = null;
  volume = 0.8;
  private nonce = "";
  private secret = "";
  private how: "key" | "pair" = "key";
  private lookup = "";
  private nextId = 1;
  private pending = new Map<number, Pending>();
  private retry = 0;
  private retryTimer: ReturnType<typeof setTimeout> | undefined;
  private pinger: ReturnType<typeof setInterval> | undefined;
  private stats: ReturnType<typeof setInterval> | undefined;
  private everLive = false;
  private onBack: (() => void) | null = null;
  private booted: (() => void) | null = null;
  private pairDone: ((err: string) => void) | null = null;
  /** The pairing that worked before a new code was typed: a code that fails must not lose it. */
  private before: Saved | null = null;
  private pairTimer: ReturnType<typeof setTimeout> | undefined;
  /** A typed code is being tried. */
  pairing = $state(false);

  private get relayBase(): string {
    const q = new URLSearchParams(location.search).get("relay");
    if (q) return q.replace(/^http/, "ws");
    // On the relay's own site (or a local test copy of it) the page and the server are one origin.
    const sameOrigin = location.hostname === "mydj.seventhmc.com" || location.port === "8787";
    return sameOrigin ? location.origin.replace(/^http/, "ws") : RELAY;
  }

  /** Set up the bridge. Resolves once the PC let this phone in (after pairing, if needed). */
  install(): Promise<void> {
    // Count frames that took over 100 ms while the page is visible (for the diagnostics).
    let last = 0;
    const frame = (now: number) => {
      if (document.visibilityState === "visible" && last && now - last > 100 && now - last < 2000) this.slowFrames++;
      last = document.visibilityState === "visible" ? now : 0;
      requestAnimationFrame(frame);
    };
    requestAnimationFrame(frame);
    try {
      const p = JSON.parse(localStorage.getItem(PREFS) ?? "{}");
      this.saver = !!p.saver;
      if (p.mode === "remote") this.mode = "remote";
      if (typeof p.volume === "number") this.volume = p.volume;
    } catch { /* defaults */ }
    try {
      const s = JSON.parse(localStorage.getItem(LINK) ?? "null");
      if (s && /^[0-9a-f]{32}$/.test(s.pc) && /^[0-9a-f]{64}$/.test(s.key)) this.saved = s;
    } catch { /* not paired */ }
    mockIPC((cmd, args) => this.handle(cmd, args as Record<string, unknown>), { shouldMockEvents: true });
    const ready = new Promise<void>((res) => { this.booted = res; });
    if (this.saved) this.connect("key");
    else this.status = "pair";
    return ready;
  }

  /** Called after a lost link comes back, so the app can catch up with the set. */
  whenBack(cb: () => void) { this.onBack = cb; }

  /** The code from the PC's Settings. Resolves to an error message, or "" once paired. */
  async pair(input: string): Promise<string> {
    const code = input.toUpperCase().replace(/[^0-9A-Z]/g, "");
    if (!CODE.test(code)) return "Type all 10 characters shown on the PC";
    const lookup = code.slice(0, 4);
    const base = this.relayBase.replace(/^ws/, "http");
    const r = await fetch(`${base}/api/pair`, { method: "POST", body: JSON.stringify({ lookup }) })
      .then((r) => r.json()).catch(() => ({ error: "Cannot reach mydj.seventhmc.com. Check the phone's internet." }));
    if (!r.pc) return r.error ?? "No PC is showing that code";
    if (this.saved?.key) this.before = this.saved;
    this.saved = { pc: r.pc, key: "" };
    this.secret = code;
    this.lookup = lookup;
    this.pairing = true;
    clearTimeout(this.pairTimer);
    this.pairTimer = setTimeout(() => this.pairFailed("The PC did not answer. Check that MyDJ is open there, then try a new code"), 30_000);
    return new Promise((res) => {
      this.pairDone = res;
      this.connect("pair");
    });
  }

  private pairFailed(why: string) {
    if (!this.pairing) return;
    this.pairEnd(why);
    this.teardown();
    this.saved = this.before;
    this.before = null;
    if (this.saved) this.connect("key");
    else this.status = "pair";
  }

  private pairEnd(err: string) {
    clearTimeout(this.pairTimer);
    this.pairing = false;
    this.pairDone?.(err);
    this.pairDone = null;
  }

  /** Forget this PC (Settings, or the PC signed every phone out). */
  forget() {
    localStorage.removeItem(LINK);
    this.saved = null;
    this.teardown();
    this.status = "pair";
  }

  private teardown() {
    clearTimeout(this.retryTimer);
    clearInterval(this.pinger);
    clearInterval(this.stats);
    for (const p of this.pending.values()) p.reject("Lost the link to the PC");
    this.pending.clear();
    const [ws, peer] = [this.relayWs, this.peer];
    this.relayWs = null;
    this.peer = null;
    this.dc = null;
    try { ws?.close(); } catch { /* closed */ }
    try { peer?.close(); } catch { /* closed */ }
  }

  private connect(mode: "key" | "pair") {
    this.teardown();
    if (!this.saved) return;
    this.how = mode;
    if (mode === "key") this.secret = this.saved.key;
    if (this.status !== "live") this.status = this.everLive ? "lost" : "connecting";
    const ws = new WebSocket(`${this.relayBase}/ws/phone?id=${this.saved.pc}`);
    this.relayWs = ws;
    ws.onmessage = (e) => void this.onRelay(JSON.parse(e.data));
    ws.onclose = () => {
      // Once the direct link is up the relay is not needed; before that, try again.
      if (this.relayWs === ws && this.dc?.readyState !== "open") this.again();
    };
  }

  private again() {
    if (this.status === "pair") return;
    this.status = this.everLive ? "lost" : this.status === "offline" ? "offline" : "connecting";
    clearTimeout(this.retryTimer);
    this.retry++;
    this.retryTimer = setTimeout(() => this.connect(this.how), Math.min(10_000, 500 * 2 ** Math.min(this.retry, 5)));
  }

  private toRelay(m: unknown) {
    if (this.relayWs?.readyState === WebSocket.OPEN) this.relayWs.send(JSON.stringify(m));
  }

  private async onRelay(m: any) {
    if (m.t === "online") {
      this.toRelay({ t: "hi", v: LINK_VERSION, mode: this.how, lookup: this.how === "pair" ? this.lookup : undefined });
    } else if (m.t === "offline") {
      if (this.pairing) this.pairFailed("That PC went offline. Open MyDJ there and try a new code");
      else if (this.dc?.readyState !== "open") this.status = "offline";
    } else if (m.t === "refused") {
      this.teardown();
      if (m.why === "version") { this.pairEnd("MyDJ on that PC needs an update first"); this.status = "old"; return; }
      if (this.pairing) { this.pairFailed("That code did not work. Make a new one on the PC and try again"); return; }
      this.forget(); // the PC signed this phone out
    } else if (m.t === "challenge") {
      this.nonce = String(m.n);
      this.peer?.close();
      const peer = new RTCPeerConnection({ iceServers: m.ice ?? [] });
      this.peer = peer;
      peer.onicecandidate = (e) => { if (e.candidate) this.toRelay({ t: "cand", c: e.candidate.toJSON() }); };
      peer.ontrack = (e) => {
        this.stream = e.streams[0] ?? new MediaStream([e.track]);
        // Music, not a call: a full second of buffer. With the screen off Android lets Wi-Fi doze
        // between packets (no lock prevents that from Android 14), and this rides it out.
        try { (e.receiver as RTCRtpReceiver & { jitterBufferTarget?: number }).jitterBufferTarget = BUFFER_S * 1000; } catch { /* older */ }
        if (this.audio) this.audio.srcObject = this.stream;
        if (this.audio && this.listening) sound.live(this.audio, this.stream);
      };
      peer.ondatachannel = (e) => this.onChannel(e.channel);
      peer.onconnectionstatechange = () => {
        if (this.peer !== peer) return;
        if (peer.connectionState === "failed" || peer.connectionState === "disconnected" && !this.dc) this.again();
      };
      this.toRelay({ t: "proof", p: await hmac(this.secret, `proof|${this.nonce}`) });
    } else if (m.t === "offer" && this.peer) {
      // The PC signed its encryption fingerprint with the key: anything else is not our PC.
      const ok = typeof m.sdp === "string" && same(await sign(this.secret, "offer", this.nonce, m.sdp).catch(() => ""), String(m.sig ?? ""));
      if (!ok) { this.teardown(); this.again(); return; }
      await this.peer.setRemoteDescription({ type: "offer", sdp: m.sdp });
      const ans = await this.peer.createAnswer();
      const sdp = musicOpus(ans.sdp!, 128);
      await this.peer.setLocalDescription({ type: "answer", sdp });
      this.toRelay({ t: "answer", sdp, sig: await sign(this.secret, "answer", this.nonce, sdp) });
    } else if (m.t === "cand" && this.peer && m.c) {
      await this.peer.addIceCandidate(m.c).catch(() => {});
    }
  }

  private onChannel(dc: RTCDataChannel) {
    this.dc = dc;
    const un = unframer((text) => this.onText(text));
    dc.onmessage = (e) => { if (typeof e.data === "string") un(e.data); };
    dc.onclose = () => {
      if (this.dc !== dc) return;
      this.dc = null;
      clearInterval(this.pinger);
      for (const p of this.pending.values()) p.reject("Lost the link to the PC");
      this.pending.clear();
      this.again();
    };
    clearInterval(this.pinger);
    this.pinger = setInterval(() => this.send({ t: "ping" }), PING_MS);
  }

  private onText(text: string) {
    let msg: any;
    try { msg = JSON.parse(text); } catch { return; }
    if (msg.t === "paired") {
      this.saved = { pc: String(msg.pc), key: String(msg.key) };
      localStorage.setItem(LINK, JSON.stringify(this.saved));
      this.how = "key";
      this.secret = this.saved.key;
    } else if (msg.t === "auth") {
      if (!msg.ok) { this.forget(); return; }
      const back = this.everLive;
      this.everLive = true;
      this.retry = 0;
      this.status = "live";
      this.version = msg.version ?? "";
      this.features = Array.isArray(msg.features) ? msg.features : [];
      if (typeof msg.settings?.volume === "number") this.pcVolume = msg.settings.volume;
      // An older PC cannot keep its speakers on for a phone.
      if (this.mode === "remote" && !this.features.includes("mode")) this.mode = "listen";
      this.sayMode();
      this.seedSettings(msg.settings);
      this.watchStats();
      if (this.listening) this.send({ t: "listen", on: true, saver: this.saver });
      // Connected means the music is here: the PC has gone silent. Start playing on our own,
      // unless the user stopped it. (A browser may refuse sound before a tap: then the button.)
      else if (!this.userStopped && !this.hold && this.mode === "listen") void this.listen(true).catch(() => {});
      this.before = null;
      this.pairEnd("");
      this.booted?.();
      this.booted = null;
      if (back) this.onBack?.();
    } else if (msg.t === "reply") {
      const p = this.pending.get(msg.id);
      if (!p) return;
      this.pending.delete(msg.id);
      if (msg.ok) p.resolve(msg.data); else p.reject(msg.error);
    } else if (msg.t === "event") {
      this.onEvent(msg.name, msg.payload);
    }
  }

  /** How far behind the PC the sound here is: the PC's buffer, the network, the phone's buffer. */
  private watchStats() {
    clearInterval(this.stats);
    this.stats = setInterval(async () => {
      if (!this.peer || !this.listening) return;
      const r = await this.peer.getStats().catch(() => null);
      if (!r) return;
      let jb = 0, rtt = 0, relayed = false;
      r.forEach((s: any) => {
        if (s.type === "inbound-rtp" && s.kind === "audio") {
          if (s.jitterBufferEmittedCount > 0) jb = s.jitterBufferDelay / s.jitterBufferEmittedCount;
          this.audioStats = { recv: s.totalSamplesReceived ?? 0, concealed: s.concealedSamples ?? 0, lost: s.packetsLost ?? 0, jitter: s.jitter ?? 0 };
        }
        if (s.type === "candidate-pair" && s.nominated && s.state === "succeeded") {
          rtt = s.currentRoundTripTime ?? 0;
          const local = r.get(s.localCandidateId) as any;
          relayed = local?.candidateType === "relay";
        }
      });
      const lag = Math.max(0, Math.min(3, PC_SIDE_S + jb + rtt / 2));
      // Every 5 s: tell the PC how the sound is doing here, so a stutter can be traced.
      if (++this.statTick % 5 === 0) {
        const a = this.audioStats;
        this.send({ t: "diag", concealedPct: a.recv ? Math.round((a.concealed / a.recv) * 1000) / 10 : 0, lost: a.lost,
          jitterMs: Math.round(a.jitter * 1000), bufferMs: Math.round(jb * 1000), rttMs: Math.round(rtt * 1000), relayed,
          slowFrames: this.slowFrames, saver: this.saver });
        this.slowFrames = 0;
      }
      this.lag += (lag - this.lag) * 0.3;
      this.relayed = relayed;
    }, 1000);
  }

  /** The phone keeps its own settings (theme, mood, voice, layout...): the PC's are only the
   *  starting point on the first pairing. After that only the music data follows the PC, so a
   *  restart or a reconnect never puts a setting back. */
  private seedSettings(desk: unknown) {
    if (!desk || typeof desk !== "object") return;
    let mine: Record<string, unknown> | null = null;
    try { mine = JSON.parse(localStorage.getItem("mydj.settings") ?? "null"); } catch { /* none */ }
    const d = desk as Record<string, unknown>;
    if (!mine || typeof mine !== "object" || !Object.keys(mine).length) {
      localStorage.setItem("mydj.settings", JSON.stringify(d));
      return;
    }
    const shared: Record<string, unknown> = {};
    for (const k of ["folders", "playlists", "songGenre"]) if (k in d) shared[k] = d[k];
    localStorage.setItem("mydj.settings", JSON.stringify({ ...mine, ...shared }));
  }

  private send(m: unknown) {
    if (this.dc?.readyState === "open") sendFramed(this.dc, JSON.stringify(m));
  }

  private call(cmd: string, args: Record<string, unknown>): Promise<unknown> {
    return new Promise((resolve, reject) => {
      if (this.dc?.readyState !== "open" || this.status !== "live") {
        reject("Not connected to the PC");
        return;
      }
      const id = this.nextId++;
      this.pending.set(id, { resolve, reject });
      this.send({ t: "call", id, cmd, args });
    });
  }

  private onEvent(name: string, payload: any) {
    if (name === "remote://changed") {
      this.pcMuted = !!payload?.pcMuted;
      return;
    }
    void emit(name, payload);
  }

  /** Every Rust command the UI makes comes through here. */
  private async handle(cmd: string, args: Record<string, unknown>): Promise<unknown> {
    switch (cmd) {
      case "set_volume":
        this.volume = Math.max(0, Math.min(1, Number(args.volume ?? 0.8)));
        this.level(this.volume);
        this.savePrefs();
        return null;
      case "audio_devices": return [];
      case "audio_device": return null;
      case "remote_settings_push": return null; // the PC's settings are the PC's to keep
      case "remote_state":
        return { enabled: true, phone: true, port: 0, key: "", error: null, clients: [], listening: this.listening, pcMuted: this.pcMuted };
      case "remote_link": return { enabled: false };
      case "addons_state":
        return { folder: "", port: 0, addons: [], listen: "", allow: [], bound: [], errors: [], activity: [] };
      case "plugin:app|version": return this.version || "0.0.0";
      case "plugin:opener|open_url": window.open(String(args.url), "_blank", "noopener"); return null;
      case "plugin:dialog|open":
      case "plugin:dialog|save":
        throw "Pick folders and files on the PC";
    }
    return this.call(cmd, args);
  }

  private savePrefs() {
    localStorage.setItem(PREFS, JSON.stringify({ saver: this.saver, volume: this.volume, mode: this.mode }));
  }

  /** Play the set on this phone. Run it from a tap: phones only start sound from one. */
  async listen(on: boolean, byUser = false) {
    if (byUser) this.userStopped = !on;
    if (on) {
      if (!this.audio) {
        this.audio = new Audio();
        this.audio.setAttribute("playsinline", "");
        this.audio.autoplay = true;
      }
      this.audio.volume = this.volume;
      if (this.stream) this.audio.srcObject = this.stream;
      await this.audio.play();
      sound.live(this.audio, this.stream);
      // The Android app has its own media session (phoneMedia.svelte.ts); this is for browsers.
      if ("mediaSession" in navigator && !("MyDJApp" in window)) {
        navigator.mediaSession.metadata = new MediaMetadata({ title: "MyDJ", artist: "Playing from your PC" });
      }
    } else {
      sound.live(null, null);
      this.audio?.pause();
    }
    this.listening = on;
    this.lag = 0;
    this.send({ t: "listen", on, saver: this.saver });
    // In the MyDJ Phone app: keep playing with the screen off (a media notification shows).
    (window as unknown as { MyDJApp?: { playing(on: boolean): void } }).MyDJApp?.playing(on);
  }

  setSaver(on: boolean) {
    this.saver = on;
    this.savePrefs();
    if (this.listening) this.send({ t: "listen", on: true, saver: on });
  }

  private sayMode() {
    if (this.features.includes("mode")) this.send({ t: "mode", remote: this.mode === "remote" });
  }

  /** Move the music between this phone and the PC. The new side starts before the old one fades,
   *  so there is no silence between them. Run it from a tap, like listen(). */
  async setMode(mode: "listen" | "remote") {
    if (mode === this.mode || this.switching) return;
    if (this.status !== "live") throw "Not connected to the PC";
    if (!this.features.includes("mode")) throw "Update MyDJ on the PC to use this phone as a remote";
    this.switching = true;
    try {
      if (mode === "remote") {
        this.mode = mode;
        this.sayMode();
        if (this.listening) {
          await this.fade(0, 600);
          await this.listen(false);
        }
      } else {
        await this.listen(true, true);
        this.level(0);
        // The first sound needs the PC's buffer and this phone's to fill.
        await new Promise((r) => setTimeout(r, (PC_SIDE_S + BUFFER_S) * 1000));
        this.mode = mode;
        this.sayMode();
        await this.fade(this.volume, 400);
      }
      this.savePrefs();
    } finally {
      this.switching = false;
      this.level(this.volume);
    }
  }

  /** How loud this phone plays right now. The chosen volume stays in `volume`. */
  level(v: number) {
    const x = Math.max(0, Math.min(1, v));
    if (this.audio) this.audio.volume = x;
    sound.level(x);
  }

  private async fade(to: number, ms: number) {
    const a = this.audio;
    if (!a) return;
    const from = a.volume, steps = 12;
    for (let i = 1; i <= steps; i++) {
      this.level(from + ((to - from) * i) / steps);
      await new Promise((r) => setTimeout(r, ms / steps));
    }
  }

  setPcVolume(v: number) {
    this.pcVolume = Math.max(0, Math.min(1, v));
    return this.call("remote_pc_volume", { volume: this.pcVolume });
  }
}

export const phone = new PhoneLink();
