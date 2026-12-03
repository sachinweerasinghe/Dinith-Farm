"""Month-End for the whole business (Main Inventory + every Own Shop) — data layer.

1. precheck(month)       wholesale routes unloaded & closed; every Own Shop's session balanced (no open shop
                         session still holding entries of that month)
2. run_month_end(month)  CLOSES the month: month_closings row (every module refuses new / changed entries dated in a
                         closed month) + month_closing_balances (closing balances carried into the next month).
3. export_month_reports  optional, any time: the month's Excel reports into a folder the user picks.

Calendar controls (Wholesale & Finance only — Farm and Live are not affected):
* active_accounting_month (app_settings, YYYY-MM): the open month. Month-End closes it and moves it to the next
  month that is not closed yet.
* eligibility(month): Month-End opens on the second-to-last calendar day of the month (calendar.monthrange), or
  any time after the month has ended.
* overdue(): the calendar is already in a later month and the active month is still open → the start-up /
  new-session reminder, and lorry_gate() blocks new Lorry Loading until Month-End is done.

Backups are no longer part of Month-End — they are taken any time from Settings › Backup Database Now (backup.py).
"""

import os
import shutil
from calendar import monthrange
from datetime import date

import database as db
from database import ValidationError, get_connection

REQUIRED_TABLES = ("products", "categories", "stock", "stock_movements", "suppliers", "routes", "shops",
                   "sales_orders", "sales_items", "sessions", "app_settings")


