"""Own Shops — Day Sales & Closing Stock (count-based), Customer Bills, Shop Finance,
Day Cash Handover / Close Day, and Own Shop Reports panels.

Used by own_shops_window.OwnShopsWindow. Every panel works on ONE shop (win.shop) except the reports,
which can show a single Own Shop or All Own Shops Combined.
"""

import os
from datetime import date, datetime
from tkinter import messagebox, filedialog
import customtkinter as ctk

import database as db
import own_shops_db as osd
from ui_common import (pq, unit_of, unit_totals, apply_unit, Table, EditableTable, AutoCompleteEntry, SearchSelect, DateEntry, BankSelect, section_font,
                       money, kg, stat_card, DANGER, DANGER_HOVER, add_input_rule, show_invalid)

TEAL = "#00695C"
TEAL_HOVER = "#004D40"
MODES = {"Individual Customer Bill": "BILL", "Daily Counter Summary": "SUMMARY"}
COUNT_VIEW = "Day Sales & Closing Stock"
BILLS_VIEW = "Customer Bills (Credit / Cheque / Card customers)"
SALES_TAB = "Day Sales & Closing Stock"
HANDOVER_TAB = "Day Cash Handover / Close Day"
NO_KEEPER = "— choose shopkeeper —"


def _num(text, what="Value"):
    try:
        return float(str(text).replace(",", "").strip() or 0)
    except ValueError:
        raise db.ValidationError(f"{what} must be a number.")


def _warn(parent, title, msg):
    messagebox.showwarning(title, msg, parent=parent)


# =========================================================================== #
# Daily Shop Sales & Stock Balancing
# =========================================================================== #
def _summary_fmt(v, kind):
    """Report summary values: kg totals as numbers, mixed kg + packet totals as their text, pkt counts as N pkt."""
    if not isinstance(v, (int, float)):
        return str(v)
    if kind == "pkt":
        return f"{int(round(v)):,} pkt"
    return kg(v) if kind == "kg" else money(v) if kind == "money" else f"{v:,}"


