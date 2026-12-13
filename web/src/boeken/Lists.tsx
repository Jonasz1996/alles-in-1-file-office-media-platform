// Boeken: de lijsten van een bibliotheek. Schrijvers als raster, boeken als tabel of kaften (ook
// op de pagina van een schrijver en bij Gewenst), de reeksen en de kalender (met een iCal-link).
// Alles uit dezelfde LibraryView. Met een selectie (beheerder) een vinkje per schrijver of boek.

import { type JSX, type ReactNode, useCallback, useEffect, useMemo, useState } from "react";
import { errorText, fmt, t } from "../i18n";
import { Link } from "../links";
import { Button } from "../ui/Button";
import { confirm } from "../ui/dialogs";
import { Tabs } from "../ui/Tabs";
import { toast } from "../ui/toast";
import * as A from "./api";
import type { Author, Book, LibraryView } from "./api";
import type { Selection } from "./Manage";
import { authorPath, authorsSorted, bookPath, calendar, feedUrl, type Series, seriesLabel, seriesOf, upgradable, wanted } from "./model";
import { Cover, formatNames, monthLabel, StatusBadge, whenText } from "./parts";

/** Zoveel rijen tegelijk; de rest met Toon nog … (een bibliotheek kan duizenden boeken hebben). */
const PAGE = 250;

export function authorMap(lib: Pick<LibraryView, "authors">): Map<string, Author> {
  return new Map(lib.authors.map((a) => [a.id, a]));
}

export function AuthorsGrid({
  authors,
  query,
  selection,
}: {
  authors: readonly Author[];
  query: string;
  selection?: Selection;
}): JSX.Element {
  const [limit, setLimit] = useState(PAGE);
  const list = useMemo(() => authorsSorted(authors, query), [authors, query]);
  if (list.length === 0) return <p className="muted">{authors.length === 0 ? t("boeken.emptyAuthors") : t("boeken.noMatch")}</p>;
  return (
    <>
      {selection && <SelectAll ids={list.map((a) => a.id)} selection={selection} />}
      <ul className="boeken-authors">
        {list.slice(0, limit).map((a) => (
          <li key={a.id} className={selection?.ids.has(a.id) ? "is-picked" : undefined}>
            {selection && (
              <input
                type="checkbox"
                className="boeken-pick"
                checked={selection.ids.has(a.id)}
                aria-label={t("boeken.bulk.selectLabel", { name: a.name })}
                onChange={(e) => selection.toggle(a.id, e.target.checked)}
              />
            )}
            <Link to={authorPath(a.id)} className="boeken-author-card">
              <Cover src={a.photo} size="m" kind="author" />
              <span className="boeken-name">{a.name}</span>
              <span className="muted">
                {t("boeken.haveOf", { have: a.have, n: a.books })}
                {a.size ? ` · ${fmt.bytes(a.size)}` : ""}
              </span>
              {!a.monitored && <span className="boeken-status is-unmonitored">{t("boeken.status.unmonitored")}</span>}
            </Link>
          </li>
        ))}
      </ul>
      {list.length > limit && (
        <Button variant="link" onClick={() => setLimit((n) => n + PAGE)}>
          {t("boeken.showMore", { n: list.length - limit })}
        </Button>
      )}
    </>
  );
}

/** "Alles selecteren" boven een lijst: alles wat het filter toont, ook wat nog niet getoond is. */
function SelectAll({ ids, selection }: { ids: readonly string[]; selection: Selection }): JSX.Element {
  const all = ids.length > 0 && ids.every((id) => selection.ids.has(id));
  return (
    <label className="check boeken-select-all">
      <input type="checkbox" checked={all} onChange={(e) => selection.setAll(ids, e.target.checked)} />
      {t("boeken.bulk.selectAll")}
    </label>
  );
}

/** "Kan beter" bij een boek dat een beter formaat kan krijgen (Verbeteren tot). */
export function UpgradeBadge({ book }: { book: Pick<Book, "upgrade"> }): JSX.Element | null {
  const formats = book.upgrade ?? [];
  if (formats.length === 0) return null;
  return (
    <span className="boeken-status is-upgrade" title={t("boeken.upgradeHint", { formats: formatNames(formats) })}>
      {t("boeken.upgradeBadge")}
    </span>
  );
}

/**
 * De boeken als tabel. Met monitor een vinkje Volgen per boek (beheerder, op de pagina van een
 * schrijver), met action een knop per rij (Nu zoeken bij Gewenst), met selection een vinkje om te
 * selecteren.
 */
