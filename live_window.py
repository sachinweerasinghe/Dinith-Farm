"""Live module — its own window, completely standalone (Chicken & Pork processing runs).

Opened only from the single 'Live ↗' button in the main sidebar. Uses only the live_* tables (live_db.py), never
touches company data and never refreshes / notifies any other screen.

Sections: Home · Chicken Processing · Pork Processing · Live Suppliers · Supplier Finance · Destinations / Buyers ·
Run History & Reports · Live Settings. The bar under the title shows the Live Working Date (its own calendar date,
separate from Wholesale Sessions and Own Shop dates) with 'Close Live Day'.
"""
from datetime import date
from tkinter import messagebox
import customtkinter as ctk

import live_db as ldb
import live_reports as lrep
import live_yield
import live_pork_window as lpw          # Pork Processing (two linked stages, live_pork_* tables)
from database import ValidationError
from ui_common import Table, DateEntry, title_font, section_font, money, stat_card, style_treeview, add_input_rule, \
    show_invalid, DANGER, DANGER_HOVER

ORANGE = "#D84315"
ORANGE_HOVER = "#BF360C"
LIGHT = ("#FBE9E7", "#3A2420")
LOSS = "#C62828"

SECTIONS = ("Home", "Chicken Processing", "Pork Processing", "Live Suppliers", "Supplier Finance",
            "Destinations / Buyers", "Run History & Reports", "Live Settings")
ICONS = {"Home": "🏠", "Chicken Processing": "🐔", "Pork Processing": "🐖", "Live Suppliers": "🚚",
         "Supplier Finance": "💰", "Destinations / Buyers": "🏪",
         "Run History & Reports": "📊", "Live Settings": "⚙"}


def _btn(master, text, cmd, width=120, danger=False, ghost=False, **kw):
    if ghost:
        return ctk.CTkButton(master, text=text, width=width, command=cmd, fg_color="transparent", border_width=1,
                             text_color=("gray20", "gray80"), **kw)
    return ctk.CTkButton(master, text=text, width=width, command=cmd, fg_color=DANGER if danger else ORANGE,
                         hover_color=DANGER_HOVER if danger else ORANGE_HOVER, **kw)


def _set(entry, value):
    if entry.get():
        entry.delete(0, "end")
    if value not in (None, ""):
        entry.insert(0, str(value))


def _pct_text(frac):
    return "" if frac is None else f"{frac * 100:g}"


def _num_text(v, nd=None):
    if v is None:
        return ""
    return f"{v:g}" if nd is None else f"{v:.{nd}f}"


def _seg(master, values, command=None, width=None):
    kw = {"width": width} if width else {}
    s = ctk.CTkSegmentedButton(master, values=values, selected_color=ORANGE, selected_hover_color=ORANGE_HOVER,
                               command=command, **kw)
    s.set(values[0])
    return s


def _tag_table(t):
    t.tree.tag_configure("good", background="#C8E6C9", foreground="#1B5E20")
    t.tree.tag_configure("loss", foreground=LOSS)
    t.tree.tag_configure("warn", background="#FFE0B2", foreground="#8A4B00")
    t.tree.tag_configure("bold", font=("TkDefaultFont", 10, "bold"))
    t.tree.tag_configure("section", background="#FBE9E7", font=("TkDefaultFont", 10, "bold"))


def _show_result(table, res):
    """Load a report result's main rows into a Table (columns must match)."""
    import clean_report
    cols = res["columns"]
    rows = res["rows"]
    tag = res.get("row_tag")
    table.load([[lrep.fmt(r.get(k), kind) for k, _, kind, _ in cols] for r in rows], iid_key=lambda i: i,
               tag_fn=(lambda i: tag(rows[i])) if tag else None)
    clean_report.mark_totals(table, res, rows)


def _open_file(win, path, what="file"):
    if messagebox.askyesno("Live", f"Saved:\n{path}\n\nOpen the {what} now?", parent=win):
        try:
            import printing as _pr
            _pr.open_file(path)
        except Exception as e:                    # noqa: BLE001
            messagebox.showwarning("Live", f"Couldn't open the file:\n{e}", parent=win)


# =========================================================================== #
# Window
# =========================================================================== #
class LiveWindow(ctk.CTkToplevel):
    def __init__(self, master):
        super().__init__(master)
        ldb.init()                                   # creates the live_* tables on first open (nothing else)
        self.title("Dinith Farm — Live (Chicken & Pork Processing)")
        self.geometry("1360x820")
        self.minsize(1180, 680)
        self.after(0, self._maximise)
        style_treeview()
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(2, weight=1)
        top = ctk.CTkFrame(self, fg_color=ORANGE, corner_radius=0, height=58)
        top.grid(row=0, column=0, columnspan=2, sticky="ew")
        top.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(top, text="Live — Processing Runs", text_color="white",
                     font=ctk.CTkFont(size=22, weight="bold")).grid(row=0, column=0, padx=20, pady=10)
        ctk.CTkLabel(top, text="Chicken & Pork processing · Live-only suppliers · kept separate from every other "
                               "module", text_color="#FFE0D6").grid(row=0, column=1, sticky="w")
        self.head_right = ctk.CTkLabel(top, text="", text_color="white", font=ctk.CTkFont(size=15, weight="bold"))
        self.head_right.grid(row=0, column=2, padx=20)
        # ---- Live Working Date bar ----
        bar = ctk.CTkFrame(self, fg_color=LIGHT, corner_radius=0, height=50)
        bar.grid(row=1, column=0, columnspan=2, sticky="ew")
        bar.grid_columnconfigure(1, weight=1)
        self.day_lbl = ctk.CTkLabel(bar, text="", font=ctk.CTkFont(size=17, weight="bold"), text_color=ORANGE)
        self.day_lbl.grid(row=0, column=0, padx=(20, 14), pady=8)
        self.day_info = ctk.CTkLabel(bar, text="", text_color=("gray25", "gray75"))
        self.day_info.grid(row=0, column=1, sticky="w")
        _btn(bar, "↺ Re-open last closed day", self.reopen_day, width=180, ghost=True).grid(row=0, column=2, padx=6)
        self.close_btn = _btn(bar, "✔ Close Live Day", self.close_day, width=230,
                              font=ctk.CTkFont(size=14, weight="bold"))
        self.close_btn.grid(row=0, column=3, padx=(0, 20), pady=8)
        nav = ctk.CTkFrame(self, width=230, corner_radius=0)
        nav.grid(row=2, column=0, sticky="ns")
        nav.grid_propagate(False)
        nav.grid_columnconfigure(0, weight=1)
        self.nav_buttons = {}
        for i, name in enumerate(SECTIONS):
            b = ctk.CTkButton(nav, text=f"{ICONS[name]}  {name}", anchor="w", height=40, corner_radius=8,
                              fg_color="transparent", text_color=("gray15", "gray90"), hover_color=LIGHT,
                              font=ctk.CTkFont(size=14), command=lambda n=name: self.show(n))
            b.grid(row=i, column=0, sticky="ew", padx=10, pady=(14 if i == 0 else 3, 3))
            self.nav_buttons[name] = b
        body = ctk.CTkFrame(self, fg_color="transparent")
        body.grid(row=2, column=1, sticky="nsew", padx=14, pady=12)
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(0, weight=1)
        self.panels = {"Home": HomePanel(body, self), "Chicken Processing": ChickenPanel(body, self),
                       "Pork Processing": lpw.PorkSection(body, self, legacy_cls=PorkPanel), "Live Suppliers": SuppliersPanel(body, self),
                       "Supplier Finance": SupplierFinancePanel(body, self),
                       "Destinations / Buyers": DestinationsPanel(body, self),
                       "Run History & Reports": ReportsPanel(body, self), "Live Settings": SettingsPanel(body, self)}
        for p in self.panels.values():
            p.grid(row=0, column=0, sticky="nsew")
        self.current = None
        self.update_day_bar()
        self.show("Home")

    def _maximise(self):
        try:
            self.state("zoomed")
        except Exception:
            pass

    def show(self, name):
        self.current = name
        for n, b in self.nav_buttons.items():
            on = n == name
            b.configure(fg_color=ORANGE if on else "transparent", text_color="white" if on else ("gray15", "gray90"),
                        hover_color=ORANGE_HOVER if on else LIGHT)
        p = self.panels[name]
        p.tkraise()
        p.refresh()

    def refresh_all(self):
        st = ldb.home_stats()
        self.head_right.configure(text=f"{st['month_runs']} run(s) this month")
        self.update_day_bar()
        if self.current:
            self.panels[self.current].refresh()

    # ---- Live Working Date ----
    def update_day_bar(self):
        d = ldb.open_date()
        today = date.today().isoformat()
        n = ldb.day_runs(d)
        behind = (date.today() - date.fromisoformat(d)).days
        self.day_lbl.configure(text=f"📅 Live Working Date:  {d}  (Open)")
        self.day_info.configure(text=f"System date {today}   ·   {n} run(s) on {d}"
                                     + (f"   ·   {behind} day(s) behind today — close earlier days to catch up"
                                        if behind > 0 else ""))
        self.close_btn.configure(text=f"✔ Close Live Day {d}")

    def close_day(self):
        d = ldb.open_date()
        if d > date.today().isoformat():
            messagebox.showinfo("Close Live Day", f"{d} hasn't come yet — Live Day {d} can be closed on or after "
                                                  "that date.", parent=self)
            return
        nxt = ldb._next_date(d)
        n = ldb.day_runs(d)
        if n:
            text = (f"Are you sure you want to close Live Day {d}? Once closed, runs on this date will be locked and "
                    f"the Live working date will advance to {nxt}.")
            ok = "Yes, Close Day"
        else:
            text = (f"No processing runs were recorded for {d}. Are you surely ready to close this day as a No-Run / "
                    f"Holiday day and move to {nxt}?")
            ok = "Yes, Close Empty Day"
        if not ConfirmDialog.ask(self, "Close Live Day", text, ok):
            return
        try:
            res = ldb.close_live_day()
        except ValidationError as e:
            show_invalid(self, "Close Live Day", e)
            return
        self.refresh_all()
        messagebox.showinfo("Close Live Day", f"Live Day {res['date']} closed ✓ ({res['status']}, {res['runs']} "
                                              f"run(s)).\nLive Working Date is now {res['next']}.", parent=self)

    def reopen_day(self):
        days = [x for x in ldb.get_days() if x["status"] != "Open"]
        if not days:
            messagebox.showinfo("Re-open Live Day", "No Live Day has been closed yet.", parent=self)
            return
        last = days[-1]["live_date"]
        if not ConfirmDialog.ask(self, "Re-open Live Day",
                                 f"Re-open Live Day {last}? Its runs become editable again and the Live Working "
                                 f"Date steps back to {last}.", "Yes, Re-open"):
            return
        try:
            ldb.reopen_last_day()
        except ValidationError as e:
            show_invalid(self, "Re-open Live Day", e)
            return
        self.refresh_all()

    def data_changed(self):
        self.refresh_all()

    def edit_run(self, run_id):
        run = ldb.get_run(run_id)
        if not run:
            return
        name = "Chicken Processing" if run["animal"] == "CHICKEN" else "Pork Processing"
        self.panels[name].pending_run = run_id
        self.show(name)


class _Panel(ctk.CTkFrame):
    def __init__(self, master, win):
        super().__init__(master, fg_color="transparent")
        self.win = win

    def refresh(self):
        pass


# =========================================================================== #
# Home
# =========================================================================== #
class HomePanel(_Panel):
    def __init__(self, master, win):
        super().__init__(master, win)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)
        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew")
        ctk.CTkLabel(head, text="Live Home", font=title_font()).pack(side="left")
        _btn(head, "🐖 New Pork Run", lambda: self._new("Pork Processing"), width=150).pack(side="right")
        _btn(head, "🐔 New Chicken Run", lambda: self._new("Chicken Processing"), width=160).pack(side="right",
                                                                                                padx=6)
        cards = ctk.CTkFrame(self, fg_color="transparent")
        cards.grid(row=1, column=0, sticky="ew", pady=10)
        self.stats = {}
        for i, t in enumerate(("Runs this month", "Live kg this month", "Net output kg this month",
                               "Profit this month (Rs.)", "Chicken / Pork runs (all)", "Live suppliers")):
            cards.grid_columnconfigure(i, weight=1)
            f, v = stat_card(cards, t)
            f.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 8, 0))
            self.stats[t] = v
        ctk.CTkLabel(self, text="Recent runs (click to open its calculation in Run History)",
                     font=section_font()).grid(row=2, column=0, sticky="w")
        self.table = Table(self, [("no", "Run ID", 130, "w"), ("date", "Date", 100, "center"),
                                  ("animal", "Animal", 80, "center"), ("sup", "Live Supplier", 180, "w"),
                                  ("animals", "Animals", 80, "e"), ("live", "Live kg", 100, "e"),
                                  ("net", "Net kg", 100, "e"), ("cost", "Total Cost (Rs.)", 130, "e"),
                                  ("profit", "Profit (Rs.)", 120, "e")])
        self.table.grid(row=3, column=0, sticky="nsew", pady=(4, 0))
        _tag_table(self.table)
        self.table.tree.bind("<Double-1>", lambda e: self._open())
        self.table.tree.bind("<<TreeviewSelect>>", lambda e: self._open())
        ctk.CTkLabel(self, text="Live records stay inside this window — they are never posted to Finance, stock, "
                                "suppliers, shops or reports of the other modules.", text_color="gray").grid(
            row=4, column=0, sticky="w", pady=(6, 0))

    def _new(self, panel):
        self.win.panels[panel].pending_new = True
        self.win.show(panel)

    def refresh(self):
        st = ldb.home_stats()
        self.win.head_right.configure(text=f"{st['month_runs']} run(s) this month")
        self.stats["Runs this month"].configure(text=f"{st['month_runs']}")
        self.stats["Live kg this month"].configure(text=f"{st['month_live']:,.1f}")
        self.stats["Net output kg this month"].configure(text=f"{st['month_net']:,.1f}")
        self.stats["Profit this month (Rs.)"].configure(text=money(st["month_profit"]))
        self.stats["Chicken / Pork runs (all)"].configure(text=f"{st['chicken_runs']} / {st['pork_runs']}")
        self.stats["Live suppliers"].configure(text=f"{st['suppliers']}")
        runs = ldb.get_runs()[:40]
        self._runs = runs
        self.table.load([(r["run_no"], r["run_date"], ldb.ANIMAL_TEXT[r["animal"]], r["supplier_name"],
                          f"{r['animals']:,}", f"{r['live_kg']:,.1f}", f"{r['net_output_kg']:,.1f}",
                          money(r["total_cost"]), money(r["profit"]) if r["revenue"] else "—") for r in runs],
                        iid_key=lambda i: runs[i]["id"],
                        tag_fn=lambda i: "loss" if runs[i]["revenue"] and runs[i]["profit"] < 0 else None)

    def _open(self):
        iid = self.table.selected()
        if iid:
            rp = self.win.panels["Run History & Reports"]
            rp.focus_run = int(iid)
            self.win.show("Run History & Reports")


