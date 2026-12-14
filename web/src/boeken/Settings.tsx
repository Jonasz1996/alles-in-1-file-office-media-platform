// Boeken → Instellingen (/boeken/instellingen/<onderdeel>, beheerder): alles wat Readarr onder
// Settings en System heeft, voor één bibliotheek of allemaal. Kwaliteit (talen, formaten,
// verbeteren tot, grootte), Welke boeken (het metadataprofiel), Releases (het releaseprofiel,
// RSS, usenet voorrang), Naamgeving (sjablonen met voorbeeld, ordenen), Usenet (SABnzbd of
// NZBGet), Lijsten (Import lists), Uitsluitingen, Status (Health) en Bibliotheken (kopieën).
// De eerste vier delen één formulier: wisselen tussen die onderdelen verliest niets.

import { type FormEvent, type JSX, useCallback, useEffect, useState } from "react";
import { CopiesNote, CopiesSelect, copiesSaved, setLibraryCopies } from "../admin/LibraryCopies";
import { errorText, fmt, t, useAreas } from "../i18n";
import { Link } from "../links";
import type { Copies } from "../media/types";
import { Button, IconButton } from "../ui/Button";
import { confirm } from "../ui/dialogs";
import { Dialog } from "../ui/Dialog";
import { Field } from "../ui/Field";
import { Icon } from "../ui/Icon";
import { Skeleton, Spinner } from "../ui/Spinner";
import { Tabs } from "../ui/Tabs";
import { toast } from "../ui/toast";
import * as A from "./api";
import { OrganizeDialog } from "./Manage";
import { move, renderTemplate, type Section, SECTIONS, templateOk, termsFrom, TOKENS, viewPath } from "./model";

const WANTS: readonly A.Want[] = ["ebook", "audiobook", "both"];
const PROFILE: readonly Section[] = ["kwaliteit", "metadata", "releases", "naamgeving"];
const TERMS = ["ignore_terms", "must_contain", "must_not_contain", "preferred"] as const;
type TermKey = (typeof TERMS)[number];
const MAX_CSV = 4 * 1024 * 1024;
/** Het voorbeeld bij Naamgeving (geen tekst van de app: een echt boek). */
const SAMPLE: Readonly<Record<string, string>> = {
  Schrijver: "Terry Pratchett",
  Titel: "Guards! Guards!",
  Jaar: "1989",
  Reeks: "Discworld",
  Deel: "8",
  Taal: "eng",
  ISBN: "9780552134620",
};

function isLang(code: string): code is A.Lang {
  return (A.LANGS as readonly string[]).includes(code);
}

function isSection(v: string | null | undefined): v is Section {
  return !!v && (SECTIONS as readonly string[]).includes(v);
}

function clamp(v: string, lo: number, hi: number): number {
  return Math.max(lo, Math.min(hi, Math.round(Number(v)) || lo));
}

export function SettingsView({
  overview,
  section,
  libraryId,
  onChanged,
}: {
  overview: A.Overview;
  section: string | null;
  libraryId: string;
  onChanged: () => void;
}): JSX.Element {
  const s: Section = isSection(section) ? section : "kwaliteit";
  const profile = PROFILE.includes(s);
  return (
    <section className="boeken-settings-page" aria-label={t("boeken.settings.title")}>
      <Tabs
        label={t("boeken.settings.sectionsLabel")}
        current={s}
        tabs={SECTIONS.map((x) => ({ id: x, label: t(`boeken.settings.sections.${x}`), href: viewPath("instellingen", x) }))}
      />
      {/* Altijd aanwezig (verborgen bij de andere onderdelen): zo blijft wat je wijzigde staan */}
      <ProfileForm section={s} hidden={!profile} libraryId={libraryId} onChanged={onChanged} />
      {s === "usenet" && <UsenetSettings />}
      {s === "lijsten" && <ListsSettings overview={overview} libraryId={libraryId} />}
      {s === "uitsluitingen" && <ExclusionsSettings libraryId={libraryId} />}
      {s === "status" && <StatusSettings />}
      {s === "bibliotheken" && <CopiesSettings overview={overview} onCopies={onChanged} />}
    </section>
  );
}

// --- kwaliteit, welke boeken, releases, naamgeving ----------------------------------------------

/** Een lijst om aan te vinken en te ordenen (talen, formaten): aangevinkt staat bovenaan, in de
 * volgorde van de voorkeur. De laatste kan niet uit. */
