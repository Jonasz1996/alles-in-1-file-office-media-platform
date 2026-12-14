// /recent (BACKLOG punt 13): je laatst gewijzigde en geüploade bestanden over alle mappen heen,
// per dag, nieuwste bovenaan. Een klik opent het bestand in de viewer, het pad gaat naar de map.
// De default export is de pagina van de route, in een eigen chunk.

import { type JSX, useEffect, useMemo, useState } from "react";
import type { SearchHit } from "../api";
import { errorText, fmt, t } from "../i18n";
import { Link } from "../links";
import type { RouteProps } from "../router";
import { parentHref, pathText, hitPath } from "../search/hits";
import { Thumb, usePreviews } from "../Thumb";
import { Button } from "../ui/Button";
import { EmptyState } from "../ui/EmptyState";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { useViewerParam, Viewer } from "../viewer";
import { byDay, PAGE, recent } from "./api";
import "./recent.css";

export default function RecentPage(_: RouteProps): JSX.Element {
  const [hits, setHits] = useState<SearchHit[] | null>(null);
  const [more, setMore] = useState(false);
  const [limit, setLimit] = useState(PAGE);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [viewing, setViewing] = useViewerParam();

  useEffect(() => {
    let live = true;
    setBusy(true);
    recent(limit)
      .then((page) => {
        if (!live) return;
        setHits(page.results);
        setMore(page.more);
        setError(null);
      })
      .catch((e) => live && setError(errorText(e)))
      .finally(() => live && setBusy(false));
    return () => {
      live = false;
    };
  }, [limit]);

  const files = useMemo(() => (hits ?? []).map((h) => h.node), [hits]);
  const previews = usePreviews(files);
  const groups = useMemo(() => byDay(hits ?? []), [hits]);
  const viewIndex = viewing ? files.findIndex((n) => n.id === viewing) : -1;

  return (
    <main className="wide recent-page">
      <PageTitle>{t("recent.title")}</PageTitle>
      <p className="muted">{t("recent.intro")}</p>
      {error && <EmptyState icon="warning" title={error} />}
      {!hits && !error && <Spinner />}
      {hits && hits.length === 0 && <EmptyState icon="history" title={t("recent.empty")} />}
      {groups.map((g) => (
        <section key={g.day} className="recent-day" aria-label={dayLabel(g.day, g.offset)}>
          <h2>{dayLabel(g.day, g.offset)}</h2>
          <ul>
            {g.hits.map((hit) => (
              <li key={hit.node.id}>
                <Thumb node={hit.node} preview={previews[hit.node.id]} />
                <span className="recent-text">
                  <button type="button" className="link recent-name" onClick={() => setViewing(hit.node.id)}>
                    {hit.node.name}
                  </button>
                  <Link to={parentHref(hit)} className="muted recent-path">
                    {pathText(hitPath(hit))}
                  </Link>
                </span>
                <span className="muted recent-meta">
                  {fmt.time(hit.node.modified_at)} · {fmt.bytes(hit.node.size ?? 0)}
                </span>
              </li>
            ))}
          </ul>
        </section>
      ))}
      {more && (
        <p>
          <Button busy={busy} onClick={() => setLimit((n) => Math.min(n + PAGE, 200))} disabled={limit >= 200}>
            {t("recent.more")}
          </Button>
        </p>
      )}
      {viewIndex >= 0 && (
        <Viewer items={files} index={viewIndex} onIndexChange={(i) => setViewing(files[i].id)} onClose={() => setViewing(null)} />
      )}
    </main>
  );
}

function dayLabel(day: string, offset: number): string {
  if (offset === 0) return t("recent.today");
  if (offset === 1) return t("recent.yesterday");
  return fmt.date(`${day}T12:00:00`, "long");
}
