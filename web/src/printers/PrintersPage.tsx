// /printers (plugin printserver, docs/printserver.md): de printers waarop je mag printen, hoe je ze
// op een toestel zet (AirPrint, Android, Windows, Linux) en je opdrachten. Een beheerder ziet
// daaronder Beheer: de stand van CUPS, printers toevoegen of zoeken in het netwerk, drivers,
// protocollen en wie mag printen (PrinterForm.tsx).
import { type JSX, useCallback, useEffect, useState } from "react";
import { useCurrentUser } from "../currentUser";
import { errorText, fmt, type MessageKey, t } from "../i18n";
import { Link } from "../links";
import type { RouteProps } from "../router";
import { ToolsTabs } from "../tools/ToolsTabs";
import { Button, IconButton } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { confirm } from "../ui/dialogs";
import { Icon } from "../ui/Icon";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import {
  type AdminView,
  applyAll,
  cancelJob,
  deletePrinter,
  discover,
  driverKind,
  type Found,
  getAdmin,
  getJobs,
  getPrinters,
  type Job,
  newPrinter,
  type Printer,
  type PrinterView,
  type PrintersView,
  testPage,
} from "./api";
import { PrinterForm } from "./PrinterForm";
import "./printers.css";

const PRINTER_STATES = ["idle", "processing", "stopped"] as const;
const JOB_STATES = ["pending", "held", "processing", "stopped", "canceled", "aborted", "completed"] as const;

export function stateKey(state: string): MessageKey {
  return (PRINTER_STATES as readonly string[]).includes(state)
    ? (`printers.state.${state as (typeof PRINTER_STATES)[number]}` as const)
    : "printers.state.unknown";
}

export function jobStateKey(state: string): MessageKey {
  return (JOB_STATES as readonly string[]).includes(state)
    ? (`printers.jobs.state.${state as (typeof JOB_STATES)[number]}` as const)
    : "printers.jobs.state.unknown";
}

async function copy(text: string) {
  try {
    await navigator.clipboard.writeText(text);
    toast(t("printers.copied"), { kind: "ok" });
  } catch (e) {
    toast(errorText(e), { kind: "error" });
  }
}

/** De adressen en per soort toestel hoe je de printer toevoegt. */
export function connectLines(p: PrinterView): { key: keyof PrinterView["urls"]; value: string }[] {
  const keys = ["ipp", "ipps", "smb", "lpd", "raw"] as const;
  return keys.filter((k) => p.urls[k]).map((k) => ({ key: k, value: p.urls[k] }));
}

function PrinterCard({ p }: { p: PrinterView }): JSX.Element {
  const lines = connectLines(p);
  const http = p.urls.ipp.replace(/^ipp:/, "http:");
  return (
    <article className="printer-card" data-printer={p.name}>
      <header>
        <Icon name="printer" size={24} />
        <div>
          <h3>{p.info || p.name}</h3>
          {p.location && <p className="muted">{p.location}</p>}
        </div>
      </header>
      <p className={`printer-state printer-${p.state}`}>
        {t(stateKey(p.state))}
        {p.state_message && <span className="muted"> · {p.state_message}</span>}
        {p.jobs > 0 && <span className="muted"> · {t("printers.waiting", { n: p.jobs })}</span>}
      </p>
      <p className="printer-badges">
        {p.default && <span className="badge">{t("printers.badge.default")}</span>}
        <span className="badge">{t(p.needs_login ? "printers.badge.login" : "printers.badge.lan")}</span>
        {p.color && <span className="badge">{t("printers.badge.color")}</span>}
        {p.duplex && <span className="badge">{t("printers.badge.duplex")}</span>}
      </p>
      {lines.length > 0 && (
        <details className="printer-connect">
          <summary>{t("printers.connect")}</summary>
          <dl>
            {lines.map((l) => (
              <div key={l.key}>
                <dt>{t(`printers.urls.${l.key}`)}</dt>
                <dd>
                  <code>{l.value}</code>
                  <IconButton icon="copy" label={t("printers.copy")} onClick={() => void copy(l.value)} />
                </dd>
              </div>
            ))}
          </dl>
          <ul className="printer-how">
            <li>{t("printers.how.apple", { name: p.name })}</li>
            <li>{t("printers.how.android")}</li>
            {p.urls.ipp && <li>{t("printers.how.windows", { url: http })}</li>}
            {p.urls.smb && <li>{t("printers.how.windowsSmb", { smb: p.urls.smb })}</li>}
            {p.urls.ipp && <li>{t("printers.how.linux", { name: p.name, url: p.urls.ipp })}</li>}
            {p.needs_login && <li>{t("printers.how.login")}</li>}
          </ul>
        </details>
      )}
    </article>
  );
}

