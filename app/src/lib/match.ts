// Find songs by a spoken name ("play houdini by dua lipa"). Pure, so it can be tested on its own.

export type Song = { path: string; title: string; file: string };

/** A short id for a song that stays the same across rescans (FNV-1a of its path). Addons use it
 *  to name songs without seeing where the files are. */
export function songId(path: string): string {
  let h = 0x811c9dc5;
  for (let i = 0; i < path.length; i++) {
    h ^= path.charCodeAt(i);
    h = Math.imul(h, 0x01000193) >>> 0;
  }
  return h.toString(16).padStart(8, "0");
}

/** Lower case, accents off (Rüyada -> ruyada, Dağılmak -> dagilmak), words split on anything else. */
export function words(s: string): string[] {
  return s
    .toLocaleLowerCase("en")
    .replace(/ı/g, "i")
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .split(/[^\p{L}\p{N}]+/u)
    .filter(Boolean);
}

/** Best matches first. A query word matches a word of the title or file name that starts with it.
 *  All words matching counts most, then the words in the same order, then a title that is exactly
 *  the query (so "creep" finds Creep before Creep (Slowed)). Shorter titles win ties. */
export function matchSongs(songs: Song[], query: string, limit = 5): { path: string; title: string }[] {
  const found = rank(songs, words(query), limit);
  // "Get Lucky by Daft Punk": file names often lack the artist, so try the title on its own.
  const by = query.toLowerCase().lastIndexOf(" by ");
  return found.length || by < 1 ? found : rank(songs, words(query.slice(0, by)), limit);
}

function rank(songs: Song[], q: string[], limit: number): { path: string; title: string }[] {
  if (q.join("").length < 2) return [];   // "a" or "i" alone names no song
  const phrase = q.join(" ");
  const scored: { path: string; title: string; score: number; len: number }[] = [];
  for (const t of songs) {
    const title = words(t.title);
    const hay = [...title, ...words(t.file)];
    // One letter must be a whole word: "i" is not the start of "istiyorum".
    const hits = q.filter((w) => hay.some((h) => (w.length > 1 ? h.startsWith(w) : h === w))).length;
    const share = hits / q.length;
    if (share < 0.6) continue;
    let score = share;
    if (` ${hay.join(" ")} `.includes(` ${phrase} `)) score += 1;
    if (title.join(" ") === phrase) score += 1;
    scored.push({ path: t.path, title: t.title, score, len: title.length });
  }
  return scored
    .sort((a, b) => b.score - a.score || a.len - b.len)
    .slice(0, limit)
    .map(({ path, title }) => ({ path, title }));
}