class SalesPanel(ctk.CTkFrame):
    def __init__(self, master, win):
        super().__init__(master, fg_color="transparent")
        self.win = win
        self.lines = []
        self._actuals = {}
        self._stock = {}
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        self.switch = ctk.CTkSegmentedButton(self, values=[COUNT_VIEW, BILLS_VIEW], command=self._show,
                                             selected_color=TEAL, selected_hover_color=TEAL_HOVER,
                                             font=ctk.CTkFont(size=13, weight="bold"))
        self.switch.grid(row=0, column=0, sticky="w", pady=(0, 8))
        self.rec = ctk.CTkFrame(self, fg_color="transparent")
        self.cnt = ctk.CTkFrame(self, fg_color="transparent")
        for f in (self.rec, self.cnt):
            f.grid(row=1, column=0, sticky="nsew")
        self._cdata = {"lines": [], "totals": {}}
        self._clines = {}
        self._build_record(self.rec)
        self._build_count(self.cnt)
        self.switch.set(COUNT_VIEW)
        self._show(COUNT_VIEW)

    def _show(self, name):
        (self.cnt if name == COUNT_VIEW else self.rec).tkraise()
        if name == COUNT_VIEW and self.win.shop:
            self.load_count()

    def set_shop(self):
        self.lines, self._actuals = [], {}
        self._reset_payments()
        self.refresh()

    def refresh(self):
        if not self.win.shop:
            return
        self._stock = {r["product_id"]: r for r in osd.get_shop_stock(self.win.shop["id"])}
        self._render()
        self._refresh_day()
        self.load_count()

    def unsaved(self):
        return bool(self.lines)

    # ---------------- record sales ----------------
    def _build_record(self, t):
        t.grid_columnconfigure(0, weight=11, uniform="r")
        t.grid_columnconfigure(1, weight=9, uniform="r")
        t.grid_rowconfigure(0, weight=1)
        form = ctk.CTkFrame(t)
        form.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        form.grid_columnconfigure(0, weight=1)
        form.grid_rowconfigure(4, weight=1)

        r0 = ctk.CTkFrame(form, fg_color="transparent")
        r0.grid(row=0, column=0, sticky="ew", padx=12, pady=(10, 0))
        ctk.CTkLabel(r0, text="Record as").grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(r0, text="Date").grid(row=0, column=1, sticky="w", padx=(10, 0))
        self.cust_lbl = ctk.CTkLabel(r0, text="Customer (needed for credit)")
        self.cust_lbl.grid(row=0, column=2, sticky="w", padx=(10, 0))
        self.mode = ctk.CTkSegmentedButton(r0, values=list(MODES), command=lambda _: self._mode_changed(),
                                           selected_color=TEAL, selected_hover_color=TEAL_HOVER)
        self.mode.set("Individual Customer Bill")
        self.mode.grid(row=1, column=0, sticky="w")
        self.day = DateEntry(r0, command=self._refresh_day)
        self.day.set(date.today().isoformat())
        self.day.grid(row=1, column=1, sticky="w", padx=(10, 0))
        self.customer = ctk.CTkEntry(r0, width=170, placeholder_text="Walk-in customer")
        self.customer.grid(row=1, column=2, sticky="w", padx=(10, 0))

        bar = ctk.CTkFrame(form, fg_color="transparent")
        bar.grid(row=1, column=0, sticky="ew", padx=12, pady=(8, 0))
        bar.grid_columnconfigure(0, weight=1)
        self._bar_lbls = []
        for c, txt in enumerate(("Product in this shop", "Qty (kg)", "Price Rs./kg", "Disc. Rs.")):
            lb = ctk.CTkLabel(bar, text=txt)
            lb.grid(row=0, column=c, sticky="w", padx=(0 if c == 0 else 6, 0))
            self._bar_lbls.append(lb)
        self.product = AutoCompleteEntry(bar, get_items=self._items, on_select=self._chosen,
                                         placeholder_text="Type to search this shop's stock…")
        self.product.grid(row=1, column=0, sticky="ew")
        self.qty = add_input_rule(ctk.CTkEntry(bar, width=80, placeholder_text="0.000"), "kg")
        self.price = add_input_rule(ctk.CTkEntry(bar, width=90, placeholder_text="0.00"), "money")
        self.disc = add_input_rule(ctk.CTkEntry(bar, width=75, placeholder_text="0.00"), "money")
        for c, e in enumerate((self.qty, self.price, self.disc), 1):
            e.grid(row=1, column=c, padx=(6, 0))
            e.bind("<Return>", lambda ev: self._add())
        ctk.CTkButton(bar, text="Add ↵", width=60, fg_color=TEAL, hover_color=TEAL_HOVER,
                      command=self._add).grid(row=1, column=4, padx=(6, 0))
        self.avail = ctk.CTkLabel(form, text="", text_color="gray", anchor="w")
        self.avail.grid(row=2, column=0, sticky="ew", padx=12)
        ctk.CTkLabel(form, text="Double-click Qty, Price or Disc. to change a line · Delete removes it",
                     text_color="gray", font=ctk.CTkFont(size=11), anchor="w").grid(row=3, column=0, sticky="ew",
                                                                                    padx=12)
        self.table = EditableTable(
            form, [("id", "ID", 65, "center"), ("name", "Product", 150, "w"), ("qty", "Qty", 85, "e"),
                   ("price", "Price", 110, "e"), ("disc", "Disc.", 75, "e"), ("tot", "Line Total", 100, "e")],
            editable=["qty", "price", "disc"], get_value=self._value, on_edit=self._edit,
            on_error=lambda m: _warn(self, "Shop Sale", m))
        self.table.grid(row=4, column=0, sticky="nsew", padx=12, pady=(2, 0))
        self.table.tree.bind("<Delete>", lambda e: self._remove())

        tot = ctk.CTkFrame(form, fg_color="transparent")
        tot.grid(row=5, column=0, sticky="ew", padx=12, pady=(6, 0))
        tot.grid_columnconfigure(3, weight=1)
        ctk.CTkButton(tot, text="Remove", width=70, fg_color="transparent", border_width=1,
                      text_color=("gray20", "gray80"), command=self._remove).grid(row=0, column=0)
        ctk.CTkLabel(tot, text="Bill Discount Rs.").grid(row=0, column=1, padx=(12, 4))
        self.bill_disc = add_input_rule(ctk.CTkEntry(tot, width=85, placeholder_text="0.00"), "money")
        self.bill_disc.grid(row=0, column=2)
        self.bill_disc.bind("<KeyRelease>", lambda e: self._totals())
        self.tot_lbl = ctk.CTkLabel(tot, text="", font=ctk.CTkFont(size=14, weight="bold"), anchor="e")
        self.tot_lbl.grid(row=0, column=3, sticky="e")

        pay = ctk.CTkFrame(form, corner_radius=8, fg_color=("#E0F2F1", "#1E3330"))
        pay.grid(row=6, column=0, sticky="ew", padx=12, pady=(8, 0))
        ctk.CTkLabel(pay, text="Collected as", font=ctk.CTkFont(weight="bold")).grid(row=0, column=0, sticky="w",
                                                                                     padx=10, pady=(6, 0))
        heads = ("Card / Bank Transfer", "Cheque Rs.", "Bank", "Cheque No.", "Cheque Date", "Customer Credit")
        for c, h in enumerate(heads):
            ctk.CTkLabel(pay, text=h, font=ctk.CTkFont(size=11)).grid(row=1, column=c, sticky="w", padx=(10, 0))
        self.card = add_input_rule(ctk.CTkEntry(pay, width=105, placeholder_text="0.00"), "money")
        self.chq = add_input_rule(ctk.CTkEntry(pay, width=90, placeholder_text="0.00"), "money")
        self.bank = BankSelect(pay, width=150)
        self.chq_no = add_input_rule(ctk.CTkEntry(pay, width=85, placeholder_text="6 digits"), "cheque")
        self.chq_date = DateEntry(pay, width=95)
        self.chq_date.set(date.today().isoformat())
        self.credit = add_input_rule(ctk.CTkEntry(pay, width=95, placeholder_text="0.00"), "money")
        for c, w in enumerate((self.card, self.chq, self.bank, self.chq_no, self.chq_date, self.credit)):
            w.grid(row=2, column=c, sticky="w", padx=(10, 0), pady=(0, 8))
        for e in (self.card, self.chq, self.credit):
            e.bind("<KeyRelease>", lambda ev: self._totals())
        self.cash_lbl = ctk.CTkLabel(pay, text="", font=ctk.CTkFont(size=15, weight="bold"), text_color=TEAL)
        self.cash_lbl.grid(row=3, column=0, columnspan=6, sticky="w", padx=10, pady=(0, 8))

        foot = ctk.CTkFrame(form, fg_color="transparent")
        foot.grid(row=7, column=0, sticky="ew", padx=12, pady=(8, 10))
        foot.grid_columnconfigure(0, weight=1)
        self.notes = ctk.CTkEntry(foot, placeholder_text="Notes (optional)")
        self.notes.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self.save_btn = ctk.CTkButton(foot, text="Save Sale", width=200, height=38, fg_color=TEAL,
                                      hover_color=TEAL_HOVER, font=ctk.CTkFont(size=14, weight="bold"),
                                      command=self._save)
        self.save_btn.grid(row=0, column=1)

        right = ctk.CTkFrame(t, fg_color="transparent")
        right.grid(row=0, column=1, sticky="nsew")
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(1, weight=1)
        self.day_title = ctk.CTkLabel(right, text="Sales on this shop day", font=section_font(), anchor="w")
        self.day_title.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self.day_table = Table(right, [("no", "Sale No.", 88, "center"), ("type", "Date", 80, "center"),
                                       ("cust", "Customer", 100, "w"), ("kg", "kg", 62, "e"),
                                       ("net", "Net (Rs.)", 88, "e"), ("cash", "Cash", 82, "e"),
                                       ("other", "Card+Chq", 80, "e"), ("cr", "Credit", 72, "e")])
        self.day_table.grid(row=1, column=0, sticky="nsew")
        self.day_table.tree.tag_configure("void", foreground="gray")
        self.day_table.tree.bind("<<TreeviewSelect>>", lambda e: self._show_sale())
        self.sale_info = ctk.CTkLabel(right, text="", text_color="gray", anchor="w", justify="left", wraplength=480)
        self.sale_info.grid(row=2, column=0, sticky="ew", pady=(6, 0))
        rb = ctk.CTkFrame(right, fg_color="transparent")
        rb.grid(row=3, column=0, sticky="ew", pady=(6, 0))
        rb.grid_columnconfigure(0, weight=1)
        self.day_tot = ctk.CTkLabel(rb, text="", font=ctk.CTkFont(weight="bold"), anchor="w")
        self.day_tot.grid(row=0, column=0, sticky="w")
        ctk.CTkButton(rb, text="Cancel Sale", width=110, fg_color=DANGER, hover_color=DANGER_HOVER,
                      command=self._void).grid(row=0, column=1)
        self._mode_changed()

    def _mode(self):
        return MODES[self.mode.get()]

    def _mode_changed(self):
        bill = self._mode() == "BILL"
        self.cust_lbl.configure(text="Customer (needed for credit)" if bill else "Credit customers (optional)")
        self.customer.configure(placeholder_text="Walk-in customer" if bill else "e.g. names on credit")
        self.save_btn.configure(text="Save Customer Bill" if bill else "Save Counter Summary")

    def _left(self, pid, exclude=None):
        used = sum(l["quantity_kg"] for i, l in enumerate(self.lines) if l["product_id"] == pid and i != exclude)
        r = self._stock.get(pid)
        return round((r["quantity_kg"] if r else 0) - used, 3)

    def _items(self):
        return [(pid, f'{pid}   {r["product"]}   — {pq(self._left(pid), pid)} · Rs. {money(r["retail_price"])}'
                      f'/{db.unit_abbr(unit_of(pid))}',
                 f'{pid} {r["product"]} {r["category"]}')
                for pid, r in self._stock.items() if r["quantity_kg"] > 0.0005]

    def _chosen(self, pid):
        r = self._stock[pid]
        self.price.delete(0, "end")
        self.price.insert(0, f'{r["retail_price"]:.2f}')
        left = self._left(pid)
        u = unit_of(pid)
        self._bar_lbls[1].configure(text=f"Qty ({db.unit_abbr(u)})")
        self._bar_lbls[2].configure(text=f"Price {db.price_unit(u)}")
        apply_unit(u, qty_entry=self.qty)
        self.avail.configure(text=f'{r["product"]}: {pq(left, pid)} in this shop · retail Rs. '
                                  f'{money(r["retail_price"])}/{db.unit_abbr(u)}', text_color="#C62828" if left <= 0 else "gray")
        self.qty.focus_set()

    def _check(self, pid, q, exclude=None):
        q = db.check_qty(q, unit_of(pid))               # whole packets for Packet items
        left = self._left(pid, exclude)
        if q > left + 1e-9:
            raise db.ValidationError(f"Only {pq(max(left, 0), pid)} of {pid} is in this shop.")
        return q

    def _add(self):
        pid = self.product.selected_key
        try:
            if not pid or pid not in self._stock:
                raise db.ValidationError("Pick a product this shop has in stock.")
            q = self._check(pid, self.qty.get().strip() or "0")
            price = round(_num(self.price.get(), "Price"), 2)
            disc = round(_num(self.disc.get(), "Discount"), 2)
            if price < 0 or disc < 0:
                raise db.ValidationError("Price and discount can't be negative.")
            if disc > q * price + 0.001:
                raise db.ValidationError("The discount is more than the line value.")
        except db.ValidationError as e:
            _warn(self, "Shop Sale", str(e))
            return
        self.lines.append({"product_id": pid, "name": self._stock[pid]["product"], "quantity_kg": q,
                           "unit_price": price, "discount": disc})
        self.product.clear()
        for e in (self.qty, self.price, self.disc):
            e.delete(0, "end")
        self.avail.configure(text="")
        self._render()
        self.product.focus_set()

    def _value(self, iid, key):
        l = self.lines[int(iid)]
        return {"qty": f'{l["quantity_kg"]:g}', "price": f'{l["unit_price"]:.2f}', "disc": f'{l["discount"]:.2f}'}[key]

    def _edit(self, iid, key, text):
        i = int(iid)
        l = self.lines[i]
        if key == "qty":
            v = self._check(l["product_id"], text, exclude=i)
        else:
            v = round(_num(text, {"price": "Price", "disc": "Discount"}[key]), 2)
        if key == "qty":
            if l["discount"] > v * l["unit_price"] + 0.001:
                raise db.ValidationError("The discount would be more than the line value.")
            l["quantity_kg"] = v
        elif v < 0:
            raise db.ValidationError("Can't be negative.")
        elif key == "price":
            if l["discount"] > l["quantity_kg"] * v + 0.001:
                raise db.ValidationError("The discount would be more than the line value.")
            l["unit_price"] = v
        else:
            if v > l["quantity_kg"] * l["unit_price"] + 0.001:
                raise db.ValidationError("The discount is more than the line value.")
            l["discount"] = v
        self._render()

    def _remove(self):
        sel = self.table.selected()
        if sel is not None:
            del self.lines[int(sel)]
            self._render()

    def _render(self):
        self.table.load([(l["product_id"], l["name"], pq(l["quantity_kg"], l["product_id"]),
                          f'{money(l["unit_price"])} {db.price_unit(unit_of(l["product_id"]))}',
                          money(l["discount"]), money(l["quantity_kg"] * l["unit_price"] - l["discount"]))
                         for l in self.lines], iid_key=lambda n: n)
        self._totals()

    def _calc(self):
        sub = round(sum(l["quantity_kg"] * l["unit_price"] for l in self.lines), 2)
        ld = round(sum(l["discount"] for l in self.lines), 2)
        try:
            bd = round(_num(self.bill_disc.get(), "Bill discount"), 2)
        except db.ValidationError:
            bd = 0.0
        net = round(sub - ld - bd, 2)
        vals = {}
        for k, e in (("card", self.card), ("cheque", self.chq), ("credit", self.credit)):
            try:
                vals[k] = round(_num(e.get()), 2)
            except db.ValidationError:
                vals[k] = 0.0
        cash = round(net - sum(vals.values()), 2)
        return sub, ld, bd, net, vals, cash

    def _totals(self):
        sub, ld, bd, net, vals, cash = self._calc()
        if not self.lines:
            self.tot_lbl.configure(text="No products yet")
            self.cash_lbl.configure(text="")
            return
        kgs = unit_totals(self.lines, "quantity_kg")
        self.tot_lbl.configure(text=f"{kgs} · Subtotal {money(sub)} − Disc. {money(ld + bd)} = "
                                    f"Net Rs. {money(net)}")
        if cash < -0.004:
            self.cash_lbl.configure(text=f"Card + cheque + credit is Rs. {money(-cash)} more than the bill",
                                    text_color="#C62828")
        else:
            self.cash_lbl.configure(text=f"Cash (the rest)  Rs. {money(cash)}", text_color=TEAL)

    def _reset_payments(self):
        for e in (self.card, self.chq, self.credit, self.chq_no, self.bill_disc, self.notes, self.customer):
            e.delete(0, "end")
        self.bank.reset()
        self.chq_date.set(date.today().isoformat())

    def _save(self):
        if not self.win.shop:
            return
        if not self.lines:
            _warn(self, "Shop Sale", "Add at least one product.")
            return
        sub, ld, bd, net, vals, cash = self._calc()
        if cash < -0.004:
            _warn(self, "Shop Sale", "Card + cheque + credit is more than the bill.")
            return
        mode = self._mode()
        kind = "customer bill" if mode == "BILL" else "daily counter summary"
        if not messagebox.askyesno(
                "Shop Sale", f"Save this {kind} for {self.win.shop['name']}?\n\n"
                             f"{unit_totals(self.lines, 'quantity_kg')} · Net Rs. {money(net)}\n"
                             f"Cash {money(cash)} · Card {money(vals['card'])} · Cheque {money(vals['cheque'])} · "
                             f"Credit {money(vals['credit'])}\n\nThese quantities come off this shop's stock.", parent=self):
            return
        sold_txt = unit_totals(self.lines, "quantity_kg")
        try:
            res = osd.save_sale(self.win.shop["id"], mode, self.day.get(), self.lines, self.bill_disc.get(),
                                {"card": self.card.get(), "cheque": self.chq.get(), "credit": self.credit.get(),
                                 "cheque_bank": self.bank.get_bank(), "cheque_no": self.chq_no.get(),
                                 "cheque_date": self.chq_date.get()},
                                self.customer.get(), self.notes.get())
        except db.ValidationError as e:
            show_invalid(self, "Shop Sale", e, {"cheque_no": self.chq_no, "bank": self.bank,
                                                "cheque_date": self.chq_date, "customer": self.customer,
                                                "date": self.day})
            return
        self.lines = []
        self._reset_payments()
        self.win.after_change()
        messagebox.showinfo("Shop Sale", f"{res['sale_no']} saved ✓\n{sold_txt} · Net Rs. "
                                         f"{money(res['net_total'])} · Cash Rs. {money(res['cash'])}", parent=self)

    def _refresh_day(self):
        if not self.win.shop:
            return
        ses = osd.get_active_session(self.win.shop["id"])
        sales = osd.get_sales(session_id=ses["id"])
        self._day_sales = {str(s["id"]): s for s in sales}
        self.day_title.configure(text=f"Sales on {ses['day']} ({ses['day_label']})")
        self.day_table.load([(s["sale_no"], s["sale_date"][5:] + (" B" if s["mode"] == "BILL" else " Σ"),
                              ("✕ " if s["status"] == "VOID" else "") + (s["customer"] or "—"),
                              db.fmt_unit_totals((s["total_kg"] or 0) - (s.get("total_pkt") or 0), s.get("total_pkt") or 0),
                              money(s["net_total"]), money(s["cash"]),
                              money(s["card"] + s["cheque"]), money(s["credit"])) for s in sales],
                            iid_key=lambda n: str(sales[n]["id"]),
                            tag_fn=lambda n: "void" if sales[n]["status"] == "VOID" else None)
        ok = [s for s in sales if s["status"] == "OK"]
        okp = sum(s.get("total_pkt") or 0 for s in ok)
        self.day_tot.configure(text=f"{len(ok)} sale(s) · "
                                    f"{db.fmt_unit_totals(sum(s['total_kg'] or 0 for s in ok) - okp, okp)} · "
                                    f"Rs. {money(sum(s['net_total'] for s in ok))}")
        self.sale_info.configure(text="")

    def _show_sale(self):
        sid = self.day_table.selected()
        s = getattr(self, "_day_sales", {}).get(sid) if sid else None
        if not s:
            return
        items = osd.get_sale_items(s["id"])
        txt = "; ".join(f'{i["product"]} {pq(i["quantity_kg"], i["product_id"], i.get("unit_type_at_time"))} @ '
                        f'{money(i["unit_price"])}' for i in items)
        if s["cheque"] > 0:
            txt += f'\nCheque {s["cheque_no"]} · {s["cheque_bank"]} · {s["cheque_date"]} · Rs. {money(s["cheque"])}'
        if s["status"] == "VOID":
            txt += f'\nCancelled: {s["void_reason"] or "no reason given"}'
        self.sale_info.configure(text=f'{s["sale_no"]}: {txt}')

    def _void(self):
        sid = self.day_table.selected()
        s = getattr(self, "_day_sales", {}).get(sid) if sid else None
        if not s:
            messagebox.showinfo("Cancel Sale", "Select a sale first.", parent=self)
            return
        if s["status"] == "VOID":
            messagebox.showinfo("Cancel Sale", f"{s['sale_no']} is already cancelled.", parent=self)
            return
        dlg = ctk.CTkInputDialog(text=f"Cancel {s['sale_no']} (Rs. {money(s['net_total'])})?\n"
                                      "Its kg go back into this shop's stock.\n\nReason:", title="Cancel Sale")
        reason = dlg.get_input()
        if reason is None:
            return
        try:
            osd.void_sale(s["id"], reason)
        except db.ValidationError as e:
            _warn(self, "Cancel Sale", str(e))
            return
        self.win.after_change()

    # ---------------- count-based Day Sales & Closing Stock ----------------
    def _build_count(self, t):
        t.grid_columnconfigure(0, weight=1)
        t.grid_rowconfigure(2, weight=1)
        bar = ctk.CTkFrame(t, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew")
        self.c_ses = ctk.CTkLabel(bar, text="", font=ctk.CTkFont(size=15, weight="bold"), text_color=TEAL)
        self.c_ses.pack(side="left", padx=(0, 12))
        for txt, cmd, w in (("Clear Closing Counts", self._clear_closing, 150),
                            ("Reset Prices to Retail", self._reset_prices, 160),
                            ("Blanks = Sold Out (0)", self._blanks_zero, 170)):
            ctk.CTkButton(bar, text=txt, width=w, fg_color="transparent", border_width=1,
                          text_color=("gray20", "gray80"), command=cmd).pack(side="right", padx=(6, 0))
        ctk.CTkLabel(t, anchor="w", justify="left", text_color="gray",
                     text="Available Day Stock = Opening + Inward − Adjustments / Wastage.   Type the Closing "
                          "Physical Stock (what is left in the freezer at closing) — Sold = Available − Closing, "
                          "Sale Value = Sold × Session Price.\nSelect a product and type: Enter / ↓ = next product, "
                          "Tab = Session Price (pre-filled with the shop's retail price; change it if prices changed "
                          "today). Every entry is saved at once.").grid(row=1, column=0, sticky="ew", pady=(6, 4))
        self.c_table = EditableTable(
            t, [("id", "ID", 62, "center"), ("name", "Product", 150, "w"), ("open", "Opening", 88, "e"),
                ("in", "+ Inward", 82, "e"), ("adj", "− Adj./Wastage", 124, "e"),
                ("avail", "= Available", 124, "e"), ("bills", "On Bills", 100, "e"),
                ("closing", "Closing Physical", 140, "e"), ("sold", "Sold", 92, "e"),
                ("price", "Session Price", 150, "e"), ("value", "Sale Value (Rs.)", 125, "e")],
            editable=["closing", "price"], get_value=self._c_value, on_edit=self._c_edit, row_nav=True,
            on_error=lambda m: _warn(self, "Day Sales & Closing Stock", m))
        self.c_table.grid(row=2, column=0, sticky="nsew")
        light = ctk.get_appearance_mode() == "Light"
        self.c_table.tree.tag_configure("todo", background="#FFF8E1" if light else "#3E3420")
        self.c_table.tree.tag_configure("done", background="#E0F2F1" if light else "#1F3B37")
        self.c_table.tree.tag_configure("price", background="#E3F2FD" if light else "#1C2E40")
        foot = ctk.CTkFrame(t, corner_radius=10, fg_color=("#E0F2F1", "#1E3330"))
        foot.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        foot.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(foot, text="Total Day Sales Amount", font=section_font()).grid(
            row=0, column=0, sticky="w", padx=14, pady=(8, 0))
        self.c_total = ctk.CTkLabel(foot, text="Rs. 0.00", font=ctk.CTkFont(size=26, weight="bold"), text_color=TEAL)
        self.c_total.grid(row=1, column=0, sticky="w", padx=14, pady=(0, 8))
        self.c_info = ctk.CTkLabel(foot, text="", anchor="w", justify="left")
        self.c_info.grid(row=0, column=1, rowspan=2, sticky="w", padx=14)
        ctk.CTkButton(foot, text="Day Cash Handover ›", width=220, height=38, fg_color=TEAL,
                      hover_color=TEAL_HOVER, font=ctk.CTkFont(size=14, weight="bold"),
                      command=lambda: self.win.tabs.set(HANDOVER_TAB)).grid(row=0, column=2, rowspan=2, padx=14)

    def load_count(self, keep=False):
        if not self.win.shop or self.c_table._editor:
            return
        try:
            d = osd.get_session_sales(self.win.shop["id"])
        except db.ValidationError as e:
            _warn(self, "Day Sales & Closing Stock", str(e))
            return
        self._cdata = d
        self._clines = {l["product_id"]: l for l in d["lines"]}
        s = d["session"]
        self.c_ses.configure(text=f"Working Date {s['day']} ({s['day_label']})")
        self._render_count()

    def _render_count(self):
        lines = self._cdata["lines"]
        sel = self.c_table.selected()

        def tag(n):
            l = lines[n]
            if l["closing"] is None:
                return "todo" if abs(l["available"] - l["billed_kg"]) >= 0.0005 else None
            return "price" if l["price_changed"] else "done"
        rows = []
        for l in lines:
            Q = lambda v, _p=l["product_id"]: pq(v, _p)
            rows.append((l["product_id"], l["product"], Q(l["opening"]), Q(l["inward"]), Q(l["adj"]),
                         Q(l["available"]), Q(l["billed_kg"]) if l["billed_kg"] else "",
                         "" if l["closing"] is None else Q(l["closing"]), "" if l["sold"] is None else Q(l["sold"]),
                         f'{money(l["price"])} {db.price_unit(unit_of(l["product_id"]))}',
                         "" if l["value"] is None else money(l["value"])))
        self.c_table.load(rows, iid_key=lambda n: lines[n]["product_id"], tag_fn=tag)
        if sel and self.c_table.tree.exists(sel):
            self.c_table.tree.selection_set(sel)
            self.c_table.tree.see(sel)
        T = self._cdata["totals"]
        self.c_total.configure(text=f"Rs. {money(T['total'])}")
        todo = f"   ·   ⚠ {T['todo']} product(s) still to count (yellow)" if T["todo"] else "   ·   ✔ all counted"
        UT = lambda k: unit_totals([x for x in lines if x.get(k) is not None], k)   # kg and pkt kept apart
        bills = (f"\nIncludes {UT('billed_kg')} already on Customer Bills (Rs. {money(T['billed_value'])}) — "
                 "they keep their bill value." if T["billed_kg"] else "")
        self.c_info.configure(
            text=f"Available {UT('available')} − Closing {UT('closing')} = Sold {UT('sold')}"
                 f"   ·   counted {T['counted']} of {T['products']}{todo}{bills}",
            text_color="#E65100" if T["todo"] else ("gray10", "gray90"))

    def _c_value(self, iid, key):
        l = self._clines.get(iid) or {}
        v = l.get("closing") if key == "closing" else l.get("price")
        return "" if v is None else f"{v:g}"

    def _c_edit(self, pid, key, text):
        text = str(text).replace(",", "").strip()
        if key == "closing":
            osd.save_session_line(self.win.shop["id"], pid, closing=text)
        else:
            osd.save_session_line(self.win.shop["id"], pid, price=text)
        self.load_count()
        self.win.session_end.refresh()

    def _clear_closing(self):
        if not self.win.shop or not messagebox.askyesno("Day Sales & Closing Stock",
                                                        "Clear every Closing Physical Stock typed so far?", parent=self):
            return
        osd.clear_session_lines(self.win.shop["id"], closing_only=True)
        self.load_count()
        self.win.session_end.refresh()

    def _reset_prices(self):
        if not self.win.shop:
            return
        for pid, l in self._clines.items():
            if l["price_changed"]:
                osd.save_session_line(self.win.shop["id"], pid, price="")
        self.load_count()
        self.win.session_end.refresh()

    def _blanks_zero(self):
        if not self.win.shop:
            return
        blanks = [l for l in self._clines.values() if l["closing"] is None]
        if not blanks:
            return
        if not messagebox.askyesno("Day Sales & Closing Stock",
                                   f"Set Closing Physical Stock = 0 (fully sold) for {len(blanks)} product(s) "
                                   "not counted yet?", parent=self):
            return
        try:
            for l in blanks:
                osd.save_session_line(self.win.shop["id"], l["product_id"], closing="0")
        except db.ValidationError as e:
            _warn(self, "Day Sales & Closing Stock", str(e))
        self.load_count()
        self.win.session_end.refresh()


# =========================================================================== #
# Shop Finance (collections, petty cash & expenses, cash handover)
# =========================================================================== #
class FinancePanel(ctk.CTkFrame):
    def __init__(self, master, win):
        super().__init__(master, fg_color="transparent")
        self.win = win
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew")
        ctk.CTkLabel(bar, text="Shop day").pack(side="left")
        self.ses_sel = SearchSelect(bar, values=["—"], width=420, fg_color=TEAL, button_color=TEAL_HOVER,
                                    button_hover_color=TEAL_HOVER, command=lambda _: self.refresh())
        self.ses_sel.pack(side="left", padx=6)
        ctk.CTkButton(bar, text="Current Open Day", width=120, fg_color=TEAL, hover_color=TEAL_HOVER,
                      command=self.set_shop).pack(side="left")
        self.ses_state = ctk.CTkLabel(bar, text="", text_color="gray")
        self.ses_state.pack(side="left", padx=10)

        cards = ctk.CTkFrame(self, fg_color="transparent")
        cards.grid(row=1, column=0, sticky="ew", pady=(8, 6))
        self.cards = {}
        for i, (k, title) in enumerate([("cash", "Cash Sales"), ("card", "Card / Bank Transfer"),
                                        ("cheque", "Cheques"), ("credit", "Customer Credit / Due"),
                                        ("net_total", "Total Sales")]):
            cards.grid_columnconfigure(i, weight=1, uniform="c")
            fr, lab = stat_card(cards, title)
            fr.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 8, 0))
            self.cards[k] = lab
        self.hand = ctk.CTkFrame(self, corner_radius=10, fg_color=("#E0F2F1", "#1E3330"))
        self.hand.grid(row=2, column=0, sticky="ew", pady=(0, 8))
        ctk.CTkLabel(self.hand, text="Cash Handover / Safe Balance", font=section_font()).pack(anchor="w", padx=14,
                                                                                               pady=(8, 0))
        self.hand_lbl = ctk.CTkLabel(self.hand, text="", font=ctk.CTkFont(size=18, weight="bold"), text_color=TEAL)
        self.hand_lbl.pack(anchor="w", padx=14, pady=(0, 10))

        low = ctk.CTkFrame(self, fg_color="transparent")
        low.grid(row=3, column=0, sticky="nsew")
        low.grid_columnconfigure(0, weight=6, uniform="f")
        low.grid_columnconfigure(1, weight=4, uniform="f")
        low.grid_rowconfigure(0, weight=1)

        ex = ctk.CTkFrame(low)
        ex.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        ex.grid_columnconfigure(0, weight=1)
        ex.grid_rowconfigure(3, weight=1)
        ctk.CTkLabel(ex, text="Branch Petty Cash & Expenses", font=section_font()).grid(row=0, column=0, sticky="w",
                                                                                       padx=12, pady=(10, 4))
        f = ctk.CTkFrame(ex, fg_color="transparent")
        f.grid(row=1, column=0, sticky="ew", padx=12)
        f.grid_columnconfigure(1, weight=1)
        f.grid_columnconfigure(1, weight=0)
        f.grid_columnconfigure(2, weight=1)
        for c, h in enumerate(("Date", "Category", "Description", "Amount Rs.", "Paid from")):
            ctk.CTkLabel(f, text=h).grid(row=0, column=c, sticky="w", padx=(0 if c == 0 else 6, 0))
        self.day = DateEntry(f, width=100)
        self.day.set(date.today().isoformat())
        self.day.grid(row=1, column=0, sticky="w")
        self.cat = SearchSelect(f, values=osd.EXPENSE_CATEGORIES, width=150, fg_color=TEAL, button_color=TEAL_HOVER,
                                button_hover_color=TEAL_HOVER)
        self.cat.grid(row=1, column=1, sticky="w", padx=(6, 0))
        self.desc = ctk.CTkEntry(f, placeholder_text="e.g. 2 blocks of ice")
        self.desc.grid(row=1, column=2, sticky="ew", padx=(6, 0))
        self.amt = add_input_rule(ctk.CTkEntry(f, width=90, placeholder_text="0.00"), "money")
        self.amt.grid(row=1, column=3, padx=(6, 0))
        self.amt.bind("<Return>", lambda e: self._add_exp())
        self.paid = ctk.CTkSegmentedButton(f, values=["Petty Cash", "Bank / Card"], selected_color=TEAL,
                                           selected_hover_color=TEAL_HOVER)
        self.paid.set("Petty Cash")
        self.paid.grid(row=1, column=4, padx=(6, 0))
        self.add_btn = ctk.CTkButton(f, text="Add", width=60, fg_color=TEAL, hover_color=TEAL_HOVER,
                                     command=self._add_exp)
        self.add_btn.grid(row=1, column=5, padx=(6, 0))
        self.exp_note = ctk.CTkLabel(ex, text="Recorded for this shop's Current Open Working Date — kept apart "
                                              "from wholesale route expenses.", text_color="gray", anchor="w")
        self.exp_note.grid(row=2, column=0, sticky="ew", padx=12, pady=(4, 2))
        self.exp_table = Table(ex, [("no", "Exp. No.", 92, "center"), ("cat", "Category", 130, "w"),
                                    ("desc", "Description", 200, "w"), ("paid", "Paid From", 110, "center"),
                                    ("amt", "Amount (Rs.)", 110, "e")])
        self.exp_table.grid(row=3, column=0, sticky="nsew", padx=12)
        eb = ctk.CTkFrame(ex, fg_color="transparent")
        eb.grid(row=4, column=0, sticky="ew", padx=12, pady=(6, 10))
        eb.grid_columnconfigure(0, weight=1)
        self.exp_tot = ctk.CTkLabel(eb, text="", font=ctk.CTkFont(weight="bold"), anchor="w")
        self.exp_tot.grid(row=0, column=0, sticky="w")
        ctk.CTkButton(eb, text="Delete Expense", width=120, fg_color=DANGER, hover_color=DANGER_HOVER,
                      command=self._del_exp).grid(row=0, column=1)

        ch = ctk.CTkFrame(low, fg_color="transparent")
        ch.grid(row=0, column=1, sticky="nsew")
        ch.grid_columnconfigure(0, weight=1)
        ch.grid_rowconfigure(1, weight=1)
        ctk.CTkLabel(ch, text="Cheques received (this day)", font=section_font(), anchor="w").grid(
            row=0, column=0, sticky="ew", pady=(0, 6))
        self.chq_table = Table(ch, [("no", "Sale No.", 90, "center"), ("bank", "Bank", 150, "w"),
                                    ("cno", "Cheque No.", 90, "center"), ("cdate", "Cheque Date", 95, "center"),
                                    ("amt", "Amount", 100, "e")])
        self.chq_table.grid(row=1, column=0, sticky="nsew")
        self.credit_lbl = ctk.CTkLabel(ch, text="", text_color="gray", anchor="w", justify="left", wraplength=460)
        self.credit_lbl.grid(row=2, column=0, sticky="ew", pady=(6, 0))

    def set_shop(self):
        """Show the shop's active session."""
        if not self.win.shop:
            return
        self._load_sessions()
        self.ses_sel.set(next(iter(self._ses_by_label)))
        self.refresh()

    def _load_sessions(self):
        sessions = osd.get_sessions(self.win.shop["id"])
        self._ses_by_label = {s["label"]: s for s in sessions}
        cur = self.ses_sel.get()
        self.ses_sel.configure(values=list(self._ses_by_label))
        if cur not in self._ses_by_label:
            self.ses_sel.set(next(iter(self._ses_by_label)))

    def refresh(self):
        if not self.win.shop:
            return
        if not getattr(self, "_ses_by_label", None) or \
                next(iter(self._ses_by_label.values()))["shop_id"] != self.win.shop["id"]:
            self.set_shop()
            return
        keep = self.ses_sel.get()
        self._load_sessions()
        active_label = next(l for l, s in self._ses_by_label.items() if s["status"] == "Active")
        if keep not in self._ses_by_label:
            self.ses_sel.set(active_label)
        ses = self._ses_by_label[self.ses_sel.get()]
        is_active = ses["status"] == "Active"
        self.add_btn.configure(state="normal" if is_active else "disabled")
        self.ses_state.configure(text=f"{ses['duration']} · " + ("open — entries go here" if is_active else
                                                                 "closed and locked (view only)"),
                                 text_color="#2E7D32" if is_active else "gray")
        f = osd.get_session_finance(ses["id"])
        live = ""
        if is_active:            # count-based: sales so far = Σ (Available − Closing) × Session Price
            try:
                pv = osd.handover_preview(self.win.shop["id"], self.win.session_end.counter_card.get())
                f = dict(f, cash=pv["cash_sales"], card=pv["card"], net_total=pv["total_sales"],
                         net_cash=pv["expected_cash"])
                todo = pv["sales"]["totals"]["todo"]
                live = f"   (count-based, {todo} product(s) still to count)" if todo else "   (count-based)"
            except db.ValidationError:
                pass
        for k, lab in self.cards.items():
            lab.configure(text=money(f[k]))
        self.hand_lbl.configure(text=f"Total Cash Sales Rs. {money(f['cash'])}  −  Shop Cash Expenses "
                                     f"Rs. {money(f['cash_exp'])}  =  Expected Cash to Hand Over  "
                                     f"Rs. {money(f['net_cash'])}{live}",
                                text_color="#C62828" if f["net_cash"] < 0 else TEAL)
        exps = osd.get_expenses(session_id=ses["id"])
        self._exps = {str(e["id"]): e for e in exps}
        self.exp_table.load([(e["exp_no"], e["category"], f'{e["exp_date"][5:]} · {e["description"]}',
                              "Petty Cash" if e["paid_from"] == "CASH" else "Bank / Card", money(e["amount"]))
                             for e in exps], iid_key=lambda n: str(exps[n]["id"]))
        self.exp_tot.configure(text=f"{len(exps)} expense(s) · Rs. {money(f['cash_exp'] + f['bank_exp'])} "
                                    f"(petty cash {money(f['cash_exp'])}, bank {money(f['bank_exp'])})")
        self.chq_table.load([(c["sale_no"], c["cheque_bank"], c["cheque_no"], c["cheque_date"], money(c["cheque"]))
                             for c in f["cheques"]])
        credits = f["credits"]
        self.credit_lbl.configure(text="Credit given on this day: " + "; ".join(
            f'{s["customer"]} Rs. {money(s["credit"])} ({s["sale_no"]})' for s in credits) if credits
                                  else "No customer credit given on this day.")

    def _add_exp(self):
        if not self.win.shop:
            return
        try:
            no = osd.add_expense(self.win.shop["id"], self.day.get(), self.cat.get(), self.desc.get(), self.amt.get(),
                                 "CASH" if self.paid.get() == "Petty Cash" else "BANK")
        except db.ValidationError as e:
            show_invalid(self, "Shop Expense", e, {"date": self.day, "amount": self.amt})
            return
        self.desc.delete(0, "end")
        self.amt.delete(0, "end")
        self.win.after_change()
        self.desc.focus_set()

    def _del_exp(self):
        sel = self.exp_table.selected()
        e = getattr(self, "_exps", {}).get(sel) if sel else None
        if not e:
            messagebox.showinfo("Delete Expense", "Select an expense first.", parent=self)
            return
        if not messagebox.askyesno("Delete Expense", f"Delete {e['exp_no']} ({e['category']}, Rs. "
                                                     f"{money(e['amount'])})?", parent=self):
            return
        try:
            osd.delete_expense(e["id"])
        except db.ValidationError as err:
            _warn(self, "Delete Expense", str(err))
            return
        self.win.after_change()


