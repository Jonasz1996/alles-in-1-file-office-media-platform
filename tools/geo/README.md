# tools/geo: the sources for place names and countries

English · [Nederlands](README.nl.md)

Build design phase 6, choice 29. For a photo with GPS the platform sets the country and the
nearest place, offline. That needs two files, each with a fixed sha256:

| File | Where from | Licence | Bytes | sha256 |
|---|---|---|---|---|
| `ne_10m_admin_0_countries.geojson` | Natural Earth 10m admin-0, tag v5.1.2 (`raw.githubusercontent.com/nvkelso/natural-earth-vector`) | public domain | 13,287,234 | `239eec57…f255` |
| `reverse_geocoder-1.5.1.tar.gz` | the sdist of reverse_geocoder 1.5.1 on PyPI; only `rg_cities1000.csv` from it (GeoNames cities1000) | CC BY 4.0 (GeoNames) | 2,246,559 | `2a2e781b…c75c` |

The full URLs and sha256 are in `haal.py` and in `api/app/geo/load.py`; a test
(`api/tests/geo/test_geo_load.py`) requires them to be equal.

- The package `reverse_geocoder` is data, not a dependency: it is never installed or imported.
  `geo-load` reads the CSV from the archive with `tarfile`, without unpacking.
- The files never go into the repository.

## Fetching

```sh
python3 -I tools/geo/haal.py --naar /path/to/geo           # fetch what is missing
python3 -I tools/geo/haal.py --naar /path/to/geo --check   # only check
```

On the server `install.sh` puts them in `DATA_ROOT/geo/` (Z7; `PLAATSEN=uit` in `.env` skips it).
Then the app builds `places.sqlite` at start (`python -m app.cli geo-load` does the same by hand).
If a sha256 does not match or a file is broken, there are no place names and the app starts as
usual.

## Tests

`api/tests/geo/test_places.py` (marker `geo`) uses the real sources from the folder in
`PLATFORM_GEO_TEST_SRC`, by default `~/.cache/platform-geo`. CI first fetches them there with this
script (job `api`). Without the sources the test fails with the reason; it never silently skips.

## Attribution

On the map and on `/over`: "Place names: GeoNames, CC BY 4.0. Countries: Natural Earth (public
domain)." Natural Earth 10m is accurate to ±1 km at a border and lacks the enclaves of
Baarle-Hertog: there the platform says the Netherlands. Province names are in English.
