# Ondertekenen (plugin `ondertekenen`)

Stand: 7-12-2026. Vraag van Jonas ("andere zaken om over te zetten"): LibreSign vervangen. Digitaal
en wettelijk ondertekenen met de eID (smartcard en eID-middleware), een melding met een
installatielink als de middleware ontbreekt, een handtekening tekenen "in een paint-achtig ding"
als PNG met een hoge genoeg resolutie, die bewaren en kiezen bij het ondertekenen, en ze vrij op
het document zetten of met de eID tekenen.

## Wat het doet

Pagina **/ondertekenen** (menu **Bestanden → Ondertekenen**, of rechtsklik op een PDF in
Bestanden → **Ondertekenen…**), met drie tabbladen:

| Tabblad | Wat |
|---|---|
| Ondertekenen (`?bestand=<id>`) | de PDF met de viewer; klik op de pagina waar de handtekening komt, slepen verplaatst, de hoek rechtsonder maakt groter (toetsen: pijltjes, + en −, Delete) |
| Handtekeningen | een handtekening tekenen of een foto/scan inladen, bewaren, de bewaarde zien en verwijderen |
| Controleren (`?bestand=<id>`) | de digitale handtekeningen in een PDF nakijken |

Het resultaat komt altijd als **kopie** naast het origineel: `<naam> (ondertekend).pdf` (in het
Engels `(signed)`); het origineel blijft zoals het was. Wie alleen dat ene bestand gedeeld kreeg,
krijgt de kopie in zijn eigen hoofdmap; met alleen leesrecht op de map lukt het niet (`read_only`),
zoals "Opslaan als" van Office (`copy_target`).

### Met de eID (wettelijk geldig)

Een **PAdES-handtekening** (ETSI EN 319 142) met het ondertekencertificaat van de eID: een
gekwalificeerde elektronische handtekening (eIDAS art. 25.2: gelijk aan een handgeschreven
handtekening). Met een tijdstempel (RFC 3161) is het niveau PAdES B-T, zonder B-B. Zichtbaar (een
vak op de pagina met "Digitaal ondertekend door <naam>", de datum en eventueel je getekende
handtekening erboven) of onzichtbaar (alleen in het bestand). Reden en plaats mogen erbij.

Hoe het loopt (de privésleutel verlaat de kaart nooit, de server ziet alleen het certificaat):

1. De browser vraagt via **Web eID** het ondertekencertificaat van de kaart.
2. `POST /api/v1/ondertekenen/eid/voorbereiden`: de server zet de PDF klaar met een leeg
   handtekeningveld, haalt de keten van het certificaat op (AIA, zie Veiligheid) en geeft de hash
   van de te ondertekenen gegevens (CMS signed attributes) terug, met een token.
3. Web eID laat de kaart die hash ondertekenen; de gebruiker geeft zijn pincode in het venster van
   Web eID (niet in de webpagina).
4. `POST /api/v1/ondertekenen/eid/afronden`: de server controleert de handtekening tegen het
   certificaat, vraagt een tijdstempel en schrijft de handtekening in de PDF.

Het hashalgoritme volgt de kaart: de huidige eID (ECC P-384) tekent SHA-384, oudere kaarten (RSA)
SHA-256. ECDSA komt van de kaart als r||s en wordt DER voor de CMS.

