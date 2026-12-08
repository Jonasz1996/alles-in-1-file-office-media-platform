// /beheer/plugins (docs/plugins.md): installeren, aan- en uitzetten en verwijderen. De API staat
// in api/app/routers/plugins.py. Een eigen chunk; de teksten staan in het gebied admin.
import { type ChangeEvent, type JSX, lazy, Suspense, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { errorText, fmt, locale, t } from "../i18n";
import type { MessageKey } from "../i18n";
import { setPlugins } from "../plugins";
import { useLocation } from "../router";
import { Button } from "../ui/Button";
import { confirm } from "../ui/dialogs";
import { toast } from "../ui/toast";
import { usePolling } from "./usePolling";

const URL = "/api/v1/admin/plugins";

export type PluginCategory = "editor" | "integratie" | "functie";

export interface AdminPlugin {
  id: string;
  category: PluginCategory;
  name: string;
  description: string;
  name_en: string;
  description_en: string;
  builtin: boolean;
  installed: boolean;
  enabled: boolean;
  active: boolean;
  requires: string[];
  state: "ok" | "installing" | "error";
  error: string | null;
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
};

const CATEGORIES: readonly PluginCategory[] = ["editor", "integratie", "functie"];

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
  const polled = usePolling(
    () =>
      api.request<{ plugins: AdminPlugin[] }>("GET", URL).then((r) => {
        setFast(r.plugins.some((p) => p.state === "installing"));
        publish(r.plugins);
        return r.plugins;
      }),
    fast ? 1500 : 30_000,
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

  // Vanuit het zoekveld (Ga naar → Plugin …): naar de kaart van die plugin
  const where = useLocation();
  const shown = list.length > 0;
  useEffect(() => {
    if (!shown) return;
    const id = window.location.hash.slice(1);
    if (!id.startsWith("plugin-")) return;
    const card = document.getElementById(id);
    card?.scrollIntoView({ block: "center" });
    card?.classList.add("plugin-found");
    const off = window.setTimeout(() => card?.classList.remove("plugin-found"), 2500);
    return () => window.clearTimeout(off);
  }, [shown, where]);

  return (
    <section aria-labelledby="admin-plugins-title" className="plugins">
      <h2 id="admin-plugins-title">{t("admin.plugins.title")}</h2>
      <p className="muted">{t("admin.plugins.intro")}</p>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {polled.error != null && !polled.data && (
        <p role="alert" className="error">
          {errorText(polled.error)}
        </p>
      )}
      {polled.data && list.length === 0 && <p>{t("admin.plugins.empty")}</p>}
      {CATEGORIES.map((cat) => {
        const items = list.filter((p) => p.category === cat);
        if (items.length === 0) return null;
        return (
          <div key={cat}>
            <h3>{t(`admin.plugins.categories.${cat}`)}</h3>
            <ul className="admin-cards plugin-cards">
              {items.map((p) => (
                <PluginCard
                  key={p.id}
                  p={p}
                  all={list}
                  busy={busy === p.id}
                  onInstall={() =>
                    act(p, "POST", "/install", p.builtin ? "admin.plugins.done.installed" : "admin.plugins.done.installing")
                  }
                  onEnable={() => act(p, "POST", "/enable", "admin.plugins.done.enabled")}
                  onDisable={() => act(p, "POST", "/disable", "admin.plugins.done.disabled")}
                  onRemove={() => remove(p)}
                  onUpload={(f) => upload(p, f)}
                  onOptions={(v) => saveOptions(p, v)}
                />
              ))}
            </ul>
          </div>
        );
      })}
    </section>
  );
}

interface CardProps {
  p: AdminPlugin;
  all: readonly AdminPlugin[];
  busy: boolean;
  onInstall(): void;
  onEnable(): void;
  onDisable(): void;
  onRemove(): void;
  onUpload(file: File): void;
  onOptions(values: OptionValues): void;
}

function PluginCard({ p, all, busy, onInstall, onEnable, onDisable, onRemove, onUpload, onOptions }: CardProps): JSX.Element {
  const file = useRef<HTMLInputElement>(null);
  const installing = p.state === "installing";
  const outdated = p.installed && !p.builtin && p.available_version && p.version !== p.available_version;
  const meta: string[] = [p.builtin ? t("admin.plugins.builtin") : t("admin.plugins.download", { size: fmt.bytes(p.size ?? 0) })];
  if (p.installed && p.version) meta.push(t("admin.plugins.version", { version: p.version }));
  const perms = p.permissions.map((perm) => t(`admin.plugins.perm.${perm}` as MessageKey));
  return (
    <li className="admin-card plugin-card" data-plugin={p.id} id={`plugin-${p.id}`}>
      <h3>
        {pluginName(p)} <span className={`plugin-state ${p.active ? "on" : "off"}`}>{stateText(p, all)}</span>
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
          {p.error}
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
                    placeholder={o.kind === "secret" && o.filled ? t("admin.plugins.secretFilled") : undefined}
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
