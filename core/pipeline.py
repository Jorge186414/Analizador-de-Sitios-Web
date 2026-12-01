"""Casos de uso de alto nivel que combinan análisis, navegador y extracción.

La GUI solo llama a estas funciones; así la lógica se puede usar también
desde la línea de comandos o desde pruebas.

- run_analysis: SIEMPRE abre el navegador (Selenium) y determina si el sitio es
  estático o dinámico.
- run_extraction: con Selenium (cualquier sitio) o con BeautifulSoup/requests
  (solo sitios estáticos).

Selenium se importa de forma diferida: quien solo use BeautifulSoup o las pruebas
del controlador no necesita tenerlo cargado.
"""
from __future__ import annotations

import hashlib
import threading
from typing import TYPE_CHECKING

import requests
from bs4 import BeautifulSoup

from . import analyzer, extractor, login, pagination
from .models import METHOD_NAMES, AnalysisReport, ExtractionOptions
from .static_session import RequestsSession

if TYPE_CHECKING:  # solo para anotaciones; no importa Selenium en tiempo de ejecución
    from .browser import BrowserSession, CaptchaHandler, LoginHandler, LogFn

    ExtractionSession = BrowserSession | RequestsSession


def _log_official(report: AnalysisReport, log: LogFn) -> None:
    if not report.discovery_done:
        return
    n = len(report.usable_sources)
    if n:
        log(f"Análisis de vías oficiales: {n} API/feed(s) verificado(s) y utilizable(s); úsalas antes de hacer scraping.")
    else:
        extra = " (solo hay recursos relacionados, como sitemaps)" if report.official_sources else ""
        log(f"Análisis de vías oficiales: no se verificó ninguna API ni feed utilizable{extra}.")


def _log_pagination(report: AnalysisReport, log: LogFn) -> None:
    if not report.pagination_checked:
        return
    p = report.pagination
    if p is None:
        log("Análisis de paginación: no se detectó paginación.")
    else:
        pages = f", {p.pages_text}" if p.pages_hint else ""
        log(f"Análisis de paginación: detectada ({p.label}{pages}); se habilita «Páginas máx.».")


def _log_site_type(report: AnalysisReport, log: LogFn) -> None:
    if not report.site_type:
        return
    motivos = "; ".join(report.site_type_reasons)
    log(f"Análisis del tipo de sitio: {report.site_type} ({motivos}).")
    if report.bs4_allowed:
        log("Análisis: la extracción se puede hacer con BeautifulSoup o con Selenium.")
    else:
        log(f"Análisis: la extracción solo se puede hacer con Selenium ({report.bs4_blocked_reason}).")


def run_analysis(url: str, browser: str, log: LogFn,
                 captcha_handler: CaptchaHandler | None,
                 cancel_event: threading.Event | None = None,
                 login_handler: LoginHandler | None = None) -> AnalysisReport:
    """Analiza el sitio SIEMPRE con el navegador visible (Selenium).

    1. Descarga el HTML inicial con requests (si se puede) y detecta mecanismos de carga,
       vías oficiales y paginación.
    2. Abre el navegador, atiende captcha / inicio de sesión y mide lo que realmente se renderiza.
    3. Clasifica el sitio como ESTÁTICO o DINÁMICO: eso decide qué métodos de extracción se permiten.

    Si la URL es una página de inicio de sesión se piden las credenciales y se analiza el sitio
    al que lleva tras autenticarse.
    """
    from .browser import BrowserSession

    log("Analizando HTML inicial (requests)...")
    try:
        report, html = analyzer.analyze_static(url)
    except requests.RequestException as exc:
        log(f"No se pudo descargar el HTML con requests ({type(exc).__name__}); se analizará solo con el navegador.")
        report, html = AnalysisReport(url=url, static_fetch_ok=False), ""
    else:
        _log_official(report, log)
        _log_pagination(report, log)

    login_static = login_handler is not None and bool(html) and login.is_login_html(html)
    if login_static:
        report.login_detected = True
        report.add("Autenticación", "Página de inicio de sesión",
                   "un campo de contraseña en el HTML inicial")
        log("Se detectó una página de inicio de sesión: se pedirán las credenciales en el navegador.")

    log("Abriendo el navegador para el análisis (siempre se usa Selenium)...")
    with BrowserSession(browser, log, captcha_handler, cancel_event, login_handler) as session:
        session.open(url, wait=3)

        if session.login_performed:
            final_url = session.current_url
            log(f"Analizando el sitio de destino tras autenticarse: {final_url}")
            try:
                new_report, new_html = analyzer.analyze_static(final_url, session=session.requests_session())
            except requests.RequestException as exc:
                log(f"No se pudo descargar el sitio autenticado con requests ({exc}); se conserva el análisis previo.")
                report.notes.append("Se inició sesión, pero el análisis estático del sitio de destino falló.")
                report.static_fetch_ok = False
            else:
                new_report.add("Autenticación", "Sitio analizado tras iniciar sesión", f"{url} -> {final_url}")
                _log_official(new_report, log)
                _log_pagination(new_report, log)
                if login.is_login_html(new_html):
                    new_report.static_fetch_ok = False
                    new_report.notes.append(
                        "requests sigue viendo un login: la sesión no se transfiere; "
                        "se confía en lo medido en el navegador.")
                report = new_report
            report.login_detected = True
        elif login_static:
            report.notes.append("No se inició sesión: el análisis corresponde a la propia página de login.")

        had_pagination = report.pagination is not None
        analyzer.analyze_dynamic(session.driver, report)
        if not had_pagination and report.pagination is not None:
            _log_pagination(report, log)
    _log_site_type(report, log)
    return report


