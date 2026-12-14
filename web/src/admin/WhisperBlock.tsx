// Automatische ondertitels (Whisper) op /beheer → Media: aan of uit, automatisch, het venster
// (standaard :20 tot :35, want de RTX 3060 Ti is daarbuiten van het AI-verslag en de security-
// analyse), model, taal en wat (uitschrijven of naar het Engels), de grens voor het
// videogeheugen, het token voor de ondertitelaar (één keer te zien) en de rij. Zelfde opbouw als
// UpscaleBlock. De API staat in api/app/routers/arr_whisper.py; het ontwerp in docs/whisper.md.
import { type JSX, useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { errorText, fmt, t } from "../i18n";
import { Button } from "../ui/Button";
import { Field } from "../ui/Field";
import { toast } from "../ui/toast";

const BASE = "/api/v1/arr/whisper";
const ADMIN = "/api/v1/admin/arr/whisper";
const MODELS = [
  "large-v3-turbo",
  "large-v3",
  "medium",
  "small",
  "base",
] as const;
const LANGUAGES = ["auto", "nl", "en", "fr", "de", "es", "it"] as const;
const TARGETS = ["nl", "en", "fr", "de", ""] as const;

interface View {
  enabled: boolean;
  auto: boolean;
  model: string;
  language: string;
  task: "transcribe" | "translate";
  /** De doeltaal ("" = geen): wat Whisper in een andere taal hoort, wordt daarnaar vertaald */
  target: string;
  translate_first: boolean;
  start: number;
  end: number;
  vram_mb: number;
  token_set: boolean;
  window_open: boolean;
  worker_seen_at: string | null;
  worker_note?: string | null;
  bad_token_at?: string | null;
}

interface Job {
  id: string;
  name: string;
  state: "queued" | "running" | "done" | "failed" | "cancelled";
  chunks_done: number;
  chunks_total: number | null;
  detected: string | null;
  auto: boolean;
  reason: string | null;
}

export default function WhisperBlock(): JSX.Element {
  const [view, setView] = useState<View | null>(null);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [token, setToken] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const reload = useCallback(async () => {
    const [v, j] = await Promise.all([
      api.request<View>("GET", ADMIN),
      api.request<Job[]>("GET", BASE),
    ]);
    setView(v);
    setJobs(j);
  }, []);

  useEffect(() => {
    reload().catch((e) => setError(errorText(e)));
  }, [reload]);

  async function run(key: string, fn: () => Promise<string | null>) {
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

  const minute = (key: "start" | "end") => (
    <Field label={t(`admin.media.whisper.${key}`)}>
      {(c) => (
        <input
          {...c}
          type="number"
          min={0}
          max={59}
          name={`whisper-${key}`}
          value={view?.[key] ?? 0}
          onChange={(e) =>
            view && setView({ ...view, [key]: Number(e.target.value) })
          }
        />
      )}
    </Field>
  );

  function progress(j: Job): string {
    if (j.state === "running" && j.chunks_total) {
      return t("admin.media.whisper.running", {
        pct: Math.floor((j.chunks_done / j.chunks_total) * 100),
      });
    }
    return t(`admin.media.whisper.state.${j.state}`);
  }

  return (
    <section aria-labelledby="admin-media-whisper">
      <div className="admin-head">
        <h3 id="admin-media-whisper">{t("admin.media.whisper.title")}</h3>
      </div>
      <p className="muted">{t("admin.media.whisper.intro")}</p>
      {view && (
        <div className="stack" data-arr="whisper">
          <label>
            <input
              type="checkbox"
              checked={view.enabled}
              onChange={(e) => setView({ ...view, enabled: e.target.checked })}
            />{" "}
            {t("admin.media.whisper.enabled")}
          </label>
          <label>
            <input
              type="checkbox"
              checked={view.auto}
              onChange={(e) => setView({ ...view, auto: e.target.checked })}
            />{" "}
            {t("admin.media.whisper.auto")}
          </label>
          <Field
            label={t("admin.media.whisper.target")}
            hint={t("admin.media.whisper.targetHelp")}
          >
            {(c) => (
              <select
                {...c}
                name="whisper-target"
                value={view.target}
                onChange={(e) => setView({ ...view, target: e.target.value })}
              >
                {TARGETS.map((l) => (
                  <option key={l} value={l}>
                    {l === "" ? t("admin.media.whisper.noTarget") : l}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <label>
            <input
              type="checkbox"
              checked={view.translate_first}
              disabled={!view.target}
              onChange={(e) =>
                setView({ ...view, translate_first: e.target.checked })
              }
            />{" "}
            {t("admin.media.whisper.translateFirst")}
          </label>
          <Field label={t("admin.media.whisper.model")}>
            {(c) => (
              <select
                {...c}
                name="whisper-model"
                value={view.model}
                onChange={(e) => setView({ ...view, model: e.target.value })}
              >
                {MODELS.map((m) => (
                  <option key={m} value={m}>
                    {m}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <Field label={t("admin.media.whisper.language")}>
            {(c) => (
              <select
                {...c}
                name="whisper-language"
                value={view.language}
                onChange={(e) => setView({ ...view, language: e.target.value })}
              >
                {LANGUAGES.map((l) => (
                  <option key={l} value={l}>
                    {l === "auto" ? t("admin.media.whisper.languageAuto") : l}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <Field label={t("admin.media.whisper.task")}>
            {(c) => (
              <select
                {...c}
                name="whisper-task"
                value={view.task}
                onChange={(e) =>
                  setView({ ...view, task: e.target.value as View["task"] })
                }
              >
                <option value="transcribe">
                  {t("admin.media.whisper.transcribe")}
                </option>
                <option value="translate">
                  {t("admin.media.whisper.translate")}
                </option>
              </select>
            )}
          </Field>
          {minute("start")}
          {minute("end")}
          <Field label={t("admin.media.whisper.vram")}>
            {(c) => (
              <input
                {...c}
                type="number"
                min={1024}
                max={8192}
                step={256}
                name="whisper-vram"
                value={view.vram_mb}
                onChange={(e) =>
                  setView({ ...view, vram_mb: Number(e.target.value) })
                }
              />
            )}
          </Field>
          <p className="muted">
            {view.window_open
              ? t("admin.media.whisper.open")
              : t("admin.media.whisper.closed")}
            {" · "}
            {view.worker_seen_at
              ? t("admin.media.whisper.seen", {
                  when: fmt.dateTime(view.worker_seen_at),
                })
              : t("admin.media.whisper.neverSeen")}
          {view.worker_note
              ? " " + t("admin.media.whisper.note", { note: view.worker_note })
              : ""}
            {view.bad_token_at
              ? " " + t("admin.media.whisper.badToken", { when: fmt.dateTime(view.bad_token_at) })
              : ""}
          </p>
          <div className="toolbar">
            <Button
              variant="primary"
              busy={busy === "save"}
              onClick={() =>
                void run("save", async () => {
                  setView(
                    await api.request<View>("PUT", ADMIN, {
                      enabled: view.enabled,
                      auto: view.auto,
                      model: view.model,
                      language: view.language,
                      task: view.task,
                      target: view.target,
                      translate_first: view.translate_first,
                      start: view.start,
                      end: view.end,
                      vram_mb: view.vram_mb,
                    }),
                  );
                  return t("admin.media.requests.saved");
                })
              }
            >
              {t("admin.media.arr.save")}
            </Button>
            <Button
              busy={busy === "token"}
              onClick={() =>
                void run("token", async () => {
                  setToken(
                    (
                      await api.request<{ token: string }>(
                        "POST",
                        `${ADMIN}/token`,
                      )
                    ).token,
                  );
                  await reload();
                  return null;
                })
              }
            >
              {view.token_set
                ? t("admin.media.whisper.newToken")
                : t("admin.media.whisper.makeToken")}
            </Button>
          </div>
          {token && (
            <p data-arr="whisper-token">
              {t("admin.media.whisper.tokenOnce")} <code>{token}</code>
            </p>
          )}
        </div>
      )}
      <h4>{t("admin.media.whisper.queue", { n: jobs.length })}</h4>
      {jobs.length > 0 && (
        <ul className="stack" data-arr="whisper-queue">
          {jobs.map((j) => (
            <li key={j.id} data-state={j.state}>
              <strong>{j.name}</strong> · {progress(j)}
              {j.detected ? ` · ${j.detected}` : ""}
              {j.auto ? ` · ${t("admin.media.whisper.autoTag")}` : ""}
              {j.state === "failed" && j.reason ? ` · ${j.reason}` : ""}{" "}
              <Button
                busy={busy === `cancel-${j.id}`}
                onClick={() =>
                  void run(`cancel-${j.id}`, async () => {
                    await api.request<void>(
                      "DELETE",
                      `${BASE}/${encodeURIComponent(j.id)}`,
                    );
                    await reload();
                    return null;
                  })
                }
              >
                {j.state === "queued" || j.state === "running"
                  ? t("admin.media.whisper.cancel")
                  : t("admin.media.whisper.remove")}
              </Button>
            </li>
          ))}
        </ul>
      )}
      {error && <p role="alert">{error}</p>}
    </section>
  );
}
