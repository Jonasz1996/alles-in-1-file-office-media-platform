// Een tegel maken of wijzigen: bron, maat, indeling (of tijd met reeksen), grafiek en periode.
// Alleen wat de bron kent, staat in de lijsten; de server controleert het nog eens.

import { type JSX, useMemo, useState } from "react";
import { t } from "../i18n";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { Field } from "../ui/Field";
import { type BucketUnit, CHARTS, type Chart, PERIODS, type SourceDef, type Tile } from "./api";
import { label } from "./format";

const BUCKETS: readonly ("auto" | BucketUnit)[] = ["auto", "minute", "hour", "day", "week", "month"];

function newId(): string {
  return Math.random().toString(36).slice(2, 10);
}

export function TileEditor({
  tile,
  sources,
  onClose,
  onSave,
}: {
  tile: Tile | null;
  sources: readonly SourceDef[];
  onClose(): void;
  onSave(tile: Tile): void;
}): JSX.Element {
  const first = sources[0];
  const [title, setTitle] = useState(tile?.title ?? "");
  const [chart, setChart] = useState<Chart>(tile?.chart ?? "bar");
  const [sourceKey, setSourceKey] = useState(tile?.query.source ?? first?.key ?? "");
  const source = useMemo(() => sources.find((s) => s.key === sourceKey) ?? first, [sources, sourceKey, first]);
  const [measure, setMeasure] = useState(tile?.query.measure ?? source?.measures[0]?.key ?? "");
  const [group, setGroup] = useState<string>(tile?.query.group ?? "time");
  const [split, setSplit] = useState<string>(tile?.query.split ?? "");
  const [bucket, setBucket] = useState<"auto" | BucketUnit>(tile?.query.bucket ?? "auto");
  const [limit, setLimit] = useState(tile?.query.limit ?? 12);
  const [compare, setCompare] = useState(tile?.query.compare ?? false);
  const [ownPeriod, setOwnPeriod] = useState(tile?.own_period ?? false);
  const [hours, setHours] = useState<string>(
    tile ? (tile.query.hours == null ? "all" : String(tile.query.hours)) : String(24 * 30),
  );

  const pickSource = (key: string) => {
    const next = sources.find((s) => s.key === key);
    setSourceKey(key);
    if (next && !next.measures.some((m) => m.key === measure)) setMeasure(next.measures[0]?.key ?? "");
    if (next && group !== "time" && group !== "" && !next.dims.some((d) => d.key === group)) setGroup("time");
    if (next && split && !next.dims.some((d) => d.key === split)) setSplit("");
    if (next && hours === "all" && !next.all_time) setHours(String(24 * 30));
  };

  const save = () => {
    if (!source) return;
    const grouped = group === "" ? null : group;
    onSave({
      id: tile?.id ?? newId(),
      title: title.trim(),
      chart,
      x: tile?.x ?? 0,
      y: tile?.y ?? 0,
      w: tile?.w ?? (chart === "kpi" ? 3 : 6),
      h: tile?.h ?? (chart === "kpi" ? 2 : 4),
      own_period: ownPeriod,
      query: {
        source: source.key,
        measure,
        group: grouped,
        split: grouped === "time" && split ? split : null,
        bucket: grouped === "time" ? bucket : "auto",
        limit,
        compare: grouped === null ? compare : false,
        hours: hours === "all" ? null : Number(hours),
        filters: tile?.query.filters ?? {},
      },
    });
  };

  return (
    <Dialog
      title={tile ? t("insights.actions.editTile") : t("insights.actions.addTile")}
      onClose={onClose}
      actions={
        <Button variant="primary" onClick={save} disabled={!source || !measure}>
          {t("insights.editor.save")}
        </Button>
      }
    >
      <div className="ins-editor">
        <Field label={t("insights.editor.title")}>
          {(c) => <input {...c} value={title} maxLength={100} onChange={(e) => setTitle(e.target.value)} data-autofocus />}
        </Field>
        <Field label={t("insights.editor.chart")}>
          {(c) => (
            <select {...c} value={chart} onChange={(e) => setChart(e.target.value as Chart)}>
              {CHARTS.map((k) => (
                <option key={k} value={k}>
                  {t(`insights.charts.${k}`)}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label={t("insights.editor.source")}>
          {(c) => (
            <select {...c} value={source?.key ?? ""} onChange={(e) => pickSource(e.target.value)}>
              {sources.map((s) => (
                <option key={s.key} value={s.key}>
                  {label(s)}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label={t("insights.editor.measure")}>
          {(c) => (
            <select {...c} value={measure} onChange={(e) => setMeasure(e.target.value)}>
              {source?.measures.map((m) => (
                <option key={m.key} value={m.key}>
                  {label(m)}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label={t("insights.editor.group")}>
          {(c) => (
            <select {...c} value={group} onChange={(e) => setGroup(e.target.value)}>
              <option value="">{t("insights.editor.none")}</option>
              {source?.time !== false && <option value="time">{t("insights.editor.time")}</option>}
              {source?.dims.map((d) => (
                <option key={d.key} value={d.key}>
                  {label(d)}
                </option>
              ))}
            </select>
          )}
        </Field>
        {group === "time" && (
          <>
            <Field label={t("insights.editor.split")}>
              {(c) => (
                <select {...c} value={split} onChange={(e) => setSplit(e.target.value)}>
                  <option value="">{t("insights.editor.noSplit")}</option>
                  {source?.dims.map((d) => (
                    <option key={d.key} value={d.key}>
                      {label(d)}
                    </option>
                  ))}
                </select>
              )}
            </Field>
            <Field label={t("insights.editor.bucket")}>
              {(c) => (
                <select {...c} value={bucket} onChange={(e) => setBucket(e.target.value as "auto" | BucketUnit)}>
                  {BUCKETS.map((b) => (
                    <option key={b} value={b}>
                      {t(`insights.editor.${b}`)}
                    </option>
                  ))}
                </select>
              )}
            </Field>
          </>
        )}
        {group !== "" && group !== "time" && (
          <Field label={t("insights.editor.limit")}>
            {(c) => (
              <input
                {...c}
                type="number"
                min={1}
                max={100}
                value={limit}
                onChange={(e) => setLimit(Math.min(100, Math.max(1, Number(e.target.value) || 1)))}
              />
            )}
          </Field>
        )}
        <Field label={t("insights.period.label")}>
          {(c) => (
            <select {...c} value={hours} onChange={(e) => setHours(e.target.value)}>
              {PERIODS.map((p) => (
                <option key={p.key} value={String(p.hours)}>
                  {t(`insights.period.${p.key}` as "insights.period.d30")}
                </option>
              ))}
              {source?.all_time && <option value="all">{t("insights.period.all")}</option>}
            </select>
          )}
        </Field>
        <label className="ins-check">
          <input type="checkbox" checked={ownPeriod} onChange={(e) => setOwnPeriod(e.target.checked)} />
          {t("insights.editor.ownPeriod")}
        </label>
        {group === "" && (
          <label className="ins-check">
            <input type="checkbox" checked={compare} onChange={(e) => setCompare(e.target.checked)} />
            {t("insights.editor.compare")}
          </label>
        )}
      </div>
    </Dialog>
  );
}
