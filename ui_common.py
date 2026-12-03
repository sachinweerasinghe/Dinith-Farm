"""Shared UI helpers: colours, fonts and a styled table (ttk.Treeview)."""

import tkinter as tk
from tkinter import ttk
import customtkinter as ctk

BRAND = "#B3261E"        # deep meat-red
BRAND_HOVER = "#8C1D17"
DANGER = "#6B6B6B"
DANGER_HOVER = "#4A4A4A"


def title_font():
    return ctk.CTkFont(size=22, weight="bold")


def section_font():
    return ctk.CTkFont(size=15, weight="bold")


def style_treeview():
    """Make ttk.Treeview look at home next to CustomTkinter widgets."""
    dark = ctk.get_appearance_mode() == "Dark"
    bg = "#2B2B2B" if dark else "#FFFFFF"
    fg = "#EAEAEA" if dark else "#1F1F1F"
    head_bg = "#3A3A3A" if dark else "#EDEDED"
    style = ttk.Style()
    style.theme_use("clam")
    style.configure(
        "Farm.Treeview",
        background=bg, fieldbackground=bg, foreground=fg,
        rowheight=30, borderwidth=0, font=("Segoe UI", 11),
    )
    style.configure(
        "Farm.Treeview.Heading",
        background=head_bg, foreground=fg, relief="flat", font=("Segoe UI", 11, "bold"),
    )
    style.map("Farm.Treeview", background=[("selected", BRAND)], foreground=[("selected", "#FFFFFF")])
    style.map("Farm.Treeview.Heading", background=[("active", head_bg)])


class Table(ctk.CTkFrame):
    """A Treeview with a scrollbar. columns = [(key, heading, width, anchor), ...]"""

    def __init__(self, master, columns, shrink=True, fit=True, **kwargs):
        super().__init__(master, **kwargs)
        self.shrink = shrink          # False: keep column widths and scroll sideways instead
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)
        keys = [c[0] for c in columns]
        self.tree = ttk.Treeview(self, columns=keys, show="headings",
                                 style="Farm.Treeview", selectmode="browse")
        self._base_widths = {key: width for key, _, width, _ in columns}
        for key, heading, width, anchor in columns:
            self.tree.heading(key, text=heading)
            self.tree.column(key, width=width, minwidth=40, anchor=anchor, stretch=False)
        # columns scale proportionally to the space the table actually gets
        if fit:   # fit=False for tables inside a box that sizes itself to its contents (avoids a resize loop)
            self.tree.bind("<Configure>", self._fit_columns, add="+")
        self.tree.tag_configure("odd", background="#F7F2F1" if ctk.get_appearance_mode() == "Light" else "#323232")
        sb = ctk.CTkScrollbar(self, command=self.tree.yview, height=40)   # small minimum: the table sets the height
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")

        self.tree.tag_configure("alert", foreground="#C62828")

    def _fit_columns(self, event):
        """Short columns (IDs, dates, amounts) keep their width; the widest
        column (usually the name) takes whatever space is left."""
        # guard against resize ping-pong: ignore tiny changes and repeat calls with the same width
        last = getattr(self, "_fit_width", None)
        if last is not None and abs(event.width - last) <= 6:
            return
        self._fit_width = event.width
        avail = max(event.width - 4, 100)
        disp = self.tree["displaycolumns"]
        keys = list(self._base_widths) if not disp or disp[0] == "#all" else list(disp)
        widths = {k: self._base_widths[k] for k in keys}
        flex = max(widths, key=widths.get)
        fixed = sum(w for k, w in widths.items() if k != flex)
        if avail - fixed >= 90:
            for key, base in widths.items():
                self.tree.column(key, width=base if key != flex else avail - fixed)
        elif not self.shrink:
            for key, base in widths.items():
                self.tree.column(key, width=base)
        else:  # very narrow window: shrink everything proportionally
            total = sum(widths.values())
            for key, base in widths.items():
                self.tree.column(key, width=max(40, int(base * avail / total)))

    def show_columns(self, keys):
        """Show only these columns (in this order) and re-fit widths."""
        self.tree["displaycolumns"] = list(keys)
        self._fit_width = None                    # columns changed: allow a fresh fit
        class _E:  # noqa: N801 - tiny stand-in for a Configure event
            width = self.tree.winfo_width()
        if _E.width > 1:
            self._fit_columns(_E)

    def load(self, rows, iid_key=None, tag_fn=None):
        """tag_fn(i) may return an extra tag name, e.g. 'alert' for red text."""
        self.tree.delete(*self.tree.get_children())
        for i, values in enumerate(rows):
            iid = str(values[0]) if iid_key is None else str(iid_key(i))
            tags = ["odd"] if i % 2 else []
            extra = tag_fn(i) if tag_fn else None
            if extra:
                tags.append(extra)
            self.tree.insert("", tk.END, iid=iid, values=values, tags=tags)

    def selected(self):
        sel = self.tree.selection()
        return sel[0] if sel else None


def money(value):
    return f"{value:,.2f}"


def kg(value):
    return f"{value:,.3f}"


def qty(value, unit, with_unit=True):
    """Quantity in its product's unit: '15.500 kg' or '120 pkt' (whole numbers for packets)."""
    import database as _db
    return _db.fmt_qty(value, unit, with_unit)


_UNIT_CACHE = {"at": 0.0, "map": {}}


def unit_of(product_id):
    """Registry unit of a product ('KG' / 'Packet'), from a map re-read at most every 2 seconds."""
    import time
    import database as _db
    now = time.monotonic()
    if now - _UNIT_CACHE["at"] > 2.0:
        try:
            _UNIT_CACHE["map"] = _db.get_unit_map()
        except Exception:
            pass
        _UNIT_CACHE["at"] = now
    return _UNIT_CACHE["map"].get(product_id, "KG")


