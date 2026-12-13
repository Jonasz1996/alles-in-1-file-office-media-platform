// /camera (plugin camera, docs/camera.md): live beeld van alle camera's, en per camera een
// tijdlijn van een dag met opnames (grijs), bewegingen (rood) en vastgezette stukken (blauw). Klik
// in de tijdlijn of op een beweging om af te spelen; na een stuk speelt het volgende. Daaronder de
// opnames van die dag om te downloaden, naar Bestanden te kopiëren, vast te zetten of te
// verwijderen, en alle dagen (Recordings.tsx, Jonas 8-12). De beheerder voegt camera's toe met
// "Camera's beheren" (eigen chunk, CameraAdmin.tsx).

import { type JSX, type MouseEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useCurrentUser } from "../currentUser";
import { errorText, fmt, t } from "../i18n";
import type { RouteProps } from "../router";
import { useQueryParam } from "../router";
import { Button } from "../ui/Button";
import { EmptyState } from "../ui/EmptyState";
import { PageTitle } from "../ui/PageTitle";
import { Skeleton } from "../ui/Spinner";
import { toast } from "../ui/toast";
import {
  type Camera,
  type CameraList,
  cameras as listCameras,
  dayRange,
  eventImageUrl,
  liveUrl,
  type MotionEvent,
  seek,
  segmentUrl,
  span,
  type Timeline,
  timeline as loadTimeline,
} from "./api";
import { Recordings } from "./Recordings";
import "./camera.css";

const LIVE_MS = 1000;
const GRID_MS = 3000;

/** Elke `ms` een nieuw getal, alleen zolang het tabblad zichtbaar is. */
function useTick(ms: number): number {
  const [tick, setTick] = useState(() => Date.now());
  useEffect(() => {
    const id = window.setInterval(() => {
      if (document.visibilityState === "visible") setTick(Date.now());
    }, ms);
    return () => window.clearInterval(id);
  }, [ms]);
  return tick;
}

function LiveImage({ list, cam, ms, className }: { list: CameraList; cam: Camera; ms: number; className?: string }): JSX.Element {
  const tick = useTick(ms);
  // Het vorige beeld blijft staan tot het nieuwe binnen is: geen geflikker
  const [shown, setShown] = useState<string | null>(null);
  const [broken, setBroken] = useState(false);
  const next = liveUrl(list.key, cam.id, Math.floor(tick / ms));
  useEffect(() => {
    let live = true;
    const img = new Image();
    img.onload = () => {
      if (!live) return;
      setShown(next);
      setBroken(false);
    };
    img.onerror = () => live && setBroken(true);
    img.src = next;
    return () => {
      live = false;
    };
  }, [next]);
  return (
    <span className={`camera-live ${className ?? ""}`}>
      {shown ? <img src={shown} alt={t("camera.liveOf", { name: cam.name })} /> : <span className="muted">{t("camera.noImage")}</span>}
      {broken && shown && <span className="camera-badge warn">{t("camera.stale")}</span>}
    </span>
  );
}

function Badges({ cam }: { cam: Camera }): JSX.Element {
  return (
    <span className="camera-badges">
      {cam.offline && (
        <span className="camera-badge offline">
          {cam.offline_since ? t("camera.offlineSince", { when: fmt.dateTime(cam.offline_since * 1000) }) : t("camera.offline")}
        </span>
      )}
      {cam.recording && <span className="camera-badge rec">{t("camera.rec")}</span>}
      {cam.motion && <span className="camera-badge motion">{t("camera.motion")}</span>}
    </span>
  );
}

function Grid({ list, onOpen }: { list: CameraList; onOpen: (id: string) => void }): JSX.Element {
  return (
    <ul className="camera-grid">
      {list.cameras.map((c) => (
        <li key={c.id}>
          <button type="button" className="camera-card" onClick={() => onOpen(c.id)}>
            <LiveImage list={list} cam={c} ms={GRID_MS} />
            <span className="camera-name">
              {c.name} <Badges cam={c} />
            </span>
          </button>
        </li>
      ))}
    </ul>
  );
}

function hours(): number[] {
  return Array.from({ length: 25 }, (_, i) => i);
}

