// /favorieten (BACKLOG punt 25): eigen mappen en bestanden met een ster, mappen eerst. Een map
// opent in Bestanden, een bestand in de viewer; het pad gaat naar de map erboven. De ster
// weghalen kan hier meteen. De default export is de pagina van de route, in een eigen chunk.

import { type JSX, useEffect, useMemo, useState } from "react";
import { api, type SearchHit } from "../api";
import { setFavorite } from "../favorites/store";
import { errorText, t } from "../i18n";
import { Link } from "../links";
import type { RouteProps } from "../router";
import { folderHref, hitPath, parentHref, pathText } from "../search/hits";
import { Thumb, usePreviews } from "../Thumb";
import { IconButton } from "../ui/Button";
import { EmptyState } from "../ui/EmptyState";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import { useViewerParam, Viewer } from "../viewer";
import "./recent.css";

interface Page {
  results: SearchHit[];
  more: boolean;
}

export default function FavoritesPage(_: RouteProps): JSX.Element {
  const [page, setPage] = useState<Page | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [viewing, setViewing] = useViewerParam();

  useEffect(() => {
    let live = true;
    api
      .request<Page>("GET", "/api/v1/favorites")
      .then((p) => live && setPage(p))
      .catch((e) => live && setError(errorText(e)));
    return () => {
      live = false;
    };
  }, []);

  const hits = page?.results ?? [];
  const files = useMemo(() => hits.filter((h) => h.node.kind === "file").map((h) => h.node), [hits]);
  const previews = usePreviews(files);
  const viewIndex = viewing ? files.findIndex((n) => n.id === viewing) : -1;

  async function unstar(hit: SearchHit) {
    try {
      await setFavorite(hit.node.id, false);
      setPage((p) => p && { ...p, results: p.results.filter((h) => h.node.id !== hit.node.id) });
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  return (
    <main className="wide recent-page">
      <PageTitle>{t("recent.favorites.title")}</PageTitle>
      <p className="muted">{t("recent.favorites.intro")}</p>
      {error && <EmptyState icon="warning" title={error} />}
      {!page && !error && <Spinner />}
      {page && hits.length === 0 && <EmptyState icon="star" title={t("recent.favorites.empty")} />}
      {hits.length > 0 && (
        <section className="recent-day" aria-label={t("recent.favorites.title")}>
          <ul>
            {hits.map((hit) => (
              <li key={hit.node.id}>
                <Thumb node={hit.node} preview={previews[hit.node.id]} />
                <span className="recent-text">
                  {hit.node.kind === "dir" ? (
                    <Link to={folderHref(hit)} className="recent-name">
                      {hit.node.name}
                    </Link>
                  ) : (
                    <button type="button" className="link recent-name" onClick={() => setViewing(hit.node.id)}>
                      {hit.node.name}
                    </button>
                  )}
                  <Link to={parentHref(hit)} className="muted recent-path">
                    {pathText(hitPath(hit))}
                  </Link>
                </span>
                <IconButton
                  icon="star"
                  label={t("recent.favorites.remove", { name: hit.node.name })}
                  onClick={() => void unstar(hit)}
                />
              </li>
            ))}
          </ul>
        </section>
      )}
      {page?.more && <p className="muted">{t("recent.favorites.tooMany")}</p>}
      {viewIndex >= 0 && (
        <Viewer items={files} index={viewIndex} onIndexChange={(i) => setViewing(files[i].id)} onClose={() => setViewing(null)} />
      )}
    </main>
  );
}