def pq(value, product_id, unit=None):
    """Quantity of a product row in its unit: pq(15.5, 'PRD-001') → '15.500 kg'; a saved unit wins if given."""
    import database as _db
    return _db.fmt_qty(value, unit or unit_of(product_id))


def unit_totals(rows, qty_key, pid_key="product_id", unit_key=None):
    """'15.500 kg · 120 pkt' — the total of rows without adding kg and packets together."""
    import database as _db
    return _db.fmt_unit_totals(*_db.split_unit_totals(
        rows, qty_key, unit_of=lambda r: (r.get(unit_key) if unit_key else None) or unit_of(r.get(pid_key))))


def apply_unit(unit, qty_label=None, qty_text="Quantity", price_labels=(), qty_entry=None):
    """Point an entry bar at the picked product's unit: 'Quantity (pkt)', 'Unit Cost (Rs./pkt)' and a '0' / '0.000'
    placeholder. price_labels: [(label widget, base text)] → '<base text> (Rs./kg)'."""
    import database as _db
    a = _db.unit_abbr(unit)
    try:
        if qty_label is not None:
            qty_label.configure(text=f"{qty_text} ({a})")
        for w, base in price_labels:
            w.configure(text=f"{base} ({_db.price_unit(unit)})")
        if qty_entry is not None:
            qty_entry._unit_type = _db.norm_unit(unit)
            if not qty_entry.get():
                qty_entry.configure(placeholder_text="0" if _db.is_packet(unit) else "0.000")
    except Exception:
        pass


def read_qty(entry, unit, label="Quantity", allow_zero=False):
    """Read and validate a quantity box for the product's unit (whole packets / kg to 3 decimals).
    Raises database.ValidationError with 'Packet items must be entered as whole packet counts.'"""
    import database as _db
    text = entry.get().strip()
    if not text:
        raise _db.ValidationError(f"{label} must be a number.", "qty")
    return _db.check_qty(text, unit, allow_zero=allow_zero)


_ALL_COMBOS = None   # weakref.WeakSet of every searchable dropdown (for live refresh)


def _registry():
    global _ALL_COMBOS
    if _ALL_COMBOS is None:
        import weakref
        _ALL_COMBOS = weakref.WeakSet()
    return _ALL_COMBOS


def refresh_all_dropdowns():
    """Re-check every searchable dropdown against the current data (called after any registry change)."""
    for combo in list(_registry()):
        try:
            if combo.winfo_exists():
                combo.refresh_items()
        except Exception:      # a half-destroyed widget must never break the refresh of the others
            pass


