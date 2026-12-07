"""Site-check (plugin netwerk-sitecheck, docs/netwerk.md), zoals Web-Check: alles wat je van
buitenaf over een website kunt zien, in één verslag.

Onderdelen (elk los; een fout in het ene laat de rest werken):
- dns: A, AAAA, CNAME, MX, NS, TXT, CAA, SOA via DNS-over-HTTPS (de optie doh_url, standaard
  Cloudflare), met DNSSEC (AD-bit); SPF en DMARC voor de mail;
- ip: de adressen, reverse DNS en het netwerk (ASN, land) via de DNS van Team Cymru;
- http: de keten van doorverwijzingen, status, tijd tot de eerste byte, totale tijd, grootte,
  headers en of http naar https doorverwijst;
- headers: de beveiligingsheaders (HSTS, CSP, X-Frame-Options, …) met een score;
- cookies: naam en vlaggen (Secure, HttpOnly, SameSite);
- tls: certificaat (uitgever, geldig van/tot, dagen over, namen), TLS-versie en cipher;
- pagina: titel, beschrijving, taal, canonical, Open Graph, generator en herkende techniek;
- bestanden: robots.txt, sitemap.xml, security.txt;
- poorten: een korte lijst gangbare poorten (open/dicht);
- domein: registratie, vervaldatum en registrar via RDAP.

Alleen een openbaar adres, tenzij de beheerder (zoals bij de andere plugins die iets ophalen).
"""

from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
import ssl
import time
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urljoin, urlsplit

import anyio
import httpx

TIMEOUT = 12.0
MAX_PAGE = 3 * 1024 * 1024
PORTS = (21, 22, 25, 53, 80, 110, 143, 443, 465, 587, 993, 995, 3306, 3389, 5432, 6379, 8080, 8443)
DEFAULT_DOH = "https://cloudflare-dns.com/dns-query"
UA = "Mozilla/5.0 (compatible; platform-sitecheck/1.0)"
SECURITY_HEADERS = {
    "strict-transport-security": 20,
    "content-security-policy": 20,
    "x-frame-options": 10,
    "x-content-type-options": 10,
    "referrer-policy": 10,
    "permissions-policy": 10,
    "cross-origin-opener-policy": 10,
    "cross-origin-resource-policy": 5,
    "x-xss-protection": 5,
}
TECH = (
    ("WordPress", r"wp-content|wp-includes|<meta[^>]+WordPress"),
    ("Drupal", r"Drupal|/sites/default/files"),
    ("Joomla", r"Joomla"),
    ("Shopify", r"cdn\.shopify\.com|Shopify\.theme"),
    ("Wix", r"wixstatic\.com|_wixCssImports"),
    ("Squarespace", r"squarespace\.com|static1\.squarespace"),
    ("Next.js", r"__NEXT_DATA__|/_next/static"),
    ("Nuxt", r"__NUXT__|/_nuxt/"),
    ("React", r"data-reactroot|react-dom|__REACT"),
    ("Vue.js", r"data-v-[0-9a-f]{6,}|vue(\.runtime)?(\.min)?\.js"),
    ("Angular", r"ng-version|angular(\.min)?\.js"),
    ("Svelte", r"svelte-[a-z0-9]{5,}"),
    ("jQuery", r"jquery(\.min)?\.js|jQuery v"),
    ("Bootstrap", r"bootstrap(\.min)?\.(css|js)"),
    ("Tailwind CSS", r"tailwind"),
    ("Google Analytics", r"googletagmanager\.com|google-analytics\.com|gtag\("),
    ("Matomo", r"matomo\.js|piwik\.js"),
    ("Plausible", r"plausible\.io/js"),
    ("Cloudflare", r"cdnjs\.cloudflare\.com|challenges\.cloudflare\.com"),
    ("Font Awesome", r"font-?awesome"),
    ("Google Fonts", r"fonts\.googleapis\.com"),
    ("Hugo", r"<meta[^>]+Hugo"),
    ("Ghost", r"<meta[^>]+Ghost"),
)
HEADER_TECH = (
    ("server", r"cloudflare", "Cloudflare"),
    ("server", r"nginx", "nginx"),
    ("server", r"apache", "Apache"),
    ("server", r"caddy", "Caddy"),
    ("server", r"litespeed", "LiteSpeed"),
    ("server", r"microsoft-iis", "IIS"),
    ("server", r"openresty", "OpenResty"),
    ("x-powered-by", r"php", "PHP"),
    ("x-powered-by", r"asp\.net", "ASP.NET"),
    ("x-powered-by", r"express", "Express"),
    ("x-powered-by", r"next\.js", "Next.js"),
    ("via", r"varnish", "Varnish"),
    ("x-served-by", r"cache", "Fastly"),
    ("x-vercel-id", r".", "Vercel"),
    ("x-nf-request-id", r".", "Netlify"),
    ("cf-ray", r".", "Cloudflare"),
    ("x-amz-cf-id", r".", "Amazon CloudFront"),
)


