"""Het werk van Ondertekenen (plugin ondertekenen, docs/ondertekenen.md) in een eigen proces, net
als app/pdftools/work.py: een kapotte of kwaadaardige PDF laat hooguit dit proces vallen, niet de
server. Met pyHanko (PAdES) en Pillow, pas hier geïmporteerd.

    python -m app.ondertekenen.work < verzoek.json > antwoord.json

Een plaats op een pagina is {page (vanaf 1), x, y, w, h} in delen van 0 tot 1 van de pagina zoals
je ze ziet (linksboven = 0, 0). Een gedraaide pagina (/Rotate) telt zoals de viewer haar toont: de
afbeelding staat er rechtop.

Verzoeken (veld "op"):
- stamp {source, out, image, places}: de afbeelding (PNG) op die plaatsen, als incrementele
  update, zodat handtekeningen die er al in staan geldig blijven → {}
- prepare {source, out, cert, algorithms, place?, image?, lines, reason, location, chain_cache?}:
  een nieuw handtekeningveld (zichtbaar met de afbeelding en de regels tekst, of onzichtbaar) en
  wat de kaart moet ondertekenen (de hash van de signed attributes, PAdES) →
  {hash, hash_function, md, signed_attrs, document_digest, region, chain, signer}
- finish {prepared, out, cert, chain, md, signed_attrs, document_digest, region, signature,
  tsa_url?}: de handtekening (CMS) in de PDF; met een tijdstempeldienst PAdES-B-T, anders B-B →
  {timestamp, tsa_error?}
- verify {source}: de handtekeningen die in een PDF staan → {signatures: [...]}
Een verwachte fout: {"error": code} (de codes staan in app/routers/ondertekenen.py).
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import io
import json
import re
import resource
import sys
import uuid
from pathlib import Path
from typing import Any

MAX_PLACES = 50
# Plaats voor de CMS in de PDF: handtekening, certificaten (met de keten) en de tijdstempel
RESERVED = 32768
CHAIN_DEPTH = 4
FETCH_TIMEOUT = 8.0
MAX_CERT_BYTES = 64 * 1024
TSA_TIMEOUT = 15.0
# Zoals Web eID ze noemt
HASH_NAMES = {"sha256": "SHA-256", "sha384": "SHA-384", "sha512": "SHA-512"}


# "Jan Peeters (Signature)": zo heet het ondertekencertificaat op de eID
SIGNATURE_SUFFIX = re.compile(r"\s*\((signature|handtekening|signing)\)\s*$", re.I)


def _read(path: str) -> bytes:
    with open(path, "rb") as f:
        return f.read()


def _write(path: str, data: bytes) -> None:
    with open(path, "wb") as f:
        f.write(data)


class Fail(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def unb64(text: Any) -> bytes:
    if not isinstance(text, str) or not text:
        raise Fail("invalid_input")
    try:
        return base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError):
        raise Fail("invalid_input") from None


# --- de PDF ---------------------------------------------------------------------------------


def _writer(source: str):
    from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter

    data = _read(source)
    if not data.lstrip()[:5].startswith(b"%PDF"):
        raise Fail("pdf_unreadable")
    try:
        w = IncrementalPdfFileWriter(io.BytesIO(data), strict=False)
    except Exception:  # pyHanko gooit van alles bij een kapotte PDF
        raise Fail("pdf_unreadable") from None
    if w.prev.encrypted:
        raise Fail("pdf_encrypted")
    return w


def _page_count(w) -> int:
    try:
        return int(w.prev.root["/Pages"]["/Count"])
    except Exception:
        raise Fail("pdf_unreadable") from None


def _inherited(page, key: str):
    node = page
    for _ in range(64):
        if key in node:
            return node[key]
        try:
            node = node["/Parent"]
        except KeyError:
            return None
    return None


def _geometry(w, page_ix: int) -> tuple[float, float, float, float, int]:
    """(llx, lly, urx, ury, rotate) van de pagina: de CropBox (anders de MediaBox)."""
    try:
        page = w.prev.find_page_for_modification(page_ix)[0].get_object()
        box = _inherited(page, "/CropBox") or _inherited(page, "/MediaBox")
        xs = [float(v) for v in box]
        rotate = int(_inherited(page, "/Rotate") or 0) % 360
    except Fail:
        raise
    except Exception:
        raise Fail("pdf_unreadable") from None
    if len(xs) != 4:
        raise Fail("pdf_unreadable")
    llx, urx = sorted((xs[0], xs[2]))
    lly, ury = sorted((xs[1], xs[3]))
    if urx - llx < 1 or ury - lly < 1:
        raise Fail("pdf_unreadable")
    return llx, lly, urx, ury, rotate if rotate in (0, 90, 180, 270) else 0


def _clamp(v: Any, low: float, high: float) -> float:
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise Fail("invalid_input") from None
    if f != f:  # NaN
        raise Fail("invalid_input")
    return max(low, min(high, f))


def _places(raw: Any, pages: int) -> list[dict[str, float]]:
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_PLACES:
        raise Fail("invalid_input")
    out = []
    for p in raw:
        if not isinstance(p, dict):
            raise Fail("invalid_input")
        page = int(_clamp(p.get("page"), 1, 10**6))
        if page > pages:
            raise Fail("invalid_page")
        x = _clamp(p.get("x"), 0, 0.995)
        y = _clamp(p.get("y"), 0, 0.995)
        w = _clamp(p.get("w"), 0.005, 1 - x)
        h = _clamp(p.get("h"), 0.005, 1 - y)
        out.append({"page": page, "x": x, "y": y, "w": w, "h": h})
    return out


def user_rect(
    geom: tuple[float, float, float, float, int], place: dict[str, float]
) -> tuple[tuple[float, float, float, float], float, float]:
    """De plaats (zoals je de pagina ziet) als rechthoek in de ruimte van de pagina (de PDF telt van
    linksonder, voor het draaien), met de breedte en hoogte zoals je ze ziet (in punten)."""
    llx, lly, urx, ury, rot = geom
    width, height = urx - llx, ury - lly
    shown_w, shown_h = (height, width) if rot in (90, 270) else (width, height)
    dx0, dy0 = place["x"] * shown_w, place["y"] * shown_h
    dx1, dy1 = dx0 + place["w"] * shown_w, dy0 + place["h"] * shown_h

    def to_user(dx: float, dy: float) -> tuple[float, float]:
        if rot == 90:
            return llx + dy, lly + dx
        if rot == 180:
            return urx - dx, lly + dy
        if rot == 270:
            return urx - dy, ury - dx
        return llx + dx, ury - dy

    (ax, ay), (bx, by) = to_user(dx0, dy0), to_user(dx1, dy1)
    rect = (min(ax, bx), min(ay, by), max(ax, bx), max(ay, by))
    return rect, dx1 - dx0, dy1 - dy0


def placement_matrix(
    rot: int, rect: tuple[float, float, float, float], shown_w: float, shown_h: float
) -> tuple[float, ...]:
    """De cm die een inhoud van shown_w × shown_h (rechtop zoals je hem ziet) in rect zet, zodat
    hij na het draaien van de pagina rechtop staat."""
    x0, y0 = rect[0], rect[1]
    if rot == 90:
        return (0, 1, -1, 0, x0 + shown_h, y0)
    if rot == 180:
        return (-1, 0, 0, -1, x0 + shown_w, y0 + shown_h)
    if rot == 270:
        return (0, -1, 1, 0, x0, y0 + shown_w)
    return (1, 0, 0, 1, x0, y0)


def _image(path: str):
    from PIL import Image

    Image.MAX_IMAGE_PIXELS = 40_000_000
    try:
        with Image.open(path) as im:
            if im.format != "PNG":
                raise Fail("image_invalid")
            im.load()
            img = im.convert("RGBA") if im.mode not in ("RGBA", "LA", "L", "RGB") else im.copy()
    except Fail:
        raise
    except Exception:
        raise Fail("image_invalid") from None
    return img


def _ensure_contents(w, ix: int) -> None:
    """Een lege pagina zonder /Contents krijgt een lege inhoud (pyHanko voegt alleen toe aan
    wat er is)."""
    from pyhanko.pdf_utils import generic
    from pyhanko.pdf_utils.generic import pdf_name

    ref = w.find_page_for_modification(ix)[0]
    page = ref.get_object()
    if "/Contents" not in page:
        page[pdf_name("/Contents")] = w.add_object(generic.StreamObject(stream_data=b""))
        w.mark_update(ref)


def _num(v: float) -> bytes:
    return (b"%.4f" % v).rstrip(b"0").rstrip(b".") or b"0"


async def stamp(req: dict) -> dict:
    """De afbeelding op de pagina's (geen digitale handtekening: alleen wat je ziet)."""
    from pyhanko.pdf_utils import generic, layout
    from pyhanko.pdf_utils.generic import pdf_name
    from pyhanko.pdf_utils.images import PdfImage
    from pyhanko.stamp import StaticStampStyle

    w = _writer(req["source"])
    places = _places(req.get("places"), _page_count(w))
    image = PdfImage(_image(req["image"]))
    style = StaticStampStyle(
        background=image,
        background_opacity=1.0,
        border_width=0,
        background_layout=layout.SimpleBoxLayoutRule(
            x_align=layout.AxisAlignment.ALIGN_MID,
            y_align=layout.AxisAlignment.ALIGN_MID,
            margins=layout.Margins(),
        ),
    )
    try:
        for p in places:
            ix = p["page"] - 1
            geom = _geometry(w, ix)
            rect, shown_w, shown_h = user_rect(geom, p)
            box = layout.BoxConstraints(width=shown_w, height=shown_h)
            ref = style.create_stamp(w, box, {}).register()
            name = "/Handtekening" + uuid.uuid4().hex[:12]
            cm = b" ".join(_num(v) for v in placement_matrix(geom[4], rect, shown_w, shown_h))
            paint = b"q " + cm + b" cm " + name.encode() + b" Do Q"
            resources = generic.DictionaryObject(
                {pdf_name("/XObject"): generic.DictionaryObject({pdf_name(name): ref})}
            )
            _ensure_contents(w, ix)
            # De bestaande inhoud in q/Q, zodat een open transformatie ons niet verschuift
            for data, extra in ((b"q", {"prepend": True}), (b"Q", {})):
                w.add_stream_to_page(
                    ix, w.add_object(generic.StreamObject(stream_data=data)), **extra
                )
            w.add_stream_to_page(
                ix, w.add_object(generic.StreamObject(stream_data=paint)), resources
            )
        out = io.BytesIO()
        w.write(out)
    except Fail:
        raise
    except Exception:
        raise Fail("pdf_unreadable") from None
    _write(req["out"], out.getvalue())
    return {}


