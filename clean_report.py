"""One clean look for every report (Reports Center, Finance, Farm, Live, Own Shops) — on screen and in Excel.

* ESSENTIAL — the columns each report shows (the rest stay in the data, they are just not displayed):
      "key"   always shown
      "key?"  shown only when some row has a value (not blank / not 0)
      "key~"  shown only when the rows differ (e.g. the Shop column when one shop is chosen is hidden)
* trim(res, scope, name)       → the result with only those columns (rows are untouched)
* SummaryBlock                 → the short labelled "Summary" box under the table
* mark_totals(table, res, rows)→ TOTAL / subtotal rows bold on a light-blue band
* write_sheet(ws, …)           → the clean single-sheet Excel layout (bold headers, TOTAL row, summary box,
                                  0.00 weights, #,##0.00 money, auto-fitted widths, landscape one page wide)
"""

from datetime import datetime

TOTAL_BG = "#D9E2EC"
HEAD_BG = "D9E2EC"
BAND_FG = "#1F3A5F"
BAND_BG = ("#E3EAF3", "#22303F")

ESSENTIAL = {
    # ---- Reports Center ----
    ("rc", "Current Live Stock"): ["name", "category~", "quantity_kg", "buying_price", "selling_price", "cost_value",
                                   "sell_value", "potential"],
    ("rc", "Date-Wise Stock Movement (Stock Log)"): ["name", "opening", "purchases", "free_in?", "lorry_out", "unload", "to_shops",
                                                     "bills_out?", "returns?", "written_off", "count_adj?",
                                                     "closing"],
    ("rc", "Stock Adjustments (Damaged/Expired)"): ["adj_date", "adj_no", "product", "reason", "qty", "loss"],
    ("rc", "Count Correction Report"): ["cc_date", "product", "system_kg", "actual_kg", "diff_kg", "value"],
    ("rc", "Sales Report (Net Sales & Returns)"): ["product", "qty", "discount?", "ret_value?", "net_sale", "profit",
                                                   "margin"],
    ("rc", "Bill-Wise Detailed Report"): ["order_date", "bill_no", "shop", "route~", "qty", "net_sale", "profit",
                                          "status~"],
    ("rc", "SR Performance Report"): ["sr", "bills", "qty", "net_sale", "ret_pct", "profit", "margin"],
    ("rc", "Route-Wise Sales Report"): ["route", "bills", "qty", "net_sale", "ret_pct", "profit", "margin"],
    ("rc", "Supplier Inward Purchase Report"): ["invoice_date", "grn_no", "supplier", "product", "paid", "free",
                                                "received", "unit_cost", "cost"],
    ("rc", "Unload Shrinkage & SR Shortages"): ["date", "type", "route~", "sr", "product", "kg", "value", "status"],
    # ---- Finance ----
    ("fin", "Collections: Cash vs Cheque vs Due"): ["shop", "bills", "amount", "cash", "cheque", "due",
                                                    "collected_pct"],
    ("fin", "Payments Received (Receipts)"): ["receipt_date", "receipt_no", "shop", "method_label", "amount",
                                              "status_label"],
    ("fin", "Route Cash Handover & Shortages"): ["date", "route", "sr", "expected", "handed", "shortage", "charged?",
                                                 "over?", "status"],
    ("fin", "Cash & Bank Flow"): ["date", "type", "ref", "party", "channel", "in", "out"],
    ("fin", "Staff Loan Disbursements & Repayments"): ["date", "kind", "employee", "out", "in", "status"],
    ("fin", "Cheques: Pending / Cleared / Bounced"): ["cheque_date", "dir_label~", "cheque_no", "party", "amount",
                                                      "status_label", "countdown?"],
    ("fin", "Supplier Payment History"): ["payment_date", "payment_no", "supplier", "method_label", "amount",
                                          "status_label"],
    ("fin", "Expense Breakdown by Category"): ["category", "count", "total", "share"],
    ("fin", "Expense List"): ["expense_date", "expense_no", "category", "amount", "method_label", "notes?"],
    ("fin", "Loan Schedules"): ["due_date", "loan~", "no", "installment", "paid_date", "late_fee?", "total_paid",
                                "balance", "status"],
    ("fin", "Loan Summary"): ["name", "principal", "installment", "months", "paid_count", "remaining_balance",
                              "next_due", "status"],
    # ---- Farm ----
    ("farm", "Batch Summary & Live Flock Status"): ["batch", "placed", "status", "live", "mortality", "weight", "age",
                                                    "cost", "net"],
    ("farm", "Daily Flock, Mortality & Average Weight History"): ["batch~", "date", "day", "deaths", "sold?",
                                                                  "closing", "weight", "cum_mort"],
    ("farm", "Booster Stock, Usage, Waste & Remaining Balance"): ["batch~", "name", "unit", "opening", "received",
                                                                  "used", "wasted", "balance"],
    ("farm", "Farm Expenses, Receipts & Running Balance Ledger"): ["date", "scope", "category", "description", "out",
                                                                   "in", "balance"],
    # ---- Live ----
    ("live", "history"): ["date", "day", "run_no", "animal~", "supplier", "farm?", "live", "labor?", "cost", "net",
                          "dress", "var?", "profit"],
    ("live", "supplier"): ["rank", "supplier", "animal~", "runs", "live", "yield", "var_pct", "ppk"],
    # ---- Own Shops ----
    ("os", "Shop Daily Summary"): ["shop~", "session", "status", "sales_kg", "net", "gp", "exp", "cash_diff",
                                     "profit"],
    ("os", "Stock Balancing by Product"): ["shop~", "product", "opening", "transfers", "grn?", "sales", "wastage?",
                                           "variance?", "closing"],
    ("os", "Shop Sales & Profit"): ["shop", "kg", "net", "gp", "gp_pct", "exp", "loss?", "profit"],
    ("os", "Shop Finance & Cash Balancing"): ["day", "shop~", "total", "cash", "card?", "cheque?", "credit?",
                                              "cash_exp", "handover"],
    ("os", "Shop Stock & Movement Log"): ["log_date", "shop~", "type", "product", "change_kg", "value", "reference"],
    ("os", "Shop Expense Breakdown"): ["exp_date", "shop~", "category", "description", "paid", "amount"],
    ("os", "Shop Stock Inward Report"): ["inward_date", "shop~", "inward_no", "source_label", "product", "actual_kg",
                                         "transit_kg?", "line_total"],
    ("os", "Shop Day Cash Handover"): ["shop~", "session", "status", "keeper", "total", "expected", "handed",
                                                "shortage", "deducted?"],
    ("os", "Day Sales & Closing Stock"): ["shop~", "session", "status", "product", "available", "sold", "closing",
                                          "price", "value", "gp"],
}


