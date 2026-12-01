"""Punto de entrada. Permite elegir la interfaz: Tkinter (escritorio) o Streamlit (web).

    python main.py                  -> menú en consola
    python main.py --ui tk          -> abre la ventana de escritorio
    python main.py --ui streamlit   -> inicia el servidor web local
"""
from __future__ import annotations

import argparse
import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STREAMLIT_APP = ROOT / "gui" / "streamlit_app.py"

UIS = {
    "tk": ("Tkinter", "ventana de escritorio", "tkinter",
           "En Linux: sudo apt install python3-tk"),
    "streamlit": ("Streamlit", "servidor web local", "streamlit",
                  "Instálalo con: pip install -r requirements.txt"),
}


def _available(module: str) -> bool:
    return importlib.util.find_spec(module) is not None


def choose_ui() -> str | None:
    """Menú en consola. Devuelve 'tk', 'streamlit' o None si el usuario sale."""
    print("\n=== Extractor Web Modular ===")
    print("Elige la interfaz que quieres usar (ambas hacen lo mismo):\n")
    for n, (key, (name, desc, module, _hint)) in enumerate(UIS.items(), start=1):
        estado = "disponible" if _available(module) else f"NO instalado ({module})"
        print(f"  {n}) {name:<10} {desc:<22} [{estado}]")
    print("  0) Salir\n")
    keys = list(UIS)
    while True:
        try:
            choice = input("Opción: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return None
        if choice in ("0", "q", "salir"):
            return None
        if choice in ("1", "2"):
            return keys[int(choice) - 1]
        if choice in keys:
            return choice
        print("Opción no válida. Escribe 1, 2 o 0.")


def run_tk() -> int:
    if not _available("tkinter"):
        print(f"Tkinter no está disponible. {UIS['tk'][3]}")
        return 1
    from gui.app import App
    import tkinter as tk
    try:
        app = App()
    except tk.TclError as exc:
        print(f"No se pudo abrir la ventana (¿hay un entorno gráfico?): {exc}")
        return 1
    app.mainloop()
    return 0


def run_streamlit(host: str, port: int) -> int:
    if not _available("streamlit"):
        print(f"Streamlit no está instalado. {UIS['streamlit'][3]}")
        return 1
    cmd = [
        sys.executable, "-m", "streamlit", "run", str(STREAMLIT_APP),
        "--server.address", host, "--server.port", str(port),
        "--browser.gatherUsageStats", "false",
    ]
    print(f"\nIniciando Streamlit en http://{host}:{port}  (Ctrl+C para detener)")
    print("Nota: el navegador de Selenium se abrirá en ESTE equipo.\n")
    try:
        return subprocess.call(cmd, cwd=str(ROOT))
    except KeyboardInterrupt:
        print("\nServidor detenido.")
        return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Extractor Web Modular")
    parser.add_argument("--ui", choices=list(UIS), help="interfaz a usar (si se omite, se pregunta)")
    parser.add_argument("--host", default="localhost",
                        help="dirección del servidor Streamlit (por defecto localhost)")
    parser.add_argument("--port", type=int, default=8501, help="puerto de Streamlit (por defecto 8501)")
    args = parser.parse_args()

    ui = args.ui or choose_ui()
    if ui is None:
        print("Hasta luego.")
        return 0
    return run_tk() if ui == "tk" else run_streamlit(args.host, args.port)


if __name__ == "__main__":
    sys.exit(main())
