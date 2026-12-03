"""Live module — Pork Processing (two linked stages). Data layer + calculation engines.

Isolation
---------
* Only additive `live_pork_*` tables (plus Pork keys in live_settings). Chicken Processing, Live Supplier Finance
  rules, the Live Day-End rules, Farm, Own Shops, Wholesale, Inventory, Billing, Finance, Payroll and Dilini Farm are
  not changed. live_db.py is used read-only for its connection, number checks, supplier / farm registry and the
  Live Day lock check (a pork record can't be added to / removed from a closed Live Day).
* The one optional write outside live_pork_*: when "Post to Supplier Finance" is ticked, an intake adds an ordinary
  (+) purchase line (KG × Rate) to that supplier's Live Supplier Finance ledger (live_supplier_ledger) — the same kind
  of line you can add by hand there. Deleting the intake removes that line.

Tables
------
live_pork_stock       one row per stock item: Leg · Shoulder · Loin · Head (primary) and P/C/L · Nukal · Fat (cuts):
                      kg on hand, weighted-average stock cost (Rs./kg) and the current selling price (Rs./kg)
live_pork_moves       every stock movement (in / out) with the balance and average cost before and after (snapshot)
live_pork_intake      Stage 1 — animal intake (PI-2026-001): live kg × rate, direct intake costs, removal % used,
                      primary meat kg, base cost / kg, Leg / Shoulder / Loin / Head kg
live_pork_cutting     Stage 2 — one cutting batch (PC-2026-001): source part, gross kg issued, source cost / kg,
                      water-loss % used, outputs, waste, variance + operator note, credits, P/C/L cost / kg, prices
live_pork_sales       direct sales from stock (PS-2026-001): buyer, kg, price, revenue, cost / kg at sale, profit
live_pork_adjustments opening stock / count corrections (PA-2026-001) with a reason
live_pork_price_log   every selling-price change (old → new)

Stock cost: weighted average per item. A stock-in adds kg at its cost; a stock-out takes kg at the average cost of
that moment (saved on the record). Deleting a record restores the exact balance saved before it — allowed only while
it is the latest movement of each item it touched, so later records never change.
"""
from datetime import date

import live_db as ldb
from database import ValidationError

PRIMARY = ("Leg", "Shoulder", "Loin", "Head")
CUTS = ("P/C/L", "Nukal", "Fat")
ITEMS = PRIMARY + CUTS
WASTE = ("Return Mass", "P/F")
PRICE_ORDER = ("Head", "Loin", "Shoulder", "Leg")          # suggested: Head < Loin < Shoulder < Leg
SETTING_DEFAULTS = {"pork_removal_pct": 25.0, "pork_water_loss_pct": 2.5, "pork_variance_tol_kg": 0.05,
                    "pork_nukal_rate": 200.0, "pork_fat_rate": 300.0}
ALLOC_TOL = 0.01          # (older intakes) Leg + Shoulder + Loin + Head had to equal the primary meat kg
THREE_PARTS = ("Leg", "Loin", "Shoulder")   # the 3-part allocation; Head is entered and compared separately
HEAD_TOL = 0.001          # |Head Difference| above this → review warning before saving (weights are never adjusted)
KG_EPS = 0.0005


def _conn():
    return ldb._conn()


