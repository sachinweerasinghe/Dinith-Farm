"""Live module — Pork Processing section (two linked stages) inside the Live window.

Tabs: ① Animal Intake · ② Stock & Sales · ③ Cutting · ④ Pork History & Reports (and the old Pork run form, only
while older Pork runs exist). Uses only live_pork (live_pork_* tables). Chicken Processing is not touched.
"""
from tkinter import messagebox
import customtkinter as ctk

import live_db as ldb
import live_pork as lp
import live_pork_reports as lpr
from database import ValidationError
from ui_common import Table, EditableTable, DateEntry, title_font, section_font, money, add_input_rule, \
    show_invalid, DANGER, DANGER_HOVER

ORANGE = "#D84315"
ORANGE_HOVER = "#BF360C"
LIGHT = ("#FBE9E7", "#3A2420")
LOSS = "#C62828"
AMBER = "#B26A00"
OK_GREEN = "#2E7D32"
TABS = ("① Animal Intake", "② Stock & Sales", "③ Cutting", "④ Pork History & Reports")
LEGACY_TAB = "Old Pork Run Form"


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


def _menu(master, values, command=None, width=150):
    m = ctk.CTkOptionMenu(master, values=list(values), width=width, fg_color=ORANGE, button_color=ORANGE_HOVER,
                          button_hover_color=ORANGE_HOVER, command=command, dynamic_resizing=False)
    return m


def _seg(master, values, command=None):
    s = ctk.CTkSegmentedButton(master, values=list(values), selected_color=ORANGE, selected_hover_color=ORANGE_HOVER,
                               command=command)
    s.set(values[0])
    return s


def _tags(t):
    t.tree.tag_configure("good", background="#C8E6C9", foreground="#1B5E20")
    t.tree.tag_configure("loss", foreground=LOSS)
    t.tree.tag_configure("warn", background="#FFE0B2", foreground="#8A4B00")
    t.tree.tag_configure("bold", font=("TkDefaultFont", 10, "bold"))
    t.tree.tag_configure("section", background="#FBE9E7", font=("TkDefaultFont", 10, "bold"))
    t.tree.tag_configure("total", font=("TkDefaultFont", 10, "bold"), background="#DCE6F1")


def _kg(v):
    return "—" if v is None else f"{v:,.3f}"


def _entry(master, kind="kg", width=110, **kw):
    return add_input_rule(ctk.CTkEntry(master, width=width, justify="right", **kw), kind)


def _open_file(win, path, what="file"):
    if messagebox.askyesno("Pork", f"Saved:\n{path}\n\nOpen the {what} now?", parent=win):
        try:
            import printing as _pr
            _pr.open_file(path)
        except Exception as e:                    # noqa: BLE001
            messagebox.showwarning("Pork", f"Couldn't open the file:\n{e}", parent=win)


class _Tab(ctk.CTkFrame):
    def __init__(self, master, sec):
        super().__init__(master, fg_color="transparent")
        self.sec, self.win = sec, sec.win

    def refresh(self):
        pass

    def _card(self, parent, title):
        f = ctk.CTkFrame(parent)
        f.pack(fill="x", pady=(0, 8))
        ctk.CTkLabel(f, text=title, font=section_font()).grid(row=0, column=0, columnspan=6, sticky="w", padx=10,
                                                             pady=(8, 2))
        return f

    @staticmethod
    def _lab(f, text, r, c, **kw):
        ctk.CTkLabel(f, text=text, **kw).grid(row=r, column=c, sticky="e", padx=(10, 4), pady=3)


# =========================================================================== #
# Section container
# =========================================================================== #
class PorkSection(ctk.CTkFrame):
    def __init__(self, master, win, legacy_cls=None):
        super().__init__(master, fg_color="transparent")
        self.win = win
        self.pending_new = False
        self.pending_run = None
        lp.init()
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew")
        ctk.CTkLabel(head, text="Pork Processing", font=title_font()).pack(side="left")
        self.tabs = _seg(head, TABS, command=lambda v: self.show(v))
        self.tabs.pack(side="left", padx=16)
        body = ctk.CTkFrame(self, fg_color="transparent")
        body.grid(row=1, column=0, sticky="nsew", pady=(8, 0))
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(0, weight=1)
        self.pages = {TABS[0]: IntakeTab(body, self), TABS[1]: StockTab(body, self), TABS[2]: CuttingTab(body, self),
                      TABS[3]: HistoryTab(body, self)}
        self.legacy = legacy_cls(body, win) if legacy_cls else None
        if self.legacy:
            self.pages[LEGACY_TAB] = self.legacy
        for p in self.pages.values():
            p.grid(row=0, column=0, sticky="nsew")
        self.current = TABS[0]

    def _has_legacy(self):
        return bool(self.legacy) and any(r["animal"] == "PORK" for r in ldb.get_runs())

    def refresh(self):
        vals = list(TABS) + ([LEGACY_TAB] if self._has_legacy() or self.pending_run else [])
        self.tabs.configure(values=vals)
        if self.pending_run and self.legacy:
            self.legacy.pending_run, self.pending_run = self.pending_run, None
            self.show(LEGACY_TAB)
            return
        if self.pending_new:
            self.pending_new = False
            self.pages[TABS[0]].new()
            self.show(TABS[0])
            return
        if self.current not in vals:
            self.current = TABS[0]
        self.show(self.current)

    def show(self, name):
        self.current = name
        self.tabs.set(name)
        p = self.pages[name]
        p.tkraise()
        p.refresh()

    def changed(self):
        self.show(self.current)


