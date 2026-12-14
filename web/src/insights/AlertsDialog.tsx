// Drempels van Inzichten (alleen de beheerder): per regel een meting, hoe, over hoeveel minuten
// en boven of onder welke waarde. Overschreden = een melding in het belletje van elke beheerder,
// en nog een als het weer normaal is (app/insights/alerts.py).

import { type JSX, useEffect, useState } from "react";
import { errorText, t } from "../i18n";
import { Button, IconButton } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import { insightsApi, type Rule, type SourceDef } from "./api";
import { label, value } from "./format";

export function AlertsDialog({ system, onClose }: { system: SourceDef | undefined; onClose(): void }): JSX.Element {
  const [rules, setRules] = useState<Rule[] | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    insightsApi.alerts().then(
      (a) => setRules(a.rules),
      (e) => toast(errorText(e), { kind: "error" }),
    );
  }, []);

  const set = (i: number, patch: Partial<Rule>) =>
    setRules((rs) => rs && rs.map((r, j) => (j === i ? { ...r, ...patch } : r)));

  const add = () =>
    setRules((rs) => [
      ...(rs ?? []),
      {
        id: Math.random().toString(36).slice(2, 10),
        name: t("insights.alerts.newRule"),
        metric: system?.measures[0]?.key ?? "cpu_pct",
        how: "avg",
        op: ">",
        threshold: 90,
        minutes: 10,
        enabled: true,
      },
    ]);

  const save = async () => {
    if (!rules) return;
    setBusy(true);
    try {
      await insightsApi.saveAlerts(rules);
      toast(t("insights.saved"));
      onClose();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog
      title={t("insights.alerts.title")}
      size="l"
      onClose={onClose}
      actions={
        <>
          <Button icon="new-folder" onClick={add} disabled={!rules}>
            {t("insights.alerts.add")}
          </Button>
          <Button variant="primary" onClick={save} busy={busy} disabled={!rules}>
            {t("insights.editor.save")}
          </Button>
        </>
      }
    >
      <p className="muted">{t("insights.alerts.intro")}</p>
      {!rules ? (
        <Spinner />
      ) : (
        <table className="ins-rules">
          <thead>
            <tr>
              <th scope="col">{t("insights.alerts.on")}</th>
              <th scope="col">{t("insights.editor.name")}</th>
              <th scope="col">{t("insights.alerts.metric")}</th>
              <th scope="col">{t("insights.alerts.how")}</th>
              <th scope="col">{t("insights.alerts.threshold")}</th>
              <th scope="col">{t("insights.alerts.minutes")}</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {rules.map((r, i) => (
              <tr key={r.id}>
                <td>
                  <input
                    type="checkbox"
                    checked={r.enabled}
                    aria-label={t("insights.alerts.on")}
                    onChange={(e) => set(i, { enabled: e.target.checked })}
                  />
                </td>
                <td>
                  <input value={r.name} maxLength={100} aria-label={t("insights.editor.name")} onChange={(e) => set(i, { name: e.target.value })} />
                </td>
                <td>
                  <select value={r.metric} aria-label={t("insights.alerts.metric")} onChange={(e) => set(i, { metric: e.target.value })}>
                    {system?.measures.map((m) => (
                      <option key={m.key} value={m.key}>
                        {label(m)}
                      </option>
                    ))}
                  </select>
                </td>
                <td>
                  <select value={r.how} aria-label={t("insights.alerts.how")} onChange={(e) => set(i, { how: e.target.value as Rule["how"] })}>
                    <option value="avg">{t("insights.alerts.avg")}</option>
                    <option value="max">{t("insights.alerts.max")}</option>
                    <option value="min">{t("insights.alerts.min")}</option>
                  </select>
                </td>
                <td className="ins-rules-threshold">
                  <select value={r.op} aria-label={t("insights.alerts.op")} onChange={(e) => set(i, { op: e.target.value as Rule["op"] })}>
                    <option value=">">{t("insights.alerts.above")}</option>
                    <option value="<">{t("insights.alerts.below")}</option>
                  </select>
                  <input
                    type="number"
                    value={r.threshold}
                    aria-label={t("insights.alerts.threshold")}
                    onChange={(e) => set(i, { threshold: Number(e.target.value) })}
                  />
                  <small className="muted">
                    {value(r.threshold, system?.measures.find((m) => m.key === r.metric)?.unit ?? "count")}
                  </small>
                </td>
                <td>
                  <input
                    type="number"
                    min={1}
                    max={1440}
                    value={r.minutes}
                    aria-label={t("insights.alerts.minutes")}
                    onChange={(e) => set(i, { minutes: Math.min(1440, Math.max(1, Number(e.target.value) || 1)) })}
                  />
                </td>
                <td>
                  <IconButton
                    icon="trash"
                    label={t("insights.alerts.remove")}
                    onClick={() => setRules((rs) => rs && rs.filter((_, j) => j !== i))}
                  />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Dialog>
  );
}
