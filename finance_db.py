"""Finance & Accounts — database layer (same SQLite file as the inventory app).

Money in  (shops):     shop_receipts (+ allocations to bills)  -> credit in shop_ledger
Money out (suppliers): supplier_payments (+ allocations to GRNs)
Cheques (both ways):   cheques  — PENDING -> CLEARED, or BOUNCED (the payment is reversed)

'Due' is never stored as a payment: it is simply what is left unpaid.
  bill due     = bill net total - returns - receipts allocated to it (bounced ones don't count)
  GRN payable  = invoice total - payments allocated to it (bounced ones don't count)
"""

from datetime import date

import database as db
from database import ValidationError, get_connection, _next_code

METHODS = ("CASH", "CHEQUE")
PAY_METHODS = {"Cash": "CASH", "Cheque": "CHEQUE", "Bank Transfer": "BANK"}
METHOD_LABEL = {v: k for k, v in PAY_METHODS.items()}
DEFAULT_EXPENSE_CATEGORIES = ["Electricity / Current Bill", "Water Bill", "Staff Food / Meals", "Fuel / Transport",
                              "Personal / Misc"]
EPS = 0.005


def init(conn):
    """Create the finance tables (called from database.init_db)."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS cheques (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            direction     TEXT    NOT NULL CHECK (direction IN ('IN', 'OUT')),   -- IN from shops, OUT to suppliers
            cheque_no     TEXT    NOT NULL,
            bank          TEXT    NOT NULL,
            cheque_date   TEXT    NOT NULL,                  -- maturity / banking date
            amount        REAL    NOT NULL CHECK (amount > 0),
            shop_id       INTEGER REFERENCES shops(id),
            supplier_id   INTEGER REFERENCES suppliers(id),
            status        TEXT    NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING', 'CLEARED', 'BOUNCED')),
            entry_date    TEXT    NOT NULL,                  -- date received / issued
            status_date   TEXT,                              -- date cleared / bounced
            status_note   TEXT    NOT NULL DEFAULT '',
            created_at    TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
        );
        CREATE INDEX IF NOT EXISTS idx_cheques_status ON cheques(direction, status, cheque_date);

        CREATE TABLE IF NOT EXISTS shop_receipts (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            receipt_no    TEXT    NOT NULL UNIQUE,           -- RCP-00001
            shop_id       INTEGER NOT NULL REFERENCES shops(id),
            receipt_date  TEXT    NOT NULL,
            method        TEXT    NOT NULL CHECK (method IN ('CASH', 'CHEQUE')),
            amount        REAL    NOT NULL CHECK (amount > 0),
            cheque_id     INTEGER REFERENCES cheques(id),
            status        TEXT    NOT NULL DEFAULT 'OK' CHECK (status IN ('OK', 'BOUNCED')),
            notes         TEXT    NOT NULL DEFAULT '',
            created_at    TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
        );
        CREATE TABLE IF NOT EXISTS shop_receipt_allocations (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            receipt_id    INTEGER NOT NULL REFERENCES shop_receipts(id) ON DELETE CASCADE,
            order_id      INTEGER NOT NULL REFERENCES sales_orders(id),
            amount        REAL    NOT NULL CHECK (amount > 0)
        );
        CREATE INDEX IF NOT EXISTS idx_rcpt_alloc_order ON shop_receipt_allocations(order_id);

        CREATE TABLE IF NOT EXISTS supplier_payments (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            payment_no    TEXT    NOT NULL UNIQUE,           -- PAY-00001
            supplier_id   INTEGER NOT NULL REFERENCES suppliers(id),
            payment_date  TEXT    NOT NULL,
            method        TEXT    NOT NULL CHECK (method IN ('CASH', 'CHEQUE')),
            amount        REAL    NOT NULL CHECK (amount > 0),
            cheque_id     INTEGER REFERENCES cheques(id),
            status        TEXT    NOT NULL DEFAULT 'OK' CHECK (status IN ('OK', 'BOUNCED')),
            notes         TEXT    NOT NULL DEFAULT '',
            created_at    TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
        );
        CREATE TABLE IF NOT EXISTS supplier_payment_allocations (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            payment_id    INTEGER NOT NULL REFERENCES supplier_payments(id) ON DELETE CASCADE,
            invoice_id    INTEGER NOT NULL REFERENCES purchase_invoices(id),
            amount        REAL    NOT NULL CHECK (amount > 0)
        );
        CREATE INDEX IF NOT EXISTS idx_pay_alloc_inv ON supplier_payment_allocations(invoice_id);

        CREATE TABLE IF NOT EXISTS expense_categories (
            id      INTEGER PRIMARY KEY AUTOINCREMENT,
            name    TEXT    NOT NULL UNIQUE COLLATE NOCASE
        );
        CREATE TABLE IF NOT EXISTS expenses (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            expense_no    TEXT    NOT NULL UNIQUE,           -- EXP-00001
            expense_date  TEXT    NOT NULL,
            category_id   INTEGER NOT NULL REFERENCES expense_categories(id),
            amount        REAL    NOT NULL CHECK (amount > 0),
            method        TEXT    NOT NULL CHECK (method IN ('CASH', 'CHEQUE', 'BANK')),
            cheque_id     INTEGER REFERENCES cheques(id),
            notes         TEXT    NOT NULL DEFAULT '',
            created_at    TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
        );
        CREATE INDEX IF NOT EXISTS idx_expenses_date ON expenses(expense_date);

        CREATE TABLE IF NOT EXISTS loans (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            loan_no         TEXT    NOT NULL UNIQUE,         -- LN-001
            name            TEXT    NOT NULL,                -- bank / loan name
            principal       REAL    NOT NULL CHECK (principal > 0),
            installment     REAL    NOT NULL CHECK (installment > 0),
            months          INTEGER NOT NULL CHECK (months > 0),
            first_due_date  TEXT    NOT NULL,                -- date of installment no. 1
            notes           TEXT    NOT NULL DEFAULT '',
            created_at      TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
        );
        CREATE TABLE IF NOT EXISTS loan_payments (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            payment_no      TEXT    NOT NULL UNIQUE,         -- LNP-00001
            loan_id         INTEGER NOT NULL REFERENCES loans(id),
            installment_no  INTEGER NOT NULL,
            pay_date        TEXT    NOT NULL,
            amount          REAL    NOT NULL CHECK (amount > 0),
            method          TEXT    NOT NULL CHECK (method IN ('CASH', 'CHEQUE', 'BANK')),
            cheque_id       INTEGER REFERENCES cheques(id),
            notes           TEXT    NOT NULL DEFAULT '',
            created_at      TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
            UNIQUE (loan_id, installment_no)
        );
        """
    )
    db._add_column(conn, "cheques", "payee", "TEXT NOT NULL DEFAULT ''")   # expense / loan cheques
    for name in DEFAULT_EXPENSE_CATEGORIES:
        conn.execute("INSERT OR IGNORE INTO expense_categories (name) VALUES (?)", (name,))
    db._add_column(conn, "sales_orders", "settled_at", "TEXT")      # when finance first processed the bill
    # Sessions: money recorded is tagged with the session that was active at the time
    for t in ("shop_receipts", "supplier_payments", "loan_payments"):
        db._add_column(conn, t, "session_id", "INTEGER REFERENCES sessions(id)")
    # Dual-mode expenses: SESSION (linked to one session) or MONTHLY overhead (period_month = YYYY-MM)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(expenses)")}
    db._add_column(conn, "expenses", "allocation", "TEXT NOT NULL DEFAULT 'MONTHLY'")
    db._add_column(conn, "expenses", "session_id", "INTEGER REFERENCES sessions(id)")
    db._add_column(conn, "expenses", "period_month", "TEXT")
    # a CASH Current Session Expense paid out of a route's collected cash (fuel, etc.) — reduces that route's
    # Expected Cash to Hand Over. NULL + the session has one route → that route.
    db._add_column(conn, "expenses", "route_id", "INTEGER REFERENCES routes(id)")
    if "period_month" not in cols:     # expenses saved before this version become monthly overheads
        conn.execute("UPDATE expenses SET allocation = 'MONTHLY', period_month = substr(expense_date, 1, 7)")
    # Bank loans: monthly due day, late-penalty rules, penalty paid per installment, pre-system installments
    for col, typ in (("due_day", "INTEGER"), ("grace_day", "INTEGER"), ("penalty_amount", "REAL NOT NULL DEFAULT 0"),
                     ("penalty_type", "TEXT NOT NULL DEFAULT 'AMT'"), ("penalty_freq", "TEXT NOT NULL DEFAULT 'ONCE'")):
        db._add_column(conn, "loans", col, typ)
    for col, typ in (("penalty", "REAL NOT NULL DEFAULT 0"), ("penalty_calc", "REAL"),
                     ("pre_system", "INTEGER NOT NULL DEFAULT 0"), ("due_date", "TEXT")):
        db._add_column(conn, "loan_payments", col, typ)
    # Balance-sheet cash movements that are NOT income / expenses (never in the P&L):
    # staff loan disbursements (OUT) and staff loan direct repayments (IN)
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS finance_cash_flows (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            flow_no     TEXT    NOT NULL UNIQUE,                 -- CF-00001
            flow_date   TEXT    NOT NULL,
            direction   TEXT    NOT NULL CHECK (direction IN ('IN', 'OUT')),
            kind        TEXT    NOT NULL,                        -- STAFF_LOAN_DISBURSEMENT / STAFF_LOAN_REPAYMENT
            method      TEXT    NOT NULL CHECK (method IN ('CASH', 'BANK', 'CHEQUE')),
            amount      REAL    NOT NULL CHECK (amount > 0),
            cheque_id   INTEGER REFERENCES cheques(id),
            party       TEXT    NOT NULL DEFAULT '',             -- employee name
            reference   TEXT    NOT NULL DEFAULT '',             -- loan / repayment number
            notes       TEXT    NOT NULL DEFAULT '',
            status      TEXT    NOT NULL DEFAULT 'OK' CHECK (status IN ('OK', 'BOUNCED')),
            session_id  INTEGER REFERENCES sessions(id),
            created_at  TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
        );
        CREATE INDEX IF NOT EXISTS idx_cash_flows_date ON finance_cash_flows(flow_date);
    """)
    # Route Cash Handover: the SR's physical cash vs the cash expected from the route's settlements
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS route_cash_handovers (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            handover_no    TEXT    NOT NULL UNIQUE,                 -- RCH-00001
            session_id     INTEGER NOT NULL REFERENCES sessions(id),
            route_id       INTEGER NOT NULL REFERENCES routes(id),
            trip_id        INTEGER REFERENCES route_trips(id),
            sr_id          INTEGER REFERENCES sales_reps(id),
            handover_date  TEXT    NOT NULL,
            period_month   TEXT    NOT NULL,                        -- YYYY-MM (payroll month it belongs to)
            bills_cash     REAL    NOT NULL DEFAULT 0,              -- cash on this session's bills of the route
            old_due_cash   REAL    NOT NULL DEFAULT 0,              -- cash collected on older dues of the route
            expected_cash  REAL    NOT NULL,
            handed_over    REAL    NOT NULL,
            shortage       REAL    NOT NULL DEFAULT 0,              -- actual cash shortage (0 if handed >= expected)
            cash_over      REAL    NOT NULL DEFAULT 0,
            charged        INTEGER NOT NULL DEFAULT 0,              -- 1 = charged to the SR's salary
            deduct_amount  REAL    NOT NULL DEFAULT 0,              -- approved SR salary deduction
            status         TEXT    NOT NULL DEFAULT 'NONE'
                           CHECK (status IN ('NONE', 'PENDING', 'DEDUCTED', 'WAIVED')),
            settled_month  TEXT,
            include_old_due INTEGER NOT NULL DEFAULT 1,             -- old-due cash counted in Expected?
            notes          TEXT    NOT NULL DEFAULT '',
            created_at     TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
            updated_at     TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
            UNIQUE (session_id, route_id)
        );
    """)
    db._add_column(conn, "route_cash_handovers", "expense_cash", "REAL NOT NULL DEFAULT 0")   # expenses taken off


