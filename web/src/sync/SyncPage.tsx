// /sync (plugin sync, docs/synchroniseren.md): het tabblad Synchroniseren in Bestanden, de
// vervanger van Syncthing. Voor Syncthing is het platform een gewoon apparaat: hier staan het eigen
// apparaat-ID (met QR-code), je mappen en apparaten, wat een apparaat aanbiedt of vraagt, en de
// conflictkopieën. De motor schrijft zijn stand elke 3 s weg, dus deze pagina vraagt hem elke 3 s
// op (niet als het tabblad verborgen is). Een eigen chunk: alleen als de plugin aan staat.

import { type ChangeEvent, type FormEvent, type JSX, useEffect, useState } from "react";
import { usePolling } from "../admin/usePolling";
import { api } from "../api";
import { useCurrentUser } from "../currentUser";
import { FolderPicker } from "../FolderPicker";
import { errorText, fmt, t } from "../i18n";
import { Link, nodeHref } from "../links";
import { SharedTabs } from "../shares/SharedTabs";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { confirm } from "../ui/dialogs";
import { EmptyState } from "../ui/EmptyState";
import { Field } from "../ui/Field";
import { Icon } from "../ui/Icon";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import "./sync.css";

const API = "/api/v1/sync";
const DEFAULT_PORT = 22000;
type FolderType = "sendreceive" | "sendonly" | "receiveonly";
const TYPES: FolderType[] = ["sendreceive", "sendonly", "receiveonly"];
type Order = "random" | "alphabetic" | "smallestFirst" | "largestFirst" | "oldestFirst" | "newestFirst";
const ORDERS: Order[] = ["random", "alphabetic", "smallestFirst", "largestFirst", "oldestFirst", "newestFirst"];
type Tone = "ok" | "busy" | "warn" | "error" | "muted";

interface Connection {
  address: string;
  inbound: boolean;
  device_name: string;
  client: string;
  since: number;
  in: number;
  out: number;
  rate_in: number;
  rate_out: number;
}

interface Device {
  id: string;
  device_id: string;
  name: string;
  addresses: string[];
  paused: boolean;
  auto_accept: boolean;
  connection: Connection | null;
  last_seen: string | null;
  last_address: string | null;
  dial_error: string | null;
  /** Per map-ID: hoeveel procent dit apparaat heeft */
  completion: Record<string, number>;
}

interface Counts {
  files: number;
  dirs: number;
  bytes: number;
}

interface Summary {
  global: Counts & { deleted: number };
  local: Counts;
  need: { items: number; bytes: number; deletes: number };
  local_changes: number;
  completion: Record<string, number>;
  remote_need: Record<string, number>;
}

interface FolderStatus {
  state: "idle" | "scanning" | "syncing" | "error" | "paused";
  error: string;
  errors: { name: string; error: string }[];
  error_count: number;
  summary: Summary;
  need: { name: string; size: number; deleted: boolean; dir: boolean }[];
  last_scan: number | null;
  last_pull: number | null;
  current: { name: string; done: number; total: number } | null;
  scanned: boolean;
}

interface Folder {
  id: string;
  folder_id: string;
  label: string;
  node_id: string | null;
  path: string | null;
  type: FolderType;
  devices: string[];
  paused: boolean;
  rescan_s: number;
  ignore_delete: boolean;
  ignore: string;
  max_conflicts: number;
  order: Order;
  status: FolderStatus | null;
}

interface PendingDevice {
  device_id: string;
  name: string;
  address: string;
  client: string;
  time: number;
}

interface PendingFolder {
  device_id: string;
  device_name: string;
  folder_id: string;
  label: string;
  time: number | null;
  existing: string | null;
}

interface Overview {
  running: boolean;
  node: string | null;
  device_id: string;
  name: string;
  port: number;
  listen_error: string;
  addresses: string[];
  devices: Device[];
  folders: Folder[];
  pending_devices: PendingDevice[];
  pending_folders: PendingFolder[];
  nearby: string[];
  is_admin: boolean;
}

interface Conflict {
  folder: string;
  label: string;
  name: string;
  node_id: string;
  parent_id: string | null;
  size: number;
  modified: string;
}

interface Change {
  name: string;
  deleted: boolean;
  dir: boolean;
  size: number;
  modified: string;
  by: string;
  by_platform: boolean;
  node_id: string | null;
  parent_id: string | null;
}

type Form =
  | { kind: "device"; device: Device | null; preset?: { device_id: string; name?: string } }
  | { kind: "folder"; folder: Folder | null; accept?: PendingFolder }
  | { kind: "changes"; folder: Folder };

export default function SyncPage(): JSX.Element {
  return (
    <main className="wide sync">
      <PageTitle>{t("sync.title")}</PageTitle>
      <SharedTabs current="sync" />
      <Overview />
    </main>
  );
}

/** 0,996 → "99%": nooit 100 % tonen zolang er nog iets ontbreekt. */
function percent(fraction: number): string {
  return fmt.percent(Math.max(0, Math.min(1, Math.floor(fraction * 100) / 100)));
}

function shortId(deviceId: string): string {
  return deviceId.slice(0, 7);
}

/** "2 bestanden, 1 map, 2,9 MB" */
function counts(c: Counts): string {
  return `${t("sync.files", { n: c.files })}, ${t("sync.dirs", { n: c.dirs })}, ${fmt.bytes(c.bytes)}`;
}

function lineCount(text: string): number {
  return text.split("\n").filter((l) => l.trim() && !l.trim().startsWith("//")).length;
}

