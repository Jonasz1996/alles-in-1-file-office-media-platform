# Changelog of the client apps

English · [Nederlands](CHANGELOG.nl.md)

Per app, what is new in each version. The version is shown in the app (Android: Settings → Apps;
desktop: "About this app") and on `/apps`.

## Android

- **0.8.5** — *Android TV*: on a TV the menu (Media, Music, Files, Conversations, Sync) sits on
  the left instead of at the bottom, reachable with the arrows, and the app is always dark. In
  the player the gear in the bar, or the Menu or CC key of the remote, opens the Subtitles and
  audio menu. The app has been in the TV launcher since 0.2.10.
- **0.8.4** — *Playback diagnostics*: in the player an *Info* button (i) at the top right, and
  *Info (diagnostics)* on the error screen. It shows what the platform decided (direct, remux or
  transcode, why, the source's container and codecs) and what the phone makes of it (video and
  audio decoder, picture and bitrate, dropped frames, time to first frame, the error), with
  *Copy* to pass it on. The same as the i button of the website, desktop app and TV.
- **0.8.3** — *Notification centre*: at the bottom of the Notification centre you choose per
  channel (media, clusterforge, ...) whether this phone follows it. Priority 5 (down or data
  loss) has a new Android channel with the alarm sound, which also sounds when the phone is on
  silent. The button *Settings for priority 5* turns on *Override Do Not Disturb*. Priority 4
  sounds normally, 3 and 2 are silent, and 1 gives no notification.
- **0.8.2** — *Update channel per device*: on the Sync tab, under Updates, choose *Receive test
  versions*. Off (default): only stable versions (a tag `clients-v*`). On: every new build of the
  main line. As long as there is no stable version, you get the test one.
- **0.8.1** — *Updates*: the app only offers an update with a higher build (versionCode) than the
  installed one, and discards a downloaded APK (with a notification) if it is not newer. That way
  an older build on the platform cannot roll your app back. Only builds of the main line or a tag
  `clients-v*` go to /apps and the release.
- **0.8.0** — *Jarvis*: a new tab for the voice assistant (plugin Jarvis on the platform). Say
  "Jarvis" and ask your question, or tap the orb; Jarvis reads its answer aloud and asks you to
  confirm a change with "yes" or "no". The app only asks for the microphone, and only for the
  pages of your own platform. Also as a shortcut (long-press the icon), as a tile in *Media
  car*, and via the assistant button or the voice button of a headset: choose the app for that in
  Android's settings (Default apps → Digital assistant), where your device allows it.
- **0.7.2** — *Player*: the buttons at the top right (subtitles and audio, chapters, cast) now
  disappear together with the rest of the controls after a few seconds, and come back on a tap or
  a key. The Subtitles and audio menu and the Chapters menu close by themselves after 8 seconds
  without touch or key, so they do not stay over the subtitles.
- **0.7.1** — *Navigation: fixes from the review of 0.6.0 and 0.7.0.* Navigating without
  permission for your location no longer crashes the app (first the request for access), and the
  location also arrives when location is turned on later. If you chose a destination before there
  was a location, the route now comes by itself. Arrived: after 20 seconds navigation stops by
  itself (GPS, notification and screen off). A route that was still being requested no longer
  overwrites a newer one. Maps: first a check for enough space, a failed download says why, half
  downloads (stopped or failed) are cleaned up, and resuming after an interruption only happens
  when the map on the platform is the same. Outside your offline maps the app shows the
  platform's map instead of an empty area. Android Auto: no more crash on older versions caused
  by two buttons with text, *Retry* when a route failed, and a message when there is no map. The
  notification while navigating shows no streets on the lock screen, and destinations and maps no
  longer go into the Google backup. Media car as home screen: *Back* first closes the list of
  apps.
- **0.7.0** — *Navigation in Android Auto*: the app is also a navigation app in the car. It shows
  the map (also offline), the next step with an arrow, the arrival time, *Where to?* (recent
  destinations, search with keyboard or voice) and a route preview with *Start*. The assistant's
  "Navigate to" works too. New icon *Media car*: a home screen for the car with a clock, the next
  step, large tiles (Navigation, Music, Conversations, Assistant, Live TV, Media) and all apps. It
  can become the default home screen. On the phone, Navigation now also shows the arrow of the
  next step.
