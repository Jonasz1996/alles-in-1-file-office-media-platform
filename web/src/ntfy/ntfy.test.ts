import { describe, expect, it } from "vitest";
import { deepLink, serverUrl } from "./NtfyBlock";

describe("Meldingen op je telefoon: QR-code", () => {
  it("de server is het platform zelf (zonder /ntfy)", () => {
    expect(serverUrl("https://media.example.org")).toBe("https://media.example.org");
  });

  it("een link ntfy://<host>/<onderwerp> die de ntfy-app opent en volgt", () => {
    expect(deepLink("https://media.example.org", "p0123")).toBe("ntfy://media.example.org/p0123?display=Platform");
    // http: secure=false, de poort blijft erbij
    expect(deepLink("http://192.168.1.145:8080", "p0123")).toBe(
      "ntfy://192.168.1.145:8080/p0123?display=Platform&secure=false",
    );
    expect(deepLink("https://ntfy.voorbeeld.be/", "p0123")).toBe("ntfy://ntfy.voorbeeld.be/p0123?display=Platform");
  });

  it("een server met een pad kan niet (de app neemt alleen host en poort)", () => {
    expect(deepLink("https://media.example.org/ntfy", "p0123")).toBeNull();
    expect(deepLink("geen adres", "p0123")).toBeNull();
  });
});
