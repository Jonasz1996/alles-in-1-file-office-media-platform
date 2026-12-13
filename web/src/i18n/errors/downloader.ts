// Foutcodes van de Downloader (plugin downloader; app/routers/downloader.py). De Nederlandse
// tekst komt van de server, dit is de Engelse.
export default {
  downloader_no_links: { en: "No links found" },
  downloader_scan_off: { en: "The virus scan is off (Admin → Plugins)" },
  downloader_too_many: { en: "Too many downloads in the queue at once" },
} satisfies Record<string, { en: string }>;
