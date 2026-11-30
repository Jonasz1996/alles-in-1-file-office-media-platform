// /agenda: je afspraken per maand, je contacten en hoe je een app verbindt (BACKLOG punt 11).
// Afspraken maken, wijzigen en verwijderen kan hier ook (BACKLOG punt 17, EventDialog.tsx);
// herhalingen, taken en contacten wijzig je in de app (DAVx⁵, iOS, Thunderbird). Onder Verbinden:
// importeren en exporteren als .ics of .vcf (BACKLOG punt 27). De default export is de pagina van de route, in een eigen chunk.

import { type JSX, useEffect, useState } from "react";
import { errorText, fmt, locale, t } from "../i18n";
import { Link } from "../links";
import type { RouteProps } from "../router";
import { Button, IconButton } from "../ui/Button";
import { EmptyState } from "../ui/EmptyState";
import { Field } from "../ui/Field";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { Tabs, tabPanelProps } from "../ui/Tabs";
import { toast } from "../ui/toast";
import {
  type AgendaEvent,
  byDay,
  type Contact,
  contacts,
  events,
  exportCollection,
  fullUrl,
  importInto,
  type Overview,
  overview,
} from "./api";
import "./agenda.css";
import { ContactDialog } from "./ContactDialog";
import { EventDialog } from "./EventDialog";
import { TasksTab } from "./TasksTab";

type Tab = "calendar" | "tasks" | "contacts" | "connect";
const PREFIX = "agenda";

function useLoad<T>(load: () => Promise<T>, deps: unknown[]): { data: T | null; error: string | null } {
  const [state, setState] = useState<{ data: T | null; error: string | null }>({ data: null, error: null });
  useEffect(() => {
    let live = true;
    setState({ data: null, error: null });
    load().then(
      (data) => live && setState({ data, error: null }),
      (e: unknown) => live && setState({ data: null, error: errorText(e) }),
    );
    return () => {
      live = false;
    };
  }, deps);
  return state;
}

function todayKey(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function monthTitle(year: number, month: number): string {
  return new Intl.DateTimeFormat(locale(), { month: "long", year: "numeric" }).format(new Date(year, month, 1));
}

function dayTitle(key: string): string {
  const [y, m, d] = key.split("-").map(Number);
  return new Intl.DateTimeFormat(locale(), { weekday: "long", day: "numeric", month: "long" }).format(new Date(y, m - 1, d));
}

function EventRow({ e, color, onOpen }: { e: AgendaEvent; color: string | null; onOpen: () => void }): JSX.Element {
  const time = e.all_day ? t("agenda.calendar.allDay") : `${fmt.time(e.starts_at)}${e.ends_at !== e.starts_at ? `–${fmt.time(e.ends_at)}` : ""}`;
  return (
    <li className="agenda-event">
      <span className="agenda-dot" style={color ? { background: color } : undefined} aria-hidden="true" />
      <span className="agenda-time muted">{time}</span>
      <span className="agenda-summary">
        <button type="button" className="link" onClick={onOpen}>
          {e.summary || t("agenda.calendar.untitled")}
        </button>
        {e.component === "VTODO" && <span className="agenda-badge">{t("agenda.calendar.task")}</span>}
        {e.repeats && <span className="agenda-badge">{t("agenda.calendar.repeats")}</span>}
      </span>
    </li>
  );
}

function CalendarTab({ info }: { info: Overview | null }): JSX.Element {
  const now = new Date();
  const [ym, setYm] = useState({ y: now.getFullYear(), m: now.getMonth() });
  // BACKLOG punt 17: na bewaren of verwijderen de maand opnieuw laden
  const [version, setVersion] = useState(0);
  const [editing, setEditing] = useState<{ id: string | null; day: string } | null>(null);
  const { data, error } = useLoad(() => events(ym.y, ym.m), [ym.y, ym.m, version]);
  const today = todayKey();
  const colors = new Map((info?.calendars ?? []).map((c) => [c.id, c.color]));
  const move = (d: number) => setYm(({ y, m }) => ({ y: m + d < 0 ? y - 1 : m + d > 11 ? y + 1 : y, m: (m + d + 12) % 12 }));
  return (
    <>
      <div className="agenda-month">
        <IconButton icon="chevron-left" label={t("agenda.calendar.prev")} onClick={() => move(-1)} />
        <h2>{monthTitle(ym.y, ym.m)}</h2>
        <IconButton icon="chevron-right" label={t("agenda.calendar.next")} onClick={() => move(1)} />
        <Button variant="ghost" onClick={() => setYm({ y: now.getFullYear(), m: now.getMonth() })}>
          {t("agenda.calendar.today")}
        </Button>
        {info && info.calendars.length > 0 && (
          <Button variant="primary" onClick={() => setEditing({ id: null, day: today })}>
            {t("agenda.edit.new")}
          </Button>
        )}
      </div>
      {error && <p className="field-error">{error}</p>}
      {!data && !error && <Spinner />}
      {data && data.length === 0 && <p className="muted">{t("agenda.calendar.empty")}</p>}
      {data &&
        byDay(data).map(([day, list]) => (
          <section key={day} className="agenda-day">
            <h3>{dayTitle(day)}</h3>
            <ul>
              {list.map((e) => (
                <EventRow key={e.id} e={e} color={colors.get(e.calendar_id) ?? null} onOpen={() => setEditing({ id: e.id, day })} />
              ))}
            </ul>
          </section>
        ))}
      {editing && info && (
        <EventDialog
          eventId={editing.id}
          day={editing.day}
          calendars={info.calendars}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null);
            setVersion((v) => v + 1);
          }}
        />
      )}
    </>
  );
}

