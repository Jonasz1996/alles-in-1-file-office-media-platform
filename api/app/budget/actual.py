"""Een budget uit Actual Budget overnemen (docs/budget.md, "Overnemen uit Actual").

In Actual: Instellingen → Exporteren ("Export data") geeft een zip met `db.sqlite` (de hele
database van dat budget) en `metadata.json` (o.a. budgetName). Die zip uploaden maakt hier een
nieuw budget met alles erin:

- rekeningen (on/off budget, gesloten), met hun notities
- groepen en categorieën (ook verborgen, inkomsten), samengevoegde categorieën via
  category_mapping
- begunstigden (samengevoegde via payee_mapping) en de categorie die ze leerden
- transacties: bedrag, datum, begunstigde, categorie, notities, afgepunt, afgestemd, gesplitste
  transacties (ouder + delen) en overschrijvingen (beide helften aan elkaar)
- de enveloppen per maand (zero_budgets; zonder: reflect_budgets), rollover van een tekort
  (carryover) en "opzij voor volgende maand" (zero_budget_months.buffered)
- eenvoudige regels (begunstigde/omschrijving/bedrag → categorie/begunstigde/notities) en vaste
  transacties (schedules met een herhaling per dag/week/maand/jaar), voor zover ze zo eenvoudig
  zijn; wat niet past, wordt geteld als overgeslagen

Wat verwijderd was (tombstone) komt niet mee. Bedragen staan in Actual al in centen (integer),
datums als JJJJMMDD (integer). De database wordt alleen gelezen (een kopie in een tijdelijke
map), met sqlite3 uit de standaardbibliotheek.
"""

from __future__ import annotations

import json
import sqlite3
import tempfile
import uuid
import zipfile
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any

import anyio
from sqlalchemy.ext.asyncio import AsyncSession

from app.budget import store
from app.models import (
    BudgetAccount,
    BudgetBook,
    BudgetCategory,
    BudgetGroup,
    BudgetMonth,
    BudgetPayee,
    BudgetRule,
    BudgetSchedule,
    BudgetTx,
    User,
)

MAX_DB = 500 * 1024 * 1024
KIND = {
    "checking": "checking",
    "savings": "savings",
    "credit": "credit",
    "creditcard": "credit",
    "investment": "investment",
    "mortgage": "mortgage",
    "debt": "debt",
    "other": "other",
}


class ActualError(ValueError):
    pass


