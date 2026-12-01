"""Gestión del navegador Selenium (siempre visible) y detección de captchas."""
from __future__ import annotations

import threading
import time
from typing import Callable

from selenium import webdriver
from selenium.common.exceptions import WebDriverException
from selenium.webdriver.common.by import By

from . import login
from .blocking import BODY_MARKERS, TITLE_MARKERS, detect_block  # noqa: F401 - se reexportan
from .errors import BrowserError, ScrapingCancelled  # noqa: F401 - se reexportan

LogFn = Callable[[str], None]
# Recibe el motivo y devuelve True para continuar o False para abortar.
CaptchaHandler = Callable[[str], bool]
# Recibe (url, error_previo) y devuelve un login.LoginResponse.
LoginHandler = Callable[[str, str], "login.LoginResponse"]


# Widgets de captcha (señal débil: solo cuenta si la página casi no tiene contenido).
WIDGET_SELECTORS = (
    "iframe[src*='recaptcha']", "iframe[src*='hcaptcha']",
    "iframe[src*='challenges.cloudflare.com']", ".g-recaptcha", ".h-captcha",
    ".cf-turnstile", "#cf-challenge-running", "#challenge-form", "#px-captcha",
)
# Desafío visible interactivo (señal fuerte).
CHALLENGE_SELECTORS = (
    "iframe[src*='recaptcha/api2/bframe']", "iframe[title*='recaptcha challenge']",
    "iframe[src*='hcaptcha.com'][src*='challenge']", "#cf-challenge-running",
)