# --- certificaten ---------------------------------------------------------------------------


def _load_cert(der: bytes):
    from asn1crypto import x509 as ax
    from cryptography import x509 as cx

    try:
        ccert = cx.load_der_x509_certificate(der)
        acert = ax.Certificate.load(der)
        _ = acert.subject.native, acert.public_key.native
    except Exception:
        raise Fail("eid_certificate") from None
    return acert, ccert


def signer_name(ccert) -> str:
    """De naam voor "ondertekend door": de CN zonder "(Signature)" (zo staat het op de eID),
    anders voornaam en naam."""
    from cryptography.x509.oid import NameOID

    def get(oid) -> str:
        vals = ccert.subject.get_attributes_for_oid(oid)
        return str(vals[0].value).strip() if vals else ""

    cn = SIGNATURE_SUFFIX.sub("", get(NameOID.COMMON_NAME))
    name = cn.strip() or f"{get(NameOID.GIVEN_NAME)} {get(NameOID.SURNAME)}".strip()
    return name[:200] or "?"


def choose_hash(key, algorithms: Any) -> str:
    """Welke hash de kaart gebruikt: wat bij de sleutel past en wat Web eID zegt te kunnen."""
    from cryptography.hazmat.primitives.asymmetric import ec, rsa

    if isinstance(key, rsa.RSAPublicKey):
        crypto, pad, prefs = "RSA", "PKCS1.5", ["sha256", "sha384", "sha512"]
    elif isinstance(key, ec.EllipticCurvePublicKey):
        crypto, pad = "ECC", "NONE"
        size = key.curve.key_size
        prefs = (
            ["sha256", "sha384", "sha512"]
            if size <= 256
            else ["sha384", "sha512", "sha256"]
            if size <= 384
            else ["sha512", "sha384", "sha256"]
        )
    else:
        raise Fail("eid_unsupported")
    supported = set()
    for a in algorithms if isinstance(algorithms, list) else []:
        if isinstance(a, dict):
            supported.add(
                tuple(str(a.get(k)) for k in ("cryptoAlgorithm", "hashFunction", "paddingScheme"))
            )
    for md in prefs:
        if not supported or (crypto, HASH_NAMES[md], pad) in supported:
            return md
    raise Fail("eid_unsupported")


