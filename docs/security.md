# Security

## Reporting a vulnerability

Please do not open a public issue for a security problem. Report it privately on GitHub:
*Security → Report a vulnerability* on the repository. Mention what you found, how to reproduce it
and the version from *Admin → About & updates*. You get an answer within 7 days.

Only the latest release gets security fixes, so keep the platform up to date
([Updating](updating.md)).

## What the platform does for you

- **Two-factor authentication** is required for every account by default
  (*Admin → Security*), with passkeys as an extra option.
- **Local login always works**, also when single sign-on is configured, so an outage of your
  identity provider never locks you out.
- **No telemetry** and no account with us; outgoing connections only for features you turn on
  ([Privacy](privacy.md)).
- **Plugins** come only from the catalogue in the code, are pinned to a version and checked with
  sha256. A plugin that is off loads no code and runs nothing.
- **Isolated helpers**: office, media and analysis run in their own containers without access to
  the internet or to your data beyond what a job needs.

## What you should do

1. **Use HTTPS.** Put the platform behind your reverse proxy (or let it get its own certificate
   when it is reachable directly) and set `TRUSTED_PROXIES` to the proxy's address, see
   [Configuration](configuration.md). Let the reverse proxy send the security headers such as
   HSTS, so they are set once for all your applications.
2. **Expose only what you need**: ports 80/443 for the web interface. Protocols such as SMB, NFS
   or (S)FTP are meant for your own network only.
3. **Make backups** and test a restore now and then ([Backup](backup.md)).
4. **Update** when a new release appears (*Admin → About & updates*).
5. **Turn off plugins you do not use** (*Admin → Plugins*).