# =========================================================================== #
# ① Animal Intake & Primary Allocation
# =========================================================================== #
class IntakeTab(_Tab):
    def __init__(self, master, sec):
        super().__init__(master, sec)
        self.grid_columnconfigure(0, weight=0, minsize=575)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        form = ctk.CTkScrollableFrame(self, width=555)
        form.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        f = self._card(form, "Animal Intake")
        self._lab(f, "Date", 1, 0)
        self.date = DateEntry(f, width=110, command=self.recalc)
        self.date.grid(row=1, column=1, sticky="w")
        self._lab(f, "Intake Run ID", 1, 2)
        self.no = ctk.CTkLabel(f, text="", font=ctk.CTkFont(weight="bold"), text_color=ORANGE)
        self.no.grid(row=1, column=3, sticky="w")
        self._lab(f, "Live Supplier *", 2, 0)
        self.supplier = ctk.CTkComboBox(f, width=150, values=[""], command=lambda v: self._sup_changed())
        self.supplier.grid(row=2, column=1, sticky="w")
        self.supplier._entry.bind("<KeyRelease>", lambda e: self._sup_changed(), add="+")
        self._lab(f, "Source Farm", 2, 2)
        self._farms = {ldb.UNSPECIFIED_FARM: None}
        self.farm = _menu(f, [ldb.UNSPECIFIED_FARM], width=140)
        self.farm.grid(row=2, column=3, sticky="w", padx=(0, 10))
        self.sup_hint = ctk.CTkLabel(f, text="", text_color="gray", font=ctk.CTkFont(size=11))
        self.sup_hint.grid(row=3, column=1, columnspan=3, sticky="w")
        self._lab(f, "Animal Count *", 4, 0)
        self.animals = _entry(f, "int")
        self.animals.grid(row=4, column=1, sticky="w")
        self._lab(f, "Live Weight (kg) *", 4, 2)
        self.live_kg = _entry(f)
        self.live_kg.grid(row=4, column=3, sticky="w")
        self._lab(f, "Buying Rate (Rs./kg) *", 5, 0)
        self.rate = _entry(f, "money")
        self.rate.grid(row=5, column=1, sticky="w")
        self._lab(f, "Purchase Cost", 5, 2)
        self.purchase = ctk.CTkLabel(f, text="—", font=ctk.CTkFont(weight="bold"))
        self.purchase.grid(row=5, column=3, sticky="w", pady=(0, 8))
        d = self._card(form, "Direct Intake Costs (Rs.)")
        self._lab(d, "Transport", 1, 0)
        self.transport = _entry(d, "money")
        self.transport.grid(row=1, column=1, sticky="w")
        self._lab(d, "Intake Labor", 1, 2)
        self.labor = _entry(d, "money")
        self.labor.grid(row=1, column=3, sticky="w")
        self._lab(d, "Other", 2, 0)
        self.other = _entry(d, "money")
        self.other.grid(row=2, column=1, sticky="w")
        self._lab(d, "Total Direct Costs", 2, 2)
        self.direct = ctk.CTkLabel(d, text="—", font=ctk.CTkFont(weight="bold"))
        self.direct.grid(row=2, column=3, sticky="w", pady=(0, 8))
        r = self._card(form, "Removal & Primary Meat Weight")
        self._lab(r, "Removal %", 1, 0)
        self.removal = _entry(r, "money", width=80)
        self.removal.grid(row=1, column=1, sticky="w")
        self.meat = ctk.CTkLabel(r, text="", font=ctk.CTkFont(size=13, weight="bold"), justify="left", anchor="w")
        self.meat.grid(row=2, column=0, columnspan=4, sticky="w", padx=10, pady=(2, 8))
        a = self._card(form, "Primary Part Allocation (Leg + Loin + Shoulder)")
        self.parts = {}
        pr = ctk.CTkFrame(a, fg_color="transparent")
        pr.grid(row=1, column=0, columnspan=4, sticky="w", padx=6)
        for i, k in enumerate(lp.THREE_PARTS):
            ctk.CTkLabel(pr, text=f"{k} (kg)").grid(row=0, column=i, sticky="w", padx=(4, 8))
            e = _entry(pr, width=120)
            e.grid(row=1, column=i, sticky="w", padx=(4, 8))
            self.parts[k] = e
        sm = ctk.CTkFrame(a, fg_color=LIGHT, corner_radius=8)
        sm.grid(row=2, column=0, columnspan=4, sticky="ew", padx=10, pady=(8, 4))
        sm.grid_columnconfigure(1, weight=1)
        self.sum_vals = {}
        for i, (k, lab) in enumerate((("meat", "Primary Meat Weight (kg)"),
                                      ("alloc", "Allocated to Leg + Loin + Shoulder (kg)"),
                                      ("rem", "Remaining / Unallocated (kg)"),
                                      ("base", "Base Meat Cost (Rs./kg)"),
                                      ("acpk", "Primary Part Allocation Cost (Rs./kg)"),
                                      ("adiff", "Cost Difference (Rs./kg)"))):
            ctk.CTkLabel(sm, text=lab).grid(row=i, column=0, sticky="w", padx=10, pady=1)
            v = ctk.CTkLabel(sm, text="—", font=ctk.CTkFont(size=14, weight="bold"), anchor="e")
            v.grid(row=i, column=1, sticky="e", padx=10, pady=1)
            self.sum_vals[k] = v
        self.cost_note = ctk.CTkLabel(sm, text="", text_color="gray", font=ctk.CTkFont(size=11), anchor="w",
                                      justify="left", wraplength=470)
        self.cost_note.grid(row=6, column=0, columnspan=2, sticky="w", padx=10, pady=(0, 4))
        hf = ctk.CTkFrame(a, fg_color="transparent")
        hf.grid(row=3, column=0, columnspan=4, sticky="w", padx=6, pady=(6, 0))
        ctk.CTkLabel(hf, text="Head Amount (kg)", font=ctk.CTkFont(weight="bold")).grid(row=0, column=0, sticky="w",
                                                                                         padx=(4, 8))
        self.parts["Head"] = _entry(hf, width=120, placeholder_text="0.000")
        self.parts["Head"].grid(row=0, column=1, sticky="w")
        ctk.CTkLabel(hf, text="entered by hand — kept separate from the 3-part total", text_color="gray",
                     font=ctk.CTkFont(size=11)).grid(row=0, column=2, sticky="w", padx=8)
        self.head_box = ctk.CTkFrame(a, corner_radius=8, fg_color=LIGHT)
        self.head_box.grid(row=4, column=0, columnspan=4, sticky="ew", padx=10, pady=(6, 8))
        self.head_box.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(self.head_box, text="Head Difference (kg) = Remaining − Head Amount").grid(
            row=0, column=0, sticky="w", padx=10, pady=(4, 0))
        self.head_val = ctk.CTkLabel(self.head_box, text="—", font=ctk.CTkFont(size=15, weight="bold"), anchor="e")
        self.head_val.grid(row=0, column=1, sticky="e", padx=10, pady=(4, 0))
        self.head_lbl = ctk.CTkLabel(self.head_box, text="", anchor="w", justify="left", wraplength=440,
                                     font=ctk.CTkFont(weight="bold"))
        self.head_lbl.grid(row=1, column=0, columnspan=2, sticky="w", padx=10, pady=(0, 6))
        self.alloc = self.head_lbl
        n = self._card(form, "Save")
        self._lab(n, "Notes", 1, 0)
        self.notes = ctk.CTkEntry(n, width=330, placeholder_text="optional")
        self.notes.grid(row=1, column=1, columnspan=3, sticky="w")
        self.post = ctk.CTkCheckBox(n, text="Post purchase (KG × Rate) to Live Supplier Finance", fg_color=ORANGE, hover_color=ORANGE_HOVER)
        self.post.select()
        self.post.grid(row=2, column=0, columnspan=4, sticky="w", padx=10, pady=4)
        bb = ctk.CTkFrame(n, fg_color="transparent")
        bb.grid(row=3, column=0, columnspan=4, sticky="w", padx=10, pady=(2, 10))
        self.save_btn = _btn(bb, "💾 Save Intake → Stock", self.save, width=200, height=34,
                             font=ctk.CTkFont(size=14, weight="bold"))
        self.save_btn.pack(side="left")
        _btn(bb, "New", self.new, width=70, ghost=True).pack(side="left", padx=8)
        right = ctk.CTkFrame(self, fg_color="transparent")
        right.grid(row=0, column=1, sticky="nsew")
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(1, weight=5)
        right.grid_rowconfigure(4, weight=2)
        ctk.CTkLabel(right, text="Step-by-step calculation", font=section_font()).grid(row=0, column=0, sticky="w")
        self.steps = Table(right, [("step", "Step", 270, "w"), ("value", "Value", 115, "e"), ("note", "How", 230, "w")])
        self.steps.grid(row=1, column=0, sticky="nsew", pady=(4, 6))
        _tags(self.steps)
        rb = ctk.CTkFrame(right, fg_color="transparent")
        rb.grid(row=3, column=0, sticky="ew")
        ctk.CTkLabel(rb, text="Recent intakes", font=section_font()).pack(side="left")
        _btn(rb, "🗑 Delete Intake", self.delete, width=130, danger=True).pack(side="right")
        self.recent = Table(right, [("no", "Intake ID", 100, "w"), ("date", "Date", 90, "center"),
                                    ("sup", "Supplier", 110, "w"), ("live", "Live kg", 70, "e"),
                                    ("meat", "Meat kg", 70, "e"), ("cpk", "Base Cost/kg", 90, "e"),
                                    ("acpk", "Alloc. Cost/kg", 95, "e"), ("dif", "Difference", 95, "e")])
        self.recent.grid(row=4, column=0, sticky="nsew", pady=(4, 0))
        self.recent.tree.configure(height=5)
        self.steps.tree.configure(height=22)
        self.recent.tree.bind("<Double-1>", lambda e: self.inspect(), add="+")
        _btn(rb, "🔍 View Steps", self.inspect, width=110, ghost=True).pack(side="right", padx=6)
        self.fields = {"date": self.date, "supplier": self.supplier, "animals": self.animals, "live_kg": self.live_kg,
                       "rate": self.rate, "transport": self.transport, "labor": self.labor, "other": self.other,
                       "removal_pct": self.removal, **{k.lower(): e for k, e in self.parts.items()}}
        for e in [self.animals, self.live_kg, self.rate, self.transport, self.labor, self.other, self.removal,
                  *self.parts.values()]:
            e.bind("<KeyRelease>", lambda ev: self.recalc(), add="+")
        self._job = None
        self._fresh = True

    def refresh(self):
        names = lp.pork_supplier_names()
        self.supplier.configure(values=names or [""])
        if self._fresh:
            self.new()
        self._load_recent()
        self.recalc()

    def new(self):
        self._fresh = False
        self.date.set(lp.default_date())
        for e in [self.animals, self.live_kg, self.rate, self.transport, self.labor, self.other, self.notes,
                  *self.parts.values()]:
            _set(e, "")
        _set(self.removal, f"{lp.get_settings()['pork_removal_pct']:g}")
        self.supplier.set("")
        self.post.select()
        self._sup_changed()

    def _sup_changed(self):
        name = self.supplier.get().strip()
        farms = ldb.farms_for_supplier_name(name)
        self._farms = {ldb.UNSPECIFIED_FARM: None}
        for f in farms:
            self._farms[f["farm_name"] + (f" — {f['location']}" if f["location"] else "")] = f["id"]
        self.farm.configure(values=list(self._farms))
        if self.farm.get() not in self._farms:
            self.farm.set(ldb.UNSPECIFIED_FARM)
        reg = {s["name"].lower() for s in ldb.get_suppliers(include_inactive=True)}
        if not name:
            self.sup_hint.configure(text="choose a Live supplier (Pork / Both) — add new ones in Live Suppliers",
                                    text_color="gray")
        elif name.lower() in reg:
            self.sup_hint.configure(text=f"✓ Live supplier registry · {len(farms)} farm(s)", text_color="gray")
        else:
            self.sup_hint.configure(text="not in the Live Supplier registry — add it in Live Suppliers first",
                                    text_color=LOSS)

    def _values(self):
        h = {k: (w.get() if not isinstance(w, DateEntry) else w.get()) for k, w in self.fields.items()}
        h["farm_id"] = self._farms.get(self.farm.get())
        h["notes"] = self.notes.get()
        return h

    def recalc(self, *_):
        if self._job:
            self.after_cancel(self._job)
        self._job = self.after(120, self._recalc_now)

    def _recalc_now(self):
        self._job = None
        self.no.configure(text=lp.next_intake_no(self.date.get() or None) if len(self.date.get()) == 10 else "")
        try:
            r = lp.preview_intake(self._values())
        except ValidationError:
            self.steps.load([])
            self.purchase.configure(text="—")
            self.direct.configure(text="—")
            self.meat.configure(text="Enter the live weight and rate.")
            for v in self.sum_vals.values():
                v.configure(text="—", text_color=("gray10", "gray90"))
            self.cost_note.configure(text="")
            self.head_val.configure(text="—", text_color=("gray10", "gray90"))
            self.head_lbl.configure(text="")
            self.head_box.configure(fg_color=LIGHT)
            return
        self.purchase.configure(text=f"Rs. {money(r['purchase_cost'])}")
        self.direct.configure(text=f"Rs. {money(r['direct_costs'])}")
        self.meat.configure(text=f"Removed {r['removed_kg']:,.3f} kg  →  Primary Meat Weight {r['meat_kg']:,.3f} kg"
                                 f"\nBase meat cost: Rs. {money(r['base_cpk'])}/kg"
                                 + (f"  (Rs. {money(r['base_cpk_purchase'])}/kg before direct costs)"
                                    if r["direct_costs"] else ""))
        self.sum_vals["meat"].configure(text=f"{r['meat_kg']:,.3f} kg")
        self.sum_vals["alloc"].configure(text=f"{r['allocated_kg']:,.3f} kg")
        self.sum_vals["rem"].configure(text=f"{lp.sgn(r['remaining_kg'])} kg",
                                       text_color=LOSS if r["remaining_kg"] < -0.0005 else ("gray10", "gray90"))
        self.sum_vals["base"].configure(text=f"Rs. {money(r['base_cpk'])}")
        self.sum_vals["acpk"].configure(text=f"Rs. {money(r['alloc_cpk'])}" if r["alloc_cpk"] is not None else "—")
        self.sum_vals["adiff"].configure(text=lp.sgn_rs(r["alloc_diff"]),
                                         text_color=AMBER if (r["alloc_diff"] or 0) > 0.004 else
                                         (OK_GREEN if r["alloc_diff"] is not None else ("gray10", "gray90")))
        self.cost_note.configure(text=lp.alloc_cost_note(r) + ("  ·  stock is still valued at the Base Meat Cost"
                                                                if r["alloc_diff"] is not None else ""))
        self._show_head(r)
        self._load_steps(self.steps, r)

    def _show_head(self, r):
        col = {"zero": (OK_GREEN, ("#E8F5E9", "#1B3A1E")), "pos": (AMBER, ("#FFF3E0", "#3A2C14")),
               "neg": (LOSS, ("#FFEBEE", "#3A1A1A"))}[r["head_kind"]]
        self.head_val.configure(text=f"{lp.sgn(r['head_diff_kg'])} kg", text_color=col[0])
        self.head_lbl.configure(text=r["head_status"], text_color=col[0])
        self.head_box.configure(fg_color=col[1])

    @staticmethod
    def _load_steps(table, r):
        lines = lp.intake_steps(r)
        kind = r["head_kind"]
        table.load(lines, iid_key=lambda i: i, tag_fn=lambda i: (
            ("good" if kind == "zero" else "warn") if lines[i][0] == "Head Difference (kg)" else
            "loss" if lines[i][0].startswith("Remaining") and r["remaining_kg"] < -0.0005 else
            "bold" if lines[i][0].startswith(("=", "Initial", "Primary Meat", "Allocated", "Remaining", "Head",
                                              "Base Meat Cost", "Primary Part", "Cost Difference"))
            else None))

    def save(self):
        try:
            r = lp.preview_intake(self._values())
        except ValidationError as e:
            show_invalid(self.win, "Pork Intake", e, self.fields)
            return
        issues = []
        if r["remaining_kg"] < -0.0005:
            issues.append(f"Leg + Loin + Shoulder ({r['allocated_kg']:,.3f} kg) is MORE than the Primary Meat Weight "
                          f"({r['meat_kg']:,.3f} kg): Remaining {lp.sgn(r['remaining_kg'])} kg.")
        if not r["head_match"]:
            issues.append(f"Head Difference {lp.sgn(r['head_diff_kg'])} kg — {r['head_status']}")
        if issues and not messagebox.askyesno(
                "Check the weights", "\n\n".join(issues) + "\n\nThe weights are saved exactly as entered (nothing is "
                "adjusted):\n" + "\n".join(f"   {k}: {r['parts'][k]:,.3f} kg" for k in (*lp.THREE_PARTS, "Head"))
                + "\n\nSave these weights?", icon="warning", parent=self.win):
            return
        try:
            res = lp.save_intake(self._values(), post_ledger=bool(self.post.get()))
        except ValidationError as e:
            show_invalid(self.win, "Pork Intake", e, self.fields)
            return
        r = res["calc"]
        messagebox.showinfo("Pork Intake", f"{res['intake_no']} saved ✓\n\nPrimary Meat {r['meat_kg']:,.3f} kg at "
                                           f"Rs. {money(r['base_cpk'])}/kg added to stock:\n"
                                           + "\n".join(f"   {k}: {r['parts'][k]:,.3f} kg"
                                                       for k in (*lp.THREE_PARTS, "Head"))
                                           + f"\nHead Difference: {lp.sgn(r['head_diff_kg'])} kg"
                                           + ("\n\nPurchase posted to Supplier Finance." if res["ledger_id"] else ""),
                            parent=self.win)
        self.new()
        self.sec.changed()

    def _load_recent(self):
        rows = list(reversed(lp.get_intakes()))[:60]
        self._rows = {str(r["id"]): r for r in rows}
        self.recent.load([(r["intake_no"], r["intake_date"], r["supplier_name"], f"{r['live_kg']:,.1f}",
                           f"{r['meat_kg']:,.1f}", money(r["base_cpk"]),
                           *(lambda x: (money(x["alloc_cpk"]) if x["alloc_cpk"] is not None else "—",
                                        lp.sgn_rs(x["alloc_diff"]).replace("/kg", "")))(lp.calc_from_row(r)))
                          for r in rows],
                         iid_key=lambda i: str(rows[i]["id"]))

    def inspect(self):
        r = self._rows.get(self.recent.selected() or "")
        if not r:
            messagebox.showinfo("Pork Intake", "Select an intake first.", parent=self.win)
            return
        IntakeDetailDialog(self.win, r)

    def delete(self):
        iid = self.recent.selected()
        r = self._rows.get(iid or "")
        if not r:
            messagebox.showinfo("Pork Intake", "Select an intake first.", parent=self.win)
            return
        if not messagebox.askyesno("Delete Intake", f"Delete {r['intake_no']} ({r['live_kg']:,.1f} kg live)?\nIts Leg, "
                                                    "Shoulder, Loin and Head stock is taken back out"
                                                    + (" and its Supplier Finance purchase line removed."
                                                       if r["ledger_id"] else "."), parent=self.win):
            return
        try:
            lp.delete_intake(r["id"])
        except ValidationError as e:
            show_invalid(self.win, "Delete Intake", e)
            return
        self.sec.changed()


