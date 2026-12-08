// Het gesprek bewaren op dit apparaat (localStorage, per gebruiker), zodat het blijft staan bij
// navigeren en herladen. Niet op de server: zo hoeft er geen tabel bij en blijft het privé.
// Afbeeldingen uit de browser (data) gaan niet mee: te groot; er blijft een vermelding staan.

import { Refs } from "./refs";
import type { Msg } from "./types";

const KEEP = 60;
const MAX_TOOL_TEXT = 4000;
const PREFIX = "assistent:gesprek:";
const PAGE_KEY = "assistent:pagina";
const REFS_PREFIX = "assistent:ids:";

export function key(userId: string): string {
  return PREFIX + userId;
}

/** Wat we bewaren: de laatste KEEP berichten, zonder grote afbeeldingen en lange tool-antwoorden,
 * en zonder een vraag om bevestiging die nog openstond (na herladen is die weg). */
export function forStorage(msgs: readonly Msg[]): Msg[] {
  return msgs.slice(-KEEP).map((m) => {
    const out: Msg = { ...m };
    if (out.images?.length) {
      out.images = out.images.filter((i) => i.file_id).map((i) => ({ file_id: i.file_id, label: i.label }));
      if (!out.images.length) delete out.images;
    }
    if (out.role === "tool" && out.content.length > MAX_TOOL_TEXT)
      out.content = `${out.content.slice(0, MAX_TOOL_TEXT)}…`;
    if (out.state === "pending" || out.state === "running") out.state = "denied";
    return out;
  });
}

export function load(userId: string): Msg[] {
  try {
    const raw = JSON.parse(localStorage.getItem(key(userId)) ?? "[]");
    return Array.isArray(raw)
      ? raw.filter((m): m is Msg => !!m && typeof m === "object" && typeof m.role === "string")
      : [];
  } catch {
    return [];
  }
}

export function save(userId: string, msgs: readonly Msg[]): void {
  try {
    if (msgs.length) localStorage.setItem(key(userId), JSON.stringify(forStorage(msgs)));
    else localStorage.removeItem(key(userId));
  } catch {
    /* vol of uitgeschakeld: dan alleen in het geheugen */
  }
}

/** De korte ids van het gesprek (refs.ts): n3 blijft n3 na herladen. */
export function loadRefs(userId: string): Refs {
  try {
    const raw: unknown = JSON.parse(localStorage.getItem(REFS_PREFIX + userId) ?? "[]");
    const pairs = Array.isArray(raw)
      ? raw.filter(
          (p): p is [string, string] =>
            Array.isArray(p) && p.length === 2 && typeof p[0] === "string" && typeof p[1] === "string",
        )
      : [];
    return new Refs(pairs);
  } catch {
    return new Refs();
  }
}

export function saveRefs(userId: string, refs: Refs): void {
  try {
    if (refs.size) localStorage.setItem(REFS_PREFIX + userId, JSON.stringify(refs.pairs()));
    else localStorage.removeItem(REFS_PREFIX + userId);
  } catch {
    /* vol of uitgeschakeld: dan alleen in het geheugen */
  }
}

export function pagePref(): boolean {
  try {
    return localStorage.getItem(PAGE_KEY) !== "uit";
  } catch {
    return true;
  }
}

export function setPagePref(on: boolean): void {
  try {
    localStorage.setItem(PAGE_KEY, on ? "aan" : "uit");
  } catch {
    /* niet bewaard */
  }
}

/** Wat naar de server gaat: zonder wat alleen voor het paneel is. Een tool-aanroep zonder
 * antwoord (afgebroken) krijgt er een, anders klopt het gesprek niet meer voor het model. */
export function forServer(msgs: readonly Msg[]): Record<string, unknown>[] {
  const out: Record<string, unknown>[] = [];
  // Van de schermafbeeldingen (Scherm meesturen) alleen de nieuwste: de oudere zijn voorbij en
  // kosten veel plaats in het venster van het model
  let lastShot = -1;
  msgs.forEach((m, i) => {
    if (m.images?.some((x) => x.scherm && x.data)) lastShot = i;
  });
  for (let i = 0; i < msgs.length; i++) {
    const m = msgs[i];
    if (m.role === "assistant" && !m.content && !m.tool_calls?.length) continue;
    const wire: Record<string, unknown> = { role: m.role, content: m.content };
    const images = (m.images ?? [])
      .filter((x) => (x.file_id || x.data) && (!x.scherm || i === lastShot))
      .map((x) => (x.file_id ? { file_id: x.file_id } : { data: x.data }));
    if (images.length) wire.images = images;
    if (m.tool_calls?.length)
      wire.tool_calls = m.tool_calls.map((c) => ({ id: c.id, name: c.name, arguments: c.arguments }));
    if (m.tool_name) wire.tool_name = m.tool_name;
    out.push(wire);
    if (m.role === "assistant" && m.tool_calls?.length) {
      const answered = new Set(
        msgs
          .slice(i + 1)
          .filter((x) => x.role === "tool")
          .map((x) => x.tool_call_id),
      );
      for (const c of m.tool_calls) {
        if (!answered.has(c.id)) out.push({ role: "tool", content: "Afgebroken.", tool_name: c.name });
      }
    }
  }
  return out;
}
