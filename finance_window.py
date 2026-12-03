"""Finance & Accounts — a separate window (opened from the main app's 'Finance Module' button).

1 · Incoming & Expenses
    Route Sale Settlements  — finalized (reconciled) bills: record Cash / Cheque(s) / Due per bill
    Shop Due Ledger         — each shop's unpaid balance; collect cash/cheques against old dues (oldest first)
    Cheque Tracker (In)     — shop cheques: countdown to maturity, Cleared / Bounced
    Operating Expenses      — record expenses by (customisable) category, cash / cheque / bank transfer
    Bank Loans              — loans with interest = installment × months − principal; installment tracking
3 · Reports
    Financial Reports       — layered profit (gross → before overheads → after expenses → after loans) + sub-reports
2 · Outgoing Supplier Payments
    Supplier GRNs           — every inward invoice: owed / paid / due; pay one GRN
    Supplier Payables       — payable due per supplier; pay a supplier (oldest GRNs first)
    Cheque Tracker (Out)    — our cheques to suppliers: when money leaves the bank
"""

from datetime import date
from tkinter import messagebox
import tkinter as tk
import customtkinter as ctk

import database as db
import finance_db as fd
from ui_common import (Table, DateEntry, SearchSelect, SessionBar, NotificationBar, BankSelect, style_treeview, title_font, section_font, money,
                       kg, stat_card, BRAND, BRAND_HOVER, DANGER, DANGER_HOVER, add_input_rule, show_invalid,
                       flag_field)

NAVY, NAVY_HOVER, NAVY_DARK = "#1F3A5F", "#16304F", "#122640"
OK_GREEN, WARN, BAD = "#2E7D32", "#B26A00", "#C62828"
ALL = "All"
ALL_SESSIONS = "All sessions"


# =========================================================================== #
# Payment entry panel: Cash + any number of Cheques; the rest is Due
# =========================================================================== #
class PaymentPanel(ctk.CTkFrame):
    """on_save(cash, cheques, day, notes) -> True when saved (the panel then resets)."""

    def __init__(self, master, title, button_text, on_save, due_word="Due (credit)", direction="IN"):
        super().__init__(master)
        self.on_save = on_save
        self.direction = direction            # IN = cheques from shops, OUT = our cheques to suppliers
        self.target = 0.0
        self.cheques = []
        self.due_word = due_word
        self.grid_columnconfigure(1, weight=1)

        self.title = ctk.CTkLabel(self, text=title, font=section_font(), anchor="w")
        self.title.grid(row=0, column=0, columnspan=4, sticky="ew", padx=12, pady=(10, 2))
        self.target_label = ctk.CTkLabel(self, text="Select a row above", text_color="gray", anchor="w")
        self.target_label.grid(row=1, column=0, columnspan=4, sticky="ew", padx=12)

        ctk.CTkLabel(self, text="Date").grid(row=2, column=0, sticky="w", padx=(12, 6), pady=(8, 0))
        ctk.CTkLabel(self, text="Cash (Rs.)").grid(row=2, column=1, sticky="w", padx=6, pady=(8, 0))
        self.date = DateEntry(self, width=100)
        self.date.set(date.today().isoformat())
        self.date.grid(row=3, column=0, sticky="w", padx=(12, 6))
        self.cash = add_input_rule(ctk.CTkEntry(self, width=140, placeholder_text="0.00"), "money")
        self.cash.grid(row=3, column=1, sticky="w", padx=6)
        self.cash.bind("<KeyRelease>", lambda e: self._update())

        # cheque entry row
        cq = ctk.CTkFrame(self, fg_color="transparent")
        cq.grid(row=4, column=0, columnspan=4, sticky="ew", padx=12, pady=(10, 0))
        for i, t in enumerate(["Cheque No. *", "Bank *", "Cheque Date *", "Amount *"]):
            ctk.CTkLabel(cq, text=t, height=18).grid(row=0, column=i, sticky="w", padx=(0, 6))
        self.cq_no = add_input_rule(ctk.CTkEntry(cq, width=100, placeholder_text="6 digits"), "cheque")
        self.cq_no.grid(row=1, column=0, padx=(0, 6))
        self.cq_bank = BankSelect(cq, width=170)
        self.cq_bank.grid(row=1, column=1, padx=(0, 6))
        self.cq_date = DateEntry(cq, width=96)
        self.cq_date.set(date.today().isoformat())
        self.cq_date.grid(row=1, column=2, padx=(0, 6))
        self.cq_amt = add_input_rule(ctk.CTkEntry(cq, width=110, placeholder_text="0.00"), "money")
        self.cq_amt.grid(row=1, column=3, padx=(0, 6))
        self.cq_amt.bind("<Return>", lambda e: self._add_cheque())
        ctk.CTkButton(cq, text="+ Add Cheque", width=100, fg_color=NAVY, hover_color=NAVY_HOVER,
                      command=self._add_cheque).grid(row=1, column=4)

        self.cq_table = Table(self, [("no", "Cheque No.", 90, "w"), ("bank", "Bank", 110, "w"),
                                     ("date", "Cheque Date", 95, "center"), ("amt", "Amount", 100, "e")], fit=False)
        self.cq_table.tree.configure(height=2)
        self.cq_table.grid(row=5, column=0, columnspan=3, sticky="ew", padx=(12, 6), pady=(6, 0))
        self.cq_table.tree.bind("<Delete>", lambda e: self._remove_cheque())
        ctk.CTkButton(self, text="Remove\nCheque", width=70, fg_color=DANGER, hover_color=DANGER_HOVER,
                      command=self._remove_cheque).grid(row=5, column=3, sticky="n", padx=(0, 12), pady=(6, 0))

        ctk.CTkLabel(self, text="Notes").grid(row=6, column=0, sticky="w", padx=(12, 6), pady=(8, 0))
        self.notes = ctk.CTkEntry(self, placeholder_text="optional")
        self.notes.grid(row=6, column=1, columnspan=3, sticky="ew", padx=(6, 12), pady=(8, 0))

        self.sum_label = ctk.CTkLabel(self, text="", anchor="w", justify="left", font=ctk.CTkFont(weight="bold"))
        self.sum_label.grid(row=7, column=0, columnspan=3, sticky="w", padx=12, pady=(10, 12))
        self.save_btn = ctk.CTkButton(self, text=button_text, width=170, height=36, fg_color=BRAND,
                                      hover_color=BRAND_HOVER, font=ctk.CTkFont(weight="bold"), command=self._save)
        self.save_btn.grid(row=7, column=3, sticky="e", padx=12, pady=(10, 12))
        self.set_target(None, 0)

    def set_target(self, text, amount):
        self.target = round(amount or 0, 2)
        self.target_label.configure(text=text or "Select a row above",
                                    text_color=("gray10", "gray90") if text else "gray")
        self.save_btn.configure(state="normal" if text else "disabled")
        self.reset()

    def reset(self):
        self.cheques = []
        self.cash.delete(0, "end")
        self.notes.delete(0, "end")
        for e in (self.cq_no, self.cq_amt):
            e.delete(0, "end")
        self.cq_bank.reset()
        self._render()

    def _num(self, entry):
        t = entry.get().replace(",", "").strip()
        return float(t) if t else 0.0

    def _add_cheque(self):
        bank = self.cq_bank.get_bank()
        fields = {"cheque_no": self.cq_no, "bank": self.cq_bank, "cheque_date": self.cq_date,
                  "cheque_amount": self.cq_amt}
        try:
            no = db.clean_cheque_no(self.cq_no.get())
            if not bank:
                raise db.ValidationError("Choose the Bank from the list.", "bank")
            d = self.cq_date.get()
            db._check_date(d, "Cheque maturity date", "cheque_date")
            try:
                amt = round(self._num(self.cq_amt), 2)
            except ValueError:
                raise db.ValidationError("Cheque amount must be a number.", "cheque_amount")
            if amt <= 0:
                raise db.ValidationError("Cheque amount must be more than 0.", "cheque_amount")
            if any(c["cheque_no"] == no and c["bank"] == bank for c in self.cheques):
                raise db.ValidationError(f"Cheque {no} of {bank} is already in this payment.", "cheque_no")
            dup = fd.cheque_problem(self.direction, bank, no)
            if dup:
                raise db.ValidationError(dup, "cheque_no")
        except db.ValidationError as e:
            show_invalid(self, "Cheque", e, fields)
            return
        self.cheques.append({"cheque_no": no, "bank": bank, "cheque_date": d, "amount": amt})
        for e in (self.cq_no, self.cq_amt):
            e.delete(0, "end")
        self.cq_no.focus_set()
        self._render()

    def _remove_cheque(self):
        sel = self.cq_table.selected()
        if sel is None:
            return
        del self.cheques[int(sel)]
        self._render()

    def _render(self):
        self.cq_table.load([(c["cheque_no"], c["bank"], c["cheque_date"], money(c["amount"])) for c in self.cheques],
                           iid_key=lambda n: n)
        self._update()

    def _update(self):
        try:
            cash = self._num(self.cash)
        except ValueError:
            self.sum_label.configure(text="Cash must be a number", text_color=BAD)
            return
        chq = sum(c["amount"] for c in self.cheques)
        paid = round(cash + chq, 2)
        due = round(self.target - paid, 2)
        color = BAD if due < -0.005 else (("gray10", "gray90"))
        self.sum_label.configure(
            text=f"Cash Rs. {money(cash)}  +  Cheques Rs. {money(chq)}  =  Paid Rs. {money(paid)}\n"
                 f"{self.due_word}: Rs. {money(due)}" + ("   ⚠ more than owed" if due < -0.005 else ""),
            text_color=color)

    def _save(self):
        try:
            cash = self._num(self.cash)
        except ValueError:
            messagebox.showwarning("Payment", "Cash must be a number.", parent=self)
            return
        if self.on_save(cash, list(self.cheques), self.date.get(), self.notes.get()):
            self.reset()


# =========================================================================== #
def _cards(parent, items):
    row = ctk.CTkFrame(parent, fg_color="transparent")
    out = {}
    for i, (k, t) in enumerate(items):
        row.grid_columnconfigure(i, weight=1, uniform="c")
        fr, lab = stat_card(row, t)
        fr.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 8, 0))
        out[k] = lab
    return row, out


def _countdown(days, status):
    if status != "PENDING":
        return "—"
    if days == 0:
        return "DUE TODAY"
    if days < 0:
        return f"{-days} day{'s' if days != -1 else ''} OVERDUE"
    return f"in {days} day{'s' if days != 1 else ''}"


# =========================================================================== #
# 1C  SR Shortage Ledger (unload shortages above the shrinkage threshold)
# =========================================================================== #
class SRShortageView(ctk.CTkFrame):
    STATUS = {"Pending": "PENDING", "Recovered (cash)": "RECOVERED", "Deducted (salary)": "DEDUCTED"}

    def __init__(self, master, app):
        super().__init__(master, fg_color="transparent")
        self.app = app
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)
        ctk.CTkLabel(self, text="SR Shortage Ledger", font=title_font()).grid(row=0, column=0, sticky="w")
        cards, self.cards = _cards(self, [("pending", "To Recover (Rs.)"), ("pending_kg", "Pending Shortage (kg)"),
                                          ("done", "Recovered / Deducted (Rs.)"), ("srs", "SRs Owing")])
        cards.grid(row=1, column=0, sticky="ew", pady=(8, 8))
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=2, column=0, sticky="ew", pady=(0, 6))
        self.sr = SearchSelect(bar, values=[ALL], width=170, command=lambda _: self.refresh())
        self.sr.pack(side="left")
        self.session = SearchSelect(bar, values=[ALL_SESSIONS], width=140, command=lambda _: self.refresh())
        self.session.pack(side="left", padx=10)
        self.status = ctk.CTkSegmentedButton(bar, values=["Pending", "Resolved", "All"], command=lambda _: self.refresh(),
                                             selected_color=NAVY, selected_hover_color=NAVY_HOVER)
        self.status.set("Pending")
        self.status.pack(side="left")
        self.count = ctk.CTkLabel(bar, text="", text_color="gray")
        self.count.pack(side="right")
        self.table = Table(self, [
            ("no", "No.", 92, "center"), ("date", "Date", 92, "center"), ("ses", "Session", 78, "center"),
            ("sr", "SR", 100, "w"), ("route", "Route", 90, "w"), ("prod", "Product", 120, "w"),
            ("kg", "Shortage kg", 95, "e"), ("rate", "Rs./kg", 80, "e"), ("val", "Value (Rs.)", 100, "e"),
            ("st", "Status", 125, "w"), ("res", "Resolved", 90, "center")])
        self.table.grid(row=3, column=0, sticky="nsew")
        self.table.tree.configure(selectmode="extended")
        self.table.tree.bind("<<TreeviewSelect>>", lambda e: self._sel_changed())

        act = ctk.CTkFrame(self)
        act.grid(row=4, column=0, sticky="ew", pady=(8, 0))
        ctk.CTkLabel(act, text="Selected shortage(s):", font=ctk.CTkFont(weight="bold")).grid(
            row=0, column=0, padx=(14, 8), pady=10)
        self.sel_label = ctk.CTkLabel(act, text="none", text_color="gray", width=170, anchor="w")
        self.sel_label.grid(row=0, column=1, padx=(0, 8))
        ctk.CTkLabel(act, text="Date").grid(row=0, column=2, padx=(8, 4))
        self.day = DateEntry(act)
        self.day.set(date.today().isoformat())
        self.day.grid(row=0, column=3)
        self.notes = ctk.CTkEntry(act, width=220, placeholder_text="Notes (e.g. Nov salary)")
        self.notes.grid(row=0, column=4, padx=(8, 14))
        btns = ctk.CTkFrame(act, fg_color="transparent")
        btns.grid(row=1, column=0, columnspan=5, sticky="w", padx=14, pady=(0, 10))
        ctk.CTkButton(btns, text="Mark Recovered (cash)", width=170, fg_color=OK_GREEN, hover_color="#1B5E20",
                      command=lambda: self._resolve("RECOVERED")).pack(side="left")
        ctk.CTkButton(btns, text="Mark Deducted (salary)", width=175, fg_color=NAVY, hover_color=NAVY_HOVER,
                      command=lambda: self._resolve("DEDUCTED")).pack(side="left", padx=8)
        ctk.CTkButton(btns, text="Undo (back to Pending)", width=160, fg_color="transparent", border_width=1,
                      text_color=("gray20", "gray80"), command=lambda: self._resolve("PENDING")).pack(side="left")

    def refresh(self):
        reps = db.get_sales_reps()
        self._srs = {r["name"]: r["id"] for r in reps}
        self._srs["Unassigned (no SR)"] = 0
        cur = self.sr.get()
        self.sr.configure(values=[ALL] + list(self._srs))
        self.sr.set(cur if cur in self._srs else ALL)
        self._sessions = {x["session_no"]: x["id"] for x in db.get_sessions()}
        cur = self.session.get()
        self.session.configure(values=[ALL_SESSIONS] + list(self._sessions))
        self.session.set(cur if cur in self._sessions else ALL_SESSIONS)
        allr = db.get_sr_shortages()
        pend = [r for r in allr if r["status"] == "PENDING"]
        # Route Cash Handover Shortages (Route Sale Settlements) live in the same ledger
        allc = [c for c in fd.get_cash_handovers() if c["shortage"] > fd.EPS]
        pend_c = [c for c in allc if c["status"] == "PENDING"]
        self.cards["pending"].configure(text=money(sum(r["value"] for r in pend) +
                                                   sum(c["deduct_amount"] for c in pend_c)))
        _pp = sum(r["shortage_kg"] for r in pend if db.is_packet(r.get("unit_type_at_time")))
        self.cards["pending_kg"].configure(text=db.fmt_unit_totals(sum(r["shortage_kg"] for r in pend) - _pp, _pp))
        self.cards["done"].configure(text=money(sum(r["value"] for r in allr if r["status"] != "PENDING")))
        self.cards["srs"].configure(text=str(len({r["sr"] for r in pend} | {c["sr"] for c in pend_c})))
        q = {}
        if self.sr.get() in self._srs:
            q["sr_id"] = self._srs[self.sr.get()]
        if self.session.get() in self._sessions:
            q["session_id"] = self._sessions[self.session.get()]
        rows = db.get_sr_shortages(**q)
        st = self.status.get()
        if st == "Pending":
            rows = [r for r in rows if r["status"] == "PENDING"]
        elif st == "Resolved":
            rows = [r for r in rows if r["status"] != "PENDING"]
        self._rows = {str(r["id"]): r for r in rows}
        q2 = {k: v for k, v in q.items() if k in ("sr_id", "session_id")}
        if q2.get("sr_id") == 0:
            q2 = {"session_id": q2.get("session_id"), "sr_id": -1}
        cash = [c for c in fd.get_cash_handovers(session_id=q2.get("session_id"), sr_id=q2.get("sr_id"))
                if c["shortage"] > fd.EPS]
        if st == "Pending":
            cash = [c for c in cash if c["status"] == "PENDING"]
        elif st == "Resolved":
            cash = [c for c in cash if c["status"] != "PENDING"]
        out = [(r["shortage_no"], r["created_at"][:10], r["session_no"], r["sr"], r["route"],
                f'{r["product_id"]} {r["product"]}', db.fmt_qty(r["shortage_kg"], r.get("unit_type_at_time")),
                money(r["unit_price"]),
                money(r["value"]), r["status_label"], r["resolved_date"] or "—") for r in rows]
        out += [(c["handover_no"], c["handover_date"], c["session_no"], c["sr"], c["route"],
                 "Route Cash Handover Shortage", "—", "—", money(c["shortage"]),
                 (f'Charged Rs. {money(c["deduct_amount"])} → ' + ("Payroll pending" if c["status"] == "PENDING"
                                                                     else "deducted in Payroll")
                  if c["charged"] else c["status_label"]),
                 c["settled_month"] or "—") for c in cash]
        keys = [str(r["id"]) for r in rows] + [f'C-{c["id"]}' for c in cash]
        pend_flags = [r["status"] == "PENDING" for r in rows] + [c["status"] == "PENDING" for c in cash]
        self._cash = {f'C-{c["id"]}': c for c in cash}
        self.table.load(out, iid_key=lambda n: keys[n], tag_fn=lambda n: "alert" if pend_flags[n] else None)
        self.count.configure(text=f"{len(out)} line(s) · Rs. "
                                  f"{money(sum(r['value'] for r in rows) + sum(c['shortage'] for c in cash))}")
        self._sel_changed()

    def _selected_ids(self):
        return [i for i in self.table.tree.selection() if i in self._rows]

    def _sel_changed(self):
        ids = self._selected_ids()
        self.sel_label.configure(text=f"{len(ids)} · Rs. {money(sum(self._rows[i]['value'] for i in ids))}" if ids
                                 else "none (Ctrl/Shift-click for several)")

    def _resolve(self, status):
        if any(i.startswith("C-") for i in self.table.tree.selection()):
            messagebox.showinfo("SR Shortage Ledger", "Route Cash Handover Shortages are settled through Staff & "
                                "Payroll (charged amount) — change them in Route Sale Settlements › Route Cash "
                                "Handover or with Adjust / Waive on the payroll sheet.", parent=self)
            return
        ids = self._selected_ids()
        if not ids:
            messagebox.showinfo("SR Shortage Ledger", "Select one or more shortages first.", parent=self)
            return
        total = sum(self._rows[i]["value"] for i in ids)
        what = {"RECOVERED": "RECOVERED (paid in cash)", "DEDUCTED": "DEDUCTED (from salary / commission)",
                "PENDING": "back to PENDING"}[status]
        if not messagebox.askyesno("SR Shortage Ledger", f"Mark {len(ids)} shortage(s), Rs. {money(total)}, as {what}?",
                                   parent=self):
            return
        try:
            db.resolve_sr_shortages(ids, status, self.day.get(), self.notes.get())
        except db.ValidationError as e:
            messagebox.showwarning("SR Shortage Ledger", str(e), parent=self)
            return
        self.notes.delete(0, "end")
        self.refresh()


# =========================================================================== #
# 1A-2  Route Cash Handover (inside Route Sale Settlements)
# =========================================================================== #
def ask_shortage_decision(parent, shortage, sr_name):
    """Modal: 'Actual Cash Shortage Detected' → charge to the SR's salary (full / part) or not.
    Returns (True, amount) | (False, 0) | None (cancelled)."""
    dlg = ShortageDecisionDialog(parent, shortage, sr_name)
    parent.wait_window(dlg)
    return dlg.result


