"""Shop Registry: customer shops, each assigned to one delivery route."""

from tkinter import messagebox
import customtkinter as ctk

import database as db
from ui_common import (SearchSelect, Table, title_font, section_font, money, BRAND, BRAND_HOVER, DANGER, DANGER_HOVER,
                       add_input_rule, show_invalid)

ALL = "All Routes"
TEXT_FIELDS = [  # (key, label, placeholder, multiline)
    ("name", "Shop Name *", "e.g. Lanka Stores", False),
    ("owner_name", "Owner / Contact", "", False),
    ("phone", "Phone (10 digits)", "e.g. 0771234567", False),
    ("address", "Address", "", True),
    ("notes", "Notes", "", True),
]


class ShopsView(ctk.CTkFrame):
    def __init__(self, master, on_shops_changed=None):
        super().__init__(master, fg_color="transparent")
        self.on_shops_changed = on_shops_changed
        self.editing_id = None
        self._route_by_name = {}
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        ctk.CTkLabel(self, text="Shop Registry", font=title_font()).grid(row=0, column=0, sticky="w", pady=(0, 8))
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        self.search = ctk.CTkEntry(bar, placeholder_text="Search shop, code, phone…", width=260)
        self.search.pack(side="left")
        self.search.bind("<KeyRelease>", lambda e: self.refresh())
        self.filter = SearchSelect(bar, values=[ALL], command=lambda _: self.refresh(),
                                        fg_color=BRAND, button_color=BRAND_HOVER, button_hover_color=BRAND_HOVER)
        self.filter.pack(side="left", padx=10)
        self.count_label = ctk.CTkLabel(bar, text="", text_color="gray")
        self.count_label.pack(side="right")

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.grid(row=2, column=0, sticky="nsew")
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(0, weight=1)

        self.table = Table(body, [
            ("code", "Code", 80, "center"),
            ("name", "Shop", 200, "w"),
            ("route", "Route", 105, "w"),
            ("type", "Type", 82, "center"),
            ("bills", "Open Bills", 82, "center"),
            ("bal", "Balance (Rs.)", 110, "e"),
        ])
        self.table.grid(row=0, column=0, sticky="nsew", padx=(0, 16))
        self.table.tree.bind("<<TreeviewSelect>>", self._on_select)

        form = ctk.CTkScrollableFrame(body, width=290)
        form.grid(row=0, column=1, sticky="ns")
        self.form_title = ctk.CTkLabel(form, text="Register Shop", font=section_font())
        self.form_title.pack(anchor="w", padx=8, pady=(8, 4))
        self.code_label = ctk.CTkLabel(form, text="", font=ctk.CTkFont(size=16, weight="bold"), text_color=BRAND)
        self.code_label.pack(anchor="w", padx=8, pady=(0, 6))

        self.entries = {}
        for key, label, ph, multi in TEXT_FIELDS:
            ctk.CTkLabel(form, text=label).pack(anchor="w", padx=8)
            w = (ctk.CTkTextbox(form, width=260, height=46, border_width=2) if multi
                 else ctk.CTkEntry(form, width=260, placeholder_text=ph))
            w.pack(padx=8, pady=(0, 6))
            self.entries[key] = w
            if key == "phone":
                add_input_rule(w, "phone")
            if key == "name":  # route selector right after the name
                ctk.CTkLabel(form, text="Route *").pack(anchor="w", padx=8)
                self.route_menu = SearchSelect(form, values=["—"], width=260, fg_color=BRAND,
                                                    button_color=BRAND_HOVER, button_hover_color=BRAND_HOVER)
                self.route_menu.pack(padx=8, pady=(0, 6))

        self.own_var = ctk.IntVar(value=0)
        ctk.CTkCheckBox(form, text="Is Company-Owned Shop? (Own Shop)", variable=self.own_var, onvalue=1, offvalue=0,
                        fg_color=BRAND, hover_color=BRAND_HOVER).pack(anchor="w", padx=8, pady=(4, 2))
        ctk.CTkLabel(form, text="Own Shops get their own stock in the Own Shops window.", text_color="gray",
                     font=ctk.CTkFont(size=11)).pack(anchor="w", padx=8, pady=(0, 6))
        self.save_btn = ctk.CTkButton(form, text="Register Shop", fg_color=BRAND, hover_color=BRAND_HOVER,
                                      command=self._save)
        self.save_btn.pack(fill="x", padx=8, pady=(6, 4))
        ctk.CTkButton(form, text="Clear / New", fg_color="transparent", border_width=1,
                      text_color=("gray20", "gray80"), command=self.clear_form).pack(fill="x", padx=8, pady=4)
        ctk.CTkButton(form, text="Delete Shop", fg_color=DANGER, hover_color=DANGER_HOVER,
                      command=self._delete).pack(fill="x", padx=8, pady=(4, 8))

        self.reload_routes()
        self.clear_form()

    # ------------------------------------------------------------------ #
    def on_show(self):
        self.reload_routes()

    def reload_routes(self):
        routes = db.get_routes()
        self._route_by_name = {r["name"]: r["id"] for r in routes}
        names = list(self._route_by_name) or ["— add a route first —"]
        cur = self.route_menu.get()
        self.route_menu.configure(values=names)
        self.route_menu.set(cur if cur in self._route_by_name else names[0])
        fcur = self.filter.get()
        self.filter.configure(values=[ALL] + list(self._route_by_name))
        self.filter.set(fcur if fcur in self._route_by_name else ALL)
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
        shops = db.get_shops(self.search.get().strip(), self._route_by_name.get(self.filter.get()))
        self._shops = {str(s["id"]): s for s in shops}
        ids = [str(s["id"]) for s in shops]
        rows = [(s["shop_code"], s["name"], s["route"], "Own Shop" if s.get("is_own_shop") else "Wholesale",
                 s["bill_count"], money(s["balance"])) for s in shops]
        self.table.load(rows, iid_key=lambda i: ids[i], tag_fn=lambda i: "own" if shops[i].get("is_own_shop") else None)
        self.table.tree.tag_configure("own", foreground="#00695C")
        self.count_label.configure(text=f"{len(rows)} shop(s)")

    def clear_form(self):
        self.editing_id = None
        self.table.tree.selection_remove(self.table.tree.selection())
        for key, *_ in TEXT_FIELDS:
            self._set(key, "")
        self.own_var.set(0)
        # new shops default to the route currently being filtered
        if self.filter.get() in self._route_by_name:
            self.route_menu.set(self.filter.get())
        self.form_title.configure(text="Register Shop")
        self.save_btn.configure(text="Register Shop")
        self.code_label.configure(text=f"{db.preview_shop_code()}  (auto)")

    def _on_select(self, _e=None):
        sid = self.table.selected()
        if not sid:
            return
        s = self._shops[sid]
        self.editing_id = int(sid)
        for key, *_ in TEXT_FIELDS:
            self._set(key, s[key])
        self.route_menu.set(s["route"])
        self.own_var.set(1 if s.get("is_own_shop") else 0)
        self.form_title.configure(text="Edit Shop")
        self.save_btn.configure(text="Save Changes")
        self.code_label.configure(text=s["shop_code"])

    def _save(self):
        data = {key: self._get(key) for key, *_ in TEXT_FIELDS}
        data["route_id"] = self._route_by_name.get(self.route_menu.get())
        data["is_own_shop"] = self.own_var.get()
        try:
            if self.editing_id:
                db.update_shop(self.editing_id, data)
                msg = "Shop updated."
            else:
                msg = f"Registered as {db.add_shop(data)}."
        except db.ValidationError as e:
            show_invalid(self, "Shop", e, dict(self.entries, route=self.route_menu))
            return
        messagebox.showinfo("Shop", msg, parent=self)
        self.refresh()
        self.clear_form()
        if self.on_shops_changed:
            self.on_shops_changed()

    def _delete(self):
        sid = self.table.selected()
        if not sid:
            messagebox.showinfo("Delete", "Select a shop first.", parent=self)
            return
        if not messagebox.askyesno("Delete", f"Delete shop '{self._shops[sid]['name']}'?", parent=self):
            return
        try:
            db.delete_shop(int(sid))
        except db.ValidationError as e:
            messagebox.showwarning("Delete", str(e), parent=self)
            return
        self.refresh()
        self.clear_form()
        if self.on_shops_changed:
            self.on_shops_changed()
