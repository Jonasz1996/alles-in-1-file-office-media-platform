"""De PDF-bewerkingen die de structuur van de PDF aanpassen (Stirling-achtig, 7-12): met pikepdf
(qpdf), in hetzelfde eigen proces als work.py. pypdfium2 kan geen wachtwoord zetten, geen
metadata schrijven en geen objecten weghalen; pikepdf wel.

- protect (user_password, owner_password, print, copy, modify, annotate, forms): een wachtwoord
  erop (AES-256) en/of rechten (afdrukken, kopiëren, wijzigen, opmerkingen, formulieren);
- metadata (title, author, subject, keywords, creator, producer): wijzigen; None = laten zoals
  het is, "" = weghalen; ook in de XMP;
- repair: openen met herstel en opnieuw schrijven (qpdf herbouwt de xref); lukt dat niet, dan de
  pagina's via pdfium naar een nieuw document;
- sanitize (js, files, links, xmp): JavaScript, bijlagen, links en/of metadata eruit;
- remove_annots (forms): alle opmerkingen weg (forms true: ook de formuliervelden);
- overlay (mode over | under, repeat cycle | first | once): de pagina's van de tweede PDF over
  (of onder) die van de eerste, bijv. briefpapier;
- single_page: alle pagina's onder elkaar op één lange pagina;
- split_size (max_mb): in delen van hooguit zoveel MB;
- attach (names): de andere bronnen als bijlage in de eerste PDF (names: de bestandsnamen, de
  route vult ze in);
- attachments: de bijlagen eruit halen (elk een eigen bestand);
- bookmarks (toc: [{title, level, page}]): de bladwijzers vervangen (een lege lijst: alle weg).
"""

from __future__ import annotations

import io
from pathlib import Path

MAX_TEXT = 1000
MAX_PASSWORD = 128
# Acrobat en de meeste lezers: hooguit 200 inch (14.400 pt) per zijde
MAX_SIDE = 14_400.0


def _fail(code: str):
    from app.pdftools.work import Fail

    return Fail(code)


def _open(path: str, password: str | None = None):
    import pikepdf

    from app.pdftools.work import MAX_PAGES

    if password is not None and not isinstance(password, str):
        raise ValueError("password")
    try:
        pdf = pikepdf.open(path, password=password or "", attempt_recovery=True)
    except pikepdf.PasswordError:
        raise _fail("pdf_password") from None
    except (pikepdf.PdfError, OSError):
        raise _fail("pdf_unreadable") from None
    if len(pdf.pages) > MAX_PAGES:
        pdf.close()
        raise _fail("pdf_too_many")
    return pdf


def _text(opts: dict, key: str) -> str | None:
    v = opts.get(key)
    if v is None:
        return None
    if not isinstance(v, str) or len(v) > MAX_TEXT:
        raise ValueError(key)
    return v


def _flag(opts: dict, key: str, default: bool) -> bool:
    v = opts.get(key, default)
    if not isinstance(v, bool):
        raise ValueError(key)
    return v


def _save(pdf, target: Path, **kw) -> None:
    pdf.save(target, **kw)
    pdf.close()


