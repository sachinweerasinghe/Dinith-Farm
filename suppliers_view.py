"""Supplier Registry: factories / companies that deliver meat to Dinith Farm."""

from tkinter import messagebox
import customtkinter as ctk

import database as db
from ui_common import (Table, title_font, section_font, money, BRAND, BRAND_HOVER, DANGER, DANGER_HOVER,
                       add_input_rule, show_invalid)

FIELDS = [  # (key, label, placeholder)
    ("name", "Supplier / Company Name *", "e.g. Crysbro Farms (Pvt) Ltd"),
    ("contact_person", "Contact Person", ""),
    ("phone", "Phone (10 digits)", "e.g. 0771234567"),
    ("email", "Email (optional)", "e.g. name@domain.com"),
    ("address", "Address", ""),
    ("notes", "Notes", ""),
]


class SuppliersView(ctk.CTkFrame):
    def __init__(self, master, on_suppliers_changed=None):
        super().__init__(master, fg_color="transparent")
        self.on_suppliers_changed = on_suppliers_changed
        self.editing_id = None
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        ctk.CTkLabel(self, text="Supplier Registry", font=title_font()).grid(
            row=0, column=0, sticky="w", pady=(0, 8))

        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        self.search = ctk.CTkEntry(bar, placeholder_text="Search name, code, phone…", width=280)
        self.search.pack(side="left")
        self.search.bind("<KeyRelease>", lambda e: self.refresh())
        self.count_label = ctk.CTkLabel(bar, text="", text_color="gray")
        self.count_label.pack(side="right")

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.grid(row=2, column=0, sticky="nsew")
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(0, weight=1)

        self.table = Table(body, [
            ("code", "Code", 80, "center"),
            ("name", "Supplier", 200, "w"),
            ("phone", "Phone", 110, "w"),
            ("inv", "Invoices", 78, "center"),
            ("total", "Purchased (Rs.)", 125, "e"),
        ])
        self.table.grid(row=0, column=0, sticky="nsew", padx=(0, 16))
        self.table.tree.bind("<<TreeviewSelect>>", self._on_select)

        form = ctk.CTkScrollableFrame(body, width=290)
        form.grid(row=0, column=1, sticky="ns")
        self.form_title = ctk.CTkLabel(form, text="Register Supplier", font=section_font())
        self.form_title.pack(anchor="w", padx=8, pady=(8, 4))
        self.code_label = ctk.CTkLabel(form, text="", font=ctk.CTkFont(size=16, weight="bold"), text_color=BRAND)
        self.code_label.pack(anchor="w", padx=8, pady=(0, 6))

        self.entries = {}
        for key, label, ph in FIELDS:
            ctk.CTkLabel(form, text=label).pack(anchor="w", padx=8)
            if key in ("address", "notes"):
                w = ctk.CTkTextbox(form, width=260, height=46, border_width=2)
            else:
                w = ctk.CTkEntry(form, width=260, placeholder_text=ph)
            w.pack(padx=8, pady=(0, 6))
            self.entries[key] = w
            if key in ("phone", "email"):
                add_input_rule(w, key)

        self.save_btn = ctk.CTkButton(form, text="Register Supplier", fg_color=BRAND,
                                      hover_color=BRAND_HOVER, command=self._save)
        self.save_btn.pack(fill="x", padx=8, pady=(6, 4))
        ctk.CTkButton(form, text="Clear / New", fg_color="transparent", border_width=1,
                      text_color=("gray20", "gray80"), command=self.clear_form).pack(fill="x", padx=8, pady=4)
        ctk.CTkButton(form, text="Delete Supplier", fg_color=DANGER, hover_color=DANGER_HOVER,
                      command=self._delete).pack(fill="x", padx=8, pady=(4, 8))

        self.refresh()
        self.clear_form()

    # ------------------------------------------------------------------ #
    def on_show(self):
        self.refresh()

    def _get(self, key):
        w = self.entries[key]
        return w.get("1.0", "end").strip() if isinstance(w, ctk.CTkTextbox) else w.get()

    def _set(self, key, value):
        w = self.entries[key]
        if isinstance(w, ctk.CTkTextbox):
            w.delete("1.0", "end")
            w.insert("1.0", value or "")
        else:
            w.delete(0, "end")
            if value:
                w.insert(0, value)

    def refresh(self):
        sups = db.get_suppliers(self.search.get().strip())
        self._sups = {str(s["id"]): s for s in sups}
        rows = [(s["supplier_code"], s["name"], s["phone"],
                 s["invoice_count"], money(s["total_purchased"])) for s in sups]
        ids = [str(s["id"]) for s in sups]
        self.table.load(rows, iid_key=lambda i: ids[i])
        self.count_label.configure(text=f"{len(rows)} supplier(s)")

    def clear_form(self):
        self.editing_id = None
        self.table.tree.selection_remove(self.table.tree.selection())
        for key, *_ in FIELDS:
            self._set(key, "")
        self.form_title.configure(text="Register Supplier")
        self.save_btn.configure(text="Register Supplier")
        self.code_label.configure(text=f"{db.preview_supplier_code()}  (auto)")

    def _on_select(self, _event=None):
        sid = self.table.selected()
        if not sid:
            return
        s = self._sups[sid]
        self.editing_id = int(sid)
        for key, *_ in FIELDS:
            self._set(key, s[key])
        self.form_title.configure(text="Edit Supplier")
        self.save_btn.configure(text="Save Changes")
        self.code_label.configure(text=s["supplier_code"])

    def _save(self):
        data = {key: self._get(key) for key, *_ in FIELDS}
        try:
            if self.editing_id:
                db.update_supplier(self.editing_id, data)
                msg = "Supplier updated."
            else:
                code = db.add_supplier(data)
                msg = f"Registered as {code}."
        except db.ValidationError as e:
            show_invalid(self, "Supplier", e, self.entries)
            return
        messagebox.showinfo("Supplier", msg, parent=self)
        self.refresh()
        self.clear_form()
        if self.on_suppliers_changed:
            self.on_suppliers_changed()

    def _delete(self):
        sid = self.table.selected()
        if not sid:
            messagebox.showinfo("Delete", "Select a supplier first.", parent=self)
            return
        if not messagebox.askyesno("Delete", f"Delete supplier '{self._sups[sid]['name']}'?", parent=self):
            return
        try:
            db.delete_supplier(int(sid))
        except db.ValidationError as e:
            messagebox.showwarning("Delete", str(e), parent=self)
            return
        self.refresh()
        self.clear_form()
        if self.on_suppliers_changed:
            self.on_suppliers_changed()
