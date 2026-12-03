"""Own Shops (company-owned retail branches): data layer.

Every Own Shop keeps its OWN stock, completely separate from the Main Warehouse and from every other
Own Shop:
    own_shop_stock(shop_id, product_id, quantity_kg)          balance per shop + product
    own_shop_stock_log(...)                                   every change, per shop (its own Stock Log)

Stock comes in two ways (own_shop_inwards / own_shop_inward_items, OSI-00001 …):
    WAREHOUSE  Main Warehouse Dispatch: Packed to Lorry kg leaves Main Stock (Stock Log 'Transfer to Own Shop'),
               only Actual Brought to Shop kg enters the shop; Packed − Actual = Transit / Dispatch Variance
               (kg + Rs. at buying price) kept on the inward record only — never in day sales or P&L.
    SUPPLIER   Direct Supplier Delivery: the shop's stock goes up and a normal supplier GRN is created
               (purchase_invoices with dest_shop_id = the shop) so it appears in Finance › Supplier GRNs /
               Payables — Main Stock is not touched.
Stock goes out through adjustments (own_shop_adjustments / items, OSA-00001 …):
    DAMAGED / EXPIRED / TRIM (butcher trim loss) — valued at buying price.
Retail selling price can be set per shop (own_shop_prices); otherwise the product's selling price is used.

Working days (per shop, independent of every other shop and of the wholesale session):
    Each Own Shop has ONE open working date (YYYY-MM-DD) — own_shop_sessions.business_date of its Active row, with
    its status in own_shop_daily_closures (Open / Closed / Holiday). Every inward, adjustment, bill, scale count,
    expense and the cash handover is recorded for that date (it may be earlier than today: backdated entry).
    'Close Shop Day' closes it (normal close: count sale, cash handover, shortage ledger; or Holiday / zero-activity
    close), carries the closing physical stock forward as the opening stock and opens the next calendar day.
    A closed day is locked; only the latest closed day can be re-opened (login password), while the next day
    is still empty.
"""

import database as db
from database import ValidationError, get_connection, _next_code

REASONS = {"DAMAGED": "Damaged", "EXPIRED": "Expired", "TRIM": "Trim Loss"}
LOG_LABELS = {"OPENING": "Opening Stock", "TRANSFER_IN": "Transfer from Warehouse", "SUPPLIER_IN": "Supplier Delivery",
              "ADJ_DAMAGED": "Damaged", "ADJ_EXPIRED": "Expired", "ADJ_TRIM": "Trim Loss",
              "SALE": "Retail Sale", "SALE_VOID": "Sale Cancelled", "COUNT_VAR": "Scale Count Variance"}
SALE_MODES = {"BILL": "Customer Bill", "SUMMARY": "Counter Summary"}
EXPENSE_CATEGORIES = ["Electricity", "Water", "Ice", "Polythene Bags", "Cleaner Wages", "Staff Wages", "Staff Meals",
                      "Shop Rent", "Transport", "Repairs & Maintenance", "Stationery", "Other"]
PAID_FROM = {"CASH": "Petty Cash (shop cash)", "BANK": "Bank / Card"}
SESSION_TABLES = ("own_shop_stock_log", "own_shop_inwards", "own_shop_adjustments", "own_shop_sales",
                  "own_shop_counts", "own_shop_expenses")
INWARD_TYPES = ("TRANSFER_IN", "SUPPLIER_IN")
SALE_TYPES = ("SALE", "SALE_VOID")


# --------------------------------------------------------------------------- #
# Own Shop working days — one independent calendar date per shop (never the wholesale session).
# Internally a day is one own_shop_sessions row (business_date) + its own_shop_daily_closures status.
# --------------------------------------------------------------------------- #
DAY_STATUS = ("Open", "Closed", "Holiday")


def _today():
    from datetime import date
    return date.today().isoformat()


def _next_day(day):
    from datetime import date, timedelta
    return (date.fromisoformat(day) + timedelta(days=1)).isoformat()


def days_behind_text(day):
    """'2 days behind today' / '' (today) / 'ahead of today' — for the date bar."""
    from datetime import date
    n = (date.today() - date.fromisoformat(day)).days
    if n == 0:
        return ""
    if n < 0:
        return "today is already closed"
    return f"{n} day{'s' if n != 1 else ''} behind today"


def _prev_day(day):
    from datetime import date, timedelta
    return (date.fromisoformat(day) - timedelta(days=1)).isoformat()
