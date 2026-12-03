"""Staff & Payroll — separate window (like Finance and Own Shops).

Tabs: Monthly Payroll Sheet · Daily Attendance · Employees · Commission & Payments · Salary Reports · Job Positions ·
Salary Advances · Employee Loans · Bonuses & Allowances · History & Audit
"""

import os
from datetime import date
from tkinter import messagebox
import customtkinter as ctk

import database as db
import payroll_db as pdb
import payroll_daily as pdd
from ui_common import (Table, SearchSelect, DateEntry, title_font, section_font, money, stat_card, style_treeview,
                       DANGER, DANGER_HOVER, add_input_rule, show_invalid)

INDIGO = "#3949AB"
INDIGO_HOVER = "#283593"
INDIGO_DARK = "#1A237E"
NO_LINK = "— no SR link —"
NEW_SR = "➕ Create new SR profile"


def _warn(parent, title, msg):
    messagebox.showwarning(title, msg, parent=parent)


def _btn(master, text, cmd, width=120, danger=False, ghost=False, **kw):
    if ghost:
        return ctk.CTkButton(master, text=text, width=width, command=cmd, fg_color="transparent", border_width=1,
                             text_color=("gray20", "gray80"), **kw)
    return ctk.CTkButton(master, text=text, width=width, command=cmd, fg_color=DANGER if danger else INDIGO,
                         hover_color=DANGER_HOVER if danger else INDIGO_HOVER, **kw)


class PayrollWindow(ctk.CTkToplevel):
    def __init__(self, master, on_data_changed=None):
        super().__init__(master)
        self.on_data_changed = on_data_changed
        self.title("Dinith Farm — Staff & Payroll")
        self.geometry("1280x780")
        self.minsize(1120, 660)
        self.after(0, self._maximise)
        style_treeview()
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        top = ctk.CTkFrame(self, fg_color=INDIGO, corner_radius=0, height=58)
        top.grid(row=0, column=0, sticky="ew")
        top.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(top, text="Staff & Payroll", text_color="white", font=ctk.CTkFont(size=22, weight="bold")).grid(
            row=0, column=0, padx=20, pady=10)
        self.head_month = ctk.CTkLabel(top, text="", text_color="white", font=ctk.CTkFont(size=16, weight="bold"))
        self.head_month.grid(row=0, column=2, padx=20)
        self.tabs = ctk.CTkTabview(self, segmented_button_selected_color=INDIGO,
                                   segmented_button_selected_hover_color=INDIGO_HOVER, command=self._tab_changed)
        self.tabs.grid(row=1, column=0, sticky="nsew", padx=14, pady=(6, 12))
        names = ("Monthly Payroll Sheet", "Daily Attendance", "Employees", "Commission & Payments", "Salary Reports",
                 "Job Positions", "Salary Advances", "Employee Loans", "Bonuses & Allowances", "History & Audit")
        for n in names:
            t = self.tabs.add(n)
            t.grid_columnconfigure(0, weight=1)
            t.grid_rowconfigure(0, weight=1)
        self.sheet = SheetPanel(self.tabs.tab(names[0]), self)
        self.attendance = AttendancePanel(self.tabs.tab(names[1]), self)
        self.emps = EmployeesPanel(self.tabs.tab(names[2]), self)
        self.commission = CommissionPanel(self.tabs.tab(names[3]), self)
        self.reports = SalaryReportsPanel(self.tabs.tab(names[4]), self)
        self.positions = PositionsPanel(self.tabs.tab(names[5]), self)
        self.advances = AdvancesPanel(self.tabs.tab(names[6]), self)
        self.loans = LoansPanel(self.tabs.tab(names[7]), self)
        self.bonuses = BonusesPanel(self.tabs.tab(names[8]), self)
        self.history = HistoryPanel(self.tabs.tab(names[9]), self)
        self.panels = {names[0]: self.sheet, names[1]: self.attendance, names[2]: self.emps,
                       names[3]: self.commission, names[4]: self.reports, names[5]: self.positions,
                       names[6]: self.advances, names[7]: self.loans, names[8]: self.bonuses, names[9]: self.history}
        for p in self.panels.values():
            p.grid(row=0, column=0, sticky="nsew")
        self._pending = False
        self._listener = self._schedule
        db.add_commit_listener(self._listener)
        self.bind("<Destroy>", self._on_destroy, add="+")
        self.refresh_all()

    def _maximise(self):
        try:
            self.state("zoomed")
        except Exception:
            pass

    def _on_destroy(self, e):
        if e.widget is self:
            db.remove_commit_listener(self._listener)

    def _schedule(self):
        if not self._pending:
            self._pending = True
            try:
                self.after(300, self._live)
            except Exception:
                self._pending = False

    def _live(self):
        self._pending = False
        self.refresh_current()

    def _tab_changed(self):
        self.refresh_current()

    def refresh_current(self):
        self.head_month.configure(text=f"Open payroll month: {pdb.get_open_month()}")
        self.panels[self.tabs.get()].refresh()

    def refresh_all(self):
        self.head_month.configure(text=f"Open payroll month: {pdb.get_open_month()}")
        for p in self.panels.values():
            p.refresh()

    def changed(self):
        if self.on_data_changed:
            self.on_data_changed()

    # shared helpers
    def employee_choices(self, active_only=True):
        emps = pdb.get_employees(active_only=active_only)
        return {f'{e["emp_code"]} · {e["full_name"]}  ({e["position"]})': e for e in emps}


# =========================================================================== #
# Monthly Payroll Sheet
# =========================================================================== #
class SheetPanel(ctk.CTkFrame):
    def __init__(self, master, win):
        super().__init__(master, fg_color="transparent")
        self.win = win
        self._rows = {}
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=3)
        self.grid_rowconfigure(4, weight=2)
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew")
        ctk.CTkLabel(bar, text="Payroll month").pack(side="left")
        self.month = SearchSelect(bar, values=["—"], width=170, command=lambda _: self.refresh(keep_month=True))
        self.month.pack(side="left", padx=6)
        self.state_lbl = ctk.CTkLabel(bar, text="", font=ctk.CTkFont(weight="bold"))
        self.state_lbl.pack(side="left", padx=8)
        self.close_btn = ctk.CTkButton(bar, text="🔒 Complete Payroll Month-End", width=220, height=34,
                                       fg_color=INDIGO_DARK, hover_color=INDIGO_HOVER,
                                       font=ctk.CTkFont(weight="bold"), command=self._month_end)
        self.close_btn.pack(side="right")
        _btn(bar, "⬇ Export Payroll to Excel", self._export, 180).pack(side="right", padx=6)
        _btn(bar, "🖨 Print All Payslips", lambda: self._print(False), 150).pack(side="right")
        _btn(bar, "🖨 Payslip (selected)", lambda: self._print(True), 150).pack(side="right", padx=6)

        cards = ctk.CTkFrame(self, fg_color="transparent")
        cards.grid(row=1, column=0, sticky="ew", pady=(8, 6))
        self.cards = {}
        for i, (k, t) in enumerate([("employees", "Employees"), ("regular", "Regular Daily Salary"),
                                    ("live_wages", "+ Live Processing Wages"), ("commissions", "+ Commission"),
                                    ("earnings", "= Total Gross Earnings"), ("salary_payments", "− Salary Payments"),
                                    ("advances", "− Salary Advances"), ("loans", "− Loan Installments"),
                                    ("shortages", "− Shortages"), ("payable", "= Net Payable (Rs.)")]):
            cards.grid_columnconfigure(i, weight=1, uniform="c")
            fr, lab = stat_card(cards, t)
            fr.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 8, 0))
            self.cards[k] = lab
        self.table = Table(self, [("id", "Emp ID", 72, "center"), ("name", "Employee", 150, "w"),
                                  ("pos", "Job Position", 115, "w"), ("days", "Days Came", 75, "center"),
                                  ("rate", "Daily Rate", 85, "e"), ("base", "Regular Daily Salary", 135, "e"),
                                  ("live", "+ Live Processing Wages", 160, "e"), ("comm", "+ Commission", 100, "e"),
                                  ("bon", "+ Bonuses", 85, "e"), ("gross", "= Gross Earnings", 120, "e"),
                                  ("pays", "− Salary Payments", 128, "e"),
                                  ("adv", "− Salary Advances", 130, "e"), ("loan", "− Loan Installment", 135, "e"),
                                  ("rsho", "− Route Shortages", 130, "e"), ("ssho", "− Shop Cash Short.", 128, "e"),
                                  ("net", "= Net Payable", 112, "e")])
        self.table.grid(row=2, column=0, sticky="nsew")
        self.table.tree.tag_configure("neg", foreground="#C62828")
        self.table.tree.tag_configure("inactive", foreground="gray")
        self.table.tree.bind("<<TreeviewSelect>>", lambda e: self._show_detail())
        self.table.tree.bind("<Double-1>", lambda e: self._live_popup())

        self.detail_title = ctk.CTkLabel(self, text="Select an employee to see the breakdown", font=section_font(),
                                         anchor="w")
        self.detail_title.grid(row=3, column=0, sticky="ew", pady=(8, 4))
        det = ctk.CTkFrame(self, fg_color="transparent")
        det.grid(row=4, column=0, sticky="nsew")
        det.grid_columnconfigure(0, weight=5, uniform="d")
        det.grid_columnconfigure(1, weight=4, uniform="d")
        det.grid_columnconfigure(2, weight=7, uniform="d")
        det.grid_columnconfigure(3, weight=5, uniform="d")
        det.grid_rowconfigure(1, weight=1)
        bh = ctk.CTkFrame(det, fg_color="transparent")
        bh.grid(row=0, column=0, sticky="ew")
        ctk.CTkLabel(bh, text="Earnings & Salary Payments", text_color="gray").pack(side="left")
        self.live_btn = _btn(bh, "Live runs…", self._live_popup, 85, ghost=True, height=26)
        self.live_btn.pack(side="right")
        ctk.CTkLabel(det, text="Salary Advances", text_color="gray").grid(row=0, column=1, sticky="w", padx=(8, 0))
        sh = ctk.CTkFrame(det, fg_color="transparent")
        sh.grid(row=0, column=2, sticky="ew", padx=(8, 0))
        ctk.CTkLabel(sh, text="Shortages — SR Route (Unload kg) + Route Cash Handover + Own Shop Cash · click one, then adjust",
                     text_color="gray").pack(side="left")
        self.waive_btn = _btn(sh, "Adjust / Waive…", self._waive, 120, height=26)
        self.waive_btn.pack(side="right")
        _btn(sh, "Audit trail", self._waive_history, 90, ghost=True, height=26).pack(side="right", padx=6)
        self.d_bon = Table(det, [("label", "Item", 190, "w"), ("amt", "Rs.", 85, "e")])
        self.d_bon.grid(row=1, column=0, sticky="nsew")
        self.d_adv = Table(det, [("no", "No.", 92, "center"), ("date", "Date", 88, "center"),
                                 ("how", "Method", 80, "center"), ("amt", "Rs.", 90, "e")])
        self.d_adv.grid(row=1, column=1, sticky="nsew", padx=(8, 0))
        self.d_sho = Table(det, [("no", "Shortage", 85, "center"), ("ses", "Session", 75, "center"),
                                 ("day", "Date", 92, "center"), ("route", "Route / Shop", 110, "w"),
                                 ("prod", "Product", 90, "w"), ("kg", "kg", 60, "e"), ("val", "Value", 85, "e"),
                                 ("w", "Waived", 75, "e"), ("ded", "Deduct", 85, "e")])
        self.d_sho.grid(row=1, column=2, sticky="nsew", padx=(8, 0))
        lh = ctk.CTkFrame(det, fg_color="transparent")
        lh.grid(row=0, column=3, sticky="ew", padx=(8, 0))
        ctk.CTkLabel(lh, text="Loan Installments", text_color="gray").pack(side="left")
        self.loan_btn = _btn(lh, "Pause / Adjust…", self._loan_adjust, 115, height=26)
        self.loan_btn.pack(side="right")
        self.d_loan = Table(det, [("no", "Loan", 85, "center"), ("ded", "Deduct", 85, "e"),
                                  ("bal", "Balance After", 100, "e"), ("st", "Note", 90, "w")])
        self.d_loan.grid(row=1, column=3, sticky="nsew", padx=(8, 0))

    def _month(self):
        return self.month.get().split(" ")[0]

    def refresh(self, keep_month=False):
        months = pdb.get_months()
        labels = [f'{m["month"]} ({"Open" if m["status"] == "OPEN" else "Closed"})' for m in months]
        cur = self.month.get()
        self.month.configure(values=labels)
        if not keep_month or cur not in labels:
            self.month.set(next(l for l in labels if l.endswith("(Open)")))
        month = self._month()
        is_open = pdb.month_status(month) == "OPEN"
        self.state_lbl.configure(text="OPEN — live figures, changes allowed" if is_open else
                                 "CLOSED — locked snapshot (view / reprint only)",
                                 text_color="#2E7D32" if is_open else "gray")
        self.close_btn.configure(state="normal" if is_open else "disabled")
        self.waive_btn.configure(state="normal" if is_open else "disabled")
        self.loan_btn.configure(state="normal" if is_open else "disabled")
        try:
            rows = pdb.compute_payroll(month)
        except db.ValidationError as e:
            _warn(self, "Payroll", str(e))
            return
        self._rows = {str(r["employee_id"]): r for r in rows}
        sel = self.table.selected()
        self.table.load([(r["emp_code"], r["name"] + ("" if r["active"] else " (inactive)"), r["position"],
                          pdd.fmt_days(r["days_present"]), money(r.get("daily_rate", 0)), money(r["regular"]),
                          (money(r["live_wages"]) + f"  ({len(r['live_items'])} run{'s' if len(r['live_items']) != 1 else ''})")
                          if r["live_items"] else money(0), money(r["commissions"]), money(r["bonuses"]),
                          money(r["earnings"]), money(r["salary_payments"]), money(r["advances"]), money(r["loans"]),
                          money(r["shortages"] - r["shop_shortages"]), money(r["shop_shortages"]), money(r["net"]))
                         for r in rows],
                        iid_key=lambda n: str(rows[n]["employee_id"]),
                        tag_fn=lambda n: "neg" if rows[n]["net"] < 0 else ("inactive" if not rows[n]["active"] else None))
        T = pdb.payroll_totals(rows)
        for k, lab in self.cards.items():
            lab.configure(text=str(T[k]) if k == "employees" else money(T[k]))
        if sel and self.table.tree.exists(sel):
            self.table.tree.selection_set(sel)
        self._show_detail()

    def _sel(self):
        sid = self.table.selected()
        return self._rows.get(sid) if sid else None

    def _live_popup(self):
        """Drill-down: the Live processing runs (IDs, dates, wages) behind this employee's Live Processing Wages."""
        r = self._sel()
        if not r:
            return
        items = r["live_items"]
        if not items:
            messagebox.showinfo("Live Processing Wages", f"{r['emp_code']} {r['name']} has no Live processing wages in "
                                                         f"payroll {self._month()}.", parent=self)
            return
        lines = "\n".join(f"{w['date']}   {w['run_no']:<15} {w['animal']:<8} Rs. {money(w['amount'])}" for w in items)
        messagebox.showinfo("Live Processing Wages",
                            f"{r['emp_code']} {r['name']} · payroll {self._month()}\n\n{lines}\n\n"
                            f"Total Live Processing Wages: Rs. {money(r['live_wages'])} ({len(items)} run(s))",
                            parent=self)

    def _show_detail(self):
        r = self._sel()
        if not r:
            for t in (self.d_bon, self.d_adv, self.d_sho, self.d_loan):
                t.load([])
            self.detail_title.configure(text="Select an employee to see the breakdown")
            return
        self.detail_title.configure(
            text=f'{r["emp_code"]} {r["name"]}:  Daily Salary {money(r["regular"])} ({pdd.fmt_days(r["days_present"])} '
                 f'day(s)) + '
                 f'Live Wages {money(r["live_wages"])} + Commission {money(r["commissions"])}'
                 + (f' + Bonuses {money(r["bonuses"])}' if r["bonuses"] else "")
                 + f' − Payments {money(r["salary_payments"])} − Advances '
                 f'{money(r["advances"])} − Loan {money(r["loans"])} − Shortages {money(r["shortages"])} = Net '
                 f'{money(r["net"])}'
                 + (f'   (shortages Rs. {money(r["shortage_gross"])}, waived {money(r["waived"])})' if r["waived"]
                    else ""))
        di = r.get("daily_items", [])
        dtxt = f"{r['days_full']} Present" + (f" + {r['days_half']} Half Day" if r["days_half"] else "") + \
            f" = {pdd.fmt_days(r['days_present'])} day(s)"
        earn = ([(f"Daily salary — {dtxt}", money(r["daily_salary"]))] if di else []) \
            + [(f"Live wages — {len(r['live_items'])} run(s)", money(r["live_wages"]))] * bool(r["live_items"]) \
            + [(f"Commission {c['no']} ({c['date']})", money(c["amount"])) for c in r.get("comm_items", [])] \
            + [(b["label"], money(b["amount"])) for b in r["bonus_items"]] \
            + [(f"− Salary payment {x['no']} ({x['date']})", money(x["amount"])) for x in r.get("pay_items", [])]
        self.d_bon.load(earn, iid_key=lambda n: str(n))
        self.d_adv.load([(a["adv_no"], a["date"], pdb.ADV_METHODS.get(a["method"], "Carried"), money(a["amount"]))
                         for a in r["advance_items"]])
        li = r.get("loan_items", [])
        self.d_loan.load([(x["loan_no"], money(x["deduct"]), money(x["balance_after"]),
                           ("Skipped" if x["deduct"] <= 0.004 else "Changed") if x.get("override") else
                           (x.get("detail") or ""))
                          for x in li], iid_key=lambda n: str(li[n]["id"]),
                         tag_fn=lambda n: "alert" if li[n].get("override") else None)
        sh = r["shortage_items"]
        self.d_sho.load([(x["shortage_no"], x["session_no"], x["day"], x["route"], x["product"],
                          f'{x["shortage_kg"]:,.3f}', money(x["value"]), money(x["waived"]), money(x["deduct"]))
                         for x in sh], iid_key=lambda n: str(sh[n].get("uid", sh[n]["id"])))

    def _loan_adjust(self):
        r = self._sel()
        lid = self.d_loan.selected()
        item = next((x for x in (r or {}).get("loan_items", []) if str(x["id"]) == lid), None) if lid else None
        if not item:
            messagebox.showinfo("Loan installment", "Select an employee, then one of their loan installments.",
                                parent=self)
            return
        if item.get("scheduled"):
            messagebox.showinfo("Loan installment", f"{item['loan_no']} has an installment schedule "
                                                    f"({item.get('detail', '')}).\n\nTo skip one, use Employee Loans › "
                                                    "Skip / Defer Next Installment — the schedule moves forward and "
                                                    "nothing is doubled.", parent=self)
            return
        LoanMonthDialog(self, self._month(), item, on_done=self.refresh)

    def _selected_shortage(self):
        r = self._sel()
        sid = self.d_sho.selected()
        if not r or not sid:
            return None
        return next((x for x in r["shortage_items"] if str(x.get("uid", x["id"])) == sid), None)

    def _waive(self):
        x = self._selected_shortage()
        if not x:
            messagebox.showinfo("Adjust Shortage", "Select an employee, then one of their shortages.", parent=self)
            return
        WaiveDialog(self, x, on_done=self.refresh)

    def _waive_history(self):
        x = self._selected_shortage()
        if not x:
            messagebox.showinfo("Audit trail", "Select one of the shortages first.", parent=self)
            return
        if x.get("kind") in ("SHOP", "ROUTECASH"):
            messagebox.showinfo(f"Audit trail — {x['shortage_no']}",
                                ("Route Cash Handover Shortage " if x.get("kind") == "ROUTECASH" else
                                 "Own Shop cash shortage ") + f"{x['shortage_no']} · {x['route']} · session {x['session_no']}"
                                f" · {x['day']}\nActual shortage Rs. {money(x['value'])} · manager-approved deduction "
                                f"Rs. {money(x['deduct'])}" + (f"\nReason: {x['waive_reason']}" if x["waive_reason"]
                                                               else "") +
                                "\n\nEvery change is also in History › Audit log.", parent=self)
            return
        hist = pdb.get_shortage_adjustments(x["id"])
        txt = "\n".join(f'{h["created_at"][:16]}  waived Rs. {money(h["waive_amount"])}  ·  {h["reason"]}'
                        for h in hist) or "No adjustments — the full value is deducted."
        messagebox.showinfo(f"Audit trail — {x['shortage_no']}", txt, parent=self)

    def _print(self, selected):
        import printing as pr
        import payroll_print
        import deps
        ids = None
        if selected:
            r = self._sel()
            if not r:
                messagebox.showinfo("Payslip", "Select an employee first.", parent=self)
                return
            ids = [r["employee_id"]]
        try:
            path = deps.with_install(self, lambda: payroll_print.build_payslips_pdf(self._month(), ids), "Printing")
        except pr.PrintError as e:
            _warn(self, "Payslip", str(e))
            return
        if path:
            try:
                pr.open_file(path)
            except OSError as e:
                _warn(self, "Payslip", str(e))

    def _export(self):
        export_payroll(self, self._month())

    def _month_end(self):
        month = self._month()
        if pdb.month_status(month) != "OPEN":
            return
        MonthEndDialog(self, month, on_done=lambda: (self.win.refresh_all(), self.win.changed()))


