// Tools als één tabblad met tabbladen (Jonas 8-12: "gewoon op tools klikken en daar verschillende
// tabbladen met zijn passende eigen tools"): Converteren, IT-tools en PDF-tools (de overzichten
// van /tools) en de pagina's van de tool-plugins uit nav/apps.ts (categorie tools: QR-codes,
// Netwerk, OPNsense, Op afstand, Toestel zoeken, VaultX, Websites, Webscraper). Elke van die
// pagina's toont dezelfde rij bovenaan; een plugin die uit staat (of niet voor jou), staat er niet
// bij. De woorden staan in het kleine gebied toolstabs (die pagina's laden niet heel tools).

import type { JSX } from "react";
import { isGuest, useCurrentUser } from "../currentUser";
import { t } from "../i18n";
import { visibleApps } from "../nav/apps";
import { usePlugins } from "../plugins";
import { Tabs } from "../ui/Tabs";

/** De overzichten van /tools (zoals TABS in ./registry, hier zonder de hele lijst tools). */
export const OVERVIEWS = ["converteren", "it-tools", "pdf-tools"] as const;

/** current: een overzicht van /tools of de id van een app uit nav/apps.ts ("qr", "netwerk", ...). */
export function ToolsTabs({ current }: { current: string }): JSX.Element {
  const user = useCurrentUser();
  const plugins = usePlugins();
  const apps = visibleApps({ guest: isGuest(user), admin: user?.role === "admin", media: false, plugins }).filter(
    (a) => a.cat === "tools" && a.id !== "tools",
  );
  return (
    <Tabs
      label={t("toolstabs.label")}
      current={current}
      tabs={[
        ...OVERVIEWS.map((id) => ({ id, label: t(`toolstabs.${id}`), href: `/tools/${id}` })),
        ...apps.map((a) => ({ id: a.id, label: t(a.label), href: a.href })),
      ]}
    />
  );
}
