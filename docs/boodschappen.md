# Boodschappen (plugin `boodschappen`)

Stand: 7-12-2026. Vraag van Jonas ("andere zaken om over te zetten"): een echte
boodschappenlijst, los van de eenvoudige lijst bij Thuis → Recepten.

## Wat het doet

Pagina **/boodschappen** (menu **Thuis → Boodschappen**), zoals Bring! of OurGroceries:

- Meerdere lijsten (bv. "Week", "Colruyt", "Feest"). De eigenaar deelt een lijst met andere
  gebruikers van het platform; wat de een erop zet of afvinkt, ziet de ander meteen (live via de
  gebeurtenis `boodschappen.changed`, plus elke 30 s opnieuw voor het cluster).
- Erop zetten: "2 kg appels", "melk x3" of "appels 2 kg" → hoeveelheid + naam. Meerdere regels
  plakken zet ze er allemaal op. Staat iets er al (niet afgevinkt), dan komt de hoeveelheid erbij
  ("2 kg + 1 kg") in plaats van een tweede regel.
- Per **afdeling** in de volgorde van een gemiddelde Belgische supermarkt (groenten en fruit,
  brood, vlees en vis, kaas en beleg, zuivel, ontbijt, pasta en rijst, conserven, koek en snoep,
  dranken, diepvries, baby, verzorging, huishouden, huisdieren, overige). De afdeling raadt de
  server uit de naam (`app/boodschappen.py`); kies je zelf een andere, dan onthoudt de lijst dat.
- Afvinken in de winkel: afgevinkte items gaan naar "In de kar"; **Afgevinkte wissen** ruimt op.
- **Vaak gekocht**: knoppen met wat de lijst vaak had en er nu niet op staat (ook als je typt).
- Een item aanpassen: hoeveelheid, naam, opmerking, afdeling, of weg.

## Samen met Thuis → Recepten

- "Naar de boodschappenlijst" bij een recept zet de ingrediënten op je eerste eigen lijst (haak
  `shopping_add`, met de naam van het recept erbij). Staat de plugin uit, dan gebruikt Recepten
  weer zijn eigen eenvoudige lijst.
- Het tabblad Boodschappen bij Recepten wijst naar /boodschappen.
- De eerste keer dat je /boodschappen opent zonder lijst, verhuizen de boodschappen van de oude
  lijst (home_item, soort grocery) naar een lijst "Boodschappen".

## Hoe

- Migratie **0052**: `shop_list`, `shop_member`, `shop_item`, `shop_known` (suggesties en de
  gekozen afdeling per naam). Alles weg met de lijst, de lijst weg met zijn eigenaar.
- API: `api/app/routers/boodschappen.py` (zie de docstring). Gasten: 403.
- Web: `web/src/boodschappen/`.

## Uit

Plugin uit: de routes zijn weg (404), het menu-item ook, en Recepten gebruikt zijn eigen lijst. De
tabellen en je lijsten blijven bewaard.