class ShortageDecisionDialog(ctk.CTkToplevel):
    def __init__(self, master, shortage, sr_name):
        super().__init__(master)
        self.shortage, self.result = shortage, None
        self.title("Route Cash Shortage")
        self.geometry("520x330")
        self.resizable(False, False)
        self.transient(master.winfo_toplevel())
        ctk.CTkLabel(self, text=f"Actual Cash Shortage Detected: Rs. {money(shortage)}",
                     font=ctk.CTkFont(size=18, weight="bold"), text_color=BAD).pack(anchor="w", padx=20, pady=(18, 6))
        ctk.CTkLabel(self, text=f"Do you want to charge this cash shortage to {sr_name}’s Salary?",
                     font=ctk.CTkFont(size=14), wraplength=470, justify="left").pack(anchor="w", padx=20)
        self.btns = ctk.CTkFrame(self, fg_color="transparent")
        self.btns.pack(anchor="w", padx=20, pady=(14, 6))
        ctk.CTkButton(self.btns, text="Yes", width=110, height=36, fg_color=BAD, hover_color="#8E1B1B",
                      font=ctk.CTkFont(weight="bold"), command=self._yes).pack(side="left")
        ctk.CTkButton(self.btns, text="No", width=110, height=36, fg_color=NAVY, hover_color=NAVY_HOVER,
                      font=ctk.CTkFont(weight="bold"), command=self._no).pack(side="left", padx=10)
        ctk.CTkButton(self.btns, text="Cancel", width=90, height=36, fg_color="transparent", border_width=1,
                      text_color=("gray20", "gray80"), command=self.destroy).pack(side="left")
        self.no_lbl = ctk.CTkLabel(self, text="No → the shortage is saved as an unrecovered route cash variance "
                                              "(SR Salary Deduction = Rs. 0.00).", text_color="gray", wraplength=470,
                                   justify="left")
        self.no_lbl.pack(anchor="w", padx=20)
        self.yes_box = ctk.CTkFrame(self, fg_color="transparent")
        ctk.CTkLabel(self.yes_box, text="Amount to Deduct from SR Salary (Rs.)",
                     font=ctk.CTkFont(weight="bold")).grid(row=0, column=0, sticky="w")
        self.amt = add_input_rule(ctk.CTkEntry(self.yes_box, width=150, justify="right"), "money")
        self.amt.grid(row=0, column=1, padx=10)
        self.amt.bind("<Return>", lambda e: self._confirm())
        self.amt.bind("<KeyRelease>", lambda e: self._hint())
        self.hint = ctk.CTkLabel(self.yes_box, text="", text_color="gray", wraplength=470, justify="left")
        self.hint.grid(row=1, column=0, columnspan=2, sticky="w", pady=(4, 0))
        ctk.CTkButton(self.yes_box, text="Confirm Deduction & Save", height=36, fg_color=BAD, hover_color="#8E1B1B",
                      font=ctk.CTkFont(weight="bold"), command=self._confirm).grid(row=2, column=0, columnspan=2,
                                                                                   sticky="w", pady=(10, 0))
        self.bind("<Escape>", lambda e: self.destroy())
        try:                                  # centre on the Finance window
            top = master.winfo_toplevel()
            top.update_idletasks()
            x = top.winfo_rootx() + max((top.winfo_width() - 520) // 2, 0)
            y = top.winfo_rooty() + max((top.winfo_height() - 330) // 3, 0)
            self.geometry(f"520x330+{x}+{y}")
        except tk.TclError:
            pass
        self.after(150, self._grab)

    def _grab(self):
        try:
            self.grab_set()
        except tk.TclError:
            pass

    def _yes(self):
        self.no_lbl.pack_forget()
        self.yes_box.pack(anchor="w", padx=20, pady=(6, 0))
        self.amt.delete(0, "end")
        self.amt.insert(0, f"{self.shortage:.2f}")
        self.amt.focus_set()
        self.amt.select_range(0, "end")
        self._hint()

    def _no(self):
        self.result = (False, 0.0)
        self.destroy()

    def _value(self):
        try:
            return round(float(self.amt.get().replace(",", "").strip()), 2)
        except ValueError:
            return None

    def _hint(self):
        v = self._value()
        if v is None or v <= 0 or v > self.shortage + fd.EPS:
            self.hint.configure(text=f"Enter an amount between Rs. 0.01 and Rs. {money(self.shortage)} "
                                     "(it can't exceed the actual shortage).", text_color=BAD)
        else:
            self.hint.configure(text=f"Rs. {money(v)} → SR salary (Staff & Payroll) · Rs. {money(self.shortage - v)} "
                                     "→ unrecovered company cash variance.", text_color=("gray20", "gray80"))

    def _confirm(self):
        v = self._value()
        if v is None or v <= 0 or v > self.shortage + fd.EPS:
            self._hint()
            return
        self.result = (True, v)
        self.destroy()


class RouteHandoverPanel(ctk.CTkFrame):
    """Session + Route: Expected Cash (read-only) vs Actual Cash Handed Over by the SR → shortage → decision."""

    STATE = {"TODO": "⚠ Cash not verified", "RECHECK": "⚠ Re-verify (cash / expenses changed)", "DONE": "✔ Verified",
             "NONE": "Nothing settled yet"}

    def __init__(self, master, view):
        super().__init__(master, fg_color="transparent")
        self.view = view
        self._rows = {}
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        ctk.CTkLabel(bar, text="Session").pack(side="left")
        self.session = SearchSelect(bar, values=["—"], width=150, command=lambda _: self.refresh())
        self.session.pack(side="left", padx=(6, 12))
        self.info = ctk.CTkLabel(bar, text="", text_color="gray")
        self.info.pack(side="left")
        self.table = Table(self, [
            ("route", "Route", 120, "w"), ("sr", "SR", 120, "w"), ("bills", "Settled", 70, "center"),
            ("bcash", "Cash on Bills", 118, "e"), ("ocash", "Old-Due Cash", 118, "e"),
            ("xcash", "− Session Exp.", 112, "e"), ("exp", "Expected", 112, "e"), ("hand", "Handed Over", 118, "e"), ("short", "Shortage", 100, "e"),
            ("chg", "Charged to SR", 125, "e"), ("st", "Status", 200, "w")])
        self.table.grid(row=1, column=0, sticky="nsew")
        self.table.tree.tag_configure("todo", background="#FFF3E0", foreground="#7A4A00")
        self.table.tree.tag_configure("done", foreground=OK_GREEN)
        self.table.tree.bind("<<TreeviewSelect>>", lambda e: self._selected())

        box = ctk.CTkFrame(self)
        box.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        box.grid_columnconfigure(1, weight=1)
        self.title_lbl = ctk.CTkLabel(box, text="Select a route above", font=section_font(), anchor="w")
        self.title_lbl.grid(row=0, column=0, columnspan=4, sticky="ew", padx=14, pady=(10, 4))
        ctk.CTkLabel(box, text="Cash settled on this session's bills of the route").grid(row=1, column=0, sticky="w",
                                                                                        padx=14)
        self.bcash = ctk.CTkLabel(box, text="—", font=ctk.CTkFont(weight="bold"))
        self.bcash.grid(row=1, column=1, sticky="w", padx=8)
        self.old_chk = ctk.CTkCheckBox(box, text="+ Cash collected in this session on older due bills of this route",
                                       command=self._recalc, fg_color=NAVY, hover_color=NAVY_HOVER)
        self.old_chk.select()
        self.old_chk.grid(row=2, column=0, sticky="w", padx=14, pady=2)
        self.ocash = ctk.CTkLabel(box, text="—", font=ctk.CTkFont(weight="bold"))
        self.ocash.grid(row=2, column=1, sticky="w", padx=8)
        self.xcash_lbl = ctk.CTkLabel(box, text="− Current Session Expenses paid in cash from this route",
                                      anchor="w")
        self.xcash_lbl.grid(row=2, column=2, sticky="w", padx=(14, 4))
        self.xcash = ctk.CTkLabel(box, text="—", font=ctk.CTkFont(weight="bold"), text_color=BAD)
        self.xcash.grid(row=2, column=3, sticky="w", padx=8)
        ctk.CTkLabel(box, text="Expected Cash to Hand Over (Rs.)",
                     font=ctk.CTkFont(size=15, weight="bold")).grid(row=3, column=0, sticky="w", padx=14, pady=(8, 0))
        self.expected = ctk.CTkLabel(box, text="—", font=ctk.CTkFont(size=22, weight="bold"), text_color=NAVY)
        self.expected.grid(row=3, column=1, sticky="w", padx=8, pady=(8, 0))
        ctk.CTkLabel(box, text="Actual Cash Handed Over by SR (Rs.)",
                     font=ctk.CTkFont(size=15, weight="bold")).grid(row=4, column=0, sticky="w", padx=14, pady=(8, 0))
        self.handed = add_input_rule(ctk.CTkEntry(box, width=170, height=34, justify="right", placeholder_text="0.00",
                                                  font=ctk.CTkFont(size=15, weight="bold")), "money")
        self.handed.grid(row=4, column=1, sticky="w", padx=8, pady=(8, 0))
        self.handed.bind("<KeyRelease>", lambda e: self._recalc())
        self.handed.bind("<Return>", lambda e: self._save())
        ctk.CTkLabel(box, text="Actual Cash Shortage (Rs.)",
                     font=ctk.CTkFont(size=15, weight="bold"), text_color=BAD).grid(row=5, column=0, sticky="w",
                                                                                   padx=14, pady=(8, 0))
        self.short = ctk.CTkLabel(box, text="0.00", font=ctk.CTkFont(size=22, weight="bold"), text_color=BAD)
        self.short.grid(row=5, column=1, sticky="w", padx=8, pady=(8, 0))
        self.over = ctk.CTkLabel(box, text="", text_color=OK_GREEN)
        self.over.grid(row=5, column=2, sticky="w")
        self.notes = ctk.CTkEntry(box, width=420, placeholder_text="Notes (optional, kept with the record)")
        self.notes.grid(row=6, column=0, columnspan=2, sticky="w", padx=14, pady=(10, 0))
        self.save_btn = ctk.CTkButton(box, text="Save Route Cash Settlement", width=240, height=42, fg_color=NAVY,
                                      hover_color=NAVY_HOVER, font=ctk.CTkFont(size=15, weight="bold"),
                                      command=self._save)
        self.save_btn.grid(row=3, column=3, rowspan=3, padx=14, sticky="e")
        self.saved_lbl = ctk.CTkLabel(box, text="", anchor="w", justify="left", text_color="gray", wraplength=900)
        self.saved_lbl.grid(row=7, column=0, columnspan=4, sticky="ew", padx=14, pady=(6, 10))

    # ---------------- data ----------------
    def refresh(self):
        sessions = db.get_sessions()
        self._sessions = {x["session_no"]: x for x in sessions}
        cur = self.session.get()
        self.session.configure(values=list(self._sessions) or ["—"])
        if cur not in self._sessions:
            act = next((x["session_no"] for x in sessions if x["status"] == "ACTIVE"), None)
            self.session.set(act or (next(iter(self._sessions)) if self._sessions else "—"))
        ses = self._sessions.get(self.session.get())
        rows = fd.get_route_handovers(ses["id"]) if ses else []
        self._rows = {str(r["route_id"]): r for r in rows}
        sel = self.table.selected()

        def vals(r):
            h = r["handover"]
            return (r["route"], r["sr"], f'{r["settled"]} / {r["bills"]}', money(r["bills_cash"]),
                    money(r["old_due_cash"]), money(-r["expense_cash"]) if r["expense_cash"] else "—",
                    money(r["expected"]), money(h["handed_over"]) if h else "—",
                    money(h["shortage"]) if h else "—", money(h["deduct_amount"] if h and h["charged"] else 0)
                    if h else "—", self.STATE[r["state"]] + (f' · {fd.HANDOVER_STATUS[h["status"]]}' if h and
                                                             h["status"] != "NONE" else ""))
        self.table.load([vals(r) for r in rows], iid_key=lambda n: str(rows[n]["route_id"]),
                        tag_fn=lambda n: "todo" if rows[n]["state"] in ("TODO", "RECHECK") else
                        ("done" if rows[n]["state"] == "DONE" else None))
        todo = [r for r in rows if r["state"] in ("TODO", "RECHECK")]
        if ses:
            self.info.configure(text=(f'{ses["status"].title()} · {len(todo)} route(s) still need cash verification '
                                      "— Session End is blocked until they are saved" if todo and
                                      ses["status"] == "ACTIVE" else f'{ses["status"].title()} · '
                                      f'{len(rows)} route(s)'), text_color=WARN if todo else "gray")
        if sel and self.table.tree.exists(sel):
            self.table.tree.selection_set(sel)
            self._selected(keep=True)
        else:
            self._r = None
            self._show_empty()

    def _show_empty(self):
        self.title_lbl.configure(text="Select a route above")
        for lab in (self.bcash, self.ocash, self.expected, self.xcash):
            lab.configure(text="—")
        self.short.configure(text="0.00")
        self.over.configure(text="")
        self.saved_lbl.configure(text="")
        self.save_btn.configure(state="disabled")

    def _selected(self, keep=False):
        rid = self.table.selected()
        r = self._rows.get(rid) if rid else None
        self._r = r
        if not r:
            self._show_empty()
            return
        h = r["handover"]
        self.title_lbl.configure(text=f'{r["session_no"]} · Route {r["route"]} · SR {r["sr"]} · '
                                      f'{r["settled"]} of {r["bills"]} bill(s) settled')
        self.bcash.configure(text=f'Rs. {money(r["bills_cash"])}')
        self.ocash.configure(text=f'Rs. {money(r["old_due_cash"])}')
        self.xcash.configure(text=(f'− Rs. {money(r["expense_cash"])}' + (f'  ({r["expense_list"]})'
                                                                       if r["expense_list"] else ""))
                             if r["expense_cash"] else "Rs. 0.00")
        if not keep:
            if (h and not h["include_old_due"]):
                self.old_chk.deselect()
            else:
                self.old_chk.select()
            if self.handed.get():
                self.handed.delete(0, "end")
            if h:
                self.handed.insert(0, f'{h["handed_over"]:.2f}')
            if self.notes.get():
                self.notes.delete(0, "end")
            if h and h["notes"]:
                self.notes.insert(0, h["notes"])
        active = r["session_status"] == "ACTIVE" and not (h and h["status"] == "DEDUCTED")
        self.save_btn.configure(state="normal" if active else "disabled",
                                text="Re-save Route Cash Settlement" if h else "Save Route Cash Settlement")
        if h:
            txt = (f'{h["handover_no"]} saved {h["updated_at"][:16]}: expected Rs. {money(h["expected_cash"])}, handed '
                   f'Rs. {money(h["handed_over"])}, shortage Rs. {money(h["shortage"])}')
            if h["shortage"] > fd.EPS:
                txt += (f' → Rs. {money(h["deduct_amount"])} charged to SR salary ({fd.HANDOVER_STATUS[h["status"]]})'
                        if h["charged"] else " → not charged (unrecovered company cash variance)")
            if r["state"] == "RECHECK":
                txt += "\n⚠ More cash was settled on this route after the handover was saved — re-verify and save again."
            self.saved_lbl.configure(text=txt, text_color=WARN if r["state"] == "RECHECK" else "gray")
        else:
            self.saved_lbl.configure(text="Not saved yet." if r["state"] != "NONE" else
                                     "No bills of this route are settled yet — settle them first.",
                                     text_color="gray")
        self._recalc()

    def _expected(self):
        r = self._r
        if not r:
            return 0.0
        return round(r["bills_cash"] + (r["old_due_cash"] if self.old_chk.get() else 0) - r["expense_cash"], 2)

    def _handed(self):
        t = self.handed.get().replace(",", "").strip()
        try:
            return round(float(t), 2) if t else None
        except ValueError:
            return None

    def _recalc(self):
        if not self._r:
            return
        exp = self._expected()
        self.expected.configure(text=f"Rs. {money(exp)}")
        h = self._handed()
        if h is None:
            self.short.configure(text="0.00")
            self.over.configure(text="")
            return
        self.short.configure(text=money(max(exp - h, 0)))
        self.over.configure(text=f"Cash over Rs. {money(h - exp)}" if h - exp > fd.EPS else
                            ("✔ Balanced" if abs(h - exp) <= fd.EPS else ""))

    def _save(self):
        r = self._r
        if not r:
            return
        h = self._handed()
        if h is None:
            messagebox.showwarning("Route Cash Settlement", "Enter the Actual Cash Handed Over by SR (Rs.).",
                                   parent=self)
            self.handed.focus_set()
            return
        exp = self._expected()
        shortage = round(max(exp - h, 0), 2)
        charge, amount = None, None
        if shortage > fd.EPS:
            decision = ask_shortage_decision(self, shortage, r["sr"])
            if decision is None:
                return
            charge, amount = decision
        elif not messagebox.askyesno("Route Cash Settlement",
                                     f'{r["route"]} · SR {r["sr"]}\n\nExpected Rs. {money(exp)}\nHanded over '
                                     f'Rs. {money(h)}\n\nSave the route cash settlement?', parent=self):
            return
        try:
            res = fd.save_route_handover(r["session_id"], r["route_id"], h, charge, amount, self.notes.get(),
                                         include_old_due=bool(self.old_chk.get()))
        except db.ValidationError as e:
            messagebox.showwarning("Route Cash Settlement", str(e), parent=self)
            return
        msg = (f'{res["handover_no"]} saved ✓\nExpected Rs. {money(res["expected"])} · handed over '
               f'Rs. {money(res["handed"])}')
        if res["shortage"] > fd.EPS:
            msg += f'\nActual cash shortage Rs. {money(res["shortage"])}'
            if res["charged"]:
                msg += f'\nSR Salary Deduction Rs. {money(res["deduct"])} → Staff & Payroll (Route Cash Handover Shortage)'
                if not res["employee"]:
                    msg += (f'\n\n⚠ SR {res["sr"]} is not linked to an employee in Staff & Payroll › Employees. '
                            "The deduction is saved and will reach the payslip once the SR is linked.")
            else:
                msg += "\nSR Salary Deduction Rs. 0.00 — unrecovered route cash variance"
        elif res["over"] > fd.EPS:
            msg += f'\nCash over Rs. {money(res["over"])}'
        messagebox.showinfo("Route Cash Settlement", msg, parent=self)
        self.view.app.data_changed()


# =========================================================================== #
# 1A  Route Sale Settlements
# =========================================================================== #
BILLS_MODE, CASH_MODE = "Bill Settlements", "Route Cash Handover"


class SettlementsView(ctk.CTkFrame):
    def __init__(self, master, app):
        super().__init__(master, fg_color="transparent")
        self.app = app
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)
        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew")
        ctk.CTkLabel(head, text="Route Sale Settlements", font=title_font()).pack(side="left")
        self.mode = ctk.CTkSegmentedButton(head, values=[BILLS_MODE, CASH_MODE], command=lambda _: self._mode(),
                                           selected_color=NAVY, selected_hover_color=NAVY_HOVER,
                                           font=ctk.CTkFont(size=13, weight="bold"))
        self.mode.set(BILLS_MODE)
        self.mode.pack(side="left", padx=18)
        self.cash_alert = ctk.CTkLabel(head, text="", text_color=WARN, font=ctk.CTkFont(weight="bold"))
        self.cash_alert.pack(side="left")
        cards, self.cards = _cards(self, [("unsettled", "Bills Not Settled"), ("unsettled_amt", "Not Settled (Rs.)"),
                                          ("due", "Total Due from Shops (Rs.)"), ("pending", "Cheques to Clear (Rs.)")])
        cards.grid(row=1, column=0, sticky="ew", pady=(8, 8))
        self._cards_frame = cards

        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=2, column=0, sticky="ew", pady=(0, 6))
        self.status = ctk.CTkSegmentedButton(bar, values=["Not settled", "Due", "Paid", "All"],
                                             command=lambda _: self.refresh(), selected_color=NAVY,
                                             selected_hover_color=NAVY_HOVER)
        self.status.set("Not settled")
        self.status.pack(side="left")
        self.session = SearchSelect(bar, values=[ALL_SESSIONS], width=140, command=lambda _: self.refresh())
        self.session.pack(side="left", padx=(10, 0))
        self.route = SearchSelect(bar, values=[ALL], width=140, command=lambda _: self.refresh())
        self.route.pack(side="left", padx=10)
        self.search = ctk.CTkEntry(bar, placeholder_text="Search bill no. or shop…", width=180)
        self.search.pack(side="left")
        self.search.bind("<KeyRelease>", lambda e: self.refresh())
        self.count = ctk.CTkLabel(bar, text="", text_color="gray")
        self.count.pack(side="right")
        ctk.CTkLabel(bar, text="ⓘ bills appear once their route is Unloaded & Closed", text_color="gray").pack(side="right",
                                                                                                padx=10)

        self.table = Table(self, [
            ("ses", "Session", 72, "center"),
            ("date", "Date", 92, "center"), ("bill", "Bill No.", 95, "center"), ("shop", "Shop", 160, "w"),
            ("route", "Route", 100, "w"), ("amt", "Bill Amount", 110, "e"), ("cash", "Cash", 95, "e"),
            ("chq", "Cheques", 95, "e"), ("due", "Due", 105, "e"), ("st", "Status", 85, "center")])
        self.table.grid(row=3, column=0, sticky="nsew")
        self.table.tree.tag_configure("paid", foreground=OK_GREEN)
        self.table.tree.bind("<<TreeviewSelect>>", self._selected)

        bottom = ctk.CTkFrame(self, fg_color="transparent")
        bottom.grid(row=4, column=0, sticky="ew", pady=(8, 0))
        bottom.grid_columnconfigure(1, weight=1)
        self.panel = PaymentPanel(bottom, "Settle selected bill", "Save Settlement", self._save)
        self.panel.grid(row=0, column=0, sticky="nw")
        hist = ctk.CTkFrame(bottom)
        hist.grid(row=0, column=1, sticky="nsew", padx=(10, 0))
        hist.grid_columnconfigure(0, weight=1)
        hist.grid_rowconfigure(1, weight=1)
        ctk.CTkLabel(hist, text="Payments on this bill", font=section_font(), anchor="w").grid(
            row=0, column=0, sticky="ew", padx=10, pady=(10, 4))
        self.hist = Table(hist, [("no", "Receipt", 85, "center"), ("date", "Date", 88, "center"),
                                 ("m", "Method", 140, "w"), ("amt", "Amount", 95, "e"), ("st", "Status", 75, "center")])
        self.hist.grid(row=1, column=0, sticky="nsew", padx=6, pady=(0, 6))
        self.hist.tree.configure(height=4)
        ctk.CTkLabel(hist, text="'Due' = the part left unpaid on credit; collect it later in Shop Due Ledger.",
                     text_color="gray", wraplength=330, justify="left").grid(row=2, column=0, sticky="w", padx=10,
                                                                            pady=(0, 8))
        self._bill_widgets = [self._cards_frame, bar, self.table, bottom]
        self.handover = RouteHandoverPanel(self, self)

    def _mode(self):
        if self.mode.get() == CASH_MODE:
            for w in self._bill_widgets:
                w.grid_remove()
            self.handover.grid(row=1, column=0, rowspan=4, sticky="nsew")
            self.handover.refresh()
        else:
            self.handover.grid_remove()
            for w in self._bill_widgets:
                w.grid()
            self.refresh()

    def show_cash_handover(self):
        self.mode.set(CASH_MODE)
        self._mode()

    def _update_cash_alert(self):
        try:
            todo = fd.handover_problems()
        except Exception:
            todo = []
        self.cash_alert.configure(text=(f"⚠ {len(todo)} route(s) need Route Cash Handover: "
                                        + ", ".join(f'{r["route"]} / {r["sr"]}' for r in todo)) if todo else "")

    def refresh(self):
        self._update_cash_alert()
        if self.mode.get() == CASH_MODE:
            self.handover.refresh()
            return
        routes = {r["name"]: r["id"] for r in db.get_routes()}
        cur = self.route.get()
        self.route.configure(values=[ALL] + list(routes))
        self.route.set(cur if cur in routes else ALL)
        sessions = {x["session_no"]: x["id"] for x in db.get_sessions()}
        cur = self.session.get()
        self.session.configure(values=[ALL_SESSIONS] + list(sessions))
        self.session.set(cur if cur in sessions else ALL_SESSIONS)
        allb = fd.get_bills()
        nots = [b for b in allb if not b["settled_at"]]
        self.cards["unsettled"].configure(text=str(len(nots)))
        self.cards["unsettled_amt"].configure(text=money(sum(b["amount"] for b in nots)))
        self.cards["due"].configure(text=money(sum(b["due"] for b in allb)))
        self.cards["pending"].configure(text=money(fd.cheque_summary("IN")["pending"]))
        st = self.status.get()
        rows = fd.get_bills(route_id=routes.get(self.route.get()), status=None if st == "All" else st,
                            search=self.search.get().strip(), session_id=sessions.get(self.session.get()))
        self._bills = {str(b["id"]): b for b in rows}
        sel = self.table.selected()
        self.table.load([(b["session_no"] or "—", b["order_date"], b["bill_no"], b["shop"], b["route"], money(b["amount"]),
                          money(b["paid_cash"]), money(b["paid_cheque"]), money(b["due"]), b["fin_status"])
                         for b in rows], iid_key=lambda n: str(rows[n]["id"]),
                        tag_fn=lambda n: "paid" if rows[n]["due"] <= fd.EPS else
                        ("alert" if not rows[n]["settled_at"] else None))
        self.count.configure(text=f"{len(rows)} bill(s)")
        if sel and self.table.tree.exists(sel):
            self.table.tree.selection_set(sel)
        else:
            self.panel.set_target(None, 0)
            self.hist.load([])

    def _selected(self, _e=None):
        bid = self.table.selected()
        if not bid:
            return
        b = fd.get_bill(int(bid))
        if b["due"] <= fd.EPS:
            self.panel.set_target(None, 0)
            self.panel.target_label.configure(text=f'{b["bill_no"]} · {b["shop"]} — fully paid ✓', text_color=OK_GREEN)
        else:
            self.panel.set_target(f'{b["bill_no"]} · {b["shop"]} · {b["session_no"] or b["order_date"]}   —   Due Rs. {money(b["due"])}'
                                  f'  (bill Rs. {money(b["amount"])})', b["due"])
        self.hist.load([(r["receipt_no"], r["receipt_date"],
                         "Cash" if r["method"] == "CASH" else f'Cheque {r["cheque_no"]} ({r["bank"]})',
                         money(r["amount"]), r["status"].title() if r["status"] != "OK" else
                         (r["cheque_status"].title() if r["cheque_status"] else "OK"))
                        for r in fd.get_shop_receipts(order_id=int(bid))], iid_key=lambda n: n)

    def _save(self, cash, cheques, day, notes):
        bid = self.table.selected()
        if not bid:
            return False
        b = self._bills[bid]
        due_after = round(b["due"] - cash - sum(c["amount"] for c in cheques), 2)
        if not messagebox.askyesno(
                "Settlement", f'{b["bill_no"]} · {b["shop"]}\n\nCash: Rs. {money(cash)}\n'
                              f'Cheques: {len(cheques)} = Rs. {money(sum(c["amount"] for c in cheques))}\n'
                              f'Left as Due: Rs. {money(due_after)}\n\nSave this settlement?', parent=self):
            return False
        try:
            res = fd.settle_bill(int(bid), day, cash, cheques, notes)
        except db.ValidationError as e:
            messagebox.showwarning("Settlement", str(e), parent=self)
            return False
        messagebox.showinfo("Settlement", f'{res["bill_no"]} settled ✓\n'
                                          f'{", ".join(res["receipts"]) or "No payment — all on Due"}\n'
                                          f'Due remaining: Rs. {money(res["due"])}', parent=self)
        self.app.data_changed()
        return True


