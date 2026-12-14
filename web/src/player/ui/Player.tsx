// De bediening van de speler (Keuze 32 en 33): spelen, de tijdbalk met buffer, hoofdstukken en
// sprites, tijd en volume, kwaliteit, audiospoor, ondertitels (ook inbranden), PiP, volledig
// scherm op de container (zodat onze knoppen er blijven), Info met de redenen, de kaart
// "Volgende aflevering", de Media Session en de toetsen. De sessie zelf zit in controller.ts.
//
// Op /kijken (where "watch") krijgt hij alle toetsen in een eigen scope "player"; in de viewer
// (where "viewer") alleen Spatie, K, J, L, M, C, A, P en 0–9 in de scope van de viewer.

import { Fragment, type JSX, type PointerEvent as ReactPointerEvent, useCallback, useEffect, useLayoutEffect, useMemo, useReducer, useRef, useState } from "react";
import { api } from "../../api";
import { errorText, locale, t } from "../../i18n";
import { streamUrl } from "../../media";
import { mediaPrefs, setSubtitlePref } from "../../media/prefs";
import type { PlayOut, Quality } from "../../media/types";
import { Spinner } from "../../ui/Spinner";
import { useScope, useShortcuts } from "../../ui/keys";
import type { Size } from "../caps";
import { Controller } from "../controller";
import { browserDiagEnv, diagRows, diagText } from "../diag";
import { sessionUrl } from "../engine";
import {
  bindings,
  chapterTarget,
  digitOf,
  type PlayerAction,
  percentTime,
  scopeFor,
  seekBy,
  volumeStep,
  type Where,
} from "../keys";
import { spans } from "../mse";
import * as pipKeeper from "../pipKeeper";
import { introSkip } from "../intro";
import { COUNTDOWN_S, cardTime, clock } from "../next";
import { loadProgress, Reporter, type ProgressSink } from "../playback";
import { failureOffer, type Notice, type StopReason } from "../session";
import { waitVtt } from "../subs";
import { canvasSize, containRect, Upscaler, worth } from "../upscale";
import {
  clampOffset,
  offsetText,
  type SavedOffset,
  savedOffset,
  shiftCues,
  SUB_MENU_STEP_MS,
  SUB_STEP_MS,
} from "../subshift";
import {
  audioLabel,
  currentAudio,
  initialSubtitle,
  type LabelWords,
  languageName,
  nextAudio,
  srclang,
  subtitleLabel,
  textTracks,
  toggleSubtitle,
} from "../tracks";
import { positionState, publishState } from "../mediasession";
import { browserOrientationEnv, followFullscreen } from "../orientation";
import { castButton, type CastState, remoteOf, watchCast } from "../cast";
import { HOLD_RATE, LongPress } from "../press";
import { autoNextAllowed, minutesLeft, SLEEP_CHOICES, type SleepChoice, sleepDeadline } from "../sleep";
import { DEFAULT_SUB_STYLE, isSubStyle, nextOf, SUB_BACKS, SUB_SIZES, type SubStyle } from "../substyle";
import { applySpeed, SPEEDS, speedLabel, stepSpeed, validSpeed } from "../speed";
import { type TapAction, Taps, type Zone } from "../taps";
import { parseTrickVtt, type TrickCue } from "../trick";
import { browserWakeEnv, ScreenAwake } from "../wakelock";
import { type PlayerIconName, PIcon } from "./icons";
import { type MenuChoice, PlayerMenu } from "./PlayerMenu";
import { Seekbar } from "./Seekbar";
import "./player.css";

export interface NextUp {
  nodeId: string;
  title: string;
  /** "S1 · A3" */
  tag?: string | null;
  /** Een volgend deel (cd2): zonder kaart, meteen verder */
  part: boolean;
}

export interface PlayerProps {
  nodeId: string;
  where: Where;
  title: string;
  /** Media Session: de serie */
  artist?: string | null;
  poster?: string | null;
  startS?: number;
  /** De maat voor decodingInfo; een belofte als hij nog geladen wordt (/kijken) */
  size?: Size | Promise<Size | undefined>;
  next?: NextUp | null;
  /** De vorige aflevering (Media Session) */
  prev?: string | null;
  onGo?(nodeId: string): void;
  /** Op /kijken: terug (de knop en Esc) */
  onBack?(): void;
  /** In de viewer: aan het begin lukt het niet; de <video> van fase 3 */
  onFallback?(): void;
}

type MenuKind = "quality" | "audio" | "subtitles" | "speed" | "sleep";
type VttState = "ready" | "pending" | "failed";

const VOLUME_KEY = "player.volume.v1";
const AUTONEXT_KEY = "player.autonext.v1";
const UPSCALE_KEY = "player.upscale.v1";
/** De afspeelsnelheid, onthouden op dit toestel (backlog 14) */
const SPEED_KEY = "player.speed.v1";
/** Grootte en achtergrond van de ondertitels, onthouden op dit toestel (backlog 20) */
const SUBSTYLE_KEY = "player.substyle.v1";
const IDLE_MS = 3000;
/** Met de focus in de bediening of een open menu (de tv): zo lang zonder toets of beweging */
const MENU_IDLE_MS = 8000;

function readStore<T>(key: string, fallback: T, ok: (v: unknown) => v is T): T {
  try {
    const raw = localStorage.getItem(key);
    if (raw === null) return fallback;
    const v: unknown = JSON.parse(raw);
    return ok(v) ? v : fallback;
  } catch {
    return fallback;
  }
}

function writeStore(key: string, v: unknown): void {
  try {
    localStorage.setItem(key, JSON.stringify(v));
  } catch {
    // privé venster of vol: dan niet onthouden
  }
}

interface Volume {
  volume: number;
  muted: boolean;
}

const isVolume = (v: unknown): v is Volume =>
  typeof v === "object" &&
  v !== null &&
  typeof (v as Volume).volume === "number" &&
  (v as Volume).volume >= 0 &&
  (v as Volume).volume <= 1 &&
  typeof (v as Volume).muted === "boolean";

/** De naam van een kwaliteit: "Auto", "Origineel", "720p". */
export function qualityName(q: Quality): string {
  if (q === "auto") return t("player.quality.auto");
  if (q === "source") return t("player.quality.source");
  return t("player.quality.height", { height: q });
}

function words(): LabelWords {
  return {
    forced: t("player.subtitles.forced"),
    sdh: t("player.subtitles.sdh"),
    burn: (label) => t("player.subtitles.burn", { label }),
    unknown: t("player.subtitles.unknown"),
    channels: (n) =>
      n === 1
        ? t("player.audio.mono")
        : n === 2
          ? t("player.audio.stereo")
          : n === 6
            ? t("player.audio.surround")
            : n === 8
              ? t("player.audio.surround7")
              : t("player.audio.channels", { n }),
  };
}

type PipVideo = HTMLVideoElement & {
  webkitSetPresentationMode?: (mode: "inline" | "picture-in-picture" | "fullscreen") => void;
  webkitPresentationMode?: string;
  webkitEnterFullscreen?: () => void;
};

function pipAvailable(v: PipVideo | null): boolean {
  if (!v) return false;
  return (document.pictureInPictureEnabled && !v.disablePictureInPicture) || typeof v.webkitSetPresentationMode === "function";
}

