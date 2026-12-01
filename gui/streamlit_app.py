"""Interfaz web (Streamlit) del extractor.

Hace exactamente lo mismo que la interfaz Tkinter: ambas dibujan el estado del
AppController (core/controller.py) y le envían las acciones del usuario.

Se lanza con:  python main.py --ui streamlit
o directamente: streamlit run gui/streamlit_app.py

IMPORTANTE: Selenium abre el navegador en el equipo donde corre ESTE servidor.
Para ver el navegador y resolver captchas, el servidor debe ejecutarse en tu
propio equipo (por defecto escucha solo en localhost).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

# `streamlit run` solo agrega gui/ al path; se agrega la raíz del proyecto.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import streamlit as st  # noqa: E402

from core.controller import AppController  # noqa: E402
from core.exporters import results_to_csv, results_to_json  # noqa: E402
from core.login import LoginResponse  # noqa: E402
from core.models import ELEMENT_CATALOG, METHOD_LABELS, ExtractionOptions  # noqa: E402

DEFAULT_ELEMENTS = ("links", "headers", "meta")

st.set_page_config(page_title="Extractor Web Modular", page_icon="🕸️", layout="wide")


@st.cache_resource
def get_controller() -> AppController:
    """Un único controlador mientras el servidor esté en ejecución.

    Así el historial, los resultados y la bitácora se conservan al recargar la
    página y viven "mientras el programa está en ejecución", igual que en Tkinter.
    """
    return AppController()


ctrl = get_controller()


# ------------------------------------------------------------------ estado UI
def _init_state() -> None:
    st.session_state.setdefault("url", "https://")
    st.session_state.setdefault("browser", "chrome")
    st.session_state.setdefault("method", "selenium")
    st.session_state.setdefault("wait", 3.0)
    st.session_state.setdefault("scrolls", 0)
    st.session_state.setdefault("max_pages", 1)
    if ctrl.pagination_for(st.session_state["url"]) is None:
        st.session_state["max_pages"] = 1  # sin paginación detectada la opción vale 1
    st.session_state.setdefault("custom", "")
    for spec in ELEMENT_CATALOG:
        st.session_state.setdefault(f"el_{spec.key}", spec.key in DEFAULT_ELEMENTS)


def _set_all_elements(value: bool) -> None:
    for spec in ELEMENT_CATALOG:
        st.session_state[f"el_{spec.key}"] = value


def _use_url(entry_id: int) -> None:
    url = ctrl.use_history_url(entry_id)
    if url:
        st.session_state["url"] = url


def _view_history(entry_id: int) -> None:
    if ctrl.view_history(entry_id):
        st.toast("Análisis cargado en la pestaña «Análisis».")


def _delete_history(entry_id: int) -> None:
    ctrl.delete_history(entry_id)


# ----------------------------------------------- redibujado automático (1 s)
@st.fragment(run_every=1.0)
def _poll(sig: tuple) -> None:
    """Si el estado del controlador cambió desde el último dibujo, redibuja la página.

    Mientras no haya cambios no se interrumpe lo que el usuario escribe
    (por ejemplo, la contraseña en el aviso de login).
    """
    if ctrl.signature() != sig:
        st.rerun()


# --------------------------------------------------------------------- avisos
def _render_prompt() -> None:
    prompt = ctrl.pending
    if prompt is None:
        st.session_state.pop("manual_login_for", None)
        return

    if prompt.kind == "captcha":
        with st.container(border=True):
            st.warning("**Intervención humana requerida**\n\n" + prompt.data["reason"], icon="⚠️")
            st.write("Ve a la ventana del navegador y resuelve el captcha / verificación. "
                     "Cuando la página real ya se vea, presiona **Continuar**.")
            c1, c2, _ = st.columns([1, 1, 4])
            if c1.button("Continuar", type="primary", key="captcha_ok"):
                ctrl.answer_captcha(True)
                st.rerun()
            if c2.button("Cancelar", key="captcha_cancel"):
                ctrl.answer_captcha(False)
                st.rerun()
        return

    if prompt.kind != "login":
        return

    with st.container(border=True):
        st.info("**Inicio de sesión requerido**\n\nLa página es un formulario de inicio de sesión:\n\n"
                f"`{prompt.data['url']}`", icon="🔐")

        # Segundo paso del login manual (equivale al cuadro de confirmación de Tkinter)
        if st.session_state.get("manual_login_for") == id(prompt):
            st.write("Ve a la ventana del navegador e inicia sesión (incluye verificación en dos pasos "
                     "o captcha si te lo piden). Cuando ya estés dentro del sitio, presiona **Continuar**.")
            c1, c2, _ = st.columns([1, 1, 4])
            if c1.button("Continuar", type="primary", key="manual_ok"):
                st.session_state.pop("manual_login_for", None)
                ctrl.answer_login(LoginResponse("manual"))
                st.rerun()
            if c2.button("Cancelar", key="manual_cancel"):
                st.session_state.pop("manual_login_for", None)
                ctrl.answer_login(LoginResponse("cancel"))
                st.rerun()
            return

        st.caption("Ingresa tus credenciales: se escribirán en el formulario del navegador y, una vez "
                   "dentro, se analizará el sitio al que lleva. No se guardan ni se registran en la bitácora.")
        if prompt.data.get("error"):
            st.error(prompt.data["error"])
        with st.form("login_form", clear_on_submit=True):
            user = st.text_input("Usuario / correo")
            pwd = st.text_input("Contraseña", type="password")
            c1, c2, c3, c4 = st.columns(4)
            submit = c1.form_submit_button("Iniciar sesión", type="primary")
            manual = c2.form_submit_button("Lo haré yo en el navegador")
            skip = c3.form_submit_button("Analizar solo esta página")
            cancel = c4.form_submit_button("Cancelar")

        if submit:
            if not pwd:
                st.error("Escribe la contraseña (o elige otra opción).")
            else:
                ctrl.answer_login(LoginResponse("credentials", user.strip(), pwd))
                st.rerun()
        elif manual:
            st.session_state["manual_login_for"] = id(prompt)
            st.rerun()
        elif skip:
            ctrl.answer_login(LoginResponse("skip"))
            st.rerun()
        elif cancel:
            ctrl.answer_login(LoginResponse("cancel"))
            st.rerun()


# ------------------------------------------------------------------- acciones
def _on_analyze() -> None:
    err = ctrl.validate_url(st.session_state["url"])
    if err:
        st.warning(err)
        return
    ctrl.start_analysis(st.session_state["url"], st.session_state["browser"])
    st.rerun()


def _on_extract() -> None:
    err = ctrl.validate_url(st.session_state["url"])
    if err:
        st.warning(err)
        return
    selected = [s.key for s in ELEMENT_CATALOG if st.session_state[f"el_{s.key}"]]
    custom = st.session_state["custom"].strip()
    if not selected and not custom:
        st.warning("Selecciona al menos un tipo de elemento o un selector CSS.")
        return
    opts = ExtractionOptions(
        url=st.session_state["url"].strip(), selected=selected, custom_selector=custom,
        browser=st.session_state["browser"], wait_seconds=float(st.session_state["wait"]),
        scroll_times=int(st.session_state["scrolls"]),
        max_pages=int(st.session_state["max_pages"]) if ctrl.pagination_for(st.session_state["url"]) else 1,
        method=st.session_state["method"],
    )
    ctrl.start_extraction(opts)
    st.rerun()


# ------------------------------------------------------------------- pestañas
def _short(value) -> str:
    text = json.dumps(value, ensure_ascii=False) if isinstance(value, (list, dict)) else str(value)
    return text[:300]


def _tab_history() -> None:
    entries = list(reversed(ctrl.history.all()))  # más reciente primero
    if not entries:
        st.caption("Aún no hay análisis. Los análisis se guardan aquí mientras el programa esté en ejecución.")
        return
    st.dataframe(
        [{"Hora": e.timestamp.strftime("%H:%M:%S"), "URL": e.url, "Renderizado": e.rendering,
          "Frameworks": e.frameworks, "Tipo de sitio": e.site_type_label}
         for e in entries],
        hide_index=True, use_container_width=True)
    labels = {e.id: f"{e.stamp} · {e.url}" for e in entries}
    if st.session_state.get("hist_sel") not in labels:
        st.session_state.pop("hist_sel", None)
    chosen = st.selectbox("Análisis guardado", list(labels), format_func=labels.get, key="hist_sel")
    c1, c2, c3, c4 = st.columns(4)
    c1.button("Ver análisis", on_click=_view_history, args=(chosen,), key="h_view")
    c2.button("Usar URL", on_click=_use_url, args=(chosen,), key="h_use")
    c3.button("Eliminar", on_click=_delete_history, args=(chosen,), key="h_del")
    c4.button("Limpiar historial", on_click=ctrl.clear_history, key="h_clear")


def _tab_results() -> None:
    results = ctrl.results
    if not results:
        st.caption("Aún no hay resultados. Elige los elementos y presiona «Extraer datos».")
        return
    keys = list(results)
    if st.session_state.get("res_sel") not in keys:
        st.session_state.pop("res_sel", None)  # los resultados cambiaron: selección obsoleta
    key = st.selectbox("Tipo", keys, format_func=lambda k: f"{k}  ({len(results[k])})", key="res_sel")
    records = [{col: _short(v) for col, v in rec.items()} for rec in results.get(key, [])]
    st.dataframe(records, use_container_width=True)
    c1, c2, _ = st.columns([1, 1, 4])
    c1.download_button("Exportar JSON", results_to_json(results, ctrl.results_url), "resultados.json",
                       "application/json", key="dl_json",
                       on_click=ctrl.log, args=("Exportado: resultados.json (descarga desde el navegador)",))
    c2.download_button("Exportar CSV", results_to_csv(results).encode("utf-8-sig"), "resultados.csv",
                       "text/csv", key="dl_csv",
                       on_click=ctrl.log, args=("Exportado: resultados.csv (descarga desde el navegador)",))


def _tab_activity() -> None:
    entries = ctrl.activity_since(0)
    c1, c2, _ = st.columns([1, 1, 4])
    c1.download_button("Guardar bitácora (.txt)", ctrl.activity_text() + "\n", "bitacora.txt",
                       "text/plain", key="dl_act", disabled=not entries)
    c2.button("Limpiar bitácora", on_click=ctrl.clear_activity, key="act_clear")
    if not entries:
        st.caption("La bitácora está vacía.")
        return
    st.caption("Hora de Ciudad de México · más reciente primero")
    st.dataframe(
        [{"Fecha y hora (CDMX)": e.stamp, "Tipo de actividad": e.tipo, "Detalle": e.mensaje}
         for e in reversed(entries)],
        hide_index=True, use_container_width=True)


# ----------------------------------------------------------------------- página
_init_state()
busy = ctrl.busy

with st.sidebar:
    st.header("2. Elementos a extraer")
    for spec in ELEMENT_CATALOG:
        st.checkbox(spec.label, key=f"el_{spec.key}", help=spec.description, disabled=busy)
    b1, b2 = st.columns(2)
    b1.button("Todos", on_click=_set_all_elements, args=(True,), disabled=busy, use_container_width=True)
    b2.button("Ninguno", on_click=_set_all_elements, args=(False,), disabled=busy, use_container_width=True)
    st.text_input("Selector CSS personalizado", key="custom", disabled=busy)

    st.header("Método de extracción")
    # BeautifulSoup solo se ofrece si el análisis de la URL escrita determinó que el sitio es estático
    _rep = ctrl.analysis_for(st.session_state["url"])
    _methods = _rep.extraction_methods if _rep is not None else ["selenium"]
    if st.session_state.get("method") not in _methods:
        st.session_state["method"] = "selenium"
    st.radio("Método", _methods, format_func=METHOD_LABELS.get, key="method", disabled=busy,
             label_visibility="collapsed")
    if _rep is None:
        st.caption("Analiza el sitio primero: hasta entonces solo se puede extraer con Selenium.")
    elif _rep.bs4_allowed:
        st.caption("Sitio estático: puedes extraer con BeautifulSoup o con Selenium.")
    elif _rep.site_type == "dinámico":
        st.caption("Sitio dinámico: solo se puede extraer con Selenium.")
    else:
        st.caption(f"Solo se puede extraer con Selenium: {_rep.bs4_blocked_reason}.")

    st.header("Opciones de navegador")
    st.selectbox("Navegador", ["chrome", "firefox", "edge"], key="browser", disabled=busy)
    st.number_input("Espera (s)", min_value=0.0, max_value=60.0, step=0.5, key="wait", disabled=busy)
    st.number_input("Scrolls", min_value=0, max_value=100, step=1, key="scrolls",
                    disabled=busy or st.session_state["method"] == "bs4")

    # «Páginas máx.» se habilita solo si el análisis detectó paginación para la URL escrita
    _pag = ctrl.pagination_for(st.session_state["url"])
    st.number_input("Páginas máx.", min_value=1, max_value=100, step=1, key="max_pages",
                    disabled=busy or _pag is None,
                    help="Cuántas páginas recorrer al extraer (1 = solo la actual).")
    if _pag is None:
        st.caption("Paginación no detectada (analiza el sitio primero).")
    else:
        _hint = f", {_pag.pages_text}" if _pag.pages_hint else ""
        st.caption(f"Paginación detectada: {_pag.label}{_hint}")
    st.caption("El navegador de Selenium se abre en el equipo donde corre este servidor.")

st.title("Extractor Web Modular")
st.subheader("1. Sitio a analizar")
st.text_input("URL", key="url", disabled=busy)
st.caption("El análisis siempre abre el navegador (Selenium) para detectar si el sitio es estático o dinámico.")

a1, a2, a3, _ = st.columns([1, 1, 1, 4])
if a1.button("Analizar sitio", type="primary", disabled=busy):
    _on_analyze()
if a2.button("3. Extraer datos", disabled=busy):
    _on_extract()
if a3.button("Cancelar", disabled=not busy):
    ctrl.cancel()
    st.rerun()

if busy:
    st.caption("⏳ Trabajando… el estado se actualiza solo.")

if ctrl.last_error:
    st.error(ctrl.last_error)
    st.button("Descartar error", on_click=ctrl.dismiss_error, key="err_dismiss")

_render_prompt()

tab_report, tab_hist, tab_res, tab_log, tab_act = st.tabs([
    "Análisis (mecanismos de carga)",
    f"Historial ({len(ctrl.history)})",
    f"Resultados ({sum(len(v) for v in ctrl.results.values())})",
    "Registro",
    "Bitácora",
])
with tab_report:
    if ctrl.report_text:
        st.code(ctrl.report_text, language=None)
    else:
        st.caption("Ingresa una URL y presiona «Analizar sitio».")
with tab_hist:
    _tab_history()
with tab_res:
    _tab_results()
with tab_log:
    lines = ctrl.logs_since(0)
    st.code("\n".join(lines) if lines else "(sin registros)", language=None)
with tab_act:
    _tab_activity()

_poll(ctrl.signature())
