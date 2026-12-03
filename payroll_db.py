"""Staff & Payroll: data layer (job positions, employees, advances, bonuses, SR shortages, month-end).

Tables
    job_positions            editable list; is_sr = 1 marks the Sales Representative position
    employees                EMP-001 …; location = Main Warehouse or an Own Shop; optional link to sales_reps
    salary_advances          ADV-00001 …; payroll_month = the payroll month that deducts it; OPEN → DEDUCTED
    payroll_items            custom bonuses / allowances per employee per payroll month
    payroll_shortage_adjustments   audit trail of partial / full waivers of an SR route shortage
    payroll_months           one row per month: OPEN (only one at a time) or CLOSED (locked, with totals)
    payroll_lines            locked per-employee result of a closed month
    payroll_line_items       locked detail lines (bonus / advance / shortage) of a closed month — payslips reprint
                             from these
    payroll_audit_log        every change that affects pay

Net payable (daily-rate payroll, see payroll_daily.py) = Regular Daily Salary + Live Processing Wages +
Owner-Decided Commission (+ Bonuses/Allowances) − Salary Payments − Salary Advances − Loan Installments −
Shortages (after waivers). There is no monthly base salary any more (closed months keep their stored base).
Shortages = SR Route Shortages (unload kg) + Route Cash Handover Shortages (route_cash_handovers, RCH-00001 …,
charged by the operator in Finance › Route Sale Settlements) + Own Shop Cash Shortages (shop_cash_shortages, SCS-00001 …) that the manager chose to
charge to the shopkeeper's salary at Shop Session End (full or a part of the actual shortage).
SR route shortages come from sr_shortages (Route Unload & Close) for the employee's linked SR, status PENDING,
period up to the payroll month. Payroll Month-End marks them DEDUCTED (and the advances DEDUCTED) so they can never
be deducted twice, locks the month and opens the next one.
"""

from datetime import date, datetime

import database as db
from database import ValidationError, get_connection, _next_code
import payroll_daily as pdd

DEFAULT_POSITIONS = [("Sales Representative (SR)", 1), ("Driver", 0), ("Storekeeper", 0), ("Computer Operator", 0),
                     ("Shop Cashier", 0), ("Butcher/Helper", 0)]
BONUS_PRESETS = ["Sales Target Bonus", "Attendance Bonus", "Overtime", "Festival Allowance", "Travel Allowance",
                 "Meal Allowance"]
ADV_METHODS = {"CASH": "Cash", "BANK": "Bank Transfer"}
WAREHOUSE = "Main Warehouse"
SALARY_CATEGORY = "Monthly Staff Salaries"


# Same definition as live_db.LIVE_LEDGER_DDL (whichever module starts first creates it).
LIVE_LEDGER_DDL = """
    CREATE TABLE IF NOT EXISTS live_labor_payroll_ledger (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        run_id        INTEGER NOT NULL,
        run_no        TEXT    NOT NULL,
        run_date      TEXT    NOT NULL,                       -- YYYY-MM-DD
        animal        TEXT    NOT NULL,                       -- Chicken / Pork
        employee_id   INTEGER NOT NULL,
        emp_code      TEXT    NOT NULL DEFAULT '',
        employee_name TEXT    NOT NULL DEFAULT '',
        wage          REAL    NOT NULL DEFAULT 0 CHECK (wage >= 0),
        status        TEXT    NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN', 'LOCKED')),
        payroll_month TEXT,                                   -- set when a payroll month-end locks it
        updated_at    TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
        UNIQUE (run_id, employee_id)
    );
"""


def _live_wages(conn, month):
    """Unlocked Live processing wages per employee that this (open) payroll month pays: runs dated in this month
    or earlier that no closed payroll month has paid yet."""
    out = {}
    for x in conn.execute("""SELECT * FROM live_labor_payroll_ledger WHERE status = 'OPEN'
                             AND substr(run_date, 1, 7) <= ? ORDER BY run_date, run_no""", (month,)).fetchall():
        out.setdefault(x["employee_id"], []).append({"id": x["id"], "run_no": x["run_no"], "date": x["run_date"],
                                                      "animal": x["animal"], "amount": x["wage"]})
    return out


