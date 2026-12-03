"""Farm Management — its own window, completely standalone.

Opened only from the single 'Farm ↗' button in the main sidebar. It uses only the `farm_*` tables (farm_db.py), never
touches company data and never refreshes / notifies any other screen.

Sections (left sidebar inside this window):
  Home · Batches · Daily Flock & Weight (+ FCR Tracking) · Bird Sales · Booster · Farm Costs & Balance ·
  Worker Pay Sheets · Farm Reports · Farm Settings (FCR Worker Payment Rates)
Batch worker pay sheets are farm records only — they are posted to Farm Costs as 'Labor / Wages', never to the
company Staff & Payroll.
The Farm Costs & Balance ledger is an internal farm ledger — it is never posted to the company Finance module.
"""
from datetime import date, timedelta
from tkinter import messagebox
import customtkinter as ctk

import farm_db as fdb
import farm_reports as frep
from database import ValidationError
from ui_common import Table, EditableTable, DateEntry, title_font, section_font, money, stat_card, style_treeview, \
    add_input_rule, show_invalid, DANGER, DANGER_HOVER

GREEN = "#2E7D32"
GREEN_HOVER = "#1B5E20"
GREEN_LIGHT = ("#E8F5E9", "#1F3322")
ADJ_COLOUR = "#E65100"
SALE_COLOUR = "#1565C0"

SECTIONS = ("Home", "Batches", "Daily Flock & Weight", "Bird Sales / Harvests", "Booster", "Farm Costs & Balance",
            "Worker Pay Sheets", "Farm Reports", "Farm Settings")
ICONS = {"Home": "🏠", "Batches": "🐣", "Daily Flock & Weight": "📒", "Bird Sales / Harvests": "🐔", "Booster": "💉",
         "Farm Costs & Balance": "💰", "Worker Pay Sheets": "👷", "Farm Reports": "📊", "Farm Settings": "⚙"}


def _btn(master, text, cmd, width=120, danger=False, ghost=False, **kw):
    if ghost:
        return ctk.CTkButton(master, text=text, width=width, command=cmd, fg_color="transparent", border_width=1,
                             text_color=("gray20", "gray80"), **kw)
    return ctk.CTkButton(master, text=text, width=width, command=cmd, fg_color=DANGER if danger else GREEN,
                         hover_color=DANGER_HOVER if danger else GREEN_HOVER, **kw)


def _set(entry, value):
    if entry.get():
        entry.delete(0, "end")
    if value not in (None, ""):
        entry.insert(0, str(value))


def _empty_state(master, icon, title, text, button=None, command=None):
    f = ctk.CTkFrame(master, fg_color=GREEN_LIGHT, corner_radius=12)
    ctk.CTkLabel(f, text=icon, font=ctk.CTkFont(size=40)).pack(pady=(26, 4))
    ctk.CTkLabel(f, text=title, font=ctk.CTkFont(size=17, weight="bold")).pack()
    ctk.CTkLabel(f, text=text, text_color="gray", justify="center", wraplength=560).pack(padx=30, pady=(4, 12))
    if button:
        _btn(f, button, command, width=200).pack(pady=(0, 26))
    else:
        ctk.CTkFrame(f, height=14, fg_color="transparent").pack()
    return f


# =========================================================================== #
# Window
# =========================================================================== #
class FarmWindow(ctk.CTkToplevel):
    def __init__(self, master):
        super().__init__(master)
        fdb.init()                                    # creates the farm_* tables on first open (nothing else)
        self.title("Dinith Farm — Farm Management")
        self.geometry("1280x780")
        self.minsize(1120, 660)
        self.after(0, self._maximise)
        style_treeview()
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(1, weight=1)

        top = ctk.CTkFrame(self, fg_color=GREEN, corner_radius=0, height=58)
        top.grid(row=0, column=0, columnspan=2, sticky="ew")
        top.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(top, text="Farm Management", text_color="white",
                     font=ctk.CTkFont(size=22, weight="bold")).grid(row=0, column=0, padx=20, pady=10)
        ctk.CTkLabel(top, text="Standalone farm records — kept separate from the company accounts",
                     text_color="#C8E6C9").grid(row=0, column=1, sticky="w")
        self.head_right = ctk.CTkLabel(top, text="", text_color="white", font=ctk.CTkFont(size=15, weight="bold"))
        self.head_right.grid(row=0, column=2, padx=20)

        nav = ctk.CTkFrame(self, width=220, corner_radius=0)
        nav.grid(row=1, column=0, sticky="ns")
        nav.grid_propagate(False)
        nav.grid_columnconfigure(0, weight=1)
        self.nav_buttons = {}
        for i, name in enumerate(SECTIONS):
            b = ctk.CTkButton(nav, text=f"{ICONS[name]}  {name}", anchor="w", height=40, corner_radius=8,
                              fg_color="transparent", text_color=("gray15", "gray90"), hover_color=GREEN_LIGHT,
                              font=ctk.CTkFont(size=14), command=lambda n=name: self.show(n))
            b.grid(row=i, column=0, sticky="ew", padx=10, pady=(14 if i == 0 else 3, 3))
            self.nav_buttons[name] = b

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.grid(row=1, column=1, sticky="nsew", padx=14, pady=12)
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(0, weight=1)
        self.panels = {
            "Home": HomePanel(body, self),
            "Batches": BatchesPanel(body, self),
            "Daily Flock & Weight": FlockPanel(body, self),
            "Bird Sales / Harvests": SalesPanel(body, self),
            "Booster": BoosterPanel(body, self),
            "Farm Costs & Balance": CostsPanel(body, self),
            "Worker Pay Sheets": PayPanel(body, self),
            "Farm Reports": ReportsPanel(body, self),
            "Farm Settings": SettingsPanel(body, self),
        }
        for p in self.panels.values():
            p.grid(row=0, column=0, sticky="nsew")
        self.current = None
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
            b.configure(fg_color=GREEN if on else "transparent", text_color="white" if on else ("gray15", "gray90"),
                        hover_color=GREEN_HOVER if on else GREEN_LIGHT)
        p = self.panels[name]
        p.tkraise()
        p.refresh()

    def open_ledger(self, batch_id):
        self.panels["Daily Flock & Weight"].select_batch(batch_id)
        self.show("Daily Flock & Weight")

    def open_sale(self, batch_id=None, sale_id=None):
        """'Record Bird Sale' (batch preselected) or open an existing sale for editing."""
        p = self.panels["Bird Sales / Harvests"]
        p.preset(batch_id, sale_id)
        self.show("Bird Sales / Harvests")

    def ask_complete(self, res):
        """After a sale: offer to mark the batch Completed when no live birds are left, then to make the
        Batch Worker Pay Sheet (if the batch has none yet)."""
        if res.get("live_after") != 0:
            return
        if res.get("batch_status") == "Active":
            if messagebox.askyesno("Batch sold out", f"All birds in {res['batch_code']} have been sold.\n\n"
                                                     "Mark batch as Completed?", parent=self):
                fdb.set_batch_status(res["batch_id"], "Completed")
                self.data_changed()
        if not fdb.get_pay_sheets(res["batch_id"]) and messagebox.askyesno(
                "Batch Worker Pay Sheet", f"{res['batch_code']}: every bird is sold.\n\nGenerate the Batch Worker "
                                          "Pay Sheet now?", parent=self):
            self.open_pay_sheet(res["batch_id"])

    def open_pay_sheet(self, batch_id):
        """'Generate Batch Worker Pay Sheet' for a batch (from Batches, the sold-out prompt or Worker Pay Sheets)."""
        PaySheetDialog(self, batch_id, on_done=self.data_changed)

    def open_batch(self, batch_id=None):
        self.show("Batches")
        self.panels["Batches"].load_batch(batch_id)

    def refresh_all(self):
        active = fdb.get_batches("Active")
        self.head_right.configure(text=f"{len(active)} active batch{'es' if len(active) != 1 else ''} · "
                                       f"{sum(b['live_count'] for b in active):,} live birds")
        if self.current:
            self.panels[self.current].refresh()

    def data_changed(self):
        """A Farm save: refresh the Farm screens only (nothing outside this window is touched)."""
        for p in self.panels.values():
            p.stale = True
        self.refresh_all()


class _Panel(ctk.CTkFrame):
    def __init__(self, master, win):
        super().__init__(master, fg_color="transparent")
        self.win = win
        self.stale = True

    def refresh(self):
        pass


