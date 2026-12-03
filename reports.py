"""Excel reports (Session report written at Session End, and the monthly Month-End report).

Saved in  Reports/<YYYY-MM>/  next to main.py.
Requires:  pip install openpyxl
"""

import os
from calendar import monthrange
from datetime import datetime

import database as db

from app_paths import REPORT_DIR  # noqa: E402

OPENPYXL_OK = False


def _load():
    """Import openpyxl into this module (again after an in-app install)."""
    global OPENPYXL_OK, Workbook, Font, PatternFill, Alignment, Border, Side, get_column_letter
    import importlib
    importlib.invalidate_caches()
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter
    OPENPYXL_OK = True


try:
    _load()
except ImportError:  # handled in the UI, which offers to install it
    pass

MONEY = '#,##0.00;[Red]-#,##0.00;"-"'
KG = '#,##0.000;[Red]-#,##0.000;"-"'
INT = '#,##0;[Red]-#,##0;"-"'
REASON = {"DAMAGED": "Damaged", "EXPIRED": "Expired", "COUNT": "Count correction"}


class ReportError(Exception):
    pass


class MissingPackage(ReportError):
    """A Python package needed for this feature isn't installed."""
    def __init__(self, message, package):
        super().__init__(message)
        self.package = package


def _require():
    if not OPENPYXL_OK:
        try:
            _load()
            return
        except ImportError:
            pass
        raise MissingPackage("Excel reports need the 'openpyxl' package.\n\n"
                          "Open a terminal in the Dinith Farm folder and run:\n"
                          "    python -m pip install -r requirements.txt", "openpyxl")


def month_folder(month):
    path = os.path.join(REPORT_DIR, month)
    os.makedirs(path, exist_ok=True)
    return path


# --------------------------------------------------------------------------- #
# sheet helpers
# --------------------------------------------------------------------------- #
def _styles():
    thin = Side(style="thin", color="BFBFBF")
    return {
        "title": Font(name="Arial", size=14, bold=True, color="B3261E"),
        "sub": Font(name="Arial", size=9, italic=True, color="666666"),
        "head": Font(name="Arial", size=10, bold=True, color="FFFFFF"),
        "head_fill": PatternFill("solid", start_color="B3261E"),
        "body": Font(name="Arial", size=10),
        "bold": Font(name="Arial", size=10, bold=True),
        "total_fill": PatternFill("solid", start_color="F1E4E3"),
        "border": Border(bottom=thin),
        "top": Border(top=Side(style="thin", color="000000")),
    }


PKT = '#,##0 "pkt";[Red]-#,##0 "pkt";"-"'
KG_U = '#,##0.000 "kg";[Red]-#,##0.000 "kg";"-"'


def _row_units(rows):
    """Each row's unit (its saved unit_type_at_time, else the registry unit of its product_id); None = no product."""
    um = None
    out = []
    for r in rows:
        u = r.get("unit_type_at_time") if isinstance(r, dict) else None
        if not u and isinstance(r, dict) and r.get("product_id"):
            if um is None:
                um = db.get_unit_map()
            u = um.get(r["product_id"])
        out.append(db.norm_unit(u) if u else None)
    return out


def _table(ws, title, subtitle, columns, rows, totals=None):
    """columns: [(header, key_or_fn, width, number_format or None)]
    totals: keys or header names to SUM in a totals row (formulas, so Excel recalculates)."""
    st = _styles()
    ws["A1"] = title
    ws["A1"].font = st["title"]
    ws["A2"] = subtitle
    ws["A2"].font = st["sub"]
    hr = 4
    for c, (head, _, width, _) in enumerate(columns, 1):
        cell = ws.cell(row=hr, column=c, value=head)
        cell.font, cell.fill = st["head"], st["head_fill"]
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(c)].width = width
    ws.row_dimensions[hr].height = 28
    units = _row_units(rows)
    for r, row in enumerate(rows, hr + 1):
        for c, (_, key, _, fmt) in enumerate(columns, 1):
            val = key(row) if callable(key) else row.get(key)
            cell = ws.cell(row=r, column=c, value=val)
            cell.font = st["body"]
            if fmt == KG and units[r - hr - 1]:          # product rows: 15.500 kg / 50 pkt (still numbers)
                cell.number_format = PKT if db.is_packet(units[r - hr - 1]) else KG_U
            elif fmt:
                cell.number_format = fmt
    last = hr + len(rows)
    has_pkt = any(db.is_packet(u) for u in units)
    if totals and rows:
        tr = last + 1
        ws.cell(row=tr, column=1, value="TOTAL").font = st["bold"]
        for c, (head, key, _, fmt) in enumerate(columns, 1):
            cell = ws.cell(row=tr, column=c)
            cell.fill, cell.border = st["total_fill"], st["top"]
            if key in totals or head in totals:
                col = get_column_letter(c)
                cell.font = st["bold"]
                if fmt == KG and has_pkt:                 # never one mixed kg + packets total
                    vals = [((key(x) if callable(key) else x.get(key)) or 0, units[i]) for i, x in enumerate(rows)]
                    cell.value = db.fmt_unit_totals(sum(v for v, u in vals if not db.is_packet(u)),
                                                    sum(v for v, u in vals if db.is_packet(u)))
                    cell.alignment = Alignment(horizontal="right")
                    continue
                cell.value = f"=SUM({col}{hr + 1}:{col}{last})"
                cell.number_format = fmt or MONEY
    if not rows:
        ws.cell(row=hr + 1, column=1, value="(nothing for this period)").font = st["sub"]
    ws.freeze_panes = ws.cell(row=hr + 1, column=1)
    if rows:
        ws.auto_filter.ref = f"A{hr}:{get_column_letter(len(columns))}{last}"
    ws.sheet_view.showGridLines = False
    return last


