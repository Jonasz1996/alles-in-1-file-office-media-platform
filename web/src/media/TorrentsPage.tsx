// /media/torrents: zoeken over alle torrentsites van Prowlarr, een release kiezen, downloaden via
// qBittorrent, de voortgang zien en vanzelf importeren in een bibliotheek. Een beheerder zoekt
// vrij; een gezinslid doet een verzoek in eigen woorden, en een beheerder zoekt het dan op. De API
// staat in api/app/routers/torrents.py; de gebeurtenis torrents.request zegt het aan wie het vroeg.
import { type FormEvent, type JSX, useCallback, useEffect, useMemo, useState } from "react";
import { api, ApiError, errorFromBody } from "../api";
import { isGuest, useCurrentUser } from "../currentUser";
import { useServerEvents } from "../events";
import { errorText, fmt, t } from "../i18n";
import { usePlugins } from "../plugins";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { FolderPicker } from "../FolderPicker";
import { Link } from "../links";
import { EmptyState } from "../ui/EmptyState";
import { Field } from "../ui/Field";
import { PageTitle } from "../ui/PageTitle";
import { toast } from "../ui/toast";
import { listLibraries } from "./api";
import { MediaGate } from "./Gate";
import type { Library } from "./types";
import type { RouteProps } from "../router";
import "./media.css";

const BASE = "/api/v1/arr/torrents";
const POLL_MS = 5000;

type SearchKind = "all" | "movie" | "show" | "music" | "game" | "book" | "audiobook";
type AskKind = "movie" | "show" | "music" | "other";

interface Status {
  ready: boolean;
  admin: boolean;
  sites: { id: number; name: string }[];
}

interface Hit {
  n: number;
  title: string;
  indexer: string;
  size: number;
  seeders: number;
  leechers: number;
  published: string | null;
  categories: string[];
  quality: string | null;
  magnet: boolean;
}

interface Download {
  id: string;
  release: string;
  indexer: string;
  size: number;
  library: string | null;
  target_id: string | null;
  state: "downloading" | "importing" | "imported" | "failed" | "stopped";
  reason: string | null;
  progress: number;
  stage: string | null;
  speed: number | null;
  eta: number | null;
  seeds: number | null;
  request_id: string | null;
  request_text: string | null;
  created_at: string;
}

interface Ask {
  id: string;
  kind: AskKind;
  text: string;
  note: string | null;
  state: "pending" | "downloading" | "done" | "declined";
  reason: string | null;
  user_id: string;
  user_name: string;
  created_at: string;
}

type Stage = "wachten" | "metadata" | "downloaden" | "vastgelopen" | "klaar" | "gestopt" | "fout";
const STAGES: readonly string[] = ["wachten", "metadata", "downloaden", "vastgelopen", "klaar", "gestopt", "fout"];
const KIND_KEY = {
  all: "all",
  movie: "movie",
  show: "show",
  music: "music",
  game: "game",
  book: "book",
  audiobook: "audiobook",
  other: "misc",
} as const;

/** De waarde in het keuzeveld voor "een andere map in Bestanden". */
const FOLDER = "map";

const LIB_KIND: Record<SearchKind, string | null> = {
  all: null,
  movie: "movies",
  show: "shows",
  music: "music",
  game: "games",
  book: "books",
  audiobook: "books",
};

/** De zoekbronnen voor de intro: The Pirate Bay (en andere plugins) eerst, dan Prowlarr. */
function sources(status: Status | null): string {
  const sites = status?.sites ?? [];
  const names = sites.filter((s) => s.id < 0).map((s) => s.name);
  if (sites.some((s) => s.id > 0) || names.length === 0) names.push(t("media.torrents.prowlarrSites"));
  return names.length === 1 ? names[0] : `${names.slice(0, -1).join(", ")} ${t("media.torrents.and")} ${names[names.length - 1]}`;
}

function eta(s: number | null): string {
  if (s === null) return "";
  if (s < 60) return t("media.torrents.etaSoon");
  const h = Math.floor(s / 3600);
  const m = Math.round((s % 3600) / 60);
  return h ? t("media.torrents.etaHours", { h, m }) : t("media.torrents.etaMinutes", { m });
}

