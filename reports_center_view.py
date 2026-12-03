"""Reports Center: one screen for every report.

Top: report type, period (with calendar pickers) and the filters that apply to the chosen
report (others are greyed out). Generate Report fills the preview table; click a column
heading to sort. The footer totals always match what is loaded. Export to Excel saves exactly
the on-screen view (same rows, order and totals) as a clean .xlsx.
"""

import os
from datetime import date, datetime, timedelta
from tkinter import messagebox, filedialog
import customtkinter as ctk

import database as db
import printing as pr
import reports
import reports_center as rc
import deps
from ui_common import SearchSelect, Table, DateEntry, title_font, money, kg, BRAND, BRAND_HOVER

ALL = "All"
BY_DATE = "— by date (no session) —"
PERIODS = ["Custom", "Today", "Yesterday", "This Week", "Last 7 Days", "This Month", "Last Month", "This Year"]


def fmt(value, kind):
    if value is None or value == "":
        return ""
    if kind == "kg":
        return value if isinstance(value, str) else kg(value)
    if kind == "money":
        return money(value)
    if kind == "pct":
        return f"{value:,.2f}%"
    if kind == "int":
        return f"{int(value):,}"
    if kind == "pkt":
        return f"{int(round(value)):,} pkt"
    return str(value)


class ReportsCenterView(ctk.CTkFrame):
    def __init__(self, master):
        super().__init__(master, fg_color="transparent")
        self._result = None
        self._sort = (None, False)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)

        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        ctk.CTkLabel(head, text="Reports Center", font=title_font()).pack(side="left")
        self.count_label = ctk.CTkLabel(head, text="", text_color="gray")
        self.count_label.pack(side="right")

        # ---------------- filter bar ----------------
        bar = ctk.CTkFrame(self)
        bar.grid(row=1, column=0, sticky="ew", pady=(0, 6))
        bar.grid_columnconfigure(0, weight=1)
        left = ctk.CTkFrame(bar, fg_color="transparent")
        left.grid(row=0, column=0, sticky="w", padx=12, pady=8)
        row1 = ctk.CTkFrame(left, fg_color="transparent")
        row1.pack(fill="x", pady=(0, 6))
        self.type_menu = self._labelled(row1, "Report Type", lambda box: ctk.CTkOptionMenu(
            box, values=list(rc.REPORTS), width=240, command=self._type_changed, fg_color=BRAND,
            button_color=BRAND_HOVER, button_hover_color=BRAND_HOVER, dynamic_resizing=False))
        self.period = self._labelled(row1, "Period", lambda box: ctk.CTkOptionMenu(
            box, values=PERIODS, width=112, command=self._period_changed, fg_color="#6B6B6B",
            button_color="#4A4A4A", button_hover_color="#3A3A3A", dynamic_resizing=False))
        self.date_from = self._labelled(row1, "From Date", lambda box: DateEntry(box, width=96, command=self._dates_typed))
        self.date_to = self._labelled(row1, "To Date", lambda box: DateEntry(box, width=96, command=self._dates_typed))
        self.session_menu = self._labelled(row1, "Select Session", lambda box: SearchSelect(
            box, values=[BY_DATE], width=225, dynamic_resizing=False, fg_color="#1F3A5F",
            button_color="#16304F", button_hover_color="#16304F", command=lambda _: self._session_changed()))

        row2 = ctk.CTkFrame(left, fg_color="transparent")
        row2.pack(fill="x")
        self.filters = {}
        for key, label, width in (("sr", "SR", 112), ("route", "Route", 108), ("shop", "Shop", 126),
                                  ("supplier", "Supplier", 112), ("category", "Category", 106),
                                  ("product", "Product", 134), ("batch", "Batch ID", 92)):
            self.filters[key] = self._labelled(row2, label, lambda box, key=key, width=width: SearchSelect(
                box, values=[ALL], width=width, dynamic_resizing=False, fg_color=BRAND,
                button_color=BRAND_HOVER, button_hover_color=BRAND_HOVER,
                command=(self._route_changed if key == "route" else
                         self._category_changed if key == "category" else None)))

        btns = ctk.CTkFrame(bar, fg_color="transparent")
        btns.grid(row=0, column=1, sticky="ne", padx=12, pady=8)
        ctk.CTkButton(btns, text="Generate Report", width=150, height=36, fg_color=BRAND, hover_color=BRAND_HOVER,
                      font=ctk.CTkFont(weight="bold"), command=self.generate).pack(pady=(14, 6))
        ctk.CTkButton(btns, text="Export to Excel", width=150, height=32, fg_color="#2E7D32",
                      hover_color="#1B5E20", command=self._export).pack(pady=(0, 6))
        ctk.CTkButton(btns, text="Reset Filters", width=150, height=26, fg_color="transparent", border_width=1,
                      text_color=("gray20", "gray80"), command=self._reset).pack()

        info = ctk.CTkFrame(self, fg_color="transparent")
        info.grid(row=2, column=0, sticky="ew", pady=(0, 6))
        info.grid_columnconfigure(0, weight=1)
        self.header = ctk.CTkLabel(info, text="", anchor="w", font=ctk.CTkFont(size=16, weight="bold"),
                                   text_color="#1F3A5F", fg_color=("#E3EAF3", "#22303F"), corner_radius=8)
        self.header.configure(text="   Choose a report and press Generate Report.")
        self.header.grid(row=0, column=0, sticky="ew", ipady=6)

        self.table_holder = ctk.CTkFrame(self, fg_color="transparent")
        self.table_holder.grid(row=3, column=0, sticky="nsew")
        self.table_holder.grid_columnconfigure(0, weight=1)
        self.table_holder.grid_rowconfigure(0, weight=1)
        self.table = None
        self.placeholder = ctk.CTkLabel(self.table_holder, text="Choose a report and press Generate Report.",
                                        text_color="gray", font=ctk.CTkFont(size=15))
        self.placeholder.grid(row=0, column=0)

        # ---------------- summary box + note (clean_report) ----------------
        import clean_report
        self.footer = clean_report.SummaryBlock(self)
        self.footer.grid(row=4, column=0, sticky="ew", pady=(8, 0))
        self.note = ctk.CTkLabel(self, text="", text_color="gray", anchor="w", justify="left", wraplength=1100)
        self.note.grid(row=5, column=0, sticky="ew", pady=(4, 0))

        self.period.set("This Month")
        self._period_changed("This Month")
        self.type_menu.set(list(rc.REPORTS)[0])
        self._type_changed(self.type_menu.get())

    # ------------------------------------------------------------------ #
    def _labelled(self, parent, label, make):
        """A small caption above a control. make(box) creates the control inside the box."""
        box = ctk.CTkFrame(parent, fg_color="transparent")
        box.pack(side="left", padx=(0, 10))
        lab = ctk.CTkLabel(box, text=label, anchor="w", height=18, font=ctk.CTkFont(size=12))
        lab.pack(anchor="w")
        widget = make(box)
        widget.pack(anchor="w")
        widget.label = lab
        return widget

    def on_show(self):
        reps = db.get_sales_reps()
        self._srs = {r["name"]: r["id"] for r in reps}
        self._routes = {r["name"]: r["id"] for r in db.get_routes()}
        self._shops_all = db.get_shops()
        self._suppliers = {s["name"]: s["id"] for s in db.get_suppliers_simple()}
        self._cats = {c["name"]: c["id"] for c in db.get_categories()}
        self._fill("sr", [ALL, rc.UNASSIGNED] + list(self._srs))
        self._fill("route", [ALL] + list(self._routes))
        self._fill_shops()
        self._fill("supplier", [ALL] + list(self._suppliers))
        self._fill("category", [ALL] + list(self._cats))
        self._fill_products()
        self._fill("batch", [ALL] + [c["cc_no"] for c in db.get_count_corrections()])
        self._sessions = {db.session_label(x): x["id"] for x in db.get_sessions()}
        cur = self.session_menu.get()
        vals = [BY_DATE] + list(self._sessions)
        self.session_menu.configure(values=vals)
        self.session_menu.set(cur if cur in vals else BY_DATE)
        self._session_changed()

    def _session_id(self):
        return getattr(self, "_sessions", {}).get(self.session_menu.get())

    def _session_changed(self):
        """A session replaces the period / dates."""
        self._type_changed(self.type_menu.get())

    def _fill(self, key, values):
        m = self.filters[key]
        cur = m.get()
        m.configure(values=values)
        m.set(cur if cur in values else ALL)

    def _fill_shops(self):
        rid = self._routes.get(self.filters["route"].get())
        shops = [s for s in self._shops_all if not rid or s["route_id"] == rid]
        self._shops = {f'{s["name"]} ({s["route"]})': s["id"] for s in shops}
        self._fill("shop", [ALL] + list(self._shops))

    def _fill_products(self):
        cid = self._cats.get(self.filters["category"].get())
        prods = [p for p in db.get_products() if not cid or p["category_id"] == cid]
        self._products = {f'{p["product_id"]}  {p["name"]}': p["product_id"] for p in prods}
        self._fill("product", [ALL] + list(self._products))

    def _route_changed(self, _v):
        self._fill_shops()

    def _category_changed(self, _v):
        self._fill_products()

    def _reset(self):
        for m in self.filters.values():
            m.set(ALL)
        self._fill_shops()
        self._fill_products()

    def _type_changed(self, name):
        used = rc.REPORTS[name][1]
        for key, menu in self.filters.items():
            on = key in used
            menu.configure(state="normal" if on else "disabled")
            menu.label.configure(text_color=("gray10", "gray90") if on else "gray60")
        ses_on = "dates" in used
        self.session_menu.configure(state="normal" if ses_on else "disabled")
        self.session_menu.label.configure(text_color=("gray10", "gray90") if ses_on else "gray60")
        dates_on = (ses_on and not self._session_id()) or "dates_only" in used    # dates_only: never by session
        for w in (self.date_from, self.date_to):
            w.configure_state(dates_on)
            w.label.configure(text_color=("gray10", "gray90") if dates_on else "gray60")
        self.period.configure(state="normal" if dates_on else "disabled")

    def _period_changed(self, p):
        t = date.today()
        if p == "Today":
            a = b = t
        elif p == "Yesterday":
            a = b = t - timedelta(days=1)
        elif p == "This Week":
            a, b = t - timedelta(days=t.weekday()), t
        elif p == "Last 7 Days":
            a, b = t - timedelta(days=6), t
        elif p == "This Month":
            a, b = t.replace(day=1), t
        elif p == "Last Month":
            b = t.replace(day=1) - timedelta(days=1)
            a = b.replace(day=1)
        elif p == "This Year":
            a, b = t.replace(month=1, day=1), t
        else:
            return
        self.date_from.set(a.isoformat())
        self.date_to.set(b.isoformat())

    def _dates_typed(self):
        self.period.set("Custom")

    # ------------------------------------------------------------------ #
    def _filter_values(self):
        sr = self.filters["sr"].get()
        return {
            "date_from": self.date_from.get(), "date_to": self.date_to.get(),
            "sr_id": None if sr == ALL else (0 if sr == rc.UNASSIGNED else self._srs.get(sr)),
            "route_id": self._routes.get(self.filters["route"].get()),
            "shop_id": self._shops.get(self.filters["shop"].get()),
            "supplier_id": self._suppliers.get(self.filters["supplier"].get()),
            "category_id": self._cats.get(self.filters["category"].get()),
            "product_id": self._products.get(self.filters["product"].get()),
            "batch_no": None if self.filters["batch"].get() == ALL else self.filters["batch"].get(),
            "session_id": self._session_id() if "dates" in rc.REPORTS[self.type_menu.get()][1] else None,
        }

    def _filter_text(self):
        name = self.type_menu.get()
        used = rc.REPORTS[name][1]
        parts = []
        if "dates" in used:
            sid = self._session_id()
            parts.append(self.session_menu.get() if sid else f"{self.date_from.get()} to {self.date_to.get()}")
        elif "dates_only" in used:
            parts.append(f"{self.date_from.get()} to {self.date_to.get()}")
        labels = {"sr": "SR", "route": "Route", "shop": "Shop", "supplier": "Supplier", "category": "Category",
                  "product": "Product", "batch": "Batch"}
        for key, label in labels.items():
            if key in used and self.filters[key].get() != ALL:
                parts.append(f"{label}: {self.filters[key].get()}")
        return " · ".join(parts) if parts else "All records"

    def generate(self):
        name = self.type_menu.get()
        used = rc.REPORTS[name][1]
        if self.period.get() != "Custom" and (("dates" in used and not self._session_id()) or "dates_only" in used):
            self._period_changed(self.period.get())          # "Today" etc. always means today
        try:
            res = rc.run(name, self._filter_values())
        except db.ValidationError as e:
            messagebox.showwarning("Reports Center", str(e), parent=self)
            return
        self._result = res
        self._result_name = name
        self._result_filters = self._filter_text()
        self._sort = (None, False)
        self._build_table(res)
        self._build_footer(res)
        self.note.configure(text=res.get("note") or "")
        self.header.configure(text=f"   {name}   ·   {res.get('header') or self._result_filters}")
        n = sum(1 for r in res["rows"] if not r.get("_subtotal"))
        self.count_label.configure(text=f"{n} row(s)")

    def _build_table(self, res):
        if self.table is not None:
            self.table.destroy()
        self.placeholder.grid_remove()
        cols = [(key, head, width, "w" if kind in ("text",) else ("center" if kind == "date" else "e"))
                for key, head, kind, width in res["columns"]]
        self.table = Table(self.table_holder, cols, shrink=False)
        self.table.grid(row=0, column=0, sticky="nsew")
        self.table.tree.tag_configure("sub", font=("Segoe UI", 11, "bold"))
        self.table.tree.tag_configure("pos", foreground="#2E7D32")
        self.table.tree.tag_configure("neg", foreground="#C62828")
        xs = ctk.CTkScrollbar(self.table_holder, orientation="horizontal", command=self.table.tree.xview)
        self.table.tree.configure(xscrollcommand=xs.set)
        xs.grid(row=1, column=0, sticky="ew")
        for key, head, kind, width in res["columns"]:
            self.table.tree.heading(key, command=lambda k=key: self._sort_by(k))
        if not res["rows"]:
            self.placeholder.configure(text="No records match these filters.")
            self.placeholder.grid(row=0, column=0)
            self.placeholder.lift()
        self._load_rows()

    def _load_rows(self):
        res = self._result
        kinds = {k: kind for k, _, kind, _ in res["columns"]}
        rows = res["rows"]
        import clean_report as _cr
        self.table.load([tuple(_cr.unit_cell(r, kinds[k], r.get(k), fmt) for k in kinds) for r in rows],
                        iid_key=lambda n: n,
                        tag_fn=lambda n: rows[n].get("_tag"))
        import clean_report
        clean_report.mark_totals(self.table, res, rows)

    def _sort_by(self, key):
        res = self._result
        if not res:
            return
        rev = not self._sort[1] if self._sort[0] == key else False
        self._sort = (key, rev)
        kind = {k: kind for k, _, kind, _ in res["columns"]}[key]
        rows = [r for r in res["rows"] if not r.get("_subtotal")]      # subtotals don't survive a re-sort
        num = kind in ("kg", "money", "pct", "int")
        nv = lambda v: v if isinstance(v, (int, float)) else 0       # '12 kg · 3 pkt' text sorts as 0
        rows.sort(key=lambda r: nv(r.get(key) or 0) if num else str(r.get(key) or "").lower(), reverse=rev)
        res["rows"] = rows
        self._load_rows()
        for k, head, _, _ in res["columns"]:
            arrow = (" ▼" if rev else " ▲") if k == key else ""
            self.table.tree.heading(k, text=head + arrow)

    def _build_footer(self, res):
        self.footer.show(res["summary"], fmt)

    # ------------------------------------------------------------------ #
    def _export(self):
        if not self._result:
            messagebox.showinfo("Export", "Generate a report first.", parent=self)
            return
        folder = os.path.join(reports.REPORT_DIR, "Custom")
        os.makedirs(folder, exist_ok=True)
        safe = "".join(ch if ch.isalnum() else "_" for ch in self._result_name).strip("_")
        while "__" in safe:
            safe = safe.replace("__", "_")
        default = f"{safe}_{datetime.now():%Y%m%d_%H%M}.xlsx"
        path = filedialog.asksaveasfilename(parent=self, title="Export to Excel", initialdir=folder,
                                            initialfile=default, defaultextension=".xlsx",
                                            filetypes=[("Excel workbook", "*.xlsx")])
        if not path:
            return
        try:
            deps.with_install(self, lambda: rc.export_xlsx(path, self._result_name, self._result_filters,
                                                           self._result), "Excel export")
        except reports.ReportError as e:
            messagebox.showwarning("Export", str(e), parent=self)
            return
        if messagebox.askyesno("Export", f"Saved:\n{path}\n\nOpen it now?", parent=self):
            try:
                pr.open_file(path)
            except OSError as e:
                messagebox.showwarning("Export", str(e), parent=self)
