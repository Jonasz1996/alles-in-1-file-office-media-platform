"""Eigen gegevens in Inzichten: een CSV- of Excel-bestand (xlsx) uit Bestanden als bron, zoals
in Power BI (Jonas 1-12: "ja, als extra PR na de rest").

Een bron heet `file:<node-id>`. De eerste rij zijn de kolomnamen. Per kolom kijken we wat erin
staat:
- getallen (ook "1.234,5" en "12,5%"): maten "Som van …" en "Gemiddelde van …";
- datums (2026-12-01, 01-12-2026, 1/12/2026, met of zonder tijd): de eerste is de tijd van de
  bron (indelen per dag, week, maand; de periode telt vanaf nu);
- de rest is tekst: indelingen (en filters).
Altijd is er ook de maat "Aantal rijen".

Rekenen gebeurt hier in Python, niet in de database: het bestand wordt één keer gelezen (in een
thread, met grenzen op grootte, rijen en kolommen) en blijft in een kleine cache per inhoud
(sha256), dus een gewijzigd bestand wordt vanzelf opnieuw gelezen. Wie het bestand niet mag
zien (geen eigenaar, geen deling), krijgt 404.
"""

from __future__ import annotations

import csv
import io
import re
import uuid
import zipfile
from collections import OrderedDict, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import anyio.to_thread
from sqlalchemy.ext.asyncio import AsyncSession

from app import access
from app.config import Settings
from app.errors import fail
from app.models import Node, User
from app.storage import BlobStore

PREFIX = "file:"
MAX_BYTES = 25 * 1024 * 1024
MAX_ROWS = 100_000
MAX_COLS = 50
CACHE = 16
TYPE_SHARE = 0.9  # zoveel van de gevulde cellen moet een getal of datum zijn

