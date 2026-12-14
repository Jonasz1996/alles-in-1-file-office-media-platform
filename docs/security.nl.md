# Beveiliging

## Een kwetsbaarheid melden

Open voor een beveiligingsprobleem geen openbaar issue. Meld het privé op GitHub:
*Security → Report a vulnerability* in de repository. Vermeld wat je vond, hoe je het naspeelt en
de versie uit *Beheer → Over & updates*. Je krijgt binnen 7 dagen antwoord.

Alleen de nieuwste release krijgt beveiligingsfixes, dus houd het platform bij
([Bijwerken](updating.md)).

## Wat het platform voor je doet

- **Tweestapsverificatie** is standaard verplicht voor elk account (*Beheer → Beveiliging*), met
  passkeys als extra mogelijkheid.
- **Lokaal inloggen werkt altijd**, ook met single sign-on, zodat een storing bij je
  identiteitsprovider je nooit buitensluit.
- **Geen telemetrie** en geen account bij ons; uitgaande verbindingen alleen voor functies die je
  aanzet ([Privacy](privacy.md)).
- **Plugins** komen alleen uit de catalogus in de code, met een vaste versie en een sha256-controle.
  Een plugin die uit staat, laadt geen code en draait niets.
- **Afgeschermde helpers**: office, media en analyse draaien in eigen containers, zonder internet
  en zonder toegang tot je data buiten wat een opdracht nodig heeft.

## Wat jij doet

1. **Gebruik HTTPS.** Zet het platform achter je reverse proxy (of laat het zelf een certificaat
   halen als het rechtstreeks bereikbaar is) en zet `TRUSTED_PROXIES` op het adres van de proxy,
   zie [Configuratie](configuration.md). Laat de reverse proxy de beveiligingsheaders zoals HSTS
   sturen, dan staan ze één keer goed voor al je toepassingen.
2. **Stel alleen open wat nodig is**: poort 80/443 voor de webinterface. Protocollen zoals SMB,
   NFS of (S)FTP zijn alleen voor je eigen netwerk bedoeld.
3. **Maak back-ups** en test af en toe een herstel ([Back-up](backup.md)).
4. **Werk bij** als er een nieuwe release is (*Beheer → Over & updates*).
5. **Zet plugins uit die je niet gebruikt** (*Beheer → Plugins*).