class AutoCompleteEntry(ctk.CTkEntry):
    """Searchable dropdown: type to filter, ▾ to see the whole list.

    get_items() -> list of (key, display_text, search_text), read fresh every time the list opens,
    so new / renamed / deleted records show up at once.
    on_select(key) is called when the user picks an item (Enter, Tab or mouse click).

    Keyboard: type to filter (several words match all of them, e.g. "chi bre"), Up/Down to move,
    Enter/Tab to pick, Esc to close. Down or the ▾ button opens the full list.

    Strict: only listed items are accepted. While the user is typing, selected_key is None, so a
    form can't be saved with half-typed text; when the field is left with text that isn't in the
    list, it goes back to the last valid choice (or empty) and flashes red.
    """

    MAX_ROWS = 10

    def __init__(self, master, get_items, on_select=None, max_results=300, allow_empty=True, **kwargs):
        kwargs.setdefault("width", 160)
        super().__init__(master, **kwargs)
        self.get_items = get_items
        self.on_select = on_select
        self.max_results = max_results
        self.allow_empty = allow_empty
        self._key = None
        self._last_valid = None            # (key, display) of the last real choice
        self._matches = []
        self._listbox = None
        self._showing_all = False
        try:
            self._normal_border = self.cget("border_color")
        except Exception:
            self._normal_border = None
        self._btn = ctk.CTkButton(self, text="▾", width=22, height=max(int(kwargs.get("height", 28)) - 8, 18),
                                  fg_color="transparent", hover_color=("gray80", "gray30"),
                                  text_color=("gray30", "gray75"), corner_radius=4, command=self._toggle_all)
        self._btn.place(relx=1.0, rely=0.5, x=-4, anchor="e")
        self.bind("<KeyRelease>", self._on_key, add="+")
        self.bind("<Down>", lambda e: self._move(1))
        self.bind("<Up>", lambda e: self._move(-1))
        self.bind("<Prior>", lambda e: self._move(-self.MAX_ROWS))
        self.bind("<Next>", lambda e: self._move(self.MAX_ROWS))
        self.bind("<Return>", self._choose_current)
        self.bind("<KP_Enter>", self._choose_current)
        self.bind("<Tab>", self._choose_current)
        self.bind("<Escape>", self._escape)
        self.bind("<FocusOut>", lambda e: self.after(220, self._focus_left))
        _registry().add(self)

    # ---- selected key (setting it records the current text as the valid choice) ----
    @property
    def selected_key(self):
        return self._key

    @selected_key.setter
    def selected_key(self, value):
        self._key = value
        if value is not None:
            self._last_valid = (value, self._text().strip())

    def _text(self):
        return ctk.CTkEntry.get(self)

    def _set_text(self, text):
        state = self.cget("state")
        if state == "disabled":
            ctk.CTkEntry.configure(self, state="normal")
        self.delete(0, tk.END)
        if text:
            self.insert(0, text)
        if state == "disabled":
            ctk.CTkEntry.configure(self, state="disabled")

    # ---- matching ----
    def _items(self):
        try:
            return list(self.get_items())
        except Exception:
            return []

    def _search(self, text):
        items = self._items()
        tokens = text.lower().split()
        if not tokens:
            return [(k, d) for k, d, _ in items[: self.max_results]]
        scored = []
        for key, display, search in items:
            s = f"{display} {search}".lower()
            if all(t in s for t in tokens):
                words = s.replace("-", " ").split()
                first = tokens[0]
                if display.lower().startswith(first) or str(key).lower().startswith(first):
                    rank = 0
                elif any(w.startswith(first) for w in words):
                    rank = 1
                else:
                    rank = 2
                scored.append((rank, display.lower(), key, display))
        scored.sort(key=lambda x: (x[0], x[1]))
        return [(k, d) for _, _, k, d in scored[: self.max_results]]

    def _on_key(self, event):
        if event.keysym in ("Up", "Down", "Prior", "Next", "Return", "KP_Enter", "Tab", "Escape", "Shift_L",
                            "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R", "ISO_Left_Tab"):
            return
        if self._last_valid and self._text().strip() == self._last_valid[1]:
            self._key = self._last_valid[0]          # unchanged text: still the same valid choice
            return
        self._key = None
        self._matches = self._search(self._text())
        self._showing_all = False
        self._show()

    # ---- list display ----
    def _show(self, select_key=None):
        if not self._matches:
            self.hide()
            return
        root = self.winfo_toplevel()
        if self._listbox is None or not self._listbox.winfo_exists():
            dark = ctk.get_appearance_mode() == "Dark"
            self._listbox = tk.Listbox(
                root, activestyle="none", exportselection=False, relief="solid", borderwidth=1,
                font=("Segoe UI", 11), highlightthickness=0,
                bg="#2B2B2B" if dark else "#FFFFFF", fg="#EAEAEA" if dark else "#1F1F1F",
                selectbackground=BRAND, selectforeground="#FFFFFF",
            )
            self._listbox.bind("<ButtonRelease-1>", self._on_click)
        lb = self._listbox
        lb.delete(0, tk.END)
        for _, display in self._matches:
            lb.insert(tk.END, "  " + display)
        idx = 0
        if select_key is not None:
            idx = next((i for i, (k, _) in enumerate(self._matches) if k == select_key), 0)
        lb.selection_set(idx)
        lb.see(idx)
        x = self.winfo_rootx() - root.winfo_rootx()
        y = self.winfo_rooty() - root.winfo_rooty() + self.winfo_height() + 2
        rows = min(len(self._matches), self.MAX_ROWS)
        lb.configure(height=rows)
        # open upwards when there isn't room below
        root_h = root.winfo_height()
        row_h = 22
        if y + rows * row_h > root_h - 4 and y - self.winfo_height() - rows * row_h > 0:
            y = y - self.winfo_height() - 4 - rows * row_h
        # wide enough for the longest entry (within the window)
        try:
            from tkinter import font as tkfont
            f = tkfont.Font(family="Segoe UI", size=11)
            need = max(f.measure("  " + d) for _, d in self._matches[:200]) + 28
        except Exception:
            need = 260
        width = min(max(self.winfo_width(), need, 200), max(root.winfo_width() - x - 8, 200))
        lb.place(x=x, y=y, width=width)
        lb.lift()

    def hide(self):
        if self._listbox is not None and self._listbox.winfo_exists():
            self._listbox.place_forget()

    def _visible(self):
        return (self._listbox is not None and self._listbox.winfo_exists()
                and self._listbox.winfo_manager() == "place")

    def _toggle_all(self):
        if str(self.cget("state")) == "disabled":
            return
        if self._visible() and self._showing_all:
            self.hide()
            return
        self.focus_set()
        self._matches = self._search("")
        self._showing_all = True
        self._show(select_key=self._last_valid[0] if self._last_valid else None)

    def _move(self, step):
        if not self._visible():
            text = self._text().strip()
            same = self._last_valid and text == self._last_valid[1]
            self._matches = self._search("" if same else text)
            self._showing_all = bool(same) or not text
            self._show(select_key=self._last_valid[0] if self._last_valid else None)
            return "break"
        lb = self._listbox
        cur = lb.curselection()
        i = max(0, min((cur[0] if cur else -1) + step, lb.size() - 1))
        lb.selection_clear(0, tk.END)
        lb.selection_set(i)
        lb.see(i)
        return "break"

    def _choose_current(self, event=None):
        if self._visible():
            cur = self._listbox.curselection()
            self._pick(cur[0] if cur else 0)
            return "break"
        if event is not None and event.keysym in ("Return", "KP_Enter") and self._key is None and self._text().strip():
            self._validate(flash=True)           # Enter on typed text: accept an exact match or refuse
            return "break"
        return None   # let Enter/Tab behave normally when nothing is open

    def _escape(self, _e=None):
        if self._visible():
            self.hide()
            return "break"
        return None

    def _on_click(self, _event):
        cur = self._listbox.curselection()
        if cur:
            self._pick(cur[0])

    def _pick(self, index, refocus=True):
        key, display = self._matches[index]
        self.hide()
        self._set_text(display)
        self.selected_key = key
        if refocus:
            try:
                self._entry.focus_set()
            except Exception:
                pass
        if self.on_select:
            self.on_select(key)

    # ---- strict validation ----
    def _focus_left(self):
        try:
            focused = self.focus_get()
        except (KeyError, tk.TclError):
            focused = None
        if focused is self._listbox:
            return
        if focused is getattr(self, "_entry", None):
            return
        self.hide()
        self._validate(flash=True)

    def _validate(self, flash=False):
        """Make the field hold a real item (or nothing). Returns True if it changed to a valid pick."""
        text = self._text().strip()
        if self._last_valid and text == self._last_valid[1]:
            self._key = self._last_valid[0]
            return False
        if not text and self.allow_empty:
            self._key = None
            self._last_valid = None
            return False
        # exact name typed in full? accept it
        tl = text.lower()

        def parts(d):   # "C-001   Chicken Breast   — 20 kg" -> ["c-001", "chicken breast", ...]
            return [p.strip().lstrip("—").strip().lower() for p in d.split("   ") if p.strip()]
        exact = [(k, d) for k, d, s in self._items()
                 if d.lower() == tl or str(k).lower() == tl or tl in parts(d)]
        if len(exact) == 1:
            self._matches = exact
            self._pick(0, refocus=False)     # don't pull the cursor back into this field
            return True
        # not in the list: go back to the last valid choice
        self._set_text(self._last_valid[1] if self._last_valid else "")
        self._key = self._last_valid[0] if self._last_valid else None
        if flash:
            self.flash_invalid()
        return False

    def flash_invalid(self):
        try:
            self.configure(border_color="#C62828")
            self.bell()
            self.after(1300, lambda: self.winfo_exists() and self._normal_border is not None
                       and self.configure(border_color=self._normal_border))
        except Exception:
            pass

    # ---- api ----
    def clear(self):
        self._key = None
        self._last_valid = None
        self._set_text("")
        self.hide()

    def set_key(self, key):
        """Select an item by its key (no callback). Returns False if it's not in the list."""
        for k, d, _ in self._items():
            if k == key:
                self._set_text(d)
                self.selected_key = k
                return True
        return False

    def refresh_items(self):
        """Live refresh: drop a choice that no longer exists, follow a renamed one."""
        if self._visible():
            return
        if not self._last_valid:
            return
        key, old = self._last_valid
        for k, d, _ in self._items():
            if k == key:
                if d != old and self._text().strip() == old:
                    self._set_text(d)
                    self._last_valid = (k, d)
                return
        if self._text().strip() == old:
            self.clear()

    def configure(self, require_redraw=False, **kwargs):
        if "state" in kwargs and hasattr(self, "_btn"):
            self._btn.configure(state=kwargs["state"])
            if kwargs["state"] == "disabled":
                self.hide()
        return super().configure(require_redraw=require_redraw, **kwargs)


