"""Route Unload & Close (replaces Route Reconciliation / shop returns), Step 3 of the ex-van workflow.

There are no shop-by-shop returns: shops are only billed for what they kept. Pick a route whose lorry is
out in the active session and the screen shows, per product:
    Total Loaded | Sold – All Bills | Expected Unload (= Loaded − Sold) | Actual Unload ✎ |
    Shrinkage / Loss | SR Shortage
Actual Unload starts at the Expected Unload; the operator only edits rows where the warehouse scale
differs. The missing weight (Expected − Actual) is split by the Allowable Unload Shrinkage Threshold
(Settings › Unload Tolerance): up to the threshold = Shrinkage / Loss (session loss at buying price),
above it = SR Shortage (charged to the route's SR at selling price).

'Confirm Unload & Close Route' (one transaction):
  1. adds only the ACTUAL kg back into Main Warehouse Stock (Stock Log: 'Route Unload', UNL-00001 …)
  2. records shrinkage (session_shrinkage_adjustments) and SR shortages (SR Shortage Ledger)
  3. marks every bill of the route Delivered -> Finance > Route Sale Settlements, posted to shop ledgers
  4. closes the route for this session (so it passes the Session End check)
"""

from tkinter import messagebox
import customtkinter as ctk

import database as db
import printing as pr
from loading_view import run_pdf
from ui_common import (qty, SearchSelect, Table, EditableTable, title_font, section_font, money, kg, stat_card,
                       BRAND, BRAND_HOVER)

NONE_OPEN = "— no lorry out —"


