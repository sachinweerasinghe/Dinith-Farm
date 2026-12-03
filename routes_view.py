"""Route Registry: delivery routes that shops are assigned to."""

from tkinter import messagebox
import customtkinter as ctk

import database as db

NO_SR = "— none —"
from ui_common import SearchSelect, Table, title_font, section_font, BRAND, BRAND_HOVER, DANGER, DANGER_HOVER


class RoutesView(ctk.CTkFrame):
    def __init__(self, master, on_routes_changed=None):
        super().__init__(master, fg_color="transparent")
        self.on_routes_changed = on_routes_changed
        self.editing_id = None
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        ctk.CTkLabel(self, text="Route Registry", font=title_font()).grid(row=0, column=0, sticky="w", pady=(0, 8))
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        self.search = ctk.CTkEntry(bar, placeholder_text="Search route…", width=260)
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
            ("name", "Route", 200, "w"),
            ("desc", "Areas / Description", 170, "w"),
            ("sr", "Default SR", 120, "w"),
            ("shops", "Shops", 60, "center"),
        ])
        self.table.grid(row=0, column=0, sticky="nsew", padx=(0, 16))
        self.table.tree.bind("<<TreeviewSelect>>", self._on_select)

        form = ctk.CTkScrollableFrame(body, width=300)
        form.grid(row=0, column=1, sticky="ns")   # scrolls when taller than the screen
        self.form_title = ctk.CTkLabel(form, text="Add Route", font=section_font())
        self.form_title.pack(anchor="w", padx=16, pady=(16, 4))
        self.code_label = ctk.CTkLabel(form, text="", font=ctk.CTkFont(size=16, weight="bold"), text_color=BRAND)
        self.code_label.pack(anchor="w", padx=16, pady=(0, 8))
        ctk.CTkLabel(form, text="Route Name *").pack(anchor="w", padx=16)
        self.name = ctk.CTkEntry(form, width=260, placeholder_text="e.g. Kandy Road")
        self.name.pack(padx=16, pady=(0, 8))
        ctk.CTkLabel(form, text="Areas / Description").pack(anchor="w", padx=16)
        self.desc = ctk.CTkTextbox(form, width=260, height=80, border_width=2)
        self.desc.pack(padx=16, pady=(0, 8))
        ctk.CTkLabel(form, text="Default Sales Rep (SR)").pack(anchor="w", padx=16)
        self.sr_menu = SearchSelect(form, values=[NO_SR], width=260, fg_color=BRAND,
                                         button_color=BRAND_HOVER, button_hover_color=BRAND_HOVER)
        self.sr_menu.pack(padx=16, pady=(0, 8))

        self.save_btn = ctk.CTkButton(form, text="Add Route", fg_color=BRAND, hover_color=BRAND_HOVER,
                                      command=self._save)
        self.save_btn.pack(fill="x", padx=16, pady=(6, 4))
        ctk.CTkButton(form, text="Clear / New", fg_color="transparent", border_width=1,
                      text_color=("gray20", "gray80"), command=self.clear_form).pack(fill="x", padx=16, pady=4)
        ctk.CTkButton(form, text="Delete Route", fg_color=DANGER, hover_color=DANGER_HOVER,
                      command=self._delete).pack(fill="x", padx=16, pady=(4, 16))

        self._load_reps()
        self.refresh()
        self.clear_form()

    def on_show(self):
        self._load_reps()
        self.refresh()

    def _load_reps(self):
        reps = db.get_sales_reps()
        self._sr_names = {r["id"]: r["name"] for r in reps}
        self._sr_by_name = {r["name"]: r["id"] for r in reps if r["active"]}
        cur = self.sr_menu.get()
        self.sr_menu.configure(values=[NO_SR] + list(self._sr_by_name))
        self.sr_menu.set(cur if cur in self._sr_by_name else NO_SR)

    def refresh(self):
        routes = db.get_routes(self.search.get().strip())
        self._routes = {str(r["id"]): r for r in routes}
        ids = [str(r["id"]) for r in routes]
        rows = [(r["route_code"], r["name"], r["description"].replace("\n", " "), r["default_sr"] or "—",
                 r["shop_count"]) for r in routes]
        self.table.load(rows, iid_key=lambda i: ids[i])
        self.count_label.configure(text=f"{len(rows)} route(s)")

    def clear_form(self):
        self.editing_id = None
        self.table.tree.selection_remove(self.table.tree.selection())
        self.name.delete(0, "end")
        self.desc.delete("1.0", "end")
        self.sr_menu.set(NO_SR)
        self.form_title.configure(text="Add Route")
        self.save_btn.configure(text="Add Route")
        self.code_label.configure(text=f"{db.preview_route_code()}  (auto)")

    def _on_select(self, _e=None):
        rid = self.table.selected()
        if not rid:
            return
        r = self._routes[rid]
        self.editing_id = int(rid)
        self.name.delete(0, "end")
        self.name.insert(0, r["name"])
        self.desc.delete("1.0", "end")
        self.desc.insert("1.0", r["description"])
        self.sr_menu.set(self._sr_names.get(r["default_sr_id"], NO_SR))
        self.form_title.configure(text="Edit Route")
        self.save_btn.configure(text="Save Changes")
        self.code_label.configure(text=r["route_code"])

    def _changed(self):
        self.refresh()
        self.clear_form()
        if self.on_routes_changed:
            self.on_routes_changed()

    def _save(self):
        try:
            if self.editing_id:
                db.update_route(self.editing_id, self.name.get(), self.desc.get("1.0", "end"),
                                self._sr_by_name.get(self.sr_menu.get()))
                msg = "Route updated."
            else:
                msg = f"Route added as {db.add_route(self.name.get(), self.desc.get('1.0', 'end'), self._sr_by_name.get(self.sr_menu.get()))}."
        except db.ValidationError as e:
            messagebox.showwarning("Route", str(e), parent=self)
            return
        messagebox.showinfo("Route", msg, parent=self)
        self._changed()

    def _delete(self):
        rid = self.table.selected()
        if not rid:
            messagebox.showinfo("Delete", "Select a route first.", parent=self)
            return
        if not messagebox.askyesno("Delete", f"Delete route '{self._routes[rid]['name']}'?", parent=self):
            return
        try:
            db.delete_route(int(rid))
        except db.ValidationError as e:
            messagebox.showwarning("Delete", str(e), parent=self)
            return
        self._changed()
