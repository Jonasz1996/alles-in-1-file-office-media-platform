// Boeken (plugin boeken): het rekenwerk van de pagina, zonder React (model.test.ts). De lijst,
// Gewenst en de kalender komen alle drie uit GET /api/v1/boeken/bibliotheek/{id}.

import { collator, fold } from "../i18n";
import type { Author, Book, Format, Grab, Want } from "./api";

export type View = "bibliotheek" | "gewenst" | "activiteit" | "kalender" | "schrijver" | "boek";
export const VIEWS: readonly View[] = ["bibliotheek", "gewenst", "activiteit", "kalender", "schrijver", "boek"];
export type ListTab = "schrijvers" | "boeken";
export type Filter = "all" | "have" | "missing" | "monitored" | "busy";
export const FILTERS: readonly Filter[] = ["all", "have", "missing", "monitored", "busy"];
export type Sort = "title" | "author" | "year" | "added";
export const SORTS: readonly Sort[] = ["title", "author", "year", "added"];
/** Hoe een boek erbij staat: binnen, deels (e-book wel, luisterboek niet), bezig, ontbreekt, of
 * niet gevolgd (en niet binnen). */
export type Status = "have" | "partial" | "busy" | "missing" | "unmonitored";

const seg = encodeURIComponent;

export const HOME = "/boeken";

export function viewPath(view: View, id?: string | null): string {
  if (view === "bibliotheek") return HOME;
  return id ? `${HOME}/${view}/${seg(id)}` : `${HOME}/${view}`;
}

export const authorPath = (id: string): string => viewPath("schrijver", id);
export const bookPath = (id: string): string => viewPath("boek", id);

/** De weergave uit het adres (/boeken/:view?/:id?); onbekend wordt de bibliotheek. */
export function parseView(raw: string | undefined): View {
  return raw && (VIEWS as readonly string[]).includes(raw) ? (raw as View) : "bibliotheek";
}

/** De formaten die een boek wil. */
export function wants(want: Want): Format[] {
  return want === "both" ? ["ebook", "audiobook"] : [want];
}

export function status(book: Pick<Book, "have" | "missing" | "monitored" | "grab">): Status {
  const active = book.grab && (book.grab.state === "downloading" || book.grab.state === "importing");
  if (active) return "busy";
  if (book.missing.length === 0) return "have";
  if (book.have.length > 0) return "partial";
  return book.monitored ? "missing" : "unmonitored";
}

/** Al verschenen: een datum die voorbij is, of alleen een jaar dat niet in de toekomst ligt. */
export function released(book: Pick<Book, "release_date" | "year">, today: string): boolean {
  if (book.release_date) return book.release_date <= today;
  return book.year === null || book.year <= Number(today.slice(0, 4));
}

/** "Discworld #8", "Discworld", of null. */
export function seriesLabel(book: Pick<Book, "series" | "series_pos">): string | null {
  if (!book.series) return null;
  return book.series_pos ? `${book.series} #${book.series_pos}` : book.series;
}

export function matches(book: Book, author: Author | undefined, query: string): boolean {
  const q = fold(query.trim());
  if (!q) return true;
  return [book.title, book.series ?? "", author?.name ?? ""].some((s) => fold(s).includes(q));
}

export function filtered(books: readonly Book[], filter: Filter): Book[] {
  return books.filter((b) => {
    const s = status(b);
    if (filter === "have") return s === "have" || s === "partial";
    if (filter === "missing") return s === "missing" || s === "partial";
    if (filter === "monitored") return b.monitored;
    if (filter === "busy") return s === "busy";
    return true;
  });
}

export function sorted(books: readonly Book[], sort: Sort, authors: ReadonlyMap<string, Author>): Book[] {
  const byTitle = (a: Book, b: Book) => collator.compare(a.title, b.title);
  const out = [...books];
  if (sort === "title") return out.sort(byTitle);
  if (sort === "author")
    return out.sort(
      (a, b) =>
        collator.compare(authors.get(a.author_id)?.sort_name ?? "", authors.get(b.author_id)?.sort_name ?? "") ||
        bySeries(a, b) ||
        byTitle(a, b),
    );
  if (sort === "year") return out.sort((a, b) => (b.year ?? -1) - (a.year ?? -1) || byTitle(a, b));
  return out.sort((a, b) => b.added.localeCompare(a.added) || byTitle(a, b));
}

/** Binnen een reeks op nummer ("8" voor "10"), anders op jaar. */
function bySeries(a: Book, b: Book): number {
  if (a.series && a.series === b.series) {
    return (Number.parseFloat(a.series_pos ?? "") || 0) - (Number.parseFloat(b.series_pos ?? "") || 0);
  }
  return (a.year ?? 9999) - (b.year ?? 9999);
}

