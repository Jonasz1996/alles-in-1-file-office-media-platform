// Boeken: de pagina van een schrijver (/boeken/schrijver/<id>) en van een boek
// (/boeken/boek/<id>). Lezen mag iedereen die de bibliotheek ziet; volgen, zoeken, bewerken,
// samenvoegen, ordenen en weghalen alleen een beheerder. Downloaden naar je eigen apparaat kan
// iedereen die het boek ziet.

import { type JSX, useCallback, useEffect, useMemo, useState } from "react";
import { api } from "../api";
import { crossApi } from "../crossApi";
import { useReloadOn } from "../events";
import { errorText, fmt, t } from "../i18n";
import { Link } from "../links";
import { navigate } from "../router";
import { Button } from "../ui/Button";
import { prompt } from "../ui/dialogs";
import { Icon } from "../ui/Icon";
import { MenuButton, type MenuItem } from "../ui/Menu";
import { PageTitle } from "../ui/PageTitle";
import { Skeleton } from "../ui/Spinner";
import { toast } from "../ui/toast";
import { GrabTable } from "./Activity";
import * as A from "./api";
import { EditBookDialog, EditionsDialog, ReleasesDialog } from "./Dialogs";
import { BooksTable, UpgradeBadge } from "./Lists";
import { MergeDialog, OrganizeDialog, RemoveDialog } from "./Manage";
import { authorPath, bookPath, booksOf, HOME, seriesLabel, wanted } from "./model";
import { Cover, langName, StatusBadge, whenText } from "./parts";

const WANTS: readonly A.Want[] = ["ebook", "audiobook", "both"];

/** Een link of zip downloaden zonder de pagina te verlaten. */
function follow(url: string, name: string): void {
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
}

