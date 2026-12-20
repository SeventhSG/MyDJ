// mydj.seventhmc.com: introduces a phone to its PC, and serves the phone app.
//
// The relay never carries music or commands and never sees a pairing key. A PC keeps one
// WebSocket open to its room (named by a random PC id). A phone opens one to the same room and
// the two trade the few messages WebRTC needs to connect directly; after that everything flows
// phone to PC, encrypted end to end, and each side checks the other's encryption fingerprint
// against the pairing key (see app/src/lib/link). The relay is trusted with nothing it could misuse.

import { DurableObject } from "cloudflare:workers";

export interface Env {
  ROOMS: DurableObjectNamespace<Room>;
  CODES: DurableObjectNamespace<Codes>;
  ASSETS: Fetcher;
  TURN_KEY_ID?: string;
  TURN_KEY_API_TOKEN?: string;
}

const ID = /^[0-9a-f]{32}$/;
const LOOKUP = /^[0-9A-Z]{4}$/;
const MAX_MSG = 64 * 1024;
const MAX_PHONES = 8;
const CODE_TTL_S = 300;
const PAIR_TRIES_PER_HOUR = 20;
const STUN = [{ urls: ["stun:stun.cloudflare.com:3478", "stun:stun.l.google.com:19302"] }];

/** The MyDJ Phone app serves its bundled UI from this origin; only it may call the API cross-site. */
const APP_ORIGIN = "https://appassets.androidplatform.net";

const json = (v: unknown, status = 200) =>
  new Response(JSON.stringify(v), {
    status,
    headers: {
      "content-type": "application/json", "cache-control": "no-store", "x-content-type-options": "nosniff",
      "access-control-allow-origin": APP_ORIGIN, vary: "origin",
    },
  });

async function sha256(s: string): Promise<string> {
  const d = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s));
  return [...new Uint8Array(d)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

export default {
  async fetch(req: Request, env: Env): Promise<Response> {
    const url = new URL(req.url);
    const ws = url.pathname.match(/^\/ws\/(pc|phone)$/);
    if (ws) {
      const id = url.searchParams.get("id") ?? "";
      if (!ID.test(id) || req.headers.get("upgrade")?.toLowerCase() !== "websocket") return json({ error: "bad request" }, 400);
      return env.ROOMS.get(env.ROOMS.idFromName(id)).fetch(req);
    }
    if (url.pathname === "/api/pair" && req.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: {
        "access-control-allow-origin": APP_ORIGIN, "access-control-allow-methods": "POST",
        "access-control-allow-headers": "content-type", "access-control-max-age": "86400", vary: "origin",
      } });
    }
    if (url.pathname === "/api/pair" && req.method === "POST") {
      // A phone found its PC by the first half of the pairing code. The second half never comes here.
      const body = (await req.json().catch(() => ({}))) as { lookup?: string };
      const lookup = String(body.lookup ?? "").toUpperCase();
      if (!LOOKUP.test(lookup)) return json({ error: "bad code" }, 400);
      const ip = req.headers.get("cf-connecting-ip") ?? "local";
      const pc = await env.CODES.get(env.CODES.idFromName("codes")).find(lookup, ip);
      if (pc === "limit") return json({ error: "Too many tries. Wait an hour, or pair with the QR code." }, 429);
      return pc ? json({ pc }) : json({ error: "No PC is showing that code" }, 404);
    }
    if (url.pathname.startsWith("/api/") || url.pathname.startsWith("/ws/")) return json({ error: "not found" }, 404);
    return env.ASSETS.fetch(req);
  },
};

type Tag = { role: "pc"; ok: boolean; id: string } | { role: "phone"; pid: string };

/** One PC and the phones talking to it. */
export class Room extends DurableObject<Env> {
  async fetch(req: Request): Promise<Response> {
    const url = new URL(req.url);
    const role = url.pathname.endsWith("/pc") ? "pc" : "phone";
    const pair = new WebSocketPair();
    const [client, server] = Object.values(pair);
    if (role === "phone") {
      const phones = this.ctx.getWebSockets().filter((w) => (w.deserializeAttachment() as Tag)?.role === "phone");
      if (phones.length >= MAX_PHONES) return json({ error: "full" }, 429);
      this.ctx.acceptWebSocket(server);
      const pid = crypto.randomUUID();
      server.serializeAttachment({ role: "phone", pid } satisfies Tag);
      server.send(JSON.stringify({ t: this.pc() ? "online" : "offline" }));
      this.toPc({ t: "join", pid });
    } else {
      this.ctx.acceptWebSocket(server);
      server.serializeAttachment({ role: "pc", ok: false, id: url.searchParams.get("id") ?? "" } satisfies Tag);
    }
    return new Response(null, { status: 101, webSocket: client });
  }

  private pc(): WebSocket | undefined {
    return this.ctx.getWebSockets().find((w) => {
      const t = w.deserializeAttachment() as Tag;
      return t?.role === "pc" && t.ok;
    });
  }

  private phone(pid: string): WebSocket | undefined {
    return this.ctx.getWebSockets().find((w) => {
      const t = w.deserializeAttachment() as Tag;
      return t?.role === "phone" && t.pid === pid;
    });
  }

  private toPc(m: unknown) {
    try { this.pc()?.send(JSON.stringify(m)); } catch { /* gone */ }
  }

  private toPhones(m: unknown) {
    for (const w of this.ctx.getWebSockets()) {
      if ((w.deserializeAttachment() as Tag)?.role === "phone") try { w.send(JSON.stringify(m)); } catch { /* gone */ }
    }
  }

