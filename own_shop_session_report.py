"""Own Shop Daily Sales, Profit & Stock Balance Report — one Own Shop, one calendar date or a date range.

Strictly by Shop + Calendar Date (the shop's working days, own_shop_sessions.business_date + own_shop_daily_closures
status). Read-only: closed days use the figures frozen when the day was closed (own_shop_session_lines with
buying_price_at_time / selling_price_at_time); the open day uses the closing stock and prices entered so far.

    Available Stock (kg)  = Opening + Shop Inward − Shop Adjustments        (for that date)
    Sold Qty (kg)         = Available − Closing Physical Stock
    New Stock Balance     = Closing Physical Stock (carried forward as the next day's opening stock)
    Total Sale (Rs.)      = Sold × Selling Price (selling_price_at_time)
    Profit (Rs.)          = Sold × (Selling Price − Buying Price)           (both *_at_time of that date)
"""

import os

import database as db
import own_shops_db as osd

COLUMNS = [("shop", "Shop Name", "text", 105),
           ("date", "Date", "text", 88),
           ("status", "Day Status", "text", 150),
           ("product", "Product Name", "text", 190),
           ("available", "Available Stock", "kg", 150),
           ("sold", "Sold Qty", "kg", 105),
           ("closing", "New Stock Balance", "kg", 175),
           ("unit", "Unit", "text", 55),
           ("price", "Selling Price (Rs.)", "money", 165),
           ("sale", "Total Sale (Rs.)", "money", 125),
           ("profit", "Profit (Rs.)", "money", 105)]


def _r(v, n=2):
    return round(v or 0, n)


def _q(items):
    """[(qty, unit)] → a number when all kg, else '12.500 kg · 30 pkt' (kg and packets never added together)."""
    k = sum(q or 0 for q, u in items if not db.is_packet(u))
    p = sum(q or 0 for q, u in items if db.is_packet(u))
    return _r(k, 3) if abs(p) < 0.0005 else db.fmt_unit_totals(k, p)


