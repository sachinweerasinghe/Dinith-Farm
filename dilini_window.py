"""DILINI FARM (SH-0024) — its own window, like Farm and Live.

Sections: Direct Loading to Dilini Farm (Channel 1) · Live Module Dispatches — LD-001 (Channel 2) ·
Dilini Farm Finance Ledger · Dilini Farm Reports. The bar under the title shows Dilini Farm's own working date
with 'Close Dilini Farm Day'. Uses only dilini_db (dilini_* tables; Products / SH-0024 / Live are read-only).
"""
import os
from datetime import date
from tkinter import filedialog, messagebox
import customtkinter as ctk

import dilini_db as dd
from database import ValidationError
import database as _db
from ui_common import apply_unit, read_qty, Table, DateEntry, SearchSelect, AutoCompleteEntry, title_font, section_font, money, stat_card, style_treeview, \
    add_input_rule, show_invalid, DANGER, DANGER_HOVER

PURPLE = "#6A1B9A"
PURPLE_HOVER = "#4A148C"
LIGHT = ("#F3E5F5", "#2E2236")
LOSS = "#C62828"
SECTIONS = ("Direct Loading to Dilini Farm", "Live Dispatches — LD-001", "Dilini Farm Finance Ledger",
            "Dilini Farm Reports")
ICONS = {SECTIONS[0]: "🚚", SECTIONS[1]: "🐔", SECTIONS[2]: "📒", SECTIONS[3]: "📊"}


def _btn(master, text, cmd, width=120, danger=False, ghost=False, **kw):
    if ghost:
        return ctk.CTkButton(master, text=text, width=width, command=cmd, fg_color="transparent", border_width=1,
                             text_color=("gray20", "gray80"), **kw)
    return ctk.CTkButton(master, text=text, width=width, command=cmd, fg_color=DANGER if danger else PURPLE,
                         hover_color=DANGER_HOVER if danger else PURPLE_HOVER, **kw)


def _seg(master, values, command=None):
    s = ctk.CTkSegmentedButton(master, values=values, selected_color=PURPLE, selected_hover_color=PURPLE_HOVER,
                               command=command)
    s.set(values[0])
    return s


def _set(entry, value):
    if entry.get():
        entry.delete(0, "end")
    if value not in (None, ""):
        entry.insert(0, str(value))


def _f(v):
    try:
        return float(str(v).replace(",", "")) if str(v).strip() else None
    except ValueError:
        return None


def _open_file(win, path, what="file"):
    if messagebox.askyesno("DILINI FARM", f"Saved:\n{path}\n\nOpen the {what} now?", parent=win):
        try:
            import printing as _pr
            _pr.open_file(path)
        except Exception as e:                 # noqa: BLE001
            messagebox.showwarning("DILINI FARM", f"Couldn't open the file:\n{e}", parent=win)


class ConfirmDialog(ctk.CTkToplevel):
    def __init__(self, master, title, text, ok_text):
        super().__init__(master)
        self.result = False
        self.title(title)
        self.resizable(False, False)
        self.transient(master)
        ctk.CTkLabel(self, text=title, font=ctk.CTkFont(size=17, weight="bold"), text_color=PURPLE).pack(
            anchor="w", padx=22, pady=(18, 6))
        ctk.CTkLabel(self, text=text, wraplength=470, justify="left", font=ctk.CTkFont(size=14)).pack(
            anchor="w", padx=22)
        b = ctk.CTkFrame(self, fg_color="transparent")
        b.pack(anchor="e", padx=22, pady=18)
        _btn(b, "Cancel", self.destroy, width=100, ghost=True).pack(side="right")
        _btn(b, ok_text, self._ok, width=180, font=ctk.CTkFont(weight="bold")).pack(side="right", padx=(0, 8))
        self.bind("<Escape>", lambda e: self.destroy())
        self.after(50, self._grab)

    def _grab(self):
        try:
            self.update_idletasks()
            m = self.master
            self.geometry(f"+{m.winfo_rootx() + (m.winfo_width() - self.winfo_width()) // 2}"
                          f"+{m.winfo_rooty() + (m.winfo_height() - self.winfo_height()) // 3}")
            self.lift()
            self.grab_set()
            self.focus_force()
        except Exception:                      # noqa: BLE001
            pass

    def _ok(self):
        self.result = True
        self.destroy()

    @classmethod
    def ask(cls, master, title, text, ok_text):
        d = cls(master, title, text, ok_text)
        master.wait_window(d)
        return d.result


