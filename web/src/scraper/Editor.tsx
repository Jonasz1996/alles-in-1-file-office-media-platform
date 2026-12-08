// De opzet van een opdracht (plugin webscraper): adressen, items, velden, volgende pagina,
// detailpagina's, planning, melding en de geavanceerde instellingen, met een voorbeeld van wat
// de server ervan maakt en voorstellen voor wie geen CSS kent. Of een sitemap met eigen regels
// zoals WebScraper.io (Sitemap.tsx).

import { type FormEvent, type JSX, useEffect, useState } from "react";
import { api } from "../api";
import { errorText, t } from "../i18n";
import { Button } from "../ui/Button";
import { Field } from "../ui/Field";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import {
  API,
  ATTRS,
  blankField,
  errorLabel,
  type FieldSpec,
  headersText,
  INTERVALS,
  intervalLabel,
  type Job,
  KEEPS,
  namedFields,
  type Preview,
  show,
  urlLines,
} from "./api";
import { SitemapEditor } from "./Sitemap";
import type { Sitemap, SitemapSelector } from "./sitemap";

interface Draft {
  name: string;
  urls: string;
  source: "html" | "json" | "sitemap";
  method: "GET" | "POST";
  body: string;
  headers: string;
  item: string;
  fields: FieldSpec[];
  next: string;
  max_pages: number;
  detail_field: string;
  detail_fields: FieldSpec[];
  delay_ms: number;
  interval_min: number | null;
  notify: "none" | "new" | "all";
  webhook: string;
  keep: number;
  /** De selectors van een sitemap (zoals WebScraper.io) */
  selectors: SitemapSelector[];
}

const MAX_PAGES = 50;
const MAX_PAGES_SITEMAP = 1000;

function draftOf(job: Job | null): Draft {
  const sitemap = job?.source === "sitemap";
  return {
    name: job?.name ?? "",
    urls: (job?.urls ?? []).join("\n"),
    source: job?.source ?? "html",
    method: job?.method ?? "GET",
    body: job?.body ?? "",
    headers: headersText(job?.headers),
    item: job?.item ?? "",
    fields: !sitemap && job?.fields.length ? job.fields : [blankField()],
    next: job?.next ?? "",
    max_pages: job?.max_pages ?? 1,
    detail_field: job?.detail_field ?? "",
    detail_fields: job?.detail_fields.length ? job.detail_fields : [blankField()],
    delay_ms: job?.delay_ms ?? 1000,
    interval_min: job ? job.interval_min : 360,
    notify: job?.notify ?? "new",
    webhook: job?.webhook ?? "",
    keep: job?.keep ?? 1000,
    selectors: sitemap ? (job.fields as unknown as SitemapSelector[]) : [],
  };
}

function payload(d: Draft): Record<string, unknown> {
  if (d.source === "sitemap") {
    return {
      name: d.name.trim(),
      urls: urlLines(d.urls),
      source: "sitemap",
      method: "GET",
      body: "",
      headers: d.headers,
      item: "",
      fields: d.selectors,
      next: "",
      max_pages: d.max_pages,
      detail_field: "",
      detail_fields: [],
      delay_ms: d.delay_ms,
      interval_min: d.interval_min,
      notify: d.notify,
      webhook: d.webhook.trim(),
      keep: d.keep,
    };
  }
  return {
    name: d.name.trim(),
    urls: urlLines(d.urls),
    source: d.source,
    method: d.method,
    body: d.method === "POST" ? d.body : "",
    headers: d.headers,
    item: d.item.trim(),
    fields: namedFields(d.fields),
    next: d.next.trim(),
    max_pages: d.max_pages,
    detail_field: d.detail_field,
    detail_fields: d.detail_field ? namedFields(d.detail_fields) : [],
    delay_ms: d.delay_ms,
    interval_min: d.interval_min,
    notify: d.notify,
    webhook: d.webhook.trim(),
    keep: d.keep,
  };
}

