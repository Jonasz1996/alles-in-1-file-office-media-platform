"""De regio's van de plugin navigatie: installeerbare pakketten (kaarttegels + routedata).

Een regio = een of meer rechthoeken (voor de kaart, uit de wereldkaart van Protomaps gesneden)
en een of meer OSM-extracten van Geofabrik (voor de routeserver Valhalla). De groottes hier zijn
schattingen (december 2026) om vóór het installeren te tonen; "Grootte berekenen" in Beheer leest
de mappen van de wereldkaart en geeft de exacte grootte van de kaart.

Uitbreiden = een regel toevoegen. Wereldwijd (`wereld`) snijdt niets uit maar haalt het hele
bestand (± 120 GB); delen van een continent volgen in een latere ronde (het uitsnijden houdt
alle vermeldingen in het geheugen, wat voor heel Europa te veel wordt).
"""

from __future__ import annotations

from dataclasses import dataclass

from app.navigatie.pmtiles import BBox

GB = 1_000_000_000
MB = 1_000_000
GEOFABRIK = "https://download.geofabrik.de"
PLANET_PBF = "https://planet.openstreetmap.org/pbf/planet-latest.osm.pbf"


@dataclass(frozen=True)
class Regio:
    id: str
    name: str
    name_en: str
    bboxes: tuple[BBox, ...]
    # Paden op Geofabrik (zonder -latest.osm.pbf) of volledige adressen
    pbf: tuple[str, ...]
    # Schattingen in bytes: kaart (z0-15), OSM-extract, Valhalla-tegels, RAM om te bouwen
    kaart: int
    osm: int
    routes: int
    ram_bouwen: int
    # Waar de kaart start (lon, lat, zoom)
    center: tuple[float, float, int]
    # Hele bestand in plaats van uitsnijden
    heel: bool = False

    def pbf_urls(self) -> list[str]:
        out = []
        for p in self.pbf:
            out.append(p if p.startswith("https://") else f"{GEOFABRIK}/{p}-latest.osm.pbf")
        return out

    @property
    def bbox(self) -> BBox:
        return (
            min(b[0] for b in self.bboxes),
            min(b[1] for b in self.bboxes),
            max(b[2] for b in self.bboxes),
            max(b[3] for b in self.bboxes),
        )


BE: BBox = (2.50, 49.48, 6.42, 51.52)
NL: BBox = (3.30, 50.74, 7.24, 53.70)
LU: BBox = (5.72, 49.43, 6.54, 50.19)

REGIOS: tuple[Regio, ...] = (
    Regio(
        "belgie",
        "België",
        "Belgium",
        (BE,),
        ("europe/belgium",),
        kaart=900 * MB,
        osm=650 * MB,
        routes=900 * MB,
        ram_bouwen=4 * GB,
        center=(4.47, 50.65, 8),
    ),
    Regio(
        "nederland",
        "Nederland",
        "Netherlands",
        (NL,),
        ("europe/netherlands",),
        kaart=1300 * MB,
        osm=1400 * MB,
        routes=1800 * MB,
        ram_bouwen=6 * GB,
        center=(5.29, 52.13, 8),
    ),
    Regio(
        "luxemburg",
        "Luxemburg",
        "Luxembourg",
        (LU,),
        ("europe/luxembourg",),
        kaart=60 * MB,
        osm=45 * MB,
        routes=70 * MB,
        ram_bouwen=1 * GB,
        center=(6.13, 49.78, 10),
    ),
    Regio(
        "benelux",
        "Benelux",
        "Benelux",
        (BE, NL, LU),
        ("europe/belgium", "europe/netherlands", "europe/luxembourg"),
        kaart=2300 * MB,
        osm=2100 * MB,
        routes=2800 * MB,
        ram_bouwen=8 * GB,
        center=(4.9, 51.3, 7),
    ),
    Regio(
        "frankrijk",
        "Frankrijk",
        "France",
        ((-5.3, 41.3, 9.7, 51.2),),
        ("europe/france",),
        kaart=9 * GB,
        osm=4800 * MB,
        routes=6 * GB,
        ram_bouwen=16 * GB,
        center=(2.35, 46.6, 6),
    ),
    Regio(
        "duitsland",
        "Duitsland",
        "Germany",
        ((5.8, 47.2, 15.1, 55.1),),
        ("europe/germany",),
        kaart=9 * GB,
        osm=4500 * MB,
        routes=6 * GB,
        ram_bouwen=16 * GB,
        center=(10.4, 51.1, 6),
    ),
    Regio(
        "wereld",
        "Wereld",
        "World",
        ((-180.0, -85.0, 180.0, 85.0),),
        (PLANET_PBF,),
        kaart=125 * GB,
        osm=85 * GB,
        routes=110 * GB,
        ram_bouwen=96 * GB,
        center=(4.47, 50.65, 3),
        heel=True,
    ),
)


def by_id() -> dict[str, Regio]:
    return {r.id: r for r in REGIOS}


def describe(r: Regio) -> dict[str, object]:
    return {
        "id": r.id,
        "name": r.name,
        "name_en": r.name_en,
        "bbox": list(r.bbox),
        "center": list(r.center),
        "pbf": r.pbf_urls(),
        "estimate": {
            "kaart": r.kaart,
            "osm": r.osm,
            "routes": r.routes,
            "ram_bouwen": r.ram_bouwen,
        },
        "whole": r.heel,
    }
