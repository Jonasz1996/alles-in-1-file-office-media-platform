import { describe, expect, it } from "vitest";
import { type CastState, castButton, type RemoteLike, remoteOf, watchCast } from "./cast";

function remote(o: { state?: CastState; unsupported?: boolean } = {}) {
  const log: string[] = [];
  let cb: ((a: boolean) => void) | null = null;
  const r: RemoteLike & { fire(a: boolean): void } = {
    state: o.state ?? "disconnected",
    prompt: async () => {
      log.push("prompt");
    },
    watchAvailability: async (fn) => {
      if (o.unsupported) throw new DOMException("nee", "NotSupportedError");
      cb = fn;
      return 7;
    },
    cancelWatchAvailability: async (id) => {
      log.push(`cancel ${id}`);
    },
    addEventListener: () => {},
    removeEventListener: () => {},
    fire: (a) => cb?.(a),
  };
  return { r, log };
}

const tick = () => new Promise((res) => setTimeout(res, 0));

describe("casten", () => {
  it("de knop alleen bij het bestand en met een toestel, of als er al verbonden is", () => {
    const { r } = remote();
    expect(castButton("file", r, true)).toBe(true);
    expect(castButton("file", r, false)).toBe(false);
    expect(castButton("mse", r, true)).toBe(false);
    expect(castButton("file", null, true)).toBe(false);
    expect(castButton("mse", remote({ state: "connected" }).r, false)).toBe(true);
  });

  it("remoteOf: niets zonder API of met disableRemotePlayback", () => {
    expect(remoteOf(null)).toBeNull();
    expect(remoteOf({} as HTMLVideoElement)).toBeNull();
    const { r } = remote();
    expect(remoteOf({ remote: r, disableRemotePlayback: true } as unknown as HTMLVideoElement)).toBeNull();
    expect(remoteOf({ remote: r } as unknown as HTMLVideoElement)).toBe(r);
  });

  it("volgt de beschikbaarheid en stopt netjes", async () => {
    const { r, log } = remote();
    const seen: boolean[] = [];
    const stop = watchCast(r, (a) => seen.push(a));
    await tick();
    r.fire(true);
    r.fire(false);
    stop();
    r.fire(true);
    expect(seen).toEqual([true, false]);
    expect(log).toEqual(["cancel 7"]);
  });

  it("kan de browser niet volgen: de knop mag er staan", async () => {
    const { r } = remote({ unsupported: true });
    const seen: boolean[] = [];
    watchCast(r, (a) => seen.push(a));
    await tick();
    expect(seen).toEqual([true]);
  });
});
