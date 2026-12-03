"""Sales Reps (SR) registry. Each route can have a default SR; every bill records its SR."""

from tkinter import messagebox
import customtkinter as ctk

import database as db
from ui_common import Table, title_font, section_font, BRAND, BRAND_HOVER, DANGER, DANGER_HOVER, add_input_rule, show_invalid


class SalesRepsView(ctk.CTkFrame):
    def __init__(self, master, on_changed=None):
        super().__init__(master, fg_color="transparent")
        self.on_changed = on_changed
        self.editing_id = None
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        ctk.CTkLabel(self, text="Sales Reps (SR)", font=title_font()).grid(row=0, column=0, sticky="w", pady=(0, 4))
        ctk.CTkLabel(self, text="Give each route its usual SR in Route Registry — new bills on that route pick it "
                                "up automatically (you can change it per bill).", text_color="gray").grid(
            row=1, column=0, sticky="nw", pady=(0, 10))

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.grid(row=2, column=0, sticky="nsew")
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(0, weight=1)
        self.table = Table(body, [
            ("code", "Code", 70, "center"), ("name", "Name", 190, "w"), ("phone", "Phone", 110, "w"),
            ("routes", "Default for Routes", 160, "w"), ("bills", "Bills", 60, "center"),
            ("status", "Status", 80, "center")])
        self.table.grid(row=0, column=0, sticky="nsew", padx=(0, 16))
        self.table.tree.bind("<<TreeviewSelect>>", self._on_select)

        form = ctk.CTkScrollableFrame(body, width=300)
        form.grid(row=0, column=1, sticky="ns")   # scrolls when taller than the screen
        self.form_title = ctk.CTkLabel(form, text="Add Sales Rep", font=section_font())
        self.form_title.pack(anchor="w", padx=16, pady=(16, 4))
        self.code_label = ctk.CTkLabel(form, text="", font=ctk.CTkFont(size=16, weight="bold"), text_color=BRAND)
        self.code_label.pack(anchor="w", padx=16, pady=(0, 8))
        ctk.CTkLabel(form, text="Name *").pack(anchor="w", padx=16)
        self.name = ctk.CTkEntry(form, width=260, placeholder_text="e.g. Kamal Perera")
        self.name.pack(padx=16, pady=(0, 8))
        ctk.CTkLabel(form, text="Phone (10 digits)").pack(anchor="w", padx=16)
        self.phone = add_input_rule(ctk.CTkEntry(form, width=260, placeholder_text="e.g. 0771234567"), "phone")
        self.phone.pack(padx=16, pady=(0, 8))
        ctk.CTkLabel(form, text="Notes").pack(anchor="w", padx=16)
        self.notes = ctk.CTkEntry(form, width=260)
        self.notes.pack(padx=16, pady=(0, 8))
        self.active = ctk.CTkCheckBox(form, text="Active (shows in Billing)", fg_color=BRAND, hover_color=BRAND_HOVER)
        self.active.pack(anchor="w", padx=16, pady=(4, 8))
        self.save_btn = ctk.CTkButton(form, text="Add Sales Rep", fg_color=BRAND, hover_color=BRAND_HOVER,
                                      command=self._save)
        self.save_btn.pack(fill="x", padx=16, pady=(6, 4))
        ctk.CTkButton(form, text="Clear / New", fg_color="transparent", border_width=1,
                      text_color=("gray20", "gray80"), command=self.clear_form).pack(fill="x", padx=16, pady=4)
        ctk.CTkButton(form, text="Delete", fg_color=DANGER, hover_color=DANGER_HOVER,
                      command=self._delete).pack(fill="x", padx=16, pady=(4, 16))
        self.refresh()
        self.clear_form()

    def on_show(self):
        self.refresh()

    def refresh(self):
        reps = db.get_sales_reps()
        self._reps = {str(r["id"]): r for r in reps}
        ids = [str(r["id"]) for r in reps]
        self.table.load([(r["sr_code"], r["name"], r["phone"], r["routes"] or "—", r["bill_count"],
                          "Active" if r["active"] else "Inactive") for r in reps], iid_key=lambda n: ids[n],
                        tag_fn=lambda n: None if reps[n]["active"] else "alert")

    def _preview_code(self):
        with db.get_connection() as conn:
            return db._next_code(conn, "sales_reps", "sr_code", "SR", 2)

    def clear_form(self):
        self.editing_id = None
        self.table.tree.selection_remove(self.table.tree.selection())
        for e in (self.name, self.phone, self.notes):
            e.delete(0, "end")
        self.active.select()
        self.form_title.configure(text="Add Sales Rep")
        self.save_btn.configure(text="Add Sales Rep")
        self.code_label.configure(text=f"{self._preview_code()}  (auto)")

    def _on_select(self, _e=None):
        sid = self.table.selected()
        if not sid:
            return
        r = self._reps[sid]
        self.editing_id = int(sid)
        for e, v in ((self.name, r["name"]), (self.phone, r["phone"]), (self.notes, r["notes"])):
            e.delete(0, "end")
            e.insert(0, v or "")
        self.active.select() if r["active"] else self.active.deselect()
        self.form_title.configure(text="Edit Sales Rep")
        self.save_btn.configure(text="Save Changes")
        self.code_label.configure(text=r["sr_code"])

    def _done(self, msg):
        messagebox.showinfo("Sales Rep", msg, parent=self)
        self.refresh()
        self.clear_form()
        if self.on_changed:
            self.on_changed()

    def _save(self):
        try:
            if self.editing_id:
                db.update_sales_rep(self.editing_id, self.name.get(), self.phone.get(), self.notes.get(),
                                    bool(self.active.get()))
                self._done("Sales rep updated.")
            else:
                self._done(f"Added as {db.add_sales_rep(self.name.get(), self.phone.get(), self.notes.get())}.")
        except db.ValidationError as e:
            show_invalid(self, "Sales Rep", e, {"name": self.name, "phone": self.phone})

    def _delete(self):
        sid = self.table.selected()
        if not sid:
            messagebox.showinfo("Delete", "Select a sales rep first.", parent=self)
            return
        if not messagebox.askyesno("Delete", f"Delete '{self._reps[sid]['name']}'?", parent=self):
            return
        try:
            db.delete_sales_rep(int(sid))
        except db.ValidationError as e:
            messagebox.showwarning("Delete", str(e), parent=self)
            return
        self._done("Deleted.")
