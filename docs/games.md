# Games (plugin `games`)

Stand: 7-12-2026, feature "Nieuwe bibliotheek Games" van Jonas' planning 6/12. Ingebouwd en
standaard aan. Geen migratie, geen container, geen achtergrondtaak.

## Gebruik

1. Media → Nieuwe bibliotheek (of rechtsklik op een map) → soort **Games**. Elke map (of elk
   los bestand) direct in die map is een spel; een `cover.jpg` / `folder.png` / `poster.webp`
   in de map van een spel wordt het hoesje.
2. **Kopieën in het cluster**: /beheer → Media → Bibliotheken → kopieën (1, 2 of 3). Dat is
   dezelfde replicatie per bibliotheek als bij films en series (`app/blobsplit.py`): de inhoud
   verhuist naar `blobs-r<n>/`, een eigen map met een eigen replicatieregel in SeaweedFS
   (`docs/runbooks/replicatie.md`, alleen met `PLATFORM_BLOB_SPLIT=true`).
3. **Downloaden**: Media → Torrents → soort **Games** (Prowlarr categorieën 1000 Console en 4000
   PC, The Pirate Bay 401-408 en 499) → doel: de bibliotheek Games. Na het downloaden staat
   het spel als map in de bibliotheek.
4. Tab **Games** bovenaan (na Muziek): per bibliotheek de spellen met hoesje, grootte en aantal
   bestanden; zoeken op naam; een klik opent de map in Bestanden.

## Hoe

- Een bibliotheek Games is een `MediaLibrary` met `kind = "games"` (geen nieuwe tabel): delen,
  rechten, kopieën en Torrents werken zoals bij media. `NO_SCAN` in `app/media/types.py`: de
  scanner zet voor deze soort niets klaar, er komen geen media-items.
- `GET /api/v1/games` (`app/routers/games.py`, `app/games.py`): per zichtbare bibliotheek Games
  de spellen, met grootte en bestanden in één recursieve query per bibliotheek (max 2000).
- Op /media opent de kaart van een bibliotheek Games de pagina /games.
- Uit: geen route, geen tab, geen soort Games bij Nieuwe bibliotheek (409 `media_games_off`) of
  Torrents. Bestaande bibliotheken Games en hun bestanden blijven.