class CheckError(ValueError):
    pass


def normalize(url: str) -> str:
    url = url.strip()
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    parts = urlsplit(url)
    if not parts.hostname or parts.username or parts.password:
        raise CheckError("Geef een geldig adres, bv. https://voorbeeld.be")
    return url


async def resolve(host: str) -> list[str]:
    try:
        infos = await anyio.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except OSError:
        return []
    return list(dict.fromkeys(i[4][0] for i in infos))


def allowed(ips: list[str], allow_lan: bool) -> None:
    for a in ips:
        ip = ipaddress.ip_address(a)
        if ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified:
            raise CheckError("Dat adres kan niet")
        if not ip.is_global and not allow_lan:
            raise CheckError("Een adres in het eigen netwerk kan alleen de beheerder controleren")


# --- DNS ------------------------------------------------------------------------------------


async def doh(client: httpx.AsyncClient, doh_url: str, name: str, typ: str) -> dict[str, Any]:
    r = await client.get(
        doh_url, params={"name": name, "type": typ}, headers={"Accept": "application/dns-json"}
    )
    r.raise_for_status()
    return r.json()


def _answers(data: dict[str, Any], typ: str) -> list[str]:
    codes = {"A": 1, "NS": 2, "CNAME": 5, "SOA": 6, "MX": 15, "TXT": 16, "AAAA": 28, "CAA": 257}
    return [
        str(a.get("data", "")).strip('"')
        if typ != "TXT"
        else re.sub(r'"\s*"', "", str(a.get("data", ""))).strip('"')
        for a in data.get("Answer") or []
        if a.get("type") == codes.get(typ)
    ]


async def check_dns(client: httpx.AsyncClient, doh_url: str, host: str) -> dict[str, Any]:
    types = ("A", "AAAA", "CNAME", "MX", "NS", "TXT", "CAA", "SOA")
    domain = registrable(host)
    names = {t: (domain if t in ("MX", "NS", "TXT", "CAA", "SOA") else host) for t in types}
    results = await asyncio.gather(
        *(doh(client, doh_url, names[t], t) for t in types), return_exceptions=True
    )
    out: dict[str, Any] = {"records": {}, "dnssec": False, "domain": domain}
    for t, res in zip(types, results, strict=True):
        if isinstance(res, BaseException):
            out["records"][t] = None
            continue
        out["records"][t] = _answers(res, t)
        out["dnssec"] = out["dnssec"] or bool(res.get("AD"))
    txt = out["records"].get("TXT") or []
    spf = [x for x in txt if x.lower().startswith("v=spf1")]
    try:
        dmarc = [
            x
            for x in _answers(await doh(client, doh_url, f"_dmarc.{domain}", "TXT"), "TXT")
            if x.lower().startswith("v=dmarc1")
        ]
    except Exception:  # noqa: BLE001
        dmarc = []
    out["mail"] = {
        "mx": bool(out["records"].get("MX")),
        "spf": spf[0] if spf else None,
        "dmarc": dmarc[0] if dmarc else None,
    }
    return out