def init(conn):
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS job_positions (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            name       TEXT    NOT NULL UNIQUE COLLATE NOCASE,
            is_sr      INTEGER NOT NULL DEFAULT 0,
            is_active  INTEGER NOT NULL DEFAULT 1,
            created_at TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
        );
        CREATE TABLE IF NOT EXISTS employees (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            emp_code     TEXT    NOT NULL UNIQUE,               -- EMP-001
            full_name    TEXT    NOT NULL,
            nic          TEXT    NOT NULL DEFAULT '',
            phone        TEXT    NOT NULL DEFAULT '',
            position_id  INTEGER NOT NULL REFERENCES job_positions(id),
            shop_id      INTEGER REFERENCES shops(id),          -- NULL = Main Warehouse, else an Own Shop
            base_salary  REAL    NOT NULL DEFAULT 0 CHECK (base_salary >= 0),
            sr_id        INTEGER UNIQUE REFERENCES sales_reps(id),
            is_active    INTEGER NOT NULL DEFAULT 1,
            notes        TEXT    NOT NULL DEFAULT '',
            created_at   TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
        );
        CREATE TABLE IF NOT EXISTS salary_advances (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            adv_no        TEXT    NOT NULL UNIQUE,              -- ADV-00001
            employee_id   INTEGER NOT NULL REFERENCES employees(id),
            adv_date      TEXT    NOT NULL,
            payroll_month TEXT    NOT NULL,                     -- YYYY-MM that deducts it
            amount        REAL    NOT NULL CHECK (amount > 0),
            method        TEXT    NOT NULL DEFAULT 'CASH' CHECK (method IN ('CASH', 'BANK', 'CARRY')),
            notes         TEXT    NOT NULL DEFAULT '',
            status        TEXT    NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN', 'DEDUCTED')),
            settled_month TEXT,
            created_at    TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
        );
        CREATE TABLE IF NOT EXISTS payroll_items (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            employee_id   INTEGER NOT NULL REFERENCES employees(id),
            payroll_month TEXT    NOT NULL,
            label         TEXT    NOT NULL,
            amount        REAL    NOT NULL CHECK (amount > 0),
            created_at    TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
        );
        CREATE TABLE IF NOT EXISTS payroll_shortage_adjustments (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            shortage_id   INTEGER NOT NULL REFERENCES sr_shortages(id),
            payroll_month TEXT    NOT NULL,
            waive_amount  REAL    NOT NULL CHECK (waive_amount >= 0),
            reason        TEXT    NOT NULL,
            created_at    TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
        );
        CREATE TABLE IF NOT EXISTS payroll_months (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            month        TEXT    NOT NULL UNIQUE,              -- YYYY-MM
            status       TEXT    NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN', 'CLOSED')),
            opened_at    TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
            closed_at    TEXT,
            pay_date     TEXT,
            employees    INTEGER NOT NULL DEFAULT 0,
            total_base   REAL    NOT NULL DEFAULT 0,
            total_bonus  REAL    NOT NULL DEFAULT 0,
            total_adv    REAL    NOT NULL DEFAULT 0,
            total_short  REAL    NOT NULL DEFAULT 0,
            total_net    REAL    NOT NULL DEFAULT 0,
            expense_no   TEXT,
            report_path  TEXT,
            notes        TEXT    NOT NULL DEFAULT ''
        );
        CREATE UNIQUE INDEX IF NOT EXISTS idx_payroll_one_open ON payroll_months(status) WHERE status = 'OPEN';
        CREATE TABLE IF NOT EXISTS payroll_lines (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            month       TEXT    NOT NULL,
            employee_id INTEGER NOT NULL REFERENCES employees(id),
            emp_code    TEXT    NOT NULL,
            name        TEXT    NOT NULL,
            position    TEXT    NOT NULL,
            location    TEXT    NOT NULL,
            base        REAL    NOT NULL,
            bonuses     REAL    NOT NULL,
            advances    REAL    NOT NULL,
            shortages   REAL    NOT NULL,
            net         REAL    NOT NULL,
            UNIQUE (month, employee_id)
        );
        CREATE TABLE IF NOT EXISTS payroll_line_items (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            month       TEXT    NOT NULL,
            employee_id INTEGER NOT NULL REFERENCES employees(id),
            kind        TEXT    NOT NULL CHECK (kind IN ('BONUS', 'ADVANCE', 'SHORTAGE')),
            ref_id      INTEGER,
            ref_no      TEXT    NOT NULL DEFAULT '',
            label       TEXT    NOT NULL DEFAULT '',
            detail      TEXT    NOT NULL DEFAULT '',
            gross       REAL    NOT NULL DEFAULT 0,             -- shortage value before waiver
            waived      REAL    NOT NULL DEFAULT 0,
            amount      REAL    NOT NULL DEFAULT 0              -- amount added (bonus) or deducted
        );
        CREATE TABLE IF NOT EXISTS payroll_audit_log (
            id      INTEGER PRIMARY KEY AUTOINCREMENT,
            at      TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
            month   TEXT    NOT NULL DEFAULT '',
            action  TEXT    NOT NULL,
            details TEXT    NOT NULL DEFAULT ''
        );
    """)
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS employee_loans (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            loan_no       TEXT    NOT NULL UNIQUE,              -- ELN-00001
            employee_id   INTEGER NOT NULL REFERENCES employees(id),
            loan_date     TEXT    NOT NULL,
            start_month   TEXT    NOT NULL,                     -- first payroll month that deducts it (YYYY-MM)
            amount        REAL    NOT NULL CHECK (amount > 0),
            installment   REAL    NOT NULL CHECK (installment > 0),
            months        INTEGER,                              -- as entered (information)
            method        TEXT    NOT NULL CHECK (method IN ('CASH', 'BANK', 'CHEQUE')),
            flow_no       TEXT,                                 -- Finance › Staff Loan Disbursement (CF-…)
            notes         TEXT    NOT NULL DEFAULT '',
            status        TEXT    NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE', 'COMPLETED')),
            completed_month TEXT,
            created_at    TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
        );
        CREATE TABLE IF NOT EXISTS employee_loan_repayments (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            repay_no      TEXT    NOT NULL UNIQUE,              -- ELR-00001
            loan_id       INTEGER NOT NULL REFERENCES employee_loans(id),
            repay_date    TEXT    NOT NULL,
            amount        REAL    NOT NULL CHECK (amount > 0),
            source        TEXT    NOT NULL CHECK (source IN ('PAYROLL', 'DIRECT')),
            payroll_month TEXT,                                 -- PAYROLL: the month that deducted it
            method        TEXT,                                 -- DIRECT: CASH / BANK
            flow_no       TEXT,                                 -- DIRECT: Finance › Staff Loan Cash/Bank Inflow
            balance_after REAL    NOT NULL,
            notes         TEXT    NOT NULL DEFAULT '',
            created_at    TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
        );
        CREATE INDEX IF NOT EXISTS idx_elr_loan ON employee_loan_repayments(loan_id);
        -- a manager's pause / changed installment for one payroll month
        CREATE TABLE IF NOT EXISTS employee_loan_month_overrides (
            loan_id       INTEGER NOT NULL REFERENCES employee_loans(id),
            payroll_month TEXT    NOT NULL,
            amount        REAL    NOT NULL CHECK (amount >= 0),  -- 0 = skip this month
            reason        TEXT    NOT NULL DEFAULT '',
            created_at    TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
            PRIMARY KEY (loan_id, payroll_month)
        );
    """)
    db._add_column(conn, "payroll_lines", "loans", "REAL NOT NULL DEFAULT 0")
    # ---- loan repayment plans: Weekly / Monthly with an explicit installment schedule (additive) ----
    db._add_column(conn, "employee_loans", "frequency", "TEXT NOT NULL DEFAULT 'MONTHLY'")
    db._add_column(conn, "employee_loans", "first_due", "TEXT")
    db._add_column(conn, "employee_loans", "scheduled", "INTEGER NOT NULL DEFAULT 0")   # 1 = uses the schedule
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS employee_loan_schedule (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            loan_id        INTEGER NOT NULL REFERENCES employee_loans(id),
            installment_no INTEGER NOT NULL,
            period_no      INTEGER NOT NULL,       -- due date = first due + period_no weeks / months
            due_date       TEXT    NOT NULL,
            amount         REAL    NOT NULL CHECK (amount >= 0),
            status         TEXT    NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING', 'PAID', 'SKIPPED')),
            skip_note      TEXT    NOT NULL DEFAULT '',
            orig_due_date  TEXT,                   -- the first due date this installment had
            paid_amount    REAL    NOT NULL DEFAULT 0,
            paid_month     TEXT,                   -- payroll month that deducted it
            repay_no       TEXT,                   -- ELR-… repayment that paid it
            created_at     TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
            updated_at     TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
        );
        CREATE INDEX IF NOT EXISTS idx_els_loan ON employee_loan_schedule(loan_id, due_date);
        CREATE TABLE IF NOT EXISTS employee_loan_events (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            loan_id     INTEGER NOT NULL REFERENCES employee_loans(id),
            event       TEXT    NOT NULL,          -- ISSUED / SKIPPED / PAYROLL / DIRECT
            details     TEXT    NOT NULL DEFAULT '',
            created_at  TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
        );
    """)
    db._add_column(conn, "payroll_months", "total_loans", "REAL NOT NULL DEFAULT 0")
    # ---- Live processing wages (read from the Live module's live_labor_payroll_ledger) ----
    conn.executescript(LIVE_LEDGER_DDL + """
        CREATE TABLE IF NOT EXISTS payroll_live_wages (           -- locked snapshot of a closed payroll month
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            month       TEXT    NOT NULL,
            employee_id INTEGER NOT NULL REFERENCES employees(id),
            ledger_id   INTEGER,
            run_no      TEXT    NOT NULL DEFAULT '',
            run_date    TEXT    NOT NULL DEFAULT '',
            animal      TEXT    NOT NULL DEFAULT '',
            amount      REAL    NOT NULL DEFAULT 0
        );
    """)
    db._add_column(conn, "payroll_lines", "live_wages", "REAL NOT NULL DEFAULT 0")
    db._add_column(conn, "payroll_months", "total_live", "REAL NOT NULL DEFAULT 0")
    pdd.init(conn)                      # daily rate, attendance, daily salary, commissions, salary payments
    if not conn.execute("SELECT 1 FROM job_positions").fetchone():
        conn.executemany("INSERT INTO job_positions (name, is_sr) VALUES (?, ?)", DEFAULT_POSITIONS)
    if not conn.execute("SELECT 1 FROM payroll_months WHERE status = 'OPEN'").fetchone():
        last = conn.execute("SELECT MAX(month) FROM payroll_months").fetchone()[0]
        conn.execute("INSERT INTO payroll_months (month) VALUES (?)",
                     (_next_month(last) if last else date.today().strftime("%Y-%m"),))


# --------------------------------------------------------------------------- #
def _next_month(m):
    y, mo = int(m[:4]), int(m[5:7])
    return f"{y + (mo == 12)}-{1 if mo == 12 else mo + 1:02d}"


def _money(v, what, allow_zero=False):
    try:
        x = round(float(str(v if v not in (None, "") else 0).replace(",", "")), 2)
    except ValueError:
        raise ValidationError(f"{what} must be a number.")
    if x < 0 or (x == 0 and not allow_zero):
        raise ValidationError(f"{what} must be more than 0." if not allow_zero else f"{what} can't be negative.")
    return x


def _log(conn, month, action, details):
    conn.execute("INSERT INTO payroll_audit_log (month, action, details) VALUES (?, ?, ?)", (month, action, details))


def log_event(conn, action, details):
    """Audit-log entry for the open payroll month (used by other modules, e.g. Own Shop Session End)."""
    r = conn.execute("SELECT month FROM payroll_months WHERE status = 'OPEN'").fetchone()
    _log(conn, r[0] if r else "", action, details)


def _open_month(conn):
    return conn.execute("SELECT month FROM payroll_months WHERE status = 'OPEN'").fetchone()[0]


def get_open_month():
    with get_connection() as conn:
        return _open_month(conn)


def get_months():
    with get_connection() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM payroll_months ORDER BY month DESC").fetchall()]


def month_status(month):
    with get_connection() as conn:
        r = conn.execute("SELECT status FROM payroll_months WHERE month = ?", (month,)).fetchone()
    return r[0] if r else None


def _require_open(conn, month, what="This"):
    om = _open_month(conn)
    if month != om:
        raise ValidationError(f"{what} can only change the open payroll month ({om}). {month} is locked.")
    return om


# --------------------------------------------------------------------------- #
# Job positions
# --------------------------------------------------------------------------- #
def get_positions(active_only=False):
    sql = """SELECT p.*, (SELECT COUNT(*) FROM employees e WHERE e.position_id = p.id) AS employees
             FROM job_positions p"""
    if active_only:
        sql += " WHERE p.is_active = 1"
    sql += " ORDER BY p.is_sr DESC, p.name COLLATE NOCASE"
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(sql).fetchall()]


def save_position(pos_id, name, is_sr=False, is_active=True):
    name = db.clean_name(name, "Job position name")
    try:
        with get_connection() as conn:
            if pos_id:
                conn.execute("UPDATE job_positions SET name = ?, is_sr = ?, is_active = ? WHERE id = ?",
                             (name, int(bool(is_sr)), int(bool(is_active)), pos_id))
            else:
                conn.execute("INSERT INTO job_positions (name, is_sr, is_active) VALUES (?, ?, ?)",
                             (name, int(bool(is_sr)), int(bool(is_active))))
            _log(conn, "", "Job position saved", f"{name}{' (SR position)' if is_sr else ''}"
                                                 f"{'' if is_active else ' — inactive'}")
    except db.sqlite3.IntegrityError:
        raise ValidationError(f"A job position named '{name}' already exists.")


# --------------------------------------------------------------------------- #
# Employees
# --------------------------------------------------------------------------- #
def get_locations():
    """[(label, shop_id or None)] — Main Warehouse plus every Own Shop."""
    with get_connection() as conn:
        shops = conn.execute("SELECT id, name FROM shops WHERE is_own_shop = 1 ORDER BY name COLLATE NOCASE").fetchall()
    return [(WAREHOUSE, None)] + [(f"Own Shop: {s['name']}", s["id"]) for s in shops]


def get_employees(active_only=False, search=""):
    sql = """SELECT e.*, p.name AS position, p.is_sr, COALESCE(sh.name, '') AS shop_name,
                    sr.sr_code, sr.name AS sr_name
             FROM employees e JOIN job_positions p ON p.id = e.position_id
             LEFT JOIN shops sh ON sh.id = e.shop_id LEFT JOIN sales_reps sr ON sr.id = e.sr_id WHERE 1 = 1"""
    params = []
    if active_only:
        sql += " AND e.is_active = 1"
    if search:
        sql += " AND (e.full_name LIKE ? OR e.emp_code LIKE ? OR e.nic LIKE ? OR e.phone LIKE ? OR p.name LIKE ?)"
        params += [f"%{search}%"] * 5
    sql += " ORDER BY e.emp_code"
    with get_connection() as conn:
        rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
    for r in rows:
        r["location"] = f"Own Shop: {r['shop_name']}" if r["shop_id"] else WAREHOUSE
    return rows


def get_employee(emp_id):
    return next((e for e in get_employees() if e["id"] == emp_id), None)


def preview_emp_code():
    with get_connection() as conn:
        return _next_code(conn, "employees", "emp_code", "EMP", 3)


def get_linkable_srs(emp_id=None):
    """SR profiles not linked to another employee."""
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(
            """SELECT sr.id, sr.sr_code, sr.name, sr.phone, sr.active FROM sales_reps sr
               WHERE sr.id NOT IN (SELECT sr_id FROM employees WHERE sr_id IS NOT NULL AND id != ?)
               ORDER BY sr.name COLLATE NOCASE""", (emp_id or 0,)).fetchall()]


def save_employee(emp_id, data):
    """data: full_name, nic, phone, position_id, shop_id (None = Main Warehouse), base_salary, is_active, notes,
    sr_link: None (no link) | 'NEW' (create the SR profile) | sales_reps.id"""
    name = db.clean_name(data.get("full_name"), "Employee full name", "full_name")
    nic = db.clean_nic(data.get("nic"))
    phone = db.clean_phone(data.get("phone"))
    try:
        rate = _money(data.get("daily_rate"), "Daily Salary Rate (Rs.)", allow_zero=True)
    except ValidationError as e:
        raise ValidationError(str(e), "daily_rate")
    with get_connection() as conn:
        base = 0.0                      # no monthly base salary any more; an existing stored value is kept as it is
        if emp_id:
            o = conn.execute("SELECT base_salary FROM employees WHERE id = ?", (emp_id,)).fetchone()
            base = o[0] if o else 0.0
        pos = conn.execute("SELECT * FROM job_positions WHERE id = ?", (data.get("position_id"),)).fetchone()
        if not pos:
            raise ValidationError("Choose the job position from the list.", "position")
        shop_id = data.get("shop_id")
        if shop_id and not conn.execute("SELECT 1 FROM shops WHERE id = ? AND is_own_shop = 1", (shop_id,)).fetchone():
            raise ValidationError("The assigned location must be the Main Warehouse or an Own Shop.", "location")
        link = data.get("sr_link")
        sr_id = None
        if pos["is_sr"] and link:
            if link == "NEW":
                if conn.execute("SELECT 1 FROM sales_reps WHERE name = ? COLLATE NOCASE", (name,)).fetchone():
                    raise ValidationError(f"An SR profile named '{name}' already exists — link to it instead of "
                                          "creating a new one.")
                code = _next_code(conn, "sales_reps", "sr_code", "SR", 2)
                sr_id = conn.execute("INSERT INTO sales_reps (sr_code, name, phone, notes) VALUES (?, ?, ?, ?)",
                                     (code, name, phone,
                                      "Created from Staff & Payroll")).lastrowid
                _log(conn, "", "SR profile created", f"{code} {name}")
            else:
                sr_id = int(link)
                other = conn.execute("SELECT emp_code FROM employees WHERE sr_id = ? AND id != ?",
                                     (sr_id, emp_id or 0)).fetchone()
                if other:
                    raise ValidationError(f"That SR profile is already linked to {other[0]}.")
                if not conn.execute("SELECT 1 FROM sales_reps WHERE id = ?", (sr_id,)).fetchone():
                    raise ValidationError("That SR profile no longer exists.")
        if nic:
            dup = conn.execute("SELECT emp_code, full_name FROM employees WHERE nic = ? AND id != ?",
                               (nic, emp_id or 0)).fetchone()
            if dup:
                raise ValidationError(f"NIC {nic} is already registered for {dup[0]} {dup[1]}.", "nic")
        vals = (name, nic, phone, pos["id"], shop_id, base,
                sr_id, int(bool(data.get("is_active", True))), (data.get("notes") or "").strip())
        if emp_id:
            old = conn.execute("SELECT * FROM employees WHERE id = ?", (emp_id,)).fetchone()
            if not old:
                raise ValidationError("That employee no longer exists.")
            conn.execute("""UPDATE employees SET full_name = ?, nic = ?, phone = ?, position_id = ?, shop_id = ?,
                                base_salary = ?, sr_id = ?, is_active = ?, notes = ? WHERE id = ?""", (*vals, emp_id))
            changes = []
            old_rate = old["daily_rate"] if "daily_rate" in old.keys() else 0
            if pdd.set_rate(conn, emp_id, rate) and abs((old_rate or 0) - rate) > 0.004:
                changes.append(f"daily rate {old_rate or 0:,.2f} → {rate:,.2f} (from {date.today().isoformat()}; "
                               "days already generated keep their rate)")
            if old["sr_id"] != sr_id:
                changes.append(f"SR link {old['sr_id'] or '—'} → {sr_id or '—'}")
            if old["is_active"] != vals[7]:
                changes.append("activated" if vals[7] else "deactivated")
            _log(conn, _open_month(conn), "Employee updated", f"{old['emp_code']} {name}"
                 + (": " + "; ".join(changes) if changes else ""))
            return old["emp_code"]
        code = _next_code(conn, "employees", "emp_code", "EMP", 3)
        conn.execute("""INSERT INTO employees (emp_code, full_name, nic, phone, position_id, shop_id, base_salary,
                            sr_id, is_active, notes) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""", (code, *vals))
        new_id = conn.execute("SELECT id FROM employees WHERE emp_code = ?", (code,)).fetchone()[0]
        pdd.set_rate(conn, new_id, rate, effective_from="2000-01-01")
        _log(conn, _open_month(conn), "Employee added", f"{code} {name} · {pos['name']} · daily rate {rate:,.2f}")
        return code


# --------------------------------------------------------------------------- #
# Salary advances
# --------------------------------------------------------------------------- #
def add_advance(employee_id, day, amount, method="CASH", notes=""):
    db.check_not_future(day, "Advance date")
    db.ensure_month_open(day, "This advance")
    try:
        amt = _money(amount, "Advance amount")
    except ValidationError as e:
        raise ValidationError(str(e), "amount")
    if method not in ADV_METHODS:
        raise ValidationError("Choose Cash or Bank Transfer.")
    with get_connection() as conn:
        e = conn.execute("SELECT emp_code, full_name, is_active FROM employees WHERE id = ?", (employee_id,)).fetchone()
        if not e:
            raise ValidationError("Choose the employee from the list.")
        om = _open_month(conn)
        pm = max(day[:7], om)              # dated in a locked month → deducted in the open month
        no = _next_code(conn, "salary_advances", "adv_no", "ADV", 5)
        conn.execute("""INSERT INTO salary_advances (adv_no, employee_id, adv_date, payroll_month, amount, method,
                            notes) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                     (no, employee_id, day, pm, amt, method, (notes or "").strip()))
        _log(conn, pm, "Advance added", f"{no} {e['emp_code']} {e['full_name']} Rs. {amt:,.2f} ({ADV_METHODS[method]})")
    return {"adv_no": no, "payroll_month": pm}


