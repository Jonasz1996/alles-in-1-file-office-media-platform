# ruff: noqa: E501 (bankafschriften en lange JSON-regels als voorbeeld)
"""Budget (plugin budget; app/budget/, routers/budget.py, docs/budget.md): het envelopbudget,
transacties (gesplitst, overschrijvingen), bankimport (CSV, OFX, QIF, CAMT.053), regels, vaste
transacties, rapporten en overnemen uit Actual Budget (een nagemaakte db.sqlite)."""

from __future__ import annotations

import io
import sqlite3
import zipfile
from datetime import date, timedelta

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext

from app.budget import calc, imports, schedules, store
from app.db import Base, get_engine
from app.main import app
from app.plugins import catalog, runtime

pytestmark = pytest.mark.anyio
B = "/api/v1/budget"


@pytest.fixture
async def rt(settings, client):
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


def test_manifest():
    p = catalog.by_id()["budget"]
    assert p.default_on and p.migrations == ("0050",)
    assert p.routers == ("app.routers.budget:router",)
    assert p.tasks == ("app.budget.schedules:loop",)


async def test_modellen_gelijk_aan_de_migratie(settings):
    def diff(connection):
        context = MigrationContext.configure(
            connection, opts={"compare_type": True, "compare_server_default": False}
        )
        return compare_metadata(context, Base.metadata)

    async with get_engine(settings).connect() as conn:
        changes = await conn.run_sync(diff)
    assert [c for c in changes if "budget_" in repr(c)] == []


def test_bedragen_en_maanden():
    assert store.cents("-1.234,56") == -123456
    assert store.cents("€ 12,5") == 1250
    assert store.cents("12.50-") == -1250
    assert store.cents("(7,10)") == -710
    assert store.cents("1,234.5") == 123450
    assert store.cents(3) == 300 and store.cents(2.675) == 268
    with pytest.raises(store.Invalid):
        store.cents("geen")
    assert calc.add(202612, 1) == 202701 and calc.add(202601, -1) == 202512
    assert calc.diff(202703, 202612) == 3 and calc.parse_month("2026-12") == 202612
    with pytest.raises(ValueError):
        calc.parse_month("2026-13")


async def _setup(client, headers):
    r = await client.post(f"{B}/books", json={"name": "Thuis"}, headers=headers)
    assert r.status_code == 201, r.text
    book = r.json()["id"]
    cats = (await client.get(f"{B}/books/{book}/categories", headers=headers)).json()["groups"]
    by = {c["name"]: c["id"] for g in cats for c in g["categories"]}
    zicht = (
        await client.post(
            f"{B}/books/{book}/accounts",
            json={"name": "Zicht", "balance": 100000, "date": "2026-11-01"},
            headers=headers,
        )
    ).json()
    spaar = (
        await client.post(
            f"{B}/books/{book}/accounts",
            json={"name": "Spaar", "kind": "savings", "on_budget": False, "balance": 500000},
            headers=headers,
        )
    ).json()
    return book, by, zicht, spaar


