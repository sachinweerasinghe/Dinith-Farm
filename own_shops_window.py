"""Own Shops — separate window for the company-owned retail branches.

Lobby: one card per shop marked 'Own Shop' in the Shop Registry (name, route / location, live stock value).
Click a card to open that branch's isolated workspace (shop name in the header, 'Switch Shop' to jump):
    Branch Live Stock       this shop's kg on hand, buying price, retail price (editable), stock value + its log
    Shop Stock Inward       Main Warehouse Dispatch (Packed to Lorry → Actual Brought, transit variance logged)
                            or  Direct Supplier Delivery (creates the supplier GRN)
    Shop Stock Adjustments  Damaged / Expired / Trim Loss written off this shop's stock at buying price
Each shop's stock is kept apart from the Main Warehouse and from every other Own Shop.
"""

from datetime import date
from tkinter import messagebox
import customtkinter as ctk

import database as db
import own_shops_db as osd
from ui_common import (pq, unit_of, unit_totals, apply_unit, Table, EditableTable, AutoCompleteEntry, SearchSelect, DateEntry, title_font, add_input_rule, show_invalid,
                       section_font, money, kg, stat_card, style_treeview, DANGER, DANGER_HOVER)

TEAL = "#00695C"
TEAL_HOVER = "#004D40"
TEAL_DARK = "#00463D"
SOURCES = {"Main Warehouse Dispatch": "WAREHOUSE", "Direct Supplier Delivery": "SUPPLIER"}
REASON_BY_LABEL = {v: k for k, v in osd.REASONS.items()}


def _U(pid):
    return unit_of(pid)


def _tot(pids_qty):
    """'12.500 kg · 30 pkt' from [(product_id, qty)] — kg and packets kept apart."""
    k = p = 0.0
    for pid, q in pids_qty:
        if db.is_packet(_U(pid)):
            p += q or 0
        else:
            k += q or 0
    return db.fmt_unit_totals(k, p)


def _num(text, what="Value"):
    try:
        return float(str(text).replace(",", "").strip() or 0)
    except ValueError:
        raise db.ValidationError(f"{what} must be a number.")