def build(shop_id, d1, d2=None) -> dict:
    """{'shop', 'date', 'days', 'rows', 'total', 'summary', 'note'} for one Own Shop over d1..d2 (calendar dates)."""
    d2 = d2 or d1
    db._check_date(d1, "From date")
    db._check_date(d2, "To date")
    if d2 < d1:
        raise db.ValidationError("The To date is before the From date.")
    shop = osd.get_own_shop(shop_id)
    if not shop:
        raise db.ValidationError("That shop is no longer an Own Shop.")
    days = sorted((d for d in osd.get_days(shop_id) if d1 <= d["day"] <= d2), key=lambda d: (d["day"], d["seq"]))
    rows, uncounted = [], 0
    last_closing = {}
    cash_exp = expected = handed = shortage = charged = over = 0.0
    any_open = False
    with db.get_connection() as conn:
        for s in days:
            o = s["id"]
            closed = s["status"] == "Closed"
            any_open |= not closed
            base = {"shop": shop["name"], "date": s["day"], "status": s["day_label"] if closed else "Open"}
            data = osd.get_session_sales(shop_id, o)
            if s["day_status"] == "Holiday":
                kgs = _q([(l["closing"], l.get("unit_type")) for l in data["lines"]])
                rows.append({**base, "product": "— no entries —", "closing": kgs})
                for l in data["lines"]:
                    last_closing[l["product"]] = (l["closing"] or 0, l.get("unit_type"))
            else:
                for l in data["lines"]:
                    counted = l["closing"] is not None
                    if not counted:
                        uncounted += 1
                    sold = _r(l["sold"], 3) if counted else None
                    price, buy = _r(l["price"]), _r(l["buying_price"])
                    u = db.norm_unit(l.get("unit_type"))
                    rows.append({**base, "product": l["product"], "_unit": u, "unit": db.price_unit(u),
                                 "available": _r(l["available"], 3), "sold": sold,
                                 "closing": _r(l["closing"], 3) if counted else None, "price": price,
                                 "sale": _r(sold * price) if counted else None,
                                 "profit": _r(sold * (price - buy)) if counted else None})
                    if counted:
                        last_closing[l["product"]] = (l["closing"], u)
            cash_exp += conn.execute("""SELECT COALESCE(SUM(amount), 0) FROM own_shop_expenses
                                        WHERE own_shop_session_id = ? AND paid_from = 'CASH'""", (o,)).fetchone()[0]
            x = conn.execute("SELECT * FROM shop_cash_shortages WHERE own_shop_session_id = ?", (o,)).fetchone()
            if closed:
                expected += s["expected_cash"] or 0
                handed += s["counted_cash"] or 0
                shortage += (x["shortage"] if x else (s["cash_shortage"] or 0))
                charged += (x["deduct_amount"] if x and x["charged"] else 0)
                over += s["cash_variance"] if (s["cash_variance"] or 0) > 0.004 else 0
            else:
                f = osd.get_session_finance(o)
                expected += f["cash"] - f["cash_exp"]
    done = [r for r in rows if r.get("sold") is not None]
    total = {"shop": "TOTAL", "sold": _q([(r["sold"], r.get("_unit")) for r in done]),
             "closing": _q(list(last_closing.values())),
             "sale": _r(sum(r["sale"] for r in done)), "profit": _r(sum(r["profit"] for r in done)), "_total": True}
    cash_exp, expected, handed = _r(cash_exp), _r(expected), _r(handed)
    shortage, charged, over = _r(shortage), _r(charged), _r(over)
    net = _r(total["profit"] - cash_exp)
    n_closed = sum(1 for s in days if s["status"] == "Closed")
    cash_detail = f"Expected Cash: Rs. {expected:,.2f}" + (
        f"  (difference {handed - expected:+,.2f})" if n_closed and not any_open else
        "  (the open day is not handed over yet)" if any_open else "")
    if shortage > 0.004:
        short_detail = (f"Charged to Shopkeeper Salary: Rs. {charged:,.2f}" if charged
                        else "Not charged to salary (waived)")
    elif over:
        short_detail = f"No shortage — cash over by Rs. {over:,.2f}"
    else:
        short_detail = "No shortage" if n_closed else "Worked out when the day is closed"
    summary = [("Total Sales (Rs.)", total["sale"], f"{len(days)} day(s) · "
                f"{sum(1 for r in done if r['sold'] > 0.0005)} product line(s) sold"),
               ("Shop Expenses (Rs.)", cash_exp, "Cash expenses paid from the shop drawer" if cash_exp
                else "No cash expenses"),
               ("Net Profit (Rs.)", net, "Total Gross Product Profit − Shop Expenses"),
               ("Cash Handed Over (Rs.)", handed if n_closed else None, cash_detail),
               ("Cash Shortage (Rs.)", shortage, short_detail)]
    notes = []
    if not days:
        notes.append(f"{shop['name']} has no working day between {d1} and {d2}.")
    if any_open:
        notes.append("The open day uses the closing stock and prices entered so far.")
        if uncounted:
            notes.append(f"{uncounted} product line(s) have no Closing Physical Stock yet, so they are not in the "
                         "totals.")
    if d1 != d2:
        notes.append("TOTAL New Stock Balance = the stock left at the end of the last day shown.")
    return {"shop": shop["name"], "date": d1 if d1 == d2 else f"{d1} to {d2}", "days": len(days),
            "status": days[0]["day_label"] if len(days) == 1 else f"{len(days)} days", "rows": rows,
            "total": total, "summary": summary, "note": " ".join(notes)}