# =========================================================================== #
# 1A  Shop Due Ledger
# =========================================================================== #
class ShopDueView(ctk.CTkFrame):
    def __init__(self, master, app):
        super().__init__(master, fg_color="transparent")
        self.app = app
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)
        ctk.CTkLabel(self, text="Shop Due Ledger", font=title_font()).grid(row=0, column=0, sticky="w")
        cards, self.cards = _cards(self, [("due", "Total Due (Rs.)"), ("shops", "Shops Owing"),
                                          ("pending", "Cheques to Clear (Rs.)"), ("oldest", "Oldest Unpaid Bill")])
        cards.grid(row=1, column=0, sticky="ew", pady=(8, 8))
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=2, column=0, sticky="ew", pady=(0, 6))
        self.route = SearchSelect(bar, values=[ALL], width=150, command=lambda _: self.refresh())
        self.route.pack(side="left")
        self.search = ctk.CTkEntry(bar, placeholder_text="Search shop…", width=200)
        self.search.pack(side="left", padx=10)
        self.search.bind("<KeyRelease>", lambda e: self.refresh())
        self.owing = ctk.CTkCheckBox(bar, text="Only shops that owe", command=self.refresh, fg_color=NAVY,
                                     hover_color=NAVY_HOVER)
        self.owing.select()
        self.owing.pack(side="left")
        self.shops = Table(self, [
            ("code", "Code", 75, "center"), ("shop", "Shop", 190, "w"), ("route", "Route", 110, "w"),
            ("bills", "Bills", 55, "center"), ("amt", "Total Billed", 115, "e"), ("paid", "Paid", 110, "e"),
            ("pend", "Cheques Pending", 120, "e"), ("due", "Due Balance", 115, "e"), ("old", "Oldest Due", 95, "center")])
        self.shops.grid(row=3, column=0, sticky="nsew")
        self.shops.tree.bind("<<TreeviewSelect>>", self._selected)

        bottom = ctk.CTkFrame(self, fg_color="transparent")
        bottom.grid(row=4, column=0, sticky="ew", pady=(8, 0))
        bottom.grid_columnconfigure(1, weight=1)
        self.panel = PaymentPanel(bottom, "Receive payment (applied to the oldest bills first)", "Receive Payment",
                                  self._save)
        self.panel.grid(row=0, column=0, sticky="nw")
        right = ctk.CTkFrame(bottom)
        right.grid(row=0, column=1, sticky="nsew", padx=(10, 0))
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(1, weight=1)
        self.view = ctk.CTkSegmentedButton(right, values=["Unpaid Bills", "Payment History"],
                                           command=lambda _: self._show_detail(), selected_color=NAVY,
                                           selected_hover_color=NAVY_HOVER)
        self.view.set("Unpaid Bills")
        self.view.grid(row=0, column=0, sticky="w", padx=8, pady=(10, 4))
        self.detail = Table(right, [("a", "Bill / Receipt", 95, "center"), ("b", "Date", 88, "center"),
                                    ("c", "Amount / Method", 150, "w"), ("d", "Paid / Amount", 95, "e"),
                                    ("e", "Due / Status", 95, "e")])
        self.detail.grid(row=1, column=0, sticky="nsew", padx=6, pady=(0, 6))
        self.detail.tree.configure(height=4)

    def refresh(self):
        routes = {r["name"]: r["id"] for r in db.get_routes()}
        cur = self.route.get()
        self.route.configure(values=[ALL] + list(routes))
        self.route.set(cur if cur in routes else ALL)
        everything = fd.get_shop_dues()
        self.cards["due"].configure(text=money(sum(s["due"] for s in everything)))
        self.cards["shops"].configure(text=str(sum(1 for s in everything if s["due"] > fd.EPS)))
        self.cards["pending"].configure(text=money(sum(s["pending"] for s in everything)))
        olds = [s["oldest_due"] for s in everything if s["oldest_due"]]
        self.cards["oldest"].configure(text=min(olds) if olds else "—")
        rows = fd.get_shop_dues(routes.get(self.route.get()), self.search.get().strip(), bool(self.owing.get()))
        self._rows = {str(s["shop_id"]): s for s in rows}
        sel = self.shops.selected()
        self.shops.load([(s["shop_code"], s["shop"], s["route"], s["bills"], money(s["amount"]), money(s["paid"]),
                          money(s["pending"]), money(s["due"]), s["oldest_due"] or "—") for s in rows],
                        iid_key=lambda n: str(rows[n]["shop_id"]),
                        tag_fn=lambda n: "alert" if rows[n]["due"] > fd.EPS else None)
        if sel and self.shops.tree.exists(sel):
            self.shops.tree.selection_set(sel)
            self._selected()
        else:
            self.panel.set_target(None, 0)
            self.detail.load([])

    def _selected(self, _e=None):
        sid = self.shops.selected()
        if not sid:
            return
        s = self._rows[sid]
        if s["due"] > fd.EPS:
            self.panel.set_target(f'{s["shop"]} ({s["route"]})   —   Due Rs. {money(s["due"])}', s["due"])
        else:
            self.panel.set_target(None, 0)
            self.panel.target_label.configure(text=f'{s["shop"]} — nothing due ✓', text_color=OK_GREEN)
        self._show_detail()

    def _show_detail(self):
        sid = self.shops.selected()
        if not sid:
            self.detail.load([])
            return
        if self.view.get() == "Unpaid Bills":
            rows = fd.get_bills(shop_id=int(sid), status="Due")
            self.detail.load([(b["bill_no"], b["order_date"], money(b["amount"]), money(b["paid"]), money(b["due"]))
                              for b in rows], iid_key=lambda n: n)
        else:
            rows = fd.get_shop_receipts(shop_id=int(sid))
            self.detail.load([(r["receipt_no"], r["receipt_date"],
                               "Cash" if r["method"] == "CASH" else f'Cheque {r["cheque_no"]} ({r["bank"]})',
                               money(r["amount"]),
                               "Bounced" if r["status"] == "BOUNCED" else (r["cheque_status"] or "OK").title())
                              for r in rows], iid_key=lambda n: n,
                             tag_fn=lambda n: "alert" if rows[n]["status"] == "BOUNCED" else None)

    def _save(self, cash, cheques, day, notes):
        sid = self.shops.selected()
        if not sid:
            return False
        s = self._rows[sid]
        total = cash + sum(c["amount"] for c in cheques)
        if not messagebox.askyesno("Receive Payment", f'{s["shop"]}\n\nReceive Rs. {money(total)} '
                                                      f'(cash Rs. {money(cash)}, {len(cheques)} cheque(s))?\n'
                                                      "It will be applied to the oldest unpaid bills first.",
                                   parent=self):
            return False
        try:
            res = fd.receive_from_shop(int(sid), day, cash, cheques, notes)
        except db.ValidationError as e:
            messagebox.showwarning("Receive Payment", str(e), parent=self)
            return False
        messagebox.showinfo("Receive Payment", f'Received ✓  {", ".join(res["receipts"])}\n'
                                               f'Due remaining: Rs. {money(res["due"])}', parent=self)
        self.app.data_changed()
        return True


# =========================================================================== #
# Staff Loan Cash Flows (from Staff & Payroll › Employee Loans) — balance-sheet money, never P&L
# =========================================================================== #
class StaffLoanFlowsView(ctk.CTkFrame):
    def __init__(self, master, app):
        super().__init__(master, fg_color="transparent")
        self.app = app
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)
        ctk.CTkLabel(self, text="Staff Loan Cash Flows", font=title_font()).grid(row=0, column=0, sticky="w")
        cards, self.cards = _cards(self, [("out", "Loans Disbursed (Rs.)"), ("in", "Direct Repayments (Rs.)"),
                                          ("net", "Net Staff Loan Outflow (Rs.)"), ("count", "Movements")])
        cards.grid(row=1, column=0, sticky="ew", pady=(8, 8))
        ctk.CTkLabel(self, text="Recorded automatically by Staff & Payroll › Employee Loans: a new loan = Staff Loan "
                                "Disbursement (cash / bank outflow); an extra repayment = Staff Loan Cash/Bank Inflow. "
                                "They reduce / add to cash or bank only — never operating expenses or income. "
                                "Installments deducted in payroll are shown in Staff & Payroll.",
                     text_color="gray", anchor="w", justify="left", wraplength=1100).grid(row=2, column=0,
                                                                                          sticky="ew", pady=(0, 6))
        self.table = Table(self, [("no", "Flow No.", 85, "center"), ("date", "Date", 90, "center"),
                                  ("kind", "Type", 260, "w"), ("emp", "Employee", 170, "w"),
                                  ("ref", "Loan ID / Repayment", 150, "w"), ("how", "Payment Method", 190, "w"),
                                  ("out", "Out (Rs.)", 110, "e"), ("in", "In (Rs.)", 110, "e"),
                                  ("st", "Status", 110, "center")])
        self.table.grid(row=3, column=0, sticky="nsew")

    def refresh(self):
        rows = list(reversed(fd.get_cash_flows()))
        ok = [r for r in rows if r["status"] == "OK"]
        o = sum(r["amount"] for r in ok if r["direction"] == "OUT")
        i = sum(r["amount"] for r in ok if r["direction"] == "IN")
        self.cards["out"].configure(text=money(o))
        self.cards["in"].configure(text=money(i))
        self.cards["net"].configure(text=money(o - i))
        self.cards["count"].configure(text=str(len(ok)))
        self.table.load([(r["flow_no"], r["flow_date"], r["kind_label"], r["party"], r["reference"], r["method_label"],
                          money(r["amount"]) if r["direction"] == "OUT" else "",
                          money(r["amount"]) if r["direction"] == "IN" else "",
                          "Bounced cheque" if r["status"] == "BOUNCED" else "OK") for r in rows],
                        iid_key=lambda n: str(rows[n]["id"]),
                        tag_fn=lambda n: "alert" if rows[n]["status"] == "BOUNCED" else None)


# =========================================================================== #
# Cheque Tracker (incoming or outgoing)
# =========================================================================== #
class ChequeTrackerView(ctk.CTkFrame):
    def __init__(self, master, app, direction):
        super().__init__(master, fg_color="transparent")
        self.app = app
        self.direction = direction
        incoming = direction == "IN"
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)
        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew")
        ctk.CTkLabel(head, text="Cheque Tracker — " + ("Incoming (from shops)" if incoming else
                                                        "Outgoing (to suppliers)"), font=title_font()).pack(side="left")
        self.clock = ctk.CTkLabel(head, text="", text_color="gray")
        self.clock.pack(side="right")
        cards, self.cards = _cards(self, [
            ("pending", "Pending Cheques (Rs.)"), ("today", "Due Today (Rs.)"), ("overdue", "Overdue (Rs.)"),
            ("week", "Due in Next 7 Days (Rs.)")])
        cards.grid(row=1, column=0, sticky="ew", pady=(8, 8))
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=2, column=0, sticky="ew", pady=(0, 6))
        self.status = ctk.CTkSegmentedButton(bar, values=["Pending", "Cleared", "Bounced", "All"],
                                             command=lambda _: self.refresh(), selected_color=NAVY,
                                             selected_hover_color=NAVY_HOVER)
        self.status.set("Pending")
        self.status.pack(side="left")
        self.search = ctk.CTkEntry(bar, placeholder_text="Search cheque no., " +
                                   ("shop…" if incoming else "supplier…"), width=200)
        self.search.pack(side="left", padx=10)
        self.bank_filter = BankSelect(bar, width=190, with_all="All banks", command=lambda _: self.refresh())
        self.bank_filter.pack(side="left")
        self.search.bind("<KeyRelease>", lambda e: self.refresh())
        ctk.CTkButton(bar, text="Bounced…", width=100, fg_color=DANGER, hover_color=DANGER_HOVER,
                      command=self._bounce).pack(side="right")
        ctk.CTkButton(bar, text="Mark as Cleared / Finalized", width=200, fg_color=OK_GREEN, hover_color="#1B5E20",
                      command=self._clear).pack(side="right", padx=8)

        self.table = Table(self, [
            ("no", "Cheque No.", 92, "w"), ("bank", "Bank", 95, "w"), ("date", "Cheque Date", 98, "center"),
            ("left", "Countdown", 125, "center"), ("amt", "Amount (Rs.)", 112, "e"),
            ("party", "From Shop" if incoming else "To Supplier", 135, "w"),
            ("for", "Bills" if incoming else "GRNs", 125, "w"), ("ref", "Receipt" if incoming else "Payment", 98, "center"),
            ("st", "Status", 150, "w")])
        self.table.grid(row=3, column=0, sticky="nsew")
        tv = self.table.tree
        tv.tag_configure("today", background="#FFE9B3", foreground="#7A4A00")
        tv.tag_configure("overdue", background="#F8D3D0", foreground="#8E1A14")
        tv.tag_configure("soon", foreground=WARN)
        tv.tag_configure("cleared", foreground=OK_GREEN)
        tv.tag_configure("bounced", foreground=BAD)
        ctk.CTkLabel(self, text=("Bounced: the cheque's amount is added back to the shop's Due balance and its bills."
                                 if incoming else
                                 "Bounced: the payment is reversed and the amount goes back onto the supplier's "
                                 "Payable Due."), text_color="gray", anchor="w").grid(row=4, column=0, sticky="ew",
                                                                                       pady=(6, 0))
        self._tick_job = None

    def refresh(self):
        s = fd.cheque_summary(self.direction)
        self.cards["pending"].configure(text=f'{money(s["pending"])}  ({s["pending_count"]})')
        self.cards["today"].configure(text=money(s["today"]), text_color=WARN if s["today"] else ("gray10", "gray90"))
        self.cards["overdue"].configure(text=money(s["overdue"]), text_color=BAD if s["overdue"] else ("gray10", "gray90"))
        self.cards["week"].configure(text=money(s["week"]))
        rows = fd.get_cheques(self.direction, self.status.get(), self.search.get().strip())
        bank = self.bank_filter.get_bank()
        if bank:
            code = next((b["short_code"] for b in db.get_banks() if b["bank_name"] == bank), "")
            keys = {bank.lower()} | ({code.lower()} if code else set())
            rows = [r for r in rows if (r["bank"] or "").strip().lower() in keys]
        self._rows = {str(r["id"]): r for r in rows}
        sel = self.table.selected()

        def tag(r):
            if r["status"] == "CLEARED":
                return "cleared"
            if r["status"] == "BOUNCED":
                return "bounced"
            if r["days_left"] == 0:
                return "today"
            if r["days_left"] < 0:
                return "overdue"
            return "soon" if r["days_left"] <= 3 else None

        self.table.load([(r["cheque_no"], r["bank"], r["cheque_date"], _countdown(r["days_left"], r["status"]),
                          money(r["amount"]), r["party"] or "", r["for"] or "", r["ref_no"] or "",
                          r["status"].title() + (f' {r["status_date"]}' if r["status_date"] else "") +
                          (f' — {r["status_note"]}' if r["status_note"] else "")) for r in rows],
                        iid_key=lambda n: str(rows[n]["id"]), tag_fn=lambda n: tag(rows[n]))
        if sel and self.table.tree.exists(sel):
            self.table.tree.selection_set(sel)
        self.clock.configure(text=f"Today {date.today().isoformat()} · updates every minute")
        self._schedule()

    def _schedule(self):
        # live countdown: recalculate every minute while this window is open
        if self._tick_job:
            self.after_cancel(self._tick_job)
        self._tick_job = self.after(60_000, self._tick)

    def _tick(self):
        self._tick_job = None
        if self.winfo_exists() and self.winfo_ismapped():
            self.refresh()
        else:
            self._schedule()

    def _selected_row(self):
        cid = self.table.selected()
        if not cid:
            messagebox.showinfo("Cheque", "Select a cheque first.", parent=self)
            return None
        return self._rows[cid]

    def _clear(self):
        r = self._selected_row()
        if not r:
            return
        if not messagebox.askyesno("Cheque", f'Mark cheque {r["cheque_no"]} ({r["bank"]}) for Rs. {money(r["amount"])} '
                                             "as CLEARED / finalized?", parent=self):
            return
        try:
            fd.clear_cheque(r["id"])
        except db.ValidationError as e:
            messagebox.showwarning("Cheque", str(e), parent=self)
            return
        self.app.data_changed()

    def _bounce(self):
        r = self._selected_row()
        if not r:
            return
        effect = ("added back to the shop's Due balance" if self.direction == "IN"
                  else "put back on the supplier's Payable Due")
        if not messagebox.askyesno("Cheque Bounced", f'Mark cheque {r["cheque_no"]} ({r["bank"]}) for '
                                                     f'Rs. {money(r["amount"])} as BOUNCED?\n\n'
                                                     f"Rs. {money(r['amount'])} will be {effect}.",
                                   icon="warning", parent=self):
            return
        dlg = ctk.CTkInputDialog(text="Reason (optional), e.g. insufficient funds:", title="Cheque Bounced")
        note = dlg.get_input() or ""
        try:
            fd.bounce_cheque(r["id"], note)
        except db.ValidationError as e:
            messagebox.showwarning("Cheque", str(e), parent=self)
            return
        self.app.data_changed()


