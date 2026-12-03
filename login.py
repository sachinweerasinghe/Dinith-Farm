"""Single-user login: a full-window lock screen over the main window.

Shown at startup (before anything can be used) and by 'Logout / Lock App'. While it is up, the Finance, Own Shops,
Payroll and other pop-up windows are hidden; after a correct username + password everything comes back exactly as
it was. There are no roles: the one user has full access to every screen and module.
"""

import customtkinter as ctk

import database as db

BRAND = "#B3261E"
BRAND_HOVER = "#8C1D17"
ERROR = "#D32F2F"


class LockScreen(ctk.CTkFrame):
    def __init__(self, app, on_unlock=None):
        super().__init__(app, corner_radius=0, fg_color=("#8C1D17", "#3A0D0A"))
        self.app = app
        self.on_unlock = on_unlock
        self._hidden = []
        card = ctk.CTkFrame(self, corner_radius=18, width=400, fg_color=("white", "#242424"),
                            bg_color=("#8C1D17", "#3A0D0A"))
        card.place(relx=0.5, rely=0.5, anchor="center")
        ctk.CTkLabel(card, text="Dinith Farm", font=ctk.CTkFont(size=28, weight="bold"), text_color=BRAND).pack(
            padx=50, pady=(34, 0))
        ctk.CTkLabel(card, text="Meat Distribution", text_color="gray").pack()
        self.subtitle = ctk.CTkLabel(card, text="Sign in to continue", font=ctk.CTkFont(size=14, weight="bold"))
        self.subtitle.pack(pady=(18, 10))
        ctk.CTkLabel(card, text="Username", anchor="w").pack(fill="x", padx=50)
        self.user = ctk.CTkEntry(card, width=300, height=36)
        self.user.pack(padx=50, pady=(0, 10))
        ctk.CTkLabel(card, text="Password", anchor="w").pack(fill="x", padx=50)
        self.pw = ctk.CTkEntry(card, width=300, height=36, show="•")
        self.pw.pack(padx=50)
        self.show_pw = ctk.CTkCheckBox(card, text="Show Password", command=self._toggle, checkbox_width=18,
                                       checkbox_height=18, fg_color=BRAND, hover_color=BRAND_HOVER)
        self.show_pw.pack(anchor="w", padx=50, pady=(8, 0))
        self.error = ctk.CTkLabel(card, text="", text_color=ERROR, font=ctk.CTkFont(weight="bold"))
        self.error.pack(pady=(8, 0))
        ctk.CTkButton(card, text="Login", width=300, height=40, fg_color=BRAND, hover_color=BRAND_HOVER,
                      font=ctk.CTkFont(size=15, weight="bold"), command=self._login).pack(padx=50, pady=(4, 10))
        self.hint = ctk.CTkLabel(card, text="", text_color="gray", font=ctk.CTkFont(size=11), wraplength=300)
        self.hint.pack(padx=50, pady=(0, 26))
        for w in (self.user, self.pw):
            w.bind("<Return>", lambda e: self._login())
            w.bind("<KP_Enter>", lambda e: self._login())
            w.bind("<Key>", lambda e: self.error.configure(text=""), add="+")

    # ------------------------------------------------------------------ #
    def show(self, startup=False):
        """Cover the whole main window and hide every other window of the app."""
        self._hidden = []
        for w in self.app.winfo_children():
            if isinstance(w, ctk.CTkToplevel) and w.winfo_exists() and w.winfo_viewable():
                w.withdraw()
                self._hidden.append(w)
        self.subtitle.configure(text="Sign in to continue" if startup else "🔒 App locked — sign in to continue")
        self.hint.configure(text="First time? Username admin, password 1234 — change it in Settings › Account & "
                                 "Backup." if db.is_default_password() else "")
        acc = db.get_account()
        self.user.delete(0, "end")
        if acc and not startup:
            self.user.insert(0, acc["username"])
        self.pw.delete(0, "end")
        self.error.configure(text="")
        self.show_pw.deselect()
        self.pw.configure(show="•")
        self.place(relx=0, rely=0, relwidth=1, relheight=1)
        self.lift()
        self.after(50, self._grab)

    def _grab(self):
        try:
            self.grab_set()                       # nothing behind the lock screen can be clicked or typed into
        except Exception:
            self.after(100, self._grab)
            return
        (self.pw if self.user.get() else self.user).focus_set()

    def _toggle(self):
        self.pw.configure(show="" if self.show_pw.get() else "•")

    def _login(self):
        if not db.verify_login(self.user.get(), self.pw.get()):
            self.error.configure(text="Invalid Username or Password")
            self.pw.delete(0, "end")
            self.pw.focus_set()
            return
        try:
            self.grab_release()
        except Exception:
            pass
        self.place_forget()
        for w in self._hidden:
            if w.winfo_exists():
                w.deiconify()
        self._hidden = []
        if self.on_unlock:
            self.on_unlock()
