"""Farm Management — data layer (completely standalone).

Isolation rules
---------------
* Only `farm_*` tables. Nothing here reads, writes, alters or syncs any company table (products, stock, sessions,
  finance, payroll, own shops ...).
* Its own SQLite connection (same database file) that never fires the main app's commit listeners, so Farm saves
  never refresh / touch the wholesale screens, notifications, reports or Month-End.

Tables
------
farm_batches       one row per flock (BATCH-001 ...): placement date, starting chick count, breed, notes, status
farm_daily_flock   the chick-count book: one line per day (or a Count Correction line) with the bird weight,
                   chicks added / deaths / other removals and the running balance
farm_audit         every create / edit / delete / count correction, with the details
farm_booster_ledger booster / vaccine / electrolyte stock & usage per batch with its running remaining balance
                    (booster_type_id → farm_booster_types, added later; booster_name keeps the name text)
farm_booster_types  Booster Name / Type registry (Farm Settings): name, default unit, notes, active flag
farm_categories    editable farm cost / receipt categories (pre-seeded)
farm_ledger        farm-only expenses & receipts (batch-specific or farm overall) — never posted to company Finance
farm_settings      farm-only settings (Farm Opening Balance)
farm_bird_sales    partial bird sales / harvests of a batch (FS-001 ...): birds, live weight, rate, value, buyer
farm_buyer_payments money received for a bird sale (at the sale and later installments) — each one is posted to
                   farm_ledger as a 'Bird / Farm Sales Receipt' inflow of that batch on the date it was received
farm_batch_fcr     FCR Tracking: cumulative feed eaten per bird (grams) per batch Day # — FCR = food ÷ avg weight
farm_fcr_pay_rates FCR → worker payment rate (Rs. per 1,000 birds), editable in Farm Settings (seeded once)
farm_batch_workers the farm worker(s) assigned to a batch, with their split %
farm_batch_payments / farm_batch_payment_lines
                   the Farm Batch Worker Pay Sheet (FPS-001 ...): final FCR, the rate SNAPSHOT used, eligible birds,
                   payout, and each worker's share — each share is posted to farm_ledger as a 'Labor / Wages' expense
                   of that batch (source WORKER_PAY). Never sent to the company Staff & Payroll.

Weights are stored in grams (avg_weight_g) together with the unit they were entered in (g or kg), so the ledger shows
"40 g" or "1.850 kg" exactly the way it was written in the book.
"""
import sqlite3
from contextlib import contextmanager
from datetime import date

from app_paths import DB_PATH
from database import ValidationError   # the shared error type only (no data access)

MAX_BIRD_G = 10000          # 10 kg per bird — anything above is surely a g / kg mix-up
STATUSES = ("Active", "Completed")
DEFAULT_CATEGORIES = (("Chicks", "Expense"), ("Feed (Starter / Finisher)", "Expense"),
                      ("Medicine (Beheth)", "Expense"), ("Vaccine / Booster", "Expense"),
                      ("Paddy Husk / Litter (Dahaiya)", "Expense"), ("Water / Utilities", "Expense"),
                      ("Labor / Wages", "Expense"), ("Transport", "Expense"), ("Equipment / Repairs", "Expense"),
                      ("Bird / Farm Sales Receipt", "Receipt"), ("Other", "Both"))
CATEGORY_KINDS = ("Expense", "Receipt", "Both")
BOOSTER_TYPES = ("Booster", "Vaccine", "Electrolyte")
BOOSTER_UNITS = ("ml", "L", "g", "kg", "packets", "doses", "tablets", "bottles")


# --------------------------------------------------------------------------- #
# Connection (private to the Farm module: no commit listeners)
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
            CREATE TABLE IF NOT EXISTS farm_batches (
                id             INTEGER PRIMARY KEY AUTOINCREMENT,
                batch_code     TEXT    NOT NULL UNIQUE COLLATE NOCASE,
                placement_date TEXT    NOT NULL,
                start_count    INTEGER NOT NULL CHECK (start_count > 0),
                breed          TEXT    NOT NULL DEFAULT '',
                source_notes   TEXT    NOT NULL DEFAULT '',
                comments       TEXT    NOT NULL DEFAULT '',
                status         TEXT    NOT NULL DEFAULT 'Active' CHECK (status IN ('Active', 'Completed')),
                completed_date TEXT,
                created_at     TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
                updated_at     TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
            );
            CREATE TABLE IF NOT EXISTS farm_daily_flock (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                batch_id        INTEGER NOT NULL REFERENCES farm_batches(id),
                entry_date      TEXT    NOT NULL,
                day_no          INTEGER NOT NULL CHECK (day_no >= 0),
                entry_type      TEXT    NOT NULL DEFAULT 'DAILY' CHECK (entry_type IN ('DAILY', 'ADJUST')),
                avg_weight_g    REAL    CHECK (avg_weight_g IS NULL OR avg_weight_g > 0),
                weight_unit     TEXT    NOT NULL DEFAULT 'g' CHECK (weight_unit IN ('g', 'kg')),
                sample_size     INTEGER CHECK (sample_size IS NULL OR sample_size > 0),
                sample_notes    TEXT    NOT NULL DEFAULT '',
                added           INTEGER NOT NULL DEFAULT 0 CHECK (added >= 0),
                deaths          INTEGER NOT NULL DEFAULT 0 CHECK (deaths >= 0),
                removals        INTEGER NOT NULL DEFAULT 0 CHECK (removals >= 0),
                counted         INTEGER CHECK (counted IS NULL OR counted >= 0),   -- ADJUST: physical recount
                adjustment      INTEGER NOT NULL DEFAULT 0,                          -- ADJUST: recount − book
                reason          TEXT    NOT NULL DEFAULT '',
                prev_balance    INTEGER NOT NULL DEFAULT 0,
                closing_balance INTEGER NOT NULL DEFAULT 0,
                notes           TEXT    NOT NULL DEFAULT '',
                created_at      TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
                updated_at      TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
            );
            CREATE INDEX IF NOT EXISTS idx_farm_flock_batch ON farm_daily_flock(batch_id, entry_date, id);
            CREATE TABLE IF NOT EXISTS farm_booster_ledger (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                batch_id      INTEGER NOT NULL REFERENCES farm_batches(id),
                entry_date    TEXT    NOT NULL,
                booster_name  TEXT    NOT NULL COLLATE NOCASE,
                unit          TEXT    NOT NULL,
                received      REAL    NOT NULL DEFAULT 0 CHECK (received >= 0),
                used          REAL    NOT NULL DEFAULT 0 CHECK (used >= 0),
                wasted        REAL    NOT NULL DEFAULT 0 CHECK (wasted >= 0),
                prev_balance  REAL    NOT NULL DEFAULT 0,
                balance       REAL    NOT NULL DEFAULT 0,
                notes         TEXT    NOT NULL DEFAULT '',
                created_at    TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
                updated_at    TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
            );
            CREATE INDEX IF NOT EXISTS idx_farm_booster ON farm_booster_ledger(batch_id, booster_name, entry_date, id);
            CREATE TABLE IF NOT EXISTS farm_categories (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                name       TEXT    NOT NULL UNIQUE COLLATE NOCASE,
                kind       TEXT    NOT NULL DEFAULT 'Expense' CHECK (kind IN ('Expense', 'Receipt', 'Both')),
                active     INTEGER NOT NULL DEFAULT 1,
                sort_order INTEGER NOT NULL DEFAULT 100
            );
            CREATE TABLE IF NOT EXISTS farm_ledger (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                entry_date   TEXT    NOT NULL,
                scope        TEXT    NOT NULL CHECK (scope IN ('BATCH', 'FARM')),
                batch_id     INTEGER REFERENCES farm_batches(id),
                category_id  INTEGER NOT NULL REFERENCES farm_categories(id),
                description  TEXT    NOT NULL DEFAULT '',
                qty          REAL,
                unit_price   REAL,
                outflow      REAL    NOT NULL DEFAULT 0 CHECK (outflow >= 0),
                inflow       REAL    NOT NULL DEFAULT 0 CHECK (inflow >= 0),
                payment_note TEXT    NOT NULL DEFAULT '',
                created_at   TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
                updated_at   TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
                CHECK ((scope = 'BATCH' AND batch_id IS NOT NULL) OR (scope = 'FARM' AND batch_id IS NULL))
            );
            CREATE INDEX IF NOT EXISTS idx_farm_ledger ON farm_ledger(entry_date, id);
            CREATE TABLE IF NOT EXISTS farm_settings (
                key   TEXT PRIMARY KEY,
                value TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS farm_bird_sales (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                sale_no       TEXT    NOT NULL UNIQUE,
                batch_id      INTEGER NOT NULL REFERENCES farm_batches(id),
                sale_date     TEXT    NOT NULL,
                day_no        INTEGER NOT NULL DEFAULT 0,
                buyer         TEXT    NOT NULL DEFAULT '',
                birds         INTEGER NOT NULL CHECK (birds > 0),
                weight_kg     REAL    CHECK (weight_kg IS NULL OR weight_kg > 0),
                rate_basis    TEXT    NOT NULL DEFAULT 'KG' CHECK (rate_basis IN ('KG', 'BIRD')),
                rate          REAL    CHECK (rate IS NULL OR rate >= 0),
                total_value   REAL    NOT NULL CHECK (total_value >= 0),
                value_manual  INTEGER NOT NULL DEFAULT 0,
                payment_mode  TEXT    NOT NULL DEFAULT 'CASH' CHECK (payment_mode IN ('CASH', 'CREDIT', 'PARTIAL')),
                notes         TEXT    NOT NULL DEFAULT '',
                created_at    TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
                updated_at    TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
            );
            CREATE INDEX IF NOT EXISTS idx_farm_sales ON farm_bird_sales(batch_id, sale_date, id);
            CREATE TABLE IF NOT EXISTS farm_buyer_payments (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                sale_id    INTEGER NOT NULL REFERENCES farm_bird_sales(id),
                pay_date   TEXT    NOT NULL,
                amount     REAL    NOT NULL CHECK (amount > 0),
                at_sale    INTEGER NOT NULL DEFAULT 0,
                method     TEXT    NOT NULL DEFAULT '',
                notes      TEXT    NOT NULL DEFAULT '',
                ledger_id  INTEGER,
                created_at TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
            );
            CREATE TABLE IF NOT EXISTS farm_audit (
                id        INTEGER PRIMARY KEY AUTOINCREMENT,
                at        TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
                batch_id  INTEGER,
                action    TEXT    NOT NULL,
                details   TEXT    NOT NULL DEFAULT ''
            );
        """)
        if not c.execute("SELECT 1 FROM farm_settings WHERE key = 'categories_seeded'").fetchone():
            for i, (name, kind) in enumerate(DEFAULT_CATEGORIES):
                c.execute("INSERT OR IGNORE INTO farm_categories (name, kind, sort_order) VALUES (?, ?, ?)",
                          (name, kind, (i + 1) * 10))
            c.execute("INSERT INTO farm_settings (key, value) VALUES ('categories_seeded', '1')")
        cols = {r[1] for r in c.execute("PRAGMA table_info(farm_ledger)")}
        if "source" not in cols:                      # receipts created by Bird Sales are managed there
            c.execute("ALTER TABLE farm_ledger ADD COLUMN source TEXT NOT NULL DEFAULT ''")
            c.execute("ALTER TABLE farm_ledger ADD COLUMN source_id INTEGER")
        cols = {r[1] for r in c.execute("PRAGMA table_info(farm_daily_flock)")}
        if "sold" not in cols:                        # birds sold that day (from Bird Sales), kept by _recompute
            c.execute("ALTER TABLE farm_daily_flock ADD COLUMN sold INTEGER NOT NULL DEFAULT 0")
        _sales_category(c)
        _init_fcr_pay(c)
        _init_booster_types(c)
        cols = {r[1] for r in c.execute("PRAGMA table_info(farm_batch_payments)")}
        for col in ("final_alive_birds INTEGER", "final_live_weight_kg REAL", "final_booster_kg REAL"):
            if col.split()[0] not in cols:
                c.execute(f"ALTER TABLE farm_batch_payments ADD COLUMN {col}")


def _audit(c, batch_id, action, details):
    c.execute("INSERT INTO farm_audit (batch_id, action, details) VALUES (?, ?, ?)", (batch_id, action, details))


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _day(value, label, field, allow_future=False):
    v = (value or "").strip()
    try:
        d = date.fromisoformat(v)
    except ValueError:
        raise ValidationError(f"{label} must be a real date (YYYY-MM-DD).", field)
    if not allow_future and d > date.today():
        raise ValidationError(f"{label} ({v}) can't be in the future.", field)
    return d.isoformat()


def _int(value, label, field, default=0, minimum=0):
    s = str(value if value is not None else "").replace(",", "").strip()
    if s == "":
        return default
    try:
        n = int(float(s))
        if float(s) != n:
            raise ValueError
    except ValueError:
        raise ValidationError(f"{label} must be a whole number.", field)
    if n < minimum:
        raise ValidationError(f"{label} can't be less than {minimum}.", field)
    return n


def weight_to_g(value, unit):
    """'40' + 'g' → 40.0;  '1.85' + 'kg' → 1850.0;  '' → None."""
    s = str(value or "").replace(",", "").strip()
    if s == "":
        return None
    try:
        w = float(s)
    except ValueError:
        raise ValidationError("Average Bird Weight must be a number.", "weight")
    if w <= 0:
        raise ValidationError("Average Bird Weight must be more than 0.", "weight")
    g = w * 1000 if unit == "kg" else w
    if g > MAX_BIRD_G:
        hint = " Did you mean grams (g)?" if unit == "kg" else ""
        raise ValidationError(f"{w:g} {unit} per bird is too heavy (over 10 kg).{hint}", "weight")
    return round(g, 3)


def fmt_weight(g, unit="g"):
    """Show a weight the way it was entered: '40 g', '1,250 g' or '1.850 kg'."""
    if g is None:
        return "—"
    if unit == "kg":
        return f"{g / 1000:,.3f} kg"
    return f"{g:,.0f} g" if abs(g - round(g)) < 1e-9 else f"{g:,.1f} g"


def other_unit(g, unit):
    """The same weight in the other unit, for the live hint under the entry."""
    if g is None:
        return ""
    return f"= {g / 1000:,.3f} kg" if unit == "g" else (f"= {g:,.0f} g" if abs(g - round(g)) < 1e-9
                                                           else f"= {g:,.1f} g")


def suggested_day(placement_date, entry_date):
    try:
        return (date.fromisoformat(entry_date) - date.fromisoformat(placement_date)).days + 1
    except ValueError:
        return None


# --------------------------------------------------------------------------- #
# Batches
# --------------------------------------------------------------------------- #
def next_batch_code():
    with _conn() as c:
        n = 0
        for (code,) in c.execute("SELECT batch_code FROM farm_batches"):
            tail = code.upper().replace("BATCH-", "")
            if tail.isdigit():
                n = max(n, int(tail))
    return f"BATCH-{n + 1:03d}"


def save_batch(batch_id, code, placement_date, start_count, breed="", source_notes="", comments="", status="Active"):
    """Create (batch_id None) or edit a batch. Editing the placement date / starting count re-checks the whole
    ledger so no running balance can go below zero."""
    code = (code or "").strip().upper()
    if not code:
        raise ValidationError("Enter the Batch Code (e.g. BATCH-001).", "code")
    if len(code) > 30:
        raise ValidationError("Batch Code is too long (30 characters max).", "code")
    placed = _day(placement_date, "Placement Date", "placement")
    start = _int(start_count, "Starting Chick Count", "start", default=None, minimum=1)
    if start is None:
        raise ValidationError("Enter the Starting Chick Count.", "start")
    if status not in STATUSES:
        raise ValidationError("Status must be Active or Completed.")
    vals = ((breed or "").strip(), (source_notes or "").strip(), (comments or "").strip())
    with _conn() as c:
        dup = c.execute("SELECT id FROM farm_batches WHERE batch_code = ? AND id != ?",
                        (code, batch_id or 0)).fetchone()
        if dup:
            raise ValidationError(f"Batch Code {code} is already used.", "code")
        if batch_id:
            old = c.execute("SELECT * FROM farm_batches WHERE id = ?", (batch_id,)).fetchone()
            if not old:
                raise ValidationError("That batch no longer exists.")
            first = c.execute("""SELECT MIN(d) FROM (SELECT MIN(entry_date) AS d FROM farm_daily_flock
                                    WHERE batch_id = ? UNION ALL SELECT MIN(sale_date) FROM farm_bird_sales
                                    WHERE batch_id = ?)""", (batch_id, batch_id)).fetchone()[0]
            if first and first < placed:
                raise ValidationError(f"The Daily Flock / Bird Sales ledger already has a line on {first}, so the "
                                      f"Placement Date can't be after that (move it to {first} or earlier).",
                                      "placement")
            done = (old["completed_date"] if old["status"] == "Completed" else None)
            if status == "Completed" and not done:
                done = date.today().isoformat()
            c.execute("""UPDATE farm_batches SET batch_code = ?, placement_date = ?, start_count = ?, breed = ?,
                             source_notes = ?, comments = ?, status = ?, completed_date = ?,
                             updated_at = datetime('now','localtime') WHERE id = ?""",
                      (code, placed, start, *vals, status, done if status == "Completed" else None, batch_id))
            if placed != old["placement_date"]:
                _renumber_days(c, batch_id, old["placement_date"], placed)
            _recompute(c, batch_id, context="batch")
            changes = [f"{k}: {old[k]} → {v}" for k, v in (("batch_code", code), ("placement_date", placed),
                                                           ("start_count", start), ("status", status))
                       if str(old[k]) != str(v)]
            _audit(c, batch_id, "Batch edited", f"{code}: " + ("; ".join(changes) or "notes / breed updated"))
            return batch_id
        cur = c.execute("""INSERT INTO farm_batches (batch_code, placement_date, start_count, breed, source_notes,
                               comments, status, completed_date) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                        (code, placed, start, *vals, status,
                         date.today().isoformat() if status == "Completed" else None))
        _audit(c, cur.lastrowid, "Batch created", f"{code}: placed {placed}, {start:,} chicks")
        return cur.lastrowid


