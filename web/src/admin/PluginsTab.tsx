// /beheer/plugins (docs/plugins.md): installeren, aan- en uitzetten en verwijderen. De API staat
// in api/app/routers/plugins.py. Een eigen chunk; de teksten staan in het gebied admin.
import { type ChangeEvent, type JSX, lazy, Suspense, useEffect, useId, useRef, useState, useSyncExternalStore } from "react";
import { api } from "../api";
import { errorText, fmt, locale, t } from "../i18n";
import type { MessageKey } from "../i18n";
import { setPlugins } from "../plugins";
import { navigate } from "../router";
import { Button } from "../ui/Button";
import { confirm } from "../ui/dialogs";
import { toast } from "../ui/toast";
import {
  applyFilter,
  byMenu,
  MENUS,
  NO_FILTER,
  type PluginFilter,
  type PluginMenu,
  pluginFromHash,
  type SortBy,
  type StateFilter,
} from "./pluginFilter";
import { PollTimeout, usePolling } from "./usePolling";

const URL = "/api/v1/admin/plugins";
/** Zo lang mag de lijst duren; daarna afgebroken, met een melding en Opnieuw proberen. */
const TIMEOUT_MS = 20_000;

export type PluginCategory = "editor" | "integratie" | "functie";

export interface AdminPlugin {
  id: string;
  category: PluginCategory;
  /** De categorie van het hoofdmenu (of systeem); een oude server stuurt hem niet */
  menu?: PluginMenu;
  subgroup?: string;
  name: string;
  description: string;
  name_en: string;
  description_en: string;
  builtin: boolean;
  /** Nog niet stabiel: label 'Experimental' (een oude server stuurt het niet) */
  experimental?: boolean;
  installed: boolean;
  enabled: boolean;
  active: boolean;
  requires: string[];
  state: "ok" | "installing" | "error";
  error: string | null;
  /** Dezelfde fout in het Engels (leeg bij een oudere fout) */
  error_en?: string | null;
  version: string | null;
  available_version: string | null;
  size: number | null;
  installed_at: string | null;
  progress: [number, number] | null;
  permissions: string[];
  failure: string | null;
  options: PluginOption[];
}

export interface PluginOption {
  key: string;
  label: string;
  label_en: string;
  kind: "text" | "url" | "number" | "bool" | "secret";
  help: string;
  help_en: string;
  value: string | number | boolean | null;
  filled: boolean;
  /** Wat geldt als het veld leeg blijft (bv. het adres van Synchroniseren met het VIP) */
  auto?: string | null;
}

type OptionValues = Record<string, string | number | boolean>;

/** Wat er naar PUT …/options gaat: alleen wat anders is dan nu (een leeg geheim niet). */
export function changedOptions(options: readonly PluginOption[], values: OptionValues): OptionValues {
  const out: OptionValues = {};
  for (const o of options) {
    if (!(o.key in values)) continue;
    const v = values[o.key];
    if (o.kind === "secret" ? v === "" : v === o.value) continue;
    out[o.key] = o.kind === "number" ? Number(v) : v;
  }
  return out;
}

/** Een eigen beheerblok in de kaart van een plugin (lazy: laadt pas bij openklappen). */
const PANELS: Record<string, ReturnType<typeof lazy>> = {
  nas: lazy(() => import("./NasAccess")),
  "ntfy-media": lazy(() => import("./NtfyMediaPanel")),
  navigatie: lazy(() => import("../navigatie/RegiosPanel")),
};

/** De hash van het adres (#plugin-<id> uit Ga naar → Plugin …). De router kijkt alleen naar pad
 * en query: zonder dit deed een tweede zoekresultaat op deze pagina niets (testronde 8/12). */
function subscribeHash(cb: () => void): () => void {
  window.addEventListener("popstate", cb);
  window.addEventListener("hashchange", cb);
  return () => {
    window.removeEventListener("popstate", cb);
    window.removeEventListener("hashchange", cb);
  };
}

function useHash(): string {
  return useSyncExternalStore(
    subscribeHash,
    () => window.location.hash,
    () => "",
  );
}

