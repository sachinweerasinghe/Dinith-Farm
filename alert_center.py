"""Alert Center — the detailed window behind the Top Notification Bar.

Tabs:
  1. Check Countdowns   uncleared cheques (received + issued) by maturity, live countdown, 'Mark Cleared'
  2. Stock Alerts       OUT OF STOCK (red) and LOW STOCK below the product's alert level (amber)
  3. Aged Shop Dues     every unpaid shop bill with its age; red when older than 'Credit Warning Days'
  4. Aged Supplier Bills  unpaid / part-paid GRNs with their age and amount still payable
  5. Operations & Loans  lorries out in the active session (red after 24 h) + loan installments due in 5 days
Refreshes every 60 seconds and right after any save.
"""

from datetime import date
from tkinter import messagebox
import customtkinter as ctk

import database as db
import finance_db as fd
import alerts
from ui_common import pq, Table, title_font, section_font, money, kg, style_treeview

TABS = [("cheques", "1 · Check Countdowns"), ("stock", "2 · Stock Alerts"), ("dues", "3 · Aged Shop Dues"),
        ("supplier", "4 · Aged Supplier Bills"), ("ops", "5 · Operations & Loans")]
RED, AMBER = "#C62828", "#B26A00"
HEAD = "#37474F"


def _tags(table):
    table.tree.tag_configure("red", foreground=RED)
    table.tree.tag_configure("amber", foreground=AMBER)


