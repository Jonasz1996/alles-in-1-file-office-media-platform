"""Beheer vanaf de commandoregel, voor als het via de web-app niet meer gaat.

    docker exec <container> python -m app.cli reset-2fa <e-mailadres>
    docker exec <container> python -m app.cli make-admin <e-mailadres>

reset-2fa is er voor de laatste beheerder die zijn telefoon én de herstelcodes kwijt is,
of die niet meer binnenkomt omdat iemand anders de tweede factor met foute pogingen
geblokkeerd houdt (zie FREE_ATTEMPTS in app/routers/auth.py). Het zet 2FA uit, heft de
blokkade op en trekt alle logins van dat account in. Daarna log je in met alleen het
wachtwoord en zet je 2FA opnieuw aan.

    docker exec -it <container> python -m app.cli reset-account <code> [--minuten 60]
    docker exec <container> python -m app.cli reset-log

reset-account is er voor wie niet meer binnenkan (wachtwoord en/of 2FA kwijt). De gebruiker
klikt op de inlogpagina op "Wachtwoord vergeten of kan niet inloggen?", vult de login in en
krijgt een code (RESET-XXXX-XXXX-XXXX-XXXX, 24 uur geldig) die de beheerder hier plakt. Het zet
2FA uit zoals reset-2fa, en geeft een tijdelijk wachtwoord dat standaard een uur werkt. Bij de
eerste aanmelding moet de gebruiker een eigen wachtwoord kiezen en daarna 2FA opnieuw
aanzetten. In plaats van de code kan ook een e-mailadres. Elke reset komt in de tabel
account_reset (reset-log toont ze) en in het log.

make-admin is er voor als er geen (actieve) beheerder meer is om het via /beheer te doen: het
maakt het account beheerder en heft een blokkade op. Niet voor een account dat al wordt
verwijderd (een taak user.delete staat klaar of loopt): die taak zou gewoon doorgaan.

    docker exec <container> python -m app.cli db-downgrade <revisie> [--ja]
    docker exec <container> python -m app.cli db-backup
    docker exec <container> python -m app.cli office-checkpoint [--wait 30]

db-downgrade zet het schema van de database terug naar een eerdere revisie (Alembic
downgrade), bijvoorbeeld 0006 vóór het terugzetten van een image van fase 3 (M19): een oudere
app start niet op een nieuwer schema. Het vraagt eerst om bevestiging (typ "ja"), tenzij --ja.
Wat alleen in de nieuwere kolommen en tabellen stond, is daarna weg. Stop de app eerst.
Haalt de downgrade 0010 weg (fase 6), dan zegt hij ook wat er van zoeken en foto's weggaat, en
vraagt hij of album-items van een regel die niet gedeeld worden eerst uit hun album moeten
(standaard ja): in 0.7.1 deelt een album elk item. Haalt hij 0012 (zoeken op beeld) of 0011
(gezichten) weg, dan zegt hij ook dat; 0011 wist de gezichten met secure_delete. Na de downgrade
gaat de WAL leeg (wal_checkpoint(TRUNCATE)), zodat er niets van in -wal blijft. Terug naar 0.8.0
is db-downgrade 0010, naar 0.7.1 db-downgrade 0009. Houdt een ander proces de database open, dan
lukt dat laatste niet binnen 10 s: de downgrade is dan gedaan, maar het commando zegt het op
stderr en eindigt met exitcode 3. Stop dan de app en draai `python -m app.cli db-checkpoint`.

    docker exec <container> python -m app.cli backup-melding gelukt|mislukt [--waar …] [--reden …]

backup-melding zet een melding in het belletje van elke beheerder (meldingencentrum, UX 1-12): voor
een reservekopie die buiten de app gemaakt is (cluster: platform-ctl.sh db-backup met pg_dump).
db-backup doet het zelf.

db-backup maakt een reservekopie van de database met sqlite3.Connection.backup, terwijl de app
draait (Keuze 52 van fase 6). Het bestand komt in /data/backup en heet naar de alembic-head en
de tijd: platform-0012-<tijd>.db. Per head blijft de nieuwste; zo staat de kopie van vóór een
migratie er na nieuwe kopieën nog. Het migreert niets. De kopie heeft geen gezichten en geen
beeld. install.sh draait dezelfde tekst (app/backup.py, alleen de standaardbibliotheek) met het
image dat er nog draait, want dit commando bestaat in oudere images niet. Op PostgreSQL weigert
het met exitcode 2: daar maakt pg_dump de kopie (cluster: platform-ctl.sh db-backup).

    docker exec <container> python -m app.cli db-copy <postgresql+asyncpg://…> [--leegmaken]

db-copy zet de database van één node (SQLite) over naar PostgreSQL, voor het cluster: schema
tot dezelfde revisie, alle rijen, reeksen en een natelling per tabel (app/dbcopy.py).

office-checkpoint vraagt de document server om alle open documenten tussentijds op te slaan
en wacht daar hooguit --wait seconden op (vóór het stoppen of bijwerken van office). Het
zegt hoeveel documenten zijn opgeslagen.

    docker exec <container> python -m app.cli previews-recheck

previews-recheck is "Alles nalopen" van /beheer → Taken: elke foto, video en ander bestand
zonder (complete) preview gaat opnieuw in de rij, ook een mislukte of een waarvan het bestand
op schijf ontbreekt. De draaiende app pakt het binnen enkele seconden op (docs/fotos-indexeren.md).

Mediabeheer (fase 11, app/arr/cli.py): qBittorrent en Prowlarr vooraf instellen en koppelen,
vóór hun containers starten (install.sh met ARR=aan; nooit een geheim in de uitvoer):

    python -m app.cli arr-koppel [--qbit-url …] [--prowlarr-url …] [--downloads /downloads]

Media (fase 5), elk een dunne aanroep van een functie in app/media (de pakketten bouwen ze; tot
dan zegt een stub dat media uit staat):

    python -m app.cli media-import /data/import/Films --naar /Films --eigenaar <e-mail>
                                    [--verplaats]
    python -m app.cli media-parse <pad>…
    python -m app.cli media-status [--wait 20] [--sessions]
    python -m app.cli media-provider-check [--opnemen]
    python -m app.cli media-loadtest [--sessies 3] [--duur 300] [--codec h264] [--json uit.json]
                                     [--extern <adres>] [--film <id> …]

Een fout van media (zoals 503 media_off) geeft de melding en exitcode 1.

Zoeken en foto's (fase 6), elk een dunne aanroep van app/search/bench.py (Z1):

    python -m app.cli search-bench --data /tmp/boom [--n 100000] [--seed 6] [--profiel groot]
    python -m app.cli search-rebuild [--stuk 2000]
    python -m app.cli search-triggers
    python -m app.cli search-check [--n 1000] [--volledig] [--seed 6]

    python -m app.cli bench --los [--n 100000] [--seed 6]

search-bench maakt de boom van 100.000 om zoeken te meten, in een nieuwe map (nooit in die van
de app). search-rebuild herbouwt de zoekindex in stukken terwijl de app draait; search-triggers
zet de triggers van zoeken terug en herbouwt daarna; search-check vergelijkt willekeurige nodes
met de bron (exitcode 1 bij een verschil). bench --los (Z7, Keuze 54; app/search/benchlos.py)
meet zoeken op deze machine met tools/zoekbench/bench.py, in een tijdelijke map onder de data,
en zet de uitkomst op /beheer.

Plaatsnamen en landen (Z3, Keuze 29): places.sqlite bouwen uit de bronnen in geo_src (de app
doet het zelf bij de start als hij ontbreekt; exitcode 1 als een bron ontbreekt of niet klopt):

    python -m app.cli geo-load [--force]

De container analyse (fase 6, Keuze 59; gezichten en zoeken op beeld):

    python -m app.cli analyse-status [--wait 20]

analyse-status zegt de stand: ok, off, down (met de reden) of models_missing (met de modellen).
Antwoordt de worker, dan volgen per model of het klopt, de grenzen van de container en de
opdrachten die hij kent (app/analyse/status.py, X2a). Met --wait wacht hij hooguit zoveel
seconden tot de stand ok is (install.sh, na de start van de container) en is de exitcode altijd
0: de regels zeggen wat er is, zoals media-status. Zonder --wait is de exitcode 1 bij down en
models_missing. Staat de analyse uit, dan raakt hij de socket niet aan.

Gezichten meten (X2b, app/people/faces/meten.py; alleen als gezichten draaien, anders doen ze
niets):

    python -m app.cli analyse-bench [--fotos 200]
    python -m app.cli analyse-kwaliteit

analyse-bench stuurt gemaakte foto's door de worker en geeft ms per foto, foto's per minuut en
de geschatte tijd voor wat er wacht; analyse-kwaliteit meet de precisie van de voorstellen tegen
de eigen ja en nee, en de zuiverheid en recall van de groepen (exitcode 3 als een poort niet
gehaald is). Allebei: alleen getallen, de uitkomst ook op /beheer; exitcode 1 als er niets
gemeten is.

beeld-status, beeld-bench en beeld-kwaliteit (X3) staan in app/beeld/cli.py; met de analyse uit
doen ze niets (exitcode 1).

Op PostgreSQL staat de analyse alleen aan met PLATFORM_ANALYSE_POSTGRES=true en de triggers van
migratie 0013 (app/analyse/pgcheck.py; 0.8.2, P4). De sleutels van gezichten (app/people/faces/
keycheck.py):

    python -m app.cli sleutels-check [--opruimen]
    python -m app.cli backup-wipe-tables

sleutels-check zegt of elke eigenaar met versleutelde gezichten (en gezichten aan) een sleutel
heeft: een gewoon bestand van 32 bytes, 0600, van gebruiker 10001, in een sleutelmap die geen
symlink is. Exitcode 0 alleen als dat zo is, anders 1. --opruimen haalt de sleutels weg van wie
geen rijen van gezichten meer heeft en gezichten niet aan heeft (of niet meer bestaat).
backup-wipe-tables zegt welke tabellen een kopie van de database leeg moet maken, één per regel.
Allebei: alleen aantallen of namen van tabellen, nooit een sleutel of een pad.
"""

