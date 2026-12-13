// Boeken: Mijn boeken (deel 2, 13-12; api/app/routers/boeken_lezen.py). Per gebruiker: wil
// lezen, aan het lezen, gelezen of gestopt, met sterren, data en een notitie; gelezen per jaar;
// overnemen uit Goodreads of The StoryGraph (de CSV-export); en je e-reader: het mailadres om
// boeken heen te sturen en de OPDS-catalogus voor apps als KOReader. Op de pagina van een boek
// staat het kader MineBox.

import { type JSX, useCallback, useEffect, useState } from "react";
import { useCurrentUser } from "../currentUser";
import { errorText, fmt, t } from "../i18n";
import { Link } from "../links";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { EmptyState } from "../ui/EmptyState";
import { Field } from "../ui/Field";
import { Skeleton } from "../ui/Spinner";
import { Tabs } from "../ui/Tabs";
import { toast } from "../ui/toast";
import * as A from "./api";
import { bookPath, byStatus, OPDS_PATH, readerPath, seriesLabel } from "./model";
import { Cover, dayLabel } from "./parts";

/** Zo groot mag de CSV van Goodreads of StoryGraph zijn (zoals de server, lists.MAX_CSV). */
const MAX_CSV = 4 * 1024 * 1024;
const STARS = [1, 2, 3, 4, 5] as const;

function Stars({ n }: { n: number }): JSX.Element {
  return (
    <span className="boeken-stars" role="img" aria-label={t("boeken.mine.starsValue", { n })}>
      {`${"★".repeat(n)}${"☆".repeat(Math.max(0, 5 - n))}`}
    </span>
  );
}

/** Eén regel over hoe je ervoor staat: hoe ver en sinds wanneer, of wanneer gelezen. */
export function mineSummary(m: A.Mine): string {
  if (m.status === "reading") {
    const parts = [t("boeken.mine.progress", { n: fmt.number(Math.round(m.percent)) })];
    if (m.started_on) parts.push(t("boeken.mine.since", { date: dayLabel(m.started_on) }));
    return parts.join(" · ");
  }
  if (m.status === "read" && m.finished_on) return t("boeken.mine.readOn", { date: dayLabel(m.finished_on) });
  return "";
}

// --- het tabblad Mijn boeken -------------------------------------------------------------------