def delete_batch(batch_id):
    with _conn() as c:
        b = c.execute("SELECT batch_code FROM farm_batches WHERE id = ?", (batch_id,)).fetchone()
        if not b:
            return
        for table, what in (("farm_daily_flock", "daily ledger line(s)"), ("farm_booster_ledger", "booster line(s)"),
                            ("farm_bird_sales", "bird sale(s)"), ("farm_ledger", "farm cost / receipt entr(ies)"),
                            ("farm_batch_payments", "worker pay sheet(s)")):
            n = c.execute(f"SELECT COUNT(*) FROM {table} WHERE batch_id = ?", (batch_id,)).fetchone()[0]
            if n:
                raise ValidationError(f"{b['batch_code']} has {n} {what} — delete those first, or mark the batch "
                                      "Completed instead.")
        for table in ("farm_batch_fcr", "farm_batch_workers"):       # food entries / worker names of an empty batch
            c.execute(f"DELETE FROM {table} WHERE batch_id = ?", (batch_id,))
        c.execute("DELETE FROM farm_batches WHERE id = ?", (batch_id,))
        _audit(c, batch_id, "Batch deleted", b["batch_code"])


def _total_costs(c, batch_id):
    """Farm-recorded costs of a batch (Farm Costs & Balance section; 0 until that section records any)."""
    try:
        return c.execute("SELECT COALESCE(SUM(outflow), 0) FROM farm_ledger WHERE scope = 'BATCH' AND batch_id = ?",
                         (batch_id,)).fetchone()[0] or 0.0
    except sqlite3.OperationalError:
        return 0.0


def _counts(c, batch_id, table):
    try:
        return c.execute(f"SELECT COUNT(*) FROM {table} WHERE batch_id = ?", (batch_id,)).fetchone()[0]
    except sqlite3.OperationalError:
        return 0


def get_batches(status=None):
    """Batches with their overview: current live count, latest avg weight, age (Day #), total costs."""
    sql = "SELECT * FROM farm_batches"
    p = []
    if status:
        sql += " WHERE status = ?"
        p.append(status)
    today = date.today()
    out = []
    with _conn() as c:
        for b in c.execute(sql + " ORDER BY status, placement_date DESC, id DESC", p).fetchall():
            b = dict(b)
            last = c.execute("""SELECT closing_balance, entry_date, day_no FROM farm_daily_flock WHERE batch_id = ?
                                ORDER BY entry_date DESC, id DESC LIMIT 1""", (b["id"],)).fetchone()
            tl = _timeline(c, b["id"])
            w = c.execute("""SELECT avg_weight_g, weight_unit, entry_date, day_no FROM farm_daily_flock
                             WHERE batch_id = ? AND avg_weight_g IS NOT NULL
                             ORDER BY entry_date DESC, id DESC LIMIT 1""", (b["id"],)).fetchone()
            b["live_count"] = tl[-1]["closing_balance"] if tl else b["start_count"]
            b["last_entry"] = last["entry_date"] if last else None
            b["last_day_no"] = last["day_no"] if last else None
            b["weight_g"] = w["avg_weight_g"] if w else None
            b["weight_unit"] = w["weight_unit"] if w else "g"
            b["weight_text"] = fmt_weight(w["avg_weight_g"], w["weight_unit"]) if w else "—"
            b["weight_date"] = w["entry_date"] if w else None
            ref = date.fromisoformat(b["completed_date"]) if b["status"] == "Completed" and b["completed_date"] \
                else today
            b["age_day"] = (ref - date.fromisoformat(b["placement_date"])).days + 1
            b["total_costs"] = round(_total_costs(c, b["id"]), 2)
            b["flock_entries"] = _counts(c, b["id"], "farm_daily_flock")
            b["booster_entries"] = _counts(c, b["id"], "farm_booster_ledger")
            b["cost_entries"] = _counts(c, b["id"], "farm_ledger")
            b["total_receipts"] = round(c.execute("SELECT COALESCE(SUM(inflow), 0) FROM farm_ledger WHERE "
                                                  "scope = 'BATCH' AND batch_id = ?", (b["id"],)).fetchone()[0], 2)
            sale = c.execute("""SELECT COUNT(*), COALESCE(SUM(birds), 0), COALESCE(SUM(weight_kg), 0),
                                       COALESCE(SUM(total_value), 0) FROM farm_bird_sales WHERE batch_id = ?""",
                             (b["id"],)).fetchone()
            paid = c.execute("""SELECT COALESCE(SUM(p.amount), 0) FROM farm_buyer_payments p
                                JOIN farm_bird_sales s ON s.id = p.sale_id WHERE s.batch_id = ?""",
                             (b["id"],)).fetchone()[0]
            b["sales_count"], b["birds_sold"], b["kg_sold"], b["sales_value"] = sale[0], sale[1], sale[2], sale[3]
            b["sales_paid"] = round(paid, 2)
            b["sales_due"] = round(sale[3] - paid, 2)
            added = c.execute("SELECT COALESCE(SUM(added), 0), COALESCE(SUM(deaths), 0) FROM farm_daily_flock "
                              "WHERE batch_id = ?", (b["id"],)).fetchone()
            b["added"], b["deaths"] = added[0], added[1]
            b["mortality_pct"] = round(added[1] * 100.0 / b["start_count"], 2) if b["start_count"] else 0.0
            b["losses"] = b["start_count"] + b["added"] - b["birds_sold"] - b["live_count"]
            out.append(b)
    return out


def get_batch(batch_id):
    return next((b for b in get_batches() if b["id"] == batch_id), None)


# --------------------------------------------------------------------------- #
# Daily Flock & Weight ledger
# --------------------------------------------------------------------------- #
def _renumber_days(c, batch_id, old_placed, new_placed):
    """Placement Date changed: every Day # that followed the old date (Date − Placement + 1) follows the new one.
    Day numbers typed by hand (different from the old automatic number) are kept."""
    for table, col in (("farm_daily_flock", "entry_date"), ("farm_bird_sales", "sale_date")):
        for r in c.execute(f"SELECT id, {col} AS d, day_no FROM {table} WHERE batch_id = ?", (batch_id,)).fetchall():
            if r["day_no"] == suggested_day(old_placed, r["d"]):
                c.execute(f"UPDATE {table} SET day_no = ? WHERE id = ?", (suggested_day(new_placed, r["d"]),
                                                                          r["id"]))


def _recompute(c, batch_id, changed_date=None, context="line"):
    """Re-run the running chick balance of the whole batch in date order (an older page typed in later slots in
    correctly). Count Corrections set the balance to the recount. Raises — naming the exact date — if any line
    would go below zero (also a LATER date pushed negative by a back-dated line)."""
    b = c.execute("SELECT start_count, batch_code FROM farm_batches WHERE id = ?", (batch_id,)).fetchone()
    for r in _timeline(c, batch_id):
        if r["closing_balance"] < 0:
            what = (f"the deaths / removals, or the bird sale of {r['sold']:,} bird(s) on that date" if r["sold"]
                    else "the deaths / removals")
            if context == "batch":
                lead = "With this Starting Chick Count / Placement Date, "
            elif changed_date and r["entry_date"] > changed_date:
                lead = (f"This change on {changed_date} would push a LATER date negative — ")
            else:
                lead = ""
            raise ValidationError(f"{lead}{b['batch_code']} · {r['entry_date']} (Day {r['day_no']}): the live bird "
                                  f"balance would be {r['closing_balance']:,} — it can't go below 0. Check "
                                  f"{what}" + (", or a paper line that was skipped before that date."
                                               if lead else "."), "birds" if r["entry_type"] == "SALE" else "deaths")
        if r["entry_type"] != "SALE":
            c.execute("""UPDATE farm_daily_flock SET prev_balance = ?, closing_balance = ?, adjustment = ?, sold = ?
                         WHERE id = ?""", (r["prev_balance"], r["closing_balance"], r["adjustment"], r["sold"],
                                           r["id"]))


def _timeline(c, batch_id, include_sale_ids=None):
    """The live-bird book of a batch in date order: daily lines, count corrections and bird sales.
    Birds sold on a date are shown on (and taken off) that date's last daily line; when that date has no daily line
    (or ends with a count correction) the sale gets its own line (entry_type 'SALE', id 'S<sale id>')."""
    b = c.execute("SELECT start_count FROM farm_batches WHERE id = ?", (batch_id,)).fetchone()
    if not b:
        return []
    lines = [dict(r) for r in c.execute("SELECT * FROM farm_daily_flock WHERE batch_id = ? ORDER BY entry_date, id",
                                        (batch_id,)).fetchall()]
    sales = [dict(r) for r in c.execute("SELECT * FROM farm_bird_sales WHERE batch_id = ? ORDER BY sale_date, id",
                                        (batch_id,)).fetchall()]
    by_date = {}
    for r in lines:
        by_date.setdefault(r["entry_date"], {"lines": [], "sales": []})["lines"].append(r)
    for s in sales:
        by_date.setdefault(s["sale_date"], {"lines": [], "sales": []})["sales"].append(s)
    bal = b["start_count"]
    out = []
    for d in sorted(by_date):
        ls, ss = by_date[d]["lines"], by_date[d]["sales"]
        sold = sum(s["birds"] for s in ss)
        attach = ls[-1] if ls and ls[-1]["entry_type"] == "DAILY" and ss else None
        for r in ls:
            prev = bal
            r["sold"] = sold if r is attach else 0
            r["sale_refs"] = ", ".join(f"{s['sale_no']} {s['buyer']}".strip() for s in ss) if r is attach else ""
            if r["entry_type"] == "ADJUST":
                r["adjustment"] = r["counted"] - prev
                close = r["counted"]
            else:
                r["adjustment"] = 0
                close = prev + r["added"] - r["deaths"] - r["removals"] - r["sold"]
            r["prev_balance"], r["closing_balance"] = prev, close
            bal = close
            out.append(r)
        if ss and attach is None:
            prev = bal
            bal = prev - sold
            out.append({"id": f"S{ss[0]['id']}", "entry_type": "SALE", "entry_date": d, "day_no": ss[0]["day_no"],
                        "avg_weight_g": None, "weight_unit": "g", "added": 0, "deaths": 0, "removals": 0,
                        "sold": sold, "adjustment": 0, "prev_balance": prev, "closing_balance": bal,
                        "notes": "", "sale_refs": ", ".join(f"{s['sale_no']} {s['buyer']}".strip() for s in ss),
                        "sale_ids": [s["id"] for s in ss]})
    return out


def balance_on(batch_id, on_date, exclude_sale=None):
    """Live birds at the END of on_date (all lines and sales up to that date), optionally ignoring one sale."""
    with _conn() as c:
        b = c.execute("SELECT start_count FROM farm_batches WHERE id = ?", (batch_id,)).fetchone()
        if not b:
            return 0
        if exclude_sale:
            tl = _timeline_without(c, batch_id, exclude_sale)
        else:
            tl = _timeline(c, batch_id)
    rows = [r for r in tl if r["entry_date"] <= on_date]
    return rows[-1]["closing_balance"] if rows else b["start_count"]


def _timeline_without(c, batch_id, sale_id):
    c.execute("SAVEPOINT tl")
    try:
        c.execute("DELETE FROM farm_buyer_payments WHERE sale_id = ?", (sale_id,))
        c.execute("DELETE FROM farm_bird_sales WHERE id = ?", (sale_id,))
        return _timeline(c, batch_id)
    finally:
        c.execute("ROLLBACK TO tl")
        c.execute("RELEASE tl")


def sold_on(batch_id, on_date):
    with _conn() as c:
        return c.execute("SELECT COALESCE(SUM(birds), 0) FROM farm_bird_sales WHERE batch_id = ? AND sale_date = ?",
                         (batch_id, on_date)).fetchone()[0]


