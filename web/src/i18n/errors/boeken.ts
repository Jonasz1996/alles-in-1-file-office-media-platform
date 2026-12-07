// Foutcodes van Boeken (plugin boeken; app/routers/boeken.py). De Nederlandse tekst komt van de
// server, dit is de Engelse.
export default {
  boeken_download_off: { en: "Set up qBittorrent and Prowlarr first (Admin)" },
  boeken_openlibrary: { en: "Open Library cannot be reached right now" },
  boeken_library: { en: "This Books library does not exist (anymore)" },
  boeken_author_exists: { en: "This author is already in the library" },
  boeken_no_key: { en: "This author does not come from Open Library" },
  boeken_book_exists: { en: "This book is already in the library" },
  boeken_search: { en: "Searching failed; try again later" },
  boeken_qbit: { en: "qBittorrent refused the download or cannot be reached" },
  boeken_importing: { en: "This is being imported right now; please wait" },
  boeken_readarr: { en: "Readarr cannot be reached or refuses the API key" },
  // Een bibliotheek Boeken maken terwijl de plugin uit staat (app/media/errors.py)
  media_books_off: { en: "Turn on the plugin Books first" },
} satisfies Record<string, { en: string }>;