# =========================================================================== #
# Window
# =========================================================================== #
class DiliniWindow(ctk.CTkToplevel):
    def __init__(self, master):
        super().__init__(master)
        dd.init()                                       # dilini_* tables only
        info = dd.shop_info()
        self.title(f"{info['name']} ({dd.SHOP_CODE})")
        self.geometry("1360x820")
        self.minsize(1180, 680)
        self.after(0, self._maximise)
        style_treeview()
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(2, weight=1)
        top = ctk.CTkFrame(self, fg_color=PURPLE, corner_radius=0, height=58)
        top.grid(row=0, column=0, columnspan=2, sticky="ew")
        top.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(top, text=f"{info['name']} ({dd.SHOP_CODE})", text_color="white",
                     font=ctk.CTkFont(size=22, weight="bold")).grid(row=0, column=0, padx=20, pady=10)
        ctk.CTkLabel(top, text=f"Direct loading + Live destination {dd.DEST_CODE}"
                               + (f" ({info['dest_name']})" if info["dest_name"] else "")
                               + " · own ledger & reports", text_color="#E1BEE7").grid(row=0, column=1, sticky="w")
        self.head_right = ctk.CTkLabel(top, text="", text_color="white", font=ctk.CTkFont(size=15, weight="bold"))
        self.head_right.grid(row=0, column=2, padx=20)
        bar = ctk.CTkFrame(self, fg_color=LIGHT, corner_radius=0, height=50)
        bar.grid(row=1, column=0, columnspan=2, sticky="ew")
        bar.grid_columnconfigure(1, weight=1)
        self.day_lbl = ctk.CTkLabel(bar, text="", font=ctk.CTkFont(size=17, weight="bold"), text_color=PURPLE)
        self.day_lbl.grid(row=0, column=0, padx=(20, 14), pady=8)
        self.day_info = ctk.CTkLabel(bar, text="", text_color=("gray25", "gray75"))
        self.day_info.grid(row=0, column=1, sticky="w")
        _btn(bar, "↺ Re-open last closed day", self.reopen_day, width=180, ghost=True).grid(row=0, column=2, padx=6)
        self.close_btn = _btn(bar, "✔ Close Dilini Farm Day", self.close_day, width=260,
                              font=ctk.CTkFont(size=14, weight="bold"))
        self.close_btn.grid(row=0, column=3, padx=(0, 20), pady=8)
        nav = ctk.CTkFrame(self, width=260, corner_radius=0)
        nav.grid(row=2, column=0, sticky="ns")
        nav.grid_propagate(False)
        nav.grid_columnconfigure(0, weight=1)
        self.nav_buttons = {}
        for i, name in enumerate(SECTIONS):
            b = ctk.CTkButton(nav, text=f"{ICONS[name]}  {name}", anchor="w", height=44, corner_radius=8,
                              fg_color="transparent", text_color=("gray15", "gray90"), hover_color=LIGHT,
                              font=ctk.CTkFont(size=14), command=lambda n=name: self.show(n))
            b.grid(row=i, column=0, sticky="ew", padx=10, pady=(14 if i == 0 else 3, 3))
            self.nav_buttons[name] = b
        ctk.CTkLabel(nav, text="Products, shop SH-0024 and the Live runs are only read here — Dilini Farm's "
                               "loadings and book are kept in their own tables.", text_color="gray",
                     wraplength=230, justify="left").grid(row=10, column=0, sticky="w", padx=14, pady=(20, 0))
        body = ctk.CTkFrame(self, fg_color="transparent")
        body.grid(row=2, column=1, sticky="nsew", padx=14, pady=12)
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(0, weight=1)
        self.panels = {SECTIONS[0]: DirectPanel(body, self), SECTIONS[1]: LivePanel(body, self),
                       SECTIONS[2]: LedgerPanel(body, self), SECTIONS[3]: ReportsPanel(body, self)}
        for p in self.panels.values():
            p.grid(row=0, column=0, sticky="nsew")
        self.current = None
        self.refresh_all()
        self.show(SECTIONS[0])

    def _maximise(self):
        try:
            self.state("zoomed")
        except Exception:
            pass

    def show(self, name):
        self.current = name
        for n, b in self.nav_buttons.items():
            on = n == name
            b.configure(fg_color=PURPLE if on else "transparent", text_color="white" if on else ("gray15", "gray90"),
                        hover_color=PURPLE_HOVER if on else LIGHT)
        p = self.panels[name]
        p.tkraise()
        p.refresh()

    def refresh_all(self):
        try:
            dd.sync_live()                            # pull LD-001 dispatches from Live (read-only) into the book
        except Exception:                             # noqa: BLE001 — never block the window
            pass
        t = dd.ledger_totals()
        self.head_right.configure(text=f"Balance due Rs. {money(t['balance'])}")
        self.update_day_bar()
        if self.current:
            self.panels[self.current].refresh()

    def update_day_bar(self):
        d = dd.open_date()
        n = dd.day_entries(d)
        behind = (date.today() - date.fromisoformat(d)).days
        self.day_lbl.configure(text=f"📅 Dilini Farm Working Date:  {d}  (Open)")
        self.day_info.configure(text=f"System date {date.today().isoformat()}   ·   {n} loading line(s) on {d}"
                                     + (f"   ·   {behind} day(s) behind today" if behind > 0 else ""))
        self.close_btn.configure(text=f"✔ Close Dilini Farm Day {d}")

    def close_day(self):
        d = dd.open_date()
        if d > date.today().isoformat():
            messagebox.showinfo("Close Dilini Farm Day", f"{d} hasn't come yet — it can be closed on or after {d}.",
                                parent=self)
            return
        nxt = dd._next(d)
        n = dd.day_entries(d)
        if n:
            text = (f"Are you sure you want to close Dilini Farm Day {d} and advance to {nxt}?\n\n"
                    f"{n} loading line(s) on {d} will be locked.")
            ok = "Yes, Close Day"
        else:
            text = (f"Nothing was loaded to Dilini Farm on {d}.\n\nAre you sure you want to close Dilini Farm Day "
                    f"{d} as a Holiday / No-Entry Day and advance to {nxt}?")
            ok = "Yes, Close Empty Day"
        if not ConfirmDialog.ask(self, "Close Dilini Farm Day", text, ok):
            return
        if not ConfirmDialog.ask(self, "Close Dilini Farm Day — confirm again",
                                 f"Please confirm once more: close {d}? (Re-open is possible from the bar.)",
                                 f"Close {d}"):
            return
        try:
            res = dd.close_day()
        except ValidationError as e:
            show_invalid(self, "Close Dilini Farm Day", e)
            return
        self.refresh_all()
        messagebox.showinfo("Close Dilini Farm Day", f"Dilini Farm Day {res['date']} closed ✓ ({res['status']}).\n"
                                                     f"Working date is now {res['next']}.", parent=self)

    def reopen_day(self):
        days = [x for x in dd.get_days() if x["status"] != "Open"]
        if not days:
            messagebox.showinfo("Re-open Dilini Farm Day", "No Dilini Farm Day has been closed yet.", parent=self)
            return
        last = days[-1]["day"]
        if not ConfirmDialog.ask(self, "Re-open Dilini Farm Day", f"Re-open Dilini Farm Day {last}? Its loadings "
                                 f"become editable again and the working date steps back to {last}.", "Yes, Re-open"):
            return
        try:
            dd.reopen_last_day()
        except ValidationError as e:
            show_invalid(self, "Re-open Dilini Farm Day", e)
            return
        self.refresh_all()


class _Panel(ctk.CTkFrame):
    def __init__(self, master, win):
        super().__init__(master, fg_color="transparent")
        self.win = win

    def refresh(self):
        pass