function TimelineBar({
  from,
  to,
  data,
  at,
  onPick,
}: {
  from: number;
  to: number;
  data: Timeline;
  at: number | null;
  onPick: (t: number) => void;
}): JSX.Element {
  const click = (e: MouseEvent<HTMLDivElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    onPick(from + ((e.clientX - r.left) / r.width) * (to - from));
  };
  const head = at !== null ? span(at, at + 1, from, to) : null;
  return (
    <div className="camera-timeline">
      {/* biome-ignore lint/a11y/useKeyWithClickEvents: de lijst met bewegingen eronder is de toegankelijke weg */}
      <div className="camera-bar" onClick={click} role="presentation">
        {data.segments.map((s) => {
          const p = span(s.start, s.end, from, to);
          return p && <span key={s.name} className="camera-seg" style={{ left: `${p.left}%`, width: `${p.width}%` }} />;
        })}
        {data.events.map((ev) => {
          const p = span(ev.start, Math.max(ev.end, ev.start + 1), from, to);
          return p && <span key={ev.id} className="camera-ev" style={{ left: `${p.left}%`, width: `${p.width}%` }} />;
        })}
        {(data.pins ?? []).map((pin) => {
          const p = span(pin.start, pin.end, from, to);
          const style = p && { left: `${p.left}%`, width: `${p.width}%` };
          return style && <span key={`pin-${pin.id}`} className="camera-pin" style={style} />;
        })}
        {head && <span className="camera-head" style={{ left: `${head.left}%` }} />}
      </div>
      <div className="camera-hours" aria-hidden="true">
        {hours()
          .filter((h) => h % 3 === 0)
          .map((h) => (
            <span key={h} style={{ left: `${(h / 24) * 100}%` }}>
              {String(h).padStart(2, "0")}
            </span>
          ))}
      </div>
    </div>
  );
}

function Player({
  list,
  cam,
  data,
  start,
  onTime,
}: {
  list: CameraList;
  cam: Camera;
  data: Timeline;
  start: { index: number; offset: number };
  onTime: (t: number) => void;
}): JSX.Element {
  const ref = useRef<HTMLVideoElement>(null);
  const [pos, setPos] = useState(start);
  useEffect(() => setPos(start), [start]);
  const s = data.segments[pos.index];
  useEffect(() => {
    const v = ref.current;
    if (!v || !s) return;
    const go = () => {
      v.currentTime = pos.offset;
      void v.play().catch(() => {});
    };
    if (v.readyState >= 1) go();
    else v.addEventListener("loadedmetadata", go, { once: true });
  }, [s, pos]);
  if (!s) return <p className="muted">{t("camera.noRecording")}</p>;
  return (
    <video
      ref={ref}
      className="camera-video"
      src={segmentUrl(list.key, cam.id, s)}
      controls
      muted
      playsInline
      onTimeUpdate={(e) => onTime(s.start + e.currentTarget.currentTime)}
      onEnded={() => {
        if (pos.index + 1 < data.segments.length) setPos({ index: pos.index + 1, offset: 0 });
      }}
    />
  );
}

function Events({ list, cam, events, onPlay }: { list: CameraList; cam: Camera; events: MotionEvent[]; onPlay: (t: number) => void }): JSX.Element {
  if (events.length === 0) return <p className="muted">{t("camera.noEvents")}</p>;
  return (
    <ul className="camera-events">
      {[...events].reverse().map((ev) => (
        <li key={ev.id}>
          <button type="button" onClick={() => onPlay(ev.start - 3)}>
            <img src={eventImageUrl(list.key, cam.id, ev.id)} alt="" loading="lazy" />
            <span>
              {fmt.time(ev.start * 1000)}
              <span className="muted"> · {t("camera.seconds", { n: Math.max(1, Math.round(ev.end - ev.start)) })}</span>
            </span>
          </button>
        </li>
      ))}
    </ul>
  );
}

