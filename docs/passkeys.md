# Passkeys

Inloggen zonder wachtwoord met een passkey: vingerafdruk of gezicht op je telefoon of laptop,
Windows Hello, of een beveiligingssleutel. Het platform doet de WebAuthn-controle zelf
(`api/app/webauthn.py`), zonder extra bibliotheek.

## Gebruiken

1. Ga naar **Account → Passkeys** en kies **Passkey toevoegen**. Je browser vraagt je
   vingerafdruk, gezicht of pincode. Geef de passkey een naam (bv. "Telefoon").
2. Op de inlogpagina staat dan **Inloggen met een passkey**. Je hoeft geen naam of wachtwoord
   te typen; de passkey zegt wie je bent.
3. Een passkey verwijderen kan bij **Account → Passkeys**. Je wachtwoord (en 2FA) blijft gewoon
   werken.

Een passkey vervangt het wachtwoord én de 2FA-code: de browser eist altijd je vingerafdruk,
gezicht of pincode (user verification), dus het is al een tweede factor.

## Voorwaarden

- De pagina moet via **https** open staan (zoals `https://media.jbogaert.be`). Via
  `http://192.168.10.146` in het LAN toont de inlogpagina de knop niet: browsers staan
  passkeys alleen toe op https of op `localhost`.
- Een passkey hoort bij de **domeinnaam** waarop je hem maakte. Een passkey gemaakt op
  `media.jbogaert.be` werkt niet op een ander adres.

## Wat er gelogd wordt

- Inloggen met een passkey staat in het beveiligingslog als een gewone aanmelding, en geeft een
  melding "nieuwe aanmelding" bij een onbekend apparaat.
- Toevoegen en verwijderen staan in het log als `passkey_added` en `passkey_removed`.

## Technisch

- Ondersteund: ES256, EdDSA en RS256; attestation `none` (er wordt niet gecontroleerd welk merk
  toestel het is).
- De uitdaging wordt ondertekend met de geheime sleutel van de app en kan maar één keer gebruikt
  worden. De teller van de passkey wordt bijgehouden om gekopieerde sleutels te herkennen.
- Tabel `passkey`, migratie `0030`. Terug naar een versie zonder passkeys (`app.cli db-downgrade`)
  wist de passkeys; inloggen met wachtwoord blijft werken.