def registrable(host: str) -> str:
    """Het domein zelf (www.shop.voorbeeld.be → voorbeeld.be); eenvoudig: de laatste twee delen,
    of drie bij een bekend tweede niveau (co.uk, com.au, …)."""
    parts = host.lower().strip(".").split(".")
    if len(parts) <= 2 or re.fullmatch(r"[\d.]+", host):
        return host.lower()
    second = {"co", "com", "org", "net", "ac", "gov", "edu"}
    if parts[-2] in second and len(parts[-1]) == 2:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


async def check_ip(client: httpx.AsyncClient, doh_url: str, ips: list[str]) -> list[dict[str, Any]]:
    out = []
    for a in ips[:4]:
        entry: dict[str, Any] = {"ip": a, "version": ipaddress.ip_address(a).version}
        try:
            host, _ = await anyio.getnameinfo((a, 0))
            entry["reverse"] = host if host != a else None
        except OSError:
            entry["reverse"] = None
        ip = ipaddress.ip_address(a)
        if ip.version == 4 and ip.is_global:
            try:
                q = ".".join(reversed(a.split("."))) + ".origin.asn.cymru.com"
                txt = _answers(await doh(client, doh_url, q, "TXT"), "TXT")
                if txt:
                    asn, prefix, cc, *_ = [x.strip() for x in txt[0].split("|")]
                    entry.update({"asn": asn, "prefix": prefix, "country": cc})
                    name = _answers(
                        await doh(client, doh_url, f"AS{asn.split()[0]}.asn.cymru.com", "TXT"),
                        "TXT",
                    )
                    if name:
                        entry["as_name"] = name[0].split("|")[-1].strip()
            except Exception:  # noqa: BLE001
                pass
        out.append(entry)
    return out


# --- HTTP -----------------------------------------------------------------------------------


async def check_http(url: str, allow_lan: bool, transport=None) -> dict[str, Any]:
    chain = []
    t0 = time.monotonic()
    async with httpx.AsyncClient(
        timeout=TIMEOUT, transport=transport, headers={"User-Agent": UA}, verify=False
    ) as client:
        current = url
        for _ in range(10):
            if transport is None:
                allowed(await resolve(urlsplit(current).hostname or ""), allow_lan)
            t1 = time.monotonic()
            async with client.stream("GET", current) as r:
                ttfb = time.monotonic() - t1
                chain.append({"url": current, "status": r.status_code, "ms": round(ttfb * 1000)})
                if r.is_redirect and r.headers.get("location"):
                    current = urljoin(current, r.headers["location"])
                    continue
                body = b""
                async for chunk in r.aiter_bytes():
                    body += chunk
                    if len(body) > MAX_PAGE:
                        break
                headers = {k.lower(): v for k, v in r.headers.items()}
                cookies = r.headers.get_list("set-cookie")
                return {
                    "final_url": current,
                    "status": r.status_code,
                    "http_version": r.http_version,
                    "chain": chain,
                    "ttfb_ms": round(ttfb * 1000),
                    "total_ms": round((time.monotonic() - t0) * 1000),
                    "size": len(body),
                    "headers": headers,
                    "cookies": [cookie_info(c) for c in cookies][:50],
                    "_body": body.decode(r.encoding or "utf-8", "replace"),
                }
    raise CheckError("Te veel doorverwijzingen")


def cookie_info(raw: str) -> dict[str, Any]:
    parts = [p.strip() for p in raw.split(";")]
    name = parts[0].split("=", 1)[0] if parts else ""
    flags = {
        p.split("=", 1)[0].lower(): (p.split("=", 1)[1] if "=" in p else True) for p in parts[1:]
    }
    return {
        "name": name[:100],
        "secure": "secure" in flags,
        "httponly": "httponly" in flags,
        "samesite": flags.get("samesite") if isinstance(flags.get("samesite"), str) else None,
        "expires": flags.get("expires") if isinstance(flags.get("expires"), str) else None,
    }