  async webSocketMessage(ws: WebSocket, raw: string | ArrayBuffer) {
    if (typeof raw !== "string" || raw.length > MAX_MSG) { ws.close(1009, "too big"); return; }
    let m: any;
    try { m = JSON.parse(raw); } catch { return; }
    const tag = ws.deserializeAttachment() as Tag;
    if (tag.role === "phone") {
      // Everything a phone says goes to its PC, marked with who said it.
      this.toPc({ t: "from", pid: tag.pid, m });
      if (!this.pc()) ws.send(JSON.stringify({ t: "offline" }));
      return;
    }
    if (!tag.ok) {
      // The PC proves it owns this room: the first PC to use the id sets the secret.
      if (m.t !== "hello" || typeof m.secret !== "string" || m.secret.length < 32) { ws.close(1008, "hello first"); return; }
      const hash = await sha256(m.secret);
      const known = await this.ctx.storage.get<string>("secret");
      if (known && known !== hash) { ws.close(1008, "wrong secret"); return; }
      if (!known) await this.ctx.storage.put("secret", hash);
      for (const w of this.ctx.getWebSockets()) {
        const t = w.deserializeAttachment() as Tag;
        if (w !== ws && t?.role === "pc") w.close(1000, "replaced"); // the newest PC window wins
      }
      ws.serializeAttachment({ role: "pc", ok: true, id: tag.id } satisfies Tag);
      ws.send(JSON.stringify({ t: "ready", phones: this.ctx.getWebSockets()
        .map((w) => w.deserializeAttachment() as Tag).filter((t) => t?.role === "phone").map((t) => (t as { pid: string }).pid) }));
      this.toPhones({ t: "online" });
      return;
    }
    if (m.t === "to" && typeof m.pid === "string") {
      try { this.phone(m.pid)?.send(JSON.stringify(m.m)); } catch { /* gone */ }
    } else if (m.t === "kick" && typeof m.pid === "string") {
      this.phone(m.pid)?.close(1008, "refused");
    } else if (m.t === "ice") {
      ws.send(JSON.stringify({ t: "ice", id: m.id, servers: await this.ice() }));
    } else if (m.t === "code" && typeof m.lookup === "string" && LOOKUP.test(m.lookup)) {
      const ok = await this.env.CODES.get(this.env.CODES.idFromName("codes")).put(m.lookup, tag.id, CODE_TTL_S);
      ws.send(JSON.stringify({ t: "code", lookup: m.lookup, ok }));
    }
  }

  /** Relay credentials for one connection, if this deployment has a TURN key; STUN otherwise. */
  private async ice(): Promise<unknown[]> {
    const { TURN_KEY_ID: id, TURN_KEY_API_TOKEN: token } = this.env;
    if (!id || !token) return STUN;
    try {
      const r = await fetch(`https://rtc.live.cloudflare.com/v1/turn/keys/${id}/credentials/generate-ice-servers`, {
        method: "POST",
        headers: { authorization: `Bearer ${token}`, "content-type": "application/json" },
        body: JSON.stringify({ ttl: 6 * 3600 }),
      });
      if (!r.ok) return STUN;
      const j = (await r.json()) as { iceServers?: unknown[] };
      return j.iceServers?.length ? j.iceServers : STUN;
    } catch {
      return STUN;
    }
  }

  async webSocketClose(ws: WebSocket) {
    const tag = ws.deserializeAttachment() as Tag;
    if (tag?.role === "phone") this.toPc({ t: "leave", pid: tag.pid });
    else if (tag?.role === "pc" && tag.ok) {
      const still = this.ctx.getWebSockets().some((w) => w !== ws && (w.deserializeAttachment() as Tag)?.role === "pc"
        && (w.deserializeAttachment() as { ok?: boolean }).ok);
      if (!still) this.toPhones({ t: "offline" });
    }
    try { ws.close(); } catch { /* closed */ }
  }

  async webSocketError(ws: WebSocket) {
    await this.webSocketClose(ws);
  }
}

/** Which PC shows which pairing code (its first half), for a few minutes. */
export class Codes extends DurableObject<Env> {
  /** False when another PC shows the same first half right now (that PC makes a new code). */
  async put(lookup: string, pc: string, ttl: number): Promise<boolean> {
    if (!ID.test(pc)) return false;
    const cur = await this.ctx.storage.get<{ pc: string; until: number }>(`c:${lookup}`);
    if (cur && cur.until > Date.now() && cur.pc !== pc) return false;
    await this.ctx.storage.put(`c:${lookup}`, { pc, until: Date.now() + ttl * 1000 });
    await this.ctx.storage.setAlarm(Date.now() + ttl * 1000 + 1000);
    return true;
  }

  async find(lookup: string, ip: string): Promise<string | null> {
    const key = `ip:${ip}`;
    const now = Date.now();
    const tries = ((await this.ctx.storage.get<number[]>(key)) ?? []).filter((t) => now - t < 3600_000);
    if (tries.length >= PAIR_TRIES_PER_HOUR) return "limit";
    tries.push(now);
    await this.ctx.storage.put(key, tries);
    const c = await this.ctx.storage.get<{ pc: string; until: number }>(`c:${lookup}`);
    return c && c.until > now ? c.pc : null;
  }

  async alarm() {
    const now = Date.now();
    const all = await this.ctx.storage.list<{ pc?: string; until?: number } | number[]>();
    let next = 0;
    for (const [k, v] of all) {
      if (k.startsWith("c:")) {
        const until = (v as { until: number }).until;
        if (until <= now) await this.ctx.storage.delete(k);
        else next = next ? Math.min(next, until) : until;
      } else if (k.startsWith("ip:")) {
        const left = (v as number[]).filter((t) => now - t < 3600_000);
        if (!left.length) await this.ctx.storage.delete(k);
      }
    }
    if (next) await this.ctx.storage.setAlarm(next + 1000);
  }
}
