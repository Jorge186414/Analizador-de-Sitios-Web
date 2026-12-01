"""Análisis del sitio: identifica qué mecanismos de carga de información usa.

Dos fases:
  1. analyze_static(url): descarga el HTML con requests y busca huellas
     (frameworks JS, AJAX/fetch, websockets, lazy loading, paginación...).
  2. analyze_dynamic(driver, report): con un navegador Selenium ya abierto,
     mide peticiones XHR/fetch reales, nodos renderizados y scroll infinito.
"""
from __future__ import annotations

import re
import time
from types import SimpleNamespace

import requests
from bs4 import BeautifulSoup

from . import discovery, pagination
from .models import SITE_DYNAMIC, SITE_STATIC, AnalysisReport

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept-Language": "es-MX,es;q=0.9,en;q=0.8",
}

# (nombre, [patrones regex sobre el HTML en minúsculas])
FRAMEWORK_SIGNS: list[tuple[str, list[str]]] = [
    ("Next.js", [r"__next_data__", r"/_next/"]),
    ("React", [r"data-reactroot", r"react(-dom)?(\.production)?(\.min)?\.js", r"__react"]),
    ("Nuxt", [r"__nuxt__", r"/_nuxt/"]),
    ("Vue.js", [r"data-v-[0-9a-f]{6,}", r"vue(\.runtime)?(\.min)?\.js", r"data-server-rendered"]),
    ("Angular", [r"ng-version", r"\bng-app\b", r"<app-root"]),
    ("Svelte/SvelteKit", [r"__sveltekit", r"svelte-[a-z0-9]{5,}"]),
    ("jQuery", [r"jquery[-.\d]*(\.min)?\.js"]),
    ("Alpine.js", [r"x-data=", r"alpine(\.min)?\.js"]),
    ("htmx", [r"hx-get=", r"hx-post=", r"htmx(\.min)?\.js"]),
    ("Livewire/Turbo", [r"wire:id", r"data-turbo", r"turbo-frame"]),
]

# Patrones sobre el código JavaScript inline
JS_PATTERNS: list[tuple[str, str, str]] = [
    ("Peticiones", "fetch() API", r"\bfetch\s*\("),
    ("Peticiones", "XMLHttpRequest (AJAX)", r"XMLHttpRequest"),
    ("Peticiones", "Axios", r"\baxios[.(]"),
    ("Peticiones", "jQuery AJAX", r"\$\.(ajax|get|post|getJSON)\s*\("),
    ("Tiempo real", "WebSocket", r"new\s+WebSocket\s*\("),
    ("Tiempo real", "Server-Sent Events", r"new\s+EventSource\s*\("),
    ("Carga progresiva", "IntersectionObserver (lazy/infinito)", r"IntersectionObserver"),
    ("Carga progresiva", "Listener de scroll", r"addEventListener\(\s*['\"]scroll"),
    ("GraphQL", "GraphQL", r"graphql"),
]

ENDPOINT_RE = re.compile(
    r"""["'](/(?:api|graphql|ajax|wp-json|_next/data)/[^"'\s]*|https?://[^"'\s]+\.json[^"'\s]*)["']""",
    re.IGNORECASE,
)


def _first_match(patterns: list[str], text: str) -> str | None:
    for p in patterns:
        m = re.search(p, text)
        if m:
            return m.group(0)[:60]
    return None


def visible_text_length(soup: BeautifulSoup) -> int:
    """Caracteres de texto visible (sin scripts, estilos, plantillas ni <noscript>)."""
    skip = {"script", "style", "noscript", "template", "head", "title"}
    total = 0
    for s in soup.find_all(string=True):
        if s.parent is not None and s.parent.name in skip:
            continue
        total += len(" ".join(str(s).split()))
    return total


