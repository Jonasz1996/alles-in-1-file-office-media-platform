# Updating

## Releases

Versions follow [semantic versioning](https://semver.org): `MAJOR.MINOR.PATCH`. Every release has
notes on GitHub and in [`CHANGELOG.md`](https://github.com/jbogaert-labs/alles-in-1-file-office-media-platform/blob/main/CHANGELOG.md).
*Admin → About & updates* shows your version (with commit and build date), checks for new
releases and shows their notes.

![About & updates](assets/screenshots/updates-en.png)

## One click (full install, without ClusterForge)

Open the release under *Admin → About & updates* and press **Update to vX.Y.Z**. Then:

1. a backup of the database and settings is made;
2. the new version is built and started (the platform is away for a few minutes);
3. a health check runs;
4. if anything fails, the previous version and the backup are restored automatically.

The page shows each step and the log. The work is done by a small service on the host
(`platform-zelfupdate.path`) that only accepts a version tag; the code always comes from the git
source of your server.

By hand, the same as before: run the install script again (newest version), or pin a version with
`curl … | PLATFORM_SRC_REF=v1.2.3 bash`.

## One-line install

Run the same command again; your `.env` and data are kept:

```bash
curl -fsSL https://docs.jbogaert.be/alles-in-1-file-office-media-platform/install.sh | bash
```

On Windows: `irm https://docs.jbogaert.be/alles-in-1-file-office-media-platform/install.ps1 | iex`. By hand: `docker compose pull && docker compose up -d`
in the folder with `compose.yaml`.

## With ClusterForge

**Do not update from the platform**: the page shows "Managed by ClusterForge" and hides the button.
The page lists the exact steps with the newest tag filled in:

1. *Databases → platform → Dumps → Dump nu*, and wait until the dump is good.
2. *Clusters → your cluster → Specificatie → Wijzigen… → Versie*: the tag → *Toepassen*.
3. *Commando's → Platform bijwerken* and *Platform terug*: the tag in the script address → *Bewaren*.
4. *Commando's → Platform bijwerken → Uitvoeren…* on all nodes. If it says `NOG NIET KLAAR`, run it again.
5. Reload the page with Ctrl+Shift+R.

Back to the previous version: *Commando's → Platform terug* on the whole cluster. ClusterForge
updates itself with its own self-update.
