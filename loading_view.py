"""Lorry Loading (Warehouse -> Lorry), Step 1 of the ex-van workflow.

For the ACTIVE SESSION: pick the Route and its Sales Rep, enter the products and kg put on the lorry,
Save Load. The kg leave Main Warehouse Stock (Stock Log: 'Lorry Loading') and become that route's
LORRY STOCK for the session. The first load of a route is the Initial Load; any later load of the
same route in the session is a Top-Up Load. Each load prints a Storekeeper Loading Sheet.

Shops are then billed from the lorry stock (Order Entry / Billing), and Route Unload & Close
brings whatever is left back to the warehouse.
"""

from tkinter import messagebox
import customtkinter as ctk

import database as db
import printing as pr
import deps
from ui_common import (SearchSelect, Table, EditableTable, AutoCompleteEntry, title_font, section_font, kg, qty,
                       apply_unit, read_qty,
                       BRAND, BRAND_HOVER, DANGER, DANGER_HOVER, add_input_rule, show_invalid)

CHOOSE_ROUTE = "— choose route —"
NO_SR = "— no SR —"
LOAD_TYPE = {"INITIAL": "Initial", "TOPUP": "Top-Up", "MIGRATED": "Automatic"}


def run_pdf(parent, builder, direct_print=False):
    """Build a PDF and open it (or send it to the printer). Shows errors nicely."""
    try:
        path = deps.with_install(parent, builder, "Printing")
        sent = pr.print_file(path) if direct_print else (pr.open_file(path) or False)
    except (pr.PrintError, db.ValidationError) as e:
        messagebox.showwarning("Print", str(e), parent=parent)
        return None
    except OSError as e:
        messagebox.showwarning("Print", f"Saved the PDF but couldn't open it:\n{e}", parent=parent)
        return None
    if direct_print and not sent:
        messagebox.showinfo("Print", "The PDF is open — press Ctrl+P to print it.", parent=parent)
    return path