class SearchSelect(AutoCompleteEntry):
    """A drop-in replacement for CTkOptionMenu that you can type into.

    values=[...] strings; get() returns the chosen value (never half-typed text); set(value);
    configure(values=[...]); command(value) runs when the user picks something.
    """

    def __init__(self, master, values=None, command=None, width=150, **kwargs):
        for k in ("fg_color", "button_color", "button_hover_color", "dynamic_resizing", "dropdown_fg_color"):
            kwargs.pop(k, None)
        self._values = list(values or [])
        self._command = command
        super().__init__(master, get_items=lambda: [(v, v, v) for v in self._values],
                         on_select=self._picked, width=width, allow_empty=False, **kwargs)
        if self._values:
            self.set(self._values[0])

    def _picked(self, value):
        if self._command:
            self._command(value)

    def get(self):
        return self._last_valid[1] if self._last_valid else ""

    def set(self, value):
        self._set_text(value)
        self._key = value
        self._last_valid = (value, value) if value != "" else None

    def configure(self, require_redraw=False, **kwargs):
        if "values" in kwargs:
            self._values = list(kwargs.pop("values"))
            cur = self.get()
            if cur and cur not in self._values and self._values:
                self.set(self._values[0])
        if kwargs:
            return super().configure(require_redraw=require_redraw, **kwargs)

    def cget(self, attribute_name):
        if attribute_name == "values":
            return list(self._values)
        return super().cget(attribute_name)

    def _validate(self, flash=False):
        text = self._text().strip()
        if not text and self._last_valid:           # emptied: go back rather than leave it blank
            self._set_text(self._last_valid[1])
            self._key = self._last_valid[0]
            return False
        return super()._validate(flash=flash)


def stat_card(master, title):
    """A small dashboard tile; returns (frame, value_label)."""
    frame = ctk.CTkFrame(master, corner_radius=10)
    ctk.CTkLabel(frame, text=title, text_color="gray").pack(anchor="w", padx=14, pady=(10, 0))
    value = ctk.CTkLabel(frame, text="—", font=ctk.CTkFont(size=20, weight="bold"))
    value.pack(anchor="w", padx=14, pady=(0, 10))
    return frame, value