def delete_advance(adv_id):
    with get_connection() as conn:
        a = conn.execute("SELECT * FROM salary_advances WHERE id = ?", (adv_id,)).fetchone()
        if not a:
            return
        if a["status"] != "OPEN":
            raise ValidationError(f"{a['adv_no']} was deducted in payroll {a['settled_month']}, so it is locked.")
        conn.execute("DELETE FROM salary_advances WHERE id = ?", (adv_id,))
        _log(conn, a["payroll_month"], "Advance deleted", f"{a['adv_no']} Rs. {a['amount']:,.2f}")


def get_advances(month=None, employee_id=None, status=None):
    sql = """SELECT a.*, e.emp_code, e.full_name FROM salary_advances a JOIN employees e ON e.id = a.employee_id
             WHERE 1 = 1"""
    p = []
    if month:
        sql += " AND (a.payroll_month = ? OR a.settled_month = ?)"
        p += [month, month]
    if employee_id:
        sql += " AND a.employee_id = ?"
        p.append(employee_id)
    if status:
        sql += " AND a.status = ?"
        p.append(status)
    sql += " ORDER BY a.adv_date DESC, a.id DESC"
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(sql, p).fetchall()]


def open_advance_totals(month):
    """Unrecovered advances per employee that the given (open) payroll month will deduct."""
    with get_connection() as conn:
        return {r[0]: r[1] for r in conn.execute(
            """SELECT employee_id, ROUND(SUM(amount), 2) FROM salary_advances
               WHERE status = 'OPEN' AND payroll_month <= ? GROUP BY employee_id""", (month,)).fetchall()}


# --------------------------------------------------------------------------- #
# Bonuses / allowances
# --------------------------------------------------------------------------- #
def add_bonus(employee_id, month, label, amount):
    label = " ".join((label or "").split())
    if not label:
        raise ValidationError("Enter the bonus / allowance name.")
    amt = _money(amount, "Amount")
    with get_connection() as conn:
        _require_open(conn, month, "Bonuses")
        e = conn.execute("SELECT emp_code, full_name FROM employees WHERE id = ?", (employee_id,)).fetchone()
        if not e:
            raise ValidationError("Choose the employee from the list.")
        conn.execute("INSERT INTO payroll_items (employee_id, payroll_month, label, amount) VALUES (?, ?, ?, ?)",
                     (employee_id, month, label, amt))
        _log(conn, month, "Bonus added", f"{e['emp_code']} {e['full_name']}: {label} Rs. {amt:,.2f}")


def delete_bonus(item_id):
    with get_connection() as conn:
        b = conn.execute("""SELECT b.*, e.emp_code FROM payroll_items b JOIN employees e ON e.id = b.employee_id
                            WHERE b.id = ?""", (item_id,)).fetchone()
        if not b:
            return
        _require_open(conn, b["payroll_month"], "Bonuses")
        conn.execute("DELETE FROM payroll_items WHERE id = ?", (item_id,))
        _log(conn, b["payroll_month"], "Bonus deleted", f"{b['emp_code']}: {b['label']} Rs. {b['amount']:,.2f}")


def get_bonuses(month, employee_id=None):
    sql = """SELECT b.*, e.emp_code, e.full_name FROM payroll_items b JOIN employees e ON e.id = b.employee_id
             WHERE b.payroll_month = ?"""
    p = [month]
    if employee_id:
        sql += " AND b.employee_id = ?"
        p.append(employee_id)
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(sql + " ORDER BY e.emp_code, b.id", p).fetchall()]


# --------------------------------------------------------------------------- #
# SR route shortages (from Route Unload & Close)
# --------------------------------------------------------------------------- #
def _pending_shortages(conn, month):
    """PENDING shortages of SRs linked to employees, up to the payroll month, with any waiver applied."""
    rows = [dict(r) for r in conn.execute(
        """SELECT x.id, x.shortage_no, x.sr_id, x.period_month, x.product_id, p.name AS product, x.shortage_kg,
                  x.unit_price, x.value, x.unload_no, s.session_no, r.name AS route, date(x.created_at) AS day,
                  e.id AS employee_id
           FROM sr_shortages x JOIN employees e ON e.sr_id = x.sr_id
           JOIN sessions s ON s.id = x.session_id JOIN routes r ON r.id = x.route_id
           JOIN products p ON p.product_id = x.product_id
           WHERE x.status = 'PENDING' AND x.period_month <= ? ORDER BY x.created_at, x.id""", (month,)).fetchall()]
    for r in rows:
        w = conn.execute("""SELECT waive_amount, reason FROM payroll_shortage_adjustments WHERE shortage_id = ?
                            ORDER BY id DESC LIMIT 1""", (r["id"],)).fetchone()
        r["waived"] = round(min(w["waive_amount"], r["value"]), 2) if w else 0.0
        r["waive_reason"] = w["reason"] if w else ""
        r["deduct"] = round(r["value"] - r["waived"], 2)
        r["kind"], r["uid"] = "SR", f"SR-{r['id']}"
    return rows + _pending_route_cash(conn, month) + _pending_shop_shortages(conn, month)


def _pending_route_cash(conn, month):
    """Route Cash Handover Shortages the operator charged to the SR's salary (Finance › Route Sale Settlements)."""
    try:
        rows = conn.execute(
            """SELECT h.*, s.session_no, r.name AS route, e.id AS employee_id FROM route_cash_handovers h
               JOIN employees e ON e.sr_id = h.sr_id JOIN sessions s ON s.id = h.session_id
               JOIN routes r ON r.id = h.route_id
               WHERE h.status = 'PENDING' AND h.charged = 1 AND h.deduct_amount > 0 AND h.period_month <= ?
               ORDER BY h.handover_date, h.id""", (month,)).fetchall()
    except Exception:            # Finance tables not created yet
        return []
    return [{"id": h["id"], "uid": f"ROUTECASH-{h['id']}", "kind": "ROUTECASH", "shortage_no": h["handover_no"],
             "employee_id": h["employee_id"], "session_no": h["session_no"], "day": h["handover_date"],
             "route": h["route"], "product": "Route Cash Handover Shortage", "shortage_kg": 0.0, "unload_no": "",
             "value": round(h["shortage"], 2), "waived": round(h["shortage"] - h["deduct_amount"], 2),
             "deduct": round(h["deduct_amount"], 2),
             "waive_reason": h["notes"] or ("Approved part deduction" if h["deduct_amount"] < h["shortage"] else ""),
             "period_month": h["period_month"]} for h in rows]


def _pending_shop_shortages(conn, month):
    """Own Shop cash shortages the manager charged to the shopkeeper's salary (Session Finance & Handover)."""
    try:
        rows = conn.execute(
            """SELECT x.*, sh.name AS shop, s.shop_session_number FROM shop_cash_shortages x
               JOIN shops sh ON sh.id = x.shop_id JOIN own_shop_sessions s ON s.id = x.own_shop_session_id
               WHERE x.status = 'PENDING' AND x.charged = 1 AND x.deduct_amount > 0 AND x.employee_id IS NOT NULL
                 AND x.period_month <= ? ORDER BY x.shortage_date, x.id""", (month,)).fetchall()
    except Exception:            # Own Shops tables not created yet
        return []
    return [{"id": x["id"], "uid": f"SHOP-{x['id']}", "kind": "SHOP", "shortage_no": x["shortage_no"],
             "employee_id": x["employee_id"], "session_no": x["shop_session_number"], "day": x["shortage_date"],
             "route": f"Own Shop: {x['shop']}", "product": "Shop cash shortage", "shortage_kg": 0.0,
             "unload_no": "", "value": round(x["shortage"], 2),
             "waived": round(x["shortage"] - x["deduct_amount"], 2), "deduct": round(x["deduct_amount"], 2),
             "waive_reason": x["reason"] or ("Manager-approved part deduction" if x["deduct_amount"] < x["shortage"]
                                             else ""), "period_month": x["period_month"]} for x in rows]


def adjust_shortage(shortage_id, waive_amount, reason):
    """Waive part (or all) of an SR shortage for the open payroll month. Every change is kept in the audit log."""
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError("Give a reason for the adjustment (it is kept in the audit log).")
    w = _money(waive_amount, "Waived amount", allow_zero=True)
    with get_connection() as conn:
        x = conn.execute("""SELECT x.*, e.emp_code FROM sr_shortages x LEFT JOIN employees e ON e.sr_id = x.sr_id
                            WHERE x.id = ?""", (shortage_id,)).fetchone()
        if not x:
            raise ValidationError("That shortage no longer exists.")
        if x["status"] != "PENDING":
            raise ValidationError(f"{x['shortage_no']} is already {x['status'].lower()}, so it can't be adjusted.")
        if w > x["value"] + 0.004:
            raise ValidationError(f"You can waive at most Rs. {x['value']:,.2f} (the full shortage).")
        om = _open_month(conn)
        conn.execute("""INSERT INTO payroll_shortage_adjustments (shortage_id, payroll_month, waive_amount, reason)
                        VALUES (?, ?, ?, ?)""", (shortage_id, om, w, reason))
        _log(conn, om, "SR shortage adjusted",
             f"{x['shortage_no']} ({x['emp_code'] or 'no employee'}) value {x['value']:,.2f}: waived {w:,.2f}, "
             f"deduct {x['value'] - w:,.2f} — {reason}")


def adjust_route_cash_shortage(handover_id, waive_amount, reason):
    """Change the approved SR salary deduction of a Route Cash Handover Shortage (open payroll month only)."""
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError("Give a reason for the adjustment (it is kept in the audit log).")
    w = _money(waive_amount, "Waived amount", allow_zero=True)
    with get_connection() as conn:
        h = conn.execute("SELECT * FROM route_cash_handovers WHERE id = ?", (handover_id,)).fetchone()
        if not h:
            raise ValidationError("That route cash handover no longer exists.")
        if h["status"] != "PENDING":
            raise ValidationError(f"{h['handover_no']} is not pending in Payroll, so it can't be adjusted.")
        if w > h["shortage"] + 0.004:
            raise ValidationError(f"You can waive at most Rs. {h['shortage']:,.2f} (the full shortage).")
        deduct = round(h["shortage"] - w, 2)
        conn.execute("""UPDATE route_cash_handovers SET deduct_amount = ?, notes = ?,
                            status = CASE WHEN ? <= 0 THEN 'WAIVED' ELSE status END,
                            charged = CASE WHEN ? <= 0 THEN 0 ELSE charged END,
                            updated_at = datetime('now','localtime') WHERE id = ?""",
                     (deduct, reason, deduct, deduct, handover_id))
        _log(conn, _open_month(conn), "Route cash shortage adjusted",
             f"{h['handover_no']} shortage {h['shortage']:,.2f}: was deduct {h['deduct_amount']:,.2f}, now deduct "
             f"{deduct:,.2f} — {reason}")


def adjust_shop_shortage(shortage_id, waive_amount, reason):
    """Change the manager-approved salary deduction of an Own Shop cash shortage (open payroll month only).
    Waiving the full shortage leaves Rs. 0 to deduct. Kept in the payroll audit log."""
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError("Give a reason for the adjustment (it is kept in the audit log).")
    w = _money(waive_amount, "Waived amount", allow_zero=True)
    with get_connection() as conn:
        x = conn.execute("""SELECT x.*, e.emp_code FROM shop_cash_shortages x LEFT JOIN employees e
                            ON e.id = x.employee_id WHERE x.id = ?""", (shortage_id,)).fetchone()
        if not x:
            raise ValidationError("That shop cash shortage no longer exists.")
        if x["status"] != "PENDING":
            raise ValidationError(f"{x['shortage_no']} is already {x['status'].lower()}, so it can't be adjusted.")
        if w > x["shortage"] + 0.004:
            raise ValidationError(f"You can waive at most Rs. {x['shortage']:,.2f} (the full shortage).")
        deduct = round(x["shortage"] - w, 2)
        conn.execute("""UPDATE shop_cash_shortages SET deduct_amount = ?, reason = ?,
                            status = CASE WHEN ? <= 0 THEN 'WAIVED' ELSE status END,
                            charged = CASE WHEN ? <= 0 THEN 0 ELSE charged END WHERE id = ?""",
                     (deduct, reason, deduct, deduct, shortage_id))
        conn.execute("UPDATE own_shop_sessions SET salary_deduction = ? WHERE id = ?",
                     (deduct, x["own_shop_session_id"]))
        _log(conn, _open_month(conn), "Shop cash shortage adjusted",
             f"{x['shortage_no']} ({x['emp_code'] or 'no employee'}) shortage {x['shortage']:,.2f}: was deduct "
             f"{x['deduct_amount']:,.2f}, now deduct {deduct:,.2f} — {reason}")


