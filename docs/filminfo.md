# Film- en serie-info (plugin `filminfo`)

Vraag van Jonas (6-12): film- en serie-info professioneler: poster, beschrijving, acteurs (gratis
API met maandquotum of eigen AI-container). Poster, samenvatting, genres en kijkwijzer kwamen al
van TMDB bij het koppelen; deze plugin voegt de rest toe, ook met TMDB (gratis, de sleutel die
Media al gebruikt). Een eigen AI-container is niet nodig.

## Wat je ziet

Op de pagina van een gekoppelde film en van een serie, onder de kop, een blok **Over deze
film/serie**:

- tagline, knop **Trailer bekijken** (YouTube, nieuw tabblad) en een link naar IMDb;
- regie, scenario (film) of bedacht door en zender (serie), genres, datum, duur, seizoenen en
  afleveringen, studio, land, originele taal, status, budget en opbrengst, score met stemmen;
- **Acteurs**: tot 20, met rol; de eerste 12 met foto.

## Hoe het werkt

1. De pagina vraagt `GET /api/v1/filminfo/items/{node}` (film) of `/shows/{id}` (serie).
2. De app gebruikt het TMDB-id van de koppeling. Niet gekoppeld, bibliotheek niet online
   opzoeken, geen werkende TMDB-sleutel of TMDB onbereikbaar: `null`, en de pagina toont niets.
3. Eén vraag naar TMDB (`/movie/{id}` of `/tv/{id}` met `credits`/`aggregate_credits`,
   `videos`, `external_ids`), verdedigend gelezen in `tmdb.extras_of`.
4. Foto's van acteurs gaan via `http.py` en `art.store` (opnieuw gecodeerd als WebP) naar de
   tijdelijke map `art-tmp` (24 uur), met een ondertekend adres dat 12 uur geldt. De browser praat
   nooit rechtstreeks met TMDB.
5. Het antwoord blijft 6 uur in het geheugen van de API (hooguit 500 films/series).

Geen migratie, geen taak. Uit: geen routes, geen blok, geen verkeer naar TMDB.

## Code

| Waar | Wat |
|------|-----|
| `api/app/media/providers/tmdb.py` | `extras_of`, `Tmdb.extras` |
| `api/app/filminfo.py` | rechten, cache, foto's |
| `api/app/routers/filminfo.py` | de twee routes |
| `web/src/filminfo/FilmInfo.tsx` | het blok (eigen chunk, woordenboek `filminfo`) |
