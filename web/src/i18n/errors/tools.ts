// Foutcodes van /tools: de PDF-tools (api/app/routers/pdf_tools.py) en Vertalen.
export default {
  pdf_unreadable: { en: "This is not a readable PDF" },
  pdf_password: { en: "This PDF has a password; please enter it" },
  pdf_pages: { en: "Those pages do not exist in this document" },
  pdf_too_many: { en: "Too many pages (at most 2000)" },
  pdf_image: { en: "One of the images could not be read" },
  pdf_ocr: { en: "Text recognition failed (is the media worker on, with OCR?)" },
  pdf_ocr_locked: { en: "Remove the password first (Remove password), then text recognition" },
  pdf_ocr_pages: { en: "At most 100 pages at a time; choose fewer pages" },
  pdf_no_images: { en: "There are no images on these pages" },
  pdf_no_bookmarks: { en: "This PDF has no bookmarks (at that level)" },
  pdf_no_attachments: { en: "This PDF has no attachments" },
  pdf_no_text: { en: "This PDF has no text (a scan?): run Text recognition (OCR) first" },
  pdf_redact_none: { en: "Those words are not in this PDF (as text)" },
  pdf_redact_many: { en: "Too many matches to redact (at most 500)" },
  pdf_timeout: { en: "This took too long; try fewer pages" },
  // Vertalen (api/app/routers/translate.py)
  translate_off: { en: "Translation has not been set up yet" },
  translate_unreachable: { en: "The translation server cannot be reached" },
  translate_failed: { en: "Translation failed" },
  translate_format: { en: "Only text (.txt, .md), subtitles (.srt, .vtt), documents (.docx, .odt) and PDFs from Files" },
  translate_no_text: { en: "No text found in this PDF, not even with text recognition" },
  // Virusscan (api/app/routers/virusscan.py)
  virusscan_unreachable: { en: "The virus scanner (ClamAV) cannot be reached: {cause}" },
  // Omzetten (api/app/routers/convert_tools.py)
  convert_unreadable: { en: "This image could not be read" },
  convert_too_big: { en: "This image has too many pixels" },
  convert_logo: { en: "The logo could not be read" },
  convert_failed: { en: "Saving in this format failed" },
  convert_ext: { en: "Replacing only works in the same format; make a copy instead" },
  // Archieven (api/app/routers/archive_tools.py)
  archive_unreadable: { en: "This archive could not be read" },
  archive_too_many: { en: "Too many items in this archive (at most 10,000)" },
  archive_empty: { en: "This archive is empty" },
  archive_too_big: { en: "Unpacked, this archive is too big" },
  mac_no_data: { en: "The list of manufacturers could not be fetched (internet?)" },
  convert_no_worker: { en: "The media worker is not running; converting is not possible right now" },
} satisfies Record<string, { en: string }>;
