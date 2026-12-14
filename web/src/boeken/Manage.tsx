// Boeken: beheren zoals in Readarr. Weghalen met "ook de bestanden" en "uitsluiten" (komt niet
// terug), samenvoegen (boek met boek, schrijver met schrijver), bestanden ordenen met eerst een
// voorbeeld (Rename/Organize), en de balk voor een selectie (Mass Editor). Alleen een beheerder.

import { type FormEvent, type JSX, useEffect, useMemo, useState } from "react";
import { errorText, fold, t } from "../i18n";
import { Button } from "../ui/Button";
import { confirm } from "../ui/dialogs";
import { Dialog } from "../ui/Dialog";
import { MenuButton, type MenuItem } from "../ui/Menu";
import { Skeleton } from "../ui/Spinner";
import { toast } from "../ui/toast";
import * as A from "./api";
import { seriesLabel } from "./model";
import { Cover, whenText } from "./parts";

const WANTS: readonly A.Want[] = ["ebook", "audiobook", "both"];

/** Een selectie in een lijst (boeken of schrijvers). */
export interface Selection {
  ids: ReadonlySet<string>;
  toggle: (id: string, on: boolean) => void;
  setAll: (ids: readonly string[], on: boolean) => void;
}

// --- weghalen ----------------------------------------------------------------------------------