export function BooksTable({
  books,
  authors,
  showAuthor = true,
  monitor,
  action,
  selection,
}: {
  books: readonly Book[];
  authors: ReadonlyMap<string, Pick<Author, "id" | "name">>;
  showAuthor?: boolean;
  monitor?: (book: Book, on: boolean) => void;
  action?: (book: Book) => ReactNode;
  selection?: Selection;
}): JSX.Element {
  const [limit, setLimit] = useState(PAGE);
  const allPicked = selection ? books.length > 0 && books.every((b) => selection.ids.has(b.id)) : false;
  return (
    <>
      <div className="table-wrap">
        <table className="boeken-table">
          <thead>
            <tr>
              {selection && (
                <th className="boeken-col-check">
                  <input
                    type="checkbox"
                    checked={allPicked}
                    aria-label={t("boeken.bulk.selectAll")}
                    onChange={(e) => selection.setAll(books.map((b) => b.id), e.target.checked)}
                  />
                </th>
              )}
              {monitor && (
                <th className="boeken-col-check">
                  <span className="sr-only">{t("boeken.monitored")}</span>
                </th>
              )}
              <th className="boeken-col-cover">
                <span className="sr-only">{t("boeken.columns.cover")}</span>
              </th>
              <th>{t("boeken.columns.title")}</th>
              {showAuthor && <th>{t("boeken.columns.author")}</th>}
              <th>{t("boeken.columns.year")}</th>
              <th className="boeken-col-want">{t("boeken.columns.want")}</th>
              <th>{t("boeken.columns.status")}</th>
              {action && (
                <th>
                  <span className="sr-only">{t("boeken.actions.more")}</span>
                </th>
              )}
            </tr>
          </thead>
          <tbody>
            {books.slice(0, limit).map((b) => {
              const a = authors.get(b.author_id);
              const series = seriesLabel(b);
              return (
                <tr key={b.id} data-book={b.id} className={selection?.ids.has(b.id) ? "is-picked" : undefined}>
                  {selection && (
                    <td className="boeken-col-check">
                      <input
                        type="checkbox"
                        checked={selection.ids.has(b.id)}
                        aria-label={t("boeken.bulk.selectLabel", { name: b.title })}
                        onChange={(e) => selection.toggle(b.id, e.target.checked)}
                      />
                    </td>
                  )}
                  {monitor && (
                    <td className="boeken-col-check">
                      <input
                        type="checkbox"
                        checked={b.monitored}
                        aria-label={t("boeken.book.monitorLabel", { title: b.title })}
                        onChange={(e) => monitor(b, e.target.checked)}
                      />
                    </td>
                  )}
                  <td className="boeken-col-cover">
                    <Cover src={b.cover} />
                  </td>
                  <td className="wrap">
                    <Link to={bookPath(b.id)} className="boeken-title">
                      {b.title}
                    </Link>
                    {series && <div className="muted">{series}</div>}
                  </td>
                  {showAuthor && <td className="wrap">{a && <Link to={authorPath(a.id)}>{a.name}</Link>}</td>}
                  <td>{whenText(b)}</td>
                  <td className="boeken-col-want">{t(`boeken.wants.${b.want}`)}</td>
                  <td>
                    <StatusBadge book={b} /> <UpgradeBadge book={b} />
                  </td>
                  {action && <td className="actions">{action(b)}</td>}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {books.length > limit && (
        <Button variant="link" onClick={() => setLimit((n) => n + PAGE)}>
          {t("boeken.showMore", { n: books.length - limit })}
        </Button>
      )}
    </>
  );
}

/** De boeken als kaften (de Bookshelf van Readarr). */
export function BooksCovers({
  books,
  authors,
}: {
  books: readonly Book[];
  authors: ReadonlyMap<string, Pick<Author, "id" | "name">>;
}): JSX.Element {
  const [limit, setLimit] = useState(PAGE);
  return (
    <>
      <ul className="boeken-covers">
        {books.slice(0, limit).map((b) => (
          <li key={b.id}>
            <Link to={bookPath(b.id)} className="boeken-cover-card">
              <Cover src={b.cover} size="l" />
              <span className="boeken-name">{b.title}</span>
              <span className="muted">{authors.get(b.author_id)?.name ?? ""}</span>
              <span>
                <StatusBadge book={b} /> <UpgradeBadge book={b} />
              </span>
            </Link>
          </li>
        ))}
      </ul>
      {books.length > limit && (
        <Button variant="link" onClick={() => setLimit((n) => n + PAGE)}>
          {t("boeken.showMore", { n: books.length - limit })}
        </Button>
      )}
    </>
  );
}

type SeriesFilter = "all" | "complete" | "incomplete";
const SERIES_FILTERS: readonly SeriesFilter[] = ["all", "complete", "incomplete"];

/** De reeksen (Series van Readarr): per reeks hoeveel er binnen is, en de boeken op nummer. */
export function SeriesList({ lib, query }: { lib: LibraryView; query: string }): JSX.Element {
  const [show, setShow] = useState<SeriesFilter>("all");
  const [limit, setLimit] = useState(PAGE);
  const authors = useMemo(() => authorMap(lib), [lib]);
  const all = useMemo(() => seriesOf(lib.books, query), [lib, query]);
  const list = all.filter((s) => show === "all" || (show === "complete") === s.complete);
  return (
    <>
      <div className="toolbar">
        <label>
          {t("boeken.filter")}{" "}
          <select value={show} onChange={(e) => setShow(e.target.value as SeriesFilter)}>
            {SERIES_FILTERS.map((f) => (
              <option key={f} value={f}>
                {t(`boeken.series.filters.${f}`)}
              </option>
            ))}
          </select>
        </label>
        <span className="muted" role="status">
          {t("boeken.series.count", { n: list.length })}
        </span>
      </div>
      {list.length === 0 ? (
        <p className="muted">{all.length === 0 && !query ? t("boeken.series.empty") : t("boeken.noMatch")}</p>
      ) : (
        <ul className="boeken-series">
          {list.slice(0, limit).map((s) => (
            <SeriesItem key={s.name} series={s} authors={authors} />
          ))}
        </ul>
      )}
      {list.length > limit && (
        <Button variant="link" onClick={() => setLimit((n) => n + PAGE)}>
          {t("boeken.showMore", { n: list.length - limit })}
        </Button>
      )}
    </>
  );
}

function SeriesItem({ series, authors }: { series: Series; authors: ReadonlyMap<string, Author> }): JSX.Element {
  const names = series.authors.map((id) => authors.get(id)?.name).filter(Boolean);
  return (
    <li>
      <details>
        <summary>
          <span className="boeken-name">{series.name}</span>
          <span className="muted"> · {names.join(", ")}</span>
          <span className="muted"> · {t("boeken.haveOf", { have: series.have, n: series.books.length })}</span>{" "}
          <span className={`boeken-status ${series.complete ? "is-have" : "is-missing"}`}>
            {series.complete ? t("boeken.series.complete") : t("boeken.series.incomplete")}
          </span>
        </summary>
        <ol className="boeken-series-books">
          {series.books.map((b) => (
            <li key={b.id}>
              <span className="boeken-series-pos">{b.series_pos ?? ""}</span>
              <Link to={bookPath(b.id)}>{b.title}</Link>
              <span className="muted">{whenText(b)}</span>
              <StatusBadge book={b} />
            </li>
          ))}
        </ol>
      </details>
    </li>
  );
}

type WantedKind = "missing" | "upgrade";

/** Gewenst: wat gevolgd wordt en nog ontbreekt (of beter kan); een beheerder kan het meteen
 * laten zoeken. */
export function WantedView({
  lib,
  today,
  admin,
  onSearch,
  onSearchAll,
}: {
  lib: LibraryView;
  today: string;
  admin: boolean;
  onSearch: (book: Book) => void;
  onSearchAll: (soort: "ontbrekend" | "beter") => void;
}): JSX.Element {
  const [kind, setKind] = useState<WantedKind>("missing");
  const authors = useMemo(() => authorMap(lib), [lib]);
  const missing = useMemo(() => wanted(lib.books, authors, today), [lib, authors, today]);
  const better = useMemo(() => upgradable(lib.books, authors), [lib, authors]);
  const list = kind === "missing" ? missing : better;
  return (
    <section aria-labelledby="boeken-wanted-head">
      <Tabs
        label={t("boeken.wanted.kindsLabel")}
        current={kind}
        onSelect={(id) => setKind(id as WantedKind)}
        tabs={[
          { id: "missing", label: t("boeken.wanted.kinds.missing"), badge: String(missing.length) },
          { id: "upgrade", label: t("boeken.wanted.kinds.upgrade"), badge: String(better.length) },
        ]}
      />
      <div className="toolbar">
        <h2 id="boeken-wanted-head" className="boeken-h2">
          {kind === "missing" ? t("boeken.wanted.count", { n: list.length }) : t("boeken.wanted.upgradeCount", { n: list.length })}
        </h2>
        {admin && list.length > 0 && (
          <Button onClick={() => onSearchAll(kind === "missing" ? "ontbrekend" : "beter")}>
            {kind === "missing" ? t("boeken.actions.searchAll") : t("boeken.wanted.upgradeAll")}
          </Button>
        )}
      </div>
      {list.length === 0 ? (
        <p className="muted">{kind === "missing" ? t("boeken.wanted.empty") : t("boeken.wanted.upgradeEmpty")}</p>
      ) : (
        <>
          <p className="muted">{kind === "missing" ? t("boeken.wanted.hint") : t("boeken.wanted.upgradeHint")}</p>
          <BooksTable
            books={list}
            authors={authors}
            action={
              admin
                ? (b) => (
                    <Button variant="ghost" icon="search" onClick={() => onSearch(b)}>
                      {t("boeken.book.searchNow")}
                    </Button>
                  )
                : undefined
            }
          />
        </>
      )}
    </section>
  );
}

/** De kalender: wat de laatste maand verscheen en wat nog komt, per maand; onderaan de iCal-link
 * voor je eigen agenda. */
export function CalendarView({ lib, today }: { lib: LibraryView; today: string }): JSX.Element {
  const authors = useMemo(() => authorMap(lib), [lib]);
  const months = useMemo(() => calendar(lib.books, today), [lib, today]);
  return (
    <>
      {months.length === 0 && <p className="muted">{t("boeken.calendar.empty")}</p>}
      {months.map((m) => (
        <section key={m.key} className="boeken-month" aria-labelledby={`boeken-month-${m.key}`}>
          <h2 id={`boeken-month-${m.key}`} className="boeken-h2">
            {monthLabel(m.key)}
          </h2>
          <ul className="boeken-calendar">
            {m.books.map((b) => {
              const a = authors.get(b.author_id);
              return (
                <li key={b.id} className={b.release_date && b.release_date <= today ? "is-out" : undefined}>
                  <span className="boeken-date">{whenText(b)}</span>
                  <Cover src={b.cover} />
                  <span className="boeken-calendar-title">
                    <Link to={bookPath(b.id)}>{b.title}</Link>
                    {a && <span className="muted"> · {a.name}</span>}
                  </span>
                  <StatusBadge book={b} />
                </li>
              );
            })}
          </ul>
        </section>
      ))}
      <FeedBox />
    </>
  );
}

/** De iCal-link (Readarr: iCal feed): maken, kopiëren, vernieuwen en uitzetten. */
function FeedBox(): JSX.Element {
  const [path, setPath] = useState<string | null | undefined>(undefined);
  const [unmonitored, setUnmonitored] = useState(false);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      setPath((await A.feed()).path);
    } catch {
      setPath(null);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  async function run(job: () => Promise<void>) {
    setBusy(true);
    try {
      await job();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(false);
    }
  }

  const make = async (fresh: boolean) => {
    if (
      fresh &&
      !(await confirm({ title: t("boeken.calendar.feedNew"), message: t("boeken.calendar.feedNewConfirm"), confirm: t("boeken.calendar.feedNew") }))
    )
      return;
    await run(async () => setPath((await A.newFeed()).path));
  };

  const stop = async () => {
    if (
      !(await confirm({
        title: t("boeken.calendar.feedOff"),
        message: t("boeken.calendar.feedOffConfirm"),
        confirm: t("boeken.calendar.feedOff"),
        danger: true,
      }))
    )
      return;
    await run(async () => {
      await A.stopFeed();
      setPath(null);
    });
  };

  const url = path ? feedUrl(window.location.origin, path, unmonitored) : "";
  const copy = async () => {
    try {
      if (!navigator.clipboard) throw new Error("clipboard");
      await navigator.clipboard.writeText(url);
      toast(t("boeken.calendar.feedCopied"));
    } catch {
      /* zonder klembord: de link staat er om te selecteren */
    }
  };

  return (
    <section className="boeken-feed" aria-labelledby="boeken-feed-head">
      <h2 id="boeken-feed-head" className="boeken-h2">
        {t("boeken.calendar.feed")}
      </h2>
      <p className="muted">{t("boeken.calendar.feedText")}</p>
      {path === undefined ? null : path === null ? (
        <Button icon="calendar" busy={busy} onClick={() => void make(false)}>
          {t("boeken.calendar.feedMake")}
        </Button>
      ) : (
        <>
          <div className="boeken-feed-url">
            <input readOnly value={url} aria-label={t("boeken.calendar.feedLabel")} onFocus={(e) => e.target.select()} />
            <Button icon="copy" onClick={() => void copy()}>
              {t("boeken.calendar.feedCopy")}
            </Button>
          </div>
          <label className="check">
            <input type="checkbox" checked={unmonitored} onChange={(e) => setUnmonitored(e.target.checked)} />
            {t("boeken.calendar.feedUnmonitored")}
          </label>
          <div className="toolbar">
            <Button variant="ghost" busy={busy} onClick={() => void make(true)}>
              {t("boeken.calendar.feedNew")}
            </Button>
            <Button variant="ghost" disabled={busy} onClick={() => void stop()}>
              {t("boeken.calendar.feedOff")}
            </Button>
          </div>
        </>
      )}
    </section>
  );
}