def get_shortage_adjustments(shortage_id):
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM payroll_shortage_adjustments WHERE shortage_id = ? ORDER BY id DESC",
            (shortage_id,)).fetchall()]


# --------------------------------------------------------------------------- #
# Employee Loans (separate from salary advances)
#   Remaining Balance = Loan Amount − every repayment (payroll installments + direct repayments)
#   Payroll month M deducts min(installment, remaining) for each ACTIVE loan with start_month ≤ M, unless the
#   manager paused / changed that month (employee_loan_month_overrides).
# --------------------------------------------------------------------------- #
LOAN_METHODS = {"CASH": "Cash", "BANK": "Bank Transfer", "CHEQUE": "Cheque"}


def _loan_balance(conn, loan_id):
    l = conn.execute("SELECT amount FROM employee_loans WHERE id = ?", (loan_id,)).fetchone()
    paid = conn.execute("SELECT COALESCE(SUM(amount), 0) FROM employee_loan_repayments WHERE loan_id = ?",
                        (loan_id,)).fetchone()[0]
    return round(l["amount"] - paid, 2), round(paid, 2)


LOAN_FREQS = {"MONTHLY": "Monthly", "WEEKLY": "Weekly"}
SCHED_STATUS = {"PENDING": "Pending", "PAID": "Paid", "SKIPPED": "Skipped (Deferred)"}


def _add_months(d, n):
    import calendar
    y, m = d.year + (d.month - 1 + n) // 12, (d.month - 1 + n) % 12 + 1
    return d.replace(year=y, month=m, day=min(d.day, calendar.monthrange(y, m)[1]))


def loan_due_date(first_due, frequency, period_no):
    """Due date of period N: first due + N weeks (Weekly) or + N months (Monthly, same day of month, clipped)."""
    from datetime import timedelta
    d = date.fromisoformat(first_due)
    return (d + timedelta(days=7 * period_no) if frequency == "WEEKLY" else _add_months(d, period_no)).isoformat()


def plan_installments(amount, installment=None, count=None):
    """Equal installments; any remainder goes on the LAST one. Returns [amount, …]."""
    import math
    amt = round(float(amount), 2)
    if count:
        n = int(count)
        inst = math.floor(amt * 100 / n) / 100
    else:
        inst = round(float(installment), 2)
        n = max(1, math.ceil(round(amt / inst, 6)))
    out = [inst] * (n - 1)
    out.append(round(amt - inst * (n - 1), 2))
    return out


def _loan_event(conn, loan_id, event, details):
    conn.execute("INSERT INTO employee_loan_events (loan_id, event, details) VALUES (?, ?, ?)",
                 (loan_id, event, details))


