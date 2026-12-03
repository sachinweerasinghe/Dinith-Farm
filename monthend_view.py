"""Month-End (whole business): pre-close checks → close (lock) the month for the Main Warehouse AND every Own Shop →
carry balances forward. Optional: export the month's Excel reports to any folder.
Backups are no longer packaged here — use Settings › Backup Database Now (any time, any folder / USB drive)."""

from datetime import date
from tkinter import messagebox, filedialog
import customtkinter as ctk

import database as db
import printing as pr
import reports
import month_end as me
import deps
from ui_common import Table, title_font, section_font, money, kg, BRAND, BRAND_HOVER

OK, BAD, WARN = "#2E7D32", "#C62828", "#B26A00"


class MonthEndView(ctk.CTkFrame):
    def __init__(self, master):
        super().__init__(master, fg_color="transparent")
        self.grid_columnconfigure(0, weight=3)
        self.grid_columnconfigure(1, weight=2)
        self.grid_rowconfigure(4, weight=1)

        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        ctk.CTkLabel(head, text="Month-End (Main Warehouse + all Own Shops)", font=title_font()).pack(side="left")
        ctk.CTkButton(head, text="💾 Backup Database Now", width=170, fg_color=BRAND, hover_color=BRAND_HOVER,
                      command=self._backup).pack(side="right")

        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        ctk.CTkButton(bar, text="◀", width=34, fg_color=BRAND, hover_color=BRAND_HOVER,
                      command=lambda: self._shift(-1)).pack(side="left")
        self.month_entry = ctk.CTkEntry(bar, width=100, justify="center")
        self.month_entry.pack(side="left", padx=4)
        self.month_entry.insert(0, me.active_month())                # the open accounting month
        self.month_entry.bind("<Return>", lambda e: self.refresh())
        ctk.CTkButton(bar, text="▶", width=34, fg_color=BRAND, hover_color=BRAND_HOVER,
                      command=lambda: self._shift(1)).pack(side="left")
        ctk.CTkLabel(bar, text="(YYYY-MM)", text_color="gray").pack(side="left", padx=8)
        self.status = ctk.CTkLabel(bar, text="", font=ctk.CTkFont(size=14, weight="bold"))
        self.status.pack(side="left", padx=12)
        self.active_lbl = ctk.CTkLabel(bar, text="", font=ctk.CTkFont(weight="bold"), text_color=BRAND,
                                       fg_color=("#F3E3E3", "#3A2626"), corner_radius=6)
        self.active_lbl.pack(side="right", ipadx=10, ipady=3)

        box = ctk.CTkFrame(self)
        box.grid(row=2, column=0, sticky="nsew", pady=(0, 8), padx=(0, 10))
        box.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(box, text="Pre-close checks", font=section_font(), anchor="w").grid(
            row=0, column=0, sticky="w", padx=16, pady=(12, 4))
        self.check_box = ctk.CTkScrollableFrame(box, height=210, fg_color="transparent")
        self.check_box.grid(row=1, column=0, sticky="nsew", padx=8)
        self.check_box.grid_columnconfigure(0, weight=1)
        btns = ctk.CTkFrame(box, fg_color="transparent")
        btns.grid(row=2, column=0, sticky="ew", padx=16, pady=(6, 6))
        self.run_btn = ctk.CTkButton(btns, text="🔒 Run Month-End: Close Month", width=250, height=42,
                                     fg_color=BRAND, hover_color=BRAND_HOVER,
                                     font=ctk.CTkFont(size=15, weight="bold"), command=self._run)
        self.run_btn.pack(side="left")
        btns2 = ctk.CTkFrame(box, fg_color="transparent")
        btns2.grid(row=3, column=0, sticky="ew", padx=16, pady=(0, 14))
        ctk.CTkButton(btns2, text="📁 Export Month Reports to Folder…", width=230, height=36, fg_color="transparent",
                      border_width=1, text_color=("gray20", "gray80"), command=self._export).pack(side="left")
        ctk.CTkButton(btns2, text="Monthly Summary (Excel)", width=170, height=36, fg_color="transparent",
                      border_width=1, text_color=("gray20", "gray80"), command=self._report_only).pack(side="left",
                                                                                                   padx=8)

        bal = ctk.CTkFrame(self)
        bal.grid(row=2, column=1, sticky="nsew", pady=(0, 8))
        bal.grid_columnconfigure(0, weight=1)
        bal.grid_rowconfigure(1, weight=1)
        self.bal_title = ctk.CTkLabel(bal, text="Closing balances carried forward", font=section_font(), anchor="w")
        self.bal_title.grid(row=0, column=0, sticky="ew", padx=12, pady=(12, 4))
        self.bal_table = Table(bal, [("what", "Balance", 270, "w"), ("n", "Items", 45, "center"),
                                     ("kg", "kg", 75, "e"), ("amt", "Rs.", 110, "e")])
        self.bal_table.grid(row=1, column=0, sticky="nsew", padx=12, pady=(0, 12))

        hb = ctk.CTkFrame(self, fg_color="transparent")
        hb.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(4, 4))
        ctk.CTkLabel(hb, text="Closed months", font=section_font()).pack(side="left")
        ctk.CTkLabel(hb, text="Backups are taken any time from Settings › Backup Database Now (or the 💾 button) — "
                              "Month-End only closes the month.", text_color="gray").pack(side="right")
        self.table = Table(self, [("month", "Month", 90, "center"), ("at", "Closed On", 150, "center"),
                                  ("notes", "Notes", 500, "w")])
        self.table.grid(row=4, column=0, columnspan=2, sticky="nsew")

    # ------------------------------------------------------------------ #
    def on_show(self):
        act = me.active_month()
        if getattr(self, "_shown_active", None) != act:      # jump to the open month when it changes
            self._shown_active = act
            self.month_entry.delete(0, "end")
            self.month_entry.insert(0, act)
        self.refresh()

    def _month(self):
        return self.month_entry.get().strip()

    def _shift(self, n):
        try:
            y, m = map(int, self._month().split("-"))
        except ValueError:
            y, m = date.today().year, date.today().month
        m += n
        y, m = y + (m - 1) // 12, (m - 1) % 12 + 1
        self.month_entry.delete(0, "end")
        self.month_entry.insert(0, f"{y:04d}-{m:02d}")
        self.refresh()

    def refresh(self):
        for w in self.check_box.winfo_children():
            w.destroy()
        month = self._month()
        closed = None
        try:
            self._checks = me.precheck(month)
            closed = me.is_closed(month)
        except db.ValidationError as e:
            self._checks = [(False, "Month", str(e))]
        icons = {True: ("✓", OK), False: ("✗", BAD), None: ("⚠", WARN), "info": ("ℹ", "gray")}
        for i, (state, title, detail) in enumerate(self._checks):
            icon, color = icons[state]
            ctk.CTkLabel(self.check_box, text=f"{icon}  {title}", text_color=color, anchor="w",
                         font=ctk.CTkFont(weight="bold")).grid(row=2 * i, column=0, sticky="w", padx=4, pady=(4, 0))
            ctk.CTkLabel(self.check_box, text=detail, anchor="w", justify="left", wraplength=640,
                         text_color=("gray25", "gray75")).grid(row=2 * i + 1, column=0, sticky="w", padx=(26, 4))
        blocked = bool(me.blocking(self._checks))
        try:
            act = me.active_month()
            opens = me.opens_on(act)
            self.active_lbl.configure(text=f"Active accounting month: {me.month_label(act)}  ·  Month-End opens "
                                           f"{opens.isoformat()}")
        except Exception:                                    # noqa: BLE001 — label only
            pass
        if closed:
            self.status.configure(text=f"🔒 CLOSED on {closed['closed_at'][:16]} — locked", text_color=BAD)
        elif blocked:
            self.status.configure(text="Open — fix the ✗ items first", text_color=WARN)
        else:
            self.status.configure(text="Open — ready for Month-End", text_color=OK)
        can_run = not (blocked or closed)
        self.run_btn.configure(state="disabled" if closed else "normal",       # a click explains what blocks it
                               fg_color=BRAND if can_run else ("gray60", "gray35"))
        rows = me.balance_summary(month) if closed else []
        self.bal_title.configure(text=f"Closing balances of {month} → opening of next month" if closed else
                                 "Closing balances (shown after Month-End)")
        self.bal_table.load([(w, n, kg(k) if k else "", money(a)) for w, k, a, n in rows])
        self._refresh_table()

    def _refresh_table(self):
        rows = me.get_closings()
        self.table.load([(r["month"], (r["closed_at"] or "")[:16], r.get("notes") or "") for r in rows],
                        iid_key=lambda n: rows[n]["month"])

    def _run(self):
        month = self._month()
        self.refresh()
        try:
            ok, why = me.eligibility(month)
        except db.ValidationError as e:
            ok, why = False, str(e)
        if not ok:
            messagebox.showwarning("Month-End", why, parent=self)
            return
        stop = me.blocking(self._checks)
        if stop:
            messagebox.showwarning("Month-End", "Month-End can't run yet:\n\n" +
                                   "\n\n".join(f"✗ {t}\n{d}" for _, t, d in stop), parent=self)
            return
        warns = [t for s, t, _ in self._checks if s is None]
        msg = (f"Run Month-End for {month}?\n\n"
               "• Everything dated in this month is LOCKED for the Main Warehouse, Finance, every Own Shop and "
               "salary advances — it can't be added to or changed afterwards\n"
               "• Main stock, each Own Shop's stock, shop dues, supplier payables and uncleared cheques are "
               "recorded as the balances carried into the next month\n"
               "(No backup archive is made — take a backup any time with 💾 Backup Database Now.)")
        if warns:
            msg += "\n\nWarnings:\n" + "\n".join(f"⚠ {w}" for w in warns)
        if not messagebox.askyesno("Month-End", msg, icon="warning", parent=self):
            return
        try:
            res = me.run_month_end(month)
        except (db.ValidationError, OSError) as e:
            messagebox.showwarning("Month-End", str(e), parent=self)
            self.refresh()
            return
        self.on_show()
        app = self.winfo_toplevel()
        if hasattr(app, "session_bar"):
            app.session_bar.refresh()
        if messagebox.askyesno("Month-End", f"{month} is closed ✓ ({res['closed_at'][:16]})\n\n"
                                            "Balances have been carried into the next month.\n"
                                            f"Active accounting month is now {me.month_label(me.active_month())} — "
                                            "Lorry Loading is open.\n\n"
                                            "Take a full backup now (choose any folder or USB drive)?", parent=self):
            self._backup()

    def _backup(self):
        import backup
        backup.ask_and_backup(self)

    def _export(self):
        month = self._month()
        folder = filedialog.askdirectory(parent=self, title=f"Choose a folder for the {month} Excel reports")
        if not folder:
            return
        try:
            self.configure(cursor="watch")
            self.update_idletasks()
            out = deps.with_install(self, lambda: me.export_month_reports(month, folder), "The month reports")
        except (db.ValidationError, reports.ReportError, OSError) as e:
            messagebox.showwarning("Export Month Reports", str(e), parent=self)
            return
        finally:
            self.configure(cursor="")
        if out and messagebox.askyesno("Export Month Reports", f"{month} reports saved ✓\n\n{out}\n\nOpen the folder?",
                                       parent=self):
            try:
                pr.open_file(out)
            except OSError:
                pass

    def _report_only(self):
        try:
            path = deps.with_install(self, lambda: reports.build_monthly_report(self._month()),
                                     "The Month-End Excel report")
        except (reports.ReportError, ValueError) as e:
            messagebox.showwarning("Month-End", str(e), parent=self)
            return
        try:
            pr.open_file(path)
        except OSError as e:
            messagebox.showwarning("Month-End", f"Saved {path}\nbut couldn't open it: {e}", parent=self)


