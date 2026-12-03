"""Product Registry: register products with auto-generated IDs (PRD-001 … for the default registry), each with
its category and brand / supplier label (General, Nelna, Anthonies, Dinith Farm, CIC, Crisbo …). Name, category,
brand and prices can be edited at any time; the Product ID never changes."""

from tkinter import messagebox
import customtkinter as ctk

import database as db
from ui_common import (SearchSelect, Table, title_font, section_font, money, BRAND, BRAND_HOVER, DANGER, DANGER_HOVER,
                       add_input_rule, show_invalid)

ALL = "All Categories"


class ProductsView(ctk.CTkFrame):
    def __init__(self, master, on_changed=None):
        super().__init__(master, fg_color="transparent")
        self.on_changed = on_changed          # tells the app a product was added/changed/deleted
        self.editing_id = None
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        ctk.CTkLabel(self, text="Product Registry", font=title_font()).grid(
            row=0, column=0, sticky="w", pady=(0, 8))

        # ---- search / filter bar ----
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        self.search = ctk.CTkEntry(bar, placeholder_text="Search name or ID…", width=260)
        self.search.pack(side="left")
        self.search.bind("<KeyRelease>", lambda e: self.refresh_table())
        self.filter = SearchSelect(bar, values=[ALL], command=lambda _: self.refresh_table(),
                                        fg_color=BRAND, button_color=BRAND_HOVER, button_hover_color=BRAND_HOVER)
        self.filter.pack(side="left", padx=10)
        self.count_label = ctk.CTkLabel(bar, text="", text_color="gray")
        self.count_label.pack(side="right")
        ctk.CTkButton(bar, text="Price History", width=110, fg_color="transparent", border_width=1,
                      text_color=("gray20", "gray80"), command=self._price_history).pack(side="right", padx=10)

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.grid(row=2, column=0, sticky="nsew")
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(0, weight=1)

        # ---- table ----
        self.table = Table(body, [
            ("id", "Product ID", 85, "center"),
            ("name", "Product Name", 240, "w"),
            ("cat", "Category", 110, "w"),
            ("brand", "Brand / Supplier", 110, "w"),
            ("unit", "Unit", 60, "center"),
            ("buy", "Buying Price", 130, "e"),
            ("sell", "Selling Price", 130, "e"),
            ("margin", "Margin", 120, "e"),
            ("low", "Low Alert", 100, "e"),
        ])
        self.table.grid(row=0, column=0, sticky="nsew", padx=(0, 16))
        self.table.tree.bind("<<TreeviewSelect>>", self._on_select)

        # ---- form ----
        form = ctk.CTkScrollableFrame(body, width=300)
        form.grid(row=0, column=1, sticky="ns")   # scrolls when taller than the screen
        self.form_title = ctk.CTkLabel(form, text="Register Product", font=section_font())
        self.form_title.pack(anchor="w", padx=16, pady=(16, 10))

        ctk.CTkLabel(form, text="Category").pack(anchor="w", padx=16)
        self.category = SearchSelect(form, values=["—"], width=260, command=lambda _: self._category_changed(),
                                          fg_color=BRAND, button_color=BRAND_HOVER, button_hover_color=BRAND_HOVER)
        self.category.pack(padx=16, pady=(0, 8))

        ctk.CTkLabel(form, text="Product ID").pack(anchor="w", padx=16)
        self.id_label = ctk.CTkLabel(form, text="", font=ctk.CTkFont(size=18, weight="bold"), text_color=BRAND)
        self.id_label.pack(anchor="w", padx=16, pady=(0, 8))

        ctk.CTkLabel(form, text="Product Name").pack(anchor="w", padx=16)
        self.name = ctk.CTkEntry(form, width=260, placeholder_text="e.g. Chicken Breast")
        self.name.pack(padx=16, pady=(0, 8))

        ctk.CTkLabel(form, text="Brand / Supplier").pack(anchor="w", padx=16)
        self.brand = ctk.CTkComboBox(form, values=["General"], width=260)
        self.brand.set("General")
        self.brand.pack(padx=16, pady=(0, 8))

        ctk.CTkLabel(form, text="Unit of Measure").pack(anchor="w", padx=16)
        self.unit = ctk.CTkSegmentedButton(form, values=list(db.UNIT_TYPES), width=260,
                                           command=lambda _: self._unit_changed(),
                                           selected_color=BRAND, selected_hover_color=BRAND_HOVER)
        self.unit.set(db.UNIT_KG)
        self.unit.pack(padx=16, pady=(0, 2))
        self.unit_hint = ctk.CTkLabel(form, text="", text_color="gray", font=ctk.CTkFont(size=11))
        self.unit_hint.pack(anchor="w", padx=16, pady=(0, 6))

        self.buy_lbl = ctk.CTkLabel(form, text="Buying Price (Rs. per kg)")
        self.buy_lbl.pack(anchor="w", padx=16)
        self.buy = add_input_rule(ctk.CTkEntry(form, width=260, placeholder_text="0.00"), "money")
        self.buy.pack(padx=16, pady=(0, 8))

        self.sell_lbl = ctk.CTkLabel(form, text="Selling Price (Rs. per kg)")
        self.sell_lbl.pack(anchor="w", padx=16)
        self.sell = add_input_rule(ctk.CTkEntry(form, width=260, placeholder_text="0.00"), "money")
        self.sell.pack(padx=16, pady=(0, 4))

        self.margin_label = ctk.CTkLabel(form, text="", text_color="gray")
        self.margin_label.pack(anchor="w", padx=16, pady=(0, 4))

        self.low_lbl = ctk.CTkLabel(form, text="Low Stock Alert Level (kg)")
        self.low_lbl.pack(anchor="w", padx=16)
        self.low = add_input_rule(ctk.CTkEntry(form, width=260, placeholder_text="20.000"), "kg")
        self.low.pack(padx=16, pady=(0, 8))
        for w in (self.buy, self.sell):
            w.bind("<KeyRelease>", lambda e: self._update_margin())

        self.save_btn = ctk.CTkButton(form, text="Register Product", fg_color=BRAND,
                                      hover_color=BRAND_HOVER, command=self._save)
        self.save_btn.pack(fill="x", padx=16, pady=(4, 4))
        self.clear_btn = ctk.CTkButton(form, text="Clear / New", fg_color="transparent", border_width=1,
                                       text_color=("gray20", "gray80"), command=self.clear_form)
        self.clear_btn.pack(fill="x", padx=16, pady=4)
        self.delete_btn = ctk.CTkButton(form, text="Delete Product", fg_color=DANGER,
                                        hover_color=DANGER_HOVER, command=self._delete)
        self.delete_btn.pack(fill="x", padx=16, pady=(4, 16))

        self.reload_categories()

    # ------------------------------------------------------------------ #
    def reload_categories(self):
        """Called on start and whenever Settings changes the category list."""
        cats = db.get_categories()
        self._cat_by_name = {c["name"]: c["id"] for c in cats}
        names = list(self._cat_by_name.keys()) or ["—"]
        current = self.category.get()
        self.category.configure(values=names)
        self.category.set(current if current in self._cat_by_name else names[0])
        f_current = self.filter.get()
        self.filter.configure(values=[ALL] + list(self._cat_by_name.keys()))
        self.filter.set(f_current if f_current in self._cat_by_name else ALL)
        self._update_id_preview()
        self.refresh_table()

    def _load_brands(self):
        cur = self.brand.get()
        self.brand.configure(values=db.get_brands())
        self.brand.set(cur or "General")

    def refresh_table(self):
        cat_id = self._cat_by_name.get(self.filter.get())
        products = db.get_products(self.search.get().strip(), cat_id)
        rows = []
        for p in products:
            u = p.get("unit_type") or db.UNIT_KG
            badge = db.price_unit(u)                                   # Rs./kg  or  Rs./pkt
            rows.append((p["product_id"], p["name"], p["category"], p.get("brand") or "General", db.unit_abbr(u),
                         f'{money(p["buying_price"])}  {badge}', f'{money(p["selling_price"])}  {badge}',
                         f'{money(p["margin"])}  {badge}', db.fmt_qty(p["low_stock_kg"], u)))
        self._products = {p["product_id"]: p for p in products}
        self.table.load(rows)
        self.count_label.configure(text=f"{len(rows)} product(s)")
        self._load_brands()

    def _update_id_preview(self):
        if self.editing_id:
            self.id_label.configure(text=self.editing_id)
            return
        cat_id = self._cat_by_name.get(self.category.get())
        self.id_label.configure(text=(db.preview_product_id(cat_id) + "  (auto)") if cat_id else "—")

    def _update_margin(self):
        try:
            b, s = float(self.buy.get()), float(self.sell.get())
        except ValueError:
            self.margin_label.configure(text="", text_color="gray")
            return
        m = s - b
        pct = f" ({m / b * 100:.1f}%)" if b else ""
        self.margin_label.configure(text=f"Margin: Rs. {money(m)} / {db.unit_abbr(self.unit.get())}{pct}",
                                    text_color="#2E7D32" if m >= 0 else "#C62828")

    def _unit_changed(self):
        """Unit of Measure toggled: every per-unit label follows (Rs. per kg ↔ Rs. per pkt)."""
        u = self.unit.get()
        a = db.unit_abbr(u)
        self.buy_lbl.configure(text=f"Buying Price (Rs. per {a})")
        self.sell_lbl.configure(text=f"Selling Price (Rs. per {a})")
        self.low_lbl.configure(text=f"Low Stock Alert Level ({a})")
        self.unit_hint.configure(text="Quantities are whole egg counts (1, 2, 30 …)" if db.is_egg(u) else
                                 "Quantities are whole packet counts (1, 2, 5 …)" if db.is_packet(u)
                                 else "Quantities are weights in kg (e.g. 15.500)")
        self._update_margin()

    def _category_changed(self):
        """New product in a Spices category → Packet by default (still changeable)."""
        self._update_id_preview()
        if not self.editing_id and "spice" in self.category.get().lower():
            self.unit.set(db.UNIT_PACKET)
            self._unit_changed()

    def _set_entry(self, entry, value):
        entry.delete(0, "end")
        if value != "":
            entry.insert(0, value)

    def clear_form(self):
        self.editing_id = None
        self.table.tree.selection_remove(self.table.tree.selection())
        for e in (self.name, self.buy, self.sell):
            self._set_entry(e, "")
        self._set_entry(self.low, "20.000")
        self.brand.set("General")
        self.unit.set(db.UNIT_PACKET if "spice" in self.category.get().lower() else db.UNIT_KG)
        self._unit_changed()
        self.category.configure(state="normal")
        self.form_title.configure(text="Register Product")
        self.save_btn.configure(text="Register Product")
        self.margin_label.configure(text="")
        self._update_id_preview()
        self.name.focus_set()

    def _on_select(self, _event=None):
        pid = self.table.selected()
        if not pid:
            return
        p = self._products[pid]
        self.editing_id = pid
        self.category.set(p["category"])            # editable: the Product ID stays the same
        self.brand.set(p.get("brand") or "General")
        self._set_entry(self.name, p["name"])
        self._set_entry(self.buy, f'{p["buying_price"]:.2f}')
        self._set_entry(self.sell, f'{p["selling_price"]:.2f}')
        u = p.get("unit_type") or db.UNIT_KG
        self.unit.set(u)
        self._unit_changed()
        self._set_entry(self.low, f'{round(p["low_stock_kg"]):d}' if db.is_packet(u) else f'{p["low_stock_kg"]:.3f}')
        self.form_title.configure(text="Edit Product")
        self.save_btn.configure(text="Save Changes")
        self._update_id_preview()
        self._update_margin()

    def _save(self):
        unit = self.unit.get()
        if self.editing_id:
            old_unit = self._products[self.editing_id].get("unit_type") or db.UNIT_KG
            if old_unit != unit:
                warn = db.unit_change_warning(self.editing_id, unit)
                if not messagebox.askyesno(
                        "Change Unit of Measure",
                        f"Change {self.editing_id} from {old_unit} to {unit}?\n\n"
                        f"New entries will use {db.price_unit(unit)} and quantities in {db.unit_abbr(unit)}. "
                        "Saved invoices, bills and reports keep the unit they were saved with." +
                        (f"\n\n⚠ {warn}" if warn else ""), parent=self):
                    return
        try:
            if self.editing_id:
                db.update_product(self.editing_id, self.name.get(), self.buy.get(), self.sell.get(), self.low.get(),
                                  category_id=self._cat_by_name.get(self.category.get()), brand=self.brand.get(),
                                  unit_type=unit)
                msg = f"{self.editing_id} updated."
            else:
                cat_id = self._cat_by_name.get(self.category.get())
                if not cat_id:
                    raise db.ValidationError("Please add a category in Settings first.")
                new_id = db.add_product(self.name.get(), cat_id, self.buy.get(), self.sell.get(), self.low.get(),
                                        brand=self.brand.get(), unit_type=unit)
                msg = f"Registered as {new_id}."
        except db.ValidationError as e:
            show_invalid(self, "Product", e, {"name": self.name, "buying": self.buy, "selling": self.sell,
                                              "low_stock_kg": self.low})
            return
        try:
            if float(self.sell.get()) < float(self.buy.get()):
                msg += "\n\nNote: selling price is below buying price."
        except ValueError:
            pass
        messagebox.showinfo("Product", msg, parent=self)
        self.refresh_table()
        self.clear_form()
        if self.on_changed:
            self.on_changed()

    def _delete(self):
        pid = self.table.selected()
        if not pid:
            messagebox.showinfo("Delete", "Select a product first.", parent=self)
            return
        if messagebox.askyesno("Delete", f"Delete {pid} – {self._products[pid]['name']}?", parent=self):
            try:
                db.delete_product(pid)
            except db.ValidationError as e:
                messagebox.showwarning("Delete", str(e), parent=self)
                return
            self.refresh_table()
            self.clear_form()
            if self.on_changed:
                self.on_changed()

    def _price_history(self):
        PriceHistoryDialog(self, self.editing_id)