def export_payroll(parent, month, path=None, ask=True):
    """Export the payroll sheet + detail sheets to Excel. Returns the path (or None)."""
    from tkinter import filedialog
    import reports
    import reports_center as rc
    import deps
    import printing as pr
    folder = os.path.join(reports.REPORT_DIR, "Payroll")
    os.makedirs(folder, exist_ok=True)
    if not path:
        path = filedialog.asksaveasfilename(parent=parent, title="Export payroll to Excel", initialdir=folder,
                                            initialfile=f"Payroll_{month}.xlsx", defaultextension=".xlsx",
                                            filetypes=[("Excel workbook", "*.xlsx")])
        if not path:
            return None
    try:
        deps.with_install(parent, lambda: rc.export_multi(path, pdb.excel_results(month), f"Payroll month {month}"),
                          "Excel export")
    except reports.ReportError as e:
        _warn(parent, "Export", str(e))
        return None
    if ask and messagebox.askyesno("Export", f"Saved:\n{path}\n\nOpen it now?", parent=parent):
        try:
            pr.open_file(path)
        except OSError as e:
            _warn(parent, "Export", str(e))
    return path


class WaiveDialog(ctk.CTkToplevel):
    def __init__(self, master, x, on_done):
        super().__init__(master)
        self.x, self.on_done = x, on_done
        self.kind = x.get("kind", "SR")
        self.shop = self.kind in ("SHOP", "ROUTECASH")      # cash shortages: adjust the approved deduction
        self.title(f"Adjust {'Route Cash' if self.kind == 'ROUTECASH' else ('Shop Cash' if self.shop else 'SR')} "
                   f"Shortage {x['shortage_no']}")
        self.geometry("460x330")
        self.resizable(False, False)
        self.transient(master.winfo_toplevel())
        ctk.CTkLabel(self, text=f"{x['shortage_no']} · {x['session_no']} · {x['day']} · {x['route']}",
                     font=section_font()).pack(anchor="w", padx=16, pady=(14, 2))
        ctk.CTkLabel(self, text=(f"Actual cash shortage Rs. {money(x['value'])} · now deducting Rs. {money(x['deduct'])}"
                                 if self.shop else
                                 f"{x['product']} {x['shortage_kg']:,.3f} kg short · value Rs. {money(x['value'])}"),
                     text_color="gray").pack(anchor="w", padx=16)
        ctk.CTkLabel(self, text="Amount to waive (Rs.) — 0 deducts the full value").pack(anchor="w", padx=16,
                                                                                       pady=(12, 0))
        self.amt = add_input_rule(ctk.CTkEntry(self, width=160), "money")
        self.amt.insert(0, f"{x['waived']:.2f}")
        self.amt.pack(anchor="w", padx=16)
        bb = ctk.CTkFrame(self, fg_color="transparent")
        bb.pack(anchor="w", padx=16, pady=4)
        _btn(bb, "Waive all", lambda: self._set(x["value"]), 90, ghost=True).pack(side="left")
        _btn(bb, "Waive half", lambda: self._set(round(x["value"] / 2, 2)), 90, ghost=True).pack(side="left", padx=6)
        _btn(bb, "Deduct full", lambda: self._set(0), 90, ghost=True).pack(side="left")
        ctk.CTkLabel(self, text="Reason * (kept in the audit log)").pack(anchor="w", padx=16, pady=(8, 0))
        self.reason = ctk.CTkEntry(self, width=420)
        self.reason.pack(anchor="w", padx=16)
        _btn(self, "Save Adjustment", self._save, 200, height=36).pack(pady=14)
        self.after(150, self.grab_set)

    def _set(self, v):
        self.amt.delete(0, "end")
        self.amt.insert(0, f"{v:.2f}")

    def _save(self):
        try:
            fn = {"ROUTECASH": pdb.adjust_route_cash_shortage, "SHOP": pdb.adjust_shop_shortage}.get(
                self.kind, pdb.adjust_shortage)
            fn(self.x["id"], self.amt.get(), self.reason.get())
        except db.ValidationError as e:
            _warn(self, "Adjust Shortage", str(e))
            return
        self.destroy()
        self.on_done()


class MonthEndDialog(ctk.CTkToplevel):
    def __init__(self, master, month, on_done):
        super().__init__(master)
        self.month, self.on_done, self.master_panel = month, on_done, master
        rows = pdb.compute_payroll(month)
        self.T = T = pdb.payroll_totals(rows)
        neg = [r for r in rows if r["net"] < 0]
        self.title(f"Complete Payroll Month-End — {month}")
        self.geometry("560x545")
        self.resizable(False, False)
        self.transient(master.winfo_toplevel())
        ctk.CTkLabel(self, text=f"Complete Payroll Month-End · {month}", font=title_font()).pack(anchor="w", padx=18,
                                                                                               pady=(16, 4))
        summary = (f"{T['employees']} employee(s)\n"
                   f"Base salaries        Rs. {money(T['base'])}\n"
                   f"+ Bonuses/allowances Rs. {money(T['bonuses'])}\n"
                   f"+ Live processing wages Rs. {money(T['live_wages'])}\n"
                   f"− Salary advances    Rs. {money(T['advances'])}\n"
                   f"− Loan installments  Rs. {money(T['loans'])}\n"
                   f"− Shortages (SR route + shop cash) Rs. {money(T['shortages'])}\n"
                   f"= Net payable        Rs. {money(T['payable'])}")
        ctk.CTkLabel(self, text=summary, justify="left", font=ctk.CTkFont(family="Consolas", size=13)).pack(
            anchor="w", padx=18)
        if neg:
            ctk.CTkLabel(self, text=f"{len(neg)} employee(s) have deductions above their pay; the balance is carried "
                                    "to next month as an advance.", text_color="#E65100", wraplength=520,
                         justify="left").pack(anchor="w", padx=18, pady=(6, 0))
        if month >= date.today().strftime("%Y-%m"):
            ctk.CTkLabel(self, text=f"Note: {month} hasn't ended yet. Advances or shortages added later go to the "
                                    "next payroll month.", text_color="gray", wraplength=520, justify="left").pack(
                anchor="w", padx=18, pady=(4, 0))
        f = ctk.CTkFrame(self, fg_color="transparent")
        f.pack(anchor="w", padx=18, pady=(10, 0))
        ctk.CTkLabel(f, text="Salary pay date").grid(row=0, column=0, sticky="w")
        self.day = DateEntry(f)
        self.day.set(date.today().isoformat())
        self.day.grid(row=0, column=1, sticky="w", padx=8)
        self.post = ctk.CTkCheckBox(f, text="Post total net salaries to Finance as a 'Monthly Staff Salaries' expense",
                                    fg_color=INDIGO, hover_color=INDIGO_HOVER)
        self.post.select()
        self.post.grid(row=1, column=0, columnspan=3, sticky="w", pady=(8, 2))
        ctk.CTkLabel(f, text="Paid by").grid(row=2, column=0, sticky="w")
        self.method = ctk.CTkSegmentedButton(f, values=["Cash", "Bank Transfer"], selected_color=INDIGO,
                                             selected_hover_color=INDIGO_HOVER)
        self.method.set("Cash")
        self.method.grid(row=2, column=1, sticky="w", padx=8, pady=4)
        self.notes = ctk.CTkEntry(self, width=520, placeholder_text="Notes (optional)")
        self.notes.pack(anchor="w", padx=18, pady=(8, 4))
        ctk.CTkLabel(self, text="This marks the included advances and shortages as Deducted / Settled, posts each "
                                "loan installment to its loan (reducing the Remaining Balance; a loan reaching 0 is "
                                "Completed), locks "
                                f"{month}, saves a Monthly Payroll Summary Excel report and opens the next month.",
                     wraplength=520, justify="left", text_color="gray").pack(anchor="w", padx=18, pady=(4, 6))
        ctk.CTkButton(self, text=f"🔒 Complete Payroll Month-End for {month}", height=40, fg_color=INDIGO_DARK,
                      hover_color=INDIGO_HOVER, font=ctk.CTkFont(size=14, weight="bold"), command=self._go).pack(
            fill="x", padx=18, pady=(4, 14))
        self.after(150, self.grab_set)

    def _go(self):
        if not messagebox.askyesno("Payroll Month-End", f"Close payroll {self.month}? This can't be undone.",
                                   parent=self):
            return
        try:
            res = pdb.close_month(self.month, self.day.get(), bool(self.post.get()),
                                  "CASH" if self.method.get() == "Cash" else "BANK", self.notes.get())
        except db.ValidationError as e:
            _warn(self, "Payroll Month-End", str(e))
            return
        import reports
        path = os.path.join(reports.REPORT_DIR, "Payroll", f"Payroll_Summary_{self.month}.xlsx")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        saved = export_payroll(self, self.month, path=path, ask=False)
        if saved:
            pdb.set_report_path(self.month, saved)
        msg = (f"Payroll {self.month} closed ✓\nNet payable Rs. {money(res['totals']['payable'])} "
               f"({res['totals']['employees']} employees)\n\n")
        msg += f"Summary report: {saved}\n" if saved else "The Excel summary could not be saved.\n"
        if res["expense_no"]:
            msg += f"Finance expense {res['expense_no']} posted (Monthly Staff Salaries).\n"
        if res["expense_error"]:
            msg += f"Finance expense NOT posted: {res['expense_error']}\n"
        msg += f"\nPayroll month {res['next_month']} is now open."
        self.destroy()
        self.on_done()
        messagebox.showinfo("Payroll Month-End", msg, parent=self.master_panel)


