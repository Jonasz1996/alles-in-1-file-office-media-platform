// /netwerk (Jonas 7-12: "beide tabs mogen verwerkt worden naar 1"): Snelheidstest en Site-check op
// één pagina, elk alleen als zijn plugin aan staat (netwerk-snelheid, netwerk-sitecheck).
import type { JSX } from "react";
import { t } from "../i18n";
import { usePlugins } from "../plugins";
import { PageTitle } from "../ui/PageTitle";
import SitecheckPage from "./SitecheckPage";
import SnelheidPage from "./SnelheidPage";
import { ToolsTabs } from "../tools/ToolsTabs";

export default function NetwerkPage(): JSX.Element {
  const plugins = usePlugins();
  return (
    <main className="net-page net-all">
      <PageTitle>{t("netwerk.title")}</PageTitle>
      <ToolsTabs current="netwerk" />
      {plugins?.has("netwerk-snelheid") !== false && <SnelheidPage embedded />}
      {plugins?.has("netwerk-sitecheck") !== false && <SitecheckPage embedded />}
    </main>
  );
}
