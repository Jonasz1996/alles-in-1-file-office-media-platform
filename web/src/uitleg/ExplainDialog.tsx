// Technische uitleg (plugin uitleg, docs/uitleg.md): wat er achter een pagina gebeurt, welke
// onderdelen meedoen en waar je kijkt als iets niet werkt. Eigen chunk met eigen woordenboek;
// de knop in de paginakop laadt dit pas bij een klik.
import { type JSX, useState } from "react";
import { createRoot } from "react-dom/client";
import { loadAreas, t } from "../i18n";
import { usePlugins } from "../plugins";
import { Dialog } from "../ui/Dialog";
import { lines, ordered, type TopicId, topicFor, TOPICS } from "./topics";
import "./uitleg.css";

function Body({ id }: { id: TopicId }): JSX.Element {
  const on = usePlugins();
  const topic = TOPICS.find((tp) => tp.id === id);
  const k = `uitleg.topics.${id}` as const;
  return (
    <div className="uitleg-body">
      <p>{t(`${k}.what`)}</p>
      <h3>{t("uitleg.how")}</h3>
      <ol>
        {lines(t(`${k}.how`)).map((l) => (
          <li key={l}>{l}</li>
        ))}
      </ol>
      <h3>{t("uitleg.where")}</h3>
      <p>{t(`${k}.where`)}</p>
      <h3>{t("uitleg.trouble")}</h3>
      <ul>
        {lines(t(`${k}.trouble`)).map((l) => (
          <li key={l}>{l}</li>
        ))}
      </ul>
      {topic && topic.plugins.length > 0 && (
        <p className="muted uitleg-plugins">
          {t("uitleg.plugins")}:{" "}
          {topic.plugins.map((p, i) => (
            <span key={p} data-plugin={p} data-on={on?.has(p) ? "" : undefined}>
              {i > 0 ? ", " : ""}
              {p} ({on?.has(p) ? t("uitleg.on") : t("uitleg.off")})
            </span>
          ))}
        </p>
      )}
    </div>
  );
}

export function ExplainDialog({ path, onClose }: { path: string; onClose(): void }): JSX.Element {
  const [id, setId] = useState<TopicId | null>(() => topicFor(path)?.id ?? null);
  return (
    <Dialog
      title={id ? t("uitleg.titleOf", { topic: t(`uitleg.topics.${id}.title`) }) : t("uitleg.title")}
      onClose={onClose}
    >
      <div className="stack">
        <p className="muted">{t("uitleg.intro")}</p>
        <label className="uitleg-choose">
          {t("uitleg.choose")}{" "}
          <select value={id ?? ""} onChange={(e) => setId((e.target.value || null) as TopicId | null)}>
            {!id && <option value="">…</option>}
            {ordered().map((tp) => (
              <option key={tp.id} value={tp.id}>
                {t(`uitleg.topics.${tp.id}.title`)}
              </option>
            ))}
          </select>
        </label>
        {id ? <Body id={id} /> : <p>{t("uitleg.none")}</p>}
      </div>
    </Dialog>
  );
}

export async function openExplain(path: string): Promise<void> {
  await loadAreas(["uitleg"]);
  const host = document.createElement("div");
  document.body.appendChild(host);
  const root = createRoot(host);
  let closed = false;
  const close = () => {
    if (closed) return;
    closed = true;
    queueMicrotask(() => {
      root.unmount();
      host.remove();
    });
  };
  root.render(<ExplainDialog path={path} onClose={close} />);
}