def previous_balance(batch_id, entry_date, exclude_id=None):
    """Chick balance just before a new / edited line on `entry_date` (a new line goes after the lines already
    on that date, like the next line in the book)."""
    with _conn() as c:
        b = c.execute("SELECT start_count FROM farm_batches WHERE id = ?", (batch_id,)).fetchone()
        if not b:
            return 0
        if exclude_id:
            me = c.execute("SELECT entry_date, id FROM farm_daily_flock WHERE id = ?", (exclude_id,)).fetchone()
        else:
            me = None
        tl = _timeline(c, batch_id)
    # everything before that date, then that date's lines before this one (sales of the date come after)
    bal = b["start_count"]
    for r in tl:
        if r["entry_date"] < entry_date:
            bal = r["closing_balance"]
        elif r["entry_date"] == entry_date and r["entry_type"] != "SALE" and r["id"] != exclude_id:
            if me and me["entry_date"] == entry_date and r["id"] > exclude_id:
                continue
            bal = r["closing_balance"] + r.get("sold", 0)          # this line's own sales move to the new line
    return bal


def duplicates(batch_id, entry_date, exclude_id=None):
    """Daily lines already saved for this batch on this date (Count Corrections don't count)."""
    with _conn() as c:
        return [dict(r) for r in c.execute(
            """SELECT id, day_no, closing_balance FROM farm_daily_flock WHERE batch_id = ? AND entry_date = ?
               AND entry_type = 'DAILY' AND id != ?""", (batch_id, entry_date, exclude_id or 0)).fetchall()]


def _batch_row(c, batch_id):
    """Booster stock and farm costs may be dated before placement (chicks / feed bought in advance)."""
    b = c.execute("SELECT batch_code, placement_date FROM farm_batches WHERE id = ?", (batch_id or 0,)).fetchone()
    if not b:
        raise ValidationError("Choose a batch first.", "batch")
    return b


def _check_entry_date(c, batch_id, entry_date):
    b = c.execute("SELECT batch_code, placement_date FROM farm_batches WHERE id = ?", (batch_id,)).fetchone()
    if not b:
        raise ValidationError("Choose a batch first.", "batch")
    if entry_date < b["placement_date"]:
        raise ValidationError(f"{entry_date} is before {b['batch_code']} was placed ({b['placement_date']}).", "date")
    return b


def save_daily(entry_id, batch_id, entry_date, day_no, weight, unit="g", sample_size="", sample_notes="",
               added=0, deaths=0, removals=0, notes=""):
    """Save (entry_id None) or edit one daily ledger line."""
    day = _day(entry_date, "Date", "date")
    if unit not in ("g", "kg"):
        raise ValidationError("Choose the weight unit: g or kg.", "weight")
    g = weight_to_g(weight, unit)
    dn = _int(day_no, "Batch Day Number", "day_no", default=None, minimum=0)
    ss = _int(sample_size, "Sample Size", "sample", default=None, minimum=1)
    a = _int(added, "Chicks Added", "added")
    d = _int(deaths, "Daily Deaths", "deaths")
    o = _int(removals, "Other Removals", "removals")
    with _conn() as c:
        b = _check_entry_date(c, batch_id, day)
        if dn is None:
            dn = suggested_day(c.execute("SELECT placement_date FROM farm_batches WHERE id = ?",
                                         (batch_id,)).fetchone()[0], day)
        vals = (day, dn, g, unit, ss, (sample_notes or "").strip(), a, d, o, (notes or "").strip())
        if entry_id:
            old = c.execute("SELECT * FROM farm_daily_flock WHERE id = ? AND batch_id = ?",
                            (entry_id, batch_id)).fetchone()
            if not old or old["entry_type"] != "DAILY":
                raise ValidationError("That ledger line no longer exists.")
            c.execute("""UPDATE farm_daily_flock SET entry_date = ?, day_no = ?, avg_weight_g = ?, weight_unit = ?,
                             sample_size = ?, sample_notes = ?, added = ?, deaths = ?, removals = ?, notes = ?,
                             updated_at = datetime('now','localtime') WHERE id = ?""", vals + (entry_id,))
            rid = entry_id
            _audit(c, batch_id, "Daily line edited",
                   f"{b['batch_code']} {old['entry_date']} Day {old['day_no']} → {day} Day {dn}: "
                   f"+{old['added']}/−{old['deaths']}/−{old['removals']} → +{a}/−{d}/−{o}, weight "
                   f"{fmt_weight(old['avg_weight_g'], old['weight_unit'])} → {fmt_weight(g, unit)}")
        else:
            rid = c.execute("""INSERT INTO farm_daily_flock (entry_date, day_no, avg_weight_g, weight_unit, sample_size,
                                   sample_notes, added, deaths, removals, notes, batch_id, entry_type)
                               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'DAILY')""", vals + (batch_id,)).lastrowid
            _audit(c, batch_id, "Daily line added", f"{b['batch_code']} {day} Day {dn}: +{a} / −{d} deaths / −{o} "
                                                    f"other, weight {fmt_weight(g, unit)}")
        _recompute(c, batch_id, day)
        r = c.execute("SELECT prev_balance, closing_balance FROM farm_daily_flock WHERE id = ?", (rid,)).fetchone()
    return {"id": rid, "day_no": dn, "prev": r["prev_balance"], "closing": r["closing_balance"]}


def save_adjustment(entry_id, batch_id, entry_date, day_no, counted, reason, notes=""):
    """Count Correction / Adjustment: a physical recount sets the chick balance on that date. Reason required."""
    day = _day(entry_date, "Date", "date")
    n = _int(counted, "Physical Recount", "counted", default=None, minimum=0)
    if n is None:
        raise ValidationError("Enter the physical recount (birds actually counted).", "counted")
    reason = (reason or "").strip()
    if len(reason) < 3:
        raise ValidationError("A Reason is required for a count correction (e.g. 'Physical recount after "
                              "vaccination').", "reason")
    dn = _int(day_no, "Batch Day Number", "day_no", default=None, minimum=0)
    with _conn() as c:
        b = _check_entry_date(c, batch_id, day)
        if dn is None:
            dn = suggested_day(c.execute("SELECT placement_date FROM farm_batches WHERE id = ?",
                                         (batch_id,)).fetchone()[0], day)
        if entry_id:
            old = c.execute("SELECT * FROM farm_daily_flock WHERE id = ? AND batch_id = ?",
                            (entry_id, batch_id)).fetchone()
            if not old or old["entry_type"] != "ADJUST":
                raise ValidationError("That count correction no longer exists.")
            c.execute("""UPDATE farm_daily_flock SET entry_date = ?, day_no = ?, counted = ?, reason = ?, notes = ?,
                             updated_at = datetime('now','localtime') WHERE id = ?""",
                      (day, dn, n, reason, (notes or "").strip(), entry_id))
            rid = entry_id
            _audit(c, batch_id, "Count correction edited",
                   f"{b['batch_code']} {old['entry_date']} recount {old['counted']:,} → {day} recount {n:,} — {reason}")
        else:
            rid = c.execute("""INSERT INTO farm_daily_flock (batch_id, entry_date, day_no, entry_type, counted, reason,
                                   notes) VALUES (?, ?, ?, 'ADJUST', ?, ?, ?)""",
                            (batch_id, day, dn, n, reason, (notes or "").strip())).lastrowid
        _recompute(c, batch_id, day)
        r = c.execute("SELECT prev_balance, closing_balance, adjustment FROM farm_daily_flock WHERE id = ?",
                      (rid,)).fetchone()
        if not entry_id:
            _audit(c, batch_id, "Count correction",
                   f"{b['batch_code']} {day} Day {dn}: book {r['prev_balance']:,} → recount {n:,} "
                   f"({r['adjustment']:+,}) — {reason}")
    return {"id": rid, "prev": r["prev_balance"], "closing": r["closing_balance"], "adjustment": r["adjustment"]}


def delete_entry(entry_id):
    with _conn() as c:
        r = c.execute("""SELECT f.*, b.batch_code FROM farm_daily_flock f JOIN farm_batches b ON b.id = f.batch_id
                         WHERE f.id = ?""", (entry_id,)).fetchone()
        if not r:
            return
        c.execute("DELETE FROM farm_daily_flock WHERE id = ?", (entry_id,))
        _recompute(c, r["batch_id"], r["entry_date"])   # raises (and rolls back) if a later line would go negative
        what = (f"count correction (recount {r['counted']:,}) — {r['reason']}" if r["entry_type"] == "ADJUST" else
                f"+{r['added']} / −{r['deaths']} / −{r['removals']}")
        _audit(c, r["batch_id"], "Ledger line deleted", f"{r['batch_code']} {r['entry_date']} Day {r['day_no']}: {what}")


def get_ledger(batch_id):
    with _conn() as c:
        rows = _timeline(c, batch_id)
    for r in rows:
        r["weight_text"] = fmt_weight(r["avg_weight_g"], r["weight_unit"]) if r["avg_weight_g"] else ""
        if r["entry_type"] == "SALE":
            r["notes_text"] = f"BIRD SALE: {r['sale_refs']}"
            continue
        if r["entry_type"] == "ADJUST":
            r["notes_text"] = (f"COUNT CORRECTION: recount {r['counted']:,} ({r['adjustment']:+,}) — {r['reason']}"
                               + (f" · {r['notes']}" if r["notes"] else ""))
        else:
            extra = []
            if r["sample_size"]:
                extra.append(f"sample {r['sample_size']}")
            if r["sample_notes"]:
                extra.append(r["sample_notes"])
            if r["sold"]:
                extra.append(f"incl. bird sale {r['sale_refs']}")
            r["notes_text"] = " · ".join([r["notes"]] * bool(r["notes"]) + extra)
    return rows


def get_audit(batch_id=None, limit=300):
    sql = "SELECT * FROM farm_audit"
    p = []
    if batch_id:
        sql += " WHERE batch_id = ?"
        p.append(batch_id)
    with _conn() as c:
        return [dict(r) for r in c.execute(sql + " ORDER BY id DESC LIMIT ?", p + [limit]).fetchall()]



# --------------------------------------------------------------------------- #
# Fractions (paper books write 1/2, 2 1/2, 3 1/4 ...)
# --------------------------------------------------------------------------- #
_FRACTION_DENOMS = (2, 3, 4, 8)


def parse_qty(value, label="Amount", field=None, allow_blank=True):
    """'2.5' / '2 1/2' / '2-1/2' / '1/2' / '½' → 2.5.  Blank → 0 (or None when allow_blank is 'none')."""
    s = str(value if value is not None else "").replace(",", "").strip()
    for ch, rep in (("½", " 1/2"), ("¼", " 1/4"), ("¾", " 3/4"), ("⅓", " 1/3"), ("⅔", " 2/3")):
        s = s.replace(ch, rep)
    s = " ".join(s.replace("-", " ").split())
    if s == "":
        if allow_blank == "none":
            return None
        if allow_blank:
            return 0.0
        raise ValidationError(f"Enter the {label}.", field)
    try:
        parts = s.split(" ")
        if len(parts) > 2:
            raise ValueError
        total = 0.0
        for i, p in enumerate(parts):
            if "/" in p:
                n, d = p.split("/")
                if not n.isdigit() or not d.isdigit() or int(d) == 0:
                    raise ValueError
                total += int(n) / int(d)
            else:
                if i == 1:                     # "2 3" makes no sense
                    raise ValueError
                total += float(p)
        if len(parts) == 2 and "/" not in parts[1]:
            raise ValueError
    except ValueError:
        raise ValidationError(f"{label} must be a number like 2.5 or a fraction like 2 1/2.", field)
    if total < 0:
        raise ValidationError(f"{label} can't be negative.", field)
    return round(total, 6)


def fmt_qty(v, blank_zero=False):
    """2.5 → '2 1/2', 0.25 → '1/4', 3 → '3', 1.37 → '1.37'."""
    if v is None:
        return ""
    if blank_zero and abs(v) < 1e-9:
        return ""
    neg = v < 0
    a = abs(v)
    whole = int(a + 1e-9)
    frac = a - whole
    if frac < 1e-6:
        txt = f"{whole:,}"
    else:
        txt = None
        for d in _FRACTION_DENOMS:
            n = round(frac * d)
            if 0 < n < d and abs(frac - n / d) < 1e-6:
                from math import gcd
                g = gcd(n, d)
                txt = (f"{whole:,} " if whole else "") + f"{n // g}/{d // g}"
                break
        if txt is None:
            txt = f"{a:,.3f}".rstrip("0").rstrip(".")
    return ("−" if neg else "") + txt


# --------------------------------------------------------------------------- #
# Booster Stock & Usage ledger
# --------------------------------------------------------------------------- #
def _booster_recompute(c, batch_id, name, changed_date=None):
    bal = 0.0
    rows = c.execute("""SELECT * FROM farm_booster_ledger WHERE batch_id = ? AND booster_name = ?
                        ORDER BY entry_date, id""", (batch_id, name)).fetchall()
    for r in rows:
        prev = bal
        bal = round(prev + r["received"] - r["used"] - r["wasted"], 6)
        if bal < -1e-9:
            later = changed_date and r["entry_date"] > changed_date
            raise ValidationError((f"This change on {changed_date} would push a LATER date negative — " if later else "")
                                  + f"{r['booster_name']} · {r['entry_date']}: the remaining balance would be "
                                  f"{fmt_qty(bal)} {r['unit']} — stock can't go below 0. Record the stock received "
                                  "first or reduce the amount used / wasted"
                                  + (", or check for a paper line skipped before that date." if later else "."),
                                  "used")
        c.execute("UPDATE farm_booster_ledger SET prev_balance = ?, balance = ? WHERE id = ?", (prev, bal, r["id"]))


def booster_names(batch_id=None):
    """[(name, unit)] already used (this batch first, then any batch)."""
    with _conn() as c:
        rows = c.execute("""SELECT booster_name, unit, MAX(batch_id = ?) AS mine, MAX(entry_date) AS last
                            FROM farm_booster_ledger GROUP BY booster_name COLLATE NOCASE
                            ORDER BY mine DESC, last DESC""", (batch_id or 0,)).fetchall()
    return [(r["booster_name"], r["unit"]) for r in rows]


def booster_prev_balance(batch_id, name, entry_date, exclude_id=None):
    name = (name or "").strip()
    if not batch_id or not name:
        return 0.0, None
    with _conn() as c:
        unit = c.execute("SELECT unit FROM farm_booster_ledger WHERE batch_id = ? AND booster_name = ? AND id != ? "
                         "LIMIT 1", (batch_id, name, exclude_id or 0)).fetchone()
        me = c.execute("SELECT entry_date FROM farm_booster_ledger WHERE id = ?", (exclude_id or 0,)).fetchone()
        if me and me["entry_date"] == entry_date:
            r = c.execute("""SELECT balance FROM farm_booster_ledger WHERE batch_id = ? AND booster_name = ? AND
                             (entry_date < ? OR (entry_date = ? AND id < ?)) ORDER BY entry_date DESC, id DESC
                             LIMIT 1""", (batch_id, name, entry_date, entry_date, exclude_id)).fetchone()
        else:
            r = c.execute("""SELECT balance FROM farm_booster_ledger WHERE batch_id = ? AND booster_name = ? AND
                             entry_date <= ? AND id != ? ORDER BY entry_date DESC, id DESC LIMIT 1""",
                          (batch_id, name, entry_date, exclude_id or 0)).fetchone()
    return (r["balance"] if r else 0.0), (unit["unit"] if unit else None)


