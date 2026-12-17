# Beveiligingsbeleid

[English](SECURITY.md) · Nederlands

## Een kwetsbaarheid melden

Open **geen publiek issue** voor beveiligingsproblemen. Meld ze privé via GitHub: *Security →
Report a vulnerability* op deze repository (private vulnerability reporting). Vermeld wat je vond,
hoe je het nadoet en de versie (*Beheer → Over & updates*). Je krijgt binnen 7 dagen antwoord; een
herstel voor een bevestigd probleem komt zo snel mogelijk uit, met vermelding van jouw naam als je
dat wilt.

## Ondersteunde versies

Alleen de nieuwste release krijgt beveiligingsherstellingen. Werk bij met één klik onder *Beheer →
Over & updates*, of lees de [handleiding bijwerken](docs/updating.nl.md).

## Goed om te weten

- Lokaal aanmelden (wachtwoord + tweestapsverificatie) blijft altijd werken, ook als single
  sign-on is ingesteld.
- Het platform heeft geen telemetrie en legt alleen verbindingen naar buiten voor functies die je
  gebruikt ([Privacy](docs/privacy.nl.md)).
- Plugins komen alleen uit de catalogus in de code (`api/app/plugins/catalog.py`); downloads staan
  vast op een versie en worden met sha256 gecontroleerd.
