// Audio en video omzetten (Tools → Converteren, ConvertX-achtig): naar mp4, webm, mkv, mov, gif
// of mp3, m4a, aac, ogg, opus, flac, wav; met resolutie, kwaliteit, knippen, snelheid, mono en
// luidheid gelijktrekken. Het werk doet de mediaworker op de achtergrond
// (api/app/routers/media_convert.py); deze pagina start per bestand een opdracht en toont de stand.
// Van je computer, of uit Bestanden met ?ids=<id>,<id> (dan komt het resultaat naast het origineel).

import { type JSX, useEffect, useState } from "react";
import { api, errorFromBody, type FileNode } from "../../api";
import { errorText, t } from "../../i18n";
import { Link, nodeHref } from "../../links";
import { useLocation } from "../../router";
import { Button } from "../../ui/Button";
import { whenFree } from "../busy";
import { Check, downloadBlob, FilePicker, NumberInput, Pick, Row } from "../parts";
import { mediaOpts, type MediaOpts, parseClock, type MediaTarget, VIDEO_TARGETS } from "../lib/media";

interface Job {
  id: string;
  name: string;
  target: string;
  state: "queued" | "running" | "done" | "failed";
  percent: number | null;
  error: string | null;
  result: FileNode | null;
  download: boolean;
}

const BASE = "/api/v1/tools/media";
const MEDIA_ACCEPT = "video/*,audio/*,.mkv,.m4a,.opus,.flac,.wma,.ts,.m2ts";
const TARGETS: readonly (readonly [MediaTarget, string])[] = [
  ["mp4", "MP4 (H.264)"],
  ["webm", "WebM (VP9)"],
  ["mkv", "MKV"],
  ["mov", "MOV"],
  ["gif", "GIF"],
  ["mp3", "MP3"],
  ["m4a", "M4A (AAC)"],
  ["aac", "AAC"],
  ["ogg", "OGG (Vorbis)"],
  ["opus", "Opus"],
  ["flac", "FLAC"],
  ["wav", "WAV"],
];
const HEIGHTS = [0, 2160, 1440, 1080, 720, 480, 360, 240, 144] as const;

async function start(form: FormData): Promise<Job> {
  const res = await whenFree(() => api.rawRequest(`${BASE}/convert`, { method: "POST", body: form }));
  if (!res.ok) throw errorFromBody(res.status, await res.json().catch(() => null));
  return (await res.json()) as Job;
}

