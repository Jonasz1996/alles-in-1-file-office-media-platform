// Een printer toevoegen of wijzigen (Beheer op /printers): het adres (met Nakijken), de driver
// (zonder driver, uit de lijst van CUPS, een eigen PPD, algemeen of raw), de protocollen, wie mag
// printen en de standaarden. De API kijkt alles nog eens na (config.check).
import { type FormEvent, type JSX, useState } from "react";
import { errorText, t } from "../i18n";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { Field } from "../ui/Field";
import {
  type Access,
  type AdminView,
  COLOR,
  type Driver,
  type DriverKind,
  driverKind,
  everywhereFits,
  findDrivers,
  freeRawPorts,
  MEDIA,
  type Printer,
  type Probe,
  probe,
  SIDES,
  savePrinter,
  uploadPpd,
} from "./api";

const KINDS: readonly DriverKind[] = ["everywhere", "ppd", "upload", "generic-ps", "generic-pcl", "raw"];
const ACCESS: readonly { id: Access; key: "accessLan" | "accessUsers" | "accessChosen" }[] = [
  { id: "lan", key: "accessLan" },
  { id: "users", key: "accessUsers" },
  { id: "chosen", key: "accessChosen" },
];

function toggle(list: string[], id: string, on: boolean): string[] {
  return on ? [...new Set([...list, id])] : list.filter((x) => x !== id);
}