# =========================================================================== #
# Home
# =========================================================================== #
class HomePanel(_Panel):
    def __init__(self, master, win):
        super().__init__(master, win)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew")
        head.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(head, text="Farm Home", font=title_font()).grid(row=0, column=0, sticky="w")
        _btn(head, "➕ New Batch", lambda: self.win.open_batch(None), width=140).grid(row=0, column=1, padx=4)
        _btn(head, "📒 Daily Ledger", lambda: self.win.show("Daily Flock & Weight"), width=140).grid(row=0, column=2)

        cards = ctk.CTkFrame(self, fg_color="transparent")
        cards.grid(row=1, column=0, sticky="ew", pady=(10, 10))
        self.stats = {}
        for i, t in enumerate(("Active Batches", "Live Birds (Active)", "Losses (Active)", "Completed Batches")):
            cards.grid_columnconfigure(i, weight=1)
            f, v = stat_card(cards, t)
            f.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 8, 0))
            self.stats[t] = v
        self.area = ctk.CTkScrollableFrame(self, label_text="Active batches", label_font=section_font())
        self.area.grid(row=2, column=0, sticky="nsew")
        for c in range(3):
            self.area.grid_columnconfigure(c, weight=1, uniform="card")

    def refresh(self):
        self.win.head_right.configure(text="")
        allb = fdb.get_batches()
        active = [b for b in allb if b["status"] == "Active"]
        self.stats["Active Batches"].configure(text=f"{len(active)}")
        self.stats["Live Birds (Active)"].configure(text=f"{sum(b['live_count'] for b in active):,}")
        self.stats["Losses (Active)"].configure(text=f"{sum(b['losses'] for b in active):,}")
        self.stats["Completed Batches"].configure(text=f"{len(allb) - len(active)}")
        self.win.head_right.configure(text=f"{len(active)} active batch{'es' if len(active) != 1 else ''} · "
                                           f"{sum(b['live_count'] for b in active):,} live birds")
        for w in self.area.winfo_children():
            w.destroy()
        if not allb:
            _empty_state(self.area, "🐣", "No batches yet",
                         "Create your first batch (placement date and starting chick count) to start the daily "
                         "chick-count book.", "➕ Create first batch",
                         lambda: self.win.open_batch(None)).grid(row=0, column=0, columnspan=3, sticky="ew", pady=20)
            return
        if not active:
            _empty_state(self.area, "✅", "No active batches",
                         "All batches are Completed. Start a new batch when the next chicks are placed.",
                         "➕ New Batch", lambda: self.win.open_batch(None)).grid(row=0, column=0, columnspan=3,
                                                                                sticky="ew", pady=20)
            return
        for i, b in enumerate(active):
            self._card(b).grid(row=i // 3, column=i % 3, sticky="nsew", padx=6, pady=6)

    def _card(self, b):
        f = ctk.CTkFrame(self.area, corner_radius=12, border_width=2, border_color=GREEN)
        f.grid_columnconfigure((0, 1), weight=1)
        ctk.CTkLabel(f, text=b["batch_code"], font=ctk.CTkFont(size=18, weight="bold"),
                     text_color=GREEN).grid(row=0, column=0, sticky="w", padx=14, pady=(10, 0))
        ctk.CTkLabel(f, text=f"Day {b['age_day']}", font=ctk.CTkFont(size=18, weight="bold")).grid(
            row=0, column=1, sticky="e", padx=14, pady=(10, 0))
        sub = f"Placed {b['placement_date']}" + (f" · {b['breed']}" if b["breed"] else "")
        ctk.CTkLabel(f, text=sub, text_color="gray").grid(row=1, column=0, columnspan=2, sticky="w", padx=14)
        rows = (("Starting chicks", f"{b['start_count']:,}"),
                ("Current live count", f"{b['live_count']:,}"),
                ("Deaths / mortality", f"{b['deaths']:,}  ({b['mortality_pct']:.2f}%)"),
                ("Birds sold", f"{b['birds_sold']:,}" + (f"  (due Rs. {money(b['sales_due'])})"
                                                         if b["sales_due"] > 0 else "")),
                ("Latest avg weight", b["weight_text"] + (f"  ({b['weight_date']})" if b["weight_date"] else "")),
                ("Farm-recorded costs", f"Rs. {money(b['total_costs'])}"))
        for j, (k, v) in enumerate(rows, start=2):
            ctk.CTkLabel(f, text=k).grid(row=j, column=0, sticky="w", padx=14)
            ctk.CTkLabel(f, text=v, font=ctk.CTkFont(weight="bold")).grid(row=j, column=1, sticky="e", padx=14)
        note = ("No daily entries yet — open the ledger to record Day 1." if not b["flock_entries"]
                else f"Last ledger entry: {b['last_entry']} (Day {b['last_day_no']})")
        ctk.CTkLabel(f, text=note, text_color="gray", wraplength=300).grid(row=8, column=0, columnspan=2,
                                                                            sticky="w", padx=14, pady=(4, 0))
        bar = ctk.CTkFrame(f, fg_color="transparent")
        bar.grid(row=9, column=0, columnspan=2, sticky="ew", padx=10, pady=10)
        _btn(bar, "📒 Open Ledger", lambda: self.win.open_ledger(b["id"]), width=130).pack(side="left", padx=4)
        _btn(bar, "Edit Batch", lambda: self.win.open_batch(b["id"]), width=100, ghost=True).pack(side="left")
        _btn(bar, "🐔 Sale", lambda: self.win.open_sale(b["id"]), width=80, ghost=True).pack(side="left", padx=4)
        return f


# =========================================================================== #
# Batches
# =========================================================================== #
class BatchesPanel(_Panel):
    def __init__(self, master, win):
        super().__init__(master, win)
        self.batch_id = None
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(1, weight=1)
        ctk.CTkLabel(self, text="Batches", font=title_font()).grid(row=0, column=0, columnspan=2, sticky="w")

        form = ctk.CTkFrame(self, width=330)
        form.grid(row=1, column=0, sticky="nsw", padx=(0, 12), pady=(8, 0))
        form.grid_columnconfigure(1, weight=1)
        self.form_title = ctk.CTkLabel(form, text="New Batch", font=section_font())
        self.form_title.grid(row=0, column=0, columnspan=2, sticky="w", padx=12, pady=(10, 6))
        r = 1

        def lab(text):
            nonlocal r
            ctk.CTkLabel(form, text=text).grid(row=r, column=0, sticky="nw", padx=(12, 6), pady=4)

        lab("Batch Code / ID *")
        self.code = ctk.CTkEntry(form, width=190, placeholder_text="BATCH-001")
        self.code.grid(row=r, column=1, sticky="w", padx=(0, 12), pady=4); r += 1
        lab("Placement Date *")
        self.placed = DateEntry(form, width=150)
        self.placed.grid(row=r, column=1, sticky="w", padx=(0, 12), pady=4); r += 1
        lab("Starting Chick Count *")
        self.start = ctk.CTkEntry(form, width=190, placeholder_text="e.g. 2000")
        add_input_rule(self.start, "int")
        self.start.grid(row=r, column=1, sticky="w", padx=(0, 12), pady=4); r += 1
        lab("Breed (optional)")
        self.breed = ctk.CTkEntry(form, width=190, placeholder_text="e.g. Cobb 500")
        self.breed.grid(row=r, column=1, sticky="w", padx=(0, 12), pady=4); r += 1
        lab("Source Notes")
        self.source = ctk.CTkEntry(form, width=190, placeholder_text="hatchery / supplier of chicks")
        self.source.grid(row=r, column=1, sticky="w", padx=(0, 12), pady=4); r += 1
        lab("Comments")
        self.comments = ctk.CTkTextbox(form, width=190, height=70)
        self.comments.grid(row=r, column=1, sticky="w", padx=(0, 12), pady=4); r += 1
        lab("Status")
        self.status = ctk.CTkSegmentedButton(form, values=list(fdb.STATUSES), selected_color=GREEN,
                                             selected_hover_color=GREEN_HOVER)
        self.status.set("Active")
        self.status.grid(row=r, column=1, sticky="w", padx=(0, 12), pady=4); r += 1
        bar = ctk.CTkFrame(form, fg_color="transparent")
        bar.grid(row=r, column=0, columnspan=2, sticky="ew", padx=12, pady=(12, 4)); r += 1
        _btn(bar, "💾 Save Batch", self.save, width=130).pack(side="left")
        _btn(bar, "New", lambda: self.load_batch(None), width=70, ghost=True).pack(side="left", padx=6)
        self.del_btn = _btn(bar, "Delete", self.delete, width=80, danger=True)
        self.del_btn.pack(side="left")
        self.info = ctk.CTkLabel(form, text="", text_color="gray", justify="left", wraplength=300)
        self.info.grid(row=r, column=0, columnspan=2, sticky="w", padx=12, pady=(6, 12))
        self.fields = {"code": self.code, "placement": self.placed, "start": self.start}

        right = ctk.CTkFrame(self, fg_color="transparent")
        right.grid(row=1, column=1, sticky="nsew", pady=(8, 0))
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(1, weight=1)
        fb = ctk.CTkFrame(right, fg_color="transparent")
        fb.grid(row=0, column=0, sticky="ew")
        ctk.CTkLabel(fb, text="Batch overview", font=section_font()).pack(side="left")
        self.filter = ctk.CTkSegmentedButton(fb, values=["All", "Active", "Completed"], selected_color=GREEN,
                                             selected_hover_color=GREEN_HOVER, command=lambda v: self.refresh())
        self.filter.set("All")
        self.filter.pack(side="right")
        self.table = Table(right, [("code", "Batch", 95, "w"), ("placed", "Placed", 90, "center"),
                                   ("status", "Status", 80, "center"), ("start", "Start", 65, "e"),
                                   ("live", "Live Now", 75, "e"), ("loss", "Losses", 66, "e"),
                                   ("weight", "Avg Weight", 98, "e"), ("age", "Age", 70, "center"),
                                   ("cost", "Costs (Rs.)", 90, "e"), ("breed", "Breed / Notes", 120, "w")])
        self.table.grid(row=1, column=0, sticky="nsew", pady=(6, 0))
        self.table.tree.bind("<<TreeviewSelect>>", lambda e: self._picked())
        self.table.tree.bind("<Double-1>", lambda e: self._open_ledger())
        self.empty = _empty_state(right, "🐣", "No batches yet",
                                  "Fill in the form on the left (Batch Code, Placement Date and Starting Chick "
                                  "Count) and press Save Batch.")
        hint = ctk.CTkFrame(right, fg_color="transparent")
        hint.grid(row=2, column=0, sticky="ew", pady=(6, 0))
        ctk.CTkLabel(hint, text="Double-click a batch to open its daily ledger.", text_color="gray").pack(side="left")
        _btn(hint, "📒 Open Ledger", self._open_ledger, width=130).pack(side="right")
        _btn(hint, "🧾 Generate Batch Worker Pay Sheet", self._pay_sheet, width=250).pack(side="right", padx=6)
        _btn(hint, "👷 Assign Worker(s)", self._workers, width=150, ghost=True).pack(side="right")
        _btn(hint, "🐔 Record Bird Sale", lambda: self.win.open_sale(int(self.table.selected())
                                                                     if self.table.selected() else None),
             width=150).pack(side="right", padx=6)
        self.load_batch(None)

    def refresh(self):
        f = self.filter.get()
        rows = fdb.get_batches(None if f == "All" else f)
        self._rows = {str(b["id"]): b for b in rows}
        self.table.load([(b["batch_code"], b["placement_date"], b["status"], f"{b['start_count']:,}",
                          f"{b['live_count']:,}", f"{b['losses']:,}", b["weight_text"],
                          f"Day {b['age_day']}", money(b["total_costs"]),
                          " · ".join(x for x in (b["breed"], b["source_notes"]) if x)) for b in rows],
                        iid_key=lambda i: rows[i]["id"],
                        tag_fn=lambda i: "alert" if rows[i]["losses"] < 0 else None)
        if rows:
            self.empty.grid_forget()
        else:
            if f != "All":
                self.empty.winfo_children()[1].configure(text=f"No {f.lower()} batches")
            else:
                self.empty.winfo_children()[1].configure(text="No batches yet")
            self.empty.grid(row=1, column=0, sticky="new", pady=(6, 0))
        if self.batch_id and str(self.batch_id) in self._rows:
            self.table.tree.selection_set(str(self.batch_id))
            self._show_info(self._rows[str(self.batch_id)])

    def _picked(self):
        iid = self.table.selected()
        if iid and (not self.batch_id or str(self.batch_id) != iid):
            self.load_batch(int(iid))

    def _open_ledger(self):
        iid = self.table.selected()
        if not iid:
            messagebox.showinfo("Open Ledger", "Select a batch first.", parent=self.win)
            return
        self.win.open_ledger(int(iid))

    def _workers(self):
        iid = self.table.selected() or (str(self.batch_id) if self.batch_id else None)
        if not iid:
            messagebox.showinfo("Assign Worker(s)", "Select a batch first.", parent=self.win)
            return
        WorkersDialog(self.win, int(iid), on_done=self.win.data_changed)

    def _pay_sheet(self):
        iid = self.table.selected() or (str(self.batch_id) if self.batch_id else None)
        if not iid:
            messagebox.showinfo("Batch Worker Pay Sheet", "Select a batch first.", parent=self.win)
            return
        sheets = fdb.get_pay_sheets(int(iid))
        if sheets:
            messagebox.showinfo("Batch Worker Pay Sheet", f"This batch already has pay sheet {sheets[0]['pay_no']} "
                                "(Rs. " + money(sheets[0]["total_amount"]) + "). Open Worker Pay Sheets to print, "
                                "export or cancel it.", parent=self.win)
            self.win.show("Worker Pay Sheets")
            return
        self.win.open_pay_sheet(int(iid))

    def load_batch(self, batch_id):
        b = fdb.get_batch(batch_id) if batch_id else None
        self.batch_id = b["id"] if b else None
        self.form_title.configure(text=f"Edit {b['batch_code']}" if b else "New Batch")
        _set(self.code, b["batch_code"] if b else fdb.next_batch_code())
        self.placed.set(b["placement_date"] if b else date.today().isoformat())
        _set(self.start, b["start_count"] if b else "")
        _set(self.breed, b["breed"] if b else "")
        _set(self.source, b["source_notes"] if b else "")
        self.comments.delete("1.0", "end")
        if b and b["comments"]:
            self.comments.insert("1.0", b["comments"])
        self.status.set(b["status"] if b else "Active")
        self.del_btn.configure(state="normal" if b else "disabled")
        if b:
            self._show_info(b)
            if self.table.tree.exists(str(b["id"])):
                self.table.tree.selection_set(str(b["id"]))
        else:
            self.info.configure(text="New batch: the daily ledger starts from the Starting Chick Count.")
            self.table.tree.selection_remove(self.table.tree.selection())

    def _show_info(self, b):
        parts = [f"{b['batch_code']} · Day {b['age_day']} · {b['live_count']:,} live of {b['start_count']:,}"]
        parts.append("Daily ledger: " + (f"{b['flock_entries']} line(s), last {b['last_entry']}"
                                         if b["flock_entries"] else "no entries yet"))
        parts.append("Bird sales: " + (f"{b['birds_sold']:,} birds in {b['sales_count']} sale(s) · billed Rs. "
                                       f"{money(b['sales_value'])} · collected Rs. {money(b['sales_paid'])} · due "
                                       f"Rs. {money(b['sales_due'])}" if b["sales_count"] else "none yet"))
        parts.append(f"Deaths {b['deaths']:,} · mortality {b['mortality_pct']:.2f}% of starting chicks")
        if b["sales_count"]:
            parts.append(f"Direct net so far: Rs. {money(b['sales_value'] - b['total_costs'])} (sales billed − batch "
                         "costs)")
        parts.append("Booster: " + (f"{b['booster_entries']} record(s)" if b["booster_entries"] else "no records yet"))
        parts.append("Farm costs: " + (f"{b['cost_entries']} entr(ies), Rs. {money(b['total_costs'])}"
                                       if b["cost_entries"] else "none recorded yet (Rs. 0.00)"))
        ws = fdb.get_workers(b["id"])
        parts.append("Worker(s): " + (", ".join(f"{w['worker_name']} {w['share_pct']:g}%" for w in ws)
                                      if ws else "not assigned yet (👷 Assign Worker(s))"))
        ps = fdb.get_pay_sheets(b["id"])
        if ps:
            parts.append(f"Worker pay sheet {ps[0]['pay_no']}: FCR {ps[0]['final_fcr']:.2f} · Rs. "
                         f"{money(ps[0]['total_amount'])} (in Farm Costs as Labor / Wages)")
        if b["status"] == "Completed" and b["completed_date"]:
            parts.append(f"Completed on {b['completed_date']}")
        parts.append("Placement Date and Starting Chick Count can be changed at any time — Day # and every running "
                     "balance are recalculated.")
        self.info.configure(text="\n".join(parts))

    def save(self):
        try:
            bid = fdb.save_batch(self.batch_id, self.code.get(), self.placed.get(), self.start.get(),
                                 self.breed.get(), self.source.get(), self.comments.get("1.0", "end").strip(),
                                 self.status.get())
        except ValidationError as e:
            show_invalid(self.win, "Batch", e, self.fields)
            return
        new = self.batch_id is None
        self.batch_id = bid
        self.win.data_changed()
        self.load_batch(bid)
        if new and messagebox.askyesno("Batch saved", f"{self.code.get()} saved.\n\nOpen its daily ledger now?",
                                       parent=self.win):
            self.win.open_ledger(bid)

    def delete(self):
        if not self.batch_id:
            return
        b = fdb.get_batch(self.batch_id)
        if not messagebox.askyesno("Delete batch", f"Delete {b['batch_code']}?\n\n(Only a batch with no ledger lines "
                                                   "can be deleted.)", parent=self.win):
            return
        try:
            fdb.delete_batch(self.batch_id)
        except ValidationError as e:
            show_invalid(self.win, "Delete batch", e)
            return
        self.batch_id = None
        self.win.data_changed()
        self.load_batch(None)


# =========================================================================== #
# Daily Flock & Weight ledger
# =========================================================================== #
class FlockPanel(_Panel):
    def __init__(self, master, win):
        super().__init__(master, win)
        self.batch_id = None
        self.entry_id = None              # line being edited (None = new line)
        self.day_auto = True              # Day # follows the date until the user types their own
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)

        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew")
        head.grid_columnconfigure(3, weight=1)
        ctk.CTkLabel(head, text="Daily Flock & Weight", font=title_font()).grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(head, text="Batch:", font=ctk.CTkFont(size=14, weight="bold")).grid(row=0, column=1,
                                                                                         padx=(24, 6))
        self.batch_menu = ctk.CTkOptionMenu(head, values=["—"], width=230, fg_color=GREEN, button_color=GREEN_HOVER,
                                            button_hover_color=GREEN_HOVER, command=self._batch_chosen)
        self.batch_menu.grid(row=0, column=2, sticky="w")
        self.batch_line = ctk.CTkLabel(head, text="", text_color="gray")
        self.batch_line.grid(row=0, column=3, sticky="w", padx=14)
        _btn(head, "🐔 Record Bird Sale", lambda: self.win.open_sale(self.batch_id), width=150).grid(row=0, column=4)

        # ---- entry form ----
        self.form = ctk.CTkFrame(self)
        self.form.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        top = ctk.CTkFrame(self.form, fg_color="transparent")
        top.grid(row=0, column=0, columnspan=9, sticky="ew", padx=10, pady=(8, 2))
        self.form_title = ctk.CTkLabel(top, text="New daily entry", font=section_font())
        self.form_title.pack(side="left")
        self.mode = ctk.CTkSegmentedButton(top, values=["Daily Entry", "Count Correction / Adjustment"],
                                           selected_color=GREEN, selected_hover_color=GREEN_HOVER,
                                           command=lambda v: self._mode_changed())
        self.mode.set("Daily Entry")
        self.mode.pack(side="right")
        self.quick = ctk.CTkCheckBox(top, text="⚡ Quick Backfill (after Save: same batch, next empty day)",
                                     fg_color=GREEN, hover_color=GREEN_HOVER)
        self.quick.pack(side="right", padx=14)
        self._next_date = None

        f = self.form

        def lab(text, r, c):
            ctk.CTkLabel(f, text=text).grid(row=r, column=c, sticky="e", padx=(10, 4), pady=3)

        # row 1 (both modes): date / day #
        lab("Date", 1, 0)
        self.date = DateEntry(f, width=110, command=self._date_changed)
        self.date.grid(row=1, column=1, sticky="w")
        self.date.entry.bind("<FocusOut>", lambda e: self._date_changed(), add="+")
        lab("Batch Day #", 1, 2)
        self.day_no = ctk.CTkEntry(f, width=70, justify="center")
        add_input_rule(self.day_no, "int")
        self.day_no.grid(row=1, column=3, sticky="w")
        self.day_no.bind("<Key>", lambda e: self._day_typed(e), add="+")
        self.day_hint = ctk.CTkLabel(f, text="auto = Date − Placement + 1", text_color="gray")
        self.day_hint.grid(row=1, column=4, columnspan=2, sticky="w", padx=6)

        # daily-mode widgets
        self.daily = []
        w = ctk.CTkLabel(f, text="Avg Bird Weight"); w.grid(row=2, column=0, sticky="e", padx=(10, 4), pady=3)
        self.daily.append(w)
        wf = ctk.CTkFrame(f, fg_color="transparent")
        wf.grid(row=2, column=1, columnspan=3, sticky="w")
        self.daily.append(wf)
        self.weight = ctk.CTkEntry(wf, width=90, justify="right", placeholder_text="optional")
        add_input_rule(self.weight, "kg")
        self.weight.pack(side="left")
        self.unit = ctk.CTkSegmentedButton(wf, values=["g", "kg"], width=80, selected_color=GREEN,
                                           selected_hover_color=GREEN_HOVER, command=self._unit_changed)
        self.unit.set("g")
        self._unit = "g"
        self.unit.pack(side="left", padx=6)
        self.w_hint = ctk.CTkLabel(wf, text="", text_color="gray")
        self.w_hint.pack(side="left", padx=4)
        w = ctk.CTkLabel(f, text="Sample Size"); w.grid(row=2, column=4, sticky="e", padx=(10, 4)); self.daily.append(w)
        self.sample = ctk.CTkEntry(f, width=70, justify="center", placeholder_text="birds")
        add_input_rule(self.sample, "int")
        self.sample.grid(row=2, column=5, sticky="w"); self.daily.append(self.sample)
        w = ctk.CTkLabel(f, text="Sample weights / notes"); w.grid(row=2, column=6, sticky="e", padx=(10, 4))
        self.daily.append(w)
        self.sample_notes = ctk.CTkEntry(f, width=260, placeholder_text="e.g. 38, 41, 40, 42, 39 g")
        self.sample_notes.grid(row=2, column=7, columnspan=2, sticky="ew", padx=(0, 10)); self.daily.append(self.sample_notes)

        cf = ctk.CTkFrame(f, fg_color="transparent")
        cf.grid(row=3, column=0, columnspan=9, sticky="w", padx=10, pady=3)
        self.daily.append(cf)
        self.added, self.deaths, self.removals = (ctk.CTkEntry(cf, width=80, justify="center") for _ in range(3))
        for i, (text, e) in enumerate((("Chicks Added", self.added), ("Daily Deaths", self.deaths),
                                       ("Other Removals", self.removals))):
            ctk.CTkLabel(cf, text=text).pack(side="left", padx=(0 if i == 0 else 16, 4))
            add_input_rule(e, "int")
            e.insert(0, "0")
            e.pack(side="left")
            e.bind("<KeyRelease>", lambda ev: self._recalc(), add="+")
        self.weight.bind("<KeyRelease>", lambda ev: self._weight_hint(), add="+")

        # adjustment-mode widgets
        self.adj = []
        af = ctk.CTkFrame(f, fg_color="transparent")
        af.grid(row=2, column=0, columnspan=9, sticky="w", padx=10, pady=3)
        self.adj.append(af)
        ctk.CTkLabel(af, text="Physical Recount (birds)").pack(side="left", padx=(0, 4))
        self.counted = ctk.CTkEntry(af, width=100, justify="center")
        add_input_rule(self.counted, "int")
        self.counted.pack(side="left")
        self.counted.bind("<KeyRelease>", lambda ev: self._recalc(), add="+")
        ctk.CTkLabel(af, text="Reason *", text_color=ADJ_COLOUR).pack(side="left", padx=(18, 4))
        self.reason = ctk.CTkEntry(af, width=380, placeholder_text="mandatory — e.g. physical recount after "
                                                                   "vaccination")
        self.reason.pack(side="left")
        af2 = ctk.CTkLabel(f, text="A correction sets the book balance to the recount on this date; the difference is "
                                   "kept in the ledger and the audit trail.", text_color="gray")
        af2.grid(row=3, column=0, columnspan=9, sticky="w", padx=10)
        self.adj.append(af2)

        # row 4: notes + balance box + buttons
        lab("Notes", 4, 0)
        self.notes = ctk.CTkEntry(f, placeholder_text="optional")
        self.notes.grid(row=4, column=1, columnspan=5, sticky="ew", pady=3)
        bal = ctk.CTkFrame(f, fg_color=GREEN_LIGHT, corner_radius=10)
        bal.grid(row=1, column=9, rowspan=4, sticky="nsew", padx=10, pady=6)
        self.prev_lbl = ctk.CTkLabel(bal, text="Previous Balance", text_color="gray")
        self.prev_lbl.pack(anchor="w", padx=14, pady=(8, 0))
        self.prev_val = ctk.CTkLabel(bal, text="—", font=ctk.CTkFont(size=18, weight="bold"))
        self.prev_val.pack(anchor="w", padx=14)
        self.close_lbl = ctk.CTkLabel(bal, text="Closing Chick Balance", text_color="gray")
        self.close_lbl.pack(anchor="w", padx=14, pady=(4, 0))
        self.close_val = ctk.CTkLabel(bal, text="—", font=ctk.CTkFont(size=22, weight="bold"), text_color=GREEN)
        self.close_val.pack(anchor="w", padx=14)
        self.bal_msg = ctk.CTkLabel(bal, text="", text_color="#C62828", wraplength=200, justify="left")
        self.bal_msg.pack(anchor="w", padx=14, pady=(0, 8))
        f.grid_columnconfigure(8, weight=1)
        bb = ctk.CTkFrame(f, fg_color="transparent")
        bb.grid(row=5, column=0, columnspan=9, sticky="w", padx=10, pady=(4, 10))
        self.save_btn = _btn(bb, "💾 Save Entry", self.save, width=140)
        self.save_btn.pack(side="left")
        _btn(bb, "Clear / New", self.new_entry, width=100, ghost=True).pack(side="left", padx=6)
        self.del_btn = _btn(bb, "Delete Line", self.delete, width=100, danger=True)
        self.del_btn.pack(side="left")
        self.fields = {"date": self.date, "day_no": self.day_no, "weight": self.weight, "sample": self.sample,
                       "added": self.added, "deaths": self.deaths, "removals": self.removals,
                       "counted": self.counted, "reason": self.reason}

        # ---- ledger ----
        self.lh = lh = ctk.CTkFrame(self, fg_color="transparent")
        lh.grid(row=2, column=0, sticky="ew", pady=(10, 0))
        self.view = ctk.CTkSegmentedButton(lh, values=["Chick-count ledger", "FCR Tracking (Day-by-day)"],
                                           selected_color=GREEN, selected_hover_color=GREEN_HOVER,
                                           command=lambda v: self._apply_view(load=True))
        self.view.set("Chick-count ledger")
        self.view.pack(side="left")
        self.ledger_sum = ctk.CTkLabel(lh, text="", text_color="gray")
        self.ledger_sum.pack(side="left", padx=12)
        self.gap_btn = _btn(lh, "", self._goto_gap, width=10, ghost=True, height=24)
        self.gap_btn.pack(side="left", padx=6)
        ctk.CTkLabel(lh, text="Click a line to edit it  ·  orange = count correction  ·  blue = bird sale",
                     text_color="gray").pack(side="right")
        self.table = Table(self, [("date", "Date", 100, "center"), ("day", "Day #", 60, "center"),
                                  ("w", "Avg Weight", 100, "e"), ("prev", "Previous Bal", 105, "e"),
                                  ("add", "Added", 65, "e"), ("dead", "Deaths", 65, "e"),
                                  ("rem", "Other Removals", 115, "e"), ("sold", "Birds Sold", 90, "e"),
                                  ("close", "Closing Balance", 125, "e"), ("notes", "Notes", 260, "w")])
        self.table.grid(row=3, column=0, sticky="nsew", pady=(4, 0))
        self.table.tree.tag_configure("adjust", foreground=ADJ_COLOUR)
        self.table.tree.tag_configure("sale", foreground=SALE_COLOUR)
        self.table.tree.bind("<<TreeviewSelect>>", lambda e: self._line_picked())
        # ---- FCR Tracking Table (same place as the ledger, switched with the toggle above) ----
        self.fcr_box = ctk.CTkFrame(self, fg_color="transparent")
        self.fcr_box.grid_columnconfigure(0, weight=1)
        self.fcr_box.grid_rowconfigure(1, weight=1)
        self.fcr_info = ctk.CTkLabel(self.fcr_box, text="", anchor="w", justify="left",
                                     font=ctk.CTkFont(size=13, weight="bold"))
        self.fcr_info.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        self.fcr_table = Table(
            self.fcr_box, [("day", "Day Number", 85, "center"), ("date", "Date", 95, "center"),
                           ("alive", "Alive Birds", 90, "e"), ("w", "Avg Weight (g)", 105, "e"),
                           ("live", "Total Live Weight (kg)", 150, "e"),
                           ("boost", "Cumulative Booster Used (kg)", 190, "e"), ("fcr", "FCR", 70, "e"),
                           ("bw", "Guide Weight (g)*", 120, "e"), ("bf", "Guide FCR*", 85, "e"),
                           ("vs", "vs Guide", 140, "w")])
        self.fcr_table.grid(row=1, column=0, sticky="nsew")
        self.fcr_table.tree.tag_configure("good", foreground=GREEN)
        self.fcr_table.tree.tag_configure("bad", foreground="#C62828")
        self.fcr_table.tree.tag_configure("muted", foreground="gray")
        ctk.CTkLabel(self.fcr_box, anchor="w", justify="left", text_color="gray", wraplength=1150,
                     text="Filled automatically — nothing to type. Total Live Weight = Avg Weight (g) ÷ 1,000 × Alive "
                          "Birds (closing chick balance on that date). Cumulative Booster Used = all Booster 'used' "
                          "lines of this batch up to that date (kg, or g ÷ 1,000). FCR = Cumulative Booster Used ÷ "
                          "Total Live Weight (3 decimals; the pay sheet uses it rounded to 2). Changes to Daily Flock "
                          "or Booster lines (even back-dated) update it at once. * Guide = an approximate typical "
                          "broiler growth curve, for comparison only.").grid(
            row=2, column=0, sticky="ew", pady=(4, 0))
        self.empty = _empty_state(self, "📒", "No ledger entries yet",
                                  "Record the first day above: date, average bird weight and the chick count "
                                  "movements. The Previous Balance starts from the batch's Starting Chick Count.")
        self.no_batch = _empty_state(self, "🐣", "No batches yet",
                                     "Create a batch first — the daily chick-count book belongs to a batch.",
                                     "➕ Create a batch", lambda: self.win.open_batch(None))
        for w in (self.date.entry, self.day_no, self.weight, self.sample, self.sample_notes, self.added, self.deaths,
                  self.removals, self.counted, self.reason, self.notes):
            w.bind("<Return>", lambda e: self.save(), add="+")
        self._mode_changed()

    # ---- batch selection ----
    def refresh(self):
        batches = fdb.get_batches()
        batches.sort(key=lambda b: (b["status"] != "Active", b["placement_date"]), reverse=False)
        self._labels = {f"{b['batch_code']}  ·  {b['status']}": b["id"] for b in batches}
        if not batches:
            self.batch_id = None
            self.batch_menu.configure(values=["— no batches —"])
            self.batch_menu.set("— no batches —")
            self.form.grid_remove()
            self.table.grid_remove()
            self.fcr_box.grid_remove()
            self.lh.grid_remove()
            self.empty.grid_forget()
            self.no_batch.grid(row=1, column=0, sticky="new", pady=(12, 0))
            self.batch_line.configure(text="")
            self.ledger_sum.configure(text="")
            return
        self.no_batch.grid_forget()
        self.form.grid()
        if not self.view.get().startswith("FCR"):
            self.table.grid()
        self.lh.grid()
        self.batch_menu.configure(values=list(self._labels))
        if self.batch_id not in self._labels.values():
            self.batch_id = next((b["id"] for b in batches if b["status"] == "Active"), batches[0]["id"])
            self.entry_id = None
        self.batch_menu.set(next(k for k, v in self._labels.items() if v == self.batch_id))
        self._load_ledger()

    def select_batch(self, batch_id):
        if batch_id != self.batch_id:
            self.batch_id = batch_id
            self.entry_id = None

    def _batch_chosen(self, label):
        bid = self._labels.get(label)
        if bid and bid != self.batch_id:
            self.batch_id = bid
            self.entry_id = None
            self._load_ledger()

    def _load_ledger(self):
        self.batch = fdb.get_batch(self.batch_id)
        b = self.batch
        self.batch_line.configure(text=f"Placed {b['placement_date']} · {b['start_count']:,} chicks · now Day "
                                       f"{b['age_day']} · {b['live_count']:,} live · latest weight {b['weight_text']}"
                                       + ("  ·  COMPLETED" if b["status"] == "Completed" else ""))
        rows = fdb.get_ledger(self.batch_id)
        self._ledger = rows
        def rem(r):
            if r["entry_type"] == "DAILY":
                return f"{r['removals']:,}"
            return f"{r['adjustment']:+,}" if r["entry_type"] == "ADJUST" else ""
        self.table.load([(r["entry_date"], r["day_no"], r["weight_text"], f"{r['prev_balance']:,}",
                          f"{r['added']:,}" if r["entry_type"] == "DAILY" else "",
                          f"{r['deaths']:,}" if r["entry_type"] == "DAILY" else "", rem(r),
                          f"{r['sold']:,}" if r["sold"] else "",
                          f"{r['closing_balance']:,}", r["notes_text"]) for r in rows],
                        iid_key=lambda i: rows[i]["id"],
                        tag_fn=lambda i: {"ADJUST": "adjust", "SALE": "sale"}.get(rows[i]["entry_type"])
                        or ("sale" if rows[i]["sold"] else None))
        if rows:
            self.empty.grid_forget()
            dead = sum(r["deaths"] for r in rows)
            rem = sum(r["removals"] for r in rows)
            add = sum(r["added"] for r in rows)
            adj = sum(r["adjustment"] for r in rows)
            sold = sum(r["sold"] for r in rows)
            self.ledger_sum.configure(text=f"{len(rows)} line(s) · added {add:,} · deaths {dead:,} "
                                           f"(mortality {b['mortality_pct']:.2f}%) · other removals {rem:,}"
                                           + (f" · sold {sold:,}" if sold else "")
                                           + (f" · corrections {adj:+,}" if adj else ""))
            self.table.tree.see(str(rows[-1]["id"]))
        else:
            self.ledger_sum.configure(text="")
            self.empty.grid(row=3, column=0, sticky="new", pady=(4, 0))
        if self.entry_id and not any(r["id"] == self.entry_id for r in rows):
            self.entry_id = None
        if self.entry_id:
            self.table.tree.selection_set(str(self.entry_id))
        else:
            self.new_entry()
        self._show_gaps()
        self._apply_view(load=True)

    # ---- FCR Tracking Table ----
    def _apply_view(self, load=False):
        fcr = self.view.get().startswith("FCR")
        if not self.batch_id:
            self.fcr_box.grid_remove()
            return
        if fcr:
            self.table.grid_remove()
            self.empty.grid_forget()
            self.fcr_box.grid(row=3, column=0, sticky="nsew", pady=(4, 0))
            if load:
                self._load_fcr()
        else:
            self.fcr_box.grid_remove()
            self.table.grid()
            if not getattr(self, "_ledger", None):
                self.empty.grid(row=3, column=0, sticky="new", pady=(4, 0))

    def _load_fcr(self):
        rows = fdb.get_fcr_table(self.batch_id)
        self._fcr_rows = {str(r["day"]): r for r in rows}
        out, tags = [], []
        for r in rows:
            vs, tag = "", None
            if r["fcr"] is not None and r["bench_fcr"]:
                diff = r["fcr"] - r["bench_fcr"]
                vs = f"{diff:+.3f} vs guide FCR"
                tag = "good" if diff <= 0.0005 else "bad"
            elif r["avg_weight_g"] is None:
                tag = "muted"
            has_w = r["avg_weight_g"] is not None
            out.append((f"Day {r['day']}", r["date"], f"{r['alive']:,}",
                        f"{r['avg_weight_g']:,.0f}" if has_w else "—",
                        f"{r['live_kg']:,.2f}" if r["live_kg"] is not None else "—",
                        f"{r['booster_kg']:,.3f}" if r["booster_kg"] else "0.000",
                        fdb.fmt_fcr(r["fcr"]) if r["fcr"] is not None else "—",
                        f"{r['bench_w']:,}" if r["bench_w"] else "", f"{r['bench_fcr']:.2f}" if r["bench_fcr"] else "", vs))
            tags.append(tag)
        sel = self.fcr_table.selected()
        self.fcr_table.load(out, iid_key=lambda i: str(rows[i]["day"]), tag_fn=lambda i: tags[i])
        if sel and self.fcr_table.tree.exists(sel):
            self.fcr_table.tree.selection_set(sel)
            self.fcr_table.tree.see(sel)
        fin = fdb.final_fcr_row(self.batch_id)
        left = fdb.booster_units_left_out(self.batch_id)
        txt = (f"Latest FCR: Day {fin['day']} · {fin['booster_kg']:,.3f} kg booster used ÷ {fin['live_kg']:,.2f} kg "
               f"live ({fin['alive']:,} birds × {fin['avg_weight_g']:,.0f} g) → FCR {fdb.fmt_fcr(fin['fcr'])}  "
               f"(pay sheet: {round(fin['fcr'], 2):.2f})") if fin else \
            "No FCR yet — it appears when a day has an Avg Weight and Booster 'used' lines (kg or g) up to that date."
        if left:
            txt += "\n⚠ Not counted (unit is not kg / g): " + ", ".join(f"{n} {q:g} {u}" for n, u, q in left)
        self.fcr_info.configure(text=txt, text_color="#B26A00" if left else ("gray10", "gray90"))

    # ---- form ----
    def _mode_changed(self):
        adj = self.mode.get() != "Daily Entry"
        for w in self.daily:
            w.grid_remove() if adj else w.grid()
        for w in self.adj:
            w.grid() if adj else w.grid_remove()
        self.prev_lbl.configure(text="Book Balance (before recount)" if adj else "Previous Balance")
        self.close_lbl.configure(text="Balance after correction" if adj else "Closing Chick Balance")
        if not self.entry_id:
            self.form_title.configure(text="New count correction" if adj else "New daily entry")
        self._recalc()

    def _goto_gap(self):
        gaps = getattr(self, "_gaps", [])
        if gaps:
            self.new_entry()
            self.date.set(gaps[0])
            self._date_changed()
            self.weight.focus_set()

    def _show_gaps(self):
        self._gaps = gaps = fdb.missing_days(self.batch_id) if self.batch_id else []
        if gaps:
            self.gap_btn.configure(text=f"⚠ {len(gaps)} day(s) without a daily line — first {gaps[0]} (click to "
                                        "fill)", text_color=ADJ_COLOUR, width=10)
            self.gap_btn.pack(side="left", padx=6)
        else:
            self.gap_btn.pack_forget()

    def _default_date(self):
        if self._next_date:
            d, self._next_date = self._next_date, None
            return d
        rows = getattr(self, "_ledger", [])
        if rows:
            nxt = date.fromisoformat(rows[-1]["entry_date"]) + timedelta(days=1)
            return min(nxt, date.today()).isoformat()
        return min(date.fromisoformat(self.batch["placement_date"]), date.today()).isoformat()

    def new_entry(self):
        self.entry_id = None
        if self.table.tree.selection():
            self.table.tree.selection_remove(self.table.tree.selection())
        self.mode.configure(state="normal")
        self.date.set(self._default_date() if getattr(self, "batch", None) else date.today().isoformat())
        self.day_auto = True
        for e in (self.weight, self.sample, self.sample_notes, self.counted, self.reason, self.notes):
            _set(e, "")
        for e in (self.added, self.deaths, self.removals):
            _set(e, "0")
        self.del_btn.configure(state="disabled")
        self.save_btn.configure(text="💾 Save Entry")
        self._weight_hint()
        self._mode_changed()
        self._date_changed()

    def _line_picked(self):
        iid = self.table.selected()
        if not iid:
            return
        r = next((x for x in self._ledger if str(x["id"]) == iid), None)
        if not r or r["id"] == self.entry_id:
            return
        if r["entry_type"] == "SALE":                # a bird sale on a day without a daily line
            self.win.open_sale(self.batch_id, r["sale_ids"][0])
            return
        self.entry_id = r["id"]
        adj = r["entry_type"] == "ADJUST"
        self.mode.set("Count Correction / Adjustment" if adj else "Daily Entry")
        self.mode.configure(state="disabled")         # a saved line keeps its type
        self.date.set(r["entry_date"])
        _set(self.day_no, r["day_no"])
        sug = fdb.suggested_day(self.batch["placement_date"], r["entry_date"])
        self.day_auto = r["day_no"] == sug
        self._date_changed()
        _set(self.notes, r["notes"])
        if adj:
            _set(self.counted, r["counted"])
            _set(self.reason, r["reason"])
        else:
            self._unit = r["weight_unit"]
            self.unit.set(r["weight_unit"])
            g = r["avg_weight_g"]
            _set(self.weight, "" if g is None else (f"{g / 1000:.3f}" if r["weight_unit"] == "kg" else f"{g:g}"))
            _set(self.sample, r["sample_size"] or "")
            _set(self.sample_notes, r["sample_notes"])
            _set(self.added, r["added"]); _set(self.deaths, r["deaths"]); _set(self.removals, r["removals"])
        self.form_title.configure(text=f"Editing {r['entry_date']} (Day {r['day_no']})"
                                       + (" — count correction" if adj else ""))
        self.save_btn.configure(text="💾 Save Changes")
        self._weight_hint()
        self.del_btn.configure(state="normal")
        self._mode_changed()

    def _day_typed(self, e):
        if e.keysym not in ("Tab", "Return", "Shift_L", "Shift_R"):
            self.day_auto = False

    def _date_changed(self):
        if not getattr(self, "batch", None):
            return
        sug = fdb.suggested_day(self.batch["placement_date"], self.date.get())
        if self.day_auto and sug is not None:
            _set(self.day_no, max(sug, 0))
        self.day_hint.configure(text=f"auto = Day {sug}" if sug is not None else "auto = Date − Placement + 1")
        self._recalc()

    def _unit_changed(self, new):
        old = self._unit
        self._unit = new
        s = self.weight.get().replace(",", "").strip()
        if s and old != new:
            try:
                v = float(s)
            except ValueError:
                v = None
            if v is not None:
                txt = f"{v / 1000:.3f}" if new == "kg" else f"{v * 1000:.3f}".rstrip("0").rstrip(".")
                _set(self.weight, txt)
        self._weight_hint()

    def _weight_hint(self):
        try:
            g = fdb.weight_to_g(self.weight.get(), self._unit)
            self.w_hint.configure(text=fdb.other_unit(g, self._unit), text_color="gray")
        except ValidationError as e:
            self.w_hint.configure(text=str(e).split(".")[0], text_color="#C62828")

    @staticmethod
    def _num(e):
        s = e.get().replace(",", "").strip()
        return int(s) if s.isdigit() else 0

    def _recalc(self):
        if not getattr(self, "batch", None):
            return
        d = self.date.get()
        try:
            date.fromisoformat(d)
        except ValueError:
            self.prev_val.configure(text="—"); self.close_val.configure(text="—"); self.bal_msg.configure(text="")
            return
        prev = fdb.previous_balance(self.batch_id, d, self.entry_id)
        self.prev_val.configure(text=f"{prev:,}")
        msg = ""
        if self.mode.get() == "Daily Entry":
            later = [x for x in self._ledger if x["entry_date"] == d and x["entry_type"] == "DAILY"
                     and x["id"] != self.entry_id and (not self.entry_id or x["id"] > self.entry_id)]
            sold = 0 if later else fdb.sold_on(self.batch_id, d)       # that date's sales sit on its last line
            close = prev + self._num(self.added) - self._num(self.deaths) - self._num(self.removals) - sold
            if close < 0:
                msg = "Closing balance can't go below 0 — check the deaths / removals."
            elif not self.entry_id and fdb.duplicates(self.batch_id, d):
                msg = f"Note: {d} already has a daily line for this batch."
            elif sold:
                msg = f"Note: {sold:,} bird(s) sold on {d} (Bird Sales) are taken off this line."
        else:
            s = self.counted.get().replace(",", "").strip()
            close = int(s) if s.isdigit() else None
            if close is not None:
                msg = f"Adjustment: {close - prev:+,} birds"
        if d < self.batch["placement_date"]:
            msg = f"Date is before placement ({self.batch['placement_date']})."
        self.close_val.configure(text="—" if close is None else f"{close:,}",
                                 text_color="#C62828" if close is not None and close < 0 else GREEN)
        self.bal_msg.configure(text=msg, text_color=ADJ_COLOUR if msg.startswith(("Note", "Adjust")) else "#C62828")

    def save(self):
        if not self.batch_id:
            return
        d = self.date.get()
        day = "" if self.day_auto and not self.day_no.get() else self.day_no.get()
        try:
            if self.mode.get() == "Daily Entry":
                dup = [] if self.entry_id else fdb.duplicates(self.batch_id, d)
                if dup and not messagebox.askyesno(
                        "Duplicate date",
                        f"{self.batch['batch_code']} already has a daily line on {d} (Day {dup[0]['day_no']}).\n\n"
                        "Save another line for the same date anyway?\n(Choose No and click the existing line to "
                        "edit it instead.)", parent=self.win):
                    return
                res = fdb.save_daily(self.entry_id, self.batch_id, d, day, self.weight.get(), self._unit,
                                     self.sample.get(), self.sample_notes.get(), self.added.get(), self.deaths.get(),
                                     self.removals.get(), self.notes.get())
            else:
                res = fdb.save_adjustment(self.entry_id, self.batch_id, d, day, self.counted.get(),
                                          self.reason.get(), self.notes.get())
        except ValidationError as e:
            show_invalid(self.win, "Daily Flock & Weight", e, self.fields)
            return
        quick = bool(self.quick.get()) and self.mode.get() == "Daily Entry"
        if quick:
            self._next_date = fdb.next_free_day(self.batch_id, d)
        self.entry_id = None
        self.win.data_changed()
        if quick:
            self.weight.focus_set()

    def delete(self):
        if not self.entry_id:
            return
        r = next(x for x in self._ledger if x["id"] == self.entry_id)
        what = "count correction" if r["entry_type"] == "ADJUST" else "daily line"
        if not messagebox.askyesno("Delete line", f"Delete the {what} of {r['entry_date']} (Day {r['day_no']})?\n\n"
                                                  "Later balances will be recalculated.", parent=self.win):
            return
        try:
            fdb.delete_entry(self.entry_id)
        except ValidationError as e:
            show_invalid(self.win, "Delete line", e)
            return
        self.entry_id = None
        self.win.data_changed()