import argparse
import asyncio
import json
import logging
import secrets
import sqlite3
import sys
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from alembic import command
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from alembic.util import CommandError
from fastapi import HTTPException
from sqlalchemy import delete, func, make_url, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import backup, errors, previews, resetcode
from app.analyse import pgcheck
from app.arr import cli as arr_cli
from app.beeld import cli as beeld_cli
from app.clitaal import english, yes
from app.clitaal import t as _t
from app.config import Settings, get_settings
from app.db import get_engine
from app.geo import load as geo_load
from app.migrate import alembic_config
from app.migrate import checkpoint as wal_checkpoint
from app.models import AccountReset, AlbumItem, ResetRequest, User
from app.people.faces import keycheck
from app.routers.auth import aware, being_deleted, reset_totp
from app.search import bench as search_bench
from app.search import benchlos
from app.security import new_password_hash

log = logging.getLogger("app.cli")


class BeingDeleted(Exception):
    """Voor dit account staat een taak user.delete klaar of loopt er een."""


async def reset_2fa(settings: Settings, email: str) -> bool:
    """False als er geen account met dit e-mailadres is."""
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    async with maker() as session:
        user = await session.scalar(
            select(User).where(func.lower(User.email) == email.strip().lower())
        )
        if user is None:
            return False
        await reset_totp(session, user, keep=None)
        return True


# Hoe lang een tijdelijk wachtwoord van reset-account werkt, standaard en hoogstens (minuten)
RESET_MINUTES = 60
RESET_MAX_MINUTES = 24 * 60


@dataclass
class AccountResetDone:
    email: str
    password: str
    expires_at: datetime
    disabled: bool


class ResetRefused(Exception):
    """reset-account kon niet: de code is onbekend, verlopen of al gebruikt, of er is geen
    account voor die login. De tekst is voor de beheerder."""


def temp_password() -> str:
    """16 tekens uit een alfabet zonder lettertekens die op elkaar lijken (0/O, 1/l/I), in
    groepjes van vier: makkelijk over te typen of voor te lezen. ±93 bits."""
    alphabet = "abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    chars = "".join(secrets.choice(alphabet) for _ in range(16))
    return "-".join(chars[i : i + 4] for i in range(0, 16, 4))


async def _login_from_code(session: AsyncSession, code: str) -> str:
    """De login van het openstaande verzoek met deze code; het verzoek telt dan als gebruikt."""
    request = await session.scalar(
        select(ResetRequest).where(ResetRequest.token_hash == resetcode.code_hash(code))
    )
    if request is None or request.used_at is not None:
        raise ResetRefused(
            _t(
                f"De code {code} is onbekend of al gebruikt. Laat de gebruiker op de inlogpagina "
                "een nieuwe code vragen.",
                f"The code {code} is unknown or already used. Have the user ask for a new code "
                "on the sign-in page.",
            )
        )
    now = datetime.now(UTC)
    if aware(request.expires_at) <= now:
        raise ResetRefused(
            _t(
                f"De code {code} is verlopen (op {_when(request.expires_at)}). Laat de gebruiker "
                "op de inlogpagina een nieuwe code vragen.",
                f"The code {code} has expired (at {_when(request.expires_at)}). Have the user ask "
                "for a new code on the sign-in page.",
            )
        )
    request.used_at = now
    return request.login


async def reset_account(
    settings: Settings, target: str, minutes: int = RESET_MINUTES
) -> AccountResetDone | None:
    """2FA uit (met herstelcodes en blokkade), een tijdelijk wachtwoord dat `minutes` minuten
    werkt en bij de eerste aanmelding gewijzigd moet worden, alle logins ingetrokken, en een rij
    in het logboek account_reset. Raakt alleen de aanmelding van dit account: geen bestanden,
    mappen, delingen of andere accounts.

    target is een code van de inlogpagina (RESET-XXXX-...; zie ResetRequest), of een
    e-mailadres. Een code die onbekend, verlopen of gebruikt is, of die bij een login zonder
    account hoort: ResetRefused. Een e-mailadres zonder account: None."""
    code = resetcode.normalize(target)
    password = temp_password()
    password_hash = await new_password_hash(password)
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    async with maker() as session:
        email = await _login_from_code(session, code) if code else target
        user = await session.scalar(
            select(User).where(func.lower(User.email) == email.strip().lower())
        )
        if user is None:
            if code is None:
                return None
            # Het verzoek is gebruikt: dezelfde code nog eens geeft dan "al gebruikt"
            await session.commit()
            raise ResetRefused(
                _t(
                    f"De code {code} hoort bij de login '{email}', maar daar is geen account "
                    "voor. Vraag de gebruiker met welk e-mailadres die inlogt, en laat daarmee een "
                    "nieuwe code vragen.",
                    f"The code {code} belongs to the login '{email}', but there is no account "
                    "for it. Ask the user which email address they sign in with, and have them ask "
                    "for a new code with it.",
                )
            )
        expires_at = datetime.now(UTC) + timedelta(minutes=minutes)
        user.password_hash = password_hash
        user.password_temp_until = expires_at
        session.add(AccountReset(user_id=user.id, email=user.email, expires_at=expires_at))
        # reset_totp commit alles samen: 2FA uit, herstelcodes weg, logins ingetrokken, en
        # het verzoek gebruikt
        await reset_totp(session, user, keep=None)
        log.warning(
            "reset-account: account %s (%s) gereset vanaf de commandoregel (%s); tijdelijk "
            "wachtwoord geldig tot %s",
            user.email,
            user.id,
            "met een code van de inlogpagina" if code else "op e-mailadres",
            expires_at.isoformat(timespec="minutes"),
        )
        return AccountResetDone(user.email, password, expires_at, user.disabled_at is not None)


async def reset_log(settings: Settings, limit: int = 50) -> list[AccountReset]:
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    async with maker() as session:
        rows = await session.scalars(
            select(AccountReset).order_by(AccountReset.created_at.desc()).limit(limit)
        )
        return list(rows)


def _when(moment: datetime | None) -> str:
    if moment is None:
        return "-"
    return aware(moment).astimezone().strftime("%Y-%m-%d %H:%M")