class UnloadView(ctk.CTkFrame):
    def __init__(self, master, on_stock_changed=None, on_ledger_changed=None):
        super().__init__(master, fg_color="transparent")
        self.on_stock_changed = on_stock_changed
        self.on_ledger_changed = on_ledger_changed
        self._trips = {}
        self._rows, self.actuals, self._trip_id = [], {}, None
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        ctk.CTkLabel(head, text="Route Unload & Close", font=title_font()).pack(side="left")
        ctk.CTkLabel(head, text="Lorry → Warehouse", text_color="gray").pack(side="left", padx=12, pady=(6, 0))
        self.mode = ctk.CTkSegmentedButton(head, values=["Unload", "History"], command=self._switch,
                                           selected_color=BRAND, selected_hover_color=BRAND_HOVER)
        self.mode.set("Unload")
        self.mode.pack(side="right")

        self.page_unload = ctk.CTkFrame(self, fg_color="transparent")
        self.page_hist = ctk.CTkFrame(self, fg_color="transparent")
        for p in (self.page_unload, self.page_hist):
            p.grid(row=1, column=0, sticky="nsew")
        self._build_unload(self.page_unload)
        self._build_history(self.page_hist)
        self.page_unload.tkraise()

    # ------------------------------------------------------------------ #
    def _build_unload(self, f):
        f.grid_columnconfigure(0, weight=8, uniform="u")
        f.grid_columnconfigure(1, weight=5, uniform="u")
        f.grid_rowconfigure(3, weight=1)
        bar = ctk.CTkFrame(f)
        bar.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 10))
        ctk.CTkLabel(bar, text="Session").grid(row=0, column=0, sticky="w", padx=(14, 6), pady=(8, 0))
        ctk.CTkLabel(bar, text="Route (lorry out in this session)").grid(row=0, column=1, sticky="w", padx=6,
                                                                       pady=(8, 0))
        self.ses_label = ctk.CTkLabel(bar, text="—", font=ctk.CTkFont(size=14, weight="bold"), width=90, anchor="w")
        self.ses_label.grid(row=1, column=0, sticky="w", padx=(14, 6), pady=(0, 10))
        self.route_menu = SearchSelect(bar, values=[NONE_OPEN], width=330, command=lambda _: self.load(),
                                       fg_color=BRAND, button_color=BRAND_HOVER, button_hover_color=BRAND_HOVER)
        self.route_menu.grid(row=1, column=1, sticky="w", padx=6, pady=(0, 10))
        self.info = ctk.CTkLabel(bar, text="", text_color="gray", anchor="w")
        self.info.grid(row=1, column=2, sticky="w", padx=12, pady=(0, 10))

        cards = ctk.CTkFrame(f, fg_color="transparent")
        cards.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 10))
        self.cards = {}
        for i, (k, t) in enumerate([("loaded", "Total Loaded"), ("sold", "Sold – All Bills"),
                                    ("expected", "Expected Unload"), ("actual", "Actual Unload"),
                                    ("shrink", "Shrinkage / Loss"), ("short", "SR Shortage")]):
            cards.grid_columnconfigure(i, weight=1, uniform="c")
            fr, lab = stat_card(cards, t)
            fr.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 8, 0))
            self.cards[k] = lab

        sel = ctk.CTkFrame(f, fg_color="transparent")
        sel.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(0, 4))
        self.view_sel = ctk.CTkSegmentedButton(sel, values=["Lorry Product Summary", "Shop Bills"],
                                               command=self._view_changed, selected_color=BRAND,
                                               selected_hover_color=BRAND_HOVER)
        self.view_sel.set("Lorry Product Summary")
        self.view_sel.pack(side="left")
        self.rule_label = ctk.CTkLabel(sel, text="", text_color="gray", anchor="e")
        self.rule_label.pack(side="right")
        self.table = EditableTable(
            f, [("id", "ID", 64, "center"), ("name", "Product Name", 125, "w"),
                ("loaded", "Total Loaded", 135, "e"), ("sold", "Sold – All Bills", 158, "e"),
                ("exp", "Expected Unload", 162, "e"), ("act", "Actual Unload ✎", 162, "e"),
                ("shr", "Shrinkage / Loss", 162, "e"), ("sho", "SR Shortage", 135, "e")],
            editable=["act"], get_value=lambda iid, k: f"{self._actual(iid):g}", on_edit=self._actual_edited,
            on_error=lambda m: messagebox.showwarning("Route Unload & Close", m, parent=self))
        self.table.grid(row=3, column=0, columnspan=2, sticky="nsew")
        self.table.tree.tag_configure("short", foreground="#C62828")
        self.table.tree.tag_configure("shrink", foreground="#B26A00")
        self.bills = Table(f, [("bill", "Bill", 95, "center"), ("shop", "Shop", 200, "w"),
                               ("date", "Date", 95, "center"), ("kg", "Quantity", 130, "e"), ("net", "Net (Rs.)", 120, "e")])
        self.bills.grid(row=3, column=0, columnspan=2, sticky="nsew")
        self.table.tkraise()

        foot = ctk.CTkFrame(f, fg_color="transparent")
        foot.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(10, 0))
        foot.grid_columnconfigure(0, weight=1)
        self.notes = ctk.CTkEntry(foot, placeholder_text="Notes (optional)")
        self.notes.grid(row=0, column=0, sticky="ew")
        self.print_after = ctk.CTkCheckBox(foot, text="Print Unload Sheet", fg_color=BRAND, hover_color=BRAND_HOVER,
                                           checkbox_width=18, checkbox_height=18)
        self.print_after.select()
        self.print_after.grid(row=0, column=1, padx=12)
        self.confirm_btn = ctk.CTkButton(foot, text="Confirm Unload & Close Route", width=260, height=40,
                                         fg_color=BRAND, hover_color=BRAND_HOVER,
                                         font=ctk.CTkFont(size=14, weight="bold"), command=self._confirm)
        self.confirm_btn.grid(row=0, column=2)

    def _build_history(self, f):
        f.grid_columnconfigure(0, weight=1)
        f.grid_rowconfigure(1, weight=1)
        bar = ctk.CTkFrame(f, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self.search = ctk.CTkEntry(bar, placeholder_text="Search unload no., route or session…", width=280)
        self.search.pack(side="left")
        self.search.bind("<KeyRelease>", lambda e: self.refresh_history())
        ctk.CTkButton(bar, text="Print Unload Sheet", width=160, fg_color=BRAND, hover_color=BRAND_HOVER,
                      command=self._print_selected).pack(side="right")
        self.hist = Table(f, [("no", "Unload No.", 95, "center"), ("ses", "Session", 75, "center"),
                              ("route", "Route", 120, "w"), ("sr", "SR", 90, "w"),
                              ("at", "Closed At", 125, "center"), ("loaded", "Loaded", 120, "e"),
                              ("sold", "Sold", 120, "e"), ("un", "Actual Unload", 120, "e"),
                              ("shr", "Shrinkage", 110, "e"), ("sho", "SR Shortage", 110, "e"),
                              ("bills", "Bills", 50, "center"), ("billed", "Billed (Rs.)", 115, "e")])
        self.hist.grid(row=1, column=0, sticky="nsew")
        self.hist.tree.bind("<Double-1>", lambda e: self._print_selected())

    # ------------------------------------------------------------------ #
    def _switch(self, v):
        (self.page_unload if v == "Unload" else self.page_hist).tkraise()
        if v == "History":
            self.refresh_history()

    def on_show(self):
        self.refresh_lists()
        self.load()
        self.refresh_history()

    def on_prices_changed(self, changes):
        """Live default-price sync: the shrinkage (buying) and SR shortage (selling) values on screen use the new
        registry prices; they are locked on each line when the route is closed."""
        if getattr(self, "_rows", None):
            self._render()

    def refresh_lists(self):
        ses = db.get_active_session()
        self.ses_label.configure(text=ses["session_no"] if ses else "none",
                                 text_color=("gray10", "gray90") if ses else "#C62828")
        trips = db.get_route_trips(status="LOADED")
        self._trips = {f'{t["route"]}  ·  SR {t["sr"] or "—"}  ·  {t["bills"]} bill(s)': t for t in trips}
        cur = self.route_menu.get()
        vals = list(self._trips) or [NONE_OPEN]
        keep = next((k for k in self._trips if k.split("  ·")[0] == cur.split("  ·")[0]), None)
        self.route_menu.configure(values=vals)
        self.route_menu.set(keep or vals[0])

    def _trip(self):
        return self._trips.get(self.route_menu.get())

    def _view_changed(self, v):
        (self.table if v.startswith("Lorry") else self.bills).tkraise()

    def _actual(self, pid):
        r = next(x for x in self._rows if x["product_id"] == pid)
        return self.actuals.get(pid, round(max(r["remaining"], 0), 3))

    def _actual_edited(self, pid, key, text):
        r = next(x for x in self._rows if x["product_id"] == pid)
        v = db.check_qty(text, r.get("unit_type"), allow_zero=True)    # whole packets for Packet items
        if abs(v - max(r["remaining"], 0)) < 0.0005:
            self.actuals.pop(pid, None)
        else:
            self.actuals[pid] = v
        self._render()

    def _split(self, r):
        expected = round(max(r["remaining"], 0), 3)
        actual = self._actual(r["product_id"])
        # packets don't lose weight: no shrinkage allowance, every missing packet is an SR shortage
        rule = ("KG", 0.0) if db.is_packet(r.get("unit_type")) else self._rule
        return (expected, actual) + db.split_unload(r["loaded"], expected, actual, *rule)

    def load(self):
        t = self._trip()
        self._rule = db.get_shrink_rule()
        self.rule_label.configure(text=f"Allowable shrinkage: {db.shrink_rule_text(*self._rule)}  "
                                       "(Settings › Unload Tolerance)  ·  double-click Actual Unload to edit")
        if not t:
            self._rows, self.actuals, self._trip_id = [], {}, None
            self.table.load([])
            self.bills.load([])
            for lab in self.cards.values():
                lab.configure(text="—")
            self.info.configure(text="No lorry is out in this session." if db.get_active_session()
                                else "No active session.")
            self.confirm_btn.configure(state="disabled")
            return
        if t["id"] != self._trip_id:            # another route: forget typed actuals
            self.actuals, self._trip_id = {}, t["id"]
        self._rows = db.lorry_stock(t["route_id"])
        self.actuals = {k: v for k, v in self.actuals.items() if any(r["product_id"] == k for r in self._rows)}
        lines = db.get_open_bill_lines(t["route_id"])
        um = db.get_unit_map()
        bills = {}
        for l in lines:
            b = bills.setdefault(l["bill_no"], {"shop": l["shop"], "date": l["order_date"], "kg": 0.0, "pkt": 0.0,
                                                "net": 0.0})
            u = l.get("unit_type_at_time") or um.get(l["product_id"])
            b["pkt" if db.is_packet(u) else "kg"] += l["quantity_kg"]
            b["net"] += l["line_total"]
        self.bills.load([(no, b["shop"], b["date"], db.fmt_unit_totals(b["kg"], b["pkt"]), money(b["net"]))
                         for no, b in bills.items()])
        self.view_sel.configure(values=["Lorry Product Summary", f"Shop Bills ({len(bills)}) · "
                                                                 f"Rs. {money(sum(b['net'] for b in bills.values()))}"])
        self.view_sel.set("Lorry Product Summary")
        self.table.tkraise()
        self.info.configure(text=f'{t["loads"]} load(s) since {t["opened_at"][:16]}  ·  SR: {t["sr"] or "not set"}')
        self.confirm_btn.configure(state="normal")
        self._render()

    def _render(self):
        rows, out, tags = self._rows, [], []
        tot = {"loaded": 0.0, "sold": 0.0, "exp": 0.0, "act": 0.0, "shr": 0.0, "sho": 0.0, "shr_v": 0.0, "sho_v": 0.0}
        pkt = {k: 0.0 for k in ("loaded", "sold", "exp", "act", "shr", "sho")}   # packet part of each total
        prices = {p["product_id"]: p for p in db.get_products()}
        for r in rows:
            expected, actual, missing, shrink, short = self._split(r)
            edited = r["product_id"] in self.actuals
            u = r.get("unit_type")
            q = lambda v: qty(v, u)
            out.append((r["product_id"], r["product"], q(r["loaded"]), q(r["sold"]), q(expected),
                        ("✎ " if edited else "") + q(actual), q(shrink) if shrink else "—",
                        q(short) if short else "—"))
            tags.append("short" if short > 0 else ("shrink" if shrink else None))
            p = prices.get(r["product_id"], {})
            for k, v in (("loaded", r["loaded"]), ("sold", r["sold"]), ("exp", expected), ("act", actual),
                         ("shr", shrink), ("sho", short)):
                tot[k] += v
                if db.is_packet(u):
                    pkt[k] += v
            tot["shr_v"] += shrink * p.get("buying_price", 0)
            tot["sho_v"] += short * p.get("selling_price", 0)
        self.table.load(out, iid_key=lambda n: rows[n]["product_id"], tag_fn=lambda n: tags[n])
        T = lambda k: db.fmt_unit_totals(tot[k] - pkt[k], pkt[k])      # kg and packets never added together
        self.cards["loaded"].configure(text=T("loaded"))
        self.cards["sold"].configure(text=T("sold"))
        self.cards["expected"].configure(text=T("exp"))
        self.cards["actual"].configure(text=T("act"))
        for k in ("shrink", "short"):
            self.cards[k].configure(font=ctk.CTkFont(size=15, weight="bold"))
        self.cards["shrink"].configure(text=f'{T("shr")}\nRs. {money(tot["shr_v"])}' if rows else "—",
                                       text_color="#B26A00" if tot["shr"] > 0 else ("gray10", "gray90"))
        self.cards["short"].configure(text=f'{T("sho")}\nRs. {money(tot["sho_v"])}' if rows else "—",
                                      text_color="#C62828" if tot["sho"] > 0 else ("gray10", "gray90"))
        self._tot = tot
        self._T = T

    def unsaved_message(self):
        t = self._trip()
        if self.actuals and t:
            return f"Actual Unload weights typed for {t['route']} have not been confirmed yet"
        return None

    def refresh_history(self):
        rows = db.get_closed_trips(self.search.get().strip())
        F = lambda r, k: db.fmt_unit_totals(r[k + "_kg"] - r.get(k + "_pkt", 0), r.get(k + "_pkt", 0))
        self.hist.load([(r["unload_no"], r["session_no"], r["route"], r["sr"] or "—", r["closed_at"][:16],
                         F(r, "loaded"), F(r, "sold"), F(r, "unload"), F(r, "shrink"),
                         F(r, "shortage"), r["bills"], money(r["billed"]))
                        for r in rows], iid_key=lambda n: str(rows[n]["id"]))

    # ------------------------------------------------------------------ #
    def _confirm(self):
        t = self._trip()
        if not t:
            return
        keep = dict(self.actuals)
        self.load()
        self.actuals = {k: v for k, v in keep.items() if any(r["product_id"] == k for r in self._rows)}
        self._render()
        tot = self._tot
        lines = []
        for r in self._rows:
            expected, actual, missing, shrink, short = self._split(r)
            if actual > 0.0005 or missing:
                extra = ""
                u = r.get("unit_type")
                if shrink:
                    extra += f"  · shrinkage {qty(shrink, u)}"
                if short:
                    extra += f"  · SR shortage {qty(short, u)}"
                lines.append(f'  {r["product_id"]} {r["product"]}: {qty(actual, u)}{extra}')
        T = self._T
        msg = (f"Confirm Unload & Close for {t['route']}?\n\n"
               f"Back into the Main Warehouse (ACTUAL quantities, {T('act')}):\n" +
               ("\n".join(lines) or "  nothing (all sold)") + "\n\n")
        if tot["shr"]:
            msg += f"Shrinkage / Loss: {T('shr')} = Rs. {money(tot['shr_v'])} (session loss at buying price)\n"
        if tot["sho"]:
            msg += (f"SR Shortage: {T('sho')} = Rs. {money(tot['sho_v'])} charged to "
                    f"{t['sr'] or 'NO SR (Unassigned) — set the SR on Lorry Loading first if possible'}\n")
        msg += (f"\n{t['bills']} shop bill(s) will go to Finance › Route Sale Settlements and the route will be "
                "CLOSED for this session.")
        if not messagebox.askyesno("Route Unload & Close", msg, icon="warning", parent=self):
            return
        try:
            res = db.unload_route(t["route_id"], self.notes.get(), actuals=self.actuals)
        except db.ValidationError as e:
            messagebox.showwarning("Route Unload & Close", str(e), parent=self)
            self.on_show()
            return
        self.notes.delete(0, "end")
        self.actuals, self._trip_id = {}, None
        trip_id = t["id"]
        self.on_show()
        if self.on_stock_changed:
            self.on_stock_changed()
        if self.on_ledger_changed:
            self.on_ledger_changed()
        msg = (f"{res['unload_no']} saved ✓\n\n{T('act')} (actual) returned to the Main Warehouse.\n")
        if res["shrink_kg"]:
            msg += f"Shrinkage: {T('shr')} (Rs. {money(res['shrink_value'])}) recorded for the session.\n"
        if res["shortage_kg"]:
            msg += (f"SR Shortage: {T('sho')} (Rs. {money(res['shortage_value'])}) added to the "
                    f"SR Shortage Ledger ({t['sr'] or 'Unassigned'}).\n")
        msg += (f"{res['bills']} bill(s), Rs. {money(res['billed'])}, are now in Finance › Route Sale Settlements.\n"
                f"{t['route']} is closed for this session.")
        messagebox.showinfo("Route Unload & Close", msg, parent=self)
        if self.print_after.get():
            run_pdf(self, lambda: pr.build_unload_pdf(trip_id))

    def _print_selected(self):
        tid = self.hist.selected()
        if not tid:
            messagebox.showinfo("Print", "Select a closed route first.", parent=self)
            return
        run_pdf(self, lambda: pr.build_unload_pdf(int(tid)))
