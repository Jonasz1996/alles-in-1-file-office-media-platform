// /agenda: je afspraken per maand, je contacten en hoe je een app verbindt (BACKLOG punt 11).
// Afspraken maken, wijzigen en verwijderen kan hier ook (BACKLOG punt 17, EventDialog.tsx);
// herhalingen, taken en contacten wijzig je in de app (DAVx⁵, iOS, Thunderbird). Onder Verbinden:
// importeren en exporteren als .ics of .vcf (BACKLOG punt 27). De default export is de pagina van de route, in een eigen chunk.

import { type FormEvent, type JSX, lazy, Suspense, useEffect, useState } from "react";
import { errorText, fmt, locale, t } from "../i18n";
import { Link } from "../links";
import { usePlugins } from "../plugins";
import type { RouteProps } from "../router";
import { Button, IconButton } from "../ui/Button";
import { EmptyState } from "../ui/EmptyState";
import { Field } from "../ui/Field";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { Tabs, tabPanelProps } from "../ui/Tabs";
import { useShortcuts } from "../ui/keys";
import { toast } from "../ui/toast";
import {
  type AgendaEvent,
  byDay,
  type Contact,
  dayKey,
  contacts,
  type DavCollection,
  editCollection,
  events,
  exportCollection,
  forEvents,
  fullUrl,
  getFeed,
  newFeed,
  stopFeed,
  importInto,
  leaveShared,
  type Overview,
  overview,
  REFRESH_CHOICES,
  refreshSubscription,
  type SearchHit,
  searchAgenda,
  setShowBirthdays,
  showBirthdays,
  subscribe,
  takeover,
  unsubscribe,
  isWaste,
  writable,
} from "./api";
import "./agenda.css";
import { ContactDialog } from "./ContactDialog";
import { ShareCalendar } from "./ShareCalendar";
import { EventDialog } from "./EventDialog";
import { TasksTab } from "./TasksTab";

// Plugin afvalkalender: eigen chunk, alleen geladen als de plugin aan staat
const WasteCalendar = lazy(() => import("./WasteCalendar"));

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
  if (e.component === "BDAY") {
    const name = e.summary || t("agenda.calendar.untitled");
    return (
      <li className="agenda-event agenda-birthday">
        <span className="agenda-dot" aria-hidden="true" />
        <span className="agenda-time muted">{t("agenda.calendar.allDay")}</span>
        <span className="agenda-summary">
          {e.age ? t("agenda.birthdays.withAge", { name, age: e.age }) : t("agenda.birthdays.line", { name })}
        </span>
      </li>
    );
  }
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