# =========================================================================== #
# Employees
# =========================================================================== #
class EmployeesPanel(ctk.CTkFrame):
    def __init__(self, master, win):
        super().__init__(master, fg_color="transparent")
        self.win = win
        self.edit_id = None
        self.grid_columnconfigure(0, weight=3)
        self.grid_columnconfigure(1, weight=2)
        self.grid_rowconfigure(1, weight=1)
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self.search = ctk.CTkEntry(bar, width=260, placeholder_text="Search name, ID, NIC, phone, position…")
        self.search.pack(side="left")
        self.search.bind("<KeyRelease>", lambda e: self.refresh())
        self.show_inactive = ctk.CTkCheckBox(bar, text="Show inactive", command=self.refresh, fg_color=INDIGO,
                                             hover_color=INDIGO_HOVER)
        self.show_inactive.select()
        self.show_inactive.pack(side="left", padx=10)
        self.count = ctk.CTkLabel(bar, text="", text_color="gray")
        self.count.pack(side="right")
        self.table = Table(self, [("id", "Emp ID", 75, "center"), ("name", "Full Name", 170, "w"),
                                  ("pos", "Job Position", 160, "w"), ("loc", "Location", 150, "w"),
                                  ("base", "Daily Rate (Rs.)", 110, "e"), ("sr", "SR Link", 70, "center"),
                                  ("st", "Status", 70, "center")])
        self.table.grid(row=1, column=0, sticky="nsew")
        self.table.tree.tag_configure("inactive", foreground="gray")
        self.table.tree.bind("<<TreeviewSelect>>", lambda e: self._load_selected())

        f = ctk.CTkScrollableFrame(self)
        f.grid(row=0, column=1, rowspan=2, sticky="nsew", padx=(12, 0))
        f.grid_columnconfigure(0, weight=1)
        self.form_title = ctk.CTkLabel(f, text="Register Employee", font=section_font())
        self.form_title.grid(row=0, column=0, sticky="w", padx=8, pady=(8, 2))
        self.code_lbl = ctk.CTkLabel(f, text="", text_color="gray")
        self.code_lbl.grid(row=1, column=0, sticky="w", padx=8)
        r = 2

        def field(label, widget):
            nonlocal r
            ctk.CTkLabel(f, text=label).grid(row=r, column=0, sticky="w", padx=8, pady=(6, 0))
            widget.grid(row=r + 1, column=0, sticky="ew", padx=8)
            r += 2
            return widget
        self.name = field("Full Name *", ctk.CTkEntry(f))
        self.name.bind("<FocusOut>", lambda e: self._pos_changed())
        self.nic = field("NIC (901234567V or 199012345678)",
                         add_input_rule(ctk.CTkEntry(f, placeholder_text="old 9 digits + V/X, or 12 digits"), "nic"))
        self.phone = field("Phone (10 digits)", add_input_rule(ctk.CTkEntry(f, placeholder_text="e.g. 0771234567"),
                                                               "phone"))
        self.position = field("Job Position * (type to search)",
                              SearchSelect(f, values=["—"], width=300, command=lambda _: self._pos_changed()))
        self.location = field("Assigned Location *", SearchSelect(f, values=[pdb.WAREHOUSE], width=300))
        self.base = field("Daily Salary Rate (Rs.) *", add_input_rule(ctk.CTkEntry(f, placeholder_text="0.00"),
                                                                      "money", required=True))
        self.rate_hint = ctk.CTkLabel(f, text="Salary = Present days × the daily rate (Half Day = 0.5 ×). A changed rate applies from "
                                             "today — days already generated keep their rate.", text_color="gray",
                                      wraplength=240, justify="left", font=ctk.CTkFont(size=11))
        self.rate_hint.grid(row=r, column=0, sticky="w", padx=8)
        r += 1
        self.sr_lbl = ctk.CTkLabel(f, text="SR Profile Link (shortages sync)", anchor="w")
        self.sr_lbl.grid(row=r, column=0, sticky="w", padx=8, pady=(6, 0))
        self.sr_link = SearchSelect(f, values=[NO_LINK], width=300)
        self.sr_link.grid(row=r + 1, column=0, sticky="ew", padx=8)
        r += 2
        self.active = ctk.CTkCheckBox(f, text="Active (on the payroll)", fg_color=INDIGO, hover_color=INDIGO_HOVER)
        self.active.grid(row=r, column=0, sticky="w", padx=8, pady=(10, 0))
        r += 1
        self.notes = field("Notes", ctk.CTkEntry(f))
        bb = ctk.CTkFrame(f, fg_color="transparent")
        bb.grid(row=r, column=0, sticky="ew", padx=8, pady=(12, 8))
        self.save_btn = _btn(bb, "Register Employee", self._save, 170, height=36)
        self.save_btn.pack(side="left")
        _btn(bb, "Clear", self.clear, 80, ghost=True).pack(side="left", padx=8)
        self.clear()

    def refresh(self):
        self._positions = {p["name"]: p for p in pdb.get_positions()}
        act = [n for n, p in self._positions.items() if p["is_active"]]
        cur = self.position.get()
        self.position.configure(values=act or ["—"])
        if cur in act:
            self.position.set(cur)
        self._locations = dict(pdb.get_locations())
        cur = self.location.get()
        self.location.configure(values=list(self._locations))
        self.location.set(cur if cur in self._locations else pdb.WAREHOUSE)
        emps = pdb.get_employees(search=self.search.get().strip())
        if not self.show_inactive.get():
            emps = [e for e in emps if e["is_active"]]
        self._emps = {str(e["id"]): e for e in emps}
        self.table.load([(e["emp_code"], e["full_name"], e["position"], e["location"], money(e.get("daily_rate") or 0),
                          e["sr_code"] or ("—" if e["is_sr"] else ""), "Active" if e["is_active"] else "Inactive")
                         for e in emps], iid_key=lambda n: str(emps[n]["id"]),
                        tag_fn=lambda n: None if emps[n]["is_active"] else "inactive")
        self.count.configure(text=f"{len(emps)} employee(s)")
        self._pos_changed()

    def _pos_changed(self):
        p = getattr(self, "_positions", {}).get(self.position.get())
        is_sr = bool(p and p["is_sr"])
        if is_sr:
            srs = pdb.get_linkable_srs(self.edit_id)
            self._sr_by_label = {f'{s["sr_code"]} · {s["name"]}' + ("" if s["active"] else " (inactive)"): s["id"]
                                 for s in srs}
            cur = self.sr_link.get()
            vals = [NO_LINK, NEW_SR] + list(self._sr_by_label)
            self.sr_link.configure(values=vals)
            if cur not in vals or (cur in (NO_LINK, NEW_SR, "") and self.edit_id is None):
                match = next((l for l, i in self._sr_by_label.items()
                              if l.split(" · ", 1)[1].split(" (")[0].lower() == self.name.get().strip().lower()), None)
                self.sr_link.set(match or NEW_SR)
            self.sr_lbl.configure(text_color=("gray10", "gray90"))
            self.sr_link.configure(state="normal")
        else:
            self.sr_link.configure(values=[NO_LINK])
            self.sr_link.set(NO_LINK)
            self.sr_lbl.configure(text_color="gray")
            self.sr_link.configure(state="disabled")

    def clear(self):
        self.edit_id = None
        for e in (self.name, self.nic, self.phone, self.base, self.notes):
            e.delete(0, "end")
        self.active.select()
        self.form_title.configure(text="Register Employee")
        self.rate_hint.configure(text="Salary = Present days × the daily rate (Half Day = 0.5 ×). A changed rate applies from today — days already generated keep their rate.")
        self.save_btn.configure(text="Register Employee")
        self.code_lbl.configure(text=f"New Employee ID: {pdb.preview_emp_code()}")
        self.sr_link.set(NO_LINK)
        self.table.tree.selection_remove(self.table.tree.selection())

    def _load_selected(self):
        sid = self.table.selected()
        e = getattr(self, "_emps", {}).get(sid) if sid else None
        if not e:
            return
        self.edit_id = e["id"]
        for w, v in ((self.name, e["full_name"]), (self.nic, e["nic"]), (self.phone, e["phone"]),
                     (self.base, f'{e.get("daily_rate") or 0:.2f}'), (self.notes, e["notes"])):
            w.delete(0, "end")
            w.insert(0, v)
        self.position.set(e["position"])
        self.location.set(e["location"] if e["location"] in self._locations else pdb.WAREHOUSE)
        self.active.select() if e["is_active"] else self.active.deselect()
        self.form_title.configure(text=f"Edit Employee {e['emp_code']}")
        hist = pdd.rate_history(e["id"])
        self.rate_hint.configure(text="Rate history:\n" + "\n".join(
            f"• Rs. {money(h['daily_rate'])} from {'the start' if h['effective_from'] < '2001' else h['effective_from']}"
            for h in hist[:3]) + "\nA changed rate applies from today; days already generated keep their rate."
            if hist else "Salary = Present days × the daily rate (Half Day = 0.5 ×). A changed rate applies from today — days already generated keep their rate.")
        self.code_lbl.configure(text=f"Employee ID: {e['emp_code']}")
        self.save_btn.configure(text="Save Changes")
        self.sr_link.set("")
        self._pos_changed()
        if e["sr_id"]:
            lab = next((l for l, i in self._sr_by_label.items() if i == e["sr_id"]), None)
            if lab:
                self.sr_link.set(lab)
        elif e["is_sr"]:
            self.sr_link.set(NO_LINK)

    def _save(self):
        p = self._positions.get(self.position.get())
        link = self.sr_link.get()
        sr = None
        if p and p["is_sr"]:
            sr = "NEW" if link == NEW_SR else self._sr_by_label.get(link)
        data = {"full_name": self.name.get(), "nic": self.nic.get(), "phone": self.phone.get(),
                "position_id": p["id"] if p else None, "shop_id": self._locations.get(self.location.get()),
                "daily_rate": self.base.get(), "is_active": bool(self.active.get()), "notes": self.notes.get(),
                "sr_link": sr}
        try:
            code = pdb.save_employee(self.edit_id, data)
        except db.ValidationError as e:
            show_invalid(self, "Employee", e, {"full_name": self.name, "nic": self.nic, "phone": self.phone,
                                               "daily_rate": self.base, "position": self.position,
                                               "location": self.location})
            return
        was_new = self.edit_id is None
        self.clear()
        self.refresh()
        self.win.changed()
        messagebox.showinfo("Employee", f"{code} {'registered' if was_new else 'saved'} ✓"
                            + ("\nA new SR profile was created and linked." if sr == "NEW" else ""), parent=self)


# =========================================================================== #
# Job Positions
# =========================================================================== #
class PositionsPanel(ctk.CTkFrame):
    def __init__(self, master, win):
        super().__init__(master, fg_color="transparent")
        self.win = win
        self.edit_id = None
        self.grid_columnconfigure(0, weight=3)
        self.grid_columnconfigure(1, weight=2)
        self.grid_rowconfigure(0, weight=1)
        self.table = Table(self, [("name", "Job Position", 260, "w"), ("sr", "SR Position", 100, "center"),
                                  ("emp", "Employees", 90, "center"), ("st", "Status", 90, "center")])
        self.table.grid(row=0, column=0, sticky="nsew")
        self.table.tree.tag_configure("inactive", foreground="gray")
        self.table.tree.bind("<<TreeviewSelect>>", lambda e: self._load())
        f = ctk.CTkFrame(self)
        f.grid(row=0, column=1, sticky="new", padx=(12, 0))
        self.title_lbl = ctk.CTkLabel(f, text="Add Job Position", font=section_font())
        self.title_lbl.pack(anchor="w", padx=12, pady=(10, 4))
        ctk.CTkLabel(f, text="Position name *").pack(anchor="w", padx=12)
        self.name = ctk.CTkEntry(f, width=320)
        self.name.pack(anchor="w", padx=12)
        self.is_sr = ctk.CTkCheckBox(f, text="This is a Sales Representative position (links to SR profiles)",
                                     fg_color=INDIGO, hover_color=INDIGO_HOVER)
        self.is_sr.pack(anchor="w", padx=12, pady=(10, 0))
        self.active = ctk.CTkCheckBox(f, text="Active (shown in the employee form)", fg_color=INDIGO,
                                      hover_color=INDIGO_HOVER)
        self.active.pack(anchor="w", padx=12, pady=(8, 0))
        bb = ctk.CTkFrame(f, fg_color="transparent")
        bb.pack(anchor="w", padx=12, pady=12)
        self.save_btn = _btn(bb, "Add Position", self._save, 140)
        self.save_btn.pack(side="left")
        _btn(bb, "Clear", self.clear, 80, ghost=True).pack(side="left", padx=8)
        self.clear()

    def refresh(self):
        ps = pdb.get_positions()
        self._ps = {str(p["id"]): p for p in ps}
        self.table.load([(p["name"], "✔" if p["is_sr"] else "", p["employees"],
                          "Active" if p["is_active"] else "Inactive") for p in ps],
                        iid_key=lambda n: str(ps[n]["id"]), tag_fn=lambda n: None if ps[n]["is_active"] else "inactive")

    def clear(self):
        self.edit_id = None
        self.name.delete(0, "end")
        self.is_sr.deselect()
        self.active.select()
        self.title_lbl.configure(text="Add Job Position")
        self.save_btn.configure(text="Add Position")

    def _load(self):
        sid = self.table.selected()
        p = self._ps.get(sid) if sid else None
        if not p:
            return
        self.edit_id = p["id"]
        self.name.delete(0, "end")
        self.name.insert(0, p["name"])
        self.is_sr.select() if p["is_sr"] else self.is_sr.deselect()
        self.active.select() if p["is_active"] else self.active.deselect()
        self.title_lbl.configure(text="Edit Job Position")
        self.save_btn.configure(text="Save Changes")

    def _save(self):
        try:
            pdb.save_position(self.edit_id, self.name.get(), bool(self.is_sr.get()), bool(self.active.get()))
        except db.ValidationError as e:
            _warn(self, "Job Position", str(e))
            return
        self.clear()
        self.refresh()
        self.win.emps.refresh()


