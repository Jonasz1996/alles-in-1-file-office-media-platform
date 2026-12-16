// Foutcodes van de API die overal kunnen voorkomen, plus elke code die een vast contract
// noemt (de codes van ItemResult, account_disabled, invalid_input, not_logged_in). Elke code
// staat in precies één catalogus (api/tests/test_error_catalog.py). {naam} wordt ingevuld uit
// de params van de fout.
export default {
  not_found: { en: "Not found" },
  db_unavailable: { en: "The database is briefly unreachable. Please try again in a moment." },
  read_only: { en: "You can only view this" },
  owner_only: { en: "Only the owner can do that" },
  share_root: {
    en: "This was shared with you; only the owner can rename, move or delete it",
  },
  cross_owner: {
    en: "Moving only works within one owner's files; copy it instead",
  },
  name_taken: { en: "Something with this name already exists" },
  into_itself: { en: "A folder cannot be placed inside itself" },
  trashed: { en: "This is in the trash" },
  not_trashed: { en: "This is not in the trash" },
  too_many: { en: "Too many items at once (more than {max})" },
  album: { en: "This is not possible for an album" },
  not_own: { en: "You can only add your own files" },
  not_media: { en: "Only photos and videos can be added" },
  already: { en: "This is already there" },
  account_disabled: { en: "Your account has been blocked; ask your administrator" },
  invalid_input: { en: "Invalid input" },
  not_logged_in: { en: "You are not logged in" },
  guest: {
    en: "Guests have no files of their own; you only see what has been shared with you",
  },
  invalid_name: { en: "Invalid name" },
  folder_not_found: { en: "Folder not found" },
  no_room: { en: "Not enough storage quota" },
  no_room_owner: {
    en: "{owner} has run out of storage space; ask them to make room",
  },
  too_large: { en: "The file is too large" },
  too_large_or_quota: { en: "The file is too large or the quota is full" },
  body_timeout: { en: "Nothing arrived for too long; please try again" },
  rate_limited: { en: "Too many attempts; please try again later" },
  // Geen code van de API: een aanvraag van een overzicht in Beheer of Weer die te lang duurde
  // (admin/usePolling.ts, PollTimeout)
  poll_timeout: { en: "No answer within {seconds} s" },
  moved: {
    en: "The file was renamed, moved or deleted in the meantime; please try again",
  },
  no_free_name: { en: "No free name could be found" },
  root: { en: "This is not possible for your home folder" },
  not_a_file: { en: "This only works for a file" },
  not_a_folder: { en: "This only works for a folder" },
  wrong_token: { en: "This link belongs to another file" },
  user_not_found: { en: "User not found" },
  group_not_found: { en: "Group not found" },
  // Een eindpunt van fase 6 dat zijn pakket nog niet gebouwd heeft (501, app/routers/stubs.py)
  not_built: { en: "This is not available yet" },
  // Van de web-app zelf (api.ts): geen verbinding, en een fout zonder tekst van de server
  network: { en: "No connection to the server. Please try again." },
  http_error: { en: "Error {status}" },
  // Algemene codes (fase 11)
  conflict: { en: "This is not possible in its current state" },
  forbidden: { en: "You are not allowed to do this" },
  unauthorized: { en: "Not signed in or the token is not valid" },
  clients_fetch: { en: "Fetching the apps from GitHub failed" },
  clients_dir: { en: "The apps cannot be stored: the server may not write to its apps folder" },
  editor_missing: { en: "This editor is not part of this installation" },
  // Agenda in de web-app (BACKLOG punt 17; api/app/routers/agenda.py). Hier en niet in een eigen
  // catalogus: elk bestand is een extra lader in de eerste lading, en die zit aan het budget.
  agenda_changed: { en: "The appointment was changed in the meantime. Reload and try again." },
  agenda_repeats: { en: "Change a repeating appointment or a task in your calendar app" },
  agenda_import_empty: { en: "There are no appointments or contacts in that file" },
  agenda_read_only: { en: "You can only read this" },
  agenda_subscribe_failed: { en: "Subscribing to that address did not work" },
  agenda_subscription_exists: { en: "You already subscribe to this: {name}" },
  agenda_not_subscription: { en: "Only a subscription is refreshed" },
  afval_bron: { en: "recycleapp.be could not be reached" },
  agenda_feed_subscription: { en: "A subscription already has its own address" },
  agenda_takeover_failed: { en: "Taking over from that address did not work" },
  comment_empty: { en: "A comment cannot be empty" },
  via_group: { en: "This was shared with a group: ask the owner" },
  not_yours: { en: "Only the author or the owner can remove this" },
  // Statusadres in het LAN (plugin statusadres, docs/statusadres.md)
  lan_only: { en: "This address only answers on your own network" },
} satisfies Record<string, { en: string }>;
