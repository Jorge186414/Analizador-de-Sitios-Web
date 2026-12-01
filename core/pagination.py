"""Detección de paginación en el HTML.

Reconoce, por orden de confianza:
  1. <link rel="next"> / <a rel="next">
  2. enlace o botón «siguiente / next / › / »» dentro de un bloque de paginación
     (o, con menos confianza, en cualquier parte de la página)
  3. números de página (si hay página activa n, se toma el enlace n+1)
  4. botón «cargar más / ver más / load more»

Es independiente de Selenium: trabaja con BeautifulSoup. Los patrones
NEXT_PATTERN / LOAD_MORE_PATTERN también los usa el navegador (JavaScript)
para hacer clic, por eso están escritos como cadenas compatibles con ambos.
"""
from __future__ import annotations

import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag

from .models import PaginationInfo

# Texto COMPLETO del botón/enlace (compatibles con Python y JavaScript)
NEXT_PATTERN = (r"^[\W_]*(?:(?:p[aá]gina\s+)?siguiente(?:\s+p[aá]gina)?|next(?:\s+page)?|"
                r"older(?:\s+posts)?|m[aá]s\s+antiguos?|›|»|→|>>?)[\W_]*$")
LOAD_MORE_PATTERN = (r"^[\W_]*(?:cargar\s+m[aá]s|ver\s+m[aá]s|mostrar\s+m[aá]s|load\s+more|"
                     r"show\s+more|see\s+more|more\s+results|m[aá]s\s+resultados)[\W_]*$")
# Etiqueta (aria-label / title) de botones con solo un icono
NEXT_LABEL_PATTERN = r"\b(siguiente|next)\b"
NOT_PAGINATION_LABEL = r"slide|carousel|diapositiva|imagen|image|foto|photo|video|story|historia"

NEXT_RE = re.compile(NEXT_PATTERN, re.I)
LOAD_MORE_RE = re.compile(LOAD_MORE_PATTERN, re.I)
NEXT_LABEL_RE = re.compile(NEXT_LABEL_PATTERN, re.I)
NOT_PAG_RE = re.compile(NOT_PAGINATION_LABEL, re.I)

PAG_CONTAINER_SEL = (
    '.pagination, .pager, .paginator, ul.page-numbers, '
    '[class*="paginat" i], [class*="pager" i], nav[aria-label*="agin" i], [role="navigation"][aria-label*="agin" i]'
)
NEXT_CLASSES = {"next", "next-page", "nextpage", "pagination-next", "page-next", "page-item-next", "next-link"}
CAROUSEL_RE = re.compile(r"carousel|slider|swiper|slick|splide|glide", re.I)

PAGES_OF_RE = re.compile(r"(?:p[aá]gina|page)\s+\d+\s+(?:de|of|/)\s+(\d+)", re.I)


# ------------------------------------------------------------------ utilidades
def _classes(tag: Tag) -> list[str]:
    cls = tag.get("class") or []
    return [c.lower() for c in (cls if isinstance(cls, list) else str(cls).split())]


def _text(tag: Tag) -> str:
    return " ".join(tag.get_text(" ", strip=True).split())


def _in_carousel(tag: Tag) -> bool:
    for node in [tag, *tag.parents]:
        if isinstance(node, Tag) and CAROUSEL_RE.search(" ".join(_classes(node))):
            return True
    return False


def _disabled(tag: Tag) -> bool:
    nodes = [tag] + ([tag.parent] if isinstance(tag.parent, Tag) else [])
    for n in nodes:
        if n.has_attr("disabled") or str(n.get("aria-disabled", "")).lower() == "true":
            return True
        if any("disabled" in c for c in _classes(n)):
            return True
    return False


def _usable_href(href: str | None) -> bool:
    return bool(href) and not href.startswith("#") and not href.lower().startswith(("javascript:", "mailto:"))


