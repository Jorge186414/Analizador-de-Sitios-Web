"""Diálogo modal para ingresar credenciales cuando se detecta un login."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from core.login import LoginResponse


class LoginDialog(tk.Toplevel):
    """Muestra usuario/contraseña. El resultado queda en `self.result`."""

    def __init__(self, parent: tk.Misc, url: str, error: str = "") -> None:
        super().__init__(parent)
        self.title("Inicio de sesión requerido")
        self.resizable(False, False)
        self.transient(parent)
        self.result = LoginResponse("cancel")

        self.user_var = tk.StringVar()
        self.pass_var = tk.StringVar()

        frm = ttk.Frame(self, padding=14)
        frm.pack(fill="both", expand=True)

        ttk.Label(frm, text="La página es un formulario de inicio de sesión:",
                  font=("TkDefaultFont", 10, "bold")).pack(anchor="w")
        ttk.Label(frm, text=url, wraplength=420, foreground="#555").pack(anchor="w", pady=(0, 8))
        ttk.Label(frm, wraplength=420, justify="left",
                  text="Ingresa tus credenciales: se escribirán en el formulario del navegador y, "
                       "una vez dentro, se analizará el sitio al que lleva. No se guardan ni se "
                       "registran en la bitácora.").pack(anchor="w", pady=(0, 8))

        self.error_var = tk.StringVar(value=error)
        ttk.Label(frm, textvariable=self.error_var, foreground="#b00020",
                  wraplength=420).pack(anchor="w")

        grid = ttk.Frame(frm)
        grid.pack(fill="x", pady=6)
        grid.columnconfigure(1, weight=1)
        ttk.Label(grid, text="Usuario / correo:").grid(row=0, column=0, sticky="w", pady=3)
        self.user_entry = ttk.Entry(grid, textvariable=self.user_var, width=36)
        self.user_entry.grid(row=0, column=1, sticky="ew", padx=(8, 0))
        ttk.Label(grid, text="Contraseña:").grid(row=1, column=0, sticky="w", pady=3)
        self.pass_entry = ttk.Entry(grid, textvariable=self.pass_var, show="•", width=36)
        self.pass_entry.grid(row=1, column=1, sticky="ew", padx=(8, 0))

        btns = ttk.Frame(frm)
        btns.pack(fill="x", pady=(10, 0))
        ttk.Button(btns, text="Iniciar sesión", command=self._submit).pack(side="left")
        ttk.Button(btns, text="Lo haré yo en el navegador", command=self._manual).pack(side="left", padx=6)
        ttk.Button(btns, text="Analizar solo esta página", command=self._skip).pack(side="left")
        ttk.Button(btns, text="Cancelar", command=self._cancel).pack(side="right")

        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.bind("<Return>", lambda _e: self._submit())
        self.bind("<Escape>", lambda _e: self._cancel())

        self.update_idletasks()
        x = parent.winfo_rootx() + (parent.winfo_width() - self.winfo_width()) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - self.winfo_height()) // 3
        self.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        self.wait_visibility()
        self.grab_set()
        self.user_entry.focus_set()
        self.wait_window(self)

    def _close(self, result: LoginResponse) -> None:
        self.result = result
        self.pass_var.set("")  # no dejar la contraseña en el widget
        self.destroy()

    def _submit(self) -> None:
        if not self.pass_var.get():
            self.error_var.set("Escribe la contraseña (o elige otra opción).")
            self.pass_entry.focus_set()
            return
        self._close(LoginResponse("credentials", self.user_var.get().strip(), self.pass_var.get()))

    def _manual(self) -> None:
        self._close(LoginResponse("manual"))

    def _skip(self) -> None:
        self._close(LoginResponse("skip"))

    def _cancel(self) -> None:
        self._close(LoginResponse("cancel"))