/** Weghalen met twee vinkjes: ook de bestanden (naar de prullenbak) en uitsluiten. */
export function RemoveDialog({
  title,
  text,
  onClose,
  onRemove,
}: {
  title: string;
  text: string;
  onClose: () => void;
  onRemove: (o: A.RemoveOptions) => Promise<void>;
}): JSX.Element {
  const [files, setFiles] = useState(false);
  const [exclude, setExclude] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      await onRemove({ files, exclude });
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  }

  return (
    <Dialog title={title} size="s" onClose={onClose}>
      <form className="boeken-form" onSubmit={(e) => void submit(e)}>
        <p>{text}</p>
        <div>
          <label className="check">
            <input type="checkbox" checked={files} onChange={(e) => setFiles(e.target.checked)} />
            {t("boeken.remove.files")}
          </label>
          <p className="muted boeken-indent">{t("boeken.remove.filesHint")}</p>
        </div>
        <div>
          <label className="check">
            <input type="checkbox" checked={exclude} onChange={(e) => setExclude(e.target.checked)} />
            {t("boeken.remove.exclude")}
          </label>
          <p className="muted boeken-indent">{t("boeken.remove.excludeHint")}</p>
        </div>
        {error && (
          <p className="field-error" role="alert">
            {error}
          </p>
        )}
        <div className="dialog-actions">
          <Button variant="ghost" onClick={onClose} data-autofocus="">
            {t("boeken.cancel")}
          </Button>
          <Button type="submit" variant="danger" busy={busy}>
            {t("boeken.remove.confirm")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

// --- samenvoegen -------------------------------------------------------------------------------

const MERGE_LIMIT = 50;

interface Candidate {
  id: string;
  name: string;
  detail: string;
  cover: string | null;
}

/** Een ander boek (of andere schrijver) laten opgaan in dit: kies uit de bibliotheek. */
export function MergeDialog({
  kind,
  keep,
  lib,
  onClose,
  onMerged,
}: {
  kind: "book" | "author";
  keep: { id: string; name: string };
  lib: A.LibraryView;
  onClose: () => void;
  onMerged: (id: string) => void;
}): JSX.Element {
  const [query, setQuery] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const names = useMemo(() => new Map(lib.authors.map((a) => [a.id, a.name])), [lib]);
  const all = useMemo<Candidate[]>(
    () =>
      kind === "book"
        ? lib.books
            .filter((b) => b.id !== keep.id)
            .map((b) => ({
              id: b.id,
              name: b.title,
              detail: [names.get(b.author_id), seriesLabel(b), whenText(b), t(`boeken.sources.${b.source}`)].filter(Boolean).join(" · "),
              cover: b.cover,
            }))
        : lib.authors
            .filter((a) => a.id !== keep.id)
            .map((a) => ({
              id: a.id,
              name: a.name,
              detail: [t("boeken.booksCount", { n: a.books }), t(`boeken.sources.${a.source}`)].join(" · "),
              cover: a.photo,
            })),
    [kind, keep.id, lib, names],
  );
  const q = fold(query.trim());
  const hits = all.filter((c) => !q || fold(`${c.name} ${c.detail}`).includes(q));

  async function pick(c: Candidate) {
    const ok = await confirm({
      title: t("boeken.merge.confirm"),
      message: t("boeken.merge.confirmText", { gone: c.name, keep: keep.name }),
      confirm: t("boeken.merge.confirm"),
      danger: true,
    });
    if (!ok) return;
    setBusy(c.id);
    try {
      const out = await A.merge({ kind, keep: keep.id, gone: c.id });
      toast(t("boeken.merge.done"), { kind: "ok" });
      onMerged(out.id);
    } catch (err) {
      toast(errorText(err), { kind: "error" });
      setBusy(null);
    }
  }

  return (
    <Dialog
      title={kind === "book" ? t("boeken.merge.titleBook", { title: keep.name }) : t("boeken.merge.titleAuthor", { name: keep.name })}
      size="m"
      onClose={onClose}
      actions={
        <Button variant="ghost" onClick={onClose}>
          {t("boeken.cancel")}
        </Button>
      }
    >
      <p className="muted">
        {kind === "book" ? t("boeken.merge.introBook", { title: keep.name }) : t("boeken.merge.introAuthor", { name: keep.name })}
      </p>
      <label className="boeken-search">
        <span className="sr-only">{t("boeken.merge.search")}</span>
        <input
          type="search"
          value={query}
          placeholder={t("boeken.merge.search")}
          data-autofocus=""
          onChange={(e) => setQuery(e.target.value)}
        />
      </label>
      {hits.length === 0 ? (
        <p className="muted">{t("boeken.merge.none")}</p>
      ) : (
        <ul className="boeken-hits" aria-live="polite">
          {hits.slice(0, MERGE_LIMIT).map((c) => (
            <li key={c.id} className="boeken-hit">
              <Cover src={c.cover} size="m" kind={kind === "author" ? "author" : "book"} />
              <span className="boeken-hit-text">
                <strong>{c.name}</strong>
                <span className="muted boeken-hit-facts">{c.detail}</span>
              </span>
              <span className="boeken-hit-action">
                <Button busy={busy === c.id} disabled={busy !== null && busy !== c.id} onClick={() => void pick(c)}>
                  {t("boeken.merge.pick")}
                </Button>
              </span>
            </li>
          ))}
        </ul>
      )}
      {hits.length > MERGE_LIMIT && <p className="muted">{t("boeken.merge.more")}</p>}
    </Dialog>
  );
}

// --- ordenen -----------------------------------------------------------------------------------

/** Bestanden ordenen: eerst het voorbeeld (wat er verplaatst of hernoemd wordt), dan Ordenen. */
export function OrganizeDialog({
  libraryId,
  bookIds,
  authorIds,
  onClose,
  onDone,
}: {
  libraryId: string;
  bookIds?: readonly string[];
  authorIds?: readonly string[];
  onClose: () => void;
  onDone: () => void;
}): JSX.Element {
  const [plan, setPlan] = useState<A.Organized | null>(null);
  const [result, setResult] = useState<A.Organized | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // Vast bij het openen (de lijst eromheen kan intussen opnieuw laden)
  const [body] = useState(() => ({
    library_id: libraryId,
    ...(bookIds ? { book_ids: [...bookIds] } : {}),
    ...(authorIds ? { author_ids: [...authorIds] } : {}),
  }));

  useEffect(() => {
    let live = true;
    A.organize({ ...body, apply: false }).then(
      (p) => live && setPlan(p),
      (e) => live && setError(errorText(e)),
    );
    return () => {
      live = false;
    };
  }, [body]);

  async function apply() {
    setBusy(true);
    setError(null);
    try {
      const r = await A.organize({ ...body, apply: true });
      setResult(r);
      if (r.done) toast(t("boeken.organize.done", { n: r.done }), { kind: "ok" });
      onDone();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  const moves = plan?.moves ?? [];
  return (
    <Dialog
      title={t("boeken.organize.title")}
      size="l"
      onClose={onClose}
      actions={
        <>
          <Button variant="ghost" onClick={onClose}>
            {t("boeken.close")}
          </Button>
          {!result && moves.length > 0 && (
            <Button variant="primary" icon="move" busy={busy} onClick={() => void apply()}>
              {t("boeken.organize.start")}
            </Button>
          )}
        </>
      }
    >
      <p className="muted">{t("boeken.organize.intro")}</p>
      {error && <p role="alert">{error}</p>}
      {!plan && !error && (
        <>
          <p role="status">{t("boeken.organize.loading")}</p>
          <Skeleton lines={4} />
        </>
      )}
      {result && (
        <div role="status" className="boeken-result">
          <p>{t("boeken.organize.done", { n: result.done })}</p>
          {result.failed.length > 0 && (
            <>
              <p>{t("boeken.organize.failed", { n: result.failed.length })}</p>
              <ul className="boeken-paths">
                {result.failed.map((f) => (
                  <li key={f.path}>
                    <code>{f.path}</code> <span className="muted">{f.reason}</span>
                  </li>
                ))}
              </ul>
            </>
          )}
        </div>
      )}
      {plan && !result && moves.length === 0 && <p>{t("boeken.organize.none")}</p>}
      {plan && !result && moves.length > 0 && (
        <>
          <p role="status">{t("boeken.organize.count", { n: moves.length })}</p>
          {plan.truncated && <p className="boeken-note">{t("boeken.organize.truncated")}</p>}
          <div className="table-wrap">
            <table className="boeken-table boeken-moves">
              <thead>
                <tr>
                  <th>{t("boeken.activity.book")}</th>
                  <th>{t("boeken.organize.old")}</th>
                  <th>{t("boeken.organize.new")}</th>
                </tr>
              </thead>
              <tbody>
                {moves.map((m) => (
                  <tr key={`${m.book_id}:${m.old}`}>
                    <td className="wrap">{m.book}</td>
                    <td className="wrap">
                      <code>{m.old}</code>
                    </td>
                    <td className="wrap">
                      <code>{m.new}</code>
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

// --- selectie ----------------------------------------------------------------------------------

export type BulkRequest =
  | { kind: "bulk"; action: A.BookAction | A.AuthorAction; want?: A.Want; monitor_new?: "all" | "none" }
  | { kind: "remove" }
  | { kind: "organize" };

/** De balk boven een selectie: volgen, formaat, zoeken, weghalen en meer, in één keer. */
export function BulkBar({
  target,
  count,
  busy,
  onAction,
  onClear,
}: {
  target: "books" | "authors";
  count: number;
  busy: boolean;
  onAction: (r: BulkRequest) => void;
  onClear: () => void;
}): JSX.Element {
  const more = (): MenuItem[] => [
    ...(target === "authors"
      ? [
          {
            id: "monitorNew",
            label: t("boeken.bulk.monitorNew"),
            onSelect: () => onAction({ kind: "bulk", action: "monitor_new", monitor_new: "all" }),
          },
          {
            id: "noMonitorNew",
            label: t("boeken.bulk.noMonitorNew"),
            onSelect: () => onAction({ kind: "bulk", action: "monitor_new", monitor_new: "none" }),
          },
          { id: "refresh", label: t("boeken.bulk.refresh"), icon: "sync" as const, onSelect: () => onAction({ kind: "bulk", action: "refresh" }) },
        ]
      : []),
    { id: "organize", label: t("boeken.bulk.organize"), icon: "move", onSelect: () => onAction({ kind: "organize" }) },
    {
      id: "remove",
      label: t("boeken.bulk.remove"),
      icon: "trash",
      danger: true,
      separatorBefore: true,
      onSelect: () => onAction({ kind: "remove" }),
    },
  ];
  const off = busy || count === 0;
  return (
    <div className="toolbar boeken-bulk" role="group" aria-label={t("boeken.bulk.label")}>
      <strong role="status">{t("boeken.bulk.selected", { n: count })}</strong>
      <Button disabled={off} onClick={() => onAction({ kind: "bulk", action: "monitor" })}>
        {t("boeken.bulk.monitor")}
      </Button>
      <Button disabled={off} onClick={() => onAction({ kind: "bulk", action: "unmonitor" })}>
        {t("boeken.bulk.unmonitor")}
      </Button>
      <label>
        {t("boeken.bulk.want")}{" "}
        <select
          value=""
          disabled={off}
          onChange={(e) => {
            const want = e.target.value as A.Want;
            if (want) onAction({ kind: "bulk", action: "want", want });
          }}
        >
          <option value="">…</option>
          {WANTS.map((w) => (
            <option key={w} value={w}>
              {t(`boeken.wants.${w}`)}
            </option>
          ))}
        </select>
      </label>
      <Button icon="search" disabled={off} onClick={() => onAction({ kind: "bulk", action: "search" })}>
        {t("boeken.bulk.search")}
      </Button>
      <MenuButton icon="more" label={t("boeken.actions.more")} items={() => more().map((i) => ({ ...i, disabled: off }))} />
      <Button variant="ghost" disabled={busy || count === 0} onClick={onClear}>
        {t("boeken.bulk.clear")}
      </Button>
    </div>
  );
}