def issue_loan(employee_id, loan_date, start_month, amount, installment=None, months=None, method="CASH",
               cheque=None, notes="", frequency=None, first_due=None):
    """New employee loan + its Finance outflow (Staff Loan Disbursement) in one transaction.
    frequency 'MONTHLY' / 'WEEKLY' + first_due → an explicit installment schedule (employee_loan_schedule);
    months = the Number of Installments in that case. frequency None = the older month-based loan."""
    if frequency is not None:
        return _issue_scheduled_loan(employee_id, loan_date, amount, installment, months, method, cheque, notes,
                                     frequency, first_due)
    import finance_db as fd
    db.check_not_future(loan_date, "Loan date")
    db.ensure_month_open(loan_date, "This loan")
    try:
        sm = fd.parse_month(start_month)
    except ValidationError:
        raise ValidationError("Start Payroll Month must look like 2026-11.", "start_month")
    amt = _money(amount, "Total Loan Amount")
    if installment not in (None, ""):
        inst = _money(installment, "Monthly Installment")
        n = None
    else:
        try:
            n = int(str(months).strip())
        except (TypeError, ValueError):
            raise ValidationError("Enter the Monthly Installment or the Number of Months.", "installment")
        if n <= 0:
            raise ValidationError("Number of Months must be at least 1.", "months")
        inst = round(amt / n + 0.0049, 2)        # rounded up to the cent, so n months always cover the loan
    if inst > amt + 0.004:
        raise ValidationError("The Monthly Installment can't be more than the loan.", "installment")
    if method not in LOAN_METHODS:
        raise ValidationError("Choose the Disbursement Method: Cash, Bank Transfer or Cheque.")
    with get_connection() as conn:
        e = conn.execute("SELECT emp_code, full_name, is_active FROM employees WHERE id = ?", (employee_id,)).fetchone()
        if not e:
            raise ValidationError("Choose the employee from the list.", "employee")
        if not e["is_active"]:
            raise ValidationError(f"{e['full_name']} is inactive.", "employee")
        om = _open_month(conn)
        if sm < om:
            raise ValidationError(f"Start Payroll Month can't be before the open payroll month ({om}).",
                                  "start_month")
        no = _next_code(conn, "employee_loans", "loan_no", "ELN", 5)
        flow_no, _ = fd.record_cash_flow(conn, loan_date, "OUT", "STAFF_LOAN_DISBURSEMENT", method, amt,
                                         f"{e['emp_code']} {e['full_name']}", no, notes, cheque)
        conn.execute("""INSERT INTO employee_loans (loan_no, employee_id, loan_date, start_month, amount, installment,
                            months, method, flow_no, notes) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                     (no, employee_id, loan_date, sm, amt, inst, n, method, flow_no, (notes or "").strip()))
        _log(conn, om, "Employee loan issued",
             f"{no} {e['emp_code']} {e['full_name']} Rs. {amt:,.2f}, Rs. {inst:,.2f}/month from {sm} "
             f"({LOAN_METHODS[method]}, Finance {flow_no})")
    return {"loan_no": no, "installment": inst, "flow_no": flow_no, "start_month": sm,
            "months_needed": int(-(-amt // inst))}


def _issue_scheduled_loan(employee_id, loan_date, amount, installment, count, method, cheque, notes, frequency,
                          first_due):
    import finance_db as fd
    db.check_not_future(loan_date, "Loan date")
    db.ensure_month_open(loan_date, "This loan")
    if frequency not in LOAN_FREQS:
        raise ValidationError("Choose the Repayment Frequency: Monthly or Weekly.", "frequency")
    unit = "Weeks" if frequency == "WEEKLY" else "Months"
    amt = _money(amount, "Loan Amount")
    try:
        fd_ = date.fromisoformat((first_due or "").strip())
    except ValueError:
        raise ValidationError("First Installment Due Date must be a real date (YYYY-MM-DD).", "first_due")
    if fd_ < date.fromisoformat(loan_date):
        raise ValidationError("The First Installment Due Date can't be before the Loan Date.", "first_due")
    if installment not in (None, ""):
        inst = _money(installment, "Installment Amount")
        if inst > amt + 0.004:
            raise ValidationError("The Installment Amount can't be more than the loan.", "installment")
        plan = plan_installments(amt, installment=inst)
    else:
        try:
            n = int(str(count).strip())
        except (TypeError, ValueError):
            raise ValidationError(f"Enter the Installment Amount or the Number of Installments ({unit}).",
                                  "installment")
        if n <= 0:
            raise ValidationError("Number of Installments must be at least 1.", "months")
        if n > 260:
            raise ValidationError("Number of Installments can't be more than 260.", "months")
        if amt / n < 0.01:
            raise ValidationError("The loan is too small for that many installments.", "months")
        plan = plan_installments(amt, count=n)
    if method not in LOAN_METHODS:
        raise ValidationError("Choose the Disbursement Method: Cash, Bank Transfer or Cheque.")
    first = fd_.isoformat()
    with get_connection() as conn:
        e = conn.execute("SELECT emp_code, full_name, is_active FROM employees WHERE id = ?", (employee_id,)).fetchone()
        if not e:
            raise ValidationError("Choose the employee from the list.", "employee")
        if not e["is_active"]:
            raise ValidationError(f"{e['full_name']} is inactive.", "employee")
        om = _open_month(conn)
        if first[:7] < om:
            raise ValidationError(f"The First Installment Due Date can't be before the open payroll month ({om}).",
                                  "first_due")
        no = _next_code(conn, "employee_loans", "loan_no", "ELN", 5)
        flow_no, _ = fd.record_cash_flow(conn, loan_date, "OUT", "STAFF_LOAN_DISBURSEMENT", method, amt,
                                         f"{e['emp_code']} {e['full_name']}", no, notes, cheque)
        lid = conn.execute("""INSERT INTO employee_loans (loan_no, employee_id, loan_date, start_month, amount,
                                  installment, months, method, flow_no, notes, frequency, first_due, scheduled)
                              VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)""",
                           (no, employee_id, loan_date, first[:7], amt, plan[0], len(plan), method, flow_no,
                            (notes or "").strip(), frequency, first)).lastrowid
        for i, a in enumerate(plan):
            due = loan_due_date(first, frequency, i)
            conn.execute("""INSERT INTO employee_loan_schedule (loan_id, installment_no, period_no, due_date, amount,
                                orig_due_date) VALUES (?, ?, ?, ?, ?, ?)""", (lid, i + 1, i, due, a, due))
        last = loan_due_date(first, frequency, len(plan) - 1)
        per = "week" if frequency == "WEEKLY" else "month"
        _loan_event(conn, lid, "ISSUED", f"Rs. {amt:,.2f} · {len(plan)} {LOAN_FREQS[frequency].lower()} installments "
                                         f"of Rs. {plan[0]:,.2f}" + (f" (last Rs. {plan[-1]:,.2f})"
                                                                    if plan[-1] != plan[0] else "")
                                         + f" · {first} → {last}")
        _log(conn, om, "Employee loan issued",
             f"{no} {e['emp_code']} {e['full_name']} Rs. {amt:,.2f}, {len(plan)} × Rs. {plan[0]:,.2f} per {per} "
             f"from {first} to {last} ({LOAN_METHODS[method]}, Finance {flow_no})")
    return {"loan_no": no, "installment": plan[0], "last_installment": plan[-1], "count": len(plan),
            "flow_no": flow_no, "start_month": first[:7], "first_due": first, "final_due": last,
            "frequency": frequency, "months_needed": len(plan)}


def get_loan_schedule(loan_id):
    """Every installment row (Pending / Paid / Skipped), by due date."""
    with get_connection() as conn:
        rows = [dict(r) for r in conn.execute("""SELECT * FROM employee_loan_schedule WHERE loan_id = ?
                                                 ORDER BY due_date, CASE status WHEN 'SKIPPED' THEN 0 ELSE 1 END,
                                                          installment_no""", (loan_id,)).fetchall()]
    for r in rows:
        r["status_label"] = SCHED_STATUS[r["status"]]
    return rows


def get_loan_events(loan_id):
    with get_connection() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM employee_loan_events WHERE loan_id = ? ORDER BY id DESC",
                                              (loan_id,)).fetchall()]


def skip_next_installment(loan_id, note):
    """Skip / Defer the next Pending installment: that date becomes 'Skipped (Deferred)' at Rs. 0.00 and the
    installment plus every later Pending one moves forward one period (+7 days / +1 month). Nothing is doubled —
    the amounts and the remaining balance stay the same; only the final payoff date moves out by one period."""
    note = " ".join((note or "").split())
    if not note:
        raise ValidationError("Give a reason / note for skipping (kept in the loan history).", "note")
    with get_connection() as conn:
        l = conn.execute("""SELECT l.*, e.emp_code, e.full_name FROM employee_loans l
                            JOIN employees e ON e.id = l.employee_id WHERE l.id = ?""", (loan_id,)).fetchone()
        if not l:
            raise ValidationError("That loan no longer exists.")
        if l["status"] != "ACTIVE":
            raise ValidationError(f"{l['loan_no']} is already completed.")
        if not l["scheduled"]:
            raise ValidationError(f"{l['loan_no']} is an older month-based loan — pause its month on the Payroll "
                                  "Sheet (Pause / Adjust…) instead.")
        nxt = conn.execute("""SELECT * FROM employee_loan_schedule WHERE loan_id = ? AND status = 'PENDING'
                              ORDER BY period_no LIMIT 1""", (loan_id,)).fetchone()
        if not nxt:
            raise ValidationError(f"{l['loan_no']} has no pending installment to skip.")
        om = _open_month(conn)
        if nxt["due_date"][:7] < om:
            raise ValidationError(f"Installment #{nxt['installment_no']} was due in {nxt['due_date'][:7]}, a closed "
                                  "payroll month.")
        old_last = conn.execute("SELECT MAX(due_date) FROM employee_loan_schedule WHERE loan_id = ? AND "
                                "status = 'PENDING'", (loan_id,)).fetchone()[0]
        conn.execute("""INSERT INTO employee_loan_schedule (loan_id, installment_no, period_no, due_date, amount,
                            status, skip_note, orig_due_date) VALUES (?, ?, ?, ?, 0, 'SKIPPED', ?, ?)""",
                     (loan_id, nxt["installment_no"], nxt["period_no"], nxt["due_date"], note, nxt["orig_due_date"]))
        for r in conn.execute("""SELECT id, period_no FROM employee_loan_schedule WHERE loan_id = ?
                                 AND status = 'PENDING' AND period_no >= ?""", (loan_id, nxt["period_no"])).fetchall():
            p = r["period_no"] + 1
            conn.execute("""UPDATE employee_loan_schedule SET period_no = ?, due_date = ?,
                                updated_at = datetime('now','localtime') WHERE id = ?""",
                         (p, loan_due_date(l["first_due"], l["frequency"], p), r["id"]))
        new_due = loan_due_date(l["first_due"], l["frequency"], nxt["period_no"] + 1)
        new_last = conn.execute("SELECT MAX(due_date) FROM employee_loan_schedule WHERE loan_id = ? AND "
                                "status = 'PENDING'", (loan_id,)).fetchone()[0]
        txt = (f"Installment #{nxt['installment_no']} (Rs. {nxt['amount']:,.2f}) due {nxt['due_date']} skipped → now "
               f"due {new_due}; later installments moved one {'week' if l['frequency'] == 'WEEKLY' else 'month'}; "
               f"final payoff {old_last} → {new_last}. Reason: {note}")
        _loan_event(conn, loan_id, "SKIPPED", txt)
        _log(conn, om, "Loan installment skipped / deferred", f"{l['loan_no']} {l['full_name']}: {txt}")
    return {"skipped_date": nxt["due_date"], "installment_no": nxt["installment_no"], "amount": nxt["amount"],
            "new_due": new_due, "old_final": old_last, "new_final": new_last}


def _apply_direct_to_schedule(conn, loan_id, amt, repay_no):
    """A direct repayment pays the schedule from the LAST installment backwards (shortens the loan)."""
    left = round(amt, 2)
    for r in conn.execute("""SELECT * FROM employee_loan_schedule WHERE loan_id = ? AND status = 'PENDING'
                             ORDER BY period_no DESC""", (loan_id,)).fetchall():
        if left <= 0.004:
            break
        take = round(min(left, r["amount"]), 2)
        rest = round(r["amount"] - take, 2)
        if rest <= 0.004:
            conn.execute("""UPDATE employee_loan_schedule SET status = 'PAID', paid_amount = paid_amount + ?,
                                repay_no = ?, skip_note = TRIM(skip_note || ' ' || ?),
                                updated_at = datetime('now','localtime') WHERE id = ?""",
                         (take, repay_no, f"paid by direct repayment {repay_no}", r["id"]))
        else:
            conn.execute("""UPDATE employee_loan_schedule SET amount = ?, skip_note = TRIM(skip_note || ' ' || ?),
                                updated_at = datetime('now','localtime') WHERE id = ?""",
                         (rest, f"(reduced by Rs. {take:,.2f} direct repayment {repay_no})", r["id"]))
        left = round(left - take, 2)


def delete_loan(loan_id):
    """Undo a mistaken loan (only before anything was repaid). Its Finance outflow and pending cheque go too."""
    with get_connection() as conn:
        l = conn.execute("SELECT * FROM employee_loans WHERE id = ?", (loan_id,)).fetchone()
        if not l:
            return
        if conn.execute("SELECT 1 FROM employee_loan_repayments WHERE loan_id = ?", (loan_id,)).fetchone():
            raise ValidationError(f"{l['loan_no']} already has repayments, so it can't be deleted.")
        db.month_lock_error(conn, l["loan_date"], f"Deleting {l['loan_no']}")
        f = conn.execute("SELECT id, cheque_id FROM finance_cash_flows WHERE flow_no = ?", (l["flow_no"],)).fetchone()
        if f and f["cheque_id"]:
            st = conn.execute("SELECT status FROM cheques WHERE id = ?", (f["cheque_id"],)).fetchone()
            if st and st[0] == "CLEARED":
                raise ValidationError(f"The loan cheque is already cleared, so {l['loan_no']} can't be deleted.")
        conn.execute("DELETE FROM employee_loan_month_overrides WHERE loan_id = ?", (loan_id,))
        conn.execute("DELETE FROM employee_loan_schedule WHERE loan_id = ?", (loan_id,))
        conn.execute("DELETE FROM employee_loan_events WHERE loan_id = ?", (loan_id,))
        conn.execute("DELETE FROM employee_loans WHERE id = ?", (loan_id,))
        if f:
            conn.execute("DELETE FROM finance_cash_flows WHERE id = ?", (f["id"],))
            if f["cheque_id"]:
                conn.execute("DELETE FROM cheques WHERE id = ?", (f["cheque_id"],))
        _log(conn, _open_month(conn), "Employee loan deleted", f"{l['loan_no']} Rs. {l['amount']:,.2f}")


def add_loan_repayment(loan_id, day, amount, method="CASH", notes=""):
    """Extra / direct repayment outside payroll → Finance › Staff Loan Cash/Bank Inflow."""
    import finance_db as fd
    db.check_not_future(day, "Repayment date")
    db.ensure_month_open(day, "This repayment")
    amt = _money(amount, "Repayment amount")
    if method not in ("CASH", "BANK"):
        raise ValidationError("A repayment is received in Cash or by Bank Transfer.")
    with get_connection() as conn:
        l = conn.execute("""SELECT l.*, e.emp_code, e.full_name FROM employee_loans l
                            JOIN employees e ON e.id = l.employee_id WHERE l.id = ?""", (loan_id,)).fetchone()
        if not l:
            raise ValidationError("That loan no longer exists.")
        if l["status"] != "ACTIVE":
            raise ValidationError(f"{l['loan_no']} is already completed.")
        bal, _ = _loan_balance(conn, loan_id)
        if amt > bal + 0.004:
            raise ValidationError(f"{l['loan_no']}: only Rs. {bal:,.2f} is still owed.", "amount")
        no = _next_code(conn, "employee_loan_repayments", "repay_no", "ELR", 5)
        flow_no, _ = fd.record_cash_flow(conn, day, "IN", "STAFF_LOAN_REPAYMENT", method, amt,
                                         f"{l['emp_code']} {l['full_name']}", f"{l['loan_no']} / {no}", notes)
        after = round(bal - amt, 2)
        conn.execute("""INSERT INTO employee_loan_repayments (repay_no, loan_id, repay_date, amount, source, method,
                            flow_no, balance_after, notes) VALUES (?, ?, ?, ?, 'DIRECT', ?, ?, ?, ?)""",
                     (no, loan_id, day, amt, method, flow_no, after, (notes or "").strip()))
        if l["scheduled"]:
            _apply_direct_to_schedule(conn, loan_id, amt, no)
            _loan_event(conn, loan_id, "DIRECT", f"{no} Rs. {amt:,.2f} direct repayment ({LOAN_METHODS[method]}) — "
                                                 f"taken off the last installment(s); balance Rs. {after:,.2f}")
        om = _open_month(conn)
        if after <= 0.004:
            conn.execute("UPDATE employee_loans SET status = 'COMPLETED', completed_month = ? WHERE id = ?",
                         (om, loan_id))
        _log(conn, om, "Employee loan direct repayment",
             f"{no} {l['loan_no']} {l['full_name']} Rs. {amt:,.2f} ({LOAN_METHODS[method]}, Finance {flow_no}); "
             f"balance Rs. {after:,.2f}")
    return {"repay_no": no, "flow_no": flow_no, "balance": after, "completed": after <= 0.004}


def set_loan_month_amount(loan_id, month, amount, reason=""):
    """Pause (0) or change this payroll month's installment of one loan; amount None = back to normal."""
    with get_connection() as conn:
        _require_open(conn, month, "A loan installment change")
        l = conn.execute("SELECT loan_no, status, scheduled FROM employee_loans WHERE id = ?", (loan_id,)).fetchone()
        if not l:
            raise ValidationError("That loan no longer exists.")
        if l["scheduled"]:
            raise ValidationError(f"{l['loan_no']} has an installment schedule — use Employee Loans › Skip / Defer "
                                  "Next Installment instead (the schedule moves forward; nothing is doubled).")
        if amount in (None, ""):
            conn.execute("DELETE FROM employee_loan_month_overrides WHERE loan_id = ? AND payroll_month = ?",
                         (loan_id, month))
            _log(conn, month, "Loan installment reset", f"{l['loan_no']} back to the normal installment")
            return
        v = _money(amount, "Installment for this month", allow_zero=True)
        reason = (reason or "").strip()
        if not reason:
            raise ValidationError("Give a reason (kept in the audit log).", "reason")
        bal, _ = _loan_balance(conn, loan_id)
        if v > bal + 0.004:
            raise ValidationError(f"Only Rs. {bal:,.2f} is still owed on {l['loan_no']}.", "amount")
        conn.execute("""INSERT INTO employee_loan_month_overrides (loan_id, payroll_month, amount, reason)
                        VALUES (?, ?, ?, ?) ON CONFLICT(loan_id, payroll_month)
                        DO UPDATE SET amount = excluded.amount, reason = excluded.reason""", (loan_id, month, v, reason))
        _log(conn, month, "Loan installment paused" if v == 0 else "Loan installment changed",
             f"{l['loan_no']} {month}: Rs. {v:,.2f} — {reason}")


def get_loans(employee_id=None, status=None):
    sql = """SELECT l.*, e.emp_code, e.full_name,
                    COALESCE((SELECT SUM(amount) FROM employee_loan_repayments WHERE loan_id = l.id), 0) AS paid
             FROM employee_loans l JOIN employees e ON e.id = l.employee_id WHERE 1 = 1"""
    p = []
    if employee_id:
        sql += " AND l.employee_id = ?"
        p.append(employee_id)
    if status:
        sql += " AND l.status = ?"
        p.append(status)
    with get_connection() as conn:
        rows = [dict(r) for r in conn.execute(sql + " ORDER BY l.status, l.loan_date DESC, l.id DESC", p).fetchall()]
    for r in rows:
        r["paid"] = round(r["paid"], 2)
        r["balance"] = round(r["amount"] - r["paid"], 2)
        r["method_label"] = LOAN_METHODS.get(r["method"], r["method"])
        r["status_label"] = "Active" if r["status"] == "ACTIVE" else f"Completed ({r['completed_month'] or ''})"
        r["freq_label"] = LOAN_FREQS.get(r.get("frequency") or "MONTHLY", "Monthly")
        r["next_due"] = r["final_due"] = None
        r["n_pending"] = r["n_paid"] = r["n_skipped"] = 0
    sched = [r for r in rows if r.get("scheduled")]
    if sched:
        with get_connection() as conn:
            for r in sched:
                s = conn.execute("""SELECT MIN(CASE WHEN status = 'PENDING' THEN due_date END),
                                           MAX(CASE WHEN status = 'PENDING' THEN due_date END),
                                           MAX(CASE WHEN status = 'PAID' THEN due_date END),
                                           SUM(status = 'PENDING'), SUM(status = 'PAID'), SUM(status = 'SKIPPED')
                                    FROM employee_loan_schedule WHERE loan_id = ?""", (r["id"],)).fetchone()
                r["next_due"], r["final_due"] = s[0], s[1] or s[2]
                r["n_pending"], r["n_paid"], r["n_skipped"] = s[3] or 0, s[4] or 0, s[5] or 0
    return rows


def get_loan_repayments(loan_id=None):
    sql = """SELECT r.*, l.loan_no, e.emp_code, e.full_name FROM employee_loan_repayments r
             JOIN employee_loans l ON l.id = r.loan_id JOIN employees e ON e.id = l.employee_id"""
    p = []
    if loan_id:
        sql += " WHERE r.loan_id = ?"
        p.append(loan_id)
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(sql + " ORDER BY r.id DESC", p).fetchall()]


