// /beheer/downloaden → Torrentsites: de sites van Prowlarr toevoegen, aanpassen, testen,
// aan- en uitzetten en weghalen, via de API van Prowlarr (api/app/routers/admin_indexers.py).
// Zo is de eigen pagina van Prowlarr (poort 9696) niet meer nodig. Een geheim veld (wachtwoord,
// sleutel, cookie) komt nooit terug van de server: leeg laten houdt wat er bewaard is.
import { type FormEvent, type JSX, useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { errorText, t } from "../i18n";
import { Button } from "../ui/Button";
import { confirm } from "../ui/dialogs";
import { Field } from "../ui/Field";
import { toast } from "../ui/toast";

const BASE = "/api/v1/admin/arr/indexers";

interface Site {
  id: number;
  name: string;
  definition: string;
  enable: boolean;
  privacy: string;
  failing: boolean;
  failing_until: string | null;
}

interface Definition {
  key: string;
  name: string;
  description: string;
  language: string;
  privacy: string;
}

interface FieldDef {
  name: string;
  label: string;
  help: string | null;
  type: string;
  secret: boolean;
  value: unknown;
  is_set: boolean;
  advanced: boolean;
  options: { value: unknown; name: string }[];
}

interface TestResult {
  id: number;
  ok: boolean;
  reasons: string[];
}

type Values = Record<string, unknown>;

/** Het formulier van één site: de velden zoals Prowlarr ze beschrijft. */
function SiteForm({
  fields,
  values,
  onChange,
  showAdvanced,
}: {
  fields: FieldDef[];
  values: Values;
  onChange: (name: string, value: unknown) => void;
  showAdvanced: boolean;
}): JSX.Element {
  return (
    <>
      {fields
        .filter((f) => showAdvanced || !f.advanced)
        .map((f) => {
          if (f.type === "info") {
            return f.help || f.value ? (
              <p key={f.name} className="muted">
                {String(f.value ?? f.help ?? "")}
              </p>
            ) : null;
          }
          const value = values[f.name];
          if (f.type === "checkbox") {
            return (
              <label key={f.name}>
                <input
                  type="checkbox"
                  name={`ix-${f.name}`}
                  checked={Boolean(value)}
                  onChange={(e) => onChange(f.name, e.target.checked)}
                />{" "}
                {f.label}
              </label>
            );
          }
          const hint = f.secret
            ? [f.help, f.is_set ? t("admin.indexers.secretKept") : null].filter(Boolean).join(" ")
            : (f.help ?? undefined);
          return (
            <Field key={f.name} label={f.label} hint={hint || undefined}>
              {(c) =>
                f.type === "select" ? (
                  <select
                    {...c}
                    name={`ix-${f.name}`}
                    value={String(value ?? "")}
                    onChange={(e) => onChange(f.name, e.target.value)}
                  >
                    {f.options.map((o) => (
                      <option key={String(o.value)} value={String(o.value)}>
                        {o.name}
                      </option>
                    ))}
                  </select>
                ) : f.type === "textarea" ? (
                  <textarea
                    {...c}
                    name={`ix-${f.name}`}
                    value={String(value ?? "")}
                    onChange={(e) => onChange(f.name, e.target.value)}
                  />
                ) : (
                  <input
                    {...c}
                    name={`ix-${f.name}`}
                    type={f.secret ? "password" : f.type === "number" ? "number" : "text"}
                    autoComplete="off"
                    spellCheck={false}
                    value={String(value ?? "")}
                    onChange={(e) => onChange(f.name, e.target.value)}
                  />
                )
              }
            </Field>
          );
        })}
    </>
  );
}

function initial(fields: FieldDef[]): Values {
  const out: Values = {};
  for (const f of fields) if (f.type !== "info") out[f.name] = f.secret ? "" : f.value;
  return out;
}

export default function IndexersBlock(): JSX.Element {
  const [sites, setSites] = useState<Site[] | null>(null);
  const [tests, setTests] = useState<Record<number, TestResult>>({});
  const [query, setQuery] = useState("");
  const [catalog, setCatalog] = useState<Definition[] | null>(null);
  // Het formulier: een nieuwe site (definition) of een bestaande (id)
  const [form, setForm] = useState<{ definition?: Definition; site?: Site; fields: FieldDef[] } | null>(null);
  const [values, setValues] = useState<Values>({});
  const [name, setName] = useState("");
  const [advanced, setAdvanced] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const reload = useCallback(async () => {
    setSites(await api.request<Site[]>("GET", BASE));
  }, []);

  useEffect(() => {
    reload().catch((e) => setError(errorText(e)));
  }, [reload]);

  async function run(key: string, fn: () => Promise<string | null>): Promise<void> {
    setBusy(key);
    try {
      const message = await fn();
      setError(null);
      if (message) toast(message, { kind: "ok" });
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  }

  function searchCatalog(e: FormEvent) {
    e.preventDefault();
    void run("catalog", async () => {
      setCatalog(await api.request<Definition[]>("GET", `${BASE}/catalog?${new URLSearchParams({ q: query.trim() })}`));
      return null;
    });
  }

  function openNew(d: Definition) {
    void run(`open-${d.key}`, async () => {
      const fields = await api.request<FieldDef[]>("GET", `${BASE}/catalog/${encodeURIComponent(d.key)}/fields`);
      setForm({ definition: d, fields });
      setValues(initial(fields));
      setName(d.name);
      setAdvanced(false);
      return null;
    });
  }

  function openSite(s: Site) {
    void run(`edit-${s.id}`, async () => {
      const fields = await api.request<FieldDef[]>("GET", `${BASE}/${s.id}/fields`);
      setForm({ site: s, fields });
      setValues(initial(fields));
      setName(s.name);
      setAdvanced(false);
      return null;
    });
  }

  function save(e: FormEvent) {
    e.preventDefault();
    if (!form) return;
    // Een leeg geheim niet meesturen: dan blijft het oude
    const sent: Values = {};
    for (const f of form.fields) {
      if (f.type === "info") continue;
      const v = values[f.name];
      if (f.secret && (v === "" || v == null)) continue;
      sent[f.name] = v;
    }
    void run("save", async () => {
      if (form.site) {
        await api.request<void>("PUT", `${BASE}/${form.site.id}`, { name: name.trim() || null, fields: sent });
      } else if (form.definition) {
        await api.request<Site>("POST", BASE, {
          definition: form.definition.key,
          name: name.trim() || null,
          fields: sent,
        });
      }
      setForm(null);
      setCatalog(null);
      await reload();
      return t("admin.indexers.saved", { name: name.trim() });
    });
  }

  function test(s: Site) {
    void run(`test-${s.id}`, async () => {
      const r = await api.request<TestResult>("POST", `${BASE}/${s.id}/test`);
      setTests((old) => ({ ...old, [s.id]: r }));
      return r.ok ? t("admin.indexers.testOk", { name: s.name }) : null;
    });
  }

  function testAll() {
    void run("test-all", async () => {
      const r = await api.request<TestResult[]>("POST", `${BASE}/test`);
      setTests(Object.fromEntries(r.map((x) => [x.id, x])));
      return t("admin.indexers.testedAll", { ok: r.filter((x) => x.ok).length, n: r.length });
    });
  }

  function toggle(s: Site) {
    void run(`toggle-${s.id}`, async () => {
      await api.request<void>("PUT", `${BASE}/${s.id}`, { enable: !s.enable });
      await reload();
      return null;
    });
  }

  async function remove(s: Site) {
    const yes = await confirm({
      title: t("admin.indexers.remove"),
      message: t("admin.indexers.confirmRemove", { name: s.name }),
      confirm: t("admin.indexers.remove"),
      danger: true,
    });
    if (!yes) return;
    await run(`remove-${s.id}`, async () => {
      await api.request<void>("DELETE", `${BASE}/${s.id}`);
      await reload();
      return t("admin.indexers.removed", { name: s.name });
    });
  }

  return (
    <section aria-labelledby="admin-indexers" data-arr="indexers">
      <h3 id="admin-indexers">{t("admin.indexers.title")}</h3>
      <p className="muted">{t("admin.indexers.intro")}</p>

      {sites === null && error === null && <p className="muted">{t("admin.media.loading")}</p>}
      {sites !== null &&
        (sites.length === 0 ? (
          <p className="muted">{t("admin.indexers.none")}</p>
        ) : (
          <>
            <ul className="stack" data-arr="indexer-list">
              {sites.map((s) => {
                const r = tests[s.id];
                return (
                  <li key={s.id} data-enabled={s.enable ? "" : undefined}>
                    <strong>{s.name}</strong> · {s.enable ? t("admin.indexers.on") : t("admin.indexers.off")}
                    {s.privacy && ` · ${t(`admin.indexers.privacy.${s.privacy === "public" ? "public" : "private"}`)}`}
                    {s.failing && ` · ${t("admin.indexers.failing")}`}
                    {r && (
                      <span role="status">
                        {" · "}
                        {r.ok ? t("admin.indexers.ok") : `${t("admin.indexers.notOk")}: ${r.reasons.join("; ")}`}
                      </span>
                    )}
                    <div className="toolbar">
                      <Button busy={busy === `test-${s.id}`} onClick={() => test(s)}>
                        {t("admin.indexers.test")}
                      </Button>
                      <Button busy={busy === `edit-${s.id}`} onClick={() => openSite(s)}>
                        {t("admin.indexers.edit")}
                      </Button>
                      <Button busy={busy === `toggle-${s.id}`} onClick={() => toggle(s)}>
                        {s.enable ? t("admin.indexers.disable") : t("admin.indexers.enable")}
                      </Button>
                      <Button variant="danger" busy={busy === `remove-${s.id}`} onClick={() => void remove(s)}>
                        {t("admin.indexers.remove")}
                      </Button>
                    </div>
                  </li>
                );
              })}
            </ul>
            <div className="toolbar">
              <Button busy={busy === "test-all"} onClick={testAll}>
                {t("admin.indexers.testAll")}
              </Button>
            </div>
          </>
        ))}

      {form === null && (
        <form className="stack" onSubmit={searchCatalog} data-arr="indexer-catalog">
          <h4>{t("admin.indexers.add")}</h4>
          <Field label={t("admin.indexers.searchCatalog")}>
            {(c) => (
              <input
                {...c}
                type="search"
                name="indexer-q"
                value={query}
                placeholder={t("admin.indexers.catalogPlaceholder")}
                onChange={(e) => setQuery(e.target.value)}
              />
            )}
          </Field>
          <div className="toolbar">
            <Button type="submit" busy={busy === "catalog"}>
              {t("admin.indexers.find")}
            </Button>
          </div>
          {catalog !== null &&
            (catalog.length === 0 ? (
              <p className="muted">{t("admin.indexers.noMatch")}</p>
            ) : (
              <ul className="stack">
                {catalog.map((d) => (
                  <li key={d.key}>
                    <strong>{d.name}</strong>
                    {d.language && ` · ${d.language}`}
                    {` · ${t(`admin.indexers.privacy.${d.privacy === "public" ? "public" : "private"}`)}`}{" "}
                    <Button busy={busy === `open-${d.key}`} onClick={() => openNew(d)}>
                      {t("admin.indexers.choose")}
                    </Button>
                    {d.description && <p className="muted">{d.description}</p>}
                  </li>
                ))}
              </ul>
            ))}
        </form>
      )}

      {form !== null && (
        <form className="stack" onSubmit={save} data-arr="indexer-form">
          <h4>{form.site ? t("admin.indexers.editTitle", { name: form.site.name }) : t("admin.indexers.newTitle", { name: form.definition?.name ?? "" })}</h4>
          <Field label={t("admin.indexers.name")}>
            {(c) => <input {...c} name="indexer-name" value={name} onChange={(e) => setName(e.target.value)} />}
          </Field>
          <SiteForm
            fields={form.fields}
            values={values}
            showAdvanced={advanced}
            onChange={(n, v) => setValues((old) => ({ ...old, [n]: v }))}
          />
          {form.fields.some((f) => f.advanced) && (
            <label>
              <input type="checkbox" checked={advanced} onChange={(e) => setAdvanced(e.target.checked)} />{" "}
              {t("admin.indexers.advanced")}
            </label>
          )}
          <p className="muted">{t("admin.indexers.testedOnSave")}</p>
          <div className="toolbar">
            <Button type="submit" variant="primary" busy={busy === "save"}>
              {t("admin.indexers.save")}
            </Button>
            <Button onClick={() => setForm(null)}>{t("admin.indexers.cancel")}</Button>
          </div>
        </form>
      )}
      {error && <p role="alert">{error}</p>}
    </section>
  );
}
