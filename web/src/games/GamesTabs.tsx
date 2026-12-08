// Media → Games (Jonas 8-12, "gaming bij media games samenvoegen"): de bibliotheek (plugin games,
// /games) en streamen met Moonlight Web (plugin gaming, /gaming) als twee tabbladen van één
// onderdeel. Alleen als ze er allebei zijn (gaming is niet voor een gast); de teksten staan in de
// schil, zodat beide pagina's ze hebben.

import type { JSX } from "react";
import { useCurrentUser } from "../currentUser";
import { t } from "../i18n";
import { usePlugins } from "../plugins";
import { Tabs } from "../ui/Tabs";

export function GamesTabs({ current }: { current: "library" | "stream" }): JSX.Element | null {
  const plugins = usePlugins();
  const user = useCurrentUser();
  if (!plugins?.has("games") || !plugins.has("gaming") || !user || user.role === "guest") return null;
  return (
    <Tabs
      label={t("shell.nav.games")}
      current={current}
      tabs={[
        { id: "library", label: t("shell.nav.gamesLibrary"), href: "/games" },
        { id: "stream", label: t("shell.nav.gamesStream"), href: "/gaming" },
      ]}
    />
  );
}
