"""
Dinith Farm - Meat Distribution Management
Run:  python main.py
"""

import os
import sys
from tkinter import messagebox

import customtkinter as ctk

import database as db
from ui_common import style_treeview, refresh_all_dropdowns, SessionBar, NotificationBar, BRAND, BRAND_HOVER
from products_view import ProductsView
from settings_view import SettingsView
from suppliers_view import SuppliersView
from inward_view import InwardView
from stock_view import StockView
from routes_view import RoutesView
from shops_view import ShopsView
from billing_view import BillingView
from loading_view import LoadingView
from unload_view import UnloadView
from ledger_view import LedgerView
from adjustments_view import AdjustmentsView
from stocklog_view import StockLogView
from sessions_view import SessionsView
from monthend_view import MonthEndView
from reports_center_view import ReportsCenterView
from salesreps_view import SalesRepsView

APP_NAME = "Dinith Farm"


class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title(f"{APP_NAME} — Meat Distribution")
        self.geometry("1150x700")
        self.minsize(1100, 640)
        self.after(0, self._maximise)
        try:                                     # taskbar / title-bar icon (Windows)
            import app_paths
            ico = os.path.join(app_paths.APP_DIR, "dinith_farm.ico")
            if os.path.exists(ico):
                self.iconbitmap(ico)
        except Exception:
            pass
        style_treeview()

        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        # ---- sidebar ----
        sidebar = ctk.CTkFrame(self, width=206, corner_radius=0, fg_color=BRAND)
        sidebar.grid(row=0, column=0, sticky="nsw")
        sidebar.grid_propagate(False)            # fixed width: long labels can't widen the sidebar
        sidebar.grid_columnconfigure(0, weight=1)
        sidebar.grid_rowconfigure(8, weight=1)       # row 8 = the scrolling page list: takes all spare height
        ctk.CTkLabel(sidebar, text=APP_NAME, text_color="white",
                     font=ctk.CTkFont(size=22, weight="bold")).grid(row=0, column=0, padx=24, pady=(18, 0))
        ctk.CTkLabel(sidebar, text="Meat Distribution", text_color="#F3D6D4").grid(row=1, column=0, pady=(0, 6))
        ctk.CTkButton(sidebar, text="Finance Module  ↗", height=36, corner_radius=8, fg_color="#1F3A5F",
                      hover_color="#16304F", font=ctk.CTkFont(size=14, weight="bold"),
                      command=self.open_finance).grid(row=2, column=0, sticky="ew", padx=14, pady=(2, 4))
        ctk.CTkButton(sidebar, text="Own Shops  ↗", height=36, corner_radius=8, fg_color="#00695C",
                      hover_color="#004D40", font=ctk.CTkFont(size=14, weight="bold"),
                      command=self.open_own_shops).grid(row=3, column=0, sticky="ew", padx=14, pady=(0, 4))
        ctk.CTkButton(sidebar, text="Staff & Payroll  ↗", height=36, corner_radius=8, fg_color="#3949AB",
                      hover_color="#283593", font=ctk.CTkFont(size=14, weight="bold"),
                      command=self.open_payroll).grid(row=4, column=0, sticky="ew", padx=14, pady=(0, 8))
        ctk.CTkButton(sidebar, text="Farm  ↗", height=36, corner_radius=8, fg_color="#2E7D32",
                      hover_color="#1B5E20", font=ctk.CTkFont(size=14, weight="bold"),
                      command=self.open_farm).grid(row=5, column=0, sticky="ew", padx=14, pady=(0, 4))
        ctk.CTkButton(sidebar, text="Live  ↗", height=36, corner_radius=8, fg_color="#D84315",
                      hover_color="#BF360C", font=ctk.CTkFont(size=14, weight="bold"),
                      command=self.open_live).grid(row=6, column=0, sticky="ew", padx=14, pady=(0, 4))
        ctk.CTkButton(sidebar, text="DILINI FARM  ↗", height=36, corner_radius=8, fg_color="#6A1B9A",
                      hover_color="#4A148C", font=ctk.CTkFont(size=14, weight="bold"),
                      command=self.open_dilini).grid(row=7, column=0, sticky="ew", padx=14, pady=(0, 8))
        self.dilini = None
        self.live = None
        self.farm = None
        self.payroll = None
        self.finance = None
        self.own_shops = None

        # ---- pages ----
        right = ctk.CTkFrame(self, fg_color="transparent")
        right.grid(row=0, column=1, sticky="nsew", padx=24, pady=(12, 20))
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(2, weight=1)
        self.session_bar = SessionBar(right, accent=BRAND, on_click=lambda: self.show("Session End"),
                                      button_text="Session End ›")
        self.session_bar.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self.alert_center = None
        self.notify_bar = NotificationBar(right, self.open_alerts, accent=BRAND)
        self.notify_bar.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        content = ctk.CTkFrame(right, fg_color="transparent")
        content.grid(row=2, column=0, sticky="nsew")
        content.grid_columnconfigure(0, weight=1)
        content.grid_rowconfigure(0, weight=1)

        self.stock = StockView(content)
        self.inward = InwardView(content, on_stock_changed=self.stock.refresh)
        self.adjustments = AdjustmentsView(content, on_stock_changed=self.stock.refresh)
        self.stocklog = StockLogView(content)
        self.stock.on_open_log = self.open_stock_log
        self.billing = BillingView(content, on_stock_changed=self.stock.refresh)
        self.loading = LoadingView(content, on_stock_changed=self.stock.refresh)
        self.ledger = LedgerView(content)
        self.reconcile = UnloadView(content, on_stock_changed=self.stock.refresh,
                                    on_ledger_changed=self.ledger.refresh)
        # every registry tells the whole app when its data changes (live refresh of all dropdowns)
        self.products = ProductsView(content, on_changed=self.data_changed)
        self.suppliers = SuppliersView(content, on_suppliers_changed=self.data_changed)
        self.routes = RoutesView(content, on_routes_changed=self.data_changed)
        self.shops = ShopsView(content, on_shops_changed=self.data_changed)
        self.settings = SettingsView(content, on_categories_changed=self.data_changed)
        self.sessions = SessionsView(content, get_unsaved=self._unsaved_list,
                                     open_reconciliation=lambda: self.show("Route Unload & Close"),
                                     on_session_changed=self.session_changed,
                                     open_settlements=self.open_settlements)
        self.monthend = MonthEndView(content)
        # Live default-price sync: a Product Registry price change reaches every open entry screen at once
        db.add_price_listener(self._prices_changed)
        self.reports_center = ReportsCenterView(content)
        self.salesreps = SalesRepsView(content, on_changed=self.data_changed)

        sections = [
            ("STOCK", {"Main Stock": self.stock, "Inward Stock": self.inward,
                       "Stock Adjustments": self.adjustments, "Stock Log": self.stocklog}),
            ("SALES", {"Lorry Loading": self.loading, "Order Entry / Billing": self.billing,
                       "Route Unload & Close": self.reconcile, "Shop Ledgers": self.ledger}),
            ("REPORTS", {"Reports Center": self.reports_center}),
            ("CLOSING", {"Session End": self.sessions, "Month-End": self.monthend}),
            ("REGISTRY", {"Product Registry": self.products, "Supplier Registry": self.suppliers,
                          "Route Registry": self.routes, "Shop Registry": self.shops,
                          "Sales Reps (SR)": self.salesreps}),
            ("", {"Settings": self.settings}),
        ]
        self.pages, self.nav_buttons = {}, {}
        # navigation scrolls if the window is too short to show every screen
        nav = ctk.CTkScrollableFrame(sidebar, fg_color=BRAND, corner_radius=0,
                                     scrollbar_button_color=BRAND_HOVER, scrollbar_button_hover_color="#6E1611")
        nav.grid(row=8, column=0, sticky="nsew")
        nav.grid_columnconfigure(0, weight=1)
        nav.grid_columnconfigure(0, weight=1)
        row = 0
        for title, pages in sections:
            if title:
                ctk.CTkLabel(nav, text=title, text_color="#F3D6D4", anchor="w",
                             font=ctk.CTkFont(size=11, weight="bold")).grid(
                    row=row, column=0, sticky="ew", padx=14, pady=(8, 0))
            else:
                ctk.CTkFrame(nav, height=1, fg_color="#D9706A").grid(row=row, column=0, sticky="ew",
                                                                     padx=8, pady=(10, 4))
            row += 1
            for name, page in pages.items():
                page.grid(row=0, column=0, sticky="nsew")
                self.pages[name] = page
                btn = ctk.CTkButton(nav, text=name, anchor="w", height=31, corner_radius=8, width=170,
                                    fg_color="transparent", hover_color=BRAND_HOVER, text_color="white",
                                    command=lambda n=name: self.show(n))
                btn.grid(row=row, column=0, sticky="ew", padx=2, pady=1)
                self.nav_buttons[name] = btn
                row += 1

        ctk.CTkOptionMenu(sidebar, values=["Light", "Dark", "System"], width=150,
                          fg_color=BRAND_HOVER, button_color=BRAND_HOVER, button_hover_color="#6E1611",
                          command=self._set_mode).grid(row=9, column=0, padx=24, pady=(8, 6))
        ctk.CTkButton(sidebar, text="💾 Backup Now", height=32, corner_radius=8, fg_color="#6E1611",
                      hover_color="#4A0E0B", font=ctk.CTkFont(weight="bold"),
                      command=self.backup_now).grid(row=10, column=0, sticky="ew", padx=24, pady=(0, 6))
        ctk.CTkButton(sidebar, text="🔒 Logout / Lock App", height=32, corner_radius=8, fg_color="#6E1611",
                      hover_color="#4A0E0B", font=ctk.CTkFont(weight="bold"),
                      command=self.lock_app).grid(row=11, column=0, sticky="ew", padx=24, pady=(0, 14))

        self.current = None
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.show("Main Stock")
        # startup login: nothing can be used until the user signs in
        from login import LockScreen
        self.lock_screen = LockScreen(self, on_unlock=self._unlocked)
        self.lock_screen.show(startup=True)

    def _unsaved(self, page):
        fn = getattr(page, "unsaved_message", None)
        return fn() if fn else None

    def _unsaved_list(self):
        return [f"{n}: {m}" for n, p in self.pages.items() if (m := self._unsaved(p))]

    def _on_close(self):
        pending = [(n, m) for n, p in self.pages.items() if (m := self._unsaved(p))]
        if self.own_shops is not None and self.own_shops.winfo_exists() and (m := self.own_shops.unsaved()):
            pending.append(("Own Shops", m))
        if pending:
            text = "\n".join(f"• {n}: {m}" for n, m in pending)
            if not messagebox.askyesno("Unsaved work", f"{text}.\n\nClose the app anyway? Unsaved entries will be lost.",
                                       icon="warning", parent=self):
                if pending[0][0] in self.pages:
                    self.show(pending[0][0], check=False)
                return
        self.destroy()

    def lock_app(self):
        """Logout / Lock App: cover everything with the login screen (module windows are hidden meanwhile)."""
        self.lock_screen.show()

    def _unlocked(self):
        if self.current and hasattr(self.pages[self.current], "on_show"):
            self.pages[self.current].on_show()
        self.session_bar.refresh()
        if not getattr(self, "_backup_checked", False):      # once per start of the app, right after login
            self._backup_checked = True
            self.after(400, self._backup_reminder)
            self.after(900, self.month_end_reminder)

    def backup_now(self):
        import backup
        if backup.ask_and_backup(self):
            self.refresh_backup_info()

    def refresh_backup_info(self):
        try:
            self.settings._load_backup_files()
        except Exception:
            pass

    def month_end_reminder(self):
        """'Month-End Required' popup when the calendar is already past the open accounting month."""
        import monthend_view
        monthend_view.show_reminder(self)

    def _backup_reminder(self):
        import backup
        try:
            st = backup.backup_status()
        except Exception:                                    # never block the start of the app
            return
        if st["due"]:
            BackupReminder(self, st)

    def _maximise(self):
        try:
            self.state("zoomed")        # start maximised on Windows
        except Exception:
            pass                        # not supported on some Linux desktops

    def open_stock_log(self, product_id):
        self.stocklog.show_product(product_id)
        self.show("Stock Log")
        self.stocklog.show_product(product_id)

    def _prices_changed(self, changes):
        """Buying / selling price edited in the Product Registry: the entry screens pre-fill the new default
        (Inward GRN, Billing, Route Unload & Close, Stock Adjustments / Count Correction). Saved entries and past
        sessions keep the prices locked on their own lines."""
        for page in (self.inward, self.billing, self.reconcile, self.adjustments, self.loading):
            fn = getattr(page, "on_prices_changed", None) or getattr(page, "reload_sources", None)
            if fn:
                try:
                    fn(changes) if fn.__name__ == "on_prices_changed" else fn()
                except Exception as e:
                    print(f"price sync {type(page).__name__}: {e}")

    def data_changed(self):
        """A product, supplier, route, shop, SR or category was added / edited / deleted:
        reload the lists on every screen and re-check every dropdown — no restart needed."""
        refreshers = [
            (self.stock, "reload_categories"), (self.inward, "reload_sources"),
            (self.adjustments, "reload_sources"), (self.stocklog, "refresh_lists"),
            (self.billing, "reload_sources"), (self.loading, "on_show"), (self.ledger, "on_show"),
            (self.reconcile, "refresh_lists"), (self.reports_center, "on_show"),
            (self.products, "reload_categories"), (self.suppliers, "refresh"), (self.routes, "on_show"),
            (self.shops, "reload_routes"), (self.salesreps, "refresh"), (self.settings, "refresh"),
        ]
        for page, method in refreshers:
            fn = getattr(page, method, None)
            if fn:
                try:
                    fn()
                except Exception as e:      # one screen failing must not stop the others refreshing
                    print(f"refresh {type(page).__name__}.{method}: {e}")
        refresh_all_dropdowns()
        self.session_bar.refresh()
        self.notify_bar.refresh()
        self._refresh_finance()

    def session_changed(self):
        """A session was started / ended: every screen and both banners refresh."""
        self.data_changed()
        if self.finance is not None and self.finance.winfo_exists():
            self.finance.session_bar.refresh()

    # ---- Finance & Accounts window ----
    def open_finance(self):
        """Open the separate Finance & Accounts window (or bring it to the front)."""
        if self.finance is not None and self.finance.winfo_exists():
            self.finance.deiconify()
            self.finance.lift()
            self.finance.focus_force()
            self.finance.refresh_current()
            return
        from finance_window import FinanceWindow
        self.finance = FinanceWindow(self, on_data_changed=self._finance_changed,
                                     open_sessions=self._sessions_from_finance, open_alerts=self.open_alerts)
        self.finance.after(200, self.finance.lift)

    def open_live(self):
        """Live (Chicken & Pork processing runs): a standalone window (own live_* tables, no links to other data)."""
        if self.live is not None and self.live.winfo_exists():
            self.live.deiconify(); self.live.lift(); self.live.focus_force(); self.live.refresh_all(); return
        from live_window import LiveWindow
        self.live = LiveWindow(self)
        self.live.after(200, self.live.lift)

    def open_dilini(self):
        """DILINI FARM (SH-0024): a standalone window (own dilini_* tables; Products / Live are only read)."""
        if self.dilini is not None and self.dilini.winfo_exists():
            self.dilini.deiconify(); self.dilini.lift(); self.dilini.focus_force(); self.dilini.refresh_all(); return
        from dilini_window import DiliniWindow
        self.dilini = DiliniWindow(self)
        self.dilini.after(200, self.dilini.lift)

    def open_farm(self):
        """Farm Management: a standalone window (own farm_* tables, no links to company data)."""
        if self.farm is not None and self.farm.winfo_exists():
            self.farm.deiconify(); self.farm.lift(); self.farm.focus_force(); self.farm.refresh_all(); return
        from farm_window import FarmWindow
        self.farm = FarmWindow(self)
        self.farm.after(200, self.farm.lift)

    def open_payroll(self):
        """Open the separate Staff & Payroll window (or bring it to the front)."""
        if self.payroll is not None and self.payroll.winfo_exists():
            self.payroll.deiconify()
            self.payroll.lift()
            self.payroll.focus_force()
            self.payroll.refresh_all()
            return
        from payroll_window import PayrollWindow
        self.payroll = PayrollWindow(self, on_data_changed=self._payroll_changed)
        self.payroll.after(200, self.payroll.lift)

    def _payroll_changed(self):
        page = getattr(self, "salesreps", None)       # new SR profiles appear in the SR list
        if page is not None:
            try:
                page.on_show() if hasattr(page, "on_show") else page.refresh()
            except Exception as e:
                print("refresh after payroll:", e)

    def open_own_shops(self):
        """Open the separate Own Shops window (or bring it to the front)."""
        if self.own_shops is not None and self.own_shops.winfo_exists():
            self.own_shops.deiconify()
            self.own_shops.lift()
            self.own_shops.focus_force()
            self.own_shops.show_lobby() if not self.own_shops.shop else self.own_shops.refresh_stock()
            return
        from own_shops_window import OwnShopsWindow
        self.own_shops = OwnShopsWindow(self, on_data_changed=self._own_shops_changed)
        self.own_shops.after(200, self.own_shops.lift)

    def _own_shops_changed(self):
        # transfers change Main Warehouse stock; supplier deliveries add GRNs
        for name in ("stock", "stocklog", "inward"):
            page = getattr(self, name, None)
            if page is None:
                continue
            try:
                page.on_show() if hasattr(page, "on_show") else page.refresh()
            except Exception as e:
                print("refresh after own shops:", e)

    def open_alerts(self, tab=None):
        """Open the Alert Center (or bring it forward) on a category tab."""
        if self.alert_center is None or not self.alert_center.winfo_exists():
            from alert_center import AlertCenter
            self.alert_center = AlertCenter(self, on_changed=self.data_changed)
        else:
            self.alert_center.refresh()
        self.alert_center.show_tab(tab or "cheques")

    def open_settlements(self):
        self.open_finance()

        def go():
            self.finance.show("Route Sale Settlements")
            st = db.session_status() if db.get_active_session() else None
            if st and not st["unsettled_routes"] and st.get("handover_pending"):
                self.finance.pages["Route Sale Settlements"].show_cash_handover()
        self.after(250, go)

    def _sessions_from_finance(self):
        self.lift()
        self.focus_force()
        self.show("Session End")

    def _finance_changed(self):
        # payments change shop ledger balances shown in the main app
        for page in (self.ledger, self.shops):
            try:
                page.on_show() if hasattr(page, "on_show") else page.refresh()
            except Exception as e:
                print("refresh after finance:", e)

    def _refresh_finance(self):
        if self.finance is not None and self.finance.winfo_exists():
            try:
                self.finance.refresh_current()
            except Exception as e:
                print("finance refresh:", e)

    def _categories_changed(self):
        self.products.reload_categories()
        self.stock.reload_categories()

    def _reps_changed(self):
        self.billing.reload_sources()

    def _routes_changed(self):
        self.shops.reload_routes()
        self.billing.reload_sources()

    def show(self, name, check=True):
        if check and self.current and self.current != name:
            msg = self._unsaved(self.pages[self.current])
            if msg and messagebox.askyesno(
                    "Not saved yet", f"{msg}.\n\nStay on {self.current} to save it?\n\n"
                    "(Choose No to leave — your entries stay there until you come back.)",
                    icon="warning", parent=self):
                return
        self.current = name
        page = self.pages[name]
        if hasattr(page, "on_show"):
            page.on_show()          # reload data so every screen is always current
        page.tkraise()
        self.session_bar.refresh()
        for n, btn in self.nav_buttons.items():
            btn.configure(fg_color=BRAND_HOVER if n == name else "transparent")

    def _set_mode(self, mode):
        ctk.set_appearance_mode(mode)
        style_treeview()


