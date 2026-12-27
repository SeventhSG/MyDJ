// Desktop window, phone mode: the PC's end of every phone's encrypted link.
//
// Keeps one WebSocket to this PC's room on the relay. When a phone proves it knows the pairing
// key, this opens a WebRTC connection to it: a data channel carries the UI's calls and events
// (bridged to the local engine server, remote.rs, which still checks every command) and an
// audio track carries the mix as Opus. Nothing the relay sees could let it read or join a set.

import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import { LINK_VERSION, hmac, randomHex, same, sign, sendFramed, unframer } from "./proto";

type Link = { enabled: boolean; relay?: string; pc?: string; secret?: string; key?: string };
type Code = { code: string; lookup: string; until: number };

const LOCAL = "ws://127.0.0.1:47810/ws";
const PROOF_TRIES = 5;

type Phone = {
  pid: string;
  mode: "key" | "pair";
  nonce: string;
  tries: number;
  peer?: RTCPeerConnection;
  dc?: RTCDataChannel;
  sender?: RTCRtpSender;
  local?: WebSocket;
  listening: boolean;
  saver: boolean;
  since: number;
  lastPos?: number;
  /** What the phone reports about its sound: concealed (filled in) audio, losses, its frame rate. */
  diag?: Record<string, unknown>;
};

/** Takes the mix from the engine and plays it into a WebRTC audio track. */
class Tap {
  private ctx: AudioContext | null = null;
  private node: AudioWorkletNode | null = null;
  private dest: MediaStreamAudioDestinationNode | null = null;
  private ws: WebSocket | null = null;
  private on = false;
  /** The PC side of a phone's sound: gaps (underruns), jumps (skips), buffered ms. */
  diag = { underruns: 0, skips: 0, fill: 0 };

  async track(): Promise<MediaStreamTrack> {
    if (!this.ctx) {
      // Kept only once it is whole: a failed load must not block every phone after it.
      this.making ??= this.make().finally(() => { this.making = null; });
      await this.making;
    }
    if (this.ctx!.state !== "running") await this.ctx!.resume().catch(() => {});
    return this.dest!.stream.getAudioTracks()[0];
  }

  private making: Promise<void> | null = null;
  private async make() {
    const ctx = new AudioContext({ sampleRate: 48000, latencyHint: "interactive" });
    try {
      await ctx.audioWorklet.addModule("/phone-tap.js");
    } catch (e) {
      void ctx.close();
      throw e;
    }
    this.node = new AudioWorkletNode(ctx, "mydj-tap", { numberOfInputs: 0, outputChannelCount: [2] });
    this.dest = ctx.createMediaStreamDestination();
    this.dest.channelCount = 2;
    this.node.connect(this.dest);
    this.node.port.onmessage = (e) => { this.diag = e.data; };
    this.ctx = ctx;
  }

  /** Listen to the engine's mix while any phone listens. */
  listen(on: boolean, key: string) {
    if (on === this.on) return;
    this.on = on;
    if (!on) {
      this.ws?.send(JSON.stringify({ t: "listen", on: false }));
      this.ws?.close();
      this.ws = null;
      return;
    }
    void this.ctx?.resume();
    const ws = new WebSocket(LOCAL);
    ws.binaryType = "arraybuffer";
    ws.onopen = () => ws.send(JSON.stringify({ t: "auth", key }));
    ws.onmessage = (e) => {
      if (typeof e.data === "string") {
        const m = JSON.parse(e.data);
        if (m.t === "auth" && m.ok) ws.send(JSON.stringify({ t: "listen", on: true, saver: false, pcOff: false }));
        return;
      }
      const buf = e.data as ArrayBuffer;
      if (buf.byteLength < 20 || !this.node) return;
      const dv = new DataView(buf);
      const rate = dv.getUint32(4, true);
      const pcm = new Int16Array(buf, 16, (buf.byteLength - 16) >> 1);
      const f = new Float32Array(pcm.length);
      for (let i = 0; i < pcm.length; i++) f[i] = pcm[i] / 32768;
      this.node.port.postMessage({ rate, pcm: f }, [f.buffer]);
    };
    const ping = setInterval(() => ws.readyState === WebSocket.OPEN && ws.send('{"t":"ping"}'), 5000);
    ws.onclose = () => {
      clearInterval(ping);
      if (this.ws === ws && this.on) { this.on = false; this.ws = null; setTimeout(() => this.listen(true, key), 1000); }
    };
    this.ws = ws;
  }
}

