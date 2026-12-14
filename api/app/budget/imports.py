"""Bankafschriften inlezen in een rekening (docs/budget.md, "Importeren"): CSV (met een
kolomkeuze, de kolommen van Belgische en Nederlandse banken worden geraden), OFX/QFX, QIF en
CAMT.053 (XML). Zoals in Actual.

Elke regel krijgt een sleutel (imported_id): de FITID van OFX, de AcctSvcrRef/EndToEndId van
CAMT, en anders een hash van datum, bedrag, begunstigde, omschrijving en het hoeveelste gelijke
geval. Opnieuw dezelfde (of een overlappende) export inlezen zet zo niets dubbel.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.budget import store
from app.models import BudgetAccount, BudgetBook, BudgetTx
from app.thuis.kinds import guess_order, parse_date

MAX_TEXT = 20 * 1024 * 1024
MAX_ROWS = 50_000

# Kolomnamen (zonder hoofdletters, accenten en tekens) per veld, de beste eerst
GUESS: dict[str, tuple[str, ...]] = {
    "date": (
        "datum", "date", "boekingsdatum", "uitvoeringsdatum", "transactiedatum", "valutadatum",
        "datumverrichting", "dateoperation", "bookingdate", "transactiondate", "rentedatum",
        "dateexecution", "verrichtingsdatum",
    ),
    "amount": ("bedrag", "amount", "montant", "bedrageur", "transactiebedrag", "betrag", "som"),
    "inflow": ("credit", "inflow", "bij", "ontvangen", "creditbedrag", "credits"),
    "outflow": ("debet", "debit", "outflow", "af", "betaald", "debetbedrag", "debits"),
    "sign": ("afbij", "creditdebet", "debetcredit", "cd", "dc"),
    "payee": (
        "naamtegenpartij", "tegenpartij", "naam", "payee", "name", "begunstigde",
        "naamtegenrekening", "tegenrekeninghouder", "counterpartyname", "nomcontrepartie",
        "contrepartie", "omschrijving", "description",
    ),
    "notes": (
        "vrijemededeling", "mededeling", "mededelingen", "omschrijving", "description", "notes",
        "memo", "communicatie", "communication", "details", "gestructureerdemededeling",
    ),
    "category": ("categorie", "category", "rubriek"),
}  # fmt: skip


class ImportFailed(ValueError):
    pass


def _norm(s: str) -> str:
    import unicodedata

    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", s.lower())


def read_csv(text: str) -> tuple[list[str], list[list[str]]]:
    """(kolommen, regels); het scheidingsteken wordt geraden (; , tab |)."""
    text = text.lstrip("﻿")
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        raise ImportFailed("Het bestand is leeg")
    sample = "\n".join(lines[:20])
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=";,\t|")
        delim = dialect.delimiter
    except csv.Error:
        delim = max(";,\t|", key=lambda d: lines[0].count(d))
    rows = list(csv.reader(io.StringIO("\n".join(lines)), delimiter=delim))
    # Sommige banken zetten eerst een paar regels uitleg: de kop is de eerste regel met een
    # datumkolom (of anders de eerste regel)
    head = 0
    for i, r in enumerate(rows[:15]):
        names = {_norm(c) for c in r}
        if names & set(GUESS["date"]) and (
            names & set(GUESS["amount"]) or names & set(GUESS["inflow"])
        ):
            head = i
            break
    headers = [c.strip() for c in rows[head]]
    body = [r for r in rows[head + 1 :] if any(c.strip() for c in r)][:MAX_ROWS]
    return headers, body


def guess(headers: list[str]) -> dict[str, int | None]:
    norm = [_norm(h) for h in headers]
    out: dict[str, int | None] = {}
    used: set[int] = set()
    for fld in ("date", "amount", "inflow", "outflow", "sign", "payee", "notes", "category"):
        out[fld] = None
        for want in GUESS[fld]:
            idx = next((i for i, n in enumerate(norm) if n == want and i not in used), None)
            if idx is not None:
                out[fld] = idx
                used.add(idx)
                break
    return out


def preview(text: str) -> dict[str, Any]:
    headers, rows = read_csv(text)
    g = guess(headers)
    di = g.get("date")
    order = guess_order([r[di] for r in rows[:200] if di is not None and di < len(r)])
    return {"headers": headers, "rows": rows[:8], "count": len(rows), "guess": g, "order": order}


def _cell(r: list[str], idx: Any) -> str:
    try:
        i = int(idx)
    except (TypeError, ValueError):
        return ""
    return r[i].strip() if 0 <= i < len(r) else ""


def from_csv(text: str, mapping: dict[str, Any], order: str = "") -> list[dict[str, Any]]:
    headers, rows = read_csv(text)
    m = {**guess(headers), **{k: v for k, v in (mapping or {}).items() if v not in (None, "")}}
    if m.get("date") is None or (m.get("amount") is None and m.get("inflow") is None):
        raise ImportFailed("Kies minstens de kolommen datum en bedrag")
    order = order or guess_order([_cell(r, m["date"]) for r in rows[:200]])
    out = []
    for r in rows:
        day = parse_date(_cell(r, m["date"]), order)
        if day is None:
            continue
        try:
            if m.get("amount") is not None:
                amount = store.cents(_cell(r, m["amount"]))
                sign = _norm(_cell(r, m.get("sign")))
                if sign in ("af", "d", "debet", "debit", "dbit") and amount > 0:
                    amount = -amount
            else:
                inflow = _cell(r, m.get("inflow"))
                outflow = _cell(r, m.get("outflow"))
                amount = (store.cents(inflow) if inflow else 0) - (
                    abs(store.cents(outflow)) if outflow else 0
                )
        except store.Invalid:
            continue
        out.append(
            {
                "date": day,
                "amount": amount,
                "payee": _cell(r, m.get("payee")),
                "notes": _cell(r, m.get("notes")) if m.get("notes") != m.get("payee") else "",
                "category": _cell(r, m.get("category")),
            }
        )
    return out


# --- OFX/QFX --------------------------------------------------------------------------------


def _ofx_date(s: str) -> date | None:
    m = re.match(r"\s*(\d{4})(\d{2})(\d{2})", s or "")
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def _tag(block: str, tag: str) -> str:
    m = re.search(rf"<{tag}>\s*([^<\r\n]*)", block, re.I)
    return m.group(1).strip() if m else ""


def from_ofx(text: str) -> list[dict[str, Any]]:
    """OFX 1 (SGML, zonder sluittags) en OFX 2 (XML) gelijk: per <STMTTRN> DTPOSTED, TRNAMT,
    FITID, NAME/PAYEE en MEMO."""
    out = []
    for block in re.findall(
        r"<STMTTRN>(.*?)(?=</STMTTRN>|<STMTTRN>|</BANKTRANLIST>)", text, re.S | re.I
    ):
        day = _ofx_date(_tag(block, "DTPOSTED") or _tag(block, "DTUSER"))
        if day is None:
            continue
        try:
            amount = store.cents(_tag(block, "TRNAMT"))
        except store.Invalid:
            continue
        name = _tag(block, "NAME") or _tag(block, "PAYEE")
        memo = _tag(block, "MEMO")
        fitid = _tag(block, "FITID")
        import html

        out.append(
            {
                "date": day,
                "amount": amount,
                "payee": html.unescape(name),
                "notes": html.unescape(memo),
                "imported_id": f"ofx:{fitid}"[:120] if fitid else None,
            }
        )
    if not out and "<OFX" not in text.upper():
        raise ImportFailed("Dit is geen OFX-bestand")
    return out


# --- QIF ------------------------------------------------------------------------------------


def from_qif(text: str, order: str = "") -> list[dict[str, Any]]:
    records: list[dict[str, str]] = []
    cur: dict[str, str] = {}
    for line in text.splitlines():
        line = line.rstrip()
        if not line or line.startswith("!"):
            continue
        if line == "^":
            if cur:
                records.append(cur)
            cur = {}
            continue
        code, value = line[0], line[1:].strip()
        if code in "DTUPML" and code not in cur:
            cur[code] = value
    if cur:
        records.append(cur)
    # QIF-datums: 12/31/2026, 31/12/2026, 12/31'26 of 2026-12-31
    dates = [r.get("D", "").replace("'", "/").replace(" ", "") for r in records]
    if not order:
        # QIF komt uit Amerikaanse programma's: M/D tenzij een eerste deel boven 12 zegt D/M
        first = [re.match(r"^(\d{1,2})[/.\-]", d) for d in dates]
        order = "dmy" if any(m and int(m.group(1)) > 12 for m in first) else "mdy"
    out = []
    for r, d in zip(records, dates, strict=True):
        day = parse_date(d, order)
        if day is None:
            continue
        try:
            amount = store.cents(r.get("T") or r.get("U") or "")
        except store.Invalid:
            continue
        out.append(
            {
                "date": day,
                "amount": amount,
                "payee": r.get("P", ""),
                "notes": r.get("M", ""),
                "category": r.get("L", "").split(":")[-1],
            }
        )
    if not out:
        raise ImportFailed("Geen transacties gevonden in dit QIF-bestand")
    return out


# --- CAMT.053 -------------------------------------------------------------------------------


def _local(el: ET.Element) -> str:
    return el.tag.rsplit("}", 1)[-1]


def _find(el: ET.Element | None, *path: str) -> ET.Element | None:
    for name in path:
        if el is None:
            return None
        el = next((c for c in el if _local(c) == name), None)
    return el


def _text(el: ET.Element | None, *path: str) -> str:
    x = _find(el, *path)
    return (x.text or "").strip() if x is not None and x.text else ""


def from_camt(text: str) -> list[dict[str, Any]]:
    """CAMT.053 (dagafschrift in XML, ook van Belgische banken): elke <Ntry> met Amt,
    CdtDbtInd, BookgDt, de tegenpartij en de mededeling."""
    try:
        root = ET.fromstring(text.encode("utf-8") if isinstance(text, str) else text)
    except ET.ParseError:
        raise ImportFailed("Dit is geen CAMT-bestand (XML)") from None
    out = []
    for ntry in root.iter():
        if _local(ntry) != "Ntry":
            continue
        try:
            amount = store.cents(_text(ntry, "Amt"))
        except store.Invalid:
            continue
        if _text(ntry, "CdtDbtInd").upper() == "DBIT":
            amount = -abs(amount)
        day = parse_date(_text(ntry, "BookgDt", "Dt") or _text(ntry, "BookgDt", "DtTm")[:10])
        if day is None:
            day = parse_date(_text(ntry, "ValDt", "Dt"))
        if day is None:
            continue
        tx = _find(ntry, "NtryDtls", "TxDtls")
        party = ""
        if tx is not None:
            role = "Dbtr" if amount > 0 else "Cdtr"
            party = _text(tx, "RltdPties", role, "Nm") or _text(tx, "RltdPties", role, "Pty", "Nm")
        notes = ""
        if tx is not None:
            ustrd = [(u.text or "").strip() for u in tx.iter() if _local(u) == "Ustrd"]
            notes = " ".join(x for x in ustrd if x)
            if not notes:
                notes = _text(tx, "RmtInf", "Strd", "CdtrRefInf", "Ref")
        notes = notes or _text(ntry, "AddtlNtryInf")
        ref = _text(ntry, "AcctSvcrRef") or (
            _text(tx, "Refs", "EndToEndId") if tx is not None else ""
        )
        out.append(
            {
                "date": day,
                "amount": amount,
                "payee": party,
                "notes": notes,
                "imported_id": f"camt:{ref}"[:120] if ref and ref != "NOTPROVIDED" else None,
            }
        )
    if not out:
        raise ImportFailed("Geen boekingen gevonden in dit CAMT-bestand")
    return out


def parse(
    fmt: str, text: str, mapping: dict[str, Any] | None = None, order: str = ""
) -> list[dict[str, Any]]:
    if len(text) > MAX_TEXT:
        raise ImportFailed("Het bestand is te groot")
    fmt = (fmt or "").lower()
    if fmt in ("", "auto"):
        head = text.lstrip()[:400].upper()
        if "<OFX" in head or "OFXHEADER" in head:
            fmt = "ofx"
        elif head.startswith("<?XML") or "<DOCUMENT" in head:
            fmt = "camt"
        elif head.startswith("!TYPE") or head.startswith("!ACCOUNT"):
            fmt = "qif"
        else:
            fmt = "csv"
    if fmt in ("ofx", "qfx"):
        return from_ofx(text)
    if fmt == "qif":
        return from_qif(text, order)
    if fmt in ("camt", "camt053", "xml"):
        return from_camt(text)
    return from_csv(text, mapping or {}, order)


def _hash_ids(rows: list[dict[str, Any]]) -> None:
    seen: Counter[str] = Counter()
    for r in rows:
        if r.get("imported_id"):
            continue
        base = f"{r['date'].isoformat()}|{r['amount']}|{r.get('payee', '')}|{r.get('notes', '')}"
        seen[base] += 1
        r["imported_id"] = "h:" + hashlib.sha1(f"{base}|{seen[base]}".encode()).hexdigest()[:24]


async def import_rows(
    session: AsyncSession,
    b: BudgetBook,
    a: BudgetAccount,
    rows: list[dict[str, Any]],
    cleared: bool = True,
) -> dict[str, int]:
    """Regels in een rekening zetten: wat er al is (zelfde imported_id) wordt overgeslagen;
    regels en de categorie van de vorige keer vullen de categorie in."""
    if len(rows) + await store.count(session, b) > store.MAX_TX:
        raise ImportFailed("Te veel transacties in dit budget")
    _hash_ids(rows)
    have = set(
        (
            await session.scalars(
                select(BudgetTx.imported_id).where(
                    BudgetTx.account_id == a.id, BudgetTx.imported_id.is_not(None)
                )
            )
        ).all()
    )
    rule_rows = await store.rules(session, b)
    payees = await store.payee_cache(session, b)
    cats = await _category_names(session, b)
    stats = {"added": 0, "skipped": 0}
    for r in rows:
        if r["imported_id"] in have:
            stats["skipped"] += 1
            continue
        cat = cats.get((r.get("category") or "").strip().casefold())
        await store.add_tx(
            session,
            b,
            account_id=a.id,
            day=r["date"],
            amount=r["amount"],
            payee_name=r.get("payee") or "",
            category_id=cat,
            notes=r.get("notes") or "",
            cleared=cleared,
            imported_id=r["imported_id"],
            use_rules=rule_rows,
            payees=payees,
        )
        have.add(r["imported_id"])
        stats["added"] += 1
    await session.commit()
    return stats


async def _category_names(session: AsyncSession, b: BudgetBook) -> dict[str, Any]:
    from app.models import BudgetCategory

    rows = (
        await session.execute(
            select(BudgetCategory.name, BudgetCategory.id).where(BudgetCategory.book_id == b.id)
        )
    ).all()
    return {name.casefold(): cid for name, cid in rows}