# =========================================================================== #
# 2  Supplier GRNs
# =========================================================================== #
class SupplierGRNView(ctk.CTkFrame):
    def __init__(self, master, app):
        super().__init__(master, fg_color="transparent")
        self.app = app
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)
        ctk.CTkLabel(self, text="Supplier GRNs (Inward Invoices)", font=title_font()).grid(row=0, column=0, sticky="w")
        cards, self.cards = _cards(self, [("total", "Total Purchases (Rs.)"), ("paid", "Paid (Rs.)"),
                                          ("pending", "Our Cheques to Clear (Rs.)"), ("due", "Total Payable Due (Rs.)")])
        cards.grid(row=1, column=0, sticky="ew", pady=(8, 8))
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=2, column=0, sticky="ew", pady=(0, 6))
        self.status = ctk.CTkSegmentedButton(bar, values=["Unpaid", "Paid", "All"], command=lambda _: self.refresh(),
                                             selected_color=NAVY, selected_hover_color=NAVY_HOVER)
        self.status.set("Unpaid")
        self.status.pack(side="left")
        self.supplier = SearchSelect(bar, values=[ALL], width=170, command=lambda _: self.refresh())
        self.supplier.pack(side="left", padx=10)
        self.search = ctk.CTkEntry(bar, placeholder_text="Search GRN / supplier invoice…", width=210)
        self.search.pack(side="left")
        self.search.bind("<KeyRelease>", lambda e: self.refresh())
        self.count = ctk.CTkLabel(bar, text="", text_color="gray")
        self.count.pack(side="right")
        self.table = Table(self, [
            ("date", "Date", 92, "center"), ("grn", "GRN No.", 95, "center"), ("sup", "Supplier", 160, "w"),
            ("inv", "Supplier Inv.", 100, "w"), ("tot", "Invoice Total", 120, "e"), ("cash", "Cash Paid", 105, "e"),
            ("chq", "Cheques", 105, "e"), ("due", "Payable Due", 115, "e"), ("st", "Status", 85, "center")])
        self.table.grid(row=3, column=0, sticky="nsew")
        self.table.tree.tag_configure("paid", foreground=OK_GREEN)
        self.table.tree.bind("<<TreeviewSelect>>", self._selected)
        bottom = ctk.CTkFrame(self, fg_color="transparent")
        bottom.grid(row=4, column=0, sticky="ew", pady=(8, 0))
        bottom.grid_columnconfigure(1, weight=1)
        self.panel = PaymentPanel(bottom, "Pay selected GRN", "Pay this GRN", self._save, due_word="Payable Due left",
                                  direction="OUT")
        self.panel.grid(row=0, column=0, sticky="nw")
        hist = ctk.CTkFrame(bottom)
        hist.grid(row=0, column=1, sticky="nsew", padx=(10, 0))
        hist.grid_columnconfigure(0, weight=1)
        hist.grid_rowconfigure(1, weight=1)
        ctk.CTkLabel(hist, text="Payments on this GRN", font=section_font(), anchor="w").grid(
            row=0, column=0, sticky="ew", padx=10, pady=(10, 4))
        self.hist = Table(hist, [("no", "Payment", 85, "center"), ("date", "Date", 88, "center"),
                                 ("m", "Method", 140, "w"), ("amt", "Amount", 95, "e"), ("st", "Status", 75, "center")])
        self.hist.grid(row=1, column=0, sticky="nsew", padx=6, pady=(0, 6))
        self.hist.tree.configure(height=4)

    def refresh(self):
        sups = {s["name"]: s["id"] for s in db.get_suppliers_simple()}
        cur = self.supplier.get()
        self.supplier.configure(values=[ALL] + list(sups))
        self.supplier.set(cur if cur in sups else ALL)
        allg = fd.get_grns()
        self.cards["total"].configure(text=money(sum(g["total_amount"] for g in allg)))
        self.cards["paid"].configure(text=money(sum(g["paid"] for g in allg)))
        self.cards["pending"].configure(text=money(fd.cheque_summary("OUT")["pending"]))
        self.cards["due"].configure(text=money(sum(g["due"] for g in allg)))
        st = self.status.get()
        rows = fd.get_grns(supplier_id=sups.get(self.supplier.get()), status=None if st == "All" else st,
                           search=self.search.get().strip())
        self._grns = {str(g["id"]): g for g in rows}
        sel = self.table.selected()
        self.table.load([(g["invoice_date"], g["grn_no"], g["supplier"], g["supplier_invoice_no"],
                          money(g["total_amount"]), money(g["paid_cash"]), money(g["paid_cheque"]), money(g["due"]),
                          g["fin_status"]) for g in rows], iid_key=lambda n: str(rows[n]["id"]),
                        tag_fn=lambda n: "paid" if rows[n]["due"] <= fd.EPS else None)
        self.count.configure(text=f"{len(rows)} GRN(s)")
        if sel and self.table.tree.exists(sel):
            self.table.tree.selection_set(sel)
        else:
            self.panel.set_target(None, 0)
            self.hist.load([])

    def _selected(self, _e=None):
        gid = self.table.selected()
        if not gid:
            return
        g = self._grns[gid]
        if g["due"] > fd.EPS:
            self.panel.set_target(f'{g["grn_no"]} · {g["supplier"]} · {g["invoice_date"]}   —   Payable '
                                  f'Rs. {money(g["due"])}', g["due"])
        else:
            self.panel.set_target(None, 0)
            self.panel.target_label.configure(text=f'{g["grn_no"]} — fully paid ✓', text_color=OK_GREEN)
        self.hist.load([(p["payment_no"], p["payment_date"],
                         "Cash" if p["method"] == "CASH" else f'Cheque {p["cheque_no"]} ({p["bank"]})',
                         money(p["amount"]),
                         "Bounced" if p["status"] == "BOUNCED" else (p["cheque_status"] or "OK").title())
                        for p in fd.get_supplier_payments(invoice_id=int(gid))], iid_key=lambda n: n)

    def _save(self, cash, cheques, day, notes):
        gid = self.table.selected()
        if not gid:
            return False
        g = self._grns[gid]
        total = cash + sum(c["amount"] for c in cheques)
        if not messagebox.askyesno("Pay Supplier", f'{g["grn_no"]} · {g["supplier"]}\n\nPay Rs. {money(total)} '
                                                   f'(cash Rs. {money(cash)}, {len(cheques)} cheque(s))?\n'
                                                   f'Payable Due left: Rs. {money(g["due"] - total)}', parent=self):
            return False
        try:
            res = fd.pay_supplier(g["supplier_id"], day, cash, cheques, notes, invoice_id=int(gid))
        except db.ValidationError as e:
            messagebox.showwarning("Pay Supplier", str(e), parent=self)
            return False
        messagebox.showinfo("Pay Supplier", f'Paid ✓  {", ".join(res["payments"])}\n'
                                            f'Payable Due left on {g["grn_no"]}: Rs. {money(res["due"])}', parent=self)
        self.app.data_changed()
        return True


# =========================================================================== #
# 2  Supplier Payables
# =========================================================================== #
class SupplierPayablesView(ctk.CTkFrame):
    def __init__(self, master, app):
        super().__init__(master, fg_color="transparent")
        self.app = app
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)
        ctk.CTkLabel(self, text="Supplier Payables", font=title_font()).grid(row=0, column=0, sticky="w")
        cards, self.cards = _cards(self, [("due", "Total Payable Due (Rs.)"), ("sups", "Suppliers Owed"),
                                          ("pending", "Our Cheques to Clear (Rs.)"), ("oldest", "Oldest Unpaid GRN")])
        cards.grid(row=1, column=0, sticky="ew", pady=(8, 8))
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=2, column=0, sticky="ew", pady=(0, 6))
        self.search = ctk.CTkEntry(bar, placeholder_text="Search supplier…", width=220)
        self.search.pack(side="left")
        self.search.bind("<KeyRelease>", lambda e: self.refresh())
        self.owing = ctk.CTkCheckBox(bar, text="Only suppliers we owe", command=self.refresh, fg_color=NAVY,
                                     hover_color=NAVY_HOVER)
        self.owing.select()
        self.owing.pack(side="left", padx=10)
        self.table = Table(self, [
            ("sup", "Supplier", 200, "w"), ("grns", "GRNs", 60, "center"), ("tot", "Total Purchases", 130, "e"),
            ("paid", "Paid", 120, "e"), ("pend", "Our Cheques Pending", 150, "e"), ("due", "Payable Due", 130, "e"),
            ("old", "Oldest Unpaid", 100, "center")])
        self.table.grid(row=3, column=0, sticky="nsew")
        self.table.tree.bind("<<TreeviewSelect>>", self._selected)
        bottom = ctk.CTkFrame(self, fg_color="transparent")
        bottom.grid(row=4, column=0, sticky="ew", pady=(8, 0))
        bottom.grid_columnconfigure(1, weight=1)
        self.panel = PaymentPanel(bottom, "Pay supplier (oldest GRNs first)", "Pay Supplier", self._save,
                                  due_word="Payable Due left", direction="OUT")
        self.panel.grid(row=0, column=0, sticky="nw")
        right = ctk.CTkFrame(bottom)
        right.grid(row=0, column=1, sticky="nsew", padx=(10, 0))
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(1, weight=1)
        self.view = ctk.CTkSegmentedButton(right, values=["Unpaid GRNs", "Payment History"],
                                           command=lambda _: self._show_detail(), selected_color=NAVY,
                                           selected_hover_color=NAVY_HOVER)
        self.view.set("Unpaid GRNs")
        self.view.grid(row=0, column=0, sticky="w", padx=8, pady=(10, 4))
        self.detail = Table(right, [("a", "GRN / Payment", 95, "center"), ("b", "Date", 88, "center"),
                                    ("c", "Total / Method", 150, "w"), ("d", "Paid / Amount", 95, "e"),
                                    ("e", "Due / Status", 95, "e")])
        self.detail.grid(row=1, column=0, sticky="nsew", padx=6, pady=(0, 6))
        self.detail.tree.configure(height=4)

    def refresh(self):
        everything = fd.get_supplier_payables()
        self.cards["due"].configure(text=money(sum(s["due"] for s in everything)))
        self.cards["sups"].configure(text=str(sum(1 for s in everything if s["due"] > fd.EPS)))
        self.cards["pending"].configure(text=money(sum(s["pending"] for s in everything)))
        olds = [s["oldest_due"] for s in everything if s["oldest_due"]]
        self.cards["oldest"].configure(text=min(olds) if olds else "—")
        rows = fd.get_supplier_payables(self.search.get().strip(), bool(self.owing.get()))
        self._rows = {str(s["supplier_id"]): s for s in rows}
        sel = self.table.selected()
        self.table.load([(s["supplier"], s["grns"], money(s["total"]), money(s["paid"]), money(s["pending"]),
                          money(s["due"]), s["oldest_due"] or "—") for s in rows],
                        iid_key=lambda n: str(rows[n]["supplier_id"]),
                        tag_fn=lambda n: "alert" if rows[n]["due"] > fd.EPS else None)
        if sel and self.table.tree.exists(sel):
            self.table.tree.selection_set(sel)
            self._selected()
        else:
            self.panel.set_target(None, 0)
            self.detail.load([])

    def _selected(self, _e=None):
        sid = self.table.selected()
        if not sid:
            return
        s = self._rows[sid]
        if s["due"] > fd.EPS:
            self.panel.set_target(f'{s["supplier"]}   —   Payable Due Rs. {money(s["due"])}', s["due"])
        else:
            self.panel.set_target(None, 0)
            self.panel.target_label.configure(text=f'{s["supplier"]} — nothing owed ✓', text_color=OK_GREEN)
        self._show_detail()

    def _show_detail(self):
        sid = self.table.selected()
        if not sid:
            self.detail.load([])
            return
        if self.view.get() == "Unpaid GRNs":
            rows = fd.get_grns(supplier_id=int(sid), status="Unpaid")
            self.detail.load([(g["grn_no"], g["invoice_date"], money(g["total_amount"]), money(g["paid"]),
                               money(g["due"])) for g in rows], iid_key=lambda n: n)
        else:
            rows = fd.get_supplier_payments(supplier_id=int(sid))
            self.detail.load([(p["payment_no"], p["payment_date"],
                               "Cash" if p["method"] == "CASH" else f'Cheque {p["cheque_no"]} ({p["bank"]})',
                               money(p["amount"]),
                               "Bounced" if p["status"] == "BOUNCED" else (p["cheque_status"] or "OK").title())
                              for p in rows], iid_key=lambda n: n,
                             tag_fn=lambda n: "alert" if rows[n]["status"] == "BOUNCED" else None)

    def _save(self, cash, cheques, day, notes):
        sid = self.table.selected()
        if not sid:
            return False
        s = self._rows[sid]
        total = cash + sum(c["amount"] for c in cheques)
        if not messagebox.askyesno("Pay Supplier", f'{s["supplier"]}\n\nPay Rs. {money(total)} '
                                                   f'(cash Rs. {money(cash)}, {len(cheques)} cheque(s))?\n'
                                                   "It will be applied to the oldest unpaid GRNs first.", parent=self):
            return False
        try:
            res = fd.pay_supplier(int(sid), day, cash, cheques, notes)
        except db.ValidationError as e:
            messagebox.showwarning("Pay Supplier", str(e), parent=self)
            return False
        messagebox.showinfo("Pay Supplier", f'Paid ✓  {", ".join(res["payments"])}\n'
                                            f'Payable Due left: Rs. {money(res["due"])}', parent=self)
        self.app.data_changed()
        return True


# =========================================================================== #
class ComingSoonView(ctk.CTkFrame):
    def __init__(self, master, title, text):
        super().__init__(master, fg_color="transparent")
        ctk.CTkLabel(self, text=title, font=title_font()).pack(anchor="w")
        box = ctk.CTkFrame(self)
        box.pack(fill="x", pady=20)
        ctk.CTkLabel(box, text=text, justify="left", wraplength=700, text_color="gray",
                     font=ctk.CTkFont(size=14)).pack(anchor="w", padx=20, pady=20)

    def refresh(self):
        pass


# =========================================================================== #
# 1B  Operating Expenses
# =========================================================================== #
def _month_range(d):
    from calendar import monthrange
    return d.replace(day=1).isoformat(), d.replace(day=monthrange(d.year, d.month)[1]).isoformat()


class ChequeFields(ctk.CTkFrame):
    """Cheque No / Bank / Cheque Date — enabled only when the method is Cheque."""

    def __init__(self, master):
        super().__init__(master, fg_color="transparent")
        for i, t in enumerate(["Cheque No. *", "Bank *", "Cheque Date *"]):
            ctk.CTkLabel(self, text=t, height=18).grid(row=0, column=i, sticky="w", padx=(0, 6))
        self.no = add_input_rule(ctk.CTkEntry(self, width=100, placeholder_text="6 digits"), "cheque")
        self.no.grid(row=1, column=0, padx=(0, 6))
        self.bank = BankSelect(self, width=170)
        self.bank.grid(row=1, column=1, padx=(0, 6))
        self.date = DateEntry(self, width=96)
        self.date.set(date.today().isoformat())
        self.date.grid(row=1, column=2)
        self.set_enabled(False)

    def set_enabled(self, on):
        for e in (self.no, self.bank):
            e.configure(state="normal" if on else "disabled")
        self.date.configure_state(on)

    def fields(self):
        return {"cheque_no": self.no, "bank": self.bank, "cheque_date": self.date}

    def value(self):
        return {"cheque_no": self.no.get().strip(), "bank": self.bank.get_bank(), "cheque_date": self.date.get(),
                "amount": 1}

    def clear(self):
        st = self.no.cget("state")
        for e in (self.no, self.bank):
            e.configure(state="normal")
        self.no.delete(0, "end")
        self.bank.reset()
        for e in (self.no, self.bank):
            e.configure(state=st)