def _safe_get(url: str, session: requests.Session | None = None, timeout: int = 6):
    """GET tolerante para sondeos: devuelve el primer bloque del cuerpo o None si falla."""
    try:
        if session is not None:
            resp = session.get(url, timeout=timeout, stream=True)
        else:
            resp = requests.get(url, headers=HEADERS, timeout=timeout, stream=True)
        if hasattr(resp, "iter_content"):
            raw = next(resp.iter_content(65536), b"")
            text = raw.decode(resp.encoding or "utf-8", errors="replace") if isinstance(raw, bytes) else str(raw)
            resp.close()
        else:
            text = str(resp.text)[:65536]
        return SimpleNamespace(status_code=resp.status_code, text=text,
                               headers=getattr(resp, "headers", {}) or {})
    except Exception:  # noqa: BLE001 - un sondeo fallido simplemente no cuenta
        return None


def analyze_static(url: str, timeout: int = 20,
                   session: requests.Session | None = None) -> tuple[AnalysisReport, str]:
    """Descarga el HTML inicial y detecta mecanismos de carga.

    `session` permite analizar páginas autenticadas (con las cookies del navegador).
    Devuelve (reporte, html). Lanza requests.RequestException si falla la red.
    """
    if session is not None:
        resp = session.get(url, timeout=timeout)
    else:
        resp = requests.get(url, headers=HEADERS, timeout=timeout)
    html = resp.text
    low = html.lower()
    soup = BeautifulSoup(html, "html.parser")

    report = AnalysisReport(url=url, status_code=resp.status_code)
    report.static_node_count = len(soup.find_all(True))
    report.static_text_len = visible_text_length(soup)
    if resp.status_code >= 400:
        report.static_fetch_ok = False  # el HTML recibido es una página de error o de bloqueo

    if resp.status_code in (401, 403, 429, 503):
        report.notes.append(
            f"HTTP {resp.status_code}: el sitio podría tener protección anti-bot; "
            "usa el navegador visible para intervenir manualmente."
        )

    # --- Frameworks / librerías ---
    for name, patterns in FRAMEWORK_SIGNS:
        ev = _first_match(patterns, low)
        if ev:
            report.add("Framework", name, ev)

    # --- Contenedores vacíos típicos de SPA ---
    for sel in ("#root", "#app", "#__next", "#__nuxt", "app-root"):
        node = soup.select_one(sel)
        if node is not None and len(node.get_text(strip=True)) < 30:
            report.add("Renderizado", "Contenedor SPA vacío en HTML inicial", sel)

    # --- JavaScript inline ---
    inline_js = "\n".join(s.get_text() for s in soup.find_all("script") if not s.get("src"))
    for category, name, pattern in JS_PATTERNS:
        if re.search(pattern, inline_js, re.IGNORECASE):
            report.add(category, name, "script inline")

    # --- Endpoints referenciados ---
    seen: list[str] = []
    for m in ENDPOINT_RE.finditer(inline_js + "\n" + html):
        ep = m.group(1)
        if ep not in seen:
            seen.append(ep)
    report.api_endpoints = seen[:30]
    if seen:
        report.add("Peticiones", "Endpoints API/JSON referenciados", seen[0])

    # --- Lazy loading ---
    lazy_imgs = soup.select("img[loading=lazy], img[data-src], img[data-lazy-src], img[data-original]")
    if lazy_imgs:
        report.add("Carga progresiva", "Lazy loading de imágenes", f"{len(lazy_imgs)} imágenes")
    if soup.select("iframe[loading=lazy], iframe[data-src]"):
        report.add("Carga progresiva", "Lazy loading de iframes")

    # --- Paginación / "cargar más" ---
    page_info = pagination.detect_pagination(soup, url)
    report.pagination_checked = True
    if page_info is not None:
        report.pagination = page_info
        report.add("Paginación", f"Paginación detectada: {page_info.label}", page_info.evidence)
    text_low = soup.get_text(" ", strip=True).lower()
    if re.search(r"load more|cargar m[aá]s|ver m[aá]s|mostrar m[aá]s|show more", text_low):
        report.add("Carga progresiva", "Botón 'cargar más'")
    if re.search(r"infinite[-_ ]?scroll|infinitescroll", low):
        report.add("Carga progresiva", "Scroll infinito (librería/clase)")

    # --- Otros ---
    if soup.find("script", type="application/ld+json"):
        report.add("Datos embebidos", "JSON-LD (datos estructurados)")
    if soup.find("script", id="__NEXT_DATA__") or "window.__initial_state__" in low or "window.__data__" in low:
        report.add("Datos embebidos", "Estado inicial serializado en el HTML")
    if soup.find("iframe"):
        report.add("Contenido externo", "Iframes", f"{len(soup.find_all('iframe'))} iframe(s)")
    if soup.find("noscript"):
        report.add("Renderizado", "Bloque <noscript> (hay dependencia de JS)")
    if soup.find("meta", attrs={"http-equiv": re.compile("refresh", re.I)}):
        report.add("Renderizado", "Redirección meta refresh")

    # --- Información de renderizado del HTML inicial (el tipo de sitio lo decide classify_site) ---
    visible_text = report.static_text_len
    has_framework = any(f.category == "Framework" and f.name not in ("jQuery", "Alpine.js") for f in report.findings)
    if report.has("Contenedor SPA vacío en HTML inicial"):
        report.add("Renderizado", "Client-Side Rendering (CSR)", f"{visible_text} caracteres visibles")
    elif has_framework and visible_text >= 600:
        report.add("Renderizado", "SSR / hidratación (contenido ya en HTML)", f"{visible_text} caracteres visibles")

    if report.has("fetch() API") or report.has("XMLHttpRequest (AJAX)") or report.has("Axios") \
            or report.has("jQuery AJAX"):
        report.notes.append("Hay peticiones AJAX: parte del contenido puede cargarse después del HTML.")

    # --- Vías oficiales (feeds, sitemaps, API) y robots.txt ---
    try:
        found = discovery.discover(url, soup, fetch=lambda u: _safe_get(u, session))
        report.official_sources = found.sources
        report.robots_note = found.robots_note
        report.discovery_done = True
    except Exception as exc:  # noqa: BLE001 - es un complemento; no debe romper el análisis
        report.notes.append(f"No se pudo comprobar si hay API o feeds oficiales ({type(exc).__name__}).")

    return report, html


