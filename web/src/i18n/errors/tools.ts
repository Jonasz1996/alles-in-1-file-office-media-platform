// Foutcodes van de PDF-tools op /tools (api/app/routers/pdf_tools.py).
export default {
  pdf_unreadable: { en: "This is not a readable PDF" },
  pdf_password: { en: "This PDF has a password; please enter it" },
  pdf_pages: { en: "Those pages do not exist in this document" },
  pdf_too_many: { en: "Too many pages (at most 2000)" },
  pdf_image: { en: "One of the images could not be read" },
  pdf_timeout: { en: "This took too long; try fewer pages" },
} satisfies Record<string, { en: string }>;
