// Confetti and fireworks. A burst is a handful of numbers: where it starts, when, and how big it is.
// The graphics card works out every piece from those and the burst's age, so thousands of pieces cost
// the page nothing, and a set replayed from the same second looks the same on every screen.
//
// Positions are in half screen heights: y runs from -1 (bottom) to 1 (top), x from -aspect to aspect.

export const PAPER = 0, FOIL = 1, STREAMERS = 2, RAIN = 3, STARS = 4, DUST = 5;            // confetti
export const PEONY = 10, RING = 11, WILLOW = 12, CRACKLE = 13, PALM = 14, WORDS = 15;     // fireworks

export type Burst = {
  kind: number; x: number; y: number;   // x as a share of the half width, -1..1
  dir: number; spread: number;          // confetti: radians from straight up, and the width of the cone
  power: number; n: number; age: number; seed: number;
};

export function rand(n: number): number {
  const x = Math.sin(n * 127.1 + 11.7) * 43758.5453;
  return x - Math.floor(x);
}

const CONFETTI_LIFE = 8;
const SHELLS = [PEONY, WILLOW, RING, CRACKLE, PALM];
export const RISE = 0.75;               // s a rocket climbs before it opens

/** Confetti for a drop in the music: bigger drops get more kinds of it. */
export function dropConfetti(age: number, power: number, seed: number, out: Burst[]) {
  if (age < 0 || age > CONFETTI_LIFE + 1) return;
  const add = (kind: number, x: number, y: number, dir: number, spread: number, p: number, n: number, at: number, s: number) => {
    if (age >= at && age - at < CONFETTI_LIFE) out.push({ kind, x, y, dir, spread, power: p, n, age: age - at, seed: seed * 91 + s });
  };
  if (power < 0.55) { add(DUST, 0, -0.1, 0, 6.28, 0.9, 160, 0, 1); return; }
  const big = power >= 0.9;
  const first = big ? PAPER : [PAPER, FOIL, STARS][Math.floor(rand(seed * 37) * 3)];
  for (const side of [-1, 1]) add(first, side * 1.02, -0.85, -side * 0.62, 0.75, big ? 1.25 : 0.95, big ? 330 : 170, 0, 3 + side);
  if (!big) return;
  for (const side of [-1, 1]) {
    add(STREAMERS, side * 1.0, -0.9, -side * 0.5, 0.8, 1.2, 26, 0.05, 7 + side);
    add(FOIL, side * 0.45, -1.05, -side * 0.12, 0.6, 1.3, 190, 0.35, 11 + side);
  }
  add(STARS, 0, -1.05, 0, 0.9, 1.35, 120, 0.7, 15);
}

/** Fireworks over a song: each shell opens exactly on a bar line, so its rocket leaves just before. */
export function barFireworks(t: number, bars: number[], level: number, out: Burst[]) {
  for (const b of bars) {
    const age = t - b;
    if (age < -RISE || age > 4) continue;
    const s = Math.round(b * 20);
    const n = level > 0.8 ? 2 : 1;
    for (let i = 0; i < n; i++) {
      out.push({ kind: SHELLS[Math.floor(rand(s + i * 5) * SHELLS.length)], x: (rand(s + 1 + i * 9) - 0.5) * 1.5, y: 0.2 + 0.5 * rand(s + 2 + i * 7),
        dir: 0, spread: 0, power: 0.75 + 0.5 * level * rand(s + 3 + i), n: 170, age, seed: (s + i * 13) % 997 });
    }
  }
}

/** Shells fired together, opening on a drop. */
export function volley(age: number, seed: number, out: Burst[]) {
  if (age < -RISE || age > 5) return;
  for (let i = 0; i < 5; i++) {
    const a = age - i * 0.16;
    if (a > -RISE && a < 4) out.push({ kind: SHELLS[(i + Math.floor(seed * 5)) % 5], x: [0, -0.55, 0.55, -0.8, 0.8][i], y: 0.5 - 0.09 * i, dir: 0, spread: 0, power: 1.25 - 0.1 * i, n: 150, age: a, seed: seed * 331 + i * 17 });
  }
}

export const SHOW_S = 60;               // how long the midnight show runs

/** Midnight. Everything there is: a wall of shells, the year written in sparks, every kind of confetti. */
export function midnightBursts(age: number, out: Burst[]) {
  if (age < 0 || age > SHOW_S + 8) return;
  volley(age, 0.31, out);
  if (age > 1.5 && age < 9.5) out.push({ kind: WORDS, x: 0, y: 0.26, dir: 0, spread: 0, power: 1, n: 1500, age: age - 1.5, seed: 5 });
  // Shells in quick turns, thinning towards the end, with a last volley.
  const step = 0.4;
  for (let k = Math.max(0, Math.floor((age - 4) / step)); k <= (age + RISE) / step; k++) {
    const at = 2 + k * step;
    if (at > SHOW_S - 5 || (at > 2.5 && at < 8 && k % 3)) continue;
    const a = age - at;
    if (a < -RISE || a > 4) continue;
    const quiet = at > 1.5 && at < 8.5;  // leave the middle to the year
    const x = quiet ? (k % 2 ? -1 : 1) * (0.72 + 0.3 * rand(k + 0.5)) : (rand(k * 3 + 0.2) - 0.5) * 1.75;
    out.push({ kind: SHELLS[Math.floor(rand(k * 7 + 0.4) * 5)], x, y: 0.05 + 0.7 * rand(k * 5 + 0.8), dir: 0, spread: 0, power: 0.8 + 0.6 * rand(k + 0.1), n: 170, age: a, seed: (k * 29) % 991 });
  }
  volley(age - (SHOW_S - 4), 0.77, out);
  // Confetti cannons from both sides, a different kind each time, and paper raining all the while.
  const kinds = [PAPER, STREAMERS, FOIL, STARS];
  const shots = [0, 0.15, 0.3, 0.6, 5, 5.2, 10, 10.4, 16, 16.3, 24, 24.3, 33, 33.3, 43, 43.3];
  shots.forEach((at, i) => {
    const a = age - at;
    if (a < 0 || a > CONFETTI_LIFE) return;
    const kind = kinds[i % 4];
    for (const side of [-1, 1]) out.push({ kind, x: side * 1.02, y: -0.9, dir: -side * (0.45 + 0.1 * (i % 3)), spread: 0.85, power: 1.3,
      n: kind === STREAMERS ? 30 : 220, age: a, seed: i * 41 + side * 3 + 60 });
  });
  const pour = Math.min(1, age / 2) * Math.min(1, Math.max(0, SHOW_S + 6 - age) / 6);
  out.push({ kind: RAIN, x: 0, y: 1.1, dir: 0, spread: 0, power: pour, n: 260, age, seed: 9 });
  if (age < CONFETTI_LIFE) out.push({ kind: DUST, x: 0, y: 0.1, dir: 0, spread: 6.28, power: 1.6, n: 320, age, seed: 12 });
}
