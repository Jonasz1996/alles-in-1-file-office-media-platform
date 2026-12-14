# Diagrammen (plugin `diagrammen`)

Stand: 7-12-2026. Vraag van Jonas ("andere zaken om over te zetten"): een Visio-alternatief om
diagrammen te tekenen in het platform.

## Wat het doet

Kaart **Diagrammen** in **Studio** (groep Documenten), of rechtsklik op een `.diagram`- of
`.drawio`-bestand in Bestanden → **Bewerken in Diagrammen**.

- **Vormen** (links slepen of klikken): rechthoek, afgerond, ellips, ruit (beslissing),
  parallellogram (invoer/uitvoer), zeshoek, driehoek, cilinder (database), document, notitie, wolk,
  persoon, kader (groep die zijn inhoud meeneemt) en losse tekst.
- **Verbinden**: sleep vanaf een van de vier punten op de rand naar een andere vorm, of zet
  **Verbinden** aan. Pijlen volgen de vormen als je die verschuift. Lijnen recht, haaks (lopen netjes
  rond de hoeken) of gebogen; pijlpunten (geen, pijl, open, ruit, rondje) aan elk eind; tekst op de
  lijn; kleur, dikte, stippellijn.
- **Bewerken**: dubbelklik voor tekst (dubbelklik op een lege plek maakt een tekstvak), slepen,
  formaat met 8 grepen (Shift houdt de verhouding), selecteren met een kader of Shift/Ctrl-klik,
  uitlijnen en gelijk verdelen, naar voren/achteren, raster (10 px) aan of uit, zoomen
  (Ctrl+muiswiel) en verschuiven (muiswiel, spatie+slepen of middelste muisknop).
- **Stijl** rechts: vulling, lijn- en tekstkleur (vaste kleuren of eigen), lettergrootte, vet,
  tekst links/midden/rechts, lijndikte, stippellijn, positie en grootte in getallen.
- **Pagina's** onderaan: toevoegen, dubbelklik = hernoemen, rechtsklik = verwijderen.
- **Sneltoetsen**: Delete, Ctrl+Z/Y (ongedaan maken/opnieuw), Ctrl+C/V/D (kopiëren, plakken,
  dupliceren), Ctrl+A, Ctrl+S (opslaan), pijltjes (1 px, met Shift 10 px), Enter (tekst), Escape.
- **Opslaan** als `.diagram` (JSON, `{"format":"platform-diagram","version":1,"pages":[...]}`) in
  Bestanden; opnieuw opslaan overschrijft met een etag-controle (iemand anders bewaarde intussen =
  melding, niets kwijt). **Exporteren** van de huidige pagina als SVG of PNG (3× scherp), naar de pc
  of naar Bestanden.
- **draw.io / diagrams.net** (`.drawio`, ook gecomprimeerde pagina's): vormen, tekst, kleuren,
  verbindingen, pijlpunten en groepen worden ingelezen; wat geen tegenhanger heeft wordt een
  rechthoek. Bewaren gebeurt altijd als `.diagram` (het origineel blijft staan).
- **Concept**: wat je tekent bewaart de browser kort na elke wijziging (localStorage), zodat een
  herladen niets kost; de pagina waarschuwt bij sluiten met niet-bewaarde wijzigingen.

## Hoe

- Alles in de browser, niets op de server: `web/src/diagram/model.ts` (het model, de meetkunde, de
  routes van de haakse lijnen, SVG-uitvoer, draw.io-inlezen, ongedaan maken) en
  `web/src/diagram/DiagramEditor.tsx` (het canvas). Eigen chunk: laadt pas als je de editor opent,
  de eerste lading van de app wordt er niet groter van.
- Tekst die de gebruiker typt gaat altijd geëscaped in de SVG; kleuren passeren een controle (geen
  `url(...)` of andere injectie in de geëxporteerde SVG).
- Bestanden tot 20 MB.

## Uit

Plugin uit (Beheer → Plugins): de kaart in Studio en "Bewerken in Diagrammen" verdwijnen. De
bestanden blijven gewoon in Bestanden staan.

## Bewust niet

- Geen Visio-bestanden (`.vsdx`) inlezen: dat formaat is groot en slecht beschreven. Wie uit Visio
  komt, exporteert eerst naar draw.io (diagrams.net leest `.vsdx`).
- Geen samen tegelijk bewerken (zoals Office): wie het laatst bewaart, krijgt een etag-melding.
