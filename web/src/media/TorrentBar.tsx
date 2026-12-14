// De downloadbalk rechtsonder (alleen beheerders, als media aan staat): de torrents die nu
// downloaden of in de bibliotheek gezet worden. Is er niets bezig, dan is hij weg. Hij vraagt de
// lijst elke 5 s zolang er iets loopt, anders elke minuut (alleen als het tabblad zichtbaar is),
// en meteen na "torrents:changed" (TorrentsPage start of stopt iets).
// Met het kruisje gaat hij weg (bug 15, 6/12) tot er een nieuwe download bij komt; dat onthoudt
// de browser (localStorage), ook na herladen.
// Hooguit één aanvraag tegelijk, na TIMEOUT_MS afgebroken, en afgebroken als de balk weggaat (8/12:
// bij een trage server stapelden ze zich op, bij elke terugkeer naar het tabblad één meer, tot
// de browser geen verbinding meer vrij had en de hele app bleef laden).

import { type JSX, useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { fmt, t } from "../i18n";
import { usePlugins } from "../plugins";
import { Link } from "../links";
import { Icon } from "../ui/Icon";
import { useMediaStatus } from "./index";
import "./media.css";

const BASE = "/api/v1/arr/torrents/downloads";
const FAST_MS = 5000;
const SLOW_MS = 60000;
const TIMEOUT_MS = 20000;
export const CHANGED = "torrents:changed";
const HIDDEN_KEY = "torrent-bar-hidden";

/** De downloads die er waren toen de balk gesloten werd. */
function hiddenIds(): Set<string> {
  try {
    const raw = JSON.parse(localStorage.getItem(HIDDEN_KEY) ?? "[]");
    return new Set(Array.isArray(raw) ? raw.filter((x): x is string => typeof x === "string") : []);
  } catch {
    return new Set();
  }
}

/** Gesloten blijft hij zolang er geen download bij kwam die er toen nog niet was. */
export function stillHidden(hidden: ReadonlySet<string>, ids: readonly string[]): boolean {
  return hidden.size > 0 && ids.every((id) => hidden.has(id));
}

interface Active {
  id: string;
  release: string;
  state: string;
  progress: number;
  speed: number | null;
  target_id: string | null;
}

export default function TorrentBar(): JSX.Element | null {
  // Films en series downloaden is een plugin (docs/plugins.md): uit = geen balk
  const plugins = usePlugins();
  return useMediaStatus() && plugins?.has("mediabeheer") ? <Bar /> : null;
}

function Bar(): JSX.Element | null {
  const [items, setItems] = useState<Active[]>([]);
  const [open, setOpen] = useState(false);
  const [hidden, setHidden] = useState<Set<string>>(hiddenIds);

  const running = useRef<AbortController | null>(null);

  const load = useCallback(async () => {
    if (document.visibilityState === "hidden" || running.current) return;
    const controller = new AbortController();
    running.current = controller;
    const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
    try {
      const all = await api.request<Active[]>("GET", BASE, undefined, { signal: controller.signal });
      if (running.current === controller) setItems(all.filter((d) => d.state === "downloading" || d.state === "importing"));
    } catch {
      // Geen verbinding, te traag of geen rechten: de balk blijft zoals hij was
    } finally {
      clearTimeout(timer);
      if (running.current === controller) running.current = null;
    }
  }, []);

  // Weg (andere gebruiker, media uit): wat nog loopt afbreken
  useEffect(
    () => () => {
      const busy = running.current;
      running.current = null;
      busy?.abort();
    },
    [],
  );

  useEffect(() => {
    void load();
    const again = () => void load();
    window.addEventListener(CHANGED, again);
    document.addEventListener("visibilitychange", again);
    return () => {
      window.removeEventListener(CHANGED, again);
      document.removeEventListener("visibilitychange", again);
    };
  }, [load]);

  const busy = items.length > 0;
  useEffect(() => {
    const id = window.setInterval(() => void load(), busy ? FAST_MS : SLOW_MS);
    return () => window.clearInterval(id);
  }, [busy, load]);

  if (!busy || stillHidden(hidden, items.map((d) => d.id))) return null;
  function close() {
    const ids = new Set(items.map((d) => d.id));
    try {
      localStorage.setItem(HIDDEN_KEY, JSON.stringify([...ids]));
    } catch {
      // privévenster: alleen voor nu
    }
    setHidden(ids);
  }
  const pct = Math.round((items.reduce((s, d) => s + d.progress, 0) / items.length) * 100);
  return (
    <aside className="torrent-bar" aria-label={t("media.torrents.bar.label")}>
      <div className="torrent-bar-head">
        <button type="button" className="ghost torrent-bar-sum" aria-expanded={open} onClick={() => setOpen(!open)}>
          <span>{t("media.torrents.bar.summary", { n: items.length, pct })}</span>
          <Icon name={open ? "chevron-down" : "chevron-up"} size={16} />
        </button>
        <button type="button" className="ghost torrent-bar-close" aria-label={t("media.torrents.bar.close")} title={t("media.torrents.bar.close")} onClick={close}>
          <Icon name="close" size={16} />
        </button>
      </div>
      <progress max={100} value={pct} aria-hidden="true" />
      {open && (
        <>
          <ul className="torrent-bar-list">
            {items.map((d) => {
              const p = Math.round(d.progress * 100);
              return (
                <li key={d.id}>
                  {d.target_id ? (
                    <Link to={`/map/${d.target_id}`} className="torrent-bar-name" title={t("media.torrents.toFolder")}>
                      {d.release}
                    </Link>
                  ) : (
                    <span className="torrent-bar-name" title={d.release}>
                      {d.release}
                    </span>
                  )}
                  <span className="muted">
                    {d.state === "importing" ? t("media.torrents.state.importing") : `${p}%`}
                    {d.state === "downloading" && d.speed ? ` · ${fmt.bytes(d.speed)}/s` : ""}
                  </span>
                  <progress max={100} value={p} aria-label={t("media.torrents.progress", { pct: p })} />
                </li>
              );
            })}
          </ul>
          <Link to="/media/torrents">{t("media.torrents.bar.open")}</Link>
        </>
      )}
    </aside>
  );
}