def analyze_dynamic(driver, report: AnalysisReport, scroll_probe: bool = True,
                    wait: float = 2.0) -> AnalysisReport:
    """Complementa el reporte con datos reales medidos en el navegador.

    `driver` es un webdriver de Selenium con la página ya cargada.
    """
    time.sleep(wait)
    report.rendered_node_count = driver.execute_script("return document.getElementsByTagName('*').length;")
    report.rendered_text_len = int(driver.execute_script(
        "return document.body ? document.body.innerText.replace(/\\s+/g, ' ').trim().length : 0;") or 0)

    # Paginación que solo aparece al renderizar JavaScript
    if report.pagination is None:
        info = pagination.detect_pagination(BeautifulSoup(driver.page_source, "html.parser"),
                                            driver.current_url)
        report.pagination_checked = True
        if info is not None:
            report.pagination = info
            report.add("Paginación", f"Paginación detectada: {info.label}", f"{info.evidence} (tras renderizar)")

    # Peticiones realmente hechas por la página (Resource Timing API)
    entries = driver.execute_script(
        "return performance.getEntriesByType('resource')"
        ".map(e => ({url: e.name, type: e.initiatorType}));"
    ) or []
    xhr = [e["url"] for e in entries if e["type"] in ("xmlhttprequest", "fetch")]
    if xhr:
        kind = {e["type"] for e in entries if e["type"] in ("xmlhttprequest", "fetch")}
        report.add("Peticiones", "XHR/fetch observadas en ejecución",
                   f"{len(xhr)} petición(es): {', '.join(sorted(kind))}")
        for u in xhr:
            if u not in report.api_endpoints:
                report.api_endpoints.append(u)

    if report.static_node_count and report.rendered_node_count:
        ratio = report.rendered_node_count / max(report.static_node_count, 1)
        if ratio > DOM_GROWTH_RATIO and report.rendered_node_count - report.static_node_count > DOM_GROWTH_MIN_DELTA:
            report.add("Renderizado", "El DOM crece tras ejecutar JS",
                       f"{report.static_node_count} -> {report.rendered_node_count} nodos (x{ratio:.1f})")

    # Prueba de scroll infinito: ¿crece la altura al llegar al final?
    if scroll_probe:
        h1 = driver.execute_script("return document.body.scrollHeight;")
        driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
        time.sleep(2.5)
        h2 = driver.execute_script("return document.body.scrollHeight;")
        driver.execute_script("window.scrollTo(0, 0);")
        if h2 > h1 + 50:
            report.add("Carga progresiva", "Scroll infinito CONFIRMADO", f"altura {h1}px -> {h2}px")
            report.notes.append("Usa 'Scrolls' > 0 en las opciones para cargar más contenido.")
        xhr_after = driver.execute_script(
            "return performance.getEntriesByType('resource')"
            ".filter(e => ['xmlhttprequest','fetch'].includes(e.initiatorType)).length;"
        )
        if xhr_after > len(xhr):
            report.add("Carga progresiva", "El scroll dispara nuevas peticiones",
                       f"{len(xhr)} -> {xhr_after}")
    classify_site(report)
    return report