def _mechanism(key, md: str):
    from asn1crypto import algos
    from cryptography.hazmat.primitives.asymmetric import ec, rsa

    if isinstance(key, rsa.RSAPublicKey):
        return algos.SignedDigestAlgorithm({"algorithm": "rsassa_pkcs1v15"})
    if isinstance(key, ec.EllipticCurvePublicKey):
        return algos.SignedDigestAlgorithm({"algorithm": f"{md}_ecdsa"})
    raise Fail("eid_unsupported")


def signature_der(key, md: str, data: bytes, raw: bytes) -> bytes:
    """De handtekening van de kaart, nagekeken tegen het certificaat. ECDSA komt van een kaart
    meestal als r||s (zoals PKCS#11 hem geeft); in CMS moet hij DER zijn."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa, utils

    algo = {"sha256": hashes.SHA256, "sha384": hashes.SHA384, "sha512": hashes.SHA512}[md]()
    if isinstance(key, rsa.RSAPublicKey):
        try:
            key.verify(raw, data, padding.PKCS1v15(), algo)
        except (InvalidSignature, ValueError):
            raise Fail("eid_signature_invalid") from None
        return raw
    if isinstance(key, ec.EllipticCurvePublicKey):
        n = (key.curve.key_size + 7) // 8
        candidates = []
        if len(raw) == 2 * n:
            r, s = int.from_bytes(raw[:n], "big"), int.from_bytes(raw[n:], "big")
            candidates.append(utils.encode_dss_signature(r, s))
        candidates.append(raw)
        for c in candidates:
            try:
                key.verify(c, data, ec.ECDSA(algo))
                return c
            except (InvalidSignature, ValueError):
                continue
        raise Fail("eid_signature_invalid")
    raise Fail("eid_unsupported")


def _public_url(url: str) -> bool:
    """Alleen een adres op het internet (geen LAN of localhost): de URL komt uit een certificaat
    dat de browser stuurde."""
    import ipaddress
    import socket
    from urllib.parse import urlsplit

    u = urlsplit(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        return False
    try:
        infos = socket.getaddrinfo(u.hostname, u.port or (443 if u.scheme == "https" else 80))
    except (OSError, UnicodeError):
        return False
    try:
        return bool(infos) and all(ipaddress.ip_address(i[4][0]).is_global for i in infos)
    except ValueError:
        return False


def _fetch_issuer(url: str, cache: Path | None) -> bytes | None:
    import httpx

    key = hashlib.sha256(url.encode()).hexdigest()
    if cache is not None:
        hit = cache / f"{key}.der"
        if hit.is_file():
            return hit.read_bytes()
    if not _public_url(url):
        return None
    try:
        with httpx.Client(timeout=FETCH_TIMEOUT, follow_redirects=False) as client:
            r = client.get(url)
    except httpx.HTTPError:
        return None
    if r.status_code != 200 or len(r.content) > MAX_CERT_BYTES:
        return None
    return r.content


def _issuer_der(raw: bytes) -> bytes | None:
    from cryptography import x509 as cx
    from cryptography.hazmat.primitives import serialization

    try:
        if raw.lstrip().startswith(b"-----BEGIN"):
            return cx.load_pem_x509_certificate(raw).public_bytes(serialization.Encoding.DER)
        cx.load_der_x509_certificate(raw)
        return raw
    except ValueError:
        return None


def fetch_chain(ccert, cache_dir: str | None) -> list[bytes]:
    """De tussencertificaten (en de wortel) via AIA (caIssuers), zoals Adobe ze verwacht; elk moet
    het vorige echt uitgegeven hebben. Lukt het niet, dan zonder keten (de handtekening blijft
    geldig, alleen het nakijken zoekt dan zelf)."""
    from cryptography import x509 as cx
    from cryptography.x509.oid import AuthorityInformationAccessOID, ExtensionOID

    cache = Path(cache_dir) if cache_dir else None
    if cache is not None:
        cache.mkdir(parents=True, exist_ok=True)
    chain: list[bytes] = []
    current = ccert
    for _ in range(CHAIN_DEPTH):
        if current.issuer == current.subject:
            break
        try:
            aia = current.extensions.get_extension_for_oid(
                ExtensionOID.AUTHORITY_INFORMATION_ACCESS
            ).value
        except cx.ExtensionNotFound:
            break
        urls = [
            d.access_location.value
            for d in aia
            if d.access_method == AuthorityInformationAccessOID.CA_ISSUERS
            and isinstance(d.access_location, cx.UniformResourceIdentifier)
        ]
        issuer = None
        for url in urls[:2]:
            raw = _fetch_issuer(url, cache)
            der = _issuer_der(raw) if raw else None
            if der is None:
                continue
            candidate = cx.load_der_x509_certificate(der)
            try:
                current.verify_directly_issued_by(candidate)
            except Exception:
                continue
            if cache is not None:
                (cache / f"{hashlib.sha256(url.encode()).hexdigest()}.der").write_bytes(der)
            issuer = candidate
            chain.append(der)
            break
        if issuer is None:
            break
        current = issuer
    return chain


# --- ondertekenen met de kaart ----------------------------------------------------------------


def _sign_style(image, lines: list[str], rot: int, box_h: float):
    """Het uiterlijk: de handtekening (als die er is) met eronder de regels tekst; rechtop zoals je
    de pagina ziet."""
    from dataclasses import dataclass

    from pyhanko.pdf_utils import generic, layout
    from pyhanko.pdf_utils.font.basic import SimpleFontEngineFactory
    from pyhanko.pdf_utils.generic import pdf_name
    from pyhanko.pdf_utils.images import PdfImage
    from pyhanko.pdf_utils.text import TextBoxStyle
    from pyhanko.stamp import TextStampStyle
    from pyhanko.stamp.text import TextStamp

    # Gehele getallen: pyHanko rekent de opmaak met breuken (Fraction)
    font_size = int(max(5, min(9, round(box_h / (9 if image is not None else 4)))))
    leading = font_size + 2
    text_h = len(lines) * leading + 3
    text = "\n".join(line.replace("%", "%%") for line in lines)
    matrix = {90: (0, 1, -1, 0, 0, 0), 180: (-1, 0, 0, -1, 0, 0), 270: (0, -1, 1, 0, 0, 0)}.get(rot)

    class Stamp(TextStamp):
        def as_form_xobject(self):
            xobj = super().as_form_xobject()
            if matrix is not None:
                xobj[pdf_name("/Matrix")] = generic.ArrayObject(
                    [generic.NumberObject(v) for v in matrix]
                )
            return xobj

    @dataclass(frozen=True)
    class Style(TextStampStyle):
        def create_stamp(self, writer, box, text_params):
            if rot in (90, 270):  # het vak staat gedraaid in de pagina: rechtop is andersom
                box = layout.BoxConstraints(width=box.height, height=box.width)
            return Stamp(writer=writer, style=self, box=box, text_params=text_params)

    return Style(
        stamp_text=text,
        text_box_style=TextBoxStyle(
            font=SimpleFontEngineFactory("Helvetica", 0.5),
            font_size=font_size,
            leading=leading,
        ),
        inner_content_layout=layout.SimpleBoxLayoutRule(
            x_align=layout.AxisAlignment.ALIGN_MIN,
            y_align=layout.AxisAlignment.ALIGN_MIN
            if image is not None
            else layout.AxisAlignment.ALIGN_MID,
            margins=layout.Margins(2, 2, 2, 2),
            inner_content_scaling=layout.InnerScaling.SHRINK_TO_FIT,
        ),
        background=PdfImage(image) if image is not None else None,
        background_opacity=1.0,
        background_layout=layout.SimpleBoxLayoutRule(
            x_align=layout.AxisAlignment.ALIGN_MIN,
            y_align=layout.AxisAlignment.ALIGN_MAX,
            margins=layout.Margins(2, 2, 2, text_h + 1),
            inner_content_scaling=layout.InnerScaling.SHRINK_TO_FIT,
        ),
        border_width=0,
    )


async def prepare(req: dict) -> dict:
    from pyhanko.sign import signers
    from pyhanko.sign.fields import SigFieldSpec, SigSeedSubFilter
    from pyhanko.sign.signers.pdf_signer import PdfSignatureMetadata, PdfSigner
    from pyhanko_certvalidator.registry import SimpleCertificateStore

    acert, ccert = _load_cert(unb64(req.get("cert")))
    key = ccert.public_key()
    md = choose_hash(key, req.get("algorithms"))
    mech = _mechanism(key, md)
    chain = fetch_chain(ccert, req.get("chain_cache")) if req.get("chain_cache") else []
    from asn1crypto import x509 as ax

    chain_certs = [ax.Certificate.load(c) for c in chain]
    w = _writer(req["source"])
    pages = _page_count(w)
    field = "Handtekening-" + uuid.uuid4().hex[:8]
    style = None
    if req.get("place"):
        place = _places([req["place"]], pages)[0]
        geom = _geometry(w, place["page"] - 1)
        rect, _sw, shown_h = user_rect(geom, place)
        x0, y0 = round(rect[0]), round(rect[1])
        rect = (x0, y0, max(x0 + 4, round(rect[2])), max(y0 + 4, round(rect[3])))
        image = _image(req["image"]) if req.get("image") else None
        lines = [str(x)[:200] for x in (req.get("lines") or [])][:4]
        style = _sign_style(image, lines, geom[4], shown_h)
        spec = SigFieldSpec(sig_field_name=field, on_page=place["page"] - 1, box=rect)
    else:
        spec = SigFieldSpec(sig_field_name=field)
    meta = PdfSignatureMetadata(
        field_name=field,
        md_algorithm=md,
        subfilter=SigSeedSubFilter.PADES,
        reason=(str(req.get("reason") or "")[:200] or None),
        location=(str(req.get("location") or "")[:200] or None),
        name=signer_name(ccert),
    )
    size = (key.key_size + 7) // 8
    ext = signers.ExternalSigner(
        signing_cert=acert,
        cert_registry=SimpleCertificateStore.from_certs([acert, *chain_certs]),
        signature_value=size * 2 + 16,
        signature_mechanism=mech,
    )
    pdf_signer = PdfSigner(meta, signer=ext, stamp_style=style, new_field_spec=spec)
    try:
        prep, _tbs, output = await pdf_signer.async_digest_doc_for_signing(
            w, bytes_reserved=RESERVED
        )
        attrs = await ext.signed_attrs(prep.document_digest, md, use_pades=True)
    except Fail:
        raise
    except Exception as e:
        raise Fail("pdf_locked" if _locked(e) else "pdf_unreadable") from None
    data = attrs.dump()
    _write(req["out"], output.getvalue())
    return {
        "hash": b64(hashlib.new(md, data).digest()),
        "hash_function": HASH_NAMES[md],
        "md": md,
        "signed_attrs": b64(data),
        "document_digest": b64(prep.document_digest),
        "region": [prep.reserved_region_start, prep.reserved_region_end],
        "chain": [b64(c) for c in chain],
        "signer": signer_name(ccert),
    }


def _locked(e: Exception) -> bool:
    text = str(e).lower()
    return "docmdp" in text or "forbid" in text or "lock" in text or "certif" in text


def _timestamper(url: str):
    import httpx
    from asn1crypto import tsp
    from pyhanko.sign.timestamps.api import TimeStamper
    from pyhanko.sign.timestamps.common_utils import TimestampRequestError, set_tsp_headers

    class HttpxTimeStamper(TimeStamper):
        async def async_request_tsa_response(self, req):
            try:
                async with httpx.AsyncClient(timeout=TSA_TIMEOUT, follow_redirects=True) as client:
                    r = await client.post(url, content=req.dump(), headers=set_tsp_headers({}))
            except httpx.HTTPError as e:
                raise TimestampRequestError("Tijdstempeldienst onbereikbaar") from e
            kind = r.headers.get("content-type", "").split(";")[0].strip().lower()
            if r.status_code != 200 or kind != "application/timestamp-reply":
                raise TimestampRequestError("Tijdstempeldienst gaf geen tijdstempel")
            return tsp.TimeStampResp.load(r.content)

    return HttpxTimeStamper()


async def finish(req: dict) -> dict:
    from asn1crypto import cms
    from asn1crypto import x509 as ax
    from pyhanko.sign import signers
    from pyhanko.sign.signers.pdf_byterange import PreparedByteRangeDigest
    from pyhanko.sign.signers.pdf_signer import PdfTBSDocument
    from pyhanko_certvalidator.registry import SimpleCertificateStore

    acert, ccert = _load_cert(unb64(req.get("cert")))
    key = ccert.public_key()
    md = str(req.get("md"))
    if md not in HASH_NAMES:
        raise Fail("invalid_input")
    data = unb64(req.get("signed_attrs"))
    sig = signature_der(key, md, data, unb64(req.get("signature")))
    chain = [ax.Certificate.load(unb64(c)) for c in (req.get("chain") or [])]
    ext = signers.ExternalSigner(
        signing_cert=acert,
        cert_registry=SimpleCertificateStore.from_certs([acert, *chain]),
        signature_value=sig,
        signature_mechanism=_mechanism(key, md),
    )
    url = str(req.get("tsa_url") or "").strip()
    sig_cms = None
    tsa_error = None
    if url:
        try:
            sig_cms = await ext.async_sign_prescribed_attributes(
                md, signed_attrs=cms.CMSAttributes.load(data), timestamper=_timestamper(url)
            )
        except Exception:  # geen tijdstempel: de handtekening zelf gaat voor (de pincode is al in)
            tsa_error = "tsa_failed"
    if sig_cms is None:
        sig_cms = await ext.async_sign_prescribed_attributes(
            md, signed_attrs=cms.CMSAttributes.load(data)
        )
    region = req.get("region")
    if not isinstance(region, list) or len(region) != 2:
        raise Fail("invalid_input")
    prep = PreparedByteRangeDigest(
        document_digest=unb64(req.get("document_digest")),
        reserved_region_start=int(region[0]),
        reserved_region_end=int(region[1]),
    )
    output = io.BytesIO(_read(req["prepared"]))
    try:
        await PdfTBSDocument.async_finish_signing(output, prep, sig_cms)
    except Exception:
        raise Fail("pdf_unreadable") from None
    _write(req["out"], output.getvalue())
    answer: dict[str, Any] = {"timestamp": bool(url) and tsa_error is None}
    if tsa_error:
        answer["tsa_error"] = tsa_error
    return answer


# --- nakijken ---------------------------------------------------------------------------------

# QcCompliance (ETSI EN 319 412-5, 0.4.0.1862.1.1) als DER-OID: een gekwalificeerd certificaat
QC_COMPLIANCE = bytes.fromhex("060604008e460101")


def _qualified(cert) -> bool:
    try:
        for ext in cert["tbs_certificate"]["extensions"]:
            if ext["extn_id"].dotted == "1.3.6.1.5.5.7.1.3":
                return QC_COMPLIANCE in ext["extn_value"].contents
    except Exception:
        return False
    return False


def _cert_name(cert) -> str:
    try:
        attrs = cert.subject.native
        cn = str(attrs.get("common_name") or "")
        cn = SIGNATURE_SUFFIX.sub("", cn).strip()
        return cn or cert.subject.human_friendly
    except Exception:
        return "?"


async def verify(req: dict) -> dict:
    from pyhanko.pdf_utils.reader import PdfFileReader
    from pyhanko.sign.validation import async_validate_pdf_signature
    from pyhanko_certvalidator import ValidationContext

    data = _read(req["source"])
    try:
        reader = PdfFileReader(io.BytesIO(data), strict=False)
    except Exception:
        raise Fail("pdf_unreadable") from None
    if reader.encrypted:
        raise Fail("pdf_encrypted")
    try:
        sigs = list(reader.embedded_signatures)[:50]
    except Exception:
        raise Fail("pdf_unreadable") from None
    out = []
    for sig in sigs:
        item: dict[str, Any] = {"field": str(sig.field_name or "")}
        try:
            # Geen vertrouwde wortels en niets ophalen: we kijken of de handtekening klopt en
            # wie ze zette; de keten naar de overheid kijkt Adobe of de eID-viewer na
            status = await async_validate_pdf_signature(
                sig, ValidationContext(trust_roots=[], allow_fetching=False)
            )
        except Exception:
            item.update(state="broken")
            out.append(item)
            continue
        cert = status.signing_cert
        when = status.signer_reported_dt
        ts = status.timestamp_validity
        item.update(
            state="ok" if status.intact and status.valid else "invalid",
            signer=_cert_name(cert),
            issuer=_cert_name_issuer(cert),
            signed_at=when.isoformat() if when else None,
            timestamp=(ts.timestamp.isoformat() if ts is not None else None),
            whole_file=status.coverage.name == "ENTIRE_FILE",
            changed_after=_changed_after(status),
            qualified=_qualified(cert),
            algorithm=str(status.md_algorithm or ""),
        )
        out.append(item)
    return {"signatures": out}


def _cert_name_issuer(cert) -> str:
    try:
        attrs = cert.issuer.native
        return str(attrs.get("common_name") or cert.issuer.human_friendly)
    except Exception:
        return "?"


def _changed_after(status) -> str:
    """Wat er na het ondertekenen nog veranderde: none, form (velden/handtekeningen erbij, mag),
    annotations (opmerkingen) of other (de inhoud zelf)."""
    if status.coverage.name == "ENTIRE_FILE":
        return "none"
    level = getattr(status, "modification_level", None)
    name = getattr(level, "name", "")
    if name in ("NONE", "LTA_UPDATES"):
        return "none"
    if name == "FORM_FILLING":
        return "form"
    if name == "ANNOTATIONS":
        return "annotations"
    return "other"


# --- het proces -------------------------------------------------------------------------------

OPS = {"stamp": stamp, "prepare": prepare, "finish": finish, "verify": verify}


def run(request: dict) -> dict:
    fn = OPS.get(str(request.get("op")))
    if fn is None:
        return {"error": "invalid_input"}
    try:
        return asyncio.run(fn(request))
    except Fail as e:
        return {"error": e.code}
    except (KeyError, TypeError, ValueError):
        return {"error": "invalid_input"}


def main() -> None:
    request = json.loads(sys.stdin.read())
    memory = int(request.get("memory_mb", 1536)) * 1024 * 1024
    try:
        _soft, hard = resource.getrlimit(resource.RLIMIT_AS)
        resource.setrlimit(resource.RLIMIT_AS, (memory, hard))
    except (ValueError, OSError):
        pass
    sys.stdout.write(json.dumps(run(request)))


if __name__ == "__main__":
    main()
