// Foutcodes van /tools: de PDF-tools (api/app/routers/pdf_tools.py) en Vertalen.
export default {
  pdf_unreadable: { en: "This is not a readable PDF" },
  pdf_password: { en: "This PDF has a password; please enter it" },
  pdf_pages: { en: "Those pages do not exist in this document" },
  pdf_too_many: { en: "Too many pages (at most 2000)" },
  pdf_image: { en: "One of the images could not be read" },
  pdf_timeout: { en: "This took too long; try fewer pages" },
  // Vertalen (api/app/routers/translate.py)
  translate_off: { en: "Translation has not been set up yet" },
  translate_unreachable: { en: "The translation server cannot be reached" },
  translate_failed: { en: "Translation failed" },
  translate_format: { en: "Only text (.txt, .md) and subtitles (.srt, .vtt)" },
} satisfies Record<string, { en: string }>;
