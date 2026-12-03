"""Settings module: manage Product Categories."""

from tkinter import messagebox
import customtkinter as ctk

import database as db
from ui_common import (Table, title_font, section_font, refresh_all_dropdowns, BRAND, BRAND_HOVER, DANGER,
                       DANGER_HOVER, add_input_rule, show_invalid)


class SettingsView(ctk.CTkFrame):
    def __init__(self, master, on_categories_changed=None):
        super().__init__(master, fg_color="transparent")
        self.on_categories_changed = on_categories_changed
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        ctk.CTkLabel(head, text="Settings", font=title_font()).pack(side="left")
        self.mode = ctk.CTkSegmentedButton(head, values=["Product Categories", "Company & Printing", "Manage Banks", "Unload Tolerance", "Alerts",
                                                   "Account & Backup"],
                                           command=self._switch, selected_color=BRAND,
                                           selected_hover_color=BRAND_HOVER)
        self.mode.pack(side="right")
        self.cat_note = ctk.CTkLabel(
            self, text="Product Categories — the first letter of each category is used as its Product ID prefix.",
            text_color="gray")
        self.cat_note.grid(row=1, column=0, sticky="nw", pady=(0, 12))

        body = ctk.CTkFrame(self, fg_color="transparent")
        self.cat_body = body
        body.grid(row=2, column=0, sticky="nsew")
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(0, weight=1)

        # ---- table ----
        self.table = Table(body, [
            ("name", "Category", 220, "w"),
            ("prefix", "ID Prefix", 90, "center"),
            ("count", "Products", 90, "center"),
        ])
        self.table.grid(row=0, column=0, sticky="nsew", padx=(0, 16))
        self.table.tree.bind("<<TreeviewSelect>>", self._on_select)

        # ---- form ----
        form = ctk.CTkScrollableFrame(body, width=300)
        form.grid(row=0, column=1, sticky="ns")   # scrolls when taller than the screen
        ctk.CTkLabel(form, text="Add Category", font=section_font()).pack(anchor="w", padx=16, pady=(16, 8))
        self.new_entry = ctk.CTkEntry(form, placeholder_text="e.g. Beef", width=260)
        self.new_entry.pack(padx=16)
        self.new_entry.bind("<Return>", lambda e: self._add())
        self.prefix_hint = ctk.CTkLabel(form, text="", text_color="gray")
        self.prefix_hint.pack(anchor="w", padx=16)
        self.new_entry.bind("<KeyRelease>", self._update_hint, add="+")
        ctk.CTkButton(form, text="Add Category", fg_color=BRAND, hover_color=BRAND_HOVER,
                      command=self._add).pack(fill="x", padx=16, pady=(4, 20))

        ctk.CTkLabel(form, text="Selected Category", font=section_font()).pack(anchor="w", padx=16, pady=(0, 8))
        self.edit_entry = ctk.CTkEntry(form, placeholder_text="Select a category", width=260)
        self.edit_entry.pack(padx=16)
        ctk.CTkButton(form, text="Rename", fg_color=BRAND, hover_color=BRAND_HOVER,
                      command=self._rename).pack(fill="x", padx=16, pady=(8, 4))
        ctk.CTkButton(form, text="Delete", fg_color=DANGER, hover_color=DANGER_HOVER,
                      command=self._delete).pack(fill="x", padx=16, pady=(4, 16))

        self._build_company()
        self._build_tolerance()
        self._build_alerts()
        self._build_banks()
        self._build_backup()
        self.mode.set("Product Categories")
        self._switch("Product Categories")
        self.refresh()

    # ------------------------------------------------------------------ #
    # Company & printing
    # ------------------------------------------------------------------ #
    def _build_company(self):
        f = ctk.CTkFrame(self, fg_color="transparent")
        f.grid(row=1, column=0, rowspan=2, sticky="nsew")
        self.company_frame = f
        card = ctk.CTkFrame(f)
        card.pack(anchor="nw", fill="x")
        card.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(card, text="Printed at the top of every bill and loading list.",
                     text_color="gray").grid(row=0, column=0, columnspan=2, sticky="w", padx=16, pady=(14, 8))
        self.c_entries = {}
        rows = [("company_name", "Company Name"), ("company_address", "Address"),
                ("company_phone", "Phone"), ("bill_footer", "Bill Footer Note")]
        for i, (key, label) in enumerate(rows, start=1):
            ctk.CTkLabel(card, text=label).grid(row=i, column=0, sticky="nw", padx=16, pady=6)
            w = ctk.CTkTextbox(card, height=60, border_width=2) if key == "company_address" else ctk.CTkEntry(card)
            w.grid(row=i, column=1, sticky="ew", padx=(0, 16), pady=6)
            self.c_entries[key] = w
            if key == "company_phone":
                add_input_rule(w, "phone")
        ctk.CTkLabel(card, text="Bill Paper Size").grid(row=6, column=0, sticky="w", padx=16, pady=6)
        self.paper = ctk.CTkSegmentedButton(card, values=["A5", "A4"], selected_color=BRAND,
                                            selected_hover_color=BRAND_HOVER)
        self.paper.grid(row=6, column=1, sticky="w", pady=6)
        btns = ctk.CTkFrame(card, fg_color="transparent")
        btns.grid(row=7, column=0, columnspan=2, sticky="w", padx=16, pady=(10, 16))
        ctk.CTkButton(btns, text="Save Company Details", fg_color=BRAND, hover_color=BRAND_HOVER,
                      command=self._save_company).pack(side="left")
        ctk.CTkButton(btns, text="Open Printouts Folder", fg_color="transparent", border_width=1,
                      text_color=("gray20", "gray80"), command=self._open_printouts).pack(side="left", padx=10)
        self._load_company()

    def _load_company(self):
        s = db.get_settings()
        for k, w in self.c_entries.items():
            if isinstance(w, ctk.CTkTextbox):
                w.delete("1.0", "end")
                w.insert("1.0", s[k])
            else:
                w.delete(0, "end")
                w.insert(0, s[k])
        self.paper.set(s["bill_paper"] if s["bill_paper"] in ("A4", "A5") else "A5")

    def _save_company(self):
        vals = {k: (w.get("1.0", "end") if isinstance(w, ctk.CTkTextbox) else w.get())
                for k, w in self.c_entries.items()}
        vals["bill_paper"] = self.paper.get()
        try:
            db.save_settings(vals)
        except db.ValidationError as e:
            show_invalid(self, "Settings", e, self.c_entries)
            return
        self._load_company()
        messagebox.showinfo("Settings", "Company details saved.", parent=self)

    def _open_printouts(self):
        import os
        import printing as pr
        os.makedirs(pr.PRINT_DIR, exist_ok=True)
        try:
            pr.open_file(pr.PRINT_DIR)
        except OSError as e:
            messagebox.showwarning("Printouts", str(e), parent=self)

    # ------------------------------------------------------------------ #
    # Allowable Unload Shrinkage Threshold
    # ------------------------------------------------------------------ #
    def _build_tolerance(self):
        f = ctk.CTkFrame(self, fg_color="transparent")
        f.grid(row=1, column=0, rowspan=2, sticky="nsew")
        self.tol_frame = f
        card = ctk.CTkFrame(f)
        card.pack(anchor="nw", fill="x")
        ctk.CTkLabel(card, text="Allowable Unload Shrinkage Threshold", font=section_font()).pack(
            anchor="w", padx=16, pady=(14, 2))
        ctk.CTkLabel(card, justify="left", anchor="w", text_color="gray", text=(
            "At Route Unload & Close, weight missing between Expected Unload (Loaded − Sold) and the Actual Unload on "
            "the warehouse scale is split per product:\n"
            "  • up to this threshold → Shrinkage / Loss (water, bags, scale) — a session loss at buying price\n"
            "  • anything above it → SR Shortage — charged to the route's Sales Rep at selling price")).pack(
            anchor="w", padx=16, pady=(0, 10))
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(anchor="w", padx=16, pady=(0, 6))
        ctk.CTkLabel(row, text="Threshold type").grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(row, text="Value").grid(row=0, column=1, sticky="w", padx=(14, 0))
        self.tol_mode = ctk.CTkSegmentedButton(row, values=["Percentage (%) of Total Loaded", "Fixed Maximum (kg)"],
                                               selected_color=BRAND, selected_hover_color=BRAND_HOVER,
                                               command=lambda _: self._tol_preview())
        self.tol_mode.grid(row=1, column=0, sticky="w")
        vbox = ctk.CTkFrame(row, fg_color="transparent")
        vbox.grid(row=1, column=1, sticky="w", padx=(14, 0))
        self.tol_value = ctk.CTkEntry(vbox, width=100)
        self.tol_value.pack(side="left")
        self.tol_value.bind("<KeyRelease>", lambda e: self._tol_preview())
        self.tol_unit = ctk.CTkLabel(vbox, text="%", width=30)
        self.tol_unit.pack(side="left", padx=(4, 0))
        self.tol_example = ctk.CTkLabel(card, text="", anchor="w", justify="left",
                                        font=ctk.CTkFont(weight="bold"))
        self.tol_example.pack(anchor="w", padx=16, pady=(6, 4))
        ctk.CTkLabel(card, text="Applies per product on each route unload. Changing it affects future unloads only.",
                     text_color="gray").pack(anchor="w", padx=16)
        ctk.CTkButton(card, text="Save Threshold", fg_color=BRAND, hover_color=BRAND_HOVER,
                      command=self._save_tolerance).pack(anchor="w", padx=16, pady=(10, 16))
        self._load_tolerance()

    def _tol_mode_code(self):
        return "PCT" if self.tol_mode.get().startswith("Percentage") else "KG"

    def _load_tolerance(self):
        mode, value = db.get_shrink_rule()
        self.tol_mode.set("Percentage (%) of Total Loaded" if mode == "PCT" else "Fixed Maximum (kg)")
        self.tol_value.delete(0, "end")
        self.tol_value.insert(0, f"{value:g}")
        self._tol_preview()

    def _tol_preview(self):
        mode = self._tol_mode_code()
        self.tol_unit.configure(text="%" if mode == "PCT" else "kg")
        try:
            v = float(self.tol_value.get().replace(",", "").replace("%", "") or 0)
        except ValueError:
            self.tol_example.configure(text="Enter a number.", text_color="#C62828")
            return
        loaded, missing = 400.0, 10.0
        allow = db.allowed_shrink(loaded, mode, v)
        sh = min(missing, allow)
        self.tol_example.configure(
            text_color=("gray10", "gray90"),
            text=(f"Example: {loaded:,.0f} kg loaded, {missing:,.0f} kg missing at unload → allowed {allow:,.3f} kg  ⇒  "
                  f"Shrinkage {sh:,.3f} kg  +  SR Shortage {missing - sh:,.3f} kg"))

    def _save_tolerance(self):
        try:
            mode, v = db.set_shrink_rule(self._tol_mode_code(), self.tol_value.get())
        except db.ValidationError as e:
            messagebox.showwarning("Settings", str(e), parent=self)
            return
        self._load_tolerance()
        messagebox.showinfo("Settings", f"Unload shrinkage threshold saved: {db.shrink_rule_text(mode, v)}.",
                            parent=self)

    # ------------------------------------------------------------------ #
    # Alert Center thresholds
    # ------------------------------------------------------------------ #
    def _build_alerts(self):
        f = ctk.CTkFrame(self, fg_color="transparent")
        f.grid(row=1, column=0, rowspan=2, sticky="nsew")
        self.alerts_frame = f
        card = ctk.CTkFrame(f)
        card.pack(anchor="nw", fill="x")
        ctk.CTkLabel(card, text="Alert Center & Notification Bar", font=section_font()).pack(anchor="w", padx=16,
                                                                                          pady=(14, 8))
        grid = ctk.CTkFrame(card, fg_color="transparent")
        grid.pack(anchor="w", padx=16)
        ctk.CTkLabel(grid, text="Credit Warning Days").grid(row=0, column=0, sticky="w")
        self.credit_days = ctk.CTkEntry(grid, width=90)
        self.credit_days.grid(row=0, column=1, padx=10, pady=4)
        ctk.CTkLabel(grid, text="Unpaid shop bills (and supplier GRNs) older than this are shown in RED.",
                     text_color="gray").grid(row=0, column=2, sticky="w")
        ctk.CTkLabel(grid, text="Cheque 'Due Soon' window (days)").grid(row=1, column=0, sticky="w")
        self.soon_days = ctk.CTkEntry(grid, width=90)
        self.soon_days.grid(row=1, column=1, padx=10, pady=4)
        ctk.CTkLabel(grid, text="Uncleared cheques maturing within this many days count as 'Due Soon' (amber).",
                     text_color="gray").grid(row=1, column=2, sticky="w")
        ctk.CTkLabel(card, text="Low-stock levels are set per product in the Product Registry (default 20.000 kg).",
                     text_color="gray").pack(anchor="w", padx=16, pady=(8, 0))
        ctk.CTkButton(card, text="Save Alert Settings", fg_color=BRAND, hover_color=BRAND_HOVER,
                      command=self._save_alerts).pack(anchor="w", padx=16, pady=(10, 16))
        self._load_alerts()

    def _load_alerts(self):
        st = db.get_settings()
        for e, k, d in ((self.credit_days, "credit_warn_days", "14"), (self.soon_days, "cheque_soon_days", "3")):
            e.delete(0, "end")
            e.insert(0, st.get(k) or d)

    def _save_alerts(self):
        vals = {}
        for e, k, label in ((self.credit_days, "credit_warn_days", "Credit Warning Days"),
                            (self.soon_days, "cheque_soon_days", "Cheque Due Soon days")):
            try:
                v = int(e.get().strip())
                if v < 0 or v > 3650:
                    raise ValueError
            except ValueError:
                messagebox.showwarning("Settings", f"{label} must be a whole number of days (0 – 3650).", parent=self)
                return
            vals[k] = str(v)
        db.save_settings(vals)
        self._load_alerts()
        messagebox.showinfo("Settings", "Alert settings saved.", parent=self)

    # ------------------------------------------------------------------ #
    # Backup & Restore (admin only)
    # ------------------------------------------------------------------ #
    def _build_backup(self):
        f = ctk.CTkFrame(self, fg_color="transparent")
        f.grid(row=1, column=0, rowspan=2, sticky="nsew")
        f.grid_columnconfigure(0, weight=1)
        f.grid_rowconfigure(0, weight=1)
        self.backup_frame = f
        # --- the admin panel
        self.admin = ctk.CTkFrame(f, fg_color="transparent")
        self.admin.grid(row=0, column=0, sticky="nsew")
        self.admin.grid_columnconfigure((0, 1), weight=1, uniform="b")
        self.admin.grid_rowconfigure(2, weight=1)
        # --- Account Security
        acc = ctk.CTkFrame(self.admin)
        acc.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 10))
        ctk.CTkLabel(acc, text="🔐 Account Security", font=section_font()).grid(row=0, column=0, columnspan=5,
                                                                              sticky="w", padx=16, pady=(12, 0))
        self.acc_note = ctk.CTkLabel(acc, text="", text_color="gray", anchor="w")
        self.acc_note.grid(row=1, column=0, columnspan=5, sticky="w", padx=16)
        heads = ("Username", "Current Password *", "New Password", "Confirm New Password")
        for c, h in enumerate(heads):
            ctk.CTkLabel(acc, text=h).grid(row=2, column=c, sticky="w", padx=(16 if c == 0 else 8, 0), pady=(6, 0))
        self.acc_user = ctk.CTkEntry(acc, width=170)
        self.acc_cur = ctk.CTkEntry(acc, width=170, show="•")
        self.acc_new = ctk.CTkEntry(acc, width=170, show="•", placeholder_text="leave blank to keep")
        self.acc_conf = ctk.CTkEntry(acc, width=170, show="•")
        for c, w in enumerate((self.acc_user, self.acc_cur, self.acc_new, self.acc_conf)):
            w.grid(row=3, column=c, sticky="w", padx=(16 if c == 0 else 8, 0), pady=(0, 12))
        self.acc_show = ctk.CTkCheckBox(acc, text="Show", width=60, checkbox_width=18, checkbox_height=18,
                                        fg_color=BRAND, hover_color=BRAND_HOVER, command=self._acc_toggle)
        self.acc_show.grid(row=3, column=4, sticky="w", padx=8, pady=(0, 12))
        ctk.CTkButton(acc, text="Save Account", width=130, fg_color=BRAND, hover_color=BRAND_HOVER,
                      command=self._save_account).grid(row=3, column=5, sticky="w", padx=(8, 16), pady=(0, 12))
        c1 = ctk.CTkFrame(self.admin)
        c1.grid(row=1, column=0, sticky="nsew", padx=(0, 8))
        ctk.CTkLabel(c1, text="💾 Backup Database Now (Save Anywhere)", font=section_font()).pack(anchor="w", padx=16,
                                                                                               pady=(14, 2))
        ctk.CTkLabel(c1, text="A complete, verified copy of ALL data — Wholesale, Finance, Own Shops, Payroll and "
                              "Farm — from Day 1 up to this moment. Choose any folder: Desktop, Documents, D: drive "
                              "or a USB flash drive. Safe to run while the app is in use.", text_color="gray",
                     wraplength=420, justify="left").pack(anchor="w", padx=16)
        self.bk_status = ctk.CTkLabel(c1, text="", font=ctk.CTkFont(weight="bold"), anchor="w")
        self.bk_status.pack(anchor="w", padx=16, pady=(8, 0))
        ctk.CTkButton(c1, text="💾 Backup Database Now", height=42, fg_color=BRAND, hover_color=BRAND_HOVER,
                      font=ctk.CTkFont(size=15, weight="bold"), command=self._backup_now).pack(anchor="w", padx=16,
                                                                                            pady=(8, 14))
        c2 = ctk.CTkFrame(self.admin)
        c2.grid(row=1, column=1, sticky="nsew", padx=(8, 0))
        ctk.CTkLabel(c2, text="♻ Restore Data from Backup File (.db)", font=section_font()).pack(anchor="w", padx=16,
                                                                                               pady=(14, 2))
        ctk.CTkLabel(c2, text="Pick a saved backup (DinithFarm_FullBackup_….db). It is checked first, the current "
                              "data is saved as Backups\\pre_restore_safety.db, then the backup replaces it and the "
                              "app restarts — you continue working from the exact moment of that backup. Also use "
                              "this to move the software to a new laptop.", text_color="gray",
                     wraplength=420, justify="left").pack(anchor="w", padx=16)
        ctk.CTkButton(c2, text="♻ Restore Data from Backup File (.db)", height=42, fg_color="#5D4037",
                      hover_color="#3E2723", font=ctk.CTkFont(weight="bold"), command=self._restore).pack(
            anchor="w", padx=16, pady=(10, 14))
        lst = ctk.CTkFrame(self.admin, fg_color="transparent")
        lst.grid(row=2, column=0, columnspan=2, sticky="nsew", pady=(10, 0))
        lst.grid_columnconfigure(0, weight=1)
        lst.grid_rowconfigure(1, weight=1)
        ctk.CTkLabel(lst, text="Backup history", font=section_font(), anchor="w").grid(row=0, column=0, sticky="ew",
                                                                                       pady=(0, 4))
        self.bk_table = Table(lst, [("date", "Backup Date", 100, "center"), ("at", "Time", 140, "center"),
                                    ("file", "Saved To", 520, "w"), ("size", "Size", 100, "e"),
                                    ("ok", "File Found", 90, "center")])
        self.bk_table.grid(row=1, column=0, sticky="nsew")

    def _show_backup(self):
        self._load_account()
        self._load_backup_files()

    def _load_account(self):
        a = db.get_account()
        self.acc_user.delete(0, "end")
        self.acc_user.insert(0, a["username"] if a else "")
        for e in (self.acc_cur, self.acc_new, self.acc_conf):
            e.delete(0, "end")
        self.acc_note.configure(
            text="⚠ You are still using the default password 1234 — please change it." if db.is_default_password()
            else "Used on the login screen at startup and by Logout / Lock App.",
            text_color="#C62828" if db.is_default_password() else "gray")

    def _acc_toggle(self):
        for e in (self.acc_cur, self.acc_new, self.acc_conf):
            e.configure(show="" if self.acc_show.get() else "•")

    def _save_account(self):
        try:
            user = db.update_account(self.acc_cur.get(), self.acc_user.get(), self.acc_new.get(),
                                     self.acc_conf.get())
        except db.ValidationError as e:
            show_invalid(self, "Account Security", e, {"current": self.acc_cur, "username": self.acc_user,
                                                       "new": self.acc_new, "confirm": self.acc_conf})
            return
        changed_pw = bool(self.acc_new.get())
        self._load_account()
        messagebox.showinfo("Account Security", f"Saved ✓  Username: {user}" +
                            ("\nThe new password is used from the next login." if changed_pw else ""), parent=self)

    def _load_backup_files(self):
        import backup
        st = backup.backup_status()
        if not st["last"]:
            self.bk_status.configure(text="⚠ No backup taken yet", text_color="#C62828")
        elif st["days"] == 0:
            self.bk_status.configure(text=f"✓ Last backup: today ({st['last']})", text_color="#2E7D32")
        else:
            self.bk_status.configure(text=f"⚠ Last backup: {st['last']} ({st['days']} day(s) ago)",
                                     text_color="#C62828")
        rows = backup.get_history()
        self.bk_table.load([(r["backup_date"], r["created_at"][:16], r["file_path"], f"{r['size_bytes'] / 1024:,.0f} KB",
                             "Yes" if r["exists"] else "Not here (USB?)") for r in rows],
                           iid_key=lambda n: rows[n]["id"])

    def _backup_now(self):
        import backup
        if backup.ask_and_backup(self):
            self._load_backup_files()

    def _restore(self):
        import os
        import tempfile
        import backup
        from tkinter import filedialog
        path = filedialog.askopenfilename(parent=self, title="Choose the backup file to restore (.db)",
                                          initialdir=backup._last_folder() or os.path.expanduser("~"),
                                          filetypes=[("Dinith Farm backup", "*.db"),
                                                     ("Old Month-End archive", "*.zip")])
        if not path:
            return
        work = tempfile.mkdtemp(prefix="dinith_restore_")
        try:
            cand = backup.extract_db(path, work)
            info = backup.inspect_db(cand)
        except backup.BackupError as e:
            messagebox.showwarning("Restore", f"This backup can't be used:\n\n{e}", parent=self)
            return
        if not messagebox.askyesno(
                "Restore Database",
                f"Backup checked ✓  ({os.path.basename(path)})\n\n"
                f"Saved: {info['modified']}\n"
                f"Products: {info['products']}   Shops: {info['shops']}   Bills: {info['bills']}   "
                f"Farm batches: {info['farm_batches']}\n"
                f"Latest session: {info['last_session']}\nLatest bill date: {info['last_bill']}\n"
                f"Size: {info['size'] / 1024:,.0f} KB\n\n"
                "Replace ALL current data with this backup?\n"
                "(The current database is saved first as Backups\\pre_restore_safety.db, so this can be undone by "
                "restoring that file.)", icon="warning", parent=self):
            return
        try:
            self.configure(cursor="watch")
            self.update_idletasks()
            safety = backup.restore_database(cand)
        except (backup.BackupError, db.ValidationError, OSError) as e:
            messagebox.showwarning("Restore", f"The restore failed — nothing was changed:\n{e}", parent=self)
            return
        finally:
            self.configure(cursor="")
        messagebox.showinfo("Restore", f"Database restored ✓\n\nSafety copy of the old data:\n{safety}\n\n"
                                       "The app will now restart so every screen shows the restored data.",
                            parent=self)
        restart_app(self)

    # ------------------------------------------------------------------ #
    # Manage Banks (Bank Registry used by every cheque form)
    # ------------------------------------------------------------------ #
    def _build_banks(self):
        f = ctk.CTkFrame(self, fg_color="transparent")
        f.grid(row=1, column=0, rowspan=2, sticky="nsew")
        f.grid_columnconfigure(0, weight=1)
        f.grid_rowconfigure(1, weight=1)
        self.banks_frame = f
        self._bank_id = None
        bar = ctk.CTkFrame(f, fg_color="transparent")
        bar.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        ctk.CTkLabel(bar, text="Manage Banks — the banks listed in every cheque form (only Active banks appear there).",
                     text_color="gray").pack(side="left")
        self.bank_search = ctk.CTkEntry(bar, placeholder_text="Search bank or code…", width=220)
        self.bank_search.pack(side="right")
        self.bank_search.bind("<KeyRelease>", lambda e: self._load_banks())
        self.bank_table = Table(f, [("name", "Bank Name", 300, "w"), ("code", "Short Code", 110, "center"),
                                    ("st", "Status", 100, "center")])
        self.bank_table.grid(row=1, column=0, sticky="nsew", padx=(0, 14))
        self.bank_table.tree.tag_configure("off", foreground="gray")
        self.bank_table.tree.bind("<<TreeviewSelect>>", lambda e: self._bank_selected())
        form = ctk.CTkScrollableFrame(f, width=300)
        form.grid(row=1, column=1, sticky="ns")   # scrolls when taller than the screen
        self.bank_title = ctk.CTkLabel(form, text="Add Bank", font=section_font())
        self.bank_title.pack(anchor="w", padx=16, pady=(14, 8))
        ctk.CTkLabel(form, text="Bank Name *").pack(anchor="w", padx=16)
        self.bank_name = ctk.CTkEntry(form, width=260, placeholder_text="e.g. Sampath Bank")
        self.bank_name.pack(padx=16, pady=(0, 8))
        ctk.CTkLabel(form, text="Short Code (optional)").pack(anchor="w", padx=16)
        self.bank_code = ctk.CTkEntry(form, width=260, placeholder_text="e.g. BOC")
        self.bank_code.pack(padx=16, pady=(0, 10))
        self.bank_save = ctk.CTkButton(form, text="Add Bank", fg_color=BRAND, hover_color=BRAND_HOVER,
                                       command=self._save_bank)
        self.bank_save.pack(fill="x", padx=16, pady=4)
        self.bank_toggle = ctk.CTkButton(form, text="Deactivate", fg_color=DANGER, hover_color=DANGER_HOVER,
                                         command=self._toggle_bank, state="disabled")
        self.bank_toggle.pack(fill="x", padx=16, pady=4)
        ctk.CTkButton(form, text="Clear / New", fg_color="transparent", border_width=1,
                      text_color=("gray20", "gray80"), command=self._clear_bank).pack(fill="x", padx=16, pady=(4, 8))
        self.bank_count = ctk.CTkLabel(form, text="", text_color="gray", justify="left", wraplength=260)
        self.bank_count.pack(anchor="w", padx=16, pady=(0, 14))
        self._load_banks()

    def _load_banks(self):
        q = self.bank_search.get().strip().lower()
        banks = db.get_banks()
        self._banks = {str(b["id"]): b for b in banks}
        rows = [b for b in banks if not q or q in b["bank_name"].lower() or q in b["short_code"].lower()]
        self.bank_table.load([(b["bank_name"], b["short_code"] or "—", "Active" if b["is_active"] else "Inactive")
                              for b in rows], iid_key=lambda n: str(rows[n]["id"]),
                             tag_fn=lambda n: None if rows[n]["is_active"] else "off")
        act = sum(1 for b in banks if b["is_active"])
        self.bank_count.configure(text=f"{len(banks)} bank(s) · {act} active · {len(banks) - act} inactive.\n"
                                       "Renaming a bank doesn't change cheques already saved.")

    def _bank_selected(self):
        bid = self.bank_table.selected()
        if not bid or bid not in self._banks:
            return
        b = self._banks[bid]
        self._bank_id = b["id"]
        for e, v in ((self.bank_name, b["bank_name"]), (self.bank_code, b["short_code"])):
            e.delete(0, "end")
            e.insert(0, v)
        self.bank_title.configure(text="Edit Bank")
        self.bank_save.configure(text="Save Changes")
        self.bank_toggle.configure(state="normal", text="Deactivate" if b["is_active"] else "Activate",
                                   fg_color=DANGER if b["is_active"] else "#2E7D32",
                                   hover_color=DANGER_HOVER if b["is_active"] else "#1B5E20")

    def _clear_bank(self):
        self._bank_id = None
        self.bank_table.tree.selection_remove(self.bank_table.tree.selection())
        self.bank_name.delete(0, "end")
        self.bank_code.delete(0, "end")
        self.bank_title.configure(text="Add Bank")
        self.bank_save.configure(text="Add Bank")
        self.bank_toggle.configure(state="disabled", text="Deactivate", fg_color=DANGER, hover_color=DANGER_HOVER)
        self.bank_name.focus_set()

    def _banks_changed(self):
        self._load_banks()
        refresh_all_dropdowns()            # every cheque form's bank list follows at once

    def _save_bank(self):
        try:
            if self._bank_id:
                db.update_bank(self._bank_id, self.bank_name.get(), self.bank_code.get())
                msg = "Bank updated."
            else:
                db.add_bank(self.bank_name.get(), self.bank_code.get())
                msg = "Bank added."
        except db.ValidationError as e:
            messagebox.showwarning("Manage Banks", str(e), parent=self)
            return
        self._clear_bank()
        self._banks_changed()
        messagebox.showinfo("Manage Banks", msg, parent=self)

    def _toggle_bank(self):
        if not self._bank_id:
            return
        b = next(x for x in db.get_banks() if x["id"] == self._bank_id)
        db.set_bank_active(self._bank_id, not b["is_active"])
        self._clear_bank()
        self._banks_changed()

    def _switch(self, value):
        if value == "Account & Backup":
            self._show_backup()
            self.backup_frame.tkraise()
            return
        if value == "Manage Banks":
            self._load_banks()
            self.banks_frame.tkraise()
            return
        if value == "Alerts":
            self._load_alerts()
            self.alerts_frame.tkraise()
            return
        if value == "Unload Tolerance":
            self._load_tolerance()
            self.tol_frame.tkraise()
            return
        if value == "Company & Printing":
            self._load_company()
            self.company_frame.tkraise()
        else:
            self.cat_note.tkraise()
            self.cat_body.tkraise()

    # ------------------------------------------------------------------ #
    def refresh(self):
        self._cats = {str(c["id"]): c for c in db.get_categories()}
        rows = [(c["name"], f'{c["prefix"]}-', c["product_count"]) for c in self._cats.values()]
        ids = list(self._cats.keys())
        self.table.load(rows, iid_key=lambda i: ids[i])
        self.edit_entry.delete(0, "end")

    def _update_hint(self, _event=None):
        text = self.new_entry.get().strip()
        self.prefix_hint.configure(
            text=f"Product IDs will look like {text[0].upper()}-001" if text and text[0].isalpha() else "")

    def _on_select(self, _event=None):
        cid = self.table.selected()
        if cid:
            self.edit_entry.delete(0, "end")
            self.edit_entry.insert(0, self._cats[cid]["name"])

    def _changed(self):
        self.refresh()
        if self.on_categories_changed:
            self.on_categories_changed()

    def _add(self):
        name = self.new_entry.get()
        try:
            db.add_category(name)
        except db.ValidationError as e:
            messagebox.showwarning("Add Category", str(e), parent=self)
            return
        prefix = name.strip()[0].upper()
        shared = [c["name"] for c in self._cats.values() if c["prefix"] == prefix]
        if shared:
            messagebox.showinfo(
                "Shared prefix",
                f"'{name.strip()}' shares the prefix '{prefix}-' with {', '.join(shared)}.\n"
                f"Product IDs stay unique — they continue the same {prefix}-series.",
                parent=self)
        self.new_entry.delete(0, "end")
        self.prefix_hint.configure(text="")
        self._changed()

    def _rename(self):
        cid = self.table.selected()
        if not cid:
            messagebox.showinfo("Rename", "Select a category first.", parent=self)
            return
        try:
            db.rename_category(int(cid), self.edit_entry.get())
        except db.ValidationError as e:
            messagebox.showwarning("Rename", str(e), parent=self)
            return
        self._changed()

    def _delete(self):
        cid = self.table.selected()
        if not cid:
            messagebox.showinfo("Delete", "Select a category first.", parent=self)
            return
        name = self._cats[cid]["name"]
        if not messagebox.askyesno("Delete", f"Delete category '{name}'?", parent=self):
            return
        try:
            db.delete_category(int(cid))
        except db.ValidationError as e:
            messagebox.showwarning("Delete", str(e), parent=self)
            return
        self._changed()


def restart_app(widget):
    """Close every window and start the app again (after a restore)."""
    import os
    import sys
    top = widget.winfo_toplevel()
    try:
        top.destroy()
    except Exception:
        pass
    if getattr(sys, "frozen", False):
        os.execl(sys.executable, sys.executable, *sys.argv[1:])
    else:
        os.execl(sys.executable, sys.executable, *sys.argv)
