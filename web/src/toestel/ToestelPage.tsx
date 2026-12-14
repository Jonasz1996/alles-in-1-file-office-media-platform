// /toestel-zoeken (plugin toestel-zoeken, docs/toestel-zoeken.md; Jonas 7-12 "find my device +
// integratie android app"): je toestellen met hun laatste plek op een kaart. Per toestel laten
// rinkelen (ook op stil, met een bericht erbij), stoppen, nu zoeken, de route van de laatste uren,
// hernoemen en verwijderen. De Android-app (0.4.0) meldt de plek; live via de gebeurtenissen.
import { type JSX, useCallback, useEffect, useState } from "react";
import { useReloadOn } from "../events";
import { errorText, fmt, t } from "../i18n";
import { Link } from "../links";
import { useQueryParam } from "../router";
import { Button } from "../ui/Button";
import { confirm, prompt } from "../ui/dialogs";
import { EmptyState } from "../ui/EmptyState";
import { MenuButton } from "../ui/Menu";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import {
  type Command,
  type CommandKind,
  type Device,
  getLocations,
  getOverview,
  latestCommand,
  type Location,
  type Overview,
  osmLink,
  placeText,
  type Reach,
  reach,
  removeDevice,
  renameDevice,
  ringing,
  sendCommand,
} from "./api";
import { DeviceMap } from "./DeviceMap";
import "./toestel.css";
import { ToolsTabs } from "../tools/ToolsTabs";

const TRAIL_HOURS = [0, 24, 168] as const;
type TrailHours = (typeof TRAIL_HOURS)[number];

function reachText(r: Reach): string {
  return t(`toestel.reach.${r}`);
}

function problemText(code: string): string {
  if (code === "no_permission" || code === "no_background" || code === "location_off" || code === "no_fix") {
    return t(`toestel.problem.${code}`);
  }
  return t("toestel.problem.unknown", { code });
}

function networkText(value: string): string {
  if (value === "wifi" || value === "mobile" || value === "ethernet" || value === "none") {
    return t(`toestel.network.${value}`);
  }
  return value;
}

function batteryText(d: Device): string | null {
  if (d.battery === null) return null;
  return t(d.charging ? "toestel.batteryCharging" : "toestel.battery", { n: d.battery });
}

function commandLine(c: Command): string {
  return t("toestel.command.line", {
    kind: t(`toestel.command.kind.${c.kind}`),
    status: t(`toestel.command.status.${c.status}`),
    when: fmt.relative(c.done_at ?? c.delivered_at ?? c.created_at),
  });
}

