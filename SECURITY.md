# Security policy

English · [Nederlands](SECURITY.nl.md)

## Reporting a vulnerability

Please **do not open a public issue** for security problems. Report them privately through
GitHub: *Security → Report a vulnerability* on this repository (private vulnerability
reporting). Include what you found, how to reproduce it and the version (*Admin → About &
updates*). You get an answer within 7 days; a fix for a confirmed problem is released as soon as
possible and credited to you if you want.

## Supported versions

Only the latest release gets security fixes. Update with one click under *Admin → About &
updates*, or see the [update guide](docs/updating.md).

## Good to know

- Local login (password + two-factor authentication) always keeps working, also when single
  sign-on is configured.
- The platform has no telemetry and makes outgoing connections only for features you use
  ([Privacy](docs/privacy.md)).
- Plugins come only from the catalogue in the code (`api/app/plugins/catalog.py`); downloads are
  pinned to a version and checked with sha256.