# Umbrales para decidir que el contenido cambia al ejecutar JavaScript
TEXT_GROWTH_RATIO = 1.3
TEXT_GROWTH_MIN_DELTA = 300     # caracteres
DOM_GROWTH_RATIO = 1.5
DOM_GROWTH_MIN_DELTA = 30       # nodos


def classify_site(report: AnalysisReport) -> str:
    """Decide si el sitio es ESTÁTICO o DINÁMICO y deja los motivos en el reporte.

    Dinámico = el contenido depende de JavaScript (no basta el HTML inicial). Se compara el HTML
    inicial (requests) con lo que muestra el navegador y se suman señales de carga progresiva.
    """
    reasons: list[str] = []
    if report.has("Contenedor SPA vacío en HTML inicial"):
        reasons.append("El HTML inicial trae un contenedor vacío (SPA): el contenido lo arma JavaScript")

    if report.static_fetch_ok and report.rendered_text_len is not None:
        s, r = report.static_text_len, report.rendered_text_len
        if r - s >= TEXT_GROWTH_MIN_DELTA and r >= s * TEXT_GROWTH_RATIO:
            reasons.append(f"El texto visible crece de {s} a {r} caracteres al ejecutar JavaScript")
    if report.static_fetch_ok and report.has("El DOM crece tras ejecutar JS"):
        f = next(x for x in report.findings if x.name == "El DOM crece tras ejecutar JS")
        reasons.append(f"El DOM crece al renderizar: {f.evidence}")
    if report.has("Scroll infinito CONFIRMADO"):
        reasons.append("Al hacer scroll se carga contenido nuevo (scroll infinito)")
    p = report.pagination
    if p is not None and p.kind in ("load_more", "next_button"):
        reasons.append(f"La paginación requiere hacer clic con JavaScript ({p.label})")

    if not report.static_fetch_ok:
        report.notes.append("requests no pudo obtener el HTML del sitio: no se pudo comparar con lo renderizado "
                            "y BeautifulSoup no estará disponible.")
    if report.has("XHR/fetch observadas en ejecución") and not reasons:
        report.notes.append("Hay peticiones XHR/fetch, pero no cambian el contenido visible (posible analítica).")

    report.site_type = SITE_DYNAMIC if reasons else SITE_STATIC
    if reasons:
        report.site_type_reasons = reasons
    elif report.static_fetch_ok:
        report.site_type_reasons = ["El contenido ya viene en el HTML inicial y no cambia al ejecutar JavaScript"]
    else:
        report.site_type_reasons = ["El navegador no detectó carga dinámica (no se pudo comparar con el HTML de requests)"]
    return report.site_type