def run_extraction(opts: ExtractionOptions, log: LogFn,
                   captcha_handler: CaptchaHandler | None,
                   cancel_event: threading.Event | None = None,
                   login_handler: LoginHandler | None = None) -> dict[str, list[dict]]:
    """Extrae los elementos elegidos con el método de `opts.method`.

    - "selenium": abre el navegador visible (cualquier sitio; atiende captcha y login).
    - "bs4": requests + BeautifulSoup, sin navegador (solo sitios estáticos; el controlador lo valida).
    """
    if opts.method == "bs4":
        log("Extracción con BeautifulSoup (requests): no se abre el navegador.")
        with RequestsSession(log, cancel_event) as session:
            session.open(opts.url)
            results = _extract_from(session, opts, log)
    else:
        from .browser import BrowserSession

        log("Extracción con Selenium (navegador visible).")
        with BrowserSession(opts.browser, log, captcha_handler, cancel_event, login_handler) as session:
            session.open(opts.url, wait=opts.wait_seconds)
            if session.login_performed:
                log(f"Sesión iniciada; se extrae desde el sitio de destino: {session.current_url}")
            session.scroll(opts.scroll_times, opts.scroll_pause)
            session.ensure_no_captcha()
            results = _extract_from(session, opts, log)
    results = _clean(results, opts, log)
    for key, recs in results.items():
        log(f"  {key}: {len(recs)} registro(s)")
    return results


def _extract_from(session: ExtractionSession, opts: ExtractionOptions, log: LogFn) -> dict[str, list[dict]]:
    """Extrae de la página ya cargada en `session` (una o varias páginas)."""
    if opts.max_pages > 1:
        return _extract_paginated(session, opts, log)
    log("Extrayendo elementos del HTML cargado...")
    stats: dict[str, int] = {}
    results = extractor.extract(session.page_html(), session.current_url,
                                opts.selected, opts.custom_selector, stats)
    _log_duplicates(stats, log)
    return _stamp(results, opts, log)


# ------------------------------------------------------------------ paginación
def _merge_page(acc: dict[str, list[dict]], seen: dict[str, set], new: dict[str, list[dict]], page: int,
                stats: dict[str, int] | None = None) -> int:
    """Agrega los registros de una página (con columna «pagina»), omitiendo los ya vistos
    en páginas anteriores (p. ej. el menú que se repite). Devuelve cuántos agregó."""
    added = 0
    for key, recs in new.items():
        bucket = acc.setdefault(key, [])
        known = seen.setdefault(key, set())
        fresh: set[str] = set()
        for rec in recs:
            sig = extractor.record_signature(rec)
            if sig in known:
                if stats is not None:
                    stats["entre páginas"] = stats.get("entre páginas", 0) + 1
                continue
            fresh.add(sig)
            bucket.append({**rec, "pagina": page})
            added += 1
        known |= fresh
    return added


def _stamp(results: dict[str, list[dict]], opts: ExtractionOptions, log: LogFn) -> dict[str, list[dict]]:
    """Si se pidió, agrega a cada registro la hora de extracción (CDMX) y el método usado."""
    if not opts.stamp:
        return results
    out = extractor.stamp_records(results, METHOD_NAMES.get(opts.method, opts.method))
    log("Se agregó a cada registro la hora de extracción (Ciudad de México) y el método usado.")
    return out


