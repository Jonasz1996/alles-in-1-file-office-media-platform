// Opnames beheren op /camera (Jonas 8-12, opnemer 1.2.0; docs/camera.md): per dag de stukken
// opname met afspelen, downloaden en naar Bestanden kopiëren, en voor de beheerder vastzetten (de
// opnemer ruimt het dan niet op) en verwijderen. Daaronder een eigen stuk kiezen (van/tot) en de
// lijst van alle dagen met wat ze innemen. Bovenaan schijfgebruik en bewaartijd van de camera.

import { type FormEvent, type JSX, useState } from "react";
import { FolderPicker } from "../FolderPicker";
import { errorText, fmt, loadAreas, t } from "../i18n";
import { bcp47 } from "../i18n/locale";
import { Button, IconButton } from "../ui/Button";
import { confirm } from "../ui/dialogs";
import { Icon } from "../ui/Icon";
import { toast } from "../ui/toast";
import {
  type Camera,
  type CameraList,
  clipUrl,
  copyClip,
  type Day,
  days as byDay,
  deleteRange,
  hours as loadHours,
  pin as pinRange,
  pinsIn,
  runs as runsOf,
  type Timeline,
  timeOn,
  unpin,
} from "./api";

interface Period {
  start: number;
  end: number;
}

/** "2 min", "1 u 05 min" (nl) of "1 h 05 min" (en). */
function length(seconds: number): string {
  const total = Math.max(1, Math.round(seconds / 60));
  const h = Math.floor(total / 60);
  const m = total % 60;
  return h ? t("camera.recordings.hm", { h, m: String(m).padStart(2, "0") }) : t("camera.recordings.m", { m });
}

/** "14:58 – 15:10"; binnen dezelfde minuut met seconden ("14:58:10 – 14:58:14"). */
function span(p: Period): string {
  let from = fmt.time(p.start * 1000);
  let to = fmt.time(p.end * 1000);
  if (from === to) {
    const f = new Intl.DateTimeFormat(bcp47(), { timeStyle: "medium" });
    from = f.format(p.start * 1000);
    to = f.format(p.end * 1000);
  }
  return t("camera.recordings.span", { from, to });
}

function Usage({ list, cam }: { list: CameraList; cam: Camera }): JSX.Element {
  const size = fmt.bytes(cam.bytes ?? 0);
  return (
    <p className="muted camera-usage">
      {cam.retention_days
        ? t("camera.recordings.usage", { size, n: cam.retention_days })
        : t("camera.recordings.usageOnly", { size })}
      {list.disk
        ? ` · ${t("camera.recordings.disk", { free: fmt.bytes(list.disk.free), total: fmt.bytes(list.disk.total) })}`
        : ""}
    </p>
  );
}

/** Wat je met een stuk kunt doen: afspelen, downloaden, naar Bestanden; de beheerder ook
 * vastzetten/losmaken en verwijderen. */
function Actions({
  list,
  cam,
  period,
  pinned,
  admin,
  onPlay,
  onCopy,
  onPin,
  onDelete,
}: {
  list: CameraList;
  cam: Camera;
  period: Period;
  pinned: boolean;
  admin: boolean;
  onPlay?: () => void;
  onCopy: () => void;
  onPin: () => void;
  onDelete: () => void;
}): JSX.Element {
  const label = span(period);
  return (
    <span className="camera-run-actions">
      {onPlay && <IconButton icon="play" label={t("camera.recordings.play", { span: label })} onClick={onPlay} />}
      <a
        className="icon-button"
        href={clipUrl(list.key, cam.id, period.start, period.end, true)}
        download
        aria-label={t("camera.recordings.download", { span: label })}
        title={t("camera.recordings.download", { span: label })}
      >
        <Icon name="download" size={20} />
      </a>
      <IconButton icon="folder" label={t("camera.recordings.copy", { span: label })} onClick={onCopy} />
      {admin && (
        <IconButton
          icon="lock"
          pressed={pinned}
          label={pinned ? t("camera.recordings.unpin", { span: label }) : t("camera.recordings.pin", { span: label })}
          onClick={onPin}
        />
      )}
      {admin && <IconButton icon="trash" label={t("camera.recordings.delete", { span: label })} onClick={onDelete} />}
    </span>
  );
}