def _active_session_id(conn):
    r = conn.execute("SELECT id FROM sessions WHERE status = 'ACTIVE'").fetchone()
    return r[0] if r else None


ALLOCATIONS = {"Current Session Expense": "SESSION", "Monthly Overhead Expense": "MONTHLY"}
ALLOCATION_LABEL = {v: k for k, v in ALLOCATIONS.items()}


def month_label(ym):
    """'2026-11' -> '11-2026' (how periods are shown)."""
    return f"{ym[5:7]}-{ym[:4]}" if ym and len(ym) >= 7 else (ym or "")


def parse_month(text):
    """'11-2026' / '2026-11' / '11/2026' -> '2026-11'."""
    t = (text or "").strip().replace("/", "-")
    parts = t.split("-")
    try:
        if len(parts) == 2:
            a, b = parts
            if len(a) == 4:
                y, m = int(a), int(b)
            else:
                m, y = int(a), int(b)
            if 1 <= m <= 12 and 2000 <= y <= 2100:
                return f"{y:04d}-{m:02d}"
    except ValueError:
        pass
    raise ValidationError("Month must be in the format MM-YYYY (e.g. 11-2026).")


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def _money(v, what="Amount"):
    try:
        v = round(float(str(v).replace(",", "").strip() or 0), 2)
    except ValueError:
        raise ValidationError(f"{what} must be a number.")
    if v < 0:
        raise ValidationError(f"{what} cannot be negative.")
    return v


def _clean_cheques(cheques, min_date=None, min_label="the bill / invoice date"):
    """Validate cheques: 6-digit number, registered bank, valid maturity date (not before min_date), amount > 0,
    and no number repeated for the same bank within this payment."""
    out, seen = [], set()
    for i, c in enumerate(cheques or [], 1):
        bank = (c.get("bank") or "").strip()
        tag = f"Cheque {i}" if len(cheques) > 1 else "Cheque"
        no = db.clean_cheque_no(c.get("cheque_no"), f"{tag}: Cheque number", "cheque_no")
        amt = _money(c.get("amount"), f"{tag} amount")
        if not bank:
            raise ValidationError(f"{tag}: choose the Bank from the list.", "bank")
        try:
            bank = db.resolve_bank(bank)
        except ValidationError as e:
            raise ValidationError(f"{tag}: {e}", "bank")
        db._check_date(c.get("cheque_date"), f"{tag}: Maturity date", "cheque_date")
        if min_date and c["cheque_date"] < min_date:
            raise ValidationError(f"{tag}: the maturity date {c['cheque_date']} can't be earlier than {min_label} "
                                  f"({min_date}).", "cheque_date")
        if amt <= 0:
            raise ValidationError(f"{tag}: amount must be more than 0.", "cheque_amount")
        if (bank, no) in seen:
            raise ValidationError(f"Cheque {no} of {bank} is entered twice.", "cheque_no")
        seen.add((bank, no))
        out.append({"cheque_no": no, "bank": bank, "cheque_date": c["cheque_date"], "amount": amt})
    return out


def check_cheque_duplicate(conn, direction, bank, cheque_no):
    """Block a cheque number that is already recorded for the same bank (in the same direction).
    A bounced cheque may be entered again (re-presented)."""
    r = conn.execute("""SELECT entry_date, status FROM cheques WHERE direction = ? AND bank = ? AND cheque_no = ?
                        AND status != 'BOUNCED'""", (direction, bank, cheque_no)).fetchone()
    if r:
        raise ValidationError(f"Cheque {cheque_no} of {bank} is already recorded (entered {r['entry_date']}, "
                              f"{r['status'].lower()}). Duplicate cheque numbers for the same bank aren't allowed.",
                              "cheque_no")
    if direction == "IN":
        r = conn.execute("""SELECT sale_no FROM own_shop_sales WHERE cheque_bank = ? AND cheque_no = ?
                            AND status = 'OK'""", (bank, cheque_no)).fetchone()
        if r:
            raise ValidationError(f"Cheque {cheque_no} of {bank} is already recorded on Own Shop sale {r[0]}.",
                                  "cheque_no")


def cheque_problem(direction, bank, cheque_no):
    """For screens: the duplicate-cheque message, or None if the number is free for that bank."""
    with get_connection() as conn:
        try:
            check_cheque_duplicate(conn, direction, bank, cheque_no)
        except ValidationError as e:
            return str(e)
    return None


def _payment_parts(cash, cheques, min_date=None, min_label="the bill / invoice date"):
    """[(method, amount, cheque_dict or None)] — cash first, then each cheque."""
    cash = _money(cash, "Cash amount")
    cqs = _clean_cheques(cheques, min_date, min_label)
    parts = ([("CASH", cash, None)] if cash > 0 else []) + [("CHEQUE", c["amount"], c) for c in cqs]
    return parts, round(cash + sum(c["amount"] for c in cqs), 2)


# --------------------------------------------------------------------------- #
# Shop side: bills, settlements, collections
# --------------------------------------------------------------------------- #
BILL_SQL = """
    SELECT so.id, so.bill_no, so.order_date, so.shop_id, sh.name AS shop, sh.shop_code, r.name AS route,
           so.route_id, so.net_total, so.settled_at, so.session_id,
           COALESCE((SELECT session_no FROM sessions WHERE id = so.session_id), '') AS session_no,
           COALESCE((SELECT SUM(value) FROM sales_return_items WHERE order_id = so.id), 0) AS returns,
           COALESCE((SELECT SUM(a.amount) FROM shop_receipt_allocations a JOIN shop_receipts rc ON rc.id = a.receipt_id
                     WHERE a.order_id = so.id AND rc.status = 'OK' AND rc.method = 'CASH'), 0) AS paid_cash,
           COALESCE((SELECT SUM(a.amount) FROM shop_receipt_allocations a JOIN shop_receipts rc ON rc.id = a.receipt_id
                     WHERE a.order_id = so.id AND rc.status = 'OK' AND rc.method = 'CHEQUE'), 0) AS paid_cheque,
           COALESCE((SELECT SUM(a.amount) FROM shop_receipt_allocations a JOIN shop_receipts rc ON rc.id = a.receipt_id
                     JOIN cheques c ON c.id = rc.cheque_id
                     WHERE a.order_id = so.id AND rc.status = 'OK' AND c.status = 'PENDING'), 0) AS cheque_pending
    FROM sales_orders so
    JOIN shops sh ON sh.id = so.shop_id
    JOIN routes r ON r.id = so.route_id
    WHERE so.status = 'DELIVERED'
"""


def _bill_row(r):
    r = dict(r)
    r["amount"] = round(r["net_total"] - r["returns"], 2)
    r["paid"] = round(r["paid_cash"] + r["paid_cheque"], 2)
    r["due"] = round(r["amount"] - r["paid"], 2)
    if not r["settled_at"]:
        r["fin_status"] = "Not settled"
    elif r["due"] <= EPS:
        r["fin_status"] = "Paid"
    elif r["paid"] > EPS:
        r["fin_status"] = "Part paid"
    else:
        r["fin_status"] = "Due"
    return r


def get_bills(date_from=None, date_to=None, route_id=None, shop_id=None, status=None, search="", session_id=None):
    """Finalized (reconciled) bills with what's been paid and what's due.
    status: None/'All', 'Not settled', 'Due' (anything still owing), 'Paid'."""
    sql, p = BILL_SQL, []
    if date_from:
        sql += " AND so.order_date >= ?"
        p.append(date_from)
    if date_to:
        sql += " AND so.order_date <= ?"
        p.append(date_to)
    if route_id:
        sql += " AND so.route_id = ?"
        p.append(route_id)
    if shop_id:
        sql += " AND so.shop_id = ?"
        p.append(shop_id)
    if session_id:
        sql += " AND so.session_id = ?"
        p.append(session_id)
    if search:
        sql += " AND (so.bill_no LIKE ? OR sh.name LIKE ?)"
        p += [f"%{search}%"] * 2
    sql += " ORDER BY so.order_date, so.bill_no"
    with get_connection() as conn:
        rows = [_bill_row(r) for r in conn.execute(sql, p).fetchall()]
    if status == "Not settled":
        rows = [r for r in rows if not r["settled_at"]]
    elif status == "Due":
        rows = [r for r in rows if r["due"] > EPS]
    elif status == "Paid":
        rows = [r for r in rows if r["due"] <= EPS]
    return rows


def get_bill(order_id):
    with get_connection() as conn:
        r = conn.execute(BILL_SQL + " AND so.id = ?", (order_id,)).fetchone()
    return _bill_row(r) if r else None


