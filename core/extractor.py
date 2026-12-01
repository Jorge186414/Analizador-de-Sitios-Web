"""Extracción de elementos a partir de HTML ya renderizado.

Es independiente de Selenium: recibe un string HTML, así se puede probar
sin abrir navegador y reutilizar con cualquier fuente de HTML.
"""
from __future__ import annotations

import json
from typing import Callable
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag

Record = dict
Extractor = Callable[[BeautifulSoup, str], list[Record]]


def _text(node: Tag) -> str:
    return " ".join(node.get_text(" ", strip=True).split())


def _abs(base: str, href: str | None) -> str:
    return urljoin(base, href) if href else ""


def extract_links(soup: BeautifulSoup, base: str) -> list[Record]:
    return [
        {
            "texto": _text(a),
            "href": _abs(base, a.get("href")),
            "title": a.get("title", ""),
            "rel": " ".join(a.get("rel", [])) if isinstance(a.get("rel"), list) else a.get("rel", ""),
            "target": a.get("target", ""),
        }
        for a in soup.find_all("a", href=True)
    ]


def extract_images(soup: BeautifulSoup, base: str) -> list[Record]:
    out = []
    for img in soup.find_all("img"):
        src = img.get("src") or img.get("data-src") or img.get("data-lazy-src") or img.get("data-original")
        srcset = img.get("srcset") or img.get("data-srcset") or ""
        if not src and srcset:
            src = srcset.split(",")[0].strip().split(" ")[0]
        out.append({
            "src": _abs(base, src),
            "alt": img.get("alt", ""),
            "width": img.get("width", ""),
            "height": img.get("height", ""),
            "srcset": srcset,
            "lazy": bool(img.get("loading") == "lazy" or img.get("data-src")),
        })
    return out


def _lists(tag_name: str):
    def fn(soup: BeautifulSoup, base: str) -> list[Record]:
        out = []
        for i, lst in enumerate(soup.find_all(tag_name), start=1):
            items = [_text(li) for li in lst.find_all("li", recursive=False)]
            out.append({
                "lista": i,
                "id": lst.get("id", ""),
                "clase": " ".join(lst.get("class", [])),
                "total_items": len(items),
                "items": items,
            })
        return out
    return fn


def extract_li(soup: BeautifulSoup, base: str) -> list[Record]:
    out = []
    for li in soup.find_all("li"):
        a = li.find("a", href=True)
        out.append({
            "texto": _text(li),
            "enlace": _abs(base, a["href"]) if a else "",
            "padre": li.parent.name if li.parent else "",
        })
    return out


def extract_headers(soup: BeautifulSoup, base: str) -> list[Record]:
    return [
        {"nivel": h.name.upper(), "texto": _text(h), "id": h.get("id", "")}
        for h in soup.find_all(["h1", "h2", "h3", "h4", "h5", "h6"])
    ]


def extract_meta(soup: BeautifulSoup, base: str) -> list[Record]:
    out: list[Record] = []
    if soup.title and soup.title.string:
        out.append({"tipo": "title", "nombre": "title", "contenido": soup.title.string.strip()})
    for m in soup.find_all("meta"):
        name = m.get("name") or m.get("property") or m.get("http-equiv") or ("charset" if m.get("charset") else "")
        content = m.get("content") or m.get("charset") or ""
        if name or content:
            out.append({"tipo": "meta", "nombre": name, "contenido": content})
    for link in soup.find_all("link", rel=True):
        rel = " ".join(link["rel"]) if isinstance(link["rel"], list) else link["rel"]
        if rel in ("canonical", "alternate", "icon", "shortcut icon", "manifest", "next", "prev"):
            out.append({"tipo": "link", "nombre": rel, "contenido": _abs(base, link.get("href"))})
    return out


def extract_paragraphs(soup: BeautifulSoup, base: str) -> list[Record]:
    return [{"texto": t} for p in soup.find_all("p") if (t := _text(p))]


def extract_tables(soup: BeautifulSoup, base: str) -> list[Record]:
    out = []
    for i, table in enumerate(soup.find_all("table"), start=1):
        rows = []
        for tr in table.find_all("tr"):
            cells = [_text(c) for c in tr.find_all(["th", "td"])]
            if cells:
                rows.append(cells)
        headers = [_text(th) for th in table.find_all("th")]
        out.append({"tabla": i, "encabezados": headers, "total_filas": len(rows), "filas": rows})
    return out


def extract_buttons(soup: BeautifulSoup, base: str) -> list[Record]:
    out = [
        {"texto": _text(b), "tipo": b.get("type", ""), "id": b.get("id", ""),
         "clase": " ".join(b.get("class", []))}
        for b in soup.find_all("button")
    ]
    for i in soup.find_all("input", attrs={"type": ["button", "submit", "reset"]}):
        out.append({"texto": i.get("value", ""), "tipo": i.get("type", ""), "id": i.get("id", ""),
                    "clase": " ".join(i.get("class", []))})
    return out