export function MediaConvert(): JSX.Element {
  const { query } = useLocation();
  const ids = query.get("ids") ?? "";
  const [nodes, setNodes] = useState<FileNode[]>([]);
  const [files, setFiles] = useState<File[]>([]);
  const [target, setTarget] = useState<MediaTarget>("mp4");
  const [height, setHeight] = useState<(typeof HEIGHTS)[number]>(0);
  const [quality, setQuality] = useState<MediaOpts["quality"]>("normaal");
  const [audioK, setAudioK] = useState(192);
  const [fps, setFps] = useState(0);
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [speed, setSpeed] = useState<MediaOpts["speed"]>(1);
  const [mute, setMute] = useState(false);
  const [mono, setMono] = useState(false);
  const [normalize, setNormalize] = useState(false);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const video = VIDEO_TARGETS.has(target);

  useEffect(() => {
    let live = true;
    const list = ids.split(",").filter(Boolean).slice(0, 50);
    Promise.all(list.map((id) => api.request<FileNode>("GET", `/api/v1/files/${encodeURIComponent(id)}`).catch(() => null))).then((found) => {
      if (live) setNodes(found.filter((n): n is FileNode => !!n && n.kind === "file"));
    });
    return () => {
      live = false;
    };
  }, [ids]);

  // De stand van de opdrachten: elke 2 s zolang er een loopt
  async function refresh(): Promise<void> {
    try {
      setJobs(await api.request<Job[]>("GET", `${BASE}/jobs`));
    } catch {
      /* volgende keer */
    }
  }
  const running = jobs.some((j) => j.state === "queued" || j.state === "running");
  useEffect(() => {
    void refresh();
  }, []);
  useEffect(() => {
    if (!running) return;
    const timer = window.setInterval(() => void refresh(), 2000);
    return () => window.clearInterval(timer);
  }, [running]);

  const start_s = parseClock(from);
  const end_s = parseClock(to);
  const badClock = start_s === null || end_s === null || (end_s > 0 && end_s <= (start_s ?? 0));
  const count = nodes.length + files.length;

  async function go(): Promise<void> {
    setBusy(true);
    setError(null);
    const opts = JSON.stringify(
      mediaOpts({ target, height, quality, audio_k: audioK, fps, start_s: start_s ?? 0, end_s: end_s ?? 0, speed, mute, mono, normalize }),
    );
    try {
      for (const n of nodes) {
        const form = new FormData();
        form.append("id", n.id);
        form.append("mode", "copy");
        form.append("opts", opts);
        await start(form);
      }
      for (const f of files) {
        const form = new FormData();
        form.append("file", f);
        form.append("opts", opts);
        await start(form);
      }
      setFiles([]);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
      void refresh();
    }
  }

  const [fetching, setFetching] = useState<string | null>(null);
  async function fetchResult(job: Job): Promise<void> {
    setFetching(job.id);
    try {
      const res = await api.rawRequest(`${BASE}/jobs/${job.id}/download`);
      if (!res.ok) throw errorFromBody(res.status, await res.json().catch(() => null));
      downloadBlob(await res.blob(), job.name);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setFetching(null);
    }
  }

  async function remove(job: Job): Promise<void> {
    await api.request("DELETE", `${BASE}/jobs/${job.id}`).catch(() => null);
    void refresh();
  }

  return (
    <div className="tools-ocr">
      {nodes.length > 0 && (
        <p>
          {t("tools.media.fromFiles", { n: nodes.length })}: {nodes.map((n) => n.name).join(", ")}
        </p>
      )}
      <Row>
        <FilePicker label={t("tools.media.pick")} accept={MEDIA_ACCEPT} multiple onFiles={(f) => setFiles([...files, ...f].slice(0, 20))} />
      </Row>
      {files.length > 0 && (
        <ul className="tools-list">
          {files.map((f, i) => (
            <li key={`${f.name}-${i}`}>
              {f.name}{" "}
              <Button variant="ghost" onClick={() => setFiles(files.filter((_, j) => j !== i))}>
                {t("tools.media.drop")}
              </Button>
            </li>
          ))}
        </ul>
      )}
      <Row>
        <Pick label={t("tools.media.target")} value={target} options={TARGETS} onChange={setTarget} />
        {video && (
          <Pick
            label={t("tools.media.height")}
            value={height}
            options={HEIGHTS.map((h) => [h, h ? `${h}p` : t("tools.media.sameHeight")] as const)}
            onChange={setHeight}
          />
        )}
        {video && target !== "gif" && (
          <Pick
            label={t("tools.media.quality")}
            value={quality}
            options={[
              ["hoog", t("tools.media.q.hoog")],
              ["normaal", t("tools.media.q.normaal")],
              ["klein", t("tools.media.q.klein")],
            ]}
            onChange={setQuality}
          />
        )}
        {video && <NumberInput label={t("tools.media.fps")} value={fps} min={0} max={60} onChange={setFps} />}
        {target !== "gif" && target !== "flac" && target !== "wav" && !(video && mute) && (
          <Pick
            label={t("tools.media.audioK")}
            value={audioK}
            options={[64, 96, 128, 160, 192, 256, 320].map((k) => [k, `${k} kbit/s`] as const)}
            onChange={setAudioK}
          />
        )}
      </Row>
      <Row>
        <label className="tools-pick">
          {t("tools.media.from")}
          <input type="text" inputMode="numeric" placeholder="0:00" value={from} onChange={(e) => setFrom(e.target.value)} />
        </label>
        <label className="tools-pick">
          {t("tools.media.to")}
          <input type="text" inputMode="numeric" placeholder={t("tools.media.end")} value={to} onChange={(e) => setTo(e.target.value)} />
        </label>
        <Pick
          label={t("tools.media.speed")}
          value={speed}
          options={[
            [0.5, "0,5×"],
            [1, "1×"],
            [1.5, "1,5×"],
            [2, "2×"],
          ]}
          onChange={setSpeed}
        />
      </Row>
      <Row>
        {video && target !== "gif" && <Check label={t("tools.media.mute")} checked={mute} onChange={setMute} />}
        {!(video && mute) && target !== "gif" && <Check label={t("tools.media.mono")} checked={mono} onChange={setMono} />}
        {!(video && mute) && target !== "gif" && <Check label={t("tools.media.normalize")} checked={normalize} onChange={setNormalize} />}
      </Row>
      {badClock && <p role="alert">{t("tools.media.badClock")}</p>}
      <Row>
        <Button variant="primary" busy={busy} disabled={!count || busy || badClock} onClick={() => void go()}>
          {t("tools.media.start", { n: count })}
        </Button>
      </Row>
      {error && <p role="alert">{error}</p>}
      {jobs.length > 0 && (
        <section aria-label={t("tools.media.jobs")}>
          <h2>{t("tools.media.jobs")}</h2>
          <ul className="tools-list">
            {jobs.map((j) => (
              <li key={j.id}>
                <strong>{j.name}</strong>{" "}
                {j.state === "queued" && <span className="muted">{t("tools.media.queued")}</span>}
                {j.state === "running" && (
                  <>
                    <progress max={100} value={j.percent ?? undefined} aria-label={j.name} />{" "}
                    <span className="muted">{j.percent === null ? t("tools.media.running") : `${j.percent}%`}</span>
                  </>
                )}
                {j.state === "failed" && <span role="alert">{j.error ?? t("tools.media.failed")}</span>}
                {j.state === "done" && j.result && <Link to={nodeHref(j.result)}>{t("tools.media.inFiles")}</Link>}
                {j.state === "done" && j.download && (
                  <Button icon="download" busy={fetching === j.id} onClick={() => void fetchResult(j)}>
                    {t("tools.download")}
                  </Button>
                )}{" "}
                <Button variant="ghost" onClick={() => void remove(j)}>
                  {j.state === "queued" || j.state === "running" ? t("tools.media.stop") : t("tools.media.drop")}
                </Button>
              </li>
            ))}
          </ul>
        </section>
      )}
      <p className="muted">{t("tools.media.hint")}</p>
    </div>
  );
}