def check_headers(headers: dict[str, str], https: bool) -> dict[str, Any]:
    found = {}
    score = 0
    total = sum(SECURITY_HEADERS.values())
    for name, weight in SECURITY_HEADERS.items():
        value = headers.get(name)
        if name == "strict-transport-security" and not https:
            value = None
        found[name] = value
        if value:
            score += weight
    return {"present": found, "score": round(score / total * 100)}


async def http_to_https(host: str, transport=None) -> bool | None:
    try:
        async with httpx.AsyncClient(
            timeout=6.0, transport=transport, headers={"User-Agent": UA}
        ) as client:
            r = await client.get(f"http://{host}/")
            loc = r.headers.get("location", "")
            return r.is_redirect and loc.lower().startswith("https://")
    except Exception:  # noqa: BLE001
        return None


# --- TLS ------------------------------------------------------------------------------------


def _tls_sync(host: str, port: int) -> dict[str, Any]:
    from cryptography import x509
    from cryptography.x509.oid import ExtensionOID, NameOID

    out: dict[str, Any] = {"valid": True, "error": None}
    ctx = ssl.create_default_context()
    try:
        with (
            socket.create_connection((host, port), timeout=8) as sock,
            ctx.wrap_socket(sock, server_hostname=host) as s,
        ):
            der = s.getpeercert(binary_form=True)
            out["version"], out["cipher"] = s.version(), (s.cipher() or [None])[0]
    except ssl.SSLCertVerificationError as e:
        out["valid"], out["error"] = False, e.verify_message or str(e)
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        with (
            socket.create_connection((host, port), timeout=8) as sock,
            ctx.wrap_socket(sock, server_hostname=host) as s,
        ):
            der = s.getpeercert(binary_form=True)
            out["version"], out["cipher"] = s.version(), (s.cipher() or [None])[0]
    if not der:
        return out
    cert = x509.load_der_x509_certificate(der)

    def name(n) -> str:
        cn = n.get_attributes_for_oid(NameOID.COMMON_NAME)
        org = n.get_attributes_for_oid(NameOID.ORGANIZATION_NAME)
        return ", ".join(str(x.value) for x in (cn + org)) or n.rfc4514_string()

    try:
        sans = cert.extensions.get_extension_for_oid(
            ExtensionOID.SUBJECT_ALTERNATIVE_NAME
        ).value.get_values_for_type(x509.DNSName)
    except x509.ExtensionNotFound:
        sans = []
    end = cert.not_valid_after_utc
    out.update(
        {
            "subject": name(cert.subject),
            "issuer": name(cert.issuer),
            "not_before": cert.not_valid_before_utc.isoformat(),
            "not_after": end.isoformat(),
            "days_left": (end - datetime.now(UTC)).days,
            "names": sans[:50],
            "serial": format(cert.serial_number, "x"),
            "signature": cert.signature_hash_algorithm.name
            if cert.signature_hash_algorithm
            else None,
        }
    )
    return out


async def check_tls(host: str, port: int = 443) -> dict[str, Any]:
    return await anyio.to_thread.run_sync(_tls_sync, host, port)


# --- pagina ---------------------------------------------------------------------------------


def _meta(html: str, attr: str, value: str) -> str | None:
    for m in re.finditer(r"<meta\s[^>]*>", html, re.I):
        tag = m.group(0)
        if re.search(rf'{attr}\s*=\s*["\']{re.escape(value)}["\']', tag, re.I):
            c = re.search(r'content\s*=\s*["\']([^"\']*)["\']', tag, re.I)
            if c:
                return c.group(1).strip()[:500]
    return None