class ExpensesView(ctk.CTkFrame):
    def __init__(self, master, app):
        super().__init__(master, fg_color="transparent")
        self.app = app
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(2, weight=1)
        ctk.CTkLabel(self, text="Operating Expenses", font=title_font()).grid(row=0, column=0, columnspan=2, sticky="w")
        cards, self.cards = _cards(self, [("session", "Active Session Expenses (Rs.)"),
                                          ("overhead", "Monthly Overheads This Month (Rs.)"),
                                          ("top", "Biggest Category This Month"), ("count", "Entries This Month")])
        cards.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(8, 10))

        # ---- add expense form ----
        form = ctk.CTkFrame(self, width=380)
        form.grid(row=2, column=0, sticky="nsw", padx=(0, 12))
        ctk.CTkLabel(form, text="Add Expense", font=section_font()).pack(anchor="w", padx=14, pady=(10, 4))
        drow = ctk.CTkFrame(form, fg_color="transparent")
        drow.pack(anchor="w", padx=14, pady=(0, 4))
        ctk.CTkLabel(drow, text="Date", height=18).grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(drow, text="Amount (Rs.) *", height=18).grid(row=0, column=1, sticky="w", padx=(12, 0))
        self.date = DateEntry(drow)
        self.date.set(date.today().isoformat())
        self.date.grid(row=1, column=0, sticky="w")
        self.amount = add_input_rule(ctk.CTkEntry(drow, width=150, placeholder_text="0.00"), "money")
        self.amount.grid(row=1, column=1, sticky="w", padx=(12, 0))
        ctk.CTkLabel(form, text="Category *").pack(anchor="w", padx=14)
        crow = ctk.CTkFrame(form, fg_color="transparent")
        crow.pack(anchor="w", padx=14, pady=(0, 4))
        self.category = SearchSelect(crow, values=["—"], width=220)
        self.category.pack(side="left")
        ctk.CTkButton(crow, text="+ New", width=60, fg_color=NAVY, hover_color=NAVY_HOVER,
                      command=self._new_category).pack(side="left", padx=(6, 0))
        ctk.CTkButton(crow, text="✕", width=30, fg_color=DANGER, hover_color=DANGER_HOVER,
                      command=self._delete_category).pack(side="left", padx=(4, 0))
        ctk.CTkLabel(form, text="Allocation Type *", font=ctk.CTkFont(weight="bold")).pack(anchor="w", padx=14)
        self.alloc = tk.StringVar(value="")
        abox = ctk.CTkFrame(form, fg_color=("#EEF2F7", "#2A2F36"), corner_radius=8)
        abox.pack(fill="x", padx=14, pady=(2, 4))
        for code, label, hint in (("SESSION", "Current Session Expense", "van fuel, route meals … → this session's profit"),
                                  ("MONTHLY", "Monthly Overhead Expense", "electricity, water, rent … → month only")):
            ctk.CTkRadioButton(abox, text=label, variable=self.alloc, value=code, command=self._alloc_changed,
                               fg_color=NAVY, hover_color=NAVY_HOVER).pack(anchor="w", padx=10, pady=(6, 0))
            ctk.CTkLabel(abox, text=hint, text_color="gray", height=16,
                         font=ctk.CTkFont(size=11)).pack(anchor="w", padx=38)
        mrow = ctk.CTkFrame(abox, fg_color="transparent")
        mrow.pack(anchor="w", padx=10, pady=(2, 6))
        self.alloc_info = ctk.CTkLabel(mrow, text="Choose one ↑", text_color=WARN, anchor="w")
        self.alloc_info.pack(side="left")
        self.month = ctk.CTkEntry(mrow, width=90, placeholder_text="MM-YYYY")
        ctk.CTkLabel(form, text="Payment Method *").pack(anchor="w", padx=14)
        self.method = SearchSelect(form, values=list(fd.PAY_METHODS), width=180, command=self._method_changed)
        self.method.pack(anchor="w", padx=14, pady=(0, 4))
        self.route_slot = ctk.CTkFrame(form, fg_color="transparent", height=1)
        self.route_slot.pack(anchor="w", padx=14)
        self.route_box = ctk.CTkFrame(self.route_slot, fg_color="transparent")
        ctk.CTkLabel(self.route_box, text="Paid from which route's cash? (reduces that route's cash hand-over)",
                     text_color="gray", font=ctk.CTkFont(size=11)).pack(anchor="w")
        self.route_pick = SearchSelect(self.route_box, values=["—"], width=220)
        self.route_pick.pack(anchor="w", pady=(0, 4))
        self._route_ids = {}
        self.cheque_slot = ctk.CTkFrame(form, fg_color="transparent", height=1)
        self.cheque_slot.pack(anchor="w", padx=14)
        self.cheque = ChequeFields(self.cheque_slot)      # shown only for Cheque
        ctk.CTkLabel(form, text="Notes").pack(anchor="w", padx=14)
        self.notes = ctk.CTkEntry(form, width=330, placeholder_text="e.g. CEB bill for October")
        self.notes.pack(anchor="w", padx=14, pady=(0, 8))
        ctk.CTkButton(form, text="Save Expense", height=36, fg_color=BRAND, hover_color=BRAND_HOVER,
                      font=ctk.CTkFont(weight="bold"), command=self._save).pack(fill="x", padx=14, pady=(0, 12))

        # ---- list ----
        right = ctk.CTkFrame(self, fg_color="transparent")
        right.grid(row=2, column=1, sticky="nsew")
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(1, weight=1)
        bar = ctk.CTkFrame(right, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self.period = ctk.CTkSegmentedButton(bar, values=["This Session", "This Month", "Last Month", "All"],
                                             command=lambda _: self.refresh(), selected_color=NAVY,
                                             selected_hover_color=NAVY_HOVER)
        self.period.set("This Month")
        self.period.pack(side="left")
        self.filter = SearchSelect(bar, values=[ALL], width=170, command=lambda _: self.refresh())
        self.filter.pack(side="left", padx=(10, 6))
        self.alloc_filter = ctk.CTkOptionMenu(bar, values=["All types", "Session", "Overhead"], width=110,
                                              command=lambda _: self.refresh(), fg_color=NAVY,
                                              button_color=NAVY_HOVER, button_hover_color=NAVY_DARK)
        self.alloc_filter.pack(side="left")
        self.table = Table(right, [
            ("date", "Date", 92, "center"), ("cat", "Category", 150, "w"), ("al", "Allocation", 135, "w"),
            ("amt", "Amount (Rs.)", 105, "e"), ("m", "Method", 120, "w"), ("notes", "Notes", 150, "w")])
        self.table.grid(row=1, column=0, sticky="nsew")
        low = ctk.CTkFrame(right, fg_color="transparent")
        low.grid(row=2, column=0, sticky="ew", pady=(6, 0))
        ctk.CTkButton(low, text="Delete Selected", width=120, fg_color=DANGER, hover_color=DANGER_HOVER,
                      command=self._delete).pack(side="left")
        self.total = ctk.CTkLabel(low, text="", font=ctk.CTkFont(size=15, weight="bold"), anchor="e")
        self.total.pack(side="right")

    def _cats(self):
        cats = fd.get_expense_categories()
        self._cat = {c["name"]: c["id"] for c in cats}
        return cats

    def refresh(self):
        cats = self._cats()
        cur = self.category.get()
        names = list(self._cat) or ["—"]
        self.category.configure(values=names)
        self.category.set(cur if cur in self._cat else names[0])
        fcur = self.filter.get()
        self.filter.configure(values=[ALL] + list(self._cat))
        self.filter.set(fcur if fcur in self._cat else ALL)
        t = date.today()
        m1, m2 = _month_range(t)
        month = fd.get_expenses(m1, m2)
        ses = db.get_active_session()
        self._session = ses
        ses_rows = fd.get_expenses(allocation="SESSION", session_id=ses["id"]) if ses else []
        self.cards["session"].configure(text=money(sum(e["amount"] for e in ses_rows)) if ses else "no session")
        self.cards["overhead"].configure(text=money(sum(e["amount"] for e in fd.get_expenses(months=[m1[:7]]))))
        by = {}
        for e in month:
            by[e["category"]] = by.get(e["category"], 0) + e["amount"]
        top = max(by.items(), key=lambda x: x[1]) if by else None
        self.cards["top"].configure(text=f"{top[0]}\nRs. {money(top[1])}" if top else "—", justify="left",
                                    font=ctk.CTkFont(size=13, weight="bold"))
        self.cards["count"].configure(text=str(len(month)))
        self._alloc_changed()
        p = self.period.get()
        sid = None
        if p == "This Session":
            d1 = d2 = None
            sid = ses["id"] if ses else -1
        elif p == "This Month":
            d1, d2 = m1, m2
        elif p == "Last Month":
            d1, d2 = _month_range(t.replace(day=1) - __import__("datetime").timedelta(days=1))
        else:
            d1 = d2 = None
        al = {"Session": "SESSION", "Overhead": "MONTHLY"}.get(self.alloc_filter.get())
        if sid:
            al = "SESSION"
        rows = fd.get_expenses(d1, d2, self._cat.get(self.filter.get()), allocation=al, session_id=sid)
        self._rows = {str(e["id"]): e for e in rows}
        self.table.load([(e["expense_date"], e["category"],
                          f'Session {e["session_no"]}' if e["allocation"] == "SESSION" else
                          f'Overhead {fd.month_label(e["period_month"])}', money(e["amount"]),
                          f'Cheque {e["cheque_no"]} ({e["bank"]})' if e["cheque_no"] else
                          fd.METHOD_LABEL.get(e["method"], e["method"]), e["notes"]) for e in rows],
                        iid_key=lambda n: str(rows[n]["id"]),
                        tag_fn=lambda n: None if rows[n]["allocation"] == "SESSION" else "over")
        self.table.tree.tag_configure("over", foreground="#5B4B8A")
        self.total.configure(text=f"{len(rows)} expense(s) · Total Rs. {money(sum(e['amount'] for e in rows))}")

    def _route_visible(self):
        show = self.alloc.get() == "SESSION" and self.method.get() == "Cash" and getattr(self, "_session", None)
        if show:
            ch = fd.session_route_choices(self._session["id"])
            self._route_ids = {n: i for i, n in ch}
            names = list(self._route_ids)
            cur = self.route_pick.get()
            self.route_pick.configure(values=names)
            if cur not in self._route_ids:
                self.route_pick.set(names[0] if len(names) == 1 else "")
            if not self.route_box.winfo_manager():
                self.route_box.pack(anchor="w")
        else:
            self.route_box.pack_forget()

    def _alloc_changed(self):
        self._route_visible()
        a = self.alloc.get()
        ses = getattr(self, "_session", None)
        if a == "SESSION":
            self.month.pack_forget()
            if ses:
                self.alloc_info.configure(text=f"→ charged to {ses['session_no']} (active)", text_color=OK_GREEN)
            else:
                self.alloc_info.configure(text="⚠ No active session — start one first", text_color=BAD)
        elif a == "MONTHLY":
            self.alloc_info.configure(text="→ overhead for month", text_color=("gray10", "gray90"))
            if not self.month.winfo_manager():
                self.month.pack(side="left", padx=(6, 0))
            if not self.month.get().strip():
                d = self.date.get()
                self.month.insert(0, f"{d[5:7]}-{d[:4]}" if len(d) >= 7 else date.today().strftime("%m-%Y"))
        else:
            self.month.pack_forget()
            self.alloc_info.configure(text="Choose one ↑ (required)", text_color=WARN)

    def _method_changed(self, v):
        self._route_visible()
        self.cheque.set_enabled(v == "Cheque")
        if v == "Cheque":
            self.cheque.pack(anchor="w", pady=(0, 4))
        else:
            self.cheque.pack_forget()

    def _new_category(self):
        name = ctk.CTkInputDialog(text="New expense category name:", title="Expense Category").get_input()
        if not name:
            return
        try:
            fd.add_expense_category(name)
        except db.ValidationError as e:
            messagebox.showwarning("Category", str(e), parent=self)
            return
        self.refresh()
        self.category.set(name.strip())

    def _delete_category(self):
        name = self.category.get()
        cid = self._cat.get(name)
        if not cid or not messagebox.askyesno("Category", f"Delete the category '{name}'?", parent=self):
            return
        try:
            fd.delete_expense_category(cid)
        except db.ValidationError as e:
            messagebox.showwarning("Category", str(e), parent=self)
            return
        self.refresh()

    def _save(self):
        method = self.method.get()
        try:
            alloc = self.alloc.get()
            if not alloc:
                raise db.ValidationError("Choose the Allocation Type:\n• Current Session Expense, or\n"
                                         "• Monthly Overhead Expense.")
            route_id = None
            if alloc == "SESSION" and method == "Cash":
                route_id = self._route_ids.get(self.route_pick.get())
                if len(self._route_ids) > 1 and not route_id:
                    raise db.ValidationError("Pick the route whose collected cash paid this expense —\n"
                                             "it is subtracted from that route's cash hand-over.")
            no = fd.add_expense(self.date.get(), self._cat.get(self.category.get()), self.amount.get(), method,
                                self.notes.get(), cheque=self.cheque.value() if method == "Cheque" else None,
                                allocation=alloc, period_month=self.month.get() if alloc == "MONTHLY" else None,
                                route_id=route_id)
        except db.ValidationError as e:
            show_invalid(self, "Expense", e, dict(self.cheque.fields(), date=self.date, amount=self.amount))
            return
        self.amount.delete(0, "end")
        self.notes.delete(0, "end")
        self.cheque.clear()
        where = (f"charged to {self._session['session_no']}" if alloc == "SESSION" and self._session else
                 f"monthly overhead for {self.month.get().strip()}")
        self.alloc.set("")                      # must be chosen again for the next expense
        self.month.delete(0, "end")
        self._alloc_changed()
        messagebox.showinfo("Expense", f"Saved as {no} ✓\n{where}", parent=self)
        self.app.data_changed()

    def _delete(self):
        sel = self.table.selected()
        if not sel:
            messagebox.showinfo("Delete", "Select an expense first.", parent=self)
            return
        e = self._rows[sel]
        if not messagebox.askyesno("Delete", f'Delete {e["expense_no"]} — {e["category"]} Rs. {money(e["amount"])}?',
                                   parent=self):
            return
        try:
            fd.delete_expense(e["id"])
        except db.ValidationError as err:
            messagebox.showwarning("Delete", str(err), parent=self)
            return
        self.app.data_changed()


# =========================================================================== #
# 1C  Bank Loans
# =========================================================================== #
class LoansView(ctk.CTkFrame):
    PRESETS = ["12", "24", "36", "48", "60", "Custom"]

    def __init__(self, master, app):
        super().__init__(master, fg_color="transparent")
        self.app = app
        self._calc_pen = 0.0
        self.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(self, text="Bank Loans", font=title_font()).grid(row=0, column=0, sticky="w")
        self.grid_rowconfigure(2, weight=0)      # loans list: compact
        self.grid_rowconfigure(4, weight=1)      # schedule / add-loan area gets the space
        cards, self.cards = _cards(self, [("active", "Active Loans"), ("principal", "Principal Borrowed (Rs.)"),
                                          ("remaining", "Remaining to Pay (Rs.)"), ("next", "Next Installment"),
                                          ("late", "Extra Paid: Late Penalties (Rs.)")])
        cards.grid(row=1, column=0, sticky="ew", pady=(8, 8))
        self.table = Table(self, [
            ("no", "Loan", 62, "center"), ("name", "Bank / Loan", 160, "w"), ("prin", "Principal", 110, "e"),
            ("inst", "Monthly", 95, "e"), ("months", "Months", 60, "center"), ("int", "Interest (Extra)", 115, "e"),
            ("paid", "Paid", 48, "center"), ("left", "Left", 48, "center"), ("bal", "Remaining", 115, "e"),
            ("next", "Next Due", 92, "center"), ("late", "Late Fees Paid", 110, "e"), ("st", "Status", 72, "center")])
        self.table.grid(row=2, column=0, sticky="nsew")
        self.table.tree.configure(height=4)
        self.table.tree.tag_configure("closed", foreground=OK_GREEN)
        self.table.tree.bind("<<TreeviewSelect>>", self._selected)

        sw = ctk.CTkFrame(self, fg_color="transparent")
        sw.grid(row=3, column=0, sticky="ew", pady=(8, 4))
        self.mode = ctk.CTkSegmentedButton(sw, values=["Selected Loan: Schedule & Pay", "Add New Loan"],
                                           command=self._switch, selected_color=NAVY, selected_hover_color=NAVY_HOVER)
        self.mode.pack(side="left")
        ctk.CTkButton(sw, text="Delete Loan", width=100, fg_color=DANGER, hover_color=DANGER_HOVER,
                      command=self._delete).pack(side="right")
        ctk.CTkButton(sw, text="Add / Mark Already Paid Installments", width=250, fg_color=NAVY,
                      hover_color=NAVY_HOVER, command=self._pre_system).pack(side="right", padx=8)
        ctk.CTkButton(sw, text="🗓 Recalculate / Fix Schedule Dates", width=230, fg_color=NAVY,
                      hover_color=NAVY_HOVER, command=self._reschedule).pack(side="right", padx=(0, 8))
        ctk.CTkButton(sw, text="⚙ Edit Loan / Penalty Rules", width=200, fg_color=NAVY, hover_color=NAVY_HOVER,
                      command=self._edit_rules).pack(side="right")
        holder = ctk.CTkFrame(self, fg_color="transparent")
        holder.grid(row=4, column=0, sticky="nsew")
        holder.grid_columnconfigure(0, weight=1)
        holder.grid_rowconfigure(0, weight=1)
        self.pay_frame = self._build_pay(holder)
        self.add_frame = self._build_add(holder)
        for fr in (self.pay_frame, self.add_frame):
            fr.grid(row=0, column=0, sticky="nsew")
        self.mode.set("Selected Loan: Schedule & Pay")
        self._switch(self.mode.get())

    # ---- add loan with live interest calculation ----
    def _build_add(self, holder):
        f = ctk.CTkFrame(holder)
        f.grid_columnconfigure(5, weight=1)
        labels = ["Bank / Loan Name *", "Principal Received (Rs.) *", "Monthly Installment (Rs.) *",
                  "Next Unpaid Installment Due Date *"]
        for i, t in enumerate(labels):
            ctk.CTkLabel(f, text=t).grid(row=0, column=i, sticky="w", padx=(14 if i == 0 else 6, 6), pady=(12, 0))
        self.l_name = ctk.CTkEntry(f, width=200, placeholder_text="e.g. BOC Business Loan")
        self.l_name.grid(row=1, column=0, padx=(14, 6), sticky="w")
        self.l_prin = add_input_rule(ctk.CTkEntry(f, width=170, placeholder_text="0.00"), "money")
        self.l_prin.grid(row=1, column=1, padx=6, sticky="w")
        self.l_inst = add_input_rule(ctk.CTkEntry(f, width=170, placeholder_text="0.00"), "money")
        self.l_inst.grid(row=1, column=2, padx=6, sticky="w")
        self.l_first = DateEntry(f, width=100, command=self._calc)
        self.l_first.set(fd.default_next_due(date.today().day).isoformat())
        self.l_first.grid(row=1, column=3, padx=6, sticky="w")
        self.l_first.entry.bind("<FocusOut>", lambda e: self._calc(), add="+")
        ctk.CTkLabel(f, text="Already paid before this software").grid(row=0, column=4, sticky="w", padx=6,
                                                                        pady=(12, 0))
        pb = ctk.CTkFrame(f, fg_color="transparent")
        pb.grid(row=1, column=4, padx=6, sticky="w")
        self.l_before = add_input_rule(ctk.CTkEntry(pb, width=60, justify="center"), "int")
        self.l_before.insert(0, "0")
        self.l_before.pack(side="left")
        ctk.CTkLabel(pb, text="installments (Pre-System)").pack(side="left", padx=6)
        self.l_before.bind("<KeyRelease>", lambda ev: self._calc())
        ctk.CTkLabel(f, text="Tenure (months) *").grid(row=2, column=0, sticky="w", padx=14, pady=(10, 0))
        trow = ctk.CTkFrame(f, fg_color="transparent")
        trow.grid(row=3, column=0, columnspan=3, sticky="w", padx=14)
        self.l_tenure = ctk.CTkSegmentedButton(trow, values=self.PRESETS, command=self._tenure_changed,
                                               selected_color=NAVY, selected_hover_color=NAVY_HOVER)
        self.l_tenure.set("24")
        self.l_tenure.pack(side="left")
        self.l_custom = add_input_rule(ctk.CTkEntry(trow, width=80, placeholder_text="months"), "int")
        self.l_custom.pack(side="left", padx=8)
        self.l_custom.configure(state="disabled")
        ctk.CTkLabel(f, text="Notes").grid(row=2, column=3, sticky="w", padx=6, pady=(10, 0))
        self.l_notes = ctk.CTkEntry(f, width=240)
        self.l_notes.grid(row=3, column=3, columnspan=2, padx=6, sticky="w")
        for e in (self.l_prin, self.l_inst, self.l_custom):
            e.bind("<KeyRelease>", lambda ev: self._calc())
        self.calc_box = ctk.CTkLabel(f, text="", justify="left", anchor="w", font=ctk.CTkFont(size=14))
        self.calc_box.grid(row=4, column=0, columnspan=4, sticky="w", padx=14, pady=(12, 4))
        ctk.CTkLabel(f, text="Next Unpaid Installment Due Date = the next installment you still have to pay (a new "
                             "loan: its first installment). A loan taken before this software? Also enter how many "
                             "installments were already paid — they are dated month-by-month BEFORE that date and "
                             "marked Paid (Pre-System). Late-fee rules: '⚙ Edit Loan / Penalty Rules'.",
                     text_color="gray", anchor="w", justify="left",
                     wraplength=760).grid(row=5, column=0, columnspan=4, sticky="w", padx=14, pady=(0, 12))
        ctk.CTkButton(f, text="Save Loan", width=150, height=38, fg_color=BRAND, hover_color=BRAND_HOVER,
                      font=ctk.CTkFont(weight="bold"), command=self._save_loan).grid(row=4, column=4, sticky="e",
                                                                                     padx=14, pady=12)
        self._calc()
        return f

    def _tenure_changed(self, v):
        self.l_custom.configure(state="normal" if v == "Custom" else "disabled")
        if v == "Custom":
            self.l_custom.focus_set()
        self._calc()

    def _months(self):
        v = self.l_tenure.get()
        return int(self.l_custom.get().strip()) if v == "Custom" else int(v)

    def _calc(self):
        try:
            p = float(self.l_prin.get().replace(",", "") or 0)
            i = float(self.l_inst.get().replace(",", "") or 0)
            m = self._months()
        except ValueError:
            self.calc_box.configure(text="Enter numbers for principal, installment and months.", text_color="gray")
            return
        if not (p and i and m):
            self.calc_box.configure(text="Total payable and interest are worked out as you type.", text_color="gray")
            return
        fig = fd.loan_figures(p, i, m)
        sched = ""
        try:
            nb = int(self.l_before.get() or 0)
            nxt = date.fromisoformat(self.l_first.get())
            if 0 < nb < m:
                first = fd.add_months(nxt, -nb)
                last = fd.add_months(nxt, -1)
                sched = (f"\nSchedule: #1 {first.isoformat()} … #{nb} {last.isoformat()} = Paid (Pre-System)  ·  "
                         f"next unpaid #{nb + 1} due {nxt.isoformat()}  ·  last #{m} due "
                         f"{fd.add_months(nxt, m - nb - 1).isoformat()}")
            elif nb == 0:
                sched = (f"\nSchedule: #1 due {nxt.isoformat()} … last #{m} due "
                         f"{fd.add_months(nxt, m - 1).isoformat()}")
        except (ValueError, AttributeError):
            pass
        self.calc_box.configure(
            text=f"Total payable = Rs. {money(i)} × {m} months = Rs. {money(fig['total'])}\n"
                 f"TOTAL EXTRA PAID (INTEREST) = Rs. {money(fig['total'])} − Rs. {money(p)} = "
                 f"Rs. {money(fig['interest'])}   ({fig['rate_pct']:.2f}% of the principal)" + sched,
            text_color=BAD if fig["interest"] < 0 else ("gray10", "gray90"))

    def _save_loan(self):
        try:
            months = self._months()
        except ValueError:
            messagebox.showwarning("Loan", "Enter the number of months for a custom tenure.", parent=self)
            return
        try:
            no = fd.add_loan(self.l_name.get(), self.l_prin.get(), self.l_inst.get(), months, self.l_first.get(),
                             self.l_notes.get(), paid_before=self.l_before.get() or 0)
        except db.ValidationError as e:
            messagebox.showwarning("Loan", str(e), parent=self)
            return
        for e in (self.l_name, self.l_prin, self.l_inst, self.l_notes):
            if e.get():
                e.delete(0, "end")
        self.l_before.delete(0, "end")
        self.l_before.insert(0, "0")
        self.l_first.set(fd.default_next_due(date.today().day).isoformat())
        self._calc()
        self.mode.set("Selected Loan: Schedule & Pay")
        self._switch(self.mode.get())
        self.app.data_changed()
        loan = next((l for l in fd.get_loans() if l["loan_no"] == no), None)
        if loan and loan["overdue_count"]:
            self.table.tree.selection_set(str(loan["id"]))
            self._selected()
            if messagebox.askyesno("Loan", f"Loan saved as {no} ✓\n\n{loan['overdue_count']} installment(s) of this "
                                           "loan are already past their due date.\nWere some of them paid before "
                                           "this software? Mark them as already paid now?", parent=self):
                self._pre_system()
        else:
            messagebox.showinfo("Loan", f"Loan saved as {no} ✓", parent=self)

    # ---- schedule + mark installment paid ----
    def _build_pay(self, holder):
        f = ctk.CTkFrame(holder, fg_color="transparent")
        f.grid_columnconfigure(0, weight=1)
        f.grid_rowconfigure(1, weight=1)
        sb = ctk.CTkFrame(f, fg_color="transparent")
        sb.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        self.rule_lbl = ctk.CTkLabel(sb, text="", text_color="gray", anchor="w")
        self.rule_lbl.pack(side="left")
        ctk.CTkButton(sb, text="Adjust Late Fee…", width=130, fg_color="transparent", border_width=1,
                      text_color=("gray20", "gray80"), command=self._adjust_fee).pack(side="right")
        self.schedule = Table(f, [
            ("no", "#", 30, "center"), ("due", "Due Date", 96, "center"), ("pen", "Fee From", 96, "center"),
            ("inst", "Regular", 90, "e"), ("pd", "Paid Date", 96, "center"),
            ("late", "Late Fee", 82, "e"), ("tot", "Total Paid", 95, "e"), ("acc", "Accruing", 80, "e"),
            ("st", "Status", 118, "w")])
        self.schedule.grid(row=1, column=0, sticky="nsew")
        self.schedule.tree.configure(height=6)
        self.schedule.tree.tag_configure("paid", foreground=OK_GREEN)
        self.schedule.tree.tag_configure("pre", foreground="gray")
        self.schedule.tree.tag_configure("late", foreground=WARN)
        self.schedule.tree.tag_configure("today", background="#FFE9B3")
        side = ctk.CTkScrollableFrame(f, width=390)
        side.grid(row=0, column=1, rowspan=2, sticky="nsew", padx=(10, 0))
        # loan summary card
        card = ctk.CTkFrame(side, corner_radius=10, fg_color=("#EEF2F8", "#22303F"))
        card.pack(fill="x", padx=4, pady=(4, 8))
        self.s_title = ctk.CTkLabel(card, text="Select a loan above", font=section_font(), anchor="w")
        self.s_title.pack(anchor="w", padx=12, pady=(8, 0))
        self.s_body = ctk.CTkLabel(card, text="", justify="left", anchor="w", font=ctk.CTkFont(size=12))
        self.s_body.pack(anchor="w", padx=12)
        ctk.CTkLabel(card, text="Total Extra Paid Due to Late Penalties", text_color=BAD,
                     font=ctk.CTkFont(size=12, weight="bold")).pack(anchor="w", padx=12, pady=(6, 0))
        self.s_late = ctk.CTkLabel(card, text="Rs. 0.00", text_color=BAD, font=ctk.CTkFont(size=22, weight="bold"))
        self.s_late.pack(anchor="w", padx=12)
        self.s_accr = ctk.CTkLabel(card, text="", text_color=WARN, anchor="w", justify="left")
        self.s_accr.pack(anchor="w", padx=12, pady=(0, 8))
        # mark installment paid
        ctk.CTkLabel(side, text="Mark Installment Paid", font=section_font()).pack(anchor="w", padx=8, pady=(2, 2))
        self.p_info = ctk.CTkLabel(side, text="", text_color="gray", justify="left", anchor="w")
        self.p_info.pack(anchor="w", padx=8, pady=(0, 6))
        g = ctk.CTkFrame(side, fg_color="transparent")
        g.pack(anchor="w", padx=8)
        ctk.CTkLabel(g, text="Payment Date").grid(row=0, column=0, sticky="w")
        self.p_date = DateEntry(g, width=96, command=self._date_changed)
        self.p_date.set(date.today().isoformat())
        self.p_date.grid(row=1, column=0, sticky="w")
        ctk.CTkLabel(g, text="Method").grid(row=0, column=1, sticky="w", padx=(8, 0))
        self.p_method = SearchSelect(g, values=list(fd.PAY_METHODS), width=140,
                                     command=lambda v: self.p_cheque.set_enabled(v == "Cheque"))
        self.p_method.grid(row=1, column=1, padx=(8, 0), sticky="w")
        ctk.CTkLabel(g, text="Regular Installment (Rs.)").grid(row=2, column=0, sticky="w", pady=(8, 0))
        self.p_amt = add_input_rule(ctk.CTkEntry(g, width=130, justify="right"), "money")
        self.p_amt.grid(row=3, column=0, sticky="w")
        self.p_amt.bind("<KeyRelease>", lambda e: self._total())
        ctk.CTkLabel(g, text="Late Penalty (Rs.) — editable").grid(row=2, column=1, sticky="w", padx=(8, 0),
                                                                   pady=(8, 0))
        self.p_pen = add_input_rule(ctk.CTkEntry(g, width=130, justify="right"), "money")
        self.p_pen.grid(row=3, column=1, padx=(8, 0), sticky="w")
        self.p_pen.bind("<KeyRelease>", lambda e: self._total())
        self.p_pen_info = ctk.CTkLabel(side, text="", text_color="gray", anchor="w", justify="left", wraplength=380)
        self.p_pen_info.pack(anchor="w", padx=8, pady=(2, 0))
        self.p_total = ctk.CTkLabel(side, text="", font=ctk.CTkFont(size=15, weight="bold"), anchor="w")
        self.p_total.pack(anchor="w", padx=8, pady=(2, 0))
        self.p_cheque = ChequeFields(side)
        self.p_cheque.pack(anchor="w", padx=8, pady=(8, 0))
        self.p_notes = ctk.CTkEntry(side, width=360, placeholder_text="Notes (optional)")
        self.p_notes.pack(anchor="w", padx=8, pady=(8, 0))
        self.p_btn = ctk.CTkButton(side, text="✔ Mark Installment Paid", height=38, fg_color=BRAND,
                                   hover_color=BRAND_HOVER, font=ctk.CTkFont(weight="bold"), command=self._pay)
        self.p_btn.pack(fill="x", padx=8, pady=(10, 4))
        ctk.CTkLabel(side, text="The late penalty is frozen on the payment date — no more fee is counted for this "
                                "installment after it is marked paid.", text_color="gray", wraplength=380,
                     justify="left").pack(anchor="w", padx=8, pady=(0, 10))
        return f

    def _switch(self, v):
        (self.add_frame if v == "Add New Loan" else self.pay_frame).tkraise()

    def refresh(self):
        loans = fd.get_loans()
        active = [l for l in loans if l["status"] != "Closed"]
        self.cards["active"].configure(text=str(len(active)))
        self.cards["principal"].configure(text=money(sum(l["principal"] for l in active)))
        self.cards["remaining"].configure(text=money(sum(l["remaining_balance"] for l in active)))
        nxt = min((l for l in active if l["next_due"]), key=lambda l: l["next_due"], default=None)
        self.cards["next"].configure(
            text=f'{nxt["next_due"]} · Rs. {money(nxt["installment"])}' if nxt else "—",
            text_color=BAD if nxt and nxt["overdue"] else ("gray10", "gray90"), font=ctk.CTkFont(size=15, weight="bold"))
        late = sum(l["late_fees_paid"] for l in loans)
        accr = sum(l["late_fees_accruing"] for l in loans)
        self.cards["late"].configure(text=money(late) + (f"\n+ {money(accr)} accruing now" if accr else ""),
                                     text_color=BAD if late or accr else ("gray10", "gray90"),
                                     font=ctk.CTkFont(size=15, weight="bold"))
        self._loans = {str(l["id"]): l for l in loans}
        sel = self.table.selected()
        self.table.load([(l["loan_no"], l["name"], money(l["principal"]), money(l["installment"]), l["months"],
                          money(l["interest"]), l["paid_count"], l["remaining_months"], money(l["remaining_balance"]),
                          l["next_due"] or "—", money(l["late_fees_paid"]), l["status"]) for l in loans],
                        iid_key=lambda n: str(loans[n]["id"]),
                        tag_fn=lambda n: "closed" if loans[n]["status"] == "Closed" else
                        ("alert" if loans[n]["status"] == "Overdue" else None))
        if sel and self.table.tree.exists(sel):
            self.table.tree.selection_set(sel)
            self._selected()
        elif loans:
            self.table.tree.selection_set(str(loans[0]["id"]))
            self._selected()
        else:
            self.schedule.load([])
            self.s_title.configure(text="No loans yet — use 'Add New Loan'.")
            self.p_btn.configure(state="disabled")

    def _loan(self):
        lid = self.table.selected()
        return self._loans.get(lid) if lid else None

    def _selected(self, _e=None):
        l = self._loan()
        if not l:
            return
        rows = fd.loan_schedule(l["id"])
        self._sched = rows

        def tag(s):
            if s["pre_system"]:
                return "pre"
            if s["status"].startswith("Paid"):
                return "late" if s["late_fee"] else "paid"
            if s["status"].startswith("Overdue"):
                return "alert"
            return "today" if s["status"] == "Due today" else None
        self.schedule.load([(s["no"], s["due_date"], s["penalty_start"] or "—", money(s["installment"]),
                             s["paid_date"] or "", money(s["late_fee"]) if s["paid_date"] else "",
                             money(s["total_paid"]) if s["paid_date"] else "",
                             money(s["accruing"]) if s["accruing"] else "",
                             {"Paid (Pre-System)": "Pre-System", "Overdue · late fee accruing": "Overdue + fee"}.get(
                                 s["status"], s["status"])) for s in rows],
                           iid_key=lambda n: n, tag_fn=lambda n: tag(rows[n]))
        self.rule_lbl.configure(text=f'Penalty rule: {l["rule_text"]}')
        self.s_title.configure(text=f'{l["loan_no"]} · {l["name"]}')
        self.s_body.configure(
            text=f'Principal Rs. {money(l["principal"])} · {l["months"]} × Rs. {money(l["installment"])}\n'
                 f'Interest (extra) Rs. {money(l["interest"])}\n'
                 f'Paid {l["paid_count"]} of {l["months"]}'
                 + (f' ({l["pre_system_count"]} pre-system)' if l["pre_system_count"] else "")
                 + f' · Remaining {l["remaining_months"]} month(s)\n'
                 f'Remaining balance Rs. {money(l["remaining_balance"])}\n'
                 f'Next due: {l["next_due"] or "—"}' + (f' (#{l["next_no"]})' if l["next_no"] else ""),
            text_color=BAD if l["overdue"] else ("gray10", "gray90"))
        self.s_late.configure(text=f'Rs. {money(l["late_fees_paid"])}')
        self.s_accr.configure(text=(f'+ Rs. {money(l["late_fees_accruing"])} late fee accruing now on '
                                    f'{l["overdue_count"]} overdue installment(s)') if l["late_fees_accruing"] else
                              ("⚠ Overdue — no penalty rule set" if l["overdue"] else ""))
        if l["next_no"]:
            kids = self.schedule.tree.get_children()
            if kids:
                self.schedule.tree.see(kids[min(l["next_no"] - 1, len(kids) - 1)])
            self.p_info.configure(text=f'Installment #{l["next_no"]} of {l["months"]} · due {l["next_due"]}',
                                  text_color=BAD if l["overdue"] else ("gray10", "gray90"))
            if self.p_amt.get():
                self.p_amt.delete(0, "end")
            self.p_amt.insert(0, f'{l["installment"]:.2f}')
            self._date_changed()
            self.p_btn.configure(state="normal")
        else:
            self.p_info.configure(text="Fully paid ✓", text_color=OK_GREEN)
            self.p_pen_info.configure(text="")
            self.p_total.configure(text="")
            self.p_btn.configure(state="disabled")

    def _date_changed(self, *_):
        """Late penalty up to the chosen payment date (the bank's rule) — can be overwritten."""
        l = self._loan()
        if not l or not l["next_no"]:
            return
        try:
            db._check_date(self.p_date.get())
            calc = fd.penalty_for(l, l["next_due"], self.p_date.get())
        except db.ValidationError:
            calc = 0.0
        self._calc_pen = calc
        if self.p_pen.get():
            self.p_pen.delete(0, "end")
        self.p_pen.insert(0, f"{calc:.2f}")
        start = fd.penalty_start_of(l, l["next_due"])
        self.p_pen_info.configure(
            text=(f"Calculated by the rule up to {self.p_date.get()}: Rs. {money(calc)} (fee from {start}). Change it "
                  "if the bank statement shows a different fee.") if start else "No penalty rule set for this loan.",
            text_color=WARN if calc else "gray")
        self._total()

    def _total(self):
        try:
            a = float(self.p_amt.get().replace(",", "") or 0)
            p = float(self.p_pen.get().replace(",", "") or 0)
        except ValueError:
            self.p_total.configure(text="")
            return
        self.p_total.configure(text=f"Total to pay: Rs. {money(a + p)}" + (f"  (incl. late fee Rs. {money(p)})"
                                                                           if p else ""),
                               text_color=BAD if p else ("gray10", "gray90"))

    def _pay(self):
        l = self._loan()
        if not l or not l["next_no"]:
            return
        method = self.p_method.get()
        pen = self.p_pen.get().strip()
        if not messagebox.askyesno("Mark Installment Paid",
                                   f'{l["loan_no"]} {l["name"]} · installment #{l["next_no"]} due {l["next_due"]}\n\n'
                                   f'Paid on {self.p_date.get()} by {method}\nRegular installment Rs. {self.p_amt.get()}'
                                   f'\nLate penalty Rs. {pen or "0.00"}\n\nThe late fee is frozen from this date.',
                                   parent=self):
            return
        try:
            res = fd.pay_installment(l["id"], self.p_date.get(), self.p_amt.get(), method, self.p_notes.get(),
                                     cheque=self.p_cheque.value() if method == "Cheque" else None, penalty=pen)
        except db.ValidationError as e:
            show_invalid(self, "Mark Installment Paid", e, dict(self.p_cheque.fields(), date=self.p_date))
            return
        if self.p_notes.get():
            self.p_notes.delete(0, "end")
        self.p_cheque.clear()
        messagebox.showinfo("Mark Installment Paid",
                            f'{res["payment_no"]}: installment #{res["installment_no"]} paid ✓\n'
                            f'Total Rs. {money(res["total"])}' + (f' (late fee Rs. {money(res["penalty"])})'
                                                                  if res["penalty"] else "")
                            + f'\n{res["remaining_months"]} month(s) left.', parent=self)
        self.app.data_changed()

    def _adjust_fee(self):
        l = self._loan()
        sel = self.schedule.selected()
        s = self._sched[int(sel)] if (l and sel is not None) else None
        if not s or not s["payment_id"] or s["pre_system"]:
            messagebox.showinfo("Adjust Late Fee", "Select a paid installment (not pre-system) in the schedule.",
                                parent=self)
            return
        AdjustFeeDialog(self, s, on_done=self.app.data_changed)

    def _edit_rules(self):
        l = self._loan()
        if not l:
            messagebox.showinfo("Edit Loan", "Select a loan first.", parent=self)
            return
        LoanRulesDialog(self, l, on_done=self.app.data_changed)

    def _reschedule(self):
        l = self._loan()
        if not l:
            messagebox.showinfo("Fix Schedule Dates", "Select a loan first.", parent=self)
            return
        if not l["next_no"]:
            messagebox.showinfo("Fix Schedule Dates", "This loan is fully paid — nothing to reschedule.", parent=self)
            return
        RescheduleDialog(self, l, on_done=self.app.data_changed)

    def _pre_system(self):
        l = self._loan()
        if not l:
            messagebox.showinfo("Already Paid Installments", "Select a loan first.", parent=self)
            return
        PreSystemDialog(self, l, on_done=self.app.data_changed)

    def _delete(self):
        lid = self.table.selected()
        if not lid:
            return
        l = self._loans[lid]
        if not messagebox.askyesno("Delete Loan", f'Delete {l["loan_no"]} {l["name"]}?', parent=self):
            return
        try:
            fd.delete_loan(int(lid))
        except db.ValidationError as e:
            messagebox.showwarning("Delete Loan", str(e), parent=self)
            return
        self.app.data_changed()


class _Dialog(ctk.CTkToplevel):
    def __init__(self, master, title, size):
        super().__init__(master)
        self.title(title)
        self.geometry(size)
        self.resizable(False, False)
        self.transient(master.winfo_toplevel())
        try:                                  # centre on the Finance window
            w, h = (int(x) for x in size.split("x"))
            top = master.winfo_toplevel()
            top.update_idletasks()
            self.geometry(f"{size}+{top.winfo_rootx() + max((top.winfo_width() - w) // 2, 0)}"
                          f"+{top.winfo_rooty() + max((top.winfo_height() - h) // 3, 0)}")
        except (tk.TclError, ValueError):
            pass
        self.after(150, self._grab)

    def _grab(self):
        try:
            self.grab_set()
        except tk.TclError:
            pass


class LoanRulesDialog(_Dialog):
    """Edit Loan / Penalty Rules: due day, penalty start (grace) day, late fee Rs. or %, per day or one-time."""

    def __init__(self, master, loan, on_done):
        super().__init__(master, f"Edit Loan / Penalty Rules — {loan['loan_no']}", "600x520")
        self.loan, self.on_done = loan, on_done
        f = ctk.CTkFrame(self, fg_color="transparent")
        f.pack(fill="both", expand=True, padx=18, pady=12)
        r = 0

        def lab(t):
            nonlocal r
            ctk.CTkLabel(f, text=t, font=ctk.CTkFont(weight="bold")).grid(row=r, column=0, sticky="w", pady=(8, 0))
        lab("Bank / Loan Name *")
        self.name = ctk.CTkEntry(f, width=320)
        self.name.insert(0, loan["name"])
        self.name.grid(row=r, column=1, sticky="w", pady=(8, 0))
        r += 1
        lab("Monthly Due Date (day) *")
        self.due = add_input_rule(ctk.CTkEntry(f, width=70, justify="center"), "int")
        self.due.insert(0, str(loan["due_day"]))
        self.due.grid(row=r, column=1, sticky="w", pady=(8, 0))
        r += 1
        lab("Penalty Start / Grace Date (day)")
        self.grace = add_input_rule(ctk.CTkEntry(f, width=70, justify="center", placeholder_text="e.g. 5"), "int")
        if loan["grace_day"]:
            self.grace.insert(0, str(loan["grace_day"]))
        self.grace.grid(row=r, column=1, sticky="w", pady=(8, 0))
        r += 1
        lab("Late Deduction")
        row = ctk.CTkFrame(f, fg_color="transparent")
        row.grid(row=r, column=1, sticky="w", pady=(8, 0))
        self.amt = add_input_rule(ctk.CTkEntry(row, width=110, justify="right"), "money")
        self.amt.insert(0, f'{loan["penalty_amount"] or 0:.2f}')
        self.amt.pack(side="left")
        self.ptype = ctk.CTkSegmentedButton(row, values=["Rs.", "% of installment"], command=lambda _: self._preview(),
                                            selected_color=NAVY, selected_hover_color=NAVY_HOVER)
        self.ptype.set("Rs." if loan["penalty_type"] == "AMT" else "% of installment")
        self.ptype.pack(side="left", padx=8)
        r += 1
        lab("Frequency")
        self.freq = ctk.CTkSegmentedButton(f, values=["Per Day (until paid)", "One-Time Late Fee"],
                                           command=lambda _: self._preview(), selected_color=NAVY,
                                           selected_hover_color=NAVY_HOVER)
        self.freq.set("Per Day (until paid)" if loan["penalty_freq"] == "DAY" else "One-Time Late Fee")
        self.freq.grid(row=r, column=1, sticky="w", pady=(8, 0))
        r += 1
        lab("Notes")
        self.notes = ctk.CTkEntry(f, width=320)
        if loan.get("notes"):
            self.notes.insert(0, loan["notes"])
        self.notes.grid(row=r, column=1, sticky="w", pady=(8, 0))
        r += 1
        self.prev = ctk.CTkLabel(f, text="", justify="left", anchor="w", wraplength=540)
        self.prev.grid(row=r, column=0, columnspan=2, sticky="w", pady=(14, 0))
        r += 1
        ctk.CTkLabel(f, text="Already-paid installments keep the late fee frozen when they were paid; the new rule "
                             "applies to unpaid installments.", text_color="gray", wraplength=540,
                     justify="left").grid(row=r, column=0, columnspan=2, sticky="w", pady=(8, 0))
        for e in (self.due, self.grace, self.amt):
            e.bind("<KeyRelease>", lambda ev: self._preview())
        ctk.CTkButton(self, text="Save Loan / Penalty Rules", height=38, fg_color=BRAND, hover_color=BRAND_HOVER,
                      font=ctk.CTkFont(weight="bold"), command=self._save).pack(fill="x", padx=18, pady=(0, 14))
        self._preview()

    def _vals(self):
        return (self.due.get(), self.grace.get(), self.amt.get(), "AMT" if self.ptype.get() == "Rs." else "PCT",
                "DAY" if self.freq.get().startswith("Per Day") else "ONCE")

    def _preview(self):
        due, grace, amt, ptype, freq = self._vals()
        try:
            l = dict(self.loan, due_day=int(due), grace_day=int(grace) if grace.strip() else None,
                     penalty_amount=float(amt or 0), penalty_type=ptype, penalty_freq=freq)
        except ValueError:
            self.prev.configure(text="")
            return
        txt = fd.penalty_rule_text(l)
        if l["grace_day"] and l["penalty_amount"]:
            d = fd.due_date_of(l, l.get("next_no") or 1)
            st = fd.penalty_start_of(l, d)
            ex = fd.penalty_for(l, d, st + __import__("datetime").timedelta(days=4))
            txt += (f"\nExample: installment due {d}, still unpaid on {st + __import__('datetime').timedelta(days=4)}"
                    f" → late fee Rs. {money(ex)}")
        self.prev.configure(text=txt)

    def _save(self):
        due, grace, amt, ptype, freq = self._vals()
        try:
            fd.save_loan_rules(self.loan["id"], self.name.get(), self.notes.get(), due, grace, amt, ptype, freq)
        except db.ValidationError as e:
            show_invalid(self, "Loan / Penalty Rules", e, {"due_day": self.due, "grace_day": self.grace,
                                                          "penalty": self.amt, "name": self.name})
            return
        self.destroy()
        self.on_done()


class PreSystemDialog(_Dialog):
    """Add / Mark Already Paid Installments (loans that existed before the software)."""

    def __init__(self, master, loan, on_done):
        super().__init__(master, f"Already Paid Installments — {loan['loan_no']}", "580x700")
        self.loan, self.on_done = loan, on_done
        self.sched = [s for s in fd.loan_schedule(loan["id"])]
        ctk.CTkLabel(self, text=f'{loan["loan_no"]} · {loan["name"]} — {loan["months"]} installments of '
                                f'Rs. {money(loan["installment"])}', font=section_font()).pack(anchor="w", padx=16,
                                                                                               pady=(14, 2))
        ctk.CTkLabel(self, text="Installments paid before this software become 'Paid (Pre-System)' with Rs. 0.00 late "
                                "fee. They reduce the remaining balance and tenure, are not counted in the cash / bank "
                                "flow or the P&L, and stop overdue alerts for those months.",
                     text_color="gray", wraplength=520, justify="left").pack(anchor="w", padx=16)
        self.how = ctk.CTkSegmentedButton(self, values=["Number of installments already paid", "Pick months"],
                                          command=lambda _: self._mode(), selected_color=NAVY,
                                          selected_hover_color=NAVY_HOVER)
        self.how.set("Number of installments already paid")
        self.how.pack(anchor="w", padx=16, pady=(10, 6))
        self.n_box = ctk.CTkFrame(self, fg_color="transparent")
        ctk.CTkLabel(self.n_box, text="Installments already paid (from #1)").pack(side="left")
        self.count = add_input_rule(ctk.CTkEntry(self.n_box, width=70, justify="center"), "int")
        past = sum(1 for s in self.sched if s["due_date"] < date.today().isoformat() and not s["paid_date"])
        self.count.insert(0, str(max(past, 1)))
        self.count.pack(side="left", padx=8)
        ctk.CTkLabel(self.n_box, text=f"out of {loan['months']}").pack(side="left")
        self.count.bind("<KeyRelease>", lambda e: self._preview())
        self.pick = ctk.CTkScrollableFrame(self, height=250)
        self.checks = {}
        for s in self.sched:
            if s["paid_date"]:
                continue
            v = ctk.BooleanVar(value=s["due_date"] < date.today().isoformat())
            cb = ctk.CTkCheckBox(self.pick, text=f'#{s["no"]}  ·  due {s["due_date"]}', variable=v,
                                 command=self._preview, fg_color=NAVY, hover_color=NAVY_HOVER)
            cb.pack(anchor="w", pady=1)
            self.checks[s["no"]] = v
        self.nd_box = ctk.CTkFrame(self, fg_color="transparent")
        ctk.CTkLabel(self.nd_box, text="Next Unpaid Installment Due Date *",
                     font=ctk.CTkFont(weight="bold")).pack(side="left")
        self.next_due = DateEntry(self.nd_box, width=110, command=self._preview)
        self.next_due.set(fd.default_next_due(loan["due_day"]).isoformat())
        self.next_due.pack(side="left", padx=8)
        self.next_due.entry.bind("<FocusOut>", lambda e: self._preview(), add="+")
        self.nd_hint = ctk.CTkLabel(self, text="The already-paid installments are dated month-by-month BEFORE this "
                                               "date; the first unpaid one falls on it.", text_color="gray",
                                    wraplength=540, justify="left")
        self.prev = ctk.CTkLabel(self, text="", justify="left", anchor="w", wraplength=540,
                                 font=ctk.CTkFont(weight="bold"))
        self.btns = ctk.CTkFrame(self, fg_color="transparent")
        ctk.CTkButton(self.btns, text="Mark as Paid (Pre-System)", height=38, fg_color=BRAND, hover_color=BRAND_HOVER,
                      font=ctk.CTkFont(weight="bold"), command=self._save).pack(side="left")
        if loan["pre_system_count"]:
            ctk.CTkButton(self.btns, text=f'Undo {loan["pre_system_count"]} pre-system mark(s)', height=38,
                          fg_color="transparent", border_width=1, text_color=("gray20", "gray80"),
                          command=self._undo).pack(side="left", padx=10)
        self._mode()

    def _mode(self):
        for w in (self.n_box, self.pick, self.nd_box, self.nd_hint, self.prev, self.btns):
            w.pack_forget()
        (self.n_box if self.how.get().startswith("Number") else self.pick).pack(anchor="w", fill="x", padx=16,
                                                                                pady=(4, 0))
        self.nd_box.pack(anchor="w", padx=16, pady=(12, 0))
        self.nd_hint.pack(anchor="w", padx=16)
        self.prev.pack(anchor="w", padx=16, pady=(10, 0))
        self.btns.pack(anchor="w", padx=16, pady=(12, 14))
        self._preview()

    def _numbers(self):
        if self.how.get().startswith("Number"):
            try:
                n = int(self.count.get())
            except ValueError:
                return []
            return [s["no"] for s in self.sched if s["no"] <= n and not s["paid_date"]]
        return [n for n, v in self.checks.items() if v.get()]

    def _preview(self):
        nums = self._numbers()
        left = [s for s in self.sched if not s["paid_date"] and s["no"] not in nums]
        bal = round(self.loan["remaining_balance"] - len(nums) * self.loan["installment"], 2)
        if not nums:
            self.prev.configure(text="Nothing selected.")
            return
        try:
            nd = date.fromisoformat(self.next_due.get()).isoformat()
        except ValueError:
            self.prev.configure(text="Enter the Next Unpaid Installment Due Date (YYYY-MM-DD).")
            return
        if not left:
            self.prev.configure(text=f"{len(nums)} installment(s) will be marked Paid (Pre-System) — fully paid.")
            return
        dates = dict(fd.preview_schedule_dates(self.loan, nd, left[0]["no"]))
        shown = ", ".join(f"#{n} {dates[n]}" for n in nums[:6]) + (" …" if len(nums) > 6 else "")
        self.prev.configure(text=f"{len(nums)} installment(s) will be marked Paid (Pre-System): {shown}\n"
                                 f"Remaining after: {len(left)} month(s) · Rs. {money(max(bal, 0))}\n"
                                 f"Next unpaid: #{left[0]['no']} due {dates[left[0]['no']]}  ·  then "
                                 + (f"#{left[1]['no']} {dates[left[1]['no']]}" if len(left) > 1 else "—"))

    def _save(self):
        nums = self._numbers()
        if not nums:
            messagebox.showwarning("Already Paid Installments", "Nothing to mark.", parent=self)
            return
        try:
            res = fd.mark_pre_system(self.loan["id"], numbers=nums, next_due=self.next_due.get())
        except db.ValidationError as e:
            messagebox.showwarning("Already Paid Installments", str(e), parent=self)
            return
        self.destroy()
        self.on_done()
        messagebox.showinfo("Already Paid Installments",
                            f'{res["marked"]} installment(s) marked Paid (Pre-System) ✓\n'
                            f'Remaining: {res["remaining_months"]} month(s) · Rs. {money(res["remaining_balance"])}\n'
                            f'Next due: {res["next_due"] or "— fully paid"}')

    def _undo(self):
        if not messagebox.askyesno("Undo", "Remove every Paid (Pre-System) mark of this loan?", parent=self):
            return
        fd.undo_pre_system(self.loan["id"])
        self.destroy()
        self.on_done()


class RescheduleDialog(_Dialog):
    """Recalculate / Fix Schedule Dates: anchor the first unpaid installment on a chosen date."""

    def __init__(self, master, loan, on_done):
        super().__init__(master, f"Fix Schedule Dates — {loan['loan_no']}", "600x470")
        self.loan, self.on_done = loan, on_done
        ctk.CTkLabel(self, text=f'{loan["loan_no"]} · {loan["name"]}', font=section_font()).pack(anchor="w", padx=16,
                                                                                               pady=(14, 2))
        ctk.CTkLabel(self, text=f'Paid so far: {loan["paid_count"]} of {loan["months"]} '
                                f'({loan["pre_system_count"]} pre-system)  ·  next unpaid: #{loan["next_no"]}, '
                                f'currently due {loan["next_due"]}', text_color="gray").pack(anchor="w", padx=16)
        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(anchor="w", padx=16, pady=(14, 0))
        ctk.CTkLabel(row, text=f'Next Unpaid Installment (#{loan["next_no"]}) Due Date *',
                     font=ctk.CTkFont(weight="bold")).pack(side="left")
        self.next_due = DateEntry(row, width=110, command=self._preview)
        self.next_due.set(fd.default_next_due(loan["due_day"]).isoformat())
        self.next_due.pack(side="left", padx=8)
        self.next_due.entry.bind("<FocusOut>", lambda e: self._preview(), add="+")
        ctk.CTkLabel(self, text="Every installment is re-dated from this date: earlier installments month-by-month "
                                "before it, later ones month-by-month after it, on this day of the month. "
                                "Pre-system installments get their new dates; installments paid through the software "
                                "keep their real paid date and late fee. Nothing is deleted.",
                     text_color="gray", wraplength=560, justify="left").pack(anchor="w", padx=16, pady=(6, 0))
        self.prev = ctk.CTkTextbox(self, height=190, width=560)
        self.prev.pack(anchor="w", padx=16, pady=(10, 0))
        ctk.CTkButton(self, text="Recalculate Schedule Dates", height=38, fg_color=BRAND, hover_color=BRAND_HOVER,
                      font=ctk.CTkFont(weight="bold"), command=self._save).pack(anchor="w", padx=16, pady=12)
        self._preview()

    def _preview(self):
        self.prev.configure(state="normal")
        self.prev.delete("1.0", "end")
        try:
            nd = date.fromisoformat(self.next_due.get()).isoformat()
        except ValueError:
            self.prev.insert("1.0", "Enter the date as YYYY-MM-DD.")
            self.prev.configure(state="disabled")
            return
        old = {s["no"]: s for s in fd.loan_schedule(self.loan["id"])}
        lines = ["  #    New due date    (was)          Status"]
        for n, d in fd.preview_schedule_dates(self.loan, nd, self.loan["next_no"]):
            s = old.get(n, {})
            lines.append(f"  #{n:<3} {d}      ({s.get('due_date', '')})   {s.get('status') or 'Unpaid'}"
                         + ("   ← next unpaid" if n == self.loan["next_no"] else ""))
        self.prev.insert("1.0", "\n".join(lines))
        self.prev.configure(state="disabled")

    def _save(self):
        try:
            res = fd.reschedule_loan(self.loan["id"], self.next_due.get())
        except db.ValidationError as e:
            messagebox.showwarning("Fix Schedule Dates", str(e), parent=self)
            return
        self.destroy()
        self.on_done()
        messagebox.showinfo("Fix Schedule Dates",
                            f"Schedule recalculated ✓\nNext unpaid #{res['next_no']}: {res['old_next_due']} → "
                            f"{res['next_due']}\nInstallment #1 now due {res['first_due']}")


class AdjustFeeDialog(_Dialog):
    """Correct a paid installment's late fee to the bank statement's exact figure."""

    def __init__(self, master, s, on_done):
        super().__init__(master, f"Adjust Late Fee — {s['loan_no']} #{s['no']}", "440x250")
        self.s, self.on_done = s, on_done
        ctk.CTkLabel(self, text=f'{s["loan_no"]} installment #{s["no"]} · due {s["due_date"]} · paid {s["paid_date"]}',
                     font=section_font()).pack(anchor="w", padx=16, pady=(14, 4))
        ctk.CTkLabel(self, text="Extra Late Fee Paid (Rs.) — as on the bank statement").pack(anchor="w", padx=16)
        self.amt = add_input_rule(ctk.CTkEntry(self, width=150, justify="right"), "money")
        self.amt.insert(0, f'{s["late_fee"]:.2f}')
        self.amt.pack(anchor="w", padx=16)
        self.notes = ctk.CTkEntry(self, width=400, placeholder_text="Note (e.g. per bank statement Nov)")
        self.notes.pack(anchor="w", padx=16, pady=(10, 0))
        ctk.CTkButton(self, text="Save Late Fee", height=36, fg_color=BRAND, hover_color=BRAND_HOVER,
                      command=self._save).pack(fill="x", padx=16, pady=14)

    def _save(self):
        try:
            fd.adjust_paid_penalty(self.s["payment_id"], self.amt.get(), self.notes.get())
        except db.ValidationError as e:
            messagebox.showwarning("Adjust Late Fee", str(e), parent=self)
            return
        self.destroy()
        self.on_done()


# =========================================================================== #
# 3  Financial Reports
# =========================================================================== #
class FinancialReportsView(ctk.CTkFrame):
    def __init__(self, master, app):
        super().__init__(master, fg_color="transparent")
        import finance_reports as fr
        self.fr = fr
        self.app = app
        self._result = None
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)
        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew")
        ctk.CTkLabel(head, text="Financial Reports", font=title_font()).pack(side="left")
        self.count = ctk.CTkLabel(head, text="", text_color="gray")
        self.count.pack(side="right")

        bar = ctk.CTkFrame(self)
        bar.grid(row=1, column=0, sticky="ew", pady=(8, 6))
        bar.grid_columnconfigure(0, weight=1)
        left = ctk.CTkFrame(bar, fg_color="transparent")
        left.grid(row=0, column=0, sticky="w", padx=12, pady=8)
        r1 = ctk.CTkFrame(left, fg_color="transparent")
        r1.pack(fill="x", pady=(0, 6))
        self.type_menu = self._lab(r1, "Report", lambda b: ctk.CTkOptionMenu(
            b, values=list(fr.REPORTS), width=290, command=self._type_changed, fg_color=NAVY,
            button_color=NAVY_HOVER, button_hover_color=NAVY_DARK, dynamic_resizing=False))
        self.period = self._lab(r1, "Period", lambda b: ctk.CTkSegmentedButton(
            b, values=["Session", "Daily", "Monthly", "Custom"], command=self._period_changed, selected_color=NAVY,
            selected_hover_color=NAVY_HOVER))
        nav = self._lab(r1, " ", lambda b: ctk.CTkFrame(b, fg_color="transparent"))
        ctk.CTkButton(nav, text="◀", width=30, fg_color=NAVY, hover_color=NAVY_HOVER,
                      command=lambda: self._step(-1)).pack(side="left")
        ctk.CTkButton(nav, text="▶", width=30, fg_color=NAVY, hover_color=NAVY_HOVER,
                      command=lambda: self._step(1)).pack(side="left", padx=(4, 0))
        self.d_from = self._lab(r1, "From", lambda b: DateEntry(b, width=96, command=self._date_typed))
        self.d_to = self._lab(r1, "To", lambda b: DateEntry(b, width=96, command=self._date_typed))
        self.ses_menu = self._lab(r1, "Select Session", lambda b: SearchSelect(b, values=["—"], width=240))
        r2 = ctk.CTkFrame(left, fg_color="transparent")
        r2.pack(fill="x")
        self.flt = {}
        for key, label, w in (("route", "Route", 120), ("sr", "Sales Rep (SR)", 130), ("shop", "Shop", 140),
                              ("supplier", "Supplier", 130),
                              ("category", "Expense Category", 150), ("loan", "Loan", 130),
                              ("allocation", "Expense Allocation", 150),
                              ("cheque_dir", "Cheque Type", 105), ("cheque_status", "Cheque Status", 105)):
            self.flt[key] = self._lab(r2, label, lambda b, w=w, key=key: SearchSelect(
                b, values=[ALL], width=w, command=(self._route_changed if key == "route" else None)))
        btns = ctk.CTkFrame(bar, fg_color="transparent")
        btns.grid(row=0, column=1, sticky="ne", padx=12, pady=8)
        ctk.CTkButton(btns, text="Generate Report", width=150, height=36, fg_color=BRAND, hover_color=BRAND_HOVER,
                      font=ctk.CTkFont(weight="bold"), command=self.generate).pack(pady=(14, 6))
        ctk.CTkButton(btns, text="Export to Excel", width=150, height=32, fg_color=OK_GREEN, hover_color="#1B5E20",
                      command=self._export).pack()

        info = ctk.CTkFrame(self, fg_color="transparent")
        info.grid(row=2, column=0, sticky="ew", pady=(0, 4))
        info.grid_columnconfigure(0, weight=1)
        self.header = ctk.CTkLabel(info, text="", anchor="w", font=ctk.CTkFont(size=16, weight="bold"),
                                   text_color=NAVY, fg_color=("#E3EAF3", "#22303F"), corner_radius=8)
        self.header.configure(text="   Choose a report and press Generate Report.")
        self.header.grid(row=0, column=0, sticky="ew", ipady=6)
        self.holder = ctk.CTkFrame(self, fg_color="transparent")
        self.holder.grid(row=3, column=0, sticky="nsew")
        self.holder.grid_columnconfigure(0, weight=1)
        self.holder.grid_rowconfigure(0, weight=3)
        self.sub_tables = []
        self.table = None
        import clean_report
        self.footer = clean_report.SummaryBlock(self)
        self.footer.grid(row=4, column=0, sticky="ew", pady=(8, 0))
        self.note = ctk.CTkLabel(self, text="", text_color="gray", anchor="w", justify="left", wraplength=1100)
        self.note.grid(row=5, column=0, sticky="ew", pady=(4, 0))
        self.period.set("Monthly")
        self.d_from.set(date.today().isoformat())
        self._period_changed("Monthly")
        self._type_changed(self.type_menu.get())

    def _lab(self, parent, label, make):
        box = ctk.CTkFrame(parent, fg_color="transparent")
        box.pack(side="left", padx=(0, 8))
        lab = ctk.CTkLabel(box, text=label, anchor="w", height=18, font=ctk.CTkFont(size=12))
        lab.pack(anchor="w")
        w = make(box)
        w.pack(anchor="w")
        w.label = lab
        return w

    # ---- period ----
    def _period_changed(self, p):
        self._sync_period_widgets()
        if p == "Session":
            return
        try:
            d = date.fromisoformat(self.d_from.get())
        except ValueError:
            d = date.today()
        if p == "Daily":
            self.d_from.set(d.isoformat())
            self.d_to.set(d.isoformat())
        elif p == "Monthly":
            a, b = _month_range(d)
            self.d_from.set(a)
            self.d_to.set(b)

    def _step(self, n):
        from datetime import timedelta
        if self.period.get() == "Session":
            vals = list(self._sessions)
            cur = self.ses_menu.get()
            if vals:
                i = vals.index(cur) if cur in vals else 0
                i = min(max(i - n, 0), len(vals) - 1)        # list is newest first: ◀ = older
                self.ses_menu.set(vals[i])
                self.generate()
            return
        try:
            d = date.fromisoformat(self.d_from.get())
        except ValueError:
            d = date.today()
        p = self.period.get()
        if p == "Monthly":
            self.d_from.set(fd.add_months(d.replace(day=1), n).isoformat())
        else:
            self.d_from.set((d + timedelta(days=n)).isoformat())
        if p == "Custom":
            try:
                e = date.fromisoformat(self.d_to.get()) + timedelta(days=n)
                self.d_to.set(e.isoformat())
            except ValueError:
                pass
        else:
            self._period_changed(p)
        self.generate()

    def _date_typed(self):
        if self.period.get() == "Daily":
            self.d_to.set(self.d_from.get())
        elif self.period.get() == "Monthly":
            self._period_changed("Monthly")

    # ---- filters ----
    def refresh(self):
        self._routes = {r["name"]: r["id"] for r in db.get_routes()}
        self._shops_all = db.get_shops()
        self._sups = {s["name"]: s["id"] for s in db.get_suppliers_simple()}
        self._cats = {c["name"]: c["id"] for c in fd.get_expense_categories()}
        self._loans = {f'{l["loan_no"]} {l["name"]}': l["id"] for l in fd.get_loans()}
        self._fill("route", [ALL] + list(self._routes))
        self._srs = {r["name"]: r["id"] for r in db.get_sales_reps()}
        self._srs["Unassigned (no SR)"] = 0
        self._fill("sr", [ALL] + list(self._srs))
        self._fill_shops()
        self._fill("supplier", [ALL] + list(self._sups))
        self._fill("category", [ALL] + list(self._cats))
        self._fill("loan", [ALL] + list(self._loans))
        self._fill("allocation", [ALL, "Current Session Expenses", "Monthly Overheads"])
        self._fill("cheque_dir", [ALL, "Received (from shops)", "Issued (by us)"])
        self._sessions = {db.session_label(x): x["id"] for x in db.get_sessions()}
        vals = list(self._sessions) or ["— no sessions —"]
        cur = self.ses_menu.get()
        self.ses_menu.configure(values=vals)
        self.ses_menu.set(cur if cur in self._sessions else vals[0])
        self._fill("cheque_status", [ALL, "Pending", "Cleared", "Bounced"])

    def _fill(self, key, values):
        m = self.flt[key]
        cur = m.get()
        m.configure(values=values)
        m.set(cur if cur in values else ALL)

    def _fill_shops(self):
        rid = self._routes.get(self.flt["route"].get())
        self._shops = {f'{s["name"]} ({s["route"]})': s["id"] for s in self._shops_all
                       if not rid or s["route_id"] == rid}
        self._fill("shop", [ALL] + list(self._shops))

    def _route_changed(self, _v):
        self._fill_shops()

    def _type_changed(self, name):
        used = self.fr.REPORTS[name][1]
        # only the filters this report uses are shown (keeps the bar narrow)
        for key, m in self.flt.items():
            m.master.pack_forget()
        for key, m in self.flt.items():
            if key in used:
                m.configure(state="normal")
                m.master.pack(side="left", padx=(0, 8))
        on = "dates" in used
        self.period.configure(state="normal" if on else "disabled")
        if self.period.get() == "Session" and "session" not in used:
            self.period.set("Monthly")
            self._period_changed("Monthly")
        if "session_only" in used:               # Session Financial Report: always per session
            self.period.set("Session")
            self.period.configure(state="disabled")
        self._sync_period_widgets()

    def _sync_period_widgets(self):
        used = self.fr.REPORTS[self.type_menu.get()][1]
        ses = self.period.get() == "Session"
        # Session period: the session picker takes the place of From / To
        for w in (self.d_from, self.d_to, self.ses_menu):
            w.master.pack_forget()
        for w in ((self.ses_menu,) if ses else (self.d_from, self.d_to)):
            w.master.pack(side="left", padx=(0, 8))
        for w in (self.d_from, self.d_to):
            w.configure_state("dates" in used and not ses)
        self.ses_menu.configure(state="normal" if ses and "session" in used else "disabled")
        self.ses_menu.label.configure(text_color=("gray10", "gray90") if ses else "gray60")

    def _filters(self):
        cd = self.flt["cheque_dir"].get()
        cs = self.flt["cheque_status"].get()
        ses = self.period.get() == "Session"
        al = self.flt["allocation"].get()
        return {"date_from": self.d_from.get(), "date_to": self.d_to.get(),
                "session_id": self._sessions.get(self.ses_menu.get()) if ses else None,
                "allocation": {"Current Session Expenses": "SESSION", "Monthly Overheads": "MONTHLY"}.get(al)
                if not ses else None,
                "route_id": self._routes.get(self.flt["route"].get()), "shop_id": self._shops.get(self.flt["shop"].get()),
                "sr_id": self._srs.get(self.flt["sr"].get()),
                "supplier_id": self._sups.get(self.flt["supplier"].get()),
                "category_id": self._cats.get(self.flt["category"].get()), "loan_id": self._loans.get(self.flt["loan"].get()),
                "cheque_dir": {"Received (from shops)": "IN", "Issued (by us)": "OUT"}.get(cd),
                "cheque_status": None if cs == ALL else cs.upper()}

    def _filter_text(self):
        used = self.fr.REPORTS[self.type_menu.get()][1]
        if self.period.get() == "Session" and "session" in used:
            parts = [self.ses_menu.get()]
        else:
            parts = [f"{self.d_from.get()} to {self.d_to.get()}"] if "dates" in used else []
        labels = {"route": "Route", "sr": "SR", "shop": "Shop", "supplier": "Supplier", "category": "Category", "loan": "Loan",
                  "allocation": "Allocation", "cheque_dir": "Cheques", "cheque_status": "Status"}
        parts += [f"{labels[k]}: {m.get()}" for k, m in self.flt.items() if k in used and m.get() != ALL]
        return " · ".join(parts) or "All records"

    # ---- run / show ----
    def generate(self):
        from reports_center_view import fmt
        self._fmt = fmt
        name = self.type_menu.get()
        try:
            res = self.fr.run(name, self._filters())
        except db.ValidationError as e:
            messagebox.showwarning("Financial Reports", str(e), parent=self)
            return
        self._result, self._name, self._ftext = res, name, self._filter_text()
        if self.table is not None:
            self.table.destroy()
        cols = [(k, h, w, "w" if kind == "text" else ("center" if kind == "date" else "e"))
                for k, h, kind, w in res["columns"]]
        self.table = Table(self.holder, cols, shrink=False)
        self.table.grid(row=0, column=0, sticky="nsew")
        tv = self.table.tree
        tv.tag_configure("sub", font=("Segoe UI", 11, "bold"))
        tv.tag_configure("subneg", font=("Segoe UI", 11, "bold"), foreground=BAD)
        xs = ctk.CTkScrollbar(self.holder, orientation="horizontal", command=tv.xview)
        tv.configure(xscrollcommand=xs.set)
        xs.grid(row=1, column=0, sticky="ew")
        kinds = {k: kind for k, _, kind, _ in res["columns"]}
        rows = res["rows"]

        def tag(r):
            if r.get("_subtotal"):
                return "subneg" if (r.get("amount") or 0) < 0 else "sub"
            return None
        self.table.load([tuple(fmt(r.get(k), kinds[k]) for k in kinds) for r in rows], iid_key=lambda n: n,
                        tag_fn=lambda n: tag(rows[n]))
        import clean_report
        clean_report.mark_totals(self.table, res, rows)
        tv.tag_configure("total", foreground="#1F1F1F")
        for n, r in enumerate(rows):                 # a negative subtotal keeps its red figure on the band
            if r.get("_subtotal") and (r.get("amount") or 0) < 0:
                tv.item(n, tags=("total", "totalneg"))
        tv.tag_configure("totalneg", foreground=BAD)
        self.footer.show(res["summary"], fmt)
        self.note.configure(text=res.get("note") or "")
        self.header.configure(text=f"   {name}   ·   {res.get('header') or self._ftext}")
        self.count.configure(text=f"{sum(1 for r in rows if not r.get('_subtotal'))} row(s)")
        # extra breakdown tables (e.g. Route Cash Handover & Shortages in the Session Financial Report)
        for w in self.sub_tables:
            w.destroy()
        self.sub_tables = []
        for i, (title, sub) in enumerate(res.get("tables") or []):
            box = ctk.CTkFrame(self.holder, fg_color="transparent")
            box.grid(row=2 + i, column=0, sticky="nsew", pady=(8, 0))
            self.holder.grid_rowconfigure(2 + i, weight=2)
            box.grid_columnconfigure(0, weight=1)
            box.grid_rowconfigure(1, weight=1)
            tot = "   ·   ".join(f"{lab}: {fmt(v, k)}" for lab, v, k in sub.get("summary", []))
            ctk.CTkLabel(box, text=f"{title}   —   {tot}", font=ctk.CTkFont(weight="bold"), anchor="w",
                         text_color=("#1F3A5F", "#9CC3F0")).grid(row=0, column=0, sticky="ew")
            scols = [(k, h, w, "w" if kind == "text" else ("center" if kind == "date" else "e"))
                     for k, h, kind, w in sub["columns"]]
            t = Table(box, scols, shrink=False)
            t.grid(row=1, column=0, sticky="nsew")
            t.tree.configure(height=4)
            sx = ctk.CTkScrollbar(box, orientation="horizontal", command=t.tree.xview)
            t.tree.configure(xscrollcommand=sx.set)
            sx.grid(row=2, column=0, sticky="ew")
            t.tree.tag_configure("sub", font=("Segoe UI", 11, "bold"))
            sk = {k: kind for k, _, kind, _ in sub["columns"]}
            srows = sub["rows"]
            t.load([tuple(fmt(r.get(k), sk[k]) for k in sk) for r in srows], iid_key=lambda n: n,
                   tag_fn=lambda n: None if srows[n].get("_subtotal") else
                   ("alert" if (srows[n].get("shortage") or 0) > 0 else None))
            clean_report.mark_totals(t, sub, srows)
            self.sub_tables.append(box)

    def _export(self):
        import os
        from datetime import datetime
        from tkinter import filedialog
        import reports
        import reports_center as rc
        import deps
        import printing as pr
        if not self._result:
            messagebox.showinfo("Export", "Generate a report first.", parent=self)
            return
        folder = os.path.join(reports.REPORT_DIR, "Finance")
        os.makedirs(folder, exist_ok=True)
        safe = "".join(ch if ch.isalnum() else "_" for ch in self._name).strip("_")
        while "__" in safe:
            safe = safe.replace("__", "_")
        path = filedialog.asksaveasfilename(parent=self, title="Export to Excel", initialdir=folder,
                                            initialfile=f"{safe}_{datetime.now():%Y%m%d_%H%M}.xlsx",
                                            defaultextension=".xlsx", filetypes=[("Excel workbook", "*.xlsx")])
        if not path:
            return
        try:
            deps.with_install(self, lambda: rc.export_xlsx(path, self._name, self._ftext, self._result), "Excel export")
        except reports.ReportError as e:
            messagebox.showwarning("Export", str(e), parent=self)
            return
        if messagebox.askyesno("Export", f"Saved:\n{path}\n\nOpen it now?", parent=self):
            try:
                pr.open_file(path)
            except OSError as e:
                messagebox.showwarning("Export", str(e), parent=self)