class MonthEndReminder(ctk.CTkToplevel):
    """'Month-End Required' popup — at start-up and when a new session is started in a later calendar month."""

    def __init__(self, app, text):
        super().__init__(app)
        self.app = app
        self.title("Month-End Required")
        self.resizable(False, False)
        self.transient(app)
        self.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(self, text="⚠  Month-End Required", font=ctk.CTkFont(size=18, weight="bold"),
                     text_color=BAD).grid(row=0, column=0, sticky="w", padx=22, pady=(18, 6))
        ctk.CTkLabel(self, text=text, wraplength=460, justify="left", font=ctk.CTkFont(size=14)).grid(
            row=1, column=0, sticky="w", padx=22)
        ctk.CTkLabel(self, text="Lorry Loading stays blocked until it is done. You can still view reports and settle "
                                "bills.", wraplength=460, justify="left", text_color="gray").grid(
            row=2, column=0, sticky="w", padx=22, pady=(8, 0))
        btns = ctk.CTkFrame(self, fg_color="transparent")
        btns.grid(row=3, column=0, sticky="e", padx=22, pady=18)
        ctk.CTkButton(btns, text="Close", width=110, fg_color="transparent", border_width=1,
                      text_color=("gray20", "gray80"), command=self.destroy).pack(side="right")
        ctk.CTkButton(btns, text="Go to Month-End Now", width=190, fg_color=BRAND, hover_color=BRAND_HOVER,
                      font=ctk.CTkFont(weight="bold"), command=self._go).pack(side="right", padx=(0, 10))
        self.after(50, self._place)

    def _place(self):
        try:
            self.update_idletasks()
            x = self.app.winfo_rootx() + (self.app.winfo_width() - self.winfo_width()) // 2
            y = self.app.winfo_rooty() + (self.app.winfo_height() - self.winfo_height()) // 3
            self.geometry(f"+{max(x, 0)}+{max(y, 0)}")
            self.lift()
            self.focus_force()
            self.grab_set()
        except Exception:                                    # noqa: BLE001 — window closed meanwhile
            pass

    def _go(self):
        self.destroy()
        if hasattr(self.app, "show"):
            self.app.show("Month-End")


def show_reminder(app):
    """Show the popup when the calendar is already past the open accounting month. Returns True if shown."""
    try:
        text = me.reminder_text()
    except Exception:                                        # noqa: BLE001 — never block the app
        return False
    if text:
        MonthEndReminder(app, text)
        return True
    return False
