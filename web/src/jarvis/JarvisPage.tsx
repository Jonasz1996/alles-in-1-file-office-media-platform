// Het tabblad Jarvis (plugin jarvis, docs/jarvis.md; Jonas 13-12: "een nieuw hoofdtabblad"): een
// grote bol die toont wat Jarvis doet, wat je zei en wat hij antwoordde, de knop Spreek, en
// handsfree aan/uit. Het gesprek is dat van de AI-assistent (ook te zien in het paneel).

import { type JSX, useEffect, useState } from "react";
import { assist, type BridgeMsg, listen } from "../assistent/bridge";
import { t } from "../i18n";
import { Icon } from "../ui/Icon";
import { jarvis, type Snapshot } from "./engine";
import { useJarvis } from "./useJarvis";
import { speakable } from "./words";
import "./jarvis.css";

const KNOWN_ERRORS: Record<string, string> = {
  mic_denied: "jarvis.micDenied",
  mic_missing: "jarvis.micMissing",
  no_assistant: "jarvis.noAssistant",
  busy: "jarvis.busy",
};

function errorLine(s: Snapshot): string | null {
  if (!s.error) return null;
  const key = KNOWN_ERRORS[s.error];
  return key ? t(key as Parameters<typeof t>[0]) : s.error;
}

/** Het laatste wat jij vroeg en wat de assistent antwoordde. */
function useLastTurn(): { question: string; answer: string } {
  const [msgs, setMsgs] = useState<readonly BridgeMsg[]>(() => assist()?.msgs() ?? []);
  useEffect(
    () =>
      listen((ev) => {
        if (ev.type === "msgs" || ev.type === "end") setMsgs([...(assist()?.msgs() ?? [])]);
      }),
    [],
  );
  let question = "";
  let answer = "";
  for (let i = msgs.length - 1; i >= 0; i--) {
    const m = msgs[i];
    if (m.role === "assistant" && !answer && m.content) answer = m.content;
    if (m.role === "user") {
      question = m.content;
      break;
    }
  }
  return { question, answer };
}

export default function JarvisPage(): JSX.Element {
  const s = useJarvis();
  const name = s.status?.naam ?? "Jarvis";
  const { question, answer } = useLastTurn();
  const [typed, setTyped] = useState("");
  const e = jarvis();
  const problem = errorLine(s) ?? (s.status?.error && s.status.error.code !== "jarvis_starting" ? s.status.error.message : null);
  // ?praat=1: meteen luisteren (de assistent-knop van de Android-app, 0.8.0), zodra de assistent er is
  const [autoTalk, setAutoTalk] = useState(() => new URLSearchParams(window.location.search).get("praat") === "1");
  useEffect(() => {
    if (!autoTalk || !s.ready) return;
    setAutoTalk(false);
    void e.talk();
  }, [autoTalk, s.ready, e]);
  const talking = ["luistert", "verstaat", "denkt", "bevestigt"].includes(s.state);
  const scale = 1 + (["slaapt", "luistert", "bevestigt"].includes(s.state) ? s.level * 0.35 : 0);

  return (
    <main className="jarvis-page" aria-labelledby="jarvis-titel">
      <h1 id="jarvis-titel" className="sr-only">
        {t("jarvis.title")}
      </h1>
      {!s.ready && (
        <p className="jarvis-warn" role="alert">
          <Icon name="warning" size={16} /> {t("jarvis.noAssistant")}
        </p>
      )}
      <div className={`jarvis-orb-wrap jarvis-${s.state}`}>
        <button
          type="button"
          className="jarvis-orb"
          style={{ transform: `scale(${scale.toFixed(3)})` }}
          onClick={() => void e.talk()}
          disabled={!s.ready}
          aria-label={s.state === "spreekt" ? t("jarvis.stopSpeaking") : talking ? t("jarvis.stopTalk") : t("jarvis.talk")}
          title={t("jarvis.talkHelp")}
        >
          <Icon name="mic" size={32} />
        </button>
      </div>
      <p className="jarvis-state" role="status" aria-live="polite">
        {t(`jarvis.state.${s.state}`, { name })}
      </p>
      {s.needsClick && <p className="jarvis-hint">{t("jarvis.needsClick")}</p>}
      {problem && (
        <p className="jarvis-warn" role="alert">
          <Icon name="warning" size={16} /> {problem}
        </p>
      )}

      <section className="jarvis-turn" aria-live="polite">
        {(s.heard || question) && (
          <p className="jarvis-heard">
            <span>{t("jarvis.heard")}</span> {s.heard || question}
          </p>
        )}
        {answer && (
          <p className="jarvis-answer">
            <span>{t("jarvis.answer")}</span> {speakable(answer)}
          </p>
        )}
      </section>

      <div className="jarvis-controls">
        <button type="button" className="primary" onClick={() => void e.talk()} disabled={!s.ready}>
          <Icon name="mic" size={16} />{" "}
          {s.state === "spreekt" ? t("jarvis.stopSpeaking") : talking ? t("jarvis.stopTalk") : t("jarvis.talk")}
        </button>
        <label className="jarvis-check" title={t("jarvis.handsfreeHelp")}>
          <input
            type="checkbox"
            checked={s.handsfree}
            onChange={(ev) => void e.setHandsfree(ev.target.checked)}
            disabled={!s.ready}
          />{" "}
          {t("jarvis.handsfree", { name })}
        </label>
        <label className="jarvis-check">
          <input type="checkbox" checked={s.speak} onChange={(ev) => e.setSpeak(ev.target.checked)} />{" "}
          {t("jarvis.speak")}
        </label>
      </div>

      <form
        className="jarvis-type"
        onSubmit={(ev) => {
          ev.preventDefault();
          const text = typed.trim();
          if (!text) return;
          void assist()
            ?.ask(text)
            .then((ok) => ok && setTyped(""));
        }}
      >
        <input
          type="text"
          value={typed}
          onChange={(ev) => setTyped(ev.target.value)}
          placeholder={t("jarvis.type")}
          aria-label={t("jarvis.type")}
          disabled={!s.ready}
        />
        <button type="submit" className="secondary" disabled={!s.ready || !typed.trim()}>
          {t("jarvis.send")}
        </button>
        <button type="button" className="assistent-link jarvis-link" onClick={() => assist()?.open()} disabled={!s.ready}>
          {t("jarvis.openPanel")}
        </button>
      </form>

      <aside className="jarvis-tips">
        <h2>{t("jarvis.tips.title")}</h2>
        <ul>
          {(["weather", "tasks", "files", "english"] as const).map((k) => (
            <li key={k}>“{t(`jarvis.tips.${k}`).replace(/^Jarvis/, name)}”</li>
          ))}
        </ul>
        <p>{t("jarvis.tips.stop")}</p>
        {s.status && (
          <p className="jarvis-service">
            {t("jarvis.service")}:{" "}
            {s.status.stt && s.status.model ? t("jarvis.serviceOk", { model: s.status.model }) : t(`jarvis.state.fout`)}
            {" · "}
            {s.status.voorlezen_server ? t("jarvis.serviceVoice") : t("jarvis.serviceBrowser")}
          </p>
        )}
      </aside>
    </main>
  );
}