async def test_enveloppen_rekenen(client, admin, rt):
    headers, _ = admin
    book, by, zicht, spaar = await _setup(client, headers)
    assert zicht["balance"] == 100000 and spaar["balance"] == 500000
    tb = f"{B}/books/{book}"
    # November: 1000 beginsaldo (inkomsten), 300 naar boodschappen, 350 uitgegeven (50 tekort)
    await client.put(
        f"{tb}/months/2026-11/categories/{by['Boodschappen']}",
        json={"amount": 30000},
        headers=headers,
    )
    await client.put(
        f"{tb}/months/2026-11/categories/{by['Hobby']}", json={"amount": 10000}, headers=headers
    )
    r = await client.post(
        f"{tb}/transactions",
        json={
            "account_id": zicht["id"],
            "date": "2026-11-05",
            "amount": -35000,
            "payee": "Delhaize",
            "category_id": by["Boodschappen"],
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    assert r.json()["payee"] == "Delhaize"
    await client.post(
        f"{tb}/transactions",
        json={
            "account_id": zicht["id"],
            "date": "2026-11-06",
            "amount": -4000,
            "payee": "Hobbyshop",
            "category_id": by["Hobby"],
        },
        headers=headers,
    )
    nov = (await client.get(f"{tb}/months/2026-11", headers=headers)).json()
    cells = {c["name"]: c for g in nov["groups"] for c in g["categories"]}
    assert nov["income"] == 100000 and nov["budgeted"] == 40000
    assert nov["to_budget"] == 60000
    assert cells["Boodschappen"]["balance"] == -5000 and cells["Hobby"]["balance"] == 6000
    # December: het tekort (50) gaat af van Te budgetteren, Hobby houdt 60 over
    dec = (await client.get(f"{tb}/months/2026-12", headers=headers)).json()
    cells = {c["name"]: c for g in dec["groups"] for c in g["categories"]}
    assert dec["overspent_prev"] == -5000 and dec["to_budget"] == 55000
    assert cells["Boodschappen"]["carry"] == 0 and cells["Hobby"]["carry"] == 6000
    # Met rollover schuift het tekort mee in de envelop
    await client.patch(
        f"{tb}/categories/{by['Boodschappen']}", json={"rollover": True}, headers=headers
    )
    dec = (await client.get(f"{tb}/months/2026-12", headers=headers)).json()
    cells = {c["name"]: c for g in dec["groups"] for c in g["categories"]}
    assert dec["to_budget"] == 60000 and cells["Boodschappen"]["balance"] == -5000
    # Opzij voor volgende maand en verplaatsen
    dec = (
        await client.put(f"{tb}/months/2026-12/hold", json={"amount": 10000}, headers=headers)
    ).json()
    assert dec["hold"] == 10000 and dec["to_budget"] == 50000
    jan = (await client.get(f"{tb}/months/2027-01", headers=headers)).json()
    assert jan["to_budget"] == 60000
    dec = (
        await client.post(
            f"{tb}/months/2026-12/move",
            json={"from_id": by["Hobby"], "to_id": by["Boodschappen"], "amount": 5000},
            headers=headers,
        )
    ).json()
    cells = {c["name"]: c for g in dec["groups"] for c in g["categories"]}
    assert cells["Boodschappen"]["balance"] == 0 and cells["Hobby"]["balance"] == 1000
    # Vullen: zoals vorige maand, en doelen
    await client.patch(
        f"{tb}/categories/{by['Vakantie']}",
        json={"goal": {"type": "target", "amount": 120000, "by": "2027-12"}},
        headers=headers,
    )
    dec = (
        await client.post(f"{tb}/months/2026-12/fill", json={"how": "doelen"}, headers=headers)
    ).json()
    cells = {c["name"]: c for g in dec["groups"] for c in g["categories"]}
    assert cells["Vakantie"]["budgeted"] == 9231  # 1200 over 13 maanden, naar boven
    jan = (
        await client.post(f"{tb}/months/2027-01/fill", json={"how": "vorige"}, headers=headers)
    ).json()
    cells = {c["name"]: c for g in jan["groups"] for c in g["categories"]}
    assert cells["Vakantie"]["budgeted"] == 9231 and cells["Boodschappen"]["budgeted"] == 5000


async def test_gesplitst_overschrijving_en_afstemmen(client, admin, rt):
    headers, _ = admin
    book, by, zicht, spaar = await _setup(client, headers)
    tb = f"{B}/books/{book}"
    r = await client.post(
        f"{tb}/transactions",
        json={
            "account_id": zicht["id"], "date": "2026-11-10", "amount": -10000, "payee": "Colruyt",
            "splits": [
                {"amount": -7000, "category_id": by["Boodschappen"]},
                {"amount": -3000, "category_id": by["Huishouden"], "notes": "zeep"},
            ],
        },
        headers=headers,
    )  # fmt: skip
    assert r.status_code == 201, r.text
    split = r.json()
    assert split["is_parent"] and [s["amount"] for s in split["splits"]] == [-7000, -3000]
    r = await client.post(
        f"{tb}/transactions",
        json={
            "account_id": zicht["id"],
            "date": "2026-11-10",
            "amount": -5000,
            "splits": [{"amount": -1}],
        },
        headers=headers,
    )
    assert r.status_code == 422
    # Wijzigen met de delen erbij: een ander totaal, en daarna niet meer gesplitst met één categorie
    r = await client.patch(
        f"{tb}/transactions/{split['id']}",
        json={
            "amount": -12000,
            "splits": [
                {"amount": -9000, "category_id": by["Boodschappen"]},
                {"amount": -3000, "category_id": by["Huishouden"]},
            ],
        },
        headers=headers,
    )
    assert r.status_code == 200, r.text
    assert r.json()["amount"] == -12000 and len(r.json()["splits"]) == 2
    r = await client.patch(
        f"{tb}/transactions/{split['id']}",
        json={"amount": -11000, "splits": [], "category_id": by["Boodschappen"]},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    one = r.json()
    assert not one["is_parent"] and one["splits"] == [] and one["amount"] == -11000
    assert one["category_id"] == by["Boodschappen"]
    r = await client.patch(
        f"{tb}/transactions/{split['id']}",
        json={
            "amount": -10000,
            "splits": [
                {"amount": -7000, "category_id": by["Boodschappen"]},
                {"amount": -3000, "category_id": by["Huishouden"], "notes": "zeep"},
            ],
        },
        headers=headers,
    )
    assert r.status_code == 200 and r.json()["is_parent"] and r.json()["category_id"] is None
    # Overschrijving naar de spaarrekening (buiten het budget): beide helften
    r = await client.post(
        f"{tb}/transactions",
        json={
            "account_id": zicht["id"],
            "date": "2026-11-11",
            "amount": -20000,
            "transfer_account_id": spaar["id"],
            "category_id": by["Buffer"],
        },
        headers=headers,
    )
    t = r.json()
    assert t["transfer_account_id"] == spaar["id"] and t["category_id"] == by["Buffer"]
    acc = {
        a["name"]: a for a in (await client.get(f"{tb}/accounts", headers=headers)).json()["items"]
    }
    assert acc["Zicht"]["balance"] == 100000 - 10000 - 20000 and acc["Spaar"]["balance"] == 520000
    # Bedrag wijzigen: de andere helft volgt
    await client.patch(f"{tb}/transactions/{t['id']}", json={"amount": -25000}, headers=headers)
    acc = {
        a["name"]: a for a in (await client.get(f"{tb}/accounts", headers=headers)).json()["items"]
    }
    assert acc["Spaar"]["balance"] == 525000
    nov = (await client.get(f"{tb}/months/2026-11", headers=headers)).json()
    cells = {c["name"]: c for g in nov["groups"] for c in g["categories"]}
    assert cells["Boodschappen"]["activity"] == -7000 and cells["Huishouden"]["activity"] == -3000
    assert cells["Buffer"]["activity"] == -25000
    # Lijst met lopend saldo (nieuwste eerst)
    items = (await client.get(f"{tb}/transactions?account={zicht['id']}", headers=headers)).json()[
        "items"
    ]
    assert [i["balance"] for i in items] == [65000, 90000, 100000]
    # Afstemmen: bank zegt 640 → correctie van -10 en alles afgepunt wordt afgestemd
    await client.post(
        f"{tb}/transactions/bulk",
        json={"ids": [i["id"] for i in items], "cleared": True},
        headers=headers,
    )
    r = (
        await client.post(
            f"{tb}/accounts/{zicht['id']}/reconcile", json={"balance": 64000}, headers=headers
        )
    ).json()
    assert r == {"adjustment": -1000, "reconciled": 4}
    # Weg met een helft = weg met beide
    await client.delete(f"{tb}/transactions/{t['id']}", headers=headers)
    acc = {
        a["name"]: a for a in (await client.get(f"{tb}/accounts", headers=headers)).json()["items"]
    }
    assert acc["Spaar"]["balance"] == 500000


KBC = """Rekeningnummer;Rubrieknaam;Naam;Munt;Afschriftnummer;Datum;Omschrijving;Valuta;Bedrag;Saldo;credit;debet;rekeningnummer tegenpartij;BIC tegenpartij;Naam tegenpartij;Adres tegenpartij;gestructureerde mededeling;Vrije mededeling
BE00 0000 0000 0000;Zicht;JONAS;EUR;00001;03/12/2026;BETALING DELHAIZE;03/12/2026;-45,20;1000,00;;45,20;;;DELHAIZE GENT;;;Boodschappen week 49
BE00 0000 0000 0000;Zicht;JONAS;EUR;00001;01/12/2026;LOON;01/12/2026;2.500,00;1045,20;2.500,00;;BE11;;WERKGEVER NV;;;Loon november
BE00 0000 0000 0000;Zicht;JONAS;EUR;00001;01/12/2026;BETALING DELHAIZE;01/12/2026;-45,20;-1454,80;;45,20;;;DELHAIZE GENT;;;Boodschappen week 49
"""

OFX = """OFXHEADER:100
DATA:OFXSGML
<OFX><BANKMSGSRSV1><STMTTRNRS><STMTRS><BANKTRANLIST>
<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20261204120000<TRNAMT>-12.50<FITID>A1<NAME>Bakkerij &amp; Co<MEMO>brood
<STMTTRN><TRNTYPE>CREDIT<DTPOSTED>20261205<TRNAMT>100.00<FITID>A2<NAME>Terugbetaling
</BANKTRANLIST></STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>"""

QIF = """!Type:Bank
D12/06/2026
T-20.00
PTankstation
LVervoer
^
D12/07/2026
T-5.00
PParking
^
"""

CAMT = """<?xml version="1.0" encoding="UTF-8"?>
<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.02"><BkToCstmrStmt><Stmt>
<Ntry><Amt Ccy="EUR">30.00</Amt><CdtDbtInd>DBIT</CdtDbtInd><BookgDt><Dt>2026-12-08</Dt></BookgDt>
<AcctSvcrRef>REF1</AcctSvcrRef><NtryDtls><TxDtls><RltdPties><Cdtr><Nm>Proximus</Nm></Cdtr></RltdPties>
<RmtInf><Ustrd>Factuur 123</Ustrd></RmtInf></TxDtls></NtryDtls></Ntry>
<Ntry><Amt Ccy="EUR">15.00</Amt><CdtDbtInd>CRDT</CdtDbtInd><BookgDt><Dt>2026-12-09</Dt></BookgDt>
<NtryDtls><TxDtls><RltdPties><Dbtr><Nm>Jan</Nm></Dbtr></RltdPties></TxDtls></NtryDtls></Ntry>
</Stmt></BkToCstmrStmt></Document>"""


def test_bestanden_lezen():
    p = imports.preview(KBC)
    h = p["headers"]
    g = p["guess"]
    assert h[g["date"]] == "Datum" and h[g["amount"]] == "Bedrag"
    assert h[g["payee"]] == "Naam tegenpartij" and h[g["notes"]] == "Vrije mededeling"
    assert p["order"] == "dmy" and p["count"] == 3
    rows = imports.from_csv(KBC, {})
    assert rows[1]["amount"] == 250000 and rows[1]["date"] == date(2026, 12, 1)
    ofx = imports.from_ofx(OFX)
    assert [(r["amount"], r["payee"], r["imported_id"]) for r in ofx] == [
        (-1250, "Bakkerij & Co", "ofx:A1"),
        (10000, "Terugbetaling", "ofx:A2"),
    ]
    qif = imports.from_qif(QIF)
    assert qif[0]["date"] == date(2026, 12, 6) and qif[0]["category"] == "Vervoer"
    camt = imports.from_camt(CAMT)
    assert [(r["amount"], r["payee"], r["notes"]) for r in camt] == [
        (-3000, "Proximus", "Factuur 123"),
        (1500, "Jan", ""),
    ]
    assert imports.parse("auto", OFX)[0]["imported_id"] == "ofx:A1"
    assert len(imports.parse("auto", CAMT)) == 2


async def test_importeren_regels_en_leren(client, admin, rt):
    headers, _ = admin
    book, by, zicht, _ = await _setup(client, headers)
    tb = f"{B}/books/{book}"
    r = await client.post(
        f"{tb}/rules",
        json={
            "conditions": [{"field": "payee", "op": "contains", "value": "werkgever"}],
            "actions": [{"field": "category", "value": by["Loon"]}],
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    r = await client.post(
        f"{tb}/accounts/{zicht['id']}/import", json={"text": KBC}, headers=headers
    )
    assert r.json() == {"added": 3, "skipped": 0}, r.text
    # Twee gelijke regels op een andere dag tellen apart; opnieuw inlezen zet niets dubbel
    r = await client.post(
        f"{tb}/accounts/{zicht['id']}/import", json={"text": KBC}, headers=headers
    )
    assert r.json() == {"added": 0, "skipped": 3}
    items = (await client.get(f"{tb}/transactions?q=werkgever", headers=headers)).json()["items"]
    assert items[0]["category_id"] == by["Loon"] and items[0]["cleared"]
    # Leren: Delhaize krijgt Boodschappen, de volgende Delhaize ook
    dl = (await client.get(f"{tb}/transactions?q=delhaize", headers=headers)).json()["items"]
    await client.patch(
        f"{tb}/transactions/{dl[0]['id']}",
        json={"category_id": by["Boodschappen"]},
        headers=headers,
    )
    r = await client.post(
        f"{tb}/accounts/{zicht['id']}/import",
        json={"text": OFX.replace("Bakkerij &amp; Co", "Delhaize Gent")},
        headers=headers,
    )
    assert r.json()["added"] == 2
    one = (await client.get(f"{tb}/transactions?q=brood", headers=headers)).json()["items"][0]
    assert one["category_id"] == by["Boodschappen"]
    # Zonder categorie + regels toepassen
    unc = (await client.get(f"{tb}/transactions?uncategorized=1", headers=headers)).json()
    assert unc["total"] == 2  # de tweede Delhaize (vóór het leren) en de terugbetaling
    await client.post(
        f"{tb}/rules",
        json={
            "conditions": [{"field": "payee", "op": "is", "value": "terugbetaling"}],
            "actions": [{"field": "category", "value": by["Andere inkomsten"]}],
        },
        headers=headers,
    )
    assert (await client.post(f"{tb}/rules/apply", headers=headers)).json() == {"changed": 1}
    # Export als CSV
    r = await client.get(f"{tb}/export.csv", headers=headers)
    assert r.status_code == 200 and "delhaize" in r.text.lower() and "2500,00" in r.text


async def test_vaste_transacties_en_vaste_kosten(client, admin, settings, rt):
    headers, _ = admin
    book, by, zicht, _ = await _setup(client, headers)
    tb = f"{B}/books/{book}"
    gisteren = (date.today() - timedelta(days=1)).isoformat()
    r = await client.post(
        f"{tb}/schedules",
        json={
            "name": "Huur",
            "account_id": zicht["id"],
            "payee": "Verhuurder",
            "category_id": by["Huur of lening"],
            "amount": -80000,
            "next_date": gisteren,
            "auto": True,
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    s = r.json()
    assert await schedules.run_once(settings) == 1
    assert await schedules.run_once(settings) == 0  # al geboekt, volgende keer volgende maand
    items = (await client.get(f"{tb}/transactions?q=verhuurder", headers=headers)).json()["items"]
    assert items[0]["amount"] == -80000 and items[0]["schedule_id"] == s["id"]
    lst = (await client.get(f"{tb}/schedules", headers=headers)).json()
    assert lst["items"][0]["next_date"] > date.today().isoformat()
    # Een vaste kost uit Thuis wordt een vaste transactie
    await client.post(
        "/api/v1/thuis/kosten",
        json={
            "title": "Netflix",
            "data": {
                "bedrag": 13.99,
                "periode": "maand",
                "volgende_betaling": "2026-12-15",
                "aanbieder": "Netflix",
            },
        },
        headers=headers,
    )
    r = await client.post(
        f"{tb}/schedules/from-thuis", json={"account_id": zicht["id"]}, headers=headers
    )
    assert r.json() == {"added": 1, "skipped": 0}, r.text
    r = await client.post(
        f"{tb}/schedules/from-thuis", json={"account_id": zicht["id"]}, headers=headers
    )
    assert r.json() == {"added": 0, "skipped": 1}
    lst = (await client.get(f"{tb}/schedules", headers=headers)).json()["items"]
    netflix = next(x for x in lst if x["name"] == "Netflix")
    assert netflix["amount"] == -1399 and netflix["next_date"] == "2026-12-15"
    # Met de hand boeken en overslaan
    await client.post(f"{tb}/schedules/{netflix['id']}/post", headers=headers)
    lst = (await client.get(f"{tb}/schedules", headers=headers)).json()["items"]
    assert next(x for x in lst if x["name"] == "Netflix")["next_date"] == "2027-01-15"
    await client.post(f"{tb}/schedules/{netflix['id']}/skip", headers=headers)
    lst = (await client.get(f"{tb}/schedules", headers=headers)).json()["items"]
    assert next(x for x in lst if x["name"] == "Netflix")["next_date"] == "2027-02-15"


async def test_rapporten(client, admin, rt):
    headers, _ = admin
    book, by, zicht, spaar = await _setup(client, headers)
    tb = f"{B}/books/{book}"
    await client.post(
        f"{tb}/transactions",
        json={
            "account_id": zicht["id"],
            "date": "2026-11-05",
            "amount": -35000,
            "payee": "Delhaize",
            "category_id": by["Boodschappen"],
        },
        headers=headers,
    )
    await client.post(
        f"{tb}/transactions",
        json={
            "account_id": zicht["id"],
            "date": "2026-12-01",
            "amount": 250000,
            "payee": "Werkgever",
            "category_id": by["Loon"],
        },
        headers=headers,
    )
    r = (await client.get(f"{tb}/reports?from=2026-11&to=2026-12", headers=headers)).json()
    nov, dec = r["cash_flow"]
    assert nov == {"month": "2026-11", "income": 0, "expense": 35000}  # beginsaldo telt niet
    assert dec["income"] == 250000
    assert r["net_worth"][-1]["total"] == 100000 + 500000 - 35000 + 250000
    assert r["spending"][0]["name"] == "Boodschappen" and r["spending"][0]["amount"] == -35000


def _actual_zip() -> bytes:
    """Een kleine database zoals Actual ze exporteert (de tabellen en kolommen die we lezen)."""
    path = io.BytesIO()
    con = sqlite3.connect(":memory:")
    con.executescript(
        """
        CREATE TABLE accounts (id TEXT PRIMARY KEY, name TEXT, offbudget INTEGER DEFAULT 0,
          closed INTEGER DEFAULT 0, tombstone INTEGER DEFAULT 0, sort_order REAL, type TEXT);
        CREATE TABLE category_groups (id TEXT PRIMARY KEY, name TEXT, is_income INTEGER DEFAULT 0,
          sort_order REAL, tombstone INTEGER DEFAULT 0, hidden INTEGER DEFAULT 0);
        CREATE TABLE categories (id TEXT PRIMARY KEY, name TEXT, is_income INTEGER DEFAULT 0,
          cat_group TEXT, sort_order REAL, tombstone INTEGER DEFAULT 0, hidden INTEGER DEFAULT 0);
        CREATE TABLE category_mapping (id TEXT PRIMARY KEY, transferId TEXT);
        CREATE TABLE payees (id TEXT PRIMARY KEY, name TEXT, category TEXT,
          tombstone INTEGER DEFAULT 0, transfer_acct TEXT);
        CREATE TABLE payee_mapping (id TEXT PRIMARY KEY, targetId TEXT);
        CREATE TABLE transactions (id TEXT PRIMARY KEY, isParent INTEGER DEFAULT 0,
          isChild INTEGER DEFAULT 0, acct TEXT, category TEXT, amount INTEGER, description TEXT,
          notes TEXT, date INTEGER, transferred_id TEXT, sort_order REAL,
          tombstone INTEGER DEFAULT 0, cleared INTEGER DEFAULT 1, parent_id TEXT,
          reconciled INTEGER DEFAULT 0);
        CREATE TABLE zero_budgets (id TEXT PRIMARY KEY, month INTEGER, category TEXT,
          amount INTEGER DEFAULT 0, carryover INTEGER DEFAULT 0);
        CREATE TABLE zero_budget_months (id TEXT PRIMARY KEY, buffered INTEGER DEFAULT 0);
        CREATE TABLE notes (id TEXT PRIMARY KEY, note TEXT);
        CREATE TABLE rules (id TEXT PRIMARY KEY, stage TEXT, conditions TEXT, actions TEXT,
          tombstone INTEGER DEFAULT 0, conditions_op TEXT);
        CREATE TABLE schedules (id TEXT PRIMARY KEY, rule TEXT, active INTEGER DEFAULT 1,
          completed INTEGER DEFAULT 0, posts_transaction INTEGER DEFAULT 0,
          tombstone INTEGER DEFAULT 0, name TEXT);
        CREATE TABLE schedules_next_date (id TEXT PRIMARY KEY, schedule_id TEXT,
          local_next_date INTEGER, base_next_date INTEGER, tombstone INTEGER DEFAULT 0);
        INSERT INTO accounts VALUES ('a1','KBC Zicht',0,0,0,1,'checking'),
          ('a2','Spaarboek',1,0,0,2,'savings'), ('a3','Oud',0,0,1,3,NULL);
        INSERT INTO category_groups VALUES ('g1','Inkomen',1,1,0,0), ('g2','Uitgaven',0,2,0,0);
        INSERT INTO categories VALUES ('c1','Salaris',1,'g1',1,0,0), ('c2','Eten',0,'g2',1,0,0),
          ('c3','Huis',0,'g2',2,0,0), ('c4','Weg',0,'g2',3,1,0), ('c5','Eten oud',0,'g2',4,0,0);
        INSERT INTO category_mapping VALUES ('c5','c2');
        INSERT INTO payees VALUES ('p1','Delhaize','c2',0,NULL), ('p2','Werkgever',NULL,0,NULL),
          ('p3','',NULL,0,'a2'), ('p4','Delhaize Gent',NULL,0,NULL);
        INSERT INTO payee_mapping VALUES ('p4','p1');
        INSERT INTO transactions VALUES
          ('t1',0,0,'a1','c1',250000,'p2','loon',20261101,NULL,1,0,1,NULL,1),
          ('t2',0,0,'a1','c5',-4520,'p4',NULL,20261103,NULL,2,0,1,NULL,0),
          ('t3',1,0,'a1',NULL,-10000,'p1','split',20261104,NULL,3,0,0,NULL,0),
          ('t4',0,1,'a1','c2',-6000,'p1',NULL,20261104,NULL,4,0,0,'t3',0),
          ('t5',0,1,'a1','c3',-4000,'p1',NULL,20261104,NULL,5,0,0,'t3',0),
          ('t6',0,0,'a1',NULL,-50000,'p3',NULL,20261105,'t7',6,0,1,NULL,0),
          ('t7',0,0,'a2',NULL,50000,'p3',NULL,20261105,'t6',7,0,1,NULL,0),
          ('t8',0,0,'a1','c2',-999,'p1',NULL,20261106,NULL,8,1,1,NULL,0);
        INSERT INTO zero_budgets VALUES ('202611-c2',202611,'c2',20000,1),
          ('202611-c3',202611,'c3',5000,0), ('202612-c2',202612,'c2',20000,1);
        INSERT INTO zero_budget_months VALUES ('2026-11', 3000);
        INSERT INTO notes VALUES ('c2','Alles voor de keuken');
        INSERT INTO rules VALUES
          ('r1','pre','[{"field":"imported_payee","op":"contains","value":"delhaize"}]',
           '[{"op":"set","field":"category","value":"c2"}]',0,'and'),
          ('r2','pre','[{"field":"date","op":"is","value":"2026-01-01"}]',
           '[{"op":"set","field":"category","value":"c2"}]',0,'and'),
          ('r3','pre','[{"field":"payee","op":"is","value":"p2"},{"field":"acct","op":"is","value":"a1"},{"field":"amount","op":"isapprox","value":-90000},{"field":"date","op":"isapprox","value":{"start":"2026-11-01","frequency":"monthly","interval":1}}]',
           '[{"op":"link-schedule","value":"s1"},{"op":"set","field":"category","value":"c3"}]',0,'and');
        INSERT INTO schedules VALUES ('s1','r3',1,0,1,0,'Huur');
        INSERT INTO schedules_next_date VALUES ('n1','s1',20261201,20261201,0);
        """
    )
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "db.sqlite"
        out = sqlite3.connect(target)
        con.backup(out)
        out.close()
        con.close()
        with zipfile.ZipFile(path, "w") as z:
            z.write(target, "db.sqlite")
            z.writestr("metadata.json", '{"id":"My-Finances-abc","budgetName":"Mijn financiën"}')
    return path.getvalue()


async def test_overnemen_uit_actual(client, admin, rt):
    headers, _ = admin
    r = await client.put(f"{B}/import/actual", content=_actual_zip(), headers=headers)
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["book"]["name"] == "Mijn financiën" and out["book"]["source"] == "actual"
    st = out["stats"]
    assert st["accounts"] == 2 and st["categories"] == 4 and st["payees"] == 3
    assert st["transactions"] == 7 and st["rules"] == 1 and st["rules_skipped"] == 2
    assert st["schedules"] == 1 and st["months"] == 3
    tb = f"{B}/books/{out['book']['id']}"
    acc = {
        a["name"]: a for a in (await client.get(f"{tb}/accounts", headers=headers)).json()["items"]
    }
    assert set(acc) == {"KBC Zicht", "Spaarboek"} and not acc["Spaarboek"]["on_budget"]
    assert acc["KBC Zicht"]["balance"] == 250000 - 4520 - 10000 - 50000
    assert acc["Spaarboek"]["balance"] == 50000
    nov = (await client.get(f"{tb}/months/2026-11", headers=headers)).json()
    cells = {c["name"]: c for g in nov["groups"] for c in g["categories"]}
    # Eten: 200 gebudgetteerd, -45,20 (via de samengevoegde categorie) en -60 uit de splitsing
    assert cells["Eten"]["activity"] == -4520 - 6000 and cells["Eten"]["budgeted"] == 20000
    assert cells["Eten"]["rollover"] and cells["Huis"]["activity"] == -4000
    assert nov["income"] == 250000 and nov["hold"] == 3000
    items = (
        await client.get(f"{tb}/transactions?account={acc['KBC Zicht']['id']}", headers=headers)
    ).json()["items"]
    by_notes = {i["notes"]: i for i in items}
    assert by_notes["split"]["is_parent"] and len(by_notes["split"]["splits"]) == 2
    transfer = next(i for i in items if i["transfer_account_id"])
    assert transfer["transfer_account_id"] == acc["Spaarboek"]["id"] and transfer["payee"] is None
    assert by_notes["loon"]["payee"] == "Werkgever"
    delhaize = next(i for i in items if i["amount"] == -4520)
    assert delhaize["payee"] == "Delhaize"  # samengevoegd
    sch = (await client.get(f"{tb}/schedules", headers=headers)).json()["items"]
    assert sch[0]["name"] == "Huur" and sch[0]["amount"] == -90000 and sch[0]["auto"]
    assert sch[0]["next_date"] == "2026-12-01" and sch[0]["unit"] == "month"
    rules = (await client.get(f"{tb}/rules", headers=headers)).json()["items"]
    assert rules[0]["conditions"] == [{"field": "payee", "op": "contains", "value": "delhaize"}]
    # Geen zip: nette fout
    r = await client.put(f"{B}/import/actual", content=b"geen zip", headers=headers)
    assert r.status_code == 422


async def test_leden_en_toegang(client, admin, settings, rt):
    headers, _ = admin
    book, *_ = await _setup(client, headers)
    body = {
        "email": "partner@example.com",
        "display_name": "Partner",
        "password": "lang-genoeg-123",
    }
    assert (await client.post("/api/v1/users", json=body, headers=headers)).status_code == 201
    r = await client.post(
        "/api/v1/auth/login", json={"email": body["email"], "password": body["password"]}
    )
    other = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert (await client.get(f"{B}/books/{book}/accounts", headers=other)).status_code == 404
    r = await client.put(
        f"{B}/books/{book}/members", json={"emails": ["partner@example.com"]}, headers=headers
    )
    assert r.status_code == 200 and r.json()["members"][0]["email"] == "partner@example.com"
    assert (await client.get(f"{B}/books/{book}/accounts", headers=other)).status_code == 200
    assert (await client.delete(f"{B}/books/{book}", headers=other)).status_code == 403
    assert (await client.delete(f"{B}/books/{book}", headers=headers)).status_code == 204


async def test_uit_is_weg(client, admin, rt):
    headers, _ = admin
    assert (await client.get(f"{B}/books", headers=headers)).status_code == 200
    r = await client.post("/api/v1/admin/plugins/budget/disable", headers=headers)
    assert r.status_code == 200, r.text
    assert (await client.get(f"{B}/books", headers=headers)).status_code == 404
