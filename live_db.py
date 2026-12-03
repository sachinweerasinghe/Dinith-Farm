"""Live module — data layer + calculation engines (completely standalone).

Isolation
---------
* Only `live_*` tables. Nothing here reads, writes, alters or syncs any other table (wholesale suppliers, shops,
  products, Farm, Own Shops, Finance, Payroll ...). Destinations / buyers are free text.
* Own SQLite connection to the same database file, without the main app's commit listeners, so Live saves never
  refresh other screens, notifications, reports or Month-End.

Tables
------
live_suppliers        Live-only supplier registry (LS-001 …): name, animal specialty, contact, notes
live_supplier_farms   the farms / locations of one Live supplier (LF-001 …); a run tags its Source Farm with
                      live_runs.farm_id + farm_name_snapshot (Supplier Finance stays one ledger per supplier)
live_destinations     Live-only Destination / Buyer registry (LD-001 …) offered in the output rows (free text
                      names can still be typed; nothing is linked to the shops / customers of other modules)
live_settings         Live defaults (Chicken ice % / yield %, Li/Gi rule, rounding mode, Pork cost method)
live_pork_categories  user-defined Pork output categories with optional ice % and optional expected yield %
live_runs             one processing run (LIVE-2026-001 …): every input, the % / rates / rounding mode used, the
                      key results and the full calculation (calc_json) — later default changes never rewrite it
live_run_rows         the run's output rows (Chicken ON / S/L destination rows, Pork category rows)
live_daily_closures   the Live calendar: one row per working date (Open / Closed / Closed - No Runs).
                      The active working date is live_settings 'live_current_open_date'; 'Close Live Day' closes
                      it (runs on a closed date are locked) and moves to the next calendar date.
live_run_labor        the employees who worked on a run and their wage for that run (Processing Labor / Staff
                      Wages). The run's labor total is a direct run expense, like transport and waste.
live_labor_payroll_ledger  each employee's earned wage per run (Employee, Run, Date, Animal, Wage) — the ONLY link
                      out of the Live module: Staff & Payroll reads it as "Live Processing Wages" and locks the lines
                      a closed payroll month paid. Employees are read from the Employee Registry (read-only).
live_supplier_ledger  Live-only supplier account book: (+) Amount We Owe (live purchases, KG × Rate — posted by
                      hand or automatically from a run) and (−) Amount We Pay (payments). Never synced to the
                      company Finance module.

Chicken engine (verified against the paper ledger, see VERIFY_* at the bottom):
  ON gross = Σ ON row kg (+ Li / Gi / by-product kg when "include" is ticked)
  ON net = ON gross − ON gross × ON ice %         S/L net = S/L gross − S/L gross × S/L ice %
  ON live-weight allocation = ON net ÷ ON expected yield; S/L allocation = total live kg − ON allocation
  expected S/L = S/L allocation × S/L expected yield; S/L variance = actual S/L net − expected S/L
  costs: live purchase cost allocated by live-weight allocation, transport / waste / other by animal count
  Mode A "Match Ledger": ON net and ON allocation cut to 1 decimal (as the book does), pricing weight = whole kg
  (rounded down), cost price shown in whole rupees (rounded down) — profit always from the exact cost price.
  Mode B "Full Precision": exact figures everywhere.
"""
import json
import math
import os
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime

from app_paths import DB_PATH
from database import ValidationError   # the shared error type only (no data access)

ANIMALS = ("CHICKEN", "PORK")
ANIMAL_TEXT = {"CHICKEN": "Chicken", "PORK": "Pork"}
SPECIALTIES = ("Chicken", "Pork", "Both")
MODES = {"LEDGER": "Match Ledger (whole kg)", "EXACT": "Full Precision"}
PORK_METHODS = {"NET": "By Net Output Weight %", "LIVE": "By Live Weight Allocation",
                "RUN": "Run-Level Overall Cost Only"}
CHICKEN_DEFAULTS = {"on_ice": 0.03, "sl_ice": 0.02, "on_yield": 0.80, "sl_yield": 0.70, "include_bp": 1,
                    "chicken_mode": "LEDGER"}
EPS = 1e-9

# Shared with payroll_db.LIVE_LEDGER_DDL (whichever module starts first creates it).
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


# --------------------------------------------------------------------------- #
# Connection
# --------------------------------------------------------------------------- #
@contextmanager
def _conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init():
    with _conn() as c:
        c.executescript("""
            CREATE TABLE IF NOT EXISTS live_suppliers (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                code       TEXT    NOT NULL UNIQUE,
                name       TEXT    NOT NULL UNIQUE COLLATE NOCASE,
                specialty  TEXT    NOT NULL DEFAULT 'Both' CHECK (specialty IN ('Chicken', 'Pork', 'Both')),
                contact    TEXT    NOT NULL DEFAULT '',
                notes      TEXT    NOT NULL DEFAULT '',
                active     INTEGER NOT NULL DEFAULT 1,
                created_at TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
            );
            CREATE TABLE IF NOT EXISTS live_destinations (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                code       TEXT    NOT NULL UNIQUE,
                name       TEXT    NOT NULL UNIQUE COLLATE NOCASE,
                contact    TEXT    NOT NULL DEFAULT '',
                notes      TEXT    NOT NULL DEFAULT '',
                active     INTEGER NOT NULL DEFAULT 1,
                created_at TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
            );
            CREATE TABLE IF NOT EXISTS live_settings (
                key   TEXT PRIMARY KEY,
                value TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS live_pork_categories (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                name       TEXT    NOT NULL UNIQUE COLLATE NOCASE,
                ice_pct    REAL    CHECK (ice_pct IS NULL OR (ice_pct >= 0 AND ice_pct < 1)),
                yield_pct  REAL    CHECK (yield_pct IS NULL OR (yield_pct > 0 AND yield_pct <= 1)),
                active     INTEGER NOT NULL DEFAULT 1,
                sort_order INTEGER NOT NULL DEFAULT 100
            );
            CREATE TABLE IF NOT EXISTS live_runs (
                id             INTEGER PRIMARY KEY AUTOINCREMENT,
                run_no         TEXT    NOT NULL UNIQUE,
                animal         TEXT    NOT NULL CHECK (animal IN ('CHICKEN', 'PORK')),
                run_date       TEXT    NOT NULL,
                supplier_id    INTEGER REFERENCES live_suppliers(id),
                supplier_name  TEXT    NOT NULL DEFAULT '',
                reference      TEXT    NOT NULL DEFAULT '',
                animals        INTEGER NOT NULL CHECK (animals > 0),
                live_kg        REAL    NOT NULL CHECK (live_kg > 0),
                rate           REAL    NOT NULL CHECK (rate >= 0),
                transport      REAL    NOT NULL DEFAULT 0 CHECK (transport >= 0),
                waste          REAL    NOT NULL DEFAULT 0 CHECK (waste >= 0),
                other          REAL    NOT NULL DEFAULT 0 CHECK (other >= 0),
                rounding_mode  TEXT    NOT NULL DEFAULT 'LEDGER' CHECK (rounding_mode IN ('LEDGER', 'EXACT')),
                on_ice         REAL,
                sl_ice         REAL,
                on_yield       REAL,
                sl_yield       REAL,
                include_bp     INTEGER NOT NULL DEFAULT 1,
                on_price       REAL,
                sl_price       REAL,
                cost_method    TEXT,
                notes          TEXT    NOT NULL DEFAULT '',
                purchase_cost  REAL    NOT NULL DEFAULT 0,
                total_cost     REAL    NOT NULL DEFAULT 0,
                net_output_kg  REAL    NOT NULL DEFAULT 0,
                revenue        REAL    NOT NULL DEFAULT 0,
                profit         REAL    NOT NULL DEFAULT 0,
                sl_variance_kg REAL,
                sl_variance_pct REAL,
                calc_json      TEXT    NOT NULL DEFAULT '{}',
                created_at     TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
                updated_at     TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
            );
            CREATE INDEX IF NOT EXISTS idx_live_runs ON live_runs(run_date, animal);
            CREATE TABLE IF NOT EXISTS live_run_rows (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id      INTEGER NOT NULL REFERENCES live_runs(id) ON DELETE CASCADE,
                section     TEXT    NOT NULL CHECK (section IN ('ON', 'SL', 'PORK')),
                seq         INTEGER NOT NULL DEFAULT 0,
                destination TEXT    NOT NULL DEFAULT '',
                weight_kg   REAL    NOT NULL DEFAULT 0 CHECK (weight_kg >= 0),
                animals     INTEGER NOT NULL DEFAULT 0 CHECK (animals >= 0),
                liver_kg    REAL    NOT NULL DEFAULT 0 CHECK (liver_kg >= 0),
                gizzard_kg  REAL    NOT NULL DEFAULT 0 CHECK (gizzard_kg >= 0),
                ligi_kg     REAL    NOT NULL DEFAULT 0 CHECK (ligi_kg >= 0),
                category    TEXT    NOT NULL DEFAULT '',
                ice_pct     REAL,
                yield_pct   REAL,
                price       REAL
            );
            CREATE INDEX IF NOT EXISTS idx_live_rows ON live_run_rows(run_id, section, seq);
            CREATE TABLE IF NOT EXISTS live_daily_closures (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                live_date   TEXT    NOT NULL UNIQUE,                     -- YYYY-MM-DD
                status      TEXT    NOT NULL DEFAULT 'Open'
                            CHECK (status IN ('Open', 'Closed', 'Closed - No Runs')),
                runs        INTEGER NOT NULL DEFAULT 0,
                closed_at   TEXT,
                notes       TEXT    NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS live_supplier_ledger (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                supplier_id INTEGER NOT NULL REFERENCES live_suppliers(id),
                entry_date  TEXT    NOT NULL,                            -- YYYY-MM-DD
                kind        TEXT    NOT NULL CHECK (kind IN ('PURCHASE', 'PAYMENT')),
                kg          REAL,
                rate        REAL,
                owe         REAL    NOT NULL DEFAULT 0 CHECK (owe >= 0),  -- (+) Amount We Owe
                paid        REAL    NOT NULL DEFAULT 0 CHECK (paid >= 0), -- (−) Amount We Pay
                details     TEXT    NOT NULL DEFAULT '',                 -- payment reference / method / note
                run_id      INTEGER UNIQUE REFERENCES live_runs(id) ON DELETE CASCADE,
                created_at  TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
                updated_at  TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
            );
            CREATE INDEX IF NOT EXISTS idx_live_ledger ON live_supplier_ledger(supplier_id, entry_date);
            CREATE TABLE IF NOT EXISTS live_run_labor (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id        INTEGER NOT NULL REFERENCES live_runs(id) ON DELETE CASCADE,
                seq           INTEGER NOT NULL DEFAULT 0,
                employee_id   INTEGER NOT NULL,
                emp_code      TEXT    NOT NULL DEFAULT '',
                employee_name TEXT    NOT NULL DEFAULT '',
                wage          REAL    NOT NULL DEFAULT 0 CHECK (wage >= 0)
            );
        """ + LIVE_LEDGER_DDL)
        cols = {r[1] for r in c.execute("PRAGMA table_info(live_runs)")}
        if "labor" not in cols:
            c.execute("ALTER TABLE live_runs ADD COLUMN labor REAL NOT NULL DEFAULT 0")
        c.executescript("""
            CREATE TABLE IF NOT EXISTS live_supplier_farms (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                code        TEXT    NOT NULL UNIQUE,                      -- LF-001
                supplier_id INTEGER NOT NULL REFERENCES live_suppliers(id),
                farm_name   TEXT    NOT NULL,                             -- Farm / Branch name
                location    TEXT    NOT NULL DEFAULT '',                  -- Location / Village
                notes       TEXT    NOT NULL DEFAULT '',
                active      INTEGER NOT NULL DEFAULT 1,
                created_at  TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
                UNIQUE (supplier_id, farm_name)
            );
        """)
        if "farm_id" not in cols:
            c.execute("ALTER TABLE live_runs ADD COLUMN farm_id INTEGER REFERENCES live_supplier_farms(id)")
        if "farm_name_snapshot" not in cols:
            c.execute("ALTER TABLE live_runs ADD COLUMN farm_name_snapshot TEXT NOT NULL DEFAULT ''")
        _open_date(c)
        done = c.execute("SELECT value FROM live_settings WHERE key = 'book_method_v1'").fetchone()
    if not done:
        try:
            apply_book_method()
        except Exception:                 # noqa: BLE001 — never block opening Live; retried next time
            pass


