// The library's folders. One inside another would list its songs twice, so only the outer one stays.

const norm = (p: string) => p.replace(/\//g, "\\").replace(/\\+$/, "").toLowerCase();

/** Whether a folder is `outer` or lies in it, however the two are written. */
export function within(folder: string, outer: string): boolean {
  const f = norm(folder), o = norm(outer);
  return f === o || f.startsWith(o + "\\");
}

/** The folders without the ones another one already holds, in the same order. */
export function outerFolders(folders: string[]): string[] {
  const out: string[] = [];
  for (const f of folders) {
    if (typeof f !== "string" || !f.trim() || out.some((o) => within(f, o))) continue;
    // One that holds earlier ones takes the place of the first of them.
    const i = out.findIndex((o) => within(o, f));
    if (i < 0) out.push(f);
    else out.splice(0, out.length, ...out.slice(0, i), f, ...out.slice(i).filter((o) => !within(o, f)));
  }
  return out;
}
