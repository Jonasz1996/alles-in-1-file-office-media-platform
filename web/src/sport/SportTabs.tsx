// De tabbladen van Sport: Activiteiten (plugin sport), Workouts (plugin workouts) en Voeding
// (plugin voeding). Alleen de tabbladen van wat aan staat, en pas vanaf twee; de teksten staan in
// de schil, zodat alle pagina's ze hebben.

import type { JSX } from "react";
import { t } from "../i18n";
import { usePlugins } from "../plugins";
import { Tabs } from "../ui/Tabs";

export function SportTabs({ current }: { current: "activities" | "workouts" | "nutrition" }): JSX.Element | null {
  const plugins = usePlugins();
  const tabs = [
    { id: "activities", plugin: "sport", label: t("shell.nav.sportActivities"), href: "/sport" },
    { id: "workouts", plugin: "workouts", label: t("shell.nav.sportWorkouts"), href: "/sport/workouts" },
    { id: "nutrition", plugin: "voeding", label: t("shell.nav.sportNutrition"), href: "/sport/voeding" },
  ].filter((x) => plugins?.has(x.plugin));
  if (tabs.length < 2) return null;
  return <Tabs label={t("shell.nav.sport")} current={current} tabs={tabs.map(({ plugin: _, ...x }) => x)} />;
}
