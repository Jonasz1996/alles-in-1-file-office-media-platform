"""De kennisbank van de assistent (app/assistent_kennis.py; de route en de notities staan in
tests/test_assistent.py): woorden, passages, BM25 en wie wat ziet."""

from __future__ import annotations

import json
from pathlib import Path

from app import assistent_kennis as k


def test_woorden_en_stemmer():
    # Meervoud en enkelvoud vinden elkaar
    for a, b in (
        ("bestanden", "bestand"),
        ("taken", "taak"),
        ("mappen", "map"),
        ("afspraken", "afspraak"),
        ("delen", "deel"),
        ("mogelijkheden", "mogelijkheid"),
        ("foto's", "foto"),
    ):
        assert k.words(a) == k.words(b), (a, b)
    # Stopwoorden, losse letters en accenten
    assert k.words("Hoe deel ik een map met Café-gasten?") == [
        k.stem("deel"),
        k.stem("map"),
        k.stem("cafe"),
        k.stem("gasten"),
    ]
    assert k.words("Waar stel ik dat in?") == []


def test_markdown_in_passages():
    md = (
        "# Handleiding voor jou\n\nInleiding met een [link](https://x.be/a) en `code`.\n\n"
        "## Delen\n\n| a | b |\n|---|---|\n| een | twee |\n\n"
        "## Lang\n\n" + "\n\n".join(f"Alinea {i} " + "woord " * 30 for i in range(12))
    )
    found = k.markdown(md, "bestand", "Handleiding", "all")
    titles = [p.titel for p in found]
    assert titles[0] == "Handleiding voor jou"
    assert "Handleiding voor jou: Delen" in titles
    first = found[0].tekst
    assert "link" in first and "https://" not in first and "`" not in first
    table = next(p for p in found if p.titel.endswith("Delen")).tekst
    assert "---" not in table and "|" not in table and "twee" in table
    long = [p for p in found if p.titel.endswith("Lang")]
    assert len(long) > 1 and all(len(p.tekst) <= k.MAX_PASSAGE for p in long)
    assert all(p.doc == "Handleiding voor jou" for p in found)


def _p(titel, tekst, bron="Handleiding", doc=""):
    return k.Passage(bron, titel, tekst, doc=doc or titel)


def test_bm25_titel_telt_en_een_document_hoogstens_twee_keer():
    corpus = k.Corpus.of(
        [
            _p("Iets delen", "Klik met de rechtermuisknop en kies Delen."),
            _p("Foto's", "Foto's staan in de tijdlijn. Je kan ze ook delen."),
            _p("Agenda", "Afspraken in je agenda."),
            *[_p(f"Delen deel {i}", "delen met een link", doc="Lang document") for i in range(4)],
        ]
    )
    found = k.search("delen", corpus, [], n=4)
    docs = [p.doc for _, p in found]
    assert docs.count("Lang document") == 2
    assert "Iets delen" in docs
    assert all(s > 0 for s, _ in found)
    assert k.search("agenda afspraak", corpus, [])[0][1].titel == "Agenda"
    assert k.search("de het een", corpus, []) == []
    assert k.search("onbekendwoord", corpus, []) == []


def _docs(tmp_path: Path) -> Path:
    d = tmp_path / "docs"
    (d / "handleiding").mkdir(parents=True)
    (d / "runbooks").mkdir()
    (d / "aan-de-slag.md").write_text("# Aan de slag\n\n## Inloggen\n\nMet je e-mailadres.\n")
    (d / "handleiding" / "tools.md").write_text("# Tools\n\nPdf samenvoegen in Tools.\n")
    (d / "beheer.md").write_text("# Beheer\n\nDe geheime poortinstellingen van de server.\n")
    (d / "runbooks" / "cluster.md").write_text("# Runbook cluster\n\nPoortinstellingen.\n")
    (d / "stappenplan.md").write_text("# Stappenplan\n\nPoortinstellingen in het plan.\n")
    return d


def test_wie_ziet_wat(tmp_path):
    uitleg = tmp_path / "uitleg.json"
    topic = {
        "title": "Zoeken",
        "what": "Zoeken in namen en inhoud.",
        "how": "Een index.",
        "where": "Beheer → Zoekindex.",
        "trouble": "Niets gevonden: herbouw de index.",
    }
    uitleg.write_text(json.dumps({"nl": {"zoeken": topic}, "en": {}}))
    corpora = k.static(_docs(tmp_path), uitleg)
    assert k.static(tmp_path / "docs", uitleg) is corpora  # één keer per proces
    user, admin = corpora["user"], corpora["admin"]
    sources = {p.bron for p in user.passages}
    assert sources == {"Handleiding", "Uitleg", "Plugin"}
    assert {p.bron for p in admin.passages} == sources | {"Documentatie"}
    # De documentatie en de instellingen van plugins alleen voor een beheerder; het stappenplan
    # nergens
    assert k.search("poortinstellingen", user, []) == []
    found = [p.titel for _, p in k.search("poortinstellingen", admin, [], n=10)]
    assert set(found) == {"Beheer", "Runbook cluster"}
    assert not any(p.titel.endswith(": instellingen") for p in user.passages)
    assert any(p.titel == "AI-assistent: instellingen" for p in admin.passages)
    # Geen waarde of geheim in de instellingen: alleen label en uitleg uit de catalogus
    settings = next(p for p in admin.passages if p.titel == "AI-assistent: instellingen")
    assert "Map met eigen notities" in settings.tekst
    # De uitleg in twee stukken
    titles = {p.titel for p in user.passages if p.bron == "Uitleg"}
    assert titles == {"Zoeken", "Zoeken: instellen en problemen"}
    # Een plugin: wat hij doet en waar hij staat
    weer = next(p for p in user.passages if p.plugin == "weer")
    assert "Te vinden in het menu" in weer.tekst