def init():
    with _conn() as c:
        c.executescript("""
            CREATE TABLE IF NOT EXISTS live_pork_stock (
                item         TEXT    PRIMARY KEY,
                stage        TEXT    NOT NULL CHECK (stage IN ('PRIMARY', 'CUT')),
                sort_order   INTEGER NOT NULL DEFAULT 0,
                kg           REAL    NOT NULL DEFAULT 0,
                avg_cost     REAL    NOT NULL DEFAULT 0,
                sell_price   REAL,
                updated_at   TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
            );
            CREATE TABLE IF NOT EXISTS live_pork_moves (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                item         TEXT    NOT NULL,
                move_date    TEXT    NOT NULL,
                kind         TEXT    NOT NULL,          -- INTAKE / ISSUE / CUT_OUT / SALE / ADJUST
                ref_type     TEXT    NOT NULL,          -- intake / cutting / sale / adjust
                ref_id       INTEGER NOT NULL,
                ref_no       TEXT    NOT NULL DEFAULT '',
                kg_in        REAL    NOT NULL DEFAULT 0,
                kg_out       REAL    NOT NULL DEFAULT 0,
                unit_cost    REAL    NOT NULL DEFAULT 0,
                kg_before    REAL    NOT NULL,
                cost_before  REAL    NOT NULL,
                kg_after     REAL    NOT NULL,
                cost_after   REAL    NOT NULL,
                created_at   TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
            );
            CREATE INDEX IF NOT EXISTS idx_live_pork_moves ON live_pork_moves(item, id);
            CREATE INDEX IF NOT EXISTS idx_live_pork_moves_ref ON live_pork_moves(ref_type, ref_id);
            CREATE TABLE IF NOT EXISTS live_pork_intake (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                intake_no       TEXT    NOT NULL UNIQUE,
                intake_date     TEXT    NOT NULL,
                supplier_id     INTEGER,
                supplier_name   TEXT    NOT NULL,
                farm_id         INTEGER,
                farm_name       TEXT    NOT NULL DEFAULT '',
                animals         INTEGER NOT NULL CHECK (animals > 0),
                live_kg         REAL    NOT NULL CHECK (live_kg > 0),
                rate            REAL    NOT NULL CHECK (rate >= 0),
                purchase_cost   REAL    NOT NULL,
                transport       REAL    NOT NULL DEFAULT 0,
                labor           REAL    NOT NULL DEFAULT 0,
                other           REAL    NOT NULL DEFAULT 0,
                direct_costs    REAL    NOT NULL DEFAULT 0,
                total_cost      REAL    NOT NULL,
                removal_pct     REAL    NOT NULL,
                removed_kg      REAL    NOT NULL,
                meat_kg         REAL    NOT NULL,
                base_cpk_purchase REAL  NOT NULL,       -- purchase cost ÷ meat kg (before direct intake costs)
                base_cpk        REAL    NOT NULL,       -- (purchase + direct) ÷ meat kg — the stock-in cost
                leg_kg          REAL    NOT NULL DEFAULT 0,
                shoulder_kg     REAL    NOT NULL DEFAULT 0,
                loin_kg         REAL    NOT NULL DEFAULT 0,
                head_kg         REAL    NOT NULL DEFAULT 0,
                notes           TEXT    NOT NULL DEFAULT '',
                ledger_id       INTEGER,
                created_at      TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
            );
            CREATE TABLE IF NOT EXISTS live_pork_cutting (
                id               INTEGER PRIMARY KEY AUTOINCREMENT,
                cut_no           TEXT    NOT NULL UNIQUE,
                cut_date         TEXT    NOT NULL,
                source_item      TEXT    NOT NULL,
                gross_kg         REAL    NOT NULL CHECK (gross_kg > 0),
                source_cpk       REAL    NOT NULL,
                source_cost      REAL    NOT NULL,
                cut_expenses     REAL    NOT NULL DEFAULT 0,
                water_pct        REAL    NOT NULL,
                water_kg         REAL    NOT NULL,
                net_expected_kg  REAL    NOT NULL,
                pcl_kg           REAL    NOT NULL,
                nukal_kg         REAL    NOT NULL DEFAULT 0,
                fat_kg           REAL    NOT NULL DEFAULT 0,
                return_kg        REAL    NOT NULL DEFAULT 0,
                pf_kg            REAL    NOT NULL DEFAULT 0,
                saleable_kg      REAL    NOT NULL,
                waste_kg         REAL    NOT NULL,
                outputs_kg       REAL    NOT NULL,
                diff_kg          REAL    NOT NULL,
                unexplained_kg   REAL    NOT NULL,
                variance_tol_kg  REAL    NOT NULL,
                variance_flag    INTEGER NOT NULL DEFAULT 0,
                variance_note    TEXT    NOT NULL DEFAULT '',
                nukal_rate       REAL    NOT NULL DEFAULT 0,
                fat_rate         REAL    NOT NULL DEFAULT 0,
                nukal_credit     REAL    NOT NULL DEFAULT 0,
                fat_credit       REAL    NOT NULL DEFAULT 0,
                base_pcl_cpk     REAL    NOT NULL,      -- source cost ÷ P/C/L kg (before credits / expenses)
                pcl_cpk_before_exp REAL  NOT NULL,      -- (source cost − credits) ÷ P/C/L kg
                net_pcl_cost     REAL    NOT NULL,      -- source cost + expenses − credits
                pcl_cpk          REAL    NOT NULL,      -- Net P/C/L cost per kg (the P/C/L stock-in cost)
                pcl_sell         REAL,                  -- selling prices at the time (snapshot)
                nukal_sell       REAL,
                fat_sell         REAL,
                pcl_revenue      REAL,
                pcl_profit       REAL,                  -- (P/C/L selling price − P/C/L cost/kg) × P/C/L kg
                notes            TEXT    NOT NULL DEFAULT '',
                created_at       TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
            );
            CREATE TABLE IF NOT EXISTS live_pork_sales (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                sale_no     TEXT    NOT NULL UNIQUE,
                sale_date   TEXT    NOT NULL,
                item        TEXT    NOT NULL,
                stage       TEXT    NOT NULL,
                buyer       TEXT    NOT NULL DEFAULT '',
                kg          REAL    NOT NULL CHECK (kg > 0),
                price       REAL    NOT NULL CHECK (price >= 0),
                revenue     REAL    NOT NULL,
                cost_pk     REAL    NOT NULL,            -- stock cost / kg at the moment of sale (snapshot)
                cost        REAL    NOT NULL,
                profit      REAL    NOT NULL,
                notes       TEXT    NOT NULL DEFAULT '',
                created_at  TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
            );
            CREATE TABLE IF NOT EXISTS live_pork_adjustments (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                adj_no      TEXT    NOT NULL UNIQUE,
                adj_date    TEXT    NOT NULL,
                item        TEXT    NOT NULL,
                kg_change   REAL    NOT NULL,
                unit_cost   REAL    NOT NULL DEFAULT 0,
                value       REAL    NOT NULL DEFAULT 0,
                reason      TEXT    NOT NULL,
                created_at  TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
            );
            CREATE TABLE IF NOT EXISTS live_pork_price_log (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                item        TEXT    NOT NULL,
                old_price   REAL,
                new_price   REAL,
                changed_at  TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
            );
        """)
        cols = {r[1] for r in c.execute("PRAGMA table_info(live_pork_intake)")}
        for col, typ in (("alloc_method", "TEXT NOT NULL DEFAULT 'FOUR_PART'"),   # older: 4 parts = meat kg
                         ("allocated3_kg", "REAL"),        # Leg + Loin + Shoulder
                         ("remaining_kg", "REAL"),         # Primary Meat − (Leg + Loin + Shoulder)
                         ("head_diff_kg", "REAL"),         # Remaining − Head Amount
                         # Total Cost ÷ (Leg + Loin + Shoulder) and its difference vs Base Meat Cost / kg (display
                         # only — stock is still valued at the Base Meat Cost / kg)
                         ("primary_part_allocation_cost_per_kg", "REAL"),
                         ("base_vs_allocation_cost_diff", "REAL")):
            if col not in cols:
                c.execute(f"ALTER TABLE live_pork_intake ADD COLUMN {col} {typ}")
        for i, it in enumerate(ITEMS):
            c.execute("INSERT OR IGNORE INTO live_pork_stock (item, stage, sort_order) VALUES (?, ?, ?)",
                      (it, "PRIMARY" if it in PRIMARY else "CUT", i))


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _num(v, label, field, required=False):
    return ldb._num(v, label, field, required=required)


def _kg(v, label, field, required=False):
    x = _num(v, label, field, required)
    return round(x, 3) if x is not None else None


def _date(d, field="date"):
    d = (d or "").strip()
    try:
        day = date.fromisoformat(d)
    except ValueError:
        raise ValidationError("Date must be a real date (YYYY-MM-DD).", field)
    if day > date.today():
        raise ValidationError(f"Date ({d}) can't be in the future.", field)
    return d


def _clean(s):
    return " ".join((s or "").split())


def _next_no(c, table, col, prefix, d):
    yr = d[:4]
    n = 0
    for (no,) in c.execute(f"SELECT {col} FROM {table} WHERE {col} LIKE ?", (f"{prefix}-{yr}-%",)):
        t = no.split("-")[-1]
        if t.isdigit():
            n = max(n, int(t))
    return f"{prefix}-{yr}-{n + 1:03d}"


def default_date():
    return ldb.open_date()


# --------------------------------------------------------------------------- #
# Settings (Live Settings › Pork Processing)
# --------------------------------------------------------------------------- #
def get_settings():
    with _conn() as c:
        rows = {r[0]: r[1] for r in c.execute("SELECT key, value FROM live_settings WHERE key LIKE 'pork_%'")}
    out = dict(SETTING_DEFAULTS)
    for k in SETTING_DEFAULTS:
        try:
            if rows.get(k) not in (None, ""):
                out[k] = float(rows[k])
        except ValueError:
            pass
    return out


def save_settings(removal_pct, water_pct, tol_kg, nukal_rate, fat_rate):
    vals = {"pork_removal_pct": _num(removal_pct, "Removal %", "removal", True),
            "pork_water_loss_pct": _num(water_pct, "Pork Cutting Water-Loss %", "water", True),
            "pork_variance_tol_kg": _num(tol_kg, "Variance tolerance (kg)", "tol", True),
            "pork_nukal_rate": _num(nukal_rate, "Nukal recovery rate", "nukal", True),
            "pork_fat_rate": _num(fat_rate, "Fat recovery rate", "fat", True)}
    if not 0 <= vals["pork_removal_pct"] < 100:
        raise ValidationError("Removal % must be from 0 to below 100.", "removal")
    if not 0 <= vals["pork_water_loss_pct"] < 50:
        raise ValidationError("Water-Loss % must be from 0 to below 50.", "water")
    if vals["pork_variance_tol_kg"] > 5:
        raise ValidationError("Variance tolerance must be 5 kg or less.", "tol")
    with _conn() as c:
        for k, v in vals.items():
            c.execute("INSERT OR REPLACE INTO live_settings (key, value) VALUES (?, ?)", (k, f"{v:g}"))
    return vals


# --------------------------------------------------------------------------- #
# Stock (weighted average) + movements
# --------------------------------------------------------------------------- #
def get_stock():
    with _conn() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM live_pork_stock ORDER BY sort_order")]
    for r in rows:
        r["value"] = round(r["kg"] * r["avg_cost"], 2)
        r["margin_pk"] = (r["sell_price"] - r["avg_cost"]) if (r["sell_price"] is not None and r["kg"] > KG_EPS) \
            else None
        r["sell_value"] = round(r["kg"] * r["sell_price"], 2) if r["sell_price"] is not None else None
    return rows


