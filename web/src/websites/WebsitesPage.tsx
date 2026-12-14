// /websites (plugin websites, docs/websites.md): websites volgen, de changedetection.io-vervanger.
// - /websites: de lijst, met een label-filter en een formulier om toe te voegen;
// - /websites/edit/:id: één website, met de verschillen tussen twee versies en de geschiedenis
//   (deze adresvorm gebruikt ook de Chrome-extensie van changedetection.io na het toevoegen);
// - /websites/settings (#api): de API-sleutel in <code id="api-key">, zodat die extensie zich met
//   "Sync API Access" aan het platform koppelt.
// Een eigen chunk, alleen als de plugin aan staat.

import { type FormEvent, type JSX, useCallback, useEffect, useMemo, useState } from "react";
import { api } from "../api";
import { useReloadOn } from "../events";
import { errorText, fmt, t } from "../i18n";
import { Link } from "../links";
import { navigate, type RouteProps } from "../router";
import { Button } from "../ui/Button";
import { confirm } from "../ui/dialogs";
import { EmptyState } from "../ui/EmptyState";
import { Field } from "../ui/Field";
import { PageTitle } from "../ui/PageTitle";
import { Spinner } from "../ui/Spinner";
import { toast } from "../ui/toast";
import "./websites.css";
import { type DiffLine, errorKey, INTERVALS, intervalLabel, safeUrl, hostOf } from "./util";
import { ToolsTabs } from "../tools/ToolsTabs";

const API = "/api/v1/websites";
const STORE = "https://chromewebstore.google.com/detail/changedetectionio-website/kefcfmgmlhmankjmnbijimhofdjekbop";

export interface Watch {
  id: string;
  url: string;
  title: string;
  tag: string;
  interval_min: number;
  filter: string;
  ignore: string;
  notify: boolean;
  paused: boolean;
  created_at: string;
  last_checked_at: string | null;
  last_changed_at: string | null;
  last_error: string | null;
  unseen: boolean;
  changes: number;
}
interface Snap {
  id: string;
  at: string;
  size: number;
}
interface Diff {
  from: { id: string; at: string } | null;
  to: { id: string; at: string } | null;
  added: number;
  removed: number;
  lines: DiffLine[];
}

