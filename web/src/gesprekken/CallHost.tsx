// Het belscherm van Gesprekken (plugin gesprekken): staat in de schil (App.tsx) zolang de plugin
// aan staat, zodat een oproep binnenkomt op elke pagina en blijft lopen als je verder klikt. Een
// eigen chunk; de pagina Gesprekken start een oproep via callStore.

import {
  type JSX,
  useEffect,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
import { useCurrentUser } from "../currentUser";
import { t } from "../i18n";
import { navigate } from "../router";
import { toast } from "../ui/toast";
import * as calls from "./callStore";
import { CallIcon } from "./icons";
import "./gesprekken.css";

function Video({
  stream,
  muted,
  mirror,
  label,
}: {
  stream: MediaStream | null;
  muted?: boolean;
  mirror?: boolean;
  label: string;
}) {
  const ref = useRef<HTMLVideoElement>(null);
  useEffect(() => {
    if (ref.current && ref.current.srcObject !== stream)
      ref.current.srcObject = stream;
  }, [stream]);
  const hasVideo = (stream?.getVideoTracks().length ?? 0) > 0;
  return (
    <figure className={`call-tile${hasVideo ? "" : " no-video"}`}>
      <video
        ref={ref}
        autoPlay
        playsInline
        muted={muted}
        className={mirror ? "mirror" : undefined}
      />
      {!hasVideo && (
        <span className="call-avatar" aria-hidden="true">
          {label.slice(0, 1).toUpperCase()}
        </span>
      )}
      <figcaption>{label}</figcaption>
    </figure>
  );
}

function useElapsed(since: number | null): string {
  const [, tick] = useState(0);
  useEffect(() => {
    if (!since) return;
    const id = setInterval(() => tick((n) => n + 1), 1000);
    return () => clearInterval(id);
  }, [since]);
  if (!since) return "";
  return calls.duration(Math.floor((Date.now() - since) / 1000));
}

const ENDED: Record<string, string> = {
  denied: "gesprekken.call.denied",
  no_device: "gesprekken.call.noDevice",
  no_media: "gesprekken.call.noMedia",
  failed: "gesprekken.call.failed",
  declined: "gesprekken.call.declinedText",
  missed: "gesprekken.call.noAnswer",
  gone: "gesprekken.call.lost",
};

export default function CallHost(): JSX.Element | null {
  const user = useCurrentUser();
  const s = useSyncExternalStore(calls.subscribe, calls.getState);
  const [big, setBig] = useState(true);
  const elapsed = useElapsed(s.phase === "active" ? s.startedAt : null);

  useEffect(() => (user ? calls.listen(user.id) : undefined), [user]);

  useEffect(() => {
    if (!s.ended) return;
    const key = ENDED[s.ended];
    if (key)
      toast(t(key as "gesprekken.call.failed"), {
        kind: s.ended === "declined" || s.ended === "missed" ? "info" : "error",
      });
    calls.clearEnded();
  }, [s.ended]);

  const inc = s.incoming;
  return (
    <>
      {inc && (
        <div
          className="call-incoming"
          role="alertdialog"
          aria-live="assertive"
          aria-label={t("gesprekken.call.incoming")}
        >
          <div>
            <strong>
              {inc.group
                ? t("gesprekken.call.inGroup", {
                    from: inc.from,
                    group: inc.title,
                  })
                : inc.from || inc.title}
            </strong>
            <span className="muted">
              {inc.media === "video"
                ? t("gesprekken.call.incomingVideo")
                : t("gesprekken.call.incomingAudio")}
            </span>
          </div>
          <div className="call-buttons">
            <button
              type="button"
              className="call-btn decline"
              onClick={() => void calls.decline()}
              aria-label={t("gesprekken.call.decline")}
            >
              <CallIcon name="hangup" />
            </button>
            <button
              type="button"
              className="call-btn accept"
              onClick={() => void calls.answer()}
              aria-label={t("gesprekken.call.accept")}
            >
              <CallIcon name={inc.media === "video" ? "video" : "phone"} />
            </button>
          </div>
        </div>
      )}
      {s.phase !== "idle" && (
        <section
          className={`call-window${big ? " big" : ""}`}
          aria-label={t("gesprekken.call.window")}
        >
          <header>
            <button
              type="button"
              className="link"
              onClick={() => s.roomId && navigate(`/gesprekken/${s.roomId}`)}
            >
              {s.title}
            </button>
            <span className="muted">
              {s.phase === "active" ? elapsed : t("gesprekken.call.calling")}
            </span>
            <button
              type="button"
              className="call-size"
              onClick={() => setBig(!big)}
              aria-label={
                big ? t("gesprekken.call.smaller") : t("gesprekken.call.bigger")
              }
            >
              {big ? "▾" : "▴"}
            </button>
          </header>
          <div className={`call-grid n${Math.min(s.peers.length + 1, 4)}`}>
            {s.peers.map((p) => (
              <Video key={p.id} stream={p.stream} label={p.name || "…"} />
            ))}
            <Video
              stream={calls.screenStream() ?? s.local}
              muted
              mirror={!s.sharing}
              label={t("gesprekken.call.you")}
            />
          </div>
          <div className="call-buttons">
            <button
              type="button"
              className={`call-btn${s.micOn ? "" : " off"}`}
              onClick={calls.toggleMic}
              aria-pressed={!s.micOn}
              aria-label={
                s.micOn
                  ? t("gesprekken.call.mute")
                  : t("gesprekken.call.unmute")
              }
            >
              <CallIcon name={s.micOn ? "mic" : "mic-off"} />
            </button>
            {(s.local?.getVideoTracks().length ?? 0) > 0 && (
              <>
                <button
                  type="button"
                  className={`call-btn${s.camOn ? "" : " off"}`}
                  onClick={calls.toggleCam}
                  aria-pressed={!s.camOn}
                  aria-label={
                    s.camOn
                      ? t("gesprekken.call.camOff")
                      : t("gesprekken.call.camOn")
                  }
                >
                  <CallIcon name={s.camOn ? "video" : "video-off"} />
                </button>
                <button
                  type="button"
                  className={`call-btn${s.sharing ? " on" : ""}`}
                  onClick={() => void calls.toggleScreen()}
                  aria-pressed={s.sharing}
                  aria-label={t("gesprekken.call.screen")}
                >
                  <CallIcon name="screen" />
                </button>
              </>
            )}
            <button
              type="button"
              className="call-btn decline"
              onClick={() => void calls.hangUp()}
              aria-label={t("gesprekken.call.hangUp")}
            >
              <CallIcon name="hangup" />
            </button>
          </div>
        </section>
      )}
    </>
  );
}