# A bold TOTAL row is added to these reports (they have none of their own) — only the columns that add up.
TOTALS = {
    ("rc", "Current Live Stock"): ["quantity_kg", "cost_value", "sell_value", "potential"],
    ("rc", "Date-Wise Stock Movement (Stock Log)"): ["opening", "purchases", "free_in", "lorry_out", "unload", "to_shops",
                                                     "bills_out", "returns", "written_off", "count_adj", "closing"],
    ("rc", "Stock Adjustments (Damaged/Expired)"): ["qty", "loss"],
    ("rc", "Count Correction Report"): ["diff_kg", "value"],
    ("rc", "Sales Report (Net Sales & Returns)"): ["qty", "discount", "ret_value", "net_sale", "profit"],
    ("rc", "Bill-Wise Detailed Report"): ["qty", "net_sale", "profit"],
    ("rc", "SR Performance Report"): ["bills", "qty", "net_sale", "profit"],
    ("rc", "Route-Wise Sales Report"): ["bills", "qty", "net_sale", "profit"],
    ("rc", "Supplier Inward Purchase Report"): ["paid", "free", "received", "cost"],
    ("rc", "Unload Shrinkage & SR Shortages"): ["kg", "value"],
    ("fin", "Collections: Cash vs Cheque vs Due"): ["bills", "amount", "cash", "cheque", "due"],
    ("fin", "Payments Received (Receipts)"): ["amount"],
    ("fin", "Route Cash Handover & Shortages"): ["expected", "handed", "shortage", "charged", "over"],
    ("fin", "Cash & Bank Flow"): ["in", "out"],
    ("fin", "Staff Loan Disbursements & Repayments"): ["out", "in"],
    ("fin", "Supplier Payment History"): ["amount"],
    ("fin", "Expense Breakdown by Category"): ["count", "total"],
    ("fin", "Expense List"): ["amount"],
    ("fin", "Loan Schedules"): ["installment", "late_fee", "total_paid"],
    ("fin", "Loan Summary"): ["principal", "remaining_balance"],
    ("farm", "Batch Summary & Live Flock Status"): ["live", "cost", "net"],
    ("farm", "Daily Flock, Mortality & Average Weight History"): ["deaths", "sold"],
    ("farm", "Farm Expenses, Receipts & Running Balance Ledger"): ["out", "in"],
    ("live", "history"): ["live", "labor", "cost", "net", "profit"],
    ("live", "supplier"): ["runs", "live"],
    ("os", "Stock Balancing by Product"): ["opening", "transfers", "grn", "sales", "wastage", "variance", "closing"],
    ("os", "Shop Stock & Movement Log"): ["change_kg", "value"],
    ("os", "Shop Expense Breakdown"): ["amount"],
    ("os", "Shop Stock Inward Report"): ["actual_kg", "transit_kg", "line_total"],
}


