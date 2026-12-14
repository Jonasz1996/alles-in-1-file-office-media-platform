import { describe, expect, it } from "vitest";
import { deepLink, serverUrl } from "./NtfyBlock";

describe("Meldingen op je telefoon: QR-code", () => {
  it("de server is het platform zelf (zonder /ntfy)", () => {
    expect(serverUrl("https://media.jbogaert.be")).toBe("https://media.jbogaert.be");
  });

  it("een link ntfy://<host>/<onderwerp> die de ntfy-app opent en volgt", () => {
    expect(deepLink("https://media.jbogaert.be", "p0123")).toBe("ntfy://media.jbogaert.be/p0123?display=Platform");
    // http: secure=false, de poort blijft erbij
    expect(deepLink("http://192.168.10.145:8080", "p0123")).toBe(
      "ntfy://192.168.10.145:8080/p0123?display=Platform&secure=false",
    );
    expect(deepLink("https://ntfy.voorbeeld.be/", "p0123")).toBe("ntfy://ntfy.voorbeeld.be/p0123?display=Platform");
  });

  it("een server met een pad kan niet (de app neemt alleen host en poort)", () => {
    expect(deepLink("https://media.jbogaert.be/ntfy", "p0123")).toBeNull();
    expect(deepLink("geen adres", "p0123")).toBeNull();
  });
});