# =========================================================================== #
# Dynamic output rows
# =========================================================================== #
class RowEditor(ctk.CTkFrame):
    """Editable list of rows. spec: [(key, header, width, kind)] — kind: 'text' (destination combo), 'kg', 'int',
    'money', 'pct', 'cat' (pork category combo)."""

    def __init__(self, master, spec, on_change, add_text="➕ Add row", values=None, on_cat=None):
        super().__init__(master, fg_color="transparent")
        self.spec = spec
        self.on_change = on_change
        self.values = values or (lambda: [])
        self.on_cat = on_cat
        self.rows = []
        self.head = ctk.CTkFrame(self, fg_color="transparent")
        self.head.pack(fill="x")
        for key, header, width, kind in spec:
            ctk.CTkLabel(self.head, text=header, width=width, anchor="w", text_color="gray",
                         font=ctk.CTkFont(size=12)).pack(side="left", padx=2)
        self.body = ctk.CTkFrame(self, fg_color="transparent")
        self.body.pack(fill="x")
        _btn(self, add_text, lambda: self.add_row(focus=True), width=130, ghost=True, height=26).pack(anchor="w",
                                                                                                   pady=(2, 0))

    def add_row(self, values=None, focus=False):
        values = values or {}
        fr = ctk.CTkFrame(self.body, fg_color="transparent")
        fr.pack(fill="x", pady=1)
        widgets = {}
        for key, header, width, kind in self.spec:
            if kind in ("text", "cat"):
                vals = self.values() if kind == "text" else [c["name"] for c in ldb.get_pork_categories()]
                w = ctk.CTkComboBox(fr, width=width, values=vals or [""],
                                    command=(lambda v, f=fr: self._cat_chosen(f)) if kind == "cat" else
                                    (lambda v: self.on_change()))
                w.set(values.get(key) or "")
                w._entry.bind("<KeyRelease>", lambda e: self.on_change(), add="+")
                if kind == "cat":
                    w._entry.bind("<FocusOut>", lambda e, f=fr: self._cat_chosen(f, keep=True), add="+")
            else:
                w = ctk.CTkEntry(fr, width=width, justify="right")
                add_input_rule(w, {"kg": "kg", "int": "int", "money": "money", "pct": "money"}[kind])
                v = values.get(key)
                if v not in (None, "", 0) or (v == 0 and kind == "pct"):
                    w.insert(0, str(v))
                w.bind("<KeyRelease>", lambda e: self.on_change(), add="+")
            w.pack(side="left", padx=2)
            widgets[key] = w
        ctk.CTkButton(fr, text="✕", width=28, height=26, fg_color="transparent", text_color=LOSS, hover_color=LIGHT,
                      command=lambda f=fr: self.remove(f)).pack(side="left", padx=4)
        self.rows.append((fr, widgets))
        if focus:
            first = widgets[self.spec[0][0]]
            (first._entry if hasattr(first, "_entry") else first).focus_set()
        self.on_change()
        return widgets

    def _cat_chosen(self, frame, keep=False):
        if self.on_cat:
            w = next(ws for f, ws in self.rows if f is frame)
            self.on_cat(w, keep)
        self.on_change()

    def remove(self, frame):
        self.rows = [(f, w) for f, w in self.rows if f is not frame]
        frame.destroy()
        self.on_change()

    def clear(self):
        for f, _ in self.rows:
            f.destroy()
        self.rows = []

    def get(self):
        out = []
        for _, ws in self.rows:
            out.append({k: ws[k].get().strip() for k, *_ in self.spec})
        return out

    def refresh_values(self):
        vals = self.values()
        cats = [c["name"] for c in ldb.get_pork_categories()]
        for _, ws in self.rows:
            for key, header, width, kind in self.spec:
                if kind == "text":
                    ws[key].configure(values=vals or [""])
                elif kind == "cat":
                    ws[key].configure(values=cats or [""])


# =========================================================================== #
# Run form (shared by Chicken & Pork)
# =========================================================================== #
class RunPanel(_Panel):
    animal = "CHICKEN"

    def __init__(self, master, win):
        super().__init__(master, win)
        self.run_id = None
        self.run_no = None
        self.pending_run = None
        self.pending_new = False
        self.grid_columnconfigure(0, weight=0, minsize=690)
        self.grid_columnconfigure(1, weight=1, minsize=420)
        self.grid_rowconfigure(1, weight=1)
        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, columnspan=2, sticky="ew")
        self.title_lbl = ctk.CTkLabel(head, text="", font=title_font())
        self.title_lbl.pack(side="left")
        self.no_lbl = ctk.CTkLabel(head, text="", font=ctk.CTkFont(size=16, weight="bold"), text_color=ORANGE)
        self.no_lbl.pack(side="left", padx=14)
        _btn(head, "🗑 Delete Run", self.delete, width=120, danger=True).pack(side="right")
        _btn(head, "New Run", self.new_run, width=100, ghost=True).pack(side="right", padx=6)
        self.save_btn = _btn(head, "💾 Save Run", self.save, width=140)
        self.save_btn.pack(side="right")
        self.form = ctk.CTkScrollableFrame(self, width=660)
        self.form.grid(row=1, column=0, sticky="nsew", pady=(8, 0), padx=(0, 10))
        self.form.grid_columnconfigure(0, weight=1)
        right = ctk.CTkFrame(self, fg_color="transparent")
        right.grid(row=1, column=1, sticky="nsew", pady=(8, 0))
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(2, weight=1)
        ctk.CTkLabel(right, text="Step-by-step calculation (live)", font=section_font()).grid(row=0, column=0,
                                                                                            sticky="w")
        self.banner = ctk.CTkLabel(right, text="", text_color="white", fg_color=LOSS, corner_radius=6,
                                   wraplength=520, justify="left", anchor="w")
        self.banner.grid(row=1, column=0, sticky="ew", pady=(4, 4))
        self.result = Table(right, [("section", "Section", 90, "w"), ("step", "Step", 270, "w"),
                                    ("exact", "Exact", 125, "e"), ("used", "Used", 105, "e"),
                                    ("note", "Note", 300, "w")], shrink=False)
        self.result.grid(row=2, column=0, sticky="nsew")
        hs = ctk.CTkScrollbar(self.result, orientation="horizontal", command=self.result.tree.xview)
        self.result.tree.configure(xscrollcommand=hs.set)
        hs.grid(row=1, column=0, sticky="ew")
        _tag_table(self.result)
        self.kpi = ctk.CTkLabel(right, text="", font=ctk.CTkFont(size=14, weight="bold"), justify="left",
                                anchor="w")
        self.kpi.grid(row=3, column=0, sticky="ew", pady=(6, 0))
        self.pwd = ctk.CTkLabel(right, text="", font=ctk.CTkFont(size=13, weight="bold"), justify="left", anchor="w",
                                corner_radius=8, fg_color=LIGHT, wraplength=480)
        self.pwd.grid(row=4, column=0, sticky="ew", pady=(6, 0), ipady=4, ipadx=8)
        self._calc_job = None
        self._build_header()
        self._build_body()
        self._build_costs()
        self._build_after_costs()
        self.fields = {"date": self.date, "animals": self.animals, "live_kg": self.live_kg, "rate": self.rate,
                       "transport": self.transport, "waste": self.waste, "other": self.other}
        self.fields["labor"] = self.labor_total
        for k in ("on_ice", "sl_ice", "on_yield", "sl_yield", "on_price", "sl_price"):
            if hasattr(self, k):
                self.fields[k] = getattr(self, k)

    # ---- header (shared) ----
    def _card(self, title):
        f = ctk.CTkFrame(self.form)
        f.pack(fill="x", pady=(0, 8))
        ctk.CTkLabel(f, text=title, font=section_font()).grid(row=0, column=0, columnspan=8, sticky="w", padx=10,
                                                             pady=(8, 2))
        return f

    def _lab(self, f, text, r, c):
        ctk.CTkLabel(f, text=text).grid(row=r, column=c, sticky="e", padx=(10, 4), pady=3)

    def _build_header(self):
        f = self._card("Run details")
        self._lab(f, "Date", 1, 0)
        self.date = DateEntry(f, width=110, command=self.recalc)
        self.date.grid(row=1, column=1, sticky="w")
        self._lab(f, "Live Supplier *", 1, 2)
        self.supplier = ctk.CTkComboBox(f, width=210, values=[""], command=lambda v: self._sup_changed())
        self.supplier.grid(row=1, column=3, sticky="w")
        self.supplier._entry.bind("<KeyRelease>", lambda e: self._sup_changed(), add="+")
        self.sup_hint = ctk.CTkLabel(f, text="", text_color="gray", font=ctk.CTkFont(size=11))
        self.sup_hint.grid(row=2, column=0, columnspan=2, sticky="e", padx=(10, 4))
        self._lab(f, "Source Farm", 2, 2)
        self._farm_map = {ldb.UNSPECIFIED_FARM: None}
        self.farm = ctk.CTkOptionMenu(f, width=210, values=[ldb.UNSPECIFIED_FARM], fg_color=ORANGE,
                                      button_color=ORANGE_HOVER, button_hover_color=ORANGE_HOVER,
                                      dynamic_resizing=False)
        self.farm.grid(row=2, column=3, sticky="w", pady=3)
        self._lab(f, "Reference / Batch Note", 3, 0)
        self.reference = ctk.CTkEntry(f, width=150, placeholder_text="optional")
        self.reference.grid(row=3, column=1, sticky="w")
        self._lab(f, "Number of Animals *", 3, 2)
        self.animals = add_input_rule(ctk.CTkEntry(f, width=110, justify="right"), "int")
        self.animals.grid(row=3, column=3, sticky="w", padx=(0, 10))
        self._lab(f, "Total Live Weight (kg) *", 4, 0)
        self.live_kg = add_input_rule(ctk.CTkEntry(f, width=150, justify="right"), "kg")
        self.live_kg.grid(row=4, column=1, sticky="w")
        self._lab(f, "Live Buying Rate (Rs./kg) *", 4, 2)
        self.rate = add_input_rule(ctk.CTkEntry(f, width=110, justify="right"), "money")
        self.rate.grid(row=4, column=3, sticky="w", padx=(0, 10))
        self._lab(f, "Live Purchase Cost", 5, 0)
        self.purchase = ctk.CTkLabel(f, text="—", font=ctk.CTkFont(weight="bold"))
        self.purchase.grid(row=5, column=1, sticky="w")
        self._lab(f, "Rounding Mode", 6, 0)
        self.mode = _seg(f, list(ldb.MODES.values()), command=lambda v: self.recalc())
        self.mode.grid(row=6, column=1, columnspan=3, sticky="w", padx=(0, 10), pady=(2, 4))
        self.post_ledger = ctk.CTkCheckBox(f, text="Auto-post purchase (KG × Rate) to this Supplier's Live Finance "
                                                   "Ledger", fg_color=ORANGE, hover_color=ORANGE_HOVER)
        self.post_ledger.select()
        self.post_ledger.grid(row=7, column=0, columnspan=4, sticky="w", padx=10, pady=(2, 4))
        self.day_hint = ctk.CTkLabel(f, text="", text_color="gray", font=ctk.CTkFont(size=11))
        self.day_hint.grid(row=8, column=0, columnspan=4, sticky="w", padx=10, pady=(0, 8))
        for e in (self.animals, self.live_kg, self.rate):
            e.bind("<KeyRelease>", lambda ev: self.recalc(), add="+")
        self.date.entry.bind("<FocusOut>", lambda e: self.recalc(), add="+")

    def _build_costs(self):
        f = self._card("Processing costs")
        self._lab(f, "Transport (Rs.)", 1, 0)
        self.transport = add_input_rule(ctk.CTkEntry(f, width=110, justify="right"), "money")
        self.transport.grid(row=1, column=1, sticky="w")
        self._lab(f, "Waste (Rs.)", 1, 2)
        self.waste = add_input_rule(ctk.CTkEntry(f, width=110, justify="right"), "money")
        self.waste.grid(row=1, column=3, sticky="w")
        self._lab(f, "Other Processing (Rs.)", 2, 0)
        self.other = add_input_rule(ctk.CTkEntry(f, width=110, justify="right"), "money")
        self.other.grid(row=2, column=1, sticky="w")
        # ---- Processing Labor / Staff Wages (employees from the Employee Registry, read-only) ----
        lab = ctk.CTkFrame(f, fg_color=LIGHT, corner_radius=8, width=600)
        lab.grid(row=3, column=0, columnspan=4, sticky="w", padx=10, pady=(6, 4))
        lab.grid_columnconfigure(0, weight=1)
        lh = ctk.CTkFrame(lab, fg_color="transparent")
        lh.grid(row=0, column=0, sticky="ew", padx=8, pady=(6, 2))
        ctk.CTkLabel(lh, text="Processing Labor / Staff Wages", font=ctk.CTkFont(weight="bold")).pack(side="left")
        _btn(lh, "➕ Add Worker", lambda: self._add_worker(focus=True), width=110).pack(side="right")
        self.labor_box = ctk.CTkFrame(lab, fg_color="transparent")
        self.labor_box.grid(row=1, column=0, sticky="ew", padx=8)
        self.labor_total = ctk.CTkLabel(lab, text="Total Processing Labor Cost: Rs. 0.00",
                                        font=ctk.CTkFont(weight="bold"), text_color=ORANGE)
        self.labor_total.grid(row=2, column=0, sticky="w", padx=10, pady=(2, 2))
        ctk.CTkLabel(lab, text="Each worker's wage is added to the run cost (like transport and waste) and paid "
                               "through Staff & Payroll as Live Processing Wages.", text_color="gray",
                     font=ctk.CTkFont(size=11), wraplength=600, justify="left").grid(row=3, column=0, sticky="w",
                                                                                     padx=10, pady=(0, 6))
        self.labor_rows = []
        self._emp_by_label = {}
        self._lab(f, "Notes", 4, 0)
        self.notes = ctk.CTkEntry(f, placeholder_text="optional")
        self.notes.grid(row=4, column=1, columnspan=3, sticky="ew", padx=(0, 10), pady=(3, 10))
        for e in (self.transport, self.waste, self.other):
            e.bind("<KeyRelease>", lambda ev: self.recalc(), add="+")

    # ---- labor rows ----
    def _emp_labels(self):
        emps = ldb.labor_employees()
        self._emp_by_label = {f"{e['emp_code']} · {e['full_name']}": e["id"] for e in emps}
        return list(self._emp_by_label) or ["— no employees in Staff & Payroll —"]

    def _add_worker(self, emp_label=None, wage=None, focus=False):
        row = ctk.CTkFrame(self.labor_box, fg_color="transparent")
        row.pack(fill="x", pady=2)
        values = self._emp_labels()
        emp = ctk.CTkOptionMenu(row, values=values, width=230, fg_color=ORANGE, button_color=ORANGE_HOVER,
                                button_hover_color=ORANGE_HOVER, command=lambda v: self._labor_changed())
        emp.set(emp_label if emp_label else "— choose employee —")
        emp.pack(side="left")
        ctk.CTkLabel(row, text="Daily Wage / Salary\nfor This Run (Rs.)", font=ctk.CTkFont(size=11),
                     justify="right").pack(side="left", padx=(8, 4))
        w = add_input_rule(ctk.CTkEntry(row, width=100, justify="right"), "money")
        if wage not in (None, ""):
            w.insert(0, _num_text(wage, 2))
        w.pack(side="left")
        w.bind("<KeyRelease>", lambda e: self._labor_changed(), add="+")
        item = {"frame": row, "emp": emp, "wage": w}
        ctk.CTkButton(row, text="✕", width=30, fg_color="transparent", border_width=1,
                      text_color=("gray20", "gray80"), command=lambda: self._remove_worker(item)).pack(side="left",
                                                                                                        padx=8)
        self.labor_rows.append(item)
        if focus:
            w.focus_set()
        self._labor_changed()

    def _remove_worker(self, item):
        item["frame"].destroy()
        self.labor_rows.remove(item)
        self._labor_changed()

    def _clear_workers(self):
        for item in list(self.labor_rows):
            item["frame"].destroy()
        self.labor_rows = []
        self._labor_changed()

    def _labor_values(self):
        out = []
        for item in self.labor_rows:
            out.append({"employee_id": self._emp_by_label.get(item["emp"].get()), "wage": item["wage"].get()})
        return out

    def _labor_changed(self):
        tot = 0.0
        for item in self.labor_rows:
            try:
                tot += float(item["wage"].get().replace(",", "")) if item["wage"].get() else 0
            except ValueError:
                pass
        self.labor_total.configure(text=f"Total Processing Labor Cost: Rs. {money(tot)}"
                                        + (f"   ({len(self.labor_rows)} worker(s))" if self.labor_rows else ""))
        self.recalc()

    def _load_farms(self, keep_id=None):
        """Source Farm list = the selected supplier's own farms (+ Unspecified / General Farm)."""
        cur = keep_id if keep_id is not None else self._farm_map.get(self.farm.get())
        farms = ldb.farms_for_supplier_name(self.supplier.get(), include_inactive=True)
        self._farm_map = {ldb.UNSPECIFIED_FARM: None}
        for f in farms:
            if f["active"] or f["id"] == cur:
                self._farm_map[f"{f['farm_name']}" + (f" — {f['location']}" if f["location"] else "")
                               + ("" if f["active"] else " (inactive)")] = f["id"]
        self.farm.configure(values=list(self._farm_map))
        label = next((k for k, v in self._farm_map.items() if v == cur and cur), ldb.UNSPECIFIED_FARM)
        self.farm.set(label)
        return len(self._farm_map) - 1

    def _sup_changed(self):
        name = self.supplier.get().strip()
        reg = {s["name"].lower() for s in ldb.get_suppliers(include_inactive=True)}
        n = self._load_farms()
        if not name:
            self.sup_hint.configure(text="choose from the list or type a one-off name")
        elif name.lower() in reg:
            self.sup_hint.configure(text="✓ Live supplier registry" + (f" · {n} farm(s)" if n else ""))
        else:
            self.sup_hint.configure(text="one-off supplier (not in the registry)")
        self.recalc()

    def _header_values(self):
        return {"run_date": self.date.get(), "supplier_name": self.supplier.get(), "reference": self.reference.get(),
                "animals": self.animals.get(), "live_kg": self.live_kg.get(), "rate": self.rate.get(),
                "transport": self.transport.get(), "waste": self.waste.get(), "other": self.other.get(),
                "mode": "LEDGER" if self.mode.get() == ldb.MODES["LEDGER"] else "EXACT", "notes": self.notes.get(),
                "post_ledger": bool(self.post_ledger.get()), "labor": self._labor_values(),
                "farm_id": self._farm_map.get(self.farm.get())}

    def _load_header(self, run):
        self.date.set(run["run_date"])
        self.supplier.set(run["supplier_name"])
        self._load_farms(keep_id=run.get("farm_id"))
        if run.get("farm_id") and self._farm_map.get(self.farm.get()) != run["farm_id"]:
            label = run.get("farm_name_snapshot") or "saved farm"    # the farm was removed — keep the saved one
            self._farm_map[label] = run["farm_id"]
            self.farm.configure(values=list(self._farm_map))
            self.farm.set(label)
        _set(self.reference, run["reference"])
        _set(self.animals, run["animals"])
        _set(self.live_kg, _num_text(run["live_kg"]))
        _set(self.rate, _num_text(run["rate"]))
        _set(self.transport, _num_text(run["transport"]) if run["transport"] else "")
        _set(self.waste, _num_text(run["waste"]) if run["waste"] else "")
        _set(self.other, _num_text(run["other"]) if run["other"] else "")
        _set(self.notes, run["notes"])
        self.mode.set(ldb.MODES[run["rounding_mode"]])
        (self.post_ledger.select if ldb.run_posted(run["id"]) else self.post_ledger.deselect)()
        self._clear_workers()
        self._emp_labels()
        by_id = {v: k for k, v in self._emp_by_label.items()}
        for w in run.get("labor_rows") or []:
            label = by_id.get(w["employee_id"]) or f"{w['emp_code']} · {w['employee_name']}"
            self._emp_by_label.setdefault(label, w["employee_id"])
            self._add_worker(label, w["wage"])

    def _clear_header(self):
        self.date.set(ldb.open_date())                   # the Live Working Date (older dates can still be typed)
        self.post_ledger.select()
        self._clear_workers()
        self.supplier.set("")
        self._load_farms(keep_id=None)
        self.farm.set(ldb.UNSPECIFIED_FARM)
        for e in (self.reference, self.animals, self.live_kg, self.rate, self.transport, self.waste, self.other,
                  self.notes):
            _set(e, "")

    # ---- lifecycle ----
    def refresh(self):
        sups = [s["name"] for s in ldb.get_suppliers(animal=self.animal)]
        self.supplier.configure(values=sups or [""])
        self.refresh_values()
        if self.pending_run:
            rid, self.pending_run = self.pending_run, None
            self.load_run(rid)
        elif self.pending_new or self.run_no is None:
            self.pending_new = False
            self.new_run()
        self._sup_changed()

    def refresh_values(self):
        pass

    def _build_after_costs(self):
        pass

    def _after_calc(self, run):
        pass

    def recalc(self, *_):
        if self._calc_job:
            self.after_cancel(self._calc_job)
        self._calc_job = self.after(120, self._recalc_now)

    def _recalc_now(self):
        self._calc_job = None
        h = self._header_values()
        st = ldb.day_status(h["run_date"]) if h["run_date"] else ""
        wd = ldb.open_date()
        self.day_hint.configure(
            text=(f"🔒 Live Day {h['run_date']} is closed — runs on this date are locked." if st and st != "Open" else
                  f"Live Working Date {wd}" if h["run_date"] == wd else
                  f"Historical date (Live Working Date is {wd})"),
            text_color=LOSS if st and st != "Open" else "gray")
        try:
            live = float(h["live_kg"].replace(",", "")) if h["live_kg"] else 0
            rate = float(h["rate"].replace(",", "")) if h["rate"] else 0
            self.purchase.configure(text=f"Rs. {live * rate:,.2f}")
        except ValueError:
            self.purchase.configure(text="—")
        try:
            run = self._preview(h)
        except (ValidationError, ZeroDivisionError) as e:
            self.banner.configure(text=f"Complete the inputs: {e}", fg_color="#757575")
            self.result.load([], iid_key=lambda i: i)
            self.kpi.configure(text="")
            self.pwd.configure(text="")
            self._after_calc(None)
            return
        res = lrep.run_breakdown(run)
        rows = res["rows"]
        self.result.load([(r["section"], r["step"], r["exact"], r["used"], r["note"]) for r in rows],
                         iid_key=lambda i: i, tag_fn=lambda i: rows[i].get("_tag"))
        warns = run["calc"]["warnings"]
        if warns:
            self.banner.configure(text="⚠ " + "\n⚠ ".join(warns), fg_color=LOSS)
        else:
            self.banner.configure(text="✓ Counts and allocations check out" if self.animal == "CHICKEN" else
                                  "✓ Cost allocation checks out", fg_color="#2E7D32")
        c = run["calc"]
        txt = f"Total run cost Rs. {money(c['total_cost'])}   ·   Net output {c['net_output']:,.1f} kg"
        if c["profit"] is not None:
            txt += f"\nRevenue Rs. {money(c['revenue'])}   ·   PROFIT Rs. {money(c['profit'])}"
        if self.animal == "CHICKEN" and c.get("sl_difference") is not None:
            g = (lambda v: f"{v:,.1f}".rstrip("0").rstrip(".")) if c["mode"] == "LEDGER" else (lambda v: f"{v:,.3f}")
            txt += (f"\nS/L: expected {g(c['sl_expected'])} − net {g(c['sl_net'])} = S/L Difference "
                    f"{g(c['sl_difference'])} kg   ·   cost/kg ON {c['on_cpk_display'] or '—'} · "
                    f"S/L {c['sl_cpk_display'] or '—'}")
        self.kpi.configure(text=txt, text_color=LOSS if (c["profit"] or 0) < 0 else ("gray10", "gray90"))
        m = live_yield.from_calc(run)                    # live received vs net output (ice already deducted)
        split = (f"   = ON net {m['on']:,.3f} + S/L net {m['sl']:,.3f} kg\n" if self.animal == "CHICKEN" else "")
        self.pwd.configure(
            text=f"⚖ Live received {m['live']:,.3f} kg  →  Processed output {m['out']:,.3f} kg\n{split}"
                 f"Processing Weight Difference {m['diff']:,.3f} kg  ·  Recovery {m['rec']:.2f}%\n"
                 f"Avg Difference / Animal {m['per_animal']:,.3f} kg"
                 + ("\n⚠ Output is MORE than the live weight received — check this run." if m["over"] else ""),
            text_color=LOSS if m["over"] else ("gray10", "gray90"))
        self._after_calc(run)

    def save(self):
        h = self._header_values()
        try:
            run = self._preview(h)
        except ValidationError as e:
            show_invalid(self.win, "Live Run", e, self.fields)
            return
        warns = run["calc"]["warnings"]
        if warns and not messagebox.askyesno("Check the run", "\n\n".join(warns) + "\n\nSave this run anyway?",
                                             parent=self.win):
            return
        try:
            res = self._save(h)
        except ValidationError as e:
            show_invalid(self.win, "Live Run", e, self.fields)
            return
        self.run_id = res["id"]
        self.run_no = res["run_no"]
        self.no_lbl.configure(text=f"{res['run_no']}  (saved)")
        self.win.data_changed()
        c = res["calc"]
        post = ""
        if h.get("post_ledger"):
            post = (f"\n\nPosted to {h['supplier_name']}'s Live Supplier Ledger: (+) Rs. {money(c['purchase_cost'])}"
                    if res["posted"] else "\n\nNot posted to a supplier ledger — one-off supplier (add it in Live "
                                          "Suppliers to keep a ledger).")
        messagebox.showinfo("Live Run", f"{res['run_no']} saved ✓\n\nTotal run cost Rs. {money(c['total_cost'])}"
                            + (f"\nProfit Rs. {money(c['profit'])}" if c["profit"] is not None else "") + post,
                            parent=self.win)

    def delete(self):
        if not self.run_id:
            messagebox.showinfo("Delete Run", "This run hasn't been saved.", parent=self.win)
            return
        if not messagebox.askyesno("Delete Run", f"Delete {self.run_no}? This can't be undone.", parent=self.win):
            return
        try:
            ldb.delete_run(self.run_id)
        except ValidationError as e:
            show_invalid(self.win, "Delete Run", e)
            return
        self.new_run()
        self.win.data_changed()

    def new_run(self):
        self.run_id = None
        self.run_no = ldb.next_run_no()
        self.no_lbl.configure(text=f"{self.run_no}  (new)")
        self._clear_header()
        self._new_body()
        self.recalc()

    def load_run(self, run_id):
        run = ldb.get_run(run_id)
        if not run:
            return
        self.run_id = run["id"]
        self.run_no = run["run_no"]
        self.no_lbl.configure(text=f"{run['run_no']}  (editing)")
        self._load_header(run)
        self._load_body(run)
        self.recalc()


