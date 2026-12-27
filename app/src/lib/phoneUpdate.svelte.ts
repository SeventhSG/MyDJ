// Is there a newer MyDJ Phone? Looks once per start for MyDJ-Phone-<version>.apk on the latest
// GitHub release. Only inside the Android app, which puts its version in the user agent.
// Installing stays with the user: the notice opens the release page in the browser.

import { newer } from "./update";

const API = "https://api.github.com/repos/SeventhSG/MyDJ/releases/latest";
const PAGE = "https://github.com/SeventhSG/MyDJ/releases/latest";

export const phoneUpdate = $state<{ version: string }>({ version: "" });

export async function checkPhoneUpdate(ua = navigator.userAgent): Promise<void> {
  const mine = /MyDJPhone\/(\d+\.\d+\.\d+)/.exec(ua)?.[1];
  if (!mine) return;
  try {
    const rel = await (await fetch(API, { headers: { Accept: "application/vnd.github+json" } })).json();
    for (const a of Array.isArray(rel?.assets) ? rel.assets : []) {
      const v = /^MyDJ-Phone-(\d+\.\d+\.\d+)\.apk$/.exec(String(a?.name ?? ""))?.[1];
      if (v && newer(v, mine)) phoneUpdate.version = v;
    }
  } catch { /* offline: next start */ }
}

export const openPhoneUpdate = () => { window.location.href = PAGE; };   // the app hands other sites to the browser