export function PrinterForm({
  initial,
  oldName,
  admin,
  onClose,
  onSaved,
}: {
  initial: Printer;
  oldName: string;
  admin: AdminView;
  onClose(): void;
  onSaved(p: Printer): void;
}): JSX.Element {
  const [p, setP] = useState<Printer>(initial);
  const [kind, setKind] = useState<DriverKind>(driverKind(initial.driver));
  // De gekozen driver per soort, zodat wisselen tussen soorten niets kwijtspeelt
  const [ppd, setPpd] = useState(initial.driver.startsWith("ppd:") ? initial.driver : "");
  const [upload, setUpload] = useState(initial.driver.startsWith("upload:") ? initial.driver : "");
  const [chosenModel, setChosenModel] = useState("");
  const [query, setQuery] = useState("");
  const [drivers, setDrivers] = useState<Driver[] | null>(null);
  const [checked, setChecked] = useState<Probe | null>(null);
  const [busy, setBusy] = useState<"" | "save" | "probe" | "search" | "upload">("");
  const [error, setError] = useState<string | null>(null);

  const set = (patch: Partial<Printer>) => setP((old) => ({ ...old, ...patch }));
  const driver = kind === "ppd" ? ppd : kind === "upload" ? upload : kind;
  const ports = freeRawPorts(admin.printers, oldName);

  async function check() {
    setBusy("probe");
    try {
      const r = await probe(p.uri);
      setChecked(r);
      if (r.make && !p.info) set({ info: r.make });
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy("");
    }
  }

  async function search(e?: FormEvent) {
    e?.preventDefault();
    setBusy("search");
    try {
      setDrivers(await findDrivers(query));
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy("");
    }
  }

  async function sendPpd(file: File | undefined) {
    if (!file) return;
    setBusy("upload");
    try {
      const d = await uploadPpd(file);
      setUpload(d.driver);
      setChosenModel(d.model);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy("");
    }
  }

  async function save(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy("save");
    try {
      const saved = await savePrinter(oldName, { ...p, driver });
      onSaved(saved);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy("");
    }
  }

  const everywhereBad = kind === "everywhere" && p.uri.trim() !== "" && !everywhereFits(p.uri);
  const missing = (kind === "ppd" && !ppd) || (kind === "upload" && !upload);
  return (
    <Dialog
      title={oldName ? t("printers.form.editTitle", { name: oldName }) : t("printers.form.addTitle")}
      size="l"
      onClose={onClose}
      actions={
        <>
          <Button onClick={onClose}>{t("printers.form.cancel")}</Button>
          <Button
            variant="primary"
            type="submit"
            form="printer-form"
            busy={busy === "save"}
            disabled={!p.name || !p.uri || everywhereBad || missing}
          >
            {t("printers.form.save")}
          </Button>
        </>
      }
    >
      <form id="printer-form" className="stack printer-form" onSubmit={(e) => void save(e)}>
        <Field label={t("printers.form.uri")} hint={t("printers.form.uriHint")}>
          {(c) => (
            <div className="printers-row">
              <input
                {...c}
                data-autofocus
                value={p.uri}
                required
                maxLength={1024}
                onChange={(e) => {
                  set({ uri: e.target.value });
                  setChecked(null);
                }}
              />
              <Button onClick={() => void check()} busy={busy === "probe"} disabled={!p.uri}>
                {t("printers.form.probe")}
              </Button>
            </div>
          )}
        </Field>
        {checked && (
          <p className={checked.reachable ? "printers-ok" : "printers-warn"} role="status">
            {checked.reachable && checked.make ? `${t("printers.form.probeOk", { make: checked.make })} ` : ""}
            {checked.reachable
              ? checked.driverless
                ? t("printers.form.probeDriverless")
                : checked.message || t("printers.form.probeNeedsDriver")
              : checked.message}
          </p>
        )}
        <div className="printers-cols">
          <Field label={t("printers.form.name")} hint={t("printers.form.nameHint")}>
            {(c) => (
              <input
                {...c}
                value={p.name}
                required
                pattern="[A-Za-z0-9_\-]{1,64}"
                maxLength={64}
                onChange={(e) => set({ name: e.target.value })}
              />
            )}
          </Field>
          <Field label={t("printers.form.info")} hint={t("printers.form.infoHint")}>
            {(c) => <input {...c} value={p.info} maxLength={127} onChange={(e) => set({ info: e.target.value })} />}
          </Field>
          <Field label={t("printers.form.location")}>
            {(c) => (
              <input {...c} value={p.location} maxLength={127} onChange={(e) => set({ location: e.target.value })} />
            )}
          </Field>
        </div>

        <fieldset>
          <legend>{t("printers.form.driverTitle")}</legend>
          {KINDS.map((k) => (
            <label key={k} className="check">
              <input type="radio" name="driver-kind" checked={kind === k} onChange={() => setKind(k)} />
              {t(`printers.form.drivers.${k}`)}
            </label>
          ))}
          {everywhereBad && <p className="printers-warn">{t("printers.form.everywhereNeedsIpp")}</p>}
          {kind === "ppd" && (
            <div className="stack printers-drivers">
              <div className="printers-row">
                <input
                  aria-label={t("printers.form.search")}
                  placeholder={t("printers.form.searchHint")}
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") void search(e);
                  }}
                />
                <Button icon="search" busy={busy === "search"} onClick={() => void search()}>
                  {t("printers.form.search").split(" (")[0]}
                </Button>
              </div>
              {ppd && (
                <p className="muted">{t("printers.form.chosenDriver", { model: chosenModel || ppd.slice(4) })}</p>
              )}
              {drivers && drivers.length === 0 && <p className="muted">{t("printers.form.noDrivers")}</p>}
              {drivers && drivers.length > 0 && (
                <ul className="printers-driverlist">
                  {drivers.map((d) => (
                    <li key={d.driver}>
                      <label className="check">
                        <input
                          type="radio"
                          name="ppd"
                          checked={ppd === d.driver}
                          onChange={() => {
                            setPpd(d.driver);
                            setChosenModel(d.model);
                          }}
                        />
                        {d.model}
                        {d.lang && d.lang !== "en" ? ` (${d.lang})` : ""}
                      </label>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
          {kind === "upload" && (
            <div className="stack">
              <label className="btn">
                {t("printers.form.uploadPpd")}
                <input
                  type="file"
                  accept=".ppd,.gz,application/vnd.cups-ppd"
                  hidden
                  onChange={(e) => void sendPpd(e.target.files?.[0])}
                />
              </label>
              {upload && <p className="muted">{t("printers.form.uploaded", { model: chosenModel || upload.slice(7, 19) })}</p>}
            </div>
          )}
        </fieldset>

        <fieldset>
          <legend>{t("printers.form.protocols")}</legend>
          <label className="check">
            <input type="checkbox" checked={p.ipp} onChange={(e) => set({ ipp: e.target.checked })} />
            {t("printers.form.ipp")}
          </label>
          <label className="check">
            <input
              type="checkbox"
              checked={p.announce}
              disabled={!p.ipp}
              onChange={(e) => set({ announce: e.target.checked })}
            />
            {t("printers.form.announce")}
          </label>
          <label className="check">
            <input type="checkbox" checked={p.lpd} onChange={(e) => set({ lpd: e.target.checked })} />
            {t("printers.form.lpd")}
          </label>
          <label className="check">
            <input type="checkbox" checked={p.smb} onChange={(e) => set({ smb: e.target.checked })} />
            {t("printers.form.smb")}
          </label>
          <Field label={t("printers.form.rawPort")}>
            {(c) => (
              <select
                {...c}
                value={p.raw_port ?? ""}
                onChange={(e) => set({ raw_port: e.target.value ? Number(e.target.value) : null })}
              >
                <option value="">{t("printers.form.rawNone")}</option>
                {ports.map((port) => (
                  <option key={port} value={port}>
                    {port}
                  </option>
                ))}
              </select>
            )}
          </Field>
        </fieldset>

        <fieldset>
          <legend>{t("printers.form.access")}</legend>
          {ACCESS.map((a) => (
            <label key={a.id} className="check">
              <input type="radio" name="access" checked={p.access === a.id} onChange={() => set({ access: a.id })} />
              {t(`printers.form.${a.key}`)}
            </label>
          ))}
          {p.access === "chosen" && (
            <div className="printers-cols">
              <div>
                <strong>{t("printers.form.users")}</strong>
                {admin.users.map((u) => (
                  <label key={u.id} className="check">
                    <input
                      type="checkbox"
                      checked={p.users.includes(u.id)}
                      onChange={(e) => set({ users: toggle(p.users, u.id, e.target.checked) })}
                    />
                    {u.name}
                    {u.email && u.email !== u.name ? <span className="muted"> {u.email}</span> : null}
                  </label>
                ))}
              </div>
              {admin.groups.length > 0 && (
                <div>
                  <strong>{t("printers.form.groups")}</strong>
                  {admin.groups.map((g) => (
                    <label key={g.id} className="check">
                      <input
                        type="checkbox"
                        checked={p.groups.includes(g.id)}
                        onChange={(e) => set({ groups: toggle(p.groups, g.id, e.target.checked) })}
                      />
                      {g.name}
                    </label>
                  ))}
                </div>
              )}
            </div>
          )}
        </fieldset>

        <fieldset>
          <legend>{t("printers.form.defaults")}</legend>
          <div className="printers-cols">
            <Field label={t("printers.form.media")}>
              {(c) => (
                <select
                  {...c}
                  value={p.defaults.media}
                  onChange={(e) => set({ defaults: { ...p.defaults, media: e.target.value } })}
                >
                  {MEDIA.map((m) => (
                    <option key={m} value={m}>
                      {t(`printers.media.${m}`)}
                    </option>
                  ))}
                </select>
              )}
            </Field>
            <Field label={t("printers.form.sides")}>
              {(c) => (
                <select
                  {...c}
                  value={p.defaults.sides}
                  onChange={(e) => set({ defaults: { ...p.defaults, sides: e.target.value } })}
                >
                  {SIDES.map((s) => (
                    <option key={s} value={s}>
                      {t(`printers.sides.${s}`)}
                    </option>
                  ))}
                </select>
              )}
            </Field>
            <Field label={t("printers.form.color")}>
              {(c) => (
                <select
                  {...c}
                  value={p.defaults.color}
                  onChange={(e) => set({ defaults: { ...p.defaults, color: e.target.value } })}
                >
                  {COLOR.map((s) => (
                    <option key={s} value={s}>
                      {t(`printers.colors.${s}`)}
                    </option>
                  ))}
                </select>
              )}
            </Field>
          </div>
          <label className="check">
            <input type="checkbox" checked={p.default} onChange={(e) => set({ default: e.target.checked })} />
            {t("printers.form.isDefault")}
          </label>
        </fieldset>
        {error && (
          <p className="field-error" role="alert">
            {error}
          </p>
        )}
      </form>
    </Dialog>
  );
}