class IntakeDetailDialog(ctk.CTkToplevel):
    """Click-to-inspect a saved intake: its saved step-by-step calculation (snapshot — never recomputed from
    today's settings)."""

    def __init__(self, master, row):
        super().__init__(master)
        r = lp.calc_from_row(dict(row))
        self.title(f"Pork Intake {row['intake_no']}")
        self.transient(master)
        self.geometry(f"800x700+{master.winfo_rootx() + 80}+{max(master.winfo_rooty() - 30, 0)}")
        ctk.CTkLabel(self, text=f"{row['intake_no']} · {row['intake_date']} · {row['supplier_name']}"
                                + (f" · {row['farm_name']}" if row.get("farm_name") else "")
                                + f" · {row['animals']} animal(s)", font=section_font()).pack(anchor="w", padx=14,
                                                                                            pady=(12, 2))
        if r["alloc_method"] == "FOUR_PART":
            ctk.CTkLabel(self, text="Saved before the Leg + Loin + Shoulder / separate Head update — the figures below "
                                    "are worked out from its saved weights.", text_color="gray").pack(anchor="w",
                                                                                                      padx=14)
        t = Table(self, [("step", "Step", 290, "w"), ("value", "Value", 110, "e"), ("note", "How", 320, "w")])
        t.pack(fill="x", padx=14, pady=8)
        t.tree.configure(height=17)
        _tags(t)
        IntakeTab._load_steps(t, r)
        kind = r["head_kind"]
        ctk.CTkLabel(self, text=f"Head Difference {lp.sgn(r['head_diff_kg'])} kg — {r['head_status']}",
                     text_color={"zero": OK_GREEN, "pos": AMBER, "neg": LOSS}[kind], wraplength=720, justify="left",
                     font=ctk.CTkFont(weight="bold")).pack(anchor="w", padx=14)
        _btn(self, "Close", self.destroy, width=90, ghost=True).pack(anchor="e", padx=14, pady=10)
        self.after(150, self.grab_set)