# =========================================================================== #
# Shared bits for the new sections
# =========================================================================== #
import re as _re

_QTY_OK = _re.compile(r"[\d ,./\-½¼¾⅓⅔]*")


def qty_rule(entry):
    """Typing filter for amounts that may be fractions: 2.5 · 2 1/2 · 1/2 · 3-1/4."""
    tk_e = entry._entry if hasattr(entry, "_entry") else entry

    def ok(proposed):
        try:
            if proposed == str(entry.cget("placeholder_text") or "\x00") or tk_e.focus_get() is not tk_e:
                return True                           # placeholders and programmatic fills
        except Exception:
            return True
        return len(proposed) <= 14 and _QTY_OK.fullmatch(proposed) is not None
    tk_e.configure(validate="key", validatecommand=(tk_e.register(ok), "%P"))
    return entry


class BatchPicker(ctk.CTkOptionMenu):
    """Batch selector (Active batches first). extra = leading choices such as 'All Batches'."""

    def __init__(self, master, command, extra=(), width=230):
        super().__init__(master, values=["—"], width=width, fg_color=GREEN, button_color=GREEN_HOVER,
                         button_hover_color=GREEN_HOVER, command=lambda v: command(self.get_id()))
        self.extra = list(extra)
        self.map = {}

    def reload(self, keep=None):
        bs = fdb.get_batches()
        bs.sort(key=lambda b: (b["status"] != "Active", b["placement_date"]))
        self.map = {e: e for e in self.extra}
        for b in bs:
            self.map[f"{b['batch_code']}  ·  {b['status']}"] = b["id"]
        vals = list(self.map) or ["— no batches —"]
        self.configure(values=vals)
        cur = keep if keep is not None else self.get_id()
        lab = next((k for k, v in self.map.items() if v == cur), None)
        if lab is None and self.extra:
            lab = self.extra[0]
        if lab is None:
            lab = next((k for k, v in self.map.items() if isinstance(v, int) and
                        any(b["id"] == v and b["status"] == "Active" for b in bs)), vals[0])
        self.set(lab)
        return bs

    def get_id(self):
        return self.map.get(self.get())


def _clear_entries(*entries, value=""):
    for e in entries:
        _set(e, value)


# =========================================================================== #
# Bird Sales / Harvests + Farm buyer dues
# =========================================================================== #
MODE_LABELS = {"CASH": "Cash / Paid in Full", "CREDIT": "Credit (Pay Later)", "PARTIAL": "Partial Payment"}
MODE_KEYS = {v: k for k, v in MODE_LABELS.items()}


def _num_or_none(text):
    s = (text or "").replace(",", "").strip()
    try:
        return float(s) if s else None
    except ValueError:
        return None


