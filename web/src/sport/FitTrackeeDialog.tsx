// Sport → "Uit FitTrackee": je workouts, uitrusting en foto's overnemen uit FitTrackee
// (app/sport/fittrackee.py). Het overnemen loopt op de server; dit venster vraagt om de 2 s de
// stand op, ook als je het sluit en later weer opent.

import { type FormEvent, type JSX, useEffect, useState } from "react";
import { errorText, t } from "../i18n";
import { Button } from "../ui/Button";
import { Dialog } from "../ui/Dialog";
import { Field } from "../ui/Field";
import { Spinner } from "../ui/Spinner";
import { type FtState, fittrackeeStart, fittrackeeState } from "./api";

const POLL_MS = 2000;

export function FitTrackeeDialog({
  onClose,
  onDone,
}: {
  onClose(): void;
  onDone(): void;
}): JSX.Element {
  const [url, setUrl] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [job, setJob] = useState<FtState | null>(null);
  const [form, setForm] = useState(false);

  const running = job?.state === "running";

  useEffect(() => {
    let stop = false;
    void fittrackeeState().then(
      (s) => {
        if (stop) return;
        setJob(s);
        setForm(s === null);
      },
      () => !stop && setForm(true),
    );
    return () => {
      stop = true;
    };
  }, []);

  useEffect(() => {
    if (!running) return;
    const timer = window.setInterval(() => {
      void fittrackeeState().then(
        (s) => {
          setJob(s);
          if (s && s.state !== "running") onDone();
        },
        () => undefined,
      );
    }, POLL_MS);
    return () => window.clearInterval(timer);
  }, [running, onDone]);

  async function go(e?: FormEvent): Promise<void> {
    e?.preventDefault();
    if (!url.trim() || !email.trim() || !password) {
      setError(t("sport.fittrackee.missing"));
      return;
    }
    setBusy(true);
    setError(null);
    try {
      setJob(await fittrackeeStart(url.trim(), email.trim(), password));
      setPassword("");
      setForm(false);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog
      title={t("sport.fittrackee.title")}
      onClose={onClose}
      actions={
        form ? (
          <>
            <Button onClick={onClose}>{t("common.cancel")}</Button>
            <Button variant="primary" busy={busy} onClick={() => void go()}>
              {t("sport.fittrackee.go")}
            </Button>
          </>
        ) : (
          <>
            {job && !running && (
              <Button onClick={() => setForm(true)}>
                {t("sport.fittrackee.again")}
              </Button>
            )}
            <Button variant="primary" onClick={onClose}>
              {t("common.close")}
            </Button>
          </>
        )
      }
    >
      {form ? (
        <form className="stack" onSubmit={(e) => void go(e)}>
          <p className="muted">{t("sport.fittrackee.intro")}</p>
          <Field label={t("sport.fittrackee.url")}>
            {(c) => (
              <input
                {...c}
                type="url"
                required
                data-autofocus
                value={url}
                placeholder={t("sport.fittrackee.urlPlaceholder")}
                onChange={(e) => setUrl(e.target.value)}
              />
            )}
          </Field>
          <Field label={t("sport.fittrackee.email")}>
            {(c) => (
              <input
                {...c}
                type="email"
                required
                autoComplete="off"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
              />
            )}
          </Field>
          <Field label={t("sport.fittrackee.password")} error={error}>
            {(c) => (
              <input
                {...c}
                type="password"
                required
                autoComplete="off"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            )}
          </Field>
          <button type="submit" hidden />
        </form>
      ) : job === null ? (
        <Spinner />
      ) : (
        <div className="stack">
          <Outcome job={job} />
        </div>
      )}
    </Dialog>
  );
}

function Outcome({ job }: { job: FtState }): JSX.Element {
  if (job.state === "running") {
    return (
      <p role="status">
        <Spinner inline />{" "}
        {job.total
          ? t("sport.fittrackee.running", { done: job.done, total: job.total })
          : t("sport.fittrackee.starting")}
      </p>
    );
  }
  if (job.state === "failed" && job.done === 0) {
    return (
      <p role="alert" className="field-error">
        {t("sport.fittrackee.failed", { message: job.message })}
      </p>
    );
  }
  const counts = (
    ["new", "manual", "linked", "updated", "gear", "photos"] as const
  ).filter((k) => job[k] > 0);
  return (
    <>
      {job.state === "failed" ? (
        <p role="alert" className="field-error">
          {t("sport.fittrackee.failed", { message: job.message })}
        </p>
      ) : (
        <p role="status">
          {t("sport.fittrackee.done", { version: job.version || "?" })}
        </p>
      )}
      <ul>
        {counts.map((k) => (
          <li key={k}>{t(`sport.fittrackee.${k}`, { n: job[k] })}</li>
        ))}
      </ul>
      {job.failed > 0 && (
        <details>
          <summary>{t("sport.fittrackee.errors", { n: job.failed })}</summary>
          <ul className="sport-errors">
            {job.errors.map((e, i) => (
              <li key={i}>{e}</li>
            ))}
          </ul>
        </details>
      )}
      {job.state === "done" && (
        <p className="muted">{t("sport.fittrackee.check")}</p>
      )}
    </>
  );
}
