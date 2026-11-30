// /activiteit (BACKLOG punt 32): wie wat deed, de nieuwste eerst, per dag. Met ?map=<id> alleen
// in die map en alles daaronder. Een regel opent de map waar het nu staat (bij een map die map
// zelf); wat weg is of niet meer zichtbaar, is gewone tekst. De default export is de pagina
// van de route, in een eigen chunk.

import { type JSX, useEffect, useMemo, useState } from "react";
import { api } from "../api";
import { errorText, fmt, t } from "../i18n";
import { Link } from "../links";
import { type RouteProps, useQueryParam } from "../router";
import { Button } from "../ui/Button";
import { EmptyState } from "../ui/EmptyState";
import { Icon } from "../ui/Icon";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { activity, type ActivityItem, byDay } from "./api";
import "./recent.css";

/** Wie het deed: Jij, de naam, of iemand via een link of het systeem. */
export function whoText(item: ActivityItem): string {
  if (item.mine) return t("recent.activity.you");
  return item.actor_name ?? t("recent.activity.someone");
}

/** Wat er gebeurde, in gewone taal. */
export function actionText(item: ActivityItem): string {
  return t(`recent.activity.action.${item.action}`, {
    detail: item.detail ?? "",
    place: item.place ?? "",
  });
}

export default function ActivityPage(_: RouteProps): JSX.Element {
  const [folder] = useQueryParam("map");
  const [items, setItems] = useState<ActivityItem[] | null>(null);
  const [more, setMore] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [folderName, setFolderName] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    setItems(null);
    setError(null);
    activity(folder)
      .then((p) => {
        if (!live) return;
        setItems(p.items);
        setMore(p.more);
      })
      .catch((e) => live && setError(errorText(e)));
    if (folder) {
      api
        .request<{ name: string }>("GET", `/api/v1/files/${folder}`)
        .then((n) => live && setFolderName(n.name))
        .catch(() => undefined);
    } else setFolderName(null);
    return () => {
      live = false;
    };
  }, [folder]);

  async function loadMore() {
    if (!items?.length) return;
    setBusy(true);
    try {
      const p = await activity(folder, items[items.length - 1].at);
      setItems([...items, ...p.items]);
      setMore(p.more);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  const groups = useMemo(() => byDay(items ?? [], new Date(), (i) => i.at), [items]);

  return (
    <main className="wide recent-page">
      <PageTitle
        actions={
          folder && (
            <Link to="/activiteit" className="btn">
              {t("recent.activity.all")}
            </Link>
          )
        }
      >
        {folderName ? `${t("recent.activity.title")}: ${folderName}` : t("recent.activity.title")}
      </PageTitle>
      <p className="muted">
        {folder ? t("recent.activity.introFolder", { name: folderName ?? "…" }) : t("recent.activity.intro")}
      </p>
      {error && <EmptyState icon="warning" title={error} />}
      {!items && !error && <Spinner />}
      {items && items.length === 0 && <EmptyState icon="history" title={t("recent.activity.empty")} />}
      {groups.map((g) => (
        <section key={g.day} className="recent-day" aria-label={dayLabel(g.day, g.offset)}>
          <h2>{dayLabel(g.day, g.offset)}</h2>
          <ul>
            {g.hits.map((item) => (
              <li key={item.id} data-action={item.action}>
                <Icon name={item.kind === "dir" ? "folder" : "file"} />
                <span className="recent-text">
                  {item.open ? (
                    <Link to={`/map/${item.open}`} className="recent-name">
                      {item.name}
                    </Link>
                  ) : (
                    <span className="recent-name" title={t("recent.activity.gone")}>
                      {item.name}
                    </span>
                  )}
                  <span className="muted recent-path">
                    {whoText(item)} · {actionText(item)}
                  </span>
                </span>
                <span className="muted recent-meta">{fmt.time(item.at)}</span>
              </li>
            ))}
          </ul>
        </section>
      ))}
      {more && (
        <p>
          <Button busy={busy} onClick={() => void loadMore()}>
            {t("recent.more")}
          </Button>
        </p>
      )}
    </main>
  );
}

function dayLabel(day: string, offset: number): string {
  if (offset === 0) return t("recent.today");
  if (offset === 1) return t("recent.yesterday");
  return fmt.date(`${day}T12:00:00`, "long");
}
