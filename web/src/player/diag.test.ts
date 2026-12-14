import { describe, expect, it } from "vitest";
import type { ClientProfile, PlayOut } from "../media/types";
import { type DiagEnv, diagRows, diagText, engineName, errorCode } from "./diag";

const env = (over: Partial<DiagEnv> = {}): DiagEnv => ({
  isTypeSupported: (t) => t.includes("avc1"),
  managed: false,
  canPlayType: (t) => (t.includes("mpegurl") ? "maybe" : t.includes("avc1") ? "probably" : ""),
  serviceWorker: true,
  userAgent: "Mozilla/5.0 (Linux; Android 14; Pixel 8) Chrome/142.0.0.0 Mobile Safari/537.36",
  ...over,
});

const out = {
  sid: "geheim.sid",
  mode: "remux",
  reasons: ["container"],
  urls: { map: "map.json", master: "master.m3u8" },
  mime: 'video/mp4; codecs="hvc1.1.6.L120.90,ec-3"',
  source: { container: "matroska", video: "hvc1.1.6.L120.90", audio: "ec-3", audio_channels: 6 },
} as unknown as PlayOut;

const profile = {
  base: "web",
  client: { kind: "web", name: "Chrome 142", app: "web" },
  engines: { mse: true, mms: false, native_hls: true },
} as unknown as ClientProfile;

const map = (rows: [string, string][]) => Object.fromEntries(rows);

describe("diagRows", () => {
  it("toont engine, modus, bron, codecs en wat de browser van de mime zegt", () => {
    const rows = map(
      diagRows(
        { out, kind: "hls", profile, mediaError: { code: 4, message: "x" }, error: null, picture: null },
        env(),
      ),
    );
    expect(rows.engine).toBe("native HLS");
    expect(rows.mode).toBe("remux");
    expect(rows.reasons).toBe("container");
    expect(rows.container).toBe("matroska");
    expect(rows.video).toBe("hvc1.1.6.L120.90");
    expect(rows.audio).toBe("ec-3 (6 kan.)");
    expect(rows.mseMime).toBe("nee");
    expect(rows.fileMime).toBe("nee");
    expect(rows.hls).toBe("maybe");
    expect(rows.engines).toBe("mse, native_hls");
    expect(rows.client).toBe("Chrome 142 (web)");
    expect(rows.sw).toBe("ja");
    expect(rows.mediaError).toBe("4 MEDIA_ERR_SRC_NOT_SUPPORTED: x");
  });

  it("werkt ook zonder play (mislukt aan het begin) en zonder MSE", () => {
    const rows = map(
      diagRows(
        { out: null, kind: null, profile: null, mediaError: null, error: { status: 415, code: "media_unsupported" }, picture: null },
        env({ isTypeSupported: null }),
      ),
    );
    expect(rows.engine).toBe("geen");
    expect(rows.mode).toBe("-");
    expect(rows.error).toBe("media_unsupported · 415");
    expect(rows.mseMime).toBeUndefined();
  });

  it("toont de tijd tot het eerste beeld als die er is", () => {
    const base = { out: null, kind: null, profile: null, mediaError: null, error: null, picture: null };
    expect(map(diagRows({ ...base, ttffMs: 1234 }, env())).ttff).toBe("1.2 s");
    expect(map(diagRows(base, env())).ttff).toBeUndefined();
  });

  it("zet nooit de sid in de tekst", () => {
    const rows = diagRows({ out, kind: "mse", profile, mediaError: null, error: null, picture: { width: 1920, height: 1080 } }, env());
    const text = diagText(rows, (k) => k);
    expect(text).not.toContain("geheim");
    expect(text).toContain("picture: 1920×1080");
  });
});

describe("helpers", () => {
  it("engineName", () => {
    expect(engineName("mse", true)).toContain("MMS");
    expect(engineName("file", false)).toContain("bestand");
  });
  it("errorCode", () => {
    expect(errorCode(null)).toBeNull();
    expect(errorCode(new Error("boem"))).toBe("Error · boem");
  });
});