class SalesPanel(_Panel):
    def __init__(self, master, win):
        super().__init__(master, win)
        self.sale_id = None
        self.batch_id = None
        self.batch = None
        self.day_auto = True
        self.value_manual = False
        self._preset = None
        self._rows = []
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)

        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew")
        ctk.CTkLabel(head, text="Bird Sales / Harvests", font=title_font()).pack(side="left")
        ctk.CTkLabel(head, text="Batch:", font=ctk.CTkFont(size=14, weight="bold")).pack(side="left", padx=(24, 6))
        self.picker = BatchPicker(head, self._batch_chosen)
        self.picker.pack(side="left")
        self.batch_line = ctk.CTkLabel(head, text="", text_color="gray")
        self.batch_line.pack(side="left", padx=14)

        f = self.form = ctk.CTkFrame(self)
        f.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        top = ctk.CTkFrame(f, fg_color="transparent")
        top.grid(row=0, column=0, columnspan=8, sticky="ew", padx=10, pady=(8, 2))
        self.form_title = ctk.CTkLabel(top, text="New bird sale", font=section_font())
        self.form_title.pack(side="left")
        self.sale_no = ctk.CTkLabel(top, text="", font=ctk.CTkFont(size=15, weight="bold"), text_color=SALE_COLOUR)
        self.sale_no.pack(side="left", padx=12)

        def lab(text, r, c, **kw):
            ctk.CTkLabel(f, text=text, **kw).grid(row=r, column=c, sticky="e", padx=(10, 4), pady=4)

        lab("Sale Date", 1, 0)
        self.date = DateEntry(f, width=110, command=self._date_changed)
        self.date.grid(row=1, column=1, sticky="w")
        self.date.entry.bind("<FocusOut>", lambda e: self._date_changed(), add="+")
        lab("Batch Day #", 1, 2)
        self.day_no = add_input_rule(ctk.CTkEntry(f, width=70, justify="center"), "int")
        self.day_no.grid(row=1, column=3, sticky="w")
        self.day_no.bind("<Key>", lambda e: setattr(self, "day_auto", e.keysym in ("Tab", "Return")), add="+")
        lab("Buyer Name / Reference *", 1, 4)
        self.buyer = ctk.CTkComboBox(f, width=220, values=["Cash Buyer"])
        self.buyer.set("")
        self.buyer.grid(row=1, column=5, columnspan=2, sticky="w")

        lab("Birds Sold *", 2, 0)
        self.birds = add_input_rule(ctk.CTkEntry(f, width=110, justify="center"), "int")
        self.birds.grid(row=2, column=1, sticky="w")
        lab("Total Live Weight (kg)", 2, 2)
        self.kg = add_input_rule(ctk.CTkEntry(f, width=110, justify="right", placeholder_text="e.g. 647.6"), "kg")
        self.kg.grid(row=2, column=3, sticky="w")
        self.avg = ctk.CTkLabel(f, text="", text_color="gray")
        self.avg.grid(row=2, column=4, columnspan=3, sticky="w", padx=10)

        lab("Rate", 3, 0)
        rf = ctk.CTkFrame(f, fg_color="transparent")
        rf.grid(row=3, column=1, columnspan=3, sticky="w")
        self.basis = ctk.CTkSegmentedButton(rf, values=["Rate per kg", "Rate per Bird"], selected_color=GREEN,
                                            selected_hover_color=GREEN_HOVER, command=lambda v: self._calc())
        self.basis.set("Rate per kg")
        self.basis.pack(side="left")
        self.rate = add_input_rule(ctk.CTkEntry(rf, width=100, justify="right", placeholder_text="Rs."), "money")
        self.rate.pack(side="left", padx=6)
        lab("Total Sale Value (Rs.)", 3, 4)
        self.total = add_input_rule(ctk.CTkEntry(f, width=140, justify="right"), "money")
        self.total.grid(row=3, column=5, sticky="w")
        self.total.bind("<Key>", self._total_typed, add="+")
        self.total_hint = ctk.CTkLabel(f, text="auto", text_color="gray")
        self.total_hint.grid(row=3, column=6, sticky="w", padx=6)
        self.auto_btn = ctk.CTkButton(f, text="↺ auto", width=60, height=24, fg_color="transparent", border_width=1,
                                      text_color=("gray20", "gray80"), command=self._back_to_auto)
        self.auto_btn.grid(row=3, column=7, sticky="w")

        lab("Payment Mode", 4, 0)
        self.mode = ctk.CTkSegmentedButton(f, values=list(MODE_LABELS.values()), selected_color=GREEN,
                                           selected_hover_color=GREEN_HOVER, command=lambda v: self._calc())
        self.mode.set(MODE_LABELS["CASH"])
        self.mode.grid(row=4, column=1, columnspan=3, sticky="w")
        lab("Amount Paid Now (Rs.)", 4, 4)
        self.paid = add_input_rule(ctk.CTkEntry(f, width=140, justify="right"), "money")
        self.paid.grid(row=4, column=5, sticky="w")
        self.due_lbl = ctk.CTkLabel(f, text="", font=ctk.CTkFont(weight="bold"))
        self.due_lbl.grid(row=4, column=6, columnspan=2, sticky="w", padx=6)
        lab("Payment Method", 5, 0)
        self.method = ctk.CTkComboBox(f, width=150, values=["Cash", "Bank transfer", "Cheque"])
        self.method.set("Cash")
        self.method.grid(row=5, column=1, sticky="w")
        lab("Notes", 5, 2)
        self.notes = ctk.CTkEntry(f, placeholder_text="optional")
        self.notes.grid(row=5, column=3, columnspan=5, sticky="ew", padx=(0, 10))
        f.grid_columnconfigure(7, weight=1)
        for e in (self.birds, self.kg, self.rate, self.paid):
            e.bind("<KeyRelease>", lambda ev: self._calc(), add="+")
        self.total.bind("<KeyRelease>", lambda ev: self._calc(from_total=True), add="+")
        bb = ctk.CTkFrame(f, fg_color="transparent")
        bb.grid(row=6, column=0, columnspan=8, sticky="w", padx=10, pady=(6, 10))
        self.save_btn = _btn(bb, "💾 Save Sale", self.save, width=130)
        self.save_btn.pack(side="left")
        _btn(bb, "Clear / New", self.new_sale, width=100, ghost=True).pack(side="left", padx=6)
        self.del_btn = _btn(bb, "Delete Sale", self.delete, width=100, danger=True)
        self.del_btn.pack(side="left")
        self.msg = ctk.CTkLabel(bb, text="", text_color="#C62828")
        self.msg.pack(side="left", padx=14)
        self.fields = {"date": self.date, "buyer": self.buyer, "birds": self.birds, "weight": self.kg,
                       "rate": self.rate, "total": self.total, "paid": self.paid, "day_no": self.day_no}

        lh = ctk.CTkFrame(self, fg_color="transparent")
        lh.grid(row=2, column=0, sticky="ew", pady=(10, 0))
        self.view = ctk.CTkSegmentedButton(lh, values=["Outstanding Farm Buyer Dues", "All Sales"],
                                           selected_color=GREEN, selected_hover_color=GREEN_HOVER,
                                           command=lambda v: self._load_table())
        self.view.set("Outstanding Farm Buyer Dues")
        self.view.pack(side="left")
        self.only_batch = ctk.CTkCheckBox(lh, text="This batch only", fg_color=GREEN, hover_color=GREEN_HOVER,
                                          command=self._load_table)
        self.only_batch.pack(side="left", padx=14)
        self.sum_lbl = ctk.CTkLabel(lh, text="", text_color="gray")
        self.sum_lbl.pack(side="left", padx=6)
        _btn(lh, "💵 Record Buyer Payment", self.record_payment, width=190).pack(side="right")
        self.table_box = ctk.CTkFrame(self, fg_color="transparent")
        self.table_box.grid(row=3, column=0, sticky="nsew", pady=(4, 0))
        self.table_box.grid_columnconfigure(0, weight=1)
        self.table_box.grid_rowconfigure(0, weight=1)
        self.table = None
        self.no_batch = _empty_state(self, "🐣", "No batches yet", "Create a batch first — bird sales belong to a "
                                     "batch.", "➕ Create a batch", lambda: self.win.open_batch(None))
        for w in (self.date.entry, self.birds, self.kg, self.rate, self.total, self.paid, self.notes):
            w.bind("<Return>", lambda e: self.save(), add="+")

    # ---- loading ----
    def preset(self, batch_id, sale_id=None):
        self._preset = (batch_id, sale_id)

    def refresh(self):
        pre = self._preset
        self._preset = None
        if pre and pre[0]:
            self.batch_id = pre[0]
        bs = self.picker.reload(self.batch_id)
        if not bs:
            self.batch_id = self.batch = None
            self.form.grid_remove()
            self.no_batch.grid(row=1, column=0, sticky="new", pady=(12, 0))
            self._load_table()
            return
        self.no_batch.grid_forget()
        self.form.grid()
        self.batch_id = self.picker.get_id()
        self.batch = fdb.get_batch(self.batch_id)
        self._batch_line()
        self.buyer.configure(values=fdb.buyers() or ["Cash Buyer"])
        self._load_table()
        if pre and pre[1]:
            self.load_sale(pre[1])
        elif self.sale_id and any(r["id"] == self.sale_id for r in fdb.get_sales(self.batch_id)):
            self.load_sale(self.sale_id)
        else:
            self.new_sale()

    def _batch_line(self):
        b = self.batch
        if not b:
            self.batch_line.configure(text="")
            return
        self.batch_line.configure(text=f"Placed {b['placement_date']} · Day {b['age_day']} · {b['live_count']:,} live"
                                       f" now · sold {b['birds_sold']:,} in {b['sales_count']} sale(s)"
                                       + ("  ·  COMPLETED" if b["status"] == "Completed" else ""))

    def _batch_chosen(self, bid):
        if isinstance(bid, int) and bid != self.batch_id:
            self.batch_id = bid
            self.batch = fdb.get_batch(bid)
            self._batch_line()
            self.new_sale()
            self._load_table()

    def _load_table(self):
        dues = self.view.get() == "Outstanding Farm Buyer Dues"
        bid = self.batch_id if self.only_batch.get() else None
        rows = fdb.get_sales(bid, due_only=dues)
        self._rows = rows
        if self.table is not None:
            self.table.destroy()
        if dues:
            cols = [("no", "Sale ID", 75, "center"), ("buyer", "Buyer Name", 170, "w"),
                    ("batch", "Batch ID", 95, "w"), ("date", "Sale Date", 95, "center"),
                    ("total", "Total Sale Value (Rs.)", 150, "e"), ("paid", "Total Paid So Far (Rs.)", 150, "e"),
                    ("due", "Remaining Balance Due (Rs.)", 175, "e"), ("last", "Last Payment", 100, "center")]
            data = [(r["sale_no"], r["buyer"], r["batch_code"], r["sale_date"], money(r["total_value"]),
                     money(r["paid"]), money(r["due"]), r["last_paid"] or "—") for r in rows]
            self.sum_lbl.configure(text=f"{len(rows)} buyer due(s) · total due Rs. "
                                        f"{money(sum(r['due'] for r in rows))}" if rows else "No outstanding dues ✓")
        else:
            cols = [("no", "Sale ID", 70, "center"), ("date", "Date", 95, "center"), ("day", "Day", 50, "center"),
                    ("batch", "Batch", 90, "w"), ("buyer", "Buyer", 140, "w"), ("birds", "Birds", 65, "e"),
                    ("kg", "Live kg", 85, "e"), ("avg", "Avg kg", 65, "e"), ("rate", "Rate", 95, "e"),
                    ("total", "Value (Rs.)", 115, "e"), ("mode", "Payment", 130, "w"),
                    ("paid", "Paid (Rs.)", 110, "e"), ("due", "Due (Rs.)", 105, "e")]
            data = [(r["sale_no"], r["sale_date"], r["day_no"], r["batch_code"], r["buyer"], f"{r['birds']:,}",
                     f"{r['weight_kg']:,.2f}" if r["weight_kg"] else "", f"{r['avg_kg']:.3f}" if r["avg_kg"] else "",
                     (f"{money(r['rate'])}/{'kg' if r['rate_basis'] == 'KG' else 'bird'}"
                      if r["rate"] is not None else "—"),
                     money(r["total_value"]), r["mode_text"], money(r["paid"]), money(r["due"]) if r["due"] else "—")
                    for r in rows]
            self.sum_lbl.configure(text=f"{len(rows)} sale(s) · {sum(r['birds'] for r in rows):,} birds · Rs. "
                                        f"{money(sum(r['total_value'] for r in rows))} billed" if rows else "")
        self.table = Table(self.table_box, cols)
        self.table.grid(row=0, column=0, sticky="nsew")
        self.table.tree.tag_configure("due", foreground="#C62828")
        self.table.load(data, iid_key=lambda i: rows[i]["id"],
                        tag_fn=lambda i: "due" if rows[i]["due"] > 0.004 and not dues else None)
        self.table.tree.bind("<<TreeviewSelect>>", lambda e: self._picked())
        self.table.tree.bind("<Double-1>", lambda e: self.record_payment())
        if self.sale_id and self.table.tree.exists(str(self.sale_id)):
            self.table.tree.selection_set(str(self.sale_id))

    def _picked(self):
        iid = self.table.selected()
        if iid and int(iid) != self.sale_id:
            self.load_sale(int(iid))

    # ---- form ----
    def new_sale(self):
        self.sale_id = None
        self.sale_no.configure(text=fdb.next_sale_no())
        self.form_title.configure(text="New bird sale")
        self.paid.configure(state="normal")
        self.date.set(date.today().isoformat())
        self.day_auto = True
        for e in (self.birds, self.kg, self.rate, self.total, self.paid, self.notes):
            _set(e, "")
        self.buyer.set("")
        self.basis.set("Rate per kg")
        self.mode.set(MODE_LABELS["CASH"])
        self.method.set("Cash")
        self.value_manual = False
        self._later = 0.0
        self.save_btn.configure(text="💾 Save Sale")
        self.del_btn.configure(state="disabled")
        if self.table is not None and self.table.tree.selection():
            self.table.tree.selection_remove(self.table.tree.selection())
        self._date_changed()

    def load_sale(self, sale_id):
        r = next((x for x in fdb.get_sales() if x["id"] == sale_id), None)
        if not r:
            return
        if r["batch_id"] != self.batch_id:
            self.batch_id = r["batch_id"]
            self.picker.reload(self.batch_id)
            self.batch = fdb.get_batch(self.batch_id)
            self._batch_line()
        self.sale_id = sale_id
        self.sale_no.configure(text=r["sale_no"])
        self.form_title.configure(text="Editing sale")
        self.date.set(r["sale_date"])
        _set(self.day_no, r["day_no"])
        self.day_auto = r["day_no"] == fdb.suggested_day(self.batch["placement_date"], r["sale_date"])
        self.buyer.set(r["buyer"])
        _set(self.birds, r["birds"])
        _set(self.kg, f"{r['weight_kg']:g}" if r["weight_kg"] else "")
        self.basis.set("Rate per kg" if r["rate_basis"] == "KG" else "Rate per Bird")
        _set(self.rate, f"{r['rate']:g}" if r["rate"] is not None else "")
        _set(self.total, f"{r['total_value']:.2f}")
        self.value_manual = bool(r["value_manual"])
        self.mode.set(MODE_LABELS[r["payment_mode"]])
        pays = fdb.get_payments(sale_id)
        at = next((p for p in pays if p["at_sale"]), None)
        self._later = round(sum(p["amount"] for p in pays if not p["at_sale"]), 2)
        self.paid.configure(state="normal")
        _set(self.paid, f"{at['amount']:.2f}" if at else "")
        self.method.set(at["method"] if at and at["method"] else "Cash")
        _set(self.notes, r["notes"])
        self.save_btn.configure(text="💾 Save Changes")
        self.del_btn.configure(state="normal")
        if self.table is not None and self.table.tree.exists(str(sale_id)):
            self.table.tree.selection_set(str(sale_id))
        self._calc()

    def _date_changed(self):
        if not self.batch:
            return
        sug = fdb.suggested_day(self.batch["placement_date"], self.date.get())
        if self.day_auto and sug is not None:
            _set(self.day_no, max(sug, 0))
        self._calc()

    def _total_typed(self, ev):
        if ev.keysym not in ("Tab", "Return", "Shift_L", "Shift_R"):
            self.value_manual = True

    def _back_to_auto(self):
        self.value_manual = False
        self._calc()

    def _calc(self, from_total=False):
        if not self.batch:
            return
        birds = _num_or_none(self.birds.get())
        kg = _num_or_none(self.kg.get())
        rate = _num_or_none(self.rate.get())
        basis = "KG" if self.basis.get() == "Rate per kg" else "BIRD"
        self.avg.configure(text=f"Avg Weight per Bird: {kg / birds:,.3f} kg" if kg and birds else "Avg Weight per "
                                                                                                "Bird: —")
        auto = fdb.sale_value(int(birds) if birds else 0, kg, basis, rate)
        if not self.value_manual:
            _set(self.total, f"{auto:.2f}" if auto is not None else "")
            self.total_hint.configure(text="auto (" + ("kg × rate" if basis == "KG" else "birds × rate") + ")",
                                      text_color="gray")
            self.auto_btn.grid_remove()
        else:
            self.total_hint.configure(text="manual" + (f" (auto: {money(auto)})" if auto is not None else ""),
                                      text_color=ADJ_COLOUR)
            self.auto_btn.grid()
        total = _num_or_none(self.total.get()) or 0.0
        mode = MODE_KEYS[self.mode.get()]
        if mode in ("CASH", "CREDIT"):
            self.paid.configure(state="normal")
            paid = total if mode == "CASH" else 0.0
            _set(self.paid, f"{paid:.2f}" if paid else "")
            self.paid.configure(state="disabled")
        else:
            self.paid.configure(state="normal")
            paid = _num_or_none(self.paid.get()) or 0.0
        due = round(total - paid - getattr(self, "_later", 0.0), 2)
        later = getattr(self, "_later", 0.0)
        self.due_lbl.configure(text=f"Remaining Buyer Balance Due: Rs. {money(max(due, 0))}"
                                    + (f"  (after Rs. {money(later)} paid later)" if later else ""),
                               text_color="#C62828" if due > 0.004 else "#2E7D32")
        # live birds on that date
        msg = ""
        try:
            d = date.fromisoformat(self.date.get()).isoformat()
            avail = fdb.balance_on(self.batch_id, d, exclude_sale=self.sale_id)
            if birds and birds > avail:
                msg = f"Only {avail:,} live birds on {d} — Birds Sold can't be more."
            else:
                msg = f"Live birds on {d}: {avail:,}"
        except ValueError:
            pass
        self.msg.configure(text=msg, text_color="#C62828" if msg.startswith("Only") else "gray")

    def save(self):
        if not self.batch_id:
            return
        mode = MODE_KEYS[self.mode.get()]
        day = "" if self.day_auto and not self.day_no.get() else self.day_no.get()
        try:
            res = fdb.save_sale(self.sale_id, self.batch_id, self.date.get(), day, self.buyer.get(),
                                self.birds.get(), self.kg.get(),
                                "KG" if self.basis.get() == "Rate per kg" else "BIRD", self.rate.get(),
                                self.total.get(), self.value_manual, mode, self.paid.get(), self.notes.get(),
                                self.method.get())
        except ValidationError as e:
            show_invalid(self.win, "Bird Sale", e, self.fields)
            return
        res["batch_id"] = self.batch_id
        self.sale_id = None
        self.win.data_changed()
        messagebox.showinfo("Bird Sale", f"{res['sale_no']} saved ✓\n\n{res['batch_code']}: {res['live_after']:,} "
                                         "live birds left." + (f"\nBuyer balance due: Rs. {money(res['due'])}"
                                                                if res["due"] > 0 else ""), parent=self.win)
        self.win.ask_complete(res)

    def delete(self):
        if not self.sale_id:
            return
        r = next((x for x in fdb.get_sales() if x["id"] == self.sale_id), None)
        if not r:
            return
        extra = (f"\n\nIts {len(fdb.get_payments(r['id']))} payment record(s) (Rs. {money(r['paid'])}) and their "
                 "Farm ledger receipts are removed too." if r["paid"] else "")
        if not messagebox.askyesno("Delete sale", f"Delete {r['sale_no']} ({r['birds']:,} birds to {r['buyer']} on "
                                                  f"{r['sale_date']})?{extra}\n\nThe birds go back into the live "
                                                  "count.", parent=self.win):
            return
        try:
            fdb.delete_sale(self.sale_id)
        except ValidationError as e:
            show_invalid(self.win, "Delete sale", e)
            return
        self.sale_id = None
        self.win.data_changed()

    def record_payment(self):
        iid = self.table.selected() if self.table is not None else None
        sid = int(iid) if iid else self.sale_id
        r = next((x for x in fdb.get_sales() if x["id"] == sid), None) if sid else None
        if not r:
            dues = fdb.get_sales(due_only=True)
            if not dues:
                messagebox.showinfo("Record Buyer Payment", "There are no outstanding farm buyer dues.",
                                    parent=self.win)
                return
            messagebox.showinfo("Record Buyer Payment", "Select the buyer's sale in the Outstanding Farm Buyer Dues "
                                "table first.", parent=self.win)
            self.view.set("Outstanding Farm Buyer Dues")
            self._load_table()
            return
        BuyerPaymentDialog(self.win, r, on_change=self.win.data_changed)


class BuyerPaymentDialog(ctk.CTkToplevel):
    def __init__(self, master, sale, on_change):
        super().__init__(master)
        self.sale = sale
        self.on_change = on_change
        self.title(f"Buyer Payment — {sale['sale_no']}")
        self.geometry("620x540")
        self.transient(master)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(4, weight=1)
        ctk.CTkLabel(self, text=f"{sale['sale_no']} · {sale['buyer']} · {sale['batch_code']}",
                     font=section_font()).grid(row=0, column=0, sticky="w", padx=16, pady=(14, 2))
        self.info = ctk.CTkLabel(self, text="", justify="left", anchor="w")
        self.info.grid(row=1, column=0, sticky="w", padx=16)
        f = ctk.CTkFrame(self)
        f.grid(row=2, column=0, sticky="ew", padx=16, pady=10)
        ctk.CTkLabel(f, text="Payment Date").grid(row=0, column=0, sticky="e", padx=(12, 4), pady=6)
        self.date = DateEntry(f, width=110)
        self.date.grid(row=0, column=1, sticky="w")
        ctk.CTkLabel(f, text="Amount Received (Rs.) *").grid(row=0, column=2, sticky="e", padx=(16, 4))
        self.amount = add_input_rule(ctk.CTkEntry(f, width=130, justify="right"), "money")
        self.amount.grid(row=0, column=3, sticky="w", padx=(0, 12))
        ctk.CTkLabel(f, text="Method").grid(row=1, column=0, sticky="e", padx=(12, 4), pady=6)
        self.method = ctk.CTkComboBox(f, width=150, values=["Cash", "Bank transfer", "Cheque"])
        self.method.set("Cash")
        self.method.grid(row=1, column=1, sticky="w")
        ctk.CTkLabel(f, text="Notes").grid(row=1, column=2, sticky="e", padx=(16, 4))
        self.notes = ctk.CTkEntry(f, width=200)
        self.notes.grid(row=1, column=3, sticky="w", padx=(0, 12))
        bb = ctk.CTkFrame(self, fg_color="transparent")
        bb.grid(row=3, column=0, sticky="w", padx=16)
        self.save_btn = _btn(bb, "💵 Save Payment", self.save, width=150)
        self.save_btn.pack(side="left")
        _btn(bb, "Pay full balance", self.full, width=130, ghost=True).pack(side="left", padx=8)
        self.table = Table(self, [("date", "Date", 100, "center"), ("amt", "Amount (Rs.)", 120, "e"),
                                  ("kind", "Type", 130, "w"), ("note", "Method / Notes", 200, "w")])
        self.table.grid(row=4, column=0, sticky="nsew", padx=16, pady=(10, 4))
        db_ = ctk.CTkFrame(self, fg_color="transparent")
        db_.grid(row=5, column=0, sticky="ew", padx=16, pady=(0, 12))
        ctk.CTkLabel(db_, text="Each payment is posted to Farm Costs & Balance as a receipt on its date.",
                     text_color="gray").pack(side="left")
        _btn(db_, "Delete Selected Payment", self.delete, width=180, danger=True).pack(side="right")
        self.amount.bind("<Return>", lambda e: self.save(), add="+")
        self.load()
        self.after(50, self._place)

    def _place(self):
        m = self.master
        try:
            self.geometry(f"+{m.winfo_rootx() + max((m.winfo_width() - 620) // 2, 0)}"
                          f"+{m.winfo_rooty() + max((m.winfo_height() - 540) // 2, 0)}")
            self.lift()
            self.grab_set()
            self.amount.focus_set()
        except Exception:
            pass

    def load(self):
        s = next(x for x in fdb.get_sales() if x["id"] == self.sale["id"])
        self.sale = s
        self.info.configure(text=f"Sale Date {s['sale_date']} · {s['birds']:,} birds · Total Sale Value Rs. "
                                 f"{money(s['total_value'])}\nPaid so far Rs. {money(s['paid'])}  ·  Remaining "
                                 f"Balance Due Rs. {money(s['due'])}")
        self.save_btn.configure(state="normal" if s["due"] > 0.004 else "disabled")
        pays = fdb.get_payments(s["id"])
        self._pays = pays
        self.table.load([(p["pay_date"], money(p["amount"]), "At the sale" if p["at_sale"] else "Later payment",
                          " · ".join(x for x in (p["method"], p["notes"]) if x)) for p in pays],
                        iid_key=lambda i: pays[i]["id"])

    def full(self):
        _set(self.amount, f"{self.sale['due']:.2f}")

    def save(self):
        try:
            fdb.add_payment(self.sale["id"], self.date.get(), self.amount.get(), self.method.get(), self.notes.get())
        except ValidationError as e:
            show_invalid(self, "Buyer Payment", e, {"amount": self.amount, "date": self.date})
            return
        _set(self.amount, "")
        _set(self.notes, "")
        self.load()
        self.on_change()
        if self.sale["due"] <= 0.004:
            messagebox.showinfo("Buyer Payment", f"{self.sale['sale_no']} is now fully paid ✓", parent=self)

    def delete(self):
        iid = self.table.selected()
        p = next((x for x in self._pays if str(x["id"]) == str(iid)), None)
        if not p:
            return
        if not messagebox.askyesno("Delete payment", f"Delete the payment of Rs. {money(p['amount'])} on "
                                                     f"{p['pay_date']}?", parent=self):
            return
        try:
            fdb.delete_payment(p["id"])
        except ValidationError as e:
            show_invalid(self, "Delete payment", e)
            return
        self.load()
        self.on_change()