# =========================================================================== #
# ② Stock & Sales (primary parts and cuts) + opening stock / corrections
# =========================================================================== #
class StockTab(_Tab):
    def __init__(self, master, sec):
        super().__init__(master, sec)
        self.grid_columnconfigure((0, 1), weight=1, uniform="s")
        self.grid_rowconfigure(0, weight=3)
        self.grid_rowconfigure(3, weight=1)
        top = ctk.CTkFrame(self, fg_color="transparent")
        top.grid(row=0, column=0, columnspan=2, sticky="nsew")
        top.grid_columnconfigure(0, weight=1)
        top.grid_rowconfigure(1, weight=1)
        ctk.CTkLabel(top, text="Live Pork Stock — cost vs selling price (double-click a Selling Price to change it)",
                     font=section_font()).grid(row=0, column=0, sticky="w")
        self.table = EditableTable(top, [("item", "Item", 110, "w"), ("stage", "Stage", 80, "center"),
                                         ("kg", "On Hand (kg)", 110, "e"), ("cost", "Stock Cost / kg (Rs.)", 150, "e"),
                                         ("sell", "Selling Price / kg (Rs.)", 170, "e"),
                                         ("margin", "Margin / kg (Rs.)", 120, "e"),
                                         ("value", "Stock Value at Cost (Rs.)", 160, "e")],
                                   editable=["sell"], get_value=self._price_text, on_edit=self._price_edit,
                                   on_error=lambda m: messagebox.showwarning("Selling Price", m, parent=self.win),
                                   row_nav=True)
        self.table.grid(row=1, column=0, sticky="nsew", pady=(4, 0))
        self.table.tree.configure(height=8)
        _tags(self.table)
        self.price_warn = ctk.CTkLabel(top, text="", anchor="w", justify="left", wraplength=1100)
        self.price_warn.grid(row=2, column=0, sticky="ew", pady=(4, 0))
        # ---- sale ----
        s = ctk.CTkFrame(self)
        s.grid(row=1, column=0, sticky="nsew", padx=(0, 6), pady=(8, 0))
        ctk.CTkLabel(s, text="💰 Sell from stock", font=section_font()).grid(row=0, column=0, columnspan=4,
                                                                            sticky="w", padx=10, pady=(8, 2))
        self._lab(s, "Item", 1, 0)
        self.s_item = _menu(s, lp.ITEMS, command=lambda v: self._item_picked(), width=120)
        self.s_item.grid(row=1, column=1, sticky="w")
        self._lab(s, "Date", 1, 2)
        self.s_date = DateEntry(s, width=105)
        self.s_date.grid(row=1, column=3, sticky="w", padx=(0, 10))
        self._lab(s, "Buyer *", 2, 0)
        self.s_buyer = ctk.CTkComboBox(s, width=170, values=[""])
        self.s_buyer.grid(row=2, column=1, sticky="w")
        self._lab(s, "kg Sold *", 2, 2)
        self.s_kg = _entry(s, width=100)
        self.s_kg.grid(row=2, column=3, sticky="w")
        self._lab(s, "Selling Price (Rs./kg) *", 3, 0)
        self.s_price = _entry(s, "money", width=110)
        self.s_price.grid(row=3, column=1, sticky="w")
        self.s_prev = ctk.CTkLabel(s, text="", anchor="w", justify="left")
        self.s_prev.grid(row=4, column=0, columnspan=4, sticky="w", padx=10, pady=4)
        _btn(s, "💾 Save Sale", self.save_sale, width=130).grid(row=5, column=0, columnspan=2, sticky="w", padx=10,
                                                               pady=(0, 10))
        for e in (self.s_kg, self.s_price):
            e.bind("<KeyRelease>", lambda ev: self._sale_preview(), add="+")
        # ---- adjustment ----
        a = ctk.CTkFrame(self)
        a.grid(row=1, column=1, sticky="nsew", padx=(6, 0), pady=(8, 0))
        ctk.CTkLabel(a, text="📦 Opening stock / count correction", font=section_font()).grid(
            row=0, column=0, columnspan=4, sticky="w", padx=10, pady=(8, 2))
        self._lab(a, "Item", 1, 0)
        self.a_item = _menu(a, lp.ITEMS, width=120)
        self.a_item.grid(row=1, column=1, sticky="w")
        self._lab(a, "Date", 1, 2)
        self.a_date = DateEntry(a, width=105)
        self.a_date.grid(row=1, column=3, sticky="w", padx=(0, 10))
        self._lab(a, "kg change (+ / −) *", 2, 0)
        self.a_kg = ctk.CTkEntry(a, width=100, justify="right", placeholder_text="+79.6 / −1.2")
        self.a_kg.grid(row=2, column=1, sticky="w")
        self._lab(a, "Cost / kg (for +)", 2, 2)
        self.a_cost = _entry(a, "money", width=100)
        self.a_cost.grid(row=2, column=3, sticky="w")
        self._lab(a, "Reason *", 3, 0)
        self.a_reason = ctk.CTkEntry(a, width=320, placeholder_text="e.g. Opening stock / Count correction")
        self.a_reason.grid(row=3, column=1, columnspan=3, sticky="w")
        ctk.CTkLabel(a, text="+ adds kg at the cost you enter (weighted into the average); − removes kg at the current "
                             "average cost.", text_color="gray", wraplength=480, justify="left",
                     font=ctk.CTkFont(size=11)).grid(row=4, column=0, columnspan=4, sticky="w", padx=10)
        _btn(a, "💾 Save Adjustment", self.save_adj, width=150).grid(row=5, column=0, columnspan=2, sticky="w",
                                                                    padx=10, pady=(4, 10))
        # ---- recent sales ----
        rb = ctk.CTkFrame(self, fg_color="transparent")
        rb.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        ctk.CTkLabel(rb, text="Recent sales", font=section_font()).pack(side="left")
        _btn(rb, "🗑 Delete Sale", self.delete_sale, width=120, danger=True).pack(side="right")
        self.sales = Table(self, [("no", "Sale ID", 115, "w"), ("date", "Date", 90, "center"),
                                  ("item", "Item", 80, "w"), ("buyer", "Buyer", 160, "w"), ("kg", "kg", 80, "e"),
                                  ("price", "Price / kg", 95, "e"), ("rev", "Revenue (Rs.)", 110, "e"),
                                  ("cpk", "Cost / kg", 95, "e"), ("profit", "Profit (Rs.)", 110, "e")])
        self.sales.grid(row=3, column=0, columnspan=2, sticky="nsew", pady=(4, 0))
        self.sales.tree.configure(height=5)
        _tags(self.sales)
        self.s_fields = {"kg": self.s_kg, "price": self.s_price, "buyer": self.s_buyer, "date": self.s_date}
        self.a_fields = {"kg_change": self.a_kg, "unit_cost": self.a_cost, "reason": self.a_reason,
                         "date": self.a_date}
        self._dates_set = False

    def refresh(self):
        if not self._dates_set:
            self._dates_set = True
            self.s_date.set(lp.default_date())
            self.a_date.set(lp.default_date())
        st = lp.get_stock()
        self._stock = {r["item"]: r for r in st}
        rows, tags = [], []
        for r in st:
            has = r["kg"] > lp.KG_EPS
            rows.append((r["item"], "Primary" if r["stage"] == "PRIMARY" else "Cut", f"{r['kg']:,.3f}",
                         money(r["avg_cost"]) if has else "—",
                         money(r["sell_price"]) if r["sell_price"] is not None else "set price",
                         money(r["margin_pk"]) if r["margin_pk"] is not None else "—", money(r["value"])))
            tags.append("loss" if r["margin_pk"] is not None and r["margin_pk"] < 0 else None)
        self.table.load(rows, iid_key=lambda i: st[i]["item"], tag_fn=lambda i: tags[i])
        warn = lp.price_order_warnings({r["item"]: r["sell_price"] for r in st})
        self.price_warn.configure(
            text=("⚠ Price order: " + "; ".join(warn) + " — suggested Head < Loin < Shoulder < Leg (your prices are "
                                                        "kept).") if warn else
            "Suggested price order: Head < Loin < Shoulder < Leg ✓  ·  Stock cost (weighted average) and selling "
            "price are kept separately.", text_color=LOSS if warn else "gray")
        self.s_buyer.configure(values=ldb.destinations() or [""])
        self._item_picked(keep_price=True)
        sales = list(reversed(lp.get_sales()))[:80]
        self._sales = {str(x["id"]): x for x in sales}
        self.sales.load([(x["sale_no"], x["sale_date"], x["item"], x["buyer"], f"{x['kg']:,.3f}", money(x["price"]),
                          money(x["revenue"]), money(x["cost_pk"]), money(x["profit"])) for x in sales],
                        iid_key=lambda i: str(sales[i]["id"]),
                        tag_fn=lambda i: "loss" if sales[i]["profit"] < 0 else None)

    def _price_text(self, iid, key):
        p = self._stock[iid]["sell_price"]
        return "" if p is None else f"{p:.2f}"

    def _price_edit(self, iid, key, text):
        warns = lp.set_sell_price(iid, text)
        self.refresh()
        if warns:
            messagebox.showwarning("Selling Price", f"{iid} price saved.\n\nIt is out of the suggested order "
                                                    "Head < Loin < Shoulder < Leg:\n• " + "\n• ".join(warns)
                                   + "\n\n(Your price is kept — change it again if this was a mistake.)",
                                   parent=self.win)

    def _item_picked(self, keep_price=False):
        it = self._stock.get(self.s_item.get()) if hasattr(self, "_stock") else None
        if it and (not keep_price or not self.s_price.get()):
            _set(self.s_price, f"{it['sell_price']:.2f}" if it["sell_price"] is not None else "")
        self._sale_preview()

    def _sale_preview(self):
        try:
            p = lp.preview_sale(self.s_item.get(), self.s_kg.get(), self.s_price.get())
        except ValidationError:
            p = None
        if not p:
            self.s_prev.configure(text="")
            return
        txt = f"Available {p['available']:,.3f} kg · stock cost Rs. {money(p['cost_pk'])}/kg"
        if p["kg"] and p["revenue"] is not None:
            txt += (f"\nRevenue Rs. {money(p['revenue'])} − cost Rs. {money(p['cost'])} = profit Rs. "
                    f"{money(p['profit'])}")
        over = p["kg"] > p["available"] + lp.KG_EPS
        self.s_prev.configure(text=txt + ("\n⚠ more than the stock on hand" if over else ""),
                              text_color=LOSS if over or (p["profit"] or 0) < 0 else ("gray10", "gray90"))

    def save_sale(self):
        try:
            r = lp.save_sale({"item": self.s_item.get(), "date": self.s_date.get(), "buyer": self.s_buyer.get(),
                              "kg": self.s_kg.get(), "price": self.s_price.get()})
        except ValidationError as e:
            show_invalid(self.win, "Pork Sale", e, self.s_fields)
            return
        messagebox.showinfo("Pork Sale", f"{r['sale_no']} saved ✓  Revenue Rs. {money(r['revenue'])} · profit Rs. "
                                         f"{money(r['profit'])}", parent=self.win)
        _set(self.s_kg, "")
        self.sec.changed()

    def delete_sale(self):
        x = self._sales.get(self.sales.selected() or "")
        if not x:
            messagebox.showinfo("Pork Sale", "Select a sale first.", parent=self.win)
            return
        if not messagebox.askyesno("Delete Sale", f"Delete {x['sale_no']} ({x['kg']:,.3f} kg {x['item']})? The kg "
                                                  "go back into stock.", parent=self.win):
            return
        try:
            lp.delete_sale(x["id"])
        except ValidationError as e:
            show_invalid(self.win, "Delete Sale", e)
            return
        self.sec.changed()

    def save_adj(self):
        try:
            r = lp.save_adjustment({"item": self.a_item.get(), "date": self.a_date.get(), "kg_change": self.a_kg.get(),
                                    "unit_cost": self.a_cost.get(), "reason": self.a_reason.get()})
        except ValidationError as e:
            show_invalid(self.win, "Stock Adjustment", e, self.a_fields)
            return
        messagebox.showinfo("Stock Adjustment", f"{r['adj_no']} saved ✓", parent=self.win)
        for e in (self.a_kg, self.a_cost, self.a_reason):
            _set(e, "")
        self.sec.changed()


