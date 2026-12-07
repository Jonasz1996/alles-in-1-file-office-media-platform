// Tab "Mail & meldingen" bovenaan (Jonas 7-12): de mailclient (plugin mail, /mail) en de
// ntfy-client (plugin ntfy-client, /pushmeldingen) als twee tabbladen van één onderdeel. Alleen
// de tabbladen van plugins die aan staan; met één plugin geen tabbladen.

import type { JSX } from "react";
import { t } from "../i18n";
import { usePlugins } from "../plugins";
import { Tabs } from "../ui/Tabs";

export function MessagesTabs({ current }: { current: "mail" | "push" }): JSX.Element | null {
  const plugins = usePlugins();
  const tabs = [
    ...(plugins?.has("mail") ? [{ id: "mail", label: t("berichten.mail"), href: "/mail" }] : []),
    ...(plugins?.has("ntfy-client") ? [{ id: "push", label: t("berichten.push"), href: "/pushmeldingen" }] : []),
  ];
  if (tabs.length < 2) return null;
  return <Tabs label={t("shell.nav.messages")} tabs={tabs} current={current} />;
}