def op_protect(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    import pikepdf

    user = _text(opts, "user_password") or ""
    owner = _text(opts, "owner_password") or ""
    if len(user) > MAX_PASSWORD or len(owner) > MAX_PASSWORD:
        raise ValueError("password")
    perms = {k: _flag(opts, k, True) for k in ("print", "copy", "modify", "annotate", "forms")}
    if not user and not owner:
        raise ValueError("geen wachtwoord")
    pdf = _open(sources[0], opts.get("password"))
    allow = pikepdf.Permissions(
        accessibility=True,
        extract=perms["copy"],
        modify_annotation=perms["annotate"],
        modify_assembly=perms["modify"],
        modify_form=perms["forms"],
        modify_other=perms["modify"],
        print_lowres=perms["print"],
        print_highres=perms["print"],
    )
    target = out / "out.pdf"
    # Zonder eigenaarswachtwoord: een willekeurig (anders kan iedereen de rechten eraf halen)
    if not owner:
        import secrets

        owner = secrets.token_urlsafe(24)
    _save(pdf, target, encryption=pikepdf.Encryption(user=user, owner=owner, R=6, allow=allow))
    return [(target, "")]


# docinfo-sleutel -> XMP-sleutel
META = {
    "title": ("/Title", "dc:title"),
    "author": ("/Author", "dc:creator"),
    "subject": ("/Subject", "dc:description"),
    "keywords": ("/Keywords", "pdf:Keywords"),
    "creator": ("/Creator", "xmp:CreatorTool"),
    "producer": ("/Producer", "pdf:Producer"),
}


def op_metadata(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    import pikepdf

    changes = {k: _text(opts, k) for k in META}
    pdf = _open(sources[0], opts.get("password"))
    has_xmp = "/Metadata" in pdf.Root
    for key, value in changes.items():
        if value is None:
            continue
        info_key, xmp_key = META[key]
        if value:
            pdf.docinfo[info_key] = pikepdf.String(value)
        elif info_key in pdf.docinfo:
            del pdf.docinfo[info_key]
    if has_xmp:
        # De XMP volgt de docinfo (anders tonen sommige lezers de oude titel)
        with pdf.open_metadata(set_pikepdf_as_editor=False) as meta:
            for key, value in changes.items():
                if value is None:
                    continue
                xmp_key = META[key][1]
                if value:
                    meta[xmp_key] = [value] if xmp_key == "dc:creator" else value
                elif xmp_key in meta:
                    del meta[xmp_key]
    target = out / "out.pdf"
    _save(pdf, target)
    return [(target, "")]


def op_repair(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    target = out / "out.pdf"
    try:
        pdf = _open(sources[0], opts.get("password"))
        _save(pdf, target, fix_metadata_version=True)
        return [(target, "")]
    except Exception as e:  # noqa: BLE001 - dan via pdfium
        if getattr(e, "code", "") == "pdf_password":
            raise
    from app.pdftools import work

    src = work._open(sources[0], opts.get("password"))
    dest = work._new()
    dest.import_pages(src)
    work._save(dest, target)
    return [(target, "")]


def _annots(page) -> list:
    return list(page.obj.get("/Annots") or [])


def _strip_js_action(obj) -> None:
    """Een /A of /AA met JavaScript weg uit een woordenboek (pagina, annotatie, veld)."""
    import pikepdf

    if "/AA" in obj:
        del obj["/AA"]
    action = obj.get("/A")
    if isinstance(action, pikepdf.Dictionary) and action.get("/S") == pikepdf.Name.JavaScript:
        del obj["/A"]


def op_sanitize(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    import pikepdf

    js = _flag(opts, "js", True)
    files = _flag(opts, "files", True)
    links = _flag(opts, "links", False)
    xmp = _flag(opts, "xmp", False)
    if not (js or files or links or xmp):
        raise ValueError("niets gekozen")
    pdf = _open(sources[0], opts.get("password"))
    root = pdf.Root
    names = root.get("/Names")
    if js:
        if isinstance(names, pikepdf.Dictionary) and "/JavaScript" in names:
            del names["/JavaScript"]
        if "/OpenAction" in root:
            action = root.OpenAction
            if (
                isinstance(action, pikepdf.Dictionary)
                and action.get("/S") == pikepdf.Name.JavaScript
            ):
                del root["/OpenAction"]
        if "/AA" in root:
            del root["/AA"]
        acro = root.get("/AcroForm")
        for field in (acro.get("/Fields") or []) if isinstance(acro, pikepdf.Dictionary) else []:
            if isinstance(field, pikepdf.Dictionary):
                _strip_js_action(field)
    if files:
        if isinstance(names, pikepdf.Dictionary) and "/EmbeddedFiles" in names:
            del names["/EmbeddedFiles"]
        if "/AF" in root:
            del root["/AF"]
    if xmp:
        if "/Metadata" in root:
            del root["/Metadata"]
        for key in list(pdf.docinfo.keys()):
            del pdf.docinfo[key]
    for page in pdf.pages:
        if js:
            _strip_js_action(page.obj)
        keep = []
        changed = False
        for annot in _annots(page):
            kind = annot.get("/Subtype") if isinstance(annot, pikepdf.Dictionary) else None
            if files and kind == pikepdf.Name.FileAttachment:
                changed = True
                continue
            if links and kind == pikepdf.Name.Link:
                changed = True
                continue
            if js and isinstance(annot, pikepdf.Dictionary):
                _strip_js_action(annot)
            keep.append(annot)
        if changed:
            page.obj.Annots = pdf.make_indirect(pikepdf.Array(keep))
    target = out / "out.pdf"
    _save(pdf, target)
    return [(target, "")]


def op_remove_annots(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    import pikepdf

    forms = _flag(opts, "forms", False)
    pdf = _open(sources[0], opts.get("password"))
    for page in pdf.pages:
        if "/Annots" not in page.obj:
            continue
        keep = [
            a
            for a in _annots(page)
            if not forms
            and isinstance(a, pikepdf.Dictionary)
            and a.get("/Subtype") == pikepdf.Name.Widget
        ]
        if keep:
            page.obj.Annots = pdf.make_indirect(pikepdf.Array(keep))
        else:
            del page.obj["/Annots"]
    if forms and "/AcroForm" in pdf.Root:
        del pdf.Root["/AcroForm"]
    target = out / "out.pdf"
    _save(pdf, target)
    return [(target, "")]


def op_overlay(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    if len(sources) != 2:
        raise ValueError("twee PDF's")
    mode = opts.get("mode", "over")
    repeat = opts.get("repeat", "cycle")
    if mode not in ("over", "under") or repeat not in ("cycle", "first", "once"):
        raise ValueError("mode")
    base = _open(sources[0], opts.get("password"))
    layer = _open(sources[1])
    count = len(layer.pages)
    if not count:
        raise _fail("pdf_pages")
    for i, page in enumerate(base.pages):
        if repeat == "cycle":
            j = i % count
        elif repeat == "first":
            j = 0
        else:
            if i >= count:
                break
            j = i
        if mode == "over":
            page.add_overlay(layer.pages[j])
        else:
            page.add_underlay(layer.pages[j])
    target = out / "out.pdf"
    _save(base, target)
    layer.close()
    return [(target, "")]


def op_single_page(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    import pikepdf

    src = _open(sources[0], opts.get("password"))
    sizes = []
    for page in src.pages:
        box = page.trimbox if "/TrimBox" in page.obj else page.mediabox
        w, h = float(box[2]) - float(box[0]), float(box[3]) - float(box[1])
        if int(page.obj.get("/Rotate", 0)) % 180:
            w, h = h, w
        sizes.append((w, h))
    width = max(w for w, _ in sizes)
    height = sum(h for _, h in sizes)
    scale = min(1.0, MAX_SIDE / height, MAX_SIDE / width)
    dest = pikepdf.new()
    sheet = dest.add_blank_page(page_size=(width * scale, height * scale))
    y = height * scale
    for page, (w, h) in zip(src.pages, sizes, strict=True):
        y -= h * scale
        x = (width - w) * scale / 2
        sheet.add_overlay(page, pikepdf.Rectangle(x, y, x + w * scale, y + h * scale))
    target = out / "out.pdf"
    _save(dest, target)
    src.close()
    return [(target, "")]


def _size(pdf) -> int:
    buf = io.BytesIO()
    pdf.save(buf)
    return buf.tell()


def op_split_size(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """Delen van hooguit max_mb (een pagina die alleen al groter is, wordt een eigen deel).
    Meten = het deel opslaan in het geheugen; dat gebeurt na elke pagina (hooguit MAX_PAGES)."""
    import pikepdf

    max_mb = opts.get("max_mb", 10)
    if isinstance(max_mb, bool) or not isinstance(max_mb, int | float) or not 0.1 <= max_mb <= 500:
        raise ValueError("max_mb")
    limit = int(max_mb * 1024 * 1024)
    src = _open(sources[0], opts.get("password"))
    count = len(src.pages)
    groups: list[list[int]] = []
    if _size(src) <= limit:
        groups = [list(range(count))]
    else:
        current: list[int] = []
        part = pikepdf.new()
        for i in range(count):
            part.pages.append(src.pages[i])
            if current and _size(part) > limit:
                groups.append(current)
                part.close()
                part = pikepdf.new()
                part.pages.append(src.pages[i])
                current = []
            current.append(i)
        groups.append(current)
        part.close()
    files = []
    for k, group in enumerate(groups, 1):
        dest = pikepdf.new()
        for i in group:
            dest.pages.append(src.pages[i])
        target = out / f"deel-{k}.pdf"
        _save(dest, target)
        first, last = group[0] + 1, group[-1] + 1
        files.append((target, f"p{first}" if first == last else f"p{first}-{last}"))
    src.close()
    return files


MAX_ATTACH = 50
MAX_TOC = 1000
MAX_LEVEL = 6


def _file_name(name: object, fallback: str) -> str:
    """Een veilige bestandsnaam (zonder map, zonder stuurtekens), hooguit 200 tekens."""
    if not isinstance(name, str):
        return fallback
    name = name.replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(ch for ch in name if ch.isprintable()).strip().strip(".")
    return name[:200] or fallback


def op_attach(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    import pikepdf

    names = opts.get("names") or []
    if len(sources) < 2 or len(sources) > MAX_ATTACH + 1 or not isinstance(names, list):
        raise ValueError("bijlagen")
    pdf = _open(sources[0], opts.get("password"))
    used: set[str] = set(pdf.attachments.keys())
    for i, path in enumerate(sources[1:], 1):
        name = _file_name(names[i] if i < len(names) else None, f"bijlage-{i}")
        base, dot, ext = name.rpartition(".")
        k = 2
        while name in used:  # dezelfde naam twee keer: (2), (3), ...
            name = f"{base} ({k}).{ext}" if dot else f"{ext} ({k})"
            k += 1
        used.add(name)
        data = Path(path).read_bytes()
        pdf.attachments[name] = pikepdf.AttachedFileSpec(pdf, data, filename=name)
    target = out / "out.pdf"
    _save(pdf, target)
    return [(target, "")]


def op_attachments(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    pdf = _open(sources[0], opts.get("password"))
    files = []
    for k, (key, spec) in enumerate(pdf.attachments.items(), 1):
        if k > MAX_ATTACH * 4:
            break
        name = _file_name(getattr(spec, "filename", None) or key, f"bijlage-{k}")
        stem, dot, ext = name.rpartition(".")
        if not dot or not ext.isalnum() or len(ext) > 10:
            stem, ext = name, "bin"
        target = out / f"bijlage-{k}.{ext.lower()}"
        target.write_bytes(spec.get_file().read_bytes())
        files.append((target, stem))
    pdf.close()
    if not files:
        raise _fail("pdf_no_attachments")
    return files


def op_bookmarks(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    import pikepdf

    toc = opts.get("toc")
    if not isinstance(toc, list) or len(toc) > MAX_TOC:
        raise ValueError("toc")
    pdf = _open(sources[0], opts.get("password"))
    count = len(pdf.pages)
    items: list[tuple[int, str, int]] = []
    previous = 0
    for entry in toc:
        if not isinstance(entry, dict):
            raise ValueError("toc")
        title, level, page = entry.get("title"), entry.get("level", 1), entry.get("page", 1)
        if not isinstance(title, str) or not title.strip() or len(title) > 500:
            raise ValueError("title")
        if isinstance(level, bool) or not isinstance(level, int) or not 1 <= level <= MAX_LEVEL:
            raise ValueError("level")
        if level > previous + 1:  # een niveau overslaan kan niet
            raise ValueError("level")
        if isinstance(page, bool) or not isinstance(page, int) or not 1 <= page <= count:
            pdf.close()
            raise _fail("pdf_pages")
        items.append((level, title.strip(), page - 1))
        previous = level
    with pdf.open_outline() as outline:
        outline.root.clear()
        stack: list[list] = [outline.root]
        for level, title, index in items:
            item = pikepdf.OutlineItem(title, index)
            del stack[level:]
            stack[level - 1].append(item)
            stack.append(item.children)
    target = out / "out.pdf"
    _save(pdf, target)
    return [(target, "")]


def op_remove_images(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """Alle afbeeldingen eruit (Stirling "afbeeldingen verwijderen"): de Do-opdrachten naar een
    beeld-XObject en ingebedde beelden (BI/ID/EI) gaan uit de inhoud van elke pagina (en van
    formulieren erin); de tekst en de vormen blijven."""
    import pikepdf

    pdf = _open(sources[0], opts.get("password"))
    removed = 0

    def images_of(resources) -> set[str]:
        names: set[str] = set()
        xobjects = resources.get("/XObject") if resources is not None else None
        if xobjects is None:
            return names
        for key, obj in xobjects.items():
            if obj.get("/Subtype") == "/Image":
                names.add(str(key))
        return names

    def clean(holder, resources, depth=0) -> None:
        nonlocal removed
        if depth > 5:
            return
        names = images_of(resources)
        ops = pikepdf.parse_content_stream(holder)
        kept = []
        for operands, operator in ops:
            op = str(operator)
            if op == "INLINE IMAGE":
                removed += 1
                continue
            if op == "Do" and operands and str(operands[0]) in names:
                removed += 1
                continue
            kept.append((operands, operator))
        data = pikepdf.unparse_content_stream(kept)
        if isinstance(holder, pikepdf.Page):
            holder.obj.Contents = pdf.make_stream(data)
        else:
            holder.write(data)
        xobjects = resources.get("/XObject") if resources is not None else None
        if xobjects is not None:
            for key in list(xobjects.keys()):
                obj = xobjects[key]
                if obj.get("/Subtype") == "/Form":
                    clean(obj, obj.get("/Resources"), depth + 1)
                elif str(key) in names:
                    del xobjects[key]

    for page in pdf.pages:
        clean(page, page.obj.get("/Resources"))
    if not removed:
        pdf.close()
        raise _fail("pdf_no_images")
    target = out / "out.pdf"
    _save(pdf, target)
    return [(target, "")]


def _js_text(obj) -> str:
    import pikepdf

    js = obj.get("/JS")
    if isinstance(js, pikepdf.Stream):
        return js.read_bytes().decode("latin-1", "replace")
    return str(js) if js is not None else ""


def op_javascript(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """Alle JavaScript in de PDF als tekst (Stirling "JavaScript tonen"): van het document
    (Names/JavaScript), het openen (OpenAction), de pagina's (AA) en de knoppen/links."""
    import pikepdf

    pdf = _open(sources[0], opts.get("password"))
    found: list[tuple[str, str]] = []

    def action(where: str, act) -> None:
        for _ in range(20):  # een keten van Next-acties
            if not isinstance(act, pikepdf.Dictionary):
                return
            if act.get("/S") == "/JavaScript":
                found.append((where, _js_text(act)))
            act = act.get("/Next")

    names = pdf.Root.get("/Names")
    tree = names.get("/JavaScript") if names is not None else None
    if tree is not None:
        for name, act in pikepdf.NameTree(tree).items():
            action(f"Document: {name}", act)
    action("Bij openen", pdf.Root.get("/OpenAction"))
    aa = pdf.Root.get("/AA")
    if isinstance(aa, pikepdf.Dictionary):
        for key, act in aa.items():
            action(f"Document {key}", act)
    for n, page in enumerate(pdf.pages, 1):
        page_aa = page.obj.get("/AA")
        if isinstance(page_aa, pikepdf.Dictionary):
            for key, act in page_aa.items():
                action(f"Pagina {n} {key}", act)
        for annot in _annots(page):
            label = str(annot.get("/T", annot.get("/Subtype", "")))
            action(f"Pagina {n}, {label}", annot.get("/A"))
            annot_aa = annot.get("/AA")
            if isinstance(annot_aa, pikepdf.Dictionary):
                for key, act in annot_aa.items():
                    action(f"Pagina {n}, {label} {key}", act)
    pdf.close()
    target = out / "out.txt"
    if found:
        text = "\n\n".join(f"// {where}\n{code}" for where, code in found)
    else:
        text = "Geen JavaScript gevonden in deze PDF.\n"
    target.write_text(text, encoding="utf-8")
    return [(target, "")]


OPS = {
    "remove_images": op_remove_images,
    "javascript": op_javascript,
    "attach": op_attach,
    "attachments": op_attachments,
    "bookmarks": op_bookmarks,
    "protect": op_protect,
    "metadata": op_metadata,
    "repair": op_repair,
    "sanitize": op_sanitize,
    "remove_annots": op_remove_annots,
    "overlay": op_overlay,
    "single_page": op_single_page,
    "split_size": op_split_size,
}
