"""Staff & Payroll — daily-rate salary, attendance, commissions and salary payments.

No monthly base salary: an employee's regular salary is built ONLY from stored daily salary records —
one per Present working date — at the Daily Salary Rate that applied on that date (snapshotted on the record).

Tables (all additive)
    employees.daily_rate            the owner-set Daily Salary Rate (Rs.) used for new dates
    employee_rate_history           every rate change with its effective-from date (history is never rewritten)
    employee_attendance             one row per employee per date: PRESENT / HALF / ABSENT (no row = Not Yet Recorded)
    employee_attendance_audit       every change of an already-saved attendance (edited_date, old, new, reason)
    employee_daily_salary           one row per employee per Present / Half Day date (UNIQUE): daily_rate_at_time,
                                    day_fraction (1.0 Present, 0.5 Half Day), amount = rate × fraction,
                                    status OPEN → LOCKED by Payroll Month-End, or VOID (→ Absent)
    employee_commissions            owner-decided commission (COM-00001 …), OPEN → LOCKED
    employee_salary_payments        salary paid during the month (SPY-00001 …), OPEN → LOCKED

Gross = Regular Daily Salary + Live Processing Wages + Commission (+ any Bonuses / Allowances entered)
Net   = Gross − Salary Payments − Loan Installments − Salary Advances − Shortages
Loans, advances and shortages are computed exactly as before (payroll_db) — this module never touches them.
"""
from datetime import date, datetime

import database as db
from database import ValidationError, get_connection, _next_code

STATUS_TEXT = {"PRESENT": "Present", "HALF": "Half Day", "ABSENT": "Absent", None: "Not Yet Recorded"}
DAY_FRACTION = {"PRESENT": 1.0, "HALF": 0.5}          # share of the daily rate earned for the day
STATUSES = ("PRESENT", "HALF", "ABSENT")


def fmt_days(v):
    """Days as people write them: 21 or 21.5 (never 21.0)."""
    v = round(float(v or 0), 2)
    return f"{v:,.0f}" if abs(v - round(v)) < 1e-9 else f"{v:,.2f}".rstrip("0").rstrip(".")


def _fraction_of(row):
    try:
        f = row["day_fraction"]
    except (KeyError, IndexError):
        f = None
    return 1.0 if f is None else float(f)
PAY_METHODS = {"CASH": "Cash", "BANK": "Bank Transfer"}
SOURCES = {"DAILY": "Regular Daily Salary", "LIVE": "Live Processing Wages", "COMMISSION": "Owner-Decided Commission",
           "BONUS": "Bonus / Allowance", "PAYMENT": "Salary Payment", "ADVANCE": "Salary Advance",
           "LOAN": "Loan Installment", "SHORTAGE": "Shortage Deduction"}


