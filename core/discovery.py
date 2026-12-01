"""Descubre vías oficiales o públicas para obtener datos sin hacer scraping.

Busca, solo con peticiones GET normales a rutas conocidas del mismo sitio:
  * feeds RSS / Atom / JSON Feed
  * sitemaps (también los declarados en robots.txt)
  * API REST de WordPress, OpenAPI / Swagger, oEmbed
  * enlaces a portales de desarrolladores / documentación de API
y consulta robots.txt para saber si el sitio permite rastrear la URL.

Es independiente de la red: recibe una función `fetch(url)` que devuelve un
objeto con .status_code, .text y .headers (o None si falla), por lo que se
puede probar sin conexión.
"""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Callable
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

from bs4 import BeautifulSoup

from .models import OfficialSource

Fetch = Callable[[str], object]

MAX_DECLARED_PER_KIND = 4
MAX_DEV_LINKS = 3

LINK_TYPES = {
    "application/rss+xml": "Feed RSS",
    "application/atom+xml": "Feed Atom",
    "application/feed+json": "JSON Feed",
    "application/json": "Alternativa JSON",
    "application/json+oembed": "oEmbed (JSON)",
    "text/xml+oembed": "oEmbed (XML)",
}

DEV_PATH_RE = re.compile(r"(^|/)(api|apis|developers?|developer-portal|desarrolladores|dev|docs?)(/|$)", re.I)
DEV_TEXT_RE = re.compile(r"\b(api|developers?|desarrolladores|documentaci[oó]n de la api|api docs)\b", re.I)


@dataclass
class DiscoveryResult:
    sources: list[OfficialSource] = field(default_factory=list)
    robots_note: str = ""


# ------------------------------------------------------------------ validadores
def _head(text: str, n: int = 2000) -> str:
    return (text or "")[:n].lower()


def _is_feed(text: str) -> bool:
    h = _head(text)
    return "<html" not in h and any(t in h for t in ("<rss", "<feed", "<rdf:rdf"))


def _is_sitemap(text: str) -> bool:
    h = _head(text)
    return "<html" not in h and ("<urlset" in h or "<sitemapindex" in h)


def _json(text: str):
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        return None


# El sondeo solo lee los primeros 64 KB: un JSON grande llega truncado y json.loads falla,
# así que se valida también por la forma del contenido.
TRUNCATED_AT = 65000


def _json_loose(text: str) -> bool:
    """¿Es JSON? Acepta cuerpos truncados que empiezan como objeto/arreglo."""
    t = (text or "").lstrip()
    if _json(t) is not None:
        return True
    return len(t) >= TRUNCATED_AT and t[:1] in "{["


def _is_openapi(text: str) -> bool:
    obj = _json(text)
    if isinstance(obj, dict):
        return "openapi" in obj or "swagger" in obj
    t = (text or "").lstrip()
    return t.startswith("{") and bool(re.search(r'"(?:openapi|swagger)"\s*:\s*"', t[:5000]))


def _is_wp_api(text: str) -> bool:
    obj = _json(text)
    if isinstance(obj, dict):
        return "namespaces" in obj
    t = (text or "").lstrip()
    return t.startswith("{") and bool(re.search(r'"namespaces"\s*:\s*\[', t))


def _is_jsonfeed(text: str) -> bool:
    obj = _json(text)
    if isinstance(obj, dict):
        return str(obj.get("version", "")).startswith("https://jsonfeed.org")
    t = (text or "").lstrip()
    return t.startswith("{") and bool(re.search(r"jsonfeed\.org/version", t[:2000]))


# (ruta, tipo, validador) — rutas conocidas que se comprueban si existen
PROBES: list[tuple[str, str, Callable[[str], bool]]] = [
    ("/feed", "Feed RSS/Atom", _is_feed),
    ("/rss", "Feed RSS", _is_feed),
    ("/rss.xml", "Feed RSS", _is_feed),
    ("/feed.xml", "Feed RSS/Atom", _is_feed),
    ("/atom.xml", "Feed Atom", _is_feed),
    ("/index.xml", "Feed RSS", _is_feed),
    ("/feed.json", "JSON Feed", _is_jsonfeed),
    ("/sitemap.xml", "Sitemap", _is_sitemap),
    ("/sitemap_index.xml", "Sitemap", _is_sitemap),
    ("/wp-json/", "API REST de WordPress", _is_wp_api),
    ("/openapi.json", "OpenAPI / Swagger", _is_openapi),
    ("/swagger.json", "OpenAPI / Swagger", _is_openapi),
    ("/v3/api-docs", "OpenAPI / Swagger", _is_openapi),
    ("/api/openapi.json", "OpenAPI / Swagger", _is_openapi),
]


def _norm(url: str) -> str:
    return url.rstrip("/").lower()


def _ok(resp) -> bool:
    return resp is not None and getattr(resp, "status_code", 0) == 200