class BrowserSession:
    """Envuelve un webdriver visible y expone operaciones de alto nivel."""

    def __init__(self, browser: str = "chrome", log: LogFn = print,
                 captcha_handler: CaptchaHandler | None = None,
                 cancel_event: threading.Event | None = None,
                 login_handler: LoginHandler | None = None) -> None:
        self.browser = browser.lower()
        self.log = log
        self.captcha_handler = captcha_handler
        self.login_handler = login_handler
        self.login_performed = False
        self.cancel_event = cancel_event or threading.Event()
        self.driver = None

    # ---------------------------------------------------------------- ciclo
    def start(self) -> None:
        """Abre el navegador en modo visible (nunca headless)."""
        try:
            if self.browser == "firefox":
                opts = webdriver.FirefoxOptions()
                self.driver = webdriver.Firefox(options=opts)
            elif self.browser == "edge":
                opts = webdriver.EdgeOptions()
                opts.add_argument("--start-maximized")
                self.driver = webdriver.Edge(options=opts)
            else:
                opts = webdriver.ChromeOptions()
                opts.add_argument("--start-maximized")
                opts.add_argument("--lang=es-MX")
                opts.add_experimental_option("excludeSwitches", ["enable-automation"])
                self.driver = webdriver.Chrome(options=opts)
        except WebDriverException as exc:
            raise BrowserError(
                f"No se pudo iniciar {self.browser}. Verifica que el navegador esté "
                f"instalado (Selenium Manager descarga el driver automáticamente).\n{exc.msg}"
            ) from exc
        self.log(f"Navegador {self.browser} iniciado (modo visible).")

    def close(self) -> None:
        if self.driver is not None:
            try:
                self.driver.quit()
            except WebDriverException:
                pass
            self.driver = None

    def __enter__(self) -> "BrowserSession":
        self.start()
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ----------------------------------------------------------- navegación
    def _check_cancel(self) -> None:
        if self.cancel_event.is_set():
            raise ScrapingCancelled("Operación cancelada por el usuario.")

    def _sleep(self, seconds: float) -> None:
        """Espera en pequeños pasos para poder cancelar."""
        end = time.time() + seconds
        while time.time() < end:
            self._check_cancel()
            time.sleep(0.2)

    def open(self, url: str, wait: float = 3.0) -> None:
        self._check_cancel()
        self.log(f"Abriendo {url} ...")
        try:
            self.driver.get(url)
        except WebDriverException as exc:
            raise BrowserError(f"No se pudo cargar la URL: {exc.msg}") from exc
        self._sleep(wait)
        self.ensure_no_captcha()
        self.ensure_logged_in()

    def scroll(self, times: int, pause: float = 1.5) -> None:
        """Hace scroll hasta el final varias veces (scroll infinito / lazy load)."""
        if times <= 0:
            return
        last_height = self.driver.execute_script("return document.body.scrollHeight;")
        for i in range(1, times + 1):
            self._check_cancel()
            self.driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
            self._sleep(pause)
            self.ensure_no_captcha()
            new_height = self.driver.execute_script("return document.body.scrollHeight;")
            self.log(f"Scroll {i}/{times}: altura {last_height} -> {new_height}")
            if new_height == last_height:
                self.log("No hay más contenido nuevo; se detiene el scroll.")
                break
            last_height = new_height
        self.driver.execute_script("window.scrollTo(0, 0);")

    def page_html(self) -> str:
        return self.driver.page_source

    @property
    def current_url(self) -> str:
        return self.driver.current_url

    def pause(self, seconds: float) -> None:
        """Espera cancelable."""
        self._sleep(seconds)

    _CLICK_JS = """
    const re = new RegExp(arguments[0], 'i');
    const labelRe = arguments[1] ? new RegExp(arguments[1], 'i') : null;
    const notRe = arguments[2] ? new RegExp(arguments[2], 'i') : null;
    const bad = '[class*=carousel],[class*=slider],[class*=swiper],[class*=slick]';
    const pri = '[class*="paginat" i],[class*="pager" i],nav[aria-label*="agin" i]';
    const all = [...document.querySelectorAll('a,button,[role=button],input[type=button],input[type=submit]')];
    const cls = e => String(e.className || '') + ' ' + String(e.parentElement ? e.parentElement.className : '');
    const ok = e => e.offsetParent !== null && !e.disabled && e.getAttribute('aria-disabled') !== 'true'
                    && !e.closest(bad) && !/disabled/i.test(cls(e));
    const txt = e => (e.innerText || e.value || '').trim();
    const lbl = e => (e.getAttribute('aria-label') || e.title || '');
    for (const group of [all.filter(e => e.closest(pri)), all]) {
      for (const el of group) {
        if (!ok(el)) continue;
        const byText = re.test(txt(el));
        const byLabel = labelRe && labelRe.test(lbl(el)) && !(notRe && notRe.test(lbl(el)));
        if (byText || byLabel) { el.scrollIntoView({block: 'center'}); el.click(); return true; }
      }
    }
    return false;
    """

    def click_matching(self, pattern: str, label_pattern: str | None = None,
                       not_pattern: str | None = None) -> bool:
        """Hace clic en el primer botón/enlace visible cuyo texto coincide. True si hizo clic."""
        self._check_cancel()
        try:
            return bool(self.driver.execute_script(self._CLICK_JS, pattern, label_pattern, not_pattern))
        except WebDriverException as exc:
            self.log(f"No se pudo hacer clic: {exc.msg}")
            return False

    # -------------------------------------------------------------- captcha
    def detect_captcha(self) -> str | None:
        """Devuelve el motivo si la página parece un captcha/bloqueo, o None."""
        d = self.driver
        try:
            body_text = d.find_element(By.TAG_NAME, "body").text or ""
            reason = detect_block(d.title or "", body_text)
            if reason:
                return reason

            for sel in CHALLENGE_SELECTORS:
                for el in d.find_elements(By.CSS_SELECTOR, sel):
                    if el.is_displayed() and el.size.get("height", 0) > 150:
                        return "Hay un desafío captcha visible"

            # Widget de captcha en una página casi vacía = probablemente bloqueo.
            if len(body_text.strip()) < 800:
                for sel in WIDGET_SELECTORS:
                    if d.find_elements(By.CSS_SELECTOR, sel):
                        return "Se detectó un widget de captcha en una página casi vacía"
        except WebDriverException:
            return None
        return None

    def ensure_no_captcha(self, max_rounds: int = 5) -> None:
        """Si hay captcha, pide intervención humana y vuelve a comprobar."""
        for _ in range(max_rounds):
            self._check_cancel()
            reason = self.detect_captcha()
            if reason is None:
                return
            self.log(f"⚠ Posible captcha/bloqueo: {reason}")
            if self.captcha_handler is None:
                raise BrowserError(f"Captcha detectado y no hay manejador: {reason}")
            proceed = self.captcha_handler(reason)
            if not proceed:
                raise ScrapingCancelled("El usuario canceló al detectarse un captcha.")
            self._sleep(1.5)  # deja que la página se actualice tras resolverlo
        self.log("Se alcanzó el máximo de reintentos de captcha; se continúa de todos modos.")

    # ---------------------------------------------------------------- login
    def ensure_logged_in(self, max_attempts: int = 3) -> None:
        """Si la página es un login, pide credenciales (o login manual) y espera el resultado."""
        if self.login_handler is None or not login.is_login_page(self.driver):
            return
        self.log("Se detectó una página de inicio de sesión.")
        error = ""
        for _ in range(max_attempts):
            self._check_cancel()
            resp = self.login_handler(self.driver.current_url, error)
            if resp.action == "cancel":
                raise ScrapingCancelled("El usuario canceló el inicio de sesión.")
            if resp.action == "skip":
                self.log("Se continúa sin iniciar sesión (se usará la página de login tal cual).")
                return
            if resp.action == "credentials":
                try:
                    login.fill_and_submit(self.driver, resp.username, resp.password)
                    self.log("Credenciales enviadas; esperando respuesta del sitio...")
                except login.LoginFormNotFound as exc:
                    error = str(exc)
                    continue
                except WebDriverException as exc:
                    error = f"No se pudo completar el formulario: {exc.msg}"
                    continue
            else:
                self.log("Esperando a que el usuario inicie sesión manualmente en el navegador...")
            if self._wait_login_done():
                self.login_performed = True
                self.log("Inicio de sesión completado; se continúa con el sitio de destino.")
                self.ensure_no_captcha()
                return
            error = "El sitio sigue mostrando la página de inicio de sesión. Revisa las credenciales."
        raise BrowserError("No se pudo iniciar sesión después de varios intentos.")

    def _wait_login_done(self, timeout: float = 15.0) -> bool:
        """Espera a que desaparezca el formulario de login (True = sesión iniciada)."""
        self._sleep(2.0)
        self.ensure_no_captcha()  # el sitio puede pedir captcha tras enviar el formulario
        end = time.time() + timeout
        while time.time() < end:
            self._check_cancel()
            if not login.is_login_page(self.driver):
                self._sleep(1.0)  # deja cargar la página de destino
                return True
            time.sleep(0.5)
        return False

    def requests_session(self):
        """requests.Session con las cookies y el User-Agent del navegador (sesión autenticada)."""
        import requests
        s = requests.Session()
        ua = self.driver.execute_script("return navigator.userAgent;")
        s.headers.update({"User-Agent": ua, "Accept-Language": "es-MX,es;q=0.9,en;q=0.8"})
        for c in self.driver.get_cookies():
            s.cookies.set(c["name"], c["value"], domain=c.get("domain"), path=c.get("path", "/"))
        return s
