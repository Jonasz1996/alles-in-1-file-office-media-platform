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
  boeken_list: { en: "This list cannot be read (check the address, or the file)" },
  boeken_list_full: { en: "There are already as many lists as allowed" },
  boeken_bulk_action: { en: "This action is not possible here" },
  boeken_merge: { en: "These cannot be merged" },
  boeken_usenet: { en: "The usenet downloader cannot be reached or refuses the login" },
  boeken_busy: { en: "The Books round is busy right now; try again in a moment" },
  // Lezen, luisteren en Mijn boeken (deel 2, 13-12; app/routers/boeken_lezen.py)
  boeken_import: { en: "This is not an export from Goodreads or The StoryGraph" },
  boeken_no_audio: { en: "There is no audiobook of this book" },
  boeken_mail_off: { en: "Turn on the plugin Mail and add a mail account" },
  boeken_ereader: { en: "Fill in the address of your e-reader first" },
  boeken_not_ebook: { en: "Only an e-book of this book can go to your e-reader" },
  boeken_too_big: { en: "This file is too big to mail (50 MB at most)" },
  boeken_ereader_send: { en: "Sending failed: check your mail account (Mail)" },
  // Een bibliotheek Boeken maken terwijl de plugin uit staat (app/media/errors.py)
  media_books_off: { en: "Turn on the plugin Books first" },
} satisfies Record<string, { en: string }>;