# =========================================================================== #
# Booster Stock & Usage ledger (+ Dosage Calculator)
# =========================================================================== #
class BoosterPanel(_Panel):
    def __init__(self, master, win):
        super().__init__(master, win)
        self.batch_id = None
        self.entry_id = None
        self.batch = None
        self._lines = []
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(4, weight=1)

        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew")
        ctk.CTkLabel(head, text="Booster Stock & Usage", font=title_font()).pack(side="left")
        ctk.CTkLabel(head, text="Batch:", font=ctk.CTkFont(size=14, weight="bold")).pack(side="left", padx=(24, 6))
        self.picker = BatchPicker(head, self._batch_chosen)
        self.picker.pack(side="left")
        self.batch_line = ctk.CTkLabel(head, text="", text_color="gray")
        self.batch_line.pack(side="left", padx=14)

        self.top = ctk.CTkFrame(self, fg_color="transparent")
        self.top.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        self.top.grid_columnconfigure(0, weight=1)

        # ---- entry form ----
        f = ctk.CTkFrame(self.top)
        f.grid(row=0, column=0, sticky="nsew")
        self.form_title = ctk.CTkLabel(f, text="New booster line", font=section_font())
        self.form_title.grid(row=0, column=0, columnspan=2, sticky="w", padx=10, pady=(8, 2))
        self.quick = ctk.CTkCheckBox(f, text="⚡ Quick Backfill (same booster, date +1 day)",
                                     fg_color=GREEN, hover_color=GREEN_HOVER)
        self.quick.grid(row=0, column=2, columnspan=2, sticky="e", padx=10)
        self._next_date = None

        def lab(text, r, c):
            ctk.CTkLabel(f, text=text).grid(row=r, column=c, sticky="e", padx=(10, 4), pady=3)

        lab("Date", 1, 0)
        self.date = DateEntry(f, width=110, command=self._recalc)
        self.date.grid(row=1, column=1, sticky="w")
        self.date.entry.bind("<FocusOut>", lambda e: self._recalc(), add="+")
        lab("Booster Name / Type", 1, 2)
        nb = ctk.CTkFrame(f, fg_color="transparent")
        nb.grid(row=1, column=3, sticky="w")
        self.name = ctk.CTkComboBox(nb, width=180, values=[""], state="readonly", command=lambda v: self._name_set())
        self.name.pack(side="left")
        _btn(nb, "+ Add New", self._add_type, width=80, ghost=True, height=28).pack(side="left", padx=(4, 0))
        self.name.set("")
        self.name._entry.bind("<FocusOut>", lambda e: self._name_set(), add="+")
        self.name._entry.bind("<KeyRelease>", lambda e: self._recalc(), add="+")
        lab("Unit", 2, 0)
        self.unit = ctk.CTkComboBox(f, width=110, values=list(fdb.BOOSTER_UNITS),
                                    command=lambda v: self._unit_changed())
        self.unit.set("ml")
        self.unit.grid(row=2, column=1, sticky="w")
        self.unit._entry.bind("<KeyRelease>", lambda e: self._unit_changed(), add="+")

        lab("Stock Received / Filled", 2, 2)
        self.received = qty_rule(ctk.CTkEntry(f, width=110, justify="center"))
        self.received.grid(row=2, column=3, sticky="w")
        lab("Amount Used", 3, 0)
        self.used = qty_rule(ctk.CTkEntry(f, width=110, justify="center"))
        self.used.grid(row=3, column=1, sticky="w")
        lab("Amount Wasted", 3, 2)
        self.wasted = qty_rule(ctk.CTkEntry(f, width=110, justify="center"))
        self.wasted.grid(row=3, column=3, sticky="w", padx=(0, 10))
        for e in (self.received, self.used, self.wasted):
            e.insert(0, "0")
            e.bind("<KeyRelease>", lambda ev: self._recalc(), add="+")
        lab("Notes", 4, 0)
        self.notes = ctk.CTkEntry(f, placeholder_text="optional")
        self.notes.grid(row=4, column=1, columnspan=3, sticky="ew", padx=(0, 10), pady=3)
        ctk.CTkLabel(f, text="Fractions welcome: 1/2 · 2 1/2 · 3 1/4 · 4 1/2 (or 2.5, 3.25 ...)",
                     text_color="gray").grid(row=5, column=1, columnspan=3, sticky="w")
        bb = ctk.CTkFrame(f, fg_color="transparent")
        bb.grid(row=6, column=0, columnspan=4, sticky="w", padx=10, pady=(6, 6))
        self.save_btn = _btn(bb, "💾 Save Line", self.save, width=130)
        self.save_btn.pack(side="left")
        _btn(bb, "Clear / New", self.new_entry, width=100, ghost=True).pack(side="left", padx=6)
        self.del_btn = _btn(bb, "Delete Line", self.delete, width=100, danger=True)
        self.del_btn.pack(side="left")

        bal = ctk.CTkFrame(f, fg_color=GREEN_LIGHT, corner_radius=10)
        bal.grid(row=7, column=0, columnspan=4, sticky="ew", padx=10, pady=(0, 10))
        ctk.CTkLabel(bal, text="Previous Balance", text_color="gray").pack(side="left", padx=(14, 6), pady=8)
        self.prev_val = ctk.CTkLabel(bal, text="—", font=ctk.CTkFont(size=16, weight="bold"))
        self.prev_val.pack(side="left")
        ctk.CTkLabel(bal, text="→  Remaining Balance", text_color="gray").pack(side="left", padx=(18, 6))
        self.bal_val = ctk.CTkLabel(bal, text="—", font=ctk.CTkFont(size=19, weight="bold"), text_color=GREEN)
        self.bal_val.pack(side="left")
        self.bal_msg = ctk.CTkLabel(bal, text="", text_color="#C62828", justify="left")
        self.bal_msg.pack(side="left", padx=14)

        # ---- dosage calculator (reference only) ----
        dc = ctk.CTkFrame(self.top, border_width=2, border_color=GREEN)
        dc.grid(row=0, column=1, sticky="nsew", padx=(12, 0))
        ctk.CTkLabel(dc, text="🧮  Dosage Calculator", font=section_font()).grid(row=0, column=0, columnspan=3,
                                                                                sticky="w", padx=12, pady=(8, 2))
        ctk.CTkLabel(dc, text="Current Live Chick Count").grid(row=1, column=0, sticky="w", padx=12)
        self.dc_live = ctk.CTkLabel(dc, text="—", font=ctk.CTkFont(size=15, weight="bold"))
        self.dc_live.grid(row=1, column=1, columnspan=2, sticky="w")
        ctk.CTkLabel(dc, text="Dosage Rate").grid(row=2, column=0, sticky="w", padx=12, pady=3)
        self.dc_rate = qty_rule(ctk.CTkEntry(dc, width=90, justify="center", placeholder_text="from label"))
        self.dc_rate.grid(row=2, column=1, sticky="w")
        self.dc_rate.bind("<KeyRelease>", lambda e: self._dose(), add="+")
        self.dc_unit = ctk.CTkLabel(dc, text="ml")
        self.dc_unit.grid(row=2, column=2, sticky="w", padx=(6, 12))
        ctk.CTkLabel(dc, text="Basis").grid(row=3, column=0, sticky="w", padx=12, pady=3)
        self.dc_basis = ctk.CTkSegmentedButton(dc, values=["per 1 chick", "per 1,000 chicks"], selected_color=GREEN,
                                               selected_hover_color=GREEN_HOVER, command=lambda v: self._dose())
        self.dc_basis.set("per 1,000 chicks")
        self.dc_basis.grid(row=3, column=1, columnspan=2, sticky="w", padx=(0, 12))
        res = ctk.CTkFrame(dc, fg_color=GREEN_LIGHT, corner_radius=8)
        res.grid(row=4, column=0, columnspan=3, sticky="ew", padx=12, pady=(6, 4))
        ctk.CTkLabel(res, text="Calculated Suggested Requirement (reference only)", text_color="gray").pack(
            anchor="w", padx=10, pady=(6, 0))
        self.dc_result = ctk.CTkLabel(res, text="—", font=ctk.CTkFont(size=20, weight="bold"), text_color=GREEN)
        self.dc_result.pack(anchor="w", padx=10, pady=(0, 6))
        ctk.CTkLabel(dc, text="Enter the rate from your own product label or veterinary instructions. Nothing is "
                              "pre-filled or suggested, and this figure is not saved — record what you actually "
                              "used and wasted in the ledger.", text_color="gray", wraplength=330,
                     justify="left").grid(row=5, column=0, columnspan=3, sticky="w", padx=12, pady=(0, 10))

        # ---- stock summary + ledger ----
        sh = ctk.CTkFrame(self, fg_color="transparent")
        sh.grid(row=2, column=0, sticky="ew", pady=(10, 0))
        ctk.CTkLabel(sh, text="Stock on hand (this batch)", font=section_font()).pack(side="left")
        self.stock = Table(self, [("name", "Booster", 200, "w"), ("unit", "Unit", 70, "center"),
                                  ("rec", "Received", 100, "e"), ("used", "Used", 100, "e"),
                                  ("waste", "Wasted", 100, "e"), ("bal", "Remaining", 110, "e"),
                                  ("last", "Last Entry", 100, "center")])
        self.stock.tree.configure(height=3)
        self.stock.grid(row=3, column=0, sticky="ew", pady=(4, 0))
        self.stock.tree.bind("<<TreeviewSelect>>", lambda e: self._stock_picked())
        lh = ctk.CTkFrame(self, fg_color="transparent")
        lh.grid(row=4, column=0, sticky="new", pady=(8, 0))
        ctk.CTkLabel(lh, text="Booster ledger", font=section_font()).pack(side="left")
        ctk.CTkLabel(lh, text="Show:").pack(side="left", padx=(16, 4))
        self.show_menu = ctk.CTkOptionMenu(lh, values=["All boosters"], width=200, fg_color=GREEN,
                                           button_color=GREEN_HOVER, button_hover_color=GREEN_HOVER,
                                           command=lambda v: self._load())
        self.show_menu.pack(side="left")
        ctk.CTkLabel(lh, text="Click a line to edit it", text_color="gray").pack(side="right")
        self.grid_rowconfigure(4, weight=0)
        self.grid_rowconfigure(5, weight=1)
        self.table = Table(self, [("date", "Date", 95, "center"), ("name", "Booster Name / Type", 170, "w"),
                                  ("unit", "Unit", 65, "center"), ("prev", "Previous Bal", 100, "e"),
                                  ("rec", "Stock Received", 110, "e"), ("used", "Amount Used", 100, "e"),
                                  ("waste", "Amount Wasted", 105, "e"), ("bal", "Remaining Balance", 130, "e"),
                                  ("notes", "Notes", 220, "w")])
        self.table.grid(row=5, column=0, sticky="nsew", pady=(4, 0))
        self.table.tree.bind("<<TreeviewSelect>>", lambda e: self._line_picked())
        self.empty = _empty_state(self, "💉", "No booster records yet",
                                  "Record the stock received (filled) first, then each day's amount used and "
                                  "wasted. The remaining balance is kept per booster.")
        self.no_batch = _empty_state(self, "🐣", "No batches yet",
                                     "Create a batch first — booster stock and usage are kept per batch.",
                                     "➕ Create a batch", lambda: self.win.open_batch(None))
        self.fields = {"date": self.date, "name": self.name, "unit": self.unit, "received": self.received,
                       "used": self.used, "wasted": self.wasted}
        for w in (self.date.entry, self.received, self.used, self.wasted, self.notes):
            w.bind("<Return>", lambda e: self.save(), add="+")

    # ---- loading ----
    def refresh(self):
        bs = self.picker.reload(self.batch_id)
        if not bs:
            self.batch_id = self.batch = None
            for w in (self.top, self.stock, self.table):
                w.grid_remove()
            self.empty.grid_forget()
            self.no_batch.grid(row=1, column=0, sticky="new", pady=(12, 0))
            self.batch_line.configure(text="")
            return
        self.no_batch.grid_forget()
        for w in (self.top, self.stock, self.table):
            w.grid()
        bid = self.picker.get_id()
        if bid != self.batch_id:
            self.entry_id = None
        self.batch_id = bid
        self._load()

    def select_batch(self, batch_id):
        self.batch_id = batch_id

    def _batch_chosen(self, bid):
        if bid != self.batch_id:
            self.batch_id = bid
            self.entry_id = None
            self.show_menu.set("All boosters")
            self._load()

    def _load(self):
        self.batch = b = fdb.get_batch(self.batch_id)
        self.batch_line.configure(text=f"Day {b['age_day']} · {b['live_count']:,} live"
                                       + ("  ·  COMPLETED" if b["status"] == "Completed" else ""))
        self.dc_live.configure(text=f"{b['live_count']:,} birds")
        stock = fdb.booster_stock(self.batch_id)
        self._stock = stock
        self.stock.load([(s["name"], s["unit"], fdb.fmt_qty(s["received"]), fdb.fmt_qty(s["used"]),
                          fdb.fmt_qty(s["wasted"]), fdb.fmt_qty(s["balance"]), s["last"]) for s in stock],
                        iid_key=lambda i: stock[i]["name"])
        self.name.configure(values=[t["booster_name"] for t in fdb.get_booster_types(active_only=True)] or [""])
        mine = [s["name"] for s in stock]
        self.show_menu.configure(values=["All boosters"] + mine)
        if self.show_menu.get() not in ["All boosters"] + mine:
            self.show_menu.set("All boosters")
        flt = None if self.show_menu.get() == "All boosters" else self.show_menu.get()
        rows = fdb.get_booster_ledger(self.batch_id, flt)
        rows.sort(key=lambda r: (r["entry_date"], r["id"]))
        self._lines = rows
        self.table.load([(r["entry_date"], r["booster_name"], r["unit"], fdb.fmt_qty(r["prev_balance"]),
                          fdb.fmt_qty(r["received"], True), fdb.fmt_qty(r["used"], True),
                          fdb.fmt_qty(r["wasted"], True), fdb.fmt_qty(r["balance"]), r["notes"]) for r in rows],
                        iid_key=lambda i: rows[i]["id"])
        if rows:
            self.empty.grid_forget()
            self.table.tree.see(str(rows[-1]["id"]))
        else:
            self.empty.grid(row=5, column=0, sticky="new", pady=(4, 0))
        if self.entry_id and any(r["id"] == self.entry_id for r in rows):
            self.table.tree.selection_set(str(self.entry_id))
        else:
            self.new_entry(keep_name=True)
        self._dose()

    # ---- form ----
    def new_entry(self, keep_name=False):
        self.entry_id = None
        if self.table.tree.selection():
            self.table.tree.selection_remove(self.table.tree.selection())
        if self._next_date:
            self.date.set(self._next_date)
            self._next_date = None
        else:
            self.date.set(date.today().isoformat())
        if not keep_name:
            self.name.set("")
        _clear_entries(self.received, self.used, self.wasted, value="0")
        _clear_entries(self.notes)
        self.form_title.configure(text="New booster line")
        self.save_btn.configure(text="💾 Save Line")
        self.del_btn.configure(state="disabled")
        self._name_set()

    def _stock_picked(self):
        iid = self.stock.selected()
        if iid:
            self.new_entry()
            self.name.set(iid)
            self._name_set()

    def _line_picked(self):
        iid = self.table.selected()
        r = next((x for x in self._lines if str(x["id"]) == iid), None)
        if not r or r["id"] == self.entry_id:
            return
        self.entry_id = r["id"]
        self.date.set(r["entry_date"])
        self.name.set(r["booster_name"])
        self.unit.set(r["unit"])
        _set(self.received, fdb.fmt_qty(r["received"]).replace(",", ""))
        _set(self.used, fdb.fmt_qty(r["used"]).replace(",", ""))
        _set(self.wasted, fdb.fmt_qty(r["wasted"]).replace(",", ""))
        _set(self.notes, r["notes"])
        self.form_title.configure(text=f"Editing {r['entry_date']} · {r['booster_name']}")
        self.save_btn.configure(text="💾 Save Changes")
        self.del_btn.configure(state="normal")
        self._unit_changed()

    def _name_set(self):
        name = self.name.get().strip()
        if name and self.batch_id:
            _, unit = fdb.booster_prev_balance(self.batch_id, name, date.today().isoformat(), self.entry_id)
            if unit is None:
                unit = fdb.booster_type_unit(name)          # the registry's default unit
            if unit is None:
                unit = next((u for n, u in fdb.booster_names(self.batch_id) if n.lower() == name.lower()), None)
            if unit:
                self.unit.set(unit)
        self._unit_changed()

    def _add_type(self):
        def done(tid, name):
            self.win.data_changed()
            self.name.configure(values=[t["booster_name"] for t in fdb.get_booster_types(active_only=True)])
            self.name.set(name)
            self._name_set()
        BoosterTypeDialog(self.win, None, on_done=done)

    def _unit_changed(self):
        self.dc_unit.configure(text=self.unit.get().strip() or "unit")
        self._recalc()
        self._dose()

    def _recalc(self):
        if not self.batch_id:
            return
        name = self.name.get().strip()
        d = self.date.get()
        try:
            date.fromisoformat(d)
        except ValueError:
            return
        if not name:
            self.prev_val.configure(text="—")
            self.bal_val.configure(text="—", text_color=GREEN)
            self.bal_msg.configure(text="Choose or type the booster name.", text_color="gray")
            return
        prev, unit = fdb.booster_prev_balance(self.batch_id, name, d, self.entry_id)
        u = self.unit.get().strip()
        self.prev_val.configure(text=f"{fdb.fmt_qty(prev)} {u}")
        try:
            bal = prev + fdb.parse_qty(self.received.get()) - fdb.parse_qty(self.used.get()) - \
                fdb.parse_qty(self.wasted.get())
        except ValidationError:
            self.bal_val.configure(text="—")
            self.bal_msg.configure(text="Use numbers like 2.5 or 2 1/2.", text_color="#C62828")
            return
        self.bal_val.configure(text=f"{fdb.fmt_qty(bal)} {u}", text_color="#C62828" if bal < -1e-9 else GREEN)
        msg = ""
        if bal < -1e-9:
            msg = "Stock can't go below 0 — record the stock received first."
        elif unit and u and unit.lower() != u.lower():
            msg = f"This booster is tracked in '{unit}' in this batch."
        self.bal_msg.configure(text=msg, text_color="#C62828")

    def _dose(self):
        if not self.batch:
            return
        try:
            rate = fdb.parse_qty(self.dc_rate.get(), allow_blank="none")
        except ValidationError:
            self.dc_result.configure(text="Check the rate", text_color="#C62828")
            return
        if not rate:
            self.dc_result.configure(text="—", text_color=GREEN)
            return
        basis = 1000 if self.dc_basis.get() == "per 1,000 chicks" else 1
        need = fdb.dosage_requirement(self.batch["live_count"], rate, basis)
        u = self.unit.get().strip() or "unit"
        txt = f"{need:,.3f}".rstrip("0").rstrip(".")
        self.dc_result.configure(text=f"{txt} {u}", text_color=GREEN)

    def save(self):
        if not self.batch_id:
            return
        try:
            fdb.save_booster(self.entry_id, self.batch_id, self.date.get(), self.name.get(), self.unit.get(),
                             self.received.get(), self.used.get(), self.wasted.get(), self.notes.get())
        except ValidationError as e:
            show_invalid(self.win, "Booster Stock & Usage", e, self.fields)
            return
        quick = bool(self.quick.get())
        if quick:
            self._next_date = min(date.fromisoformat(self.date.get()) + timedelta(days=1),
                                  date.today()).isoformat()
        self.entry_id = None
        self.win.data_changed()
        if quick:
            self.used.focus_set()
            self.used.select_range(0, "end")

    def delete(self):
        if not self.entry_id:
            return
        r = next(x for x in self._lines if x["id"] == self.entry_id)
        if not messagebox.askyesno("Delete line", f"Delete the {r['booster_name']} line of {r['entry_date']}?\n\n"
                                                  "Later balances will be recalculated.", parent=self.win):
            return
        try:
            fdb.delete_booster(self.entry_id)
        except ValidationError as e:
            show_invalid(self.win, "Delete line", e)
            return
        self.entry_id = None
        self.win.data_changed()


# =========================================================================== #
# Farm Costs & Internal Running Balance
# =========================================================================== #
NOT_SYNCED = "Internal Farm Ledger Balance — Not Synced to Company Finance"