def _reset_account(settings: Settings, target: str, minutes: int) -> int:
    if not 1 <= minutes <= RESET_MAX_MINUTES:
        print(
            _t(
                f"--minuten moet tussen 1 en {RESET_MAX_MINUTES} liggen.",
                f"--minuten must be between 1 and {RESET_MAX_MINUTES}.",
            ),
            file=sys.stderr,
        )
        return 2

    async def run() -> AccountResetDone | None:
        try:
            return await reset_account(settings, target, minutes)
        finally:
            await get_engine(settings).dispose()

    try:
        done = asyncio.run(run())
    except ResetRefused as refused:
        print(str(refused), file=sys.stderr)
        return 1
    if done is None:
        print(
            _t(
                f"Er is geen account met e-mailadres {target}.",
                f"There is no account with email address {target}.",
            ),
            file=sys.stderr,
        )
        return 1
    print(
        _t(
            f"Account {done.email} is gereset.",
            f"Account {done.email} has been reset.",
        )
    )
    print()
    print(
        _t(
            f"    Tijdelijk wachtwoord: {done.password}",
            f"    Temporary password: {done.password}",
        )
    )
    print()
    print(
        _t(
            f"Het werkt tot {_when(done.expires_at)} (over {minutes} minuten). Na het aanmelden",
            f"It works until {_when(done.expires_at)} (in {minutes} minutes). After signing in",
        )
    )
    print(
        _t(
            "moet de gebruiker meteen een eigen wachtwoord kiezen en daarna 2FA opnieuw",
            "the user must choose a password of their own right away and then turn on 2FA",
        )
    )
    print(
        _t(
            "aanzetten. 2FA, de herstelcodes en alle logins van dit account zijn ingetrokken.",
            "again. 2FA, the recovery codes and all logins of this account have been revoked.",
        )
    )
    print(
        _t(
            "Bestanden, mappen, delingen en instellingen blijven zoals ze waren.",
            "Files, folders, shares and settings stay as they were.",
        )
    )
    print(
        _t(
            "Geef het wachtwoord persoonlijk door, niet via mail of chat.",
            "Hand over the password in person, not by mail or chat.",
        )
    )
    if done.disabled:
        print()
        print(
            _t(
                "Let op: dit account is geblokkeerd door een beheerder. Zo kan het niet inloggen;",
                "Note: this account is blocked by an admin. That way it cannot sign in;",
            )
        )
        print(
            _t(
                "hef de blokkade op op /beheer, of met: python -m app.cli make-admin <e-mail>.",
                "lift the block in /beheer, or with: python -m app.cli make-admin <email>.",
            )
        )
    return 0


def _setup_code(settings: Settings) -> int:
    """De eenmalige setup-code voor de eerste beheerder (app/setupcode.py). Exitcode 0 en de
    code op stdout; 3 en niets op stdout als er al een beheerder is (of de code uit staat)."""
    from app import setupcode

    async def run() -> str | None:
        try:
            maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
            async with maker() as session:
                return await setupcode.current(session, settings)
        finally:
            await get_engine(settings).dispose()

    code = asyncio.run(run())
    if not code:
        print(
            _t(
                "Geen setup-code nodig: er is al een beheerder.",
                "No setup code needed: there already is an admin.",
            ),
            file=sys.stderr,
        )
        return 3
    print(code)
    return 0


def _reset_log(settings: Settings) -> int:
    async def run() -> list[AccountReset]:
        try:
            return await reset_log(settings)
        finally:
            await get_engine(settings).dispose()

    rows = asyncio.run(run())
    if not rows:
        print(
            _t(
                "Nog geen resets.",
                "No resets yet.",
            )
        )
        return 0
    print(
        _t(
            f"{'gereset':16}  {'verloopt':16}  {'aangemeld':16}  {'gewijzigd':16}  account",
            f"{'reset':16}  {'expires':16}  {'signed in':16}  {'changed':16}  account",
        )
    )
    for row in rows:
        print(
            f"{_when(row.created_at):16}  {_when(row.expires_at):16}  {_when(row.used_at):16}  "
            f"{_when(row.changed_at):16}  {row.email}"
        )
    return 0


async def make_admin(settings: Settings, email: str) -> bool:
    """Maakt het account beheerder en heft een blokkade op. False als het er niet is;
    BeingDeleted als het al wordt verwijderd (zoals PATCH /users/{id}: 409
    user_being_deleted)."""
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    async with maker() as session:
        user = await session.scalar(
            select(User).where(func.lower(User.email) == email.strip().lower())
        )
        if user is None:
            return False
        if await being_deleted(session, [user.id]):
            raise BeingDeleted(email)
        user.role = "admin"
        user.disabled_at = None
        await session.commit()
        return True


class UnknownRevision(Exception):
    """De revisie bestaat niet, of ligt niet vóór de huidige."""


class NoDatabase(Exception):
    """Er is nog geen database om een kopie van te maken."""


class NoRevision(Exception):
    """De database staat op geen enkele (leesbare) revisie."""


class NotSqlite(Exception):
    """Dit commando werkt alleen met SQLite."""


async def db_revision(settings: Settings) -> str | None:
    """De revisie waar de database nu op staat (None: nog leeg)."""

    def read(connection) -> str | None:
        return MigrationContext.configure(connection).get_current_revision()

    async with get_engine(settings).connect() as conn:
        return await conn.run_sync(read)


def check_downgrade(current: str | None, revision: str) -> None:
    """UnknownRevision als revision geen eerdere revisie van current is."""
    script = ScriptDirectory.from_config(alembic_config(""))
    try:
        script.get_revision(revision)
    except CommandError as exc:
        raise UnknownRevision(revision) from exc
    if current is None or revision == current:
        raise UnknownRevision(revision)
    earlier = {r.revision for r in script.iterate_revisions(current, "base")}
    if revision not in earlier:
        raise UnknownRevision(revision)


async def db_downgrade(
    settings: Settings, revision: str, *, drop_rule_items: bool = False
) -> tuple[int, bool]:
    """Alembic downgrade naar revision, in één transactie. drop_rule_items: eerst de album-items
    van een regel die niet gedeeld worden uit hun album (§3.1), in dezelfde transactie; faalt de
    downgrade, dan staan ze er nog. Daarna de WAL leeg (app.migrate.checkpoint, §3.1a): wat 0011
    met secure_delete wiste, staat dan ook niet meer in platform.db of -wal. Het aantal items dat
    eruit ging, en of de WAL leeg is: False als een lezer het checkpoint tegenhield, en dan staat
    wat de downgrade wiste nog in platform.db (review A0, veilig F2)."""
    cfg = alembic_config(settings.db_url)

    def run(connection) -> int:
        removed = 0
        if drop_rule_items:
            result = connection.execute(
                delete(AlbumItem).where(AlbumItem.source == "rule", AlbumItem.shared == 0)
            )
            removed = int(result.rowcount)
        cfg.attributes["connection"] = connection
        cfg.attributes["timezone"] = settings.timezone
        command.downgrade(cfg, revision)
        return removed

    async with get_engine(settings).begin() as conn:
        removed = await conn.run_sync(run)
    return removed, await wal_checkpoint(settings)


# De revisie van zoeken en foto's: alleen een downgrade die hém weghaalt, raakt de zoekindex,
# de plekken, de hashes, de personen en de regels van slimme albums (fase 6, §3.1)
SEARCH_REVISION = "0010"
# De revisies van gezichten en van zoeken op beeld (fase 6, §3.1a)
FACES_REVISION = "0011"
BEELD_REVISION = "0012"
# De revisie van PostgreSQL (0.8.2): op SQLite doet hij niets
PG_REVISION = "0013"
# De revisie van mediabeheer (fase 11): de lijst van gevolgde films en series
ARR_REVISION = "0016"
# De revisie van account resetten (tijdelijk wachtwoord en het logboek van de resets)
RESET_REVISION = "0018"
# De revisie van replicatie per bibliotheek (kopieën in het cluster)
COPIES_REVISION = "0019"
# Live tv (IPTV): kanalen, gids en favorieten
IPTV_REVISION = "0022"
# De pagina Torrents: verzoeken in eigen woorden en zelf gekozen downloads
TORRENTS_REVISION = "0024"
# Agenda's en adresboeken (CalDAV en CardDAV)
DAV_REVISION = "0028"
# Passkeys (WebAuthn)
COMMENTS_REVISION = "0033"
PASSKEY_REVISION = "0030"
# De revisie van sport (de activiteiten uit GPX en TCX)
SPORT_REVISION = "0021"
# De zoekindex op PostgreSQL (0.8.2, P5): op SQLite doet hij niets
PG_SEARCH_REVISION = "0014"


def removed_revisions(current: str, revision: str) -> list[str]:
    """De revisies die een downgrade van current naar revision weghaalt."""
    script = ScriptDirectory.from_config(alembic_config(""))
    return [
        rev.revision
        for rev in script.iterate_revisions(current, revision)
        if rev.revision != revision
    ]