function DayList({
  list,
  cam,
  admin,
  current,
  onOpen,
  onDelete,
}: {
  list: CameraList;
  cam: Camera;
  admin: boolean;
  current: number;
  onOpen: (day: number) => void;
  onDelete: (d: Day) => Promise<boolean>;
}): JSX.Element {
  const [rows, setRows] = useState<Day[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = () =>
    loadHours(cam.id).then(
      (h) => {
        setRows(byDay(h.hours));
        setError(null);
      },
      (e: unknown) => setError(errorText(e)),
    );
  return (
    <details
      className="camera-days"
      onToggle={(e) => {
        if ((e.currentTarget as HTMLDetailsElement).open) void load();
      }}
    >
      <summary>{t("camera.recordings.days")}</summary>
      {error && <p role="alert">{error}</p>}
      {rows === null && !error && <p className="muted">{t("common.loading")}</p>}
      {rows && rows.length === 0 && <p className="muted">{t("camera.recordings.noDays")}</p>}
      {rows && rows.length > 0 && (
        <ul className="camera-runs">
          {rows.map((d) => (
            <li key={d.start} aria-current={d.start === current ? "date" : undefined}>
              <span className="camera-run-when">{fmt.date(d.start * 1000)}</span>
              <span className="muted">
                {t("camera.recordings.dayFacts", { length: length(d.seconds), size: fmt.bytes(d.bytes) })}
                {d.events > 0 ? ` · ${t("camera.recordings.events", { n: d.events })}` : ""}
              </span>
              <span className="camera-run-actions">
                <Button variant="ghost" onClick={() => onOpen(d.start)}>
                  {t("camera.recordings.open")}
                </Button>
                {admin && list.manage && (
                  <IconButton
                    icon="trash"
                    label={t("camera.recordings.deleteDay", { day: fmt.date(d.start * 1000) })}
                    onClick={() =>
                      void onDelete(d).then((done) => {
                        if (done) void load();
                      })
                    }
                  />
                )}
              </span>
            </li>
          ))}
        </ul>
      )}
    </details>
  );
}

export function Recordings({
  list,
  cam,
  from,
  data,
  admin,
  onPlay,
  onChanged,
  onOpenDay,
}: {
  list: CameraList;
  cam: Camera;
  /** Middernacht van de dag die open staat */
  from: number;
  data: Timeline;
  admin: boolean;
  onPlay: (at: number) => void;
  onChanged: () => void;
  onOpenDay: (day: number) => void;
}): JSX.Element {
  const [copying, setCopying] = useState<Period | null>(null);
  const [own, setOwn] = useState({ from: "", to: "" });
  const runs = runsOf(data.segments);

  const copy = async (p: Period, folderId: string) => {
    setCopying(null);
    try {
      const { name } = await copyClip(cam.id, p.start, p.end, folderId);
      toast(t("camera.recordings.copyQueued", { name }));
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  };

  // De mappenkiezer spreekt de taal van Bestanden (gebied browser): eerst laden
  const startCopy = (p: Period) => {
    loadAreas(["browser"]).then(
      () => setCopying(p),
      (e: unknown) => toast(errorText(e), { kind: "error" }),
    );
  };

  const togglePin = async (p: Period) => {
    const pins = pinsIn(data.pins, p.start, p.end);
    try {
      if (pins.length > 0) {
        for (const x of pins) await unpin(cam.id, x.id);
        toast(t("camera.recordings.unpinned"));
      } else {
        await pinRange(cam.id, p.start, p.end);
        toast(t("camera.recordings.pinned"));
      }
      onChanged();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  };

  const remove = async (p: Period, what: string): Promise<boolean> => {
    const ok = await confirm({
      title: t("camera.recordings.deleteTitle"),
      message: t("camera.recordings.deleteText", { what }),
      confirm: t("camera.recordings.deleteConfirm"),
      danger: true,
    });
    if (!ok) return false;
    try {
      const out = await deleteRange(cam.id, p.start, p.end);
      const kept = out.pinned > 0 ? ` ${t("camera.recordings.keptPinned", { n: out.pinned })}` : "";
      toast(t("camera.recordings.deleted", { n: out.deleted, size: fmt.bytes(out.bytes) }) + kept);
      onChanged();
      return true;
    } catch (e) {
      toast(errorText(e), { kind: "error" });
      return false;
    }
  };

  const start = timeOn(from, own.from);
  const end = timeOn(from, own.to);
  const chosen = start !== null && end !== null && end > start ? { start, end } : null;
  const submitOwn = (e: FormEvent) => {
    e.preventDefault();
    if (chosen) onPlay(chosen.start);
  };

  return (
    <section className="camera-recordings" aria-labelledby="camera-recordings-title">
      <h2 id="camera-recordings-title">{t("camera.recordings.title")}</h2>
      <Usage list={list} cam={cam} />
      {!list.manage ? (
        <p className="muted">{t("camera.recordings.old")}</p>
      ) : (
        <>
          {runs.length === 0 ? (
            <p className="muted">{t("camera.recordings.none")}</p>
          ) : (
            <ul className="camera-runs">
              {runs.map((r) => {
                const pinned = pinsIn(data.pins, r.start, r.end).length > 0;
                return (
                  <li key={r.start}>
                    <span className="camera-run-when">{span(r)}</span>
                    <span className="muted">
                      {t("camera.recordings.runFacts", { length: length(r.end - r.start), size: fmt.bytes(r.size) })}
                    </span>
                    {pinned && <span className="camera-badge pin">{t("camera.recordings.pinnedBadge")}</span>}
                    <Actions
                      list={list}
                      cam={cam}
                      period={r}
                      pinned={pinned}
                      admin={admin}
                      onPlay={() => onPlay(r.start)}
                      onCopy={() => startCopy(r)}
                      onPin={() => void togglePin(r)}
                      onDelete={() => void remove(r, span(r))}
                    />
                  </li>
                );
              })}
            </ul>
          )}
          <details className="camera-own">
            <summary>{t("camera.recordings.own")}</summary>
            <form className="camera-own-form" onSubmit={submitOwn}>
              <label>
                {t("camera.recordings.from")}{" "}
                <input type="time" value={own.from} onChange={(e) => setOwn({ ...own, from: e.target.value })} />
              </label>
              <label>
                {t("camera.recordings.to")}{" "}
                <input type="time" value={own.to} onChange={(e) => setOwn({ ...own, to: e.target.value })} />
              </label>
              {own.from && own.to && !chosen && <span role="alert">{t("camera.recordings.badPeriod")}</span>}
              {chosen && (
                <Actions
                  list={list}
                  cam={cam}
                  period={chosen}
                  pinned={pinsIn(data.pins, chosen.start, chosen.end).length > 0}
                  admin={admin}
                  onPlay={() => onPlay(chosen.start)}
                  onCopy={() => startCopy(chosen)}
                  onPin={() => void togglePin(chosen)}
                  onDelete={() => void remove(chosen, span(chosen))}
                />
              )}
            </form>
          </details>
          <DayList
            list={list}
            cam={cam}
            admin={admin}
            current={from}
            onOpen={onOpenDay}
            onDelete={(d) => remove({ start: d.start, end: d.end }, fmt.date(d.start * 1000))}
          />
        </>
      )}
      {copying && (
        <FolderPicker
          title={t("camera.recordings.copyTitle", { span: span(copying) })}
          action={t("camera.recordings.copyHere")}
          startId={null}
          onPick={(id) => void copy(copying, id)}
          onClose={() => setCopying(null)}
        />
      )}
    </section>
  );
}