def _pending_loans(conn, month):
    """Loan installments the open payroll month deducts: {employee_id: [item]}."""
    out = {}
    for l in conn.execute("""SELECT l.*, COALESCE((SELECT SUM(amount) FROM employee_loan_repayments
                                                   WHERE loan_id = l.id), 0) AS paid
                             FROM employee_loans l WHERE l.status = 'ACTIVE' AND l.start_month <= ?
                             ORDER BY l.loan_date, l.id""", (month,)).fetchall():
        bal = round(l["amount"] - l["paid"], 2)
        if bal <= 0.004:
            continue
        if l["scheduled"]:
            import calendar
            end = f"{month}-{calendar.monthrange(int(month[:4]), int(month[5:7]))[1]:02d}"
            due = conn.execute("""SELECT id, installment_no, due_date, amount FROM employee_loan_schedule
                                  WHERE loan_id = ? AND status = 'PENDING' AND due_date <= ? ORDER BY period_no""",
                               (l["id"], end)).fetchall()
            skipped = conn.execute("""SELECT due_date FROM employee_loan_schedule WHERE loan_id = ? AND
                                      status = 'SKIPPED' AND substr(due_date, 1, 7) = ? ORDER BY due_date""",
                                   (l["id"], month)).fetchall()
            ded = round(min(sum(d["amount"] for d in due), bal), 2)
            if not due and not skipped:
                continue
            per = "weekly" if l["frequency"] == "WEEKLY" else "monthly"
            detail = (f"{len(due)} {per} installment(s) due " + ", ".join(d["due_date"][5:] for d in due)
                      if due else "no installment due")
            if skipped:
                detail += " · skipped: " + ", ".join(x[0][5:] for x in skipped)
            out.setdefault(l["employee_id"], []).append(
                {"id": l["id"], "loan_no": l["loan_no"], "amount": l["amount"], "installment": l["installment"],
                 "paid_before": round(l["paid"], 2), "balance_before": bal, "normal": ded, "deduct": ded,
                 "balance_after": round(bal - ded, 2), "override": False, "reason": "", "start_month": l["start_month"],
                 "scheduled": True, "frequency": l["frequency"], "schedule_ids": [d["id"] for d in due],
                 "detail": detail})
            continue
        o = conn.execute("""SELECT amount, reason FROM employee_loan_month_overrides
                            WHERE loan_id = ? AND payroll_month = ?""", (l["id"], month)).fetchone()
        normal = round(min(l["installment"], bal), 2)
        deduct = round(min(o["amount"], bal), 2) if o else normal
        out.setdefault(l["employee_id"], []).append(
            {"id": l["id"], "loan_no": l["loan_no"], "amount": l["amount"], "installment": l["installment"],
             "paid_before": round(l["paid"], 2), "balance_before": bal, "normal": normal, "deduct": deduct,
             "balance_after": round(bal - deduct, 2), "override": bool(o),
             "reason": o["reason"] if o else "", "start_month": l["start_month"]})
    return out


# --------------------------------------------------------------------------- #
# The payroll sheet
# --------------------------------------------------------------------------- #
def compute_payroll(month):
    """Per-employee payroll for a month. OPEN month: live figures. CLOSED month: the locked snapshot."""
    with get_connection() as conn:
        st = conn.execute("SELECT status FROM payroll_months WHERE month = ?", (month,)).fetchone()
        if not st:
            raise ValidationError(f"There is no payroll for {month}.")
        if st[0] == "CLOSED":
            return _closed_payroll(conn, month)
        if month != _open_month(conn):
            raise ValidationError(f"{month} isn't the open payroll month.")
        emps = [dict(r) for r in conn.execute(
            """SELECT e.*, p.name AS position, COALESCE(sh.name, '') AS shop_name, sr.sr_code
               FROM employees e JOIN job_positions p ON p.id = e.position_id
               LEFT JOIN shops sh ON sh.id = e.shop_id LEFT JOIN sales_reps sr ON sr.id = e.sr_id
               ORDER BY e.emp_code""").fetchall()]
        bonuses, advances, shorts = {}, {}, {}
        for b in conn.execute("SELECT * FROM payroll_items WHERE payroll_month = ? ORDER BY id", (month,)).fetchall():
            bonuses.setdefault(b["employee_id"], []).append(
                {"id": b["id"], "label": b["label"], "amount": b["amount"]})
        for a in conn.execute("""SELECT * FROM salary_advances WHERE status = 'OPEN' AND payroll_month <= ?
                                 ORDER BY adv_date, id""", (month,)).fetchall():
            advances.setdefault(a["employee_id"], []).append(
                {"id": a["id"], "adv_no": a["adv_no"], "date": a["adv_date"], "method": a["method"],
                 "amount": a["amount"], "notes": a["notes"], "payroll_month": a["payroll_month"]})
        for x in _pending_shortages(conn, month):
            shorts.setdefault(x["employee_id"], []).append(x)
        loans = _pending_loans(conn, month)
        live = _live_wages(conn, month)
        daily = pdd.pending(conn, month)
    out = []
    for e in emps:
        b, a, s = bonuses.get(e["id"], []), advances.get(e["id"], []), shorts.get(e["id"], [])
        li = loans.get(e["id"], [])
        lw = live.get(e["id"], [])
        dd = daily.get(e["id"], {})
        if not e["is_active"] and not (b or a or s or li or lw or any(dd.values())):
            continue
        base = 0.0                      # daily-rate payroll: regular salary = stored daily salary records only
        row = {"employee_id": e["id"], "emp_code": e["emp_code"], "name": e["full_name"], "position": e["position"],
               "location": f"Own Shop: {e['shop_name']}" if e["shop_id"] else WAREHOUSE, "nic": e["nic"],
               "sr_code": e["sr_code"] or "", "active": e["is_active"], "base": round(base, 2),
               "bonus_items": b, "advance_items": a, "shortage_items": s, "loan_items": li, "live_items": lw,
               "daily_rate": e.get("daily_rate") or 0.0}
        pdd.apply(row, dd)
        _totals(row)
        out.append(row)
    return out


def _totals(row):
    row["bonuses"] = round(sum(i["amount"] for i in row["bonus_items"]), 2)
    row["advances"] = round(sum(i["amount"] for i in row["advance_items"]), 2)
    row["shortages"] = round(sum(i["deduct"] for i in row["shortage_items"]), 2)
    row["shortage_gross"] = round(sum(i["value"] for i in row["shortage_items"]), 2)
    row["waived"] = round(sum(i["waived"] for i in row["shortage_items"]), 2)
    row.setdefault("loan_items", [])
    row.setdefault("live_items", [])
    for k in ("daily_items", "comm_items", "pay_items"):
        row.setdefault(k, [])
    # Attendance Salary = the saved day salaries themselves (rate × 1.0 or × 0.5 at the time), never recomputed
    row["daily_salary"] = round(sum(i["amount"] for i in row["daily_items"]), 2)
    # Days Came: Present = 1.0, Half Day = 0.5 (e.g. 20 full + 3 half = 21.5)
    row["days_full"] = sum(1 for i in row["daily_items"] if i.get("fraction", 1.0) >= 1.0)
    row["days_half"] = sum(1 for i in row["daily_items"] if i.get("fraction", 1.0) < 1.0)
    row["days_present"] = round(sum(i.get("fraction", 1.0) for i in row["daily_items"]), 2)
    row["days_text"] = pdd.fmt_days(row["days_present"])
    row["commissions"] = round(sum(i["amount"] for i in row["comm_items"]), 2)
    row["salary_payments"] = round(sum(i["amount"] for i in row["pay_items"]), 2)
    row["regular"] = round(row["base"] + row["daily_salary"], 2)       # base only on months closed before daily pay
    # staff salary cost read by Finance (Live wages stay outside, as before)
    row["gross_pay"] = round(row["regular"] + row["bonuses"] + row["commissions"], 2)
    row["loans"] = round(sum(i["deduct"] for i in row["loan_items"]), 2)
    row["loan_balance"] = round(sum(i["balance_after"] for i in row["loan_items"]), 2)
    row["live_wages"] = round(sum(i["amount"] for i in row["live_items"]), 2)
    # Total Gross Earnings = Regular Daily Salary + Live Processing Wages + Owner-Decided Commission (+ Bonuses)
    row["earnings"] = round(row["regular"] + row["live_wages"] + row["commissions"] + row["bonuses"], 2)
    # Net = Gross − Salary Payments − Salary Advances − Loan Installments − SR Route / Route Cash / Shop Cash Shortages
    row["net"] = round(row["earnings"] - row["salary_payments"] - row["advances"] - row["loans"]
                       - row["shortages"], 2)
    row["sr_shortages"] = round(sum(i["deduct"] for i in row["shortage_items"] if i.get("kind") not in ("SHOP",)), 2)
    row["route_cash_shortages"] = round(sum(i["deduct"] for i in row["shortage_items"]
                                            if i.get("kind") == "ROUTECASH"), 2)
    row["shop_shortages"] = round(sum(i["deduct"] for i in row["shortage_items"] if i.get("kind") == "SHOP"), 2)
    row["kg_shortages"] = round(sum(i["deduct"] for i in row["shortage_items"] if i.get("kind", "SR") == "SR"), 2)


def _closed_payroll(conn, month):
    out = []
    for l in conn.execute("SELECT * FROM payroll_lines WHERE month = ? ORDER BY emp_code", (month,)).fetchall():
        items = conn.execute("SELECT * FROM payroll_line_items WHERE month = ? AND employee_id = ? ORDER BY id",
                             (month, l["employee_id"])).fetchall()
        row = {"employee_id": l["employee_id"], "emp_code": l["emp_code"], "name": l["name"],
               "position": l["position"], "location": l["location"], "nic": "", "sr_code": "", "active": 1,
               "base": l["base"], "bonus_items": [], "advance_items": [], "shortage_items": [], "loan_items": [],
               "live_items": [{"id": w["ledger_id"], "run_no": w["run_no"], "date": w["run_date"],
                               "animal": w["animal"], "amount": w["amount"]} for w in conn.execute(
                   "SELECT * FROM payroll_live_wages WHERE month = ? AND employee_id = ? ORDER BY run_date, run_no",
                   (month, l["employee_id"])).fetchall()]}
        for rp in conn.execute("""SELECT r.*, ln.loan_no, ln.amount AS loan_amount, ln.installment, ln.start_month
                                  FROM employee_loan_repayments r JOIN employee_loans ln ON ln.id = r.loan_id
                                  WHERE r.source = 'PAYROLL' AND r.payroll_month = ? AND ln.employee_id = ?
                                  ORDER BY r.id""", (month, l["employee_id"])).fetchall():
            row["loan_items"].append({"id": rp["loan_id"], "loan_no": rp["loan_no"], "amount": rp["loan_amount"],
                                      "installment": rp["installment"], "normal": rp["installment"],
                                      "deduct": rp["amount"], "balance_after": rp["balance_after"],
                                      "balance_before": round(rp["balance_after"] + rp["amount"], 2),
                                      "paid_before": round(rp["loan_amount"] - rp["balance_after"] - rp["amount"], 2),
                                      "override": False, "reason": rp["notes"], "start_month": rp["start_month"],
                                      "detail": rp["notes"]})
        for i in items:
            if i["kind"] == "BONUS":
                row["bonus_items"].append({"id": i["ref_id"], "label": i["label"], "amount": i["amount"]})
            elif i["kind"] == "ADVANCE":
                d, _, notes = i["detail"].partition(" | ")
                row["advance_items"].append({"id": i["ref_id"], "adv_no": i["ref_no"], "date": d,
                                             "method": i["label"], "amount": i["amount"], "notes": notes})
            else:
                parts = (i["detail"].split(" | ") + [""] * 6)[:6]
                ref = i["ref_no"] or ""
                kind = "SHOP" if ref.startswith("SCS-") else ("ROUTECASH" if ref.startswith("RCH-") else "SR")
                row["shortage_items"].append({"id": i["ref_id"], "kind": kind, "uid": f"{kind}-{i['ref_id']}",
                                              "shortage_no": i["ref_no"], "session_no": parts[0],
                                              "day": parts[1], "route": parts[2], "product": i["label"],
                                              "shortage_kg": float(parts[3] or 0), "unload_no": parts[4],
                                              "waive_reason": parts[5], "value": i["gross"], "waived": i["waived"],
                                              "deduct": i["amount"], "period_month": month})
        pdd.apply(row, pdd.locked(conn, month, l["employee_id"]))
        _totals(row)
        out.append(row)
    return out


def payroll_totals(rows):
    k = ("base", "bonuses", "live_wages", "advances", "loans", "shortages", "net", "daily_salary", "days_present",
         "commissions", "salary_payments", "regular", "earnings", "days_full", "days_half")
    t = {x: round(sum(r[x] for r in rows), 2) for x in k}
    t["employees"] = len(rows)
    t["payable"] = round(sum(max(r["net"], 0) for r in rows), 2)
    return t


def employee_breakdown(month, employee_id):
    return next((r for r in compute_payroll(month) if r["employee_id"] == employee_id), None)