/** De boeken van een schrijver: per reeks op nummer, de rest op jaar. */
export function booksOf(books: readonly Book[], authorId: string): Book[] {
  return books.filter((b) => b.author_id === authorId).sort((a, b) => bySeries(a, b) || collator.compare(a.title, b.title));
}

export function authorsSorted(authors: readonly Author[], query: string): Author[] {
  const q = fold(query.trim());
  return authors
    .filter((a) => !q || fold(a.name).includes(q))
    .sort((a, b) => collator.compare(a.sort_name || a.name, b.sort_name || b.name));
}

/** Gewenst: gevolgde boeken van gevolgde schrijvers die iets missen en al verschenen zijn. */
export function wanted(books: readonly Book[], authors: ReadonlyMap<string, Author>, today: string): Book[] {
  return books
    .filter((b) => b.monitored && authors.get(b.author_id)?.monitored && b.missing.length > 0 && released(b, today))
    .sort((a, b) => collator.compare(a.title, b.title));
}

export interface Month {
  /** "2026-12", of "2027" voor boeken met alleen een jaar */
  key: string;
  books: Book[];
}

/** De kalender: verschenen in de laatste maand en wat nog komt (op datum, dan alleen een jaar). */
export function calendar(books: readonly Book[], today: string): Month[] {
  const from = monthsBack(today, 1);
  const year = Number(today.slice(0, 4));
  const groups = new Map<string, Book[]>();
  for (const b of books) {
    let key: string | null = null;
    if (b.release_date && b.release_date >= from) key = b.release_date.slice(0, 7);
    else if (!b.release_date && b.year !== null && b.year > year) key = String(b.year);
    if (key === null) continue;
    groups.set(key, [...(groups.get(key) ?? []), b]);
  }
  return [...groups.entries()]
    .sort(([a], [b]) => monthOrder(a).localeCompare(monthOrder(b)))
    .map(([key, list]) => ({
      key,
      books: list.sort((a, b) => (a.release_date ?? "").localeCompare(b.release_date ?? "") || collator.compare(a.title, b.title)),
    }));
}

/** Een jaar alleen komt na de maanden van dat jaar. */
function monthOrder(key: string): string {
  return key.length === 4 ? `${key}-99` : key;
}

function monthsBack(today: string, n: number): string {
  const d = new Date(`${today}T00:00:00Z`);
  d.setUTCMonth(d.getUTCMonth() - n);
  return d.toISOString().slice(0, 10);
}

/** Vandaag als "2026-12-07" (de datum van de browser). */
export function todayIso(now: Date = new Date()): string {
  const local = new Date(now.getTime() - now.getTimezoneOffset() * 60_000);
  return local.toISOString().slice(0, 10);
}

/** De gekozen bibliotheek: die uit het adres of de vorige keer, anders de eerste. */
export function pickLibrary(ids: readonly string[], ...choices: (string | null | undefined)[]): string | null {
  for (const c of choices) if (c && ids.includes(c)) return c;
  return ids[0] ?? null;
}

/** Andere titels uit een tekstvak: één per regel, zonder lege en dubbele. */
export function titlesFrom(text: string): string[] {
  const out: string[] = [];
  for (const line of text.split("\n")) {
    const v = line.trim();
    if (v && !out.some((x) => fold(x) === fold(v))) out.push(v);
  }
  return out.slice(0, 10);
}

/** Wat een editie aan een boek toevoegt: de hoes, het ISBN, de taal, en de titel als andere
 * titel (een Nederlandse uitgave heet vaak anders, en zo vindt het zoeken haar ook). */
export function fromEdition(
  book: { title: string; alt_titles: readonly string[] },
  edition: { title: string; isbn: string | null; language: string | null; cover_id: number | null },
): { cover_id?: number; isbn?: string; language?: string; alt_titles?: string[] } {
  const out: { cover_id?: number; isbn?: string; language?: string; alt_titles?: string[] } = {};
  if (edition.cover_id) out.cover_id = edition.cover_id;
  if (edition.isbn) out.isbn = edition.isbn;
  if (edition.language && /^[a-z]{3}$/.test(edition.language)) out.language = edition.language;
  const known = [book.title, ...book.alt_titles].map(fold);
  if (edition.title && !known.includes(fold(edition.title))) out.alt_titles = [...book.alt_titles, edition.title].slice(0, 10);
  return out;
}

/** Een formaat naar boven of beneden in de lijst (de volgorde is de voorkeur). */
export function move<T>(list: readonly T[], i: number, by: -1 | 1): T[] {
  const j = i + by;
  if (i < 0 || j < 0 || j >= list.length) return [...list];
  const out = [...list];
  [out[i], out[j]] = [out[j], out[i]];
  return out;
}

/** Een download in de rij: bezig of aan het importeren. */
export function active(g: Pick<Grab, "state">): boolean {
  return g.state === "downloading" || g.state === "importing";
}
