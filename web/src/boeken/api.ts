// Boeken (plugin boeken, vervangt Readarr; docs/boeken.md): de types en verzoeken van
// api/app/routers/boeken.py. Lezen mag iedereen die de bibliotheek ziet (ook een gast met een
// deling); toevoegen, zoeken, downloaden en de instellingen alleen een beheerder.

import { api } from "../api";

export const API = "/api/v1/boeken";

export type Format = "ebook" | "audiobook";
export type Want = Format | "both";
export type Source = "openlibrary" | "readarr" | "lokaal";
export type GrabStateName = "downloading" | "importing" | "imported" | "failed";
/** Waarom een release niet past (app/boeken/formats.py judge). */
export type Reason =
  | "blocked"
  | "title"
  | "pack"
  | "not_audio"
  | "audio"
  | "format"
  | "language"
  | "seeders"
  | "too_large"
  | "too_small";
export type Lang = "nl" | "en" | "de" | "fr" | "es" | "it";
export const LANGS: readonly Lang[] = ["nl", "en", "de", "fr", "es", "it"];
/** De taal van een boek (MARC, zoals Open Library): de talen van de instellingen. */
export const MARC: Readonly<Record<Lang, string>> = {
  nl: "dut",
  en: "eng",
  de: "ger",
  fr: "fre",
  es: "spa",
  it: "ita",
};

export interface LibraryRef {
  id: string;
  name: string;
  root_id: string;
  mine: boolean;
  can_edit: boolean;
  copies: 1 | 2 | 3 | null;
  authors: number;
  books: number;
}

export interface Overview {
  admin: boolean;
  /** qBittorrent en Prowlarr (of een zoekbron van een plugin) zijn ingesteld */
  ready: boolean;
  libraries: LibraryRef[];
  default_copies: number | null;
  split: boolean;
}

export interface Author {
  id: string;
  name: string;
  sort_name: string;
  photo: string | null;
  monitored: boolean;
  monitor_new: "all" | "none";
  want: Want;
  path: string | null;
  folder_id: string | null;
  source: Source;
  ol_key: string | null;
  books: number;
  have: number;
  size: number;
}

export interface GrabState {
  id: string;
  format: Format;
  state: GrabStateName;
  progress: number;
}

export interface Book {
  id: string;
  author_id: string;
  title: string;
  year: number | null;
  /** "2026-03-01" */
  release_date: string | null;
  series: string | null;
  series_pos: string | null;
  /** MARC: dut, eng, … */
  language: string | null;
  monitored: boolean;
  want: Want;
  have: Format[];
  missing: Format[];
  size: number;
  cover: string | null;
  source: Source;
  added: string;
  grab: GrabState | null;
}

export interface LibraryView {
  id: string;
  name: string;
  root_id: string;
  can_edit: boolean;
  authors: Author[];
  books: Book[];
  unmatched: number;
  truncated: boolean;
}

export interface AuthorDetail extends Author {
  library_id: string;
  bio: string | null;
  ids: Record<string, string>;
  refreshed_at: string | null;
}

export interface BookFile {
  id: string;
  name: string;
  size: number;
  kind: Format;
  format: string;
}

export interface Entry {
  node_id: string;
  folder_id: string | null;
  path: string;
  dir: boolean;
}

export interface Grab {
  id: string;
  book_id: string;
  book: string;
  author: string;
  format: Format;
  release: string;
  indexer: string;
  size: number;
  quality: string;
  state: GrabStateName;
  progress: number;
  reason: string | null;
  created_at: string;
  done_at: string | null;
  /** Live uit qBittorrent, alleen tijdens het downloaden */
  stage: string | null;
  speed: number | null;
  eta: number | null;
  seeds: number | null;
}

export interface BookDetail extends Book {
  library_id: string;
  author: string;
  alt_titles: string[];
  isbn: string | null;
  pages: number | null;
  description: string | null;
  ol_key: string | null;
  path: string | null;
  files: BookFile[];
  entries: Entry[];
  grabs: Grab[];
  can_edit: boolean;
}

export interface Lookup {
  key: string;
  kind: "author" | "book";
  title: string;
  subtitle: string | null;
  authors: string[];
  author_key: string | null;
  year: number | null;
  editions: number;
  languages: string[];
  cover: string | null;
  detail: string | null;
  /** Al in de bibliotheek: het id */
  added: string | null;
}

export interface Edition {
  key: string;
  title: string;
  language: string | null;
  isbn: string | null;
  year: number | null;
  pages: number | null;
  publisher: string | null;
  cover_id: number | null;
  cover: string | null;
}

export interface Release {
  n: number;
  title: string;
  indexer: string;
  size: number;
  seeders: number;
  leechers: number;
  published: string | null;
  format: string | null;
  languages: string[];
  score: number;
  reasons: Reason[];
  ok: boolean;
}

export interface Releases {
  token: string;
  results: Release[];
}