# =========================================================================== #
# ③ Cutting a selected part + residual cost engine
# =========================================================================== #
class CuttingTab(_Tab):
    def __init__(self, master, sec):
        super().__init__(master, sec)
        self.grid_columnconfigure(0, weight=0, minsize=520)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        form = ctk.CTkScrollableFrame(self, width=500)
        form.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        f = self._card(form, "Issue a part from stock to cutting")
        self._lab(f, "Source Part *", 1, 0)
        self.source = _seg(f, lp.PRIMARY, command=lambda v: self._src_changed())
        self.source.grid(row=1, column=1, columnspan=3, sticky="w")
        self.avail = ctk.CTkLabel(f, text="", font=ctk.CTkFont(weight="bold"), anchor="w", wraplength=360,
                                  justify="left")
        self.avail.grid(row=2, column=1, columnspan=3, sticky="w")
        self._lab(f, "Date", 3, 0)
        self.date = DateEntry(f, width=110, command=self.recalc)
        self.date.grid(row=3, column=1, sticky="w")
        self._lab(f, "Batch ID", 3, 2)
        self.no = ctk.CTkLabel(f, text="", font=ctk.CTkFont(weight="bold"), text_color=ORANGE)
        self.no.grid(row=3, column=3, sticky="w")
        self._lab(f, "Weight Issued (kg) *", 4, 0)
        self.gross = _entry(f, width=100)
        self.gross.grid(row=4, column=1, sticky="w")
        self._lab(f, "Cutting Expenses (Rs.)", 6, 0)
        self.exp = _entry(f, "money", width=100)
        self.exp.grid(row=6, column=1, sticky="w", pady=(0, 8))
        self.water = ctk.CTkLabel(f, text="", text_color="gray", anchor="w", justify="left", wraplength=470)
        self.water.grid(row=5, column=0, columnspan=4, sticky="w", padx=10, pady=(2, 8))
        o = self._card(form, "Cutting outputs (kg)")
        ctk.CTkLabel(o, text="Saleable", font=ctk.CTkFont(weight="bold"), text_color=OK_GREEN).grid(
            row=1, column=0, sticky="w", padx=10)
        ctk.CTkLabel(o, text="Waste (Rs. 0 credit, not stock)", font=ctk.CTkFont(weight="bold"),
                     text_color=LOSS).grid(row=1, column=2, columnspan=2, sticky="w", padx=10)
        self.outs = {}
        for i, (k, lab) in enumerate((("pcl_kg", "P/C/L (main cut)"), ("nukal_kg", "Nukal"), ("fat_kg", "Fat"))):
            self._lab(o, lab, 2 + i, 0)
            e = _entry(o, width=100)
            e.grid(row=2 + i, column=1, sticky="w")
            self.outs[k] = e
        for i, (k, lab) in enumerate((("return_kg", "Return Mass"), ("pf_kg", "P/F"))):
            self._lab(o, lab, 2 + i, 2)
            e = _entry(o, width=100)
            e.grid(row=2 + i, column=3, sticky="w", padx=(0, 10))
            self.outs[k] = e
        self.tot = ctk.CTkLabel(o, text="", anchor="w")
        self.tot.grid(row=5, column=0, columnspan=4, sticky="w", padx=10, pady=(4, 8))
        rt = self._card(form, "Recovery / selling prices (Rs./kg) — saved with this batch")
        self._lab(rt, "Nukal recovery rate", 1, 0)
        self.nukal_rate = _entry(rt, "money", width=100)
        self.nukal_rate.grid(row=1, column=1, sticky="w")
        self._lab(rt, "Fat recovery rate", 1, 2)
        self.fat_rate = _entry(rt, "money", width=100)
        self.fat_rate.grid(row=1, column=3, sticky="w", padx=(0, 10))
        self._lab(rt, "P/C/L selling price", 2, 0)
        self.pcl_sell = _entry(rt, "money", width=100)
        self.pcl_sell.grid(row=2, column=1, sticky="w", pady=(0, 8))
        ctk.CTkLabel(rt, text="Nukal and Fat enter stock at their recovery rate.", text_color="gray",
                     font=ctk.CTkFont(size=11)).grid(row=2, column=2, columnspan=2, sticky="w", padx=10)
        v = self._card(form, "Variance review & save")
        self.banner = ctk.CTkLabel(v, text="", text_color="white", fg_color=LOSS, corner_radius=6, wraplength=460,
                                   justify="left", anchor="w")
        self.banner.grid(row=1, column=0, columnspan=4, sticky="ew", padx=10, pady=(2, 4))
        self._lab(v, "Explanation / review note", 2, 0)
        self.note = ctk.CTkEntry(v, width=300, placeholder_text="required if variance is outside tolerance")
        self.note.grid(row=2, column=1, columnspan=3, sticky="w")
        self._lab(v, "Notes", 3, 0)
        self.notes = ctk.CTkEntry(v, width=300, placeholder_text="optional")
        self.notes.grid(row=3, column=1, columnspan=3, sticky="w")
        bb = ctk.CTkFrame(v, fg_color="transparent")
        bb.grid(row=4, column=0, columnspan=4, sticky="w", padx=10, pady=(6, 10))
        _btn(bb, "💾 Save Cutting Batch", self.save, width=200, height=34,
             font=ctk.CTkFont(size=14, weight="bold")).pack(side="left")
        _btn(bb, "New", self.new, width=70, ghost=True).pack(side="left", padx=8)
        right = ctk.CTkFrame(self, fg_color="transparent")
        right.grid(row=0, column=1, sticky="nsew")
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(1, weight=5)
        right.grid_rowconfigure(4, weight=2)
        ctk.CTkLabel(right, text="Step-by-step: shrinkage, variance & residual P/C/L cost",
                     font=section_font()).grid(row=0, column=0, sticky="w")
        self.steps = Table(right, [("step", "Step", 280, "w"), ("value", "Value", 95, "e"),
                                   ("note", "How", 250, "w")])
        self.steps.grid(row=1, column=0, sticky="nsew", pady=(4, 4))
        _tags(self.steps)
        self.kpi = ctk.CTkLabel(right, text="", font=ctk.CTkFont(size=14, weight="bold"), anchor="w", justify="left",
                                fg_color=LIGHT, corner_radius=8, wraplength=560)
        self.kpi.grid(row=2, column=0, sticky="ew", ipady=4, ipadx=8)
        rb = ctk.CTkFrame(right, fg_color="transparent")
        rb.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        ctk.CTkLabel(rb, text="Recent cutting batches", font=section_font()).pack(side="left")
        _btn(rb, "🗑 Delete Batch", self.delete, width=120, danger=True).pack(side="right")
        self.recent = Table(right, [("no", "Batch", 100, "w"), ("date", "Date", 90, "center"),
                                    ("src", "Source", 75, "w"), ("gross", "Gross kg", 75, "e"),
                                    ("var", "Unexpl. kg", 80, "e"), ("cpk", "P/C/L Cost/kg", 100, "e")])
        self.recent.grid(row=4, column=0, sticky="nsew", pady=(4, 0))
        self.recent.tree.configure(height=5)
        self.steps.tree.configure(height=22)
        _tags(self.recent)
        self.fields = {"gross_kg": self.gross, "cut_expenses": self.exp, "nukal_rate": self.nukal_rate,
                       "fat_rate": self.fat_rate, "pcl_sell": self.pcl_sell, "variance_note": self.note,
                       "date": self.date, **self.outs}
        for e in [self.gross, self.exp, self.nukal_rate, self.fat_rate, self.pcl_sell, *self.outs.values()]:
            e.bind("<KeyRelease>", lambda ev: self.recalc(), add="+")
        self._job = None
        self._fresh = True

    def refresh(self):
        if self._fresh:
            self.new()
        self._load_recent()
        self._src_changed()

    def new(self):
        self._fresh = False
        s = lp.get_settings()
        self.date.set(lp.default_date())
        for e in [self.gross, self.exp, self.note, self.notes, *self.outs.values()]:
            _set(e, "")
        _set(self.nukal_rate, f"{s['pork_nukal_rate']:.2f}")
        _set(self.fat_rate, f"{s['pork_fat_rate']:.2f}")
        pcl = lp.stock_item("P/C/L")["sell_price"]
        _set(self.pcl_sell, f"{pcl:.2f}" if pcl is not None else "")
        self.recalc()

    def _src_changed(self):
        st = lp.stock_item(self.source.get())
        self.avail.configure(text=f"Available: {st['kg']:,.3f} kg of {st['item']} at stock cost Rs. "
                                  f"{money(st['avg_cost'])}/kg" if st["kg"] > lp.KG_EPS else
                             f"No {st['item']} in stock — record an intake or opening stock first.",
                             text_color=("gray10", "gray90") if st["kg"] > lp.KG_EPS else LOSS)
        self.recalc()

    def _values(self):
        h = {k: w.get() for k, w in self.fields.items()}
        h["source_item"] = self.source.get()
        h["notes"] = self.notes.get()
        return h

    def recalc(self, *_):
        if self._job:
            self.after_cancel(self._job)
        self._job = self.after(120, self._recalc_now)

    def _recalc_now(self):
        self._job = None
        s = lp.get_settings()
        self.water.configure(text=f"Pork Cutting Water-Loss: {s['pork_water_loss_pct']:g}% (Live Settings) — applied "
                                  f"once to the weight issued and saved on this batch · variance tolerance ± "
                                  f"{s['pork_variance_tol_kg']:g} kg")
        d = self.date.get()
        self.no.configure(text=lp.next_cut_no(d) if len(d) == 10 else "")
        try:
            r = lp.preview_cutting(self._values())
        except ValidationError:
            self.steps.load([])
            self.banner.configure(text="")
            self.banner.grid_remove()
            self.kpi.configure(text="Enter the weight issued and the outputs.")
            self.tot.configure(text="")
            return
        self.tot.configure(text=f"Saleable {r['saleable_kg']:,.3f} kg + waste {r['waste_kg']:,.3f} kg = "
                                f"{r['outputs_kg']:,.3f} kg recorded")
        lines, sec = [], None
        for s_, step, val, note in lp.cutting_steps(r):
            if s_ != sec:
                sec = s_
                lines.append(("section", {"Weights": "WEIGHTS & SHRINKAGE", "Cost": "RESIDUAL P/C/L COST",
                                          "Profit": "SELLING PRICE & PROFIT"}.get(s_, s_), "", ""))
            lines.append((None, step, val, note))
        self.steps.load([x[1:] for x in lines], iid_key=lambda i: i, tag_fn=lambda i: (
            "section" if lines[i][0] else "warn" if "⚠" in lines[i][3] else
            "bold" if lines[i][1].startswith(("NET P/C/L", "Total", "=")) else None))
        msgs = []
        if r["gross_kg"] > r["available_kg"] + lp.KG_EPS:
            msgs.append(f"Weight issued ({r['gross_kg']:,.3f} kg) is more than the {r['available_kg']:,.3f} kg "
                        f"of {r['source_item']} in stock.")
        if r["variance_flag"]:
            msgs.append(f"⚠ Unexplained Variance {r['unexplained_kg']:+,.3f} kg: total difference "
                        f"{r['diff_kg']:,.3f} kg − expected water loss {r['water_kg']:,.3f} kg. Enter an "
                        "explanation / review note before saving.")
        if msgs:
            self.banner.configure(text="\n".join(msgs))
            self.banner.grid()
        else:
            self.banner.configure(text="")
            self.banner.grid_remove()
        if r["pcl_cpk"] is not None:
            self.kpi.configure(text=f"Net P/C/L cost: Rs. {money(r['pcl_cpk'])}/kg"
                                    + (f"   ·   selling Rs. {money(r['pcl_sell'])}/kg → profit Rs. "
                                       f"{money(r['pcl_ppk'])}/kg, Rs. {money(r['pcl_profit'])} on "
                                       f"{r['pcl_kg']:,.3f} kg" if r["pcl_profit"] is not None else ""),
                               text_color=LOSS if (r["pcl_profit"] or 0) < 0 else ORANGE)
        else:
            self.kpi.configure(text="Enter the P/C/L output kg to get its cost per kg.", text_color="gray")

    def save(self):
        try:
            r = lp.save_cutting(self._values())
        except ValidationError as e:
            show_invalid(self.win, "Cutting Batch", e, self.fields)
            return
        messagebox.showinfo("Cutting Batch", f"{r['cut_no']} saved ✓\n\n{r['gross_kg']:,.3f} kg {r['source_item']} "
                                             f"issued · P/C/L {r['pcl_kg']:,.3f} kg at Rs. {money(r['pcl_cpk'])}/kg"
                                             f" · Nukal {r['nukal_kg']:,.3f} kg · Fat {r['fat_kg']:,.3f} kg added to "
                                             "stock.", parent=self.win)
        self.new()
        self.sec.changed()

    def _load_recent(self):
        rows = list(reversed(lp.get_cuttings()))[:60]
        self._rows = {str(r["id"]): r for r in rows}
        self.recent.load([(r["cut_no"], r["cut_date"], r["source_item"], f"{r['gross_kg']:,.3f}",
                           f"{r['unexplained_kg']:+,.3f}", money(r["pcl_cpk"])) for r in rows], iid_key=lambda i: str(rows[i]["id"]),
                         tag_fn=lambda i: "warn" if rows[i]["variance_flag"] else None)

    def delete(self):
        r = self._rows.get(self.recent.selected() or "")
        if not r:
            messagebox.showinfo("Cutting Batch", "Select a cutting batch first.", parent=self.win)
            return
        if not messagebox.askyesno("Delete Cutting Batch", f"Delete {r['cut_no']}? {r['gross_kg']:,.3f} kg goes back "
                                                           f"to {r['source_item']} and its P/C/L, Nukal and Fat are "
                                                           "taken out of stock.", parent=self.win):
            return
        try:
            lp.delete_cutting(r["id"])
        except ValidationError as e:
            show_invalid(self.win, "Delete Cutting Batch", e)
            return
        self.sec.changed()


