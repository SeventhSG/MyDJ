// Theme colours for canvas drawing, read once per theme change instead of on every frame
// (getComputedStyle on each redraw was the main cost of the deck view).
let cache: Record<string, string> = {};
let version = 0;

export function invalidateColors() {
  cache = {};
  version++;
}

export function colorsVersion() {
  return version;
}

export function color(name: string): string {
  let v = cache[name];
  if (v === undefined) {
    v = getComputedStyle(document.documentElement).getPropertyValue(name).trim() || "#888";
    cache[name] = v;
  }
  return v;
}
