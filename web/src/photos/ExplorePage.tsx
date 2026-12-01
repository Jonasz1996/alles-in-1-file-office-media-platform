// /fotos/ontdekken: bladeren door je foto's zoals "Ontdekken" in Immich (idee J4 van Jonas,
// 30-11-2026). Drie rijen, allemaal uit wat er al is:
// - Personen: je personen met de meeste foto's (GET /people; gezichten van fase 6);
// - Plaatsen: waar de meeste foto's genomen zijn (GET /photos/places), naar zoeken met dat filter;
// - Dingen: vaste onderwerpen (hond, strand, ...) die zoeken op beeld openen (SigLIP, mode=image).
// Een rij die leeg is of niet aan staat (gezichten of plaatsen uit), blijft weg. Geen nieuwe API.
import { type JSX, useEffect, useState } from "react";
import { errorText, t } from "../i18n";
import { Link } from "../links";
import type { RouteProps } from "../router";
import { queryHref } from "../search/query";
import { EmptyState } from "../ui/EmptyState";
import { Icon } from "../ui/Icon";
import { PageTitle } from "../ui/PageTitle";
import { Skeleton } from "../ui/Spinner";
import { places as fetchPlaces } from "./map/api";
import { people as fetchPeople } from "./people/api";
import { coverThumbs } from "./people/PeoplePage";
import type { Person } from "./people/types";
import "./photos.css";

/** Zoveel personen en plaatsen per rij. */
export const ROW = 12;

/** De onderwerpen van "Dingen": de sleutel in photos.explore.things en de vraag voor zoeken op
 * beeld (in het Engels: daar is het model het sterkst in). */
export const THINGS = [
  ["dog", "a photo of a dog"],
  ["cat", "a photo of a cat"],
  ["beach", "a beach with the sea"],
  ["mountains", "mountains"],
  ["snow", "snow"],
  ["sunset", "a sunset"],
  ["food", "a plate of food"],
  ["car", "a car"],
  ["flowers", "flowers"],
  ["city", "a city street with buildings"],
  ["party", "a birthday party with a cake"],
  ["document", "a photo of a document or a screenshot"],
] as const;

export type Thing = (typeof THINGS)[number][0];

export function thingHref(query: string): string {
  return queryHref({ q: query, mode: "image" });
}

export function placeHref(id: number): string {
  return queryHref({ place: id, type: ["image", "video"] });
}

interface PlaceCount {
  id: number;
  name: string;
  country: string | null;
  n: number;
}

/** Een rij is alleen fout als het geen "uit" is: dan laten we hem gewoon weg. */
async function quiet<T>(p: Promise<T>): Promise<T | null> {
  try {
    return await p;
  } catch {
    return null;
  }
}

export default function ExplorePage(_: RouteProps): JSX.Element {
  const [persons, setPersons] = useState<Person[] | null>(null);
  const [thumbs, setThumbs] = useState<Record<string, string | null>>({});
  const [placeList, setPlaceList] = useState<PlaceCount[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    let live = true;
    (async () => {
      const [p, pl] = await Promise.all([
        quiet(fetchPeople(false)),
        quiet(fetchPlaces()),
      ]);
      if (!live) return;
      const top = (p?.people ?? []).filter((x) => x.name).slice(0, ROW);
      setPersons(top);
      setPlaceList((pl?.places ?? []).slice(0, ROW));
      setLoaded(true);
      try {
        const got = await coverThumbs(top);
        if (live) setThumbs(got);
      } catch (e) {
        if (live) setError(errorText(e));
      }
    })();
    return () => {
      live = false;
    };
  }, []);

  return (
    <main className="wide explore-page">
      <PageTitle>{t("photos.explore.title")}</PageTitle>
      {!loaded && <Skeleton />}
      {error && <p role="alert">{error}</p>}
      {loaded && persons && persons.length > 0 && (
        <section aria-labelledby="explore-people" data-explore="people">
          <div className="explore-head">
            <h2 id="explore-people">{t("photos.explore.people")}</h2>
            <Link to="/fotos/personen">{t("photos.explore.all")}</Link>
          </div>
          <ul className="explore-row">
            {persons.map((p) => (
              <li key={p.id}>
                <Link
                  to={`/fotos/personen/${encodeURIComponent(p.id)}`}
                  className="explore-card"
                >
                  <span
                    className="explore-cover explore-round"
                    aria-hidden="true"
                  >
                    {p.cover && thumbs[p.cover] ? (
                      <img
                        src={thumbs[p.cover] ?? ""}
                        alt=""
                        decoding="async"
                      />
                    ) : (
                      <Icon name="user" size={32} />
                    )}
                  </span>
                  <span className="explore-name">{p.name}</span>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      )}
      {loaded && placeList && placeList.length > 0 && (
        <section aria-labelledby="explore-places" data-explore="places">
          <div className="explore-head">
            <h2 id="explore-places">{t("photos.explore.places")}</h2>
            <Link to="/fotos/kaart">{t("photos.explore.map")}</Link>
          </div>
          <ul className="explore-row">
            {placeList.map((p) => (
              <li key={p.id}>
                <Link
                  to={placeHref(p.id)}
                  className="explore-card explore-chip"
                >
                  <span className="explore-name">{p.name}</span>
                  <span className="muted">
                    {p.country ? `${p.country} · ` : ""}
                    {t("photos.count", { n: p.n })}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      )}
      {loaded && (
        <section aria-labelledby="explore-things" data-explore="things">
          <div className="explore-head">
            <h2 id="explore-things">{t("photos.explore.thingsTitle")}</h2>
          </div>
          <p className="muted">{t("photos.explore.thingsHint")}</p>
          <ul className="explore-row">
            {THINGS.map(([key, query]) => (
              <li key={key}>
                <Link
                  to={thingHref(query)}
                  className="explore-card explore-chip"
                  data-thing={key}
                >
                  <span className="explore-name">
                    {t(`photos.explore.things.${key}`)}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      )}
      {loaded && !persons?.length && !placeList?.length && (
        <EmptyState icon="photo" title={t("photos.explore.onlyThings")} />
      )}
    </main>
  );
}