async def unshared_rule_items(settings: Settings) -> int:
    """Hoeveel album-items van een regel niet gedeeld worden (source 'rule', shared 0).

    Na een downgrade naar 0009 is de kolom shared weg en deelt een album elk item, zoals in
    0.7.1 (fase 6, §3.1). Die items zouden dus ineens wél gedeeld zijn.
    """
    async with get_engine(settings).connect() as conn:
        found = await conn.scalar(
            select(func.count())
            .select_from(AlbumItem.__table__)
            .where(AlbumItem.source == "rule", AlbumItem.shared == 0)
        )
    return int(found or 0)


BACKUP_DIR = "backup"
# De kopie zelf staat in app/backup.py: één tekst, die install.sh ook draait (Z7, Keuze 52)
BACKUP_RE = backup.NAME_RE


def sqlite_file(settings: Settings) -> Path:
    """Het bestand van de database; NotSqlite als het geen SQLite is."""
    url = make_url(settings.db_url)
    if url.get_backend_name() != "sqlite" or not url.database or url.database == ":memory:":
        raise NotSqlite(settings.db_url)
    return Path(url.database)


def db_backup(settings: Settings) -> Path:
    """Een reservekopie van de database naar data_dir/backup, terwijl de app draait (Keuze 52).

    sqlite3.Connection.backup geeft een kopie die klopt, ook met schrijvers erbij; de kopie heeft
    geen gezichten en geen beeld (app/backup.py). Dit commando migreert niets en raakt de
    database zelf niet aan. Het bestand heet naar de alembic-head en de tijd; per head blijft de
    nieuwste.
    """
    source = sqlite_file(settings)
    if not source.exists():
        raise NoDatabase(source)
    try:
        return backup.copy(source, settings.data_dir / BACKUP_DIR)
    except backup.NoHead as exc:
        raise NoRevision(str(source)) from exc


async def office_checkpoint(settings: Settings, wait: float) -> int:
    """Tussentijds opslaan van alle open documenten (sweep.checkpoint_all); het aantal."""
    from app.office import runtime, sweep

    runtime.bind(None, settings)
    try:
        return await sweep.checkpoint_all(wait)
    finally:
        runtime.unbind()


# Wat een downgrade die 0010 weghaalt, kwijtmaakt (fase 6, §3.1 en §3.10)
SEARCH_LOST = (
    "Weg zijn daarna: de zoekindex, de plekken van foto's, de hashes voor duplicaten, de "
    "personen die je met de hand benoemde en de regels van slimme albums. Bestanden, delingen "
    "en albums blijven, en zoeken op naam werkt gewoon."
)
SEARCH_LOST_EN = (
    "Gone afterwards: the search index, the places of photos, the hashes for duplicates, the "
    "people you named by hand and the rules of smart albums. Files, shares "
    "and albums stay, and search by name keeps working."
)


# Wat een downgrade die 0012 of 0011 weghaalt, kwijtmaakt (§3.1a, Keuze 76)
BEELD_LOST = "De beeldindex gaat weg. Je foto's blijven."
BEELD_LOST_EN = "The image index goes away. Your photos stay."
FACES_LOST = (
    "De gezichten gaan weg: wat de analyse vond, met de voorstellen en de groepen, en wie welk "
    "bestand uploadde. Je foto's blijven."
)
FACES_LOST_EN = (
    "The faces go away: what the analysis found, with the suggestions and the groups, and who "
    "uploaded which file. Your photos stay."
)


# Wat een downgrade die 0019 weghaalt, kwijtmaakt. Een oudere versie kijkt niet in blobs-r1/ tot
# blobs-r3/: wat daar staat, moet eerst terug naar blobs/ (docs/runbooks/replicatie.md)
COMMENTS_LOST = (
    "Alle opmerkingen onder mappen en bestanden gaan weg. De mappen en bestanden zelf blijven."
)
COMMENTS_LOST_EN = (
    "All comments on folders and files go away. The folders and files themselves stay."
)
PASSKEY_LOST = (
    "Alle passkeys gaan weg. Inloggen gaat daarna weer met wachtwoord (en 2FA); een nieuwere "
    "versie vraagt om de passkeys opnieuw toe te voegen."
)
PASSKEY_LOST_EN = (
    "All passkeys go away. Afterwards you sign in with a password (and 2FA) again; a newer "
    "version asks you to add the passkeys again."
)
DAV_LOST = (
    "Alle agenda's en adresboeken gaan weg (afspraken, taken en contacten). Exporteer ze eerst "
    "in je agenda- of contacten-app als je ze wilt houden."
)
DAV_LOST_EN = (
    "All calendars and address books go away (events, tasks and contacts). Export them first "
    "in your calendar or contacts app if you want to keep them."
)
TORRENTS_LOST = (
    "De pagina Torrents gaat leeg: de verzoeken in eigen woorden en de lijst van zelf gekozen "
    "downloads. Wat al in een bibliotheek staat, blijft."
)
TORRENTS_LOST_EN = (
    "The Torrents page is emptied: the requests in your own words and the list of downloads "
    "you picked yourself. What is already in a library stays."
)
IPTV_LOST = (
    "Live tv gaat weg: de kanalen, de gids en de favorieten. De instellingen (m3u en gids) "
    "blijven in de tabel setting staan; een nieuwere versie leest ze opnieuw."
)
IPTV_LOST_EN = (
    "Live TV goes away: the channels, the guide and the favourites. The settings (m3u and "
    "guide) stay in the table setting; a newer version reads them again."
)
SPORT_LOST = (
    "Alle sportactiviteiten gaan weg (ook de bewaarde GPX- en TCX-bestanden erin). Download ze "
    "eerst als je ze wilt houden; wat in Bestanden staat, blijft."
)
SPORT_LOST_EN = (
    "All sport activities go away (including the GPX and TCX files stored in them). Download "
    "them first if you want to keep them; what is in Files stays."
)
COPIES_LOST = (
    "De keuze voor kopieën in het cluster per bibliotheek gaat weg. Staat er inhoud in "
    "blobs-r1/, blobs-r2/ of blobs-r3/ (PLATFORM_BLOB_SPLIT), zet dan eerst elke bibliotheek op "
    "Standaard en laat een ronde lopen: een oudere versie kijkt daar niet."
)
COPIES_LOST_EN = (
    "The choice of copies in the cluster per library goes away. If there is content in "
    "blobs-r1/, blobs-r2/ or blobs-r3/ (PLATFORM_BLOB_SPLIT), first set every library to "
    "Standard and let one round run: an older version does not look there."
)


# Wat een downgrade die 0018 weghaalt, kwijtmaakt
RESET_LOST = (
    "Het logboek van de account-resets en de openstaande reset-codes gaan weg. Een tijdelijk "
    "wachtwoord dat nog niet gewijzigd is, blijft werken als gewoon wachtwoord: reset dat "
    "account daarna opnieuw."
)
RESET_LOST_EN = (
    "The log of account resets and the open reset codes go away. A temporary password that "
    "has not been changed yet keeps working as a normal password: reset that "
    "account again afterwards."
)


# Wat een downgrade die 0016 weghaalt, kwijtmaakt (fase 11)
ARR_LOST = (
    "De gevolgde films en series, de verzoeken en de geschiedenis van de downloads en "
    "ondertitels gaan weg. Je bibliotheken en bestanden blijven."
)
ARR_LOST_EN = (
    "The followed films and series, the requests and the history of downloads and "
    "subtitles go away. Your libraries and files stay."
)


# Wat een downgrade die 0013 weghaalt op PostgreSQL kwijtmaakt (review PG13-2): place_id past
# daarna niet meer (48 bits in int32) en wordt NULL; met 0.8.2 komt hij terug (0013 zet de job
# geo.places dan opnieuw klaar)
PG_LOST = (
    "De plaatsen van foto's gaan weg. Het land en de plek op de kaart blijven. Met een nieuwe "
    "update naar 0.8.2 zoekt de app de plaatsen weer op."
)
PG_LOST_EN = (
    "The places of photos go away. The country and the spot on the map stay. With a new "
    "update to 0.8.2 the app looks up the places again."
)


# Wat een downgrade die 0014 weghaalt op PostgreSQL kwijtmaakt: de index zelf; de bron blijft
PG_SEARCH_LOST = (
    "De zoekindex gaat weg: zoeken vindt daarna alleen nog namen. Met een nieuwe update naar "
    "0.8.2 bouwt de app hem opnieuw op."
)
PG_SEARCH_LOST_EN = (
    "The search index goes away: search then only finds names. With a new update to "
    "0.8.2 the app builds it again."
)


