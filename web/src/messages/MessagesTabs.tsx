// Tab "Communicatie → Mail & meldingen" (Jonas 7-12): de mailclient (plugin mail, /mail), het
// Meldingscentrum (plugin meldingen, /meldingen: alle meldingen van de cluster, Jonas 8-12; voor de
// beheerder) en de ntfy-client (plugin ntfy-client, /pushmeldingen) als tabbladen van één onderdeel.
// Alleen de tabbladen van plugins die aan staan; met één tabblad geen tabbladen.

import type { JSX } from "react";
import { useCurrentUser } from "../currentUser";
import { t } from "../i18n";
import { usePlugins } from "../plugins";
import { Tabs } from "../ui/Tabs";

export function MessagesTabs({
  current,
}: {
  current: "mail" | "alerts" | "push";
}): JSX.Element | null {
  const plugins = usePlugins();
  const user = useCurrentUser();
  const tabs = [
    ...(plugins?.has("mail")
      ? [{ id: "mail", label: t("berichten.mail"), href: "/mail" }]
      : []),
    ...(plugins?.has("meldingen") && user?.role === "admin"
      ? [{ id: "alerts", label: t("berichten.alerts"), href: "/meldingen" }]
      : []),
    ...(plugins?.has("ntfy-client")
      ? [{ id: "push", label: t("berichten.push"), href: "/pushmeldingen" }]
      : []),
  ];
  if (tabs.length < 2) return null;
  return <Tabs label={t("shell.nav.messages")} tabs={tabs} current={current} />;
}