class AlertCenter(ctk.CTkToplevel):
    def __init__(self, master, on_changed=None):
        super().__init__(master)
        self.on_changed = on_changed
        self.title("Dinith Farm — Alert Center")
        self.geometry("1180x700")
        self.minsize(980, 560)
        style_treeview()
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=18, pady=(14, 6))
        ctk.CTkLabel(head, text="🔔 Alert Center", font=title_font()).pack(side="left")
        self.updated = ctk.CTkLabel(head, text="", text_color="gray")
        self.updated.pack(side="left", padx=14, pady=(6, 0))
        ctk.CTkButton(head, text="⟳ Refresh", width=100, fg_color=HEAD, command=self.refresh).pack(side="right")

        self.tabs = ctk.CTkTabview(self, segmented_button_selected_color=HEAD,
                                   segmented_button_selected_hover_color="#263238")
        self.tabs.grid(row=1, column=0, sticky="nsew", padx=14, pady=(0, 14))
        for _, name in TABS:
            t = self.tabs.add(name)
            t.grid_columnconfigure(0, weight=1)
        self._build_cheques(self.tabs.tab(TABS[0][1]))
        self._build_stock(self.tabs.tab(TABS[1][1]))
        self._build_dues(self.tabs.tab(TABS[2][1]))
        self._build_supplier(self.tabs.tab(TABS[3][1]))
        self._build_ops(self.tabs.tab(TABS[4][1]))

        self._job, self._pending = None, False
        self._listener = self._schedule
        db.add_commit_listener(self._listener)
        self.bind("<Destroy>", self._on_destroy, add="+")
        self.refresh()
        self.after(200, self.lift)

    # ------------------------------------------------------------------ #
    def show_tab(self, key):
        name = dict(TABS).get(key)
        if name:
            self.tabs.set(name)
        self.deiconify()
        self.lift()
        self.focus_force()

    def _on_destroy(self, e):
        if e.widget is self:
            db.remove_commit_listener(self._listener)

    def _schedule(self):
        if not self._pending:
            self._pending = True
            try:
                self.after(200, self.refresh)
            except Exception:
                self._pending = False

    def _bar(self, tab, row=0):
        bar = ctk.CTkFrame(tab, fg_color="transparent")
        bar.grid(row=row, column=0, sticky="ew", pady=(0, 6))
        return bar

    @staticmethod
    def _seg(bar, values, cmd):
        s = ctk.CTkSegmentedButton(bar, values=values, command=lambda _: cmd(), selected_color=HEAD,
                                   selected_hover_color="#263238")
        s.set(values[0])
        s.pack(side="left")
        return s

    # ---- 1. cheques ----
    def _build_cheques(self, t):
        t.grid_rowconfigure(1, weight=1)
        bar = self._bar(t)
        self.chq_filter = self._seg(bar, ["All", "Received (customer)", "Issued (supplier)", "Overdue / Today"],
                                    self._load_cheques)
        self.chq_count = ctk.CTkLabel(bar, text="", text_color="gray")
        self.chq_count.pack(side="right")
        self.chq = Table(t, [("type", "Type", 165, "w"), ("no", "Check No.", 100, "center"), ("bank", "Bank", 80, "w"),
                             ("party", "Shop / Supplier", 170, "w"), ("amt", "Amount (Rs.)", 120, "e"),
                             ("date", "Check Date", 95, "center"), ("cd", "Countdown", 130, "center"),
                             ("act", "Action", 140, "center")])
        self.chq.grid(row=1, column=0, sticky="nsew")
        _tags(self.chq)
        self.chq.tree.bind("<ButtonRelease-1>", self._chq_click, add="+")
        foot = ctk.CTkFrame(t, fg_color="transparent")
        foot.grid(row=2, column=0, sticky="ew", pady=(6, 0))
        ctk.CTkLabel(foot, text="Click ✔ Mark Cleared in a row (or select it and use the button) once the cheque "
                                "is banked / paid out.", text_color="gray").pack(side="left")
        ctk.CTkButton(foot, text="✔ Mark Selected Cleared", width=180, fg_color="#2E7D32", hover_color="#1B5E20",
                      command=lambda: self._clear(self.chq.selected())).pack(side="right")

    def _load_cheques(self):
        rows = alerts.cheque_alerts()
        f = self.chq_filter.get()
        if f.startswith("Received"):
            rows = [r for r in rows if r["direction"] == "IN"]
        elif f.startswith("Issued"):
            rows = [r for r in rows if r["direction"] == "OUT"]
        elif f.startswith("Overdue"):
            rows = [r for r in rows if r["days_left"] <= 0]
        self._chq_rows = {str(r["id"]): r for r in rows}
        self.chq.load([(r["type"], r["cheque_no"], r["bank"], r["party"], money(r["amount"]), r["cheque_date"],
                        r["countdown"], "✔ Mark Cleared") for r in rows],
                      iid_key=lambda n: str(rows[n]["id"]), tag_fn=lambda n: rows[n]["level"] or None)
        self.chq_count.configure(text=f"{len(rows)} uncleared · Rs. {money(sum(r['amount'] for r in rows))}")

    def _chq_click(self, e):
        tree = self.chq.tree
        if tree.identify_region(e.x, e.y) != "cell":
            return
        col = tree.identify_column(e.x)
        try:
            key = tree["displaycolumns"][int(col[1:]) - 1]
        except (IndexError, ValueError):
            key = None
        if key == "act":
            row = tree.identify_row(e.y)
            if row:
                self._clear(row)

    def _clear(self, cid):
        if not cid:
            messagebox.showinfo("Alert Center", "Select a cheque first.", parent=self)
            return
        r = self._chq_rows.get(cid)
        if not r:
            return
        if not messagebox.askyesno("Mark Cleared", f"Mark cheque {r['cheque_no']} ({r['party']}, Rs. "
                                                   f"{money(r['amount'])}, dated {r['cheque_date']}) as CLEARED?",
                                   parent=self):
            return
        try:
            fd.clear_cheque(int(cid), "Cleared from the Alert Center")
        except db.ValidationError as e:
            messagebox.showwarning("Mark Cleared", str(e), parent=self)
            return
        self.refresh()
        if self.on_changed:
            self.on_changed()

    # ---- 2. stock ----
    def _build_stock(self, t):
        t.grid_rowconfigure(1, weight=1)
        bar = self._bar(t)
        self.stk_filter = self._seg(bar, ["All", "Out of Stock", "Low Stock"], self._load_stock)
        ctk.CTkLabel(bar, text="Alert level per product: Product Registry › Low Stock Alert Level (kg)",
                     text_color="gray").pack(side="left", padx=12)
        self.stk_count = ctk.CTkLabel(bar, text="", text_color="gray")
        self.stk_count.pack(side="right")
        self.stk = Table(t, [("id", "ID", 80, "center"), ("name", "Product", 200, "w"), ("cat", "Category", 120, "w"),
                             ("q", "In Warehouse (kg)", 140, "e"), ("lvl", "Alert Level (kg)", 130, "e"),
                             ("short", "Below Level by (kg)", 140, "e"), ("st", "Status", 130, "center")])
        self.stk.grid(row=1, column=0, sticky="nsew")
        _tags(self.stk)

    def _load_stock(self):
        rows = alerts.stock_alerts()
        f = self.stk_filter.get()
        if f == "Out of Stock":
            rows = [r for r in rows if r["level"] == "red"]
        elif f == "Low Stock":
            rows = [r for r in rows if r["level"] == "amber"]
        self.stk.load([(r["product_id"], r["product"], r["category"], pq(r["stock_kg"], r["product_id"]),
                        pq(r["alert_kg"], r["product_id"]), pq(r["short_kg"], r["product_id"]), r["status"])
                       for r in rows], tag_fn=lambda n: rows[n]["level"])
        self.stk_count.configure(text=f"{sum(1 for r in rows if r['level'] == 'red')} out · "
                                      f"{sum(1 for r in rows if r['level'] == 'amber')} low")

    # ---- 3. shop dues ----
    def _build_dues(self, t):
        t.grid_rowconfigure(1, weight=1)
        bar = self._bar(t)
        self.due_filter = self._seg(bar, ["All unpaid bills", "Older than Credit Warning Days"], self._load_dues)
        self.due_search = ctk.CTkEntry(bar, placeholder_text="Search shop / route…", width=200)
        self.due_search.pack(side="left", padx=10)
        self.due_search.bind("<KeyRelease>", lambda e: self._load_dues())
        self.due_count = ctk.CTkLabel(bar, text="", text_color="gray")
        self.due_count.pack(side="right")
        self.due = Table(t, [("shop", "Shop", 190, "w"), ("code", "Code", 75, "center"), ("route", "Route", 110, "w"),
                             ("bill", "Bill No.", 100, "center"), ("date", "Bill Date", 95, "center"),
                             ("amt", "Bill Amount", 120, "e"), ("due", "Unpaid (Rs.)", 120, "e"),
                             ("age", "Age", 110, "center")])
        self.due.grid(row=1, column=0, sticky="nsew")
        _tags(self.due)
        self.due_note = ctk.CTkLabel(t, text="", text_color="gray", anchor="w")
        self.due_note.grid(row=2, column=0, sticky="ew", pady=(6, 0))

    def _load_dues(self):
        rows = alerts.shop_due_alerts()
        if self.due_filter.get().startswith("Older"):
            rows = [r for r in rows if r["level"] == "red"]
        q = self.due_search.get().strip().lower()
        if q:
            rows = [r for r in rows if q in r["shop"].lower() or q in r["route"].lower() or q in r["shop_code"].lower()]
        rows.sort(key=lambda r: (r["shop"].lower(), -r["age"]))
        self.due.load([(r["shop"], r["shop_code"], r["route"], r["bill_no"], r["order_date"], money(r["amount"]),
                        money(r["due"]), r["age_text"]) for r in rows],
                      iid_key=lambda n: str(rows[n]["id"]), tag_fn=lambda n: rows[n]["level"] or None)
        shops = {r["shop"] for r in rows}
        self.due_count.configure(text=f"{len(rows)} bill(s) · {len(shops)} shop(s) · Rs. "
                                      f"{money(sum(r['due'] for r in rows))}")
        self.due_note.configure(text=f"Red = unpaid for more than {alerts.credit_warn_days()} days "
                                     "(Credit Warning Days — change it in Settings › Alerts).")

    # ---- 4. supplier ----
    def _build_supplier(self, t):
        t.grid_rowconfigure(1, weight=1)
        bar = self._bar(t)
        self.sup_count = ctk.CTkLabel(bar, text="", text_color="gray")
        self.sup_count.pack(side="right")
        ctk.CTkLabel(bar, text="Unpaid and part-paid supplier GRNs, oldest first", text_color="gray").pack(side="left")
        self.sup = Table(t, [("sup", "Supplier", 180, "w"), ("grn", "GRN No.", 100, "center"),
                             ("inv", "Supplier Inv.", 110, "center"), ("date", "GRN Date", 95, "center"),
                             ("tot", "GRN Total", 120, "e"), ("paid", "Paid", 110, "e"),
                             ("due", "Payable (Rs.)", 120, "e"), ("age", "Age", 110, "center")])
        self.sup.grid(row=1, column=0, sticky="nsew")
        _tags(self.sup)

    def _load_supplier(self):
        rows = alerts.supplier_alerts()
        self.sup.load([(r["supplier"], r["grn_no"], r["invoice_no"] or "—", r["invoice_date"], money(r["total"]),
                        money(r["paid"]), money(r["due"]), r["age_text"]) for r in rows],
                      iid_key=lambda n: str(rows[n]["id"]), tag_fn=lambda n: rows[n]["level"] or None)
        self.sup_count.configure(text=f"{len(rows)} GRN(s) · Rs. {money(sum(r['due'] for r in rows))} payable")

    # ---- 5. operations & loans ----
    def _build_ops(self, t):
        t.grid_rowconfigure(1, weight=1)
        t.grid_rowconfigure(3, weight=1)
        ctk.CTkLabel(t, text=f"Lorry routes out in the active session (red = out for more than {alerts.ROUTE_HOURS} h, "
                             "still not unloaded & closed)", font=section_font(), anchor="w").grid(
            row=0, column=0, sticky="ew", pady=(0, 4))
        self.rt = Table(t, [("route", "Route", 140, "w"), ("sr", "SR", 120, "w"), ("since", "Loaded Since", 140, "center"),
                            ("out", "Out For", 130, "center"), ("bills", "Bills", 60, "center"),
                            ("loaded", "Loaded (kg)", 110, "e"), ("left", "Still in Lorry (kg)", 140, "e")])
        self.rt.grid(row=1, column=0, sticky="nsew")
        _tags(self.rt)
        ctk.CTkLabel(t, text=f"Bank-loan installments overdue or due within {alerts.LOAN_DAYS} days",
                     font=section_font(), anchor="w").grid(row=2, column=0, sticky="ew", pady=(10, 4))
        self.ln = Table(t, [("no", "Loan No.", 90, "center"), ("loan", "Loan", 200, "w"), ("bank", "Bank", 120, "w"),
                            ("inst", "Installment #", 100, "center"), ("due", "Due Date", 100, "center"),
                            ("amt", "Amount (Rs.)", 120, "e"), ("cd", "Countdown", 130, "center")])
        self.ln.grid(row=3, column=0, sticky="nsew")
        _tags(self.ln)

    def _load_ops(self):
        rows = alerts.route_alerts()
        self.rt.load([(r["route"], r["sr"], r["opened_at"], r["out_text"], r["bills"], db.fmt_unit_totals(r["loaded_kg"] - r.get("loaded_pkt", 0), r.get("loaded_pkt", 0)),
                       db.fmt_unit_totals(r["remaining_kg"] - r.get("remaining_pkt", 0), r.get("remaining_pkt", 0)))
                      for r in rows],
                     iid_key=lambda n: str(rows[n]["route_id"]), tag_fn=lambda n: rows[n]["level"] or None)
        loans = alerts.loan_alerts()
        self.ln.load([(l["loan_no"], l["loan"], l["bank"], l["installment_no"], l["due_date"], money(l["amount"]),
                       l["countdown"]) for l in loans],
                     iid_key=lambda n: str(loans[n]["id"]), tag_fn=lambda n: loans[n]["level"])

    # ------------------------------------------------------------------ #
    def refresh(self):
        self._pending = False
        if self._job:
            try:
                self.after_cancel(self._job)
            except Exception:
                pass
        s = alerts.summary()
        counts = [s["cheque_soon"] + s["cheque_overdue"], s["stock_out"] + s["stock_low"], s["dues_all"],
                  s["supplier_pending"], s["routes_open"] + s["loans_due"]]
        # tab names stay fixed (CTkTabview can't rename tabs) — the counts are shown in the header
        self.updated.configure(text="  ·  ".join(f"{b.split(' · ')[1]}: {n}" for (_, b), n in zip(TABS, counts))
                                    + f"   —   updated {date.today():%Y-%m-%d} {self._now()}")
        for fn in (self._load_cheques, self._load_stock, self._load_dues, self._load_supplier, self._load_ops):
            try:
                fn()
            except Exception as e:                       # one broken tab must not hide the others
                print("Alert Center:", fn.__name__, e)
        self._job = self.after(60_000, self.refresh)

    @staticmethod
    def _now():
        from datetime import datetime
        return datetime.now().strftime("%H:%M")