function useDetail<T>(id: string, get: (id: string) => Promise<T>) {
  const [item, setItem] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(async () => {
    try {
      setItem(await get(id));
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
  }, [id, get]);
  useEffect(() => {
    setItem(null);
    setError(null);
    void load();
  }, [load]);
  useReloadOn((e) => e.type === "boeken", () => void load(), 700);
  return { item, setItem, error, load };
}

function Crumbs({ author }: { author?: { id: string; name: string } }): JSX.Element {
  return (
    <nav className="crumbs" aria-label={t("boeken.crumbs")}>
      <Link to={HOME}>{t("boeken.title")}</Link>
      {author && (
        <>
          <span aria-hidden="true"> / </span>
          <Link to={authorPath(author.id)}>{author.name}</Link>
        </>
      )}
    </nav>
  );
}

// --- schrijver ---------------------------------------------------------------------------------

export function AuthorView({
  id,
  lib,
  admin,
  today,
  onLibrary,
  onChanged,
}: {
  id: string;
  lib: A.LibraryView | null;
  admin: boolean;
  today: string;
  onLibrary: (id: string) => void;
  onChanged: () => void;
}): JSX.Element {
  const { item: a, setItem, error, load } = useDetail(id, A.author);
  const [busy, setBusy] = useState<string | null>(null);
  const [dialog, setDialog] = useState<null | "remove" | "merge" | "organize">(null);

  useEffect(() => {
    if (a && lib?.id !== a.library_id) onLibrary(a.library_id);
  }, [a, lib?.id, onLibrary]);

  const books = useMemo(() => (a && lib?.id === a.library_id ? booksOf(lib.books, a.id) : []), [a, lib]);
  const authors = useMemo(() => new Map(a ? [[a.id, a]] : []), [a]);

  if (error && !a) return <AuthorMissing text={error} />;
  if (!a) return <Skeleton lines={5} />;

  async function run(what: string, job: () => Promise<void>) {
    setBusy(what);
    try {
      await job();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(null);
    }
  }

  const change = (patch: A.AuthorPatch) =>
    run("change", async () => {
      setItem(await A.changeAuthor(a.id, patch));
      onChanged();
    });

  const searchMissing = () =>
    run("search", async () => {
      // Wat ontbreekt van de gevolgde boeken, ook als de schrijver zelf (nog) niet gevolgd wordt:
      // Nu zoeken zet hem dan aan
      const list = wanted(books, new Map([[a.id, { ...a, monitored: true }]]), today);
      if (list.length === 0) {
        toast(t("boeken.author.nothingMissing"));
        return;
      }
      for (const b of list) await A.searchNow(b.id);
      toast(t("boeken.author.searching", { n: list.length }), { kind: "ok" });
      onChanged();
    });

  const menu = (): MenuItem[] => [
    {
      id: "rename",
      label: t("boeken.author.rename"),
      icon: "rename",
      onSelect: () =>
        void prompt({ title: t("boeken.author.rename"), label: t("boeken.author.name"), initial: a.name, confirm: t("boeken.settings.save") }).then(
          (name) => {
            if (name?.trim() && name.trim() !== a.name) void change({ name: name.trim() });
          },
        ),
    },
    { id: "all", label: t("boeken.author.monitorAll"), icon: "check", onSelect: () => void change({ books_monitored: true }) },
    { id: "none", label: t("boeken.author.monitorNone"), onSelect: () => void change({ books_monitored: false }) },
    {
      id: "merge",
      label: t("boeken.merge.action"),
      icon: "link",
      separatorBefore: true,
      disabled: lib?.id !== a.library_id,
      onSelect: () => setDialog("merge"),
    },
    { id: "organize", label: t("boeken.organize.action"), icon: "move", onSelect: () => setDialog("organize") },
    {
      id: "remove",
      label: t("boeken.author.remove"),
      icon: "trash",
      danger: true,
      separatorBefore: true,
      onSelect: () => setDialog("remove"),
    },
  ];

  return (
    <>
      <Crumbs />
      <PageTitle
        actions={
          admin ? (
            <>
              {a.ol_key && (
                <Button
                  icon="history"
                  busy={busy === "refresh"}
                  onClick={() =>
                    void run("refresh", async () => {
                      setItem(await A.refreshAuthor(a.id));
                      toast(t("boeken.author.refreshed"), { kind: "ok" });
                      onChanged();
                    })
                  }
                >
                  {t("boeken.author.refresh")}
                </Button>
              )}
              <Button icon="search" busy={busy === "search"} onClick={() => void searchMissing()}>
                {t("boeken.author.searchMissing")}
              </Button>
              <MenuButton icon="more" label={t("boeken.actions.more")} items={menu} />
            </>
          ) : undefined
        }
      >
        {a.name}
      </PageTitle>
      <div className="boeken-detail">
        <Cover src={a.photo} size="l" kind="author" />
        <div className="boeken-facts">
          <p>
            {t("boeken.booksCount", { n: a.books })} · {t("boeken.haveOf", { have: a.have, n: a.books })}
            {a.size ? ` · ${fmt.bytes(a.size)}` : ""}
          </p>
          <p className="muted">
            {t("boeken.source")}: {t(`boeken.sources.${a.source}`)}
            {a.ol_key && (
              <>
                {" · "}
                <a href={`https://openlibrary.org/authors/${encodeURIComponent(a.ol_key)}`} target="_blank" rel="noopener noreferrer">
                  {t("boeken.openLibrary")}
                </a>
              </>
            )}
            {a.folder_id && (
              <>
                {" · "}
                <Link to={`/map/${encodeURIComponent(a.folder_id)}`}>{t("boeken.openFolder")}</Link>
              </>
            )}
            {a.refreshed_at && ` · ${t("boeken.author.lastRefresh", { when: fmt.relative(a.refreshed_at) })}`}
          </p>
          {admin && (
            <div className="boeken-controls">
              <label className="check" title={t("boeken.monitoredHint")}>
                <input type="checkbox" checked={a.monitored} disabled={busy === "change"} onChange={(e) => void change({ monitored: e.target.checked })} />
                {t("boeken.monitored")}
              </label>
              <label className="check">
                <input
                  type="checkbox"
                  checked={a.monitor_new === "all"}
                  disabled={busy === "change"}
                  onChange={(e) => void change({ monitor_new: e.target.checked ? "all" : "none" })}
                />
                {t("boeken.monitorNew")}
              </label>
              <label>
                {t("boeken.want")}{" "}
                <select value={a.want} disabled={busy === "change"} onChange={(e) => void change({ want: e.target.value as A.Want })}>
                  {WANTS.map((w) => (
                    <option key={w} value={w}>
                      {t(`boeken.wants.${w}`)}
                    </option>
                  ))}
                </select>
              </label>
            </div>
          )}
          {a.bio && (
            <details className="boeken-bio">
              <summary>{t("boeken.author.bio")}</summary>
              <p>{a.bio}</p>
            </details>
          )}
        </div>
      </div>
      <section aria-labelledby="boeken-author-books">
        <h2 id="boeken-author-books" className="boeken-h2">
          {t("boeken.author.books")}
        </h2>
        {!lib || lib.id !== a.library_id ? (
          <Skeleton lines={3} />
        ) : books.length === 0 ? (
          <p className="muted">{t("boeken.emptyBooks")}</p>
        ) : (
          <BooksTable
            books={books}
            authors={authors}
            showAuthor={false}
            monitor={
              admin
                ? (b, on) =>
                    void run("monitor", async () => {
                      await A.changeBook(b.id, { monitored: on });
                      onChanged();
                    })
                : undefined
            }
          />
        )}
      </section>
      {dialog === "remove" && (
        <RemoveDialog
          title={t("boeken.remove.titleAuthor", { name: a.name })}
          text={t("boeken.remove.textAuthors")}
          onClose={() => setDialog(null)}
          onRemove={async (o) => {
            await A.removeAuthor(a.id, o);
            toast(t("boeken.remove.done", { name: a.name }), { kind: "ok" });
            onChanged();
            navigate(HOME);
          }}
        />
      )}
      {dialog === "merge" && lib && (
        <MergeDialog
          kind="author"
          keep={{ id: a.id, name: a.name }}
          lib={lib}
          onClose={() => setDialog(null)}
          onMerged={(kept) => {
            setDialog(null);
            onChanged();
            if (kept === a.id) void load();
            else navigate(authorPath(kept));
          }}
        />
      )}
      {dialog === "organize" && (
        <OrganizeDialog libraryId={a.library_id} authorIds={[a.id]} onClose={() => setDialog(null)} onDone={onChanged} />
      )}
    </>
  );
}

function AuthorMissing({ text }: { text: string }): JSX.Element {
  return (
    <>
      <Crumbs />
      <p role="alert">{text}</p>
      <p>
        <Link to={HOME}>{t("boeken.title")}</Link>
      </p>
    </>
  );
}

// --- boek --------------------------------------------------------------------------------------

type BookDialog = null | "edit" | "editions" | "releases" | "remove" | "merge" | "organize";

export function BookView({
  id,
  lib,
  admin,
  onLibrary,
  onChanged,
}: {
  id: string;
  lib: A.LibraryView | null;
  admin: boolean;
  onLibrary: (id: string) => void;
  onChanged: () => void;
}): JSX.Element {
  const { item: b, setItem, error, load } = useDetail(id, A.book);
  const [busy, setBusy] = useState<string | null>(null);
  const [dialog, setDialog] = useState<BookDialog>(null);

  useEffect(() => {
    if (b && lib?.id !== b.library_id) onLibrary(b.library_id);
  }, [b, lib?.id, onLibrary]);

  if (error && !b) return <AuthorMissing text={error} />;
  if (!b) return <Skeleton lines={6} />;

  async function run(what: string, job: () => Promise<void>) {
    setBusy(what);
    try {
      await job();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(null);
    }
  }

  const change = (patch: A.BookPatch) =>
    run("change", async () => {
      setItem(await A.changeBook(b.id, patch));
      onChanged();
    });

  const saved = (next: A.BookDetail) => {
    setItem(next);
    setDialog(null);
    onChanged();
  };

  const download = (f: A.BookFile) =>
    run(`file-${f.id}`, async () => follow(await api.downloadUrl(f.id), f.name));

  const zip = () =>
    run("zip", async () => {
      const link = await crossApi.archiveLink(
        b.entries.map((e) => e.node_id),
        b.title,
      );
      follow(link.url, `${b.title}.zip`);
    });

  const folder = b.entries.find((e) => e.dir)?.folder_id ?? b.entries[0]?.folder_id ?? null;
  const series = seriesLabel(b);
  const when = whenText(b);
  const g = b.grab;

  const menu = (): MenuItem[] => [
    { id: "edit", label: t("boeken.book.edit"), icon: "rename", onSelect: () => setDialog("edit") },
    ...(b.ol_key ? [{ id: "editions", label: t("boeken.editions.load"), icon: "list" as const, onSelect: () => setDialog("editions") }] : []),
    {
      id: "merge",
      label: t("boeken.merge.action"),
      icon: "link",
      separatorBefore: true,
      disabled: lib?.id !== b.library_id,
      onSelect: () => setDialog("merge"),
    },
    { id: "organize", label: t("boeken.organize.action"), icon: "move", onSelect: () => setDialog("organize") },
    {
      id: "remove",
      label: t("boeken.book.remove"),
      icon: "trash",
      danger: true,
      separatorBefore: true,
      onSelect: () => setDialog("remove"),
    },
  ];

  return (
    <>
      <Crumbs author={{ id: b.author_id, name: b.author }} />
      <PageTitle
        actions={
          admin ? (
            <>
              <Button
                icon="search"
                busy={busy === "search"}
                onClick={() =>
                  void run("search", async () => {
                    await A.searchNow(b.id);
                    toast(t("boeken.book.searchQueued"), { kind: "ok" });
                    void load();
                  })
                }
              >
                {t("boeken.book.searchNow")}
              </Button>
              <Button icon="list" onClick={() => setDialog("releases")}>
                {t("boeken.releases.title")}
              </Button>
              <MenuButton icon="more" label={t("boeken.actions.more")} items={menu} />
            </>
          ) : undefined
        }
      >
        {b.title}
      </PageTitle>
      <div className="boeken-detail">
        <Cover src={b.cover} size="l" />
        <div className="boeken-facts">
          <p className="boeken-sub">
            <Link to={authorPath(b.author_id)}>{b.author}</Link>
            {series ? ` · ${series}` : ""}
          </p>
          <p>
            <StatusBadge book={b} /> <UpgradeBadge book={b} />
          </p>
          {g && (g.state === "downloading" || g.state === "importing") && (
            <progress
              max={100}
              value={Math.round(g.progress * 100)}
              aria-label={t("boeken.book.grab", {
                format: t(`boeken.formats.${g.format}`),
                state: t(`boeken.activity.states.${g.state}`),
                progress: fmt.percent(g.progress),
              })}
            />
          )}
          <dl className="boeken-dl">
            {when && (
              <>
                <dt>{b.release_date ? t("boeken.book.releaseDate") : t("boeken.book.year")}</dt>
                <dd>{when}</dd>
              </>
            )}
            <dt>{t("boeken.book.language")}</dt>
            <dd>{langName(b.language)}</dd>
            {b.isbn && (
              <>
                <dt>{t("boeken.book.isbn")}</dt>
                <dd>{b.isbn}</dd>
              </>
            )}
            {b.pages && (
              <>
                <dt>{t("boeken.book.pages")}</dt>
                <dd>{b.pages}</dd>
              </>
            )}
            {b.alt_titles.length > 0 && (
              <>
                <dt>{t("boeken.book.altTitles")}</dt>
                <dd>{b.alt_titles.join(" · ")}</dd>
              </>
            )}
            <dt>{t("boeken.source")}</dt>
            <dd>
              {t(`boeken.sources.${b.source}`)}
              {b.ol_key && (
                <>
                  {" · "}
                  <a href={`https://openlibrary.org/works/${encodeURIComponent(b.ol_key)}`} target="_blank" rel="noopener noreferrer">
                    {t("boeken.openLibrary")}
                  </a>
                </>
              )}
            </dd>
            <dt>{t("boeken.want")}</dt>
            <dd>
              {admin ? (
                <select
                  aria-label={t("boeken.want")}
                  value={b.want}
                  disabled={busy === "change"}
                  onChange={(e) => void change({ want: e.target.value as A.Want })}
                >
                  {WANTS.map((w) => (
                    <option key={w} value={w}>
                      {t(`boeken.wants.${w}`)}
                    </option>
                  ))}
                </select>
              ) : (
                t(`boeken.wants.${b.want}`)
              )}
            </dd>
          </dl>
          {admin && (
            <div className="boeken-controls">
              <label className="check" title={t("boeken.monitoredHint")}>
                <input type="checkbox" checked={b.monitored} disabled={busy === "change"} onChange={(e) => void change({ monitored: e.target.checked })} />
                {t("boeken.monitored")}
              </label>
            </div>
          )}
          <p className="muted">{t("boeken.book.added", { when: fmt.relative(b.added) })}</p>
        </div>
      </div>
      {b.description && (
        <section aria-labelledby="boeken-book-description">
          <h2 id="boeken-book-description" className="boeken-h2">
            {t("boeken.book.description")}
          </h2>
          <p className="boeken-description">{b.description}</p>
        </section>
      )}
      <section aria-labelledby="boeken-book-files">
        <div className="toolbar">
          <h2 id="boeken-book-files" className="boeken-h2">
            {t("boeken.book.files")}
          </h2>
          {b.entries.length > 0 && (
            <Button icon="archive" busy={busy === "zip"} onClick={() => void zip()}>
              {t("boeken.book.downloadAll")}
            </Button>
          )}
          {folder && (
            <Link to={`/map/${encodeURIComponent(folder)}`} className="btn">
              {t("boeken.openFolder")}
            </Link>
          )}
        </div>
        {b.files.length === 0 ? (
          <p className="muted">{t("boeken.book.noFiles")}</p>
        ) : (
          <ul className="boeken-files">
            {b.files.map((f) => (
              <li key={f.id}>
                <Icon name={f.kind === "audiobook" ? "audio" : "document"} size={16} />
                <span className="boeken-file-name">{f.name}</span>
                <span className="muted">
                  {f.format.toUpperCase()} · {fmt.bytes(f.size)}
                </span>
                <Button variant="ghost" icon="download" busy={busy === `file-${f.id}`} onClick={() => void download(f)}>
                  {t("boeken.book.download")}
                </Button>
              </li>
            ))}
          </ul>
        )}
      </section>
      {b.grabs.length > 0 && (
        <section aria-labelledby="boeken-book-history">
          <h2 id="boeken-book-history" className="boeken-h2">
            {t("boeken.book.history")}
          </h2>
          <GrabTable grabs={b.grabs} showBook={false} />
        </section>
      )}
      {dialog === "edit" && <EditBookDialog book={b} onClose={() => setDialog(null)} onSaved={saved} />}
      {dialog === "editions" && <EditionsDialog book={b} onClose={() => setDialog(null)} onSaved={saved} />}
      {dialog === "releases" && (
        <ReleasesDialog
          book={b}
          onClose={() => setDialog(null)}
          onGrabbed={() => {
            setDialog(null);
            void load();
            onChanged();
          }}
        />
      )}
      {dialog === "remove" && (
        <RemoveDialog
          title={t("boeken.remove.titleBook", { title: b.title })}
          text={t("boeken.remove.textBooks")}
          onClose={() => setDialog(null)}
          onRemove={async (o) => {
            await A.removeBook(b.id, o);
            toast(t("boeken.remove.done", { name: b.title }), { kind: "ok" });
            onChanged();
            navigate(authorPath(b.author_id));
          }}
        />
      )}
      {dialog === "merge" && lib && (
        <MergeDialog
          kind="book"
          keep={{ id: b.id, name: b.title }}
          lib={lib}
          onClose={() => setDialog(null)}
          onMerged={(kept) => {
            setDialog(null);
            onChanged();
            if (kept === b.id) void load();
            else navigate(bookPath(kept));
          }}
        />
      )}
      {dialog === "organize" && (
        <OrganizeDialog
          libraryId={b.library_id}
          bookIds={[b.id]}
          onClose={() => setDialog(null)}
          onDone={() => {
            void load();
            onChanged();
          }}
        />
      )}
    </>
  );
}
