"""Stock Adjustments, three tabs:

Damaged / Expired   write off spoiled stock (pick reason -> product -> Enter -> kg -> Enter adds a line)
Count Correction    physical stocktake: every product in one table — type the Actual Physical Stock, Enter / ↓
                    moves to the next row; one 'Save Count Correction Batch' (CC-001 …) sets Main Stock to the
                    counted kg. Kept apart from Damaged/Expired, sessions and session loss.
History             saved Damaged / Expired adjustments and Count Correction batches
"""

from datetime import date
from tkinter import messagebox
import customtkinter as ctk

import database as db
from ui_common import (pq, unit_of, unit_totals, SearchSelect, Table, EditableTable, AutoCompleteEntry, title_font, section_font, money, kg,
                       BRAND, BRAND_HOVER, DANGER, DANGER_HOVER, add_input_rule, show_invalid)

REASONS = {"Damaged": "DAMAGED", "Expired": "EXPIRED"}
TAB_DMG, TAB_CC, TAB_HIST = "Damaged / Expired", "Count Correction", "History"
ALL_CATS = "All categories"
GREEN, RED = "#2E7D32", "#C62828"


class AdjustmentsView(ctk.CTkFrame):
    def __init__(self, master, on_stock_changed=None):
        super().__init__(master, fg_color="transparent")
        self.on_stock_changed = on_stock_changed
        self.lines = []
        self._products, self._stock = {}, {}
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        ctk.CTkLabel(head, text="Stock Adjustments", font=title_font()).pack(side="left")
        self.mode = ctk.CTkSegmentedButton(head, values=[TAB_DMG, TAB_CC, TAB_HIST], command=self._switch,
                                           selected_color=BRAND, selected_hover_color=BRAND_HOVER,
                                           font=ctk.CTkFont(size=14, weight="bold"))
        self.mode.pack(side="right")

        self._actuals = {}
        self.new_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.cc_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.hist_frame = ctk.CTkFrame(self, fg_color="transparent")
        for f in (self.new_frame, self.cc_frame, self.hist_frame):
            f.grid(row=1, column=0, sticky="nsew")
        self._build_new(self.new_frame)
        self._build_cc(self.cc_frame)
        self._build_history(self.hist_frame)
        self.mode.set(TAB_DMG)
        self._switch(TAB_DMG)
        self.reload_sources()
        self.clear()

    # ================================================================== #
    def _build_new(self, f):
        f.grid_columnconfigure(0, weight=1)
        f.grid_rowconfigure(2, weight=1)

        hdr = ctk.CTkFrame(f)
        hdr.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        hdr.grid_columnconfigure(2, weight=1)
        ctk.CTkLabel(hdr, text="Date (YYYY-MM-DD)").grid(row=0, column=0, sticky="w", padx=(14, 6), pady=(10, 0))
        ctk.CTkLabel(hdr, text="Adjustment No.").grid(row=0, column=1, sticky="w", padx=6, pady=(10, 0))
        ctk.CTkLabel(hdr, text="Overall note (optional)").grid(row=0, column=2, sticky="w", padx=(6, 14), pady=(10, 0))
        self.date_entry = add_input_rule(ctk.CTkEntry(hdr, width=130), "date", required=True)
        self.date_entry.grid(row=1, column=0, padx=(14, 6), pady=(0, 12))
        self.adj_label = ctk.CTkLabel(hdr, text="", width=120, anchor="w",
                                      font=ctk.CTkFont(size=16, weight="bold"), text_color=BRAND)
        self.adj_label.grid(row=1, column=1, padx=6, pady=(0, 12))
        self.notes_entry = ctk.CTkEntry(hdr, placeholder_text="e.g. Cold room inspection, power cut spoilage")
        self.notes_entry.grid(row=1, column=2, sticky="ew", padx=(6, 14), pady=(0, 12))

        bar = ctk.CTkFrame(f)
        bar.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        bar.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(bar, text="Reason").grid(row=0, column=0, sticky="w", padx=(14, 6), pady=(10, 0))
        ctk.CTkLabel(bar, text="Product (name or ID)").grid(row=0, column=1, sticky="w", padx=6, pady=(10, 0))
        self.qty_title = ctk.CTkLabel(bar, text="Kg to deduct")
        self.qty_title.grid(row=0, column=2, sticky="w", padx=6, pady=(10, 0))
        ctk.CTkLabel(bar, text="Line note").grid(row=0, column=3, sticky="w", padx=6, pady=(10, 0))
        self.reason = SearchSelect(bar, values=list(REASONS), width=140, command=self._reason_changed)
        self.reason.set("Damaged")
        self.reason.grid(row=1, column=0, padx=(14, 6))
        self.product_entry = AutoCompleteEntry(bar, get_items=self._product_items, on_select=self._product_chosen,
                                               placeholder_text="Type to search products…")
        self.product_entry.grid(row=1, column=1, sticky="ew", padx=6)
        self.qty_entry = add_input_rule(ctk.CTkEntry(bar, width=120, placeholder_text="0.000"), "kg")
        self.qty_entry.grid(row=1, column=2, padx=6)
        self.note_entry = ctk.CTkEntry(bar, width=170, placeholder_text="optional")
        self.note_entry.grid(row=1, column=3, padx=6)
        ctk.CTkButton(bar, text="Add to list  ↵", width=110, fg_color=BRAND, hover_color=BRAND_HOVER,
                      command=self._add_line).grid(row=1, column=4, padx=(6, 14))
        self.info_label = ctk.CTkLabel(bar, text="", text_color="gray", anchor="w")
        self.info_label.grid(row=2, column=0, columnspan=5, sticky="w", padx=14, pady=(2, 8))
        self.qty_entry.bind("<Return>", lambda e: self._add_line())
        self.note_entry.bind("<Return>", lambda e: self._add_line())
        self.qty_entry.bind("<KeyRelease>", lambda e: self._update_info(), add="+")

        self.table = Table(f, [
            ("no", "#", 36, "center"), ("id", "ID", 66, "center"), ("name", "Product", 200, "w"),
            ("reason", "Reason", 190, "w"), ("sys", "System kg", 100, "e"), ("chg", "Change kg", 100, "e"),
            ("val", "Value @ Cost", 115, "e"), ("note", "Note", 160, "w")])
        self.table.grid(row=2, column=0, sticky="nsew")
        self.table.tree.bind("<Delete>", lambda e: self._remove_line())

        foot = ctk.CTkFrame(f, fg_color="transparent")
        foot.grid(row=3, column=0, sticky="ew", pady=(10, 0))
        foot.grid_columnconfigure(1, weight=1)
        ctk.CTkButton(foot, text="Remove Item", width=110, fg_color=DANGER, hover_color=DANGER_HOVER,
                      command=self._remove_line).grid(row=0, column=0, sticky="w")
        self.total_label = ctk.CTkLabel(foot, text="", font=ctk.CTkFont(size=16, weight="bold"), anchor="e")
        self.total_label.grid(row=0, column=1, sticky="e", padx=12)
        self.pending_label = ctk.CTkLabel(foot, text="", text_color="#B26A00", anchor="e",
                                          font=ctk.CTkFont(weight="bold"))
        self.pending_label.grid(row=1, column=1, columnspan=3, sticky="e", padx=(12, 0), pady=(4, 0))
        ctk.CTkButton(foot, text="Clear", width=80, fg_color="transparent", border_width=1,
                      text_color=("gray20", "gray80"), command=self._confirm_clear).grid(row=0, column=2, padx=(0, 8))
        ctk.CTkButton(foot, text="Save Adjustment", width=160, height=38, fg_color=BRAND, hover_color=BRAND_HOVER,
                      font=ctk.CTkFont(size=14, weight="bold"), command=self._save).grid(row=0, column=3)

    # ---- sources ----
    def reload_sources(self):
        self._products = {p["product_id"]: p for p in db.get_products()}
        self._stock = {s["product_id"]: s["quantity_kg"] for s in db.get_stock()}
        self.adj_label.configure(text=db.preview_adj_no())
        self._render()
        if hasattr(self, "cc_table"):
            self._cc_load()

    def on_prices_changed(self, changes):
        """Live default-price sync: unsaved lines and the Count Correction sheet are valued at the new buying
        price (it is locked on each line when the batch is saved)."""
        self.reload_sources()
        pid = getattr(self.product_entry, "selected_key", None) if hasattr(self, "product_entry") else None
        if pid in changes:
            try:
                self._update_info()
            except Exception:
                pass

    def on_show(self):
        self.reload_sources()
        if self.mode.get() == TAB_HIST:
            self.refresh_history()

    def _product_items(self):
        return [(pid, f'{pid}   {p["name"]}   — {pq(self._projected(pid), pid)} in stock',
                 f'{pid} {p["name"]} {p["category"]}') for pid, p in self._products.items()]

    # stock after the lines already on this adjustment (in the order they will be saved)
    def _projected(self, pid, upto=None):
        q = self._stock.get(pid, 0.0)
        lines = self.lines if upto is None else self.lines[:upto]
        for l in sorted(lines, key=lambda x: x["reason"] == "COUNT"):
            if l["product_id"] != pid:
                continue
            q = l["counted_kg"] if l["reason"] == "COUNT" else q - l["quantity_kg"]
        return round(q, 3)

    def _reason_changed(self, value):
        self._qty_title_text()
        self._update_info()
        self.product_entry.focus_set()

    def _qty_title_text(self):
        pid = self.product_entry.selected_key
        a = db.unit_abbr(unit_of(pid)) if pid else "kg"
        self.qty_title.configure(text=f"Physical count ({a})" if REASONS[self.reason.get()] == "COUNT"
                                 else ("Packets to deduct" if a == "pkt" else "Kg to deduct"))

    def _product_chosen(self, key):
        self._qty_title_text()
        self.qty_entry.delete(0, "end")
        self.qty_entry.focus_set()
        self._update_info()

    def _update_info(self):
        pid = self.product_entry.selected_key
        if not pid:
            self.info_label.configure(text="")
            return
        p, cur = self._products[pid], self._projected(pid)
        u = unit_of(pid)
        text = f'{p["name"]}: {pq(cur, pid)} in system · cost Rs. {money(p["buying_price"])}/{db.unit_abbr(u)}'
        try:
            v = float(self.qty_entry.get())
            if REASONS[self.reason.get()] == "COUNT":
                d = round(v - cur, 3)
                text += f"   →   difference {'+' if d >= 0 else ''}{pq(d, pid)} (Rs. {money(d * p['buying_price'])})"
            else:
                text += f"   →   after: {pq(cur - v, pid)}"
        except ValueError:
            pass
        self.info_label.configure(text=text, text_color="gray")

    # ---- lines ----
    def _add_line(self):
        reason = REASONS[self.reason.get()]
        try:
            pid = self.product_entry.selected_key
            if not pid or pid not in self._products:
                raise db.ValidationError("Pick a product from the suggestion list.")
            v = db.check_qty(self.qty_entry.get().strip() or "x", unit_of(pid), allow_zero=True,
                             allow_negative=True)          # whole packets for Packet items
            cur = self._projected(pid)
            line = {"product_id": pid, "name": self._products[pid]["name"], "reason": reason,
                    "note": self.note_entry.get().strip()}
            if reason == "COUNT":
                if v < 0:
                    raise db.ValidationError("Physical count cannot be negative.")
                if any(l["product_id"] == pid and l["reason"] == "COUNT" for l in self.lines):
                    raise db.ValidationError("This product already has a count on this adjustment.")
                if abs(v - cur) < 0.0005:
                    raise db.ValidationError(f"The count matches the system ({pq(cur, pid)}) — nothing to adjust.")
                line["counted_kg"] = v
            else:
                if v <= 0:
                    raise db.ValidationError("Quantity to deduct must be greater than 0.")
                if any(l["product_id"] == pid and l["reason"] == "COUNT" for l in self.lines):
                    raise db.ValidationError("This product already has a count on this adjustment — "
                                             "add damaged/expired lines before the count.")
                if v > cur + 1e-9:
                    raise db.ValidationError(f"Only {pq(cur, pid)} of {line['name']} in stock.")
                line["quantity_kg"] = v
        except db.ValidationError as e:
            messagebox.showwarning("Add Item", str(e), parent=self)
            return
        self.lines.append(line)
        self._render()
        self.product_entry.clear()
        self.qty_entry.delete(0, "end")
        self.note_entry.delete(0, "end")
        self.info_label.configure(text="")
        self.product_entry.focus_set()

    def _remove_line(self):
        sel = self.table.selected()
        if sel is None:
            messagebox.showinfo("Remove", "Select a line first.", parent=self)
            return
        del self.lines[int(sel)]
        self._render()

    def _line_change(self, i):
        """(system kg before, change kg) for line i, in save order."""
        l = self.lines[i]
        order = sorted(range(len(self.lines)), key=lambda n: self.lines[n]["reason"] == "COUNT")
        q = self._stock.get(l["product_id"], 0.0)
        for n in order:
            x = self.lines[n]
            if x["product_id"] != l["product_id"]:
                continue
            before = q
            q = x["counted_kg"] if x["reason"] == "COUNT" else q - x["quantity_kg"]
            if n == i:
                return round(before, 3), round(q - before, 3)
        return 0.0, 0.0

    def _render(self):
        rows, tot_kg, tot_pkt, tot_val = [], 0.0, 0.0, 0.0
        label = {v: k for k, v in REASONS.items()}
        for i, l in enumerate(self.lines):
            before, chg = self._line_change(i)
            cost = self._products.get(l["product_id"], {}).get("buying_price", 0)
            val = chg * cost
            if db.is_packet(unit_of(l["product_id"])):
                tot_pkt += chg
            else:
                tot_kg += chg
            tot_val += val
            P = lambda v: pq(v, l["product_id"])
            reason = label[l["reason"]] + (f' (counted {P(l["counted_kg"])})' if l["reason"] == "COUNT" else "")
            rows.append((i + 1, l["product_id"], l["name"], reason, P(before), ("+" if chg > 0 else "") + P(chg),
                         money(val), l["note"]))
        self.table.load(rows, iid_key=lambda n: n,
                        tag_fn=lambda n: "alert" if self._line_change(n)[1] < 0 else None)
        self.total_label.configure(
            text=f"{len(self.lines)} line(s) · {db.fmt_unit_totals(tot_kg, tot_pkt)} · Rs. {money(tot_val)} at cost" if self.lines else "")
        self.pending_label.configure(
            text="⚠ Not saved yet — Main Stock changes only when you press Save Adjustment" if self.lines else "")

    def clear(self):
        self.lines = []
        self.product_entry.clear()
        for e in (self.qty_entry, self.note_entry, self.notes_entry, self.date_entry):
            e.delete(0, "end")
        self.date_entry.insert(0, date.today().isoformat())
        self.info_label.configure(text="")
        self._render()

    def _confirm_clear(self):
        if not self.lines or messagebox.askyesno("Clear", "Discard this adjustment?", parent=self):
            self.clear()

    def _save(self):
        if not self.lines:
            messagebox.showwarning("Save", "Add at least one line.", parent=self)
            return
        _, chg = zip(*[self._line_change(i) for i in range(len(self.lines))])
        if not messagebox.askyesno(
                "Save Adjustment",
                f"Save {len(self.lines)} adjustment line(s)?\n\nNet stock change: {sum(chg):+,.3f} kg\n\n"
                "Main Stock will be updated. Adjustments can't be edited afterwards.", parent=self):
            return
        try:
            res = db.save_stock_adjustment(self.date_entry.get().strip(), self.lines, self.notes_entry.get())
        except db.ValidationError as e:
            messagebox.showwarning("Save", str(e), parent=self)
            self.reload_sources()
            return
        messagebox.showinfo("Saved", f'{res["adj_no"]} saved. Net change {res["total_kg"]:+,.3f} kg.\n'
                                     "Main Stock updated.", parent=self)
        self.clear()
        self.reload_sources()
        if self.on_stock_changed:
            self.on_stock_changed()

    # ================================================================== #
    def _build_history(self, f):
        f.grid_columnconfigure(0, weight=1)
        f.grid_rowconfigure(1, weight=3)
        f.grid_rowconfigure(3, weight=2)
        top = ctk.CTkFrame(f, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        self.hist_kind = ctk.CTkSegmentedButton(top, values=["Damaged / Expired", "Count Corrections"],
                                                command=lambda _: self.refresh_history(), selected_color=BRAND,
                                                selected_hover_color=BRAND_HOVER)
        self.hist_kind.set("Damaged / Expired")
        self.hist_kind.pack(side="left")
        self.hist_search = ctk.CTkEntry(top, placeholder_text="Search number, product, note…", width=280)
        self.hist_search.pack(side="left", padx=10)
        self.hist_search.bind("<KeyRelease>", lambda e: self.refresh_history())
        self.hist_table = Table(f, [
            ("no", "Adj. No.", 110, "center"), ("date", "Date", 105, "center"), ("reasons", "Reasons", 220, "w"),
            ("items", "Lines", 60, "center"), ("kg", "Net kg", 110, "e"), ("val", "Value @ Cost", 130, "e"),
            ("notes", "Note", 200, "w")])
        self.hist_table.grid(row=1, column=0, sticky="nsew")
        self.hist_table.tree.bind("<<TreeviewSelect>>", self._show_items)
        self.hist_title = ctk.CTkLabel(f, text="Select an adjustment", font=section_font(), anchor="w")
        self.hist_title.grid(row=2, column=0, sticky="ew", pady=(12, 6))
        self.hist_items = Table(f, [
            ("id", "ID", 75, "center"), ("name", "Product", 220, "w"), ("reason", "Reason", 140, "w"),
            ("sys", "System kg", 105, "e"), ("chg", "Change kg", 105, "e"), ("val", "Value @ Cost", 120, "e"),
            ("note", "Note", 200, "w")])
        self.hist_items.grid(row=3, column=0, sticky="nsew")
        self.cc_hist = Table(f, [
            ("no", "Batch ID", 95, "center"), ("date", "Count Date", 100, "center"), ("at", "Saved At", 130, "center"),
            ("items", "Products", 75, "center"), ("kg", "Net kg", 100, "e"), ("plus", "Surplus (+Rs.)", 120, "e"),
            ("minus", "Deficit (−Rs.)", 120, "e"), ("net", "Net (Rs.)", 115, "e"), ("notes", "Notes", 200, "w")])
        self.cc_hist.grid(row=1, column=0, sticky="nsew")
        self.cc_hist.tree.bind("<<TreeviewSelect>>", self._show_cc_items)
        self.cc_hist_items = Table(f, [
            ("id", "ID", 75, "center"), ("name", "Product", 200, "w"), ("cat", "Category", 100, "w"),
            ("sys", "System Before", 125, "e"), ("act", "Counted", 110, "e"),
            ("diff", "Difference", 115, "e"), ("cost", "Buying Price", 120, "e"), ("val", "Variance (Rs.)", 120, "e")])
        self.cc_hist_items.grid(row=3, column=0, sticky="nsew")
        for t in (self.cc_hist, self.cc_hist_items):
            t.tree.tag_configure("pos", foreground=GREEN)
            t.tree.tag_configure("neg", foreground=RED)

    def _show_cc_items(self, _e=None):
        cid = self.cc_hist.selected()
        if not cid:
            return
        c = self._ccs[cid]
        self.hist_title.configure(text=f'{c["cc_no"]} · count date {c["cc_date"]} · saved {c["created_at"][:16]}'
                                       + (f' · {c["notes"]}' if c["notes"] else ""))
        items = db.get_count_correction_items(int(cid))
        P = lambda v, i: pq(v, i["product_id"], i.get("unit_type_at_time"))
        self.cc_hist_items.load([(i["product_id"], i["product"], i["category"], P(i["system_kg"], i), P(i["actual_kg"], i),
                                  ("+" if i["diff_kg"] > 0 else "") + P(i["diff_kg"], i),
                                  f'{money(i["unit_cost"])} {db.price_unit(i.get("unit_type_at_time"))}',
                                  money(i["value"])) for i in items],
                                iid_key=lambda n: n, tag_fn=lambda n: "pos" if items[n]["diff_kg"] > 0 else "neg")

    def refresh_history(self):
        cc = self.hist_kind.get() == "Count Corrections"
        for t in (self.hist_table, self.hist_items):
            t.grid_remove() if cc else t.grid()
        for t in (self.cc_hist, self.cc_hist_items):
            t.grid() if cc else t.grid_remove()
        if cc:
            rows = db.get_count_corrections(self.hist_search.get().strip())
            self._ccs = {str(c["id"]): c for c in rows}
            self.cc_hist.load([(c["cc_no"], c["cc_date"], c["created_at"][:16], c["items"], f'{c["net_kg"]:+,.3f}',
                                money(c["surplus_value"]), money(abs(c["deficit_value"])), money(c["net_value"]),
                                c["notes"]) for c in rows], iid_key=lambda n: str(rows[n]["id"]),
                              tag_fn=lambda n: "pos" if rows[n]["net_value"] >= 0 else "neg")
            self.cc_hist_items.load([])
            self.hist_title.configure(text="Select a Count Correction batch")
            return
        adjs = db.get_adjustments(self.hist_search.get().strip())
        self._adjs = {str(a["id"]): a for a in adjs}
        ids = [str(a["id"]) for a in adjs]
        rows = [(a["adj_no"], a["adj_date"],
                 ", ".join(db.ADJ_REASONS.get(r, r) for r in (a["reasons"] or "").split(",") if r),
                 a["item_count"], f'{a["total_kg"]:+,.3f}', money(a["total_value"]), a["notes"]) for a in adjs]
        self.hist_table.load(rows, iid_key=lambda n: ids[n])
        self.hist_items.load([])
        self.hist_title.configure(text="Select an adjustment")

    def _show_items(self, _e=None):
        aid = self.hist_table.selected()
        if not aid:
            return
        a = self._adjs[aid]
        self.hist_title.configure(text=f'{a["adj_no"]} · {a["adj_date"]} · entered {a["created_at"][:16]}')
        P = lambda v, i: pq(v, i["product_id"], i.get("unit_type_at_time"))
        rows = [(i["product_id"], i["product"], db.ADJ_REASONS[i["reason"]], P(i["system_kg"], i),
                 ("+" if i["change_kg"] > 0 else "") + P(i["change_kg"], i), money(i["value"]), i["note"])
                for i in db.get_adjustment_items(int(aid))]
        self.hist_items.load(rows, iid_key=lambda n: n)

    def unsaved_message(self):
        if self.lines:
            return f"{len(self.lines)} stock adjustment line(s) have not been saved yet"
        if self._actuals:
            return f"{len(self._actuals)} physical count(s) on the Count Correction tab have not been saved yet"
        return None

    def _switch(self, value):
        {TAB_DMG: self.new_frame, TAB_CC: self.cc_frame, TAB_HIST: self.hist_frame}[value].tkraise()
        self.product_entry.hide()
        if value == TAB_HIST:
            self.refresh_history()
        elif value == TAB_CC:
            self.reload_sources()
            self.after(50, self._cc_focus_first)

    # ================================================================== #
    # Count Correction (physical stocktake) — one table of all products
    # ================================================================== #
    def _build_cc(self, f):
        f.grid_columnconfigure(0, weight=1)
        f.grid_rowconfigure(2, weight=1)
        hdr = ctk.CTkFrame(f)
        hdr.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        hdr.grid_columnconfigure(4, weight=1)
        for c, t in enumerate(("Batch", "Count date", "Search product", "Category")):
            ctk.CTkLabel(hdr, text=t).grid(row=0, column=c, sticky="w", padx=(14 if c == 0 else 6, 6), pady=(8, 0))
        self.cc_no_lbl = ctk.CTkLabel(hdr, text="", width=80, anchor="w", text_color=BRAND,
                                      font=ctk.CTkFont(size=16, weight="bold"))
        self.cc_no_lbl.grid(row=1, column=0, padx=(14, 6), pady=(0, 10), sticky="w")
        self.cc_date = add_input_rule(ctk.CTkEntry(hdr, width=110), "date", required=True)
        self.cc_date.insert(0, date.today().isoformat())
        self.cc_date.grid(row=1, column=1, padx=6, pady=(0, 10))
        self.cc_search = ctk.CTkEntry(hdr, width=200, placeholder_text="name or ID…")
        self.cc_search.grid(row=1, column=2, padx=6, pady=(0, 10))
        self.cc_search.bind("<KeyRelease>", lambda e: self._cc_load())
        self.cc_cat = SearchSelect(hdr, values=[ALL_CATS], width=160, command=lambda _: self._cc_load())
        self.cc_cat.set(ALL_CATS)
        self.cc_cat.grid(row=1, column=3, padx=6, pady=(0, 10))
        self.cc_changed_only = ctk.CTkCheckBox(hdr, text="Show only counted rows", command=self._cc_load,
                                               fg_color=BRAND, hover_color=BRAND_HOVER, checkbox_width=18,
                                               checkbox_height=18)
        self.cc_changed_only.grid(row=1, column=4, padx=6, pady=(0, 10), sticky="w")
        ctk.CTkButton(hdr, text="⟳ Refresh System Stock", width=160, fg_color="transparent", border_width=1,
                      text_color=("gray20", "gray80"), command=self.reload_sources).grid(row=1, column=5, padx=(6, 14),
                                                                                       pady=(0, 10))
        ctk.CTkLabel(f, text="Click a row (or the first row) and type the kg on the scale — Enter or ↓ saves it and "
                             "jumps to the next product, ↑ goes back. Leave a product blank to skip it. The count can "
                             "only be the same as or LOWER than the system stock (shortage); extra stock must come in "
                             "through Inward Stock.", text_color="gray", anchor="w",
                     justify="left", wraplength=1100).grid(row=1, column=0, sticky="ew", pady=(0, 4))
        self.cc_table = EditableTable(
            f, [("id", "Product ID", 85, "center"), ("name", "Product", 210, "w"), ("cat", "Category", 110, "w"),
                ("sys", "System Stock", 150, "e"), ("act", "Actual Physical ✎", 165, "e"),
                ("diff", "Difference", 125, "e"), ("val", "Variance (Rs.)", 135, "e")],
            editable=["act"], get_value=lambda pid, k: self._actuals.get(pid, ""), on_edit=self._cc_edit,
            on_error=lambda m: messagebox.showwarning("Count Correction", m, parent=self), row_nav=True)
        self.cc_table.grid(row=2, column=0, sticky="nsew")
        self.cc_table.tree.tag_configure("pos", foreground=GREEN)
        self.cc_table.tree.tag_configure("neg", foreground=RED)
        self.cc_table.tree.tag_configure("same", foreground="gray")
        self.cc_table.tree.bind("<Delete>", lambda e: self._cc_clear_row())
        foot = ctk.CTkFrame(f, fg_color="transparent")
        foot.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        foot.grid_columnconfigure(0, weight=1)
        self.cc_tot = ctk.CTkLabel(foot, text="", anchor="w", font=ctk.CTkFont(size=15, weight="bold"))
        self.cc_tot.grid(row=0, column=0, columnspan=4, sticky="w")
        self.cc_notes = ctk.CTkEntry(foot, placeholder_text="Notes for this batch (optional) — e.g. Month-end stocktake")
        self.cc_notes.grid(row=1, column=0, sticky="ew", pady=(8, 0), padx=(0, 8))
        ctk.CTkButton(foot, text="Clear Counts", width=110, fg_color="transparent", border_width=1,
                      text_color=("gray20", "gray80"), command=self._cc_clear_all).grid(row=1, column=1, pady=(8, 0),
                                                                                       padx=(0, 8))
        ctk.CTkButton(foot, text="💾 Save Count Correction Batch", width=250, height=40, fg_color=BRAND,
                      hover_color=BRAND_HOVER, font=ctk.CTkFont(size=14, weight="bold"),
                      command=self._cc_save).grid(row=1, column=2, pady=(8, 0))

    def _cc_rows(self):
        cats = sorted({p["category"] for p in self._products.values()})
        vals = [ALL_CATS] + cats
        if list(self.cc_cat.cget("values") or []) != vals:
            cur = self.cc_cat.get()
            self.cc_cat.configure(values=vals)
            self.cc_cat.set(cur if cur in vals else ALL_CATS)
        q = self.cc_search.get().strip().lower()
        cat = self.cc_cat.get()
        out = []
        for pid, p in self._products.items():
            if cat != ALL_CATS and p["category"] != cat:
                continue
            if q and q not in pid.lower() and q not in p["name"].lower():
                continue
            if self.cc_changed_only.get() and pid not in self._actuals:
                continue
            out.append(pid)
        return out

    def _cc_values(self, pid):
        p = self._products[pid]
        sys_kg = round(self._stock.get(pid, 0.0), 3)
        a = self._actuals.get(pid)
        if a in (None, ""):
            return (pid, p["name"], p["category"], pq(sys_kg, pid), "", "", ""), None
        diff = round(float(a) - sys_kg, 3)
        val = diff * p["buying_price"]
        tag = "same" if abs(diff) < 0.0005 else ("pos" if diff > 0 else "neg")
        return (pid, p["name"], p["category"], pq(sys_kg, pid), pq(float(a), pid),
                "±0" if tag == "same" else ("+" if diff > 0 else "") + pq(diff, pid),
                "0.00" if tag == "same" else (("+" if val > 0 else "−") + money(abs(val)))), tag

    def _cc_load(self):
        self.cc_no_lbl.configure(text=db.preview_cc_no())
        pids = self._cc_rows()
        rows, tags = [], []
        for pid in pids:
            v, t = self._cc_values(pid)
            rows.append(v)
            tags.append(t)
        self.cc_table.load(rows, iid_key=lambda n: pids[n], tag_fn=lambda n: tags[n])
        self._cc_totals()

    def _cc_focus_first(self):
        kids = self.cc_table.tree.get_children()
        if kids and not self.cc_table.tree.selection():
            self.cc_table.tree.selection_set(kids[0])
            self.cc_table.tree.focus(kids[0])
        self.cc_table.tree.focus_set()

    def _cc_edit(self, pid, key, text):
        text = text.strip().replace(",", "")
        if text == "":
            self._actuals.pop(pid, None)
        else:
            v = db.check_qty(text, unit_of(pid), pid, allow_zero=True, allow_negative=True)
            if v < 0:
                raise db.ValidationError("Actual Physical Stock can't be negative.")
            sys_kg = round(self._stock.get(pid, 0.0), 3)
            if v > sys_kg + 0.0005:
                raise db.ValidationError(f"{pid}: {pq(v, pid)} is more than the system stock ({pq(sys_kg, pid)}).\n"
                                         "A Count Correction can only reduce stock (enter the same or a lower count). "
                                         "Extra stock must come in through Inward Stock (GRN).")
            self._actuals[pid] = v
        vals, tag = self._cc_values(pid)
        self.cc_table.tree.item(pid, values=vals, tags=(tag,) if tag else ())
        self._cc_totals()

    def _cc_clear_row(self):
        pid = self.cc_table.selected()
        if pid and pid in self._actuals:
            self._cc_edit(pid, "act", "")

    def _cc_clear_all(self):
        if self._actuals and not messagebox.askyesno("Clear Counts", f"Clear all {len(self._actuals)} typed "
                                                                     "count(s)?", parent=self):
            return
        self._actuals = {}
        self._cc_load()

    def _cc_summary(self):
        surplus = deficit = 0.0
        changed = 0
        for pid, a in self._actuals.items():
            if pid not in self._products:
                continue
            diff = round(float(a) - self._stock.get(pid, 0.0), 3)
            if abs(diff) < 0.0005:
                continue
            changed += 1
            v = diff * self._products[pid]["buying_price"]
            surplus, deficit = (surplus + v, deficit) if v > 0 else (surplus, deficit + v)
        return changed, surplus, deficit

    def _cc_totals(self):
        changed, surplus, deficit = self._cc_summary()
        if not self._actuals:
            self.cc_tot.configure(text="No counts typed yet.", text_color="gray")
            return
        self.cc_tot.configure(
            text=f"{len(self._actuals)} counted · {changed} lower than the system   |   Deficit −Rs. "
                 f"{money(abs(deficit))}   (not saved yet)",
            text_color=GREEN if surplus + deficit >= 0 else RED)

    def _cc_save(self):
        if not self._actuals:
            messagebox.showwarning("Count Correction", "Type the Actual Physical Stock for at least one product.",
                                   parent=self)
            return
        changed, surplus, deficit = self._cc_summary()
        if not changed:
            messagebox.showinfo("Count Correction", "Every counted product already matches the system stock — "
                                                    "nothing to correct.", parent=self)
            return
        if not messagebox.askyesno(
                "Save Count Correction Batch",
                f"Save batch {db.preview_cc_no()} dated {self.cc_date.get().strip()}?\n\n"
                f"{changed} product(s) will be reduced to the counted kg in Main Stock.\n"
                f"Deficit −Rs. {money(abs(deficit))}\n\n"
                "This is a stocktake correction — it is NOT counted as session loss or shrinkage.", parent=self):
            return
        try:
            res = db.save_count_correction(self.cc_date.get().strip(), self._actuals, self.cc_notes.get())
        except db.ValidationError as e:
            show_invalid(self, "Count Correction", e, {"date": self.cc_date})
            self.reload_sources()
            return
        self._actuals = {}
        self.cc_notes.delete(0, "end")
        self.reload_sources()
        if self.on_stock_changed:
            self.on_stock_changed()
        messagebox.showinfo("Count Correction",
                            f"{res['cc_no']} saved ✓\n{res['items']} product(s) corrected · net {res['net_kg']:+,.3f} kg\n"
                            f"Deficit −Rs. {money(abs(res['deficit']))}\nMain Stock now matches the physical count.",
                            parent=self)