class Host {
  /** Phones with an open link, for Settings. */
  phones = $state<{ pid: string; listening: boolean; saver: boolean; since: number }[]>([]);
  /** The relay: connected, connecting, or why not. */
  relay = $state<"off" | "connecting" | "ready" | "error">("off");
  code = $state<Code | null>(null);

  private link: Link = { enabled: false };
  private ws: WebSocket | null = null;
  private all = new Map<string, Phone>();
  private ice: RTCIceServer[] = [];
  private iceAt = 0;
  private iceWait: ((s: RTCIceServer[]) => void)[] = [];
  private tap = new Tap();
  private retry = 0;
  private timer: ReturnType<typeof setTimeout> | undefined;

  async start() {
    await listen("remote://changed", () => void this.refresh());
    await this.refresh();
  }

  /** Phone mode turned on or off, or a new pairing key: reconnect with what Rust says now. */
  async refresh() {
    const l = await invoke<Link>("remote_link").catch(() => ({ enabled: false }) as Link);
    const changed = l.enabled !== this.link.enabled || l.key !== this.link.key || l.pc !== this.link.pc || l.relay !== this.link.relay;
    this.link = l;
    if (!changed) return;
    this.stop();
    if (l.enabled) this.connect();
  }

  private stop() {
    clearTimeout(this.timer);
    for (const p of this.all.values()) this.drop(p);
    this.all.clear();
    this.sync();
    const ws = this.ws;
    this.ws = null;
    ws?.close();
    this.relay = "off";
  }