# =========================================================================== #
# Salary Advances
# =========================================================================== #
class AdvancesPanel(ctk.CTkFrame):
    def __init__(self, master, win):
        super().__init__(master, fg_color="transparent")
        self.win = win
        self.grid_columnconfigure(0, weight=3)
        self.grid_columnconfigure(1, weight=2)
        self.grid_rowconfigure(2, weight=1)
        f = ctk.CTkFrame(self)
        f.grid(row=0, column=0, columnspan=2, sticky="ew")
        for c, h in enumerate(("Employee *", "Date", "Amount (Rs.) *", "Paid by", "Notes")):
            ctk.CTkLabel(f, text=h).grid(row=0, column=c, sticky="w", padx=(12, 0), pady=(8, 0))
        self.emp = SearchSelect(f, values=["—"], width=330)
        self.emp.grid(row=1, column=0, padx=(12, 0), pady=(0, 10))
        self.day = DateEntry(f)
        self.day.set(date.today().isoformat())
        self.day.grid(row=1, column=1, padx=(12, 0), pady=(0, 10))
        self.amt = add_input_rule(ctk.CTkEntry(f, width=120, placeholder_text="0.00"), "money")
        self.amt.grid(row=1, column=2, padx=(12, 0), pady=(0, 10))
        self.amt.bind("<Return>", lambda e: self._add())
        self.method = ctk.CTkSegmentedButton(f, values=list(pdb.ADV_METHODS.values()), selected_color=INDIGO,
                                             selected_hover_color=INDIGO_HOVER)
        self.method.set("Cash")
        self.method.grid(row=1, column=3, padx=(12, 0), pady=(0, 10))
        self.notes = ctk.CTkEntry(f, width=220)
        self.notes.grid(row=1, column=4, padx=(12, 0), pady=(0, 10))
        _btn(f, "Record Advance", self._add, 130).grid(row=1, column=5, padx=12, pady=(0, 10))
        self.info = ctk.CTkLabel(self, text="", text_color="gray", anchor="w")
        self.info.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(6, 4))
        left = ctk.CTkFrame(self, fg_color="transparent")
        left.grid(row=2, column=0, sticky="nsew")
        left.grid_columnconfigure(0, weight=1)
        left.grid_rowconfigure(1, weight=1)
        bar = ctk.CTkFrame(left, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        self.scope = ctk.CTkSegmentedButton(bar, values=["Unrecovered", "All advances"], command=lambda _: self.refresh(),
                                            selected_color=INDIGO, selected_hover_color=INDIGO_HOVER)
        self.scope.set("Unrecovered")
        self.scope.pack(side="left")
        _btn(bar, "Delete Advance", self._delete, 120, danger=True).pack(side="right")
        self.table = Table(left, [("no", "Advance No.", 95, "center"), ("date", "Date", 90, "center"),
                                  ("emp", "Emp ID", 75, "center"), ("name", "Employee", 160, "w"),
                                  ("how", "Method", 100, "center"), ("amt", "Amount", 100, "e"),
                                  ("pm", "Payroll Month", 95, "center"), ("st", "Status", 140, "w"),
                                  ("notes", "Notes", 160, "w")])
        self.table.grid(row=1, column=0, sticky="nsew")
        self.table.tree.tag_configure("done", foreground="gray")
        right = ctk.CTkFrame(self, fg_color="transparent")
        right.grid(row=2, column=1, sticky="nsew", padx=(12, 0))
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(1, weight=1)
        self.sum_title = ctk.CTkLabel(right, text="", font=section_font(), anchor="w")
        self.sum_title.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        self.sum_table = Table(right, [("emp", "Emp ID", 75, "center"), ("name", "Employee", 170, "w"),
                                       ("n", "Advances", 75, "center"), ("amt", "Unrecovered (Rs.)", 130, "e")])
        self.sum_table.grid(row=1, column=0, sticky="nsew")

    def refresh(self):
        self._emps = self.win.employee_choices(active_only=True)
        cur = self.emp.get()
        vals = list(self._emps) or ["— no active employees —"]
        self.emp.configure(values=vals)
        self.emp.set(cur if cur in self._emps else vals[0])
        om = pdb.get_open_month()
        self.info.configure(text=f"Advances are deducted in the open payroll month ({om}); an advance dated in a "
                                 "later month waits for that month's payroll.")
        rows = pdb.get_advances(status="OPEN" if self.scope.get() == "Unrecovered" else None)
        self._rows = {str(a["id"]): a for a in rows}
        self.table.load([(a["adv_no"], a["adv_date"], a["emp_code"], a["full_name"],
                          pdb.ADV_METHODS.get(a["method"], "Carried forward"), money(a["amount"]), a["payroll_month"],
                          "Unrecovered" if a["status"] == "OPEN" else f"Deducted / Settled ({a['settled_month']})",
                          a["notes"]) for a in rows], iid_key=lambda n: str(rows[n]["id"]),
                        tag_fn=lambda n: "done" if rows[n]["status"] != "OPEN" else None)
        tot = pdb.open_advance_totals(om)
        emps = {e["id"]: e for e in pdb.get_employees()}
        counts = {}
        for a in pdb.get_advances(status="OPEN"):
            if a["payroll_month"] <= om:
                counts[a["employee_id"]] = counts.get(a["employee_id"], 0) + 1
        items = sorted(tot.items(), key=lambda kv: emps[kv[0]]["emp_code"])
        self.sum_title.configure(text=f"Unrecovered advances for payroll {om} · Rs. {money(sum(tot.values()))}")
        self.sum_table.load([(emps[i]["emp_code"], emps[i]["full_name"], counts.get(i, 0), money(v))
                             for i, v in items])

    def _add(self):
        e = self._emps.get(self.emp.get())
        if not e:
            _warn(self, "Salary Advance", "Choose the employee from the list.")
            return
        method = next(k for k, v in pdb.ADV_METHODS.items() if v == self.method.get())
        try:
            res = pdb.add_advance(e["id"], self.day.get(), self.amt.get(), method, self.notes.get())
        except db.ValidationError as err:
            show_invalid(self, "Salary Advance", err, {"date": self.day, "amount": self.amt})
            return
        self.amt.delete(0, "end")
        self.notes.delete(0, "end")
        self.refresh()
        self.info.configure(text=f"{res['adv_no']} recorded for {e['full_name']} — deducted in payroll "
                                 f"{res['payroll_month']}.", text_color="#2E7D32")

    def _delete(self):
        sid = self.table.selected()
        a = self._rows.get(sid) if sid else None
        if not a:
            messagebox.showinfo("Delete Advance", "Select an advance first.", parent=self)
            return
        if not messagebox.askyesno("Delete Advance", f"Delete {a['adv_no']} ({a['full_name']}, Rs. "
                                                     f"{money(a['amount'])})?", parent=self):
            return
        try:
            pdb.delete_advance(a["id"])
        except db.ValidationError as e:
            _warn(self, "Delete Advance", str(e))
            return
        self.refresh()


# =========================================================================== #
# Employee Loans (separate from salary advances)
# =========================================================================== #
LOAN_METHOD_LABELS = {"Cash": "CASH", "Bank Transfer": "BANK", "Cheque": "CHEQUE"}
LOAN_FREQ_WORD = {True: "weekly", False: "monthly"}


class LoansPanel(ctk.CTkFrame):
    def __init__(self, master, win):
        super().__init__(master, fg_color="transparent")
        self.win = win
        self._rows = {}
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=2)
        self.grid_rowconfigure(3, weight=3)
        f = ctk.CTkFrame(self)
        f.grid(row=0, column=0, sticky="ew")
        ctk.CTkLabel(f, text="Issue a new employee loan", font=section_font()).grid(
            row=0, column=0, columnspan=8, sticky="w", padx=12, pady=(8, 2))
        for c, h in enumerate(("Employee *", "Loan Date", "Loan Amount (Rs.) *", "Repayment Frequency",
                               "First Installment Due *", "Repay by", "")):
            ctk.CTkLabel(f, text=h).grid(row=1, column=c, sticky="w", padx=(12, 0))
        self.emp = SearchSelect(f, values=["—"], width=260)
        self.emp.grid(row=2, column=0, padx=(12, 0), sticky="w")
        self.day = DateEntry(f)
        self.day.set(date.today().isoformat())
        self.day.grid(row=2, column=1, padx=(12, 0), sticky="w")
        self.amount = add_input_rule(ctk.CTkEntry(f, width=120, placeholder_text="0.00", justify="right"), "money")
        self.amount.grid(row=2, column=2, padx=(12, 0), sticky="w")
        self.amount.bind("<KeyRelease>", lambda e: self._calc())
        self.freq = ctk.CTkSegmentedButton(f, values=["Monthly", "Weekly"], command=lambda _: self._calc(),
                                           selected_color=INDIGO, selected_hover_color=INDIGO_HOVER)
        self.freq.set("Monthly")
        self.freq.grid(row=2, column=3, padx=(12, 0), sticky="w")
        self.first_due = DateEntry(f, command=self._calc)
        self.first_due.grid(row=2, column=4, padx=(12, 0), sticky="w")
        self.by = ctk.CTkSegmentedButton(f, values=["Installment Amount", "Number of Installments"],
                                         command=lambda _: self._calc(), selected_color=INDIGO,
                                         selected_hover_color=INDIGO_HOVER)
        self.by.set("Installment Amount")
        self.by.grid(row=2, column=5, padx=(12, 0), sticky="w")
        self.by_val = ctk.CTkEntry(f, width=100, justify="right", placeholder_text="Rs. / month")
        self.by_val.grid(row=2, column=6, padx=(8, 12), sticky="w")
        self.by_val.bind("<KeyRelease>", lambda e: self._calc())
        self.calc_lbl = ctk.CTkLabel(f, text="", text_color="gray", anchor="w")
        self.calc_lbl.grid(row=3, column=3, columnspan=5, padx=(12, 12), sticky="w")
        ctk.CTkLabel(f, text="Disbursement Payment Method").grid(row=3, column=0, sticky="w", padx=(12, 0),
                                                                 pady=(8, 0))
        self.method = ctk.CTkSegmentedButton(f, values=list(LOAN_METHOD_LABELS), command=lambda _: self._method(),
                                             selected_color=INDIGO, selected_hover_color=INDIGO_HOVER)
        self.method.set("Cash")
        self.method.grid(row=4, column=0, padx=(12, 0), sticky="w", pady=(0, 10))
        self.chq = ctk.CTkFrame(f, fg_color="transparent")
        self.chq.grid(row=3, column=1, rowspan=2, columnspan=4, sticky="w", padx=(12, 0))
        from ui_common import BankSelect
        ctk.CTkLabel(self.chq, text="Bank *").grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(self.chq, text="Cheque No. *").grid(row=0, column=1, sticky="w", padx=(8, 0))
        ctk.CTkLabel(self.chq, text="Cheque Date *").grid(row=0, column=2, sticky="w", padx=(8, 0))
        self.bank = BankSelect(self.chq, width=220)
        self.bank.grid(row=1, column=0, pady=(0, 10))
        self.chq_no = add_input_rule(ctk.CTkEntry(self.chq, width=110), "cheque")
        self.chq_no.grid(row=1, column=1, padx=(8, 0), pady=(0, 10))
        self.chq_date = DateEntry(self.chq)
        self.chq_date.set(date.today().isoformat())
        self.chq_date.grid(row=1, column=2, padx=(8, 0), pady=(0, 10))
        self.notes = ctk.CTkEntry(f, width=300, placeholder_text="Notes / Reason (optional)")
        self.notes.grid(row=4, column=4, columnspan=2, padx=(12, 0), pady=(0, 10), sticky="w")
        _btn(f, "Issue Loan", self._issue, 130, height=34).grid(row=4, column=6, padx=12, pady=(0, 10), sticky="w")
        self.info = ctk.CTkLabel(self, text="", text_color="gray", anchor="w", justify="left")
        self.info.grid(row=1, column=0, sticky="ew", pady=(6, 4))

        lt = ctk.CTkFrame(self, fg_color="transparent")
        lt.grid(row=2, column=0, sticky="nsew")
        lt.grid_columnconfigure(0, weight=1)
        lt.grid_rowconfigure(1, weight=1)
        bar = ctk.CTkFrame(lt, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        self.scope = ctk.CTkSegmentedButton(bar, values=["Active loans", "All loans"], command=lambda _: self.refresh(),
                                            selected_color=INDIGO, selected_hover_color=INDIGO_HOVER)
        self.scope.set("Active loans")
        self.scope.pack(side="left")
        self.totals = ctk.CTkLabel(bar, text="", font=ctk.CTkFont(weight="bold"))
        self.totals.pack(side="left", padx=14)
        _btn(bar, "Delete Loan", self._delete, 110, danger=True).pack(side="right")
        self.table = Table(lt, [("no", "Loan ID", 90, "center"), ("emp", "Emp ID", 70, "center"),
                                ("name", "Employee Name", 160, "w"), ("date", "Loan Date", 90, "center"),
                                ("freq", "Repayment", 80, "center"), ("amt", "Total Loan (Rs.)", 110, "e"),
                                ("inst", "Installment (Rs.)", 110, "e"),
                                ("paid", "Total Paid (Rs.)", 110, "e"),
                                ("bal", "Remaining Balance (Rs.)", 140, "e"), ("next", "Next Due", 90, "center"),
                                ("final", "Final Payoff", 90, "center"), ("how", "Paid Out By", 95, "center"),
                                ("st", "Status", 130, "w")])
        self.table.grid(row=1, column=0, sticky="nsew")
        self.table.tree.configure(height=4)
        self.table.tree.tag_configure("done", foreground="gray")
        self.table.tree.bind("<<TreeviewSelect>>", lambda e: self._selected())

        low = ctk.CTkFrame(self, fg_color="transparent")
        low.grid(row=3, column=0, sticky="nsew", pady=(8, 0))
        low.grid_columnconfigure(0, weight=3)
        low.grid_columnconfigure(1, weight=2)
        low.grid_rowconfigure(1, weight=1)
        hb = ctk.CTkFrame(low, fg_color="transparent")
        hb.grid(row=0, column=0, sticky="ew")
        self.hist_title = ctk.CTkLabel(hb, text="Selected loan", font=section_font(), anchor="w")
        self.hist_title.pack(side="left")
        self.view = ctk.CTkSegmentedButton(hb, values=["Installment Schedule", "Repayments", "Loan History"],
                                           command=lambda _: self._selected(), selected_color=INDIGO,
                                           selected_hover_color=INDIGO_HOVER)
        self.view.set("Installment Schedule")
        self.view.pack(side="left", padx=12)
        self.skip_btn = _btn(hb, "⏭ Skip / Defer Next Installment", self._skip, 230, height=28)
        self.skip_btn.pack(side="right")
        self.sched_info = ctk.CTkLabel(low, text="", anchor="w", justify="left", text_color="gray")
        self.sched_info.grid(row=2, column=0, sticky="ew", pady=(4, 0))
        self.hist = Table(low, [("no", "Repayment", 90, "center"), ("date", "Date", 90, "center"),
                                ("src", "Source", 170, "w"), ("amt", "Amount", 100, "e"),
                                ("bal", "Balance After", 110, "e"), ("fin", "Finance", 85, "center"),
                                ("notes", "Notes", 160, "w")])
        self.hist.grid(row=1, column=0, sticky="nsew")
        self.sched = Table(low, [("n", "Installment #", 95, "center"), ("due", "Due Date", 95, "center"),
                                 ("amt", "Amount (Rs.)", 105, "e"), ("st", "Status", 160, "w"),
                                 ("paid", "Paid In", 120, "w"), ("notes", "Notes", 260, "w")])
        self.sched.grid(row=1, column=0, sticky="nsew")
        self.sched.tree.tag_configure("paid", foreground="gray")
        self.sched.tree.tag_configure("skip", foreground="#8A4B00", background="#FFF3E0")
        self.sched.tree.tag_configure("next", font=("TkDefaultFont", 10, "bold"))
        self.events = Table(low, [("when", "When", 140, "center"), ("ev", "Event", 90, "center"),
                                  ("det", "Details", 600, "w")])
        self.events.grid(row=1, column=0, sticky="nsew")
        rp = ctk.CTkFrame(low)
        rp.grid(row=0, column=1, rowspan=2, sticky="nsew", padx=(12, 0))
        ctk.CTkLabel(rp, text="Extra / Direct Repayment (outside payroll)", font=section_font()).grid(
            row=0, column=0, columnspan=2, sticky="w", padx=12, pady=(8, 4))
        self.rp_target = ctk.CTkLabel(rp, text="Select a loan above", text_color="gray", anchor="w", justify="left",
                                      wraplength=420)
        self.rp_target.grid(row=1, column=0, columnspan=2, sticky="w", padx=12)
        ctk.CTkLabel(rp, text="Date").grid(row=2, column=0, sticky="w", padx=12, pady=(6, 0))
        self.rp_day = DateEntry(rp)
        self.rp_day.set(date.today().isoformat())
        self.rp_day.grid(row=2, column=1, sticky="w", pady=(6, 0))
        ctk.CTkLabel(rp, text="Amount (Rs.) *").grid(row=3, column=0, sticky="w", padx=12, pady=(6, 0))
        self.rp_amt = add_input_rule(ctk.CTkEntry(rp, width=140, justify="right", placeholder_text="0.00"), "money")
        self.rp_amt.grid(row=3, column=1, sticky="w", pady=(6, 0))
        ctk.CTkLabel(rp, text="Received by").grid(row=4, column=0, sticky="w", padx=12, pady=(6, 0))
        self.rp_method = ctk.CTkSegmentedButton(rp, values=["Cash", "Bank Transfer"], selected_color=INDIGO,
                                                selected_hover_color=INDIGO_HOVER)
        self.rp_method.set("Cash")
        self.rp_method.grid(row=4, column=1, sticky="w", pady=(6, 0))
        self.rp_notes = ctk.CTkEntry(rp, width=260, placeholder_text="Notes (optional)")
        self.rp_notes.grid(row=5, column=0, columnspan=2, sticky="w", padx=12, pady=(8, 0))
        self.rp_btn = _btn(rp, "Record Repayment", self._repay, 180, height=34)
        self.rp_btn.grid(row=6, column=0, columnspan=2, sticky="w", padx=12, pady=(10, 10))
        self._method()

    # ---------------- helpers ----------------
    def _method(self):
        if self.method.get() == "Cheque":
            self.chq.grid()
        else:
            self.chq.grid_remove()

    def _num(self, e):
        try:
            return float(e.get().replace(",", "").strip())
        except ValueError:
            return None

    def _freq(self):
        return "WEEKLY" if self.freq.get() == "Weekly" else "MONTHLY"

    def _calc(self, *_):
        amt, v = self._num(self.amount), self._num(self.by_val)
        by_count = self.by.get() == "Number of Installments"
        weekly = self._freq() == "WEEKLY"
        unit, per = ("weeks", "week") if weekly else ("months", "month")
        self.by_val.configure(placeholder_text=unit if by_count else f"Rs. / {per}")
        if not amt or not v or v <= 0 or (by_count and int(v) < 1) or (not by_count and v > amt):
            self.calc_lbl.configure(text="")
            return
        plan = pdb.plan_installments(amt, count=int(v)) if by_count else pdb.plan_installments(amt, installment=v)
        txt = f"Schedule: {len(plan)} {LOAN_FREQ_WORD[weekly]} installment(s) of Rs. {money(plan[0])}"
        if len(plan) > 1 and abs(plan[-1] - plan[0]) > 0.004:
            txt += f" (last one Rs. {money(plan[-1])})"
        try:
            first = self.first_due.get()
            txt += f" · {first} → {pdb.loan_due_date(first, self._freq(), len(plan) - 1)}"
        except ValueError:
            pass
        self.calc_lbl.configure(text=txt)

    def refresh(self):
        self._emps = self.win.employee_choices(active_only=True)
        cur = self.emp.get()
        vals = list(self._emps) or ["— no active employees —"]
        self.emp.configure(values=vals)
        self.emp.set(cur if cur in self._emps else vals[0])
        if not self.first_due.get():
            self.first_due.set(date.today().isoformat())
        rows = pdb.get_loans(status="ACTIVE" if self.scope.get() == "Active loans" else None)
        self._rows = {str(r["id"]): r for r in rows}
        sel = self.table.selected()
        self.table.load([(r["loan_no"], r["emp_code"], r["full_name"], r["loan_date"],
                          r["freq_label"] if r.get("scheduled") else f"Monthly (from {r['start_month']})",
                          money(r["amount"]), money(r["installment"]), money(r["paid"]), money(r["balance"]),
                          r["next_due"] or "—", r["final_due"] or "—", r["method_label"],
                          r["status_label"] + (f" · {r['n_skipped']} skipped" if r.get("n_skipped") else ""))
                         for r in rows],
                        iid_key=lambda n: str(rows[n]["id"]),
                        tag_fn=lambda n: "done" if rows[n]["status"] != "ACTIVE" else None)
        act = [r for r in rows if r["status"] == "ACTIVE"]
        self.totals.configure(text=f"{len(act)} active loan(s) · outstanding Rs. "
                                   f"{money(sum(r['balance'] for r in act))}")
        if sel and self.table.tree.exists(sel):
            self.table.tree.selection_set(sel)
        self._selected()

    def _loan(self):
        sid = self.table.selected()
        return self._rows.get(sid) if sid else None

    def _selected(self):
        l = self._loan()
        v = self.view.get()
        {"Installment Schedule": self.sched, "Repayments": self.hist, "Loan History": self.events}[v].tkraise()
        if not l:
            self.hist.load([])
            self.sched.load([])
            self.events.load([])
            self.sched_info.configure(text="")
            self.hist_title.configure(text="Selected loan")
            self.rp_target.configure(text="Select a loan above", text_color="gray")
            self.rp_btn.configure(state="disabled")
            self.skip_btn.configure(state="disabled")
            return
        self.skip_btn.configure(state="normal" if l["status"] == "ACTIVE" and l.get("scheduled") and l["n_pending"]
                                else "disabled")
        self._load_schedule(l)
        ev = pdb.get_loan_events(l["id"])
        self.events.load([(x["created_at"][:16], x["event"].title(), x["details"]) for x in ev],
                         iid_key=lambda n: str(ev[n]["id"]))
        reps = pdb.get_loan_repayments(l["id"])
        self.hist_title.configure(text=f'{l["loan_no"]} · {l["full_name"]}')
        self.hist.load([(p["repay_no"], p["repay_date"],
                         f'Payroll {p["payroll_month"]} installment' if p["source"] == "PAYROLL" else
                         f'Direct repayment ({pdb.LOAN_METHODS.get(p["method"], p["method"])})',
                         money(p["amount"]), money(p["balance_after"]), p["flow_no"] or "—", p["notes"])
                        for p in reps], iid_key=lambda n: str(reps[n]["id"]))
        active = l["status"] == "ACTIVE"
        self.rp_target.configure(text=(f'{l["loan_no"]} · {l["full_name"]} — remaining balance '
                                       f'Rs. {money(l["balance"])}') if active else
                                 f'{l["loan_no"]} is completed ✓', text_color=("gray10", "gray90"))
        self.rp_btn.configure(state="normal" if active else "disabled")

    def _load_schedule(self, l):
        if not l.get("scheduled"):
            self.sched.load([])
            self.sched_info.configure(text=f'{l["loan_no"]} is an older month-based loan: Rs. {money(l["installment"])} '
                                           f'per payroll month from {l["start_month"]} (pause a month on the Payroll '
                                           "Sheet). It has no installment schedule.")
            return
        rows = pdb.get_loan_schedule(l["id"])
        nxt = next((r["id"] for r in sorted(rows, key=lambda r: r["period_no"]) if r["status"] == "PENDING"), None)
        self.sched.load([(f'{r["installment_no"]}' + (" (skipped)" if r["status"] == "SKIPPED" else ""),
                          r["due_date"], money(r["amount"]), r["status_label"] + (" ← next" if r["id"] == nxt else ""),
                          f'payroll {r["paid_month"]}' if r["paid_month"] else (r["repay_no"] or ""),
                          (r["skip_note"] + (f' (was due {r["orig_due_date"]})' if r["status"] == "PENDING" and
                                             r["orig_due_date"] and r["orig_due_date"] != r["due_date"] else ""))
                          .strip())
                         for r in rows], iid_key=lambda n: str(rows[n]["id"]),
                        tag_fn=lambda n: "skip" if rows[n]["status"] == "SKIPPED" else
                        ("paid" if rows[n]["status"] == "PAID" else ("next" if rows[n]["id"] == nxt else None)))
        self.sched_info.configure(
            text=f'{l["freq_label"]} · Total Paid Rs. {money(l["paid"])} · Remaining Balance Rs. {money(l["balance"])} · '
                 f'{l["n_paid"]} paid, {l["n_pending"]} pending, {l["n_skipped"]} skipped · '
                 f'Next due {l["next_due"] or "—"} · Final payoff {l["final_due"] or "—"}',
            text_color=("gray10", "gray90"))

    def _skip(self):
        l = self._loan()
        if not l or not l.get("scheduled"):
            return
        nxt = next((r for r in sorted(pdb.get_loan_schedule(l["id"]), key=lambda r: r["period_no"])
                    if r["status"] == "PENDING"), None)
        if nxt:
            SkipInstallmentDialog(self, l, nxt, on_done=lambda: (self.refresh(), self.win.changed()))

    # ---------------- actions ----------------
    def _issue(self):
        e = self._emps.get(self.emp.get())
        if not e:
            _warn(self, "Employee Loan", "Choose the employee from the list.")
            return
        method = LOAN_METHOD_LABELS[self.method.get()]
        cheque = None
        if method == "CHEQUE":
            cheque = {"bank": self.bank.get_bank(), "cheque_no": self.chq_no.get().strip(),
                      "cheque_date": self.chq_date.get()}
        by_count = self.by.get() == "Number of Installments"
        amt = self._num(self.amount) or 0
        if not messagebox.askyesno("Employee Loan",
                                   f"Issue a loan of Rs. {money(amt)} to {e['full_name']} ({self.method.get()})?\n\n"
                                   f"{self.calc_lbl.cget('text')}\n\n"
                                   "It is recorded in Finance as a Staff Loan Disbursement (cash / bank outflow — "
                                   "not an expense). Each payroll month deducts the installments due in that month.",
                                   parent=self):
            return
        try:
            res = pdb.issue_loan(e["id"], self.day.get(), None, self.amount.get(),
                                 None if by_count else self.by_val.get(),
                                 self.by_val.get() if by_count else None, method, cheque, self.notes.get(),
                                 frequency=self._freq(), first_due=self.first_due.get())
        except db.ValidationError as err:
            show_invalid(self, "Employee Loan", err, {"date": self.day, "amount": self.amount,
                                                      "first_due": self.first_due, "installment": self.by_val,
                                                      "months": self.by_val, "cheque": self.chq_no})
            return
        for w in (self.amount, self.by_val, self.notes, self.chq_no):
            if w.get():
                w.delete(0, "end")
        self.calc_lbl.configure(text="")
        self.refresh()
        self.win.changed()
        self.info.configure(text=f'{res["loan_no"]} issued to {e["full_name"]} ✓ · {res["count"]} '
                                 f'{LOAN_FREQ_WORD[res["frequency"] == "WEEKLY"]} installment(s) of Rs. '
                                 f'{money(res["installment"])} · {res["first_due"]} → {res["final_due"]} · '
                                 f'Finance {res["flow_no"]} (Staff Loan Disbursement)', text_color="#2E7D32")

    def _repay(self):
        l = self._loan()
        if not l:
            return
        method = "CASH" if self.rp_method.get() == "Cash" else "BANK"
        amt = self._num(self.rp_amt) or 0
        if not messagebox.askyesno("Loan Repayment", f'Record a direct repayment of Rs. {money(amt)} on '
                                                     f'{l["loan_no"]} ({l["full_name"]}, {self.rp_method.get()})?\n\n'
                                                     "It is logged in Finance as a Staff Loan Cash/Bank Inflow.",
                                   parent=self):
            return
        try:
            res = pdb.add_loan_repayment(l["id"], self.rp_day.get(), self.rp_amt.get(), method, self.rp_notes.get())
        except db.ValidationError as err:
            show_invalid(self, "Loan Repayment", err, {"date": self.rp_day, "amount": self.rp_amt})
            return
        for w in (self.rp_amt, self.rp_notes):
            if w.get():
                w.delete(0, "end")
        self.refresh()
        self.win.changed()
        self.info.configure(text=f'{res["repay_no"]} recorded ✓ · Finance {res["flow_no"]} · remaining balance '
                                 f'Rs. {money(res["balance"])}' + ("  — loan COMPLETED" if res["completed"] else ""),
                            text_color="#2E7D32")

    def _delete(self):
        l = self._loan()
        if not l:
            messagebox.showinfo("Delete Loan", "Select a loan first.", parent=self)
            return
        if not messagebox.askyesno("Delete Loan", f'Delete {l["loan_no"]} ({l["full_name"]}, Rs. {money(l["amount"])})?'
                                                  "\nIts Finance disbursement entry is removed too.", parent=self):
            return
        try:
            pdb.delete_loan(l["id"])
        except db.ValidationError as e:
            _warn(self, "Delete Loan", str(e))
            return
        self.refresh()
        self.win.changed()


class SkipInstallmentDialog(ctk.CTkToplevel):
    """Skip / Defer the next installment: that date is skipped (Rs. 0) and the schedule moves forward one period."""

    def __init__(self, master, loan, nxt, on_done):
        super().__init__(master)
        self.loan, self.nxt, self.on_done = loan, nxt, on_done
        weekly = loan["frequency"] == "WEEKLY"
        self.title(f"Skip / Defer — {loan['loan_no']}")
        self.geometry("560x380")
        self.resizable(False, False)
        self.transient(master.winfo_toplevel())
        new_due = pdb.loan_due_date(loan["first_due"], loan["frequency"], nxt["period_no"] + 1)
        last = loan["final_due"]
        new_last = pdb.loan_due_date(loan["first_due"], loan["frequency"],
                                     max(r["period_no"] for r in pdb.get_loan_schedule(loan["id"])
                                         if r["status"] == "PENDING") + 1)
        ctk.CTkLabel(self, text=f"⏭ Skip / Defer Next Installment — {loan['loan_no']} · {loan['full_name']}",
                     font=section_font()).pack(anchor="w", padx=16, pady=(14, 6))
        ctk.CTkLabel(self, justify="left", anchor="w", wraplength=520, text=(
            f"Installment #{nxt['installment_no']} · Rs. {money(nxt['amount'])} due {nxt['due_date']}\n\n"
            f"• {nxt['due_date']} becomes 'Skipped (Deferred)' — Rs. 0.00 is deducted for it.\n"
            f"• Installment #{nxt['installment_no']} moves to {new_due}, and every later pending installment moves "
            f"forward one {'week (+7 days)' if weekly else 'month'}.\n"
            f"• Nothing is doubled: each installment stays Rs. {money(nxt['amount'])}.\n"
            f"• Remaining balance stays Rs. {money(loan['balance'])}. Final payoff {last} → {new_last}.")).pack(
            anchor="w", padx=16)
        ctk.CTkLabel(self, text="Reason / Note * (kept in the loan history)").pack(anchor="w", padx=16, pady=(12, 0))
        self.note = ctk.CTkEntry(self, width=520, placeholder_text="e.g. Employee requested — family emergency")
        self.note.pack(anchor="w", padx=16)
        bb = ctk.CTkFrame(self, fg_color="transparent")
        bb.pack(anchor="w", padx=16, pady=14)
        _btn(bb, "Skip & Move Schedule Forward", self._save, 240, height=36).pack(side="left")
        _btn(bb, "Cancel", self.destroy, 90, ghost=True).pack(side="left", padx=8)
        self.after(150, self.grab_set)

    def _save(self):
        try:
            r = pdb.skip_next_installment(self.loan["id"], self.note.get())
        except db.ValidationError as e:
            _warn(self, "Skip / Defer", str(e))
            return
        self.destroy()
        messagebox.showinfo("Skip / Defer", f"Installment #{r['installment_no']} ({r['skipped_date']}) skipped ✓\n"
                                            f"Now due {r['new_due']} · final payoff {r['new_final']}.",
                            parent=self.master)
        self.on_done()


class LoanMonthDialog(ctk.CTkToplevel):
    """Pause / change one loan's installment for the open payroll month (the balance simply carries on)."""

    def __init__(self, master, month, item, on_done):
        super().__init__(master)
        self.month, self.item, self.on_done = month, item, on_done
        self.title(f"Loan installment — {item['loan_no']} · {month}")
        self.geometry("480x300")
        self.resizable(False, False)
        self.transient(master.winfo_toplevel())
        ctk.CTkLabel(self, text=f"{item['loan_no']} · payroll {month}", font=section_font()).pack(anchor="w", padx=16,
                                                                                                pady=(14, 2))
        ctk.CTkLabel(self, text=f"Normal installment Rs. {money(item['normal'])} · balance before this month "
                                f"Rs. {money(item['balance_before'])}", text_color="gray").pack(anchor="w", padx=16)
        ctk.CTkLabel(self, text="Deduct this month (Rs.) — 0 pauses / skips this month").pack(anchor="w", padx=16,
                                                                                             pady=(10, 0))
        self.amt = add_input_rule(ctk.CTkEntry(self, width=160, justify="right"), "money")
        self.amt.insert(0, f"{item['deduct']:.2f}")
        self.amt.pack(anchor="w", padx=16)
        bb = ctk.CTkFrame(self, fg_color="transparent")
        bb.pack(anchor="w", padx=16, pady=4)
        _btn(bb, "Skip this month", lambda: self._set(0), 120, ghost=True).pack(side="left")
        _btn(bb, "Back to normal", self._reset, 120, ghost=True).pack(side="left", padx=6)
        ctk.CTkLabel(self, text="Reason * (kept in the audit log)").pack(anchor="w", padx=16, pady=(6, 0))
        self.reason = ctk.CTkEntry(self, width=440)
        if item.get("reason"):
            self.reason.insert(0, item["reason"])
        self.reason.pack(anchor="w", padx=16)
        _btn(self, "Save for this month", self._save, 200, height=36).pack(pady=12)
        self.after(150, self.grab_set)

    def _set(self, v):
        self.amt.delete(0, "end")
        self.amt.insert(0, f"{v:.2f}")

    def _reset(self):
        try:
            pdb.set_loan_month_amount(self.item["id"], self.month, None)
        except db.ValidationError as e:
            _warn(self, "Loan installment", str(e))
            return
        self.destroy()
        self.on_done()

    def _save(self):
        try:
            pdb.set_loan_month_amount(self.item["id"], self.month, self.amt.get(), self.reason.get())
        except db.ValidationError as e:
            _warn(self, "Loan installment", str(e))
            return
        self.destroy()
        self.on_done()


# =========================================================================== #
# Bonuses & Allowances
# =========================================================================== #
class BonusesPanel(ctk.CTkFrame):
    def __init__(self, master, win):
        super().__init__(master, fg_color="transparent")
        self.win = win
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        f = ctk.CTkFrame(self)
        f.grid(row=0, column=0, sticky="ew")
        for c, h in enumerate(("Employee *", "Bonus / Allowance (pick or type your own) *", "Amount (Rs.) *")):
            ctk.CTkLabel(f, text=h).grid(row=0, column=c, sticky="w", padx=(12, 0), pady=(8, 0))
        self.emp = SearchSelect(f, values=["—"], width=330)
        self.emp.grid(row=1, column=0, padx=(12, 0), pady=(0, 10))
        self.label = ctk.CTkComboBox(f, values=pdb.BONUS_PRESETS, width=280, button_color=INDIGO,
                                     button_hover_color=INDIGO_HOVER)
        self.label.set("")
        self.label.grid(row=1, column=1, padx=(12, 0), pady=(0, 10))
        self.amt = add_input_rule(ctk.CTkEntry(f, width=120, placeholder_text="0.00"), "money")
        self.amt.grid(row=1, column=2, padx=(12, 0), pady=(0, 10))
        self.amt.bind("<Return>", lambda e: self._add())
        self.add_btn = _btn(f, "Add to Payroll", self._add, 130)
        self.add_btn.grid(row=1, column=3, padx=12, pady=(0, 10))
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=1, column=0, sticky="ew", pady=(8, 4))
        self.title_lbl = ctk.CTkLabel(bar, text="", font=section_font())
        self.title_lbl.pack(side="left")
        _btn(bar, "Delete Selected", self._delete, 120, danger=True).pack(side="right")
        self.table = Table(self, [("emp", "Emp ID", 80, "center"), ("name", "Employee", 200, "w"),
                                  ("label", "Bonus / Allowance", 240, "w"), ("amt", "Amount (Rs.)", 120, "e"),
                                  ("at", "Added", 140, "center")])
        self.table.grid(row=2, column=0, sticky="nsew")

    def refresh(self):
        self._emps = self.win.employee_choices(active_only=True)
        cur = self.emp.get()
        vals = list(self._emps) or ["— no active employees —"]
        self.emp.configure(values=vals)
        self.emp.set(cur if cur in self._emps else vals[0])
        self.month = pdb.get_open_month()
        rows = pdb.get_bonuses(self.month)
        self._rows = {str(b["id"]): b for b in rows}
        self.title_lbl.configure(text=f"Bonuses & allowances for payroll {self.month} · Rs. "
                                      f"{money(sum(b['amount'] for b in rows))} (base salaries are not changed)")
        self.table.load([(b["emp_code"], b["full_name"], b["label"], money(b["amount"]), b["created_at"][:16])
                         for b in rows], iid_key=lambda n: str(rows[n]["id"]))

    def _add(self):
        e = self._emps.get(self.emp.get())
        if not e:
            _warn(self, "Bonus", "Choose the employee from the list.")
            return
        try:
            pdb.add_bonus(e["id"], self.month, self.label.get(), self.amt.get())
        except db.ValidationError as err:
            _warn(self, "Bonus", str(err))
            return
        self.amt.delete(0, "end")
        self.refresh()

    def _delete(self):
        sid = self.table.selected()
        b = self._rows.get(sid) if sid else None
        if not b:
            messagebox.showinfo("Delete", "Select a bonus first.", parent=self)
            return
        try:
            pdb.delete_bonus(b["id"])
        except db.ValidationError as e:
            _warn(self, "Delete", str(e))
            return
        self.refresh()