# --------------------------------------------------------------------------- #
# Rows
# --------------------------------------------------------------------------- #
def is_total(res, row):
    """TOTAL / subtotal rows: _subtotal / _total flags, a 'total' / 'bold' row tag, or a cell that says TOTAL."""
    if row.get("_subtotal") or row.get("_total"):
        return True
    tagger = res.get("row_tag")
    if tagger:
        try:
            if tagger(row) in ("total", "bold"):
                return True
        except Exception:               # noqa: BLE001 — a tagger that can't read a row isn't a total
            pass
    return any(isinstance(v, str) and v.strip().upper() == "TOTAL" for k, v in row.items() if not k.startswith("_"))


def _has_value(v):
    return v not in (None, "", 0, 0.0)


def _add_total(res, scope, name):
    keys = TOTALS.get((scope, name))
    body = [r for r in res.get("rows") or [] if not is_total(res, r)]
    if not keys or len(body) < 2 or len(body) != len(res["rows"]):
        return res
    kinds = {c[0]: c[2] for c in res["columns"]}
    total = {"_subtotal": True, "_total": True}
    import database as _db
    units = {_db.norm_unit(r.get("_unit")) for r in body if r.get("_unit")}
    for k in keys:
        if k in kinds:
            nd = 3 if kinds[k] == "kg" else 0 if kinds[k] == "int" else 2
            total[k] = round(sum(r.get(k) or 0 for r in body if isinstance(r.get(k), (int, float))), nd)
            if kinds[k] in UNIT_KINDS and units:
                kg_t, pkt_t = _db.split_unit_totals([r for r in body if isinstance(r.get(k), (int, float))], k,
                                                    "_unit")
                total[k] = (round(kg_t, 3) if not pkt_t else            # never one mixed kg + packets number
                            _db.fmt_unit_totals(kg_t, pkt_t))
    first = res["columns"][0][0]
    total[first] = "TOTAL"
    out = {**res, "rows": list(res["rows"]) + [total]}
    tagger = res.get("row_tag")
    if len(units) == 1:
        total["_unit"] = units.pop()
    if tagger:                       # the report's own row colouring never sees the TOTAL row
        out["row_tag"] = lambda r, _t=tagger: None if r.get("_total") else _t(r)
    return out