function JobsSection({ admin, tick }: { admin: boolean; tick: number }): JSX.Element {
  const [done, setDone] = useState(false);
  const [all, setAll] = useState(false);
  const [jobs, setJobs] = useState<Job[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [again, setAgain] = useState(0);

  useEffect(() => {
    let live = true;
    setError(null);
    getJobs(done, all && admin).then(
      (j) => live && setJobs(j),
      (e) => live && setError(errorText(e)),
    );
    return () => {
      live = false;
    };
  }, [done, all, admin, tick, again]);

  async function cancel(job: Job) {
    try {
      await cancelJob(job.id);
      toast(t("printers.jobs.canceled", { id: job.id }), { kind: "ok" });
      setAgain((n) => n + 1);
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  return (
    <section className="printers-jobs">
      <h2>{t("printers.jobs.title")}</h2>
      <p className="printers-row">
        <Button variant={done ? "default" : "primary"} onClick={() => setDone(false)}>
          {t("printers.jobs.open")}
        </Button>
        <Button variant={done ? "primary" : "default"} onClick={() => setDone(true)}>
          {t("printers.jobs.done")}
        </Button>
        {admin && (
          <label className="check">
            <input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} />
            {t("printers.jobs.all")}
          </label>
        )}
      </p>
      {error && <p role="alert">{error}</p>}
      {!jobs && !error && <Spinner />}
      {jobs && jobs.length === 0 && <p className="muted">{t("printers.jobs.none")}</p>}
      {jobs && jobs.length > 0 && (
        <ul className="printers-joblist">
          {jobs.map((j) => (
            <li key={j.id}>
              <span className="printers-jobname">{j.name || `#${j.id}`}</span>
              <span className="muted">
                {j.printer} · {t(jobStateKey(j.state))}
                {j.created && <> · {fmt.dateTime(j.created)}</>}
                {j.size_kb > 0 && <> · {t("printers.jobs.size", { kb: j.size_kb })}</>}
                {!j.mine && j.user && <> · {t("printers.jobs.from", { user: j.user })}</>}
              </span>
              {!done && (j.mine || admin) && (
                <Button variant="ghost" icon="close" onClick={() => void cancel(j)}>
                  {t("printers.jobs.cancel")}
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function DiscoverDialog({ onPick, onClose }: { onPick(f: Found): void; onClose(): void }): JSX.Element {
  const [found, setFound] = useState<Found[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    discover().then(
      (f) => live && setFound(f),
      (e) => live && setError(errorText(e)),
    );
    return () => {
      live = false;
    };
  }, []);
  return (
    <Dialog title={t("printers.discover.title")} size="m" onClose={onClose}>
      {!found && !error && (
        <p>
          <Spinner inline /> {t("printers.discover.searching")}
        </p>
      )}
      {error && <p role="alert">{error}</p>}
      {found && found.length === 0 && <p className="muted">{t("printers.discover.none")}</p>}
      {found && found.length > 0 && (
        <ul className="printers-found">
          {found.map((f) => (
            <li key={f.uri}>
              <div>
                <strong>{f.name}</strong>
                <span className="muted">
                  {" "}
                  {f.make && f.make !== f.name ? `${f.make} · ` : ""}
                  <code>{f.uri}</code>
                  {f.driverless && ` · ${t("printers.discover.driverless")}`}
                </span>
              </div>
              <Button onClick={() => onPick(f)}>
                {t("printers.discover.add")}
              </Button>
            </li>
          ))}
        </ul>
      )}
    </Dialog>
  );
}

function AdminSection({ tick, onChanged }: { tick: number; onChanged(): void }): JSX.Element {
  const [view, setView] = useState<AdminView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState<{ old: string; printer: Printer } | null>(null);
  const [searching, setSearching] = useState(false);
  const [again, setAgain] = useState(0);

  useEffect(() => {
    let live = true;
    getAdmin().then(
      (v) => live && setView(v),
      (e) => live && setError(errorText(e)),
    );
    return () => {
      live = false;
    };
  }, [tick, again]);

  const changed = useCallback(() => {
    setAgain((n) => n + 1);
    onChanged();
  }, [onChanged]);

  async function remove(p: Printer) {
    const ok = await confirm({
      title: t("printers.admin.deleteTitle", { name: p.name }),
      message: t("printers.admin.deleteText"),
      confirm: t("printers.admin.delete"),
      danger: true,
    });
    if (!ok) return;
    try {
      await deletePrinter(p.name);
      toast(t("printers.admin.deleted", { name: p.name }), { kind: "ok" });
      changed();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  async function test(p: Printer) {
    try {
      const r = await testPage(p.name);
      toast(t("printers.admin.testSent", { job: r.job }), { kind: "ok" });
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  async function apply() {
    try {
      await applyAll();
      toast(t("printers.admin.applied"), { kind: "ok" });
      setTimeout(changed, 3000);
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  const names = view?.printers.map((p) => p.name) ?? [];
  const st = view?.status;
  const ports = st ? Object.entries(st.listening).map(([k, v]) => `${k} ${v}`) : [];
  return (
    <section className="printers-admin">
      <h2>{t("printers.admin.title")}</h2>
      {error && <p role="alert">{error}</p>}
      {!view && !error && <Spinner />}
      {view && st && (
        <>
          <p className={st.cups ? "printers-ok" : "printers-warn"}>
            <Icon name={st.cups ? "check" : "warning"} size={16} />{" "}
            {st.cups ? t("printers.admin.cupsOk") : `${t("printers.admin.cupsDown")}: ${st.cups_error}`}
          </p>
          {ports.length > 0 && (
            <p className="muted">
              {t("printers.admin.listening", { ports: ports.join(", ") })}
              {st.tls && <> · {t("printers.admin.tls")}</>}
            </p>
          )}
          {Object.entries(st.listen_errors).map(([k, v]) => (
            <p key={k} className="printers-warn">
              {k}: {v}
            </p>
          ))}
          <p className="printers-row">
            <Button variant="primary" onClick={() => setEditing({ old: "", printer: newPrinter(undefined, names) })}>
              {t("printers.admin.add")}
            </Button>
            <Button icon="search" onClick={() => setSearching(true)}>
              {t("printers.admin.discover")}
            </Button>
            <Button icon="rotate" onClick={() => void apply()}>
              {t("printers.admin.apply")}
            </Button>
          </p>
          <p className="muted">
            <Link to="/beheer/plugins">{t("printers.admin.settings")}</Link>
          </p>
          {view.printers.length > 0 && (
            <div className="table-wrap">
              <table className="printers-table">
                <thead>
                  <tr>
                    <th>{t("printers.form.name")}</th>
                    <th className="wide-only">{t("printers.admin.device")}</th>
                    <th className="wide-only">{t("printers.admin.driver")}</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {view.printers.map((p) => (
                    <tr key={p.name}>
                      <td>
                        <strong>{p.name}</strong>
                        {p.info && <span className="muted"> · {p.info}</span>}
                        {st.printer_errors[p.name] && (
                          <p className="printers-warn" role="alert">
                            {st.printer_errors[p.name]}
                          </p>
                        )}
                      </td>
                      <td className="wide-only">
                        <code>{p.uri}</code>
                      </td>
                      <td className="wide-only">{t(`printers.form.drivers.${driverKind(p.driver)}`).split(":")[0]}</td>
                      <td className="printers-actions">
                        <Button variant="ghost" onClick={() => setEditing({ old: p.name, printer: p })}>
                          {t("printers.admin.edit")}
                        </Button>
                        <Button variant="ghost" onClick={() => void test(p)}>
                          {t("printers.admin.test")}
                        </Button>
                        <Button variant="ghost" icon="trash" onClick={() => void remove(p)}>
                          {t("printers.admin.delete")}
                        </Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
      {searching && (
        <DiscoverDialog
          onClose={() => setSearching(false)}
          onPick={(f) => {
            setSearching(false);
            setEditing({ old: "", printer: newPrinter(f, names) });
          }}
        />
      )}
      {editing && view && (
        <PrinterForm
          initial={editing.printer}
          oldName={editing.old}
          admin={view}
          onClose={() => setEditing(null)}
          onSaved={(p) => {
            setEditing(null);
            toast(t("printers.admin.saved", { name: p.name }), { kind: "ok" });
            changed();
          }}
        />
      )}
    </section>
  );
}

export default function PrintersPage(_: RouteProps): JSX.Element {
  const user = useCurrentUser();
  const admin = user?.role === "admin";
  const [view, setView] = useState<PrintersView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    let live = true;
    setError(null);
    getPrinters().then(
      (v) => live && setView(v),
      (e) => live && setError(errorText(e)),
    );
    return () => {
      live = false;
    };
  }, [tick]);

  const reload = useCallback(() => setTick((n) => n + 1), []);
  return (
    <main className="wide printers-page">
      <PageTitle
        actions={
          <Button icon="rotate" onClick={reload}>
            {t("printers.refresh")}
          </Button>
        }
      >
        {t("printers.title")}
      </PageTitle>
      <ToolsTabs current="printers" />
      <p className="muted">{t("printers.intro")}</p>
      {error && <p role="alert">{error}</p>}
      {!view && !error && <Spinner />}
      {view && !view.cups && <p className="printers-warn">{t("printers.notRunning")}</p>}
      {view && view.printers.length === 0 && (
        <p className="muted">{admin ? t("printers.noneAdmin") : `${t("printers.none")} ${t("printers.askAdmin")}`}</p>
      )}
      {view && view.printers.length > 0 && (
        <div className="printers-grid">
          {view.printers.map((p) => (
            <PrinterCard key={p.name} p={p} />
          ))}
        </div>
      )}
      <JobsSection admin={admin} tick={tick} />
      {admin && <AdminSection tick={tick} onChanged={reload} />}
    </main>
  );
}