def init(conn):
    db._add_column(conn, "employees", "daily_rate", "REAL NOT NULL DEFAULT 0")
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS employee_rate_history (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            employee_id    INTEGER NOT NULL REFERENCES employees(id),
            daily_rate     REAL    NOT NULL CHECK (daily_rate >= 0),
            effective_from TEXT    NOT NULL,                     -- YYYY-MM-DD
            changed_at     TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
            note           TEXT    NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS idx_rate_hist ON employee_rate_history(employee_id, effective_from);
        CREATE TABLE IF NOT EXISTS employee_attendance (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            employee_id INTEGER NOT NULL REFERENCES employees(id),
            att_date    TEXT    NOT NULL,
            status      TEXT    NOT NULL CHECK (status IN ('PRESENT', 'ABSENT')),
            created_at  TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
            updated_at  TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
            UNIQUE (employee_id, att_date)
        );
        CREATE TABLE IF NOT EXISTS employee_attendance_audit (
            id               INTEGER PRIMARY KEY AUTOINCREMENT,
            employee_id      INTEGER NOT NULL REFERENCES employees(id),
            att_date         TEXT    NOT NULL,
            edited_date      TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
            old_status       TEXT    NOT NULL,
            new_status       TEXT    NOT NULL,
            edit_reason_note TEXT    NOT NULL,
            salary_effect    TEXT    NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS employee_daily_salary (
            id                 INTEGER PRIMARY KEY AUTOINCREMENT,
            employee_id        INTEGER NOT NULL REFERENCES employees(id),
            work_date          TEXT    NOT NULL,
            daily_rate_at_time REAL    NOT NULL CHECK (daily_rate_at_time >= 0),
            amount             REAL    NOT NULL CHECK (amount >= 0),
            status             TEXT    NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN', 'LOCKED', 'VOID')),
            payroll_month      TEXT,                               -- set when a Payroll Month-End locks it
            generated_at       TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
            void_reason        TEXT    NOT NULL DEFAULT '',
            voided_at          TEXT,
            UNIQUE (employee_id, work_date)                        -- never two salaries for one day
        );
        CREATE TABLE IF NOT EXISTS employee_commissions (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            comm_no       TEXT    NOT NULL UNIQUE,                 -- COM-00001
            employee_id   INTEGER NOT NULL REFERENCES employees(id),
            comm_date     TEXT    NOT NULL,
            amount        REAL    NOT NULL CHECK (amount > 0),
            notes         TEXT    NOT NULL DEFAULT '',
            status        TEXT    NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN', 'LOCKED')),
            payroll_month TEXT,
            created_at    TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
        );
        CREATE TABLE IF NOT EXISTS employee_salary_payments (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            pay_no        TEXT    NOT NULL UNIQUE,                 -- SPY-00001
            employee_id   INTEGER NOT NULL REFERENCES employees(id),
            pay_date      TEXT    NOT NULL,
            amount        REAL    NOT NULL CHECK (amount > 0),
            method        TEXT    NOT NULL DEFAULT 'CASH' CHECK (method IN ('CASH', 'BANK')),
            notes         TEXT    NOT NULL DEFAULT '',
            status        TEXT    NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN', 'LOCKED')),
            payroll_month TEXT,
            created_at    TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
        );
    """)
    _allow_half_day(conn)
    # 1.0 = Present day, 0.5 = Half Day; every day saved before this upgrade was a full Present day
    db._add_column(conn, "employee_daily_salary", "day_fraction", "REAL NOT NULL DEFAULT 1")
    for col in ("daily_salary", "commissions", "salary_payments"):
        db._add_column(conn, "payroll_lines", col, "REAL NOT NULL DEFAULT 0")
    db._add_column(conn, "payroll_lines", "days_present", "INTEGER NOT NULL DEFAULT 0")
    for col in ("total_daily", "total_comm", "total_paid"):
        db._add_column(conn, "payroll_months", col, "REAL NOT NULL DEFAULT 0")


def _allow_half_day(conn):
    """One-time upgrade: the attendance status CHECK allowed only PRESENT / ABSENT. SQLite can't change a CHECK in
    place, so the table is rebuilt with HALF added — every row is copied with its id, nothing else changes."""
    sql = conn.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'employee_attendance'").fetchone()
    if not sql or "'HALF'" in sql[0]:
        return
    before = conn.execute("SELECT COUNT(*) FROM employee_attendance").fetchone()[0]
    conn.execute("DROP TABLE IF EXISTS employee_attendance_new")
    conn.execute("""CREATE TABLE employee_attendance_new (
                        id          INTEGER PRIMARY KEY AUTOINCREMENT,
                        employee_id INTEGER NOT NULL REFERENCES employees(id),
                        att_date    TEXT    NOT NULL,
                        status      TEXT    NOT NULL CHECK (status IN ('PRESENT', 'HALF', 'ABSENT')),
                        created_at  TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
                        updated_at  TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
                        UNIQUE (employee_id, att_date)
                    )""")
    conn.execute("""INSERT INTO employee_attendance_new (id, employee_id, att_date, status, created_at, updated_at)
                    SELECT id, employee_id, att_date, status, created_at, updated_at FROM employee_attendance""")
    after = conn.execute("SELECT COUNT(*) FROM employee_attendance_new").fetchone()[0]
    if after != before:
        raise RuntimeError("Attendance upgrade stopped: row count mismatch (nothing was changed).")
    conn.execute("DROP TABLE employee_attendance")
    conn.execute("ALTER TABLE employee_attendance_new RENAME TO employee_attendance")


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def _day(d, what="Date"):
    d = (d or "").strip()
    try:
        date.fromisoformat(d)
    except ValueError:
        raise ValidationError(f"{what} must be YYYY-MM-DD.", "date")
    return d


def _amt(v, what, allow_zero=False):
    try:
        x = round(float(str(v).replace(",", "").strip()), 2)
    except (TypeError, ValueError):
        raise ValidationError(f"{what} must be a number.", "amount")
    if x < 0 or (x == 0 and not allow_zero):
        raise ValidationError(f"{what} must be {'0 or more' if allow_zero else 'more than 0'}.", "amount")
    return x


def _log(conn, action, details, month=""):
    conn.execute("INSERT INTO payroll_audit_log (month, action, details) VALUES (?, ?, ?)", (month, action, details))


def _closed_months(conn):
    return {r[0] for r in conn.execute("SELECT month FROM payroll_months WHERE status = 'CLOSED'")}


def _check_month_open(conn, d, what):
    if d[:7] in _closed_months(conn):
        raise ValidationError(f"{what}: payroll {d[:7]} is closed (locked), so {d} can't be changed.")


def _emp(conn, emp_id):
    e = conn.execute("SELECT * FROM employees WHERE id = ?", (emp_id,)).fetchone()
    if not e:
        raise ValidationError("Choose the employee from the list.", "employee")
    return e


# --------------------------------------------------------------------------- #
# Daily rate (owner-adjustable, history kept)
# --------------------------------------------------------------------------- #
def set_rate(conn, emp_id, rate, effective_from=None, note=""):
    """Record a Daily Salary Rate for dates from effective_from (default today). Earlier generated days keep
    their snapshot; nothing already generated is rewritten."""
    rate = _amt(rate, "Daily Salary Rate (Rs.)", allow_zero=True)
    old = conn.execute("SELECT daily_rate FROM employees WHERE id = ?", (emp_id,)).fetchone()
    has_hist = conn.execute("SELECT 1 FROM employee_rate_history WHERE employee_id = ?", (emp_id,)).fetchone()
    if has_hist and old and abs((old[0] or 0) - rate) < 0.005:
        return False
    # the first rate ever set applies to all earlier dates too; later changes apply from today
    eff = effective_from or (date.today().isoformat() if has_hist else "2000-01-01")
    conn.execute("UPDATE employees SET daily_rate = ? WHERE id = ?", (rate, emp_id))
    conn.execute("DELETE FROM employee_rate_history WHERE employee_id = ? AND effective_from = ?", (emp_id, eff))
    conn.execute("""INSERT INTO employee_rate_history (employee_id, daily_rate, effective_from, note)
                    VALUES (?, ?, ?, ?)""", (emp_id, rate, eff, note))
    return True


def rate_on(conn, emp_id, d):
    """The Daily Salary Rate that applies on date d."""
    r = conn.execute("""SELECT daily_rate FROM employee_rate_history WHERE employee_id = ? AND effective_from <= ?
                        ORDER BY effective_from DESC, id DESC LIMIT 1""", (emp_id, d)).fetchone()
    if r:
        return r[0]
    r = conn.execute("""SELECT daily_rate FROM employee_rate_history WHERE employee_id = ?
                        ORDER BY effective_from, id LIMIT 1""", (emp_id,)).fetchone()     # before the first change
    if r:
        return r[0]
    r = conn.execute("SELECT daily_rate FROM employees WHERE id = ?", (emp_id,)).fetchone()
    return r[0] if r else 0.0


def rate_history(emp_id):
    with get_connection() as conn:
        return [dict(r) for r in conn.execute("""SELECT * FROM employee_rate_history WHERE employee_id = ?
                                                 ORDER BY effective_from DESC, id DESC""", (emp_id,)).fetchall()]


# --------------------------------------------------------------------------- #
# Attendance + daily salary generation
# --------------------------------------------------------------------------- #
def attendance_sheet(d):
    """Employees for date d: active ones plus anyone with a record that day, with status / rate / salary."""
    d = _day(d)
    with get_connection() as conn:
        rows = [dict(r) for r in conn.execute(
            """SELECT e.id, e.emp_code, e.full_name, e.is_active, e.daily_rate, p.name AS position,
                      a.status, a.updated_at, s.amount AS salary, s.status AS sal_status,
                      s.daily_rate_at_time AS sal_rate, s.day_fraction AS sal_fraction
               FROM employees e JOIN job_positions p ON p.id = e.position_id
               LEFT JOIN employee_attendance a ON a.employee_id = e.id AND a.att_date = ?
               LEFT JOIN employee_daily_salary s ON s.employee_id = e.id AND s.work_date = ?
               WHERE e.is_active = 1 OR a.id IS NOT NULL ORDER BY e.emp_code""", (d, d)).fetchall()]
        for r in rows:
            r["rate_today"] = rate_on(conn, r["id"], d)
        locked = d[:7] in _closed_months(conn)
    return {"date": d, "rows": rows, "locked": locked, "is_past": d < date.today().isoformat(),
            "present": sum(1 for r in rows if r["status"] == "PRESENT"),
            "half": sum(1 for r in rows if r["status"] == "HALF"),
            "absent": sum(1 for r in rows if r["status"] == "ABSENT"),
            "unmarked": sum(1 for r in rows if not r["status"]),
            "salary": round(sum(r["salary"] or 0 for r in rows if r["sal_status"] in ("OPEN", "LOCKED")), 2)}


def needs_reason(d, emp_id, new_status):
    """True when this change edits an already-saved attendance of a past date (confirmation + reason required)."""
    with get_connection() as conn:
        a = conn.execute("SELECT status FROM employee_attendance WHERE employee_id = ? AND att_date = ?",
                         (emp_id, d)).fetchone()
    return bool(a and a[0] != new_status and d < date.today().isoformat())


def _generate(conn, emp_id, d, fraction=1.0):
    """Daily salary for one Present (1.0) or Half Day (0.5) date — never two rows for one day.
    amount = daily rate × fraction. An OPEN day switched between Present and Half Day keeps its saved
    daily_rate_at_time and only its amount changes. Returns a short text of what happened."""
    s = conn.execute("SELECT * FROM employee_daily_salary WHERE employee_id = ? AND work_date = ?",
                     (emp_id, d)).fetchone()
    if s and s["status"] in ("OPEN", "LOCKED"):
        if abs(_fraction_of(s) - fraction) < 1e-9:
            return "already generated"                   # duplicate blocked — the stored day is kept as it is
        if s["status"] == "LOCKED":
            return "locked"
        new = round(s["daily_rate_at_time"] * fraction, 2)
        conn.execute("UPDATE employee_daily_salary SET day_fraction = ?, amount = ? WHERE id = ?",
                     (fraction, new, s["id"]))
        return f"changed day salary Rs. {s['amount']:,.2f} → Rs. {new:,.2f}"
    rate = rate_on(conn, emp_id, d)
    if rate <= 0:
        return "no daily rate set — not generated"
    amount = round(rate * fraction, 2)
    if s:                                                # a voided day becomes Present / Half Day again
        conn.execute("""UPDATE employee_daily_salary SET daily_rate_at_time = ?, amount = ?, day_fraction = ?,
                            status = 'OPEN', payroll_month = NULL, generated_at = datetime('now','localtime'),
                            void_reason = '', voided_at = NULL WHERE id = ?""", (rate, amount, fraction, s["id"]))
    else:
        conn.execute("""INSERT INTO employee_daily_salary (employee_id, work_date, daily_rate_at_time, amount,
                            day_fraction) VALUES (?, ?, ?, ?, ?)""", (emp_id, d, rate, amount, fraction))
    return f"generated Rs. {amount:,.2f}"


def save_attendance(d, marks, reasons=None):
    """marks = {employee_id: 'PRESENT' | 'HALF' | 'ABSENT'} (employees left out stay as they are / Not Yet Recorded).
    reasons = {employee_id: note} — required for every change of an already-saved past attendance.
    Present → daily salary 1.0 × rate; Half Day → 0.5 × rate; → Absent → that day's unpaid salary is voided.
    Present ↔ Half Day on a saved day re-prices it from its saved daily_rate_at_time."""
    d = _day(d, "Attendance date")
    if d > date.today().isoformat():
        raise ValidationError("Attendance can't be recorded for a future date.", "date")
    reasons = reasons or {}
    out = {"saved": 0, "generated": 0, "changed": 0, "voided": 0, "skipped": [], "edits": 0}
    with get_connection() as conn:
        _check_month_open(conn, d, "Attendance")
        is_past = d < date.today().isoformat()
        for emp_id, st in marks.items():
            if st not in STATUSES:
                continue
            e = _emp(conn, emp_id)
            old = conn.execute("SELECT * FROM employee_attendance WHERE employee_id = ? AND att_date = ?",
                               (emp_id, d)).fetchone()
            if old and old["status"] == st:
                if st in DAY_FRACTION:                   # make sure the day has its salary (e.g. rate set later)
                    res = _generate(conn, emp_id, d, DAY_FRACTION[st])
                    if res.startswith("generated"):
                        out["generated"] += 1
                continue
            effect = ""
            if old:
                note = (reasons.get(emp_id) or "").strip()
                if is_past and not note:
                    raise ValidationError(f"A reason note is required to edit the recorded attendance of "
                                          f"{e['emp_code']} {e['full_name']} on {d}.", "reason")
                sal = conn.execute("SELECT * FROM employee_daily_salary WHERE employee_id = ? AND work_date = ?",
                                   (emp_id, d)).fetchone()
                if sal and sal["status"] == "LOCKED" and (st == "ABSENT" or
                                                          abs(_fraction_of(sal) - DAY_FRACTION[st]) > 1e-9):
                    raise ValidationError(f"{e['emp_code']}'s salary for {d} was already paid in payroll "
                                          f"{sal['payroll_month']} — it can't be changed.")
                conn.execute("""UPDATE employee_attendance SET status = ?, updated_at = datetime('now','localtime')
                                WHERE id = ?""", (st, old["id"]))
                if st == "ABSENT" and sal and sal["status"] == "OPEN":
                    conn.execute("""UPDATE employee_daily_salary SET status = 'VOID', voided_at =
                                        datetime('now','localtime'), void_reason = ? WHERE id = ?""",
                                 (note or "Marked Absent", sal["id"]))
                    effect = f"daily salary Rs. {sal['amount']:,.2f} voided"
                    out["voided"] += 1
                audit_id = conn.execute(
                    """INSERT INTO employee_attendance_audit (employee_id, att_date, old_status, new_status,
                           edit_reason_note, salary_effect) VALUES (?, ?, ?, ?, ?, ?)""",
                    (emp_id, d, old["status"], st, note or "(same-day correction)", effect)).lastrowid
                out["edits"] += 1
            else:
                conn.execute("INSERT INTO employee_attendance (employee_id, att_date, status) VALUES (?, ?, ?)",
                             (emp_id, d, st))
            out["saved"] += 1
            if st in DAY_FRACTION:
                res = _generate(conn, emp_id, d, DAY_FRACTION[st])
                if res.startswith("generated") or res.startswith("changed"):
                    out["generated" if res.startswith("generated") else "changed"] = \
                        out.get("generated" if res.startswith("generated") else "changed", 0) + 1
                    effect = (effect + "; " if effect else "") + res + (" (Half Day)" if st == "HALF" else "")
                elif "no daily rate" in res:
                    out["skipped"].append(f"{e['emp_code']} {e['full_name']}")
            if old:
                if effect:                               # the salary change made after the audit row was written
                    conn.execute("UPDATE employee_attendance_audit SET salary_effect = ? WHERE id = ?",
                                 (effect, audit_id))
                _log(conn, f"Attendance edited ({d})", f"{e['emp_code']} {e['full_name']}: "
                     f"{STATUS_TEXT[old['status']]} → {STATUS_TEXT[st]} · reason: "
                     f"{(reasons.get(emp_id) or '').strip() or '—'}" + (f" · {effect}" if effect else ""), d[:7])
        if out["saved"]:
            _log(conn, f"Attendance saved ({d})", f"{out['saved']} record(s), {out['generated']} daily salary "
                 f"generated, {out['voided']} voided", d[:7])
    return out


def generate_missing(d_from, d_to):
    """Generate daily salary for every Present day in the range that has none yet (e.g. after a rate was set).
    Never duplicates and never changes an existing day."""
    d_from, d_to = _day(d_from, "From date"), _day(d_to, "To date")
    n = 0
    with get_connection() as conn:
        closed = _closed_months(conn)
        for a in conn.execute("""SELECT employee_id, att_date, status FROM employee_attendance
                                 WHERE status IN ('PRESENT', 'HALF') AND att_date BETWEEN ? AND ?""",
                              (d_from, d_to)).fetchall():
            if a["att_date"][:7] in closed:
                continue
            if _generate(conn, a["employee_id"], a["att_date"], DAY_FRACTION[a["status"]]).startswith("generated"):
                n += 1
        if n:
            _log(conn, "Daily salary generated", f"{n} missing day(s) {d_from} → {d_to}")
    return n


def attendance_audit(emp_id=None, d_from=None, d_to=None):
    sql = """SELECT x.*, e.emp_code, e.full_name FROM employee_attendance_audit x
             JOIN employees e ON e.id = x.employee_id WHERE 1 = 1"""
    p = []
    for cond, v in (("x.employee_id = ?", emp_id), ("x.att_date >= ?", d_from), ("x.att_date <= ?", d_to)):
        if v:
            sql += " AND " + cond
            p.append(v)
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(sql + " ORDER BY x.id DESC", p).fetchall()]


# --------------------------------------------------------------------------- #
# Commission + salary payments
# --------------------------------------------------------------------------- #
def add_commission(emp_id, d, amount, notes=""):
    d = _day(d, "Commission date")
    db.check_not_future(d, "Commission date")
    amt = _amt(amount, "Commission Amount (Rs.)")
    with get_connection() as conn:
        _check_month_open(conn, d, "Commission")
        e = _emp(conn, emp_id)
        no = _next_code(conn, "employee_commissions", "comm_no", "COM", 5)
        conn.execute("""INSERT INTO employee_commissions (comm_no, employee_id, comm_date, amount, notes)
                        VALUES (?, ?, ?, ?, ?)""", (no, emp_id, d, amt, (notes or "").strip()))
        _log(conn, "Commission added", f"{no} {e['emp_code']} {e['full_name']} Rs. {amt:,.2f} ({d})"
             + (f" · {notes.strip()}" if (notes or "").strip() else ""), d[:7])
    return no


def delete_commission(cid):
    with get_connection() as conn:
        c = conn.execute("SELECT * FROM employee_commissions WHERE id = ?", (cid,)).fetchone()
        if not c:
            return
        if c["status"] != "OPEN":
            raise ValidationError(f"{c['comm_no']} was paid in payroll {c['payroll_month']}, so it is locked.")
        conn.execute("DELETE FROM employee_commissions WHERE id = ?", (cid,))
        _log(conn, "Commission deleted", f"{c['comm_no']} Rs. {c['amount']:,.2f}", c["comm_date"][:7])


def add_payment(emp_id, d, amount, method="CASH", notes=""):
    d = _day(d, "Payment date")
    db.check_not_future(d, "Payment date")
    amt = _amt(amount, "Salary Payment (Rs.)")
    if method not in PAY_METHODS:
        raise ValidationError("Choose Cash or Bank Transfer.")
    with get_connection() as conn:
        _check_month_open(conn, d, "Salary payment")
        e = _emp(conn, emp_id)
        no = _next_code(conn, "employee_salary_payments", "pay_no", "SPY", 5)
        conn.execute("""INSERT INTO employee_salary_payments (pay_no, employee_id, pay_date, amount, method, notes)
                        VALUES (?, ?, ?, ?, ?, ?)""", (no, emp_id, d, amt, method, (notes or "").strip()))
        _log(conn, "Salary payment", f"{no} {e['emp_code']} {e['full_name']} Rs. {amt:,.2f} ({PAY_METHODS[method]}, "
             f"{d})", d[:7])
    return no


def delete_payment(pid):
    with get_connection() as conn:
        c = conn.execute("SELECT * FROM employee_salary_payments WHERE id = ?", (pid,)).fetchone()
        if not c:
            return
        if c["status"] != "OPEN":
            raise ValidationError(f"{c['pay_no']} was settled in payroll {c['payroll_month']}, so it is locked.")
        conn.execute("DELETE FROM employee_salary_payments WHERE id = ?", (pid,))
        _log(conn, "Salary payment deleted", f"{c['pay_no']} Rs. {c['amount']:,.2f}", c["pay_date"][:7])


def _list(table, date_col, emp_id=None, d_from=None, d_to=None, month=None):
    sql = f"""SELECT x.*, e.emp_code, e.full_name FROM {table} x JOIN employees e ON e.id = x.employee_id
              WHERE 1 = 1"""
    p = []
    for cond, v in (("x.employee_id = ?", emp_id), (f"x.{date_col} >= ?", d_from), (f"x.{date_col} <= ?", d_to),
                    (f"(substr(x.{date_col}, 1, 7) = ? OR x.payroll_month = ?)", month)):
        if v:
            sql += " AND " + cond
            p += [v, v] if "OR" in cond else [v]
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(sql + f" ORDER BY x.{date_col} DESC, x.id DESC", p).fetchall()]


def get_commissions(emp_id=None, d_from=None, d_to=None, month=None):
    return _list("employee_commissions", "comm_date", emp_id, d_from, d_to, month)


def get_payments(emp_id=None, d_from=None, d_to=None, month=None):
    return _list("employee_salary_payments", "pay_date", emp_id, d_from, d_to, month)


def get_daily_salary(emp_id=None, d_from=None, d_to=None, include_void=False):
    sql = """SELECT x.*, e.emp_code, e.full_name FROM employee_daily_salary x JOIN employees e ON e.id = x.employee_id
             WHERE 1 = 1"""
    p = []
    for cond, v in (("x.employee_id = ?", emp_id), ("x.work_date >= ?", d_from), ("x.work_date <= ?", d_to)):
        if v:
            sql += " AND " + cond
            p.append(v)
    if not include_void:
        sql += " AND x.status != 'VOID'"
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(sql + " ORDER BY x.work_date, e.emp_code", p).fetchall()]


# --------------------------------------------------------------------------- #
# Payroll month hooks (used by payroll_db.compute_payroll / close_month)
# --------------------------------------------------------------------------- #
def pending(conn, month):
    """OPEN daily salary / commission / salary payments that the open payroll month settles (dated in this month or
    earlier and not yet locked) → {employee_id: {"daily": [...], "comm": [...], "pay": [...]}}."""
    out = {}
    for s in conn.execute("""SELECT * FROM employee_daily_salary WHERE status = 'OPEN' AND substr(work_date, 1, 7) <= ?
                             ORDER BY work_date""", (month,)).fetchall():
        out.setdefault(s["employee_id"], {"daily": [], "comm": [], "pay": []})["daily"].append(
            {"id": s["id"], "date": s["work_date"], "rate": s["daily_rate_at_time"], "amount": s["amount"],
             "fraction": _fraction_of(s)})
    for c in conn.execute("""SELECT * FROM employee_commissions WHERE status = 'OPEN' AND substr(comm_date, 1, 7) <= ?
                             ORDER BY comm_date, id""", (month,)).fetchall():
        out.setdefault(c["employee_id"], {"daily": [], "comm": [], "pay": []})["comm"].append(
            {"id": c["id"], "no": c["comm_no"], "date": c["comm_date"], "amount": c["amount"], "notes": c["notes"]})
    for c in conn.execute("""SELECT * FROM employee_salary_payments WHERE status = 'OPEN'
                             AND substr(pay_date, 1, 7) <= ? ORDER BY pay_date, id""", (month,)).fetchall():
        out.setdefault(c["employee_id"], {"daily": [], "comm": [], "pay": []})["pay"].append(
            {"id": c["id"], "no": c["pay_no"], "date": c["pay_date"], "amount": c["amount"], "method": c["method"],
             "notes": c["notes"]})
    return out


def locked(conn, month, emp_id):
    """The same items of a CLOSED payroll month (they are LOCKED, so they never change)."""
    return {"daily": [{"id": s["id"], "date": s["work_date"], "rate": s["daily_rate_at_time"], "amount": s["amount"],
                       "fraction": _fraction_of(s)}
                      for s in conn.execute("""SELECT * FROM employee_daily_salary WHERE status = 'LOCKED'
                                               AND payroll_month = ? AND employee_id = ? ORDER BY work_date""",
                                            (month, emp_id))],
            "comm": [{"id": c["id"], "no": c["comm_no"], "date": c["comm_date"], "amount": c["amount"],
                      "notes": c["notes"]} for c in conn.execute(
                "SELECT * FROM employee_commissions WHERE payroll_month = ? AND employee_id = ? ORDER BY comm_date",
                (month, emp_id))],
            "pay": [{"id": c["id"], "no": c["pay_no"], "date": c["pay_date"], "amount": c["amount"],
                     "method": c["method"], "notes": c["notes"]} for c in conn.execute(
                "SELECT * FROM employee_salary_payments WHERE payroll_month = ? AND employee_id = ? ORDER BY pay_date",
                (month, emp_id))]}


def lock(conn, month, row):
    """Payroll Month-End: lock this employee's daily salary / commissions / payments into the month."""
    for tbl, key in (("employee_daily_salary", "daily_items"), ("employee_commissions", "comm_items"),
                     ("employee_salary_payments", "pay_items")):
        for x in row.get(key, []):
            conn.execute(f"UPDATE {tbl} SET status = 'LOCKED', payroll_month = ? WHERE id = ? AND status = 'OPEN'",
                         (month, x["id"]))


def apply(row, items):
    row["daily_items"] = items.get("daily", [])
    row["comm_items"] = items.get("comm", [])
    row["pay_items"] = items.get("pay", [])


# --------------------------------------------------------------------------- #
# Reports
# --------------------------------------------------------------------------- #
def _emps(conn, emp_id=None):
    sql = """SELECT e.*, p.name AS position FROM employees e JOIN job_positions p ON p.id = e.position_id"""
    if emp_id:
        return [dict(r) for r in conn.execute(sql + " WHERE e.id = ?", (emp_id,))]
    return [dict(r) for r in conn.execute(sql + " ORDER BY e.emp_code")]


def _sub(f):
    return (f"{f.get('d_from') or 'start'} to {f.get('d_to') or 'today'}"
            + (f" · {f['emp_label']}" if f.get("emp_label") else " · all employees"))


def range_summary(d_from, d_to, emp_id=None, emp_label=""):
    """Payroll Summary for a date range: earnings and deductions dated in the range, per employee.
    Deductions = salary payments + salary advances (by date) + loan installments and shortages deducted by the
    payroll months that fall in the range (the open month's are shown as due)."""
    with get_connection() as conn:
        emps = _emps(conn, emp_id)
        q = lambda sql, *a: {r[0]: (r[1] or 0, r[2] if len(r) > 2 else 0) for r in conn.execute(sql, a)}
        daily = q("""SELECT employee_id, SUM(amount), COUNT(*) FROM employee_daily_salary WHERE status != 'VOID'
                     AND work_date BETWEEN ? AND ? GROUP BY employee_id""", d_from, d_to)
        present = q("""SELECT employee_id, COUNT(*) FROM employee_attendance WHERE status = 'PRESENT'
                       AND att_date BETWEEN ? AND ? GROUP BY employee_id""", d_from, d_to)
        half = q("""SELECT employee_id, COUNT(*) FROM employee_attendance WHERE status = 'HALF'
                    AND att_date BETWEEN ? AND ? GROUP BY employee_id""", d_from, d_to)
        absent = q("""SELECT employee_id, COUNT(*) FROM employee_attendance WHERE status = 'ABSENT'
                      AND att_date BETWEEN ? AND ? GROUP BY employee_id""", d_from, d_to)
        live = q("""SELECT employee_id, SUM(wage) FROM live_labor_payroll_ledger WHERE run_date BETWEEN ? AND ?
                    GROUP BY employee_id""", d_from, d_to)
        comm = q("""SELECT employee_id, SUM(amount) FROM employee_commissions WHERE comm_date BETWEEN ? AND ?
                    GROUP BY employee_id""", d_from, d_to)
        pays = q("""SELECT employee_id, SUM(amount) FROM employee_salary_payments WHERE pay_date BETWEEN ? AND ?
                    GROUP BY employee_id""", d_from, d_to)
        adv = q("""SELECT employee_id, SUM(amount) FROM salary_advances WHERE adv_date BETWEEN ? AND ?
                   AND method != 'CARRY' GROUP BY employee_id""", d_from, d_to)
        bonus = q("""SELECT employee_id, SUM(amount) FROM payroll_items WHERE payroll_month BETWEEN ? AND ?
                     GROUP BY employee_id""", d_from[:7], d_to[:7])
        closed = {r[0] for r in conn.execute("""SELECT month FROM payroll_months WHERE status = 'CLOSED'
                                                AND month BETWEEN ? AND ?""", (d_from[:7], d_to[:7]))}
        loans = {r[0]: r[1] for r in conn.execute(
            """SELECT l.employee_id, SUM(r.amount) FROM employee_loan_repayments r JOIN employee_loans l
               ON l.id = r.loan_id WHERE r.source = 'PAYROLL' AND r.payroll_month IN (%s) GROUP BY l.employee_id"""
            % ",".join("?" * len(closed)), tuple(closed))} if closed else {}
        shorts = {r[0]: r[1] for r in conn.execute(
            """SELECT employee_id, SUM(amount) FROM payroll_line_items WHERE kind = 'SHORTAGE' AND month IN (%s)
               GROUP BY employee_id""" % ",".join("?" * len(closed)), tuple(closed))} if closed else {}
        om = conn.execute("SELECT month FROM payroll_months WHERE status = 'OPEN'").fetchone()
        om = om[0] if om else None
    due_loans, due_short = {}, {}
    if om and d_from[:7] <= om <= d_to[:7]:
        import payroll_db as pdb
        for r in pdb.compute_payroll(om):
            due_loans[r["employee_id"]] = r["loans"]
            due_short[r["employee_id"]] = r["shortages"]
    rows = []
    for e in emps:
        i = e["id"]
        d_amt, d_days = daily.get(i, (0, 0))
        full_d, half_d = int(present.get(i, (0,))[0]), int(half.get(i, (0,))[0])
        r = {"emp_code": e["emp_code"], "name": e["full_name"], "position": e["position"],
             "full": full_d, "half": half_d, "days": full_d + 0.5 * half_d,          # Total Payable Days
             "absent": int(absent.get(i, (0,))[0]), "salary_days": d_days,
             "rate": e["daily_rate"], "daily": round(d_amt, 2), "live": round(live.get(i, (0,))[0], 2),
             "comm": round(comm.get(i, (0,))[0], 2), "bonus": round(bonus.get(i, (0,))[0], 2),
             "pays": round(pays.get(i, (0,))[0], 2), "adv": round(adv.get(i, (0,))[0], 2),
             "loans": round(loans.get(i, 0) + due_loans.get(i, 0), 2),
             "short": round(shorts.get(i, 0) + due_short.get(i, 0), 2)}
        r["gross"] = round(r["daily"] + r["live"] + r["comm"] + r["bonus"], 2)
        r["ded"] = round(r["pays"] + r["adv"] + r["loans"] + r["short"], 2)
        r["net"] = round(r["gross"] - r["ded"], 2)
        r["_tag"] = "loss" if r["net"] < 0 else None
        if e["is_active"] or any(r[k] for k in ("days", "absent", "daily", "live", "comm", "bonus", "pays", "adv",
                                                "loans", "short")):
            rows.append(r)
    keys = ("full", "half", "days", "absent", "daily", "live", "comm", "bonus", "gross", "pays", "adv", "loans", "short", "ded", "net")
    T = {k: round(sum(r[k] for r in rows), 2) for k in keys}
    if len(rows) > 1:
        rows.append(dict(T, emp_code="TOTAL", name=f"{len(rows)} employee(s)", _subtotal=True, _total=True))
    cols = [("emp_code", "Employee ID", "text", 9), ("name", "Name", "text", 20),
            ("full", "Full Days (Present)", "int", 8), ("half", "Half Days", "int", 7),
            ("absent", "Absent Days", "int", 7), ("days", "Total Payable Days", "days", 8),
            ("rate", "Current Daily Rate (Rs.)", "money", 11),
            ("daily", "Regular Daily Salary Generated (Rs.)", "money", 13),
            ("live", "Live Processing Wages (Rs.)", "money", 12), ("comm", "Owner-Decided Commission (Rs.)", "money", 12)]
    if T["bonus"]:
        cols.append(("bonus", "Bonuses / Allowances (Rs.)", "money", 11))
    cols += [("gross", "Total Gross Earnings (Rs.)", "money", 13), ("pays", "Salary Payments Made (Rs.)", "money", 12),
             ("adv", "Salary Advances (Rs.)", "money", 11), ("loans", "Loan Installments (Rs.)", "money", 11),
             ("short", "Shortage Deductions (Rs.)", "money", 11), ("net", "Outstanding Net Balance (Rs.)", "money", 13)]
    return {"title": "Payroll Summary (date range)", "subtitle": _sub({"d_from": d_from, "d_to": d_to,
                                                                        "emp_label": emp_label}),
            "columns": cols, "rows": rows,
            "summary": [("Employees", len([r for r in rows if not r.get("_total")]), "int"),
                        ("Full days (Present)", T["full"], "int"), ("Half days", T["half"], "int"),
                        ("Absent days", T["absent"], "int"), ("Total payable days", T["days"], "days"),
                        ("Daily salary", T["daily"], "money"),
                        ("Live wages", T["live"], "money"), ("Commission", T["comm"], "money"),
                        ("Gross earnings", T["gross"], "money"), ("Payments + deductions", T["ded"], "money"),
                        ("Outstanding net", T["net"], "money")],
            "note": "Total Payable Days = Full Days + 0.5 × Half Days. Regular Daily Salary = the sum of the saved day "
                    "salaries (Present = 1.0 × that day's saved rate, Half Day = 0.5 ×), so mid-month rate changes stay "
                    "exact. Total Gross Earnings = Regular Daily Salary + Live "
                    "Processing Wages + Owner-Decided Commission. Outstanding Net = Gross − Salary Payments − Salary "
                    "Advances − Loan Installments − Shortages. Loans and shortages are those deducted by the payroll "
                    "months in this range (the open month's are shown as due).", "empty": "No employees."}


def history(d_from, d_to, emp_id=None, source=None, emp_label=""):
    """Salary History: every earning and deduction line, by date (filter by earning source / type)."""
    lines = []
    with get_connection() as conn:
        def add(sql, src, fn, *a):
            if source and source != src:
                return
            for r in conn.execute(sql, a):
                lines.append(dict(fn(r), source=SOURCES[src], _src=src))
        e_f = " AND x.employee_id = ?" if emp_id else ""
        ea = (emp_id,) if emp_id else ()
        add(f"""SELECT x.*, e.emp_code, e.full_name FROM employee_daily_salary x JOIN employees e ON e.id = x.employee_id
                WHERE x.work_date BETWEEN ? AND ?{e_f}""", "DAILY",
            lambda r: {"date": r["work_date"], "emp_code": r["emp_code"], "name": r["full_name"],
                       "ref": "Attendance: " + ("Half Day" if _fraction_of(r) < 1 else "Present"),
                       "detail": f"{fmt_days(_fraction_of(r))} day × Rs. {r['daily_rate_at_time']:,.2f}"
                       + (f" · VOID ({r['void_reason']})" if r["status"] == "VOID" else ""),
                       "earn": 0.0 if r["status"] == "VOID" else r["amount"], "ded": 0.0,
                       "status": r["status"].title(), "_tag": "muted" if r["status"] == "VOID" else None},
            d_from, d_to, *ea)
        add(f"""SELECT x.*, x.wage AS amt FROM live_labor_payroll_ledger x WHERE x.run_date BETWEEN ? AND ?{e_f}""",
            "LIVE", lambda r: {"date": r["run_date"], "emp_code": r["emp_code"], "name": r["employee_name"],
                               "ref": r["run_no"], "detail": f"Live {r['animal']} processing run", "earn": r["wage"],
                               "ded": 0.0, "status": "Locked" if r["status"] == "LOCKED" else "Open"},
            d_from, d_to, *ea)
        add(f"""SELECT x.*, e.emp_code, e.full_name FROM employee_commissions x JOIN employees e ON e.id = x.employee_id
                WHERE x.comm_date BETWEEN ? AND ?{e_f}""", "COMMISSION",
            lambda r: {"date": r["comm_date"], "emp_code": r["emp_code"], "name": r["full_name"], "ref": r["comm_no"],
                       "detail": r["notes"], "earn": r["amount"], "ded": 0.0, "status": r["status"].title()},
            d_from, d_to, *ea)
        add(f"""SELECT x.*, e.emp_code, e.full_name FROM payroll_items x JOIN employees e ON e.id = x.employee_id
                WHERE x.payroll_month BETWEEN ? AND ?{e_f}""", "BONUS",
            lambda r: {"date": r["payroll_month"], "emp_code": r["emp_code"], "name": r["full_name"], "ref": "",
                       "detail": r["label"], "earn": r["amount"], "ded": 0.0, "status": ""},
            d_from[:7], d_to[:7], *ea)
        add(f"""SELECT x.*, e.emp_code, e.full_name FROM employee_salary_payments x JOIN employees e
                ON e.id = x.employee_id WHERE x.pay_date BETWEEN ? AND ?{e_f}""", "PAYMENT",
            lambda r: {"date": r["pay_date"], "emp_code": r["emp_code"], "name": r["full_name"], "ref": r["pay_no"],
                       "detail": PAY_METHODS[r["method"]] + (f" · {r['notes']}" if r["notes"] else ""), "earn": 0.0,
                       "ded": r["amount"], "status": r["status"].title()}, d_from, d_to, *ea)
        add(f"""SELECT x.*, e.emp_code, e.full_name FROM salary_advances x JOIN employees e ON e.id = x.employee_id
                WHERE x.adv_date BETWEEN ? AND ?{e_f}""", "ADVANCE",
            lambda r: {"date": r["adv_date"], "emp_code": r["emp_code"], "name": r["full_name"], "ref": r["adv_no"],
                       "detail": r["notes"] or r["method"].title(), "earn": 0.0, "ded": r["amount"],
                       "status": r["status"].title()}, d_from, d_to, *ea)
        add(f"""SELECT r.*, l.loan_no, l.employee_id, e.emp_code, e.full_name FROM employee_loan_repayments r
                JOIN employee_loans l ON l.id = r.loan_id JOIN employees e ON e.id = l.employee_id
                WHERE r.source = 'PAYROLL' AND r.repay_date BETWEEN ? AND ?{e_f.replace('x.', 'l.')}""", "LOAN",
            lambda r: {"date": r["repay_date"], "emp_code": r["emp_code"], "name": r["full_name"], "ref": r["loan_no"],
                       "detail": f"payroll {r['payroll_month']} · balance after Rs. {r['balance_after']:,.2f}",
                       "earn": 0.0, "ded": r["amount"], "status": "Deducted"}, d_from, d_to, *ea)
    lines.sort(key=lambda x: (x["date"], x["emp_code"], x["source"]))
    te = round(sum(x["earn"] for x in lines), 2)
    td = round(sum(x["ded"] for x in lines), 2)
    if lines:
        lines.append({"date": "TOTAL", "name": f"{len(lines)} line(s)", "earn": te, "ded": td, "_subtotal": True,
                      "_total": True})
    return {"title": "Salary History" + (f" — {SOURCES[source]}" if source else ""),
            "subtitle": _sub({"d_from": d_from, "d_to": d_to, "emp_label": emp_label}),
            "columns": [("date", "Date", "date", 11), ("emp_code", "Employee ID", "text", 9),
                        ("name", "Name", "text", 18), ("source", "Earning / Deduction Type", "text", 20),
                        ("ref", "Reference (Run ID / No.)", "text", 15), ("detail", "Detail", "text", 30),
                        ("earn", "Earning (Rs.)", "money", 11), ("ded", "Payment / Deduction (Rs.)", "money", 12),
                        ("status", "Status", "text", 8)],
            "rows": lines, "summary": [("Earnings", te, "money"), ("Payments / deductions", td, "money"),
                                       ("Difference", round(te - td, 2), "money")],
            "note": "Each daily salary, Live processing wage (with its Run ID), commission and payment is its own line. "
                    "Half Days earn 0.5 × the day's saved rate. Void days (changed to Absent) are listed at Rs. 0.00 with their reason. Loan installments "
                    "appear once a payroll month-end has deducted them.", "empty": "Nothing in this period."}


def attendance_register(d_from, d_to, emp_id=None, status=None, emp_label=""):
    """Attendance Register: every active employee × every date in the range (Present / Absent / Not Yet Recorded)."""
    from datetime import timedelta
    d1, d2 = date.fromisoformat(d_from), date.fromisoformat(d_to)
    if (d2 - d1).days > 92:
        raise ValidationError("Choose up to 3 months for the Attendance Register.")
    with get_connection() as conn:
        emps = [e for e in _emps(conn, emp_id) if e["is_active"] or emp_id]
        att = {(r[0], r[1]): r[2] for r in conn.execute(
            "SELECT employee_id, att_date, status FROM employee_attendance WHERE att_date BETWEEN ? AND ?",
            (d_from, d_to))}
        sal = {(r[0], r[1]): (r[2], r[3], r[4]) for r in conn.execute(
            """SELECT employee_id, work_date, amount, status, daily_rate_at_time FROM employee_daily_salary
               WHERE work_date BETWEEN ? AND ?""", (d_from, d_to))}
    want = {"Present": "PRESENT", "Half Day": "HALF", "Absent": "ABSENT",
            "Not Yet Recorded": None}.get(status, "ALL")
    rows = []
    d = d1
    while d <= d2:
        ds = d.isoformat()
        for e in emps:
            st = att.get((e["id"], ds))
            if want != "ALL" and st != want:
                continue
            s = sal.get((e["id"], ds))
            amt = s[0] if s and s[1] != "VOID" else 0.0
            rows.append({"date": ds, "emp_code": e["emp_code"], "name": e["full_name"], "status": STATUS_TEXT[st],
                         "day_value": DAY_FRACTION.get(st, 0.0) if st else None,
                         "rate": s[2] if s else None, "salary": amt,
                         "sal_status": (s[1].title() if s else ("not generated" if st in DAY_FRACTION else "")),
                         "_tag": "good" if st == "PRESENT" else "half" if st == "HALF" else
                         "loss" if st == "ABSENT" else "muted"})
        d += timedelta(days=1)
    n = {k: sum(1 for r in rows if r["status"] == k) for k in STATUS_TEXT.values()}
    return {"title": "Attendance Register", "subtitle": _sub({"d_from": d_from, "d_to": d_to, "emp_label": emp_label})
            + (f" · {status}" if status and status != "All" else ""),
            "columns": [("date", "Date", "date", 11), ("emp_code", "Employee ID", "text", 9),
                        ("name", "Name", "text", 20), ("status", "Attendance", "text", 14),
                        ("day_value", "Payable Day", "days", 8),
                        ("rate", "Daily Rate Used (Rs.)", "money", 11), ("salary", "Daily Salary (Rs.)", "money", 11),
                        ("sal_status", "Salary Status", "text", 12)],
            "rows": rows, "summary": [("Full Days (Present)", n["Present"], "int"), ("Half Days", n["Half Day"], "int"),
                                      ("Absent Days", n["Absent"], "int"),
                                      ("Total Payable Days", n["Present"] + 0.5 * n["Half Day"], "days"),
                                      ("Not Yet Recorded", n["Not Yet Recorded"], "int"),
                                      ("Daily salary", round(sum(r["salary"] for r in rows), 2), "money")],
            "note": "Present days earn 1.0 × the day's rate, Half Days 0.5 ×. Absent and Not Yet Recorded days are "
                    "Rs. 0.00.",
            "empty": "No attendance in this period."}


def audit_result(d_from=None, d_to=None, emp_id=None):
    rows = attendance_audit(emp_id, d_from, d_to)
    for r in rows:                                       # PRESENT / HALF / ABSENT → Present / Half Day / Absent
        r["old_status"] = STATUS_TEXT.get(r["old_status"], r["old_status"])
        r["new_status"] = STATUS_TEXT.get(r["new_status"], r["new_status"])
    return {"title": "Attendance Edit Audit", "subtitle": f"{d_from or 'start'} to {d_to or 'today'}",
            "columns": [("edited_date", "Edited On", "text", 16), ("att_date", "Attendance Date", "date", 11),
                        ("emp_code", "Employee ID", "text", 9), ("full_name", "Name", "text", 18),
                        ("old_status", "Old Status", "text", 9), ("new_status", "New Status", "text", 9),
                        ("edit_reason_note", "Reason Note", "text", 36), ("salary_effect", "Salary Effect", "text", 24)],
            "rows": rows, "summary": [("Edits", len(rows), "int")], "note": "", "empty": "No attendance edits."}


def export_xlsx(results, path):
    """[(sheet name, result)] → one .xlsx with the clean report layout."""
    from openpyxl import Workbook
    import clean_report
    wb = Workbook()
    wb.remove(wb.active)
    for name, res in results:
        ws = wb.create_sheet(name[:31])
        info = [("Showing", res.get("subtitle", "")), ("Generated", datetime.now().strftime("%Y-%m-%d %H:%M"))]
        clean_report.write_sheet(ws, f"Dinith Farm — {res['title']}", info, res)
    wb.save(path)
    return path
