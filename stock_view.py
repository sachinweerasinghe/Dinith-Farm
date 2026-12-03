"""Main Stock Dashboard: current quantity of every product."""

import customtkinter as ctk

import database as db
from ui_common import pq, unit_totals, SearchSelect, Table, title_font, section_font, money, kg, stat_card, BRAND, BRAND_HOVER

ALL = "All Categories"


class StockView(ctk.CTkFrame):
    def __init__(self, master):
        super().__init__(master, fg_color="transparent")
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)

        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        ctk.CTkLabel(head, text="Main Stock", font=title_font()).pack(side="left")
        self.updated_label = ctk.CTkLabel(head, text="", text_color="gray")
        self.updated_label.pack(side="right")
        ctk.CTkButton(head, text="⟳ Refresh", width=90, fg_color=BRAND, hover_color=BRAND_HOVER,
                      command=self.refresh).pack(side="right", padx=10)

        # ---- summary cards ----
        cards = ctk.CTkFrame(self, fg_color="transparent")
        cards.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        self.cards = {}
        for i, (key, title) in enumerate([
            ("total_kg", "Total Stock (kg · pkt)"),
            ("in_stock", "Products in Stock"),
            ("out", "Out of Stock"),
            ("cost", "Value @ Cost (Rs.)"),
            ("sales", "Value @ Selling (Rs.)"),
        ]):
            cards.grid_columnconfigure(i, weight=1, uniform="cards")
            frame, label = stat_card(cards, title)
            frame.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 8, 0))
            self.cards[key] = label

        # ---- filters ----
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        self.search = ctk.CTkEntry(bar, placeholder_text="Search name or ID…", width=260)
        self.search.pack(side="left")
        self.search.bind("<KeyRelease>", lambda e: self.refresh())
        self.filter = SearchSelect(bar, values=[ALL], command=lambda _: self.refresh(),
                                        fg_color=BRAND, button_color=BRAND_HOVER, button_hover_color=BRAND_HOVER)
        self.filter.pack(side="left", padx=10)
        self.hide_zero = ctk.CTkCheckBox(bar, text="Hide out-of-stock", command=self.refresh,
                                         fg_color=BRAND, hover_color=BRAND_HOVER)
        self.hide_zero.pack(side="left", padx=6)
        self.count_label = ctk.CTkLabel(bar, text="", text_color="gray")
        self.count_label.pack(side="right")

        # ---- table + movement panel ----
        body = ctk.CTkFrame(self, fg_color="transparent")
        body.grid(row=3, column=0, sticky="nsew")
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(0, weight=1)

        self.table = Table(body, [
            ("id", "ID", 62, "center"),
            ("name", "Product", 200, "w"),
            ("cat", "Category", 78, "w"),
            ("qty", "Stock", 96, "e"),
            ("value", "Value (Rs.)", 96, "e"),
            ("last", "Last In", 94, "center"),
        ])
        self.table.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        self.table.tree.bind("<<TreeviewSelect>>", self._show_movements)
        self.on_open_log = None     # set by the main window: double-click opens the Stock Log
        self.table.tree.bind("<Double-1>", self._open_log)

        side = ctk.CTkFrame(body, width=262)
        side.grid(row=0, column=1, sticky="nsew")
        side.grid_rowconfigure(2, weight=1)
        side.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(side, text="Recent Movements  (double-click a product for its full log)",
                     font=ctk.CTkFont(size=12, weight="bold"), wraplength=240, justify="left").grid(
            row=0, column=0, sticky="w", padx=12, pady=(12, 0))
        self.mv_title = ctk.CTkLabel(side, text="Select a product", text_color="gray", anchor="w")
        self.mv_title.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 6))
        self.mv_table = Table(side, [
            ("date", "Entered", 86, "center"),
            ("ref", "Reference", 114, "center"),
            ("chg", "+/-", 76, "e"),
        ])
        self.mv_table.grid(row=2, column=0, sticky="nsew", padx=6, pady=(0, 6))

        self.reload_categories()

    # ------------------------------------------------------------------ #
    def on_show(self):
        self.refresh()

    def reload_categories(self):
        cats = db.get_categories()
        self._cat_by_name = {c["name"]: c["id"] for c in cats}
        cur = self.filter.get()
        self.filter.configure(values=[ALL] + list(self._cat_by_name))
        self.filter.set(cur if cur in self._cat_by_name else ALL)
        self.refresh()

    def refresh(self):
        from datetime import datetime
        all_items = db.get_stock()
        # summary cards always reflect the whole stock, not the current filter
        self.cards["total_kg"].configure(text=unit_totals(all_items, "quantity_kg"))
        self.cards["in_stock"].configure(text=str(sum(1 for i in all_items if i["quantity_kg"] > 0)))
        out = sum(1 for i in all_items if i["quantity_kg"] <= 0)
        self.cards["out"].configure(text=str(out), text_color="#C62828" if out else ("gray10", "gray90"))
        self.cards["cost"].configure(text=money(sum(i["cost_value"] for i in all_items)))
        self.cards["sales"].configure(text=money(sum(i["sales_value"] for i in all_items)))

        items = db.get_stock(self.search.get().strip(), self._cat_by_name.get(self.filter.get()))
        if self.hide_zero.get():
            items = [i for i in items if i["quantity_kg"] > 0]
        self._items = items
        rows = [(i["product_id"], i["name"], i["category"], pq(i["quantity_kg"], i["product_id"]),
                 money(i["cost_value"]), i["last_received"] or "—") for i in items]
        self.table.load(rows, tag_fn=lambda n: "alert" if items[n]["quantity_kg"] <= 0 else None)
        self.count_label.configure(text=f"{len(rows)} product(s)")
        self.updated_label.configure(text=f"Updated {datetime.now():%H:%M:%S}")
        self.mv_table.load([])
        self.mv_title.configure(text="Select a product")

    def _open_log(self, _event=None):
        pid = self.table.selected()
        if pid and self.on_open_log:
            self.on_open_log(pid)

    def _show_movements(self, _event=None):
        pid = self.table.selected()
        if not pid:
            return
        item = next(i for i in self._items if i["product_id"] == pid)
        self.mv_title.configure(text=f'{pid} · {item["name"]} · {pq(item["quantity_kg"], pid)}')
        mv = db.get_stock_movements(pid)
        suffix = {"SALE_EDIT": " ✎", "SALE_CANCEL": " ↩", "ADJ_DAMAGED": " dmg", "ADJ_EXPIRED": " exp"}   # edited / cancelled bill (RET- = day-end return)
        rows = [(m["created_at"][:10], m["reference"] + suffix.get(m["movement_type"], ""),
                 ("+" if m["change_kg"] > 0 else "") + pq(m["change_kg"], pid)) for m in mv]
        self.mv_table.load(rows, iid_key=lambda n: n)