def export_xlsx(path, rep):
    """One worksheet, 'Daily_Report': header, product table, TOTAL row, 5-line summary box."""
    import reports as xl
    xl._require()
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter

    W, M = "0.00", "#,##0.00"
    wb = Workbook()
    ws = wb.active
    ws.title = "Daily_Report"
    bold = Font(name="Arial", bold=True)
    norm = Font(name="Arial")
    thin = Side(style="thin", color="999999")
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    company = db.get_settings().get("company_name") or "Dinith Farm"

    ws["A1"] = f"{company} — Own Shop Daily Sales, Profit & Stock Balance Report"
    ws["A1"].font = Font(name="Arial", size=14, bold=True)
    for i, (label, value) in enumerate((("Shop Name", rep["shop"]), ("Date", rep["date"]),
                                        ("Day Status", rep["status"])), 2):
        ws.cell(row=i, column=1, value=label).font = bold
        ws.cell(row=i, column=2, value=value).font = norm

    hr = 6
    fill = PatternFill("solid", start_color="D9E2EC")
    for c, (_, head, _, _) in enumerate(COLUMNS, 1):
        cell = ws.cell(row=hr, column=c, value=head)
        cell.font, cell.fill, cell.border = bold, fill, box
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    r = hr
    for row in rep["rows"] + [rep["total"]]:
        r += 1
        is_total = row.get("_total")
        for c, (key, _, kind, _) in enumerate(COLUMNS, 1):
            v = row.get(key)
            cell = ws.cell(row=r, column=c, value=v)
            cell.font = bold if is_total else norm
            cell.border = box
            if kind == "kg" and row.get("_unit"):        # 15.500 kg / 50 pkt, still a number in Excel
                cell.number_format = ('#,##0 "pkt"' if db.is_packet(row["_unit"]) else '#,##0.000 "kg"')
            elif kind == "kg":
                cell.number_format = W
            elif kind == "money":
                cell.number_format = M
            if is_total:
                cell.fill = fill

    r += 2
    ws.cell(row=r, column=1, value="Financial Summary").font = Font(name="Arial", size=12, bold=True)
    for label, value, detail in rep["summary"]:
        r += 1
        a = ws.cell(row=r, column=1, value=label)
        b = ws.cell(row=r, column=2, value=value)
        c = ws.cell(row=r, column=3, value=detail)
        a.font, b.font, c.font = bold, bold, Font(name="Arial", size=9, color="555555")
        b.number_format = M
        ws.merge_cells(start_row=r, start_column=3, end_row=r, end_column=len(COLUMNS))
        for col in range(1, len(COLUMNS) + 1):
            ws.cell(row=r, column=col).border = box

    # auto-fit: widest value per column (header rows 1–4, merged summary details and the note excluded)
    widths = {}
    for row in ws.iter_rows(min_row=hr):
        for cell in row:
            if cell.value is None or type(cell).__name__ == "MergedCell" or \
                    (cell.column >= 3 and cell.row > hr + len(rep["rows"]) + 1):
                continue
            v = cell.value
            text = f"{v:,.2f}" if isinstance(v, (int, float)) else str(v)
            longest = max(len(t) for t in text.split("\n"))
            if cell.row == hr:
                longest = min(longest, 16)          # headers wrap
            widths[cell.column] = max(widths.get(cell.column, 0), longest)
    for i in range(1, 4):
        widths[2] = max(widths.get(2, 0), len(str(ws.cell(row=i, column=2).value or "")))
    for col, w in widths.items():
        ws.column_dimensions[get_column_letter(col)].width = min(max(w + 3, 10), 60)
    ws.row_dimensions[hr].height = 32
    if rep.get("note"):              # wrapped inside the table width, so it never widens the printed page
        nr = r + 2
        cell = ws.cell(row=nr, column=1, value=rep["note"])
        cell.font = Font(name="Arial", size=9, italic=True, color="555555")
        cell.alignment = Alignment(wrap_text=True, vertical="top")
        ws.merge_cells(start_row=nr, start_column=1, end_row=nr, end_column=len(COLUMNS))
        span = sum(ws.column_dimensions[get_column_letter(c)].width or 10 for c in range(1, len(COLUMNS) + 1))
        ws.row_dimensions[nr].height = 13 * (len(rep["note"]) // max(int(span * 1.1), 20) + 1)
    ws.freeze_panes = ws.cell(row=hr + 1, column=1)
    ws.page_setup.orientation = "landscape"          # prints on one page width
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    try:
        wb.save(path)
    except PermissionError:
        raise xl.ReportError(f"Can't save {os.path.basename(path)} — is it open in Excel? Close it and try again.")
    return path


def default_name(rep):
    clean = lambda t: "".join(ch if ch.isalnum() or ch == "-" else "_" for ch in t).strip("_")
    return f"Daily_Report_{clean(rep['shop'])}_{clean(rep['date'])}.xlsx"
