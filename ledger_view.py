"""Shop Ledgers: each shop's credit account (what it owes Dinith Farm).

Net sales are posted automatically when a route is reconciled (bill amount - returns).
"""

from tkinter import messagebox  # noqa: F401  (kept for future payment entry)
import customtkinter as ctk

import database as db
from ui_common import SearchSelect, Table, title_font, section_font, money, stat_card, BRAND, BRAND_HOVER

ALL_ROUTES = "All Routes"


class LedgerView(ctk.CTkFrame):
    def __init__(self, master):
        super().__init__(master, fg_color="transparent")
        self._routes = {}
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=3)
        self.grid_rowconfigure(5, weight=2)

        ctk.CTkLabel(self, text="Shop Ledgers", font=title_font()).grid(row=0, column=0, sticky="w", pady=(0, 8))

        cards = ctk.CTkFrame(self, fg_color="transparent")
        cards.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        self.cards = {}
        for i, (k, t) in enumerate([("out", "Total Outstanding (Rs.)"), ("shops", "Shops Owing"),
                                    ("sales", "Total Net Sales Posted (Rs.)")]):
            cards.grid_columnconfigure(i, weight=1, uniform="c")
            fr, lab = stat_card(cards, t)
            fr.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 8, 0))
            self.cards[k] = lab

        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=2, column=0, sticky="ew", pady=(0, 8))
        self.search = ctk.CTkEntry(bar, placeholder_text="Search shop, code, phone…", width=260)
        self.search.pack(side="left")
        self.search.bind("<KeyRelease>", lambda e: self.refresh())
        self.route_menu = SearchSelect(bar, values=[ALL_ROUTES], width=160, command=lambda _: self.refresh(),
                                            fg_color=BRAND, button_color=BRAND_HOVER, button_hover_color=BRAND_HOVER)
        self.route_menu.pack(side="left", padx=10)
        self.owing_only = ctk.CTkCheckBox(bar, text="Only shops with a balance", command=self.refresh,
                                          fg_color=BRAND, hover_color=BRAND_HOVER)
        self.owing_only.pack(side="left", padx=6)
        self.count_label = ctk.CTkLabel(bar, text="", text_color="gray")
        self.count_label.pack(side="right")

        self.shops = Table(self, [
            ("code", "Code", 82, "center"), ("shop", "Shop", 240, "w"), ("route", "Route", 120, "w"),
            ("debit", "Sales (Rs.)", 115, "e"), ("credit", "Paid (Rs.)", 105, "e"),
            ("bal", "Balance (Rs.)", 120, "e"), ("last", "Last Entry", 100, "center")])
        self.shops.grid(row=3, column=0, sticky="nsew")
        self.shops.tree.bind("<<TreeviewSelect>>", self._show_ledger)

        self.ledger_title = ctk.CTkLabel(self, text="Select a shop to see its ledger", font=section_font(), anchor="w")
        self.ledger_title.grid(row=4, column=0, sticky="ew", pady=(12, 6))
        self.entries = Table(self, [
            ("date", "Date", 98, "center"), ("type", "Type", 62, "center"), ("ref", "Reference", 102, "center"),
            ("desc", "Description", 330, "w"), ("debit", "Debit (Rs.)", 108, "e"), ("credit", "Credit (Rs.)", 100, "e"),
            ("bal", "Balance (Rs.)", 115, "e")])
        self.entries.grid(row=5, column=0, sticky="nsew")

    # ------------------------------------------------------------------ #
    def on_show(self):
        self._routes = {r["name"]: r["id"] for r in db.get_routes()}
        cur = self.route_menu.get()
        self.route_menu.configure(values=[ALL_ROUTES] + list(self._routes))
        self.route_menu.set(cur if cur in self._routes else ALL_ROUTES)
        self.refresh()

    def refresh(self):
        everything = db.get_shop_balances()
        self.cards["out"].configure(text=money(sum(b["balance"] for b in everything)))
        self.cards["shops"].configure(text=str(sum(1 for b in everything if b["balance"] > 0.004)))
        self.cards["sales"].configure(text=money(sum(b["total_debit"] for b in everything)))

        rows = db.get_shop_balances(self.search.get().strip(), self._routes.get(self.route_menu.get()))
        if self.owing_only.get():
            rows = [r for r in rows if abs(r["balance"]) > 0.004]
        self._shops = {str(r["id"]): r for r in rows}
        ids = [str(r["id"]) for r in rows]
        sel = self.shops.selected()
        self.shops.load([(r["shop_code"], r["name"], r["route"], money(r["total_debit"]),
                          money(r["total_credit"]), money(r["balance"]), r["last_entry"] or "—") for r in rows],
                        iid_key=lambda n: ids[n])
        self.count_label.configure(text=f"{len(rows)} shop(s)")
        if sel and self.shops.tree.exists(sel):
            self.shops.tree.selection_set(sel)
        else:
            self.entries.load([])
            self.ledger_title.configure(text="Select a shop to see its ledger")

    def show_shop(self, shop_id):
        self.on_show()
        if self.shops.tree.exists(str(shop_id)):
            self.shops.tree.selection_set(str(shop_id))
            self.shops.tree.see(str(shop_id))

    def _show_ledger(self, _e=None):
        sid = self.shops.selected()
        if not sid:
            return
        s = self._shops[sid]
        self.ledger_title.configure(text=f'{s["name"]} ({s["shop_code"]}) · {s["route"]} · '
                                         f'Balance Rs. {money(s["balance"])}')
        rows = [(e["entry_date"], e["entry_type"].title(), e["reference"], e["description"],
                 money(e["debit"]) if e["debit"] else "", money(e["credit"]) if e["credit"] else "",
                 money(e["balance"])) for e in db.get_shop_ledger(int(sid))]
        self.entries.load(rows, iid_key=lambda n: n)
        kids = self.entries.tree.get_children()
        if kids:
            self.entries.tree.see(kids[-1])
