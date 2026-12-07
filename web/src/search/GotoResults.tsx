// "Ga naar" bovenaan de pagina Zoeken (Jonas 7-12: zoeken zoals bij Nextcloud, niet alleen
// bestanden): pagina's, instellingen, tools, apps en (voor een beheerder) plugins die bij de vraag
// passen. Dezelfde lijst als in het zoekveld bovenaan (goto.ts), zonder de server te vragen.
import { type JSX, useEffect, useState } from "react";
import { isGuest, useCurrentUser } from "../currentUser";
import { loadAreas, t } from "../i18n";
import { Link } from "../links";
import { showMediaNav, useMediaStatus } from "../media";
import { usePlugins } from "../plugins";
import { knownPluginPlaces, matchPlaces, places } from "./goto";

export function GotoResults({ q }: { q: string }): JSX.Element | null {
  const user = useCurrentUser();
  const plugins = usePlugins();
  const guest = isGuest(user);
  const media = showMediaNav(useMediaStatus(), guest);
  const admin = user?.role === "admin";
  const [tools, setTools] = useState(false);
  useEffect(() => {
    let live = true;
    loadAreas(["tools"]).then(
      () => live && setTools(true),
      () => {},
    );
    return () => {
      live = false;
    };
  }, []);
  // De plugins alleen als het zoekveld bovenaan ze al ophaalde (geen extra verzoek per pagina)
  const found = matchPlaces(places({ guest, admin, media, plugins, tools }, knownPluginPlaces()), q, 8);
  if (!found.length) return null;
  return (
    <section aria-labelledby="zoek-gaNaar" className="search-goto">
      <h2 id="zoek-gaNaar">{t("search.suggest.goto")}</h2>
      <ul>
        {found.map((p) => (
          <li key={`${p.href}|${p.label}`}>
            <Link to={p.href}>{p.label}</Link>
          </li>
        ))}
      </ul>
    </section>
  );
}