def _is_next(el: Tag) -> bool:
    """¿Este enlace/botón es «siguiente»?"""
    if NEXT_RE.match(_text(el)):
        return True
    classes = set(_classes(el)) | (set(_classes(el.parent)) if isinstance(el.parent, Tag) else set())
    if classes & NEXT_CLASSES:
        return True
    rel = el.get("rel") or []
    if "next" in (rel if isinstance(rel, list) else [rel]):
        return True
    label = f"{el.get('aria-label', '')} {el.get('title', '')}".strip()
    return bool(label and NEXT_LABEL_RE.search(label) and not NOT_PAG_RE.search(label))


def _pages_hint(soup: BeautifulSoup, container: Tag | None) -> tuple[int | None, bool]:
    """(páginas, exacto). Exacto si el sitio lo dice («Página 1 de N», rel=last); si no, es un mínimo."""
    best = 0
    m = PAGES_OF_RE.search(soup.get_text(" ", strip=True)[:20000])
    if m:
        best = int(m.group(1))
    last = soup.select_one("link[rel~=last][href], a[rel~=last][href]")
    if last:
        n = re.findall(r"(?:page|pagina|p|pg)[=/\-](\d+)", last["href"], re.I)
        if n:
            best = max(best, int(n[-1]))
    exact = best > 1
    if container is not None:
        for a in container.find_all("a"):
            t = _text(a)
            if t.isdigit() and int(t) > best:
                best, exact = int(t), False
    return (best, exact) if best > 1 else (None, True)


def _info_from(el: Tag, base: str, evidence: str, soup: BeautifulSoup, container: Tag | None) -> PaginationInfo:
    href = el.get("href")
    hint, exact = _pages_hint(soup, container)
    if el.name == "a" and _usable_href(href):
        return PaginationInfo("next_link", evidence, urljoin(base, href), _text(el)[:30], hint, exact)
    return PaginationInfo("next_button", evidence, "", _text(el)[:30], hint, exact)


# ------------------------------------------------------------------- principal
def detect_pagination(soup: BeautifulSoup, base_url: str) -> PaginationInfo | None:
    """Devuelve la paginación detectada o None. `base_url` es la URL de la página actual."""
    # 1) rel="next" (la señal más fiable)
    for el in soup.select("link[rel~=next][href], a[rel~=next][href]"):
        nxt = urljoin(base_url, el["href"])
        if nxt.rstrip("/") != base_url.rstrip("/") and not _disabled(el):
            hint, exact = _pages_hint(soup, None)
            return PaginationInfo("next_link", 'rel="next"', nxt, _text(el)[:30], hint, exact)

    containers = [c for c in soup.select(PAG_CONTAINER_SEL) if not _in_carousel(c)]

    # 2) «siguiente» dentro de un bloque de paginación
    for cont in containers:
        for el in cont.find_all(["a", "button"]):
            if _in_carousel(el) or not _is_next(el):
                continue
            if _disabled(el):
                return None  # «siguiente» deshabilitado = ya es la última página
            return _info_from(el, base_url, "bloque de paginación", soup, cont)

    # 3) números de página: página activa n -> enlace n+1
    for cont in containers:
        current = None
        for el in cont.select('[aria-current], .active, .current, li.active > *, .selected'):
            t = _text(el)
            if t.isdigit():
                current = int(t)
                break
        if current is not None:
            for a in cont.find_all("a", href=True):
                if _text(a) == str(current + 1) and _usable_href(a["href"]):
                    hint, exact = _pages_hint(soup, cont)
                    return PaginationInfo("next_link", "páginas numeradas", urljoin(base_url, a["href"]),
                                          str(current + 1), hint, exact)

    # 4) «siguiente» suelto en la página (menos fiable)
    for el in soup.find_all(["a", "button"]):
        if NEXT_RE.match(_text(el)) and not _in_carousel(el) and not _disabled(el):
            return _info_from(el, base_url, "enlace «siguiente» en la página", soup, None)

    # 5) «cargar más»
    for el in soup.find_all(["button", "a", "input"]):
        label = _text(el) if el.name != "input" else str(el.get("value", ""))
        if LOAD_MORE_RE.match(label) and not _in_carousel(el) and not _disabled(el):
            return PaginationInfo("load_more", "botón «cargar más»", "", label[:30], None)
    return None
