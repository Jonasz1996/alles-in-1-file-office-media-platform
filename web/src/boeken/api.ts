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
  | "too_small"
  | "required"
  | "ignored"
  | "not_better";
export type Protocol = "torrent" | "usenet";
/** Welke boeken van een nieuwe schrijver gevolgd worden (Monitor van Readarr). */
export type Monitor = "all" | "future" | "missing" | "existing" | "first" | "latest" | "none";
export const MONITORS: readonly Monitor[] = ["all", "future", "missing", "existing", "first", "latest", "none"];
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
  /** De soorten die er zijn maar een beter formaat kunnen krijgen (Verbeteren tot) */
  upgrade: Format[];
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
  protocol: Protocol;
  /** Live uit qBittorrent, SABnzbd of NZBGet, alleen tijdens het downloaden */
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
  protocol: Protocol;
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
  /** Een beter formaat zoeken tot het formaat van "verbeteren tot" (cutoff van Readarr) */
  upgrade: boolean;
  ebook_cutoff: string;
  audio_cutoff: string;
  min_pages: number;
  skip_no_isbn: boolean;
  skip_secondary: boolean;
  unknown_language: boolean;
  ignore_terms: string[];
  must_contain: string[];
  must_not_contain: string[];
  preferred: string[];
  max_ebook_mb: number;
  max_audio_mb: number;
  rss: boolean;
  prefer_usenet: boolean;
  author_folder: string;
  book_folder: string;
  file_name: string;
}

/** De instellingen die Overnemen uit Readarr kan zetten (ReadarrResult.settings). */
export const SETTING_KEYS = [
  "languages",
  "unknown_language",
  "min_pages",
  "skip_no_isbn",
  "skip_no_year",
  "skip_sets",
  "skip_secondary",
  "ignore_terms",
  "ebook_formats",
  "ebook_cutoff",
  "audio_formats",
  "audio_cutoff",
  "upgrade",
  "must_contain",
  "must_not_contain",
  "preferred",
  "rename",
  "author_folder",
  "book_folder",
  "file_name",
] as const satisfies readonly (keyof Settings)[];
export type SettingKey = (typeof SETTING_KEYS)[number];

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
  /** De instellingen die uit Readarr kwamen (leeg zonder "ook de instellingen") */
  settings: string[];
}

/** Readarr naast de bibliotheek (Vergelijken; verandert niets). */
export interface Compare {
  version: string;
  authors: number;
  books: number;
  monitored: number;
  with_files: number;
  files: number;
  here_authors: number;
  here_books: number;
  here_monitored: number;
  here_with_files: number;
  here_files: number;
  missing_authors: string[];
  missing_books: string[];
  missing_files: string[];
}

export type ListKind = "goodreads" | "ol_shelf" | "ol_list" | "csv";
export const LIST_KINDS: readonly ListKind[] = ["goodreads", "ol_shelf", "ol_list", "csv"];

/** Een lijst (Import list van Readarr): een Goodreads-plank, een Open Library-plank of -lijst,
 * of een CSV-export. */
export interface BookList {
  id: string;
  kind: ListKind;
  name: string;
  source: string;
  library_id: string;
  monitor: boolean;
  want: Want;
  search: boolean;
  enabled: boolean;
  shelf: string;
  synced_at: string | null;
  error: string | null;
  added: number;
  missed: number;
  waiting: number;
  seen: number;
}

export interface ListIn {
  kind: ListKind;
  name: string;
  source: string;
  library_id: string;
  monitor: boolean;
  want: Want;
  search: boolean;
  csv?: string;
  shelf?: string;
}

export type ListPatch = Partial<Pick<BookList, "name" | "monitor" | "want" | "search" | "enabled">>;

export interface Exclusions {
  authors: { key: string; name: string }[];
  books: { key: string; title: string; author_id: string; author: string }[];
}

export type BookAction = "monitor" | "unmonitor" | "want" | "search" | "delete";
export type AuthorAction = "monitor" | "unmonitor" | "monitor_new" | "want" | "search" | "refresh" | "delete";

export interface BulkIn {
  library_id: string;
  target: "books" | "authors";
  ids: string[];
  action: BookAction | AuthorAction;
  want?: Want;
  monitor_new?: "all" | "none";
  files?: boolean;
  exclude?: boolean;
}

export interface Move {
  book_id: string;
  book: string;
  old: string;
  new: string;
  dir: boolean;
}

export interface Organized {
  moves: Move[];
  done: number;
  failed: { path: string; reason: string }[];
  truncated: boolean;
}

export type UsenetClient = "sabnzbd" | "nzbget";

export interface UsenetOut {
  client: UsenetClient | null;
  url: string;
  username: string;
  category: string;
  remote_path: string;
  key_set: boolean;
  password_set: boolean;
  /** Waar het platform de klare downloads ziet (de map import/usenet) */
  local_path: string;
}

export interface UsenetIn {
  client: UsenetClient | null;
  url: string;
  /** Leeg laten: de bewaarde sleutel blijft; "" met clear: weg */
  key: string | null;
  username: string;
  password: string | null;
  category: string;
  remote_path: string;
}

export type CheckName = "torrents" | "usenet" | "prowlarr" | "rss" | "openlibrary" | "lists" | "library";
export const CHECKS: readonly CheckName[] = ["torrents", "usenet", "prowlarr", "rss", "openlibrary", "lists", "library"];

export interface Check {
  name: string;
  ok: boolean;
  configured: boolean;
  detail: string | null;
  at: string | null;
}

