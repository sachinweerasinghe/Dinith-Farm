"""Order Entry / Billing.

Keyboard flow:  shop -> Enter -> product -> Enter -> qty -> Enter -> price -> Enter
                -> discount -> Enter (adds line, back to product box)
Lines on the bill can be edited in place: double-click Qty / Price / Discount
(or select a line and press Enter). Tab jumps to the next editable cell.

Discount: type an amount in rupees for the whole line (e.g. 150) or a
percentage (e.g. 5%).

Ex-van: shops are billed from their ROUTE'S LORRY STOCK (loaded on the Lorry Loading screen) —
Main Warehouse Stock is not touched. Each product shows a live 'Remaining in Lorry (kg)' and a bill
can't take more than is left on the lorry. Cancelling a bill puts its kg back on the lorry.
"""

from datetime import date
from tkinter import messagebox
import customtkinter as ctk

import database as db
import printing as pr
from loading_view import run_pdf
from ui_common import (SearchSelect, Table, EditableTable, AutoCompleteEntry, title_font, section_font, money, kg,
                       qty as fq, apply_unit, read_qty,
                       BRAND, BRAND_HOVER, DANGER, DANGER_HOVER, add_input_rule, show_invalid)

ALL_ROUTES = "All Routes"
CHOOSE_ROUTE = "— choose route —"
NO_SR = "— no SR —"
STATUS_FILTER = {"Open": "OPEN", "Delivered": "DELIVERED", "Cancelled": "CANCELLED", "All": None}


def parse_discount(text):
    """'' -> (None, 0) ; '5%' -> (5.0, 0) ; '150' -> (None, 150.0)"""
    t = (text or "").strip().replace(",", "").replace("Rs.", "").replace("Rs", "").strip()
    if not t:
        return None, 0.0
    try:
        if t.endswith("%"):
            return float(t[:-1].strip()), 0.0
        return None, float(t)
    except ValueError:
        raise db.ValidationError("Discount must be an amount (e.g. 150) or a percentage (e.g. 5%).")


def discount_text(line, with_amount=True):
    pct = line.get("discount_pct")
    _, disc, _ = db.calc_line(line["quantity_kg"], line["unit_price"], pct, line.get("discount_amount", 0))
    if pct is not None:
        return f"{pct:g}% ({money(disc)})" if with_amount else f"{pct:g}%"
    return money(disc) if disc else ("" if not with_amount else "—")