def init(conn):
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS month_closings (
            month        TEXT PRIMARY KEY,                       -- YYYY-MM
            closed_at    TEXT NOT NULL DEFAULT (datetime('now','localtime')),
            archive_path TEXT NOT NULL DEFAULT '',
            folder_path  TEXT NOT NULL DEFAULT '',
            notes        TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS month_closing_balances (
            id      INTEGER PRIMARY KEY AUTOINCREMENT,
            month   TEXT NOT NULL,                               -- the month that was closed
            kind    TEXT NOT NULL,     -- MAIN_STOCK / SHOP_STOCK / SHOP_DUE / SUPPLIER_PAYABLE / CHEQUE_IN / CHEQUE_OUT
            owner   TEXT NOT NULL DEFAULT '',                    -- Main Warehouse / Own Shop name / shop / supplier
            ref     TEXT NOT NULL DEFAULT '',                    -- product id / cheque no …
            label   TEXT NOT NULL DEFAULT '',
            qty_kg  REAL NOT NULL DEFAULT 0,
            amount  REAL NOT NULL DEFAULT 0,
            extra   TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS idx_mcb_month ON month_closing_balances(month, kind);
    """)


# --------------------------------------------------------------------------- #
# Active accounting month + the calendar window
# --------------------------------------------------------------------------- #
ACTIVE_KEY = "active_accounting_month"


def month_add(month, n):
    y, m = map(int, month.split("-"))
    m += n
    return f"{y + (m - 1) // 12:04d}-{(m - 1) % 12 + 1:02d}"


def month_label(month):
    d = date.fromisoformat(month + "-01")
    return d.strftime("%B %Y")


def _next_open(conn, month):
    while conn.execute("SELECT 1 FROM month_closings WHERE month = ?", (month,)).fetchone():
        month = month_add(month, 1)
    return month


def active_month(conn=None):
    """The open accounting month (YYYY-MM). First use: the month after the last closed month; if nothing was ever
    closed, the month of the latest bill / lorry load (or this month)."""
    if conn is None:
        with get_connection() as c:
            return active_month(c)
    row = conn.execute("SELECT value FROM app_settings WHERE key = ?", (ACTIVE_KEY,)).fetchone()
    month = row[0] if row and row[0] else None
    if not month:
        last = conn.execute("SELECT MAX(month) FROM month_closings").fetchone()[0]
        if last:
            month = month_add(last, 1)
        else:                       # never closed: the month of the latest wholesale work (bills / lorry loads)
            seen = conn.execute("""SELECT MAX(m) FROM (SELECT MAX(substr(order_date, 1, 7)) AS m FROM sales_orders
                                   UNION ALL SELECT MAX(substr(load_date, 1, 7)) FROM lorry_loads)""").fetchone()[0]
            month = min(seen or "9999-12", date.today().strftime("%Y-%m"))
    month = _next_open(conn, month)                 # never point at a month that is already closed
    if not row or row[0] != month:
        conn.execute("INSERT INTO app_settings (key, value) VALUES (?, ?) "
                     "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (ACTIVE_KEY, month))
    return month


def opens_on(month):
    """The first day Month-End may run for this month: the second-to-last calendar day."""
    y, m = map(int, month.split("-"))
    return date(y, m, monthrange(y, m)[1] - 1)


def eligibility(month, today=None):
    """(True, '') when Month-End may run today for this month, else (False, the warning to show)."""
    today = today or date.today()
    _bounds(month)
    start = opens_on(month)
    if today >= start:
        return True, ""
    return False, (f"Month-End for {month_label(month)} cannot be closed yet. Month-End opens on "
                   f"{start.isoformat()} (last 2 days of the month) or anytime in "
                   f"{date.fromisoformat(month_add(month, 1) + '-01').strftime('%B')}.")


def overdue(today=None):
    """The active month when today's calendar month is already later (Month-End still to do), else None."""
    today = today or date.today()
    act = active_month()
    return act if today.strftime("%Y-%m") > act else None


def lorry_gate(today=None):
    """Lorry Loading is blocked in a new calendar month until the previous month's Month-End is completed."""
    today = today or date.today()
    act = overdue(today)
    if act:
        raise ValidationError(f"Lorry Loading Blocked: You must complete Month-End for {month_label(act)} before "
                              f"loading lorries in {today.strftime('%B %Y')}.")


def reminder_text(today=None):
    today = today or date.today()
    act = overdue(today)
    if not act:
        return None
    return (f"Month-End Required: {month_label(act)} has ended, and Month-End has not been completed yet. Please "
            f"complete Month-End for {month_label(act)} before dispatching lorries for {today.strftime('%B %Y')}.")


# --------------------------------------------------------------------------- #
def _bounds(month):
    try:
        d = date.fromisoformat(month + "-01")
    except (TypeError, ValueError):
        raise ValidationError("Month must be in the format YYYY-MM.", "month")
    return d.isoformat(), f"{month}-{monthrange(d.year, d.month)[1]:02d}"


def is_closed(month):
    with get_connection() as conn:
        r = conn.execute("SELECT * FROM month_closings WHERE month = ?", (month,)).fetchone()
    return dict(r) if r else None


def get_closings():
    with get_connection() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM month_closings ORDER BY month DESC").fetchall()]


def get_balances(month):
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM month_closing_balances WHERE month = ? ORDER BY kind, owner, ref", (month,)).fetchall()]


def safe_name(text):
    out = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in (text or "").strip())
    while "__" in out:
        out = out.replace("__", "_")
    return out.strip("_") or "Shop"


# --------------------------------------------------------------------------- #
# 1. Pre-close validation
# --------------------------------------------------------------------------- #
def precheck(month):
    """[(state, title, detail)] — state True (ok), False (blocks Month-End), None (warning), 'info'."""
    d1, d2 = _bounds(month)
    out = []
    closed = is_closed(month)
    if closed:
        out.append((False, f"{month} is already closed", f"Closed on {closed['closed_at'][:16]}. Entries dated in "
                                                         "this month are locked."))
        return out
    act = active_month()
    if month > act:
        out.append((False, f"Close {month_label(act)} first",
                    f"{month_label(act)} is the open accounting month. Months are closed in order."))
    ok, why = eligibility(month)
    if not ok:
        out.append((False, "Month-End date window", why))
    elif date.today().isoformat() <= d2:
        out.append((None, f"{month} hasn't ended yet",
                    f"After closing, nothing dated {d1} – {d2} can be added or changed — including the rest of "
                    "this month."))
    with get_connection() as conn:
        later = conn.execute("SELECT month FROM month_closings WHERE month > ? ORDER BY month LIMIT 1",
                             (month,)).fetchone()
        earlier = [r[0] for r in conn.execute(
            """SELECT DISTINCT substr(order_date, 1, 7) FROM sales_orders WHERE substr(order_date, 1, 7) < ?
               AND substr(order_date, 1, 7) NOT IN (SELECT month FROM month_closings)""", (month,)).fetchall()]
    if later:
        out.append((None, "A later month is already closed", f"{later[0]} was closed before {month}."))
    if earlier:
        out.append((None, "Earlier months with sales are not closed yet", ", ".join(sorted(earlier))))

    # --- wholesale: every lorry of the active session unloaded & closed
    trips = db.get_open_trips()
    st = db.session_status() if db.get_active_session() else None
    pending = [p for p in (st["pending"] if st else [])]
    if trips or pending:
        lines = [f"• {t['route']}: lorry still out ({t['loaded_kg']:,.3f} kg loaded, not unloaded & closed)"
                 for t in trips]
        lines += [f"• {p['route']}: {p['bills']} bill(s) not unloaded & closed — {p['bill_nos']}" for p in pending
                  if not any(t["route"] == p["route"] for t in trips)]
        out.append((False, "Wholesale routes still open",
                    "Finish Route Unload & Close for:\n" + "\n".join(lines)))
    else:
        out.append((True, "Wholesale routes", "Every route of the active session is unloaded & closed."))
    if st and st["unsettled_routes"]:
        out.append((None, "Bills not yet processed in Finance › Route Sale Settlements",
                    ", ".join(f"{p['route']} ({p['bills']})" for p in st["unsettled_routes"])
                    + " — they stay as shop dues and are carried forward."))

    # --- Own Shops: every shop must have closed all its working days up to the month's last day
    import own_shops_db as osd
    shops = osd.get_own_shops()
    bad = []
    for s in shops:
        ses = s.get("session")
        if ses and ses["day"] <= d2:
            bad.append(f"• {s['name']}: Current Open Working Date is {ses['day']} — close its shop days up to {d2} "
                       "(Close Shop Day; holidays can be closed as Holiday / Zero-Activity Days)")
    if bad:
        out.append((False, "Own Shops still have open days in this month", "\n".join(bad)))
    elif shops:
        out.append((True, "Own Shops", f"All {len(shops)} Own Shop(s) have closed every working day of {month}."))
    else:
        out.append(("info", "Own Shops", "No Own Shops registered."))
    return out


def blocking(checks):
    return [c for c in checks if c[0] is False]


# --------------------------------------------------------------------------- #
# 2. Closing balances carried forward
# --------------------------------------------------------------------------- #
def _collect_balances():
    import finance_db as fd
    import own_shops_db as osd
    rows = []
    for s in db.get_stock():
        if abs(s["quantity_kg"]) > 0.0005:
            rows.append(("MAIN_STOCK", "Main Warehouse", s["product_id"], s["name"], round(s["quantity_kg"], 3),
                         round(s["cost_value"], 2), s["category"]))
    for sh in osd.get_own_shops():
        for r in osd.get_shop_stock(sh["id"]):
            if abs(r["quantity_kg"]) > 0.0005:
                rows.append(("SHOP_STOCK", sh["name"], r["product_id"], r["product"], r["quantity_kg"],
                             r["cost_value"], r["category"]))
    for d in fd.get_shop_dues(owing_only=True):
        rows.append(("SHOP_DUE", d["shop"], d["shop_code"], d["route"], 0, d["due"],
                     f"oldest due {d['oldest_due'] or '—'}; {d['bills']} bill(s)"))
    for p in fd.get_supplier_payables(owing_only=True):
        rows.append(("SUPPLIER_PAYABLE", p["supplier"], "", "", 0, p["due"], f"oldest due {p['oldest_due'] or '—'}"))
    for direction in ("IN", "OUT"):
        for c in fd.get_cheques(direction, "PENDING"):
            rows.append((f"CHEQUE_{direction}", c["party"] or "", c["cheque_no"], c["bank"], 0, c["amount"],
                         f"maturity {c['cheque_date']}"))
    return rows


KIND_LABELS = {"MAIN_STOCK": "Main Warehouse Stock", "SHOP_STOCK": "Own Shop Branch Stock",
               "SHOP_DUE": "Shop Credit Dues (receivable)", "SUPPLIER_PAYABLE": "Supplier Payables",
               "CHEQUE_IN": "Uncleared Cheques Received", "CHEQUE_OUT": "Uncleared Cheques Issued"}


def balance_summary(month):
    """[(label, kg, amount, count)] per kind (+ per Own Shop)."""
    out = {}
    for b in get_balances(month):
        key = KIND_LABELS[b["kind"]] + (f" — {b['owner']}" if b["kind"] == "SHOP_STOCK" else "")
        t = out.setdefault(key, [0.0, 0.0, 0])
        t[0] += b["qty_kg"]
        t[1] += b["amount"]
        t[2] += 1
    return [(k, round(v[0], 3), round(v[1], 2), v[2]) for k, v in out.items()]


def _balances_result(month):
    rows = [dict(b, kind_label=KIND_LABELS.get(b["kind"], b["kind"])) for b in get_balances(month)]
    return {"header": f"Closing balances of {month} — carried forward as the opening balances of the next month",
            "columns": [("kind_label", "Balance", "text", 190), ("owner", "Location / Party", "text", 170),
                        ("ref", "Ref", "text", 90), ("label", "Item / Bank / Route", "text", 170),
                        ("qty_kg", "kg", "kg", 90), ("amount", "Amount (Rs.)", "money", 110),
                        ("extra", "Notes", "text", 200)],
            "rows": rows,
            "summary": [(l, a, "money") for l, _, a, _ in balance_summary(month)]}


# --------------------------------------------------------------------------- #
# 3. Report package
# --------------------------------------------------------------------------- #
def _stock_log_result(d1, d2):
    rows, _ = db.get_stock_log(date_from=d1, date_to=d2)
    for r in rows:
        r["type"] = db.MOVEMENT_LABELS.get(r["movement_type"], r["movement_type"])
        r["at"] = r["created_at"][:16]
    return {"columns": [("at", "Date / Time", "text", 130), ("product_id", "Product ID", "text", 85),
                        ("product", "Product", "text", 160), ("type", "Movement", "text", 170),
                        ("reference", "Reference", "text", 110), ("change_kg", "Change (kg)", "kg", 100)],
            "rows": rows,
            "summary": [("Movements", len(rows), "int"),
                        ("In (kg)", round(sum(r["change_kg"] for r in rows if r["change_kg"] > 0), 3), "kg"),
                        ("Out (kg)", round(-sum(r["change_kg"] for r in rows if r["change_kg"] < 0), 3), "kg")]}


def _shop_sales_result(shop_id, d1, d2):
    import own_shops_db as osd
    rows = list(reversed(osd.get_sales(shop_id, d1, d2)))
    with get_connection() as conn:
        ses = {r[0]: r[1] for r in conn.execute("SELECT id, shop_session_number FROM own_shop_sessions")}
    for r in rows:
        r["session"] = ses.get(r["own_shop_session_id"], "")
        r["type"] = osd.SALE_MODES.get(r["mode"], r["mode"])
        r["state"] = "Cancelled" if r["status"] == "VOID" else "OK"
    ok = [r for r in rows if r["status"] == "OK"]
    return {"columns": [("sale_date", "Date", "date", 90), ("sale_no", "Sale No.", "text", 95),
                        ("session", "Shop Day", "text", 125), ("type", "Type", "text", 115),
                        ("customer", "Customer", "text", 130), ("total_kg", "kg", "kg", 80),
                        ("subtotal", "Gross", "money", 100), ("net_total", "Net", "money", 100),
                        ("cost_total", "Cost of Goods", "money", 100), ("cash", "Cash", "money", 95),
                        ("card", "Card / Bank", "money", 95), ("cheque", "Cheque", "money", 95),
                        ("credit", "Credit", "money", 95), ("state", "Status", "text", 80)],
            "rows": rows,
            "summary": [("Sales", len(ok), "int"), ("kg Sold", round(sum(r["total_kg"] or 0 for r in ok), 3), "kg"),
                        ("Net Sales", round(sum(r["net_total"] for r in ok), 2), "money"),
                        ("Cash", round(sum(r["cash"] for r in ok), 2), "money"),
                        ("Card / Bank", round(sum(r["card"] for r in ok), 2), "money"),
                        ("Cheques", round(sum(r["cheque"] for r in ok), 2), "money"),
                        ("Credit", round(sum(r["credit"] for r in ok), 2), "money")]}


def _shop_counts_result(shop_id, d1, d2):
    with get_connection() as conn:
        rows = [dict(r) for r in conn.execute(
            """SELECT c.count_no, c.count_date, s.shop_session_number AS session, c.is_closing,
                      i.product_id, p.name AS product, i.opening_kg, i.inward_kg, i.sales_kg, i.adj_kg,
                      i.expected_kg, i.actual_kg, i.variance_kg, i.value
               FROM own_shop_counts c JOIN own_shop_count_items i ON i.count_id = c.id
               JOIN products p ON p.product_id = i.product_id
               LEFT JOIN own_shop_sessions s ON s.id = c.own_shop_session_id
               WHERE c.shop_id = ? AND c.count_date BETWEEN ? AND ? ORDER BY c.id, i.id""",
            (shop_id, d1, d2)).fetchall()]
    for r in rows:
        r["kind"] = "Day Close" if r["is_closing"] else "Spot check"
    return {"columns": [("count_date", "Date", "date", 90), ("count_no", "Count No.", "text", 95),
                        ("session", "Shop Day", "text", 125), ("kind", "Type", "text", 90),
                        ("product", "Product", "text", 150), ("opening_kg", "Opening", "kg", 85),
                        ("inward_kg", "+ Inward", "kg", 80), ("sales_kg", "− Sales", "kg", 80),
                        ("adj_kg", "− Adj.", "kg", 75), ("expected_kg", "Expected", "kg", 85),
                        ("actual_kg", "Actual (scale)", "kg", 95), ("variance_kg", "Variance (kg)", "kg", 95),
                        ("value", "Variance (Rs.)", "money", 105)],
            "rows": rows,
            "summary": [("Lines", len(rows), "int"),
                        ("Variance (kg)", round(sum(r["variance_kg"] for r in rows), 3), "kg"),
                        ("Variance (Rs.)", round(sum(r["value"] for r in rows), 2), "money")],
            "note": "A negative variance is retail shrinkage (less on the scale than the software expected)."}


def build_package(month, root):
    """Write every monthly report into the folder tree under root. Returns a list of written files."""
    import reports
    import reports_center as rc
    import finance_reports as fr
    import own_shops_db as osd
    import payroll_db as pdb
    reports._require()
    d1, d2 = _bounds(month)
    period = f"Month {month} ({d1} to {d2})"
    files = []

    def save(folder, name, items):
        path = os.path.join(root, folder, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        rc.export_multi(path, items, period)
        files.append(path)

    f = {"date_from": d1, "date_to": d2}
    # 01 — main wholesale
    w = "01_Main_Wholesale_Reports"
    save(w, "Main_Stock_Summary.xlsx", [("Stock Movement (Opening→Closing)", rc.run("Date-Wise Stock Movement (Stock Log)", f)),
                                        ("Current Live Stock", rc.run("Current Live Stock", {})),
                                        ("Stock Adjustments", rc.run("Stock Adjustments (Damaged/Expired)", f))])
    save(w, "Monthly_Stock_Movement_Log.xlsx", [("Stock Log", _stock_log_result(d1, d2))])
    save(w, "Route_and_SR_Sales.xlsx", [("Route-Wise Sales", rc.run("Route-Wise Sales Report", f)),
                                         ("SR-Wise Sales", rc.run("SR Performance Report", f)),
                                         ("Sales (Net & Returns)", rc.run("Sales Report (Net Sales & Returns)", f)),
                                         ("Bill-Wise", rc.run("Bill-Wise Detailed Report", f))])
    save(w, "Shrinkage_and_SR_Shortages.xlsx", [("Shrinkage & SR Shortages",
                                                 rc.run("Unload Shrinkage & SR Shortages", f))])
    save(w, "Supplier_GRN_Purchases.xlsx", [("Supplier GRN Purchases", rc.run("Supplier Inward Purchase Report", f))])
    save(w, "Count_Correction_Report.xlsx", [("Count Correction Report", rc.run("Count Correction Report", f))])
    try:                                    # the classic Month-End workbook (P&L, sessions, overheads)
        mp = reports.build_monthly_report(month)
        shutil.copy2(mp, os.path.join(root, w, "Monthly_Summary_Report.xlsx"))
        files.append(os.path.join(root, w, "Monthly_Summary_Report.xlsx"))
    except Exception as e:                  # noqa: BLE001 — the package is still useful without it
        print("monthly report:", e)

    # 02 — Own Shops
    o = "02_Own_Shops_Reports"
    shops = osd.get_own_shops()
    os.makedirs(os.path.join(root, o), exist_ok=True)
    for sh in shops:
        sf = {"shop_id": sh["id"], "d1": d1, "d2": d2}
        sub = os.path.join(o, safe_name(sh["name"]))
        save(sub, "Stock_Log.xlsx", [("Shop Stock & Movement Log", osd.run_report("Shop Stock & Movement Log", sf)),
                                     ("Stock Balance by Product", osd.run_report("Stock Balancing by Product", sf))])
        save(sub, "Retail_Sales.xlsx", [("Retail Sales", _shop_sales_result(sh["id"], d1, d2)),
                                        ("Finance & Cash Balancing", osd.run_report("Shop Finance & Cash Balancing",
                                                                                    sf))])
        save(sub, "Physical_Balancing_Variances.xlsx", [("Scale Count Variances", _shop_counts_result(sh["id"], d1,
                                                                                                     d2))])
        save(sub, "Branch_Expenses.xlsx", [("Branch Expenses", osd.run_report("Shop Expense Breakdown", sf))])
        save(sub, "Own_Shop_Stock_Inward_Report.xlsx",
             [("Stock Inward (all deliveries)", osd.run_report("Shop Stock Inward Report", sf)),
              ("Warehouse Dispatch & Transit", osd.inward_report_part(sf, "WAREHOUSE")),
              ("Direct Supplier Deliveries", osd.inward_report_part(sf, "SUPPLIER"))])
        save(sub, "Own_Shop_Cash_Handover_Report.xlsx",
             [("Session Cash Handover", osd.run_report("Shop Day Cash Handover", sf)),
              ("Salary Deductions to Payroll", osd.report_salary_deductions(sf)),
              ("Day Sales & Closing Stock", osd.run_report("Day Sales & Closing Stock", sf))])
        save(sub, "Net_Branch_Profit.xlsx", [("Sales & Profit", osd.run_report("Shop Sales & Profit", sf)),
                                             ("Session Summary", osd.run_report("Shop Daily Summary", sf))])
    if shops:
        af = {"shop_id": None, "d1": d1, "d2": d2}
        save(o, "Consolidated_All_Own_Shops.xlsx",
             [("Sales & Profit (all shops)", osd.run_report("Shop Sales & Profit", af)),
              ("Session Summary (all shops)", osd.run_report("Shop Daily Summary", af)),
              ("Finance & Cash (all shops)", osd.run_report("Shop Finance & Cash Balancing", af)),
              ("Expenses (all shops)", osd.run_report("Shop Expense Breakdown", af)),
              ("Stock Inward (all shops)", osd.run_report("Shop Stock Inward Report", af)),
              ("Cash Handover (all shops)", osd.run_report("Shop Day Cash Handover", af)),
              ("Salary Deductions (all shops)", osd.report_salary_deductions(af))])

    # 03 — Finance
    a = "03_Finance_Accounts_Reports"
    save(a, "Profit_and_Loss.xlsx", [("P&L (Layered)", fr.run("Profit & Loss (Layered)", f))])
    save(a, "Collections_Cash_Cheque_Due.xlsx", [("Collections", fr.run("Collections: Cash vs Cheque vs Due", f)),
                                                  ("Payments Received", fr.run("Payments Received (Receipts)", f))])
    save(a, "Cheques_Cleared_and_Pending.xlsx",
         [("Cheques in the month", fr.run("Cheques: Pending / Cleared / Bounced", f)),
          ("All Pending Cheques", fr.run("Cheques: Pending / Cleared / Bounced",
                                         {"date_from": "2000-01-01", "date_to": "2999-12-31",
                                          "cheque_status": "PENDING"}))])
    save(a, "Route_Cash_Handover_and_Shortages.xlsx",
         [("Route Cash Handover", fr.run("Route Cash Handover & Shortages", f))])
    save(a, "Cash_and_Bank_Flow.xlsx", [("Cash & Bank Flow", fr.run("Cash & Bank Flow", f)),
                                        ("Staff Loan Cash Flows", fr.run("Staff Loan Disbursements & Repayments", f))])
    save(a, "Supplier_Payments.xlsx", [("Supplier Payments", fr.run("Supplier Payment History", f))])
    save(a, "Operating_Expenses.xlsx", [("By Category", fr.run("Expense Breakdown by Category", f)),
                                        ("Expense List", fr.run("Expense List", f))])
    save(a, "Bank_Loans.xlsx", [("Loan Summary", fr.run("Loan Summary", {})),
                                ("Installments in the month", fr.run("Loan Schedules", f))])

    # 04 — Payroll
    p = "04_Payroll_Salaries_Reports"
    os.makedirs(os.path.join(root, p), exist_ok=True)
    if pdb.month_status(month):
        save(p, f"Payroll_{month}.xlsx", pdb.excel_results(month))
    else:
        with open(os.path.join(root, p, "NO_PAYROLL_FOR_THIS_MONTH.txt"), "w", encoding="utf-8") as fh:
            fh.write(f"There is no payroll month {month} in Staff & Payroll.\n")
    return files


def export_month_reports(month, parent_folder):
    """Optional, any time: write the month's Excel reports (01_ … 04_ folders + closing balances when the month is
    closed) into <parent_folder>/DinithFarm_Reports_YYYY-MM/. Reports only — no database copy, no archive."""
    import reports_center as rc
    _bounds(month)
    folder = os.path.join(parent_folder, f"DinithFarm_Reports_{month}")
    os.makedirs(folder, exist_ok=True)
    build_package(month, folder)
    if is_closed(month):
        rc.export_multi(os.path.join(folder, "00_Closing_Balances_Carried_Forward.xlsx"),
                        [("Closing Balances", _balances_result(month))], f"Month {month}")
    return folder


def run_month_end(month, notes=""):
    """Validate, close the month (Main + every Own Shop) and carry balances forward. (No backup archive any more —
    backups are taken any time from Settings › Backup Database Now.)"""
    ok, why = eligibility(month)
    if not ok:
        raise ValidationError(why)
    checks = precheck(month)
    stop = blocking(checks)
    if stop:
        raise ValidationError("Month-End can't run yet:\n\n" + "\n\n".join(f"✗ {t}\n{d}" for _, t, d in stop))
    balances = _collect_balances()
    with get_connection() as conn:
        if conn.execute("SELECT 1 FROM month_closings WHERE month = ?", (month,)).fetchone():
            raise ValidationError(f"{month} is already closed.")
        conn.execute("INSERT INTO month_closings (month, notes) VALUES (?, ?)", (month, (notes or "").strip()))
        active_month(conn)          # the open month moves on (e.g. 2026-11 → 2026-12) → Lorry Loading unlocks
        conn.executemany("""INSERT INTO month_closing_balances (month, kind, owner, ref, label, qty_kg, amount, extra)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""", [(month, *b) for b in balances])
        closed_at = conn.execute("SELECT closed_at FROM month_closings WHERE month = ?", (month,)).fetchone()[0]
    return {"closed_at": closed_at, "balances": balance_summary(month)}