# =========================================================================== #
# The window
# =========================================================================== #
class FinanceWindow(ctk.CTkToplevel):
    def __init__(self, master, on_data_changed=None, open_sessions=None, open_alerts=None):
        super().__init__(master)
        self.on_data_changed = on_data_changed      # tells the main app (shop ledgers etc. refresh)
        self.title("Dinith Farm — Finance & Accounts")
        self.geometry("1280x780")
        self.minsize(1150, 700)
        self.after(150, self._maximise)
        style_treeview()
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        side = ctk.CTkFrame(self, width=232, corner_radius=0, fg_color=NAVY)
        side.grid(row=0, column=0, sticky="nsw")
        side.grid_propagate(False)
        side.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(side, text="Finance & Accounts", text_color="white",
                     font=ctk.CTkFont(size=19, weight="bold")).grid(row=0, column=0, padx=16, pady=(18, 0), sticky="w")
        ctk.CTkLabel(side, text="Dinith Farm", text_color="#AFC3DB").grid(row=1, column=0, padx=16, pady=(0, 10),
                                                                         sticky="w")

        right = ctk.CTkFrame(self, fg_color="transparent")
        right.grid(row=0, column=1, sticky="nsew", padx=22, pady=(12, 18))
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(2, weight=1)
        self.session_bar = SessionBar(right, accent=NAVY, on_click=open_sessions,
                                      button_text="Session End ›" if open_sessions else "")
        self.session_bar.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self.notify_bar = NotificationBar(right, open_alerts or (lambda tab: None), accent=NAVY)
        self.notify_bar.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        content = ctk.CTkFrame(right, fg_color="transparent")
        content.grid(row=2, column=0, sticky="nsew")
        content.grid_columnconfigure(0, weight=1)
        content.grid_rowconfigure(0, weight=1)

        self.pages = {
            "Route Sale Settlements": SettlementsView(content, self),
            "Shop Due Ledger": ShopDueView(content, self),
            "SR Shortage Ledger": SRShortageView(content, self),
            "Cheque Tracker (Incoming)": ChequeTrackerView(content, self, "IN"),
            "Operating Expenses": ExpensesView(content, self),
            "Bank Loans": LoansView(content, self),
            "Staff Loan Cash Flows": StaffLoanFlowsView(content, self),
            "Supplier GRNs": SupplierGRNView(content, self),
            "Supplier Payables": SupplierPayablesView(content, self),
            "Cheque Tracker (Outgoing)": ChequeTrackerView(content, self, "OUT"),
            "Financial Reports": FinancialReportsView(content, self),
        }
        sections = [
            ("1 · INCOMING & EXPENSES", ["Route Sale Settlements", "Shop Due Ledger", "SR Shortage Ledger",
                                         "Cheque Tracker (Incoming)", "Operating Expenses", "Bank Loans",
                                         "Staff Loan Cash Flows"]),
            ("2 · OUTGOING SUPPLIER PAYMENTS", ["Supplier GRNs", "Supplier Payables", "Cheque Tracker (Outgoing)"]),
            ("3 · REPORTS", ["Financial Reports"]),
        ]
        self.nav = {}
        # page list scrolls and fills all the height between the title and the alert / Refresh button
        navf = ctk.CTkScrollableFrame(side, fg_color=NAVY, corner_radius=0, scrollbar_button_color=NAVY_HOVER,
                                      scrollbar_button_hover_color=NAVY_DARK)
        navf.grid(row=2, column=0, sticky="nsew")
        navf.grid_columnconfigure(0, weight=1)
        side.grid_rowconfigure(2, weight=1)
        row = 0
        for title, names in sections:
            ctk.CTkLabel(navf, text=title, text_color="#AFC3DB", anchor="w",
                         font=ctk.CTkFont(size=11, weight="bold")).grid(row=row, column=0, sticky="ew", padx=10,
                                                                        pady=(14, 2))
            row += 1
            for name in names:
                page = self.pages[name]
                page.grid(row=0, column=0, sticky="nsew")
                btn = ctk.CTkButton(navf, text=name, anchor="w", height=32, corner_radius=8, fg_color="transparent",
                                    hover_color=NAVY_HOVER, text_color="white", command=lambda n=name: self.show(n))
                btn.grid(row=row, column=0, sticky="ew", padx=(4, 2), pady=1)
                self.nav[name] = btn
                row += 1
        self.alert = ctk.CTkLabel(side, text="", text_color="#FFD27A", justify="left", anchor="w", wraplength=200)
        self.alert.grid(row=3, column=0, sticky="ew", padx=16, pady=(6, 6))
        ctk.CTkButton(side, text="⟳ Refresh", fg_color=NAVY_DARK, hover_color=NAVY_HOVER,
                      command=self.refresh_current).grid(row=4, column=0, sticky="ew", padx=14, pady=(0, 14))
        self.current = None
        self._last_focus_refresh = 0
        self.bind("<FocusIn>", self._focus_in, add="+")
        self.show("Route Sale Settlements")

    def _focus_in(self, event):
        # coming back from the main window (new reconciliation, GRN…): show fresh figures
        import time
        if event.widget is self and time.time() - self._last_focus_refresh > 2:
            self._last_focus_refresh = time.time()
            self.refresh_current()

    def _maximise(self):
        try:
            self.state("zoomed")
        except Exception:
            pass

    def show(self, name):
        self.current = name
        page = self.pages[name]
        page.refresh()
        page.tkraise()
        for n, b in self.nav.items():
            b.configure(fg_color=NAVY_DARK if n == name else "transparent")
        self.session_bar.refresh()
        self.notify_bar.refresh()
        self._update_alert()

    def refresh_current(self):
        if self.current:
            self.pages[self.current].refresh()
        self.session_bar.refresh()
        self.notify_bar.refresh()
        self._update_alert()

    def _update_alert(self):
        ins, outs = fd.cheque_summary("IN"), fd.cheque_summary("OUT")
        lines = []
        if ins["today"] or ins["overdue"]:
            lines.append(f"⚠ Shop cheques to bank: Rs. {money(ins['today'] + ins['overdue'])}")
        if outs["today"] or outs["overdue"]:
            lines.append(f"⚠ Our cheques due: Rs. {money(outs['today'] + outs['overdue'])}")
        self.alert.configure(text="\n".join(lines))

    def data_changed(self):
        """A payment / cheque change here: refresh this window and tell the main app."""
        self.refresh_current()
        if self.on_data_changed:
            try:
                self.on_data_changed()
            except Exception as e:
                print("main refresh:", e)