export default function ToestelPage(): JSX.Element {
  const [overview, setOverview] = useState<Overview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [chosen, setChosen] = useQueryParam("toestel");
  const [hours, setHours] = useState<TrailHours>(0);
  const [trail, setTrail] = useState<Location[]>([]);
  const [busy, setBusy] = useState<CommandKind | null>(null);
  const [, setTick] = useState(0);

  const load = useCallback(async () => {
    try {
      setOverview(await getOverview());
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);
  useReloadOn((e) => e.type === "toestel", () => void load(), 300);
  // "3 minuten geleden" blijft kloppen
  useEffect(() => {
    const id = setInterval(() => setTick((n) => n + 1), 30_000);
    return () => clearInterval(id);
  }, []);

  const devices = overview?.devices ?? [];
  const device = devices.find((d) => d.id === chosen) ?? devices[0] ?? null;
  const lastAt = device?.last?.at ?? "";

  useEffect(() => {
    if (!device || hours === 0) {
      setTrail([]);
      return;
    }
    let gone = false;
    getLocations(device.id, hours).then(
      (rows) => {
        if (!gone) setTrail(rows);
      },
      () => {
        if (!gone) setTrail([]);
      },
    );
    return () => {
      gone = true;
    };
    // Opnieuw bij een nieuwe plek (lastAt)
  }, [device?.id, hours, lastAt]);

  const run = async (d: Device, kind: CommandKind, message = "") => {
    setBusy(kind);
    try {
      await sendCommand(d.id, kind, message);
      toast(t("toestel.actions.sent"), { kind: "ok" });
      await load();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(null);
    }
  };

  const withMessage = async (d: Device) => {
    const text = await prompt({
      title: t("toestel.actions.messageTitle"),
      label: t("toestel.actions.messageLabel"),
      confirm: t("toestel.actions.messageGo"),
    });
    if (text !== null) await run(d, "ring", text);
  };

  const rename = async (d: Device) => {
    const name = await prompt({
      title: t("toestel.actions.renameTitle"),
      label: t("toestel.actions.renameLabel"),
      initial: d.name,
      confirm: t("common.save"),
    });
    if (name === null || !name.trim()) return;
    try {
      await renameDevice(d.id, name);
      await load();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  };

  const remove = async (d: Device) => {
    const ok = await confirm({
      title: t("toestel.actions.removeTitle", { name: d.name }),
      message: t("toestel.actions.removeBody"),
      confirm: t("toestel.actions.removeGo"),
      danger: true,
    });
    if (!ok) return;
    try {
      await removeDevice(d.id);
      toast(t("toestel.actions.removed"), { kind: "ok" });
      setChosen(null, { replace: true });
      await load();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  };

  return (
    <main className="wide tz-page">
      <PageTitle>{t("toestel.title")}</PageTitle>
      <ToolsTabs current="toestel" />
      <p className="tz-intro">{t("toestel.intro")}</p>
      {error && (
        <p className="tz-error" role="alert">
          {error}
        </p>
      )}
      {!overview && !error && <Spinner />}
      {overview && devices.length === 0 && (
        <EmptyState
          icon="search"
          title={t("toestel.setup.title")}
          action={
            <Link className="btn" to="/apps">
              {t("toestel.setup.apps")}
            </Link>
          }
        >
          <p>{t("toestel.setup.body")}</p>
        </EmptyState>
      )}
      {overview && device && (
        <div className="tz-layout">
          <ul className="tz-devices" aria-label={t("toestel.list.label")}>
            {devices.map((d) => {
              const r = reach(d);
              return (
                <li key={d.id}>
                  <button
                    type="button"
                    className="tz-device"
                    aria-pressed={d.id === device.id}
                    onClick={() => setChosen(d.id, { replace: true })}
                  >
                    <span className="tz-device-name">{d.name}</span>
                    <span className={`tz-reach tz-reach-${r}`}>{reachText(r)}</span>
                    <span className="tz-device-meta">
                      {d.last_seen_at ? t("toestel.seen", { when: fmt.relative(d.last_seen_at) }) : t("toestel.seenNever")}
                    </span>
                    {batteryText(d) && <span className="tz-device-meta">{batteryText(d)}</span>}
                  </button>
                </li>
              );
            })}
          </ul>
          <section className="tz-detail" aria-labelledby="tz-name">
            <div className="tz-head">
              <h2 id="tz-name">{device.name}</h2>
              <MenuButton
                label={t("toestel.actions.more", { name: device.name })}
                icon="more"
                items={[
                  { id: "rename", label: t("toestel.actions.rename"), icon: "rename", onSelect: () => void rename(device) },
                  {
                    id: "remove",
                    label: t("toestel.actions.remove"),
                    icon: "trash",
                    danger: true,
                    separatorBefore: true,
                    onSelect: () => void remove(device),
                  },
                ]}
              />
            </div>
            <p className="tz-where">
              {device.last ? (
                <>
                  <strong>{placeText(device.place) || t("toestel.noPlace")}</strong>
                  {" · "}
                  {t("toestel.at", { when: fmt.relative(device.last.at) })}
                  {device.last.accuracy !== null && (
                    <>
                      {" · "}
                      {t("toestel.accuracy", { m: Math.round(device.last.accuracy) })}
                    </>
                  )}
                </>
              ) : (
                t("toestel.map.noLocation")
              )}
            </p>
            {device.problem && <p className="tz-warning">{problemText(device.problem)}</p>}
            <div className="tz-actions">
              {ringing(device) ? (
                <Button
                  variant="primary"
                  icon="bell"
                  busy={busy === "stop"}
                  disabled={!device.enabled}
                  onClick={() => void run(device, "stop")}
                >
                  {t("toestel.actions.stop")}
                </Button>
              ) : (
                <Button
                  variant="primary"
                  icon="bell"
                  busy={busy === "ring"}
                  disabled={!device.enabled}
                  onClick={() => void run(device, "ring")}
                >
                  {t("toestel.actions.ring")}
                </Button>
              )}
              <Button
                icon="search"
                busy={busy === "locate"}
                disabled={!device.enabled}
                onClick={() => void run(device, "locate")}
              >
                {t("toestel.actions.locate")}
              </Button>
              <Button icon="comment" disabled={!device.enabled} onClick={() => void withMessage(device)}>
                {t("toestel.actions.message")}
              </Button>
              <label className="tz-trail-pick">
                <span>{t("toestel.trail.label")}</span>
                <select value={hours} onChange={(e) => setHours(Number(e.target.value) as TrailHours)}>
                  <option value={0}>{t("toestel.trail.none")}</option>
                  <option value={24}>{t("toestel.trail.day")}</option>
                  <option value={168}>{t("toestel.trail.week")}</option>
                </select>
              </label>
              {device.last && (
                <a className="tz-osm" href={osmLink(device.last.lat, device.last.lon)} target="_blank" rel="noopener noreferrer">
                  {t("toestel.actions.osm")}
                </a>
              )}
            </div>
            <p className="tz-status" aria-live="polite">
              {latestCommand(device) && <span>{commandLine(latestCommand(device) as Command)}</span>}
              {latestCommand(device)?.detail && <span> — {latestCommand(device)?.detail}</span>}
            </p>
            <p className="tz-hint">
              {!device.enabled
                ? t("toestel.wait.off")
                : device.online
                  ? t("toestel.wait.direct")
                  : t("toestel.wait.later", { n: device.interval_min ?? 15 })}
            </p>
            <DeviceMap
              trail={trail}
              here={device.last ? { lat: device.last.lat, lon: device.last.lon, accuracy: device.last.accuracy } : null}
              tiles={overview.tiles}
              attribution={overview.attribution}
              label={t("toestel.map.label", { name: device.name })}
              focusKey={`${device.id}|${lastAt}|${hours}|${trail.length}`}
            />
            {hours > 0 && <p className="tz-hint">{t("toestel.trail.points", { n: trail.length })}</p>}
            <h3 className="tz-facts-title">{t("toestel.facts.title")}</h3>
            <dl className="tz-facts">
              {device.model && (
                <>
                  <dt>{t("toestel.facts.model")}</dt>
                  <dd>{device.model}</dd>
                </>
              )}
              {device.os && (
                <>
                  <dt>{t("toestel.facts.os")}</dt>
                  <dd>{device.os}</dd>
                </>
              )}
              {device.app_version && (
                <>
                  <dt>{t("toestel.facts.app")}</dt>
                  <dd>{device.app_version}</dd>
                </>
              )}
              {device.network && (
                <>
                  <dt>{t("toestel.facts.network")}</dt>
                  <dd>{networkText(device.network)}</dd>
                </>
              )}
              {device.interval_min !== null && (
                <>
                  <dt>{t("toestel.facts.interval")}</dt>
                  <dd>{t("toestel.facts.every", { n: device.interval_min })}</dd>
                </>
              )}
              <dt>{t("toestel.facts.added")}</dt>
              <dd>{fmt.dateTime(device.created_at)}</dd>
            </dl>
            <p className="tz-hint">
              {overview.keep_days > 0 ? t("toestel.keep", { n: overview.keep_days }) : t("toestel.keepAll")}
            </p>
          </section>
        </div>
      )}
    </main>
  );
}