# =========================================================================== #
# Chicken
# =========================================================================== #
class ChickenPanel(RunPanel):
    animal = "CHICKEN"

    def __init__(self, master, win):
        super().__init__(master, win)
        self.title_lbl.configure(text="Chicken Processing")

    def _build_body(self):
        f = self._card("Ice weightage, yield & rounding (saved with this run)")
        self._lab(f, "ON Ice %", 1, 0)
        self.on_ice = add_input_rule(ctk.CTkEntry(f, width=70, justify="right"), "money")
        self.on_ice.grid(row=1, column=1, sticky="w")
        self._lab(f, "S/L Ice %", 1, 2)
        self.sl_ice = add_input_rule(ctk.CTkEntry(f, width=70, justify="right"), "money")
        self.sl_ice.grid(row=1, column=3, sticky="w")
        self._lab(f, "ON Expected Yield %", 2, 0)
        self.on_yield = add_input_rule(ctk.CTkEntry(f, width=70, justify="right"), "money")
        self.on_yield.grid(row=2, column=1, sticky="w")
        self._lab(f, "S/L Expected Yield %", 2, 2)
        self.sl_yield = add_input_rule(ctk.CTkEntry(f, width=70, justify="right"), "money")
        self.sl_yield.grid(row=2, column=3, sticky="w", padx=(0, 10))
        self.include_bp = ctk.CTkCheckBox(f, text="Include Li/Gi & By-Product Weight in the ON and S/L Gross Totals "
                                                  "before Ice Weightage", fg_color=ORANGE, hover_color=ORANGE_HOVER,
                                          command=self.recalc)
        self.include_bp.grid(row=3, column=0, columnspan=8, sticky="w", padx=10, pady=(4, 10))
        for e in (self.on_ice, self.sl_ice, self.on_yield, self.sl_yield):
            e.bind("<KeyRelease>", lambda ev: self.recalc(), add="+")
        on = self._card("ON (Skin On) output rows")
        self.on_rows = RowEditor(on, [("destination", "Destination / Buyer", 170, "text"),
                                      ("weight_kg", "ON kg", 75, "kg"), ("animals", "Count", 60, "int"),
                                      ("liver_kg", "Liver kg", 70, "kg"), ("gizzard_kg", "Gizzard kg", 75, "kg"),
                                      ("ligi_kg", "Li/Gi kg", 70, "kg")], self.recalc, "➕ Add ON row",
                                 values=ldb.destinations)
        self.on_rows.grid(row=1, column=0, columnspan=8, sticky="ew", padx=10, pady=(0, 10))
        ctk.CTkLabel(on, text="Enter Liver and Gizzard separately, or one combined Li/Gi weight. Pick a registered "
                              "Destination / Buyer (🏪 menu) or type a name.", text_color="gray",
                     font=ctk.CTkFont(size=11)).grid(row=2, column=0, columnspan=8, sticky="w", padx=10,
                                                     pady=(0, 8))
        sl = self._card("S/L (Skinless) output rows")
        self.sl_rows = RowEditor(sl, [("destination", "Destination / Buyer", 170, "text"),
                                      ("weight_kg", "S/L kg", 75, "kg"), ("animals", "Count", 60, "int"),
                                      ("liver_kg", "Liver kg", 70, "kg"), ("gizzard_kg", "Gizzard kg", 75, "kg"),
                                      ("ligi_kg", "Li/Gi kg", 70, "kg")],
                                 self.recalc, "➕ Add S/L row", values=ldb.destinations)
        self.sl_rows.grid(row=1, column=0, columnspan=8, sticky="ew", padx=10, pady=(0, 10))
        ctk.CTkLabel(sl, text="Enter Liver and Gizzard separately, or one combined Li/Gi weight.", text_color="gray",
                     font=ctk.CTkFont(size=11)).grid(row=2, column=0, columnspan=8, sticky="w", padx=10,
                                                     pady=(0, 8))

    def _build_after_costs(self):
        """Cost price per kg (from the calculation) shown first — then decide the selling prices."""
        pr = self._card("Cost price → Selling price")
        ctk.CTkLabel(pr, text="The cost price per kg is worked out from the weights, live rate and costs above. Use it "
                              "to decide the selling price.", text_color="gray", wraplength=620, justify="left",
                     font=ctk.CTkFont(size=11)).grid(row=1, column=0, columnspan=4, sticky="w", padx=10)
        self.cp = {}
        for i, (k, name) in enumerate((("on", "ON (Skin On)"), ("sl", "S/L (Skinless)"))):
            box = ctk.CTkFrame(pr, fg_color=LIGHT, corner_radius=10)
            box.grid(row=2, column=i * 2, columnspan=2, sticky="nsew", padx=(10 if i == 0 else 5, 5 if i == 0 else 10),
                     pady=(6, 10))
            ctk.CTkLabel(box, text=name, font=ctk.CTkFont(size=14, weight="bold")).pack(anchor="w", padx=12,
                                                                                       pady=(8, 0))
            ctk.CTkLabel(box, text="Cost Price per kg", text_color="gray").pack(anchor="w", padx=12)
            big = ctk.CTkLabel(box, text="—", font=ctk.CTkFont(size=24, weight="bold"), text_color=ORANGE)
            big.pack(anchor="w", padx=12)
            det = ctk.CTkLabel(box, text="", justify="left", anchor="w", font=ctk.CTkFont(size=12))
            det.pack(anchor="w", padx=12)
            row = ctk.CTkFrame(box, fg_color="transparent")
            row.pack(anchor="w", padx=12, pady=(6, 0))
            ctk.CTkLabel(row, text="Selling Price (Rs./kg)", font=ctk.CTkFont(weight="bold")).pack(side="left")
            ent = add_input_rule(ctk.CTkEntry(row, width=110, justify="right"), "money")
            ent.pack(side="left", padx=6)
            ent.bind("<KeyRelease>", lambda ev: self.recalc(), add="+")
            res = ctk.CTkLabel(box, text="", justify="left", anchor="w", font=ctk.CTkFont(size=13, weight="bold"))
            res.pack(anchor="w", padx=12, pady=(4, 10))
            self.cp[k] = (big, det, res)
            setattr(self, f"{k}_price", ent)
        pr.grid_columnconfigure((0, 1, 2, 3), weight=1)

    def refresh_values(self):
        self.on_rows.refresh_values()
        self.sl_rows.refresh_values()

    def _after_calc(self, run):
        for k in ("on", "sl"):
            big, det, res = self.cp[k]
            c = run["calc"] if run else None
            if not c or c.get(f"{k}_cpk_exact") is None:
                big.configure(text="—")
                det.configure(text="Enter the live weight, rate, animals and this style's rows to see the cost price.")
                res.configure(text="")
                continue
            ledger = c["mode"] == "LEDGER"
            exact = c[f"{k}_cpk_exact"]
            shown = f"Rs. {c[f'{k}_cpk_display']:,}" if ledger else f"Rs. {exact:,.2f}"
            big.configure(text=f"{shown} / kg")
            count = c[f"{k}_count"]
            per_bird = c[f"{k}_cost_per_bird"]
            det.configure(text=f"Exact Rs. {exact:,.4f}/kg (break-even selling price)\n"
                               f"Allocated cost Rs. {money(c[f'{k}_cost'])} ÷ pricing weight "
                               f"{c[f'{k}_price_w']:,.{0 if ledger else 3}f} kg\n"
                               f"Cost per bird Rs. {money(per_bird) if per_bird is not None else '—'}"
                               f" ({count:,} birds)")
            if c.get(f"{k}_profit") is not None:
                loss = c[f"{k}_profit"] < 0
                res.configure(text=f"{'LOSS' if loss else 'Profit'} Rs. {c[f'{k}_ppk']:,.2f}/kg  ·  "
                                   f"Rs. {money(c[f'{k}_profit'])} total\nRevenue Rs. {money(c[f'{k}_revenue'])}",
                              text_color=LOSS if loss else "#2E7D32")
            else:
                res.configure(text="Type a selling price to see the profit.", text_color="gray")

    def _values(self):
        h = self._header_values()
        h.update(on_ice=self.on_ice.get(), sl_ice=self.sl_ice.get(), on_yield=self.on_yield.get(),
                 sl_yield=self.sl_yield.get(), include_bp=bool(self.include_bp.get()), on_price=self.on_price.get(),
                 sl_price=self.sl_price.get())
        return h

    def _preview(self, h):
        return ldb.preview_run("CHICKEN", self._values(), self.on_rows.get(), self.sl_rows.get(), self.run_no or "",
                               self.run_id)

    def _save(self, h):
        return ldb.save_run(self.run_id, "CHICKEN", self._values(), self.on_rows.get(), self.sl_rows.get())

    def _new_body(self):
        s = ldb.get_settings()
        _set(self.on_ice, _pct_text(s["on_ice"]))
        _set(self.sl_ice, _pct_text(s["sl_ice"]))
        _set(self.on_yield, _pct_text(s["on_yield"]))
        _set(self.sl_yield, _pct_text(s["sl_yield"]))
        (self.include_bp.select if s["include_bp"] else self.include_bp.deselect)()
        self.mode.set(ldb.MODES[s["chicken_mode"]])
        for e in (self.on_price, self.sl_price):
            _set(e, "")
        self.on_rows.clear()
        self.sl_rows.clear()
        self.on_rows.add_row()
        self.sl_rows.add_row()

    def _load_body(self, run):
        _set(self.on_ice, _pct_text(run["on_ice"]))
        _set(self.sl_ice, _pct_text(run["sl_ice"]))
        _set(self.on_yield, _pct_text(run["on_yield"]))
        _set(self.sl_yield, _pct_text(run["sl_yield"]))
        (self.include_bp.select if run["include_bp"] else self.include_bp.deselect)()
        _set(self.on_price, _num_text(run["on_price"]))
        _set(self.sl_price, _num_text(run["sl_price"]))
        self.on_rows.clear()
        self.sl_rows.clear()
        for x in run["on_rows"]:
            self.on_rows.add_row({"destination": x["destination"], "weight_kg": _num_text(x["weight_kg"]),
                                  "animals": x["animals"] or "", "liver_kg": _num_text(x["liver_kg"] or None),
                                  "gizzard_kg": _num_text(x["gizzard_kg"] or None),
                                  "ligi_kg": _num_text(x["ligi_kg"] or None)})
        for x in run["sl_rows"]:
            self.sl_rows.add_row({"destination": x["destination"], "weight_kg": _num_text(x["weight_kg"]),
                                  "animals": x["animals"] or "", "liver_kg": _num_text(x["liver_kg"] or None),
                                  "gizzard_kg": _num_text(x["gizzard_kg"] or None),
                                  "ligi_kg": _num_text(x["ligi_kg"] or None)})
        if not run["on_rows"]:
            self.on_rows.add_row()
        if not run["sl_rows"]:
            self.sl_rows.add_row()