def apply_book_method():
    """One time: recalculate the saved Match Ledger Chicken runs the book's way (from each run's OWN saved inputs —
    weights, animals, prices, costs are not touched). A copy of the database is kept first:
    dinith_farm.db.before_book_method.bak (next to the database)."""
    if os.path.exists(DB_PATH):
        bak = DB_PATH + ".before_book_method.bak"
        if not os.path.exists(bak):
            src = sqlite3.connect(DB_PATH)
            dst = sqlite3.connect(bak)
            with dst:
                src.backup(dst)
            src.close()
            dst.close()
    with _conn() as c:
        ids = [r[0] for r in c.execute("""SELECT id FROM live_runs WHERE animal = 'CHICKEN'
                                          AND rounding_mode = 'LEDGER'""")]
    n = 0
    for rid in ids:
        calc = get_run(rid)["calc"]
        with _conn() as c:
            c.execute("""UPDATE live_runs SET total_cost = ?, net_output_kg = ?, revenue = ?, profit = ?,
                             sl_variance_kg = ?, sl_variance_pct = ?, calc_json = ? WHERE id = ?""",
                      (calc["total_cost"], calc["net_output"], calc["revenue"] or 0.0,
                       calc["profit"] if calc["profit"] is not None else 0.0, calc["sl_variance"],
                       calc["sl_variance_pct"], json.dumps(calc, default=float), rid))
        n += 1
    with _conn() as c:
        c.execute("INSERT OR REPLACE INTO live_settings (key, value) VALUES ('book_method_v1', ?)",
                  (f"{n} run(s) recalculated {datetime.now():%Y-%m-%d %H:%M}",))
    return n


# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #
def trunc1(x):
    """Cut to 1 decimal the way the ledger writes it (164.706 → 164.7, 205.875 → 205.8)."""
    return math.floor(x * 10 + EPS) / 10 if x >= 0 else -math.floor(-x * 10 + EPS) / 10


def floor_kg(x):
    return float(math.floor(x + EPS)) if x >= 0 else 0.0


def _div(a, b):
    return a / b if b else None


def _num(value, label, field, required=False, minimum=0.0, allow_zero=True):
    s = str(value if value is not None else "").replace(",", "").strip()
    if s == "":
        if required:
            raise ValidationError(f"Enter the {label}.", field)
        return None
    try:
        v = float(s)
    except ValueError:
        raise ValidationError(f"{label} must be a number.", field)
    if v < minimum or (not allow_zero and v == 0):
        raise ValidationError(f"{label} must be more than {minimum:g}." if not allow_zero else
                              f"{label} can't be negative.", field)
    return v


def _int(value, label, field, required=False, minimum=0):
    s = str(value if value is not None else "").replace(",", "").strip()
    if s == "":
        if required:
            raise ValidationError(f"Enter the {label}.", field)
        return 0
    try:
        f = float(s)
        n = int(f)
        if f != n:
            raise ValueError
    except ValueError:
        raise ValidationError(f"{label} must be a whole number.", field)
    if n < minimum:
        raise ValidationError(f"{label} must be at least {minimum}.", field)
    return n


def _pct(value, label, field, required=True, upper=100.0, allow_zero=True):
    """'3' (percent) → 0.03. None when blank and not required."""
    v = _num(value, label, field, required=required)
    if v is None:
        return None
    if v > upper or (not allow_zero and v == 0):
        raise ValidationError(f"{label} must be {'above 0 and ' if not allow_zero else ''}at most {upper:g} %.", field)
    return v / 100.0


# --------------------------------------------------------------------------- #
# Settings
# --------------------------------------------------------------------------- #
def get_settings():
    with _conn() as c:
        rows = {r["key"]: r["value"] for r in c.execute("SELECT key, value FROM live_settings")}
    out = dict(CHICKEN_DEFAULTS)
    for k in ("on_ice", "sl_ice", "on_yield", "sl_yield"):
        if rows.get(k):
            out[k] = float(rows[k])
    if "include_bp" in rows:
        out["include_bp"] = int(rows["include_bp"] or 0)
    if rows.get("chicken_mode") in MODES:
        out["chicken_mode"] = rows["chicken_mode"]
    out["pork_mode"] = rows.get("pork_mode") if rows.get("pork_mode") in MODES else "LEDGER"
    out["pork_method"] = rows.get("pork_method") if rows.get("pork_method") in PORK_METHODS else ""
    return out


def save_chicken_settings(on_ice, sl_ice, on_yield, sl_yield, include_bp, mode):
    vals = {"on_ice": _pct(on_ice, "ON Ice Weightage", "on_ice", upper=50),
            "sl_ice": _pct(sl_ice, "S/L Ice Weightage", "sl_ice", upper=50),
            "on_yield": _pct(on_yield, "ON Expected Yield", "on_yield", allow_zero=False),
            "sl_yield": _pct(sl_yield, "S/L Expected Yield", "sl_yield", allow_zero=False),
            "include_bp": 1 if include_bp else 0, "chicken_mode": mode if mode in MODES else "LEDGER"}
    with _conn() as c:
        for k, v in vals.items():
            c.execute("INSERT OR REPLACE INTO live_settings (key, value) VALUES (?, ?)", (k, str(v)))
    return vals


def save_pork_settings(mode, method):
    with _conn() as c:
        c.execute("INSERT OR REPLACE INTO live_settings (key, value) VALUES ('pork_mode', ?)",
                  (mode if mode in MODES else "LEDGER",))
        c.execute("INSERT OR REPLACE INTO live_settings (key, value) VALUES ('pork_method', ?)",
                  (method if method in PORK_METHODS else "",))


# --------------------------------------------------------------------------- #
# Live Supplier Registry
# --------------------------------------------------------------------------- #
def get_suppliers(include_inactive=False, animal=None):
    sql = """SELECT s.*, (SELECT COUNT(*) FROM live_runs r WHERE r.supplier_id = s.id) AS runs
             FROM live_suppliers s"""
    where, p = [], []
    if not include_inactive:
        where.append("s.active = 1")
    if animal:
        where.append("s.specialty IN (?, 'Both')")
        p.append(ANIMAL_TEXT[animal])
    if where:
        sql += " WHERE " + " AND ".join(where)
    with _conn() as c:
        return [dict(r) for r in c.execute(sql + " ORDER BY s.name COLLATE NOCASE", p).fetchall()]


def supplier_names():
    """Registry names + one-off names already used on runs (for the filters)."""
    with _conn() as c:
        names = {r[0] for r in c.execute("SELECT name FROM live_suppliers")}
        names |= {r[0] for r in c.execute("SELECT DISTINCT supplier_name FROM live_runs WHERE supplier_name != ''")}
    return sorted(names, key=str.lower)


def next_supplier_code(c=None):
    def calc(conn):
        n = 0
        for (code,) in conn.execute("SELECT code FROM live_suppliers"):
            t = code.upper().replace("LS-", "")
            if t.isdigit():
                n = max(n, int(t))
        return f"LS-{n + 1:03d}"
    if c is not None:
        return calc(c)
    with _conn() as conn:
        return calc(conn)


def save_supplier(sup_id, name, specialty="Both", contact="", notes="", active=True):
    name = " ".join((name or "").split())
    if not name:
        raise ValidationError("Enter the Supplier Name.", "name")
    if len(name) > 80:
        raise ValidationError("Supplier Name is too long (80 characters max).", "name")
    if specialty not in SPECIALTIES:
        raise ValidationError("Animal Specialty must be Chicken, Pork or Both.", "specialty")
    with _conn() as c:
        if c.execute("SELECT 1 FROM live_suppliers WHERE name = ? AND id != ?", (name, sup_id or 0)).fetchone():
            raise ValidationError(f"A Live supplier called '{name}' already exists.", "name")
        vals = (name, specialty, (contact or "").strip(), (notes or "").strip(), 1 if active else 0)
        if sup_id:
            old = c.execute("SELECT name FROM live_suppliers WHERE id = ?", (sup_id,)).fetchone()
            if not old:
                raise ValidationError("That supplier no longer exists.")
            c.execute("UPDATE live_suppliers SET name = ?, specialty = ?, contact = ?, notes = ?, active = ? "
                      "WHERE id = ?", vals + (sup_id,))
            # keep the name shown on that supplier's runs in step (runs keep their own copy of the name)
            c.execute("UPDATE live_runs SET supplier_name = ? WHERE supplier_id = ?", (name, sup_id))
            return sup_id
        return c.execute("INSERT INTO live_suppliers (name, specialty, contact, notes, active, code) "
                         "VALUES (?, ?, ?, ?, ?, ?)", vals + (next_supplier_code(c),)).lastrowid