def check_page(html: str, headers: dict[str, str]) -> dict[str, Any]:
    title = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
    lang = re.search(r"<html[^>]*\blang\s*=\s*[\"']([^\"']+)", html, re.I)
    canonical = re.search(r'<link[^>]+rel=["\']canonical["\'][^>]*href=["\']([^"\']+)', html, re.I)
    tech = [name for name, pattern in TECH if re.search(pattern, html, re.I)]
    for header, pattern, name in HEADER_TECH:
        if re.search(pattern, headers.get(header, ""), re.I) and name not in tech:
            tech.append(name)
    gen = _meta(html, "name", "generator")
    if gen and gen not in tech:
        tech.insert(0, gen)
    return {
        "title": re.sub(r"\s+", " ", title.group(1)).strip()[:300] if title else None,
        "description": _meta(html, "name", "description"),
        "lang": lang.group(1) if lang else None,
        "canonical": canonical.group(1) if canonical else None,
        "og": {
            k: _meta(html, "property", f"og:{k}") for k in ("title", "description", "image", "type")
        },
        "generator": gen,
        "tech": tech,
        "links": len(re.findall(r"<a\s", html, re.I)),
        "scripts": len(re.findall(r"<script\b", html, re.I)),
        "images": len(re.findall(r"<img\b", html, re.I)),
    }


async def check_files(base: str, transport=None) -> dict[str, Any]:
    out: dict[str, Any] = {}
    async with httpx.AsyncClient(
        timeout=8.0,
        transport=transport,
        headers={"User-Agent": UA},
        follow_redirects=True,
        verify=False,
    ) as client:
        for key, path in (
            ("robots", "/robots.txt"),
            ("sitemap", "/sitemap.xml"),
            ("security", "/.well-known/security.txt"),
        ):
            try:
                r = await client.get(urljoin(base, path))
                ok = r.status_code == 200 and "<html" not in r.text[:500].lower()
                out[key] = {
                    "found": ok,
                    "status": r.status_code,
                    "text": r.text[:3000] if ok and key != "sitemap" else None,
                }
            except Exception:  # noqa: BLE001
                out[key] = {"found": False, "status": None, "text": None}
    robots = (out.get("robots") or {}).get("text") or ""
    out["sitemaps"] = re.findall(r"(?im)^\s*sitemap:\s*(\S+)", robots)[:10]
    return out


async def check_ports(ip: str) -> list[dict[str, Any]]:
    async def one(port: int) -> dict[str, Any]:
        try:
            with anyio.fail_after(1.5):
                stream = await anyio.connect_tcp(ip, port)
                await stream.aclose()
            return {"port": port, "open": True}
        except Exception:  # noqa: BLE001
            return {"port": port, "open": False}

    return list(await asyncio.gather(*(one(p) for p in PORTS)))


async def check_domain(client: httpx.AsyncClient, domain: str) -> dict[str, Any]:
    r = await client.get(f"https://rdap.org/domain/{domain}", follow_redirects=True)
    if r.status_code != 200:
        return {"found": False}
    d = r.json()
    events = {e.get("eventAction"): e.get("eventDate") for e in d.get("events") or []}
    registrar = None
    for ent in d.get("entities") or []:
        if "registrar" in (ent.get("roles") or []):
            v = ent.get("vcardArray")
            if isinstance(v, list) and len(v) > 1:
                for item in v[1]:
                    if item and item[0] == "fn":
                        registrar = item[3]
    return {
        "found": True,
        "registered": events.get("registration"),
        "expires": events.get("expiration"),
        "changed": events.get("last changed"),
        "registrar": registrar,
        "status": d.get("status") or [],
        "nameservers": [n.get("ldhName") for n in d.get("nameservers") or [] if n.get("ldhName")],
    }


async def _safe(coro, limit: float = 25.0) -> dict[str, Any]:
    t0 = time.monotonic()
    try:
        with anyio.fail_after(limit):
            data = await coro
        return {"ok": True, "ms": round((time.monotonic() - t0) * 1000), "data": data}
    except Exception as e:  # noqa: BLE001
        msg = str(e) if isinstance(e, CheckError) else f"{type(e).__name__}: {str(e)[:200]}"
        return {"ok": False, "ms": round((time.monotonic() - t0) * 1000), "error": msg}