def trim(res, scope, name):
    """Keep only the essential columns of this report (see ESSENTIAL). The rows are not changed."""
    res = _add_total(res, scope, name)
    if res.get("tables"):            # a breakdown table that is itself a known report gets the same columns
        subs = []
        for title, sub in res["tables"]:
            match = next((n for (sc, n) in ESSENTIAL if sc == scope and n != name and str(title).startswith(n)), None)
            subs.append((title, trim(sub, scope, match) if match else sub))
        res = {**res, "tables": subs}
    spec = ESSENTIAL.get((scope, name))
    if not spec or not res.get("columns"):
        return res
    by_key = {c[0]: c for c in res["columns"]}
    body = [r for r in res["rows"] if not is_total(res, r)]
    keep = []
    for k in spec:
        flag = k[-1] if k[-1] in "?~" else ""
        key = k.rstrip("?~")
        if key not in by_key:
            continue
        if flag == "?" and not any(_has_value(r.get(key)) for r in body):
            continue
        if flag == "~" and len({str(r.get(key)) for r in body}) <= 1:
            continue
        keep.append(by_key[key])
    if not keep:
        return res
    out = dict(res)
    out["columns"] = keep
    # a TOTAL row whose label sat in a hidden column gets its label in the first column shown
    first = keep[0][0]
    shown = {c[0] for c in keep}
    rows = []
    for r in res["rows"]:
        if is_total(res, r):
            hidden = [v for k, v in r.items() if k not in shown and not k.startswith("_") and isinstance(v, str) and v]
            says_total = any("TOTAL" in str(r.get(k) or "").upper() for k in shown)
            tot_label = next((v for v in hidden if "TOTAL" in v.upper()), None)
            if not r.get(first):
                if hidden:
                    r = {**r, first: tot_label or hidden[0]}
                elif not says_total:
                    r = {**r, first: "TOTAL"}
            elif tot_label and not says_total:          # e.g. the Shop column (hidden) said TOTAL
                r = {**r, first: f"{tot_label} · {r[first]}"}
        rows.append(r)
    out["rows"] = rows
    return out


# --------------------------------------------------------------------------- #
# On screen
# --------------------------------------------------------------------------- #
def style_table(table):
    table.tree.tag_configure("total", font=("Segoe UI", 10, "bold"), background=TOTAL_BG, foreground="#1F1F1F")


# --------------------------------------------------------------------------- #
# Units (KG / Packet) in reports: a row may carry "_unit"; its "kg" kind cells then show "15.500 kg" / "50 pkt".
# A quantity that combines kg and packets is text ("15.500 kg · 50 pkt"), never one mixed number.
# --------------------------------------------------------------------------- #
UNIT_KINDS = ("kg", "kg3", "signed_kg")


def unit_cell(row, kind, value, base):
    """Display text of one cell: base(value, kind) for normal cells, the unit-aware text for quantity cells."""
    if value is None or value == "":
        return ""
    if isinstance(value, str) and kind in UNIT_KINDS:
        return value
    if kind in UNIT_KINDS and isinstance(row, dict) and row.get("_unit"):
        import database as _db
        text = _db.fmt_qty(value, row["_unit"])
        return ("+" + text) if kind == "signed_kg" and value > 0 else text
    if kind == "pkt":
        return f"{int(round(value)):,} pkt"
    return base(value, kind)


def mark_totals(table, res, rows, iid=str):
    """After table.load(): put every TOTAL / subtotal row on the bold light-blue band."""
    style_table(table)
    for i, r in enumerate(rows):
        if is_total(res, r):
            try:
                table.tree.item(iid(i), tags=("total",))
            except Exception:           # noqa: BLE001 — row not in the table (e.g. an 'empty' placeholder)
                pass


def band(parent):
    """The light-blue title band (shop / session / period) used above every report table."""
    import customtkinter as ctk
    return ctk.CTkLabel(parent, text="", font=ctk.CTkFont(size=15, weight="bold"), text_color=BAND_FG,
                        fg_color=BAND_BG, corner_radius=8, anchor="w")




