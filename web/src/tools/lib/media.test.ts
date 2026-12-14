import { describe, expect, it } from "vitest";
import { mediaOpts, parseClock } from "./media";

describe("parseClock", () => {
  it("leest seconden, minuten en uren", () => {
    expect(parseClock("")).toBe(0);
    expect(parseClock("90")).toBe(90);
    expect(parseClock("1:30")).toBe(90);
    expect(parseClock("1:02:03")).toBe(3723);
    expect(parseClock("0:01,5")).toBe(1.5);
  });
  it("weigert onzin", () => {
    expect(parseClock("1:75")).toBeNull();
    expect(parseClock("abc")).toBeNull();
    expect(parseClock("1:2:3:4")).toBeNull();
  });
});

describe("mediaOpts", () => {
  const base = { height: 720, quality: "normaal", audio_k: 192, fps: 0, start_s: 0, end_s: 0, speed: 1, mono: false, normalize: false } as const;
  it("geluid: geen beeld, geen hoogte", () => {
    expect(mediaOpts({ ...base, target: "mp3", mute: false })).toMatchObject({ video: false, audio: true, height: 0 });
  });
  it("video gedempt en gif zonder geluid", () => {
    expect(mediaOpts({ ...base, target: "mp4", mute: true })).toMatchObject({ video: true, audio: false, height: 720 });
    expect(mediaOpts({ ...base, target: "gif", mute: false }).audio).toBe(false);
  });
});
