"""python -m app.cli db-downgrade, db-backup, geo-load zonder bronnen en office-checkpoint (§3.5,
§3.8): db-downgrade 0007 vraagt om bevestiging en doet daarna precies dat; een onbekende of
latere revisie doet niets. db-backup maakt een kopie van de database terwijl de app draait (fase
6, Keuze 52). geo-load is geen stub meer (Z3): hier alleen zonder bronnen, de rest staat in
tests/geo/test_geo_load.py."""

import os
import sqlite3
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

import anyio
import pytest
import sqlalchemy as sa

from app import cli
from app.db import get_engine
from app.migrate import upgrade
from tests.conftest import database_env

API_DIR = Path(__file__).resolve().parents[1]
HEAD = "0065"

# db-backup maakt een kopie van het SQLite-bestand; op PostgreSQL weigert het en verwijst het
# naar pg_dump (dat toetst tests/test_pg_dialect.py)
BACKUP = pytest.mark.sqlite_only("db-backup kopieert het SQLite-bestand; PostgreSQL: pg_dump")


async def run_cli(settings, *args: str, stdin: bytes | None = None):
    env = {
        **os.environ,
        "PLATFORM_DATA_DIR": str(settings.data_dir),
        "PYTHONDONTWRITEBYTECODE": "1",
        **database_env(settings),
    }
    return await anyio.run_process(
        [sys.executable, "-m", "app.cli", *args],
        cwd=API_DIR,
        env=env,
        check=False,
        input=stdin if stdin is not None else b"",
    )


async def revision(settings) -> str:
    async with get_engine(settings).connect() as conn:
        return await conn.scalar(sa.text("SELECT version_num FROM alembic_version"))


async def has_table(settings, name: str) -> bool:
    async with get_engine(settings).connect() as conn:
        return await conn.run_sync(lambda sync: sa.inspect(sync).has_table(name))


def test_check_downgrade():
    cli.check_downgrade("0007", "0006")
    cli.check_downgrade("0007", "0001")
    for current, target in (
        ("0007", "0007"),  # gelijk: niets te doen
        ("0006", "0007"),  # later: dat is geen downgrade
        ("0007", "9999"),  # bestaat niet
        ("0007", "kapot"),
        (None, "0006"),  # een lege database
    ):
        with pytest.raises(cli.UnknownRevision):
            cli.check_downgrade(current, target)


@pytest.mark.anyio
async def test_downgrade_vraagt_om_bevestiging(settings):
    assert await revision(settings) == HEAD

    result = await run_cli(settings, "db-downgrade", "0007", stdin=b"nee\n")
    assert result.returncode == 1
    out = result.stdout.decode()
    assert f"van revisie {HEAD} terug naar 0007" in out
    # Wat er weggaat, de nieuwste revisie eerst (§3.1a)
    assert cli.BEELD_LOST in out and cli.FACES_LOST in out and cli.SEARCH_LOST in out
    assert out.index(cli.BEELD_LOST) < out.index(cli.FACES_LOST) < out.index(cli.SEARCH_LOST)
    assert 'Typ "ja" om door te gaan' in out
    assert "Niets gedaan." in result.stderr.decode()
    assert await revision(settings) == HEAD

    # Zonder invoer (EOF) ook niet
    result = await run_cli(settings, "db-downgrade", "0007")
    assert result.returncode == 1
    assert await revision(settings) == HEAD

    result = await run_cli(settings, "db-downgrade", "0007", stdin=b"ja\n")
    assert result.returncode == 0, result.stderr.decode()
    assert "De database staat nu op revisie 0007." in result.stdout.decode()
    assert await revision(settings) == "0007"
    assert not await has_table(settings, "media_library")
    assert await has_table(settings, "office_session")
    assert not await has_table(settings, "search_state")

    # Een latere of onbekende revisie: niets
    for target in ("0008", "9999"):
        result = await run_cli(settings, "db-downgrade", target, "--ja")
        assert result.returncode == 1
        assert "bestaat niet of ligt niet vóór de huidige (0007)" in result.stderr.decode()
    assert await revision(settings) == "0007"

    # De app zet hem bij het starten weer op head
    await upgrade(settings)
    assert await revision(settings) == HEAD
    assert await has_table(settings, "media_library")
    assert await has_table(settings, "search_state")