function OrderedChecks<T extends string>({
  legend,
  hint,
  all,
  chosen,
  label,
  onChange,
}: {
  legend: string;
  hint: string;
  all: readonly T[];
  chosen: readonly T[];
  label: (v: T) => string;
  onChange: (next: T[]) => void;
}): JSX.Element {
  const rest = all.filter((v) => !chosen.includes(v));
  return (
    <fieldset className="boeken-ordered">
      <legend>{legend}</legend>
      <p className="muted">{hint}</p>
      <ol>
        {[...chosen, ...rest].map((v) => {
          const i = chosen.indexOf(v);
          const on = i >= 0;
          return (
            <li key={v} className={on ? "is-on" : undefined}>
              <label className="check">
                <input
                  type="checkbox"
                  checked={on}
                  disabled={on && chosen.length === 1}
                  onChange={(e) => onChange(e.target.checked ? [...chosen, v] : chosen.filter((x) => x !== v))}
                />
                {label(v)}
              </label>
              {on && (
                <span className="boeken-order">
                  <IconButton
                    icon="chevron-up"
                    label={t("boeken.settings.up", { format: label(v) })}
                    disabled={i === 0}
                    onClick={() => onChange(move(chosen, i, -1))}
                  />
                  <IconButton
                    icon="chevron-down"
                    label={t("boeken.settings.down", { format: label(v) })}
                    disabled={i === chosen.length - 1}
                    onClick={() => onChange(move(chosen, i, 1))}
                  />
                </span>
              )}
            </li>
          );
        })}
      </ol>
    </fieldset>
  );
}

function textsOf(s: A.Settings): Record<TermKey, string> {
  return {
    ignore_terms: s.ignore_terms.join("\n"),
    must_contain: s.must_contain.join("\n"),
    must_not_contain: s.must_not_contain.join("\n"),
    preferred: s.preferred.join("\n"),
  };
}