export function pluginName(p: Pick<AdminPlugin, "name" | "name_en">): string {
  return locale() === "en" ? p.name_en : p.name;
}

/** Wat er als stand naast de naam staat. */
export function stateText(p: AdminPlugin, all: readonly AdminPlugin[]): string {
  if (p.state === "installing") return t("admin.plugins.state.installing");
  if (p.state === "error" && !p.installed) return t("admin.plugins.state.error");
  if (!p.installed) return t("admin.plugins.state.notInstalled");
  if (!p.enabled) return t("admin.plugins.state.off");
  if (!p.active) {
    const names = p.requires
      .map((id) => all.find((o) => o.id === id))
      .filter((o): o is AdminPlugin => !!o && !o.active)
      .map(pluginName);
    return t("admin.plugins.state.waiting", { names: names.join(", ") });
  }
  return t("admin.plugins.state.active");
}

/** Na een wijziging: de lijst in de rest van de app bijwerken (menu's, Tools, rechtsklik). */
function publish(list: readonly AdminPlugin[]): void {
  setPlugins(list.filter((p) => p.active).map((p) => p.id));
}

export default function PluginsTab(): JSX.Element {
  // Snel opnieuw zolang er iets installeert, anders af en toe
  const [fast, setFast] = useState(false);
  // Hooguit één aanvraag tegelijk, na 20 s afgebroken (usePolling; 8/12: hangende aanvragen
  // stapelden zich op tot de hele app bleef laden)
  const polled = usePolling(
    (signal) =>
      api.request<{ plugins: AdminPlugin[] }>("GET", URL, undefined, { signal }).then((r) => {
        setFast(r.plugins.some((p) => p.state === "installing"));
        publish(r.plugins);
        return r.plugins;
      }),
    fast ? 1500 : 30_000,
    { timeoutMs: TIMEOUT_MS },
  );
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const list = polled.data ?? [];

  async function act(p: AdminPlugin, method: string, path: string, done: MessageKey) {
    setBusy(p.id);
    try {
      await api.request<AdminPlugin>(method, `${URL}/${p.id}${path}`);
      toast(t(done, { name: pluginName(p) }), { kind: "ok" });
      setError(null);
      await polled.reload();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  }

  async function saveOptions(p: AdminPlugin, values: OptionValues) {
    setBusy(p.id);
    try {
      await api.request<AdminPlugin>("PUT", `${URL}/${p.id}/options`, { values });
      toast(t("admin.plugins.done.saved", { name: pluginName(p) }), { kind: "ok" });
      setError(null);
      await polled.reload();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  }

  async function remove(p: AdminPlugin) {
    const yes = await confirm({
      title: t("admin.plugins.confirmRemove.title", { name: pluginName(p) }),
      message: p.builtin
        ? t("admin.plugins.confirmRemove.builtin")
        : t("admin.plugins.confirmRemove.download", { size: fmt.bytes(p.size ?? 0) }),
      confirm: t("admin.plugins.remove"),
      danger: !p.builtin,
    });
    if (yes) await act(p, "DELETE", "", "admin.plugins.done.removed");
  }

  async function upload(p: AdminPlugin, file: File) {
    setBusy(p.id);
    try {
      await api.rawRequest(`${URL}/${p.id}/upload`, {
        method: "POST",
        body: file,
        headers: { "Content-Type": "application/zip" },
      });
      toast(t("admin.plugins.done.installing", { name: pluginName(p) }));
      setError(null);
      await polled.reload();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  }

  // Vanuit het zoekveld (Ga naar → Plugin …, testronde 8/12): alleen die plugin, gemarkeerd,
  // bovenaan, tot je "Alle plugins tonen" kiest. Vroeger: de hele lijst, een rand van 2,5 s
  const only = pluginFromHash(useHash());
  const found = only ? (list.find((p) => p.id === only) ?? null) : null;
  const [filter, setFilter] = useState<PluginFilter>(NO_FILTER);
  const set = (change: Partial<PluginFilter>) => {
    setFilter((f) => ({ ...f, ...change }));
    if (only) navigate("/beheer/plugins", { replace: true });
  };
  const shown = found ? [found] : applyFilter(list, filter, pluginName);
  const [back, setBack] = useState<string | null>(null);

  useEffect(() => {
    if (!found) return;
    const card = document.getElementById(`plugin-${found.id}`);
    card?.scrollIntoView({ block: "nearest" });
    card?.querySelector<HTMLElement>("h3")?.focus({ preventScroll: true });
  }, [found?.id]);

  // Na "Alle plugins tonen": naar dezelfde kaart in de hele lijst, nog even gemarkeerd
  useEffect(() => {
    if (!back || only) return;
    const card = document.getElementById(`plugin-${back}`);
    card?.scrollIntoView({ block: "center" });
    const off = window.setTimeout(() => setBack(null), 4000);
    return () => window.clearTimeout(off);
  }, [back, only]);

  const card = (p: AdminPlugin) => (
    <PluginCard
      key={p.id}
      p={p}
      all={list}
      busy={busy === p.id}
      found={p.id === only || p.id === back}
      onInstall={() => act(p, "POST", "/install", p.builtin ? "admin.plugins.done.installed" : "admin.plugins.done.installing")}
      onEnable={() => act(p, "POST", "/enable", "admin.plugins.done.enabled")}
      onDisable={() => act(p, "POST", "/disable", "admin.plugins.done.disabled")}
      onRemove={() => remove(p)}
      onUpload={(f) => upload(p, f)}
      onOptions={(v) => saveOptions(p, v)}
    />
  );

  return (
    <section aria-labelledby="admin-plugins-title" className="plugins">
      <h2 id="admin-plugins-title">{t("admin.plugins.title")}</h2>
      <p className="muted">{t("admin.plugins.intro")}</p>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {polled.data == null && polled.error == null && (
        <p className="muted" role="status">
          {t("common.loading")}
        </p>
      )}
      {polled.error != null && !polled.data && (
        <p role="alert" className="error">
          {polled.error instanceof PollTimeout ? t("admin.plugins.timeout") : errorText(polled.error)}{" "}
          <Button variant="link" onClick={() => void polled.reload()}>
            {t("admin.plugins.retry")}
          </Button>
        </p>
      )}
      {polled.data && list.length === 0 && <p>{t("admin.plugins.empty")}</p>}
      {list.length > 0 && <PluginToolbar filter={filter} onChange={set} count={shown.length} total={list.length} />}
      {found && (
        <p className="plugin-only" role="status">
          <span>{t("admin.plugins.filter.found", { name: pluginName(found) })}</span>{" "}
          <Button
            variant="link"
            onClick={() => {
              setBack(found.id);
              navigate("/beheer/plugins", { replace: true });
            }}
          >
            {t("admin.plugins.filter.showAll")}
          </Button>
        </p>
      )}
      {only && polled.data && !found && <p role="alert">{t("admin.plugins.filter.unknown", { id: only })}</p>}
      {list.length > 0 && shown.length === 0 && (
        <p>
          {t("admin.plugins.filter.none")}{" "}
          <Button variant="link" onClick={() => setFilter(NO_FILTER)}>
            {t("admin.plugins.filter.clear")}
          </Button>
        </p>
      )}
      {found || filter.sort !== "menu" ? (
        shown.length > 0 && <ul className="admin-cards plugin-cards">{shown.map(card)}</ul>
      ) : (
        byMenu(shown).map(([menu, items]) => (
          <div key={menu}>
            <h3>
              {t(`admin.plugins.menu.${menu}`)} <span className="muted">{items.length}</span>
            </h3>
            <ul className="admin-cards plugin-cards">{items.map(card)}</ul>
          </div>
        ))
      )}
    </section>
  );
}

/** Zoeken, Stand (Aan/Uit), Categorie en Sorteren boven de lijst (testronde 8/12). */
function PluginToolbar({
  filter,
  onChange,
  count,
  total,
}: {
  filter: PluginFilter;
  onChange(change: Partial<PluginFilter>): void;
  count: number;
  total: number;
}): JSX.Element {
  const id = useId();
  return (
    <div className="plugin-toolbar" role="search" aria-label={t("admin.plugins.filter.label")}>
      <input
        type="search"
        value={filter.q}
        placeholder={t("admin.plugins.filter.search")}
        aria-label={t("admin.plugins.filter.search")}
        maxLength={100}
        onChange={(e) => onChange({ q: e.target.value })}
      />
      <span className="plugin-filter">
        <label htmlFor={`${id}-state`}>{t("admin.plugins.filter.state")}</label>
        <select id={`${id}-state`} value={filter.state} onChange={(e) => onChange({ state: e.target.value as StateFilter })}>
          <option value="all">{t("admin.plugins.filter.all")}</option>
          <option value="on">{t("admin.plugins.state.active")}</option>
          <option value="off">{t("admin.plugins.state.off")}</option>
        </select>
      </span>
      <span className="plugin-filter">
        <label htmlFor={`${id}-menu`}>{t("admin.plugins.filter.menu")}</label>
        <select id={`${id}-menu`} value={filter.menu} onChange={(e) => onChange({ menu: e.target.value as PluginMenu | "all" })}>
          <option value="all">{t("admin.plugins.filter.all")}</option>
          {MENUS.map((m) => (
            <option key={m} value={m}>
              {t(`admin.plugins.menu.${m}`)}
            </option>
          ))}
        </select>
      </span>
      <span className="plugin-filter">
        <label htmlFor={`${id}-sort`}>{t("admin.plugins.filter.sort")}</label>
        <select id={`${id}-sort`} value={filter.sort} onChange={(e) => onChange({ sort: e.target.value as SortBy })}>
          <option value="menu">{t("admin.plugins.filter.byMenu")}</option>
          <option value="name">{t("admin.plugins.filter.byName")}</option>
          <option value="state">{t("admin.plugins.filter.byState")}</option>
        </select>
      </span>
      <span className="muted" aria-live="polite">
        {t("admin.plugins.filter.count", { n: count, total })}
      </span>
    </div>
  );
}

interface CardProps {
  p: AdminPlugin;
  all: readonly AdminPlugin[];
  busy: boolean;
  /** Gevonden via het zoekveld: gemarkeerd */
  found?: boolean;
  onInstall(): void;
  onEnable(): void;
  onDisable(): void;
  onRemove(): void;
  onUpload(file: File): void;
  onOptions(values: OptionValues): void;
}

function PluginCard({ p, all, busy, found, onInstall, onEnable, onDisable, onRemove, onUpload, onOptions }: CardProps): JSX.Element {
  const file = useRef<HTMLInputElement>(null);
  const installing = p.state === "installing";
  const outdated = p.installed && !p.builtin && p.available_version && p.version !== p.available_version;
  const meta: string[] = [p.builtin ? t("admin.plugins.builtin") : t("admin.plugins.download", { size: fmt.bytes(p.size ?? 0) })];
  if (p.installed && p.version) meta.push(t("admin.plugins.version", { version: p.version }));
  const perms = p.permissions.map((perm) => t(`admin.plugins.perm.${perm}` as MessageKey));
  return (
    <li className={`admin-card plugin-card${found ? " plugin-found" : ""}`} data-plugin={p.id} id={`plugin-${p.id}`}>
      <h3 tabIndex={-1}>
        {pluginName(p)} <span className={`plugin-state ${p.active ? "on" : "off"}`}>{stateText(p, all)}</span>
        {p.experimental && (
          <span className="plugin-experimental" title={t("admin.plugins.experimentalHint")}>
            {t("admin.plugins.experimental")}
          </span>
        )}
      </h3>
      <p>{locale() === "en" ? p.description_en : p.description}</p>
      <p className="muted">{meta.join(" · ")}</p>
      {perms.length > 0 && <p className="muted">{t("admin.plugins.permissions", { list: perms.join(", ") })}</p>}
      {installing && p.progress && (
        <p>
          <progress value={p.progress[0]} max={p.progress[1] || undefined} />{" "}
          {t("admin.plugins.progress", { done: fmt.bytes(p.progress[0]), total: fmt.bytes(p.progress[1]) })}
        </p>
      )}
      {p.state === "error" && p.error && (
        <p role="alert" className="error">
          {(locale() === "en" && p.error_en) || p.error}
        </p>
      )}
      {p.failure && (
        <p role="alert" className="error">
          {t("admin.plugins.failure", { text: p.failure })}
        </p>
      )}
      {p.installed && p.options.length > 0 && <PluginOptions p={p} busy={busy} onSave={onOptions} />}
      {p.active && PANELS[p.id] && <PluginPanel id={p.id} />}
      <p className="plugin-actions">
        {!p.installed && (
          <Button variant="primary" busy={busy || installing} onClick={onInstall}>
            {t("admin.plugins.install")}
          </Button>
        )}
        {outdated && (
          <Button busy={busy || installing} onClick={onInstall}>
            {t("admin.plugins.update", { version: p.available_version ?? "" })}
          </Button>
        )}
        {p.installed && !p.enabled && (
          <Button variant="primary" busy={busy} onClick={onEnable}>
            {t("admin.plugins.enable")}
          </Button>
        )}
        {p.installed && p.enabled && (
          <Button busy={busy} onClick={onDisable}>
            {t("admin.plugins.disable")}
          </Button>
        )}
        {(p.installed || p.state === "error") && !installing && (
          <Button variant="ghost" disabled={busy} onClick={onRemove}>
            {t("admin.plugins.remove")}
          </Button>
        )}
        {!p.builtin && !p.installed && !installing && (
          <>
            <Button variant="link" disabled={busy} onClick={() => file.current?.click()} title={t("admin.plugins.uploadHint")}>
              {t("admin.plugins.upload")}
            </Button>
            <input
              ref={file}
              type="file"
              accept=".zip,application/zip"
              hidden
              onChange={(e: ChangeEvent<HTMLInputElement>) => {
                const f = e.target.files?.[0];
                e.target.value = "";
                if (f) onUpload(f);
              }}
            />
          </>
        )}
      </p>
    </li>
  );
}

function PluginOptions({ p, busy, onSave }: { p: AdminPlugin; busy: boolean; onSave(values: OptionValues): void }): JSX.Element {
  const [values, setValues] = useState<OptionValues>({});
  const en = locale() === "en";
  const value = (o: PluginOption) => values[o.key] ?? (o.kind === "secret" ? "" : (o.value ?? ""));
  const set = (key: string, v: string | boolean) => setValues((old) => ({ ...old, [key]: v }));
  return (
    <details className="plugin-options">
      <summary>{t("admin.plugins.options")}</summary>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          onSave(changedOptions(p.options, values));
          setValues({});
        }}
      >
        {p.options.map((o) => {
          const id = `plugin-${p.id}-${o.key}`;
          const help = en ? o.help_en : o.help;
          return (
            <p key={o.key}>
              {o.kind === "bool" ? (
                <label htmlFor={id}>
                  <input id={id} type="checkbox" checked={value(o) === true} onChange={(e) => set(o.key, e.target.checked)} />{" "}
                  {en ? o.label_en : o.label}
                </label>
              ) : (
                <>
                  <label htmlFor={id}>{en ? o.label_en : o.label}</label>
                  <input
                    id={id}
                    type={o.kind === "secret" ? "password" : o.kind === "number" ? "number" : o.kind === "url" ? "url" : "text"}
                    value={String(value(o))}
                    placeholder={
                      o.kind === "secret" && o.filled
                        ? t("admin.plugins.secretFilled")
                        : o.auto
                          ? t("admin.plugins.autoValue", { value: o.auto })
                          : undefined
                    }
                    autoComplete="off"
                    onChange={(e) => set(o.key, e.target.value)}
                  />
                </>
              )}
              {help && <small className="muted"> {help}</small>}
            </p>
          );
        })}
        <Button type="submit" busy={busy}>
          {t("admin.plugins.saveOptions")}
        </Button>
      </form>
    </details>
  );
}

function PluginPanel({ id }: { id: string }): JSX.Element {
  const [open, setOpen] = useState(false);
  const Panel = PANELS[id];
  return (
    <details className="plugin-options" onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}>
      <summary>{t(`admin.plugins.panel.${id}` as MessageKey)}</summary>
      {open && Panel && (
        <Suspense fallback={<p>{t("common.loading")}</p>}>
          <Panel />
        </Suspense>
      )}
    </details>
  );
}