# =========================================================================== #
# Channel 1 — Direct Loading
# =========================================================================== #
class DirectPanel(_Panel):
    """Invoice-style loading: pick product + KG + Selling Price → Add, repeat, then Save Loading (one click posts
    every line to the Dilini Farm Finance Ledger). 'Saved Loadings' lists what was loaded, by date."""

    def __init__(self, master, win):
        super().__init__(master, win)
        self.lines = []
        self._products = {}
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        ctk.CTkLabel(head, text="Direct Loading to Dilini Farm (Channel 1)", font=title_font()).pack(side="left")
        self.mode = _seg(head, ["New Loading", "Saved Loadings"], command=lambda v: self._mode())
        self.mode.pack(side="left", padx=20)
        self.new = ctk.CTkFrame(self, fg_color="transparent")
        self.hist = ctk.CTkFrame(self, fg_color="transparent")
        for fr in (self.new, self.hist):
            fr.grid(row=1, column=0, sticky="nsew")
        self._build_new(self.new)
        self._build_hist(self.hist)
        self._mode()

    # ---------------- new loading ----------------
    def _build_new(self, f):
        f.grid_columnconfigure(0, weight=1)
        f.grid_rowconfigure(2, weight=1)
        top = ctk.CTkFrame(f, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        ctk.CTkLabel(top, text="Loading Date").pack(side="left")
        self.date = DateEntry(top, width=120, command=self._date_changed)
        self.date.pack(side="left", padx=6)
        self.day_hint = ctk.CTkLabel(top, text="", text_color="gray")
        self.day_hint.pack(side="left", padx=8)
        bar = ctk.CTkFrame(f)
        bar.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        bar.grid_columnconfigure(0, weight=1)
        self._bar_lbls = []
        for col, t in enumerate(("Product (type name or ID)", "Buying Price", "Quantity (kg)", "Selling Price",
                                 "Line Total")):
            lb = ctk.CTkLabel(bar, text=t)
            lb.grid(row=0, column=col, sticky="w", padx=(14 if col == 0 else 6, 6), pady=(10, 0))
            self._bar_lbls.append(lb)
        self.product = AutoCompleteEntry(bar, get_items=self._product_items, on_select=self._product_chosen,
                                         placeholder_text="e.g. full  →  Full (JF)")
        self.product.grid(row=1, column=0, sticky="ew", padx=(14, 6), pady=(0, 12))
        self.buy_badge = ctk.CTkLabel(bar, text="—", width=110, fg_color=("#ECEFF1", "#37474F"), corner_radius=6,
                                      font=ctk.CTkFont(weight="bold"))
        self.buy_badge.grid(row=1, column=1, padx=6, pady=(0, 12), ipady=3)
        self.kg = add_input_rule(ctk.CTkEntry(bar, width=120, placeholder_text="0.000"), "kg")
        self.kg.grid(row=1, column=2, padx=6, pady=(0, 12))
        self.price = add_input_rule(ctk.CTkEntry(bar, width=130, placeholder_text="0.00"), "money")
        self.price.grid(row=1, column=3, padx=6, pady=(0, 12))
        self.line_total = ctk.CTkLabel(bar, text="0.00", width=110, anchor="e", font=ctk.CTkFont(weight="bold"))
        self.line_total.grid(row=1, column=4, padx=6, pady=(0, 12))
        _btn(bar, "Add  ↵", self._add_line, width=90).grid(row=1, column=5, padx=(6, 14), pady=(0, 12))
        self.kg.bind("<Return>", lambda e: (self.price.focus_set(), self.price.select_range(0, "end")))
        self.price.bind("<Return>", lambda e: self._add_line())
        for w in (self.kg, self.price):
            w.bind("<KeyRelease>", lambda e: self._update_line_total(), add="+")
        self.table = Table(f, [("no", "#", 40, "center"), ("id", "Product ID", 90, "center"),
                               ("name", "Product", 260, "w"), ("qty", "Quantity", 100, "e"),
                               ("price", "Selling Price", 130, "e"), ("total", "Line Total", 130, "e")])
        self.table.grid(row=2, column=0, sticky="nsew")
        self.table.tree.bind("<Delete>", lambda e: self._remove_line())
        foot = ctk.CTkFrame(f, fg_color="transparent")
        foot.grid(row=3, column=0, sticky="ew", pady=(10, 0))
        foot.grid_columnconfigure(1, weight=1)
        _btn(foot, "Remove Selected Item", self._remove_line, width=160, danger=True).grid(row=0, column=0)
        self.notes = ctk.CTkEntry(foot, placeholder_text="Notes (optional)")
        self.notes.grid(row=0, column=1, sticky="ew", padx=12)
        self.summary = ctk.CTkLabel(foot, text="", font=ctk.CTkFont(size=16, weight="bold"))
        self.summary.grid(row=0, column=2, padx=12)
        _btn(foot, "Clear", self._confirm_clear, width=80, ghost=True).grid(row=0, column=3, padx=(0, 8))
        _btn(foot, "Save Loading", self.save, width=150, height=36,
             font=ctk.CTkFont(size=14, weight="bold")).grid(row=0, column=4)
        ctk.CTkLabel(f, text="Save Loading posts every line to the Dilini Farm Finance Ledger as (+) They Owe Us "
                             "(KG × Selling Price). The buying price is saved with each line for the margin report.",
                     text_color="gray").grid(row=4, column=0, sticky="w", pady=(6, 0))

    def _product_items(self):
        return [(p["product_id"], f'{p["product_id"]}   {p["name"]}' + (f'   — {p["category"]}' if p["category"] else ""),
                 f'{p["product_id"]} {p["name"]} {p["category"] or ""}') for p in self._products.values()]

    def _product_chosen(self, key):
        p = self._products.get(key)
        if not p:
            return
        u = p.get("unit_type") or _db.UNIT_KG
        self.buy_badge.configure(text=f'{money(p["buying_price"] or 0)} {_db.price_unit(u)}')
        apply_unit(u, self._bar_lbls[2], "Quantity", [(self._bar_lbls[1], "Buying Price"),
                                                       (self._bar_lbls[3], "Selling Price")], self.kg)
        _set(self.price, f'{p["selling_price"]:.2f}' if p["selling_price"] else "")
        _set(self.kg, "")
        self.kg.focus_set()
        self._update_line_total()

    def _update_line_total(self):
        kg_v, pr = _f(self.kg.get()), _f(self.price.get())
        self.line_total.configure(text=money(kg_v * pr) if kg_v and pr is not None else "0.00")

    def _add_line(self):
        pid = self.product.selected_key
        p = self._products.get(pid)
        kg_v, pr = _f(self.kg.get()), _f(self.price.get())
        if not p:
            messagebox.showwarning("Add Item", "Pick a product from the suggestion list.", parent=self.win)
            return
        u = p.get("unit_type") or _db.UNIT_KG
        try:
            kg_v = read_qty(self.kg, u)              # whole packets for Packet items
        except ValidationError as e:
            messagebox.showwarning("Add Item", str(e), parent=self.win)
            self.kg.focus_set()
            return
        if pr is None or pr < 0:
            messagebox.showwarning("Add Item", f"Enter the Selling Price ({_db.price_unit(u)}).", parent=self.win)
            return
        pr = round(pr, 2)
        for l in self.lines:                                 # same product at the same price → one line
            if l["product_id"] == pid and l["price"] == pr:
                l["kg"] = round(l["kg"] + kg_v, 3)
                break
        else:
            self.lines.append({"product_id": pid, "name": p["name"], "kg": kg_v, "price": pr,
                               "buy": p["buying_price"] or 0.0, "unit_type": u})
        self._render()
        self.product.clear()
        for e in (self.kg, self.price):
            _set(e, "")
        self.buy_badge.configure(text="—")
        self.line_total.configure(text="0.00")
        self.product.focus_set()

    def _remove_line(self):
        sel = self.table.selected()
        if sel is None:
            messagebox.showinfo("Remove", "Select an item in the list first.", parent=self.win)
            return
        del self.lines[int(sel)]
        self._render()

    def _render(self):
        self.table.load([(i + 1, l["product_id"], l["name"], _db.fmt_qty(l["kg"], l.get("unit_type")),
                          f'{money(l["price"])} {_db.price_unit(l.get("unit_type"))}',
                          money(l["kg"] * l["price"])) for i, l in enumerate(self.lines)], iid_key=lambda i: i)
        tk = _db.fmt_unit_totals(*_db.split_unit_totals(self.lines, "kg", "unit_type"))
        tv = sum(round(l["kg"] * l["price"], 2) for l in self.lines)
        tp = sum(round(l["kg"] * (l["price"] - l["buy"]), 2) for l in self.lines)
        self.summary.configure(text=f"{len(self.lines)} item(s)  ·  {tk}  ·  Rs. {money(tv)}"
                                    f"  ·  profit Rs. {money(tp)}" if self.lines else "",
                               text_color=LOSS if tp < 0 else ("gray10", "gray90"))

    def _confirm_clear(self):
        if self.lines and not messagebox.askyesno("Clear", "Clear all items in this loading?", parent=self.win):
            return
        self.clear()

    def clear(self):
        self.lines = []
        self._render()
        self.product.clear()
        for e in (self.kg, self.price, self.notes):
            _set(e, "")
        self.buy_badge.configure(text="—")
        self.line_total.configure(text="0.00")
        self.date.set(dd.open_date())
        self._date_changed()

    def save(self):
        if not self.lines:
            messagebox.showwarning("Save Loading", "Add at least one item.", parent=self.win)
            return
        d = self.date.get()
        tv = sum(round(l["kg"] * l["price"], 2) for l in self.lines)
        if not messagebox.askyesno("Save Loading", f"Save {len(self.lines)} item(s) loaded to Dilini Farm on {d}?\n\n"
                                   f"Rs. {money(tv)} will be added to the Dilini Farm Finance Ledger as (+) They Owe Us.",
                                   parent=self.win):
            return
        try:
            res = dd.save_loadings(d, self.lines, self.notes.get())
        except ValidationError as e:
            show_invalid(self.win, "Save Loading", e, {"date": self.date})
            return
        self.clear()
        self.win.refresh_all()
        messagebox.showinfo("Save Loading", f"Loading saved ✓  {res['lines']} item(s) · Rs. {money(res['total'])}\n"
                                            "Posted to the Dilini Farm Finance Ledger.", parent=self.win)

    def _date_changed(self):
        d = self.date.get()
        st = dd.day_status(d) if d else ""
        wd = dd.open_date()
        self.day_hint.configure(text=(f"🔒 {d} is closed — locked" if st and st != "Open" else
                                      "Dilini Farm working date" if d == wd else f"Historical date (working date {wd})"),
                                text_color=LOSS if st and st != "Open" else "gray")

    # ---------------- saved loadings ----------------
    def _build_hist(self, f):
        f.grid_columnconfigure(0, weight=1)
        f.grid_rowconfigure(2, weight=1)
        cards = ctk.CTkFrame(f, fg_color="transparent")
        cards.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self.cards = {}
        for i, t in enumerate(("Quantity loaded", "Sales value (Rs.)", "Buying cost (Rs.)", "Profit (Rs.)")):
            cards.grid_columnconfigure(i, weight=1)
            c, v = stat_card(cards, t)
            c.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 8, 0))
            self.cards[t] = v
        fb = ctk.CTkFrame(f, fg_color="transparent")
        fb.grid(row=1, column=0, sticky="ew", pady=(0, 6))
        ctk.CTkLabel(fb, text="Show from").pack(side="left")
        self.d1 = DateEntry(fb, width=110, command=self.refresh)
        self.d1.pack(side="left", padx=4)
        ctk.CTkLabel(fb, text="to").pack(side="left")
        self.d2 = DateEntry(fb, width=110, command=self.refresh)
        self.d2.pack(side="left", padx=4)
        _btn(fb, "Working date", self._only_open, width=110, ghost=True).pack(side="left", padx=6)
        _btn(fb, "This month", self._month, width=100, ghost=True).pack(side="left")
        _btn(fb, "Delete Selected Line", self.delete, width=170, danger=True).pack(side="right")
        self.htable = Table(f, [("date", "Date", 95, "center"), ("prod", "Product", 200, "w"),
                                ("kg", "Quantity", 100, "e"), ("buy", "Buying Price", 125, "e"),
                                ("give", "Selling Price", 105, "e"), ("total", "Line Total", 120, "e"),
                                ("profit", "Line Profit", 115, "e"), ("notes", "Notes", 150, "w"),
                                ("st", "Day", 90, "center")])
        self.htable.grid(row=2, column=0, sticky="nsew")
        self.htable.tree.tag_configure("loss", foreground=LOSS)
        self.htable.tree.tag_configure("total", font=("Segoe UI", 10, "bold"), background="#D9E2EC")
        d = dd.open_date()
        self.d1.set(date.fromisoformat(d).replace(day=1).isoformat())
        self.d2.set(d)

    def _only_open(self):
        d = dd.open_date()
        self.d1.set(d)
        self.d2.set(d)
        self.refresh()

    def _month(self):
        d = dd.open_date()
        self.d1.set(date.fromisoformat(d).replace(day=1).isoformat())
        self.d2.set(d)
        self.refresh()

    def _mode(self):
        (self.new if self.mode.get() == "New Loading" else self.hist).tkraise()
        self.refresh()

    def refresh(self):
        self._products = {p["product_id"]: p for p in dd.products()}
        if not self.lines:
            self.date.set(dd.open_date())
        self._date_changed()
        rows = dd.get_loadings(self.d1.get() or None, self.d2.get() or None)
        self._rows = rows
        status = {d["day"]: d["status"] for d in dd.get_days()}
        U = lambda r: r.get("unit_type_at_time")
        data = [(r["load_date"], r["product_name"], _db.fmt_qty(r["kg"], U(r)),
                 f'{money(r["buying_price_at_time"])} {_db.price_unit(U(r))}',
                 f'{money(r["giving_price_at_time"])} {_db.price_unit(U(r))}', money(r["line_total"]), money(r["line_profit"]), r["notes"] or "",
                 status.get(r["load_date"], "—")) for r in rows]
        tk_kg, tk_pkt = _db.split_unit_totals(rows, "kg", "unit_type_at_time")
        tk = _db.fmt_unit_totals(tk_kg, tk_pkt)
        tv = round(sum(r["line_total"] for r in rows), 2)
        tp = round(sum(r["line_profit"] for r in rows), 2)
        if rows:
            data.append(("TOTAL", f"{len(rows)} line(s)", tk, "", "", money(tv), money(tp), "", ""))
        self.htable.load(data, iid_key=lambda i: rows[i]["id"] if i < len(rows) else "total",
                         tag_fn=lambda i: "total" if i >= len(rows) else ("loss" if rows[i]["line_profit"] < 0 else None))
        self.cards["Quantity loaded"].configure(text=tk)
        self.cards["Sales value (Rs.)"].configure(text=money(tv))
        self.cards["Buying cost (Rs.)"].configure(text=money(tv - tp))
        self.cards["Profit (Rs.)"].configure(text=money(tp), text_color=LOSS if tp < 0 else ("gray10", "gray90"))

    def delete(self):
        sel = self.htable.selected()
        r = next((x for x in self._rows if str(x["id"]) == str(sel)), None)
        if not r:
            messagebox.showinfo("Delete", "Select a loading line first.", parent=self.win)
            return
        if not messagebox.askyesno("Delete", f"Delete {r['product_name']} {_db.fmt_qty(r['kg'], r.get('unit_type_at_time'))} on {r['load_date']} "
                                             "(and its ledger row)?", parent=self.win):
            return
        try:
            dd.delete_loading(r["id"])
        except ValidationError as e:
            show_invalid(self.win, "Delete", e)
            return
        self.win.refresh_all()


