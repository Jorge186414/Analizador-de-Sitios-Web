"""Interfaz de escritorio (Tkinter).

Solo dibuja el estado del AppController y le envía las acciones del usuario;
toda la lógica (hilo de trabajo, captcha, login, historial, bitácora) vive en
core/controller.py y es compartida con la interfaz Streamlit.
"""
from __future__ import annotations

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from core.activity_log import CANCELACION, CAPTCHA, ERROR, SISTEMA
from core.controller import AppController, Prompt
from core.cleaning import CLEANING_CATALOG, pandas_available
from core.exporters import ExportUnavailable, export_csv, export_filename, export_json, export_xlsx
from core.login import LoginResponse
from core.models import ELEMENT_CATALOG, METHOD_LABELS, ExtractionOptions
from gui.login_dialog import LoginDialog


class App(tk.Tk):
    def __init__(self, controller: AppController | None = None) -> None:
        super().__init__()
        self.ctrl = controller or AppController()
        self.title("Extractor Web Modular")
        self.geometry("1100x900")
        self.minsize(900, 650)

        # Cursores: qué parte del estado del controlador ya se dibujó
        self._log_idx = 0
        self._act_idx = 0
        self._rep_v = -1
        self._hist_v = -1
        self._res_v = -1
        self._err_seen = 0
        self._busy_shown: bool | None = None

        self.url_var = tk.StringVar(value="https://")
        self.browser_var = tk.StringVar(value="chrome")
        self.wait_var = tk.DoubleVar(value=3.0)
        self.scroll_var = tk.IntVar(value=0)
        self.pages_var = tk.IntVar(value=1)
        self.method_var = tk.StringVar(value="selenium")
        self.stamp_var = tk.BooleanVar(value=False)
        self.clean_vars = {k: tk.BooleanVar(value=False) for k in CLEANING_CATALOG}
        self.method_status_var = tk.StringVar()
        self._method_shown: object = "init"
        self.pag_status_var = tk.StringVar()
        self._pag_shown: object = "init"
        self.custom_var = tk.StringVar()
        self.element_vars: dict[str, tk.BooleanVar] = {
            spec.key: tk.BooleanVar(value=spec.key in ("links", "headers", "meta"))
            for spec in ELEMENT_CATALOG
        }

        self._build_ui()
        self.after(100, self._poll)

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        pad = {"padx": 8, "pady": 4}

        # --- URL ---
        top = ttk.LabelFrame(self, text="1. Sitio a analizar")
        top.pack(fill="x", **pad)
        ttk.Label(top, text="URL:").grid(row=0, column=0, **pad)
        entry = ttk.Entry(top, textvariable=self.url_var)
        entry.grid(row=0, column=1, sticky="ew", **pad)
        entry.bind("<Return>", lambda _e: self.on_analyze())
        self.btn_analyze = ttk.Button(top, text="Analizar sitio", command=self.on_analyze)
        self.btn_analyze.grid(row=0, column=2, **pad)
        # Se habilita solo si la URL escrita ya está en el historial de análisis
        self.btn_reanalyze = ttk.Button(top, text="Analizar de nuevo y comparar", command=self.on_reanalyze,
                                        state="disabled")
        self.btn_reanalyze.grid(row=0, column=3, **pad)
        ttk.Label(top, foreground="#555",
                  text="El análisis siempre abre el navegador (Selenium) para detectar si el sitio es "
                       "estático o dinámico.").grid(row=1, column=1, sticky="w", **pad)
        top.columnconfigure(1, weight=1)

        # --- Cuerpo: opciones | análisis ---
        body = ttk.Frame(self)
        body.pack(fill="both", expand=False, **pad)
        body.columnconfigure(1, weight=1)

        elems = ttk.LabelFrame(body, text="2. Elementos a extraer")
        elems.grid(row=0, column=0, sticky="ns", **pad)
        for spec in ELEMENT_CATALOG:
            ttk.Checkbutton(elems, text=spec.label, variable=self.element_vars[spec.key]).pack(anchor="w", padx=8)
        btns = ttk.Frame(elems)
        btns.pack(fill="x", padx=8, pady=4)
        ttk.Button(btns, text="Todos", width=8, command=lambda: self._set_all(True)).pack(side="left")
        ttk.Button(btns, text="Ninguno", width=8, command=lambda: self._set_all(False)).pack(side="left", padx=4)
        ttk.Label(elems, text="Selector CSS personalizado:").pack(anchor="w", padx=8)
        ttk.Entry(elems, textvariable=self.custom_var).pack(fill="x", padx=8, pady=(0, 6))

        right = ttk.Frame(body)
        right.grid(row=0, column=1, sticky="nsew")
        right.columnconfigure(0, weight=1)

        self.notebook = ttk.Notebook(right)
        self.notebook.grid(row=0, column=0, sticky="nsew", **pad)

        report_frame = ttk.Frame(self.notebook)
        self.notebook.add(report_frame, text="Análisis (mecanismos de carga)")
        self.report_text = tk.Text(report_frame, height=14, wrap="word", font=("Consolas", 10))
        sb = ttk.Scrollbar(report_frame, command=self.report_text.yview)
        self.report_text.configure(yscrollcommand=sb.set, state="disabled")
        self.report_text.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        history_frame = ttk.Frame(self.notebook)
        self.notebook.add(history_frame, text="Historial (0)")
        self._build_history_tab(history_frame)

        opts = ttk.LabelFrame(right, text="Opciones de navegador")
        opts.grid(row=1, column=0, sticky="ew", **pad)
        ttk.Label(opts, text="Navegador:").grid(row=0, column=0, **pad)
        self.browser_combo = ttk.Combobox(opts, textvariable=self.browser_var,
                                          values=["chrome", "firefox", "edge"], state="readonly", width=10)
        self.browser_combo.grid(row=0, column=1, **pad)
        ttk.Label(opts, text="Espera (s):").grid(row=0, column=2, **pad)
        ttk.Spinbox(opts, from_=0, to=60, increment=0.5, textvariable=self.wait_var,
                    width=6).grid(row=0, column=3, **pad)
        ttk.Label(opts, text="Scrolls:").grid(row=0, column=4, **pad)
        self.scroll_spin = ttk.Spinbox(opts, from_=0, to=100, textvariable=self.scroll_var, width=6)
        self.scroll_spin.grid(row=0, column=5, **pad)
        # Se habilita solo cuando el análisis detecta paginación en la URL
        ttk.Label(opts, text="Páginas máx.:").grid(row=1, column=0, **pad)
        self.pages_spin = ttk.Spinbox(opts, from_=1, to=100, textvariable=self.pages_var,
                                      width=6, state="disabled")
        self.pages_spin.grid(row=1, column=1, **pad)
        ttk.Label(opts, textvariable=self.pag_status_var, foreground="#555").grid(
            row=1, column=2, columnspan=4, sticky="w", **pad)
        # Método de extracción: BeautifulSoup solo se habilita si el análisis detectó un sitio estático
        ttk.Label(opts, text="Método:").grid(row=2, column=0, **pad)
        ttk.Radiobutton(opts, text=METHOD_LABELS["selenium"], value="selenium",
                        variable=self.method_var).grid(row=2, column=1, columnspan=2, sticky="w", **pad)
        self.rb_bs4 = ttk.Radiobutton(opts, text=METHOD_LABELS["bs4"], value="bs4",
                                      variable=self.method_var, state="disabled")
        self.rb_bs4.grid(row=2, column=3, columnspan=3, sticky="w", **pad)
        ttk.Checkbutton(opts, text="Guardar hora de extracción (CDMX) y método usado en cada registro",
                        variable=self.stamp_var).grid(row=4, column=0, columnspan=6, sticky="w", **pad)
        clean = ttk.LabelFrame(opts, text="Limpieza de datos (pandas)")
        clean.grid(row=5, column=0, columnspan=6, sticky="ew", **pad)
        has_pd = pandas_available()
        for i, (key, label) in enumerate(CLEANING_CATALOG.items()):
            ttk.Checkbutton(clean, text=label, variable=self.clean_vars[key],
                            state="normal" if has_pd else "disabled").grid(row=i, column=0, sticky="w", padx=6)
        if not has_pd:
            ttk.Label(clean, foreground="#a00", text="pandas no está instalado: pip install pandas").grid(
                row=len(CLEANING_CATALOG), column=0, sticky="w", padx=6)
        ttk.Label(opts, textvariable=self.method_status_var, foreground="#555", wraplength=560,
                  justify="left").grid(row=3, column=0, columnspan=6, sticky="w", **pad)

        actions = ttk.Frame(right)
        actions.grid(row=2, column=0, sticky="ew", **pad)
        self.btn_extract = ttk.Button(actions, text="3. Extraer datos", command=self.on_extract)
        self.btn_extract.pack(side="left")
        self.btn_cancel = ttk.Button(actions, text="Cancelar", command=self.on_cancel, state="disabled")
        self.btn_cancel.pack(side="left", padx=6)
        self.btn_json = ttk.Button(actions, text="Exportar JSON", command=lambda: self.on_export("json"),
                                   state="disabled")
        self.btn_json.pack(side="right")
        self.btn_csv = ttk.Button(actions, text="Exportar CSV", command=lambda: self.on_export("csv"),
                                  state="disabled")
        self.btn_csv.pack(side="right", padx=6)
        self.btn_xlsx = ttk.Button(actions, text="Exportar Excel", command=lambda: self.on_export("xlsx"),
                                   state="disabled")
        self.btn_xlsx.pack(side="right")

        # --- Resultados, registro y bitácora ---
        bottom = ttk.PanedWindow(self, orient="vertical")
        bottom.pack(fill="both", expand=True, **pad)

        res = ttk.LabelFrame(bottom, text="Resultados")
        bottom.add(res, weight=3)
        selrow = ttk.Frame(res)
        selrow.pack(fill="x", padx=6, pady=4)
        ttk.Label(selrow, text="Tipo:").pack(side="left")
        self.type_var = tk.StringVar()
        self.type_combo = ttk.Combobox(selrow, textvariable=self.type_var, state="readonly", width=40)
        self.type_combo.pack(side="left", padx=6)
        self.type_combo.bind("<<ComboboxSelected>>", lambda _e: self._show_type())
        tree_wrap = ttk.Frame(res)
        tree_wrap.pack(fill="both", expand=True, padx=6, pady=(0, 6))
        self.tree = ttk.Treeview(tree_wrap, show="headings")
        ys = ttk.Scrollbar(tree_wrap, orient="vertical", command=self.tree.yview)
        xs = ttk.Scrollbar(tree_wrap, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        ys.grid(row=0, column=1, sticky="ns")
        xs.grid(row=1, column=0, sticky="ew")
        tree_wrap.rowconfigure(0, weight=1)
        tree_wrap.columnconfigure(0, weight=1)

        logf = ttk.LabelFrame(bottom, text="Registro")
        bottom.add(logf, weight=1)
        self.log_text = tk.Text(logf, height=6, state="disabled", font=("Consolas", 9))
        self.log_text.pack(fill="both", expand=True, padx=6, pady=6)

        actf = ttk.LabelFrame(bottom, text="Bitácora de actividad (hora de Ciudad de México)")
        bottom.add(actf, weight=2)
        act_bar = ttk.Frame(actf)
        act_bar.pack(fill="x", padx=6, pady=(4, 0))
        ttk.Button(act_bar, text="Guardar bitácora (.txt)", command=self.on_activity_save).pack(side="left")
        ttk.Button(act_bar, text="Limpiar bitácora", command=self.on_activity_clear).pack(side="left", padx=6)
        act_wrap = ttk.Frame(actf)
        act_wrap.pack(fill="both", expand=True, padx=6, pady=6)
        self.act_tree = ttk.Treeview(act_wrap, columns=("hora", "tipo", "mensaje"),
                                     show="headings", height=6, selectmode="browse")
        for col, text, width, stretch in (("hora", "Fecha y hora (CDMX)", 150, False),
                                          ("tipo", "Tipo de actividad", 180, False),
                                          ("mensaje", "Detalle", 600, True)):
            self.act_tree.heading(col, text=text)
            self.act_tree.column(col, width=width, stretch=stretch)
        self.act_tree.tag_configure(ERROR, foreground="#b00020")
        for tag in (CAPTCHA, CANCELACION):
            self.act_tree.tag_configure(tag, foreground="#b26a00")
        act_ys = ttk.Scrollbar(act_wrap, orient="vertical", command=self.act_tree.yview)
        self.act_tree.configure(yscrollcommand=act_ys.set)
        self.act_tree.pack(side="left", fill="both", expand=True)
        act_ys.pack(side="right", fill="y")

    def _build_history_tab(self, parent: ttk.Frame) -> None:
        cols = ("hora", "url", "render", "frameworks", "navegador")
        wrap = ttk.Frame(parent)
        wrap.pack(fill="both", expand=True, padx=4, pady=4)
        self.hist_tree = ttk.Treeview(wrap, columns=cols, show="headings", height=8, selectmode="browse")
        for col, text, width in (("hora", "Hora", 70), ("url", "URL", 260),
                                 ("render", "Renderizado", 90), ("frameworks", "Frameworks", 120),
                                 ("navegador", "Tipo de sitio", 100)):
            self.hist_tree.heading(col, text=text)
            self.hist_tree.column(col, width=width, stretch=(col == "url"))
        ys = ttk.Scrollbar(wrap, orient="vertical", command=self.hist_tree.yview)
        self.hist_tree.configure(yscrollcommand=ys.set)
        self.hist_tree.pack(side="left", fill="both", expand=True)
        ys.pack(side="right", fill="y")
        self.hist_tree.bind("<Double-1>", lambda _e: self.on_history_view())

        bar = ttk.Frame(parent)
        bar.pack(fill="x", padx=4, pady=(0, 4))
        ttk.Button(bar, text="Ver análisis", command=self.on_history_view).pack(side="left")
        ttk.Button(bar, text="Usar URL", command=self.on_history_use_url).pack(side="left", padx=4)
        ttk.Button(bar, text="Eliminar", command=self.on_history_delete).pack(side="left")
        ttk.Button(bar, text="Limpiar historial", command=self.on_history_clear).pack(side="right")

    # ------------------------------------------------- sondeo del controlador
    def _poll(self) -> None:
        """Dibuja lo que cambió en el controlador (se ejecuta cada 100 ms)."""
        c = self.ctrl

        new_logs = c.logs_since(self._log_idx)
        self._log_idx += len(new_logs)
        for line in new_logs:
            self._append_log(line)

        new_act = c.activity_since(self._act_idx)
        self._act_idx += len(new_act)
        for entry in new_act:
            self.act_tree.insert("", "end", values=(entry.stamp, entry.tipo, entry.mensaje), tags=(entry.tipo,))
        if new_act:
            self.act_tree.see(self.act_tree.get_children()[-1])

        if c.report_version != self._rep_v:
            self._rep_v = c.report_version
            self._set_report(c.report_text)
        if c.history_version != self._hist_v:
            self._hist_v = c.history_version
            self._refresh_history()
        if c.results_version != self._res_v:
            self._res_v = c.results_version
            self._load_results(c.results)
        if c.busy != self._busy_shown:
            self._busy_shown = c.busy
            self._set_busy(c.busy)

        done = c.take_completion()
        if done:  # aviso de extracción terminada (fuera de este ciclo para no bloquear el sondeo)
            self.after(50, lambda m=done: messagebox.showinfo("Extracción terminada", m))

        self._update_pagination_option()
        self._update_method_option()

        prompt = c.pending
        if prompt is not None and not getattr(prompt, "_shown", False):
            prompt._shown = True  # evita abrir el diálogo dos veces
            if prompt.kind == "captcha":
                self._ask_captcha(prompt)
            elif prompt.kind == "login":
                self._ask_login(prompt)

        if c.error_count > self._err_seen:
            self._err_seen = c.error_count
            messagebox.showerror("Error", c.last_error or "Ocurrió un error.")

        self.after(100, self._poll)

    def _update_method_option(self) -> None:
        """Habilita BeautifulSoup solo si el análisis de la URL escrita determinó que el sitio es estático."""
        rep = self.ctrl.analysis_for(self.url_var.get())
        sig = None if rep is None else (rep.site_type, rep.bs4_allowed, rep.bs4_blocked_reason)
        if sig != self._method_shown:
            self._method_shown = sig
            allowed = rep is not None and rep.bs4_allowed
            if rep is None:
                text = "Analiza el sitio primero: hasta entonces solo se puede extraer con Selenium."
            elif allowed:
                text = "Sitio estático: puedes extraer con BeautifulSoup o con Selenium."
            elif rep.site_type == "dinámico":
                text = "Sitio dinámico: solo se puede extraer con Selenium."
            else:
                text = f"Solo se puede extraer con Selenium: {rep.bs4_blocked_reason}."
            self.rb_bs4.configure(state="normal" if allowed else "disabled")
            if not allowed and self.method_var.get() == "bs4":
                self.method_var.set("selenium")
            self.method_status_var.set(text)
        # Los scrolls solo aplican al navegador
        self.scroll_spin.configure(state="disabled" if self.method_var.get() == "bs4" else "normal")

    def _update_pagination_option(self) -> None:
        """Habilita «Páginas máx.» solo si el análisis detectó paginación para la URL escrita."""
        info = self.ctrl.pagination_for(self.url_var.get())
        sig = None if info is None else (info.kind, info.pages_hint, info.pages_exact)
        if sig == self._pag_shown:
            return
        self._pag_shown = sig
        if info is None:
            self.pages_spin.configure(state="disabled")
            self.pages_var.set(1)
            self.pag_status_var.set("Paginación no detectada (analiza el sitio primero)")
        else:
            self.pages_spin.configure(state="normal")
            hint = f", {info.pages_text}" if info.pages_hint else ""
            self.pag_status_var.set(f"Paginación detectada: {info.label}{hint}")

    def _ask_captcha(self, prompt: Prompt) -> None:
        self.lift()
        self.attributes("-topmost", True)
        self.attributes("-topmost", False)
        ok = messagebox.askokcancel(
            "Intervención humana requerida",
            f"{prompt.data['reason']}\n\n"
            "Ve a la ventana del navegador y resuelve el captcha / verificación.\n\n"
            "Cuando la página real ya se vea, presiona ACEPTAR para continuar.\n"
            "Presiona CANCELAR para abortar la operación.",
            parent=self,
        )
        self.ctrl.answer_captcha(bool(ok))

    def _ask_login(self, prompt: Prompt) -> None:
        self.lift()
        resp = LoginDialog(self, prompt.data["url"], prompt.data["error"]).result
        if resp.action == "manual":
            ok = messagebox.askokcancel(
                "Inicio de sesión manual",
                "Ve a la ventana del navegador e inicia sesión (incluye verificación en dos pasos "
                "o captcha si te lo piden).\n\n"
                "Cuando ya estés dentro del sitio, presiona ACEPTAR para continuar.\n"
                "Presiona CANCELAR para abortar.",
                parent=self,
            )
            if not ok:
                resp = LoginResponse("cancel")
        self.ctrl.answer_login(resp)

    # ------------------------------------------------------------- helpers
    def _set_all(self, value: bool) -> None:
        for var in self.element_vars.values():
            var.set(value)

    def _append_log(self, text: str) -> None:
        self.log_text.configure(state="normal")
        self.log_text.insert("end", text + "\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _set_report(self, text: str) -> None:
        self.report_text.configure(state="normal")
        self.report_text.delete("1.0", "end")
        self.report_text.insert("1.0", text)
        self.report_text.configure(state="disabled")

    def _set_busy(self, busy: bool) -> None:
        self.btn_analyze.configure(state="disabled" if busy else "normal")
        known = self.ctrl.analyzed_entry(self.url_var.get()) is not None
        self.btn_reanalyze.configure(state="normal" if known and not busy else "disabled")
        self.btn_extract.configure(state="disabled" if busy else "normal")
        self.btn_cancel.configure(state="normal" if busy else "disabled")

    def _validated_url(self) -> str | None:
        url = self.url_var.get().strip()
        err = self.ctrl.validate_url(url)
        if err:
            messagebox.showwarning("URL inválida", err)
            return None
        return url

    # ------------------------------------------------------------- acciones
    def on_analyze(self) -> None:
        url = self._validated_url()
        if url:
            msg = self.ctrl.analyze_or_reuse(url, self.browser_var.get())
            if msg:
                messagebox.showinfo("Sitio ya analizado", msg)

    def on_reanalyze(self) -> None:
        url = self._validated_url()
        if url:
            self.ctrl.start_reanalysis(url, self.browser_var.get())

    def on_extract(self) -> None:
        url = self._validated_url()
        if not url:
            return
        selected = [k for k, v in self.element_vars.items() if v.get()]
        custom = self.custom_var.get().strip()
        if not selected and not custom:
            messagebox.showwarning("Sin elementos", "Selecciona al menos un tipo de elemento o un selector CSS.")
            return
        try:
            opts = ExtractionOptions(
                url=url, selected=selected, custom_selector=custom,
                browser=self.browser_var.get(),
                wait_seconds=float(self.wait_var.get()),
                scroll_times=int(self.scroll_var.get()),
                max_pages=int(self.pages_var.get()) if self.ctrl.pagination_for(url) else 1,
                method=self.method_var.get(),
                stamp=bool(self.stamp_var.get()),
                clean=[k for k, v in self.clean_vars.items() if v.get()],
            )
        except (tk.TclError, ValueError):
            messagebox.showwarning("Opciones inválidas", "Revisa los valores de espera y scrolls.")
            return
        self.ctrl.start_extraction(opts)

    def on_cancel(self) -> None:
        self.ctrl.cancel()

    def on_export(self, fmt: str) -> None:
        if not self.ctrl.results:
            return
        ext = {"json": ".json", "csv": ".csv", "xlsx": ".xlsx"}[fmt]
        path = filedialog.asksaveasfilename(defaultextension=ext, filetypes=[(fmt.upper(), f"*{ext}")],
                                            initialfile=export_filename(self.ctrl.results_url, ext))
        if not path:
            return
        try:
            if fmt == "json":
                export_json(path, self.ctrl.results, self.ctrl.results_url)
            elif fmt == "xlsx":
                export_xlsx(path, self.ctrl.results, self.ctrl.results_url)
            else:
                export_csv(path, self.ctrl.results)
        except (OSError, ExportUnavailable) as exc:
            messagebox.showerror("Error al exportar", str(exc))
            return
        self.ctrl.log(f"Exportado: {path}")

    # ----------------------------------------------------------- bitácora
    def on_activity_clear(self) -> None:
        self.ctrl.clear_activity()
        self.act_tree.delete(*self.act_tree.get_children())
        self._act_idx = 0

    def on_activity_save(self) -> None:
        text = self.ctrl.activity_text()
        if not text:
            messagebox.showinfo("Bitácora", "La bitácora está vacía.")
            return
        path = filedialog.asksaveasfilename(defaultextension=".txt", filetypes=[("Texto", "*.txt")],
                                            initialfile="bitacora.txt")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text + "\n")
        except OSError as exc:
            messagebox.showerror("Error al guardar", str(exc))
            return
        self.ctrl.record(SISTEMA, f"Bitácora guardada en {path}")

    # ----------------------------------------------------------- historial
    def _selected_entry_id(self) -> int | None:
        sel = self.hist_tree.selection()
        if not sel:
            messagebox.showinfo("Historial", "Selecciona un análisis de la lista.")
            return None
        return int(sel[0])

    def _refresh_history(self) -> None:
        entries = self.ctrl.history.all()
        self.hist_tree.delete(*self.hist_tree.get_children())
        for e in reversed(entries):  # más reciente primero
            self.hist_tree.insert("", "end", iid=str(e.id), values=(
                e.timestamp.strftime("%H:%M:%S"), e.url, e.rendering, e.frameworks,
                e.site_type_label))
        self.notebook.tab(1, text=f"Historial ({len(entries)})")

    def on_history_view(self) -> None:
        entry_id = self._selected_entry_id()
        if entry_id is not None and self.ctrl.view_history(entry_id):
            self.notebook.select(0)

    def on_history_use_url(self) -> None:
        entry_id = self._selected_entry_id()
        if entry_id is not None:
            url = self.ctrl.use_history_url(entry_id)
            if url:
                self.url_var.set(url)

    def on_history_delete(self) -> None:
        entry_id = self._selected_entry_id()
        if entry_id is not None:
            self.ctrl.delete_history(entry_id)

    def on_history_clear(self) -> None:
        if len(self.ctrl.history) and messagebox.askyesno(
                "Limpiar historial", "¿Eliminar todos los análisis guardados?"):
            self.ctrl.clear_history()

    # ----------------------------------------------------------- resultados
    def _load_results(self, data: dict[str, list[dict]]) -> None:
        keys = list(data.keys())
        self.type_combo.configure(values=[f"{k}  ({len(data[k])})" for k in keys])
        self.tree.delete(*self.tree.get_children())
        if keys:
            self.type_combo.current(0)
            self._show_type()
        else:
            self.type_var.set("")
        state = "normal" if keys else "disabled"
        self.btn_json.configure(state=state)
        self.btn_csv.configure(state=state)
        self.btn_xlsx.configure(state=state)

    def _show_type(self) -> None:
        idx = self.type_combo.current()
        results = self.ctrl.results
        if idx < 0 or idx >= len(results):
            return
        key = list(results.keys())[idx]
        records = results[key]
        columns: list[str] = []
        for rec in records:
            for k in rec:
                if k not in columns:
                    columns.append(k)
        self.tree.delete(*self.tree.get_children())
        self.tree.configure(columns=columns)
        for col in columns:
            self.tree.heading(col, text=col)
            self.tree.column(col, width=180, stretch=True)
        for rec in records:
            row = []
            for col in columns:
                val = rec.get(col, "")
                text = str(val) if not isinstance(val, (list, dict)) else repr(val)
                row.append(text[:300])
            self.tree.insert("", "end", values=row)