# =========================================================================== #
# History & audit
# =========================================================================== #
class HistoryPanel(ctk.CTkFrame):
    def __init__(self, master, win):
        super().__init__(master, fg_color="transparent")
        self.win = win
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=2)
        self.grid_rowconfigure(3, weight=3)
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        ctk.CTkLabel(bar, text="Payroll months", font=section_font()).pack(side="left")
        _btn(bar, "Open Summary Report", self._open_report, 170).pack(side="right")
        _btn(bar, "Re-export to Excel", self._reexport, 150, ghost=True).pack(side="right", padx=6)
        self.months = Table(self, [("m", "Month", 80, "center"), ("st", "Status", 75, "center"),
                                   ("n", "Employees", 80, "center"), ("base", "Base", 105, "e"),
                                   ("bon", "Bonuses", 95, "e"), ("adv", "Advances", 95, "e"),
                                   ("sho", "Shortages", 100, "e"), ("net", "Net Paid", 110, "e"),
                                   ("pay", "Pay Date", 90, "center"), ("exp", "Finance Exp.", 95, "center"),
                                   ("closed", "Closed At", 130, "center")])
        self.months.grid(row=1, column=0, sticky="nsew")
        ctk.CTkLabel(self, text="Audit log (salary changes, advances, bonuses, shortage waivers, month-ends)",
                     font=section_font(), anchor="w").grid(row=2, column=0, sticky="ew", pady=(10, 4))
        self.audit = Table(self, [("at", "When", 135, "center"), ("m", "Month", 75, "center"),
                                  ("a", "Action", 190, "w"), ("d", "Details", 650, "w")])
        self.audit.grid(row=3, column=0, sticky="nsew")

    def refresh(self):
        ms = pdb.get_months()
        self._ms = {m["month"]: m for m in ms}
        self.months.load([(m["month"], m["status"].title(), m["employees"] or "", money(m["total_base"]),
                           money(m["total_bonus"]), money(m["total_adv"]), money(m["total_short"]),
                           money(m["total_net"]), m["pay_date"] or "", m["expense_no"] or "",
                           (m["closed_at"] or "")[:16]) for m in ms], iid_key=lambda n: ms[n]["month"])
        log = pdb.get_audit_log()
        self.audit.load([(l["at"][:16], l["month"], l["action"], l["details"]) for l in log],
                        iid_key=lambda n: str(log[n]["id"]))

    def _sel(self):
        sid = self.months.selected()
        return self._ms.get(sid) if sid else None

    def _open_report(self):
        import printing as pr
        m = self._sel()
        if not m:
            messagebox.showinfo("Payroll", "Select a month first.", parent=self)
            return
        if not m["report_path"] or not os.path.exists(m["report_path"]):
            messagebox.showinfo("Payroll", "No saved summary for this month — use Re-export to Excel.", parent=self)
            return
        pr.open_file(m["report_path"])

    def _reexport(self):
        m = self._sel()
        if not m:
            messagebox.showinfo("Payroll", "Select a month first.", parent=self)
            return
        export_payroll(self, m["month"])


