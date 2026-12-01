"""Controlador compartido por las interfaces (Tkinter y Streamlit).

Concentra TODO el comportamiento de la aplicación: hilo de trabajo, avisos de
captcha / login que esperan al usuario, historial, bitácora, registro y
resultados. Las interfaces solo dibujan este estado y le envían acciones, por
eso ambas se comportan igual.

Es seguro entre hilos: el hilo de trabajo escribe el estado y la interfaz lo lee.
"""
from __future__ import annotations

import threading
from typing import Any, Callable

from . import pipeline
from .activity_log import (ANALISIS, AUTENTICACION, CANCELACION, CAPTCHA, EXTRACCION,
                           HISTORIAL, PAGINACION, SISTEMA, ActivityEntry, ActivityLog, classify)
from .compare import Comparison, diff_reports
from .errors import BrowserError, ScrapingCancelled
from .history import AnalysisHistory
from .login import LoginResponse
from .models import METHOD_LABELS, AnalysisReport, ExtractionOptions, PaginationInfo

MAX_PAGES_LIMIT = 100


def _norm_url(url: str) -> str:
    return url.strip().rstrip("/").lower()

PROMPT_TIMEOUT = 900.0  # segundos que se espera al usuario antes de cancelar solo

_LOGIN_MESSAGES = {
    "credentials": "El usuario ingresó credenciales; se enviarán al formulario del navegador",
    "manual": "El usuario inició sesión manualmente en el navegador",
    "skip": "El usuario eligió analizar solo la página de login, sin iniciar sesión",
    "cancel": "El usuario canceló el inicio de sesión",
}


class Prompt:
    """Aviso que bloquea al hilo de trabajo hasta que el usuario responde."""

    def __init__(self, kind: str, data: dict) -> None:
        self.kind = kind            # "captcha" | "login"
        self.data = data
        self.event = threading.Event()
        self.response: Any = None

    def resolve(self, response: Any) -> None:
        self.response = response
        self.event.set()