def _summary(ws, title, subtitle, pairs):
    """Key/value summary block. pairs: [(label, value, fmt)] ; label None = blank row."""
    st = _styles()
    ws["A1"] = title
    ws["A1"].font = st["title"]
    ws["A2"] = subtitle
    ws["A2"].font = st["sub"]
    ws.column_dimensions["A"].width = 38
    ws.column_dimensions["B"].width = 20
    r = 4
    for label, value, fmt in pairs:
        if label is None:
            r += 1
            continue
        a = ws.cell(row=r, column=1, value=label)
        b = ws.cell(row=r, column=2, value=value)
        a.font = st["bold"] if fmt == "head" else st["body"]
        if fmt == "head":
            a.font = Font(name="Arial", size=11, bold=True, color="B3261E")
        elif fmt:
            b.number_format = fmt
            b.font = st["body"]
        a.border = b.border = st["border"]
        r += 1
    ws.sheet_view.showGridLines = False


# shared sheet definitions ---------------------------------------------------- #
def _bills_sheet(ws, rows, title, sub):
    _table(ws, title, sub, [
        ("Date", "order_date", 12, None), ("Bill No.", "bill_no", 13, None), ("Shop Code", "shop_code", 11, None),
        ("Shop", "shop", 28, None), ("Route", "route", 16, None), ("Status", lambda r: r["status"].title(), 11, None),
        ("Gross (Rs.)", "gross_total", 14, MONEY), ("Item Disc. (Rs.)", "discount_total", 14, MONEY),
        ("Bill Disc. (Rs.)", lambda r: r.get("overall_bill_discount") or 0, 14, MONEY),
        ("Final Net (Rs.)", lambda r: 0 if r["status"] == "CANCELLED" else r["net_total"], 15, MONEY),
        ("Returns (Rs.)", "returns", 14, MONEY),
        ("Net Sale (Rs.)", lambda r: 0 if r["status"] == "CANCELLED" else round(r["net_total"] - r["returns"], 2),
         15, MONEY)],
        rows, totals=["gross_total", "discount_total", "Bill Disc. (Rs.)", "returns", "Final Net (Rs.)",
                      "Net Sale (Rs.)"])


def _items_sheet(ws, rows, title, sub):
    _table(ws, title, sub, [
        ("Date", "order_date", 12, None), ("Bill No.", "bill_no", 13, None), ("Shop", "shop", 26, None),
        ("Route", "route", 15, None), ("Product ID", "product_id", 11, None), ("Product", "product", 24, None),
        ("Qty", "quantity_kg", 11, KG), ("Price", "unit_price", 11, MONEY),
        ("Item Disc.", "discount_amount", 11, MONEY), ("Bill Disc. Share", "bill_disc_share", 13, MONEY),
        ("Line Net", "line_total", 13, MONEY),
        ("Returned", "ret_kg", 12, KG), ("Return Value", "ret_value", 13, MONEY)],
        rows, totals=["quantity_kg", "discount_amount", "bill_disc_share", "line_total", "ret_kg", "ret_value"])


def _product_summary(ws, items, title, sub):
    prod = {}
    for i in items:
        p = prod.setdefault(i["product_id"], {"product_id": i["product_id"], "product": i["product"],
                                              "category": i["category"], "sold": 0.0, "ret": 0.0,
                                              "value": 0.0, "ret_value": 0.0})
        p["sold"] += i["quantity_kg"]
        p["ret"] += i["ret_kg"]
        p["value"] += i["line_total"]
        p["ret_value"] += i["ret_value"]
    rows = sorted(prod.values(), key=lambda x: x["product_id"])
    _table(ws, title, sub, [
        ("Product ID", "product_id", 11, None), ("Product", "product", 26, None), ("Category", "category", 14, None),
        ("Billed", "sold", 12, KG), ("Returned", "ret", 12, KG),
        ("Net Qty Sold", lambda r: round(r["sold"] - r["ret"], 3), 12, KG),
        ("Billed (Rs.)", "value", 14, MONEY), ("Returns (Rs.)", "ret_value", 14, MONEY),
        ("Net Sales (Rs.)", lambda r: round(r["value"] - r["ret_value"], 2), 15, MONEY)],
        rows, totals=["sold", "ret", "value", "ret_value", "Net Qty Sold", "Net Sales (Rs.)"])