# =========================================================================== #
# Channel 2 — Live dispatches (read-only)
# =========================================================================== #
class LivePanel(_Panel):
    def __init__(self, master, win):
        super().__init__(master, win)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)
        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew")
        ctk.CTkLabel(head, text=f"Live Module Dispatches — {dd.DEST_CODE} (Channel 2)", font=title_font()).pack(
            side="left")
        fb = ctk.CTkFrame(self)
        fb.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        ctk.CTkLabel(fb, text="From").pack(side="left", padx=(10, 4), pady=8)
        self.d1 = DateEntry(fb, width=110, command=self.refresh)
        self.d1.pack(side="left")
        ctk.CTkLabel(fb, text="To").pack(side="left", padx=(10, 4))
        self.d2 = DateEntry(fb, width=110, command=self.refresh)
        self.d2.pack(side="left")
        _btn(fb, "All", self._all, width=60, ghost=True).pack(side="left", padx=8)
        ctk.CTkLabel(fb, text="Charge Live dispatches on").pack(side="left", padx=(20, 6))
        self.basis = _seg(fb, list(dd.BASIS.values()), command=lambda v: self._basis())
        self.basis.pack(side="left")
        cards = ctk.CTkFrame(self, fg_color="transparent")
        cards.grid(row=2, column=0, sticky="ew", pady=8)
        self.cards = {}
        for i, t in enumerate(("Live runs", "KG sent (charged)", "Total value (Rs.)", "Not priced yet")):
            cards.grid_columnconfigure(i, weight=1)
            f, v = stat_card(cards, t)
            f.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 8, 0))
            self.cards[t] = v
        self.table = Table(self, [("date", "Run Date", 100, "center"), ("run", "Live Run ID", 135, "w"),
                                  ("animal", "Animal", 75, "center"), ("style", "Style / Cut", 150, "w"),
                                  ("sent", "Weight Sent (KG)", 120, "e"), ("ice", "Ice %", 60, "e"),
                                  ("kg", "KG Charged", 100, "e"), ("price", "Price / kg (Rs.)", 120, "e"),
                                  ("value", "Total Value (Rs.)", 130, "e"), ("note", "Note", 160, "w")])
        self.table.grid(row=3, column=0, sticky="nsew")
        self.table.tree.tag_configure("wait", foreground="#E65100")
        self.table.tree.tag_configure("total", font=("Segoe UI", 10, "bold"), background="#D9E2EC")
        ctk.CTkLabel(self, text=f"Read-only from the Live module: every Chicken / Pork run output row whose "
                                f"Destination / Buyer is {dd.DEST_CODE} ({dd.shop_info()['dest_name'] or 'DILINI FARM'})."
                                " Priced lines are posted to the Dilini Farm Finance Ledger as (+) — editing the Live "
                                "run updates its ledger row, deleting it removes it (never posted twice).",
                     text_color="gray", wraplength=1100, justify="left").grid(row=4, column=0, sticky="w", pady=(6, 0))

    def _all(self):
        self.d1.set("")
        self.d2.set("")
        self.refresh()

    def _basis(self):
        key = next(k for k, v in dd.BASIS.items() if v == self.basis.get())
        dd.set_setting("live_basis", key)
        self.win.refresh_all()

    def refresh(self):
        self.basis.set(dd.BASIS[dd.get_setting("live_basis", "NET")])
        rows = dd.live_dispatches(self.d1.get() or None, self.d2.get() or None)
        data = [(x["date"], x["run_no"], x["animal"], x["style"], f"{x['sent']:,.1f}",
                 f"{(x['ice'] or 0) * 100:g}%", f"{x['kg']:,.1f}",
                 money(x["price"]) if x["price"] is not None else "not priced",
                 money(x["value"]) if x["value"] is not None else "—", x["note"]) for x in rows]
        priced = [x for x in rows if x["value"] is not None]
        tv = round(sum(x["value"] for x in priced), 2)
        tk = round(sum(x["kg"] for x in rows), 1)
        if rows:
            data.append(("TOTAL", f"{len({x['run_no'] for x in rows})} run(s)", "", "",
                         f"{sum(x['sent'] for x in rows):,.1f}", "", f"{tk:,.1f}", "", money(tv), ""))
        self.table.load(data, iid_key=lambda i: i,
                        tag_fn=lambda i: "total" if i >= len(rows) else ("wait" if rows[i]["value"] is None else None))
        self.cards["Live runs"].configure(text=str(len({x["run_no"] for x in rows})))
        self.cards["KG sent (charged)"].configure(text=f"{tk:,.1f}")
        self.cards["Total value (Rs.)"].configure(text=money(tv))
        self.cards["Not priced yet"].configure(text=str(len(rows) - len(priced)))