class BackupReminder(ctk.CTkToplevel):
    """Daily Backup Reminder (non-blocking): shown after login when no backup was taken today."""

    def __init__(self, master, status):
        super().__init__(master)
        self.app = master
        self.title("Daily Backup Reminder")
        self.geometry("560x270")
        self.resizable(False, False)
        self.transient(master)
        try:
            master.update_idletasks()
            x = master.winfo_rootx() + max((master.winfo_width() - 560) // 2, 0)
            y = master.winfo_rooty() + max((master.winfo_height() - 270) // 3, 0)
            self.geometry(f"560x270+{x}+{y}")
        except Exception:
            pass
        if status["last"]:
            msg = (f"You haven\u2019t backed up your data since {status['last']} ({status['days']} day"
                   f"{'s' if status['days'] != 1 else ''} ago).")
        else:
            msg = "You haven\u2019t taken a backup of your data yet."
        ctk.CTkLabel(self, text="⚠ Backup Warning", font=ctk.CTkFont(size=20, weight="bold"),
                     text_color="#C62828").pack(anchor="w", padx=22, pady=(18, 6))
        ctk.CTkLabel(self, text=msg + " Taking a daily backup keeps all your records safe.",
                     font=ctk.CTkFont(size=14), wraplength=510, justify="left").pack(anchor="w", padx=22)
        ctk.CTkLabel(self, text="Save it anywhere — Desktop, D: drive or a USB flash drive.", text_color="gray").pack(
            anchor="w", padx=22, pady=(6, 0))
        b = ctk.CTkFrame(self, fg_color="transparent")
        b.pack(anchor="w", padx=22, pady=(18, 16))
        ctk.CTkButton(b, text="💾 Backup Now (Choose Location)", width=250, height=42, fg_color=BRAND,
                      hover_color=BRAND_HOVER, font=ctk.CTkFont(size=14, weight="bold"),
                      command=self._backup).pack(side="left")
        ctk.CTkButton(b, text="Close / Remind Me Later", width=190, height=42, fg_color="transparent", border_width=1,
                      text_color=("gray20", "gray80"), command=self.destroy).pack(side="left", padx=12)
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.after(150, self.lift)

    def _backup(self):
        import backup
        self.withdraw()                                     # the Save dialog belongs to the main window
        res = backup.ask_and_backup(self.app)
        if res:
            self.destroy()
            self.app.refresh_backup_info()
        else:
            self.deiconify()
            self.lift()


def _log_errors_to_file():
    """Started with pythonw.exe (no console): send errors to logs\\error.log instead of nowhere."""
    import app_paths
    if sys.stderr is None or sys.stdout is None:
        os.makedirs(app_paths.LOG_DIR, exist_ok=True)
        log = open(os.path.join(app_paths.LOG_DIR, "error.log"), "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stderr = log


if __name__ == "__main__":
    _log_errors_to_file()
    import app_paths
    problem = app_paths.check_writable()
    if problem:
        import tkinter as _tk
        r = _tk.Tk()
        r.withdraw()
        messagebox.showerror("Dinith Farm", problem, parent=r)
        r.destroy()
        sys.exit(1)
    ctk.set_appearance_mode("Light")
    ctk.set_default_color_theme("blue")
    db.init_db()
    App().mainloop()