# =========================================================================== #
# Pork
# =========================================================================== #
class PorkPanel(RunPanel):
    animal = "PORK"

    def __init__(self, master, win):
        super().__init__(master, win)
        self.title_lbl.configure(text="Pork Processing")

    def _build_body(self):
        f = self._card("Cost allocation (saved with this run)")
        self._lab(f, "Cost Allocation Method *", 1, 0)
        self.method = ctk.CTkOptionMenu(f, values=["— choose —"] + list(ldb.PORK_METHODS.values()), width=250,
                                        fg_color=ORANGE, button_color=ORANGE_HOVER, button_hover_color=ORANGE_HOVER,
                                        command=lambda v: self.recalc())
        self.method.grid(row=1, column=1, sticky="w", pady=(0, 4))
        ctk.CTkLabel(f, text="No Chicken ice / yield figures are used for Pork. Ice % and Expected Yield % come from "
                             "your Pork categories (Live Settings) and can be changed per row; blank = not set.",
                     text_color="gray", wraplength=640, justify="left", font=ctk.CTkFont(size=11)).grid(
            row=2, column=0, columnspan=8, sticky="w", padx=10, pady=(0, 8))
        rows = self._card("Pork output rows")
        self.rows = RowEditor(rows, [("category", "Category", 150, "cat"),
                                     ("destination", "Destination / Buyer", 150, "text"),
                                     ("weight_kg", "Gross kg", 75, "kg"), ("ice_pct", "Ice %", 55, "pct"),
                                     ("yield_pct", "Yield %", 60, "pct"), ("price", "Sell Rs./kg", 85, "money")],
                              self.recalc, "➕ Add output row", values=ldb.destinations, on_cat=self._cat_defaults)
        self.rows.grid(row=1, column=0, columnspan=8, sticky="ew", padx=10, pady=(0, 10))
        self.no_cat = ctk.CTkLabel(rows, text="", text_color=LOSS, font=ctk.CTkFont(size=11))
        self.no_cat.grid(row=2, column=0, columnspan=8, sticky="w", padx=10, pady=(0, 6))

    def _cat_defaults(self, widgets, keep):
        """Choosing a category fills its Ice % / Yield % from Live Settings (only into empty boxes)."""
        cat = next((c for c in ldb.get_pork_categories() if c["name"].lower() == widgets["category"].get().strip()
                    .lower()), None)
        if not cat:
            return
        for key, val in (("ice_pct", cat["ice_pct"]), ("yield_pct", cat["yield_pct"])):
            if val is not None and (not widgets[key].get() or not keep):
                _set(widgets[key], _pct_text(val))

    def refresh_values(self):
        self.rows.refresh_values()
        if not ldb.get_pork_categories():
            self.no_cat.configure(text="No Pork output categories yet — add them in Live Settings (e.g. Pork Leg, "
                                       "Loin, Head, Belly, Curry Cut, Fat), or type a category name here.")
        else:
            self.no_cat.configure(text="")

    def _method_key(self):
        return next((k for k, v in ldb.PORK_METHODS.items() if v == self.method.get()), "")

    def _values(self):
        h = self._header_values()
        h["method"] = self._method_key()
        return h

    def _preview(self, h):
        return ldb.preview_run("PORK", self._values(), self.rows.get(), None, self.run_no or "", self.run_id)

    def _save(self, h):
        return ldb.save_run(self.run_id, "PORK", self._values(), self.rows.get())

    def _new_body(self):
        s = ldb.get_settings()
        self.mode.set(ldb.MODES[s["pork_mode"]])
        self.method.set(ldb.PORK_METHODS.get(s["pork_method"], "— choose —"))
        self.rows.clear()
        self.rows.add_row()

    def _load_body(self, run):
        self.method.set(ldb.PORK_METHODS.get(run["cost_method"], "— choose —"))
        self.rows.clear()
        for x in run["pork_rows"]:
            self.rows.add_row({"category": x["category"], "destination": x["destination"],
                               "weight_kg": _num_text(x["weight_kg"]), "ice_pct": _pct_text(x["ice_pct"]),
                               "yield_pct": _pct_text(x["yield_pct"]), "price": _num_text(x["price"])})
        if not run["pork_rows"]:
            self.rows.add_row()


# =========================================================================== #
# Live Suppliers
# =========================================================================== #
class SuppliersPanel(_Panel):
    def __init__(self, master, win):
        super().__init__(master, win)
        self.sup_id = None
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(1, weight=1)
        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, columnspan=2, sticky="ew")
        ctk.CTkLabel(head, text="Live Suppliers", font=title_font()).pack(side="left")
        self.mode = _seg(head, ["Supplier Register", "Supplier Processing Performance"], command=lambda v: self._mode())
        self.mode.pack(side="left", padx=20)
        self.perf = SupplierPerformanceView(self, win)
        f = ctk.CTkFrame(self, width=340)
        f.grid(row=1, column=0, sticky="nsw", padx=(0, 12), pady=(8, 0))
        self.reg_form = f
        self.form_title = ctk.CTkLabel(f, text="New Live supplier", font=section_font())
        self.form_title.grid(row=0, column=0, columnspan=2, sticky="w", padx=12, pady=(10, 6))
        rows = (("Supplier ID", None), ("Supplier Name *", "name"), ("Animal Specialty", "spec"),
                ("Contact / Location", "contact"), ("Notes", "notes"))
        for i, (lab, _) in enumerate(rows, start=1):
            ctk.CTkLabel(f, text=lab).grid(row=i, column=0, sticky="nw", padx=(12, 6), pady=5)
        self.code = ctk.CTkLabel(f, text="", font=ctk.CTkFont(weight="bold"), text_color=ORANGE)
        self.code.grid(row=1, column=1, sticky="w")
        self.name = ctk.CTkEntry(f, width=200)
        self.name.grid(row=2, column=1, sticky="w", padx=(0, 12))
        self.spec = _seg(f, list(ldb.SPECIALTIES))
        self.spec.set("Both")
        self.spec.grid(row=3, column=1, sticky="w", padx=(0, 12))
        self.contact = ctk.CTkEntry(f, width=200, placeholder_text="phone / area")
        self.contact.grid(row=4, column=1, sticky="w", padx=(0, 12))
        self.notes = ctk.CTkTextbox(f, width=200, height=70)
        self.notes.grid(row=5, column=1, sticky="w", padx=(0, 12), pady=5)
        self.active = ctk.CTkCheckBox(f, text="Active (shown in the run supplier list)", fg_color=ORANGE,
                                      hover_color=ORANGE_HOVER)
        self.active.grid(row=6, column=0, columnspan=2, sticky="w", padx=12, pady=6)
        bb = ctk.CTkFrame(f, fg_color="transparent")
        bb.grid(row=7, column=0, columnspan=2, sticky="w", padx=12, pady=(6, 12))
        _btn(bb, "💾 Save", self.save, width=100).pack(side="left")
        _btn(bb, "New", self.clear, width=70, ghost=True).pack(side="left", padx=6)
        self.del_btn = _btn(bb, "Delete", self.delete, width=80, danger=True)
        self.del_btn.pack(side="left")
        ctk.CTkLabel(f, text="One-off suppliers can also be typed straight into a run without adding them here.",
                     text_color="gray", wraplength=300, justify="left").grid(row=8, column=0, columnspan=2,
                                                                             sticky="w", padx=12, pady=(0, 12))
        self.table = Table(self, [("code", "Supplier ID", 90, "center"), ("name", "Supplier Name", 200, "w"),
                                  ("spec", "Specialty", 90, "center"), ("contact", "Contact / Location", 170, "w"),
                                  ("farms", "Farms", 60, "e"), ("runs", "Runs", 60, "e"),
                                  ("active", "Active", 70, "center"),
                                  ("notes", "Notes", 220, "w")])
        self.table.grid(row=1, column=1, sticky="nsew", pady=(8, 0))
        self.table.tree.bind("<<TreeviewSelect>>", lambda e: self._picked())
        self.farms = SupplierFarmsPanel(self, win)
        self.farms.grid(row=2, column=1, sticky="nsew", pady=(10, 0))
        self.clear()

    def _mode(self):
        if self.mode.get() == "Supplier Register":
            self.perf.grid_remove()
            self.reg_form.grid()
            self.table.grid()
            self.farms.grid()
        else:
            self.reg_form.grid_remove()
            self.table.grid_remove()
            self.farms.grid_remove()
            self.perf.grid(row=1, column=0, columnspan=2, rowspan=2, sticky="nsew", pady=(8, 0))
        self.refresh()

    def refresh(self):
        if self.mode.get() != "Supplier Register":
            self.perf.refresh()
            return
        sups = ldb.get_suppliers(include_inactive=True)
        self._sups = {str(s["id"]): s for s in sups}
        nf = {}
        for f in ldb.get_farms(include_inactive=True):
            nf[f["supplier_id"]] = nf.get(f["supplier_id"], 0) + 1
        self.table.load([(s["code"], s["name"], s["specialty"], s["contact"], nf.get(s["id"], 0), s["runs"],
                          "Yes" if s["active"] else "Hidden", s["notes"]) for s in sups],
                        iid_key=lambda i: sups[i]["id"])
        if not self.sup_id:
            self.code.configure(text=ldb.next_supplier_code())
        if self.sup_id and str(self.sup_id) in self._sups:
            self.table.tree.selection_set(str(self.sup_id))
        self.farms.show(self._sups.get(str(self.sup_id)) if self.sup_id else None)

    def clear(self):
        self.sup_id = None
        self.form_title.configure(text="New Live supplier")
        self.code.configure(text=ldb.next_supplier_code())
        _set(self.name, "")
        _set(self.contact, "")
        self.notes.delete("1.0", "end")
        self.spec.set("Both")
        self.active.select()
        self.del_btn.configure(state="disabled")
        if self.table.tree.selection():
            self.table.tree.selection_remove(self.table.tree.selection())
        if hasattr(self, "farms"):
            self.farms.show(None)

    def _picked(self):
        s = self._sups.get(self.table.selected() or "")
        if not s:
            return
        self.farms.show(s)
        self.sup_id = s["id"]
        self.form_title.configure(text=f"Edit {s['code']}")
        self.code.configure(text=s["code"])
        _set(self.name, s["name"])
        _set(self.contact, s["contact"])
        self.notes.delete("1.0", "end")
        self.notes.insert("1.0", s["notes"])
        self.spec.set(s["specialty"])
        (self.active.select if s["active"] else self.active.deselect)()
        self.del_btn.configure(state="normal")

    def save(self):
        try:
            sid = ldb.save_supplier(self.sup_id, self.name.get(), self.spec.get(), self.contact.get(),
                                    self.notes.get("1.0", "end").strip(), bool(self.active.get()))
        except ValidationError as e:
            show_invalid(self.win, "Live Supplier", e, {"name": self.name})
            return
        new = not self.sup_id
        self.clear()
        self.win.data_changed()
        if new and sid:                     # a new supplier stays selected so its farms can be added straight away
            self.table.tree.selection_set(str(sid))
            self._picked()

    def delete(self):
        s = self._sups.get(str(self.sup_id))
        if not s or not messagebox.askyesno("Delete supplier", f"Delete {s['name']}?", parent=self.win):
            return
        try:
            ldb.delete_supplier(s["id"])
        except ValidationError as e:
            show_invalid(self.win, "Delete supplier", e)
            return
        self.clear()
        self.win.data_changed()