# --------------------------------------------------------------------------- #
# Payroll Month-End
# --------------------------------------------------------------------------- #
def close_month(month, pay_date, post_expense=False, expense_method="CASH", notes=""):
    """Lock the open payroll month:
    1. its advances and SR route shortages are marked DEDUCTED (never deducted again);
    2. the per-employee results and detail lines are stored (payslips reprint from them);
    3. a negative net (deductions bigger than pay) is carried into next month as an advance;
    4. optionally the total net salaries are posted to Finance as a 'Monthly Staff Salaries' monthly expense;
    5. the next payroll month opens."""
    db._check_date(pay_date)
    with get_connection() as conn:
        _require_open(conn, month, "Month-End")
    rows = compute_payroll(month)
    if not rows:
        raise ValidationError("There are no employees on this payroll.")
    T = payroll_totals(rows)
    nxt = _next_month(month)
    with get_connection() as conn:
        _require_open(conn, month, "Month-End")
        for r in rows:
            conn.execute("""INSERT INTO payroll_lines (month, employee_id, emp_code, name, position, location, base,
                                bonuses, advances, shortages, net, loans, live_wages, daily_salary, days_present,
                                commissions, salary_payments)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                         (month, r["employee_id"], r["emp_code"], r["name"], r["position"], r["location"], r["base"],
                          r["bonuses"], r["advances"], r["shortages"], r["net"], r["loans"], r["live_wages"],
                          r["daily_salary"], r["days_present"], r["commissions"], r["salary_payments"]))
            pdd.lock(conn, month, r)            # daily salary / commissions / salary payments → LOCKED
            for w in r["live_items"]:           # Live processing wages: snapshot + lock the ledger lines
                conn.execute("""INSERT INTO payroll_live_wages (month, employee_id, ledger_id, run_no, run_date, animal,
                                    amount) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                             (month, r["employee_id"], w["id"], w["run_no"], w["date"], w["animal"], w["amount"]))
                conn.execute("""UPDATE live_labor_payroll_ledger SET status = 'LOCKED', payroll_month = ?
                                WHERE id = ? AND status = 'OPEN'""", (month, w["id"]))
            for li in r["loan_items"]:          # loan installments: repayment ledger + balance + completion
                if li["deduct"] <= 0.004:
                    continue
                bal, _ = _loan_balance(conn, li["id"])
                take = round(min(li["deduct"], bal), 2)
                if take <= 0.004:
                    continue
                rno = _next_code(conn, "employee_loan_repayments", "repay_no", "ELR", 5)
                after = round(bal - take, 2)
                conn.execute("""INSERT INTO employee_loan_repayments (repay_no, loan_id, repay_date, amount, source,
                                    payroll_month, balance_after, notes) VALUES (?, ?, ?, ?, 'PAYROLL', ?, ?, ?)""",
                             (rno, li["id"], pay_date, take, month, after,
                              li["reason"] if li["override"] else li.get("detail", "")))
                if li.get("scheduled"):
                    for sid in li["schedule_ids"]:
                        conn.execute("""UPDATE employee_loan_schedule SET status = 'PAID', paid_amount = amount,
                                            paid_month = ?, repay_no = ?, updated_at = datetime('now','localtime')
                                        WHERE id = ? AND status = 'PENDING'""", (month, rno, sid))
                    _loan_event(conn, li["id"], "PAYROLL", f"{rno} payroll {month}: Rs. {take:,.2f} — "
                                                           f"{li.get('detail', '')}; balance Rs. {after:,.2f}")
                if after <= 0.004:
                    conn.execute("UPDATE employee_loans SET status = 'COMPLETED', completed_month = ? WHERE id = ?",
                                 (month, li["id"]))
            for b in r["bonus_items"]:
                conn.execute("""INSERT INTO payroll_line_items (month, employee_id, kind, ref_id, label, amount)
                                VALUES (?, ?, 'BONUS', ?, ?, ?)""", (month, r["employee_id"], b["id"], b["label"],
                                                                     b["amount"]))
            for a in r["advance_items"]:
                conn.execute("""INSERT INTO payroll_line_items (month, employee_id, kind, ref_id, ref_no, label, detail,
                                    amount) VALUES (?, ?, 'ADVANCE', ?, ?, ?, ?, ?)""",
                             (month, r["employee_id"], a["id"], a["adv_no"], a["method"],
                              f'{a["date"]} | {a["notes"]}', a["amount"]))
                conn.execute("""UPDATE salary_advances SET status = 'DEDUCTED', settled_month = ?
                                WHERE id = ? AND status = 'OPEN'""", (month, a["id"]))
            for x in r["shortage_items"]:
                conn.execute("""INSERT INTO payroll_line_items (month, employee_id, kind, ref_id, ref_no, label, detail,
                                    gross, waived, amount) VALUES (?, ?, 'SHORTAGE', ?, ?, ?, ?, ?, ?, ?)""",
                             (month, r["employee_id"], x["id"], x["shortage_no"], x["product"],
                              f'{x["session_no"]} | {x["day"]} | {x["route"]} | {x["shortage_kg"]} | '
                              f'{x["unload_no"]} | {x["waive_reason"]}', x["value"], x["waived"], x["deduct"]))
                if x.get("kind") == "ROUTECASH":
                    conn.execute("""UPDATE route_cash_handovers SET status = 'DEDUCTED', settled_month = ?
                                    WHERE id = ? AND status = 'PENDING'""", (month, x["id"]))
                    continue
                if x.get("kind") == "SHOP":
                    conn.execute("""UPDATE shop_cash_shortages SET status = 'DEDUCTED', settled_month = ?
                                    WHERE id = ? AND status = 'PENDING'""", (month, x["id"]))
                    continue
                conn.execute("""UPDATE sr_shortages SET status = 'DEDUCTED', resolved_date = ?, resolved_notes = ?
                                WHERE id = ? AND status = 'PENDING'""",
                             (pay_date, f"Payroll {month}: deducted Rs. {x['deduct']:,.2f}"
                                        + (f", waived Rs. {x['waived']:,.2f} ({x['waive_reason']})" if x["waived"]
                                           else ""), x["id"]))
            if r["net"] < -0.004:          # owes more than earned → carry the balance to next month
                no = _next_code(conn, "salary_advances", "adv_no", "ADV", 5)
                conn.execute("""INSERT INTO salary_advances (adv_no, employee_id, adv_date, payroll_month, amount,
                                    method, notes) VALUES (?, ?, ?, ?, ?, 'CARRY', ?)""",
                             (no, r["employee_id"], pay_date, nxt, round(-r["net"], 2),
                              f"Balance carried forward from payroll {month} (deductions exceeded pay)"))
                _log(conn, month, "Negative balance carried forward", f"{r['emp_code']} Rs. {-r['net']:,.2f} → {no}")
        conn.execute("""UPDATE payroll_months SET status = 'CLOSED', closed_at = datetime('now','localtime'),
                            pay_date = ?, employees = ?, total_base = ?, total_bonus = ?, total_adv = ?,
                            total_short = ?, total_net = ?, notes = ?, total_loans = ?, total_live = ?,
                            total_daily = ?, total_comm = ?, total_paid = ? WHERE month = ?""",
                     (pay_date, T["employees"], T["base"], T["bonuses"], T["advances"], T["shortages"], T["payable"],
                      (notes or "").strip(), T["loans"], T["live_wages"], T["daily_salary"], T["commissions"],
                      T["salary_payments"], month))
        if not conn.execute("SELECT 1 FROM payroll_months WHERE month = ?", (nxt,)).fetchone():
            conn.execute("INSERT INTO payroll_months (month) VALUES (?)", (nxt,))
        else:
            conn.execute("UPDATE payroll_months SET status = 'OPEN' WHERE month = ?", (nxt,))
        if post_expense and T["payable"] > 0:
            conn.execute("INSERT OR IGNORE INTO expense_categories (name) VALUES (?)", (SALARY_CATEGORY,))
        _log(conn, month, "Payroll Month-End",
             f"{T['employees']} employee(s): daily salary {T['daily_salary']:,.2f} "
             f"({pdd.fmt_days(T['days_present'])} day(s)) + "
             f"commission {T['commissions']:,.2f} + bonuses {T['bonuses']:,.2f} + Live processing "
             f"wages {T['live_wages']:,.2f} − salary payments {T['salary_payments']:,.2f} − advances "
             f"{T['advances']:,.2f} − loan installments {T['loans']:,.2f} − shortages {T['shortages']:,.2f} = net "
             f"payable {T['payable']:,.2f}. "
             f"Next month {nxt} opened.")
    expense_no, expense_error = None, None
    if post_expense and T["payable"] > 0:
        import finance_db
        try:
            with get_connection() as conn:
                cat = conn.execute("SELECT id FROM expense_categories WHERE name = ?", (SALARY_CATEGORY,)).fetchone()[0]
            expense_no = finance_db.add_expense(pay_date, cat, T["payable"], expense_method,
                                                f"Net staff salaries — payroll {month} ({T['employees']} employees)",
                                                allocation="MONTHLY", period_month=month)
            with get_connection() as conn:
                conn.execute("UPDATE payroll_months SET expense_no = ? WHERE month = ?", (expense_no, month))
                _log(conn, month, "Posted to Finance", f"{expense_no} Rs. {T['payable']:,.2f} ({SALARY_CATEGORY})")
        except ValidationError as e:
            expense_error = str(e)
    return {"month": month, "next_month": nxt, "totals": T, "expense_no": expense_no, "expense_error": expense_error}


def set_report_path(month, path):
    with get_connection() as conn:
        conn.execute("UPDATE payroll_months SET report_path = ? WHERE month = ?", (path, month))


def get_audit_log(limit=500):
    with get_connection() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM payroll_audit_log ORDER BY id DESC LIMIT ?",
                                              (limit,)).fetchall()]


def is_payroll_settled_shortage(conn, ids):
    """Shortages already deducted by a closed payroll month (Finance must not undo them)."""
    if not ids:
        return []
    ph = ",".join("?" * len(ids))
    return [r[0] for r in conn.execute(
        f"""SELECT DISTINCT x.shortage_no FROM payroll_line_items i JOIN sr_shortages x
                ON x.id = i.ref_id AND x.shortage_no = i.ref_no
            WHERE i.kind = 'SHORTAGE' AND i.ref_id IN ({ph})""", [int(i) for i in ids]).fetchall()]


