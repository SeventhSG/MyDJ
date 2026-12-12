// Names for the Microsoft online voices: "fr-FR-HenriNeural" reads as "Henri, France".

import type { EdgeVoice } from "./engine";

const names = (type: "language" | "region" | "script") => {
  const d = new Intl.DisplayNames(["en"], { type });
  return (code: string) => {
    try {
      return d.of(code) ?? code;
    } catch {
      return code;
    }
  };
};
const langName = names("language");
const regionName = names("region");
const scriptName = names("script");

/** The parts of a voice id: language, script (sr-Latn), region, dialect (zh-CN-liaoning), name. */
export function voiceParts(id: string) {
  const p = id.split("-");
  const raw = (p.pop() ?? "").replace(/Neural$/, "");
  const name = raw.replace(/Multilingual$/, "");
  let script = "", region = "", dialect = "";
  for (const x of p.slice(1)) {
    if (/^[A-Z][a-z]{3}$/.test(x)) script = x;
    else if (/^[A-Z]{2}$/.test(x)) region = x;
    else dialect = x;
  }
  return { lang: p[0] ?? "", script, region, dialect, name, multilingual: raw.endsWith("Multilingual") };
}

export function languageName(code: string): string {
  return langName(code);
}

/** Where a voice is from: "United States", "Serbia, Latin", "China, Liaoning". */
export function voicePlace(id: string): string {
  const v = voiceParts(id);
  const bits = [v.region ? regionName(v.region) : ""];
  if (v.dialect) bits.push(v.dialect[0].toUpperCase() + v.dialect.slice(1));
  if (v.script) bits.push(scriptName(v.script));
  return bits.filter(Boolean).join(", ");
}

/** "Henri, France, male" (and "reads other languages too" for the multilingual ones). */
export function voiceLabel(v: EdgeVoice): string {
  const p = voiceParts(v.id);
  const bits = [p.name, voicePlace(v.id), v.gender.toLowerCase()];
  if (p.multilingual) bits.push("reads other languages too");
  return bits.filter(Boolean).join(", ");
}

/** "Henri (French, France)": a voice id on its own, for short mentions. */
export function voiceShort(id: string): string {
  const p = voiceParts(id);
  if (!p.name) return id;
  const place = voicePlace(id);
  return `${p.name} (${languageName(p.lang)}${place ? `, ${place}` : ""})`;
}

/** Every language with at least one voice, by English name. */
export function languages(voices: EdgeVoice[]): { code: string; name: string; count: number }[] {
  const n = new Map<string, number>();
  for (const v of voices) {
    const code = voiceParts(v.id).lang;
    n.set(code, (n.get(code) ?? 0) + 1);
  }
  return [...n.entries()]
    .map(([code, count]) => ({ code, name: languageName(code), count }))
    .sort((a, b) => a.name.localeCompare(b.name));
}