def _purchases_sheet(ws, rows, title, sub):
    _table(ws, title, sub, [
        ("Date", "invoice_date", 12, None), ("GRN No.", "grn_no", 12, None), ("Supplier", "supplier", 24, None),
        ("Supplier Inv.", "supplier_invoice_no", 13, None), ("Product ID", "product_id", 11, None),
        ("Product", "product", 24, None), ("Paid Qty", "quantity_kg", 11, KG),
        ("Free Qty", "free_qty", 10, KG), ("Total Received", "total_qty", 13, KG),
        ("Buying Price (Rs.)", "unit_cost", 13, MONEY),
        ("Total Purchase Cost (Rs.)", "line_total", 16, MONEY)], rows,
        totals=["quantity_kg", "free_qty", "total_qty", "line_total"])


def _adjustments_sheet(ws, rows, title, sub):
    _table(ws, title, sub, [
        ("Date", "adj_date", 12, None), ("Adj. No.", "adj_no", 12, None), ("Product ID", "product_id", 11, None),
        ("Product", "product", 24, None), ("Reason", lambda r: REASON.get(r["reason"], r["reason"]), 16, None),
        ("System", "system_kg", 11, KG), ("Change", "change_kg", 11, KG), ("Cost Rate", "unit_cost", 11, MONEY),
        ("Value (Rs.)", "value", 13, MONEY), ("Note", "note", 30, None)], rows, totals=["change_kg", "value"])


def _stock_sheet(ws, title, sub):
    rows = db.get_stock()
    _table(ws, title, sub, [
        ("Product ID", "product_id", 11, None), ("Product", "name", 26, None), ("Category", "category", 14, None),
        ("Stock", "quantity_kg", 12, KG), ("Cost Rate", "buying_price", 11, MONEY),
        ("Value @ Cost", "cost_value", 14, MONEY), ("Selling Price", "selling_price", 11, MONEY),
        ("Value @ Selling", "sales_value", 15, MONEY), ("Last Received", "last_received", 13, None)],
        rows, totals=["quantity_kg", "cost_value", "sales_value"])


def _ledger_sheet(ws, title, sub):
    rows = db.get_shop_balances()
    _table(ws, title, sub, [
        ("Shop Code", "shop_code", 11, None), ("Shop", "name", 28, None), ("Route", "route", 16, None),
        ("Phone", "phone", 14, None), ("Total Sales (Rs.)", "total_debit", 16, MONEY),
        ("Paid / Credits (Rs.)", "total_credit", 17, MONEY), ("Balance (Rs.)", "balance", 15, MONEY),
        ("Last Entry", "last_entry", 12, None)], rows, totals=["total_debit", "total_credit", "balance"])


