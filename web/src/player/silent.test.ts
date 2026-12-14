import { describe, expect, it } from "vitest";
import type { PlayOut } from "../media/types";
import { missingTrack } from "./silent";

const direct = { mode: "direct", source: { container: "mov", video: "avc1.64001f", audio: "ec-3" } } as Pick<
  PlayOut,
  "mode" | "source"
>;

describe("missingTrack", () => {
  it("stil: Chromium decodeerde geen geluid na 3 s", () => {
    expect(missingTrack(direct, { currentTime: 3.2, videoWidth: 1920, webkitAudioDecodedByteCount: 0 })).toBe("audio");
  });
  it("Firefox: mozHasAudio false", () => {
    expect(missingTrack(direct, { currentTime: 4, videoWidth: 1920, mozHasAudio: false })).toBe("audio");
  });
  it("geen beeld bij een videospoor", () => {
    expect(
      missingTrack(direct, { currentTime: 4, videoWidth: 0, webkitAudioDecodedByteCount: 10, webkitVideoDecodedByteCount: 0 }),
    ).toBe("picture");
  });
  it("alles goed, te vroeg, of geen teller: niets", () => {
    expect(missingTrack(direct, { currentTime: 4, videoWidth: 1920, webkitAudioDecodedByteCount: 500 })).toBeNull();
    expect(missingTrack(direct, { currentTime: 1, videoWidth: 1920, webkitAudioDecodedByteCount: 0 })).toBeNull();
    expect(missingTrack(direct, { currentTime: 4, videoWidth: 1920 })).toBeNull();
  });
  it("alleen bij direct, en alleen met een bron", () => {
    const remux = { ...direct, mode: "remux" } as typeof direct;
    expect(missingTrack(remux, { currentTime: 4, videoWidth: 0, webkitAudioDecodedByteCount: 0 })).toBeNull();
    expect(missingTrack({ mode: "direct" }, { currentTime: 4, videoWidth: 0, webkitAudioDecodedByteCount: 0 })).toBeNull();
  });
});