class CostsPanel(_Panel):
    def __init__(self, master, win):
        super().__init__(master, win)
        self.entry_id = None
        self._rows = []
        self._auto_amount = False
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(4, weight=1)

        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew")
        ctk.CTkLabel(head, text="Farm Costs & Balance", font=title_font()).pack(side="left")
        ctk.CTkLabel(head, text="🔒 " + NOT_SYNCED, text_color=ADJ_COLOUR,
                     font=ctk.CTkFont(weight="bold")).pack(side="left", padx=16)
        _btn(head, "Categories…", self.categories, width=120, ghost=True).pack(side="right")

        cards = ctk.CTkFrame(self, fg_color="transparent")
        cards.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        self.cards = {}
        for i, t in enumerate(("Farm Opening Balance", "Farm Overall Ledger Balance", "Selected Batch Ledger Balance",
                               "Total Expenses / Receipts")):
            cards.grid_columnconfigure(i, weight=1)
            fr = ctk.CTkFrame(cards, corner_radius=10)
            fr.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 8, 0))
            ctk.CTkLabel(fr, text=t, text_color="gray").pack(anchor="w", padx=14, pady=(8, 0))
            v = ctk.CTkLabel(fr, text="—", font=ctk.CTkFont(size=19, weight="bold"))
            v.pack(anchor="w", padx=14)
            sub = ctk.CTkLabel(fr, text="", text_color="gray", font=ctk.CTkFont(size=11))
            sub.pack(anchor="w", padx=14, pady=(0, 8))
            self.cards[t] = (v, sub)
            if i == 0:
                _btn(fr, "Set…", self.set_opening, width=56, ghost=True, height=24).place(relx=1.0, rely=1.0, x=-10,
                                                                                         y=-8, anchor="se")

        # ---- entry form ----
        f = self.form = ctk.CTkFrame(self)
        f.grid(row=2, column=0, sticky="ew", pady=(10, 0))
        self.form_title = ctk.CTkLabel(f, text="New farm entry", font=section_font())
        self.form_title.grid(row=0, column=0, columnspan=4, sticky="w", padx=10, pady=(8, 2))
        qf = ctk.CTkFrame(f, fg_color="transparent")
        qf.grid(row=0, column=4, columnspan=4, sticky="e", padx=10)
        self.quick = ctk.CTkCheckBox(qf, text="⚡ Quick Backfill (keep scope, batch, category & note; next date:)",
                                     fg_color=GREEN, hover_color=GREEN_HOVER)
        self.quick.pack(side="left")
        self.quick_step = ctk.CTkSegmentedButton(qf, values=["Same date", "+1 day"], selected_color=GREEN,
                                                 selected_hover_color=GREEN_HOVER)
        self.quick_step.set("+1 day")
        self.quick_step.pack(side="left", padx=6)
        self._next_date = None

        def lab(text, r, c):
            ctk.CTkLabel(f, text=text).grid(row=r, column=c, sticky="e", padx=(10, 4), pady=3)

        lab("Date", 1, 0)
        self.date = DateEntry(f, width=110)
        self.date.grid(row=1, column=1, sticky="w")
        lab("Scope", 1, 2)
        self.scope = ctk.CTkSegmentedButton(f, values=["Specific Batch", "Farm Overall"], selected_color=GREEN,
                                            selected_hover_color=GREEN_HOVER, command=lambda v: self._scope_changed())
        self.scope.set("Specific Batch")
        self.scope.grid(row=1, column=3, sticky="w")
        lab("Batch", 1, 4)
        self.batch = BatchPicker(f, lambda bid: self._update_cards(), width=200)
        self.batch.grid(row=1, column=5, sticky="w")
        lab("Category", 2, 0)
        self.category = ctk.CTkOptionMenu(f, values=["—"], width=240, fg_color=GREEN, button_color=GREEN_HOVER,
                                          button_hover_color=GREEN_HOVER, command=lambda v: self._calc())
        self.category.grid(row=2, column=1, columnspan=2, sticky="w")
        lab("Description", 2, 3)
        self.desc = ctk.CTkEntry(f, width=330, placeholder_text="e.g. Finisher 2x50=100 x 12150")
        self.desc.grid(row=2, column=4, columnspan=3, sticky="ew")
        lab("Quantity", 3, 0)
        qf = ctk.CTkFrame(f, fg_color="transparent")
        qf.grid(row=3, column=1, columnspan=2, sticky="w")
        self.qty = qty_rule(ctk.CTkEntry(qf, width=80, justify="center", placeholder_text="optional"))
        self.qty.pack(side="left")
        ctk.CTkLabel(qf, text="×  Unit Price").pack(side="left", padx=6)
        self.price = add_input_rule(ctk.CTkEntry(qf, width=100, justify="right", placeholder_text="optional"),
                                    "money")
        self.price.pack(side="left")
        for e in (self.qty, self.price):
            e.bind("<KeyRelease>", lambda ev: self._calc(), add="+")
        lab("Expense / Outflow (Rs.)", 3, 3)
        self.outflow = add_input_rule(ctk.CTkEntry(f, width=130, justify="right"), "money")
        self.outflow.grid(row=3, column=4, sticky="w")
        lab("Receipt / Inflow (Rs.)", 3, 5)
        self.inflow = add_input_rule(ctk.CTkEntry(f, width=130, justify="right"), "money")
        self.inflow.grid(row=3, column=6, sticky="w", padx=(0, 10))
        for e in (self.outflow, self.inflow):
            e.bind("<Key>", lambda ev: self._typed_amount(ev), add="+")
        lab("Payment Note / Method", 4, 0)
        self.note = ctk.CTkEntry(f, width=330, placeholder_text="cash · bank · cheque no · paid by ...")
        self.note.grid(row=4, column=1, columnspan=3, sticky="w")
        self.calc_hint = ctk.CTkLabel(f, text="Qty × Unit Price fills the amount — or type a lump sum directly.",
                                      text_color="gray")
        self.calc_hint.grid(row=4, column=4, columnspan=3, sticky="w")
        bb = ctk.CTkFrame(f, fg_color="transparent")
        bb.grid(row=5, column=0, columnspan=8, sticky="w", padx=10, pady=(6, 10))
        self.save_btn = _btn(bb, "💾 Save Entry", self.save, width=130)
        self.save_btn.pack(side="left")
        _btn(bb, "Clear / New", self.new_entry, width=100, ghost=True).pack(side="left", padx=6)
        self.del_btn = _btn(bb, "Delete Entry", self.delete, width=110, danger=True)
        self.del_btn.pack(side="left")
        self.fields = {"date": self.date, "outflow": self.outflow, "qty": self.qty, "price": self.price}
        for w in (self.date.entry, self.desc, self.qty, self.price, self.outflow, self.inflow, self.note):
            w.bind("<Return>", lambda e: self.save(), add="+")

        # ---- ledger ----
        lh = ctk.CTkFrame(self, fg_color="transparent")
        lh.grid(row=3, column=0, sticky="ew", pady=(10, 0))
        ctk.CTkLabel(lh, text="Farm ledger", font=section_font()).pack(side="left")
        ctk.CTkLabel(lh, text="View:").pack(side="left", padx=(16, 4))
        self.view = BatchPicker(lh, lambda v: self._load(), extra=("All entries", "Farm Overall only"), width=220)
        self.view.pack(side="left")
        self.view_sum = ctk.CTkLabel(lh, text="", text_color="gray")
        self.view_sum.pack(side="left", padx=12)
        ctk.CTkLabel(lh, text="Click a line to edit it  ·  blue = bird-sale receipt (managed in Bird Sales)",
                     text_color="gray").pack(
            side="right")
        self.table = Table(self, [("date", "Date", 100, "center"), ("scope", "Batch / Scope", 120, "w"),
                                  ("cat", "Category", 200, "w"), ("desc", "Description", 240, "w"),
                                  ("qty", "Qty", 60, "e"), ("price", "Unit Price", 95, "e"),
                                  ("out", "Expense (Rs.)", 120, "e"), ("in", "Receipt (Rs.)", 115, "e"),
                                  ("fbal", "Farm Balance", 125, "e"), ("bbal", "Batch Balance", 125, "e"),
                                  ("note", "Payment Note", 110, "w")], shrink=False)
        hs = ctk.CTkScrollbar(self.table, orientation="horizontal", command=self.table.tree.xview)
        self.table.tree.configure(xscrollcommand=hs.set)
        hs.grid(row=1, column=0, sticky="ew")
        self.table.grid(row=4, column=0, sticky="nsew", pady=(4, 0))
        self.table.tree.bind("<<TreeviewSelect>>", lambda e: self._line_picked())
        self.empty = _empty_state(self, "💰", "No farm entries yet",
                                  "Record farm expenses (chicks, feed, medicine, litter ...) and receipts (bird sales "
                                  "...). Set the Farm Opening Balance first if the farm already had money in hand.")
        self.new_entry()

    # ---- loading ----
    def refresh(self):
        self.batch.reload()
        self.view.reload()
        cats = fdb.get_categories()
        self._cats = {c["name"]: c for c in cats}
        keep = self.category.get()
        self.category.configure(values=list(self._cats) or ["—"])
        if keep not in self._cats:
            self.category.set(next(iter(self._cats), "—"))
        self._scope_changed(load=False)
        self._load()

    def select_batch(self, batch_id):
        pass

    def _load(self):
        v = self.view.get_id()
        flt = None if v == "All entries" else "FARM" if v == "Farm Overall only" else v
        rows, brought = fdb.get_ledger_entries(flt)
        self._rows = rows
        self.table.load([(r["entry_date"], r["scope_text"], r["category"], r["description"],
                          fdb.fmt_qty(r["qty"]) if r["qty"] is not None else "",
                          money(r["unit_price"]) if r["unit_price"] is not None else "",
                          money(r["outflow"]) if r["outflow"] else "", money(r["inflow"]) if r["inflow"] else "",
                          money(r["farm_balance"]), money(r["batch_balance"]) if r["batch_balance"] is not None
                          else "", r["payment_note"]) for r in rows],
                        iid_key=lambda i: rows[i]["id"],
                        tag_fn=lambda i: "sale" if rows[i].get("source") == "BIRD_SALE" else None)
        self.table.tree.tag_configure("sale", foreground=SALE_COLOUR)
        o = sum(r["outflow"] for r in rows)
        i = sum(r["inflow"] for r in rows)
        self.view_sum.configure(text=f"{len(rows)} entr{'y' if len(rows) == 1 else 'ies'} · expenses Rs. {money(o)}"
                                     f" · receipts Rs. {money(i)}" if rows else "")
        if rows:
            self.empty.grid_forget()
            self.table.tree.see(str(rows[-1]["id"]))
        else:
            self.empty.grid(row=4, column=0, sticky="new", pady=(4, 0))
        if self.entry_id and any(r["id"] == self.entry_id for r in rows):
            self.table.tree.selection_set(str(self.entry_id))
        self._update_cards()

    def _card_batch(self):
        v = self.view.get_id()
        if isinstance(v, int):
            return v
        return self.batch.get_id() if isinstance(self.batch.get_id(), int) else None

    def _update_cards(self):
        bid = self._card_batch()
        bal = fdb.ledger_balances(bid)

        def show(t, value, sub, signed=True):
            v, s = self.cards[t]
            v.configure(text=f"Rs. {money(value)}", text_color="#C62828" if signed and value < 0 else
                        ("gray10", "gray90"))
            s.configure(text=sub)
        show("Farm Opening Balance", bal["opening"], "optional · set once")
        show("Farm Overall Ledger Balance", bal["farm_balance"], NOT_SYNCED)
        b = fdb.get_batch(bid) if bid else None
        show("Selected Batch Ledger Balance", bal["batch_balance"],
             (f"{b['batch_code']}: receipts {money(bal['batch_in'])} − expenses {money(bal['batch_out'])}"
              if b else "no batch selected") + " · internal only")
        v, s = self.cards["Total Expenses / Receipts"]
        v.configure(text=f"{money(bal['expenses'])} / {money(bal['receipts'])}", text_color=("gray10", "gray90"))
        s.configure(text="all farm entries (Rs.)")

    # ---- form ----
    def _scope_changed(self, load=True):
        batch = self.scope.get() == "Specific Batch"
        self.batch.configure(state="normal" if batch and self.batch.map else "disabled")

    def new_entry(self, keep=False):
        self.entry_id = None
        if self.table.tree.selection():
            self.table.tree.selection_remove(self.table.tree.selection())
        if self._next_date:
            self.date.set(self._next_date)
            self._next_date = None
        else:
            self.date.set(date.today().isoformat())
        _clear_entries(self.desc, self.qty, self.price, self.outflow, self.inflow)
        if not keep:
            _clear_entries(self.note)
        self._auto_amount = False
        self.form_title.configure(text="New farm entry")
        self.save_btn.configure(text="💾 Save Entry")
        self.del_btn.configure(state="disabled")

    def _typed_amount(self, ev):
        if ev.keysym not in ("Tab", "Return", "Shift_L", "Shift_R"):
            self._auto_amount = False

    def _calc(self):
        """Qty × Unit Price → the amount box (Receipt for receipt categories, otherwise Expense)."""
        try:
            q = fdb.parse_qty(self.qty.get(), allow_blank="none")
        except ValidationError:
            q = None
        p = self.price.get().replace(",", "").strip()
        try:
            p = float(p) if p else None
        except ValueError:
            p = None
        cat = getattr(self, "_cats", {}).get(self.category.get())
        receipt = bool(cat and cat["kind"] == "Receipt")
        if q is not None and p is not None:
            amt = round(q * p, 2)
            tgt, other = (self.inflow, self.outflow) if receipt else (self.outflow, self.inflow)
            _set(tgt, f"{amt:.2f}")
            if self._auto_amount or not other.get():
                _set(other, "")
            self._auto_amount = True
            self.calc_hint.configure(text=f"{fdb.fmt_qty(q)} × {money(p)} = Rs. {money(amt)} → "
                                          + ("Receipt" if receipt else "Expense"), text_color=GREEN)
        else:
            self.calc_hint.configure(text="Qty × Unit Price fills the amount — or type a lump sum directly.",
                                     text_color="gray")

    def _line_picked(self):
        iid = self.table.selected()
        r = next((x for x in self._rows if str(x["id"]) == iid), None)
        if not r or r["id"] == self.entry_id:
            return
        self.entry_id = r["id"]
        self.date.set(r["entry_date"])
        self.scope.set("Specific Batch" if r["batch_id"] else "Farm Overall")
        if r["batch_id"]:
            self.batch.reload(r["batch_id"])
        self._scope_changed()
        if r["category"] not in self._cats:            # a hidden category: still show it on its own entries
            self._cats[r["category"]] = {"id": r["category_id"], "kind": r["category_kind"], "name": r["category"]}
            self.category.configure(values=list(self._cats))
        self.category.set(r["category"])
        _set(self.desc, r["description"])
        _set(self.qty, fdb.fmt_qty(r["qty"]).replace(",", "") if r["qty"] is not None else "")
        _set(self.price, f"{r['unit_price']:.2f}" if r["unit_price"] is not None else "")
        _set(self.outflow, f"{r['outflow']:.2f}" if r["outflow"] else "")
        _set(self.inflow, f"{r['inflow']:.2f}" if r["inflow"] else "")
        _set(self.note, r["payment_note"])
        self._auto_amount = False
        self.form_title.configure(text=f"Editing {r['entry_date']} · {r['category']}")
        self.save_btn.configure(text="💾 Save Changes")
        self.del_btn.configure(state="normal")
        self._update_cards()

    def save(self):
        cat = self._cats.get(self.category.get())
        batch = self.scope.get() == "Specific Batch"
        bid = self.batch.get_id() if batch else None
        try:
            fdb.save_ledger(self.entry_id, self.date.get(), "BATCH" if batch else "FARM",
                            bid if isinstance(bid, int) else None, cat["id"] if cat else None, self.desc.get(),
                            self.qty.get(), self.price.get(), self.outflow.get(), self.inflow.get(), self.note.get())
        except ValidationError as e:
            show_invalid(self.win, "Farm Costs & Balance", e, self.fields)
            return
        quick = bool(self.quick.get())
        if quick:
            d = date.fromisoformat(self.date.get())
            if self.quick_step.get() == "+1 day":
                d = min(d + timedelta(days=1), date.today())
            self._next_date = d.isoformat()
        self.new_entry(keep=quick)
        self.win.data_changed()
        if quick:
            self.desc.focus_set()

    def delete(self):
        if not self.entry_id:
            return
        r = next(x for x in self._rows if x["id"] == self.entry_id)
        if not messagebox.askyesno("Delete entry", f"Delete {r['entry_date']} · {r['category']} · "
                                                   f"{r['description'] or ''}?", parent=self.win):
            return
        fdb.delete_ledger(self.entry_id)
        self.new_entry()
        self.win.data_changed()

    def set_opening(self):
        cur = fdb.get_opening_balance()
        d = ctk.CTkInputDialog(title="Farm Opening Balance",
                               text=f"Farm Opening Balance (Rs.) — money the farm had before the first ledger entry.\n"
                                    f"Current: Rs. {money(cur)}   (use a minus sign for a deficit)")
        try:
            d.geometry(f"+{self.win.winfo_rootx() + 400}+{self.win.winfo_rooty() + 200}")
        except Exception:
            pass
        v = d.get_input()
        if v is None:
            return
        try:
            fdb.set_opening_balance(v)
        except ValidationError as e:
            show_invalid(self.win, "Farm Opening Balance", e)
            return
        self.win.data_changed()

    def categories(self):
        CategoriesDialog(self.win, on_change=self.win.data_changed)


class CategoriesDialog(ctk.CTkToplevel):
    def __init__(self, master, on_change):
        super().__init__(master)
        self.on_change = on_change
        self.cat_id = None
        self.title("Farm Categories")
        self.geometry("620x500")
        self.transient(master)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        ctk.CTkLabel(self, text="Farm Categories", font=section_font()).grid(row=0, column=0, sticky="w", padx=14,
                                                                            pady=(12, 4))
        self.table = Table(self, [("name", "Category", 260, "w"), ("kind", "Type", 80, "center"),
                                  ("status", "Shown", 70, "center"), ("uses", "Entries", 70, "e")])
        self.table.grid(row=1, column=0, sticky="nsew", padx=14)
        self.table.tree.bind("<<TreeviewSelect>>", lambda e: self._picked())
        f = ctk.CTkFrame(self)
        f.grid(row=2, column=0, sticky="ew", padx=14, pady=10)
        ctk.CTkLabel(f, text="Name").grid(row=0, column=0, padx=(10, 4), pady=6)
        self.name = ctk.CTkEntry(f, width=230)
        self.name.grid(row=0, column=1, pady=6)
        ctk.CTkLabel(f, text="Type").grid(row=0, column=2, padx=(10, 4))
        self.kind = ctk.CTkSegmentedButton(f, values=list(fdb.CATEGORY_KINDS), selected_color=GREEN,
                                           selected_hover_color=GREEN_HOVER)
        self.kind.set("Expense")
        self.kind.grid(row=0, column=3, padx=(0, 10))
        bb = ctk.CTkFrame(f, fg_color="transparent")
        bb.grid(row=1, column=0, columnspan=4, sticky="w", padx=10, pady=(0, 10))
        self.save_btn = _btn(bb, "➕ Add", self.save, width=100)
        self.save_btn.pack(side="left")
        _btn(bb, "New", self.clear, width=70, ghost=True).pack(side="left", padx=6)
        self.hide_btn = _btn(bb, "Hide", self.toggle, width=80, ghost=True)
        self.hide_btn.pack(side="left")
        self.del_btn = _btn(bb, "Delete", self.delete, width=80, danger=True)
        self.del_btn.pack(side="left", padx=6)
        ctk.CTkLabel(self, text="Type decides where Qty × Unit Price goes (Receipt → Receipt / Inflow). A used "
                                "category can't be deleted — hide it instead.", text_color="gray", wraplength=580,
                     justify="left").grid(row=3, column=0, sticky="w", padx=14, pady=(0, 12))
        self.load()
        self.clear()
        self.after(50, self._place)

    def _place(self):
        m = self.master
        try:
            x = m.winfo_rootx() + (m.winfo_width() - 620) // 2
            y = m.winfo_rooty() + (m.winfo_height() - 500) // 2
            self.geometry(f"+{max(x, 0)}+{max(y, 0)}")
            self.lift()
            self.grab_set()
        except Exception:
            pass

    def load(self):
        cats = fdb.get_categories(include_hidden=True)
        self._cats = {str(c["id"]): c for c in cats}
        self.table.load([(c["name"], c["kind"], "Yes" if c["active"] else "Hidden", c["uses"]) for c in cats],
                        iid_key=lambda i: cats[i]["id"])

    def clear(self):
        self.cat_id = None
        _set(self.name, "")
        self.kind.set("Expense")
        self.save_btn.configure(text="➕ Add")
        self.hide_btn.configure(state="disabled")
        self.del_btn.configure(state="disabled")
        if self.table.tree.selection():
            self.table.tree.selection_remove(self.table.tree.selection())

    def _picked(self):
        c = self._cats.get(self.table.selected() or "")
        if not c:
            return
        self.cat_id = c["id"]
        _set(self.name, c["name"])
        self.kind.set(c["kind"])
        self.save_btn.configure(text="💾 Save")
        self.hide_btn.configure(state="normal", text="Hide" if c["active"] else "Show")
        self.del_btn.configure(state="normal")

    def save(self):
        active = self._cats[str(self.cat_id)]["active"] if self.cat_id else 1
        try:
            fdb.save_category(self.cat_id, self.name.get(), self.kind.get(), active)
        except ValidationError as e:
            show_invalid(self, "Farm Categories", e, {"name": self.name})
            return
        self.load()
        self.clear()
        self.on_change()

    def toggle(self):
        c = self._cats.get(str(self.cat_id))
        if c:
            fdb.save_category(c["id"], c["name"], c["kind"], not c["active"])
            self.load()
            self.clear()
            self.on_change()

    def delete(self):
        c = self._cats.get(str(self.cat_id))
        if not c or not messagebox.askyesno("Delete category", f"Delete '{c['name']}'?", parent=self):
            return
        try:
            fdb.delete_category(c["id"])
        except ValidationError as e:
            show_invalid(self, "Delete category", e)
            return
        self.load()
        self.clear()
        self.on_change()


