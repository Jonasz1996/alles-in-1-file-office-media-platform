import { describe, expect, it } from "vitest";
import { positionState, publishState } from "./mediasession";

describe("Media Session stand", () => {
  it("geldige stand, positie binnen de duur", () => {
    expect(positionState(100, 12.5, 1.5)).toEqual({ duration: 100, position: 12.5, playbackRate: 1.5 });
    expect(positionState(100, 130, 1)).toEqual({ duration: 100, position: 100, playbackRate: 1 });
    expect(positionState(100, -1, 0)).toEqual({ duration: 100, position: 0, playbackRate: 1 });
  });

  it("geen stand zonder duur", () => {
    expect(positionState(0, 1, 1)).toBeNull();
    expect(positionState(Number.POSITIVE_INFINITY, 1, 1)).toBeNull();
    expect(positionState(100, Number.NaN, 1)).toBeNull();
  });

  it("zet playbackState en de stand; een fout van de browser breekt niets", () => {
    const set: unknown[] = [];
    const ms = { playbackState: "none" as MediaSessionPlaybackState, setPositionState: (s?: unknown) => set.push(s) };
    publishState(ms, false, positionState(60, 3, 1));
    expect(ms.playbackState).toBe("playing");
    expect(set).toEqual([{ duration: 60, position: 3, playbackRate: 1 }]);
    publishState(ms, true, null);
    expect(ms.playbackState).toBe("paused");
    expect(set).toHaveLength(1);
    const bad = {
      playbackState: "none" as MediaSessionPlaybackState,
      setPositionState: () => {
        throw new TypeError("nee");
      },
    };
    expect(() => publishState(bad, false, positionState(60, 3, 1))).not.toThrow();
    expect(() => publishState(undefined, false, null)).not.toThrow();
  });
});