def lost_lines(removed: list[str], postgres: bool = False) -> list[str]:
    """Wat een downgrade die deze revisies weghaalt kwijtmaakt, de nieuwste eerst. postgres:
    de database is PostgreSQL (0013 en 0014 doen alleen daar iets)."""
    lines = []
    if COMMENTS_REVISION in removed:
        lines.append(_t(COMMENTS_LOST, COMMENTS_LOST_EN))
    if PASSKEY_REVISION in removed:
        lines.append(_t(PASSKEY_LOST, PASSKEY_LOST_EN))
    if DAV_REVISION in removed:
        lines.append(_t(DAV_LOST, DAV_LOST_EN))
    if TORRENTS_REVISION in removed:
        lines.append(_t(TORRENTS_LOST, TORRENTS_LOST_EN))
    if IPTV_REVISION in removed:
        lines.append(_t(IPTV_LOST, IPTV_LOST_EN))
    if SPORT_REVISION in removed:
        lines.append(_t(SPORT_LOST, SPORT_LOST_EN))
    if COPIES_REVISION in removed:
        lines.append(_t(COPIES_LOST, COPIES_LOST_EN))
    if RESET_REVISION in removed:
        lines.append(_t(RESET_LOST, RESET_LOST_EN))
    if ARR_REVISION in removed:
        lines.append(_t(ARR_LOST, ARR_LOST_EN))
    if postgres and PG_SEARCH_REVISION in removed:
        lines.append(_t(PG_SEARCH_LOST, PG_SEARCH_LOST_EN))
    if postgres and PG_REVISION in removed:
        lines.append(_t(PG_LOST, PG_LOST_EN))
    if BEELD_REVISION in removed:
        lines.append(_t(BEELD_LOST, BEELD_LOST_EN))
    if FACES_REVISION in removed:
        lines.append(_t(FACES_LOST, FACES_LOST_EN))
    if SEARCH_REVISION in removed:
        lines.append(_t(SEARCH_LOST, SEARCH_LOST_EN))
    return lines


def _confirm(current: str | None, revision: str, *, lost: list[str]) -> bool:
    print(
        _t(
            f"De database gaat van revisie {current} terug naar {revision}. Wat alleen in de "
            "nieuwere kolommen en tabellen staat, is daarna weg. Is de app gestopt?",
            f"The database goes back from revision {current} to {revision}. What is only in the "
            "newer columns and tables is gone afterwards. Has the app been stopped?",
        )
    )
    for line in lost:
        print(line)
    try:
        answer = input(_t('Typ "ja" om door te gaan: ', 'Type "yes" to go on: '))
    except EOFError:
        return False
    return answer.strip().lower() in ("ja", "yes")


def _ask_rule_items(count: int) -> bool:
    """De vraag van §3.1: standaard ja, dus leeg of "ja" is ja."""
    print(
        _t(
            f"{count} item(s) in een album komen van een regel en worden niet gedeeld. Na de "
            "downgrade deelt een album elk item, zoals in 0.7.1: die items zijn dan ineens wél "
            "gedeeld met iedereen die het album heeft.",
            f"{count} item(s) in an album come from a rule and are not shared. After the "
            "downgrade an album shares every item, as in 0.7.1: those items are then suddenly "
            "shared with everyone who has the album.",
        )
    )
    try:
        answer = input(
            _t(
                "Die items eerst uit het album halen? [ja] ",
                "Take those items out of the album first? [yes] ",
            )
        )
    except EOFError:
        return True
    return answer.strip() == "" or yes(answer)


def _rule_items_answer(settings: Settings, yes: bool, search: bool) -> tuple[int, bool]:
    """Hoeveel regel-items niet gedeeld worden, en of ze eerst uit hun album gaan (§3.1). Alleen
    als de downgrade 0010 weghaalt: daarvóór bestaan source en shared niet. Dit vraagt alleen;
    er verandert pas iets na het laatste "ja", in de transactie van de downgrade."""
    if not search:
        return 0, False

    async def count() -> int:
        try:
            return await unshared_rule_items(settings)
        finally:
            await get_engine(settings).dispose()

    found = asyncio.run(count())
    if not found:
        return 0, False
    return found, yes or _ask_rule_items(found)


def _downgrade(settings: Settings, revision: str, yes: bool) -> int:
    async def current() -> str | None:
        try:
            return await db_revision(settings)
        finally:
            await get_engine(settings).dispose()

    now = asyncio.run(current())
    try:
        check_downgrade(now, revision)
    except UnknownRevision:
        print(
            _t(
                f"Revisie {revision} bestaat niet of ligt niet vóór de huidige ({now}).",
                f"Revision {revision} does not exist or is not before the current one ({now}).",
            ),
            file=sys.stderr,
        )
        return 1
    assert now is not None  # check_downgrade laat None niet door
    removed_revs = removed_revisions(now, revision)
    search = SEARCH_REVISION in removed_revs
    found, drop = _rule_items_answer(settings, yes, search)
    postgres = make_url(settings.db_url).get_backend_name() == "postgresql"
    lost = lost_lines(removed_revs, postgres=postgres)
    if not yes and not _confirm(now, revision, lost=lost):
        print(
            _t(
                "Niets gedaan.",
                "Nothing done.",
            ),
            file=sys.stderr,
        )
        return 1

    async def run() -> tuple[int, bool]:
        try:
            return await db_downgrade(settings, revision, drop_rule_items=drop)
        finally:
            await get_engine(settings).dispose()

    removed, emptied = asyncio.run(run())
    if drop:
        print(
            _t(
                f"{removed} item(s) zijn uit hun album gehaald.",
                f"{removed} item(s) have been taken out of their album.",
            )
        )
    elif found:
        print(
            _t(
                "Die items blijven in hun album staan.",
                "Those items stay in their album.",
            )
        )
    print(
        _t(
            f"De database staat nu op revisie {revision}.",
            f"The database is now at revision {revision}.",
        )
    )
    if not emptied:
        print(WAL_BUSY, file=sys.stderr)
        return WAL_EXIT
    return 0


# Na db-downgrade: de downgrade is gedaan, maar een lezer hield het checkpoint tegen (review A0,
# veilig F2). Een eigen exitcode, zodat een script het verschil ziet met "niets gedaan" (1)
WAL_EXIT = 3
WAL_BUSY = _t(
    "De WAL is niet leeg: de app of een ander proces heeft de database nog open. Wat net gewist "
    "is, staat dan nog in platform.db. Stop de app en draai daarna: python -m app.cli "
    "db-checkpoint",
    "The WAL is not empty: the app or another process still has the database open. What was "
    "just erased is then still in platform.db. Stop the app and then run: python -m app.cli "
    "db-checkpoint",
)


def _db_checkpoint(settings: Settings) -> int:
    """db-checkpoint: de WAL leeg, zoals na een migratie (hooguit migrate.CHECKPOINT_BUDGET s).
    Na een db-downgrade die met WAL_EXIT eindigde."""
    try:
        source = sqlite_file(settings)
    except NotSqlite:
        print(
            _t(
                "Dit commando werkt alleen met SQLite.",
                "This command only works with SQLite.",
            ),
            file=sys.stderr,
        )
        return 1
    if not source.exists():
        print(
            _t(
                f"Er is nog geen database ({source}).",
                f"There is no database yet ({source}).",
            ),
            file=sys.stderr,
        )
        return 1
    if not asyncio.run(wal_checkpoint(settings)):
        print(WAL_BUSY, file=sys.stderr)
        return WAL_EXIT
    print(
        _t(
            "De WAL is leeg.",
            "The WAL is empty.",
        )
    )
    return 0


def _checkpoint(settings: Settings, wait: float) -> int:
    async def run() -> int:
        try:
            return await office_checkpoint(settings, wait)
        finally:
            await get_engine(settings).dispose()

    saved = asyncio.run(run())
    print(
        _t(
            f"Tussentijds opgeslagen: {saved} document(en).",
            f"Saved in between: {saved} document(s).",
        )
    )
    return 0


def _recheck(settings: Settings) -> int:
    async def run() -> bool:
        try:
            return await previews.enqueue_recheck(settings)
        finally:
            await get_engine(settings).dispose()

    if asyncio.run(run()):
        print(
            _t(
                "Alles nalopen staat klaar; de app begint er binnen enkele seconden aan.",
                "Check everything is queued; the app starts on it within a few seconds.",
            )
        )
    else:
        print(
            _t(
                "Alles nalopen liep al (of stond al klaar).",
                "Check everything was already running (or queued).",
            )
        )
    return 0