# =========================================================================== #
# Finance Ledger
# =========================================================================== #
class LedgerPanel(_Panel):
    def __init__(self, master, win):
        super().__init__(master, win)
        self.entry_id = None
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(2, weight=1)
        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, columnspan=2, sticky="ew")
        ctk.CTkLabel(head, text="Dilini Farm Finance Ledger", font=title_font()).pack(side="left")
        _btn(head, "🖨 Export Statement (.xlsx)", self.export, width=210).pack(side="right")
        cards = ctk.CTkFrame(self, fg_color="transparent")
        cards.grid(row=1, column=0, columnspan=2, sticky="ew", pady=8)
        self.cards = {}
        for i, t in enumerate(("(+) Total They Owe Us (Rs.)", "(−) Total Payments & Returns (Rs.)",
                               "Balance Due from Dilini Farm (Rs.)")):
            cards.grid_columnconfigure(i, weight=1)
            f, v = stat_card(cards, t)
            f.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 8, 0))
            self.cards[t] = v
        f = ctk.CTkFrame(self, width=380)
        f.grid(row=2, column=0, sticky="nsw", padx=(0, 12))
        ctk.CTkLabel(f, text="Opening Balance (from the book)", font=section_font()).grid(
            row=0, column=0, columnspan=2, sticky="w", padx=12, pady=(10, 4))
        ob = ctk.CTkFrame(f, fg_color="transparent")
        ob.grid(row=1, column=0, columnspan=2, sticky="w", padx=12)
        self.ob_date = DateEntry(ob, width=110)
        self.ob_date.pack(side="left")
        self.ob_amt = ctk.CTkEntry(ob, width=130, justify="right", placeholder_text="Rs.")
        self.ob_amt.pack(side="left", padx=6)
        _btn(ob, "Set", self.set_opening, width=50).pack(side="left")
        ctk.CTkLabel(f, text="Positive = Dilini Farm owes us. Blank / 0 removes it.", text_color="gray",
                     font=ctk.CTkFont(size=11)).grid(row=2, column=0, columnspan=2, sticky="w", padx=12)
        self.form_title = ctk.CTkLabel(f, text="New manual entry", font=section_font())
        self.form_title.grid(row=3, column=0, columnspan=2, sticky="w", padx=12, pady=(14, 4))
        self.kind = ctk.CTkOptionMenu(f, values=list(dd.MANUAL_KINDS.values()), width=300, fg_color=PURPLE,
                                      button_color=PURPLE_HOVER, button_hover_color=PURPLE_HOVER,
                                      command=lambda v: self._kind_changed())
        self.kind.grid(row=4, column=0, columnspan=2, sticky="w", padx=12, pady=4)
        lab = lambda t, r: ctk.CTkLabel(f, text=t).grid(row=r, column=0, sticky="e", padx=(12, 6), pady=4)
        lab("Date", 5)
        self.date = DateEntry(f, width=120)
        self.date.grid(row=5, column=1, sticky="w")
        lab("Product / Description", 6)
        self.desc = ctk.CTkComboBox(f, width=200, values=["Cash", "Bank", "S/L", "ON", "Wings"])
        self.desc.set("")
        self.desc.grid(row=6, column=1, sticky="w", padx=(0, 12))
        self.kgp = ctk.CTkFrame(f, fg_color="transparent")
        self.kgp.grid(row=7, column=0, columnspan=2, sticky="w", padx=12)
        ctk.CTkLabel(self.kgp, text="KG").pack(side="left")
        self.kg = add_input_rule(ctk.CTkEntry(self.kgp, width=80, justify="right"), "kg")
        self.kg.pack(side="left", padx=(4, 8))
        ctk.CTkLabel(self.kgp, text="× Price").pack(side="left")
        self.price = add_input_rule(ctk.CTkEntry(self.kgp, width=90, justify="right"), "money")
        self.price.pack(side="left", padx=4)
        lab("Amount (Rs.)", 8)
        self.amount = add_input_rule(ctk.CTkEntry(f, width=140, justify="right"), "money")
        self.amount.grid(row=8, column=1, sticky="w")
        self.hint = ctk.CTkLabel(f, text="", text_color="gray", font=ctk.CTkFont(size=11), wraplength=330,
                                 justify="left")
        self.hint.grid(row=9, column=0, columnspan=2, sticky="w", padx=12)
        bb = ctk.CTkFrame(f, fg_color="transparent")
        bb.grid(row=10, column=0, columnspan=2, sticky="w", padx=12, pady=(10, 12))
        _btn(bb, "💾 Save Entry", self.save, width=120).pack(side="left")
        _btn(bb, "New", self.clear, width=70, ghost=True).pack(side="left", padx=6)
        self.del_btn = _btn(bb, "Delete", self.delete, width=80, danger=True)
        self.del_btn.pack(side="left")
        self.table = Table(self, [("date", "Date", 92, "center"), ("desc", "Product / Description", 220, "w"),
                                  ("kgxp", "KG × Price", 115, "e"), ("debit", "(+) They Owe Us", 125, "e"),
                                  ("credit", "(−) Paid / Returns", 125, "e"), ("bal", "Balance", 125, "e")])
        self.table.grid(row=2, column=1, sticky="nsew")
        self.table.tree.tag_configure("open", font=("Segoe UI", 10, "bold"))
        self.table.tree.tag_configure("credit", foreground="#1B5E20")
        self.table.tree.bind("<<TreeviewSelect>>", lambda e: self._picked())
        self._kind_changed()
        self.clear()

    def _kind_key(self):
        return next(k for k, v in dd.MANUAL_KINDS.items() if v == self.kind.get())

    def _kind_changed(self):
        k = self._kind_key()
        if k in ("RETURN", "CHARGE"):
            self.kgp.grid()
            self.hint.configure(text="KG × Price (or an Amount for a lump sum).")
        else:
            self.kgp.grid_remove()
            self.hint.configure(text="e.g. Cash, Bank BOC, Cheque … / transfer or deduction notes like Aralaganvila, "
                                     "Madagama.")

    def refresh(self):
        rows, _ = dd.get_ledger()
        self._rows = {str(x["id"]): x for x in rows}
        self.table.load([(x["entry_date"], x["description"], x["kgxp"], money(x["debit"]) if x["debit"] else "",
                          money(x["credit"]) if x["credit"] else "", money(x["balance"])) for x in rows],
                        iid_key=lambda i: rows[i]["id"],
                        tag_fn=lambda i: "open" if rows[i]["kind"] == "OPENING" else
                        ("credit" if rows[i]["credit"] else None))
        if rows:
            self.table.tree.see(str(rows[-1]["id"]))
        t = dd.ledger_totals()
        self.cards["(+) Total They Owe Us (Rs.)"].configure(text=money(t["debit"]))
        self.cards["(−) Total Payments & Returns (Rs.)"].configure(text=money(t["credit"]))
        self.cards["Balance Due from Dilini Farm (Rs.)"].configure(text=money(t["balance"]))
        o = dd.get_opening()
        if o:
            self.ob_date.set(o["entry_date"])
            _set(self.ob_amt, f"{(o['debit'] - o['credit']):.2f}")
        elif not self.ob_date.get():
            self.ob_date.set(date.today().replace(day=1).isoformat())

    def set_opening(self):
        try:
            dd.set_opening(self.ob_date.get(), self.ob_amt.get())
        except ValidationError as e:
            show_invalid(self.win, "Opening Balance", e, {"date": self.ob_date, "opening": self.ob_amt})
            return
        self.win.refresh_all()

    def clear(self):
        self.entry_id = None
        self.form_title.configure(text="New manual entry")
        self.date.set(dd.open_date())
        self.desc.set("")
        for e in (self.kg, self.price, self.amount):
            _set(e, "")
        self.del_btn.configure(state="disabled")
        if self.table.tree.selection():
            self.table.tree.selection_remove(self.table.tree.selection())

    def _picked(self):
        x = self._rows.get(self.table.selected() or "")
        if not x:
            return
        if x["kind"] not in dd.MANUAL_KINDS:
            self.clear()
            self.form_title.configure(text=f"{x['source']} row — change it at its source")
            return
        self.entry_id = x["id"]
        self.form_title.configure(text=f"Edit entry ({x['entry_date']})")
        self.kind.set(dd.MANUAL_KINDS[x["kind"]])
        self._kind_changed()
        self.date.set(x["entry_date"])
        self.desc.set(x["description"])
        _set(self.kg, f"{x['kg']:g}" if x["kg"] else "")
        _set(self.price, f"{x['price']:g}" if x["price"] is not None else "")
        _set(self.amount, "" if (x["kg"] and x["price"] is not None) else f"{x['debit'] or x['credit']:.2f}")
        self.del_btn.configure(state="normal")

    def save(self):
        k = self._kind_key()
        try:
            dd.save_manual(self.entry_id, self.date.get(), k, self.desc.get(),
                           kg=self.kg.get() if k in ("RETURN", "CHARGE") else None,
                           price=self.price.get() if k in ("RETURN", "CHARGE") else None, amount=self.amount.get())
        except ValidationError as e:
            show_invalid(self.win, "Ledger entry", e, {"date": self.date, "description": self.desc, "kg": self.kg,
                                                        "price": self.price, "amount": self.amount})
            return
        self.clear()
        self.win.refresh_all()

    def delete(self):
        if not self.entry_id or not messagebox.askyesno("Ledger entry", "Delete this entry?", parent=self.win):
            return
        try:
            dd.delete_manual(self.entry_id)
        except ValidationError as e:
            show_invalid(self.win, "Ledger entry", e)
            return
        self.clear()
        self.win.refresh_all()

    def export(self):
        self.win.panels[SECTIONS[3]].export_statement_all()


