// De tabbladen van Sport: Activiteiten (plugin sport) en Workouts (plugin workouts). Alleen als
// ze allebei aan staan; de teksten staan in de schil, zodat beide pagina's ze hebben.

import type { JSX } from "react";
import { t } from "../i18n";
import { usePlugins } from "../plugins";
import { Tabs } from "../ui/Tabs";

export function SportTabs({ current }: { current: "activities" | "workouts" }): JSX.Element | null {
  const plugins = usePlugins();
  if (!plugins?.has("sport") || !plugins.has("workouts")) return null;
  return (
    <Tabs
      label={t("shell.nav.sport")}
      current={current}
      tabs={[
        { id: "activities", label: t("shell.nav.sportActivities"), href: "/sport" },
        { id: "workouts", label: t("shell.nav.sportWorkouts"), href: "/sport/workouts" },
      ]}
    />
  );
}
