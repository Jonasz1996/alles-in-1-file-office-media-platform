"""De bronnen van Inzichten: per bron welke maten (wat je telt of optelt) en welke indelingen
(waarop je groepeert of filtert). Een vaste lijst in code: een tegel kiest uit wat hier staat,
nooit vrije SQL. Zo blijft elke vraag nagekeken en snel (alleen kolommen met een index of kleine
tabellen) en ziet een gewone gebruiker alleen zijn eigen rijen (`owner`).

Elke expressie is een functie van `Ctx`, omdat tijd en duur per database anders zijn.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from sqlalchemy import Float, and_, case, cast, func, select
from sqlalchemy.sql.elements import ColumnElement

from app.models import (
    Activity,
    ArrGrab,
    InsightSample,
    Job,
    MediaItem,
    MediaLibrary,
    Node,
    PlaybackState,
    SecurityEvent,
    Share,
    SportActivity,
    TorrentDownload,
    User,
    Version,
)

Unit = Literal["count", "bytes", "pct", "hours", "km", "m", "s", "bpm", "load"]
Expr = Callable[["Ctx"], Any]


@dataclass(frozen=True)
class Ctx:
    """Wat een expressie nodig heeft: de database (sqlite of postgresql), de tijdzone voor
    indelen per dag, en (bron Systeem) de resolutie van de meetpunten."""

    dialect: str
    tz: str
    offset_min: int
    res: str = "m"

    @property
    def pg(self) -> bool:
        return self.dialect == "postgresql"


@dataclass(frozen=True)
class Measure:
    key: str
    label: str
    label_en: str
    unit: Unit
    expr: Expr  # een aggregaat
    where: Expr | None = None  # alleen de rijen die bij deze maat horen (bv. één meting)


@dataclass(frozen=True)
class Dim:
    key: str
    label: str
    label_en: str
    expr: Expr  # tekst


@dataclass(frozen=True)
class Source:
    key: str
    label: str
    label_en: str
    table: Any
    time: Expr  # de tijdkolom voor periode en indelen per tijd
    measures: tuple[Measure, ...]
    dims: tuple[Dim, ...]
    owner: Expr | None = None  # gewone gebruiker: alleen rijen met owner = hij
    admin: bool = False  # alleen voor de beheerder
    where: tuple[Expr, ...] = field(default_factory=tuple)
    # Zonder periode zinvol (alle bestanden); anders vraagt de web-app standaard 30 dagen
    all_time: bool = False

    def measure(self, key: str) -> Measure | None:
        return next((m for m in self.measures if m.key == key), None)

    def dim(self, key: str) -> Dim | None:
        return next((d for d in self.dims if d.key == key), None)


# --- Tijd ----------------------------------------------------------------------------------

Bucket = Literal["minute", "hour", "day", "week", "month"]

_SQLITE_FMT = {
    "minute": "%Y-%m-%dT%H:%M",
    "hour": "%Y-%m-%dT%H",
    "day": "%Y-%m-%d",
    "month": "%Y-%m",
}
_PG_FMT = {
    "minute": 'YYYY-MM-DD"T"HH24:MI',
    "hour": 'YYYY-MM-DD"T"HH24',
    "day": "YYYY-MM-DD",
    "week": "YYYY-MM-DD",
    "month": "YYYY-MM",
}


def bucket(ctx: Ctx, col: Any, unit: Bucket) -> ColumnElement:
    """De tijd als tekst per minuut, uur, dag, week (de maandag) of maand, in de tijdzone van
    het platform. SQLite kent geen tijdzones: daar een vaste verschuiving (die van nu)."""
    if ctx.pg:
        local = func.timezone(ctx.tz, col)
        return func.to_char(func.date_trunc(unit, local), _PG_FMT[unit])
    shift = f"{ctx.offset_min:+d} minutes"
    if unit == "week":
        # Naar de maandag op of vóór die dag
        return func.date(col, shift, "-6 days", "weekday 1")
    return func.strftime(_SQLITE_FMT[unit], col, shift)


def seconds_between(ctx: Ctx, end: Any, start: Any) -> ColumnElement:
    if ctx.pg:
        return func.extract("epoch", end - start)
    return (func.julianday(end) - func.julianday(start)) * 86400.0


def _count(_ctx: Ctx) -> Any:
    return func.count()


def _user_name(col: Any) -> Expr:
    """De naam van een gebruiker bij een id-kolom (subquery: geen join als het niet hoeft)."""
    return lambda _ctx: (
        select(User.display_name).where(User.id == col).correlate_except(User).scalar_subquery()
    )


def _col(col: Any) -> Expr:
    return lambda _ctx: func.coalesce(col, "")


# --- Systeem -------------------------------------------------------------------------------

# Wat de meter meet (app/insights/meter.py): sleutel → (label nl, label en, eenheid, hoe samen)
SYSTEM_METRICS: dict[str, tuple[str, str, Unit, str]] = {
    "cpu_pct": ("Processor", "CPU", "pct", "avg"),
    "load1": ("Belasting (1 min)", "Load (1 min)", "load", "avg"),
    "mem_pct": ("Geheugen", "Memory", "pct", "avg"),
    "mem_bytes": ("Geheugen in gebruik", "Memory used", "bytes", "avg"),
    "rss_bytes": ("Geheugen van de app", "App memory", "bytes", "avg"),
    "disk_pct": ("Schijf vol", "Disk used", "pct", "max"),
    "disk_free": ("Schijf vrij", "Disk free", "bytes", "min"),
    "db_bytes": ("Database", "Database", "bytes", "max"),
    "jobs_queued": ("Taken in de wachtrij", "Queued jobs", "count", "avg"),
    "jobs_running": ("Taken bezig", "Running jobs", "count", "avg"),
    "jobs_failed": ("Mislukte taken (laatste uur)", "Failed jobs (last hour)", "count", "max"),
    "streams": ("Streams bezig", "Active streams", "count", "max"),
    "users": ("Accounts", "Accounts", "count", "max"),
    "files": ("Bestanden", "Files", "count", "max"),
    "blob_bytes": ("Opslag (uniek)", "Storage (unique)", "bytes", "max"),
}

_AGG = {"avg": func.avg, "max": func.max, "min": func.min}


def _system_measure(key: str) -> Measure:
    label, label_en, unit, how = SYSTEM_METRICS[key]
    return Measure(
        key,
        label,
        label_en,
        unit,
        expr=lambda _ctx, how=how: _AGG[how](InsightSample.value),
        where=lambda _ctx, key=key: InsightSample.metric == key,
    )


SYSTEEM = Source(
    key="systeem",
    label="Systeem",
    label_en="System",
    table=InsightSample,
    time=lambda _ctx: InsightSample.at,
    measures=tuple(_system_measure(k) for k in SYSTEM_METRICS),
    dims=(Dim("node", "Node", "Node", lambda _ctx: InsightSample.node),),
    admin=True,
    where=(lambda ctx: InsightSample.res == ctx.res,),
)

# --- Bestanden -----------------------------------------------------------------------------

_MB = 1_000_000


def _size_class(col: Any) -> ColumnElement:
    """Een bestand in een klasse naar grootte (sleutels; de web-app vertaalt ze)."""
    return case(
        (col < _MB, "lt1mb"),
        (col < 100 * _MB, "lt100mb"),
        (col < 1000 * _MB, "lt1gb"),
        else_="gte1gb",
    )


BESTANDEN = Source(
    key="bestanden",
    label="Bestanden",
    label_en="Files",
    table=Node,
    time=lambda _ctx: Node.created_at,
    measures=(
        Measure("count", "Aantal", "Count", "count", _count),
        Measure(
            "size", "Grootte", "Size", "bytes", lambda _ctx: func.coalesce(func.sum(Node.size), 0)
        ),
        # 7-12 (Jonas: Inzichten uitbreiden): gemiddelde grootte en hoeveel gebruikers
        Measure(
            "avg_size",
            "Gemiddelde grootte",
            "Average size",
            "bytes",
            lambda _ctx: func.coalesce(func.avg(Node.size), 0),
        ),
        Measure(
            "owners",
            "Gebruikers met bestanden",
            "Users with files",
            "count",
            lambda _ctx: func.count(func.distinct(Node.owner_id)),
        ),
    ),
    dims=(
        Dim("type", "Soort", "Type", lambda _ctx: Node.ftype),
        Dim("user", "Gebruiker", "User", _user_name(Node.owner_id)),
        Dim("size_class", "Grootteklasse", "Size class", lambda _ctx: _size_class(Node.size)),
    ),
    owner=lambda _ctx: Node.owner_id,
    where=(lambda _ctx: Node.kind == "file", lambda _ctx: Node.deleted_at.is_(None)),
    all_time=True,
)

# --- Kijken --------------------------------------------------------------------------------


def _media(col: Any) -> Expr:
    return lambda _ctx: func.coalesce(
        select(col)
        .where(MediaItem.node_id == PlaybackState.node_id)
        .correlate_except(MediaItem)
        .scalar_subquery(),
        "?",
    )


_WATCHED_MS = case(
    (PlaybackState.watched, PlaybackState.duration_ms), else_=PlaybackState.position_ms
)

KIJKEN = Source(
    key="kijken",
    label="Kijken en luisteren",
    label_en="Watching and listening",
    table=PlaybackState,
    time=lambda _ctx: PlaybackState.updated_at,
    measures=(
        Measure(
            "hours",
            "Kijkuren",
            "Hours watched",
            "hours",
            lambda _ctx: func.coalesce(func.sum(cast(_WATCHED_MS, Float)), 0) / 3_600_000.0,
        ),
        Measure("titles", "Titels", "Titles", "count", _count),
        Measure(
            "plays",
            "Afspeelbeurten",
            "Plays",
            "count",
            lambda _ctx: func.coalesce(func.sum(PlaybackState.play_count), 0),
        ),
        Measure(
            "finished",
            "Helemaal gezien",
            "Finished",
            "count",
            lambda _ctx: func.coalesce(func.sum(case((PlaybackState.watched, 1), else_=0)), 0),
        ),
        Measure(
            "viewers",
            "Kijkers",
            "Viewers",
            "count",
            lambda _ctx: func.count(func.distinct(PlaybackState.user_id)),
        ),
    ),
    dims=(
        Dim("user", "Gebruiker", "User", _user_name(PlaybackState.user_id)),
        Dim("profile", "Profiel", "Profile", lambda _ctx: PlaybackState.profile),
        Dim("kind", "Soort", "Kind", _media(MediaItem.kind)),
        Dim("title", "Titel", "Title", _media(MediaItem.title)),
    ),
    owner=lambda _ctx: PlaybackState.user_id,
)

# --- Downloads -----------------------------------------------------------------------------

DOWNLOADS = Source(
    key="downloads",
    label="Films en series downloaden",
    label_en="Movie and series downloads",
    table=ArrGrab,
    time=lambda _ctx: ArrGrab.created_at,
    measures=(
        Measure("count", "Aantal", "Count", "count", _count),
        Measure(
            "size",
            "Grootte",
            "Size",
            "bytes",
            lambda _ctx: func.coalesce(func.sum(ArrGrab.size), 0),
        ),
    ),
    dims=(
        Dim("state", "Stand", "State", lambda _ctx: ArrGrab.state),
        Dim("quality", "Kwaliteit", "Quality", lambda _ctx: ArrGrab.quality),
        Dim("indexer", "Bron", "Indexer", lambda _ctx: ArrGrab.indexer),
    ),
    admin=True,
)

TORRENTS = Source(
    key="torrents",
    label="Torrents",
    label_en="Torrents",
    table=TorrentDownload,
    time=lambda _ctx: TorrentDownload.created_at,
    measures=(
        Measure("count", "Aantal", "Count", "count", _count),
        Measure(
            "size",
            "Grootte",
            "Size",
            "bytes",
            lambda _ctx: func.coalesce(func.sum(TorrentDownload.size), 0),
        ),
    ),
    dims=(
        Dim("state", "Stand", "State", lambda _ctx: TorrentDownload.state),
        Dim("indexer", "Bron", "Indexer", lambda _ctx: TorrentDownload.indexer),
        Dim("user", "Gebruiker", "User", _user_name(TorrentDownload.started_by)),
    ),
    owner=lambda _ctx: TorrentDownload.started_by,
)

# --- Achtergrondtaken ----------------------------------------------------------------------

TAKEN = Source(
    key="taken",
    label="Achtergrondtaken",
    label_en="Background jobs",
    table=Job,
    time=lambda _ctx: Job.created_at,
    measures=(
        Measure("count", "Aantal", "Count", "count", _count),
        Measure(
            "failed",
            "Mislukt",
            "Failed",
            "count",
            lambda _ctx: func.coalesce(func.sum(case((Job.status == "failed", 1), else_=0)), 0),
        ),
        Measure(
            "duration",
            "Gemiddelde duur",
            "Average duration",
            "s",
            lambda ctx: func.avg(
                case(
                    (
                        and_(Job.finished_at.is_not(None), Job.started_at.is_not(None)),
                        seconds_between(ctx, Job.finished_at, Job.started_at),
                    ),
                    else_=None,
                )
            ),
        ),
    ),
    dims=(
        Dim("type", "Soort", "Type", lambda _ctx: Job.type),
        Dim("status", "Stand", "Status", lambda _ctx: Job.status),
    ),
    admin=True,
)

# --- Beveiliging ---------------------------------------------------------------------------

BEVEILIGING = Source(
    key="beveiliging",
    label="Beveiliging",
    label_en="Security",
    table=SecurityEvent,
    time=lambda _ctx: SecurityEvent.at,
    measures=(Measure("count", "Gebeurtenissen", "Events", "count", _count),),
    dims=(
        Dim("kind", "Soort", "Kind", lambda _ctx: SecurityEvent.kind),
        Dim("email", "E-mail", "Email", _col(SecurityEvent.email)),
        Dim("ip", "IP-adres", "IP address", _col(SecurityEvent.ip)),
    ),
    admin=True,
)

# --- Activiteit ----------------------------------------------------------------------------

ACTIVITEIT = Source(
    key="activiteit",
    label="Activiteit in Bestanden",
    label_en="Activity in Files",
    table=Activity,
    time=lambda _ctx: Activity.at,
    measures=(Measure("count", "Acties", "Actions", "count", _count),),
    dims=(
        Dim("action", "Actie", "Action", lambda _ctx: Activity.action),
        Dim("kind", "Soort", "Kind", lambda _ctx: Activity.kind),
        Dim("user", "Gebruiker", "User", _user_name(Activity.owner_id)),
    ),
    owner=lambda _ctx: Activity.owner_id,
)

# --- Sport ---------------------------------------------------------------------------------

SPORT = Source(
    key="sport",
    label="Sport",
    label_en="Sport",
    table=SportActivity,
    time=lambda _ctx: SportActivity.start_at,
    measures=(
        Measure("count", "Activiteiten", "Activities", "count", _count),
        Measure(
            "distance",
            "Afstand",
            "Distance",
            "km",
            lambda _ctx: func.coalesce(func.sum(SportActivity.distance), 0) / 1000.0,
        ),
        Measure(
            "moving",
            "Tijd in beweging",
            "Moving time",
            "hours",
            lambda _ctx: func.coalesce(func.sum(SportActivity.moving), 0) / 3600.0,
        ),
        Measure(
            "gain",
            "Hoogtemeters",
            "Elevation gain",
            "m",
            lambda _ctx: func.coalesce(func.sum(SportActivity.gain), 0),
        ),
        Measure(
            "avg_hr",
            "Gemiddelde hartslag",
            "Average heart rate",
            "bpm",
            lambda _ctx: func.avg(SportActivity.avg_hr),
        ),
    ),
    dims=(
        Dim("sport", "Sport", "Sport", lambda _ctx: SportActivity.sport),
        Dim("user", "Gebruiker", "User", _user_name(SportActivity.owner_id)),
    ),
    owner=lambda _ctx: SportActivity.owner_id,
)

# --- Prullenbak en versies (7-12, Jonas: Inzichten uitbreiden) -----------------------------

PRULLENBAK = Source(
    key="prullenbak",
    label="Prullenbak",
    label_en="Trash",
    table=Node,
    time=lambda _ctx: Node.deleted_at,
    measures=(
        Measure("count", "Aantal", "Count", "count", _count),
        Measure(
            "size", "Grootte", "Size", "bytes", lambda _ctx: func.coalesce(func.sum(Node.size), 0)
        ),
    ),
    dims=(
        Dim("type", "Soort", "Type", lambda _ctx: Node.ftype),
        Dim("user", "Gebruiker", "User", _user_name(Node.owner_id)),
    ),
    owner=lambda _ctx: Node.owner_id,
    where=(lambda _ctx: Node.kind == "file", lambda _ctx: Node.deleted_at.is_not(None)),
    all_time=True,
)


def _version_owner(_ctx: Ctx) -> Any:
    return (
        select(Node.owner_id)
        .where(Node.id == Version.node_id)
        .correlate_except(Node)
        .scalar_subquery()
    )


VERSIES = Source(
    key="versies",
    label="Oude versies",
    label_en="Old versions",
    table=Version,
    time=lambda _ctx: Version.replaced_at,
    measures=(
        Measure("count", "Aantal", "Count", "count", _count),
        Measure(
            "size",
            "Grootte",
            "Size",
            "bytes",
            lambda _ctx: func.coalesce(func.sum(Version.size), 0),
        ),
    ),
    dims=(Dim("user", "Gebruiker", "User", lambda ctx: _user_name(_version_owner(ctx))(ctx)),),
    owner=_version_owner,
    all_time=True,
)

# --- Delen ---------------------------------------------------------------------------------

_SHARE_KIND = case(
    (Share.token.is_not(None), "link"),
    (Share.group_id.is_not(None), "group"),
    else_="person",
)

DELEN = Source(
    key="delen",
    label="Delen",
    label_en="Sharing",
    table=Share,
    time=lambda _ctx: Share.created_at,
    measures=(
        Measure("count", "Gedeeld", "Shares", "count", _count),
        Measure(
            "links",
            "Openbare links",
            "Public links",
            "count",
            lambda _ctx: func.coalesce(func.sum(case((Share.token.is_not(None), 1), else_=0)), 0),
        ),
        Measure(
            "people",
            "Personen",
            "People",
            "count",
            lambda _ctx: func.count(func.distinct(Share.grantee_id)),
        ),
        Measure(
            "items",
            "Gedeelde items",
            "Shared items",
            "count",
            lambda _ctx: func.count(func.distinct(Share.node_id)),
        ),
    ),
    dims=(
        Dim("kind", "Soort", "Kind", lambda _ctx: _SHARE_KIND),
        Dim("permission", "Recht", "Permission", lambda _ctx: Share.permission),
        Dim("user", "Gebruiker", "User", _user_name(Share.owner_id)),
        Dim(
            "protected",
            "Wachtwoord",
            "Password",
            lambda _ctx: case((Share.password_hash.is_not(None), "protected"), else_="open"),
        ),
        Dim(
            "expiry",
            "Vervalt",
            "Expires",
            lambda _ctx: case(
                (Share.expires_at.is_(None), "never"),
                (Share.expires_at < func.now(), "expired"),
                else_="expires",
            ),
        ),
    ),
    owner=lambda _ctx: Share.owner_id,
    all_time=True,
)

# --- Gebruikers (beheerder): opslag, quota en delen per account ----------------------------


def _per_user(stmt: Any) -> Expr:
    """Een getal per account (gecorreleerde subquery op User.id), opgeteld over de accounts."""
    return lambda _ctx: func.coalesce(func.sum(func.coalesce(stmt.scalar_subquery(), 0)), 0)


_LIVE_FILE = and_(Node.owner_id == User.id, Node.kind == "file", Node.deleted_at.is_(None))

GEBRUIKERS = Source(
    key="gebruikers",
    label="Gebruikers",
    label_en="Users",
    table=User,
    time=lambda _ctx: User.created_at,
    measures=(
        Measure("count", "Accounts", "Accounts", "count", _count),
        Measure(
            "used",
            "Opslag in gebruik",
            "Storage used",
            "bytes",
            _per_user(select(func.sum(Node.size)).where(_LIVE_FILE).correlate_except(Node)),
        ),
        Measure(
            "files",
            "Bestanden",
            "Files",
            "count",
            _per_user(
                select(func.count()).select_from(Node).where(_LIVE_FILE).correlate_except(Node)
            ),
        ),
        Measure(
            "quota",
            "Quotum",
            "Quota",
            "bytes",
            lambda _ctx: func.coalesce(func.sum(User.quota_bytes), 0),
        ),
        Measure(
            "shares",
            "Gedeeld",
            "Shares",
            "count",
            _per_user(
                select(func.count())
                .select_from(Share)
                .where(Share.owner_id == User.id)
                .correlate_except(Share)
            ),
        ),
        Measure(
            "libraries",
            "Mediabibliotheken",
            "Media libraries",
            "count",
            _per_user(
                select(func.count())
                .select_from(MediaLibrary)
                .where(MediaLibrary.owner_id == User.id)
                .correlate_except(MediaLibrary)
            ),
        ),
    ),
    dims=(
        Dim("user", "Gebruiker", "User", lambda _ctx: User.display_name),
        Dim("role", "Rol", "Role", lambda _ctx: User.role),
        Dim(
            "status",
            "Stand",
            "Status",
            lambda _ctx: case((User.disabled_at.is_not(None), "disabled"), else_="active"),
        ),
        Dim(
            "quota_set",
            "Quotum ingesteld",
            "Quota set",
            lambda _ctx: case((User.quota_bytes > 0, "limited"), else_="unlimited"),
        ),
    ),
    owner=lambda _ctx: User.id,
    admin=True,
    all_time=True,
)

# --- Mediabibliotheken ---------------------------------------------------------------------


def _library(col: Any) -> Expr:
    return lambda _ctx: (
        select(col)
        .where(MediaLibrary.id == MediaItem.library_id)
        .correlate_except(MediaLibrary)
        .scalar_subquery()
    )


BIBLIOTHEKEN = Source(
    key="bibliotheken",
    label="Mediabibliotheken",
    label_en="Media libraries",
    table=MediaItem,
    time=lambda _ctx: MediaItem.added_at,
    measures=(Measure("count", "Items", "Items", "count", _count),),
    dims=(
        Dim("library", "Bibliotheek", "Library", _library(MediaLibrary.name)),
        Dim("kind", "Soort", "Kind", lambda _ctx: MediaItem.kind),
        Dim("lib_kind", "Soort bibliotheek", "Library kind", _library(MediaLibrary.kind)),
    ),
    owner=_library(MediaLibrary.owner_id),
    where=(lambda _ctx: MediaItem.present.is_(True),),
    all_time=True,
)

SOURCES: dict[str, Source] = {
    s.key: s
    for s in (
        SYSTEEM,
        BESTANDEN,
        KIJKEN,
        DOWNLOADS,
        TORRENTS,
        TAKEN,
        BEVEILIGING,
        ACTIVITEIT,
        SPORT,
        PRULLENBAK,
        VERSIES,
        DELEN,
        GEBRUIKERS,
        BIBLIOTHEKEN,
    )
}


def visible(admin: bool) -> list[Source]:
    return [s for s in SOURCES.values() if admin or not s.admin]
