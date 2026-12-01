// De keuze van de engine per browserprofiel (backlog 12): welke engine de speler kiest voor
// wat de server teruggeeft, in een nagebootste Safari, Firefox, Chrome op Android en webOS.
import { describe, expect, it } from "vitest";
import type { PlayOut } from "../media/types";
import { type EngineEnv, engineKind } from "./engine";

const H264_AAC = 'video/mp4; codecs="avc1.640028,mp4a.40.2"';
const HEVC_AAC = 'video/mp4; codecs="hvc1.1.6.L120.90,mp4a.40.2"';
const H264_AC3 = 'video/mp4; codecs="avc1.640028,ac-3"';

function out(urls: PlayOut["urls"], mime = H264_AAC): PlayOut {
  return { sid: "s", mode: urls.file ? "direct" : "remux", urls, mime } as PlayOut;
}

/** Een browser: welke mimes MSE speelt en wat canPlayType op HLS zegt. */
function browser(mse: readonly string[] | null, hls: "" | "maybe" | "probably"): EngineEnv {
  const codecs = (m: string) => (/codecs="([^"]*)"/.exec(m)?.[1] ?? "").split(",").map((c) => c.trim());
  return {
    mse: (m) => !!mse && codecs(m).every((c) => mse.some((ok) => c.startsWith(ok))),
    nativeHls: () => hls !== "",
  };
}

const SAFARI_IOS_OLD = browser(null, "probably"); // iOS < 17.1: geen MSE op de iPhone
const SAFARI_MMS = browser(["avc1", "hvc1", "mp4a", "ac-3"], "probably"); // iOS 17.1+ (MMS), macOS
const FIREFOX = browser(["avc1", "mp4a"], "");
const ANDROID_CHROME = browser(["avc1", "hvc1", "mp4a"], "maybe");
const WEBOS = browser(["avc1", "hvc1", "mp4a", "ac-3"], "probably");
const NOTHING = browser(null, "");

const STREAM = { map: "map.json", master: "master.m3u8" };

describe("engineKind per browser", () => {
  it("direct (bestand of alleen audio) is altijd het bestand", () => {
    for (const env of [SAFARI_IOS_OLD, SAFARI_MMS, FIREFOX, ANDROID_CHROME, WEBOS, NOTHING]) {
      expect(engineKind(out({ file: "file" }), env)).toBe("file");
      expect(engineKind(out({ audio: "audio.m4a" }), env)).toBe("file");
    }
  });

  it("Safari op een oude iPhone: native HLS", () => {
    expect(engineKind(out(STREAM), SAFARI_IOS_OLD)).toBe("hls");
    expect(engineKind(out({ map: "map.json" }), SAFARI_IOS_OLD)).toBeNull();
  });

  it("Safari met MMS en webOS: MSE gaat voor native HLS", () => {
    expect(engineKind(out(STREAM), SAFARI_MMS)).toBe("mse");
    expect(engineKind(out(STREAM, HEVC_AAC), WEBOS)).toBe("mse");
  });

  it("Firefox: MSE, en geen HLS als MSE het mime niet speelt", () => {
    expect(engineKind(out(STREAM), FIREFOX)).toBe("mse");
    expect(engineKind(out(STREAM, HEVC_AAC), FIREFOX)).toBeNull();
  });

  it("Chrome op Android: MSE ondanks HLS maybe", () => {
    expect(engineKind(out(STREAM), ANDROID_CHROME)).toBe("mse");
    expect(engineKind(out(STREAM, HEVC_AAC), ANDROID_CHROME)).toBe("mse");
  });

  it("Chrome op Android met AC-3 in een remux (de oude fout): native HLS als laatste poging", () => {
    // Sinds PR #17 plant de server dit niet meer (native_hls telt niet naast MSE); komt het toch,
    // dan probeert de speler native HLS en valt hij bij media_decode terug op MSE.
    expect(engineKind(out(STREAM, H264_AC3), ANDROID_CHROME)).toBe("hls");
  });

  it("zonder MSE en zonder HLS: niets", () => {
    expect(engineKind(out(STREAM), NOTHING)).toBeNull();
  });
});
