// "Camera's beheren" op /camera (plugin camera, alleen de beheerder): camera's toevoegen,
// wijzigen en weghalen, ONVIF-camera's zoeken in het netwerk en hun stream-adressen opvragen, en
// de stand van de opnemer (schijf, fouten). Een eigen chunk: pas geladen bij een klik.
// Per merk (brands.ts): de ONVIF-poort, waar je ONVIF en RTSP aanzet, en voorbeeldadressen.

import { type JSX, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { errorText, fmt, t } from "../i18n";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { confirm } from "../ui/dialogs";
import { Field } from "../ui/Field";
import { Skeleton } from "../ui/Spinner";
import { toast } from "../ui/toast";
import { BRANDS, brandFromManufacturer, brandOf, exampleUrl } from "./brands";
import {
  type CameraConfig,
  discover,
  type Found,
  getConfig,
  type Mode,
  newCamera,
  type Profile,
  probe,
  putConfig,
  type Status,
  status as loadStatus,
  withoutLogin,
} from "./api";

/** Het merk: zet de ONVIF-poort en zegt waar je ONVIF en RTSP aanzet. */
function BrandSelect({ cam, onChange }: { cam: CameraConfig; onChange: (c: CameraConfig) => void }): JSX.Element {
  const brand = brandOf(cam.brand);
  return (
    <>
      <div className="camera-row">
        <Field label={t("camera.admin.brand")}>
          {(p) => (
            <select
              {...p}
              value={brand?.id ?? ""}
              onChange={(e) => {
                const b = brandOf(e.target.value);
                onChange({ ...cam, brand: b?.id ?? "", onvif: { ...cam.onvif, port: b?.onvifPort ?? cam.onvif.port } });
              }}
            >
              <option value="">{t("camera.admin.brandOther")}</option>
              {BRANDS.map((b) => (
                <option key={b.id} value={b.id}>
                  {b.also ? t("camera.admin.brandAlso", { name: b.name, also: b.also }) : b.name}
                </option>
              ))}
            </select>
          )}
        </Field>
      </div>
      <p className="camera-hint muted">{brand ? t(brand.hint) : t("camera.brands.unknown")}</p>
    </>
  );
}

/** Voorbeeldadressen van het merk, met het IP van hierboven; invullen met één klik. */
function BrandExamples({ cam, onChange }: { cam: CameraConfig; onChange: (c: CameraConfig) => void }): JSX.Element | null {
  const brand = brandOf(cam.brand);
  if (!brand) return null;
  const host = cam.onvif.host;
  const shown = host || t("camera.admin.ip");
  return (
    <div className="camera-row camera-examples">
      <p className="muted">{t("camera.admin.examples", { main: exampleUrl(brand, shown, "main"), sub: exampleUrl(brand, shown, "sub") })}</p>
      <Button
        disabled={!host}
        title={host ? undefined : t("camera.admin.exampleNeedsHost")}
        onClick={() => onChange({ ...cam, url: exampleUrl(brand, host, "main"), detect_url: exampleUrl(brand, host, "sub") })}
      >
        {t("camera.admin.exampleFill")}
      </Button>
    </div>
  );
}

function Onvif({ cam, onChange }: { cam: CameraConfig; onChange: (c: CameraConfig) => void }): JSX.Element {
  const [busy, setBusy] = useState(false);
  const [profiles, setProfiles] = useState<Profile[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [foundPort, setFoundPort] = useState<number | null>(null);

  async function ask() {
    setBusy(true);
    setError(null);
    setFoundPort(null);
    try {
      const r = await probe({ host: cam.onvif.host, port: cam.onvif.port, username: cam.username, password: cam.password ?? "", camera: cam.id });
      setProfiles(r.profiles);
      const usable = r.profiles.filter((p) => p.stream_uri);
      const main = usable[0];
      // Opnemer 1.1 probeert andere poorten als er op deze geen ONVIF is: die poort nemen we over
      const port = r.port ?? cam.onvif.port;
      if (port !== cam.onvif.port) setFoundPort(port);
      onChange({
        ...cam,
        brand: cam.brand || brandFromManufacturer(r.info.manufacturer)?.id || "",
        ...(main ? { url: withoutLogin(main.stream_uri), detect_url: usable[1] ? withoutLogin(usable[1].stream_uri) : "" } : {}),
        onvif: { ...cam.onvif, port, profile: main?.token ?? cam.onvif.profile },
      });
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="camera-onvif">
      <BrandSelect cam={cam} onChange={onChange} />
      <div className="camera-row">
        <Field label={t("camera.admin.onvifHost")} hint={t("camera.admin.onvifHint")}>
          {(p) => <input {...p} value={cam.onvif.host} onChange={(e) => onChange({ ...cam, onvif: { ...cam.onvif, host: e.target.value.trim() } })} />}
        </Field>
        <Field label={t("camera.admin.port")}>
          {(p) => (
            <input
              {...p}
              type="number"
              min={1}
              max={65535}
              value={cam.onvif.port}
              onChange={(e) => onChange({ ...cam, onvif: { ...cam.onvif, port: Number(e.target.value) || 80 } })}
            />
          )}
        </Field>
        <Button onClick={() => void ask()} busy={busy} disabled={!cam.onvif.host}>
          {t("camera.admin.probe")}
        </Button>
      </div>
      {error && (
        <p role="alert" className="camera-error">
          {error}
        </p>
      )}
      {foundPort !== null && <p className="muted">{t("camera.admin.portFound", { port: foundPort })}</p>}
      <BrandExamples cam={cam} onChange={onChange} />
      {profiles && (
        <ul className="camera-profiles">
          {profiles.map((p) => (
            <li key={p.token}>
              <Button
                variant="link"
                onClick={() => onChange({ ...cam, url: withoutLogin(p.stream_uri), onvif: { ...cam.onvif, profile: p.token } })}
              >
                {p.name}
              </Button>{" "}
              <span className="muted">
                {p.encoding} {p.width}×{p.height}
                {cam.onvif.profile === p.token ? ` · ${t("camera.admin.chosen")}` : ""}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function CameraForm({
  cam,
  onChange,
  onRemove,
}: {
  cam: CameraConfig;
  onChange: (c: CameraConfig) => void;
  onRemove: () => void;
}): JSX.Element {
  const set = (patch: Partial<CameraConfig>) => onChange({ ...cam, ...patch });
  const motion = (patch: Partial<CameraConfig["motion"]>) => onChange({ ...cam, motion: { ...cam.motion, ...patch } });
  return (
    <fieldset className="camera-form">
      <legend>{cam.name || cam.id}</legend>
      <div className="camera-row">
        <Field label={t("camera.admin.name")}>{(p) => <input {...p} value={cam.name} onChange={(e) => set({ name: e.target.value })} />}</Field>
        <label className="check">
          <input type="checkbox" checked={cam.enabled} onChange={(e) => set({ enabled: e.target.checked })} /> {t("camera.admin.enabled")}
        </label>
      </div>
      <div className="camera-row">
        <Field label={t("camera.admin.username")}>
          {(p) => <input {...p} autoComplete="off" value={cam.username} onChange={(e) => set({ username: e.target.value })} />}
        </Field>
        <Field label={t("camera.admin.password")} hint={cam.has_password ? t("camera.admin.passwordKept") : undefined}>
          {(p) => <input {...p} type="password" autoComplete="new-password" value={cam.password ?? ""} onChange={(e) => set({ password: e.target.value })} />}
        </Field>
      </div>
      <Onvif cam={cam} onChange={onChange} />
      <Field label={t("camera.admin.url")} hint={t("camera.admin.urlHint")}>
        {(p) => <input {...p} value={cam.url} placeholder={t("camera.admin.urlExample")} onChange={(e) => set({ url: e.target.value.trim() })} />}
      </Field>
      <Field label={t("camera.admin.detectUrl")} hint={t("camera.admin.detectHint")}>
        {(p) => <input {...p} value={cam.detect_url} placeholder={t("camera.admin.detectExample")} onChange={(e) => set({ detect_url: e.target.value.trim() })} />}
      </Field>
      <div className="camera-row">
        <Field label={t("camera.admin.mode")}>
          {(p) => (
            <select {...p} value={cam.mode} onChange={(e) => set({ mode: e.target.value as Mode })}>
              <option value="beweging">{t("camera.admin.modes.beweging")}</option>
              <option value="continu">{t("camera.admin.modes.continu")}</option>
              <option value="geen">{t("camera.admin.modes.geen")}</option>
            </select>
          )}
        </Field>
        <Field label={t("camera.admin.retention")}>
          {(p) => (
            <input
              {...p}
              type="number"
              min={1}
              max={3650}
              value={cam.retention_days}
              onChange={(e) => set({ retention_days: Math.max(1, Number(e.target.value) || 1) })}
            />
          )}
        </Field>
        <Field label={t("camera.admin.sensitivity")} hint={t("camera.admin.sensitivityHint")}>
          {(p) => (
            <input
              {...p}
              type="number"
              min={0.05}
              max={50}
              step={0.1}
              value={cam.motion.percent}
              onChange={(e) => motion({ percent: Number(e.target.value) || 1 })}
            />
          )}
        </Field>
      </div>
      <div className="camera-row">
        <label className="check">
          <input
            type="checkbox"
            checked={cam.motion.enabled || cam.mode === "beweging"}
            disabled={cam.mode === "beweging"}
            onChange={(e) => motion({ enabled: e.target.checked })}
          />{" "}
          {t("camera.admin.detect")}
        </label>
        <label className="check">
          <input type="checkbox" checked={cam.notify} onChange={(e) => set({ notify: e.target.checked })} /> {t("camera.admin.notify")}
        </label>
        <label className="check">
          <input type="checkbox" checked={cam.visible_to_all} onChange={(e) => set({ visible_to_all: e.target.checked })} /> {t("camera.admin.everyone")}
        </label>
        <Button variant="danger" onClick={onRemove}>
          {t("camera.admin.remove")}
        </Button>
      </div>
    </fieldset>
  );
}

function StatusBlock({ status }: { status: Status | null }): JSX.Element | null {
  if (!status) return null;
  const used = status.disk.total - status.disk.free;
  return (
    <div className="camera-status">
      <p>
        {t("camera.admin.disk", { free: fmt.bytes(status.disk.free), total: fmt.bytes(status.disk.total), used: fmt.bytes(used) })} ·{" "}
        {t("camera.admin.version", { v: status.version })}
      </p>
      <ul>
        {Object.entries(status.cameras).map(([id, s]) => (
          <li key={id}>
            <strong>{id}</strong>: {s.recording ? t("camera.rec") : t("camera.admin.notRecording")} · {fmt.bytes(s.bytes)}
            {s.first ? ` · ${t("camera.admin.since", { when: fmt.dateTime(s.first * 1000) })}` : ""}
            {s.down_since ? (
              <span className="camera-error">
                {t("camera.offlineSince", { when: fmt.dateTime(s.down_since * 1000) })}
                {s.reason ? `: ${s.reason}` : ""}
              </span>
            ) : null}
            {s.errors &&
              Object.values(s.errors)
                .flat()
                .slice(-2)
                .map((e) => (
                  <span key={e} className="camera-error">
                    {e}
                  </span>
                ))}
          </li>
        ))}
      </ul>
    </div>
  );
}

function CameraAdmin({ onClose, onSaved }: { onClose: () => void; onSaved: () => void }): JSX.Element {
  const [cams, setCams] = useState<CameraConfig[] | null>(null);
  const [status, setStatus] = useState<Status | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [found, setFound] = useState<Found[] | null>(null);
  const [searching, setSearching] = useState(false);

  useEffect(() => {
    getConfig().then(
      (c) => setCams(c.cameras.map((x) => ({ ...x, password: "" }))),
      (e: unknown) => setError(errorText(e)),
    );
    loadStatus().then(setStatus, () => {});
  }, []);

  const ids = cams?.map((c) => c.id) ?? [];
  const add = (name: string, host = "", port = 80) => {
    const cam = newCamera(name, ids);
    cam.onvif = { host, port, profile: "" };
    setCams((c) => [...(c ?? []), cam]);
  };

  async function search() {
    setSearching(true);
    try {
      setFound((await discover()).cameras);
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setSearching(false);
    }
  }

  async function save() {
    if (!cams) return;
    setBusy(true);
    setError(null);
    try {
      const r = await putConfig(cams);
      setCams(r.cameras.map((x) => ({ ...x, password: "" })));
      toast(t("camera.admin.saved"));
      onSaved();
      loadStatus().then(setStatus, () => {});
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  async function remove(id: string) {
    if (!(await confirm({ title: t("camera.admin.removeTitle"), message: t("camera.admin.removeText"), confirm: t("camera.admin.remove"), danger: true }))) return;
    setCams((c) => c?.filter((x) => x.id !== id) ?? null);
  }

  return (
    <Dialog
      title={t("camera.manage")}
      size="l"
      onClose={onClose}
      actions={
        <>
          <Button onClick={onClose}>{t("camera.admin.close")}</Button>
          <Button variant="primary" busy={busy} disabled={!cams} onClick={() => void save()}>
            {t("camera.admin.save")}
          </Button>
        </>
      }
    >
      <StatusBlock status={status} />
      {error && <p role="alert">{error}</p>}
      {cams === null && !error && <Skeleton lines={3} />}
      {cams?.map((cam, i) => (
        <CameraForm
          key={`${i}-${cam.id}`}
          cam={cam}
          onChange={(c) => setCams((all) => all?.map((x, j) => (j === i ? c : x)) ?? null)}
          onRemove={() => void remove(cam.id)}
        />
      ))}
      {cams && (
        <div className="camera-row">
          <Button onClick={() => add(t("camera.admin.newName", { n: cams.length + 1 }))}>{t("camera.admin.add")}</Button>
          <Button onClick={() => void search()} busy={searching}>
            {t("camera.admin.discover")}
          </Button>
        </div>
      )}
      {found && (
        <div className="camera-found">
          {found.length === 0 && <p className="muted">{t("camera.admin.noneFound")}</p>}
          <ul>
            {found.map((f) => (
              <li key={f.host}>
                {f.name || f.hardware || f.host} <span className="muted">({f.host}:{f.port})</span>{" "}
                <Button variant="link" onClick={() => add(f.name || f.hardware || f.host, f.host, f.port)} disabled={cams?.some((c) => c.onvif.host === f.host)}>
                  {t("camera.admin.add")}
                </Button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </Dialog>
  );
}

export function openCameraAdmin(onSaved: () => void): void {
  const host = document.createElement("div");
  document.body.appendChild(host);
  const root = createRoot(host);
  let closed = false;
  const close = () => {
    if (closed) return;
    closed = true;
    queueMicrotask(() => {
      root.unmount();
      host.remove();
    });
  };
  root.render(<CameraAdmin onClose={close} onSaved={onSaved} />);
}