# =========================================================================== #
# Daily Attendance (Present / Absent / Not Yet Recorded → daily salary)
# =========================================================================== #
GREEN, RED = "#2E7D32", "#C62828"
AMBER = "#EF6C00"           # Half Day


class ReasonDialog(ctk.CTkToplevel):
    """Mandatory reason note for editing a saved past attendance (blank is not accepted)."""

    def __init__(self, master, text):
        super().__init__(master)
        self.result = None
        self.title("Reason for editing attendance")
        self.resizable(False, False)
        self.transient(master)
        ctk.CTkLabel(self, text=text, wraplength=460, justify="left", font=ctk.CTkFont(weight="bold")).pack(
            anchor="w", padx=18, pady=(16, 6))
        ctk.CTkLabel(self, text="Reason Note (required)").pack(anchor="w", padx=18)
        self.e = ctk.CTkEntry(self, width=460, placeholder_text="e.g. was on leave — marked by mistake")
        self.e.pack(padx=18, pady=(2, 4))
        self.err = ctk.CTkLabel(self, text="", text_color=RED)
        self.err.pack(anchor="w", padx=18)
        b = ctk.CTkFrame(self, fg_color="transparent")
        b.pack(anchor="e", padx=18, pady=(4, 14))
        _btn(b, "Cancel", self.destroy, 90, ghost=True).pack(side="right")
        _btn(b, "Save Reason", self._ok, 120).pack(side="right", padx=(0, 8))
        self.e.bind("<Return>", lambda ev: self._ok())
        self.bind("<Escape>", lambda ev: self.destroy())
        self.after(60, self._grab)

    def _grab(self):
        try:
            self.lift()
            self.grab_set()
            self.e.focus_force()
        except Exception:
            pass

    def _ok(self):
        t = self.e.get().strip()
        if not t:
            self.err.configure(text="Please type the reason — it is saved in the audit log.")
            return
        self.result = t
        self.destroy()

    @classmethod
    def ask(cls, master, text):
        d = cls(master, text)
        master.wait_window(d)
        return d.result


