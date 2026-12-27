import { invalidateColors } from "./colors";

// Ten themes and a seasonal one. Each one locks a single accent across the whole app; red is reserved for errors
// and never used as an accent. Dark themes use off-black, never pure black.

export type Theme = {
  id: string;
  name: string;
  dark: boolean;
  bg: string;        // window
  panel: string;     // raised surfaces (decks, mixer)
  well: string;      // recessed surfaces (waveforms, inputs)
  line: string;      // hairlines
  text: string;
  muted: string;
  accent: string;
  accentInk: string; // text on top of the accent
};

export const THEMES: Theme[] = [
  { id: "signal", name: "Signal", dark: true, bg: "#0b0c0d", panel: "#131416", well: "#08090a", line: "#222429", text: "#e8e6e1", muted: "#7d8086", accent: "#ff6a2b", accentInk: "#160803" },
  { id: "ice", name: "Ice", dark: true, bg: "#0b0e13", panel: "#121821", well: "#080b10", line: "#1f2834", text: "#e4ecf4", muted: "#8291a3", accent: "#7cc8ff", accentInk: "#04121e" },
  { id: "acid", name: "Acid", dark: true, bg: "#0c0d0b", panel: "#151713", well: "#090a08", line: "#252821", text: "#ebeee4", muted: "#8a9081", accent: "#c6f24e", accentInk: "#121803" },
  { id: "mono", name: "Mono", dark: true, bg: "#0e0e0e", panel: "#171717", well: "#0a0a0a", line: "#2a2a2a", text: "#ecebe8", muted: "#8d8c89", accent: "#f1efe9", accentInk: "#111111" },
  { id: "ember", name: "Ember", dark: true, bg: "#100d0b", panel: "#1a1512", well: "#0b0908", line: "#2c241f", text: "#f0e8e1", muted: "#9a8d82", accent: "#ffb547", accentInk: "#1c1002" },
  { id: "orchid", name: "Orchid", dark: true, bg: "#0e0c12", panel: "#17141d", well: "#0a090d", line: "#28232f", text: "#ece7f2", muted: "#8f879b", accent: "#b99bff", accentInk: "#140c26" },
  { id: "bloom", name: "Bloom", dark: true, bg: "#100c0e", panel: "#1a1417", well: "#0b0809", line: "#2c2227", text: "#f2e8ec", muted: "#9b8a91", accent: "#ff86b0", accentInk: "#22070f" },
  { id: "reactor", name: "Reactor", dark: true, bg: "#0a0f0e", panel: "#111917", well: "#070b0a", line: "#1e2a27", text: "#e2efeb", muted: "#7f948f", accent: "#4ff0c0", accentInk: "#03180f" },
  { id: "daylight", name: "Daylight", dark: false, bg: "#eceef1", panel: "#f7f8fa", well: "#e1e4e8", line: "#cfd4da", text: "#15181c", muted: "#5d646d", accent: "#1f5eff", accentInk: "#ffffff" },
  { id: "studio", name: "Studio", dark: false, bg: "#e9ebe9", panel: "#f5f6f4", well: "#dde0dd", line: "#c9cdc9", text: "#161917", muted: "#5b625d", accent: "#0f8a6c", accentInk: "#ffffff" },
  // The season: pine at night and gold lights. Not red: red stays for errors, even at Christmas.
  { id: "holiday", name: "Holiday", dark: true, bg: "#0a1411", panel: "#0f1e19", well: "#060d0a", line: "#1c3027", text: "#f4efe3", muted: "#93a69b", accent: "#e6b94f", accentInk: "#1b1403" },
];

/** The holiday theme between 1 December and 6 January when `on`, else null. */
export function seasonalTheme(on: boolean, d = new Date()): string | null {
  const m = d.getMonth();
  return on && (m === 11 || (m === 0 && d.getDate() <= 6)) ? "holiday" : null;
}

export function applyTheme(id: string): Theme {
  const t = THEMES.find((x) => x.id === id) ?? THEMES[0];
  const r = document.documentElement.style;
  r.setProperty("--bg", t.bg);
  r.setProperty("--panel", t.panel);
  r.setProperty("--well", t.well);
  r.setProperty("--line", t.line);
  r.setProperty("--text", t.text);
  r.setProperty("--muted", t.muted);
  r.setProperty("--accent", t.accent);
  r.setProperty("--accent-ink", t.accentInk);
  // Steps between the theme's own colours: caps sit a little above the panel, a brighter hairline
  // for hover and edges, and a second text tone for values.
  r.setProperty("--raise", `color-mix(in oklab, ${t.panel} 90%, ${t.text})`);
  r.setProperty("--line-hi", `color-mix(in oklab, ${t.line} 82%, ${t.text})`);
  r.setProperty("--text-2", `color-mix(in oklab, ${t.text} 74%, ${t.panel})`);
  document.documentElement.dataset.mode = t.dark ? "dark" : "light";
  document.documentElement.dataset.theme = t.id;
  // The phone app paints the strips around the page (clock, gesture bar) in the page's colour.
  (window as unknown as { MyDJApp?: { theme?(hex: string): void } }).MyDJApp?.theme?.(t.bg);
  window.dispatchEvent(new Event("mydj-theme"));   // PhoneApp then sets each strip to the colour next to it
  invalidateColors();
  return t;
}
