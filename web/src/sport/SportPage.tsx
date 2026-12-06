// De route /sport/:id? (één chunk): zonder id het overzicht, met id één activiteit.

import type { JSX } from "react";
import { t } from "../i18n";
import { usePlugins } from "../plugins";
import type { RouteProps } from "../router";
import { EmptyState } from "../ui/EmptyState";
import { PageTitle } from "../ui/PageTitle";
import ActivityPage from "./ActivityPage";
import SportHome from "./SportHome";

export default function SportPage(props: RouteProps): JSX.Element {
  // Sport is een plugin (standaard aan): uit = een uitleg in plaats van een fout
  const plugins = usePlugins();
  if (plugins !== null && !plugins.has("sport")) {
    return (
      <main className="wide sport-page">
        <PageTitle>{t("sport.title")}</PageTitle>
        <EmptyState icon="warning" title={t("sport.off")} />
      </main>
    );
  }
  return props.params.id ? <ActivityPage key={props.params.id} {...props} /> : <SportHome {...props} />;
}