export function Editor({ job, onSaved, onCancel }: { job: Job | null; onSaved: (saved: Job) => void; onCancel: () => void }): JSX.Element {
  const [d, setD] = useState<Draft | null>(job ? null : draftOf(null));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const jobId = job?.id;

  useEffect(() => {
    if (!jobId) return;
    // De kopteksten staan alleen bij één opdracht (niet in de lijst)
    api.request<Job>("GET", `${API}/jobs/${jobId}`).then(
      (full) => setD(draftOf(full)),
      (e) => toast(errorText(e), { kind: "error" }),
    );
  }, [jobId]);

  if (!d) return <Spinner />;
  const draft = d;
  const set = (patch: Partial<Draft>) => setD({ ...draft, ...patch });

  async function runPreview(over: Partial<Draft> = {}, suggest = true) {
    const x = { ...draft, ...over };
    const url = urlLines(x.urls)[0];
    if (!url) return;
    setBusy(true);
    setError(null);
    try {
      const p = payload(x);
      const r = await api.request<Preview>("POST", `${API}/preview`, {
        url,
        source: p.source,
        method: p.method,
        body: p.body,
        headers: p.headers,
        item: p.item,
        fields: p.fields,
        next: p.next,
        detail_field: p.detail_field,
        detail_fields: p.detail_fields,
        suggest,
      });
      setPreview(r);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  async function save(run: boolean) {
    setBusy(true);
    setError(null);
    try {
      const body = payload(draft);
      const saved = job ? await api.request<Job>("PATCH", `${API}/jobs/${job.id}`, body) : await api.request<Job>("POST", `${API}/jobs`, body);
      if (run) await api.request("POST", `${API}/jobs/${saved.id}/run`);
      onSaved(saved);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    void save(!job);
  }

  /** Een andere soort. Naar een sitemap: de opzet die er al stond wordt de eerste versie (items →
   * element, velden, volgende pagina → paginering, detailpagina → link met kinderen). */
  async function changeSource(source: Draft["source"]) {
    if (source === draft.source) return;
    if (source !== "sitemap") {
      set({ source, max_pages: Math.min(draft.max_pages, MAX_PAGES) });
      return;
    }
    const patch: Partial<Draft> = { source, max_pages: Math.max(draft.max_pages, 100) };
    const p = payload(draft);
    if (!draft.selectors.length && draft.source === "html" && (p.item || (p.fields as unknown[]).length)) {
      setBusy(true);
      try {
        const converted = await api.request<Sitemap>("POST", `${API}/sitemap/convert`, { ...p, name: p.name || "webscraper", source: "html" });
        patch.selectors = converted.selectors;
        patch.urls = converted.startUrl.join("\n");
      } catch (e) {
        setError(errorText(e));
      } finally {
        setBusy(false);
      }
    }
    setD((x) => (x ? { ...x, ...patch } : x));
  }

  function importSitemap(sitemap: Sitemap) {
    setD((x) => (x ? { ...x, selectors: sitemap.selectors, urls: sitemap.startUrl.join("\n"), name: x.name.trim() ? x.name : sitemap._id } : x));
  }

  function pickSuggestion(selector: string) {
    set({ item: selector });
    void runPreview({ item: selector });
  }

  function applyFields() {
    const s = preview?.suggestions;
    if (!s?.fields.length) return;
    const item = draft.item || s.items[0]?.selector || "";
    set({ item, fields: s.fields });
    void runPreview({ item, fields: s.fields }, false);
  }

  function preset(kind: "links" | "table") {
    if (kind === "links") {
      const fields = [
        { ...blankField("titel") },
        { ...blankField("link"), attr: "href", key: true },
      ];
      set({ source: "html", item: "a[href]", fields });
      void runPreview({ source: "html", item: "a[href]", fields }, false);
    } else {
      set({ source: "html", item: "tr", fields: [blankField()] });
      void runPreview({ source: "html", item: "tr", fields: [] });
    }
  }

  const json = draft.source === "json";
  const sitemap = draft.source === "sitemap";
  const intervals = draft.interval_min && !INTERVALS.includes(draft.interval_min) ? [...INTERVALS, draft.interval_min].sort((a, b) => a - b) : INTERVALS;
  const keeps = KEEPS.includes(draft.keep) ? KEEPS : [...KEEPS, draft.keep].sort((a, b) => a - b);
  const names = namedFields(draft.fields).map((f) => f.name);

  return (
    <form className="stack scraper-form" onSubmit={submit}>
      <Field label={t("webscraper.setup.name")}>
        {(p) => <input {...p} required maxLength={200} value={draft.name} onChange={(e) => set({ name: e.target.value })} />}
      </Field>
      <Field label={t("webscraper.setup.urls")} hint={sitemap ? t("webscraper.sitemap.urlsHint") : t("webscraper.setup.urlsHint")}>
        {(p) => <textarea {...p} required rows={2} value={draft.urls} onChange={(e) => set({ urls: e.target.value })} placeholder={t("webscraper.setup.urlPlaceholder")} />}
      </Field>
      <fieldset className="scraper-inline">
        <legend>{t("webscraper.setup.source")}</legend>
        <label>
          <input type="radio" name="source" checked={draft.source === "html"} disabled={busy} onChange={() => void changeSource("html")} /> {t("webscraper.setup.html")}
        </label>
        <label>
          <input type="radio" name="source" checked={json} disabled={busy} onChange={() => void changeSource("json")} /> {t("webscraper.setup.json")}
        </label>
        <label>
          <input type="radio" name="source" checked={sitemap} disabled={busy} onChange={() => void changeSource("sitemap")} /> {t("webscraper.sitemap.source")}
        </label>
      </fieldset>
      {sitemap && (
        <SitemapEditor
          selectors={draft.selectors}
          onChange={(selectors) => setD((x) => (x ? { ...x, selectors } : x))}
          urls={urlLines(draft.urls)}
          headers={draft.headers}
          name={draft.name}
          onImport={importSitemap}
        />
      )}
      {sitemap && (
        <Field label={t("webscraper.sitemap.maxPages")} hint={t("webscraper.sitemap.maxPagesHint")}>
          {(p) => (
            <input
              {...p}
              type="number"
              min={1}
              max={MAX_PAGES_SITEMAP}
              value={draft.max_pages}
              onChange={(e) => set({ max_pages: Math.max(1, Math.min(MAX_PAGES_SITEMAP, Number(e.target.value) || 1)) })}
            />
          )}
        </Field>
      )}
      {!json && !sitemap && (
        <p className="scraper-presets">
          {t("webscraper.setup.presets")}{" "}
          <Button variant="ghost" disabled={busy || !urlLines(draft.urls).length} onClick={() => preset("links")}>
            {t("webscraper.setup.presetLinks")}
          </Button>{" "}
          <Button variant="ghost" disabled={busy || !urlLines(draft.urls).length} onClick={() => preset("table")}>
            {t("webscraper.setup.presetTable")}
          </Button>
        </p>
      )}
      {!sitemap && (
        <Field label={t("webscraper.setup.item")} hint={json ? t("webscraper.setup.itemHintJson") : t("webscraper.setup.itemHint")}>
          {(p) => <input {...p} value={draft.item} onChange={(e) => set({ item: e.target.value })} placeholder={json ? "data.results" : "li.product"} />}
        </Field>
      )}

      <fieldset className="scraper-fieldset" hidden={sitemap}>
        <legend>{t("webscraper.setup.fields")}</legend>
        <p className="muted">{json ? t("webscraper.setup.fieldsHintJson") : t("webscraper.setup.fieldsHint")}</p>
        <FieldRows fields={draft.fields} json={json} group="item" onChange={(fields) => set({ fields })} />
        <p className="muted scraper-small">{t("webscraper.setup.fieldHelp")}</p>
      </fieldset>

      <div className="scraper-row" hidden={sitemap}>
        <Field label={t("webscraper.setup.next")} hint={json ? t("webscraper.setup.nextHintJson") : t("webscraper.setup.nextHint")}>
          {(p) => <input {...p} value={draft.next} onChange={(e) => set({ next: e.target.value })} placeholder={json ? "links.next" : "a.next"} />}
        </Field>
        <Field label={t("webscraper.setup.maxPages")}>
          {(p) => (
            <input
              {...p}
              type="number"
              min={1}
              max={MAX_PAGES}
              value={Math.min(draft.max_pages, MAX_PAGES)}
              onChange={(e) => set({ max_pages: Math.max(1, Math.min(MAX_PAGES, Number(e.target.value) || 1)) })}
            />
          )}
        </Field>
      </div>

      <details className="scraper-details" open={!!draft.detail_field} hidden={sitemap}>
        <summary>{t("webscraper.setup.detail")}</summary>
        <p className="muted">{t("webscraper.setup.detailHint")}</p>
        <Field label={t("webscraper.setup.detailField")}>
          {(p) => (
            <select {...p} value={draft.detail_field} onChange={(e) => set({ detail_field: e.target.value })}>
              <option value="">{t("webscraper.setup.detailNone")}</option>
              {names.map((n) => (
                <option key={n} value={n}>
                  {n}
                </option>
              ))}
            </select>
          )}
        </Field>
        {draft.detail_field && (
          <fieldset className="scraper-fieldset">
            <legend>{t("webscraper.setup.detailFields")}</legend>
            <FieldRows fields={draft.detail_fields} json={json} group="detail" onChange={(detail_fields) => set({ detail_fields })} />
          </fieldset>
        )}
      </details>

      <div className="scraper-row">
        <Field label={t("webscraper.setup.schedule")}>
          {(p) => (
            <select {...p} value={draft.interval_min ?? ""} onChange={(e) => set({ interval_min: e.target.value ? Number(e.target.value) : null })}>
              <option value="">{t("webscraper.when.manual")}</option>
              {intervals.map((m) => (
                <option key={m} value={m}>
                  {intervalLabel(m)}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label={t("webscraper.setup.notify")} hint={t("webscraper.setup.notifyHint")}>
          {(p) => (
            <select {...p} value={draft.notify} onChange={(e) => set({ notify: e.target.value as Draft["notify"] })}>
              <option value="none">{t("webscraper.setup.notifyNone")}</option>
              <option value="new">{t("webscraper.setup.notifyNew")}</option>
              <option value="all">{t("webscraper.setup.notifyAll")}</option>
            </select>
          )}
        </Field>
        <Field label={t("webscraper.setup.keep")}>
          {(p) => (
            <select {...p} value={draft.keep} onChange={(e) => set({ keep: Number(e.target.value) })}>
              {keeps.map((n) => (
                <option key={n} value={n}>
                  {t("webscraper.setup.keepN", { n })}
                </option>
              ))}
            </select>
          )}
        </Field>
      </div>

      <details className="scraper-details" open={draft.method === "POST" || !!draft.headers || !!draft.webhook}>
        <summary>{t("webscraper.setup.advanced")}</summary>
        <div className="scraper-row">
          <Field label={t("webscraper.setup.method")}>
            {(p) => (
              <select {...p} value={sitemap ? "GET" : draft.method} disabled={sitemap} onChange={(e) => set({ method: e.target.value as Draft["method"] })}>
                <option value="GET">{t("webscraper.setup.get")}</option>
                <option value="POST">{t("webscraper.setup.post")}</option>
              </select>
            )}
          </Field>
          <Field label={t("webscraper.setup.delay")}>
            {(p) => (
              <input
                {...p}
                type="number"
                min={0}
                max={60000}
                step={100}
                value={draft.delay_ms}
                onChange={(e) => set({ delay_ms: Math.max(0, Math.min(60000, Number(e.target.value) || 0)) })}
              />
            )}
          </Field>
        </div>
        {draft.method === "POST" && !sitemap && (
          <Field label={t("webscraper.setup.body")} hint={t("webscraper.setup.bodyHint")}>
            {(p) => <textarea {...p} rows={3} value={draft.body} onChange={(e) => set({ body: e.target.value })} />}
          </Field>
        )}
        <Field label={t("webscraper.setup.headers")} hint={t("webscraper.setup.headersHint")}>
          {(p) => <textarea {...p} rows={2} value={draft.headers} onChange={(e) => set({ headers: e.target.value })} spellCheck={false} />}
        </Field>
        <Field label={t("webscraper.setup.webhook")} hint={t("webscraper.setup.webhookHint")}>
          {(p) => <input {...p} type="url" value={draft.webhook} onChange={(e) => set({ webhook: e.target.value })} placeholder={t("webscraper.setup.urlPlaceholder")} />}
        </Field>
      </details>

      {error && (
        <p className="field-error" role="alert">
          {error}
        </p>
      )}
      <p className="scraper-actions">
        {!sitemap && (
          <>
            <Button disabled={busy || !urlLines(draft.urls).length} onClick={() => void runPreview()}>
              {t("webscraper.setup.preview")}
            </Button>{" "}
          </>
        )}
        <Button type="submit" disabled={busy}>
          {job ? t("webscraper.setup.save") : t("webscraper.setup.saveRun")}
        </Button>{" "}
        <Button variant="ghost" onClick={onCancel}>
          {t("webscraper.setup.cancel")}
        </Button>
        {busy && <Spinner />}
      </p>
      {preview && !sitemap && <PreviewPanel preview={preview} draft={draft} busy={busy} onPick={pickSuggestion} onFields={applyFields} />}
    </form>
  );
}

function FieldRows({
  fields,
  json,
  group,
  onChange,
}: {
  fields: FieldSpec[];
  json: boolean;
  group: "item" | "detail";
  onChange: (fields: FieldSpec[]) => void;
}): JSX.Element {
  const change = (i: number, patch: Partial<FieldSpec>) => onChange(fields.map((f, j) => (j === i ? { ...f, ...patch } : f)));
  const prefix = group === "detail" ? `${t("webscraper.setup.detail")}: ` : "";
  return (
    <>
      <div className="scraper-scroll">
        <table className="scraper-table scraper-fields">
          <thead>
            <tr>
              <th>{t("webscraper.setup.fieldName")}</th>
              <th>{json ? t("webscraper.setup.path") : t("webscraper.setup.selector")}</th>
              {!json && <th>{t("webscraper.setup.what")}</th>}
              <th>{t("webscraper.setup.regex")}</th>
              <th>{t("webscraper.setup.key")}</th>
              <th>{t("webscraper.setup.all")}</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {fields.map((f, i) => {
              const n = i + 1;
              const other = !(ATTRS as readonly string[]).includes(f.attr);
              return (
                // De volgorde van de velden is de volgorde van de kolommen; een veld heeft nog
                // geen vaste id (de naam kan net veranderen)
                <tr key={i}>
                  <td>
                    <input aria-label={`${prefix}${t("webscraper.setup.fieldName")} ${n}`} maxLength={60} value={f.name} onChange={(e) => change(i, { name: e.target.value })} />
                  </td>
                  <td>
                    <input
                      aria-label={`${prefix}${json ? t("webscraper.setup.path") : t("webscraper.setup.selector")} ${n}`}
                      value={f.selector}
                      spellCheck={false}
                      onChange={(e) => change(i, { selector: e.target.value })}
                    />
                  </td>
                  {!json && (
                    <td className="scraper-attr">
                      <select
                        aria-label={`${prefix}${t("webscraper.setup.what")} ${n}`}
                        value={other ? "attribute" : f.attr}
                        onChange={(e) => change(i, { attr: e.target.value === "attribute" ? "data-id" : e.target.value })}
                      >
                        {ATTRS.map((a) => (
                          <option key={a} value={a}>
                            {t(`webscraper.setup.attrs.${a}`)}
                          </option>
                        ))}
                        <option value="attribute">{t("webscraper.setup.attrs.attribute")}</option>
                      </select>
                      {other && (
                        <input aria-label={`${prefix}${t("webscraper.setup.attrName")} ${n}`} value={f.attr} spellCheck={false} onChange={(e) => change(i, { attr: e.target.value })} />
                      )}
                    </td>
                  )}
                  <td>
                    <input aria-label={`${prefix}${t("webscraper.setup.regex")} ${n}`} value={f.regex} spellCheck={false} maxLength={200} onChange={(e) => change(i, { regex: e.target.value })} />
                  </td>
                  <td className="scraper-check">
                    <input type="checkbox" aria-label={`${prefix}${t("webscraper.setup.key")} ${n}`} checked={f.key} onChange={(e) => change(i, { key: e.target.checked })} />
                  </td>
                  <td className="scraper-check">
                    <input type="checkbox" aria-label={`${prefix}${t("webscraper.setup.all")} ${n}`} checked={f.all} onChange={(e) => change(i, { all: e.target.checked })} />
                  </td>
                  <td>
                    <button
                      type="button"
                      className="link"
                      aria-label={t("webscraper.setup.removeField", { name: f.name || String(n) })}
                      onClick={() => onChange(fields.length > 1 ? fields.filter((_, j) => j !== i) : [blankField()])}
                    >
                      ✕
                    </button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p>
        <Button variant="ghost" onClick={() => onChange([...fields, blankField()])}>
          {t("webscraper.setup.addField")}
        </Button>
      </p>
    </>
  );
}

function PreviewPanel({
  preview,
  draft,
  busy,
  onPick,
  onFields,
}: {
  preview: Preview;
  draft: Draft;
  busy: boolean;
  onPick: (selector: string) => void;
  onFields: () => void;
}): JSX.Element {
  const columns = namedFields(draft.fields).map((f) => f.name);
  const s = preview.suggestions;
  return (
    <section className="stack scraper-preview" aria-label={t("webscraper.setup.preview")}>
      {preview.error && (
        <p className="field-error" role="alert">
          {errorLabel(preview.error)}
        </p>
      )}
      {preview.kind === "json" && draft.source === "html" && <p className="field-error">{t("webscraper.setup.previewIsJson")}</p>}
      {preview.kind === "html" && draft.source === "json" && <p className="field-error">{t("webscraper.setup.previewIsHtml")}</p>}
      {s && (
        <div>
          <h3>{t("webscraper.setup.suggestions")}</h3>
          {s.items.length === 0 ? (
            <p className="muted">{t("webscraper.setup.suggestionsNone")}</p>
          ) : (
            <ul className="scraper-chips">
              {s.items.map((x) => (
                <li key={x.selector}>
                  <button
                    type="button"
                    className={x.selector === draft.item ? "scraper-chip current" : "scraper-chip"}
                    title={x.sample}
                    disabled={busy}
                    onClick={() => onPick(x.selector)}
                  >
                    {t("webscraper.setup.suggestion", { selector: x.selector, count: x.count })}
                  </button>
                </li>
              ))}
            </ul>
          )}
          {s.fields.length > 0 && (
            <p>
              <Button disabled={busy} onClick={onFields}>
                {t("webscraper.setup.suggestFields")}
              </Button>{" "}
              <span className="muted">{s.fields.map((f) => f.name).join(", ")}</span>
            </p>
          )}
        </div>
      )}
      {!preview.error &&
        (columns.length === 0 ? (
          <p className="muted">{t("webscraper.setup.previewNoFields")}</p>
        ) : (
          <div>
            <p>
              <strong>{t("webscraper.setup.previewCount", { n: preview.count })}</strong>
              {draft.next && (
                <span className="muted">
                  {" · "}
                  {preview.next_url ? t("webscraper.setup.previewNext", { url: preview.next_url }) : t("webscraper.setup.previewNoNext")}
                </span>
              )}
            </p>
            {preview.items.length > 0 && <ValuesTable columns={columns} rows={preview.items} />}
            {preview.detail && (
              <div>
                <h3>{t("webscraper.setup.previewDetail")}</h3>
                <dl className="scraper-dl">
                  {Object.entries(preview.detail).map(([k, v]) => (
                    <div key={k}>
                      <dt>{k === "_error" ? t("webscraper.runs.error") : k}</dt>
                      <dd>{k === "_error" ? errorLabel(show(v)) : show(v)}</dd>
                    </div>
                  ))}
                </dl>
              </div>
            )}
          </div>
        ))}
    </section>
  );
}

function ValuesTable({ columns, rows }: { columns: string[]; rows: Record<string, string | string[]>[] }): JSX.Element {
  return (
    <div className="scraper-scroll">
      <table className="scraper-table">
        <thead>
          <tr>
            {columns.map((c) => (
              <th key={c}>{c}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            // Een voorbeeld verandert niet: de plaats is een vaste sleutel
            <tr key={i}>
              {columns.map((c) => (
                <td key={c}>{show(row[c])}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