# =========================================================================== #
# Reports
# =========================================================================== #
class ReportsPanel(_Panel):
    REPORTS = ("Combined Supply & Margin Summary", "Dilini Farm Account Statement")

    def __init__(self, master, win):
        super().__init__(master, win)
        import clean_report
        self.cr = clean_report
        self.res = None
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)
        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew")
        ctk.CTkLabel(head, text="Dilini Farm Reports", font=title_font()).pack(side="left")
        self.tab = _seg(head, list(self.REPORTS), command=lambda v: self.refresh())
        self.tab.pack(side="left", padx=20)
        fb = ctk.CTkFrame(self)
        fb.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        ctk.CTkLabel(fb, text="From").pack(side="left", padx=(10, 4), pady=8)
        self.d1 = DateEntry(fb, width=110, command=self.refresh)
        self.d1.pack(side="left")
        ctk.CTkLabel(fb, text="To").pack(side="left", padx=(10, 4))
        self.d2 = DateEntry(fb, width=110, command=self.refresh)
        self.d2.pack(side="left")
        self.d1.set(date.today().replace(day=1).isoformat())
        self.d2.set(date.today().isoformat())
        _btn(fb, "This month", self._month, width=100, ghost=True).pack(side="left", padx=(10, 4))
        _btn(fb, "All time", self._all, width=80, ghost=True).pack(side="left")
        _btn(fb, "▶ Generate", self.refresh, width=100).pack(side="left", padx=8)
        _btn(fb, "⬇ Export to Excel (.xlsx)", self.export, width=200).pack(side="right", padx=10)
        self.band = clean_report.band(self)
        self.band.grid(row=2, column=0, sticky="ew", pady=(8, 6), ipady=6)
        self.holder = ctk.CTkFrame(self, fg_color="transparent")
        self.holder.grid(row=3, column=0, sticky="nsew")
        self.holder.grid_columnconfigure(0, weight=1)
        self.holder.grid_rowconfigure(0, weight=1)
        self.table = None
        self.summary = clean_report.SummaryBlock(self)
        self.summary.grid(row=4, column=0, sticky="ew", pady=(8, 0))
        self.note = ctk.CTkLabel(self, text="", text_color="gray", wraplength=1100, justify="left")
        self.note.grid(row=5, column=0, sticky="w", pady=(4, 0))

    def _month(self):
        self.d1.set(date.today().replace(day=1).isoformat())
        self.d2.set(date.today().isoformat())
        self.refresh()

    def _all(self):
        self.d1.set("")
        self.d2.set("")
        self.refresh()

    def _build(self):
        d1, d2 = self.d1.get() or None, self.d2.get() or None
        for d in (d1, d2):
            if d:
                try:
                    date.fromisoformat(d)
                except ValueError:
                    raise ValidationError("Dates must be YYYY-MM-DD (or blank).")
        return dd.supply_margin(d1, d2) if self.tab.get() == self.REPORTS[0] else dd.statement(d1, d2)

    def refresh(self):
        try:
            res = self._build()
        except ValidationError as e:
            show_invalid(self.win, "Dilini Farm Reports", e)
            return
        self.res = res
        self.band.configure(text=f"   {res['title']}   ·   {res['subtitle']}")
        if self.table is not None:
            self.table.destroy()
        anchors = {"text": "w", "date": "center"}
        cols = res["columns"]
        self.table = Table(self.holder, [(k, h, max(int(w * 9), 70), anchors.get(kind, "e")) for k, h, kind, w in cols])
        self.table.grid(row=0, column=0, sticky="nsew")
        rows = res["rows"]

        def fmt(v, kind):
            if v is None or v == "":
                return ""
            if kind == "money":
                return money(v)
            if kind == "kg":
                return f"{v:,.1f}"
            if kind == "pct":
                return f"{v:.2f}%"
            return str(v)
        if rows:
            self.table.load([tuple(fmt(r.get(k), kind) for k, _, kind, _ in cols) for r in rows], iid_key=lambda i: i,
                            tag_fn=lambda i: rows[i].get("_tag"))
            self.table.tree.tag_configure("bold", font=("Segoe UI", 10, "bold"))
            self.cr.mark_totals(self.table, res, rows)
        else:
            self.table.load([(res.get("empty", "No records."),) + ("",) * (len(cols) - 1)], iid_key=lambda i: "e")
        self.summary.show(res["summary"], lambda v, k: fmt(v, k) if k != "int" else f"{v:,}")
        self.note.configure(text=res.get("note", ""))

    def export(self):
        if not self.res:
            self.refresh()
        if not self.res:
            return
        import reports
        folder = os.path.join(reports.REPORT_DIR, "Dilini Farm")
        os.makedirs(folder, exist_ok=True)
        name = ("Dilini_Supply_Margin" if self.tab.get() == self.REPORTS[0] else "Dilini_Account_Statement")
        stamp = f"{self.d1.get() or 'start'}_to_{self.d2.get() or date.today().isoformat()}"
        path = filedialog.asksaveasfilename(parent=self.win, title="Export to Excel (.xlsx)", initialdir=folder,
                                            initialfile=f"{name}_{stamp}.xlsx", defaultextension=".xlsx",
                                            filetypes=[("Excel workbook", "*.xlsx")])
        if not path:
            return
        try:
            import deps
            deps.with_install(self.win, lambda: dd.export_xlsx(self.res, path), "Excel export")
        except (ValidationError, OSError) as e:
            show_invalid(self.win, "Export", e)
            return
        _open_file(self.win, path, "workbook")

    def export_statement_all(self):
        self.tab.set(self.REPORTS[1])
        self.d1.set("")
        self.d2.set("")
        self.win.show(SECTIONS[3])
        self.export()