class EditableTable(Table):
    """Table whose chosen columns can be edited in place.

    - Double-click a cell, or press Enter / F2 on a selected row, to edit.
    - Enter saves, Tab / Shift+Tab saves and moves to the next / previous editable cell,
      Esc cancels.
    get_value(iid, key) -> text to put in the editor
    on_edit(iid, key, text) -> apply the change; raise ValidationError(msg) to reject
    """

    def __init__(self, master, columns, editable, get_value, on_edit, on_error=None, row_nav=False, **kwargs):
        super().__init__(master, columns, **kwargs)
        self.row_nav = row_nav       # spreadsheet mode: Enter / ↓ save and open the next row, ↑ the previous one
        self.keys = [c[0] for c in columns]
        self.editable = list(editable)
        self.get_value = get_value
        self.on_edit = on_edit
        self.on_error = on_error
        self._editor = None
        for k in self.editable:  # mark editable headings
            heading = self.tree.heading(k)["text"]
            self.tree.heading(k, text=heading + " ✎")
        self.tree.bind("<Double-1>", self._on_double)
        self.tree.bind("<Return>", lambda e: self.edit_selected())
        self.tree.bind("<F2>", lambda e: self.edit_selected())
        if row_nav:      # typing a number on a selected row starts editing it straight away
            self.tree.bind("<Key>", self._type_to_edit, add="+")

    def _type_to_edit(self, event):
        if event.char and event.char in "0123456789." and self.selected() is not None:
            self.begin_edit(self.selected(), self.editable[0], initial=event.char)
            return "break"

    def edit_selected(self, key=None):
        iid = self.selected()
        if iid is not None:
            self.begin_edit(iid, key or self.editable[0])
        return "break"

    def _on_double(self, event):
        if self.tree.identify_region(event.x, event.y) != "cell":
            return
        iid = self.tree.identify_row(event.y)
        col = self.tree.identify_column(event.x)            # '#3'
        key = self.keys[int(col[1:]) - 1]
        self.begin_edit(iid, key if key in self.editable else self.editable[0])
        return "break"

    def begin_edit(self, iid, key, initial=None):
        self._close_editor()
        self.tree.selection_set(iid)
        self.tree.see(iid)
        self.tree.update_idletasks()
        bbox = self.tree.bbox(iid, key)
        if not bbox:
            return
        x, y, w, h = bbox
        e = tk.Entry(self.tree, font=("Segoe UI", 11), justify="right", relief="solid", borderwidth=1,
                     highlightthickness=2, highlightcolor=BRAND, highlightbackground=BRAND)
        if initial is not None:
            e.insert(0, initial)
            e.icursor(tk.END)
        else:
            e.insert(0, self.get_value(iid, key))
            e.select_range(0, tk.END)
        e.place(x=x, y=y, width=w, height=h)
        e.focus_set()
        self._editor = (e, iid, key)
        nxt = 1 if self.row_nav else 0
        e.bind("<Return>", lambda ev: self._commit(row_step=nxt) or "break")
        e.bind("<KP_Enter>", lambda ev: self._commit(row_step=nxt) or "break")
        if self.row_nav:
            e.bind("<Down>", lambda ev: self._commit(row_step=1) or "break")
            e.bind("<Up>", lambda ev: self._commit(row_step=-1) or "break")
        e.bind("<Tab>", lambda ev: self._commit(step=1) or "break")
        e.bind("<Shift-Tab>", lambda ev: self._commit(step=-1) or "break")
        e.bind("<ISO_Left_Tab>", lambda ev: self._commit(step=-1) or "break")
        e.bind("<Escape>", lambda ev: self._close_editor(refocus=True) or "break")
        e.bind("<FocusOut>", lambda ev: self._commit(from_focus_out=True))

    def _close_editor(self, refocus=False):
        if self._editor:
            e = self._editor[0]
            self._editor = None
            e.destroy()
            if refocus:
                self.tree.focus_set()

    def _commit(self, step=0, from_focus_out=False, row_step=0):
        if not self._editor:
            return
        e, iid, key = self._editor
        text = e.get()
        self._editor = None          # guard against FocusOut firing a second commit
        e.destroy()
        try:
            self.on_edit(iid, key, text)
        except ValidationError_ as err:
            if self.on_error:
                self.on_error(str(err))
            if not from_focus_out:
                self.after(10, lambda: self.begin_edit(iid, key))
            return
        if from_focus_out:
            return
        if row_step and self.tree.exists(iid):
            target = self.tree.next(iid) if row_step > 0 else self.tree.prev(iid)
            if target:
                self.after(10, lambda: self.begin_edit(target, key))
                return
        if step and self.tree.exists(iid):
            i = self.editable.index(key) + step
            if 0 <= i < len(self.editable):
                self.after(10, lambda: self.begin_edit(iid, self.editable[i]))
                return
        if not self.tree.selection() and self.tree.exists(iid):
            self.tree.selection_set(iid)
        self.tree.focus_set()


# imported late to avoid a circular import at module load
from database import ValidationError as ValidationError_  # noqa: E402


