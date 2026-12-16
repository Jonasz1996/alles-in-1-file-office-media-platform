"""De cli van mediabeheer (fase 11).

    python -m app.cli arr-koppel [--qbit-url http://qbittorrent:8080] [--prowlarr-url http://prowlarr:9696]
                                 [--lidarr-url http://lidarr:8686]

Voor de start van de containers qbittorrent, prowlarr en lidarr (install.sh met ARR=aan). Maakt de
mappen `<data>/arr/qbittorrent`, `<data>/arr/prowlarr`, `<data>/import/torrents` (de downloads) en
`<data>/import/arr` (klaar voor de import), en:

- qBittorrent: is er in de app nog geen wachtwoord, dan een nieuw (willekeurig) wachtwoord, als
  hash in `qBittorrent.conf` en versleuteld in de app. Is er al een, dan blijft het zoals het is.
- Prowlarr: de API-sleutel uit `config.xml`; staat daar geen, dan een nieuwe. Dezelfde sleutel
  komt versleuteld in de app.
- Lidarr (muziek, fixlijst 26-11 punt 8): net als Prowlarr een API-sleutel in zijn `config.xml`
  en in de app, en de mappen `<data>/arr/lidarr` en `<data>/import/lidarr` (zijn hoofdmap
  `/music`). Het koppelen aan Prowlarr en qBittorrent doet de app zelf zodra Lidarr draait
  (app/arr/lidarr.py).

Draait meer dan eens zonder iets te breken. Drukt nooit een wachtwoord of sleutel af.
"""

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import secrets
from pathlib import Path

from sqlalchemy.ext.asyncio import async_sessionmaker

from app.arr import linkconf
from app.arr import settings as arr_settings
from app.clitaal import t as _t
from app.config import Settings
from app.db import get_engine

COMMANDS = {"arr-koppel"}
USERNAME = "platform"


def parsers(commands: argparse._SubParsersAction) -> None:
    koppel = commands.add_parser(
        "arr-koppel",
        help=_t(
            "qBittorrent en Prowlarr vooraf instellen en aan de app koppelen",
            "set up qBittorrent and Prowlarr beforehand and connect them to the app",
        ),
    )
    koppel.add_argument("--qbit-url", default="http://qbittorrent:8080")
    koppel.add_argument("--prowlarr-url", default="http://prowlarr:9696")
    koppel.add_argument("--lidarr-url", default="http://lidarr:8686")
    koppel.add_argument(
        "--downloads",
        default="/downloads",
        help=_t(
            "de map in qBittorrent",
            "the folder in qBittorrent",
        ),
    )


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".nieuw")
    tmp.write_text(text)
    tmp.replace(path)


