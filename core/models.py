"""Modelos de datos y catálogo de elementos extraíbles."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class ElementSpec:
    """Describe un tipo de elemento que el usuario puede extraer."""
    key: str
    label: str
    description: str


# Catálogo que alimenta la GUI y el extractor. Para agregar un nuevo tipo:
# 1) añádelo aquí, 2) implementa su función en core/extractor.py (EXTRACTORS).
ELEMENT_CATALOG: list[ElementSpec] = [
    ElementSpec("links", "Enlaces (a)", "Texto, href absoluto, title, rel"),
    ElementSpec("images", "Imágenes (img)", "src / data-src / srcset, alt, tamaño"),
    ElementSpec("ul", "Listas desordenadas (ul)", "Items de cada lista"),
    ElementSpec("ol", "Listas ordenadas (ol)", "Items de cada lista"),
    ElementSpec("li", "Items de lista (li)", "Cada li individual"),
    ElementSpec("headers", "Encabezados (h1-h6)", "Nivel y texto"),
    ElementSpec("meta", "Meta tags / title / canonical", "name, property, content"),
    ElementSpec("paragraphs", "Párrafos (p)", "Texto de cada párrafo"),
    ElementSpec("tables", "Tablas (table)", "Encabezados y filas"),
    ElementSpec("buttons", "Botones (button)", "Texto, tipo, id"),
    ElementSpec("forms", "Formularios (form)", "action, method, campos"),
    ElementSpec("iframes", "Iframes", "src, title"),
    ElementSpec("scripts", "Scripts (script)", "src externos"),
    ElementSpec("json_ld", "Datos estructurados JSON-LD", "Bloques ld+json"),
]

CATALOG_BY_KEY = {spec.key: spec for spec in ELEMENT_CATALOG}


@dataclass
class ExtractionOptions:
    """Parámetros de una extracción."""
    url: str
    selected: list[str] = field(default_factory=list)
    custom_selector: str = ""
    browser: str = "chrome"          # chrome | firefox | edge
    wait_seconds: float = 3.0        # espera tras cargar la página
    scroll_times: int = 0            # scrolls para scroll infinito / lazy load
    scroll_pause: float = 1.5
    max_pages: int = 1               # páginas a recorrer si el sitio tiene paginación (1 = solo la actual)
    method: str = "selenium"         # selenium | bs4 (bs4 solo en sitios estáticos)
    clean: list[str] = field(default_factory=list)   # limpieza de datos (claves de cleaning.CLEANING_CATALOG)
    stamp: bool = False              # agrega a cada registro la hora de extracción (CDMX) y el método usado


@dataclass
class Finding:
    """Un mecanismo de carga de información detectado."""
    category: str    # Renderizado, Framework, Peticiones, Carga progresiva...
    name: str
    evidence: str = ""


METHOD_LABELS = {
    "selenium": "Selenium (navegador visible)",
    "bs4": "BeautifulSoup (requests, sin navegador)",
}
METHOD_NAMES = {"selenium": "Selenium", "bs4": "BeautifulSoup"}  # valor de la columna «metodo»
SITE_STATIC = "estático"
SITE_DYNAMIC = "dinámico"

PAGINATION_LABELS = {
    "next_link": "enlace «siguiente»",
    "next_button": "botón «siguiente» (sin enlace directo)",
    "load_more": "botón «cargar más»",
}


@dataclass
class PaginationInfo:
    """Paginación detectada en una página."""
    kind: str                 # next_link | next_button | load_more
    evidence: str = ""
    next_url: str = ""        # solo para next_link
    next_text: str = ""
    pages_hint: int | None = None   # total de páginas, si se pudo deducir
    pages_exact: bool = True        # False = solo se vieron los números visibles (mínimo, puede haber más)

    @property
    def pages_text(self) -> str:
        if not self.pages_hint:
            return ""
        return f"~{self.pages_hint} páginas" if self.pages_exact else f"al menos {self.pages_hint} páginas"

    @property
    def label(self) -> str:
        return PAGINATION_LABELS.get(self.kind, self.kind)


API_KINDS = ("API REST de WordPress", "OpenAPI / Swagger", "Alternativa JSON")

RELATED_NOTES = {
    "Sitemap": "solo lista las URLs del sitio; no entrega datos",
    "Portal de desarrolladores / API": "enlace a documentación: revísalo a mano, no se comprobó que haya una API",
    "oEmbed (JSON)": "sirve para incrustar contenido; no es una API de datos",
    "oEmbed (XML)": "sirve para incrustar contenido; no es una API de datos",
}


@dataclass
class OfficialSource:
    """Vía oficial/pública para obtener datos sin hacer scraping."""
    kind: str            # Feed RSS, Sitemap, API REST de WordPress, OpenAPI/Swagger...
    url: str
    verified: bool       # True = se comprobó que responde con el contenido esperado
    note: str = ""

    @property
    def category(self) -> str:
        """api / feed = vía de datos utilizable; related = información relacionada (sitemap, docs...)."""
        if self.kind in API_KINDS:
            return "api"
        if self.kind.startswith("Feed") or self.kind == "JSON Feed":
            return "feed"
        return "related"


@dataclass
class AnalysisReport:
    url: str
    status_code: int | None = None
    findings: list[Finding] = field(default_factory=list)
    official_sources: list[OfficialSource] = field(default_factory=list)
    robots_note: str = ""
    discovery_done: bool = False
    pagination: PaginationInfo | None = None
    pagination_checked: bool = False
    site_type: str = ""                       # "estático" | "dinámico" ('' = aún sin determinar)
    site_type_reasons: list[str] = field(default_factory=list)
    static_fetch_ok: bool = True              # False = requests no pudo obtener el HTML del sitio
    login_detected: bool = False              # el sitio pide iniciar sesión
    static_text_len: int = 0                  # texto visible en el HTML inicial
    rendered_text_len: int | None = None      # texto visible tras renderizar en el navegador
    static_node_count: int = 0
    rendered_node_count: int | None = None
    api_endpoints: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def add(self, category: str, name: str, evidence: str = "") -> None:
        if not any(f.category == category and f.name == name for f in self.findings):
            self.findings.append(Finding(category, name, evidence))

    def has(self, name: str) -> bool:
        return any(f.name == name for f in self.findings)

    @property
    def requires_browser(self) -> bool:
        """True si el contenido depende de JavaScript (sitio dinámico)."""
        return self.site_type == SITE_DYNAMIC

    @property
    def bs4_blocked_reason(self) -> str:
        """Por qué BeautifulSoup no está disponible ('' si lo está)."""
        if not self.site_type:
            return "aún no se analizó el sitio"
        if self.site_type != SITE_STATIC:
            return "el sitio es dinámico: el contenido lo genera JavaScript"
        if self.login_detected:
            return "el sitio requiere iniciar sesión"
        if not self.static_fetch_ok:
            return "el sitio bloquea o no responde a las peticiones directas (requests)"
        return ""

    @property
    def bs4_allowed(self) -> bool:
        """BeautifulSoup solo se permite en sitios estáticos accesibles con requests y sin login."""
        return self.site_type == SITE_STATIC and not self.bs4_blocked_reason

    @property
    def extraction_methods(self) -> list[str]:
        """Métodos de extracción habilitados: siempre Selenium; BeautifulSoup solo en sitios estáticos."""
        return ["selenium", "bs4"] if self.bs4_allowed else ["selenium"]

    def _site_type_section(self) -> list[str]:
        if not self.site_type:
            return []
        out = ["", "TIPO DE SITIO", "-" * 40]
        if self.site_type == SITE_DYNAMIC:
            out.append("  [DINÁMICO] El contenido depende de JavaScript.")
        else:
            out.append("  [ESTÁTICO] El contenido ya viene en el HTML inicial.")
        out.append("  Motivos:")
        out.extend(f"    - {r}" for r in self.site_type_reasons)
        if self.bs4_allowed:
            out.append("  Extracción disponible: Selenium o BeautifulSoup.")
        else:
            out.append("  Extracción disponible: solo Selenium.")
            out.append(f"    BeautifulSoup no disponible: {self.bs4_blocked_reason}.")
        return out

    @property
    def usable_sources(self) -> list[OfficialSource]:
        """API o feeds VERIFICADOS (la URL respondió con datos válidos)."""
        return [s for s in self.official_sources if s.verified and s.category in ("api", "feed")]

    def _official_section(self) -> list[str]:
        if not self.discovery_done:
            return []
        out = ["", "VÍAS OFICIALES DE EXTRACCIÓN (API / FEEDS)", "-" * 40]
        usable = self.usable_sources
        apis = [s for s in usable if s.category == "api"]
        feeds = [s for s in usable if s.category == "feed"]
        sin_verificar = [s for s in self.official_sources if not s.verified and s.category in ("api", "feed")]
        related = [s for s in self.official_sources if s.category == "related"]

        if usable:
            partes = []
            if apis:
                partes.append(f"{len(apis)} API")
            if feeds:
                partes.append(f"{len(feeds)} feed(s)")
            out.append(f"  [SÍ] Se verificó que el sitio ofrece {' y '.join(partes)} utilizable(s):")
            out.append("       la URL responde con datos válidos. Usarlas es la forma legítima y más")
            out.append("       estable de obtener datos (sin scraping ni captchas). Revisa sus condiciones de uso.")
            for s in apis:
                out.append(f"  * [API] {s.kind}: {s.url}" + (f"  ({s.note})" if s.note else ""))
            for s in feeds:
                out.append(f"  * [Feed] {s.kind}: {s.url}" + (f"  ({s.note})" if s.note else ""))
        else:
            out.append("  [NO] No se verificó ninguna API ni feed utilizable.")
            out.append("       Puede existir una API con registro o bajo solicitud: antes de hacer")
            out.append("       scraping revisa los términos de uso y consulta al sitio.")

        if sin_verificar:
            out.append("  Declaradas pero sin verificar (NO cuentan como API):")
            for s in sin_verificar:
                out.append(f"  - {s.kind}: {s.url}")
        if related:
            out.append("  Recursos relacionados (NO son una API ni un feed de datos):")
            for s in related:
                nota = RELATED_NOTES.get(s.kind, "")
                enlace = f'texto del enlace: «{s.note}»' if s.note and s.kind.startswith("Portal") else s.note
                extra = "; ".join(x for x in (nota, enlace) if x)
                out.append(f"  - {s.kind}: {s.url}" + (f"  ({extra})" if extra else ""))
        if self.robots_note:
            out.append(f"  robots.txt: {self.robots_note}")
        return out

    def _pagination_section(self) -> list[str]:
        if not self.pagination_checked:
            return []
        out = ["", "PAGINACIÓN", "-" * 40]
        p = self.pagination
        if p is None:
            out.append("  [NO] No se detectó paginación en esta página.")
            if self.has("Scroll infinito CONFIRMADO") or self.has("Scroll infinito (librería/clase)"):
                out.append("       El contenido se carga con scroll infinito: usa la opción «Scrolls».")
            return out
        out.append(f"  [SÍ] Se detectó paginación: {p.label}.")
        if p.next_url:
            out.append(f"       Siguiente página: {p.next_url}")
        if p.pages_hint:
            out.append(f"       Páginas: {p.pages_text}")
        out.append("       Se habilitó «Páginas máx.» en las opciones de navegador para elegir")
        out.append("       cuántas páginas recorrer al extraer (1 = solo la actual).")
        return out

    def to_text(self) -> str:
        lines = [f"URL: {self.url}"]
        if self.status_code is not None:
            lines.append(f"Código HTTP: {self.status_code}")
        lines.append(f"Nodos en HTML inicial: {self.static_node_count}")
        if self.rendered_node_count is not None:
            lines.append(f"Nodos tras renderizar (navegador): {self.rendered_node_count}")
        if self.rendered_text_len is not None:
            lines.append(f"Texto visible: {self.static_text_len} caracteres en el HTML inicial -> {self.rendered_text_len} tras renderizar")
        lines.extend(self._site_type_section())
        lines.extend(self._official_section())
        lines.extend(self._pagination_section())
        lines.append("")
        lines.append("MECANISMOS DE CARGA DETECTADOS")
        lines.append("-" * 40)
        if not self.findings:
            lines.append("  (ninguno detectado)")
        for f in self.findings:
            ev = f"  -> {f.evidence}" if f.evidence else ""
            lines.append(f"  [{f.category}] {f.name}{ev}")
        if self.api_endpoints:
            lines.append("")
            lines.append("POSIBLES ENDPOINTS / PETICIONES")
            lines.append("-" * 40)
            lines.extend(f"  {e}" for e in self.api_endpoints[:25])
        lines.append("")
        lines.append("RECOMENDACIÓN")
        lines.append("-" * 40)
        if not self.site_type:
            lines.append("  Sin determinar el tipo de sitio.")
        elif self.bs4_allowed:
            lines.append("  Sitio estático: puedes extraer con BeautifulSoup (más rápido y ligero)")
            lines.append("  o con Selenium (navegador visible).")
        else:
            lines.append(f"  Usar Selenium (navegador visible): {self.bs4_blocked_reason}.")
        for n in self.notes:
            lines.append(f"  * {n}")
        return "\n".join(lines)
