"""Señales de que una página es un desafío anti-bot o un captcha (sin Selenium).

Las usan tanto el navegador (core/browser.py) como la extracción con requests
(core/static_session.py).
"""
from __future__ import annotations

# Señales fuertes: la página es un desafío o bloqueo.
TITLE_MARKERS = (
    "just a moment", "attention required", "un momento", "verifying you are human",
    "verificando", "access denied", "acceso denegado", "are you a robot",
    "captcha", "security check", "ddos protection",
)
BODY_MARKERS = (
    "verify you are human", "verifica que eres humano", "unusual traffic",
    "tráfico inusual", "i'm not a robot", "no soy un robot", "complete the security check",
    "checking your browser", "press & hold", "please enable cookies and reload",
)


def detect_block(title: str, body_text: str) -> str | None:
    """Devuelve el motivo si el título o el texto indican un desafío/bloqueo, o None."""
    low_title = (title or "").lower()
    for m in TITLE_MARKERS:
        if m in low_title:
            return f"El título de la página indica un desafío: «{title}»"
    low = (body_text or "").lower()
    for m in BODY_MARKERS:
        if m in low:
            return f"La página muestra el mensaje «{m}»"
    return None
