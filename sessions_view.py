"""Session End — replaces Global Day-End ('Complete Day-End' became 'Complete Session End').

A session is one delivery cycle: it can last 1, 2, 3 or more days (vans may come back days later).
Exactly one session is ACTIVE at a time; every bill, loading list, route reconciliation, inward
invoice, stock adjustment, settlement and session expense is tagged with it.

    Start Session  -> SES-00n opens, start date & time recorded automatically
    Complete Session End -> automatic check:
                              1. every route lorry of the session has been through Route Unload & Close
                              2. every reconciled bill has been processed in Finance > Route Sale
                                 Settlements (cash / cheque / due)
                              (+ nothing unsaved on other screens)
                            Anything pending blocks it, with a list of the routes / bills.
                            When clear: end date & time stamped, the session is locked, the Session
                            Excel report is written and the next session (SES-00n+1) opens automatically.
"""

import os
from tkinter import messagebox
import customtkinter as ctk

import database as db
import printing as pr
import reports
import deps
from ui_common import Table, title_font, section_font, money, kg, stat_card, BRAND, BRAND_HOVER

OK, BAD, WARN = "#2E7D32", "#C62828", "#B26A00"


class SessionsView(ctk.CTkFrame):
    def __init__(self, master, get_unsaved=None, open_reconciliation=None, on_session_changed=None,
                 open_settlements=None):
        super().__init__(master, fg_color="transparent")
        self.open_settlements = open_settlements
        self.get_unsaved = get_unsaved                # () -> list of "screen: message"
        self.open_reconciliation = open_reconciliation
        self.on_session_changed = on_session_changed
        self._st = None
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(5, weight=1)

        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        ctk.CTkLabel(head, text="Session End", font=title_font()).pack(side="left")
        ctk.CTkButton(head, text="Open Reports Folder", width=150, fg_color="transparent", border_width=1,
                      text_color=("gray20", "gray80"), command=self._open_folder).pack(side="right")
        ctk.CTkButton(head, text="Re-check", width=90, fg_color=BRAND, hover_color=BRAND_HOVER,
                      command=self.refresh).pack(side="right", padx=8)

        self.status_label = ctk.CTkLabel(self, text="", font=ctk.CTkFont(size=17, weight="bold"), anchor="w")
        self.status_label.grid(row=1, column=0, sticky="ew", pady=(0, 8))

        cards = ctk.CTkFrame(self, fg_color="transparent")
        cards.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        self.cards = {}
        for i, (k, t) in enumerate([("bills", "Bills"), ("net", "Net Sales (Rs.)"), ("ret", "Unloaded to WH (kg)"),
                                    ("exp", "Session Expenses (Rs.)"), ("pur", "Purchases (Rs.)"),
                                    ("col", "Collected (Rs.)")]):
            cards.grid_columnconfigure(i, weight=1, uniform="c")
            fr, lab = stat_card(cards, t)
            fr.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 8, 0))
            self.cards[k] = lab

        box = ctk.CTkFrame(self)
        box.grid(row=3, column=0, sticky="ew", pady=(0, 10))
        box.grid_columnconfigure(0, weight=1)
        self.box_title = ctk.CTkLabel(box, text="Before ending the session", font=section_font(), anchor="w")
        self.box_title.grid(row=0, column=0, sticky="w", padx=16, pady=(12, 4))
        self.checks = []
        for i in range(5):
            lab = ctk.CTkLabel(box, text="", anchor="w", justify="left", wraplength=660)
            lab.grid(row=i + 1, column=0, sticky="w", padx=16, pady=2)
            self.checks.append(lab)
        btns = ctk.CTkFrame(box, fg_color="transparent")
        btns.grid(row=1, column=1, rowspan=5, padx=16, pady=(0, 12), sticky="e")
        self.main_btn = ctk.CTkButton(btns, text="Complete Session End", width=230, height=44, fg_color=BRAND,
                                      hover_color=BRAND_HOVER, font=ctk.CTkFont(size=15, weight="bold"),
                                      command=self._main_action)
        self.main_btn.pack()
        self.recon_btn = ctk.CTkButton(btns, text="Go to Route Unload & Close", width=230, fg_color="#6B6B6B",
                                       hover_color="#4A4A4A", command=self._go_reconcile)
        self.recon_btn.pack(pady=(8, 0))
        self.settle_btn = ctk.CTkButton(btns, text="Open Route Sale Settlements", width=230, fg_color="#1F3A5F",
                                        hover_color="#16304F", command=self._go_settle)
        self.settle_btn.pack(pady=(6, 0))
        ctk.CTkLabel(box, text="", height=4).grid(row=7, column=0)

        ctk.CTkLabel(self, text="All sessions", font=section_font(), anchor="w").grid(row=4, column=0, sticky="ew",
                                                                                       pady=(4, 4))
        hist = ctk.CTkFrame(self, fg_color="transparent")
        hist.grid(row=5, column=0, sticky="nsew")
        hist.grid_columnconfigure(0, weight=1)
        hist.grid_rowconfigure(0, weight=1)
        self.hist = Table(hist, [
            ("no", "Session", 85, "center"), ("st", "Status", 70, "center"), ("start", "Started", 132, "center"),
            ("end", "Ended", 132, "center"), ("bills", "Bills", 52, "center"), ("net", "Net Sales", 112, "e"),
            ("exp", "Session Exp.", 105, "e"), ("rep", "Report", 170, "w")])
        self.hist.grid(row=0, column=0, sticky="nsew")
        self.hist.tree.bind("<Double-1>", lambda e: self._open_report())
        side = ctk.CTkFrame(hist, fg_color="transparent")
        side.grid(row=0, column=1, sticky="n", padx=(10, 0))
        ctk.CTkButton(side, text="Open Report", width=140, fg_color=BRAND, hover_color=BRAND_HOVER,
                      command=self._open_report).pack()
        ctk.CTkButton(side, text="Create / Re-create\nReport", width=140, fg_color="transparent", border_width=1,
                      text_color=("gray20", "gray80"), command=self._rebuild_report).pack(pady=6)

    # ------------------------------------------------------------------ #
    def on_show(self):
        self.refresh()

    def _set_check(self, i, ok, text):
        icon, color = {True: ("✓", OK), False: ("✗", BAD), None: ("⚠", WARN), "info": ("ℹ", "gray")}[ok]
        self.checks[i].configure(text=f"{icon}  {text}", text_color=color)

    def refresh(self):
        st = db.session_status()
        self._st = st
        for c in self.checks:
            c.configure(text="")
        if not st:
            self.status_label.configure(text="No active session — start a new one to enter bills and stock.",
                                        text_color=BAD)
            for lab in self.cards.values():
                lab.configure(text="—")
            self.box_title.configure(text="Start a new session")
            self._set_check(0, "info", f"The next session will be {db.preview_session_no()}. Its start date & time "
                                       "are recorded automatically.")
            self._set_check(1, "info", "While no session is active, bills, loading, route reconciliation, inward "
                                       "stock, adjustments and session expenses can't be saved.")
            self.main_btn.configure(text="▶  Start New Session", state="normal", fg_color=OK, hover_color="#1B5E20")
            self.recon_btn.pack_forget()
            self.settle_btn.pack_forget()
        else:
            ses = st["session"]
            span = ""
            if st["first_date"]:
                span = (f" · bills dated {st['first_date']}" if st["first_date"] == st["last_date"]
                        else f" · bills dated {st['first_date']} → {st['last_date']}")
            self.status_label.configure(text=f"{st['session_no']} · ACTIVE since {ses['started_at'][:16]}{span}",
                                        text_color=BRAND)
            self.cards["bills"].configure(text=f'{st["bills"]}  ({st["open"]} pending)')
            self.cards["net"].configure(text=money(st["net_sales"]))
            self.cards["ret"].configure(text=st.get("unload_text") or kg(st["unload_kg"]))
            self.cards["exp"].configure(text=money(st["expenses"]))
            self.cards["pur"].configure(text=money(st["purchases"]))
            self.cards["col"].configure(text=money(st["collected"]))
            self.box_title.configure(text=f"Automatic check before Complete Session End — {st['session_no']}")
            blocked = False
            if st["pending"]:
                blocked = True
                lst = "\n      ".join(f'{p["route"]}: {p["bills"]} bill(s) — {p["bill_nos"]}' for p in st["pending"])
                self._set_check(0, False, f"1. Lorries not yet unloaded & closed (Route Unload & Close):\n      {lst}")
                self.recon_btn.pack(pady=(8, 0))
            else:
                self._set_check(0, True, f'1. Every route lorry is unloaded & closed ({st["routes_closed"]} route(s)); '
                                         f'all {st["bills"]} bill(s) went to Finance.' if st["routes"] or st["bills"]
                                else "1. No lorries loaded and no bills in this session.")
                self.recon_btn.pack_forget()
            if st["unsettled_routes"]:
                blocked = True
                lst = "\n      ".join(f'{p["route"]}: {p["bills"]} bill(s), Rs. {money(p["value"])} — {p["bill_nos"]}'
                                      for p in st["unsettled_routes"])
                self._set_check(1, False, "2. Bills of closed routes not yet processed in Finance › Route Sale Settlements "
                                          f"(Cash / Cheque / Due):\n      {lst}")
                self.settle_btn.pack(pady=(6, 0))
            elif st.get("handover_pending"):
                blocked = True
                lst = "\n      ".join(f'{h["route"]} / SR {h["sr"]}: expected cash Rs. {money(h["expected"])} — '
                                      + ("re-verify (cash settled or session expenses changed after the handover was saved)"
                                         if h["state"] == "RECHECK" else "cash not yet verified")
                                      for h in st["handover_pending"])
                self._set_check(1, False, "2. Bills are settled, but the Route Cash Handover (SR's physical cash) is "
                                          "not saved for:\n      " + lst)
                self.settle_btn.pack(pady=(6, 0))
            else:
                self._set_check(1, True, "2. Every reconciled bill has been processed in Route Sale Settlements "
                                         "(Cash / Cheque / Due) and every route's cash handover is verified.")
                self.settle_btn.pack_forget()
            unsaved = self.get_unsaved() if self.get_unsaved else []
            if unsaved:
                blocked = True
                self._set_check(2, False, "Unsaved work in other screens — save or clear it first: " + "; ".join(unsaved))
            else:
                self._set_check(2, True, "No unsaved work in other screens.")
            nxt = db.preview_session_no()
            self._set_check(3, "info", f"Complete Session End stamps the end date & time, locks {st['session_no']} "
                                       f"(no more edits), writes Reports\\<month>\\Session_{st['session_no']}.xlsx and "
                                       f"opens {nxt} automatically.")
            self.main_btn.configure(text="■  Complete Session End" if not blocked else "Session End blocked",
                                    state="disabled" if blocked else "normal", fg_color=BRAND, hover_color=BRAND_HOVER)
        self._refresh_history()

    def _refresh_history(self):
        rows = db.get_sessions()
        self._sessions = {str(r["id"]): r for r in rows}
        out = []
        for r in rows:
            if r["status"] == "ACTIVE":
                live = db.session_status(r["id"])
                bills, net, exp = live["bills"], live["net_sales"], live["expenses"]
            else:
                bills, net, exp = r["bills"], r["net_sales"], r["expenses"]
            out.append((r["session_no"], r["status"].title(), r["started_at"][:16], (r["ended_at"] or "—")[:16],
                        bills, money(net), money(exp),
                        os.path.basename(r["report_path"]) if r["report_path"] else "—"))
        self.hist.load(out, iid_key=lambda n: str(rows[n]["id"]),
                       tag_fn=lambda n: "alert" if rows[n]["status"] == "ACTIVE" else None)

    def _go_settle(self):
        if self.open_settlements:
            self.open_settlements()

    def _go_reconcile(self):
        if self.open_reconciliation:
            self.open_reconciliation()

    def _changed(self):
        if self.on_session_changed:
            self.on_session_changed()

    # ---- start / end ----
    def _main_action(self):
        self.refresh()
        if self._st is None:
            self._start()
        elif str(self.main_btn.cget("state")) != "disabled":
            self._end()

    def _start(self, ask=True):
        nxt = db.preview_session_no()
        if ask and not messagebox.askyesno("Start Session", f"Start {nxt} now?\n\nAll new bills, loading lists, "
                                                            "reconciliations, stock entries and session expenses "
                                                            f"will belong to {nxt}.", parent=self):
            return
        try:
            ses = db.start_session()
        except db.ValidationError as e:
            messagebox.showwarning("Start Session", str(e), parent=self)
            return
        self.refresh()
        self._changed()
        messagebox.showinfo("Start Session", f"{ses['session_no']} started ✓\n{ses['started_at'][:16]}", parent=self)
        app = self.winfo_toplevel()
        if hasattr(app, "month_end_reminder"):          # new calendar month, previous Month-End not done yet
            app.month_end_reminder()

    def _end(self):
        st = self._st
        nxt = db.preview_session_no()
        if not messagebox.askyesno(
                "Complete Session End",
                f"Complete Session End for {st['session_no']} (started {st['session']['started_at'][:16]})?\n\n"
                f"Bills: {st['bills']}   Net sales: Rs. {money(st['net_sales'])}\n"
                f"Lorries: {st.get('loaded_text') or kg(st['loaded_kg'])} loaded, "
                f"{st.get('unload_text') or kg(st['unload_kg'])} unloaded back\n"
                f"Session expenses: Rs. {money(st['expenses'])}\n"
                f"Purchases: Rs. {money(st['purchases'])}\n\n"
                f"The end date & time will be stamped, {st['session_no']} will be LOCKED (no more edits), the "
                f"Session Excel report will be written and {nxt} will open automatically.",
                icon="warning", parent=self):
            return
        try:
            done = db.end_session(start_next=True)
        except db.ValidationError as e:
            messagebox.showwarning("Complete Session End", str(e), parent=self)
            self.refresh()
            return
        sid = done["id"]
        path, err = None, None
        try:
            path = deps.with_install(self, lambda: reports.build_session_report(sid), "The Session Excel report")
            db.set_session_report(sid, path)
        except reports.ReportError as e:
            err = str(e)
        self.refresh()
        self._changed()
        new = done.get("next")
        msg = (f"{done['session_no']} closed and locked ✓\nEnded {done['session']['ended_at'][:16]}\n\n"
               + (f"{new['session_no']} is now active (started {new['started_at'][:16]}).\n\n" if new else ""))
        if path:
            if messagebox.askyesno("Complete Session End", msg + f"Report saved:\n{path}\n\nOpen the report now?",
                                   parent=self):
                self._open(path)
        else:
            messagebox.showinfo("Complete Session End", msg + (f"The report couldn't be written:\n{err}\n"
                                "Use 'Create / Re-create Report' later." if err else ""), parent=self)

    # ---- reports ----
    def _open(self, path):
        try:
            pr.open_file(path)
        except OSError as e:
            messagebox.showwarning("Open", str(e), parent=self)

    def _open_folder(self):
        os.makedirs(reports.REPORT_DIR, exist_ok=True)
        self._open(reports.REPORT_DIR)

    def _selected(self):
        sid = self.hist.selected()
        if not sid:
            messagebox.showinfo("Report", "Select a session first.", parent=self)
        return sid

    def _open_report(self):
        sid = self._selected()
        if not sid:
            return
        path = self._sessions[sid]["report_path"]
        if not path or not os.path.isfile(path):
            if messagebox.askyesno("Report", "This session has no report file yet. Create it now?", parent=self):
                self._rebuild_report()
            return
        self._open(path)

    def _rebuild_report(self):
        sid = self._selected()
        if not sid:
            return
        try:
            path = deps.with_install(self, lambda: reports.build_session_report(int(sid)), "The Session Excel report")
        except reports.ReportError as e:
            messagebox.showwarning("Report", str(e), parent=self)
            return
        db.set_session_report(int(sid), path)
        self._refresh_history()
        self._open(path)