# =========================================================================== #
# Close Shop Day (this shop only)
# =========================================================================== #
class SessionEndPanel(ctk.CTkFrame):
    """Session Finance & Cash Handover (linked to the shopkeeper) → Manager Decision → Close Shop Day."""

    def __init__(self, master, win):
        super().__init__(master, fg_color="transparent")
        self.win = win
        self._ses_id = None
        self._pv = None
        self._keepers = {}
        self.grid_columnconfigure(0, weight=11, uniform="h")
        self.grid_columnconfigure(1, weight=9, uniform="h")
        self.grid_rowconfigure(1, weight=1)
        self.head = ctk.CTkLabel(self, text="", font=ctk.CTkFont(size=16, weight="bold"), anchor="w", text_color=TEAL)
        self.head.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 6))

        L = ctk.CTkScrollableFrame(self)
        L.grid(row=1, column=0, sticky="nsew", padx=(0, 10))
        L.grid_columnconfigure(1, weight=1)
        self.left = L
        ctk.CTkLabel(L, text="Day Cash Handover", font=section_font()).grid(
            row=0, column=0, columnspan=3, sticky="w", padx=12, pady=(10, 2))
        ctk.CTkLabel(L, text="Shopkeeper (Employee Registry) *").grid(row=1, column=0, sticky="w", padx=12)
        self.keeper = SearchSelect(L, values=[NO_KEEPER], width=330, fg_color=TEAL, button_color=TEAL_HOVER,
                                   button_hover_color=TEAL_HOVER)
        self.keeper.grid(row=1, column=1, columnspan=2, sticky="w", padx=12, pady=4)
        r = 2
        self.vals = {}

        def line(key, label, big=False, sep=False, indent=False):
            nonlocal r
            if sep:
                ctk.CTkFrame(L, height=2, fg_color=("gray75", "gray35")).grid(row=r, column=0, columnspan=3,
                                                                           sticky="ew", padx=12, pady=4)
                r += 1
            ctk.CTkLabel(L, text=("      " if indent else "") + label,
                         font=ctk.CTkFont(size=15 if big else 13, weight="bold" if big else "normal")).grid(
                row=r, column=0, columnspan=2, sticky="w", padx=12)
            lab = ctk.CTkLabel(L, text="", font=ctk.CTkFont(size=17 if big else 13, weight="bold"))
            lab.grid(row=r, column=2, sticky="e", padx=12)
            self.vals[key] = lab
            r += 1
        line("total", "Total Day Sales (count-based)")
        self.todo_lbl = ctk.CTkLabel(L, text="", text_color="#E65100", anchor="w", justify="left")
        self.todo_lbl.grid(row=r, column=0, columnspan=3, sticky="w", padx=12)
        r += 1
        line("cash_exp", "− Approved Shop Cash Expenses")
        line("owed", "= Total Owed to the Manager", big=True, sep=True)
        ctk.CTkLabel(L, text="By payment method", text_color="gray").grid(row=r, column=0, sticky="w", padx=12,
                                                                          pady=(6, 0))
        r += 1
        line("card", "Card / Bank Transfer", indent=True)
        ctk.CTkLabel(L, text="          + card / bank transfers not on a Customer Bill (Rs.)", text_color="gray").grid(
            row=r, column=0, columnspan=2, sticky="w", padx=12)
        self.counter_card = add_input_rule(ctk.CTkEntry(L, width=130, placeholder_text="0.00", justify="right"),
                                           "money")
        self.counter_card.grid(row=r, column=2, sticky="e", padx=12, pady=2)
        self.counter_card.bind("<KeyRelease>", lambda e: self._recalc())
        r += 1
        line("cheque", "Cheques (Customer Bills)", indent=True)
        line("credit", "Customer Credit / Due (Customer Bills)", indent=True)
        line("cash_sales", "Cash Sales", indent=True)
        line("expected", "Expected Cash to Hand Over (Rs.)", big=True, sep=True)
        ctk.CTkLabel(L, text="Actual Cash Handed Over by Shopkeeper (Rs.) *",
                     font=ctk.CTkFont(size=14, weight="bold")).grid(row=r, column=0, columnspan=2, sticky="w", padx=12,
                                                                    pady=(6, 0))
        self.counted = add_input_rule(ctk.CTkEntry(L, width=150, height=34, placeholder_text="0.00", justify="right",
                                                   font=ctk.CTkFont(size=15, weight="bold")), "money")
        self.counted.grid(row=r, column=2, sticky="e", padx=12, pady=(6, 0))
        self.counted.bind("<KeyRelease>", lambda e: self._recalc())
        r += 1
        self.short_box = ctk.CTkFrame(L, corner_radius=8, fg_color=("#FFEBEE", "#3B1F22"))
        self.short_box.grid(row=r, column=0, columnspan=3, sticky="ew", padx=12, pady=(8, 4))
        self.short_box.grid_columnconfigure(0, weight=1)
        self.short_title = ctk.CTkLabel(self.short_box, text="Actual Cash Shortage (Rs.)",
                                        font=ctk.CTkFont(size=14, weight="bold"), text_color="#C62828")
        self.short_title.grid(row=0, column=0, sticky="w", padx=12, pady=8)
        self.short_val = ctk.CTkLabel(self.short_box, text="—", font=ctk.CTkFont(size=24, weight="bold"),
                                      text_color="#C62828")
        self.short_val.grid(row=0, column=1, sticky="e", padx=12)
        r += 1
        # ---- Manager Decision Panel ----
        self.dec = ctk.CTkFrame(L, corner_radius=8, border_width=2, border_color="#C62828")
        self.dec_row = r
        self.dec.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(self.dec, text="Manager Decision", font=section_font(), text_color="#C62828").grid(
            row=0, column=0, columnspan=2, sticky="w", padx=12, pady=(8, 0))
        ctk.CTkLabel(self.dec, text="Charge Cash Shortage to Shopkeeper Salary?",
                     font=ctk.CTkFont(size=14, weight="bold")).grid(row=1, column=0, sticky="w", padx=12, pady=6)
        self.charge = ctk.CTkSegmentedButton(self.dec, values=["Yes", "No"], command=lambda _: self._recalc(),
                                             selected_color="#C62828", selected_hover_color="#8E1B1B",
                                             font=ctk.CTkFont(size=14, weight="bold"), width=140)
        self.charge.grid(row=1, column=1, sticky="w", padx=12)
        self.yes_box = ctk.CTkFrame(self.dec, fg_color="transparent")
        self.yes_box.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(self.yes_box, text="Amount to Deduct from Salary (Rs.) *").grid(row=0, column=0, sticky="w")
        self.deduct = add_input_rule(ctk.CTkEntry(self.yes_box, width=140, justify="right"), "money")
        self.deduct.grid(row=0, column=1, sticky="w", padx=8)
        self.deduct.bind("<KeyRelease>", lambda e: self._recalc(keep_deduct=True))
        ctk.CTkButton(self.yes_box, text="Full shortage", width=100, fg_color="transparent", border_width=1,
                      text_color=("gray20", "gray80"), command=self._full).grid(row=0, column=2)
        self.dec_info = ctk.CTkLabel(self.dec, text="", anchor="w", justify="left", wraplength=560)
        self.dec_info.grid(row=3, column=0, columnspan=2, sticky="ew", padx=12, pady=(4, 4))
        self.reason = ctk.CTkEntry(self.dec, placeholder_text="Reason / manager note (kept with the record)")
        self.reason.grid(row=4, column=0, columnspan=2, sticky="ew", padx=12, pady=(0, 10))
        r += 1
        self.over_lbl = ctk.CTkLabel(L, text="", anchor="w", justify="left", text_color="gray", wraplength=560)
        self.over_lbl.grid(row=r, column=0, columnspan=3, sticky="ew", padx=12)
        r += 1
        self.confirm = ctk.CTkCheckBox(L, text="I confirm the cash has been counted and handed over by the shopkeeper",
                                       fg_color=TEAL, hover_color=TEAL_HOVER)
        self.confirm.grid(row=r, column=0, columnspan=3, sticky="w", padx=12, pady=(8, 4))
        r += 1
        self.notes = ctk.CTkEntry(L, placeholder_text="Closing notes (optional)")
        self.notes.grid(row=r, column=0, columnspan=3, sticky="ew", padx=12, pady=(4, 6))
        r += 1
        self.close_btn = ctk.CTkButton(L, text="✔ Close Shop Day", height=44, fg_color=TEAL, hover_color=TEAL_HOVER,
                                       font=ctk.CTkFont(size=16, weight="bold"), command=self._close)
        self.close_btn.grid(row=r, column=0, columnspan=3, sticky="ew", padx=12, pady=(4, 6))
        r += 1
        ctk.CTkLabel(L, text="Closing the day: posts the count-based sales, carries the verified Closing Physical "
                             "Stock forward as the next calendar day's Opening Stock, pushes any approved deduction "
                             "to Staff & Payroll (shortage tagged with shop + date), locks this date and saves the "
                             "Shop Day Cash Handover Report (Excel).",
                     text_color="gray", anchor="w", justify="left", wraplength=560).grid(
            row=r, column=0, columnspan=3, sticky="ew", padx=12, pady=(0, 12))

        R = ctk.CTkFrame(self, fg_color="transparent")
        R.grid(row=1, column=1, sticky="nsew")
        R.grid_columnconfigure(0, weight=1)
        R.grid_rowconfigure(3, weight=1)
        st = ctk.CTkFrame(R)
        st.grid(row=0, column=0, sticky="ew")
        st.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(st, text="Closing stock status", font=section_font()).grid(row=0, column=0, sticky="w",
                                                                              padx=12, pady=(8, 0))
        self.stock_lbl = ctk.CTkLabel(st, text="", anchor="w", justify="left", wraplength=480)
        self.stock_lbl.grid(row=1, column=0, sticky="ew", padx=12)
        ctk.CTkButton(st, text="‹ Day Sales & Closing Stock", width=230, fg_color="transparent", border_width=1,
                      text_color=("gray20", "gray80"),
                      command=lambda: self.win.tabs.set(SALES_TAB)).grid(row=2, column=0, sticky="w", padx=12,
                                                                         pady=(4, 10))
        hb = ctk.CTkFrame(R, fg_color="transparent")
        hb.grid(row=2, column=0, sticky="ew", pady=(12, 4))
        hb.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(hb, text="Earlier days of this shop", font=section_font(), anchor="w").grid(
            row=0, column=0, sticky="w")
        ctk.CTkButton(hb, text="⬇ Handover Report (Excel)", width=190, fg_color="#1F6E43", hover_color="#165232",
                      command=self._export_selected).grid(row=0, column=1)
        self.hist = Table(R, [("no", "Date", 90, "center"), ("end", "Status", 95, "center"),
                              ("sales", "Sales", 92, "e"), ("exp", "Expected", 88, "e"),
                              ("hand", "Handed", 88, "e"), ("short", "Shortage", 80, "e"),
                              ("ded", "To Salary", 80, "e")])
        self.hist.grid(row=3, column=0, sticky="nsew")
        self.hist.tree.tag_configure("short", foreground="#C62828")
        self.hist.tree.bind("<Double-1>", lambda e: self._export_selected())

    # ---------------- state ----------------
    def set_shop(self):
        self._ses_id = None
        for e in (self.counter_card, self.counted, self.deduct, self.notes, self.reason):
            if e.get():                     # (deleting an empty entry would drop its placeholder)
                e.delete(0, "end")
        self.charge.set("")
        self.confirm.deselect()
        self._load_keepers(reset=True)
        self.refresh()

    def _load_keepers(self, reset=False):
        rows, last = osd.get_shopkeepers(self.win.shop["id"])
        self._keepers = {r["label"]: r["id"] for r in rows}
        cur = self.keeper.get()
        self.keeper.configure(values=[NO_KEEPER] + list(self._keepers))
        if reset or cur not in self._keepers:
            pick = next((l for l, i in self._keepers.items() if i == last), None) or \
                next((r["label"] for r in rows if r["shop_id"] == self.win.shop["id"]), NO_KEEPER)
            self.keeper.set(pick)

    def refresh(self):
        if not self.win.shop:
            return
        ses = osd.get_active_session(self.win.shop["id"])
        if ses["id"] != self._ses_id:
            if self._ses_id is not None:      # a new session started: clear the old typed figures
                for e in (self.counter_card, self.counted, self.deduct, self.reason, self.notes):
                    if e.get():
                        e.delete(0, "end")
                self.charge.set("")
                self.confirm.deselect()
            self._ses_id = ses["id"]
        self._load_keepers()
        self._recalc()
        rows = [s for s in osd.get_sessions(self.win.shop["id"]) if s["status"] == "Closed"]
        self._hist = rows
        self.hist.load([(s["day"], "Holiday" if s["day_status"] == "Holiday" else "Closed",
                         money(s["total_sales"] if s.get("total_sales") is not None
                               else osd.get_session_finance(s["id"])["net_total"]), money(s["expected_cash"] or 0),
                         money(s["counted_cash"] or 0), money(s.get("cash_shortage") or 0),
                         money(s.get("salary_deduction") or 0)) for s in rows],
                       iid_key=lambda n: str(rows[n]["id"]),
                       tag_fn=lambda n: "short" if (rows[n].get("cash_shortage") or 0) > 0.004 else None)

    def unsaved(self):
        return False

    def _num_or_none(self, entry):
        t = entry.get().strip().replace(",", "")
        if not t:
            return None
        try:
            return round(float(t), 2)
        except ValueError:
            return None

    def _shortage(self):
        c = self._num_or_none(self.counted)
        if c is None or not self._pv:
            return None
        return round(self._pv["expected_cash"] - c, 2)

    def _recalc(self, keep_deduct=False):
        if not self.win.shop:
            return
        try:
            pv = osd.handover_preview(self.win.shop["id"], self.counter_card.get())
        except db.ValidationError as e:
            self.todo_lbl.configure(text=str(e))
            return
        self._pv = pv
        s, T = pv["session"], pv["sales"]["totals"]
        self.head.configure(text=f"{self.win.shop['name']} · Working Date {s['day']} ({s['day_label']}) — only "
                                 "this shop's day is closed")
        self.close_btn.configure(text=f"✔ Close Shop Day {s['day']}")
        neg = lambda v: "#C62828" if v < -0.004 else ("gray10", "gray90")
        for k, v in (("total", pv["total_sales"]), ("cash_exp", pv["cash_exp"]), ("owed", pv["owed"]),
                     ("card", pv["card"]), ("cheque", pv["cheque"]), ("credit", pv["credit"]),
                     ("cash_sales", pv["cash_sales"])):
            self.vals[k].configure(text=f"Rs. {money(v)}", text_color=neg(v))
        self.vals["expected"].configure(text=f"Rs. {money(pv['expected_cash'])}",
                                        text_color="#C62828" if pv["expected_cash"] < 0 else TEAL)
        self.todo_lbl.configure(text=f"⚠ {T['todo']} product(s) have no Closing Physical Stock yet — the sales total "
                                     "is not final." if T["todo"] else "")
        self.stock_lbl.configure(
            text=(f"Counted {T['counted']} of {T['products']} product(s)  ·  Available {T['available_text']} − "
                  f"Closing {T['closing_text']} = Sold {T['sold_text']}\n"
                  + (f"⚠ {T['todo']} still to count" if T["todo"] else "✔ every product counted — ready to close")),
            text_color="#E65100" if T["todo"] else "#2E7D32")
        short = self._shortage()
        self.dec.grid_forget()
        if short is None:
            self.short_title.configure(text="Actual Cash Shortage (Rs.)", text_color="#C62828")
            self.short_val.configure(text="enter cash handed over", text_color="gray")
            self.short_box.configure(fg_color=("gray92", "gray20"))
            self.over_lbl.configure(text="")
            return
        if short > 0.004:
            self.short_title.configure(text="Actual Cash Shortage (Rs.) = Expected − Handed Over", text_color="#C62828")
            self.short_val.configure(text=f"Rs. {money(short)}", text_color="#C62828")
            self.short_box.configure(fg_color=("#FFEBEE", "#3B1F22"))
            self.over_lbl.configure(text="")
            self.dec.grid(row=self.dec_row, column=0, columnspan=3, sticky="ew", padx=12, pady=(4, 6))
            ch = self.charge.get()
            if ch == "Yes":
                self.yes_box.grid(row=2, column=0, columnspan=2, sticky="ew", padx=12, pady=(0, 4))
                if not keep_deduct and (self._num_or_none(self.deduct) is None
                                        or getattr(self, "_last_short", None) != short):
                    self.deduct.delete(0, "end")
                    self.deduct.insert(0, f"{short:.2f}")
                d = self._num_or_none(self.deduct) or 0
                ok = 0 < d <= short + 0.004
                self.dec_info.configure(
                    text=(f"Actual shortage Rs. {money(short)} is recorded.  Rs. {money(d)} → deducted from "
                          f"{self.keeper.get() if self.keeper.get() != NO_KEEPER else 'the shopkeeper'}'s salary "
                          f"(Staff & Payroll)  ·  Rs. {money(max(short - d, 0))} written off as unrecovered."
                          if ok else f"Enter an amount between Rs. 0.01 and Rs. {money(short)}."),
                    text_color=("gray10", "gray90") if ok else "#C62828")
            elif ch == "No":
                self.yes_box.grid_forget()
                self.dec_info.configure(text=f"The shortage of Rs. {money(short)} is recorded in the shop's finance "
                                             "report as an unrecovered / waived shop cash variance. Rs. 0 is sent to "
                                             "Payroll.", text_color=("gray10", "gray90"))
            else:
                self.yes_box.grid_forget()
                self.dec_info.configure(text="Choose Yes or No.", text_color="#E65100")
            self._last_short = short
        else:
            over = -short
            self.short_title.configure(text="Cash Over (Rs.)" if over > 0.004 else "Cash balances ✔",
                                       text_color="#2E7D32")
            self.short_val.configure(text=f"Rs. {money(over)}" if over > 0.004 else "Rs. 0.00", text_color="#2E7D32")
            self.short_box.configure(fg_color=("#E8F5E9", "#1E3322"))
            self.over_lbl.configure(text="No shortage — nothing goes to Payroll." if over <= 0.004 else
                                    "Cash over is recorded on the day (no salary effect).")

    def _full(self):
        s = self._shortage()
        if s and s > 0:
            self.deduct.delete(0, "end")
            self.deduct.insert(0, f"{s:.2f}")
            self._recalc(keep_deduct=True)

    # ---------------- close ----------------
    def _close(self):
        shop = self.win.shop
        if not shop:
            return
        if self.win.in_lines or self.win.wh_lines or self.win.adj_lines or self.win.sales.lines:
            _warn(self, "Close Shop Day", "There are unsaved inward / adjustment / sale lines for this shop. "
                                            "Save or remove them first.")
            return
        if osd.holiday_check(shop["id"]) is None and self._num_or_none(self.counted) in (None, 0):
            self.win.close_day()                 # nothing recorded → Holiday / Zero-Activity Day
            return
        pv = self._pv
        short = self._shortage()
        if short is None:
            _warn(self, "Close Shop Day", "Enter the Actual Cash Handed Over by the shopkeeper.")
            self.counted.focus_set()
            return
        if pv["sales"]["totals"]["todo"]:
            _warn(self, "Close Shop Day", f"{pv['sales']['totals']['todo']} product(s) have no Closing Physical "
                                            "Stock yet. Count them on Day Sales & Closing Stock first.")
            return
        charge = None
        keeper = self._keepers.get(self.keeper.get())
        lines = [f"Total Day Sales Rs. {money(pv['total_sales'])}",
                 f"Expected cash Rs. {money(pv['expected_cash'])} · handed over Rs. "
                 f"{money(pv['expected_cash'] - short)}"]
        if short > 0.004:
            if self.charge.get() not in ("Yes", "No"):
                _warn(self, "Manager Decision", "Choose Yes or No: Charge Cash Shortage to Shopkeeper Salary?")
                return
            charge = self.charge.get() == "Yes"
            if charge:
                d = self._num_or_none(self.deduct) or 0
                lines.append(f"Cash shortage Rs. {money(short)} → Rs. {money(d)} deducted from "
                             f"{self.keeper.get()}'s salary (Staff & Payroll), Rs. {money(max(short - d, 0))} "
                             "unrecovered")
            else:
                lines.append(f"Cash shortage Rs. {money(short)} → not charged (unrecovered shop cash variance)")
        if not messagebox.askyesno(
                "Close Shop Day",
                f"Close {shop['name']} for {pv['session']['day']}?\n\n• " + "\n• ".join(lines) +
                f"\n• {osd._next_day(pv['session']['day'])} opens with Opening Stock = the verified Closing "
                "Physical Stock\n• " + pv['session']['day'] + " is locked (re-open needs the login password)",
                parent=self):
            return
        try:
            res = osd.close_session(shop["id"], self.counted.get(), bool(self.confirm.get()),
                                    counter_card=self.counter_card.get(), charge=charge,
                                    deduct_amount=self.deduct.get() if charge else None, employee_id=keeper,
                                    notes=self.reason.get().strip() or self.notes.get().strip())
        except db.ValidationError as e:
            show_invalid(self, "Close Shop Day", e, {"counted": self.counted, "deduct": self.deduct,
                                                       "counter_card": self.counter_card})
            return
        path = self._save_report(res["session_id"], ask=False)
        self.set_shop()
        self.win.after_change()
        msg = (f"{shop['name']}: {res['day']} closed ✓\n"
               f"Sold {res.get('sold_text') or kg(res['sold_kg'])} · Total Day Sales Rs. {money(res['total_sales'])}\n"
               f"Cash expected Rs. {money(res['expected_cash'])} · handed over Rs. {money(res['counted_cash'])}")
        if res["shortage"]:
            msg += (f"\nCash shortage Rs. {money(res['shortage'])} ({res['shortage_no']}): " +
                    (f"Rs. {money(res['deduct'])} sent to Staff & Payroll" if res["charged"] else "not charged"))
        msg += (f"\n\nCurrent Open Working Date is now {res['next_day']} (Opening Stock = this closing count).")
        if path:
            msg += f"\n\nHandover report saved:\n{path}\n\nOpen it now?"
            if messagebox.askyesno("Close Shop Day", msg, parent=self):
                import printing as pr
                try:
                    pr.open_file(path)
                except OSError as e:
                    _warn(self, "Open report", str(e))
        else:
            messagebox.showinfo("Close Shop Day", msg, parent=self)

    def _save_report(self, session_id, ask=True):
        """Shop Day Cash Handover Report (+ Day Sales & Closing Stock, Session Summary) → Excel."""
        import reports
        import reports_center as rc
        import deps
        s = osd.get_session(session_id)
        folder = os.path.join(reports.REPORT_DIR, "Own Shops", "Day Handover")
        os.makedirs(folder, exist_ok=True)
        clean = lambda t: "".join(ch if ch.isalnum() or ch == "-" else "_" for ch in t).strip("_")
        name = f"Shop_Day_Cash_Handover_{clean(s['shop'])}_{s['day']}.xlsx"
        path = os.path.join(folder, name)
        if ask:
            path = filedialog.asksaveasfilename(parent=self, title="Shop Day Cash Handover Report",
                                                initialdir=folder, initialfile=name, defaultextension=".xlsx",
                                                filetypes=[("Excel workbook", "*.xlsx")])
            if not path:
                return None
        flt = {"session_id": session_id}
        items = [("Shop Day Cash Handover", osd.run_report("Shop Day Cash Handover", flt)),
                 ("Day Sales & Closing Stock", osd.run_report("Day Sales & Closing Stock", flt)),
                 ("Daily Summary", osd.run_report("Shop Daily Summary", flt))]
        try:
            deps.with_install(self, lambda: rc.export_multi(
                path, items, f"Shop: {s['shop']}   ·   Date: {s['day']} ({s['day_label']})"), "Excel export")
        except Exception as e:          # the day is already closed — never lose that because of the file
            _warn(self, "Handover Report", f"The day is closed, but the report could not be saved:\n{e}")
            return None
        return path

    def _export_selected(self):
        sel = self.hist.selected()
        if not sel:
            _warn(self, "Handover Report", "Select one of the earlier days first.")
            return
        path = self._save_report(int(sel), ask=True)
        if path and messagebox.askyesno("Handover Report", f"Saved:\n{path}\n\nOpen it now?", parent=self):
            import printing as pr
            try:
                pr.open_file(path)
            except OSError as e:
                _warn(self, "Open report", str(e))