function ContactsTab({ info }: { info: Overview | null }): JSX.Element {
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  useEffect(() => {
    const id = window.setTimeout(() => setQuery(q), 250);
    return () => window.clearTimeout(id);
  }, [q]);
  // BACKLOG punt 18: na bewaren of verwijderen opnieuw laden
  const [version, setVersion] = useState(0);
  const [editing, setEditing] = useState<{ id: string | null } | null>(null);
  const { data, error } = useLoad<Contact[]>(() => contacts(query), [query, version]);
  return (
    <>
      <div className="agenda-month">
        <Field label={t("agenda.contacts.search")}>
          {(c) => <input {...c} type="search" value={q} onChange={(e) => setQ(e.target.value)} />}
        </Field>
        {info && info.addressbooks.length > 0 && (
          <Button variant="primary" onClick={() => setEditing({ id: null })}>
            {t("agenda.contactEdit.new")}
          </Button>
        )}
      </div>
      {error && <p className="field-error">{error}</p>}
      {!data && !error && <Spinner />}
      {data && data.length === 0 && <p className="muted">{query ? t("agenda.contacts.none") : t("agenda.contacts.empty")}</p>}
      {data && data.length > 0 && (
        <ul className="agenda-contacts">
          {data.map((c) => (
            <li key={c.id}>
              <button type="button" className="link agenda-contact-name" onClick={() => setEditing({ id: c.id })}>
                {c.name}
              </button>
              {c.org && <span className="muted"> · {c.org}</span>}
              {c.emails.map((m) => (
                <div key={m}>
                  <span className="muted">{t("agenda.contacts.email")}: </span>
                  <a href={`mailto:${m}`}>{m}</a>
                </div>
              ))}
              {c.phones.map((p) => (
                <div key={p}>
                  <span className="muted">{t("agenda.contacts.phone")}: </span>
                  <a href={`tel:${p.replace(/\s/g, "")}`}>{p}</a>
                </div>
              ))}
            </li>
          ))}
        </ul>
      )}
      {editing && info && (
        <ContactDialog
          contactId={editing.id}
          books={info.addressbooks}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null);
            setVersion((v) => v + 1);
          }}
        />
      )}
    </>
  );
}

function CopyRow({ label, value }: { label: string; value: string }): JSX.Element {
  const copy = async () => {
    try {
      if (!navigator.clipboard) throw new Error("clipboard");
      await navigator.clipboard.writeText(value);
      toast(t("agenda.connect.copied"));
    } catch {
      /* zonder klembord: de tekst staat er om te selecteren */
    }
  };
  return (
    <div className="agenda-copy">
      <dt>{label}</dt>
      <dd>
        <code>{value}</code>
        <Button variant="ghost" icon="copy" onClick={copy}>
          {t("agenda.connect.copy")}
        </Button>
      </dd>
    </div>
  );
}

