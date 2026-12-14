// Eigen voorinstellingen bij Afbeeldingen omzetten (backlog-tools punt 96), per browser in
// localStorage. Een gemak: werkt localStorage niet (privévenster, opslag uit), dan blijven ze
// alleen deze sessie. Bij het lezen telt alleen wat in de vorm van de standaardopties past.

const KEY = "platform.tools.convertPresets";
export const MAX_PRESETS = 12;
export const MAX_NAME = 40;

export interface Preset<T> {
  name: string;
  opts: Partial<T>;
}

/** Alleen de sleutels uit `template`, met hetzelfde soort waarde (geen geneste objecten). */
export function cleanOpts<T extends object>(raw: unknown, template: T, skip: readonly string[] = []): Partial<T> {
  const out: Record<string, unknown> = {};
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return out as Partial<T>;
  for (const [k, v] of Object.entries(raw as Record<string, unknown>)) {
    if (skip.includes(k) || !Object.hasOwn(template, k)) continue;
    const want = (template as Record<string, unknown>)[k];
    if (typeof want === "object" || typeof v !== typeof want) continue;
    if (typeof v === "number" && !Number.isFinite(v)) continue;
    if (typeof v === "string" && v.length > 200) continue;
    out[k] = v;
  }
  return out as Partial<T>;
}

/** Een naam: zonder spaties aan de randen, hooguit MAX_NAME tekens. */
export function presetName(name: string): string {
  return name.replace(/\s+/g, " ").trim().slice(0, MAX_NAME);
}

/** De lijst na bewaren: dezelfde naam vervangt (en komt achteraan), hooguit MAX_PRESETS. */
export function withPreset<T>(list: Preset<T>[], name: string, opts: Partial<T>): Preset<T>[] {
  const n = presetName(name);
  if (!n) return list;
  const rest = list.filter((p) => p.name.toLowerCase() !== n.toLowerCase());
  return [...rest, { name: n, opts }].slice(-MAX_PRESETS);
}

export function withoutPreset<T>(list: Preset<T>[], name: string): Preset<T>[] {
  return list.filter((p) => p.name !== name);
}

export function parsePresets<T extends object>(text: string | null, template: T, skip: readonly string[] = []): Preset<T>[] {
  let raw: unknown;
  try {
    raw = JSON.parse(text ?? "[]");
  } catch {
    return [];
  }
  if (!Array.isArray(raw)) return [];
  const out: Preset<T>[] = [];
  for (const item of raw) {
    if (!item || typeof item !== "object") continue;
    const name = presetName(typeof item.name === "string" ? item.name : "");
    if (!name || out.some((p) => p.name === name)) continue;
    out.push({ name, opts: cleanOpts(item.opts, template, skip) });
  }
  return out.slice(-MAX_PRESETS);
}

export function loadPresets<T extends object>(template: T, skip: readonly string[] = []): Preset<T>[] {
  try {
    return parsePresets(localStorage.getItem(KEY), template, skip);
  } catch {
    return [];
  }
}

export function storePresets<T>(list: Preset<T>[]): void {
  try {
    localStorage.setItem(KEY, JSON.stringify(list));
  } catch {
    // niet bewaard; deze sessie werkt het wel
  }
}