# =========================================================================== #
# ④ Pork History & Reports
# =========================================================================== #
class HistoryTab(_Tab):
    def __init__(self, master, sec):
        super().__init__(master, sec)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)
        fb = ctk.CTkFrame(self)
        fb.grid(row=0, column=0, sticky="ew")
        self.report = _menu(fb, lpr.REPORTS, command=lambda v: self.run(), width=300)
        self.report.pack(side="left", padx=(10, 6), pady=8)
        ctk.CTkLabel(fb, text="From").pack(side="left", padx=(8, 4))
        self.d_from = DateEntry(fb, width=105, command=self.run)
        self.d_from.pack(side="left")
        ctk.CTkLabel(fb, text="To").pack(side="left", padx=(8, 4))
        self.d_to = DateEntry(fb, width=105, command=self.run)
        self.d_to.pack(side="left")
        ctk.CTkLabel(fb, text="Supplier").pack(side="left", padx=(10, 4))
        self.supplier = _menu(fb, ["All"], command=lambda v: self.run(), width=150)
        self.supplier.pack(side="left")
        ctk.CTkLabel(fb, text="Stage").pack(side="left", padx=(10, 4))
        self.stage = _menu(fb, list(lpr.STAGES), command=lambda v: self.run(), width=220)
        self.stage.pack(side="left")
        _btn(fb, "▶ Run", self.run, width=70).pack(side="left", padx=8)
        xb = ctk.CTkFrame(self, fg_color="transparent")
        xb.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        import clean_report
        self.band = clean_report.band(xb)
        self.band.pack(side="left", fill="x", expand=True, ipady=6)
        _btn(xb, "📗 All Pork Reports (.xlsx)", lambda: self.excel(True), width=190).pack(side="right", padx=(6, 0))
        _btn(xb, "📗 This report (.xlsx)", lambda: self.excel(False), width=160).pack(side="right", padx=6)
        _btn(xb, "🗑 Delete selected record", self.delete, width=180, danger=True).pack(side="right")
        self.box = ctk.CTkFrame(self, fg_color="transparent")
        self.box.grid(row=3, column=0, sticky="nsew", pady=(6, 0))
        self.box.grid_columnconfigure(0, weight=1)
        self.box.grid_rowconfigure(0, weight=1)
        self.table = None
        self.summary = clean_report.SummaryBlock(self)
        self.summary.grid(row=4, column=0, sticky="ew", pady=(6, 0))
        self.note = ctk.CTkLabel(self, text="", text_color="gray", wraplength=1150, justify="left", anchor="w")
        self.note.grid(row=5, column=0, sticky="ew", pady=(4, 0))
        self._loaded = False

    def refresh(self):
        names = ["All"] + lp.pork_supplier_names()
        self.supplier.configure(values=names)
        if self.supplier.get() not in names:
            self.supplier.set("All")
        self.run()

    def _args(self):
        out = []
        for w, label in ((self.d_from, "From"), (self.d_to, "To")):
            v = w.get()
            if v:
                from datetime import date as _d
                try:
                    _d.fromisoformat(v)
                except ValueError:
                    raise ValidationError(f"{label} date must be YYYY-MM-DD (or blank).")
            out.append(v or None)
        sup = None if self.supplier.get() == "All" else self.supplier.get()
        return out[0], out[1], sup, lpr.STAGES[self.stage.get()]

    def run(self):
        try:
            args = self._args()
        except ValidationError as e:
            show_invalid(self.win, "Pork Reports", e)
            return
        res = lpr.build(self.report.get(), *args)
        self.res = res
        if self.table is not None:
            self.table.destroy()
        cols = res["columns"]
        self.table = Table(self.box, [(k, h, max(w, int(len(h) * 7.5) + 18), "w" if kind in ("text", "date") else "e")
                                      for k, h, kind, w in cols], shrink=False)
        self.table.grid(row=0, column=0, sticky="nsew")
        hs = ctk.CTkScrollbar(self.table, orientation="horizontal", command=self.table.tree.xview)
        self.table.tree.configure(xscrollcommand=hs.set)
        hs.grid(row=1, column=0, sticky="ew")
        _tags(self.table)
        rows = res["rows"]
        if res["title"] == lpr.REPORTS[0]:
            self.table.tree.bind("<Double-1>", lambda e: self._inspect_intake(), add="+")
        tag = res.get("row_tag") or (lambda r: "total" if r.get("_total") else None)
        self.table.load([[lpr.fmt(r.get(k), kind) for k, _, kind, _ in cols] for r in rows], iid_key=lambda i: i,
                        tag_fn=lambda i: tag(rows[i]))
        self.band.configure(text=f"  {res['title']}  ·  {res.get('subtitle') or ''}")
        self.summary.show(res.get("summary"), lpr.fmt)
        self.note.configure(text=res.get("note") or "")

    def _inspect_intake(self):
        iid = self.table.selected()
        if iid in (None, ""):
            return
        r = self.res["rows"][int(iid)]
        if not r.get("_total"):
            IntakeDetailDialog(self.win, r)

    def _selected_record(self):
        if not self.table:
            return None
        iid = self.table.selected()
        if iid in (None, ""):
            return None
        r = self.res["rows"][int(iid)]
        if r.get("_total"):
            return None
        name = self.res["title"]
        if name == lpr.REPORTS[0]:
            return "intake", r["id"], r["intake_no"]
        if name == lpr.REPORTS[2]:
            return "cutting", r["id"], r["cut_no"]
        if name == lpr.REPORTS[3]:
            return "sale", r["id"], r["sale_no"]
        if name == lpr.REPORTS[4]:
            return r["ref_type"], r["ref_id"], r["ref_no"]
        return None

    def delete(self):
        rec = self._selected_record()
        if not rec:
            messagebox.showinfo("Pork Reports", "Select an intake, cutting batch, sale or stock movement row first "
                                                "(in the Intake, Cutting, Sales or Movements report).",
                                parent=self.win)
            return
        kind, rid, no = rec
        if not messagebox.askyesno("Delete record", f"Delete {no}? Its stock movements are reversed exactly (only "
                                                    "allowed while it is the latest record of each item).",
                                   parent=self.win):
            return
        fn = {"intake": lp.delete_intake, "cutting": lp.delete_cutting, "sale": lp.delete_sale,
              "adjust": lp.delete_adjustment}[kind]
        try:
            fn(rid)
        except ValidationError as e:
            show_invalid(self.win, "Delete record", e)
            return
        self.sec.changed()

    def excel(self, all_reports):
        try:
            args = self._args()
            names = list(lpr.REPORTS) if all_reports else [self.report.get()]
            path = lpr.export(names, *args)
        except ValidationError as e:
            show_invalid(self.win, "Pork Reports", e)
            return
        except Exception as e:                     # noqa: BLE001
            messagebox.showwarning("Pork Reports", f"Couldn't export:\n{e}", parent=self.win)
            return
        _open_file(self.win, path, "workbook")