class SupplierFarmsPanel(ctk.CTkFrame):
    """Live Suppliers → Supplier Farms / Locations of the selected supplier (add, edit, deactivate)."""

    def __init__(self, master, win):
        super().__init__(master)
        self.win = win
        self.sup = None
        self.farm_id = None
        self.grid_columnconfigure(1, weight=1)
        self.title = ctk.CTkLabel(self, text="", font=section_font())
        self.title.grid(row=0, column=0, columnspan=2, sticky="w", padx=12, pady=(8, 4))
        f = ctk.CTkFrame(self, fg_color="transparent")
        f.grid(row=1, column=0, sticky="nw", padx=(12, 8), pady=(0, 10))
        self.form = f
        for i, t in enumerate(("Farm ID", "Farm Name / Branch *", "Location / Village", "Notes")):
            ctk.CTkLabel(f, text=t).grid(row=i, column=0, sticky="e", padx=(0, 6), pady=3)
        self.code = ctk.CTkLabel(f, text="", font=ctk.CTkFont(weight="bold"), text_color=ORANGE)
        self.code.grid(row=0, column=1, sticky="w")
        self.fname = ctk.CTkEntry(f, width=200, placeholder_text="e.g. Farm 1")
        self.fname.grid(row=1, column=1, sticky="w")
        self.loc = ctk.CTkEntry(f, width=200, placeholder_text="e.g. Kurunegala")
        self.loc.grid(row=2, column=1, sticky="w")
        self.fnotes = ctk.CTkEntry(f, width=200)
        self.fnotes.grid(row=3, column=1, sticky="w")
        self.factive = ctk.CTkCheckBox(f, text="Active (shown on runs)", fg_color=ORANGE, hover_color=ORANGE_HOVER)
        self.factive.grid(row=4, column=1, sticky="w", pady=4)
        bb = ctk.CTkFrame(f, fg_color="transparent")
        bb.grid(row=5, column=0, columnspan=2, sticky="w", pady=(4, 0))
        self.save_btn = _btn(bb, "💾 Save Farm", self.save, width=110)
        self.save_btn.pack(side="left")
        _btn(bb, "New Farm", self.clear, width=80, ghost=True).pack(side="left", padx=6)
        self.del_btn = _btn(bb, "Delete", self.delete, width=70, danger=True)
        self.del_btn.pack(side="left")
        self.table = Table(self, [("code", "Farm ID", 70, "center"), ("name", "Farm Name / Branch", 170, "w"),
                                  ("loc", "Location / Village", 150, "w"), ("runs", "Runs", 55, "e"),
                                  ("active", "Active", 70, "center"), ("notes", "Notes", 180, "w")])
        self.table.tree.configure(height=6)
        self.table.grid(row=1, column=1, sticky="nsew", padx=(0, 12), pady=(0, 10))
        self.table.tree.bind("<<TreeviewSelect>>", lambda e: self._picked())
        self.hint = ctk.CTkLabel(self, text="", text_color="gray")
        self.hint.grid(row=2, column=0, columnspan=2, sticky="w", padx=12, pady=(0, 8))
        self.show(None)

    def show(self, sup):
        self.sup = sup
        on = sup is not None
        self.title.configure(text=f"🏡 Supplier Farms / Locations — {sup['name']} ({sup['code']})" if on else
                             "🏡 Supplier Farms / Locations")
        for w in (self.fname, self.loc, self.fnotes, self.factive, self.save_btn):
            w.configure(state="normal" if on else "disabled")
        self.hint.configure(text="Each run picks its Source Farm from these. Supplier Finance stays one ledger for the "
                                 "whole supplier." if on else "Select (or save) a supplier above to add its farms.")
        self.clear()

    def refresh(self):
        farms = ldb.get_farms(self.sup["id"], include_inactive=True) if self.sup else []
        self._rows = {str(f["id"]): f for f in farms}
        self.table.load([(f["code"], f["farm_name"], f["location"], f["runs"], "Yes" if f["active"] else "No",
                          f["notes"]) for f in farms] or
                        [("", "No farms yet" if self.sup else "", "", "", "", "")],
                        iid_key=lambda i: farms[i]["id"] if farms else "none")

    def clear(self):
        self.farm_id = None
        self.code.configure(text=ldb.next_farm_code() if self.sup else "")
        for e in (self.fname, self.loc, self.fnotes):
            if str(e.cget("state")) == "normal":
                _set(e, "")
        self.factive.select()
        self.save_btn.configure(text="💾 Save Farm")
        self.del_btn.configure(state="disabled")
        self.refresh()

    def _picked(self):
        f = self._rows.get(self.table.selected() or "")
        if not f:
            return
        self.farm_id = f["id"]
        self.code.configure(text=f["code"])
        _set(self.fname, f["farm_name"])
        _set(self.loc, f["location"])
        _set(self.fnotes, f["notes"])
        (self.factive.select if f["active"] else self.factive.deselect)()
        self.save_btn.configure(text="💾 Save Changes")
        self.del_btn.configure(state="normal")

    def save(self):
        if not self.sup:
            return
        old = self._rows.get(str(self.farm_id)) if self.farm_id else None
        try:
            ldb.save_farm(self.farm_id, self.sup["id"], self.fname.get(), self.loc.get(), self.fnotes.get(),
                          bool(self.factive.get()))
        except ValidationError as e:
            show_invalid(self.win, "Supplier Farm", e, {"farm_name": self.fname})
            return
        if old and old["runs"] and old["farm_name"] != " ".join(self.fname.get().split()):
            messagebox.showinfo("Supplier Farm", f"Renamed. The {old['runs']} saved run(s) keep the farm name they "
                                                 f"were saved with ('{old['farm_name']}').", parent=self.win)
        self.clear()
        self.win.data_changed()

    def delete(self):
        f = self._rows.get(str(self.farm_id))
        if not f or not messagebox.askyesno("Delete farm", f"Delete farm '{f['farm_name']}'?", parent=self.win):
            return
        try:
            ldb.delete_farm(f["id"])
        except ValidationError as e:
            show_invalid(self.win, "Delete farm", e)
            return
        self.clear()
        self.win.data_changed()


def _farm_choices(supplier):
    """{label: farm key} for a supplier's farm filter: All farms + its registered farms + farms on its runs +
    Unspecified / General Farm."""
    out = {"All farms": None}
    if not supplier or supplier == "All":
        return out
    for f in ldb.farms_for_supplier_name(supplier, include_inactive=True):
        out[f["farm_name"] + ("" if f["active"] else " (inactive)")] = f"id:{f['id']}"
    for m in live_yield.runs(supplier=supplier):
        if m["farm_key"] not in out.values():
            out[m["farm"]] = m["farm_key"]
    out[ldb.UNSPECIFIED_FARM] = "none"
    return out


class RunDetailsDialog(ctk.CTkToplevel):
    """A run's complete Processing Calculation Details (the same breakdown as Run History), in its own window."""

    def __init__(self, win, run_id):
        super().__init__(win)
        self.win = win
        self.run = ldb.get_run(run_id)
        self.bd = lrep.run_breakdown(self.run)
        self.title(f"{self.run['run_no']} — Processing Calculation Details")
        self.geometry("1180x700")
        self.transient(win)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=14, pady=(12, 4))
        ctk.CTkLabel(head, text=self.bd["title"], font=section_font()).pack(side="left")
        _btn(head, "✏ Open / Edit Run", self._edit, width=150).pack(side="right")
        _btn(head, "🖨 Run PDF", lambda: self._file(lrep.run_sheet_pdf(self.run), "PDF to print"), width=100,
             ghost=True).pack(side="right", padx=6)
        _btn(head, "📗 Run Excel", lambda: self._file(lrep.export_excel([(self.run["run_no"], self.bd)],
                                                                        f"Live_{self.run['run_no']}"), "workbook"),
             width=110, ghost=True).pack(side="right")
        sub = ctk.CTkFrame(self, fg_color="transparent")
        sub.grid(row=1, column=0, sticky="ew", padx=14)
        ctk.CTkLabel(sub, text=self.bd["subtitle"], text_color="gray").pack(side="left")
        self.tab = _seg(sub, ["Calculation"] + [t for t, _ in self.bd["tables"]], command=lambda v: self._show())
        self.tab.pack(side="right")
        self.box = ctk.CTkFrame(self, fg_color="transparent")
        self.box.grid(row=2, column=0, sticky="nsew", padx=14, pady=(6, 12))
        self.box.grid_columnconfigure(0, weight=1)
        self.box.grid_rowconfigure(0, weight=1)
        self.table = None
        self._show()
        self.bind("<Escape>", lambda e: self.destroy())
        self.after(100, self.lift)

    def _show(self):
        if self.table is not None:
            self.table.destroy()
        name = self.tab.get()
        sub = self.bd if name == "Calculation" else dict(self.bd["tables"]).get(name, self.bd)
        cols = sub["columns"]
        widths = {"step": 340, "note": 380, "exact": 170, "used": 160}
        self.table = Table(self.box, [(k, h, widths.get(k, max(int(w * 8.5), 55)),
                                       "w" if kind == "text" and k not in ("exact", "used") else
                                       "center" if kind == "date" else "e") for k, h, kind, w in cols], shrink=False)
        hs = ctk.CTkScrollbar(self.table, orientation="horizontal", command=self.table.tree.xview)
        self.table.tree.configure(xscrollcommand=hs.set)
        hs.grid(row=1, column=0, sticky="ew")
        _tag_table(self.table)
        self.table.grid(row=0, column=0, sticky="nsew")
        rows = sub["rows"]
        tag = sub.get("row_tag") or (lambda r: r.get("_tag"))
        self.table.load([[lrep.fmt(r.get(k), kind) for k, _, kind, _ in cols] for r in rows] or
                        [[sub.get("empty", "")] + [""] * (len(cols) - 1)], iid_key=lambda i: i,
                        tag_fn=(lambda i: tag(rows[i])) if rows else None)
        if name == "Calculation":                       # open on the processing difference lines
            idx = next((i for i, r in enumerate(rows) if r.get("section") == "Processing Difference"), None)
            if idx is not None:
                self.table.tree.see(str(min(idx + 6, len(rows) - 1)))
                self.table.tree.selection_set(str(idx))

    def _file(self, path, what):
        _open_file(self, path, what)

    def _edit(self):
        rid = self.run["id"]
        self.destroy()
        self.win.edit_run(rid)


class SupplierPerformanceView(ctk.CTkFrame):
    """Live Suppliers → Supplier Processing Performance: one supplier's weighted totals + every run (click a run for
    its full calculation). Built only from each run's saved weights and saved supplier link."""

    def __init__(self, master, win):
        super().__init__(master, fg_color="transparent")
        self.win = win
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        fb = ctk.CTkFrame(self)
        fb.grid(row=0, column=0, sticky="ew")
        ctk.CTkLabel(fb, text="Supplier").pack(side="left", padx=(10, 4), pady=8)
        self.sup = ctk.CTkOptionMenu(fb, values=["—"], width=210, fg_color=ORANGE, button_color=ORANGE_HOVER,
                                     button_hover_color=ORANGE_HOVER, command=lambda v: self._sup_changed())
        self.sup.pack(side="left")
        ctk.CTkLabel(fb, text="Farm").pack(side="left", padx=(10, 4))
        self._farms = {"All farms": None}
        self.farm = ctk.CTkOptionMenu(fb, values=["All farms"], width=190, fg_color=ORANGE, button_color=ORANGE_HOVER,
                                      button_hover_color=ORANGE_HOVER, command=lambda v: self.refresh(),
                                      dynamic_resizing=False)
        self.farm.pack(side="left")
        ctk.CTkLabel(fb, text="Animal").pack(side="left", padx=(14, 4))
        self.animal = _seg(fb, ["All", "Chicken", "Pork"], command=lambda v: self.refresh())
        self.animal.pack(side="left")
        ctk.CTkLabel(fb, text="From").pack(side="left", padx=(14, 4))
        self.d1 = DateEntry(fb, width=105, command=self.refresh)
        self.d1.pack(side="left")
        ctk.CTkLabel(fb, text="To").pack(side="left", padx=(8, 4))
        self.d2 = DateEntry(fb, width=105, command=self.refresh)
        self.d2.pack(side="left")
        _btn(fb, "All Time", self._all, width=80, ghost=True).pack(side="left", padx=8)
        _btn(fb, "📗 Export Excel", self.export, width=130).pack(side="right", padx=10)
        self.cards = ctk.CTkFrame(self, fg_color="transparent")
        self.cards.grid(row=1, column=0, sticky="ew", pady=8)
        self.card_vals = {}
        for i, (label, _, _) in enumerate(live_yield.supplier_performance("—")[0]):
            r, col = divmod(i, 6)
            self.cards.grid_columnconfigure(col, weight=1)
            f = ctk.CTkFrame(self.cards, corner_radius=10)
            ctk.CTkLabel(f, text=label, text_color="gray", wraplength=170, justify="left", anchor="w",
                         font=ctk.CTkFont(size=11)).pack(anchor="w", padx=10, pady=(8, 0))
            v = ctk.CTkLabel(f, text="—", font=ctk.CTkFont(size=17, weight="bold"), wraplength=190, justify="left")
            v.pack(anchor="w", padx=10, pady=(0, 8))
            f.grid(row=r, column=col, sticky="nsew", padx=(0 if col == 0 else 6, 0), pady=(0 if r == 0 else 6, 0))
            self.card_vals[label] = v
        self.table = None
        self.box = ctk.CTkFrame(self, fg_color="transparent")
        self.box.grid(row=2, column=0, sticky="nsew")
        self.box.grid_columnconfigure(0, weight=1)
        self.box.grid_rowconfigure(0, weight=1)
        self.note = ctk.CTkLabel(self, text="", text_color="gray", wraplength=1100, justify="left")
        self.note.grid(row=3, column=0, sticky="w", pady=(4, 0))

    def _all(self):
        self.d1.set("")
        self.d2.set("")
        self.refresh()

    def _sup_changed(self):
        self.farm.set("All farms")
        self.refresh()

    def _args(self):
        out = []
        for w in (self.d1, self.d2):
            v = w.get()
            if v:
                try:
                    date.fromisoformat(v)
                except ValueError:
                    raise ValidationError("Dates must be YYYY-MM-DD (or blank).")
            out.append(v or None)
        a = self.animal.get()
        return out[0], out[1], None if a == "All" else a

    def refresh(self):
        try:
            d1, d2, animal = self._args()
        except ValidationError as e:
            show_invalid(self.win, "Supplier Processing Performance", e)
            return
        names = live_yield.supplier_names()                  # every supplier that has runs (incl. Unassigned)
        regs = [s["name"] for s in ldb.get_suppliers(include_inactive=True)]
        names += [n for n in regs if n.lower() not in {x.lower() for x in names}]
        cur = self.sup.get()
        self.sup.configure(values=names or ["— no runs yet —"])
        if cur not in names:
            self.sup.set(names[0] if names else "— no runs yet —")
        self._farms = _farm_choices(self.sup.get())
        self.farm.configure(values=list(self._farms))
        if self.farm.get() not in self._farms:
            self.farm.set("All farms")
        self.fkey = self._farms.get(self.farm.get())
        cards, self.res = live_yield.supplier_performance(self.sup.get(), d1, d2, animal, self.fkey)
        for label, v, kind in cards:
            text = v if kind == "text" else ("—" if v is None else lrep.fmt(v, kind))
            neg = kind != "text" and isinstance(v, (int, float)) and v < 0
            self.card_vals[label].configure(text=text, text_color=LOSS if neg else ("gray10", "gray90"))
        if self.table is not None:
            self.table.destroy()
        res = self.res
        cols = res["columns"]
        anchors = {"text": "w", "date": "center"}
        self.table = Table(self.box, [(k, h, max(int(w * 8.5), 60), anchors.get(kind, "e"))
                                      for k, h, kind, w in cols], shrink=False)
        hs = ctk.CTkScrollbar(self.table, orientation="horizontal", command=self.table.tree.xview)
        self.table.tree.configure(xscrollcommand=hs.set)
        hs.grid(row=1, column=0, sticky="ew")
        _tag_table(self.table)
        self.table.grid(row=0, column=0, sticky="nsew")
        if res["rows"]:
            _show_result(self.table, res)
        else:
            self.table.load([[res["empty"]] + [""] * (len(cols) - 1)], iid_key=lambda i: "empty")
        self.table.tree.bind("<ButtonRelease-1>", lambda e: self._open())
        self.table.tree.bind("<Return>", lambda e: self._open())
        self.note.configure(text=res["note"])

    def _open(self):
        iid = self.table.selected()
        if iid in (None, "empty"):
            return
        r = self.res["rows"][int(iid)]
        if r.get("id"):
            RunDetailsDialog(self.win, r["id"])

    def export(self):
        try:
            d1, d2, animal = self._args()
        except ValidationError as e:
            show_invalid(self.win, "Supplier Processing Performance", e)
            return
        sup, fk = self.sup.get(), getattr(self, "fkey", None)
        try:
            p = lrep.export_excel([("Supplier-Wise Summary", live_yield.supplier_summary(d1, d2, animal, sup, fk)),
                                   ("Farm Yield Comparison", live_yield.farm_comparison(d1, d2, animal, sup)),
                                   ("Processing History", self.res),
                                   ("Recovery Trend", live_yield.trend(sup, d1, d2, animal, fk))],
                                  "Live_Supplier_Performance_" + "".join(ch if ch.isalnum() else "_" for ch in sup))
        except (ValidationError, OSError) as e:
            show_invalid(self.win, "Export", e)
            return
        _open_file(self.win, p, "workbook")


