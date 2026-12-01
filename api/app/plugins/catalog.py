"""De catalogus van plugins (docs/plugins.md): welke plugins er zijn, en voor een plugin met
download waar zijn bestanden vandaan komen.

Een plugin hier toevoegen is de enige manier om er een te maken: geen code van derden. Een
ingebouwde plugin (zonder `asset`) staat standaard geïnstalleerd en aan, zodat bijwerken niets
uitzet wat er al was. Een plugin met download staat standaard niet geïnstalleerd.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

Category = Literal["editor", "integratie", "functie"]


@dataclass(frozen=True)
class Asset:
    """Een zip-bestand met een statische site (of andere bestanden) dat de server bij het
    installeren ophaalt en controleert. Een andere versie is een bewuste wijziging hier: versie,
    adres en sha256 samen."""

    version: str
    url: str
    sha256: str
    # Ongeveer, voor /beheer (bytes van de download)
    size: int
    # De map in de zip waarin de bestanden staan ("" = de zip zelf)
    root: str = ""
    # Bestanden die er na het uitpakken moeten zijn (relatief aan root)
    required: tuple[str, ...] = ("index.html",)
    # Bestanden die weg mogen (bv. .htaccess van een Apache-server)
    drop: tuple[str, ...] = (".htaccess", "_headers")
    # Achtervoegsels die er ook gzip naast krijgen (de server stuurt .gz als de browser het kan)
    gzip: tuple[str, ...] = (".wasm", ".js", ".html")


# Wat een plugin mag of gebruikt (alleen ter info in /beheer; de code van een plugin is van ons
# en nagekeken, de rechten zijn er om te tonen wat aanzetten betekent)
Permission = Literal[
    "bestanden-lezen", "bestanden-schrijven", "netwerk", "gpu", "achtergrond", "beheer"
]


@dataclass(frozen=True)
class Plugin:
    """Het manifest van één plugin (docs/plugins.md, "Manifest")."""

    id: str
    category: Category
    # Wat /beheer toont (de web-app kiest op taal)
    name: str = ""
    description: str = ""
    name_en: str = ""
    description_en: str = ""
    # De versie van de plugin zelf (een ingebouwde volgt het platform: "")
    version: str = ""
    asset: Asset | None = None
    # Plugins die aan moeten staan voor deze (bv. een blok dat op een andere plugin bouwt)
    requires: tuple[str, ...] = field(default_factory=tuple)
    # Routers als "module:naam". Ze worden pas geïmporteerd en gekoppeld als de plugin aan staat
    # (app/plugins/runtime.py); uit = geen import, geen route.
    routers: tuple[str, ...] = field(default_factory=tuple)
    # Achtergrondtaken als "module:naam": een async functie (settings) -> None die blijft lopen
    # tot ze geannuleerd wordt. Alleen terwijl de plugin aan staat; een fout stopt alleen haar.
    tasks: tuple[str, ...] = field(default_factory=tuple)
    permissions: tuple[Permission, ...] = field(default_factory=tuple)
    # Alembic-revisies van deze plugin. Ze staan in de gewone keten (één head): de tabellen
    # blijven er als de plugin uit staat, zodat er nooit data verloren gaat.
    migrations: tuple[str, ...] = field(default_factory=tuple)

    @property
    def builtin(self) -> bool:
        """Zit de code helemaal in het image (geen download)?"""
        return self.asset is None

    @property
    def default_on(self) -> bool:
        """Zonder rij in de stand: ingebouwd = geïnstalleerd en aan, met download = niet."""
        return self.builtin


# De plugins, in de volgorde van /beheer. Elke ombouw van een bestaande feature voegt hier zijn
# regel toe (docs/plugins.md, "Volgorde van het werk").
PLUGINS: tuple[Plugin, ...] = (
    # Video monteren in de browser: FilmCraft (github.com/storytold/filmcraft, MIT of Apache-2.0).
    # De naam en het logo van ArtCraft gebruiken we niet. Web: web/src/tools/video.
    Plugin(
        id="video-edit",
        category="editor",
        name="Video monteren",
        name_en="Video editing",
        description="Video's en clips knippen en monteren in de browser (FilmCraft). Opent en "
        "bewaart in Bestanden; de server doet niets.",
        description_en="Cut and edit videos and clips in the browser (FilmCraft). Opens and "
        "saves in Files; the server does nothing.",
        version="0.21.0",
        asset=Asset(
            version="0.21.0",
            url="https://github.com/storytold/filmcraft/releases/download/v0.21.0/"
            "filmcraft-web-0.21.0.zip",
            sha256="7d4106842646bcd68401a7ccab31cf129e2c3171ed7c18a58a5dfca891869a1f",
            size=23_520_826,
            root="filmcraft-web-0.21.0",
            required=("index.html", "filmcraft_web_bg.wasm"),
        ),
        routers=("app.routers.editors:video",),
        permissions=("bestanden-lezen", "bestanden-schrijven"),
    ),
    # Tekenen in de browser: VectorCraft (github.com/storytold/vectorcraft, MIT of Apache-2.0).
    # De wasm is groot (±200 MB uitgepakt): daarom een download, niet in het image.
    Plugin(
        id="vector-edit",
        category="editor",
        name="Tekenen",
        name_en="Drawing",
        description="Vectortekeningen en logo's maken en bewerken (svg, eps, ai) in de browser "
        "(VectorCraft). Opent en bewaart in Bestanden.",
        description_en="Create and edit vector drawings and logos (svg, eps, ai) in the browser "
        "(VectorCraft). Opens and saves in Files.",
        version="0.25.1",
        asset=Asset(
            version="0.25.1",
            url="https://github.com/storytold/vectorcraft/releases/download/v0.25.1/"
            "vectorcraft-web-0.25.1.zip",
            sha256="30d177e3ca8aa37ed88ea2d3ea2518b52b1d96edc47e7b5cfbed3bc616515b53",
            size=68_668_329,
            root="vectorcraft-web-0.25.1",
        ),
        routers=("app.routers.editors:vector",),
        permissions=("bestanden-lezen", "bestanden-schrijven"),
    ),
)


def by_id() -> dict[str, Plugin]:
    return {p.id: p for p in PLUGINS}