@pytest.mark.anyio
async def test_downgrade_met_ja_vraagt_niets(settings):
    result = await run_cli(settings, "db-downgrade", "0005", "--ja")
    assert result.returncode == 0, result.stderr.decode()
    assert "Typ" not in result.stdout.decode()
    assert await revision(settings) == "0005"


def test_welke_revisies_een_downgrade_weghaalt():
    """Alleen een downgrade die 0010 weghaalt, raakt zoeken en foto's (fase 6, §3.1); 0011 de
    gezichten en 0012 de beeldindex (§3.1a). 0013 (PostgreSQL, 0.8.2) maakt op SQLite niets
    kwijt; op PostgreSQL de plaatsen van foto's (review PG13-2, test hieronder)."""
    chain = [
        "0065",
        "0064",
        "0063",
        "0062",
        "0061",
        "0060",
        "0059",
        "0058",
        "0057",
        "0056",
        "0055",
        "0054",
        "0053",
        "0052",
        "0051",
        "0050",
        "0049",
        "0048",
        "0047",
        "0046",
        "0045",
        "0044",
        "0043",
        "0042",
        "0041",
        "0040",
        "0039",
        "0038",
        "0037",
        "0036",
        "0035",
        "0034",
        "0033",
        "0032",
        "0031",
        "0030",
        "0029",
        "0028",
        "0027",
        "0026",
        "0025",
        "0024",
        "0023",
        "0022",
        "0021",
        "0020",
        "0019",
        "0018",
        "0016",
        "0014",
        "0013",
    ]
    chain += ["0012", "0011", "0010", "0009", "0008"]
    for target, n in [("0064", 1), ("0063", 2), ("0062", 3), ("0061", 4), ("0060", 5),
                      ("0059", 6), ("0058", 7), ("0057", 8), ("0056", 9), ("0055", 10),
                      ("0054", 11), ("0053", 12), ("0052", 13), ("0051", 14), ("0050", 15),
                      ("0049", 16), ("0048", 17), ("0047", 18), ("0046", 19), ("0045", 20),
                      ("0044", 21), ("0043", 22), ("0042", 23), ("0041", 24), ("0040", 25),
                      ("0039", 26), ("0038", 27), ("0037", 28), ("0036", 29), ("0035", 30),
                      ("0034", 31), ("0033", 32), ("0032", 33), ("0031", 34), ("0030", 35),
                      ("0029", 36), ("0028", 37), ("0027", 38), ("0026", 39), ("0025", 40),
                      ("0024", 41), ("0023", 42), ("0022", 43), ("0021", 44), ("0020", 45),
                      ("0019", 46), ("0018", 47), ("0016", 48), ("0014", 49), ("0013", 50),
                      ("0012", 51), ("0011", 52), ("0010", 53), ("0009", 54),
                      ("0007", 56)]:  # fmt: skip
        assert cli.removed_revisions(HEAD, target) == chain[:n], target
    # 0020 (de rangvector van zoeken, alleen PostgreSQL) maakt niets kwijt: de rang is dan die
    # van 0014
    assert cli.lost_lines(["0020"]) == []
    assert cli.lost_lines(["0020", "0019"]) == [cli.COPIES_LOST]
    assert cli.lost_lines(["0013"]) == []
    assert cli.lost_lines(["0016"]) == [cli.ARR_LOST]
    assert cli.lost_lines(["0018", "0016"]) == [cli.RESET_LOST, cli.ARR_LOST]
    assert cli.lost_lines(["0019"]) == [cli.COPIES_LOST]
    assert cli.lost_lines(["0019", "0018"]) == [cli.COPIES_LOST, cli.RESET_LOST]
    assert cli.COPIES_REVISION == "0019"
    assert cli.lost_lines(["0022", "0019"]) == [cli.IPTV_LOST, cli.COPIES_LOST]
    assert cli.lost_lines(["0021", "0020", "0019"]) == [cli.SPORT_LOST, cli.COPIES_LOST]
    assert cli.lost_lines(["0022", "0021"]) == [cli.IPTV_LOST, cli.SPORT_LOST]
    assert cli.lost_lines(["0024", "0023", "0022"]) == [cli.TORRENTS_LOST, cli.IPTV_LOST]
    assert cli.TORRENTS_REVISION == "0024"
    # 0025 (de rij van Whisper) maakt niets kwijt: de gemaakte ondertitels zijn gewone bestanden
    assert cli.lost_lines(["0025"]) == []
    # 0026 (de teller van foute wachtwoorden) ook niet: daarna staan alle tellers op nul
    assert cli.lost_lines(["0026", "0025"]) == []
    # 0027 (het beveiligingslog) ook niet: alleen het log gaat weg, de accounts blijven
    assert cli.lost_lines(["0027", "0026"]) == []
    # 0029 (meldingen) ook niet: alleen de meldingen zelf gaan weg
    assert cli.lost_lines(["0029"]) == []
    # 0031 (favorieten) ook niet: alleen de sterren gaan weg
    assert cli.lost_lines(["0031"]) == []
    # 0032 (activiteit) ook niet: alleen de geschiedenis van Activiteit gaat weg
    assert cli.lost_lines(["0032", "0031"]) == []
    # 0033 (opmerkingen): wel, alle opmerkingen
    assert cli.lost_lines(["0033", "0032"]) == [cli.COMMENTS_LOST]
    # 0034 (agenda-abonnementen) niet: een abonnement wordt een gewone agenda
    assert cli.lost_lines(["0034"]) == []
    # 0035 (agenda's delen) ook niet: alleen de delingen gaan weg
    assert cli.lost_lines(["0035", "0034"]) == []
    # 0036 (herinneringen) ook niet: alleen wat al herinnerd was, kan nog eens komen
    assert cli.lost_lines(["0036", "0035"]) == []
    # 0037 (abonnementen zuinig) ook niet: de volgende ophaling is gewoon weer volledig
    assert cli.lost_lines(["0037", "0036"]) == []
    # 0038 (upscaling van foto's) ook niet: alleen foto's in de rij gaan uit de rij
    assert cli.lost_lines(["0038", "0037"]) == []
    # 0039 (NAS-sync) ook niet: de bestanden staan aan beide kanten; de volgende sync vergelijkt
    assert cli.lost_lines(["0039", "0038"]) == []
    # 0040 (NAS-map) ook niet: de bibliotheek wordt verder van de NAS gelezen, alleen de sync stopt
    assert cli.lost_lines(["0040", "0039"]) == []
    # 0042 (iCal-adres van een agenda) ook niet: alleen de feed-adressen werken niet meer
    assert cli.lost_lines(["0042", "0041"]) == []
    # 0043 (torrent naar een gewone map) ook niet: zo'n lopende download vindt zijn map niet meer
    assert cli.lost_lines(["0043", "0042"]) == []
    # 0030 (passkeys): wel, alle passkeys
    assert cli.lost_lines(["0030", "0029"]) == [cli.PASSKEY_LOST]
    # 0028 (agenda's en adresboeken): wel, alle afspraken en contacten
    assert cli.lost_lines(["0028", "0027", "0024"]) == [cli.DAV_LOST, cli.TORRENTS_LOST]
    assert cli.DAV_REVISION == "0028"
    assert cli.SPORT_REVISION == "0021"
    assert cli.RESET_REVISION == "0018"
    assert cli.ARR_REVISION == "0016"
    assert cli.PG_REVISION == "0013"
    assert cli.removed_revisions("0009", "0008") == ["0009"]
    assert cli.SEARCH_REVISION == "0010"
    assert cli.FACES_REVISION == "0011"
    assert cli.BEELD_REVISION == "0012"