def stock_item(item):
    return next((r for r in get_stock() if r["item"] == item), None)


def _stock(c, item):
    r = c.execute("SELECT * FROM live_pork_stock WHERE item = ?", (item,)).fetchone()
    if not r:
        raise ValidationError(f"Unknown Pork stock item '{item}'.", "item")
    return r


def _move(c, item, d, kind, ref_type, ref_id, ref_no, kg_in=0.0, kg_out=0.0, unit_cost=None):
    """Apply one movement; returns the unit cost used (the average cost for a stock-out)."""
    s = _stock(c, item)
    kb, cb = s["kg"], s["avg_cost"]
    if kg_in > 0:
        ka = round(kb + kg_in, 3)
        ca = (kb * cb + kg_in * unit_cost) / (kb + kg_in) if kb + kg_in > 0 else unit_cost
        uc = unit_cost
    else:
        if kg_out > kb + KG_EPS:
            raise ValidationError(f"Only {kb:,.3f} kg of {item} is in stock — you can't take {kg_out:,.3f} kg.", "kg")
        ka = round(kb - kg_out, 3)
        if ka < KG_EPS:
            ka = 0.0
        ca = cb
        uc = cb
    c.execute("""INSERT INTO live_pork_moves (item, move_date, kind, ref_type, ref_id, ref_no, kg_in, kg_out, unit_cost,
                     kg_before, cost_before, kg_after, cost_after) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
              (item, d, kind, ref_type, ref_id, ref_no, kg_in, kg_out, uc, kb, cb, ka, ca))
    c.execute("UPDATE live_pork_stock SET kg = ?, avg_cost = ?, updated_at = datetime('now','localtime') "
              "WHERE item = ?", (ka, ca, item))
    return uc


def _reverse(c, ref_type, ref_id, what):
    """Undo a record's movements — only while each is still the latest movement of its item."""
    moves = c.execute("SELECT * FROM live_pork_moves WHERE ref_type = ? AND ref_id = ? ORDER BY id DESC",
                      (ref_type, ref_id)).fetchall()
    for m in moves:
        later = c.execute("SELECT ref_no FROM live_pork_moves WHERE item = ? AND id > ? ORDER BY id",
                          (m["item"], m["id"])).fetchall()
        later = [x[0] for x in later if x[0] != m["ref_no"]]
        if later:
            raise ValidationError(f"{what} can't be deleted: later {m['item']} stock records exist "
                                  f"({', '.join(later[:5])}{' …' if len(later) > 5 else ''}). Delete those first "
                                  "(newest first) so no saved cost changes.")
    for m in moves:
        c.execute("UPDATE live_pork_stock SET kg = ?, avg_cost = ?, updated_at = datetime('now','localtime') "
                  "WHERE item = ?", (m["kg_before"], m["cost_before"], m["item"]))
        c.execute("DELETE FROM live_pork_moves WHERE id = ?", (m["id"],))


def get_moves(item=None, date_from=None, date_to=None):
    sql, p = "SELECT * FROM live_pork_moves WHERE 1 = 1", []
    if item:
        sql += " AND item = ?"
        p.append(item)
    if date_from:
        sql += " AND move_date >= ?"
        p.append(date_from)
    if date_to:
        sql += " AND move_date <= ?"
        p.append(date_to)
    with _conn() as c:
        return [dict(r) for r in c.execute(sql + " ORDER BY id", p)]


# ---- selling prices ---- #
def price_order_warnings(prices):
    """prices: {item: price or None}. Warn when the set primary prices break Head < Loin < Shoulder < Leg."""
    have = [(it, prices.get(it)) for it in PRICE_ORDER if prices.get(it) is not None]
    out = []
    for (a, pa), (b, pb) in zip(have, have[1:]):
        if not pa < pb:
            out.append(f"{a} (Rs. {pa:,.2f}) should be below {b} (Rs. {pb:,.2f})")
    return out


def set_sell_price(item, price, check_only=False):
    """Change an item's selling price (Rs./kg). Returns the price-order warnings (the change is still allowed)."""
    p = _num(price, f"{item} Selling Price (Rs./kg)", "price")
    with _conn() as c:
        s = _stock(c, item)
        prices = {r["item"]: r["sell_price"] for r in c.execute("SELECT item, sell_price FROM live_pork_stock")}
        prices[item] = p
        warns = price_order_warnings(prices) if item in PRIMARY else []
        if check_only:
            return warns
        if s["sell_price"] != p:
            c.execute("UPDATE live_pork_stock SET sell_price = ?, updated_at = datetime('now','localtime') "
                      "WHERE item = ?", (p, item))
            c.execute("INSERT INTO live_pork_price_log (item, old_price, new_price) VALUES (?, ?, ?)",
                      (item, s["sell_price"], p))
    return warns


def get_price_log(limit=200):
    with _conn() as c:
        return [dict(r) for r in c.execute("SELECT * FROM live_pork_price_log ORDER BY id DESC LIMIT ?", (limit,))]


# --------------------------------------------------------------------------- #
# Stage 1 — Animal Intake & primary allocation
# --------------------------------------------------------------------------- #
def calc_intake(p):
    """p: live_kg, rate, transport, labor, other, removal_pct (percent), parts {Leg: kg, …}."""
    r = {"live_kg": p["live_kg"], "rate": p["rate"], "removal_pct": p["removal_pct"]}
    r["purchase_cost"] = round(p["live_kg"] * p["rate"], 2)
    r["direct_costs"] = round(p["transport"] + p["labor"] + p["other"], 2)
    r["total_cost"] = round(r["purchase_cost"] + r["direct_costs"], 2)
    r["removed_kg"] = round(p["live_kg"] * p["removal_pct"] / 100.0, 3)
    r["meat_kg"] = round(p["live_kg"] - r["removed_kg"], 3)
    r["base_cpk_purchase"] = r["purchase_cost"] / r["meat_kg"] if r["meat_kg"] > 0 else None
    r["base_cpk"] = r["total_cost"] / r["meat_kg"] if r["meat_kg"] > 0 else None
    parts = {k: (p["parts"].get(k) or 0.0) for k in PRIMARY}
    r["parts"] = parts
    # 3-part allocation (Leg + Loin + Shoulder); Head is a separate, manually entered amount compared to the remainder
    r["allocated_kg"] = round(sum(parts[k] for k in THREE_PARTS), 3)
    r["remaining_kg"] = round(r["meat_kg"] - r["allocated_kg"], 3)
    r["head_kg"] = round(parts["Head"], 3)
    r["head_diff_kg"] = round(r["remaining_kg"] - r["head_kg"], 3)
    r["head_kind"], r["head_status"] = head_status(r["head_diff_kg"])
    r["head_match"] = r["head_kind"] == "zero"
    r["part_cost"] = {k: round(v * (r["base_cpk"] or 0), 2) for k, v in parts.items()}
    r["stock_kg"] = round(r["allocated_kg"] + r["head_kg"], 3)
    r["alloc_cpk"], r["alloc_diff"] = alloc_cost(r["total_cost"], r["base_cpk"], r["allocated_kg"])
    return r


def alloc_cost(total_cost, base_cpk, allocated_kg):
    """Primary Part Allocation Cost / kg = Total Cost (Purchase + Direct Intake Costs — the same numerator as the
    Base Meat Cost) ÷ (Leg + Loin + Shoulder) kg; and its difference vs the Base Meat Cost / kg.
    (None, None) when nothing is allocated."""
    if not allocated_kg or allocated_kg <= 0 or base_cpk is None:
        return None, None
    a = total_cost / allocated_kg
    return a, a - base_cpk


def sgn_rs(v):
    """+Rs. 153.16/kg · -Rs. 12.40/kg · Rs. 0.00/kg (explicit sign, 2 decimals)."""
    if v is None:
        return "—"
    v = round(v, 2)
    return "Rs. 0.00/kg" if v == 0 else f"{'+' if v > 0 else '-'}Rs. {abs(v):,.2f}/kg"


def alloc_cost_note(r):
    """Plain-language label for the Cost Difference."""
    d = r.get("alloc_diff")
    if d is None:
        return "enter Leg / Loin / Shoulder kg"
    if round(d, 2) == 0:
        return "same as the Base Meat Cost"
    word = "higher" if d > 0 else "lower"
    return (f"Rs. {abs(d):,.2f}/kg {word} when the cost is spread only over Leg + Loin + Shoulder "
            f"({r['allocated_kg']:,.3f} kg) instead of the full Primary Meat Weight ({r['meat_kg']:,.3f} kg)")


def sgn(v):
    """+63.000 / -5.000 / 0.000 (explicit sign, 3 decimals)."""
    v = round(v or 0.0, 3)
    return "0.000" if abs(v) < 0.0005 else f"{v:+,.3f}"


def head_status(diff):
    """('pos' | 'zero' | 'neg', label) for Head Difference = Remaining − Head Amount."""
    d = round(diff or 0.0, 3)
    if abs(d) <= HEAD_TOL:
        return "zero", "Zero (0.000 kg): Head amount matches the remaining unallocated weight."
    if d > 0:
        return "pos", f"Positive ({sgn(d)} kg): Unaccounted weight remains beyond the entered Head amount."
    return "neg", f"Negative ({sgn(d)} kg): Entered Head amount exceeds the remaining unallocated weight."


def calc_from_row(row):
    """Rebuild the step-by-step figures of a SAVED intake from its snapshot (older intakes: derived the same way)."""
    r = {k: row[k] for k in ("live_kg", "rate", "removal_pct", "purchase_cost", "direct_costs", "total_cost",
                             "removed_kg", "meat_kg", "base_cpk_purchase", "base_cpk")}
    r["parts"] = {k: row[k.lower() + "_kg"] or 0.0 for k in PRIMARY}
    alloc = row.get("allocated3_kg")
    r["allocated_kg"] = round(alloc if alloc is not None else sum(r["parts"][k] for k in THREE_PARTS), 3)
    rem = row.get("remaining_kg")
    r["remaining_kg"] = round(rem if rem is not None else r["meat_kg"] - r["allocated_kg"], 3)
    r["head_kg"] = round(r["parts"]["Head"], 3)
    hd = row.get("head_diff_kg")
    r["head_diff_kg"] = round(hd if hd is not None else r["remaining_kg"] - r["head_kg"], 3)
    r["head_kind"], r["head_status"] = head_status(r["head_diff_kg"])
    r["head_match"] = r["head_kind"] == "zero"
    r["part_cost"] = {k: round(v * (r["base_cpk"] or 0), 2) for k, v in r["parts"].items()}
    r["stock_kg"] = round(r["allocated_kg"] + r["head_kg"], 3)
    r["alloc_method"] = row.get("alloc_method") or "FOUR_PART"
    if row.get("primary_part_allocation_cost_per_kg") is not None:          # saved snapshot
        r["alloc_cpk"] = row["primary_part_allocation_cost_per_kg"]
        r["alloc_diff"] = row.get("base_vs_allocation_cost_diff")
    else:                                                                    # older intake: from its saved figures
        r["alloc_cpk"], r["alloc_diff"] = alloc_cost(r["total_cost"], r["base_cpk"], r["allocated_kg"])
    return r


def intake_steps(r, p=None):
    """Step-by-step lines [(step, value text, note)] for the screen."""
    f = lambda v: "—" if v is None else f"{v:,.2f}"           # noqa: E731
    lines = [("Total Live Weight (kg)", f"{r['live_kg']:,.3f}", ""),
             ("× Live Buying Rate (Rs./kg)", f(r["rate"]), ""),
             ("= Animal Purchase Cost (Rs.)", f(r["purchase_cost"]), f"{r['live_kg']:,.3f} × {r['rate']:,.2f}"),
             ("+ Direct Intake Costs (Rs.)", f(r["direct_costs"]), "transport + intake labor + other"),
             ("= Total Intake Cost (Rs.)", f(r["total_cost"]), ""),
             (f"− Removal {r['removal_pct']:g}% (kg)", f"{r['removed_kg']:,.3f}", f"{r['live_kg']:,.3f} × "
                                                                                  f"{r['removal_pct']:g}%"),
             ("= Primary Meat Weight (kg)", f"{r['meat_kg']:,.3f}", f"{100 - r['removal_pct']:g}% of live weight"),
             ("Base meat cost / kg — purchase only", f(r["base_cpk_purchase"]),
              f"{r['purchase_cost']:,.2f} ÷ {r['meat_kg']:,.3f}"),
             ("Initial Base Meat Cost / kg (stock cost)", f(r["base_cpk"]),
              f"({r['purchase_cost']:,.2f} + {r['direct_costs']:,.2f}) ÷ {r['meat_kg']:,.3f}")]
    lines.append(("Primary Meat Weight (kg)", f"{r['meat_kg']:,.3f}", "start of the allocation"))
    for k in THREE_PARTS:
        lines.append((f"{k} (kg)", f"{r['parts'][k]:,.3f}", f"→ {k} stock · Rs. {r['part_cost'][k]:,.2f}"))
    lines.append(("Allocated (Leg + Loin + Shoulder) (kg)", f"{r['allocated_kg']:,.3f}",
                  " + ".join(f"{r['parts'][k]:,.3f}" for k in THREE_PARTS)))
    lines.append(("Base Meat Cost (Rs./kg)", f(r["base_cpk"]),
                  f"{r['total_cost']:,.2f} ÷ {r['meat_kg']:,.3f} (Primary Meat Weight)"))
    lines.append(("Primary Part Allocation Cost (Rs./kg)", f(r.get("alloc_cpk")),
                  f"{r['total_cost']:,.2f} ÷ {r['allocated_kg']:,.3f} (Leg + Loin + Shoulder)"
                  if r.get("alloc_cpk") is not None else "— (no Leg / Loin / Shoulder kg yet)"))
    lines.append(("Cost Difference (Rs./kg)", sgn_rs(r.get("alloc_diff")), alloc_cost_note(r)))
    lines.append(("Remaining / Unallocated (kg)", sgn(r["remaining_kg"]),
                  f"{r['meat_kg']:,.3f} − {r['allocated_kg']:,.3f}"
                  + ("  (over-allocated)" if r["remaining_kg"] < -0.0005 else "")))
    lines.append(("Head Amount (kg)", f"{r['head_kg']:,.3f}", f"→ Head stock · Rs. {r['part_cost']['Head']:,.2f}"))
    lines.append(("Head Difference (kg)", sgn(r["head_diff_kg"]), r["head_status"]))
    return lines


def _intake_params(h):
    s = get_settings()
    p = {"date": _date(h.get("date")),
         "supplier_name": _clean(h.get("supplier")),
         "farm_id": h.get("farm_id"),
         "animals": ldb._int(h.get("animals"), "Animal Count", "animals", required=True, minimum=1),
         "live_kg": _kg(h.get("live_kg"), "Total Live Weight (kg)", "live_kg", True),
         "rate": _num(h.get("rate"), "Live Buying Rate (Rs./kg)", "rate", True),
         "transport": _num(h.get("transport"), "Transport (Rs.)", "transport") or 0.0,
         "labor": _num(h.get("labor"), "Intake Labor (Rs.)", "labor") or 0.0,
         "other": _num(h.get("other"), "Other Direct Intake Costs (Rs.)", "other") or 0.0,
         "notes": _clean(h.get("notes"))}
    rp = h.get("removal_pct")
    p["removal_pct"] = s["pork_removal_pct"] if rp in (None, "") else _num(rp, "Removal %", "removal_pct", True)
    if not 0 <= p["removal_pct"] < 100:
        raise ValidationError("Removal % must be from 0 to below 100.", "removal_pct")
    if not p["live_kg"]:
        raise ValidationError("Total Live Weight must be more than 0.", "live_kg")
    p["parts"] = {k: (_kg(h.get(k.lower()), f"{k} kg", k.lower()) or 0.0) for k in PRIMARY}
    return p


def preview_intake(h):
    """Live calculation for the form (no validation of the supplier / allocation)."""
    p = _intake_params(h)
    return calc_intake(p)


def next_intake_no(d=None):
    with _conn() as c:
        return _next_no(c, "live_pork_intake", "intake_no", "PI", d or default_date())


def save_intake(h, post_ledger=True):
    p = _intake_params(h)
    if not p["supplier_name"]:
        raise ValidationError("Choose the Live Supplier.", "supplier")
    r = calc_intake(p)
    # the true physical weights are saved as entered — never adjusted; a Head Difference only needs the operator's
    # review (the screen asks before saving)
    if r["stock_kg"] <= 0:
        raise ValidationError("Enter the Leg, Loin, Shoulder and / or Head Amount kg.", "leg")
    with _conn() as c:
        ldb._check_unlocked(c, p["date"], "Pork records")
        s = c.execute("SELECT id, name FROM live_suppliers WHERE name = ? COLLATE NOCASE",
                      (p["supplier_name"],)).fetchone()
        if not s:
            raise ValidationError(f"'{p['supplier_name']}' is not in the Live Supplier registry — add it in Live "
                                  "Suppliers first.", "supplier")
        sid, sname = s["id"], s["name"]
        fid, fname = ldb._farm(c, p["farm_id"], sid)
        no = _next_no(c, "live_pork_intake", "intake_no", "PI", p["date"])
        iid = c.execute(
            """INSERT INTO live_pork_intake (intake_no, intake_date, supplier_id, supplier_name, farm_id, farm_name,
                   animals, live_kg, rate, purchase_cost, transport, labor, other, direct_costs, total_cost,
                   removal_pct, removed_kg, meat_kg, base_cpk_purchase, base_cpk, leg_kg, shoulder_kg, loin_kg,
                   head_kg, notes, alloc_method, allocated3_kg, remaining_kg, head_diff_kg,
                   primary_part_allocation_cost_per_kg, base_vs_allocation_cost_diff)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                       'THREE_PLUS_HEAD', ?, ?, ?, ?, ?)""",
            (no, p["date"], sid, sname, fid, fname or "", p["animals"], p["live_kg"], p["rate"], r["purchase_cost"],
             p["transport"], p["labor"], p["other"], r["direct_costs"], r["total_cost"], p["removal_pct"],
             r["removed_kg"], r["meat_kg"], r["base_cpk_purchase"], r["base_cpk"], r["parts"]["Leg"],
             r["parts"]["Shoulder"], r["parts"]["Loin"], r["parts"]["Head"], p["notes"], r["allocated_kg"],
             r["remaining_kg"], r["head_diff_kg"], r["alloc_cpk"], r["alloc_diff"])).lastrowid
        for k in PRIMARY:
            if r["parts"][k] > 0:
                _move(c, k, p["date"], "INTAKE", "intake", iid, no, kg_in=r["parts"][k], unit_cost=r["base_cpk"])
        lid = None
        if post_ledger and r["purchase_cost"] > 0:
            det = f"Pork intake {no}" + (f" · farm: {fname}" if fname else "")
            lid = c.execute("""INSERT INTO live_supplier_ledger (supplier_id, entry_date, kind, kg, rate, owe, details)
                               VALUES (?, ?, 'PURCHASE', ?, ?, ?, ?)""",
                            (sid, p["date"], p["live_kg"], p["rate"], r["purchase_cost"], det)).lastrowid
            c.execute("UPDATE live_pork_intake SET ledger_id = ? WHERE id = ?", (lid, iid))
    return {"id": iid, "intake_no": no, "calc": r, "ledger_id": lid}


def delete_intake(intake_id):
    with _conn() as c:
        r = c.execute("SELECT * FROM live_pork_intake WHERE id = ?", (intake_id,)).fetchone()
        if not r:
            return
        ldb._check_unlocked(c, r["intake_date"], "Pork records")
        _reverse(c, "intake", intake_id, f"Intake {r['intake_no']}")
        if r["ledger_id"]:
            c.execute("DELETE FROM live_supplier_ledger WHERE id = ? AND run_id IS NULL", (r["ledger_id"],))
        c.execute("DELETE FROM live_pork_intake WHERE id = ?", (intake_id,))


def _filter(sql, p, col, date_from, date_to):
    if date_from:
        sql += f" AND {col} >= ?"
        p.append(date_from)
    if date_to:
        sql += f" AND {col} <= ?"
        p.append(date_to)
    return sql


def get_intakes(date_from=None, date_to=None, supplier=None):
    sql, p = "SELECT * FROM live_pork_intake WHERE 1 = 1", []
    sql = _filter(sql, p, "intake_date", date_from, date_to)
    if supplier:
        sql += " AND supplier_name = ? COLLATE NOCASE"
        p.append(supplier)
    with _conn() as c:
        return [dict(r) for r in c.execute(sql + " ORDER BY intake_date, intake_no", p)]


# --------------------------------------------------------------------------- #
# Stage 2 — Cutting a selected part + residual cost engine
# --------------------------------------------------------------------------- #
def calc_cutting(p):
    """p: gross_kg, source_cpk, cut_expenses, water_pct (percent), pcl_kg, nukal_kg, fat_kg, return_kg, pf_kg,
    nukal_rate, fat_rate, pcl_sell (or None), tol_kg."""
    r = dict(p)
    g = p["gross_kg"]
    r["source_cost"] = round(g * p["source_cpk"], 2)
    r["water_kg"] = round(g * p["water_pct"] / 100.0, 3)
    r["net_expected_kg"] = round(g - r["water_kg"], 3)
    r["saleable_kg"] = round(p["pcl_kg"] + p["nukal_kg"] + p["fat_kg"], 3)
    r["waste_kg"] = round(p["return_kg"] + p["pf_kg"], 3)
    r["outputs_kg"] = round(r["saleable_kg"] + r["waste_kg"], 3)
    r["diff_kg"] = round(g - r["outputs_kg"], 3)
    r["unexplained_kg"] = round(r["diff_kg"] - r["water_kg"], 3)
    r["variance_flag"] = abs(r["unexplained_kg"]) > p["tol_kg"] + 1e-9
    r["nukal_credit"] = round(p["nukal_kg"] * p["nukal_rate"], 2)
    r["fat_credit"] = round(p["fat_kg"] * p["fat_rate"], 2)
    pcl = p["pcl_kg"]
    r["base_pcl_cpk"] = r["source_cost"] / pcl if pcl > 0 else None
    r["pcl_cpk_before_exp"] = (r["source_cost"] - r["nukal_credit"] - r["fat_credit"]) / pcl if pcl > 0 else None
    r["net_pcl_cost"] = round(r["source_cost"] + p["cut_expenses"] - r["nukal_credit"] - r["fat_credit"], 2)
    r["pcl_cpk"] = r["net_pcl_cost"] / pcl if pcl > 0 else None
    if p.get("pcl_sell") is not None and pcl > 0:
        r["pcl_revenue"] = round(pcl * p["pcl_sell"], 2)
        r["pcl_profit"] = round(r["pcl_revenue"] - r["net_pcl_cost"], 2)
        r["pcl_ppk"] = p["pcl_sell"] - r["pcl_cpk"]
    else:
        r["pcl_revenue"] = r["pcl_profit"] = r["pcl_ppk"] = None
    return r


def cutting_steps(r):
    """[(section, step, value, note)] — every intermediate line."""
    f2 = lambda v: "—" if v is None else f"{v:,.2f}"           # noqa: E731
    f3 = lambda v: "—" if v is None else f"{v:,.3f}"           # noqa: E731
    src = r.get("source_item", "Source")
    L = [("Weights", "Gross Weight Issued (kg)", f3(r["gross_kg"]), f"{src} from stock"),
         ("Weights", "P/C/L (main cut) kg", f3(r["pcl_kg"]), "saleable"),
         ("Weights", "Nukal kg", f3(r["nukal_kg"]), "saleable"),
         ("Weights", "Fat kg", f3(r["fat_kg"]), "saleable"),
         ("Weights", "Return Mass kg", f3(r["return_kg"]), "waste — Rs. 0 credit"),
         ("Weights", "P/F kg", f3(r["pf_kg"]), "waste — Rs. 0 credit"),
         ("Weights", "Total Recorded Outputs (kg)", f3(r["outputs_kg"]), "P/C/L + Nukal + Fat + Return Mass + P/F"),
         ("Weights", "Total Weight Difference (kg)", f3(r["diff_kg"]),
          f"{r['gross_kg']:,.3f} − {r['outputs_kg']:,.3f}"),
         ("Weights", f"Expected Water Loss {r['water_pct']:g}% (kg)", f3(r["water_kg"]),
          f"{r['gross_kg']:,.3f} × {r['water_pct']:g}%"),
         ("Weights", "Expected Net Weight (kg)", f3(r["net_expected_kg"]), "gross − expected water loss"),
         ("Weights", "Unexplained Variance (kg)", f3(r["unexplained_kg"]),
          (f"⚠ outside ± {r['tol_kg']:g} kg — explanation needed" if r["variance_flag"] else
           f"✓ within ± {r['tol_kg']:g} kg") + f"  ({r['diff_kg']:,.3f} − {r['water_kg']:,.3f})"),
         ("Cost", f"Source Part Cost ({src})", f2(r["source_cost"]),
          f"{r['gross_kg']:,.3f} kg × Rs. {r['source_cpk']:,.2f}"),
         ("Cost", "Base P/C/L cost / kg (no credits)", f2(r["base_pcl_cpk"]),
          f"{r['source_cost']:,.2f} ÷ {r['pcl_kg']:,.3f}"),
         ("Cost", "− Nukal Credit", f2(r["nukal_credit"]), f"{r['nukal_kg']:,.3f} kg × Rs. {r['nukal_rate']:,.2f}"),
         ("Cost", "− Fat Credit", f2(r["fat_credit"]), f"{r['fat_kg']:,.3f} kg × Rs. {r['fat_rate']:,.2f}"),
         ("Cost", "Net P/C/L / kg before expenses", f2(r["pcl_cpk_before_exp"]),
          f"({r['source_cost']:,.2f} − {r['nukal_credit']:,.2f} − {r['fat_credit']:,.2f}) ÷ {r['pcl_kg']:,.3f}"),
         ("Cost", "+ Direct Cutting Expenses (Rs.)", f2(r["cut_expenses"]), "labor, packaging …"),
         ("Cost", "= Net P/C/L Cost (Rs.)", f2(r["net_pcl_cost"]), "source + expenses − Nukal − Fat"),
         ("Cost", "NET P/C/L COST PER KG", f2(r["pcl_cpk"]),
          f"{r['net_pcl_cost']:,.2f} ÷ {r['pcl_kg']:,.3f}  (Return Mass & P/F get no credit)")]
    if r.get("pcl_sell") is not None:
        L += [("Profit", "P/C/L selling price / kg", f2(r["pcl_sell"]), ""),
              ("Profit", "P/C/L profit / kg", f2(r["pcl_ppk"]), "selling price − net cost / kg"),
              ("Profit", "Expected P/C/L profit (Rs.)", f2(r["pcl_profit"]), f"× {r['pcl_kg']:,.3f} kg")]
    return L


def _cutting_params(h, for_save=False):
    s = get_settings()
    item = h.get("source_item")
    if item not in PRIMARY:
        raise ValidationError("Choose the source part (Leg, Shoulder, Loin or Head).", "source")
    p = {"date": _date(h.get("date")), "source_item": item,
         "gross_kg": _kg(h.get("gross_kg"), "Weight Issued to Cutting (kg)", "gross_kg", True),
         "cut_expenses": _num(h.get("cut_expenses"), "Direct Cutting Expenses (Rs.)", "cut_expenses") or 0.0,
         "water_pct": s["pork_water_loss_pct"], "tol_kg": s["pork_variance_tol_kg"],
         "variance_note": _clean(h.get("variance_note")), "notes": _clean(h.get("notes"))}
    for k, lab in (("pcl_kg", "P/C/L kg"), ("nukal_kg", "Nukal kg"), ("fat_kg", "Fat kg"),
                   ("return_kg", "Return Mass kg"), ("pf_kg", "P/F kg")):
        p[k] = _kg(h.get(k), lab, k) or 0.0
    nr, fr = h.get("nukal_rate"), h.get("fat_rate")
    p["nukal_rate"] = s["pork_nukal_rate"] if nr in (None, "") else _num(nr, "Nukal rate (Rs./kg)", "nukal_rate")
    p["fat_rate"] = s["pork_fat_rate"] if fr in (None, "") else _num(fr, "Fat rate (Rs./kg)", "fat_rate")
    ps = h.get("pcl_sell")
    p["pcl_sell"] = _num(ps, "P/C/L Selling Price (Rs./kg)", "pcl_sell") if ps not in (None, "") else None
    if not p["gross_kg"]:
        raise ValidationError("Weight Issued to Cutting must be more than 0.", "gross_kg")
    return p


def preview_cutting(h):
    p = _cutting_params(h)
    st = stock_item(p["source_item"])
    p["source_cpk"] = st["avg_cost"]
    p["available_kg"] = st["kg"]
    return calc_cutting(p)


def next_cut_no(d=None):
    with _conn() as c:
        return _next_no(c, "live_pork_cutting", "cut_no", "PC", d or default_date())


def save_cutting(h):
    p = _cutting_params(h)
    if p["pcl_kg"] <= 0:
        raise ValidationError("Enter the P/C/L (main cut) output kg.", "pcl_kg")
    with _conn() as c:
        ldb._check_unlocked(c, p["date"], "Pork records")
        st = _stock(c, p["source_item"])
        if p["gross_kg"] > st["kg"] + KG_EPS:
            raise ValidationError(f"Only {st['kg']:,.3f} kg of {p['source_item']} is in stock — Weight Issued "
                                  "can't be more.", "gross_kg")
        p["source_cpk"] = st["avg_cost"]
        r = calc_cutting(p)
        if r["outputs_kg"] > p["gross_kg"] + KG_EPS:
            # more out than in — still a variance; the note below is required
            pass
        if r["variance_flag"] and not p["variance_note"]:
            raise ValidationError(f"Unexplained Variance is {r['unexplained_kg']:+,.3f} kg (outside ± {p['tol_kg']:g} "
                                  "kg). Enter an explanation / review note before saving.", "variance_note")
        if r["net_pcl_cost"] < 0:
            raise ValidationError("Nukal + Fat credits are more than the source cost + expenses — check the rates "
                                  "and weights.", "nukal_rate")
        prices = {x["item"]: x["sell_price"] for x in c.execute("SELECT item, sell_price FROM live_pork_stock")}
        no = _next_no(c, "live_pork_cutting", "cut_no", "PC", p["date"])
        cid = c.execute(
            """INSERT INTO live_pork_cutting (cut_no, cut_date, source_item, gross_kg, source_cpk, source_cost,
                   cut_expenses, water_pct, water_kg, net_expected_kg, pcl_kg, nukal_kg, fat_kg, return_kg, pf_kg,
                   saleable_kg, waste_kg, outputs_kg, diff_kg, unexplained_kg, variance_tol_kg, variance_flag,
                   variance_note, nukal_rate, fat_rate, nukal_credit, fat_credit, base_pcl_cpk, pcl_cpk_before_exp,
                   net_pcl_cost, pcl_cpk, pcl_sell, nukal_sell, fat_sell, pcl_revenue, pcl_profit, notes)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                       ?, ?, ?, ?)""",
            (no, p["date"], p["source_item"], p["gross_kg"], r["source_cpk"], r["source_cost"], p["cut_expenses"],
             p["water_pct"], r["water_kg"], r["net_expected_kg"], p["pcl_kg"], p["nukal_kg"], p["fat_kg"],
             p["return_kg"], p["pf_kg"], r["saleable_kg"], r["waste_kg"], r["outputs_kg"], r["diff_kg"],
             r["unexplained_kg"], p["tol_kg"], 1 if r["variance_flag"] else 0, p["variance_note"], p["nukal_rate"],
             p["fat_rate"], r["nukal_credit"], r["fat_credit"], r["base_pcl_cpk"], r["pcl_cpk_before_exp"],
             r["net_pcl_cost"], r["pcl_cpk"], p["pcl_sell"], prices.get("Nukal"), prices.get("Fat"),
             r["pcl_revenue"], r["pcl_profit"], p["notes"])).lastrowid
        _move(c, p["source_item"], p["date"], "ISSUE", "cutting", cid, no, kg_out=p["gross_kg"])
        _move(c, "P/C/L", p["date"], "CUT_OUT", "cutting", cid, no, kg_in=p["pcl_kg"], unit_cost=r["pcl_cpk"])
        if p["nukal_kg"] > 0:
            _move(c, "Nukal", p["date"], "CUT_OUT", "cutting", cid, no, kg_in=p["nukal_kg"], unit_cost=p["nukal_rate"])
        if p["fat_kg"] > 0:
            _move(c, "Fat", p["date"], "CUT_OUT", "cutting", cid, no, kg_in=p["fat_kg"], unit_cost=p["fat_rate"])
        if p["pcl_sell"] is not None:
            old = prices.get("P/C/L")
            if old != p["pcl_sell"]:
                c.execute("UPDATE live_pork_stock SET sell_price = ? WHERE item = 'P/C/L'", (p["pcl_sell"],))
                c.execute("INSERT INTO live_pork_price_log (item, old_price, new_price) VALUES ('P/C/L', ?, ?)",
                          (old, p["pcl_sell"]))
    r["cut_no"], r["id"] = no, cid
    return r


def delete_cutting(cut_id):
    with _conn() as c:
        r = c.execute("SELECT * FROM live_pork_cutting WHERE id = ?", (cut_id,)).fetchone()
        if not r:
            return
        ldb._check_unlocked(c, r["cut_date"], "Pork records")
        _reverse(c, "cutting", cut_id, f"Cutting batch {r['cut_no']}")
        c.execute("DELETE FROM live_pork_cutting WHERE id = ?", (cut_id,))


def get_cuttings(date_from=None, date_to=None, source=None):
    sql, p = "SELECT * FROM live_pork_cutting WHERE 1 = 1", []
    sql = _filter(sql, p, "cut_date", date_from, date_to)
    if source:
        sql += " AND source_item = ?"
        p.append(source)
    with _conn() as c:
        return [dict(r) for r in c.execute(sql + " ORDER BY cut_date, cut_no", p)]


# --------------------------------------------------------------------------- #
# Sales from stock (primary parts and cuts)
# --------------------------------------------------------------------------- #
def preview_sale(item, kg, price):
    st = stock_item(item)
    if not st:
        return None
    k = _kg(kg, "kg sold", "kg") or 0.0
    pr = _num(price, "Selling Price (Rs./kg)", "price")
    pr = st["sell_price"] if pr is None else pr
    out = {"item": item, "available": st["kg"], "cost_pk": st["avg_cost"], "kg": k, "price": pr}
    out["revenue"] = round(k * pr, 2) if pr is not None else None
    out["cost"] = round(k * st["avg_cost"], 2)
    out["profit"] = round(out["revenue"] - out["cost"], 2) if out["revenue"] is not None else None
    return out


def save_sale(h):
    item = h.get("item")
    if item not in ITEMS:
        raise ValidationError("Choose the item sold.", "item")
    d = _date(h.get("date"))
    k = _kg(h.get("kg"), "kg sold", "kg", True)
    if not k:
        raise ValidationError("kg sold must be more than 0.", "kg")
    pr = _num(h.get("price"), "Selling Price (Rs./kg)", "price", True)
    buyer = _clean(h.get("buyer"))
    if not buyer:
        raise ValidationError("Enter the buyer.", "buyer")
    with _conn() as c:
        ldb._check_unlocked(c, d, "Pork records")
        no = _next_no(c, "live_pork_sales", "sale_no", "PS", d)
        stage = "PRIMARY" if item in PRIMARY else "CUT"
        sid = c.execute("""INSERT INTO live_pork_sales (sale_no, sale_date, item, stage, buyer, kg, price, revenue,
                               cost_pk, cost, profit, notes) VALUES (?, ?, ?, ?, ?, ?, ?, 0, 0, 0, 0, ?)""",
                        (no, d, item, stage, buyer, k, pr, _clean(h.get("notes")))).lastrowid
        cpk = _move(c, item, d, "SALE", "sale", sid, no, kg_out=k)
        rev, cost = round(k * pr, 2), round(k * cpk, 2)
        c.execute("UPDATE live_pork_sales SET revenue = ?, cost_pk = ?, cost = ?, profit = ? WHERE id = ?",
                  (rev, cpk, cost, round(rev - cost, 2), sid))
    return {"id": sid, "sale_no": no, "revenue": rev, "cost_pk": cpk, "cost": cost, "profit": round(rev - cost, 2)}


def delete_sale(sale_id):
    with _conn() as c:
        r = c.execute("SELECT * FROM live_pork_sales WHERE id = ?", (sale_id,)).fetchone()
        if not r:
            return
        ldb._check_unlocked(c, r["sale_date"], "Pork records")
        _reverse(c, "sale", sale_id, f"Sale {r['sale_no']}")
        c.execute("DELETE FROM live_pork_sales WHERE id = ?", (sale_id,))


def get_sales(date_from=None, date_to=None, stage=None, item=None):
    sql, p = "SELECT * FROM live_pork_sales WHERE 1 = 1", []
    sql = _filter(sql, p, "sale_date", date_from, date_to)
    if stage:
        sql += " AND stage = ?"
        p.append(stage)
    if item:
        sql += " AND item = ?"
        p.append(item)
    with _conn() as c:
        return [dict(r) for r in c.execute(sql + " ORDER BY sale_date, sale_no", p)]


# --------------------------------------------------------------------------- #
# Opening stock / count corrections
# --------------------------------------------------------------------------- #
def save_adjustment(h):
    item = h.get("item")
    if item not in ITEMS:
        raise ValidationError("Choose the stock item.", "item")
    d = _date(h.get("date"))
    s = str(h.get("kg_change") or "").replace(",", "").strip()
    try:
        k = round(float(s), 3)
    except ValueError:
        raise ValidationError("kg change must be a number (+ to add, − to remove).", "kg_change")
    if not k:
        raise ValidationError("kg change can't be 0.", "kg_change")
    reason = _clean(h.get("reason"))
    if not reason:
        raise ValidationError("Enter the reason (e.g. 'Opening stock', 'Count correction').", "reason")
    uc = None
    if k > 0:
        uc = _num(h.get("unit_cost"), "Cost per kg (Rs./kg)", "unit_cost", True)
    with _conn() as c:
        ldb._check_unlocked(c, d, "Pork records")
        no = _next_no(c, "live_pork_adjustments", "adj_no", "PA", d)
        aid = c.execute("""INSERT INTO live_pork_adjustments (adj_no, adj_date, item, kg_change, unit_cost, value,
                               reason) VALUES (?, ?, ?, ?, 0, 0, ?)""", (no, d, item, k, reason)).lastrowid
        if k > 0:
            used = _move(c, item, d, "ADJUST", "adjust", aid, no, kg_in=k, unit_cost=uc)
        else:
            used = _move(c, item, d, "ADJUST", "adjust", aid, no, kg_out=-k)
        c.execute("UPDATE live_pork_adjustments SET unit_cost = ?, value = ? WHERE id = ?",
                  (used, round(k * used, 2), aid))
    return {"id": aid, "adj_no": no, "unit_cost": used}


def delete_adjustment(adj_id):
    with _conn() as c:
        r = c.execute("SELECT * FROM live_pork_adjustments WHERE id = ?", (adj_id,)).fetchone()
        if not r:
            return
        ldb._check_unlocked(c, r["adj_date"], "Pork records")
        _reverse(c, "adjust", adj_id, f"Adjustment {r['adj_no']}")
        c.execute("DELETE FROM live_pork_adjustments WHERE id = ?", (adj_id,))


def get_adjustments(date_from=None, date_to=None):
    sql, p = "SELECT * FROM live_pork_adjustments WHERE 1 = 1", []
    sql = _filter(sql, p, "adj_date", date_from, date_to)
    with _conn() as c:
        return [dict(r) for r in c.execute(sql + " ORDER BY adj_date, adj_no", p)]


def pork_supplier_names():
    with _conn() as c:
        reg = [r[0] for r in c.execute("""SELECT name FROM live_suppliers WHERE active = 1
                                          AND specialty IN ('Pork', 'Both') ORDER BY name COLLATE NOCASE""")]
        used = [r[0] for r in c.execute("SELECT DISTINCT supplier_name FROM live_pork_intake")]
    return reg + [n for n in used if n.lower() not in {x.lower() for x in reg}]


# --------------------------------------------------------------------------- #
# Built-in checks (the two examples given for this design)
# --------------------------------------------------------------------------- #
def verify_examples():
    """[(check, expected, engine, ok)]"""
    a = calc_intake({"live_kg": 100, "rate": 1750, "transport": 0, "labor": 0, "other": 0, "removal_pct": 25,
                     "parts": {}})
    b = calc_cutting({"gross_kg": 79.6, "source_cpk": 1750, "cut_expenses": 0, "water_pct": 2.5, "pcl_kg": 65,
                      "nukal_kg": 2.055, "fat_kg": 2.225, "return_kg": 6.18, "pf_kg": 0, "nukal_rate": 200,
                      "fat_rate": 300, "pcl_sell": None, "tol_kg": 0.05})
    h = calc_intake({"live_kg": 916, "rate": 1750, "transport": 0, "labor": 0, "other": 0, "removal_pct": 25,
                     "parts": {"Leg": 235.6, "Loin": 158.5, "Shoulder": 229.9, "Head": 62.0}})
    rows = [("Intake: purchase cost 100 kg × 1,750", 175000.00, a["purchase_cost"]),
            ("Allocation: Primary Meat 916 kg − 25%", 687.0, h["meat_kg"]),
            ("Allocation: Leg + Loin + Shoulder", 624.0, h["allocated_kg"]),
            ("Allocation: Remaining / Unallocated", 63.0, h["remaining_kg"]),
            ("Allocation: Head Difference (63 − 62)", 1.0, h["head_diff_kg"]),
            ("Allocation cost: Base Meat 1,190,800 ÷ 678.453", 1755.17,
             round(1190800 / 678.453, 2)),
            ("Allocation cost: 1,190,800 ÷ 624.000", 1908.33,
             round(alloc_cost(1190800, 1190800 / 678.453, 624.0)[0], 2)),
            ("Allocation cost: difference vs Base", 153.16,
             round(alloc_cost(1190800, 1190800 / 678.453, 624.0)[1], 2)),
            ("Intake: meat kg after 25% removal", 75.0, a["meat_kg"]),
            ("Intake: base meat cost / kg", 2333.33, round(a["base_cpk_purchase"], 2)),
            ("Cutting: Shoulder source cost 79.6 × 1,750", 139300.00, b["source_cost"]),
            ("Cutting: base P/C/L cost / kg (÷ 65)", 2143.08, round(b["base_pcl_cpk"], 2)),
            ("Cutting: Nukal credit 2.055 × 200", 411.00, b["nukal_credit"]),
            ("Cutting: Fat credit 2.225 × 300", 667.50, b["fat_credit"]),
            ("Cutting: net P/C/L cost / kg", 2126.48, round(b["pcl_cpk"], 2)),
            ("Cutting: total difference 79.6 − 75.46", 4.14, b["diff_kg"]),
            ("Cutting: expected water loss 2.5%", 1.99, b["water_kg"]),
            ("Cutting: unexplained variance", 2.15, b["unexplained_kg"])]
    return [(n, e, g, abs(e - g) < 0.006) for n, e, g in rows]