# =========================================================================== #
# Own Shop Reports (date range or one shop session; one shop or all Own Shops)
# =========================================================================== #
ALL_SHOPS = "All Own Shops Combined"
BY_DATE, BY_SESSION = "Date Range", "One Shop Day"


STD_VIEW, INWARD_VIEW = "📊 Shop Reports", "📅 Shop Stock Inward Report"
SESSION_VIEW = "🧾 Daily Sales, Profit & Stock Balance"


class ReportsPanel(ctk.CTkFrame):
    """Own Shop Reports: the report picker + the calendar-based Shop Stock Inward Report tab."""

    def __init__(self, master, win, on_back):
        super().__init__(master, fg_color="transparent")
        self.win = win
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        top = ctk.CTkFrame(self, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew")
        ctk.CTkButton(top, text="‹ Back", width=70, fg_color="transparent", border_width=1,
                      text_color=("gray20", "gray80"), command=on_back).pack(side="left")
        ctk.CTkLabel(top, text="Own Shop Reports", font=ctk.CTkFont(size=20, weight="bold")).pack(side="left",
                                                                                                padx=12)
        self.view = ctk.CTkSegmentedButton(top, values=[STD_VIEW, SESSION_VIEW, INWARD_VIEW], command=lambda _: self._view(),
                                           selected_color=TEAL, selected_hover_color=TEAL_HOVER,
                                           font=ctk.CTkFont(size=13, weight="bold"))
        self.view.set(STD_VIEW)
        self.view.pack(side="left", padx=(18, 0))
        self.std = StandardReports(self, win)
        self.inward = InwardReportPanel(self, win)
        self.session = SessionSummaryReport(self, win)
        self._view()

    def _view(self):
        panels = {STD_VIEW: (self.std, 0), SESSION_VIEW: (self.session, 8), INWARD_VIEW: (self.inward, 8)}
        for name, (p, _) in panels.items():
            if name != self.view.get():
                p.grid_remove()
        p, pad = panels.get(self.view.get(), panels[STD_VIEW])
        p.grid(row=1, column=0, sticky="nsew", pady=(pad, 0))

    def open(self, shop_id=None, inward=False):
        if inward:
            self.view.set(INWARD_VIEW)
        self._view()
        self.std.open(shop_id)
        self.inward.open(shop_id)
        self.session.open(shop_id)


class SessionSummaryReport(ctk.CTkFrame):
    """Own Shop Daily Sales, Profit & Stock Balance Report: one shop + a calendar date (or date range) → product
    table with Date + Day Status, TOTAL, 5-line summary, Excel."""

    def __init__(self, master, win):
        super().__init__(master, fg_color="transparent")
        import own_shop_session_report as osr
        self.osr = osr
        self.win = win
        self._rep = None
        self._shop_ids, self._ses_ids = {}, {}
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        f = ctk.CTkFrame(self)
        f.grid(row=0, column=0, sticky="ew")
        for c, h in enumerate(("Own Shop", "From date", "To date")):
            ctk.CTkLabel(f, text=h).grid(row=0, column=c, sticky="w", padx=(12, 0), pady=(8, 0))
        self.shop = SearchSelect(f, values=["—"], width=230, fg_color=TEAL, button_color=TEAL_HOVER,
                                 button_hover_color=TEAL_HOVER, command=lambda _: self._shop_changed())
        self.shop.grid(row=1, column=0, padx=(12, 0), pady=(0, 10))
        self.d1 = DateEntry(f, command=self.generate)
        self.d1.grid(row=1, column=1, padx=(12, 0), pady=(0, 10))
        self.d2 = DateEntry(f, command=self.generate)
        self.d2.grid(row=1, column=2, padx=(12, 0), pady=(0, 10))
        ctk.CTkButton(f, text="Last closed day", width=120, fg_color="transparent", border_width=1,
                      text_color=("gray20", "gray80"), command=self._last_closed).grid(row=1, column=3, padx=(12, 0),
                                                                                      pady=(0, 10))
        ctk.CTkButton(f, text="Generate", width=100, fg_color=TEAL, hover_color=TEAL_HOVER,
                      command=self.generate).grid(row=1, column=4, padx=(8, 0), pady=(0, 10))
        ctk.CTkButton(f, text="⬇ Export to Excel (.xlsx)", width=190, fg_color="#1F6E43", hover_color="#165232",
                      font=ctk.CTkFont(weight="bold"), command=self._export).grid(row=1, column=5, padx=12,
                                                                                  pady=(0, 10))
        self.header = ctk.CTkLabel(self, text="", font=ctk.CTkFont(size=15, weight="bold"), text_color="#1F3A5F",
                                   fg_color=("#E3EAF3", "#22303F"), corner_radius=8, anchor="w")
        self.header.grid(row=1, column=0, sticky="ew", pady=(8, 6), ipady=6)
        cols = [(k, h, w, "w" if kind == "text" else "e") for k, h, kind, w in osr.COLUMNS]
        self.table = Table(self, cols)
        self.table.grid(row=2, column=0, sticky="nsew")
        self.table.tree.tag_configure("total", font=("Segoe UI", 10, "bold"), background="#D9E2EC",
                                      foreground="#1F1F1F")
        self.box = ctk.CTkFrame(self)
        self.box.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        self.box.grid_columnconfigure(2, weight=1)
        ctk.CTkLabel(self.box, text="Financial Summary", font=ctk.CTkFont(size=14, weight="bold")).grid(
            row=0, column=0, columnspan=3, sticky="w", padx=12, pady=(8, 2))
        self._lines = []
        for i in range(5):
            a = ctk.CTkLabel(self.box, text="", anchor="w", font=ctk.CTkFont(weight="bold"))
            b = ctk.CTkLabel(self.box, text="", anchor="e", width=140, font=ctk.CTkFont(size=14, weight="bold"))
            c = ctk.CTkLabel(self.box, text="", anchor="w", text_color="gray")
            a.grid(row=i + 1, column=0, sticky="w", padx=(12, 8), pady=1)
            b.grid(row=i + 1, column=1, sticky="e", padx=8, pady=1)
            c.grid(row=i + 1, column=2, sticky="w", padx=(12, 12), pady=1)
            self._lines.append((a, b, c))
        self.note = ctk.CTkLabel(self, text="", text_color="gray", anchor="w", justify="left", wraplength=1200)
        self.note.grid(row=4, column=0, sticky="ew", pady=(4, 0))

    def open(self, shop_id=None):
        self._shop_ids = {s["name"]: s["id"] for s in osd.get_own_shops()}
        names = list(self._shop_ids) or ["— no Own Shops —"]
        self.shop.configure(values=names)
        cur = next((n for n, i in self._shop_ids.items() if i == shop_id), None)
        if cur or self.shop.get() not in self._shop_ids:
            self.shop.set(cur or names[0])
        if not self.d1.get() or cur:
            self._last_closed(run=False)
        self.generate()

    def _last_closed(self, run=True):
        """The usual day to look at: the shop's latest closed day (else its open day)."""
        sid = self._shop_ids.get(self.shop.get())
        days = osd.get_days(sid) if sid else []
        d = next((x["day"] for x in days if x["status"] == "Closed"), days[0]["day"] if days else
                 date.today().isoformat())
        self.d1.set(d)
        self.d2.set(d)
        if run:
            self.generate()

    def _shop_changed(self):
        self._last_closed()

    def generate(self):
        sid = self._shop_ids.get(self.shop.get())
        self._rep = None
        self.table.load([])
        for a, b, c in self._lines:
            a.configure(text="")
            b.configure(text="")
            c.configure(text="")
        if not sid:
            self.header.configure(text="   Choose an Own Shop and a date.")
            self.note.configure(text="")
            return
        try:
            rep = self.osr.build(sid, self.d1.get(), self.d2.get())
        except db.ValidationError as e:
            self.header.configure(text="   " + str(e))
            return
        self._rep = rep
        self.header.configure(text=f"   {rep['shop']}   ·   {rep['date']}   ·   {rep['status']}")
        keys = [k for k, *_ in self.osr.COLUMNS]
        kinds = {k: kind for k, _, kind, _ in self.osr.COLUMNS}

        def fmt(r, k, v):
            if v is None:
                return "—" if kinds[k] != "text" else ""
            if kinds[k] == "kg":
                if isinstance(v, str):
                    return v                                   # '12.500 kg · 30 pkt'
                return db.fmt_qty(v, r["_unit"]) if r.get("_unit") else f"{v:,.3f}"
            return money(v) if kinds[k] == "money" else str(v)
        rows = rep["rows"] + [rep["total"]]
        self.table.load([tuple(fmt(r, k, r.get(k)) if not (r.get("_total") and r.get(k) is None) else ""
                               for k in keys) for r in rows],
                        iid_key=lambda n: str(n))
        self.table.tree.item(str(len(rows) - 1), tags=("total",))     # TOTAL row: bold + shaded
        for (a, b, c), (label, value, detail) in zip(self._lines, rep["summary"]):
            a.configure(text=label)
            b.configure(text="—" if value is None else money(value),
                        text_color="#C62828" if isinstance(value, (int, float)) and value < -0.004 or
                        (label.startswith("Cash Shortage") and (value or 0) > 0.004) else ("gray10", "gray90"))
            c.configure(text=detail)
        self.note.configure(text=rep["note"])

    def _export(self):
        import reports
        import deps
        import printing as pr
        if not self._rep:
            _warn(self, "Export to Excel", "Choose an Own Shop and a date first.")
            return
        folder = os.path.join(reports.REPORT_DIR, "Own Shops", "Daily Reports")
        os.makedirs(folder, exist_ok=True)
        path = filedialog.asksaveasfilename(parent=self, title="Export to Excel (.xlsx)", initialdir=folder,
                                            initialfile=self.osr.default_name(self._rep), defaultextension=".xlsx",
                                            filetypes=[("Excel workbook", "*.xlsx")])
        if not path:
            return
        try:
            deps.with_install(self, lambda: self.osr.export_xlsx(path, self._rep), "Excel export")
        except reports.ReportError as e:
            _warn(self, "Export to Excel", str(e))
            return
        if messagebox.askyesno("Export to Excel", f"Saved:\n{path}\n\nOpen it now?", parent=self):
            try:
                pr.open_file(path)
            except OSError as e:
                _warn(self, "Export to Excel", str(e))


class StandardReports(ctk.CTkFrame):
    def __init__(self, master, win):
        super().__init__(master, fg_color="transparent")
        self.win = win
        self._result = None
        self._shop_ids, self._ses_ids = {}, {}
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)
        f = ctk.CTkFrame(self)
        f.grid(row=1, column=0, sticky="ew", pady=(8, 4))
        heads = ("Report", "Shop", "Filter by", "")
        for c, h in enumerate(heads):
            ctk.CTkLabel(f, text=h).grid(row=0, column=c, sticky="w", padx=(12, 0), pady=(8, 0))
        self.report = SearchSelect(f, values=list(osd.REPORTS), width=270, fg_color=TEAL, button_color=TEAL_HOVER,
                                   button_hover_color=TEAL_HOVER, command=lambda _: self.generate())
        self.report.set(list(osd.REPORTS)[0])
        self.report.grid(row=1, column=0, padx=(12, 0), pady=(0, 10))
        self.shop = SearchSelect(f, values=[ALL_SHOPS], width=210, fg_color=TEAL, button_color=TEAL_HOVER,
                                 button_hover_color=TEAL_HOVER, command=lambda _: self._shop_changed())
        self.shop.grid(row=1, column=1, padx=(12, 0), pady=(0, 10))
        self.mode = ctk.CTkSegmentedButton(f, values=[BY_DATE, BY_SESSION], command=lambda _: self._mode_changed(),
                                           selected_color=TEAL, selected_hover_color=TEAL_HOVER)
        self.mode.set(BY_DATE)
        self.mode.grid(row=1, column=2, padx=(12, 0), pady=(0, 10))
        self.fbox = ctk.CTkFrame(f, fg_color="transparent")
        self.fbox.grid(row=1, column=3, padx=(12, 0), pady=(0, 10), sticky="w")
        today = date.today()
        self.d1 = DateEntry(self.fbox)
        self.d1.set(today.replace(day=1).isoformat())
        self.d2 = DateEntry(self.fbox)
        self.d2.set(today.isoformat())
        self.dash = ctk.CTkLabel(self.fbox, text="to")
        self.ses = SearchSelect(self.fbox, values=["—"], width=380, fg_color=TEAL, button_color=TEAL_HOVER,
                                button_hover_color=TEAL_HOVER, command=lambda _: self.generate())
        b = ctk.CTkFrame(f, fg_color="transparent")
        b.grid(row=2, column=0, columnspan=6, sticky="w", padx=12, pady=(0, 10))
        ctk.CTkButton(b, text="Generate", width=100, fg_color=TEAL, hover_color=TEAL_HOVER,
                      command=self.generate).pack(side="left")
        ctk.CTkButton(b, text="⬇ Export to Excel", width=140, fg_color="#1F6E43", hover_color="#165232",
                      command=lambda: self._export(False)).pack(side="left", padx=8)
        ctk.CTkButton(b, text=f"⬇ All {len(osd.REPORTS)} Reports (one workbook)", width=220, fg_color="transparent",
                      border_width=1, text_color=("gray20", "gray80"),
                      command=lambda: self._export(True)).pack(side="left")
        self.header = ctk.CTkLabel(self, text="", font=ctk.CTkFont(size=15, weight="bold"), text_color="#1F3A5F",
                                   fg_color=("#E3EAF3", "#22303F"), corner_radius=8, anchor="w")
        self.holder = ctk.CTkFrame(self, fg_color="transparent")
        self.holder.grid(row=3, column=0, sticky="nsew")
        self.holder.grid_columnconfigure(0, weight=1)
        self.holder.grid_rowconfigure(0, weight=1)
        self.table = None
        import clean_report
        self.footer = clean_report.SummaryBlock(self)
        self.footer.grid(row=4, column=0, sticky="ew", pady=(8, 0))
        self.note = ctk.CTkLabel(self, text="", text_color="gray", anchor="w", justify="left", wraplength=1200)
        self.note.grid(row=5, column=0, sticky="ew", pady=(4, 0))
        self._mode_changed(run=False)

    def open(self, shop_id=None):
        shops = osd.get_own_shops()
        self._shop_ids = {s["name"]: s["id"] for s in shops}
        self.shop.configure(values=[ALL_SHOPS] + list(self._shop_ids))
        self.shop.set(next((n for n, i in self._shop_ids.items() if i == shop_id), ALL_SHOPS))
        self._load_sessions()
        self.generate()

    def _load_sessions(self):
        sid = self._shop_ids.get(self.shop.get())
        sessions = osd.get_sessions(sid) if sid else []
        self._ses_ids = {s["label"]: s["id"] for s in sessions}
        vals = list(self._ses_ids) or ["— choose a single shop —"]
        self.ses.configure(values=vals)
        if self.ses.get() not in self._ses_ids:
            self.ses.set(vals[0])

    def _shop_changed(self):
        self._load_sessions()
        self.generate()

    def _mode_changed(self, run=True):
        for w in self.fbox.winfo_children():
            w.pack_forget()
        if self.mode.get() == BY_DATE:
            self.d1.pack(side="left")
            self.dash.pack(side="left", padx=6)
            self.d2.pack(side="left")
        else:
            if self.shop.get() == ALL_SHOPS and self._shop_ids:     # a shop day belongs to one shop
                self.shop.set(next(iter(self._shop_ids)))
                self._load_sessions()
            self.ses.pack(side="left")
        if run:
            self.generate()

    def _filters(self):
        if self.mode.get() == BY_SESSION:
            sid = self._ses_ids.get(self.ses.get())
            if not sid:
                raise db.ValidationError("Choose one Own Shop and one of its working days.")
            return {"session_id": sid}
        d1, d2 = self.d1.get(), self.d2.get()
        db._check_date(d1)
        db._check_date(d2)
        if d1 > d2:
            raise db.ValidationError("'From' is after 'To'.")
        return {"shop_id": self._shop_ids.get(self.shop.get()), "d1": d1, "d2": d2}

    def _ftext(self, flt):
        if flt.get("session_id"):
            return f"Shop: {self.shop.get()}   ·   Date: {self.ses.get()}"
        return f"Shop: {self.shop.get()}   ·   Period: {flt['d1']} to {flt['d2']}"

    def generate(self):
        import clean_report
        try:
            flt = self._filters()
        except db.ValidationError as e:
            self.note.configure(text=str(e))
            return
        name = self.report.get()
        if name not in osd.REPORTS:
            return
        res = osd.run_report(name, flt)
        self._result = res
        self.header.configure(text=f"   {name}   ·   {res.get('header') or self._ftext(flt)}")
        self.header.grid(row=2, column=0, sticky="ew", pady=(4, 6), ipady=6)
        if self.table is not None:
            self.table.destroy()
        cols = [(k, h, w, "e" if kind in ("kg", "money", "int", "pct") else ("center" if kind == "date" else "w"))
                for k, h, kind, w in res["columns"]]
        self.table = Table(self.holder, cols, shrink=sum(c[2] for c in cols) <= 1350)
        self.table.grid(row=0, column=0, sticky="nsew")
        self.table.tree.tag_configure("sub", font=("Segoe UI", 10, "bold"))
        kinds = {k: kind for k, _, kind, _ in res["columns"]}

        def base(v, kd):
            if not isinstance(v, (int, float)):
                return str(v)
            return kg(v) if kd == "kg" else money(v) if kd == "money" else f"{v:,.2f}%" if kd == "pct" else \
                f"{v:,}" if kd == "int" else str(v)
        rows = res["rows"]
        self.table.load([tuple(clean_report.unit_cell(r, kinds[k], r.get(k), base) for k, *_ in res["columns"])
                         for r in rows], iid_key=lambda n: str(n))
        clean_report.mark_totals(self.table, res, rows)
        self.note.configure(text=res.get("note", ""))
        self.footer.show(res["summary"], _summary_fmt)

    def _export(self, all_reports):
        import reports
        import reports_center as rc
        import deps
        import printing as pr
        try:
            flt = self._filters()
        except db.ValidationError as e:
            _warn(self, "Export", str(e))
            return
        folder = os.path.join(reports.REPORT_DIR, "Own Shops")
        os.makedirs(folder, exist_ok=True)
        clean = lambda t: "".join(ch if ch.isalnum() or ch == "-" else "_" for ch in t).strip("_")
        shop = clean(self.shop.get()) if flt.get("session_id") or flt.get("shop_id") else "All_Own_Shops"
        when = (osd.get_session(flt["session_id"])["shop_session_number"] if flt.get("session_id")
                else f"{flt['d1']}_to_{flt['d2']}")
        base = "Own_Shop_Reports" if all_reports else clean(self.report.get())
        path = filedialog.asksaveasfilename(parent=self, title="Export to Excel", initialdir=folder,
                                            initialfile=f"{base}_{shop}_{when}.xlsx",
                                            defaultextension=".xlsx", filetypes=[("Excel workbook", "*.xlsx")])
        if not path:
            return
        names = list(osd.REPORTS) if all_reports else [self.report.get()]
        items = [(n, osd.run_report(n, flt)) for n in names]
        try:
            deps.with_install(self, lambda: rc.export_multi(path, items, self._ftext(flt)), "Excel export")
        except reports.ReportError as e:
            _warn(self, "Export", str(e))
            return
        if messagebox.askyesno("Export", f"Saved:\n{path}\n\nOpen it now?", parent=self):
            try:
                pr.open_file(path)
            except OSError as e:
                _warn(self, "Export", str(e))