# =========================================================================== #
# Destinations / Buyers
# =========================================================================== #
class DestinationsPanel(_Panel):
    def __init__(self, master, win):
        super().__init__(master, win)
        self.dest_id = None
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(1, weight=1)
        ctk.CTkLabel(self, text="Destinations / Buyers", font=title_font()).grid(row=0, column=0, columnspan=2,
                                                                                sticky="w")
        f = ctk.CTkFrame(self, width=340)
        f.grid(row=1, column=0, sticky="nsw", padx=(0, 12), pady=(8, 0))
        self.form_title = ctk.CTkLabel(f, text="New Destination / Buyer", font=section_font())
        self.form_title.grid(row=0, column=0, columnspan=2, sticky="w", padx=12, pady=(10, 6))
        for i, lab in enumerate(("ID", "Name *", "Contact / Location", "Notes"), start=1):
            ctk.CTkLabel(f, text=lab).grid(row=i, column=0, sticky="nw", padx=(12, 6), pady=5)
        self.code = ctk.CTkLabel(f, text="", font=ctk.CTkFont(weight="bold"), text_color=ORANGE)
        self.code.grid(row=1, column=1, sticky="w")
        self.name = ctk.CTkEntry(f, width=200, placeholder_text="e.g. Ruwan Stores")
        self.name.grid(row=2, column=1, sticky="w", padx=(0, 12))
        self.contact = ctk.CTkEntry(f, width=200, placeholder_text="phone / area")
        self.contact.grid(row=3, column=1, sticky="w", padx=(0, 12))
        self.notes = ctk.CTkTextbox(f, width=200, height=70)
        self.notes.grid(row=4, column=1, sticky="w", padx=(0, 12), pady=5)
        self.active = ctk.CTkCheckBox(f, text="Active (shown in the run rows list)", fg_color=ORANGE,
                                      hover_color=ORANGE_HOVER)
        self.active.grid(row=5, column=0, columnspan=2, sticky="w", padx=12, pady=6)
        bb = ctk.CTkFrame(f, fg_color="transparent")
        bb.grid(row=6, column=0, columnspan=2, sticky="w", padx=12, pady=(6, 12))
        _btn(bb, "💾 Save", self.save, width=100).pack(side="left")
        _btn(bb, "New", self.clear, width=70, ghost=True).pack(side="left", padx=6)
        self.del_btn = _btn(bb, "Delete", self.delete, width=80, danger=True)
        self.del_btn.pack(side="left")
        ctk.CTkLabel(f, text="Registered names appear first in the Destination / Buyer list of Chicken and Pork "
                             "rows. A name can still be typed freely on a run. Live-only — not linked to the shops or "
                             "customers of other modules.", text_color="gray", wraplength=300, justify="left").grid(
            row=7, column=0, columnspan=2, sticky="w", padx=12, pady=(0, 12))
        self.table = Table(self, [("code", "ID", 80, "center"), ("name", "Destination / Buyer", 220, "w"),
                                  ("contact", "Contact / Location", 180, "w"), ("used", "Used on runs", 120, "e"),
                                  ("active", "Active", 70, "center"), ("notes", "Notes", 240, "w")])
        self.table.grid(row=1, column=1, sticky="nsew", pady=(8, 0))
        self.table.tree.bind("<<TreeviewSelect>>", lambda e: self._picked())
        self.clear()

    def refresh(self):
        rows = ldb.get_destinations(include_inactive=True)
        self._rows = {str(r["id"]): r for r in rows}
        self.table.load([(r["code"], r["name"], r["contact"], r["used"], "Yes" if r["active"] else "Hidden",
                          r["notes"]) for r in rows], iid_key=lambda i: rows[i]["id"])
        if not self.dest_id:
            self.code.configure(text=ldb.next_destination_code())

    def clear(self):
        self.dest_id = None
        self.form_title.configure(text="New Destination / Buyer")
        self.code.configure(text=ldb.next_destination_code())
        _set(self.name, "")
        _set(self.contact, "")
        self.notes.delete("1.0", "end")
        self.active.select()
        self.del_btn.configure(state="disabled")
        if self.table.tree.selection():
            self.table.tree.selection_remove(self.table.tree.selection())

    def _picked(self):
        r = self._rows.get(self.table.selected() or "")
        if not r:
            return
        self.dest_id = r["id"]
        self.form_title.configure(text=f"Edit {r['code']}")
        self.code.configure(text=r["code"])
        _set(self.name, r["name"])
        _set(self.contact, r["contact"])
        self.notes.delete("1.0", "end")
        self.notes.insert("1.0", r["notes"])
        (self.active.select if r["active"] else self.active.deselect)()
        self.del_btn.configure(state="normal")

    def save(self):
        old = self._rows.get(str(self.dest_id)) if self.dest_id else None
        new = " ".join(self.name.get().split())
        if old and old["used"] and old["name"] != new and not messagebox.askyesno(
                "Rename", f"'{old['name']}' is on {old['used']} saved run row(s). Rename it there too?",
                parent=self.win):
            return
        try:
            ldb.save_destination(self.dest_id, self.name.get(), self.contact.get(), self.notes.get("1.0", "end").strip(),
                                 bool(self.active.get()))
        except ValidationError as e:
            show_invalid(self.win, "Destination / Buyer", e, {"name": self.name})
            return
        self.clear()
        self.win.data_changed()

    def delete(self):
        r = self._rows.get(str(self.dest_id))
        if not r or not messagebox.askyesno("Delete", f"Remove '{r['name']}' from the list?\n\nSaved runs keep the "
                                                      "name on their rows.", parent=self.win):
            return
        ldb.delete_destination(r["id"])
        self.clear()
        self.win.data_changed()


# =========================================================================== #
# Run History & Reports
# =========================================================================== #
class ReportsPanel(_Panel):
    def __init__(self, master, win):
        super().__init__(master, win)
        self.focus_run = None
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(4, weight=1)
        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew")
        ctk.CTkLabel(head, text="Run History & Reports", font=title_font()).pack(side="left")
        self.tab = _seg(head, ["Run History", "Live Days (Daily Continuity)", "Supplier Quality & Yield Report",
                               "Supplier Comparison", "Supplier & Farm Comparison", "Weight Difference (Date-wise)"],
                        command=lambda v: self._tab_changed())
        self.tab.pack(side="left", padx=20)
        fb = ctk.CTkFrame(self)
        fb.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        ctk.CTkLabel(fb, text="From").pack(side="left", padx=(10, 4), pady=8)
        self.d_from = DateEntry(fb, width=105, command=self.run)
        self.d_from.pack(side="left")
        ctk.CTkLabel(fb, text="To").pack(side="left", padx=(10, 4))
        self.d_to = DateEntry(fb, width=105, command=self.run)
        self.d_to.pack(side="left")
        self.d_to.set(date.today().isoformat())
        ctk.CTkLabel(fb, text="Animal").pack(side="left", padx=(12, 4))
        self.animal = ctk.CTkOptionMenu(fb, values=["All", "Chicken", "Pork"], width=100, fg_color=ORANGE,
                                        button_color=ORANGE_HOVER, button_hover_color=ORANGE_HOVER,
                                        command=lambda v: self.run())
        self.animal.pack(side="left")
        ctk.CTkLabel(fb, text="Live Supplier").pack(side="left", padx=(12, 4))
        self.supplier = ctk.CTkOptionMenu(fb, values=["All"], width=180, fg_color=ORANGE, button_color=ORANGE_HOVER,
                                          button_hover_color=ORANGE_HOVER, command=lambda v: self._sup_changed())
        self.supplier.pack(side="left")
        ctk.CTkLabel(fb, text="Farm").pack(side="left", padx=(10, 4))
        self._farms = {"All farms": None}
        self.farm = ctk.CTkOptionMenu(fb, values=["All farms"], width=170, fg_color=ORANGE, button_color=ORANGE_HOVER,
                                      button_hover_color=ORANGE_HOVER, command=lambda v: self.run(),
                                      dynamic_resizing=False)
        self.farm.pack(side="left")
        _btn(fb, "All Time", self._all_time, width=80, ghost=True).pack(side="left", padx=(10, 0))
        _btn(fb, "▶ Run", self.run, width=70).pack(side="left", padx=6)
        xb = ctk.CTkFrame(self, fg_color="transparent")
        xb.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        self.r_title = ctk.CTkLabel(xb, text="", font=ctk.CTkFont(size=12, weight="bold"), text_color="#8A4B00",
                                    fg_color="transparent", corner_radius=6, wraplength=640, justify="left",
                                    anchor="w")
        self.r_title.pack(side="left", fill="x", expand=True)
        _btn(xb, "🖨 Print / PDF", self.pdf, width=120).pack(side="right")
        _btn(xb, "📗 Export Excel", self.excel, width=130).pack(side="right", padx=6)
        self.pw_menu = ctk.CTkOptionMenu(xb, values=list(live_yield.REPORTS) + ["All 5 reports (one workbook)"],
                                         width=250, fg_color="#2E7D32", button_color="#1B5E20",
                                         button_hover_color="#1B5E20", command=self._pw_export)
        self.pw_menu.set("📗 Processing Weight Reports (.xlsx) ▾")
        self.pw_menu.pack(side="right", padx=(0, 6))
        import clean_report
        self.r_band = clean_report.band(self)
        self.r_band.grid(row=3, column=0, sticky="ew", pady=(6, 4), ipady=6)
        self.box = ctk.CTkFrame(self, fg_color="transparent")
        self.box.grid(row=4, column=0, sticky="nsew", pady=(4, 0))
        self.r_summary = clean_report.SummaryBlock(self)
        self.r_summary.grid(row=5, column=0, sticky="ew", pady=(8, 0))
        self.box.grid_columnconfigure(0, weight=1)
        self.box.grid_rowconfigure(0, weight=2)
        self.box.grid_rowconfigure(2, weight=3)
        self.table = None
        self.detail_bar = ctk.CTkFrame(self.box, fg_color="transparent")
        self.detail_title = ctk.CTkLabel(self.detail_bar, text="", font=section_font())
        self.detail_title.pack(side="left")
        _btn(self.detail_bar, "✏ Open / Edit Run", self._edit, width=150).pack(side="right")
        _btn(self.detail_bar, "🗑 Delete Run", self._delete, width=120, danger=True).pack(side="right", padx=6)
        _btn(self.detail_bar, "🖨 Run PDF", self._run_pdf, width=100, ghost=True).pack(side="right")
        _btn(self.detail_bar, "📗 Run Excel", self._run_excel, width=110, ghost=True).pack(side="right", padx=6)
        self.detail_tab = _seg(self.detail_bar, ["Calculation"], command=lambda v: self._show_detail())
        self.detail_tab.pack(side="left", padx=12)
        self.detail = None
        self.trend_bar = ctk.CTkLabel(self.box, text="", font=section_font(), anchor="w")
        self.trend = None
        self.note = ctk.CTkLabel(self, text="", text_color="gray", wraplength=1100, justify="left")
        self.note.grid(row=6, column=0, sticky="w", pady=(4, 0))
        self.result = None
        self.sel_run = None

    def _tab_changed(self):
        if self.tab.get() == "Supplier Comparison" and self.animal.get() == "All":
            self.animal.set("Chicken")              # compare within one animal type by default
        self.run()

    def _pw_export(self, choice):
        self.pw_menu.set("📗 Processing Weight Reports (.xlsx) ▾")
        try:
            args = self._args()
        except ValidationError as e:
            show_invalid(self.win, "Live Reports", e)
            return
        names = list(live_yield.REPORTS) if choice.startswith("All") else [choice]
        p = self._guard(lambda: live_yield.export(names, *args, farm=self._fkey()))
        if p:
            _open_file(self.win, p, "workbook")

    def _sup_changed(self):
        self.farm.set("All farms")
        self._load_farms()
        self.run()

    def _load_farms(self):
        self._farms = _farm_choices(self.supplier.get())
        self.farm.configure(values=list(self._farms), state="normal" if len(self._farms) > 1 else "disabled")
        if self.farm.get() not in self._farms:
            self.farm.set("All farms")

    def _fkey(self):
        return self._farms.get(self.farm.get()) if self.supplier.get() != "All" else None

    def _all_time(self):
        self.d_from.set("")
        self.d_to.set(date.today().isoformat())
        self.run()

    def refresh(self):
        names = ldb.supplier_names()
        names += [n for n in live_yield.supplier_names() if n.lower() not in {x.lower() for x in names}]
        cur = self.supplier.get()
        self.supplier.configure(values=["All"] + names)
        if cur not in names:
            self.supplier.set("All")
        self._load_farms()
        if self.focus_run:
            self.tab.set("Run History")
        self.run()

    def _args(self):
        out = []
        for w, label in ((self.d_from, "From"), (self.d_to, "To")):
            v = w.get()
            if v:
                try:
                    date.fromisoformat(v)
                except ValueError:
                    raise ValidationError(f"{label} date must be YYYY-MM-DD (or blank).")
            out.append(v or None)
        animal = {"Chicken": "CHICKEN", "Pork": "PORK"}.get(self.animal.get())
        sup = None if self.supplier.get() == "All" else self.supplier.get()
        return out[0], out[1], animal, sup

    def run(self):
        try:
            args = self._args()
        except ValidationError as e:
            show_invalid(self.win, "Live Reports", e)
            return
        tab = self.tab.get()
        history = tab == "Run History"
        compare = tab in ("Supplier Comparison", "Supplier & Farm Comparison")
        fk = self._fkey()
        if history:
            res = lrep.run_history(*args, farm=fk)
        elif tab.startswith("Live Days"):
            res = lrep.live_days(*args)
        elif tab == "Supplier Comparison":
            res = live_yield.comparison(*args)
        elif tab == "Supplier & Farm Comparison":
            res = live_yield.farm_comparison(*args, farm=fk)
        elif tab.startswith("Weight Difference"):
            res = live_yield.datewise(*args, farm=fk)
        else:
            res = lrep.supplier_report(*args)
        self.result = res
        self.r_title.configure(text=res.get("banner", ""),            # the analytical note on the comparison
                               fg_color="#FFF3E0" if res.get("banner") else "transparent")
        self.r_band.configure(text=f"   {res['title']}   ·   {res.get('subtitle') or ''}".rstrip(" ·"))
        self.r_summary.show(res["summary"], lrep.fmt)
        self.note.configure(text=res.get("note", ""))
        if self.table is not None:
            self.table.destroy()
        cols = res["columns"]
        anchors = {"text": "w", "date": "center"}
        self.table = Table(self.box, [(k, h, max(int(w * 8.5), 55), anchors.get(kind, "e"))
                                      for k, h, kind, w in cols], shrink=False)
        hs = ctk.CTkScrollbar(self.table, orientation="horizontal", command=self.table.tree.xview)
        self.table.tree.configure(xscrollcommand=hs.set)
        hs.grid(row=1, column=0, sticky="ew")
        _tag_table(self.table)
        if not res["rows"]:
            self.table.load([[res.get("empty", "No records.")] + [""] * (len(cols) - 1)], iid_key=lambda i: "empty")
        else:
            _show_result(self.table, res)
        if history:
            if self.trend is not None:              # a comparison trend table from another tab
                self.trend.destroy()
                self.trend = None
            self.trend_bar.grid_remove()
            self.table.grid(row=0, column=0, sticky="nsew")
            self.detail_bar.grid(row=1, column=0, sticky="ew", pady=(8, 2))
            self.table.tree.bind("<<TreeviewSelect>>", lambda e: self._picked())
            self.table.tree.bind("<Double-1>", lambda e: self._edit())
            target = self.focus_run or self.sel_run
            self.focus_run = None
            idx = next((i for i, r in enumerate(res["rows"]) if target and r.get("id") == target), None)
            if idx is None and res["rows"]:
                idx = 0
            if idx is not None:
                self.table.tree.selection_set(str(idx))
                self.table.tree.see(str(idx))
                self._picked()
            else:
                self.sel_run = None
                self._clear_detail()
        else:
            self.detail_bar.grid_remove()
            if self.detail is not None:
                self.detail.grid_remove()
            if self.trend is not None:
                self.trend.destroy()
                self.trend = None
            self.trend_bar.grid_remove()
            if compare:
                self.table.grid(row=0, column=0, sticky="nsew")
                self.trend_bar.grid(row=1, column=0, sticky="ew", pady=(8, 2))
                self.trend_bar.configure(text="Select a " + ("farm" if "Farm" in tab else "supplier") + " above "
                                              "to see its recovery % and difference per animal over time.")
                self.table.tree.bind("<<TreeviewSelect>>", lambda e: self._trend())
            else:
                self.table.grid(row=0, column=0, rowspan=3, sticky="nsew")
                self.table.tree.bind("<<TreeviewSelect>>", lambda e: None)

    def _trend(self):
        iid = self.table.selected()
        if iid in (None, "empty") or self.tab.get() not in ("Supplier Comparison", "Supplier & Farm Comparison"):
            return
        r = self.result["rows"][int(iid)]
        if r.get("_total"):
            return
        d1, d2, _, _ = self._args()
        res = live_yield.trend(r["supplier"], d1, d2, r["animal_text"], r.get("_fkey"))
        self.trend_bar.configure(text=f"📈 {res['title']} ({r['animal_text']}) — weighted overall "
                                      f"{lrep.fmt(r['rec'], 'pct')} · {lrep.fmt(r['per_animal'], 'kg3')} kg/animal")
        if self.trend is not None:
            self.trend.destroy()
        cols = res["columns"]
        self.trend = Table(self.box, [(k, h, max(int(w * 8.5), 60), "w" if kind == "text" else
                                       "center" if kind == "date" else "e") for k, h, kind, w in cols], shrink=False)
        _tag_table(self.trend)
        self.trend.grid(row=2, column=0, sticky="nsew")
        _show_result(self.trend, res)

    def _clear_detail(self):
        self.detail_title.configure(text="No run selected")
        if self.detail is not None:
            self.detail.destroy()
            self.detail = None

    def _picked(self):
        iid = self.table.selected()
        if iid is None or iid == "empty" or not self.result["rows"] or self.tab.get() != "Run History":
            return
        r = self.result["rows"][int(iid)]
        if not r.get("id"):                     # the TOTAL row
            return
        self.sel_run = r["id"]
        run = ldb.get_run(r["id"])
        self._bd = lrep.run_breakdown(run)
        self.detail_title.configure(text=f"{run['run_no']} — calculation summary ({ldb.MODES[run['rounding_mode']]})")
        tabs = ["Calculation"] + [t for t, _ in self._bd["tables"]]
        self.detail_tab.configure(values=tabs)
        self.detail_tab.set("Calculation")
        self._show_detail()

    def _show_detail(self):
        if self.detail is not None:
            self.detail.destroy()
        bd = self._bd
        name = self.detail_tab.get()
        sub = bd if name == "Calculation" else dict(bd["tables"]).get(name, bd)
        cols = sub["columns"]
        anchors = {"text": "w", "date": "center"}
        widths = {"step": 330, "note": 380, "exact": 170, "used": 170}
        self.detail = Table(self.box, [(k, h, widths.get(k, max(int(w * 8.5), 55)),
                                        anchors.get(kind, "e") if k not in ("exact", "used") else "e")
                                       for k, h, kind, w in cols], shrink=False)
        hs = ctk.CTkScrollbar(self.detail, orientation="horizontal", command=self.detail.tree.xview)
        self.detail.tree.configure(xscrollcommand=hs.set)
        hs.grid(row=1, column=0, sticky="ew")
        _tag_table(self.detail)
        self.detail.grid(row=2, column=0, sticky="nsew")
        rows = sub["rows"]
        tag = sub.get("row_tag") or (lambda r: r.get("_tag"))
        self.detail.load([[lrep.fmt(r.get(k), kind) for k, _, kind, _ in cols] for r in rows] or
                         [[sub.get("empty", "")] + [""] * (len(cols) - 1)], iid_key=lambda i: i,
                         tag_fn=(lambda i: tag(rows[i])) if rows else None)

    def _edit(self):
        if self.sel_run:
            self.win.edit_run(self.sel_run)

    def _delete(self):
        if not self.sel_run:
            return
        run = ldb.get_run(self.sel_run)
        if run and messagebox.askyesno("Delete Run", f"Delete {run['run_no']}? This can't be undone.",
                                       parent=self.win):
            try:
                ldb.delete_run(run["id"])
            except ValidationError as e:
                show_invalid(self.win, "Delete Run", e)
                return
            self.sel_run = None
            self.win.data_changed()

    def _guard(self, fn):
        try:
            return fn()
        except (ValidationError, OSError) as e:
            show_invalid(self.win, "Live Reports", e)
            return None

    def excel(self):
        try:
            args = self._args()
        except ValidationError as e:
            show_invalid(self.win, "Live Reports", e)
            return
        if self.tab.get() == "Run History":
            p = self._guard(lambda: lrep.runs_workbook(*args, farm=self._fkey()))
        elif self.tab.get().startswith("Live Days"):
            p = self._guard(lambda: lrep.export_excel([("Live Days", self.result)], "Live_Days"))
        elif self.tab.get() == "Supplier Comparison":
            p = self._guard(lambda: live_yield.export(["Supplier Comparison"], *args))
        elif self.tab.get() == "Supplier & Farm Comparison":
            p = self._guard(lambda: live_yield.export(["Supplier & Farm Yield Comparison"], *args,
                                                      farm=self._fkey()))
        elif self.tab.get().startswith("Weight Difference"):
            p = self._guard(lambda: live_yield.export(["Date-Wise Weight Difference"], *args, farm=self._fkey()))
        else:
            p = self._guard(lambda: lrep.export_excel([("Supplier Quality & Yield", self.result)],
                                                      "Live_Supplier_Quality"))
        if p:
            _open_file(self.win, p, "workbook")

    def pdf(self):
        t = self.tab.get()
        res = self.result
        if res.get("banner"):                    # the analytical note goes on the printed comparison too
            res = dict(res, note=res["banner"] + "\n" + res.get("note", ""))
        p = self._guard(lambda: lrep.export_pdf(res, "Live_Run_History" if t == "Run History"
                                                else "Live_Days" if t.startswith("Live Days")
                                                else "Live_Supplier_Comparison" if t == "Supplier Comparison"
                                                else "Live_Supplier_Farm_Comparison" if t == "Supplier & Farm Comparison"
                                                else "Live_Weight_Difference" if t.startswith("Weight Difference")
                                                else "Live_Supplier_Quality"))
        if p:
            _open_file(self.win, p, "PDF to print")

    def _run_pdf(self):
        if self.sel_run:
            run = ldb.get_run(self.sel_run)
            p = self._guard(lambda: lrep.run_sheet_pdf(run))          # short sheet: where it went + sold
            if p:
                _open_file(self.win, p, "PDF to print")

    def _run_excel(self):
        if self.sel_run:
            run = ldb.get_run(self.sel_run)
            p = self._guard(lambda: lrep.export_excel([(run["run_no"], lrep.run_breakdown(run))],
                                                      f"Live_{run['run_no']}"))
            if p:
                _open_file(self.win, p, "workbook")