class LoadingView(ctk.CTkFrame):
    def __init__(self, master, on_stock_changed=None):
        super().__init__(master, fg_color="transparent")
        self.on_stock_changed = on_stock_changed
        self.lines = []                     # [{product_id, name, quantity_kg}]
        self._routes, self._route_by_id, self._srs, self._sr_name = {}, {}, {}, {}
        self._products, self._stock, self._closed = {}, {}, False
        self.grid_columnconfigure(0, weight=5, uniform="c")
        self.grid_columnconfigure(1, weight=6, uniform="c")
        self.grid_rowconfigure(1, weight=1)

        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 10))
        ctk.CTkLabel(head, text="Lorry Loading", font=title_font()).pack(side="left")
        ctk.CTkLabel(head, text="Warehouse → Lorry", text_color="gray").pack(side="left", padx=12, pady=(6, 0))
        self.gate_btn = ctk.CTkButton(head, text="Go to Month-End Now", width=170, fg_color="#C62828",
                                      hover_color="#9E1F1F", command=self._go_month_end)
        self.gate_lbl = ctk.CTkLabel(head, text="", text_color="#C62828", font=ctk.CTkFont(weight="bold"),
                                     wraplength=620, justify="left")

        # ================= left: new load =================
        form = ctk.CTkFrame(self)
        form.grid(row=1, column=0, sticky="nsew", padx=(0, 10))
        form.grid_columnconfigure(0, weight=1)
        form.grid_rowconfigure(4, weight=1)
        top = ctk.CTkFrame(form, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", padx=14, pady=(12, 4))
        ctk.CTkLabel(top, text="Route *").grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(top, text="Sales Rep (SR)").grid(row=0, column=1, sticky="w", padx=(10, 0))
        ctk.CTkLabel(top, text="Load No.").grid(row=0, column=2, sticky="w", padx=(10, 0))
        self.route_menu = SearchSelect(top, values=[CHOOSE_ROUTE], width=170, command=lambda _: self._route_changed(),
                                       fg_color=BRAND, button_color=BRAND_HOVER, button_hover_color=BRAND_HOVER)
        self.route_menu.grid(row=1, column=0, sticky="w")
        self.sr_menu = SearchSelect(top, values=[NO_SR], width=160, fg_color=BRAND, button_color=BRAND_HOVER,
                                    button_hover_color=BRAND_HOVER)
        self.sr_menu.grid(row=1, column=1, sticky="w", padx=(10, 0))
        self.load_no = ctk.CTkLabel(top, text="", font=ctk.CTkFont(size=15, weight="bold"), text_color=BRAND)
        self.load_no.grid(row=1, column=2, sticky="w", padx=(10, 0))
        self.kind_label = ctk.CTkLabel(form, text="", anchor="w", justify="left", wraplength=470,
                                       font=ctk.CTkFont(weight="bold"))
        self.kind_label.grid(row=1, column=0, sticky="ew", padx=14)

        bar = ctk.CTkFrame(form, fg_color="transparent")
        bar.grid(row=2, column=0, sticky="ew", padx=14, pady=(8, 0))
        bar.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(bar, text="Product (name or ID)").grid(row=0, column=0, sticky="w")
        self.qty_lbl = ctk.CTkLabel(bar, text="Qty (kg)")
        self.qty_lbl.grid(row=0, column=1, sticky="w", padx=(8, 0))
        self.product_entry = AutoCompleteEntry(bar, get_items=self._product_items, on_select=self._product_chosen,
                                               placeholder_text="Type to search products…")
        self.product_entry.grid(row=1, column=0, sticky="ew")
        self.qty_entry = add_input_rule(ctk.CTkEntry(bar, width=100, placeholder_text="0.000"), "kg")
        self.qty_entry.grid(row=1, column=1, padx=(8, 0))
        self.qty_entry.bind("<Return>", lambda e: self._add_line())
        ctk.CTkButton(bar, text="Add  ↵", width=70, fg_color=BRAND, hover_color=BRAND_HOVER,
                      command=self._add_line).grid(row=1, column=2, padx=(8, 0))
        self.avail = ctk.CTkLabel(form, text="", text_color="gray", anchor="w")
        self.avail.grid(row=3, column=0, sticky="ew", padx=14)

        self.table = EditableTable(
            form, [("id", "ID", 70, "center"), ("name", "Product", 170, "w"), ("wh", "Warehouse", 108, "e"),
                   ("qty", "Load", 95, "e")],
            editable=["qty"], get_value=lambda iid, k: f'{self.lines[int(iid)]["quantity_kg"]:g}',
            on_edit=self._cell_edited, on_error=lambda m: messagebox.showwarning("Lorry Loading", m, parent=self))
        self.table.grid(row=4, column=0, sticky="nsew", padx=14, pady=(6, 0))
        self.table.tree.bind("<Delete>", lambda e: self._remove_line())

        foot = ctk.CTkFrame(form, fg_color="transparent")
        foot.grid(row=5, column=0, sticky="ew", padx=14, pady=(6, 12))
        foot.grid_columnconfigure(1, weight=1)
        ctk.CTkButton(foot, text="Remove", width=80, fg_color=DANGER, hover_color=DANGER_HOVER,
                      command=self._remove_line).grid(row=0, column=0)
        self.total_label = ctk.CTkLabel(foot, text="", font=ctk.CTkFont(size=15, weight="bold"), anchor="e")
        self.total_label.grid(row=0, column=1, sticky="e", padx=8)
        self.notes = ctk.CTkEntry(foot, placeholder_text="Notes (optional) — e.g. vehicle no., driver")
        self.notes.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        self.print_after = ctk.CTkCheckBox(foot, text="Print Storekeeper Loading Sheet after saving", fg_color=BRAND,
                                           hover_color=BRAND_HOVER, checkbox_width=18, checkbox_height=18)
        self.print_after.select()
        self.print_after.grid(row=2, column=0, columnspan=2, sticky="w", pady=(8, 0))
        btns = ctk.CTkFrame(foot, fg_color="transparent")
        btns.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        ctk.CTkButton(btns, text="Clear", width=80, fg_color="transparent", border_width=1,
                      text_color=("gray20", "gray80"), command=self._confirm_clear).pack(side="left")
        self.save_btn = ctk.CTkButton(btns, text="Save Load", height=38, fg_color=BRAND, hover_color=BRAND_HOVER,
                                      font=ctk.CTkFont(size=14, weight="bold"), command=self._save)
        self.save_btn.pack(side="right", fill="x", expand=True, padx=(10, 0))

        # ================= right: lorry stock / lorries / load history =================
        tabs = ctk.CTkTabview(self, segmented_button_selected_color=BRAND,
                              segmented_button_selected_hover_color=BRAND_HOVER)
        tabs.grid(row=1, column=1, sticky="nsew")
        self.tabs = tabs
        for name in ("Lorry Stock", "Lorries in Session", "Load History"):
            t = tabs.add(name)
            t.grid_columnconfigure(0, weight=1)
            t.grid_rowconfigure(1, weight=1)

        t = tabs.tab("Lorry Stock")
        self.stock_title = ctk.CTkLabel(t, text="Choose a route", anchor="w", font=section_font())
        self.stock_title.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self.lorry_table = Table(t, [("id", "ID", 70, "center"), ("name", "Product", 160, "w"),
                                     ("loaded", "Loaded", 105, "e"), ("sold", "Billed", 100, "e"),
                                     ("left", "In Lorry", 110, "e")])
        self.lorry_table.grid(row=1, column=0, sticky="nsew")
        self.lorry_total = ctk.CTkLabel(t, text="", anchor="e", text_color="gray")
        self.lorry_total.grid(row=2, column=0, sticky="ew", pady=(6, 0))

        t = tabs.tab("Lorries in Session")
        self.ses_label = ctk.CTkLabel(t, text="", anchor="w", font=section_font())
        self.ses_label.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self.trips_table = Table(t, [("route", "Route", 110, "w"), ("sr", "SR", 90, "w"),
                                     ("st", "Status", 70, "center"), ("loads", "Loads", 50, "center"),
                                     ("loaded", "Loaded", 120, "e"), ("sold", "Billed", 120, "e"),
                                     ("left", "In Lorry", 120, "e")])
        self.trips_table.grid(row=1, column=0, sticky="nsew")
        self.trips_table.tree.bind("<Double-1>", lambda e: self._pick_trip())
        ctk.CTkLabel(t, text="Double-click a lorry to see its stock.", text_color="gray", anchor="w").grid(
            row=2, column=0, sticky="ew", pady=(6, 0))

        t = tabs.tab("Load History")
        ctk.CTkLabel(t, text="Loads in this session", anchor="w", font=section_font()).grid(row=0, column=0,
                                                                                           sticky="ew", pady=(0, 6))
        self.loads_table = Table(t, [("no", "Load No.", 92, "center"), ("type", "Type", 70, "center"),
                                     ("route", "Route", 100, "w"), ("sr", "SR", 80, "w"),
                                     ("kg", "Quantity", 130, "e"), ("at", "Saved", 115, "center")])
        self.loads_table.grid(row=1, column=0, sticky="nsew")
        self.loads_table.tree.bind("<Double-1>", lambda e: self._print_selected())
        ctk.CTkButton(t, text="Print Loading Sheet", width=170, fg_color=BRAND, hover_color=BRAND_HOVER,
                      command=self._print_selected).grid(row=2, column=0, sticky="e", pady=(6, 0))

        self._render()

    # ------------------------------------------------------------------ #
    def on_show(self):
        self.reload_sources()
        self._refresh_right()
        self._refresh_gate()

    # ---- Month-End gate (new calendar month, previous Month-End not done) ----
    def _gate_message(self):
        import month_end
        try:
            month_end.lorry_gate()
        except db.ValidationError as e:
            return str(e)
        return None

    def _refresh_gate(self):
        msg = self._gate_message()
        if msg:
            self.gate_lbl.configure(text="⛔ " + msg)
            self.gate_btn.pack(side="right")
            self.gate_lbl.pack(side="right", padx=10)
        else:
            self.gate_lbl.pack_forget()
            self.gate_btn.pack_forget()
        return msg

    def _go_month_end(self):
        app = self.winfo_toplevel()
        if hasattr(app, "show"):
            app.show("Month-End")

    def reload_sources(self):
        routes = db.get_routes()
        self._routes = {r["name"]: r["id"] for r in routes}
        self._route_by_id = {r["id"]: r for r in routes}
        cur = self.route_menu.get()
        self.route_menu.configure(values=[CHOOSE_ROUTE] + list(self._routes))
        self.route_menu.set(cur if cur in self._routes else CHOOSE_ROUTE)
        reps = db.get_sales_reps()
        self._srs = {r["name"]: r["id"] for r in reps if r["active"]}
        self._sr_name = {r["id"]: r["name"] for r in reps}
        cur = self.sr_menu.get()
        self.sr_menu.configure(values=[NO_SR] + list(self._srs))
        self.sr_menu.set(cur if cur in self._srs else NO_SR)
        self._products = {p["product_id"]: p for p in db.get_products()}
        self._stock = {s["product_id"]: s["quantity_kg"] for s in db.get_stock()}
        self.lines = [l for l in self.lines if l["product_id"] in self._products]
        self.load_no.configure(text=db.preview_load_no())
        self._render()
        self._route_changed(keep_sr=True)

    def _route(self):
        return self._routes.get(self.route_menu.get())

    def _trip(self, rid):
        return next((t for t in db.get_route_trips() if t["route_id"] == rid), None) if rid else None

    def _route_changed(self, keep_sr=False):
        rid = self._route()
        ses = db.get_active_session()
        trip = self._trip(rid)
        self._closed = bool(trip and trip["status"] == "CLOSED")
        name = self.route_menu.get()
        if not ses:
            self.kind_label.configure(text="⚠ No active session — start one on the Session End screen.",
                                      text_color="#C62828")
        elif not rid:
            self.kind_label.configure(text="Choose the route whose lorry you are loading.", text_color="gray")
        elif self._closed:
            self.kind_label.configure(text=f"✗ {name} is already unloaded & closed in {ses['session_no']} — "
                                           "it can be loaded again in the next session.", text_color="#C62828")
        elif trip:
            self.kind_label.configure(text=f"＋ TOP-UP LOAD — the {name} lorry is already out "
                                           f"({db.fmt_unit_totals(trip['remaining_kg'] - trip.get('remaining_pkt', 0), trip.get('remaining_pkt', 0))} still in it)", text_color="#B26A00")
        else:
            self.kind_label.configure(text=f"● INITIAL LOAD for {name} in {ses['session_no']}", text_color="#2E7D32")
        if rid and not keep_sr:
            sr = (trip or {}).get("sr_id") or self._route_by_id.get(rid, {}).get("default_sr_id")
            sr_name = self._sr_name.get(sr)
            self.sr_menu.set(sr_name if sr_name in self._srs else NO_SR)
        gate = self._refresh_gate()
        if gate and ses:
            import month_end
            self.kind_label.configure(text=f"⛔ Blocked until Month-End for "
                                           f"{month_end.month_label(month_end.active_month())} is completed.",
                                      text_color="#C62828")
        self.save_btn.configure(state="disabled" if self._closed or not ses or gate else "normal")
        self._refresh_lorry_stock()

    def _refresh_lorry_stock(self):
        rid = self._route()
        if not rid:
            self.stock_title.configure(text="Choose a route to see its lorry stock")
            self.lorry_table.load([])
            self.lorry_total.configure(text="")
            return
        rows = db.lorry_stock(rid)
        self.stock_title.configure(text=f"{self.route_menu.get()} lorry — this session")
        um = db.get_unit_map()
        u = lambda r: um.get(r["product_id"], db.UNIT_KG)
        self.lorry_table.load([(r["product_id"], r["product"], qty(r["loaded"], u(r)), qty(r["sold"], u(r)),
                                qty(r["remaining"], u(r))) for r in rows])
        tot = lambda k: db.fmt_unit_totals(*db.split_unit_totals(rows, k, unit_of=u))
        self.lorry_total.configure(
            text=(f"Loaded {tot('loaded')} · billed {tot('sold')} · in lorry {tot('remaining')}") if rows
            else "Not loaded yet")

    def _refresh_right(self):
        ses = db.get_active_session()
        trips = db.get_route_trips()
        self.ses_label.configure(text=f"{ses['session_no']} — {len(trips)} lorry trip(s)" if ses else "No active session")
        self.trips_table.load(
            [(t["route"], t["sr"] or "—", "Out" if t["status"] == "LOADED" else "Closed", t["loads"],
              db.fmt_unit_totals(t["loaded_kg"] - t.get("loaded_pkt", 0), t.get("loaded_pkt", 0)),
              db.fmt_unit_totals(t["sold_kg"] - t.get("sold_pkt", 0), t.get("sold_pkt", 0)),
              db.fmt_unit_totals(t["remaining_kg"] - t.get("remaining_pkt", 0), t.get("remaining_pkt", 0))
              if t["status"] == "LOADED" else "0.000 kg")
             for t in trips], iid_key=lambda n: str(trips[n]["route_id"]),
            tag_fn=lambda n: None if trips[n]["status"] == "LOADED" else "muted")
        self.trips_table.tree.tag_configure("muted", foreground="gray")
        loads = db.get_lorry_loads("ACTIVE")
        self.loads_table.load([(l["load_no"], LOAD_TYPE[l["load_type"]], l["route"], l["sr"] or "—",
                                db.fmt_unit_totals(l["total_kg"] - l.get("total_pkt", 0), l.get("total_pkt", 0)),
                                l["created_at"][:16]) for l in loads],
                              iid_key=lambda n: str(loads[n]["id"]))
        self._refresh_lorry_stock()

    def _pick_trip(self):
        rid = self.trips_table.selected()
        if rid:
            name = next((n for n, i in self._routes.items() if str(i) == rid), None)
            if name:
                self.route_menu.set(name)
                self._route_changed()
                self.tabs.set("Lorry Stock")

    # ---- lines ----
    def _product_items(self):
        return [(pid, f'{pid}   {p["name"]}   — {qty(self._wh(pid), p.get("unit_type"))} in warehouse',
                 f'{pid} {p["name"]} {p["category"]}') for pid, p in self._products.items()]

    def _wh(self, pid, exclude=None):
        used = sum(l["quantity_kg"] for i, l in enumerate(self.lines) if l["product_id"] == pid and i != exclude)
        return round(self._stock.get(pid, 0.0) - used, 3)

    def _product_chosen(self, key):
        left = self._wh(key)
        unit = self._products[key].get("unit_type")
        apply_unit(unit, self.qty_lbl, "Qty", qty_entry=self.qty_entry)
        self.avail.configure(text=f'{self._products[key]["name"]}: {qty(left, unit)} in the Main Warehouse',
                             text_color="#C62828" if left <= 0 else "gray")
        self.qty_entry.focus_set()

    def _unit(self, pid):
        return self._products.get(pid, {}).get("unit_type") or db.UNIT_KG

    def _check(self, pid, q, exclude=None):
        unit = self._unit(pid)
        q = db.check_qty(q, unit)                      # whole packets for Packet items
        left = self._wh(pid, exclude)
        if q > left + 1e-9:
            raise db.ValidationError(f"Only {qty(max(left, 0), unit)} of {pid} {self._products[pid]['name']} "
                                     "is in the Main Warehouse.")
        return q

    def _add_line(self):
        pid = self.product_entry.selected_key
        try:
            if not pid or pid not in self._products:
                raise db.ValidationError("Pick a product from the suggestion list.")
            q = self._check(pid, read_qty(self.qty_entry, self._unit(pid)))
        except db.ValidationError as e:
            messagebox.showwarning("Lorry Loading", str(e), parent=self)
            return
        same = next((i for i, l in enumerate(self.lines) if l["product_id"] == pid), None)
        if same is not None:
            self.lines[same]["quantity_kg"] = round(self.lines[same]["quantity_kg"] + q, 3)
        else:
            self.lines.append({"product_id": pid, "name": self._products[pid]["name"], "quantity_kg": q,
                               "unit_type": self._unit(pid)})
        self._render()
        self.product_entry.clear()
        self.qty_entry.delete(0, "end")
        self.avail.configure(text="")
        self.product_entry.focus_set()

    def _cell_edited(self, iid, key, text):
        i = int(iid)
        q = self._check(self.lines[i]["product_id"], text, exclude=i)
        self.lines[i]["quantity_kg"] = q
        self._render()

    def _remove_line(self):
        sel = self.table.selected()
        if sel is None:
            messagebox.showinfo("Remove", "Select a line first.", parent=self)
            return
        del self.lines[int(sel)]
        self._render()

    def _render(self):
        self.table.load([(l["product_id"], l["name"], qty(self._stock.get(l["product_id"], 0), self._unit(l["product_id"])),
                          qty(l["quantity_kg"], self._unit(l["product_id"]))) for l in self.lines], iid_key=lambda n: n)
        totals = db.fmt_unit_totals(*db.split_unit_totals(self.lines, "quantity_kg",
                                                          unit_of=lambda l: self._unit(l["product_id"])))
        self.total_label.configure(text=f"{len(self.lines)} product(s) · {totals}" if self.lines else "No products yet")

    def unsaved_message(self):
        return f"A lorry load with {len(self.lines)} product(s) has not been saved yet" if self.lines else None

    def _confirm_clear(self):
        if not self.lines or messagebox.askyesno("Clear", "Discard this load?", parent=self):
            self._clear()

    def _clear(self):
        self.lines = []
        self.notes.delete(0, "end")
        self.product_entry.clear()
        self.qty_entry.delete(0, "end")
        self.avail.configure(text="")
        self._render()

    # ---- save / print ----
    def _save(self):
        rid = self._route()
        if not rid:
            messagebox.showwarning("Lorry Loading", "Choose the route first.", parent=self)
            return
        if not self.lines:
            messagebox.showwarning("Lorry Loading", "Add at least one product.", parent=self)
            return
        trip = self._trip(rid)
        kind = "Top-Up Load" if trip else "Initial Load"
        sr = self.sr_menu.get()
        total = db.fmt_unit_totals(*db.split_unit_totals(self.lines, "quantity_kg",
                                                         unit_of=lambda l: self._unit(l["product_id"])))
        if not messagebox.askyesno(
                "Lorry Loading", f"Save {kind} for {self.route_menu.get()}?\nSales rep: {sr if sr != NO_SR else 'not set'}"
                                 f"\n\n{len(self.lines)} product(s), {total}\n\n"
                                 "These quantities will be deducted from the Main Warehouse and added to the lorry stock.",
                parent=self):
            return
        try:
            res = db.save_lorry_load(rid, self.lines, self._srs.get(sr), self.notes.get())
        except db.ValidationError as e:
            messagebox.showwarning("Lorry Loading", str(e), parent=self)
            return
        self._clear()
        self.reload_sources()
        self._refresh_right()
        if self.on_stock_changed:
            self.on_stock_changed()
        if self.print_after.get():
            run_pdf(self, lambda: pr.build_lorry_load_pdf(res["id"]))
        else:
            messagebox.showinfo("Lorry Loading", f"{res['load_no']} saved ({LOAD_TYPE[res['load_type']]} load) ✓",
                                parent=self)

    def _print_selected(self):
        lid = self.loads_table.selected()
        if not lid:
            messagebox.showinfo("Print", "Select a load first.", parent=self)
            return
        run_pdf(self, lambda: pr.build_lorry_load_pdf(int(lid)))
