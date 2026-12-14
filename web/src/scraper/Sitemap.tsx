// Regels-modus van de webscraper (plugin webscraper, docs/webscraper.md): een sitemap zoals
// WebScraper.io. Bovenaan de boom met selectors (elk onder zijn ouder), daaronder het formulier van
// de gekozen selector en het voorbeeld: wat de sitemap op een pagina vindt en welke pagina's hij
// daarna opent. Klik zo'n pagina aan om verder te kijken, zoals bladeren in WebScraper.io.

import { type JSX, type KeyboardEvent, useState } from "react";
import { api } from "../api";
import { errorText, type MessageKey, t } from "../i18n";
import { Button } from "../ui/Button";
import { confirm } from "../ui/dialogs";
import { Field } from "../ui/Field";
import { Spinner } from "../ui/Spinner";
import { API, errorLabel, safeUrl, saveBlob, shortUrl } from "./api";
import {
  canHaveChildren,
  columnsFrom,
  columnsOf,
  idProblem,
  isElement,
  isPagination,
  isXml,
  MAX_SELECTORS,
  NO_BROWSER,
  newSelector,
  opensPages,
  PAGINATION_TYPES,
  pageParents,
  parentOptions,
  parseSitemap,
  ROOT,
  removeSelector,
  replaceSelector,
  type Sitemap,
  type SitemapPreview,
  type SitemapSelector,
  sitemapColumns,
  slug,
  type TableColumn,
  TYPES,
  toSitemap,
  tree,
  uniqueId,
  withType,
} from "./sitemap";

const EXAMPLE_SELECTOR = "div.product";
const EXAMPLE_TABLE = "table";
const EXAMPLE_PAGES = ".pagination a";
const EXAMPLE_URL = "https://";
const TYPE_KEYS: Record<string, string> = {
  SelectorElement: "element",
  SelectorText: "text",
  SelectorLink: "link",
  SelectorImage: "image",
  SelectorTable: "table",
  SelectorElementAttribute: "attribute",
  SelectorHTML: "html",
  SelectorGroup: "group",
  SelectorPagination: "pagination",
  SelectorSitemapXmlLink: "xml",
  SelectorElementClick: "click",
  SelectorElementScroll: "scroll",
  SelectorPopupLink: "popup",
};

function typeLabel(type: string): string {
  const key = TYPE_KEYS[type];
  return key ? t(`webscraper.sitemap.types.${key}` as MessageKey) : type;
}

interface Editing {
  original: SitemapSelector | null;
  value: SitemapSelector;
}