function folderState(f: Folder, running: boolean): { text: string; tone: Tone } {
  const s = f.status;
  if (f.paused) return { text: t("sync.state.paused"), tone: "muted" };
  if (!running || !s) return { text: t("sync.state.unknown"), tone: "muted" };
  if (s.state === "error" || s.error) return { text: t("sync.state.error"), tone: "error" };
  if (s.state === "scanning") return { text: t("sync.state.scanning"), tone: "busy" };
  if (!s.scanned) return { text: t("sync.state.waiting"), tone: "busy" };
  const need = s.summary.need;
  if (s.state === "syncing") {
    const total = s.summary.global.bytes;
    if (total <= 0) return { text: t("sync.state.syncing"), tone: "busy" };
    return { text: t("sync.state.syncingPct", { pct: percent((total - need.bytes) / total) }), tone: "busy" };
  }
  if (need.items + need.deletes > 0 || s.error_count > 0) return { text: t("sync.state.outOfSync"), tone: "warn" };
  if (f.type === "receiveonly" && s.summary.local_changes > 0) {
    return { text: t("sync.state.localChanges"), tone: "warn" };
  }
  return { text: t("sync.state.idle"), tone: "ok" };
}

/** Hoeveel procent een apparaat heeft van al zijn mappen, gewogen naar de grootte. */
function deviceCompletion(d: Device, folders: Folder[]): number | null {
  let weight = 0;
  let sum = 0;
  let plain = 0;
  let count = 0;
  for (const f of folders) {
    const pct = d.completion[f.folder_id];
    if (pct === undefined || !f.devices.includes(d.device_id)) continue;
    const bytes = f.status?.summary.global.bytes ?? 0;
    weight += bytes;
    sum += bytes * pct;
    plain += pct;
    count++;
  }
  if (!count) return null;
  return weight > 0 ? sum / weight : plain / count;
}

function deviceState(d: Device, folders: Folder[], running: boolean): { text: string; tone: Tone } {
  if (d.paused) return { text: t("sync.state.paused"), tone: "muted" };
  if (!running) return { text: t("sync.state.unknown"), tone: "muted" };
  if (!d.connection) return { text: t("sync.disconnected"), tone: d.dial_error ? "warn" : "muted" };
  const pct = deviceCompletion(d, folders);
  if (pct !== null && pct < 100) return { text: t("sync.syncingDevice", { pct: percent(pct / 100) }), tone: "busy" };
  return { text: t("sync.upToDate"), tone: "ok" };
}