def _now():
    from datetime import datetime
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def fmt_duration(start, end=None):
    from datetime import datetime
    try:
        a = datetime.strptime(start[:19], "%Y-%m-%d %H:%M:%S")
        b = datetime.strptime(end[:19], "%Y-%m-%d %H:%M:%S") if end else datetime.now()
    except (TypeError, ValueError):
        return ""
    mins = max(int((b - a).total_seconds() // 60), 0)
    d, rem = divmod(mins, 1440)
    h, m = divmod(rem, 60)
    return (f"{d}d " if d else "") + f"{h}h {m:02d}m"


def _create_session(conn, shop_id, business_date=None, start=None):
    """Open a working day for this shop (its record number is <shop code>-<date>, e.g. SH-0014-2026-11-21)."""
    sh = conn.execute("SELECT shop_code FROM shops WHERE id = ?", (shop_id,)).fetchone()
    seq = conn.execute("SELECT COALESCE(MAX(seq), 0) + 1 FROM own_shop_sessions WHERE shop_id = ?",
                       (shop_id,)).fetchone()[0]
    day = business_date or _today()
    no, n = f"{sh['shop_code']}-{day}", 1
    while conn.execute("SELECT 1 FROM own_shop_sessions WHERE shop_session_number = ?", (no,)).fetchone():
        n += 1
        no = f"{sh['shop_code']}-{day}-{n}"
    osid = conn.execute("""INSERT INTO own_shop_sessions (shop_id, seq, shop_session_number, start_datetime, status,
                                                         business_date)
                           VALUES (?, ?, ?, ?, 'Active', ?)""", (shop_id, seq, no, start or _now(), day)).lastrowid
    conn.execute("""INSERT INTO own_shop_daily_closures (shop_id, business_date, own_shop_session_id, status)
                    VALUES (?, ?, ?, 'Open')""", (shop_id, day, osid))
    return osid


def ensure_sessions(conn):
    """Every Own Shop always has exactly one open working day (the first one is today, or the date of its first
    stock movement, when the shop is flagged as an Own Shop)."""
    for r in conn.execute("""SELECT id FROM shops WHERE is_own_shop = 1 AND id NOT IN
                             (SELECT shop_id FROM own_shop_sessions WHERE status = 'Active')""").fetchall():
        last = conn.execute("SELECT MAX(business_date) FROM own_shop_sessions WHERE shop_id = ?",
                            (r["id"],)).fetchone()[0]
        if last:
            day = _next_day(last)
        else:
            first = conn.execute("SELECT MIN(log_date) FROM own_shop_stock_log WHERE shop_id = ?",
                                 (r["id"],)).fetchone()[0]
            day = min(first or _today(), _today())
        _create_session(conn, r["id"], day)


def _active(conn, shop_id):
    ses = conn.execute("SELECT * FROM own_shop_sessions WHERE shop_id = ? AND status = 'Active'",
                       (shop_id,)).fetchone()
    if not ses:
        _own_shop(conn, shop_id)
        ensure_sessions(conn)
        ses = conn.execute("SELECT * FROM own_shop_sessions WHERE shop_id = ? AND status = 'Active'",
                           (shop_id,)).fetchone()
    return ses


def _check_day(ses, day):
    """Every Own Shop entry belongs to the shop's Current Open Working Date (backdated entry is fine)."""
    db._check_date(day)
    open_day = ses["business_date"]
    if day != open_day:
        raise ValidationError(f"This shop's Current Open Working Date is {open_day}. Entries are recorded for "
                              f"{open_day} only — " + ("that date is already closed. " if day < open_day else
                                                       "close that day first (Close Shop Day) to move on. ")
                              + "Change the date to " + open_day + ".")
    db.ensure_month_open(day, "This Own Shop entry")


def _main_sid(conn):
    """Own Shops are no longer tagged with the wholesale session (their working days are their own)."""
    return None


def _day_status(conn, osid):
    r = conn.execute("SELECT status FROM own_shop_daily_closures WHERE own_shop_session_id = ?", (osid,)).fetchone()
    return r[0] if r else None


def _ses_dict(r, status=None):
    d = dict(r)
    d["duration"] = fmt_duration(d["start_datetime"], d["end_datetime"])
    d["day"] = d.get("business_date") or d["start_datetime"][:10]
    d["day_status"] = status or ("Open" if d["status"] == "Active" else "Closed")
    d["day_label"] = "Holiday - No Entries" if d["day_status"] == "Holiday" else d["day_status"]
    d["label"] = f'{d["day"]}  ·  {d["day_label"]}'
    return d


def get_active_session(shop_id):
    """The shop's open working day (dict with 'day' = Current Open Working Date)."""
    with get_connection() as conn:
        r = conn.execute("SELECT * FROM own_shop_sessions WHERE shop_id = ? AND status = 'Active'",
                         (shop_id,)).fetchone()
        if not r and conn.execute("SELECT 1 FROM shops WHERE id = ? AND is_own_shop = 1", (shop_id,)).fetchone():
            r = _active(conn, shop_id)
    return _ses_dict(r) if r else None


def open_date(shop_id):
    """This shop's Current Open Working Date (YYYY-MM-DD)."""
    s = get_active_session(shop_id)
    return s["day"] if s else None


def get_sessions(shop_id):
    """All working days of one shop, newest first (each with 'day' and 'day_status')."""
    with get_connection() as conn:
        return [_ses_dict(r, r["day_state"]) for r in conn.execute(
            """SELECT s.*, c.status AS day_state FROM own_shop_sessions s
               LEFT JOIN own_shop_daily_closures c ON c.own_shop_session_id = s.id
               WHERE s.shop_id = ? ORDER BY s.business_date DESC, s.seq DESC""", (shop_id,)).fetchall()]


get_days = get_sessions


def get_session(session_id):
    with get_connection() as conn:
        r = conn.execute("""SELECT s.*, sh.name AS shop, c.status AS day_state FROM own_shop_sessions s
                            JOIN shops sh ON sh.id = s.shop_id
                            LEFT JOIN own_shop_daily_closures c ON c.own_shop_session_id = s.id
                            WHERE s.id = ?""", (session_id,)).fetchone()
    return _ses_dict(r, r["day_state"]) if r else None


def session_header(session_id):
    s = get_session(session_id)
    if not s:
        return ""
    return f'{s["shop"]} · {s["day"]} · {s["day_label"]}'


def day_activity(shop_id):
    """What has been recorded for the shop's open working day: {'inward', 'sales', 'expenses', 'other', 'drafts'}."""
    with get_connection() as conn:
        ses = _active(conn, shop_id)
        o = ses["id"]
        one = lambda sql: conn.execute(sql, (o,)).fetchone()[0]
        return {"inward": one(f"""SELECT COUNT(*) FROM own_shop_stock_log WHERE own_shop_session_id = ?
                                  AND movement_type IN {INWARD_TYPES}"""),
                "sales": one("SELECT COUNT(*) FROM own_shop_sales WHERE own_shop_session_id = ? AND status = 'OK'"),
                "expenses": one("SELECT COUNT(*) FROM own_shop_expenses WHERE own_shop_session_id = ?"),
                "other": one(f"""SELECT COUNT(*) FROM own_shop_stock_log WHERE own_shop_session_id = ?
                                 AND movement_type NOT IN {INWARD_TYPES} AND movement_type NOT IN {SALE_TYPES}"""),
                "drafts": one("""SELECT COUNT(*) FROM own_shop_session_lines WHERE own_shop_session_id = ?
                                 AND closing_kg IS NOT NULL""")}


def init(conn):
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS own_shop_stock (
            shop_id      INTEGER NOT NULL REFERENCES shops(id),
            product_id   TEXT    NOT NULL REFERENCES products(product_id),
            quantity_kg  REAL    NOT NULL DEFAULT 0,
            updated_at   TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
            PRIMARY KEY (shop_id, product_id)
        );
        CREATE TABLE IF NOT EXISTS own_shop_stock_log (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            shop_id       INTEGER NOT NULL REFERENCES shops(id),
            product_id    TEXT    NOT NULL REFERENCES products(product_id),
            movement_type TEXT    NOT NULL,
            change_kg     REAL    NOT NULL,
            unit_cost     REAL    NOT NULL DEFAULT 0,
            value         REAL    NOT NULL DEFAULT 0,
            reference     TEXT    NOT NULL,
            notes         TEXT    NOT NULL DEFAULT '',
            session_id    INTEGER REFERENCES sessions(id),
            created_at    TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
        );
        CREATE INDEX IF NOT EXISTS idx_osl_shop ON own_shop_stock_log(shop_id, product_id);
        CREATE TABLE IF NOT EXISTS own_shop_inwards (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            inward_no     TEXT    NOT NULL UNIQUE,             -- OSI-00001
            shop_id       INTEGER NOT NULL REFERENCES shops(id),
            source        TEXT    NOT NULL CHECK (source IN ('WAREHOUSE', 'SUPPLIER')),
            supplier_id   INTEGER REFERENCES suppliers(id),
            invoice_id    INTEGER REFERENCES purchase_invoices(id),   -- the GRN for supplier deliveries
            inward_date   TEXT    NOT NULL,
            total_kg      REAL    NOT NULL DEFAULT 0,
            total_value   REAL    NOT NULL DEFAULT 0,
            notes         TEXT    NOT NULL DEFAULT '',
            session_id    INTEGER REFERENCES sessions(id),
            created_at    TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
        );
        CREATE TABLE IF NOT EXISTS own_shop_inward_items (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            inward_id   INTEGER NOT NULL REFERENCES own_shop_inwards(id) ON DELETE CASCADE,
            product_id  TEXT    NOT NULL REFERENCES products(product_id),
            quantity_kg REAL    NOT NULL CHECK (quantity_kg > 0),
            unit_cost   REAL    NOT NULL DEFAULT 0,
            line_total  REAL    NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS own_shop_adjustments (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            adj_no      TEXT    NOT NULL UNIQUE,               -- OSA-00001
            shop_id     INTEGER NOT NULL REFERENCES shops(id),
            adj_date    TEXT    NOT NULL,
            total_kg    REAL    NOT NULL DEFAULT 0,
            total_value REAL    NOT NULL DEFAULT 0,
            notes       TEXT    NOT NULL DEFAULT '',
            session_id  INTEGER REFERENCES sessions(id),
            created_at  TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
        );
        CREATE TABLE IF NOT EXISTS own_shop_adjustment_items (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            adjustment_id INTEGER NOT NULL REFERENCES own_shop_adjustments(id) ON DELETE CASCADE,
            product_id    TEXT    NOT NULL REFERENCES products(product_id),
            reason        TEXT    NOT NULL CHECK (reason IN ('DAMAGED', 'EXPIRED', 'TRIM')),
            quantity_kg   REAL    NOT NULL CHECK (quantity_kg > 0),
            unit_cost     REAL    NOT NULL DEFAULT 0,
            value         REAL    NOT NULL DEFAULT 0,
            note          TEXT    NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS own_shop_prices (
            shop_id      INTEGER NOT NULL REFERENCES shops(id),
            product_id   TEXT    NOT NULL REFERENCES products(product_id),
            retail_price REAL    NOT NULL,
            PRIMARY KEY (shop_id, product_id)
        );
        -- this shop's own buying price (stock value / cost of sales); no row = the product's buying price
        CREATE TABLE IF NOT EXISTS own_shop_cost_prices (
            shop_id      INTEGER NOT NULL REFERENCES shops(id),
            product_id   TEXT    NOT NULL REFERENCES products(product_id),
            buying_price REAL    NOT NULL CHECK (buying_price >= 0),
            updated_at   TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
            PRIMARY KEY (shop_id, product_id)
        );
    """)
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS own_shop_sales (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            sale_no        TEXT    NOT NULL UNIQUE,              -- OSS-00001
            shop_id        INTEGER NOT NULL REFERENCES shops(id),
            mode           TEXT    NOT NULL CHECK (mode IN ('BILL', 'SUMMARY')),
            sale_date      TEXT    NOT NULL,
            customer       TEXT    NOT NULL DEFAULT '',
            subtotal       REAL    NOT NULL DEFAULT 0,           -- kg x retail price
            line_discount  REAL    NOT NULL DEFAULT 0,
            bill_discount  REAL    NOT NULL DEFAULT 0,
            net_total      REAL    NOT NULL DEFAULT 0,
            cost_total     REAL    NOT NULL DEFAULT 0,           -- retail cost of goods (buying price)
            cash           REAL    NOT NULL DEFAULT 0,
            card           REAL    NOT NULL DEFAULT 0,           -- card / bank transfer
            cheque         REAL    NOT NULL DEFAULT 0,
            credit         REAL    NOT NULL DEFAULT 0,           -- shop customer credit / due
            cheque_bank    TEXT    NOT NULL DEFAULT '',
            cheque_no      TEXT    NOT NULL DEFAULT '',
            cheque_date    TEXT    NOT NULL DEFAULT '',
            status         TEXT    NOT NULL DEFAULT 'OK' CHECK (status IN ('OK', 'VOID')),
            void_reason    TEXT    NOT NULL DEFAULT '',
            notes          TEXT    NOT NULL DEFAULT '',
            session_id     INTEGER REFERENCES sessions(id),
            created_at     TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
        );
        CREATE INDEX IF NOT EXISTS idx_oss_shop ON own_shop_sales(shop_id, sale_date);
        CREATE TABLE IF NOT EXISTS own_shop_sale_items (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            sale_id         INTEGER NOT NULL REFERENCES own_shop_sales(id) ON DELETE CASCADE,
            product_id      TEXT    NOT NULL REFERENCES products(product_id),
            quantity_kg     REAL    NOT NULL CHECK (quantity_kg > 0),
            unit_price      REAL    NOT NULL,
            discount        REAL    NOT NULL DEFAULT 0,
            bill_disc_share REAL    NOT NULL DEFAULT 0,
            line_total      REAL    NOT NULL DEFAULT 0,         -- after line + share of bill discount
            unit_cost       REAL    NOT NULL DEFAULT 0,
            cost_total      REAL    NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS own_shop_counts (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            count_no       TEXT    NOT NULL UNIQUE,              -- OSC-00001
            shop_id        INTEGER NOT NULL REFERENCES shops(id),
            count_date     TEXT    NOT NULL,
            products       INTEGER NOT NULL DEFAULT 0,
            variance_kg    REAL    NOT NULL DEFAULT 0,
            variance_value REAL    NOT NULL DEFAULT 0,
            notes          TEXT    NOT NULL DEFAULT '',
            session_id     INTEGER REFERENCES sessions(id),
            created_at     TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
        );
        CREATE TABLE IF NOT EXISTS own_shop_count_items (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            count_id    INTEGER NOT NULL REFERENCES own_shop_counts(id) ON DELETE CASCADE,
            product_id  TEXT    NOT NULL REFERENCES products(product_id),
            opening_kg  REAL    NOT NULL DEFAULT 0,
            inward_kg   REAL    NOT NULL DEFAULT 0,
            sales_kg    REAL    NOT NULL DEFAULT 0,
            adj_kg      REAL    NOT NULL DEFAULT 0,
            expected_kg REAL    NOT NULL DEFAULT 0,
            actual_kg   REAL    NOT NULL DEFAULT 0,
            variance_kg REAL    NOT NULL DEFAULT 0,
            unit_cost   REAL    NOT NULL DEFAULT 0,
            value       REAL    NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS own_shop_expenses (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            exp_no      TEXT    NOT NULL UNIQUE,                 -- OSE-00001
            shop_id     INTEGER NOT NULL REFERENCES shops(id),
            exp_date    TEXT    NOT NULL,
            category    TEXT    NOT NULL,
            description TEXT    NOT NULL DEFAULT '',
            amount      REAL    NOT NULL CHECK (amount > 0),
            paid_from   TEXT    NOT NULL DEFAULT 'CASH' CHECK (paid_from IN ('CASH', 'BANK')),
            session_id  INTEGER REFERENCES sessions(id),
            created_at  TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
        );
    """)
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS own_shop_sessions (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            shop_id             INTEGER NOT NULL REFERENCES shops(id),
            seq                 INTEGER NOT NULL,                 -- 1, 2, 3 … per shop
            shop_session_number TEXT    NOT NULL UNIQUE,          -- SH-0003-SES-001
            start_datetime      TEXT    NOT NULL,
            end_datetime        TEXT,
            status              TEXT    NOT NULL DEFAULT 'Active' CHECK (status IN ('Active', 'Closed')),
            expected_cash       REAL,                             -- cash sales − shop cash expenses
            counted_cash        REAL,                             -- cash handed over at session end
            cash_variance       REAL,
            closing_count_id    INTEGER REFERENCES own_shop_counts(id),
            closing_notes       TEXT    NOT NULL DEFAULT '',
            UNIQUE (shop_id, seq)
        );
        CREATE UNIQUE INDEX IF NOT EXISTS idx_oss_one_active ON own_shop_sessions(shop_id) WHERE status = 'Active';
    """)
    db._add_column(conn, "own_shop_stock_log", "log_date", "TEXT")
    conn.execute("UPDATE own_shop_stock_log SET log_date = date(created_at) WHERE log_date IS NULL")
    db._add_column(conn, "shops", "is_own_shop", "INTEGER NOT NULL DEFAULT 0")
    db._add_column(conn, "purchase_invoices", "dest_shop_id", "INTEGER REFERENCES shops(id)")
    for t in SESSION_TABLES:
        db._add_column(conn, t, "own_shop_session_id", "INTEGER REFERENCES own_shop_sessions(id)")
    db._add_column(conn, "own_shop_counts", "is_closing", "INTEGER NOT NULL DEFAULT 0")
    # Two-step warehouse dispatch: Packed to Lorry (deducted from Main Stock) vs Actual Brought to Shop
    # (added to the shop). The difference is Transit / Dispatch Variance — kept ONLY here, never in the
    # shop's stock log, so it never touches the shop's Day Sales / Day P&L.
    db._add_column(conn, "own_shop_inward_items", "packed_kg", "REAL")
    db._add_column(conn, "own_shop_inward_items", "transit_kg", "REAL NOT NULL DEFAULT 0")
    db._add_column(conn, "own_shop_inward_items", "transit_value", "REAL NOT NULL DEFAULT 0")
    db._add_column(conn, "own_shop_inwards", "total_packed_kg", "REAL")
    db._add_column(conn, "own_shop_inwards", "transit_kg", "REAL NOT NULL DEFAULT 0")
    db._add_column(conn, "own_shop_inwards", "transit_value", "REAL NOT NULL DEFAULT 0")
    conn.execute("UPDATE own_shop_inward_items SET packed_kg = quantity_kg WHERE packed_kg IS NULL")
    conn.execute("UPDATE own_shop_inwards SET total_packed_kg = total_kg WHERE total_packed_kg IS NULL")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_osi_shop_date ON own_shop_inwards(shop_id, inward_date)")
    # Count-based session sales: closing physical stock + session selling price per product (draft while the
    # session is open, frozen with the final figures when it closes)
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS own_shop_session_lines (
            own_shop_session_id INTEGER NOT NULL REFERENCES own_shop_sessions(id),
            product_id    TEXT    NOT NULL REFERENCES products(product_id),
            closing_kg    REAL,                                   -- remaining weight in the freezer
            session_price REAL,                                   -- Rs./kg for this session
            available_kg  REAL,                                   -- frozen at close
            billed_kg     REAL,
            billed_value  REAL,
            sold_kg       REAL,
            sale_value    REAL,
            unit_cost     REAL,
            PRIMARY KEY (own_shop_session_id, product_id)
        );
        CREATE TABLE IF NOT EXISTS shop_cash_shortages (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            shortage_no         TEXT    NOT NULL UNIQUE,          -- SCS-00001
            shop_id             INTEGER NOT NULL REFERENCES shops(id),
            own_shop_session_id INTEGER NOT NULL UNIQUE REFERENCES own_shop_sessions(id),
            employee_id         INTEGER REFERENCES employees(id), -- the shopkeeper
            shortage_date       TEXT    NOT NULL,
            period_month        TEXT    NOT NULL,                 -- YYYY-MM
            expected_cash       REAL    NOT NULL,
            handed_over         REAL    NOT NULL,
            shortage            REAL    NOT NULL CHECK (shortage > 0),   -- the ACTUAL shortage
            charged             INTEGER NOT NULL DEFAULT 0,       -- manager decision: 1 = charge to salary
            deduct_amount       REAL    NOT NULL DEFAULT 0,       -- manager-approved salary deduction
            status              TEXT    NOT NULL DEFAULT 'PENDING'
                                CHECK (status IN ('PENDING', 'DEDUCTED', 'WAIVED')),
            reason              TEXT    NOT NULL DEFAULT '',
            settled_month       TEXT,
            created_at          TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
        );
    """)
    for col, typ in (("shopkeeper_employee_id", "INTEGER REFERENCES employees(id)"), ("total_sales", "REAL"),
                     ("counter_card", "REAL"), ("cash_shortage", "REAL"), ("shortage_charged", "INTEGER"),
                     ("salary_deduction", "REAL"), ("count_sale_id", "INTEGER"), ("cash_expenses", "REAL")):
        db._add_column(conn, "own_shop_sessions", col, typ)
    db._add_column(conn, "shops", "shopkeeper_employee_id", "INTEGER REFERENCES employees(id)")
    db._add_column(conn, "own_shop_sales", "is_count_sale", "INTEGER NOT NULL DEFAULT 0")
    # ---- per-shop working dates (additive) ----
    db._add_column(conn, "own_shop_sessions", "business_date", "TEXT")
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS own_shop_daily_closures (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            shop_id             INTEGER NOT NULL REFERENCES shops(id),
            business_date       TEXT    NOT NULL,                 -- YYYY-MM-DD
            own_shop_session_id INTEGER NOT NULL UNIQUE REFERENCES own_shop_sessions(id),
            status              TEXT    NOT NULL DEFAULT 'Open' CHECK (status IN ('Open', 'Closed', 'Holiday')),
            closed_at           TEXT,
            reopened_at         TEXT,
            reopen_reason       TEXT    NOT NULL DEFAULT '',
            notes               TEXT    NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS idx_osdc_shop_date ON own_shop_daily_closures(shop_id, business_date);
    """)
    _migrate_days(conn)
    ensure_sessions(conn)
    for t in SESSION_TABLES:      # work saved before shop sessions existed belongs to each shop's first session
        conn.execute(f"""UPDATE {t} SET own_shop_session_id =
                             (SELECT MIN(id) FROM own_shop_sessions s WHERE s.shop_id = {t}.shop_id)
                         WHERE own_shop_session_id IS NULL""")


# --------------------------------------------------------------------------- #
def _migrate_days(conn):
    """Sessions saved before working dates existed become days: a closed one is dated the day it closed; the open
    one the latest date it holds entries for (never after today)."""
    today = _today()
    for s in conn.execute("SELECT * FROM own_shop_sessions WHERE business_date IS NULL ORDER BY id").fetchall():
        if s["status"] == "Closed":
            day = (s["end_datetime"] or s["start_datetime"])[:10]
        else:
            o = s["id"]
            dates = [conn.execute(sql, (o,)).fetchone()[0] for sql in (
                "SELECT MAX(log_date) FROM own_shop_stock_log WHERE own_shop_session_id = ?",
                "SELECT MAX(sale_date) FROM own_shop_sales WHERE own_shop_session_id = ?",
                "SELECT MAX(exp_date) FROM own_shop_expenses WHERE own_shop_session_id = ?")]
            last_closed = conn.execute("""SELECT MAX(business_date) FROM own_shop_sessions WHERE shop_id = ?
                                          AND status = 'Closed'""", (s["shop_id"],)).fetchone()[0]
            day = max([d for d in dates if d] + [s["start_datetime"][:10]])
            if last_closed and day <= last_closed:
                day = _next_day(last_closed)
            day = min(day, today) if not (last_closed and last_closed >= today) else day
        conn.execute("UPDATE own_shop_sessions SET business_date = ? WHERE id = ?", (day, s["id"]))
    for s in conn.execute("""SELECT * FROM own_shop_sessions WHERE id NOT IN
                             (SELECT own_shop_session_id FROM own_shop_daily_closures)""").fetchall():
        conn.execute("""INSERT INTO own_shop_daily_closures (shop_id, business_date, own_shop_session_id, status,
                                                             closed_at, notes) VALUES (?, ?, ?, ?, ?, ?)""",
                     (s["shop_id"], s["business_date"], s["id"], "Closed" if s["status"] == "Closed" else "Open",
                      s["end_datetime"], "from an earlier shop session" if s["status"] == "Closed" else ""))


def get_own_shops():
    """Own Shops with their live stock (kg, value at cost and at retail)."""
    with get_connection() as conn:
        shops = [dict(r) for r in conn.execute(
            """SELECT sh.id, sh.shop_code, sh.name, sh.address, sh.phone, r.name AS route
               FROM shops sh JOIN routes r ON r.id = sh.route_id
               WHERE sh.is_own_shop = 1 ORDER BY sh.name COLLATE NOCASE""").fetchall()]
    for s in shops:
        rows = get_shop_stock(s["id"])
        s["products"] = sum(1 for r in rows if r["quantity_kg"] > 0.0005)
        s["stock_kg"] = round(sum(r["quantity_kg"] for r in rows), 3)
        s["stock_pkt"] = round(sum(r["quantity_kg"] for r in rows if db.is_packet(r.get("unit_type"))), 3)
        s["cost_value"] = round(sum(r["cost_value"] for r in rows), 2)
        s["retail_value"] = round(sum(r["retail_value"] for r in rows), 2)
        s["session"] = get_active_session(s["id"])
    return shops


def get_own_shop(shop_id):
    return next((s for s in get_own_shops() if s["id"] == shop_id), None)


def _own_shop(conn, shop_id):
    s = conn.execute("SELECT id, name, is_own_shop FROM shops WHERE id = ?", (shop_id,)).fetchone()
    if not s:
        raise ValidationError("That shop no longer exists.")
    if not s["is_own_shop"]:
        raise ValidationError(f"{s['name']} is not marked as an Own Shop (Shop Registry).")
    return s


def get_shop_stock(shop_id, include_zero=False):
    """This shop's stock only: kg on hand, buying price, retail price and values."""
    with get_connection() as conn:
        rows = [dict(r) for r in conn.execute(
            """SELECT p.product_id, p.name AS product, c.name AS category,
                      COALESCE(cp.buying_price, p.buying_price) AS buying_price,
                      (cp.buying_price IS NOT NULL) AS custom_cost, p.buying_price AS product_buying_price,
                      p.selling_price AS product_selling_price,
                      COALESCE(p.unit_type, 'KG') AS unit_type, COALESCE(os.quantity_kg, 0) AS quantity_kg,
                      COALESCE(pr.retail_price, p.selling_price) AS retail_price,
                      (pr.retail_price IS NOT NULL) AS custom_price, os.updated_at
               FROM products p JOIN categories c ON c.id = p.category_id
               LEFT JOIN own_shop_stock os ON os.product_id = p.product_id AND os.shop_id = ?
               LEFT JOIN own_shop_prices pr ON pr.product_id = p.product_id AND pr.shop_id = ?
               LEFT JOIN own_shop_cost_prices cp ON cp.product_id = p.product_id AND cp.shop_id = ?
               ORDER BY c.name COLLATE NOCASE, p.product_id""", (shop_id, shop_id, shop_id)).fetchall()]
    out = []
    for r in rows:
        if not include_zero and abs(r["quantity_kg"]) < 0.0005 and not r["updated_at"]:
            continue
        r["quantity_kg"] = round(r["quantity_kg"], 3)
        r["cost_value"] = round(r["quantity_kg"] * r["buying_price"], 2)
        r["retail_value"] = round(r["quantity_kg"] * r["retail_price"], 2)
        out.append(r)
    return out


def _shop_product(conn, shop_id, pid):
    """Product name + THIS shop's buying price (its own price if set, else the product's)."""
    return conn.execute("""SELECT p.name, COALESCE(cp.buying_price, p.buying_price) AS buying_price FROM products p
                           LEFT JOIN own_shop_cost_prices cp ON cp.product_id = p.product_id AND cp.shop_id = ?
                           WHERE p.product_id = ?""", (shop_id, pid)).fetchone()


def set_buying_price(shop_id, product_id, price):
    """This shop's own buying price (blank = back to the product's buying price). Only future stock values and
    sales costs use it — saved records keep the price they were made with."""
    with get_connection() as conn:
        _own_shop(conn, shop_id)
        if price in (None, ""):
            conn.execute("DELETE FROM own_shop_cost_prices WHERE shop_id = ? AND product_id = ?", (shop_id, product_id))
            return
        try:
            v = round(float(str(price).replace(",", "")), 2)
        except ValueError:
            raise ValidationError("Buying price must be a number.")
        if v < 0:
            raise ValidationError("Buying price can't be negative.")
        conn.execute("""INSERT INTO own_shop_cost_prices (shop_id, product_id, buying_price) VALUES (?, ?, ?)
                        ON CONFLICT(shop_id, product_id) DO UPDATE SET buying_price = excluded.buying_price,
                        updated_at = datetime('now','localtime')""", (shop_id, product_id, v))


def set_stock_quantity(shop_id, product_id, new_qty, reason=""):
    """Edit this shop's stock to an exact quantity. Posted for the shop's open working day as a stock correction
    (the same as a scale-count variance: + / − at this shop's buying price), so the day's balancing stays right."""
    reason = " ".join((reason or "").split())
    with get_connection() as conn:
        _own_shop(conn, shop_id)
        p = _shop_product(conn, shop_id, product_id)
        if not p:
            raise ValidationError(f"Product {product_id} no longer exists.")
        unit = db.get_product_unit(product_id)
        q = db.check_qty(new_qty, unit, p["name"], allow_zero=True)
        ses = _active(conn, shop_id)
        day = ses["business_date"]
        db.ensure_month_open(day, "This Own Shop stock edit")
        old = _stock_of(conn, shop_id, product_id)
        delta = round(q - old, 3)
        if abs(delta) < 0.0005:
            return {"old": old, "new": q, "change": 0.0}
        _shop_change(conn, shop_id, product_id, delta, "COUNT_VAR", f"EDIT-{day}", p["buying_price"],
                     "Stock edited by hand" + (f": {reason}" if reason else ""), _main_sid(conn), day, ses["id"])
    return {"old": old, "new": q, "change": delta, "day": day}


def set_retail_price(shop_id, product_id, price):
    """Retail price for this shop (blank = back to the product's selling price)."""
    with get_connection() as conn:
        _own_shop(conn, shop_id)
        if price in (None, ""):
            conn.execute("DELETE FROM own_shop_prices WHERE shop_id = ? AND product_id = ?", (shop_id, product_id))
            return
        try:
            v = round(float(str(price).replace(",", "")), 2)
        except ValueError:
            raise ValidationError("Retail price must be a number.")
        if v < 0:
            raise ValidationError("Retail price can't be negative.")
        conn.execute("""INSERT INTO own_shop_prices (shop_id, product_id, retail_price) VALUES (?, ?, ?)
                        ON CONFLICT(shop_id, product_id) DO UPDATE SET retail_price = excluded.retail_price""",
                     (shop_id, product_id, v))


def _shop_change(conn, shop_id, product_id, change_kg, mtype, reference, unit_cost, notes, sid, day, osid):
    if abs(change_kg) < 0.0005:
        return
    conn.execute(
        """INSERT INTO own_shop_stock (shop_id, product_id, quantity_kg) VALUES (?, ?, ?)
           ON CONFLICT(shop_id, product_id) DO UPDATE
           SET quantity_kg = ROUND(quantity_kg + excluded.quantity_kg, 3), updated_at = datetime('now','localtime')""",
        (shop_id, product_id, round(change_kg, 3)))
    conn.execute(
        """INSERT INTO own_shop_stock_log (shop_id, product_id, movement_type, change_kg, unit_cost, value, reference,
                                           notes, session_id, log_date, own_shop_session_id)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (shop_id, product_id, mtype, round(change_kg, 3), unit_cost, round(change_kg * unit_cost, 2), reference,
         (notes or "").strip(), sid, day, osid))


def _whole(pid, q, what=""):
    """Packet products move in whole packets only (raises 'Packet items must be entered as whole packet counts.')."""
    if q is None:
        return
    if db.is_packet(db.get_product_unit(pid)) and abs(float(q) - round(float(q))) > 1e-6:
        raise ValidationError(f"{pid}{(' ' + what) if what else ''}: {db.PACKET_QTY_MSG}", "qty")


def _q(pid, v):
    """Quantity text with the product's unit (120 pkt / 15.500 kg) for messages."""
    return db.fmt_qty(v, db.get_product_unit(pid))


def _clean_lines(items, need_cost):
    out = {}
    for it in items or []:
        pid = it.get("product_id")
        if not pid:
            raise ValidationError("Every line needs a product.")
        try:
            q = round(float(it.get("quantity_kg") or 0), 3)
            c = round(float(it.get("unit_cost") or 0), 2)
        except (TypeError, ValueError):
            raise ValidationError("Quantities and costs must be numbers.")
        if q <= 0:
            raise ValidationError(f"{pid}: quantity must be more than 0.")
        _whole(pid, q)
        if need_cost and c < 0:
            raise ValidationError(f"{pid}: unit cost can't be negative.")
        if pid in out:
            out[pid]["quantity_kg"] = round(out[pid]["quantity_kg"] + q, 3)
        else:
            out[pid] = {"product_id": pid, "quantity_kg": q, "unit_cost": c}
    if not out:
        raise ValidationError("Add at least one product.")
    return list(out.values())


def _clean_wh_lines(items):
    """Warehouse dispatch lines: [{product_id, packed_kg, actual_kg}] (quantity_kg alone = packed = actual)."""
    out = {}
    for it in items or []:
        pid = it.get("product_id")
        if not pid:
            raise ValidationError("Every line needs a product.")
        try:
            packed = it.get("packed_kg")
            actual = it.get("actual_kg")
            if packed in (None, "") and actual in (None, ""):
                packed = actual = it.get("quantity_kg")
            elif packed in (None, ""):
                packed = actual
            elif actual in (None, ""):
                actual = packed
            packed, actual = round(float(packed or 0), 3), round(float(actual or 0), 3)
        except (TypeError, ValueError):
            raise ValidationError(f"{pid}: Packed and Actual kg must be numbers.")
        if packed <= 0:
            raise ValidationError(f"{pid}: Packed to Lorry must be more than 0 kg.")
        if actual <= 0:
            raise ValidationError(f"{pid}: Actual Brought to Shop must be more than 0 kg.")
        _whole(pid, packed, "Packed to Lorry")
        _whole(pid, actual, "Actual Brought to Shop")
        if actual - packed > 1e-9:
            raise ValidationError(f"{pid}: Actual Brought to Shop ({_q(pid, actual)}) can't be more than "
                                  f"Packed to Lorry ({_q(pid, packed)}).")
        if pid in out:
            out[pid]["packed_kg"] = round(out[pid]["packed_kg"] + packed, 3)
            out[pid]["quantity_kg"] = round(out[pid]["quantity_kg"] + actual, 3)
        else:
            out[pid] = {"product_id": pid, "packed_kg": packed, "quantity_kg": actual, "unit_cost": 0}
    if not out:
        raise ValidationError("Enter Packed and Actual kg for at least one product.")
    return list(out.values())


# --------------------------------------------------------------------------- #
def receive_stock(shop_id, source, items, day, supplier_id=None, supplier_invoice_no="", notes="") -> dict:
    """Shop Stock Inward — recorded only in own_shop_inwards / own_shop_inward_items (+ the shop's stock log as
    TRANSFER_IN / SUPPLIER_IN, which session reports treat as stock-in, never as sales or losses).

    'WAREHOUSE'  Main Warehouse Dispatch: items [{product_id, packed_kg, actual_kg}].
                 Packed to Lorry kg leaves Main Stock; only Actual Brought to Shop kg enters the shop.
                 Packed − Actual = Transit / Dispatch Variance (kg and Rs. at buying price), stored on the
                 inward record only — so it never penalises the shopkeeper's session.
    'SUPPLIER'   Direct Supplier Delivery: items [{product_id, quantity_kg, unit_cost}]; creates a supplier GRN."""
    db.check_not_future(day, "Inward date")
    if source not in ("WAREHOUSE", "SUPPLIER"):
        raise ValidationError("Choose where the stock comes from.")
    if source == "WAREHOUSE":
        lines = _clean_wh_lines(items)
    else:
        lines = _clean_lines(items, need_cost=True)
        for l in lines:
            l["packed_kg"] = l["quantity_kg"]
    with get_connection() as conn:
        shop = _own_shop(conn, shop_id)
        ses = _active(conn, shop_id)
        _check_day(ses, day)
        sid = _main_sid(conn)
        names = {}
        for l in lines:
            p = conn.execute("SELECT name, buying_price FROM products WHERE product_id = ?",
                             (l["product_id"],)).fetchone()
            if not p:
                raise ValidationError(f"Product {l['product_id']} no longer exists.")
            names[l["product_id"]] = p["name"]
            if source == "WAREHOUSE":
                l["unit_cost"] = p["buying_price"]
            l["line_total"] = round(l["quantity_kg"] * l["unit_cost"], 2)
            l["transit_kg"] = round(l["packed_kg"] - l["quantity_kg"], 3)
            l["transit_value"] = round(l["transit_kg"] * l["unit_cost"], 2)
        no = _next_code(conn, "own_shop_inwards", "inward_no", "OSI", 5)
        invoice_id = None
        if source == "WAREHOUSE":
            short = []
            for l in lines:
                r = conn.execute("SELECT quantity_kg FROM stock WHERE product_id = ?", (l["product_id"],)).fetchone()
                have = round(r[0] if r else 0, 3)
                if have + 1e-9 < l["packed_kg"]:
                    short.append(f"• {l['product_id']} {names[l['product_id']]}: {_q(l['product_id'], have)} in the warehouse, "
                                 f"{_q(l['product_id'], l['packed_kg'])} packed to lorry")
            if short:
                raise ValidationError("Not enough stock in the Main Warehouse:\n" + "\n".join(short))
            for l in lines:      # the full packed weight leaves the warehouse
                db._apply_stock_change(conn, l["product_id"], -l["packed_kg"], "OWN_SHOP_TRANSFER", no)
        else:
            if not supplier_id or not conn.execute("SELECT 1 FROM suppliers WHERE id = ?", (supplier_id,)).fetchone():
                raise ValidationError("Choose the supplier who delivered to the shop.")
            grn = _next_code(conn, "purchase_invoices", "grn_no", "GRN", 5)
            total = round(sum(l["line_total"] for l in lines), 2)
            invoice_id = conn.execute(
                """INSERT INTO purchase_invoices (grn_no, supplier_id, supplier_invoice_no, invoice_date, total_amount,
                                                  notes, session_id, dest_shop_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (grn, supplier_id, (supplier_invoice_no or "").strip(), day, total,
                 f"Delivered direct to Own Shop {shop['name']} ({no}). {(notes or '').strip()}".strip(), sid,
                 shop_id)).lastrowid
            for l in lines:
                conn.execute("""INSERT INTO purchase_items (invoice_id, product_id, quantity_kg, unit_cost, line_total)
                                VALUES (?, ?, ?, ?, ?)""",
                             (invoice_id, l["product_id"], l["quantity_kg"], l["unit_cost"], l["line_total"]))
        tot_kg = round(sum(l["quantity_kg"] for l in lines), 3)
        tot_val = round(sum(l["line_total"] for l in lines), 2)
        tot_packed = round(sum(l["packed_kg"] for l in lines), 3)
        tr_kg = round(sum(l["transit_kg"] for l in lines), 3)
        tr_val = round(sum(l["transit_value"] for l in lines), 2)
        iid = conn.execute(
            """INSERT INTO own_shop_inwards (inward_no, shop_id, source, supplier_id, invoice_id, inward_date, total_kg,
                                             total_value, notes, session_id, total_packed_kg, transit_kg,
                                             transit_value, own_shop_session_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (no, shop_id, source, supplier_id if source == "SUPPLIER" else None, invoice_id, day, tot_kg, tot_val,
             (notes or "").strip(), sid, tot_packed, tr_kg, tr_val, ses["id"])).lastrowid
        for l in lines:
            conn.execute("""INSERT INTO own_shop_inward_items (inward_id, product_id, quantity_kg, unit_cost, line_total,
                                                               packed_kg, transit_kg, transit_value)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                         (iid, l["product_id"], l["quantity_kg"], l["unit_cost"], l["line_total"], l["packed_kg"],
                          l["transit_kg"], l["transit_value"]))
            # only the ACTUAL kg reaches the shop's stock
            _shop_change(conn, shop_id, l["product_id"], l["quantity_kg"],
                         "TRANSFER_IN" if source == "WAREHOUSE" else "SUPPLIER_IN", no, l["unit_cost"], notes, sid, day,
                         ses["id"])
        grn_no = conn.execute("SELECT grn_no FROM purchase_invoices WHERE id = ?", (invoice_id,)).fetchone()[0] \
            if invoice_id else None
    return {"inward_no": no, "grn_no": grn_no, "total_kg": tot_kg, "total_value": tot_val,
            "packed_kg": tot_packed, "transit_kg": tr_kg, "transit_value": tr_val}


def get_inwards(shop_id):
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(
            """SELECT i.*, COALESCE(s.name, 'Main Warehouse') AS from_name, pi.grn_no, ss.shop_session_number,
                      (SELECT COUNT(*) FROM own_shop_inward_items WHERE inward_id = i.id) AS items,
                      COALESCE((SELECT SUM(quantity_kg) FROM own_shop_inward_items WHERE inward_id = i.id
                                AND unit_type_at_time = 'Packet'), 0) AS total_pkt,
                      COALESCE((SELECT SUM(COALESCE(packed_kg, quantity_kg) - quantity_kg) FROM own_shop_inward_items
                                WHERE inward_id = i.id AND unit_type_at_time = 'Packet'), 0) AS transit_pkt
               FROM own_shop_inwards i LEFT JOIN suppliers s ON s.id = i.supplier_id
               LEFT JOIN purchase_invoices pi ON pi.id = i.invoice_id
               LEFT JOIN own_shop_sessions ss ON ss.id = i.own_shop_session_id
               WHERE i.shop_id = ? ORDER BY i.id DESC""", (shop_id,)).fetchall()]


def save_adjustment(shop_id, items, day, notes="") -> dict:
    """Shop Stock Adjustment: deduct Damaged / Expired / Trim Loss kg from this shop only, valued at buying price.
    items: [{product_id, reason, quantity_kg, note}]"""
    db._check_date(day)
    if not items:
        raise ValidationError("Add at least one product.")
    with get_connection() as conn:
        _own_shop(conn, shop_id)
        ses = _active(conn, shop_id)
        _check_day(ses, day)
        sid = _main_sid(conn)
        need = {}
        clean = []
        for it in items:
            pid, reason = it.get("product_id"), it.get("reason")
            if reason not in REASONS:
                raise ValidationError("Each line needs a reason: Damaged, Expired or Trim Loss.")
            try:
                q = round(float(it.get("quantity_kg") or 0), 3)
            except (TypeError, ValueError):
                raise ValidationError("Quantities must be numbers.")
            if q <= 0:
                raise ValidationError(f"{pid}: quantity must be more than 0.")
            p = _shop_product(conn, shop_id, pid)
            if not p:
                raise ValidationError(f"Product {pid} no longer exists.")
            _whole(pid, q)                         # Packet items: whole packets only
            need[pid] = round(need.get(pid, 0) + q, 3)
            clean.append((pid, reason, q, p["buying_price"], (it.get("note") or "").strip(), p["name"]))
        short = []
        for pid, q in need.items():
            r = conn.execute("SELECT quantity_kg FROM own_shop_stock WHERE shop_id = ? AND product_id = ?",
                             (shop_id, pid)).fetchone()
            have = round(r[0] if r else 0, 3)
            if have + 1e-9 < q:
                name = next(c[5] for c in clean if c[0] == pid)
                short.append(f"• {pid} {name}: {_q(pid, have)} in this shop, {_q(pid, q)} to write off")
        if short:
            raise ValidationError("Not enough stock in this shop:\n" + "\n".join(short))
        no = _next_code(conn, "own_shop_adjustments", "adj_no", "OSA", 5)
        aid = conn.execute(
            """INSERT INTO own_shop_adjustments (adj_no, shop_id, adj_date, total_kg, total_value, notes, session_id)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (no, shop_id, day, round(sum(c[2] for c in clean), 3), round(sum(c[2] * c[3] for c in clean), 2),
             (notes or "").strip(), sid)).lastrowid
        for pid, reason, q, cost, note, _ in clean:
            conn.execute("""INSERT INTO own_shop_adjustment_items (adjustment_id, product_id, reason, quantity_kg,
                                                                   unit_cost, value, note) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                         (aid, pid, reason, q, cost, round(q * cost, 2), note))
            _shop_change(conn, shop_id, pid, -q, "ADJ_" + reason, no, cost, note or notes, sid, day, ses["id"])
        conn.execute("UPDATE own_shop_adjustments SET own_shop_session_id = ? WHERE id = ?", (ses["id"], aid))
    return {"adj_no": no, "total_kg": round(sum(c[2] for c in clean), 3),
            "total_value": round(sum(c[2] * c[3] for c in clean), 2)}


def get_adjustments(shop_id):
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(
            """SELECT a.*, (SELECT shop_session_number FROM own_shop_sessions WHERE id = a.own_shop_session_id)
                      AS shop_session_number, (SELECT GROUP_CONCAT(DISTINCT reason) FROM own_shop_adjustment_items
                            WHERE adjustment_id = a.id) AS reasons,
                      (SELECT COUNT(*) FROM own_shop_adjustment_items WHERE adjustment_id = a.id) AS items,
                      COALESCE((SELECT SUM(quantity_kg) FROM own_shop_adjustment_items WHERE adjustment_id = a.id
                                AND unit_type_at_time = 'Packet'), 0) AS total_pkt
               FROM own_shop_adjustments a WHERE a.shop_id = ? ORDER BY a.id DESC""", (shop_id,)).fetchall()]


def get_shop_log(shop_id, product_id=None, limit=500):
    sql = """SELECT l.*, p.name AS product FROM own_shop_stock_log l JOIN products p ON p.product_id = l.product_id
             WHERE l.shop_id = ?"""
    params = [shop_id]
    if product_id:
        sql += " AND l.product_id = ?"
        params.append(product_id)
    sql += " ORDER BY l.id DESC LIMIT ?"
    params.append(limit)
    with get_connection() as conn:
        rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
    for r in rows:
        r["type_label"] = LOG_LABELS.get(r["movement_type"], r["movement_type"])
    return rows


def verify_shop_stock(shop_id=None):
    """Each shop's balance must equal the sum of its own log."""
    sql = """SELECT s.shop_id, s.product_id, s.quantity_kg,
                    COALESCE((SELECT SUM(change_kg) FROM own_shop_stock_log l
                              WHERE l.shop_id = s.shop_id AND l.product_id = s.product_id), 0) AS ledger
             FROM own_shop_stock s"""
    p = []
    if shop_id:
        sql += " WHERE s.shop_id = ?"
        p.append(shop_id)
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(sql, p).fetchall() if abs(r["quantity_kg"] - r["ledger"]) >= 0.0005]


# --------------------------------------------------------------------------- #
# Daily retail sales (customer bills or a counter summary) — always in the shop's active session
# --------------------------------------------------------------------------- #
def _money(v, what):
    try:
        x = round(float(str(v if v not in (None, "") else 0).replace(",", "")), 2)
    except ValueError:
        raise ValidationError(f"{what} must be a number.")
    if x < 0:
        raise ValidationError(f"{what} can't be negative.")
    return x


def _stock_of(conn, shop_id, pid):
    r = conn.execute("SELECT quantity_kg FROM own_shop_stock WHERE shop_id = ? AND product_id = ?",
                     (shop_id, pid)).fetchone()
    return round(r[0] if r else 0, 3)


def save_sale(shop_id, mode, day, items, bill_discount=0, payments=None, customer="", notes="") -> dict:
    """Record a retail sale and deduct it from THIS shop's stock.
    items:    [{product_id, quantity_kg, unit_price, discount}]   discount = Rs. off that line
    payments: {card, cheque, credit, cheque_bank, cheque_no, cheque_date, cash(optional)}
              cash defaults to whatever is left of the net total."""
    db.check_not_future(day, "Sale date")
    if mode not in SALE_MODES:
        raise ValidationError("Choose Customer Bill or Counter Summary.")
    if not items:
        raise ValidationError("Add at least one product.")
    pay = payments or {}
    customer = db.clean_text(customer)
    with get_connection() as conn:
        _own_shop(conn, shop_id)
        ses = _active(conn, shop_id)
        _check_day(ses, day)
        sid = _main_sid(conn)
        lines, need = [], {}
        for it in items:
            pid = it.get("product_id")
            p = _shop_product(conn, shop_id, pid)
            if not p:
                raise ValidationError(f"Product {pid} no longer exists.")
            try:
                q = round(float(it.get("quantity_kg") or 0), 3)
            except (TypeError, ValueError):
                raise ValidationError("Quantities must be numbers.")
            if q <= 0:
                raise ValidationError(f"{pid}: quantity must be more than 0.")
            _whole(pid, q)
            price = _money(it.get("unit_price"), f"{pid} price")
            disc = _money(it.get("discount"), f"{pid} discount")
            gross = round(q * price, 2)
            if disc > gross + 0.001:
                raise ValidationError(f"{pid}: discount is more than the line value.")
            need[pid] = round(need.get(pid, 0) + q, 3)
            lines.append({"product_id": pid, "name": p["name"], "q": q, "price": price, "disc": disc,
                          "after": round(gross - disc, 2), "gross": gross, "cost": p["buying_price"]})
        short = [f"• {pid} {next(l['name'] for l in lines if l['product_id'] == pid)}: "
                 f"{_q(pid, _stock_of(conn, shop_id, pid))} in this shop, {_q(pid, q)} sold"
                 for pid, q in need.items() if _stock_of(conn, shop_id, pid) + 1e-9 < q]
        if short:
            raise ValidationError("Not enough stock in this shop:\n" + "\n".join(short))
        subtotal = round(sum(l["gross"] for l in lines), 2)
        line_disc = round(sum(l["disc"] for l in lines), 2)
        after = round(subtotal - line_disc, 2)
        bdisc = _money(bill_discount, "Bill discount")
        if bdisc > after + 0.001:
            raise ValidationError("Bill discount is more than the bill.")
        net = round(after - bdisc, 2)
        left = bdisc                      # spread the bill discount over the lines
        for i, l in enumerate(lines):
            share = left if i == len(lines) - 1 else (round(bdisc * l["after"] / after, 2) if after else 0)
            left = round(left - share, 2)
            l["share"] = share
            l["total"] = round(l["after"] - share, 2)
        card = _money(pay.get("card"), "Card / bank amount")
        chq = _money(pay.get("cheque"), "Cheque amount")
        credit = _money(pay.get("credit"), "Credit amount")
        cash = round(net - card - chq - credit, 2) if pay.get("cash") in (None, "") else _money(pay.get("cash"), "Cash")
        if cash < -0.004:
            raise ValidationError(f"Card + cheque + credit (Rs. {card + chq + credit:,.2f}) is more than the bill "
                                  f"(Rs. {net:,.2f}).")
        if abs(cash + card + chq + credit - net) > 0.009:
            raise ValidationError(f"Cash + card + cheque + credit must equal the net total Rs. {net:,.2f}.")
        if credit > 0 and not customer:
            raise ValidationError("Enter the customer's name for a credit (due) sale.", "customer")
        bank = cno = cdate = ""
        if chq > 0:
            try:
                bank = db.resolve_bank(pay.get("cheque_bank") or "")
            except ValidationError as e:
                raise ValidationError(str(e), "bank")
            cno = db.clean_cheque_no(pay.get("cheque_no"))
            cdate = (pay.get("cheque_date") or "").strip()
            db._check_date(cdate, "Cheque maturity date", "cheque_date")
            if cdate < day:
                raise ValidationError(f"The cheque maturity date {cdate} can't be earlier than the sale date {day}.",
                                      "cheque_date")
            import finance_db
            finance_db.check_cheque_duplicate(conn, "IN", bank, cno)
        no = _next_code(conn, "own_shop_sales", "sale_no", "OSS", 5)
        cost_total = round(sum(l["q"] * l["cost"] for l in lines), 2)
        sale_id = conn.execute(
            """INSERT INTO own_shop_sales (sale_no, shop_id, mode, sale_date, customer, subtotal, line_discount,
                   bill_discount, net_total, cost_total, cash, card, cheque, credit, cheque_bank, cheque_no,
                   cheque_date, notes, session_id, own_shop_session_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (no, shop_id, mode, day, customer, subtotal, line_disc, bdisc, net, cost_total, round(cash, 2), card, chq,
             credit, bank, cno, cdate, (notes or "").strip(), sid, ses["id"])).lastrowid
        for l in lines:
            conn.execute(
                """INSERT INTO own_shop_sale_items (sale_id, product_id, quantity_kg, unit_price, discount,
                       bill_disc_share, line_total, unit_cost, cost_total) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (sale_id, l["product_id"], l["q"], l["price"], l["disc"], l["share"], l["total"], l["cost"],
                 round(l["q"] * l["cost"], 2)))
            _shop_change(conn, shop_id, l["product_id"], -l["q"], "SALE", no, l["cost"], customer, sid, day, ses["id"])
    return {"sale_no": no, "net_total": net, "cash": round(cash, 2), "total_kg": round(sum(need.values()), 3),
            "session": ses["shop_session_number"]}


def _locked(conn, osid, what):
    s = conn.execute("SELECT shop_session_number, status FROM own_shop_sessions WHERE id = ?", (osid,)).fetchone()
    if s and s["status"] != "Active":
        raise ValidationError(f"{what} belongs to shop session {s['shop_session_number']}, which is closed "
                              "and locked.")


def void_sale(sale_id, reason=""):
    """Cancel a sale of the shop's ACTIVE session: its kg go back into the shop's stock."""
    with get_connection() as conn:
        s = conn.execute("SELECT * FROM own_shop_sales WHERE id = ?", (sale_id,)).fetchone()
        if not s:
            raise ValidationError("That sale no longer exists.")
        if s["status"] == "VOID":
            raise ValidationError(f"{s['sale_no']} is already cancelled.")
        _locked(conn, s["own_shop_session_id"], s["sale_no"])
        db.month_lock_error(conn, s["sale_date"], f"Cancelling {s['sale_no']}")
        conn.execute("UPDATE own_shop_sales SET status = 'VOID', void_reason = ? WHERE id = ?",
                     ((reason or "").strip(), sale_id))
        for it in conn.execute("SELECT * FROM own_shop_sale_items WHERE sale_id = ?", (sale_id,)).fetchall():
            _shop_change(conn, s["shop_id"], it["product_id"], it["quantity_kg"], "SALE_VOID", s["sale_no"],
                         it["unit_cost"], reason, _main_sid(conn), s["sale_date"], s["own_shop_session_id"])


def _filter(flt, alias, date_col):
    """WHERE fragment for a report / list filter: {session_id} or {shop_id, d1, d2}."""
    flt = flt or {}
    if flt.get("session_id"):
        return f" AND {alias}.own_shop_session_id = ?", [flt["session_id"]]
    sql, p = "", []
    for cond, v in ((f"{alias}.shop_id = ?", flt.get("shop_id")), (f"{alias}.{date_col} >= ?", flt.get("d1")),
                    (f"{alias}.{date_col} <= ?", flt.get("d2"))):
        if v:
            sql += " AND " + cond
            p.append(v)
    return sql, p


def get_sales(shop_id=None, d1=None, d2=None, include_void=True, session_id=None):
    w, p = _filter({"shop_id": shop_id, "d1": d1, "d2": d2, "session_id": session_id}, "ss", "sale_date")
    sql = f"""SELECT ss.*, sh.name AS shop,
                    (SELECT ROUND(SUM(quantity_kg), 3) FROM own_shop_sale_items WHERE sale_id = ss.id) AS total_kg,
                    COALESCE((SELECT ROUND(SUM(quantity_kg), 3) FROM own_shop_sale_items WHERE sale_id = ss.id
                              AND unit_type_at_time = 'Packet'), 0) AS total_pkt,
                    (SELECT COUNT(*) FROM own_shop_sale_items WHERE sale_id = ss.id) AS items
             FROM own_shop_sales ss JOIN shops sh ON sh.id = ss.shop_id WHERE 1 = 1 {w}"""
    if not include_void:
        sql += " AND ss.status = 'OK'"
    sql += " ORDER BY ss.sale_date DESC, ss.id DESC"
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(sql, p).fetchall()]


def get_sale_items(sale_id):
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(
            """SELECT i.*, p.name AS product FROM own_shop_sale_items i JOIN products p ON p.product_id = i.product_id
               WHERE i.sale_id = ? ORDER BY i.id""", (sale_id,)).fetchall()]


# --------------------------------------------------------------------------- #
# Physical stock balancing for a shop session
# --------------------------------------------------------------------------- #
def _balancing(conn, shop_id, osid):
    """Per product for one shop session: Opening (end of the previous sessions) + Inward − Sales − Adjustments
    = Expected closing kg. 'Adjustments' also holds any earlier scale-count variance of the same session."""
    rows = [dict(r) for r in conn.execute(
        f"""SELECT l.product_id, p.name AS product,
               COALESCE((SELECT cp.buying_price FROM own_shop_cost_prices cp WHERE cp.shop_id = :s
                         AND cp.product_id = p.product_id), p.buying_price) AS buying_price,
               COALESCE(p.unit_type, 'KG') AS unit_type,
               ROUND(COALESCE(SUM(CASE WHEN l.own_shop_session_id < :o THEN l.change_kg END), 0), 3) AS opening,
               ROUND(COALESCE(SUM(CASE WHEN l.own_shop_session_id = :o AND l.movement_type IN {INWARD_TYPES}
                                       THEN l.change_kg END), 0), 3) AS inward,
               ROUND(-COALESCE(SUM(CASE WHEN l.own_shop_session_id = :o AND l.movement_type IN {SALE_TYPES}
                                        THEN l.change_kg END), 0), 3) AS sales,
               ROUND(-COALESCE(SUM(CASE WHEN l.own_shop_session_id = :o AND (l.movement_type LIKE 'ADJ_%'
                                        OR l.movement_type = 'COUNT_VAR') THEN l.change_kg END), 0), 3) AS adj,
               SUM(CASE WHEN l.own_shop_session_id = :o THEN 1 ELSE 0 END) AS moves
            FROM own_shop_stock_log l JOIN products p ON p.product_id = l.product_id
            WHERE l.shop_id = :s AND l.own_shop_session_id <= :o
            GROUP BY l.product_id ORDER BY l.product_id""", {"o": osid, "s": shop_id}).fetchall()]
    out = []
    for r in rows:
        r["expected"] = round(r["opening"] + r["inward"] - r["sales"] - r["adj"], 3)
        if abs(r["opening"]) >= 0.0005 or r["moves"] or abs(r["expected"]) >= 0.0005:
            out.append(r)
    return out


def get_balancing(shop_id, session_id=None):
    with get_connection() as conn:
        osid = session_id or _active(conn, shop_id)["id"]
        return _balancing(conn, shop_id, osid)


def _clean_actuals(actuals):
    counted = {}
    for pid, v in (actuals or {}).items():
        if v in (None, ""):
            continue
        try:
            q = round(float(str(v).replace(",", "")), 3)
        except ValueError:
            raise ValidationError(f"{pid}: the scale count must be a number.")
        if q < 0:
            raise ValidationError(f"{pid}: the scale count can't be negative.")
        _whole(pid, q, "count")
        counted[pid] = q
    return counted


def _post_count(conn, shop_id, ses, counted, day, notes, closing=False):
    bal = {r["product_id"]: r for r in _balancing(conn, shop_id, ses["id"])}
    items = []
    for pid, actual in counted.items():
        b = bal.get(pid)
        if not b:
            p = _shop_product(conn, shop_id, pid)
            if not p:
                raise ValidationError(f"Product {pid} no longer exists.")
            b = {"product_id": pid, "product": p["name"], "buying_price": p["buying_price"], "opening": 0,
                 "inward": 0, "sales": 0, "adj": 0, "expected": 0}
        var = round(actual - b["expected"], 3)
        if var < 0 and _stock_of(conn, shop_id, pid) + var < -0.0005:
            raise ValidationError(f"{pid}: the shop holds only {_q(pid, _stock_of(conn, shop_id, pid))} now, "
                                  f"so a {_q(pid, var)} variance can't be posted.")
        items.append({**b, "actual": actual, "var": var, "value": round(var * b["buying_price"], 2)})
    no = _next_code(conn, "own_shop_counts", "count_no", "OSC", 5)
    sid = _main_sid(conn)
    cid = conn.execute(
        """INSERT INTO own_shop_counts (count_no, shop_id, count_date, products, variance_kg, variance_value,
                                        notes, session_id, own_shop_session_id, is_closing)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (no, shop_id, day, len(items), round(sum(i["var"] for i in items), 3),
         round(sum(i["value"] for i in items), 2), (notes or "").strip(), sid, ses["id"], int(closing))).lastrowid
    for i in items:
        conn.execute(
            """INSERT INTO own_shop_count_items (count_id, product_id, opening_kg, inward_kg, sales_kg, adj_kg,
                   expected_kg, actual_kg, variance_kg, unit_cost, value) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (cid, i["product_id"], i["opening"], i["inward"], i["sales"], i["adj"], i["expected"], i["actual"],
             i["var"], i["buying_price"], i["value"]))
        _shop_change(conn, shop_id, i["product_id"], i["var"], "COUNT_VAR", no, i["buying_price"],
                     notes or ("Session-end scale count" if closing else "Scale count"), sid, day, ses["id"])
    return {"count_id": cid, "count_no": no, "products": len(items),
            "variance_kg": round(sum(i["var"] for i in items), 3),
            "variance_value": round(sum(i["value"] for i in items), 2)}


def save_count(shop_id, day, actuals, notes="") -> dict:
    """Mid-session scale check: {product_id: actual kg}; blanks are not counted. Variances are posted at once."""
    db._check_date(day)
    counted = _clean_actuals(actuals)
    if not counted:
        raise ValidationError("Enter the Actual Physical Scale Count for at least one product.")
    with get_connection() as conn:
        _own_shop(conn, shop_id)
        ses = _active(conn, shop_id)
        _check_day(ses, day)
        return _post_count(conn, shop_id, ses, counted, day, notes)


def get_counts(shop_id):
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(
            """SELECT c.*, s.shop_session_number FROM own_shop_counts c
               LEFT JOIN own_shop_sessions s ON s.id = c.own_shop_session_id
               WHERE c.shop_id = ? ORDER BY c.id DESC""", (shop_id,)).fetchall()]


# --------------------------------------------------------------------------- #
# Branch petty cash & expenses, collections, cash handover
# --------------------------------------------------------------------------- #
def add_expense(shop_id, day, category, description, amount, paid_from="CASH") -> str:
    db.check_not_future(day, "Expense date")
    category = (category or "").strip()
    if not category:
        raise ValidationError("Choose the expense category.")
    amt = _money(amount, "Amount")
    if amt <= 0:
        raise ValidationError("Amount must be more than 0.")
    if paid_from not in PAID_FROM:
        raise ValidationError("Choose how the expense was paid.")
    with get_connection() as conn:
        _own_shop(conn, shop_id)
        ses = _active(conn, shop_id)
        _check_day(ses, day)
        no = _next_code(conn, "own_shop_expenses", "exp_no", "OSE", 5)
        conn.execute("""INSERT INTO own_shop_expenses (exp_no, shop_id, exp_date, category, description, amount,
                            paid_from, session_id, own_shop_session_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                     (no, shop_id, day, category, (description or "").strip(), amt, paid_from, _main_sid(conn),
                      ses["id"]))
    return no


def delete_expense(exp_id):
    with get_connection() as conn:
        e = conn.execute("SELECT exp_no, own_shop_session_id, exp_date FROM own_shop_expenses WHERE id = ?",
                         (exp_id,)).fetchone()
        if not e:
            return
        db.month_lock_error(conn, e["exp_date"], f"Deleting {e['exp_no']}")
        _locked(conn, e["own_shop_session_id"], e["exp_no"])
        conn.execute("DELETE FROM own_shop_expenses WHERE id = ?", (exp_id,))


def get_expenses(shop_id=None, d1=None, d2=None, session_id=None):
    w, p = _filter({"shop_id": shop_id, "d1": d1, "d2": d2, "session_id": session_id}, "e", "exp_date")
    sql = f"""SELECT e.*, sh.name AS shop, s.shop_session_number FROM own_shop_expenses e
              JOIN shops sh ON sh.id = e.shop_id LEFT JOIN own_shop_sessions s ON s.id = e.own_shop_session_id
              WHERE 1 = 1 {w} ORDER BY e.exp_date DESC, e.id DESC"""
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(sql, p).fetchall()]


def get_session_finance(session_id):
    """Collections split + expenses + Net Cash to Hand Over for one shop session."""
    sales = get_sales(session_id=session_id, include_void=False)
    exps = get_expenses(session_id=session_id)
    f = {k: round(sum(s[k] for s in sales), 2) for k in ("cash", "card", "cheque", "credit", "net_total")}
    f["sales"] = len(sales)
    f["cash_exp"] = round(sum(e["amount"] for e in exps if e["paid_from"] == "CASH"), 2)
    f["bank_exp"] = round(sum(e["amount"] for e in exps if e["paid_from"] == "BANK"), 2)
    f["net_cash"] = round(f["cash"] - f["cash_exp"], 2)
    f["cheques"] = [s for s in sales if s["cheque"] > 0]
    f["credits"] = [s for s in sales if s["credit"] > 0]
    return f


# --------------------------------------------------------------------------- #
# Count-based Day Sales & Closing Stock
#   Available Day Stock = Opening + Inward − Shop Adjustments / Wastage
#   Sold (kg)               = Available − Closing Physical Stock
#   Sale Value (Rs.)        = Sold × Day Selling Price
# Customer Bills recorded during the session (credit / cheque / card customers) are part of the sold kg:
# their kg and Rs. are kept, only the rest (Sold − billed kg) is priced at the session price.
# --------------------------------------------------------------------------- #
def _retail_prices(conn, shop_id):
    return {r[0]: r[1] for r in conn.execute(
        """SELECT p.product_id, COALESCE(pr.retail_price, p.selling_price) FROM products p
           LEFT JOIN own_shop_prices pr ON pr.product_id = p.product_id AND pr.shop_id = ?""", (shop_id,))}


def _session_lines(conn, shop_id, osid):
    """Live count-based sales lines for one (open) shop session, with the saved closing kg / prices."""
    rows = [dict(r) for r in conn.execute(
        f"""SELECT l.product_id, p.name AS product,
               COALESCE((SELECT cp.buying_price FROM own_shop_cost_prices cp WHERE cp.shop_id = :s
                         AND cp.product_id = p.product_id), p.buying_price) AS buying_price,
               COALESCE(p.unit_type, 'KG') AS unit_type,
               ROUND(COALESCE(SUM(CASE WHEN l.own_shop_session_id < :o THEN l.change_kg END), 0), 3) AS opening,
               ROUND(COALESCE(SUM(CASE WHEN l.own_shop_session_id = :o AND l.movement_type IN {INWARD_TYPES}
                                       THEN l.change_kg END), 0), 3) AS inward,
               ROUND(-COALESCE(SUM(CASE WHEN l.own_shop_session_id = :o AND (l.movement_type LIKE 'ADJ_%'
                                        OR l.movement_type = 'COUNT_VAR') THEN l.change_kg END), 0), 3) AS adj,
               SUM(CASE WHEN l.own_shop_session_id = :o THEN 1 ELSE 0 END) AS moves
            FROM own_shop_stock_log l JOIN products p ON p.product_id = l.product_id
            WHERE l.shop_id = :s AND l.own_shop_session_id <= :o
            GROUP BY l.product_id ORDER BY l.product_id""", {"o": osid, "s": shop_id}).fetchall()]
    billed = {r[0]: (r[1] or 0, r[2] or 0) for r in conn.execute(
        """SELECT i.product_id, SUM(i.quantity_kg), SUM(i.line_total) FROM own_shop_sale_items i
           JOIN own_shop_sales ss ON ss.id = i.sale_id
           WHERE ss.own_shop_session_id = ? AND ss.status = 'OK' AND ss.is_count_sale = 0
           GROUP BY i.product_id""", (osid,))}
    drafts = {r["product_id"]: r for r in conn.execute(
        "SELECT * FROM own_shop_session_lines WHERE own_shop_session_id = ?", (osid,))}
    prices = _retail_prices(conn, shop_id)
    out = []
    for r in rows:
        pid = r["product_id"]
        r["available"] = round(r["opening"] + r["inward"] - r["adj"], 3)
        r["billed_kg"], r["billed_value"] = round(billed.get(pid, (0, 0))[0], 3), round(billed.get(pid, (0, 0))[1], 2)
        d = drafts.get(pid)
        r["retail_price"] = round(prices.get(pid) or 0, 2)
        r["closing"] = d["closing_kg"] if d and d["closing_kg"] is not None else None
        r["price"] = d["session_price"] if d and d["session_price"] is not None else r["retail_price"]
        r["price_changed"] = bool(d and d["session_price"] is not None
                                  and abs(d["session_price"] - r["retail_price"]) > 0.004)
        _line_calc(r)
        if abs(r["available"]) >= 0.0005 or r["moves"] or r["billed_kg"] or d:
            out.append(r)
    return out


def _line_calc(r):
    if r["closing"] is None:
        r["sold"] = r["value"] = None
        r["unbilled"] = None
        return
    r["sold"] = round(r["available"] - r["closing"], 3)
    r["unbilled"] = round(r["sold"] - r["billed_kg"], 3)
    r["value"] = round(r["billed_value"] + r["unbilled"] * r["price"], 2)


def _sales_totals(lines):
    done = [l for l in lines if l["closing"] is not None]
    todo = [l for l in lines if l["closing"] is None and abs(l["available"] - l["billed_kg"]) >= 0.0005]
    return {"products": len(lines), "counted": len(done), "todo": len(todo),
            "available": round(sum(l["available"] for l in lines), 3),
            "closing": round(sum(l["closing"] for l in done), 3),
            "sold": round(sum(l["sold"] for l in done), 3),
            "total": round(sum(l["value"] for l in done), 2),
            "billed_kg": round(sum(l["billed_kg"] for l in lines), 3),
            "billed_value": round(sum(l["billed_value"] for l in lines), 2),
            "count_value": round(sum(l["unbilled"] * l["price"] for l in done), 2),
            **_unit_split(lines, done)}


def _unit_split(lines, done):
    """Packet part of each quantity total (the plain totals above include packets) and display texts that keep
    kg and packets apart, e.g. sold_text = '42.500 kg · 18 pkt'."""
    out = {}
    for key, src in (("available", lines), ("closing", done), ("sold", done), ("billed_kg", lines)):
        k = p = 0.0
        for l in src:
            v = l.get(key) or 0
            if db.is_packet(l.get("unit_type")):
                p += v
            else:
                k += v
        out[key + "_pkt"] = round(p, 3)
        out[key + "_text"] = db.fmt_unit_totals(k, p)
    return out


def get_session_sales(shop_id, session_id=None) -> dict:
    """{'session', 'lines', 'totals', 'frozen'} — live for the active session, the frozen figures for a closed one."""
    with get_connection() as conn:
        ses = conn.execute("SELECT * FROM own_shop_sessions WHERE id = ?", (session_id,)).fetchone() if session_id \
            else _active(conn, shop_id)
        if not ses:
            raise ValidationError("That shop session no longer exists.")
        if ses["status"] == "Active":
            lines = _session_lines(conn, ses["shop_id"], ses["id"])
            frozen = False
        else:
            lines = [dict(r) for r in conn.execute(
                """SELECT l.product_id, p.name AS product,
                          COALESCE(l.unit_type_at_time, p.unit_type, 'KG') AS unit_type,
                          COALESCE(l.buying_price_at_time, l.unit_cost) AS buying_price, l.available_kg AS available,
                          l.billed_kg, l.billed_value, l.closing_kg AS closing,
                          COALESCE(l.selling_price_at_time, l.session_price) AS price,
                          l.sold_kg AS sold, l.sale_value AS value
                   FROM own_shop_session_lines l JOIN products p ON p.product_id = l.product_id
                   WHERE l.own_shop_session_id = ? AND l.available_kg IS NOT NULL ORDER BY l.product_id""",
                (ses["id"],)).fetchall()]
            for l in lines:
                l["unbilled"] = round((l["sold"] or 0) - (l["billed_kg"] or 0), 3)
                l["retail_price"], l["price_changed"] = l["price"], False
            frozen = True
    return {"session": _ses_dict(ses), "lines": lines, "totals": _sales_totals(lines), "frozen": frozen}


def save_session_line(shop_id, product_id, closing=..., price=...):
    """Save the closing physical kg and / or the session selling price of one product (active session draft).
    closing / price: a number, '' / None to clear, or leave out (...) to keep."""
    with get_connection() as conn:
        _own_shop(conn, shop_id)
        ses = _active(conn, shop_id)
        line = next((l for l in _session_lines(conn, shop_id, ses["id"]) if l["product_id"] == product_id), None)
        if not line:
            raise ValidationError(f"{product_id} has no stock or movement in this session.")
        cur = conn.execute("""SELECT closing_kg, session_price FROM own_shop_session_lines
                              WHERE own_shop_session_id = ? AND product_id = ?""", (ses["id"], product_id)).fetchone()
        c_val = cur["closing_kg"] if cur else None
        p_val = cur["session_price"] if cur else None
        name = f"{product_id} {line['product']}"
        if closing is not ...:
            if closing in (None, ""):
                c_val = None
            else:
                try:
                    c_val = round(float(str(closing).replace(",", "")), 3)
                except ValueError:
                    raise ValidationError(f"{name}: Closing Physical Stock must be a number.")
                if c_val < 0:
                    raise ValidationError(f"{name}: Closing Physical Stock can't be negative.")
                _whole(product_id, c_val, "Closing Physical Stock")
                Q = lambda v: _q(product_id, v)
                if c_val > line["available"] + 0.0005:
                    raise ValidationError(f"{name}: Closing Physical Stock ({Q(c_val)}) can't be more than the "
                                          f"Available Day Stock ({Q(line['available'])}).")
                left = round(line["available"] - line["billed_kg"], 3)
                if line["billed_kg"] and c_val > left + 0.0005:
                    raise ValidationError(f"{name}: {Q(line['billed_kg'])} is already on Customer Bills this "
                                          f"session, so at most {Q(max(left, 0))} can be left in the freezer.")
        if price is not ...:
            if price in (None, ""):
                p_val = None
            else:
                p_val = _money(price, f"{name} session selling price")
        conn.execute("""INSERT INTO own_shop_session_lines (own_shop_session_id, product_id, closing_kg, session_price)
                        VALUES (?, ?, ?, ?) ON CONFLICT(own_shop_session_id, product_id)
                        DO UPDATE SET closing_kg = excluded.closing_kg, session_price = excluded.session_price""",
                     (ses["id"], product_id, c_val, p_val))


def clear_session_lines(shop_id, closing_only=True):
    with get_connection() as conn:
        ses = _active(conn, shop_id)
        if closing_only:
            conn.execute("UPDATE own_shop_session_lines SET closing_kg = NULL WHERE own_shop_session_id = ?",
                         (ses["id"],))
        else:
            conn.execute("DELETE FROM own_shop_session_lines WHERE own_shop_session_id = ?", (ses["id"],))


# --------------------------------------------------------------------------- #
# Session Finance & Cash Handover  →  Close Shop Day
# --------------------------------------------------------------------------- #
def get_shopkeepers(shop_id):
    """Active employees for the shopkeeper picker: this shop's staff first, then everyone else."""
    with get_connection() as conn:
        rows = [dict(r) for r in conn.execute(
            """SELECT e.id, e.emp_code, e.full_name, e.shop_id, p.name AS position FROM employees e
               JOIN job_positions p ON p.id = e.position_id WHERE e.is_active = 1
               ORDER BY (e.shop_id = ?) DESC, e.emp_code""", (shop_id,)).fetchall()]
        last = conn.execute("SELECT shopkeeper_employee_id FROM shops WHERE id = ?", (shop_id,)).fetchone()
    for r in rows:
        r["label"] = f'{r["emp_code"]} {r["full_name"]} ({r["position"]})'
    return rows, (last[0] if last else None)


def handover_preview(shop_id, counter_card=0):
    """Everything the Day Cash Handover screen shows for the ACTIVE session."""
    data = get_session_sales(shop_id)
    ses, T = data["session"], data["totals"]
    f = get_session_finance(ses["id"])          # bills recorded so far (cash / card / cheque / credit)
    try:
        cc = _money(counter_card, "Card / bank transfer")
    except ValidationError:
        cc = 0.0
    total = T["total"]
    card, chq, credit = round(f["card"] + cc, 2), f["cheque"], f["credit"]
    cash_sales = round(total - card - chq - credit, 2)
    return {"session": ses, "sales": data, "bills": f, "total_sales": total, "counter_card": cc,
            "card": card, "cheque": chq, "credit": credit, "cash_sales": cash_sales,
            "cash_exp": f["cash_exp"], "bank_exp": f["bank_exp"],
            "owed": round(total - f["cash_exp"], 2), "expected_cash": round(cash_sales - f["cash_exp"], 2),
            "count_value": T["count_value"]}


def close_session(shop_id, counted_cash, confirmed, counter_card=0, charge=None, deduct_amount=None,
                  employee_id=None, notes="") -> dict:
    """Close Shop Day for THIS shop only:
    1. every product needs its Closing Physical Stock (Day Sales & Closing Stock screen);
       Sold = Available − Closing; the part not already on Customer Bills is posted as one count-based session
       sale at the Day Selling Price — so the shop's stock ends exactly at the verified closing kg, which is
       the next session's Opening Stock;
    2. cash handover: Expected Cash = (Total Day Sales − card/bank − cheques − credit) − shop cash expenses;
       Actual Cash Shortage = Expected − Actual Cash Handed Over;
    3. a shortage needs the manager's decision: charge (full or part) to the shopkeeper's salary → pushed to
       Staff & Payroll as a monthly deduction; or not → recorded as an unrecovered / waived shop cash variance;
    4. the session is stamped, locked, and the shop's next session opens at once."""
    if not confirmed:
        raise ValidationError("Tick the box to confirm the cash handover.")
    if counted_cash in (None, ""):
        raise ValidationError("Enter the Actual Cash Handed Over by the shopkeeper.", "counted")
    cash_in = _money(counted_cash, "Actual cash handed over")
    cc = _money(counter_card, "Card / bank transfer (not on bills)")
    with get_connection() as conn:
        shop = _own_shop(conn, shop_id)
        ses = _active(conn, shop_id)
        lines = _session_lines(conn, shop_id, ses["id"])
        missing = [f"• {l['product_id']} {l['product']} (available {_q(l['product_id'], l['available'] - l['billed_kg'])})"
                   for l in lines if l["closing"] is None and abs(l["available"] - l["billed_kg"]) >= 0.0005]
        if missing:
            raise ValidationError("Enter the Closing Physical Stock for every product (Day Sales & Closing Stock) "
                                  "before closing:\n" + "\n".join(missing[:12]) + ("\n…" if len(missing) > 12 else ""))
        for l in lines:               # nothing left to count (all on bills / nothing available) → closing = what's left
            if l["closing"] is None:
                l["closing"] = round(max(l["available"] - l["billed_kg"], 0), 3)
                _line_calc(l)
            if l["unbilled"] < -0.0005:
                raise ValidationError(f"{l['product_id']} {l['product']}: the closing stock is more than what is left "
                                      "after the Customer Bills of this session.")
            if l["unbilled"] > 0.0005 and l["price"] <= 0:
                raise ValidationError(f"{l['product_id']} {l['product']}: enter the Day Selling Price.")
        day = ses["business_date"]
        if day > _today():
            raise ValidationError(f"{day} hasn't come yet — a shop day can be closed on or after that date.")
        db.ensure_month_open(day, "Close Shop Day")
        sid = _main_sid(conn)
        count_lines = [l for l in lines if l["unbilled"] > 0.0005]
        count_value = round(sum(round(l["unbilled"] * l["price"], 2) for l in count_lines), 2)
        if cc > count_value + 0.004:
            raise ValidationError(f"Card / bank transfer not on bills (Rs. {cc:,.2f}) is more than the count-based "
                                  f"sales Rs. {count_value:,.2f}. Card payments of named customers go on Customer "
                                  "Bills.", "counter_card")
        sale_id, sale_no = None, None
        if count_lines:
            sale_no = _next_code(conn, "own_shop_sales", "sale_no", "OSS", 5)
            cost_total = round(sum(l["unbilled"] * l["buying_price"] for l in count_lines), 2)
            sale_id = conn.execute(
                """INSERT INTO own_shop_sales (sale_no, shop_id, mode, sale_date, customer, subtotal, line_discount,
                       bill_discount, net_total, cost_total, cash, card, cheque, credit, notes, session_id,
                       own_shop_session_id, is_count_sale)
                   VALUES (?, ?, 'SUMMARY', ?, '', ?, 0, 0, ?, ?, ?, ?, 0, 0, ?, ?, ?, 1)""",
                (sale_no, shop_id, day, count_value, count_value, cost_total, round(count_value - cc, 2), cc,
                 f"Count-based day sale {day} (Available − Closing Physical Stock)",
                 sid, ses["id"])).lastrowid
            for l in count_lines:
                lt = round(l["unbilled"] * l["price"], 2)
                conn.execute(
                    """INSERT INTO own_shop_sale_items (sale_id, product_id, quantity_kg, unit_price, discount,
                           bill_disc_share, line_total, unit_cost, cost_total) VALUES (?, ?, ?, ?, 0, 0, ?, ?, ?)""",
                    (sale_id, l["product_id"], l["unbilled"], l["price"], lt, l["buying_price"],
                     round(l["unbilled"] * l["buying_price"], 2)))
                _shop_change(conn, shop_id, l["product_id"], -l["unbilled"], "SALE", sale_no, l["buying_price"],
                             "Day count sale", sid, day, ses["id"])
        for l in lines:               # freeze the verified figures
            conn.execute(
                """INSERT INTO own_shop_session_lines (own_shop_session_id, product_id, closing_kg, session_price,
                       available_kg, billed_kg, billed_value, sold_kg, sale_value, unit_cost,
                       buying_price_at_time, selling_price_at_time)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(own_shop_session_id, product_id) DO UPDATE SET
                       closing_kg = excluded.closing_kg, session_price = excluded.session_price,
                       available_kg = excluded.available_kg, billed_kg = excluded.billed_kg,
                       billed_value = excluded.billed_value, sold_kg = excluded.sold_kg,
                       sale_value = excluded.sale_value, unit_cost = excluded.unit_cost,
                       buying_price_at_time = excluded.buying_price_at_time,
                       selling_price_at_time = excluded.selling_price_at_time""",
                (ses["id"], l["product_id"], l["closing"], l["price"], l["available"], l["billed_kg"],
                 l["billed_value"], l["sold"], l["value"], l["buying_price"], l["buying_price"], l["price"]))
        conn.execute("""DELETE FROM own_shop_session_lines WHERE own_shop_session_id = ? AND available_kg IS NULL""",
                     (ses["id"],))
        # ---- cash handover ----
        sb = _sales_block(conn, " AND ss.own_shop_session_id = ?", [ses["id"]])
        cexp = conn.execute("""SELECT COALESCE(SUM(amount), 0) FROM own_shop_expenses
                               WHERE own_shop_session_id = ? AND paid_from = 'CASH'""", (ses["id"],)).fetchone()[0]
        total_sales = round(sb["net"], 2)
        expected = round(sb["cash"] - cexp, 2)
        shortage = round(expected - cash_in, 2)
        emp = None
        if employee_id:
            emp = conn.execute("SELECT id, emp_code, full_name FROM employees WHERE id = ?", (employee_id,)).fetchone()
            if not emp:
                raise ValidationError("That shopkeeper is no longer in the Employee Registry.", "shopkeeper")
        deduct, short_no = 0.0, None
        if shortage > 0.004:
            if charge is None:
                raise ValidationError(f"There is a cash shortage of Rs. {shortage:,.2f}. Choose Yes or No for "
                                      "'Charge Cash Shortage to Shopkeeper Salary?'.", "charge")
            reason = (notes or "").strip()
            if charge:
                if not emp:
                    raise ValidationError("Choose the shopkeeper (Employee Registry) whose salary is charged.",
                                          "shopkeeper")
                deduct = _money(deduct_amount, "Amount to deduct from salary")
                if deduct <= 0:
                    raise ValidationError("Amount to Deduct from Salary must be more than 0 (or choose No).",
                                          "deduct")
                if deduct > shortage + 0.004:
                    raise ValidationError(f"You can deduct at most the actual shortage, Rs. {shortage:,.2f}.",
                                          "deduct")
            short_no = _next_code(conn, "shop_cash_shortages", "shortage_no", "SCS", 5)
            conn.execute(
                """INSERT INTO shop_cash_shortages (shortage_no, shop_id, own_shop_session_id, employee_id,
                       shortage_date, period_month, expected_cash, handed_over, shortage, charged, deduct_amount,
                       status, reason) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (short_no, shop_id, ses["id"], emp["id"] if emp else None, day, day[:7], expected, cash_in, shortage,
                 1 if charge else 0, deduct, "PENDING" if charge else "WAIVED", reason))
            if charge:
                import payroll_db
                try:
                    payroll_db.log_event(conn, "Shop cash shortage charged",
                                         f"{short_no} {shop['name']} {day}: shortage "
                                         f"Rs. {shortage:,.2f}, deduct Rs. {deduct:,.2f} from {emp['emp_code']} "
                                         f"{emp['full_name']}" + (f" — {reason}" if reason else ""))
                except Exception:
                    pass
        end = _now()
        conn.execute("""UPDATE own_shop_sessions SET status = 'Closed', end_datetime = ?, expected_cash = ?,
                            counted_cash = ?, cash_variance = ?, closing_notes = ?, shopkeeper_employee_id = ?,
                            total_sales = ?, counter_card = ?, cash_shortage = ?, shortage_charged = ?,
                            salary_deduction = ?, count_sale_id = ?, cash_expenses = ?
                        WHERE id = ?""",
                     (end, expected, cash_in, round(cash_in - expected, 2), (notes or "").strip(),
                      emp["id"] if emp else None, total_sales, cc, max(shortage, 0) if shortage > 0.004 else 0,
                      None if shortage <= 0.004 else (1 if charge else 0), deduct, sale_id, round(cexp, 2), ses["id"]))
        if emp:
            conn.execute("UPDATE shops SET shopkeeper_employee_id = ? WHERE id = ?", (emp["id"], shop_id))
        conn.execute("""UPDATE own_shop_daily_closures SET status = 'Closed', closed_at = ?, notes = ?
                        WHERE own_shop_session_id = ?""", (end, (notes or "").strip(), ses["id"]))
        new_id = _create_session(conn, shop_id, _next_day(day))     # closing stock = next day's opening stock
        new_no = conn.execute("SELECT shop_session_number FROM own_shop_sessions WHERE id = ?",
                              (new_id,)).fetchone()[0]
    return {"closed": ses["shop_session_number"], "session_id": ses["id"], "day": day, "next_day": _next_day(day),
            "duration": fmt_duration(ses["start_datetime"], end), "total_sales": total_sales,
            "count_sale_no": sale_no, "sold_kg": round(sum(l["sold"] for l in lines), 3),
            "sold_text": _unit_split(lines, lines)["sold_text"],
            "expected_cash": expected, "counted_cash": cash_in, "cash_variance": round(cash_in - expected, 2),
            "shortage": max(shortage, 0) if shortage > 0.004 else 0, "charged": bool(charge) and deduct > 0,
            "deduct": deduct, "shortage_no": short_no, "new_session": new_no, "new_session_id": new_id}


close_day = close_session


def holiday_check(shop_id):
    """None when the open day can be closed as a Holiday / Zero-Activity Day, else the reason it can't."""
    a = day_activity(shop_id)
    if a["inward"] or a["sales"] or a["expenses"]:
        bits = [f"{a['inward']} stock inward" if a["inward"] else "", f"{a['sales']} sale bill(s)" if a["sales"] else "",
                f"{a['expenses']} expense(s)" if a["expenses"] else ""]
        return "This day has " + ", ".join(b for b in bits if b) + " — close it with the cash handover."
    data = get_session_sales(shop_id)
    sold = [l for l in data["lines"] if l["closing"] is not None and l["sold"] > 0.0005]
    if sold:
        return (f"Closing stock entered for {len(sold)} product(s) shows sales — close it with the cash handover "
                "(or clear the closing stock).")
    return None


def close_holiday(shop_id, notes="") -> dict:
    """Holiday / Zero-Activity Day (Poya, Sunday, shop holiday): no inward, no sales, no expenses. The day is
    marked Holiday, every product's stock is carried forward unchanged and the next calendar day opens."""
    why = holiday_check(shop_id)
    if why:
        raise ValidationError(why)
    with get_connection() as conn:
        _own_shop(conn, shop_id)
        ses = _active(conn, shop_id)
        day = ses["business_date"]
        if day > _today():
            raise ValidationError(f"{day} hasn't come yet — a shop day can be closed on or after that date.")
        db.ensure_month_open(day, "Close Shop Day")
        for l in _session_lines(conn, shop_id, ses["id"]):
            if abs(l["available"]) < 0.0005 and l["closing"] is None:
                continue
            conn.execute(
                """INSERT INTO own_shop_session_lines (own_shop_session_id, product_id, closing_kg, session_price,
                       available_kg, billed_kg, billed_value, sold_kg, sale_value, unit_cost,
                       buying_price_at_time, selling_price_at_time)
                   VALUES (?, ?, ?, ?, ?, 0, 0, 0, 0, ?, ?, ?) ON CONFLICT(own_shop_session_id, product_id) DO UPDATE SET
                       closing_kg = excluded.closing_kg, session_price = excluded.session_price,
                       available_kg = excluded.available_kg, billed_kg = 0, billed_value = 0, sold_kg = 0,
                       sale_value = 0, unit_cost = excluded.unit_cost,
                       buying_price_at_time = excluded.buying_price_at_time,
                       selling_price_at_time = excluded.selling_price_at_time""",
                (ses["id"], l["product_id"], l["available"], l["price"], l["available"], l["buying_price"],
                 l["buying_price"], l["price"]))
        conn.execute("DELETE FROM own_shop_session_lines WHERE own_shop_session_id = ? AND available_kg IS NULL",
                     (ses["id"],))
        end = _now()
        conn.execute("""UPDATE own_shop_sessions SET status = 'Closed', end_datetime = ?, expected_cash = 0,
                            counted_cash = 0, cash_variance = 0, closing_notes = ?, total_sales = 0, counter_card = 0,
                            cash_shortage = 0, salary_deduction = 0, cash_expenses = 0 WHERE id = ?""",
                     (end, (notes or "Holiday / zero-activity day").strip(), ses["id"]))
        conn.execute("""UPDATE own_shop_daily_closures SET status = 'Holiday', closed_at = ?, notes = ?
                        WHERE own_shop_session_id = ?""", (end, (notes or "").strip(), ses["id"]))
        _create_session(conn, shop_id, _next_day(day))
    return {"day": day, "next_day": _next_day(day)}


def reopen_day(shop_id, password, reason):
    """Re-open the shop's latest closed day (login password needed). Allowed only while the next (open) day has no
    entries yet and no shortage of that day was already deducted in Payroll. The count-based sale is cancelled
    (its kg go back into stock), the shortage record is removed and the day becomes the Current Open Working Date
    again — fix it and close it again."""
    if not (reason or "").strip():
        raise ValidationError("Enter the reason for re-opening this day.", "reason")
    acct = db.get_account()
    if not acct or not db.verify_login(acct["username"], password or ""):
        raise ValidationError("Wrong password — only the app user can re-open a closed shop day.", "password")
    a = day_activity(shop_id)
    if any(a.values()):
        raise ValidationError("The current open day already has entries. A closed day can only be re-opened while "
                              "the day after it is still empty.")
    with get_connection() as conn:
        cur = _active(conn, shop_id)
        prev = conn.execute("""SELECT * FROM own_shop_sessions WHERE shop_id = ? AND status = 'Closed'
                               ORDER BY business_date DESC, id DESC LIMIT 1""", (shop_id,)).fetchone()
        if not prev:
            raise ValidationError("This shop has no closed day to re-open.")
        day = prev["business_date"]
        db.ensure_month_open(day, "Re-open Shop Day")
        short = conn.execute("SELECT * FROM shop_cash_shortages WHERE own_shop_session_id = ?", (prev["id"],)).fetchone()
        if short and short["status"] == "DEDUCTED":
            raise ValidationError(f"The cash shortage {short['shortage_no']} of {day} was already deducted in Payroll "
                                  f"({short['settled_month']}), so this day can't be re-opened.")
        # the next (empty) day goes away; the closed day becomes the open one again
        conn.execute("DELETE FROM own_shop_session_lines WHERE own_shop_session_id = ?", (cur["id"],))
        conn.execute("DELETE FROM own_shop_daily_closures WHERE own_shop_session_id = ?", (cur["id"],))
        conn.execute("DELETE FROM own_shop_sessions WHERE id = ?", (cur["id"],))
        if prev["count_sale_id"]:
            s = conn.execute("SELECT * FROM own_shop_sales WHERE id = ?", (prev["count_sale_id"],)).fetchone()
            if s and s["status"] == "OK":
                conn.execute("UPDATE own_shop_sales SET status = 'VOID', void_reason = ? WHERE id = ?",
                             (f"Day {day} re-opened: {reason.strip()}", s["id"]))
                for it in conn.execute("SELECT * FROM own_shop_sale_items WHERE sale_id = ?", (s["id"],)).fetchall():
                    _shop_change(conn, shop_id, it["product_id"], it["quantity_kg"], "SALE_VOID", s["sale_no"],
                                 it["unit_cost"], f"Day {day} re-opened", None, day, prev["id"])
        if short:
            conn.execute("DELETE FROM shop_cash_shortages WHERE id = ?", (short["id"],))
        conn.execute("""UPDATE own_shop_session_lines SET available_kg = NULL, billed_kg = NULL, billed_value = NULL,
                            sold_kg = NULL, sale_value = NULL, unit_cost = NULL WHERE own_shop_session_id = ?""",
                     (prev["id"],))
        conn.execute("""UPDATE own_shop_sessions SET status = 'Active', end_datetime = NULL, expected_cash = NULL,
                            counted_cash = NULL, cash_variance = NULL, total_sales = NULL, counter_card = NULL,
                            cash_shortage = NULL, shortage_charged = NULL, salary_deduction = NULL,
                            count_sale_id = NULL, cash_expenses = NULL WHERE id = ?""", (prev["id"],))
        conn.execute("""UPDATE own_shop_daily_closures SET status = 'Open', reopened_at = ?, reopen_reason = ?
                        WHERE own_shop_session_id = ?""", (_now(), reason.strip(), prev["id"]))
    return {"day": day}


def get_cash_shortages(shop_id=None, status=None):
    sql = """SELECT x.*, sh.name AS shop, s.shop_session_number, e.emp_code, e.full_name
             FROM shop_cash_shortages x JOIN shops sh ON sh.id = x.shop_id
             JOIN own_shop_sessions s ON s.id = x.own_shop_session_id
             LEFT JOIN employees e ON e.id = x.employee_id WHERE 1 = 1"""
    p = []
    if shop_id:
        sql += " AND x.shop_id = ?"
        p.append(shop_id)
    if status:
        sql += " AND x.status = ?"
        p.append(status)
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(sql + " ORDER BY x.id DESC", p).fetchall()]


# --------------------------------------------------------------------------- #
# Branch-wise / consolidated / session-wise reports (same result shape as reports_center)
# flt = {"shop_id": id or None (all Own Shops), "d1", "d2"}   or   {"session_id": id}
# --------------------------------------------------------------------------- #
def _r(v, n=2):
    return round(v or 0, n)


def _shop_list(flt):
    shops = get_own_shops()
    if flt.get("session_id"):
        s = get_session(flt["session_id"])
        return [x for x in shops if s and x["id"] == s["shop_id"]]
    return [s for s in shops if s["id"] == flt["shop_id"]] if flt.get("shop_id") else shops


def _sessions_for(flt):
    if flt.get("session_id"):
        s = get_session(flt["session_id"])
        return [s] if s else []
    out = []
    for sh in _shop_list(flt):          # strictly by calendar date (the shop day's business date)
        for s in get_sessions(sh["id"]):
            if flt["d1"] <= s["day"] <= flt["d2"]:
                out.append(dict(s, shop=sh["name"]))
    return sorted(out, key=lambda s: (s["shop"].lower(), s["day"], s["seq"]))


def _mix(total, pkt, nd=3):
    """A kg total stays a number; when packets are part of it, text that keeps them apart: '12.500 kg · 30 pkt'."""
    pkt = pkt or 0
    if abs(pkt) < 0.0005:
        return _r(total, nd)
    return db.fmt_unit_totals(total - pkt, pkt)


def _mixify(rows, keys):
    """Turn each numeric total r[k] (kg + packets) with its r[k + '_pkt'] part into _mix() display values."""
    for r in rows:
        for k in keys:
            if k + "_pkt" in r:
                r[k] = _mix(r[k], r.pop(k + "_pkt"))
    return rows


def _unit_rows(rows, key="product_id", unit_key=None):
    """'_unit' on product rows so report cells show '15.500 kg' / '50 pkt'."""
    for r in rows:
        if r.get(key) and not r.get("_subtotal"):
            r["_unit"] = db.norm_unit(r.get("_unit") or (r.get(unit_key) if unit_key else None)
                                      or db.get_product_unit(r[key]))
    return rows


def report_movements(flt):
    w, p = _filter(flt, "l", "log_date")
    ids = {s["id"] for s in _shop_list(flt)}
    with get_connection() as conn:
        rows = [dict(r) for r in conn.execute(
            f"""SELECT l.log_date, sh.name AS shop, ss.shop_session_number AS session, l.reference, l.movement_type,
                       l.product_id, p.name AS product, l.change_kg, l.unit_cost, l.value, l.notes, l.shop_id,
                       COALESCE(l.unit_type_at_time, p.unit_type, 'KG') AS _unit
                FROM own_shop_stock_log l JOIN shops sh ON sh.id = l.shop_id
                JOIN products p ON p.product_id = l.product_id
                LEFT JOIN own_shop_sessions ss ON ss.id = l.own_shop_session_id
                WHERE 1 = 1 {w} ORDER BY l.log_date, sh.name COLLATE NOCASE, l.id""", p).fetchall()]
    rows = [r for r in rows if r["shop_id"] in ids]
    for r in rows:
        r["type"] = LOG_LABELS.get(r["movement_type"], r["movement_type"])
        r["product"] = f'{r["product_id"]} {r["product"]}'

    def tot(types, sign=1):
        sel = [r for r in rows if r["movement_type"] in types]
        return _mix(sign * sum(r["change_kg"] for r in sel),
                    sign * sum(r["change_kg"] for r in sel if db.is_packet(r["_unit"])))
    adj = [t for t in LOG_LABELS if t.startswith("ADJ_")]
    return {"columns": [("log_date", "Date", "date", 90), ("shop", "Shop", "text", 140),
                        ("session", "Session", "text", 125), ("reference", "Reference", "text", 92),
                        ("type", "Movement", "text", 150), ("product", "Product", "text", 160),
                        ("change_kg", "Change", "kg", 95), ("unit_cost", "Cost Rate", "money", 90),
                        ("value", "Value (Rs.)", "money", 105), ("notes", "Notes", "text", 170)],
            "rows": rows,
            "summary": [("Movements", len(rows), "int"),
                        ("Transfers In (kg)", tot(("TRANSFER_IN",)), "kg"),
                        ("Direct GRN In (kg)", tot(("SUPPLIER_IN",)), "kg"),
                        ("Retail Sales (kg)", tot(SALE_TYPES, -1), "kg"),
                        ("Wastage / Adj. (kg)", tot(adj, -1), "kg"),
                        ("Scale Variance (kg)", tot(("COUNT_VAR",)), "kg")],
            "note": "Inward and positive variances are +, sales, write-offs and shortages are −."}


def report_stock_balance(flt):
    """Per shop + product: Opening + Transfers + Direct GRN − Sales − Wastage ± Scale Variance = Closing."""
    shops = _shop_list(flt)
    if flt.get("session_id"):
        before, before_p = "l.own_shop_session_id < ?", [flt["session_id"]]
        inside, inside_p = "l.own_shop_session_id = ?", [flt["session_id"]]
    else:
        # opening-stock lines (fresh-start sheet) always count as Opening, never as a movement in the period
        before, before_p = "(l.log_date < ? OR (l.movement_type = 'OPENING' AND l.log_date <= ?))", [flt["d1"],
                                                                                                     flt["d2"]]
        inside, inside_p = "(l.log_date BETWEEN ? AND ? AND l.movement_type != 'OPENING')", [flt["d1"], flt["d2"]]
    rows = []
    with get_connection() as conn:
        for sh in shops:
            q = f"""SELECT l.product_id, p.name AS product, COALESCE(p.unit_type, 'KG') AS unit_type,
                       COALESCE(SUM(CASE WHEN {before} THEN l.change_kg END), 0) AS opening,
                       COALESCE(SUM(CASE WHEN {inside} AND l.movement_type = 'TRANSFER_IN' THEN l.change_kg END), 0)
                           AS transfers,
                       COALESCE(SUM(CASE WHEN {inside} AND l.movement_type = 'SUPPLIER_IN' THEN l.change_kg END), 0)
                           AS grn,
                       -COALESCE(SUM(CASE WHEN {inside} AND l.movement_type IN {SALE_TYPES} THEN l.change_kg END), 0)
                           AS sales,
                       -COALESCE(SUM(CASE WHEN {inside} AND l.movement_type LIKE 'ADJ_%' THEN l.change_kg END), 0)
                           AS wastage,
                       COALESCE(SUM(CASE WHEN {inside} AND l.movement_type = 'COUNT_VAR' THEN l.change_kg END), 0)
                           AS variance,
                       COALESCE(SUM(CASE WHEN {inside} AND l.movement_type = 'COUNT_VAR' THEN l.value END), 0)
                           AS variance_value
                    FROM own_shop_stock_log l JOIN products p ON p.product_id = l.product_id
                    WHERE l.shop_id = ? AND ({before} OR {inside})
                    GROUP BY l.product_id ORDER BY l.product_id"""
            # placeholders: before, inside ×6 (SELECT), shop, before, inside (WHERE)
            params = before_p + inside_p * 6 + [sh["id"]] + before_p + inside_p
            # closing stock is valued at the buying price saved on its latest movement in the period —
            # never at today's registry price
            snap = {}
            for pid, bp in conn.execute(
                    f"""SELECT l.product_id, COALESCE(l.buying_price_at_time, l.unit_cost) FROM own_shop_stock_log l
                        WHERE l.shop_id = ? AND ({before} OR {inside}) ORDER BY l.id""",
                    [sh["id"]] + before_p + inside_p):
                if bp is not None:
                    snap[pid] = bp
            for r in conn.execute(q, params).fetchall():
                r = dict(r)
                r["closing"] = r["opening"] + r["transfers"] + r["grn"] - r["sales"] - r["wastage"] + r["variance"]
                if all(abs(r[k]) < 0.0005 for k in ("opening", "transfers", "grn", "sales", "wastage", "variance",
                                                     "closing")):
                    continue
                rows.append({"shop": sh["name"], "product": f'{r["product_id"]} {r["product"]}',
                             "product_id": r["product_id"], "_unit": db.norm_unit(r["unit_type"]),
                             **{k: _r(r[k], 3) for k in ("opening", "transfers", "grn", "sales", "wastage",
                                                         "variance", "closing")},
                             "variance_value": _r(r["variance_value"]),
                             "closing_value": _r(r["closing"] * snap.get(r["product_id"], 0))})
    keys = ("opening", "transfers", "grn", "sales", "wastage", "variance", "closing")
    T = {k: _mix(sum(r[k] for r in rows), sum(r[k] for r in rows if db.is_packet(r["_unit"]))) for k in keys}
    return {"columns": [("shop", "Shop", "text", 140), ("product", "Product", "text", 160),
                        ("opening", "Opening", "kg", 95), ("transfers", "+ Warehouse Transfers", "kg", 110),
                        ("grn", "+ Direct GRN", "kg", 90), ("sales", "− Retail Sales", "kg", 95),
                        ("wastage", "− Wastage / Adj.", "kg", 105), ("variance", "± Scale Variance", "kg", 105),
                        ("closing", "= Closing", "kg", 100), ("variance_value", "Variance (Rs.)", "money", 105),
                        ("closing_value", "Closing Value @ Buying", "money", 130)],
            "rows": rows,
            "summary": [("Opening (kg)", T["opening"], "kg"), ("Transfers In (kg)", T["transfers"], "kg"),
                        ("Direct GRN (kg)", T["grn"], "kg"), ("Retail Sales (kg)", T["sales"], "kg"),
                        ("Wastage (kg)", T["wastage"], "kg"), ("Scale Variance (kg)", T["variance"], "kg"),
                        ("Closing (kg)", T["closing"], "kg"),
                        ("Closing Value (Rs.)", _r(sum(r["closing_value"] for r in rows)), "money")],
            "note": "Opening = stock at the start of the session (or the day before 'From'). A negative scale "
                    "variance is retail shrinkage."}


def _sales_block(conn, where, params):
    return conn.execute(
        f"""SELECT COUNT(*) AS bills, COALESCE(SUM(subtotal), 0) AS gross,
                  COALESCE(SUM(line_discount + bill_discount), 0) AS disc,
                  COALESCE(SUM(net_total), 0) AS net, COALESCE(SUM(cost_total), 0) AS cogs,
                  COALESCE(SUM(cash), 0) AS cash, COALESCE(SUM(card), 0) AS card,
                  COALESCE(SUM(cheque), 0) AS cheque, COALESCE(SUM(credit), 0) AS credit,
                  COALESCE(SUM((SELECT SUM(quantity_kg) FROM own_shop_sale_items WHERE sale_id = ss.id)), 0) AS kg,
                  COALESCE(SUM((SELECT SUM(quantity_kg) FROM own_shop_sale_items WHERE sale_id = ss.id
                                AND unit_type_at_time = 'Packet')), 0) AS pkt
           FROM own_shop_sales ss WHERE ss.status = 'OK' {where}""", params).fetchone()


def report_sales_profit(flt):
    rows = []
    with get_connection() as conn:
        for sh in _shop_list(flt):
            f = dict(flt, shop_id=sh["id"])
            w, p = _filter(f, "ss", "sale_date")
            s = _sales_block(conn, w, p)
            w, p = _filter(f, "e", "exp_date")
            exp = conn.execute(f"SELECT COALESCE(SUM(amount), 0) FROM own_shop_expenses e WHERE 1 = 1 {w}",
                               p).fetchone()[0]
            w, p = _filter(f, "l", "log_date")
            loss = conn.execute(f"""SELECT COALESCE(SUM(value), 0) FROM own_shop_stock_log l
                                    WHERE (l.movement_type LIKE 'ADJ_%' OR l.movement_type = 'COUNT_VAR') {w}""",
                                p).fetchone()[0]
            gp = s["net"] - s["cogs"]
            rows.append({"shop": sh["name"], "bills": s["bills"], "kg": _r(s["kg"], 3), "kg_pkt": _r(s["pkt"], 3),
                         "gross": _r(s["gross"]),
                         "disc": _r(s["disc"]), "net": _r(s["net"]), "cogs": _r(s["cogs"]), "gp": _r(gp),
                         "gp_pct": _r(gp / s["net"] * 100) if s["net"] else 0, "exp": _r(exp), "loss": _r(-loss),
                         "profit": _r(gp - exp + loss)})
    keys = ("bills", "kg", "kg_pkt", "gross", "disc", "net", "cogs", "gp", "exp", "loss", "profit")
    T = {k: _r(sum(r[k] for r in rows), 3 if k in ("kg", "kg_pkt") else 2) for k in keys}
    T["gp_pct"] = _r(T["gp"] / T["net"] * 100) if T["net"] else 0
    if len(rows) > 1:
        rows.append({"shop": "ALL OWN SHOPS", **T, "_subtotal": True})
    _mixify(rows, ("kg",))
    return {"columns": [("shop", "Shop", "text", 170), ("bills", "Sales", "int", 60), ("kg", "Qty Sold", "kg", 120),
                        ("gross", "Gross Sales", "money", 115), ("disc", "Discounts", "money", 100),
                        ("net", "Net Sales", "money", 115), ("cogs", "Retail Cost of Goods", "money", 125),
                        ("gp", "Gross Profit", "money", 110), ("gp_pct", "GP %", "pct", 70),
                        ("exp", "Branch Expenses", "money", 115), ("loss", "Stock Losses", "money", 105),
                        ("profit", "Net Branch Profit", "money", 125)],
            "rows": rows,
            "summary": [("Net Sales", T["net"], "money"), ("Cost of Goods", T["cogs"], "money"),
                        ("Gross Profit", T["gp"], "money"), ("Branch Expenses", T["exp"], "money"),
                        ("Stock Losses", T["loss"], "money"), ("Net Branch Profit", T["profit"], "money")],
            "note": "Cost of goods = quantity sold (kg / packets) × buying price. Stock losses = damaged / expired / trim write-offs plus "
                    "scale count variances (a surplus reduces the loss). Net Branch Profit = Gross Profit − "
                    "Branch Expenses − Stock Losses. Cancelled sales are left out."}


def report_session_summary(flt):
    """One row per shop session: full stock, sales, collections, expenses and profit breakdown."""
    rows = []
    with get_connection() as conn:
        for s in _sessions_for(flt):
            o = s["id"]
            qry = (
                f"""SELECT COALESCE(SUM(CASE WHEN own_shop_session_id < :o THEN change_kg END), 0) AS opening,
                       COALESCE(SUM(CASE WHEN own_shop_session_id = :o AND movement_type = 'TRANSFER_IN'
                                         THEN change_kg END), 0) AS transfers,
                       COALESCE(SUM(CASE WHEN own_shop_session_id = :o AND movement_type = 'SUPPLIER_IN'
                                         THEN change_kg END), 0) AS grn,
                       -COALESCE(SUM(CASE WHEN own_shop_session_id = :o AND movement_type IN {SALE_TYPES}
                                          THEN change_kg END), 0) AS sales,
                       -COALESCE(SUM(CASE WHEN own_shop_session_id = :o AND movement_type LIKE 'ADJ_%'
                                          THEN change_kg END), 0) AS wastage,
                       COALESCE(SUM(CASE WHEN own_shop_session_id = :o AND movement_type = 'COUNT_VAR'
                                         THEN change_kg END), 0) AS variance,
                       COALESCE(SUM(CASE WHEN own_shop_session_id = :o AND (movement_type LIKE 'ADJ_%'
                                         OR movement_type = 'COUNT_VAR') THEN value END), 0) AS loss_value
                    FROM own_shop_stock_log WHERE shop_id = :s AND own_shop_session_id <= :o{{pk}}""")
            st, stp = (conn.execute(qry.replace("{pk}", pk), {"o": o, "s": s["shop_id"]}).fetchone()
                       for pk in ("", " AND unit_type_at_time = 'Packet'"))
            sb = _sales_block(conn, " AND ss.own_shop_session_id = ?", [o])
            ex = conn.execute("""SELECT COALESCE(SUM(amount), 0) AS total,
                                        COALESCE(SUM(CASE WHEN paid_from = 'CASH' THEN amount END), 0) AS cash
                                 FROM own_shop_expenses WHERE own_shop_session_id = ?""", (o,)).fetchone()
            gp = sb["net"] - sb["cogs"]
            closing = st["opening"] + st["transfers"] + st["grn"] - st["sales"] - st["wastage"] + st["variance"]
            closing_p = stp["opening"] + stp["transfers"] + stp["grn"] - stp["sales"] - stp["wastage"] + stp["variance"]
            rows.append({
                "opening_pkt": stp["opening"], "transfers_pkt": stp["transfers"], "grn_pkt": stp["grn"],
                "sales_kg_pkt": stp["sales"], "wastage_pkt": stp["wastage"], "variance_pkt": stp["variance"],
                "closing_pkt": closing_p,
                "shop": s["shop"] if "shop" in s else "", "session": s["day"],
                "start": s["start_datetime"][:16], "end": (s["end_datetime"] or "")[:16] or "open",
                "duration": s["duration"], "status": s["day_label"],
                "opening": _r(st["opening"], 3), "transfers": _r(st["transfers"], 3), "grn": _r(st["grn"], 3),
                "sales_kg": _r(st["sales"], 3), "wastage": _r(st["wastage"], 3), "variance": _r(st["variance"], 3),
                "closing": _r(closing, 3), "net": _r(sb["net"]), "cogs": _r(sb["cogs"]), "gp": _r(gp),
                "cash": _r(sb["cash"]), "card": _r(sb["card"]), "cheque": _r(sb["cheque"]),
                "credit": _r(sb["credit"]), "exp": _r(ex["total"]), "cash_exp": _r(ex["cash"]),
                "handover": _r(sb["cash"] - ex["cash"]),
                "counted": s["counted_cash"] if s["counted_cash"] is not None else "",
                "cash_diff": s["cash_variance"] if s["cash_variance"] is not None else "",
                "deducted": s.get("salary_deduction") or 0,
                "unrecovered": _r((s.get("cash_shortage") or 0) - (s.get("salary_deduction") or 0)),
                "loss": _r(-st["loss_value"]), "profit": _r(gp - ex["total"] + st["loss_value"])})
    qkeys = ("opening", "transfers", "grn", "sales_kg", "wastage", "variance", "closing")
    if flt.get("session_id") and rows:
        return _session_breakdown(_mixify(rows, qkeys)[0], flt["session_id"])
    money_keys = ("net", "cogs", "gp", "cash", "card", "cheque", "credit", "exp", "handover", "loss", "profit")
    T = {k: _r(sum(r[k] for r in rows)) for k in money_keys}
    for k in ("transfers", "grn", "sales_kg", "wastage", "variance"):
        T[k] = _r(sum(r[k] for r in rows), 3)
        T[k + "_pkt"] = _r(sum(r[k + "_pkt"] for r in rows), 3)
    if len(rows) > 1:
        rows.append({"shop": "TOTAL", "session": f"{len(rows)} days", "_subtotal": True, **T})
    _mixify(rows, qkeys)
    T = rows[-1] if len(rows) > 1 else (rows[0] if rows else T)
    return {"columns": [("shop", "Shop", "text", 130), ("session", "Date", "date", 95),
                        ("status", "Day Status", "text", 120),
                        ("opening", "Opening Stock", "kg", 110), ("transfers", "Warehouse Transfers", "kg", 110),
                        ("grn", "Direct GRN", "kg", 95), ("sales_kg", "Retail Sales", "kg", 110),
                        ("wastage", "Wastage / Adj.", "kg", 100), ("variance", "Closing Variance", "kg", 100),
                        ("closing", "Closing Stock", "kg", 110), ("net", "Net Sales", "money", 105),
                        ("cogs", "Cost of Goods", "money", 105), ("gp", "Gross Profit", "money", 100),
                        ("cash", "Cash", "money", 95), ("card", "Card / Bank", "money", 95),
                        ("cheque", "Cheques", "money", 90), ("credit", "Customer Credit", "money", 95),
                        ("exp", "Branch Expenses", "money", 100), ("handover", "Cash to Hand Over", "money", 105),
                        ("counted", "Cash Handed Over", "money", 105), ("cash_diff", "Cash Over / Short", "money", 100),
                        ("loss", "Stock Losses", "money", 95), ("profit", "Net Branch Profit", "money", 110)],
            "rows": rows,
            "summary": [("Shop days", len([r for r in rows if not r.get("_subtotal")]), "int"),
                        ("Retail Sales", T.get("sales_kg", 0), "kg"), ("Net Sales", T["net"], "money"),
                        ("Cash", T["cash"], "money"), ("Card / Bank", T["card"], "money"),
                        ("Cheques", T["cheque"], "money"), ("Branch Expenses", T["exp"], "money"),
                        ("Net Branch Profit", T["profit"], "money")],
            "note": "Each row is one shop working day (calendar date). Cash to Hand Over = cash sales − expenses paid from shop cash; Cash "
                    "Handed Over / Over-Short are recorded at Close Shop Day. Net Branch Profit = Gross Profit − "
                    "Branch Expenses − Stock Losses (wastage + scale variance)."}


def _session_breakdown(r, osid):
    """One session, read top to bottom: stock, sales, collections, expenses, cash and profit."""
    with get_connection() as conn:
        sb = _sales_block(conn, " AND ss.own_shop_session_id = ?", [osid])
        var_val = conn.execute("""SELECT COALESCE(SUM(value), 0) FROM own_shop_stock_log
                                  WHERE own_shop_session_id = ? AND movement_type = 'COUNT_VAR'""", (osid,)).fetchone()[0]
        adj_val = conn.execute("""SELECT COALESCE(SUM(value), 0) FROM own_shop_stock_log
                                  WHERE own_shop_session_id = ? AND movement_type LIKE 'ADJ_%'""", (osid,)).fetchone()[0]
    L = []

    def add(section, item, kgv="", rs="", sub=False):
        L.append({"section": section, "item": item, "kg": kgv, "rs": rs, **({"_subtotal": True} if sub else {})})
    add("Stock", "Opening Stock", r["opening"])
    add("Stock", "+ Warehouse Transfers / Inward", r["transfers"])
    add("Stock", "+ Direct Supplier GRN", r["grn"])
    add("Stock", "− Retail Sales (Rs. at cost)", r["sales_kg"], r["cogs"])
    add("Stock", "− Wastage / Adjustments (damaged, expired, trim)", r["wastage"], _r(-adj_val))
    add("Stock", "± Physical Closing Variance (scale count)", r["variance"], _r(var_val))
    add("Stock", "= Closing Stock", r["closing"], "", True)
    add("Sales", "Gross Sales", "", _r(sb["gross"]))
    add("Sales", "− Discounts", "", _r(sb["disc"]))
    add("Sales", "= Net Sales", "", r["net"], True)
    add("Sales", "− Retail Cost of Goods", "", r["cogs"])
    add("Sales", "= Gross Profit", "", r["gp"], True)
    add("Collections", "Cash", "", r["cash"])
    add("Collections", "Card / Bank Transfer", "", r["card"])
    add("Collections", "Cheques", "", r["cheque"])
    add("Collections", "Customer Credit / Due", "", r["credit"])
    add("Expenses", "Branch Expenses paid from shop cash", "", r["cash_exp"])
    add("Expenses", "Branch Expenses paid by bank / card", "", _r(r["exp"] - r["cash_exp"]))
    add("Expenses", "= Total Branch Expenses", "", r["exp"], True)
    add("Cash Handover", "Cash Sales − Branch Cash Expenses = Cash to Hand Over", "", r["handover"])
    add("Cash Handover", "Cash Handed Over (at Session End)", "", r["counted"])
    add("Cash Handover", "Cash Over (+) / Short (−)", "", r["cash_diff"])
    add("Cash Handover", "Shortage charged to shopkeeper salary (Payroll)", "", r["deducted"])
    add("Cash Handover", "Shortage not recovered (waived shop cash variance)", "", r["unrecovered"])
    add("Profit", "Gross Profit", "", r["gp"])
    add("Profit", "− Branch Expenses", "", r["exp"])
    add("Profit", "− Stock Losses (wastage + scale variance)", "", r["loss"])
    add("Profit", "= Net Branch Profit", "", r["profit"], True)
    return {"columns": [("section", "Section", "text", 120), ("item", "Item", "text", 420),
                        ("kg", "Quantity", "kg", 150), ("rs", "Rs.", "money", 150)],
            "rows": L,
            "summary": [("Opening", r["opening"], "kg"), ("Retail Sales", r["sales_kg"], "kg"),
                        ("Closing", r["closing"], "kg"), ("Net Sales", r["net"], "money"),
                        ("Cash to Hand Over", r["handover"], "money"), ("Net Branch Profit", r["profit"], "money")],
            "note": f'{r["shop"]} · {r["session"]} · {r["status"]}.'}


def report_finance(flt):
    shops = _shop_list(flt)
    ids = {s["id"] for s in shops}
    keys0 = ("cash", "card", "cheque", "credit", "total", "cash_exp", "bank_exp")
    days = {}
    for s in get_sales(flt.get("shop_id"), flt.get("d1"), flt.get("d2"), include_void=False,
                       session_id=flt.get("session_id")):
        if s["shop_id"] not in ids:
            continue
        r = days.setdefault((s["shop"], s["sale_date"]), dict.fromkeys(keys0, 0.0))
        for k in ("cash", "card", "cheque", "credit"):
            r[k] += s[k]
        r["total"] += s["net_total"]
    for e in get_expenses(flt.get("shop_id"), flt.get("d1"), flt.get("d2"), session_id=flt.get("session_id")):
        if e["shop_id"] not in ids:
            continue
        r = days.setdefault((e["shop"], e["exp_date"]), dict.fromkeys(keys0, 0.0))
        r["cash_exp" if e["paid_from"] == "CASH" else "bank_exp"] += e["amount"]
    rows, by_shop = [], {}
    for (shop, day) in sorted(days, key=lambda k: (k[0].lower(), k[1])):
        r = {k: _r(v) for k, v in days[(shop, day)].items()}
        r.update(shop=shop, day=day, handover=_r(r["cash"] - r["cash_exp"]))
        by_shop.setdefault(shop, []).append(r)
    keys = keys0 + ("handover",)
    for shop, lst in by_shop.items():
        rows += lst
        if len(lst) > 1 or len(by_shop) > 1:
            rows.append({"shop": f"{shop} — total", "day": "", "_subtotal": True,
                         **{k: _r(sum(x[k] for x in lst)) for k in keys}})
    allr = [r for r in rows if not r.get("_subtotal")]
    T = {k: _r(sum(r[k] for r in allr)) for k in keys}
    return {"columns": [("day", "Date", "date", 90), ("shop", "Shop", "text", 170), ("cash", "Cash", "money", 105),
                        ("card", "Card / Bank", "money", 105), ("cheque", "Cheques", "money", 100),
                        ("credit", "Customer Credit", "money", 110), ("total", "Total Sales", "money", 110),
                        ("cash_exp", "Cash Expenses", "money", 110), ("bank_exp", "Bank Expenses", "money", 105),
                        ("handover", "Net Cash Handover", "money", 125)],
            "rows": rows,
            "summary": [("Cash Sales", T["cash"], "money"), ("Card / Bank", T["card"], "money"),
                        ("Cheques", T["cheque"], "money"), ("Customer Credit", T["credit"], "money"),
                        ("Shop Expenses", _r(T["cash_exp"] + T["bank_exp"]), "money"),
                        ("Net Cash to Hand Over", T["handover"], "money")],
            "note": "Net Cash Handover = Cash Sales − expenses paid from shop cash (petty cash)."}


def report_expenses(flt):
    ids = {s["id"] for s in _shop_list(flt)}
    rows = get_expenses(flt.get("shop_id"), flt.get("d1"), flt.get("d2"), session_id=flt.get("session_id"))
    rows = [dict(r, paid=PAID_FROM.get(r["paid_from"], r["paid_from"])) for r in reversed(rows) if r["shop_id"] in ids]
    cats = {}
    for r in rows:
        cats[r["category"]] = cats.get(r["category"], 0) + r["amount"]
    return {"columns": [("exp_date", "Date", "date", 90), ("exp_no", "Exp. No.", "text", 95),
                        ("shop", "Shop", "text", 150), ("shop_session_number", "Session", "text", 125),
                        ("category", "Category", "text", 130), ("description", "Description", "text", 200),
                        ("paid", "Paid From", "text", 140), ("amount", "Amount (Rs.)", "money", 105)],
            "rows": rows,
            "summary": [("Expenses", len(rows), "int"), ("Total (Rs.)", _r(sum(r["amount"] for r in rows)), "money")]
                       + [(c, _r(v), "money") for c, v in sorted(cats.items(), key=lambda x: -x[1])][:6]}


def get_inward_dates(shop_id=None, year=None, month=None):
    """{'YYYY-MM-DD': {'count', 'warehouse', 'supplier', 'kg', 'transit_kg'}} — days that had a stock inward
    (for the calendar highlights). shop_id None = all own shops."""
    sql = """SELECT i.inward_date AS d, COUNT(*) AS n,
                    SUM(CASE WHEN i.source = 'WAREHOUSE' THEN 1 ELSE 0 END) AS wh,
                    SUM(CASE WHEN i.source = 'SUPPLIER' THEN 1 ELSE 0 END) AS sup,
                    ROUND(SUM(i.total_kg), 3) AS kg, ROUND(SUM(i.transit_kg), 3) AS tr,
                    ROUND(COALESCE(SUM((SELECT SUM(quantity_kg) FROM own_shop_inward_items it
                                        WHERE it.inward_id = i.id AND it.unit_type_at_time = 'Packet')), 0), 3) AS pkt
             FROM own_shop_inwards i JOIN shops sh ON sh.id = i.shop_id WHERE sh.is_own_shop = 1"""
    p = []
    if shop_id:
        sql += " AND i.shop_id = ?"
        p.append(shop_id)
    if year and month:
        sql += " AND substr(i.inward_date, 1, 7) = ?"
        p.append(f"{int(year):04d}-{int(month):02d}")
    sql += " GROUP BY i.inward_date"
    with get_connection() as conn:
        return {r["d"]: {"count": r["n"], "warehouse": r["wh"], "supplier": r["sup"], "kg": r["kg"] or 0,
                         "pkt": r["pkt"] or 0, "transit_kg": r["tr"] or 0} for r in conn.execute(sql, p).fetchall()}


def report_inward(flt):
    """Shop Stock Inward Report — one row per product line of every inward (kept apart from session sales)."""
    w, p = _filter(flt, "i", "inward_date")
    ids = {s["id"] for s in _shop_list(flt)}
    with get_connection() as conn:
        rows = [dict(r) for r in conn.execute(
            f"""SELECT i.inward_date, i.inward_no, i.shop_id, sh.name AS shop, i.source,
                       COALESCE(su.name, '') AS supplier, pi.grn_no, ss.shop_session_number AS session,
                       it.product_id, p.name AS pname, COALESCE(it.packed_kg, it.quantity_kg) AS packed_kg,
                       it.quantity_kg AS actual_kg, it.transit_kg, it.transit_value, it.unit_cost, it.line_total,
                       COALESCE(it.unit_type_at_time, p.unit_type, 'KG') AS _unit
                FROM own_shop_inward_items it JOIN own_shop_inwards i ON i.id = it.inward_id
                JOIN shops sh ON sh.id = i.shop_id JOIN products p ON p.product_id = it.product_id
                LEFT JOIN suppliers su ON su.id = i.supplier_id
                LEFT JOIN purchase_invoices pi ON pi.id = i.invoice_id
                LEFT JOIN own_shop_sessions ss ON ss.id = i.own_shop_session_id
                WHERE 1 = 1 {w} ORDER BY i.inward_date, sh.name COLLATE NOCASE, i.id, it.id""", p).fetchall()]
    rows = [r for r in rows if r["shop_id"] in ids]
    for r in rows:
        r["source_label"] = ("Main Warehouse" if r["source"] == "WAREHOUSE"
                             else f"Supplier — {r['supplier']}" + (f" ({r['grn_no']})" if r["grn_no"] else ""))
        r["product"] = f'{r["product_id"]} {r["pname"]}'
        r["packed_disp"] = r["packed_kg"] if r["source"] == "WAREHOUSE" else None
    wh = [r for r in rows if r["source"] == "WAREHOUSE"]
    sup = [r for r in rows if r["source"] == "SUPPLIER"]
    q = lambda lst, k: _mix(sum(r[k] or 0 for r in lst), sum(r[k] or 0 for r in lst if db.is_packet(r["_unit"])))
    return {"columns": [("inward_date", "Date", "date", 90), ("shop", "Shop", "text", 110),
                        ("inward_no", "Inward No", "text", 90), ("source_label", "Source", "text", 150),
                        ("product", "Product", "text", 190), ("packed_disp", "Packed to Lorry", "kg", 150),
                        ("actual_kg", "Actual Brought", "kg", 145), ("transit_kg", "Transit", "kg", 95),
                        ("transit_value", "Transit Rs.", "money", 100), ("unit_cost", "Cost Rate", "money", 95),
                        ("line_total", "Total Stock Value Rs.", "money", 165)],
            "rows": rows,
            "summary": [("Deliveries", len({r["inward_no"] for r in rows}), "int"),
                        ("From Warehouse", q(wh, "actual_kg"), "kg"),
                        ("From Suppliers", q(sup, "actual_kg"), "kg"),
                        ("Packed to Lorry", q(wh, "packed_kg"), "kg"),
                        ("Transit Variance", q(wh, "transit_kg"), "kg"),
                        ("Transit Variance (Rs.)", _r(sum(r["transit_value"] for r in wh)), "money"),
                        ("Total Stock Value (Rs.)", _r(sum(r["line_total"] for r in rows)), "money")],
            "note": "Stock inward only — never counted in Day Sales or Day P&L. Transit Variance = "
                    "Packed to Lorry − Actual Brought to Shop, valued at buying price (a warehouse/transport "
                    "loss, not the shopkeeper's)."}


def report_handover(flt):
    """Shop Day Cash Handover — one row per shop working day."""
    rows = []
    with get_connection() as conn:
        emps = {r[0]: f"{r[1]} {r[2]}" for r in conn.execute("SELECT id, emp_code, full_name FROM employees")} \
            if conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'employees'").fetchone() else {}
        for s in _sessions_for(flt):
            o = s["id"]
            sb = _sales_block(conn, " AND ss.own_shop_session_id = ?", [o])
            ex = conn.execute("""SELECT COALESCE(SUM(CASE WHEN paid_from = 'CASH' THEN amount END), 0)
                                 FROM own_shop_expenses WHERE own_shop_session_id = ?""", (o,)).fetchone()[0]
            x = conn.execute("SELECT * FROM shop_cash_shortages WHERE own_shop_session_id = ?", (o,)).fetchone()
            closed = s["status"] == "Closed"
            total = sb["net"]
            expected = _r(sb["cash"] - ex)
            short = _r(x["shortage"]) if x else 0.0
            ded = _r(x["deduct_amount"]) if x and x["charged"] else 0.0
            if x:
                decision = (f"Charged to salary ({x['shortage_no']}, {x['status'].title()})" if x["charged"]
                            else f"Not charged — waived ({x['shortage_no']})")
            elif closed and (s["cash_variance"] or 0) > 0.004:
                decision = "Cash over"
            else:
                decision = ("Holiday - no entries" if s["day_status"] == "Holiday" else "Balanced") if closed \
                    else "Day open"
            rows.append({
                "shop": s.get("shop", ""), "session": s["day"], "start": s["start_datetime"][:16],
                "end": (s["end_datetime"] or "")[:16] or "open", "status": s["day_label"],
                "keeper": emps.get(s.get("shopkeeper_employee_id") or (x["employee_id"] if x else None), ""),
                "total": _r(total), "card": _r(sb["card"]), "cheque": _r(sb["cheque"]), "credit": _r(sb["credit"]),
                "cash": _r(sb["cash"]), "cash_exp": _r(ex), "owed": _r(total - ex), "expected": expected,
                "handed": s["counted_cash"] if closed and s["counted_cash"] is not None else "",
                "over": _r(s["cash_variance"]) if closed and (s["cash_variance"] or 0) > 0.004 else 0.0,
                "shortage": short, "decision": decision, "deducted": ded, "unrecovered": _r(short - ded)})
    keys = ("total", "card", "cheque", "credit", "cash", "cash_exp", "owed", "expected", "over", "shortage",
            "deducted", "unrecovered")
    T = {k: _r(sum(r[k] for r in rows)) for k in keys}
    T["handed"] = _r(sum(r["handed"] for r in rows if r["handed"] != ""))
    if len(rows) > 1:
        rows.append({"shop": "TOTAL", "session": f"{len(rows)} days", "_subtotal": True, **T})
    return {"columns": [("shop", "Shop", "text", 120), ("session", "Date", "date", 95),
                        ("status", "Day Status", "text", 120), ("keeper", "Shopkeeper", "text", 150), ("total", "Total Day Sales", "money", 115),
                        ("card", "Card / Bank", "money", 95), ("cheque", "Cheques", "money", 90),
                        ("credit", "Customer Credit", "money", 100), ("cash", "Cash Sales", "money", 100),
                        ("cash_exp", "Shop Cash Expenses", "money", 105), ("owed", "Total Owed to Manager", "money", 120),
                        ("expected", "Expected Cash", "money", 105), ("handed", "Cash Handed Over", "money", 105),
                        ("over", "Cash Over", "money", 85), ("shortage", "Actual Cash Shortage", "money", 115),
                        ("decision", "Manager Decision", "text", 210),
                        ("deducted", "Deducted from Salary", "money", 115),
                        ("unrecovered", "Unrecovered / Waived", "money", 115)],
            "rows": rows,
            "summary": [("Shop days", len([r for r in rows if not r.get("_subtotal")]), "int"),
                        ("Total Day Sales", T["total"], "money"), ("Expected Cash", T["expected"], "money"),
                        ("Cash Handed Over", T["handed"], "money"), ("Actual Cash Shortage", T["shortage"], "money"),
                        ("Charged to Salary", T["deducted"], "money"),
                        ("Unrecovered / Waived", T["unrecovered"], "money")],
            "note": "Total Owed to Manager = Total Day Sales − shop cash expenses (card / bank, cheques and credit "
                    "are not in the drawer). Expected Cash = Cash Sales − shop cash expenses. Actual Cash Shortage = "
                    "Expected − Handed Over; the manager decides how much (if any) is deducted from the shopkeeper's "
                    "salary in Staff & Payroll — the rest is an unrecovered shop cash variance."}


def report_session_sales(flt):
    """Day Sales & Closing Stock — per product per shop day: Available − Closing = Sold × Day Price."""
    rows = []
    for s in _sessions_for(flt):
        d = get_session_sales(s["shop_id"], s["id"])
        for l in d["lines"]:
            if l["closing"] is None and not d["frozen"]:
                continue
            rows.append({"shop": s.get("shop", ""), "session": s["day"],
                         "status": s["day_label"] if d["frozen"] else "Open (draft)", "product":
                         f'{l["product_id"]} {l["product"]}', "product_id": l["product_id"],
                         "_unit": db.norm_unit(l.get("unit_type")), "available": l["available"], "closing": l["closing"],
                         "sold": l["sold"], "billed": l["billed_kg"] or 0, "price": l["price"], "value": l["value"],
                         "cost": _r((l["sold"] or 0) * (l["buying_price"] or 0)),
                         "gp": _r((l["value"] or 0) - (l["sold"] or 0) * (l["buying_price"] or 0))})
    T = {k: _mix(sum(r[k] or 0 for r in rows), sum(r[k] or 0 for r in rows if db.is_packet(r["_unit"])))
         for k in ("available", "closing", "sold", "billed")}
    T.update({k: _r(sum(r[k] or 0 for r in rows)) for k in ("value", "cost", "gp")})
    if len(rows) > 1:
        rows.append({"shop": "TOTAL", "session": "", "product": f"{len(rows)} line(s)", "_subtotal": True, **T})
    return {"columns": [("shop", "Shop", "text", 120), ("session", "Date", "date", 95),
                        ("status", "Day Status", "text", 120), ("product", "Product", "text", 170),
                        ("available", "Available Day Stock", "kg", 125),
                        ("closing", "Closing Physical Stock", "kg", 125),
                        ("sold", "Calculated Sold", "kg", 110), ("billed", "of which on Bills", "kg", 110),
                        ("price", "Selling Price", "money", 110), ("value", "Product Sale Value", "money", 120),
                        ("cost", "Cost of Goods", "money", 105), ("gp", "Gross Profit", "money", 100)],
            "rows": rows,
            "summary": [("Available", T["available"], "kg"), ("Closing", T["closing"], "kg"),
                        ("Sold", T["sold"], "kg"), ("Total Day Sales", T["value"], "money"),
                        ("Gross Profit", T["gp"], "money")],
            "note": "Available Day Stock = Opening + Inward − Adjustments / Wastage. Sold = Available − Closing "
                    "Physical Stock. Sale Value = Sold × Day Selling Price (kg already on Customer Bills keep "
                    "their bill value). The Closing Physical Stock becomes the next day's Opening Stock."}


def inward_report_part(flt, source):
    """Shop Stock Inward Report split by source (Month-End): 'WAREHOUSE' dispatches with packed / actual /
    transit variance, or 'SUPPLIER' direct deliveries with the supplier GRN and cost."""
    base = report_inward(flt)
    rows = [r for r in base["rows"] if r["source"] == source]
    q = lambda k: _mix(sum(r[k] or 0 for r in rows), sum(r[k] or 0 for r in rows if db.is_packet(r["_unit"])))
    if source == "WAREHOUSE":
        cols = [("inward_date", "Date", "date", 90), ("shop", "Shop", "text", 120), ("inward_no", "Inward No", "text", 90),
                ("product", "Product", "text", 170), ("packed_kg", "Packed to Lorry", "kg", 125),
                ("actual_kg", "Actual Brought to Shop", "kg", 140), ("transit_kg", "Transit Variance", "kg", 120),
                ("unit_cost", "Buying Price at Time", "money", 120), ("transit_value", "Transit Variance (Rs.)", "money", 125),
                ("line_total", "Stock Value Received (Rs.)", "money", 140)]
        summary = [("Dispatches", len({r["inward_no"] for r in rows}), "int"),
                   ("Packed to Lorry", q("packed_kg"), "kg"),
                   ("Actual Brought", q("actual_kg"), "kg"),
                   ("Transit Variance", q("transit_kg"), "kg"),
                   ("Transit Variance (Rs.)", _r(sum(r["transit_value"] for r in rows)), "money"),
                   ("Stock Value (Rs.)", _r(sum(r["line_total"] for r in rows)), "money")]
        note = ("Main Warehouse dispatches: Packed to Lorry left Main Stock, only Actual Brought entered the shop. "
                "Transit Variance = Packed − Actual at the buying price saved on the dispatch.")
    else:
        cols = [("inward_date", "Date", "date", 90), ("shop", "Shop", "text", 120), ("inward_no", "Inward No", "text", 90),
                ("supplier", "Supplier", "text", 150), ("grn_no", "GRN", "text", 90), ("product", "Product", "text", 170),
                ("actual_kg", "Received", "kg", 105), ("unit_cost", "Unit Cost", "money", 115),
                ("line_total", "Value (Rs.)", "money", 115)]
        summary = [("Deliveries", len({r["inward_no"] for r in rows}), "int"),
                   ("Received", q("actual_kg"), "kg"),
                   ("Value (Rs.)", _r(sum(r["line_total"] for r in rows)), "money")]
        note = "Direct supplier deliveries into the shop (each has a supplier GRN payable in Finance)."
    return {"columns": cols, "rows": rows, "summary": summary, "note": note}


def report_salary_deductions(flt):
    """Own Shop cash shortages and the manager's decision (charged to the shopkeeper's salary or waived)."""
    sql = """SELECT x.*, sh.name AS shop, s.shop_session_number AS session, e.emp_code, e.full_name
             FROM shop_cash_shortages x JOIN shops sh ON sh.id = x.shop_id
             JOIN own_shop_sessions s ON s.id = x.own_shop_session_id
             LEFT JOIN employees e ON e.id = x.employee_id WHERE 1 = 1"""
    p = []
    if flt.get("session_id"):
        sql += " AND x.own_shop_session_id = ?"
        p.append(flt["session_id"])
    else:
        for cond, v in (("x.shop_id = ?", flt.get("shop_id")), ("x.shortage_date >= ?", flt.get("d1")),
                        ("x.shortage_date <= ?", flt.get("d2"))):
            if v:
                sql += " AND " + cond
                p.append(v)
    with get_connection() as conn:
        try:
            rows = [dict(r) for r in conn.execute(sql + " ORDER BY x.shortage_date, x.id", p).fetchall()]
        except Exception:
            rows = []
    for r in rows:
        r["keeper"] = f'{r["emp_code"]} {r["full_name"]}' if r["emp_code"] else ""
        r["decision"] = "Charged to salary" if r["charged"] else "Not charged (waived)"
        r["deducted"] = _r(r["deduct_amount"]) if r["charged"] else 0.0
        r["unrecovered"] = _r(r["shortage"] - r["deducted"])
        r["payroll"] = {"PENDING": "Pending — next payroll", "DEDUCTED": f"Deducted ({r['settled_month'] or ''})",
                        "WAIVED": "—"}.get(r["status"], r["status"])
    return {"columns": [("shortage_date", "Date", "date", 90), ("shortage_no", "Shortage No.", "text", 95),
                        ("shop", "Shop", "text", 120),
                        ("keeper", "Shopkeeper", "text", 150), ("expected_cash", "Expected Cash", "money", 105),
                        ("handed_over", "Actual Handed Over", "money", 115), ("shortage", "Actual Cash Shortage", "money", 120),
                        ("decision", "Manager Decision", "text", 140),
                        ("deducted", "Manager-Approved Salary Deduction", "money", 160),
                        ("unrecovered", "Unrecovered / Waived", "money", 120), ("payroll", "Payroll", "text", 140),
                        ("reason", "Reason / Note", "text", 180)],
            "rows": rows,
            "summary": [("Shortages", len(rows), "int"),
                        ("Actual Shortage (Rs.)", _r(sum(r["shortage"] for r in rows)), "money"),
                        ("Sent to Payroll (Rs.)", _r(sum(r["deducted"] for r in rows)), "money"),
                        ("Unrecovered (Rs.)", _r(sum(r["unrecovered"] for r in rows)), "money")],
            "note": "Manager-approved deductions go to Staff & Payroll under the shopkeeper's monthly deductions."}


REPORTS = {"Shop Daily Summary": report_session_summary,
           "Stock Balancing by Product": report_stock_balance,
           "Shop Sales & Profit": report_sales_profit,
           "Shop Finance & Cash Balancing": report_finance,
           "Shop Stock & Movement Log": report_movements,
           "Shop Expense Breakdown": report_expenses,
           "Shop Stock Inward Report": report_inward,
           "Shop Day Cash Handover": report_handover,
           "Day Sales & Closing Stock": report_session_sales}


def run_report(name, flt):
    """Run one report; session reports get the session number and duration as their header."""
    import clean_report
    res = REPORTS[name](flt)
    _unit_rows(res.get("rows") or [])          # product rows show 15.500 kg / 50 pkt
    res = clean_report.trim(res, "os", name)
    if flt.get("session_id"):
        res["header"] = session_header(flt["session_id"])
    return res
