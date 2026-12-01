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
PLUGINS: tuple[Plugin, ...] = ()


def by_id() -> dict[str, Plugin]:
    return {p.id: p for p in PLUGINS}