def extract_forms(soup: BeautifulSoup, base: str) -> list[Record]:
    out = []
    for i, f in enumerate(soup.find_all("form"), start=1):
        fields = [
            {"tag": x.name, "name": x.get("name", ""), "type": x.get("type", "")}
            for x in f.find_all(["input", "select", "textarea"])
        ]
        out.append({
            "formulario": i,
            "action": _abs(base, f.get("action")),
            "method": (f.get("method") or "get").upper(),
            "campos": fields,
        })
    return out


def extract_iframes(soup: BeautifulSoup, base: str) -> list[Record]:
    return [
        {"src": _abs(base, f.get("src") or f.get("data-src")), "title": f.get("title", "")}
        for f in soup.find_all("iframe")
    ]


def extract_scripts(soup: BeautifulSoup, base: str) -> list[Record]:
    return [
        {"src": _abs(base, s.get("src")), "type": s.get("type", ""),
         "async": s.has_attr("async"), "defer": s.has_attr("defer")}
        for s in soup.find_all("script", src=True)
    ]


def extract_json_ld(soup: BeautifulSoup, base: str) -> list[Record]:
    out = []
    for s in soup.find_all("script", type="application/ld+json"):
        raw = (s.string or s.get_text() or "").strip()
        try:
            out.append({"datos": json.loads(raw)})
        except json.JSONDecodeError:
            out.append({"datos": raw, "error": "JSON inválido"})
    return out


def extract_custom(soup: BeautifulSoup, selector: str, base: str) -> list[Record]:
    out = []
    for node in soup.select(selector):
        attrs = {k: (" ".join(v) if isinstance(v, list) else v) for k, v in node.attrs.items()}
        for key in ("href", "src"):
            if key in attrs:
                attrs[key] = _abs(base, attrs[key])
        out.append({"tag": node.name, "texto": _text(node), "atributos": attrs})
    return out


# Registro: clave del catálogo -> función extractora
EXTRACTORS: dict[str, Extractor] = {
    "links": extract_links,
    "images": extract_images,
    "ul": _lists("ul"),
    "ol": _lists("ol"),
    "li": extract_li,
    "headers": extract_headers,
    "meta": extract_meta,
    "paragraphs": extract_paragraphs,
    "tables": extract_tables,
    "buttons": extract_buttons,
    "forms": extract_forms,
    "iframes": extract_iframes,
    "scripts": extract_scripts,
    "json_ld": extract_json_ld,
}


# Campos que solo numeran el registro (no son datos): se ignoran al comparar duplicados
# «extraido_en» y «metodo» son metadatos opcionales de la extracción: tampoco cuentan como datos
STAMP_FIELDS = ("extraido_en", "metodo")
ORDER_FIELDS = ("pagina", "lista", "tabla", "formulario") + STAMP_FIELDS


def record_signature(rec: Record) -> str:
    """Huella del contenido de un registro, sin los campos de numeración."""
    data = {k: v for k, v in rec.items() if k not in ORDER_FIELDS}
    return json.dumps(data, sort_keys=True, ensure_ascii=False, default=str)


def dedupe_records(records: list[Record]) -> tuple[list[Record], int]:
    """Quita los registros repetidos (conserva la primera aparición). Devuelve (únicos, descartados)."""
    seen: set[str] = set()
    unique: list[Record] = []
    for rec in records:
        sig = record_signature(rec)
        if sig in seen:
            continue
        seen.add(sig)
        unique.append(rec)
    return unique, len(records) - len(unique)


def stamp_records(results: dict[str, list[Record]], method_name: str,
                  when: str | None = None) -> dict[str, list[Record]]:
    """Agrega a cada registro la hora de extracción (Ciudad de México) y el método usado."""
    if when is None:
        from .activity_log import MX_TZ
        from datetime import datetime
        when = datetime.now(MX_TZ).strftime("%Y-%m-%d %H:%M:%S")
    return {key: [{**rec, "extraido_en": when, "metodo": method_name} for rec in recs]
            for key, recs in results.items()}


def extract(html: str, base_url: str, selected: list[str],
            custom_selector: str = "", stats: dict[str, int] | None = None) -> dict[str, list[Record]]:
    """Extrae los tipos de elementos pedidos. Devuelve {clave: [registros]} SIN datos repetidos.

    Si se pasa `stats`, se acumula en él cuántos repetidos se descartaron por tipo de elemento.
    """
    soup = BeautifulSoup(html, "html.parser")
    raw: dict[str, list[Record]] = {}
    for key in selected:
        fn = EXTRACTORS.get(key)
        if fn is None:
            raise KeyError(f"Tipo de elemento desconocido: {key}")
        raw[key] = fn(soup, base_url)
    if custom_selector.strip():
        raw[f"css: {custom_selector.strip()}"] = extract_custom(soup, custom_selector.strip(), base_url)

    results: dict[str, list[Record]] = {}
    for key, recs in raw.items():
        results[key], removed = dedupe_records(recs)
        if stats is not None and removed:
            stats[key] = stats.get(key, 0) + removed
    return results
