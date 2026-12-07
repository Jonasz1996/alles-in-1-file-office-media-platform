// Muziek → YouTube → Artiesten (Jonas 7-12): een artiest (kanaal) zoeken, zijn albums en
// afspeellijsten kiezen en in één keer downloaden. De server maakt <map>/<artiest>/<lijst>/ en zet
// per lijst een taak klaar die elke video als mp3 (of mp4) in die submap bewaart.
import { type FormEvent, type JSX, useState } from "react";
import { api } from "../api";
import { errorText, t } from "../i18n";
import { Button } from "../ui/Button";
import { toast } from "../ui/toast";

const BASE = "/api/v1/youtube";

interface Artist {
  id: string;
  title: string;
  handle: string | null;
}

interface List {
  id: string;
  title: string;
  kind: "album" | "playlist";
  count: number | null;
}

export function YouTubeArtists({
  target,
  sponsor,
}: {
  target: { id: string; name: string } | null;
  sponsor: boolean;
}): JSX.Element {
  const [query, setQuery] = useState("");
  const [found, setFound] = useState<Artist[] | null>(null);
  const [artist, setArtist] = useState<Artist | null>(null);
  const [lists, setLists] = useState<List[] | null>(null);
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const [kind, setKind] = useState<"mp3" | "mp4">("mp3");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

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

  function search(e: FormEvent) {
    e.preventDefault();
    const q = query.trim();
    if (!q) return;
    void run("search", async () => {
      setArtist(null);
      setLists(null);
      setFound(await api.request<Artist[]>("GET", `${BASE}/artiesten?q=${encodeURIComponent(q)}`));
    });
  }

  function open(a: Artist) {
    setArtist(a);
    setLists(null);
    void run(`open:${a.id}`, async () => {
      const got = await api.request<List[]>("GET", `${BASE}/artiesten/${a.id}/lijsten`);
      setLists(got);
      setChosen(new Set(got.map((l) => l.id)));
    });
  }

  function toggle(id: string, on: boolean) {
    setChosen((old) => {
      const next = new Set(old);
      if (on) next.add(id);
      else next.delete(id);
      return next;
    });
  }

  function download() {
    if (!artist || !lists || !target) return;
    const picked = lists.filter((l) => chosen.has(l.id)).map((l) => ({ id: l.id, title: l.title }));
    if (!picked.length) return;
    void run("download", async () => {
      await api.request("POST", `${BASE}/artiesten/download`, {
        artist: artist.title,
        lists: picked,
        folder: target.id,
        kind,
        sponsor,
      });
      toast(t("music.youtube.artists.queued", { n: picked.length, folder: `${target.name}/${artist.title}` }), {
        kind: "ok",
      });
    });
  }

  return (
    <section aria-labelledby="youtube-artists" className="youtube-artists">
      <h2 id="youtube-artists">{t("music.youtube.artists.title")}</h2>
      <p className="muted">{t("music.youtube.artists.intro")}</p>
      <form className="music-toolbar" onSubmit={search} role="search">
        <label>
          <span>{t("music.youtube.artists.search")}</span>
          <input
            type="search"
            value={query}
            maxLength={200}
            placeholder={t("music.youtube.artists.placeholder")}
            onChange={(e) => setQuery(e.target.value)}
          />
        </label>
        <Button type="submit" variant="primary" busy={busy === "search"}>
          {t("music.youtube.go")}
        </Button>
      </form>
      {error && (
        <p className="field-error" role="alert">
          {error}
        </p>
      )}
      {found && !found.length && <p className="muted">{t("music.youtube.none")}</p>}
      {found && found.length > 0 && !artist && (
        <ul className="youtube-results" aria-label={t("music.youtube.artists.found")}>
          {found.map((a) => (
            <li key={a.id}>
              <Button busy={busy === `open:${a.id}`} onClick={() => open(a)}>
                {a.title}
                {a.handle ? ` (${a.handle})` : ""}
              </Button>
            </li>
          ))}
        </ul>
      )}
      {artist && (
        <div className="stack">
          <div className="music-toolbar">
            <strong>{artist.title}</strong>
            <Button onClick={() => setArtist(null)}>{t("music.youtube.artists.change")}</Button>
          </div>
          {!lists && <p className="muted">{t("music.youtube.artists.loading")}</p>}
          {lists && !lists.length && <p className="muted">{t("music.youtube.artists.noLists")}</p>}
          {lists && lists.length > 0 && (
            <>
              <div className="music-toolbar">
                <Button onClick={() => setChosen(new Set(lists.map((l) => l.id)))}>{t("music.youtube.artists.all")}</Button>
                <Button onClick={() => setChosen(new Set())}>{t("music.youtube.artists.clear")}</Button>
              </div>
              <ul className="youtube-lists" aria-label={t("music.youtube.artists.lists", { name: artist.title })}>
                {lists.map((l) => (
                  <li key={l.id}>
                    <label className="checkbox">
                      <input type="checkbox" checked={chosen.has(l.id)} onChange={(e) => toggle(l.id, e.target.checked)} />
                      {l.title}
                      <span className="muted">
                        {" "}
                        · {t(`music.youtube.artists.kind.${l.kind}`)}
                        {l.count != null ? ` · ${t("music.youtube.artists.count", { n: l.count })}` : ""}
                      </span>
                    </label>
                  </li>
                ))}
              </ul>
              <div className="music-toolbar">
                <label>
                  <span>{t("music.youtube.artists.as")}</span>
                  <select value={kind} onChange={(e) => setKind(e.target.value as "mp3" | "mp4")}>
                    <option value="mp3">{t("music.youtube.artists.audio")}</option>
                    <option value="mp4">{t("music.youtube.artists.video")}</option>
                  </select>
                </label>
                <Button variant="primary" icon="download" disabled={!target || !chosen.size} busy={busy === "download"} onClick={download}>
                  {t("music.youtube.artists.download", {
                    n: chosen.size,
                    folder: target ? `${target.name}/${artist.title}` : "",
                  })}
                </Button>
              </div>
            </>
          )}
        </div>
      )}
    </section>
  );
}