def _new_receipt(conn, shop_id, day, method, amount, cheque, notes):
    cheque_id = None
    if cheque:
        check_cheque_duplicate(conn, "IN", cheque["bank"], cheque["cheque_no"])
        cheque_id = conn.execute(
            """INSERT INTO cheques (direction, cheque_no, bank, cheque_date, amount, shop_id, entry_date)
               VALUES ('IN', ?, ?, ?, ?, ?, ?)""",
            (cheque["cheque_no"], cheque["bank"], cheque["cheque_date"], cheque["amount"], shop_id, day)).lastrowid
    no = _next_code(conn, "shop_receipts", "receipt_no", "RCP", 5)
    rid = conn.execute(
        """INSERT INTO shop_receipts (receipt_no, shop_id, receipt_date, method, amount, cheque_id, notes, session_id)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (no, shop_id, day, method, amount, cheque_id, notes, _active_session_id(conn))).lastrowid
    return rid, no, cheque_id


def _post_receipts(conn, shop_id, day, parts, bills, notes, ref_label):
    """Create receipts for each payment part and spread them over bills (oldest first).
    bills: list of dicts with id, bill_no, due (in the order to pay). Returns list of receipt numbers."""
    dues = [[b["id"], b["bill_no"], b["due"]] for b in bills if b["due"] > EPS]
    made = []
    for method, amount, cheque in parts:
        rid, no, _ = _new_receipt(conn, shop_id, day, method, amount, cheque, notes)
        left = amount
        applied = []
        for d in dues:
            if left <= EPS:
                break
            take = round(min(left, d[2]), 2)
            if take <= EPS:
                continue
            conn.execute("INSERT INTO shop_receipt_allocations (receipt_id, order_id, amount) VALUES (?, ?, ?)",
                         (rid, d[0], take))
            d[2] = round(d[2] - take, 2)
            left = round(left - take, 2)
            applied.append(d[1])
        desc = f"{'Cash' if method == 'CASH' else 'Cheque ' + cheque['cheque_no'] + ' (' + cheque['bank'] + ', ' + cheque['cheque_date'] + ')'}"
        desc += f" · {ref_label}: {', '.join(applied)}" if applied else ""
        conn.execute("""INSERT INTO shop_ledger (shop_id, entry_date, entry_type, reference, description, credit)
                        VALUES (?, ?, 'PAYMENT', ?, ?, ?)""", (shop_id, day, no, desc, amount))
        made.append(no)
    return made


def settle_bill(order_id, day, cash=0, cheques=None, notes=""):
    """Record how one bill was paid: cash + any number of cheques; the rest stays Due (credit)."""
    db._check_date(day)
    db.ensure_month_open(day, "This payment")
    b = get_bill(order_id)
    if not b:
        raise ValidationError("This bill isn't finalized (it must be route-reconciled first).")
    parts, total = _payment_parts(cash, cheques, b["order_date"], f"the bill date of {b['bill_no']}")
    if total > b["due"] + EPS:
        raise ValidationError(f"Payments (Rs. {total:,.2f}) are more than what is due on {b['bill_no']} "
                              f"(Rs. {b['due']:,.2f}).")
    with get_connection() as conn:
        nos = _post_receipts(conn, b["shop_id"], day, parts, [b], (notes or "").strip(), "for")
        conn.execute("UPDATE sales_orders SET settled_at = COALESCE(settled_at, datetime('now','localtime')) "
                     "WHERE id = ?", (order_id,))
    return {"receipts": nos, "paid": total, "due": round(b["due"] - total, 2), "bill_no": b["bill_no"]}


def receive_from_shop(shop_id, day, cash=0, cheques=None, notes=""):
    """Collection against a shop's old dues: applied to the oldest bills first."""
    db._check_date(day)
    db.ensure_month_open(day, "This payment")
    bills = get_bills(shop_id=shop_id, status="Due")
    parts, total = _payment_parts(cash, cheques, min((b["order_date"] for b in bills), default=None),
                                  "the oldest due bill date")
    if total <= 0:
        raise ValidationError("Enter a cash amount and/or at least one cheque.")
    due = round(sum(b["due"] for b in bills), 2)
    if total > due + EPS:
        raise ValidationError(f"This is more than the shop owes (Rs. {due:,.2f}).")
    with get_connection() as conn:
        nos = _post_receipts(conn, shop_id, day, parts, bills, (notes or "").strip(), "applied to")
        ids = [b["id"] for b in bills]
        if ids:
            conn.execute(f"UPDATE sales_orders SET settled_at = COALESCE(settled_at, datetime('now','localtime')) "
                         f"WHERE id IN ({','.join('?' * len(ids))})", ids)
    return {"receipts": nos, "paid": total, "due": round(due - total, 2)}


def get_shop_dues(route_id=None, search="", owing_only=False):
    """One row per shop: billed (finalized), paid, cheques waiting to clear, due."""
    bills = get_bills(route_id=route_id)
    shops = {}
    for b in bills:
        s = shops.setdefault(b["shop_id"], {"shop_id": b["shop_id"], "shop": b["shop"], "shop_code": b["shop_code"],
                                            "route": b["route"], "bills": 0, "amount": 0.0, "paid": 0.0,
                                            "pending": 0.0, "due": 0.0, "oldest_due": None, "unsettled": 0})
        s["bills"] += 1
        s["amount"] += b["amount"]
        s["paid"] += b["paid"]
        s["pending"] += b["cheque_pending"]
        s["due"] += b["due"]
        if not b["settled_at"]:
            s["unsettled"] += 1
        if b["due"] > EPS and (s["oldest_due"] is None or b["order_date"] < s["oldest_due"]):
            s["oldest_due"] = b["order_date"]
    rows = []
    for s in shops.values():
        for k in ("amount", "paid", "pending", "due"):
            s[k] = round(s[k], 2)
        if search and search.lower() not in f'{s["shop"]} {s["shop_code"]}'.lower():
            continue
        if owing_only and s["due"] <= EPS:
            continue
        rows.append(s)
    rows.sort(key=lambda s: (-s["due"], s["shop"].lower()))
    return rows


def get_shop_receipts(shop_id=None, order_id=None):
    sql = """SELECT rc.*, sh.name AS shop, c.cheque_no, c.bank, c.cheque_date, c.status AS cheque_status,
                    (SELECT GROUP_CONCAT(so.bill_no || ' ' || printf('%.2f', a.amount), ', ')
                       FROM shop_receipt_allocations a JOIN sales_orders so ON so.id = a.order_id
                      WHERE a.receipt_id = rc.id) AS applied
             FROM shop_receipts rc JOIN shops sh ON sh.id = rc.shop_id
             LEFT JOIN cheques c ON c.id = rc.cheque_id WHERE 1 = 1"""
    p = []
    if shop_id:
        sql += " AND rc.shop_id = ?"
        p.append(shop_id)
    if order_id:
        sql += " AND rc.id IN (SELECT receipt_id FROM shop_receipt_allocations WHERE order_id = ?)"
        p.append(order_id)
    sql += " ORDER BY rc.id DESC"
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(sql, p).fetchall()]


# --------------------------------------------------------------------------- #
# Supplier side: GRNs and payments
# --------------------------------------------------------------------------- #
GRN_SQL = """
    SELECT pi.id, pi.grn_no, pi.invoice_date, pi.supplier_id, s.name AS supplier, pi.supplier_invoice_no,
           pi.total_amount,
           COALESCE((SELECT SUM(a.amount) FROM supplier_payment_allocations a JOIN supplier_payments sp
                       ON sp.id = a.payment_id WHERE a.invoice_id = pi.id AND sp.status = 'OK'
                       AND sp.method = 'CASH'), 0) AS paid_cash,
           COALESCE((SELECT SUM(a.amount) FROM supplier_payment_allocations a JOIN supplier_payments sp
                       ON sp.id = a.payment_id WHERE a.invoice_id = pi.id AND sp.status = 'OK'
                       AND sp.method = 'CHEQUE'), 0) AS paid_cheque,
           COALESCE((SELECT SUM(a.amount) FROM supplier_payment_allocations a JOIN supplier_payments sp
                       ON sp.id = a.payment_id JOIN cheques c ON c.id = sp.cheque_id
                      WHERE a.invoice_id = pi.id AND sp.status = 'OK' AND c.status = 'PENDING'), 0) AS cheque_pending
    FROM purchase_invoices pi JOIN suppliers s ON s.id = pi.supplier_id
    WHERE 1 = 1
"""


def _grn_row(r):
    r = dict(r)
    r["paid"] = round(r["paid_cash"] + r["paid_cheque"], 2)
    r["due"] = round(r["total_amount"] - r["paid"], 2)
    r["fin_status"] = "Paid" if r["due"] <= EPS else ("Part paid" if r["paid"] > EPS else "Unpaid")
    return r


def get_grns(supplier_id=None, status=None, date_from=None, date_to=None, search=""):
    sql, p = GRN_SQL, []
    if supplier_id:
        sql += " AND pi.supplier_id = ?"
        p.append(supplier_id)
    if date_from:
        sql += " AND pi.invoice_date >= ?"
        p.append(date_from)
    if date_to:
        sql += " AND pi.invoice_date <= ?"
        p.append(date_to)
    if search:
        sql += " AND (pi.grn_no LIKE ? OR s.name LIKE ? OR pi.supplier_invoice_no LIKE ?)"
        p += [f"%{search}%"] * 3
    sql += " ORDER BY pi.invoice_date, pi.grn_no"
    with get_connection() as conn:
        rows = [_grn_row(r) for r in conn.execute(sql, p).fetchall()]
    if status == "Unpaid":
        rows = [r for r in rows if r["due"] > EPS]
    elif status == "Paid":
        rows = [r for r in rows if r["due"] <= EPS]
    return rows


def _new_supplier_payment(conn, supplier_id, day, method, amount, cheque, notes):
    cheque_id = None
    if cheque:
        check_cheque_duplicate(conn, "OUT", cheque["bank"], cheque["cheque_no"])
        cheque_id = conn.execute(
            """INSERT INTO cheques (direction, cheque_no, bank, cheque_date, amount, supplier_id, entry_date)
               VALUES ('OUT', ?, ?, ?, ?, ?, ?)""",
            (cheque["cheque_no"], cheque["bank"], cheque["cheque_date"], cheque["amount"], supplier_id, day)).lastrowid
    no = _next_code(conn, "supplier_payments", "payment_no", "PAY", 5)
    pid = conn.execute(
        """INSERT INTO supplier_payments (payment_no, supplier_id, payment_date, method, amount, cheque_id, notes,
                                          session_id)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (no, supplier_id, day, method, amount, cheque_id, notes, _active_session_id(conn))).lastrowid
    return pid, no


def pay_supplier(supplier_id, day, cash=0, cheques=None, notes="", invoice_id=None):
    """Pay a supplier. With invoice_id: only that GRN. Without: oldest unpaid GRNs first.
    Whatever isn't paid stays as Payable Due."""
    db._check_date(day)
    db.ensure_month_open(day, "This payment")
    grns = [g for g in get_grns(supplier_id=supplier_id, status="Unpaid")
            if invoice_id is None or g["id"] == invoice_id]
    parts, total = _payment_parts(cash, cheques, min((g["invoice_date"] for g in grns), default=None),
                                  "the GRN / invoice date")
    if total <= 0:
        raise ValidationError("Enter a cash amount and/or at least one cheque.")
    due = round(sum(g["due"] for g in grns), 2)
    if not grns:
        raise ValidationError("Nothing is owed on this GRN / supplier.")
    if total > due + EPS:
        raise ValidationError(f"This is more than what is owed (Rs. {due:,.2f}).")
    dues = [[g["id"], g["grn_no"], g["due"]] for g in grns]
    made = []
    with get_connection() as conn:
        for method, amount, cheque in parts:
            pid, no = _new_supplier_payment(conn, supplier_id, day, method, amount, cheque, (notes or "").strip())
            left = amount
            for d in dues:
                if left <= EPS:
                    break
                take = round(min(left, d[2]), 2)
                if take <= EPS:
                    continue
                conn.execute("INSERT INTO supplier_payment_allocations (payment_id, invoice_id, amount) "
                             "VALUES (?, ?, ?)", (pid, d[0], take))
                d[2] = round(d[2] - take, 2)
                left = round(left - take, 2)
            made.append(no)
    return {"payments": made, "paid": total, "due": round(due - total, 2)}


def get_supplier_payables(search="", owing_only=False):
    grns = get_grns()
    sups = {}
    for g in grns:
        s = sups.setdefault(g["supplier_id"], {"supplier_id": g["supplier_id"], "supplier": g["supplier"],
                                               "grns": 0, "total": 0.0, "paid": 0.0, "pending": 0.0, "due": 0.0,
                                               "oldest_due": None})
        s["grns"] += 1
        s["total"] += g["total_amount"]
        s["paid"] += g["paid"]
        s["pending"] += g["cheque_pending"]
        s["due"] += g["due"]
        if g["due"] > EPS and (s["oldest_due"] is None or g["invoice_date"] < s["oldest_due"]):
            s["oldest_due"] = g["invoice_date"]
    rows = []
    for s in sups.values():
        for k in ("total", "paid", "pending", "due"):
            s[k] = round(s[k], 2)
        if search and search.lower() not in s["supplier"].lower():
            continue
        if owing_only and s["due"] <= EPS:
            continue
        rows.append(s)
    rows.sort(key=lambda s: (-s["due"], s["supplier"].lower()))
    return rows


def get_supplier_payments(supplier_id=None, invoice_id=None):
    sql = """SELECT sp.*, s.name AS supplier, c.cheque_no, c.bank, c.cheque_date, c.status AS cheque_status,
                    (SELECT GROUP_CONCAT(pi.grn_no || ' ' || printf('%.2f', a.amount), ', ')
                       FROM supplier_payment_allocations a JOIN purchase_invoices pi ON pi.id = a.invoice_id
                      WHERE a.payment_id = sp.id) AS applied
             FROM supplier_payments sp JOIN suppliers s ON s.id = sp.supplier_id
             LEFT JOIN cheques c ON c.id = sp.cheque_id WHERE 1 = 1"""
    p = []
    if supplier_id:
        sql += " AND sp.supplier_id = ?"
        p.append(supplier_id)
    if invoice_id:
        sql += " AND sp.id IN (SELECT payment_id FROM supplier_payment_allocations WHERE invoice_id = ?)"
        p.append(invoice_id)
    sql += " ORDER BY sp.id DESC"
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(sql, p).fetchall()]


