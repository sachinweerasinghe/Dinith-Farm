"""Stock Log: the complete movement history of a product, with a running balance.

Every stock change in the app writes a movement record, so the log shows
exactly where each kilo came from and went: purchases (supplier), bills (shop),
bill edits/cancellations, day-end returns, and damaged / expired / count adjustments.
'Verify All Stock' rebuilds every product's stock from its history and checks it
matches Main Stock.
"""

import csv
import os
from datetime import datetime
from tkinter import messagebox
import customtkinter as ctk

import database as db
import printing as pr
from ui_common import pq, unit_of, Table, AutoCompleteEntry, title_font, kg, money, stat_card, BRAND, BRAND_HOVER

ALL_TYPES = "All movements"


class StockLogView(ctk.CTkFrame):
    def __init__(self, master):
        super().__init__(master, fg_color="transparent")
        self._products = {}
        self._rows = []
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)

        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        ctk.CTkLabel(head, text="Stock Log", font=title_font()).pack(side="left")
        ctk.CTkButton(head, text="Verify All Stock", width=140, fg_color=BRAND, hover_color=BRAND_HOVER,
                      command=self._verify).pack(side="right")
        ctk.CTkButton(head, text="Export CSV", width=100, fg_color="transparent", border_width=1,
                      text_color=("gray20", "gray80"), command=self._export).pack(side="right", padx=8)

        # ---- filters ----
        bar = ctk.CTkFrame(self)
        bar.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        bar.grid_columnconfigure(0, weight=1)
        for col, text in enumerate(["Product (leave empty for all products)", "From (YYYY-MM-DD)", "To", "Show"]):
            ctk.CTkLabel(bar, text=text).grid(row=0, column=col, sticky="w", padx=(14 if col == 0 else 6, 6),
                                              pady=(10, 0))
        self.product_entry = AutoCompleteEntry(bar, get_items=self._product_items, on_select=lambda k: self.refresh(),
                                               placeholder_text="Type a product name or ID…")
        self.product_entry.grid(row=1, column=0, sticky="ew", padx=(14, 6), pady=(0, 12))
        self.product_entry.bind("<KeyRelease>", self._maybe_cleared, add="+")
        self.from_entry = ctk.CTkEntry(bar, width=120, placeholder_text="any")
        self.from_entry.grid(row=1, column=1, padx=6, pady=(0, 12))
        self.to_entry = ctk.CTkEntry(bar, width=120, placeholder_text="any")
        self.to_entry.grid(row=1, column=2, padx=6, pady=(0, 12))
        for e in (self.from_entry, self.to_entry):
            e.bind("<Return>", lambda ev: self.refresh())
        self.type_menu = ctk.CTkOptionMenu(bar, values=[ALL_TYPES] + list(db.MOVEMENT_GROUPS), width=170,
                                           command=lambda _: self.refresh(), fg_color=BRAND,
                                           button_color=BRAND_HOVER, button_hover_color=BRAND_HOVER)
        self.type_menu.grid(row=1, column=3, padx=6, pady=(0, 12))
        ctk.CTkButton(bar, text="Show", width=70, fg_color=BRAND, hover_color=BRAND_HOVER,
                      command=self.refresh).grid(row=1, column=4, padx=6, pady=(0, 12))
        ctk.CTkButton(bar, text="Reset", width=70, fg_color="transparent", border_width=1,
                      text_color=("gray20", "gray80"), command=self.reset).grid(row=1, column=5, padx=(0, 14),
                                                                                pady=(0, 12))

        # ---- summary ----
        cards = ctk.CTkFrame(self, fg_color="transparent")
        cards.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        self.cards = {}
        for i, (k, t) in enumerate([("open", "Opening"), ("in", "Total In"), ("out", "Total Out"),
                                    ("close", "Closing"), ("check", "Matches Main Stock?")]):
            cards.grid_columnconfigure(i, weight=1, uniform="c")
            fr, lab = stat_card(cards, t)
            fr.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 8, 0))
            self.cards[k] = lab

        self.table = Table(self, [
            ("when", "Date & Time", 135, "center"), ("type", "Type", 135, "w"), ("ref", "Reference", 100, "center"),
            ("prod", "Product", 140, "w"), ("detail", "Details", 230, "w"), ("in", "In", 95, "e"),
            ("out", "Out", 95, "e"), ("bal", "Balance", 100, "e")])
        self.table.grid(row=3, column=0, sticky="nsew")
        self.table.tree.tag_configure("in", foreground="#2E7D32")
        self.table.tree.tag_configure("out", foreground="#C62828")
        self.table.tree.tag_configure("adj", foreground="#B26A00")

    # ------------------------------------------------------------------ #
    def on_show(self):
        self._products = {p["product_id"]: p for p in db.get_products()}
        self.refresh()

    def refresh_lists(self):
        self._products = {p["product_id"]: p for p in db.get_products()}

    def show_product(self, product_id):
        """Open the log for one product (used from Main Stock)."""
        self._products = {p["product_id"]: p for p in db.get_products()}
        p = self._products.get(product_id)
        if not p:
            return
        self.product_entry.clear()
        self.product_entry.insert(0, f'{product_id}   {p["name"]}')
        self.product_entry.selected_key = product_id
        self.refresh()

    def _product_items(self):
        return [(pid, f'{pid}   {p["name"]}   — {p["category"]}', f'{pid} {p["name"]} {p["category"]}')
                for pid, p in self._products.items()]

    def _maybe_cleared(self, _e):
        if not self.product_entry.get().strip():
            self.product_entry.selected_key = None
            self.refresh()

    def reset(self):
        self.product_entry.clear()
        for e in (self.from_entry, self.to_entry):
            e.delete(0, "end")
        self.type_menu.set(ALL_TYPES)
        self.refresh()

    def refresh(self):
        pid = self.product_entry.selected_key
        group = self.type_menu.get()
        types = db.MOVEMENT_GROUPS.get(group)
        try:
            rows, opening = db.get_stock_log(pid, self.from_entry.get().strip() or None,
                                             self.to_entry.get().strip() or None, types)
        except db.ValidationError as e:
            messagebox.showwarning("Stock Log", str(e), parent=self)
            return
        self._rows = rows
        single = bool(pid) and not types
        TT = lambda k: db.fmt_unit_totals(*db.split_unit_totals(rows, k, unit_of=lambda r: unit_of(r["product_id"])))
        self.cards["in"].configure(text=TT("in_kg"))
        self.cards["out"].configure(text=TT("out_kg"))
        if single:
            closing = rows[-1]["balance"] if rows else opening
            self.cards["open"].configure(text=pq(opening, pid))
            self.cards["close"].configure(text=pq(closing, pid))
            if not self.to_entry.get().strip():
                stock = next((s["quantity_kg"] for s in db.get_stock() if s["product_id"] == pid), 0.0)
                ok = abs(stock - closing) < 0.0005
                self.cards["check"].configure(text="Yes ✓" if ok else f"NO ({pq(stock, pid)})",
                                              text_color="#2E7D32" if ok else "#C62828")
            else:
                self.cards["check"].configure(text="(to-date set)", text_color="gray")
        else:
            for k in ("open", "close"):
                self.cards[k].configure(text="—")
            self.cards["check"].configure(text="pick a product" if not pid else "—", text_color="gray")

        def tag(r):
            if r["movement_type"].startswith("ADJ_"):
                return "adj"
            return "in" if r["change_kg"] > 0 else "out"

        table_rows = [(r["created_at"][:16], r["type_label"], r["reference"], f'{r["product_id"]} {r["product"]}',
                       r["detail"], pq(r["in_kg"], r["product_id"]) if r["in_kg"] else "",
                       pq(r["out_kg"], r["product_id"]) if r["out_kg"] else "",
                       pq(r["balance"], r["product_id"]) if single else "") for r in rows]
        cols = ["when", "type", "ref", "prod", "detail", "in", "out", "bal"]
        if pid:
            cols.remove("prod")          # one product: no need to repeat its name on every line
        if not single:
            cols.remove("bal")
        self.table.show_columns(cols)
        self.table.load(table_rows, iid_key=lambda n: n, tag_fn=lambda n: tag(rows[n]))
        kids = self.table.tree.get_children()
        if kids:
            self.table.tree.see(kids[-1])      # newest at the bottom, scroll to it

    def _export(self):
        if not self._rows:
            messagebox.showinfo("Export", "Nothing to export.", parent=self)
            return
        pid = self.product_entry.selected_key or "AllProducts"
        folder = os.path.join(pr.PRINT_DIR, "StockLogs")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, f"StockLog_{pid}_{datetime.now():%Y%m%d_%H%M%S}.csv")
        single = bool(self.product_entry.selected_key) and self.type_menu.get() == ALL_TYPES
        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as f:   # utf-8-sig: opens cleanly in Excel
                w = csv.writer(f)
                w.writerow(["Date & Time", "Type", "Reference", "Document Date", "Product ID", "Product",
                            "Details", "Unit", "In", "Out", "Balance"])
                for r in self._rows:
                    w.writerow([r["created_at"], r["type_label"], r["reference"], r["doc_date"], r["product_id"],
                                r["product"], r["detail"], db.unit_abbr(unit_of(r["product_id"])),
                                f'{r["in_kg"]:.3f}' if r["in_kg"] else "",
                                f'{r["out_kg"]:.3f}' if r["out_kg"] else "",
                                f'{r["balance"]:.3f}' if single else ""])
            pr.open_file(path)
        except OSError as e:
            messagebox.showwarning("Export", f"Couldn't save/open the CSV:\n{e}", parent=self)

    def _verify(self):
        bad, total = db.verify_stock()
        if not bad:
            messagebox.showinfo("Verify All Stock",
                                f"All {total} product(s) checked ✓\n\nEvery product's Main Stock figure exactly "
                                "matches the sum of its full movement history.", parent=self)
        else:
            lines = "\n".join(f'• {b["product_id"]} {b["name"]}: Main Stock {pq(b["stock_kg"], b["product_id"])}, '
                              f'history says {pq(b["ledger_kg"], b["product_id"])}' for b in bad[:15])
            messagebox.showwarning("Verify All Stock",
                                   f"{len(bad)} of {total} product(s) don't match their history:\n\n{lines}",
                                   parent=self)