def test_wat_een_downgrade_kwijtmaakt():
    """Per weggehaalde revisie één regel, de nieuwste eerst; een downgrade vóór 0010 zegt niets
    extra."""
    assert cli.lost_lines(["0012"]) == [cli.BEELD_LOST]
    assert cli.lost_lines(["0012", "0011"]) == [cli.BEELD_LOST, cli.FACES_LOST]
    assert cli.lost_lines(["0012", "0011", "0010"]) == [
        cli.BEELD_LOST,
        cli.FACES_LOST,
        cli.SEARCH_LOST,
    ]
    assert cli.lost_lines(["0009", "0008"]) == []


def test_wat_een_downgrade_op_postgresql_kwijtmaakt():
    """Review PG13-2: 0013 terug naar 0012 maakt op PostgreSQL place_id boven int32 NULL, en dat
    zijn alle plaatsen (48 bits, app/geo/load.place_id). Dat zegt de vraag nu, als nieuwste
    eerst. Op SQLite doet 0013 niets, dus daar niet."""
    assert cli.lost_lines(["0013"], postgres=True) == [cli.PG_LOST]
    assert cli.lost_lines(["0013"], postgres=False) == []
    assert cli.lost_lines(["0013", "0012", "0011", "0010"], postgres=True) == [
        cli.PG_LOST,
        cli.BEELD_LOST,
        cli.FACES_LOST,
        cli.SEARCH_LOST,
    ]
    assert cli.lost_lines(["0012"], postgres=True) == [cli.BEELD_LOST]
    assert cli.lost_lines(["0014", "0013"], postgres=True) == [cli.PG_SEARCH_LOST, cli.PG_LOST]
    assert cli.lost_lines(["0014"], postgres=False) == []
    assert "plaatsen" in cli.PG_LOST


