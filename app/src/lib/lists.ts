// What the lists on screen rely on: no row twice (two rows with one key stop a whole view from
// drawing), and every row with the fields it is sorted and searched by.
import type { Playlist } from "./state.svelte";

/** The rows without those whose key came before. */
export function onceBy<T>(rows: readonly T[], key: (row: T) => unknown): T[] {
  const seen = new Set<unknown>();
  return rows.filter((r) => { const k = key(r); return !seen.has(k) && !!seen.add(k); });
}

/** Playlists as they were saved or sent by the PC, in order again: one id each, a name, no song
 *  twice, and never inside one another in a circle. Nothing that holds songs is dropped. */
export function cleanPlaylists(saved: unknown): Playlist[] {
  if (!Array.isArray(saved)) return [];
  const ids = new Set<string>(), out: Playlist[] = [];
  for (const p of saved) {
    if (!p || typeof p !== "object") continue;
    let id = typeof p.id === "string" && p.id ? p.id : "list";
    for (let k = 2; ids.has(id); k++) id = `${p.id || "list"}-${k}`;
    ids.add(id);
    out.push({
      ...p, id, name: String(p.name || "Playlist"), genre: typeof p.genre === "string" ? p.genre : "",
      parent: typeof p.parent === "string" ? p.parent : null,
      songs: Array.isArray(p.songs) ? [...new Set<string>(p.songs.filter((s: unknown) => typeof s === "string" && s))] : [],
    });
  }
  const at = new Map(out.map((p) => [p.id, p]));
  for (const p of out) {
    const way = new Set([p.id]);
    for (let up = p.parent; up !== null; up = at.get(up)!.parent) {
      if (!at.has(up) || way.has(up)) { p.parent = null; break; }     // its parent is gone, or itself
      way.add(up);
    }
  }
  return out;
}

const text = (a: string, b: string) => a.localeCompare(b, undefined, { sensitivity: "base", numeric: true });

/** Compare two cells of a column. Empty ones go last in both directions. */
export function byCell(a: string | number | null, b: string | number | null, dir: 1 | -1, same: () => number = () => 0): number {
  if (a === null || b === null) return a === b ? 0 : a === null ? 1 : -1;
  const c = typeof a === "number" && typeof b === "number" ? a - b : text(String(a), String(b));
  return (c || same()) * dir;
}

export const byText = text;