CSV_TYPES = {"text/csv", "text/plain", "application/csv", "text/tab-separated-values"}
XLSX_TYPES = {"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}


@dataclass
class Column:
    key: str
    label: str
    kind: str  # "number", "date" of "text"


@dataclass
class Table:
    name: str
    columns: list[Column]
    rows: list[list[Any]]  # getal (float), datum (datetime) of tekst, per kolom; None = leeg
    truncated: bool = False
    time_col: int | None = None
    numbers: list[int] = field(default_factory=list)
    texts: list[int] = field(default_factory=list)


def is_dataset(node: Node) -> bool:
    name = node.name.lower()
    return node.kind == "file" and (
        name.endswith((".csv", ".tsv", ".xlsx")) or (node.mime or "") in CSV_TYPES | XLSX_TYPES
    )


# --- Waarden herkennen ---------------------------------------------------------------------

_NUM_NL = re.compile(r"^[-+]?\d{1,3}(\.\d{3})+(,\d+)?$|^[-+]?\d+,\d+$")
_NUM_EN = re.compile(r"^[-+]?\d{1,3}(,\d{3})+(\.\d+)?$")
_DATE_FORMATS = (
    "%Y-%m-%d",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%dT%H:%M",
    "%d-%m-%Y",
    "%d/%m/%Y",
    "%d-%m-%Y %H:%M",
    "%d/%m/%Y %H:%M",
    "%d.%m.%Y",
)


def number(text: str) -> float | None:
    t = text.strip().replace(" ", "").replace(" ", "").replace("€", "").replace("$", "")
    if not t:
        return None
    pct = t.endswith("%")
    if pct:
        t = t[:-1]
    if _NUM_NL.match(t):
        t = t.replace(".", "").replace(",", ".")
    elif _NUM_EN.match(t):
        t = t.replace(",", "")
    try:
        v = float(t)
    except ValueError:
        return None
    if v != v or v in (float("inf"), float("-inf")):
        return None
    return v / 100 if pct else v


def moment(text: str) -> datetime | None:
    t = text.strip()
    if not t or len(t) > 25 or not t[0].isdigit():
        return None
    t = t.removesuffix("Z")
    for f in _DATE_FORMATS:
        try:
            return datetime.strptime(t, f)
        except ValueError:
            continue
    try:
        found = datetime.fromisoformat(t)
    except ValueError:
        return None
    return found.replace(tzinfo=None)


def _kind(values: list[str]) -> str:
    filled = [v for v in values if v.strip()]
    if not filled:
        return "text"
    sample = filled[:2000]
    if sum(number(v) is not None for v in sample) >= TYPE_SHARE * len(sample):
        # Een jaartal of id als getal is ook een getal; dat is goed (som en gemiddelde)
        return "number"
    if sum(moment(v) is not None for v in sample) >= TYPE_SHARE * len(sample):
        return "date"
    return "text"


# --- Lezen ---------------------------------------------------------------------------------


def _csv_rows(data: bytes) -> tuple[list[list[str]], bool]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252", errors="replace")
    head = text[:8192]
    try:
        dialect = csv.Sniffer().sniff(head, delimiters=";,\t|")
        delimiter = dialect.delimiter
    except csv.Error:
        delimiter = ";" if head.count(";") > head.count(",") else ","
    rows: list[list[str]] = []
    truncated = False
    for row in csv.reader(io.StringIO(text), delimiter=delimiter):
        if len(rows) > MAX_ROWS:
            truncated = True
            break
        rows.append(row[:MAX_COLS])
    return rows, truncated


def _xlsx_rows(data: bytes) -> tuple[list[list[str]], bool]:
    from app.office import reader

    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        pkg = reader.Package(archive)
        doc = reader.read_xlsx(
            pkg, reader.Budget(chars=200_000_000), max_rows=MAX_ROWS + 1, max_sheets=1
        )
    sheets = doc["sheets"]
    if not sheets:
        return [], False
    return [r[:MAX_COLS] for r in sheets[0]["rows"]], bool(sheets[0]["truncated"])


def parse(name: str, data: bytes) -> Table:
    """Het bestand als tabel. Gooit ValueError als het geen bruikbare tabel is."""
    if name.lower().endswith(".xlsx") or data[:2] == b"PK":
        try:
            raw, truncated = _xlsx_rows(data)
        except Exception as e:  # noqa: BLE001 - kapot of geen xlsx
            raise ValueError(f"onleesbaar werkblad: {e}") from None
    else:
        raw, truncated = _csv_rows(data)
    raw = [r for r in raw if any(c.strip() for c in r)]
    if len(raw) < 2:
        raise ValueError("geen rijen onder de kolomnamen")
    header = raw[0]
    width = min(MAX_COLS, max(len(r) for r in raw))
    body = [r + [""] * (width - len(r)) for r in raw[1 : MAX_ROWS + 1]]
    columns: list[Column] = []
    seen: dict[str, int] = {}
    for i in range(width):
        label = (header[i] if i < len(header) else "").strip()[:100] or f"Kolom {i + 1}"
        seen[label] = seen.get(label, 0) + 1
        if seen[label] > 1:
            label = f"{label} ({seen[label]})"
        columns.append(Column(key=f"c{i}", label=label, kind=_kind([r[i] for r in body])))
    rows: list[list[Any]] = []
    for r in body:
        out: list[Any] = []
        for i, col in enumerate(columns):
            cell = r[i].strip()
            if not cell:
                out.append(None)
            elif col.kind == "number":
                out.append(number(cell))
            elif col.kind == "date":
                out.append(moment(cell))
            else:
                out.append(cell[:200])
        rows.append(out)
    table = Table(
        name=name, columns=columns, rows=rows, truncated=truncated or len(raw) - 1 > MAX_ROWS
    )
    table.numbers = [i for i, c in enumerate(columns) if c.kind == "number"]
    table.texts = [i for i, c in enumerate(columns) if c.kind == "text"]
    table.time_col = next((i for i, c in enumerate(columns) if c.kind == "date"), None)
    return table


_cache: OrderedDict[str, Table] = OrderedDict()


async def node_of(session: AsyncSession, user: User, source: str) -> Node:
    try:
        node_id = uuid.UUID(source.removeprefix(PREFIX))
    except ValueError:
        raise fail(422, "insights_source_unknown", "Onbekende bron", source=source) from None
    node = await session.get(Node, node_id)
    if node is None or node.deleted_at is not None or not is_dataset(node) or not node.blob_id:
        raise fail(404, "insights_file_not_found", "Bestand niet gevonden")
    if node.owner_id != user.id and node.id not in await access.resolve(
        session, user.id, [node.id]
    ):
        raise fail(404, "insights_file_not_found", "Bestand niet gevonden")
    return node


async def load(session: AsyncSession, settings: Settings, user: User, source: str) -> Table:
    node = await node_of(session, user, source)
    key = f"{node.blob_id}|{node.name}"
    hit = _cache.get(key)
    if hit is not None:
        _cache.move_to_end(key)
        return hit
    if node.size > MAX_BYTES:
        raise fail(413, "insights_file_too_big", "Het bestand is te groot (max 25 MB)")
    path = BlobStore(settings.blob_dir).path(node.blob_id or "")

    def read() -> Table:
        with open(path, "rb") as f:
            return parse(node.name, f.read(MAX_BYTES + 1))

    try:
        table = await anyio.to_thread.run_sync(read)
    except (OSError, ValueError) as e:
        raise fail(422, "insights_file_unreadable", "Dit bestand is geen bruikbare tabel",
                   reason=str(e)[:200]) from None  # fmt: skip
    _cache[key] = table
    while len(_cache) > CACHE:
        _cache.popitem(last=False)
    return table


# --- Als bron ------------------------------------------------------------------------------


def measures(table: Table) -> list[dict[str, str]]:
    found = [{"key": "count", "label": "Aantal rijen", "label_en": "Row count", "unit": "count"}]
    for i in table.numbers:
        name = table.columns[i].label
        found.append({"key": f"sum_c{i}", "label": f"Som van {name}", "label_en": f"Sum of {name}",
                      "unit": "count"})  # fmt: skip
        found.append({"key": f"avg_c{i}", "label": f"Gemiddelde van {name}",
                      "label_en": f"Average of {name}", "unit": "count"})  # fmt: skip
    return found


def dims(table: Table) -> list[dict[str, str]]:
    return [
        {
            "key": table.columns[i].key,
            "label": table.columns[i].label,
            "label_en": table.columns[i].label,
        }  # fmt: skip
        for i in table.texts
    ]


def _measure(table: Table, key: str) -> tuple[str, int | None]:
    if key == "count":
        return "count", None
    m = re.fullmatch(r"(sum|avg)_c(\d+)", key)
    if not m or int(m.group(2)) not in table.numbers:
        raise fail(422, "insights_measure_unknown", "Onbekende maat", measure=key)
    return m.group(1), int(m.group(2))


def _dim(table: Table, key: str) -> int:
    m = re.fullmatch(r"c(\d+)", key)
    if not m or int(m.group(1)) not in table.texts:
        raise fail(422, "insights_dim_unknown", "Onbekende indeling", dim=key)
    return int(m.group(1))


def _bucket(at: datetime, unit: str) -> str:
    if unit == "minute":
        return at.strftime("%Y-%m-%dT%H:%M")
    if unit == "hour":
        return at.strftime("%Y-%m-%dT%H")
    if unit == "week":
        return (at.date() - timedelta(days=at.weekday())).isoformat()
    if unit == "month":
        return at.strftime("%Y-%m")
    return at.date().isoformat()


class _Acc:
    __slots__ = ("n", "total", "count")

    def __init__(self) -> None:
        self.n = 0
        self.total = 0.0
        self.count = 0

    def add(self, v: float | None, how: str) -> None:
        self.n += 1
        if how != "count" and v is not None:
            self.total += v
            self.count += 1

    def value(self, how: str) -> float:
        if how == "count":
            return float(self.n)
        if how == "avg":
            return self.total / self.count if self.count else 0.0
        return self.total


def run(table: Table, q: Any, tz_now: datetime, auto_bucket: Any) -> dict[str, Any]:
    """De vraag (query.Query) over de tabel: dezelfde vorm als query.Result."""
    how, col = _measure(table, q.measure)
    group_dim = None if q.group in (None, "time") else _dim(table, q.group)
    split_dim = _dim(table, q.split) if q.split else None
    if q.split and q.group != "time":
        raise fail(422, "insights_split_needs_time", "Een tweede indeling kan alleen per tijd")
    if q.group == "time" and table.time_col is None:
        raise fail(422, "insights_no_time", "Dit bestand heeft geen kolom met datums")
    filters = {_dim(table, k): set(v[:50]) for k, v in q.filters.items() if v}
    tc = table.time_col
    since = tz_now - timedelta(hours=q.hours) if q.hours is not None and tc is not None else None

    def keep(row: list[Any], start: datetime | None, end: datetime) -> bool:
        for i, allowed in filters.items():
            if (row[i] or "") not in allowed:
                return False
        if start is not None and tc is not None:
            at = row[tc]
            if at is None or not (start <= at < end):
                return False
        return True

    rows = [r for r in table.rows if keep(r, since, tz_now if since else datetime.max)]
    total = _Acc()
    for r in rows:
        total.add(None if col is None else r[col], how)
    out: dict[str, Any] = {"unit": "count", "rows": [], "total": round(total.value(how), 4),
                           "previous": None, "bucket": None}  # fmt: skip
    if q.group == "time":
        unit = auto_bucket(q.hours) if q.bucket == "auto" else q.bucket
        if q.hours is None and q.bucket == "auto":
            unit = "month"
        out["bucket"] = unit
        assert tc is not None
        if split_dim is not None:
            per: dict[str, _Acc] = defaultdict(_Acc)
            for r in rows:
                per[r[split_dim] or ""].add(None if col is None else r[col], how)
            top = {k for k, _ in sorted(per.items(), key=lambda kv: -kv[1].value(how))[:6]}
        acc: dict[tuple[str, str | None], _Acc] = defaultdict(_Acc)
        for r in rows:
            if r[tc] is None:
                continue
            series = None
            if split_dim is not None:
                series = r[split_dim] or ""
                if series not in top:
                    continue
            acc[(_bucket(r[tc], unit), series)].add(None if col is None else r[col], how)
        out["rows"] = [
            {"key": k, "series": s, "value": round(a.value(how), 4)}
            for (k, s), a in sorted(acc.items(), key=lambda kv: (kv[0][0], kv[0][1] or ""))
        ][:2000]
    elif group_dim is not None:
        groups: dict[str, _Acc] = defaultdict(_Acc)
        for r in rows:
            groups[r[group_dim] or ""].add(None if col is None else r[col], how)
        ranked = sorted(groups.items(), key=lambda kv: -kv[1].value(how))[: q.limit]
        out["rows"] = [
            {"key": k, "series": None, "value": round(a.value(how), 4)} for k, a in ranked
        ]
    if q.compare and since is not None and q.hours:
        before = [r for r in table.rows if keep(r, since - timedelta(hours=q.hours), since)]
        prev = _Acc()
        for r in before:
            prev.add(None if col is None else r[col], how)
        out["previous"] = round(prev.value(how), 4)
    return out


def now_local(tz: str) -> datetime:
    """Nu, als lokale tijd zonder zone (zoals de datums in een bestand)."""
    from zoneinfo import ZoneInfo

    try:
        return datetime.now(ZoneInfo(tz)).replace(tzinfo=None)
    except Exception:  # noqa: BLE001
        return datetime.now(UTC).replace(tzinfo=None)


def default_tiles(table: Table, source: str) -> list[dict[str, Any]]:
    """Een eerste dashboard voor een bestand: aantal, de eerste som, per eerste tekstkolom, per
    tijd als er datums zijn, en de rijen als tabel."""
    tiles: list[dict[str, Any]] = []
    first_num = table.numbers[0] if table.numbers else None
    first_text = table.texts[0] if table.texts else None
    measure = f"sum_c{first_num}" if first_num is not None else "count"

    def q(**kw: Any) -> dict[str, Any]:
        return {"source": source, "measure": measure, "hours": None, **kw}

    tiles.append({"id": "n", "title": "Aantal rijen", "chart": "kpi", "x": 0, "y": 0, "w": 4,
                  "h": 2, "query": q(measure="count")})  # fmt: skip
    if first_num is not None:
        label = table.columns[first_num].label
        tiles.append({"id": "s", "title": f"Som van {label}", "chart": "kpi", "x": 4, "y": 0,
                      "w": 4, "h": 2, "query": q()})  # fmt: skip
        tiles.append({"id": "a", "title": f"Gemiddelde van {label}", "chart": "kpi", "x": 8,
                      "y": 0, "w": 4, "h": 2, "query": q(measure=f"avg_c{first_num}")})  # fmt: skip
    if table.time_col is not None:
        tiles.append({"id": "t", "title": "Per maand", "chart": "bar", "x": 0, "y": 2, "w": 8,
                      "h": 4, "query": q(group="time", bucket="month",
                                         split=f"c{first_text}" if first_text is not None
                                         else None)})  # fmt: skip
    if first_text is not None:
        label = table.columns[first_text].label
        tiles.append({"id": "d", "title": f"Per {label}", "chart": "donut", "x": 8, "y": 2,
                      "w": 4, "h": 4, "query": q(group=f"c{first_text}")})  # fmt: skip
        tiles.append({"id": "r", "title": f"Top {label}", "chart": "table", "x": 0, "y": 6,
                      "w": 12, "h": 4, "query": q(group=f"c{first_text}", limit=25)})  # fmt: skip
    return tiles
