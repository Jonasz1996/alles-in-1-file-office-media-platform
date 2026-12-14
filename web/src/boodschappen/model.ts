// Boodschappen (plugin boodschappen): de vormen van de API en het groeperen per afdeling.

export interface ListSummary {
  id: string;
  name: string;
  owner: boolean;
  open: number;
  shared: boolean;
}

export interface Item {
  id: string;
  name: string;
  amount: string;
  note: string;
  category: string;
  checked: boolean;
  checked_at: string | null;
  added_by: string | null;
  recipe: string;
  created_at: string | null;
}

export interface Detail {
  list: { id: string; name: string; owner: boolean };
  members: { id: string; name: string; owner: boolean }[];
  items: Item[];
  categories: string[];
}

export interface Suggestion {
  name: string;
  category: string;
  times: number;
}

/** De open items per afdeling, in de volgorde van de winkel (categories); binnen een afdeling
 * zoals ze erop kwamen. Een onbekende afdeling komt achteraan. Afgevinkte items niet. */
export function groupItems(items: readonly Item[], categories: readonly string[]): { category: string; items: Item[] }[] {
  const order = new Map(categories.map((c, i) => [c, i]));
  const by = new Map<string, Item[]>();
  for (const i of items) {
    if (i.checked) continue;
    const list = by.get(i.category) ?? [];
    list.push(i);
    by.set(i.category, list);
  }
  return [...by.entries()]
    .sort(([a], [b]) => (order.get(a) ?? 999) - (order.get(b) ?? 999) || a.localeCompare(b))
    .map(([category, list]) => ({ category, items: list }));
}
