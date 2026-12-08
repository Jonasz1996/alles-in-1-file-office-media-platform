// Merken van camera's (bugfixronde 8/12 punt 10): de ONVIF-poort, de RTSP-poort en de paden van
// de hoofd- en substream, met een hint waar je ONVIF en RTSP aanzet. Een Reolink antwoordt op
// poort 80 wel, maar zonder ONVIF (404): daar is het 8000. Zie ook docs/camera.md.

import type { MessageKey } from "../i18n";

export interface Brand {
  id: string;
  name: string;
  /** Andere merken met dezelfde firmware (zelfde poorten en paden) */
  also?: string;
  /** Zo heet de fabrikant in ONVIF (GetDeviceInformation), in kleine letters */
  makers: readonly string[];
  onvifPort: number;
  rtspPort: number;
  main: string;
  sub: string;
  hint: MessageKey;
}

// prettier-ignore
export const BRANDS: readonly Brand[] = [
  { id: "reolink", name: "Reolink", makers: ["reolink"], onvifPort: 8000, rtspPort: 554, main: "/h264Preview_01_main", sub: "/h264Preview_01_sub", hint: "camera.brands.reolink" },
  { id: "hikvision", name: "Hikvision", also: "HiLook, Annke", makers: ["hikvision", "hilook", "annke"], onvifPort: 80, rtspPort: 554, main: "/Streaming/Channels/101", sub: "/Streaming/Channels/102", hint: "camera.brands.hikvision" },
  { id: "dahua", name: "Dahua", also: "Amcrest", makers: ["dahua", "amcrest"], onvifPort: 80, rtspPort: 554, main: "/cam/realmonitor?channel=1&subtype=0", sub: "/cam/realmonitor?channel=1&subtype=1", hint: "camera.brands.dahua" },
  { id: "tapo", name: "TP-Link Tapo", also: "VIGI", makers: ["tp-link", "tapo", "vigi"], onvifPort: 2020, rtspPort: 554, main: "/stream1", sub: "/stream2", hint: "camera.brands.tapo" },
  { id: "axis", name: "Axis", makers: ["axis"], onvifPort: 80, rtspPort: 554, main: "/axis-media/media.amp", sub: "/axis-media/media.amp?resolution=640x360", hint: "camera.brands.axis" },
  { id: "foscam", name: "Foscam", makers: ["foscam"], onvifPort: 888, rtspPort: 88, main: "/videoMain", sub: "/videoSub", hint: "camera.brands.foscam" },
  { id: "uniview", name: "Uniview", makers: ["uniview", "unv"], onvifPort: 80, rtspPort: 554, main: "/unicast/c1/s0/live", sub: "/unicast/c1/s1/live", hint: "camera.brands.uniview" },
];

export function brandOf(id: string | undefined): Brand | undefined {
  return BRANDS.find((b) => b.id === id);
}

/** Het merk uit wat ONVIF als fabrikant geeft, of undefined. */
export function brandFromManufacturer(manufacturer: string | undefined): Brand | undefined {
  const m = (manufacturer ?? "").trim().toLowerCase();
  if (!m) return undefined;
  return BRANDS.find((b) => b.makers.some((k) => m.includes(k)));
}

/** rtsp://<host>:<poort><pad>, een IPv6-adres tussen haken. */
export function exampleUrl(brand: Brand, host: string, which: "main" | "sub"): string {
  const h = host.includes(":") && !host.startsWith("[") ? `[${host}]` : host;
  return `rtsp://${h}:${brand.rtspPort}${which === "main" ? brand.main : brand.sub}`;
}
