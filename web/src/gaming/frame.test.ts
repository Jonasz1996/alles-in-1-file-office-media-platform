import { describe, expect, it } from "vitest";
import { ALLOW, embedMode, frameMessage, SANDBOX, sameSite } from "./frame";

describe("Moonlight Web ingebed", () => {
  it("mag wat Jonas vroeg, maar nooit media wegnavigeren", () => {
    for (const feature of ["fullscreen", "pointer-lock", "keyboard-map", "gamepad", "autoplay"]) {
      expect(ALLOW.split("; ")).toContain(feature);
    }
    const tokens = SANDBOX.split(" ");
    expect(tokens).toContain("allow-pointer-lock");
    expect(tokens).toContain("allow-same-origin");
    expect(tokens.some((x) => x.startsWith("allow-top-navigation"))).toBe(false);
  });

  it("kent dezelfde site", () => {
    expect(sameSite("https://moonlight.example.org", "https://media.example.org/gaming")).toBe(true);
    expect(sameSite("https://moonlight.example.org:8443/", "https://example.org/")).toBe(true);
    expect(sameSite("http://192.168.10.5:8080", "http://192.168.10.5/gaming")).toBe(true);
    expect(sameSite("http://localhost:8080", "http://localhost:5173/")).toBe(true);
    // Een ander IP, domein of schema is een andere site
    expect(sameSite("http://192.168.10.7:8080", "http://192.168.10.5/gaming")).toBe(false);
    expect(sameSite("https://moonlight.example.net", "https://media.example.org/")).toBe(false);
    expect(sameSite("https://moonlight.example.org", "http://media.example.org/")).toBe(false);
    expect(sameSite("https://192.168.10.5:8443", "https://media.example.org/")).toBe(false);
    expect(sameSite("geen adres", "https://media.example.org/")).toBe(false);
  });

  it("zegt waarom het niet ingebed kan", () => {
    expect(embedMode("https://moonlight.example.org", "https://media.example.org/gaming")).toBe("frame");
    expect(embedMode("http://192.168.10.5:8080", "https://media.example.org/gaming")).toBe("mixed");
    expect(embedMode("https://moonlight.example.org", "http://192.168.10.5/gaming")).toBe("site");
    expect(embedMode("http://192.168.10.7:8080", "http://192.168.10.5/gaming")).toBe("site");
    expect(embedMode("http://192.168.10.5:8080", "http://192.168.10.5/gaming")).toBe("frame");
  });

  it("leest de berichten uit het kader", () => {
    expect(frameMessage({ type: "platform-moonlight", version: 1, page: "stream" })).toEqual({
      kind: "hello",
      page: "stream",
    });
    // Zoals Moonlight Web 3.0.2 het vraagt: keys undefined = alle toetsen
    expect(frameMessage({ type: "REQUEST_KEYBOARD_LOCK", requestId: "abc", keys: undefined })).toEqual({
      kind: "lock",
    });
    expect(frameMessage({ type: "REQUEST_KEYBOARD_LOCK", keys: ["Escape", 5, "Tab"] })).toEqual({
      kind: "lock",
      keys: ["Escape", "Tab"],
    });
    for (const other of [null, "REQUEST_KEYBOARD_LOCK", 42, { type: "iets" }, {}]) {
      expect(frameMessage(other)).toBeNull();
    }
  });
});