class BillingView(ctk.CTkFrame):
    def __init__(self, master, on_stock_changed=None):
        super().__init__(master, fg_color="transparent")
        self.on_stock_changed = on_stock_changed
        self.lines = []
        self.order_id = None          # set when editing a saved bill
        self.order_bill_no = None
        self._shops, self._products, self._stock, self._routes = [], {}, {}, {}
        self._lorry, self._trips, self._bill_route = {}, {}, None
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        ctk.CTkLabel(head, text="Order Entry / Billing", font=title_font()).pack(side="left")
        self.mode = ctk.CTkSegmentedButton(head, values=["Bill", "Saved Bills"], command=self._switch,
                                           selected_color=BRAND, selected_hover_color=BRAND_HOVER)
        self.mode.pack(side="right")

        self.bill_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.list_frame = ctk.CTkFrame(self, fg_color="transparent")
        for f in (self.bill_frame, self.list_frame):
            f.grid(row=1, column=0, sticky="nsew")
        self._build_bill(self.bill_frame)
        self._build_list(self.list_frame)
        self.mode.set("Bill")
        self._switch("Bill")
        self.reload_sources()
        self.new_bill()

    # ================================================================== #
    # Bill editor
    # ================================================================== #
    def _build_bill(self, f):
        f.grid_columnconfigure(0, weight=1)
        f.grid_rowconfigure(2, weight=1)

        # ---- header: route filter, shop, date, bill no ----
        hdr = ctk.CTkFrame(f)
        hdr.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        hdr.grid_columnconfigure(1, weight=1)
        for col, text in enumerate(["Route (lorry out) *", "Shop *", "Sales Rep (SR)", "Date (YYYY-MM-DD)",
                                    "Bill No."]):
            ctk.CTkLabel(hdr, text=text).grid(row=0, column=col, sticky="w",
                                              padx=(14 if col == 0 else 6, 14 if col == 4 else 6), pady=(10, 0))
        self.route_filter = SearchSelect(hdr, values=[CHOOSE_ROUTE], width=160, command=self._route_filter_changed,
                                              fg_color=BRAND, button_color=BRAND_HOVER, button_hover_color=BRAND_HOVER)
        self.route_filter.grid(row=1, column=0, padx=(14, 6), pady=(0, 4))
        self.shop_entry = AutoCompleteEntry(hdr, get_items=self._shop_items, on_select=self._shop_chosen,
                                            placeholder_text="Type to search shops…")
        self.shop_entry.grid(row=1, column=1, sticky="ew", padx=6, pady=(0, 4))
        self.sr_menu = SearchSelect(hdr, values=[NO_SR], width=160, fg_color=BRAND,
                                         button_color=BRAND_HOVER, button_hover_color=BRAND_HOVER)
        self.sr_menu.grid(row=1, column=2, padx=6, pady=(0, 4))
        self.date_entry = add_input_rule(ctk.CTkEntry(hdr, width=120), "date", required=True)
        self.date_entry.grid(row=1, column=3, padx=6, pady=(0, 4))
        self.bill_label = ctk.CTkLabel(hdr, text="", width=120, anchor="w",
                                       font=ctk.CTkFont(size=16, weight="bold"), text_color=BRAND)
        self.bill_label.grid(row=1, column=4, padx=(6, 14), pady=(0, 4))
        self.shop_info = ctk.CTkLabel(hdr, text="", text_color="gray", anchor="w")
        self.shop_info.grid(row=2, column=1, sticky="w", padx=6, pady=(0, 8))
        self.lock_note = ctk.CTkLabel(hdr, text="", text_color="#8A6D3B", anchor="w", font=ctk.CTkFont(size=11))
        self.lock_note.grid(row=2, column=0, sticky="w", padx=(14, 6), pady=(0, 8))
        self.edit_badge = ctk.CTkLabel(hdr, text="", text_color="#B26A00", anchor="w",
                                       font=ctk.CTkFont(weight="bold"))
        self.edit_badge.grid(row=2, column=2, columnspan=3, sticky="e", padx=(6, 14), pady=(0, 8))

        # ---- item entry bar ----
        bar = ctk.CTkFrame(f)
        bar.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        bar.grid_columnconfigure(0, weight=1)
        self._bar_labels = []
        for col, text in enumerate(["Product (name or ID)", "Qty (kg)", "Price (Rs./kg)", "Discount (Rs. or %)", "Line Total"]):
            lb = ctk.CTkLabel(bar, text=text)
            lb.grid(row=0, column=col, sticky="w", padx=(14 if col == 0 else 6, 6), pady=(10, 0))
            self._bar_labels.append(lb)
        self.product_entry = AutoCompleteEntry(bar, get_items=self._product_items, on_select=self._product_chosen,
                                               placeholder_text="e.g. chi bre  →  Chicken Breast")
        self.product_entry.grid(row=1, column=0, sticky="ew", padx=(14, 6))
        self.qty_entry = add_input_rule(ctk.CTkEntry(bar, width=105, placeholder_text="0.000"), "kg")
        self.qty_entry.grid(row=1, column=1, padx=6)
        self.price_entry = add_input_rule(ctk.CTkEntry(bar, width=115, placeholder_text="0.00"), "money")
        self.price_entry.grid(row=1, column=2, padx=6)
        self.disc_entry = ctk.CTkEntry(bar, width=125, placeholder_text="e.g. 150 or 5%")
        self.disc_entry.grid(row=1, column=3, padx=6)
        self.line_total_label = ctk.CTkLabel(bar, text="0.00", width=100, anchor="e", font=ctk.CTkFont(weight="bold"))
        self.line_total_label.grid(row=1, column=4, padx=6)
        ctk.CTkButton(bar, text="Add  ↵", width=80, fg_color=BRAND, hover_color=BRAND_HOVER,
                      command=self._add_line).grid(row=1, column=5, padx=(6, 14))
        self.avail_label = ctk.CTkLabel(bar, text="", text_color="gray", anchor="w")
        self.avail_label.grid(row=2, column=0, columnspan=6, sticky="w", padx=14, pady=(0, 6))

        self.qty_entry.bind("<Return>", lambda e: self._focus(self.price_entry))
        self.price_entry.bind("<Return>", lambda e: self._focus(self.disc_entry))
        self.disc_entry.bind("<Return>", lambda e: self._add_line())
        for w in (self.qty_entry, self.price_entry, self.disc_entry):
            w.bind("<KeyRelease>", lambda e: self._update_line_total(), add="+")

        # ---- bill lines (editable) ----
        self.table = EditableTable(
            f, [("no", "#", 40, "center"), ("id", "Product ID", 90, "center"), ("name", "Product", 170, "w"),
                ("qty", "Qty", 100, "e"), ("left", "Remaining in Lorry", 170, "e"),
                ("price", "Price", 120, "e"), ("disc", "Discount", 125, "e"), ("total", "Line Total", 115, "e")],
            editable=["qty", "price", "disc"], get_value=self._cell_value, on_edit=self._cell_edited,
            on_error=lambda msg: messagebox.showwarning("Edit Item", msg, parent=self))
        self.table.grid(row=2, column=0, sticky="nsew")
        self.table.tree.bind("<Delete>", lambda e: self._remove_line())

        # ---- footer: totals line, actions, and the bill summary (item discounts + bill-wide discount) ----
        foot = ctk.CTkFrame(f, fg_color="transparent")
        foot.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        foot.grid_columnconfigure(1, weight=1)
        self.print_after = ctk.CTkCheckBox(foot, text="Print bill after saving", fg_color=BRAND,
                                           hover_color=BRAND_HOVER, checkbox_width=18, checkbox_height=18)
        self.print_after.grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 4))
        self.totals_label = ctk.CTkLabel(foot, text="", text_color="gray", anchor="w")
        self.totals_label.grid(row=1, column=0, columnspan=2, sticky="w", pady=(0, 4))
        ctk.CTkButton(foot, text="Remove Item", width=110, fg_color=DANGER, hover_color=DANGER_HOVER,
                      command=self._remove_line).grid(row=2, column=0, sticky="sw")
        self.notes_entry = ctk.CTkEntry(foot, placeholder_text="Notes (optional)")
        self.notes_entry.grid(row=2, column=1, sticky="sew", padx=12)

        summ = ctk.CTkFrame(foot)
        summ.grid(row=0, column=2, rowspan=3, sticky="e", padx=(0, 12))
        summ.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(summ, text="Subtotal (after item discounts)", anchor="w").grid(
            row=0, column=0, columnspan=3, sticky="w", padx=(12, 6), pady=(8, 0))
        self.subtotal_label = ctk.CTkLabel(summ, text="0.00", anchor="e", font=ctk.CTkFont(weight="bold"))
        self.subtotal_label.grid(row=0, column=3, sticky="e", padx=(6, 12), pady=(8, 0))
        ctk.CTkLabel(summ, text="Bill-Wide Discount", anchor="w").grid(row=1, column=0, sticky="w", padx=(12, 6))
        self.bill_disc_type = ctk.CTkSegmentedButton(summ, values=["Rs.", "%"], width=70,
                                                     command=lambda _: self._update_totals(),
                                                     selected_color=BRAND, selected_hover_color=BRAND_HOVER)
        self.bill_disc_type.set("Rs.")
        self.bill_disc_type.grid(row=1, column=1, sticky="w", padx=4, pady=3)
        self.bill_disc_entry = ctk.CTkEntry(summ, width=80, justify="right")
        self.bill_disc_entry.insert(0, "0")
        self.bill_disc_entry.grid(row=1, column=2, sticky="w", padx=4)
        self.bill_disc_entry.bind("<KeyRelease>", lambda e: self._update_totals())
        self.bill_disc_label = ctk.CTkLabel(summ, text="- 0.00", anchor="e", text_color="#B26A00")
        self.bill_disc_label.grid(row=1, column=3, sticky="e", padx=(6, 12))
        ctk.CTkLabel(summ, text="Final Net Bill Total", anchor="w", font=ctk.CTkFont(weight="bold")).grid(
            row=2, column=0, columnspan=2, sticky="w", padx=(12, 6), pady=(0, 8))
        self.net_label = ctk.CTkLabel(summ, text="Rs. 0.00", font=ctk.CTkFont(size=20, weight="bold"), anchor="e")
        self.net_label.grid(row=2, column=2, columnspan=2, sticky="e", padx=(6, 12), pady=(0, 8))

        ctk.CTkButton(foot, text="Clear", width=80, fg_color="transparent", border_width=1,
                      text_color=("gray20", "gray80"), command=self._confirm_clear).grid(row=2, column=3, sticky="s",
                                                                                         padx=(0, 8))
        self.save_btn = ctk.CTkButton(foot, text="Save Bill", width=150, height=38, fg_color=BRAND,
                                      hover_color=BRAND_HOVER, font=ctk.CTkFont(size=14, weight="bold"),
                                      command=self._save)
        self.save_btn.grid(row=2, column=4, sticky="s")

    def _focus(self, entry):
        entry.focus_set()
        entry.select_range(0, "end")
        return "break"

    # ---- data for autocomplete ----
    def on_prices_changed(self, changes):
        """Live default-price sync: the selling price pre-filled for the chosen product, and unsaved lines that
        still carry the old default price, follow the Product Registry. Typed prices and lines of a bill that
        was already saved keep their own price."""
        self.reload_sources()
        pid = self.product_entry.selected_key
        if pid in changes:
            c = changes[pid]
            if self.price_entry.get().strip() in ("", f'{c["old_selling"]:.2f}'):
                self.price_entry.delete(0, "end")
                self.price_entry.insert(0, f'{c["new_selling"]:.2f}')
            self._product_chosen_info(pid)
            self._update_line_total()
        for l in self.lines:
            c = changes.get(l["product_id"])
            if c and l.get("_default") is not None and abs(l["unit_price"] - c["old_selling"]) < 0.005:
                l["unit_price"] = l["_default"] = c["new_selling"]
        if self.lines:
            self._render_lines()

    def _product_chosen_info(self, key):
        p = self._products.get(key)
        if not p:
            return
        avail = self._available(key)
        u = self._unit(key)
        self.avail_label.configure(
            text=f'{p["name"]}:  Remaining in Lorry {fq(avail, u)}  · cost Rs. {money(p["buying_price"])}/{db.unit_abbr(u)}',
            text_color="#C62828" if avail <= 0 else ("#1F3A5F", "#9CC3F0"))

    def _unit(self, pid, line=None):
        """The line's own unit (saved bills keep theirs), else the product's registry unit."""
        if line and line.get("unit_type"):
            return line["unit_type"]
        return (self._products.get(pid) or {}).get("unit_type") or db.UNIT_KG

    def reload_sources(self):
        all_routes = {r["name"]: r["id"] for r in db.get_routes()}
        # billing is only possible on routes whose lorry is out (loaded, not yet closed) in the active session
        self._trips = {t["route_id"]: t for t in db.get_route_trips(status="LOADED")}
        self._routes = {n: i for n, i in all_routes.items() if i in self._trips}
        if self.order_id and getattr(self, "_bill_route", None):          # editing: keep the bill's route
            self._routes.setdefault(self._bill_route[0], self._bill_route[1])
        cur = self.route_filter.get()
        self.route_filter.configure(values=[CHOOSE_ROUTE] + list(self._routes))
        self.route_filter.set(cur if cur in self._routes else CHOOSE_ROUTE)
        self.list_route.configure(values=[ALL_ROUTES] + list(all_routes))
        if self.list_route.get() not in all_routes:
            self.list_route.set(ALL_ROUTES)
        self._shops = db.get_shops()
        self._shop_by_id = {s["id"]: s for s in self._shops}
        self._products = {p["product_id"]: p for p in db.get_products()}
        self._load_lorry()
        if self.shop_entry.selected_key and self.shop_entry.selected_key not in self._shop_by_id:
            self.shop_entry.clear()
            self.shop_info.configure(text="")
        if not self.order_id:
            self.bill_label.configure(text=db.preview_bill_no())
        # sales reps (inactive ones only if this bill already uses one)
        reps = db.get_sales_reps()
        self._sr_by_id = {r["id"]: r for r in reps}
        self._sr_by_name = {r["name"]: r["id"] for r in reps if r["active"]}
        cur = self.sr_menu.get()
        if cur not in self._sr_by_name and cur != NO_SR and cur in {r["name"] for r in reps}:
            self._sr_by_name[cur] = next(r["id"] for r in reps if r["name"] == cur)
        self.sr_menu.configure(values=[NO_SR] + list(self._sr_by_name))
        self.sr_menu.set(cur if cur in self._sr_by_name else NO_SR)

    def _set_sr(self, sr_id):
        r = self._sr_by_id.get(sr_id)
        if r and r["name"] not in self._sr_by_name:          # inactive SR on an old bill
            self._sr_by_name[r["name"]] = r["id"]
            self.sr_menu.configure(values=[NO_SR] + list(self._sr_by_name))
        self.sr_menu.set(r["name"] if r else NO_SR)

    def _route_id(self):
        return self._routes.get(self.route_filter.get())

    def _load_lorry(self):
        """Remaining lorry stock of the chosen route, not counting this bill (when editing)."""
        rid = self._route_id()
        self._lorry = ({r["product_id"]: r["remaining"] for r in db.lorry_stock(rid, exclude_order_id=self.order_id)}
                       if rid else {})

    def _shop_items(self):
        rid = self._route_id()
        return [(s["id"], f'{s["name"]}{"  [OWN SHOP]" if s.get("is_own_shop") else ""}   — {s["route"]}   ({s["shop_code"]})',
                 f'{s["name"]} {s["shop_code"]} {s["route"]} {s["phone"]}')
                for s in self._shops if (s["route_id"] == rid if rid else s["route_id"] in self._routes.values())]

    def _product_items(self):
        return [(pid, f'{pid}   {self._products[pid]["name"]}   — {fq(self._available(pid), self._unit(pid))} left in lorry',
                 f'{pid} {self._products[pid]["name"]} {self._products[pid]["category"]}')
                for pid in self._lorry if pid in self._products]

    def _route_filter_changed(self, _value):
        # the shop list follows the route: drop a chosen shop that isn't on the new route
        rid = self._route_id()
        sid = self.shop_entry.selected_key
        if rid and sid and self._shop_by_id.get(sid, {}).get("route_id") != rid:
            self.shop_entry.clear()
            self.shop_info.configure(text="")
        self._load_lorry()
        trip = self._trips.get(rid)
        if trip and not self.order_id and trip.get("sr_id"):           # the SR who took this lorry out
            self._set_sr(trip["sr_id"])
        bad = [l["product_id"] for l in self.lines if self._available(l["product_id"]) < -1e-9]
        self._render_lines()
        if bad:
            messagebox.showwarning("Order Entry", "Not enough in this lorry for: " + ", ".join(sorted(set(bad))) +
                                   "\nAdjust or remove those lines (shown in red).", parent=self)
        self.shop_entry.focus_set()

    def _shop_chosen(self, key):
        s = self._shop_by_id[key]
        if s["route_id"] != self._route_id():
            name = next((n for n, i in self._routes.items() if i == s["route_id"]), None)
            if name:
                self.route_filter.set(name)
                self._route_filter_changed(name)
        info = f'{s["shop_code"]} · Route: {s["route"]}' + (" · OWN SHOP (company branch)" if s.get("is_own_shop") else "")
        if s["owner_name"] or s["phone"]:
            info += f' · {s["owner_name"]} {s["phone"]}'.rstrip()
        self.shop_info.configure(text=info)
        trip = self._trips.get(s["route_id"])
        if not self.order_id and trip and trip.get("sr_id"):
            self._set_sr(trip["sr_id"])
        elif not self.order_id and s.get("default_sr_id"):     # new bill: the route's usual SR
            self._set_sr(s["default_sr_id"])
        self.product_entry.focus_set()

    def _available(self, pid, exclude_line=None):
        """kg still in the lorry for this bill (lorry remaining without this bill - this bill's other lines)."""
        base = self._lorry.get(pid, 0.0)
        used = sum(l["quantity_kg"] for i, l in enumerate(self.lines)
                   if l["product_id"] == pid and i != exclude_line)
        return round(base - used, 3)

    def _product_chosen(self, key):
        p = self._products[key]
        self.price_entry.delete(0, "end")
        self.price_entry.insert(0, f'{p["selling_price"]:.2f}')
        self.qty_entry.delete(0, "end")
        self.disc_entry.delete(0, "end")
        avail = self._available(key)
        u = self._unit(key)
        apply_unit(u, self._bar_labels[1], "Qty", [(self._bar_labels[2], "Price")], self.qty_entry)
        self.avail_label.configure(
            text=f'{p["name"]}:  Remaining in Lorry {fq(avail, u)}  · cost Rs. {money(p["buying_price"])}/{db.unit_abbr(u)}',
            text_color="#C62828" if avail <= 0 else ("#1F3A5F", "#9CC3F0"))
        self.qty_entry.focus_set()
        self._update_line_total()

    def _update_line_total(self):
        try:
            pct, amt = parse_discount(self.disc_entry.get())
            _, _, total = db.calc_line(float(self.qty_entry.get()), float(self.price_entry.get()), pct, amt)
            self.line_total_label.configure(text=money(total))
        except (ValueError, db.ValidationError):
            self.line_total_label.configure(text="0.00")

    # ---- line validation shared by add + in-place edit ----
    def _validate_line(self, line, index=None):
        pid = line["product_id"]
        u = self._unit(pid, line)
        line["quantity_kg"] = db.check_qty(line["quantity_kg"], u)     # whole packets for Packet items
        if line["unit_price"] < 0:
            raise db.ValidationError("Price cannot be negative.")
        pct = line.get("discount_pct")
        if pct is not None and not 0 <= pct <= 100:
            raise db.ValidationError("Discount % must be between 0 and 100.")
        gross, disc, _ = db.calc_line(line["quantity_kg"], line["unit_price"], pct, line.get("discount_amount", 0))
        if disc < 0 or disc > gross:
            raise db.ValidationError("Discount can't be negative or more than the line value.")
        if not self._route_id():
            raise db.ValidationError("Choose the route (lorry) first.")
        avail = self._available(pid, exclude_line=index)
        if line["quantity_kg"] > avail + 1e-9:
            raise db.ValidationError(f'Not enough in the {self.route_filter.get()} lorry for {pid} '
                                     f'{self._products[pid]["name"]}.\n'
                                     f"Remaining in lorry: {fq(max(avail, 0), u)}, requested: {fq(line['quantity_kg'], u)}.")

    def _add_line(self):
        try:
            pid = self.product_entry.selected_key
            if not pid or pid not in self._products:
                raise db.ValidationError("Pick a product from the suggestion list.")
            qty = read_qty(self.qty_entry, self._unit(pid))
            try:
                price = round(float(self.price_entry.get()), 2)
            except ValueError:
                raise db.ValidationError("Quantity and price must be numbers.")
            pct, amt = parse_discount(self.disc_entry.get())
            line = {"product_id": pid, "name": self._products[pid]["name"], "quantity_kg": qty,
                    "unit_type": self._unit(pid),
                    "unit_price": price, "discount_pct": pct, "discount_amount": round(amt, 2)}
            if abs(price - self._products[pid]["selling_price"]) < 0.005:
                line["_default"] = price         # pre-filled registry price, not overridden
            self._validate_line(line)
        except db.ValidationError as e:
            messagebox.showwarning("Add Item", str(e), parent=self)
            return
        self.lines.append(line)
        self._render_lines()
        self.product_entry.clear()
        for e in (self.qty_entry, self.price_entry, self.disc_entry):
            e.delete(0, "end")
        self.line_total_label.configure(text="0.00")
        self.avail_label.configure(text="")
        self.product_entry.focus_set()

    def _remove_line(self):
        sel = self.table.selected()
        if sel is None:
            messagebox.showinfo("Remove", "Select an item on the bill first.", parent=self)
            return
        del self.lines[int(sel)]
        self._render_lines()

    # ---- in-place editing ----
    def _cell_value(self, iid, key):
        line = self.lines[int(iid)]
        if key == "qty":
            if db.is_packet(self._unit(line["product_id"], line)):
                return f'{round(line["quantity_kg"]):d}'
            return f'{line["quantity_kg"]:.3f}'.rstrip("0").rstrip(".")
        if key == "price":
            return f'{line["unit_price"]:.2f}'
        return discount_text(line, with_amount=False)

    def _cell_edited(self, iid, key, text):
        i = int(iid)
        new = dict(self.lines[i])
        try:
            if key == "qty":
                new["quantity_kg"] = db.check_qty(text, self._unit(new["product_id"], new))
            elif key == "price":
                new["unit_price"] = round(float(text.replace(",", "")), 2)
        except ValueError:
            raise db.ValidationError("Please enter a number.")
        if key == "disc":
            pct, amt = parse_discount(text)
            new["discount_pct"], new["discount_amount"] = pct, round(amt, 2)
        self._validate_line(new, index=i)
        self.lines[i] = new
        self._render_lines(select=i)

    def _render_lines(self, select=None):
        rows, below_cost = [], []
        gross_t = disc_t = net_t = 0.0
        for i, l in enumerate(self.lines):
            gross, disc, total = db.calc_line(l["quantity_kg"], l["unit_price"], l["discount_pct"], l["discount_amount"])
            gross_t, disc_t, net_t = gross_t + gross, disc_t + disc, net_t + total
            u = self._unit(l["product_id"], l)
            rows.append((i + 1, l["product_id"], l["name"], fq(l["quantity_kg"], u),
                         fq(self._available(l["product_id"]), u), f'{money(l["unit_price"])} {db.price_unit(u)}',
                         discount_text(l), money(total)))
            cost = self._products.get(l["product_id"], {}).get("buying_price", 0)
            below_cost.append(total < l["quantity_kg"] * cost - 0.005)
        over = [self._available(l["product_id"]) < -1e-9 for l in self.lines]
        self.table.load(rows, iid_key=lambda n: n, tag_fn=lambda n: "alert" if below_cost[n] or over[n] else None)
        if select is not None and select < len(rows):
            self.table.tree.selection_set(str(select))
        totals = db.fmt_unit_totals(*db.split_unit_totals(self.lines, "quantity_kg",
                                                          unit_of=lambda l: self._unit(l["product_id"], l)))
        self.totals_label.configure(
            text=(f"{len(self.lines)} item(s) · {totals} · Gross Rs. {money(gross_t)} · "
                  f"Item discounts Rs. {money(disc_t)}") if self.lines else "No items yet")
        self._update_totals()
        self._sync_lock()

    def _sync_lock(self):
        """Route and Shop can't change while the bill has items (the items come from that route's lorry)."""
        locked = bool(self.lines)
        state = "disabled" if locked else "normal"
        self.route_filter.configure(state=state)
        self.shop_entry.configure(state=state)
        self.lock_note.configure(text="🔒 Remove all items or save bill to change Route/Shop" if locked else "")

    def _bill_disc(self):
        """(type, value) of the bill-wide discount as typed. Raises ValidationError if it isn't a number."""
        t = "PCT" if self.bill_disc_type.get() == "%" else "AMT"
        txt = self.bill_disc_entry.get().strip().replace(",", "").replace("%", "") or "0"
        try:
            return t, float(txt)
        except ValueError:
            raise db.ValidationError("Bill-wide discount must be a number.")

    def _subtotal(self):
        return round(sum(db.calc_line(l["quantity_kg"], l["unit_price"], l["discount_pct"], l["discount_amount"])[2]
                         for l in self.lines), 2)

    def _final_net(self):
        """(subtotal, bill discount Rs., final net) — raises ValidationError on a bad discount."""
        sub = self._subtotal()
        t, v = self._bill_disc()
        d = db.bill_discount_amount(sub, t, v)
        return sub, d, round(max(sub - d, 0), 2)

    def _update_totals(self):
        sub = self._subtotal()
        self.subtotal_label.configure(text=money(sub))
        try:
            sub, d, net = self._final_net()
            t, v = self._bill_disc()
            self.bill_disc_label.configure(text=f"- {money(d)}" + (f"  ({v:g}%)" if t == "PCT" and v else ""),
                                           text_color="#B26A00")
        except db.ValidationError as e:
            net = sub
            self.bill_disc_label.configure(text=str(e).split(" must")[0] + " ✗", text_color="#C62828")
        self.net_label.configure(text=f"Rs. {money(net)}")

    # ---- new / load / save ----
    def new_bill(self):
        self.lines = []
        self._sync_lock()                      # unlock Route / Shop for the next bill
        self.bill_disc_type.set("Rs.")
        self.bill_disc_entry.delete(0, "end")
        self.bill_disc_entry.insert(0, "0")
        self.order_id = None
        self.order_bill_no = None
        self._bill_route = None
        self._held = {}
        self.lines = []
        self._render_lines()
        self.shop_entry.clear()
        self.shop_info.configure(text="")
        self.product_entry.clear()
        for e in (self.qty_entry, self.price_entry, self.disc_entry, self.notes_entry, self.date_entry):
            e.delete(0, "end")
        self.date_entry.insert(0, date.today().isoformat())
        self.avail_label.configure(text="")
        self.line_total_label.configure(text="0.00")
        self.edit_badge.configure(text="")
        self.sr_menu.set(NO_SR)
        self.reload_sources()
        self.save_btn.configure(text="Save Bill")
        self.bill_label.configure(text=db.preview_bill_no())
        self.shop_entry.focus_set()

    def _has_unsaved(self):
        return bool(self.lines) or bool(self.shop_entry.selected_key)

    def unsaved_message(self):
        if self.order_id:
            if self._snapshot() != getattr(self, "_loaded_snapshot", None):
                return f"Changes to {self.order_bill_no} have not been saved yet"
            return None
        if self.lines:
            return f"A bill with {len(self.lines)} item(s) has not been saved yet"
        return None

    def _snapshot(self):
        return (self.shop_entry.selected_key, self.date_entry.get().strip(), self.notes_entry.get().strip(),
                self.sr_menu.get(), tuple(tuple(sorted(l.items())) for l in self.lines),
                self.bill_disc_type.get(), self.bill_disc_entry.get().strip())

    def _confirm_clear(self):
        msg = "Stop editing this bill? Changes not saved will be lost." if self.order_id else "Discard this bill?"
        if not self._has_unsaved() or messagebox.askyesno("Clear", msg, parent=self):
            self.new_bill()

    def load_bill(self, order_id):
        o = db.get_sales_order(order_id)
        if not o:
            return
        self.new_bill()
        self.order_id, self.order_bill_no = o["id"], o["bill_no"]
        self._bill_route = (o["route"], o["route_id"])
        self.reload_sources()
        self.route_filter.set(o["route"])
        self._load_lorry()
        self._held = {}
        for it in o["items"]:
            self._held[it["product_id"]] = self._held.get(it["product_id"], 0) + it["quantity_kg"]
            self.lines.append({"product_id": it["product_id"], "name": it["name"],
                               "quantity_kg": it["quantity_kg"], "unit_price": it["unit_price"],
                               "unit_type": it.get("unit_type_at_time"),
                               "discount_pct": it["discount_pct"],
                               "discount_amount": 0.0 if it["discount_pct"] is not None else it["discount_amount"]})
        shop = self._shop_by_id.get(o["shop_id"])
        self.shop_entry.insert(0, f'{o["shop"]}   — {shop["route"] if shop else o["route"]}   ({o["shop_code"]})')
        self.shop_entry.selected_key = o["shop_id"]
        if shop:
            self._shop_chosen(o["shop_id"])
        self.date_entry.delete(0, "end")
        self.date_entry.insert(0, o["order_date"])
        self.notes_entry.insert(0, o["notes"])
        self.bill_disc_type.set("%" if o.get("bill_disc_type") == "PCT" else "Rs.")
        self.bill_disc_entry.delete(0, "end")
        self.bill_disc_entry.insert(0, f'{o.get("bill_disc_value") or 0:g}')
        self._set_sr(o.get("sr_id"))
        self.bill_label.configure(text=o["bill_no"])
        self.edit_badge.configure(text=f'✎ Editing saved bill {o["bill_no"]}')
        self._loaded_snapshot = self._snapshot()
        self.save_btn.configure(text="Save Changes")
        self._render_lines()
        self.mode.set("Bill")
        self._switch("Bill")

    def _save(self):
        shop_id = self.shop_entry.selected_key
        if not shop_id:
            messagebox.showwarning("Save Bill", "Pick a shop from the suggestion list.", parent=self)
            self.shop_entry.focus_set()
            return
        if not self.lines:
            messagebox.showwarning("Save Bill", "Add at least one item.", parent=self)
            return
        try:
            sub, bdisc, net = self._final_net()
            disc_type, disc_value = self._bill_disc()
        except db.ValidationError as e:
            messagebox.showwarning("Save Bill", str(e), parent=self)
            self.bill_disc_entry.focus_set()
            return
        shop = self._shop_by_id[shop_id]
        verb = f"Save changes to {self.order_bill_no}" if self.order_id else "Save bill"
        sr_name = self.sr_menu.get()
        sr_id = self._sr_by_name.get(sr_name)
        if not messagebox.askyesno(
                "Save Bill", f'{verb} for {shop["name"]} ({shop["route"]})?\n'
                             f'Sales rep: {sr_name if sr_id else "not set"}\n\n'
                             f"{len(self.lines)} item(s)\n"
                             f"Subtotal (after item discounts): Rs. {money(sub)}\n"
                             + (f"Bill-wide discount: - Rs. {money(bdisc)}\n" if bdisc else "") +
                             f"Final Net Bill Total: Rs. {money(net)}\n\n"
                             f"Billed from the {shop['route']} lorry stock (Main Warehouse is not touched).",
                             parent=self):
            return
        try:
            bill_no = db.save_sales_order(shop_id, self.date_entry.get().strip(), self.lines,
                                          self.notes_entry.get(), order_id=self.order_id, sr_id=sr_id,
                                          bill_disc_type=disc_type, bill_disc_value=disc_value)
        except db.ValidationError as e:
            messagebox.showwarning("Save Bill", str(e), parent=self)
            return
        if self.print_after.get():
            oid = next((o["id"] for o in db.get_sales_orders(bill_no) if o["bill_no"] == bill_no), None)
            if oid:
                run_pdf(self, lambda: pr.build_bills_pdf([oid]))
        else:
            messagebox.showinfo("Saved", f"{bill_no} saved.\n{shop['route']} lorry stock updated.", parent=self)
        self.reload_sources()
        self.new_bill()
        self.refresh_list()
        if self.on_stock_changed:
            self.on_stock_changed()

    # ================================================================== #
    # Saved bills
    # ================================================================== #
    def _build_list(self, f):
        f.grid_columnconfigure(0, weight=1)
        f.grid_rowconfigure(1, weight=3)
        f.grid_rowconfigure(3, weight=2)
        bar = ctk.CTkFrame(f, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        self.list_search = ctk.CTkEntry(bar, placeholder_text="Search bill no, shop…", width=240)
        self.list_search.pack(side="left")
        self.list_search.bind("<KeyRelease>", lambda e: self.refresh_list())
        self.list_route = SearchSelect(bar, values=[ALL_ROUTES], width=150, command=lambda _: self.refresh_list(),
                                            fg_color=BRAND, button_color=BRAND_HOVER, button_hover_color=BRAND_HOVER)
        self.list_route.pack(side="left", padx=8)
        self.list_status = ctk.CTkSegmentedButton(bar, values=list(STATUS_FILTER), command=lambda _: self.refresh_list(),
                                                  selected_color=BRAND, selected_hover_color=BRAND_HOVER)
        self.list_status.set("Open")
        self.list_status.pack(side="left", padx=8)
        ctk.CTkButton(bar, text="Cancel Bill", width=100, fg_color=DANGER, hover_color=DANGER_HOVER,
                      command=self._cancel_bill).pack(side="right")
        ctk.CTkButton(bar, text="Edit", width=70, fg_color=BRAND, hover_color=BRAND_HOVER,
                      command=self._edit_selected_bill).pack(side="right", padx=8)
        ctk.CTkButton(bar, text="View / Print", width=110, fg_color=BRAND, hover_color=BRAND_HOVER,
                      command=self._print_selected_bill).pack(side="right")

        self.list_table = Table(f, [
            ("bill", "Bill No.", 105, "center"), ("date", "Date", 100, "center"), ("shop", "Shop", 260, "w"),
            ("route", "Route", 120, "w"), ("sr", "SR", 110, "w"), ("net", "Net (Rs.)", 110, "e"),
            ("due", "Due (Rs.)", 110, "e"), ("status", "Status", 90, "center")])
        self.list_table.grid(row=1, column=0, sticky="nsew")
        self.list_table.tree.bind("<<TreeviewSelect>>", self._show_bill_items)
        self.list_table.tree.bind("<Double-1>", lambda e: self._edit_selected_bill())

        self.detail_title = ctk.CTkLabel(f, text="Select a bill", font=section_font(), anchor="w")
        self.detail_title.grid(row=2, column=0, sticky="ew", pady=(12, 6))
        self.detail_table = Table(f, [
            ("id", "Product ID", 100, "center"), ("name", "Product", 280, "w"), ("qty", "Qty", 110, "e"),
            ("price", "Price", 130, "e"), ("disc", "Discount", 130, "e"), ("total", "Line Total", 130, "e")])
        self.detail_table.grid(row=3, column=0, sticky="nsew")

    def refresh_list(self):
        orders = db.get_sales_orders(self.list_search.get().strip(), STATUS_FILTER[self.list_status.get()],
                                     self._routes.get(self.list_route.get()))
        self._orders = {str(o["id"]): o for o in orders}
        ids = [str(o["id"]) for o in orders]
        rows = [(o["bill_no"], o["order_date"], o["shop"], o["route"], o["sr"] or "—", money(o["net_total"]),
                 money(o["net_total"] - o["returned_value"]) if o["status"] != "CANCELLED" else "—",
                 o["status"].title()) for o in orders]
        self.list_table.load(rows, iid_key=lambda n: ids[n],
                             tag_fn=lambda n: "alert" if orders[n]["status"] == "CANCELLED" else None)
        self.detail_table.load([])
        total = sum(o["net_total"] - o["returned_value"] for o in orders if o["status"] != "CANCELLED")
        self.detail_title.configure(text=f"{len(orders)} bill(s) · amount due Rs. {money(total)}"
                                         "  —  select a bill to see its items")

    def _show_bill_items(self, _e=None):
        oid = self.list_table.selected()
        if not oid:
            return
        o = db.get_sales_order(int(oid))
        ret = f' · Returns Rs. {money(o["returned_value"])} · Due Rs. {money(o["final_total"])}' \
            if o["returned_value"] else ""
        disc = f' · Discount Rs. {money(o["discount_total"])}' if o["discount_total"] and not ret else ""
        self.detail_title.configure(
            text=f'{o["bill_no"]} · {o["shop"]}{disc} · Net Rs. {money(o["net_total"])}{ret}')
        rows = []
        for it in o["items"]:
            line = dict(it)
            if it["discount_pct"] is not None:
                line["discount_amount"] = 0
            u = it.get("unit_type_at_time")
            name = it["name"] + (f'  (returned {fq(it["returned_kg"], u)})' if it["returned_kg"] else "")
            rows.append((it["product_id"], name, fq(it["quantity_kg"], u), f'{money(it["unit_price"])} {db.price_unit(u)}',
                         discount_text(line), money(it["line_total"])))
        self.detail_table.load(rows, iid_key=lambda n: n)

    def _edit_selected_bill(self):
        oid = self.list_table.selected()
        if not oid:
            messagebox.showinfo("Edit Bill", "Select a bill first.", parent=self)
            return
        o = self._orders[oid]
        if o["status"] != "OPEN":
            messagebox.showwarning("Edit Bill", f'{o["bill_no"]} is {o["status"].lower()} and can\'t be edited.',
                                   parent=self)
            return
        if self._has_unsaved() and self.order_id != o["id"] and not messagebox.askyesno(
                "Edit Bill", "The bill you're working on hasn't been saved. Discard it?", parent=self):
            return
        self.load_bill(int(oid))

    def _print_selected_bill(self):
        oid = self.list_table.selected()
        if not oid:
            messagebox.showinfo("Print", "Select a bill first.", parent=self)
            return
        run_pdf(self, lambda: pr.build_bills_pdf([int(oid)]))

    def _cancel_bill(self):
        oid = self.list_table.selected()
        if not oid:
            messagebox.showinfo("Cancel Bill", "Select a bill first.", parent=self)
            return
        o = self._orders[oid]
        if o["status"] != "OPEN":
            messagebox.showwarning("Cancel Bill", f'{o["bill_no"]} is {o["status"].lower()} and can\'t be cancelled.',
                                   parent=self)
            return
        if not messagebox.askyesno("Cancel Bill", f'Cancel {o["bill_no"]} for {o["shop"]} '
                                                  f'(Rs. {money(o["net_total"])})?\n\n'
                                                  "Its kg go back to the route lorry stock.", parent=self):
            return
        try:
            db.cancel_sales_order(int(oid))
        except db.ValidationError as e:
            messagebox.showwarning("Cancel Bill", str(e), parent=self)
            return
        if self.order_id == int(oid):
            self.new_bill()
        self.reload_sources()
        self.refresh_list()
        if self.on_stock_changed:
            self.on_stock_changed()

    # ================================================================== #
    def _switch(self, value):
        (self.bill_frame if value == "Bill" else self.list_frame).tkraise()
        self.shop_entry.hide()
        self.product_entry.hide()
        if value == "Saved Bills":
            self.refresh_list()

    def on_show(self):
        self.reload_sources()
        self._render_lines()
        if self.mode.get() == "Saved Bills":
            self.refresh_list()