# --------------------------------------------------------------------------- #
# Excel results (same shape as reports_center → export_multi)
# --------------------------------------------------------------------------- #
def excel_results(month):
    rows = compute_payroll(month)
    T = payroll_totals(rows)
    st = month_status(month)
    head = f"Payroll Month {month} · {'CLOSED (locked)' if st == 'CLOSED' else 'OPEN (live figures)'}"
    sheet = [{"emp_code": r["emp_code"], "name": r["name"], "position": r["position"], "location": r["location"],
              "days": r["days_present"], "full": r["days_full"], "half": r["days_half"],
              "rate": r.get("daily_rate", 0), "daily": r["regular"],
              "comm": r["commissions"], "pays": r["salary_payments"],
              "base": r["base"], "bonuses": r["bonuses"], "live": r["live_wages"], "gross": r["earnings"],
              "advances": r["advances"],
              "loans": r["loans"], "route_sh": round(r["shortages"] - r["shop_shortages"], 2),
              "shop_sh": r["shop_shortages"], "shortages": r["shortages"], "net": r["net"],
              "loan_bal": r["loan_balance"]} for r in rows]
    sheet.append({"emp_code": "TOTAL", "name": f"{len(rows)} employee(s)", "base": T["base"], "bonuses": T["bonuses"],
                  "days": T["days_present"], "full": T["days_full"], "half": T["days_half"],
                  "daily": T["regular"], "comm": T["commissions"],
                  "pays": T["salary_payments"],
                  "live": T["live_wages"], "gross": T["earnings"],
                  "advances": T["advances"], "loans": T["loans"],
                  "route_sh": round(sum(x["route_sh"] for x in sheet), 2),
                  "shop_sh": round(sum(x["shop_sh"] for x in sheet), 2),
                  "shortages": T["shortages"], "net": T["net"],
                  "loan_bal": round(sum(x["loan_bal"] for x in sheet), 2), "_subtotal": True})
    main = {"header": head,
            "columns": [("emp_code", "Emp ID", "text", 80), ("name", "Employee", "text", 170),
                        ("position", "Job Position", "text", 150), ("location", "Location", "text", 150),
                        ("full", "Full Days (Present)", "int", 80), ("half", "Half Days", "int", 70),
                        ("days", "Days Came (payable days)", "days", 90),
                        ("rate", "Current Daily Rate", "money", 100),
                        ("daily", "Regular Daily Salary Generated", "money", 120),
                        ("live", "Live Processing Wages", "money", 110),
                        ("comm", "Owner-Decided Commission", "money", 110)]
                       + ([("bonuses", "Bonuses / Allowances", "money", 110)] if T["bonuses"] else [])
                       + [("gross", "Total Gross Earnings", "money", 110),
                        ("pays", "Salary Payments Made", "money", 110), ("advances", "Salary Advances", "money", 100),
                        ("loans", "Loan Installment Deduction", "money", 120),
                        ("route_sh", "SR Route Shortages (kg + cash handover)", "money", 140),
                        ("shop_sh", "Shop Cash Shortages", "money", 110), ("net", "Net Payable", "money", 110),
                        ("loan_bal", "Remaining Loan Balance", "money", 120)],
            "rows": sheet,
            "summary": [("Employees", T["employees"], "int"), ("Full days (Present)", T["days_full"], "int"),
                        ("Half days", T["days_half"], "int"), ("Days came (payable days)", T["days_present"], "days"),
                        ("Regular Daily Salary", T["regular"], "money"),
                        ("Live Processing Wages", T["live_wages"], "money"),
                        ("Owner-Decided Commission", T["commissions"], "money")]
                       + ([("Bonuses / Allowances", T["bonuses"], "money")] if T["bonuses"] else [])
                       + [("Total Gross Earnings", T["earnings"], "money"),
                        ("Salary Payments Made", T["salary_payments"], "money"),
                        ("Advances Deducted", T["advances"], "money"),
                        ("Loan Installments Deducted", T["loans"], "money"),
                        ("Shortages Deducted", T["shortages"], "money"), ("Net Payable", T["payable"], "money")],
            "note": "Days Came = Present days + 0.5 × Half Days. Regular Daily Salary = the sum of the saved day salaries "
                    "(Present = 1.0 × that day's saved rate, Half Day = 0.5 ×). Total Gross Earnings = Regular Daily "
                    "Salary + Live Processing Wages + Owner-Decided Commission (+ Bonuses/Allowances). Net Payable = Gross − Salary "
                    "Payments Made − Salary Advances − Loan Installment − SR Route Shortages (unload kg + route cash "
                    "handover) − Shop Cash Shortages."}
    bon = [{"emp_code": r["emp_code"], "name": r["name"], "label": b["label"], "amount": b["amount"]}
           for r in rows for b in r["bonus_items"]]
    adv = [{"emp_code": r["emp_code"], "name": r["name"], "adv_no": a["adv_no"], "date": a["date"],
            "method": ADV_METHODS.get(a["method"], "Carried forward"), "notes": a["notes"], "amount": a["amount"]}
           for r in rows for a in r["advance_items"]]
    sho = [{"emp_code": r["emp_code"], "name": r["name"], "no": x["shortage_no"], "session": x["session_no"],
            "day": x["day"], "route": x["route"], "product": x["product"], "kg": x["shortage_kg"], "value": x["value"],
            "waived": x["waived"], "reason": x["waive_reason"], "deduct": x["deduct"]}
           for r in rows for x in r["shortage_items"]]
    loans_sheet = loan_summary_result(month, rows, head)
    lw = [{"emp_code": r["emp_code"], "name": r["name"], "run_no": w["run_no"], "date": w["date"],
           "animal": w["animal"], "amount": w["amount"]} for r in rows for w in r["live_items"]]
    live_sheet = ("Live Processing Wages", {"header": head, "rows": lw,
                  "columns": [("emp_code", "Emp ID", "text", 80), ("name", "Employee", "text", 170),
                              ("run_no", "Live Run ID", "text", 120), ("date", "Run Date", "date", 90),
                              ("animal", "Animal", "text", 80), ("amount", "Earned Wage (Rs.)", "money", 115)],
                  "summary": [("Total", round(sum(x["amount"] for x in lw), 2), "money")],
                  "note": "Wages entered on Live Chicken / Pork processing runs (live_labor_payroll_ledger)."})
    ds = [{"emp_code": r["emp_code"], "name": r["name"], "date": x["date"],
           "day": "Half Day" if x.get("fraction", 1.0) < 1.0 else "Present", "frac": x.get("fraction", 1.0),
           "rate": x["rate"], "amount": x["amount"]} for r in rows for x in r["daily_items"]]
    cs = [{"emp_code": r["emp_code"], "name": r["name"], "no": x["no"], "date": x["date"], "notes": x["notes"],
           "amount": x["amount"]} for r in rows for x in r["comm_items"]]
    ps = [{"emp_code": r["emp_code"], "name": r["name"], "no": x["no"], "date": x["date"],
           "method": pdd.PAY_METHODS.get(x["method"], x["method"]), "notes": x["notes"], "amount": x["amount"]}
          for r in rows for x in r["pay_items"]]
    emp_cols = [("emp_code", "Emp ID", "text", 80), ("name", "Employee", "text", 170)]
    extra = [("Daily Salary", {"header": head, "rows": ds,
                               "columns": emp_cols + [("date", "Work Date", "date", 95),
                                                      ("day", "Attendance", "text", 80),
                                                      ("frac", "Payable Day", "days", 70),
                                                      ("rate", "Daily Rate at the Time", "money", 120),
                                                      ("amount", "Day's Salary", "money", 100)],
                               "summary": [("Full days (Present)", sum(1 for x in ds if x["frac"] >= 1), "int"),
                                           ("Half days", sum(1 for x in ds if x["frac"] < 1), "int"),
                                           ("Days came", round(sum(x["frac"] for x in ds), 2), "days"),
                                           ("Total", round(sum(x["amount"] for x in ds), 2), "money")],
                               "note": "One line per Present / Half Day; the rate is the one saved when the day was "
                                       "generated. Day's Salary = rate × 1.0 (Present) or × 0.5 (Half Day)."}),
             ("Commissions", {"header": head, "rows": cs,
                              "columns": emp_cols + [("no", "Commission No.", "text", 95), ("date", "Date", "date", 90),
                                                     ("notes", "Notes / Reference", "text", 220),
                                                     ("amount", "Commission", "money", 100)],
                              "summary": [("Total", round(sum(x["amount"] for x in cs), 2), "money")]}),
             ("Salary Payments", {"header": head, "rows": ps,
                                  "columns": emp_cols + [("no", "Payment No.", "text", 95), ("date", "Date", "date", 90),
                                                         ("method", "Method", "text", 100),
                                                         ("notes", "Notes", "text", 200),
                                                         ("amount", "Paid", "money", 100)],
                                  "summary": [("Total", round(sum(x["amount"] for x in ps), 2), "money")]})]
    return [("Payroll Sheet", main)] + extra + [live_sheet, ("Employee Loans Summary", loans_sheet),
            ("Bonuses & Allowances", {"header": head, "rows": bon,
                                      "columns": [("emp_code", "Emp ID", "text", 80), ("name", "Employee", "text", 170),
                                                  ("label", "Bonus / Allowance", "text", 180),
                                                  ("amount", "Amount", "money", 100)],
                                      "summary": [("Total", round(sum(b["amount"] for b in bon), 2), "money")]}),
            ("Salary Advances", {"header": head, "rows": adv,
                                 "columns": [("emp_code", "Emp ID", "text", 80), ("name", "Employee", "text", 170),
                                             ("adv_no", "Advance No.", "text", 95), ("date", "Date", "date", 90),
                                             ("method", "Method", "text", 110), ("notes", "Notes", "text", 200),
                                             ("amount", "Amount", "money", 100)],
                                 "summary": [("Total", round(sum(a["amount"] for a in adv), 2), "money")]}),
            ("Shortages (SR + Shop Cash)", {"header": head, "rows": sho,
                                    "columns": [("emp_code", "Emp ID", "text", 80), ("name", "Employee", "text", 150),
                                                ("no", "Shortage No.", "text", 95), ("session", "Session", "text", 85),
                                                ("day", "Date", "date", 90), ("route", "Route / Own Shop", "text", 140),
                                                ("product", "Product", "text", 120), ("kg", "Short (kg)", "kg", 80),
                                                ("value", "Actual Shortage", "money", 105), ("waived", "Waived", "money", 90),
                                                ("reason", "Waiver Reason", "text", 160),
                                                ("deduct", "Approved Deduction", "money", 115)],
                                    "summary": [("Shortage Value", round(sum(x["value"] for x in sho), 2), "money"),
                                                ("Waived", round(sum(x["waived"] for x in sho), 2), "money"),
                                                ("Deducted", round(sum(x["deduct"] for x in sho), 2), "money")]})]


def loan_summary_result(month, rows=None, head=""):
    """Employee Loans Summary for a payroll month (Excel / Month-End): every loan that was active in the month."""
    rows = rows if rows is not None else compute_payroll(month)
    this = {li["id"]: li for r in rows for li in r["loan_items"]}
    import calendar
    y, m = int(month[:4]), int(month[5:7])
    end = f"{month}-{calendar.monthrange(y, m)[1]:02d}"
    out = []
    with get_connection() as conn:
        for l in conn.execute("""SELECT l.*, e.emp_code, e.full_name FROM employee_loans l
                                 JOIN employees e ON e.id = l.employee_id
                                 WHERE l.loan_date <= ? AND (l.completed_month IS NULL OR l.completed_month >= ?)
                                 ORDER BY e.emp_code, l.loan_date""", (end, month)).fetchall():
            paid = conn.execute("""SELECT COALESCE(SUM(amount), 0) FROM employee_loan_repayments WHERE loan_id = ?
                                   AND ((source = 'PAYROLL' AND payroll_month <= ?) OR
                                        (source = 'DIRECT' AND repay_date <= ?))""", (l["id"], month, end)).fetchone()[0]
            direct = conn.execute("""SELECT COALESCE(SUM(amount), 0) FROM employee_loan_repayments WHERE loan_id = ?
                                     AND source = 'DIRECT' AND substr(repay_date, 1, 7) = ?""",
                                  (l["id"], month)).fetchone()[0]
            li = this.get(l["id"])
            ded = li["deduct"] if li else 0.0
            open_month = month_status(month) == "OPEN"
            paid_total = round(paid + (ded if open_month else 0), 2)     # open month: include this month's deduction
            bal = round(l["amount"] - paid_total, 2)
            nd = fd_ = None
            if l["scheduled"]:
                nd, fd_ = conn.execute("""SELECT MIN(CASE WHEN status = 'PENDING' AND due_date > ? THEN due_date END),
                                                 MAX(due_date) FROM employee_loan_schedule
                                          WHERE loan_id = ? AND status != 'SKIPPED'""", (end, l["id"])).fetchone()
            out.append({"loan_no": l["loan_no"], "emp": l["emp_code"], "name": l["full_name"],
                        "freq": LOAN_FREQS.get(l["frequency"], "Monthly"), "next_due": nd, "final_due": fd_,
                        "date": l["loan_date"], "start": l["start_month"], "amount": l["amount"],
                        "inst": l["installment"], "deducted": ded, "direct": round(direct, 2), "paid": paid_total,
                        "balance": bal, "status": "Completed" if bal <= 0.004 else
                        ("Paused this month" if li and li.get("override") and ded == 0 else "Active"),
                        "note": (li["reason"] if li and li.get("override") else
                                 (li.get("detail", "") if li and li.get("scheduled") else ""))})
    T = {k: round(sum(r[k] for r in out), 2) for k in ("amount", "deducted", "direct", "paid", "balance")}
    if len(out) > 1:
        out.append({"loan_no": "TOTAL", "name": f"{len(out)} loan(s)", "_subtotal": True, **T})
    return {"header": head,
            "columns": [("loan_no", "Loan ID", "text", 90), ("emp", "Emp ID", "text", 75),
                        ("name", "Employee", "text", 160), ("date", "Loan Date", "date", 90),
                        ("freq", "Repayment", "text", 80), ("start", "Start Month", "text", 85),
                        ("amount", "Total Loan", "money", 105), ("inst", "Installment", "money", 100), ("deducted", "Deducted This Month", "money", 120),
                        ("direct", "Direct Repayments This Month", "money", 150),
                        ("paid", "Total Paid So Far", "money", 115), ("balance", "Remaining Balance", "money", 120),
                        ("next_due", "Next Due", "date", 90), ("final_due", "Final Payoff", "date", 90),
                        ("status", "Status", "text", 120), ("note", "Installments / pause reason", "text", 220)],
            "rows": out,
            "summary": [("Loans", len([r for r in out if not r.get("_subtotal")]), "int"),
                        ("Deducted in Payroll", T["deducted"], "money"), ("Direct Repayments", T["direct"], "money"),
                        ("Remaining Balance", T["balance"], "money")],
            "note": "Remaining Balance = Total Loan − all repayments up to the end of the month (payroll installments "
                    "and direct repayments)."}
