// Film- en serie-info (plugin filminfo, docs/filminfo.md): makers, acteurs met foto, trailer en
// meer uit TMDB, onder de kop van een film of serie. Eigen chunk met eigen woordenboek; de pagina
// laadt hem alleen als de plugin aan staat. Niets van TMDB rechtstreeks: de foto's komen via de
// app (ondertekend adres), de trailer is een link naar YouTube.
import { type JSX, useEffect, useState } from "react";
import { api } from "../api";
import { fmt, t } from "../i18n";
import { Icon } from "../ui/Icon";
import "./filminfo.css";

export interface Person {
  name: string;
  role: string | null;
  photo: string | null;
}

export interface Info {
  kind: "movie" | "tv";
  tmdb: string;
  tagline: string | null;
  status: string | null;
  genres: string[];
  rating: number | null;
  votes: number | null;
  language: string | null;
  countries: string[];
  studios: string[];
  directors: string[];
  writers: string[];
  creators: string[];
  networks: string[];
  cast: Person[];
  trailer: string | null;
  imdb: string | null;
  released: string | null;
  ended: string | null;
  runtime: number | null;
  budget: number | null;
  revenue: number | null;
  seasons: number | null;
  episodes: number | null;
}

const API = "/api/v1/filminfo";

/** Een landcode of taalcode leesbaar ("US" → "Verenigde Staten"), of de code zelf. */
function named(code: string, type: "region" | "language"): string {
  try {
    return new Intl.DisplayNames([document.documentElement.lang || "nl"], { type }).of(code) ?? code;
  } catch {
    return code;
  }
}

function money(n: number): string {
  return new Intl.NumberFormat(document.documentElement.lang || "nl", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: 0,
    notation: "compact",
  }).format(n);
}

/** De rijen van de feitenlijst: [label, waarde], alleen wat er is. */
export function facts(info: Info): [string, string][] {
  const rows: [string, string | null][] = [
    [t("filminfo.directors"), info.directors.join(", ") || null],
    [t("filminfo.creators"), info.creators.join(", ") || null],
    [t("filminfo.writers"), info.writers.join(", ") || null],
    [t("filminfo.genres"), info.genres.join(", ") || null],
    [
      info.kind === "movie" ? t("filminfo.released") : t("filminfo.firstAired"),
      info.released ? fmt.date(info.released) : null,
    ],
    [t("filminfo.lastAired"), info.kind === "tv" && info.ended ? fmt.date(info.ended) : null],
    [t("filminfo.runtime"), info.runtime ? t("filminfo.minutes", { n: info.runtime }) : null],
    [
      t("filminfo.seasons"),
      info.seasons ? t("filminfo.seasonCount", { n: info.seasons, e: info.episodes ?? 0 }) : null,
    ],
    [t("filminfo.networks"), info.networks.join(", ") || null],
    [t("filminfo.studios"), info.studios.join(", ") || null],
    [t("filminfo.countries"), info.countries.map((c) => named(c, "region")).join(", ") || null],
    [t("filminfo.language"), info.language ? named(info.language, "language") : null],
    [t("filminfo.status"), info.status],
    [t("filminfo.budget"), info.budget ? money(info.budget) : null],
    [t("filminfo.revenue"), info.revenue ? money(info.revenue) : null],
    [
      t("filminfo.rating"),
      info.rating && info.votes ? t("filminfo.ratingValue", { r: info.rating.toFixed(1), n: info.votes }) : null,
    ],
  ];
  return rows.filter((r): r is [string, string] => !!r[1]);
}

function CastCard({ person }: { person: Person }): JSX.Element {
  return (
    <li className="filminfo-person">
      <span className="filminfo-photo" aria-hidden="true">
        {person.photo ? <img src={person.photo} alt="" loading="lazy" decoding="async" /> : <Icon name="user" size={32} />}
      </span>
      <span className="filminfo-name">{person.name}</span>
      {person.role && <span className="filminfo-role muted">{person.role}</span>}
    </li>
  );
}

export function FilmInfoView({ info }: { info: Info }): JSX.Element {
  const rows = facts(info);
  return (
    <section className="media-section filminfo" aria-labelledby="filminfo-title">
      <h2 id="filminfo-title">{info.kind === "movie" ? t("filminfo.aboutMovie") : t("filminfo.aboutShow")}</h2>
      {info.tagline && <p className="filminfo-tagline">{info.tagline}</p>}
      {(info.trailer || info.imdb) && (
        <p className="media-actions">
          {info.trailer && (
            <a
              className="btn"
              href={`https://www.youtube.com/watch?v=${encodeURIComponent(info.trailer)}`}
              target="_blank"
              rel="noopener noreferrer"
              data-trailer=""
            >
              <Icon name="play" size={16} />
              {t("filminfo.trailer")}
            </a>
          )}
          {info.imdb && (
            <a
              className="btn ghost"
              href={`https://www.imdb.com/title/${encodeURIComponent(info.imdb)}/`}
              target="_blank"
              rel="noopener noreferrer"
            >
              {t("filminfo.imdb")}
            </a>
          )}
        </p>
      )}
      {rows.length > 0 && (
        <dl className="filminfo-facts">
          {rows.map(([label, value]) => (
            <div key={label}>
              <dt>{label}</dt>
              <dd>{value}</dd>
            </div>
          ))}
        </dl>
      )}
      {info.cast.length > 0 && (
        <>
          <h3>{t("filminfo.cast")}</h3>
          <ul className="filminfo-cast">
            {info.cast.map((p, i) => (
              <CastCard key={`${p.name}-${i}`} person={p} />
            ))}
          </ul>
        </>
      )}
      <p className="muted filminfo-source">{t("filminfo.source")}</p>
    </section>
  );
}

/** Laadt de info van een film (item) of serie (show); toont niets zonder info of bij een fout. */
export default function FilmInfo({ target, id }: { target: "items" | "shows"; id: string }): JSX.Element | null {
  const [info, setInfo] = useState<Info | null>(null);
  useEffect(() => {
    let live = true;
    setInfo(null);
    api.request<Info | null>("GET", `${API}/${target}/${encodeURIComponent(id)}`).then(
      (v) => live && setInfo(v),
      () => live && setInfo(null),
    );
    return () => {
      live = false;
    };
  }, [target, id]);
  return info ? <FilmInfoView info={info} /> : null;
}
