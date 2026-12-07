// Wat er in een QR-code staat (plugin qr-codes): per soort de tekst die telefoons herkennen.
// Puur: geen React, zodat de tests elk formaat nakijken.

export type QrKind = "url" | "text" | "wifi" | "contact" | "email" | "sms" | "phone" | "geo" | "event";
export const KINDS: readonly QrKind[] = ["url", "text", "wifi", "contact", "email", "sms", "phone", "geo", "event"];

export type Fields = Record<string, string>;

/** Escapen voor WIFI: en MECARD-achtige formaten (\ ; , : "). */
export function escWifi(s: string): string {
  return s.replace(/([\\;,:"])/g, "\\$1");
}

/** Escapen voor vCard en iCalendar (\ ; , en nieuwe regels). */
export function escV(s: string): string {
  return s.replace(/\\/g, "\\\\").replace(/;/g, "\\;").replace(/,/g, "\\,").replace(/\r?\n/g, "\\n");
}

/** Een link zonder schema krijgt https:// (een telefoon opent anders een zoekopdracht). */
export function normalizeUrl(u: string): string {
  const s = u.trim();
  if (!s) return "";
  return /^[a-z][a-z0-9+.-]*:/i.test(s) ? s : `https://${s}`;
}

/** "2026-12-24T18:30" (datetime-local) → "20261224T183000" (iCalendar, lokale tijd). */
export function icsTime(local: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})(?:T(\d{2}):(\d{2}))?/.exec(local.trim());
  if (!m) return "";
  return m[4] ? `${m[1]}${m[2]}${m[3]}T${m[4]}${m[5]}00` : `${m[1]}${m[2]}${m[3]}`;
}

function phone(s: string): string {
  return s.replace(/[^\d+*#]/g, "");
}

/** De tekst voor de QR-code; leeg als het verplichte veld nog ontbreekt. */
export function build(kind: QrKind, f: Fields): string {
  const v = (k: string) => (f[k] ?? "").trim();
  switch (kind) {
    case "url":
      return normalizeUrl(v("url"));
    case "text":
      return f.text ?? "";
    case "wifi": {
      if (!v("ssid")) return "";
      const sec = v("sec") || "WPA";
      const pass = sec === "nopass" ? "" : `P:${escWifi(f.pass ?? "")};`;
      return `WIFI:T:${sec};S:${escWifi(f.ssid ?? "")};${pass}${f.hidden === "1" ? "H:true;" : ""};`;
    }
    case "contact": {
      const first = v("first");
      const last = v("last");
      if (!first && !last && !v("org")) return "";
      const lines = ["BEGIN:VCARD", "VERSION:3.0", `N:${escV(last)};${escV(first)};;;`, `FN:${escV([first, last].filter(Boolean).join(" ") || v("org"))}`];
      if (v("org")) lines.push(`ORG:${escV(v("org"))}`);
      if (v("jobtitle")) lines.push(`TITLE:${escV(v("jobtitle"))}`);
      if (v("mobile")) lines.push(`TEL;TYPE=CELL:${phone(v("mobile"))}`);
      if (v("tel")) lines.push(`TEL;TYPE=WORK,VOICE:${phone(v("tel"))}`);
      if (v("email")) lines.push(`EMAIL:${v("email")}`);
      if (v("web")) lines.push(`URL:${normalizeUrl(v("web"))}`);
      if (v("street") || v("city") || v("zip") || v("country")) {
        lines.push(`ADR;TYPE=WORK:;;${escV(v("street"))};${escV(v("city"))};;${escV(v("zip"))};${escV(v("country"))}`);
      }
      if (v("note")) lines.push(`NOTE:${escV(v("note"))}`);
      lines.push("END:VCARD");
      return lines.join("\r\n");
    }
    case "email": {
      if (!v("to")) return "";
      const q = new URLSearchParams();
      if (v("subject")) q.set("subject", v("subject"));
      if (f.body) q.set("body", f.body);
      const qs = q.toString().replace(/\+/g, "%20");
      return `mailto:${v("to")}${qs ? `?${qs}` : ""}`;
    }
    case "sms":
      if (!v("number")) return "";
      return `SMSTO:${phone(v("number"))}:${f.message ?? ""}`;
    case "phone":
      return v("number") ? `tel:${phone(v("number"))}` : "";
    case "geo": {
      const lat = Number(v("lat").replace(",", "."));
      const lon = Number(v("lon").replace(",", "."));
      if (!v("lat") || !v("lon") || !Number.isFinite(lat) || !Number.isFinite(lon)) return "";
      if (Math.abs(lat) > 90 || Math.abs(lon) > 180) return "";
      return `geo:${lat},${lon}${v("label") ? `?q=${lat},${lon}(${encodeURIComponent(v("label"))})` : ""}`;
    }
    case "event": {
      const start = icsTime(v("start"));
      if (!v("title") || !start) return "";
      const end = icsTime(v("end"));
      const lines = ["BEGIN:VEVENT", `SUMMARY:${escV(v("title"))}`, `DTSTART:${start}`];
      if (end) lines.push(`DTEND:${end}`);
      if (v("location")) lines.push(`LOCATION:${escV(v("location"))}`);
      if (v("description")) lines.push(`DESCRIPTION:${escV(v("description"))}`);
      lines.push("END:VEVENT");
      return lines.join("\r\n");
    }
  }
}

/** Een bestandsnaam voor het resultaat: qr-<soort>-<iets herkenbaars>. */
export function fileStem(kind: QrKind, f: Fields): string {
  const hint = kind === "url" ? normalizeUrl(f.url ?? "").replace(/^https?:\/\//, "") : kind === "wifi" ? f.ssid : kind === "contact" ? [f.first, f.last].filter(Boolean).join(" ") || f.org : kind === "event" ? f.title : "";
  const slug = (hint ?? "")
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/[^a-zA-Z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 40)
    .toLowerCase();
  return slug ? `qr-${kind}-${slug}` : `qr-${kind}`;
}
