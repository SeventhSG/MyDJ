// The season: the clock the holiday touches run on, the New Year countdown and the midnight moment.
//
// The clock ticks twice a minute, and every second only in the last hour before midnight and
// during the celebration, so an app left open all night costs nothing until it matters.

// Development only: ?now=2026-12-31T23:59:40 in the browser preview pretends it is that time.
const offset = (() => {
  if (!import.meta.env.DEV || typeof location === "undefined") return 0;
  const q = new URLSearchParams(location.search).get("now");
  const t = q ? Date.parse(q) : NaN;
  return Number.isFinite(t) ? t - Date.now() : 0;
})();

/** The time the season runs on: the computer's clock (plus the preview's pretend time). */
export const clockNow = () => Date.now() + offset;

export const season = $state({ now: Date.now() + offset });

const CELEBRATE_MS = 22_000;   // how long the midnight moment stays up

/** Midnight that starts the next year, after `now`. */
export function nextNewYear(now: number): number {
  return new Date(new Date(now).getFullYear() + 1, 0, 1).getTime();
}

/** The new year has just begun (the first seconds of 1 January): time for the moment. */
export function celebrating(now: number): boolean {
  const d = new Date(now);
  const start = new Date(d.getFullYear(), 0, 1).getTime();
  return now >= start && now < start + CELEBRATE_MS;
}

/** What the top bar says, or null outside 26 December to 1 January. */
export function countdown(now: number): { text: string; live: boolean } | null {
  const d = new Date(now);
  if (d.getMonth() === 0 && d.getDate() === 1) return { text: `Happy ${d.getFullYear()}`, live: false };
  if (d.getMonth() !== 11 || d.getDate() < 26) return null;
  const left = nextNewYear(now) - now;
  if (left > 24 * 3600_000) {
    const days = Math.ceil(left / (24 * 3600_000));
    return { text: `New Year in ${days} days`, live: false };
  }
  if (left > 3600_000) {
    const h = Math.floor(left / 3600_000);
    const m = Math.floor((left % 3600_000) / 60_000);
    return { text: `New Year in ${h} h ${m} min`, live: false };
  }
  const s = Math.ceil(left / 1000);
  const mm = String(Math.floor(s / 60)).padStart(2, "0");
  const ss = String(s % 60).padStart(2, "0");
  return { text: `00:${mm}:${ss}`, live: true };
}

let started = false;

export function startSeasonClock() {
  if (started) return;
  started = true;
  const step = () => {
    season.now = Date.now() + offset;
    const left = nextNewYear(season.now) - season.now;
    const fast = left <= 3600_000 || celebrating(season.now);
    setTimeout(step, fast ? 1000 - (season.now % 1000) + 5 : 30_000 - (season.now % 30_000) + 5);
  };
  step();
}