/** Zoekresultaten (BACKLOG punt 58): datum, titel en plaats; een afspraak opent zoals in de maand. */
function SearchResults({ query, version, onOpen }: { query: string; version: number; onOpen(id: string, day: string): void }): JSX.Element {
  const { data, error } = useLoad(() => searchAgenda(query), [query, version]);
  if (error) return <p className="field-error">{error}</p>;
  if (!data) return <Spinner />;
  if (data.length === 0) return <p className="muted">{t("agenda.search.none")}</p>;
  return (
    <section aria-label={t("agenda.search.results")} className="agenda-day">
      <ul>
        {data.map((h: SearchHit) => {
          const day = dayKey(h);
          return (
            <li key={`${h.id}-${h.starts_at}`} className="agenda-event">
              <span className="agenda-time muted">{h.all_day ? fmt.date(`${day}T12:00:00`) : fmt.dateTime(h.starts_at)}</span>
              <span className="agenda-summary">
                {h.component === "VEVENT" ? (
                  <button type="button" className="link" onClick={() => onOpen(h.id, day)}>
                    {h.summary || t("agenda.calendar.untitled")}
                  </button>
                ) : (
                  h.summary || t("agenda.calendar.untitled")
                )}
                {h.component === "VTODO" && <span className="agenda-badge">{t("agenda.calendar.task")}</span>}
                {h.repeats && <span className="agenda-badge">{t("agenda.calendar.repeats")}</span>}
                {h.location && <span className="muted"> · {h.location}</span>}
              </span>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

function CalendarTab({ info }: { info: Overview | null }): JSX.Element {
  const now = new Date();
  const [ym, setYm] = useState({ y: now.getFullYear(), m: now.getMonth() });
  // BACKLOG punt 17: na bewaren of verwijderen de maand opnieuw laden
  const [version, setVersion] = useState(0);
  const [editing, setEditing] = useState<{ id: string | null; day: string } | null>(null);
  const [birthdays, setBirthdays] = useState(showBirthdays);
  const { data, error } = useLoad(() => events(ym.y, ym.m, birthdays), [ym.y, ym.m, version, birthdays]);
  const today = todayKey();
  const colors = new Map((info?.calendars ?? []).map((c) => [c.id, c.color]));
  // ?zoek=: van de suggesties bovenaan (Ctrl+F)
  const [q, setQ] = useState(() => new URLSearchParams(window.location.search).get("zoek") ?? "");
  const [query, setQuery] = useState(() => q.trim());
  useEffect(() => {
    const id = window.setTimeout(() => setQuery(q.trim()), 250);
    return () => window.clearTimeout(id);
  }, [q]);
  const searching = query.length >= 2;
  const move = (d: number) => setYm(({ y, m }) => ({ y: m + d < 0 ? y - 1 : m + d > 11 ? y + 1 : y, m: (m + d + 12) % 12 }));
  // Sneltoetsen (UX 1-12): N nieuwe afspraak, T vandaag, J en K de vorige en volgende maand
  useShortcuts(
    [
      {
        combo: "n",
        label: t("agenda.keys.new"),
        when: () => !!info && forEvents(info.calendars).length > 0,
        run: () => setEditing({ id: null, day: today }),
      },
      { combo: "t", label: t("agenda.keys.today"), run: () => setYm({ y: now.getFullYear(), m: now.getMonth() }) },
      { combo: "j", label: t("agenda.keys.prev"), run: () => move(-1) },
      { combo: "k", label: t("agenda.keys.next"), run: () => move(1) },
    ],
    { scope: "agenda", enabled: editing === null },
  );
  return (
    <>
      <div className="agenda-month">
        <IconButton icon="chevron-left" label={t("agenda.calendar.prev")} onClick={() => move(-1)} />
        <h2>{monthTitle(ym.y, ym.m)}</h2>
        <IconButton icon="chevron-right" label={t("agenda.calendar.next")} onClick={() => move(1)} />
        <Button variant="ghost" onClick={() => setYm({ y: now.getFullYear(), m: now.getMonth() })}>
          {t("agenda.calendar.today")}
        </Button>
        <label className="check agenda-birthdays-toggle">
          <input
            type="checkbox"
            checked={birthdays}
            onChange={(e) => {
              setBirthdays(e.target.checked);
              setShowBirthdays(e.target.checked);
            }}
          />
          {t("agenda.birthdays.show")}
        </label>
        {info && forEvents(info.calendars).length > 0 && (
          <Button variant="primary" onClick={() => setEditing({ id: null, day: today })}>
            {t("agenda.edit.new")}
          </Button>
        )}
      </div>
      <div className="agenda-search">
        <Field label={t("agenda.search.label")}>
          {(c) => <input {...c} type="search" value={q} maxLength={100} onChange={(e) => setQ(e.target.value)} />}
        </Field>
      </div>
      {searching && <SearchResults query={query} version={version} onOpen={(id, day) => setEditing({ id, day })} />}
      {!searching && error && <p className="field-error">{error}</p>}
      {!searching && !data && !error && <Spinner />}
      {!searching && data && data.length === 0 && <p className="muted">{t("agenda.calendar.empty")}</p>}
      {!searching &&
        data &&
        byDay(data).map(([day, list]) => (
          <section key={day} className="agenda-day">
            <h3>{dayTitle(day)}</h3>
            <ul>
              {list.map((e) => (
                <EventRow key={`${e.id}-${e.starts_at}`} e={e} color={colors.get(e.calendar_id) ?? null} onOpen={() => setEditing({ id: e.id, day })} />
              ))}
            </ul>
          </section>
        ))}
      {editing && info && (
        <EventDialog
          eventId={editing.id}
          day={editing.day}
          calendars={forEvents(info.calendars)}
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
        {[...writable(info.calendars), ...info.addressbooks].filter((c) => !c.owner_name).map((c) => (
          <TransferRow key={c.id} c={c} count={count(c.items)} onDone={onChanged} />
        ))}
      </ul>
      <Takeover onDone={onChanged} />
      <Feeds calendars={writable(info.calendars).filter((c) => !c.owner_name && !c.source_url)} origin={origin} />
      <Subscriptions list={info.calendars.filter((c) => c.source_url && !c.owner_name)} count={count} onChanged={onChanged} />
      <Waste onChanged={onChanged} />
      <Sharing collections={[...info.calendars, ...info.addressbooks]} onChanged={onChanged} />
    </>
  );
}

/** Het iCal-adres van een eigen agenda (docs/agenda-plugin.md): voor een homepagina of een app die
 * alleen een iCal-adres kan volgen. Zonder inloggen, met een geheime sleutel in het adres. */
function Feeds({ calendars, origin }: { calendars: DavCollection[]; origin: string }): JSX.Element | null {
  if (calendars.length === 0) return null;
  return (
    <section aria-labelledby="agenda-feed">
      <h2 id="agenda-feed">{t("agenda.feed.heading")}</h2>
      <p className="muted">{t("agenda.feed.intro")}</p>
      <ul className="agenda-collections">
        {calendars.map((c) => (
          <FeedRow key={c.id} c={c} origin={origin} />
        ))}
      </ul>
    </section>
  );
}

function FeedRow({ c, origin }: { c: DavCollection; origin: string }): JSX.Element {
  const [path, setPath] = useState<string | null | undefined>(undefined);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    getFeed(c.id).then(
      (f) => setPath(f.path),
      () => setPath(null),
    );
  }, [c.id]);

  async function run(action: () => Promise<string | null>, done: string) {
    setBusy(true);
    try {
      setPath(await action());
      toast(done);
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(false);
    }
  }

  const make = () => run(async () => (await newFeed(c.id)).path, t("agenda.feed.made"));
  const stop = () =>
    run(async () => {
      await stopFeed(c.id);
      return null;
    }, t("agenda.feed.stopped"));

  return (
    <li>
      <span>{c.name}</span>{" "}
      {path === undefined ? (
        <Spinner />
      ) : path === null ? (
        <Button onClick={() => void make()} disabled={busy}>
          {t("agenda.feed.make")}
        </Button>
      ) : (
        <>
          <dl className="agenda-urls">
            <CopyRow label={t("agenda.feed.url")} value={fullUrl(origin, path)} />
          </dl>
          <Button variant="ghost" onClick={() => void make()} disabled={busy}>
            {t("agenda.feed.renew")}
          </Button>{" "}
          <Button variant="ghost" onClick={() => void stop()} disabled={busy}>
            {t("agenda.feed.stop")}
          </Button>
        </>
      )}
    </li>
  );
}

/** Agenda's en adresboeken delen (BACKLOG punt 14 en 35): je eigen met een knop Delen, en wat
 * anderen met jou deelden, met een knop Verlaten (punt 36). */
function Sharing({
  collections,
  onChanged,
}: {
  collections: Overview["calendars"];
  onChanged: () => void;
}): JSX.Element {
  const [open, setOpen] = useState<string | null>(null);
  const own = collections.filter((c) => !c.owner_name && !c.source_url);
  const shared = collections.filter((c) => c.owner_name);

  async function leave(c: DavCollection) {
    try {
      await leaveShared(c.id);
      toast(t("agenda.share.left", { name: c.name }));
      onChanged();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  return (
    <section aria-labelledby="agenda-share">
      <h2 id="agenda-share">{t("agenda.share.heading")}</h2>
      <ul className="agenda-collections">
        {own.map((c) => (
          <li key={c.id}>
            <span>
              {c.name}
              {c.kind === "addressbook" && <span className="muted"> ({t("agenda.share.book")})</span>}
            </span>{" "}
            <Button onClick={() => setOpen(open === c.id ? null : c.id)} aria-expanded={open === c.id}>
              {t("agenda.share.button")}
            </Button>
            {open === c.id && <ShareCalendar c={c} onClose={() => setOpen(null)} />}
          </li>
        ))}
      </ul>
      {shared.length > 0 && (
        <>
          <h3>{t("agenda.share.withMe")}</h3>
          <ul className="agenda-collections">
            {shared.map((c) => (
              <li key={c.id}>
                {c.name} <span className="muted">({t("agenda.share.from", { name: c.owner_name ?? "" })}, {t(`agenda.share.${c.permission === "write" ? "write" : "read"}`)})</span>{" "}
                <Button variant="ghost" onClick={() => void leave(c)}>
                  {t("agenda.share.leave")}
                </Button>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}

/** De afvalkalender (plugin afvalkalender), alleen als die aan staat. */
function Waste({ onChanged }: { onChanged: () => void }): JSX.Element | null {
  const plugins = usePlugins();
  if (!plugins?.has("afvalkalender")) return null;
  return (
    <Suspense fallback={<Spinner />}>
      <WasteCalendar onAdded={onChanged} />
    </Suspense>
  );
}

type Minutes = (typeof REFRESH_CHOICES)[number];
const DEFAULT_COLOR = "#3b6fd4";

function everyText(m: number | null | undefined): string {
  const pick = (REFRESH_CHOICES as readonly number[]).includes(m ?? 60) ? ((m ?? 60) as Minutes) : 60;
  return t(`agenda.subscribe.minutes.${pick}`);
}

/** Kiezen hoe vaak een abonnement ververst. */
function EverySelect({ value, onChange }: { value: number; onChange: (m: number) => void }): JSX.Element {
  return (
    <Field label={t("agenda.subscribe.every")}>
      {(c) => (
        <select {...c} value={value} onChange={(e) => onChange(Number(e.target.value))}>
          {REFRESH_CHOICES.map((m) => (
            <option key={m} value={m}>
              {t(`agenda.subscribe.minutes.${m}`)}
            </option>
          ))}
        </select>
      )}
    </Field>
  );
}

/** Eén abonnement: naam, kleur en interval wijzigen, verversen, opzeggen. */
function SubscriptionRow({
  c,
  count,
  busy,
  run,
}: {
  c: DavCollection;
  count: (n: number) => string;
  busy: boolean;
  run: (work: () => Promise<unknown>, done: string) => Promise<void>;
}): JSX.Element {
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState(c.name);
  const [color, setColor] = useState(c.color ?? DEFAULT_COLOR);
  const [every, setEvery] = useState(c.refresh_minutes ?? 60);

  async function save(e: FormEvent) {
    e.preventDefault();
    await run(() => editCollection(c.id, { name: name.trim() || c.name, color, refresh_minutes: every }), t("agenda.subscribe.saved", { name: name.trim() || c.name }));
    setEditing(false);
  }

  return (
    <li>
      <span>
        <span className="agenda-dot" style={c.color ? { background: c.color } : undefined} aria-hidden="true" /> {c.name}{" "}
        <span className="muted">
          ({count(c.items)}
          {isWaste(c) ? `, ${t("agenda.subscribe.waste")}` : ""}) {t("agenda.subscribe.everyShort", { every: everyText(c.refresh_minutes) })}
        </span>
        {c.refresh_error && <span className="field-error"> {t("agenda.subscribe.error", { error: c.refresh_error })}</span>}
        {!c.refresh_error && c.refreshed_at && <span className="muted"> {t("agenda.subscribe.refreshed", { when: fmt.dateTime(c.refreshed_at) })}</span>}
      </span>{" "}
      <Button onClick={() => setEditing((v) => !v)} aria-expanded={editing}>
        {t("agenda.subscribe.edit")}
      </Button>{" "}
      <Button busy={busy} onClick={() => void run(() => refreshSubscription(c.id), t("agenda.subscribe.refreshedNow"))}>
        {t("agenda.subscribe.refresh")}
      </Button>{" "}
      <Button busy={busy} onClick={() => void run(() => unsubscribe(c.id), t("agenda.subscribe.removed", { name: c.name }))}>
        {t("agenda.subscribe.remove")}
      </Button>
      {editing && (
        <form className="agenda-subscribe" onSubmit={(e) => void save(e)}>
          <Field label={t("agenda.subscribe.name")}>
            {(p) => <input {...p} value={name} maxLength={200} onChange={(e) => setName(e.target.value)} />}
          </Field>
          <Field label={t("agenda.subscribe.color")}>
            {(p) => <input {...p} type="color" value={color} onChange={(e) => setColor(e.target.value)} />}
          </Field>
          <EverySelect value={every} onChange={setEvery} />
          <Button type="submit" variant="primary" busy={busy}>
            {t("agenda.subscribe.save")}
          </Button>{" "}
          <Button onClick={() => setEditing(false)}>{t("agenda.subscribe.cancel")}</Button>
        </form>
      )}
    </li>
  );
}

/** Abonnementen (BACKLOG punt 34): een iCal-adres als agenda die alleen leest, met naam, kleur en
 * verversinterval (0047). */
function Subscriptions({
  list,
  count,
  onChanged,
}: {
  list: Overview["calendars"];
  count: (n: number) => string;
  onChanged: () => void;
}): JSX.Element {
  const [url, setUrl] = useState("");
  const [name, setName] = useState("");
  const [color, setColor] = useState(DEFAULT_COLOR);
  const [every, setEvery] = useState(60);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function add(e: FormEvent) {
    e.preventDefault();
    if (busy || !url.trim()) return;
    setBusy("new");
    setError(null);
    try {
      const c = await subscribe(url.trim(), name, color, every);
      toast(t("agenda.subscribe.added", { name: c.name, n: c.items }));
      setUrl("");
      setName("");
      onChanged();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(null);
    }
  }

  async function run(id: string, work: () => Promise<unknown>, done: string) {
    setBusy(id);
    try {
      await work();
      toast(done);
    } catch (err) {
      toast(errorText(err), { kind: "error" });
    } finally {
      setBusy(null);
      onChanged();
    }
  }

  return (
    <section aria-labelledby="agenda-subscribe">
      <h2 id="agenda-subscribe">{t("agenda.subscribe.title")}</h2>
      <p className="muted">{t("agenda.subscribe.intro")}</p>
      {list.length > 0 && (
        <ul className="agenda-collections">
          {list.map((c) => (
            <SubscriptionRow key={c.id} c={c} count={count} busy={busy === c.id} run={(work, done) => run(c.id, work, done)} />
          ))}
        </ul>
      )}
      <form className="agenda-subscribe" onSubmit={(e) => void add(e)}>
        <Field label={t("agenda.subscribe.url")} hint={t("agenda.subscribe.urlHint")}>
          {(c) => <input {...c} type="url" inputMode="url" value={url} maxLength={2000} onChange={(e) => setUrl(e.target.value)} />}
        </Field>
        <Field label={t("agenda.subscribe.name")}>
          {(c) => <input {...c} value={name} maxLength={200} onChange={(e) => setName(e.target.value)} />}
        </Field>
        <Field label={t("agenda.subscribe.color")}>
          {(c) => <input {...c} type="color" value={color} onChange={(e) => setColor(e.target.value)} />}
        </Field>
        <EverySelect value={every} onChange={setEvery} />
        {error && (
          <p className="field-error" role="alert">
            {error}
          </p>
        )}
        <Button type="submit" variant="primary" busy={busy === "new"} disabled={!url.trim()}>
          {t("agenda.subscribe.add")}
        </Button>
      </form>
    </section>
  );
}

/** Eén agenda of adresboek: exporteren als bestand, of een .ics/.vcf importeren (BACKLOG punt 27). */
/** Een andere agenda-app overnemen via haar iCal-adres (bv. de losse Agenda-app): één keer, als
 * gewone afspraken in een eigen agenda. Opnieuw doen dubbelt niets (app/agenda_takeover.py). */
function Takeover({ onDone }: { onDone: () => void }): JSX.Element {
  const [url, setUrl] = useState("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function go(e: FormEvent) {
    e.preventDefault();
    if (busy || !url.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const r = await takeover(url.trim(), name);
      toast(t("agenda.takeover.done", { name: r.calendar_name, added: r.added, updated: r.updated }));
      if (r.failed.length) toast(t("agenda.transfer.failed", { n: r.failed.length }), { kind: "error" });
      onDone();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby="agenda-takeover">
      <h3 id="agenda-takeover">{t("agenda.takeover.title")}</h3>
      <p className="muted">{t("agenda.takeover.intro")}</p>
      <form className="agenda-subscribe" onSubmit={(e) => void go(e)}>
        <Field label={t("agenda.takeover.url")} hint={t("agenda.takeover.urlHint")}>
          {(c) => <input {...c} type="url" inputMode="url" value={url} maxLength={2000} onChange={(e) => setUrl(e.target.value)} />}
        </Field>
        <Field label={t("agenda.takeover.name")}>
          {(c) => <input {...c} value={name} maxLength={200} onChange={(e) => setName(e.target.value)} />}
        </Field>
        {error && (
          <p className="field-error" role="alert">
            {error}
          </p>
        )}
        <Button type="submit" variant="primary" busy={busy} disabled={!url.trim()}>
          {t("agenda.takeover.go")}
        </Button>
      </form>
    </section>
  );
}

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
  // De agenda is een plugin (standaard aan): uit = een uitleg in plaats van een fout
  const plugins = usePlugins();
  if (plugins !== null && !plugins.has("agenda")) {
    return (
      <main className="agenda-page wide">
        <PageTitle>{t("agenda.title")}</PageTitle>
        <EmptyState icon="warning" title={t("agenda.off")} />
      </main>
    );
  }
  return (
    <main className="agenda-page wide">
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
    </main>
  );
}
