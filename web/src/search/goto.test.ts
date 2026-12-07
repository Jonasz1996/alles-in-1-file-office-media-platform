import { describe, expect, it } from "vitest";
import { matchPlaces, places, type Who } from "./goto";

const USER: Who = { guest: false, admin: false, media: true, plugins: new Set(["agenda"]), tools: false };

describe("Ga naar (Ctrl+K)", () => {
  it("vindt pagina's en instellingen op naam en zoekwoord, de beste eerst", () => {
    const list = places(USER);
    expect(matchPlaces(list, "prullen").map((p) => p.href)).toEqual(["/prullenbak"]);
    expect(matchPlaces(list, "wachtwoord")[0].href).toBe("/account#account-password");
    // Een zoekwoord, ook in het Engels
    expect(matchPlaces(list, "dark").map((p) => p.href)).toEqual(["/account#account-look"]);
    expect(matchPlaces(list, "agenda")[0].href).toBe("/agenda");
    expect(matchPlaces(list, "  ")).toEqual([]);
    // Alleen het begin van een woord: "oma" zit midden in "automatisch"
    expect(matchPlaces(list, "rullen")).toEqual([]);
    expect(matchPlaces(list, "s", 3)).toHaveLength(3);
  });

  it("alleen wat je mag zien", () => {
    const hrefs = (w: Who) => places(w).map((p) => p.href);
    expect(hrefs(USER)).not.toContain("/beheer");
    expect(hrefs({ ...USER, admin: true })).toContain("/beheer/plugins");
    expect(hrefs({ ...USER, media: false })).not.toContain("/media");
    expect(hrefs({ ...USER, plugins: new Set() })).not.toContain("/agenda");
    const guest = hrefs({ ...USER, guest: true });
    expect(guest).not.toContain("/");
    expect(guest).toContain("/gedeeld");
    expect(guest).not.toContain("/agenda");
  });

  it("ook de pagina's van plugins en (voor een beheerder) elke plugin zelf", () => {
    const on = { ...USER, plugins: new Set(["netwerk-snelheid", "netwerk-sitecheck", "extern", "overdracht"]) };
    expect(matchPlaces(places(on), "netwerk").map((p) => p.href)).toEqual(["/netwerk"]); // één regel
    expect(matchPlaces(places(on), "smb")[0].href).toBe("/extern");
    expect(matchPlaces(places(on), "wetransfer")[0].href).toBe("/overdracht");
    const plug = [{ id: "camera", name: "Camera's", description: "Vervangt motionEye" }];
    expect(places(on, plug).some((p) => p.href.startsWith("/beheer/plugins#"))).toBe(false);
    const admin = places({ ...on, admin: true }, plug);
    expect(matchPlaces(admin, "motioneye")[0].href).toBe("/beheer/plugins#plugin-camera");
  });
});