class OwnShopsWindow(ctk.CTkToplevel):
    def __init__(self, master, on_data_changed=None):
        super().__init__(master)
        self.on_data_changed = on_data_changed
        self.title("Dinith Farm — Own Shops")
        self.geometry("1280x780")
        self.minsize(1120, 660)
        self.after(0, self._maximise)
        style_treeview()
        self.shop = None
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        top = ctk.CTkFrame(self, fg_color=TEAL, corner_radius=0, height=58)
        top.grid(row=0, column=0, sticky="ew")
        top.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(top, text="Own Shops", text_color="white", font=ctk.CTkFont(size=22, weight="bold")).grid(
            row=0, column=0, padx=20, pady=10)
        self.head_shop = ctk.CTkLabel(top, text="", text_color="white", font=ctk.CTkFont(size=20, weight="bold"))
        self.head_shop.grid(row=0, column=1, sticky="w", padx=10)
        self.head_info = ctk.CTkLabel(top, text="", text_color="#B2DFDB")
        self.head_info.grid(row=0, column=2, sticky="e", padx=10)
        self.switch_menu = SearchSelect(top, values=["—"], width=210, command=self._switch_to,
                                        fg_color=TEAL_DARK, button_color=TEAL_HOVER, button_hover_color=TEAL_HOVER)
        self.switch_btn = ctk.CTkButton(top, text="⇄ Switch Shop", width=120, fg_color="white", text_color=TEAL,
                                        hover_color="#E0F2F1", font=ctk.CTkFont(weight="bold"), command=self.show_lobby)
        ctk.CTkButton(top, text="📊 Own Shop Reports", width=150, fg_color=TEAL_DARK, hover_color=TEAL_HOVER,
                      font=ctk.CTkFont(weight="bold"), command=self.show_reports).grid(row=0, column=5, padx=(0, 18))
        # this shop's OWN session (independent of the wholesale session and of the other Own Shops)
        self.ses_bar = ctk.CTkFrame(self, corner_radius=10, fg_color=("#E0F2F1", "#1E3330"))
        self.ses_bar.grid(row=1, column=0, sticky="ew", padx=18, pady=(10, 6))
        self.ses_bar.grid_columnconfigure(1, weight=1)
        self.ses_dot = ctk.CTkLabel(self.ses_bar, text="●", text_color="#2E7D32", font=ctk.CTkFont(size=16))
        self.ses_dot.grid(row=0, column=0, padx=(14, 6), pady=8)
        self.ses_lbl = ctk.CTkLabel(self.ses_bar, text="", font=ctk.CTkFont(size=16, weight="bold"), text_color=TEAL,
                                    anchor="w")
        self.ses_lbl.grid(row=0, column=1, sticky="w")
        self.ses_info = ctk.CTkLabel(self.ses_bar, text="", text_color="gray", anchor="e")
        self.ses_info.grid(row=0, column=2, sticky="e", padx=(6, 8))
        self.ses_end_btn = ctk.CTkButton(self.ses_bar, text="✔ Close Shop Day", width=230, fg_color=TEAL,
                                         hover_color=TEAL_HOVER, font=ctk.CTkFont(size=14, weight="bold"),
                                         command=self.close_day)
        self.reopen_btn = ctk.CTkButton(self.ses_bar, text="↺ Re-open last closed day", width=170,
                                        fg_color="transparent", border_width=1, text_color=("gray20", "gray80"),
                                        command=self.reopen_day)

        self.body = ctk.CTkFrame(self, fg_color="transparent")
        self.body.grid(row=2, column=0, sticky="nsew", padx=18, pady=(0, 14))
        self.body.grid_columnconfigure(0, weight=1)
        self.body.grid_rowconfigure(0, weight=1)
        self.lobby = ctk.CTkFrame(self.body, fg_color="transparent")
        self.lobby.grid(row=0, column=0, sticky="nsew")
        self.work = ctk.CTkFrame(self.body, fg_color="transparent")
        self.work.grid(row=0, column=0, sticky="nsew")
        from own_shops_extra import ReportsPanel
        self.reports = ReportsPanel(self.body, self, on_back=self._reports_back)
        self.reports.grid(row=0, column=0, sticky="nsew")
        self._build_lobby()
        self._build_work()

        self._pending = False
        self._listener = self._schedule
        db.add_commit_listener(self._listener)
        db.add_price_listener(self._prices_changed)
        self.bind("<Destroy>", self._on_destroy, add="+")
        self.show_lobby()
        self.after(60_000, self._tick)

    def update_session_bar(self):
        today = date.today().isoformat()
        if not self.shop:
            self.ses_dot.configure(text_color="gray")
            self.ses_lbl.configure(text="Each Own Shop has its own working date")
            self.ses_info.configure(text=f"System date {today} · separate from wholesale and from every "
                                         "other Own Shop · open a shop to see its date")
            self.ses_end_btn.grid_forget()
            self.reopen_btn.grid_forget()
            return
        s = osd.get_active_session(self.shop["id"])
        self.shop_session = s
        day = s["day"]
        behind = osd.days_behind_text(day)
        self.ses_dot.configure(text_color="#2E7D32" if day >= today else "#E65100")
        self.ses_lbl.configure(text=f"{self.shop['name']}  ·  Current Open Working Date:  {day}  ({s['day_label']})")
        self.ses_info.configure(text=f"System date {today}" + (f"  ·  {behind} — entries are recorded for {day}"
                                                                if behind else ""))
        self.ses_end_btn.configure(text=f"✔ Close Shop Day {day}")
        self.ses_end_btn.grid(row=0, column=3, padx=(0, 8), pady=6)
        self.reopen_btn.grid(row=0, column=4, padx=(0, 10), pady=6)
        self.sync_dates()

    def sync_dates(self):
        """Every entry form of this shop is fixed to its Current Open Working Date."""
        if not self.shop or not getattr(self, "shop_session", None):
            return
        day = self.shop_session["day"]
        for w in (getattr(self, "in_date", None), getattr(self, "adj_date", None),
                  getattr(getattr(self, "sales", None), "day", None), getattr(getattr(self, "finance", None), "day", None)):
            if w is None:
                continue
            if w.get() != day:
                w.set(day)
            w.configure_state(False)

    def close_day(self):
        """Close Shop Day: a Holiday / Zero-Activity Day closes at once (Yes / No); otherwise the cash handover."""
        if not self.shop:
            return
        if self.in_lines or self.wh_lines or self.adj_lines or self.sales.unsaved():
            messagebox.showwarning("Close Shop Day", "There are unsaved inward / adjustment / sale lines for this "
                                                     "shop. Save or remove them first.", parent=self)
            return
        s = osd.get_active_session(self.shop["id"])
        day = s["day"]
        if day > date.today().isoformat():
            messagebox.showwarning("Close Shop Day", f"{day} hasn't come yet — {self.shop['name']} can close that day "
                                                     f"on or after {day}.", parent=self)
            return
        if osd.holiday_check(self.shop["id"]) is None:
            nxt = osd._next_day(day)
            if messagebox.askyesno("Close Shop Day",
                                   f"No entries recorded for {self.shop['name']} on {day}. Close as Holiday / "
                                   f"Zero-Activity Day and carry opening stock forward to {nxt}?", parent=self):
                try:
                    osd.close_holiday(self.shop["id"])
                except db.ValidationError as e:
                    messagebox.showwarning("Close Shop Day", str(e), parent=self)
                    return
                self.after_change()
                self.session_end.set_shop()
                messagebox.showinfo("Close Shop Day", f"{self.shop['name']}: {day} closed as Holiday ✓\n"
                                                      f"Stock carried forward. Current Open Working Date is now "
                                                      f"{nxt}.", parent=self)
            return
        self.tabs.set("Day Cash Handover / Close Day")

    def reopen_day(self):
        if not self.shop:
            return
        last = next((d for d in osd.get_days(self.shop["id"]) if d["status"] == "Closed"), None)
        if not last:
            messagebox.showinfo("Re-open Shop Day", "This shop has no closed day yet.", parent=self)
            return
        ReopenDialog(self, self.shop, last, self._do_reopen)

    def _do_reopen(self, password, reason):
        res = osd.reopen_day(self.shop["id"], password, reason)
        self.after_change()
        self.session_end.set_shop()
        messagebox.showinfo("Re-open Shop Day", f"{self.shop['name']}: {res['day']} is open again ✓\n"
                                                "Fix the figures and close the day again.", parent=self)

    def _tick(self):
        try:
            self.update_session_bar()
            if not self.shop:
                self.refresh_lobby()
        except Exception as e:
            print("own shops tick:", e)
        self.after(60_000, self._tick)

    def _prices_changed(self, changes):
        """Live default-price sync from the Product Registry: Warehouse Dispatch values, the Direct Supplier
        Delivery cost (pre-filled and unsaved default lines), Shop Stock Adjustments and Session Sales & Closing
        Stock (session price = the shop's retail price unless typed for this session) follow at once.
        Saved entries and closed sessions keep their own locked prices."""
        try:
            self._reload_sources()
            pid = self.in_product.selected_key
            if pid in changes:
                c = changes[pid]
                if self.in_cost.get().strip() in ("", f'{c["old_buying"]:.2f}'):
                    self.in_cost.delete(0, "end")
                    self.in_cost.insert(0, f'{c["new_buying"]:.2f}')
            for l in self.in_lines:
                c = changes.get(l["product_id"])
                if c and l.get("_default") is not None and abs(l["unit_cost"] - c["old_buying"]) < 0.005:
                    l["unit_cost"] = l["_default"] = c["new_buying"]
            if self.shop:
                self._render_in()
                self._render_adj()
                self.refresh_stock()
                self.sales.refresh()
                self.session_end.refresh()
                self.finance.refresh()
        except Exception as e:
            print("own shops price sync:", e)

    def _maximise(self):
        try:
            self.state("zoomed")
        except Exception:
            pass

    def _on_destroy(self, e):
        if e.widget is self:
            db.remove_commit_listener(self._listener)
            db.remove_price_listener(self._prices_changed)

    def _schedule(self):
        if not self._pending:
            self._pending = True
            try:
                self.after(250, self._live_refresh)
            except Exception:
                self._pending = False

    def _live_refresh(self):
        self._pending = False
        self.update_session_bar()
        if self.shop:
            self.refresh_stock()
            self.refresh_wh_live()
            self.sales.refresh()
            self.finance.refresh()
            self.session_end.refresh()
        else:
            self.refresh_lobby()

    def after_change(self):
        """Called by the panels after they save something."""
        self.update_session_bar()
        self.refresh_stock()
        self.sales.refresh()
        self.finance.refresh()
        self.session_end.refresh()
        self._changed()

    def show_reports(self, inward=False):
        self.reports.open(self.shop["id"] if self.shop else None, inward=inward)
        self.reports.tkraise()

    def _reports_back(self):
        if self.shop:
            self.work.tkraise()
        else:
            self.lobby.tkraise()

    def _changed(self):
        if self.on_data_changed:
            self.on_data_changed()

    # ================================================================== #
    # Lobby
    # ================================================================== #
    def _build_lobby(self):
        f = self.lobby
        f.grid_columnconfigure(0, weight=1)
        f.grid_rowconfigure(2, weight=1)
        ctk.CTkLabel(f, text="Choose a branch", font=title_font(), anchor="w").grid(row=0, column=0, sticky="ew")
        self.lobby_note = ctk.CTkLabel(f, text="", text_color="gray", anchor="w")
        self.lobby_note.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        self.cards = ctk.CTkScrollableFrame(f, fg_color="transparent")
        self.cards.grid(row=2, column=0, sticky="nsew")
        for i in range(3):
            self.cards.grid_columnconfigure(i, weight=1, uniform="card")

    def show_lobby(self):
        self.shop = None
        self.head_shop.configure(text="")
        self.head_info.configure(text="")
        self.switch_menu.grid_forget()
        self.switch_btn.grid_forget()
        self.update_session_bar()
        self.refresh_lobby()
        self.lobby.tkraise()

    def refresh_lobby(self):
        for w in self.cards.winfo_children():
            w.destroy()
        shops = osd.get_own_shops()
        self._shops = shops
        total = sum(s["cost_value"] for s in shops)
        self.lobby_note.configure(
            text=(f"{len(shops)} Own Shop(s) · stock value Rs. {money(total)} at buying price — each branch keeps its "
                  "own stock, separate from the Main Warehouse.") if shops else
            "No Own Shops yet. In the main window open Shop Registry, select a shop and tick "
            "'Is Company-Owned Shop? (Own Shop)'.")
        for i, s in enumerate(shops):
            card = ctk.CTkFrame(self.cards, corner_radius=14, border_width=2, border_color=("#B2DFDB", "#24504A"),
                                fg_color=("white", "#1F2A28"), cursor="hand2")
            card.grid(row=i // 3, column=i % 3, sticky="nsew", padx=8, pady=8)
            lines = [
                ctk.CTkLabel(card, text=s["name"], font=ctk.CTkFont(size=20, weight="bold"), text_color=TEAL,
                             anchor="w"),
                ctk.CTkLabel(card, text=f'📍 {s["route"]}' + (f' · {s["address"]}' if s["address"] else "") +
                             f'   ({s["shop_code"]})', text_color="gray", anchor="w"),
                ctk.CTkLabel(card, text=(f'🟢 Open Working Date  {s["session"]["day"]}'
                                         + (f'   ({osd.days_behind_text(s["session"]["day"])})'
                                            if osd.days_behind_text(s["session"]["day"]) else ""))
                             if s.get("session") else "No open day", text_color="#2E7D32" if s.get("session") and
                             s["session"]["day"] >= date.today().isoformat() else "#E65100", anchor="w",
                             justify="left", font=ctk.CTkFont(weight="bold")),
                ctk.CTkLabel(card, text=f'Live Stock Value  Rs. {money(s["cost_value"])}',
                             font=ctk.CTkFont(size=16, weight="bold"), anchor="w"),
                ctk.CTkLabel(card, text=f'{db.fmt_unit_totals(s["stock_kg"] - s.get("stock_pkt", 0), s.get("stock_pkt", 0))} · {s["products"]} product(s) · retail value '
                                        f'Rs. {money(s["retail_value"])}', text_color="gray", anchor="w"),
            ]
            for j, w in enumerate(lines):
                w.pack(anchor="w", fill="x", padx=18, pady=(16 if j == 0 else 2, 2))
            ctk.CTkButton(card, text="Open Branch Workspace  ›", fg_color=TEAL, hover_color=TEAL_HOVER,
                          command=lambda sid=s["id"]: self.open_shop(sid)).pack(anchor="w", padx=18, pady=(10, 16))
            for w in [card] + lines:
                w.bind("<Button-1>", lambda e, sid=s["id"]: self.open_shop(sid))

    # ================================================================== #
    # Branch workspace
    # ================================================================== #
    def _build_work(self):
        f = self.work
        f.grid_columnconfigure(0, weight=1)
        f.grid_rowconfigure(0, weight=1)
        self.tabs = ctk.CTkTabview(f, segmented_button_selected_color=TEAL,
                                   segmented_button_selected_hover_color=TEAL_HOVER)
        self.tabs.grid(row=0, column=0, sticky="nsew")
        for name in ("Branch Live Stock", "Shop Stock Inward", "Shop Stock Adjustments",
                     "Day Sales & Closing Stock", "Shop Finance", "Day Cash Handover / Close Day"):
            t = self.tabs.add(name)
            t.grid_columnconfigure(0, weight=1)
        self._build_stock(self.tabs.tab("Branch Live Stock"))
        self._build_inward(self.tabs.tab("Shop Stock Inward"))
        self._build_adjust(self.tabs.tab("Shop Stock Adjustments"))
        from own_shops_extra import SalesPanel, FinancePanel, SessionEndPanel
        for name, cls, attr in (("Day Sales & Closing Stock", SalesPanel, "sales"),
                                ("Shop Finance", FinancePanel, "finance"),
                                ("Day Cash Handover / Close Day", SessionEndPanel, "session_end")):
            t = self.tabs.tab(name)
            t.grid_rowconfigure(0, weight=1)
            panel = cls(t, self)
            panel.grid(row=0, column=0, sticky="nsew")
            setattr(self, attr, panel)

    def open_shop(self, shop_id):
        if self.shop and self.shop["id"] != shop_id and (self.in_lines or self.wh_lines or self.adj_lines or self.sales.unsaved()
                                                             or self.session_end.unsaved()):
            if not messagebox.askyesno("Switch Shop", "Discard the unsaved inward / adjustment / sale lines for "
                                                      f"{self.shop['name']}?", parent=self):
                return
        s = osd.get_own_shop(shop_id)
        if not s:
            messagebox.showwarning("Own Shops", "That shop is no longer an Own Shop.", parent=self)
            self.show_lobby()
            return
        changed = not self.shop or self.shop["id"] != shop_id
        if changed:
            self.in_lines, self.adj_lines, self.wh_lines = [], [], {}
        self.shop = s
        self.head_shop.configure(text=f"🏪  {s['name']}")
        self.head_info.configure(text=f"{s['shop_code']} · {s['route']}")
        names = {x["name"]: x["id"] for x in osd.get_own_shops()}
        self._switch_names = names
        self.switch_menu.configure(values=list(names))
        self.switch_menu.set(s["name"])
        self.switch_menu.grid(row=0, column=3, padx=6)
        self.switch_btn.grid(row=0, column=4, padx=(6, 18))
        self.switch_btn.configure(text="⇄ All Shops")
        self._reload_sources()
        self.refresh_stock()
        self._render_in()
        self._render_adj()
        self.update_session_bar()
        if changed:
            self.sales.set_shop()
            self.session_end.set_shop()
            self.finance.set_shop()
        else:
            self.sales.refresh()
            self.session_end.refresh()
            self.finance.refresh()
        self.work.tkraise()

    def _switch_to(self, name):
        sid = self._switch_names.get(name)
        if sid and (not self.shop or sid != self.shop["id"]):
            self.open_shop(sid)

    def _reload_sources(self):
        self._products = {p["product_id"]: p for p in db.get_products()}
        self._wh = {s["product_id"]: s["quantity_kg"] for s in db.get_stock()}
        self._suppliers = {s["name"]: s["id"] for s in db.get_suppliers_simple()}
        cur = self.in_supplier.get()
        vals = ["— choose supplier —"] + list(self._suppliers)
        self.in_supplier.configure(values=vals)
        self.in_supplier.set(cur if cur in self._suppliers else vals[0])

    # ---------------- Branch Live Stock ----------------
    def _build_stock(self, t):
        t.grid_rowconfigure(2, weight=3)
        t.grid_rowconfigure(4, weight=2)
        cards = ctk.CTkFrame(t, fg_color="transparent")
        cards.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self.st_cards = {}
        for i, (k, title) in enumerate([("n", "Products in Stock"), ("kg", "Total Stock"),
                                        ("cost", "Stock Value @ Buying (Rs.)"), ("retail", "Value @ Retail (Rs.)")]):
            cards.grid_columnconfigure(i, weight=1, uniform="c")
            fr, lab = stat_card(cards, title)
            fr.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 8, 0))
            self.st_cards[k] = lab
        bar = ctk.CTkFrame(t, fg_color="transparent")
        bar.grid(row=1, column=0, sticky="ew", pady=(0, 4))
        self.st_all = ctk.CTkCheckBox(bar, text="Show all products (incl. 0 kg)", command=self.refresh_stock,
                                      fg_color=TEAL, hover_color=TEAL_HOVER, checkbox_width=18, checkbox_height=18)
        self.st_all.pack(side="left")
        ctk.CTkLabel(bar, text="✎ Double-click On Hand, Buying Price or Retail Price to edit them for THIS shop "
                              "(blank price = product price). Stock edits post as a correction for today's working day.",
                     text_color="gray").pack(side="right")
        self.st_msg = ctk.CTkLabel(bar, text="", text_color=TEAL)
        self.st_msg.pack(side="left", padx=12)
        self.st_table = EditableTable(
            t, [("id", "ID", 70, "center"), ("name", "Product", 190, "w"), ("cat", "Category", 110, "w"),
                ("unit", "Unit", 60, "center"), ("kg", "On Hand", 110, "e"), ("buy", "Buying Price", 130, "e"),
                ("retail", "Retail Price", 140, "e"), ("cv", "Value @ Buying", 130, "e"),
                ("rv", "Value @ Retail", 130, "e")],
            editable=["kg", "buy", "retail"], get_value=self._st_value, on_edit=self._st_edited, row_nav=True,
            on_error=lambda m: messagebox.showwarning("Shop Stock", m, parent=self))
        self.st_table.grid(row=2, column=0, sticky="nsew")
        self.st_table.tree.tag_configure("zero", foreground="gray")
        self.st_table.tree.tag_configure("custom", foreground=TEAL)
        ctk.CTkLabel(t, text="Shop Stock Log (this shop only)", font=section_font(), anchor="w").grid(
            row=3, column=0, sticky="ew", pady=(10, 4))
        self.log_table = Table(t, [("at", "Date / Time", 135, "center"), ("ref", "Reference", 95, "center"),
                                   ("type", "Type", 160, "w"), ("prod", "Product", 190, "w"),
                                   ("kg", "Change", 105, "e"), ("val", "Value (Rs.)", 115, "e"),
                                   ("note", "Notes", 200, "w")])
        self.log_table.grid(row=4, column=0, sticky="nsew")
        self.log_table.tree.tag_configure("out", foreground="#C62828")
        self.log_table.tree.tag_configure("in", foreground="#2E7D32")

    def refresh_stock(self):
        if not self.shop:
            return
        rows = osd.get_shop_stock(self.shop["id"], include_zero=bool(self.st_all.get()))
        self._st_rows = {r["product_id"]: r for r in rows}
        pu = lambda r: db.price_unit(_U(r["product_id"]))
        self.st_table.load([(r["product_id"], r["product"], r["category"], db.unit_abbr(r["unit_type"]),
                             pq(r["quantity_kg"], r["product_id"]),
                             f'{money(r["buying_price"])} {pu(r)}' + (" ●" if r["custom_cost"] else ""),
                             f'{money(r["retail_price"])} {pu(r)}' + (" ●" if r["custom_price"] else ""),
                             money(r["cost_value"]),
                             money(r["retail_value"])) for r in rows],
                           iid_key=lambda n: rows[n]["product_id"],
                           tag_fn=lambda n: "zero" if rows[n]["quantity_kg"] <= 0.0005 else
                           ("custom" if rows[n]["custom_price"] or rows[n]["custom_cost"] else None))
        have = [r for r in rows if r["quantity_kg"] > 0.0005]
        self.st_cards["n"].configure(text=str(len(have)))
        self.st_cards["kg"].configure(text=unit_totals(rows, "quantity_kg"))
        self.st_cards["cost"].configure(text=money(sum(r["cost_value"] for r in rows)))
        self.st_cards["retail"].configure(text=money(sum(r["retail_value"] for r in rows)))
        log = osd.get_shop_log(self.shop["id"], limit=300)
        self.log_table.load([(l["created_at"][:16], l["reference"], l["type_label"],
                              f'{l["product_id"]} {l["product"]}', pq(l["change_kg"], l["product_id"],
                                                                      l.get("unit_type_at_time")),
                              money(l["value"]), l["notes"])
                             for l in log], iid_key=lambda n: str(log[n]["id"]),
                            tag_fn=lambda n: "in" if log[n]["change_kg"] > 0 else "out")
        self._shop_stock = {r["product_id"]: r["quantity_kg"] for r in osd.get_shop_stock(self.shop["id"])}
        self._refresh_histories()

    def _st_value(self, iid, key):
        r = self._st_rows[iid]
        if key == "kg":
            q = r["quantity_kg"]
            return f"{q:g}" if db.is_packet(r["unit_type"]) else f"{q:.3f}"
        return f'{r["buying_price" if key == "buy" else "retail_price"]:.2f}'

    def _st_edited(self, pid, key, text):
        r = self._st_rows[pid]
        if key == "kg":
            res = osd.set_stock_quantity(self.shop["id"], pid, text)
            msg = (f"{pid} {r['product']}: {pq(res['old'], pid)} → {pq(res['new'], pid)} "
                   f"({'+' if res['change'] > 0 else ''}{pq(res['change'], pid)})") if res["change"] else ""
        elif key == "buy":
            osd.set_buying_price(self.shop["id"], pid, text.strip() or None)
            msg = f"{pid} {r['product']}: this shop's buying price updated"
        else:
            osd.set_retail_price(self.shop["id"], pid, text.strip() or None)
            msg = f"{pid} {r['product']}: this shop's retail price updated"
        self.refresh_stock()
        self.st_msg.configure(text=("✓ " + msg) if msg else "")

    def _retail_edited(self, pid, key, text):
        osd.set_retail_price(self.shop["id"], pid, text.strip() or None)
        self.refresh_stock()

    # ---------------- Shop Stock Inward ----------------
    def _build_inward(self, t):
        t.grid_columnconfigure(0, weight=3, uniform="i")
        t.grid_columnconfigure(1, weight=2, uniform="i")
        t.grid_rowconfigure(0, weight=1)
        self.in_lines = []          # Direct Supplier Delivery lines
        self.wh_lines = {}          # Main Warehouse Dispatch: pid -> {"packed": kg|None, "actual": kg|None}
        form = ctk.CTkFrame(t)
        form.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        form.grid_columnconfigure(0, weight=1)
        form.grid_rowconfigure(3, weight=1)
        ctk.CTkLabel(form, text="Receive stock into this shop", font=section_font()).grid(
            row=0, column=0, sticky="w", padx=14, pady=(12, 6))
        self.in_source = ctk.CTkSegmentedButton(form, values=list(SOURCES), command=lambda _: self._source_changed(),
                                                selected_color=TEAL, selected_hover_color=TEAL_HOVER)
        self.in_source.set("Main Warehouse Dispatch")
        self.in_source.grid(row=1, column=0, sticky="w", padx=14)
        row2 = ctk.CTkFrame(form, fg_color="transparent")
        row2.grid(row=2, column=0, sticky="ew", padx=14, pady=(8, 0))
        ctk.CTkLabel(row2, text="Date").grid(row=0, column=0, sticky="w")
        self.in_date = DateEntry(row2)
        self.in_date.set(self.shop_session['day'] if getattr(self, 'shop_session', None) else date.today().isoformat())
        self.in_date.grid(row=1, column=0, sticky="w")
        self.sup_lbl = ctk.CTkLabel(row2, text="Supplier *")
        self.in_supplier = SearchSelect(row2, values=["— choose supplier —"], width=200, fg_color=TEAL,
                                        button_color=TEAL_HOVER, button_hover_color=TEAL_HOVER)
        self.inv_lbl = ctk.CTkLabel(row2, text="Supplier Invoice No.")
        self.in_invoice = ctk.CTkEntry(row2, width=130)
        self.wh_search = ctk.CTkEntry(row2, width=200, placeholder_text="🔍 Filter products…")
        self.wh_search.bind("<KeyRelease>", lambda e: self._render_wh())
        self.wh_only = ctk.BooleanVar(value=True)
        self.wh_only_chk = ctk.CTkCheckBox(row2, text="Only products in the warehouse", variable=self.wh_only,
                                           command=self._render_wh, fg_color=TEAL, hover_color=TEAL_HOVER)

        # ---- Source A: Main Warehouse Dispatch (bulk two-step table) ----
        self.wh_box = ctk.CTkFrame(form, fg_color="transparent")
        self.wh_box.grid_columnconfigure(0, weight=1)
        self.wh_box.grid_rowconfigure(1, weight=1)
        ctk.CTkLabel(self.wh_box, anchor="w", justify="left", text_color="gray",
                     text="Weights in kg; packet items (pkt) in whole packets.  Select a product and type the Packed to Lorry qty — Enter / ↓ = next product, "
                          "Tab = Actual Brought to Shop.\nPacked kg leaves the Main Warehouse; only Actual kg goes into "
                          "the shop. The difference is logged as Transit / Dispatch Variance.").grid(
            row=0, column=0, sticky="ew")
        self.wh_table = EditableTable(
            self.wh_box, [("id", "ID", 58, "center"), ("name", "Product", 170, "w"),
                          ("wh", "WH Live", 92, "e"), ("packed", "Packed to Lorry", 130, "e"),
                          ("actual", "Actual Brought", 128, "e"), ("tr", "Transit", 82, "e"),
                          ("trv", "Transit Rs.", 92, "e"), ("val", "Value Rs.", 100, "e")],
            editable=["packed", "actual"], get_value=self._wh_value, on_edit=self._wh_edit, row_nav=True,
            on_error=lambda m: messagebox.showwarning("Main Warehouse Dispatch", m, parent=self))
        self.wh_table.grid(row=1, column=0, sticky="nsew", pady=(4, 0))
        self.wh_table.tree.tag_configure("filled", background="#E0F2F1" if ctk.get_appearance_mode() == "Light"
                                         else "#1F3B37")
        self.wh_table.tree.tag_configure("transit", background="#FFF3E0" if ctk.get_appearance_mode() == "Light"
                                         else "#4A3A1E", foreground="#BF360C")
        self.wh_table.tree.bind("<Delete>", lambda e: self._wh_clear_row())
        self.wh_table.tree.bind("<BackSpace>", lambda e: self._wh_clear_row())

        # ---- Source B: Direct Supplier Delivery ----
        self.sup_box = ctk.CTkFrame(form, fg_color="transparent")
        self.sup_box.grid_columnconfigure(0, weight=1)
        self.sup_box.grid_rowconfigure(2, weight=1)
        bar = ctk.CTkFrame(self.sup_box, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew")
        bar.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(bar, text="Product (name or ID)").grid(row=0, column=0, sticky="w")
        self.in_qty_lbl = ctk.CTkLabel(bar, text="Qty (kg)")
        self.in_qty_lbl.grid(row=0, column=1, sticky="w", padx=(8, 0))
        self.in_cost_lbl = ctk.CTkLabel(bar, text="Unit Cost (Rs./kg) *")
        self.in_cost_lbl.grid(row=0, column=2, sticky="w", padx=(8, 0))
        self.in_product = AutoCompleteEntry(bar, get_items=self._in_items, on_select=self._in_chosen,
                                            placeholder_text="Type to search products…")
        self.in_product.grid(row=1, column=0, sticky="ew")
        self.in_qty = add_input_rule(ctk.CTkEntry(bar, width=90, placeholder_text="0.000"), "kg")
        self.in_qty.grid(row=1, column=1, padx=(8, 0))
        self.in_cost = add_input_rule(ctk.CTkEntry(bar, width=100, placeholder_text="0.00"), "money")
        self.in_cost.grid(row=1, column=2, padx=(8, 0))
        for e in (self.in_qty, self.in_cost):
            e.bind("<Return>", lambda ev: self._in_add())
        ctk.CTkButton(bar, text="Add ↵", width=64, fg_color=TEAL, hover_color=TEAL_HOVER,
                      command=self._in_add).grid(row=1, column=3, padx=(8, 0))
        self.in_avail = ctk.CTkLabel(self.sup_box, text="", text_color="gray", anchor="w")
        self.in_avail.grid(row=1, column=0, sticky="ew")
        self.in_table = EditableTable(
            self.sup_box, [("id", "ID", 70, "center"), ("name", "Product", 170, "w"), ("qty", "Qty", 95, "e"),
                           ("cost", "Unit Cost", 120, "e"), ("tot", "Line Total", 110, "e")],
            editable=["qty", "cost"], get_value=self._in_value, on_edit=self._in_edit,
            on_error=lambda m: messagebox.showwarning("Shop Stock Inward", m, parent=self))
        self.in_table.grid(row=2, column=0, sticky="nsew", pady=(6, 0))
        self.in_table.tree.bind("<Delete>", lambda e: self._in_remove())

        foot = ctk.CTkFrame(form, fg_color="transparent")
        foot.grid(row=4, column=0, sticky="ew", padx=14, pady=(6, 12))
        foot.grid_columnconfigure(1, weight=1)
        self.in_remove_btn = ctk.CTkButton(foot, text="Remove", width=80, fg_color=DANGER, hover_color=DANGER_HOVER,
                                           command=self._in_remove_any)
        self.in_remove_btn.grid(row=0, column=0)
        self.in_total = ctk.CTkLabel(foot, text="", font=ctk.CTkFont(size=15, weight="bold"), anchor="e",
                                     justify="right")
        self.in_total.grid(row=0, column=1, sticky="e")
        self.in_notes = ctk.CTkEntry(foot, placeholder_text="Notes (optional) — e.g. lorry no. / driver")
        self.in_notes.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        self.in_save = ctk.CTkButton(foot, text="Receive into Shop", height=38, fg_color=TEAL, hover_color=TEAL_HOVER,
                                     font=ctk.CTkFont(size=14, weight="bold"), command=self._in_save)
        self.in_save.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(8, 0))

        hist = ctk.CTkFrame(t, fg_color="transparent")
        hist.grid(row=0, column=1, sticky="nsew")
        hist.grid_columnconfigure(0, weight=1)
        hist.grid_rowconfigure(1, weight=1)
        hh = ctk.CTkFrame(hist, fg_color="transparent")
        hh.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        hh.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(hh, text="Received into this shop", font=section_font(), anchor="w").grid(
            row=0, column=0, sticky="w")
        ctk.CTkButton(hh, text="📅 Inward Report", width=130, fg_color="transparent", border_width=1,
                      text_color=("gray20", "gray80"), command=lambda: self.show_reports(inward=True)).grid(
            row=0, column=1, sticky="e")
        self.in_hist = Table(hist, [("no", "Inward", 96, "center"), ("date", "Date", 98, "center"),
                                    ("from", "From", 130, "w"), ("kg", "Actual Qty", 120, "e"),
                                    ("tr", "Transit", 100, "e"), ("val", "Value Rs.", 112, "e")])
        self.in_hist.grid(row=1, column=0, sticky="nsew")
        ctk.CTkLabel(hist, anchor="w", justify="left", text_color="gray", wraplength=420,
                     text="Inward stock and Transit Variance are kept apart from the shop's Day Sales and "
                          "Session P&L. See Reports › Shop Stock Inward Report for the calendar view.").grid(
            row=2, column=0, sticky="ew", pady=(6, 0))
        self._source_changed()

    def _source(self):
        return SOURCES[self.in_source.get()]

    def _source_changed(self):
        sup = self._source() == "SUPPLIER"
        for w, r, c in ((self.sup_lbl, 0, 1), (self.in_supplier, 1, 1), (self.inv_lbl, 0, 2), (self.in_invoice, 1, 2)):
            if sup:
                w.grid(row=r, column=c, sticky="w", padx=(12, 0))
            else:
                w.grid_forget()
        if sup:
            self.wh_search.grid_forget()
            self.wh_only_chk.grid_forget()
            self.wh_box.grid_remove()
            self.sup_box.grid(row=3, column=0, sticky="nsew", padx=14, pady=(8, 0))
            self.in_remove_btn.configure(text="Remove")
        else:
            self.wh_search.grid(row=1, column=1, sticky="w", padx=(12, 0))
            self.wh_only_chk.grid(row=1, column=2, sticky="w", padx=(12, 0))
            self.sup_box.grid_remove()
            self.wh_box.grid(row=3, column=0, sticky="nsew", padx=14, pady=(8, 0))
            self.in_remove_btn.configure(text="Clear Row")
        self.in_save.configure(text="Receive from Supplier (creates GRN)" if sup
                               else "Dispatch from Warehouse → Receive Actual into Shop")
        self._render_in()

    # ---- Source A: Main Warehouse Dispatch ----
    def _wh_calc(self, pid):
        """(packed, actual, transit_kg, transit_rs, shop_value) for a dispatch row (None = not entered)."""
        l = self.wh_lines.get(pid) or {}
        packed, actual = l.get("packed"), l.get("actual")
        bp = self._products.get(pid, {}).get("buying_price", 0) or 0
        if packed is None:
            return None, None, 0.0, 0.0, 0.0
        actual = packed if actual is None else actual
        tr = round(packed - actual, 3)
        return packed, actual, tr, round(tr * bp, 2), round(actual * bp, 2)

    def _wh_rows(self):
        q = (self.wh_search.get() or "").strip().lower()
        only = self.wh_only.get()
        out = []
        for pid, p in getattr(self, "_products", {}).items():
            live = self._wh.get(pid, 0.0)
            if pid not in self.wh_lines:
                if only and live <= 0:
                    continue
                if q and q not in f'{pid} {p["name"]} {p.get("category", "")}'.lower():
                    continue
            out.append(pid)
        return sorted(out)

    def _render_wh(self):
        if self.wh_table._editor:          # never wipe a cell the user is typing in
            return
        sel = self.wh_table.selected()
        rows, tags = [], []
        for pid in self._wh_rows():
            packed, actual, tr, trv, val = self._wh_calc(pid)
            Q = lambda v: pq(v, pid)
            rows.append((pid, self._products[pid]["name"], Q(self._wh.get(pid, 0.0)),
                         "" if packed is None else Q(packed), "" if actual is None else Q(actual),
                         Q(tr) if packed is not None else "", money(trv) if packed is not None else "",
                         money(val) if packed is not None else ""))
            tags.append("transit" if tr > 0 else ("filled" if packed is not None else None))
        self.wh_table.load(rows, iid_key=lambda i: rows[i][0], tag_fn=lambda i: tags[i])
        if sel and self.wh_table.tree.exists(sel):
            self.wh_table.tree.selection_set(sel)
            self.wh_table.tree.see(sel)

    def _wh_value(self, iid, key):
        l = self.wh_lines.get(iid) or {}
        v = l.get(key)
        if key == "actual" and v is None:
            v = l.get("packed")
        return "" if v is None else f"{v:g}"

    def _wh_edit(self, iid, key, text):
        text = str(text).replace(",", "").strip()
        l = dict(self.wh_lines.get(iid) or {"packed": None, "actual": None})
        name = f'{iid} {self._products[iid]["name"]}'
        if text == "":
            if key == "packed":
                self.wh_lines.pop(iid, None)
            else:
                l["actual"] = None
                self.wh_lines[iid] = l
            self._render_wh()
            self._render_in()
            return
        v = db.check_qty(text, _U(iid), name, allow_zero=True)      # whole packets for Packet items
        Q = lambda x: pq(x, iid)
        if key == "packed":
            if v == 0:
                self.wh_lines.pop(iid, None)
                self._render_wh()
                self._render_in()
                return
            live = round(self._wh.get(iid, 0.0), 3)
            if v > live + 1e-9:
                raise db.ValidationError(f"{name}: only {Q(max(live, 0))} is in the Main Warehouse — "
                                         f"you can't pack {Q(v)}.")
            if l.get("actual") is not None and l["actual"] > v + 1e-9:
                l["actual"] = None          # old Actual no longer fits: follow the new Packed weight
            l["packed"] = v
        else:
            if l.get("packed") is None:
                raise db.ValidationError(f"{name}: enter Packed to Lorry first.")
            if v <= 0:
                raise db.ValidationError(f"{name}: Actual Brought to Shop must be more than 0.")
            if v > l["packed"] + 1e-9:
                raise db.ValidationError(f"{name}: Actual Brought to Shop ({Q(v)}) can't be more than "
                                         f"Packed to Lorry ({Q(l['packed'])}).")
            l["actual"] = v
        self.wh_lines[iid] = l
        self._render_wh()
        self._render_in()

    def _wh_clear_row(self):
        sel = self.wh_table.selected()
        if sel and sel in self.wh_lines:
            del self.wh_lines[sel]
            self._render_wh()
            self._render_in()

    def _wh_items(self):
        out = []
        for pid in self.wh_lines:
            packed, actual, *_ = self._wh_calc(pid)
            if packed is not None:
                out.append({"product_id": pid, "packed_kg": packed, "actual_kg": actual})
        return out

    def refresh_wh_live(self):
        """Live Main Warehouse kg (called on every database change)."""
        try:
            self._wh = {s["product_id"]: s["quantity_kg"] for s in db.get_stock()}
            self._render_wh()
        except Exception as e:
            print("wh live:", e)

    # ---- Source B: Direct Supplier Delivery ----
    def _in_items(self):
        return [(pid, f'{pid}   {p["name"]}', f'{pid} {p["name"]} {p["category"]}')
                for pid, p in getattr(self, "_products", {}).items()]

    def _in_chosen(self, pid):
        p = self._products[pid]
        self.in_cost.delete(0, "end")
        self.in_cost.insert(0, f'{p["buying_price"]:.2f}')
        u = _U(pid)
        apply_unit(u, self.in_qty_lbl, "Qty", [(self.in_cost_lbl, "Unit Cost")], self.in_qty)
        self.in_avail.configure(text=f'{p["name"]}: last buying price Rs. {money(p["buying_price"])}/{db.unit_abbr(u)}',
                                text_color="gray")
        self.in_qty.focus_set()

    def _in_add(self):
        pid = self.in_product.selected_key
        try:
            if not pid or pid not in self._products:
                raise db.ValidationError("Pick a product from the suggestion list.")
            q = db.check_qty(self.in_qty.get().strip() or "0", _U(pid))
            cost = round(_num(self.in_cost.get(), "Unit cost"), 2)
            if cost < 0:
                raise db.ValidationError("Unit cost can't be negative.")
        except db.ValidationError as e:
            messagebox.showwarning("Shop Stock Inward", str(e), parent=self)
            return
        line = {"product_id": pid, "name": self._products[pid]["name"], "quantity_kg": q, "unit_cost": cost}
        if abs(cost - self._products[pid]["buying_price"]) < 0.005:
            line["_default"] = cost              # pre-filled registry price, not overridden
        self.in_lines.append(line)
        self.in_product.clear()
        self.in_qty.delete(0, "end")
        self.in_avail.configure(text="")
        self._render_in()
        self.in_product.focus_set()

    def _in_value(self, iid, key):
        l = self.in_lines[int(iid)]
        return f'{l["quantity_kg"]:g}' if key == "qty" else f'{l["unit_cost"]:.2f}'

    def _in_edit(self, iid, key, text):
        l = self.in_lines[int(iid)]
        if key == "qty":
            l["quantity_kg"] = db.check_qty(text, _U(l["product_id"]))
        else:
            c = round(_num(text, "Unit cost"), 2)
            if c < 0:
                raise db.ValidationError("Unit cost can't be negative.")
            l["unit_cost"] = c
        self._render_in()

    def _in_remove(self):
        sel = self.in_table.selected()
        if sel is None:
            return
        del self.in_lines[int(sel)]
        self._render_in()

    def _in_remove_any(self):
        if self._source() == "SUPPLIER":
            self._in_remove()
        else:
            self._wh_clear_row()

    def _render_in(self):
        if self._source() == "SUPPLIER":
            self.in_table.load([(l["product_id"], l["name"], pq(l["quantity_kg"], l["product_id"]),
                                 f'{money(l["unit_cost"])} {db.price_unit(_U(l["product_id"]))}',
                                 money(l["quantity_kg"] * l["unit_cost"])) for l in self.in_lines],
                               iid_key=lambda n: n)
            self.in_total.configure(
                text=(f'{len(self.in_lines)} product(s) · {unit_totals(self.in_lines, "quantity_kg")}'
                      f' · Rs. {money(sum(l["quantity_kg"] * l["unit_cost"] for l in self.in_lines))}')
                if self.in_lines else "No products yet", text_color=("gray10", "gray90"))
            return
        if not getattr(self, "_products", None):
            return
        self._render_wh()
        calc = [(pid,) + self._wh_calc(pid) for pid in self.wh_lines]
        calc = [c for c in calc if c[1] is not None]
        if not calc:
            self.in_total.configure(text="No products yet", text_color=("gray10", "gray90"))
            return
        packed, actual = _tot((c[0], c[1]) for c in calc), _tot((c[0], c[2]) for c in calc)
        tr, trv, val = sum(c[3] for c in calc), sum(c[4] for c in calc), sum(c[5] for c in calc)
        self.in_total.configure(
            text=f"{len(calc)} product(s) · Packed {packed} → Actual {actual} · Rs. {money(val)}"
                 + (f"\nTransit / Dispatch Variance: {_tot((c[0], c[3]) for c in calc)} · Rs. {money(trv)}"
                    if tr > 0 else ""),
            text_color="#BF360C" if tr > 0 else ("gray10", "gray90"))

    def _in_save(self):
        src = self._source()
        if src == "WAREHOUSE":
            items = self._wh_items()
            if not items:
                messagebox.showwarning("Main Warehouse Dispatch", "Type Packed to Lorry (kg) for at least one "
                                                                  "product.", parent=self)
                return
            calc = [(i["product_id"],) + self._wh_calc(i["product_id"]) for i in items]
            packed, actual = _tot((c[0], c[1]) for c in calc), _tot((c[0], c[2]) for c in calc)
            tr = _tot((c[0], c[3]) for c in calc)
            trv, val = sum(c[4] for c in calc), sum(c[5] for c in calc)
            msg = (f"{len(items)} product(s)\n\n"
                   f"Packed to Lorry:   {packed}  → deducted from the Main Warehouse\n"
                   f"Actual Brought:    {actual}  → added to {self.shop['name']} (Rs. {money(val)})\n"
                   f"Transit Variance:  {tr}  (Rs. {money(trv)} at buying price)\n\n"
                   "The transit variance is logged on this dispatch only — it is NOT counted in the shop's "
                   "day sales or P&L.\n\nSave?")
            sup = None
        else:
            items = self.in_lines
            if not items:
                messagebox.showwarning("Shop Stock Inward", "Add at least one product.", parent=self)
                return
            sup = self._suppliers.get(self.in_supplier.get())
            if not sup:
                messagebox.showwarning("Shop Stock Inward", "Choose the supplier.", parent=self)
                return
            total = sum(l["quantity_kg"] * l["unit_cost"] for l in items)
            msg = (f"{len(items)} product(s), {unit_totals(items, 'quantity_kg')}, Rs. {money(total)} "
                   f"will be received from {self.in_supplier.get()} into {self.shop['name']} "
                   "(a supplier GRN will be created).\n\nSave?")
        if not messagebox.askyesno("Shop Stock Inward", msg, parent=self):
            return
        try:
            res = osd.receive_stock(self.shop["id"], src, items, self.in_date.get(), sup,
                                    self.in_invoice.get(), self.in_notes.get())
        except db.ValidationError as e:
            show_invalid(self, "Shop Stock Inward", e, {"date": self.in_date})
            return
        if src == "WAREHOUSE":
            self.wh_lines = {}
        else:
            self.in_lines = []
            self.in_invoice.delete(0, "end")
        self.in_notes.delete(0, "end")
        self._reload_sources()
        self._render_in()
        self.refresh_stock()
        self._changed()
        if res["grn_no"]:
            extra = f"\nSupplier GRN {res['grn_no']} is now in Finance › Supplier GRNs."
        else:
            extra = (f"\nMain Warehouse: −{packed} · Shop: +{actual}"
                     + (f"\nTransit Variance logged: {tr} · Rs. {money(res['transit_value'])}"
                        if res["transit_kg"] > 0 else ""))
        messagebox.showinfo("Shop Stock Inward", f"{res['inward_no']} saved ✓" + extra, parent=self)

    # ---------------- Shop Stock Adjustments ----------------
    def _build_adjust(self, t):
        t.grid_columnconfigure(0, weight=5, uniform="a")
        t.grid_columnconfigure(1, weight=4, uniform="a")
        t.grid_rowconfigure(0, weight=1)
        self.adj_lines = []
        form = ctk.CTkFrame(t)
        form.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        form.grid_columnconfigure(0, weight=1)
        form.grid_rowconfigure(4, weight=1)
        ctk.CTkLabel(form, text="Write off damaged / expired / trim loss", font=section_font()).grid(
            row=0, column=0, sticky="w", padx=14, pady=(12, 6))
        r1 = ctk.CTkFrame(form, fg_color="transparent")
        r1.grid(row=1, column=0, sticky="ew", padx=14)
        ctk.CTkLabel(r1, text="Date").grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(r1, text="Reason *").grid(row=0, column=1, sticky="w", padx=(12, 0))
        self.adj_date = DateEntry(r1)
        self.adj_date.set(self.shop_session['day'] if getattr(self, 'shop_session', None) else date.today().isoformat())
        self.adj_date.grid(row=1, column=0, sticky="w")
        self.adj_reason = ctk.CTkSegmentedButton(r1, values=list(osd.REASONS.values()), selected_color=DANGER,
                                                 selected_hover_color=DANGER_HOVER)
        self.adj_reason.set("Damaged")
        self.adj_reason.grid(row=1, column=1, sticky="w", padx=(12, 0))
        bar = ctk.CTkFrame(form, fg_color="transparent")
        bar.grid(row=2, column=0, sticky="ew", padx=14, pady=(8, 0))
        bar.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(bar, text="Product in this shop").grid(row=0, column=0, sticky="w")
        self.adj_qty_lbl = ctk.CTkLabel(bar, text="Qty (kg)")
        self.adj_qty_lbl.grid(row=0, column=1, sticky="w", padx=(8, 0))
        ctk.CTkLabel(bar, text="Note").grid(row=0, column=2, sticky="w", padx=(8, 0))
        self.adj_product = AutoCompleteEntry(bar, get_items=self._adj_items, on_select=self._adj_chosen,
                                             placeholder_text="Type to search this shop's stock…")
        self.adj_product.grid(row=1, column=0, sticky="ew")
        self.adj_qty = add_input_rule(ctk.CTkEntry(bar, width=90, placeholder_text="0.000"), "kg")
        self.adj_qty.grid(row=1, column=1, padx=(8, 0))
        self.adj_note = ctk.CTkEntry(bar, width=140, placeholder_text="optional")
        self.adj_note.grid(row=1, column=2, padx=(8, 0))
        for e in (self.adj_qty, self.adj_note):
            e.bind("<Return>", lambda ev: self._adj_add())
        ctk.CTkButton(bar, text="Add ↵", width=64, fg_color=DANGER, hover_color=DANGER_HOVER,
                      command=self._adj_add).grid(row=1, column=3, padx=(8, 0))
        self.adj_avail = ctk.CTkLabel(form, text="", text_color="gray", anchor="w")
        self.adj_avail.grid(row=3, column=0, sticky="ew", padx=14)
        self.adj_table = EditableTable(
            form, [("id", "ID", 70, "center"), ("name", "Product", 160, "w"), ("reason", "Reason", 90, "center"),
                   ("qty", "Qty", 90, "e"), ("val", "Loss @ Buying", 115, "e"), ("note", "Note", 130, "w")],
            editable=["qty"], get_value=lambda iid, k: f'{self.adj_lines[int(iid)]["quantity_kg"]:g}',
            on_edit=self._adj_edit, on_error=lambda m: messagebox.showwarning("Shop Adjustment", m, parent=self))
        self.adj_table.grid(row=4, column=0, sticky="nsew", padx=14, pady=(6, 0))
        self.adj_table.tree.bind("<Delete>", lambda e: self._adj_remove())
        foot = ctk.CTkFrame(form, fg_color="transparent")
        foot.grid(row=5, column=0, sticky="ew", padx=14, pady=(6, 12))
        foot.grid_columnconfigure(1, weight=1)
        ctk.CTkButton(foot, text="Remove", width=80, fg_color="transparent", border_width=1,
                      text_color=("gray20", "gray80"), command=self._adj_remove).grid(row=0, column=0)
        self.adj_total = ctk.CTkLabel(foot, text="", font=ctk.CTkFont(size=15, weight="bold"), anchor="e")
        self.adj_total.grid(row=0, column=1, sticky="e")
        self.adj_notes = ctk.CTkEntry(foot, placeholder_text="Notes for this adjustment (optional)")
        self.adj_notes.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        ctk.CTkButton(foot, text="Save Adjustment", height=38, fg_color=DANGER, hover_color=DANGER_HOVER,
                      font=ctk.CTkFont(size=14, weight="bold"), command=self._adj_save).grid(
            row=2, column=0, columnspan=2, sticky="ew", pady=(8, 0))

        hist = ctk.CTkFrame(t, fg_color="transparent")
        hist.grid(row=0, column=1, sticky="nsew")
        hist.grid_columnconfigure(0, weight=1)
        hist.grid_rowconfigure(1, weight=1)
        ctk.CTkLabel(hist, text="Adjustments in this shop", font=section_font(), anchor="w").grid(
            row=0, column=0, sticky="ew", pady=(0, 6))
        self.adj_hist = Table(hist, [("no", "Adj. No.", 92, "center"), ("date", "Shop Day", 88, "center"), ("why", "Reasons", 130, "w"), ("kg", "Quantity", 110, "e"),
                                     ("val", "Loss (Rs.)", 110, "e")])
        self.adj_hist.grid(row=1, column=0, sticky="nsew")

    def _shop_left(self, pid, exclude=None):
        used = sum(l["quantity_kg"] for i, l in enumerate(self.adj_lines) if l["product_id"] == pid and i != exclude)
        return round(getattr(self, "_shop_stock", {}).get(pid, 0.0) - used, 3)

    def _adj_items(self):
        return [(pid, f'{pid}   {self._products[pid]["name"]}   — {pq(self._shop_left(pid), pid)} in shop',
                 f'{pid} {self._products[pid]["name"]}')
                for pid, q in getattr(self, "_shop_stock", {}).items() if q > 0.0005 and pid in self._products]

    def _adj_chosen(self, pid):
        left = self._shop_left(pid)
        apply_unit(_U(pid), self.adj_qty_lbl, "Qty", qty_entry=self.adj_qty)
        self.adj_avail.configure(text=f'{self._products[pid]["name"]}: {pq(left, pid)} in {self.shop["name"]} · '
                                      f'buying price Rs. {money(self._products[pid]["buying_price"])}/{db.unit_abbr(_U(pid))}',
                                 text_color="#C62828" if left <= 0 else "gray")
        self.adj_qty.focus_set()

    def _adj_check(self, pid, q, exclude=None):
        q = db.check_qty(q, _U(pid))                    # whole packets for Packet items
        left = self._shop_left(pid, exclude)
        if q > left + 1e-9:
            raise db.ValidationError(f"Only {pq(max(left, 0), pid)} of {pid} is in this shop.")
        return q

    def _adj_add(self):
        pid = self.adj_product.selected_key
        try:
            if not pid or pid not in getattr(self, "_shop_stock", {}):
                raise db.ValidationError("Pick a product this shop has in stock.")
            q = self._adj_check(pid, self.adj_qty.get().strip() or "0")
        except db.ValidationError as e:
            messagebox.showwarning("Shop Adjustment", str(e), parent=self)
            return
        self.adj_lines.append({"product_id": pid, "name": self._products[pid]["name"],
                               "reason": REASON_BY_LABEL[self.adj_reason.get()], "quantity_kg": q,
                               "note": self.adj_note.get().strip()})
        self.adj_product.clear()
        self.adj_qty.delete(0, "end")
        self.adj_note.delete(0, "end")
        self.adj_avail.configure(text="")
        self._render_adj()
        self.adj_product.focus_set()

    def _adj_edit(self, iid, key, text):
        i = int(iid)
        q = self._adj_check(self.adj_lines[i]["product_id"], text, exclude=i)
        self.adj_lines[i]["quantity_kg"] = q
        self._render_adj()

    def _adj_remove(self):
        sel = self.adj_table.selected()
        if sel is None:
            return
        del self.adj_lines[int(sel)]
        self._render_adj()

    def _render_adj(self):
        cost = lambda l: self._products.get(l["product_id"], {}).get("buying_price", 0) if hasattr(self, "_products") else 0
        self.adj_table.load([(l["product_id"], l["name"], osd.REASONS[l["reason"]], pq(l["quantity_kg"], l["product_id"]),
                              money(l["quantity_kg"] * cost(l)), l["note"]) for l in self.adj_lines],
                            iid_key=lambda n: n)
        self.adj_total.configure(text=(f'{len(self.adj_lines)} line(s) · {unit_totals(self.adj_lines, "quantity_kg")}'
                                       f' · loss Rs. {money(sum(l["quantity_kg"] * cost(l) for l in self.adj_lines))}')
                                 if self.adj_lines else "No lines yet")

    def _adj_save(self):
        if not self.adj_lines:
            messagebox.showwarning("Shop Adjustment", "Add at least one product.", parent=self)
            return
        if not messagebox.askyesno("Shop Adjustment", f"Write off {len(self.adj_lines)} line(s) from "
                                                      f"{self.shop['name']}'s stock?", parent=self):
            return
        written = unit_totals(self.adj_lines, "quantity_kg")
        try:
            res = osd.save_adjustment(self.shop["id"], self.adj_lines, self.adj_date.get(), self.adj_notes.get())
        except db.ValidationError as e:
            messagebox.showwarning("Shop Adjustment", str(e), parent=self)
            return
        self.adj_lines = []
        self.adj_notes.delete(0, "end")
        self._render_adj()
        self.refresh_stock()
        self._changed()
        messagebox.showinfo("Shop Adjustment", f"{res['adj_no']} saved ✓\n{written} written off, "
                                               f"loss Rs. {money(res['total_value'])}.", parent=self)

    def _refresh_histories(self):
        ins = osd.get_inwards(self.shop["id"])
        self.in_hist.load([(i["inward_no"], i["inward_date"], i["from_name"] if i["source"] == "SUPPLIER"
                            else "Main Warehouse",
                            db.fmt_unit_totals(i["total_kg"] - i.get("total_pkt", 0), i.get("total_pkt", 0)),
                            db.fmt_unit_totals((i["transit_kg"] or 0) - i.get("transit_pkt", 0), i.get("transit_pkt", 0))
                            if i["source"] == "WAREHOUSE" else "—", money(i["total_value"]))
                           for i in ins], tag_fn=lambda n: "alert" if (ins[n]["transit_kg"] or 0) > 0 else None)
        adjs = osd.get_adjustments(self.shop["id"])
        self.adj_hist.load([(a["adj_no"], a["adj_date"], ", ".join(osd.REASONS.get(x, x) for x in
                                                                   (a["reasons"] or "").split(",") if x),
                             db.fmt_unit_totals(a["total_kg"] - a.get("total_pkt", 0), a.get("total_pkt", 0)),
                             money(a["total_value"])) for a in adjs])

    # ------------------------------------------------------------------ #
    def unsaved(self):
        if self.in_lines or self.wh_lines or self.adj_lines or self.sales.unsaved() or self.session_end.unsaved():
            return f"Own Shops: unsaved lines for {self.shop['name'] if self.shop else 'a shop'}"
        return None