# =========================================================================== #
# Farm Reports
# =========================================================================== #
class ReportsPanel(_Panel):
    def __init__(self, master, win):
        super().__init__(master, win)
        self.index = 0
        self.result = None
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(2, weight=1)
        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, columnspan=2, sticky="ew")
        ctk.CTkLabel(head, text="Farm Reports", font=title_font()).pack(side="left")
        ctk.CTkLabel(head, text="Farm records only — not part of the company Reports Center or Month-End",
                     text_color="gray").pack(side="left", padx=14)

        left = ctk.CTkFrame(self, width=250)
        left.grid(row=1, column=0, rowspan=2, sticky="nsw", padx=(0, 12), pady=(8, 0))
        left.grid_propagate(False)
        left.grid_columnconfigure(0, weight=1)
        self.rbuttons = []
        for i, name in enumerate(frep.REPORTS):
            b = ctk.CTkButton(left, text=f"{i + 1}. {name}" if i < 6 else name, anchor="w", height=48,
                              fg_color="transparent", text_color=("gray15", "gray90"), hover_color=GREEN_LIGHT,
                              command=lambda n=i: self.pick(n))
            b._text_label.configure(wraplength=215, justify="left")
            b.grid(row=i, column=0, sticky="ew", padx=8, pady=(10 if i == 0 else 2, 2))
            self.rbuttons.append(b)

        fb = ctk.CTkFrame(self)
        fb.grid(row=1, column=1, sticky="ew", pady=(8, 0))
        ctk.CTkLabel(fb, text="Batch").pack(side="left", padx=(10, 4), pady=8)
        self.batch = BatchPicker(fb, lambda v: self.run(), extra=("All Batches",), width=200)
        self.batch.pack(side="left")
        ctk.CTkLabel(fb, text="From").pack(side="left", padx=(14, 4))
        self.d_from = DateEntry(fb, width=105, command=self.run)
        self.d_from.pack(side="left")
        ctk.CTkLabel(fb, text="To").pack(side="left", padx=(10, 4))
        self.d_to = DateEntry(fb, width=105, command=self.run)
        self.d_to.pack(side="left")
        self.d_to.set(date.today().isoformat())
        _btn(fb, "All Time", self.all_time, width=80, ghost=True).pack(side="left", padx=(8, 0))
        _btn(fb, "This Month", self.this_month, width=90, ghost=True).pack(side="left", padx=4)
        _btn(fb, "▶ Run", self.run, width=70).pack(side="left", padx=4)

        self.body = ctk.CTkFrame(self, fg_color="transparent")
        self.body.grid(row=2, column=1, sticky="nsew", pady=(8, 0))
        self.body.grid_columnconfigure(0, weight=1)
        self.body.grid_rowconfigure(4, weight=1)
        self.r_title = ctk.CTkLabel(self.body, text="", font=section_font())
        self.r_title.grid(row=0, column=0, sticky="w")
        xb = ctk.CTkFrame(self.body, fg_color="transparent")
        xb.grid(row=0, column=0, sticky="e")
        _btn(xb, "📗 Export Excel", self.export, width=125).pack(side="left", padx=4)
        _btn(xb, "📗 Export All 6 Reports", self.export_all, width=170).pack(side="left", padx=4)
        _btn(xb, "🖨 Print / PDF", self.pdf, width=120).pack(side="left", padx=(4, 0))
        import clean_report
        self.r_band = clean_report.band(self.body)
        self.r_band.grid(row=1, column=0, sticky="ew", pady=(4, 6), ipady=6)
        self.r_summary = clean_report.SummaryBlock(self.body)
        self.r_summary.grid(row=5, column=0, sticky="ew", pady=(8, 0))
        self.ov_box = ctk.CTkFrame(self.body, fg_color=GREEN_LIGHT, corner_radius=8)
        self.ov_box.grid(row=2, column=0, sticky="w", pady=(0, 4))
        self.ov_on = ctk.CTkCheckBox(self.ov_box, text="Include Shared Farm Overall Costs", fg_color=GREEN,
                                     hover_color=GREEN_HOVER, command=self.run)
        self.ov_on.pack(side="left", padx=12, pady=8)
        self.ov_method = ctk.CTkSegmentedButton(self.ov_box, values=["Equal split", "Custom % per batch"],
                                                selected_color=GREEN, selected_hover_color=GREEN_HOVER,
                                                command=lambda v: self.run())
        self.ov_method.set("Equal split")
        self.ov_method.pack(side="left", padx=6)
        self.ov_pct = add_input_rule(ctk.CTkEntry(self.ov_box, width=70, justify="right", placeholder_text="%"),
                                     "money")
        self.ov_pct.pack(side="left", padx=6)
        self.ov_pct.bind("<Return>", lambda e: self.run(), add="+")
        ctk.CTkLabel(self.ov_box, text="(Farm Overall expenses of the period)", text_color="gray").pack(
            side="left", padx=(2, 10))
        self.ov_box.grid_remove()
        self.tab_sel = ctk.CTkSegmentedButton(self.body, values=["Main"], selected_color=GREEN,
                                              selected_hover_color=GREEN_HOVER, command=lambda v: self._show_table())
        self.tab_sel.grid(row=3, column=0, sticky="w")
        self.table = None
        self.r_note = ctk.CTkLabel(self.body, text="", text_color="gray", justify="left", wraplength=1000)
        self.r_note.grid(row=6, column=0, sticky="w", pady=(4, 0))
        self.pick(0, run=False)

    def refresh(self):
        self.batch.reload()
        self.run()

    def select_batch(self, batch_id):
        pass

    def pick(self, i, run=True):
        self.index = i
        for j, b in enumerate(self.rbuttons):
            on = j == i
            b.configure(fg_color=GREEN if on else "transparent", text_color="white" if on else ("gray15", "gray90"),
                        hover_color=GREEN_HOVER if on else GREEN_LIGHT)
        if run:
            self.run()

    def all_time(self):
        self.d_from.set("")
        self.d_to.set(date.today().isoformat())
        self.run()

    def this_month(self):
        t = date.today()
        self.d_from.set(t.replace(day=1).isoformat())
        self.d_to.set(t.isoformat())
        self.run()

    def _opts(self):
        try:
            pct = float(self.ov_pct.get().replace(",", "") or 0)
        except ValueError:
            pct = 0.0
        return {"overhead": bool(self.ov_on.get()),
                "method": "equal" if self.ov_method.get() == "Equal split" else "percent", "percent": pct}

    def _args(self):
        bid = self.batch.get_id()
        bid = bid if isinstance(bid, int) else None
        out = []
        for w, label in ((self.d_from, "From"), (self.d_to, "To")):
            v = w.get()
            if v:
                try:
                    date.fromisoformat(v)
                except ValueError:
                    raise ValidationError(f"{label} date must be YYYY-MM-DD (or leave it blank).")
            out.append(v or None)
        if out[0] and out[1] and out[0] > out[1]:
            raise ValidationError("The From date is after the To date.")
        return bid, out[0], out[1]

    def run(self):
        try:
            args = self._args()
        except ValidationError as e:
            show_invalid(self.win, "Farm Reports", e)
            return
        self.result = res = frep.build(self.index, *args, opts=self._opts())
        if self.index == frep.PROFIT_INDEX:
            self.ov_box.grid()
        else:
            self.ov_box.grid_remove()
        self.r_title.configure(text="")          # the title is on the band below
        self.r_band.configure(text=f"   {res['title']}   ·   {res.get('subtitle') or ''}".rstrip(" ·"))
        self.r_summary.show(res.get("summary", []), frep.fmt)
        self.r_note.configure(text=res.get("note", ""))
        tabs = ["Main"] + [t for t, _ in res.get("tables", [])]
        self.tab_sel.configure(values=tabs)
        self.tab_sel.set("Main")
        if len(tabs) > 1:
            self.tab_sel.grid()
        else:
            self.tab_sel.grid_remove()
        self._show_table()

    def _show_table(self):
        res = self.result
        name = self.tab_sel.get()
        sub = res if name == "Main" else dict(res.get("tables", [])).get(name, res)
        if self.table is not None:
            self.table.destroy()
        cols = sub["columns"]
        anchors = {"text": "w", "date": "center"}
        self.table = Table(self.body, [(k, h, max(int(w * 9.5), 60), anchors.get(kind, "e"))
                                       for k, h, kind, w in cols], shrink=False)
        self.table.grid(row=4, column=0, sticky="nsew", pady=(4, 0))
        self.table.tree.tag_configure("adjust", foreground=ADJ_COLOUR)
        self.table.tree.tag_configure("sale", foreground=SALE_COLOUR)
        self.table.tree.tag_configure("total", font=("TkDefaultFont", 10, "bold"))
        hs = ctk.CTkScrollbar(self.table, orientation="horizontal", command=self.table.tree.xview)
        self.table.tree.configure(xscrollcommand=hs.set)
        hs.grid(row=1, column=0, sticky="ew")
        rows = sub["rows"]
        tag = res.get("row_tag") if sub is res else (lambda r: "total" if r.get("category") == "TOTAL" else None)
        if not rows:
            self.table.load([[sub.get("empty", "No records.")] + [""] * (len(cols) - 1)], iid_key=lambda i: "empty")
            return
        self.table.load([[frep.fmt(r.get(k), r.get("_kind", "text") if kind == "auto" else kind)
                          for k, _, kind, _ in cols] for r in rows],
                        iid_key=lambda i: i, tag_fn=(lambda i: tag(rows[i])) if tag else None)
        import clean_report
        clean_report.mark_totals(self.table, {**sub, "row_tag": tag}, rows)

    def export(self):
        try:
            p = frep.export_excel([self.index], *self._args(), opts=self._opts())
        except (ValidationError, OSError) as e:
            show_invalid(self.win, "Export", e)
            return
        self._done(p)

    def export_all(self):
        try:
            p = frep.export_excel(list(range(6)), *self._args(), opts=self._opts())
        except (ValidationError, OSError) as e:
            show_invalid(self.win, "Export", e)
            return
        self._done(p)

    def pdf(self):
        try:
            p = frep.export_pdf(self.index, *self._args(), opts=self._opts())
        except (ValidationError, OSError) as e:
            show_invalid(self.win, "Print", e)
            return
        self._done(p, printing=True)

    def _done(self, path, printing=False):
        msg = f"Saved:\n{path}\n\n" + ("Open it now to print?" if printing else "Open it now?")
        if messagebox.askyesno("Farm Reports", msg, parent=self.win):
            try:
                import printing as _pr
                _pr.open_file(path)
            except Exception as e:                     # noqa: BLE001
                messagebox.showwarning("Farm Reports", f"Couldn't open the file:\n{e}", parent=self.win)


# =========================================================================== #
# Batch workers · Batch Worker Pay Sheet · FCR Worker Payment Rates (farm-only)
# =========================================================================== #
def _place_dialog(dlg, master, w, h):
    dlg.transient(master)
    dlg.geometry(f"{w}x{h}+{master.winfo_rootx() + 80}+{master.winfo_rooty() + 50}")
    dlg.after(150, dlg.grab_set)


class WorkersEditor(ctk.CTkFrame):
    """Up to 6 rows: Farm Worker (pick an employee — read-only list — or type any name) and split %."""

    def __init__(self, master, workers=(), on_change=None):
        super().__init__(master, fg_color="transparent")
        self.on_change = None                    # set after the first rows are built
        self.choices = [f"{code} · {name}" for code, name in fdb.employee_choices()]
        self.rows = []
        hdr = ctk.CTkFrame(self, fg_color="transparent")
        hdr.pack(fill="x")
        ctk.CTkLabel(hdr, text="Farm Worker / Employee (pick or type a name)", width=300, anchor="w").pack(side="left")
        ctk.CTkLabel(hdr, text="Split %", width=70, anchor="w").pack(side="left", padx=6)
        self.box = ctk.CTkFrame(self, fg_color="transparent")
        self.box.pack(fill="x")
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.pack(fill="x", pady=(2, 0))
        _btn(bar, "+ Add worker", self.add, width=110, ghost=True, height=26).pack(side="left")
        self.total = ctk.CTkLabel(bar, text="", text_color="gray")
        self.total.pack(side="left", padx=10)
        for w in workers or []:
            self.add(w)
        if not self.rows:
            self.add()
        self.on_change = on_change

    def add(self, w=None):
        if len(self.rows) >= 6:
            return
        fr = ctk.CTkFrame(self.box, fg_color="transparent")
        fr.pack(fill="x", pady=1)
        cb = ctk.CTkComboBox(fr, values=self.choices or [""], width=300, command=lambda v: self._changed())
        cb.set("")
        if w:
            code = w.get("emp_code") or ""
            cb.set(f"{code} · {w['worker_name']}" if code else w["worker_name"])
        cb.pack(side="left")
        pct = ctk.CTkEntry(fr, width=70, justify="right", placeholder_text="%")
        if w:
            pct.insert(0, f"{w['share_pct']:g}")
        elif not self.rows:
            pct.insert(0, "100")
        pct.pack(side="left", padx=6)
        pct.bind("<KeyRelease>", lambda e: self._changed(), add="+")
        cb.bind("<KeyRelease>", lambda e: self._changed(), add="+")
        rm = _btn(fr, "✕", lambda f=fr: self._remove(f), width=28, ghost=True, height=26)
        rm.pack(side="left")
        self.rows.append((fr, cb, pct))
        self._changed()

    def _remove(self, fr):
        self.rows = [r for r in self.rows if r[0] is not fr]
        fr.destroy()
        if not self.rows:
            self.add()
        self._changed()

    def _changed(self):
        try:
            tot = sum(float(p.get() or 0) for _, _, p in self.rows)
            self.total.configure(text=f"total {tot:g}%" + ("" if abs(tot - 100) < 0.01 else "  (must be 100%)"),
                                 text_color="gray" if abs(tot - 100) < 0.01 else "#C62828")
        except ValueError:
            self.total.configure(text="split % must be numbers", text_color="#C62828")
        if self.on_change:
            self.on_change()

    def get(self):
        out = []
        for _, cb, pct in self.rows:
            text = " ".join(cb.get().split())
            if not text:
                continue
            code, name = "", text
            if " · " in text and text.split(" · ", 1)[0] in {c.split(" · ")[0] for c in self.choices}:
                code, name = text.split(" · ", 1)
            out.append({"worker_name": name, "emp_code": code, "share_pct": pct.get().strip() or 0})
        return out


class WorkersDialog(ctk.CTkToplevel):
    def __init__(self, master, batch_id, on_done=None):
        super().__init__(master)
        self.batch_id, self.on_done = batch_id, on_done
        b = fdb.get_batch(batch_id)
        self.title(f"Assign Farm Worker(s) — {b['batch_code']}")
        _place_dialog(self, master, 520, 360)
        ctk.CTkLabel(self, text=f"Worker(s) for {b['batch_code']}", font=section_font()).pack(anchor="w", padx=16,
                                                                                         pady=(14, 4))
        ctk.CTkLabel(self, text="If two workers shared the batch, give each a split % (total 100). The pay sheet "
                                "divides the batch payout by these shares. Names only — nothing is sent to Staff & "
                                "Payroll.", text_color="gray", wraplength=480, justify="left").pack(anchor="w",
                                                                                                    padx=16)
        self.ed = WorkersEditor(self, fdb.get_workers(batch_id))
        self.ed.pack(fill="x", padx=16, pady=10)
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.pack(fill="x", padx=16, pady=(4, 14))
        _btn(bar, "💾 Save Workers", self.save, width=140).pack(side="left")
        _btn(bar, "Close", self.destroy, width=80, ghost=True).pack(side="left", padx=8)

    def save(self):
        try:
            fdb.save_workers(self.batch_id, self.ed.get())
        except ValidationError as e:
            show_invalid(self, "Workers", e)
            return
        if self.on_done:
            self.on_done()
        self.destroy()


class PaySheetDialog(ctk.CTkToplevel):
    """Batch Completion → Generate Batch Worker Pay Sheet: final FCR (FCR table / reference / override), rate from
    the chart, eligible birds (sold / placed), bonus / adjustment, workers & split → confirm."""

    def __init__(self, master, batch_id, on_done=None):
        super().__init__(master)
        self.win, self.batch_id, self.on_done = master, batch_id, on_done
        self.b = b = fdb.get_batch(batch_id)
        self.title(f"Batch Worker Pay Sheet — {b['batch_code']}")
        _place_dialog(self, master, 820, 720)
        self.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(self, text=f"🧾 Generate Batch Worker Pay Sheet — {b['batch_code']}", font=section_font()).grid(
            row=0, column=0, sticky="w", padx=16, pady=(14, 2))
        self.state_lbl = ctk.CTkLabel(self, text="", anchor="w", justify="left", wraplength=780)
        self.state_lbl.grid(row=1, column=0, sticky="ew", padx=16)
        f = ctk.CTkFrame(self)
        f.grid(row=2, column=0, sticky="ew", padx=16, pady=8)
        f.grid_columnconfigure(1, weight=1)
        r = 0

        def lab(t):
            ctk.CTkLabel(f, text=t).grid(row=r, column=0, sticky="nw", padx=(12, 8), pady=4)

        lab("Pay Date")
        self.pay_date = DateEntry(f, width=120)
        self.pay_date.set(date.today().isoformat())
        self.pay_date.grid(row=r, column=1, sticky="w", pady=4); r += 1
        lab("Eligible Bird Count")
        self.basis = ctk.CTkSegmentedButton(f, values=[f"Total Birds Sold ({b['birds_sold']:,})",
                                                       f"Starting Chicks Placed ({b['start_count']:,})"],
                                            selected_color=GREEN, selected_hover_color=GREEN_HOVER,
                                            command=lambda v: self.recalc())
        self.basis.set(f"Total Birds Sold ({b['birds_sold']:,})")
        self.basis.grid(row=r, column=1, sticky="w", pady=4); r += 1
        lab("Final FCR")
        ff = ctk.CTkFrame(f, fg_color="transparent")
        ff.grid(row=r, column=1, sticky="w", pady=4); r += 1
        self.fcr_text = ctk.CTkLabel(ff, text="", anchor="w", justify="left")
        self.fcr_text.pack(anchor="w")
        of = ctk.CTkFrame(ff, fg_color="transparent")
        of.pack(anchor="w", pady=(4, 0))
        ctk.CTkLabel(of, text="Override FCR (optional)").pack(side="left")
        self.override = ctk.CTkEntry(of, width=80, justify="center", placeholder_text="e.g. 1.75")
        self.override.pack(side="left", padx=6)
        self.override.bind("<KeyRelease>", lambda e: self.recalc(), add="+")
        self.reason = ctk.CTkEntry(of, width=330, placeholder_text="reason (needed for an override)")
        self.reason.pack(side="left")
        lab("Rate per 1,000 Birds")
        self.rate_text = ctk.CTkLabel(f, text="", anchor="w", justify="left", font=ctk.CTkFont(weight="bold"))
        self.rate_text.grid(row=r, column=1, sticky="w", pady=4); r += 1
        lab("Bonus / Adjustment (Rs.)")
        af = ctk.CTkFrame(f, fg_color="transparent")
        af.grid(row=r, column=1, sticky="w", pady=4); r += 1
        self.adj = ctk.CTkEntry(af, width=150, justify="right", placeholder_text="0.00  (− = deduction)")
        self.adj.pack(side="left")
        self.adj.bind("<KeyRelease>", lambda e: self.recalc(), add="+")
        self.adj_notes = ctk.CTkEntry(af, width=380, placeholder_text="adjustment notes")
        self.adj_notes.pack(side="left", padx=6)
        lab("Worker(s)")
        self.workers = WorkersEditor(f, fdb.get_workers(batch_id), on_change=self.recalc)
        self.workers.grid(row=r, column=1, sticky="w", pady=4); r += 1
        lab("Notes")
        self.notes = ctk.CTkEntry(f, width=500, placeholder_text="optional")
        self.notes.grid(row=r, column=1, sticky="w", pady=(4, 10)); r += 1
        box = ctk.CTkFrame(self, fg_color=GREEN_LIGHT, corner_radius=10)
        box.grid(row=3, column=0, sticky="ew", padx=16)
        self.total = ctk.CTkLabel(box, text="", font=ctk.CTkFont(size=20, weight="bold"), text_color=GREEN)
        self.total.pack(anchor="w", padx=14, pady=(10, 0))
        self.split = ctk.CTkLabel(box, text="", anchor="w", justify="left")
        self.split.pack(anchor="w", padx=14, pady=(0, 10))
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=4, column=0, sticky="ew", padx=16, pady=12)
        self.ok = _btn(bar, "✔ Confirm Pay Sheet & Post Labor Cost", self.confirm, width=290, height=36,
                       font=ctk.CTkFont(size=14, weight="bold"))
        self.ok.pack(side="left")
        _btn(bar, "Cancel", self.destroy, width=90, ghost=True).pack(side="left", padx=8)
        ctk.CTkLabel(bar, text="Farm records only — never sent to Staff & Payroll.", text_color="gray").pack(
            side="right")
        live = b["live_count"]
        self.state_lbl.configure(
            text=(f"Placed {b['placement_date']} · {b['start_count']:,} chicks · {b['birds_sold']:,} sold"
                  + (f" · ⚠ {live:,} birds still live — the pay sheet is made when every bird is sold."
                     if live else " · all birds sold ✓")),
            text_color="#C62828" if live else ("gray10", "gray90"))
        self.recalc()

    def _basis(self):
        return "SOLD" if self.basis.get().startswith("Total Birds Sold") else "PLACED"

    def recalc(self):
        try:
            p = fdb.pay_sheet_preview(self.batch_id, self._basis(), self.override.get(), self.adj.get(),
                                      self.workers.get())
        except ValidationError as e:
            self.preview = None
            self.total.configure(text="—")
            self.split.configure(text=str(e), text_color="#C62828")
            self.rate_text.configure(text="")
            self._fcr_line(None)
            self.ok.configure(state="disabled")
            return
        self.preview = p
        self._fcr_line(p)
        self.rate_text.configure(text=f"Rs. {money(p['rate_per_1000'])}   ({p['rate_rule']})")
        self.total.configure(text=f"Total Worker Batch Payout: Rs. {money(p['total_amount'])}")
        self.split.configure(text=f"({p['eligible_birds']:,} ÷ 1,000) × Rs. {money(p['rate_per_1000'])} = Rs. "
                                  f"{money(p['base_amount'])}"
                                  + (f"  + adjustment Rs. {money(p['adjustment'])}" if p["adjustment"] else "")
                                  + "\n" + "   ·   ".join(f"{l['worker_name']} {l['share_pct']:g}% → Rs. "
                                                          f"{money(l['amount'])}" for l in p["lines"]),
                             text_color=("gray10", "gray90"))
        ok = not p["existing"] and p["live_count"] == 0
        self.ok.configure(state="normal" if ok else "disabled")
        if p["existing"]:
            self.split.configure(text=f"This batch already has pay sheet {p['existing']} — cancel it in Worker Pay "
                                      "Sheets to make a new one.", text_color="#C62828")

    def _fcr_line(self, p):
        fr = fdb.final_fcr_row(self.batch_id)
        parts = []
        if fr:
            parts.append(f"Automatic FCR (FCR Tracking, Day {fr['day']} · {fr['date']}): {fr['alive']:,} birds × "
                         f"{fr['avg_weight_g']:,.0f} g = {fr['live_kg']:,.2f} kg live · {fr['booster_kg']:,.3f} kg "
                         f"booster used → {fdb.fmt_fcr(fr['fcr'])} (→ {round(fr['fcr'], 2):.2f})")
        else:
            parts.append("FCR Tracking: no automatic FCR yet (needs an Avg Weight and Booster 'used' lines in kg / g)")
        if p:
            parts.append("Reference: Total Feed kg ÷ Total Live Sold kg = " +
                         (f"{p['feed_kg']:,.1f} kg ÷ {p['kg_sold']:,.1f} kg = {fdb.fmt_fcr(p['reference_fcr'])}"
                          if p["reference_fcr"] is not None else "— (no feed qty in Farm Costs or no sale weight)"))
            parts.append(f"FINAL FCR USED: {p['final_fcr']:.2f}" + ("  (override)" if p["fcr_overridden"] else ""))
        self.fcr_text.configure(text="\n".join(parts))

    def confirm(self):
        p = getattr(self, "preview", None)
        if not p:
            return
        if not messagebox.askyesno(
                "Confirm Pay Sheet", f"Confirm the Batch Worker Pay Sheet for {p['batch_code']}?\n\n"
                                     f"Final FCR {p['final_fcr']:.2f} · Rs. {money(p['rate_per_1000'])} per 1,000 · "
                                     f"{p['eligible_birds']:,} birds\nTotal Rs. {money(p['total_amount'])}\n\n"
                                     "It is posted to Farm Costs & Balance as 'Labor / Wages' of this batch (farm "
                                     "records only — not Staff & Payroll).", parent=self):
            return
        try:
            res = fdb.generate_pay_sheet(self.batch_id, self.pay_date.get(), self._basis(), self.override.get(),
                                         self.reason.get(), self.adj.get(), self.adj_notes.get(), self.workers.get(),
                                         self.notes.get())
        except ValidationError as e:
            show_invalid(self, "Batch Worker Pay Sheet", e)
            return
        if self.on_done:
            self.on_done()
        self.destroy()
        if messagebox.askyesno("Batch Worker Pay Sheet", f"{res['pay_no']} saved ✓  Rs. {money(res['total_amount'])}"
                                                          " posted to Farm Costs as Labor / Wages.\n\nOpen the "
                                                          "printable pay sheet (PDF) now?", parent=self.win):
            _open_file(self.win, frep.export_pay_sheet_pdf(res["id"]))