class PriceHistoryDialog(ctk.CTkToplevel):
    """Every buying / selling price change made in the Product Registry (product_price_history)."""

    def __init__(self, master, product_id=None):
        super().__init__(master)
        self.title("Product Price History")
        self.geometry("980x480")
        self.transient(master.winfo_toplevel())
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        rows = db.get_price_history(product_id)
        ctk.CTkLabel(self, text=(f"Price changes of {product_id}" if product_id else "All price changes") +
                     " — new prices apply from that moment on; earlier entries keep the price saved on them.",
                     anchor="w").grid(row=0, column=0, sticky="ew", padx=14, pady=(12, 6))
        t = Table(self, [("when", "Changed", 135, "center"), ("pid", "ID", 70, "center"),
                         ("name", "Product", 170, "w"), ("ob", "Old Buying", 95, "e"), ("nb", "New Buying", 95, "e"),
                         ("os", "Old Selling", 95, "e"), ("ns", "New Selling", 95, "e"),
                         ("ses", "Active Session", 105, "center")])
        t.grid(row=1, column=0, sticky="nsew", padx=14, pady=(0, 14))
        t.load([(r["changed_datetime"][:16], r["product_id"], r["product"], money(r["old_buying_price"] or 0),
                 money(r["new_buying_price"] or 0), money(r["old_selling_price"] or 0),
                 money(r["new_selling_price"] or 0), r["session_no"] or "—") for r in rows],
               iid_key=lambda n: str(rows[n]["id"]))
        self.after(150, self.grab_set)