  private connect() {
    const l = this.link;
    if (!l.enabled || !l.relay) return;
    this.relay = "connecting";
    const ws = new WebSocket(`${l.relay}/ws/pc?id=${l.pc}`);
    this.ws = ws;
    ws.onopen = () => ws.send(JSON.stringify({ t: "hello", secret: l.secret }));
    ws.onmessage = (e) => {
      const m = JSON.parse(e.data);
      if (m.t === "ready") {
        this.relay = "ready";
        this.retry = 0;
        if (this.code) this.send({ t: "code", lookup: this.code.lookup });
      } else if (m.t === "ice") {
        this.ice = m.servers;
        this.iceAt = Date.now();
        for (const w of this.iceWait.splice(0)) w(this.ice);
      } else if (m.t === "from") {
        void this.onPhone(m.pid, m.m);
      } else if (m.t === "leave") {
        const p = this.all.get(m.pid);
        // A phone off the relay keeps its direct link; only one still handshaking is dropped.
        if (p && !p.dc) { this.drop(p); this.all.delete(m.pid); }
      }
    };
    ws.onclose = () => {
      if (this.ws !== ws) return;
      this.relay = "error";
      this.retry++;
      this.timer = setTimeout(() => this.connect(), Math.min(30_000, 1000 * 2 ** Math.min(this.retry, 5)));
    };
    const ping = setInterval(() => {
      if (this.ws !== ws) { clearInterval(ping); return; }
      if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ t: "ping" }));
    }, 30_000);
  }

  private send(m: unknown) {
    if (this.ws?.readyState === WebSocket.OPEN) this.ws.send(JSON.stringify(m));
  }

  private to(pid: string, m: unknown) {
    this.send({ t: "to", pid, m });
  }

  private iceServers(): Promise<RTCIceServer[]> {
    if (this.ice.length && Date.now() - this.iceAt < 3 * 3600_000) return Promise.resolve(this.ice);
    return new Promise((res) => {
      this.iceWait.push(res);
      this.send({ t: "ice" });
      setTimeout(() => res(this.ice.length ? this.ice : [{ urls: "stun:stun.cloudflare.com:3478" }]), 5000);
    });
  }

  /** Show a pairing code (Settings): the relay learns its first four characters only. */
  async newCode() {
    for (let i = 0; i < 3; i++) {
      const r = await invoke<{ code: string; lookup: string; seconds: number }>("remote_pair_code");
      const ok = await new Promise<boolean>((res) => {
        const ws = this.ws;
        if (!ws || this.relay !== "ready") { res(false); return; }
        const on = (e: MessageEvent) => {
          const m = JSON.parse(e.data);
          if (m.t === "code" && m.lookup === r.lookup) { ws.removeEventListener("message", on); res(!!m.ok); }
        };
        ws.addEventListener("message", on);
        this.send({ t: "code", lookup: r.lookup });
        setTimeout(() => { ws.removeEventListener("message", on); res(false); }, 5000);
      });
      if (ok) {
        this.code = { code: r.code, lookup: r.lookup, until: Date.now() + r.seconds * 1000 };
        return this.code;
      }
      if (this.relay !== "ready") break;
    }
    throw new Error(this.relay === "ready" ? "Could not make a pairing code. Try again." : "MyDJ cannot reach mydj.seventhmc.com right now");
  }

  private secretFor(p: Phone): string | null {
    if (p.mode === "key") return this.link.key ?? null;
    const c = this.code;
    return c && Date.now() < c.until ? c.code : null;
  }

  private async onPhone(pid: string, m: any) {
    let p = this.all.get(pid);
    if (m?.t === "hi") {
      if (m.v !== LINK_VERSION) { this.to(pid, { t: "refused", why: "version" }); return; }
      if (p) this.drop(p);
      const mode = m.mode === "pair" ? "pair" : "key";
      if (mode === "pair" && (!this.code || Date.now() > this.code.until || m.lookup !== this.code.lookup)) {
        this.to(pid, { t: "refused", why: "code" });
        return;
      }
      p = { pid, mode, nonce: randomHex(16), tries: 0, listening: false, saver: false, since: Date.now() };
      this.all.set(pid, p);
      this.to(pid, { t: "challenge", n: p.nonce, ice: await this.iceServers() });
      return;
    }
    if (!p) return;
    const secret = this.secretFor(p);
    if (!secret) { this.to(pid, { t: "refused", why: p.mode === "pair" ? "code" : "key" }); return; }
    if (m?.t === "proof" && !p.peer) {
      const want = await hmac(secret, `proof|${p.nonce}`);
      if (!same(want, String(m.p ?? ""))) {
        p.tries++;
        // A wrong pairing code burns the code after a few tries: guessing is pointless.
        if (p.mode === "pair" && p.tries >= 1 && this.code) {
          this.codeFails = (this.codeFails ?? 0) + 1;
          if (this.codeFails >= PROOF_TRIES) { this.code = null; this.codeFails = 0; }
        }
        this.to(pid, { t: "refused", why: p.mode === "pair" ? "code" : "key" });
        this.send({ t: "kick", pid });
        this.all.delete(pid);
        return;
      }
      await this.offer(p, secret);
    } else if (m?.t === "answer" && p.peer && !p.peer.remoteDescription) {
      const ok = typeof m.sdp === "string" && same(await sign(secret, "answer", p.nonce, m.sdp).catch(() => ""), String(m.sig ?? ""));
      if (!ok) { this.drop(p); this.all.delete(pid); this.send({ t: "kick", pid }); return; }
      await p.peer.setRemoteDescription({ type: "answer", sdp: m.sdp });
    } else if (m?.t === "cand" && p.peer && m.c) {
      await p.peer.addIceCandidate(m.c).catch(() => {});
    }
  }

  private codeFails = 0;

  private async offer(p: Phone, secret: string) {
    const peer = new RTCPeerConnection({ iceServers: await this.iceServers() });
    p.peer = peer;
    const track = await this.tap.track();
    p.sender = peer.addTrack(track, new MediaStream([track]));
    const dc = peer.createDataChannel("mydj", { ordered: true });
    p.dc = dc;
    peer.onicecandidate = (e) => { if (e.candidate) this.to(p.pid, { t: "cand", c: e.candidate.toJSON() }); };
    peer.onconnectionstatechange = () => {
      if (peer.connectionState === "failed" || peer.connectionState === "closed") {
        this.drop(p);
        this.all.delete(p.pid);
        this.sync();
      }
    };
    dc.onopen = () => this.bridge(p);
    const offer = await peer.createOffer();
    await peer.setLocalDescription(offer);
    this.to(p.pid, { t: "offer", sdp: offer.sdp, sig: await sign(secret, "offer", p.nonce, offer.sdp!) });
  }

  /** The data channel is open: pair if this is a new phone, then join it to the engine. */
  private bridge(p: Phone) {
    const dc = p.dc!;
    const key = this.link.key!;
    if (p.mode === "pair") {
      sendFramed(dc, JSON.stringify({ t: "paired", pc: this.link.pc, key }));
      this.code = null; // used once
      p.mode = "key";
    }
    const local = new WebSocket(LOCAL);
    p.local = local;
    local.onopen = () => local.send(JSON.stringify({ t: "auth", key, role: "phone" }));
    local.onmessage = (e) => {
      if (typeof e.data !== "string" || dc.readyState !== "open") return;
      // Play-head reports: ten a second is plenty for a phone (the PC gets thirty), and none
      // while its link is backed up, so the music never waits behind them.
      if (e.data.includes('"player://position"')) {
        const now = performance.now();
        if (dc.bufferedAmount > 64_000 || now - (p.lastPos ?? 0) < 95) return;
        p.lastPos = now;
      }
      sendFramed(dc, e.data);
    };
    local.onclose = () => { if (dc.readyState === "open") dc.close(); };
    const unframe = unframer((text) => {
      let m: any;
      try { m = JSON.parse(text); } catch { return; }
      if (m.t === "diag") {
        p.diag = { ...m, t: undefined, pc: { ...this.tap.diag }, at: Date.now() };
        (window as unknown as { mydjDiag?: unknown }).mydjDiag = [...this.all.values()].map((x) => x.diag);
        return;
      }
      if (m.t === "listen") {
        p.listening = !!m.on;
        p.saver = !!m.saver;
        this.bitrate(p);
        this.sync();
        return;
      }
      if (local.readyState === WebSocket.OPEN) local.send(text);
    });
    dc.onmessage = (e) => { if (typeof e.data === "string") unframe(e.data); };
    dc.onclose = () => { this.drop(p); this.all.delete(p.pid); this.sync(); };
    this.sync();
  }

  private bitrate(p: Phone) {
    const s = p.sender;
    if (!s) return;
    const par = s.getParameters();
    if (!par.encodings?.length) par.encodings = [{}];
    par.encodings[0].maxBitrate = p.saver ? 48_000 : 128_000;
    void s.setParameters(par).catch(() => {});
  }

  private drop(p: Phone) {
    try { p.dc?.close(); } catch { /* closed */ }
    try { p.peer?.close(); } catch { /* closed */ }
    try { p.local?.close(); } catch { /* closed */ }
    p.listening = false;
  }

  /** Who is linked and listening, for Settings; the engine's tap follows the listeners. */
  private sync() {
    const linked = [...this.all.values()].filter((p) => p.dc?.readyState === "open");
    this.phones = linked.map((p) => ({ pid: p.pid, listening: p.listening, saver: p.saver, since: p.since }));
    if (this.link.key) this.tap.listen(linked.some((p) => p.listening), this.link.key);
  }
}

export const host = new Host();