def test_notities_en_antwoord():
    reads = []

    def read():
        reads.append(1)
        return b"# Wifi\n\nHet wachtwoord van de gastenwifi hangt op de koelkast."

    notes = k.note_passages("f1", "b1", "wifi.md", read)
    assert k.note_passages("f1", "b1", "wifi.md", read) is notes and len(reads) == 1
    assert notes[0].bron == "Notitie" and notes[0].file_id == "f1" and notes[0].titel == "Wifi"
    assert k.is_note("Lijst.TXT", 10) and not k.is_note("foto.jpg", 10)
    assert not k.is_note("groot.md", k.MAX_NOTE_BYTES + 1)
    corpus = k.Corpus.of([_p("Delen", "Een map delen met een link.")])
    found = k.search("gastenwifi", corpus, notes)
    assert [p.file_id for _, p in found] == ["f1"]
    text = k.render("gastenwifi", found, set(), ("map-1", "1 bestand"), "Kennisbank", 2000)
    assert "[1] Notitie: Wifi (bestand f1)" in text and "koelkast" in text
    assert "Eigen notities: map Kennisbank (map-1), 1 bestand." in text
    text = k.render("xyz", [], set(), None, "Notities", 2000)
    assert text.startswith('Niets gevonden in de kennisbank voor "xyz"')
    assert "een map Notities in Mijn bestanden" in text
    # Een plugin met zijn stand; nooit langer dan gevraagd
    plugin = k.Passage("Plugin", "Weer", "Het weer. " * 200, plugin="weer").index()
    text = k.render("weer", [(1.0, plugin)], {"weer"}, None, "Kennisbank", 600)
    assert "[1] Plugin: Weer (staat aan)" in text and len(text) <= 600
    text = k.render("weer", [(1.0, plugin)], set(), None, "Kennisbank", 600)
    assert "(staat uit)" in text


def test_echte_documentatie_en_uitleg():
    """De echte docs/ uit de repository: de handleiding is er en de vragen vinden iets zinnigs."""
    docs = k.docs_dir()
    assert docs is not None and (docs / "aan-de-slag.md").is_file()
    corpus = k.static(docs, None)["user"]
    best = k.search("map delen link", corpus, [])[0][1]
    assert best.bron == "Handleiding" and "delen" in best.titel.lower()
    best = k.search("passkey vingerafdruk", corpus, [])[0][1]
    assert "passkey" in (best.titel + best.tekst).lower()


def _docker_match(path: str, pattern: str) -> bool:
    """Zoals .dockerignore (Go filepath.Match): een * gaat niet over een /."""
    import fnmatch

    a, b = path.split("/"), pattern.split("/")
    return len(a) == len(b) and all(fnmatch.fnmatchcase(x, y) for x, y in zip(a, b, strict=True))


def test_de_docs_gaan_mee_in_het_image():
    """In het image staat de app in /srv/app en de docs in /srv/docs (docs_dir: naast app/).
    .dockerignore laat van docs/ alleen de .md-bestanden door die de kennisbank leest."""
    import re

    root = Path(__file__).resolve().parents[2]
    docker = (root / "Dockerfile").read_text()
    assert re.search(r"^COPY api/app \./app$", docker, re.M)
    assert re.search(r"^COPY docs \./docs$", docker, re.M)
    rules = (root / ".dockerignore").read_text().split()
    allowed = [r[1:] for r in rules[rules.index("docs") + 1 :] if r.startswith("!docs/")]
    wanted = [f"docs/{m}" for m in k.MANUAL]
    wanted += ["docs/handleiding/tools.md", "docs/beheer.md", "docs/runbooks/cluster.md"]
    for path in wanted:
        assert (root / path).is_file(), path
        assert any(_docker_match(path, a) for a in allowed), path
    # Geen afbeeldingen en geen mappen per fase
    for path in ("docs/media/image1.png", "docs/fase-6/x3a.md"):
        assert not any(_docker_match(path, a) for a in allowed), path