# --------------------------------------------------------------------- robots
def _robots(origin: str, target_url: str, fetch: Fetch) -> tuple[str, list[str]]:
    """Devuelve (nota, sitemaps declarados)."""
    resp = fetch(urljoin(origin, "/robots.txt"))
    if not _ok(resp) or "<html" in _head(resp.text):
        return "no se encontró robots.txt (el sitio no declara reglas para rastreadores).", []
    rp = RobotFileParser()
    rp.parse(resp.text.splitlines())
    permitido = rp.can_fetch("*", target_url)
    nota = ("permite rastrear esta URL." if permitido
            else "NO permite rastrear esta URL a rastreadores automáticos: respeta la regla o pide permiso.")
    delay = rp.crawl_delay("*")
    if delay:
        nota += f" Pide esperar {delay} s entre peticiones."
    sitemaps = rp.site_maps() or []
    return nota, list(sitemaps)


# ------------------------------------------------------------- declarado en HTML
def _from_html(soup: BeautifulSoup, base: str) -> list[OfficialSource]:
    out: list[OfficialSource] = []
    counts: dict[str, int] = {}

    def add(kind: str, url: str, note: str = "", limit: int = MAX_DECLARED_PER_KIND) -> None:
        if counts.get(kind, 0) >= limit:
            return
        counts[kind] = counts.get(kind, 0) + 1
        out.append(OfficialSource(kind, url, False, note))

    for link in soup.find_all("link", href=True):
        rel = " ".join(link.get("rel", [])) if isinstance(link.get("rel"), list) else str(link.get("rel", ""))
        rel_l, typ = rel.lower(), (link.get("type") or "").lower()
        href = urljoin(base, link["href"])
        if "api.w.org" in rel_l:
            add("API REST de WordPress", href)
        elif "sitemap" in rel_l:
            add("Sitemap", href)
        elif "alternate" in rel_l and typ in LINK_TYPES:
            add(LINK_TYPES[typ], href, (link.get("title") or "").strip())

    host = urlparse(base).netloc
    for a in soup.find_all("a", href=True):
        href = urljoin(base, a["href"])
        p = urlparse(href)
        text = " ".join(a.get_text(" ", strip=True).split())
        if p.scheme not in ("http", "https"):
            continue
        same_site = p.netloc == host or p.netloc.endswith("." + host.removeprefix("www.")) \
            or p.netloc.startswith(("api.", "developer.", "developers.", "docs."))
        if not same_site:
            continue
        if p.netloc.startswith(("api.", "developer.", "developers.")) or DEV_PATH_RE.search(p.path) \
                or (len(text) < 40 and DEV_TEXT_RE.search(text)):
            add("Portal de desarrolladores / API", href, text[:40], limit=MAX_DEV_LINKS)
    return out


# ------------------------------------------------------------------- principal
def discover(url: str, soup: BeautifulSoup, fetch: Fetch, workers: int = 6) -> DiscoveryResult:
    parts = urlparse(url)
    origin = f"{parts.scheme}://{parts.netloc}"
    result = DiscoveryResult()
    sources: dict[str, OfficialSource] = {}

    def put(src: OfficialSource) -> None:
        key = _norm(src.url)
        prev = sources.get(key)
        if prev is None or (src.verified and not prev.verified):
            sources[key] = src

    # 1) robots.txt (reglas + sitemaps declarados)
    result.robots_note, declared_sitemaps = _robots(origin, url, fetch)
    for sm in declared_sitemaps[:MAX_DECLARED_PER_KIND]:
        put(OfficialSource("Sitemap", sm, False, "declarado en robots.txt"))

    # 2) enlaces declarados en el propio HTML
    for src in _from_html(soup, url):
        put(src)

    # 3) rutas conocidas: solo se prueban las que aún no se encontraron
    def probe(item):
        path, kind, validator = item
        full = urljoin(origin, path)
        resp = fetch(full)
        if _ok(resp) and validator(resp.text):
            return OfficialSource(kind, full, True)
        return None

    pending = [p for p in PROBES if _norm(urljoin(origin, p[0])) not in sources]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for found in pool.map(probe, pending):
            if found:
                put(found)

    # 4) comprobar los enlaces declarados (HTML / robots.txt) que aún no se verificaron
    def check(src: OfficialSource):
        resp = fetch(src.url)
        if resp is None:
            return src, "unknown"
        code = getattr(resp, "status_code", 0)
        if code in (404, 410):
            return src, "gone"
        if code == 200 and _validator_for(src.kind)(resp.text):
            return src, "ok"
        return src, "unknown"

    unverified = [s for s in sources.values() if not s.verified]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for src, state in pool.map(check, unverified):
            if state == "ok":
                src.verified = True
            elif state == "gone":
                sources.pop(_norm(src.url), None)

    result.sources = list(sources.values())
    result.sources.sort(key=lambda s: (not s.verified, s.kind))
    return result


def _validator_for(kind: str) -> Callable[[str], bool]:
    """Validador de contenido según el tipo de vía (sin validador: basta con que responda 200)."""
    k = kind.lower()
    if k.startswith("feed") and "json" not in k:
        return _is_feed
    if "json feed" in k:
        return _is_jsonfeed
    if "sitemap" in k:
        return _is_sitemap
    if "wordpress" in k:
        return _is_wp_api
    if "openapi" in k:
        return _is_openapi
    if "json" in k and "oembed" not in k:
        return _json_loose
    return lambda _t: True