# Op PostgreSQL (het cluster) maakt pg_dump de reservekopie, niet dit commando (0.8.2, P1)
PG_BACKUP = _t(
    "Een reservekopie van PostgreSQL maakt dit commando niet: "
    "gebruik pg_dump (cluster: platform-ctl.sh db-backup).",
    "This command does not make a PostgreSQL backup: "
    "use pg_dump (cluster: platform-ctl.sh db-backup).",
)


async def tell_backup(settings: Settings, state: str, where: str = "", reason: str = "") -> None:
    """Een melding "backup" (done of failed) voor alle beheerders (meldingencentrum, UX 1-12)."""
    from app import notify, plugins

    async with AsyncSession(get_engine(settings)) as session:
        admins = list(await session.scalars(select(User.id).where(User.role == "admin")))
        params = {"state": state, "where": where[:200]}
        if reason:
            params["reason"] = reason[:200]
        link = None if state == "done" else "/beheer/opslag"
        await plugins.read(session)  # de stand van de plugins (ntfy-media, mail) in dit proces
        if state == "failed":
            await notify.add(session, admins, "backup", params, link)
        else:
            # Testronde 13/12: een geslaagde reservekopie is stil (het belletje en het dashboard
            # toonden "Reservekopie van de database gelukt ×29"). Alleen de plugins horen het,
            # zodat ntfy-media "weer gelukt" stuurt na een mislukte; oude meldingen gaan weg.
            await notify.forget_kind(session, "backup", lambda p: p.get("state") != "failed")
            notify.after_only(session, admins, "backup", params, link)
    await notify.drain()


def _tell_backup(settings: Settings, state: str, where: str = "", reason: str = "") -> None:
    """tell_backup vanuit een commando; een fout breekt het commando niet."""

    async def run() -> None:
        try:
            await tell_backup(settings, state, where, reason)
        finally:
            await get_engine(settings).dispose()

    try:
        asyncio.run(run())
    except Exception as exc:  # noqa: BLE001 - de kopie zelf is wat telt
        logging.getLogger("platform.cli").warning("backup-melding mislukt: %s", exc)


def _backup_notice(settings: Settings, state: str, where: str, reason: str) -> int:
    _tell_backup(settings, "failed" if state == "mislukt" else "done", where, reason)
    print(
        _t(
            "De melding staat in het belletje van de beheerders.",
            "The notification is in the admins' bell.",
        )
    )
    return 0


def _backup(settings: Settings) -> int:
    code = _backup_inner(settings)
    if code == 1:
        _tell_backup(settings, "failed", reason="db-backup")
    return code


def _backup_inner(settings: Settings) -> int:
    try:
        target = db_backup(settings)
    except NotSqlite:
        if make_url(settings.db_url).get_backend_name() == "postgresql":
            print(PG_BACKUP, file=sys.stderr)
            return 2
        print(
            _t(
                "Een reservekopie maakt dit commando alleen van SQLite.",
                "This command only makes a backup of SQLite.",
            ),
            file=sys.stderr,
        )
        return 1
    except NoDatabase as exc:
        print(
            _t(
                f"Er is nog geen database ({exc.args[0]}).",
                f"There is no database yet ({exc.args[0]}).",
            ),
            file=sys.stderr,
        )
        return 1
    except NoRevision:
        print(
            _t(
                "De database staat op geen enkele revisie; start eerst de app.",
                "The database is at no revision at all; start the app first.",
            ),
            file=sys.stderr,
        )
        return 1
    except (OSError, sqlite3.Error) as exc:
        print(
            _t(
                f"De reservekopie lukte niet: {exc}",
                f"The backup failed: {exc}",
            ),
            file=sys.stderr,
        )
        return 1
    mb = target.stat().st_size / 1_000_000
    print(
        _t(
            f"De reservekopie staat in {target} ({mb:.1f} MB).",
            f"The backup is in {target} ({mb:.1f} MB).",
        )
    )
    _tell_backup(settings, "done", target.name)
    return 0


# De commando's van zoeken en foto's die hun pakket nog moet bouwen (fase 6, §3.5); geo-load
# is gebouwd (Z3, app/geo/load.py)
SEARCH_STUBS: dict[str, tuple[str, str]] = {}
# De commando's van gezichten (X2) en zoeken op beeld (X3), als stub van A0 (§3.5); wie er een
# bouwt, haalde hem hier weg. analyse-status is gebouwd (A0), analyse-bench en analyse-kwaliteit
# (X2b, FACES_COMMANDS), beeld-status, beeld-bench en beeld-kwaliteit (X3b, app/beeld/cli.py):
# er is geen stub meer
ANALYSE_STUBS: dict[str, tuple[str, str]] = {}


def _db_copy(settings: Settings, target: str, empty_first: bool) -> int:
    from app.dbcopy import CopyError, db_copy

    try:
        asyncio.run(db_copy(settings, target, empty_first=empty_first))
    except (CopyError, NotSqlite) as exc:
        print(
            _t(
                f"Overzetten mislukt: {exc}",
                f"Copying failed: {exc}",
            ),
            file=sys.stderr,
        )
        return 1
    return 0


def _stub(name: str) -> int:
    package, what = {**SEARCH_STUBS, **ANALYSE_STUBS}[name]
    print(
        _t(
            f"{name} ({what}) is nog niet gebouwd ({package}).",
            f"{name} ({what}) has not been built yet ({package}).",
        ),
        file=sys.stderr,
    )
    return 1


FACES_COMMANDS = ("analyse-bench", "analyse-kwaliteit")
# De commando's die Settings.analyse_on lezen (de beeld-commando's: beeld_cli.COMMANDS)
ANALYSE_COMMANDS = ("analyse-status", *FACES_COMMANDS)


def _faces_measure(settings: Settings, args: argparse.Namespace) -> int:
    """analyse-bench en analyse-kwaliteit (app/people/faces/meten.py, X2b)."""
    from app.people.faces import meten

    return meten.run(settings, args.command, getattr(args, "fotos", meten.FOTOS))


def _analyse_status(settings: Settings, wait: float) -> int:
    """analyse-status: de stand van Keuze 59 (app/analyse/status.py, X2a). Met wait hooguit
    zoveel seconden opnieuw kijken (elke seconde) tot de stand ok is."""
    from app.analyse import status

    async def run() -> tuple[list[str], int]:
        try:
            return await status.collect(settings, wait)
        finally:
            await get_engine(settings).dispose()

    lines, code = asyncio.run(run())
    print("\n".join(lines))
    return code


def _media_failed(exc: HTTPException) -> int:
    detail = exc.detail if isinstance(exc.detail, dict) else {"message": str(exc.detail)}
    code = detail.get("code")
    message = detail.get("message")
    if english() and code:
        # De Engelse tekst op code (errors_en.json), zoals de web-app hem toont
        params = detail.get("params") if isinstance(detail.get("params"), dict) else {}
        message = errors.fill(errors.english_texts().get(str(code), ""), params) or message
    print(f"{message}" + (f" ({code})" if code else ""), file=sys.stderr)
    return 1


def _media_run(settings: Settings, run: Callable[[], Awaitable[Any]]) -> Any:
    """Een functie van media; daarna de database dicht (zoals de andere commando's)."""

    async def wrapped() -> Any:
        try:
            return await run()
        finally:
            await get_engine(settings).dispose()

    return asyncio.run(wrapped())