def _open_file(parent, path):
    try:
        import printing as _pr
        _pr.open_file(path)
    except Exception as e:                       # noqa: BLE001
        messagebox.showwarning("Farm", f"Saved:\n{path}\n\nCouldn't open it:\n{e}", parent=parent)


class PayPanel(_Panel):
    """Worker Pay Sheets: every Batch Worker Pay Sheet, with print / Excel / cancel."""

    def __init__(self, master, win):
        super().__init__(master, win)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew")
        ctk.CTkLabel(head, text="Batch Worker Pay Sheets", font=title_font()).pack(side="left")
        ctk.CTkLabel(head, text="Farm-only — posted to Farm Costs as Labor / Wages, never to Staff & Payroll",
                     text_color="gray").pack(side="left", padx=14)
        bar = ctk.CTkFrame(self)
        bar.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        ctk.CTkLabel(bar, text="Batch").pack(side="left", padx=(10, 4), pady=8)
        self.batch = BatchPicker(bar, lambda v: None, width=220)
        self.batch.pack(side="left")
        _btn(bar, "🧾 Generate Batch Worker Pay Sheet", self.generate, width=250).pack(side="left", padx=8)
        _btn(bar, "👷 Assign Worker(s)", self.workers, width=150, ghost=True).pack(side="left")
        _btn(bar, "Cancel Pay Sheet", self.cancel, width=130, danger=True).pack(side="right", padx=(4, 10))
        _btn(bar, "📗 Excel", self.excel, width=80).pack(side="right", padx=4)
        _btn(bar, "🖨 Print / PDF", self.pdf, width=110).pack(side="right", padx=4)
        self.table = Table(self, [("no", "Pay Sheet", 85, "center"), ("batch", "Batch ID", 95, "w"),
                                  ("workers", "Worker(s)", 220, "w"), ("placed", "Placement", 90, "center"),
                                  ("sold", "Final Sale", 90, "center"), ("elig", "Eligible Birds", 105, "e"),
                                  ("w", "Final Avg Wt", 95, "e"), ("food", "Final Booster Used", 120, "e"),
                                  ("fcr", "Final FCR", 75, "center"), ("rate", "Rate / 1,000 (Rs.)", 120, "e"),
                                  ("total", "Total Payable (Rs.)", 130, "e")])
        self.table.grid(row=2, column=0, sticky="nsew", pady=(8, 0))
        self.summary = ctk.CTkLabel(self, text="", anchor="w", font=ctk.CTkFont(weight="bold"))
        self.summary.grid(row=3, column=0, sticky="ew", pady=(6, 0))

    def refresh(self):
        self.batch.reload()
        rows = fdb.get_pay_sheets()
        self._rows = {str(p["id"]): p for p in rows}
        self.table.load([(p["pay_no"], p["batch_code"], p["workers_text"], p["placement_date"],
                          p["final_sale_date"] or "—",
                          f"{p['eligible_birds']:,} ({'sold' if p['eligible_basis'] == 'SOLD' else 'placed'})",
                          fdb.fmt_weight(p["final_avg_weight_g"], "g") if p["final_avg_weight_g"] else "—",
                          f"{p['final_booster_kg']:,.3f} kg" if p.get("final_booster_kg") is not None else
                          (fdb.fmt_weight(p["final_cum_food_g"], "g") + "/bird" if p["final_cum_food_g"] else "—"),
                          f"{p['final_fcr']:.2f}" + (" *" if p["fcr_overridden"] else ""),
                          money(p["rate_per_1000"]), money(p["total_amount"])) for p in rows],
                        iid_key=lambda i: str(rows[i]["id"]))
        self.summary.configure(text=f"{len(rows)} pay sheet(s) · total Rs. "
                                    f"{money(sum(p['total_amount'] for p in rows))}   (* = Final FCR override)")

    def _sel(self):
        iid = self.table.selected()
        if not iid:
            messagebox.showinfo("Worker Pay Sheets", "Select a pay sheet first.", parent=self.win)
        return int(iid) if iid else None

    def generate(self):
        bid = self.batch.get_id()
        if isinstance(bid, int):
            if fdb.get_pay_sheets(bid):
                messagebox.showinfo("Batch Worker Pay Sheet", "That batch already has a pay sheet (listed below).",
                                    parent=self.win)
                return
            self.win.open_pay_sheet(bid)

    def workers(self):
        bid = self.batch.get_id()
        if isinstance(bid, int):
            WorkersDialog(self.win, bid, on_done=self.win.data_changed)

    def pdf(self):
        pid = self._sel()
        if pid:
            _open_file(self.win, frep.export_pay_sheet_pdf(pid))

    def excel(self):
        pid = self._sel()
        if pid:
            _open_file(self.win, frep.export_pay_sheet_excel(pid))

    def cancel(self):
        pid = self._sel()
        if not pid:
            return
        p = self._rows[str(pid)]
        why = ctk.CTkInputDialog(text=f"Cancel {p['pay_no']} ({p['batch_code']}, Rs. {money(p['total_amount'])})?\n"
                                      "Its Labor / Wages lines are removed from Farm Costs.\n\nReason:",
                                 title="Cancel Pay Sheet").get_input()
        if not why:
            return
        try:
            fdb.cancel_pay_sheet(pid, why)
        except ValidationError as e:
            show_invalid(self.win, "Cancel Pay Sheet", e)
            return
        self.win.data_changed()


class SettingsPanel(_Panel):
    """Farm Settings › FCR Worker Payment Rates (Per 1,000 Birds) — editable chart."""

    def __init__(self, master, win):
        super().__init__(master, win)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        hd = ctk.CTkFrame(self, fg_color="transparent")
        hd.grid(row=0, column=0, sticky="ew")
        ctk.CTkLabel(hd, text="Farm Settings", font=title_font()).pack(side="left")
        self.sub = ctk.CTkSegmentedButton(hd, values=["FCR Worker Payment Rates", "Booster Name / Type Registry"],
                                          selected_color=GREEN, selected_hover_color=GREEN_HOVER,
                                          command=lambda v: self._sub())
        self.sub.set("FCR Worker Payment Rates")
        self.sub.pack(side="left", padx=16)
        self.boosters = BoosterTypesFrame(self, win)
        self.boosters.grid(row=1, column=0, rowspan=3, sticky="nsew", pady=(8, 0))
        self.boosters.grid_remove()
        top = ctk.CTkFrame(self)
        top.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        self._fcr_widgets = [top]
        ctk.CTkLabel(top, text="FCR Worker Payment Rates (Per 1,000 Birds)", font=section_font()).pack(
            side="left", padx=12, pady=8)
        ctk.CTkLabel(top, text="FCR").pack(side="left", padx=(20, 4))
        self.fcr = ctk.CTkEntry(top, width=70, justify="center", placeholder_text="1.75")
        self.fcr.pack(side="left")
        ctk.CTkLabel(top, text="Rate (Rs.)").pack(side="left", padx=(10, 4))
        self.rate = ctk.CTkEntry(top, width=100, justify="right", placeholder_text="42000")
        self.rate.pack(side="left")
        self.rate.bind("<Return>", lambda e: self.add(), add="+")
        _btn(top, "＋ Add / Update Row", self.add, width=150).pack(side="left", padx=8)
        _btn(top, "Reset to 50 Defaults", self.reset, width=150, ghost=True).pack(side="right", padx=10)
        _btn(top, "Delete Row", self.delete, width=100, danger=True).pack(side="right")
        self.table = EditableTable(self, [("fcr", "Final FCR", 120, "center"),
                                          ("rate", "Rate per 1,000 Birds (Rs.)", 220, "e"),
                                          ("ex", "Example: 5,000 birds pay (Rs.)", 230, "e"),
                                          ("upd", "Last changed", 150, "center")],
                                   editable=["rate"], get_value=lambda iid, k: f"{self._rates[iid]['rate']:.2f}",
                                   on_edit=self._edit, row_nav=True,
                                   on_error=lambda m: messagebox.showwarning("FCR Rates", m, parent=self.win))
        self.table.grid(row=2, column=0, sticky="nsew", pady=(8, 0))
        self._fcr_widgets.append(self.table)
        self._fcr_note = ctk.CTkLabel(self, anchor="w", justify="left", text_color="gray", wraplength=900,
                     text="Double-click a Rate to change it (Enter / ↓ = next row). The pay sheet rounds the Final FCR "
                          "to 2 decimals and uses that row. Above 2.00 → Rs. 0. Below the lowest FCR in the chart → "
                          "the lowest row's rate. If an FCR row is missing, the next higher (worse) FCR row is used. "
                          "Every pay sheet keeps the rate it was made with — editing this chart never changes past "
                          "pay sheets.")
        self._fcr_note.grid(row=3, column=0, sticky="ew", pady=(6, 0))
        self._fcr_widgets.append(self._fcr_note)

    def _sub(self):
        fcr = self.sub.get() == "FCR Worker Payment Rates"
        for w in self._fcr_widgets:
            w.grid() if fcr else w.grid_remove()
        if fcr:
            self.boosters.grid_remove()
        else:
            self.boosters.grid()
            self.boosters.refresh()

    def show_boosters(self):
        self.sub.set("Booster Name / Type Registry")
        self._sub()

    def refresh(self):
        if self.sub.get() != "FCR Worker Payment Rates":
            self.boosters.refresh()
        rows = fdb.get_pay_rates()
        self._rates = {f"{r['fcr']:.2f}": r for r in rows}
        sel = self.table.selected()
        self.table.load([(f"{r['fcr']:.2f}", money(r["rate"]), money(r["rate"] * 5)) + ((r["updated_at"] or "")[:16],)
                         for r in rows], iid_key=lambda i: f"{rows[i]['fcr']:.2f}")
        if sel and self.table.tree.exists(sel):
            self.table.tree.selection_set(sel)

    def _edit(self, iid, key, text):
        fdb.save_pay_rate(iid, text)
        self.refresh()
        self.table.tree.selection_set(iid)

    def add(self):
        try:
            f = fdb.save_pay_rate(self.fcr.get(), self.rate.get())
        except ValidationError as e:
            show_invalid(self.win, "FCR Rates", e)
            return
        _set(self.fcr, "")
        _set(self.rate, "")
        self.refresh()
        self.table.tree.selection_set(f"{f:.2f}")
        self.table.tree.see(f"{f:.2f}")

    def delete(self):
        iid = self.table.selected()
        if not iid or not messagebox.askyesno("FCR Rates", f"Delete the FCR {iid} row?", parent=self.win):
            return
        try:
            fdb.delete_pay_rate(iid)
        except ValidationError as e:
            show_invalid(self.win, "FCR Rates", e)
            return
        self.refresh()

    def reset(self):
        if messagebox.askyesno("FCR Rates", "Put back the 50 default rates (2.00 → Rs. 0 … 1.51 → Rs. 98,000)?\n"
                                            "Rows you added or changed are replaced. Past pay sheets don't change.",
                               parent=self.win):
            fdb.reset_pay_rates()
            self.refresh()



class BoosterTypesFrame(ctk.CTkFrame):
    """Farm Settings › Booster Name / Type Registry: add, edit, activate / deactivate."""

    def __init__(self, master, win):
        super().__init__(master, fg_color="transparent")
        self.win = win
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        bar = ctk.CTkFrame(self)
        bar.grid(row=0, column=0, sticky="ew")
        ctk.CTkLabel(bar, text="Booster Name / Type Registry", font=section_font()).pack(side="left", padx=12, pady=8)
        self.show_all = ctk.CTkCheckBox(bar, text="Show deactivated", fg_color=GREEN, hover_color=GREEN_HOVER,
                                        command=self.refresh)
        self.show_all.pack(side="left", padx=12)
        _btn(bar, "＋ Add Booster Type", self.add, width=160).pack(side="right", padx=(4, 10))
        _btn(bar, "✎ Edit", self.edit, width=80, ghost=True).pack(side="right", padx=4)
        self.toggle_btn = _btn(bar, "Deactivate", self.toggle, width=110, ghost=True)
        self.toggle_btn.pack(side="right", padx=4)
        self.table = Table(self, [("name", "Booster Name / Type", 240, "w"), ("unit", "Default Unit", 100, "center"),
                                  ("st", "Status", 100, "center"), ("lines", "Ledger Lines", 100, "e"),
                                  ("batches", "Batches", 80, "e"), ("notes", "Notes", 300, "w")])
        self.table.grid(row=1, column=0, sticky="nsew", pady=(8, 0))
        self.table.tree.tag_configure("off", foreground="gray")
        self.table.tree.bind("<<TreeviewSelect>>", lambda e: self._sel())
        self.table.tree.bind("<Double-1>", lambda e: self.edit(), add="+")
        ctk.CTkLabel(self, anchor="w", justify="left", text_color="gray", wraplength=900,
                     text="Only ACTIVE types appear in the Booster screen's dropdown (alphabetical). Deactivating hides "
                          "a discontinued booster from new entries — its past lines, stock and balances stay. Renaming "
                          "changes the name shown on its existing lines; dates, quantities and balances don't change. "
                          "Names are unique (not case-sensitive).").grid(row=2, column=0, sticky="ew", pady=(6, 0))

    def refresh(self):
        rows = fdb.get_booster_types()
        if not self.show_all.get():
            rows = [r for r in rows if r["is_active"]]
        self._rows = {str(r["id"]): r for r in rows}
        sel = self.table.selected()
        self.table.load([(r["booster_name"], r["default_unit"] or "—", "Active" if r["is_active"] else "Deactivated",
                          r["lines"], r["batches"], r["notes"]) for r in rows],
                        iid_key=lambda i: str(rows[i]["id"]), tag_fn=lambda i: None if rows[i]["is_active"] else "off")
        if sel and self.table.tree.exists(sel):
            self.table.tree.selection_set(sel)
        self._sel()

    def _cur(self):
        return self._rows.get(self.table.selected() or "")

    def _sel(self):
        r = self._cur()
        self.toggle_btn.configure(text="Activate" if r and not r["is_active"] else "Deactivate",
                                  state="normal" if r else "disabled")

    def _done(self, *_):
        self.refresh()
        self.win.data_changed()

    def add(self):
        BoosterTypeDialog(self.win, None, on_done=self._done)

    def edit(self):
        r = self._cur()
        if not r:
            messagebox.showinfo("Booster types", "Select a booster type first.", parent=self.win)
            return
        BoosterTypeDialog(self.win, r, on_done=self._done)

    def toggle(self):
        r = self._cur()
        if not r:
            return
        if r["is_active"] and not messagebox.askyesno(
                "Deactivate", f"Deactivate '{r['booster_name']}'?\n\nIt disappears from the Booster dropdown for new "
                              f"lines. Its {r['lines']} past line(s) and balances stay.", parent=self.win):
            return
        fdb.set_booster_type_active(r["id"], not r["is_active"])
        self._done()


class BoosterTypeDialog(ctk.CTkToplevel):
    """Add / edit one Booster Name / Type."""

    def __init__(self, master, row, on_done=None):
        super().__init__(master)
        self.row, self.on_done = row, on_done
        self.title("Edit Booster Type" if row else "Add Booster Name / Type")
        _place_dialog(self, master, 460, 330)
        ctk.CTkLabel(self, text=("✎ Edit " + row["booster_name"]) if row else "＋ New Booster Name / Type",
                     font=section_font()).pack(anchor="w", padx=16, pady=(14, 8))
        ctk.CTkLabel(self, text="Booster Name / Type *").pack(anchor="w", padx=16)
        self.name = ctk.CTkEntry(self, width=420, placeholder_text="e.g. Vitamin AD3E, Gumboro Vaccine")
        self.name.pack(anchor="w", padx=16)
        ctk.CTkLabel(self, text="Default Unit (pre-filled on new lines)").pack(anchor="w", padx=16, pady=(8, 0))
        self.unit = ctk.CTkComboBox(self, width=160, values=list(fdb.BOOSTER_DEFAULT_UNITS))
        self.unit.set("")
        self.unit.pack(anchor="w", padx=16)
        ctk.CTkLabel(self, text="Notes").pack(anchor="w", padx=16, pady=(8, 0))
        self.notes = ctk.CTkEntry(self, width=420, placeholder_text="optional")
        self.notes.pack(anchor="w", padx=16)
        if row:
            self.name.insert(0, row["booster_name"])
            self.unit.set(row["default_unit"] or "")
            if row["notes"]:
                self.notes.insert(0, row["notes"])
        bb = ctk.CTkFrame(self, fg_color="transparent")
        bb.pack(anchor="w", padx=16, pady=14)
        _btn(bb, "💾 Save", self.save, width=110).pack(side="left")
        _btn(bb, "Cancel", self.destroy, width=80, ghost=True).pack(side="left", padx=8)
        self.name.focus_set()
        self.name.bind("<Return>", lambda e: self.save(), add="+")

    def save(self):
        r = self.row
        if r and " ".join(self.name.get().split()) != r["booster_name"] and r["lines"] and not messagebox.askyesno(
                "Rename", f"Rename '{r['booster_name']}' to '{' '.join(self.name.get().split())}'?\n\nIts "
                          f"{r['lines']} existing ledger line(s) will show the new name. Dates, quantities and "
                          "balances don't change.", parent=self):
            return
        try:
            tid = fdb.save_booster_type(r["id"] if r else None, self.name.get(), self.unit.get(), self.notes.get())
        except ValidationError as e:
            show_invalid(self, "Booster type", e)
            return
        name = " ".join(self.name.get().split())
        self.destroy()
        if self.on_done:
            self.on_done(tid, name)