# =========================================================================== #
# Live Settings
# =========================================================================== #
class SettingsPanel(_Panel):
    def __init__(self, master, win):
        super().__init__(master, win)
        self.cat_id = None
        self.grid_columnconfigure((0, 1), weight=1, uniform="s")
        self.grid_rowconfigure(1, weight=1)
        ctk.CTkLabel(self, text="Live Settings (defaults for NEW runs only)", font=title_font()).grid(
            row=0, column=0, columnspan=2, sticky="w")
        ch = ctk.CTkFrame(self)
        ch.grid(row=1, column=0, sticky="nsew", padx=(0, 8), pady=(8, 0))
        ch.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(ch, text="🐔 Chicken defaults", font=section_font()).grid(row=0, column=0, columnspan=2,
                                                                              sticky="w", padx=12, pady=(10, 6))
        self.ch = {}
        for i, (key, lab) in enumerate((("on_ice", "ON Ice Weightage %"), ("sl_ice", "S/L Ice Weightage %"),
                                        ("on_yield", "ON Expected Yield %"), ("sl_yield", "S/L Expected Yield %")),
                                       start=1):
            ctk.CTkLabel(ch, text=lab).grid(row=i, column=0, sticky="e", padx=(12, 6), pady=4)
            e = add_input_rule(ctk.CTkEntry(ch, width=90, justify="right"), "money")
            e.grid(row=i, column=1, sticky="w")
            self.ch[key] = e
        self.inc = ctk.CTkCheckBox(ch, text="Include Li/Gi & By-Product Weight in ON and S/L Gross before Ice Weightage",
                                   fg_color=ORANGE, hover_color=ORANGE_HOVER)
        self.inc.grid(row=5, column=0, columnspan=2, sticky="w", padx=12, pady=6)
        ctk.CTkLabel(ch, text="Default Rounding Mode").grid(row=6, column=0, sticky="e", padx=(12, 6))
        self.ch_mode = _seg(ch, list(ldb.MODES.values()))
        self.ch_mode.grid(row=6, column=1, sticky="w")
        bb = ctk.CTkFrame(ch, fg_color="transparent")
        bb.grid(row=7, column=0, columnspan=2, sticky="w", padx=12, pady=10)
        _btn(bb, "💾 Save Chicken Defaults", self.save_chicken, width=190).pack(side="left")
        _btn(bb, "Reset to 3% / 2% / 80% / 70%", self.reset_chicken, width=200, ghost=True).pack(side="left", padx=6)
        ctk.CTkLabel(ch, text="Built-in calculation check (your 18/11 and 19/11 ledger examples)",
                     font=section_font()).grid(row=8, column=0, columnspan=2, sticky="w", padx=12, pady=(10, 2))
        self.verify = Table(ch, [("check", "Check", 230, "w"), ("exp", "Ledger", 100, "e"),
                                 ("got", "Engine", 110, "e"), ("ok", "OK", 50, "center")])
        self.verify.grid(row=9, column=0, columnspan=2, sticky="nsew", padx=12, pady=(0, 12))
        ch.grid_rowconfigure(9, weight=1)
        _tag_table(self.verify)
        pk = ctk.CTkFrame(self)
        pk.grid(row=1, column=1, sticky="nsew", padx=(8, 0), pady=(8, 0))
        pk.grid_columnconfigure(1, weight=1)
        pk.grid_rowconfigure(7, weight=1)
        ctk.CTkLabel(pk, text="🐖 Old Pork Run form defaults (rounding / cost method / categories)", font=section_font()).grid(
            row=0, column=0, columnspan=3, sticky="w", padx=12, pady=(10, 6))
        ctk.CTkLabel(pk, text="Default Rounding Mode").grid(row=1, column=0, sticky="e", padx=(12, 6))
        self.pk_mode = _seg(pk, list(ldb.MODES.values()))
        self.pk_mode.grid(row=1, column=1, sticky="w")
        ctk.CTkLabel(pk, text="Default Cost Method").grid(row=2, column=0, sticky="e", padx=(12, 6), pady=6)
        self.pk_method = ctk.CTkOptionMenu(pk, values=["— none (choose per run) —"] + list(ldb.PORK_METHODS.values()),
                                           width=260, fg_color=ORANGE, button_color=ORANGE_HOVER,
                                           button_hover_color=ORANGE_HOVER)
        self.pk_method.grid(row=2, column=1, sticky="w")
        _btn(pk, "💾 Save Pork Defaults", self.save_pork, width=170).grid(row=3, column=0, columnspan=2, sticky="w",
                                                                         padx=12, pady=(4, 10))
        ctk.CTkLabel(pk, text="Pork Output Categories", font=section_font()).grid(row=4, column=0, columnspan=3,
                                                                                 sticky="w", padx=12)
        cf = ctk.CTkFrame(pk, fg_color="transparent")
        cf.grid(row=5, column=0, columnspan=3, sticky="ew", padx=12, pady=4)
        self.cat_name = ctk.CTkEntry(cf, width=150, placeholder_text="e.g. Pork Leg")
        self.cat_name.pack(side="left")
        self.cat_ice = add_input_rule(ctk.CTkEntry(cf, width=70, justify="right", placeholder_text="Ice %"), "money")
        self.cat_ice.pack(side="left", padx=4)
        self.cat_yield = add_input_rule(ctk.CTkEntry(cf, width=80, justify="right", placeholder_text="Yield %"),
                                        "money")
        self.cat_yield.pack(side="left")
        self.cat_active = ctk.CTkCheckBox(cf, text="Active", width=70, fg_color=ORANGE, hover_color=ORANGE_HOVER)
        self.cat_active.select()
        self.cat_active.pack(side="left", padx=6)
        cb = ctk.CTkFrame(pk, fg_color="transparent")
        cb.grid(row=6, column=0, columnspan=3, sticky="w", padx=12)
        self.cat_btn = _btn(cb, "➕ Add", self.save_cat, width=90)
        self.cat_btn.pack(side="left")
        _btn(cb, "New", self.clear_cat, width=60, ghost=True).pack(side="left", padx=6)
        _btn(cb, "Delete", self.delete_cat, width=70, danger=True).pack(side="left")
        ctk.CTkLabel(cb, text="Ice % / Yield % may stay blank (= not set)", text_color="gray").pack(side="left",
                                                                                               padx=8)
        self.cats = Table(pk, [("name", "Category", 180, "w"), ("ice", "Ice %", 80, "e"),
                               ("yield", "Expected Yield %", 120, "e"), ("active", "Active", 70, "center")])
        self.cats.grid(row=7, column=0, columnspan=3, sticky="nsew", padx=12, pady=(6, 12))
        self.cats.tree.bind("<<TreeviewSelect>>", lambda e: self._cat_picked())
        self.pork_card = lpw.PorkSettingsCard(self, win)          # Pork Processing: removal %, water-loss %, rates
        self.pork_card.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(8, 0))

    def refresh(self):
        self.pork_card.refresh()
        s = ldb.get_settings()
        for k, e in self.ch.items():
            _set(e, _pct_text(s[k]))
        (self.inc.select if s["include_bp"] else self.inc.deselect)()
        self.ch_mode.set(ldb.MODES[s["chicken_mode"]])
        self.pk_mode.set(ldb.MODES[s["pork_mode"]])
        self.pk_method.set(ldb.PORK_METHODS.get(s["pork_method"], "— none (choose per run) —"))
        cats = ldb.get_pork_categories(include_inactive=True)
        self._cats = {str(c["id"]): c for c in cats}
        self.cats.load([(c["name"], _pct_text(c["ice_pct"]) or "unset", _pct_text(c["yield_pct"]) or "unset",
                         "Yes" if c["active"] else "Hidden") for c in cats], iid_key=lambda i: cats[i]["id"])
        checks = ldb.verify_engine()
        self.verify.load([(n, f"{e:,.2f}", f"{g:,.2f}" if g is not None else "—", "✓" if ok else "✗")
                          for n, e, g, ok in checks], iid_key=lambda i: i,
                         tag_fn=lambda i: None if checks[i][3] else "loss")

    def _mode_key(self, seg):
        return "LEDGER" if seg.get() == ldb.MODES["LEDGER"] else "EXACT"

    def save_chicken(self):
        try:
            ldb.save_chicken_settings(self.ch["on_ice"].get(), self.ch["sl_ice"].get(), self.ch["on_yield"].get(),
                                      self.ch["sl_yield"].get(), bool(self.inc.get()), self._mode_key(self.ch_mode))
        except ValidationError as e:
            show_invalid(self.win, "Chicken defaults", e, self.ch)
            return
        messagebox.showinfo("Chicken defaults", "Saved ✓ — used for NEW Chicken runs. Saved runs keep their own "
                                                "figures.", parent=self.win)

    def reset_chicken(self):
        for k in self.ch:
            _set(self.ch[k], _pct_text(ldb.CHICKEN_DEFAULTS[k]))
        self.inc.select()
        self.ch_mode.set(ldb.MODES["LEDGER"])

    def save_pork(self):
        method = next((k for k, v in ldb.PORK_METHODS.items() if v == self.pk_method.get()), "")
        ldb.save_pork_settings(self._mode_key(self.pk_mode), method)
        messagebox.showinfo("Pork defaults", "Saved ✓", parent=self.win)

    def clear_cat(self):
        self.cat_id = None
        for e in (self.cat_name, self.cat_ice, self.cat_yield):
            _set(e, "")
        self.cat_active.select()
        self.cat_btn.configure(text="➕ Add")

    def _cat_picked(self):
        c = self._cats.get(self.cats.selected() or "")
        if not c:
            return
        self.cat_id = c["id"]
        _set(self.cat_name, c["name"])
        _set(self.cat_ice, _pct_text(c["ice_pct"]))
        _set(self.cat_yield, _pct_text(c["yield_pct"]))
        (self.cat_active.select if c["active"] else self.cat_active.deselect)()
        self.cat_btn.configure(text="💾 Save")

    def save_cat(self):
        try:
            ldb.save_pork_category(self.cat_id, self.cat_name.get(), self.cat_ice.get(), self.cat_yield.get(),
                                   bool(self.cat_active.get()))
        except ValidationError as e:
            show_invalid(self.win, "Pork category", e, {"name": self.cat_name, "ice": self.cat_ice,
                                                        "yield": self.cat_yield})
            return
        self.clear_cat()
        self.refresh()

    def delete_cat(self):
        c = self._cats.get(str(self.cat_id))
        if c and messagebox.askyesno("Delete category", f"Delete '{c['name']}'? (Saved runs keep their own copy of "
                                                        "the category name and %.)", parent=self.win):
            ldb.delete_pork_category(c["id"])
            self.clear_cat()
            self.refresh()