function Overview(): JSX.Element {
  const polled = usePolling(() => api.request<Overview>("GET", API), 3000);
  const conflicts = usePolling(() => api.request<Conflict[]>("GET", `${API}/conflicts`), 30_000);
  const [form, setForm] = useState<Form | null>(null);
  const ov = polled.data;

  async function run(action: () => Promise<unknown>, done?: string): Promise<void> {
    try {
      await action();
      if (done) toast(done);
      await polled.reload();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  if (!ov) {
    return polled.error ? <p role="alert">{errorText(polled.error)}</p> : <Spinner />;
  }
  const names = new Map(ov.devices.map((d) => [d.device_id, d.name]));

  async function acceptFolder(p: PendingFolder): Promise<void> {
    if (!p.existing) {
      setForm({ kind: "folder", folder: null, accept: p });
      return;
    }
    await run(
      () =>
        api.request("POST", `${API}/pending/folders/accept`, {
          device_id: p.device_id,
          folder_id: p.folder_id,
          label: p.label,
        }),
      t("sync.saved"),
    );
  }

  return (
    <>
      <p className="muted">{t("sync.intro")}</p>
      {!ov.running && (
        <p role="status" className="sync-notice">
          <Spinner /> {t("sync.starting")}
        </p>
      )}
      {ov.running && ov.listen_error && (
        <p role="alert" className="sync-error">
          {t("sync.listenError", { port: ov.port || DEFAULT_PORT, error: ov.listen_error })}
        </p>
      )}

      {ov.pending_devices.map((p) => (
        <div key={p.device_id} className="sync-notice" role="status">
          <span>
            <strong>{t("sync.pendingDevice", { name: p.name || shortId(p.device_id) })}</strong>
            <span className="muted sync-id">
              {t("sync.pendingDeviceText", { id: p.device_id, address: p.address, client: p.client })}
            </span>
          </span>
          <span className="sync-actions">
            <Button
              variant="primary"
              icon="link"
              onClick={() => setForm({ kind: "device", device: null, preset: { device_id: p.device_id, name: p.name } })}
            >
              {t("sync.addDevice")}
            </Button>
            <Button
              variant="ghost"
              onClick={() =>
                void run(
                  () => api.request("POST", `${API}/pending/devices/ignore`, { device_id: p.device_id }),
                  t("sync.ignored"),
                )
              }
            >
              {t("sync.ignore")}
            </Button>
          </span>
        </div>
      ))}
      {ov.pending_folders.map((p) => (
        <div key={`${p.device_id}/${p.folder_id}`} className="sync-notice" role="status">
          <span>
            <strong>{t("sync.pendingFolder", { device: p.device_name, label: p.label })}</strong>
            <span className="muted">
              {t("sync.folderId")}: <code>{p.folder_id}</code>
              {p.existing ? ` · ${t("sync.pendingFolderExisting", { device: p.device_name })}` : ""}
            </span>
          </span>
          <span className="sync-actions">
            <Button variant="primary" icon="folder" onClick={() => void acceptFolder(p)}>
              {p.existing ? t("sync.share") : t("sync.accept")}
            </Button>
            <Button
              variant="ghost"
              onClick={() =>
                void run(
                  () =>
                    api.request("POST", `${API}/pending/folders/ignore`, {
                      device_id: p.device_id,
                      folder_id: p.folder_id,
                    }),
                  t("sync.ignored"),
                )
              }
            >
              {t("sync.ignore")}
            </Button>
          </span>
        </div>
      ))}

      <div className="sync-grid">
        <section className="sync-col" aria-labelledby="sync-folders">
          <h2 id="sync-folders">{t("sync.folders")}</h2>
          {ov.folders.length === 0 && (
            <EmptyState icon="folder" title={t("sync.noFolders")}>
              <p>{t("sync.noFoldersText")}</p>
            </EmptyState>
          )}
          {ov.folders.map((f) => (
            <FolderCard
              key={f.id}
              f={f}
              running={ov.running}
              names={names}
              run={run}
              onEdit={() => setForm({ kind: "folder", folder: f })}
              onChanges={() => setForm({ kind: "changes", folder: f })}
            />
          ))}
          <p>
            <Button icon="new-folder" onClick={() => setForm({ kind: "folder", folder: null })}>
              {t("sync.addFolder")}
            </Button>
          </p>
        </section>
        <section className="sync-col" aria-labelledby="sync-devices">
          <h2 id="sync-this">{t("sync.thisDevice")}</h2>
          <ThisDevice ov={ov} />
          <h2 id="sync-devices">{t("sync.devices")}</h2>
          {ov.devices.length === 0 && (
            <EmptyState icon="link" title={t("sync.noDevices")}>
              <p>{t("sync.noDevicesText")}</p>
            </EmptyState>
          )}
          {ov.devices.map((d) => (
            <DeviceCard
              key={d.id}
              d={d}
              folders={ov.folders}
              running={ov.running}
              run={run}
              onEdit={() => setForm({ kind: "device", device: d })}
            />
          ))}
          <p>
            <Button icon="link" onClick={() => setForm({ kind: "device", device: null })}>
              {t("sync.addDevice")}
            </Button>
          </p>
          {ov.nearby.length > 0 && (
            <div className="sync-nearby">
              <h3>{t("sync.nearby")}</h3>
              <p className="muted">{t("sync.nearbyText")}</p>
              <ul>
                {ov.nearby.map((id) => (
                  <li key={id}>
                    <code className="sync-id">{id}</code>{" "}
                    <Button
                      variant="ghost"
                      icon="link"
                      onClick={() => setForm({ kind: "device", device: null, preset: { device_id: id } })}
                    >
                      {t("sync.addDevice")}
                    </Button>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </section>
      </div>

      <Conflicts items={conflicts.data} error={conflicts.error} reload={() => void conflicts.reload()} />
      {ov.is_admin && <IdentityForm onDone={() => void polled.reload()} />}

      {form?.kind === "device" && (
        <DeviceForm
          initial={form.device}
          preset={form.preset}
          folders={ov.folders}
          onClose={() => setForm(null)}
          onSaved={() => {
            setForm(null);
            void polled.reload();
          }}
        />
      )}
      {form?.kind === "folder" && (
        <FolderForm
          initial={form.folder}
          accept={form.accept}
          devices={ov.devices}
          onClose={() => setForm(null)}
          onSaved={() => {
            setForm(null);
            void polled.reload();
          }}
        />
      )}
      {form?.kind === "changes" && <ChangesDialog folder={form.folder} onClose={() => setForm(null)} />}
    </>
  );
}

// -- dit apparaat ----------------------------------------------------------------------------------

function ThisDevice({ ov }: { ov: Overview }): JSX.Element {
  const [qr, setQr] = useState<string | null>(null);
  useEffect(() => {
    let url: string | null = null;
    let alive = true;
    // Via api (het token in de header) en niet als <img src>; het ID in het adres omdat de
    // browser het plaatje 5 minuten bewaart en het ID kan wijzigen (overnemen)
    api
      .rawRequest(`${API}/qr.svg?id=${encodeURIComponent(ov.device_id)}`)
      .then((r) => r.blob())
      .then(
        (blob) => {
          if (!alive) return;
          url = URL.createObjectURL(blob);
          setQr(url);
        },
        () => {},
      );
    return () => {
      alive = false;
      if (url) URL.revokeObjectURL(url);
    };
  }, [ov.device_id]);

  async function copy(): Promise<void> {
    try {
      await navigator.clipboard.writeText(ov.device_id);
      toast(t("sync.copied"));
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  const live = ov.devices.filter((d) => d.connection);
  const down = live.reduce((n, d) => n + (d.connection?.rate_in ?? 0), 0);
  const up = live.reduce((n, d) => n + (d.connection?.rate_out ?? 0), 0);
  const port = ov.port || DEFAULT_PORT;
  return (
    <div className="sync-card sync-this">
      <div className="sync-this-main">
        <div className="sync-this-text">
          <strong>{ov.name}</strong>
          <p className="muted">{t("sync.thisDeviceText")}</p>
          <p className="sync-idrow">
            <code className="sync-id">{ov.device_id}</code>{" "}
            <Button variant="ghost" icon="copy" onClick={() => void copy()}>
              {t("sync.copy")}
            </Button>
          </p>
          <p>
            {ov.addresses.length
              ? t("sync.addressText", { address: ov.addresses.join(", ") })
              : t("sync.addressUnknown", { port })}
          </p>
          <dl className="sync-facts">
            <dt>{t("sync.port")}</dt>
            <dd>{port}</dd>
            <dt>{t("sync.devices")}</dt>
            <dd>{t("sync.connectedCount", { n: live.length, total: ov.devices.length })}</dd>
            {live.length > 0 && (
              <>
                <dt>{t("sync.rates")}</dt>
                <dd>{t("sync.rateValue", { down: fmt.bytes(down), up: fmt.bytes(up) })}</dd>
              </>
            )}
          </dl>
        </div>
        {qr && <img className="sync-qr" src={qr} alt={t("sync.qrAlt")} width={160} height={160} />}
      </div>
    </div>
  );
}

// -- mappen ----------------------------------------------------------------------------------------

function FolderCard({
  f,
  running,
  names,
  run,
  onEdit,
  onChanges,
}: {
  f: Folder;
  running: boolean;
  names: Map<string, string>;
  run(action: () => Promise<unknown>, done?: string): Promise<void>;
  onEdit(): void;
  onChanges(): void;
}): JSX.Element {
  const s = f.status;
  const sum = s?.summary;
  const state = folderState(f, running);
  const needs = sum ? sum.need.items + sum.need.deletes : 0;
  const ignoreLines = lineCount(f.ignore);

  function request(action: "scan" | "override" | "revert"): Promise<void> {
    return run(() => api.request("POST", `${API}/folders/${f.id}/${action}`), t("sync.requested"));
  }

  async function override(): Promise<void> {
    const ok = await confirm({ title: t("sync.overrideTitle"), message: t("sync.overrideText"), confirm: t("sync.override"), danger: true });
    if (ok) await request("override");
  }

  async function revert(): Promise<void> {
    const ok = await confirm({ title: t("sync.revertTitle"), message: t("sync.revertText"), confirm: t("sync.revert"), danger: true });
    if (ok) await request("revert");
  }

  async function remove(): Promise<void> {
    const ok = await confirm({
      title: t("sync.removeFolderTitle", { name: f.label }),
      message: t("sync.removeFolderText"),
      confirm: t("sync.remove"),
      danger: true,
    });
    if (ok) await run(() => api.request("DELETE", `${API}/folders/${f.id}`));
  }

  return (
    <details className="sync-card">
      <summary>
        <Icon name="folder" />
        <span className="sync-card-title">
          <strong>{f.label}</strong>
          <span className="muted">{f.path ?? t("sync.pathGone")}</span>
        </span>
        <span className={`sync-badge sync-${state.tone}`}>{state.text}</span>
      </summary>
      <div className="sync-card-body">
        {s?.error && (
          <p role="alert" className="sync-error">
            {s.error}
          </p>
        )}
        {s?.current && (
          <p className="muted">
            {t("sync.current", {
              name: s.current.name,
              pct: percent(s.current.total ? s.current.done / s.current.total : 0),
            })}
          </p>
        )}
        <dl className="sync-facts">
          <dt>{t("sync.folderId")}</dt>
          <dd>
            <code>{f.folder_id}</code>
          </dd>
          <dt>{t("sync.path")}</dt>
          <dd>{f.node_id && f.path !== null ? <Link to={`/map/${f.node_id}`}>{f.path}</Link> : t("sync.pathGone")}</dd>
          <dt>{t("sync.fType")}</dt>
          <dd>{t(`sync.type.${f.type}`)}</dd>
          {sum && (
            <>
              <dt>{t("sync.global")}</dt>
              <dd>
                {counts(sum.global)}
              </dd>
              <dt>{t("sync.local")}</dt>
              <dd>
                {counts(sum.local)}
              </dd>
            </>
          )}
          {sum && needs > 0 && (
            <>
              <dt>{t("sync.need")}</dt>
              <dd>
                {t("sync.needCount", { n: sum.need.items, size: fmt.bytes(sum.need.bytes) })}
                {sum.need.deletes > 0 && `, ${t("sync.needDeletes", { n: sum.need.deletes })}`}
              </dd>
            </>
          )}
          {sum && sum.local_changes > 0 && (
            <>
              <dt>{t("sync.state.localChanges")}</dt>
              <dd>{t("sync.localChanges", { n: sum.local_changes })}</dd>
            </>
          )}
          <dt>{t("sync.sharedWith")}</dt>
          <dd>
            {f.devices.length ? fmt.list(f.devices.map((d) => names.get(d) ?? shortId(d))) : t("sync.nobody")}
          </dd>
          <dt>{t("sync.lastScan")}</dt>
          <dd>{s?.last_scan ? fmt.relative(s.last_scan * 1000) : t("sync.never")}</dd>
          <dt>{t("sync.lastPull")}</dt>
          <dd>{s?.last_pull ? fmt.relative(s.last_pull * 1000) : t("sync.never")}</dd>
          <dt>{t("sync.rescan")}</dt>
          <dd>{f.rescan_s ? t("sync.rescanEvery", { n: f.rescan_s }) : t("sync.rescanOff")}</dd>
          <dt>{t("sync.fOrder")}</dt>
          <dd>{t(`sync.order.${f.order}`)}</dd>
          <dt>{t("sync.ignorePatterns")}</dt>
          <dd>{ignoreLines ? t("sync.ignoreCount", { n: ignoreLines }) : "—"}</dd>
          <dt>{t("sync.versions")}</dt>
          <dd>{t("sync.versionsText")}</dd>
        </dl>
        {s && s.error_count > 0 && (
          <details className="sync-sub">
            <summary className="sync-error">{t("sync.errors", { n: s.error_count })}</summary>
            <ul className="sync-list">
              {s.errors.map((e) => (
                <li key={e.name}>
                  <code>{e.name}</code>: {e.error}
                </li>
              ))}
            </ul>
          </details>
        )}
        {s && s.need.length > 0 && (
          <details className="sync-sub">
            <summary>
              {t("sync.needList")} ({needs})
            </summary>
            <ul className="sync-list">
              {s.need.map((n) => (
                <li key={n.name}>
                  <code>{n.name}</code> {n.deleted ? `(${t("sync.deleted")})` : n.dir ? "" : `(${fmt.bytes(n.size)})`}
                </li>
              ))}
            </ul>
          </details>
        )}
        <p className="sync-actions">
          <Button icon="search" onClick={() => void request("scan")} disabled={f.paused}>
            {t("sync.rescan")}
          </Button>
          <Button
            icon={f.paused ? "play" : "pause"}
            onClick={() => void run(() => api.request("PUT", `${API}/folders/${f.id}`, { paused: !f.paused }))}
          >
            {f.paused ? t("sync.resume") : t("sync.pause")}
          </Button>
          <Button icon="history" onClick={onChanges}>
            {t("sync.changes")}
          </Button>
          <Button icon="settings" onClick={onEdit}>
            {t("sync.edit")}
          </Button>
          {f.type === "sendonly" && needs > 0 && (
            <Button icon="upload" onClick={() => void override()}>
              {t("sync.override")}
            </Button>
          )}
          {f.type === "receiveonly" && (sum?.local_changes ?? 0) > 0 && (
            <Button icon="restore" onClick={() => void revert()}>
              {t("sync.revert")}
            </Button>
          )}
          <Button variant="ghost" icon="trash" onClick={() => void remove()}>
            {t("sync.remove")}
          </Button>
        </p>
      </div>
    </details>
  );
}

function FolderForm({
  initial,
  accept,
  devices,
  onClose,
  onSaved,
}: {
  initial: Folder | null;
  accept?: PendingFolder;
  devices: Device[];
  onClose(): void;
  onSaved(): void;
}): JSX.Element {
  const user = useCurrentUser();
  const [label, setLabel] = useState(initial?.label ?? accept?.label ?? "");
  const [folderId, setFolderId] = useState(initial?.folder_id ?? accept?.folder_id ?? "");
  const [node, setNode] = useState<{ id: string; name: string } | null>(null);
  const [picking, setPicking] = useState(false);
  const [type, setType] = useState<FolderType>(initial?.type ?? "sendreceive");
  const [shareWith, setShareWith] = useState<ReadonlySet<string>>(
    new Set(initial?.devices ?? (accept ? [accept.device_id] : [])),
  );
  const [ignore, setIgnore] = useState(initial?.ignore ?? "");
  const [rescan, setRescan] = useState(String(initial?.rescan_s ?? 60));
  const [ignoreDelete, setIgnoreDelete] = useState(initial?.ignore_delete ?? false);
  const [maxConflicts, setMaxConflicts] = useState(String(initial?.max_conflicts ?? 10));
  const [order, setOrder] = useState<Order>(initial?.order ?? "random");
  const [paused, setPaused] = useState(initial?.paused ?? false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function toggle(deviceId: string, on: boolean): void {
    const next = new Set(shareWith);
    if (on) next.add(deviceId);
    else next.delete(deviceId);
    setShareWith(next);
  }

  async function save(e: FormEvent): Promise<void> {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const conflicts = maxConflicts.trim() === "" ? 10 : Number(maxConflicts);
    const settings = {
      label: label.trim(),
      type,
      devices: [...shareWith],
      paused,
      rescan_s: Math.max(0, Number(rescan) || 0),
      ignore_delete: ignoreDelete,
      ignore,
      max_conflicts: Number.isFinite(conflicts) ? Math.max(-1, Math.trunc(conflicts)) : 10,
      order,
    };
    try {
      if (initial) {
        await api.request("PUT", `${API}/folders/${initial.id}`, settings);
      } else if (accept) {
        const made = await api.request<{ id: string }>("POST", `${API}/pending/folders/accept`, {
          device_id: accept.device_id,
          folder_id: accept.folder_id,
          label: settings.label,
          node_id: node?.id ?? null,
          type,
        });
        await api.request("PUT", `${API}/folders/${made.id}`, settings);
      } else {
        await api.request("POST", `${API}/folders`, {
          ...settings,
          folder_id: folderId.trim() || null,
          node_id: node?.id ?? null,
        });
      }
      toast(t("sync.saved"));
      onSaved();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  const title = initial
    ? t("sync.formEditFolder")
    : accept
      ? t("sync.formAccept", { device: accept.device_name })
      : t("sync.formNewFolder");
  return (
    <Dialog title={title} onClose={onClose} size="m">
      <form className="sync-form" onSubmit={(e) => void save(e)}>
        <Field label={t("sync.fLabel")}>
          {(p) => (
            <input
              {...p}
              required
              maxLength={200}
              value={label}
              onChange={(e) => setLabel(e.target.value)}
              data-autofocus
            />
          )}
        </Field>
        <Field label={t("sync.fFolderId")} hint={initial || accept ? undefined : t("sync.fFolderIdHint")}>
          {(p) => (
            <input
              {...p}
              value={folderId}
              maxLength={64}
              spellCheck={false}
              readOnly={Boolean(initial || accept)}
              onChange={(e) => setFolderId(e.target.value)}
            />
          )}
        </Field>
        <div className="sync-pathrow">
          <span>
            <span className="muted">{t("sync.fPath")}:</span>{" "}
            {initial
              ? (initial.path ?? t("sync.pathGone"))
              : (node?.name ?? t("sync.fPathDefault", { label: label.trim() || "…" }))}
          </span>
          {!initial && (
            <span className="sync-actions">
              <Button icon="folder" onClick={() => setPicking(true)}>
                {t("sync.fPathPick")}
              </Button>
              {node && (
                <Button variant="ghost" onClick={() => setNode(null)}>
                  {t("sync.fPathReset")}
                </Button>
              )}
            </span>
          )}
        </div>
        <Field label={t("sync.fType")} hint={t(`sync.typeHint.${type}`)}>
          {(p) => (
            <select {...p} value={type} onChange={(e) => setType(e.target.value as FolderType)}>
              {TYPES.map((k) => (
                <option key={k} value={k}>
                  {t(`sync.type.${k}`)}
                </option>
              ))}
            </select>
          )}
        </Field>
        <fieldset className="sync-pick">
          <legend>{t("sync.fDevices")}</legend>
          {devices.length === 0 && <p className="muted">{t("sync.fNoDevices")}</p>}
          {devices.map((d) => (
            <label key={d.device_id} className="sync-check">
              <input
                type="checkbox"
                checked={shareWith.has(d.device_id)}
                onChange={(e) => toggle(d.device_id, e.target.checked)}
              />{" "}
              {d.name} <span className="muted sync-id">{shortId(d.device_id)}</span>
            </label>
          ))}
        </fieldset>
        <Field label={t("sync.fIgnore")} hint={t("sync.fIgnoreHint")}>
          {(p) => (
            <textarea {...p} rows={4} spellCheck={false} value={ignore} onChange={(e) => setIgnore(e.target.value)} />
          )}
        </Field>
        <details className="sync-sub">
          <summary>{t("sync.fAdvanced")}</summary>
          <div className="sync-form">
            <Field label={t("sync.fRescan")} hint={t("sync.fRescanHint")}>
              {(p) => <input {...p} inputMode="numeric" value={rescan} onChange={(e) => setRescan(e.target.value)} />}
            </Field>
            <Field label={t("sync.fMaxConflicts")} hint={t("sync.fMaxConflictsHint")}>
              {(p) => (
                <input {...p} inputMode="numeric" value={maxConflicts} onChange={(e) => setMaxConflicts(e.target.value)} />
              )}
            </Field>
            <Field label={t("sync.fOrder")}>
              {(p) => (
                <select {...p} value={order} onChange={(e) => setOrder(e.target.value as Order)}>
                  {ORDERS.map((o) => (
                    <option key={o} value={o}>
                      {t(`sync.order.${o}`)}
                    </option>
                  ))}
                </select>
              )}
            </Field>
            <label className="sync-check">
              <input type="checkbox" checked={ignoreDelete} onChange={(e) => setIgnoreDelete(e.target.checked)} />{" "}
              {t("sync.fIgnoreDelete")}
            </label>
            <label className="sync-check">
              <input type="checkbox" checked={paused} onChange={(e) => setPaused(e.target.checked)} />{" "}
              {t("sync.fPaused")}
            </label>
          </div>
        </details>
        {error && (
          <p role="alert" className="sync-error">
            {error}
          </p>
        )}
        <p className="sync-actions">
          <Button type="submit" variant="primary" busy={busy} disabled={busy}>
            {t("sync.save")}
          </Button>
          <Button variant="ghost" onClick={onClose}>
            {t("sync.cancel")}
          </Button>
        </p>
      </form>
      {picking && (
        <FolderPicker
          title={t("sync.fPathPickTitle")}
          action={t("sync.fPathPickAction")}
          startId={user?.root_id ?? null}
          onPick={(id, folder) => {
            setNode({ id, name: folder.name });
            if (!label.trim()) setLabel(folder.name);
            setPicking(false);
          }}
          onClose={() => setPicking(false)}
        />
      )}
    </Dialog>
  );
}

function ChangesDialog({ folder, onClose }: { folder: Folder; onClose(): void }): JSX.Element {
  const [items, setItems] = useState<Change[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.request<Change[]>("GET", `${API}/folders/${folder.id}/changes`).then(setItems, (e) => setError(errorText(e)));
  }, [folder.id]);
  return (
    <Dialog title={`${t("sync.changes")}: ${folder.label}`} onClose={onClose} size="l">
      {error && <p role="alert">{error}</p>}
      {!items && !error && <Spinner />}
      {items?.length === 0 && <p>{t("sync.noChanges")}</p>}
      {items && items.length > 0 && (
        <table className="sync-table">
          <tbody>
            {items.map((c, i) => (
              <tr key={`${c.name}-${i}`}>
                <td className="sync-when">{fmt.dateTime(c.modified)}</td>
                <td>
                  {c.node_id ? (
                    <Link to={nodeHref({ id: c.node_id, kind: c.dir ? "dir" : "file", parent_id: c.parent_id })}>
                      {c.name}
                    </Link>
                  ) : (
                    c.name
                  )}
                  {c.deleted && <span className="muted"> ({t("sync.deleted")})</span>}
                </td>
                <td className="muted">{c.dir || c.deleted ? "" : fmt.bytes(c.size)}</td>
                <td className="muted">{t("sync.changeBy", { name: c.by })}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <p className="sync-actions">
        <Button onClick={onClose}>{t("sync.close")}</Button>
      </p>
    </Dialog>
  );
}

// -- apparaten -------------------------------------------------------------------------------------

function DeviceCard({
  d,
  folders,
  running,
  run,
  onEdit,
}: {
  d: Device;
  folders: Folder[];
  running: boolean;
  run(action: () => Promise<unknown>, done?: string): Promise<void>;
  onEdit(): void;
}): JSX.Element {
  const state = deviceState(d, folders, running);
  const shared = folders.filter((f) => f.devices.includes(d.device_id));
  const c = d.connection;

  async function remove(): Promise<void> {
    const ok = await confirm({
      title: t("sync.removeDeviceTitle", { name: d.name }),
      message: t("sync.removeDeviceText"),
      confirm: t("sync.remove"),
      danger: true,
    });
    if (ok) await run(() => api.request("DELETE", `${API}/devices/${d.id}`));
  }

  return (
    <details className="sync-card">
      <summary>
        <Icon name="link" />
        <span className="sync-card-title">
          <strong>{d.name}</strong>
          <span className="muted sync-id">{shortId(d.device_id)}</span>
        </span>
        <span className={`sync-badge sync-${state.tone}`}>{state.text}</span>
      </summary>
      <div className="sync-card-body">
        {d.dial_error && !c && !d.paused && <p className="sync-error">{t("sync.dialError", { error: d.dial_error })}</p>}
        <dl className="sync-facts">
          <dt>{t("sync.deviceId")}</dt>
          <dd>
            <code className="sync-id">{d.device_id}</code>
          </dd>
          {c ? (
            <>
              <dt>{t("sync.via")}</dt>
              <dd>{t(c.inbound ? "sync.inbound" : "sync.outbound", { address: c.address })}</dd>
              <dt>{t("sync.program")}</dt>
              <dd>
                {c.client}
                {c.device_name ? ` (${c.device_name})` : ""}
              </dd>
              <dt>{t("sync.since")}</dt>
              <dd>{fmt.dateTime(c.since * 1000)}</dd>
              <dt>{t("sync.rates")}</dt>
              <dd>{t("sync.rateValue", { down: fmt.bytes(c.rate_in), up: fmt.bytes(c.rate_out) })}</dd>
              <dt>{t("sync.totals")}</dt>
              <dd>{t("sync.totalsValue", { down: fmt.bytes(c.in), up: fmt.bytes(c.out) })}</dd>
            </>
          ) : (
            <>
              <dt>{t("sync.disconnected")}</dt>
              <dd>
                {d.last_seen ? t("sync.lastSeen", { when: fmt.relative(d.last_seen) }) : t("sync.neverSeen")}
                {d.last_address ? ` (${d.last_address})` : ""}
              </dd>
            </>
          )}
          <dt>{t("sync.addresses")}</dt>
          <dd>{d.addresses.join(", ")}</dd>
          <dt>{t("sync.autoAccept")}</dt>
          <dd>{d.auto_accept ? t("sync.yes") : t("sync.no")}</dd>
          <dt>{t("sync.folders")}</dt>
          <dd>
            {shared.length === 0 && t("sync.nobody")}
            {shared.map((f) => {
              const pct = d.completion[f.folder_id];
              const left = f.status?.summary.remote_need[d.device_id] ?? 0;
              return (
                <div key={f.id}>
                  {f.label}
                  {pct !== undefined && (
                    <span className="muted">
                      {" "}
                      ({left > 0 ? t("sync.remoteNeed", { pct: percent(pct / 100), n: left }) : percent(pct / 100)})
                    </span>
                  )}
                </div>
              );
            })}
          </dd>
        </dl>
        <p className="sync-actions">
          <Button
            icon={d.paused ? "play" : "pause"}
            onClick={() => void run(() => api.request("PUT", `${API}/devices/${d.id}`, { paused: !d.paused }))}
          >
            {d.paused ? t("sync.resume") : t("sync.pause")}
          </Button>
          <Button icon="settings" onClick={onEdit}>
            {t("sync.edit")}
          </Button>
          <Button variant="ghost" icon="trash" onClick={() => void remove()}>
            {t("sync.remove")}
          </Button>
        </p>
      </div>
    </details>
  );
}

function DeviceForm({
  initial,
  preset,
  folders,
  onClose,
  onSaved,
}: {
  initial: Device | null;
  preset?: { device_id: string; name?: string };
  folders: Folder[];
  onClose(): void;
  onSaved(): void;
}): JSX.Element {
  const [deviceId, setDeviceId] = useState(initial?.device_id ?? preset?.device_id ?? "");
  const [name, setName] = useState(initial?.name ?? preset?.name ?? "");
  const [addresses, setAddresses] = useState((initial?.addresses ?? ["dynamic"]).join("\n"));
  const [autoAccept, setAutoAccept] = useState(initial?.auto_accept ?? false);
  const [paused, setPaused] = useState(initial?.paused ?? false);
  const [shared, setShared] = useState<ReadonlySet<string>>(
    new Set(initial ? folders.filter((f) => f.devices.includes(initial.device_id)).map((f) => f.id) : []),
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function toggle(folderPk: string, on: boolean): void {
    const next = new Set(shared);
    if (on) next.add(folderPk);
    else next.delete(folderPk);
    setShared(next);
  }

  async function save(e: FormEvent): Promise<void> {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const body = {
      name: name.trim(),
      addresses: addresses
        .split(/[\n,]/)
        .map((a) => a.trim())
        .filter(Boolean),
      auto_accept: autoAccept,
      paused,
    };
    try {
      let id = initial?.device_id ?? "";
      if (initial) {
        await api.request("PUT", `${API}/devices/${initial.id}`, body);
      } else {
        const made = await api.request<{ device_id: string }>("POST", `${API}/devices`, {
          ...body,
          device_id: deviceId.trim(),
        });
        id = made.device_id;
      }
      // Delen: per map het apparaat erbij of eraf
      for (const f of folders) {
        const has = f.devices.includes(id);
        const want = shared.has(f.id);
        if (has === want) continue;
        const devices = want ? [...f.devices, id] : f.devices.filter((x) => x !== id);
        await api.request("PUT", `${API}/folders/${f.id}`, { devices });
      }
      toast(t("sync.saved"));
      onSaved();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog title={initial ? t("sync.formEditDevice") : t("sync.formNewDevice")} onClose={onClose} size="m">
      <form className="sync-form" onSubmit={(e) => void save(e)}>
        <Field label={t("sync.fDeviceId")} hint={initial ? undefined : t("sync.fDeviceIdHint")}>
          {(p) => (
            <input
              {...p}
              required
              spellCheck={false}
              autoComplete="off"
              className="sync-id"
              value={deviceId}
              readOnly={Boolean(initial)}
              onChange={(e) => setDeviceId(e.target.value)}
              data-autofocus={initial || preset ? undefined : true}
            />
          )}
        </Field>
        <Field label={t("sync.fName")} hint={t("sync.fNameHint")}>
          {(p) => (
            <input
              {...p}
              maxLength={200}
              value={name}
              onChange={(e) => setName(e.target.value)}
              data-autofocus={initial || preset ? true : undefined}
            />
          )}
        </Field>
        <Field label={t("sync.fAddresses")} hint={t("sync.fAddressesHint")}>
          {(p) => (
            <textarea
              {...p}
              rows={2}
              spellCheck={false}
              value={addresses}
              onChange={(e) => setAddresses(e.target.value)}
            />
          )}
        </Field>
        <label className="sync-check">
          <input type="checkbox" checked={autoAccept} onChange={(e) => setAutoAccept(e.target.checked)} />{" "}
          {t("sync.fAutoAccept")}
        </label>
        <label className="sync-check">
          <input type="checkbox" checked={paused} onChange={(e) => setPaused(e.target.checked)} /> {t("sync.fPaused")}
        </label>
        {folders.length > 0 && (
          <fieldset className="sync-pick">
            <legend>{t("sync.fShareFolders")}</legend>
            {folders.map((f) => (
              <label key={f.id} className="sync-check">
                <input type="checkbox" checked={shared.has(f.id)} onChange={(e) => toggle(f.id, e.target.checked)} />{" "}
                {f.label} <span className="muted">{f.path ?? ""}</span>
              </label>
            ))}
          </fieldset>
        )}
        {error && (
          <p role="alert" className="sync-error">
            {error}
          </p>
        )}
        <p className="sync-actions">
          <Button type="submit" variant="primary" busy={busy} disabled={busy}>
            {t("sync.save")}
          </Button>
          <Button variant="ghost" onClick={onClose}>
            {t("sync.cancel")}
          </Button>
        </p>
      </form>
    </Dialog>
  );
}

// -- conflicten ------------------------------------------------------------------------------------

function Conflicts({
  items,
  error,
  reload,
}: {
  items: Conflict[] | null;
  error: unknown;
  reload(): void;
}): JSX.Element {
  async function discard(c: Conflict): Promise<void> {
    try {
      await api.request("DELETE", `/api/v1/files/${c.node_id}`);
      toast(t("sync.discarded", { name: c.name.split("/").pop() ?? c.name }));
      reload();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  return (
    <section className="sync-conflicts" aria-labelledby="sync-conflicts">
      <h2 id="sync-conflicts">{t("sync.conflicts")}</h2>
      <p className="muted">{t("sync.conflictsText")}</p>
      {error !== null && error !== undefined && !items && <p role="alert">{errorText(error)}</p>}
      {!items && !error && <Spinner />}
      {items?.length === 0 && <p>{t("sync.noConflicts")}</p>}
      {items && items.length > 0 && (
        <table className="sync-table">
          <tbody>
            {items.map((c) => (
              <tr key={c.node_id}>
                <td>
                  <Link to={nodeHref({ id: c.node_id, kind: "file", parent_id: c.parent_id })}>{c.name}</Link>
                  <div className="muted">{c.label}</div>
                </td>
                <td className="muted">{fmt.bytes(c.size)}</td>
                <td className="muted sync-when">{fmt.dateTime(c.modified)}</td>
                <td className="sync-actions">
                  <Button variant="ghost" icon="trash" onClick={() => void discard(c)}>
                    {t("sync.discard")}
                  </Button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

// -- beheerder: het apparaat-ID van een bestaande Syncthing overnemen -------------------------------

function IdentityForm({ onDone }: { onDone(): void }): JSX.Element {
  const [cert, setCert] = useState("");
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);

  async function fromFile(e: ChangeEvent<HTMLInputElement>, set: (text: string) => void): Promise<void> {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (file) set(await file.text());
  }

  async function submit(e: FormEvent): Promise<void> {
    e.preventDefault();
    const ok = await confirm({
      title: t("sync.identityConfirmTitle"),
      message: t("sync.identityConfirm"),
      confirm: t("sync.identityTake"),
      danger: true,
    });
    if (!ok) return;
    setBusy(true);
    try {
      const r = await api.request<{ device_id: string }>("POST", `${API}/identity`, { cert, key });
      toast(t("sync.identityDone", { id: r.device_id }));
      setCert("");
      setKey("");
      onDone();
    } catch (err) {
      toast(errorText(err), { kind: "error" });
    } finally {
      setBusy(false);
    }
  }

  return (
    <details className="sync-identity">
      <summary>{t("sync.identity")}</summary>
      <p className="muted">{t("sync.identityText")}</p>
      <form className="sync-form" onSubmit={(e) => void submit(e)}>
        <Field label={t("sync.identityCert")}>
          {(p) => (
            <textarea
              {...p}
              rows={4}
              required
              spellCheck={false}
              value={cert}
              onChange={(e) => setCert(e.target.value)}
            />
          )}
        </Field>
        <label className="sync-file">
          {t("sync.identityFile")}:{" "}
          <input type="file" accept=".pem,text/plain" onChange={(e) => void fromFile(e, setCert)} />
        </label>
        <Field label={t("sync.identityKey")}>
          {(p) => (
            <textarea
              {...p}
              rows={4}
              required
              spellCheck={false}
              value={key}
              onChange={(e) => setKey(e.target.value)}
            />
          )}
        </Field>
        <label className="sync-file">
          {t("sync.identityFile")}:{" "}
          <input type="file" accept=".pem,text/plain" onChange={(e) => void fromFile(e, setKey)} />
        </label>
        <p className="sync-actions">
          <Button type="submit" variant="danger" busy={busy} disabled={busy || !cert.trim() || !key.trim()}>
            {t("sync.identityTake")}
          </Button>
        </p>
      </form>
    </details>
  );
}