function DownloadRow({ d, admin, busy, onStop }: { d: Download; admin: boolean; busy: boolean; onStop: () => void }): JSX.Element {
  const pct = Math.round(d.progress * 100);
  const live = d.state === "downloading";
  return (
    <li data-state={d.state}>
      <strong>{d.release}</strong>
      <div className="muted">
        {t(`media.torrents.state.${d.state}`)}
        {live && d.stage && d.stage !== "downloaden" && STAGES.includes(d.stage)
          ? ` (${t(`media.torrents.stage.${d.stage as Stage}`)})`
          : ""}
        {d.library ? ` · ${t("media.torrents.into", { library: d.library })}` : ""}
        {` · ${fmt.bytes(d.size)}`}
        {live && d.speed ? ` · ${fmt.bytes(d.speed)}/s` : ""}
        {live && d.eta !== null ? ` · ${eta(d.eta)}` : ""}
        {live && d.seeds !== null ? ` · ${t("media.torrents.seedsNow", { n: d.seeds })}` : ""}
        {d.request_text ? ` · ${t("media.torrents.forRequest", { text: d.request_text })}` : ""}
        {d.reason && d.state !== "imported" ? ` · ${d.reason}` : ""}
      </div>
      {(live || d.state === "importing") && (
        <progress max={100} value={pct} aria-label={t("media.torrents.progress", { pct })}>
          {pct}%
        </progress>
      )}
      {(d.target_id || (admin && d.state !== "importing")) && (
        <div className="toolbar">
          {d.target_id && <Link to={`/map/${d.target_id}`}>{t("media.torrents.toFolder")}</Link>}
          {admin && d.state !== "importing" && (
            <Button variant={live ? "danger" : undefined} busy={busy} onClick={onStop}>
              {live ? t("media.torrents.stop") : t("media.torrents.forget")}
            </Button>
          )}
        </div>
      )}
    </li>
  );
}