# --------------------------------------------------------------------------- #
# Daily report
# --------------------------------------------------------------------------- #
def build_daily_report(day):
    _require()
    st = db.day_end_status(day)
    settings = db.get_settings()
    company = settings["company_name"] or "Dinith Farm"
    now = f"{datetime.now():%Y-%m-%d %H:%M}"
    sub = f"{company} · {day} · generated {now}"
    bills = db.report_bills(day, day)
    items = db.report_sales_items(day, day)

    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    _summary(ws, f"Day-End Report — {day}", sub, [
        ("Sales", None, "head"),
        ("Bills (total)", st["bills"], INT), ("Bills delivered", st["delivered"], INT),
        ("Bills cancelled", st["cancelled"], INT), ("Route reconciliations", st["reconciliations"], INT),
        ("Billed (Rs.)", st["billed"], MONEY), ("Returns", st.get("return_text", st["return_kg"]), None if "return_text" in st else KG),
        ("Returns (Rs.)", st["return_value"], MONEY), ("Net Sales (Rs.)", st["net_sales"], MONEY),
        (None, None, None),
        ("Stock", None, "head"),
        ("Purchases (Rs.)", st["purchases"], MONEY), ("Inward invoices", st["purchase_count"], INT),
        ("Adjustments value @ cost (Rs.)", st["adjustments"], MONEY),
        ("Adjustments", st["adjustment_count"], INT),
        ("Closing stock value @ cost (Rs.)", st["stock_value"], MONEY),
        (None, None, None),
        ("Shops", None, "head"),
        ("Total outstanding (Rs.)", round(sum(b["balance"] for b in db.get_shop_balances()), 2), MONEY),
    ])
    _bills_sheet(wb.create_sheet("Bills"), bills, f"Bills — {day}", sub)
    _items_sheet(wb.create_sheet("Bill Items"), items, f"Bill Items — {day}", sub)
    _product_summary(wb.create_sheet("Sales by Product"), items, f"Sales by Product — {day}", sub)
    _table(wb.create_sheet("Reconciliations"), f"Route Reconciliations — {day}", sub, [
        ("Rec. No.", "rec_no", 12, None), ("Route", "route", 16, None), ("Bills", "bill_count", 8, INT),
        ("Billed (Rs.)", "billed_total", 14, MONEY), ("Returned", "return_kg", 12, KG),
        ("Returns (Rs.)", "return_value", 14, MONEY), ("Net Sales (Rs.)", "net_sales", 15, MONEY),
        ("Return No.", "return_no", 12, None), ("Saved At", "created_at", 18, None), ("Notes", "notes", 28, None)],
        db.report_reconciliations(day, day), totals=["bill_count", "billed_total", "return_kg", "return_value",
                                                     "net_sales"])
    _purchases_sheet(wb.create_sheet("Purchases"), db.report_purchases(day, day), f"Inward Stock — {day}", sub)
    _adjustments_sheet(wb.create_sheet("Adjustments"), db.report_adjustments(day, day),
                       f"Stock Adjustments — {day}", sub)
    _table(wb.create_sheet("Stock Movements"), f"Stock Movements entered on {day}", sub, [
        ("Entered At", "created_at", 18, None), ("Product ID", "product_id", 11, None),
        ("Product", "product", 24, None), ("Type", lambda r: db.MOVEMENT_LABELS.get(r["movement_type"],
                                                                                    r["movement_type"]), 18, None),
        ("Reference", "reference", 13, None), ("Change", "change_kg", 12, KG)],
        db.report_movements(day, day), totals=["change_kg"])
    _stock_sheet(wb.create_sheet("Closing Stock"), f"Closing Stock — {day}", f"{sub} · as at closing time")
    _ledger_sheet(wb.create_sheet("Shop Balances"), f"Shop Balances — {day}", f"{sub} · as at closing time")

    path = os.path.join(month_folder(day[:7]), f"DayEnd_{day}.xlsx")
    try:
        wb.save(path)
    except PermissionError:
        raise ReportError(f"Can't save {os.path.basename(path)} — is it open in Excel? Close it and try again.")
    return path


def _pl_sheet(ws, title, sub, res):
    """A layered Profit & Loss result (finance_reports.profit_layers) as a sheet."""
    st = _styles()
    _table(ws, title, sub, [("Profit & Loss", "line", 62, None), ("Amount (Rs.)", "amount", 18, MONEY),
                            ("% of Net Sales", lambda r: (r["pct"] / 100) if r["pct"] is not None else None, 14,
                             '0.0%;[Red]-0.0%;"-"')], res["rows"])
    for i, r in enumerate(res["rows"], 5):
        if r.get("_subtotal"):
            for c in (1, 2, 3):
                ws.cell(row=i, column=c).font = st["bold"]
                ws.cell(row=i, column=c).fill = st["total_fill"]
    ws.auto_filter.ref = None
    ws.cell(row=len(res["rows"]) + 6, column=1, value=res.get("note", "")).font = st["sub"]


def _expenses_sheet(ws, rows, title, sub):
    import finance_db as fd
    _table(ws, title, sub, [
        ("Date", "expense_date", 12, None), ("Expense No.", "expense_no", 13, None), ("Category", "category", 26, None),
        ("Allocation", lambda r: (f'Session {r["session_no"]}' if r["allocation"] == "SESSION"
                                  else f'Monthly overhead {fd.month_label(r["period_month"])}'), 26, None),
        ("Method", lambda r: fd.METHOD_LABEL.get(r["method"], r["method"]), 13, None),
        ("Amount (Rs.)", "amount", 15, MONEY), ("Notes", "notes", 34, None)],
        sorted(rows, key=lambda r: (r["expense_date"], r["expense_no"])), totals=["amount"])


def _losses_sheets(wb, label, sub, **q):
    """'Unload Shrinkage' and 'SR Shortages' sheets (q: session_id=… or month='YYYY-MM')."""
    sh = db.get_shrinkage(**q)
    so = db.get_sr_shortages(**q)
    _table(wb.create_sheet("Unload Shrinkage"), f"Unload Shrinkage / Loss {label} (at buying price)", sub, [
        ("Date", lambda r: r["created_at"][:10], 12, None), ("Session", "session_no", 10, None),
        ("Unload No.", "unload_no", 12, None), ("Route", "route", 15, None), ("SR", "sr", 15, None),
        ("Product ID", "product_id", 10, None), ("Product", "product", 22, None),
        ("Loaded", "loaded_kg", 12, KG), ("Expected", "expected_kg", 13, KG),
        ("Actual", "actual_kg", 12, KG), ("Shrinkage", "shrink_kg", 13, KG),
        ("Buying Rs./kg", "unit_cost", 13, MONEY), ("Loss (Rs.)", "value", 14, MONEY)],
        sh, totals=["shrink_kg", "value"])
    _table(wb.create_sheet("SR Shortages"), f"SR Shortages {label} (at selling price)", sub, [
        ("No.", "shortage_no", 12, None), ("Date", lambda r: r["created_at"][:10], 12, None),
        ("Session", "session_no", 10, None), ("SR", "sr", 16, None), ("Route", "route", 15, None),
        ("Unload No.", "unload_no", 12, None), ("Product ID", "product_id", 10, None), ("Product", "product", 22, None),
        ("Shortage", "shortage_kg", 13, KG), ("Selling Price", "unit_price", 13, MONEY),
        ("Value (Rs.)", "value", 14, MONEY), ("Status", "status_label", 17, None),
        ("Resolved", "resolved_date", 12, None)],
        sorted(so, key=lambda r: (r["sr"], r["session_id"], r["id"])), totals=["shortage_kg", "value"])