export function SitemapEditor({
  selectors,
  onChange,
  urls,
  headers,
  name,
  onImport,
}: {
  selectors: SitemapSelector[];
  onChange: (next: SitemapSelector[]) => void;
  /** De start-adressen (met hun reeksen) */
  urls: string[];
  headers: string;
  name: string;
  onImport: (sitemap: Sitemap) => void;
}): JSX.Element {
  const [editing, setEditing] = useState<Editing | null>(null);
  const [paste, setPaste] = useState<string | null>(null);
  const [pasteBad, setPasteBad] = useState(false);
  const [preview, setPreview] = useState<SitemapPreview | null>(null);
  const [page, setPage] = useState<{ url: string; parent: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const parents = pageParents(selectors);
  const url = page?.url ?? urls[0] ?? "";
  const parent = page && parents.includes(page.parent) ? page.parent : ROOT;
  const full = selectors.length >= MAX_SELECTORS;

  async function look(target = url, from = parent) {
    if (!target.trim() || !selectors.length) return;
    setBusy(true);
    setError(null);
    try {
      const r = await api.request<SitemapPreview>("POST", `${API}/sitemap/preview`, { url: target.trim(), selectors, parent: from, headers });
      setPreview(r);
      setPage({ url: target.trim(), parent: from });
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  function add(parentId: string) {
    const above = selectors.find((s) => s.id === parentId);
    // Bovenaan en onder een paginering staat meestal de lijst (een element), daaronder de velden
    const type = !above || isPagination(above.type) ? "SelectorElement" : "SelectorText";
    const id = uniqueId(type === "SelectorElement" ? t("webscraper.sitemap.newElement") : t("webscraper.sitemap.newField"), selectors);
    setEditing({ original: null, value: newSelector(type, id, parentId) });
  }

  function save(original: SitemapSelector | null, value: SitemapSelector) {
    onChange(original ? replaceSelector(selectors, original, value) : [...selectors, value]);
    setEditing(null);
  }

  async function remove(sel: SitemapSelector) {
    const after = removeSelector(selectors, sel.id);
    const below = selectors.length - after.length - 1;
    if (below > 0) {
      const ok = await confirm({
        title: t("webscraper.sitemap.remove"),
        message: t("webscraper.sitemap.removeText", { id: sel.id, n: below }),
        confirm: t("webscraper.sitemap.remove"),
        danger: true,
      });
      if (!ok) return;
    }
    onChange(after);
    setEditing(null); // de selectors zijn nieuw (de ouders kunnen veranderd zijn)
  }

  function usePasted() {
    const parsed = parseSitemap(paste ?? "");
    if (!parsed || parsed.selectors.length === 0) {
      setPasteBad(true);
      return;
    }
    onImport(parsed);
    setPaste(null);
    setPasteBad(false);
    setPreview(null);
    setPage(null);
    setEditing(null);
  }

  function exportFile() {
    const data = toSitemap(name, urls, selectors);
    saveBlob(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }), `${slug(name)}-sitemap.json`);
  }

  const counts = preview?.counts ?? {};
  return (
    <div className="stack scraper-sitemap">
      <fieldset className="scraper-fieldset">
        <legend>{t("webscraper.sitemap.selectors")}</legend>
        <p className="muted">{t("webscraper.sitemap.intro")}</p>
        <ul className="scraper-tree" aria-label={t("webscraper.sitemap.selectors")}>
          <li className="scraper-node">
            <span className="scraper-node-main">
              <code>{ROOT}</code>
              <span className="muted">{t("webscraper.sitemap.root")}</span>
            </span>
            <span className="scraper-node-tools">
              <button type="button" className="link" disabled={full} onClick={() => add(ROOT)} aria-label={t("webscraper.sitemap.addChildNamed", { id: ROOT })}>
                {t("webscraper.sitemap.addChild")}
              </button>
            </span>
          </li>
          {tree(selectors).map(({ sel, depth, also }) => (
            <li key={sel.id} className={`scraper-node d${Math.min(depth + 1, 8)}${editing?.original === sel ? " current" : ""}`}>
              <span className="scraper-node-main">
                <strong>{sel.id}</strong>
                <span className="muted">{typeLabel(sel.type)}</span>
                {sel.selector && <code>{sel.selector}</code>}
                {sel.multiple && <span className="scraper-badge">{t("webscraper.sitemap.multiple")}</span>}
                {sel.key && <span className="scraper-badge">{t("webscraper.setup.key")}</span>}
                {preview && counts[sel.id] !== undefined && (
                  <span className={counts[sel.id] ? "scraper-badge new" : "scraper-badge gone"}>{t("webscraper.sitemap.found", { n: counts[sel.id] })}</span>
                )}
                {also.length > 0 && (
                  <span className="muted scraper-small">{t("webscraper.sitemap.also", { names: also.map((p) => (p === sel.id ? t("webscraper.sitemap.itself") : p)).join(", ") })}</span>
                )}
              </span>
              <span className="scraper-node-tools">
                <button type="button" className="link" onClick={() => setEditing({ original: sel, value: sel })} aria-label={t("webscraper.sitemap.editNamed", { id: sel.id })}>
                  {t("webscraper.sitemap.edit")}
                </button>
                {canHaveChildren(sel.type) && (
                  <button type="button" className="link" disabled={full} onClick={() => add(sel.id)} aria-label={t("webscraper.sitemap.addChildNamed", { id: sel.id })}>
                    {t("webscraper.sitemap.addChild")}
                  </button>
                )}
                <button type="button" className="link" onClick={() => void remove(sel)} aria-label={t("webscraper.sitemap.removeNamed", { id: sel.id })}>
                  ✕
                </button>
              </span>
            </li>
          ))}
        </ul>
        {selectors.length === 0 && <p className="muted">{t("webscraper.sitemap.empty")}</p>}
        {editing && (
          <SelectorForm
            key={`${editing.original?.id ?? ""} ${editing.value.id} ${editing.value.parentSelectors.join(" ")}`}
            selectors={selectors}
            editing={editing}
            headers={preview?.tables[editing.original?.id ?? editing.value.id]}
            onDone={save}
            onCancel={() => setEditing(null)}
          />
        )}
        <p className="scraper-actions">
          <Button
            variant="ghost"
            onClick={() => {
              setPaste("");
              setPasteBad(false);
            }}
          >
            {t("webscraper.sitemap.paste")}
          </Button>
          <Button variant="ghost" disabled={!selectors.length} onClick={exportFile}>
            {t("webscraper.sitemap.export")}
          </Button>
        </p>
        {paste !== null && (
          <div className="stack">
            <Field label={t("webscraper.sitemap.pasteLabel")} hint={t("webscraper.sitemap.pasteHint")} error={pasteBad ? t("webscraper.sitemap.pasteBad") : null}>
              {(p) => <textarea {...p} rows={6} spellCheck={false} value={paste} onChange={(e) => setPaste(e.target.value)} />}
            </Field>
            <p className="scraper-actions">
              <Button disabled={!paste.trim()} onClick={usePasted}>
                {t("webscraper.sitemap.pasteUse")}
              </Button>
              <Button variant="ghost" onClick={() => setPaste(null)}>
                {t("webscraper.setup.cancel")}
              </Button>
            </p>
          </div>
        )}
      </fieldset>

      <section className="stack scraper-preview" aria-label={t("webscraper.sitemap.previewTitle")}>
        <h3>{t("webscraper.sitemap.previewTitle")}</h3>
        <p className="muted">{t("webscraper.sitemap.previewHint")}</p>
        <div className="scraper-toolbar">
          <span className="scraper-grow">
            <Field label={t("webscraper.sitemap.page")}>
              {(p) => <input {...p} inputMode="url" spellCheck={false} value={url} placeholder={EXAMPLE_URL} onChange={(e) => setPage({ url: e.target.value, parent })} />}
            </Field>
          </span>
          <Field label={t("webscraper.sitemap.openedBy")}>
            {(p) => (
              <select {...p} value={parent} onChange={(e) => setPage({ url, parent: e.target.value })}>
                {parents.map((id) => (
                  <option key={id} value={id}>
                    {id === ROOT ? t("webscraper.sitemap.startPage") : id}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <Button disabled={busy || !url.trim() || !selectors.length} onClick={() => void look()}>
            {t("webscraper.setup.preview")}
          </Button>
          {busy && <Spinner />}
        </div>
        {error && (
          <p className="field-error" role="alert">
            {error}
          </p>
        )}
        {preview && <PreviewResult preview={preview} selectors={selectors} busy={busy} onOpen={(link, from) => void look(link, from)} />}
      </section>
    </div>
  );
}

function PreviewResult({
  preview,
  selectors,
  busy,
  onOpen,
}: {
  preview: SitemapPreview;
  selectors: SitemapSelector[];
  busy: boolean;
  onOpen: (url: string, parent: string) => void;
}): JSX.Element {
  if (preview.error) {
    return (
      <p className="field-error" role="alert">
        {errorLabel(preview.error)}
      </p>
    );
  }
  const columns = sitemapColumns(selectors).filter((c) => preview.records.some((r) => c in r));
  return (
    <div className="stack">
      <p>
        <strong>{preview.title || shortUrl(preview.url)}</strong>
        {" · "}
        {t("webscraper.sitemap.records", { n: preview.count })}
      </p>
      {preview.records.length > 0 && columns.length > 0 && <RecordsTable columns={columns} rows={preview.records} />}
      {preview.count === 0 && preview.links.length > 0 && <p className="muted">{t("webscraper.sitemap.recordsLater")}</p>}
      {preview.links.length > 0 && (
        <div>
          <h4>{t("webscraper.sitemap.links", { n: preview.links.length })}</h4>
          <ul className="scraper-pages">
            {preview.links.map((l) => {
              const href = safeUrl(l.url);
              return (
                <li key={`${l.selector} ${l.url}`}>
                  <span className="scraper-badge">{l.selector}</span>{" "}
                  {href ? (
                    <a href={href} target="_blank" rel="noopener noreferrer">
                      {shortUrl(l.url, 70)}
                    </a>
                  ) : (
                    shortUrl(l.url, 70)
                  )}{" "}
                  <button type="button" className="link" disabled={busy} onClick={() => onOpen(l.url, l.selector)} aria-label={t("webscraper.sitemap.openNamed", { url: l.url })}>
                    {t("webscraper.sitemap.open")}
                  </button>
                </li>
              );
            })}
          </ul>
        </div>
      )}
    </div>
  );
}

function RecordsTable({ columns, rows }: { columns: string[]; rows: Record<string, string>[] }): JSX.Element {
  return (
    <div className="scraper-scroll">
      <table className="scraper-table scraper-results">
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
                <td key={c}>{row[c] ?? ""}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function SelectorForm({
  selectors,
  editing,
  headers,
  onDone,
  onCancel,
}: {
  selectors: SitemapSelector[];
  editing: Editing;
  /** De koppen van de tabel in het voorbeeld (een tabel-selector) */
  headers: string[] | undefined;
  onDone: (original: SitemapSelector | null, value: SitemapSelector) => void;
  onCancel: () => void;
}): JSX.Element {
  const { original, value } = editing;
  const [s, setS] = useState<SitemapSelector>(value);
  const [self, setSelf] = useState(value.parentSelectors.includes(value.id));
  const [parents, setParents] = useState<string[]>(value.parentSelectors.filter((p) => p !== value.id));
  const [xmlText, setXmlText] = useState((value.sitemapXmlUrls ?? []).join("\n"));
  const set = (patch: Partial<SitemapSelector>) => setS((x) => ({ ...x, ...patch }));

  const ownId = original?.id ?? value.id;
  const problem = idProblem(s.id, selectors, original ?? undefined);
  const options = parentOptions(selectors, original ?? s).filter((p) => p !== ownId);
  const shown = [...options, ...parents.filter((p) => !options.includes(p))];
  const canSelf = opensPages(s.type);
  const needsSelector = !isXml(s.type);
  const attribute = s.type === "SelectorElementAttribute" || s.type === "SelectorGroup" || (isPagination(s.type) && /attribute/i.test(s.paginationType ?? ""));
  const ok = !problem && parents.length > 0 && (!needsSelector || !!s.selector.trim()) && (s.type !== "SelectorElementAttribute" || !!s.extractAttribute?.trim());

  function done() {
    if (!ok) return;
    const id = s.id.trim();
    const next: SitemapSelector = { ...s, id, selector: s.selector.trim(), parentSelectors: [...parents, ...(canSelf && self ? [id] : [])] };
    if (isXml(s.type)) {
      next.sitemapXmlUrls = xmlText
        .split("\n")
        .map((x) => x.trim())
        .filter(Boolean);
    }
    onDone(original, next);
  }

  function changeType(type: string) {
    setS(withType(s, type));
    if (isPagination(type)) setSelf(true);
  }

  // Enter in een veld neemt de selector over (en bewaart niet meteen de hele opdracht)
  function keys(e: KeyboardEvent<HTMLDivElement>) {
    if (e.key === "Enter" && e.target instanceof HTMLInputElement) {
      e.preventDefault();
      done();
    }
  }

  return (
    <div className="stack scraper-selector" role="group" aria-label={original ? t("webscraper.sitemap.editNamed", { id: original.id }) : t("webscraper.sitemap.newTitle")} onKeyDown={keys}>
      <h3>{original ? t("webscraper.sitemap.editNamed", { id: original.id }) : t("webscraper.sitemap.newTitle")}</h3>
      <div className="scraper-row">
        <Field label={t("webscraper.sitemap.id")} hint={t("webscraper.sitemap.idHint")} error={problem ? t(`webscraper.sitemap.${problem}` as MessageKey) : null}>
          {(p) => <input {...p} required maxLength={60} spellCheck={false} value={s.id} onChange={(e) => set({ id: e.target.value })} />}
        </Field>
        <Field label={t("webscraper.sitemap.type")}>
          {(p) => (
            <select {...p} value={s.type} onChange={(e) => changeType(e.target.value)}>
              {TYPES.map((x) => (
                <option key={x} value={x}>
                  {typeLabel(x)}
                </option>
              ))}
              {!(TYPES as readonly string[]).includes(s.type) && <option value={s.type}>{s.type}</option>}
            </select>
          )}
        </Field>
      </div>
      <p className="muted scraper-small">{t(`webscraper.sitemap.about.${TYPE_KEYS[s.type] ?? "element"}` as MessageKey)}</p>
      {NO_BROWSER.includes(s.type) && <p className="muted scraper-small">{t("webscraper.sitemap.noBrowser")}</p>}
      {needsSelector && (
        <Field label={t("webscraper.setup.selector")} hint={isPagination(s.type) ? t("webscraper.sitemap.selectorHintPages") : t("webscraper.sitemap.selectorHint")}>
          {(p) => (
            <input
              {...p}
              required
              spellCheck={false}
              value={s.selector}
              placeholder={s.type === "SelectorTable" ? EXAMPLE_TABLE : isPagination(s.type) ? EXAMPLE_PAGES : EXAMPLE_SELECTOR}
              onChange={(e) => set({ selector: e.target.value })}
            />
          )}
        </Field>
      )}
      <fieldset className="scraper-inline">
        <legend>{t("webscraper.sitemap.parents")}</legend>
        {shown.map((id) => (
          <label key={id}>
            <input type="checkbox" checked={parents.includes(id)} onChange={(e) => setParents(e.target.checked ? [...parents, id] : parents.filter((x) => x !== id))} />{" "}
            {id === ROOT ? t("webscraper.sitemap.rootParent") : id}
          </label>
        ))}
        {canSelf && (
          <label>
            <input type="checkbox" checked={self} onChange={(e) => setSelf(e.target.checked)} /> {t("webscraper.sitemap.itselfParent")}
          </label>
        )}
      </fieldset>
      {parents.length === 0 && <p className="field-error">{t("webscraper.sitemap.parentsNone")}</p>}
      <div className="scraper-row">
        {!isPagination(s.type) && !isXml(s.type) && s.type !== "SelectorGroup" && (
          <label className="check">
            <input type="checkbox" checked={s.multiple} onChange={(e) => set({ multiple: e.target.checked })} /> {t("webscraper.sitemap.multipleLong")}
          </label>
        )}
        {columnsOf(s).length > 0 && !isElement(s.type) && (
          <label className="check">
            <input type="checkbox" checked={!!s.key} onChange={(e) => set({ key: e.target.checked || undefined })} /> {t("webscraper.sitemap.keyLong")}
          </label>
        )}
      </div>
      {(s.type === "SelectorText" || s.type === "SelectorHTML") && (
        <Field label={t("webscraper.setup.regex")} hint={t("webscraper.sitemap.regexHint")}>
          {(p) => <input {...p} spellCheck={false} maxLength={200} value={s.regex ?? ""} onChange={(e) => set({ regex: e.target.value })} />}
        </Field>
      )}
      {attribute && (
        <Field label={t("webscraper.setup.attrName")} hint={s.type === "SelectorGroup" ? t("webscraper.sitemap.attrHintGroup") : undefined}>
          {(p) => (
            <input
              {...p}
              required={s.type === "SelectorElementAttribute"}
              spellCheck={false}
              maxLength={60}
              value={s.extractAttribute ?? ""}
              onChange={(e) => set({ extractAttribute: e.target.value })}
            />
          )}
        </Field>
      )}
      {isPagination(s.type) && (
        <Field label={t("webscraper.sitemap.paginationType")} hint={t("webscraper.sitemap.paginationHint")}>
          {(p) => (
            <select {...p} value={s.paginationType ?? "auto"} onChange={(e) => set({ paginationType: e.target.value })}>
              {PAGINATION_TYPES.map((x) => (
                <option key={x} value={x}>
                  {t(`webscraper.sitemap.pagination.${x}` as MessageKey)}
                </option>
              ))}
              {s.paginationType && !(PAGINATION_TYPES as readonly string[]).includes(s.paginationType) && <option value={s.paginationType}>{s.paginationType}</option>}
            </select>
          )}
        </Field>
      )}
      {s.type === "SelectorTable" && <TableFields sel={s} headers={headers} onChange={set} />}
      {isXml(s.type) && (
        <>
          <Field label={t("webscraper.sitemap.xmlUrls")} hint={t("webscraper.sitemap.xmlUrlsHint")}>
            {(p) => <textarea {...p} rows={2} spellCheck={false} value={xmlText} placeholder={EXAMPLE_URL} onChange={(e) => setXmlText(e.target.value)} />}
          </Field>
          <div className="scraper-row">
            <Field label={t("webscraper.sitemap.xmlRegex")} hint={t("webscraper.sitemap.xmlRegexHint")}>
              {(p) => <input {...p} spellCheck={false} maxLength={200} value={s.sitemapXmlUrlRegex ?? ""} onChange={(e) => set({ sitemapXmlUrlRegex: e.target.value })} />}
            </Field>
            <Field label={t("webscraper.sitemap.xmlPriority")}>
              {(p) => (
                <input
                  {...p}
                  type="number"
                  min={0}
                  max={1}
                  step={0.1}
                  value={s.sitemapXmlMinimumPriority ?? 0}
                  onChange={(e) => set({ sitemapXmlMinimumPriority: Math.max(0, Math.min(1, Number(e.target.value) || 0)) })}
                />
              )}
            </Field>
          </div>
        </>
      )}
      <p className="scraper-actions">
        <Button variant="primary" disabled={!ok} onClick={done}>
          {original ? t("webscraper.sitemap.apply") : t("webscraper.sitemap.addIt")}
        </Button>
        <Button variant="ghost" onClick={onCancel}>
          {t("webscraper.setup.cancel")}
        </Button>
      </p>
    </div>
  );
}

function TableFields({ sel, headers, onChange }: { sel: SitemapSelector; headers: string[] | undefined; onChange: (patch: Partial<SitemapSelector>) => void }): JSX.Element {
  const columns = sel.columns ?? [];
  const change = (i: number, patch: Partial<TableColumn>) => onChange({ columns: columns.map((c, j) => (j === i ? { ...c, ...patch } : c)) });
  return (
    <fieldset className="scraper-fieldset">
      <legend>{t("webscraper.sitemap.columns")}</legend>
      <p className="muted scraper-small">{t("webscraper.sitemap.columnsHint")}</p>
      <div className="scraper-row">
        <Field label={t("webscraper.sitemap.headerRow")}>
          {(p) => <input {...p} spellCheck={false} value={sel.tableHeaderRowSelector ?? ""} onChange={(e) => onChange({ tableHeaderRowSelector: e.target.value })} />}
        </Field>
        <Field label={t("webscraper.sitemap.dataRows")}>
          {(p) => <input {...p} spellCheck={false} value={sel.tableDataRowSelector ?? ""} onChange={(e) => onChange({ tableDataRowSelector: e.target.value })} />}
        </Field>
      </div>
      {headers && headers.length > 0 && (
        <p>
          {t("webscraper.sitemap.columnsFound", { names: headers.join(", ") })}{" "}
          <Button variant="ghost" onClick={() => onChange({ columns: columnsFrom(headers) })}>
            {t("webscraper.sitemap.columnsUse")}
          </Button>
        </p>
      )}
      {columns.length > 0 && (
        <div className="scraper-scroll">
          <table className="scraper-table scraper-fields">
            <thead>
              <tr>
                <th>{t("webscraper.sitemap.columnHeader")}</th>
                <th>{t("webscraper.sitemap.columnName")}</th>
                <th>{t("webscraper.sitemap.columnExtract")}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {columns.map((c, i) => {
                const n = i + 1;
                return (
                  // De volgorde van de kolommen is hun plaats; een kolom heeft geen vaste id
                  <tr key={i}>
                    <td>
                      <input aria-label={`${t("webscraper.sitemap.columnHeader")} ${n}`} value={c.header} onChange={(e) => change(i, { header: e.target.value })} />
                    </td>
                    <td>
                      <input aria-label={`${t("webscraper.sitemap.columnName")} ${n}`} maxLength={60} value={c.name} onChange={(e) => change(i, { name: e.target.value })} />
                    </td>
                    <td className="scraper-check">
                      <input type="checkbox" aria-label={`${t("webscraper.sitemap.columnExtract")} ${n}`} checked={c.extract !== false} onChange={(e) => change(i, { extract: e.target.checked })} />
                    </td>
                    <td>
                      <button
                        type="button"
                        className="link"
                        aria-label={t("webscraper.sitemap.columnRemove", { name: c.name || String(n) })}
                        onClick={() => onChange({ columns: columns.filter((_, j) => j !== i) })}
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
      )}
      <p>
        <Button variant="ghost" onClick={() => onChange({ columns: [...columns, { header: "", name: "", extract: true }] })}>
          {t("webscraper.sitemap.columnAdd")}
        </Button>
      </p>
    </fieldset>
  );
}
