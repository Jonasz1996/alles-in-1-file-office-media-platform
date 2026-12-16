# apps/desktop: the app for Windows, Linux, Linux phones and macOS

English · [Nederlands](README.nl.md)

Phase 11, step 11 (built from 23-11-2026). Tauri 2: a small Rust program with the system's own
window (WebView2 on Windows, WebKitGTK on Linux). The same features as the Android app:

- **The platform in a window of its own:** files, photos, media with the player (upscaling in
  the player, subtitles). The window shows the platform's own web app, so every platform update
  is there right away.
- **Sync in the background** (`src-tauri/src/sync.rs`): one folder of this computer kept equal
  in both directions with a folder on the platform (same name), like the Nextcloud client. Every
  15 minutes (adjustable) and a few seconds after a change in the folder. Conflicts become a copy
  ("name (conflict …)"); deleting goes to the platform's trash.
- **Updates** (0.2, `src-tauri/src/update.rs`): one minute after start and every 6 hours the app
  asks the platform which version it has (`GET /api/v1/apps/versions`). If that is newer, it asks
  "Update now?". Windows: download and start the installer (the app closes and comes back
  updated). Linux and macOS: download and open the package (.deb, .dmg). Not signed in for
  syncing: the window opens `/apps`. By hand: "Check for updates" in the system tray or on the
  Settings page.
- **Start at sign-in (0.2.2):** a checkbox in the system tray menu. The app then starts without a
  window (`--verborgen`) and syncs. Windows: registry (Run), Linux:
  `~/.config/autostart/platform.desktop`, macOS: `~/Library/LaunchAgents/org.platform.desktop.plist`.
- **System tray:** closing the window keeps the app running; the menu there has Open platform,
  Settings, Sync now and Quit.

The settings (address, the refresh token, the folder) are in `%APPDATA%\org.platform.desktop`
(Windows) or `~/.config/org.platform.desktop` (Linux), readable only by the user.

## Virtual files (Windows, 0.4.0)

A separate choice next to the normal sync (Settings → *Virtual files*): the folder
`%USERPROFILE%\Platform` is a sync root of the Cloud Files API (`src-tauri/src/virtueel.rs`,
crate `cloud-filter`). Windows asks for the contents of a folder (`fetch_placeholders`) and of a
file (`fetch_data`) only when someone opens them; the app fetches them from the platform. Read
only: the filter does not allow deleting or renaming. Turning it off removes the registration
with Windows; the folder itself stays (you may delete it afterwards).

## Signed updates (0.4.2)

Every update is signed with **minisign** (the same as Tauri's updater). The workflow signs the
files with the secret key from the repo's secrets and puts `<file>.sig` in the release. The app
has the public key built in (`src-tauri/src/signature.rs`) and installs an update only when both
the sha256 and the signature match. A build without a key only checks the sha256. Setting up the
key: `docs/runbooks/client-apps.md` (development repo).

## Recognising the SmartScreen warning (Windows)

The installer has no code-signing certificate (that costs money every year). So the first time
Windows shows a blue window **"Windows protected your PC"**. This is how you recognise the real
app:

1. You downloaded the file yourself from **/apps on your own platform** (or the app itself asked
   to update). A file from an email, chat or another site: do not open it.
2. Click **More info**. The app is called `platform-windows.exe` and the publisher is
   **Unknown publisher**. Another name or another publisher: do not run it.
3. To be sure: compare the sha256 (PowerShell: `Get-FileHash .\platform-windows.exe`) with
   `windows` at `<platform>/api/v1/apps/sha256`.
4. Then **Run anyway**. Updating from within the app no longer asks this every time: the app
   checks the signature itself before it installs.

## Building

GitHub builds on every push to `apps/desktop` (workflow **Desktop-app**):

- `platform-windows.exe`: installer for Windows 10 and 11 (per user, without admin rights). Not
  signed with a code-signing certificate: Windows SmartScreen asks "Run anyway" the first time
  (see above how to recognise the real one).
- `platform-linux.deb`: for Debian 12+, Ubuntu 22.04+ (`sudo apt install ./platform-linux.deb`).
- `platform-linux-arm64.deb` (step 12): the same app for arm64, built on a GitHub arm runner. For
  phones with Droidian or postmarketOS (Phosh, Plasma Mobile) and e.g. a Raspberry Pi. On a phone
  (recognised by `XDG_CURRENT_DESKTOP`, or with `PLATFORM_MOBIEL=1`) there is no system tray:
  closing stops the app, and the shortcut **Platform settings** (`platform-desktop
  --instellingen`) opens the settings. The window fits from 320 px wide; the platform's web app
  is already suited to a phone.
- `platform-macos.dmg` (step 12): for macOS 11+, Intel and Apple silicon in one app. Only ad-hoc
  signed: Apple registration (Developer Program) costs money. The first time macOS only opens it
  after System Settings → Privacy & Security → Open Anyway; if macOS says the app is damaged,
  run `xattr -cr /Applications/Platform.app`.

iPhone and iPad get no app of their own: an app in the App Store needs a paid account (Apple
Developer Program, 99 dollars a year), and with a free Apple ID an own app only works for 7 days
and has to be reinstalled with a Mac and Xcode. Instead: the platform itself is a web app; in
Safari → Share → Add to Home Screen it sits on the home screen as an app.

Building it yourself: Rust, Node 22 and on Linux `libwebkit2gtk-4.1-dev
libayatana-appindicator3-dev librsvg2-dev`, then `npx @tauri-apps/cli@2 build` in this folder.

## On the download page

Automatically: the workflow puts every build in the repo's release `clients`, and the platform
fetches the latest from there by itself (at start and every 6 hours; `app/client_fetch.py`) into
the folder `apps` of its data. The page `/apps` then serves them from its own server. To fetch
right away: an admin calls `POST /api/v1/apps/refresh`.

## Licence

GNU AGPL-3.0, like the rest of the platform: see [LICENSE](../../LICENSE).
