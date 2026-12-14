// Boeken: de dialogen. Toevoegen (een schrijver of boek zoeken bij Open Library), Overnemen uit
// Readarr (ook de instellingen, en Vergelijken vóór het uitzetten), een boek bewerken en zelf een
// release kiezen (interactief zoeken, zoals in Readarr). De instellingen zijn een eigen pagina
// (Settings.tsx).

import { type FormEvent, type JSX, useEffect, useState } from "react";
import { errorText, fmt, t } from "../i18n";
import { Link } from "../links";
import { Button } from "../ui/Button";
import { confirm } from "../ui/dialogs";
import { Dialog } from "../ui/Dialog";
import { Field } from "../ui/Field";
import { Skeleton, Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import * as A from "./api";
import { authorPath, bookPath, fromEdition, titlesFrom, wants } from "./model";
import { Cover, langName } from "./parts";

const WANTS: readonly A.Want[] = ["ebook", "audiobook", "both"];

function isLang(code: string): code is A.Lang {
  return (A.LANGS as readonly string[]).includes(code);
}

function LibrarySelect({
  libraries,
  value,
  onChange,
}: {
  libraries: readonly A.LibraryRef[];
  value: string;
  onChange: (id: string) => void;
}): JSX.Element | null {
  const own = libraries.filter((l) => l.can_edit);
  if (own.length < 2) return null;
  return (
    <Field label={t("boeken.library")}>
      {(c) => (
        <select {...c} value={value} onChange={(e) => onChange(e.target.value)}>
          {own.map((l) => (
            <option key={l.id} value={l.id}>
              {l.name}
            </option>
          ))}
        </select>
      )}
    </Field>
  );
}

// --- Toevoegen ---------------------------------------------------------------------------------

export function AddDialog({
  libraries,
  libraryId,
  onClose,
  onAdded,
}: {
  libraries: readonly A.LibraryRef[];
  libraryId: string;
  onClose: () => void;
  onAdded: (href: string) => void;
}): JSX.Element {
  const [kind, setKind] = useState<"schrijver" | "boek">("schrijver");
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<A.Lookup[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [chosen, setChosen] = useState<A.Lookup | null>(null);
  const [target, setTarget] = useState(libraryId);
  const [monitor, setMonitor] = useState<A.Monitor>("all");
  const [monitorNew, setMonitorNew] = useState(true);
  const [want, setWant] = useState<A.Want>("ebook");
  const [searchNow, setSearchNow] = useState(true);

  async function search(e: FormEvent) {
    e.preventDefault();
    if (busy || q.trim().length < 2) return;
    setBusy(true);
    setError(null);
    try {
      setHits(await A.lookup(q.trim(), kind, target));
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  async function add(e: FormEvent) {
    e.preventDefault();
    if (!chosen || busy) return;
    setBusy(true);
    setError(null);
    try {
      const href =
        chosen.kind === "author"
          ? authorPath(
              (
                await A.addAuthor({
                  library_id: target,
                  ol_key: chosen.key,
                  monitor,
                  monitor_new: monitorNew ? "all" : "none",
                  want,
                  search: searchNow,
                })
              ).id,
            )
          : bookPath((await A.addBook({ library_id: target, ol_key: chosen.key, want, search: searchNow })).id);
      toast(t("boeken.add.done", { name: chosen.title }), { kind: "ok" });
      onAdded(href);
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  }

  if (chosen) {
    return (
      <Dialog title={t("boeken.add.adding", { name: chosen.title })} size="s" onClose={onClose}>
        <form className="boeken-form" onSubmit={(e) => void add(e)}>
          <div className="boeken-hit is-chosen">
            <Cover src={chosen.cover} size="m" kind={chosen.kind === "author" ? "author" : "book"} />
            <HitText hit={chosen} />
          </div>
          <LibrarySelect libraries={libraries} value={target} onChange={setTarget} />
          {chosen.kind === "author" && (
            <>
              <Field label={t("boeken.add.monitor")}>
                {(c) => (
                  <select
                    {...c}
                    value={monitor}
                    onChange={(e) => {
                      const next = e.target.value as A.Monitor;
                      setMonitor(next);
                      setMonitorNew(next !== "none");
                    }}
                  >
                    {A.MONITORS.map((m) => (
                      <option key={m} value={m}>
                        {t(`boeken.add.monitors.${m}`)}
                      </option>
                    ))}
                  </select>
                )}
              </Field>
              <label className="check">
                <input type="checkbox" checked={monitorNew} onChange={(e) => setMonitorNew(e.target.checked)} />
                {t("boeken.add.monitorNew")}
              </label>
            </>
          )}
          <Field label={t("boeken.want")}>
            {(c) => (
              <select {...c} value={want} onChange={(e) => setWant(e.target.value as A.Want)}>
                {WANTS.map((w) => (
                  <option key={w} value={w}>
                    {t(`boeken.wants.${w}`)}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <label className="check">
            <input type="checkbox" checked={searchNow} onChange={(e) => setSearchNow(e.target.checked)} />
            {t("boeken.add.searchNow")}
          </label>
          {error && (
            <p className="field-error" role="alert">
              {error}
            </p>
          )}
          <div className="dialog-actions">
            <Button
              variant="ghost"
              onClick={() => {
                setChosen(null);
                setError(null);
              }}
            >
              {t("boeken.add.back")}
            </Button>
            <Button type="submit" variant="primary" busy={busy} data-autofocus="">
              {t("boeken.add.add")}
            </Button>
          </div>
        </form>
      </Dialog>
    );
  }

  return (
    <Dialog
      title={t("boeken.add.title")}
      size="m"
      onClose={onClose}
      actions={
        <Button variant="ghost" onClick={onClose}>
          {t("boeken.close")}
        </Button>
      }
    >
      <form className="boeken-add-search" onSubmit={(e) => void search(e)}>
        <fieldset className="boeken-kinds">
          <legend>{t("boeken.add.kind")}</legend>
          {(["schrijver", "boek"] as const).map((k) => (
            <label key={k} className="check">
              <input
                type="radio"
                name="boeken-add-kind"
                checked={kind === k}
                onChange={() => {
                  setKind(k);
                  setHits(null);
                }}
              />
              {t(`boeken.add.kinds.${k}`)}
            </label>
          ))}
        </fieldset>
        <div className="boeken-add-query">
          <label className="sr-only" htmlFor="boeken-add-q">
            {t("boeken.add.query")}
          </label>
          <input
            id="boeken-add-q"
            type="search"
            value={q}
            minLength={2}
            maxLength={200}
            placeholder={t("boeken.add.query")}
            autoComplete="off"
            data-autofocus=""
            onChange={(e) => setQ(e.target.value)}
          />
          <Button type="submit" variant="primary" icon="search" busy={busy}>
            {t("boeken.add.search")}
          </Button>
        </div>
      </form>
      <p className="muted">{t("boeken.add.source")}</p>
      {error && <p role="alert">{error}</p>}
      {hits && hits.length === 0 && <p className="muted">{t("boeken.add.none")}</p>}
      {hits && hits.length > 0 && (
        <ul className="boeken-hits" aria-live="polite">
          {hits.map((h) => (
            <li key={h.key} className="boeken-hit">
              <Cover src={h.cover} size="m" kind={h.kind === "author" ? "author" : "book"} />
              <HitText hit={h} />
              <span className="boeken-hit-action">
                {h.added ? (
                  <>
                    <span className="muted">{t("boeken.add.added")}</span>{" "}
                    <Link to={h.kind === "author" ? authorPath(h.added) : bookPath(h.added)} onClick={onClose}>
                      {t("boeken.add.open")}
                    </Link>
                  </>
                ) : (
                  <Button onClick={() => setChosen(h)}>{t("boeken.add.add")}</Button>
                )}
              </span>
            </li>
          ))}
        </ul>
      )}
    </Dialog>
  );
}

function HitText({ hit }: { hit: A.Lookup }): JSX.Element {
  const facts =
    hit.kind === "author"
      ? [hit.detail, hit.editions ? t("boeken.add.works", { n: hit.editions }) : null]
      : [
          hit.authors.join(", ") || null,
          hit.year ? String(hit.year) : null,
          hit.editions ? t("boeken.add.editions", { n: hit.editions }) : null,
          hit.languages.length ? hit.languages.slice(0, 3).map(langName).join(", ") : null,
        ];
  return (
    <span className="boeken-hit-text">
      <strong>{hit.title}</strong>
      {hit.subtitle && <span className="muted"> {hit.subtitle}</span>}
      <span className="muted boeken-hit-facts">{facts.filter(Boolean).join(" · ")}</span>
    </span>
  );
}

// --- Overnemen uit Readarr ---------------------------------------------------------------------

export function ReadarrDialog({
  libraries,
  libraryId,
  onClose,
  onDone,
}: {
  libraries: readonly A.LibraryRef[];
  libraryId: string;
  onClose: () => void;
  onDone: () => void;
}): JSX.Element {
  const [url, setUrl] = useState("");
  const [key, setKey] = useState("");
  const [target, setTarget] = useState(libraryId);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [withSettings, setWithSettings] = useState(true);
  const [result, setResult] = useState<A.ReadarrResult | null>(null);
  const [compared, setCompared] = useState<A.Compare | null>(null);
  const [comparing, setComparing] = useState(false);

  async function start(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError(null);
    setCompared(null);
    try {
      setResult(await A.readarr({ library_id: target, url: url.trim(), key: key.trim(), settings: withSettings }));
      onDone();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  /** Alleen tellen: wat er in Readarr is en wat hier staat (verandert niets). */
  async function compare() {
    if (comparing || url.trim().length < 8 || key.trim().length < 8) return;
    setComparing(true);
    setError(null);
    try {
      setCompared(await A.compareReadarr({ library_id: target, url: url.trim(), key: key.trim() }));
    } catch (err) {
      setError(errorText(err));
    } finally {
      setComparing(false);
    }
  }

  const taken = (result?.settings ?? []).filter((k): k is A.SettingKey => (A.SETTING_KEYS as readonly string[]).includes(k));
  return (
    <Dialog title={t("boeken.readarr.title")} size={compared ? "l" : "s"} onClose={onClose}>
      <form className="boeken-form" onSubmit={(e) => void start(e)}>
        <p className="muted">{t("boeken.readarr.intro")}</p>
        <Field label={t("boeken.readarr.url")} hint={t("boeken.readarr.urlHint")}>
          {(c) => (
            <input
              {...c}
              type="url"
              required
              minLength={8}
              maxLength={500}
              value={url}
              autoComplete="off"
              data-autofocus=""
              onChange={(e) => setUrl(e.target.value)}
            />
          )}
        </Field>
        <Field label={t("boeken.readarr.key")} hint={t("boeken.readarr.keyHint")}>
          {(c) => (
            <input
              {...c}
              type="password"
              required
              minLength={8}
              maxLength={200}
              value={key}
              autoComplete="off"
              onChange={(e) => setKey(e.target.value)}
            />
          )}
        </Field>
        <LibrarySelect libraries={libraries} value={target} onChange={setTarget} />
        <label className="check">
          <input type="checkbox" checked={withSettings} onChange={(e) => setWithSettings(e.target.checked)} />
          {t("boeken.readarr.withSettings")}
        </label>
        <p className="muted">{t("boeken.readarr.compareHint")}</p>
        {error && (
          <p className="field-error" role="alert">
            {error}
          </p>
        )}
        {compared && <CompareTable c={compared} />}
        {result && (
          <div role="status" className="boeken-result">
            <p>
              {t("boeken.readarr.done", {
                version: result.version,
                authors: result.authors,
                newAuthors: result.new_authors,
                books: result.books,
                newBooks: result.new_books,
                files: result.with_files,
              })}
            </p>
            {taken.length > 0 && (
              <p>
                {t("boeken.readarr.settingsTaken", {
                  n: taken.length,
                  names: fmt.list(taken.map((k) => t(`boeken.settingNames.${k}`))),
                })}
              </p>
            )}
            <p className="muted">{t("boeken.readarr.filesHint")}</p>
          </div>
        )}
        <div className="dialog-actions">
          <Button variant="ghost" onClick={onClose}>
            {t("boeken.close")}
          </Button>
          <Button busy={comparing} disabled={busy} onClick={() => void compare()}>
            {t("boeken.readarr.compare")}
          </Button>
          <Button type="submit" variant="primary" busy={busy} disabled={comparing}>
            {t("boeken.readarr.start")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

const COMPARE_ROWS = [
  ["authors", "authors", "here_authors"],
  ["books", "books", "here_books"],
  ["monitored", "monitored", "here_monitored"],
  ["with_files", "with_files", "here_with_files"],
  ["files", "files", "here_files"],
] as const;

/** Readarr naast deze bibliotheek: de tellingen en wat hier nog ontbreekt. */
function CompareTable({ c }: { c: A.Compare }): JSX.Element {
  const missing = [
    [t("boeken.readarr.missingAuthors"), c.missing_authors],
    [t("boeken.readarr.missingBooks"), c.missing_books],
    [t("boeken.readarr.missingFiles"), c.missing_files],
  ] as const;
  const all = missing.every(([, list]) => list.length === 0);
  return (
    <div role="status" className="boeken-result">
      <p>
        <strong>{t("boeken.readarr.compared", { version: c.version })}</strong>
      </p>
      <div className="table-wrap">
        <table className="boeken-table boeken-compare">
          <thead>
            <tr>
              <th>{t("boeken.readarr.what")}</th>
              <th>{t("boeken.readarr.inReadarr")}</th>
              <th>{t("boeken.readarr.here")}</th>
            </tr>
          </thead>
          <tbody>
            {COMPARE_ROWS.map(([key, theirs, ours]) => (
              <tr key={key} className={c[ours] < c[theirs] ? "is-off" : "is-ok"}>
                <td>{t(`boeken.readarr.rows.${key}`)}</td>
                <td>{fmt.number(c[theirs])}</td>
                <td>{fmt.number(c[ours])}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {all ? (
        <p>{t("boeken.readarr.allHere")}</p>
      ) : (
        missing
          .filter(([, list]) => list.length > 0)
          .map(([label, list]) => (
            <details key={label} className="boeken-missing">
              <summary>
                {label} ({fmt.number(list.length)})
              </summary>
              <ul>
                {list.map((name) => (
                  <li key={name}>{name}</li>
                ))}
              </ul>
              {list.length >= 50 && <p className="muted">{t("boeken.readarr.sample", { n: 50 })}</p>}
            </details>
          ))
      )}
    </div>
  );
}

// --- Een boek bewerken -------------------------------------------------------------------------

export function EditBookDialog({
  book,
  onClose,
  onSaved,
}: {
  book: A.BookDetail;
  onClose: () => void;
  onSaved: (b: A.BookDetail) => void;
}): JSX.Element {
  const [title, setTitle] = useState(book.title);
  const [alt, setAlt] = useState(book.alt_titles.join("\n"));
  const [series, setSeries] = useState(book.series ?? "");
  const [pos, setPos] = useState(book.series_pos ?? "");
  const [year, setYear] = useState(book.year === null ? "" : String(book.year));
  const [date, setDate] = useState(book.release_date ?? "");
  const [language, setLanguage] = useState(book.language ?? "");
  const [isbn, setIsbn] = useState(book.isbn ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const codes = ["dut", "eng", "ger", "fre", "spa", "ita"];
  if (language && !codes.includes(language)) codes.push(language);

  async function save(e: FormEvent) {
    e.preventDefault();
    if (busy || !title.trim()) return;
    setBusy(true);
    setError(null);
    const y = Number.parseInt(year, 10);
    try {
      const saved = await A.changeBook(book.id, {
        title: title.trim(),
        alt_titles: titlesFrom(alt),
        series: series.trim() || null,
        series_pos: pos.trim() || null,
        year: Number.isFinite(y) ? y : null,
        release_date: date || null,
        language: language || null,
        isbn: isbn.replace(/[\s-]/g, "") || null,
      });
      toast(t("boeken.book.saved"), { kind: "ok" });
      onSaved(saved);
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  }

  return (
    <Dialog title={t("boeken.book.editTitle", { title: book.title })} size="m" onClose={onClose}>
      <form className="boeken-form boeken-edit" onSubmit={(e) => void save(e)}>
        <Field label={t("boeken.book.title")}>
          {(c) => (
            <input {...c} required maxLength={500} value={title} data-autofocus="" onChange={(e) => setTitle(e.target.value)} />
          )}
        </Field>
        <Field label={t("boeken.book.altTitles")} hint={t("boeken.book.altTitlesHint")}>
          {(c) => <textarea {...c} rows={3} value={alt} onChange={(e) => setAlt(e.target.value)} />}
        </Field>
        <div className="boeken-row">
          <Field label={t("boeken.book.series")}>
            {(c) => <input {...c} maxLength={300} value={series} onChange={(e) => setSeries(e.target.value)} />}
          </Field>
          <Field label={t("boeken.book.seriesPos")}>
            {(c) => <input {...c} maxLength={20} inputMode="decimal" value={pos} onChange={(e) => setPos(e.target.value)} />}
          </Field>
        </div>
        <div className="boeken-row">
          <Field label={t("boeken.book.year")}>
            {(c) => <input {...c} type="number" min={0} max={2999} value={year} onChange={(e) => setYear(e.target.value)} />}
          </Field>
          <Field label={t("boeken.book.releaseDate")}>
            {(c) => <input {...c} type="date" value={date} onChange={(e) => setDate(e.target.value)} />}
          </Field>
        </div>
        <div className="boeken-row">
          <Field label={t("boeken.book.language")}>
            {(c) => (
              <select {...c} value={language} onChange={(e) => setLanguage(e.target.value)}>
                <option value="">{t("boeken.book.unknownLanguage")}</option>
                {codes.map((code) => (
                  <option key={code} value={code}>
                    {langName(code)}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <Field label={t("boeken.book.isbn")}>
            {(c) => <input {...c} maxLength={20} inputMode="numeric" value={isbn} onChange={(e) => setIsbn(e.target.value)} />}
          </Field>
        </div>
        {error && (
          <p className="field-error" role="alert">
            {error}
          </p>
        )}
        <div className="dialog-actions">
          <Button variant="ghost" onClick={onClose}>
            {t("boeken.cancel")}
          </Button>
          <Button type="submit" variant="primary" busy={busy}>
            {t("boeken.settings.save")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

// --- Edities van Open Library ------------------------------------------------------------------

export function EditionsDialog({
  book,
  onClose,
  onSaved,
}: {
  book: A.BookDetail;
  onClose: () => void;
  onSaved: (b: A.BookDetail) => void;
}): JSX.Element {
  const [list, setList] = useState<A.Edition[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    A.editions(book.id).then(
      (l) => live && setList(l),
      (e) => live && setError(errorText(e)),
    );
    return () => {
      live = false;
    };
  }, [book.id]);

  async function use(ed: A.Edition) {
    setBusy(ed.key);
    try {
      const saved = await A.changeBook(book.id, fromEdition(book, ed));
      toast(t("boeken.editions.used"), { kind: "ok" });
      onSaved(saved);
    } catch (err) {
      toast(errorText(err), { kind: "error" });
      setBusy(null);
    }
  }

  return (
    <Dialog
      title={t("boeken.editions.title")}
      size="l"
      onClose={onClose}
      actions={
        <Button variant="ghost" onClick={onClose}>
          {t("boeken.close")}
        </Button>
      }
    >
      {!list && !error && <Skeleton lines={5} />}
      {error && <p role="alert">{error}</p>}
      {list && list.length === 0 && <p className="muted">{t("boeken.editions.none")}</p>}
      {list && list.length > 0 && (
        <div className="table-wrap">
          <table className="boeken-table">
            <thead>
              <tr>
                <th className="boeken-col-cover">
                  <span className="sr-only">{t("boeken.columns.cover")}</span>
                </th>
                <th>{t("boeken.book.title")}</th>
                <th>{t("boeken.book.language")}</th>
                <th>{t("boeken.book.year")}</th>
                <th>{t("boeken.editions.publisher")}</th>
                <th>{t("boeken.book.isbn")}</th>
                <th>{t("boeken.book.pages")}</th>
                <th>
                  <span className="sr-only">{t("boeken.editions.use")}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {list.map((ed) => (
                <tr key={ed.key}>
                  <td className="boeken-col-cover">
                    <Cover src={ed.cover} />
                  </td>
                  <td className="wrap">{ed.title}</td>
                  <td>{langName(ed.language)}</td>
                  <td>{ed.year ?? ""}</td>
                  <td className="wrap">{ed.publisher ?? ""}</td>
                  <td>{ed.isbn ?? ""}</td>
                  <td>{ed.pages ?? ""}</td>
                  <td className="actions">
                    <Button
                      busy={busy === ed.key}
                      disabled={busy !== null && busy !== ed.key}
                      aria-label={t("boeken.editions.useLabel", { title: ed.title })}
                      onClick={() => void use(ed)}
                    >
                      {t("boeken.editions.use")}
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Dialog>
  );
}

// --- Zelf een release kiezen -------------------------------------------------------------------

export function ReleasesDialog({
  book,
  onClose,
  onGrabbed,
}: {
  book: A.BookDetail;
  onClose: () => void;
  onGrabbed: () => void;
}): JSX.Element {
  const formats = wants(book.want);
  const [format, setFormat] = useState<A.Format>(book.missing[0] ?? formats[0]);
  const [data, setData] = useState<A.Releases | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [grabbing, setGrabbing] = useState<number | null>(null);

  useEffect(() => {
    let live = true;
    setLoading(true);
    setError(null);
    setData(null);
    A.releases(book.id, format).then(
      (d) => {
        if (!live) return;
        setData(d);
        setLoading(false);
      },
      (e) => {
        if (!live) return;
        setError(errorText(e));
        setLoading(false);
      },
    );
    return () => {
      live = false;
    };
  }, [book.id, format]);

  async function grab(r: A.Release) {
    if (!data) return;
    if (
      !r.ok &&
      !(await confirm({
        title: t("boeken.releases.grabAnyway"),
        message: t("boeken.releases.grabAnywayConfirm", { why: whyNot(r) }),
        confirm: t("boeken.releases.grabAnyway"),
      }))
    )
      return;
    setGrabbing(r.n);
    try {
      await A.pick(book.id, data.token, r.n, format);
      toast(t("boeken.releases.grabbed", { title: r.title }), { kind: "ok" });
      onGrabbed();
    } catch (err) {
      toast(errorText(err), { kind: "error" });
      setGrabbing(null);
    }
  }

  return (
    <Dialog
      title={t("boeken.releases.title")}
      size="full"
      onClose={onClose}
      actions={
        <Button variant="ghost" onClick={onClose}>
          {t("boeken.close")}
        </Button>
      }
    >
      <div className="toolbar">
        <strong>{book.title}</strong>
        <span className="muted">{book.author}</span>
        {formats.length > 1 && (
          <label>
            {t("boeken.releases.format")}{" "}
            <select value={format} onChange={(e) => setFormat(e.target.value as A.Format)}>
              {formats.map((f) => (
                <option key={f} value={f}>
                  {t(`boeken.formats.${f}`)}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>
      {loading && (
        <p role="status">
          <Spinner inline /> {t("boeken.releases.searching")}
        </p>
      )}
      {error && <p role="alert">{error}</p>}
      {data && data.results.length === 0 && <p className="muted">{t("boeken.releases.none")}</p>}
      {data && data.results.length > 0 && (
        <>
          <p className="muted" role="status">
            {t("boeken.releases.count", { n: data.results.length })}
          </p>
          <div className="table-wrap">
            <table className="boeken-table boeken-releases">
              <thead>
                <tr>
                  <th>{t("boeken.releases.release")}</th>
                  <th>{t("boeken.releases.protocol")}</th>
                  <th>{t("boeken.releases.size")}</th>
                  <th>{t("boeken.releases.peers")}</th>
                  <th>{t("boeken.releases.format")}</th>
                  <th>{t("boeken.releases.language")}</th>
                  <th>{t("boeken.releases.verdict")}</th>
                  <th>
                    <span className="sr-only">{t("boeken.releases.grab")}</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {data.results.map((r) => (
                  <tr key={r.n} className={r.ok ? "is-ok" : "is-off"}>
                    <td className="wrap">
                      <span className="boeken-release">{r.title}</span>
                      <div className="muted">
                        {r.indexer}
                        {r.published ? ` · ${fmt.relative(r.published)}` : ""}
                      </div>
                    </td>
                    <td>{t(`boeken.protocols.${r.protocol === "usenet" ? "usenet" : "torrent"}`)}</td>
                    <td>{fmt.bytes(r.size)}</td>
                    <td>{r.protocol === "usenet" ? "" : r.seeders}</td>
                    <td>{r.format ? r.format.toUpperCase() : ""}</td>
                    <td>{r.languages.filter(isLang).map((l) => t(`boeken.langs.${l}`)).join(", ")}</td>
                    <td className="wrap">
                      {r.ok ? (
                        <span className="boeken-status is-have">{t("boeken.releases.fits")}</span>
                      ) : (
                        <span className="boeken-status is-missing">{whyNot(r)}</span>
                      )}
                    </td>
                    <td className="actions">
                      <Button
                        variant={r.ok ? "primary" : "default"}
                        icon="download"
                        busy={grabbing === r.n}
                        disabled={grabbing !== null && grabbing !== r.n}
                        onClick={() => void grab(r)}
                      >
                        {r.ok ? t("boeken.releases.grab") : t("boeken.releases.grabAnyway")}
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </Dialog>
  );
}

function whyNot(r: Pick<A.Release, "reasons">): string {
  return r.reasons.map((x) => t(`boeken.releases.reasons.${x}`)).join(", ");
}
