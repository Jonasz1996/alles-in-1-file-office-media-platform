// /media (fase 5, M2): de start van media. De bibliotheken die je ziet, en de rijen Verder kijken
// en Volgende aflevering (de data van M7, via GET /api/v1/media/home) en Net toegevoegd; sinds
// fase 11 ook Onlangs verschenen en per bibliotheek het laatst toegevoegd. De rijen
// Verder kijken en Volgende aflevering zijn van M7 (media/rows): die bewegen live mee. Een rij
// is een lijst kaarten met één tabstop: ← en → (en Home/End) verplaatsen de focus. Nieuwe
// bibliotheek (niet voor gasten) opent de mappenkiezer en dan de dialoog voor die map; beide
// laden pas bij de klik. Zonder bibliotheken: uitleg en een link naar Bestanden (daar kan het
// ook, via het menu van een map).
//
// Jonas 8-12 (Video weer opgesplitst): /media/films, /media/series en /media/videos zijn dezelfde
// start met alleen die soort (library.homeFor); tabbladen bovenaan gaan tussen Alles en de soorten.

import { type JSX, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { isGuest, useCurrentUser } from "../currentUser";
import { useReloadOn } from "../events";
import { errorText, loadAreas, t } from "../i18n";
import { Link } from "../links";
import { usePlugins } from "../plugins";
import { type RouteProps, usePath, useRestoreScroll } from "../router";
import { Button } from "../ui/Button";
import { EmptyState } from "../ui/EmptyState";
import { Icon } from "../ui/Icon";
import { PageTitle } from "../ui/PageTitle";
import { Skeleton } from "../ui/Spinner";
import { Tabs } from "../ui/Tabs";
import { toast } from "../ui/toast";
import { getHome } from "./api";
import { MediaGate } from "./Gate";
import { ProfilePicker } from "./ProfilePicker";
import { CardRow } from "./rows/CardRow";
import { ContinueRow } from "./rows/ContinueRow";
import { NextUpRow } from "./rows/NextUpRow";
import { libraryHref } from "./index";
import { affectsHome, HOME_KINDS, type HomeKind, homeFor, homeKindAt, kindIcon } from "./library";
import type { Library, MediaHome } from "./types";
import "./media.css";

function LibraryList({ libraries }: { libraries: Library[] }): JSX.Element {
  return (
    <section className="media-section" aria-labelledby="media-libraries">
      <h2 id="media-libraries">{t("media.home.libraries")}</h2>
      <ul className="media-libraries">
        {libraries.map((l) => (
          <li key={l.id}>
            <Link to={libraryHref(l)} className="media-library-card">
              <span className="media-library-icon" aria-hidden="true">
                <Icon name={kindIcon(l.kind)} size={32} />
              </span>
              <span className="media-library-name">{l.name}</span>
              <span className="muted">
                {t(`media.kinds.${l.kind}`)} · {t("media.count", { n: l.item_count })}
              </span>
              {l.scan_state !== "idle" && (
                <span className={l.scan_state === "failed" ? "media-bad" : "muted"}>{t(`media.scan.${l.scan_state}`)}</span>
              )}
              {!l.mine && <span className="muted">{t("media.shared")}</span>}
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}

type Picker = (props: { onClose(): void }) => JSX.Element;

/** Alles, Films, Series en (als je ze hebt) Video's: dezelfde start, per soort. */
function KindTabs({ kind, all }: { kind: HomeKind | null; all: MediaHome | null }): JSX.Element {
  const kinds = (Object.entries(HOME_KINDS) as [string, HomeKind][]).filter(
    ([, k]) => k !== "videos" || kind === "videos" || all?.libraries.some((l) => l.kind === "videos"),
  );
  return (
    <Tabs
      label={t("media.home.kinds")}
      current={kind ?? "all"}
      tabs={[
        { id: "all", label: t("media.home.all"), href: "/media" },
        ...kinds.map(([href, k]) => ({ id: k, label: t(`media.kinds.${k}`), href })),
      ]}
    />
  );
}

function Home(): JSX.Element {
  const kind = homeKindAt(usePath());
  const [all, setHome] = useState<MediaHome | null>(null);
  const home = useMemo(() => all && homeFor(all, kind), [all, kind]);
  const [error, setError] = useState<string | null>(null);
  const gen = useRef(0);
  const guest = isGuest(useCurrentUser());
  // Live tv is een plugin (docs/plugins.md): de knop alleen als hij aan staat
  const plugins = usePlugins();
  const [picker, setPicker] = useState<Picker | null>(null);
  const [opening, setOpening] = useState(false);

  const load = useCallback(async () => {
    const g = ++gen.current;
    try {
      const next = await getHome();
      if (g !== gen.current) return;
      setHome(next);
      setError(null);
    } catch (e) {
      if (g === gen.current) setError(errorText(e));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);
  useReloadOn(affectsHome, () => void load(), 500);
  useRestoreScroll(home !== null);

  async function openPicker() {
    if (opening) return;
    setOpening(true);
    try {
      // De kiezer spreekt de woorden van Bestanden
      const [m] = await Promise.all([import("./NewLibraryDialog"), loadAreas(["browser"])]);
      setPicker(() => m.LibraryPicker);
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setOpening(false);
    }
  }

  const closePicker = useCallback(() => {
    setPicker(null);
    void load();
  }, [load]);

  const newButton = (
    <>
      <ProfilePicker
        onSwitch={() => {
          setHome(null);
          void load();
        }}
      />
      {!guest && (
        <>
          {plugins?.has("iptv") && (
            <Link to="/live" className="btn" data-live-link="">
              {t("media.live")}
            </Link>
          )}
          {plugins?.has("mediabeheer") && (
            <>
              <Link to="/media/verzoeken" className="btn" data-requests="">
                {t("media.requests.title")}
              </Link>
              <Link to="/media/torrents" className="btn" data-torrents="">
                {t("media.torrents.title")}
              </Link>
            </>
          )}
          <Button onClick={() => void openPicker()} busy={opening} data-new-library="">
            {t("media.newLibrary.new")}
          </Button>
        </>
      )}
    </>
  );
  const Picker = picker;

  return (
    <main className="wide media-page">
      {/* Altijd op dezelfde plek: na het maken staat de focus weer op deze knop */}
      <PageTitle actions={newButton}>{kind ? t(`media.kinds.${kind}`) : t("media.title")}</PageTitle>
      <KindTabs kind={kind} all={all} />
      {error && <p role="alert">{error}</p>}
      {home === null && !error && <Skeleton lines={3} />}
      {home && home.libraries.length === 0 && (
        <EmptyState
          icon={kind === "shows" ? "tv" : "video"}
          title={kind ? t("media.home.emptyKind", { kind: t(`media.kinds.${kind}`) }) : t("media.home.emptyTitle")}
          action={
            <Link to="/" className="btn">
              {t("media.home.toFiles")}
            </Link>
          }
        >
          <p>{t("media.home.emptyText")}</p>
        </EmptyState>
      )}
      {home && <ContinueRow cards={home.continue} />}
      {home && <NextUpRow cards={home.next_up} />}
      {home && home.libraries.length > 0 && <LibraryList libraries={home.libraries} />}
      {home && home.recent.length > 0 && <CardRow id="recent" title={t("media.home.recent")} cards={home.recent} />}
      {home && (home.released ?? []).length > 0 && (
        <CardRow id="released" title={t("media.home.released")} cards={home.released} />
      )}
      {home &&
        (home.library_rows ?? []).map((row) => (
          <CardRow
            key={row.library_id}
            id={`lib-${row.library_id}`}
            title={t("media.home.libraryRow", { name: row.name })}
            cards={row.cards}
          />
        ))}
      {Picker && <Picker onClose={closePicker} />}
    </main>
  );
}

export default function LibraryHome({ params }: RouteProps): JSX.Element {
  return <MediaGate params={params}>{() => <Home />}</MediaGate>;
}
