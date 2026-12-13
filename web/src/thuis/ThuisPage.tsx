// /thuis (plugin thuis, docs/thuis.md): het overzicht. Een kaart per onderdeel dat aan staat (met
// het aantal), de herinneringen van de komende 60 dagen (en wat te laat is) en de vaste kosten.

import { type JSX, lazy, Suspense, useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { useReloadOn } from "../events";
import { errorText, loadAreas, type MessageKey, t } from "../i18n";
import { Link } from "../links";
import { usePlugins } from "../plugins";
import { Button } from "../ui/Button";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import { money, type Reminder, SECTIONS } from "./api";
import { ReminderList } from "./Reminders";
import "./thuis.css";

const WeerAdvice = lazy(() => Promise.all([import("../weer/ThuisWeer"), loadAreas(["weer"])]).then(([m]) => ({ default: m.WeerAdvice })));

interface Overview {
  plugins: string[];
  counts: Record<string, number>;
  reminders: Reminder[];
  costs: { month: number; year: number; count: number } | null;
}

const ICONS: Record<string, string> = {
  voertuigen: "🚗",
  planten: "🪴",
  inventaris: "📦",
  onderhoud: "🛠️",
  kosten: "💶",
  recepten: "🍲",
  documenten: "🗂️",
  verbruik: "⚡",
};

export default function ThuisPage(): JSX.Element {
  const [data, setData] = useState<Overview | null>(null);
  const plugins = usePlugins();
  const load = useCallback(() => {
    api.request<Overview>("GET", "/api/v1/thuis").then(setData, (e) => toast(errorText(e), { kind: "error" }));
  }, []);
  useEffect(load, [load]);
  useReloadOn((e) => e.type === "notification", load, 1000);

  async function syncAgenda() {
    await api.request("POST", "/api/v1/thuis/agenda").then(
      () => toast(t("thuis.reminders.agenda")),
      (e) => toast(errorText(e), { kind: "error" }),
    );
  }

  if (!data) return <Spinner />;
  const sections = [...Object.values(SECTIONS).map((s) => ({ id: s.id, plugin: s.plugin, kind: s.kind })), { id: "verbruik", plugin: "thuis-verbruik", kind: "meter" }].filter((s) =>
    data.plugins.includes(s.plugin),
  );
  return (
    <main className="thuis-page wide">
      <PageTitle actions={data.plugins.includes("thuis") ? <Button onClick={() => void syncAgenda()}>{t("thuis.reminders.agendaSync")}</Button> : undefined}>{t("thuis.title")}</PageTitle>
      <div className="thuis-cards">
        {sections.map((s) => (
          <Link key={s.id} to={`/thuis/${s.id}`} className="thuis-card">
            <span className="thuis-card-icon" aria-hidden="true">
              {ICONS[s.id]}
            </span>
            <strong>{t(`thuis.sections.${s.id}` as MessageKey)}</strong>
            <span className="muted">{t("thuis.count", { n: data.counts[s.kind] ?? 0 })}</span>
          </Link>
        ))}
      </div>
      {data.costs && data.costs.month > 0 && <p className="thuis-banner">{t("thuis.costsMonth", { month: money(data.costs.month), year: money(data.costs.year) })}</p>}
      {plugins?.has("weer") && (
        <Suspense fallback={null}>
          <WeerAdvice />
        </Suspense>
      )}
      <h2>{t("thuis.reminders.upcoming")}</h2>
      <ReminderList items={data.reminders} onChanged={load} />
    </main>
  );
}
