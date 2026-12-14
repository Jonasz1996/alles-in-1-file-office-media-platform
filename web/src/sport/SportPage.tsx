// De route /sport/:id? (één chunk): zonder id het overzicht, met id één activiteit, en
// /sport/uitrusting de uitrusting.

import { type JSX, useEffect } from "react";
import { t } from "../i18n";
import { usePlugins } from "../plugins";
import { navigate, type RouteProps } from "../router";
import { EmptyState } from "../ui/EmptyState";
import { PageTitle } from "../ui/PageTitle";
import ActivityPage from "./ActivityPage";
import GearPage from "./GearPage";
import SportHome from "./SportHome";

export default function SportPage(props: RouteProps): JSX.Element {
  // Sport is een plugin (standaard aan): uit = een uitleg in plaats van een fout
  const plugins = usePlugins();
  // Alleen Workouts aan: dan is dat Sport
  useEffect(() => {
    if (plugins !== null && !plugins.has("sport") && (plugins.has("workouts") || plugins.has("voeding"))) navigate(plugins.has("workouts") ? "/sport/workouts" : "/sport/voeding", { replace: true });
  }, [plugins]);
  if (plugins !== null && !plugins.has("sport")) {
    return (
      <main className="wide sport-page">
        <PageTitle>{t("sport.title")}</PageTitle>
        <EmptyState icon="warning" title={t("sport.off")} />
      </main>
    );
  }
  if (props.params.id === "uitrusting") return <GearPage />;
  return props.params.id ? <ActivityPage key={props.params.id} {...props} /> : <SportHome {...props} />;
}
