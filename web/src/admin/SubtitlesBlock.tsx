// Ondertitels in de doeltaal op /beheer → Media (bugfixronde 1 van 8/12, punt 3: "bijna geen
// Nederlandse ondertitels, tegenover Plex"). Hoeveel films en afleveringen er een hebben, welke
// bronnen zoeken (OpenSubtitles en de plugin Extra ondertitelbronnen) en hoe ze ervoor staan
// (gepauzeerd tot de daggrens terug is), de nieuwste video's zonder, en een knop om nu een ronde
// te doen (zoeken, dan vertalen of Whisper). API: GET/POST /api/v1/admin/arr/subtitles
// (api/app/routers/admin_arr.py, api/app/arr/subfill.py).
import { type JSX, useCallback, useState } from "react";
import { api } from "../api";
import { errorText, fmt, locale, type MessageKey, t } from "../i18n";
import { languageName } from "../player/tracks";
import { Button } from "../ui/Button";
import { toast } from "../ui/toast";
import { usePolling } from "./usePolling";

export interface SubSource {
  name: string;
  paused_until: string | null;
  error: string | null;
  found_today: number;
  remaining: number | null;
}

export interface SubMissing {
  node_id: string;
  label: string;
  kind: string;
  search: "none" | "found" | null;
  tries: number;
  whisper: string | null;
}

export interface SubtitlesView {
  target: string;
  languages: string[];
  sources: SubSource[];
  total: number;
  with_lang: number;
  native: number;
  missing: number;
  whisper_queued: number;
  sample: SubMissing[];
  counted_at: string;
  whisper: boolean;
  auto: boolean;
  translate: boolean;
}

const BASE = "/api/v1/admin/arr/subtitles";
const SOURCES = ["opensubtitles", "podnapisi", "gestdown", "subdl"];
const WHISPER_STATES = ["queued", "running", "done", "failed", "cancelled"];

export function sourceName(name: string): string {
  return SOURCES.includes(name) ? t(`admin.media.subtitles.sources.${name}` as MessageKey) : name;
}

/** De regel van een bron: "vandaag 3 gevonden · nog 17 downloads" of gepauzeerd tot. */
export function sourceText(s: SubSource): string {
  const parts = [t("admin.media.subtitles.foundToday", { n: s.found_today })];
  if (s.remaining !== null) parts.push(t("admin.media.subtitles.remaining", { n: s.remaining }));
  if (s.paused_until) parts.push(t("admin.media.subtitles.paused", { when: fmt.dateTime(s.paused_until) }));
  else if (s.error) parts.push(s.error);
  return parts.join(" · ");
}

/** Hoe het ervoor staat met een video zonder ondertitel in de doeltaal. */
export function missingText(m: SubMissing): string {
  if (m.whisper && WHISPER_STATES.includes(m.whisper)) {
    return t(`admin.media.subtitles.whisper.${m.whisper}` as MessageKey);
  }
  if (m.search === "none") return t("admin.media.subtitles.searched", { n: m.tries });
  return t("admin.media.subtitles.notYet");
}

export function percent(part: number, total: number): number {
  return total > 0 ? Math.floor((part / total) * 100) : 0;
}

export default function SubtitlesBlock(): JSX.Element {
  const load = useCallback(
    (signal: AbortSignal) => api.request<SubtitlesView>("GET", BASE, undefined, { signal }),
    [],
  );
  const polled = usePolling(load, 60000, { timeoutMs: 30000 });
  const view = polled.data;
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function run(key: string, fn: () => Promise<string | null>): Promise<void> {
    setBusy(key);
    try {
      const message = await fn();
      setError(null);
      if (message) toast(message, { kind: "ok" });
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  }

  // "Nederlands" / "Dutch": de naam van de taal in de taal van de app
  const lang = view ? (languageName(view.target, locale()) ?? view.target) : "";
  const needed = view ? view.total - view.native : 0;
  return (
    <section aria-labelledby="admin-media-subtitles" data-media="subtitles">
      <div className="admin-head">
        <h3 id="admin-media-subtitles">{t("admin.media.subtitles.title", { lang })}</h3>
        {view && (
          <div className="toolbar">
            <Button
              busy={busy === "search"}
              disabled={busy !== null && busy !== "search"}
              data-subtitles="search"
              onClick={() =>
                void run("search", async () => {
                  const r = await api.request<{ started: boolean }>("POST", `${BASE}/search`);
                  return r.started ? t("admin.media.subtitles.started") : t("admin.media.subtitles.running");
                })
              }
            >
              {t("admin.media.subtitles.searchNow")}
            </Button>
            <Button
              busy={busy === "count"}
              disabled={busy !== null && busy !== "count"}
              onClick={() =>
                void run("count", async () => {
                  await api.request<SubtitlesView>("GET", `${BASE}?fresh=true`);
                  await polled.reload();
                  return null;
                })
              }
            >
              {t("admin.media.subtitles.recount")}
            </Button>
          </div>
        )}
      </div>
      <p className="muted">{t("admin.media.subtitles.intro")}</p>
      {polled.error !== null && !view && <p role="alert">{errorText(polled.error)}</p>}
      {error && <p role="alert">{error}</p>}
      {view && (
        <>
          <p data-subtitles="coverage">
            <strong>
              {t("admin.media.subtitles.coverage", {
                n: view.with_lang,
                total: needed,
                pct: percent(view.with_lang, needed),
                lang,
              })}
            </strong>
            {view.native > 0 && <> {t("admin.media.subtitles.native", { n: view.native, lang })}</>}
            {view.whisper_queued > 0 && <> {t("admin.media.subtitles.queued", { n: view.whisper_queued })}</>}
          </p>
          {view.sources.length === 0 ? (
            <p role="status" className="badge degraded" data-subtitles="no-sources">
              {t("admin.media.subtitles.noSources")}
            </p>
          ) : (
            <ul className="stack" data-subtitles="sources">
              {view.sources.map((s) => (
                <li key={s.name} data-source={s.name} data-paused={s.paused_until ? "true" : "false"}>
                  <strong>{sourceName(s.name)}</strong>: {sourceText(s)}
                </li>
              ))}
            </ul>
          )}
          <p className="muted" data-subtitles="fill">
            {!view.whisper
              ? t("admin.media.subtitles.fillOff")
              : !view.auto
                ? t("admin.media.subtitles.fillManual")
                : view.translate
                  ? t("admin.media.subtitles.fillBoth", { lang })
                  : t("admin.media.subtitles.fillWhisper", { lang })}
          </p>
          {view.sample.length > 0 && (
            <div className="table-wrap">
              <table data-subtitles="missing">
                <caption className="muted">
                  {t("admin.media.subtitles.missingTitle", { n: view.missing, lang })}
                </caption>
                <thead>
                  <tr>
                    <th>{t("admin.media.subtitles.video")}</th>
                    <th>{t("admin.media.subtitles.state")}</th>
                  </tr>
                </thead>
                <tbody>
                  {view.sample.map((m) => (
                    <tr key={m.node_id}>
                      <td className="wrap">{m.label}</td>
                      <td>{missingText(m)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <p className="muted">{t("admin.media.subtitles.counted", { when: fmt.dateTime(view.counted_at) })}</p>
        </>
      )}
    </section>
  );
}
