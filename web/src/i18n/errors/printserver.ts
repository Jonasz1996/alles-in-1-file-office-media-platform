// Foutcodes van de printserver (plugin printserver; app/routers/printserver.py). De Nederlandse
// tekst komt van de server, dit is de Engelse.
export default {
  printserver_starting: { en: "The print server is still starting; try again in a moment" },
  cups_unreachable: { en: "CUPS cannot be reached: is the printserver container running?" },
  cups_error: { en: "CUPS refused this" },
  job_not_yours: { en: "This is not your print job" },
  printer_not_found: { en: "This printer does not exist or you may not print on it" },
  not_printable: { en: "The printer cannot read this kind of file; convert it to PDF first" },
  ppd_missing: { en: "Upload the PPD first" },
  printer_invalid: { en: "These printer settings are not valid" },
  ppd_too_big: { en: "A PPD is at most 4 MB" },
  ppd_invalid: { en: "This is not a PPD file" },
  printserver_folder: { en: "The folder shared with the printserver container is not writable" },
  discover_timeout: { en: "No answer from the printserver container (network search)" },
  uri_invalid: { en: "This address is not valid" },
} satisfies Record<string, { en: string }>;
