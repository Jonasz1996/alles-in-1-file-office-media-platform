// /games (plugin games, docs/games.md): de bibliotheken Games die je ziet, met per spel het
// hoesje, de grootte en het aantal bestanden. Een spel is een map (of een los bestand) direct in
// de bibliotheek; openen gaat naar die map in Bestanden. Kopieën in het cluster kiest de
// beheerder op /beheer → Media, downloaden via Media → Torrents (soort Games).

import { type JSX, useEffect, useState } from "react";
import { api } from "../api";
import { isGuest, useCurrentUser } from "../currentUser";
import { errorText, fmt, t } from "../i18n";
import { Link } from "../links";
import { pluginOn } from "../plugins";
import type { RouteProps } from "../router";
import { toast } from "../ui/toast";
import { Button } from "../ui/Button";
import { EmptyState } from "../ui/EmptyState";
import { Icon } from "../ui/Icon";
import { PageTitle } from "../ui/PageTitle";
import { GamesTabs } from "./GamesTabs";
import { Skeleton } from "../ui/Spinner";
import "./games.css";

export interface Game {
  id: string;
  name: string;
  dir: boolean;
  size: number;
  files: number;
  modified_at: string | null;
  cover: string | null;
}

export interface Shelf {
  id: string;
  name: string;
  root_id: string;
  mine: boolean;
  can_edit: boolean;
  copies: number | null;
  size: number;
  games: Game[];
}

/** Waar een spel opent: een map in Bestanden, een los bestand in de map van de bibliotheek. */
export function gameHref(shelf: Pick<Shelf, "root_id">, game: Pick<Game, "id" | "dir">): string {
  return `/map/${encodeURIComponent(game.dir ? game.id : shelf.root_id)}`;
}

/** Spellen die bij de zoekterm passen (naam, hoofdletters en accenten maken niet uit). */
export function matching(games: readonly Game[], query: string): Game[] {
  const q = fold(query);
  return q ? games.filter((g) => fold(g.name).includes(q)) : [...games];
}

function fold(s: string): string {
  return s.normalize("NFD").replace(/\p{Diacritic}/gu, "").toLowerCase().trim();
}

function GameCard({ shelf, game }: { shelf: Shelf; game: Game }): JSX.Element {
  const [broken, setBroken] = useState(false);
  return (
    <li>
      <Link to={gameHref(shelf, game)} className="game-card">
        <span className="game-cover" aria-hidden="true">
          {game.cover && !broken ? (
            <img src={game.cover} alt="" loading="lazy" onError={() => setBroken(true)} />
          ) : (
            <Icon name="grid" size={32} />
          )}
        </span>
        <span className="game-name">{game.name}</span>
        <span className="muted">
          {fmt.bytes(game.size)}
          {game.dir ? ` · ${t("games.files", { n: game.files })}` : ""}
        </span>
      </Link>
    </li>
  );
}

/** Delen via NAS (plugin nas-shares): eigen chunk, pas geladen bij een klik. */
async function nasShare(id: string, name: string): Promise<void> {
  try {
    const m = await import("../nasshare/NasShareDialog");
    await m.openNasShare({ id, name });
  } catch (e) {
    toast(errorText(e), { kind: "error" });
  }
}

function ShelfView({ shelf, query }: { shelf: Shelf; query: string }): JSX.Element {
  const shown = matching(shelf.games, query);
  const head = `games-${shelf.id}`;
  return (
    <section className="games-shelf" aria-labelledby={head}>
      <h2 id={head}>{shelf.name}</h2>
      <p className="muted">
        {t("games.count", { n: shelf.games.length })} · {fmt.bytes(shelf.size)}
        {shelf.copies ? ` · ${t("games.copies", { n: shelf.copies })}` : ""}
        {!shelf.mine ? ` · ${t("games.shared")}` : ""} ·{" "}
        <Link to={`/map/${encodeURIComponent(shelf.root_id)}`}>{t("games.openFolder")}</Link>
        {shelf.mine && pluginOn("nas-shares") && (
          <>
            {" · "}
            <Button variant="link" onClick={() => void nasShare(shelf.root_id, shelf.name)}>
              {t("games.nasShare")}
            </Button>
          </>
        )}
      </p>
      {shown.length === 0 ? (
        <p className="muted">{shelf.games.length === 0 ? t("games.emptyShelf") : t("games.noMatch")}</p>
      ) : (
        <ul className="games-grid">
          {shown.map((g) => (
            <GameCard key={g.id} shelf={shelf} game={g} />
          ))}
        </ul>
      )}
    </section>
  );
}

export default function GamesPage(_: RouteProps): JSX.Element {
  const me = useCurrentUser();
  const [shelves, setShelves] = useState<Shelf[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState("");

  useEffect(() => {
    let live = true;
    api.request<Shelf[]>("GET", "/api/v1/games").then(
      (s) => live && setShelves(s),
      (e) => live && setError(errorText(e)),
    );
    return () => {
      live = false;
    };
  }, []);

  const admin = me?.role === "admin";
  return (
    <main className="wide games-page">
      <PageTitle
        actions={
          admin && !isGuest(me) ? (
            <Link to="/media/torrents" className="btn">
              {t("games.download")}
            </Link>
          ) : undefined
        }
      >
        {t("games.title")}
      </PageTitle>
      <GamesTabs current="library" />
      {error && <p role="alert">{error}</p>}
      {shelves === null && !error && <Skeleton lines={3} />}
      {shelves && shelves.length === 0 && (
        <EmptyState
          icon="grid"
          title={t("games.emptyTitle")}
          action={
            <Link to="/media" className="btn">
              {t("games.toMedia")}
            </Link>
          }
        >
          <p>{t("games.emptyText")}</p>
        </EmptyState>
      )}
      {shelves && shelves.length > 0 && (
        <>
          <label className="games-search">
            <span className="sr-only">{t("games.search")}</span>
            <input
              type="search"
              value={query}
              placeholder={t("games.search")}
              onChange={(e) => setQuery(e.target.value)}
            />
          </label>
          {shelves.map((s) => (
            <ShelfView key={s.id} shelf={s} query={query} />
          ))}
        </>
      )}
    </main>
  );
}
