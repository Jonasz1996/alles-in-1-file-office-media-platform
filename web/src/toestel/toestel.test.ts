// Toestel zoeken: wat de pagina uitrekent (bereikbaar, rinkelt het, plaatsnaam, kaartvenster).
import { describe, expect, it } from "vitest";
import { type Command, type Device, latestCommand, metersPerPixel, osmLink, placeText, reach, ringing } from "./api";
import { fitView } from "./DeviceMap";

const NOW = Date.parse("2026-12-07T20:00:00Z");

function device(extra: Partial<Device> = {}): Device {
  return {
    id: "d1",
    name: "Pixel",
    model: "Google Pixel 8",
    os: "Android 15",
    app_version: "0.4.0",
    enabled: true,
    created_at: "2026-12-07T10:00:00Z",
    last_seen_at: "2026-12-07T19:50:00Z",
    battery: 60,
    charging: false,
    network: "wifi",
    interval_min: 15,
    direct: false,
    online: false,
    problem: "",
    last: null,
    place: null,
    commands: [],
    ...extra,
  };
}

function command(status: Command["status"], kind: Command["kind"] = "ring"): Command {
  return {
    id: "c1",
    kind,
    message: "",
    status,
    created_at: "2026-12-07T19:59:00Z",
    delivered_at: null,
    done_at: null,
    detail: "",
  };
}

describe("toestel zoeken", () => {
  it("hoe snel een toestel een opdracht krijgt", () => {
    expect(reach(device({ enabled: false, online: true }), NOW)).toBe("off");
    expect(reach(device({ online: true }), NOW)).toBe("direct");
    expect(reach(device(), NOW)).toBe("recent");
    expect(reach(device({ last_seen_at: null }), NOW)).toBe("never");
    // Twee rondes en een kwartier te laat: meldt zich niet meer
    expect(reach(device({ last_seen_at: "2026-12-07T19:00:00Z" }), NOW)).toBe("stale");
    expect(reach(device({ last_seen_at: "2026-12-07T19:16:00Z" }), NOW)).toBe("recent");
    expect(reach(device({ last_seen_at: "2026-12-07T19:00:00Z", interval_min: 60 }), NOW)).toBe("recent");
  });

  it("rinkelt het toestel nu", () => {
    expect(ringing(device())).toBe(false);
    for (const s of ["pending", "delivered", "busy"] as const) expect(ringing(device({ commands: [command(s)] }))).toBe(true);
    for (const s of ["done", "failed", "expired"] as const) expect(ringing(device({ commands: [command(s)] }))).toBe(false);
    expect(ringing(device({ commands: [command("pending", "locate"), command("busy")] }))).toBe(false);
    expect(latestCommand(device({ commands: [command("done", "stop"), command("busy")] }))?.kind).toBe("stop");
  });

  it("plaatsnaam zonder herhaling", () => {
    expect(placeText(null)).toBe("");
    expect(placeText({ name: "Gent", admin1: "Oost-Vlaanderen", country: "België" })).toBe("Gent, Oost-Vlaanderen, België");
    expect(placeText({ name: "Brussel", admin1: "Brussel", country: "België" })).toBe("Brussel, België");
    expect(placeText({ name: null, admin1: null, country: "België" })).toBe("België");
  });

  it("meter per pixel en de link naar OpenStreetMap", () => {
    expect(metersPerPixel(0, 0)).toBeCloseTo(156543.03, 1);
    expect(metersPerPixel(60, 1)).toBeCloseTo(39135.76, 1);
    expect(osmLink(51.05, 3.7)).toBe("https://www.openstreetmap.org/?mlat=51.050000&mlon=3.700000#map=17/51.050000/3.700000");
  });

  it("het kaartvenster past de plek en de route", () => {
    expect(fitView([], null, 800, 500)).toBeNull();
    expect(fitView([{ lat: 51, lon: 3.7 }], null, 0, 500)).toBeNull();
    // Eén plek, nauwkeurig: ver ingezoomd; onnauwkeurig (2 km): verder uit
    const near = fitView([], { lat: 51.05, lon: 3.72, accuracy: 10 }, 800, 500);
    const far = fitView([], { lat: 51.05, lon: 3.72, accuracy: 2000 }, 800, 500);
    expect(near?.z).toBe(17);
    expect(far && near && far.z < near.z).toBe(true);
    // Een route van Gent naar Brussel: beide in beeld, het midden ertussen
    const route = fitView(
      [
        { lat: 51.05, lon: 3.72 },
        { lat: 50.85, lon: 4.35 },
      ],
      null,
      800,
      500,
    );
    expect(route).not.toBeNull();
    if (route) {
      const scale = 256 * 2 ** route.z;
      const left = ((3.72 + 180) / 360) * scale;
      const right = ((4.35 + 180) / 360) * scale;
      expect(route.cx).toBeCloseTo((left + right) / 2, 3);
      expect(right - left).toBeLessThanOrEqual(800 - 96);
      expect(route.z).toBeGreaterThan(5);
    }
  });
});