# --------------------------------------------------------------------------- #
# Session report (written when a session is ended)
# --------------------------------------------------------------------------- #
def build_session_report(session_id):
    _require()
    import finance_db as fd
    import finance_reports as fr
    st = db.session_status(session_id)
    if not st:
        raise ReportError("Session not found.")
    ses = st["session"]
    no = ses["session_no"]
    company = db.get_settings()["company_name"] or "Dinith Farm"
    end = ses["ended_at"][:16] if ses["ended_at"] else "still active"
    sub = f"{company} · {no} · {ses['started_at'][:16]} → {end} · generated {datetime.now():%Y-%m-%d %H:%M}"
    bills = db.report_bills(session_id=session_id)
    items = db.report_sales_items(session_id=session_id)
    pl = fr.profit_layers({"session_id": session_id})
    expenses = fd.get_expenses(allocation="SESSION", session_id=session_id)
    span = (st["first_date"] if st["first_date"] == st["last_date"] else
            f'{st["first_date"]} to {st["last_date"]}') if st["first_date"] else "—"

    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    col = fr.session_collections(session_id)
    profit = next((r["amount"] for r in pl["rows"] if r["line"].startswith("3. FINAL SESSION")), 0)
    gp = next((r["amount"] for r in pl["rows"] if r["line"].startswith("1. GROSS")), 0)
    _summary(ws, f"Session Report — {db.session_header(session_id)}", sub, [
        ("Session", None, "head"),
        ("Session No.", no, None), ("Duration", db.session_duration(ses), None),
        ("Started", ses["started_at"][:16], None), ("Ended", end, None),
        ("Status", ses["status"].title(), None), ("Bill dates", span, None),
        (None, None, None),
        ("Sales", None, "head"),
        ("Bills (not cancelled)", st["bills"], INT), ("Bills reconciled / delivered", st["delivered"], INT),
        ("Bills cancelled", st["cancelled"], INT),
        ("Billed (Rs.)", st["billed"], MONEY),
        ("Returns (Rs.) — old shop returns only", st["return_value"], MONEY), ("Net Sales (Rs.)", st["net_sales"], MONEY),
        (None, None, None),
        ("Lorries", None, "head"),
        ("Routes loaded / closed", f'{st["routes"]} / {st["routes_closed"]}', None),
        ("Lorry loads (initial + top-up)", st["loadings"], INT),
        ("Loaded onto lorries", st.get("loaded_text", st["loaded_kg"]), None if "loaded_text" in st else KG),
        ("Unloaded back to warehouse", st.get("unload_text", st["unload_kg"]), None if "unload_text" in st else KG),
        ("Unloaded value @ cost (Rs.)", st["unload_value"], MONEY),
        ("Unload Shrinkage / Loss", st.get("shrink_text", st["shrink_kg"]), None if "shrink_text" in st else KG),
        ("Unload Shrinkage Loss @ buying price (Rs.)", st["shrink_value"], MONEY),
        ("SR Shortages", st.get("shortage_text", st["shortage_kg"]), None if "shortage_text" in st else KG),
        ("SR Shortages @ selling price (Rs.)", st["shortage_value"], MONEY),
        ("  … still to recover from SRs (Rs.)", st["shortage_pending"], MONEY),
        (None, None, None),
        ("Profit", None, "head"),
        ("Product Cost — GRN (Rs.)", next((-r["amount"] for r in pl["rows"] if "Buying Cost" in r["line"]), 0), MONEY),
        ("Gross Product Profit (Rs.)", gp, MONEY),
        ("Session-Only Operating Expenses (Rs.)", st["expenses"], MONEY),
        ("FINAL SESSION NET PROFIT (Rs.)", profit, MONEY),
        ("(monthly overheads & loans are not part of a session)", None, None),
        (None, None, None),
        ("Collections on this session's bills", None, "head"),
        ("Cash Collected (Rs.)", col["cash"], MONEY), ("Cheques Received (Rs.)", col["cheque"], MONEY),
        ("  … of which cheques not yet cleared (Rs.)", col["cheque_pending"], MONEY),
        ("Shop Dues Added (Rs.)", col["due"], MONEY),
        ("Collected against older bills during the session (Rs.)", round(col["old_cash"] + col["old_cheque"], 2), MONEY),
        (None, None, None),
        ("Finance", None, "head"),
        ("All receipts recorded in this session (Rs.)", st["collected"], MONEY),
        ("Reconciled bills not yet settled", st["unsettled_count"], INT),
        ("  … their value (Rs.)", st["unsettled_value"], MONEY),
        (None, None, None),
        ("Stock", None, "head"),
        ("Purchases (Rs.)", st["purchases"], MONEY), ("Inward invoices", st["purchase_count"], INT),
        ("Adjustments value @ cost (Rs.)", st["adjustments"], MONEY),
        ("Stock value @ cost now (Rs.)", st["stock_value"], MONEY),
    ])
    _pl_sheet(wb.create_sheet("Profit & Loss"), f"Session Profit & Loss — {db.session_header(session_id)}", sub, pl)
    _bills_sheet(wb.create_sheet("Bills"), bills, f"Bills — {no}", sub)
    _items_sheet(wb.create_sheet("Bill Items"), items, f"Bill Items — {no}", sub)
    _product_summary(wb.create_sheet("Sales by Product"), items, f"Sales by Product — {no}", sub)
    _expenses_sheet(wb.create_sheet("Session Expenses"), expenses, f"Current Session Expenses — {no}", sub)
    loads = list(reversed(db.get_lorry_loads(session_id)))
    for l in loads:
        l["kind"] = {"INITIAL": "Initial", "TOPUP": "Top-Up", "MIGRATED": "Automatic"}[l["load_type"]]
    _table(wb.create_sheet("Lorry Loading"), f"Lorry Loading (Warehouse → Lorry) — {no}", sub, [
        ("Load No.", "load_no", 13, None), ("Type", "kind", 10, None), ("Date", "load_date", 12, None),
        ("Route", "route", 16, None), ("SR", "sr", 16, None), ("Quantity", lambda r: db.fmt_unit_totals(r["total_kg"] - (r.get("total_pkt") or 0), r.get("total_pkt") or 0),
         16, None),
        ("Value @ cost (Rs.)", "total_value", 16, MONEY), ("Saved At", "created_at", 18, None),
        ("Notes", "notes", 34, None)], loads, totals=["total_value"])
    trips = db.get_route_trips(session_id)
    unload_rows = []
    for t in trips:
        items = db.get_unload_items(t["id"]) if t["status"] == "CLOSED" else [
            {"product_id": r["product_id"], "product": r["product"], "loaded_kg": r["loaded"], "sold_kg": r["sold"],
             "expected_kg": r["remaining"], "unload_kg": None}
            for r in db.lorry_stock(t["route_id"], session_id=session_id)]
        for it in items:
            unload_rows.append({"route": t["route"], "unload_no": t["unload_no"] or "(still out)", **it})
    _table(wb.create_sheet("Route Unloads"), f"Route Unload & Close — {no}", sub, [
        ("Route", "route", 16, None), ("Unload No.", "unload_no", 13, None), ("Product ID", "product_id", 11, None),
        ("Product", "product", 24, None), ("Total Loaded", "loaded_kg", 16, KG),
        ("Sold to Shops", "sold_kg", 16, KG),
        ("Expected Unload", lambda r: r.get("expected_kg") if r.get("expected_kg") is not None
         else r["unload_kg"], 18, KG),
        ("Actual Unload", "unload_kg", 17, KG), ("Shrinkage", "shrink_kg", 14, KG),
        ("SR Shortage", "shortage_kg", 15, KG)],
        unload_rows, totals=["loaded_kg", "sold_kg", "unload_kg", "shrink_kg", "shortage_kg"])
    _losses_sheets(wb, f"— {no}", sub, session_id=session_id)
    _purchases_sheet(wb.create_sheet("Purchases"), db.report_purchases(session_id=session_id),
                     f"Inward Stock — {no}", sub)
    _adjustments_sheet(wb.create_sheet("Adjustments"), db.report_adjustments(session_id=session_id),
                       f"Stock Adjustments — {no}", sub)
    _table(wb.create_sheet("Stock Movements"), f"Stock Movements during {no}", sub, [
        ("Entered At", "created_at", 18, None), ("Product ID", "product_id", 11, None),
        ("Product", "product", 24, None), ("Type", lambda r: db.MOVEMENT_LABELS.get(r["movement_type"],
                                                                                    r["movement_type"]), 18, None),
        ("Reference", "reference", 13, None), ("Change", "change_kg", 12, KG)],
        db.report_movements(session_id=session_id), totals=["change_kg"])
    _stock_sheet(wb.create_sheet("Closing Stock"), f"Stock — {no}", f"{sub} · as at report time")
    _ledger_sheet(wb.create_sheet("Shop Balances"), f"Shop Balances — {no}", f"{sub} · as at report time")

    month = (ses["ended_at"] or datetime.now().strftime("%Y-%m-%d"))[:7]
    path = os.path.join(month_folder(month), f"Session_{no}.xlsx")
    try:
        wb.save(path)
    except PermissionError:
        raise ReportError(f"Can't save {os.path.basename(path)} — is it open in Excel? Close it and try again.")
    return path


