"""Inward Stock (Purchases).

Keyboard flow for fast entry:
  type product name -> Enter (picks suggestion) -> qty -> Enter -> cost -> Enter (adds line)
  and the cursor jumps back to the product box for the next item.
Saving the invoice adds every quantity to Main Stock in one transaction.
"""

from datetime import date
from tkinter import messagebox
import customtkinter as ctk

import database as db
from ui_common import (Table, EditableTable, AutoCompleteEntry, title_font, section_font, money, kg, qty, apply_unit, read_qty,
                       BRAND, BRAND_HOVER, DANGER, DANGER_HOVER, add_input_rule, show_invalid)


class InwardView(ctk.CTkFrame):
    def __init__(self, master, on_stock_changed=None):
        super().__init__(master, fg_color="transparent")
        self.on_stock_changed = on_stock_changed
        self.lines = []          # list of dicts: product_id, name, quantity_kg, unit_cost
        self.supplier_id = None
        self.current_product = None
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        ctk.CTkLabel(head, text="Inward Stock", font=title_font()).pack(side="left")
        self.mode = ctk.CTkSegmentedButton(head, values=["New Invoice", "History"], command=self._switch,
                                           selected_color=BRAND, selected_hover_color=BRAND_HOVER)
        self.mode.pack(side="right")

        self.new_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.hist_frame = ctk.CTkFrame(self, fg_color="transparent")
        for f in (self.new_frame, self.hist_frame):
            f.grid(row=1, column=0, sticky="nsew")
        self._build_new(self.new_frame)
        self._build_history(self.hist_frame)
        self.mode.set("New Invoice")
        self._switch("New Invoice")
        self.initialise()

    # ================================================================== #
    # New invoice
    # ================================================================== #
    def _build_new(self, f):
        f.grid_columnconfigure(0, weight=1)
        f.grid_rowconfigure(2, weight=1)

        # ---- invoice header ----
        hdr = ctk.CTkFrame(f)
        hdr.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        for c in range(4):
            hdr.grid_columnconfigure(c, weight=1 if c == 0 else 0)

        ctk.CTkLabel(hdr, text="Supplier *").grid(row=0, column=0, sticky="w", padx=(14, 6), pady=(10, 0))
        ctk.CTkLabel(hdr, text="Date (YYYY-MM-DD)").grid(row=0, column=1, sticky="w", padx=6, pady=(10, 0))
        ctk.CTkLabel(hdr, text="Supplier Invoice No.").grid(row=0, column=2, sticky="w", padx=6, pady=(10, 0))
        ctk.CTkLabel(hdr, text="GRN No.").grid(row=0, column=3, sticky="w", padx=(6, 14), pady=(10, 0))

        self.supplier_entry = AutoCompleteEntry(
            hdr, get_items=self._supplier_items, on_select=self._supplier_chosen,
            placeholder_text="Type to search suppliers…")
        self.supplier_entry.grid(row=1, column=0, sticky="ew", padx=(14, 6), pady=(0, 12))
        self.date_entry = add_input_rule(ctk.CTkEntry(hdr, width=140), "date", required=True)
        self.date_entry.grid(row=1, column=1, padx=6, pady=(0, 12))
        self.sup_inv_entry = ctk.CTkEntry(hdr, width=160, placeholder_text="optional")
        self.sup_inv_entry.grid(row=1, column=2, padx=6, pady=(0, 12))
        self.grn_label = ctk.CTkLabel(hdr, text="", width=110, anchor="w",
                                      font=ctk.CTkFont(size=16, weight="bold"), text_color=BRAND)
        self.grn_label.grid(row=1, column=3, padx=(6, 14), pady=(0, 12))

        # ---- item entry bar ----
        bar = ctk.CTkFrame(f)
        bar.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        bar.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(bar, text="Product (type name or ID)").grid(row=0, column=0, sticky="w", padx=(14, 6), pady=(10, 0))
        self.qty_lbl = ctk.CTkLabel(bar, text="Paid Qty (kg)")
        self.qty_lbl.grid(row=0, column=1, sticky="w", padx=6, pady=(10, 0))
        self.free_lbl = ctk.CTkLabel(bar, text="Free Qty (kg)")
        self.free_lbl.grid(row=0, column=2, sticky="w", padx=6, pady=(10, 0))
        ctk.CTkLabel(bar, text="Total Stock Added").grid(row=0, column=3, sticky="w", padx=6, pady=(10, 0))
        self.cost_lbl = ctk.CTkLabel(bar, text="Unit Cost (Rs./kg)")
        self.cost_lbl.grid(row=0, column=4, sticky="w", padx=6, pady=(10, 0))
        ctk.CTkLabel(bar, text="Line Total (Paid × Cost)").grid(row=0, column=5, sticky="w", padx=6, pady=(10, 0))

        self.product_entry = AutoCompleteEntry(
            bar, get_items=self._product_items, on_select=self._product_chosen,
            placeholder_text="e.g. chi bre  →  Chicken Breast")
        self.product_entry.grid(row=1, column=0, sticky="ew", padx=(14, 6), pady=(0, 12))
        self.qty_entry = add_input_rule(ctk.CTkEntry(bar, width=110, placeholder_text="0.000"), "kg")
        self.qty_entry.grid(row=1, column=1, padx=6, pady=(0, 12))
        self.free_entry = add_input_rule(ctk.CTkEntry(bar, width=100, placeholder_text="0"), "kg")
        self.free_entry.grid(row=1, column=2, padx=6, pady=(0, 12))
        self.added_label = ctk.CTkLabel(bar, text="—", width=120, anchor="e", text_color=("#2E7D32", "#81C784"),
                                        font=ctk.CTkFont(weight="bold"))
        self.added_label.grid(row=1, column=3, padx=6, pady=(0, 12))
        self.cost_entry = add_input_rule(ctk.CTkEntry(bar, width=120, placeholder_text="0.00"), "money")
        self.cost_entry.grid(row=1, column=4, padx=6, pady=(0, 12))
        self.line_total_label = ctk.CTkLabel(bar, text="0.00", width=110, anchor="e",
                                             font=ctk.CTkFont(weight="bold"))
        self.line_total_label.grid(row=1, column=5, padx=6, pady=(0, 12))
        ctk.CTkButton(bar, text="Add  ↵", width=90, fg_color=BRAND, hover_color=BRAND_HOVER,
                      command=self._add_line).grid(row=1, column=6, padx=(6, 14), pady=(0, 12))

        self.qty_entry.bind("<Return>", lambda e: (self.free_entry.focus_set(), self.free_entry.select_range(0, "end")))
        self.free_entry.bind("<Return>", lambda e: (self.cost_entry.focus_set(), self.cost_entry.select_range(0, "end")))
        self.cost_entry.bind("<Return>", lambda e: self._add_line())
        for w in (self.qty_entry, self.free_entry, self.cost_entry):
            w.bind("<KeyRelease>", lambda e: self._update_line_total(), add="+")

        # ---- lines table (Paid / Free / Unit Cost editable in place) ----
        self.table = EditableTable(f, [
            ("no", "#", 40, "center"),
            ("id", "Product ID", 90, "center"),
            ("name", "Product", 210, "w"),
            ("qty", "Paid Qty", 105, "e"),
            ("free", "Free Qty", 95, "e"),
            ("added", "Total Stock Added", 130, "e"),
            ("cost", "Unit Cost", 125, "e"),
            ("total", "Line Total", 120, "e"),
        ], editable=["qty", "free", "cost"], get_value=self._cell_value, on_edit=self._cell_edited,
            on_error=lambda m: messagebox.showwarning("Edit Item", m, parent=self))
        self.table.grid(row=2, column=0, sticky="nsew")
        self.table.tree.bind("<Delete>", lambda e: self._remove_line())

        # ---- footer ----
        foot = ctk.CTkFrame(f, fg_color="transparent")
        foot.grid(row=3, column=0, sticky="ew", pady=(10, 0))
        foot.grid_columnconfigure(1, weight=1)
        ctk.CTkButton(foot, text="Remove Selected Item", fg_color=DANGER, hover_color=DANGER_HOVER,
                      command=self._remove_line).grid(row=0, column=0, sticky="w")
        self.notes_entry = ctk.CTkEntry(foot, placeholder_text="Notes (optional)")
        self.notes_entry.grid(row=0, column=1, sticky="ew", padx=12)
        self.summary_label = ctk.CTkLabel(foot, text="", font=ctk.CTkFont(size=18, weight="bold"))
        self.summary_label.grid(row=0, column=2, padx=12)
        ctk.CTkButton(foot, text="Clear", width=80, fg_color="transparent", border_width=1,
                      text_color=("gray20", "gray80"), command=self._confirm_clear).grid(row=0, column=3, padx=(0, 8))
        ctk.CTkButton(foot, text="Save Invoice", width=150, height=36, fg_color=BRAND, hover_color=BRAND_HOVER,
                      font=ctk.CTkFont(size=14, weight="bold"), command=self._save).grid(row=0, column=4)

    # ---- data sources for autocomplete ----
    def _supplier_items(self):
        return [(s["id"], f'{s["name"]}   ({s["supplier_code"]})',
                 f'{s["name"]} {s["supplier_code"]} {s["phone"]}') for s in self._suppliers]

    def _product_items(self):
        return [(p["product_id"], f'{p["product_id"]}   {p["name"]}   — {p["category"]}',
                 f'{p["product_id"]} {p["name"]} {p["category"]}') for p in self._products.values()]

    def _supplier_chosen(self, key):
        self.supplier_id = key
        self.product_entry.focus_set()

    def _product_chosen(self, key):
        self.current_product = key
        p = self._products[key]
        self.cost_entry.delete(0, "end")
        self.cost_entry.insert(0, f'{p["buying_price"]:.2f}')   # default: registered buying price
        self.qty_entry.delete(0, "end")
        self.free_entry.delete(0, "end")
        apply_unit(p.get("unit_type"), self.qty_lbl, "Paid Qty", [(self.cost_lbl, "Unit Cost")], self.qty_entry)
        apply_unit(p.get("unit_type"), self.free_lbl, "Free Qty", qty_entry=self.free_entry)
        self.qty_entry.focus_set()
        self._update_line_total()

    def on_prices_changed(self, changes):
        """Live default-price sync: a Product Registry buying price changed. The price pre-filled on this
        screen (and on unsaved lines that still carry the old default) follows it; typed overrides stay."""
        self.reload_sources()
        cur = getattr(self, "current_product", None)
        if cur in changes and self.product_entry.selected_key == cur:
            c = changes[cur]
            if self.cost_entry.get().strip() in ("", f'{c["old_buying"]:.2f}'):
                self.cost_entry.delete(0, "end")
                self.cost_entry.insert(0, f'{c["new_buying"]:.2f}')
                self._update_line_total()
        moved = False
        for l in self.lines:
            c = changes.get(l["product_id"])
            if c and l.get("_default") is not None and abs(l["unit_cost"] - c["old_buying"]) < 0.005:
                l["unit_cost"] = l["_default"] = c["new_buying"]
                moved = True
        if moved:
            self._render_lines()

    def reload_sources(self):
        self._suppliers = db.get_suppliers()
        self._products = {p["product_id"]: p for p in db.get_products()}
        # a supplier/product picked earlier might have been deleted meanwhile
        if self.supplier_id and self.supplier_id not in {s["id"] for s in self._suppliers}:
            self.supplier_entry.clear()
            self.supplier_id = None
        self.grn_label.configure(text=db.preview_grn_no())

    def on_show(self):
        self.reload_sources()
        self.refresh_history()
        if self.mode.get() == "New Invoice":
            self.after(50, (self.product_entry if self.supplier_id else self.supplier_entry).focus_set)

    # ---- lines ----
    def _parse(self, entry, label):
        try:
            return float(entry.get())
        except ValueError:
            raise db.ValidationError(f"{label} must be a number.")

    def _num0(self, entry):
        t = entry.get().replace(",", "").strip()
        return float(t) if t else 0.0

    def _update_line_total(self):
        pid = self.product_entry.selected_key
        unit = (self._products.get(pid) or {}).get("unit_type") if pid else None
        try:
            paid, free = self._num0(self.qty_entry), self._num0(self.free_entry)
            self.added_label.configure(text=qty(paid + free, unit) if pid and (paid or free) else "—")
        except ValueError:
            self.added_label.configure(text="—")
        try:
            t = self._num0(self.qty_entry) * float(self.cost_entry.get())   # free qty adds Rs. 0.00
            self.line_total_label.configure(text=money(t))
        except ValueError:
            self.line_total_label.configure(text="0.00")

    def _add_line(self):
        try:
            pid = self.product_entry.selected_key
            if not pid or pid not in self._products:
                raise db.ValidationError("Pick a product from the suggestion list.")
            unit = self._products[pid].get("unit_type") or db.UNIT_KG
            # Paid Qty (billed) and Free Qty (bonus): whole packets for Packet items, kg otherwise
            paid = db.check_qty(self.qty_entry.get().strip() or "0", unit, allow_zero=True)
            free = db.check_qty(self.free_entry.get().strip() or "0", unit, allow_zero=True)
            if paid + free <= 0:
                raise db.ValidationError("Enter the Paid Qty (and any Free Qty).", "qty")
            cost = round(self._parse(self.cost_entry, "Unit cost"), 2)
            if cost < 0:
                raise db.ValidationError("Unit cost cannot be negative.")
        except db.ValidationError as e:
            messagebox.showwarning("Add Item", str(e), parent=self)
            if getattr(e, "field", None) == "qty":
                self.qty_entry.focus_set()
                self.qty_entry.select_range(0, "end")
            return
        # same product at the same cost -> merge into one line
        for line in self.lines:
            if line["product_id"] == pid and line["unit_cost"] == cost:
                line["quantity_kg"] = round(line["quantity_kg"] + paid, 3)
                line["free_qty"] = round(line.get("free_qty", 0) + free, 3)
                break
        else:
            line = {"product_id": pid, "name": self._products[pid]["name"], "quantity_kg": paid, "free_qty": free,
                    "unit_cost": cost, "unit_type": unit}
            if abs(cost - self._products[pid]["buying_price"]) < 0.005:
                line["_default"] = cost          # pre-filled registry price, not overridden
            self.lines.append(line)
        self._render_lines()
        self.product_entry.clear()
        self.qty_entry.delete(0, "end")
        self.free_entry.delete(0, "end")
        self.cost_entry.delete(0, "end")
        self.line_total_label.configure(text="0.00")
        self.added_label.configure(text="—")
        self.product_entry.focus_set()

    # ---- in-place editing of Paid / Free / Unit Cost ----
    def _cell_value(self, iid, key):
        l = self.lines[int(iid)]
        if key == "cost":
            return f'{l["unit_cost"]:.2f}'
        v = l["quantity_kg"] if key == "qty" else l.get("free_qty", 0)
        return f"{round(v):d}" if db.is_packet(l.get("unit_type")) else f"{v:g}"

    def _cell_edited(self, iid, key, text):
        l = self.lines[int(iid)]
        if key == "cost":
            c = round(self._parse_text(text, "Unit cost"), 2)
            if c < 0:
                raise db.ValidationError("Unit cost cannot be negative.")
            l["unit_cost"] = c
            l.pop("_default", None)
        else:
            v = db.check_qty(text.strip() or "0", l.get("unit_type"), allow_zero=True)
            paid = v if key == "qty" else l["quantity_kg"]
            free = v if key == "free" else l.get("free_qty", 0)
            if paid + free <= 0:
                raise db.ValidationError("Paid Qty + Free Qty must be greater than 0.")
            l["quantity_kg"], l["free_qty"] = paid, free
        self._render_lines()

    def _parse_text(self, text, label):
        try:
            return float(str(text).replace(",", ""))
        except ValueError:
            raise db.ValidationError(f"{label} must be a number.")

    def _remove_line(self):
        sel = self.table.selected()
        if sel is None:
            messagebox.showinfo("Remove", "Select an item in the list first.", parent=self)
            return
        del self.lines[int(sel)]
        self._render_lines()

    def _render_lines(self):
        rows = []
        for i, l in enumerate(self.lines):
            u, free = l.get("unit_type"), l.get("free_qty", 0)
            rows.append((i + 1, l["product_id"], l["name"], qty(l["quantity_kg"], u),
                         qty(free, u) if free else "—", qty(l["quantity_kg"] + free, u),
                         f'{money(l["unit_cost"])} {db.price_unit(u)}', money(l["quantity_kg"] * l["unit_cost"])))
        self.table.load(rows, iid_key=lambda i: i, tag_fn=lambda i: "free" if self.lines[i].get("free_qty") else None)
        self.table.tree.tag_configure("free", foreground="#2E7D32")
        totals = self._totals_text()
        total = sum(round(l["quantity_kg"] * l["unit_cost"], 2) for l in self.lines)
        self.summary_label.configure(
            text=f"{len(self.lines)} item(s)  ·  {totals}  ·  Rs. {money(total)}" if self.lines else "")

    def _totals_text(self):
        """'Paid 15.500 kg · 10 pkt + Free 1 pkt' — kg and packets kept apart."""
        paid = db.fmt_unit_totals(*db.split_unit_totals(self.lines, "quantity_kg", "unit_type"))
        fk, fp = db.split_unit_totals([dict(l, free_qty=l.get("free_qty", 0)) for l in self.lines], "free_qty",
                                      "unit_type")
        return f"Paid {paid}" + (f"  +  Free {db.fmt_unit_totals(fk, fp)}" if fk or fp else "")

    # ---- save / clear ----
    def clear_invoice(self):
        self.lines = []
        self._render_lines()
        self.supplier_entry.clear()
        self.supplier_id = None
        self.product_entry.clear()
        for e in (self.qty_entry, self.free_entry, self.cost_entry, self.sup_inv_entry, self.notes_entry,
                  self.date_entry):
            e.delete(0, "end")
        self.added_label.configure(text="—")
        self.date_entry.insert(0, date.today().isoformat())
        self.line_total_label.configure(text="0.00")
        self.grn_label.configure(text=db.preview_grn_no())
        self.supplier_entry.focus_set()

    def _confirm_clear(self):
        if not self.lines or messagebox.askyesno("Clear", "Discard this invoice?", parent=self):
            self.clear_invoice()

    def _save(self):
        sid = self.supplier_entry.selected_key
        if not sid:
            messagebox.showwarning("Save Invoice", "Pick a supplier from the suggestion list.", parent=self)
            self.supplier_entry.focus_set()
            return
        if not self.lines:
            messagebox.showwarning("Save Invoice", "Add at least one item.", parent=self)
            return
        total = sum(round(l["quantity_kg"] * l["unit_cost"], 2) for l in self.lines)
        totals = self._totals_text()
        free_note = ("\nFree issues are added to stock at Rs. 0.00 — the supplier is owed for the Paid Qty only."
                     if any(l.get("free_qty") for l in self.lines) else "")
        if not messagebox.askyesno(
                "Save Invoice",
                f"Save inward invoice from {self.supplier_entry.get().split('   (')[0]}?\n\n"
                f"{len(self.lines)} item(s), {totals}\nSupplier invoice total: Rs. {money(total)}{free_note}\n\n"
                "Paid + Free quantities will be added to Main Stock.", parent=self):
            return
        try:
            grn = db.save_purchase_invoice(sid, self.date_entry.get().strip(), self.lines,
                                           self.sup_inv_entry.get(), self.notes_entry.get())
        except db.ValidationError as e:
            show_invalid(self, "Save Invoice", e, {"date": self.date_entry})
            return
        messagebox.showinfo("Saved", f"Invoice saved as {grn}.\nMain Stock updated.", parent=self)
        self.clear_invoice()
        self.refresh_history()
        if self.on_stock_changed:
            self.on_stock_changed()

    # ================================================================== #
    # History
    # ================================================================== #
    def _build_history(self, f):
        f.grid_columnconfigure(0, weight=1)
        f.grid_rowconfigure(1, weight=3)
        f.grid_rowconfigure(2, weight=2)
        self.hist_search = ctk.CTkEntry(f, placeholder_text="Search GRN, supplier, invoice no…", width=300)
        self.hist_search.grid(row=0, column=0, sticky="w", pady=(0, 10))
        self.hist_search.bind("<KeyRelease>", lambda e: self.refresh_history())

        self.hist_table = Table(f, [
            ("grn", "GRN No.", 110, "center"),
            ("date", "Date", 105, "center"),
            ("sup", "Supplier", 300, "w"),
            ("sinv", "Supplier Inv. No.", 140, "w"),
            ("items", "Items", 65, "center"),
            ("free", "Free Issues", 120, "e"),
            ("total", "Total (Rs.)", 130, "e"),
        ])
        self.hist_table.grid(row=1, column=0, sticky="nsew", pady=(0, 12))
        self.hist_table.tree.bind("<<TreeviewSelect>>", self._show_invoice_items)

        right = ctk.CTkFrame(f, fg_color="transparent")
        right.grid(row=2, column=0, sticky="nsew")
        right.grid_rowconfigure(1, weight=1)
        right.grid_columnconfigure(0, weight=1)
        self.detail_title = ctk.CTkLabel(right, text="Select an invoice", font=section_font(), anchor="w")
        self.detail_title.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self.detail_table = Table(right, [
            ("id", "Product ID", 100, "center"),
            ("name", "Product", 300, "w"),
            ("qty", "Paid Qty", 110, "e"),
            ("free", "Free Qty", 100, "e"),
            ("recv", "Total Received", 120, "e"),
            ("cost", "Buying Price", 130, "e"),
            ("total", "Purchase Cost (Rs.)", 140, "e"),
        ])
        self.detail_table.grid(row=1, column=0, sticky="nsew")

    def refresh_history(self):
        invs = db.get_purchase_invoices(self.hist_search.get().strip())
        self._invoices = {str(i["id"]): i for i in invs}
        ids = [str(i["id"]) for i in invs]
        rows = [(i["grn_no"], i["invoice_date"], i["supplier"], i["supplier_invoice_no"],
                 i["item_count"], db.fmt_unit_totals(i["free_kg"], i["free_pkt"], zero="—"),
                 money(i["total_amount"])) for i in invs]
        self.hist_table.load(rows, iid_key=lambda n: ids[n])
        self.detail_table.load([])
        self.detail_title.configure(text="Select an invoice")

    def _show_invoice_items(self, _event=None):
        iid = self.hist_table.selected()
        if not iid:
            return
        inv = self._invoices[iid]
        items = db.get_purchase_items(int(iid))
        self.detail_title.configure(text=f'{inv["grn_no"]} · {inv["supplier"]} · Rs. {money(inv["total_amount"])}')
        U = lambda it: it.get("unit_type_at_time")
        rows = [(it["product_id"], it["name"], qty(it["quantity_kg"], U(it)),
                 qty(it["free_qty"], U(it)) if it["free_qty"] else "—", qty(it["total_qty"], U(it)),
                 f'{money(it["unit_cost"])} {db.price_unit(U(it))}',
                 money(it["line_total"])) for it in items]
        fk, fp = db.split_unit_totals(items, "free_qty", "unit_type_at_time")
        if fk or fp:
            self.detail_title.configure(text=self.detail_title.cget("text") +
                                        f"  ·  incl. free issues {db.fmt_unit_totals(fk, fp)} (Rs. 0.00)")
        self.detail_table.load(rows, iid_key=lambda n: n)

    # ================================================================== #
    def unsaved_message(self):
        if self.lines:
            return f"An inward invoice with {len(self.lines)} item(s) has not been saved yet"
        return None

    def _switch(self, value):
        (self.new_frame if value == "New Invoice" else self.hist_frame).tkraise()
        self.supplier_entry.hide()
        self.product_entry.hide()
        if value == "History":
            self.refresh_history()

    def initialise(self):
        self.reload_sources()
        self.clear_invoice()
