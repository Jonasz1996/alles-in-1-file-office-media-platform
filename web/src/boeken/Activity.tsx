// Boeken → Activiteit (beheerder): wat nu downloadt of importeert (torrent of usenet), en de
// geschiedenis. Stoppen zet de release op de zwarte lijst van het boek (de ronde zoekt dan een
// andere); Vergeten haalt een regel uit de geschiedenis (en van de zwarte lijst). Ververst vanzelf
// zolang er iets loopt.

import { type JSX, useCallback, useEffect, useState } from "react";
import { useReloadOn } from "../events";
import { errorText, fmt, t } from "../i18n";
import { Link } from "../links";
import { Button } from "../ui/Button";
import { confirm } from "../ui/dialogs";
import { Skeleton } from "../ui/Spinner";
import { toast } from "../ui/toast";
import * as A from "./api";
import { active, bookPath } from "./model";
import { etaText } from "./parts";

/** Elke 5 seconden zolang er iets downloadt (qBittorrent geeft de voortgang niet zelf door). */
const POLL_MS = 5000;

export function ActivityView(): JSX.Element {
  const [data, setData] = useState<A.Activity | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setData(await A.activity());
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);
  useReloadOn((e) => e.type === "boeken", () => void load(), 500);

  const live = data?.queue.some((g) => g.state === "downloading") ?? false;
  useEffect(() => {
    if (!live) return;
    const timer = window.setInterval(() => void load(), POLL_MS);
    return () => window.clearInterval(timer);
  }, [live, load]);

  async function remove(g: A.Grab) {
    const running = active(g);
    if (
      running &&
      !(await confirm({
        title: t("boeken.activity.stop"),
        message: t("boeken.activity.stopConfirm", { release: g.release }),
        confirm: t("boeken.activity.stop"),
        danger: true,
      }))
    )
      return;
    setBusy(g.id);
    try {
      await A.stopOrForget(g.id);
      if (running) toast(t("boeken.activity.stopped"), { kind: "ok" });
      await load();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(null);
    }
  }

  if (error && !data) return <p role="alert">{error}</p>;
  if (!data) return <Skeleton lines={4} />;
  return (
    <>
      <section className="boeken-activity" aria-labelledby="boeken-queue-head">
        <h2 id="boeken-queue-head" className="boeken-h2">
          {t("boeken.activity.queue")}
        </h2>
        {data.queue.length === 0 ? (
          <p className="muted">{t("boeken.activity.emptyQueue")}</p>
        ) : (
          <ul className="boeken-queue">
            {data.queue.map((g) => (
              <QueueRow key={g.id} g={g} busy={busy === g.id} onStop={() => void remove(g)} />
            ))}
          </ul>
        )}
      </section>
      <section className="boeken-activity" aria-labelledby="boeken-history-head">
        <h2 id="boeken-history-head" className="boeken-h2">
          {t("boeken.activity.history")}
        </h2>
        {data.history.length === 0 ? (
          <p className="muted">{t("boeken.activity.emptyHistory")}</p>
        ) : (
          <GrabTable grabs={data.history} busy={busy} onForget={(g) => void remove(g)} />
        )}
      </section>
    </>
  );
}

function QueueRow({ g, busy, onStop }: { g: A.Grab; busy: boolean; onStop: () => void }): JSX.Element {
  const live = g.state === "downloading";
  const pct = Math.round(g.progress * 100);
  return (
    <li data-state={g.state}>
      <div>
        <Link to={bookPath(g.book_id)} className="boeken-title">
          {g.book}
        </Link>
        <span className="muted"> · {g.author}</span>
      </div>
      <div className="muted boeken-release">{g.release}</div>
      <div className="muted">
        {t(`boeken.activity.states.${g.state}`)} · {t(`boeken.formats.${g.format}`)} · {fmt.bytes(g.size)}
        {g.protocol === "usenet" ? ` · ${t("boeken.protocols.usenet")}` : ""}
        {g.indexer ? ` · ${g.indexer}` : ""}
        {live && g.speed ? ` · ${t("boeken.activity.speed", { speed: fmt.bytes(g.speed) })}` : ""}
        {live && g.eta !== null && g.eta > 0 ? ` · ${etaText(g.eta)}` : ""}
        {live && g.seeds !== null ? ` · ${t("boeken.activity.seeds", { n: g.seeds })}` : ""}
      </div>
      <progress max={100} value={pct} aria-label={t("boeken.book.grab", { format: t(`boeken.formats.${g.format}`), state: t(`boeken.activity.states.${g.state}`), progress: fmt.percent(g.progress) })}>
        {pct}%
      </progress>
      {g.state === "downloading" && (
        <div className="toolbar">
          <Button variant="danger" busy={busy} onClick={onStop}>
            {t("boeken.activity.stop")}
          </Button>
        </div>
      )}
    </li>
  );
}

/** De geschiedenis van downloads (Activiteit, en per boek op de pagina van het boek). */
export function GrabTable({
  grabs,
  busy,
  onForget,
  showBook = true,
}: {
  grabs: readonly A.Grab[];
  busy?: string | null;
  onForget?: (g: A.Grab) => void;
  showBook?: boolean;
}): JSX.Element {
  return (
    <div className="table-wrap">
      <table className="boeken-table boeken-grabs">
        <thead>
          <tr>
            {showBook && <th>{t("boeken.activity.book")}</th>}
            <th>{t("boeken.activity.release")}</th>
            <th>{t("boeken.activity.state")}</th>
            <th>{t("boeken.activity.when")}</th>
            {onForget && (
              <th>
                <span className="sr-only">{t("boeken.activity.forget")}</span>
              </th>
            )}
          </tr>
        </thead>
        <tbody>
          {grabs.map((g) => (
            <tr key={g.id} data-state={g.state}>
              {showBook && (
                <td className="wrap">
                  <Link to={bookPath(g.book_id)}>{g.book}</Link>
                  <div className="muted">{g.author}</div>
                </td>
              )}
              <td className="wrap">
                <span className="boeken-release">{g.release}</span>
                <div className="muted">
                  {t(`boeken.formats.${g.format}`)} · {fmt.bytes(g.size)}
                  {g.protocol === "usenet" ? ` · ${t("boeken.protocols.usenet")}` : ""}
                  {g.indexer ? ` · ${g.indexer}` : ""}
                </div>
              </td>
              <td className="wrap">
                <span className={`boeken-grab is-${g.state}`}>{t(`boeken.activity.states.${g.state}`)}</span>
                {g.reason && g.state !== "imported" && <div className="muted">{g.reason}</div>}
              </td>
              <td title={fmt.dateTime(g.done_at ?? g.created_at)}>{fmt.relative(g.done_at ?? g.created_at)}</td>
              {onForget && (
                <td className="actions">
                  {!active(g) && (
                    <Button
                      variant="ghost"
                      busy={busy === g.id}
                      aria-label={t("boeken.activity.forgetLabel", { release: g.release })}
                      onClick={() => onForget(g)}
                    >
                      {t("boeken.activity.forget")}
                    </Button>
                  )}
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
