"""DILINI FARM (shop SH-0024 · Live destination LD-001) — data layer for the standalone DILINI FARM window.

Isolation
---------
* Writes only the additive dilini_* tables. It READS (never writes) three things:
    - products            → product list + current buying price (for Direct Loading)
    - shops (SH-0024)     → the shop's name for headings
    - live_* (LD-001)     → Live runs whose output rows went to destination LD-001 (Channel 2)
* Own SQLite connection, without the main app's commit listeners (like Farm and Live), so Dilini saves never
  refresh or change any other screen, stock, Finance, sessions or Month-End.

Tables
------
dilini_settings          key / value: dilini_current_open_date, live_basis (NET = after ice | SENT = weight sent)
dilini_daily_closures    Dilini Farm's own calendar: one row per working date (Open / Closed / Closed - No Entries)
dilini_direct_loadings   Channel 1: product, KG, buying_price_at_time, giving_price_at_time, line total / profit
dilini_finance_ledger    the account book: (+) They Owe Us / (−) Payments & Returns, with auto-posted rows from
                         Channel 1 (source_key DL:<id>) and Channel 2 (LIVE:<run>:<section>:<row>:<part>) and manual
                         rows (opening balance, cash / bank payments, item returns, deductions, other charges)
"""
import sqlite3
from contextlib import contextmanager
from datetime import date, timedelta

from app_paths import DB_PATH
from database import ValidationError
import database as _db

SHOP_CODE = "SH-0024"
DEST_CODE = "LD-001"
BASIS = {"NET": "Net kg after ice (as Live prices it)", "SENT": "Weight sent (as recorded on the run)"}
MANUAL_KINDS = {"PAYMENT": "(−) Cash / Bank Payment", "RETURN": "(−) Item Return (KG × Price)",
                "DEDUCTION": "(−) Deduction / Transfer", "CHARGE": "(+) Other Item / Charge"}