def _alinea(path: Path, begin: str) -> str:
    """De alinea van path die met begin start (tot de eerste lege regel)."""
    text = path.read_text(encoding="utf-8")
    start = text.index(begin)
    end = text.find("\n\n", start)
    return " ".join(text[start : end if end >= 0 else None].split())


def test_de_docs_noemen_wat_de_weg_terug_naar_081_kwijtmaakt():
    """Review van PR #6, F16: terug van 0.8.2 naar 0.8.1 op PostgreSQL haalt 0014 en 0013 weg.
    db-downgrade noemt dan PG_SEARCH_LOST en PG_LOST; het runbook en de README van fase 6 noemen
    ze allebei, niet alleen de zoekindex."""
    docs = API_DIR.parent / "docs"
    for path, begin in (
        (docs / "runbooks" / "cluster.md", "Wat `MET_DATABASE=downgrade` doet"),
        (docs / "fase-6" / "README.md", "Terug naar 0.8.1 op PostgreSQL"),
    ):
        part = _alinea(path, begin)
        assert "zoekindex" in part, path.name
        assert "plaatsen van foto's" in part, path.name


@pytest.mark.parametrize("postgres", [True, False], ids=["postgresql", "sqlite"])
def test_de_downgrade_vraagt_met_de_regel_van_postgresql(tmp_path, monkeypatch, postgres):
    """_downgrade geeft _confirm de regel van PostgreSQL alleen op PostgreSQL (zonder database:
    de revisie en het antwoord zijn nagemaakt; er komt geen verbinding)."""
    from app.config import Settings

    url = "postgresql+asyncpg://p@127.0.0.1:1/x" if postgres else ""
    settings = Settings(data_dir=tmp_path, web_dist=tmp_path / "web", jwt_secret="test" * 8,
                        database_url=url)  # fmt: skip
    seen: list[list[str]] = []

    async def at_head(_settings):
        return HEAD

    def confirm(_current, _revision, *, lost):
        seen.append(lost)
        return False

    monkeypatch.setattr(cli, "db_revision", at_head)
    monkeypatch.setattr(cli, "_confirm", confirm)
    assert cli._downgrade(settings, "0012", yes=False) == 1
    assert seen == [
        [
            cli.COMMENTS_LOST,
            cli.PASSKEY_LOST,
            cli.DAV_LOST,
            cli.TORRENTS_LOST,
            cli.IPTV_LOST,
            cli.SPORT_LOST,
            cli.COPIES_LOST,
            cli.RESET_LOST,
            cli.ARR_LOST,
            cli.PG_SEARCH_LOST,
            cli.PG_LOST,
        ]
        if postgres
        else [
            cli.COMMENTS_LOST,
            cli.PASSKEY_LOST,
            cli.DAV_LOST,
            cli.TORRENTS_LOST,
            cli.IPTV_LOST,
            cli.SPORT_LOST,
            cli.COPIES_LOST,
            cli.RESET_LOST,
            cli.ARR_LOST,
        ]
    ]