export interface Activity {
  queue: Grab[];
  history: Grab[];
}

export interface Settings {
  languages: Lang[];
  ebook_formats: string[];
  audio_formats: string[];
  min_seeders: number;
  min_editions: number;
  skip_no_year: boolean;
  skip_sets: boolean;
  rename: boolean;
}

export interface SettingsOut extends Settings {
  all_ebook_formats: string[];
  all_audio_formats: string[];
}

export interface ScanResult {
  books: number;
  new_authors: number;
  new_books: number;
  unmatched: number;
}

export interface ReadarrResult {
  version: string;
  authors: number;
  new_authors: number;
  books: number;
  new_books: number;
  with_files: number;
}

export type AuthorPatch = Partial<Pick<Author, "name" | "monitored" | "monitor_new" | "want">> & {
  books_monitored?: boolean;
};

export type BookPatch = Partial<
  Pick<
    BookDetail,
    "title" | "alt_titles" | "year" | "release_date" | "series" | "series_pos" | "isbn" | "language" | "monitored" | "want"
  >
> & { cover_id?: number };

const seg = encodeURIComponent;
const req = api.request.bind(api);

export const overview = (): Promise<Overview> => req<Overview>("GET", API);
export const library = (id: string): Promise<LibraryView> => req<LibraryView>("GET", `${API}/bibliotheek/${seg(id)}`);
export const author = (id: string): Promise<AuthorDetail> => req<AuthorDetail>("GET", `${API}/schrijvers/${seg(id)}`);
export const book = (id: string): Promise<BookDetail> => req<BookDetail>("GET", `${API}/boeken/${seg(id)}`);

export function lookup(q: string, kind: "schrijver" | "boek", libraryId: string | null): Promise<Lookup[]> {
  const params = new URLSearchParams({ q, soort: kind });
  if (libraryId) params.set("library", libraryId);
  return req<Lookup[]>("GET", `${API}/zoeken?${params}`);
}

export const addAuthor = (body: {
  library_id: string;
  ol_key: string;
  monitor: "all" | "future" | "none";
  want: Want;
  search: boolean;
}): Promise<AuthorDetail> => req<AuthorDetail>("POST", `${API}/schrijvers`, body);

export const changeAuthor = (id: string, patch: AuthorPatch): Promise<AuthorDetail> =>
  req<AuthorDetail>("PATCH", `${API}/schrijvers/${seg(id)}`, patch);
export const removeAuthor = (id: string): Promise<void> => req<void>("DELETE", `${API}/schrijvers/${seg(id)}`);
export const refreshAuthor = (id: string): Promise<AuthorDetail> =>
  req<AuthorDetail>("POST", `${API}/schrijvers/${seg(id)}/vernieuwen`);

export const addBook = (body: { library_id: string; ol_key: string; want: Want; search: boolean }): Promise<BookDetail> =>
  req<BookDetail>("POST", `${API}/boeken`, body);
export const changeBook = (id: string, patch: BookPatch): Promise<BookDetail> =>
  req<BookDetail>("PATCH", `${API}/boeken/${seg(id)}`, patch);
export const removeBook = (id: string): Promise<void> => req<void>("DELETE", `${API}/boeken/${seg(id)}`);
export const editions = (id: string): Promise<Edition[]> => req<Edition[]>("GET", `${API}/boeken/${seg(id)}/edities`);
export const searchNow = (id: string): Promise<void> => req<void>("POST", `${API}/boeken/${seg(id)}/zoeken`);
export const searchAll = (libraryId: string): Promise<{ books: number }> =>
  req<{ books: number }>("POST", `${API}/zoek-alles?${new URLSearchParams({ library: libraryId })}`);
export const releases = (id: string, format: Format): Promise<Releases> =>
  req<Releases>("GET", `${API}/boeken/${seg(id)}/releases?${new URLSearchParams({ format })}`);
export const pick = (id: string, token: string, n: number, format: Format): Promise<Grab> =>
  req<Grab>("POST", `${API}/boeken/${seg(id)}/releases`, { token, n, format });

export const activity = (): Promise<Activity> => req<Activity>("GET", `${API}/activiteit`);
/** Een download stoppen (en op de zwarte lijst), of een regel uit de geschiedenis halen. */
export const stopOrForget = (id: string): Promise<void> => req<void>("DELETE", `${API}/activiteit/${seg(id)}`);

export const settings = (): Promise<SettingsOut> => req<SettingsOut>("GET", `${API}/instellingen`);
export const saveSettings = (s: Settings): Promise<SettingsOut> => req<SettingsOut>("PUT", `${API}/instellingen`, s);
export const scan = (libraryId: string): Promise<ScanResult> =>
  req<ScanResult>("POST", `${API}/scannen?${new URLSearchParams({ library: libraryId })}`);
export const readarr = (body: { library_id: string; url: string; key: string }): Promise<ReadarrResult> =>
  req<ReadarrResult>("POST", `${API}/overnemen/readarr`, body);