def _clean(results: dict[str, list[dict]], opts: ExtractionOptions, log: LogFn) -> dict[str, list[dict]]:
    """Aplica la limpieza de datos (pandas) elegida por el usuario sobre el resultado final."""
    if not opts.clean:
        return results
    from .cleaning import clean_results

    cleaned, report = clean_results(results, opts.clean)
    log(f"Limpieza de datos: {report.summary()}")
    return cleaned


def _log_duplicates(stats: dict[str, int], log: LogFn) -> None:
    total = sum(stats.values())
    if total:
        detalle = ", ".join(f"{k}: {n}" for k, n in stats.items())
        log(f"Datos repetidos omitidos: {total} ({detalle})")
    else:
        log("Datos repetidos omitidos: 0")


def _extract_paginated(session: ExtractionSession, opts: ExtractionOptions, log: LogFn) -> dict[str, list[dict]]:
    """Recorre hasta `opts.max_pages` páginas y devuelve los resultados combinados."""
    stats: dict[str, int] = {}

    def extract_now() -> dict[str, list[dict]]:
        res = extractor.extract(session.page_html(), session.current_url,
                                opts.selected, opts.custom_selector, stats)
        if opts.stamp:  # cada página lleva la hora en que se extrajo
            res = extractor.stamp_records(res, METHOD_NAMES.get(opts.method, opts.method))
        return res

    def detect():
        return pagination.detect_pagination(BeautifulSoup(session.page_html(), "html.parser"),
                                            session.current_url)

    def settle() -> None:
        session.pause(opts.wait_seconds)
        session.ensure_no_captcha()
        session.scroll(opts.scroll_times, opts.scroll_pause)

    first = detect()
    log(f"Paginación: se recorrerán hasta {opts.max_pages} página(s).")
    if first is None:
        log("Paginación: no se encontró paginación en esta página; se extrae solo la actual.")
        log("Extrayendo elementos del HTML cargado...")
        res = extract_now()
        _log_duplicates(stats, log)
        return res

    # --- «cargar más»: el contenido se acumula en la misma página ---
    if first.kind == "load_more":
        for n in range(2, opts.max_pages + 1):
            before = hashlib.md5(session.page_html().encode("utf-8", "ignore")).hexdigest()
            if not session.click_matching(pagination.LOAD_MORE_PATTERN):
                log("Paginación: ya no hay botón «cargar más».")
                break
            log(f"Paginación: «cargar más» {n - 1}/{opts.max_pages - 1}")
            settle()
            if hashlib.md5(session.page_html().encode("utf-8", "ignore")).hexdigest() == before:
                log("Paginación: el contenido no cambió; se detiene.")
                break
        log("Extrayendo elementos del HTML cargado...")
        res = extract_now()
        _log_duplicates(stats, log)
        return res

    # --- «siguiente»: una extracción por página ---
    results: dict[str, list[dict]] = {}
    seen: dict[str, set] = {}
    visited = {session.current_url.rstrip("/")}
    log("Extrayendo elementos del HTML cargado (página 1)...")
    _merge_page(results, seen, extract_now(), 1, stats)

    for page in range(2, opts.max_pages + 1):
        info = detect()
        if info is None or info.kind == "load_more":
            log(f"Paginación: no hay página siguiente; se recorrieron {page - 1} página(s).")
            break
        before = hashlib.md5(session.page_html().encode("utf-8", "ignore")).hexdigest()
        if info.kind == "next_link" and info.next_url:
            if info.next_url.rstrip("/") in visited:
                log("Paginación: la página siguiente ya fue visitada (ciclo); se detiene.")
                break
            log(f"Paginación: página {page}/{opts.max_pages} -> {info.next_url}")
            session.open(info.next_url, wait=opts.wait_seconds)
            session.scroll(opts.scroll_times, opts.scroll_pause)
        else:
            if not session.click_matching(pagination.NEXT_PATTERN, pagination.NEXT_LABEL_PATTERN,
                                          pagination.NOT_PAGINATION_LABEL):
                log("Paginación: no se pudo hacer clic en «siguiente»; se detiene.")
                break
            log(f"Paginación: página {page}/{opts.max_pages} (clic en «siguiente»)")
            settle()
        now = session.current_url.rstrip("/")
        if hashlib.md5(session.page_html().encode("utf-8", "ignore")).hexdigest() == before and now in visited:
            log("Paginación: la página no cambió; se detiene.")
            break
        visited.add(now)
        added = _merge_page(results, seen, extract_now(), page, stats)
        log(f"Paginación: página {page} aportó {added} registro(s) nuevo(s).")
    _log_duplicates(stats, log)
    return results