def save_booster(entry_id, batch_id, entry_date, name, unit, received=0, used=0, wasted=0, notes=""):
    day = _day(entry_date, "Date", "date")
    name = " ".join((name or "").split())
    if not name:
        raise ValidationError("Enter the Booster Name / Type (e.g. Booster, Vaccine, Electrolyte).", "name")
    if len(name) > 60:
        raise ValidationError("Booster Name is too long (60 characters max).", "name")
    unit = (unit or "").strip()
    if not unit:
        raise ValidationError("Choose the Unit of Measure (ml, g, L, packets, doses ...).", "unit")
    rec = parse_qty(received, "Stock Received", "received")
    use = parse_qty(used, "Amount Used", "used")
    was = parse_qty(wasted, "Amount Wasted", "wasted")
    if rec == 0 and use == 0 and was == 0:
        raise ValidationError("Enter the Stock Received, the Amount Used or the Amount Wasted.", "received")
    with _conn() as c:
        b = _batch_row(c, batch_id)
        t = c.execute("SELECT * FROM farm_booster_types WHERE booster_name = ? COLLATE NOCASE", (name,)).fetchone()
        if not t:
            raise ValidationError(f"'{name}' is not in the Booster Name / Type Registry — add it with '+ Add New' "
                                  "(or Farm Settings › Booster Name / Type Registry).", "name")
        if not t["is_active"]:
            was = c.execute("SELECT booster_type_id FROM farm_booster_ledger WHERE id = ?",
                            (entry_id or 0,)).fetchone()
            if not was or was[0] != t["id"]:
                raise ValidationError(f"'{t['booster_name']}' is deactivated in the Booster Name / Type Registry. "
                                      "Activate it again in Farm Settings to use it.", "name")
        name = t["booster_name"]
        other = c.execute("""SELECT booster_name, unit FROM farm_booster_ledger WHERE batch_id = ? AND booster_name = ?
                             AND id != ? LIMIT 1""", (batch_id, name, entry_id or 0)).fetchone()
        if other:
            name = other["booster_name"]               # keep one spelling per booster
            if other["unit"].lower() != unit.lower():
                raise ValidationError(f"{name} in {b['batch_code']} is tracked in '{other['unit']}'. Use the same "
                                      "unit (convert the amount), or record it under a different booster name.",
                                      "unit")
            unit = other["unit"]
        old = None
        if entry_id:
            old = c.execute("SELECT * FROM farm_booster_ledger WHERE id = ? AND batch_id = ?",
                            (entry_id, batch_id)).fetchone()
            if not old:
                raise ValidationError("That booster line no longer exists.")
            c.execute("""UPDATE farm_booster_ledger SET entry_date = ?, booster_name = ?, unit = ?, received = ?,
                             used = ?, wasted = ?, notes = ?, booster_type_id = ?,
                             updated_at = datetime('now','localtime') WHERE id = ?""",
                      (day, name, unit, rec, use, was, (notes or "").strip(), t["id"], entry_id))
            rid = entry_id
        else:
            rid = c.execute("""INSERT INTO farm_booster_ledger (batch_id, entry_date, booster_name, unit, received,
                                   used, wasted, notes, booster_type_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                            (batch_id, day, name, unit, rec, use, was, (notes or "").strip(), t["id"])).lastrowid
        _booster_recompute(c, batch_id, name, day)
        if old and old["booster_name"].lower() != name.lower():
            _booster_recompute(c, batch_id, old["booster_name"])
        r = c.execute("SELECT prev_balance, balance FROM farm_booster_ledger WHERE id = ?", (rid,)).fetchone()
        _audit(c, batch_id, "Booster line edited" if old else "Booster line added",
               f"{b['batch_code']} {day} {name}: +{fmt_qty(rec)} / used {fmt_qty(use)} / wasted {fmt_qty(was)} "
               f"{unit} → remaining {fmt_qty(r['balance'])}")
    return {"id": rid, "prev": r["prev_balance"], "balance": r["balance"], "unit": unit}


def delete_booster(entry_id):
    with _conn() as c:
        r = c.execute("""SELECT f.*, b.batch_code FROM farm_booster_ledger f JOIN farm_batches b ON b.id = f.batch_id
                         WHERE f.id = ?""", (entry_id,)).fetchone()
        if not r:
            return
        c.execute("DELETE FROM farm_booster_ledger WHERE id = ?", (entry_id,))
        _booster_recompute(c, r["batch_id"], r["booster_name"], r["entry_date"])
        _audit(c, r["batch_id"], "Booster line deleted",
               f"{r['batch_code']} {r['entry_date']} {r['booster_name']}: +{fmt_qty(r['received'])} / used "
               f"{fmt_qty(r['used'])} / wasted {fmt_qty(r['wasted'])} {r['unit']}")


def get_booster_ledger(batch_id=None, name=None, date_from=None, date_to=None):
    sql = """SELECT f.*, b.batch_code FROM farm_booster_ledger f JOIN farm_batches b ON b.id = f.batch_id WHERE 1=1"""
    p = []
    for cond, val in (("f.batch_id = ?", batch_id), ("f.booster_name = ?", name), ("f.entry_date >= ?", date_from),
                      ("f.entry_date <= ?", date_to)):
        if val:
            sql += " AND " + cond
            p.append(val)
    with _conn() as c:
        return [dict(r) for r in c.execute(sql + " ORDER BY b.batch_code, f.booster_name COLLATE NOCASE, "
                                                 "f.entry_date, f.id", p).fetchall()]


def booster_stock(batch_id=None, date_to=None):
    """Per batch + booster: totals and remaining balance (as at date_to)."""
    rows = get_booster_ledger(batch_id, date_to=date_to)
    out = {}
    for r in rows:
        k = (r["batch_id"], r["booster_name"].lower())
        s = out.setdefault(k, {"batch_id": r["batch_id"], "batch_code": r["batch_code"], "name": r["booster_name"],
                               "unit": r["unit"], "received": 0.0, "used": 0.0, "wasted": 0.0, "balance": 0.0,
                               "last": None, "lines": 0})
        s["received"] += r["received"]
        s["used"] += r["used"]
        s["wasted"] += r["wasted"]
        s["balance"] = r["balance"]
        s["last"] = r["entry_date"]
        s["lines"] += 1
    return sorted(out.values(), key=lambda s: (s["batch_code"], s["name"].lower()))


def dosage_requirement(live_count, rate, basis):
    """Reference only: rate (from the user's own label / vet instructions) × birds ÷ basis."""
    per = 1000 if basis == 1000 else 1
    return live_count * rate / per


# --------------------------------------------------------------------------- #
# Farm categories
# --------------------------------------------------------------------------- #
def get_categories(include_hidden=False):
    with _conn() as c:
        rows = c.execute("""SELECT c.*, (SELECT COUNT(*) FROM farm_ledger l WHERE l.category_id = c.id) AS uses
                            FROM farm_categories c""" + ("" if include_hidden else " WHERE c.active = 1") +
                         " ORDER BY c.sort_order, c.name").fetchall()
    return [dict(r) for r in rows]


def save_category(cat_id, name, kind, active=True):
    name = " ".join((name or "").split())
    if not name:
        raise ValidationError("Enter the category name.", "name")
    if len(name) > 50:
        raise ValidationError("Category name is too long (50 characters max).", "name")
    if kind not in CATEGORY_KINDS:
        raise ValidationError("Type must be Expense, Receipt or Both.", "kind")
    with _conn() as c:
        if c.execute("SELECT 1 FROM farm_categories WHERE name = ? AND id != ?", (name, cat_id or 0)).fetchone():
            raise ValidationError(f"Category '{name}' already exists.", "name")
        if cat_id:
            old = c.execute("SELECT * FROM farm_categories WHERE id = ?", (cat_id,)).fetchone()
            c.execute("UPDATE farm_categories SET name = ?, kind = ?, active = ? WHERE id = ?",
                      (name, kind, 1 if active else 0, cat_id))
            _audit(c, None, "Category edited", f"{old['name']} ({old['kind']}) → {name} ({kind})"
                                               + ("" if active else " · hidden"))
            return cat_id
        n = c.execute("SELECT COALESCE(MAX(sort_order), 0) + 10 FROM farm_categories").fetchone()[0]
        rid = c.execute("INSERT INTO farm_categories (name, kind, sort_order) VALUES (?, ?, ?)",
                        (name, kind, n)).lastrowid
        _audit(c, None, "Category added", f"{name} ({kind})")
        return rid


def delete_category(cat_id):
    with _conn() as c:
        r = c.execute("SELECT name FROM farm_categories WHERE id = ?", (cat_id,)).fetchone()
        if not r:
            return
        n = c.execute("SELECT COUNT(*) FROM farm_ledger WHERE category_id = ?", (cat_id,)).fetchone()[0]
        if n:
            raise ValidationError(f"'{r['name']}' is used by {n} ledger entr(ies) — hide it instead.")
        c.execute("DELETE FROM farm_categories WHERE id = ?", (cat_id,))
        _audit(c, None, "Category deleted", r["name"])


# --------------------------------------------------------------------------- #
# Farm Costs & Internal Running Balance
# --------------------------------------------------------------------------- #
def get_opening_balance():
    with _conn() as c:
        r = c.execute("SELECT value FROM farm_settings WHERE key = 'opening_balance'").fetchone()
    try:
        return float(r["value"]) if r else 0.0
    except ValueError:
        return 0.0


def set_opening_balance(value):
    s = str(value or "").replace(",", "").strip()
    try:
        v = round(float(s), 2) if s else 0.0
    except ValueError:
        raise ValidationError("Farm Opening Balance must be an amount (it may be negative).", "opening")
    with _conn() as c:
        old = c.execute("SELECT value FROM farm_settings WHERE key = 'opening_balance'").fetchone()
        c.execute("INSERT OR REPLACE INTO farm_settings (key, value) VALUES ('opening_balance', ?)", (str(v),))
        _audit(c, None, "Opening balance set", f"Rs. {float(old['value']) if old else 0:,.2f} → Rs. {v:,.2f}")
    return v


def _money(value, label, field):
    s = str(value or "").replace(",", "").strip()
    if not s:
        return 0.0
    try:
        v = round(float(s), 2)
    except ValueError:
        raise ValidationError(f"{label} must be an amount.", field)
    if v < 0:
        raise ValidationError(f"{label} can't be negative.", field)
    return v


def save_ledger(entry_id, entry_date, scope, batch_id, category_id, description="", qty="", unit_price="",
                outflow="", inflow="", payment_note=""):
    day = _day(entry_date, "Date", "date")
    if scope not in ("BATCH", "FARM"):
        raise ValidationError("Choose the Scope: Specific Batch or Farm Overall.", "scope")
    q = parse_qty(qty, "Quantity", "qty", allow_blank="none")
    up = _money(unit_price, "Unit Price", "price") if str(unit_price or "").strip() else None
    out = _money(outflow, "Expense / Outflow", "outflow")
    inn = _money(inflow, "Receipt / Inflow", "inflow")
    if out and inn:
        raise ValidationError("Enter either an Expense or a Receipt on one line, not both.", "outflow")
    if not out and not inn:
        raise ValidationError("Enter the Expense / Outflow or the Receipt / Inflow amount (Rs.).", "outflow")
    desc = (description or "").strip()
    with _conn() as c:
        cat = c.execute("SELECT * FROM farm_categories WHERE id = ?", (category_id or 0,)).fetchone()
        if not cat:
            raise ValidationError("Choose a Category.", "category")
        bcode = "Farm Overall"
        if scope == "BATCH":
            if not batch_id:
                raise ValidationError("Choose the batch (or switch the Scope to Farm Overall).", "batch")
            b = _batch_row(c, batch_id)
            bcode = b["batch_code"]
        else:
            batch_id = None
        vals = (day, scope, batch_id, category_id, desc, q, up, out, inn, (payment_note or "").strip())
        if entry_id:
            old = c.execute("SELECT * FROM farm_ledger WHERE id = ?", (entry_id,)).fetchone()
            if not old:
                raise ValidationError("That ledger entry no longer exists.")
            _not_sale_receipt(c, old)
            c.execute("""UPDATE farm_ledger SET entry_date = ?, scope = ?, batch_id = ?, category_id = ?,
                             description = ?, qty = ?, unit_price = ?, outflow = ?, inflow = ?, payment_note = ?,
                             updated_at = datetime('now','localtime') WHERE id = ?""", vals + (entry_id,))
            _audit(c, batch_id or old["batch_id"], "Farm ledger edited",
                   f"{day} {bcode} · {cat['name']} · {desc}: was out {old['outflow']:,.2f} / in {old['inflow']:,.2f}"
                   f" → out {out:,.2f} / in {inn:,.2f}")
            return entry_id
        rid = c.execute("""INSERT INTO farm_ledger (entry_date, scope, batch_id, category_id, description, qty,
                               unit_price, outflow, inflow, payment_note) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        vals).lastrowid
        _audit(c, batch_id, "Farm ledger entry", f"{day} {bcode} · {cat['name']} · {desc}: "
                                                 + (f"expense Rs. {out:,.2f}" if out else f"receipt Rs. {inn:,.2f}"))
        return rid


def _not_sale_receipt(c, row):
    if row["source"] == "WORKER_PAY":
        p = c.execute("SELECT pay_no FROM farm_batch_payments WHERE id = ?", (row["source_id"],)).fetchone()
        raise ValidationError(f"This Labor expense comes from the Batch Worker Pay Sheet{' ' + p[0] if p else ''} — "
                              "change or cancel it in Worker Pay Sheets so the pay sheet and the costs stay equal.")
    if row["source"] == "BIRD_SALE":
        p = c.execute("""SELECT s.sale_no FROM farm_buyer_payments p JOIN farm_bird_sales s ON s.id = p.sale_id
                         WHERE p.id = ?""", (row["source_id"],)).fetchone()
        raise ValidationError(f"This receipt comes from Bird Sales{' ' + p[0] if p else ''} — change or delete it in "
                              "Bird Sales / Harvests (sale or buyer payment), so the buyer's balance stays right.")


def delete_ledger(entry_id):
    with _conn() as c:
        r = c.execute("""SELECT l.*, c.name AS category FROM farm_ledger l JOIN farm_categories c
                         ON c.id = l.category_id WHERE l.id = ?""", (entry_id,)).fetchone()
        if not r:
            return
        _not_sale_receipt(c, r)
        c.execute("DELETE FROM farm_ledger WHERE id = ?", (entry_id,))
        _audit(c, r["batch_id"], "Farm ledger deleted",
               f"{r['entry_date']} · {r['category']} · {r['description']}: out {r['outflow']:,.2f} / "
               f"in {r['inflow']:,.2f}")


def get_ledger_entries(batch_filter=None, date_from=None, date_to=None):
    """All farm ledger rows in date order with running balances:
       farm_balance  = Opening + all receipts − all expenses so far (every scope)
       batch_balance = that batch's receipts − expenses so far (batch rows only)
    batch_filter: None (all) · 'FARM' (farm-overall rows) · a batch id. Returns (rows, opening_for_view)."""
    opening = get_opening_balance()
    with _conn() as c:
        rows = [dict(r) for r in c.execute(
            """SELECT l.*, c.name AS category, c.kind AS category_kind, b.batch_code
               FROM farm_ledger l JOIN farm_categories c ON c.id = l.category_id
               LEFT JOIN farm_batches b ON b.id = l.batch_id ORDER BY l.entry_date, l.id""").fetchall()]
    farm = opening
    per_batch = {}
    for r in rows:
        farm = round(farm + r["inflow"] - r["outflow"], 2)
        r["farm_balance"] = farm
        if r["batch_id"]:
            per_batch[r["batch_id"]] = round(per_batch.get(r["batch_id"], 0) + r["inflow"] - r["outflow"], 2)
            r["batch_balance"] = per_batch[r["batch_id"]]
        else:
            r["batch_balance"] = None
        r["scope_text"] = r["batch_code"] if r["batch_id"] else "Farm Overall"
    if batch_filter == "FARM":
        keep = [r for r in rows if not r["batch_id"]]
    elif batch_filter:
        keep = [r for r in rows if r["batch_id"] == batch_filter]
    else:
        keep = rows
    # the balance brought forward into the view (before date_from)
    if batch_filter and batch_filter != "FARM":
        before = [r for r in keep if date_from and r["entry_date"] < date_from]
        brought = before[-1]["batch_balance"] if before else 0.0
    else:
        before = [r for r in rows if date_from and r["entry_date"] < date_from]
        brought = before[-1]["farm_balance"] if before else opening
    keep = [r for r in keep if (not date_from or r["entry_date"] >= date_from) and
            (not date_to or r["entry_date"] <= date_to)]
    return keep, brought


def ledger_balances(batch_id=None):
    opening = get_opening_balance()
    with _conn() as c:
        tot = c.execute("SELECT COALESCE(SUM(inflow), 0), COALESCE(SUM(outflow), 0) FROM farm_ledger").fetchone()
        farm_only = c.execute("SELECT COALESCE(SUM(inflow), 0), COALESCE(SUM(outflow), 0) FROM farm_ledger "
                              "WHERE scope = 'FARM'").fetchone()
        b = c.execute("SELECT COALESCE(SUM(inflow), 0), COALESCE(SUM(outflow), 0) FROM farm_ledger "
                      "WHERE batch_id = ?", (batch_id or 0,)).fetchone()
    return {"opening": opening, "receipts": tot[0], "expenses": tot[1],
            "farm_balance": round(opening + tot[0] - tot[1], 2),
            "overall_only_in": farm_only[0], "overall_only_out": farm_only[1],
            "batch_in": b[0], "batch_out": b[1], "batch_balance": round(b[0] - b[1], 2)}


# --------------------------------------------------------------------------- #
# Bird Sales / Harvests + Farm buyer credit
# --------------------------------------------------------------------------- #
SALES_CATEGORY = "Bird / Farm Sales Receipt"
PAYMENT_MODES = {"CASH": "Cash / Paid in Full", "CREDIT": "Credit (Pay Later)", "PARTIAL": "Partial Payment"}


def _sales_category(c):
    """The farm category bird-sale receipts are posted under (re-created if it was deleted)."""
    r = c.execute("SELECT value FROM farm_settings WHERE key = 'sales_category_id'").fetchone()
    if r and c.execute("SELECT 1 FROM farm_categories WHERE id = ?", (int(r[0] or 0),)).fetchone():
        return int(r[0])
    row = c.execute("SELECT id FROM farm_categories WHERE name = ?", (SALES_CATEGORY,)).fetchone()
    cid = row[0] if row else c.execute("INSERT INTO farm_categories (name, kind, sort_order) VALUES (?, 'Receipt', "
                                       "100)", (SALES_CATEGORY,)).lastrowid
    c.execute("INSERT OR REPLACE INTO farm_settings (key, value) VALUES ('sales_category_id', ?)", (str(cid),))
    return cid


def next_sale_no():
    with _conn() as c:
        return _next_sale_no(c)


def _next_sale_no(c):
    n = 0
    for (no,) in c.execute("SELECT sale_no FROM farm_bird_sales"):
        tail = no.upper().replace("FS-", "")
        if tail.isdigit():
            n = max(n, int(tail))
    return f"FS-{n + 1:03d}"


def _float(value, label, field, required=False, positive=True):
    s = str(value if value is not None else "").replace(",", "").strip()
    if not s:
        if required:
            raise ValidationError(f"Enter the {label}.", field)
        return None
    try:
        v = float(s)
    except ValueError:
        raise ValidationError(f"{label} must be a number.", field)
    if v < 0 or (positive and v == 0):
        raise ValidationError(f"{label} must be more than 0.", field)
    return v


def sale_value(birds, weight_kg, rate_basis, rate):
    """Rate × kg (per kg) or Rate × birds (per bird); None when something is missing."""
    if rate is None:
        return None
    if rate_basis == "BIRD":
        return round(birds * rate, 2) if birds else None
    return round(weight_kg * rate, 2) if weight_kg else None


def _post_receipt(c, pay_id):
    """Create / update the farm_ledger inflow of one buyer payment (same date, same amount, batch-specific)."""
    p = c.execute("""SELECT p.*, s.sale_no, s.buyer, s.birds, s.batch_id FROM farm_buyer_payments p
                     JOIN farm_bird_sales s ON s.id = p.sale_id WHERE p.id = ?""", (pay_id,)).fetchone()
    desc = (f"Bird sale {p['sale_no']} · {p['buyer'] or 'buyer'} · {p['birds']:,} birds"
            + ("" if p["at_sale"] else " · buyer payment"))
    note = " · ".join(x for x in (p["method"], p["notes"]) if x)
    cat = _sales_category(c)
    if p["ledger_id"] and c.execute("SELECT 1 FROM farm_ledger WHERE id = ?", (p["ledger_id"],)).fetchone():
        c.execute("""UPDATE farm_ledger SET entry_date = ?, scope = 'BATCH', batch_id = ?, category_id = ?,
                         description = ?, qty = NULL, unit_price = NULL, outflow = 0, inflow = ?, payment_note = ?,
                         source = 'BIRD_SALE', source_id = ?, updated_at = datetime('now','localtime') WHERE id = ?""",
                  (p["pay_date"], p["batch_id"], cat, desc, p["amount"], note, p["id"], p["ledger_id"]))
    else:
        lid = c.execute("""INSERT INTO farm_ledger (entry_date, scope, batch_id, category_id, description, outflow,
                               inflow, payment_note, source, source_id) VALUES (?, 'BATCH', ?, ?, ?, 0, ?, ?,
                               'BIRD_SALE', ?)""",
                        (p["pay_date"], p["batch_id"], cat, desc, p["amount"], note, p["id"])).lastrowid
        c.execute("UPDATE farm_buyer_payments SET ledger_id = ? WHERE id = ?", (lid, p["id"]))


def _drop_payment(c, pay_id):
    p = c.execute("SELECT ledger_id FROM farm_buyer_payments WHERE id = ?", (pay_id,)).fetchone()
    if p and p["ledger_id"]:
        c.execute("DELETE FROM farm_ledger WHERE id = ?", (p["ledger_id"],))
    c.execute("DELETE FROM farm_buyer_payments WHERE id = ?", (pay_id,))


def save_sale(sale_id, batch_id, sale_date, day_no, buyer, birds, weight_kg="", rate_basis="KG", rate="",
              total_value="", value_manual=False, payment_mode="CASH", paid_now="", notes="", method=""):
    """Save (sale_id None) or edit a bird sale. Returns {id, sale_no, live_after, batch_status, batch_code, due}."""
    day = _day(sale_date, "Sale Date", "date")
    buyer = " ".join((buyer or "").split())
    if not buyer:
        raise ValidationError("Enter the Buyer Name / Reference (e.g. 'Cash Buyer').", "buyer")
    n = _int(birds, "Birds Sold", "birds", default=None, minimum=1)
    if n is None:
        raise ValidationError("Enter the number of Birds Sold.", "birds")
    if rate_basis not in ("KG", "BIRD"):
        raise ValidationError("Choose Rate per kg or Rate per Bird.", "rate")
    kg = _float(weight_kg, "Total Live Weight (kg)", "weight")
    r = _float(rate, "Rate", "rate", positive=False)
    dn = _int(day_no, "Batch Day #", "day_no", default=None, minimum=0)
    auto = sale_value(n, kg, rate_basis, r)
    if value_manual:
        total = _float(total_value, "Total Sale Value (Rs.)", "total", required=True)
    else:
        total = auto
        if total is None:
            need = "the Total Live Weight (kg) and Rate per kg" if rate_basis == "KG" else "the Rate per Bird"
            raise ValidationError(f"Enter {need} — or type the Total Sale Value.", "rate" if kg or rate_basis ==
                                  "BIRD" else "weight")
    total = round(total, 2)
    if total <= 0:
        raise ValidationError("Total Sale Value must be more than 0.", "total")
    if payment_mode not in PAYMENT_MODES:
        raise ValidationError("Choose the Payment Mode.", "mode")
    if payment_mode == "CASH":
        now_paid = total
    elif payment_mode == "CREDIT":
        now_paid = 0.0
    else:
        now_paid = _float(paid_now, "Amount Paid Now (Rs.)", "paid", required=True)
        now_paid = round(now_paid, 2)
        if now_paid >= total:
            raise ValidationError("Amount Paid Now covers the whole sale — choose 'Cash / Paid in Full'.", "paid")
    with _conn() as c:
        b = _check_entry_date(c, batch_id, day)
        if dn is None:
            dn = suggested_day(b["placement_date"], day)
        old = None
        later = 0.0
        if sale_id:
            old = c.execute("SELECT * FROM farm_bird_sales WHERE id = ?", (sale_id,)).fetchone()
            if not old:
                raise ValidationError("That sale no longer exists.")
            later = c.execute("SELECT COALESCE(SUM(amount), 0) FROM farm_buyer_payments WHERE sale_id = ? AND "
                              "at_sale = 0", (sale_id,)).fetchone()[0]
            first_later = c.execute("SELECT MIN(pay_date) FROM farm_buyer_payments WHERE sale_id = ? AND "
                                    "at_sale = 0", (sale_id,)).fetchone()[0]
            if first_later and first_later < day:
                raise ValidationError(f"A buyer payment was already received on {first_later}, so the Sale Date "
                                      "can't be after that.", "date")
        if round(now_paid + later, 2) > total + 0.004:
            raise ValidationError(f"The buyer has already paid Rs. {now_paid + later:,.2f} for this sale, which is "
                                  f"more than the new Total Sale Value (Rs. {total:,.2f}).", "total")
        # birds available on that date (without this sale)
        tl = _timeline_without(c, batch_id, sale_id) if sale_id and old["batch_id"] == batch_id \
            else _timeline(c, batch_id)
        upto = [x for x in tl if x["entry_date"] <= day]
        avail = upto[-1]["closing_balance"] if upto else c.execute(
            "SELECT start_count FROM farm_batches WHERE id = ?", (batch_id,)).fetchone()[0]
        if n > avail:
            raise ValidationError(f"Birds Sold ({n:,}) can't be more than the live count of {b['batch_code']} on "
                                  f"{day} ({avail:,} birds).", "birds")
        vals = (batch_id, day, dn, buyer, n, kg, rate_basis, r, total, 1 if value_manual else 0, payment_mode,
                (notes or "").strip())
        if old:
            c.execute("""UPDATE farm_bird_sales SET batch_id = ?, sale_date = ?, day_no = ?, buyer = ?, birds = ?,
                             weight_kg = ?, rate_basis = ?, rate = ?, total_value = ?, value_manual = ?,
                             payment_mode = ?, notes = ?, updated_at = datetime('now','localtime') WHERE id = ?""",
                      vals + (sale_id,))
            sid, no = sale_id, old["sale_no"]
            c.execute("UPDATE farm_buyer_payments SET pay_date = ? WHERE sale_id = ? AND at_sale = 1", (day, sid))
        else:
            no = _next_sale_no(c)
            sid = c.execute("""INSERT INTO farm_bird_sales (batch_id, sale_date, day_no, buyer, birds, weight_kg,
                                   rate_basis, rate, total_value, value_manual, payment_mode, notes, sale_no)
                               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""", vals + (no,)).lastrowid
        # the payment made at the sale
        at = c.execute("SELECT id FROM farm_buyer_payments WHERE sale_id = ? AND at_sale = 1", (sid,)).fetchone()
        if now_paid > 0:
            if at:
                c.execute("UPDATE farm_buyer_payments SET amount = ?, pay_date = ?, method = ? WHERE id = ?",
                          (now_paid, day, (method or "").strip(), at["id"]))
                pid = at["id"]
            else:
                pid = c.execute("""INSERT INTO farm_buyer_payments (sale_id, pay_date, amount, at_sale, method)
                                   VALUES (?, ?, ?, 1, ?)""", (sid, day, now_paid, (method or "").strip())).lastrowid
            _post_receipt(c, pid)
        elif at:
            _drop_payment(c, at["id"])
        for (pid,) in c.execute("SELECT id FROM farm_buyer_payments WHERE sale_id = ? AND at_sale = 0",
                                (sid,)).fetchall():
            _post_receipt(c, pid)                 # keeps batch / buyer text of later receipts in step
        _recompute(c, batch_id, day)
        if old and old["batch_id"] != batch_id:
            _recompute(c, old["batch_id"])
        tl = _timeline(c, batch_id)
        live = tl[-1]["closing_balance"] if tl else 0
        status = c.execute("SELECT status FROM farm_batches WHERE id = ?", (batch_id,)).fetchone()[0]
        due = round(total - now_paid - later, 2)
        _audit(c, batch_id, "Bird sale edited" if old else "Bird sale",
               f"{no} {b['batch_code']} {day} Day {dn}: {n:,} birds"
               + (f", {kg:,.2f} kg" if kg else "") + f" to {buyer} = Rs. {total:,.2f} "
               f"({PAYMENT_MODES[payment_mode]}, paid now Rs. {now_paid:,.2f}, due Rs. {due:,.2f})")
    return {"id": sid, "sale_no": no, "live_after": live, "batch_status": status, "batch_code": b["batch_code"],
            "due": due}


def delete_sale(sale_id):
    with _conn() as c:
        s = c.execute("""SELECT s.*, b.batch_code FROM farm_bird_sales s JOIN farm_batches b ON b.id = s.batch_id
                         WHERE s.id = ?""", (sale_id,)).fetchone()
        if not s:
            return
        for (pid,) in c.execute("SELECT id FROM farm_buyer_payments WHERE sale_id = ?", (sale_id,)).fetchall():
            _drop_payment(c, pid)
        c.execute("DELETE FROM farm_bird_sales WHERE id = ?", (sale_id,))
        _recompute(c, s["batch_id"], s["sale_date"])
        _audit(c, s["batch_id"], "Bird sale deleted", f"{s['sale_no']} {s['batch_code']} {s['sale_date']}: "
                                                      f"{s['birds']:,} birds to {s['buyer']}, Rs. {s['total_value']:,.2f}")


def add_payment(sale_id, pay_date, amount, method="", notes=""):
    """A later installment from the buyer: reduces the due and is posted to farm_ledger on the date received."""
    day = _day(pay_date, "Payment Date", "date")
    amt = _float(amount, "Amount Received (Rs.)", "amount", required=True)
    amt = round(amt, 2)
    with _conn() as c:
        s = c.execute("""SELECT s.*, b.batch_code FROM farm_bird_sales s JOIN farm_batches b ON b.id = s.batch_id
                         WHERE s.id = ?""", (sale_id,)).fetchone()
        if not s:
            raise ValidationError("Choose a sale with a balance due.")
        if day < s["sale_date"]:
            raise ValidationError(f"The payment date can't be before the sale date ({s['sale_date']}).", "date")
        paid = c.execute("SELECT COALESCE(SUM(amount), 0) FROM farm_buyer_payments WHERE sale_id = ?",
                         (sale_id,)).fetchone()[0]
        due = round(s["total_value"] - paid, 2)
        if due <= 0:
            raise ValidationError(f"{s['sale_no']} is already fully paid.")
        if amt > due + 0.004:
            raise ValidationError(f"Amount Received (Rs. {amt:,.2f}) is more than the balance due "
                                  f"(Rs. {due:,.2f}).", "amount")
        pid = c.execute("""INSERT INTO farm_buyer_payments (sale_id, pay_date, amount, at_sale, method, notes)
                           VALUES (?, ?, ?, 0, ?, ?)""", (sale_id, day, amt, (method or "").strip(),
                                                          (notes or "").strip())).lastrowid
        _post_receipt(c, pid)
        _audit(c, s["batch_id"], "Buyer payment", f"{s['sale_no']} {s['buyer']} {day}: Rs. {amt:,.2f} received, "
                                                  f"due now Rs. {due - amt:,.2f}")
    return {"id": pid, "due": round(due - amt, 2)}


def delete_payment(pay_id):
    with _conn() as c:
        p = c.execute("""SELECT p.*, s.sale_no, s.buyer, s.batch_id FROM farm_buyer_payments p
                         JOIN farm_bird_sales s ON s.id = p.sale_id WHERE p.id = ?""", (pay_id,)).fetchone()
        if not p:
            return
        if p["at_sale"]:
            raise ValidationError("The amount paid at the sale is changed on the sale itself (Payment Mode / Amount "
                                  "Paid Now).")
        _drop_payment(c, pay_id)
        _audit(c, p["batch_id"], "Buyer payment deleted", f"{p['sale_no']} {p['buyer']} {p['pay_date']}: "
                                                          f"Rs. {p['amount']:,.2f}")


def get_sales(batch_id=None, due_only=False, date_from=None, date_to=None):
    sql = """SELECT s.*, b.batch_code,
                    (SELECT COALESCE(SUM(amount), 0) FROM farm_buyer_payments p WHERE p.sale_id = s.id) AS paid,
                    (SELECT MAX(pay_date) FROM farm_buyer_payments p WHERE p.sale_id = s.id) AS last_paid
             FROM farm_bird_sales s JOIN farm_batches b ON b.id = s.batch_id WHERE 1=1"""
    p = []
    for cond, val in (("s.batch_id = ?", batch_id), ("s.sale_date >= ?", date_from), ("s.sale_date <= ?", date_to)):
        if val:
            sql += " AND " + cond
            p.append(val)
    with _conn() as c:
        rows = [dict(r) for r in c.execute(sql + " ORDER BY s.sale_date, s.id", p).fetchall()]
    out = []
    for r in rows:
        r["paid"] = round(r["paid"], 2)
        r["due"] = round(r["total_value"] - r["paid"], 2)
        r["avg_kg"] = round(r["weight_kg"] / r["birds"], 3) if r["weight_kg"] else None
        r["mode_text"] = PAYMENT_MODES[r["payment_mode"]]
        if not due_only or r["due"] > 0.004:
            out.append(r)
    return out


def get_payments(sale_id):
    with _conn() as c:
        return [dict(r) for r in c.execute("SELECT * FROM farm_buyer_payments WHERE sale_id = ? ORDER BY pay_date, id",
                                           (sale_id,)).fetchall()]


def buyers():
    with _conn() as c:
        return [r[0] for r in c.execute("""SELECT buyer FROM farm_bird_sales GROUP BY buyer COLLATE NOCASE
                                           ORDER BY MAX(sale_date) DESC""").fetchall() if r[0]]


def set_batch_status(batch_id, status):
    if status not in STATUSES:
        raise ValidationError("Status must be Active or Completed.")
    with _conn() as c:
        b = c.execute("SELECT batch_code, status FROM farm_batches WHERE id = ?", (batch_id,)).fetchone()
        if not b or b["status"] == status:
            return
        c.execute("""UPDATE farm_batches SET status = ?, completed_date = ?, updated_at = datetime('now','localtime')
                     WHERE id = ?""", (status, date.today().isoformat() if status == "Completed" else None, batch_id))
        _audit(c, batch_id, "Batch edited", f"{b['batch_code']}: status {b['status']} → {status}")


def missing_days(batch_id, limit=400):
    """Dates between placement and the last Daily Flock line (or today for an Active batch) without a daily line
    — the pages still to copy from the paper book."""
    b = get_batch(batch_id)
    if not b:
        return []
    with _conn() as c:
        have = {r[0] for r in c.execute("SELECT DISTINCT entry_date FROM farm_daily_flock WHERE batch_id = ? AND "
                                        "entry_type = 'DAILY'", (batch_id,))}
    start = date.fromisoformat(b["placement_date"])
    end = date.fromisoformat(max(have)) if have else start
    if b["status"] == "Active":
        end = max(end, date.today())
    if b["status"] == "Completed" and b["completed_date"]:
        end = min(end, date.fromisoformat(b["completed_date"]))
    out = []
    d = start
    while d <= end and len(out) < limit:
        if d.isoformat() not in have:
            out.append(d.isoformat())
        d = date.fromordinal(d.toordinal() + 1)
    return out


def next_free_day(batch_id, after_date):
    """The first date after `after_date` (not after today) with no Daily line yet — for Quick Backfill."""
    with _conn() as c:
        have = {r[0] for r in c.execute("SELECT DISTINCT entry_date FROM farm_daily_flock WHERE batch_id = ? AND "
                                        "entry_type = 'DAILY'", (batch_id,))}
    d = date.fromisoformat(after_date)
    today = date.today()
    while True:
        d = date.fromordinal(d.toordinal() + 1)
        if d > today:
            return today.isoformat()
        if d.isoformat() not in have:
            return d.isoformat()


# =========================================================================== #
# FCR tracking, FCR worker pay rates, batch workers and the Batch Worker Pay Sheet
#   (farm_* tables only; the pay sheet is posted to Farm Costs as 'Labor / Wages' — never to company payroll)
# =========================================================================== #
DEFAULT_FCR_PAY_RATES = (
    (2.00, 0), (1.99, 2000), (1.98, 3000), (1.97, 5000), (1.96, 7000), (1.95, 10000), (1.94, 11000), (1.93, 12000),
    (1.92, 13000), (1.91, 14000), (1.90, 15000), (1.89, 16000), (1.88, 18000), (1.87, 19000), (1.86, 20000),
    (1.85, 25000), (1.84, 26000), (1.83, 27000), (1.82, 28000), (1.81, 29000), (1.80, 32000), (1.79, 34000),
    (1.78, 36000), (1.77, 38000), (1.76, 40000), (1.75, 42000), (1.74, 44000), (1.73, 46000), (1.72, 48000),
    (1.71, 50000), (1.70, 52000), (1.69, 54000), (1.68, 56000), (1.67, 58000), (1.66, 60000), (1.65, 62000),
    (1.64, 64000), (1.63, 66000), (1.62, 68000), (1.61, 70000), (1.60, 72000), (1.59, 75000), (1.58, 76000),
    (1.57, 81000), (1.56, 84000), (1.55, 87000), (1.54, 90000), (1.53, 93000), (1.52, 95000), (1.51, 98000))
FCR_ZERO_ABOVE = 2.00            # Final FCR above this → Rs. 0
LABOR_CATEGORY = "Labor / Wages"
BENCHMARK_DAYS = 70
# Typical modern broiler guide (mixed sex) — APPROXIMATE reference points (day: body weight g, cumulative FCR),
# interpolated day by day. A reference only; replace with the breed's own chart if needed.
_BENCHMARK_POINTS = ((0, 42, None), (7, 190, 0.87), (14, 500, 1.05), (21, 990, 1.24), (28, 1600, 1.40),
                     (35, 2250, 1.54), (42, 2850, 1.68), (49, 3400, 1.81), (56, 3900, 1.94), (63, 4350, 2.07),
                     (70, 4700, 2.20))


def _init_fcr_pay(c):
    c.executescript("""
        CREATE TABLE IF NOT EXISTS farm_batch_fcr (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            batch_id    INTEGER NOT NULL REFERENCES farm_batches(id),
            day_no      INTEGER NOT NULL CHECK (day_no >= 0),
            cum_food_g  REAL    NOT NULL CHECK (cum_food_g >= 0),       -- cumulative feed eaten per bird (grams)
            notes       TEXT    NOT NULL DEFAULT '',
            updated_at  TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
            UNIQUE (batch_id, day_no)
        );
        CREATE TABLE IF NOT EXISTS farm_fcr_pay_rates (
            fcr         REAL    PRIMARY KEY CHECK (fcr > 0),            -- 2 decimals, e.g. 1.75
            rate        REAL    NOT NULL CHECK (rate >= 0),             -- Rs. per 1,000 birds
            updated_at  TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
        );
        CREATE TABLE IF NOT EXISTS farm_batch_workers (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            batch_id     INTEGER NOT NULL REFERENCES farm_batches(id),
            worker_name  TEXT    NOT NULL,
            emp_code     TEXT    NOT NULL DEFAULT '',                   -- copied as text (read-only pick list)
            share_pct    REAL    NOT NULL DEFAULT 100 CHECK (share_pct > 0 AND share_pct <= 100)
        );
        CREATE TABLE IF NOT EXISTS farm_batch_payments (
            id                INTEGER PRIMARY KEY AUTOINCREMENT,
            pay_no            TEXT    NOT NULL UNIQUE,                  -- FPS-001
            batch_id          INTEGER NOT NULL UNIQUE REFERENCES farm_batches(id),   -- one pay sheet per batch
            pay_date          TEXT    NOT NULL,
            placement_date    TEXT    NOT NULL,
            final_sale_date   TEXT,
            start_count       INTEGER NOT NULL,
            birds_sold        INTEGER NOT NULL,
            eligible_basis    TEXT    NOT NULL CHECK (eligible_basis IN ('SOLD', 'PLACED')),
            eligible_birds    INTEGER NOT NULL CHECK (eligible_birds >= 0),
            final_day         INTEGER,
            final_avg_weight_g REAL,
            final_cum_food_g  REAL,                     -- (older sheets: manual cumulative food per bird, g)
            table_fcr         REAL,                                     -- final day's FCR (3 dp)
            reference_fcr     REAL,                                     -- total feed kg ÷ total live kg sold
            final_fcr         REAL    NOT NULL,                         -- the FCR used (2 dp)
            fcr_overridden    INTEGER NOT NULL DEFAULT 0,
            override_reason   TEXT    NOT NULL DEFAULT '',
            rate_fcr          REAL,                                     -- the rate-chart row used
            rate_per_1000     REAL    NOT NULL,                         -- SNAPSHOT of the rate at generation
            rate_rule         TEXT    NOT NULL DEFAULT '',
            base_amount       REAL    NOT NULL,
            adjustment        REAL    NOT NULL DEFAULT 0,
            adjustment_notes  TEXT    NOT NULL DEFAULT '',
            total_amount      REAL    NOT NULL CHECK (total_amount >= 0),
            notes             TEXT    NOT NULL DEFAULT '',
            created_at        TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
        );
        CREATE TABLE IF NOT EXISTS farm_batch_payment_lines (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            payment_id  INTEGER NOT NULL REFERENCES farm_batch_payments(id),
            worker_name TEXT    NOT NULL,
            emp_code    TEXT    NOT NULL DEFAULT '',
            share_pct   REAL    NOT NULL,
            amount      REAL    NOT NULL CHECK (amount >= 0),
            ledger_id   INTEGER
        );
    """)
    if not c.execute("SELECT 1 FROM farm_settings WHERE key = 'fcr_rates_seeded'").fetchone():
        for fcr, rate in DEFAULT_FCR_PAY_RATES:
            c.execute("INSERT OR IGNORE INTO farm_fcr_pay_rates (fcr, rate) VALUES (?, ?)", (fcr, rate))
        c.execute("INSERT INTO farm_settings (key, value) VALUES ('fcr_rates_seeded', '1')")


def _labor_category(c):
    r = c.execute("SELECT id FROM farm_categories WHERE name = ? COLLATE NOCASE", (LABOR_CATEGORY,)).fetchone()
    if r:
        return r[0]
    return c.execute("INSERT INTO farm_categories (name, kind, sort_order) VALUES (?, 'Expense', 70)",
                     (LABOR_CATEGORY,)).lastrowid


def fmt_fcr(v, nd=3):
    return "—" if v is None else f"{v:.{nd}f}"


def calc_fcr(cum_food_g, avg_weight_g):
    """FCR = cumulative food per bird ÷ average bird weight (same unit). None when either is missing / 0."""
    if not cum_food_g or not avg_weight_g:
        return None
    return round(cum_food_g / avg_weight_g, 3)


def benchmark(day):
    """(approx. body weight g, approx. cumulative FCR) of a typical broiler on this day (interpolated)."""
    pts = _BENCHMARK_POINTS
    if day <= 0:
        return pts[0][1], None
    if day > pts[-1][0]:
        return None, None                       # past the guide (Day 70): no guide values, FCR still works
    for (d0, w0, f0), (d1, w1, f1) in zip(pts, pts[1:]):
        if d0 <= day <= d1:
            t = (day - d0) / (d1 - d0)
            w = w0 + (w1 - w0) * t
            f = None if f0 is None and day < 7 else (f1 if f0 is None else f0 + (f1 - f0) * t)
            return round(w), (round(f, 2) if f is not None else None)
    return pts[-1][1], pts[-1][2]


def parse_grams(value, label="Cumulative Food"):
    """'1850' → 1850 g; '1.85kg' / '1.85 kg' → 1850 g; '' → None."""
    s = str(value or "").replace(",", "").strip().lower()
    if not s:
        return None
    mult = 1.0
    if s.endswith("kg"):
        s, mult = s[:-2].strip(), 1000.0
    elif s.endswith("g"):
        s = s[:-1].strip()
    try:
        v = float(s) * mult
    except ValueError:
        raise ValidationError(f"{label} must be a number of grams per bird (e.g. 1850 or 1.85kg).", "food")
    if v < 0:
        raise ValidationError(f"{label} can't be negative.", "food")
    if v > 20000:
        raise ValidationError(f"{label} {v:,.0f} g per bird looks too high — enter grams per bird.", "food")
    return round(v, 3)


FEED_UNITS = {"kg": 1.0, "g": 0.001}        # booster units that can be summed as kg (others are left out)


def _feed_factor(unit):
    return FEED_UNITS.get((unit or "").strip().lower())


def booster_units_left_out(batch_id):
    """Booster names in this batch logged in a unit that can't be turned into kg (ml, packets, doses …)."""
    with _conn() as c:
        rows = c.execute("""SELECT booster_name, unit, ROUND(SUM(used), 3) FROM farm_booster_ledger WHERE batch_id = ?
                            GROUP BY booster_name, unit ORDER BY booster_name""", (batch_id,)).fetchall()
    return [(n, u, q) for n, u, q in rows if _feed_factor(u) is None and q]


def get_fcr_table(batch_id, through_day=None):
    """FCR Tracking (Day-by-day), filled automatically:
       Total Live Weight (kg)       = Avg Weight (g) ÷ 1,000 × Alive Birds (closing balance on that date)
       Cumulative Booster Used (kg) = every Booster 'used' line of the batch dated on / before that date
                                      (kg as is, g ÷ 1,000; other units are left out — see booster_units_left_out)
       FCR                          = Cumulative Booster Used ÷ Total Live Weight (3 decimals)
    Rows: Day 0 … the batch's age (or the last recorded day)."""
    from datetime import timedelta
    with _conn() as c:
        b = _batch_row(c, batch_id)
        weights = {}
        for r in c.execute("""SELECT day_no, entry_date, avg_weight_g FROM farm_daily_flock
                              WHERE batch_id = ? AND entry_type = 'DAILY' AND avg_weight_g IS NOT NULL
                              ORDER BY entry_date, id""", (batch_id,)):
            weights[r["day_no"]] = (r["avg_weight_g"], r["entry_date"])         # the day's last weighing (grams)
        flock = c.execute("""SELECT entry_date, closing_balance FROM farm_daily_flock WHERE batch_id = ?
                             ORDER BY entry_date, id""", (batch_id,)).fetchall()
        boost = c.execute("""SELECT entry_date, used, unit FROM farm_booster_ledger WHERE batch_id = ?
                             ORDER BY entry_date, id""", (batch_id,)).fetchall()
        bdict = dict(b)
    placed = date.fromisoformat(bdict["placement_date"])
    end_ref = date.fromisoformat(bdict["completed_date"]) if bdict.get("completed_date") else date.today()
    age = (end_ref - placed).days + 1
    last = max([0, age] + list(weights))      # no upper limit: rows run to the batch's real age
    if through_day is not None:
        last = max(last, through_day)

    def alive_on(d):
        n = None
        for x in flock:                       # closing balance of the last line on / before that date
            if x["entry_date"] <= d:
                n = x["closing_balance"]
            else:
                break
        return bdict["start_count"] if n is None else n

    def booster_kg_to(d):
        t = 0.0
        for x in boost:
            if x["entry_date"] > d:
                break
            f = _feed_factor(x["unit"])
            if f is not None:
                t += (x["used"] or 0) * f
        return round(t, 3)

    rows = []
    for d in range(0, last + 1):
        w, wdate = weights.get(d, (None, None))
        day = wdate or (placed + timedelta(days=max(d - 1, 0))).isoformat()   # Day 0/1 = placement
        alive = alive_on(day)
        live_kg = round(w / 1000.0 * alive, 3) if w and alive else None
        cum = booster_kg_to(day)
        fcr = round(cum / live_kg, 3) if (w and live_kg and cum) else None
        bw, bf = benchmark(d)
        rows.append({"day": d, "date": day, "alive": alive, "avg_weight_g": w,
                     "weight_text": fmt_weight(w, "g") if w else "—", "live_kg": live_kg, "booster_kg": cum,
                     "fcr": fcr, "bench_w": bw, "bench_fcr": bf, "has_line": w is not None,
                     "cum_food_g": None, "food_text": "", "notes": ""})        # (old manual-food keys, now unused)
    return rows


def save_fcr_food(batch_id, day_no, cum_food, notes=""):
    """Set (or clear with '') the cumulative food per bird for one Day # of a batch."""
    d = _int(day_no, "Day #", "day_no", default=None, minimum=0)
    g = parse_grams(cum_food)
    with _conn() as c:
        b = _batch_row(c, batch_id)
        old = c.execute("SELECT cum_food_g FROM farm_batch_fcr WHERE batch_id = ? AND day_no = ?",
                        (batch_id, d)).fetchone()
        if g is None:
            c.execute("DELETE FROM farm_batch_fcr WHERE batch_id = ? AND day_no = ?", (batch_id, d))
        else:
            c.execute("""INSERT INTO farm_batch_fcr (batch_id, day_no, cum_food_g, notes) VALUES (?, ?, ?, ?)
                         ON CONFLICT(batch_id, day_no) DO UPDATE SET cum_food_g = excluded.cum_food_g,
                         notes = excluded.notes, updated_at = datetime('now','localtime')""",
                      (batch_id, d, g, (notes or "").strip()))
        if (old[0] if old else None) != g:
            _audit(c, batch_id, "FCR food entry", f"{b['batch_code']} Day {d}: cumulative food per bird "
                   f"{fmt_weight(old[0], 'g') if old else '—'} → {fmt_weight(g, 'g') if g is not None else '—'}")
    return g


def final_fcr_row(batch_id):
    """The last Day # with an automatic FCR (Avg Weight, birds alive and Booster used up to that date)."""
    rows = [r for r in get_fcr_table(batch_id) if r["fcr"] is not None]
    return rows[-1] if rows else None


# ---- rate chart (Farm Settings) ------------------------------------------- #
def get_pay_rates():
    with _conn() as c:
        return [dict(r) for r in c.execute("SELECT fcr, rate, updated_at FROM farm_fcr_pay_rates ORDER BY fcr DESC")]


def _fcr2(value, label="FCR"):
    try:
        v = round(float(str(value).replace(",", "").strip()), 2)
    except (TypeError, ValueError):
        raise ValidationError(f"{label} must be a number like 1.75.", "fcr")
    if v <= 0 or v > 5:
        raise ValidationError(f"{label} must be between 0.01 and 5.00.", "fcr")
    return v


def save_pay_rate(fcr, rate, old_fcr=None):
    """Add or change one row of the FCR Worker Payment Rate chart (Rs. per 1,000 birds)."""
    f = _fcr2(fcr)
    r = _money(rate, "Rate per 1,000 Birds (Rs.)", "rate")
    with _conn() as c:
        if old_fcr is not None and round(float(old_fcr), 2) != f:
            if c.execute("SELECT 1 FROM farm_fcr_pay_rates WHERE fcr = ?", (f,)).fetchone():
                raise ValidationError(f"FCR {f:.2f} is already in the chart — edit that row instead.", "fcr")
            c.execute("DELETE FROM farm_fcr_pay_rates WHERE fcr = ?", (round(float(old_fcr), 2),))
        prev = c.execute("SELECT rate FROM farm_fcr_pay_rates WHERE fcr = ?", (f,)).fetchone()
        c.execute("""INSERT INTO farm_fcr_pay_rates (fcr, rate) VALUES (?, ?) ON CONFLICT(fcr) DO UPDATE
                     SET rate = excluded.rate, updated_at = datetime('now','localtime')""", (f, r))
        _audit(c, None, "FCR pay rate", f"FCR {f:.2f}: Rs. {prev[0]:,.2f} → Rs. {r:,.2f} per 1,000 birds" if prev
               else f"FCR {f:.2f} added: Rs. {r:,.2f} per 1,000 birds")
    return f


def delete_pay_rate(fcr):
    with _conn() as c:
        f = round(float(fcr), 2)
        if c.execute("SELECT COUNT(*) FROM farm_fcr_pay_rates").fetchone()[0] <= 1:
            raise ValidationError("Keep at least one row in the rate chart.")
        c.execute("DELETE FROM farm_fcr_pay_rates WHERE fcr = ?", (f,))
        _audit(c, None, "FCR pay rate", f"FCR {f:.2f} row deleted")


def reset_pay_rates():
    """Put the 50 default rates back (other rows are removed)."""
    with _conn() as c:
        c.execute("DELETE FROM farm_fcr_pay_rates")
        for fcr, rate in DEFAULT_FCR_PAY_RATES:
            c.execute("INSERT INTO farm_fcr_pay_rates (fcr, rate) VALUES (?, ?)", (fcr, rate))
        _audit(c, None, "FCR pay rate", "Rate chart reset to the 50 default rates")


def lookup_rate(final_fcr):
    """(rate per 1,000 birds, chart FCR used, rule text) for a final FCR (rounded to 2 dp):
       above 2.00 → Rs. 0 · below the lowest FCR in the chart → that lowest row's rate · otherwise the exact row,
       or — if that FCR row was removed — the next higher (worse) FCR row in the chart."""
    f = round(float(final_fcr), 2)
    rates = get_pay_rates()
    if not rates:
        raise ValidationError("The FCR Worker Payment Rate chart is empty — add rates in Farm Settings.")
    if f > FCR_ZERO_ABOVE + 1e-9:
        return 0.0, None, f"Final FCR {f:.2f} is above {FCR_ZERO_ABOVE:.2f} → Rs. 0"
    lowest = min(rates, key=lambda r: r["fcr"])
    if f < lowest["fcr"] - 1e-9:
        return lowest["rate"], lowest["fcr"], (f"Final FCR {f:.2f} is below the lowest chart FCR "
                                               f"{lowest['fcr']:.2f} → that row's rate")
    exact = next((r for r in rates if abs(r["fcr"] - f) < 1e-9), None)
    if exact:
        return exact["rate"], exact["fcr"], f"Chart row FCR {f:.2f}"
    worse = [r for r in rates if r["fcr"] > f]
    if not worse:
        return 0.0, None, f"No chart row at or above FCR {f:.2f} → Rs. 0"
    row = min(worse, key=lambda r: r["fcr"])
    return row["rate"], row["fcr"], f"FCR {f:.2f} not in the chart → next row FCR {row['fcr']:.2f}"


# ---- workers --------------------------------------------------------------- #
def employee_choices():
    """READ-ONLY list of active employees (code, name) for the worker pick list — nothing is written back."""
    try:
        with _conn() as c:
            return [(r[0], r[1]) for r in c.execute(
                "SELECT emp_code, full_name FROM employees WHERE is_active = 1 ORDER BY emp_code")]
    except sqlite3.OperationalError:
        return []


def get_workers(batch_id):
    with _conn() as c:
        return [dict(r) for r in c.execute("SELECT * FROM farm_batch_workers WHERE batch_id = ? ORDER BY id",
                                           (batch_id,))]


def _clean_workers(workers):
    out = []
    for w in workers or []:
        name = " ".join(str(w.get("worker_name") or "").split())
        if not name:
            continue
        try:
            pct = round(float(str(w.get("share_pct") if w.get("share_pct") not in (None, "") else 0)), 2)
        except ValueError:
            raise ValidationError(f"Split % for {name} must be a number.", "share")
        out.append({"worker_name": name, "emp_code": (w.get("emp_code") or "").strip(), "share_pct": pct})
    if not out:
        raise ValidationError("Assign at least one farm worker to the batch.", "worker")
    if len(out) == 1 and not out[0]["share_pct"]:
        out[0]["share_pct"] = 100.0
    if any(w["share_pct"] <= 0 or w["share_pct"] > 100 for w in out):
        raise ValidationError("Each worker's split % must be more than 0 and at most 100.", "share")
    total = round(sum(w["share_pct"] for w in out), 2)
    if abs(total - 100) > 0.01:
        raise ValidationError(f"The split % must add up to 100 (now {total:g}%).", "share")
    if len({w["worker_name"].lower() for w in out}) != len(out):
        raise ValidationError("The same worker is listed twice.", "worker")
    return out


def save_workers(batch_id, workers):
    ws = _clean_workers(workers)
    with _conn() as c:
        b = _batch_row(c, batch_id)
        c.execute("DELETE FROM farm_batch_workers WHERE batch_id = ?", (batch_id,))
        for w in ws:
            c.execute("INSERT INTO farm_batch_workers (batch_id, worker_name, emp_code, share_pct) VALUES (?, ?, ?, ?)",
                      (batch_id, w["worker_name"], w["emp_code"], w["share_pct"]))
        _audit(c, batch_id, "Batch workers", f"{b['batch_code']}: " + ", ".join(
            f"{w['worker_name']} {w['share_pct']:g}%" for w in ws))
    return ws


# ---- pay sheet ------------------------------------------------------------- #
def _feed_kg(c, batch_id):
    """Feed quantity recorded on this batch's Feed cost lines (Farm Costs, qty column — taken as kg)."""
    r = c.execute("""SELECT COALESCE(SUM(l.qty), 0), COUNT(l.qty) FROM farm_ledger l JOIN farm_categories c
                     ON c.id = l.category_id WHERE l.batch_id = ? AND l.outflow > 0 AND c.name LIKE '%feed%'""",
                  (batch_id,)).fetchone()
    return (r[0] or 0.0) if r[1] else None


def pay_sheet_preview(batch_id, eligible_basis="SOLD", fcr_override=None, adjustment=0, workers=None):
    """Everything the pay sheet will show — nothing is saved. Raises if the batch can't be paid yet."""
    if eligible_basis not in ("SOLD", "PLACED"):
        raise ValidationError("Choose Total Birds Sold or Starting Chicks Placed.", "basis")
    b = get_batch(batch_id)
    if not b:
        raise ValidationError("That batch no longer exists.")
    with _conn() as c:
        last_sale = c.execute("SELECT MAX(sale_date), COALESCE(SUM(weight_kg), 0) FROM farm_bird_sales "
                              "WHERE batch_id = ?", (batch_id,)).fetchone()
        feed = _feed_kg(c, batch_id)
        existing = c.execute("SELECT pay_no FROM farm_batch_payments WHERE batch_id = ?", (batch_id,)).fetchone()
    fr = final_fcr_row(batch_id)
    table_fcr = fr["fcr"] if fr else None
    ref_fcr = round(feed / last_sale[1], 3) if feed and last_sale[1] else None
    override = str(fcr_override if fcr_override is not None else "").strip()
    if override:
        final = _fcr2(override, "Final FCR (override)")
    elif table_fcr is not None:
        final = round(table_fcr, 2)
    else:
        raise ValidationError("No final FCR yet: the FCR fills itself when a day has an Avg Weight (Daily Flock & "
                              "Weight) and Booster 'used' lines in kg or g up to that date — or type a Final FCR "
                              "override.", "fcr")
    rate, rate_fcr, rule = lookup_rate(final)
    eligible = b["birds_sold"] if eligible_basis == "SOLD" else b["start_count"]
    base = round(eligible / 1000.0 * rate, 2)
    adj = _money_signed(adjustment)
    total = round(base + adj, 2)
    if total < 0:
        raise ValidationError("The adjustment makes the payout negative.", "adjustment")
    ws = _clean_workers(workers) if workers is not None else get_workers(batch_id)
    lines, left = [], total
    for i, w in enumerate(ws):
        amt = left if i == len(ws) - 1 else round(total * w["share_pct"] / 100.0, 2)
        left = round(left - amt, 2)
        lines.append({"worker_name": w["worker_name"], "emp_code": w.get("emp_code", ""), "share_pct": w["share_pct"],
                      "amount": amt})
    return {"batch_id": batch_id, "batch_code": b["batch_code"], "placement_date": b["placement_date"],
            "final_sale_date": last_sale[0], "start_count": b["start_count"], "birds_sold": b["birds_sold"],
            "live_count": b["live_count"], "kg_sold": round(last_sale[1] or 0, 3), "feed_kg": feed,
            "eligible_basis": eligible_basis, "eligible_birds": eligible,
            "final_day": fr["day"] if fr else None, "final_avg_weight_g": fr["avg_weight_g"] if fr else None,
            "final_cum_food_g": None, "final_alive_birds": fr["alive"] if fr else None,
            "final_live_weight_kg": fr["live_kg"] if fr else None, "final_booster_kg": fr["booster_kg"] if fr else None,
            "final_date": fr["date"] if fr else None, "table_fcr": table_fcr, "reference_fcr": ref_fcr,
            "final_fcr": final, "fcr_overridden": bool(override), "rate_fcr": rate_fcr, "rate_per_1000": rate,
            "rate_rule": rule, "base_amount": base, "adjustment": adj, "total_amount": total, "lines": lines,
            "existing": existing[0] if existing else None}


def _money_signed(v):
    s = str(v if v is not None else "").replace(",", "").strip()
    if not s:
        return 0.0
    try:
        return round(float(s), 2)
    except ValueError:
        raise ValidationError("The bonus / adjustment must be an amount in Rs. (use − for a deduction).",
                              "adjustment")


def next_pay_no(c=None):
    def calc(cc):
        n = 0
        for (no,) in cc.execute("SELECT pay_no FROM farm_batch_payments"):
            tail = no.replace("FPS-", "")
            if tail.isdigit():
                n = max(n, int(tail))
        return f"FPS-{n + 1:03d}"
    if c is not None:
        return calc(c)
    with _conn() as cc:
        return calc(cc)


def generate_pay_sheet(batch_id, pay_date, eligible_basis="SOLD", fcr_override="", override_reason="",
                       adjustment=0, adjustment_notes="", workers=None, notes="", allow_live=False):
    """Confirm the Farm Batch Worker Pay Sheet: saves the sheet with the rate SNAPSHOT and posts each worker's share
    to Farm Costs & Balance as a 'Labor / Wages' expense of the batch (source WORKER_PAY). Farm-only — nothing is
    sent to the company Staff & Payroll."""
    day = _day(pay_date, "Pay Date", "date")
    p = pay_sheet_preview(batch_id, eligible_basis, fcr_override, adjustment, workers)
    if p["existing"]:
        raise ValidationError(f"{p['batch_code']} already has pay sheet {p['existing']} — cancel it first to make a "
                              "new one.")
    if p["live_count"] > 0 and not allow_live:
        raise ValidationError(f"{p['batch_code']} still has {p['live_count']:,} live bird(s). The pay sheet is made "
                              "when every bird is sold.")
    if p["fcr_overridden"] and not (override_reason or "").strip():
        raise ValidationError("Give a reason for the Final FCR override.", "override_reason")
    if p["adjustment"] and not (adjustment_notes or "").strip():
        raise ValidationError("Add a note for the bonus / adjustment.", "adjustment_notes")
    if not p["lines"]:
        raise ValidationError("Assign the farm worker(s) first.", "worker")
    with _conn() as c:
        b = _batch_row(c, batch_id)
        if c.execute("SELECT 1 FROM farm_batch_payments WHERE batch_id = ?", (batch_id,)).fetchone():
            raise ValidationError(f"{b['batch_code']} already has a pay sheet.")
        if workers is not None:                       # what was confirmed on the pay sheet becomes the assignment
            c.execute("DELETE FROM farm_batch_workers WHERE batch_id = ?", (batch_id,))
            for w in p["lines"]:
                c.execute("""INSERT INTO farm_batch_workers (batch_id, worker_name, emp_code, share_pct)
                             VALUES (?, ?, ?, ?)""", (batch_id, w["worker_name"], w["emp_code"], w["share_pct"]))
        no = next_pay_no(c)
        pid = c.execute(
            """INSERT INTO farm_batch_payments (pay_no, batch_id, pay_date, placement_date, final_sale_date, start_count,
                   birds_sold, eligible_basis, eligible_birds, final_day, final_avg_weight_g, final_cum_food_g,
                   table_fcr, reference_fcr, final_fcr, fcr_overridden, override_reason, rate_fcr, rate_per_1000,
                   rate_rule, base_amount, adjustment, adjustment_notes, total_amount, notes, final_alive_birds,
                   final_live_weight_kg, final_booster_kg)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (no, batch_id, day, p["placement_date"], p["final_sale_date"], p["start_count"], p["birds_sold"],
             p["eligible_basis"], p["eligible_birds"], p["final_day"], p["final_avg_weight_g"], p["final_cum_food_g"],
             p["table_fcr"], p["reference_fcr"], p["final_fcr"], int(p["fcr_overridden"]),
             (override_reason or "").strip(), p["rate_fcr"], p["rate_per_1000"], p["rate_rule"], p["base_amount"],
             p["adjustment"], (adjustment_notes or "").strip(), p["total_amount"], (notes or "").strip(),
             p["final_alive_birds"], p["final_live_weight_kg"], p["final_booster_kg"])).lastrowid
        cat = _labor_category(c)
        for w in p["lines"]:
            lid = None
            if w["amount"] > 0:
                lid = c.execute(
                    """INSERT INTO farm_ledger (entry_date, scope, batch_id, category_id, description, qty, unit_price,
                           outflow, inflow, payment_note, source, source_id)
                       VALUES (?, 'BATCH', ?, ?, ?, NULL, NULL, ?, 0, ?, 'WORKER_PAY', ?)""",
                    (day, batch_id, cat, f"Batch worker pay {no} · {w['worker_name']} ({w['share_pct']:g}%) · FCR "
                                         f"{p['final_fcr']:.2f}", w["amount"], f"Pay sheet {no}", pid)).lastrowid
            c.execute("""INSERT INTO farm_batch_payment_lines (payment_id, worker_name, emp_code, share_pct, amount,
                             ledger_id) VALUES (?, ?, ?, ?, ?, ?)""",
                      (pid, w["worker_name"], w["emp_code"], w["share_pct"], w["amount"], lid))
        _audit(c, batch_id, "Worker pay sheet", f"{no} {b['batch_code']}: FCR {p['final_fcr']:.2f}"
               + (" (override)" if p["fcr_overridden"] else "") + f" · Rs. {p['rate_per_1000']:,.2f} per 1,000 × "
               f"{p['eligible_birds']:,} birds = Rs. {p['base_amount']:,.2f}"
               + (f" + adjustment Rs. {p['adjustment']:,.2f}" if p["adjustment"] else "")
               + f" → Labor / Wages Rs. {p['total_amount']:,.2f} posted to Farm Costs")
    return {"id": pid, "pay_no": no, **p}


def cancel_pay_sheet(payment_id, reason):
    """Remove a pay sheet and its Labor expense lines (e.g. to regenerate it). A reason is required."""
    if not (reason or "").strip():
        raise ValidationError("Give a reason for cancelling the pay sheet.", "reason")
    with _conn() as c:
        p = c.execute("SELECT * FROM farm_batch_payments WHERE id = ?", (payment_id,)).fetchone()
        if not p:
            return
        c.execute("DELETE FROM farm_ledger WHERE source = 'WORKER_PAY' AND source_id = ?", (payment_id,))
        c.execute("DELETE FROM farm_batch_payment_lines WHERE payment_id = ?", (payment_id,))
        c.execute("DELETE FROM farm_batch_payments WHERE id = ?", (payment_id,))
        _audit(c, p["batch_id"], "Worker pay sheet cancelled", f"{p['pay_no']}: Rs. {p['total_amount']:,.2f} removed "
               f"from Farm Costs · reason: {reason.strip()}")


def get_pay_sheets(batch_id=None, date_from=None, date_to=None):
    sql = """SELECT p.*, b.batch_code FROM farm_batch_payments p JOIN farm_batches b ON b.id = p.batch_id
             WHERE 1 = 1"""
    a = []
    for cond, v in (("p.batch_id = ?", batch_id), ("p.pay_date >= ?", date_from), ("p.pay_date <= ?", date_to)):
        if v:
            sql += " AND " + cond
            a.append(v)
    with _conn() as c:
        rows = [dict(r) for r in c.execute(sql + " ORDER BY p.pay_date, p.id", a)]
        for r in rows:
            r["lines"] = [dict(x) for x in c.execute(
                "SELECT * FROM farm_batch_payment_lines WHERE payment_id = ? ORDER BY id", (r["id"],))]
            r["workers_text"] = ", ".join(f"{x['worker_name']} ({x['share_pct']:g}%)" for x in r["lines"])
    return rows


def get_pay_sheet(payment_id):
    with _conn() as c:
        bid = c.execute("SELECT batch_id FROM farm_batch_payments WHERE id = ?", (payment_id,)).fetchone()
    return next((p for p in get_pay_sheets(bid[0]) if p["id"] == payment_id), None) if bid else None


# =========================================================================== #
# Booster Name / Type Registry (Farm Settings)  — farm_booster_types
# =========================================================================== #
BOOSTER_DEFAULT_UNITS = ("ml", "g", "pkt", "bottle", "L", "kg", "packets", "doses", "tablets", "bottles")


def _init_booster_types(c):
    c.executescript("""
        CREATE TABLE IF NOT EXISTS farm_booster_types (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            booster_name  TEXT    NOT NULL UNIQUE COLLATE NOCASE,
            default_unit  TEXT    NOT NULL DEFAULT '',
            notes         TEXT    NOT NULL DEFAULT '',
            is_active     INTEGER NOT NULL DEFAULT 1,
            created_at    TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
            updated_at    TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
        );
    """)
    cols = [r[1] for r in c.execute("PRAGMA table_info(farm_booster_ledger)")]
    if "booster_type_id" not in cols:
        c.execute("ALTER TABLE farm_booster_ledger ADD COLUMN booster_type_id INTEGER REFERENCES farm_booster_types(id)")
    if not c.execute("SELECT 1 FROM farm_settings WHERE key = 'booster_types_seeded'").fetchone():
        # every booster name already in the ledger (its most used unit) + the names the old dropdown offered
        for name, unit in c.execute("""SELECT booster_name, unit FROM farm_booster_ledger GROUP BY booster_name
                                       COLLATE NOCASE, unit ORDER BY COUNT(*) DESC""").fetchall():
            c.execute("INSERT OR IGNORE INTO farm_booster_types (booster_name, default_unit, notes) VALUES (?, ?, ?)",
                      (" ".join(name.split()), unit, "from existing booster records"))
        for name in BOOSTER_TYPES:
            c.execute("INSERT OR IGNORE INTO farm_booster_types (booster_name, notes) VALUES (?, 'built-in')", (name,))
        c.execute("INSERT OR REPLACE INTO farm_settings (key, value) VALUES ('booster_types_seeded', '1')")
    # link any unlinked ledger line to its registry entry (by name) — quantities / balances are not touched
    c.execute("""UPDATE farm_booster_ledger SET booster_type_id = (SELECT t.id FROM farm_booster_types t
                     WHERE t.booster_name = farm_booster_ledger.booster_name COLLATE NOCASE)
                 WHERE booster_type_id IS NULL""")


def get_booster_types(active_only=False):
    sql = """SELECT t.*, (SELECT COUNT(*) FROM farm_booster_ledger f WHERE f.booster_type_id = t.id) AS lines,
                    (SELECT COUNT(DISTINCT f.batch_id) FROM farm_booster_ledger f WHERE f.booster_type_id = t.id)
                    AS batches
             FROM farm_booster_types t"""
    if active_only:
        sql += " WHERE t.is_active = 1"
    with _conn() as c:
        return [dict(r) for r in c.execute(sql + " ORDER BY t.booster_name COLLATE NOCASE")]


def save_booster_type(type_id, name, default_unit="", notes=""):
    """Add (type_id None) or edit a Booster Name / Type. Renaming updates the name shown on its ledger lines —
    dates, quantities and balances stay exactly as they are."""
    name = " ".join((name or "").split())
    if not name:
        raise ValidationError("Enter the Booster Name / Type.", "bt_name")
    if len(name) > 60:
        raise ValidationError("Booster Name is too long (60 characters max).", "bt_name")
    unit = (default_unit or "").strip()
    if len(unit) > 15:
        raise ValidationError("Default unit is too long (15 characters max).", "bt_unit")
    notes = " ".join((notes or "").split())
    with _conn() as c:
        dup = c.execute("SELECT id, booster_name FROM farm_booster_types WHERE booster_name = ? COLLATE NOCASE "
                        "AND id != ?", (name, type_id or 0)).fetchone()
        if dup:
            raise ValidationError(f"'{dup['booster_name']}' is already in the registry (names are not case-"
                                  "sensitive).", "bt_name")
        if type_id:
            old = c.execute("SELECT * FROM farm_booster_types WHERE id = ?", (type_id,)).fetchone()
            if not old:
                raise ValidationError("That booster type no longer exists.")
            c.execute("""UPDATE farm_booster_types SET booster_name = ?, default_unit = ?, notes = ?,
                             updated_at = datetime('now','localtime') WHERE id = ?""", (name, unit, notes, type_id))
            if old["booster_name"] != name:
                n = c.execute("UPDATE farm_booster_ledger SET booster_name = ? WHERE booster_type_id = ?",
                              (name, type_id)).rowcount
                _audit(c, None, "Booster type renamed", f"'{old['booster_name']}' → '{name}' ({n} ledger line(s) "
                                                        "relabelled; quantities and balances unchanged)")
            else:
                _audit(c, None, "Booster type edited", f"{name}: default unit '{unit}', notes '{notes}'")
            return type_id
        tid = c.execute("INSERT INTO farm_booster_types (booster_name, default_unit, notes) VALUES (?, ?, ?)",
                        (name, unit, notes)).lastrowid
        _audit(c, None, "Booster type added", f"{name} (default unit '{unit}')")
        return tid


def set_booster_type_active(type_id, active):
    with _conn() as c:
        t = c.execute("SELECT booster_name FROM farm_booster_types WHERE id = ?", (type_id,)).fetchone()
        if not t:
            raise ValidationError("That booster type no longer exists.")
        c.execute("UPDATE farm_booster_types SET is_active = ?, updated_at = datetime('now','localtime') WHERE id = ?",
                  (1 if active else 0, type_id))
        _audit(c, None, "Booster type activated" if active else "Booster type deactivated", t["booster_name"])


def booster_type_unit(name):
    with _conn() as c:
        r = c.execute("SELECT default_unit FROM farm_booster_types WHERE booster_name = ? COLLATE NOCASE",
                      ((name or "").strip(),)).fetchone()
    return r[0] if r and r[0] else None
