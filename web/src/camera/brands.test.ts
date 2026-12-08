import { describe, expect, it } from "vitest";
import { BRANDS, brandFromManufacturer, brandOf, exampleUrl } from "./brands";

describe("camera-merken", () => {
  it("ONVIF-poort per merk: Reolink 8000, Tapo 2020, de meeste 80", () => {
    expect(brandOf("reolink")?.onvifPort).toBe(8000);
    expect(brandOf("tapo")?.onvifPort).toBe(2020);
    expect(brandOf("hikvision")?.onvifPort).toBe(80);
    expect(brandOf("")).toBeUndefined();
    expect(new Set(BRANDS.map((b) => b.id)).size).toBe(BRANDS.length);
  });

  it("voorbeeldadressen", () => {
    const reolink = brandOf("reolink")!;
    expect(exampleUrl(reolink, "192.168.1.20", "main")).toBe("rtsp://192.168.1.20:554/h264Preview_01_main");
    expect(exampleUrl(reolink, "192.168.1.20", "sub")).toBe("rtsp://192.168.1.20:554/h264Preview_01_sub");
    expect(exampleUrl(brandOf("hikvision")!, "10.0.0.5", "main")).toBe("rtsp://10.0.0.5:554/Streaming/Channels/101");
    expect(exampleUrl(brandOf("dahua")!, "10.0.0.6", "main")).toBe("rtsp://10.0.0.6:554/cam/realmonitor?channel=1&subtype=0");
    expect(exampleUrl(brandOf("foscam")!, "fe80::1", "sub")).toBe("rtsp://[fe80::1]:88/videoSub");
  });

  it("merk uit de fabrikant van ONVIF", () => {
    expect(brandFromManufacturer("Reolink")?.id).toBe("reolink");
    expect(brandFromManufacturer("HIKVISION")?.id).toBe("hikvision");
    expect(brandFromManufacturer("tp-link")?.id).toBe("tapo");
    expect(brandFromManufacturer("Onbekend BV")).toBeUndefined();
    expect(brandFromManufacturer(undefined)).toBeUndefined();
  });
});
