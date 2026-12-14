// Muziek → YouTube → Artiesten (Jonas 7-12, 8-12): een kanaal openen zoals op YouTube (de
// kanaalnaam in de zoekresultaten aanklikken, een artiest zoeken of een link plakken), zijn albums
// en afspeellijsten zien en een hele lijst met één knop downloaden, of meerdere tegelijk. Een
// geplakte link naar een afspeellijst toont alleen die lijst. De server maakt
// <map>/<artiest>/<lijst>/ en zet per lijst een taak klaar die elke video als mp3 (of mp4) in die
// submap bewaart.
import { type FormEvent, type JSX, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { errorText, t } from "../i18n";
import { Button } from "../ui/Button";
import { Icon } from "../ui/Icon";
import { toast } from "../ui/toast";

const BASE = "/api/v1/youtube";
const KINDS = ["album", "playlist"] as const;

/** Waarmee de pagina opent: een kanaal uit de zoekresultaten, een zoekterm (een naam, @naam of
 * link naar een kanaal) of een link naar een afspeellijst. */
export type Start = { channel: { id: string; title: string } } | { query: string } | { list: string };

interface Artist {
  id: string;
  title: string;
  handle: string | null;
}

interface List {
  id: string;
  title: string;
  kind: (typeof KINDS)[number];
  count: number | null;
  thumb?: string | null;
}

/** GET /lijst?u=…: één afspeellijst uit een geplakte link. */
interface Pasted {
  id: string;
  title: string;
  channel: string;
  channel_id: string | null;
  thumb: string | null;
  count: number;
}

export function YouTubeArtists({
  target,
  sponsor,
  start = null,
  onBack,
}: {
  target: { id: string; name: string } | null;
  sponsor: boolean;
  start?: Start | null;
  /** Terug naar waar de kanaalnaam aangeklikt is (de zoekresultaten of de abonnementen) */
  onBack?: () => void;
}): JSX.Element {
  const [query, setQuery] = useState(start && "query" in start ? start.query : "");
  const [found, setFound] = useState<Artist[] | null>(null);
  const [artist, setArtist] = useState<Artist | null>(null);
  const [lists, setLists] = useState<List[] | null>(null);
  // De lijst komt van een geplakte link (één lijst), niet van de pagina van het kanaal
  const [pasted, setPasted] = useState(false);
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const [sent, setSent] = useState<Set<string>>(new Set());
  const [kind, setKind] = useState<"mp3" | "mp4">("mp3");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  // Alleen het antwoord op de laatste vraag telt (eerst kanaal A, dan snel B: A komt niet in B)
  const asked = useRef(0);
  const started = useRef(false);

  async function run(label: string, work: () => Promise<void>) {
    setBusy(label);
    setError(null);
    try {
      await work();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  }

  function find(q: string, auto: boolean) {
    // Een link naar een afspeellijst: die ene lijst (de server kijkt de link na)
    if (/[?&]list=/.test(q)) {
      openList(q);
      return;
    }
    const n = ++asked.current;
    let pick: Artist | null = null;
    void run("search", async () => {
      setArtist(null);
      setLists(null);
      const got = await api.request<Artist[]>("GET", `${BASE}/artiesten?q=${encodeURIComponent(q)}`);
      if (asked.current !== n) return;
      setFound(got);
      // Een link of een kanaalnaam zonder id: het kanaal met precies die naam meteen openen
      const same = got.find((a) => a.title.toLowerCase() === q.toLowerCase());
      if (auto) pick = same ?? (got.length === 1 ? got[0] : null);
    }).then(() => {
      if (pick) open(pick);
    });
  }

  function search(e: FormEvent) {
    e.preventDefault();
    const q = query.trim();
    // Een link of @naam geeft één kanaal: meteen openen
    if (q) find(q, q.startsWith("@") || q.includes("/"));
  }

  function open(a: Artist) {
    const n = ++asked.current;
    setArtist(a);
    setLists(null);
    setPasted(false);
    setChosen(new Set());
    void run(`open:${a.id}`, async () => {
      const got = await api.request<List[]>("GET", `${BASE}/artiesten/${a.id}/lijsten`);
      if (asked.current === n) setLists(got);
    });
  }

  function openList(u: string) {
    const n = ++asked.current;
    setArtist(null);
    setLists(null);
    setChosen(new Set());
    void run("list", async () => {
      const got = await api.request<Pasted>("GET", `${BASE}/lijst?u=${encodeURIComponent(u)}`);
      if (asked.current !== n) return;
      setArtist({ id: got.channel_id ?? "", title: got.channel || "YouTube", handle: null });
      setLists([{ id: got.id, title: got.title, kind: "playlist", count: got.count, thumb: got.thumb }]);
      setPasted(true);
    });
  }

  useEffect(() => {
    // Eén keer bij het openen; een ander kanaal geeft een nieuwe pagina (key in YouTubePanel)
    if (started.current || !start) return;
    started.current = true;
    if ("channel" in start) open({ ...start.channel, handle: null });
    else if ("list" in start) openList(start.list);
    else find(start.query, true);
  });

  function toggle(id: string, on: boolean) {
    setChosen((old) => {
      const next = new Set(old);
      if (on) next.add(id);
      else next.delete(id);
      return next;
    });
  }

  function download(picked: List[], label: string) {
    if (!artist || !target || !picked.length) return;
    const who = artist.title;
    void run(label, async () => {
      await api.request("POST", `${BASE}/artiesten/download`, {
        artist: who,
        lists: picked.map((l) => ({ id: l.id, title: l.title })),
        folder: target.id,
        kind,
        sponsor,
      });
      setSent((old) => new Set([...old, ...picked.map((l) => l.id)]));
      setChosen(new Set());
      toast(t("music.youtube.artists.queued", { n: picked.length, folder: `${target.name}/${who}` }), {
        kind: "ok",
      });
    });
  }

  function card(l: List): JSX.Element {
    const done = sent.has(l.id);
    return (
      <li key={l.id}>
        {l.thumb ? (
          <img src={l.thumb} alt="" loading="lazy" width={160} height={90} />
        ) : (
          <span className="youtube-thumb" aria-hidden="true">
            <Icon name={l.kind === "album" ? "album" : "list"} size={32} />
          </span>
        )}
        <div className="youtube-info">
          <strong>{l.title}</strong>
          <span className="muted">
            {t(`music.youtube.artists.kind.${l.kind}`)}
            {l.count != null ? ` · ${t("music.youtube.artists.count", { n: l.count })}` : ""}
          </span>
          <span className="toolbar">
            <Button
              icon={done ? "check" : "download"}
              disabled={!target || done}
              busy={busy === `one:${l.id}`}
              aria-label={done ? undefined : t("music.youtube.artists.downloadList", { title: l.title })}
              onClick={() => download([l], `one:${l.id}`)}
            >
              {done ? t("music.youtube.artists.sent") : t("music.youtube.artists.downloadShort")}
            </Button>
            {!pasted && (
              <label className="checkbox">
                <input
                  type="checkbox"
                  checked={chosen.has(l.id)}
                  aria-label={t("music.youtube.artists.pick", { title: l.title })}
                  onChange={(e) => toggle(l.id, e.target.checked)}
                />
                {t("music.youtube.artists.pickShort")}
              </label>
            )}
          </span>
        </div>
      </li>
    );
  }

  const loading = busy === "list" || (artist !== null && lists === null && busy === `open:${artist.id}`);
  return (
    <section aria-labelledby="youtube-artists" className="youtube-artists">
      {onBack && (
        <Button variant="link" icon="chevron-left" onClick={onBack}>
          {t("music.youtube.artists.back")}
        </Button>
      )}
      <h2 id="youtube-artists">{artist ? artist.title : t("music.youtube.artists.title")}</h2>
      {!artist && (
        <>
          <p className="muted">{t("music.youtube.artists.intro")}</p>
          <form className="music-toolbar" onSubmit={search} role="search">
            <label>
              <span>{t("music.youtube.artists.search")}</span>
              <input
                type="search"
                value={query}
                maxLength={500}
                placeholder={t("music.youtube.artists.placeholder")}
                onChange={(e) => setQuery(e.target.value)}
              />
            </label>
            <Button type="submit" variant="primary" busy={busy === "search" || busy === "list"}>
              {t("music.youtube.go")}
            </Button>
          </form>
        </>
      )}
      {error && (
        <p className="field-error" role="alert">
          {error}
        </p>
      )}
      {loading && <p className="muted">{busy === "list" ? t("music.youtube.artists.listLoading") : t("music.youtube.artists.loading")}</p>}
      {!artist && found && !found.length && <p className="muted">{t("music.youtube.none")}</p>}
      {!artist && found && found.length > 0 && (
        <ul className="youtube-found" aria-label={t("music.youtube.artists.found")}>
          {found.map((a) => (
            <li key={a.id}>
              <Button variant="link" onClick={() => open(a)}>
                {a.title}
              </Button>
              {a.handle && <span className="muted"> {a.handle}</span>}
            </li>
          ))}
        </ul>
      )}
      {artist && (
        <div className="stack">
          <div className="music-toolbar">
            {artist.handle && <span className="muted">{artist.handle}</span>}
            <Button onClick={() => setArtist(null)}>{t("music.youtube.artists.change")}</Button>
            {pasted && artist.id && (
              <Button variant="link" onClick={() => open(artist)}>
                {t("music.youtube.artists.whole", { name: artist.title })}
              </Button>
            )}
            {!lists && !loading && error && <Button onClick={() => open(artist)}>{t("music.youtube.artists.retry")}</Button>}
          </div>
          {lists && !lists.length && <p className="muted">{t("music.youtube.artists.noLists")}</p>}
          {lists && lists.length > 0 && (
            <>
              <div className="music-toolbar">
                <label>
                  <span>{t("music.youtube.artists.as")}</span>
                  <select value={kind} onChange={(e) => setKind(e.target.value as "mp3" | "mp4")}>
                    <option value="mp3">{t("music.youtube.artists.audio")}</option>
                    <option value="mp4">{t("music.youtube.artists.video")}</option>
                  </select>
                </label>
                {!pasted && lists.length > 1 && (
                  <>
                    <Button onClick={() => setChosen(new Set(lists.map((l) => l.id)))}>{t("music.youtube.artists.all")}</Button>
                    {chosen.size > 0 && <Button onClick={() => setChosen(new Set())}>{t("music.youtube.artists.clear")}</Button>}
                  </>
                )}
                {chosen.size > 0 && (
                  <Button variant="primary" icon="download" disabled={!target} busy={busy === "download"} onClick={() => download(lists.filter((l) => chosen.has(l.id)), "download")}>
                    {t("music.youtube.artists.download", {
                      n: chosen.size,
                      folder: target ? `${target.name}/${artist.title}` : "",
                    })}
                  </Button>
                )}
              </div>
              {!target && <p className="muted">{t("music.youtube.artists.noTarget")}</p>}
              {KINDS.map((k) => {
                const part = lists.filter((l) => l.kind === k);
                if (!part.length) return null;
                return (
                  <section key={k} aria-labelledby={`youtube-artists-${k}`}>
                    <h3 id={`youtube-artists-${k}`}>{t(`music.youtube.artists.section.${k}`)}</h3>
                    <ul className="youtube-results">{part.map(card)}</ul>
                  </section>
                );
              })}
            </>
          )}
        </div>
      )}
    </section>
  );
}