async def _album_met_regel_items(settings) -> tuple[uuid.UUID, uuid.UUID]:
    """Een album met twee items van een regel die niet gedeeld worden, en één met de hand."""
    user, root, album = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    foto1, foto2, foto3 = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    moment = datetime(2026, 11, 3, 9, 0, tzinfo=UTC)
    # De tijd als datetime met het type van de kolom, niet als ISO-tekst: asyncpg wil een
    # datetime voor timestamptz, en SQLite krijgt zo de tekst die de app zelf schrijft
    tijd = sa.bindparam("t", type_=sa.DateTime(timezone=True))
    async with get_engine(settings).begin() as conn:
        await conn.execute(
            sa.text(
                'INSERT INTO "user" (id, email, display_name, password_hash, role, '
                "quota_bytes, root_id, created_at) VALUES (:id, 'eva@example.nl', 'Eva', 'x', "
                "'user', 0, :root, :t)"
            ).bindparams(tijd),
            {"id": user.hex, "root": root.hex, "t": moment},
        )
        for node_id, name, kind in (
            (root, "", "dir"),
            (album, "Vakantie", "album"),
            (foto1, "een.jpg", "file"),
            (foto2, "twee.jpg", "file"),
            (foto3, "drie.jpg", "file"),
        ):
            await conn.execute(
                sa.text(
                    "INSERT INTO node (id, parent_id, owner_id, name, kind, size, created_at, "
                    "modified_at, search_name) VALUES (:id, :parent, :owner, :name, :kind, 0, "
                    ":t, :t, :search_name)"
                ).bindparams(tijd),
                {
                    "id": node_id.hex,
                    "parent": None if kind != "file" else root.hex,
                    "owner": user.hex,
                    "name": name,
                    # een eigen parameter: op PostgreSQL is name varchar en search_name text
                    "search_name": name,
                    "kind": kind,
                    "t": moment,
                },
            )
        for node_id, source, shared in (
            (foto1, "rule", False),
            (foto2, "rule", False),
            (foto3, "hand", True),
        ):
            await conn.execute(
                sa.text(
                    "INSERT INTO album_item (album_id, node_id, added_at, source, shared) "
                    "VALUES (:album, :node, :t, :source, :shared)"
                ).bindparams(tijd),
                {
                    "album": album.hex,
                    "node": node_id.hex,
                    "t": moment,
                    "source": source,
                    "shared": shared,
                },
            )
    return user, album


async def _items(settings) -> int:
    async with get_engine(settings).connect() as conn:
        return await conn.scalar(sa.text("SELECT count(*) FROM album_item"))


@pytest.mark.anyio
async def test_downgrade_vraagt_naar_regel_items_die_niet_gedeeld_worden(settings):
    """Na 0009 deelt een album elk item, zoals in 0.7.0. db-downgrade noemt het aantal en haalt
    ze eruit als je ja zegt (fase 6, §3.1)."""
    await _album_met_regel_items(settings)
    assert await cli.unshared_rule_items(settings) == 2

    # "nee" op de vraag: ze blijven staan, en de downgrade zelf gaat gewoon door
    result = await run_cli(settings, "db-downgrade", "0009", stdin=b"nee\nja\n")
    assert result.returncode == 0, result.stderr.decode()
    out = result.stdout.decode()
    assert "2 item(s) in een album komen van een regel en worden niet gedeeld" in out
    assert "Die items eerst uit het album halen? [ja]" in out
    assert "Die items blijven in hun album staan." in out
    assert "de personen die je met de hand benoemde" in out
    assert await revision(settings) == "0009"
    assert await _items(settings) == 3

    # Weer vooruit: source en shared zijn nieuw, dus elk item staat weer op 'hand' en gedeeld.
    # Dat is precies waarom de vraag er is.
    await upgrade(settings)
    assert await cli.unshared_rule_items(settings) == 0
    assert await _items(settings) == 3


@pytest.mark.anyio
async def test_downgrade_haalt_de_regel_items_eruit(settings):
    await _album_met_regel_items(settings)
    result = await run_cli(settings, "db-downgrade", "0009", stdin=b"\nja\n")
    assert result.returncode == 0, result.stderr.decode()
    assert "2 item(s) zijn uit hun album gehaald." in result.stdout.decode()
    assert await revision(settings) == "0009"
    assert await _items(settings) == 1  # alleen het item van de hand


@pytest.mark.anyio
async def test_downgrade_met_ja_haalt_ze_eruit_zonder_vragen(settings):
    """Standaard ja: met --ja vraagt hij niets en haalt ze er toch uit."""
    await _album_met_regel_items(settings)
    result = await run_cli(settings, "db-downgrade", "0009", "--ja")
    assert result.returncode == 0, result.stderr.decode()
    assert "Typ" not in result.stdout.decode()
    assert "2 item(s) zijn uit hun album gehaald." in result.stdout.decode()
    assert await _items(settings) == 1


