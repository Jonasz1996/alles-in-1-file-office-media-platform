// Boeken: de lijsten van een bibliotheek. Schrijvers als raster, boeken als tabel (ook op de
// pagina van een schrijver en bij Gewenst), en de kalender. Alles uit dezelfde LibraryView.

import { type JSX, type ReactNode, useMemo, useState } from "react";
import { fmt, t } from "../i18n";
import { Link } from "../links";
import { Button } from "../ui/Button";
import type { Author, Book, LibraryView } from "./api";
import { authorPath, authorsSorted, bookPath, calendar, seriesLabel, wanted } from "./model";
import { Cover, monthLabel, StatusBadge, whenText } from "./parts";

/** Zoveel rijen tegelijk; de rest met Toon nog … (een bibliotheek kan duizenden boeken hebben). */
const PAGE = 250;

export function authorMap(lib: Pick<LibraryView, "authors">): Map<string, Author> {
  return new Map(lib.authors.map((a) => [a.id, a]));
}

export function AuthorsGrid({ authors, query }: { authors: readonly Author[]; query: string }): JSX.Element {
  const [limit, setLimit] = useState(PAGE);
  const list = useMemo(() => authorsSorted(authors, query), [authors, query]);
  if (list.length === 0) return <p className="muted">{authors.length === 0 ? t("boeken.emptyAuthors") : t("boeken.noMatch")}</p>;
  return (
    <>
      <ul className="boeken-authors">
        {list.slice(0, limit).map((a) => (
          <li key={a.id}>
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

/**
 * De boeken als tabel. Met monitor een vinkje Volgen per boek (beheerder, op de pagina van een
 * schrijver), met action een knop per rij (Nu zoeken bij Gewenst).
 */
export function BooksTable({
  books,
  authors,
  showAuthor = true,
  monitor,
  action,
}: {
  books: readonly Book[];
  authors: ReadonlyMap<string, Pick<Author, "id" | "name">>;
  showAuthor?: boolean;
  monitor?: (book: Book, on: boolean) => void;
  action?: (book: Book) => ReactNode;
}): JSX.Element {
  const [limit, setLimit] = useState(PAGE);
  return (
    <>
      <div className="table-wrap">
        <table className="boeken-table">
          <thead>
            <tr>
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
                <tr key={b.id} data-book={b.id}>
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
                    <StatusBadge book={b} />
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

/** Gewenst: wat gevolgd wordt en nog ontbreekt; een beheerder kan het meteen laten zoeken. */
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
  onSearchAll: () => void;
}): JSX.Element {
  const authors = useMemo(() => authorMap(lib), [lib]);
  const list = useMemo(() => wanted(lib.books, authors, today), [lib, authors, today]);
  return (
    <section aria-labelledby="boeken-wanted-head">
      <div className="toolbar">
        <h2 id="boeken-wanted-head" className="boeken-h2">
          {t("boeken.wanted.count", { n: list.length })}
        </h2>
        {admin && list.length > 0 && <Button onClick={onSearchAll}>{t("boeken.actions.searchAll")}</Button>}
      </div>
      {list.length === 0 ? (
        <p className="muted">{t("boeken.wanted.empty")}</p>
      ) : (
        <>
          <p className="muted">{t("boeken.wanted.hint")}</p>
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

/** De kalender: wat de laatste maand verscheen en wat nog komt, per maand. */
export function CalendarView({ lib, today }: { lib: LibraryView; today: string }): JSX.Element {
  const authors = useMemo(() => authorMap(lib), [lib]);
  const months = useMemo(() => calendar(lib.books, today), [lib, today]);
  if (months.length === 0) return <p className="muted">{t("boeken.calendar.empty")}</p>;
  return (
    <>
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
    </>
  );
}