function ProfileForm({
  section,
  hidden,
  libraryId,
  onChanged,
}: {
  section: Section;
  hidden: boolean;
  libraryId: string;
  onChanged: () => void;
}): JSX.Element | null {
  const [draft, setDraft] = useState<A.SettingsOut | null>(null);
  const [texts, setTexts] = useState<Record<TermKey, string>>({ ignore_terms: "", must_contain: "", must_not_contain: "", preferred: "" });
  const [dirty, setDirty] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [organize, setOrganize] = useState(false);

  useEffect(() => {
    let live = true;
    A.settings().then(
      (s) => {
        if (!live) return;
        setDraft(s);
        setTexts(textsOf(s));
      },
      (e) => live && setError(errorText(e)),
    );
    return () => {
      live = false;
    };
  }, []);

  const set = (change: Partial<A.Settings>) => {
    setDraft((d) => (d ? { ...d, ...change } : d));
    setDirty(true);
  };
  const setText = (key: TermKey, value: string) => {
    setTexts((x) => ({ ...x, [key]: value }));
    setDirty(true);
  };

  const templates = draft ? ([draft.author_folder, draft.book_folder, draft.file_name] as const) : null;
  const valid = templates ? templates.every(templateOk) : false;

  async function save(e: FormEvent) {
    e.preventDefault();
    if (!draft || busy || !valid) return;
    setBusy(true);
    setError(null);
    try {
      const { all_ebook_formats: _e, all_audio_formats: _a, ...rest } = draft;
      const body: A.Settings = {
        ...rest,
        ignore_terms: termsFrom(texts.ignore_terms),
        must_contain: termsFrom(texts.must_contain),
        must_not_contain: termsFrom(texts.must_not_contain),
        preferred: termsFrom(texts.preferred),
      };
      const out = await A.saveSettings(body);
      setDraft(out);
      setTexts(textsOf(out));
      setDirty(false);
      toast(t("boeken.settings.saved"), { kind: "ok" });
      onChanged();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  // Verborgen bij de andere onderdelen: niets tonen, maar wat je wijzigde blijft (de staat hoort
  // bij dit onderdeel, dat blijft bestaan)
  if (hidden) return null;
  if (!draft) return error ? <p role="alert">{error}</p> : <Skeleton lines={6} />;

  const upper = (v: string) => v.toUpperCase();
  const terms = (key: TermKey, label: string, hint: string) => (
    <Field label={label} hint={hint}>
      {(c) => <textarea {...c} rows={4} value={texts[key]} spellCheck={false} onChange={(e) => setText(key, e.target.value)} />}
    </Field>
  );
  const template = (key: "author_folder" | "book_folder" | "file_name", label: string) => (
    <Field label={label} error={templateOk(draft[key]) ? null : t("boeken.settings.badTemplate")}>
      {(c) => <input {...c} maxLength={120} spellCheck={false} value={draft[key]} onChange={(e) => set({ [key]: e.target.value })} />}
    </Field>
  );
  const example = [
    renderTemplate(draft.author_folder, SAMPLE),
    renderTemplate(draft.book_folder, SAMPLE),
    `${renderTemplate(draft.file_name, SAMPLE)}.epub`,
  ].join("/");

  return (
    <form className="boeken-form boeken-settings" onSubmit={(e) => void save(e)}>
      {section === "kwaliteit" && (
        <>
          <OrderedChecks
            legend={t("boeken.settings.languages")}
            hint={t("boeken.settings.languagesHint")}
            all={A.LANGS}
            chosen={draft.languages.filter(isLang)}
            label={(l) => t(`boeken.langs.${l}`)}
            onChange={(languages) => set({ languages })}
          />
          <OrderedChecks
            legend={t("boeken.settings.ebook")}
            hint={t("boeken.settings.formatsHint")}
            all={draft.all_ebook_formats}
            chosen={draft.ebook_formats}
            label={upper}
            onChange={(ebook_formats) => set({ ebook_formats })}
          />
          <OrderedChecks
            legend={t("boeken.settings.audio")}
            hint={t("boeken.settings.formatsHint")}
            all={draft.all_audio_formats}
            chosen={draft.audio_formats}
            label={upper}
            onChange={(audio_formats) => set({ audio_formats })}
          />
          <fieldset>
            <legend>{t("boeken.settings.sections.kwaliteit")}</legend>
            <label className="check">
              <input type="checkbox" checked={draft.upgrade} onChange={(e) => set({ upgrade: e.target.checked })} />
              {t("boeken.settings.upgrade")}
            </label>
            <div className="boeken-row">
              <Field label={t("boeken.settings.ebookCutoff")}>
                {(c) => (
                  <select {...c} value={draft.ebook_cutoff} disabled={!draft.upgrade} onChange={(e) => set({ ebook_cutoff: e.target.value })}>
                    {draft.ebook_formats.map((f) => (
                      <option key={f} value={f}>
                        {upper(f)}
                      </option>
                    ))}
                  </select>
                )}
              </Field>
              <Field label={t("boeken.settings.audioCutoff")}>
                {(c) => (
                  <select {...c} value={draft.audio_cutoff} disabled={!draft.upgrade} onChange={(e) => set({ audio_cutoff: e.target.value })}>
                    {draft.audio_formats.map((f) => (
                      <option key={f} value={f}>
                        {upper(f)}
                      </option>
                    ))}
                  </select>
                )}
              </Field>
            </div>
            <p className="muted">{t("boeken.settings.cutoffHint")}</p>
          </fieldset>
          <fieldset>
            <legend>{t("boeken.settings.sizes")}</legend>
            <div className="boeken-row">
              <Field label={t("boeken.settings.maxEbook")}>
                {(c) => (
                  <input
                    {...c}
                    type="number"
                    min={1}
                    max={10000}
                    value={draft.max_ebook_mb}
                    onChange={(e) => set({ max_ebook_mb: clamp(e.target.value, 1, 10000) })}
                  />
                )}
              </Field>
              <Field label={t("boeken.settings.maxAudio")}>
                {(c) => (
                  <input
                    {...c}
                    type="number"
                    min={10}
                    max={100000}
                    value={draft.max_audio_mb}
                    onChange={(e) => set({ max_audio_mb: clamp(e.target.value, 10, 100000) })}
                  />
                )}
              </Field>
              <Field label={t("boeken.settings.minSeeders")}>
                {(c) => (
                  <input
                    {...c}
                    type="number"
                    min={0}
                    max={1000}
                    value={draft.min_seeders}
                    onChange={(e) => set({ min_seeders: clamp(e.target.value, 0, 1000) })}
                  />
                )}
              </Field>
            </div>
          </fieldset>
        </>
      )}
      {section === "metadata" && (
        <fieldset className="boeken-profile">
          <legend>{t("boeken.settings.profile")}</legend>
          <p className="muted">{t("boeken.settings.profileHint")}</p>
          <div className="boeken-row">
            <Field label={t("boeken.settings.minEditions")}>
              {(c) => (
                <input
                  {...c}
                  type="number"
                  min={0}
                  max={1000}
                  value={draft.min_editions}
                  onChange={(e) => set({ min_editions: clamp(e.target.value, 0, 1000) })}
                />
              )}
            </Field>
            <Field label={t("boeken.settings.minPages")}>
              {(c) => (
                <input
                  {...c}
                  type="number"
                  min={0}
                  max={5000}
                  value={draft.min_pages}
                  onChange={(e) => set({ min_pages: clamp(e.target.value, 0, 5000) })}
                />
              )}
            </Field>
          </div>
          <label className="check">
            <input type="checkbox" checked={draft.skip_no_year} onChange={(e) => set({ skip_no_year: e.target.checked })} />
            {t("boeken.settings.skipNoYear")}
          </label>
          <label className="check">
            <input type="checkbox" checked={draft.skip_no_isbn} onChange={(e) => set({ skip_no_isbn: e.target.checked })} />
            {t("boeken.settings.skipNoIsbn")}
          </label>
          <label className="check">
            <input type="checkbox" checked={draft.skip_sets} onChange={(e) => set({ skip_sets: e.target.checked })} />
            {t("boeken.settings.skipSets")}
          </label>
          <label className="check">
            <input type="checkbox" checked={draft.skip_secondary} onChange={(e) => set({ skip_secondary: e.target.checked })} />
            {t("boeken.settings.skipSecondary")}
          </label>
          <label className="check">
            <input type="checkbox" checked={draft.unknown_language} onChange={(e) => set({ unknown_language: e.target.checked })} />
            {t("boeken.settings.unknownLanguage")}
          </label>
          {terms("ignore_terms", t("boeken.settings.ignoreTerms"), t("boeken.settings.termsHint"))}
        </fieldset>
      )}
      {section === "releases" && (
        <>
          <fieldset>
            <legend>{t("boeken.settings.releaseProfile")}</legend>
            {terms("must_contain", t("boeken.settings.mustContain"), t("boeken.settings.mustContainHint"))}
            {terms("must_not_contain", t("boeken.settings.mustNotContain"), t("boeken.settings.termsHint"))}
            {terms("preferred", t("boeken.settings.preferred"), t("boeken.settings.preferredHint"))}
          </fieldset>
          <fieldset>
            <legend>{t("boeken.settings.downloads")}</legend>
            <label className="check">
              <input type="checkbox" checked={draft.rss} onChange={(e) => set({ rss: e.target.checked })} />
              {t("boeken.settings.rss")}
            </label>
            <p className="muted boeken-indent">{t("boeken.settings.rssHint")}</p>
            <label className="check">
              <input type="checkbox" checked={draft.prefer_usenet} onChange={(e) => set({ prefer_usenet: e.target.checked })} />
              {t("boeken.settings.preferUsenet")}
            </label>
          </fieldset>
        </>
      )}
      {section === "naamgeving" && (
        <fieldset>
          <legend>{t("boeken.settings.naming")}</legend>
          <label className="check">
            <input type="checkbox" checked={draft.rename} onChange={(e) => set({ rename: e.target.checked })} />
            {t("boeken.settings.rename")}
          </label>
          {template("author_folder", t("boeken.settings.authorFolder"))}
          {template("book_folder", t("boeken.settings.bookFolder"))}
          {template("file_name", t("boeken.settings.fileName"))}
          <p className="muted">{t("boeken.settings.tokensHint", { tokens: TOKENS.map((x) => `{${x}}`).join(" ") })}</p>
          {valid && (
            <p>
              {t("boeken.settings.example")}: <code>{example}</code>
            </p>
          )}
          <div className="toolbar">
            <Button icon="move" disabled={dirty} onClick={() => setOrganize(true)}>
              {t("boeken.settings.organizeAll")}
            </Button>
          </div>
          <p className="muted">{t("boeken.settings.organizeHint")}</p>
        </fieldset>
      )}
      {error && (
        <p className="field-error" role="alert">
          {error}
        </p>
      )}
      <div className="dialog-actions boeken-save">
        {dirty && <span className="muted">{t("boeken.settings.unsaved")}</span>}
        <Button type="submit" variant="primary" busy={busy} disabled={!valid}>
          {t("boeken.settings.save")}
        </Button>
      </div>
      {organize && <OrganizeDialog libraryId={libraryId} onClose={() => setOrganize(false)} onDone={onChanged} />}
    </form>
  );
}

// --- usenet ------------------------------------------------------------------------------------

interface UsenetForm {
  client: A.UsenetClient | "";
  url: string;
  key: string;
  username: string;
  password: string;
  category: string;
  remote_path: string;
}

function formOf(u: A.UsenetOut): UsenetForm {
  return {
    client: u.client ?? "",
    url: u.url,
    key: "",
    username: u.username,
    password: "",
    category: u.category || "boeken",
    remote_path: u.remote_path,
  };
}

function UsenetSettings(): JSX.Element {
  const [saved, setSaved] = useState<A.UsenetOut | null>(null);
  const [form, setForm] = useState<UsenetForm | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState<"save" | "test" | null>(null);

  useEffect(() => {
    let live = true;
    A.usenet().then(
      (u) => {
        if (!live) return;
        setSaved(u);
        setForm(formOf(u));
      },
      (e) => live && setError(errorText(e)),
    );
    return () => {
      live = false;
    };
  }, []);

  if (!form || !saved) return error ? <p role="alert">{error}</p> : <Skeleton lines={5} />;

  const set = (change: Partial<UsenetForm>) => {
    setForm((f) => (f ? { ...f, ...change } : f));
    setNote(null);
  };
  const body = (): A.UsenetIn => ({
    client: form.client || null,
    url: form.url.trim(),
    key: form.key.trim() || null,
    username: form.username.trim(),
    password: form.password || null,
    category: form.category.trim() || "boeken",
    remote_path: form.remote_path.trim(),
  });

  async function run(what: "save" | "test", e?: FormEvent) {
    e?.preventDefault();
    if (busy) return;
    setBusy(what);
    setError(null);
    setNote(null);
    try {
      if (what === "test") {
        const r = await A.testUsenet(body());
        setNote(t("boeken.usenet.ok", { version: r.version }));
      } else {
        const out = await A.saveUsenet(body());
        setSaved(out);
        setForm(formOf(out));
        toast(t("boeken.usenet.saved"), { kind: "ok" });
      }
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(null);
    }
  }

  const on = form.client !== "";
  return (
    <form className="boeken-form boeken-settings" onSubmit={(e) => void run("save", e)}>
      <p className="muted">{t("boeken.usenet.intro")}</p>
      <Field label={t("boeken.usenet.client")}>
        {(c) => (
          <select {...c} value={form.client} onChange={(e) => set({ client: e.target.value as UsenetForm["client"] })}>
            <option value="">{t("boeken.usenet.clients.none")}</option>
            <option value="sabnzbd">{t("boeken.usenet.clients.sabnzbd")}</option>
            <option value="nzbget">{t("boeken.usenet.clients.nzbget")}</option>
          </select>
        )}
      </Field>
      {on && (
        <>
          <Field label={t("boeken.usenet.url")} hint={t("boeken.usenet.urlHint")}>
            {(c) => (
              <input {...c} type="url" required maxLength={500} autoComplete="off" value={form.url} onChange={(e) => set({ url: e.target.value })} />
            )}
          </Field>
          {form.client === "sabnzbd" ? (
            <Field label={t("boeken.usenet.key")} hint={saved.key_set ? t("boeken.usenet.keySet") : t("boeken.usenet.keyHint")}>
              {(c) => (
                <input
                  {...c}
                  type="password"
                  maxLength={200}
                  autoComplete="off"
                  required={!saved.key_set}
                  value={form.key}
                  onChange={(e) => set({ key: e.target.value })}
                />
              )}
            </Field>
          ) : (
            <div className="boeken-row">
              <Field label={t("boeken.usenet.username")}>
                {(c) => <input {...c} maxLength={200} autoComplete="off" value={form.username} onChange={(e) => set({ username: e.target.value })} />}
              </Field>
              <Field label={t("boeken.usenet.password")} hint={saved.password_set ? t("boeken.usenet.keySet") : t("boeken.usenet.passwordHint")}>
                {(c) => (
                  <input {...c} type="password" maxLength={200} autoComplete="off" value={form.password} onChange={(e) => set({ password: e.target.value })} />
                )}
              </Field>
            </div>
          )}
          <div className="boeken-row">
            <Field label={t("boeken.usenet.category")} hint={t("boeken.usenet.categoryHint")}>
              {(c) => <input {...c} maxLength={60} value={form.category} onChange={(e) => set({ category: e.target.value })} />}
            </Field>
            <Field label={t("boeken.usenet.remotePath")} hint={t("boeken.usenet.remotePathHint", { path: saved.local_path })}>
              {(c) => <input {...c} maxLength={500} spellCheck={false} value={form.remote_path} onChange={(e) => set({ remote_path: e.target.value })} />}
            </Field>
          </div>
        </>
      )}
      {error && (
        <p className="field-error" role="alert">
          {error}
        </p>
      )}
      {note && (
        <p role="status" className="boeken-ok">
          {note}
        </p>
      )}
      <div className="dialog-actions boeken-save">
        {on && (
          <Button busy={busy === "test"} disabled={busy !== null} onClick={() => void run("test")}>
            {t("boeken.usenet.test")}
          </Button>
        )}
        <Button type="submit" variant="primary" busy={busy === "save"} disabled={busy !== null}>
          {t("boeken.settings.save")}
        </Button>
      </div>
    </form>
  );
}

// --- lijsten -----------------------------------------------------------------------------------

function ListsSettings({ overview, libraryId }: { overview: A.Overview; libraryId: string }): JSX.Element {
  const [items, setItems] = useState<A.BookList[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const names = new Map(overview.libraries.map((l) => [l.id, l.name]));

  const load = useCallback(async () => {
    try {
      setItems(await A.lists());
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  async function run(id: string, job: () => Promise<void>) {
    setBusy(id);
    try {
      await job();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(null);
    }
  }

  const replace = (l: A.BookList) => setItems((xs) => (xs ?? []).map((x) => (x.id === l.id ? l : x)));

  const remove = async (l: A.BookList) => {
    const ok = await confirm({
      title: t("boeken.lists.remove"),
      message: t("boeken.lists.removeConfirm", { name: l.name }),
      confirm: t("boeken.lists.remove"),
      danger: true,
    });
    if (!ok) return;
    await run(l.id, async () => {
      await A.removeList(l.id);
      setItems((xs) => (xs ?? []).filter((x) => x.id !== l.id));
    });
  };

  if (!items) return error ? <p role="alert">{error}</p> : <Skeleton lines={4} />;
  return (
    <div className="boeken-settings">
      <p className="muted">{t("boeken.lists.intro")}</p>
      <div className="toolbar">
        <Button variant="primary" onClick={() => setAdding(true)}>
          {t("boeken.lists.add")}
        </Button>
      </div>
      {items.length === 0 ? (
        <p className="muted">{t("boeken.lists.empty")}</p>
      ) : (
        <div className="table-wrap">
          <table className="boeken-table">
            <thead>
              <tr>
                <th>{t("boeken.lists.enabled")}</th>
                <th>{t("boeken.lists.columns.name")}</th>
                <th>{t("boeken.lists.columns.state")}</th>
                <th>{t("boeken.lists.columns.options")}</th>
                <th>
                  <span className="sr-only">{t("boeken.actions.more")}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {items.map((l) => (
                <tr key={l.id}>
                  <td className="boeken-col-check">
                    <input
                      type="checkbox"
                      checked={l.enabled}
                      disabled={busy === l.id}
                      aria-label={t("boeken.lists.enabledLabel", { name: l.name })}
                      onChange={(e) => void run(l.id, async () => replace(await A.changeList(l.id, { enabled: e.target.checked })))}
                    />
                  </td>
                  <td className="wrap">
                    <strong>{l.name}</strong>
                    <div className="muted">
                      {t(`boeken.lists.kinds.${l.kind}`)}
                      {names.size > 1 ? ` · ${names.get(l.library_id) ?? ""}` : ""}
                    </div>
                  </td>
                  <td className="wrap">
                    <div>{l.synced_at ? t("boeken.lists.synced", { when: fmt.relative(l.synced_at) }) : t("boeken.lists.never")}</div>
                    <div className="muted">{t("boeken.lists.counts", { added: l.added, missed: l.missed, waiting: l.waiting })}</div>
                    {l.error && <div className="field-error">{l.error}</div>}
                  </td>
                  <td className="wrap">
                    {[
                      l.monitor ? t("boeken.lists.monitor") : null,
                      t(`boeken.wants.${l.want}`),
                      l.search ? t("boeken.lists.search") : null,
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </td>
                  <td className="actions">
                    <Button
                      variant="ghost"
                      icon="sync"
                      busy={busy === l.id}
                      disabled={!l.enabled}
                      onClick={() =>
                        void run(l.id, async () => {
                          replace(await A.syncList(l.id));
                          toast(t("boeken.lists.syncQueued"), { kind: "ok" });
                        })
                      }
                    >
                      {t("boeken.lists.syncNow")}
                    </Button>
                    <IconButton icon="trash" label={t("boeken.lists.remove")} disabled={busy === l.id} onClick={() => void remove(l)} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {adding && (
        <AddListDialog
          libraries={overview.libraries.filter((l) => l.can_edit)}
          libraryId={libraryId}
          onClose={() => setAdding(false)}
          onAdded={(l) => {
            setAdding(false);
            setItems((xs) => [...(xs ?? []), l]);
          }}
        />
      )}
    </div>
  );
}

function AddListDialog({
  libraries,
  libraryId,
  onClose,
  onAdded,
}: {
  libraries: readonly A.LibraryRef[];
  libraryId: string;
  onClose: () => void;
  onAdded: (l: A.BookList) => void;
}): JSX.Element {
  const [kind, setKind] = useState<A.ListKind>("goodreads");
  const [name, setName] = useState("");
  const [source, setSource] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [shelf, setShelf] = useState("");
  const [target, setTarget] = useState(libraries.some((l) => l.id === libraryId) ? libraryId : (libraries[0]?.id ?? libraryId));
  const [monitor, setMonitor] = useState(true);
  const [want, setWant] = useState<A.Want>("ebook");
  const [search, setSearch] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    setError(null);
    if (kind === "csv" && file && file.size > MAX_CSV) {
      setError(t("boeken.lists.tooBig"));
      return;
    }
    setBusy(true);
    try {
      const body: A.ListIn = {
        kind,
        name: name.trim() || t(`boeken.lists.kinds.${kind}`),
        source: kind === "csv" ? (file?.name ?? "") : source.trim(),
        library_id: target,
        monitor,
        want,
        search,
        ...(kind === "csv" ? { csv: file ? await file.text() : "", shelf: shelf.trim() } : {}),
      };
      const l = await A.addList(body);
      toast(t("boeken.lists.added"), { kind: "ok" });
      onAdded(l);
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  }

  return (
    <Dialog title={t("boeken.lists.add")} size="m" onClose={onClose}>
      <form className="boeken-form" onSubmit={(e) => void submit(e)}>
        <Field label={t("boeken.lists.kind")}>
          {(c) => (
            <select {...c} value={kind} data-autofocus="" onChange={(e) => setKind(e.target.value as A.ListKind)}>
              {A.LIST_KINDS.map((k) => (
                <option key={k} value={k}>
                  {t(`boeken.lists.kinds.${k}`)}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label={t("boeken.lists.name")}>
          {(c) => <input {...c} maxLength={120} value={name} placeholder={t(`boeken.lists.kinds.${kind}`)} onChange={(e) => setName(e.target.value)} />}
        </Field>
        {kind === "csv" ? (
          <div className="boeken-row">
            <Field label={t("boeken.lists.file")} hint={t("boeken.lists.fileHint")}>
              {(c) => <input {...c} type="file" required accept=".csv,text/csv" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />}
            </Field>
            <Field label={t("boeken.lists.shelf")} hint={t("boeken.lists.shelfHint")}>
              {(c) => <input {...c} maxLength={40} value={shelf} onChange={(e) => setShelf(e.target.value)} />}
            </Field>
          </div>
        ) : (
          <Field label={t("boeken.lists.source")} hint={t(`boeken.lists.sourceHints.${kind}`)}>
            {(c) => (
              <input {...c} required maxLength={1000} spellCheck={false} autoComplete="off" value={source} onChange={(e) => setSource(e.target.value)} />
            )}
          </Field>
        )}
        {libraries.length > 1 && (
          <Field label={t("boeken.library")}>
            {(c) => (
              <select {...c} value={target} onChange={(e) => setTarget(e.target.value)}>
                {libraries.map((l) => (
                  <option key={l.id} value={l.id}>
                    {l.name}
                  </option>
                ))}
              </select>
            )}
          </Field>
        )}
        <Field label={t("boeken.want")}>
          {(c) => (
            <select {...c} value={want} onChange={(e) => setWant(e.target.value as A.Want)}>
              {WANTS.map((w) => (
                <option key={w} value={w}>
                  {t(`boeken.wants.${w}`)}
                </option>
              ))}
            </select>
          )}
        </Field>
        <label className="check">
          <input type="checkbox" checked={monitor} onChange={(e) => setMonitor(e.target.checked)} />
          {t("boeken.lists.monitor")}
        </label>
        <label className="check">
          <input type="checkbox" checked={search} disabled={!monitor} onChange={(e) => setSearch(e.target.checked)} />
          {t("boeken.lists.search")}
        </label>
        {error && (
          <p className="field-error" role="alert">
            {error}
          </p>
        )}
        <div className="dialog-actions">
          <Button variant="ghost" onClick={onClose}>
            {t("boeken.cancel")}
          </Button>
          <Button type="submit" variant="primary" busy={busy}>
            {t("boeken.lists.add")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

// --- uitsluitingen -----------------------------------------------------------------------------

function ExclusionsSettings({ libraryId }: { libraryId: string }): JSX.Element {
  const [data, setData] = useState<A.Exclusions | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setData(await A.exclusions(libraryId));
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
  }, [libraryId]);
  useEffect(() => {
    void load();
  }, [load]);

  async function include(key: string, name: string) {
    setBusy(key);
    try {
      await A.include(libraryId, key);
      toast(t("boeken.exclusions.included", { name }), { kind: "ok" });
      await load();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(null);
    }
  }

  if (!data) return error ? <p role="alert">{error}</p> : <Skeleton lines={4} />;
  const row = (key: string, name: string, detail?: string) => (
    <li key={key}>
      <span>
        {name}
        {detail && <span className="muted"> · {detail}</span>}
      </span>
      <Button
        variant="ghost"
        busy={busy === key}
        disabled={busy !== null && busy !== key}
        aria-label={t("boeken.exclusions.includeLabel", { name })}
        onClick={() => void include(key, name)}
      >
        {t("boeken.exclusions.include")}
      </Button>
    </li>
  );
  return (
    <div className="boeken-settings">
      <p className="muted">{t("boeken.exclusions.intro")}</p>
      {data.authors.length === 0 && data.books.length === 0 && <p>{t("boeken.exclusions.empty")}</p>}
      {data.authors.length > 0 && (
        <section aria-labelledby="boeken-excl-authors">
          <h2 id="boeken-excl-authors" className="boeken-h2">
            {t("boeken.exclusions.authors")}
          </h2>
          <ul className="boeken-excluded">{data.authors.map((a) => row(a.key, a.name))}</ul>
        </section>
      )}
      {data.books.length > 0 && (
        <section aria-labelledby="boeken-excl-books">
          <h2 id="boeken-excl-books" className="boeken-h2">
            {t("boeken.exclusions.books")}
          </h2>
          <ul className="boeken-excluded">{data.books.map((b) => row(b.key, b.title, b.author))}</ul>
        </section>
      )}
    </div>
  );
}

// --- status ------------------------------------------------------------------------------------

function isCheck(name: string): name is A.CheckName {
  return (A.CHECKS as readonly string[]).includes(name);
}

function StatusSettings(): JSX.Element {
  const [data, setData] = useState<A.Status | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      setData(await A.status());
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  async function rss() {
    setBusy(true);
    try {
      const r = await A.rssNow();
      toast(t("boeken.health.rssDone", { releases: r.releases, chosen: r.chosen }), { kind: "ok" });
      await load();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(false);
    }
  }

  if (!data) return error ? <p role="alert">{error}</p> : <Skeleton lines={6} />;
  const prowlarr = data.checks.find((c) => c.name === "prowlarr");
  return (
    <div className="boeken-settings">
      <p className="muted">{t("boeken.health.intro", { hours: data.search_hours, minutes: data.rss_minutes })}</p>
      <ul className="boeken-health">
        {data.checks.filter((c) => isCheck(c.name)).map((c) => {
          const state = !c.configured ? "off" : c.ok ? "ok" : "bad";
          return (
            <li key={c.name} className={`is-${state}`}>
              <Icon name={state === "ok" ? "check" : state === "bad" ? "error" : "info"} size={16} />
              <span className="boeken-name">{t(`boeken.health.names.${c.name as A.CheckName}`)}</span>
              <span className="muted">
                {t(`boeken.health.${state}`)}
                {c.at ? ` · ${t("boeken.health.last", { when: fmt.relative(c.at) })}` : ""}
              </span>
              {c.detail && <span className="boeken-health-detail">{c.detail}</span>}
              {!c.configured && (c.name === "torrents" || c.name === "prowlarr") && (
                <Link to="/beheer/media">{t("boeken.health.setup")}</Link>
              )}
            </li>
          );
        })}
      </ul>
      <div className="toolbar">
        <Button icon="sync" busy={busy} disabled={!prowlarr?.configured} onClick={() => void rss()}>
          {t("boeken.health.rssNow")}
        </Button>
        <Button variant="ghost" onClick={() => void load()}>
          {t("boeken.health.reload")}
        </Button>
      </div>
    </div>
  );
}

// --- bibliotheken (kopieën in het cluster) -----------------------------------------------------

function CopiesSettings({ overview, onCopies }: { overview: A.Overview; onCopies: () => void }): JSX.Element {
  const [saving, setSaving] = useState<string | null>(null);
  const adminWords = useAreas(["admin"]);

  async function save(lib: A.LibraryRef, copies: Copies | null) {
    setSaving(lib.id);
    try {
      await setLibraryCopies(lib.id, copies);
      toast(copiesSaved(lib.name, copies, overview.default_copies ?? 1, overview.split), { kind: "ok" });
      onCopies();
    } catch (err) {
      toast(errorText(err), { kind: "error" });
    } finally {
      setSaving(null);
    }
  }

  const any = overview.libraries.some((l) => l.can_edit);
  return (
    <fieldset className="boeken-copies boeken-settings" data-boeken="copies">
      <legend>{t("boeken.settings.copies")}</legend>
      {!any ? null : !adminWords ? (
        <Spinner inline />
      ) : (
        <>
          <ul>
            {overview.libraries.map((l) => (
              <li key={l.id}>
                <span>{l.name}</span>{" "}
                <CopiesSelect
                  lib={l}
                  defaultCopies={overview.default_copies ?? 1}
                  disabled={saving !== null}
                  onSave={(copies) => void save(l, copies)}
                />
              </li>
            ))}
          </ul>
          <CopiesNote split={overview.split} defaultCopies={overview.default_copies ?? 1} />
        </>
      )}
    </fieldset>
  );
}