function ConnectTab({ info, onChanged }: { info: Overview | null; onChanged: () => void }): JSX.Element {
  if (!info) return <Spinner />;
  const origin = window.location.origin;
  const count = (n: number) => t("agenda.connect.items", { n });
  return (
    <>
      <p>{t("agenda.connect.intro")}</p>
      <p>
        <Link to="/account">{t("agenda.connect.appPassword")}</Link>
      </p>
      <dl className="agenda-urls">
        <CopyRow label={t("agenda.connect.server")} value={origin} />
        <CopyRow label={t("agenda.connect.login")} value={info.login} />
        <CopyRow label={t("agenda.connect.caldav")} value={fullUrl(origin, info.caldav)} />
        <CopyRow label={t("agenda.connect.carddav")} value={fullUrl(origin, info.carddav)} />
      </dl>
      <ul className="agenda-help">
        <li>{t("agenda.connect.android")}</li>
        <li>{t("agenda.connect.apple")}</li>
        <li>{t("agenda.connect.thunderbird")}</li>
      </ul>
      <h2>{t("agenda.transfer.title")}</h2>
      <p className="muted">{t("agenda.transfer.intro")}</p>
      <ul className="agenda-collections">
        {[...info.calendars, ...info.addressbooks].map((c) => (
          <TransferRow key={c.id} c={c} count={count(c.items)} onDone={onChanged} />
        ))}
      </ul>
    </>
  );
}

/** Eén agenda of adresboek: exporteren als bestand, of een .ics/.vcf importeren (BACKLOG punt 27). */
function TransferRow({ c, count, onDone }: { c: Overview["calendars"][number]; count: string; onDone: () => void }): JSX.Element {
  const [busy, setBusy] = useState(false);
  const ext = c.kind === "calendar" ? ".ics" : ".vcf";

  async function run(work: () => Promise<void>) {
    setBusy(true);
    try {
      await work();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(false);
    }
  }

  function pick() {
    const input = document.createElement("input");
    input.type = "file";
    input.accept = c.kind === "calendar" ? ".ics,text/calendar" : ".vcf,text/vcard";
    input.onchange = () => {
      const file = input.files?.[0];
      if (!file) return;
      void run(async () => {
        const r = await importInto(c.id, await file.text());
        toast(t("agenda.transfer.done", { added: r.added, updated: r.updated }));
        if (r.failed.length) toast(t("agenda.transfer.failed", { n: r.failed.length }), { kind: "error" });
        onDone();
      });
    };
    input.click();
  }

  return (
    <li>
      <span>
        {c.name} <span className="muted">({count})</span>
      </span>{" "}
      <Button busy={busy} onClick={() => void run(() => exportCollection(c.id, `${c.name}${ext}`))}>
        {t("agenda.transfer.export", { ext })}
      </Button>{" "}
      <Button busy={busy} onClick={pick}>
        {t("agenda.transfer.import", { ext })}
      </Button>
    </li>
  );
}

export default function AgendaPage(_props: RouteProps): JSX.Element {
  const [tab, setTab] = useState<Tab>("calendar");
  // Na een import opnieuw laden (de aantallen per agenda en adresboek)
  const [round, setRound] = useState(0);
  const { data: info, error } = useLoad(overview, [round]);
  const tabs = (["calendar", "tasks", "contacts", "connect"] as const).map((id) => ({ id, label: t(`agenda.tabs.${id}`) }));
  return (
    <div className="agenda-page">
      <PageTitle>{t("agenda.title")}</PageTitle>
      <p className="muted">{t("agenda.intro")}</p>
      {error && <EmptyState icon="warning" title={error} />}
      <Tabs label={t("agenda.tabs.label")} tabs={tabs} current={tab} onSelect={(id) => setTab(id as Tab)} idPrefix={PREFIX} />
      <div {...tabPanelProps(PREFIX, tab)}>
        {tab === "calendar" && <CalendarTab info={info} />}
        {tab === "tasks" && <TasksTab info={info} />}
        {tab === "contacts" && <ContactsTab info={info} />}
        {tab === "connect" && <ConnectTab info={info} onChanged={() => setRound((n) => n + 1)} />}
      </div>
    </div>
  );
}