function Torrents(): JSX.Element {
  const me = useCurrentUser();
  const plugins = usePlugins();
  const [status, setStatus] = useState<Status | null>(null);
  const [libs, setLibs] = useState<Library[]>([]);
  const [downloads, setDownloads] = useState<Download[]>([]);
  const [asks, setAsks] = useState<Ask[]>([]);
  // Zoeken (beheerder)
  const [query, setQuery] = useState("");
  const [kind, setKind] = useState<SearchKind>("all");
  const [site, setSite] = useState<string>("");
  const [found, setFound] = useState<{ token: string; results: Hit[] } | null>(null);
  // Zoeken, of zelf een torrent geven (magnet-/torrent-adres of .torrent-bestand)
  const [mode, setMode] = useState<"search" | "manual">("search");
  const [manualUrl, setManualUrl] = useState("");
  const [manualFile, setManualFile] = useState<File | null>(null);
  const [fileKey, setFileKey] = useState(0);
  // Het token van de release in de dialoog (van de zoekopdracht of van "Zelf toevoegen")
  const [pickToken, setPickToken] = useState<string | null>(null);
  const [target, setTarget] = useState<string>("");
  // De release waarvoor de dialoog "Waar wil je dit downloaden?" open staat
  const [picking, setPicking] = useState<Hit | null>(null);
  // Of een gewone map in Bestanden (target === FOLDER), gekozen met de mapkiezer
  const [folder, setFolder] = useState<{ id: string; name: string } | null>(null);
  const [choosing, setChoosing] = useState(false);
  const [pickError, setPickError] = useState<string | null>(null);
  const [forAsk, setForAsk] = useState<Ask | null>(null);
  // Verzoek doen (iedereen behalve gasten)
  const [askKind, setAskKind] = useState<AskKind>("movie");
  const [askText, setAskText] = useState("");
  const [askNote, setAskNote] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const admin = status?.admin === true;

  const reload = useCallback(async () => {
    const [d, a] = await Promise.all([
      api.request<Download[]>("GET", `${BASE}/downloads`),
      api.request<Ask[]>("GET", `${BASE}/verzoeken`),
    ]);
    setDownloads(d);
    setAsks(a);
  }, []);

  useEffect(() => {
    Promise.all([api.request<Status>("GET", BASE), listLibraries()])
      .then(([s, l]) => {
        setStatus(s);
        setLibs(l);
        return reload();
      })
      .catch((e) => setError(errorText(e)));
  }, [reload]);

  // De voortgang: zolang er iets loopt elke 5 s opnieuw
  const running = downloads.some((d) => d.state === "downloading" || d.state === "importing");
  useEffect(() => {
    if (!running) return;
    const id = window.setInterval(() => void reload().catch(() => {}), POLL_MS);
    return () => window.clearInterval(id);
  }, [running, reload]);

  useServerEvents((e) => {
    if (e.type !== "torrents.request") return;
    const text = String(e.data.text ?? "");
    const state = String(e.data.state ?? "");
    if (state === "new" || state === "downloading" || state === "done" || state === "declined") {
      toast(t(`media.torrents.told.${state}`, { text }), { kind: "ok" });
    }
    void reload().catch(() => {});
  });

  // De bibliotheek die bij de soort past, als er nog geen gekozen is
  const fitting = useMemo(() => {
    const want = LIB_KIND[kind];
    return want ? libs.filter((l) => l.kind === want) : libs;
  }, [libs, kind]);
  useEffect(() => {
    if (target !== FOLDER && !fitting.some((l) => l.id === target)) setTarget(fitting[0]?.id ?? libs[0]?.id ?? "");
  }, [fitting, libs, target]);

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

  async function lookup(q: string, k: SearchKind): Promise<void> {
    const params = new URLSearchParams({ q: q.trim(), kind: k });
    if (site) params.append("site", site);
    setFound(await api.request<{ token: string; results: Hit[] }>("GET", `${BASE}/zoek?${params}`));
  }

  function search(e?: FormEvent, q = query, k = kind) {
    e?.preventDefault();
    if (q.trim().length < 2) return;
    void run("search", async () => {
      await lookup(q, k);
      return null;
    });
  }

  function addManual(e: FormEvent) {
    e.preventDefault();
    if (!manualFile && manualUrl.trim().length === 0) return;
    void run("manual", async () => {
      const form = new FormData();
      if (manualFile) form.append("file", manualFile);
      else form.append("url", manualUrl.trim());
      const res = await api.rawRequest(`${BASE}/handmatig`, { method: "POST", body: form });
      const body = (await res.json()) as { token: string; results: Hit[] };
      if (!res.ok) throw errorFromBody(res.status, body);
      setPickError(null);
      setPickToken(body.token);
      setPicking(body.results[0]);
      return null;
    });
  }

  function take(h: Hit) {
    if (!pickToken || !target || (target === FOLDER && !folder)) return;
    const fromSearch = found?.token === pickToken;
    setPickError(null);
    void run(`take-${h.n}`, async () => {
      try {
        await api.request<Download>("POST", `${BASE}/downloads`, {
          token: pickToken,
          n: h.n,
          ...(target === FOLDER ? { folder_id: folder?.id } : { library_id: target }),
          request_id: forAsk?.id ?? null,
        });
      } catch (e) {
        // Te lang gewacht of de server herstart: meteen opnieuw zoeken, dan kies je opnieuw
        if (!(e instanceof ApiError && e.code === "arr_torrent_expired") || !fromSearch || query.trim().length < 2) {
          // In de dialoog tonen: onderaan de pagina (onder 100 resultaten) zie je het niet
          setPickError(errorText(e));
          return null;
        }
        setPicking(null);
        await lookup(query, kind);
        return t("media.torrents.searchedAgain");
      }
      setPicking(null);
      setForAsk(null);
      if (!fromSearch) {
        setManualUrl("");
        setManualFile(null);
        setFileKey((k) => k + 1);
      }
      window.dispatchEvent(new Event("torrents:changed"));
      await reload();
      return t("media.torrents.started", { title: h.title });
    });
  }

  function stop(d: Download) {
    void run(`stop-${d.id}`, async () => {
      await api.request<void>("DELETE", `${BASE}/downloads/${encodeURIComponent(d.id)}`);
      window.dispatchEvent(new Event("torrents:changed"));
      await reload();
      return null;
    });
  }

  function ask(e: FormEvent) {
    e.preventDefault();
    if (askText.trim().length < 2) return;
    void run("ask", async () => {
      await api.request<Ask>("POST", `${BASE}/verzoeken`, {
        kind: askKind,
        text: askText.trim(),
        note: askNote.trim() || null,
      });
      setAskText("");
      setAskNote("");
      await reload();
      return t("media.torrents.asked");
    });
  }

  function handle(a: Ask) {
    const k: SearchKind = a.kind === "other" ? "all" : a.kind;
    setForAsk(a);
    setMode("search");
    setQuery(a.text);
    setKind(k);
    search(undefined, a.text, k);
  }

  function decline(a: Ask) {
    void run(`decline-${a.id}`, async () => {
      await api.request<Ask>("POST", `${BASE}/verzoeken/${encodeURIComponent(a.id)}/decline`, {});
      await reload();
      return null;
    });
  }

  function withdraw(a: Ask) {
    void run(`withdraw-${a.id}`, async () => {
      await api.request<void>("DELETE", `${BASE}/verzoeken/${encodeURIComponent(a.id)}`);
      await reload();
      return null;
    });
  }

  if (isGuest(me)) {
    return (
      <main className="wide media-page">
        <PageTitle>{t("media.torrents.title")}</PageTitle>
        <p>{t("media.torrents.guest")}</p>
      </main>
    );
  }

  const mine = asks.filter((a) => a.user_id === me?.id);
  const open = asks.filter((a) => a.user_id !== me?.id && (a.state === "pending" || a.state === "downloading"));

  return (
    <main className="wide media-page" data-arr="torrents">
      <PageTitle>{t("media.torrents.title")}</PageTitle>
      <p className="muted">{admin ? t("media.torrents.introAdmin", { sources: sources(status) }) : t("media.torrents.intro")}</p>
      {status && !status.ready && <p role="status">{admin ? t("media.torrents.notReadyAdmin") : t("media.torrents.notReady")}</p>}

      {admin && status?.ready && (
        <section aria-labelledby="torrents-search">
          <h2 id="torrents-search">{t("media.torrents.search")}</h2>
          {forAsk && (
            <p role="status">
              {t("media.torrents.searchingFor", { name: forAsk.user_name, text: forAsk.text })}{" "}
              <Button onClick={() => setForAsk(null)}>{t("media.torrents.notForRequest")}</Button>
            </p>
          )}
          <div className="toolbar" role="radiogroup" aria-label={t("media.torrents.how")}>
            {(["search", "manual"] as const).map((m) => (
              <label key={m}>
                <input type="radio" name="torrent-mode" checked={mode === m} onChange={() => setMode(m)} /> {t(`media.torrents.mode.${m}`)}
              </label>
            ))}
          </div>
          <form className="stack" onSubmit={mode === "search" ? search : addManual}>
            <div className="toolbar" role="radiogroup" aria-label={t("media.torrents.kind")}>
              {(
                [
                  "all",
                  "movie",
                  "show",
                  "music",
                  ...(plugins?.has("games") ? (["game"] as const) : []),
                  ...(plugins?.has("boeken") ? (["book", "audiobook"] as const) : []),
                ] as const
              ).map((k) => (
                <label key={k}>
                  <input type="radio" name="torrent-kind" checked={kind === k} onChange={() => setKind(k)} />{" "}
                  {t(`media.torrents.kinds.${KIND_KEY[k]}`)}
                </label>
              ))}
            </div>
            {mode === "manual" ? (
              <>
                <Field label={t("media.torrents.manualUrl")} hint={t("media.torrents.manualUrlHint")}>
                  {(c) => (
                    <input
                      {...c}
                      type="text"
                      name="torrent-url"
                      value={manualUrl}
                      maxLength={4000}
                      disabled={manualFile !== null}
                      onChange={(e) => setManualUrl(e.target.value)}
                    />
                  )}
                </Field>
                <Field label={t("media.torrents.manualFile")} hint={t("media.torrents.manualFileHint")}>
                  {(c) => (
                    <input
                      {...c}
                      key={fileKey}
                      type="file"
                      name="torrent-file"
                      accept=".torrent,application/x-bittorrent"
                      onChange={(e) => setManualFile(e.target.files?.[0] ?? null)}
                    />
                  )}
                </Field>
                <div className="toolbar">
                  <Button type="submit" variant="primary" busy={busy === "manual"} disabled={!manualFile && manualUrl.trim().length === 0}>
                    {t("media.torrents.manualButton")}
                  </Button>
                </div>
              </>
            ) : (
              <>
              <Field label={t("media.torrents.query")}>
                {(c) => (
                  <input {...c} type="search" name="torrent-q" value={query} maxLength={200} onChange={(e) => setQuery(e.target.value)} />
                )}
              </Field>
              {status.sites.length > 1 && (
                <Field label={t("media.torrents.site")}>
                  {(c) => (
                    <select {...c} name="torrent-site" value={site} onChange={(e) => setSite(e.target.value)}>
                      <option value="">{t("media.torrents.allSites", { n: status.sites.length })}</option>
                      {status.sites.map((s) => (
                        <option key={s.id} value={String(s.id)}>
                          {s.name}
                        </option>
                      ))}
                    </select>
                  )}
                </Field>
              )}
              <div className="toolbar">
                <Button type="submit" variant="primary" busy={busy === "search"} disabled={query.trim().length < 2}>
                  {t("media.torrents.searchButton")}
                </Button>
              </div>
              </>
            )}
          </form>

          {mode === "search" &&
            found !== null &&
            (found.results.length === 0 ? (
              <p className="muted">{t("media.torrents.nothing")}</p>
            ) : (
              <>
                <p className="muted">{t("media.torrents.found", { n: found.results.length })}</p>
                <div className="torrent-scroll">
                  <table className="torrent-table" data-arr="torrent-results">
                    <thead>
                      <tr>
                        <th scope="col">{t("media.torrents.col.title")}</th>
                        <th scope="col">{t("media.torrents.col.size")}</th>
                        <th scope="col">{t("media.torrents.col.seeders")}</th>
                        <th scope="col">{t("media.torrents.col.site")}</th>
                        <th scope="col">{t("media.torrents.col.date")}</th>
                        <th scope="col">
                          <span className="sr-only">{t("media.torrents.download")}</span>
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {found.results.map((h) => (
                        <tr key={h.n}>
                          <td>
                            {h.title}
                            {(h.quality || h.categories.length > 0) && (
                              <div className="muted">{[h.quality, ...h.categories].filter(Boolean).join(" · ")}</div>
                            )}
                          </td>
                          <td>{fmt.bytes(h.size)}</td>
                          <td>
                            {h.seeders} / {h.leechers}
                          </td>
                          <td>{h.indexer}</td>
                          <td>{h.published ? fmt.date(h.published) : ""}</td>
                          <td>
                            <Button
                              onClick={() => {
                                setPickError(null);
                                setPickToken(found.token);
                                setPicking(h);
                              }}
                            >
                              {t("media.torrents.download")}
                            </Button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            ))}
        </section>
      )}

      {picking && (
        <Dialog
          title={t("media.torrents.where")}
          onClose={() => setPicking(null)}
          actions={
            <>
              <Button onClick={() => setPicking(null)}>{t("common.cancel")}</Button>
              <Button variant="primary" busy={busy === `take-${picking.n}`} disabled={!target || (target === FOLDER && !folder)} onClick={() => take(picking)}>
                {t("media.torrents.download")}
              </Button>
            </>
          }
        >
          <div className="stack">
            <p>
              <strong>{picking.title}</strong>
              {picking.size > 0 ? ` · ${fmt.bytes(picking.size)}` : ""}
            </p>
            <Field label={t("media.torrents.target")} hint={target === FOLDER ? t("media.torrents.folderHelp") : t("media.torrents.targetHelp")}>
              {(c) => (
                <select
                  {...c}
                  name="torrent-target"
                  data-autofocus
                  value={target}
                  onChange={(e) => {
                    setTarget(e.target.value);
                    if (e.target.value === FOLDER && !folder) setChoosing(true);
                  }}
                >
                  {[...fitting, ...libs.filter((l) => !fitting.includes(l))].map((l) => (
                    <option key={l.id} value={l.id}>
                      {l.name} ({t(`media.kinds.${l.kind}`)})
                    </option>
                  ))}
                  <option value={FOLDER}>{t("media.torrents.otherFolder")}</option>
                </select>
              )}
            </Field>
            {target === FOLDER && (
              <p>
                {folder ? t("media.torrents.inFolder", { name: folder.name }) : t("media.torrents.noFolder")}{" "}
                <Button onClick={() => setChoosing(true)}>{t("media.torrents.chooseFolder")}</Button>
              </p>
            )}
            {pickError && <p role="alert">{pickError}</p>}
          </div>
        </Dialog>
      )}

      {choosing && (
        <FolderPicker
          title={t("media.torrents.where")}
          action={t("media.torrents.chooseHere")}
          startId={folder?.id ?? null}
          check={(f) => (f.owner && me && f.owner.id !== me.id ? t("media.torrents.notYours") : null)}
          onPick={(id, f) => {
            setFolder({ id, name: f.name });
            setTarget(FOLDER);
            setChoosing(false);
          }}
          onClose={() => setChoosing(false)}
        />
      )}

      {admin && (
        <section aria-labelledby="torrents-open">
          <h2 id="torrents-open">{t("media.torrents.openRequests", { n: open.length })}</h2>
          {open.length === 0 ? (
            <p className="muted">{t("media.torrents.noOpen")}</p>
          ) : (
            <ul className="stack" data-arr="torrent-open">
              {open.map((a) => (
                <li key={a.id} data-state={a.state}>
                  <strong>{a.text}</strong> · {t(`media.torrents.kinds.${KIND_KEY[a.kind]}`)} ·{" "}
                  {t("media.torrents.by", { name: a.user_name, date: fmt.date(a.created_at) })}
                  {a.state === "downloading" && ` · ${t("media.torrents.askState.downloading")}`}
                  {a.note && <p className="muted">“{a.note}”</p>}
                  {a.state === "pending" && (
                    <div className="toolbar">
                      <Button variant="primary" disabled={!status?.ready} onClick={() => handle(a)}>
                        {t("media.torrents.handle")}
                      </Button>
                      <Button busy={busy === `decline-${a.id}`} onClick={() => decline(a)}>
                        {t("media.torrents.decline")}
                      </Button>
                    </div>
                  )}
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      {!admin && (
        <section aria-labelledby="torrents-ask">
          <h2 id="torrents-ask">{t("media.torrents.askTitle")}</h2>
          <form className="stack" onSubmit={ask}>
            <div className="toolbar" role="radiogroup" aria-label={t("media.torrents.kind")}>
              {(["movie", "show", "music", "other"] as const).map((k) => (
                <label key={k}>
                  <input type="radio" name="ask-kind" checked={askKind === k} onChange={() => setAskKind(k)} />{" "}
                  {t(`media.torrents.kinds.${KIND_KEY[k]}`)}
                </label>
              ))}
            </div>
            <Field label={t("media.torrents.askText")} hint={t("media.torrents.askHint")}>
              {(c) => <input {...c} name="ask-text" maxLength={300} value={askText} onChange={(e) => setAskText(e.target.value)} />}
            </Field>
            <Field label={t("media.torrents.note")}>
              {(c) => <input {...c} name="ask-note" maxLength={500} value={askNote} onChange={(e) => setAskNote(e.target.value)} />}
            </Field>
            <div className="toolbar">
              <Button type="submit" variant="primary" busy={busy === "ask"} disabled={askText.trim().length < 2}>
                {t("media.torrents.askButton")}
              </Button>
            </div>
          </form>
        </section>
      )}

      <section aria-labelledby="torrents-downloads">
        <h2 id="torrents-downloads">{t("media.torrents.downloads")}</h2>
        {downloads.length === 0 ? (
          <p className="muted">{t("media.torrents.noDownloads")}</p>
        ) : (
          <ul className="stack" data-arr="torrent-downloads">
            {downloads.map((d) => (
              <DownloadRow key={d.id} d={d} admin={admin} busy={busy === `stop-${d.id}`} onStop={() => stop(d)} />
            ))}
          </ul>
        )}
      </section>

      {mine.length > 0 || !admin ? (
        <section aria-labelledby="torrents-mine">
          <h2 id="torrents-mine">{t("media.torrents.mine")}</h2>
          {mine.length === 0 ? (
            <EmptyState icon="video" title={t("media.torrents.noneMine")} />
          ) : (
            <ul className="stack" data-arr="torrent-mine">
              {mine.map((a) => (
                <li key={a.id} data-state={a.state}>
                  <strong>{a.text}</strong> · {t(`media.torrents.askState.${a.state}`)}
                  {a.state === "declined" && a.reason ? ` · ${a.reason}` : ""}
                  {a.state === "pending" && (
                    <>
                      {" "}
                      <Button busy={busy === `withdraw-${a.id}`} onClick={() => withdraw(a)}>
                        {t("media.torrents.withdraw")}
                      </Button>
                    </>
                  )}
                </li>
              ))}
            </ul>
          )}
        </section>
      ) : null}
      {error && <p role="alert">{error}</p>}
    </main>
  );
}

export default function TorrentsPage({ params }: RouteProps): JSX.Element {
  // Films en series downloaden is een plugin (standaard aan): uit = een uitleg
  const plugins = usePlugins();
  if (plugins !== null && !plugins.has("mediabeheer")) {
    return (
      <main className="wide">
        <PageTitle>{t("media.torrents.title")}</PageTitle>
        <EmptyState icon="warning" title={t("media.downloadsOff")} />
      </main>
    );
  }
  return <MediaGate params={params}>{() => <Torrents />}</MediaGate>;
}
