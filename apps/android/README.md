# apps/android: the Android app

English · [Nederlands](README.nl.md)

Phase 11, step 10 (built from 23-11-2026). Kotlin, Jetpack Compose, Media3/ExoPlayer and
WorkManager. One app for media (like Plex or Jellyfin) and your files (like the Nextcloud app).

## What it can do (0.4.0)

By topic; the version it arrived in is in brackets. What is new per version is in
[`apps/CHANGELOG.md`](../CHANGELOG.md); how to test it is in
`docs/fase-11/testlijst-client-apps.md` (development repo).

### Sign-in and account

- Platform address, email, password and the 2FA code. The tokens are stored encrypted
  (Android Keystore); the refresh token is replaced on every use.
- **Via Authentik** (0.2.26): a button on the sign-in screen when the platform has SSO on. You
  sign in in the browser (Authentik's 2FA and passkeys work) and come back to the app.
- A warning for an http address outside your own network (0.2.7).
- **Profiles:** "Who's watching?" with more than one profile; create and edit profiles (name,
  age rating, PIN) from a profile without parental lock.
- The login is not included in Android's backup; an unreadable login gives the sign-in screen
  instead of a crash (0.2.12). Signing out stops the music and clears the posters (0.2.19).

### Conversations (0.3.0)

- Tab *Conversations*: the platform's /gesprekken page (plugin Conversations) in a WebView, with
  the app's token through a bridge that only sees its own origin (`ui/Chat.kt`). Chat, share
  files (from Files or from the phone), calls with and without video. A call keeps going when
  you switch to another tab. Push notifications: via the ntfy app (plugin ntfy).

### Find my device (0.4.0)

- On the *Sync* tab: *Find my device on* (the platform's plugin Find my device). The device
  reports its location, battery and network every 15, 30 or 60 minutes (WorkManager, Android's
  own LocationManager: no Google services needed). Asks for location access, preferably
  *Allow all the time*.
- On the platform's Find my device page: *Ring* (alarm sound at full volume, also when silent,
  with vibration and a notification with *Stop*; silent by itself after 5 minutes), *Locate now*
  (a new location right away) and a message on the screen.
- *Reachable right away* (on by default): a silent notification keeps a connection open (SSE),
  so a command arrives within seconds. Without it: at the next report.
- The device has a key of its own (`tz_…`): it can still be found when the app's login
  expires. Signing out or *off* in the app turns it off on the platform; removing it on the page
  turns it off in the app. Code: `find/`.

### Films and series

- The home screen with rows (continue watching, next episode, recently added, per library),
  libraries and series with seasons.
- Search in a library (0.2.6) and sort by title, new or year (0.2.29, remembered per library).
- Posters with a fixed cache key and a 250 MB disk cache (0.2.11).
- TalkBack: posters say whether you watched them or how far you got (0.2.24).

### The player

- ExoPlayer, direct or HLS (remux/transcode) with the profile `android-exo`. Progress every 10 s
  and on pause, stop and end.
- Choose audio and subtitles (button top right), with style (size, dark box, 0.2.9) and a delay
  in steps of 0.25 s that the platform remembers per film (0.2.27).
- Choose the quality; 720p by default on mobile data (0.2.20).
- Skip intro; next episode with a countdown (0.2.15), from the credits (0.2.21).
- Chapters in a list (0.2.22). Double-tap left or right seeks 10 s (0.2.14); playback speed
  under the gear.
- Picture-in-picture for films, offline and live TV (0.2.4).
- Recovers by itself after a cluster failover, with a Retry button (0.2.13). Errors in plain
  language, with what you can do (0.2.30).
- **Chromecast:** the cast button (Default Media Receiver). The Chromecast fetches the stream
  from the platform itself, so it must be able to reach the address. Always HLS with H.264 and
  AAC stereo; text subtitles come along (0.2.2), the server burns in image subtitles. Without
  Google Play services there is no cast button.

### Offline

- A download button per film and episode, or a whole season at once (0.2.23). The subtitles
  come along (.vtt); the list shows what is still coming in.
- Progress goes to the platform as soon as there is a connection again (0.2.1).
- Wi-Fi only (on by default) and the free space (0.2.3); how much the films take and
  "Clear all" (0.2.31).

### Music

- A tab of its own with libraries, albums and tracks; search by album or artist (0.2.33).
- Keeps playing in the background (notification, lock screen, headphones), with a bar at the
  bottom.
- Queue with repeat and shuffle (0.2.8); an album "Play next" or "Add to the end" (0.2.28);
  sleep timer (0.2.16).

### Live TV

- The platform's channels (IPTV) with favourites, groups and what is on now and next (0.2.25).

### Files

- Open folders, download (to Downloads) and upload.
- **Share to the platform** (0.2.32): in another app Share → "To the platform"; the file lands
  in the folder "Shared from Android" (on a phone in another language than English: "Gedeeld
  vanaf Android", the language of the app).
- **Sync** in the background (every hour, Wi-Fi only by default): camera upload to
  "Camera-uploads", and one folder of the device kept equal in both directions with a folder on
  the platform, with conflict copies and the trash (`sync/FolderSync.kt`).

### Device

- **Android TV** (0.2.10): the same APK, in the TV launcher; control it with the remote.
- Shortcuts on the icon: music, offline, live TV (0.2.17).
- **Updates:** at start the app asks the platform for the latest version; after the download it
  checks the sha256 (0.2.5).
- **Fixed debug key** (`debug.keystore`): from 0.2 on every new APK installs over the previous
  one. From 0.1 to 0.2 you have to remove the old app once.

## Building

No Android Studio needed: GitHub builds the APK on every push to `apps/android` (workflow
**Android-app**). Download it under Actions → the latest run → Artifacts → `platform-android`.

- `platform-android-debug.apk`: always; installable (allow "unknown sources").
- `platform-android.apk`: only when the key is stored as a secret in the repo
  (`ANDROID_KEYSTORE_B64`, `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS`, `ANDROID_KEY_PASSWORD`).
  A fixed key is needed to install later updates over the old app.

Building it yourself also works: `./gradlew assembleDebug` (needs JDK 17 and the Android SDK).

## On the download page

Automatically: the workflow puts every build of `main`, the integration branch or a tag
`clients-v*` in the repo's release `clients` (other branches: only as an artifact), and the
platform fetches the latest from there by itself (at start and every 6 hours;
`app/client_fetch.py`) into the folder `apps` of its data. The page `/apps` then serves them from
its own server. To fetch right away: an admin calls `POST /api/v1/apps/refresh`.

## Licence

GNU AGPL-3.0, like the rest of the platform: see [LICENSE](../../LICENSE).