# --------------------------------------------------------------------------- #
# Cheques (both directions)
# --------------------------------------------------------------------------- #
def get_cheques(direction, status=None, search=""):
    sql = """SELECT c.*, sh.name AS shop, COALESCE(s.name, NULLIF(c.payee, '')) AS supplier,
                    COALESCE(rc.receipt_no, sp.payment_no,
                             (SELECT expense_no FROM expenses WHERE cheque_id = c.id),
                             (SELECT payment_no FROM loan_payments WHERE cheque_id = c.id),
                             (SELECT flow_no FROM finance_cash_flows WHERE cheque_id = c.id)) AS ref_no,
                    CAST(julianday(c.cheque_date) - julianday(date('now','localtime')) AS INTEGER) AS days_left,
                    (SELECT GROUP_CONCAT(so.bill_no, ', ') FROM shop_receipt_allocations a
                       JOIN sales_orders so ON so.id = a.order_id WHERE a.receipt_id = rc.id) AS bills,
                    (SELECT GROUP_CONCAT(pi.grn_no, ', ') FROM supplier_payment_allocations a
                       JOIN purchase_invoices pi ON pi.id = a.invoice_id WHERE a.payment_id = sp.id) AS grns,
                    COALESCE((SELECT expense_no FROM expenses WHERE cheque_id = c.id),
                             (SELECT payment_no FROM loan_payments WHERE cheque_id = c.id),
                             (SELECT reference FROM finance_cash_flows WHERE cheque_id = c.id)) AS payee_ref
             FROM cheques c
             LEFT JOIN shops sh ON sh.id = c.shop_id
             LEFT JOIN suppliers s ON s.id = c.supplier_id
             LEFT JOIN shop_receipts rc ON rc.cheque_id = c.id
             LEFT JOIN supplier_payments sp ON sp.cheque_id = c.id
             WHERE c.direction = ?"""
    p = [direction]
    if status and status != "All":
        sql += " AND c.status = ?"
        p.append(status.upper())
    if search:
        sql += " AND (c.cheque_no LIKE ? OR c.bank LIKE ? OR sh.name LIKE ? OR s.name LIKE ? OR c.payee LIKE ?)"
        p += [f"%{search}%"] * 5
    sql += " ORDER BY CASE c.status WHEN 'PENDING' THEN 0 ELSE 1 END, c.cheque_date, c.id"
    with get_connection() as conn:
        rows = [dict(r) for r in conn.execute(sql, p).fetchall()]
    for r in rows:
        r["party"] = r["shop"] if direction == "IN" else r["supplier"]
        r["for"] = r["bills"] if direction == "IN" else (r["grns"] or r.get("payee_ref") or "")
    return rows


def clear_cheque(cheque_id, note=""):
    """Cheque has been banked / paid out successfully."""
    with get_connection() as conn:
        c = conn.execute("SELECT status, cheque_no FROM cheques WHERE id = ?", (cheque_id,)).fetchone()
        if not c:
            raise ValidationError("Cheque not found.")
        if c["status"] != "PENDING":
            raise ValidationError(f"Cheque {c['cheque_no']} is already {c['status'].lower()}.")
        conn.execute("UPDATE cheques SET status = 'CLEARED', status_date = ?, status_note = ? WHERE id = ?",
                     (date.today().isoformat(), (note or "").strip(), cheque_id))


def bounce_cheque(cheque_id, note=""):
    """Cheque returned unpaid: the payment it made is reversed.
    Incoming: the amount goes back onto the shop's Due (and its bills).
    Outgoing: the amount goes back onto the supplier's Payable Due."""
    today = date.today().isoformat()
    with get_connection() as conn:
        c = conn.execute("SELECT * FROM cheques WHERE id = ?", (cheque_id,)).fetchone()
        if not c:
            raise ValidationError("Cheque not found.")
        if c["status"] == "BOUNCED":
            raise ValidationError(f"Cheque {c['cheque_no']} is already marked bounced.")
        conn.execute("UPDATE cheques SET status = 'BOUNCED', status_date = ?, status_note = ? WHERE id = ?",
                     (today, (note or "").strip(), cheque_id))
        if c["direction"] == "IN":
            rc = conn.execute("SELECT id, receipt_no, shop_id FROM shop_receipts WHERE cheque_id = ?",
                              (cheque_id,)).fetchone()
            if rc:
                conn.execute("UPDATE shop_receipts SET status = 'BOUNCED' WHERE id = ?", (rc["id"],))
                desc = f"Cheque {c['cheque_no']} ({c['bank']}) bounced — added back to due"
                if note:
                    desc += f": {note.strip()}"
                conn.execute("""INSERT INTO shop_ledger (shop_id, entry_date, entry_type, reference, description, debit)
                                VALUES (?, ?, 'BOUNCED', ?, ?, ?)""", (rc["shop_id"], today, rc["receipt_no"], desc,
                                                                       c["amount"]))
        else:
            conn.execute("UPDATE supplier_payments SET status = 'BOUNCED' WHERE cheque_id = ?", (cheque_id,))
            # a staff loan paid by this cheque: the money never left the bank
            conn.execute("UPDATE finance_cash_flows SET status = 'BOUNCED' WHERE cheque_id = ?", (cheque_id,))


def cheque_summary(direction):
    rows = get_cheques(direction, "PENDING")
    return {
        "pending_count": len(rows),
        "pending": round(sum(r["amount"] for r in rows), 2),
        "today": round(sum(r["amount"] for r in rows if r["days_left"] == 0), 2),
        "overdue": round(sum(r["amount"] for r in rows if r["days_left"] < 0), 2),
        "week": round(sum(r["amount"] for r in rows if 0 <= r["days_left"] <= 7), 2),
    }


def _out_cheque(conn, cheque, day, payee):
    """An outgoing cheque that isn't to a supplier (expense / loan installment)."""
    c = _clean_cheques([cheque], day, "the payment date")[0]
    check_cheque_duplicate(conn, "OUT", c["bank"], c["cheque_no"])
    return conn.execute(
        """INSERT INTO cheques (direction, cheque_no, bank, cheque_date, amount, payee, entry_date)
           VALUES ('OUT', ?, ?, ?, ?, ?, ?)""",
        (c["cheque_no"], c["bank"], c["cheque_date"], c["amount"], payee, day)).lastrowid


def _method(m):
    code = PAY_METHODS.get(m, m)
    if code not in ("CASH", "CHEQUE", "BANK"):
        raise ValidationError("Choose a payment method: Cash, Cheque or Bank Transfer.")
    return code


# --------------------------------------------------------------------------- #
# Operating expenses
# --------------------------------------------------------------------------- #
def get_expense_categories():
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(
            """SELECT c.id, c.name, (SELECT COUNT(*) FROM expenses WHERE category_id = c.id) AS used
               FROM expense_categories c ORDER BY c.name COLLATE NOCASE""").fetchall()]


def add_expense_category(name):
    name = (name or "").strip()
    if not name:
        raise ValidationError("Category name cannot be empty.")
    try:
        with get_connection() as conn:
            conn.execute("INSERT INTO expense_categories (name) VALUES (?)", (name,))
    except db.sqlite3.IntegrityError:
        raise ValidationError(f"The category '{name}' already exists.")


def delete_expense_category(cat_id):
    with get_connection() as conn:
        n = conn.execute("SELECT COUNT(*) FROM expenses WHERE category_id = ?", (cat_id,)).fetchone()[0]
        if n:
            raise ValidationError(f"This category has {n} expense(s), so it can't be deleted.")
        conn.execute("DELETE FROM expense_categories WHERE id = ?", (cat_id,))


def session_route_choices(session_id=None):
    """Routes a cash session expense can be paid from: the session's trip routes (all routes if none yet)."""
    with get_connection() as conn:
        sid = session_id or _active_session_id(conn)
        rows = conn.execute("""SELECT DISTINCT r.id, r.name FROM route_trips t JOIN routes r ON r.id = t.route_id
                               WHERE t.session_id = ? ORDER BY r.name""", (sid,)).fetchall() if sid else []
        if not rows:
            rows = conn.execute("SELECT id, name FROM routes ORDER BY name").fetchall()
        return [(r[0], r[1]) for r in rows]