def _media(settings: Settings, args: argparse.Namespace) -> int:
    from app.media import importer, loadtest, names, providers, status

    try:
        if args.command == "media-parse":
            for path in args.paths:
                print(json.dumps({"pad": path, **names.parse(path)}, ensure_ascii=False))
            return 0
        if args.command == "media-import":
            job = _media_run(
                settings,
                lambda: importer.start_cli(
                    settings, args.source, args.naar, args.eigenaar, move=args.verplaats
                ),
            )
            print(
                _t(
                    f"De import staat klaar (taak {job}). Volg hem op /beheer → Media.",
                    f"The import is queued (job {job}). Follow it in /beheer → Media.",
                )
            )
            return 0
        if args.command == "media-status":
            found = _media_run(
                settings,
                lambda: status.collect(settings, sessions=args.sessions, wait=args.wait),
            )
            for line in found.get("lines", []):
                print(line)
            # M10 (M0-hotfix): status zegt zelf de exitcode (0 met --wait, ook bij een probleem)
            return int(found.get("exit", 0 if found.get("ok", False) else 1))
        if args.command == "media-provider-check":
            found = _media_run(settings, lambda: providers.check(settings, record=args.opnemen))
            for name, state in found.items():
                print(f"{name}: {state}")
            return 1 if any(s in ("auth", "unavailable") for s in found.values()) else 0
        # media-loadtest
        result = _media_run(
            settings,
            lambda: loadtest.run_cli(
                settings,
                streams=args.sessies,
                seconds=args.duur,
                codec=args.codec,
                external=args.extern,
                sources=args.film,
            ),
        )
        text = json.dumps(result, ensure_ascii=False, indent=2, default=str)
        if args.json:
            Path(args.json).write_text(text + "\n")
            print(
                _t(
                    f"De uitkomst staat in {args.json}.",
                    f"The result is in {args.json}.",
                )
            )
        else:
            print(text)
        return 0 if result.get("passed", True) else 1
    except HTTPException as exc:
        return _media_failed(exc)


MEDIA_COMMANDS = (
    "media-import",
    "media-parse",
    "media-status",
    "media-provider-check",
    "media-loadtest",
)


def _media_parsers(commands) -> None:
    imp = commands.add_parser(
        "media-import",
        help=_t(
            "een map uit /data/import importeren",
            "import a folder from /data/import",
        ),
    )
    imp.add_argument(
        "source",
        metavar="bron",
        help=_t(
            "bijvoorbeeld /data/import/Films",
            "for example /data/import/Films",
        ),
    )
    imp.add_argument(
        "--naar",
        "--to",
        required=True,
        help=_t(
            "de doelmap, bijvoorbeeld /Films",
            "the target folder, for example /Films",
        ),
    )
    imp.add_argument(
        "--eigenaar",
        "--owner",
        required=True,
        help=_t(
            "e-mailadres van de eigenaar",
            "email address of the owner",
        ),
    )
    imp.add_argument(
        "--verplaats",
        "--move",
        action="store_true",
        help=_t(
            "verplaatsen in plaats van kopiëren",
            "move instead of copy",
        ),
    )
    parse = commands.add_parser(
        "media-parse",
        help=_t(
            "laten zien wat de parser in een naam ziet",
            "show what the parser sees in a name",
        ),
    )
    parse.add_argument("paths", metavar="pad", nargs="+")
    stat = commands.add_parser(
        "media-status",
        help=_t(
            "de staat van media",
            "the state of media",
        ),
    )
    stat.add_argument(
        "--wait",
        type=float,
        default=0.0,
        help=_t(
            "hooguit zoveel seconden op de worker wachten",
            "wait at most this many seconds for the worker",
        ),
    )
    stat.add_argument(
        "--sessions",
        action="store_true",
        help=_t(
            "ook wie er nu kijkt",
            "also who is watching now",
        ),
    )
    check = commands.add_parser(
        "media-provider-check",
        help=_t(
            "de providers van metadata nakijken (TMDB, MusicBrainz)",
            "check the metadata providers (TMDB, MusicBrainz)",
        ),
    )
    check.add_argument(
        "--opnemen",
        "--record",
        action="store_true",
        help=_t(
            "de vorm van de antwoorden bewaren (§4.4)",
            "keep the shape of the answers (§4.4)",
        ),
    )
    load = commands.add_parser(
        "media-loadtest",
        help=_t(
            "de belastingtest van media (§4.6)",
            "the media load test (§4.6)",
        ),
    )
    load.add_argument("--sessies", "--sessions", type=int, default=3)
    load.add_argument(
        "--duur",
        "--duration",
        type=int,
        default=300,
        help=_t(
            "seconden",
            "seconds",
        ),
    )
    load.add_argument("--codec", choices=("h264", "vp9"), default="h264")
    load.add_argument(
        "--json",
        metavar="pad",
        help=_t(
            "de uitkomst naar dit bestand",
            "the result to this file",
        ),
    )
    load.add_argument(
        "--extern",
        metavar="adres",
        help=_t(
            "spelers buiten de app, tegen dit adres",
            "players outside the app, against this address",
        ),
    )
    load.add_argument(
        "--film",
        metavar="id",
        action="append",
        type=uuid.UUID,
        help=_t(
            "een eigen film in plaats van de bronnen van de test (het id uit /kijken/<id>); "
            "hooguit één per sessie, niet met --extern",
            "a film of your own instead of the test's sources (the id from /kijken/<id>); "
            "at most one per session, not with --extern",
        ),
    )


