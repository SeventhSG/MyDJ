// The equalizer bands and presets, shared by the phone app (its own sound) and the computer (eq.rs).

export const EQ_MAX = 12;
export const BANDS = [
  { hz: 60, label: "60" }, { hz: 150, label: "150" }, { hz: 400, label: "400" },
  { hz: 1000, label: "1k" }, { hz: 2400, label: "2.4k" }, { hz: 12000, label: "12k" },
] as const;
export const PRESETS: { name: string; gains: number[] }[] = [
  { name: "Flat", gains: [0, 0, 0, 0, 0, 0] },
  { name: "More bass", gains: [6, 4, 1, 0, 0, 0] },
  { name: "Less bass", gains: [-6, -4, -1, 0, 0, 0] },
  { name: "Vocals", gains: [-3, -1, 1, 4, 3, 0] },
  { name: "Bright", gains: [0, 0, 0, 1, 3, 5] },
  { name: "Party", gains: [5, 3, -1, 0, 2, 4] },
  { name: "Small speaker", gains: [-6, 2, 3, 2, 1, 2] },
];

/** Six gains in dB within range, or null. */
export function validGains(g: unknown): number[] | null {
  return Array.isArray(g) && g.length === BANDS.length && g.every((v) => typeof v === "number" && Math.abs(v) <= EQ_MAX) ? g : null;
}
export const presetName = (gains: number[]) => PRESETS.find((p) => p.gains.every((g, i) => g === gains[i]))?.name ?? "Custom";