export interface Status {
  checks: Check[];
  rss_minutes: number;
  search_hours: number;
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
  monitor: Monitor;
  monitor_new?: "all" | "none";
  want: Want;
  search: boolean;
}): Promise<AuthorDetail> => req<AuthorDetail>("POST", `${API}/schrijvers`, body);

/** Weghalen: met files ook de bestanden (naar de prullenbak), met exclude komt het niet terug. */
export interface RemoveOptions {
  files: boolean;
  exclude: boolean;
}

function removeQuery(o: RemoveOptions): string {
  return new URLSearchParams({ bestanden: String(o.files), uitsluiten: String(o.exclude) }).toString();
}

export const changeAuthor = (id: string, patch: AuthorPatch): Promise<AuthorDetail> =>
  req<AuthorDetail>("PATCH", `${API}/schrijvers/${seg(id)}`, patch);
export const removeAuthor = (id: string, o: RemoveOptions): Promise<void> =>
  req<void>("DELETE", `${API}/schrijvers/${seg(id)}?${removeQuery(o)}`);
export const refreshAuthor = (id: string): Promise<AuthorDetail> =>
  req<AuthorDetail>("POST", `${API}/schrijvers/${seg(id)}/vernieuwen`);

export const addBook = (body: { library_id: string; ol_key: string; want: Want; search: boolean }): Promise<BookDetail> =>
  req<BookDetail>("POST", `${API}/boeken`, body);
export const changeBook = (id: string, patch: BookPatch): Promise<BookDetail> =>
  req<BookDetail>("PATCH", `${API}/boeken/${seg(id)}`, patch);
export const removeBook = (id: string, o: RemoveOptions): Promise<void> =>
  req<void>("DELETE", `${API}/boeken/${seg(id)}?${removeQuery(o)}`);
export const editions = (id: string): Promise<Edition[]> => req<Edition[]>("GET", `${API}/boeken/${seg(id)}/edities`);
export const searchNow = (id: string): Promise<void> => req<void>("POST", `${API}/boeken/${seg(id)}/zoeken`);
/** Alles zoeken wat ontbreekt, of (beter) alles wat een beter formaat kan krijgen. */
export const searchAll = (libraryId: string, soort: "ontbrekend" | "beter" = "ontbrekend"): Promise<{ books: number }> =>
  req<{ books: number }>("POST", `${API}/zoek-alles?${new URLSearchParams({ library: libraryId, soort })}`);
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
export const readarr = (body: { library_id: string; url: string; key: string; settings: boolean }): Promise<ReadarrResult> =>
  req<ReadarrResult>("POST", `${API}/overnemen/readarr`, body);
export const compareReadarr = (body: { library_id: string; url: string; key: string }): Promise<Compare> =>
  req<Compare>("POST", `${API}/overnemen/readarr/vergelijken`, body);

// --- 13-12: alles van Readarr (api/app/routers/boeken_meer.py) ---------------------------------

export const lists = (): Promise<BookList[]> => req<BookList[]>("GET", `${API}/lijsten`);
export const addList = (body: ListIn): Promise<BookList> => req<BookList>("POST", `${API}/lijsten`, body);
export const changeList = (id: string, patch: ListPatch): Promise<BookList> =>
  req<BookList>("PATCH", `${API}/lijsten/${seg(id)}`, patch);
export const removeList = (id: string): Promise<void> => req<void>("DELETE", `${API}/lijsten/${seg(id)}`);
export const syncList = (id: string): Promise<BookList> => req<BookList>("POST", `${API}/lijsten/${seg(id)}/nu`);

export const exclusions = (libraryId: string): Promise<Exclusions> =>
  req<Exclusions>("GET", `${API}/uitsluitingen?${new URLSearchParams({ library: libraryId })}`);
export const include = (libraryId: string, key: string): Promise<void> =>
  req<void>("DELETE", `${API}/uitsluitingen?${new URLSearchParams({ library: libraryId, key })}`);

export const bulk = (body: BulkIn): Promise<{ changed: number }> => req<{ changed: number }>("POST", `${API}/bulk`, body);
export const merge = (body: { kind: "book" | "author"; keep: string; gone: string }): Promise<{ id: string }> =>
  req<{ id: string }>("POST", `${API}/samenvoegen`, body);
export const organize = (body: {
  library_id: string;
  book_ids?: string[];
  author_ids?: string[];
  apply: boolean;
}): Promise<Organized> => req<Organized>("POST", `${API}/ordenen`, body);

export const usenet = (): Promise<UsenetOut> => req<UsenetOut>("GET", `${API}/usenet`);
export const saveUsenet = (body: UsenetIn): Promise<UsenetOut> => req<UsenetOut>("PUT", `${API}/usenet`, body);
export const testUsenet = (body: UsenetIn): Promise<{ version: string }> =>
  req<{ version: string }>("POST", `${API}/usenet/test`, body);

export const status = (): Promise<Status> => req<Status>("GET", `${API}/status`);
export const rssNow = (): Promise<{ releases: number; chosen: number }> =>
  req<{ releases: number; chosen: number }>("POST", `${API}/rss`);

/** De iCal-link van de kalender (het pad met de geheime sleutel), of null. */
export const feed = (): Promise<{ path: string | null }> => req<{ path: string | null }>("GET", `${API}/kalender`);
export const newFeed = (): Promise<{ path: string | null }> => req<{ path: string | null }>("POST", `${API}/kalender`);
export const stopFeed = (): Promise<void> => req<void>("DELETE", `${API}/kalender`);