class ReopenDialog(ctk.CTkToplevel):
    """Re-open the shop's latest closed day: reason + the app login password."""

    def __init__(self, win, shop, day, on_ok):
        super().__init__(win)
        self.on_ok = on_ok
        self.title("Re-open Shop Day")
        self.resizable(False, False)
        self.transient(win)
        self.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(self, text=f"Re-open {shop['name']} · {day['day']}", font=ctk.CTkFont(size=17, weight="bold"),
                     text_color=TEAL).grid(row=0, column=0, sticky="w", padx=20, pady=(18, 4))
        ctk.CTkLabel(self, text="The day's count-based sale is cancelled (its kg go back into stock) and its cash "
                                "shortage record is removed. Fix the figures and close the day again.\n"
                                "Only possible while the next day has no entries.", wraplength=420, justify="left",
                     text_color="gray").grid(row=1, column=0, sticky="w", padx=20)
        self.reason = ctk.CTkEntry(self, placeholder_text="Reason for re-opening", width=420)
        self.reason.grid(row=2, column=0, padx=20, pady=(12, 6))
        self.pw = ctk.CTkEntry(self, placeholder_text="Login password", show="•", width=420)
        self.pw.grid(row=3, column=0, padx=20, pady=6)
        self.err = ctk.CTkLabel(self, text="", text_color="#C62828", wraplength=420, justify="left")
        self.err.grid(row=4, column=0, sticky="w", padx=20)
        b = ctk.CTkFrame(self, fg_color="transparent")
        b.grid(row=5, column=0, sticky="e", padx=20, pady=(6, 18))
        ctk.CTkButton(b, text="Cancel", width=100, fg_color="transparent", border_width=1,
                      text_color=("gray20", "gray80"), command=self.destroy).pack(side="right")
        ctk.CTkButton(b, text="↺ Re-open Day", width=140, fg_color=TEAL, hover_color=TEAL_HOVER,
                      command=self._ok).pack(side="right", padx=(0, 8))
        self.pw.bind("<Return>", lambda e: self._ok())
        self.after(60, self._grab)

    def _grab(self):
        try:
            self.lift()
            self.grab_set()
            self.reason.focus_set()
        except Exception:                   # noqa: BLE001 — closed meanwhile
            pass

    def _ok(self):
        try:
            self.on_ok(self.pw.get(), self.reason.get())
        except db.ValidationError as e:
            self.err.configure(text=str(e))
            return
        self.destroy()