KIND_TEXT = {"OPENING": "Opening Balance", "DIRECT": "Direct Loading", "LIVE": "Live (LD-001)", **MANUAL_KINDS}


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
            CREATE TABLE IF NOT EXISTS dilini_settings (
                key   TEXT PRIMARY KEY,
                value TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS dilini_daily_closures (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                day        TEXT    NOT NULL UNIQUE,                  -- YYYY-MM-DD
                status     TEXT    NOT NULL DEFAULT 'Open'
                           CHECK (status IN ('Open', 'Closed', 'Closed - No Entries')),
                entries    INTEGER NOT NULL DEFAULT 0,
                closed_at  TEXT,
                notes      TEXT    NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS dilini_direct_loadings (
                id                    INTEGER PRIMARY KEY AUTOINCREMENT,
                load_date             TEXT    NOT NULL,
                product_id            TEXT    NOT NULL,
                product_name          TEXT    NOT NULL,
                kg                    REAL    NOT NULL CHECK (kg > 0),
                buying_price_at_time  REAL    NOT NULL DEFAULT 0,
                giving_price_at_time  REAL    NOT NULL CHECK (giving_price_at_time >= 0),
                line_total            REAL    NOT NULL DEFAULT 0,
                line_profit           REAL    NOT NULL DEFAULT 0,
                notes                 TEXT    NOT NULL DEFAULT '',
                created_at            TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
                updated_at            TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
            );
            CREATE INDEX IF NOT EXISTS idx_dilini_dl ON dilini_direct_loadings(load_date);
            CREATE TABLE IF NOT EXISTS dilini_finance_ledger (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                entry_date  TEXT    NOT NULL,
                kind        TEXT    NOT NULL CHECK (kind IN ('OPENING', 'DIRECT', 'LIVE', 'PAYMENT', 'RETURN',
                                                             'DEDUCTION', 'CHARGE')),
                description TEXT    NOT NULL DEFAULT '',
                kg          REAL,
                price       REAL,
                debit       REAL    NOT NULL DEFAULT 0,               -- (+) They Owe Us
                credit      REAL    NOT NULL DEFAULT 0,               -- (−) Payments & Returns
                cost        REAL,                                     -- buying / Live cost of the items (margins)
                source_key  TEXT    UNIQUE,                           -- auto-posted rows: DL:<id> / LIVE:…
                notes       TEXT    NOT NULL DEFAULT '',
                created_at  TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
                updated_at  TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
            );
            CREATE INDEX IF NOT EXISTS idx_dilini_ledger ON dilini_finance_ledger(entry_date);
        """)
        _db._add_column(c, "products", "unit_type", "TEXT NOT NULL DEFAULT 'KG'")
        _db._add_unit_snapshot(c, "dilini_direct_loadings")        # KG / Packet of each line, frozen when saved
        _db._add_column(c, "dilini_finance_ledger", "unit_type", "TEXT")   # NULL = kg (Live, manual rows)
        c.execute("""UPDATE dilini_finance_ledger SET unit_type =
                         (SELECT unit_type_at_time FROM dilini_direct_loadings WHERE id = CAST(SUBSTR(source_key, 4) AS INTEGER))
                     WHERE kind = 'DIRECT' AND unit_type IS NULL AND source_key LIKE 'DL:%'""")
        _open_date(c)


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _num(v, label, field, required=False, positive=False):
    t = str(v if v is not None else "").replace(",", "").strip()
    if not t:
        if required:
            raise ValidationError(f"Enter {label}.", field)
        return None
    try:
        x = float(t)
    except ValueError:
        raise ValidationError(f"{label} must be a number.", field)
    if x < 0 or (positive and x <= 0):
        raise ValidationError(f"{label} must be {'more than 0' if positive else '0 or more'}.", field)
    return x


def _day(d, field="date"):
    d = (d or "").strip()
    try:
        x = date.fromisoformat(d)
    except ValueError:
        raise ValidationError("Date must be a real date (YYYY-MM-DD).", field)
    if x > date.today():
        raise ValidationError(f"Date ({d}) can't be in the future.", field)
    return d


def _next(d):
    return (date.fromisoformat(d) + timedelta(days=1)).isoformat()


def num_text(v, nd=2):
    """1020 → '1,020', 1020.5 → '1,020.50', 193.6 → '193.6' (book style)."""
    if v is None:
        return ""
    if abs(v - round(v)) < 1e-9:
        return f"{v:,.0f}"
    return f"{v:,.{nd}f}" if nd else f"{v:,}"


def kgxp(kg, price, unit=None):
    """'12.5 × 950' for kg rows, '40 pkt × 120' for packet rows."""
    if kg is None or price is None:
        return ""
    if _db.is_packet(unit):
        return f"{round(kg):,d} pkt × {num_text(price)}"
    return f"{kg:,.1f} × {num_text(price)}"


def shop_info():
    """SH-0024 from the shop registry (read-only) and LD-001 from the Live destinations (read-only)."""
    out = {"code": SHOP_CODE, "name": "DILINI FARM", "dest_code": DEST_CODE, "dest_name": None}
    with _conn() as c:
        r = c.execute("SELECT name FROM shops WHERE shop_code = ?", (SHOP_CODE,)).fetchone()
        if r:
            out["name"] = r[0]
        try:
            d = c.execute("SELECT name FROM live_destinations WHERE code = ?", (DEST_CODE,)).fetchone()
            out["dest_name"] = d[0] if d else None
        except sqlite3.OperationalError:
            pass
    return out


def get_setting(key, default=""):
    with _conn() as c:
        r = c.execute("SELECT value FROM dilini_settings WHERE key = ?", (key,)).fetchone()
    return r[0] if r and r[0] != "" else default


def set_setting(key, value):
    with _conn() as c:
        c.execute("INSERT OR REPLACE INTO dilini_settings (key, value) VALUES (?, ?)", (key, str(value)))


# --------------------------------------------------------------------------- #
# Dilini Farm calendar: working date + Close Dilini Farm Day
# --------------------------------------------------------------------------- #
OPEN_KEY = "dilini_current_open_date"


def _open_date(c):
    r = c.execute("SELECT value FROM dilini_settings WHERE key = ?", (OPEN_KEY,)).fetchone()
    d = r[0] if r and r[0] else date.today().isoformat()
    if not r or r[0] != d:
        c.execute("INSERT OR REPLACE INTO dilini_settings (key, value) VALUES (?, ?)", (OPEN_KEY, d))
    c.execute("INSERT OR IGNORE INTO dilini_daily_closures (day, status) VALUES (?, 'Open')", (d,))
    return d


def open_date():
    with _conn() as c:
        return _open_date(c)


def day_status(d):
    with _conn() as c:
        r = c.execute("SELECT status FROM dilini_daily_closures WHERE day = ?", (d,)).fetchone()
    return r[0] if r else ""


def _check_unlocked(c, d):
    r = c.execute("SELECT status FROM dilini_daily_closures WHERE day = ?", (d,)).fetchone()
    if r and r[0] != "Open":
        raise ValidationError(f"Dilini Farm Day {d} is closed ({r[0]}) — loadings on that date are locked.", "date")


def day_entries(d):
    with _conn() as c:
        return c.execute("SELECT COUNT(*) FROM dilini_direct_loadings WHERE load_date = ?", (d,)).fetchone()[0]


def close_day(notes=""):
    with _conn() as c:
        d = _open_date(c)
        if d > date.today().isoformat():
            raise ValidationError(f"{d} hasn't come yet — Dilini Farm Day {d} can be closed on or after that date.")
        n = c.execute("SELECT COUNT(*) FROM dilini_direct_loadings WHERE load_date = ?", (d,)).fetchone()[0]
        status = "Closed" if n else "Closed - No Entries"
        c.execute("""UPDATE dilini_daily_closures SET status = ?, entries = ?, closed_at = datetime('now','localtime'),
                         notes = ? WHERE day = ?""", (status, n, (notes or "").strip(), d))
        nxt = _next(d)
        c.execute("INSERT OR REPLACE INTO dilini_settings (key, value) VALUES (?, ?)", (OPEN_KEY, nxt))
        c.execute("INSERT OR IGNORE INTO dilini_daily_closures (day, status) VALUES (?, 'Open')", (nxt,))
        c.execute("UPDATE dilini_daily_closures SET status = 'Open', closed_at = NULL WHERE day = ?", (nxt,))
    return {"date": d, "status": status, "entries": n, "next": nxt}


def reopen_last_day():
    with _conn() as c:
        cur = _open_date(c)
        last = c.execute("""SELECT day FROM dilini_daily_closures WHERE status <> 'Open' AND day < ?
                            ORDER BY day DESC LIMIT 1""", (cur,)).fetchone()
        if not last:
            raise ValidationError("There is no closed Dilini Farm Day to re-open.")
        if not c.execute("SELECT 1 FROM dilini_direct_loadings WHERE load_date = ?", (cur,)).fetchone():
            c.execute("DELETE FROM dilini_daily_closures WHERE day = ? AND status = 'Open'", (cur,))
        c.execute("UPDATE dilini_daily_closures SET status = 'Open', closed_at = NULL WHERE day = ?", (last[0],))
        c.execute("INSERT OR REPLACE INTO dilini_settings (key, value) VALUES (?, ?)", (OPEN_KEY, last[0]))
    return last[0]


def get_days(d1=None, d2=None):
    sql = "SELECT * FROM dilini_daily_closures WHERE 1 = 1"
    p = []
    if d1:
        sql += " AND day >= ?"
        p.append(d1)
    if d2:
        sql += " AND day <= ?"
        p.append(d2)
    with _conn() as c:
        return [dict(r) for r in c.execute(sql + " ORDER BY day", p).fetchall()]


# --------------------------------------------------------------------------- #
# Channel 1 — Direct Loading
# --------------------------------------------------------------------------- #
def products():
    """Product Registry (read-only): id, name, category, current buying / selling price."""
    with _conn() as c:
        return [dict(r) for r in c.execute(
            """SELECT p.product_id, p.name, p.buying_price, p.selling_price, c.name AS category,
                      COALESCE(p.unit_type, 'KG') AS unit_type
               FROM products p LEFT JOIN categories c ON c.id = p.category_id ORDER BY p.product_id""").fetchall()]


def _save_line(c, load_id, d, product_id, kg_v, price, notes):
    _check_unlocked(c, d)
    p = c.execute("SELECT product_id, name, buying_price, COALESCE(unit_type, 'KG') AS unit_type FROM products "
                  "WHERE product_id = ?", (product_id,)).fetchone()
    if not p:
        raise ValidationError("Choose the product from the Product Registry.", "product")
    unit = _db.norm_unit(p["unit_type"])
    buy = p["buying_price"] or 0.0
    if load_id:
        old = c.execute("SELECT * FROM dilini_direct_loadings WHERE id = ?", (load_id,)).fetchone()
        if not old:
            raise ValidationError("That loading line no longer exists.")
        _check_unlocked(c, old["load_date"])
        if old["product_id"] == product_id:
            buy = old["buying_price_at_time"]          # keep the cost snapshot of the original line
            unit = _db.norm_unit(old["unit_type_at_time"] or unit)   # …and its unit
    kg_v = _db.check_qty(kg_v, unit, p["name"])        # Packet items: whole packets only
    total = round(kg_v * price, 2)
    profit = round(kg_v * (price - buy), 2)
    vals = (d, p["product_id"], p["name"], kg_v, buy, price, total, profit, (notes or "").strip(), unit)
    if load_id:
        c.execute("""UPDATE dilini_direct_loadings SET load_date = ?, product_id = ?, product_name = ?, kg = ?,
                         buying_price_at_time = ?, giving_price_at_time = ?, line_total = ?, line_profit = ?,
                         notes = ?, unit_type_at_time = ?, updated_at = datetime('now','localtime') WHERE id = ?""",
                  vals + (load_id,))
        lid = load_id
    else:
        lid = c.execute("""INSERT INTO dilini_direct_loadings (load_date, product_id, product_name, kg,
                               buying_price_at_time, giving_price_at_time, line_total, line_profit, notes,
                               unit_type_at_time)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""", vals).lastrowid
    _upsert(c, f"DL:{lid}", d, "DIRECT", p["name"], kg_v, price, total, 0.0, round(kg_v * buy, 2),
            (notes or "").strip(), unit=unit)
    return {"id": lid, "total": total, "profit": profit, "buying": buy}


def save_loading(load_id, load_date, product_id, kg, giving_price, notes=""):
    """Save one Direct Loading line (buying price snapshotted from the registry when first saved) and post it to
    the Dilini Farm Finance Ledger as (+) They Owe Us."""
    d = _day(load_date)
    kg_v = _num(kg, "Quantity", "kg", required=True, positive=True)
    price = _num(giving_price, "Selling Price", "price", required=True)
    with _conn() as c:
        return _save_line(c, load_id, d, product_id, kg_v, price, notes)


def save_loadings(load_date, lines, notes=""):
    """Save Loading: all lines of one loading at once (all or nothing). lines = [{product_id, kg, price}].
    Every line is posted to the Dilini Farm Finance Ledger as (+) They Owe Us."""
    d = _day(load_date)
    if not lines:
        raise ValidationError("Add at least one item.")
    clean = []
    for i, l in enumerate(lines, 1):
        clean.append((l["product_id"], _num(l["kg"], f"Line {i} quantity", "kg", required=True, positive=True),
                      _num(l["price"], f"Line {i} selling price", "price", required=True)))
    with _conn() as c:
        out = [_save_line(c, None, d, pid, kg_v, price, notes) for pid, kg_v, price in clean]
    return {"lines": len(out), "total": round(sum(x["total"] for x in out), 2),
            "profit": round(sum(x["profit"] for x in out), 2)}


def delete_loading(load_id):
    with _conn() as c:
        old = c.execute("SELECT load_date FROM dilini_direct_loadings WHERE id = ?", (load_id,)).fetchone()
        if not old:
            return
        _check_unlocked(c, old[0])
        c.execute("DELETE FROM dilini_finance_ledger WHERE source_key = ?", (f"DL:{load_id}",))
        c.execute("DELETE FROM dilini_direct_loadings WHERE id = ?", (load_id,))


def get_loadings(d1=None, d2=None):
    sql = "SELECT * FROM dilini_direct_loadings WHERE 1 = 1"
    p = []
    if d1:
        sql += " AND load_date >= ?"
        p.append(d1)
    if d2:
        sql += " AND load_date <= ?"
        p.append(d2)
    with _conn() as c:
        return [dict(r) for r in c.execute(sql + " ORDER BY load_date, id", p).fetchall()]


# --------------------------------------------------------------------------- #
# Channel 2 — Live dispatches to LD-001 (read-only from the Live module)
# --------------------------------------------------------------------------- #
def _dest_names():
    info = shop_info()
    names = {DEST_CODE.lower()}
    if info["dest_name"]:
        n = info["dest_name"].strip().lower()
        names |= {n, f"{n} ({DEST_CODE.lower()})"}
    return names


def _is_dilini(dest, names):
    d = " ".join((dest or "").split()).lower()
    return d in names or f"({DEST_CODE.lower()})" in d


def live_dispatches(d1=None, d2=None):
    """Every Live output row sent to LD-001, priced like the Live run prices it.
    Chicken: ON / S/L rows (+ their Li/Gi part) at the run's ON / S/L selling price; Pork: the cut's row price.
    basis NET = net kg after the run's ice % (default) · SENT = weight as recorded on the run."""
    try:
        import live_db as ldb
    except Exception:                                 # noqa: BLE001 — Live module not available
        return []
    basis = get_setting("live_basis", "NET")
    names = _dest_names()
    try:
        runs = ldb.get_runs(d1, d2)
    except sqlite3.OperationalError:                  # Live never opened → no live_* tables yet
        return []
    out = []
    for r in sorted(runs, key=lambda x: (x["run_date"], x["run_no"])):
        run = ldb.get_run(r["id"])
        c = run["calc"]
        base = {"run_id": run["id"], "run_no": run["run_no"], "date": run["run_date"],
                "animal": ldb.ANIMAL_TEXT[run["animal"]]}
        if run["animal"] == "CHICKEN":
            for sec, rows, ice, price, cpk in (("ON", run["on_rows"], run["on_ice"], c.get("on_price"),
                                                c.get("on_cpk_exact")),
                                               ("SL", run["sl_rows"], run["sl_ice"], c.get("sl_price"),
                                                c.get("sl_cpk_exact"))):
                style = "ON" if sec == "ON" else "S/L"
                for i, x in enumerate(rows):
                    if not _is_dilini(x["destination"], names):
                        continue
                    bp = (x.get("liver_kg") or 0) + (x.get("gizzard_kg") or 0) + (x.get("ligi_kg") or 0)
                    parts = [("MAIN", style, x["weight_kg"], True)]
                    if bp > 0.0005:
                        parts.append(("BP", f"Li/Gi ({style})", bp, bool(run["include_bp"])))
                    for part, label, sent, priced in parts:
                        if sent <= 0.0005:
                            continue
                        kg = round(sent * (1 - (ice or 0)), 1) if basis == "NET" else round(sent, 1)
                        p = price if priced else None
                        out.append({**base, "key": f"LIVE:{run['id']}:{sec}:{i}:{part}", "style": label,
                                    "sent": round(sent, 1), "ice": ice, "kg": kg, "price": p,
                                    "value": round(kg * p, 2) if p is not None else None,
                                    "cost": round(kg * cpk, 2) if (cpk is not None and p is not None) else None,
                                    "note": "" if priced else "Li/Gi not priced on this run (by-products not included)"})
        else:
            calc_rows = c.get("rows") or []
            for i, x in enumerate(run["pork_rows"]):
                if not _is_dilini(x["destination"], names):
                    continue
                cr = calc_rows[i] if i < len(calc_rows) else {}
                ice = x.get("ice_pct") or 0
                kg = (round(cr.get("net", x["weight_kg"] * (1 - ice)), 1) if basis == "NET"
                      else round(x["weight_kg"], 1))
                cpk = cr.get("cpk_exact") or c.get("avg_cpk")
                p = x.get("price")
                out.append({**base, "key": f"LIVE:{run['id']}:PORK:{i}:MAIN", "style": x["category"] or "Pork",
                            "sent": round(x["weight_kg"], 1), "ice": ice, "kg": kg, "price": p,
                            "value": round(kg * p, 2) if p is not None else None,
                            "cost": round(kg * cpk, 2) if (cpk is not None and p is not None) else None,
                            "note": "" if p is not None else "No selling price on this cut yet"})
    return out


def sync_live():
    """Post / update / remove the Live (LD-001) lines in the Dilini ledger (one row per dispatch line — editing a
    Live run updates its row, deleting the run removes it; never posted twice). Unpriced lines wait."""
    lines = live_dispatches()
    keep = set()
    with _conn() as c:
        for x in lines:
            if x["value"] is None:
                continue
            keep.add(x["key"])
            _upsert(c, x["key"], x["date"], "LIVE", f"{x['style']} — Live {x['run_no']}", x["kg"], x["price"],
                    x["value"], 0.0, x["cost"], "")
        for r in c.execute("SELECT id, source_key FROM dilini_finance_ledger WHERE kind = 'LIVE'").fetchall():
            if r["source_key"] not in keep:
                c.execute("DELETE FROM dilini_finance_ledger WHERE id = ?", (r["id"],))
    return len(keep)


# --------------------------------------------------------------------------- #
# Dilini Farm Finance Ledger
# --------------------------------------------------------------------------- #
def _upsert(c, key, d, kind, desc, kg, price, debit, credit, cost, notes, unit=None):
    unit = _db.norm_unit(unit) if _db.is_packet(unit) else None      # NULL = kg (Packet / Egg kept)
    old = c.execute("SELECT id FROM dilini_finance_ledger WHERE source_key = ?", (key,)).fetchone()
    if old:
        c.execute("""UPDATE dilini_finance_ledger SET entry_date = ?, kind = ?, description = ?, kg = ?, price = ?,
                         debit = ?, credit = ?, cost = ?, notes = ?, unit_type = ?, updated_at = datetime('now','localtime')
                     WHERE id = ?""", (d, kind, desc, kg, price, debit, credit, cost, notes, unit, old["id"]))
    else:
        c.execute("""INSERT INTO dilini_finance_ledger (entry_date, kind, description, kg, price, debit, credit, cost,
                         source_key, notes, unit_type) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                  (d, kind, desc, kg, price, debit, credit, cost, key, notes, unit))


def set_opening(entry_date, amount, note=""):
    """Opening Balance (Rs.) carried over from the paper book; positive = Dilini Farm owes us. Blank / 0 removes it."""
    amt_txt = str(amount or "").replace(",", "").strip()
    with _conn() as c:
        if not amt_txt or float(amt_txt or 0) == 0:
            c.execute("DELETE FROM dilini_finance_ledger WHERE source_key = 'OPENING'")
            return None
        try:
            amt = float(amt_txt)
        except ValueError:
            raise ValidationError("Opening Balance must be a number.", "opening")
        d = _day(entry_date)
        _upsert(c, "OPENING", d, "OPENING", (note or "").strip() or "Opening Balance (brought forward)", None, None,
                round(amt, 2) if amt > 0 else 0.0, round(-amt, 2) if amt < 0 else 0.0, None, "")
    return amt


def get_opening():
    with _conn() as c:
        r = c.execute("SELECT * FROM dilini_finance_ledger WHERE source_key = 'OPENING'").fetchone()
    return dict(r) if r else None


def save_manual(entry_id, entry_date, kind, description, kg=None, price=None, amount=None):
    """Manual rows: (−) Cash / Bank Payment, (−) Item Return (KG × Price), (−) Deduction / Transfer,
    (+) Other Item / Charge (KG × Price or an amount)."""
    if kind not in MANUAL_KINDS:
        raise ValidationError("Choose the entry type.")
    d = _day(entry_date)
    desc = " ".join((description or "").split())
    if not desc:
        raise ValidationError("Enter the Product / Description (e.g. Cash, Bank, S/L, Aralaganvila).", "description")
    kg_v = _num(kg, "KG", "kg")
    price_v = _num(price, "Price (Rs./kg)", "price")
    amt = _num(amount, "Amount (Rs.)", "amount")
    if kind in ("RETURN", "CHARGE") and kg_v and price_v is not None:
        value = round(kg_v * price_v, 2)
    elif amt:
        value, kg_v, price_v = round(amt, 2), (kg_v if kind in ("RETURN", "CHARGE") else None), \
            (price_v if kind in ("RETURN", "CHARGE") else None)
    else:
        raise ValidationError("Enter KG and Price — or the Amount (Rs.)." if kind in ("RETURN", "CHARGE")
                              else "Enter the Amount (Rs.).", "amount")
    debit, credit = (value, 0.0) if kind == "CHARGE" else (0.0, value)
    with _conn() as c:
        if entry_id:
            old = c.execute("SELECT kind FROM dilini_finance_ledger WHERE id = ?", (entry_id,)).fetchone()
            if not old:
                raise ValidationError("That ledger entry no longer exists.")
            if old["kind"] not in MANUAL_KINDS:
                raise ValidationError("This row was posted automatically — change it at its source (Direct Loading, "
                                      "the Live run or the Opening Balance).")
            c.execute("""UPDATE dilini_finance_ledger SET entry_date = ?, kind = ?, description = ?, kg = ?, price = ?,
                             debit = ?, credit = ?, updated_at = datetime('now','localtime') WHERE id = ?""",
                      (d, kind, desc, kg_v, price_v, debit, credit, entry_id))
            return entry_id
        return c.execute("""INSERT INTO dilini_finance_ledger (entry_date, kind, description, kg, price, debit, credit)
                            VALUES (?, ?, ?, ?, ?, ?, ?)""", (d, kind, desc, kg_v, price_v, debit, credit)).lastrowid


def delete_manual(entry_id):
    with _conn() as c:
        r = c.execute("SELECT kind FROM dilini_finance_ledger WHERE id = ?", (entry_id,)).fetchone()
        if r and r["kind"] not in MANUAL_KINDS:
            raise ValidationError("This row was posted automatically — remove it at its source.")
        c.execute("DELETE FROM dilini_finance_ledger WHERE id = ?", (entry_id,))


_ORDER = "CASE kind WHEN 'OPENING' THEN 0 WHEN 'DIRECT' THEN 1 WHEN 'LIVE' THEN 2 WHEN 'CHARGE' THEN 3 ELSE 4 END"


def get_ledger(d1=None, d2=None):
    """The book in strict date order with the running Balance (recalculated every time). Returns
    (rows, opening_before_d1)."""
    with _conn() as c:
        rows = [dict(r) for r in c.execute(
            f"SELECT * FROM dilini_finance_ledger ORDER BY entry_date, {_ORDER}, id").fetchall()]
    bal, before, out = 0.0, 0.0, []
    for x in rows:
        bal = round(bal + x["debit"] - x["credit"], 2)
        x["balance"] = bal
        x["kgxp"] = kgxp(x["kg"], x["price"], x.get("unit_type"))
        x["source"] = KIND_TEXT.get(x["kind"], x["kind"])
        if d1 and x["entry_date"] < d1:
            before = bal
            continue
        if d2 and x["entry_date"] > d2:
            continue
        out.append(x)
    return out, before


def ledger_totals():
    with _conn() as c:
        r = c.execute("SELECT COALESCE(SUM(debit), 0), COALESCE(SUM(credit), 0) FROM dilini_finance_ledger").fetchone()
    return {"debit": round(r[0], 2), "credit": round(r[1], 2), "balance": round(r[0] - r[1], 2)}


# --------------------------------------------------------------------------- #
# Reports
# --------------------------------------------------------------------------- #
def _period(d1, d2):
    return (f"{d1 or 'start'} to {d2 or 'today'}")


def supply_margin(d1=None, d2=None):
    """Combined Supply & Margin Summary: Channel 1 (Direct Loading) + Channel 2 (Live LD-001) by date & product."""
    groups = {}
    for x in get_loadings(d1, d2):
        u = _db.norm_unit(x.get("unit_type_at_time"))
        k = (x["load_date"], "Direct Loading", x["product_name"], u)
        g = groups.setdefault(k, {"date": k[0], "source": k[1], "product": k[2], "unit": u, "kg": 0.0,
                                  "revenue": 0.0, "cost": 0.0})
        g["kg"] += x["kg"]
        g["revenue"] += x["line_total"]
        g["cost"] += x["kg"] * x["buying_price_at_time"]
    for x in live_dispatches(d1, d2):
        k = (x["date"], "Live (LD-001)", x["style"], _db.UNIT_KG)
        g = groups.setdefault(k, {"date": k[0], "source": k[1], "product": k[2], "unit": _db.UNIT_KG, "kg": 0.0,
                                  "revenue": 0.0, "cost": 0.0, "unpriced": 0})
        g["kg"] += x["kg"]
        if x["value"] is None:
            g["unpriced"] = g.get("unpriced", 0) + 1
        else:
            g["revenue"] += x["value"]
            g["cost"] += x["cost"] or 0
    rows = []
    for g in sorted(groups.values(), key=lambda g: (g["date"], g["source"], g["product"])):
        g = {**g, "kg": round(g["kg"], 1 if not _db.is_packet(g["unit"]) else 0), "revenue": round(g["revenue"], 2),
             "cost": round(g["cost"], 2)}
        g["qty"] = _qty_text(g["kg"], g["unit"])
        g["profit"] = round(g["revenue"] - g["cost"], 2)
        g["margin"] = round(g["profit"] / g["revenue"] * 100, 2) if g["revenue"] else None
        rows.append(g)
    tot = lambda src, k: round(sum(r[k] for r in rows if r["date"] != "TOTAL" and (src is None or r["source"] == src)), 2)
    qt = lambda src, pkt: round(sum(r["kg"] for r in rows if r["date"] != "TOTAL" and (src is None or r["source"] == src)
                                    and _db.is_packet(r["unit"]) == pkt), 3)
    if rows:
        rows.append({"date": "TOTAL", "source": "", "product": f"{len(rows)} line(s)",
                     "qty": _db.fmt_unit_totals(qt(None, False), qt(None, True), zero="0.0 kg"),
                     "revenue": tot(None, "revenue"), "cost": tot(None, "cost"), "profit": tot(None, "profit"),
                     "margin": round(tot(None, "profit") / tot(None, "revenue") * 100, 2) if tot(None, "revenue")
                     else None, "_subtotal": True})
    # by product (both channels)
    byp = {}
    for r in rows:
        if r.get("_subtotal"):
            continue
        b = byp.setdefault((r["product"], r["source"], r["unit"]), {"product": r["product"], "source": r["source"],
                                                                    "unit": r["unit"], "kg": 0.0,
                                                                    "revenue": 0.0, "cost": 0.0, "profit": 0.0})
        for k in ("kg", "revenue", "cost", "profit"):
            b[k] += r[k]
    prod = [dict(v, kg=round(v["kg"], 1), qty=_qty_text(v["kg"], v["unit"]), revenue=round(v["revenue"], 2),
                 cost=round(v["cost"], 2), profit=round(v["profit"], 2)) for v in sorted(byp.values(), key=lambda v: (v["source"], v["product"]))]
    unpriced = sum(1 for x in live_dispatches(d1, d2) if x["value"] is None)
    return {"title": "Dilini Farm — Combined Supply & Margin Summary",
            "subtitle": f"{SHOP_CODE} · {_period(d1, d2)}",
            "columns": [("date", "Date", "date", 11), ("source", "Source", "text", 16),
                        ("product", "Product / Style", "text", 22), ("qty", "Qty Sent", "qty", 12),
                        ("revenue", "Revenue (Rs.)", "money", 14), ("cost", "Buying Cost (Rs.)", "money", 14),
                        ("profit", "Net Profit (Rs.)", "money", 14), ("margin", "Margin %", "pct", 9)],
            "rows": rows,
            "summary": [("Direct Loading — Total Weight (kg)", qt("Direct Loading", False), "kg"),
                        ("Direct Loading — Total Packets (pkt)", int(round(qt("Direct Loading", True))), "int"),
                        ("Live (LD-001) KG", qt("Live (LD-001)", False), "kg"),
                        ("Total Revenue", tot(None, "revenue"), "money"),
                        ("Buying Cost", tot(None, "cost"), "money"),
                        ("Net Profit from Dilini Farm", tot(None, "profit"), "money")],
            "tables": [("By product (both channels)", {
                "columns": [("product", "Product / Style", "text", 22), ("source", "Source", "text", 16),
                            ("qty", "Qty Sent", "qty", 12), ("revenue", "Revenue (Rs.)", "money", 14),
                            ("cost", "Buying Cost (Rs.)", "money", 14), ("profit", "Net Profit (Rs.)", "money", 14)],
                "rows": prod, "summary": []})],
            "note": "Direct Loading cost = quantity (kg or packets) × buying price saved on the line. Live (LD-001) cost = KG × the run's "
                    "cost price per kg (ON / S/L / Pork cut). Live KG = "
                    + BASIS[get_setting("live_basis", "NET")].lower() + "."
                    + (f" {unpriced} Live line(s) have no selling price yet and are not in the revenue." if unpriced
                       else ""),
            "empty": "Nothing was sent to Dilini Farm in this period."}


def _qty_text(v, unit):
    """'12.5 kg' / '40 pkt' for report rows (kg and packets never summed into one number)."""
    return f"{round(v or 0):,d} pkt" if _db.is_packet(unit) else f"{v or 0:,.1f} kg"


def statement(d1=None, d2=None):
    """Dilini Farm Account Statement (book style): opening balance, every row with its balance, period totals,
    closing balance due."""
    rows, before = get_ledger(d1, d2)
    out = []
    if d1:
        out.append({"date": d1, "desc": "Balance brought forward", "kgxp": "", "debit": None, "credit": None,
                    "balance": before, "_tag": "bold"})
    for x in rows:
        out.append({"date": x["entry_date"], "desc": x["description"], "kgxp": x["kgxp"],
                    "debit": x["debit"] or None, "credit": x["credit"] or None, "balance": x["balance"],
                    "source": x["source"]})
    moves = [x for x in rows if x["kind"] != "OPENING"]          # the book's opening balance is not a period debit
    opening = round(before + sum(x["debit"] - x["credit"] for x in rows if x["kind"] == "OPENING"), 2)
    deb = round(sum(x["debit"] for x in moves), 2)
    cre = round(sum(x["credit"] for x in moves), 2)
    closing = rows[-1]["balance"] if rows else before
    if rows or d1:
        out.append({"date": "TOTAL", "desc": "Period totals (excl. opening) / closing balance due", "kgxp": "",
                    "debit": deb,
                    "credit": cre, "balance": closing, "_subtotal": True})
    info = shop_info()
    return {"title": f"{info['name']} ({SHOP_CODE}) — Account Statement", "subtitle": _period(d1, d2),
            "columns": [("date", "Date", "date", 11), ("desc", "Product / Description", "text", 30),
                        ("kgxp", "Qty × Price", "text", 16), ("debit", "(+) They Owe Us (Rs.)", "money", 16),
                        ("credit", "(−) Payments & Returns (Rs.)", "money", 18), ("balance", "Balance (Rs.)", "money", 16)],
            "rows": out,
            "summary": [("Opening Balance", opening, "money"), ("(+) Period Debits", deb, "money"),
                        ("(−) Period Credits", cre, "money"), ("Closing Balance Due", closing, "money")],
            "note": "Balance = previous balance + (+) They Owe Us − (−) Payments & Returns, in date order.",
            "empty": "No ledger rows in this period."}


def export_xlsx(res, path):
    import reports
    reports._require()
    from openpyxl import Workbook
    import clean_report
    wb = Workbook()
    ws = wb.active
    ws.title = clean_report.sheet_title("Dilini Farm")
    clean_report.write_sheet(ws, "Dinith Farm — " + res["title"], [("Period", res["subtitle"])], res)
    try:
        wb.save(path)
    except PermissionError:
        raise ValidationError("Can't save the file — is it open in Excel? Close it and try again.")
    return path