# =========================================================================== #
# Shop Stock Inward Report — monthly calendar with delivery days highlighted
# =========================================================================== #
WH_GREEN = "#2E7D32"
SUP_BLUE = "#1565C0"
BOTH_TEAL = "#00838F"
TRANSIT_ORANGE = "#E65100"
WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


class InwardReportPanel(ctk.CTkFrame):
    """Interactive month calendar (delivery days highlighted) → filter the inward table below → Excel."""

    def __init__(self, master, win):
        super().__init__(master, fg_color="transparent")
        self.win = win
        self._shop_ids = {}
        self._dates = {}
        self._result = None
        today = date.today()
        self.year, self.month = today.year, today.month
        self.sel = ("day", today.isoformat())
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1, minsize=200)   # the table never collapses

        # ---- top: calendar (left) + filters / selection summary (right) ----
        top = ctk.CTkFrame(self)
        top.grid(row=0, column=0, sticky="ew")
        top.grid_columnconfigure(1, weight=1)
        cal = ctk.CTkFrame(top, fg_color="transparent")
        cal.grid(row=0, column=0, sticky="nw", padx=12, pady=10)
        nav = ctk.CTkFrame(cal, fg_color="transparent")
        nav.grid(row=0, column=0, columnspan=7, sticky="ew", pady=(0, 6))
        nav.grid_columnconfigure(1, weight=1)
        ctk.CTkButton(nav, text="‹", width=34, fg_color=TEAL, hover_color=TEAL_HOVER,
                      command=lambda: self._shift(-1)).grid(row=0, column=0)
        self.month_lbl = ctk.CTkButton(nav, text="", fg_color="transparent", hover_color=("gray85", "gray25"),
                                       text_color=("gray10", "gray90"), font=ctk.CTkFont(size=16, weight="bold"),
                                       command=self._pick_month)
        self.month_lbl.grid(row=0, column=1, sticky="ew", padx=6)
        ctk.CTkButton(nav, text="›", width=34, fg_color=TEAL, hover_color=TEAL_HOVER,
                      command=lambda: self._shift(1)).grid(row=0, column=2)
        ctk.CTkButton(nav, text="Today", width=60, fg_color="transparent", border_width=1,
                      text_color=("gray20", "gray80"), command=self._today).grid(row=0, column=3, padx=(6, 0))
        for c, d in enumerate(WEEKDAYS):
            ctk.CTkLabel(cal, text=d, width=58, text_color="gray", font=ctk.CTkFont(size=11, weight="bold")).grid(
                row=1, column=c, padx=2)
        self.cells = []
        for r in range(6):
            row = []
            for c in range(7):
                b = ctk.CTkButton(cal, text="", width=58, height=44, corner_radius=8, border_width=0,
                                  font=ctk.CTkFont(size=13))
                b.grid(row=r + 2, column=c, padx=2, pady=2)
                row.append(b)
            self.cells.append(row)
        legend = ctk.CTkFrame(cal, fg_color="transparent")
        legend.grid(row=8, column=0, columnspan=7, sticky="w", pady=(6, 0))
        for color, txt in ((WH_GREEN, "Main Warehouse"), (SUP_BLUE, "Supplier"), (BOTH_TEAL, "Both"),
                           (TRANSIT_ORANGE, "Transit variance (outline)")):
            ctk.CTkLabel(legend, text="  ", width=14, fg_color=color, corner_radius=4).pack(side="left", padx=(0, 4))
            ctk.CTkLabel(legend, text=txt, font=ctk.CTkFont(size=11)).pack(side="left", padx=(0, 10))

        side = ctk.CTkFrame(top, fg_color="transparent")
        side.grid(row=0, column=1, sticky="nsew", padx=(8, 12), pady=10)
        side.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(side, text="Shop").grid(row=0, column=0, sticky="w")
        self.shop = SearchSelect(side, values=[ALL_SHOPS], width=240, fg_color=TEAL, button_color=TEAL_HOVER,
                                 button_hover_color=TEAL_HOVER, command=lambda _: self._shop_changed())
        self.shop.grid(row=1, column=0, sticky="w")
        ctk.CTkLabel(side, text="…or choose a date range").grid(row=2, column=0, sticky="w", pady=(10, 0))
        rng = ctk.CTkFrame(side, fg_color="transparent")
        rng.grid(row=3, column=0, sticky="w")
        self.d1 = DateEntry(rng)
        self.d1.pack(side="left")
        ctk.CTkLabel(rng, text="to").pack(side="left", padx=6)
        self.d2 = DateEntry(rng)
        self.d2.pack(side="left")
        ctk.CTkButton(rng, text="Show Range", width=100, fg_color=TEAL, hover_color=TEAL_HOVER,
                      command=self._apply_range).pack(side="left", padx=(8, 0))
        btns = ctk.CTkFrame(side, fg_color="transparent")
        btns.grid(row=4, column=0, sticky="w", pady=(10, 0))
        ctk.CTkButton(btns, text="Whole Month", width=110, fg_color="transparent", border_width=1,
                      text_color=("gray20", "gray80"), command=self._whole_month).pack(side="left")
        ctk.CTkButton(btns, text="⬇ Export to Excel", width=150, fg_color="#1F6E43", hover_color="#165232",
                      command=self._export).pack(side="left", padx=(8, 0))
        self.sel_lbl = ctk.CTkLabel(side, text="", font=ctk.CTkFont(size=17, weight="bold"), anchor="w",
                                    text_color=(TEAL, "#4DB6AC"))
        self.sel_lbl.grid(row=5, column=0, sticky="ew", pady=(14, 0))
        self.month_info = ctk.CTkLabel(side, text="", anchor="w", justify="left", text_color="gray")
        self.month_info.grid(row=6, column=0, sticky="ew", pady=(2, 0))

        import clean_report
        self.band = clean_report.band(self)
        self.band.grid(row=1, column=0, sticky="ew", pady=(6, 6), ipady=6)
        self.holder = ctk.CTkFrame(self, fg_color="transparent")
        self.holder.grid(row=2, column=0, sticky="nsew")
        self.holder.grid_columnconfigure(0, weight=1)
        self.holder.grid_rowconfigure(0, weight=1)
        self.table = None
        self.footer = clean_report.SummaryBlock(self)
        self.footer.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        self.note = ctk.CTkLabel(self, text="", text_color="gray", anchor="w", justify="left", wraplength=1200)
        self.note.grid(row=4, column=0, sticky="ew", pady=(4, 0))

    # ---- state ----
    def open(self, shop_id=None):
        shops = osd.get_own_shops()
        self._shop_ids = {s["name"]: s["id"] for s in shops}
        self.shop.configure(values=[ALL_SHOPS] + list(self._shop_ids))
        self.shop.set(next((n for n, i in self._shop_ids.items() if i == shop_id), ALL_SHOPS))
        self.refresh()

    def _shop_id(self):
        return self._shop_ids.get(self.shop.get())

    def _shop_changed(self):
        self.refresh()

    def _shift(self, step):
        m = self.month + step
        self.year, self.month = self.year + (m - 1) // 12, (m - 1) % 12 + 1
        self._whole_month()

    def _today(self):
        t = date.today()
        self.year, self.month = t.year, t.month
        self.sel = ("day", t.isoformat())
        self.refresh()

    def _pick_month(self):
        self._whole_month()

    def _month_bounds(self):
        import calendar
        last = calendar.monthrange(self.year, self.month)[1]
        return f"{self.year:04d}-{self.month:02d}-01", f"{self.year:04d}-{self.month:02d}-{last:02d}"

    def _whole_month(self):
        self.sel = ("range",) + self._month_bounds()
        self.refresh()

    def _click(self, d):
        if d[:7] != f"{self.year:04d}-{self.month:02d}":         # a grey day of the next / previous month
            self.year, self.month = int(d[:4]), int(d[5:7])
        self.sel = ("day", d)
        self.refresh()

    def _apply_range(self):
        d1, d2 = self.d1.get(), self.d2.get()
        try:
            db._check_date(d1)
            db._check_date(d2)
            if d1 > d2:
                raise db.ValidationError("'From' is after 'To'.")
        except db.ValidationError as e:
            _warn(self, "Shop Stock Inward Report", str(e))
            return
        self.sel = ("range", d1, d2)
        self.year, self.month = int(d1[:4]), int(d1[5:7])
        self.refresh()

    def _filters(self):
        d1, d2 = (self.sel[1], self.sel[1]) if self.sel[0] == "day" else (self.sel[1], self.sel[2])
        return {"shop_id": self._shop_id(), "d1": d1, "d2": d2}

    def _ftext(self, flt):
        when = flt["d1"] if flt["d1"] == flt["d2"] else f"{flt['d1']} to {flt['d2']}"
        return f"Shop: {self.shop.get()}   ·   Date: {when}"

    # ---- drawing ----
    def refresh(self):
        self._draw_calendar()
        self._load_table()

    def _draw_calendar(self):
        import calendar
        self.month_lbl.configure(text=date(self.year, self.month, 1).strftime("%B %Y"))
        self._dates = osd.get_inward_dates(self._shop_id())
        weeks = calendar.Calendar(firstweekday=0).monthdatescalendar(self.year, self.month)
        flt = self._filters()
        today = date.today().isoformat()
        n_days = wh_days = sup_days = 0
        m_kg = m_pkt = m_tr = 0.0
        for r in range(6):
            for c in range(7):
                b = self.cells[r][c]
                if r >= len(weeks):
                    b.grid_remove()
                    continue
                b.grid()
                d = weeks[r][c]
                ds = d.isoformat()
                info = self._dates.get(ds)
                in_month = d.month == self.month
                selected = flt["d1"] <= ds <= flt["d2"]
                if info and in_month:
                    n_days += 1
                    wh_days += 1 if info["warehouse"] else 0
                    sup_days += 1 if info["supplier"] else 0
                    m_kg += info["kg"]
                    m_pkt += info.get("pkt", 0)
                    m_tr += info["transit_kg"]
                if info:
                    color = BOTH_TEAL if info["warehouse"] and info["supplier"] else \
                        (WH_GREEN if info["warehouse"] else SUP_BLUE)
                    text = f"{d.day}\n● {info['count']}"
                    fg = color if in_month else ("#A5C8A7", "#3C5A3E")
                    tc = "white"
                    font = ctk.CTkFont(size=13, weight="bold")
                    hover = TEAL_HOVER
                else:
                    text = str(d.day)
                    fg = ("gray92", "gray20") if in_month else "transparent"
                    tc = ("gray10", "gray90") if in_month else ("gray65", "gray40")
                    font = ctk.CTkFont(size=13)
                    hover = ("gray80", "gray30")
                border, bcol = 0, None
                if info and info["transit_kg"] > 0:
                    border, bcol = 3, TRANSIT_ORANGE
                if selected and in_month and not (info and info["transit_kg"] > 0):
                    border, bcol = 3, ("#1F3A5F", "#FFD54F")
                    if not info:
                        fg = ("#D6E4F0", "#2C3E50")
                if ds == today and not selected:
                    border, bcol = max(border, 2), bcol or ("gray40", "gray70")
                kw = {"border_color": bcol} if bcol else {}
                b.configure(text=text, fg_color=fg, text_color=tc, font=font, hover_color=hover,
                            border_width=border, command=lambda v=ds: self._click(v), **kw)
        self.month_info.configure(
            text=(f"{date(self.year, self.month, 1).strftime('%B')}: {n_days} delivery day(s) "
                  f"· {wh_days} warehouse · {sup_days} supplier\n{db.fmt_unit_totals(m_kg - m_pkt, m_pkt)} received"
                  + (" · transit variance" if m_tr > 0 else ""))
            if n_days else f"No stock inward in {date(self.year, self.month, 1).strftime('%B %Y')}.")
        if self.sel[0] == "day":
            self.sel_lbl.configure(text="📅 " + datetime.strptime(self.sel[1], "%Y-%m-%d").strftime("%A, %d %B %Y"))
        else:
            self.sel_lbl.configure(text=f"📅 {self.sel[1]}  →  {self.sel[2]}")
        self.d1.set(flt["d1"])
        self.d2.set(flt["d2"])

    def _load_table(self):
        flt = self._filters()
        res = osd.run_report("Shop Stock Inward Report", flt)
        self._result = res
        if self.table is not None:
            self.table.destroy()
        cols = [(k, h, w, "e" if kind in ("kg", "money", "int") else ("center" if kind == "date" else "w"))
                for k, h, kind, w in res["columns"]]
        self.table = Table(self.holder, cols, shrink=sum(c[2] for c in cols) <= 1350)
        self.table.grid(row=0, column=0, sticky="nsew")
        self.table.tree.tag_configure("wh", foreground=WH_GREEN)
        self.table.tree.tag_configure("sup", foreground=SUP_BLUE)
        self.table.tree.tag_configure("transit", foreground=TRANSIT_ORANGE, font=("Segoe UI", 10, "bold"))
        kinds = {k: kind for k, _, kind, _ in res["columns"]}

        import clean_report

        def fmt(r, k, v):
            if v is None or v == "":
                return "" if kinds[k] != "kg" else "—"
            return clean_report.unit_cell(r, kinds[k], v, lambda x, kd: kg(x) if kd == "kg" else money(x)
                                          if kd == "money" else str(x))
        rows = res["rows"]
        self.table.load([tuple(fmt(r, k, r.get(k)) for k, *_ in res["columns"]) for r in rows],
                        iid_key=lambda n: str(n),
                        tag_fn=lambda n: "transit" if (rows[n].get("transit_kg") or 0) > 0 else
                        ("wh" if rows[n].get("source") == "WAREHOUSE" else "sup" if rows[n].get("source") else None))
        self.note.configure(text=res.get("note", "") if rows else
                            "No stock inward for this shop on the selected date(s). Highlighted calendar days "
                            "had deliveries — click one, or choose a date range.")
        import clean_report
        clean_report.mark_totals(self.table, res, rows)
        self.band.configure(text=f"   Shop Stock Inward Report   ·   {self._ftext(flt)}")
        self.footer.show(res["summary"], _summary_fmt)

    def _export(self):
        import reports
        import reports_center as rc
        import deps
        import printing as pr
        flt = self._filters()
        folder = os.path.join(reports.REPORT_DIR, "Own Shops")
        os.makedirs(folder, exist_ok=True)
        clean = lambda t: "".join(ch if ch.isalnum() or ch == "-" else "_" for ch in t).strip("_")
        shop = clean(self.shop.get()) if flt.get("shop_id") else "All_Own_Shops"
        when = flt["d1"] if flt["d1"] == flt["d2"] else f"{flt['d1']}_to_{flt['d2']}"
        path = filedialog.asksaveasfilename(parent=self, title="Export Shop Stock Inward Report", initialdir=folder,
                                            initialfile=f"Shop_Stock_Inward_{shop}_{when}.xlsx",
                                            defaultextension=".xlsx", filetypes=[("Excel workbook", "*.xlsx")])
        if not path:
            return
        res = osd.run_report("Shop Stock Inward Report", flt)
        try:
            deps.with_install(self, lambda: rc.export_multi(path, [("Shop Stock Inward Report", res)],
                                                            self._ftext(flt)), "Excel export")
        except reports.ReportError as e:
            _warn(self, "Export", str(e))
            return
        if messagebox.askyesno("Export", f"Saved:\n{path}\n\nOpen it now?", parent=self):
            try:
                pr.open_file(path)
            except OSError as e:
                _warn(self, "Export", str(e))