def delete_supplier(sup_id):
    with _conn() as c:
        s = c.execute("SELECT name FROM live_suppliers WHERE id = ?", (sup_id,)).fetchone()
        if not s:
            return
        n = c.execute("SELECT COUNT(*) FROM live_runs WHERE supplier_id = ?", (sup_id,)).fetchone()[0]
        if n:
            raise ValidationError(f"'{s['name']}' supplied {n} run(s) — it can't be deleted. Untick Active to hide "
                                  "it instead.")
        n = c.execute("SELECT COUNT(*) FROM live_supplier_ledger WHERE supplier_id = ?", (sup_id,)).fetchone()[0]
        if n:
            raise ValidationError(f"'{s['name']}' has {n} Supplier Finance ledger entr{'y' if n == 1 else 'ies'} — "
                                  "it can't be deleted. Untick Active to hide it instead.")
        c.execute("DELETE FROM live_supplier_farms WHERE supplier_id = ?", (sup_id,))
        c.execute("DELETE FROM live_suppliers WHERE id = ?", (sup_id,))


# --------------------------------------------------------------------------- #
# Supplier Farms / Locations (one Live supplier → many farms)
# --------------------------------------------------------------------------- #
UNSPECIFIED_FARM = "Unspecified / General Farm"


def get_farms(supplier_id=None, include_inactive=False):
    sql = """SELECT f.*, s.name AS supplier_name, s.code AS supplier_code,
                    (SELECT COUNT(*) FROM live_runs r WHERE r.farm_id = f.id) AS runs
             FROM live_supplier_farms f JOIN live_suppliers s ON s.id = f.supplier_id WHERE 1 = 1"""
    p = []
    if supplier_id:
        sql += " AND f.supplier_id = ?"
        p.append(supplier_id)
    if not include_inactive:
        sql += " AND f.active = 1"
    with _conn() as c:
        return [dict(r) for r in c.execute(sql + " ORDER BY s.name COLLATE NOCASE, f.farm_name COLLATE NOCASE",
                                           p).fetchall()]


def farms_for_supplier_name(name, include_inactive=False):
    """Farms of a REGISTERED supplier by its name ([] for a one-off supplier)."""
    with _conn() as c:
        r = c.execute("SELECT id FROM live_suppliers WHERE name = ? COLLATE NOCASE", ((name or "").strip(),)).fetchone()
    return get_farms(r[0], include_inactive) if r else []


def next_farm_code():
    with _conn() as c:
        n = 0
        for (code,) in c.execute("SELECT code FROM live_supplier_farms"):
            try:
                n = max(n, int(code.split("-")[1]))
            except (IndexError, ValueError):
                pass
    return f"LF-{n + 1:03d}"


def save_farm(farm_id, supplier_id, name, location="", notes="", active=True):
    """Add / edit a farm under a supplier. Renaming a farm never changes the farm name saved on past runs."""
    name = " ".join((name or "").split())
    if not supplier_id:
        raise ValidationError("Choose the supplier first (save the supplier, then add its farms).", "supplier")
    if not name:
        raise ValidationError("Enter the Farm Name / Branch.", "farm_name")
    if name.lower() == UNSPECIFIED_FARM.lower():
        raise ValidationError("That name is reserved — choose another farm name.", "farm_name")
    with _conn() as c:
        if not c.execute("SELECT 1 FROM live_suppliers WHERE id = ?", (supplier_id,)).fetchone():
            raise ValidationError("That supplier no longer exists.")
        if c.execute("""SELECT 1 FROM live_supplier_farms WHERE supplier_id = ? AND farm_name = ? COLLATE NOCASE
                        AND id != ?""", (supplier_id, name, farm_id or 0)).fetchone():
            raise ValidationError(f"This supplier already has a farm called '{name}'.", "farm_name")
        if farm_id:
            old = c.execute("SELECT supplier_id FROM live_supplier_farms WHERE id = ?", (farm_id,)).fetchone()
            if not old:
                raise ValidationError("That farm no longer exists.")
            if old[0] != supplier_id:
                raise ValidationError("A farm can't be moved to another supplier.")
            c.execute("UPDATE live_supplier_farms SET farm_name = ?, location = ?, notes = ?, active = ? WHERE id = ?",
                      (name, (location or "").strip(), (notes or "").strip(), 1 if active else 0, farm_id))
            return farm_id
        n = 0
        for (code,) in c.execute("SELECT code FROM live_supplier_farms"):
            try:
                n = max(n, int(code.split("-")[1]))
            except (IndexError, ValueError):
                pass
        return c.execute("""INSERT INTO live_supplier_farms (code, supplier_id, farm_name, location, notes, active)
                            VALUES (?, ?, ?, ?, ?, ?)""", (f"LF-{n + 1:03d}", supplier_id, name,
                                                           (location or "").strip(), (notes or "").strip(),
                                                           1 if active else 0)).lastrowid


def delete_farm(farm_id):
    with _conn() as c:
        f = c.execute("SELECT farm_name FROM live_supplier_farms WHERE id = ?", (farm_id,)).fetchone()
        if not f:
            return
        n = c.execute("SELECT COUNT(*) FROM live_runs WHERE farm_id = ?", (farm_id,)).fetchone()[0]
        if n:
            raise ValidationError(f"'{f[0]}' is the source farm of {n} run(s) — it can't be deleted. Untick Active "
                                  "to deactivate it instead.")
        c.execute("DELETE FROM live_supplier_farms WHERE id = ?", (farm_id,))


def _farm(c, farm_id, sid, run_id=None):
    """(farm_id, farm_name_snapshot) for a run; the farm must belong to the run's (registered) supplier.
    An edited run keeps its saved snapshot when the farm is unchanged."""
    if not farm_id:
        return None, ""
    try:
        farm_id = int(farm_id)
    except (TypeError, ValueError):
        raise ValidationError("Choose the Source Farm from the list.", "farm")
    f = c.execute("SELECT * FROM live_supplier_farms WHERE id = ?", (farm_id,)).fetchone()
    if not f:
        raise ValidationError("That farm no longer exists.", "farm")
    if f["supplier_id"] != sid:
        raise ValidationError(f"'{f['farm_name']}' is not a farm of this supplier — choose the supplier's own farm "
                              f"(or {UNSPECIFIED_FARM}).", "farm")
    if run_id:
        old = c.execute("SELECT farm_id, farm_name_snapshot FROM live_runs WHERE id = ?", (run_id,)).fetchone()
        if old and old["farm_id"] == farm_id and old["farm_name_snapshot"]:
            return farm_id, old["farm_name_snapshot"]
    return farm_id, f["farm_name"]


# --------------------------------------------------------------------------- #
# Pork categories
# --------------------------------------------------------------------------- #
def get_pork_categories(include_inactive=False):
    with _conn() as c:
        return [dict(r) for r in c.execute(
            "SELECT * FROM live_pork_categories" + ("" if include_inactive else " WHERE active = 1")
            + " ORDER BY sort_order, name").fetchall()]


def save_pork_category(cat_id, name, ice, yld, active=True):
    name = " ".join((name or "").split())
    if not name:
        raise ValidationError("Enter the category name (e.g. Pork Leg).", "name")
    ice_v = _pct(ice, "Ice Deduction %", "ice", required=False, upper=50)
    y_v = _pct(yld, "Expected Yield %", "yield", required=False, allow_zero=False)
    with _conn() as c:
        if c.execute("SELECT 1 FROM live_pork_categories WHERE name = ? AND id != ?", (name, cat_id or 0)).fetchone():
            raise ValidationError(f"Category '{name}' already exists.", "name")
        if cat_id:
            c.execute("UPDATE live_pork_categories SET name = ?, ice_pct = ?, yield_pct = ?, active = ? WHERE id = ?",
                      (name, ice_v, y_v, 1 if active else 0, cat_id))
            return cat_id
        n = c.execute("SELECT COALESCE(MAX(sort_order), 0) + 10 FROM live_pork_categories").fetchone()[0]
        return c.execute("INSERT INTO live_pork_categories (name, ice_pct, yield_pct, sort_order) VALUES (?, ?, ?, ?)",
                         (name, ice_v, y_v, n)).lastrowid


def delete_pork_category(cat_id):
    with _conn() as c:
        c.execute("DELETE FROM live_pork_categories WHERE id = ?", (cat_id,))