# --------------------------------------------------------------------------- #
# Monthly report
# --------------------------------------------------------------------------- #
def _cc_net(d1, d2):
    """Net value of Count Corrections (physical stocktake) in the period — reported apart from write-offs."""
    with db.get_connection() as conn:
        return round(conn.execute("SELECT COALESCE(SUM(net_value), 0) FROM count_corrections "
                                  "WHERE cc_date BETWEEN ? AND ?", (d1, d2)).fetchone()[0], 2)


def build_monthly_report(month):
    _require()
    y, m = map(int, month.split("-"))
    d1, d2 = f"{month}-01", f"{month}-{monthrange(y, m)[1]:02d}"
    company = db.get_settings()["company_name"] or "Dinith Farm"
    sub = f"{company} · {month} · generated {datetime.now():%Y-%m-%d %H:%M}"
    bills = db.report_bills(d1, d2)
    items = db.report_sales_items(d1, d2)
    purchases = db.report_purchases(d1, d2)
    adjs = db.report_adjustments(d1, d2)
    import finance_db as fd
    import finance_reports as fr
    sessions = db.sessions_in_month(month)
    pl = fr.profit_layers({"date_from": d1, "date_to": d2})
    ses_exp = fd.get_expenses(d1, d2, allocation="SESSION")
    overheads = fd.get_expenses(months=[month])
    lt = db.loss_totals(month=month)

    # per-day rows
    days = {}
    for b in bills:
        d = days.setdefault(b["order_date"], {"date": b["order_date"], "bills": 0, "billed": 0.0, "returns": 0.0,
                                              "purchases": 0.0, "adjust": 0.0})
        if b["status"] != "CANCELLED":
            d["bills"] += 1
            d["billed"] += b["net_total"]
            d["returns"] += b["returns"]
    for p in purchases:
        days.setdefault(p["invoice_date"], {"date": p["invoice_date"], "bills": 0, "billed": 0.0, "returns": 0.0,
                                            "purchases": 0.0, "adjust": 0.0})["purchases"] += p["line_total"]
    for a in adjs:
        days.setdefault(a["adj_date"], {"date": a["adj_date"], "bills": 0, "billed": 0.0, "returns": 0.0,
                                        "purchases": 0.0, "adjust": 0.0})["adjust"] += a["value"]
    day_rows = [days[k] for k in sorted(days)]
    final = next((r["amount"] for r in pl["rows"] if r["line"].startswith("4. FINAL")), 0)
    after_exp = next((r["amount"] for r in pl["rows"] if r["line"].startswith("3. NET")), 0)

    billed = sum(r["billed"] for r in day_rows)
    returns = sum(r["returns"] for r in day_rows)
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    _summary(ws, f"Month-End Report — {month}", sub, [
        ("Sales", None, "head"),
        ("Bills (not cancelled)", sum(r["bills"] for r in day_rows), INT),
        ("Billed (Rs.)", round(billed, 2), MONEY), ("Returns (Rs.)", round(returns, 2), MONEY),
        ("Net Sales (Rs.)", round(billed - returns, 2), MONEY),
        (None, None, None),
        ("Stock", None, "head"),
        ("Purchases (Rs.)", round(sum(p["line_total"] for p in purchases), 2), MONEY),
        ("Damaged (Rs. @ cost)", round(sum(a["value"] for a in adjs if a["reason"] == "DAMAGED"), 2), MONEY),
        ("Expired (Rs. @ cost)", round(sum(a["value"] for a in adjs if a["reason"] == "EXPIRED"), 2), MONEY),
        ("Count Corrections — stocktake, separate (net Rs. @ cost)", _cc_net(d1, d2), MONEY),
        (None, None, None),
        ("Expenses & Profit", None, "head"),
        ("Current Session Expenses (Rs.)", round(sum(e["amount"] for e in ses_exp), 2), MONEY),
        (f"Monthly Overheads {fd.month_label(month)} (Rs.)", round(sum(e["amount"] for e in overheads), 2), MONEY),
        ("Net Profit after all Expenses (Rs.)", after_exp, MONEY),
        ("FINAL NET PROFIT after Loan Installments (Rs.)", final, MONEY),
        (None, None, None),
        ("Unload Shrinkage & SR Shortages", None, "head"),
        ("Unload Shrinkage / Loss", lt.get("shrink_text", lt["shrink_kg"]), None if "shrink_text" in lt else KG),
        ("Unload Shrinkage Loss @ buying price (Rs.)", lt["shrink_value"], MONEY),
        ("SR Shortages", lt.get("shortage_text", lt["shortage_kg"]), None if "shortage_text" in lt else KG),
        ("SR Shortages @ selling price (Rs.)", lt["shortage_value"], MONEY),
        ("  … still to recover from SRs (Rs.)", lt["shortage_pending"], MONEY),
        (None, None, None),
        ("Sessions", None, "head"),
        ("Sessions in this month", len(sessions), INT),
        ("Still active", sum(1 for x in sessions if x["status"] == "ACTIVE"), INT),
    ])
    _pl_sheet(wb.create_sheet("Profit & Loss"), f"Profit & Loss — {fd.month_label(month)}", sub, pl)
    for x in sessions:
        x["end"] = x["ended_at"][:16] if x["ended_at"] else "ACTIVE"
        x["start"] = x["started_at"][:16]
        x["ses_exp"] = round(sum(e["amount"] for e in fd.get_expenses(allocation="SESSION", session_id=x["id"])), 2)
        x["profit"] = next((r["amount"] for r in fr.profit_layers({"session_id": x["id"]})["rows"]
                            if r["line"].startswith("3. FINAL SESSION")), 0)
        live = db.session_status(x["id"])
        x["n_bills"], x["n_net"] = live["bills"], live["net_sales"]
    _table(wb.create_sheet("Sessions"), f"Sessions — {fd.month_label(month)}", sub, [
        ("Session", "session_no", 11, None), ("Started", "start", 17, None), ("Ended", "end", 17, None),
        ("Bills", "n_bills", 8, INT), ("Net Sales (Rs.)", "n_net", 15, MONEY),
        ("Session Expenses (Rs.)", "ses_exp", 17, MONEY), ("Session Net Profit (Rs.)", "profit", 18, MONEY),
        ("Report", lambda r: os.path.basename(r["report_path"]) if r["report_path"] else "", 24, None)],
        sessions, totals=["n_bills", "n_net", "ses_exp", "profit"])
    _expenses_sheet(wb.create_sheet("Expenses"), ses_exp + overheads,
                    f"Expenses — {fd.month_label(month)} (session expenses + monthly overheads)", sub)
    _losses_sheets(wb, f"— {fd.month_label(month)}", sub, month=month)
    _table(wb.create_sheet("Daily Summary"), f"Daily Summary — {month}", sub, [
        ("Date", "date", 12, None), ("Bills", "bills", 8, INT), ("Billed (Rs.)", "billed", 14, MONEY),
        ("Returns (Rs.)", "returns", 14, MONEY), ("Net Sales (Rs.)", lambda r: round(r["billed"] - r["returns"], 2),
                                                  15, MONEY),
        ("Purchases (Rs.)", "purchases", 15, MONEY), ("Adjustments (Rs.)", "adjust", 16, MONEY)], day_rows,
        totals=["bills", "billed", "returns", "Net Sales (Rs.)", "purchases", "adjust"])

    shops = {}
    for b in bills:
        if b["status"] == "CANCELLED":
            continue
        s = shops.setdefault(b["shop_code"], {"shop_code": b["shop_code"], "shop": b["shop"], "route": b["route"],
                                              "bills": 0, "billed": 0.0, "returns": 0.0})
        s["bills"] += 1
        s["billed"] += b["net_total"]
        s["returns"] += b["returns"]
    _table(wb.create_sheet("Sales by Shop"), f"Sales by Shop — {month}", sub, [
        ("Shop Code", "shop_code", 11, None), ("Shop", "shop", 28, None), ("Route", "route", 16, None),
        ("Bills", "bills", 8, INT), ("Billed (Rs.)", "billed", 14, MONEY), ("Returns (Rs.)", "returns", 14, MONEY),
        ("Net Sales (Rs.)", lambda r: round(r["billed"] - r["returns"], 2), 15, MONEY)],
        sorted(shops.values(), key=lambda x: (x["route"].lower(), x["shop"].lower())),
        totals=["bills", "billed", "returns", "Net Sales (Rs.)"])
    _product_summary(wb.create_sheet("Sales by Product"), items, f"Sales by Product — {month}", sub)
    _bills_sheet(wb.create_sheet("Bills"), bills, f"Bills — {month}", sub)
    _purchases_sheet(wb.create_sheet("Purchases"), purchases, f"Inward Stock — {month}", sub)
    _adjustments_sheet(wb.create_sheet("Adjustments"), adjs, f"Stock Adjustments — {month}", sub)
    _stock_sheet(wb.create_sheet("Stock Now"), f"Stock at Month-End — {month}", f"{sub} · as at backup time")
    _ledger_sheet(wb.create_sheet("Shop Balances"), f"Shop Balances — {month}", f"{sub} · as at backup time")

    path = os.path.join(month_folder(month), f"MonthEnd_{month}.xlsx")
    try:
        wb.save(path)
    except PermissionError:
        raise ReportError(f"Can't save {os.path.basename(path)} — is it open in Excel? Close it and try again.")
    return path