def _date(n: Any) -> date | None:
    try:
        n = int(n)
        return date(n // 10000, n // 100 % 100, n % 100)
    except (TypeError, ValueError):
        return None


def _rows(con: sqlite3.Connection, table: str) -> list[dict[str, Any]]:
    try:
        cur = con.execute(f'SELECT * FROM "{table}"')  # noqa: S608 - vaste tabelnamen
    except sqlite3.Error:
        return []
    cols = [c[0] for c in cur.description]
    out = []
    for r in cur.fetchall():
        d = dict(zip(cols, r, strict=True))
        if d.get("tombstone"):
            continue
        out.append(d)
    return out


def read(path: Path) -> dict[str, Any]:
    """Alles wat we nodig hebben uit db.sqlite (synchroon, in een thread)."""
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        con.execute("SELECT count(*) FROM transactions")
    except sqlite3.Error:
        con.close()
        raise ActualError("Dit is geen database van Actual Budget") from None
    try:
        data = {
            t: _rows(con, t)
            for t in (
                "accounts",
                "category_groups",
                "categories",
                "category_mapping",
                "payees",
                "payee_mapping",
                "transactions",
                "zero_budgets",
                "reflect_budgets",
                "zero_budget_months",
                "notes",
                "rules",
                "schedules",
                "schedules_next_date",
            )
        }
    finally:
        con.close()
    return data


def _unzip(blob: bytes, folder: Path) -> tuple[Path, dict[str, Any]]:
    import io

    if blob[:16].startswith(b"SQLite format 3"):
        p = folder / "db.sqlite"
        p.write_bytes(blob)
        return p, {}
    try:
        z = zipfile.ZipFile(io.BytesIO(blob))
    except zipfile.BadZipFile:
        raise ActualError("Geef de zip uit Actual (Instellingen → Exporteren)") from None
    names = {Path(n).name: n for n in z.namelist()}
    if "db.sqlite" not in names:
        raise ActualError("Er zit geen db.sqlite in deze zip")
    info = z.getinfo(names["db.sqlite"])
    if info.file_size > MAX_DB:
        raise ActualError("De database is te groot")
    p = folder / "db.sqlite"
    with z.open(info) as src, p.open("wb") as dst:
        while chunk := src.read(1 << 20):
            dst.write(chunk)
    meta: dict[str, Any] = {}
    if "metadata.json" in names:
        try:
            meta = json.loads(z.read(names["metadata.json"]).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            meta = {}
    return p, meta


async def import_zip(
    session: AsyncSession, user: User, blob: bytes, name: str = ""
) -> tuple[BudgetBook, dict[str, int]]:
    with tempfile.TemporaryDirectory(prefix="actual-") as tmp:
        path, meta = await anyio.to_thread.run_sync(_unzip, blob, Path(tmp))
        data = await anyio.to_thread.run_sync(read, path)
    title = name.strip() or str(meta.get("budgetName") or "") or "Budget uit Actual"
    b = await store.create_book(session, user, title, defaults=False)
    b.settings = {"source": "actual", "actual_id": str(meta.get("id") or "")}
    stats = await _fill(session, b, data)
    await session.commit()
    return b, stats


def _sort(x: Any) -> float:
    try:
        return float(x or 0)
    except (TypeError, ValueError):
        return 0.0


async def _fill(session: AsyncSession, b: BudgetBook, data: dict[str, Any]) -> dict[str, int]:
    notes = {str(n["id"]): str(n.get("note") or "") for n in data["notes"]}
    stats = defaultdict(int)

    # Rekeningen
    accounts: dict[str, uuid.UUID] = {}
    on_budget: dict[str, bool] = {}
    for i, a in enumerate(sorted(data["accounts"], key=lambda a: _sort(a.get("sort_order")))):
        row = BudgetAccount(
            book_id=b.id,
            name=str(a.get("name") or "Rekening")[:200],
            kind=KIND.get(str(a.get("type") or "").lower(), "checking"),
            on_budget=not a.get("offbudget"),
            closed=bool(a.get("closed")),
            sort=i,
            notes=notes.get(str(a["id"]), "")[:5000],
            source=f"actual:{a['id']}"[:120],
            created_at=store.now(),
        )
        session.add(row)
        await session.flush()
        accounts[str(a["id"])] = row.id
        on_budget[str(a["id"])] = row.on_budget
        stats["accounts"] += 1

    # Groepen en categorieën
    groups: dict[str, uuid.UUID] = {}
    for i, g in enumerate(
        sorted(data["category_groups"], key=lambda g: _sort(g.get("sort_order")))
    ):
        row = BudgetGroup(
            book_id=b.id,
            name=str(g.get("name") or "Groep")[:200],
            is_income=bool(g.get("is_income")),
            hidden=bool(g.get("hidden")),
            sort=i,
            source=f"actual:{g['id']}"[:120],
        )
        session.add(row)
        await session.flush()
        groups[str(g["id"])] = row.id
    cats: dict[str, uuid.UUID] = {}
    for i, c in enumerate(sorted(data["categories"], key=lambda c: _sort(c.get("sort_order")))):
        gid = groups.get(str(c.get("cat_group")))
        if gid is None:
            continue
        row = BudgetCategory(
            book_id=b.id,
            group_id=gid,
            name=str(c.get("name") or "Categorie")[:200],
            hidden=bool(c.get("hidden")),
            sort=i,
            notes=notes.get(str(c["id"]), "")[:5000],
            source=f"actual:{c['id']}"[:120],
        )
        session.add(row)
        await session.flush()
        cats[str(c["id"])] = row.id
        stats["categories"] += 1
    cat_map = {str(m["id"]): str(m.get("transferId") or "") for m in data["category_mapping"]}

    def cat_of(raw: Any) -> uuid.UUID | None:
        if not raw:
            return None
        k = str(raw)
        return cats.get(cat_map.get(k) or k) or cats.get(k)

    # Begunstigden (zonder de overschrijvingsbegunstigden: die worden overschrijvingen)
    payees: dict[str, uuid.UUID] = {}
    transfer_payees: set[str] = set()
    for p in data["payees"]:
        if p.get("transfer_acct"):
            transfer_payees.add(str(p["id"]))
            continue
        name = store.clean_payee(str(p.get("name") or ""))
        if not name:
            continue
        row = BudgetPayee(
            book_id=b.id, name=name, category_id=cat_of(p.get("category")),
            source=f"actual:{p['id']}"[:120],
        )  # fmt: skip
        session.add(row)
        await session.flush()
        payees[str(p["id"])] = row.id
        stats["payees"] += 1
    payee_map = {str(m["id"]): str(m.get("targetId") or "") for m in data["payee_mapping"]}

    def payee_of(raw: Any) -> uuid.UUID | None:
        if not raw:
            return None
        k = str(raw)
        return payees.get(payee_map.get(k) or k) or payees.get(k)

    # Transacties: eerst ouders en gewone, dan de delen
    txs = data["transactions"]
    new_id: dict[str, uuid.UUID] = {str(t["id"]): uuid.uuid4() for t in txs}
    parents_ok = {str(t["id"]) for t in txs if not t.get("isChild")}
    rows_ = []
    for t in sorted(txs, key=lambda t: (bool(t.get("isChild")), t.get("date") or 0)):
        acct = accounts.get(str(t.get("acct")))
        day = _date(t.get("date"))
        if acct is None or day is None:
            stats["skipped"] += 1
            continue
        parent = None
        if t.get("isChild"):
            pid = str(t.get("parent_id") or "")
            if pid not in parents_ok:
                stats["skipped"] += 1
                continue
            parent = new_id[pid]
        other = str(t.get("transferred_id") or "")
        is_transfer = bool(other) and other in new_id
        rows_.append(
            BudgetTx(
                id=new_id[str(t["id"])],
                book_id=b.id,
                account_id=acct,
                date=day,
                amount=int(t.get("amount") or 0),
                payee_id=None if is_transfer else payee_of(t.get("description")),
                category_id=(
                    None
                    if t.get("isParent") or not on_budget.get(str(t.get("acct")), True)
                    else cat_of(t.get("category"))
                ),
                notes=str(t.get("notes") or "")[:5000],
                cleared=bool(t.get("cleared")),
                reconciled=bool(t.get("reconciled")),
                is_parent=bool(t.get("isParent")),
                parent_id=parent,
                transfer_id=new_id[other] if is_transfer else None,
                imported_id=(
                    f"start:actual:{t['id']}"
                    if t.get("starting_balance_flag")
                    else f"actual:{t['id']}"
                )[:120],
                created_at=store.now(),
            )
        )
        stats["transactions"] += 1
    for i in range(0, len(rows_), 1000):
        session.add_all(rows_[i : i + 1000])
        await session.flush()

    # Enveloppen per maand
    budgets = data["zero_budgets"] or data["reflect_budgets"]
    rollover_month: dict[uuid.UUID, int] = {}
    for z in budgets:
        cid = cat_of(z.get("category"))
        try:
            month = int(z.get("month") or 0)
        except (TypeError, ValueError):
            continue
        if cid is None or month < 190001:
            continue
        amount = int(z.get("amount") or 0)
        if amount:
            session.add(BudgetMonth(book_id=b.id, category_id=cid, month=month, amount=amount))
            stats["months"] += 1
        if month >= rollover_month.get(cid, 0):
            rollover_month[cid] = month
            cat = await session.get(BudgetCategory, cid)
            if cat is not None:
                cat.rollover = bool(z.get("carryover"))
    hold = {}
    for m in data["zero_budget_months"]:
        try:
            k = int(str(m["id"]).replace("-", ""))
        except (TypeError, ValueError):
            continue
        if int(m.get("buffered") or 0):
            hold[str(k)] = int(m["buffered"])
    if hold:
        b.settings = {**(b.settings or {}), "hold": hold}
    await session.flush()

    # Regels (alleen de eenvoudige)
    for r in data["rules"]:
        conv = _rule(r, payees, cats, data["payees"])
        if conv is None:
            stats["rules_skipped"] += 1
            continue
        session.add(
            BudgetRule(book_id=b.id, conditions=conv[0], actions=conv[1], sort=stats["rules"])
        )
        stats["rules"] += 1

    # Vaste transacties
    rules_by_id = {str(r["id"]): r for r in data["rules"]}
    next_dates = {
        str(n.get("schedule_id")): _date(n.get("local_next_date")) or _date(n.get("base_next_date"))
        for n in data["schedules_next_date"]
    }
    for s in data["schedules"]:
        if s.get("completed") or not s.get("active", 1):
            continue
        conv = _schedule(rules_by_id.get(str(s.get("rule"))), accounts, payees, cats)
        if conv is None:
            stats["schedules_skipped"] += 1
            continue
        nd = next_dates.get(str(s["id"])) or conv["start"]
        session.add(
            BudgetSchedule(
                book_id=b.id,
                name=str(s.get("name") or "Vaste transactie")[:200],
                account_id=conv["account"],
                payee_id=conv["payee"],
                category_id=conv["category"],
                amount=conv["amount"],
                next_date=nd,
                every=conv["every"],
                unit=conv["unit"],
                auto=bool(s.get("posts_transaction")),
                active=True,
                source=f"actual:{s['id']}"[:120],
            )  # fmt: skip
        )
        stats["schedules"] += 1
    await session.flush()
    return dict(stats)


def _json(v: Any) -> Any:
    if isinstance(v, str):
        try:
            return json.loads(v)
        except ValueError:
            return None
    return v


def _rule(
    r: dict[str, Any],
    payees: dict[str, uuid.UUID],
    cats: dict[str, uuid.UUID],
    raw_payees: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]] | None:
    conds_raw = _json(r.get("conditions")) or []
    acts_raw = _json(r.get("actions")) or []
    if str(r.get("conditions_op") or "and") != "and":
        return None
    names = {str(p["id"]): str(p.get("name") or "") for p in raw_payees}
    conds: list[dict[str, Any]] = []
    for c in conds_raw if isinstance(conds_raw, list) else []:
        f, op, v = c.get("field"), c.get("op"), c.get("value")
        if f in ("payee",) and op == "is" and str(v) in names:
            conds.append({"field": "payee", "op": "is", "value": names[str(v)]})
        elif f in ("imported_payee", "payee") and op in ("contains", "is") and isinstance(v, str):
            conds.append({"field": "payee", "op": op, "value": v})
        elif f == "notes" and op in ("contains", "is") and isinstance(v, str):
            conds.append({"field": "notes", "op": op, "value": v})
        elif f == "amount" and op in ("is", "gt", "lt") and isinstance(v, int):
            conds.append({"field": "amount", "op": op, "value": v})
        else:
            return None
    acts: list[dict[str, Any]] = []
    for a in acts_raw if isinstance(acts_raw, list) else []:
        if a.get("op") != "set":
            continue
        f, v = a.get("field"), a.get("value")
        if f == "category" and str(v) in cats:
            acts.append({"field": "category", "value": str(cats[str(v)])})
        elif f == "payee" and str(v) in names:
            acts.append({"field": "payee", "value": names[str(v)]})
        elif f == "notes" and isinstance(v, str):
            acts.append({"field": "notes", "value": v})
    if not conds or not acts:
        return None
    return conds, acts


def _schedule(
    r: dict[str, Any] | None,
    accounts: dict[str, uuid.UUID],
    payees: dict[str, uuid.UUID],
    cats: dict[str, uuid.UUID],
) -> dict[str, Any] | None:
    if r is None:
        return None
    conds = _json(r.get("conditions")) or []
    acts = _json(r.get("actions")) or []
    out: dict[str, Any] = {"payee": None, "category": None, "account": None, "amount": None}
    for c in conds if isinstance(conds, list) else []:
        f, v = c.get("field"), c.get("value")
        if f == "acct":
            out["account"] = accounts.get(str(v))
        elif f == "payee":
            out["payee"] = payees.get(str(v))
        elif f == "amount":
            if isinstance(v, dict):
                v = v.get("num1")
            if isinstance(v, (int, float)):
                out["amount"] = int(v)
        elif f == "date":
            if isinstance(v, dict):
                freq = str(v.get("frequency") or "")
                unit = {"daily": "day", "weekly": "week", "monthly": "month", "yearly": "year"}
                if freq not in unit:
                    return None
                out["unit"] = unit[freq]
                out["every"] = max(1, int(v.get("interval") or 1))
                start = str(v.get("start") or "")
                out["start"] = _date(start.replace("-", "")) if start else None
            else:
                return None
    for a in acts if isinstance(acts, list) else []:
        if a.get("op") == "set" and a.get("field") == "category":
            out["category"] = cats.get(str(a.get("value")))
    if out["account"] is None or out["amount"] is None or "unit" not in out:
        return None
    if out.get("start") is None:
        out["start"] = date.today()
    return out