def add_expense(day, category_id, amount, method, notes="", cheque=None, allocation=None, period_month=None,
                route_id=None):
    """allocation (required): 'SESSION' -> linked to the active session (reduces that session's profit)
                              'MONTHLY' -> overhead of period_month (YYYY-MM, default: month of `day`);
                                           never part of a session's profit."""
    db.check_not_future(day, "Expense date")
    db.ensure_month_open(day, "This expense")
    allocation = ALLOCATIONS.get(allocation, allocation)
    if allocation not in ("SESSION", "MONTHLY"):
        raise ValidationError("Choose an Allocation Type: Current Session Expense or Monthly Overhead Expense.")
    if allocation == "MONTHLY":
        period_month = parse_month(period_month) if period_month else day[:7]
        db.ensure_month_open(period_month + "-01", f"A monthly overhead for {period_month}")
    amount = _money(amount, "Amount")
    if amount <= 0:
        raise ValidationError("Amount must be more than 0.")
    if not category_id:
        raise ValidationError("Pick an expense category from the list.")
    method = _method(method)
    with get_connection() as conn:
        cat = conn.execute("SELECT name FROM expense_categories WHERE id = ?", (category_id,)).fetchone()
        if not cat:
            raise ValidationError("That category no longer exists.")
        session_id = None
        if allocation == "SESSION":
            session_id = _active_session_id(conn)
            if not session_id:
                raise ValidationError("There is no active session to charge this expense to.\n"
                                      "Start a session, or save it as a Monthly Overhead Expense.")
            period_month = None
            if route_id and method != "CASH":
                route_id = None                   # only cash comes out of the route's collected cash
            if method == "CASH" and not route_id:
                rs = _session_routes(conn, session_id)
                route_id = rs[0] if len(rs) == 1 else None
            if route_id:
                h = conn.execute("""SELECT handover_no FROM route_cash_handovers WHERE session_id = ? AND route_id = ?
                                    AND status = 'DEDUCTED'""", (session_id, route_id)).fetchone()
                if h:
                    raise ValidationError(f"That route's cash handover ({h[0]}) is already deducted in payroll — "
                                          "choose another route or no route.")
        else:
            route_id = None
        no = _next_code(conn, "expenses", "expense_no", "EXP", 5)
        cheque_id = None
        if method == "CHEQUE":
            if not cheque:
                raise ValidationError("Enter the cheque details (number, bank, date).")
            cheque = dict(cheque, amount=amount)
            cheque_id = _out_cheque(conn, cheque, day, f"Expense: {cat['name']}")
        conn.execute("""INSERT INTO expenses (expense_no, expense_date, category_id, amount, method, cheque_id, notes,
                                              allocation, session_id, period_month, route_id)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                     (no, day, category_id, amount, method, cheque_id, (notes or "").strip(), allocation,
                      session_id, period_month, route_id))
    return no


def delete_expense(expense_id):
    """Undo a mistaken entry (its pending cheque goes too)."""
    with get_connection() as conn:
        d = conn.execute("SELECT expense_date, COALESCE(period_month, '') FROM expenses WHERE id = ?",
                         (expense_id,)).fetchone()
        if d:
            db.month_lock_error(conn, d[0], "Deleting this expense")
            if d[1]:
                db.month_lock_error(conn, d[1] + "-01", "Deleting this expense")
        e = conn.execute("""SELECT e.cheque_id, s.status AS ses_status, s.session_no FROM expenses e
                            LEFT JOIN sessions s ON s.id = e.session_id WHERE e.id = ?""", (expense_id,)).fetchone()
        if not e:
            return
        if e["ses_status"] == "CLOSED":
            raise ValidationError(f"This expense belongs to {e['session_no']}, which is closed, so it can't be deleted.")
        if e["cheque_id"]:
            st = conn.execute("SELECT status FROM cheques WHERE id = ?", (e["cheque_id"],)).fetchone()
            if st and st[0] != "PENDING":
                raise ValidationError("This expense's cheque is already cleared/bounced, so it can't be deleted.")
        conn.execute("DELETE FROM expenses WHERE id = ?", (expense_id,))
        if e["cheque_id"]:
            conn.execute("DELETE FROM cheques WHERE id = ?", (e["cheque_id"],))


def get_expenses(date_from=None, date_to=None, category_id=None, method=None, allocation=None, session_id=None,
                 months=None):
    """allocation: 'SESSION' / 'MONTHLY' / None. months: list of YYYY-MM (monthly overheads of those periods)."""
    sql = """SELECT e.*, c.name AS category, q.cheque_no, q.bank, q.cheque_date, q.status AS cheque_status,
                    COALESCE(s.session_no, '') AS session_no
             FROM expenses e JOIN expense_categories c ON c.id = e.category_id
             LEFT JOIN cheques q ON q.id = e.cheque_id LEFT JOIN sessions s ON s.id = e.session_id WHERE 1 = 1"""
    p = []
    if allocation:
        sql += " AND e.allocation = ?"
        p.append(ALLOCATIONS.get(allocation, allocation))
    if session_id:
        sql += " AND e.session_id = ?"
        p.append(session_id)
    if months is not None:
        sql += f" AND e.allocation = 'MONTHLY' AND e.period_month IN ({','.join('?' * len(months)) or 'NULL'})"
        p += list(months)
    if date_from:
        sql += " AND e.expense_date >= ?"
        p.append(date_from)
    if date_to:
        sql += " AND e.expense_date <= ?"
        p.append(date_to)
    if category_id:
        sql += " AND e.category_id = ?"
        p.append(category_id)
    if method:
        sql += " AND e.method = ?"
        p.append(method)
    sql += " ORDER BY e.expense_date DESC, e.id DESC"
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(sql, p).fetchall()]


# --------------------------------------------------------------------------- #
# Bank loans
# --------------------------------------------------------------------------- #
def add_months(d, n):
    """Same day n months later (clamped to the month's last day)."""
    from calendar import monthrange
    d = date.fromisoformat(d) if isinstance(d, str) else d
    m = d.month - 1 + n
    y, m = d.year + m // 12, m % 12 + 1
    return date(y, m, min(d.day, monthrange(y, m)[1]))


def loan_figures(principal, installment, months):
    """Total payable and interest: (installment × months) − principal."""
    total = round(installment * months, 2)
    return {"total": total, "interest": round(total - principal, 2),
            "rate_pct": round((total - principal) / principal * 100, 2) if principal else 0}


def default_next_due(due_day, today=None):
    """The first date after today that falls on the loan's monthly due day (today counts as already paid):
    due day 18 on 2026-11-18 → 2026-12-18; due day 25 on 2026-11-18 → 2026-11-25."""
    today = date.fromisoformat(today) if isinstance(today, str) else (today or date.today())
    d = _clamp(today.year, today.month, due_day)
    if d <= today:
        nxt = add_months(today.replace(day=1), 1)
        d = _clamp(nxt.year, nxt.month, due_day)
    return d


def add_loan(name, principal, installment, months, first_due_date, notes="", paid_before=0):
    """first_due_date = the Next Unpaid Installment Due Date. With paid_before = N (installments paid before the
    software), installments #1..#N are dated month-by-month BEFORE that date and marked Paid (Pre-System), and #N+1
    falls on it."""
    name = (name or "").strip()
    if not name:
        raise ValidationError("Enter the bank / loan name.")
    principal = _money(principal, "Principal")
    installment = _money(installment, "Monthly installment")
    try:
        months = int(str(months).strip())
    except ValueError:
        raise ValidationError("Tenure must be a whole number of months.")
    if principal <= 0 or installment <= 0 or months <= 0:
        raise ValidationError("Principal, installment and months must all be more than 0.")
    db._check_date(first_due_date)
    try:
        before = int(str(paid_before or 0).strip() or 0)
    except ValueError:
        raise ValidationError("Installments already paid must be a whole number.", "paid_before")
    if before < 0 or before >= months:
        raise ValidationError(f"Installments already paid must be between 0 and {months - 1} (the tenure is "
                              f"{months} months).", "paid_before")
    nxt = date.fromisoformat(first_due_date)
    first = add_months(nxt, -before) if before else nxt
    with get_connection() as conn:
        no = _next_code(conn, "loans", "loan_no", "LN", 3)
        lid = conn.execute("""INSERT INTO loans (loan_no, name, principal, installment, months, first_due_date, notes,
                                  due_day) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                           (no, name, principal, installment, months, first.isoformat(), (notes or "").strip(),
                            nxt.day)).lastrowid
    if before:
        mark_pre_system(lid, count=before, next_due=nxt.isoformat())
    return no


PENALTY_TYPES = {"AMT": "Rs.", "PCT": "% of installment"}
PENALTY_FREQ = {"DAY": "Per day until paid", "ONCE": "One-time late fee per overdue installment"}


def _ord(n):
    return f"{n}{'th' if 11 <= n % 100 <= 13 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def _clamp(y, m, d):
    from calendar import monthrange
    return date(y, m, min(d, monthrange(y, m)[1]))


def due_date_of(l, n):
    """Due date of installment n (1-based): the month of first_due_date + (n−1), on the loan's Monthly Due Day."""
    base = add_months(l["first_due_date"], n - 1)
    return _clamp(base.year, base.month, l["due_day"] or date.fromisoformat(l["first_due_date"]).day)


def penalty_start_of(l, due):
    """Penalty Start / Grace date for an installment due on `due` (None when the loan has no penalty rule)."""
    if not l["grace_day"] or not (l["penalty_amount"] or 0) > 0:
        return None
    due = date.fromisoformat(due) if isinstance(due, str) else due
    start = _clamp(due.year, due.month, l["grace_day"])
    if start < due:                       # grace day earlier in the month than the due day → next month
        nxt = add_months(due.replace(day=1), 1)
        start = _clamp(nxt.year, nxt.month, l["grace_day"])
    return start


def penalty_for(l, due, upto):
    """Late penalty the bank cuts for an installment due on `due` if it is paid on `upto` (or still unpaid then).
    Per day: every day from the Penalty Start date up to and including `upto`; one-time: a single fee."""
    start = penalty_start_of(l, due)
    upto = date.fromisoformat(upto) if isinstance(upto, str) else upto
    if not start or upto < start:
        return 0.0
    base = l["penalty_amount"] if l["penalty_type"] == "AMT" else l["installment"] * l["penalty_amount"] / 100
    days = (upto - start).days + 1
    return round(base * (days if l["penalty_freq"] == "DAY" else 1), 2)


def penalty_rule_text(l):
    if not l["grace_day"] or not (l["penalty_amount"] or 0) > 0:
        return "No late-penalty rule set"
    amt = (f"Rs. {l['penalty_amount']:,.2f}" if l["penalty_type"] == "AMT"
           else f"{l['penalty_amount']:g}% of the installment (Rs. {l['installment'] * l['penalty_amount'] / 100:,.2f})")
    due_day = l["due_day"] or date.fromisoformat(l["first_due_date"]).day
    return (f"Due on the {_ord(due_day)} · late fee from the {_ord(l['grace_day'])}: {amt} "
            + ("per day until paid" if l["penalty_freq"] == "DAY" else "once per overdue installment"))


def _loan_row(conn, l, today):
    l = dict(l)
    pays = {r["installment_no"]: dict(r) for r in conn.execute(
        "SELECT * FROM loan_payments WHERE loan_id = ?", (l["id"],)).fetchall()}
    l.update(loan_figures(l["principal"], l["installment"], l["months"]))
    l["due_day"] = l["due_day"] or date.fromisoformat(l["first_due_date"]).day
    l["paid_count"] = len(pays)
    l["pre_system_count"] = sum(1 for p in pays.values() if p["pre_system"])
    l["paid_amount"] = round(sum(p["amount"] for p in pays.values()), 2)
    l["late_fees_paid"] = round(sum(p["penalty"] for p in pays.values()), 2)
    l["remaining_months"] = max(l["months"] - l["paid_count"], 0)
    l["remaining_balance"] = round(max(l["total"] - l["paid_amount"], 0), 2)
    unpaid = [n for n in range(1, l["months"] + 1) if n not in pays]
    l["next_no"] = unpaid[0] if unpaid else None
    l["next_due"] = due_date_of(l, l["next_no"]).isoformat() if l["next_no"] else None
    # late fees accruing right now on unpaid installments past their penalty start date
    accr, overdue_n = 0.0, 0
    for n in unpaid:
        due = due_date_of(l, n)
        if due.isoformat() >= today:
            break
        overdue_n += 1
        accr += penalty_for(l, due, today)
    l["overdue_count"] = overdue_n
    l["late_fees_accruing"] = round(accr, 2)
    l["late_fees_total"] = round(l["late_fees_paid"] + accr, 2)
    l["overdue"] = bool(l["next_due"] and l["next_due"] < today)
    l["status"] = "Closed" if l["remaining_months"] == 0 else ("Overdue" if l["overdue"] else "Active")
    l["rule_text"] = penalty_rule_text(l)
    l["_pays"] = pays
    return l


def get_loans():
    today = date.today().isoformat()
    with get_connection() as conn:
        out = [_loan_row(conn, l, today) for l in conn.execute("SELECT * FROM loans ORDER BY id").fetchall()]
    for l in out:
        l.pop("_pays", None)
    return out


def get_loan(loan_id):
    return next((l for l in get_loans() if l["id"] == loan_id), None)


def loan_schedule(loan_id):
    today = date.today().isoformat()
    with get_connection() as conn:
        raw = conn.execute("SELECT * FROM loans WHERE id = ?", (loan_id,)).fetchone()
        if not raw:
            return []
        l = _loan_row(conn, raw, today)
    paid = l["_pays"]
    rows, bal = [], round(l["installment"] * l["months"], 2)
    for n in range(1, l["months"] + 1):
        due = due_date_of(l, n)
        ds = due.isoformat()
        p = paid.get(n)
        start = penalty_start_of(l, due)
        if p:
            bal = round(bal - p["amount"], 2)
            status = "Paid (Pre-System)" if p["pre_system"] else ("Paid late" if p["penalty"] > 0 else "Paid")
            accr = 0.0
        else:
            accr = penalty_for(l, due, today)
            status = ("Overdue · late fee accruing" if accr > 0 else "Overdue") if ds < today else \
                ("Due today" if ds == today else "")
        rows.append({"loan_id": l["id"], "loan_no": l["loan_no"], "loan": l["name"], "no": n, "due_date": ds,
                     "penalty_start": start.isoformat() if start else "", "installment": l["installment"],
                     "payment_id": p["id"] if p else None, "paid_date": p["pay_date"] if p else "",
                     "paid": p["amount"] if p else 0.0, "late_fee": p["penalty"] if p else 0.0,
                     "total_paid": round(p["amount"] + p["penalty"], 2) if p else 0.0, "accruing": accr,
                     "pre_system": bool(p and p["pre_system"]),
                     "method": ("Pre-system" if p["pre_system"] else METHOD_LABEL.get(p["method"], "")) if p else "",
                     "balance": bal if p else None, "status": status})
    return rows


def save_loan_rules(loan_id, name, notes, due_day, grace_day, penalty_amount, penalty_type, penalty_freq):
    """Edit Loan / Penalty Rules: monthly due day, penalty start (grace) day, late fee amount / % and frequency.
    Already-paid installments keep the late fee frozen when they were paid."""
    name = (name or "").strip()
    if not name:
        raise ValidationError("Enter the bank / loan name.", "name")

    def day_of(v, what, field, allow_blank=False):
        if allow_blank and str(v or "").strip() == "":
            return None
        try:
            d = int(str(v).strip())
        except ValueError:
            raise ValidationError(f"{what} must be a day of the month (1–31).", field)
        if not 1 <= d <= 31:
            raise ValidationError(f"{what} must be between 1 and 31.", field)
        return d
    dd = day_of(due_day, "Monthly Due Date", "due_day")
    gd = day_of(grace_day, "Penalty Start / Grace Date", "grace_day", allow_blank=True)
    amt = _money(penalty_amount, "Penalty amount")
    if penalty_type not in PENALTY_TYPES:
        raise ValidationError("Choose Rs. or % of installment.")
    if penalty_freq not in PENALTY_FREQ:
        raise ValidationError("Choose Per Day or One-Time.")
    if penalty_type == "PCT" and amt > 100:
        raise ValidationError("A percentage penalty can't be more than 100%.", "penalty")
    if amt > 0 and not gd:
        raise ValidationError("Set the Penalty Start / Grace Date for the late fee.", "grace_day")
    with get_connection() as conn:
        if not conn.execute("SELECT 1 FROM loans WHERE id = ?", (loan_id,)).fetchone():
            raise ValidationError("Loan not found.")
        conn.execute("""UPDATE loans SET name = ?, notes = ?, due_day = ?, grace_day = ?, penalty_amount = ?,
                            penalty_type = ?, penalty_freq = ? WHERE id = ?""",
                     (name, (notes or "").strip(), dd, gd, amt, penalty_type, penalty_freq, loan_id))


def pay_installment(loan_id, day, amount, method, notes="", cheque=None, penalty=None):
    """'Mark Installment Paid' for the next unpaid installment. The late penalty is frozen at the payment date:
    penalty=None → the rule's fee up to `day`; a number → the exact fee on the bank statement."""
    db._check_date(day)
    db.ensure_month_open(day, "This installment")
    amount = _money(amount, "Amount")
    if amount <= 0:
        raise ValidationError("Amount must be more than 0.")
    method = _method(method)
    loan = get_loan(loan_id)
    if not loan:
        raise ValidationError("Loan not found.")
    if not loan["next_no"]:
        raise ValidationError("All installments of this loan are already paid.")
    due = loan["next_due"]
    calc = penalty_for(loan, due, day)
    pen = calc if penalty in (None, "") else _money(penalty, "Late penalty")
    total = round(amount + pen, 2)
    with get_connection() as conn:
        no = _next_code(conn, "loan_payments", "payment_no", "LNP", 5)
        cheque_id = None
        if method == "CHEQUE":
            if not cheque:
                raise ValidationError("Enter the cheque details (number, bank, date).")
            cheque_id = _out_cheque(conn, dict(cheque, amount=total), day,
                                    f"Loan {loan['loan_no']} {loan['name']} #{loan['next_no']}")
        conn.execute("""INSERT INTO loan_payments (payment_no, loan_id, installment_no, pay_date, amount, method,
                            cheque_id, notes, session_id, penalty, penalty_calc, due_date)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                     (no, loan_id, loan["next_no"], day, amount, method, cheque_id, (notes or "").strip(),
                      _active_session_id(conn), pen, calc, due))
    return {"payment_no": no, "installment_no": loan["next_no"], "remaining_months": loan["remaining_months"] - 1,
            "penalty": pen, "penalty_calc": calc, "total": total, "due_date": due}


def adjust_paid_penalty(payment_id, penalty, notes=""):
    """Correct the late fee of a paid installment to the bank statement's exact figure."""
    pen = _money(penalty, "Late penalty")
    with get_connection() as conn:
        p = conn.execute("SELECT * FROM loan_payments WHERE id = ?", (payment_id,)).fetchone()
        if not p:
            raise ValidationError("That payment no longer exists.")
        if p["pre_system"]:
            raise ValidationError("Pre-system installments have no late fee in the software.")
        db.month_lock_error(conn, p["pay_date"], f"Changing {p['payment_no']}")
        if p["cheque_id"]:
            raise ValidationError(f"{p['payment_no']} was paid by cheque — its late fee is part of the cheque amount "
                                  "and can't be changed here.")
        conn.execute("UPDATE loan_payments SET penalty = ?, notes = ? WHERE id = ?",
                     (pen, (notes or p["notes"] or "").strip(), payment_id))


def mark_pre_system(loan_id, count=None, numbers=None, next_due=None):
    """'Add / Mark Already Paid Installments' for a loan that existed before the software:
    count → installments 1..count; numbers → those installment numbers. Each becomes 'Paid (Pre-System)' with
    Rs. 0.00 late fee, dated on its due date, and is left out of the cash / bank flow and the P&L.
    next_due → the Next Unpaid Installment Due Date: the whole schedule is re-anchored so the first unpaid
    installment falls on it and the pre-system ones are dated month-by-month before it (in the past)."""
    if next_due:
        db._check_date(next_due)
    loan = get_loan(loan_id)
    if not loan:
        raise ValidationError("Loan not found.")
    if numbers:
        nums = sorted({int(n) for n in numbers})
    else:
        try:
            c = int(str(count).strip())
        except (TypeError, ValueError):
            raise ValidationError("Enter the number of installments already paid.", "count")
        if c <= 0:
            raise ValidationError("Enter at least 1 installment.", "count")
        if c > loan["months"]:
            raise ValidationError(f"The loan has only {loan['months']} installments.", "count")
        nums = list(range(1, c + 1))
    if any(n < 1 or n > loan["months"] for n in nums):
        raise ValidationError(f"Installment numbers must be between 1 and {loan['months']}.")
    with get_connection() as conn:
        done = {r[0] for r in conn.execute("SELECT installment_no FROM loan_payments WHERE loan_id = ?", (loan_id,))}
        new = [n for n in nums if n not in done]
        if not new:
            raise ValidationError("Those installments are already marked paid.")
        for n in new:
            due = due_date_of(loan, n).isoformat()
            no = _next_code(conn, "loan_payments", "payment_no", "LNP", 5)
            conn.execute("""INSERT INTO loan_payments (payment_no, loan_id, installment_no, pay_date, amount, method,
                                notes, penalty, penalty_calc, pre_system, due_date)
                            VALUES (?, ?, ?, ?, ?, 'BANK', 'Paid before the software (pre-system)', 0, 0, 1, ?)""",
                         (no, loan_id, n, due, loan["installment"], due))
    if next_due:
        reschedule_loan(loan_id, next_due)
    after = get_loan(loan_id)
    return {"marked": len(new), "skipped": len(nums) - len(new), "remaining_months": after["remaining_months"],
            "remaining_balance": after["remaining_balance"], "next_due": after["next_due"]}


def reschedule_loan(loan_id, next_due):
    """'Recalculate / Fix Schedule Dates': anchor the first unpaid installment (#k) on `next_due`.
    Installment n is then due on next_due + (n − k) months on that day of the month — #1..#k−1 fall in the past,
    #k+1 onward follow month by month. Pre-system installments are re-dated to their new due dates; payments made
    through the software keep their real paid date (and frozen late fee) and only get their due date updated."""
    db._check_date(next_due)
    nxt = date.fromisoformat(next_due)
    loan = get_loan(loan_id)
    if not loan:
        raise ValidationError("Loan not found.")
    if not loan["next_no"]:
        raise ValidationError("All installments of this loan are already paid — there is no unpaid installment to "
                              "anchor the schedule on.")
    k = loan["next_no"]
    first = add_months(nxt, -(k - 1))
    with get_connection() as conn:
        conn.execute("UPDATE loans SET first_due_date = ?, due_day = ? WHERE id = ?",
                     (first.isoformat(), nxt.day, loan_id))
        l = dict(conn.execute("SELECT * FROM loans WHERE id = ?", (loan_id,)).fetchone())
        for p in conn.execute("SELECT id, installment_no, pre_system FROM loan_payments WHERE loan_id = ?",
                              (loan_id,)).fetchall():
            due = due_date_of(l, p["installment_no"]).isoformat()
            if p["pre_system"]:
                conn.execute("UPDATE loan_payments SET due_date = ?, pay_date = ? WHERE id = ?", (due, due, p["id"]))
            else:
                conn.execute("UPDATE loan_payments SET due_date = ? WHERE id = ?", (due, p["id"]))
    after = get_loan(loan_id)
    return {"next_no": after["next_no"], "next_due": after["next_due"], "first_due": first.isoformat(),
            "old_next_due": loan["next_due"]}


def preview_schedule_dates(loan, next_due, next_no):
    """[(n, due_date)] for every installment if #next_no is anchored on next_due (nothing saved)."""
    nxt = date.fromisoformat(next_due)
    first = add_months(nxt, -(next_no - 1))
    l = dict(loan, first_due_date=first.isoformat(), due_day=nxt.day)
    return [(n, due_date_of(l, n).isoformat()) for n in range(1, loan["months"] + 1)]


def undo_pre_system(loan_id):
    with get_connection() as conn:
        return conn.execute("DELETE FROM loan_payments WHERE loan_id = ? AND pre_system = 1", (loan_id,)).rowcount


def delete_loan(loan_id):
    with get_connection() as conn:
        n = conn.execute("SELECT COUNT(*) FROM loan_payments WHERE loan_id = ? AND pre_system = 0",
                         (loan_id,)).fetchone()[0]
        if n:
            raise ValidationError(f"This loan has {n} installment payment(s), so it can't be deleted.")
        conn.execute("DELETE FROM loan_payments WHERE loan_id = ?", (loan_id,))
        conn.execute("DELETE FROM loans WHERE id = ?", (loan_id,))


def get_loan_payments(date_from=None, date_to=None, loan_id=None, include_pre_system=False):
    """Installment payments (money actually paid through the software unless include_pre_system).
    total = installment + late penalty."""
    sql = """SELECT lp.*, ROUND(lp.amount + lp.penalty, 2) AS total, l.loan_no, l.name AS loan, q.cheque_no, q.bank,
                    q.status AS cheque_status
             FROM loan_payments lp JOIN loans l ON l.id = lp.loan_id LEFT JOIN cheques q ON q.id = lp.cheque_id
             WHERE 1 = 1"""
    p = []
    if not include_pre_system:
        sql += " AND lp.pre_system = 0"
    if date_from:
        sql += " AND lp.pay_date >= ?"
        p.append(date_from)
    if date_to:
        sql += " AND lp.pay_date <= ?"
        p.append(date_to)
    if loan_id:
        sql += " AND lp.loan_id = ?"
        p.append(loan_id)
    sql += " ORDER BY lp.pay_date, lp.id"
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(sql, p).fetchall()]


# --------------------------------------------------------------------------- #
# Route Cash Handover (Route Sale Settlements): Expected Cash vs Actual Cash Handed Over by the SR
#   Expected Cash = cash settled on this session's bills of the route
#                 + cash collected in this session on OLDER due bills of the same route
#                 − Current Session Expenses paid in CASH out of this route's cash (fuel, etc.)
#   Actual Cash Shortage = Expected − Handed Over (0 when the SR hands over enough)
#   A shortage is charged (fully / partly) to the SR's salary → Staff & Payroll, or left as an unrecovered
#   company cash variance.
# --------------------------------------------------------------------------- #
HANDOVER_STATUS = {"NONE": "No shortage", "PENDING": "Charged — Payroll pending", "DEDUCTED": "Deducted in Payroll",
                   "WAIVED": "Not charged (unrecovered)"}


def _session_routes(conn, session_id):
    return [r[0] for r in conn.execute("SELECT DISTINCT route_id FROM route_trips WHERE session_id = ?",
                                       (session_id,))]


def _route_expenses(conn, session_id, route_id):
    """CASH Current Session Expenses of the session paid from this route's cash. An expense with no route counts
    for the route only when the session has exactly one route."""
    routes = _session_routes(conn, session_id)
    single = routes[0] if len(routes) == 1 else None
    rows = conn.execute("""SELECT e.expense_no, e.amount, c.name AS category, e.route_id FROM expenses e
                           JOIN expense_categories c ON c.id = e.category_id
                           WHERE e.session_id = ? AND e.allocation = 'SESSION' AND e.method = 'CASH'""",
                        (session_id,)).fetchall()
    mine = [r for r in rows if r["route_id"] == route_id or (r["route_id"] is None and single == route_id)]
    return round(sum(r["amount"] for r in mine), 2), mine


def _route_cash(conn, session_id, route_id):
    bills = conn.execute(
        """SELECT COUNT(*) AS n, SUM(CASE WHEN settled_at IS NOT NULL THEN 1 ELSE 0 END) AS settled,
                  GROUP_CONCAT(CASE WHEN settled_at IS NULL THEN bill_no END, ', ') AS unsettled_nos
           FROM sales_orders WHERE session_id = ? AND route_id = ? AND status = 'DELIVERED'""",
        (session_id, route_id)).fetchone()
    bills_cash = conn.execute(
        """SELECT COALESCE(SUM(a.amount), 0) FROM shop_receipt_allocations a
           JOIN shop_receipts rc ON rc.id = a.receipt_id JOIN sales_orders so ON so.id = a.order_id
           WHERE rc.method = 'CASH' AND rc.status = 'OK' AND so.session_id = ? AND so.route_id = ?""",
        (session_id, route_id)).fetchone()[0]
    old_cash = conn.execute(
        """SELECT COALESCE(SUM(a.amount), 0) FROM shop_receipt_allocations a
           JOIN shop_receipts rc ON rc.id = a.receipt_id JOIN sales_orders so ON so.id = a.order_id
           WHERE rc.method = 'CASH' AND rc.status = 'OK' AND rc.session_id = ? AND so.route_id = ?
             AND COALESCE(so.session_id, -1) != ?""", (session_id, route_id, session_id)).fetchone()[0]
    exp_cash, exp_rows = _route_expenses(conn, session_id, route_id)
    return {"bills": bills["n"] or 0, "settled": bills["settled"] or 0,
            "unsettled": (bills["n"] or 0) - (bills["settled"] or 0), "unsettled_nos": bills["unsettled_nos"] or "",
            "bills_cash": round(bills_cash, 2), "old_due_cash": round(old_cash, 2),
            "expense_cash": exp_cash, "expense_list": ", ".join(f"{r['expense_no']} {r['category']} "
                                                              f"{r['amount']:,.2f}" for r in exp_rows),
            "expected": round(bills_cash + old_cash - exp_cash, 2)}


def get_route_handovers(session_id=None):
    """One row per route of the session (every lorry trip, plus any route with old-due cash collected in it):
    expected cash, saved handover (if any) and whether it still needs (re-)verification."""
    with get_connection() as conn:
        sid = session_id or _active_session_id(conn)
        if not sid:
            return []
        ses = conn.execute("SELECT session_no, status FROM sessions WHERE id = ?", (sid,)).fetchone()
        routes = {r["route_id"]: dict(r) for r in conn.execute(
            """SELECT t.route_id, t.id AS trip_id, t.sr_id, t.status AS trip_status, r.name AS route
               FROM route_trips t JOIN routes r ON r.id = t.route_id WHERE t.session_id = ?""", (sid,))}
        for r in conn.execute(
                """SELECT DISTINCT so.route_id, r.name AS route FROM shop_receipt_allocations a
                   JOIN shop_receipts rc ON rc.id = a.receipt_id JOIN sales_orders so ON so.id = a.order_id
                   JOIN routes r ON r.id = so.route_id
                   WHERE rc.session_id = ? AND rc.method = 'CASH' AND rc.status = 'OK'""", (sid,)):
            routes.setdefault(r["route_id"], {"route_id": r["route_id"], "trip_id": None, "sr_id": None,
                                              "trip_status": "—", "route": r["route"]})
        saved = {h["route_id"]: dict(h) for h in conn.execute(
            "SELECT * FROM route_cash_handovers WHERE session_id = ?", (sid,))}
        srs = {r[0]: r[1] for r in conn.execute("SELECT id, name FROM sales_reps")}
        out = []
        for rid, r in routes.items():
            c = _route_cash(conn, sid, rid)
            h = saved.get(rid)
            sr_id = (h["sr_id"] if h else None) or r["sr_id"]
            if h and not h["include_old_due"]:
                c["expected"] = round(c["bills_cash"] - c["expense_cash"], 2)
            if h and ses["status"] != "ACTIVE":
                # closed session: its handover is locked — show what was verified then (history unchanged)
                c["expense_cash"] = round(h["expense_cash"] or 0, 2)
                c["expected"] = round(h["expected_cash"], 2)
            row = {**r, **c, "session_id": sid, "session_no": ses["session_no"], "session_status": ses["status"],
                   "sr_id": sr_id, "sr": srs.get(sr_id, "Unassigned"), "handover": h}
            if h and abs(h["expected_cash"] - c["expected"]) > EPS:
                row["state"] = "RECHECK"      # more cash was settled after the handover was saved
            elif h:
                row["state"] = "DONE"
            elif c["settled"] or c["expected"] > EPS:
                row["state"] = "TODO"
            else:
                row["state"] = "NONE"         # nothing settled yet — nothing to verify
            out.append(row)
    out.sort(key=lambda x: x["route"].lower())
    return out


def handover_problems(session_id=None):
    """Routes of the session whose settled bills still need a saved (and up-to-date) Route Cash Handover."""
    return [r for r in get_route_handovers(session_id) if r["state"] in ("TODO", "RECHECK")]


def _sr_employee(conn, sr_id):
    try:
        return conn.execute("SELECT id, emp_code, full_name FROM employees WHERE sr_id = ? AND is_active = 1",
                            (sr_id,)).fetchone() if sr_id else None
    except Exception:
        return None


def save_route_handover(session_id, route_id, handed_over, charge=None, deduct_amount=None, notes="", day=None,
                        include_old_due=True):
    """Save (or re-verify) the Route Cash Handover of one Session + Route.
    charge: None when there is no shortage; True = charge (deduct_amount, 0 < x ≤ shortage) to the SR's salary;
    False = record the shortage as an unrecovered company cash variance (Rs. 0 to Payroll)."""
    day = day or date.today().isoformat()
    db._check_date(day)
    if handed_over in (None, ""):
        raise ValidationError("Enter the Actual Cash Handed Over by the SR.", "handed")
    try:
        handed = round(float(str(handed_over).replace(",", "")), 2)
    except ValueError:
        raise ValidationError("Actual Cash Handed Over must be a number.", "handed")
    if handed < 0:
        raise ValidationError("Actual Cash Handed Over can't be negative.", "handed")
    with get_connection() as conn:
        ses = conn.execute("SELECT session_no, status FROM sessions WHERE id = ?", (session_id,)).fetchone()
        if not ses:
            raise ValidationError("That session no longer exists.")
        if ses["status"] != "ACTIVE":
            raise ValidationError(f"{ses['session_no']} is closed — its cash handovers are locked.")
        route = conn.execute("SELECT name FROM routes WHERE id = ?", (route_id,)).fetchone()
        if not route:
            raise ValidationError("That route no longer exists.")
        c = _route_cash(conn, session_id, route_id)
        if c["unsettled"]:
            raise ValidationError(f"{route['name']}: settle every bill first (Cash / Cheque / Due) — still not "
                                  f"settled: {c['unsettled_nos']}.")
        trip = conn.execute("SELECT id, sr_id, status FROM route_trips WHERE session_id = ? AND route_id = ?",
                            (session_id, route_id)).fetchone()
        if trip and trip["status"] != "CLOSED":
            raise ValidationError(f"{route['name']}: the lorry isn't unloaded & closed yet (Route Unload & Close).")
        old = conn.execute("SELECT * FROM route_cash_handovers WHERE session_id = ? AND route_id = ?",
                           (session_id, route_id)).fetchone()
        if old and old["status"] == "DEDUCTED":
            raise ValidationError(f"{old['handover_no']} was already deducted in a closed payroll month — it can't "
                                  "be changed.")
        sr_id = (trip["sr_id"] if trip else None) or (old["sr_id"] if old else None)
        expected = c["expected"] if include_old_due else round(c["bills_cash"] - c["expense_cash"], 2)
        shortage = round(max(expected - handed, 0), 2)
        over = round(max(handed - expected, 0), 2)
        deduct, status, charged = 0.0, "NONE", 0
        if shortage > EPS:
            if charge is None:
                raise ValidationError(f"Actual cash shortage Rs. {shortage:,.2f}: choose whether to charge it to the "
                                      "SR's salary.", "charge")
            if charge:
                if not sr_id:
                    raise ValidationError("This route has no SR — the shortage can't be charged to a salary.")
                try:
                    deduct = round(float(str(deduct_amount).replace(",", "")), 2)
                except (TypeError, ValueError):
                    raise ValidationError("Amount to Deduct from SR Salary must be a number.", "deduct")
                if deduct <= 0:
                    raise ValidationError("Amount to Deduct from SR Salary must be more than 0 (or choose No).",
                                          "deduct")
                if deduct > shortage + EPS:
                    raise ValidationError(f"Amount to Deduct can't be more than the actual shortage "
                                          f"(Rs. {shortage:,.2f}).", "deduct")
                status, charged = "PENDING", 1
            else:
                status = "WAIVED"
        vals = (trip["id"] if trip else None, sr_id, day, day[:7], c["bills_cash"],
                c["old_due_cash"] if include_old_due else 0, expected,
                handed, shortage, over, charged, deduct, status, (notes or "").strip(), 1 if include_old_due else 0)
        if old:
            conn.execute("""UPDATE route_cash_handovers SET trip_id = ?, sr_id = ?, handover_date = ?, period_month = ?,
                                bills_cash = ?, old_due_cash = ?, expected_cash = ?, handed_over = ?, shortage = ?,
                                cash_over = ?, charged = ?, deduct_amount = ?, status = ?, notes = ?,
                                include_old_due = ?, updated_at = datetime('now','localtime') WHERE id = ?""",
                         vals + (old["id"],))
            conn.execute("UPDATE route_cash_handovers SET expense_cash = ? WHERE id = ?", (c["expense_cash"], old["id"]))
            no = old["handover_no"]
        else:
            no = _next_code(conn, "route_cash_handovers", "handover_no", "RCH", 5)
            conn.execute("""INSERT INTO route_cash_handovers (trip_id, sr_id, handover_date, period_month, bills_cash,
                                old_due_cash, expected_cash, handed_over, shortage, cash_over, charged, deduct_amount,
                                status, notes, include_old_due, handover_no, session_id, route_id)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                         vals + (no, session_id, route_id))
            conn.execute("UPDATE route_cash_handovers SET expense_cash = ? WHERE handover_no = ?",
                         (c["expense_cash"], no))
        emp = _sr_employee(conn, sr_id) if charged else None
        sr_name = conn.execute("SELECT name FROM sales_reps WHERE id = ?", (sr_id,)).fetchone() if sr_id else None
        if charged:
            import payroll_db
            try:
                payroll_db.log_event(conn, "Route cash shortage charged",
                                     f"{no} {ses['session_no']} {route['name']} SR {sr_name[0] if sr_name else '—'}: "
                                     f"expected {expected:,.2f}, handed {handed:,.2f}, shortage {shortage:,.2f}, "
                                     f"deduct {deduct:,.2f}" + (f" — {notes.strip()}" if (notes or '').strip() else ""))
            except Exception:
                pass
    return {"handover_no": no, "expected": expected, "handed": handed, "shortage": shortage, "over": over,
            "deduct": deduct, "charged": bool(charged), "status": status,
            "sr": sr_name[0] if sr_name else "", "employee": dict(emp) if emp else None,
            "updated": bool(old)}


def get_cash_handovers(session_id=None, date_from=None, date_to=None, route_id=None, sr_id=None):
    sql = """SELECT h.*, s.session_no, r.name AS route, COALESCE(sr.name, 'Unassigned') AS sr
             FROM route_cash_handovers h JOIN sessions s ON s.id = h.session_id JOIN routes r ON r.id = h.route_id
             LEFT JOIN sales_reps sr ON sr.id = h.sr_id WHERE 1 = 1"""
    p = []
    for cond, v in (("h.session_id = ?", session_id), ("h.handover_date >= ?", None if session_id else date_from),
                    ("h.handover_date <= ?", None if session_id else date_to), ("h.route_id = ?", route_id),
                    ("h.sr_id = ?", sr_id)):
        if v:
            sql += " AND " + cond
            p.append(v)
    with get_connection() as conn:
        rows = [dict(r) for r in conn.execute(sql + " ORDER BY h.handover_date, s.session_no, r.name", p).fetchall()]
    for r in rows:
        r["charged_amt"] = round(r["deduct_amount"] if r["charged"] else 0, 2)
        r["unrecovered"] = round(r["shortage"] - r["charged_amt"], 2)
        r["status_label"] = HANDOVER_STATUS.get(r["status"], r["status"])
    return rows


def handover_report(f):
    """Route Cash Handover & Shortages (Session Financial Report / Month-End)."""
    rows = get_cash_handovers(f.get("session_id"), f.get("date_from"), f.get("date_to"), f.get("route_id"),
                              f.get("sr_id"))
    out = [{"session": r["session_no"], "date": r["handover_date"], "route": r["route"], "sr": r["sr"],
            "no": r["handover_no"], "xcash": round(r["expense_cash"] or 0, 2), "expected": r["expected_cash"], "handed": r["handed_over"],
            "shortage": r["shortage"], "charged": r["charged_amt"], "unrecovered": r["unrecovered"],
            "over": r["cash_over"], "status": r["status_label"]} for r in rows]
    keys = ("xcash", "expected", "handed", "shortage", "charged", "unrecovered", "over")
    T = {k: round(sum(r[k] for r in out), 2) for k in keys}
    if out:
        out.append({"session": "TOTAL", "date": "", "route": f"{len(rows)} handover(s)", "sr": "", "no": "",
                    "status": "", "_subtotal": True, **T})
    return {"columns": [("session", "Session ID", "text", 85), ("date", "Date", "date", 90),
                        ("route", "Route", "text", 120), ("sr", "SR Name", "text", 130),
                        ("no", "Handover No.", "text", 95),
                        ("xcash", "Session Expenses Paid from Route Cash (Rs.)", "money", 150),
                        ("expected", "Expected Cash (Rs.)", "money", 120),
                        ("handed", "Actual Handed Over (Rs.)", "money", 130),
                        ("shortage", "Actual Cash Shortage (Rs.)", "money", 135),
                        ("charged", "Charged to SR Salary (Rs.)", "money", 135),
                        ("unrecovered", "Unrecovered Company Cash Variance (Rs.)", "money", 170),
                        ("over", "Cash Over (Rs.)", "money", 100), ("status", "Status", "text", 170)],
            "rows": out,
            "summary": [("Handovers", len(rows), "int"), ("Expected Cash", T["expected"], "money"),
                        ("Actual Handed Over", T["handed"], "money"), ("Actual Cash Shortage", T["shortage"], "money"),
                        ("Charged to SR Salary", T["charged"], "money"),
                        ("Unrecovered Company Cash Variance", T["unrecovered"], "money")],
            "note": "Expected Cash = cash settled on the route's bills of the session + cash collected in the session "
                    "on older due bills of the route − Current Session Expenses paid in cash from that route's cash "
                    "(fuel etc.). Charged amounts go to Staff & Payroll as the SR's 'Route Cash "
                    "Handover Shortage'; the rest of a shortage is an unrecovered company cash variance."}



# --------------------------------------------------------------------------- #
# Non-P&L cash / bank movements (staff loans) and the Cash & Bank Flow report
# --------------------------------------------------------------------------- #
FLOW_KINDS = {"STAFF_LOAN_DISBURSEMENT": "Staff Loan Disbursement (Cash/Bank Outflow)",
              "STAFF_LOAN_REPAYMENT": "Staff Loan Cash/Bank Inflow"}
FLOW_METHOD = {"CASH": "Cash", "BANK": "Bank Transfer", "CHEQUE": "Cheque"}


def record_cash_flow(conn, day, direction, kind, method, amount, party, reference, notes="", cheque=None):
    """Write one cash / bank movement inside the caller's transaction. cheque: {cheque_no, bank, cheque_date}
    for an outgoing cheque (it goes to the Cheque Tracker). Returns (flow_no, cheque_id)."""
    if method not in FLOW_METHOD:
        raise ValidationError("Choose Cash, Bank Transfer or Cheque.")
    cheque_id = None
    if method == "CHEQUE":
        if direction != "OUT":
            raise ValidationError("Repayments are received in cash or by bank transfer.")
        if not cheque:
            raise ValidationError("Enter the cheque details (number, bank, date).", "cheque")
        cheque_id = _out_cheque(conn, dict(cheque, amount=amount), day, f"{party} — {reference}")
    no = _next_code(conn, "finance_cash_flows", "flow_no", "CF", 5)
    conn.execute("""INSERT INTO finance_cash_flows (flow_no, flow_date, direction, kind, method, amount, cheque_id,
                        party, reference, notes, session_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                 (no, day, direction, kind, method, round(amount, 2), cheque_id, party, reference,
                  (notes or "").strip(), _active_session_id(conn)))
    return no, cheque_id


def get_cash_flows(date_from=None, date_to=None, kind=None):
    sql = """SELECT f.*, q.cheque_no, q.bank, q.cheque_date, q.status AS cheque_status
             FROM finance_cash_flows f LEFT JOIN cheques q ON q.id = f.cheque_id WHERE 1 = 1"""
    p = []
    for cond, v in (("f.flow_date >= ?", date_from), ("f.flow_date <= ?", date_to), ("f.kind = ?", kind)):
        if v:
            sql += " AND " + cond
            p.append(v)
    with get_connection() as conn:
        rows = [dict(r) for r in conn.execute(sql + " ORDER BY f.flow_date, f.id", p).fetchall()]
    for r in rows:
        r["kind_label"] = FLOW_KINDS.get(r["kind"], r["kind"])
        r["method_label"] = FLOW_METHOD.get(r["method"], r["method"]) + (
            f' {r["cheque_no"]} ({r["bank"]})' if r["cheque_no"] else "")
    return rows


def cash_bank_flow(date_from, date_to):
    """Every money movement in the period, split Cash vs Bank (bank transfers + cheques):
    shop receipts (IN), staff loan repayments (IN), supplier payments, operating expenses, bank loan installments,
    salary advances and staff loan disbursements (OUT). Bounced cheques are left out."""
    rows = []

    def add(day, typ, ref, party, method, amt_in=0.0, amt_out=0.0, note=""):
        rows.append({"date": day, "type": typ, "ref": ref, "party": party,
                     "method": FLOW_METHOD.get(method, method), "channel": "Cash" if method == "CASH" else "Bank",
                     "in": round(amt_in, 2), "out": round(amt_out, 2), "note": note})
    with get_connection() as conn:
        for r in conn.execute("""SELECT rc.receipt_no, rc.receipt_date, rc.method, rc.amount, sh.name FROM shop_receipts rc
                                 JOIN shops sh ON sh.id = rc.shop_id
                                 WHERE rc.status = 'OK' AND rc.receipt_date BETWEEN ? AND ?""", (date_from, date_to)):
            add(r[1], "Shop payment received", r[0], r[4], r[2], amt_in=r[3])
        for r in conn.execute("""SELECT sp.payment_no, sp.payment_date, sp.method, sp.amount, s.name
                                 FROM supplier_payments sp JOIN suppliers s ON s.id = sp.supplier_id
                                 WHERE sp.status = 'OK' AND sp.payment_date BETWEEN ? AND ?""", (date_from, date_to)):
            add(r[1], "Supplier payment", r[0], r[4], r[2], amt_out=r[3])
        for r in conn.execute("""SELECT e.expense_no, e.expense_date, e.method, e.amount, c.name, q.status
                                 FROM expenses e JOIN expense_categories c ON c.id = e.category_id
                                 LEFT JOIN cheques q ON q.id = e.cheque_id
                                 WHERE e.expense_date BETWEEN ? AND ?""", (date_from, date_to)):
            if r[5] != "BOUNCED":
                add(r[1], "Operating expense", r[0], r[4], r[2], amt_out=r[3])
        for r in conn.execute("""SELECT p.payment_no, p.pay_date, p.method, p.amount, l.name, q.status, p.penalty
                                 FROM loan_payments p JOIN loans l ON l.id = p.loan_id
                                 LEFT JOIN cheques q ON q.id = p.cheque_id
                                 WHERE p.pre_system = 0 AND p.pay_date BETWEEN ? AND ?""", (date_from, date_to)):
            if r[5] != "BOUNCED":
                add(r[1], "Bank loan installment", r[0], r[4], r[2], amt_out=r[3])
                if r[6]:
                    add(r[1], "Bank loan late penalty", r[0], r[4], r[2], amt_out=r[6])
        try:
            for r in conn.execute("""SELECT a.adv_no, a.adv_date, a.method, a.amount, e.full_name
                                     FROM salary_advances a JOIN employees e ON e.id = a.employee_id
                                     WHERE a.method IN ('CASH', 'BANK') AND a.adv_date BETWEEN ? AND ?""",
                                  (date_from, date_to)):
                add(r[1], "Salary advance", r[0], r[4], r[2], amt_out=r[3])
        except Exception:
            pass
    for f in get_cash_flows(date_from, date_to):
        if f["status"] != "OK":
            continue
        add(f["flow_date"], FLOW_KINDS.get(f["kind"], f["kind"]), f["flow_no"] + " · " + f["reference"], f["party"],
            f["method"], amt_in=f["amount"] if f["direction"] == "IN" else 0,
            amt_out=f["amount"] if f["direction"] == "OUT" else 0, note=f["notes"])
    rows.sort(key=lambda r: (r["date"], r["ref"]))
    cash_in = sum(r["in"] for r in rows if r["channel"] == "Cash")
    cash_out = sum(r["out"] for r in rows if r["channel"] == "Cash")
    bank_in = sum(r["in"] for r in rows if r["channel"] == "Bank")
    bank_out = sum(r["out"] for r in rows if r["channel"] == "Bank")
    loans_out = sum(r["out"] for r in rows if r["type"].startswith("Staff Loan Disb"))
    loans_in = sum(r["in"] for r in rows if r["type"].startswith("Staff Loan Cash"))
    if rows:
        rows.append({"date": "", "type": "TOTAL", "ref": f"{len(rows)} movement(s)", "party": "", "method": "",
                     "channel": "", "in": round(cash_in + bank_in, 2), "out": round(cash_out + bank_out, 2),
                     "note": "", "_subtotal": True})
    r2 = lambda v: round(v, 2)
    return {"columns": [("date", "Date", "date", 90), ("type", "Type", "text", 230), ("ref", "Reference", "text", 150),
                        ("party", "Party", "text", 160), ("method", "Method", "text", 110),
                        ("channel", "Cash / Bank", "text", 85), ("in", "Money In (Rs.)", "money", 115),
                        ("out", "Money Out (Rs.)", "money", 115), ("note", "Notes", "text", 180)],
            "rows": rows,
            "summary": [("Cash In", r2(cash_in), "money"), ("Cash Out", r2(cash_out), "money"),
                        ("Net Cash", r2(cash_in - cash_out), "money"), ("Bank In", r2(bank_in), "money"),
                        ("Bank Out", r2(bank_out), "money"), ("Net Bank", r2(bank_in - bank_out), "money"),
                        ("Staff Loans Out", r2(loans_out), "money"), ("Staff Loan Repayments In", r2(loans_in), "money")],
            "note": "Cash = cash; Bank = bank transfers and cheques (bounced cheques left out). Staff loan disbursements "
                    "and direct repayments move cash / bank only — they are not expenses or income in the P&L. "
                    "Loan installments deducted in payroll show as a smaller salary payment."}
