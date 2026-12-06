import { afterEach, describe, expect, it, vi } from "vitest";
import * as keeper from "./pipKeeper";

/** Een nagemaakt document en video: net genoeg voor de keeper. */
function fake() {
  const body = { children: [] as unknown[], appendChild: vi.fn((el: unknown) => body.children.push(el)) };
  const doc = {
    body,
    pictureInPictureElement: null as unknown,
    createElement: () => ({ setAttribute() {}, dataset: {}, style: {}, isConnected: true, appendChild: vi.fn() }),
  };
  const listeners: Record<string, () => void> = {};
  const video = {
    pause: vi.fn(),
    remove: vi.fn(),
    addEventListener: (type: string, f: () => void) => (listeners[type] = f),
  };
  return { doc: doc as unknown as Document, raw: doc, video: video as unknown as HTMLVideoElement, rawVideo: video, listeners };
}

afterEach(() => keeper.release());

describe("beeld-in-beeld over pagina's heen (bug 14)", () => {
  it("bewaart een video in beeld-in-beeld en sluit de stream pas als dat dicht gaat", () => {
    const f = fake();
    f.raw.pictureInPictureElement = f.video;
    expect(keeper.keep(f.video, f.doc)).toBe(true);
    const close = vi.fn();
    expect(keeper.adopt(f.video, close)).toBe(true);
    expect(close).not.toHaveBeenCalled();
    f.listeners.leavepictureinpicture();
    expect(close).toHaveBeenCalledTimes(1);
    expect(f.rawVideo.remove).toHaveBeenCalled();
    expect(keeper.keptVideo()).toBeNull();
  });

  it("niet in beeld-in-beeld: niets bewaren; een nieuwe speler sluit een bewaarde", () => {
    const f = fake();
    expect(keeper.keep(f.video, f.doc)).toBe(false);
    expect(keeper.adopt(f.video, () => {})).toBe(false);
    f.raw.pictureInPictureElement = f.video;
    keeper.keep(f.video, f.doc);
    const close = vi.fn();
    keeper.adopt(f.video, close);
    keeper.release();
    expect(close).toHaveBeenCalledTimes(1);
    expect(f.rawVideo.pause).toHaveBeenCalled();
  });
});
