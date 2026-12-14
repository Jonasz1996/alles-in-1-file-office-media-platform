// De laatste afspeelregels op /beheer → Media (backlog 19): bij elke play de regel `afspelen …`
// (clientprofiel en beslissing) en wat de speler zelf meldt (`afspeelmelding …`, terugval of
// mislukt). Zo ziet de beheerder waarom een toestel niet speelt zonder `docker logs`. De API:
// GET /api/v1/admin/media/afspeellog (per app-proces, weg na een herstart).
import { type JSX, useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { errorText, fmt, t } from "../i18n";

interface PlayLogLine {
  at: string;
  line: string;
}

export default function PlayLogBlock(): JSX.Element {
  const [lines, setLines] = useState<PlayLogLine[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [only, setOnly] = useState(false);

  const load = useCallback(() => {
    api.request<PlayLogLine[]>("GET", "/api/v1/admin/media/afspeellog").then(
      (l) => (setLines(l), setError(null)),
      (e) => setError(errorText(e)),
    );
  }, []);
  useEffect(load, [load]);

  const shown = (lines ?? []).filter((l) => !only || l.line.startsWith("afspeelmelding"));

  return (
    <section aria-labelledby="admin-media-playlog">
      <div className="admin-head">
        <h3 id="admin-media-playlog">{t("admin.media.playlog.title")}</h3>
        <label>
          <input type="checkbox" checked={only} onChange={(e) => setOnly(e.target.checked)} />{" "}
          {t("admin.media.playlog.only")}
        </label>
        <button type="button" className="btn" onClick={load}>
          {t("admin.media.playlog.refresh")}
        </button>
      </div>
      <p className="muted">{t("admin.media.playlog.hint")}</p>
      {error && <p role="alert">{error}</p>}
      {lines && shown.length === 0 && <p className="muted">{t("admin.media.playlog.none")}</p>}
      {shown.length > 0 && (
        <ol className="admin-playlog" data-playlog>
          {shown.map((l, i) => (
            <li key={`${l.at}-${i}`} data-kind={l.line.startsWith("afspeelmelding") ? "report" : "play"}>
              <time dateTime={l.at}>{fmt.dateTime(new Date(l.at))}</time>
              <code>{l.line}</code>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
