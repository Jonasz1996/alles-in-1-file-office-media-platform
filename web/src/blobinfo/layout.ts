// De volgorde en de dichtgeklapte blokken van je opslag bovenaan Mijn bestanden (Jonas 8-12:
// "elke bibliotheek ook mogelijkheid om open en dicht te klappen ... en verschuiven van
// volgorde"). Pure stukjes, getest in blobinfo.test.ts; de server bewaart ze per gebruiker
// (PUT /api/v1/blobinfo/layout). Een blok is een bibliotheek-id of OUTSIDE (Bestanden: wat buiten
// je bibliotheken valt).

export const OUTSIDE = "outside";

export interface Layout {
  order: string[];
  closed: string[];
}

/** De blokken in jouw volgorde: eerst zoals bewaard (wat er niet meer is valt weg), dan wat er
 * nieuw bij kwam, in de volgorde van ids. */
export function arrange(ids: readonly string[], order: readonly string[]): string[] {
  const known = new Set(ids);
  const first = [...new Set(order)].filter((id) => known.has(id));
  const placed = new Set(first);
  return [...first, ...ids.filter((id) => !placed.has(id))];
}

/** Eén plaats omhoog (-1) of omlaag (+1); aan de rand verandert er niets. */
export function move(order: readonly string[], id: string, delta: number): string[] {
  const from = order.indexOf(id);
  const to = from + delta;
  if (from < 0 || to < 0 || to >= order.length) return [...order];
  const out = order.filter((x) => x !== id);
  out.splice(to, 0, id);
  return out;
}

/** Losgelaten op target: ervoor, of erna (after). */
export function dropAt(order: readonly string[], id: string, target: string, after: boolean): string[] {
  if (id === target || !order.includes(id)) return [...order];
  const out = order.filter((x) => x !== id);
  const at = out.indexOf(target);
  if (at < 0) return [...order];
  out.splice(after ? at + 1 : at, 0, id);
  return out;
}

/** Open wordt dicht en omgekeerd. */
export function toggle(closed: readonly string[], id: string): string[] {
  return closed.includes(id) ? closed.filter((x) => x !== id) : [...closed, id];
}

/** Hoeveel mappen een open blok meteen toont; de rest na "Alle … mappen tonen". */
export const FIRST_FOLDERS = 48;

/** Mappen op naam zoals de lijst in Bestanden (hoofdletters en cijfers zoals een mens leest). */
export function byName<T extends { name: string }>(items: readonly T[]): T[] {
  return [...items].sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: "base" }));
}