**Nodig op de pc** (eenmalig): de eID-software (middleware) van de overheid
(<https://eid.belgium.be/nl/hoe-installeer-ik-de-eid-software>) en Web eID, de app en de extensie
voor de browser (<https://web-eid.eu/>). Web eID gebruikt voor de Belgische kaart de PKCS#11-module
van die middleware (`beidpkcs11`). Ontbreekt er iets, dan toont de pagina een melding met de twee
downloadlinks:

| Wat de pagina ziet | Melding |
|---|---|
| geen https (`isSecureContext`) | open het platform via https |
| geen antwoord van de extensie binnen 1 s | de Web eID-extensie ontbreekt (of staat uit voor de site) |
| de extensie antwoordt, de app niet | de Web eID-app ontbreekt |
| verouderde extensie of app | Web eID bijwerken |
| de app kan de kaart niet lezen (`ERR_WEBEID_NATIVE_FATAL`) | is de eID-software (middleware) geïnstalleerd en zit de kaart in de lezer? |

Of de middleware er is, ziet een browser pas als de app de kaart leest; daarom staan beide links
altijd in de melding. Het protocol van Web eID is zelf gebouwd (`web/src/ondertekenen/webeid.ts`,
dezelfde berichten als web-eid.js 2.2.0, MIT): `window.postMessage` met `-ack`, `-success`,
`-failure`, en alleen antwoorden van het venster zelf (`event.source`, `event.origin`).

### Alleen je handtekening erop (geen digitale handtekening)

Kies een bewaarde handtekening en klik op de pagina('s), zo vaak als nodig (bijvoorbeeld een
paraaf op elke pagina). De server zet de afbeelding als vaste inhoud op de pagina's
(`POST /api/v1/ondertekenen/plaatsen`). Dit is wat je ziet, geen digitale handtekening: niemand kan
nagaan wie ze zette; de pagina zegt dat ook.

### Handtekeningen tekenen

Het tekenvlak bewaart lijnen, geen pixels: met muis, pen (drukgevoelig) of vinger; dunner als je
snel gaat, zoals inkt. Kleur zwart of blauw, drie diktes, ongedaan maken, wissen. **Bewaren** tekent
de lijnen opnieuw op **2400 pixels breed** (hooguit 1600 hoog), bijgesneden tot de inkt, met een
doorzichtige achtergrond en **600 dpi** in de PNG (pHYs): systemen die een handtekening van "72 dpi"
of een paar honderd pixels weigeren, zien een scherpe afbeelding van ±10 cm. Een **foto of scan**
(PNG, JPG, WebP) kan ook: het witte papier wordt doorzichtig, de inkt blijft, en de afbeelding gaat
naar 2400 pixels breed. De server weigert minder dan 600 pixels breed (`sign_image_small`).

De handtekeningen staan als PNG in **Bestanden → Handtekeningen** (een gewone map: versies,
prullenbak en back-up zoals elk bestand).

### Controleren

`POST /api/v1/ondertekenen/controleren`: per handtekening of ze klopt (het document is niet
gewijzigd en de handtekening hoort bij het certificaat), wie tekende, wie het certificaat uitgaf,
het tijdstip, de tijdstempel, of er daarna nog iets veranderde (niets, alleen velden of
handtekeningen, opmerkingen, of de inhoud) en of het certificaat gekwalificeerd is (QcCompliance).
Of het certificaat toen niet ingetrokken was, kijken we niet na (geen OCSP/CRL vanaf de server);
dat doet een volledige controle zoals Adobe Reader of de eID-viewer.

## API

| Methode en pad | Wat |
|---|---|
| `GET /api/v1/ondertekenen/handtekeningen` | `{folder_id, items: [{id, name, size}]}` |
| `POST /api/v1/ondertekenen/handtekeningen` | multipart `file` (PNG), `name` → node (201) |
| `POST /api/v1/ondertekenen/plaatsen` | `{file_id, image_id, places: [{page, x, y, w, h}], lang?}` → `{node}` (201) |
| `POST /api/v1/ondertekenen/eid/voorbereiden` | `{file_id, certificate, algorithms, image_id?, place?, reason?, location?, lang?}` → `{token, hash, hash_function, signer}` |
| `POST /api/v1/ondertekenen/eid/afronden` | `{token, signature}` → `{node, timestamp, warning?}` (201) |
| `POST /api/v1/ondertekenen/controleren` | `{file_id}` → `{signatures: [...]}` |

Een plaats is een deel van de pagina zoals je ze ziet (0..1, linksboven = 0,0); de server rekent
om naar de PDF, ook voor gedraaide pagina's (`/Rotate` 90/180/270) en een CropBox. Foutcodes:
`sign_not_pdf`, `sign_pdf_encrypted`, `sign_pdf_locked` (gecertificeerd zonder wijzigingen),
`sign_invalid_page`, `sign_image_invalid`, `sign_image_small`, `sign_timeout`, `sign_expired`,
`eid_certificate`, `eid_expired`, `eid_unsupported`, `eid_signature_invalid`.

## Instellingen (Beheer → Plugins → Ondertekenen)

| Optie | Standaard | Wat |
|---|---|---|
| `tsa_url` | `http://timestamp.digicert.com` | tijdstempeldienst (RFC 3161); leeg = geen tijdstempel (B-B). Antwoordt hij niet, dan wordt er toch ondertekend, zonder tijdstempel, met een waarschuwing |

## Werking en veiligheid

- Het werk met de PDF (pyHanko 0.38.2, MIT, pure Python op `cryptography` en `asn1crypto`) draait
  in een eigen proces (`python -m app.ondertekenen.work`, JSON in en uit) met een geheugengrens
  (1,5 GB), een tijdgrens (120 s) en hooguit twee tegelijk. De API importeert pyHanko nooit:
  plugin uit = nul kost.
- Tussen voorbereiden en afronden staat de klaargezette PDF in
  `data_dir/ondertekenen/wacht/<token>/` (hooguit 15 minuten, alleen voor wie hem klaarzette;
  oude worden bij een volgende keer opgeruimd). Afronden kan alleen met een handtekening die bij
  het certificaat en de hash van die keer past.
- De keten van het certificaat (AIA caIssuers, hooguit 4 niveaus, 64 KB per certificaat, 8 s)
  wordt alleen van publieke IP-adressen gehaald (geen verzoeken naar het eigen netwerk) en bewaard
  in `data_dir/ondertekenen/certs`.
- Een PDF met een wachtwoord of een gecertificeerde PDF die geen wijzigingen toestaat, wordt
  geweigerd. Hooguit 100 MB per PDF, 10 MB per afbeelding.
- De core-viewer tekent nu ook formuliervelden en zichtbare handtekeningen (`init_forms` in
  `app/render.py`), zodat je de handtekening na het ondertekenen ziet.

## Tests

- `api/tests/test_ondertekenen.py`: bewaren en vrij plaatsen (ook op gedraaide pagina's),
  ondertekenen met een nagemaakte kaart (ECC P-384 zichtbaar met afbeelding, RSA onzichtbaar met
  een lokale TSA en zonder), controleren, wat niet mag, plugin uit.
- `web/src/ondertekenen/ondertekenen.test.ts`: het Web eID-protocol (ack, tijdgrenzen, fouten,
  antwoorden van een ander venster), de PNG met dpi, het tekenvlak en de plaatsen.
- `e2e/test_ondertekenen_web.py`: tekenen en bewaren (2400 px, 600 dpi), een scan inladen,
  vrij plaatsen, de melding zonder extensie, en ondertekenen met een nagemaakte Web eID-extensie
  plus controleren.

## Niet (nog)

- PAdES B-LT/B-LTA (OCSP-antwoorden en CRL's in de PDF): kan later met een eigen vertrouwenslijst.
- Meerdere ondertekenaars na elkaar met een uitnodiging per e-mail (zoals LibreSign-flows): nu
  ondertekent elk zijn kopie; een volgende ondertekent de ondertekende PDF.
- Andere kaarten dan de Belgische eID werken als Web eID ze kent (bv. de Estse of Finse eID), maar
  zijn niet getest.