# =========================================================================== #
# Live Settings › Pork Processing (card used by live_window.SettingsPanel)
# =========================================================================== #
class PorkSettingsCard(ctk.CTkFrame):
    def __init__(self, master, win):
        super().__init__(master)
        self.win = win
        lp.init()
        ctk.CTkLabel(self, text="🐖 Pork Processing (intake & cutting) — saved on each new record",
                     font=section_font()).grid(row=0, column=0, columnspan=12, sticky="w", padx=12, pady=(8, 4))
        self.e = {}
        for i, (k, lab, w) in enumerate((("removal", "Removal %", 60), ("water", "Pork Cutting Water-Loss (%)", 60),
                                         ("tol", "Variance tolerance ± kg", 60), ("nukal", "Nukal Rs./kg", 70),
                                         ("fat", "Fat Rs./kg", 70))):
            ctk.CTkLabel(self, text=lab).grid(row=1, column=i * 2, sticky="e", padx=(12, 4), pady=(0, 10))
            e = add_input_rule(ctk.CTkEntry(self, width=w, justify="right"), "money")
            e.grid(row=1, column=i * 2 + 1, sticky="w", pady=(0, 10))
            self.e[k] = e
        _btn(self, "💾 Save Pork Settings", self.save, width=150).grid(row=1, column=10, padx=12, pady=(0, 10))
        self.check = ctk.CTkLabel(self, text="", anchor="w", font=ctk.CTkFont(size=11))
        self.check.grid(row=2, column=0, columnspan=12, sticky="w", padx=12, pady=(0, 8))

    def refresh(self):
        s = lp.get_settings()
        for k, key in (("removal", "pork_removal_pct"), ("water", "pork_water_loss_pct"),
                       ("tol", "pork_variance_tol_kg"), ("nukal", "pork_nukal_rate"), ("fat", "pork_fat_rate")):
            _set(self.e[k], f"{s[key]:g}")
        checks = lp.verify_examples()
        bad = [c for c in checks if not c[3]]
        self.check.configure(text=(f"Built-in check: the 100 kg @ Rs. 1,750 intake and the 79.6 kg Shoulder cutting "
                                   f"examples — {len(checks) - len(bad)}/{len(checks)} figures match ✓")
                             if not bad else "Built-in check FAILED: " + "; ".join(c[0] for c in bad),
                             text_color="gray" if not bad else LOSS)

    def save(self):
        try:
            lp.save_settings(self.e["removal"].get(), self.e["water"].get(), self.e["tol"].get(),
                             self.e["nukal"].get(), self.e["fat"].get())
        except ValidationError as e:
            show_invalid(self.win, "Pork settings", e, self.e)
            return
        messagebox.showinfo("Pork settings", "Saved ✓ — used for NEW intakes and cutting batches. Saved records keep "
                                             "the % and rates they were made with.", parent=self.win)