class DateEntry(ctk.CTkFrame):
    """A date box (YYYY-MM-DD) with a pop-up calendar. get()/set() like an entry."""

    def __init__(self, master, width=110, command=None, **kwargs):
        super().__init__(master, fg_color="transparent", **kwargs)
        import datetime as _dt
        self._dt = _dt
        self.command = command
        self.entry = ctk.CTkEntry(self, width=width, justify="center")
        self.entry.pack(side="left")
        self.btn = ctk.CTkButton(self, text="▾", width=28, fg_color=BRAND, hover_color=BRAND_HOVER,
                                 command=self.open_calendar)
        self.btn.pack(side="left", padx=(2, 0))
        self.entry.bind("<Return>", lambda e: self._changed())
        self.entry.bind("<FocusOut>", lambda e: self._changed(quiet=True))
        add_input_rule(self.entry, "date")             # digits and '-' only, YYYY-MM-DD checked when leaving
        self._cal_popup = None

    def get(self):
        return self.entry.get().strip()

    def set(self, value):
        state = self.entry.cget("state")
        self.entry.configure(state="normal")          # a disabled entry ignores changes
        self.entry.delete(0, "end")
        self.entry.insert(0, str(value))
        self.entry.configure(state=state)

    def configure_state(self, enabled):
        state = "normal" if enabled else "disabled"
        self.entry.configure(state=state)
        self.btn.configure(state=state)

    def _changed(self, quiet=False):
        if self.command and not quiet:
            self.command()

    # ---- calendar ----
    def open_calendar(self):
        import calendar
        if self._cal_popup is not None:
            self._cal_close()
            return
        try:
            cur = self._dt.date.fromisoformat(self.get())
        except ValueError:
            cur = self._dt.date.today()
        self._cal_month = (cur.year, cur.month)
        top = ctk.CTkToplevel(self)
        top.overrideredirect(True)
        top.attributes("-topmost", True)
        self._cal_popup = top
        frame = ctk.CTkFrame(top, border_width=1, border_color=BRAND)
        frame.pack()
        head = ctk.CTkFrame(frame, fg_color="transparent")
        head.pack(fill="x", padx=6, pady=(6, 2))
        ctk.CTkButton(head, text="◀", width=28, fg_color=BRAND, hover_color=BRAND_HOVER,
                      command=lambda: self._cal_step(-1)).pack(side="left")
        self._cal_title = ctk.CTkLabel(head, text="", font=ctk.CTkFont(weight="bold"))
        self._cal_title.pack(side="left", expand=True)
        ctk.CTkButton(head, text="▶", width=28, fg_color=BRAND, hover_color=BRAND_HOVER,
                      command=lambda: self._cal_step(1)).pack(side="right")
        self._cal_grid = ctk.CTkFrame(frame, fg_color="transparent")
        self._cal_grid.pack(padx=6, pady=2)
        foot = ctk.CTkFrame(frame, fg_color="transparent")
        foot.pack(fill="x", padx=6, pady=(2, 6))
        ctk.CTkButton(foot, text="Today", width=70, height=24, fg_color="transparent", border_width=1,
                      text_color=("gray20", "gray80"),
                      command=lambda: self._cal_pick(self._dt.date.today())).pack(side="left")
        ctk.CTkButton(foot, text="Close", width=60, height=24, fg_color="transparent", border_width=1,
                      text_color=("gray20", "gray80"), command=self._cal_close).pack(side="right")
        self._cal_mod = calendar
        self._cal_selected = cur
        self._cal_draw()
        self.update_idletasks()
        top.geometry(f"+{self.entry.winfo_rootx()}+{self.entry.winfo_rooty() + self.entry.winfo_height() + 2}")
        top.bind("<Escape>", lambda e: self._cal_close())
        top.after(50, top.focus_force)
        top.grab_set()
        top.bind("<Button-1>", self._cal_click_outside, add="+")

    def _cal_click_outside(self, e):
        p = self._cal_popup
        if p is None:
            return
        x, y = e.x_root, e.y_root
        if not (p.winfo_rootx() <= x <= p.winfo_rootx() + p.winfo_width()
                and p.winfo_rooty() <= y <= p.winfo_rooty() + p.winfo_height()):
            self._cal_close()

    def _cal_draw(self):
        for w in self._cal_grid.winfo_children():
            w.destroy()
        y, m = self._cal_month
        self._cal_title.configure(text=f"{self._cal_mod.month_name[m]} {y}")
        for c, d in enumerate(["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"]):
            ctk.CTkLabel(self._cal_grid, text=d, width=30, text_color="gray").grid(row=0, column=c)
        today = self._dt.date.today()
        for r, week in enumerate(self._cal_mod.monthcalendar(y, m), start=1):
            for c, day in enumerate(week):
                if not day:
                    continue
                d = self._dt.date(y, m, day)
                chosen = d == self._cal_selected
                ctk.CTkButton(self._cal_grid, text=str(day), width=30, height=26, corner_radius=6,
                              fg_color=BRAND if chosen else "transparent",
                              hover_color=BRAND_HOVER if chosen else ("gray80", "gray30"),
                              text_color="white" if chosen else (BRAND if d == today else ("gray10", "gray90")),
                              border_width=1 if d == today and not chosen else 0, border_color=BRAND,
                              command=lambda d=d: self._cal_pick(d)).grid(row=r, column=c, padx=1, pady=1)

    def _cal_step(self, n):
        y, m = self._cal_month
        m += n
        self._cal_month = (y + (m - 1) // 12, (m - 1) % 12 + 1)
        self._cal_draw()

    def _cal_pick(self, d):
        self.set(d.isoformat())
        self._cal_close()
        self._changed()

    def _cal_close(self):
        if self._cal_popup is not None:
            try:
                self._cal_popup.grab_release()
                self._cal_popup.destroy()
            except Exception:
                pass
            self._cal_popup = None


# --------------------------------------------------------------------------- #
# Active-session banner (top of the main app and the Finance window)
# --------------------------------------------------------------------------- #
class SessionBar(ctk.CTkFrame):
    """Shows the active session number and when it started, or a red 'no active session' warning.
    on_click: optional callback for the button (e.g. open the Sessions screen)."""

    def __init__(self, master, accent="#B3261E", on_click=None, button_text="Sessions ›"):
        super().__init__(master, corner_radius=10, fg_color=("#F4F1EE", "#2B2B2B"), border_width=1,
                         border_color=("#DDD5CF", "#3A3A3A"))
        self.accent = accent
        self.dot = ctk.CTkLabel(self, text="●", font=ctk.CTkFont(size=16), width=18)
        self.dot.pack(side="left", padx=(12, 4), pady=6)
        self.main = ctk.CTkLabel(self, text="", font=ctk.CTkFont(size=15, weight="bold"), anchor="w")
        self.main.pack(side="left", pady=6)
        self.sub = ctk.CTkLabel(self, text="", text_color="gray", anchor="w")
        self.sub.pack(side="left", padx=(12, 0), pady=6)
        if on_click:
            ctk.CTkButton(self, text=button_text, width=96, height=28, fg_color=accent, command=on_click).pack(
                side="right", padx=8, pady=6)
        self.refresh()

    def refresh(self):
        import database as db
        from datetime import datetime
        try:
            ses = db.get_active_session()
        except Exception:
            ses = None
        if ses:
            started = ses["started_at"]
            try:
                days = (datetime.now().date() - datetime.fromisoformat(started).date()).days + 1
            except ValueError:
                days = 1
            self.dot.configure(text_color="#2E7D32")
            self.main.configure(text=f"Active Session: {ses['session_no']}", text_color=self.accent)
            self.sub.configure(text=f"Started {started[:16]}  ·  day {days}")
        else:
            self.dot.configure(text_color="#C62828")
            self.main.configure(text="No active session", text_color="#C62828")
            self.sub.configure(text="Bills, reconciliations and stock entries are blocked — start a new session.")


# --------------------------------------------------------------------------- #
# Top Notification Bar (main app + Finance window)
# --------------------------------------------------------------------------- #
ALERT_RED = ("#C62828", "#E57373")
ALERT_AMBER = ("#B26A00", "#F0A030")
ALERT_OK = ("#5F6B76", "#5F6B76")


class NotificationBar(ctk.CTkFrame):
    """Compact bar of live, colour-coded alert badges. Clicking a badge opens the Alert Center on that tab.
    Refreshes every 60 s and right after any save (database commit listener)."""

    BADGES = [("cheques", "Cheques"), ("stock", "Stock"), ("dues", "Shop Dues"), ("supplier", "Supplier Dues"),
              ("ops", "Routes / Loans")]
    INTERVAL_MS = 60_000

    def __init__(self, master, open_alerts, accent="#B3261E"):
        super().__init__(master, corner_radius=10, fg_color=("#F7F7F8", "#262626"), border_width=1,
                         border_color=("#E1E1E4", "#3A3A3A"))
        self.open_alerts = open_alerts
        ctk.CTkLabel(self, text="🔔 Alerts", font=ctk.CTkFont(size=12, weight="bold"),
                     text_color=("gray25", "gray80")).pack(side="left", padx=(12, 6), pady=5)
        self.buttons = {}
        for key, _ in self.BADGES:
            b = ctk.CTkButton(self, text="…", height=26, width=40, corner_radius=13,
                              font=ctk.CTkFont(size=11, weight="bold"),
                              fg_color=ALERT_OK, hover_color=("#4A545D", "#4A545D"),
                              command=lambda k=key: self.open_alerts(k))
            b.pack(side="left", padx=2, pady=5)
            self.buttons[key] = b
        ctk.CTkButton(self, text="View All Alerts", height=26, width=110, fg_color=accent,
                      font=ctk.CTkFont(size=11, weight="bold"),
                      command=lambda: self.open_alerts(None)).pack(side="right", padx=(6, 10), pady=5)
        self.updated = ctk.CTkLabel(self, text="", text_color="gray", font=ctk.CTkFont(size=10))
        self._pending = False
        self._job = None
        import database as db
        self._listener = self._schedule
        db.add_commit_listener(self._listener)
        self.bind("<Destroy>", self._on_destroy, add="+")
        self.refresh()

    def _on_destroy(self, event):
        if event.widget is self:
            import database as db
            db.remove_commit_listener(self._listener)
            if self._job:
                try:
                    self.after_cancel(self._job)
                except Exception:
                    pass

    def _schedule(self):
        """A save just happened: refresh once the current action has finished."""
        if not self._pending:
            self._pending = True
            try:
                self.after(150, self.refresh)
            except Exception:
                self._pending = False

    @staticmethod
    def _colour(button, red, amber):
        if red:
            button.configure(fg_color=ALERT_RED, hover_color=("#A32020", "#C85A5A"))
        elif amber:
            button.configure(fg_color=ALERT_AMBER, hover_color=("#8F5600", "#D08A20"))
        else:
            button.configure(fg_color=ALERT_OK, hover_color=("#4A545D", "#4A545D"))

    def refresh(self):
        self._pending = False
        if self._job:
            try:
                self.after_cancel(self._job)
            except Exception:
                pass
        try:
            import alerts
            s = alerts.summary()
        except Exception as e:                         # never let the bar break a screen
            self.updated.configure(text=f"alerts unavailable ({type(e).__name__})")
            self._job = self.after(self.INTERVAL_MS, self.refresh)
            return
        b = self.buttons
        b["cheques"].configure(text=f"Checks: {s['cheque_soon']} Due Soon / {s['cheque_overdue']} Overdue")
        self._colour(b["cheques"], s["cheque_overdue"], s["cheque_soon"])
        b["stock"].configure(text=f"Stock: {s['stock_out']} Out | {s['stock_low']} Low")
        self._colour(b["stock"], s["stock_out"], s["stock_low"])
        b["dues"].configure(text=f"Shop Dues: {s['dues_overdue']} Overdue")
        self._colour(b["dues"], s["dues_overdue"], False)
        b["supplier"].configure(text=f"Supplier Dues: {s['supplier_pending']} Pending")
        self._colour(b["supplier"], False, s["supplier_pending"])
        b["ops"].configure(text=f"Routes Open: {s['routes_open']} | Loans Due: {s['loans_due']}")
        self._colour(b["ops"], s["routes_late"] or s["loans_overdue"], s["routes_open"] or s["loans_due"])
        from datetime import datetime
        self.updated.configure(text=f"updated {datetime.now():%H:%M}")
        self._job = self.after(self.INTERVAL_MS, self.refresh)


# --------------------------------------------------------------------------- #
# Bank dropdown (Bank Registry)
# --------------------------------------------------------------------------- #
CHOOSE_BANK = "— choose bank —"


class BankSelect(SearchSelect):
    """Searchable dropdown of the ACTIVE banks in the Bank Registry ('BOC', 'Com', 'Sampath' … filter at once).
    get_bank() -> registered bank name, or '' when nothing valid is chosen. Follows Settings changes live."""

    def __init__(self, master, width=190, with_all=None, **kwargs):
        self._with_all = with_all              # e.g. "All banks" for filters
        super().__init__(master, values=[], width=width, **kwargs)
        self.refresh_items()

    def _labels(self):
        import database as db
        self._by_label = {db.bank_label(b): b["bank_name"] for b in db.get_banks(active_only=True)}
        first = [self._with_all] if self._with_all else [CHOOSE_BANK]
        return first + list(self._by_label)

    def refresh_items(self):
        cur = self.get() if hasattr(self, "_by_label") else ""
        vals = self._labels()
        SearchSelect.configure(self, values=vals)
        self.set(cur if cur in vals else vals[0])

    def get_bank(self):
        return getattr(self, "_by_label", {}).get(self.get(), "")

    def reset(self):
        self.refresh_items()
        self.set(self._with_all or CHOOSE_BANK)


# --------------------------------------------------------------------------- #
# Live input rules + red field highlighting (used by every form)
# --------------------------------------------------------------------------- #
import re as _re

ERROR_RED = "#D32F2F"
_RULES = {
    # kind: (allowed-while-typing regex for the whole text, max length, final check regex or None, hint)
    "phone": (r"\d*", 10, r"0\d{9}", "10 digits starting with 0, e.g. 0771234567"),
    "nic": (r"\d{0,9}|\d{9}[VvXx]|\d{10,12}", 12, r"\d{9}[VvXx]|\d{12}",
            "old 9 digits + V/X (901234567V) or new 12 digits (199012345678)"),
    "cheque": (r"\d*", 6, r"\d{6}", "6 digits"),
    "email": (r"\S*", 120, r"[A-Za-z0-9._%+'-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}",
              "name@domain.com"),
    "date": (r"[\d-]*", 10, r"\d{4}-\d{2}-\d{2}", "YYYY-MM-DD"),
    "money": (r"[\d,]*\.?\d{0,2}", 15, None, "a number"),
    "kg": (r"[\d,]*\.?\d{0,3}", 12, None, "a number"),
    "int": (r"\d*", 6, None, "a whole number"),
}


def _tk_entry(widget):
    return getattr(widget, "_entry", widget)


def flag_field(widget, on=True):
    """Red border on a field (on=False restores it). The red clears by itself on the next key press."""
    w = widget.entry if isinstance(widget, DateEntry) else widget
    try:
        if not hasattr(w, "_normal_border"):
            w._normal_border = (w.cget("border_color"), w.cget("border_width"))
        if on:
            w.configure(border_color=ERROR_RED, border_width=2)
            if not getattr(w, "_unflag_bound", False):
                w.bind("<Key>", lambda e, x=w: flag_field(x, False), add="+")
                w._unflag_bound = True
        else:
            w.configure(border_color=w._normal_border[0], border_width=w._normal_border[1])
    except Exception:
        pass


def _check_complete(w, kind, required):
    text = w.get().strip()
    if getattr(w, "_placeholder_text_active", False):
        text = ""
    if kind == "date" and _re.fullmatch(r"\d{8}", text):      # 20261116 → 2026-11-16
        text = f"{text[:4]}-{text[4:6]}-{text[6:]}"
        w.delete(0, "end")
        w.insert(0, text)
    final = _RULES[kind][2]
    bad = (not text and required) or (text and final and not _re.fullmatch(final, text))
    if kind == "date" and text and not bad:
        import datetime as _dt
        try:
            _dt.date.fromisoformat(text)
        except ValueError:
            bad = True
    flag_field(w, bool(bad))
    return not bad


def add_input_rule(entry, kind, required=False):
    """Live filter: keystrokes / pastes that don't fit the rule are blocked (digits only, max length …);
    leaving the field checks the full format and turns the border red if it's incomplete or wrong."""
    allowed, maxlen, _, _ = _RULES[kind]
    tk_e = _tk_entry(entry)

    def ok(proposed):
        try:
            if proposed == str(entry.cget("placeholder_text") or "\x00"):
                return True
        except Exception:
            pass
        try:
            if tk_e.focus_get() is not tk_e:          # programmatic fills (loading a record, placeholders)
                return True
        except Exception:
            return True
        return len(proposed) <= maxlen and _re.fullmatch(allowed, proposed) is not None
    vcmd = (tk_e.register(ok), "%P")
    tk_e.configure(validate="key", validatecommand=vcmd)
    entry.bind("<FocusOut>", lambda e: _check_complete(entry, kind, required), add="+")
    entry._input_rule = kind
    return entry


def rule_hint(kind):
    return _RULES[kind][3]


def show_invalid(parent, title, err, fields=None):
    """Show a validation error; if it names a field we know, outline that field in red and put the cursor there."""
    from tkinter import messagebox
    key = getattr(err, "field", None)
    w = (fields or {}).get(key) if key else None
    if w is not None:
        flag_field(w)
        try:
            (w.entry if isinstance(w, DateEntry) else w).focus_set()
        except Exception:
            pass
    messagebox.showwarning(title, str(err), parent=parent)