class AttendancePanel(ctk.CTkFrame):
    def __init__(self, master, win):
        super().__init__(master, fg_color="transparent")
        self.win = win
        self.rows = {}
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew")
        ctk.CTkLabel(bar, text="Attendance date").pack(side="left")
        _btn(bar, "◀", lambda: self._step(-1), 34, ghost=True).pack(side="left", padx=(8, 2))
        self.date = DateEntry(bar, width=120, command=self.refresh)
        self.date.pack(side="left")
        _btn(bar, "▶", lambda: self._step(1), 34, ghost=True).pack(side="left", padx=(2, 4))
        _btn(bar, "Today", self._today, 70, ghost=True).pack(side="left", padx=4)
        self.state = ctk.CTkLabel(bar, text="", font=ctk.CTkFont(weight="bold"))
        self.state.pack(side="left", padx=12)
        self.save_btn = _btn(bar, "💾 Save Attendance", self.save, 170, height=36,
                             font=ctk.CTkFont(size=14, weight="bold"))
        self.save_btn.pack(side="right")
        _btn(bar, "Generate missing daily salary (this month)", self.generate, 280, ghost=True).pack(side="right",
                                                                                                   padx=8)
        tools = ctk.CTkFrame(self, fg_color="transparent")
        tools.grid(row=1, column=0, sticky="ew", pady=(8, 4))
        _btn(tools, "✔ Mark all Present", lambda: self._mark_all("PRESENT"), 150).pack(side="left")
        _btn(tools, "Mark unmarked as Absent", self._rest_absent, 180, ghost=True).pack(side="left", padx=8)
        _btn(tools, "Undo unsaved changes", self.refresh, 160, ghost=True).pack(side="left")
        self.counts = ctk.CTkLabel(tools, text="", font=ctk.CTkFont(size=13, weight="bold"))
        self.counts.pack(side="right")
        head = ctk.CTkFrame(self, fg_color=("#E8EAF6", "#2B2F4A"), corner_radius=6)
        head.grid(row=2, column=0, sticky="ew")
        self.cols = (("Emp ID", 80), ("Employee Name", 220), ("Job Position", 160), ("Daily Rate (Rs.)", 115),
                     ("Present", 72), ("Half Day", 72), ("Absent", 72), ("Status", 230), ("Day's Salary (Rs.)", 140))
        for i, (t, w) in enumerate(self.cols):
            ctk.CTkLabel(head, text=t, width=w, anchor="w", font=ctk.CTkFont(weight="bold")).grid(
                row=0, column=i, padx=4, pady=6)
        self.body = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.body.grid(row=3, column=0, sticky="nsew")
        ctk.CTkLabel(self, text="Tick Present, Half Day or Absent for each employee, then Save (one box per row). "
                                "Present = 1.0 × the daily rate, Half Day = 0.5 × the daily rate, Absent = Rs. 0.00. "
                                "Employees left unticked stay 'Not Yet Recorded' and earn Rs. 0.00. Each day's salary is "
                                "saved once, at that day's rate. Changing a saved past day asks for confirmation and a "
                                "reason note; → Absent voids that day's unpaid salary, Present ↔ Half Day re-prices it.",
                     text_color="gray", wraplength=1150, justify="left").grid(row=4, column=0, sticky="w", pady=(6, 0))
        self.date.set(date.today().isoformat())

    def _today(self):
        self.date.set(date.today().isoformat())
        self.refresh()

    def _step(self, n):
        from datetime import timedelta
        try:
            d = date.fromisoformat(self.date.get()) + timedelta(days=n)
        except ValueError:
            d = date.today()
        if d > date.today():
            return
        self.date.set(d.isoformat())
        self.refresh()

    def refresh(self):
        try:
            sh = pdd.attendance_sheet(self.date.get())
        except db.ValidationError as e:
            _warn(self, "Attendance", str(e))
            return
        self.sheet = sh
        for w in self.body.winfo_children():
            w.destroy()
        self.rows = {}
        for n, r in enumerate(sh["rows"]):
            fr = ctk.CTkFrame(self.body, fg_color=("gray95", "gray17") if n % 2 else "transparent", corner_radius=4)
            fr.pack(fill="x", pady=1)
            vals = (r["emp_code"], r["full_name"] + ("" if r["is_active"] else " (inactive)"), r["position"],
                    money(r["rate_today"]) if r["rate_today"] else "⚠ not set")
            for i, v in enumerate(vals):
                ctk.CTkLabel(fr, text=v, width=self.cols[i][1], anchor="w",
                             text_color=RED if (i == 3 and not r["rate_today"]) else None).grid(row=0, column=i,
                                                                                            padx=4, pady=3)
            pv, hv, av = (ctk.IntVar(value=r["status"] == "PRESENT"), ctk.IntVar(value=r["status"] == "HALF"),
                          ctk.IntVar(value=r["status"] == "ABSENT"))
            pc = ctk.CTkCheckBox(fr, text="", width=self.cols[4][1], variable=pv, fg_color=GREEN, hover_color=GREEN,
                                 command=lambda e=r["id"]: self._tick(e, "PRESENT"))
            hc = ctk.CTkCheckBox(fr, text="", width=self.cols[5][1], variable=hv, fg_color=AMBER, hover_color=AMBER,
                                 command=lambda e=r["id"]: self._tick(e, "HALF"))
            ac = ctk.CTkCheckBox(fr, text="", width=self.cols[6][1], variable=av, fg_color=RED, hover_color=RED,
                                 command=lambda e=r["id"]: self._tick(e, "ABSENT"))
            pc.grid(row=0, column=4, padx=4)
            hc.grid(row=0, column=5, padx=4)
            ac.grid(row=0, column=6, padx=4)
            st = ctk.CTkLabel(fr, text="", width=self.cols[7][1], anchor="w", font=ctk.CTkFont(weight="bold"))
            st.grid(row=0, column=7, padx=4)
            sal = ctk.CTkLabel(fr, text="", width=self.cols[8][1], anchor="e")
            sal.grid(row=0, column=8, padx=4)
            if sh["locked"]:
                for cb in (pc, hc, ac):
                    cb.configure(state="disabled")
            self.rows[r["id"]] = {"r": r, "pv": pv, "hv": hv, "av": av, "st": st, "sal": sal}
            self._paint(r["id"])
        locked = sh["locked"]
        self.save_btn.configure(state="disabled" if locked else "normal")
        self.state.configure(text=("🔒 Payroll month closed — attendance is locked" if locked else
                                   "Past date — editing saved attendance needs a reason" if sh["is_past"] else
                                   "Today"), text_color="gray" if locked else ("#E65100" if sh["is_past"] else GREEN))
        self._counts()

    _VAR = {"PRESENT": "pv", "HALF": "hv", "ABSENT": "av"}

    def _choice(self, eid):
        x = self.rows[eid]
        return "PRESENT" if x["pv"].get() else "HALF" if x["hv"].get() else "ABSENT" if x["av"].get() else None

    def _set_choice(self, eid, st):
        """Exactly one of Present / Half Day / Absent (or none) — the other two boxes are unticked."""
        x = self.rows[eid]
        for k, v in self._VAR.items():
            x[v].set(1 if k == st else 0)

    def _tick(self, eid, which):
        x = self.rows[eid]
        if x[self._VAR[which]].get():           # ticking one box unticks the other two
            self._set_choice(eid, which)
        self._paint(eid)
        self._counts()

    def _day_amount(self, r, ch):
        """Day's salary shown for choice ch: the saved amount when it is already saved that way, else
        fraction × (the saved rate of that day, or today's rate for a new day)."""
        frac = pdd.DAY_FRACTION.get(ch, 0.0)
        if not frac:
            return 0.0
        if r["sal_status"] in ("OPEN", "LOCKED"):
            if abs((r["sal_fraction"] if r["sal_fraction"] is not None else 1.0) - frac) < 1e-9:
                return r["salary"] or 0.0
            return round((r["sal_rate"] or 0) * frac, 2)
        return round((r["rate_today"] or 0) * frac, 2)

    def _paint(self, eid):
        x = self.rows[eid]
        r, ch = x["r"], self._choice(eid)
        saved = r["status"]
        text = pdd.STATUS_TEXT[ch]
        if ch != saved:
            text = (f"{pdd.STATUS_TEXT[saved]} → {pdd.STATUS_TEXT[ch]} (unsaved)" if saved else
                    f"{pdd.STATUS_TEXT[ch]} (unsaved)") if ch else f"{pdd.STATUS_TEXT[saved]} (saved)"
        x["st"].configure(text=("● " if ch else "○ ") + text,
                          text_color=GREEN if ch == "PRESENT" else AMBER if ch == "HALF" else
                          RED if ch == "ABSENT" else "gray")
        if ch in pdd.DAY_FRACTION:
            saved_same = r["sal_status"] in ("OPEN", "LOCKED") and ch == saved
            if not saved_same and r["sal_status"] not in ("OPEN", "LOCKED") and not r["rate_today"]:
                x["sal"].configure(text="no rate set")
                return
            amt = self._day_amount(r, ch)
            x["sal"].configure(text=money(amt) + (" 🔒" if r["sal_status"] == "LOCKED" else
                                                  "" if saved_same else " (on save)"))
        else:
            x["sal"].configure(text="0.00" + (" (voided)" if r["sal_status"] == "VOID" else ""))

    def _counts(self):
        ch = [self._choice(e) for e in self.rows]
        p, h, a = ch.count("PRESENT"), ch.count("HALF"), ch.count("ABSENT")
        pay = sum(self._day_amount(x["r"], self._choice(e)) for e, x in self.rows.items())
        self.counts.configure(text=f"Present {p}   ·   Half Day {h}   ·   Absent {a}   ·   Not Yet Recorded "
                                   f"{len(ch) - p - h - a}   ·   Day's salary Rs. {money(pay)}")

    def _mark_all(self, st):
        for eid, x in self.rows.items():
            self._set_choice(eid, st)
            self._paint(eid)
        self._counts()

    def _rest_absent(self):
        for eid, x in self.rows.items():
            if not self._choice(eid):
                self._set_choice(eid, "ABSENT")
                self._paint(eid)
        self._counts()

    def save(self):
        d = self.sheet["date"]
        marks, reasons = {}, {}
        for eid, x in self.rows.items():
            ch, saved = self._choice(eid), x["r"]["status"]
            if ch == saved:
                continue
            if not ch:            # a saved status can't be un-recorded — keep it
                continue
            if saved and pdd.needs_reason(d, eid, ch):
                name = x["r"]["full_name"]
                if not messagebox.askyesno("Edit recorded attendance",
                                           f"Are you sure you want to edit the recorded attendance for {name} on {d}?",
                                           parent=self):
                    continue
                r = x["r"]
                effect = ""
                if ch == "ABSENT" and r["sal_status"] == "OPEN":
                    effect = "\nThis day's unpaid daily salary will be voided."
                elif ch in pdd.DAY_FRACTION and r["sal_status"] == "OPEN":
                    effect = (f"\nDay's salary Rs. {money(r['salary'])} → Rs. {money(self._day_amount(r, ch))} "
                              f"({pdd.fmt_days(pdd.DAY_FRACTION[ch])} × Rs. {money(r['sal_rate'])}, the saved rate).")
                why = ReasonDialog.ask(self, f"{r['emp_code']} {name} · {d}: "
                                             f"{pdd.STATUS_TEXT[saved]} → {pdd.STATUS_TEXT[ch]}" + effect)
                if not why:
                    continue
                reasons[eid] = why
            marks[eid] = ch
        if not marks:
            messagebox.showinfo("Attendance", "Nothing to save — tick Present, Half Day or Absent first.",
                                parent=self)
            self.refresh()
            return
        try:
            res = pdd.save_attendance(d, marks, reasons)
        except db.ValidationError as e:
            show_invalid(self, "Attendance", e)
            return
        self.refresh()
        self.win.changed()
        msg = (f"Attendance for {d} saved ✓\n\n{res['saved']} record(s) · {res['generated']} daily salary generated"
               + (f" · {res['changed']} re-priced (Present ↔ Half Day)" if res.get("changed") else "")
               + (f" · {res['voided']} voided" if res["voided"] else "")
               + (f" · {res['edits']} past edit(s) logged" if res["edits"] else ""))
        if res["skipped"]:
            msg += ("\n\nNo daily rate set (no salary generated): " + ", ".join(res["skipped"])
                    + "\nSet the rate in Employees, then use 'Generate missing daily salary'.")
        messagebox.showinfo("Attendance", msg, parent=self)

    def generate(self):
        d = self.date.get() or date.today().isoformat()
        try:
            n = pdd.generate_missing(d[:7] + "-01", min(date.today().isoformat(), d[:7] + "-31"))
        except db.ValidationError as e:
            show_invalid(self, "Daily salary", e)
            return
        self.refresh()
        messagebox.showinfo("Daily salary", f"{n} missing Present / Half Day day(s) generated for {d[:7]}." if n else
                            "Nothing missing — every Present / Half Day already has its daily salary (no duplicates).",
                            parent=self)