def SummaryBlock(parent, **kw):
    """The 'Summary' box: label · value lines (5 per column), negatives in red."""
    import customtkinter as ctk

    class _Block(ctk.CTkFrame):
        def show(self, summary, fmt, title="Summary"):
            for w in self.winfo_children():
                w.destroy()
            summary = list(summary or [])
            if not summary:
                self.grid_remove() if self.winfo_manager() == "grid" else None
                return
            ctk.CTkLabel(self, text=title, font=ctk.CTkFont(size=14, weight="bold")).grid(
                row=0, column=0, columnspan=9, sticky="w", padx=12, pady=(8, 2))
            n = len(summary)
            per = n if n <= 5 else -(-n // -(-n // 4))      # up to 5 lines; longer lists: ≤ 4 per column
            for i, (label, value, kind) in enumerate(summary):
                col, row = divmod(i, per)
                c = col * 3
                neg = isinstance(value, (int, float)) and value < -0.004
                ctk.CTkLabel(self, text=label, anchor="w", font=ctk.CTkFont(weight="bold")).grid(
                    row=row + 1, column=c, sticky="w", padx=(12, 8), pady=1)
                ctk.CTkLabel(self, text=fmt(value, kind), anchor="e", font=ctk.CTkFont(size=14, weight="bold"),
                             text_color="#C62828" if neg else ("gray10", "gray90")).grid(
                    row=row + 1, column=c + 1, sticky="e", padx=(8, 28), pady=1)
            last = (len(summary) - 1) // per * 3 + 2
            self.grid_columnconfigure(last, weight=1)
            self.grid_rowconfigure(min(n, per) + 1, minsize=8)

    return _Block(parent, **kw)


# --------------------------------------------------------------------------- #
# Excel
# --------------------------------------------------------------------------- #
NUMFMT = {"kg": "#,##0.00;[Red]-#,##0.00", "money": "#,##0.00;[Red]-#,##0.00", "int": "#,##0", "qty": "#,##0.00",
          "pct": '0.00"%";[Red]-0.00"%"', "signed": "+#,##0;[Red]-#,##0;0",
          "signed_kg": "+#,##0.00;[Red]-#,##0.00;0.00", "signed_pct": '+0.00"%";[Red]-0.00"%";0.00"%"',
          "kg3": "#,##0.000;[Red]-#,##0.000", "pkt": '#,##0 "pkt";[Red]-#,##0 "pkt"',
          "days": "General"}          # payable days: 21 or 21.5
# quantity cells of rows with a unit: the number stays a number (sums / filters work), Excel shows the unit
UNIT_NUMFMT = {"KG": '#,##0.000 "kg";[Red]-#,##0.000 "kg"', "Packet": '#,##0 "pkt";[Red]-#,##0 "pkt"',
               "Egg": '#,##0 "egg";[Red]-#,##0 "egg"'}


def write_sheet(ws, title, info, res):
    """One clean worksheet. info: [(label, value)] header lines (e.g. ('Shop', 'Diyasenpura'), ('Period', …))."""
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter

    bold, norm = Font(name="Arial", bold=True), Font(name="Arial")
    small = Font(name="Arial", size=9, color="555555")
    fill = PatternFill("solid", start_color=HEAD_BG)
    thin = Side(style="thin", color="999999")
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    widths = {}

    def fit(col, text, cap=60):
        widths[col] = max(widths.get(col, 0), min(len(text), cap))

    ws["A1"] = title
    ws["A1"].font = Font(name="Arial", size=14, bold=True)
    r = 1
    for label, value in list(info or []) + [("Generated", f"{datetime.now():%Y-%m-%d %H:%M}")]:
        if value in (None, ""):
            continue
        r += 1
        ws.cell(row=r, column=1, value=label).font = bold
        ws.cell(row=r, column=2, value=value).font = norm
        fit(1, str(label))

    def table(t, r, heading=None):
        cols = t["columns"]
        if heading:
            r += 1
            ws.cell(row=r, column=1, value=heading).font = Font(name="Arial", size=12, bold=True)
        r += 1
        for c, (_, head, _, _) in enumerate(cols, 1):
            cell = ws.cell(row=r, column=c, value=head)
            cell.font, cell.fill, cell.border = bold, fill, box
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            fit(c, max(head.split(), key=len) if len(head) > 16 else head)
            widths[c] = max(widths.get(c, 0), min(len(head) // 2 + 1, 24))     # a long heading wraps on 2 lines
        ws.row_dimensions[r].height = 32
        head_row = r
        if not t["rows"]:
            r += 1
            ws.cell(row=r, column=1, value=t.get("empty", "No records.")).font = Font(name="Arial", italic=True,
                                                                                 color="777777")
        for row in t["rows"]:
            r += 1
            tot = is_total(t, row)
            for c, (key, _, kind, _) in enumerate(cols, 1):
                v = row.get(key)
                if kind == "auto":
                    kind = row.get("_kind", "text")
                cell = ws.cell(row=r, column=c, value=None if v == "" else v)
                cell.font = bold if tot else norm
                cell.border = box
                if tot:
                    cell.fill = fill
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    if kind == "qty" and abs(v * 8 - round(v * 8)) < 1e-6 and v != int(v):
                        cell.number_format = "# ?/?"
                    elif kind in UNIT_KINDS and row.get("_unit"):
                        cell.number_format = UNIT_NUMFMT.get(row["_unit"], UNIT_NUMFMT["KG"])
                    elif kind in NUMFMT:
                        cell.number_format = NUMFMT[kind]
                    text = f"{v:,.2f}"
                else:
                    text = "" if v is None else str(v)
                fit(c, text)
        return r, head_row

    r += 1
    r, head_row = table(res, r)
    first_table_end = r

    summary = list(res.get("summary") or [])
    if summary:
        r += 2
        ws.cell(row=r, column=1, value="Summary").font = Font(name="Arial", size=12, bold=True)
        for label, value, kind in summary:
            r += 1
            a = ws.cell(row=r, column=1, value=label)
            b = ws.cell(row=r, column=2, value=value)
            a.font = b.font = bold
            a.border = b.border = box
            if isinstance(value, (int, float)) and kind in NUMFMT:
                b.number_format = NUMFMT[kind]
            fit(1, str(label))
            fit(2, f"{value:,.2f}" if isinstance(value, (int, float)) else str(value))

    for heading, sub in res.get("tables") or []:
        r += 1
        r, _ = table(sub, r, heading)
        for label, value, kind in sub.get("summary") or []:
            r += 1
            a = ws.cell(row=r, column=1, value=label)
            b = ws.cell(row=r, column=2, value=value)
            a.font = b.font = bold
            if isinstance(value, (int, float)) and kind in NUMFMT:
                b.number_format = NUMFMT[kind]

    for col, w in widths.items():
        ws.column_dimensions[get_column_letter(col)].width = min(max(w + 3, 10), 60)
    if res.get("note"):               # wrapped inside the table width, so it never widens the printed page
        r += 2
        last = max(len(res["columns"]), 2)
        cell = ws.cell(row=r, column=1, value=res["note"])
        cell.font = small
        cell.alignment = Alignment(wrap_text=True, vertical="top")
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=last)
        span = sum(ws.column_dimensions[get_column_letter(c)].width or 10 for c in range(1, last + 1))
        ws.row_dimensions[r].height = 13 * (len(res["note"]) // max(int(span * 1.1), 20) + 1)
    if res["rows"]:
        ws.freeze_panes = ws.cell(row=head_row + 1, column=1)
    ws.sheet_view.showGridLines = False
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    return first_table_end


def sheet_title(name):
    return "".join(ch for ch in name if ch not in '[]:*?/\\')[:31]
