// The phone link's shared pieces: proofs, the encryption fingerprint check, and message framing.
//
// A phone and its PC meet on the relay (relay/), which passes their messages but is trusted with
// nothing. Before a single byte of the set flows they prove to each other that they know the
// pairing key (or, the first time, the whole pairing code) without sending it, and each signs the
// DTLS fingerprints in its half of the WebRTC handshake with it. A relay that swapped in its own
// encryption keys would have to forge those signatures, so it cannot listen in or pose as either side.

export const LINK_VERSION = 1;

const enc = new TextEncoder();

export function randomHex(bytes: number): string {
  return [...crypto.getRandomValues(new Uint8Array(bytes))].map((b) => b.toString(16).padStart(2, "0")).join("");
}

export async function hmac(secret: string, msg: string): Promise<string> {
  const k = await crypto.subtle.importKey("raw", enc.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const sig = await crypto.subtle.sign("HMAC", k, enc.encode(msg));
  return [...new Uint8Array(sig)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

/** Equal-time string comparison. */
export function same(a: string, b: string): boolean {
  if (a.length !== b.length) return false;
  let d = 0;
  for (let i = 0; i < a.length; i++) d |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return d === 0;
}

/** The DTLS fingerprints in an SDP: what encrypts the link. Signing them pins the encryption. */
export function fingerprints(sdp: string): string {
  const f = [...sdp.matchAll(/^a=fingerprint:(.+)$/gim)].map((m) => m[1].trim().toLowerCase()).sort();
  if (!f.length) throw new Error("no fingerprint");
  return f.join(",");
}

export const sign = (secret: string, kind: "offer" | "answer", nonce: string, sdp: string) =>
  hmac(secret, `${kind}|${nonce}|${fingerprints(sdp)}`);

/** Opus as music, not voice: stereo, full bitrate, no silence tricks. Set on the phone's answer. */
export function musicOpus(sdp: string, kbps: number): string {
  const pt = /^a=rtpmap:(\d+) opus\/48000\/2/im.exec(sdp)?.[1];
  if (!pt) return sdp;
  return sdp.replace(new RegExp(`^(a=fmtp:${pt} )(.*)$`, "im"), (_m, a: string, b: string) => {
    const keep = b.split(";").filter((p) => !/^(stereo|sprop-stereo|maxaveragebitrate|useinbandfec|usedtx)=/i.test(p.trim()));
    return a + [...keep, "stereo=1", "sprop-stereo=1", `maxaveragebitrate=${kbps * 1000}`, "useinbandfec=1", "usedtx=0"].join(";");
  });
}

// A data channel message has a size limit (about 256 KB in Chrome); a set's timeline can be
// bigger. Long messages go in numbered parts and are put back together on the other side.
const PART = 48_000;
let partId = 0;

export function sendFramed(dc: RTCDataChannel, text: string) {
  if (text.length <= PART) { dc.send(text); return; }
  const id = ++partId;
  const n = Math.ceil(text.length / PART);
  for (let i = 0; i < n; i++) dc.send(`\u0001${id}:${i}:${n}:${text.slice(i * PART, (i + 1) * PART)}`);
}

export function unframer(onText: (t: string) => void) {
  const parts = new Map<string, string[]>();
  return (data: string) => {
    if (data.charCodeAt(0) !== 1) { onText(data); return; }
    const m = /^\u0001(\d+):(\d+):(\d+):/.exec(data);
    if (!m) return;
    const [id, i, n] = [m[1], +m[2], +m[3]];
    if (n > 2000) return;
    const got = parts.get(id) ?? new Array<string>(n);
    got[i] = data.slice(m[0].length);
    parts.set(id, got);
    if (got.filter((x) => x !== undefined).length === n) {
      parts.delete(id);
      onText(got.join(""));
    }
  };
}
