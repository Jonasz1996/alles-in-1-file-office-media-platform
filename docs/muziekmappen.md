# Muziek per map en profielen (plugin `muziekmappen`)

Vraag van Jonas (6-12): "Muziek: per submap instellen en afbeelding per map; profielen bekijken en
afspeellijsten in één keer downloaden." Plugin `muziekmappen` (functie, standaard aan). Geen
migratie, geen taak; uit = geen routes, geen tabbladen, geen JS (eigen chunk).

## Mappen (Muziek → Mappen)

- De submappen van een muziekbibliotheek zoals ze op schijf staan, als tegels met een
  afbeelding, en de nummers in de open map (`?map=`; leeg = de wortel). Afspelen, aan de rij,
  en **Downloaden**: de hele map als zip (de bestaande download van Bestanden,
  `POST /api/v1/archive/link`).
- Afbeelding per map: de gekozen afbeelding, anders een bestand `cover`, `folder`, `front`,
  `album` of `albumart` (.jpg/.jpeg/.png/.webp) in die map. Getoond via de gewone previews.
- **Instellen** (wie de bibliotheek mag bewerken): eigen naam, afbeelding (uit de map) en
  volgorde (bestandsnaam, tracknummer, nieuwste eerst). Geldt voor iedereen die de bibliotheek
  ziet. Setting `music_folders` = `{map_id: {title, image_id, sort}}`.

## Profielen (Muziek → Profielen)

- Bij een eigen afspeellijst: **Op mijn profiel** (aan/uit) en **Downloaden** (zip).
- Muziek → Profielen: wie lijsten op zijn profiel zette; per profiel de lijsten en **Alles
  downloaden** (alle nummers van alle lijsten in één zip). Je ziet en downloadt alleen nummers
  die je zelf mag lezen (dezelfde regel als bij afspeellijsten). Niet voor gasten.
- Setting `music_public` = `{user_id: [playlist_id, ...]}` (hooguit 200 per persoon).

## API

```
GET /api/v1/muziekmappen/libraries/{id}/folders/{map|root}           → FolderView
PUT /api/v1/muziekmappen/libraries/{id}/folders/{map}/settings       → FolderSettings
GET /api/v1/muziekmappen/public                                      → [playlist_id]
PUT /api/v1/muziekmappen/public/{playlist_id}  {public}              → [playlist_id]
GET /api/v1/muziekmappen/profiles                                    → [ProfileCard]
GET /api/v1/muziekmappen/profiles/{user_id}                          → Profile
GET /api/v1/muziekmappen/profiles/{user_id}/playlists/{playlist_id}  → PlaylistDetail
```
