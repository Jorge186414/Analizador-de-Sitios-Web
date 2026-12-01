"""Detección de páginas de inicio de sesión y llenado del formulario.

Las credenciales solo viven en memoria durante el envío: no se guardan,
no se escriben en el registro ni en la bitácora.
"""
from __future__ import annotations

from dataclasses import dataclass

from bs4 import BeautifulSoup


@dataclass
class LoginResponse:
    """Respuesta del usuario cuando se detecta una página de login.

    action:
      "credentials" -> usar username/password para llenar el formulario
      "manual"      -> el usuario inicia sesión él mismo en el navegador
      "skip"        -> analizar la página de login sin iniciar sesión
      "cancel"      -> abortar la operación
    """
    action: str
    username: str = ""
    password: str = ""

    def __repr__(self) -> str:  # nunca mostrar la contraseña en trazas
        return f"LoginResponse(action={self.action!r}, username={self.username!r}, password='***')"


class LoginFormNotFound(Exception):
    """No se encontró un formulario de login utilizable."""


def is_login_html(html: str) -> bool:
    """Heurística estática: un único campo de contraseña visible = login.

    Dos o más campos de contraseña suelen ser registro o cambio de contraseña.
    """
    soup = BeautifulSoup(html, "html.parser")
    fields = [i for i in soup.find_all("input", attrs={"type": "password"})
              if "display:none" not in (i.get("style") or "").replace(" ", "").lower()]
    return len(fields) == 1


# ------------------------------------------------------------------ Selenium
# (imports perezosos para poder usar is_login_html sin tener Selenium instalado)

def visible_password_fields(driver) -> list:
    from selenium.webdriver.common.by import By
    return [e for e in driver.find_elements(By.CSS_SELECTOR, "input[type='password']")
            if e.is_displayed()]


def is_login_page(driver) -> bool:
    """¿La página renderizada muestra un formulario de login (1 campo de contraseña)?"""
    try:
        return len(visible_password_fields(driver)) == 1
    except Exception:  # noqa: BLE001 - un fallo del driver equivale a "no detectado"
        return False


def fill_and_submit(driver, username: str, password: str) -> None:
    """Escribe usuario y contraseña en el formulario visible y lo envía."""
    from selenium.webdriver.common.by import By
    from selenium.webdriver.common.keys import Keys

    fields = visible_password_fields(driver)
    if len(fields) != 1:
        raise LoginFormNotFound("No se encontró el campo de contraseña en la página.")
    pwd = fields[0]

    # Campo de usuario: el input de texto/correo visible más cercano antes de la contraseña
    user_el = None
    candidates = pwd.find_elements(
        By.XPATH, "preceding::input[not(@type) or @type='text' or @type='email' or @type='tel']")
    for el in reversed(candidates):
        if el.is_displayed() and el.is_enabled():
            user_el = el
            break
    if user_el is not None and username:
        user_el.clear()
        user_el.send_keys(username)

    pwd.clear()
    pwd.send_keys(password)

    # Enviar: botón submit del formulario o tecla Enter
    forms = pwd.find_elements(By.XPATH, "ancestor::form")
    if forms:
        buttons = forms[-1].find_elements(
            By.CSS_SELECTOR, "button[type='submit'], input[type='submit'], button:not([type])")
        for b in buttons:
            if b.is_displayed() and b.is_enabled():
                try:
                    b.click()
                    return
                except Exception:  # noqa: BLE001 - se usa Enter como respaldo
                    break
    pwd.send_keys(Keys.ENTER)