async def koppel(
    settings: Settings,
    qbit_url: str,
    prowlarr_url: str,
    downloads: str,
    lidarr_url: str = "http://lidarr:8686",
) -> list[str]:
    data = Path(settings.data_dir)
    qbit_dir = data / "arr" / "qbittorrent"
    prowlarr_dir = data / "arr" / "prowlarr"
    lidarr_dir = data / "arr" / "lidarr"
    for folder in (
        qbit_dir,
        prowlarr_dir,
        lidarr_dir,
        data / "import" / "torrents",
        data / "import" / "arr",
        data / "import" / "lidarr",
    ):
        folder.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    async with maker() as session:
        conf_file = qbit_dir / "qBittorrent" / "qBittorrent.conf"
        old = await arr_settings.load_qbit(session, settings)
        text = conf_file.read_text() if conf_file.exists() else ""
        if old is not None and linkconf.qbit_matches(text, old.username, old.password):
            if old.url.rstrip("/") != qbit_url.rstrip("/") or old.save_path != downloads:
                # Een adres van één node (bv. http://192.168.1.10:8080) werkt niet na een
                # failover: altijd de qBittorrent van deze node zelf.
                await arr_settings.store_qbit(
                    session,
                    settings,
                    dataclasses.replace(old, url=qbit_url.rstrip("/"), save_path=downloads),
                )
                lines.append(
                    _t(
                        "qBittorrent: adres naar de qBittorrent van deze node gezet",
                        "qBittorrent: address set to the qBittorrent of this node",
                    )
                )
            else:
                lines.append(
                    _t(
                        "qBittorrent: al gekoppeld, niets veranderd",
                        "qBittorrent: already connected, nothing changed",
                    )
                )
        else:
            # Geen login in qBittorrent.conf, of een andere dan in de app (de gebruiker en het
            # wachtwoord op /beheer winnen): qBittorrent.conf gelijk trekken vóór zijn start.
            username = old.username if old is not None and old.username else USERNAME
            password = old.password if old is not None else secrets.token_urlsafe(24)
            _write(
                conf_file,
                linkconf.qbit_conf(text, username=username, password=password, save_path=downloads),
            )
            await arr_settings.store_qbit(
                session,
                settings,
                arr_settings.QBitConf(
                    url=qbit_url,
                    username=username,
                    password=password,
                    category=old.category if old is not None else arr_settings.DEFAULT_CATEGORY,
                    save_path=downloads,
                ),
            )
            lines.append(
                _t(
                    f"qBittorrent: gekoppeld als gebruiker {username}",
                    f"qBittorrent: connected as user {username}",
                )
            )

        xml_file = prowlarr_dir / "config.xml"
        xml = xml_file.read_text() if xml_file.exists() else ""
        key = linkconf.read_prowlarr_key(xml)
        if key is None:
            key = secrets.token_hex(16)
            _write(xml_file, linkconf.prowlarr_conf(xml, key))
            lines.append(
                _t(
                    "Prowlarr: nieuwe API-sleutel gezet",
                    "Prowlarr: new API key set",
                )
            )
        stored = await arr_settings.load_prowlarr(session, settings)
        if stored is None or stored.key != key or stored.url != prowlarr_url.rstrip("/"):
            await arr_settings.store_prowlarr(
                session, settings, arr_settings.ProwlarrConf(prowlarr_url, key)
            )
            lines.append(
                _t(
                    "Prowlarr: gekoppeld",
                    "Prowlarr: connected",
                )
            )
        else:
            lines.append(
                _t(
                    "Prowlarr: al gekoppeld, niets veranderd",
                    "Prowlarr: already connected, nothing changed",
                )
            )

        lid_file = lidarr_dir / "config.xml"
        lid_xml = lid_file.read_text() if lid_file.exists() else ""
        lid_key = linkconf.read_prowlarr_key(lid_xml)
        if lid_key is None:
            lid_key = secrets.token_hex(16)
            _write(lid_file, linkconf.prowlarr_conf(lid_xml, lid_key))
            lines.append(
                _t(
                    "Lidarr: nieuwe API-sleutel gezet",
                    "Lidarr: new API key set",
                )
            )
        old_lid = await arr_settings.load_lidarr(session, settings)
        if old_lid is None or old_lid.key != lid_key or old_lid.url != lidarr_url.rstrip("/"):
            await arr_settings.store_lidarr(
                session,
                settings,
                arr_settings.LidarrConf(
                    lidarr_url, lid_key, old_lid.library if old_lid is not None else None
                ),
            )
            lines.append(
                _t(
                    "Lidarr: gekoppeld",
                    "Lidarr: connected",
                )
            )
        else:
            lines.append(
                _t(
                    "Lidarr: al gekoppeld, niets veranderd",
                    "Lidarr: already connected, nothing changed",
                )
            )
    await get_engine(settings).dispose()
    return lines


def run(settings: Settings, args: argparse.Namespace) -> int:
    for line in asyncio.run(
        koppel(settings, args.qbit_url, args.prowlarr_url, args.downloads, args.lidarr_url)
    ):
        print(line)
    return 0