async def run(
    url: str, *, allow_lan: bool = False, doh_url: str = DEFAULT_DOH, ports: bool = True
) -> dict[str, Any]:
    url = normalize(url)
    parts = urlsplit(url)
    host = parts.hostname or ""
    ips = await resolve(host)
    if not ips:
        raise CheckError(f"{host} is niet te vinden")
    allowed(ips, allow_lan)
    t0 = time.monotonic()
    async with httpx.AsyncClient(timeout=TIMEOUT, headers={"User-Agent": UA}) as client:
        http, dns, ipinfo, tls, files, domain, redirect = await asyncio.gather(
            _safe(check_http(url, allow_lan)),
            _safe(check_dns(client, doh_url, host)),
            _safe(check_ip(client, doh_url, ips)),
            _safe(check_tls(host, (parts.port or 443) if parts.scheme == "https" else 443)),
            _safe(check_files(f"{parts.scheme}://{parts.netloc}")),
            _safe(check_domain(client, registrable(host))),
            _safe(http_to_https(host)),
        )
        port_scan = await _safe(check_ports(ips[0])) if ports else None
    report: dict[str, Any] = {
        "url": url,
        "host": host,
        "at": datetime.now(UTC).isoformat(),
        "ms": None,
        "dns": dns,
        "ip": ipinfo,
        "http": http,
        "tls": tls,
        "files": files,
        "domain": domain,
        "ports": port_scan,
        "redirect_https": redirect,
    }
    if http["ok"]:
        body = http["data"].pop("_body", "")
        h = http["data"]["headers"]
        https = str(http["data"]["final_url"]).startswith("https://")
        report["headers"] = {"ok": True, "ms": 0, "data": check_headers(h, https)}
        report["page"] = {"ok": True, "ms": 0, "data": check_page(body, h)}
    report["ms"] = round((time.monotonic() - t0) * 1000)
    report["score"] = score(report)
    return report


def score(r: dict[str, Any]) -> dict[str, Any]:
    """Een eenvoudig cijfer op 100, met wat ontbreekt."""
    points, notes = 100, []

    def minus(n: int, why: str) -> None:
        nonlocal points
        points -= n
        notes.append(why)

    tls = r.get("tls") or {}
    if not tls.get("ok"):
        minus(25, "tls")
    else:
        t = tls["data"]
        if not t.get("valid"):
            minus(25, "tls_invalid")
        elif (t.get("days_left") or 0) < 14:
            minus(10, "tls_expiring")
        if t.get("version") in ("TLSv1", "TLSv1.1"):
            minus(10, "tls_old")
    if (r.get("redirect_https") or {}).get("data") is False:
        minus(10, "no_https_redirect")
    hs = (r.get("headers") or {}).get("data")
    if hs:
        points -= round((100 - hs["score"]) * 0.3)
        if hs["score"] < 50:
            notes.append("headers")
    if not ((r.get("dns") or {}).get("data") or {}).get("dnssec"):
        minus(5, "dnssec")
    mail = ((r.get("dns") or {}).get("data") or {}).get("mail") or {}
    if mail.get("mx") and not mail.get("spf"):
        minus(5, "spf")
    if mail.get("mx") and not mail.get("dmarc"):
        minus(5, "dmarc")
    for c in ((r.get("http") or {}).get("data") or {}).get("cookies") or []:
        if not c["secure"] or not c["httponly"]:
            minus(5, "cookies")
            break
    risky = {21, 23, 3306, 3389, 5432, 6379}
    open_ports = [p["port"] for p in ((r.get("ports") or {}).get("data") or []) if p["open"]]
    if any(p in risky for p in open_ports):
        minus(10, "ports")
    return {"value": max(0, points), "notes": notes}