export function MyBooksView(): JSX.Element {
  const [data, setData] = useState<A.MyBooks | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<A.ReadStatus | null>(null);
  const [dialog, setDialog] = useState<null | "import" | "ereader">(null);

  const load = useCallback(async () => {
    try {
      setData(await A.myBooks());
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  // Eerst het tabblad waar iets in staat (aan het lezen, anders wil lezen, ...)
  const current: A.ReadStatus = status ?? A.READ_STATUSES.find((s) => (data?.counts[s] ?? 0) > 0) ?? "reading";
  const books = data ? byStatus(data.books, current) : [];

  return (
    <>
      <div className="toolbar boeken-toolbar">
        <Button icon="upload" onClick={() => setDialog("import")}>
          {t("boeken.mine.importAction")}
        </Button>
        <Button icon="send" onClick={() => setDialog("ereader")}>
          {t("boeken.mine.ereaderAction")}
        </Button>
      </div>
      {error && <p role="alert">{error}</p>}
      {!data && !error && <Skeleton lines={4} />}
      {data && data.books.length === 0 && (
        <EmptyState icon="book" title={t("boeken.mine.title")}>
          <p>{t("boeken.mine.empty")}</p>
        </EmptyState>
      )}
      {data && data.books.length > 0 && (
        <>
          <Tabs
            label={t("boeken.mine.title")}
            current={current}
            onSelect={(id) => setStatus(A.READ_STATUSES.find((s) => s === id) ?? current)}
            tabs={A.READ_STATUSES.map((s) => ({ id: s, label: t(`boeken.mine.statuses.${s}`), badge: String(data.counts[s]) }))}
          />
          {books.length === 0 ? (
            <p className="muted">{t("boeken.mine.emptyStatus")}</p>
          ) : (
            <ul className="boeken-mine-list">
              {books.map((b) => (
                <MyBookCard key={b.book_id} book={b} />
              ))}
            </ul>
          )}
          {data.years.length > 0 && <YearsTable years={data.years} />}
        </>
      )}
      {dialog === "import" && <ImportDialog onClose={() => setDialog(null)} onDone={() => void load()} />}
      {dialog === "ereader" && <EreaderDialog onClose={() => setDialog(null)} />}
    </>
  );
}

function MyBookCard({ book: b }: { book: A.MyBook }): JSX.Element {
  const m = b.mine;
  const series = seriesLabel(b);
  const summary = mineSummary(m);
  return (
    <li className="boeken-mine-card">
      <Link to={bookPath(b.book_id)} className="boeken-mine-cover" tabIndex={-1} aria-hidden="true">
        <Cover src={b.cover} size="m" />
      </Link>
      <div className="boeken-mine-info">
        <Link to={bookPath(b.book_id)} className="boeken-mine-title">
          {b.title}
        </Link>
        <span className="muted">{series ? `${b.author} · ${series}` : b.author}</span>
        {m.status === "reading" && <progress max={100} value={m.percent} aria-label={summary} />}
        {summary && <span className="muted">{summary}</span>}
        {m.stars ? <Stars n={m.stars} /> : null}
        {m.status === "reading" && m.place && (
          <Link to={readerPath(b.book_id, m.place.node)} className="btn">
            {t("boeken.reader.continue", { n: fmt.number(Math.round(m.percent)) })}
          </Link>
        )}
      </div>
    </li>
  );
}

function YearsTable({ years }: { years: A.ReadYear[] }): JSX.Element {
  return (
    <section aria-labelledby="boeken-mine-years">
      <h2 id="boeken-mine-years" className="boeken-h2">
        {t("boeken.mine.years")}
      </h2>
      <table className="boeken-years">
        <tbody>
          {years.map((y) => (
            <tr key={y.year}>
              <th scope="row">{y.year}</th>
              <td>{t("boeken.mine.yearBooks", { n: y.books })}</td>
              <td className="muted">{y.pages ? t("boeken.mine.yearPages", { n: fmt.number(y.pages) }) : ""}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

// --- overnemen uit Goodreads of StoryGraph -----------------------------------------------------

export function ImportDialog({ onClose, onDone }: { onClose: () => void; onDone: () => void }): JSX.Element {
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<A.ImportResult | null>(null);

  async function run() {
    if (!file || busy) return;
    if (file.size > MAX_CSV) {
      setError(t("boeken.mine.tooBig"));
      return;
    }
    setBusy(true);
    setError(null);
    try {
      setResult(await A.importReads(await file.text()));
      onDone();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog
      title={t("boeken.mine.importTitle")}
      onClose={onClose}
      actions={
        result ? (
          <Button variant="primary" onClick={onClose}>
            {t("boeken.close")}
          </Button>
        ) : (
          <>
            <Button onClick={onClose}>{t("boeken.cancel")}</Button>
            <Button variant="primary" busy={busy} disabled={!file} onClick={() => void run()}>
              {t("boeken.mine.importRun")}
            </Button>
          </>
        )
      }
    >
      <p className="muted">{t("boeken.mine.importHelp")}</p>
      {!result && (
        <Field label={t("boeken.mine.importFile")} error={error}>
          {(c) => (
            <input
              {...c}
              type="file"
              accept=".csv,text/csv"
              onChange={(e) => {
                setFile(e.target.files?.[0] ?? null);
                setError(null);
              }}
            />
          )}
        </Field>
      )}
      {result && (
        <>
          <p role="status">{t("boeken.mine.importDone", { matched: result.matched, rows: result.rows, updated: result.updated })}</p>
          {result.unmatched.length > 0 && (
            <>
              <p>{t("boeken.mine.importMissing")}</p>
              <ul className="boeken-unmatched">
                {result.unmatched.map((x, i) => (
                  // biome-ignore lint/suspicious/noArrayIndexKey: een vaste lijst
                  <li key={i}>{x}</li>
                ))}
              </ul>
            </>
          )}
        </>
      )}
    </Dialog>
  );
}

// --- je e-reader: mailadres en OPDS ------------------------------------------------------------

export function EreaderDialog({ onClose }: { onClose: () => void }): JSX.Element {
  const user = useCurrentUser();
  const [e, setE] = useState<A.Ereader | null>(null);
  const [address, setAddress] = useState("");
  const [account, setAccount] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const opds = `${window.location.origin}${OPDS_PATH}`;

  useEffect(() => {
    A.ereader().then(
      (v) => {
        setE(v);
        setAddress(v.address);
        setAccount(v.account ?? v.accounts[0]?.id ?? "");
      },
      (x: unknown) => setError(errorText(x)),
    );
  }, []);

  async function save() {
    if (!e || busy) return;
    setBusy(true);
    setError(null);
    try {
      await A.saveEreader({ address: address.trim(), account: account || null });
      toast(t("boeken.ereader.saved"), { kind: "ok" });
      onClose();
    } catch (x) {
      setError(errorText(x));
    } finally {
      setBusy(false);
    }
  }

  async function copy() {
    try {
      await navigator.clipboard.writeText(opds);
      toast(t("boeken.ereader.copied"), { kind: "ok" });
    } catch (x) {
      toast(errorText(x), { kind: "error" });
    }
  }

  return (
    <Dialog
      title={t("boeken.ereader.title")}
      onClose={onClose}
      actions={
        <>
          <Button onClick={onClose}>{t("boeken.cancel")}</Button>
          <Button variant="primary" busy={busy} disabled={!e} onClick={() => void save()}>
            {t("boeken.ereader.save")}
          </Button>
        </>
      }
    >
      {error && <p role="alert">{error}</p>}
      {!e && !error && <Skeleton lines={3} />}
      {e && (
        <form
          className="boeken-form"
          onSubmit={(ev) => {
            ev.preventDefault();
            void save();
          }}
        >
          <Field label={t("boeken.ereader.address")} hint={t("boeken.ereader.addressHelp")}>
            {(c) => <input {...c} type="email" value={address} autoComplete="off" onChange={(ev) => setAddress(ev.target.value)} />}
          </Field>
          {e.mail && e.accounts.length > 0 ? (
            <Field label={t("boeken.ereader.account")}>
              {(c) => (
                <select {...c} value={account} onChange={(ev) => setAccount(ev.target.value)}>
                  {e.accounts.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.name && a.name !== a.email ? `${a.name} (${a.email})` : a.email}
                    </option>
                  ))}
                </select>
              )}
            </Field>
          ) : (
            <p className="muted">{t("boeken.ereader.noMail")}</p>
          )}
        </form>
      )}
      <section className="boeken-opds" aria-labelledby="boeken-opds-title">
        <h3 id="boeken-opds-title">{t("boeken.ereader.opds")}</h3>
        <p className="muted">{t("boeken.ereader.opdsHelp")}</p>
        <p className="boeken-copy">
          <code>{opds}</code>
          <Button variant="ghost" icon="copy" onClick={() => void copy()}>
            {t("boeken.ereader.copy")}
          </Button>
        </p>
        {user?.email && <p className="muted">{t("boeken.ereader.opdsUser", { email: user.email })}</p>}
        <p>
          <Link to="/account#account-devices">{t("boeken.ereader.appPasswords")}</Link>
        </p>
      </section>
    </Dialog>
  );
}

// --- op de pagina van een boek -----------------------------------------------------------------

/** Hoe je ervoor staat met dit boek: status en sterren meteen bewaard, data en notitie in een
 * dialoog. Alleen wat verandert gaat mee (de server houdt de rest). */
export function MineBox({ book, onSaved }: { book: A.BookDetail; onSaved: (m: A.Mine | null) => void }): JSX.Element {
  const m = book.mine;
  const [busy, setBusy] = useState(false);
  const [edit, setEdit] = useState(false);

  async function save(body: A.MineIn) {
    setBusy(true);
    try {
      const out = (await A.setMine(book.id, body)) ?? null;
      onSaved(out);
      toast(out ? t("boeken.mine.saved") : t("boeken.mine.removed"), { kind: "ok" });
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(false);
    }
  }

  const summary = m ? mineSummary(m) : "";
  return (
    <div className="boeken-mine" role="group" aria-label={t("boeken.mine.label")}>
      <label>
        {t("boeken.mine.status")}{" "}
        <select
          value={m?.status ?? ""}
          disabled={busy}
          onChange={(e) => void save({ status: A.READ_STATUSES.find((s) => s === e.target.value) ?? null })}
        >
          <option value="">{t("boeken.mine.none")}</option>
          {A.READ_STATUSES.map((s) => (
            <option key={s} value={s}>
              {t(`boeken.mine.statuses.${s}`)}
            </option>
          ))}
        </select>
      </label>
      {m && (
        <label>
          {t("boeken.mine.stars")}{" "}
          <select
            value={m.stars ?? ""}
            disabled={busy}
            onChange={(e) => void save({ status: m.status, stars: e.target.value ? Number(e.target.value) : null })}
          >
            <option value="">{t("boeken.mine.noStars")}</option>
            {STARS.map((n) => (
              <option key={n} value={n}>
                {t("boeken.mine.starsValue", { n })}
              </option>
            ))}
          </select>
        </label>
      )}
      {summary && <span className="muted">{summary}</span>}
      {m && (
        <Button variant="ghost" icon="calendar" onClick={() => setEdit(true)}>
          {t("boeken.mine.edit")}
        </Button>
      )}
      {edit && m && (
        <MineDialog
          book={book}
          mine={m}
          onClose={() => setEdit(false)}
          onSaved={(out) => {
            setEdit(false);
            onSaved(out);
          }}
        />
      )}
    </div>
  );
}

function MineDialog({
  book,
  mine,
  onClose,
  onSaved,
}: {
  book: A.BookDetail;
  mine: A.Mine;
  onClose: () => void;
  onSaved: (m: A.Mine | null) => void;
}): JSX.Element {
  const [started, setStarted] = useState(mine.started_on ?? "");
  const [finished, setFinished] = useState(mine.finished_on ?? "");
  const [percent, setPercent] = useState(String(Math.round(mine.percent)));
  const [note, setNote] = useState(mine.note ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function save() {
    const p = Number(percent);
    setBusy(true);
    setError(null);
    try {
      const out = await A.setMine(book.id, {
        status: mine.status,
        started_on: started || null,
        finished_on: finished || null,
        percent: Number.isFinite(p) ? Math.max(0, Math.min(100, p)) : null,
        note: note.trim() || null,
      });
      toast(t("boeken.mine.saved"), { kind: "ok" });
      onSaved(out ?? null);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog
      title={t("boeken.mine.editTitle", { title: book.title })}
      onClose={onClose}
      actions={
        <>
          <Button onClick={onClose}>{t("boeken.cancel")}</Button>
          <Button variant="primary" busy={busy} onClick={() => void save()}>
            {t("boeken.mine.save")}
          </Button>
        </>
      }
    >
      <form
        className="boeken-form"
        onSubmit={(e) => {
          e.preventDefault();
          void save();
        }}
      >
        {error && <p role="alert">{error}</p>}
        <Field label={t("boeken.mine.started")}>
          {(c) => <input {...c} type="date" value={started} onChange={(e) => setStarted(e.target.value)} />}
        </Field>
        <Field label={t("boeken.mine.finished")}>
          {(c) => <input {...c} type="date" value={finished} onChange={(e) => setFinished(e.target.value)} />}
        </Field>
        {mine.status !== "read" && (
          <Field label={t("boeken.mine.percent")}>
            {(c) => <input {...c} type="number" min={0} max={100} step={1} value={percent} onChange={(e) => setPercent(e.target.value)} />}
          </Field>
        )}
        <Field label={t("boeken.mine.note")}>
          {(c) => <textarea {...c} rows={5} maxLength={5000} value={note} onChange={(e) => setNote(e.target.value)} />}
        </Field>
      </form>
    </Dialog>
  );
}