# --------------------------------------------------------------------------- #
# Chicken engine
# --------------------------------------------------------------------------- #
def calc_chicken(p):
    """p: animals, live_kg, rate, transport, waste, other, on_ice, sl_ice, on_yield, sl_yield, include_bp, mode,
    on_price, sl_price, on_rows [{destination, weight_kg, animals, liver_kg, gizzard_kg, ligi_kg}],
    sl_rows [{destination, weight_kg, animals, liver_kg, gizzard_kg, ligi_kg}].  Returns every step.
    By-product (Liver / Gizzard / Li/Gi) weights of a style are added to that style's gross weight before the ice
    weightage when include_bp is on."""
    ledger = p.get("mode", "LEDGER") == "LEDGER"
    on_rows, sl_rows = p.get("on_rows", []), p.get("sl_rows", [])
    r = {"mode": "LEDGER" if ledger else "EXACT", "warnings": []}
    animals, live, rate = p["animals"], p["live_kg"], p["rate"]
    r["on_rows_kg"] = sum(x["weight_kg"] for x in on_rows)
    r["liver_kg"] = sum(x.get("liver_kg", 0) for x in on_rows)
    r["gizzard_kg"] = sum(x.get("gizzard_kg", 0) for x in on_rows)
    r["ligi_kg"] = sum(x.get("ligi_kg", 0) for x in on_rows)
    r["bp_kg"] = r["liver_kg"] + r["gizzard_kg"] + r["ligi_kg"]
    r["include_bp"] = bool(p.get("include_bp", 1))
    r["bp_included_kg"] = r["bp_kg"] if r["include_bp"] else 0.0
    r["on_gross"] = r["on_rows_kg"] + r["bp_included_kg"]
    r["on_ice_kg"] = r["on_gross"] * p["on_ice"]
    r["on_net_exact"] = r["on_gross"] - r["on_ice_kg"]
    r["sl_rows_kg"] = sum(x["weight_kg"] for x in sl_rows)
    r["sl_liver_kg"] = sum(x.get("liver_kg", 0) or 0 for x in sl_rows)
    r["sl_gizzard_kg"] = sum(x.get("gizzard_kg", 0) or 0 for x in sl_rows)
    r["sl_ligi_kg"] = sum(x.get("ligi_kg", 0) or 0 for x in sl_rows)
    r["sl_bp_kg"] = r["sl_liver_kg"] + r["sl_gizzard_kg"] + r["sl_ligi_kg"]
    r["sl_bp_included_kg"] = r["sl_bp_kg"] if r["include_bp"] else 0.0
    r["sl_gross"] = r["sl_rows_kg"] + r["sl_bp_included_kg"]
    r["sl_ice_kg"] = r["sl_gross"] * p["sl_ice"]
    r["sl_net_exact"] = r["sl_gross"] - r["sl_ice_kg"]
    if ledger:
        # the book: net weights in whole kg (190.9 − 3% = 185, 297.7 − 2% = 291); 185 × 100 ÷ 80 = 231.2
        r["on_net"] = floor_kg(r["on_net_exact"])
        r["sl_net"] = floor_kg(r["sl_net_exact"])
        r["on_alloc_exact"] = r["on_net"] / p["on_yield"]
        r["on_alloc"] = trunc1(r["on_alloc_exact"])
        r["on_price_w"] = r["on_net"]
        r["sl_price_w"] = r["sl_net"]
    else:
        r["on_net"], r["sl_net"] = r["on_net_exact"], r["sl_net_exact"]
        r["on_alloc_exact"] = r["on_alloc"] = r["on_net"] / p["on_yield"]
        r["on_price_w"], r["sl_price_w"] = r["on_net_exact"], r["sl_net_exact"]
    r["sl_alloc"] = round(live - r["on_alloc"], 1) if ledger else live - r["on_alloc"]      # 660.4 − 231.2 = 429.2
    if r["sl_alloc"] < -EPS:
        r["warnings"].append(f"S/L Allocated Live Weight is negative ({r['sl_alloc']:,.1f} kg): the ON output is "
                             "larger than the live weight allows at the ON expected yield. Check the weights / yield.")
    r["on_expected"] = r["on_alloc"] * p["on_yield"]
    r["on_diff"] = r["on_net"] - r["on_expected"]
    r["sl_expected"] = r["sl_alloc"] * p["sl_yield"]
    if ledger:
        r["sl_expected"] = trunc1(r["sl_expected"])                          # 429.2 × 70 ÷ 100 = 300.4
    r["sl_variance"] = r["sl_net"] - r["sl_expected"]
    r["sl_difference"] = r["sl_expected"] - r["sl_net"]                      # the book: 300.4 − 291 = 9.4
    r["sl_variance_pct"] = (r["sl_variance"] / r["sl_expected"] * 100) if r["sl_expected"] > EPS else None
    r["net_output"] = r["on_net"] + r["sl_net"]
    r["dressing_pct"] = r["net_output"] / live * 100 if live else None
    # counts
    r["on_count"] = sum(x["animals"] for x in on_rows)
    r["sl_count"] = sum(x["animals"] for x in sl_rows)
    if r["on_count"] + r["sl_count"] != animals:
        r["warnings"].append(f"Animal counts don't match: ON {r['on_count']:,} + S/L {r['sl_count']:,} = "
                             f"{r['on_count'] + r['sl_count']:,}, but the run has {animals:,} animals.")
    # costs
    r["purchase_cost"] = live * rate
    r["labor"] = p.get("labor") or 0.0                 # Total Processing Labor Cost (staff wages of this run)
    r["ancillary"] = p["transport"] + p["waste"] + r["labor"] + p["other"]
    r["total_cost"] = r["purchase_cost"] + r["ancillary"]
    r["anc_per_bird"] = r["ancillary"] / animals
    if ledger:
        r["anc_per_bird"] = trunc1(r["anc_per_bird"])                         # 15000 ÷ 299 = 50.1
    r["avg_cost_per_bird"] = r["total_cost"] / animals
    r["on_cost"] = r["on_alloc"] * rate + r["on_count"] * r["anc_per_bird"]
    r["sl_cost"] = r["sl_alloc"] * rate + r["sl_count"] * r["anc_per_bird"]
    r["alloc_check_diff"] = r["on_cost"] + r["sl_cost"] - r["total_cost"]
    r["on_cost_per_bird"] = _div(r["on_cost"], r["on_count"])
    r["sl_cost_per_bird"] = _div(r["sl_cost"], r["sl_count"])
    for k in ("on", "sl"):
        w = r[f"{k}_price_w"]
        cpk = _div(r[f"{k}_cost"], w)
        r[f"{k}_cpk_exact"] = cpk
        r[f"{k}_cpk_display"] = (math.floor(cpk + EPS) if ledger else round(cpk, 2)) if cpk is not None else None
        price = p.get(f"{k}_price")
        r[f"{k}_price"] = price
        if price is not None and cpk is not None:
            r[f"{k}_ppk"] = price - cpk
            r[f"{k}_revenue"] = price * w
            r[f"{k}_profit"] = r[f"{k}_revenue"] - r[f"{k}_cost"]          # = profit per kg × pricing weight
        else:
            r[f"{k}_ppk"] = r[f"{k}_revenue"] = r[f"{k}_profit"] = None
    r["book_rounding"] = ledger            # ON / S/L costs use the per-animal cost cut to 1 decimal, like the book
    if r["on_revenue"] is not None and r["sl_revenue"] is not None:
        r["revenue"] = r["on_revenue"] + r["sl_revenue"]
        # the book: profit = (ON kg × price + S/L kg × price) − total cost (438,460 − 417,844 = 20,616)
        r["profit"] = r["revenue"] - r["total_cost"] if ledger else r["on_profit"] + r["sl_profit"]
        r["profit_check"] = r["revenue"] - r["total_cost"]
        r["profit_check_diff"] = r["profit"] - r["profit_check"]
    else:
        r["revenue"] = r["profit"] = r["profit_check"] = r["profit_check_diff"] = None
    r["inputs"] = {k: p.get(k) for k in ("animals", "live_kg", "rate", "transport", "waste", "labor", "other", "on_ice",
                                         "sl_ice", "on_yield", "sl_yield", "include_bp", "mode", "on_price",
                                         "sl_price")}
    return r


# --------------------------------------------------------------------------- #
# Pork engine
# --------------------------------------------------------------------------- #
def calc_pork(p):
    """p: animals, live_kg, rate, transport, waste, other, mode, method ('NET' | 'LIVE' | 'RUN'),
    rows [{category, destination, weight_kg, ice_pct (fraction or None), yield_pct (fraction or None), price}]."""
    ledger = p.get("mode", "LEDGER") == "LEDGER"
    method = p.get("method")
    r = {"mode": "LEDGER" if ledger else "EXACT", "method": method, "warnings": [], "rows": []}
    animals, live, rate = p["animals"], p["live_kg"], p["rate"]
    r["purchase_cost"] = live * rate
    r["labor"] = p.get("labor") or 0.0                 # Total Processing Labor Cost (staff wages of this run)
    r["ancillary"] = p["transport"] + p["waste"] + r["labor"] + p["other"]
    r["total_cost"] = r["purchase_cost"] + r["ancillary"]
    r["anc_per_animal"] = r["ancillary"] / animals
    r["avg_cost_per_animal"] = r["total_cost"] / animals
    for x in p.get("rows", []):
        ice = x.get("ice_pct") or 0.0
        gross = x["weight_kg"]
        ice_kg = gross * ice
        net_exact = gross - ice_kg
        row = {"category": x.get("category", ""), "destination": x.get("destination", ""), "gross": gross,
               "ice_pct": x.get("ice_pct"), "ice_kg": ice_kg, "net_exact": net_exact,
               "net": trunc1(net_exact) if ledger else net_exact,
               "price_w": floor_kg(net_exact) if ledger else net_exact,
               "yield_pct": x.get("yield_pct"), "price": x.get("price")}
        r["rows"].append(row)
    rows = r["rows"]
    r["gross"] = sum(x["gross"] for x in rows)
    r["ice_kg"] = sum(x["ice_kg"] for x in rows)
    r["net_output"] = sum(x["net"] for x in rows)
    r["dressing_pct"] = r["net_output"] / live * 100 if live else None
    # cost allocation
    if method == "NET":
        tot = sum(x["net_exact"] for x in rows)
        for x in rows:
            x["share"] = x["net_exact"] / tot if tot else 0.0
    elif method == "LIVE":
        for x in rows:
            x["alloc_live"] = x["net_exact"] / x["yield_pct"] if x["yield_pct"] else None
        if any(x["alloc_live"] is None for x in rows):
            r["warnings"].append("'By Live Weight Allocation' needs an Expected Yield % for every category used.")
        tot = sum(x["alloc_live"] or 0 for x in rows)
        r["alloc_live_total"] = tot
        r["unallocated_live"] = live - tot
        if tot > live + EPS:
            r["warnings"].append(f"The live weight allocated to the categories ({tot:,.1f} kg) is more than the "
                                 f"run's live weight ({live:,.1f} kg) — check the yields.")
        for x in rows:
            x["share"] = (x["alloc_live"] or 0) / tot if tot else 0.0
    else:
        for x in rows:
            x["share"] = None
    revenue = 0.0
    priced = True
    for x in rows:
        x["revenue"] = x["price"] * x["price_w"] if x["price"] is not None else None
        if x["revenue"] is None:
            priced = False
        else:
            revenue += x["revenue"]
        if x["share"] is not None:
            x["cost"] = r["total_cost"] * x["share"]
            x["cpk_exact"] = _div(x["cost"], x["price_w"])
            x["cpk_display"] = (math.floor(x["cpk_exact"] + EPS) if ledger else round(x["cpk_exact"], 2)) \
                if x["cpk_exact"] is not None else None
            x["profit"] = x["revenue"] - x["cost"] if x["revenue"] is not None else None
            x["ppk"] = _div(x["profit"], x["price_w"]) if x["profit"] is not None else None
        else:
            x["cost"] = x["cpk_exact"] = x["cpk_display"] = x["profit"] = x["ppk"] = None
    r["revenue"] = revenue if priced and rows else None
    r["profit"] = r["revenue"] - r["total_cost"] if r["revenue"] is not None else None
    r["avg_cpk"] = _div(r["total_cost"], sum(x["price_w"] for x in rows))
    if method in ("NET", "LIVE") and r["profit"] is not None:
        r["row_profit_sum"] = sum(x["profit"] for x in rows if x["profit"] is not None)
        r["profit_check_diff"] = r["row_profit_sum"] - r["profit"]
    r["inputs"] = {k: p.get(k) for k in ("animals", "live_kg", "rate", "transport", "waste", "labor", "other",
                                         "mode", "method")}
    return r