export default function Player(props: PlayerProps): JSX.Element {
  const { where, nodeId } = props;
  const box = useRef<HTMLDivElement>(null);
  const video = useRef<HTMLVideoElement>(null);
  const ctl = useRef<Controller | null>(null);
  const latest = useRef(props);
  latest.current = props;

  // Beeld-in-beeld over pagina's heen (bug 14): een nieuwe speler sluit een bewaarde; gaat deze
  // weg terwijl hij in beeld-in-beeld speelt, dan neemt de keeper de video over, vóór React het
  // element uit de pagina haalt (een layout-cleanup loopt vóór dat weghalen)
  const keptVideo = useRef<HTMLVideoElement | null>(null);
  useLayoutEffect(() => {
    pipKeeper.release();
    return () => {
      const v = video.current;
      if (pipKeeper.keep(v)) keptVideo.current = v;
    };
  }, []);
  const [, tick] = useReducer((n: number) => n + 1, 0);

  const [out, setOut] = useState<PlayOut | null>(null);
  const [phase, setPhase] = useState<"loading" | "ready" | "stopped" | "failed">("loading");
  const [notice, setNotice] = useState<Notice>(null);
  const [failure, setFailure] = useState<{ e: unknown; unreachable: boolean; loop: boolean } | null>(null);
  const [downloadError, setDownloadError] = useState<string | null>(null);
  const [stopReason, setStopReason] = useState<StopReason | null>(null);
  const [paused, setPaused] = useState(true);
  const [waiting, setWaiting] = useState(false);
  const [time, setTime] = useState(props.startS ?? 0);
  const [vol, setVol] = useState<Volume>(() => readStore(VOLUME_KEY, { volume: 1, muted: false }, isVolume));
  const [sub, setSub] = useState<string | null>(null);
  const lastSub = useRef<string | null>(null);
  const subChosen = useRef(false);
  const [vtt, setVtt] = useState<Record<string, VttState>>({});
  const [menu, setMenu] = useState<MenuKind | null>(null);
  const [subStyle, setSubStyle] = useState<SubStyle>(() => readStore(SUBSTYLE_KEY, DEFAULT_SUB_STYLE, isSubStyle));
  const changeSubStyle = (next: SubStyle) => {
    setSubStyle(next);
    writeStore(SUBSTYLE_KEY, next);
  };
  const [speed, setSpeed] = useState(() =>
    readStore(SPEED_KEY, 1, (v): v is number => typeof v === "number" && validSpeed(v) === v),
  );
  const [info, setInfo] = useState(false);
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    if (!info) setCopied(false);
  }, [info]);
  // Upscaling in de speler (fase 11, stap 5a): aan tenzij de kijker het uitzette
  const [sharpWanted, setSharpWanted] = useState(() =>
    readStore(UPSCALE_KEY, true, (v): v is boolean => typeof v === "boolean"),
  );
  const [sharpOn, setSharpOn] = useState(false);
  const [sharpBroken, setSharpBroken] = useState(false);
  const canvas = useRef<HTMLCanvasElement>(null);
  const cueBox = useRef<HTMLDivElement>(null);
  const [idle, setIdle] = useState(false);
  const [full, setFull] = useState(false);
  const [say, setSay] = useState("");
  const [card, setCard] = useState<"off" | "shown" | "cancelled">("off");
  const [count, setCount] = useState(COUNTDOWN_S);
  const [autoNext, setAutoNext] = useState(() => readStore(AUTONEXT_KEY, true, (v): v is boolean => typeof v === "boolean"));
  // De slaaptimer (backlog 16): "episode" houdt de volgende aflevering tegen, minuten pauzeren
  const [sleep, setSleep] = useState<SleepChoice>("off");
  const [sleepAt, setSleepAt] = useState<number | null>(null);
  const goOn = autoNextAllowed(autoNext, sleep);
  const [cues, setCues] = useState<TrickCue[]>([]);
  const [scrubbing, setScrubbing] = useState(false);
  const want = useRef(true);
  const pendingSay = useRef<string | null>(null);
  const idleTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const menuButtons = {
    quality: useRef<HTMLButtonElement>(null),
    audio: useRef<HTMLButtonElement>(null),
    subtitles: useRef<HTMLButtonElement>(null),
    speed: useRef<HTMLButtonElement>(null),
    sleep: useRef<HTMLButtonElement>(null),
  };

  const announce = useCallback((text: string) => {
    // Twee keer dezelfde tekst: eerst leeg, anders leest een schermlezer hem niet opnieuw
    setSay("");
    requestAnimationFrame(() => setSay(text));
  }, []);

  // --- de sessie ---
  useEffect(() => {
    const v = video.current;
    if (!v) return;
    const c = new Controller(
      v,
      nodeId,
      {
        session: (o, why) => {
          setOut(o);
          setPhase("ready");
          setFailure(null);
          setStopReason(null);
          if (why === "start") {
            setVtt({});
          }
          if (pendingSay.current) {
            announce(pendingSay.current);
            pendingSay.current = null;
          }
          if (want.current && v.paused) {
            v.play().catch((e: unknown) => {
              if ((e as { name?: string }).name === "NotAllowedError") want.current = false;
              setPaused(v.paused);
            });
          }
        },
        notice: setNotice,
        stopped: (r) => {
          setStopReason(r);
          setPhase("stopped");
          setNotice(null);
        },
        failed: (e, o) => {
          setNotice(null);
          if (o.atStart && latest.current.onFallback) {
            latest.current.onFallback();
            return;
          }
          setFailure({ e, unreachable: o.unreachable, loop: o.loop });
          setDownloadError(null);
          setPhase("failed");
        },
        lowered: (q) => announce(t("player.quality.lowered", { quality: qualityName(q) })),
      },
      { size: latest.current.size, quick: where === "viewer" },
    );
    ctl.current = c;
    void c.open(latest.current.startS ?? 0);
    // Weg van de pagina (een ander adres, het tabblad dicht): de sessie meteen dicht; terug uit
    // de bfcache: een nieuwe sessie op dezelfde plek
    const hide = () => c.hide();
    const show = (e: PageTransitionEvent) => {
      if (e.persisted) void c.show();
    };
    window.addEventListener("pagehide", hide);
    window.addEventListener("pageshow", show);
    return () => {
      window.removeEventListener("pagehide", hide);
      window.removeEventListener("pageshow", show);
      const v = keptVideo.current;
      // In beeld-in-beeld bewaard: de stream blijft open tot dat dicht gaat (pipKeeper)
      if (!v || !pipKeeper.adopt(v, () => c.close())) c.close();
      ctl.current = null;
    };
  }, [nodeId, where, announce]);

  // --- de voortgang (M7; zonder progress.ts doet dit niets) ---
  useEffect(() => {
    const v = video.current;
    if (!v) return;
    let reporter: Reporter | null = null;
    let sink: ProgressSink | null = null;
    let live = true;
    void loadProgress().then((m) => {
      if (!live || !m) return;
      sink = m.attach({
        nodeId,
        position: () => ctl.current?.position() ?? v.currentTime,
        paused: () => v.paused,
        seek: (s) => {
          if (v.paused) v.currentTime = s;
        },
      });
      const s = sink;
      reporter = new Reporter(
        v,
        () => {
          const c = ctl.current;
          const o = c?.out;
          if (!c || !o) return null;
          return {
            position: c.position(),
            started_at: o.started_at,
            duration_ms: o.duration_ms,
            audio: c.choice.audio ?? null,
            subtitle: c.choice.burn ?? null,
          };
        },
        s,
      );
    });
    return () => {
      live = false;
      reporter?.stop();
      (sink as ProgressSink | null)?.detach();
    };
  }, [nodeId]);

  // --- de video ---
  useEffect(() => {
    const v = video.current;
    if (!v) return;
    const now = () => setTime(ctl.current?.position() ?? v.currentTime);
    const handlers: [string, () => void][] = [
      ["timeupdate", now],
      ["seeking", now],
      ["durationchange", tick],
      ["progress", tick],
      ["play", () => {
        want.current = true;
        setPaused(false);
      }],
      ["playing", () => setWaiting(false)],
      ["pause", () => {
        want.current = false;
        setPaused(true);
      }],
      ["waiting", () => setWaiting(true)],
      ["canplay", () => setWaiting(false)],
      ["volumechange", () => setVol({ volume: v.volume, muted: v.muted })],
      ["enterpictureinpicture", tick],
      ["leavepictureinpicture", tick],
    ];
    for (const [name, fn] of handlers) v.addEventListener(name, fn);
    return () => {
      for (const [name, fn] of handlers) v.removeEventListener(name, fn);
    };
  }, []);

  useEffect(() => {
    const v = video.current;
    if (!v) return;
    if (v.volume !== vol.volume) v.volume = vol.volume;
    if (v.muted !== vol.muted) v.muted = vol.muted;
    writeStore(VOLUME_KEY, vol);
  }, [vol]);

  // De afspeelsnelheid (backlog 8): ook na een nieuwe bron (ander spoor, andere kwaliteit)
  useEffect(() => {
    const v = video.current;
    if (!v) return;
    applySpeed(v, speed);
    writeStore(SPEED_KEY, speed);
    const again = () => applySpeed(v, speed);
    v.addEventListener("loadedmetadata", again);
    return () => v.removeEventListener("loadedmetadata", again);
  }, [speed]);

  // Casten naar de tv (backlog 17): alleen bij het bestand, met een toestel in de buurt
  const [castAvail, setCastAvail] = useState(false);
  const [castState, setCastState] = useState<CastState>("disconnected");
  useEffect(() => {
    const r = remoteOf(video.current);
    if (!r) return;
    const update = () => setCastState(r.state);
    update();
    for (const ev of ["connect", "connecting", "disconnect"] as const) r.addEventListener(ev, update);
    const stop = watchCast(r, setCastAvail);
    return () => {
      stop();
      for (const ev of ["connect", "connecting", "disconnect"] as const) r.removeEventListener(ev, update);
    };
  }, []);
  const cast = useCallback(() => {
    void remoteOf(video.current)?.prompt().catch(() => {});
  }, []);

  // Het scherm blijft aan zolang er gespeeld wordt (backlog 5)
  const awake = useRef<ScreenAwake | null>(null);
  useEffect(() => {
    const a = new ScreenAwake(browserWakeEnv());
    awake.current = a;
    const onVisible = () => a.resume();
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      document.removeEventListener("visibilitychange", onVisible);
      a.want(false);
      awake.current = null;
    };
  }, []);
  useEffect(() => {
    awake.current?.want(phase === "ready" && !paused);
  }, [phase, paused]);

  // Volledig scherm op een gsm draait naar liggend (backlog 6)
  const landscape = useRef(false);
  useEffect(() => {
    const env = browserOrientationEnv();
    const onFull = () => {
      const on = document.fullscreenElement === box.current && box.current !== null;
      setFull(on);
      const v = video.current;
      const picture = v && v.videoWidth > 0 ? { width: v.videoWidth, height: v.videoHeight } : null;
      void followFullscreen(env, on, picture, landscape.current).then((locked) => {
        landscape.current = locked;
      });
    };
    document.addEventListener("fullscreenchange", onFull);
    return () => document.removeEventListener("fullscreenchange", onFull);
  }, []);

  // --- ondertitels ---
  const subs = out?.tracks.subtitles ?? [];
  const texts = textTracks(subs);
  const sid = out?.sid ?? null;
  const vttOf = (id: string): VttState => {
    const s = vtt[id];
    if (s) return s;
    const track = subs.find((x) => x.id === id);
    return track?.state === "pending" ? "pending" : track?.state === "failed" ? "failed" : "ready";
  };

  // De voorkeur van het profiel (bugfixronde 1 van 8/12): standaard Nederlands aan als het geluid
  // een andere taal is; null zolang hij er nog niet is
  const [subPref, setSubPref] = useState<string | null>(null);
  useEffect(() => {
    let gone = false;
    void mediaPrefs().then((p) => {
      if (!gone) setSubPref(p.subtitles);
    });
    return () => {
      gone = true;
    };
  }, []);

  // De eerste keer (en na een ander audiospoor zolang de kijker niets koos): de voorkeur van het
  // profiel, anders de regel voor geforceerd
  const audioNow = out ? currentAudio(out.tracks.audio, ctl.current?.choice.audio) : null;
  useEffect(() => {
    if (!out || subChosen.current) return;
    setSub(initialSubtitle(out.tracks.subtitles, audioNow?.lang, subPref));
  }, [out, audioNow?.lang, subPref]);

  const toggleSubPref = () => {
    const next = subPref && subPref !== "off" ? "off" : "nl";
    setSubPref(next);
    announce(t(next === "off" ? "player.subtitles.alwaysOffSaid" : "player.subtitles.alwaysOnSaid"));
    void setSubtitlePref(next).catch(() => announce(t("player.subtitles.prefFailed")));
  };

  // Een gekozen ondertitel die nog gemaakt wordt: wachten (202 met Retry-After)
  const selectedState = sub ? vttOf(sub) : null;
  useEffect(() => {
    if (!sid || !sub || selectedState !== "pending") return;
    let gone = false;
    const id = sub;
    void waitVtt(streamUrl(sid, `subs/${id}.vtt`), {
      fetchFn: (...a) => fetch(...a),
      sleep: (ms) => new Promise((ok) => setTimeout(ok, ms)),
      cancelled: () => gone,
    }).then((r) => {
      if (gone || r === "cancelled") return;
      setVtt((m) => ({ ...m, [id]: r }));
      if (r === "failed") {
        announce(t("player.subtitles.failed"));
        setSub((s) => (s === id ? null : s));
      }
    });
    return () => {
      gone = true;
    };
  }, [sid, sub, selectedState, announce]);

  // De modus van elke <track>: alleen de gekozen laat zich zien
  useEffect(() => {
    const v = video.current;
    if (!v) return;
    for (const el of v.querySelectorAll<HTMLTrackElement>("track[data-id]")) {
      const mode = el.dataset.id === sub ? (sharpOn ? "hidden" : "showing") : "disabled";
      if (el.track.mode !== mode) el.track.mode = mode;
    }
  });

  // --- de timing van de ondertitel (fase 11, stap 4): bewaard per video en ondertitel ---
  const [saved, setSaved] = useState<SavedOffset[]>([]);
  const saveTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => {
    setSaved([]);
    let gone = false;
    api
      .request<SavedOffset[]>("GET", `/api/v1/media/sub-offset/${encodeURIComponent(nodeId)}`)
      .then((rows) => {
        if (!gone) setSaved(rows);
      })
      .catch(() => {});
    return () => {
      gone = true;
    };
  }, [nodeId]);
  const subLabel = sub ? labelOf(sub) : "";
  const offsetNow = sub ? savedOffset(saved, sub, subLabel) : 0;
  useEffect(() => {
    const v = video.current;
    if (!v || !sub) return;
    const el = [...v.querySelectorAll<HTMLTrackElement>("track[data-id]")].find((x) => x.dataset.id === sub);
    if (!el) return;
    const apply = () => shiftCues(el.track.cues, offsetNow);
    apply();
    el.addEventListener("load", apply);
    return () => el.removeEventListener("load", apply);
  }, [sid, sub, offsetNow, selectedState, texts.length]);
  const shiftSub = (by: number) => {
    if (!sub) return;
    const id = sub;
    const label = subLabel;
    const to = clampOffset(offsetNow + by);
    setSaved((rows) => [...rows.filter((r) => r.sub_id !== id), { sub_id: id, label, offset_ms: to }]);
    announce(t("player.subtitles.offset", { offset: offsetText(to, locale()) }));
    if (saveTimer.current) clearTimeout(saveTimer.current);
    saveTimer.current = setTimeout(() => {
      void api
        .request<void>("PUT", `/api/v1/media/sub-offset/${encodeURIComponent(nodeId)}`, {
          sub_id: id,
          label,
          offset_ms: to,
        })
        .catch(() => {});
    }, 800);
  };

  // --- upscaling: het beeld via WebGL op het canvas; alleen op /kijken ---
  const sharpActive = sharpWanted && !sharpBroken && where === "watch";
  useEffect(() => {
    const v = video.current;
    const c = canvas.current;
    if (!sharpActive || !v || !c) {
      setSharpOn(false);
      return;
    }
    const up = Upscaler.create(c);
    if (!up) {
      setSharpBroken(true);
      return;
    }
    let stopped = false;
    let on = false;
    let handle = 0;
    type RVFC = HTMLVideoElement & {
      requestVideoFrameCallback?(cb: () => void): number;
      cancelVideoFrameCallback?(h: number): void;
    };
    const rv = v as RVFC;
    const frame = () => {
      if (stopped) return;
      const size = canvasSize(c.clientWidth, c.clientHeight, window.devicePixelRatio || 1);
      if (c.width !== size.w || c.height !== size.h) {
        c.width = size.w;
        c.height = size.h;
      }
      const good = worth(v.videoWidth, v.videoHeight, size.w, size.h);
      if (good && !up.draw(v, containRect(v.videoWidth, v.videoHeight, size.w, size.h))) {
        stopped = true;
        setSharpOn(false);
        setSharpBroken(true);
        return;
      }
      if (good !== on) {
        on = good;
        setSharpOn(good);
      }
      schedule();
    };
    const schedule = () => {
      handle = rv.requestVideoFrameCallback ? rv.requestVideoFrameCallback(frame) : requestAnimationFrame(frame);
    };
    // Na zoeken of pauze komt er geen nieuw beeld: dan ook tekenen (bijv. na een andere grootte)
    const redraw = () => requestAnimationFrame(frame);
    v.addEventListener("seeked", redraw);
    window.addEventListener("resize", redraw);
    schedule();
    return () => {
      stopped = true;
      if (rv.cancelVideoFrameCallback) rv.cancelVideoFrameCallback(handle);
      cancelAnimationFrame(handle);
      v.removeEventListener("seeked", redraw);
      window.removeEventListener("resize", redraw);
      up.dispose();
      setSharpOn(false);
    };
  }, [sharpActive, sid]);

  // Met upscaling ligt het canvas over de <video>: de ondertitel tonen we dan zelf
  useEffect(() => {
    const v = video.current;
    const boxEl = cueBox.current;
    if (!v || !boxEl || !sharpOn || !sub) {
      boxEl?.replaceChildren();
      return;
    }
    const el = [...v.querySelectorAll<HTMLTrackElement>("track[data-id]")].find((x) => x.dataset.id === sub);
    if (!el) return;
    const show = () => {
      const cues = el.track.activeCues;
      const parts: Node[] = [];
      for (let i = 0; cues && i < cues.length; i++) {
        const cue = cues[i] as VTTCue;
        const line = document.createElement("span");
        line.className = "player-cue";
        if (typeof cue.getCueAsHTML === "function") line.append(cue.getCueAsHTML());
        else line.textContent = cue.text;
        parts.push(line);
      }
      boxEl.replaceChildren(...parts);
    };
    show();
    el.track.addEventListener("cuechange", show);
    return () => {
      el.track.removeEventListener("cuechange", show);
      boxEl.replaceChildren();
    };
  }, [sharpOn, sub, sid, selectedState, offsetNow]);

  const chooseSharp = (on: boolean) => {
    setSharpWanted(on);
    setSharpBroken(false);
    writeStore(UPSCALE_KEY, on);
    announce(on ? t("player.upscale.on") : t("player.upscale.off"));
  };

  const onTrackError = (id: string) => {
    // Een <track> die toch 202 kreeg (de ondertitel werd opnieuw gemaakt): wachten
    if (id === sub) setVtt((m) => ({ ...m, [id]: "pending" }));
  };

  // --- de sprites (trick.vtt) ---
  const trickUrl = out?.trick ? sessionUrl(out.sid, out.trick.url) : null;
  useEffect(() => {
    setCues([]);
    if (!trickUrl) return;
    const ctrl = new AbortController();
    const base = new URL(trickUrl, location.href).href;
    fetch(trickUrl, { signal: ctrl.signal, credentials: "omit" })
      .then((r) => (r.ok ? r.text() : ""))
      .then((text) => {
        if (!ctrl.signal.aborted && text) setCues(parseTrickVtt(text, base, location.origin));
      })
      .catch(() => {});
    return () => ctrl.abort();
  }, [trickUrl]);

  // --- de bediening verbergen na 3 s stilte; met focus erin of een open menu pas na 8 s (bug 16:
  // op de tv heeft de afstandsbediening altijd de focus, en een open menu bleef over de
  // ondertitels staan). Dan gaat het menu dicht en de focus naar de speler zelf ---
  const wake = useCallback(() => {
    setIdle(false);
    if (idleTimer.current) clearTimeout(idleTimer.current);
    const since = Date.now();
    const later = () => {
      idleTimer.current = setTimeout(() => {
        const v = video.current;
        const b = box.current;
        if (!v || v.paused || !b) return;
        const a = document.activeElement;
        const busy = b.querySelector(".player-menu") || (a && b.contains(a) && a.matches(":focus-visible"));
        if (busy && Date.now() - since < MENU_IDLE_MS) {
          later();
          return;
        }
        if (busy) {
          setMenu(null);
          if (a && b.contains(a) && a !== b) b.focus({ preventScroll: true });
        }
        setIdle(true);
      }, IDLE_MS);
    };
    later();
  }, []);

  useEffect(() => {
    wake();
    const onKey = () => wake();
    window.addEventListener("keydown", onKey, true);
    return () => {
      window.removeEventListener("keydown", onKey, true);
      if (idleTimer.current) clearTimeout(idleTimer.current);
    };
  }, [wake, paused]);

  // --- de volgende aflevering ---
  const next = props.next ?? null;
  const v0 = video.current;
  const duration = out ? out.duration_ms / 1000 : v0 && Number.isFinite(v0.duration) ? v0.duration : 0;
  const cardAt = next && !next.part ? cardTime(duration, out?.credits_ms) : null;
  // Fase 11, stap 7: intro overslaan
  const skipTo = introSkip(time, out?.intro_ms);

  useEffect(() => {
    if (cardAt === null) return;
    if (time >= cardAt && card === "off") {
      setCard("shown");
      setCount(COUNTDOWN_S);
    } else if (time < cardAt - 1 && card !== "off") {
      // Teruggezocht: de kaart mag later weer komen
      setCard("off");
    }
  }, [time, cardAt, card]);

  const go = useCallback((id: string) => latest.current.onGo?.(id), []);

  useEffect(() => {
    if (card !== "shown" || !goOn || paused || !next) return;
    if (count <= 0) {
      go(next.nodeId);
      return;
    }
    const timer = setTimeout(() => setCount((n) => n - 1), 1000);
    return () => clearTimeout(timer);
  }, [card, goOn, paused, count, next, go]);

  useEffect(() => {
    const v = video.current;
    if (!v) return;
    const onEnded = () => {
      const n = latest.current.next;
      if (!n) return;
      // Een film in delen: meteen het volgende deel; een aflevering alleen als de kaart niet weg is
      if (n.part || (goOn && card !== "cancelled")) go(n.nodeId);
    };
    v.addEventListener("ended", onEnded);
    return () => v.removeEventListener("ended", onEnded);
  }, [goOn, card, go]);

  // --- acties ---
  const toggle = useCallback(() => {
    const v = video.current;
    if (!v) return;
    if (v.paused || v.ended) {
      want.current = true;
      v.play().catch(() => setPaused(v.paused));
    } else v.pause();
  }, []);

  const seek = useCallback((to: number) => {
    const v = video.current;
    if (!v || !Number.isFinite(to)) return;
    v.currentTime = Math.max(0, to);
    setTime(Math.max(0, to));
  }, []);

  const position = () => ctl.current?.position() ?? video.current?.currentTime ?? 0;

  const toggleFull = useCallback(() => {
    const b = box.current;
    const v = video.current as PipVideo | null;
    if (!b) return;
    if (document.fullscreenElement) void document.exitFullscreen().catch(() => {});
    else if (b.requestFullscreen) void b.requestFullscreen().catch(() => v?.webkitEnterFullscreen?.());
    else v?.webkitEnterFullscreen?.();
  }, []);

  const togglePip = useCallback(() => {
    const v = video.current as PipVideo | null;
    if (!v) return;
    if (document.pictureInPictureElement === v) {
      void document.exitPictureInPicture().catch(() => {});
    } else if (typeof v.requestPictureInPicture === "function" && document.pictureInPictureEnabled) {
      void v.requestPictureInPicture().catch(() => {});
    } else if (typeof v.webkitSetPresentationMode === "function") {
      v.webkitSetPresentationMode(v.webkitPresentationMode === "picture-in-picture" ? "inline" : "picture-in-picture");
    }
  }, []);

  const chooseSub = (id: string | null) => {
    subChosen.current = true;
    if (id) lastSub.current = id;
    setSub(id);
    const c = ctl.current;
    if (c?.choice.burn) {
      pendingSay.current = id ? t("player.subtitles.on", { track: labelOf(id) }) : t("player.subtitles.none");
      void c.change({ burn: null });
    } else {
      announce(id ? t("player.subtitles.on", { track: labelOf(id) }) : t("player.subtitles.none"));
    }
  };

  const chooseBurn = (id: string) => {
    subChosen.current = true;
    setSub(null);
    pendingSay.current = t("player.subtitles.on", { track: labelOf(id) });
    void ctl.current?.change({ burn: id });
  };

  const chooseAudio = (index: number) => {
    const track = out?.tracks.audio.find((a) => a.index === index);
    pendingSay.current = track ? t("player.audio.changed", { track: audioLabel(track, locale(), words()) }) : null;
    void ctl.current?.change({ audio: index });
  };

  const chooseQuality = (q: Quality) => {
    pendingSay.current = t("player.quality.changed", { quality: qualityName(q) });
    void ctl.current?.change({ quality: q });
  };

  function labelOf(id: string): string {
    const s = subs.find((x) => x.id === id);
    if (s) return subtitleLabel(s, locale(), words());
    return t("player.subtitles.burnForced");
  }

  function burnNowKey(): boolean {
    return !!ctl.current?.choice.burn;
  }

  const cancelCard = () => setCard("cancelled");

  const escape = () => {
    if (document.fullscreenElement) {
      void document.exitFullscreen().catch(() => {});
      return;
    }
    if (card === "shown") {
      cancelCard();
      return;
    }
    if (info) {
      setInfo(false);
      return;
    }
    latest.current.onBack?.();
  };

  const chapters = out?.chapters ?? [];
  const audioTracks = out?.tracks.audio ?? [];

  const run = (action: PlayerAction, e: KeyboardEvent) => {
    const v = video.current;
    if (!v) return;
    wake();
    switch (action) {
      case "play":
        toggle();
        break;
      case "back10":
        seek(seekBy(position(), -10, duration));
        break;
      case "forward10":
        seek(seekBy(position(), 10, duration));
        break;
      case "back5":
        seek(seekBy(position(), -5, duration));
        break;
      case "forward5":
        seek(seekBy(position(), 5, duration));
        break;
      case "volumeUp":
        setVol((s) => ({ volume: volumeStep(s.volume, 1), muted: false }));
        break;
      case "volumeDown":
        setVol((s) => ({ ...s, volume: volumeStep(s.volume, -1) }));
        break;
      case "mute":
        setVol((s) => ({ ...s, muted: !s.muted }));
        break;
      case "fullscreen":
        toggleFull();
        break;
      case "subtitles": {
        const to = toggleSubtitle(sub ?? (ctl.current?.choice.burn || null), lastSub.current, subs);
        const s = to ? subs.find((x) => x.id === to) : null;
        if (s?.state === "burn") chooseBurn(s.id);
        else chooseSub(to);
        break;
      }
      case "subEarlier":
        shiftSub(-SUB_STEP_MS);
        break;
      case "subLater":
        shiftSub(SUB_STEP_MS);
        break;
      case "audio": {
        const to = nextAudio(audioTracks, ctl.current?.choice.audio);
        if (to !== null) chooseAudio(to);
        break;
      }
      case "pip":
        togglePip();
        break;
      case "prevChapter":
      case "nextChapter": {
        const to = chapterTarget(
          chapters.map((c) => c.start_ms / 1000),
          position(),
          action === "nextChapter" ? 1 : -1,
        );
        if (to !== null) seek(to);
        break;
      }
      case "percent": {
        const d = digitOf(e);
        if (d !== null) seek(percentTime(d, duration));
        break;
      }
      case "begin":
        seek(0);
        break;
      case "end":
        seek(Math.max(0, duration - 0.5));
        break;
      case "next":
        if (next) go(next.nodeId);
        break;
      case "info":
        setInfo((x) => !x);
        break;
      case "upscale":
        chooseSharp(!sharpWanted);
        break;
      case "slower":
      case "faster": {
        const r = stepSpeed(speed, action === "faster" ? 1 : -1);
        setSpeed(r);
        announce(t("player.speed.changed", { speed: speedLabel(r, locale()) }));
        break;
      }
      case "escape":
        escape();
        break;
    }
  };

  const can = (action: PlayerAction): boolean => {
    switch (action) {
      case "next":
        return !!next;
      case "audio":
        return audioTracks.length > 1;
      case "subtitles":
        return subs.length > 0;
      case "subEarlier":
      case "subLater":
        return !!sub && !burnNowKey();
      case "pip":
        return pipAvailable(video.current);
      case "prevChapter":
      case "nextChapter":
        return chapters.length > 0;
      default:
        return true;
    }
  };

  useScope("player", where === "watch");
  useShortcuts(
    bindings(where, { run, can, label: (a) => t(`player.keys.${a}`) }),
    { scope: scopeFor(where), enabled: phase !== "stopped" },
  );

  // --- de Media Session (titel, serie, hoes; spelen, pauze, zoeken, vorige en volgende) ---
  const { title, artist, poster, prev } = props;
  useEffect(() => {
    const ms = navigator.mediaSession;
    if (!ms || typeof MediaMetadata === "undefined") return;
    try {
      ms.metadata = new MediaMetadata({
        title,
        artist: artist ?? "",
        artwork: poster ? [{ src: new URL(poster, location.href).href }] : [],
      });
    } catch {
      // een oude browser
    }
    const set = (a: MediaSessionAction, fn: MediaSessionActionHandler | null) => {
      try {
        ms.setActionHandler(a, fn);
      } catch {
        // deze actie kent de browser niet
      }
    };
    const v = video.current;
    set("play", () => {
      want.current = true;
      void v?.play().catch(() => {});
    });
    set("pause", () => v?.pause());
    set("seekbackward", (d) => seek(seekBy(position(), -(d.seekOffset ?? 10), duration)));
    set("seekforward", (d) => seek(seekBy(position(), d.seekOffset ?? 10, duration)));
    set("seekto", (d) => {
      if (typeof d.seekTime === "number") seek(d.seekTime);
    });
    set("previoustrack", prev ? () => go(prev) : null);
    set("nexttrack", next ? () => go(next.nodeId) : null);
    // Beeld-in-beeld vanzelf als de kijker het tabblad of de app verlaat terwijl er gespeeld
    // wordt (backlog 18): Chrome roept deze actie dan zelf aan (automatic picture-in-picture)
    const pip = v as PipVideo | null;
    set(
      "enterpictureinpicture" as MediaSessionAction,
      pipAvailable(pip) && typeof pip?.requestPictureInPicture === "function"
        ? () => void pip.requestPictureInPicture().catch(() => {})
        : null,
    );
    return () => {
      for (const a of [
        "play",
        "pause",
        "seekbackward",
        "seekforward",
        "seekto",
        "previoustrack",
        "nexttrack",
        "enterpictureinpicture" as MediaSessionAction,
      ] as const) {
        set(a, null);
      }
      ms.metadata = null;
    };
    // position() en duration lezen de handlers op het moment zelf
  }, [title, artist, poster, prev, next, go, seek]);

  // De stand in de melding en op het vergrendelscherm: tijdbalk en spelen/pauze (backlog 7)
  const second = Math.floor(time);
  useEffect(() => {
    if (sleepAt === null || Date.now() < sleepAt) return;
    video.current?.pause();
    setSleep("off");
    setSleepAt(null);
    announce(t("player.sleep.done"));
  }, [second, sleepAt, announce]);
  useEffect(() => {
    const ms = typeof navigator !== "undefined" ? navigator.mediaSession : undefined;
    publishState(ms, paused, positionState(duration, position(), video.current?.playbackRate ?? 1));
    // position() leest de stand op het moment zelf; elke seconde is genoeg
  }, [paused, duration, second]);
  useEffect(
    () => () => {
      const ms = typeof navigator !== "undefined" ? navigator.mediaSession : undefined;
      if (ms) ms.playbackState = "none";
    },
    [],
  );

  // Dubbeltik links/rechts = 10 s terug/vooruit op een aanraakscherm (backlog 9)
  const [tapHint, setTapHint] = useState<{ zone: Zone; total: number; n: number } | null>(null);
  const tapHintTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const lastPointer = useRef<string>("mouse");
  const tapAct = useRef<(a: TapAction) => void>(() => {});
  tapAct.current = (a) => {
    if (a.kind === "single") {
      if (!tapShowedControls.current) toggle();
      tapShowedControls.current = false;
    }
    else if (a.kind === "full") toggleFull();
    else {
      seek(seekBy(position(), a.by, duration));
      setTapHint((h) => ({
        zone: a.zone,
        total: h && h.zone === a.zone ? h.total + Math.abs(a.by) : Math.abs(a.by),
        n: (h?.n ?? 0) + 1,
      }));
      if (tapHintTimer.current) clearTimeout(tapHintTimer.current);
      tapHintTimer.current = setTimeout(() => setTapHint(null), 800);
    }
  };
  const taps = useRef<Taps | null>(null);
  taps.current ??= new Taps((a) => tapAct.current(a));
  useEffect(
    () => () => {
      taps.current?.cancel();
      if (tapHintTimer.current) clearTimeout(tapHintTimer.current);
    },
    [],
  );
  // Waren de knoppen weg bij het neerzetten van de vinger? Dan toont één tik alleen de knoppen
  // (backlog 13); de knoppen komen via wake() op de doos, die na deze handler loopt.
  const tapShowedControls = useRef(false);
  // Lang drukken = 2× zolang de vinger blijft (backlog 15); de gekozen snelheid blijft staan
  const [holding, setHolding] = useState(false);
  const speedNow = useRef(speed);
  speedNow.current = speed;
  const press = useRef<LongPress | null>(null);
  press.current ??= new LongPress(
    () => {
      const v = video.current;
      if (!v || v.paused) return;
      v.playbackRate = HOLD_RATE;
      setHolding(true);
    },
    () => {
      const v = video.current;
      if (v) v.playbackRate = speedNow.current;
      setHolding(false);
    },
  );
  useEffect(() => () => press.current?.cancel(), []);
  const onPictureDown = (e: ReactPointerEvent<HTMLElement>) => {
    if (e.pointerType === "mouse") return;
    tapShowedControls.current = idle && !paused;
    press.current?.down(e.clientX, e.clientY);
  };
  const onPictureMove = (e: ReactPointerEvent<HTMLElement>) => {
    if (e.pointerType !== "mouse") press.current?.move(e.clientX, e.clientY);
  };
  const onPictureCancel = () => press.current?.cancel();
  const onPictureUp = (e: ReactPointerEvent<HTMLElement>) => {
    lastPointer.current = e.pointerType;
    if (e.pointerType === "mouse") return;
    if (press.current?.up()) return; // een lange druk is geen tik
    const r = e.currentTarget.getBoundingClientRect();
    taps.current?.tap(e.clientX - r.left, r.width, e.timeStamp);
  };
  // De muis: klik en dubbelklik zoals altijd; aanraken loopt via onPictureUp
  const onPictureClick = () => {
    if (lastPointer.current === "mouse") toggle();
  };
  const onPictureDouble = () => {
    if (lastPointer.current === "mouse") toggleFull();
  };

  // --- tekenen ---
  const v = video.current;
  const buffered = v && duration > 0 ? spans(v.buffered) : [];
  const loc = locale();
  const w = useMemo(words, [loc]);
  const choice = ctl.current?.choice ?? {};
  const burnNow = choice.burn ?? null;
  const qualityNow: Quality = choice.quality ?? "auto";
  const showControls = !idle || paused || menu !== null || phase !== "ready";
  const busy = phase === "loading" || (waiting && !paused) || (ctl.current?.busy ?? false);

  const subChoices: MenuChoice[] = [
    { key: "off", label: t("player.subtitles.off"), checked: !sub && !burnNow, select: () => chooseSub(null) },
    ...subs
      .filter((s) => s.state !== "failed")
      .map<MenuChoice>((s) =>
        s.state === "burn"
          ? { key: s.id, label: subtitleLabel(s, loc, w), checked: burnNow === s.id, select: () => chooseBurn(s.id) }
          : { key: s.id, label: subtitleLabel(s, loc, w), checked: sub === s.id && !burnNow, select: () => chooseSub(s.id) },
      ),
  ];
  if (sub && !burnNow) {
    subChoices.push(
      {
        key: "earlier",
        label: t("player.subtitles.earlier", { offset: offsetText(-SUB_MENU_STEP_MS, loc) }),
        hint: offsetNow ? t("player.subtitles.offsetNow", { offset: offsetText(offsetNow, loc) }) : undefined,
        checked: false,
        select: () => shiftSub(-SUB_MENU_STEP_MS),
      },
      {
        key: "later",
        label: t("player.subtitles.later", { offset: offsetText(SUB_MENU_STEP_MS, loc) }),
        checked: false,
        select: () => shiftSub(SUB_MENU_STEP_MS),
      },
    );
    subChoices.push(
      {
        key: "size",
        label: t("player.subtitles.size", { size: t(`player.subtitles.sizes.${subStyle.size}`) }),
        checked: false,
        select: () => changeSubStyle({ ...subStyle, size: nextOf(SUB_SIZES, subStyle.size) }),
      },
      {
        key: "back",
        label: t("player.subtitles.back", { back: t(`player.subtitles.backs.${subStyle.back}`) }),
        checked: false,
        select: () => changeSubStyle({ ...subStyle, back: nextOf(SUB_BACKS, subStyle.back) }),
      },
    );
    if (offsetNow) {
      subChoices.push({
        key: "reset",
        label: t("player.subtitles.resetOffset"),
        checked: false,
        select: () => shiftSub(-offsetNow),
      });
    }
  }
  const prefOn = subPref !== null && subPref !== "off";
  subChoices.push({
    key: "default-lang",
    label: t("player.subtitles.always", {
      lang: languageName(prefOn && subPref ? subPref : "nl", loc) ?? "nl",
      state: t(prefOn ? "player.subtitles.alwaysOn" : "player.subtitles.alwaysOff"),
    }),
    hint: t("player.subtitles.alwaysHint"),
    checked: false,
    select: toggleSubPref,
  });
  const forced = out?.forced_available;
  if (forced && !subs.some((s) => s.id === forced)) {
    subChoices.push({
      key: forced,
      label: t("player.subtitles.burnForced"),
      checked: burnNow === forced,
      select: () => chooseBurn(forced),
    });
  }
  const audioChoices: MenuChoice[] = audioTracks.map((a) => ({
    key: String(a.index),
    label: audioLabel(a, loc, w),
    checked: audioNow?.index === a.index,
    select: () => chooseAudio(a.index),
  }));
  const qualityChoices: MenuChoice[] = (out?.quality.options ?? []).map((q) => ({
    key: String(q),
    label:
      q === "auto" && qualityNow === "auto" && v?.videoHeight
        ? `${qualityName("auto")} (${t("player.quality.height", { height: v.videoHeight })})`
        : qualityName(q),
    checked: q === qualityNow,
    select: () => chooseQuality(q),
  }));

  if (where === "watch") {
    qualityChoices.push(
      {
        key: "upscale-on",
        label: t("player.upscale.choiceOn"),
        hint: sharpBroken ? t("player.upscale.unavailable") : sharpOn ? t("player.upscale.active") : undefined,
        checked: sharpWanted,
        select: () => chooseSharp(true),
      },
      {
        key: "upscale-off",
        label: t("player.upscale.choiceOff"),
        checked: !sharpWanted,
        select: () => chooseSharp(false),
      },
    );
  }

  const speedChoices: MenuChoice[] = SPEEDS.map((r) => ({
    key: String(r),
    label: r === 1 ? t("player.speed.normal") : speedLabel(r, loc),
    checked: r === speed,
    select: () => {
      setSpeed(r);
      announce(t("player.speed.changed", { speed: speedLabel(r, loc) }));
    },
  }));

  const sleepChoices: MenuChoice[] = SLEEP_CHOICES.filter((c) => c !== "episode" || (next && !next.part)).map((c) => ({
    key: String(c),
    label:
      c === "off" ? t("player.sleep.off") : c === "episode" ? t("player.sleep.episode") : t("player.sleep.minutes", { n: c }),
    hint:
      c === sleep && sleepAt !== null ? t("player.sleep.left", { n: minutesLeft(sleepAt, Date.now()) }) : undefined,
    checked: c === sleep,
    select: () => {
      setSleep(c);
      setSleepAt(sleepDeadline(c, Date.now()));
      announce(c === "off" ? t("player.sleep.off") : t("player.sleep.set"));
    },
  }));

  const button = (icon: PlayerIconName, label: string, onClick: () => void, extra: Record<string, unknown> = {}) => (
    <button type="button" className="player-button" aria-label={label} title={label} onClick={onClick} {...extra}>
      <PIcon name={icon} />
    </button>
  );

  const menuButton = (kind: MenuKind, icon: PlayerIconName, label: string) => (
    <button
      ref={menuButtons[kind]}
      type="button"
      className="player-button"
      aria-label={label}
      title={label}
      aria-haspopup="menu"
      aria-expanded={menu === kind}
      aria-controls={menu === kind ? `player-menu-${kind}` : undefined}
      onClick={() => setMenu((m) => (m === kind ? null : kind))}
    >
      <PIcon name={icon} />
    </button>
  );

  // Downloaden bij een fout (Keuze 46): een link van fase 3, zoals de viewer
  async function download() {
    setDownloadError(null);
    try {
      const a = document.createElement("a");
      a.href = await api.downloadUrl(nodeId);
      a.download = "";
      a.rel = "noopener";
      document.body.appendChild(a);
      a.click();
      a.remove();
    } catch (e) {
      setDownloadError(errorText(e));
    }
  }

  let overlay: JSX.Element | null = null;
  if (phase === "stopped" && stopReason) {
    overlay = (
      <div className="player-overlay" role="alert">
        <p>{t(`player.stopped.${stopReason}`)}</p>
      </div>
    );
  } else if (phase === "failed" && failure) {
    const err = failure.e as { code?: string; params?: { can_raw?: boolean } };
    // Keuze 46: kan de server het nu niet omzetten, dan die zin en Downloaden (integratie, punt 7)
    const offer = failure.unreachable || failure.loop ? null : failureOffer(failure.e);
    const text = failure.unreachable
      ? t("player.errors.unreachable")
      : failure.loop
        ? t("player.errors.loop")
        : offer?.cannotConvert
          ? t("player.errors.cannotConvert")
          : err?.code === "media_decode"
            ? t("player.errors.decode")
            : errorText(failure.e);
    overlay = (
      <div className="player-overlay" role="alert">
        <p>{text}</p>
        {downloadError && <p>{downloadError}</p>}
        <div className="player-overlay-actions">
          {err?.code === "media_hdr" && err.params?.can_raw && (
            <button type="button" className="btn" onClick={() => void ctl.current?.again({ hdr: "raw" })}>
              {t("player.errors.hdrRaw")}
            </button>
          )}
          {offer?.download && (
            <button type="button" className="btn" data-player="download" onClick={() => void download()}>
              {t("player.errors.download")}
            </button>
          )}
          <button type="button" className="btn" data-player="diag" onClick={() => setInfo(true)}>
            {t("player.diag.open")}
          </button>
          <button
            type="button"
            className="btn primary"
            onClick={() => {
              setPhase("loading");
              setFailure(null);
              void ctl.current?.again();
            }}
          >
            {t("player.errors.retry")}
          </button>
        </div>
      </div>
    );
  }

  const noticeText =
    notice?.kind === "reconnecting"
      ? t("player.notices.reconnecting")
      : notice?.kind === "busy"
        ? t("player.notices.busy", { message: errorText(notice.error) })
        : selectedState === "pending"
          ? t("player.subtitles.pending")
          : null;

  const reasons = out?.reasons ?? [];
  // Afspeeldiagnose (i-knop): ook na een mislukte start (dan is er geen out, wel de laatste play)
  const c = ctl.current;
  const diagLines = info
    ? diagRows(
        {
          out: c?.lastPlay ?? out,
          kind: c?.lastKind ?? null,
          profile: c?.measuredProfile ?? null,
          mediaError: c?.mediaError ?? null,
          error: failure?.e ?? c?.lastError ?? null,
          picture: v ? { width: v.videoWidth, height: v.videoHeight } : null,
          fellBack: c?.fellBack ?? false,
          ttffMs: c?.ttffMs ?? null,
          missing: c?.missing ?? null,
        },
        browserDiagEnv(v),
      )
    : [];
  async function copyDiag() {
    const text = diagText(diagLines, (k) => t(`player.diag.${k}`));
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
    } catch {
      // Geen klembord (http zonder https): de tekst staat in het paneel
    }
  }

  return (
    <div
      ref={box}
      tabIndex={-1}
      className={`player player-${where}${showControls ? "" : " player-idle"}${full ? " player-full" : ""}`}
      data-sub-size={subStyle.size}
      data-sub-back={subStyle.back}
      data-state={phase}
      data-mode={out?.mode}
      role="region"
      aria-label={t("player.label")}
      onPointerMove={wake}
      onPointerDown={wake}
    >
      <video
        ref={video}
        className="player-video"
        playsInline
        preload="auto"
        // Safari en een geïnstalleerde app: beeld-in-beeld vanzelf bij het verlaten (backlog 18)
        {...{ autopictureinpicture: "" }}
        poster={props.poster ?? undefined}
        onClick={onPictureClick}
        onDoubleClick={onPictureDouble}
        onPointerDown={onPictureDown}
        onPointerMove={onPictureMove}
        onPointerCancel={onPictureCancel}
        onContextMenu={(e) => {
          if (lastPointer.current !== "mouse" || holding) e.preventDefault();
        }}
        onPointerUp={onPictureUp}
      >
        {sid &&
          texts
            .filter((s) => vttOf(s.id) === "ready")
            .map((s) => (
              <track
                key={`${sid}:${s.id}`}
                data-id={s.id}
                kind="subtitles"
                src={streamUrl(sid, `subs/${s.id}.vtt`)}
                srcLang={srclang(s.lang) || undefined}
                label={subtitleLabel(s, loc, w)}
                onError={() => onTrackError(s.id)}
              />
            ))}
      </video>
      <canvas
        ref={canvas}
        className={`player-canvas${sharpOn ? " player-canvas-on" : ""}`}
        aria-hidden
        onClick={onPictureClick}
        onDoubleClick={onPictureDouble}
        onPointerDown={onPictureDown}
        onPointerMove={onPictureMove}
        onPointerCancel={onPictureCancel}
        onContextMenu={(e) => {
          if (lastPointer.current !== "mouse" || holding) e.preventDefault();
        }}
        onPointerUp={onPictureUp}
      />
      <div ref={cueBox} className="player-cues" hidden={!sharpOn || !sub} aria-hidden />
      {holding && (
        <div className="player-holdhint" aria-hidden>
          {speedLabel(HOLD_RATE, loc)}
        </div>
      )}
      {tapHint && (
        <div key={tapHint.n} className="player-taphint" data-zone={tapHint.zone} aria-hidden>
          {(tapHint.zone === "left" ? "−" : "+") + t("player.info.seconds", { n: tapHint.total })}
        </div>
      )}

      {where === "watch" && (
        <div className="player-top">
          {button("chevron-left", t("player.back"), () => latest.current.onBack?.())}
          <h1 className="player-title" tabIndex={-1} data-page-title="">
            {props.title}
          </h1>
        </div>
      )}

      {busy && !overlay && (
        <div className="player-busy">
          <Spinner label={t("player.loading")} />
        </div>
      )}

      {paused && phase === "ready" && !busy && !overlay && (
        <button type="button" className="player-big-play" aria-label={t("player.play")} onClick={toggle}>
          <PIcon name="play" />
        </button>
      )}

      {overlay}

      {noticeText && !overlay && (
        <p className="player-notice" role="status">
          {noticeText}
        </p>
      )}

      {skipTo !== null && (
        <button type="button" className="btn player-skip-intro" data-skip-intro="" onClick={() => seek(skipTo)}>
          {t("player.skipIntro")}
        </button>
      )}

      {card === "shown" && next && (
        <section className="player-next" aria-label={next.part ? t("player.next.part") : t("player.next.title")}>
          <p className="player-next-head">{t("player.next.title")}</p>
          <p className="player-next-name">
            {next.tag && <span className="player-next-tag">{next.tag} · </span>}
            {next.title}
          </p>
          {goOn && !paused && <p className="player-next-count">{t("player.next.in", { n: count })}</p>}
          <div className="player-next-actions">
            <button type="button" className="btn primary" onClick={() => go(next.nodeId)}>
              {t("player.next.now")}
            </button>
            <button type="button" className="btn" onClick={cancelCard}>
              {t("player.next.cancel")}
            </button>
          </div>
          <label className="player-next-auto">
            <input
              type="checkbox"
              checked={autoNext}
              onChange={(e) => {
                setAutoNext(e.target.checked);
                writeStore(AUTONEXT_KEY, e.target.checked);
              }}
            />
            {t("player.next.auto")}
          </label>
        </section>
      )}

      {info && (
        <section className="player-info" aria-label={t("player.info.title")} data-player-info="">
          <div className="player-info-head">
            <h2>{t("player.info.title")}</h2>
            {button("close", t("player.info.close"), () => setInfo(false))}
          </div>
          {out && (
          <dl>
            <dt>{t("player.info.mode")}</dt>
            <dd>{t(`player.info.modes.${out.mode}`)}</dd>
            <dt>{t("player.info.reasons")}</dt>
            <dd>
              {reasons.length ? (
                <ul>
                  {reasons.map((r) => (
                    <li key={r}>{t(`player.reasons.${r}`)}</li>
                  ))}
                </ul>
              ) : (
                t("player.info.direct")
              )}
            </dd>
            <dt>{t("player.info.format")}</dt>
            <dd className="player-mono">{out.mime}</dd>
            {v && v.videoHeight > 0 && (
              <>
                <dt>{t("player.info.picture")}</dt>
                <dd>{`${v.videoWidth}×${v.videoHeight}`}</dd>
              </>
            )}
            <dt>{t("player.info.buffer")}</dt>
            <dd>{t("player.info.seconds", { n: Math.round(ctl.current?.ahead() ?? 0) })}</dd>
          </dl>
          )}
          <h3 className="player-diag-head">{t("player.diag.title")}</h3>
          <dl className="player-diag">
            {diagLines.map(([k, value]) => (
              <Fragment key={k}>
                <dt>{t(`player.diag.${k}`)}</dt>
                <dd className="player-mono" data-diag={k}>
                  {value}
                </dd>
              </Fragment>
            ))}
          </dl>
          <button type="button" className="btn" data-player="diag-copy" onClick={() => void copyDiag()}>
            {copied ? t("player.diag.copied") : t("player.diag.copy")}
          </button>
        </section>
      )}

      <div className={`player-controls${showControls || scrubbing ? "" : " hidden"}`}>
        <Seekbar
          time={time}
          duration={duration}
          buffered={buffered}
          chapters={chapters}
          cues={cues}
          onSeek={seek}
          onScrub={setScrubbing}
        />
        <div className="player-bar">
          {button(paused ? "play" : "pause", paused ? t("player.play") : t("player.pause"), toggle)}
          {button("restore", t("player.back10"), () => seek(seekBy(position(), -10, duration)))}
          {button("rotate", t("player.forward10"), () => seek(seekBy(position(), 10, duration)))}
          {button(vol.muted || vol.volume === 0 ? "muted" : "volume", vol.muted ? t("player.unmute") : t("player.mute"), () =>
            setVol((s) => ({ ...s, muted: !s.muted })),
          )}
          <input
            type="range"
            className="player-volume"
            min={0}
            max={1}
            step={0.05}
            value={vol.muted ? 0 : vol.volume}
            aria-label={t("player.volume")}
            aria-valuetext={`${Math.round((vol.muted ? 0 : vol.volume) * 100)} %`}
            onChange={(e) => setVol({ volume: Number(e.target.value), muted: false })}
          />
          <span className="player-time">{t("player.time", { time: clock(time), duration: clock(duration) })}</span>
          <span className="player-spacer" />
          {subs.length > 0 && menuButton("subtitles", "cc", t("player.subtitles.label"))}
          {audioTracks.length > 1 && menuButton("audio", "speech", t("player.audio.label"))}
          {((out?.quality.options.length ?? 0) > 1 || where === "watch") &&
            menuButton("quality", "settings", t("player.quality.label"))}
          <button
            ref={menuButtons.speed}
            type="button"
            className="player-button player-speed"
            aria-label={t("player.speed.label")}
            title={t("player.speed.label")}
            aria-haspopup="menu"
            aria-expanded={menu === "speed"}
            aria-controls={menu === "speed" ? "player-menu-speed" : undefined}
            onClick={() => setMenu((m) => (m === "speed" ? null : "speed"))}
            data-player="speed"
          >
            {speedLabel(speed, loc)}
          </button>
          {where === "watch" && menuButton("sleep", "moon", t("player.sleep.label"))}
          {button("info", t("player.info.title"), () => setInfo((x) => !x), { "aria-pressed": info })}
          {castButton(ctl.current?.lastKind ?? null, remoteOf(v), castAvail) &&
            button("cast", castState === "connected" ? t("player.cast.connected") : t("player.cast.label"), cast, {
              "aria-pressed": castState !== "disconnected",
              "data-player": "cast",
            })}
          {pipAvailable(v as PipVideo | null) && button("pip", t("player.pip"), togglePip)}
          {button(full ? "unfull" : "fullscreen", full ? t("player.exitFullscreen") : t("player.fullscreen"), toggleFull)}
        </div>
        {menu && (
          <PlayerMenu
            id={`player-menu-${menu}`}
            label={t(`player.${menu}.label`)}
            choices={
              menu === "subtitles"
                ? subChoices
                : menu === "audio"
                  ? audioChoices
                  : menu === "speed"
                    ? speedChoices
                    : menu === "sleep"
                      ? sleepChoices
                      : qualityChoices
            }
            anchor={menuButtons[menu]}
            onClose={() => setMenu(null)}
          />
        )}
      </div>

      <div className="sr-only" role="status" aria-live="polite">
        {say}
      </div>
    </div>
  );
}