- **0.6.0** — *Navigation* (the platform's plugin navigatie), via the button at the top right in
  Media: a map with your location, address search, route planning by car, bike or on foot (with
  traffic along the way and an alternative route to choose from) and navigation with spoken
  steps. Under *Maps* you fetch a region (Belgium, Benelux, ...) to the phone: then the map, your
  location and a route you already planned also work without network. Resumes after an
  interruption, Wi-Fi only by default, and *Update* when the platform has a newer map.
- **0.5.0** — *Notification centre* (the platform's plugin meldingen, for the admin): the bell at
  the top right in Media opens the status board (per application green/yellow/orange/red with the
  open problems) and the list of problems; tap = read, *Mark all read*, filter by channel, open
  or unread. Every 15 minutes new problems arrive as a notification on the phone: down or data
  loss (5) and degraded (4) with sound, warning and info (3, 2) silent, success (1) not at all. A
  solved problem removes its notification. Each level has its own notification channel in
  Android's settings (sound, vibration, Do Not Disturb as you like).
- **0.4.0** — *Find my device* (the platform's plugin toestel-zoeken), on the *Sync* tab: the
  phone reports its location every 15, 30 or 60 minutes, and on the Find my device page you make
  it ring (also when silent, until you tap *Stop* or 5 minutes pass), ask for a new location right
  away or show a message. With *Reachable right away* a command arrives within seconds. Works
  without Google services. Also: the unit tests compile again; that error held back the automatic
  build of a new APK.
- **0.3.0** — New tab *Conversations* (the platform's plugin gesprekken): chat and call with the
  other users, one-to-one and in groups, with video, file sharing and read receipts. It is the
  website's page in the app (the same WebRTC calls), without signing in again. Asks for
  microphone and camera access on the first call. When a call comes in while you are elsewhere in
  the app, the app jumps to Conversations; with the app closed the notification comes via ntfy.
- **0.2.58** — Files: for a Word, Excel or PowerPoint file *Edit in the browser* (the platform's
  editor), when office is on.
- **0.2.57** — Files: long-press → *Versions*: earlier contents of a file, with when and by whom;
  *Restore* puts an old version back (the current one is kept as a version).
- **0.2.56** — Files: photos show a thumbnail in the list instead of an icon.
- **0.2.55** — A file the app cannot show itself (docx, xlsx, zip, …) opens with another app on
  the phone (*Open with*) instead of only going to Downloads.
- **0.2.54** — Files: long-press → *Move* or *Copy to* another folder (browse from the top
  folder, *Here*).
- **0.2.53** — File search: the magnifier in Files searches by name and in the text (like the
  website); from a folder only in that folder.
- **0.2.52** — *Share link* shows the links that already exist (share again or revoke) and
  creates a new link without expiry, for 1 day or for 7 days.
- **0.2.51** — Files: *Trash* at the top of the top folder; what you deleted you can put back.
  Deleting for good stays on the website.
- **0.2.50** — Files: *Shared with me* at the top of the top folder, with what others share with
  you (from whom, and whether you may write).
- **0.2.49** — The first upload asks (Android 13+) once whether the app may show notifications:
  that way you also see the progress and the result outside the app.
- **0.2.48** — Uploads keep going off screen: switching tabs, swiping the app away or closing the
  share window no longer breaks off an upload. A notification shows the progress and the result.
- **0.2.47** — Search: the last five searches under the search field (only on this device, gone
  when signing out or with *Clear*).
- **0.2.46** — Sort files by name, date (newest first) or size (largest first); the choice is
  remembered.
- **0.2.45** — Files: long-press → *Save to phone* puts the file in Downloads, also a pdf, text
  or photo (those otherwise open in the app).
- **0.2.44** — Files: long-press → *Share link* creates a public view link (or gives the link that
  already exists) and opens Android's share sheet.
- **0.2.43** — App lock (Sync → Security): unlock with fingerprint, face or the device PIN;
  "Recent apps" then shows no content.
- **0.2.42** — Widget "Continue watching" on the home screen: the first three films or episodes;
  tap to continue watching.
- **0.2.41** — Music in the car: Android Auto shows the music libraries, albums and tracks (and
  what is offline).
- **0.2.40** — Uploads with progress: at the top of Files you see what is still going to the
  platform (upload, share, sync), with a percentage and a button to stop.
- **0.2.39** — Files: a pdf or text file (txt, md, csv, json, …) opens in the app instead of
  downloading.
- **0.2.38** — Files: a large folder opens right away; the files come in per 200 while scrolling.
- **0.2.37** — Search everything: the magnifier on the home screen searches all libraries at once
  (films, series, videos and music), with a row per library.
- **0.2.36** — Music offline: an "Offline" button on an album; the tracks then play from the
  device, also without a connection. The albums are on the offline page (play, remove).
- **0.2.35** — Viewing photos: an image in Files opens in the app; swipe to the next photo of the
  folder, pinch or double-tap to zoom, a button to download.
- **0.2.34** — Managing files: a new folder (button next to the path), and long-press a file or
  folder to rename it or move it to the trash.
- **0.2.33** — Music: a search field above the albums, searching title and artist (needs the
  server of this branch: `?q=` on the albums).
- **0.2.32** — Share to the platform: choose "To the platform" under Share in another app (photo,
  pdf, …); the file lands in the folder "Gedeeld vanaf Android" (Shared from Android).
- **0.2.31** — Offline: how much space the films take together, and "Clear all" (with a question
  first).
- **0.2.30** — Player errors in plain language (session expired, no access, format not supported,
  …) with what you can do; the technical code is behind it.
- **0.2.29** — Sort a library by title, new (recently added) or year; the app remembers the choice
  per library.
- **0.2.28** — Music: add an album to the queue with "Play next" or "Add to the end".
- **0.2.27** — Subtitles too early or too late: shift them in steps of 0.25 s in the subtitle
  choice; the platform remembers it per film (like on the website).
- **0.2.26** — Sign in via Authentik: a button on the sign-in screen when the platform has it on;
  signing in happens in the browser (Authentik's 2FA and passkeys work), and the app then gets its
  own tokens. Needs the server side (branch `…-sso-server`, on PR #46).
- **0.2.25** — Live TV: under each channel also what comes next, with the time.
- **0.2.24** — Accessibility: TalkBack reads for a poster whether you watched it or how far you
  got, and offers "Download for offline" as an action; the music bar's play button has a name.
- **0.2.23** — Offline: download a whole season at once (what you have not watched yet).
- **0.2.22** — Player: a film's chapters in a list (button top right), tap to jump.
- **0.2.21** — Series: the countdown to the next episode starts at the credits; Cancel lets you
  keep watching the credits.
- **0.2.20** — Choose the quality in the player (automatic, original, 1080p, 720p, 480p, whatever
  the server allows for that film). On mobile data at most 720p by default (can be turned off).
- **0.2.19** — Signing out cleans up: the music stops, the sleep timer turns off and the posters
  leave the cache.
- **0.2.18** — No visible change: contract tests with the server (the same JSON tested in the app
  and on the server), so an API change that breaks the app shows up right away.
- **0.2.17** — Shortcuts: long-pressing the icon gives Music, Offline and Live TV.
- **0.2.16** — Music: sleep timer in the queue (15, 30, 60 min or end of the track).
- **0.2.15** — Series: at the end of an episode the player counts down 10 s and starts the next
  one (Play now or Cancel).
- **0.2.14** — Player: double-tap left seeks 10 s back, right 10 s forward (also offline).
- **0.2.13** — Player: when the stream drops (e.g. a failover in the cluster), the app starts a
  new session at the same spot by itself (up to 3 times). If that fails, there is a Retry button.
- **0.2.12** — Security: the login no longer goes into the Google backup. If the app cannot read
  its login (e.g. after restoring to a new device), it asks you to sign in again instead of
  crashing.
- **0.2.11** — Posters load faster: they stay in a fixed cache (250 MB) and are not fetched again
  when the platform gives a newly signed address.
- **0.2.10** — Android TV: the app is in the TV launcher (with a banner) and can be used with the
  remote; whatever has focus gets a border.
- **0.2.9** — Subtitles: choose the size (small to very large) and a dark box in the audio and
  subtitle choice; the app remembers it, also for offline films.
- **0.2.8** — Music: a queue with previous/next, repeat and shuffle (tap the music bar).
- **0.2.7** — A warning on the sign-in screen when the platform uses http to a public address
  (your password then travels readable over the internet).
- **0.2.6** — Search in a media library (search field above the posters).
- **0.2.5** — Updates: the sha256 of the downloaded APK is checked; a damaged download is removed
  with a message.
- **0.2.4** — Picture-in-picture: press "home" during a film, offline film or live TV and the
  video keeps playing in a small window.
- **0.2.3** — Offline: download over Wi-Fi only (on by default) and the free space on the offline
  page.
- **0.2.2** — Chromecast: separate subtitles come along and switch without the film starting over.
- **0.2.1** — Offline watching counts on the platform as soon as there is a connection again.
- **0.2.0** — Choose the audio track and subtitles, music in the background, manage profiles
  ("Who's watching?"), films and episodes offline with subtitles, Chromecast, update check, fixed
  key (from now on every APK installs over the previous one; from 0.1 remove the old one once).
- **0.1.x** — First version: files, media, live TV, photos and folder sync.

## Desktop (Windows, Linux, macOS)

- **0.4.3** — *English*: if your computer is set to English, the window, the system tray, the
  notifications and the update questions are in English; otherwise in Dutch.
- **0.4.2** — *Signed updates*: the app only installs an update when the minisign signature
  matches the key in the app (and the sha256). The README explains how to recognise the Windows
  SmartScreen warning.
- **0.4.1** — *Update channel*: in Settings → About this app the checkbox *Receive test versions*.
  Off (default): only stable versions (a tag `clients-v*`). On: every new build of the main line.
  As long as there is no stable version, you get the test one.
- **0.4.0** — Sync client, part 2: **virtual files on Windows**, a separate choice in Settings.
  The folder `%USERPROFILE%\Platform` shows everything on the platform with a cloud icon in
  Explorer; opening downloads the file (check mark), *Always keep on this device* and *Free up
  space* work as with OneDrive (Cloud Files API, crate `cloud-filter`). A folder only asks for its
  contents when you open it; after every sync round new files appear. Read only in this version:
  Windows refuses deleting and renaming, and what you put in yourself does not go to the platform
  (the normal sync stays for that). Linux and macOS: not available.
- **0.3.0** — Sync client, part 1: a **local index** (SQLite, `index.sqlite` in the settings
  folder) instead of a JSON file per folder (an old state is read in once); a **window at the
  bottom right** while uploading and downloading (file, count, and briefly the outcome; turn it
  off with *Show progress* in the system tray); on Linux a **check mark in the file manager**
  (emblem via GIO, exclamation mark on a conflict); the Settings window shows how many files are
  synced. Next: files on demand (virtual) with cloud and check mark in Explorer on Windows.
- **0.2.14** — A notification when syncing fails, only the first time after a good round.
- **0.2.13** — Progress per file in the window: "Busy: video.mp4 (45% of 1.2 GB)".
- **0.2.12** — Log: a file per day (the last 7) with the start, rounds in which something changed,
  conflicts and errors. *Open log* in the window.
- **0.2.11** — Conflicts in the window: which file, when, and a button to open the folder (the
  copy with "conflict" in its name sits next to it). *Clear list* empties it.
- **0.2.10** — Skipping files: a `.platformignore` in the folder with patterns (`*.tmp`,
  `node_modules/`, `Work/old/*`). What is skipped stays on both sides.
- **0.2.9** — *Open folder* in the system tray and in the window: the synced folder in Explorer,
  Files or Finder.
- **0.2.8** — More than one folder: "Another folder" in the window; each folder gets its own
  folder on the platform and its own state.
- **0.2.7** — Limit bandwidth: in the window a limit in KB/s for uploading and downloading
  (0 = no limit), for a slow connection.
- **0.2.6** — A system notification when syncing finds a conflict, with the file name (both
  versions are kept).
- **0.2.5** — Pause syncing with a checkbox in the system tray (e.g. on a slow connection);
  turning it back on starts a round right away.
- **0.2.4** — Sign in via Authentik in the default browser (a button when signing in, if the
  platform has it on). Needs the server side (branch `…-sso-server`).
- **0.2.3** — The system tray tooltip says how the last sync went (what changed, or the error).
- **0.2.2** — Start at sign-in: a checkbox in the system tray; the app then starts in the system
  tray only.
- **0.2.1** — Updates: the sha256 of the installer is checked before installing.
- **0.2.0** — Update check (one minute after start, every 6 hours, and by hand in the system
  tray), "About this app" with the version.
- **0.1.x** — First version: sync folders with the platform, system tray.

## webOS (LG TV)

- **1.0.2** — The setup screen and the update message also in English, when the TV is set to
  English.
- **1.0.1** — Says once when there is a newer TV app (.ipk) on the platform. The setup screen no
  longer flashes briefly at start.
- **1.0.0** — The TV app opens the platform's TV mode; that is always the latest, so the app
  itself rarely needs an update.