# =========================================================================== #
# Commission & Salary Payments
# =========================================================================== #
class CommissionPanel(ctk.CTkFrame):
    KINDS = ("Employee Commission", "Salary Payment")

    def __init__(self, master, win):
        super().__init__(master, fg_color="transparent")
        self.win = win
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        f = ctk.CTkFrame(self, width=360)
        f.grid(row=0, column=0, sticky="nsw", padx=(0, 12))
        self.kind = ctk.CTkSegmentedButton(f, values=list(self.KINDS), selected_color=INDIGO,
                                           selected_hover_color=INDIGO_HOVER, command=lambda v: self._kind())
        self.kind.set(self.KINDS[0])
        self.kind.pack(fill="x", padx=12, pady=(12, 8))
        self.hint = ctk.CTkLabel(f, text="", text_color="gray", wraplength=320, justify="left")
        self.hint.pack(anchor="w", padx=12)
        ctk.CTkLabel(f, text="Employee *").pack(anchor="w", padx=12, pady=(10, 0))
        self.emp = SearchSelect(f, values=["—"], width=320)
        self.emp.pack(padx=12)
        ctk.CTkLabel(f, text="Date *").pack(anchor="w", padx=12, pady=(8, 0))
        self.date = DateEntry(f, width=130)
        self.date.pack(anchor="w", padx=12)
        self.amt_lbl = ctk.CTkLabel(f, text="Commission Amount (Rs.) *")
        self.amt_lbl.pack(anchor="w", padx=12, pady=(8, 0))
        self.amount = add_input_rule(ctk.CTkEntry(f, width=160, placeholder_text="0.00"), "money", required=True)
        self.amount.pack(anchor="w", padx=12)
        self.method_lbl = ctk.CTkLabel(f, text="Paid by")
        self.method = ctk.CTkSegmentedButton(f, values=list(pdd.PAY_METHODS.values()), selected_color=INDIGO,
                                             selected_hover_color=INDIGO_HOVER)
        self.method.set("Cash")
        self.notes_lbl = ctk.CTkLabel(f, text="Notes / Reference")
        self.notes_lbl.pack(anchor="w", padx=12, pady=(8, 0))
        self.notes = ctk.CTkEntry(f, width=320, placeholder_text="e.g. route target, monthly performance")
        self.notes.pack(padx=12)
        self.save_btn = _btn(f, "💾 Save Commission", self._save, 200, height=36)
        self.save_btn.pack(anchor="w", padx=12, pady=14)
        right = ctk.CTkFrame(self, fg_color="transparent")
        right.grid(row=0, column=1, sticky="nsew")
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(1, weight=1)
        fb = ctk.CTkFrame(right, fg_color="transparent")
        fb.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        ctk.CTkLabel(fb, text="Show").pack(side="left")
        self.show = ctk.CTkSegmentedButton(fb, values=["Both", "Commissions", "Salary Payments"],
                                           selected_color=INDIGO, selected_hover_color=INDIGO_HOVER,
                                           command=lambda v: self.refresh())
        self.show.set("Both")
        self.show.pack(side="left", padx=6)
        ctk.CTkLabel(fb, text="Month").pack(side="left", padx=(12, 4))
        self.month = ctk.CTkEntry(fb, width=90, placeholder_text="YYYY-MM")
        self.month.pack(side="left")
        self.month.bind("<Return>", lambda e: self.refresh())
        _btn(fb, "Show", self.refresh, 60, ghost=True).pack(side="left", padx=4)
        _btn(fb, "Delete selected", self._delete, 130, danger=True).pack(side="right")
        self.table = Table(right, [("no", "No.", 95, "center"), ("type", "Type", 160, "w"),
                                   ("date", "Date", 95, "center"), ("emp", "Emp ID", 75, "center"),
                                   ("name", "Employee", 170, "w"), ("notes", "Notes / Reference", 230, "w"),
                                   ("amt", "Amount (Rs.)", 110, "e"), ("st", "Status", 110, "center")])
        self.table.grid(row=1, column=0, sticky="nsew")
        self.table.tree.tag_configure("pay", foreground="#6A1B9A")
        self.total = ctk.CTkLabel(right, text="", font=ctk.CTkFont(weight="bold"))
        self.total.grid(row=2, column=0, sticky="e", pady=(6, 0))
        self.month.insert(0, pdb.get_open_month())
        self._kind()

    def _kind(self):
        com = self.kind.get() == self.KINDS[0]
        self.amt_lbl.configure(text="Commission Amount (Rs.) *" if com else "Amount Paid (Rs.) *")
        self.save_btn.configure(text="💾 Save Commission" if com else "💾 Save Salary Payment")
        self.hint.configure(text="Owner-decided commission — added to Gross Earnings as its own line (daily rates "
                                 "and attendance are not changed)." if com else
                            "Salary already paid to the employee during the month — deducted from Net Payable.")
        if com:
            self.method_lbl.pack_forget()
            self.method.pack_forget()
        else:
            self.method_lbl.pack(anchor="w", padx=12, pady=(8, 0), before=self.notes_lbl)
            self.method.pack(anchor="w", padx=12, before=self.notes_lbl)

    def refresh(self):
        self._emps = self.win.employee_choices(active_only=True)
        cur = self.emp.get()
        self.emp.configure(values=list(self._emps) or ["—"])
        self.emp.set(cur if cur in self._emps else "— choose employee —")
        if not self.date.get():
            self.date.set(date.today().isoformat())
        m = self.month.get().strip() or None
        rows = []
        if self.show.get() in ("Both", "Commissions"):
            rows += [dict(x, _type="Owner-Decided Commission", _no=x["comm_no"], _date=x["comm_date"], _k="C")
                     for x in pdd.get_commissions(month=m)]
        if self.show.get() in ("Both", "Salary Payments"):
            rows += [dict(x, _type="Salary Payment (" + pdd.PAY_METHODS[x["method"]] + ")", _no=x["pay_no"],
                          _date=x["pay_date"], _k="P") for x in pdd.get_payments(month=m)]
        rows.sort(key=lambda x: (x["_date"], x["_no"]), reverse=True)
        self._rows = rows
        self.table.load([(x["_no"], x["_type"], x["_date"], x["emp_code"], x["full_name"], x["notes"],
                          money(x["amount"]), "Open" if x["status"] == "OPEN" else f"Paid {x['payroll_month']}")
                         for x in rows], iid_key=lambda n: f"{rows[n]['_k']}{rows[n]['id']}",
                        tag_fn=lambda n: "pay" if rows[n]["_k"] == "P" else None)
        c = sum(x["amount"] for x in rows if x["_k"] == "C")
        p = sum(x["amount"] for x in rows if x["_k"] == "P")
        self.total.configure(text=f"Commissions Rs. {money(c)}   ·   Salary Payments Rs. {money(p)}")

    def _save(self):
        e = self._emps.get(self.emp.get())
        if not e:
            _warn(self, "Commission & Payments", "Choose the employee from the list.")
            return
        try:
            if self.kind.get() == self.KINDS[0]:
                no = pdd.add_commission(e["id"], self.date.get(), self.amount.get(), self.notes.get())
            else:
                how = next(k for k, v in pdd.PAY_METHODS.items() if v == self.method.get())
                no = pdd.add_payment(e["id"], self.date.get(), self.amount.get(), how, self.notes.get())
        except db.ValidationError as ex:
            show_invalid(self, "Commission & Payments", ex, {"amount": self.amount, "date": self.date})
            return
        for w in (self.amount, self.notes):
            w.delete(0, "end")
        self.refresh()
        self.win.changed()
        messagebox.showinfo("Commission & Payments", f"{no} saved ✓ for {e['emp_code']} {e['full_name']}.",
                            parent=self)

    def _delete(self):
        sel = self.table.selected()
        x = next((r for r in self._rows if f"{r['_k']}{r['id']}" == sel), None)
        if not x:
            _warn(self, "Delete", "Select an entry first.")
            return
        if not messagebox.askyesno("Delete", f"Delete {x['_no']} ({x['_type']}, Rs. {money(x['amount'])})?",
                                   parent=self):
            return
        try:
            (pdd.delete_commission if x["_k"] == "C" else pdd.delete_payment)(x["id"])
        except db.ValidationError as ex:
            show_invalid(self, "Delete", ex)
            return
        self.refresh()
        self.win.changed()


# =========================================================================== #
# Salary Reports
# =========================================================================== #
class SalaryReportsPanel(ctk.CTkFrame):
    REPORTS = ("Payroll Summary", "Salary History", "Attendance Register", "Attendance Edits")

    def __init__(self, master, win):
        super().__init__(master, fg_color="transparent")
        import clean_report
        self.cr = clean_report
        self.win = win
        self.res = None
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(4, weight=1)
        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew")
        self.tab = ctk.CTkSegmentedButton(head, values=list(self.REPORTS), selected_color=INDIGO,
                                          selected_hover_color=INDIGO_HOVER, command=lambda v: self.run())
        self.tab.set(self.REPORTS[0])
        self.tab.pack(side="left")
        _btn(head, "⬇ Export all 4 to Excel", lambda: self.export(True), 180).pack(side="right")
        _btn(head, "⬇ Export this to Excel", lambda: self.export(False), 170).pack(side="right", padx=6)
        fb = ctk.CTkFrame(self)
        fb.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        ctk.CTkLabel(fb, text="Employee").pack(side="left", padx=(10, 4), pady=8)
        self.emp = SearchSelect(fb, values=["All employees"], width=240, command=lambda _: self.run())
        self.emp.pack(side="left")
        ctk.CTkLabel(fb, text="Month").pack(side="left", padx=(12, 4))
        self.month = ctk.CTkOptionMenu(fb, values=["—"], width=110, fg_color=INDIGO, button_color=INDIGO_HOVER,
                                       button_hover_color=INDIGO_HOVER, command=lambda v: self._month())
        self.month.pack(side="left")
        ctk.CTkLabel(fb, text="From").pack(side="left", padx=(12, 4))
        self.d1 = DateEntry(fb, width=105, command=self.run)
        self.d1.pack(side="left")
        ctk.CTkLabel(fb, text="To").pack(side="left", padx=(8, 4))
        self.d2 = DateEntry(fb, width=105, command=self.run)
        self.d2.pack(side="left")
        fb2 = ctk.CTkFrame(self)
        fb2.grid(row=2, column=0, sticky="ew", pady=(4, 0))
        ctk.CTkLabel(fb2, text="Attendance Status").pack(side="left", padx=(10, 4), pady=6)
        self.att = ctk.CTkOptionMenu(fb2, values=["All", "Present", "Half Day", "Absent", "Not Yet Recorded"], width=150,
                                     fg_color=INDIGO, button_color=INDIGO_HOVER, button_hover_color=INDIGO_HOVER,
                                     command=lambda v: self.run())
        self.att.pack(side="left")
        ctk.CTkLabel(fb2, text="Earning Source / Type").pack(side="left", padx=(14, 4))
        self.src = ctk.CTkOptionMenu(fb2, values=["All"] + list(pdd.SOURCES.values()), width=220, fg_color=INDIGO,
                                     button_color=INDIGO_HOVER, button_hover_color=INDIGO_HOVER,
                                     command=lambda v: self.run())
        self.src.pack(side="left")
        _btn(fb2, "▶ Generate", self.run, 100).pack(side="left", padx=12)
        self.filter_hint = ctk.CTkLabel(fb2, text="", text_color="gray")
        self.filter_hint.pack(side="left")
        self.band = clean_report.band(self)
        self.band.grid(row=3, column=0, sticky="ew", pady=(8, 6), ipady=6)
        self.box = ctk.CTkFrame(self, fg_color="transparent")
        self.box.grid(row=4, column=0, sticky="nsew")
        self.box.grid_columnconfigure(0, weight=1)
        self.box.grid_rowconfigure(0, weight=1)
        self.table = None
        self.summary = clean_report.SummaryBlock(self)
        self.summary.grid(row=5, column=0, sticky="ew", pady=(6, 0))
        self.note = ctk.CTkLabel(self, text="", text_color="gray", wraplength=1150, justify="left")
        self.note.grid(row=6, column=0, sticky="w", pady=(4, 0))
        self._ready = False

    def refresh(self):
        self._emps = {"All employees": None}
        self._emps.update({f'{e["emp_code"]} · {e["full_name"]}': e for e in pdb.get_employees()})
        cur = self.emp.get()
        self.emp.configure(values=list(self._emps))
        self.emp.set(cur if cur in self._emps else "All employees")
        months = [m["month"] for m in pdb.get_months()]
        self.month.configure(values=months + ["Custom"])
        if not self._ready:
            self.month.set(pdb.get_open_month())
            self._month(run=False)
            self._ready = True
        self.run()

    def _month(self, run=True):
        import calendar
        m = self.month.get()
        if m and m != "Custom":
            y, mo = int(m[:4]), int(m[5:7])
            self.d1.set(f"{m}-01")
            self.d2.set(min(f"{m}-{calendar.monthrange(y, mo)[1]:02d}", date.today().isoformat())
                        if m >= date.today().strftime("%Y-%m") else f"{m}-{calendar.monthrange(y, mo)[1]:02d}")
        if run:
            self.run()

    def _args(self):
        d1, d2 = self.d1.get().strip(), self.d2.get().strip()
        for d in (d1, d2):
            try:
                date.fromisoformat(d)
            except ValueError:
                raise db.ValidationError("From and To must be dates (YYYY-MM-DD).")
        if d1 > d2:
            raise db.ValidationError("From must be on or before To.")
        e = self._emps.get(self.emp.get())
        return d1, d2, (e["id"] if e else None), ("" if not e else self.emp.get())

    def _build(self, name):
        d1, d2, eid, label = self._args()
        if name == "Payroll Summary":
            return pdd.range_summary(d1, d2, eid, label)
        if name == "Salary History":
            src = next((k for k, v in pdd.SOURCES.items() if v == self.src.get()), None)
            return pdd.history(d1, d2, eid, src, label)
        if name == "Attendance Register":
            return pdd.attendance_register(d1, d2, eid, self.att.get(), label)
        return pdd.audit_result(d1, d2, eid)

    def run(self):
        name = self.tab.get()
        self.filter_hint.configure(text={"Payroll Summary": "(attendance / source filters: use the other reports)",
                                         "Salary History": "uses: Earning Source / Type",
                                         "Attendance Register": "uses: Attendance Status",
                                         "Attendance Edits": ""}[name])
        try:
            res = self._build(name)
        except db.ValidationError as e:
            show_invalid(self, "Salary Reports", e)
            return
        self.res = res
        self.band.configure(text=f"   {res['title']}   ·   {res['subtitle']}")
        if self.table is not None:
            self.table.destroy()
        cols = res["columns"]
        anchors = {"text": "w", "date": "center"}
        self.table = Table(self.box, [(k, h, max(int(w * 9), 60), anchors.get(kind, "e")) for k, h, kind, w in cols])
        self.table.grid(row=0, column=0, sticky="nsew")
        t = self.table.tree
        t.tag_configure("good", foreground=GREEN)
        t.tag_configure("half", foreground=AMBER)
        t.tag_configure("loss", foreground=RED)
        t.tag_configure("muted", foreground="gray")
        rows = res["rows"]

        def fmt(v, kind):
            if v is None or v == "":
                return ""
            if kind == "money":
                return money(v)
            if kind == "int":
                return f"{int(v):,}"
            if kind == "days":                 # 21 or 21.5
                return pdd.fmt_days(v)
            return str(v)
        if rows:
            t.tag_configure("bold", font=("Segoe UI", 10, "bold"))
            self.table.load([tuple(fmt(r.get(k), kind) for k, _, kind, _ in cols) for r in rows],
                            iid_key=lambda i: i, tag_fn=lambda i: rows[i].get("_tag"))
            self.cr.mark_totals(self.table, res, rows)
        else:
            self.table.load([(res.get("empty", "No records."),) + ("",) * (len(cols) - 1)], iid_key=lambda i: "e")
        self.summary.show(res["summary"], fmt)
        self.note.configure(text=res.get("note", ""))

    def export(self, all4):
        from tkinter import filedialog
        import reports
        try:
            d1, d2, _, _ = self._args()
            results = [(n, self._build(n)) for n in self.REPORTS] if all4 else [(self.tab.get(), self.res or
                                                                                 self._build(self.tab.get()))]
        except db.ValidationError as e:
            show_invalid(self, "Export", e)
            return
        folder = os.path.join(reports.REPORT_DIR, "Payroll")
        os.makedirs(folder, exist_ok=True)
        base = "Salary_Reports" if all4 else self.tab.get().replace(" ", "_")
        path = filedialog.asksaveasfilename(parent=self, title="Export to Excel", initialdir=folder,
                                            initialfile=f"{base}_{d1}_to_{d2}.xlsx", defaultextension=".xlsx",
                                            filetypes=[("Excel workbook", "*.xlsx")])
        if not path:
            return
        try:
            import deps
            deps.with_install(self, lambda: pdd.export_xlsx(results, path), "Excel export")
        except (db.ValidationError, OSError) as e:
            show_invalid(self, "Export", e)
            return
        if messagebox.askyesno("Export", f"Saved:\n{path}\n\nOpen it now?", parent=self):
            try:
                import printing as pr
                pr.open_file(path)
            except OSError as e:
                _warn(self, "Export", str(e))
