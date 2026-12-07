// De tabbladen van Bestanden (Jonas 7-12: "Gedeeld met mij" is geen hoofdtab meer maar een
// tabblad bij Bestanden): Mijn bestanden, Gedeeld met mij en Gedeeld door mij, elk een eigen
// adres, en Externe opslag als de plugin extern aan staat. Gasten zien ze niet: die hebben geen
// eigen bestanden en delen zelf niets.

import type { JSX } from "react";
import { t } from "../i18n";
import { usePlugins } from "../plugins";
import { type TabDef, Tabs } from "../ui/Tabs";

export function SharedTabs({ current }: { current: "mine" | "withMe" | "byMe" | "extern" }): JSX.Element {
  const plugins = usePlugins();
  const tabs: TabDef[] = [
    { id: "mine", label: t("browser.myFiles"), href: "/" },
    { id: "withMe", label: t("sharing.sharedWithMe"), href: "/gedeeld" },
    { id: "byMe", label: t("sharing.myShares"), href: "/gedeeld/door-mij" },
  ];
  if (plugins?.has("extern")) tabs.push({ id: "extern", label: t("browser.externTab"), href: "/extern" });
  return <Tabs label={t("browser.title")} current={current} tabs={tabs} />;
}
