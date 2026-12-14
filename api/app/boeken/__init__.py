"""Boeken (plugin boeken, 7-12, docs/boeken.md): vervangt Readarr.

Een bibliotheek Boeken is een gewone MediaLibrary met kind "books": dezelfde map in Bestanden,
dezelfde delingen en dezelfde kopieën in het cluster (MediaLibrary.copies, app/blobsplit.py).
Daarin per schrijver een map en per boek een map (of een los bestand), zoals Readarr het zet:
`Schrijver/Titel (1989)/Titel - Schrijver.epub`. E-books en luisterboeken mogen in dezelfde
bibliotheek, ook van hetzelfde boek.

- `formats`: bestandssoorten, een releasenaam lezen en de beste release kiezen;
- `openlibrary`: schrijvers, boeken en hoezen bij Open Library (geen sleutel);
- `covers`: hoezen en foto's ophalen, veilig omzetten (WebP) en tonen via een ondertekend adres;
- `library`: de boom van een bibliotheek lezen en aan schrijvers en boeken koppelen;
- `engine`: de ronde (elke minuut, één node): downloads volgen en importeren, ontbrekende boeken
  zoeken, schrijvers vernieuwen, gegevens en hoezen aanvullen, de bibliotheek scannen;
- `readarr`: overnemen uit Readarr (via zijn API);
- `settings`: de instellingen (talen, formaten, …) in de tabel setting.
"""