def _agenda_import(settings: Settings, email: str, url: str, name: str | None) -> int:
    from app import agenda_takeover

    async def run() -> tuple[str, agenda_takeover.Result]:
        try:
            return await agenda_takeover.takeover_cli(settings, email, url, name)
        finally:
            await get_engine(settings).dispose()

    try:
        calendar, result = asyncio.run(run())
    except agenda_takeover.TakeoverError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(
        _t(
            f'Agenda "{calendar}" van {email}: {result.added} toegevoegd, '
            f"{result.updated} bijgewerkt, {len(result.failed)} mislukt.",
            f'Calendar "{calendar}" of {email}: {result.added} added, '
            f"{result.updated} updated, {len(result.failed)} failed.",
        )
    )
    for uid in result.failed[:20]:
        print(
            _t(
                f"  mislukt: {uid}",
                f"  failed: {uid}",
            ),
            file=sys.stderr,
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    # Geen __doc__: dat is None onder python -OO
    parser = argparse.ArgumentParser(
        prog="python -m app.cli",
        description=_t(
            "Beheer vanaf de commandoregel",
            "Administration from the command line",
        ),
    )
    commands = parser.add_subparsers(dest="command", required=True)
    reset = commands.add_parser(
        "reset-2fa",
        help=_t(
            "2FA uitzetten voor een account waarvan de telefoon kwijt is",
            "turn off 2FA for an account whose phone is lost",
        ),
    )
    reset.add_argument(
        "email",
        help=_t(
            "e-mailadres van het account",
            "email address of the account",
        ),
    )
    account = commands.add_parser(
        "reset-account",
        help=_t(
            "2FA uitzetten en een tijdelijk wachtwoord geven (voor wie niet meer binnenkan)",
            "turn off 2FA and give a temporary password (for someone who cannot get in any more)",
        ),
    )
    account.add_argument(
        "code",
        help=_t(
            "de code van de inlogpagina (RESET-XXXX-XXXX-XXXX-XXXX), of een e-mailadres",
            "the code from the sign-in page (RESET-XXXX-XXXX-XXXX-XXXX), or an email address",
        ),
    )
    account.add_argument(
        "--minuten",
        "--minutes",
        type=int,
        default=RESET_MINUTES,
        help=_t(
            f"zo lang werkt het tijdelijke wachtwoord (standaard {RESET_MINUTES})",
            f"how long the temporary password works (default {RESET_MINUTES})",
        ),
    )
    commands.add_parser(
        "reset-log",
        help=_t(
            "de laatste 50 account-resets tonen",
            "show the last 50 account resets",
        ),
    )
    commands.add_parser(
        "setup-code",
        help=_t(
            "de eenmalige code om de eerste beheerder aan te maken",
            "the one-time code to create the first admin",
        ),
    )
    promote = commands.add_parser(
        "make-admin",
        help=_t(
            "een account beheerder maken (en een blokkade opheffen)",
            "make an account admin (and lift a block)",
        ),
    )
    promote.add_argument(
        "email",
        help=_t(
            "e-mailadres van het account",
            "email address of the account",
        ),
    )
    down = commands.add_parser(
        "db-downgrade",
        help=_t(
            "het schema van de database terugzetten naar een eerdere revisie",
            "set the database schema back to an earlier revision",
        ),
    )
    down.add_argument(
        "revision",
        metavar="revisie",
        help=_t(
            "bijvoorbeeld 0006",
            "for example 0006",
        ),
    )
    down.add_argument(
        "--ja",
        "--yes",
        action="store_true",
        help=_t(
            "niet om bevestiging vragen",
            "do not ask for confirmation",
        ),
    )
    checkpoint = commands.add_parser(
        "office-checkpoint",
        help=_t(
            "alle open documenten in office tussentijds opslaan",
            "save all open documents in office in between",
        ),
    )
    checkpoint.add_argument(
        "--wait",
        type=float,
        default=30.0,
        help=_t(
            "hooguit zoveel seconden wachten (standaard 30)",
            "wait at most this many seconds (default 30)",
        ),
    )
    commands.add_parser(
        "previews-recheck",
        help=_t(
            "alles nalopen: previews die ontbreken of mislukten opnieuw",
            "check everything: missing or failed previews again",
        ),
    )
    commands.add_parser(
        "db-backup",
        help=_t(
            "een reservekopie van de database maken, terwijl de app draait",
            "make a backup of the database while the app runs",
        ),
    )
    melding = commands.add_parser(
        "backup-melding",
        help=_t(
            "een melding over een reservekopie in het belletje van de beheerders",
            "a notification about a backup in the admins' bell",
        ),
    )
    melding.add_argument("state", choices=["gelukt", "mislukt"])
    melding.add_argument(
        "--waar",
        "--where",
        default="",
        help=_t(
            "waar de kopie staat (een naam, geen geheim)",
            "where the copy is (a name, not a secret)",
        ),
    )
    melding.add_argument(
        "--reden",
        "--reason",
        default="",
        help=_t(
            "waarom het mislukte",
            "why it failed",
        ),
    )
    copy = commands.add_parser(
        "db-copy",
        help=_t(
            "de database (SQLite) overzetten naar PostgreSQL, voor het cluster",
            "copy the database (SQLite) to PostgreSQL, for the cluster",
        ),
    )
    copy.add_argument(
        "doel",
        help=_t(
            "postgresql+asyncpg://gebruiker:wachtwoord@host:poort/database",
            "postgresql+asyncpg://user:password@host:port/database",
        ),
    )
    copy.add_argument(
        "--leegmaken",
        "--empty-first",
        action="store_true",
        help=_t(
            "de tabellen van het platform op het doel eerst weghalen",
            "first remove the platform's tables on the target",
        ),
    )
    commands.add_parser(
        "db-checkpoint",
        help=_t(
            "de WAL leegmaken (na een db-downgrade die dat niet kon)",
            "empty the WAL (after a db-downgrade that could not)",
        ),
    )
    analyse = commands.add_parser(
        "analyse-status",
        help=_t(
            "de stand van de container analyse",
            "the state of the analysis container",
        ),
    )
    analyse.add_argument(
        "--wait",
        type=float,
        default=0.0,
        help=_t(
            "hooguit zoveel seconden wachten tot hij ok is",
            "wait at most this many seconds until it is ok",
        ),
    )
    faces_bench = commands.add_parser(
        "analyse-bench",
        help=_t(
            "gezichten vinden meten op deze CPU, met de uitkomst op /beheer",
            "measure face detection on this CPU, with the result in /beheer",
        ),
    )
    faces_bench.add_argument(
        "--fotos",
        "--photos",
        type=int,
        default=200,
        help=_t(
            "zoveel gemaakte foto's (standaard 200)",
            "this many generated photos (default 200)",
        ),
    )
    commands.add_parser(
        "analyse-kwaliteit",
        help=_t(
            "de kwaliteit van de voorstellen meten tegen de eigen ja en nee",
            "measure the quality of the suggestions against your own yes and no",
        ),
    )
    keys = commands.add_parser(
        keycheck.COMMAND,
        help=_t(
            "de sleutels van gezichten nalopen (exitcode 1 als er een mist)",
            "check the face keys (exit code 1 if one is missing)",
        ),
    )
    keys.add_argument(
        "--opruimen",
        action="store_true",
        help=_t(
            "sleutels weghalen van wie geen gezichten meer heeft en ze niet aan heeft",
            "remove keys of people who no longer have faces and do not have them on",
        ),
    )
    commands.add_parser(
        keycheck.WIPE_COMMAND,
        help=_t(
            "de tabellen die een kopie van de database leeg moet maken",
            "the tables a copy of the database has to empty",
        ),
    )
    search_bench.parsers(commands)
    arr_cli.parsers(commands)
    benchlos.parsers(commands)
    geo_load.parsers(commands)
    beeld_cli.parsers(commands)
    for name, (package, what) in {**SEARCH_STUBS, **ANALYSE_STUBS}.items():
        commands.add_parser(
            name,
            help=_t(
                f"{what} (nog niet gebouwd, {package})",
                f"{what} (not built yet, {package})",
            ),
        )
    _media_parsers(commands)
    takeover = commands.add_parser(
        "agenda-import",
        help=_t(
            "een andere agenda-app overnemen via haar iCal-adres (bv. de losse Agenda-app)",
            "take over another calendar app via its iCal address (e.g. the separate Calendar app)",
        ),
    )
    takeover.add_argument(
        "email",
        help=_t(
            "e-mailadres van wie de agenda krijgt",
            "email address of who gets the calendar",
        ),
    )
    takeover.add_argument(
        "adres",
        help=_t(
            "het iCal-adres, bv. http://192.168.1.40:5269/ics",
            "the iCal address, e.g. http://192.168.1.40:5269/ics",
        ),
    )
    takeover.add_argument(
        "--agenda",
        default=None,
        help=_t(
            "naam van de agenda (standaard de naam uit de bron)",
            "name of the calendar (default the name from the source)",
        ),
    )
    args = parser.parse_args(argv)
    settings = get_settings()
    if args.command in ANALYSE_COMMANDS or args.command in beeld_cli.COMMANDS:
        # Op PostgreSQL de triggers van 0013 (Settings.analyse_on); op SQLite niets
        pgcheck.check_cli(settings)
    if args.command in MEDIA_COMMANDS:
        return _media(settings, args)
    if args.command in arr_cli.COMMANDS:
        return arr_cli.run(settings, args)
    if args.command in search_bench.COMMANDS:
        return search_bench.run(settings, args)
    if args.command == benchlos.COMMAND:
        return benchlos.run(settings, args)
    if args.command in geo_load.COMMANDS:
        return geo_load.run(settings, args)
    if args.command in beeld_cli.COMMANDS:
        return beeld_cli.run(settings, args)
    if args.command in SEARCH_STUBS or args.command in ANALYSE_STUBS:
        return _stub(args.command)
    if args.command == "agenda-import":
        return _agenda_import(settings, args.email, args.adres, args.agenda)
    if args.command == "reset-account":
        return _reset_account(settings, args.code, args.minuten)
    if args.command == "reset-log":
        return _reset_log(settings)
    if args.command == "setup-code":
        return _setup_code(settings)
    if args.command == keycheck.COMMAND:
        return keycheck.run(settings, args.opruimen)
    if args.command == keycheck.WIPE_COMMAND:
        return keycheck.wipe_tables()
    if args.command == "db-backup":
        return _backup(settings)
    if args.command == "backup-melding":
        return _backup_notice(settings, args.state, args.waar, args.reden)
    if args.command == "db-copy":
        return _db_copy(settings, args.doel, args.leegmaken)
    if args.command == "db-downgrade":
        return _downgrade(settings, args.revision, args.ja)
    if args.command == "db-checkpoint":
        return _db_checkpoint(settings)
    if args.command == "office-checkpoint":
        return _checkpoint(settings, args.wait)
    if args.command == "previews-recheck":
        return _recheck(settings)
    if args.command == "analyse-status":
        return _analyse_status(settings, args.wait)
    if args.command in FACES_COMMANDS:
        return _faces_measure(settings, args)
    action = make_admin if args.command == "make-admin" else reset_2fa

    async def run() -> bool:
        try:
            return await action(settings, args.email)
        finally:
            await get_engine(settings).dispose()

    try:
        found = asyncio.run(run())
    except BeingDeleted:
        print(
            _t(
                f"Het account {args.email} wordt al verwijderd en kan geen beheerder meer worden. "
                "Kies een ander account.",
                f"The account {args.email} is already being deleted and cannot become admin "
                "any more. Choose another account.",
            ),
            file=sys.stderr,
        )
        return 1
    if not found:
        print(
            _t(
                f"Er is geen account met e-mailadres {args.email}.",
                f"There is no account with email address {args.email}.",
            ),
            file=sys.stderr,
        )
        return 1
    if args.command == "make-admin":
        print(
            _t(
                f"{args.email} is nu beheerder (en niet geblokkeerd).",
                f"{args.email} is now admin (and not blocked).",
            )
        )
        return 0
    print(
        _t(
            f"2FA staat uit voor {args.email} en alle logins van dit account zijn ingetrokken. "
            "Log in met het wachtwoord en zet 2FA opnieuw aan.",
            f"2FA is off for {args.email} and all logins of this account have been revoked. "
            "Sign in with the password and turn on 2FA again.",
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