# --------------------------------------------------------------------------- #
# Live calendar: active working date + 'Close Live Day'
# --------------------------------------------------------------------------- #
OPEN_KEY = "live_current_open_date"


def _next_date(d):
    from datetime import timedelta
    return (date.fromisoformat(d) + timedelta(days=1)).isoformat()


def _open_date(c):
    """The active Live working date (first use: today) — with its 'Open' row in live_daily_closures."""
    r = c.execute("SELECT value FROM live_settings WHERE key = ?", (OPEN_KEY,)).fetchone()
    d = r[0] if r and r[0] else date.today().isoformat()
    if not r or r[0] != d:
        c.execute("INSERT OR REPLACE INTO live_settings (key, value) VALUES (?, ?)", (OPEN_KEY, d))
    c.execute("INSERT OR IGNORE INTO live_daily_closures (live_date, status) VALUES (?, 'Open')", (d,))
    return d


def open_date():
    with _conn() as c:
        return _open_date(c)


def day_status(d):
    """'Open' / 'Closed' / 'Closed - No Runs' for a date in the Live calendar, or '' when never tracked."""
    with _conn() as c:
        r = c.execute("SELECT status FROM live_daily_closures WHERE live_date = ?", (d,)).fetchone()
    return r[0] if r else ""


def _check_unlocked(c, d, what="Runs"):
    r = c.execute("SELECT status FROM live_daily_closures WHERE live_date = ?", (d,)).fetchone()
    if r and r[0] != "Open":
        raise ValidationError(f"Live Day {d} is closed ({r[0]}) — {what.lower()} on that date are locked.", "date")


def day_runs(d):
    with _conn() as c:
        return c.execute("SELECT COUNT(*) FROM live_runs WHERE run_date = ?", (d,)).fetchone()[0]


def close_live_day(notes=""):
    """Close the active working date (Closed, or Closed - No Runs) and move to the next calendar date."""
    with _conn() as c:
        d = _open_date(c)
        if d > date.today().isoformat():
            raise ValidationError(f"{d} hasn't come yet — Live Day {d} can be closed on or after that date.")
        n = c.execute("SELECT COUNT(*) FROM live_runs WHERE run_date = ?", (d,)).fetchone()[0]
        status = "Closed" if n else "Closed - No Runs"
        c.execute("""UPDATE live_daily_closures SET status = ?, runs = ?, closed_at = datetime('now','localtime'),
                         notes = ? WHERE live_date = ?""", (status, n, (notes or "").strip(), d))
        nxt = _next_date(d)
        c.execute("INSERT OR REPLACE INTO live_settings (key, value) VALUES (?, ?)", (OPEN_KEY, nxt))
        c.execute("INSERT OR IGNORE INTO live_daily_closures (live_date, status) VALUES (?, 'Open')", (nxt,))
        c.execute("UPDATE live_daily_closures SET status = 'Open', closed_at = NULL WHERE live_date = ?", (nxt,))
    return {"date": d, "status": status, "runs": n, "next": nxt}


def reopen_last_day():
    """Step the working date back to the latest closed date (its runs become editable again)."""
    with _conn() as c:
        cur = _open_date(c)
        last = c.execute("""SELECT live_date FROM live_daily_closures WHERE status <> 'Open' AND live_date < ?
                            ORDER BY live_date DESC LIMIT 1""", (cur,)).fetchone()
        if not last:
            raise ValidationError("There is no closed Live Day to re-open.")
        d = last[0]
        if not c.execute("SELECT 1 FROM live_runs WHERE run_date = ?", (cur,)).fetchone():
            c.execute("DELETE FROM live_daily_closures WHERE live_date = ? AND status = 'Open'", (cur,))
        c.execute("UPDATE live_daily_closures SET status = 'Open', closed_at = NULL WHERE live_date = ?", (d,))
        c.execute("INSERT OR REPLACE INTO live_settings (key, value) VALUES (?, ?)", (OPEN_KEY, d))
    return d


def get_days(date_from=None, date_to=None):
    """Every tracked Live date with its status, run count, live kg and profit (for daily continuity)."""
    sql = """SELECT d.live_date, d.status, d.closed_at, d.notes,
                    (SELECT COUNT(*) FROM live_runs r WHERE r.run_date = d.live_date) AS runs,
                    (SELECT COALESCE(SUM(live_kg), 0) FROM live_runs r WHERE r.run_date = d.live_date) AS live_kg,
                    (SELECT COALESCE(SUM(total_cost), 0) FROM live_runs r WHERE r.run_date = d.live_date) AS cost,
                    (SELECT COALESCE(SUM(profit), 0) FROM live_runs r WHERE r.run_date = d.live_date) AS profit
             FROM live_daily_closures d WHERE 1 = 1"""
    p = []
    if date_from:
        sql += " AND d.live_date >= ?"
        p.append(date_from)
    if date_to:
        sql += " AND d.live_date <= ?"
        p.append(date_to)
    with _conn() as c:
        return [dict(r) for r in c.execute(sql + " ORDER BY d.live_date", p).fetchall()]


# --------------------------------------------------------------------------- #
# Live Supplier Finance (Live-only ledger — never synced to company Finance)
# --------------------------------------------------------------------------- #
def _run_details(kg, rate):
    return f"{kg:,.1f} × {rate:,.2f}"