@pytest.mark.anyio
@pytest.mark.parametrize(
    "stdin",
    [b"\nnee\n", b"ja\n", b""],
    ids=["ja-dan-nee", "ja-dan-eof", "eof"],
)
async def test_downgrade_die_niet_doorgaat_haalt_ook_geen_items_weg(settings, stdin):
    """Review Z0, veilig F1: het antwoord op de vraag naar de regel-items doet pas iets na het
    laatste "ja". Wie daarna "nee" zegt, of geen invoer meer heeft, houdt alles: de items en
    de head."""
    await _album_met_regel_items(settings)
    result = await run_cli(settings, "db-downgrade", "0009", stdin=stdin)
    assert result.returncode == 1
    assert "Niets gedaan." in result.stderr.decode()
    assert "uit hun album gehaald" not in result.stdout.decode()
    assert await revision(settings) == HEAD
    assert await _items(settings) == 3
    assert await cli.unshared_rule_items(settings) == 2


@pytest.mark.anyio
async def test_regel_items_en_downgrade_in_een_transactie(settings, monkeypatch):
    """Review Z0, veilig F1: faalt de downgrade halverwege, dan staan de items er nog."""
    await _album_met_regel_items(settings)

    def kapot(cfg, revision):
        raise RuntimeError("downgrade stuk")

    monkeypatch.setattr(cli.command, "downgrade", kapot)
    with pytest.raises(RuntimeError, match="downgrade stuk"):
        await cli.db_downgrade(settings, "0009", drop_rule_items=True)
    assert await revision(settings) == HEAD
    assert await _items(settings) == 3


@pytest.mark.anyio
async def test_downgrade_zonder_regel_items_vraagt_niets_extra(settings):
    result = await run_cli(settings, "db-downgrade", "0009", stdin=b"ja\n")
    assert result.returncode == 0, result.stderr.decode()
    assert "uit het album" not in result.stdout.decode()
    assert await revision(settings) == "0009"


def _backups(settings) -> list[Path]:
    return sorted((settings.data_dir / "backup").glob("*.db"))


@pytest.mark.anyio
@BACKUP
async def test_db_backup_maakt_een_kopie_terwijl_de_app_draait(settings):
    """Keuze 52: een kopie met sqlite3.Connection.backup, genoemd naar de head en de tijd. De
    app blijft draaien: deze test houdt een schrijver open."""
    async with get_engine(settings).begin() as conn:
        await conn.execute(
            sa.text(
                'INSERT INTO "user" (id, email, display_name, password_hash, role, '
                "quota_bytes, root_id, created_at) VALUES (:id, 'eva@example.nl', 'Eva', 'x', "
                "'user', 0, NULL, :t)"
            ),
            {"id": uuid.uuid4().hex, "t": datetime(2026, 11, 3, tzinfo=UTC).isoformat()},
        )
    # Een open transactie die nog niet gecommit is: de kopie hoort hem niet te bevatten
    live = sqlite3.connect(settings.data_dir / "platform.db")
    try:
        live.execute("BEGIN IMMEDIATE")
        live.execute(
            'INSERT INTO "user" (id, email, display_name, password_hash, role, quota_bytes, '
            "root_id, created_at) VALUES (?, 'bram@example.nl', 'Bram', 'x', 'user', 0, NULL, ?)",
            (uuid.uuid4().hex, "2026-11-03T00:00:00+00:00"),
        )
        result = await run_cli(settings, "db-backup")
        assert result.returncode == 0, result.stderr.decode()
    finally:
        live.rollback()
        live.close()

    [copy] = _backups(settings)
    assert str(copy) in result.stdout.decode()
    assert copy.name.startswith(f"platform-{HEAD}-") and cli.BACKUP_RE.match(copy.name)
    assert not list((settings.data_dir / "backup").glob("*.part"))
    # Het is een echte database op dezelfde revisie, met de gecommitte rij en zonder de andere
    with sqlite3.connect(f"file:{copy}?mode=ro", uri=True) as kopie:
        assert kopie.execute("SELECT version_num FROM alembic_version").fetchall() == [(HEAD,)]
        assert kopie.execute('SELECT count(*) FROM "user"').fetchone() == (1,)
        assert kopie.execute('SELECT email FROM "user"').fetchone() == ("eva@example.nl",)
        assert kopie.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    # De database zelf is niet gemigreerd of veranderd
    assert await revision(settings) == HEAD


