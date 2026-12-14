// Opmerkingen bij mappen en bestanden (BACKLOG punt 33; api/app/routers/comments.py).

import { api } from "../api";

export interface Comment {
  id: string;
  at: string;
  text: string;
  author_id: string | null;
  author_name: string | null;
  mine: boolean;
  can_delete: boolean;
}

export const MAX_TEXT = 2000;

/** Wie het ziet en dus te @vermelden is (BACKLOG punt 49). */
export interface Person {
  id: string;
  name: string;
}

export function listComments(nodeId: string): Promise<{ comments: Comment[]; more: boolean; people?: Person[] }> {
  return api.request("GET", `/api/v1/files/${encodeURIComponent(nodeId)}/comments`);
}

export function addComment(nodeId: string, text: string): Promise<Comment> {
  return api.request<Comment>("POST", `/api/v1/files/${encodeURIComponent(nodeId)}/comments`, { text });
}

export function removeComment(id: string): Promise<void> {
  return api.request<void>("DELETE", `/api/v1/comments/${encodeURIComponent(id)}`);
}

/** Wat er te plaatsen valt: de tekst zonder spaties eromheen, of null als er niets staat. */
export function postable(text: string): string | null {
  const clean = text.trim();
  return clean && clean.length <= MAX_TEXT ? clean : null;
}

// --- @vermelden (BACKLOG punt 49) ---

/** Het stuk na een @ vlak voor de cursor ("@Ev" → "Ev"), of null als je geen naam typt. Een naam
 * mag een spatie hebben, maar geen regeleinde, en de @ staat aan het begin of na een spatie. */
export function mentionQuery(text: string, caret: number): string | null {
  const before = text.slice(0, caret);
  const at = before.lastIndexOf("@");
  if (at < 0 || (at > 0 && !/\s|\(/.test(before[at - 1]))) return null;
  const query = before.slice(at + 1);
  if (query.length > 40 || /[\n@]/.test(query)) return null;
  return query;
}

/** Wie bij die query past: de naam begint ermee (of een woord in de naam), zonder jezelf. */
export function suggestions(people: readonly Person[], query: string, me: string | null, max = 6): Person[] {
  const q = query.toLowerCase();
  return people
    .filter((p) => p.id !== me)
    .filter((p) => {
      const name = p.name.toLowerCase();
      return name.startsWith(q) || name.split(/\s+/).some((w) => w.startsWith(q));
    })
    .slice(0, max);
}

/** Zet "@Naam " op de plaats van de getypte @query; geeft de nieuwe tekst en cursor. */
export function insertMention(text: string, caret: number, name: string): { text: string; caret: number } {
  const at = text.slice(0, caret).lastIndexOf("@");
  const start = at < 0 ? caret : at;
  // Een spatie erachter, tenzij er al een spatie of leesteken volgt
  const inserted = /^[\s.,;:!?)]/.test(text.slice(caret)) ? `@${name}` : `@${name} `;
  return { text: text.slice(0, start) + inserted + text.slice(caret), caret: start + inserted.length };
}

/** De tekst in stukken: gewone tekst en @Naam van iemand die het ziet (de langste naam wint),
 * zoals de server ze telt. */
export function splitMentions(text: string, names: readonly string[]): { text: string; mention: boolean }[] {
  const sorted = [...names].filter(Boolean).sort((a, b) => b.length - a.length);
  if (!sorted.length) return [{ text, mention: false }];
  const escaped = sorted.map((n) => n.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  const re = new RegExp(`(?<![\\p{L}\\p{N}_@])@(?:${escaped.join("|")})(?![\\p{L}\\p{N}_])`, "giu");
  const out: { text: string; mention: boolean }[] = [];
  let last = 0;
  for (const m of text.matchAll(re)) {
    const i = m.index ?? 0;
    if (i > last) out.push({ text: text.slice(last, i), mention: false });
    out.push({ text: m[0], mention: true });
    last = i + m[0].length;
  }
  if (last < text.length) out.push({ text: text.slice(last), mention: false });
  return out;
}