function CameraView({
  list,
  cam,
  at: initial,
  admin,
}: {
  list: CameraList;
  cam: Camera;
  at: number | null;
  admin: boolean;
}): JSX.Element {
  const [day, setDay] = useState(() => dayRange(initial ?? Date.now() / 1000));
  const stage = useRef<HTMLDivElement>(null);
  const [data, setData] = useState<Timeline | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [play, setPlay] = useState<{ index: number; offset: number } | null>(null);
  const [now, setNow] = useState<number | null>(null);
  const wanted = useRef<number | null>(initial);
  const [from, to] = day;
  const today = dayRange(Date.now() / 1000)[0] === from;

  const load = useCallback(() => {
    loadTimeline(cam.id, from, to).then(
      (d) => {
        setData(d);
        setError(null);
        if (wanted.current !== null) {
          setPlay(seek(d.segments, wanted.current));
          wanted.current = null;
        }
      },
      (e: unknown) => setError(errorText(e)),
    );
  }, [cam.id, from, to]);

  useEffect(() => {
    setData(null);
    load();
    if (!today) return;
    const id = window.setInterval(() => document.visibilityState === "visible" && load(), 30_000);
    return () => window.clearInterval(id);
  }, [load, today]);

  const pick = (when: number) => {
    if (!data) return;
    const s = seek(data.segments, when);
    if (s) setPlay(s);
    else toast(t("camera.noRecording"));
  };
  // Afspelen vanuit de lijst onder de tijdlijn: de speler in beeld brengen
  const playFrom = (when: number) => {
    pick(when);
    stage.current?.scrollIntoView?.({ block: "nearest", behavior: "smooth" });
  };
  const shift = (days: number) => {
    setPlay(null);
    setDay(dayRange(from + days * 86400 + 3600));
  };
  const dateValue = useMemo(() => {
    const d = new Date(from * 1000);
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  }, [from]);

  return (
    <section className="camera-view" aria-label={cam.name}>
      <div className="camera-stage" ref={stage}>
        {play && data ? (
          <Player list={list} cam={cam} data={data} start={play} onTime={setNow} />
        ) : (
          <LiveImage list={list} cam={cam} ms={LIVE_MS} className="big" />
        )}
      </div>
      <div className="camera-controls">
        <Button onClick={() => shift(-1)}>{t("camera.prevDay")}</Button>
        <input
          type="date"
          aria-label={t("camera.day")}
          value={dateValue}
          onChange={(e) => {
            const [y, m, d] = e.target.value.split("-").map(Number);
            if (y && m && d) {
              setPlay(null);
              setDay(dayRange(new Date(y, m - 1, d, 12).getTime() / 1000));
            }
          }}
        />
        <Button onClick={() => shift(1)} disabled={today}>
          {t("camera.nextDay")}
        </Button>
        {play && (
          <Button variant="primary" onClick={() => setPlay(null)}>
            {t("camera.backToLive")}
          </Button>
        )}
        <Badges cam={cam} />
      </div>
      {error && <p role="alert">{error}</p>}
      {data === null && !error && <Skeleton lines={2} />}
      {data && (
        <>
          <TimelineBar from={from} to={to} data={data} at={play ? now : null} onPick={pick} />
          <p className="muted">
            {t("camera.summary", { segments: data.segments.length, events: data.events.length })}
            {data.segments.length === 0 && cam.mode === "geen" ? ` ${t("camera.modeNone")}` : ""}
          </p>
          <Recordings
            list={list}
            cam={cam}
            from={from}
            data={data}
            admin={admin}
            onPlay={playFrom}
            onChanged={load}
            onOpenDay={(start) => {
              setPlay(null);
              setDay(dayRange(start + 3600));
              stage.current?.scrollIntoView?.({ block: "nearest", behavior: "smooth" });
            }}
          />
          <h2>{t("camera.events")}</h2>
          <Events list={list} cam={cam} events={data.events} onPlay={(at) => setPlay(seek(data.segments, at))} />
        </>
      )}
    </section>
  );
}

async function openAdmin(onSaved: () => void): Promise<void> {
  try {
    const m = await import("./CameraAdmin");
    m.openCameraAdmin(onSaved);
  } catch (e) {
    toast(errorText(e), { kind: "error" });
  }
}

export default function CameraPage(_: RouteProps): JSX.Element {
  const me = useCurrentUser();
  const admin = me?.role === "admin";
  const [list, setList] = useState<CameraList | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selected, select] = useQueryParam("c");
  const [atParam] = useQueryParam("t");

  const load = useCallback(() => {
    listCameras().then(
      (l) => {
        setList(l);
        setError(null);
      },
      (e: unknown) => setError(errorText(e)),
    );
  }, []);

  useEffect(() => {
    load();
    // De stand (opnemen, beweging) en een verse sleutel
    const id = window.setInterval(() => document.visibilityState === "visible" && load(), 20_000);
    return () => window.clearInterval(id);
  }, [load]);

  const cam = list?.cameras.find((c) => c.id === selected) ?? null;
  const at = atParam && /^\d+$/.test(atParam) ? Number(atParam) : null;

  return (
    <main className="wide camera-page">
      <PageTitle
        actions={
          <>
            {cam && <Button onClick={() => select(null)}>{t("camera.all")}</Button>}
            {admin && <Button onClick={() => void openAdmin(load)}>{t("camera.manage")}</Button>}
          </>
        }
      >
        {cam ? cam.name : t("camera.title")}
      </PageTitle>
      {error && (
        <p role="alert">
          {error}
          {admin ? ` ${t("camera.checkSettings")}` : ""}
        </p>
      )}
      {list === null && !error && <Skeleton lines={3} />}
      {list && list.cameras.length === 0 && (
        <EmptyState
          icon="video"
          title={t("camera.emptyTitle")}
          action={admin ? <Button onClick={() => void openAdmin(load)}>{t("camera.manage")}</Button> : undefined}
        >
          <p>{admin ? t("camera.emptyAdmin") : t("camera.emptyUser")}</p>
        </EmptyState>
      )}
      {list && cam && <CameraView key={cam.id} list={list} cam={cam} at={at} admin={admin} />}
      {list && !cam && list.cameras.length > 0 && <Grid list={list} onOpen={(id) => select(id)} />}
    </main>
  );
}