# =========================================================================== #
# Confirmation dialog with named buttons (e.g. "Yes, Close Day" / "Cancel")
# =========================================================================== #
class ConfirmDialog(ctk.CTkToplevel):
    def __init__(self, master, title, text, ok_text):
        super().__init__(master)
        self.result = False
        self.title(title)
        self.resizable(False, False)
        self.transient(master)
        ctk.CTkLabel(self, text=title, font=ctk.CTkFont(size=17, weight="bold"), text_color=ORANGE).pack(
            anchor="w", padx=22, pady=(18, 6))
        ctk.CTkLabel(self, text=text, wraplength=470, justify="left", font=ctk.CTkFont(size=14)).pack(
            anchor="w", padx=22)
        b = ctk.CTkFrame(self, fg_color="transparent")
        b.pack(anchor="e", padx=22, pady=18)
        _btn(b, "Cancel", self.destroy, width=100, ghost=True).pack(side="right")
        _btn(b, ok_text, self._ok, width=170, font=ctk.CTkFont(weight="bold")).pack(side="right", padx=(0, 8))
        self.bind("<Escape>", lambda e: self.destroy())
        self.after(50, self._grab)

    def _grab(self):
        try:
            self.update_idletasks()
            m = self.master
            self.geometry(f"+{m.winfo_rootx() + (m.winfo_width() - self.winfo_width()) // 2}"
                          f"+{m.winfo_rooty() + (m.winfo_height() - self.winfo_height()) // 3}")
            self.lift()
            self.grab_set()
            self.focus_force()
        except Exception:                        # noqa: BLE001 — closed meanwhile
            pass

    def _ok(self):
        self.result = True
        self.destroy()

    @classmethod
    def ask(cls, master, title, text, ok_text):
        d = cls(master, title, text, ok_text)
        master.wait_window(d)
        return d.result


# =========================================================================== #
# Supplier Finance (Live-only supplier account book)
# =========================================================================== #
PURCHASE_T, PAYMENT_T = "(+) Live Stock Purchase", "(−) Payment to Supplier"


class SupplierFinancePanel(_Panel):
    """A Live supplier's ledger card: totals, entry form, and the paper-book table (Date · Details · (+) Owe ·
    (−) Pay · Balance) in date order. Never synced to the company Finance module."""

    def __init__(self, master, win):
        super().__init__(master, win)
        self.entry_id = None
        self._sups = {}
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(2, weight=1)
        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, columnspan=2, sticky="ew")
        ctk.CTkLabel(head, text="Live Supplier Finance", font=title_font()).pack(side="left")
        ctk.CTkLabel(head, text="Supplier").pack(side="left", padx=(24, 6))
        self.sup = ctk.CTkOptionMenu(head, values=["—"], width=260, fg_color=ORANGE, button_color=ORANGE_HOVER,
                                     button_hover_color=ORANGE_HOVER, command=lambda v: self._sup_changed())
        self.sup.pack(side="left")
        _btn(head, "🖨 Print / Export Supplier Ledger (.xlsx)", self.export, width=290).pack(side="right")
        self.post_btn = _btn(head, "Post earlier runs", self.post_runs, width=150, ghost=True)
        self.post_btn.pack(side="right", padx=8)
        cards = ctk.CTkFrame(self, fg_color="transparent")
        cards.grid(row=1, column=0, columnspan=2, sticky="ew", pady=10)
        self.cards = {}
        for i, t in enumerate(("Total Purchased / Owed (+) (Rs.)", "Total Paid (−) (Rs.)",
                               "Outstanding Balance Due to Supplier (Rs.)")):
            cards.grid_columnconfigure(i, weight=1)
            f, v = stat_card(cards, t)
            f.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 8, 0))
            self.cards[t] = v
        # ---- entry form ----
        f = ctk.CTkFrame(self, width=360)
        f.grid(row=2, column=0, sticky="nsw", padx=(0, 12))
        self.form_title = ctk.CTkLabel(f, text="New ledger entry", font=section_font())
        self.form_title.grid(row=0, column=0, columnspan=2, sticky="w", padx=12, pady=(10, 6))
        ctk.CTkLabel(f, text="Date").grid(row=1, column=0, sticky="e", padx=(12, 6), pady=4)
        self.date = DateEntry(f, width=120)
        self.date.grid(row=1, column=1, sticky="w", padx=(0, 12))
        self.kind = _seg(f, [PURCHASE_T, PAYMENT_T], command=lambda v: self._kind_changed())
        self.kind.grid(row=2, column=0, columnspan=2, sticky="w", padx=12, pady=(6, 8))
        self.pf = ctk.CTkFrame(f, fg_color="transparent")          # purchase fields
        self.pf.grid(row=3, column=0, columnspan=2, sticky="ew")
        ctk.CTkLabel(self.pf, text="Weight (KG)").grid(row=0, column=0, sticky="e", padx=(12, 6), pady=4)
        self.kg = add_input_rule(ctk.CTkEntry(self.pf, width=120, justify="right"), "kg")
        self.kg.grid(row=0, column=1, sticky="w")
        ctk.CTkLabel(self.pf, text="Rate / Price (Rs./kg)").grid(row=1, column=0, sticky="e", padx=(12, 6), pady=4)
        self.rate = add_input_rule(ctk.CTkEntry(self.pf, width=120, justify="right"), "money")
        self.rate.grid(row=1, column=1, sticky="w")
        self.calc_lbl = ctk.CTkLabel(self.pf, text="(+) Amount We Owe = KG × Price", text_color=ORANGE,
                                     font=ctk.CTkFont(weight="bold"))
        self.calc_lbl.grid(row=2, column=0, columnspan=2, sticky="w", padx=12, pady=(2, 4))
        ctk.CTkLabel(self.pf, text="or lump sum (Rs.)").grid(row=3, column=0, sticky="e", padx=(12, 6), pady=4)
        self.lump = add_input_rule(ctk.CTkEntry(self.pf, width=120, justify="right", placeholder_text="optional"),
                                   "money")
        self.lump.grid(row=3, column=1, sticky="w")
        self.pay = ctk.CTkFrame(f, fg_color="transparent")         # payment fields
        ctk.CTkLabel(self.pay, text="Reference / Method").grid(row=0, column=0, sticky="e", padx=(12, 6), pady=4)
        self.ref = ctk.CTkComboBox(self.pay, width=180, values=["Cash", "Bank BOC online", "Cheq "])
        self.ref.set("")
        self.ref.grid(row=0, column=1, sticky="w")
        ctk.CTkLabel(self.pay, text="(−) Amount We Pay (Rs.)").grid(row=1, column=0, sticky="e", padx=(12, 6), pady=4)
        self.amount = add_input_rule(ctk.CTkEntry(self.pay, width=120, justify="right"), "money")
        self.amount.grid(row=1, column=1, sticky="w")
        ctk.CTkLabel(f, text="Note").grid(row=5, column=0, sticky="e", padx=(12, 6), pady=4)
        self.note = ctk.CTkEntry(f, width=180, placeholder_text="optional (purchases)")
        self.note.grid(row=5, column=1, sticky="w", padx=(0, 12))
        bb = ctk.CTkFrame(f, fg_color="transparent")
        bb.grid(row=6, column=0, columnspan=2, sticky="w", padx=12, pady=(10, 6))
        _btn(bb, "💾 Save Entry", self.save, width=120).pack(side="left")
        _btn(bb, "New", self.clear, width=70, ghost=True).pack(side="left", padx=6)
        self.del_btn = _btn(bb, "Delete", self.delete, width=80, danger=True)
        self.del_btn.pack(side="left")
        ctk.CTkLabel(f, text="Live module only — never posted to the company Finance module. Runs saved with "
                             "'Auto-post purchase' appear here automatically (edit them on the run).",
                     text_color="gray", wraplength=330, justify="left").grid(row=7, column=0, columnspan=2,
                                                                            sticky="w", padx=12, pady=(4, 12))
        for e in (self.kg, self.rate):
            e.bind("<KeyRelease>", lambda ev: self._calc(), add="+")
        # ---- ledger table ----
        self.table = Table(self, [("date", "Date", 95, "center"),
                                  ("details", "Details (KG × Price / Payment Note)", 420, "w"),
                                  ("owe", "(+) Amount We Owe (Rs.)", 175, "e"),
                                  ("paid", "(−) Amount We Pay (Rs.)", 175, "e"),
                                  ("bal", "Balance (Rs.)", 150, "e")])
        self.table.grid(row=2, column=1, sticky="nsew")
        _tag_table(self.table)
        self.table.tree.bind("<<TreeviewSelect>>", lambda e: self._picked())
        self._kind_changed()

    # ---- data ----
    def refresh(self):
        sups = ldb.supplier_balances()
        self._sups = {f"{s['name']}  ({s['code']})": s for s in sups if s["active"] or s["entries"]}
        names = list(self._sups) or ["— add a Live Supplier first —"]
        cur = self.sup.get()
        self.sup.configure(values=names)
        if cur not in self._sups:
            self.sup.set(names[0])
        self._sup_changed()

    def _sid(self):
        s = self._sups.get(self.sup.get())
        return s["id"] if s else None

    def _sup_changed(self):
        self.clear()
        sid = self._sid()
        rows = ldb.get_ledger(sid) if sid else []
        self._rows = {str(x["id"]): x for x in rows}
        s = ldb.ledger_summary(sid) if sid else {"owe": 0, "paid": 0, "balance": 0}
        self.cards["Total Purchased / Owed (+) (Rs.)"].configure(text=money(s["owe"]))
        self.cards["Total Paid (−) (Rs.)"].configure(text=money(s["paid"]))
        self.cards["Outstanding Balance Due to Supplier (Rs.)"].configure(
            text=money(s["balance"]), text_color=LOSS if s["balance"] > 0.004 else ("gray10", "gray90"))
        self.table.load([(x["entry_date"], x["text"], money(x["owe"]) if x["owe"] else "",
                          money(x["paid"]) if x["paid"] else "", money(x["balance"])) for x in rows],
                        iid_key=lambda i: rows[i]["id"])
        if rows:
            self.table.tree.see(str(rows[-1]["id"]))
        n = len(ldb.unposted_runs(sid)) if sid else 0
        self.post_btn.configure(text=f"Post earlier runs ({n})", state="normal" if n else "disabled")

    def _kind_changed(self):
        if self.kind.get() == PURCHASE_T:
            self.pay.grid_remove()
            self.pf.grid(row=3, column=0, columnspan=2, sticky="ew")
        else:
            self.pf.grid_remove()
            self.pay.grid(row=3, column=0, columnspan=2, sticky="ew")

    def _calc(self):
        try:
            kg = float(self.kg.get().replace(",", "")) if self.kg.get() else 0
            rate = float(self.rate.get().replace(",", "")) if self.rate.get() else 0
        except ValueError:
            self.calc_lbl.configure(text="(+) Amount We Owe = KG × Price")
            return
        self.calc_lbl.configure(text=f"(+) Amount We Owe = {kg:,.1f} × {rate:,.2f} = Rs. {money(kg * rate)}"
                                if kg and rate else "(+) Amount We Owe = KG × Price")

    def clear(self):
        self.entry_id = None
        self.form_title.configure(text="New ledger entry")
        self.date.set(ldb.open_date())
        for e in (self.kg, self.rate, self.lump, self.amount, self.note):
            _set(e, "")
        self.ref.set("")
        self.del_btn.configure(state="disabled")
        self._calc()
        if self.table.tree.selection():
            self.table.tree.selection_remove(self.table.tree.selection())

    def _picked(self):
        x = self._rows.get(self.table.selected() or "")
        if not x:
            return
        self.entry_id = x["id"]
        self.form_title.configure(text=f"Edit entry {x['entry_date']}" + (f" (from run {x['run_no']})"
                                                                         if x["run_id"] else ""))
        self.date.set(x["entry_date"])
        if x["kind"] == "PURCHASE":
            self.kind.set(PURCHASE_T)
            has_kr = x["kg"] and x["rate"]
            _set(self.kg, _num_text(x["kg"]) if has_kr else "")
            _set(self.rate, _num_text(x["rate"]) if has_kr else "")
            _set(self.lump, "" if has_kr else _num_text(x["owe"]))
            _set(self.note, x["details"])
        else:
            self.kind.set(PAYMENT_T)
            self.ref.set(x["details"])
            _set(self.amount, _num_text(x["paid"]))
        self._kind_changed()
        self._calc()
        self.del_btn.configure(state="disabled" if x["run_id"] else "normal")

    def save(self):
        sid = self._sid()
        if not sid:
            messagebox.showinfo("Supplier Finance", "Add a Live Supplier first (Live Suppliers).", parent=self.win)
            return
        try:
            if self.kind.get() == PURCHASE_T:
                ldb.save_ledger_entry(self.entry_id, sid, self.date.get(), "PURCHASE", kg=self.kg.get(),
                                      rate=self.rate.get(), amount=self.lump.get(), details=self.note.get())
            else:
                ldb.save_ledger_entry(self.entry_id, sid, self.date.get(), "PAYMENT", amount=self.amount.get(),
                                      details=self.ref.get())
        except ValidationError as e:
            show_invalid(self.win, "Supplier Finance", e, {"date": self.date, "kg": self.kg, "rate": self.rate,
                                                            "amount": self.amount if self.kind.get() == PAYMENT_T
                                                            else self.lump, "details": self.ref})
            return
        self._sup_changed()

    def delete(self):
        if not self.entry_id or not messagebox.askyesno("Supplier Finance", "Delete this ledger entry?",
                                                        parent=self.win):
            return
        try:
            ldb.delete_ledger_entry(self.entry_id)
        except ValidationError as e:
            show_invalid(self.win, "Supplier Finance", e)
            return
        self._sup_changed()

    def post_runs(self):
        sid = self._sid()
        runs = ldb.unposted_runs(sid) if sid else []
        if not runs:
            return
        if not ConfirmDialog.ask(self.win, "Post earlier runs",
                                 f"Post {len(runs)} earlier run(s) of {self.sup.get()} to this ledger as (+) Amount "
                                 "We Owe (KG × Rate)?\n\n" + "\n".join(f"• {r['run_date']}  {r['run_no']}  "
                                                                     f"{r['live_kg']:,.1f} × {r['rate']:,.2f}"
                                                                     for r in runs[:12]),
                                 "Yes, Post Runs"):
            return
        ldb.post_unposted_runs(sid)
        self._sup_changed()

    def export(self):
        sid = self._sid()
        if not sid:
            return
        try:
            p = lrep.supplier_ledger_xlsx(sid)
        except (ValidationError, OSError) as e:
            show_invalid(self.win, "Supplier Ledger", e)
            return
        _open_file(self.win, p, "statement (print it from Excel)")
