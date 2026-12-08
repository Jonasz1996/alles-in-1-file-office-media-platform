# Weer (plugin `weer`)

Vervangt de losse app weer.jbogaert.be (React-dev-server op Docker-trippel1:8050). Specificatie van
Jonas, 8/12/2026. Code: `api/app/weer/`, `api/app/routers/weer.py`, `web/src/weer/`. Tests:
`api/tests/test_weer.py`.

## Regels

- **Plugin**: Beheer → Plugins → Weer. Uit = geen routes, geen taak, geen tegel, geen extra laadtijd
  (de pagina, de radar, de tegel en de Thuis-stukjes zijn eigen chunks).
- **Performance**: een pagina of de Start-tegel leest alleen de cache van de server (setting
  `weer:*`, plus `MEM_S` = 20 s in het geheugen van elk proces). Geen enkele aanroep naar een
  weerdienst bij het openen van een pagina. Uitzonderingen, altijd na een klik: zoeken naar een plaats,
  een gezochte plaats die nog niet in de cache zit (`ophalen=1`), en een radarbeeld dat nog niet in
  het geheugen zit.
- **Geen sleutel**: Open-Meteo is gratis en sleutelloos (niet-commercieel, ruim onder 10.000
  aanroepen per dag). De sleutel van de oude app (OpenWeatherMap, van iemand anders) wordt NIET
  gebruikt. Een andere bron = een nieuwe klasse in `app/weer/bron.py` (`BRONNEN`), met een eventuele
  sleutel in de plugin-instellingen (soort `secret`, nooit naar de browser).
- **Alles server-side**: de browser praat alleen met media.

## Bronnen en verversen

| Blok | Bron | Elke |
|---|---|---|
| nu + per uur (24 u terug, 48 u vooruit) + per kwartier (3 u) | `api.open-meteo.com` | 15 min |
| 14 dagen + gisteren | `api.open-meteo.com` | 60 min |
| luchtkwaliteit, pollen | `air-quality-api.open-meteo.com` | 60 min |
| waarschuwingen België | `feeds.meteoalarm.org` | 10 min |
| radar-index | `api.rainviewer.com`, beelden `tilecache.rainviewer.com` | 10 min |
| plaatsen zoeken | `geocoding-api.open-meteo.com` (`language=nl`) | bij zoeken, 24 u in het geheugen |

De taak draait elke minuut op één node (singleton `weer`) en ververst alleen locaties die iemand als
standaard of favoriet heeft, plus de standaardlocatie van de plugin (Schendelbeke). Locaties
afgerond op 2 decimalen. Faalt een bron, dan blijft de laatste goede data staan tot 24 u, met
"laatst bijgewerkt om …"; een storing van een bron is geen weermelding (dat is infra, via CF).

**Firewall**: de CT's moeten naar `api.open-meteo.com`, `geocoding-api.open-meteo.com`,
`air-quality-api.open-meteo.com`, `api.rainviewer.com`, `tilecache.rainviewer.com` en
`feeds.meteoalarm.org` (https, 443).

**RainViewer, gratis plan sinds 1/1/2026**: alleen het verleden (~2 uur, om de 10 minuten), zoom
hoogstens 7, alleen kleurenschema Universal Blue, 100 aanroepen per minuut per IP, persoonlijk
gebruik, met naamsvermelding. De server zet per frame de tegels van 256 px op zoom 7 rond de plek
aan elkaar tot één beeld van 512 px met de plek in het midden; de web-app tekent er de landsgrenzen
van de eigen wereldkaart (`/kaart/`) onder. Geen kaartbibliotheek en geen tegels van buiten.

## Waarschuwingen en meldingen

- MeteoAlarm-feed van België, gefilterd op de provincie van de locatie (uit de geocoder, anders de
  dichtstbijzijnde provincie; aanpasbaar bij Instellingen). Schendelbeke = Oost-Vlaanderen.
- Probleem-ID `weer:<locatie>:<soort>:<startdatum>` (ntfy `sequence_id` `media-weer-...`): melding
  bij het begin, update bij een kleurwissel, "Opgelost" (prioriteit 1, tag `opgelost`) na het einde
  of als het een uur niet meer voorspeld wordt. Prioriteit rood 5, oranje 4, geel 3, eigen drempels
  3, ochtendsamenvatting 2 (optioneel, standaard uit).
- Eigen drempels per gebruiker: vorst (komende nacht, < 0 °C), windstoten > 75 km/h, > 10 mm regen
  in 3 u, > 30 °C.
- Wie: elke gebruiker die Weer-instellingen bewaarde (met meldingen aan), en de beheerders.

## Start-tegel en API

Tegel "Weer" op Start (standaard bij wie nog niets aan zijn Start veranderde; anders toevoegen via
Bewerken): icoon, temperatuur, omschrijving, min/max, regen-binnen-het-uur, gekleurde rand bij een
waarschuwing. Zelfde data: `GET /api/v1/weer/huidig` (voor de homepage en de Android-app).
Health (zonder login, voor CF/Zabbix): `GET /api/v1/weer/gezondheid` → `status` ok/traag/fout en per
bron `ok_at`, `age_s`, `error`. Alle routes: kop van `api/app/routers/weer.py`.

## Thuis

Alleen uit de weer-cache, alleen als het onderdeel van Thuis aan staat (`app/weer/thuis.py`):
planten (vorst/hitte voor buitenplanten, water geven overslaan na ≥ 5 mm), huisonderhoud (eerste
goede dag voor buitenwerk), voertuigen (ruiten krabben), afvalkalender (storm de avond voor een
ophaling: melding om 18 u), verbruik (graaddagen 16,5 °C en zonuren per dag, onder Thuis → Verbruik).

## Afronden (Jonas)

Als de plugin live is en getest: NPM-host 89 `weer.jbogaert.be` laten doorverwijzen naar `/weer` in
media (of verwijderen) en de oude container op Docker-trippel1 stoppen.