export default function WebsitesPage({ params }: RouteProps): JSX.Element {
  const settings = window.location.pathname.replace(/\/+$/, "") === "/websites/settings";
  const [items, setItems] = useState<Watch[] | null>(null);
  const [tags, setTags] = useState<string[]>([]);
  const [tag, setTag] = useState("");
  const [form, setForm] = useState<"new" | Watch | null>(null);

  const load = useCallback(() => {
    api.request<{ items: Watch[]; tags: string[] }>("GET", API).then(
      (r) => {
        setItems(r.items);
        setTags(r.tags);
      },
      (e) => toast(errorText(e), { kind: "error" }),
    );
  }, []);
  useEffect(load, [load]);
  useReloadOn((e) => e.type === "websites", load, 300);

  const current = params.id ? (items?.find((w) => w.id === params.id) ?? null) : null;
  const shown = useMemo(() => (items ?? []).filter((w) => !tag || w.tag === tag), [items, tag]);

  if (settings) return <ExtensionPage />;

  return (
    <main className="websites-page">
      <PageTitle
        actions={
          <>
            <Button onClick={() => setForm("new")}>{t("websites.add")}</Button>{" "}
            <Button onClick={() => navigate("/websites/settings#api")}>{t("websites.extension")}</Button>
          </>
        }
      >
        {t("websites.title")}
      </PageTitle>
      <ToolsTabs current="websites" />
      {form && (
        <WatchForm
          watch={form === "new" ? null : form}
          tags={tags}
          onDone={(saved) => {
            setForm(null);
            load();
            if (saved) navigate(`/websites/edit/${saved.id}`);
          }}
        />
      )}
      {items === null && <Spinner />}
      {items?.length === 0 && !form && (
        <EmptyState icon="list" title={t("websites.title")} action={<Button onClick={() => setForm("new")}>{t("websites.add")}</Button>}>
          {t("websites.empty")}
        </EmptyState>
      )}
      {items && items.length > 0 && (
        <div className="websites-box">
          <nav className="websites-side" aria-label={t("websites.title")}>
            {tags.length > 0 && (
              <Field label={t("websites.tag")}>
                {(p) => (
                  <select {...p} value={tag} onChange={(e) => setTag(e.target.value)}>
                    <option value="">{t("websites.allTags")}</option>
                    {tags.map((x) => (
                      <option key={x} value={x}>
                        {x}
                      </option>
                    ))}
                  </select>
                )}
              </Field>
            )}
            <ul>
              {shown.map((w) => (
                <li key={w.id}>
                  <Link to={`/websites/edit/${w.id}`} className={w.id === params.id ? "current" : undefined}>
                    <span className="websites-name">
                      {w.unseen && <span className="websites-dot" title={t("websites.unseen")} />}
                      {w.title || hostOf(w.url)}
                    </span>
                    <span className="muted websites-sub">
                      {w.paused
                        ? t("websites.paused")
                        : w.last_error
                          ? t(errorKey(w.last_error))
                          : w.last_changed_at
                            ? t("websites.changedAt", { at: fmt.dateTime(w.last_changed_at) })
                            : hostOf(w.url)}
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          </nav>
          <section className="websites-main">
            {current ? (
              <Detail key={current.id} watch={current} onChanged={load} onEdit={() => setForm(current)} />
            ) : params.id && items ? (
              <p className="muted">{t("websites.notFound")}</p>
            ) : (
              <p className="muted">{t("websites.pick")}</p>
            )}
          </section>
        </div>
      )}
    </main>
  );
}

function Detail({ watch, onChanged, onEdit }: { watch: Watch; onChanged: () => void; onEdit: () => void }): JSX.Element {
  const [snaps, setSnaps] = useState<Snap[] | null>(null);
  const [from, setFrom] = useState<string>("");
  const [to, setTo] = useState<string>("");
  const [diff, setDiff] = useState<Diff | null>(null);
  const [full, setFull] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const base = `${API}/${watch.id}`;

  const loadSnaps = useCallback(() => {
    api.request<{ items: Snap[] }>("GET", `${base}/snapshots`).then(
      (r) => setSnaps(r.items),
      (e) => toast(errorText(e), { kind: "error" }),
    );
  }, [base]);
  useEffect(loadSnaps, [loadSnaps, watch.last_changed_at, watch.last_checked_at]);

  useEffect(() => {
    const q = new URLSearchParams();
    if (from) q.set("from", from);
    if (to) q.set("to", to);
    api.request<Diff>("GET", `${base}/diff?${q}`).then(setDiff, (e) => toast(errorText(e), { kind: "error" }));
  }, [base, from, to, snaps]);

  useEffect(() => {
    if (watch.unseen) void api.request("POST", `${base}/seen`).then(onChanged, () => undefined);
  }, [watch.unseen, base, onChanged]);

  async function act(work: () => Promise<unknown>) {
    setBusy(true);
    try {
      await work();
      onChanged();
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    } finally {
      setBusy(false);
    }
  }

  async function showFull(id: string) {
    try {
      const r = await api.request<{ text: string }>("GET", `${base}/snapshots/${id}`);
      setFull(r.text);
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  const link = safeUrl(watch.url);
  return (
    <div className="stack">
      <div>
        <h2 className="websites-title">{watch.title || hostOf(watch.url)}</h2>
        <p className="muted websites-url">
          {link ? (
            <a href={link} target="_blank" rel="noopener noreferrer">
              {watch.url}
            </a>
          ) : (
            watch.url
          )}
        </p>
        <p className="muted">
          {intervalLabel(watch.interval_min)}
          {watch.tag ? ` · ${watch.tag}` : ""}
          {watch.filter ? ` · ${t("websites.filterShort", { filter: watch.filter })}` : ""}
          {watch.last_checked_at ? ` · ${t("websites.checkedAt", { at: fmt.dateTime(watch.last_checked_at) })}` : ""}
        </p>
        {watch.last_error && (
          <p className="field-error" role="alert">
            {t(errorKey(watch.last_error))}
          </p>
        )}
      </div>
      <p className="websites-actions">
        <Button disabled={busy} onClick={() => void act(() => api.request("POST", `${base}/check`))}>
          {t("websites.checkNow")}
        </Button>{" "}
        <Button onClick={onEdit}>{t("websites.edit")}</Button>{" "}
        <Button disabled={busy} onClick={() => void act(() => api.request("PATCH", base, { paused: !watch.paused }))}>
          {watch.paused ? t("websites.resume") : t("websites.pause")}
        </Button>{" "}
        <Button
          disabled={busy}
          onClick={() =>
            void act(async () => {
              if (!(await confirm({ title: t("websites.remove"), message: t("websites.removeText"), confirm: t("websites.remove"), danger: true })))
                return;
              await api.request("DELETE", base);
              navigate("/websites");
            })
          }
        >
          {t("websites.remove")}
        </Button>
      </p>

      {snaps && snaps.length > 1 && (
        <div className="websites-pick">
          <Field label={t("websites.from")}>
            {(p) => (
              <select {...p} value={from} onChange={(e) => setFrom(e.target.value)}>
                <option value="">{t("websites.previous")}</option>
                {snaps.map((s) => (
                  <option key={s.id} value={s.id}>
                    {fmt.dateTime(s.at)}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <Field label={t("websites.to")}>
            {(p) => (
              <select {...p} value={to} onChange={(e) => setTo(e.target.value)}>
                <option value="">{t("websites.latest")}</option>
                {snaps.map((s) => (
                  <option key={s.id} value={s.id}>
                    {fmt.dateTime(s.at)}
                  </option>
                ))}
              </select>
            )}
          </Field>
        </div>
      )}

      {snaps === null || diff === null ? (
        <Spinner />
      ) : snaps.length === 0 ? (
        <p className="muted">{t("websites.noSnapshot")}</p>
      ) : !diff.from ? (
        <p className="muted">{t("websites.noChange")}</p>
      ) : (
        <section aria-label={t("websites.changes")}>
          <h3>
            {t("websites.diffTitle", { from: fmt.dateTime(diff.from.at), to: diff.to ? fmt.dateTime(diff.to.at) : "" })}{" "}
            <span className="websites-count add">+{diff.added}</span> <span className="websites-count del">−{diff.removed}</span>
          </h3>
          {diff.lines.length === 0 ? (
            <p className="muted">{t("websites.same")}</p>
          ) : (
            <ol className="websites-diff">
              {diff.lines.map((l, i) => (
                // De regels veranderen niet binnen één verschil: de index is een vaste sleutel
                <li key={i} className={`d-${l.t}`}>
                  {l.t === "skip" ? t("websites.skipped", { n: l.text }) : l.text || " "}
                </li>
              ))}
            </ol>
          )}
        </section>
      )}

      {snaps && snaps.length > 0 && (
        <details className="websites-history">
          <summary>{t("websites.history", { n: snaps.length })}</summary>
          <ul>
            {snaps.map((s) => (
              <li key={s.id}>
                {fmt.dateTime(s.at)} <span className="muted">({fmt.bytes(s.size)})</span>{" "}
                <button type="button" className="link" onClick={() => void showFull(s.id)}>
                  {t("websites.showText")}
                </button>
              </li>
            ))}
          </ul>
          {full !== null && <pre className="websites-text">{full}</pre>}
        </details>
      )}
    </div>
  );
}

function WatchForm({ watch, tags, onDone }: { watch: Watch | null; tags: string[]; onDone: (saved: Watch | null) => void }): JSX.Element {
  const [v, setV] = useState({
    url: watch?.url ?? "",
    title: watch?.title ?? "",
    tag: watch?.tag ?? "",
    interval_min: watch?.interval_min ?? 60,
    filter: watch?.filter ?? "",
    ignore: watch?.ignore ?? "",
    notify: watch?.notify ?? true,
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [preview, setPreview] = useState<{ title: string; text: string; error: string | null } | null>(null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const saved = watch ? await api.request<Watch>("PATCH", `${API}/${watch.id}`, v) : await api.request<Watch>("POST", API, v);
      onDone(saved);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  async function test() {
    setBusy(true);
    setError(null);
    try {
      setPreview(await api.request("POST", `${API}/test`, { url: v.url, filter: v.filter, ignore: v.ignore }));
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  const intervals = INTERVALS.includes(v.interval_min) ? INTERVALS : [...INTERVALS, v.interval_min].sort((a, b) => a - b);
  return (
    <form className="stack websites-form" onSubmit={submit}>
      <h2>{watch ? t("websites.edit") : t("websites.add")}</h2>
      <Field label={t("websites.url")}>
        {(p) => <input {...p} type="url" required value={v.url} onChange={(e) => setV({ ...v, url: e.target.value })} placeholder={t("websites.urlHint")} />}
      </Field>
      <Field label={t("websites.name")} hint={t("websites.nameHint")}>
        {(p) => <input {...p} value={v.title} onChange={(e) => setV({ ...v, title: e.target.value })} />}
      </Field>
      <Field label={t("websites.tag")}>
        {(p) => (
          <>
            <input {...p} list="websites-tags" value={v.tag} onChange={(e) => setV({ ...v, tag: e.target.value })} />
            <datalist id="websites-tags">
              {tags.map((x) => (
                <option key={x} value={x} />
              ))}
            </datalist>
          </>
        )}
      </Field>
      <Field label={t("websites.interval")}>
        {(p) => (
          <select {...p} value={v.interval_min} onChange={(e) => setV({ ...v, interval_min: Number(e.target.value) })}>
            {intervals.map((m) => (
              <option key={m} value={m}>
                {intervalLabel(m)}
              </option>
            ))}
          </select>
        )}
      </Field>
      <Field label={t("websites.filter")} hint={t("websites.filterHint")}>
        {(p) => <input {...p} value={v.filter} onChange={(e) => setV({ ...v, filter: e.target.value })} placeholder={t("websites.filterExample")} />}
      </Field>
      <Field label={t("websites.ignore")} hint={t("websites.ignoreHint")}>
        {(p) => <textarea {...p} rows={2} value={v.ignore} onChange={(e) => setV({ ...v, ignore: e.target.value })} />}
      </Field>
      <label className="websites-check">
        <input type="checkbox" checked={v.notify} onChange={(e) => setV({ ...v, notify: e.target.checked })} /> {t("websites.notify")}
      </label>
      {error && (
        <p className="field-error" role="alert">
          {error}
        </p>
      )}
      <p>
        <Button type="submit" disabled={busy}>
          {t("websites.save")}
        </Button>{" "}
        <Button disabled={busy || !v.url} onClick={() => void test()}>
          {t("websites.preview")}
        </Button>{" "}
        <Button onClick={() => onDone(null)}>{t("websites.cancel")}</Button>
      </p>
      {preview && (
        <div>
          {preview.error && <p className="field-error">{t(errorKey(preview.error))}</p>}
          {preview.title && <p className="muted">{preview.title}</p>}
          <pre className="websites-text">{preview.text || t("websites.previewEmpty")}</pre>
        </div>
      )}
    </form>
  );
}

/** /websites/settings#api: de sleutel voor de Chrome-extensie van changedetection.io. */
function ExtensionPage(): JSX.Element {
  const [key, setKey] = useState<string | null>(null);
  useEffect(() => {
    api.request<{ key: string }>("GET", `${API}/key`).then(
      (r) => setKey(r.key),
      (e) => toast(errorText(e), { kind: "error" }),
    );
  }, []);

  async function renew() {
    if (!(await confirm({ title: t("websites.renew"), message: t("websites.renewText"), confirm: t("websites.renew"), danger: true }))) return;
    try {
      setKey((await api.request<{ key: string }>("POST", `${API}/key`)).key);
    } catch (e) {
      toast(errorText(e), { kind: "error" });
    }
  }

  return (
    <main className="websites-page">
      <PageTitle
        actions={
          <Button onClick={() => navigate("/websites")}>{t("websites.back")}</Button>
        }
      >
        {t("websites.extension")}
      </PageTitle>
      <div className="stack websites-form">
        <p>{t("websites.extIntro")}</p>
        <ol>
          <li>
            {t("websites.extStep1")}{" "}
            <a href={STORE} target="_blank" rel="noopener noreferrer">
              {t("websites.extStore")}
            </a>
          </li>
          <li>{t("websites.extStep2")}</li>
          <li>{t("websites.extStep3")}</li>
        </ol>
        <p>
          {t("websites.apiKey")}{" "}
          {key === null ? (
            <Spinner />
          ) : (
            <code id="api-key" className="websites-key">
              {key}
            </code>
          )}
        </p>
        <p>
          <Button onClick={() => void renew()}>{t("websites.renew")}</Button>
        </p>
        <p className="muted">{t("websites.extNote")}</p>
      </div>
    </main>
  );
}