def save_ledger_entry(entry_id, supplier_id, entry_date, kind, kg=None, rate=None, amount=None, details=""):
    """(+) Live Stock Purchase: KG × Rate (or a lump sum in amount). (−) Payment: amount + reference / method."""
    d = (entry_date or "").strip()
    try:
        day = date.fromisoformat(d)
    except ValueError:
        raise ValidationError("Date must be a real date (YYYY-MM-DD).", "date")
    if day > date.today():
        raise ValidationError(f"Date ({d}) can't be in the future.", "date")
    if kind not in ("PURCHASE", "PAYMENT"):
        raise ValidationError("Choose the entry type.")
    details = " ".join((details or "").split())
    kg_v = _num(kg, "Weight (KG)", "kg")
    rate_v = _num(rate, "Rate / Price (Rs./kg)", "rate")
    amt = _num(amount, "Amount (Rs.)", "amount")
    if kind == "PURCHASE":
        if kg_v and rate_v is not None and rate_v > 0:
            owe = round(kg_v * rate_v, 2)
        elif amt:
            owe, kg_v, rate_v = round(amt, 2), (kg_v or None), (rate_v or None)
        else:
            raise ValidationError("Enter Weight (KG) and Rate (Rs./kg) — or a lump-sum amount.", "kg")
        paid = 0.0
    else:
        if not amt:
            raise ValidationError("Enter the (−) Amount We Pay (Rs.).", "amount")
        if not details:
            raise ValidationError("Enter the payment reference / method (e.g. 'Bank BOC online', 'Cash').",
                                  "details")
        owe, paid, kg_v, rate_v = 0.0, round(amt, 2), None, None
    with _conn() as c:
        if not c.execute("SELECT 1 FROM live_suppliers WHERE id = ?", (supplier_id,)).fetchone():
            raise ValidationError("Choose a Live Supplier.")
        if entry_id:
            old = c.execute("SELECT run_id FROM live_supplier_ledger WHERE id = ?", (entry_id,)).fetchone()
            if not old:
                raise ValidationError("That ledger entry no longer exists.")
            if old["run_id"]:
                raise ValidationError("This purchase was posted from a processing run — change it by editing the run.")
            c.execute("""UPDATE live_supplier_ledger SET supplier_id = ?, entry_date = ?, kind = ?, kg = ?, rate = ?,
                             owe = ?, paid = ?, details = ?, updated_at = datetime('now','localtime') WHERE id = ?""",
                      (supplier_id, d, kind, kg_v, rate_v, owe, paid, details, entry_id))
            return entry_id
        return c.execute("""INSERT INTO live_supplier_ledger (supplier_id, entry_date, kind, kg, rate, owe, paid,
                                details) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                         (supplier_id, d, kind, kg_v, rate_v, owe, paid, details)).lastrowid


def delete_ledger_entry(entry_id):
    with _conn() as c:
        r = c.execute("SELECT run_id FROM live_supplier_ledger WHERE id = ?", (entry_id,)).fetchone()
        if r and r["run_id"]:
            raise ValidationError("This purchase was posted from a processing run — untick 'Auto-post' on the run "
                                  "(or delete the run) to remove it.")
        c.execute("DELETE FROM live_supplier_ledger WHERE id = ?", (entry_id,))


def get_ledger(supplier_id):
    """The supplier's account book in date order with the running Balance (recalculated every time)."""
    with _conn() as c:
        rows = [dict(r) for r in c.execute(
            """SELECT l.*, r.run_no, r.farm_name_snapshot FROM live_supplier_ledger l
               LEFT JOIN live_runs r ON r.id = l.run_id
               WHERE l.supplier_id = ? ORDER BY l.entry_date, l.kind DESC, l.id""", (supplier_id,)).fetchall()]
    bal = 0.0
    for x in rows:
        bal = round(bal + x["owe"] - x["paid"], 2)
        x["balance"] = bal
        if x["kind"] == "PURCHASE":
            txt = _run_details(x["kg"], x["rate"]) if x["kg"] and x["rate"] else "Lump-sum purchase"
            extra = " · ".join(t for t in (x["details"], x["run_no"] and f"run {x['run_no']}",
                                           x.get("farm_name_snapshot") and f"farm: {x['farm_name_snapshot']}") if t)
            x["text"] = txt + (f"  ({extra})" if extra else "")
        else:
            x["text"] = x["details"]
    return rows


def ledger_summary(supplier_id):
    with _conn() as c:
        r = c.execute("""SELECT COALESCE(SUM(owe), 0), COALESCE(SUM(paid), 0), COUNT(*)
                         FROM live_supplier_ledger WHERE supplier_id = ?""", (supplier_id,)).fetchone()
    return {"owe": round(r[0], 2), "paid": round(r[1], 2), "balance": round(r[0] - r[1], 2), "entries": r[2]}


def supplier_balances():
    """Every Live supplier with their outstanding balance (for the selector)."""
    with _conn() as c:
        return [dict(r) for r in c.execute(
            """SELECT s.id, s.code, s.name, s.active,
                      COALESCE(SUM(l.owe), 0) AS owe, COALESCE(SUM(l.paid), 0) AS paid,
                      COALESCE(SUM(l.owe), 0) - COALESCE(SUM(l.paid), 0) AS balance, COUNT(l.id) AS entries
               FROM live_suppliers s LEFT JOIN live_supplier_ledger l ON l.supplier_id = s.id
               GROUP BY s.id ORDER BY s.name COLLATE NOCASE""").fetchall()]


def unposted_runs(supplier_id):
    with _conn() as c:
        return [dict(r) for r in c.execute(
            """SELECT id, run_no, run_date, live_kg, rate FROM live_runs WHERE supplier_id = ?
               AND id NOT IN (SELECT run_id FROM live_supplier_ledger WHERE run_id IS NOT NULL)
               ORDER BY run_date, run_no""", (supplier_id,)).fetchall()]


def post_unposted_runs(supplier_id):
    """Post this supplier's earlier runs that are not in the ledger yet (KG × Rate each)."""
    runs = unposted_runs(supplier_id)
    with _conn() as c:
        for r in runs:
            _post_run(c, r["id"], supplier_id, {"run_date": r["run_date"], "live_kg": r["live_kg"], "rate": r["rate"]},
                      True)
    return len(runs)


def run_posted(run_id):
    with _conn() as c:
        return bool(c.execute("SELECT 1 FROM live_supplier_ledger WHERE run_id = ?", (run_id,)).fetchone())


def _post_run(c, rid, sid, p, post):
    """Keep the run's (+) purchase row in its supplier's ledger in step with the run (KG × Rate)."""
    old = c.execute("SELECT id FROM live_supplier_ledger WHERE run_id = ?", (rid,)).fetchone()
    if not post or not sid:
        if old:
            c.execute("DELETE FROM live_supplier_ledger WHERE id = ?", (old["id"],))
        return False
    owe = round(p["live_kg"] * p["rate"], 2)
    if old:
        c.execute("""UPDATE live_supplier_ledger SET supplier_id = ?, entry_date = ?, kg = ?, rate = ?, owe = ?,
                         updated_at = datetime('now','localtime') WHERE id = ?""",
                  (sid, p["run_date"], p["live_kg"], p["rate"], owe, old["id"]))
    else:
        c.execute("""INSERT INTO live_supplier_ledger (supplier_id, entry_date, kind, kg, rate, owe, run_id)
                     VALUES (?, ?, 'PURCHASE', ?, ?, ?, ?)""", (sid, p["run_date"], p["live_kg"], p["rate"], owe, rid))
    return True


# --------------------------------------------------------------------------- #
# Runs
# --------------------------------------------------------------------------- #
def _next_run_no(c, run_date):
    yr = run_date[:4]
    n = 0
    for (no,) in c.execute("SELECT run_no FROM live_runs WHERE run_no LIKE ?", (f"LIVE-{yr}-%",)):
        t = no.split("-")[-1]
        if t.isdigit():
            n = max(n, int(t))
    return f"LIVE-{yr}-{n + 1:03d}"


def next_run_no(run_date=None):
    with _conn() as c:
        return _next_run_no(c, run_date or _open_date(c))


def _header(h):
    d = (h.get("run_date") or "").strip()
    try:
        day = date.fromisoformat(d)
    except ValueError:
        raise ValidationError("Date must be a real date (YYYY-MM-DD).", "date")
    if day > date.today():
        raise ValidationError(f"Date ({d}) can't be in the future.", "date")
    name = " ".join((h.get("supplier_name") or "").split())
    if not name:
        raise ValidationError("Choose the Live Supplier (or type a one-off supplier name).", "supplier")
    out = {"run_date": d, "supplier_name": name, "reference": (h.get("reference") or "").strip(),
           "animals": _int(h.get("animals"), "Number of Animals", "animals", required=True, minimum=1),
           "live_kg": _num(h.get("live_kg"), "Total Live Weight (kg)", "live_kg", required=True, allow_zero=False),
           "rate": _num(h.get("rate"), "Live Buying Rate (Rs./kg)", "rate", required=True),
           "transport": _num(h.get("transport"), "Transport Cost", "transport") or 0.0,
           "waste": _num(h.get("waste"), "Waste Cost", "waste") or 0.0,
           "other": _num(h.get("other"), "Other Processing Costs", "other") or 0.0,
           "mode": h.get("mode") if h.get("mode") in MODES else "LEDGER",
           "notes": (h.get("notes") or "").strip()}
    out["labor_rows"] = _labor_rows(h.get("labor") or [])
    out["labor"] = round(sum(x["wage"] for x in out["labor_rows"]), 2)
    return out


def labor_employees():
    """Active employees from the Employee Registry (read-only) for the Processing Labor dropdown."""
    try:
        with _conn() as c:
            return [dict(r) for r in c.execute("""SELECT id, emp_code, full_name FROM employees WHERE is_active = 1
                                                  ORDER BY emp_code""").fetchall()]
    except sqlite3.OperationalError:          # Staff & Payroll not set up yet
        return []


def _labor_rows(rows):
    """[{employee_id, wage}] → validated rows with the employee's code and name (one row per employee)."""
    out, seen = [], set()
    emps = None
    for i, x in enumerate(rows, 1):
        eid, wage_txt = x.get("employee_id"), x.get("wage")
        if not eid and str(wage_txt or "").strip() in ("", "0"):
            continue                                   # an empty worker row
        if not eid:
            raise ValidationError(f"Worker row {i}: choose the employee.", "labor")
        wage = _num(wage_txt, f"Worker row {i} Daily Wage / Salary for This Run", "labor", required=True)
        if eid in seen:
            raise ValidationError(f"Worker row {i}: that employee is already on this run.", "labor")
        seen.add(eid)
        if emps is None:
            try:
                with _conn() as c:
                    emps = {r["id"]: r for r in c.execute("SELECT id, emp_code, full_name FROM employees")}
            except sqlite3.OperationalError:
                emps = {}
        e = emps.get(int(eid))
        if not e:
            raise ValidationError(f"Worker row {i}: that employee is no longer in the Employee Registry.", "labor")
        out.append({"employee_id": e["id"], "emp_code": e["emp_code"], "employee_name": e["full_name"],
                    "wage": round(wage, 2)})
    return out


def _supplier_id(c, name):
    r = c.execute("SELECT id, name FROM live_suppliers WHERE name = ?", (name,)).fetchone()
    return (r["id"], r["name"]) if r else (None, name)


def prepare_chicken(h, on_rows, sl_rows):
    """Validate the form and return (params, clean rows)."""
    base = _header(h)
    p = dict(base)
    p["on_ice"] = _pct(h.get("on_ice"), "ON Ice Weightage %", "on_ice", upper=50)
    p["sl_ice"] = _pct(h.get("sl_ice"), "S/L Ice Weightage %", "sl_ice", upper=50)
    p["on_yield"] = _pct(h.get("on_yield"), "ON Expected Yield %", "on_yield", allow_zero=False)
    p["sl_yield"] = _pct(h.get("sl_yield"), "S/L Expected Yield %", "sl_yield", allow_zero=False)
    p["include_bp"] = 1 if h.get("include_bp") else 0
    p["on_price"] = _num(h.get("on_price"), "ON Selling Price per kg", "on_price")
    p["sl_price"] = _num(h.get("sl_price"), "S/L Selling Price per kg", "sl_price")
    on_clean, sl_clean = [], []
    for i, x in enumerate(on_rows, 1):
        row = {"destination": " ".join((x.get("destination") or "").split()),
               "weight_kg": _num(x.get("weight_kg"), f"ON row {i} weight", "on_rows") or 0.0,
               "animals": _int(x.get("animals"), f"ON row {i} animal count", "on_rows"),
               "liver_kg": _num(x.get("liver_kg"), f"ON row {i} Liver weight", "on_rows") or 0.0,
               "gizzard_kg": _num(x.get("gizzard_kg"), f"ON row {i} Gizzard weight", "on_rows") or 0.0,
               "ligi_kg": _num(x.get("ligi_kg"), f"ON row {i} Li/Gi weight", "on_rows") or 0.0}
        if row["weight_kg"] or row["animals"] or row["liver_kg"] or row["gizzard_kg"] or row["ligi_kg"]:
            on_clean.append(row)
    for i, x in enumerate(sl_rows, 1):
        row = {"destination": " ".join((x.get("destination") or "").split()),
               "weight_kg": _num(x.get("weight_kg"), f"S/L row {i} weight", "sl_rows") or 0.0,
               "animals": _int(x.get("animals"), f"S/L row {i} animal count", "sl_rows"),
               "liver_kg": _num(x.get("liver_kg"), f"S/L row {i} Liver weight", "sl_rows") or 0.0,
               "gizzard_kg": _num(x.get("gizzard_kg"), f"S/L row {i} Gizzard weight", "sl_rows") or 0.0,
               "ligi_kg": _num(x.get("ligi_kg"), f"S/L row {i} Li/Gi weight", "sl_rows") or 0.0}
        if row["weight_kg"] or row["animals"] or row["liver_kg"] or row["gizzard_kg"] or row["ligi_kg"]:
            sl_clean.append(row)
    if not on_clean and not sl_clean:
        raise ValidationError("Add at least one ON or S/L output row (destination, weight and animal count).",
                              "on_rows")
    p["on_rows"], p["sl_rows"] = on_clean, sl_clean
    return p


def prepare_pork(h, rows):
    base = _header(h)
    p = dict(base)
    if h.get("method") not in PORK_METHODS:
        raise ValidationError("Choose the Cost Allocation Method for this Pork run.", "method")
    p["method"] = h["method"]
    clean = []
    for i, x in enumerate(rows, 1):
        row = {"category": " ".join((x.get("category") or "").split()),
               "destination": " ".join((x.get("destination") or "").split()),
               "weight_kg": _num(x.get("weight_kg"), f"Row {i} weight", "rows") or 0.0,
               "ice_pct": _pct(x.get("ice_pct"), f"Row {i} Ice %", "rows", required=False, upper=50),
               "yield_pct": _pct(x.get("yield_pct"), f"Row {i} Expected Yield %", "rows", required=False,
                                 allow_zero=False),
               "price": _num(x.get("price"), f"Row {i} Selling Price per kg", "rows")}
        if row["weight_kg"]:
            if not row["category"]:
                raise ValidationError(f"Row {i}: choose the Pork Output Category.", "rows")
            clean.append(row)
    if not clean:
        raise ValidationError("Add at least one Pork output row (category and weight).", "rows")
    if p["method"] == "LIVE":
        miss = sorted({x["category"] for x in clean if not x["yield_pct"]})
        if miss:
            raise ValidationError("'By Live Weight Allocation' needs an Expected Yield % for: " + ", ".join(miss)
                                  + ". Enter it on the rows (or in Live Settings), or choose another method.", "rows")
    p["rows"] = clean
    return p


def save_run(run_id, animal, h, rows_a, rows_b=None):
    """Validate, calculate and save a run (inputs + snapshot of every %, price and the rounding mode used)."""
    if animal not in ANIMALS:
        raise ValidationError("Unknown animal type.")
    if animal == "CHICKEN":
        p = prepare_chicken(h, rows_a, rows_b or [])
        calc = calc_chicken(p)
    else:
        p = prepare_pork(h, rows_a)
        calc = calc_pork(p)
    with _conn() as c:
        _check_unlocked(c, p["run_date"])
        sid, sname = _supplier_id(c, p["supplier_name"])
        fid, fname = _farm(c, h.get("farm_id"), sid, run_id)
        cols = {"animal": animal, "run_date": p["run_date"], "supplier_id": sid, "supplier_name": sname,
                "farm_id": fid, "farm_name_snapshot": fname,
                "reference": p["reference"], "animals": p["animals"], "live_kg": p["live_kg"], "rate": p["rate"],
                "transport": p["transport"], "waste": p["waste"], "other": p["other"], "rounding_mode": p["mode"],
                "notes": p["notes"], "labor": p["labor"], "purchase_cost": calc["purchase_cost"],
                "total_cost": calc["total_cost"],
                "net_output_kg": calc["net_output"], "revenue": calc["revenue"] or 0.0,
                "profit": calc["profit"] if calc["profit"] is not None else 0.0,
                "calc_json": json.dumps(calc, default=float)}
        if animal == "CHICKEN":
            cols.update({"on_ice": p["on_ice"], "sl_ice": p["sl_ice"], "on_yield": p["on_yield"],
                         "sl_yield": p["sl_yield"], "include_bp": p["include_bp"], "on_price": p["on_price"],
                         "sl_price": p["sl_price"], "sl_variance_kg": calc["sl_variance"],
                         "sl_variance_pct": calc["sl_variance_pct"], "cost_method": None})
        else:
            cols.update({"cost_method": p["method"], "on_ice": None, "sl_ice": None, "on_yield": None,
                         "sl_yield": None, "on_price": None, "sl_price": None, "sl_variance_kg": None,
                         "sl_variance_pct": None})
        if run_id:
            old = c.execute("SELECT run_no, animal FROM live_runs WHERE id = ?", (run_id,)).fetchone()
            if not old:
                raise ValidationError("That run no longer exists.")
            if old["animal"] != animal:
                raise ValidationError("A saved run can't change its animal type.")
            od = c.execute("SELECT run_date FROM live_runs WHERE id = ?", (run_id,)).fetchone()[0]
            _check_unlocked(c, od)
            _check_wages_unlocked(c, run_id, p["labor_rows"])
            sets = ", ".join(f"{k} = ?" for k in cols)
            c.execute(f"UPDATE live_runs SET {sets}, updated_at = datetime('now','localtime') WHERE id = ?",
                      list(cols.values()) + [run_id])
            c.execute("DELETE FROM live_run_rows WHERE run_id = ?", (run_id,))
            rid, no = run_id, old["run_no"]
        else:
            no = _next_run_no(c, p["run_date"])
            cols["run_no"] = no
            keys = ", ".join(cols)
            rid = c.execute(f"INSERT INTO live_runs ({keys}) VALUES ({', '.join('?' for _ in cols)})",
                            list(cols.values())).lastrowid
        if animal == "CHICKEN":
            for sec, lst in (("ON", p["on_rows"]), ("SL", p["sl_rows"])):
                for i, x in enumerate(lst):
                    c.execute("""INSERT INTO live_run_rows (run_id, section, seq, destination, weight_kg, animals,
                                     liver_kg, gizzard_kg, ligi_kg) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                              (rid, sec, i, x["destination"], x["weight_kg"], x["animals"], x.get("liver_kg", 0),
                               x.get("gizzard_kg", 0), x.get("ligi_kg", 0)))
        else:
            for i, x in enumerate(p["rows"]):
                c.execute("""INSERT INTO live_run_rows (run_id, section, seq, destination, weight_kg, category,
                                 ice_pct, yield_pct, price) VALUES (?, 'PORK', ?, ?, ?, ?, ?, ?, ?)""",
                          (rid, i, x["destination"], x["weight_kg"], x["category"], x["ice_pct"], x["yield_pct"],
                           x["price"]))
        _sync_labor(c, rid, no, p, animal)
        posted = _post_run(c, rid, sid, p, h.get("post_ledger", True))
    return {"id": rid, "run_no": no, "calc": calc, "posted": posted, "registered": bool(sid)}


def _check_wages_unlocked(c, run_id, new_rows=None):
    """Wages a closed payroll month already paid can't change (new_rows=None: the run is being deleted)."""
    locked = {r["employee_id"]: r for r in c.execute("""SELECT * FROM live_labor_payroll_ledger WHERE run_id = ?
                                                        AND status = 'LOCKED'""", (run_id,)).fetchall()}
    if not locked:
        return
    months = ", ".join(sorted({r["payroll_month"] or "" for r in locked.values()}))
    if new_rows is None:
        raise ValidationError(f"This run's processing wages were already paid in payroll {months} — it can't be "
                              "deleted.")
    new = {x["employee_id"]: x["wage"] for x in new_rows}
    for eid, r in locked.items():
        if eid not in new or abs(new[eid] - r["wage"]) > 0.004:
            raise ValidationError(f"{r['emp_code']} {r['employee_name']}'s wage on this run (Rs. {r['wage']:,.2f}) was "
                                  f"already paid in payroll {months} — it can't be changed or removed.", "labor")


def _sync_labor(c, rid, run_no, p, animal):
    """The run's workers + each one's earned wage line for Staff & Payroll (live_labor_payroll_ledger)."""
    c.execute("DELETE FROM live_run_labor WHERE run_id = ?", (rid,))
    for i, x in enumerate(p["labor_rows"]):
        c.execute("""INSERT INTO live_run_labor (run_id, seq, employee_id, emp_code, employee_name, wage)
                     VALUES (?, ?, ?, ?, ?, ?)""", (rid, i, x["employee_id"], x["emp_code"], x["employee_name"], x["wage"]))
    c.execute("DELETE FROM live_labor_payroll_ledger WHERE run_id = ? AND status = 'OPEN'", (rid,))
    locked = {r[0] for r in c.execute("SELECT employee_id FROM live_labor_payroll_ledger WHERE run_id = ?", (rid,))}
    for x in p["labor_rows"]:
        if x["employee_id"] in locked or x["wage"] <= 0:
            continue
        c.execute("""INSERT INTO live_labor_payroll_ledger (run_id, run_no, run_date, animal, employee_id, emp_code,
                         employee_name, wage) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                  (rid, run_no, p["run_date"], ANIMAL_TEXT[animal], x["employee_id"], x["emp_code"],
                   x["employee_name"], x["wage"]))


def get_labor_ledger(employee_id=None, month=None):
    sql = "SELECT * FROM live_labor_payroll_ledger WHERE 1 = 1"
    q = []
    if employee_id:
        sql += " AND employee_id = ?"
        q.append(employee_id)
    if month:
        sql += " AND substr(run_date, 1, 7) = ?"
        q.append(month)
    with _conn() as c:
        return [dict(r) for r in c.execute(sql + " ORDER BY run_date, run_no", q).fetchall()]


def delete_run(run_id):
    with _conn() as c:
        r = c.execute("SELECT run_date FROM live_runs WHERE id = ?", (run_id,)).fetchone()
        if r:
            _check_unlocked(c, r[0])
            _check_wages_unlocked(c, run_id)
        c.execute("DELETE FROM live_labor_payroll_ledger WHERE run_id = ?", (run_id,))
        c.execute("DELETE FROM live_run_labor WHERE run_id = ?", (run_id,))
        c.execute("DELETE FROM live_supplier_ledger WHERE run_id = ?", (run_id,))
        c.execute("DELETE FROM live_run_rows WHERE run_id = ?", (run_id,))
        c.execute("DELETE FROM live_runs WHERE id = ?", (run_id,))


def get_run(run_id):
    with _conn() as c:
        r = c.execute("SELECT * FROM live_runs WHERE id = ?", (run_id,)).fetchone()
        if not r:
            return None
        r = dict(r)
        rows = [dict(x) for x in c.execute("SELECT * FROM live_run_rows WHERE run_id = ? ORDER BY section, seq",
                                           (run_id,)).fetchall()]
    r["on_rows"] = [x for x in rows if x["section"] == "ON"]
    r["sl_rows"] = [x for x in rows if x["section"] == "SL"]
    r["pork_rows"] = [x for x in rows if x["section"] == "PORK"]
    with _conn() as c:
        r["labor_rows"] = [dict(x) for x in c.execute("SELECT * FROM live_run_labor WHERE run_id = ? ORDER BY seq",
                                                      (run_id,)).fetchall()]
    r["calc"] = recalc(r)
    return r


def recalc(run):
    """The calculation of a saved run, from its OWN saved inputs (never from today's defaults)."""
    if run["animal"] == "CHICKEN":
        return calc_chicken({"animals": run["animals"], "live_kg": run["live_kg"], "rate": run["rate"],
                             "transport": run["transport"], "waste": run["waste"], "other": run["other"],
                             "labor": run.get("labor") or 0.0,
                             "on_ice": run["on_ice"], "sl_ice": run["sl_ice"], "on_yield": run["on_yield"],
                             "sl_yield": run["sl_yield"], "include_bp": run["include_bp"],
                             "mode": run["rounding_mode"], "on_price": run["on_price"], "sl_price": run["sl_price"],
                             "on_rows": run["on_rows"], "sl_rows": run["sl_rows"]})
    return calc_pork({"animals": run["animals"], "live_kg": run["live_kg"], "rate": run["rate"],
                      "transport": run["transport"], "waste": run["waste"], "other": run["other"],
                      "labor": run.get("labor") or 0.0,
                      "mode": run["rounding_mode"], "method": run["cost_method"], "rows": run["pork_rows"]})


def get_runs(date_from=None, date_to=None, animal=None, supplier=None, farm=None):
    """farm: None = all farms · 'none' = runs with no farm (Unspecified / General Farm) · 'id:N' = farm N."""
    sql = "SELECT * FROM live_runs WHERE 1=1"
    p = []
    for cond, val in (("run_date >= ?", date_from), ("run_date <= ?", date_to), ("animal = ?", animal),
                      ("supplier_name = ? COLLATE NOCASE", supplier)):
        if val:
            sql += " AND " + cond
            p.append(val)
    if farm == "none":
        sql += " AND farm_id IS NULL"
    elif farm and str(farm).startswith("id:"):
        sql += " AND farm_id = ?"
        p.append(int(str(farm)[3:]))
    with _conn() as c:
        return [dict(r) for r in c.execute(sql + " ORDER BY run_date DESC, run_no DESC", p).fetchall()]


def destinations():
    """Registered Destinations / Buyers first (A–Z), then other names already typed on runs."""
    with _conn() as c:
        reg = [r[0] for r in c.execute("SELECT name FROM live_destinations WHERE active = 1 "
                                       "ORDER BY name COLLATE NOCASE")]
        hidden = {r[0].lower() for r in c.execute("SELECT name FROM live_destinations WHERE active = 0")}
        used = [r[0] for r in c.execute("""SELECT destination FROM live_run_rows WHERE destination != ''
                                           GROUP BY destination COLLATE NOCASE ORDER BY COUNT(*) DESC""")]
    have = {n.lower() for n in reg} | hidden
    return reg + [n for n in used if n.lower() not in have]


def get_destinations(include_inactive=False):
    with _conn() as c:
        rows = [dict(r) for r in c.execute(
            """SELECT d.*, (SELECT COUNT(*) FROM live_run_rows x WHERE x.destination = d.name COLLATE NOCASE)
                      AS used FROM live_destinations d""" + ("" if include_inactive else " WHERE d.active = 1")
            + " ORDER BY d.name COLLATE NOCASE").fetchall()]
    return rows


def next_destination_code(c=None):
    def calc(conn):
        n = 0
        for (code,) in conn.execute("SELECT code FROM live_destinations"):
            t = code.upper().replace("LD-", "")
            if t.isdigit():
                n = max(n, int(t))
        return f"LD-{n + 1:03d}"
    if c is not None:
        return calc(c)
    with _conn() as conn:
        return calc(conn)


def save_destination(dest_id, name, contact="", notes="", active=True):
    name = " ".join((name or "").split())
    if not name:
        raise ValidationError("Enter the Destination / Buyer name.", "name")
    if len(name) > 80:
        raise ValidationError("Name is too long (80 characters max).", "name")
    with _conn() as c:
        if c.execute("SELECT 1 FROM live_destinations WHERE name = ? AND id != ?", (name, dest_id or 0)).fetchone():
            raise ValidationError(f"'{name}' is already registered.", "name")
        vals = (name, (contact or "").strip(), (notes or "").strip(), 1 if active else 0)
        if dest_id:
            old = c.execute("SELECT name FROM live_destinations WHERE id = ?", (dest_id,)).fetchone()
            if not old:
                raise ValidationError("That destination no longer exists.")
            c.execute("UPDATE live_destinations SET name = ?, contact = ?, notes = ?, active = ? WHERE id = ?",
                      vals + (dest_id,))
            if old["name"] != name:          # keep the saved runs' rows under the new name
                c.execute("UPDATE live_run_rows SET destination = ? WHERE destination = ? COLLATE NOCASE",
                          (name, old["name"]))
            return dest_id
        return c.execute("INSERT INTO live_destinations (name, contact, notes, active, code) VALUES (?, ?, ?, ?, ?)",
                         vals + (next_destination_code(c),)).lastrowid


def delete_destination(dest_id):
    """Removes it from the list only — runs keep the name written on their rows."""
    with _conn() as c:
        c.execute("DELETE FROM live_destinations WHERE id = ?", (dest_id,))


# --------------------------------------------------------------------------- #
# Ledger examples the Chicken engine must reproduce (used by the built-in check)
# --------------------------------------------------------------------------- #
VERIFY_YIELD_RUN = {   # 18/11 — yield run
    "animals": 1, "live_kg": 604.7, "rate": 0, "transport": 0, "waste": 0, "other": 0, "on_ice": 0.03,
    "sl_ice": 0.02, "on_yield": 0.80, "sl_yield": 0.70, "include_bp": 1, "mode": "LEDGER", "on_price": None,
    "sl_price": None, "on_rows": [{"weight_kg": 159.3, "animals": 0, "ligi_kg": 10.5}],
    "sl_rows": [{"weight_kg": 298.3, "animals": 0}]}
VERIFY_PRICING_RUN = {   # 19/11 — pricing run, Match Ledger
    "animals": 200, "live_kg": 479.1, "rate": 615, "transport": 6000, "waste": 9000, "other": 0, "on_ice": 0.03,
    "sl_ice": 0.02, "on_yield": 0.80, "sl_yield": 0.70, "include_bp": 1, "mode": "LEDGER", "on_price": 860,
    "sl_price": 970, "on_rows": [{"weight_kg": 113.3, "animals": 60, "ligi_kg": 8.9}],
    "sl_rows": [{"weight_kg": 238.1, "animals": 140}]}


VERIFY_BOOK_RUN = {   # the book page K.M.D 660.4 kg × 610, 299 animals (Match Ledger)
    "animals": 299, "live_kg": 660.4, "rate": 610, "transport": 5000, "waste": 10000, "other": 0, "on_ice": 0.03,
    "sl_ice": 0.02, "on_yield": 0.80, "sl_yield": 0.70, "include_bp": 1, "mode": "LEDGER", "on_price": 860,
    "sl_price": 960,
    "on_rows": [{"weight_kg": 130.8, "animals": 73, "liver_kg": 4.6, "gizzard_kg": 8.7},
                {"weight_kg": 2.0, "animals": 1}, {"weight_kg": 44.8, "animals": 24}],
    "sl_rows": [{"weight_kg": 75.1, "animals": 51}, {"weight_kg": 103.5, "animals": 70},
                {"weight_kg": 119.1, "animals": 80}]}


def verify_engine():
    """[(check, expected, got, ok)] — the book page (Match Ledger), step by step."""
    b = calc_chicken(VERIFY_BOOK_RUN)
    checks = [("ON kg + Li/Gi", 190.9, b["on_gross"]), ("ON net 190.9 − 3%", 185, b["on_net"]),
              ("ON live 185 × 100 ÷ 80", 231.2, b["on_alloc"]), ("Remaining for S/L 660.4 − 231.2", 429.2, b["sl_alloc"]),
              ("Expected S/L 429.2 × 70 ÷ 100", 300.4, b["sl_expected"]), ("S/L net 297.7 − 2%", 291, b["sl_net"]),
              ("S/L difference 300.4 − 291", 9.4, b["sl_difference"]),
              ("Transport + waste per animal 15000 ÷ 299", 50.1, b["anc_per_bird"]),
              ("Total cost 15000 + 402844", 417844.0, b["total_cost"]),
              ("ON cost 231.2 × 610 + 98 × 50.1", 145941.8, b["on_cost"]),
              ("ON cost per kg ÷ 185", 788, b["on_cpk_display"]),
              ("S/L cost 429.2 × 610 + 201 × 50.1", 271882.1, b["sl_cost"]),
              ("S/L cost per kg ÷ 291", 934, b["sl_cpk_display"]),
              ("ON 185 × 860", 159100.0, b["on_revenue"]), ("S/L 291 × 960", 279360.0, b["sl_revenue"]),
              ("Revenue", 438460.0, b["revenue"]), ("Profit 438460 − 417844", 20616.0, b["profit"])]
    return [(n, e, g, g is not None and abs(e - g) < 0.006) for n, e, g in checks]


def preview_run(animal, h, rows_a, rows_b=None, run_no="(new)", run_id=None):
    """Calculate an unsaved run for the live on-screen summary (supplier / date may still be missing)."""
    h = dict(h)
    if not (h.get("supplier_name") or "").strip():
        h["supplier_name"] = "—"
    try:
        date.fromisoformat((h.get("run_date") or "").strip())
    except ValueError:
        h["run_date"] = date.today().isoformat()
    if animal == "CHICKEN":
        p = prepare_chicken(h, rows_a, rows_b or [])
        calc = calc_chicken(p)
        extra = {k: p[k] for k in ("on_ice", "sl_ice", "on_yield", "sl_yield", "include_bp", "on_price", "sl_price")}
        extra.update(on_rows=p["on_rows"], sl_rows=p["sl_rows"], pork_rows=[], cost_method=None)
    else:
        p = prepare_pork(h, rows_a)
        calc = calc_pork(p)
        extra = {"pork_rows": p["rows"], "on_rows": [], "sl_rows": [], "cost_method": p["method"]}
    with _conn() as c:
        sid, _ = _supplier_id(c, p["supplier_name"])
    run = {"id": run_id, "run_no": run_no, "animal": animal, "run_date": p["run_date"], "supplier_id": sid,
           "supplier_name": p["supplier_name"], "reference": p["reference"], "animals": p["animals"],
           "live_kg": p["live_kg"], "rate": p["rate"], "transport": p["transport"], "waste": p["waste"],
           "other": p["other"], "labor": p["labor"], "labor_rows": p["labor_rows"], "rounding_mode": p["mode"],
           "calc": calc}
    run.update(extra)
    return run


def home_stats():
    today = date.today()
    first = today.replace(day=1).isoformat()
    with _conn() as c:
        m = c.execute("""SELECT COUNT(*), COALESCE(SUM(animals), 0), COALESCE(SUM(live_kg), 0),
                                COALESCE(SUM(net_output_kg), 0), COALESCE(SUM(profit), 0)
                         FROM live_runs WHERE run_date >= ?""", (first,)).fetchone()
        by = {r[0]: r[1] for r in c.execute("SELECT animal, COUNT(*) FROM live_runs GROUP BY animal")}
        sup = c.execute("SELECT COUNT(*) FROM live_suppliers WHERE active = 1").fetchone()[0]
    return {"month_runs": m[0], "month_animals": m[1], "month_live": m[2], "month_net": m[3], "month_profit": m[4],
            "chicken_runs": by.get("CHICKEN", 0), "pork_runs": by.get("PORK", 0), "suppliers": sup}