class AppController:
    def __init__(self, run_analysis: Callable | None = None,
                 run_extraction: Callable | None = None,
                 prompt_timeout: float = PROMPT_TIMEOUT) -> None:
        # Inyectables para pruebas sin navegador
        self._run_analysis = run_analysis or pipeline.run_analysis
        self._run_extraction = run_extraction or pipeline.run_extraction
        self._prompt_timeout = prompt_timeout

        self._lock = threading.RLock()
        self._thread: threading.Thread | None = None
        self.cancel_event = threading.Event()

        self.history = AnalysisHistory()
        self.activity = ActivityLog()
        self.logs: list[str] = []
        self.results: dict[str, list[dict]] = {}
        self.results_url = ""        # sitio al que pertenecen los resultados actuales
        self.report_text = ""
        self.report_obj: AnalysisReport | None = None      # reporte mostrado, estructurado
        self.report_note = ""                              # p. ej. «Análisis guardado …»
        self.report_comparison: Comparison | None = None   # comparación con el análisis anterior
        self.last_url = ""
        # Paginación detectada en el último análisis consultado y la URL a la que corresponde
        self.pagination: PaginationInfo | None = None
        self.pagination_url = ""
        # Último análisis consultado (tipo de sitio y métodos de extracción permitidos) y su URL
        self.analysis: AnalysisReport | None = None
        self.analysis_url = ""

        self.busy = False
        self.pending: Prompt | None = None
        self.last_error: str | None = None
        self.error_count = 0
        self.completion: str | None = None   # aviso «terminó la extracción» pendiente de mostrar
        self.completion_version = 0

        # Contadores de versión: las interfaces comparan para saber qué redibujar
        self.report_version = 0
        self.history_version = 0
        self.results_version = 0

        self.record(SISTEMA, "Aplicación iniciada")

    # ------------------------------------------------------------ utilidades
    @staticmethod
    def validate_url(url: str) -> str | None:
        """Devuelve un mensaje de error o None si la URL es válida."""
        url = url.strip()
        if not url.lower().startswith(("http://", "https://")) or len(url) < 10:
            return "Ingresa una URL completa que empiece con http:// o https://"
        return None

    def pagination_for(self, url: str) -> PaginationInfo | None:
        """Paginación detectada para esta URL (None si no se analizó o no tiene).

        Las interfaces habilitan «Páginas máx.» solo cuando esto devuelve algo.
        """
        with self._lock:
            if self.pagination is not None and _norm_url(url) == _norm_url(self.pagination_url):
                return self.pagination
            # Sitio analizado antes (y luego se analizó otro): se recupera del historial
            saved = self.history.latest_for(url, _norm_url)
            return saved.report.pagination if saved is not None else None

    def analysis_for(self, url: str) -> AnalysisReport | None:
        """Análisis que corresponde a esta URL (None si nunca se analizó).

        Si el último análisis es de otro sitio, se recupera el más reciente de esta URL del historial.
        """
        with self._lock:
            if self.analysis is not None and _norm_url(url) == _norm_url(self.analysis_url):
                return self.analysis
            saved = self.history.latest_for(url, _norm_url)
            return saved.report if saved is not None else None

    def methods_for(self, url: str) -> list[str]:
        """Métodos de extracción permitidos para la URL: ["selenium"] o ["selenium", "bs4"].

        Sin análisis previo solo se permite Selenium. BeautifulSoup solo en sitios estáticos.
        """
        rep = self.analysis_for(url)
        return rep.extraction_methods if rep is not None else ["selenium"]

    def record(self, tipo: str, mensaje: str) -> ActivityEntry:
        """Anota una actividad en la bitácora (hora de Ciudad de México)."""
        with self._lock:
            return self.activity.add(tipo, mensaje)

    def log(self, text: str) -> None:
        """Línea de registro; además se clasifica y pasa a la bitácora."""
        with self._lock:
            self.logs.append(text)
            self.activity.add(classify(text), text)

    def logs_since(self, idx: int) -> list[str]:
        with self._lock:
            return self.logs[idx:]

    def activity_since(self, idx: int) -> list[ActivityEntry]:
        with self._lock:
            return self.activity.all()[idx:]

    def activity_text(self) -> str:
        with self._lock:
            return self.activity.to_text()

    def clear_activity(self) -> None:
        with self._lock:
            self.activity.clear()

    def dismiss_error(self) -> None:
        with self._lock:
            self.last_error = None

    def _set_report(self, text: str, report: AnalysisReport | None = None, note: str = "",
                    comparison: Comparison | None = None) -> None:
        """Fija el reporte mostrado. `report`/`note`/`comparison` son la versión estructurada
        (la usa la interfaz web para darle formato); `text` sigue siendo la versión en texto."""
        with self._lock:
            self.report_text = text
            self.report_obj = report
            self.report_note = note
            self.report_comparison = comparison
            self.report_version += 1

    # --------------------------------------------------------- hilo de trabajo
    def _begin(self) -> bool:
        with self._lock:
            if self.busy:
                return False
            self.busy = True
            self.last_error = None
        self.cancel_event.clear()
        return True

    def _start(self, task: Callable[[], None], on_abort: Callable[[], None] | None = None) -> None:
        self._thread = threading.Thread(target=self._guarded, args=(task, on_abort), daemon=True)
        self._thread.start()

    def _guarded(self, task: Callable[[], None], on_abort: Callable[[], None] | None) -> None:
        try:
            task()
        except ScrapingCancelled as exc:
            self.log(f"Cancelado: {exc}")
            if on_abort:
                on_abort()
        except BrowserError as exc:
            self._fail(str(exc), on_abort)
        except Exception as exc:  # noqa: BLE001 - se muestra al usuario
            self._fail(f"{type(exc).__name__}: {exc}", on_abort)
        finally:
            with self._lock:
                self.busy = False
                self.pending = None

    def _fail(self, message: str, on_abort: Callable[[], None] | None) -> None:
        self.log(f"ERROR: {message}")
        with self._lock:
            self.last_error = message
            self.error_count += 1
        if on_abort:
            on_abort()

    # ---------------------------------------------------------------- acciones
    def start_analysis(self, url: str, browser: str) -> bool:
        """Inicia un análisis (siempre con el navegador visible). False si ya hay una tarea."""
        if not self._begin():
            return False
        url = url.strip()
        self.last_url = url
        self._discard_results_if_new_site(url)
        self._set_report("Analizando...")
        self.record(ANALISIS, f"Análisis con navegador ({browser}) iniciado para {url}")

        def task() -> None:
            report = self._run_analysis(url, browser, self.log, self._captcha_handler,
                                        self.cancel_event, login_handler=self._login_handler)
            self._finish_report(report, url)

        self._start(task, on_abort=lambda: self._set_report(
            "El análisis no se completó. Revisa el registro para ver el motivo."))
        return True

    def analyzed_entry(self, url: str):
        """Entrada del historial con el análisis más reciente de esta URL (None si nunca se analizó).

        Las interfaces habilitan «Analizar de nuevo y comparar» solo cuando esto devuelve algo.
        """
        with self._lock:
            return self.history.latest_for(url, _norm_url)

    def start_reanalysis(self, url: str, browser: str) -> bool:
        """Vuelve a analizar un sitio ya analizado y compara el resultado con el análisis guardado.

        False si ya hay una tarea en curso o si el sitio no estaba en el historial.
        """
        url = url.strip()
        previous = self.analyzed_entry(url)
        if previous is None or not self._begin():
            return False
        self.last_url = url
        self._discard_results_if_new_site(url)
        self._set_report("Analizando de nuevo para comparar con el análisis guardado...")
        self.record(ANALISIS, f"Nuevo análisis con navegador ({browser}) iniciado para {url}; "
                              f"se comparará con el del {previous.stamp}")

        def task() -> None:
            report = self._run_analysis(url, browser, self.log, self._captcha_handler,
                                        self.cancel_event, login_handler=self._login_handler)
            self._finish_report(report, url, previous=previous)

        self._start(task, on_abort=lambda: self._set_report(
            "El nuevo análisis no se completó. Revisa el registro para ver el motivo."))
        return True

    def analyze_or_reuse(self, url: str, browser: str) -> str | None:
        """Valida el historial antes de analizar.

        Si el sitio ya se analizó, NO se vuelve a analizar: se carga el análisis guardado y se
        devuelve el mensaje que las interfaces muestran al usuario. Si no estaba, inicia el
        análisis y devuelve None. (Para volver a analizar un sitio hay que quitarlo del historial.)
        """
        url = url.strip()
        with self._lock:
            if self.busy:
                return None
            saved = self.history.latest_for(url, _norm_url)
        if saved is None:
            self.start_analysis(url, browser)
            return None
        self.last_url = url
        self._discard_results_if_new_site(url)
        self.view_history(saved.id)
        self.record(HISTORIAL, f"El sitio {url} ya se había analizado ({saved.stamp}); no se repitió el análisis")
        return (f"Este sitio ya se analizó el {saved.stamp} (sitio {saved.report.site_type or 'sin determinar'}). "
                "Se cargó el análisis guardado del historial y ya puedes extraer datos. "
                "Si quieres analizarlo otra vez y comparar los resultados, usa «Analizar de nuevo y comparar».")

    def start_extraction(self, opts: ExtractionOptions) -> bool:
        """Inicia una extracción con el navegador visible. False si ya hay una tarea."""
        if not self._begin():
            return False
        self.last_url = opts.url
        # «Páginas máx.» solo vale si el análisis detectó paginación para esta URL
        opts.max_pages = max(1, min(int(opts.max_pages), MAX_PAGES_LIMIT))
        if opts.max_pages > 1 and self.pagination_for(opts.url) is None:
            opts.max_pages = 1
        from .cleaning import CLEANING_CATALOG
        opts.clean = [k for k in opts.clean if k in CLEANING_CATALOG]
        with self._lock:
            current = self.analysis is not None and _norm_url(opts.url) == _norm_url(self.analysis_url)
            saved = None if current else self.history.latest_for(opts.url, _norm_url)
        if saved is not None:
            self.record(HISTORIAL, f"Se recuperó el análisis guardado ({saved.stamp}) de {saved.url} "
                                   f"para la extracción (sitio {saved.report.site_type or 'sin determinar'})")
        # BeautifulSoup solo si el análisis determinó que el sitio es estático
        if opts.method not in self.methods_for(opts.url):
            if opts.method == "bs4":
                self.record(EXTRACCION, "BeautifulSoup no está disponible para este sitio "
                                        "(analízalo primero y debe ser estático); se usa Selenium")
            opts.method = "selenium"
        what = ", ".join(opts.selected + ([f"css: {opts.custom_selector}"] if opts.custom_selector else []))
        paginas = f"; páginas máx.: {opts.max_pages}" if opts.max_pages > 1 else ""
        self.record(EXTRACCION, f"Extracción iniciada para {opts.url} (método: {METHOD_LABELS[opts.method]}; "
                                f"elementos: {what}{paginas}"
                                f"{'; con hora y método en cada registro' if opts.stamp else ''}"
                                f"{'; limpieza: ' + ', '.join(opts.clean) if opts.clean else ''})")

        def task() -> None:
            data = self._run_extraction(opts, self.log, self._captcha_handler,
                                        self.cancel_event, login_handler=self._login_handler)
            self._finish_results(data, opts.method)

        self._start(task)
        return True

    def take_completion(self) -> str | None:
        """Mensaje de «extracción terminada» (una sola vez); None si no hay ninguno pendiente."""
        with self._lock:
            msg, self.completion = self.completion, None
            return msg

    def signature(self) -> tuple:
        """Huella del estado visible; si cambia, la interfaz debe redibujarse."""
        with self._lock:
            p = self.pending
            return (self.busy, id(p) if p else None, self.report_version, self.history_version,
                    self.results_version, len(self.logs), len(self.activity), self.error_count,
                    self.completion_version)

    def cancel(self) -> None:
        if not self.busy:
            return
        self.cancel_event.set()
        self.log("Cancelando...")
        # Si el hilo espera una respuesta del usuario, se le libera
        p = self._take_pending()
        if p is not None:
            p.resolve(False if p.kind == "captcha" else LoginResponse("cancel"))

    def _finish_report(self, report: AnalysisReport, typed_url: str = "", previous=None) -> None:
        text = report.to_text()
        diffs = None
        cmp = None
        if previous is not None:
            cmp = diff_reports(previous.report, report, previous.stamp)
            diffs = cmp.total
            text += "\n\n" + cmp.to_text()
        self._set_report(text, report, comparison=cmp)
        with self._lock:
            self.history.add(report, typed_url)
            self.history_version += 1
            self.pagination = report.pagination
            self.pagination_url = typed_url or report.url
            self.analysis = report
            self.analysis_url = typed_url or report.url
        if report.pagination is not None:
            self.record(PAGINACION, f"Paginación detectada ({report.pagination.label}): "
                                    "se habilitó «Páginas máx.» en las opciones de navegador")
        metodos = " y ".join(METHOD_LABELS[m].split(" (")[0] for m in report.extraction_methods)
        self.record(ANALISIS, f"Análisis finalizado: {len(report.findings)} mecanismo(s) detectado(s); "
                              f"sitio {report.site_type or 'sin determinar'}; extracción con: {metodos}")
        self.record(HISTORIAL, "Análisis guardado en el historial")
        if diffs is not None:
            self.record(ANALISIS, "Comparación con el análisis anterior: "
                                  + (f"{diffs} diferencia(s)" if diffs else "sin cambios"))

    def _discard_results_if_new_site(self, url: str) -> None:
        """Al analizar un sitio distinto se eliminan los resultados de la extracción anterior.

        El historial de análisis NO se toca. Si se vuelve a analizar el mismo sitio,
        los resultados se conservan porque siguen siendo de ese sitio.
        """
        with self._lock:
            if not self.results or _norm_url(url) == _norm_url(self.results_url):
                return
            previo = self.results_url
            self.results = {}
            self.results_url = ""
            self.results_version += 1
        self.record(EXTRACCION, f"Resultados de la extracción de {previo} eliminados al analizar un "
                                "sitio nuevo (el historial de análisis se conserva)")

    def _finish_results(self, data: dict[str, list[dict]], method: str = "selenium") -> None:
        total = sum(len(v) for v in data.values())
        metodo = METHOD_LABELS.get(method, method).split(" (")[0]
        if total:
            msg = (f"La extracción de datos terminó: {total} registro(s) en {len(data)} tipo(s) de elemento "
                   f"(método: {metodo}). Revísalos en «Resultados» y expórtalos cuando quieras.")
        else:
            msg = (f"La extracción de datos terminó, pero no se encontró ningún registro (método: {metodo}). "
                   "Revisa los elementos elegidos o el sitio.")
        with self._lock:
            self.results = data
            self.results_url = self.last_url
            self.results_version += 1
            self.completion = msg
            self.completion_version += 1
        self.record(EXTRACCION, f"Extracción finalizada: {total} registro(s) en {len(data)} tipo(s) de elemento")

    # ------------------------------------------ avisos que esperan al usuario
    def _ask(self, prompt: Prompt, default: Any) -> Any:
        """Llamado desde el hilo de trabajo: publica el aviso y espera la respuesta."""
        with self._lock:
            self.pending = prompt
        answered = prompt.event.wait(self._prompt_timeout)
        with self._lock:
            if self.pending is prompt:
                self.pending = None
        if not answered:
            self.record(CANCELACION, "Sin respuesta del usuario a tiempo; se cancela la operación")
            return default
        return prompt.response

    def _take_pending(self, kind: str | None = None) -> Prompt | None:
        """Retira el aviso pendiente (así la interfaz no lo muestra dos veces)."""
        with self._lock:
            p = self.pending
            if p is None or (kind is not None and p.kind != kind):
                return None
            self.pending = None
            return p

    def _captcha_handler(self, reason: str) -> bool:
        self.record(CAPTCHA, f"Se solicitó intervención humana: {reason}")
        return bool(self._ask(Prompt("captcha", {"reason": reason}), default=False))

    def _login_handler(self, url: str, error: str = "") -> LoginResponse:
        self.record(AUTENTICACION, f"Se solicitaron credenciales para la página de login: {url}")
        return self._ask(Prompt("login", {"url": url, "error": error}), default=LoginResponse("cancel"))

    def answer_captcha(self, ok: bool) -> bool:
        p = self._take_pending("captcha")
        if p is None:
            return False
        self.record(CAPTCHA if ok else CANCELACION,
                    "El usuario confirmó que resolvió la verificación; se continúa" if ok
                    else "El usuario canceló la operación al detectarse el captcha")
        p.resolve(bool(ok))
        return True

    def answer_login(self, resp: LoginResponse) -> bool:
        p = self._take_pending("login")
        if p is None:
            return False
        self.record(CANCELACION if resp.action == "cancel" else AUTENTICACION,
                    _LOGIN_MESSAGES.get(resp.action, "Respuesta de inicio de sesión recibida"))
        p.resolve(resp)
        return True

    # --------------------------------------------------------------- historial
    def view_history(self, entry_id: int) -> bool:
        entry = self.history.get(entry_id)
        if entry is None:
            return False
        self._set_report(f"[Análisis guardado {entry.stamp}]\n\n" + entry.report.to_text(),
                         entry.report, note=f"Análisis guardado el {entry.stamp}")
        with self._lock:
            self.pagination = entry.report.pagination
            self.pagination_url = entry.url
            self.analysis = entry.report
            self.analysis_url = entry.url
        self.record(HISTORIAL, f"Se consultó el análisis guardado de {entry.url}")
        return True

    def use_history_url(self, entry_id: int) -> str | None:
        entry = self.history.get(entry_id)
        if entry is None:
            return None
        self.record(HISTORIAL, f"URL tomada del historial: {entry.url}")
        return entry.url

    def delete_history(self, entry_id: int) -> bool:
        entry = self.history.get(entry_id)
        if entry is None:
            return False
        with self._lock:
            self.history.remove(entry_id)
            self.history_version += 1
        self.record(HISTORIAL, f"Análisis eliminado del historial: {entry.url}")
        return True

    def clear_history(self) -> None:
        with self._lock:
            self.history.clear()
            self.history_version += 1
        self.record(HISTORIAL, "Historial de análisis limpiado")