@pytest.mark.anyio
@BACKUP
async def test_db_backup_houdt_per_head_de_nieuwste(settings):
    folder = settings.data_dir / "backup"
    folder.mkdir()
    # Twee oudere kopieën: een van vóór de migratie (0009) en een van deze head
    oud_0009 = folder / "platform-0009-20260101T000000.000Z.db"
    oud_head = folder / f"platform-{HEAD}-20260101T000000.000Z.db"
    vreemd = folder / "platform-met-de-hand.db"
    for path in (oud_0009, oud_head, vreemd):
        path.write_bytes(b"")

    result = await run_cli(settings, "db-backup")
    assert result.returncode == 0, result.stderr.decode()
    namen = {p.name for p in _backups(settings)}
    assert oud_0009.name in namen  # de laatste kopie van vóór de migratie blijft
    assert oud_head.name not in namen  # van deze head blijft alleen de nieuwste
    assert vreemd.name in namen  # wat niet van ons lijkt, blijft ook staan
    assert len(namen) == 3

    # Nog een keer: nog steeds één per head, en de nieuwste
    result = await run_cli(settings, "db-backup")
    assert result.returncode == 0, result.stderr.decode()
    van_head = sorted(p.name for p in _backups(settings) if p.name.startswith(f"platform-{HEAD}"))
    assert len(van_head) == 1
    assert van_head[0] > oud_head.name


@pytest.mark.anyio
@BACKUP
async def test_db_backup_zonder_database(settings, tmp_path):
    leeg = tmp_path / "leeg"
    leeg.mkdir()
    result = await run_cli(settings.model_copy(update={"data_dir": leeg}), "db-backup")
    assert result.returncode == 1
    assert "Er is nog geen database" in result.stderr.decode()
    assert not (leeg / "backup").exists()


@pytest.mark.anyio
async def test_de_commandos_van_zoeken_zijn_gebouwd(settings):
    """Geen stub meer: geo-load (Z3) bouwt places.sqlite. Zonder bronnen in geo_src (data_dir/geo)
    zegt hij dat, exitcode 1, en maakt hij niets; de rest van het gedrag staat in
    tests/geo/test_geo_load.py."""
    assert cli.SEARCH_STUBS == {}
    result = await run_cli(settings, "geo-load")
    assert result.returncode == 1, result.stderr.decode()
    assert "De bronnen staan niet in" in result.stderr.decode()
    assert not (settings.data_dir / "geo" / "places.sqlite").exists()


@pytest.mark.anyio
async def test_de_stubs_van_gezichten_en_beeld(settings):
    """Er is geen stub van gezichten en beeld meer (A0 zette ze, §3.5): analyse-bench en
    analyse-kwaliteit bouwde X2b, beeld-status, beeld-bench en beeld-kwaliteit X3b. Met de
    analyse uit (zoals 0.8.0) doen ze niets: exitcode 1, één regel op stderr, niets op stdout, en
    niets in de datamap. Met de analyse aan: tests/people/faces/test_faces_meten.py en
    tests/beeld/test_beeld_cli.py."""
    assert cli.ANALYSE_STUBS == {}
    before = sorted(str(p.relative_to(settings.data_dir)) for p in settings.data_dir.rglob("*"))
    for name in ("beeld-status", "beeld-bench", "beeld-kwaliteit"):
        result = await run_cli(settings, name)
        assert result.returncode == 1, result.stderr.decode()
        assert result.stderr.decode() == (
            "Zoeken op beeld staat uit: de analyse staat uit (ANALYSE).\n"
        )
        assert result.stdout == b""
    for name in ("analyse-bench", "analyse-kwaliteit"):
        result = await run_cli(settings, name)
        assert result.returncode == 1, result.stderr.decode()
        assert result.stderr.decode() == (
            f"{name}: niets gemeten: gezichten staan uit (ANALYSE=uit of geen"
            " PLATFORM_FACES_KEYS)\n"
        )
        assert result.stdout == b""
    after = sorted(str(p.relative_to(settings.data_dir)) for p in settings.data_dir.rglob("*"))
    assert after == before


@pytest.mark.anyio
async def test_office_checkpoint_zonder_office(settings):
    """Zonder office is er niets open: 0 documenten, en geen fout."""
    result = await run_cli(settings, "office-checkpoint", "--wait", "1")
    assert result.returncode == 0, result.stderr.decode()
    assert "Tussentijds opgeslagen: 0 document(en)." in result.stdout.decode()
