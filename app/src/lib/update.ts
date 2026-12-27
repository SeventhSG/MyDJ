// Is there a newer MyDJ on GitHub? Asks the releases API once per start; no account, nothing sent
// beyond the request itself. When there is, the app updates itself (see autoUpdate in state): the
// engine fetches the installer and checks it against the release's SHA-256, and it runs when
// nothing is playing. The release page stays the way to update by hand.
import { getVersion } from "@tauri-apps/api/app";
import { isMac } from "./platform";

const API = "https://api.github.com/repos/SeventhSG/MyDJ/releases/latest";
const PAGE = "https://github.com/SeventhSG/MyDJ/releases/";

export type Update = { version: string; url: string; auto: boolean };

function parts(v: string): number[] {
  return v.replace(/^v/, "").split(/[.+-]/).slice(0, 3).map((x) => parseInt(x, 10) || 0);
}

/** True when `a` is a later version than `b` (major.minor.patch). */
export function newer(a: string, b: string): boolean {
  const x = parts(a), y = parts(b);
  for (let i = 0; i < 3; i++) if ((x[i] ?? 0) !== (y[i] ?? 0)) return (x[i] ?? 0) > (y[i] ?? 0);
  return false;
}

export async function currentVersion(): Promise<string> {
  return getVersion().catch(() => "0.0.0");
}

/** The latest release if it is newer than this app, else null. Throws when GitHub cannot be reached. */
export async function checkUpdate(): Promise<Update | null> {
  const res = await fetch(API, { headers: { Accept: "application/vnd.github+json" } });
  if (res.status === 404) return null; // no release published yet
  if (!res.ok) throw new Error(`GitHub answered ${res.status}`);
  const rel = await res.json();
  const tag = typeof rel?.tag_name === "string" ? rel.tag_name : "";
  const url = typeof rel?.html_url === "string" && rel.html_url.startsWith(PAGE) ? rel.html_url : PAGE + "latest";
  if (!/^v?\d+\.\d+\.\d+$/.test(tag)) return null;
  const version = tag.replace(/^v/, "");
  // Updates itself only when the release carries the installer and its checksum.
  const names: string[] = Array.isArray(rel?.assets) ? rel.assets.map((a: { name?: unknown }) => String(a?.name ?? "")) : [];
  const exe = `MyDJ_${version}_x64-setup.exe`;
  // A Mac opens the release page instead, and only for a release that has a Mac version.
  if (isMac && !names.includes(`MyDJ_${version}_aarch64.dmg`)) return null;
  const auto = !isMac && names.includes(exe) && names.includes(`${exe}.sha256`);
  return newer(tag, await currentVersion()) ? { version, url, auto } : null;
}
