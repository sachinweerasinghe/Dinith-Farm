"""
Dinith Farm - Database layer (SQLite)

All database access goes through this module so the UI never writes SQL directly.
The database file (dinith_farm.db) is created next to this file on first run.
"""

import os
import sqlite3
from contextlib import contextmanager

from app_paths import DB_PATH  # noqa: E402  (inside the app folder, also when frozen as .exe)

DEFAULT_CATEGORIES = ["Chicken", "Pork", "Beef", "Sausages & Processed"]

# ---- Default registry for a fresh database (seeded once, only into an empty Product Registry) ----
DEFAULT_SUPPLIERS = ["Nelna", "Anthonies", "Dinith Farm", "CIC", "Crisbo"]
SUPPLIER_ALIASES = {"anthonies": ("anthoneys", "anthonys", "anthony's", "anthonie's", "anthonis")}
_G, _N, _A, _D, _C, _K = "General", "Nelna", "Anthonies", "Dinith Farm", "CIC", "Crisbo"
DEFAULT_PRODUCTS = [          # (name, category, brand) → PRD-001 … in this order, kg, Rs. 0.00 / 0.00
    # Chicken — whole, cuts & offal
    ("SL", "Chicken", _G), ("ON", "Chicken", _G), ("Neck", "Chicken", _G), ("Peranson (Nelna)", "Chicken", _N),
    ("Curry Chicken (Anthonies)", "Chicken", _A), ("JF Half", "Chicken", _G), ("JF Full", "Chicken", _G),
    ("Full (Dinith Farm)", "Chicken", _D), ("Half (Dinith Farm)", "Chicken", _D), ("WN (Nelna)", "Chicken", _N),
    ("Wings (Nelna)", "Chicken", _N), ("Wings (CIC)", "Chicken", _C), ("Wings (Anthonies)", "Chicken", _A),
    ("Gizzard (Crisbo)", "Chicken", _K), ("Gizzard (Anthonies)", "Chicken", _A), ("Gizzard (Fresh)", "Chicken", _G),
    ("Liver (Crisbo)", "Chicken", _K), ("Liver (Nelna)", "Chicken", _N), ("Liver (Anthonies)", "Chicken", _A),
    ("Liver (Fresh)", "Chicken", _G), ("Drumstick (CIC)", "Chicken", _C), ("Drumstick (Nelna)", "Chicken", _N),
    ("Drumstick (Anthonies)", "Chicken", _A), ("OLC (Nelna)", "Chicken", _N), ("OLC (Anthonies)", "Chicken", _A),
    ("Boneless", "Chicken", _G), ("Thigh (Anthonies)", "Chicken", _A), ("Breast (Anthonies)", "Chicken", _A),
    ("Breast (Nelna)", "Chicken", _N),
    # Pork & Beef
    ("Pork Leg (P/Leg)", "Pork", _G), ("Pork Loin", "Pork", _G), ("Pork Head", "Pork", _G),
    ("Pork Neck / Nulcal", "Pork", _G), ("Pork Leg Boneless / P/Clg", "Pork", _G), ("Pork Belly / P/Cll", "Pork", _G),
    ("Pork Chop", "Pork", _G), ("Pork Curry", "Pork", _G), ("Pork Fat", "Pork", _G), ("Beef", "Beef", _G),
    # Sausages, processed & pet food
    ("Crispy Chicken", "Sausages & Processed", _G), ("Shoulder", "Sausages & Processed", _G),
    ("Small Caterers (CIC)", "Sausages & Processed", _C), ("Meat Ball (Nelna)", "Sausages & Processed", _N),
    ("05 kg (CIC)", "Sausages & Processed", _C), ("Jumbo 01 kg (Nelna)", "Sausages & Processed", _N),
    ("Family 01 kg (Nelna)", "Sausages & Processed", _N), ("Sausage 210g (Nelna)", "Sausages & Processed", _N),
    ("Sausage 400g (Nelna)", "Sausages & Processed", _N), ("Sausage 100g (Nelna)", "Sausages & Processed", _N),
    ("Sausage 70g (Nelna)", "Sausages & Processed", _N), ("Pet Food", "Sausages & Processed", _G),
]
PRODUCT_ID_PREFIX = "PRD"


class ValidationError(Exception):
    """Raised for user-facing input problems (shown in a message box).
    field: optional key of the form field that failed, so the screen can highlight it in red."""

    def __init__(self, message="", field=None):
        super().__init__(message)
        self.field = field


# --------------------------------------------------------------------------- #
# Shared input validators (used by every module; the screens add live keystroke filters on top)
# --------------------------------------------------------------------------- #
import re as _re

_PHONE_RE = _re.compile(r"^0\d{9}$")
_NIC_OLD_RE = _re.compile(r"^\d{9}[VX]$")
_NIC_NEW_RE = _re.compile(r"^\d{12}$")
_EMAIL_RE = _re.compile(r"^[A-Za-z0-9._%+'-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}$")
_CHEQUE_RE = _re.compile(r"^\d{6}$")
_DATE_RE = _re.compile(r"^\d{4}-\d{2}-\d{2}$")


def clean_text(value):
    """Trim and collapse accidental spaces."""
    return " ".join(str(value or "").split())


def clean_name(value, label="Name", field="name"):
    v = clean_text(value)
    if not v:
        raise ValidationError(f"{label} cannot be blank.", field)
    return v


def clean_phone(value, label="Phone", field="phone", required=False):
    """Sri Lankan phone: exactly 10 digits starting with 0 (e.g. 0771234567). Spaces / dashes are dropped."""
    v = _re.sub(r"[\s\-]", "", str(value or ""))
    if not v:
        if required:
            raise ValidationError(f"{label} is required (10 digits, e.g. 0771234567).", field)
        return ""
    if not v.isdigit():
        raise ValidationError(f"{label} can contain digits only (0–9), e.g. 0771234567.", field)
    if not _PHONE_RE.match(v):
        raise ValidationError(f"{label} must be exactly 10 digits starting with 0 (e.g. 0771234567) — "
                              f"'{v}' has {len(v)}.", field)
    return v


def clean_nic(value, label="NIC", field="nic", required=False):
    """Sri Lankan NIC: old 9 digits + V/X (901234567V) or new 12 digits (199012345678)."""
    v = str(value or "").strip().upper().replace(" ", "")
    if not v:
        if required:
            raise ValidationError(f"{label} is required.", field)
        return ""
    if not (_NIC_OLD_RE.match(v) or _NIC_NEW_RE.match(v)):
        raise ValidationError(f"{label} '{v}' isn't valid. Use the old format (9 digits + V or X, e.g. 901234567V) "
                              "or the new format (12 digits, e.g. 199012345678).", field)
    return v


def clean_email(value, label="Email", field="email"):
    """Optional email: blank is fine, otherwise name@domain.com."""
    v = str(value or "").strip()
    if not v:
        return ""
    if " " in v or not _EMAIL_RE.match(v):
        raise ValidationError(f"{label} '{v}' isn't a valid email address (e.g. name@domain.com).", field)
    return v.lower()


def clean_cheque_no(value, label="Cheque number", field="cheque_no"):
    v = str(value or "").strip()
    if not v:
        raise ValidationError(f"{label} is required (6 digits).", field)
    if not v.isdigit():
        raise ValidationError(f"{label} can contain digits only (no letters or symbols).", field)
    if not _CHEQUE_RE.match(v):
        raise ValidationError(f"{label} must be exactly 6 digits (Sri Lankan cheque) — '{v}' has {len(v)}.", field)
    return v


def check_not_future(day, label="Date", field="date"):
    from datetime import date as _d
    _check_date(day, label, field)
    if day > _d.today().isoformat():
        raise ValidationError(f"{label} ({day}) can't be in the future.", field)
    return day


@contextmanager
def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        changed = conn.total_changes > 0
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    if changed:
        for fn in list(_COMMIT_LISTENERS):
            try:
                fn()
            except Exception:
                pass


# Called after any write is committed (the alert bars use it to refresh immediately after a save)
_COMMIT_LISTENERS = []


def add_commit_listener(fn):
    if fn not in _COMMIT_LISTENERS:
        _COMMIT_LISTENERS.append(fn)


def remove_commit_listener(fn):
    if fn in _COMMIT_LISTENERS:
        _COMMIT_LISTENERS.remove(fn)


# --------------------------------------------------------------------------- #
# Historical price snapshots
#   Every transaction line keeps buying_price_at_time / selling_price_at_time, written at the moment the row is
#   saved (SQLite AFTER INSERT triggers, so no save path can forget it). Reports use these saved prices — never the
#   current Product Registry price — so a price change only affects entries from now on.
# --------------------------------------------------------------------------- #
_P_BUY = "(SELECT buying_price FROM products WHERE product_id = {a}.product_id)"
_P_SELL = "(SELECT selling_price FROM products WHERE product_id = {a}.product_id)"


def _shop_sell(shop_expr):
    """The Own Shop's retail price for the product (its own price, else the registry selling price)."""
    return ("COALESCE((SELECT retail_price FROM own_shop_prices WHERE shop_id = " + shop_expr +
            " AND product_id = {a}.product_id), " + _P_SELL + ")")


# table -> (buying price expression, selling price expression); {a} = NEW (trigger) or the table (backfill)
PRICE_SNAPSHOT_TABLES = {
    "purchase_items": ("{a}.unit_cost", _P_SELL),
    "sales_items": ("COALESCE({a}.unit_cost, " + _P_BUY + ")", "{a}.unit_price"),
    "sales_return_items": ("COALESCE((SELECT COALESCE(si.buying_price_at_time, si.unit_cost) FROM sales_items si "
                           "WHERE si.id = {a}.sales_item_id), " + _P_BUY + ")", "{a}.unit_net_price"),
    "stock_adjustment_items": ("{a}.unit_cost", _P_SELL),
    "count_correction_items": ("{a}.unit_cost", _P_SELL),
    "lorry_load_items": ("{a}.unit_cost", _P_SELL),
    "route_unload_items": ("{a}.unit_cost", _P_SELL),
    "session_shrinkage_adjustments": ("{a}.unit_cost", _P_SELL),
    "sr_shortages": ("{a}.unit_cost", "{a}.unit_price"),
    "own_shop_inward_items": ("{a}.unit_cost",
                              _shop_sell("(SELECT shop_id FROM own_shop_inwards WHERE id = {a}.inward_id)")),
    "own_shop_adjustment_items": ("{a}.unit_cost",
                                  _shop_sell("(SELECT shop_id FROM own_shop_adjustments WHERE id = {a}.adjustment_id)")),
    "own_shop_sale_items": ("{a}.unit_cost", "{a}.unit_price"),
    "own_shop_count_items": ("{a}.unit_cost",
                             _shop_sell("(SELECT shop_id FROM own_shop_counts WHERE id = {a}.count_id)")),
    "own_shop_session_lines": ("COALESCE({a}.unit_cost, " + _P_BUY + ")",
                               "COALESCE({a}.session_price, " + _shop_sell(
                                   "(SELECT shop_id FROM own_shop_sessions WHERE id = {a}.own_shop_session_id)") + ")"),
    "own_shop_stock_log": ("{a}.unit_cost", _shop_sell("{a}.shop_id")),
}


def _init_price_snapshots(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS product_price_history (
                        id                INTEGER PRIMARY KEY AUTOINCREMENT,
                        product_id        TEXT    NOT NULL REFERENCES products(product_id),
                        old_buying_price  REAL,
                        new_buying_price  REAL,
                        old_selling_price REAL,
                        new_selling_price REAL,
                        changed_datetime  TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
                        active_session_id INTEGER REFERENCES sessions(id),
                        note              TEXT    NOT NULL DEFAULT ''
                    )""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_pph_product ON product_price_history(product_id, id)")
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    for t, (buy, sell) in PRICE_SNAPSHOT_TABLES.items():
        if t not in tables:
            continue
        _add_column(conn, t, "buying_price_at_time", "REAL")
        _add_column(conn, t, "selling_price_at_time", "REAL")
        # rows saved before this upgrade: take the price each row already stored; only where a row never
        # stored one (e.g. a selling price on a GRN line) is today's registry price used, once.
        conn.execute(f"""UPDATE {t} SET buying_price_at_time = {buy.format(a=t)}
                         WHERE buying_price_at_time IS NULL""")
        conn.execute(f"""UPDATE {t} SET selling_price_at_time = {sell.format(a=t)}
                         WHERE selling_price_at_time IS NULL""")
        conn.execute(f"DROP TRIGGER IF EXISTS trg_price_snapshot_{t}")
        conn.execute(f"""CREATE TRIGGER trg_price_snapshot_{t} AFTER INSERT ON {t}
                         WHEN NEW.buying_price_at_time IS NULL OR NEW.selling_price_at_time IS NULL
                         BEGIN
                             UPDATE {t} SET
                                 buying_price_at_time = COALESCE(NEW.buying_price_at_time, {buy.format(a="NEW")}),
                                 selling_price_at_time = COALESCE(NEW.selling_price_at_time, {sell.format(a="NEW")})
                             WHERE rowid = NEW.rowid;
                         END""")
    # older bills saved before the cost was recorded on the line: lock in the snapshot as their cost too
    conn.execute("UPDATE sales_items SET unit_cost = buying_price_at_time WHERE unit_cost IS NULL")


# Called with {product_id: {old_buying, new_buying, old_selling, new_selling}} after a registry price change, so
# every open entry screen can pre-fill the new default price at once.
_PRICE_LISTENERS = []


def add_price_listener(fn):
    if fn not in _PRICE_LISTENERS:
        _PRICE_LISTENERS.append(fn)


def remove_price_listener(fn):
    if fn in _PRICE_LISTENERS:
        _PRICE_LISTENERS.remove(fn)


def _notify_price_change(changes):
    for fn in list(_PRICE_LISTENERS):
        try:
            fn(changes)
        except Exception as e:          # one screen failing must not stop the others
            print("price listener:", e)


def get_price_history(product_id=None, limit=500):
    sql = """SELECT h.*, p.name AS product, s.session_no FROM product_price_history h
             JOIN products p ON p.product_id = h.product_id LEFT JOIN sessions s ON s.id = h.active_session_id"""
    params = []
    if product_id:
        sql += " WHERE h.product_id = ?"
        params.append(product_id)
    sql += " ORDER BY h.id DESC LIMIT ?"
    params.append(limit)
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


# --------------------------------------------------------------------------- #
# Unit of Measure: every product is sold either by weight (KG) or by whole packets (Packet).
#   The quantity columns keep their old names (quantity_kg, kg, closing_kg …): for a Packet product they hold
#   the packet COUNT. Every transaction line also snapshots unit_type_at_time (AFTER INSERT trigger, like the
#   price snapshots), so a later unit change in the registry never rewrites what an old invoice / report says.
#   Farm Management and Live Processing keep their own tables and are not touched.
# --------------------------------------------------------------------------- #
UNIT_KG, UNIT_PACKET, UNIT_EGG = "KG", "Packet", "Egg"
UNIT_TYPES = (UNIT_KG, UNIT_PACKET, UNIT_EGG)       # Egg: counted one by one (whole numbers), like packets
PACKET_QTY_MSG = "Packet items must be entered as whole packet counts."
EGG_QTY_MSG = "Egg items must be entered as whole egg counts."
# products switched to Packet automatically the first time this version runs (still editable afterwards)
PACKET_PRODUCT_NAMES = ("Sausage 210g (Nelna)", "Sausage 400g (Nelna)", "Sausage 100g (Nelna)",
                        "Sausage 70g (Nelna)")
# transaction line tables that get unit_type_at_time (Dilini Farm adds its own table in dilini_db.init)
UNIT_SNAPSHOT_TABLES = tuple(PRICE_SNAPSHOT_TABLES)


def norm_unit(unit) -> str:
    """'Packet' for packet-like spellings (Packet, pkt, pack …), 'Egg' for egg / eggs, else 'KG'."""
    u = str(unit or "").strip().lower()
    if u in ("packet", "packets", "pkt", "pkts", "pack"):
        return UNIT_PACKET
    if u in ("egg", "eggs"):
        return UNIT_EGG
    return UNIT_KG


def is_egg(unit) -> bool:
    return norm_unit(unit) == UNIT_EGG


def is_packet(unit) -> bool:
    """True for every COUNTED unit (Packet and Egg): whole numbers only, never added to kg."""
    return norm_unit(unit) in (UNIT_PACKET, UNIT_EGG)


def unit_abbr(unit) -> str:
    """'pkt', 'egg' or 'kg' — the short label shown after a quantity."""
    u = norm_unit(unit)
    return "egg" if u == UNIT_EGG else ("pkt" if u == UNIT_PACKET else "kg")


def price_unit(unit) -> str:
    """'Rs./pkt' or 'Rs./kg'."""
    return f"Rs./{unit_abbr(unit)}"


def fmt_qty(value, unit, with_unit=True) -> str:
    """15.500 kg  /  120 pkt (whole numbers for packets)."""
    v = float(value or 0)
    text = f"{round(v):,d}" if is_packet(unit) else f"{v:,.3f}"
    return f"{text} {unit_abbr(unit)}" if with_unit else text


class CountTotal(float):
    """A packet total that also carries the egg count of the same rows (eggs are never added to packets)."""

    def __new__(cls, packets, eggs=0.0):
        o = float.__new__(cls, packets)
        o.eggs = round(eggs, 3)
        return o


def fmt_unit_totals(kg_total, pkt_total, zero="0.000 kg") -> str:
    """Summary total that never adds kg, packets and eggs together: '15.500 kg · 120 pkt · 15 egg'."""
    parts = []
    eggs = getattr(pkt_total, "eggs", 0) or 0
    if abs(kg_total or 0) > 0.0005:
        parts.append(fmt_qty(kg_total, UNIT_KG))
    if abs(float(pkt_total or 0)) > 0.0005:
        parts.append(fmt_qty(float(pkt_total), UNIT_PACKET))
    if abs(eggs) > 0.0005:
        parts.append(fmt_qty(eggs, UNIT_EGG))
    return " · ".join(parts) if parts else zero


def split_unit_totals(rows, qty_key, unit_key=None, unit_of=None):
    """(total kg, total packets) of rows; the unit comes from row[unit_key] or unit_of(row)."""
    kg_t = pkt_t = egg_t = 0.0
    for r in rows:
        u = r.get(unit_key) if unit_key else (unit_of(r) if unit_of else UNIT_KG)
        q = float(r.get(qty_key) or 0)
        if is_egg(u):
            egg_t += q
        elif is_packet(u):
            pkt_t += q
        else:
            kg_t += q
    return round(kg_t, 3), CountTotal(round(pkt_t, 3), egg_t)


def check_qty(qty, unit, label="", allow_zero=False, allow_negative=False):
    """Validate one quantity for its unit. Packet → a whole number (returned as a float like 5.0, so the existing
    REAL columns and sums keep working); KG → rounded to 3 decimals, exactly as before."""
    try:
        q = float(str(qty).replace(",", "").strip())
    except (TypeError, ValueError):
        raise ValidationError(f"{label + ': ' if label else ''}Quantity must be a number.", "qty")
    if is_packet(unit):
        if abs(q - round(q)) > 1e-6:
            raise ValidationError((f"{label}: " if label else "") + (EGG_QTY_MSG if is_egg(unit) else PACKET_QTY_MSG),
                                  "qty")
        q = float(round(q))
    else:
        q = round(q, 3)
    if not allow_negative and (q < 0 or (q == 0 and not allow_zero)):
        raise ValidationError((f"{label}: " if label else "") + "Quantity must be greater than 0.", "qty")
    return q


def _unit_of(conn, product_id) -> str:
    r = conn.execute("SELECT unit_type FROM products WHERE product_id = ?", (product_id,)).fetchone()
    return norm_unit(r[0] if r else UNIT_KG)


def _check_unit_qty(conn, product_id, qty, label=None, allow_zero=False, allow_negative=False):
    """Data-layer guard used by every save path: a Packet product can only move in whole packets."""
    unit = _unit_of(conn, product_id)
    if is_packet(unit) and abs(float(qty or 0) - round(float(qty or 0))) > 1e-6:
        name = conn.execute("SELECT name FROM products WHERE product_id = ?", (product_id,)).fetchone()
        raise ValidationError(f"{label or (name[0] if name else product_id)}: {PACKET_QTY_MSG}", "qty")
    return unit


def get_unit_map() -> dict:
    """{product_id: 'KG' | 'Packet'} for every registered product."""
    with get_connection() as conn:
        return {r[0]: norm_unit(r[1]) for r in conn.execute("SELECT product_id, unit_type FROM products")}


def get_product_unit(product_id) -> str:
    with get_connection() as conn:
        return _unit_of(conn, product_id)


def unit_change_warning(product_id, new_unit) -> str:
    """A note before switching a product to Packet while stock on hand is not a whole number (e.g. 12.500)."""
    if not is_packet(new_unit):
        return ""
    with get_connection() as conn:
        bad = []
        r = conn.execute("SELECT quantity_kg FROM stock WHERE product_id = ?", (product_id,)).fetchone()
        if r and abs(r[0] - round(r[0])) > 1e-6:
            bad.append(f"Main Stock is {r[0]:,.3f}")
        try:
            for s in conn.execute("""SELECT sh.name, os.quantity_kg FROM own_shop_stock os
                                     JOIN shops sh ON sh.id = os.shop_id WHERE os.product_id = ?""", (product_id,)):
                if abs(s[1] - round(s[1])) > 1e-6:
                    bad.append(f"{s[0]} stock is {s[1]:,.3f}")
        except sqlite3.OperationalError:
            pass
    if not bad:
        return ""
    return ("Stock on hand is not a whole number of packets (" + "; ".join(bad) + "). "
            "Correct it with a Count Correction after the change.")


def _is_spice_category(conn, category_id) -> bool:
    r = conn.execute("SELECT name FROM categories WHERE id = ?", (category_id,)).fetchone()
    return bool(r) and "spice" in (r[0] or "").lower()


def _init_units(conn):
    """Additive upgrade: products.unit_type (default 'KG', so every existing product stays KG), the one-time
    switch of the known packet items to 'Packet', and unit_type_at_time on every transaction line table."""
    _add_column(conn, "products", "unit_type", "TEXT NOT NULL DEFAULT 'KG'")
    done = conn.execute("SELECT 1 FROM app_settings WHERE key = 'unit_type_seeded'").fetchone()
    if not done:
        wanted = {_norm_name(n) for n in PACKET_PRODUCT_NAMES}
        for r in conn.execute("""SELECT p.product_id, p.name, c.name AS cat FROM products p
                                 LEFT JOIN categories c ON c.id = p.category_id""").fetchall():
            if _norm_name(r["name"]) in wanted or "spice" in (r["cat"] or "").lower():
                conn.execute("UPDATE products SET unit_type = 'Packet' WHERE product_id = ?", (r["product_id"],))
        conn.execute("INSERT INTO app_settings (key, value) VALUES ('unit_type_seeded', datetime('now','localtime')) "
                     "ON CONFLICT(key) DO UPDATE SET value = excluded.value")
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    for t in UNIT_SNAPSHOT_TABLES:
        if t in tables:
            _add_unit_snapshot(conn, t)


def _add_unit_snapshot(conn, t):
    """unit_type_at_time on table t: backfilled once from the registry, then written by an AFTER INSERT trigger."""
    _add_column(conn, t, "unit_type_at_time", "TEXT")
    conn.execute(f"""UPDATE {t} SET unit_type_at_time =
                         COALESCE((SELECT unit_type FROM products WHERE product_id = {t}.product_id), 'KG')
                     WHERE unit_type_at_time IS NULL""")
    conn.execute(f"DROP TRIGGER IF EXISTS trg_unit_snapshot_{t}")
    conn.execute(f"""CREATE TRIGGER trg_unit_snapshot_{t} AFTER INSERT ON {t}
                     WHEN NEW.unit_type_at_time IS NULL
                     BEGIN
                         UPDATE {t} SET unit_type_at_time =
                             COALESCE((SELECT unit_type FROM products WHERE product_id = NEW.product_id), 'KG')
                         WHERE rowid = NEW.rowid;
                     END""")


def _add_column(conn, table, column, decl):
    cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")


def init_db():
    """Create tables (if missing) and seed the default categories."""
    with get_connection() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS categories (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                name        TEXT    NOT NULL UNIQUE COLLATE NOCASE,
                prefix      TEXT    NOT NULL,
                created_at  TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
            );

            CREATE TABLE IF NOT EXISTS products (
                product_id      TEXT    PRIMARY KEY,          -- e.g. C-001
                name            TEXT    NOT NULL,
                category_id     INTEGER NOT NULL,
                buying_price    REAL    NOT NULL CHECK (buying_price  >= 0),  -- per kg
                selling_price   REAL    NOT NULL CHECK (selling_price >= 0),  -- per kg
                created_at      TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
                updated_at      TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
                FOREIGN KEY (category_id) REFERENCES categories(id) ON DELETE RESTRICT
            );

            CREATE INDEX IF NOT EXISTS idx_products_category ON products(category_id);

            CREATE TABLE IF NOT EXISTS suppliers (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                supplier_code   TEXT    NOT NULL UNIQUE,          -- e.g. SUP-001
                name            TEXT    NOT NULL UNIQUE COLLATE NOCASE,
                contact_person  TEXT    NOT NULL DEFAULT '',
                phone           TEXT    NOT NULL DEFAULT '',
                email           TEXT    NOT NULL DEFAULT '',
                address         TEXT    NOT NULL DEFAULT '',
                notes           TEXT    NOT NULL DEFAULT '',
                created_at      TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
            );

            -- One row per inward delivery (Goods Received Note)
            CREATE TABLE IF NOT EXISTS purchase_invoices (
                id                  INTEGER PRIMARY KEY AUTOINCREMENT,
                grn_no              TEXT    NOT NULL UNIQUE,      -- e.g. GRN-00001
                supplier_id         INTEGER NOT NULL,
                supplier_invoice_no TEXT    NOT NULL DEFAULT '',  -- number printed on supplier's bill
                invoice_date        TEXT    NOT NULL,             -- YYYY-MM-DD
                total_amount        REAL    NOT NULL DEFAULT 0,
                notes               TEXT    NOT NULL DEFAULT '',
                created_at          TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
                FOREIGN KEY (supplier_id) REFERENCES suppliers(id) ON DELETE RESTRICT
            );

            CREATE TABLE IF NOT EXISTS purchase_items (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                invoice_id      INTEGER NOT NULL,
                product_id      TEXT    NOT NULL,
                quantity_kg     REAL    NOT NULL CHECK (quantity_kg > 0),
                unit_cost       REAL    NOT NULL CHECK (unit_cost >= 0),   -- per kg
                line_total      REAL    NOT NULL,
                FOREIGN KEY (invoice_id) REFERENCES purchase_invoices(id) ON DELETE CASCADE,
                FOREIGN KEY (product_id) REFERENCES products(product_id) ON DELETE RESTRICT
            );
            CREATE INDEX IF NOT EXISTS idx_purchase_items_invoice ON purchase_items(invoice_id);

            -- Main Stock: current quantity of every product
            CREATE TABLE IF NOT EXISTS stock (
                product_id      TEXT    PRIMARY KEY,
                quantity_kg     REAL    NOT NULL DEFAULT 0,
                updated_at      TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
                FOREIGN KEY (product_id) REFERENCES products(product_id) ON DELETE CASCADE
            );

            -- Every stock change is logged here (audit trail; sales will add OUT rows later)
            CREATE TABLE IF NOT EXISTS stock_movements (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                product_id      TEXT    NOT NULL,
                change_kg       REAL    NOT NULL,               -- + in, - out
                movement_type   TEXT    NOT NULL,               -- 'PURCHASE', ...
                reference       TEXT    NOT NULL DEFAULT '',    -- e.g. GRN-00001
                created_at      TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
                FOREIGN KEY (product_id) REFERENCES products(product_id) ON DELETE RESTRICT
            );
            CREATE INDEX IF NOT EXISTS idx_movements_product ON stock_movements(product_id);

            -- Delivery routes
            CREATE TABLE IF NOT EXISTS routes (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                route_code  TEXT    NOT NULL UNIQUE,                 -- e.g. RT-001
                name        TEXT    NOT NULL UNIQUE COLLATE NOCASE,
                description TEXT    NOT NULL DEFAULT '',
                created_at  TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
            );

            -- Customer shops, each on one route
            CREATE TABLE IF NOT EXISTS shops (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                shop_code   TEXT    NOT NULL UNIQUE,                 -- e.g. SH-0001
                name        TEXT    NOT NULL COLLATE NOCASE,
                route_id    INTEGER NOT NULL,
                owner_name  TEXT    NOT NULL DEFAULT '',
                phone       TEXT    NOT NULL DEFAULT '',
                address     TEXT    NOT NULL DEFAULT '',
                notes       TEXT    NOT NULL DEFAULT '',
                created_at  TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
                UNIQUE (name, route_id),
                FOREIGN KEY (route_id) REFERENCES routes(id) ON DELETE RESTRICT
            );
            CREATE INDEX IF NOT EXISTS idx_shops_route ON shops(route_id);

            -- Sales bills. status: OPEN (stock deducted) | CANCELLED (stock returned)
            CREATE TABLE IF NOT EXISTS sales_orders (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                bill_no         TEXT    NOT NULL UNIQUE,             -- e.g. BILL-00001
                shop_id         INTEGER NOT NULL,
                route_id        INTEGER NOT NULL,                    -- shop's route when billed
                order_date      TEXT    NOT NULL,                    -- YYYY-MM-DD
                status          TEXT    NOT NULL DEFAULT 'OPEN',
                gross_total     REAL    NOT NULL DEFAULT 0,
                discount_total  REAL    NOT NULL DEFAULT 0,
                net_total       REAL    NOT NULL DEFAULT 0,
                notes           TEXT    NOT NULL DEFAULT '',
                created_at      TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
                updated_at      TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
                FOREIGN KEY (shop_id)  REFERENCES shops(id)  ON DELETE RESTRICT,
                FOREIGN KEY (route_id) REFERENCES routes(id) ON DELETE RESTRICT
            );
            CREATE INDEX IF NOT EXISTS idx_sales_orders_shop ON sales_orders(shop_id);

            CREATE TABLE IF NOT EXISTS sales_items (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id        INTEGER NOT NULL,
                product_id      TEXT    NOT NULL,
                quantity_kg     REAL    NOT NULL CHECK (quantity_kg > 0),
                unit_price      REAL    NOT NULL CHECK (unit_price >= 0),   -- per kg
                discount_pct    REAL,                                       -- NULL = fixed Rs. discount
                discount_amount REAL    NOT NULL DEFAULT 0,                 -- Rs. for the whole line
                line_total      REAL    NOT NULL,                           -- qty*price - discount
                FOREIGN KEY (order_id)   REFERENCES sales_orders(id) ON DELETE CASCADE,
                FOREIGN KEY (product_id) REFERENCES products(product_id) ON DELETE RESTRICT
            );
            CREATE INDEX IF NOT EXISTS idx_sales_items_order ON sales_items(order_id);

            -- Simple key/value settings (company details for printouts, paper size ...)
            CREATE TABLE IF NOT EXISTS app_settings (
                key     TEXT PRIMARY KEY,
                value   TEXT NOT NULL DEFAULT ''
            );

            -- Day-end returns: one record per route per day-end
            CREATE TABLE IF NOT EXISTS sales_returns (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                return_no   TEXT    NOT NULL UNIQUE,                 -- e.g. RET-00001
                trip_date   TEXT    NOT NULL,                        -- the bills' date
                route_id    INTEGER NOT NULL,
                total_kg    REAL    NOT NULL DEFAULT 0,
                total_value REAL    NOT NULL DEFAULT 0,
                notes       TEXT    NOT NULL DEFAULT '',
                created_at  TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
                FOREIGN KEY (route_id) REFERENCES routes(id) ON DELETE RESTRICT
            );

            CREATE TABLE IF NOT EXISTS sales_return_items (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                return_id       INTEGER NOT NULL,
                order_id        INTEGER NOT NULL,
                sales_item_id   INTEGER NOT NULL,
                product_id      TEXT    NOT NULL,
                quantity_kg     REAL    NOT NULL CHECK (quantity_kg > 0),
                unit_net_price  REAL    NOT NULL,      -- per kg, after the line's discount
                value           REAL    NOT NULL,
                FOREIGN KEY (return_id)     REFERENCES sales_returns(id) ON DELETE CASCADE,
                FOREIGN KEY (order_id)      REFERENCES sales_orders(id)  ON DELETE RESTRICT,
                FOREIGN KEY (sales_item_id) REFERENCES sales_items(id)   ON DELETE RESTRICT,
                FOREIGN KEY (product_id)    REFERENCES products(product_id) ON DELETE RESTRICT
            );
            CREATE INDEX IF NOT EXISTS idx_return_items_order ON sales_return_items(order_id);

            -- Stock adjustments (damaged / expired write-offs, physical count corrections)
            CREATE TABLE IF NOT EXISTS stock_adjustments (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                adj_no      TEXT    NOT NULL UNIQUE,                 -- e.g. ADJ-00001
                adj_date    TEXT    NOT NULL,
                total_kg    REAL    NOT NULL DEFAULT 0,              -- net change (negative = loss)
                total_value REAL    NOT NULL DEFAULT 0,              -- at cost
                notes       TEXT    NOT NULL DEFAULT '',
                created_at  TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
            );

            CREATE TABLE IF NOT EXISTS stock_adjustment_items (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                adjustment_id   INTEGER NOT NULL,
                product_id      TEXT    NOT NULL,
                reason          TEXT    NOT NULL CHECK (reason IN ('DAMAGED', 'EXPIRED', 'COUNT')),
                system_kg       REAL    NOT NULL,                   -- stock before this line
                change_kg       REAL    NOT NULL,                   -- negative = deducted
                unit_cost       REAL    NOT NULL,
                value           REAL    NOT NULL,                   -- change_kg * unit_cost
                note            TEXT    NOT NULL DEFAULT '',
                FOREIGN KEY (adjustment_id) REFERENCES stock_adjustments(id) ON DELETE CASCADE,
                FOREIGN KEY (product_id)    REFERENCES products(product_id) ON DELETE RESTRICT
            );
            CREATE INDEX IF NOT EXISTS idx_adj_items_adj ON stock_adjustment_items(adjustment_id);

            -- One record each time a route (van) is reconciled
            CREATE TABLE IF NOT EXISTS route_reconciliations (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                rec_no          TEXT    NOT NULL UNIQUE,             -- e.g. REC-00001
                trip_date       TEXT    NOT NULL,
                route_id        INTEGER NOT NULL,
                return_id       INTEGER,                             -- sales_returns row, if anything came back
                bill_count      INTEGER NOT NULL DEFAULT 0,
                billed_total    REAL    NOT NULL DEFAULT 0,
                return_value    REAL    NOT NULL DEFAULT 0,
                net_sales       REAL    NOT NULL DEFAULT 0,
                notes           TEXT    NOT NULL DEFAULT '',
                created_at      TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
                FOREIGN KEY (route_id)  REFERENCES routes(id) ON DELETE RESTRICT,
                FOREIGN KEY (return_id) REFERENCES sales_returns(id)
            );

            -- Shop credit ledger: debit = shop owes more (net sale), credit = shop paid / credit note
            CREATE TABLE IF NOT EXISTS shop_ledger (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                shop_id         INTEGER NOT NULL,
                entry_date      TEXT    NOT NULL,
                entry_type      TEXT    NOT NULL,                    -- 'SALE', later 'PAYMENT', ...
                reference       TEXT    NOT NULL DEFAULT '',         -- BILL-xxxxx
                description     TEXT    NOT NULL DEFAULT '',
                debit           REAL    NOT NULL DEFAULT 0,
                credit          REAL    NOT NULL DEFAULT 0,
                recon_id        INTEGER,
                created_at      TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
                FOREIGN KEY (shop_id)  REFERENCES shops(id) ON DELETE RESTRICT,
                FOREIGN KEY (recon_id) REFERENCES route_reconciliations(id)
            );
            CREATE INDEX IF NOT EXISTS idx_ledger_shop ON shop_ledger(shop_id);

            -- Legacy (Global Day-End, before sessions): kept for history only
            CREATE TABLE IF NOT EXISTS day_closures (
                closed_date     TEXT    PRIMARY KEY,                 -- YYYY-MM-DD
                closed_at       TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
                report_path     TEXT    NOT NULL DEFAULT '',
                bills           INTEGER NOT NULL DEFAULT 0,
                net_sales       REAL    NOT NULL DEFAULT 0,
                return_value    REAL    NOT NULL DEFAULT 0,
                purchases       REAL    NOT NULL DEFAULT 0,
                adjustments     REAL    NOT NULL DEFAULT 0,
                stock_value     REAL    NOT NULL DEFAULT 0
            );

            -- Sales representatives
            -- Bank Registry (used by every cheque form)
            CREATE TABLE IF NOT EXISTS banks (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                bank_name   TEXT    NOT NULL UNIQUE COLLATE NOCASE,
                short_code  TEXT    NOT NULL DEFAULT '',
                is_active   INTEGER NOT NULL DEFAULT 1
            );

            CREATE TABLE IF NOT EXISTS sales_reps (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                sr_code     TEXT    NOT NULL UNIQUE,                 -- e.g. SR-01
                name        TEXT    NOT NULL UNIQUE COLLATE NOCASE,
                phone       TEXT    NOT NULL DEFAULT '',
                notes       TEXT    NOT NULL DEFAULT '',
                active      INTEGER NOT NULL DEFAULT 1,
                created_at  TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
            );

            -- Sessions: one delivery cycle (1, 2, 3 ... days). Only one can be ACTIVE.
            CREATE TABLE IF NOT EXISTS sessions (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                session_no      TEXT    NOT NULL UNIQUE,             -- e.g. SES-001
                started_at      TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
                ended_at        TEXT,
                status          TEXT    NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE', 'CLOSED')),
                start_notes     TEXT    NOT NULL DEFAULT '',
                end_notes       TEXT    NOT NULL DEFAULT '',
                report_path     TEXT    NOT NULL DEFAULT '',
                bills           INTEGER NOT NULL DEFAULT 0,
                billed          REAL    NOT NULL DEFAULT 0,
                return_value    REAL    NOT NULL DEFAULT 0,
                net_sales       REAL    NOT NULL DEFAULT 0,
                purchases       REAL    NOT NULL DEFAULT 0,
                adjustments     REAL    NOT NULL DEFAULT 0,
                expenses        REAL    NOT NULL DEFAULT 0,
                stock_value     REAL    NOT NULL DEFAULT 0
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_one_active_session ON sessions(status) WHERE status = 'ACTIVE';

            -- Ex-van: one lorry trip per route per session (LOADED -> CLOSED by Route Unload & Close)
            CREATE TABLE IF NOT EXISTS route_trips (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id      INTEGER NOT NULL REFERENCES sessions(id),
                route_id        INTEGER NOT NULL REFERENCES routes(id),
                sr_id           INTEGER REFERENCES sales_reps(id),
                status          TEXT    NOT NULL DEFAULT 'LOADED' CHECK (status IN ('LOADED', 'CLOSED')),
                opened_at       TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
                closed_at       TEXT,
                unload_no       TEXT    UNIQUE,                     -- e.g. UNL-00001
                rec_id          INTEGER REFERENCES route_reconciliations(id),
                unload_kg       REAL    NOT NULL DEFAULT 0,
                unload_value    REAL    NOT NULL DEFAULT 0,
                notes           TEXT    NOT NULL DEFAULT '',
                UNIQUE (session_id, route_id)
            );
            -- Warehouse -> lorry (initial load and top-ups)
            CREATE TABLE IF NOT EXISTS lorry_loads (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                load_no         TEXT    NOT NULL UNIQUE,            -- e.g. LOAD-00001
                trip_id         INTEGER NOT NULL REFERENCES route_trips(id),
                session_id      INTEGER NOT NULL REFERENCES sessions(id),
                route_id        INTEGER NOT NULL REFERENCES routes(id),
                sr_id           INTEGER REFERENCES sales_reps(id),
                load_type       TEXT    NOT NULL CHECK (load_type IN ('INITIAL', 'TOPUP', 'MIGRATED')),
                load_date       TEXT    NOT NULL,
                total_kg        REAL    NOT NULL DEFAULT 0,
                total_value     REAL    NOT NULL DEFAULT 0,
                notes           TEXT    NOT NULL DEFAULT '',
                created_at      TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
            );
            CREATE TABLE IF NOT EXISTS lorry_load_items (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                load_id         INTEGER NOT NULL REFERENCES lorry_loads(id) ON DELETE CASCADE,
                product_id      TEXT    NOT NULL REFERENCES products(product_id),
                quantity_kg     REAL    NOT NULL CHECK (quantity_kg > 0),
                unit_cost       REAL    NOT NULL DEFAULT 0
            );
            -- What came back to the warehouse when a route was closed
            CREATE TABLE IF NOT EXISTS route_unload_items (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                trip_id         INTEGER NOT NULL REFERENCES route_trips(id),
                product_id      TEXT    NOT NULL REFERENCES products(product_id),
                loaded_kg       REAL    NOT NULL,
                sold_kg         REAL    NOT NULL,
                unload_kg       REAL    NOT NULL,
                unit_cost       REAL    NOT NULL DEFAULT 0
            );

            -- Unload shrinkage (water / bag weight loss, scale variance) within the allowed threshold
            CREATE TABLE IF NOT EXISTS session_shrinkage_adjustments (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id      INTEGER NOT NULL REFERENCES sessions(id),
                trip_id         INTEGER NOT NULL REFERENCES route_trips(id),
                route_id        INTEGER NOT NULL REFERENCES routes(id),
                sr_id           INTEGER REFERENCES sales_reps(id),
                unload_no       TEXT    NOT NULL,
                period_month    TEXT    NOT NULL,                   -- YYYY-MM (shown as MM-YYYY)
                product_id      TEXT    NOT NULL REFERENCES products(product_id),
                loaded_kg       REAL    NOT NULL,
                expected_kg     REAL    NOT NULL,
                actual_kg       REAL    NOT NULL,
                shrink_kg       REAL    NOT NULL,                   -- negative = weight gain
                unit_cost       REAL    NOT NULL,                   -- buying price per kg
                value           REAL    NOT NULL,                   -- shrink_kg x buying price
                created_at      TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
            );
            -- Missing weight above the threshold: the SR is accountable (valued at selling price)
            CREATE TABLE IF NOT EXISTS sr_shortages (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                shortage_no     TEXT    NOT NULL UNIQUE,            -- e.g. SRS-00001
                session_id      INTEGER NOT NULL REFERENCES sessions(id),
                trip_id         INTEGER NOT NULL REFERENCES route_trips(id),
                route_id        INTEGER NOT NULL REFERENCES routes(id),
                sr_id           INTEGER REFERENCES sales_reps(id),
                unload_no       TEXT    NOT NULL,
                period_month    TEXT    NOT NULL,
                product_id      TEXT    NOT NULL REFERENCES products(product_id),
                shortage_kg     REAL    NOT NULL CHECK (shortage_kg > 0),
                unit_price      REAL    NOT NULL,                   -- selling price per kg
                value           REAL    NOT NULL,                   -- shortage_kg x selling price
                unit_cost       REAL    NOT NULL DEFAULT 0,         -- buying price (for profit)
                status          TEXT    NOT NULL DEFAULT 'PENDING'
                                CHECK (status IN ('PENDING', 'RECOVERED', 'DEDUCTED')),
                resolved_date   TEXT,
                resolved_notes  TEXT    NOT NULL DEFAULT '',
                created_at      TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
            );

            -- Each printed / exported loading list
            CREATE TABLE IF NOT EXISTS loading_logs (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id      INTEGER NOT NULL REFERENCES sessions(id),
                route_id        INTEGER REFERENCES routes(id),
                bills           INTEGER NOT NULL DEFAULT 0,
                total_kg        REAL    NOT NULL DEFAULT 0,
                file_path       TEXT    NOT NULL DEFAULT '',
                created_at      TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
            );

            -- Month-End backups
            CREATE TABLE IF NOT EXISTS month_backups (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                month           TEXT    NOT NULL,                    -- YYYY-MM
                archive_path    TEXT    NOT NULL,
                archive_type    TEXT    NOT NULL,                    -- RAR or ZIP
                size_bytes      INTEGER NOT NULL DEFAULT 0,
                copied_to       TEXT    NOT NULL DEFAULT '',
                created_at      TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
            );
            """
        )
        # columns added in later versions (existing databases are upgraded in place)
        _add_column(conn, "routes", "default_sr_id", "INTEGER REFERENCES sales_reps(id)")
        _add_column(conn, "sales_orders", "sr_id", "INTEGER REFERENCES sales_reps(id)")
        _add_column(conn, "sales_items", "unit_cost", "REAL")      # buying price per kg at time of sale
        for t in ("sales_orders", "route_reconciliations", "sales_returns", "purchase_invoices",
                  "stock_adjustments"):
            _add_column(conn, t, "session_id", "INTEGER REFERENCES sessions(id)")
        # WAREHOUSE = old bills that took stock straight from Main Stock; LORRY = billed from a route's lorry stock
        _add_column(conn, "sales_orders", "stock_mode", "TEXT NOT NULL DEFAULT 'WAREHOUSE'")
        # Alert Center: per-product Low Stock Alert Level (kg)
        _add_column(conn, "products", "low_stock_kg", "REAL NOT NULL DEFAULT 20")
        # bill-wide discount on top of item discounts:
        #   subtotal = sum of lines after item discounts; overall_bill_discount = Rs. taken off the whole bill;
        #   net_total = FINAL net bill total (subtotal - overall discount, never below 0)
        for col, ddl in (("item_discount_total", "REAL NOT NULL DEFAULT 0"), ("subtotal", "REAL"),
                         ("bill_disc_type", "TEXT NOT NULL DEFAULT 'AMT'"), ("bill_disc_value", "REAL NOT NULL DEFAULT 0"),
                         ("overall_bill_discount", "REAL NOT NULL DEFAULT 0")):
            _add_column(conn, "sales_orders", col, ddl)
        conn.execute("""UPDATE sales_orders SET subtotal = net_total, item_discount_total = discount_total
                        WHERE subtotal IS NULL""")
        # each line's share of the bill-wide discount (so product / category reports use the final net)
        _add_column(conn, "sales_items", "bill_disc_share", "REAL NOT NULL DEFAULT 0")
        # physical unload: expected (loaded - sold) vs what the warehouse scale actually received
        for col in ("expected_kg", "actual_kg", "shrink_kg", "shortage_kg"):
            _add_column(conn, "route_unload_items", col, "REAL")
        for col in ("shrink_kg", "shrink_value", "shortage_kg", "shortage_value"):
            _add_column(conn, "route_trips", col, "REAL NOT NULL DEFAULT 0")
        _add_column(conn, "route_trips", "rule_text", "TEXT NOT NULL DEFAULT ''")
        import finance_db                                          # Finance & Accounts tables
        finance_db.init(conn)
        import own_shops_db
        own_shops_db.init(conn)
        import payroll_db
        payroll_db.init(conn)
        import month_end
        month_end.init(conn)
        conn.executescript("""
            -- Count Correction (physical stocktake) — kept apart from Damaged/Expired and from every session
            CREATE TABLE IF NOT EXISTS count_corrections (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                cc_no         TEXT    NOT NULL UNIQUE,              -- CC-001
                cc_date       TEXT    NOT NULL,                     -- business date of the count
                items         INTEGER NOT NULL DEFAULT 0,           -- products whose stock was changed
                net_kg        REAL    NOT NULL DEFAULT 0,
                surplus_value REAL    NOT NULL DEFAULT 0,           -- + Rs. (found more than the system)
                deficit_value REAL    NOT NULL DEFAULT 0,           -- − Rs. (found less), stored negative
                net_value     REAL    NOT NULL DEFAULT 0,
                notes         TEXT    NOT NULL DEFAULT '',
                created_at    TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
            );
            CREATE TABLE IF NOT EXISTS count_correction_items (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                correction_id INTEGER NOT NULL REFERENCES count_corrections(id) ON DELETE CASCADE,
                product_id    TEXT    NOT NULL REFERENCES products(product_id),
                system_kg     REAL    NOT NULL,                     -- Main Stock before
                actual_kg     REAL    NOT NULL,                     -- physically counted
                diff_kg       REAL    NOT NULL,                     -- actual − system
                unit_cost     REAL    NOT NULL,                     -- buying price at the time
                value         REAL    NOT NULL                      -- diff × buying price
            );
            CREATE INDEX IF NOT EXISTS idx_cci_corr ON count_correction_items(correction_id);
        """)
        conn.execute("""CREATE TABLE IF NOT EXISTS user_account (
                            id            INTEGER PRIMARY KEY AUTOINCREMENT,
                            username      TEXT NOT NULL UNIQUE COLLATE NOCASE,
                            password_hash TEXT NOT NULL              -- salt$sha256(pbkdf2) hex
                        )""")
        if not conn.execute("SELECT 1 FROM user_account").fetchone():
            conn.execute("INSERT INTO user_account (username, password_hash) VALUES (?, ?)",
                         (DEFAULT_USERNAME, _make_hash(DEFAULT_PASSWORD)))
        _init_price_snapshots(conn)

        # Bills delivered before the ledger existed: post their net sale once
        for o in conn.execute(
                """SELECT so.id, so.shop_id, so.bill_no, so.order_date, so.net_total,
                          COALESCE((SELECT SUM(value) FROM sales_return_items WHERE order_id = so.id), 0) AS ret
                   FROM sales_orders so
                   WHERE so.status = 'DELIVERED' AND NOT EXISTS
                         (SELECT 1 FROM shop_ledger l WHERE l.entry_type = 'SALE' AND l.reference = so.bill_no)"""
        ).fetchall():
            net = round(o["net_total"] - o["ret"], 2)
            desc = f"Bill {o['bill_no']} (delivered before ledger)"
            if o["ret"]:
                desc += f" · returns Rs. {o['ret']:,.2f}"
            conn.execute("""INSERT INTO shop_ledger (shop_id, entry_date, entry_type, reference, description, debit)
                            VALUES (?, ?, 'SALE', ?, ?, ?)""", (o["shop_id"], o["order_date"], o["bill_no"], desc, net))
        # Sessions arrive: open SES-001 and put every bill still waiting for reconciliation in it
        if not conn.execute("SELECT 1 FROM sessions").fetchone():
            sid = conn.execute("INSERT INTO sessions (session_no, start_notes) VALUES ('SES-001', ?)",
                               ("Opened automatically when sessions were introduced",)).lastrowid
            conn.execute("UPDATE sales_orders SET session_id = ? WHERE status = 'OPEN' AND session_id IS NULL",
                         (sid,))
        _migrate_open_bills_to_lorry(conn)
        if not conn.execute("SELECT 1 FROM banks").fetchone():
            conn.executemany("INSERT INTO banks (bank_name, short_code) VALUES (?, ?)", DEFAULT_BANKS)
        for name in DEFAULT_CATEGORIES:
            conn.execute(
                "INSERT OR IGNORE INTO categories (name, prefix) VALUES (?, ?)",
                (name, name[0].upper()),
            )
        _add_column(conn, "products", "brand", "TEXT NOT NULL DEFAULT 'General'")
        _seed_registry(conn)
        _init_units(conn)
        # Free Issue / bonus stock on supplier GRN lines: quantity_kg = Paid Qty (billed, costed),
        # free_qty = extra given free (adds stock, Rs. 0.00 cost). Existing lines: 0 free.
        _add_column(conn, "purchase_items", "free_qty", "REAL NOT NULL DEFAULT 0")


def _norm_name(t):
    return "".join(ch for ch in (t or "").lower() if ch.isalnum())


def _seed_registry(conn):
    """Default suppliers (any that are missing, matched by name) and — once, only into an EMPTY Product Registry —
    the company's products as PRD-001 … with brand, category, kg and Rs. 0.00 prices. Restarting never duplicates."""
    have = {_norm_name(r[0]) for r in conn.execute("SELECT name FROM suppliers")}
    for name in DEFAULT_SUPPLIERS:
        key = _norm_name(name)
        if key in have or any(_norm_name(a) in have for a in SUPPLIER_ALIASES.get(key, ())):
            continue
        code = _next_code(conn, "suppliers", "supplier_code", "SUP", 3)
        conn.execute("INSERT INTO suppliers (supplier_code, name) VALUES (?, ?)", (code, name))
        have.add(key)
    done = conn.execute("SELECT value FROM app_settings WHERE key = 'registry_seeded'").fetchone()
    if done:
        return
    if not conn.execute("SELECT 1 FROM products").fetchone():
        cats = {r["name"].lower(): r["id"] for r in conn.execute("SELECT id, name FROM categories")}
        for i, (name, cat, brand) in enumerate(DEFAULT_PRODUCTS, 1):
            conn.execute("""INSERT INTO products (product_id, name, category_id, buying_price, selling_price, brand)
                            VALUES (?, ?, ?, 0, 0, ?)""", (f"{PRODUCT_ID_PREFIX}-{i:03d}", name, cats[cat.lower()],
                                                           brand))
    conn.execute("INSERT INTO app_settings (key, value) VALUES ('registry_seeded', datetime('now','localtime')) "
                 "ON CONFLICT(key) DO UPDATE SET value = excluded.value")


# --------------------------------------------------------------------------- #
# Categories
# --------------------------------------------------------------------------- #
def get_categories():
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT c.id, c.name, c.prefix, COUNT(p.product_id) AS product_count
            FROM categories c
            LEFT JOIN products p ON p.category_id = c.id
            GROUP BY c.id
            ORDER BY c.name COLLATE NOCASE
            """
        ).fetchall()
    return [dict(r) for r in rows]


def add_category(name: str):
    name = (name or "").strip()
    if not name:
        raise ValidationError("Category name cannot be empty.")
    if not name[0].isalpha():
        raise ValidationError("Category name must start with a letter (it becomes the Product ID prefix).")
    try:
        with get_connection() as conn:
            conn.execute(
                "INSERT INTO categories (name, prefix) VALUES (?, ?)",
                (name, name[0].upper()),
            )
    except sqlite3.IntegrityError:
        raise ValidationError(f"A category named '{name}' already exists.")


def rename_category(category_id: int, new_name: str):
    """Rename a category. The prefix (and existing Product IDs) stay unchanged
    so IDs already printed on labels/invoices never change."""
    new_name = (new_name or "").strip()
    if not new_name:
        raise ValidationError("Category name cannot be empty.")
    try:
        with get_connection() as conn:
            conn.execute("UPDATE categories SET name = ? WHERE id = ?", (new_name, category_id))
    except sqlite3.IntegrityError:
        raise ValidationError(f"A category named '{new_name}' already exists.")


def delete_category(category_id: int):
    with get_connection() as conn:
        count = conn.execute(
            "SELECT COUNT(*) FROM products WHERE category_id = ?", (category_id,)
        ).fetchone()[0]
        if count:
            raise ValidationError(
                f"This category has {count} product(s). Move or delete them first."
            )
        conn.execute("DELETE FROM categories WHERE id = ?", (category_id,))


# --------------------------------------------------------------------------- #
# Products
# --------------------------------------------------------------------------- #
def _next_product_id(conn, prefix: str) -> str:
    """Next ID for a prefix, e.g. C-001, C-002 ... (C-1000 after C-999).

    The sequence is per *prefix*, so two categories that share a first letter
    (e.g. Chicken and Crab) continue one shared C-series and never collide.
    """
    rows = conn.execute(
        "SELECT product_id FROM products WHERE product_id LIKE ?", (f"{prefix}-%",)
    ).fetchall()
    highest = 0
    for (pid,) in rows:
        num = pid.split("-", 1)[1]
        if num.isdigit():
            highest = max(highest, int(num))
    return f"{prefix}-{highest + 1:03d}"


def _new_product_id(conn, prefix: str) -> str:
    """PRD-001 … once the registry uses PRD IDs (the default registry does); otherwise the category series."""
    if conn.execute("SELECT 1 FROM products WHERE product_id LIKE ?", (f"{PRODUCT_ID_PREFIX}-%",)).fetchone() or \
            not conn.execute("SELECT 1 FROM products").fetchone():
        return _next_product_id(conn, PRODUCT_ID_PREFIX)
    return _next_product_id(conn, prefix)


def preview_product_id(category_id: int) -> str:
    with get_connection() as conn:
        row = conn.execute("SELECT prefix FROM categories WHERE id = ?", (category_id,)).fetchone()
        if not row:
            return ""
        return _new_product_id(conn, row["prefix"])


def _clean_brand(brand):
    return " ".join((brand or "").split()) or "General"


def get_brands():
    """Brand / supplier labels for the Product Registry: General, the suppliers, and every brand already used."""
    with get_connection() as conn:
        names = ["General"] + DEFAULT_SUPPLIERS
        names += [r[0] for r in conn.execute("SELECT name FROM suppliers ORDER BY name COLLATE NOCASE")]
        names += [r[0] for r in conn.execute("SELECT DISTINCT brand FROM products ORDER BY brand COLLATE NOCASE")]
    alias = {_norm_name(a): k for k, al in SUPPLIER_ALIASES.items() for a in al}
    out, seen = [], set()
    for n in names:
        key = alias.get(_norm_name(n), _norm_name(n))      # ANTHONEYS → Anthonies, NELNA → Nelna
        if n and key not in seen:
            seen.add(key)
            out.append(n)
    return out


def _low_level(value):
    try:
        v = round(float(str(value if value not in (None, "") else 20).replace(",", "")), 3)
    except ValueError:
        raise ValidationError("Low Stock Alert Level must be a number (kg).")
    if v < 0:
        raise ValidationError("Low Stock Alert Level can't be negative.")
    return v


def _validate_product(name, buying_price, selling_price):
    name = clean_name(name, "Product name")
    try:
        buying = round(float(str(buying_price).replace(",", "")), 2)
    except (TypeError, ValueError):
        raise ValidationError("Buying price must be a number.", "buying")
    try:
        selling = round(float(str(selling_price).replace(",", "")), 2)
    except (TypeError, ValueError):
        raise ValidationError("Selling price must be a number.", "selling")
    if buying < 0:
        raise ValidationError("Buying price cannot be negative.", "buying")
    if selling < 0:
        raise ValidationError("Selling price cannot be negative.", "selling")
    return name, buying, selling


def add_product(name, category_id, buying_price, selling_price, low_stock_kg=20, brand="General",
                unit_type=None) -> str:
    """Register a product and return its generated Product ID. unit_type 'KG' or 'Packet'; left out → Packet for a
    Spices category, otherwise KG."""
    name, buying, selling = _validate_product(name, buying_price, selling_price)
    low = _low_level(low_stock_kg)
    with get_connection() as conn:
        cat = conn.execute("SELECT prefix FROM categories WHERE id = ?", (category_id,)).fetchone()
        if not cat:
            raise ValidationError("Please select a valid category.")
        dup = conn.execute(
            "SELECT product_id FROM products WHERE name = ? COLLATE NOCASE AND category_id = ?",
            (name, category_id),
        ).fetchone()
        if dup:
            raise ValidationError(f"'{name}' is already registered in this category ({dup[0]}).")
        product_id = _new_product_id(conn, cat["prefix"])
        if unit_type is None:
            unit_type = UNIT_PACKET if _is_spice_category(conn, category_id) else UNIT_KG
        conn.execute(
            """INSERT INTO products (product_id, name, category_id, buying_price, selling_price, low_stock_kg, brand,
                                     unit_type)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (product_id, name, category_id, buying, selling, low, _clean_brand(brand), norm_unit(unit_type)),
        )
    return product_id


def update_product(product_id, name, buying_price, selling_price, low_stock_kg=None, category_id=None, brand=None,
                   unit_type=None):
    """Update name / prices / low-stock level / category / brand / unit of measure. The Product ID never changes.
    A unit change applies to new entries only; saved lines keep their unit_type_at_time."""
    name, buying, selling = _validate_product(name, buying_price, selling_price)
    changes = {}
    with get_connection() as conn:
        old = conn.execute("SELECT buying_price, selling_price FROM products WHERE product_id = ?",
                           (product_id,)).fetchone()
        if not old:
            raise ValidationError(f"Product {product_id} no longer exists.")
        conn.execute(
            """UPDATE products
               SET name = ?, buying_price = ?, selling_price = ?,
                   updated_at = datetime('now','localtime')
               WHERE product_id = ?""",
            (name, buying, selling, product_id),
        )
        if low_stock_kg is not None:
            conn.execute("UPDATE products SET low_stock_kg = ? WHERE product_id = ?",
                         (_low_level(low_stock_kg), product_id))
        if category_id is not None:
            if not conn.execute("SELECT 1 FROM categories WHERE id = ?", (category_id,)).fetchone():
                raise ValidationError("Please select a valid category.")
            dup = conn.execute("""SELECT product_id FROM products WHERE name = ? COLLATE NOCASE AND category_id = ?
                                  AND product_id <> ?""", (name, category_id, product_id)).fetchone()
            if dup:
                raise ValidationError(f"'{name}' is already registered in that category ({dup[0]}).")
            conn.execute("UPDATE products SET category_id = ? WHERE product_id = ?", (category_id, product_id))
        if brand is not None:
            conn.execute("UPDATE products SET brand = ? WHERE product_id = ?", (_clean_brand(brand), product_id))
        if unit_type is not None:
            conn.execute("UPDATE products SET unit_type = ? WHERE product_id = ?", (norm_unit(unit_type), product_id))
        if abs(old["buying_price"] - buying) > 0.004 or abs(old["selling_price"] - selling) > 0.004:
            ses = conn.execute("SELECT id FROM sessions WHERE status = 'ACTIVE'").fetchone()
            conn.execute("""INSERT INTO product_price_history (product_id, old_buying_price, new_buying_price,
                                old_selling_price, new_selling_price, active_session_id) VALUES (?, ?, ?, ?, ?, ?)""",
                         (product_id, old["buying_price"], buying, old["selling_price"], selling,
                          ses[0] if ses else None))
            changes[product_id] = {"old_buying": old["buying_price"], "new_buying": buying,
                                   "old_selling": old["selling_price"], "new_selling": selling}
    if changes:            # live default-price sync: every open entry screen pre-fills the new price now
        _notify_price_change(changes)


def delete_product(product_id):
    with get_connection() as conn:
        used = conn.execute(
            "SELECT COUNT(*) FROM stock_movements WHERE product_id = ?", (product_id,)
        ).fetchone()[0]
        if used:
            raise ValidationError(
                f"{product_id} has stock history (purchases), so it can't be deleted.")
        conn.execute("DELETE FROM stock WHERE product_id = ?", (product_id,))
        conn.execute("DELETE FROM products WHERE product_id = ?", (product_id,))


def get_products(search: str = "", category_id=None):
    sql = """
        SELECT p.product_id, p.name, p.category_id, c.name AS category, p.brand,
               p.buying_price, p.selling_price, p.low_stock_kg, COALESCE(p.unit_type, 'KG') AS unit_type,
               (p.selling_price - p.buying_price) AS margin
        FROM products p
        JOIN categories c ON c.id = p.category_id
        WHERE 1 = 1
    """
    params = []
    if search:
        sql += " AND (p.name LIKE ? OR p.product_id LIKE ? OR p.brand LIKE ?)"
        params += [f"%{search}%", f"%{search}%", f"%{search}%"]
    if category_id:
        sql += " AND p.category_id = ?"
        params.append(category_id)
    sql += " ORDER BY p.product_id"
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


# --------------------------------------------------------------------------- #
# Suppliers
# --------------------------------------------------------------------------- #
SUPPLIER_FIELDS = ("name", "contact_person", "phone", "email", "address", "notes")


def _clean_supplier(data: dict) -> dict:
    clean = {f: clean_text(data.get(f)) for f in SUPPLIER_FIELDS}
    clean["notes"] = (data.get("notes") or "").strip()
    clean["name"] = clean_name(clean["name"], "Supplier / Company Name")
    clean["phone"] = clean_phone(clean["phone"])
    clean["email"] = clean_email(clean["email"])
    return clean


def _next_code(conn, table, column, prefix, width):
    rows = conn.execute(f"SELECT {column} FROM {table} WHERE {column} IS NOT NULL").fetchall()
    highest = 0
    for (code,) in rows:
        num = code.split("-", 1)[-1]
        if num.isdigit():
            highest = max(highest, int(num))
    return f"{prefix}-{highest + 1:0{width}d}"


def preview_supplier_code() -> str:
    with get_connection() as conn:
        return _next_code(conn, "suppliers", "supplier_code", "SUP", 3)


def add_supplier(data: dict) -> str:
    s = _clean_supplier(data)
    try:
        with get_connection() as conn:
            code = _next_code(conn, "suppliers", "supplier_code", "SUP", 3)
            conn.execute(
                f"""INSERT INTO suppliers (supplier_code, {', '.join(SUPPLIER_FIELDS)})
                    VALUES (?, {', '.join('?' * len(SUPPLIER_FIELDS))})""",
                (code, *[s[f] for f in SUPPLIER_FIELDS]),
            )
    except sqlite3.IntegrityError:
        raise ValidationError(f"A supplier named '{s['name']}' already exists.")
    return code


def update_supplier(supplier_id: int, data: dict):
    s = _clean_supplier(data)
    try:
        with get_connection() as conn:
            conn.execute(
                f"UPDATE suppliers SET {', '.join(f + ' = ?' for f in SUPPLIER_FIELDS)} WHERE id = ?",
                (*[s[f] for f in SUPPLIER_FIELDS], supplier_id),
            )
    except sqlite3.IntegrityError:
        raise ValidationError(f"A supplier named '{s['name']}' already exists.")


def delete_supplier(supplier_id: int):
    with get_connection() as conn:
        n = conn.execute(
            "SELECT COUNT(*) FROM purchase_invoices WHERE supplier_id = ?", (supplier_id,)
        ).fetchone()[0]
        if n:
            raise ValidationError(f"This supplier has {n} inward invoice(s), so it can't be deleted.")
        conn.execute("DELETE FROM suppliers WHERE id = ?", (supplier_id,))


def get_suppliers(search: str = ""):
    sql = """
        SELECT s.*, COUNT(pi.id) AS invoice_count, COALESCE(SUM(pi.total_amount), 0) AS total_purchased
        FROM suppliers s
        LEFT JOIN purchase_invoices pi ON pi.supplier_id = s.id
        WHERE 1 = 1
    """
    params = []
    if search:
        sql += " AND (s.name LIKE ? OR s.supplier_code LIKE ? OR s.phone LIKE ? OR s.contact_person LIKE ?)"
        params += [f"%{search}%"] * 4
    sql += " GROUP BY s.id ORDER BY s.name COLLATE NOCASE"
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


# --------------------------------------------------------------------------- #
# Inward stock (purchases)
# --------------------------------------------------------------------------- #
def preview_grn_no() -> str:
    with get_connection() as conn:
        return _next_code(conn, "purchase_invoices", "grn_no", "GRN", 5)


def save_purchase_invoice(supplier_id, invoice_date, items, supplier_invoice_no="", notes="") -> str:
    """Save an inward invoice and add every item's quantity to Main Stock.

    items: list of dicts {product_id, quantity_kg, unit_cost, free_qty}
       quantity_kg = Paid Qty (billed by the supplier); free_qty = Free Issue / bonus (optional, default 0).
    Main Stock grows by Paid + Free; the line total, the invoice total and the supplier payable are
    Paid Qty × unit cost only, so free stock costs Rs. 0.00.
    Everything happens in ONE transaction: either the invoice and all stock
    updates are saved together, or nothing is.
    Returns the generated GRN number.
    """
    from datetime import datetime

    if not supplier_id:
        raise ValidationError("Please select a supplier.", "supplier")
    check_not_future(invoice_date, "Invoice / GRN date", "date")
    if not items:
        raise ValidationError("Add at least one item to the invoice.")

    clean = []
    for it in items:
        try:
            qty = round(float(it["quantity_kg"] or 0), 3)
            free = round(float(it.get("free_qty") or 0), 3)
            cost = round(float(it["unit_cost"]), 2)
        except (TypeError, ValueError, KeyError):
            raise ValidationError("Quantities and unit cost must be numbers.")
        if qty < 0 or free < 0:
            raise ValidationError("Paid Qty and Free Qty cannot be negative.")
        if qty + free <= 0:
            raise ValidationError("Paid Qty + Free Qty must be greater than 0.")
        if cost < 0:
            raise ValidationError("Unit cost cannot be negative.")
        clean.append((it["product_id"], qty, cost, round(qty * cost, 2), free))   # line total = PAID × cost
    total = round(sum(c[3] for c in clean), 2)

    with get_connection() as conn:
        sid = _ensure_open(conn, invoice_date, "This inward invoice")
        if not conn.execute("SELECT 1 FROM suppliers WHERE id = ?", (supplier_id,)).fetchone():
            raise ValidationError("Selected supplier no longer exists.")
        for pid, q, _c, _t, free in clean:
            if not conn.execute("SELECT 1 FROM products WHERE product_id = ?", (pid,)).fetchone():
                raise ValidationError(f"Product {pid} no longer exists.")
            _check_unit_qty(conn, pid, q)                  # Packet items: whole packets (paid and free)
            _check_unit_qty(conn, pid, free)

        grn = _next_code(conn, "purchase_invoices", "grn_no", "GRN", 5)
        cur = conn.execute(
            """INSERT INTO purchase_invoices
               (grn_no, supplier_id, supplier_invoice_no, invoice_date, total_amount, notes, session_id)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (grn, supplier_id, (supplier_invoice_no or "").strip(), invoice_date, total, (notes or "").strip(), sid),
        )
        invoice_id = cur.lastrowid
        for pid, qty, cost, line_total, free in clean:
            conn.execute(
                """INSERT INTO purchase_items (invoice_id, product_id, quantity_kg, unit_cost, line_total, free_qty)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (invoice_id, pid, qty, cost, line_total, free),
            )
            added = round(qty + free, 3)                   # Total Stock Added = Paid + Free
            conn.execute(
                """INSERT INTO stock (product_id, quantity_kg) VALUES (?, ?)
                   ON CONFLICT(product_id) DO UPDATE
                   SET quantity_kg = ROUND(quantity_kg + excluded.quantity_kg, 3),
                       updated_at  = datetime('now','localtime')""",
                (pid, added),
            )
            conn.execute(
                """INSERT INTO stock_movements (product_id, change_kg, movement_type, reference)
                   VALUES (?, ?, 'PURCHASE', ?)""",
                (pid, added, grn),
            )
    return grn


def get_purchase_invoices(search: str = ""):
    sql = """
        SELECT pi.id, pi.grn_no, pi.invoice_date, pi.supplier_invoice_no, pi.total_amount,
               pi.notes, pi.created_at, s.name AS supplier,
               (SELECT COUNT(*) FROM purchase_items WHERE invoice_id = pi.id) AS item_count,
               COALESCE((SELECT SUM(pit.free_qty) FROM purchase_items pit WHERE pit.invoice_id = pi.id
                         AND COALESCE(pit.unit_type_at_time, 'KG') <> 'Packet'), 0) AS free_kg,
               COALESCE((SELECT SUM(pit.free_qty) FROM purchase_items pit WHERE pit.invoice_id = pi.id
                         AND pit.unit_type_at_time = 'Packet'), 0) AS free_pkt
        FROM purchase_invoices pi
        JOIN suppliers s ON s.id = pi.supplier_id
        WHERE 1 = 1
    """
    params = []
    if search:
        sql += " AND (pi.grn_no LIKE ? OR s.name LIKE ? OR pi.supplier_invoice_no LIKE ?)"
        params += [f"%{search}%"] * 3
    sql += " ORDER BY pi.id DESC"
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def get_purchase_items(invoice_id: int):
    with get_connection() as conn:
        rows = conn.execute(
            """SELECT pit.product_id, p.name, pit.quantity_kg, pit.unit_cost, pit.line_total,
                      COALESCE(pit.free_qty, 0) AS free_qty,
                      ROUND(pit.quantity_kg + COALESCE(pit.free_qty, 0), 3) AS total_qty,
                      COALESCE(pit.unit_type_at_time, p.unit_type, 'KG') AS unit_type_at_time
               FROM purchase_items pit JOIN products p ON p.product_id = pit.product_id
               WHERE pit.invoice_id = ? ORDER BY pit.id""",
            (invoice_id,),
        ).fetchall()
    return [dict(r) for r in rows]


# --------------------------------------------------------------------------- #
# Main stock
# --------------------------------------------------------------------------- #
def get_stock(search: str = "", category_id=None):
    """Every registered product with its current quantity (0 if never received)."""
    sql = """
        SELECT p.product_id, p.name, c.name AS category, p.category_id,
               COALESCE(s.quantity_kg, 0) AS quantity_kg,
               p.buying_price, p.selling_price,
               ROUND(COALESCE(s.quantity_kg, 0) * p.buying_price, 2)  AS cost_value,
               ROUND(COALESCE(s.quantity_kg, 0) * p.selling_price, 2) AS sales_value,
               (SELECT MAX(pi.invoice_date) FROM purchase_items pit
                  JOIN purchase_invoices pi ON pi.id = pit.invoice_id
                 WHERE pit.product_id = p.product_id) AS last_received
        FROM products p
        JOIN categories c ON c.id = p.category_id
        LEFT JOIN stock s ON s.product_id = p.product_id
        WHERE 1 = 1
    """
    params = []
    if search:
        sql += " AND (p.name LIKE ? OR p.product_id LIKE ?)"
        params += [f"%{search}%"] * 2
    if category_id:
        sql += " AND p.category_id = ?"
        params.append(category_id)
    sql += " ORDER BY p.product_id"
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def get_stock_movements(product_id: str):
    with get_connection() as conn:
        rows = conn.execute(
            """SELECT created_at, movement_type, reference, change_kg
               FROM stock_movements WHERE product_id = ? ORDER BY id DESC""",
            (product_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def _check_date(value, label="Date", field="date"):
    from datetime import datetime
    try:
        if not _DATE_RE.match(str(value or "")):
            raise ValueError
        datetime.strptime(value, "%Y-%m-%d")
    except (TypeError, ValueError):
        raise ValidationError(f"{label} '{value or ''}' isn't a valid date — use YYYY-MM-DD (e.g. 2026-11-16).", field)


def month_lock_error(conn, day, what="This"):
    """Month-End lock: nothing dated in a closed month may be added or changed (Main, Finance, Own Shops)."""
    from datetime import date as _d
    day = str(day or _d.today().isoformat())
    try:
        r = conn.execute("SELECT closed_at FROM month_closings WHERE month = ?", (day[:7],)).fetchone()
    except sqlite3.OperationalError:          # table not created yet (first start)
        return
    if r:
        raise ValidationError(f"{what} can't be saved: {day[:7]} was closed at Month-End ({r[0][:16]}), so "
                              f"entries dated {day} are locked.", "date")


def ensure_month_open(day, what="This"):
    with get_connection() as conn:
        month_lock_error(conn, day, what)


def _ensure_open(conn, day=None, what="This"):
    """Session gate: work can only be saved while a session is ACTIVE. Returns the active session id."""
    month_lock_error(conn, day, what)
    row = conn.execute("SELECT id FROM sessions WHERE status = 'ACTIVE'").fetchone()
    if not row:
        raise ValidationError(f"{what} can't be saved: there is no active session.\n"
                              "Start a new session on the Sessions screen first.")
    return row[0]


def is_day_closed(day) -> bool:
    """Kept for old callers: dates are no longer locked (sessions are)."""
    return False


# --------------------------------------------------------------------------- #
# Routes
# --------------------------------------------------------------------------- #
def preview_route_code() -> str:
    with get_connection() as conn:
        return _next_code(conn, "routes", "route_code", "RT", 3)


def add_route(name, description="", default_sr_id=None) -> str:
    name = (name or "").strip()
    if not name:
        raise ValidationError("Route name cannot be empty.")
    try:
        with get_connection() as conn:
            code = _next_code(conn, "routes", "route_code", "RT", 3)
            conn.execute("INSERT INTO routes (route_code, name, description, default_sr_id) VALUES (?, ?, ?, ?)",
                         (code, name, (description or "").strip(), default_sr_id or None))
    except sqlite3.IntegrityError:
        raise ValidationError(f"A route named '{name}' already exists.")
    return code


def update_route(route_id, name, description="", default_sr_id=None):
    name = (name or "").strip()
    if not name:
        raise ValidationError("Route name cannot be empty.")
    try:
        with get_connection() as conn:
            conn.execute("UPDATE routes SET name = ?, description = ?, default_sr_id = ? WHERE id = ?",
                         (name, (description or "").strip(), default_sr_id or None, route_id))
    except sqlite3.IntegrityError:
        raise ValidationError(f"A route named '{name}' already exists.")


def delete_route(route_id):
    with get_connection() as conn:
        n = conn.execute("SELECT COUNT(*) FROM shops WHERE route_id = ?", (route_id,)).fetchone()[0]
        if n:
            raise ValidationError(f"This route has {n} shop(s). Move them to another route first.")
        conn.execute("DELETE FROM routes WHERE id = ?", (route_id,))


def get_routes(search: str = ""):
    sql = """
        SELECT r.*, COUNT(s.id) AS shop_count,
               (SELECT name FROM sales_reps WHERE id = r.default_sr_id) AS default_sr
        FROM routes r LEFT JOIN shops s ON s.route_id = r.id
        WHERE 1 = 1
    """
    params = []
    if search:
        sql += " AND (r.name LIKE ? OR r.route_code LIKE ? OR r.description LIKE ?)"
        params += [f"%{search}%"] * 3
    sql += " GROUP BY r.id ORDER BY r.name COLLATE NOCASE"
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


# --------------------------------------------------------------------------- #
# Shops
# --------------------------------------------------------------------------- #
SHOP_FIELDS = ("name", "route_id", "owner_name", "phone", "address", "notes", "is_own_shop")


def _clean_shop(data):
    s = {f: clean_text(data.get(f)) for f in SHOP_FIELDS}
    s["notes"] = str(data.get("notes") or "").strip()
    s["name"] = clean_name(s["name"], "Shop name")
    s["phone"] = clean_phone(s["phone"])
    if not s["route_id"]:
        raise ValidationError("Please select a route for this shop.", "route")
    s["route_id"] = int(s["route_id"])
    s["is_own_shop"] = 1 if str(data.get("is_own_shop") or "").strip().lower() in ("1", "true", "yes") else 0
    return s


def preview_shop_code() -> str:
    with get_connection() as conn:
        return _next_code(conn, "shops", "shop_code", "SH", 4)


def add_shop(data) -> str:
    s = _clean_shop(data)
    try:
        with get_connection() as conn:
            if not conn.execute("SELECT 1 FROM routes WHERE id = ?", (s["route_id"],)).fetchone():
                raise ValidationError("Selected route no longer exists.")
            code = _next_code(conn, "shops", "shop_code", "SH", 4)
            conn.execute(
                f"INSERT INTO shops (shop_code, {', '.join(SHOP_FIELDS)}) VALUES (?, {', '.join('?' * len(SHOP_FIELDS))})",
                (code, *[s[f] for f in SHOP_FIELDS]))
            import own_shops_db
            own_shops_db.ensure_sessions(conn)       # a new Own Shop opens its first shop session (001)
    except sqlite3.IntegrityError:
        raise ValidationError(f"A shop named '{s['name']}' already exists on this route.")
    return code


def update_shop(shop_id, data):
    s = _clean_shop(data)
    try:
        with get_connection() as conn:
            conn.execute(
                f"UPDATE shops SET {', '.join(f + ' = ?' for f in SHOP_FIELDS)} WHERE id = ?",
                (*[s[f] for f in SHOP_FIELDS], shop_id))
            import own_shops_db
            own_shops_db.ensure_sessions(conn)       # just flagged as an Own Shop → its session 001 opens
    except sqlite3.IntegrityError:
        raise ValidationError(f"A shop named '{s['name']}' already exists on this route.")


def delete_shop(shop_id):
    with get_connection() as conn:
        n = conn.execute("SELECT COUNT(*) FROM sales_orders WHERE shop_id = ?", (shop_id,)).fetchone()[0]
        if n:
            raise ValidationError(f"This shop has {n} bill(s), so it can't be deleted.")
        if conn.execute("SELECT 1 FROM own_shop_stock_log WHERE shop_id = ?", (shop_id,)).fetchone():
            raise ValidationError("This Own Shop has stock history, so it can't be deleted.")
        if conn.execute("SELECT 1 FROM own_shop_expenses WHERE shop_id = ?", (shop_id,)).fetchone():
            raise ValidationError("This Own Shop has expenses recorded, so it can't be deleted.")
        conn.execute("DELETE FROM own_shop_sessions WHERE shop_id = ?", (shop_id,))
        conn.execute("DELETE FROM shops WHERE id = ?", (shop_id,))


def get_shops(search: str = "", route_id=None):
    sql = """
        SELECT sh.*, r.name AS route, r.route_code, r.default_sr_id,
               (SELECT COUNT(*) FROM sales_orders so WHERE so.shop_id = sh.id AND so.status = 'OPEN') AS bill_count,
               ROUND(COALESCE((SELECT SUM(debit - credit) FROM shop_ledger l WHERE l.shop_id = sh.id), 0), 2)
                   AS balance
        FROM shops sh JOIN routes r ON r.id = sh.route_id
        WHERE 1 = 1
    """
    params = []
    if search:
        sql += " AND (sh.name LIKE ? OR sh.shop_code LIKE ? OR sh.phone LIKE ? OR sh.owner_name LIKE ?)"
        params += [f"%{search}%"] * 4
    if route_id:
        sql += " AND sh.route_id = ?"
        params.append(route_id)
    sql += " ORDER BY r.name COLLATE NOCASE, sh.name COLLATE NOCASE"
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


# --------------------------------------------------------------------------- #
# Sales orders / bills
# --------------------------------------------------------------------------- #
def preview_bill_no() -> str:
    with get_connection() as conn:
        return _next_code(conn, "sales_orders", "bill_no", "BILL", 5)


def calc_line(quantity_kg, unit_price, discount_pct=None, discount_amount=0.0):
    """Return (gross, discount_amount, line_total) for one bill line."""
    qty = round(float(quantity_kg), 3)
    price = round(float(unit_price), 2)
    gross = round(qty * price, 2)
    if discount_pct is not None:
        disc = round(gross * float(discount_pct) / 100, 2)
    else:
        disc = round(float(discount_amount or 0), 2)
    return gross, disc, round(gross - disc, 2)


def _clean_sales_items(items):
    if not items:
        raise ValidationError("Add at least one item to the bill.")
    clean = []
    for it in items:
        try:
            qty = round(float(it["quantity_kg"]), 3)
            price = round(float(it["unit_price"]), 2)
            pct = it.get("discount_pct")
            pct = None if pct in (None, "") else round(float(pct), 2)
            amt = round(float(it.get("discount_amount") or 0), 2)
        except (TypeError, ValueError, KeyError):
            raise ValidationError("Quantity, price and discount must be numbers.")
        if qty <= 0:
            raise ValidationError(f"{it['product_id']}: quantity must be greater than 0.")
        if price < 0:
            raise ValidationError(f"{it['product_id']}: price cannot be negative.")
        if pct is not None and not 0 <= pct <= 100:
            raise ValidationError(f"{it['product_id']}: discount % must be between 0 and 100.")
        gross, disc, total = calc_line(qty, price, pct, amt)
        if disc < 0 or disc > gross:
            raise ValidationError(f"{it['product_id']}: discount can't be negative or more than the line value.")
        clean.append({"product_id": it["product_id"], "quantity_kg": qty, "unit_price": price,
                      "discount_pct": pct, "discount_amount": disc, "gross": gross, "line_total": total})
    return clean


def bill_discount_amount(subtotal, disc_type="AMT", disc_value=0):
    """Rs. taken off the whole bill. disc_type 'AMT' = fixed rupees, 'PCT' = % of the subtotal (after item
    discounts). Never more than the subtotal, so the final bill can't go below 0.00."""
    try:
        v = round(float(disc_value or 0), 2)
    except (TypeError, ValueError):
        raise ValidationError("Bill-wide discount must be a number.")
    if v < 0:
        raise ValidationError("Bill-wide discount can't be negative.")
    if disc_type == "PCT":
        if v > 100:
            raise ValidationError("Bill-wide discount % can't be more than 100.")
        amt = round(subtotal * v / 100, 2)
    elif disc_type == "AMT":
        amt = v
    else:
        raise ValidationError("Bill-wide discount type must be Rs. or %.")
    return round(min(max(amt, 0), max(subtotal, 0)), 2)


def _share_bill_discount(clean, amount):
    """Spread the bill-wide discount over the lines in proportion to their value (rounding goes on the last line)."""
    sub = sum(c["line_total"] for c in clean)
    left = round(amount, 2)
    for i, c in enumerate(clean):
        last = i == len(clean) - 1
        share = left if last or sub <= 0 else round(amount * c["line_total"] / sub, 2)
        c["bill_disc_share"] = share
        left = round(left - share, 2)


def _apply_stock_change(conn, product_id, change_kg, movement_type, reference):
    if abs(change_kg) < 0.0005:
        return
    conn.execute(
        """INSERT INTO stock (product_id, quantity_kg) VALUES (?, ?)
           ON CONFLICT(product_id) DO UPDATE
           SET quantity_kg = ROUND(quantity_kg + excluded.quantity_kg, 3),
               updated_at  = datetime('now','localtime')""",
        (product_id, round(change_kg, 3)))
    conn.execute(
        "INSERT INTO stock_movements (product_id, change_kg, movement_type, reference) VALUES (?, ?, ?, ?)",
        (product_id, round(change_kg, 3), movement_type, reference))


def available_stock(product_id, order_id=None) -> float:
    """Stock that can go on a bill: current stock, plus what this bill already holds."""
    with get_connection() as conn:
        row = conn.execute("SELECT quantity_kg FROM stock WHERE product_id = ?", (product_id,)).fetchone()
        qty = row[0] if row else 0.0
        if order_id:
            held = conn.execute(
                "SELECT COALESCE(SUM(quantity_kg),0) FROM sales_items WHERE order_id = ? AND product_id = ?",
                (order_id, product_id)).fetchone()[0]
            qty += held
    return round(qty, 3)


def save_sales_order(shop_id, order_date, items, notes="", order_id=None, sr_id=None,
                     bill_disc_type="AMT", bill_disc_value=0) -> str:
    """Create (order_id=None) or update an OPEN bill, billed from the shop's route LORRY STOCK
    (Main Warehouse Stock is not touched — it was deducted when the lorry was loaded).
    Fails (and changes nothing) if any product would go over what is left in the lorry.
    bill_disc_type / bill_disc_value: optional bill-wide discount ('AMT' Rs. or 'PCT' %) on top of item discounts.
    Returns the bill number.
    """
    if not shop_id:
        raise ValidationError("Please select a shop.")
    _check_date(order_date)
    clean = _clean_sales_items(items)
    gross = round(sum(c["gross"] for c in clean), 2)
    disc = round(sum(c["discount_amount"] for c in clean), 2)
    subtotal = round(sum(c["line_total"] for c in clean), 2)
    bill_disc_type = bill_disc_type if bill_disc_type in ("AMT", "PCT") else "AMT"
    bill_disc = bill_discount_amount(subtotal, bill_disc_type, bill_disc_value)
    bill_disc_value = round(float(bill_disc_value or 0), 2)
    net = round(max(subtotal - bill_disc, 0), 2)
    _share_bill_discount(clean, bill_disc)

    new_qty = {}
    for c in clean:
        new_qty[c["product_id"]] = round(new_qty.get(c["product_id"], 0) + c["quantity_kg"], 3)

    with get_connection() as conn:
        shop = conn.execute("SELECT route_id FROM shops WHERE id = ?", (shop_id,)).fetchone()
        if not shop:
            raise ValidationError("Selected shop no longer exists.")
        sid = _ensure_open(conn, order_date, "This bill")
        names, costs = {}, {}
        for pid in new_qty:
            p = conn.execute("SELECT name, buying_price FROM products WHERE product_id = ?", (pid,)).fetchone()
            if not p:
                raise ValidationError(f"Product {pid} no longer exists.")
            names[pid], costs[pid] = p[0], p[1]
        units = {}
        for c in clean:                      # Packet items: whole packets only
            units[c["product_id"]] = _check_unit_qty(conn, c["product_id"], c["quantity_kg"],
                                                     f"{c['product_id']} {names.get(c['product_id'], '')}")
        if sr_id and not conn.execute("SELECT 1 FROM sales_reps WHERE id = ?", (sr_id,)).fetchone():
            raise ValidationError("Selected sales rep no longer exists.")

        old_qty = {}
        if order_id:      # products already on this bill keep the buying price locked when it was first saved
            for r in conn.execute("""SELECT product_id, MAX(COALESCE(buying_price_at_time, unit_cost)) FROM sales_items
                                     WHERE order_id = ? GROUP BY product_id""", (order_id,)):
                if r[0] in costs and r[1] is not None:
                    costs[r[0]] = r[1]
            o = conn.execute("SELECT bill_no, status, order_date, session_id FROM sales_orders WHERE id = ?",
                             (order_id,)).fetchone()
            if not o:
                raise ValidationError("This bill no longer exists.")
            if o["status"] != "OPEN":
                raise ValidationError(f"{o['bill_no']} is {o['status'].lower()} and can't be edited.")
            if o["session_id"] not in (None, sid):
                raise ValidationError(f"{o['bill_no']} belongs to a closed session and can't be edited.")
            bill_no = o["bill_no"]
            for r in conn.execute(
                    "SELECT product_id, SUM(quantity_kg) FROM sales_items WHERE order_id = ? GROUP BY product_id",
                    (order_id,)):
                old_qty[r[0]] = round(r[1], 3)
        else:
            bill_no = _next_code(conn, "sales_orders", "bill_no", "BILL", 5)

        # lorry stock check for everything first, so nothing is half-saved
        route_name = conn.execute("SELECT name FROM routes WHERE id = ?", (shop["route_id"],)).fetchone()[0]
        trip = conn.execute("SELECT * FROM route_trips WHERE session_id = ? AND route_id = ?",
                            (sid, shop["route_id"])).fetchone()
        if not trip:
            raise ValidationError(f"The {route_name} lorry hasn't been loaded in this session.\n"
                                  "Load it on the Lorry Loading screen first.")
        if trip["status"] == "CLOSED":
            raise ValidationError(f"The {route_name} route is already unloaded and closed for this session.")
        lorry = _lorry_stock(conn, trip["id"], exclude_order_id=order_id)
        short = []
        for pid, q in new_qty.items():
            left = lorry.get(pid, {}).get("remaining", 0.0)
            if q > left + 1e-9:
                short.append(f"• {pid} {names.get(pid, '')}: {fmt_qty(max(left, 0), units.get(pid))} left in the "
                             f"lorry, {fmt_qty(q, units.get(pid))} on bill")
        if short:
            raise ValidationError(f"Not enough stock in the {route_name} lorry:\n" + "\n".join(short))
        sr_id = sr_id or trip["sr_id"]

        if order_id:
            conn.execute(
                """UPDATE sales_orders SET shop_id = ?, route_id = ?, order_date = ?, gross_total = ?,
                          discount_total = ?, net_total = ?, notes = ?, sr_id = ?, session_id = ?,
                          stock_mode = 'LORRY', item_discount_total = ?, subtotal = ?, bill_disc_type = ?,
                          bill_disc_value = ?, overall_bill_discount = ?, updated_at = datetime('now','localtime')
                   WHERE id = ?""",
                (shop_id, shop["route_id"], order_date, gross, disc, net, (notes or "").strip(), sr_id or None,
                 sid, disc, subtotal, bill_disc_type, bill_disc_value, bill_disc, order_id))
            conn.execute("DELETE FROM sales_items WHERE order_id = ?", (order_id,))
        else:
            order_id = conn.execute(
                """INSERT INTO sales_orders (bill_no, shop_id, route_id, order_date, gross_total,
                                             discount_total, net_total, notes, sr_id, session_id, stock_mode,
                                             item_discount_total, subtotal, bill_disc_type, bill_disc_value,
                                             overall_bill_discount)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'LORRY', ?, ?, ?, ?, ?)""",
                (bill_no, shop_id, shop["route_id"], order_date, gross, disc, net, (notes or "").strip(),
                 sr_id or None, sid, disc, subtotal, bill_disc_type, bill_disc_value, bill_disc),
            ).lastrowid

        for c in clean:
            conn.execute(
                """INSERT INTO sales_items (order_id, product_id, quantity_kg, unit_price,
                                            discount_pct, discount_amount, line_total, unit_cost, bill_disc_share)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (order_id, c["product_id"], c["quantity_kg"], c["unit_price"],
                 c["discount_pct"], c["discount_amount"], c["line_total"], costs[c["product_id"]],
                 c["bill_disc_share"]))

        # no Main Stock movement: the kg come off the lorry (lorry stock = loaded - billed)
    return bill_no


def cancel_sales_order(order_id):
    """Cancel an OPEN bill. Lorry bills: the kg simply go back to the lorry stock.
    (Old warehouse bills: the kg go back into Main Stock.)"""
    with get_connection() as conn:
        o = conn.execute("SELECT bill_no, status, order_date, stock_mode FROM sales_orders WHERE id = ?",
                         (order_id,)).fetchone()
        if not o:
            raise ValidationError("This bill no longer exists.")
        if o["status"] != "OPEN":
            raise ValidationError(f"{o['bill_no']} is already {o['status'].lower()}.")
        _ensure_open(conn, o["order_date"], o["bill_no"])
        for pid, qty in conn.execute(
                "SELECT product_id, SUM(quantity_kg) FROM sales_items WHERE order_id = ? GROUP BY product_id",
                (order_id,)).fetchall():
            if o["stock_mode"] != "LORRY":
                _apply_stock_change(conn, pid, qty, "SALE_CANCEL", o["bill_no"])
        conn.execute("UPDATE sales_orders SET status = 'CANCELLED', updated_at = datetime('now','localtime') "
                     "WHERE id = ?", (order_id,))
        return o["bill_no"]


def get_sales_orders(search: str = "", status=None, route_id=None, date_from=None, date_to=None):
    sql = """
        SELECT so.*, sh.name AS shop, sh.shop_code, r.name AS route,
               (SELECT name FROM sales_reps WHERE id = so.sr_id) AS sr,
               (SELECT COUNT(*) FROM sales_items WHERE order_id = so.id) AS item_count,
               COALESCE((SELECT SUM(value) FROM sales_return_items WHERE order_id = so.id), 0) AS returned_value
        FROM sales_orders so
        JOIN shops sh ON sh.id = so.shop_id
        JOIN routes r ON r.id = so.route_id
        WHERE 1 = 1
    """
    params = []
    if search:
        sql += " AND (so.bill_no LIKE ? OR sh.name LIKE ? OR sh.shop_code LIKE ?)"
        params += [f"%{search}%"] * 3
    if status:
        sql += " AND so.status = ?"
        params.append(status)
    if route_id:
        sql += " AND so.route_id = ?"
        params.append(route_id)
    if date_from:
        sql += " AND so.order_date >= ?"
        params.append(date_from)
    if date_to:
        sql += " AND so.order_date <= ?"
        params.append(date_to)
    sql += " ORDER BY so.id DESC"
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def get_sales_order(order_id):
    with get_connection() as conn:
        o = conn.execute(
            """SELECT so.*, sh.name AS shop, sh.shop_code, r.name AS route,
                      (SELECT name FROM sales_reps WHERE id = so.sr_id) AS sr
               FROM sales_orders so JOIN shops sh ON sh.id = so.shop_id JOIN routes r ON r.id = so.route_id
               WHERE so.id = ?""", (order_id,)).fetchone()
        if not o:
            return None
        items = conn.execute(
            """SELECT si.*, p.name,
                      COALESCE((SELECT SUM(quantity_kg) FROM sales_return_items WHERE sales_item_id = si.id), 0)
                          AS returned_kg,
                      COALESCE((SELECT SUM(value) FROM sales_return_items WHERE sales_item_id = si.id), 0)
                          AS returned_value
               FROM sales_items si JOIN products p ON p.product_id = si.product_id
               WHERE si.order_id = ? ORDER BY si.id""", (order_id,)).fetchall()
    order = dict(o)
    order["items"] = [dict(i) for i in items]
    order["returned_value"] = round(sum(i["returned_value"] for i in order["items"]), 2)
    order["final_total"] = round(order["net_total"] - order["returned_value"], 2)
    return order


# --------------------------------------------------------------------------- #
# App settings (company details for printouts)
# --------------------------------------------------------------------------- #
SETTING_DEFAULTS = {
    "company_name": "Dinith Farm",
    "company_address": "",
    "company_phone": "",
    "bill_footer": "Thank you for your business!",
    "bill_paper": "A5",            # A5 or A4
    "shrink_mode": "PCT",          # Allowable Unload Shrinkage Threshold: PCT (% of loaded) or KG (fixed max)
    "shrink_value": "0.5",         # per product per route unload
    "credit_warn_days": "14",      # Alert Center: unpaid shop bills older than this are highlighted red
    "cheque_soon_days": "3",       # Alert Center: cheques maturing within this many days are 'due soon'
}


def get_shrink_rule():
    """(mode, value) of the Allowable Unload Shrinkage Threshold. mode 'PCT' = % of the product's Total
    Loaded weight on that route; 'KG' = fixed maximum kg per product per route."""
    s = get_settings()
    mode = s["shrink_mode"] if s["shrink_mode"] in ("PCT", "KG") else "PCT"
    try:
        value = max(float(s["shrink_value"]), 0.0)
    except (TypeError, ValueError):
        value = 0.5
    return mode, value


def shrink_rule_text(mode=None, value=None):
    if mode is None:
        mode, value = get_shrink_rule()
    return f"{value:g}% of Total Loaded per product" if mode == "PCT" else f"{value:,.3f} kg per product"


def set_shrink_rule(mode, value):
    if mode not in ("PCT", "KG"):
        raise ValidationError("Choose Percentage (%) or Fixed kg.")
    try:
        v = round(float(str(value).replace(",", "").replace("%", "").strip()), 3)
    except ValueError:
        raise ValidationError("The threshold must be a number.")
    if v < 0:
        raise ValidationError("The threshold can't be negative.")
    if mode == "PCT" and v > 100:
        raise ValidationError("A percentage threshold can't be more than 100%.")
    save_settings({"shrink_mode": mode, "shrink_value": f"{v:g}"})
    return mode, v


def allowed_shrink(loaded_kg, mode=None, value=None):
    """kg of loss allowed for one product on one route unload."""
    if mode is None:
        mode, value = get_shrink_rule()
    return round(max(loaded_kg, 0) * value / 100.0, 3) if mode == "PCT" else round(value, 3)


def split_unload(loaded_kg, expected_kg, actual_kg, mode=None, value=None):
    """-> (missing, shrinkage, sr_shortage) in kg.
    missing = expected - actual. Up to the allowed threshold it is Shrinkage / Loss; anything above it is the
    SR's Shortage. If the scale shows MORE than expected, shrinkage is negative (a gain) and there is no shortage."""
    missing = round(expected_kg - actual_kg, 3)
    if missing <= 0:
        return missing, missing, 0.0
    allow = allowed_shrink(loaded_kg, mode, value)
    shrink = round(min(missing, allow), 3)
    return missing, shrink, round(missing - shrink, 3)


def get_settings() -> dict:
    with get_connection() as conn:
        rows = dict(conn.execute("SELECT key, value FROM app_settings").fetchall())
    return {k: rows.get(k, v) for k, v in SETTING_DEFAULTS.items()}


# --------------------------------------------------------------------------- #
# Admin password (guards Settings › Backup & Restore)
# --------------------------------------------------------------------------- #
def _pw_hash(password, salt):
    import hashlib
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), 200_000).hex()


# --------------------------------------------------------------------------- #
# Single-user login (startup / lock screen)
# --------------------------------------------------------------------------- #
DEFAULT_USERNAME, DEFAULT_PASSWORD = "admin", "1234"


def _make_hash(password):
    import secrets
    salt = secrets.token_hex(16)
    return f"{salt}${_pw_hash(password, salt)}"


def _hash_ok(password, stored):
    import hmac
    try:
        salt, h = stored.split("$", 1)
        return hmac.compare_digest(_pw_hash(password or "", salt), h)
    except ValueError:
        return False


def get_account():
    with get_connection() as conn:
        r = conn.execute("SELECT id, username, password_hash FROM user_account ORDER BY id LIMIT 1").fetchone()
    return dict(r) if r else None


def verify_login(username, password):
    a = get_account()
    return bool(a and (username or "").strip().lower() == a["username"].lower() and _hash_ok(password, a["password_hash"]))


def is_default_password():
    a = get_account()
    return bool(a and _hash_ok(DEFAULT_PASSWORD, a["password_hash"]))


def update_account(current_password, new_username=None, new_password=None, confirm_password=None):
    """Change the username and/or password. The current password is always required."""
    a = get_account()
    if not a or not _hash_ok(current_password, a["password_hash"]):
        raise ValidationError("The current password is wrong.", "current")
    username = clean_text(new_username) if new_username is not None else a["username"]
    if not username:
        raise ValidationError("Username cannot be blank.", "username")
    if " " in username:
        raise ValidationError("Username can't contain spaces.", "username")
    pw_hash = a["password_hash"]
    if new_password or confirm_password:
        if len(new_password or "") < 4:
            raise ValidationError("The new password must be at least 4 characters.", "new")
        if new_password != confirm_password:
            raise ValidationError("New Password and Confirm New Password don't match.", "confirm")
        pw_hash = _make_hash(new_password)
    with get_connection() as conn:
        conn.execute("UPDATE user_account SET username = ?, password_hash = ? WHERE id = ?", (username, pw_hash, a["id"]))
    return username


def has_admin_password():
    with get_connection() as conn:
        return bool(conn.execute("SELECT 1 FROM app_settings WHERE key = 'admin_pw'").fetchone())


def set_admin_password(new, old=None):
    if len(new or "") < 4:
        raise ValidationError("The admin password must be at least 4 characters.", "new")
    if has_admin_password() and not check_admin_password(old or ""):
        raise ValidationError("The current admin password is wrong.", "old")
    import secrets
    salt = secrets.token_hex(16)
    with get_connection() as conn:
        conn.execute("INSERT INTO app_settings (key, value) VALUES ('admin_pw', ?) "
                     "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (f"{salt}${_pw_hash(new, salt)}",))


def check_admin_password(password):
    import hmac
    with get_connection() as conn:
        r = conn.execute("SELECT value FROM app_settings WHERE key = 'admin_pw'").fetchone()
    if not r:
        return False
    salt, h = r[0].split("$", 1)
    return hmac.compare_digest(_pw_hash(password or "", salt), h)


def save_settings(values: dict):
    if "company_name" in values:
        values = dict(values, company_name=clean_name(values["company_name"], "Company name", "company_name"))
    if "company_phone" in values:
        values = dict(values, company_phone=clean_phone(values["company_phone"], "Company phone", "company_phone"))
    with get_connection() as conn:
        for k, v in values.items():
            if k in SETTING_DEFAULTS:
                conn.execute("INSERT INTO app_settings (key, value) VALUES (?, ?) "
                             "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (k, (v or "").strip()))


# --------------------------------------------------------------------------- #
# Loading list
# --------------------------------------------------------------------------- #
def get_loading_lines(order_date=None, route_id=None, session_id=None):
    """Every bill line (open + delivered, never cancelled) of a session and/or a date.
    session_id='ACTIVE' means the active session."""
    if order_date:
        _check_date(order_date)
    sql = """
        SELECT so.id AS order_id, so.bill_no, so.status, so.order_date, r.id AS route_id, r.name AS route,
               r.route_code, sh.name AS shop, sh.shop_code, si.product_id, p.name AS product, c.name AS category,
               si.quantity_kg, si.line_total
        FROM sales_items si
        JOIN sales_orders so ON so.id = si.order_id
        JOIN shops sh  ON sh.id = so.shop_id
        JOIN routes r  ON r.id = so.route_id
        JOIN products p ON p.product_id = si.product_id
        JOIN categories c ON c.id = p.category_id
        WHERE so.status IN ('OPEN', 'DELIVERED')
    """
    params = []
    if session_id == "ACTIVE":
        sql += " AND so.session_id = (SELECT id FROM sessions WHERE status = 'ACTIVE')"
    elif session_id:
        sql += " AND so.session_id = ?"
        params.append(session_id)
    if order_date:
        sql += " AND so.order_date = ?"
        params.append(order_date)
    if route_id:
        sql += " AND so.route_id = ?"
        params.append(route_id)
    sql += " ORDER BY r.name COLLATE NOCASE, si.product_id, sh.name COLLATE NOCASE"
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def log_loading(session_id, route_id, bills, total_kg, file_path=""):
    """Remember that a loading list was printed / exported in this session."""
    with get_connection() as conn:
        conn.execute("INSERT INTO loading_logs (session_id, route_id, bills, total_kg, file_path) "
                     "VALUES (?, ?, ?, ?, ?)", (session_id, route_id or None, bills, total_kg, file_path))


def get_loading_logs(session_id):
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(
            """SELECT l.*, COALESCE(r.name, 'All routes') AS route FROM loading_logs l
               LEFT JOIN routes r ON r.id = l.route_id WHERE l.session_id = ? ORDER BY l.id""",
            (session_id,)).fetchall()]


def summarise_loading(lines):
    """Group loading lines -> {route: {"products": [...], "shops": {...}, totals}} (ordered)."""
    routes = {}
    for l in lines:
        r = routes.setdefault(l["route"], {"route": l["route"], "route_code": l["route_code"],
                                           "products": {}, "shops": {}, "bills": set(),
                                           "total_kg": 0.0, "total_value": 0.0})
        p = r["products"].setdefault(l["product_id"], {"product_id": l["product_id"], "product": l["product"],
                                                       "category": l["category"], "quantity_kg": 0.0,
                                                       "shops": set()})
        p["quantity_kg"] = round(p["quantity_kg"] + l["quantity_kg"], 3)
        p["shops"].add(l["shop"])
        shop = r["shops"].setdefault((l["shop"], l["bill_no"]), [])
        shop.append(l)
        r["bills"].add(l["bill_no"])
        r["total_kg"] = round(r["total_kg"] + l["quantity_kg"], 3)
        r["total_value"] = round(r["total_value"] + l["line_total"], 2)
    for r in routes.values():
        r["products"] = sorted(r["products"].values(), key=lambda x: x["product_id"])
    return routes


# --------------------------------------------------------------------------- #
# Day-end returns
# --------------------------------------------------------------------------- #
# --------------------------------------------------------------------------- #
# Ex-van: Lorry Loading -> Billing from lorry stock -> Route Unload & Close
# --------------------------------------------------------------------------- #
def _migrate_open_bills_to_lorry(conn):
    """Bills entered before lorry loading existed already took their kg out of Main Stock.
    Give each such route a lorry trip whose (automatic) load is exactly what those bills hold —
    no stock moves — so they can be closed with Route Unload & Close like any other route."""
    groups = conn.execute(
        """SELECT session_id, route_id, MIN(sr_id) AS sr_id FROM sales_orders
           WHERE status = 'OPEN' AND stock_mode = 'WAREHOUSE' AND session_id IS NOT NULL
           GROUP BY session_id, route_id""").fetchall()
    for g in groups:
        trip = conn.execute("SELECT id FROM route_trips WHERE session_id = ? AND route_id = ?",
                            (g["session_id"], g["route_id"])).fetchone()
        trip_id = trip[0] if trip else conn.execute(
            "INSERT INTO route_trips (session_id, route_id, sr_id, notes) VALUES (?, ?, ?, ?)",
            (g["session_id"], g["route_id"], g["sr_id"], "Created automatically for bills entered before "
                                                        "lorry loading")).lastrowid
        items = conn.execute(
            """SELECT si.product_id, ROUND(SUM(si.quantity_kg), 3) AS kg,
                      MAX(COALESCE(si.buying_price_at_time, si.unit_cost)) AS cost
               FROM sales_items si JOIN sales_orders so ON so.id = si.order_id
               WHERE so.status = 'OPEN' AND so.stock_mode = 'WAREHOUSE' AND so.session_id = ? AND so.route_id = ?
               GROUP BY si.product_id""", (g["session_id"], g["route_id"])).fetchall()
        no = _next_code(conn, "lorry_loads", "load_no", "LOAD", 5)
        lid = conn.execute(
            """INSERT INTO lorry_loads (load_no, trip_id, session_id, route_id, sr_id, load_type, load_date,
                                        total_kg, total_value, notes)
               VALUES (?, ?, ?, ?, ?, 'MIGRATED', date('now','localtime'), ?, ?, ?)""",
            (no, trip_id, g["session_id"], g["route_id"], g["sr_id"], round(sum(i["kg"] for i in items), 3),
             round(sum(i["kg"] * i["cost"] for i in items), 2),
             "Automatic: kg of bills entered before lorry loading (already out of Main Stock)")).lastrowid
        for i in items:
            conn.execute("INSERT INTO lorry_load_items (load_id, product_id, quantity_kg, unit_cost) VALUES (?, ?, ?, ?)",
                         (lid, i["product_id"], i["kg"], i["cost"]))
        conn.execute("""UPDATE sales_orders SET stock_mode = 'LORRY'
                        WHERE status = 'OPEN' AND stock_mode = 'WAREHOUSE' AND session_id = ? AND route_id = ?""",
                     (g["session_id"], g["route_id"]))


def _active_trip(conn, route_id, what="This"):
    """(session_id, trip row or None) for a route in the active session."""
    sid = _ensure_open(conn, None, what)
    trip = conn.execute("SELECT * FROM route_trips WHERE session_id = ? AND route_id = ?", (sid, route_id)).fetchone()
    return sid, trip


def _lorry_stock(conn, trip_id, exclude_order_id=None):
    """{product_id: {loaded, sold, remaining}} for one lorry trip."""
    trip = conn.execute("SELECT session_id, route_id FROM route_trips WHERE id = ?", (trip_id,)).fetchone()
    out = {}
    for pid, q in conn.execute(
            """SELECT li.product_id, SUM(li.quantity_kg) FROM lorry_load_items li
               JOIN lorry_loads l ON l.id = li.load_id WHERE l.trip_id = ? GROUP BY li.product_id""", (trip_id,)):
        out[pid] = {"loaded": round(q, 3), "sold": 0.0}
    for pid, q in conn.execute(
            """SELECT si.product_id, SUM(si.quantity_kg) FROM sales_items si
               JOIN sales_orders so ON so.id = si.order_id
               WHERE so.session_id = ? AND so.route_id = ? AND so.stock_mode = 'LORRY'
                 AND so.status != 'CANCELLED' AND so.id != ?
               GROUP BY si.product_id""", (trip["session_id"], trip["route_id"], exclude_order_id or -1)):
        out.setdefault(pid, {"loaded": 0.0, "sold": 0.0})["sold"] = round(q, 3)
    for v in out.values():
        v["remaining"] = round(v["loaded"] - v["sold"], 3)
    return out


def lorry_stock(route_id, exclude_order_id=None, session_id=None):
    """Product summary of a route's lorry in a session (default: the active one):
    [{product_id, product, category, loaded, sold, remaining, unit_cost}] — empty if the route wasn't loaded."""
    with get_connection() as conn:
        if session_id is None:
            r = conn.execute("SELECT id FROM sessions WHERE status = 'ACTIVE'").fetchone()
            if not r:
                return []
            session_id = r[0]
        trip = conn.execute("SELECT id FROM route_trips WHERE session_id = ? AND route_id = ?",
                            (session_id, route_id)).fetchone()
        if not trip:
            return []
        st = _lorry_stock(conn, trip[0], exclude_order_id)
        out = []
        for pid, v in st.items():
            p = conn.execute("""SELECT p.name, p.buying_price, c.name AS category, p.unit_type FROM products p
                                JOIN categories c ON c.id = p.category_id WHERE p.product_id = ?""", (pid,)).fetchone()
            out.append({"product_id": pid, "product": p["name"], "category": p["category"],
                        "unit_cost": p["buying_price"], "unit_type": norm_unit(p["unit_type"]), **v})
    out.sort(key=lambda x: x["product_id"])
    return out


def get_route_trips(session_id=None, status=None):
    """Lorry trips of a session (default: the active one) with totals."""
    with get_connection() as conn:
        if session_id is None:
            r = conn.execute("SELECT id FROM sessions WHERE status = 'ACTIVE'").fetchone()
            if not r:
                return []
            session_id = r[0]
        sql = """SELECT t.*, r.name AS route, r.route_code, s.session_no,
                        (SELECT name FROM sales_reps WHERE id = t.sr_id) AS sr,
                        (SELECT COUNT(*) FROM lorry_loads WHERE trip_id = t.id) AS loads,
                        COALESCE((SELECT SUM(total_kg) FROM lorry_loads WHERE trip_id = t.id), 0) AS loaded_kg,
                        COALESCE((SELECT SUM(si.quantity_kg) FROM sales_items si JOIN sales_orders so ON so.id = si.order_id
                                  WHERE so.session_id = t.session_id AND so.route_id = t.route_id
                                    AND so.stock_mode = 'LORRY' AND so.status != 'CANCELLED'), 0) AS sold_kg,
                        COALESCE((SELECT SUM(li.quantity_kg) FROM lorry_load_items li JOIN lorry_loads l ON l.id = li.load_id
                                  WHERE l.trip_id = t.id AND li.unit_type_at_time = 'Packet'), 0) AS loaded_pkt,
                        COALESCE((SELECT SUM(si.quantity_kg) FROM sales_items si JOIN sales_orders so ON so.id = si.order_id
                                  WHERE so.session_id = t.session_id AND so.route_id = t.route_id
                                    AND so.stock_mode = 'LORRY' AND so.status != 'CANCELLED'
                                    AND si.unit_type_at_time = 'Packet'), 0) AS sold_pkt,
                        (SELECT COUNT(*) FROM sales_orders so WHERE so.session_id = t.session_id
                           AND so.route_id = t.route_id AND so.status != 'CANCELLED' AND so.stock_mode = 'LORRY') AS bills,
                        COALESCE((SELECT SUM(net_total) FROM sales_orders so WHERE so.session_id = t.session_id
                           AND so.route_id = t.route_id AND so.status != 'CANCELLED' AND so.stock_mode = 'LORRY'), 0)
                           AS billed
                 FROM route_trips t JOIN routes r ON r.id = t.route_id JOIN sessions s ON s.id = t.session_id
                 WHERE t.session_id = ?"""
        p = [session_id]
        if status:
            sql += " AND t.status = ?"
            p.append(status)
        sql += " ORDER BY t.status DESC, r.name COLLATE NOCASE"
        rows = [dict(r) for r in conn.execute(sql, p).fetchall()]
    for r in rows:
        r["remaining_kg"] = round(r["loaded_kg"] - r["sold_kg"], 3)
        r["remaining_pkt"] = round(r["loaded_pkt"] - r["sold_pkt"], 3)     # *_kg columns include packets
    return rows


def preview_load_no():
    with get_connection() as conn:
        return _next_code(conn, "lorry_loads", "load_no", "LOAD", 5)


def save_lorry_load(route_id, items, sr_id=None, notes="", load_date=None) -> dict:
    """Warehouse -> lorry. items: [{product_id, quantity_kg}]. Deducts Main Stock (LORRY_LOAD) and adds the kg
    to that route's lorry for the active session. The first load of a route is INITIAL, later ones TOPUP."""
    from datetime import date as _date
    load_date = load_date or _date.today().isoformat()
    _check_date(load_date)
    import month_end
    month_end.lorry_gate()          # new calendar month + previous Month-End not done → blocked
    if not route_id:
        raise ValidationError("Please select a route.")
    qty = {}
    for it in items or []:
        pid = it.get("product_id")
        try:
            q = round(float(it.get("quantity_kg") or 0), 3)
        except (TypeError, ValueError):
            raise ValidationError("Quantities must be numbers.")
        if not pid:
            raise ValidationError("Every line needs a product.")
        if q <= 0:
            raise ValidationError(f"{pid}: quantity must be more than 0 kg.")
        qty[pid] = round(qty.get(pid, 0) + q, 3)
    if not qty:
        raise ValidationError("Add at least one product to load.")
    with get_connection() as conn:
        sid, trip = _active_trip(conn, route_id, "This lorry load")
        if not conn.execute("SELECT 1 FROM routes WHERE id = ?", (route_id,)).fetchone():
            raise ValidationError("Selected route no longer exists.")
        if sr_id and not conn.execute("SELECT 1 FROM sales_reps WHERE id = ?", (sr_id,)).fetchone():
            raise ValidationError("Selected sales rep no longer exists.")
        if trip and trip["status"] == "CLOSED":
            raise ValidationError("This route was already unloaded and closed in the current session.\n"
                                  "It can be loaded again in the next session.")
        short, costs = [], {}
        for pid, q in qty.items():
            p = conn.execute("SELECT name, buying_price FROM products WHERE product_id = ?", (pid,)).fetchone()
            if not p:
                raise ValidationError(f"Product {pid} no longer exists.")
            costs[pid] = p["buying_price"]
            unit = _check_unit_qty(conn, pid, q, f"{pid} {p['name']}")
            row = conn.execute("SELECT quantity_kg FROM stock WHERE product_id = ?", (pid,)).fetchone()
            have = round(row[0] if row else 0, 3)
            if have + 1e-9 < q:
                short.append(f"• {pid} {p['name']}: {fmt_qty(have, unit)} in the warehouse, "
                             f"{fmt_qty(q, unit)} to load")
        if short:
            raise ValidationError("Not enough stock in the Main Warehouse:\n" + "\n".join(short))
        if trip:
            trip_id, load_type = trip["id"], "TOPUP"
            if sr_id and sr_id != trip["sr_id"]:
                conn.execute("UPDATE route_trips SET sr_id = ? WHERE id = ?", (sr_id, trip_id))
            sr_id = sr_id or trip["sr_id"]
        else:
            trip_id = conn.execute("INSERT INTO route_trips (session_id, route_id, sr_id) VALUES (?, ?, ?)",
                                   (sid, route_id, sr_id or None)).lastrowid
            load_type = "INITIAL"
        no = _next_code(conn, "lorry_loads", "load_no", "LOAD", 5)
        lid = conn.execute(
            """INSERT INTO lorry_loads (load_no, trip_id, session_id, route_id, sr_id, load_type, load_date,
                                        total_kg, total_value, notes) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (no, trip_id, sid, route_id, sr_id or None, load_type, load_date, round(sum(qty.values()), 3),
             round(sum(q * costs[p] for p, q in qty.items()), 2), (notes or "").strip())).lastrowid
        for pid, q in qty.items():
            conn.execute("INSERT INTO lorry_load_items (load_id, product_id, quantity_kg, unit_cost) VALUES (?, ?, ?, ?)",
                         (lid, pid, q, costs[pid]))
            _apply_stock_change(conn, pid, -q, "LORRY_LOAD", no)
    return {"id": lid, "load_no": no, "load_type": load_type, "total_kg": round(sum(qty.values()), 3)}


def get_lorry_loads(session_id=None, route_id=None):
    sql = """SELECT l.*, r.name AS route, s.session_no, (SELECT name FROM sales_reps WHERE id = l.sr_id) AS sr,
                    (SELECT COUNT(*) FROM lorry_load_items WHERE load_id = l.id) AS item_count,
                    COALESCE((SELECT SUM(quantity_kg) FROM lorry_load_items WHERE load_id = l.id
                              AND unit_type_at_time = 'Packet'), 0) AS total_pkt
             FROM lorry_loads l JOIN routes r ON r.id = l.route_id JOIN sessions s ON s.id = l.session_id
             WHERE 1 = 1"""
    p = []
    if session_id == "ACTIVE":
        sql += " AND l.session_id = (SELECT id FROM sessions WHERE status = 'ACTIVE')"
    elif session_id:
        sql += " AND l.session_id = ?"
        p.append(session_id)
    if route_id:
        sql += " AND l.route_id = ?"
        p.append(route_id)
    sql += " ORDER BY l.id DESC"
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(sql, p).fetchall()]


def get_lorry_load(load_id):
    with get_connection() as conn:
        l = conn.execute("""SELECT l.*, r.name AS route, r.route_code, s.session_no, s.started_at,
                                   (SELECT name FROM sales_reps WHERE id = l.sr_id) AS sr
                            FROM lorry_loads l JOIN routes r ON r.id = l.route_id
                            JOIN sessions s ON s.id = l.session_id WHERE l.id = ?""", (load_id,)).fetchone()
        if not l:
            return None
        d = dict(l)
        d["items"] = [dict(r) for r in conn.execute(
            """SELECT li.*, p.name, c.name AS category FROM lorry_load_items li
               JOIN products p ON p.product_id = li.product_id JOIN categories c ON c.id = p.category_id
               WHERE li.load_id = ? ORDER BY c.name, li.product_id""", (load_id,)).fetchall()]
    return d


def unload_route(route_id, notes="", actuals=None) -> dict:
    """Route Unload & Close for the active session.
    actuals: {product_id: Actual Unload kg weighed at the warehouse}; missing products = Expected Unload.
       1. only the ACTUAL kg go back into Main Stock (ROUTE_UNLOAD), so the warehouse matches the scale
       2. expected - actual: up to the allowed threshold -> session_shrinkage_adjustments (at buying price);
          above it -> sr_shortages against the route's SR (at selling price)
       3. every OPEN bill of the route becomes DELIVERED -> Finance > Route Sale Settlements, and its net total
          is debited to the shop's credit ledger
       4. the route is CLOSED for this session.  All in one transaction."""
    from datetime import date as _date
    today = _date.today().isoformat()
    actuals = actuals or {}
    mode, value = get_shrink_rule()
    with get_connection() as conn:
        sid, trip = _active_trip(conn, route_id, "This route unload")
        if not trip:
            raise ValidationError("This route has no lorry loading in the current session.")
        if trip["status"] == "CLOSED":
            raise ValidationError("This route is already unloaded and closed.")
        stock = _lorry_stock(conn, trip["id"])
        bad = [f"• {pid}: loaded {v['loaded']:,.3f} kg, billed {v['sold']:,.3f} kg"
               for pid, v in stock.items() if v["remaining"] < -0.0005]
        if bad:
            raise ValidationError("More was billed than was loaded on this lorry:\n" + "\n".join(bad) +
                                  "\nAdd a Top-Up Load or correct the bills first.")
        for pid in actuals:
            if pid not in stock:
                raise ValidationError(f"{pid} was not loaded on this lorry.")
        unload_no = _next_code(conn, "route_trips", "unload_no", "UNL", 5)
        month = today[:7]
        un_kg = un_val = sh_kg = sh_val = so_kg = so_val = 0.0
        for pid, v in sorted(stock.items()):
            p = conn.execute("SELECT buying_price, selling_price FROM products WHERE product_id = ?", (pid,)).fetchone()
            cost, price = p["buying_price"], p["selling_price"]
            expected = round(max(v["remaining"], 0), 3)
            raw = actuals.get(pid, expected)
            try:
                actual = round(float(raw), 3)
            except (TypeError, ValueError):
                raise ValidationError(f"{pid}: Actual Unload must be a number.")
            if actual < 0:
                raise ValidationError(f"{pid}: Actual Unload can't be negative.")
            if is_packet(_unit_of(conn, pid)):
                # packets don't lose weight: whole packets only, and every missing packet is an SR shortage
                _check_unit_qty(conn, pid, actual, f"{pid} Actual Unload")
                missing, shrink, short = split_unload(v["loaded"], expected, actual, "KG", 0.0)
            else:
                missing, shrink, short = split_unload(v["loaded"], expected, actual, mode, value)
            conn.execute(
                """INSERT INTO route_unload_items (trip_id, product_id, loaded_kg, sold_kg, unload_kg, unit_cost,
                                                   expected_kg, actual_kg, shrink_kg, shortage_kg)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (trip["id"], pid, v["loaded"], v["sold"], actual, cost, expected, actual, shrink, short))
            if actual > 0.0005:
                _apply_stock_change(conn, pid, actual, "ROUTE_UNLOAD", unload_no)
                un_kg += actual
                un_val += actual * cost
            if abs(shrink) > 0.0005:
                val = round(shrink * cost, 2)
                conn.execute(
                    """INSERT INTO session_shrinkage_adjustments
                       (session_id, trip_id, route_id, sr_id, unload_no, period_month, product_id, loaded_kg,
                        expected_kg, actual_kg, shrink_kg, unit_cost, value)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (sid, trip["id"], route_id, trip["sr_id"], unload_no, month, pid, v["loaded"], expected, actual,
                     shrink, cost, val))
                sh_kg += shrink
                sh_val += val
            if short > 0.0005:
                val = round(short * price, 2)
                no = _next_code(conn, "sr_shortages", "shortage_no", "SRS", 5)
                conn.execute(
                    """INSERT INTO sr_shortages (shortage_no, session_id, trip_id, route_id, sr_id, unload_no,
                                                 period_month, product_id, shortage_kg, unit_price, value, unit_cost)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (no, sid, trip["id"], route_id, trip["sr_id"], unload_no, month, pid, short, price, val, cost))
                so_kg += short
                so_val += val
        bills = conn.execute(
            """SELECT id, bill_no, shop_id, order_date, net_total FROM sales_orders
               WHERE session_id = ? AND route_id = ? AND status = 'OPEN' ORDER BY id""", (sid, route_id)).fetchall()
        billed = round(sum(b["net_total"] for b in bills), 2)
        rec_no = _next_code(conn, "route_reconciliations", "rec_no", "REC", 5)
        rec_id = conn.execute(
            """INSERT INTO route_reconciliations (rec_no, trip_date, route_id, return_id, bill_count, billed_total,
                                                  return_value, net_sales, notes, session_id)
               VALUES (?, ?, ?, NULL, ?, ?, 0, ?, ?, ?)""",
            (rec_no, today, route_id, len(bills), billed, billed,
             (f"{unload_no} · " + (notes or "").strip()).strip(" ·"), sid)).lastrowid
        for b in bills:
            conn.execute("UPDATE sales_orders SET status = 'DELIVERED', updated_at = datetime('now','localtime') "
                         "WHERE id = ?", (b["id"],))
            conn.execute(
                """INSERT INTO shop_ledger (shop_id, entry_date, entry_type, reference, description, debit, recon_id)
                   VALUES (?, ?, 'SALE', ?, ?, ?, ?)""",
                (b["shop_id"], b["order_date"], b["bill_no"], f"Bill {b['bill_no']} · {unload_no}",
                 round(b["net_total"], 2), rec_id))
        conn.execute("""UPDATE route_trips SET status = 'CLOSED', closed_at = datetime('now','localtime'),
                               unload_no = ?, rec_id = ?, unload_kg = ?, unload_value = ?, notes = ?,
                               shrink_kg = ?, shrink_value = ?, shortage_kg = ?, shortage_value = ?, rule_text = ?
                        WHERE id = ?""",
                     (unload_no, rec_id, round(un_kg, 3), round(un_val, 2), (notes or trip["notes"] or "").strip(),
                      round(sh_kg, 3), round(sh_val, 2), round(so_kg, 3), round(so_val, 2),
                      shrink_rule_text(mode, value), trip["id"]))
    return {"unload_no": unload_no, "rec_no": rec_no, "bills": len(bills), "billed": billed,
            "unload_kg": round(un_kg, 3), "unload_value": round(un_val, 2),
            "loaded_kg": round(sum(v["loaded"] for v in stock.values()), 3),
            "sold_kg": round(sum(v["sold"] for v in stock.values()), 3),
            "shrink_kg": round(sh_kg, 3), "shrink_value": round(sh_val, 2),
            "shortage_kg": round(so_kg, 3), "shortage_value": round(so_val, 2), "sr_id": trip["sr_id"]}


# --------------------------------------------------------------------------- #
# Unload shrinkage & SR shortages
# --------------------------------------------------------------------------- #
SHORTAGE_STATUS = {"PENDING": "Pending", "RECOVERED": "Recovered (cash)", "DEDUCTED": "Deducted (salary)"}


def _loss_filters(alias, session_id=None, date_from=None, date_to=None, month=None, sr_id=None, route_id=None,
                  product_id=None):
    w, p = [], []
    if session_id:
        w.append(f"{alias}.session_id = ?")
        p.append(session_id)
    if date_from:
        w.append(f"date({alias}.created_at) >= ?")
        p.append(date_from)
    if date_to:
        w.append(f"date({alias}.created_at) <= ?")
        p.append(date_to)
    if month:
        w.append(f"{alias}.period_month = ?")
        p.append(month)
    if sr_id == 0:
        w.append(f"{alias}.sr_id IS NULL")
    elif sr_id:
        w.append(f"{alias}.sr_id = ?")
        p.append(sr_id)
    if route_id:
        w.append(f"{alias}.route_id = ?")
        p.append(route_id)
    if product_id:
        w.append(f"{alias}.product_id = ?")
        p.append(product_id)
    return (" AND " + " AND ".join(w)) if w else "", p


def get_shrinkage(**f):
    w, p = _loss_filters("a", **f)
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(
            f"""SELECT a.*, s.session_no, r.name AS route, COALESCE(sr.name, 'Unassigned') AS sr, pr.name AS product
                FROM session_shrinkage_adjustments a JOIN sessions s ON s.id = a.session_id
                JOIN routes r ON r.id = a.route_id LEFT JOIN sales_reps sr ON sr.id = a.sr_id
                JOIN products pr ON pr.product_id = a.product_id
                WHERE 1 = 1 {w} ORDER BY a.id""", p).fetchall()]


def get_sr_shortages(status=None, **f):
    w, p = _loss_filters("x", **f)
    if status:
        w += " AND x.status = ?"
        p.append(status)
    with get_connection() as conn:
        rows = [dict(r) for r in conn.execute(
            f"""SELECT x.*, s.session_no, r.name AS route, COALESCE(sr.name, 'Unassigned') AS sr, pr.name AS product
                FROM sr_shortages x JOIN sessions s ON s.id = x.session_id JOIN routes r ON r.id = x.route_id
                LEFT JOIN sales_reps sr ON sr.id = x.sr_id JOIN products pr ON pr.product_id = x.product_id
                WHERE 1 = 1 {w} ORDER BY x.id DESC""", p).fetchall()]
    for r in rows:
        r["status_label"] = SHORTAGE_STATUS[r["status"]]
    return rows


def resolve_sr_shortages(ids, status, day, notes=""):
    """Mark SR shortages as RECOVERED (paid in cash) or DEDUCTED (from salary/commission); PENDING undoes it."""
    if status not in SHORTAGE_STATUS:
        raise ValidationError("Unknown status.")
    if not ids:
        raise ValidationError("Select at least one shortage.")
    if status != "PENDING":
        _check_date(day)
    with get_connection() as conn:
        import payroll_db
        locked = payroll_db.is_payroll_settled_shortage(conn, ids)
        if locked:
            raise ValidationError("These shortages were deducted in a closed payroll month (Staff & Payroll), "
                                  "so they can't be changed here:\n" + ", ".join(locked))
        ph = ",".join("?" * len(ids))
        conn.execute(f"""UPDATE sr_shortages SET status = ?, resolved_date = ?, resolved_notes = ?
                         WHERE id IN ({ph})""",
                     (status, None if status == "PENDING" else day, (notes or "").strip(), *[int(i) for i in ids]))


def loss_totals(**f):
    """Shrinkage and SR shortage totals for a session / date range / month."""
    sh = get_shrinkage(**f)
    so = get_sr_shortages(**f)
    pk = lambda rows, k: sum(r[k] for r in rows if is_packet(r.get("unit_type_at_time")))   # noqa: E731
    sh_p, so_p = pk(sh, "shrink_kg"), pk(so, "shortage_kg")
    return {"shrink_kg": round(sum(r["shrink_kg"] for r in sh), 3),
            "shrink_text": fmt_unit_totals(sum(r["shrink_kg"] for r in sh) - sh_p, sh_p),   # kg · pkt apart
            "shortage_text": fmt_unit_totals(sum(r["shortage_kg"] for r in so) - so_p, so_p),
            "shrink_value": round(sum(r["value"] for r in sh), 2),
            "shortage_kg": round(sum(r["shortage_kg"] for r in so), 3),
            "shortage_value": round(sum(r["value"] for r in so), 2),
            "shortage_cost": round(sum(r["shortage_kg"] * r["unit_cost"] for r in so), 2),
            "shortage_pending": round(sum(r["value"] for r in so if r["status"] == "PENDING"), 2),
            "shortage_resolved": round(sum(r["value"] for r in so if r["status"] != "PENDING"), 2)}


def get_unload_items(trip_id):
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(
            """SELECT u.*, p.name AS product FROM route_unload_items u JOIN products p ON p.product_id = u.product_id
               WHERE u.trip_id = ? ORDER BY u.product_id""", (trip_id,)).fetchall()]


def get_closed_trips(search=""):
    sql = """SELECT t.*, r.name AS route, s.session_no, (SELECT name FROM sales_reps WHERE id = t.sr_id) AS sr,
                    COALESCE(rc.bill_count, 0) AS bills, COALESCE(rc.billed_total, 0) AS billed, rc.rec_no,
                    COALESCE((SELECT SUM(loaded_kg) FROM route_unload_items WHERE trip_id = t.id), 0) AS loaded_kg,
                    COALESCE((SELECT SUM(sold_kg) FROM route_unload_items WHERE trip_id = t.id), 0) AS sold_kg,
                    COALESCE((SELECT SUM(loaded_kg) FROM route_unload_items WHERE trip_id = t.id AND unit_type_at_time = 'Packet'), 0) AS loaded_pkt,
                    COALESCE((SELECT SUM(sold_kg) FROM route_unload_items WHERE trip_id = t.id AND unit_type_at_time = 'Packet'), 0) AS sold_pkt,
                    COALESCE((SELECT SUM(unload_kg) FROM route_unload_items WHERE trip_id = t.id AND unit_type_at_time = 'Packet'), 0) AS unload_pkt,
                    COALESCE((SELECT SUM(shrink_kg) FROM route_unload_items WHERE trip_id = t.id AND unit_type_at_time = 'Packet'), 0) AS shrink_pkt,
                    COALESCE((SELECT SUM(shortage_kg) FROM route_unload_items WHERE trip_id = t.id AND unit_type_at_time = 'Packet'), 0) AS shortage_pkt
             FROM route_trips t JOIN routes r ON r.id = t.route_id JOIN sessions s ON s.id = t.session_id
             LEFT JOIN route_reconciliations rc ON rc.id = t.rec_id
             WHERE t.status = 'CLOSED'"""
    p = []
    if search:
        sql += " AND (t.unload_no LIKE ? OR r.name LIKE ? OR s.session_no LIKE ?)"
        p += [f"%{search}%"] * 3
    sql += " ORDER BY t.closed_at DESC"
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(sql, p).fetchall()]


def get_open_bill_lines(route_id, order_date=None):
    """Lines of the active session's OPEN bills on a route (whatever day they were made):
    everything that went out on that van and hasn't been reconciled yet."""
    sql = """SELECT si.id AS sales_item_id, so.id AS order_id, so.bill_no, so.order_date, sh.name AS shop,
                    si.product_id, p.name AS product, si.quantity_kg, si.unit_price, si.line_total,
                    si.unit_type_at_time
             FROM sales_items si
             JOIN sales_orders so ON so.id = si.order_id
             JOIN shops sh ON sh.id = so.shop_id
             JOIN products p ON p.product_id = si.product_id
             WHERE so.route_id = ? AND so.status = 'OPEN'
               AND so.session_id = (SELECT id FROM sessions WHERE status = 'ACTIVE')"""
    params = [route_id]
    if order_date:
        _check_date(order_date)
        sql += " AND so.order_date = ?"
        params.append(order_date)
    sql += " ORDER BY sh.name COLLATE NOCASE, so.bill_no, si.id"
    with get_connection() as conn:
        rows = conn.execute(sql, params).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["net_price"] = round(d["line_total"] / d["quantity_kg"], 4) if d["quantity_kg"] else 0
        out.append(d)
    return out


def get_open_trips():
    """Routes whose lorry is out (LOADED) in the active session — still to be unloaded & closed."""
    return get_route_trips(status="LOADED")


def reconcile_route(route_id, order_ids, returns, notes="", rec_date=None) -> dict:
    """Close a van's trip inside the active session (the bills may be from several days):
       - returns: {sales_item_id: returned_kg}; each is added back to Main Stock
       - every bill in order_ids is marked DELIVERED (no more edits / cancels) and becomes
         visible to Finance > Route Sale Settlements
       - each bill's net sale (bill net - its returns) is debited to the shop's ledger
    All in one transaction."""
    from datetime import date as _date
    rec_date = rec_date or _date.today().isoformat()
    _check_date(rec_date)
    if not route_id:
        raise ValidationError("Please select a route.")
    if not order_ids:
        raise ValidationError("There are no pending bills for this route in the active session.")
    order_ids = [int(o) for o in order_ids]

    with get_connection() as conn:
        sid = _ensure_open(conn, rec_date, "This reconciliation")
        ph = ",".join("?" * len(order_ids))
        bills = conn.execute(
            f"SELECT id, bill_no, status, route_id, session_id FROM sales_orders WHERE id IN ({ph})",
            order_ids).fetchall()
        if len(bills) != len(order_ids):
            raise ValidationError("Some bills no longer exist. Please reload.")
        for b in bills:
            if b["status"] != "OPEN" or b["route_id"] != route_id or b["session_id"] != sid:
                raise ValidationError(f"{b['bill_no']} has changed (edited, cancelled or already reconciled). "
                                      "Please reload.")

        items = {}
        for item_id, raw in (returns or {}).items():
            try:
                qty = round(float(raw or 0), 3)
            except (TypeError, ValueError):
                raise ValidationError("Returned quantities must be numbers.")
            if qty < 0:
                raise ValidationError("Returned quantity cannot be negative.")
            if qty == 0:
                continue
            it = conn.execute(
                f"""SELECT si.id, si.order_id, si.product_id, si.quantity_kg, si.line_total, so.bill_no
                    FROM sales_items si JOIN sales_orders so ON so.id = si.order_id
                    WHERE si.id = ? AND si.order_id IN ({ph})""", (int(item_id), *order_ids)).fetchone()
            if not it:
                raise ValidationError("A returned item doesn't belong to these bills. Please reload.")
            if qty > it["quantity_kg"] + 1e-9:
                raise ValidationError(f"{it['bill_no']} {it['product_id']}: can't return {qty:,.3f} kg — "
                                      f"only {it['quantity_kg']:,.3f} kg was billed.")
            net_price = it["line_total"] / it["quantity_kg"]
            value = round(qty * net_price, 2)
            if abs(qty - it["quantity_kg"]) < 1e-9:      # full return: exactly the line value
                value = round(it["line_total"], 2)
            items[it["id"]] = (it, qty, round(net_price, 4), value)

        return_no, ret_id = None, None
        total_kg = round(sum(v[1] for v in items.values()), 3)
        total_value = round(sum(v[3] for v in items.values()), 2)
        if items:
            return_no = _next_code(conn, "sales_returns", "return_no", "RET", 5)
            ret_id = conn.execute(
                """INSERT INTO sales_returns (return_no, trip_date, route_id, total_kg, total_value, notes, session_id)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (return_no, rec_date, route_id, total_kg, total_value, (notes or "").strip(), sid)).lastrowid
            for it, qty, price, value in items.values():
                conn.execute(
                    """INSERT INTO sales_return_items
                       (return_id, order_id, sales_item_id, product_id, quantity_kg, unit_net_price, value)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (ret_id, it["order_id"], it["id"], it["product_id"], qty, price, value))
                _apply_stock_change(conn, it["product_id"], qty, "SALE_RETURN", return_no)

        conn.execute(
            f"""UPDATE sales_orders SET status = 'DELIVERED', updated_at = datetime('now','localtime')
                WHERE id IN ({ph})""", order_ids)

        rec_no = _next_code(conn, "route_reconciliations", "rec_no", "REC", 5)
        ret_by_order = {}
        for it, qty, price, value in items.values():
            ret_by_order[it["order_id"]] = round(ret_by_order.get(it["order_id"], 0) + value, 2)
        bill_rows = conn.execute(
            f"SELECT id, bill_no, shop_id, order_date, net_total FROM sales_orders WHERE id IN ({ph}) ORDER BY id",
            order_ids).fetchall()
        billed = round(sum(b["net_total"] for b in bill_rows), 2)
        net_sales = round(billed - total_value, 2)
        rec_id = conn.execute(
            """INSERT INTO route_reconciliations (rec_no, trip_date, route_id, return_id, bill_count,
                                                  billed_total, return_value, net_sales, notes, session_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (rec_no, rec_date, route_id, ret_id, len(bill_rows), billed, total_value,
             net_sales, (notes or "").strip(), sid)).lastrowid
        for b in bill_rows:
            ret = ret_by_order.get(b["id"], 0.0)
            net = round(b["net_total"] - ret, 2)
            desc = f"Bill {b['bill_no']} · {rec_no}"
            if ret:
                desc += f" · billed Rs. {b['net_total']:,.2f}, returns Rs. {ret:,.2f}"
            conn.execute(
                """INSERT INTO shop_ledger (shop_id, entry_date, entry_type, reference, description, debit, recon_id)
                   VALUES (?, ?, 'SALE', ?, ?, ?, ?)""", (b["shop_id"], b["order_date"], b["bill_no"], desc, net,
                                                          rec_id))
    return {"return_no": return_no, "rec_no": rec_no, "bills": len(order_ids), "total_kg": total_kg,
            "total_value": total_value, "billed": billed, "net_sales": net_sales}


def complete_day_end(order_date, route_id, order_ids, returns, notes=""):
    """Old name, kept for compatibility."""
    return reconcile_route(route_id, order_ids, returns, notes)


def get_returns(search: str = ""):
    sql = """
        SELECT sr.*, r.name AS route,
               (SELECT COUNT(*) FROM sales_return_items WHERE return_id = sr.id) AS item_count
        FROM sales_returns sr JOIN routes r ON r.id = sr.route_id WHERE 1 = 1
    """
    params = []
    if search:
        sql += " AND (sr.return_no LIKE ? OR r.name LIKE ? OR sr.trip_date LIKE ?)"
        params += [f"%{search}%"] * 3
    sql += " ORDER BY sr.id DESC"
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def get_return_items(return_id):
    with get_connection() as conn:
        rows = conn.execute(
            """SELECT ri.*, p.name AS product, so.bill_no, sh.name AS shop
               FROM sales_return_items ri
               JOIN products p ON p.product_id = ri.product_id
               JOIN sales_orders so ON so.id = ri.order_id
               JOIN shops sh ON sh.id = so.shop_id
               WHERE ri.return_id = ? ORDER BY sh.name COLLATE NOCASE, ri.id""", (return_id,)).fetchall()
    return [dict(r) for r in rows]


# --------------------------------------------------------------------------- #
# Stock adjustments
# --------------------------------------------------------------------------- #
ADJ_REASONS = {"DAMAGED": "Damaged", "EXPIRED": "Expired", "COUNT": "Count Correction"}
ADJ_MOVEMENT = {"DAMAGED": "ADJ_DAMAGED", "EXPIRED": "ADJ_EXPIRED", "COUNT": "ADJ_COUNT"}


def preview_adj_no() -> str:
    with get_connection() as conn:
        return _next_code(conn, "stock_adjustments", "adj_no", "ADJ", 5)


def save_stock_adjustment(adj_date, items, notes="") -> dict:
    """items: list of dicts
         {product_id, reason: 'DAMAGED'|'EXPIRED', quantity_kg: kg to deduct, note}
         {product_id, reason: 'COUNT', counted_kg: physical kg counted, note}
    Count corrections are worked out against the stock *at the moment of saving*
    (after any damaged/expired lines for the same product in this adjustment).
    Everything is one transaction. Returns {"adj_no", "total_kg", "total_value", "lines"}.
    """
    _check_date(adj_date)
    if not items:
        raise ValidationError("Add at least one item.")
    clean = []
    for it in items:
        reason = it.get("reason")
        if reason == "COUNT":
            raise ValidationError("Physical counts are entered in the Count Correction tab now (kept separate from "
                                  "Damaged / Expired).")
        if reason not in ADJ_REASONS:
            raise ValidationError("Each line needs a reason: Damaged, Expired or Count Correction.")
        try:
            if reason == "COUNT":
                val = round(float(it["counted_kg"]), 3)
                if val < 0:
                    raise ValidationError("Physical count cannot be negative.")
            else:
                val = round(float(it["quantity_kg"]), 3)
                if val <= 0:
                    raise ValidationError("Quantity to deduct must be greater than 0.")
        except (TypeError, ValueError, KeyError):
            raise ValidationError("Quantities must be numbers.")
        clean.append((it["product_id"], reason, val, (it.get("note") or "").strip()))
    # deductions first, then count corrections, so a count always sets the final figure
    clean.sort(key=lambda c: c[1] == "COUNT")

    with get_connection() as conn:
        sid = _ensure_open(conn, adj_date, "This adjustment")
        stock = {}
        cost = {}
        for pid, *_ in clean:
            p = conn.execute("SELECT buying_price FROM products WHERE product_id = ?", (pid,)).fetchone()
            if not p:
                raise ValidationError(f"Product {pid} no longer exists.")
            cost[pid] = p[0]
            row = conn.execute("SELECT quantity_kg FROM stock WHERE product_id = ?", (pid,)).fetchone()
            stock[pid] = round(row[0] if row else 0.0, 3)
        for pid, reason, val, _ in clean:
            _check_unit_qty(conn, pid, val)                # Packet items: whole packets only

        lines = []
        for pid, reason, val, note in clean:
            before = stock[pid]
            change = round(val - before, 3) if reason == "COUNT" else -val
            if before + change < -1e-9:
                raise ValidationError(f"{pid}: only {before:,.3f} kg in stock — can't deduct {val:,.3f} kg.")
            stock[pid] = round(before + change, 3)
            lines.append((pid, reason, before, change, cost[pid], round(change * cost[pid], 2), note))
        if all(abs(l[3]) < 0.0005 for l in lines):
            raise ValidationError("Nothing to change — the counted stock already matches the system.")

        adj_no = _next_code(conn, "stock_adjustments", "adj_no", "ADJ", 5)
        total_kg = round(sum(l[3] for l in lines), 3)
        total_value = round(sum(l[5] for l in lines), 2)
        aid = conn.execute(
            "INSERT INTO stock_adjustments (adj_no, adj_date, total_kg, total_value, notes, session_id) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (adj_no, adj_date, total_kg, total_value, (notes or "").strip(), sid)).lastrowid
        for pid, reason, before, change, unit, value, note in lines:
            if abs(change) < 0.0005:
                continue      # a count that already matched: nothing to record
            conn.execute(
                """INSERT INTO stock_adjustment_items
                   (adjustment_id, product_id, reason, system_kg, change_kg, unit_cost, value, note)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""", (aid, pid, reason, before, change, unit, value, note))
            _apply_stock_change(conn, pid, change, ADJ_MOVEMENT[reason], adj_no)
    return {"adj_no": adj_no, "total_kg": total_kg, "total_value": total_value, "lines": lines}


# --------------------------------------------------------------------------- #
# Count Correction (physical stocktake) — separate from Damaged/Expired, sessions and session loss
# --------------------------------------------------------------------------- #
def preview_cc_no() -> str:
    with get_connection() as conn:
        return _next_code(conn, "count_corrections", "cc_no", "CC", 3)


def save_count_correction(cc_date, counts, notes="") -> dict:
    """counts: {product_id: actual physical kg (number / text) or None/'' for not counted}.
    Every counted product whose Actual differs from the live Main Stock is set to Actual; all of them are saved
    as ONE batch (CC-001 …). Stock Log type 'Count Correction'. Not tied to any session, never part of session
    loss / unload shrinkage / session P&L. Returns the batch summary."""
    check_not_future(cc_date, "Count date")
    clean = {}
    for pid, v in (counts or {}).items():
        if v in (None, ""):
            continue
        try:
            q = round(float(str(v).replace(",", "")), 3)
        except ValueError:
            raise ValidationError(f"{pid}: Actual Physical Stock must be a number.", "actual")
        if q < 0:
            raise ValidationError(f"{pid}: Actual Physical Stock can't be negative.", "actual")
        clean[pid] = q
    if not clean:
        raise ValidationError("Enter the Actual Physical Stock for at least one product.", "actual")
    with get_connection() as conn:
        month_lock_error(conn, cc_date, "This count correction")
        lines = []
        for pid, actual in clean.items():
            p = conn.execute("SELECT buying_price FROM products WHERE product_id = ?", (pid,)).fetchone()
            if not p:
                raise ValidationError(f"Product {pid} no longer exists.")
            unit = _check_unit_qty(conn, pid, actual)       # Packet items: whole packets only
            row = conn.execute("SELECT quantity_kg FROM stock WHERE product_id = ?", (pid,)).fetchone()
            before = round(row[0] if row else 0.0, 3)
            diff = round(actual - before, 3)
            if diff > 0.0005:                              # count corrections may only LOWER stock
                raise ValidationError(f"{pid}: the count ({fmt_qty(actual, unit)}) is more than the system stock "
                                      f"({fmt_qty(before, unit)}). A Count Correction can only reduce stock — record "
                                      "extra stock through Inward Stock (GRN) instead.", "actual")
            if abs(diff) < 0.0005:
                continue                                   # matches the system — nothing to record
            lines.append((pid, before, actual, diff, p[0], round(diff * p[0], 2)))
        if not lines:
            raise ValidationError("Nothing to save — every counted product already matches the system stock.")
        no = _next_code(conn, "count_corrections", "cc_no", "CC", 3)
        surplus = round(sum(l[5] for l in lines if l[5] > 0), 2)
        deficit = round(sum(l[5] for l in lines if l[5] < 0), 2)
        cid = conn.execute(
            """INSERT INTO count_corrections (cc_no, cc_date, items, net_kg, surplus_value, deficit_value, net_value,
                                              notes) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (no, cc_date, len(lines), round(sum(l[3] for l in lines), 3), surplus, deficit,
             round(surplus + deficit, 2), clean_text(notes))).lastrowid
        for pid, before, actual, diff, cost, value in lines:
            conn.execute("""INSERT INTO count_correction_items (correction_id, product_id, system_kg, actual_kg,
                                diff_kg, unit_cost, value) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                         (cid, pid, before, actual, diff, cost, value))
            _apply_stock_change(conn, pid, diff, "COUNT_CORRECTION", no)
    return {"cc_no": no, "items": len(lines), "net_kg": round(sum(l[3] for l in lines), 3), "surplus": surplus,
            "deficit": deficit, "net": round(surplus + deficit, 2)}


def get_count_corrections(search=""):
    sql = "SELECT * FROM count_corrections WHERE 1 = 1"
    p = []
    if search:
        sql += """ AND (cc_no LIKE ? OR cc_date LIKE ? OR notes LIKE ? OR id IN (SELECT i.correction_id
                   FROM count_correction_items i JOIN products pr ON pr.product_id = i.product_id
                   WHERE pr.name LIKE ? OR i.product_id LIKE ?))"""
        p += [f"%{search}%"] * 5
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(sql + " ORDER BY id DESC", p).fetchall()]


def get_count_correction_items(correction_id):
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(
            """SELECT i.*, p.name AS product, c.name AS category FROM count_correction_items i
               JOIN products p ON p.product_id = i.product_id JOIN categories c ON c.id = p.category_id
               WHERE i.correction_id = ? ORDER BY i.id""", (correction_id,)).fetchall()]


def get_adjustments(search: str = ""):
    sql = """
        SELECT a.*, (SELECT COUNT(*) FROM stock_adjustment_items WHERE adjustment_id = a.id) AS item_count,
               (SELECT GROUP_CONCAT(DISTINCT reason) FROM stock_adjustment_items WHERE adjustment_id = a.id)
                   AS reasons
        FROM stock_adjustments a WHERE 1 = 1
    """
    params = []
    if search:
        sql += """ AND (a.adj_no LIKE ? OR a.adj_date LIKE ? OR a.notes LIKE ? OR a.id IN
                   (SELECT ai.adjustment_id FROM stock_adjustment_items ai JOIN products p
                      ON p.product_id = ai.product_id WHERE p.name LIKE ? OR ai.product_id LIKE ? OR ai.note LIKE ?))"""
        params += [f"%{search}%"] * 6
    sql += " ORDER BY a.id DESC"
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def get_adjustment_items(adjustment_id):
    with get_connection() as conn:
        rows = conn.execute(
            """SELECT ai.*, p.name AS product FROM stock_adjustment_items ai
               JOIN products p ON p.product_id = ai.product_id
               WHERE ai.adjustment_id = ? ORDER BY ai.id""", (adjustment_id,)).fetchall()
    return [dict(r) for r in rows]


# --------------------------------------------------------------------------- #
# Stock log (full history of a product)
# --------------------------------------------------------------------------- #
MOVEMENT_LABELS = {
    "PURCHASE": "Purchase (in)",
    "SALE": "Sale (out)",
    "SALE_EDIT": "Bill edited",
    "SALE_CANCEL": "Bill cancelled",
    "SALE_RETURN": "Day-end return",
    "ADJ_DAMAGED": "Damaged",
    "ADJ_EXPIRED": "Expired",
    "ADJ_COUNT": "Count Correction (old adjustment)",
    "COUNT_CORRECTION": "Count Correction",
    "LORRY_LOAD": "Lorry Loading (out)",
    "OWN_SHOP_TRANSFER": "Transfer to Own Shop",
    "ROUTE_UNLOAD": "Route Unload",
    "OPENING": "Opening stock (fresh start)",
}
MOVEMENT_GROUPS = {
    "Purchases": ["PURCHASE"],
    "Lorry Loading": ["LORRY_LOAD"],
    "Transfer to Own Shops": ["OWN_SHOP_TRANSFER"],
    "Route Unload": ["ROUTE_UNLOAD"],
    "Sales (old direct bills)": ["SALE", "SALE_EDIT", "SALE_CANCEL"],
    "Returns": ["SALE_RETURN"],
    "Damaged / Expired": ["ADJ_DAMAGED", "ADJ_EXPIRED"],
    "Count Corrections": ["COUNT_CORRECTION", "ADJ_COUNT"],
    "Opening stock": ["OPENING"],
}


def get_stock_log(product_id=None, date_from=None, date_to=None, types=None):
    """Movements (oldest first) with who/what they relate to and a running balance.

    Returns (rows, opening_balance). opening_balance is the product's stock just
    before date_from (0 when no date filter). Balances are only meaningful when a
    single product is chosen and no type filter is applied.
    """
    for d in (date_from, date_to):
        if d:
            _check_date(d)
    where, params = ["1 = 1"], []
    if product_id:
        where.append("m.product_id = ?")
        params.append(product_id)
    if date_from:
        where.append("date(m.created_at) >= ?")
        params.append(date_from)
    if date_to:
        where.append("date(m.created_at) <= ?")
        params.append(date_to)
    if types:
        where.append(f"m.movement_type IN ({','.join('?' * len(types))})")
        params += list(types)

    with get_connection() as conn:
        rows = [dict(r) for r in conn.execute(
            f"""SELECT m.id, m.created_at, m.product_id, p.name AS product, m.movement_type, m.reference,
                       m.change_kg
                FROM stock_movements m JOIN products p ON p.product_id = m.product_id
                WHERE {' AND '.join(where)} ORDER BY m.id""", params).fetchall()]

        opening = 0.0
        if product_id and date_from:
            opening = conn.execute(
                "SELECT COALESCE(SUM(change_kg),0) FROM stock_movements WHERE product_id = ? "
                "AND date(created_at) < ?", (product_id, date_from)).fetchone()[0]

        # who / what each movement relates to
        refs = {r["reference"] for r in rows}
        party = {}
        for grn, sup, d in conn.execute(
                "SELECT pi.grn_no, s.name, pi.invoice_date FROM purchase_invoices pi "
                "JOIN suppliers s ON s.id = pi.supplier_id"):
            if grn in refs:
                party[grn] = (f"Supplier: {sup}", d)
        grn_free = {}                                   # (GRN, product) -> free qty included in that movement
        for grn, pid, free, unit in conn.execute(
                "SELECT pi.grn_no, pit.product_id, SUM(pit.free_qty), MAX(pit.unit_type_at_time) "
                "FROM purchase_items pit JOIN purchase_invoices pi ON pi.id = pit.invoice_id "
                "WHERE pit.free_qty > 0 GROUP BY pi.grn_no, pit.product_id"):
            if grn in refs:
                grn_free[(grn, pid)] = fmt_qty(free, unit)
        for bill, shop, route, d in conn.execute(
                "SELECT so.bill_no, sh.name, r.name, so.order_date FROM sales_orders so "
                "JOIN shops sh ON sh.id = so.shop_id JOIN routes r ON r.id = so.route_id"):
            if bill in refs:
                party[bill] = (f"Shop: {shop} ({route})", d)
        ret_shops = {}
        for ret, pid, shop, route, d in conn.execute(
                "SELECT sr.return_no, ri.product_id, sh.name, r.name, sr.trip_date FROM sales_return_items ri "
                "JOIN sales_returns sr ON sr.id = ri.return_id JOIN sales_orders so ON so.id = ri.order_id "
                "JOIN shops sh ON sh.id = so.shop_id JOIN routes r ON r.id = sr.route_id"):
            if ret in refs:
                e = ret_shops.setdefault((ret, pid), [route, d, []])
                if shop not in e[2]:
                    e[2].append(shop)
        adj_notes = {}
        for adj, pid, reason, note, hnote, d in conn.execute(
                "SELECT a.adj_no, ai.product_id, ai.reason, ai.note, a.notes, a.adj_date "
                "FROM stock_adjustment_items ai JOIN stock_adjustments a ON a.id = ai.adjustment_id"):
            if adj in refs:
                adj_notes[(adj, pid, ADJ_MOVEMENT[reason])] = (note or hnote, d)
        for cc, pid, sys_kg, act, notes, d in conn.execute(
                "SELECT c.cc_no, i.product_id, i.system_kg, i.actual_kg, c.notes, c.cc_date "
                "FROM count_correction_items i JOIN count_corrections c ON c.id = i.correction_id"):
            if cc in refs:
                adj_notes[(cc, pid, "COUNT_CORRECTION")] = (
                    f"Physical count {act:,.3f} kg (system {sys_kg:,.3f} kg)" + (f" · {notes}" if notes else ""), d)

    bal = opening
    for r in rows:
        bal = round(bal + r["change_kg"], 3)
        r["balance"] = bal
        r["type_label"] = MOVEMENT_LABELS.get(r["movement_type"], r["movement_type"])
        r["in_kg"] = r["change_kg"] if r["change_kg"] > 0 else 0.0
        r["out_kg"] = -r["change_kg"] if r["change_kg"] < 0 else 0.0
        ref, pid = r["reference"], r["product_id"]
        detail, doc_date = "", ""
        if ref in party:
            detail, doc_date = party[ref]
            if (ref, r["product_id"]) in grn_free:
                detail += f" · incl. {grn_free[(ref, r['product_id'])]} free issue"
        elif (ref, pid) in ret_shops:
            route, doc_date, shops = ret_shops[(ref, pid)]
            detail = f"Returned by {', '.join(shops)} ({route})"
        elif (ref, pid, r["movement_type"]) in adj_notes:
            note, doc_date = adj_notes[(ref, pid, r["movement_type"])]
            detail = note or ""
        r["detail"] = detail
        r["doc_date"] = doc_date
    return rows, round(opening, 3)


def verify_stock():
    """Rebuild every product's stock from its movement history and compare with Main Stock.
    Returns a list of mismatches: [{product_id, name, stock_kg, ledger_kg, difference}]."""
    with get_connection() as conn:
        rows = conn.execute(
            """SELECT p.product_id, p.name, COALESCE(s.quantity_kg, 0) AS stock_kg,
                      COALESCE((SELECT SUM(change_kg) FROM stock_movements m WHERE m.product_id = p.product_id), 0)
                          AS ledger_kg
               FROM products p LEFT JOIN stock s ON s.product_id = p.product_id""").fetchall()
    bad = []
    for r in rows:
        diff = round(r["stock_kg"] - r["ledger_kg"], 3)
        if abs(diff) >= 0.0005:
            bad.append({**dict(r), "difference": diff})
    return bad, len(rows)


# --------------------------------------------------------------------------- #
# Route reconciliations + shop credit ledgers
# --------------------------------------------------------------------------- #
def get_reconciliations(search: str = ""):
    sql = """
        SELECT rc.*, r.name AS route, sr.return_no, COALESCE(sr.total_kg, 0) AS return_kg,
               COALESCE(s.session_no, '') AS session_no
        FROM route_reconciliations rc
        JOIN routes r ON r.id = rc.route_id
        LEFT JOIN sales_returns sr ON sr.id = rc.return_id
        LEFT JOIN sessions s ON s.id = rc.session_id
        WHERE 1 = 1
    """
    params = []
    if search:
        sql += " AND (rc.rec_no LIKE ? OR r.name LIKE ? OR rc.trip_date LIKE ? OR s.session_no LIKE ?)"
        params += [f"%{search}%"] * 4
    sql += " ORDER BY rc.id DESC"
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def get_reconciliation_shops(recon_id):
    """Per-shop result of a reconciliation (from the ledger entries it posted)."""
    with get_connection() as conn:
        rows = conn.execute(
            """SELECT sh.name AS shop, sh.shop_code, l.reference AS bill_no, so.net_total AS billed,
                      COALESCE((SELECT SUM(value) FROM sales_return_items WHERE order_id = so.id), 0) AS returns,
                      COALESCE((SELECT SUM(quantity_kg) FROM sales_return_items WHERE order_id = so.id), 0) AS return_kg,
                      l.debit AS net_sale
               FROM shop_ledger l
               JOIN shops sh ON sh.id = l.shop_id
               JOIN sales_orders so ON so.bill_no = l.reference
               WHERE l.recon_id = ? ORDER BY sh.name COLLATE NOCASE""", (recon_id,)).fetchall()
    return [dict(r) for r in rows]


def get_shop_balances(search: str = "", route_id=None):
    sql = """
        SELECT sh.id, sh.shop_code, sh.name, sh.phone, r.name AS route, sh.route_id,
               COALESCE(SUM(l.debit), 0) AS total_debit, COALESCE(SUM(l.credit), 0) AS total_credit,
               ROUND(COALESCE(SUM(l.debit - l.credit), 0), 2) AS balance,
               MAX(l.entry_date) AS last_entry
        FROM shops sh
        JOIN routes r ON r.id = sh.route_id
        LEFT JOIN shop_ledger l ON l.shop_id = sh.id
        WHERE 1 = 1
    """
    params = []
    if search:
        sql += " AND (sh.name LIKE ? OR sh.shop_code LIKE ? OR sh.phone LIKE ?)"
        params += [f"%{search}%"] * 3
    if route_id:
        sql += " AND sh.route_id = ?"
        params.append(route_id)
    sql += " GROUP BY sh.id ORDER BY r.name COLLATE NOCASE, sh.name COLLATE NOCASE"
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def get_shop_balance(shop_id) -> float:
    with get_connection() as conn:
        return round(conn.execute("SELECT COALESCE(SUM(debit - credit), 0) FROM shop_ledger WHERE shop_id = ?",
                                  (shop_id,)).fetchone()[0], 2)


def get_shop_ledger(shop_id):
    """Entries oldest first with running balance."""
    with get_connection() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM shop_ledger WHERE shop_id = ? ORDER BY entry_date, id", (shop_id,)).fetchall()]
    bal = 0.0
    for r in rows:
        bal = round(bal + r["debit"] - r["credit"], 2)
        r["balance"] = bal
    return rows


# --------------------------------------------------------------------------- #
# Sessions (a delivery cycle of 1, 2, 3 ... days; replaces Global Day-End)
# --------------------------------------------------------------------------- #
def get_active_session():
    with get_connection() as conn:
        r = conn.execute("SELECT * FROM sessions WHERE status = 'ACTIVE'").fetchone()
    return dict(r) if r else None


def get_session(session_id):
    with get_connection() as conn:
        r = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
    return dict(r) if r else None


def get_sessions(status=None):
    sql, p = """SELECT s.*,
                       (SELECT COUNT(*) FROM sales_orders WHERE session_id = s.id AND status != 'CANCELLED') AS bill_count,
                       (SELECT COUNT(*) FROM sales_orders WHERE session_id = s.id AND status = 'OPEN') AS open_bills
                FROM sessions s""", []
    if status:
        sql += " WHERE s.status = ?"
        p.append(status)
    sql += " ORDER BY s.id DESC"
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(sql, p).fetchall()]


def session_duration(ses):
    """'2026/11/20 to 2026/11/23' (an active session runs 'to now (active)')."""
    a = (ses["started_at"] or "")[:10].replace("-", "/")
    b = (ses["ended_at"] or "")[:10].replace("-", "/") if ses.get("ended_at") else "now (active)"
    return f"{a} to {b}"


def session_label(ses):
    """Dropdown text, e.g. 'SES-001 (2026/11/20 to 2026/11/23)'."""
    return f'{ses["session_no"]} ({session_duration(ses)})'


def session_header(session_id):
    """Report header, e.g. 'Session: SES-001 | Duration: 2026/11/20 to 2026/11/23'."""
    ses = get_session(session_id)
    if not ses:
        raise ValidationError("That session no longer exists.")
    return f'Session: {ses["session_no"]} | Duration: {session_duration(ses)}'


def preview_session_no():
    with get_connection() as conn:
        return _next_code(conn, "sessions", "session_no", "SES", 3)


def start_session(notes="") -> dict:
    with get_connection() as conn:
        act = conn.execute("SELECT session_no FROM sessions WHERE status = 'ACTIVE'").fetchone()
        if act:
            raise ValidationError(f"{act[0]} is still active. End it before starting a new session.")
        no = _next_code(conn, "sessions", "session_no", "SES", 3)
        sid = conn.execute("INSERT INTO sessions (session_no, start_notes) VALUES (?, ?)",
                           (no, (notes or "").strip())).lastrowid
    return get_session(sid)


def session_status(session_id=None) -> dict:
    """Everything the Sessions screen / session report needs. Default: the active session."""
    with get_connection() as conn:
        if session_id:
            ses = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        else:
            ses = conn.execute("SELECT * FROM sessions WHERE status = 'ACTIVE'").fetchone()
        if not ses:
            return None
        sid = ses["id"]
        # routes still to "Unload & Close": lorries out, plus any open bill without a lorry trip
        pending = [dict(r) for r in conn.execute(
            """SELECT r.name AS route, COUNT(so.id) AS bills,
                      COALESCE(GROUP_CONCAT(so.bill_no, ', '), 'no bills yet') AS bill_nos,
                      ROUND(COALESCE(SUM(so.net_total), 0), 2) AS value, MIN(so.order_date) AS first_date
               FROM route_trips t JOIN routes r ON r.id = t.route_id
               LEFT JOIN sales_orders so ON so.session_id = t.session_id AND so.route_id = t.route_id
                                        AND so.status = 'OPEN'
               WHERE t.session_id = ? AND t.status = 'LOADED'
               GROUP BY t.id
               UNION ALL
               SELECT r.name, COUNT(*), GROUP_CONCAT(so.bill_no, ', '), ROUND(SUM(so.net_total), 2), MIN(so.order_date)
               FROM sales_orders so JOIN routes r ON r.id = so.route_id
               WHERE so.session_id = ? AND so.status = 'OPEN' AND NOT EXISTS
                     (SELECT 1 FROM route_trips t WHERE t.session_id = so.session_id AND t.route_id = so.route_id
                        AND t.status = 'LOADED')
               GROUP BY so.route_id""", (sid, sid)).fetchall()]
        b = conn.execute(
            """SELECT COUNT(*) AS n,
                      SUM(CASE WHEN status = 'DELIVERED' THEN 1 ELSE 0 END) AS delivered,
                      SUM(CASE WHEN status = 'CANCELLED' THEN 1 ELSE 0 END) AS cancelled,
                      SUM(CASE WHEN status = 'OPEN' THEN 1 ELSE 0 END) AS open,
                      COALESCE(SUM(CASE WHEN status != 'CANCELLED' THEN net_total END), 0) AS billed,
                      MIN(CASE WHEN status != 'CANCELLED' THEN order_date END) AS first_date,
                      MAX(CASE WHEN status != 'CANCELLED' THEN order_date END) AS last_date
               FROM sales_orders WHERE session_id = ?""", (sid,)).fetchone()
        ret = conn.execute(
            """SELECT COALESCE(SUM(ri.value), 0), COALESCE(SUM(ri.quantity_kg), 0)
               FROM sales_return_items ri JOIN sales_orders so ON so.id = ri.order_id
               WHERE so.session_id = ?""", (sid,)).fetchone()
        purchases = conn.execute("SELECT COALESCE(SUM(total_amount), 0), COUNT(*) FROM purchase_invoices "
                                 "WHERE session_id = ?", (sid,)).fetchone()
        adj = conn.execute("""SELECT COALESCE(SUM(ai.value), 0), COUNT(DISTINCT a.id) FROM stock_adjustments a
                              JOIN stock_adjustment_items ai ON ai.adjustment_id = a.id
                              WHERE a.session_id = ? AND ai.reason IN ('DAMAGED', 'EXPIRED')""", (sid,)).fetchone()
        recs = conn.execute("SELECT COUNT(*) FROM route_reconciliations WHERE session_id = ?", (sid,)).fetchone()[0]
        unsettled = conn.execute(
            """SELECT COUNT(*), COALESCE(SUM(so.net_total - COALESCE(
                        (SELECT SUM(value) FROM sales_return_items WHERE order_id = so.id), 0)), 0)
               FROM sales_orders so WHERE so.session_id = ? AND so.status = 'DELIVERED'
                 AND so.settled_at IS NULL""", (sid,)).fetchone()
        unsettled_routes = [dict(r) for r in conn.execute(
            """SELECT r.name AS route, COUNT(*) AS bills, GROUP_CONCAT(so.bill_no, ', ') AS bill_nos,
                      ROUND(SUM(so.net_total - COALESCE(
                          (SELECT SUM(value) FROM sales_return_items WHERE order_id = so.id), 0)), 2) AS value
               FROM sales_orders so JOIN routes r ON r.id = so.route_id
               WHERE so.session_id = ? AND so.status = 'DELIVERED' AND so.settled_at IS NULL
               GROUP BY so.route_id ORDER BY r.name COLLATE NOCASE""", (sid,)).fetchall()]
        expenses = conn.execute(
            "SELECT COALESCE(SUM(amount), 0), COUNT(*) FROM expenses WHERE allocation = 'SESSION' AND session_id = ?",
            (sid,)).fetchone()
        collected = conn.execute("SELECT COALESCE(SUM(amount), 0) FROM shop_receipts WHERE session_id = ?",
                                 (sid,)).fetchone()[0]
        loadings = conn.execute("SELECT COUNT(*) FROM lorry_loads WHERE session_id = ?", (sid,)).fetchone()[0]
        lorry = conn.execute("""SELECT COALESCE(SUM(total_kg), 0), COALESCE(SUM(total_value), 0) FROM lorry_loads
                                WHERE session_id = ? AND load_type != 'MIGRATED'""", (sid,)).fetchone()
        unload = conn.execute("""SELECT COALESCE(SUM(unload_kg), 0), COALESCE(SUM(unload_value), 0),
                                        SUM(CASE WHEN status = 'CLOSED' THEN 1 ELSE 0 END), COUNT(*)
                                 FROM route_trips WHERE session_id = ?""", (sid,)).fetchone()
        # packet parts of those totals (the *_kg totals include packets; the *_text keys keep them apart)
        lorry_p = conn.execute("""SELECT COALESCE(SUM(li.quantity_kg), 0) FROM lorry_load_items li
                                  JOIN lorry_loads l ON l.id = li.load_id
                                  WHERE l.session_id = ? AND l.load_type != 'MIGRATED'
                                    AND li.unit_type_at_time = 'Packet'""", (sid,)).fetchone()[0]
        unload_p = conn.execute("""SELECT COALESCE(SUM(u.unload_kg), 0) FROM route_unload_items u
                                   JOIN route_trips t ON t.id = u.trip_id
                                   WHERE t.session_id = ? AND u.unit_type_at_time = 'Packet'""", (sid,)).fetchone()[0]
        ret_p = conn.execute("""SELECT COALESCE(SUM(ri.quantity_kg), 0) FROM sales_return_items ri
                                JOIN sales_orders so ON so.id = ri.order_id
                                WHERE so.session_id = ? AND ri.unit_type_at_time = 'Packet'""", (sid,)).fetchone()[0]
        if ses["status"] == "CLOSED":       # a closed session keeps the stock value saved when it ended
            stock_value = ses["stock_value"] or 0
        else:                               # active session: live stock at today's buying prices
            stock_value = conn.execute(
                "SELECT COALESCE(SUM(s.quantity_kg * p.buying_price), 0) FROM stock s "
                "JOIN products p ON p.product_id = s.product_id").fetchone()[0]
    losses = loss_totals(session_id=sid)
    return {
        **losses,
        "session": dict(ses), "id": sid, "session_no": ses["session_no"], "status": ses["status"],
        "pending": pending, "bills": (b["n"] or 0) - (b["cancelled"] or 0), "delivered": b["delivered"] or 0,
        "cancelled": b["cancelled"] or 0, "open": b["open"] or 0,
        "first_date": b["first_date"], "last_date": b["last_date"],
        "billed": round(b["billed"], 2), "return_value": round(ret[0], 2), "return_kg": round(ret[1], 3),
        "net_sales": round(b["billed"] - ret[0], 2), "purchases": round(purchases[0], 2),
        "purchase_count": purchases[1], "adjustments": round(adj[0], 2), "adjustment_count": adj[1],
        "reconciliations": recs, "unsettled_count": unsettled[0], "unsettled_value": round(unsettled[1], 2),
        "unsettled_routes": unsettled_routes,
        "expenses": round(expenses[0], 2), "expense_count": expenses[1], "collected": round(collected, 2),
        "loadings": loadings, "stock_value": round(stock_value, 2),
        "loaded_kg": round(lorry[0], 3), "loaded_value": round(lorry[1], 2),
        "unload_kg": round(unload[0], 3), "unload_value": round(unload[1], 2),
        "loaded_text": fmt_unit_totals(lorry[0] - lorry_p, lorry_p),
        "unload_text": fmt_unit_totals(unload[0] - unload_p, unload_p),
        "return_text": fmt_unit_totals(ret[1] - ret_p, ret_p),
        "routes_closed": unload[2] or 0, "routes": unload[3] or 0,
        "handover_pending": _handover_pending(sid) if ses["status"] == "ACTIVE" else [],
    }


def _handover_pending(sid):
    """Routes whose settled bills still need the Route Cash Handover (Finance › Route Sale Settlements)."""
    try:
        import finance_db
        return finance_db.handover_problems(sid)
    except Exception as e:          # the gate must never crash the Sessions screen
        print("handover check:", e)
        return []


def session_end_problems(st=None):
    """What still blocks Complete Session End: [(kind, route, bills, bill_nos, value)]."""
    st = st or session_status()
    out = []
    for p in st["pending"]:
        out.append(("RECONCILE", p["route"], p["bills"], p["bill_nos"], p["value"]))
    for p in st["unsettled_routes"]:
        out.append(("SETTLE", p["route"], p["bills"], p["bill_nos"], p["value"]))
    settling = {p["route"] for p in st["unsettled_routes"]}
    for h in st.get("handover_pending", []):
        if h["route"] in settling:      # finish the bills first; the handover follows
            continue
        out.append(("HANDOVER", f'{h["route"]} / SR {h["sr"]}', h["settled"],
                    "saved handover is out of date — more cash was settled after it; re-verify"
                    if h["state"] == "RECHECK" else "cash not yet verified", h["expected"]))
    return out


def end_session(notes="", start_next=True) -> dict:
    """Complete Session End: refused while any bill of the session is not route-reconciled or not processed
    in Finance > Route Sale Settlements (cash / cheque / due). Stamps the end date & time, locks the session
    and (start_next) opens the next sequential session in the same transaction.
    Returns the closed session's status, with "next" = the new session (or None)."""
    st = session_status()
    if not st:
        raise ValidationError("There is no active session to end.")
    problems = session_end_problems(st)
    if problems:
        lines = []
        for kind, route, n, nos, value in problems:
            if kind == "HANDOVER":
                lines.append(f"• {route}: Route Cash Handover pending — expected cash Rs. {value:,.2f}, {nos} "
                             "(Finance › Route Sale Settlements › Route Cash Handover)")
                continue
            what = ("lorry not yet unloaded & closed (Route Unload & Close)" if kind == "RECONCILE"
                    else "not processed in Route Sale Settlements")
            lines.append(f"• {route}: {n} bill(s) {what} — {nos}")
        raise ValidationError(f"{st['session_no']} can't be ended yet:\n" + "\n".join(lines))
    with get_connection() as conn:
        n = conn.execute(
            """UPDATE sessions SET status = 'CLOSED', ended_at = datetime('now','localtime'), end_notes = ?,
                      bills = ?, billed = ?, return_value = ?, net_sales = ?, purchases = ?, adjustments = ?,
                      expenses = ?, stock_value = ?
               WHERE id = ? AND status = 'ACTIVE'""",
            ((notes or "").strip(), st["bills"], st["billed"], st["return_value"], st["net_sales"],
             st["purchases"], st["adjustments"], st["expenses"], st["stock_value"], st["id"])).rowcount
        if not n:
            raise ValidationError("This session was already ended.")
        nxt = None
        if start_next:
            no = _next_code(conn, "sessions", "session_no", "SES", 3)
            nid = conn.execute("INSERT INTO sessions (session_no, start_notes) VALUES (?, ?)",
                               (no, f"Opened automatically when {st['session_no']} ended")).lastrowid
            nxt = nid
    done = session_status(st["id"])
    done["next"] = get_session(nxt) if nxt else None
    return done


def set_session_report(session_id, path):
    with get_connection() as conn:
        conn.execute("UPDATE sessions SET report_path = ? WHERE id = ?", (path, session_id))


def sessions_in_month(month):
    """Sessions that started or ended in a month (YYYY-MM), oldest first."""
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(
            """SELECT * FROM sessions WHERE substr(started_at, 1, 7) = ? OR substr(COALESCE(ended_at, ''), 1, 7) = ?
               OR (substr(started_at, 1, 7) < ? AND (ended_at IS NULL OR substr(ended_at, 1, 7) > ?))
               ORDER BY id""", (month, month, month, month)).fetchall()]


# --------------------------------------------------------------------------- #
# Global Day-End
# --------------------------------------------------------------------------- #
def day_end_status(day) -> dict:
    """Everything the Global Day-End screen needs for one date."""
    _check_date(day)
    with get_connection() as conn:
        closed = conn.execute("SELECT * FROM day_closures WHERE closed_date = ?", (day,)).fetchone()
        pending = [dict(r) for r in conn.execute(
            """SELECT r.name AS route, COUNT(*) AS bills, GROUP_CONCAT(so.bill_no, ', ') AS bill_nos,
                      ROUND(SUM(so.net_total), 2) AS value
               FROM sales_orders so JOIN routes r ON r.id = so.route_id
               WHERE so.order_date = ? AND so.status = 'OPEN'
               GROUP BY so.route_id ORDER BY r.name COLLATE NOCASE""", (day,)).fetchall()]
        b = conn.execute(
            """SELECT COUNT(*) AS n,
                      SUM(CASE WHEN status = 'DELIVERED' THEN 1 ELSE 0 END) AS delivered,
                      SUM(CASE WHEN status = 'CANCELLED' THEN 1 ELSE 0 END) AS cancelled,
                      COALESCE(SUM(CASE WHEN status != 'CANCELLED' THEN net_total END), 0) AS billed
               FROM sales_orders WHERE order_date = ?""", (day,)).fetchone()
        ret = conn.execute(
            """SELECT COALESCE(SUM(ri.value), 0), COALESCE(SUM(ri.quantity_kg), 0)
               FROM sales_return_items ri JOIN sales_orders so ON so.id = ri.order_id
               WHERE so.order_date = ?""", (day,)).fetchone()
        purchases = conn.execute("SELECT COALESCE(SUM(total_amount), 0), COUNT(*) FROM purchase_invoices "
                                 "WHERE invoice_date = ?", (day,)).fetchone()
        adj = conn.execute("""SELECT COALESCE(SUM(ai.value), 0), COUNT(DISTINCT a.id) FROM stock_adjustments a
                              JOIN stock_adjustment_items ai ON ai.adjustment_id = a.id
                              WHERE a.adj_date = ? AND ai.reason IN ('DAMAGED', 'EXPIRED')""", (day,)).fetchone()
        recs = conn.execute("SELECT COUNT(*) FROM route_reconciliations WHERE trip_date = ?", (day,)).fetchone()[0]
        earlier = [r[0] for r in conn.execute(
            """SELECT d FROM (SELECT order_date AS d FROM sales_orders UNION SELECT invoice_date FROM purchase_invoices
                              UNION SELECT adj_date FROM stock_adjustments)
               WHERE d < ? AND d NOT IN (SELECT closed_date FROM day_closures) ORDER BY d""", (day,)).fetchall()]
        stock_value = conn.execute(
            "SELECT COALESCE(SUM(s.quantity_kg * p.buying_price), 0) FROM stock s "
            "JOIN products p ON p.product_id = s.product_id").fetchone()[0]
    return {
        "date": day, "closed": dict(closed) if closed else None, "pending": pending,
        "bills": b["n"], "delivered": b["delivered"] or 0, "cancelled": b["cancelled"] or 0,
        "billed": round(b["billed"], 2), "return_value": round(ret[0], 2), "return_kg": round(ret[1], 3),
        "net_sales": round(b["billed"] - ret[0], 2), "purchases": round(purchases[0], 2),
        "purchase_count": purchases[1], "adjustments": round(adj[0], 2), "adjustment_count": adj[1],
        "reconciliations": recs, "earlier_open": earlier, "stock_value": round(stock_value, 2),
    }


def close_day(day, report_path="") -> dict:
    """Lock a date. Refuses while any bill for that date is still waiting for route reconciliation."""
    st = day_end_status(day)
    if st["closed"]:
        raise ValidationError(f"{day} is already closed.")
    if st["pending"]:
        routes = ", ".join(f'{p["route"]} ({p["bills"]})' for p in st["pending"])
        raise ValidationError(f"Bills for {day} still need route reconciliation: {routes}.")
    with get_connection() as conn:
        conn.execute(
            """INSERT INTO day_closures (closed_date, report_path, bills, net_sales, return_value, purchases,
                                         adjustments, stock_value) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (day, report_path, st["bills"], st["net_sales"], st["return_value"], st["purchases"],
             st["adjustments"], st["stock_value"]))
    return st


def set_closure_report(day, path):
    with get_connection() as conn:
        conn.execute("UPDATE day_closures SET report_path = ? WHERE closed_date = ?", (path, day))


def get_day_closures(month=None):
    sql, params = "SELECT * FROM day_closures", []
    if month:
        sql += " WHERE closed_date LIKE ?"
        params.append(f"{month}-%")
    sql += " ORDER BY closed_date DESC"
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def active_days(month):
    """Dates in a month that have any bills, purchases or adjustments."""
    with get_connection() as conn:
        return [r[0] for r in conn.execute(
            """SELECT d FROM (SELECT order_date AS d FROM sales_orders UNION SELECT invoice_date FROM purchase_invoices
                              UNION SELECT adj_date FROM stock_adjustments) WHERE d LIKE ? ORDER BY d""",
            (f"{month}-%",)).fetchall()]


# --------------------------------------------------------------------------- #
# Report data (used by reports.py)
# --------------------------------------------------------------------------- #
def _rows(sql, params=()):
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def _period(date_col, ses_col, d1, d2, session_id):
    """WHERE part for report helpers: a session (if given) or a date range."""
    if session_id:
        return f"{ses_col} = ?", (session_id,)
    return f"{date_col} BETWEEN ? AND ?", (d1, d2)


def report_bills(d1=None, d2=None, session_id=None):
    w, p = _period("so.order_date", "so.session_id", d1, d2, session_id)
    return _rows(
        f"""SELECT so.order_date, so.bill_no, sh.shop_code, sh.name AS shop, r.name AS route, so.status,
                  so.gross_total, so.discount_total, so.overall_bill_discount, so.net_total,
                  COALESCE((SELECT SUM(value) FROM sales_return_items WHERE order_id = so.id), 0) AS returns
           FROM sales_orders so JOIN shops sh ON sh.id = so.shop_id JOIN routes r ON r.id = so.route_id
           WHERE {w} ORDER BY so.order_date, so.bill_no""", p)


def report_sales_items(d1=None, d2=None, session_id=None):
    w, p = _period("so.order_date", "so.session_id", d1, d2, session_id)
    return _rows(
        f"""SELECT so.order_date, so.bill_no, sh.name AS shop, r.name AS route, si.product_id, p.name AS product,
                  c.name AS category, si.quantity_kg, si.unit_price, si.discount_amount,
                  si.bill_disc_share, ROUND(si.line_total - si.bill_disc_share, 2) AS line_total,
                  COALESCE((SELECT SUM(quantity_kg) FROM sales_return_items WHERE sales_item_id = si.id), 0) AS ret_kg,
                  COALESCE((SELECT SUM(value) FROM sales_return_items WHERE sales_item_id = si.id), 0) AS ret_value
           FROM sales_items si JOIN sales_orders so ON so.id = si.order_id
           JOIN shops sh ON sh.id = so.shop_id JOIN routes r ON r.id = so.route_id
           JOIN products p ON p.product_id = si.product_id JOIN categories c ON c.id = p.category_id
           WHERE {w} AND so.status != 'CANCELLED'
           ORDER BY so.order_date, so.bill_no, si.id""", p)


def report_reconciliations(d1=None, d2=None, session_id=None):
    w, p = _period("rc.trip_date", "rc.session_id", d1, d2, session_id)
    return _rows(
        f"""SELECT rc.trip_date, rc.rec_no, r.name AS route, rc.bill_count, rc.billed_total, rc.return_value,
                  rc.net_sales, COALESCE(sr.return_no, '') AS return_no, COALESCE(sr.total_kg, 0) AS return_kg,
                  rc.notes, rc.created_at
           FROM route_reconciliations rc JOIN routes r ON r.id = rc.route_id
           LEFT JOIN sales_returns sr ON sr.id = rc.return_id
           WHERE {w} ORDER BY rc.trip_date, rc.id""", p)


def report_purchases(d1=None, d2=None, session_id=None):
    w, p = _period("pi.invoice_date", "pi.session_id", d1, d2, session_id)
    return _rows(
        f"""SELECT pi.invoice_date, pi.grn_no, s.name AS supplier, pi.supplier_invoice_no, pit.product_id,
                  p.name AS product, pit.quantity_kg, COALESCE(pit.free_qty, 0) AS free_qty,
                  ROUND(pit.quantity_kg + COALESCE(pit.free_qty, 0), 3) AS total_qty, pit.unit_cost, pit.line_total,
                  COALESCE(pit.unit_type_at_time, p.unit_type, 'KG') AS unit_type_at_time
           FROM purchase_items pit JOIN purchase_invoices pi ON pi.id = pit.invoice_id
           JOIN suppliers s ON s.id = pi.supplier_id JOIN products p ON p.product_id = pit.product_id
           WHERE {w} ORDER BY pi.invoice_date, pi.grn_no, pit.id""", p)


def report_adjustments(d1=None, d2=None, session_id=None):
    w, p = _period("a.adj_date", "a.session_id", d1, d2, session_id)
    return _rows(
        f"""SELECT a.adj_date, a.adj_no, ai.product_id, p.name AS product, ai.reason, ai.system_kg, ai.change_kg,
                  ai.unit_cost, ai.value, COALESCE(NULLIF(ai.note, ''), a.notes) AS note
           FROM stock_adjustment_items ai JOIN stock_adjustments a ON a.id = ai.adjustment_id
           JOIN products p ON p.product_id = ai.product_id
           WHERE {w} AND ai.reason IN ('DAMAGED', 'EXPIRED') ORDER BY a.adj_date, a.adj_no, ai.id""", p)


def report_movements(d1=None, d2=None, session_id=None):
    if session_id:
        ses = get_session(session_id)
        start, end = ses["started_at"], ses["ended_at"] or "9999-12-31 23:59:59"
        return _rows(
            """SELECT m.created_at, m.product_id, p.name AS product, m.movement_type, m.reference, m.change_kg
               FROM stock_movements m JOIN products p ON p.product_id = m.product_id
               WHERE m.created_at BETWEEN ? AND ? ORDER BY m.id""", (start, end))
    return _rows(
        """SELECT m.created_at, m.product_id, p.name AS product, m.movement_type, m.reference, m.change_kg
           FROM stock_movements m JOIN products p ON p.product_id = m.product_id
           WHERE date(m.created_at) BETWEEN ? AND ? ORDER BY m.id""", (d1, d2))


# --------------------------------------------------------------------------- #
# Bank Registry
# --------------------------------------------------------------------------- #
DEFAULT_BANKS = [
    ("Bank of Ceylon", "BOC"), ("People's Bank", "PB"), ("Commercial Bank of Ceylon", "ComBank"),
    ("Hatton National Bank", "HNB"), ("Sampath Bank", ""), ("Seylan Bank", ""), ("Nations Trust Bank", "NTB"),
    ("National Development Bank", "NDB"), ("DFCC Bank", "DFCC"), ("Pan Asia Banking Corporation", "PABC"),
    ("Union Bank of Colombo", "UBC"), ("Cargills Bank", ""), ("Amana Bank", ""),
    ("National Savings Bank", "NSB"), ("Regional Development Bank", "RDB"), ("HDFC Bank of Sri Lanka", "HDFC"),
    ("State Mortgage & Investment Bank", "SMIB"), ("Sanasa Development Bank", "SDB"), ("HSBC Sri Lanka", "HSBC"),
    ("Standard Chartered Bank", "SCB"), ("Citibank N.A.", "Citi"), ("Habib Bank", "HBL"), ("MCB Bank", "MCB"),
    ("Indian Bank", ""), ("Indian Overseas Bank", "IOB"), ("State Bank of India", "SBI"),
    ("Public Bank Berhad", ""),
]


def bank_label(b):
    """Dropdown text, e.g. 'Bank of Ceylon (BOC)'."""
    return f'{b["bank_name"]} ({b["short_code"]})' if b["short_code"] else b["bank_name"]


def get_banks(active_only=False):
    sql = "SELECT * FROM banks" + (" WHERE is_active = 1" if active_only else "") + \
          " ORDER BY bank_name COLLATE NOCASE"
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(sql).fetchall()]


def _clean_bank(name, code):
    name = " ".join((name or "").split())
    code = " ".join((code or "").split())
    if not name:
        raise ValidationError("Bank name cannot be empty.")
    if len(code) > 12:
        raise ValidationError("Short code must be 12 characters or less.")
    return name, code


def add_bank(name, short_code=""):
    name, code = _clean_bank(name, short_code)
    with get_connection() as conn:
        if conn.execute("SELECT 1 FROM banks WHERE bank_name = ? COLLATE NOCASE", (name,)).fetchone():
            raise ValidationError(f"'{name}' is already in the Bank Registry.")
        if code and conn.execute("SELECT 1 FROM banks WHERE short_code = ? COLLATE NOCASE", (code,)).fetchone():
            raise ValidationError(f"Short code '{code}' is already used by another bank.")
        return conn.execute("INSERT INTO banks (bank_name, short_code) VALUES (?, ?)", (name, code)).lastrowid


def update_bank(bank_id, name, short_code=""):
    """Rename a bank. Cheques already saved keep the bank name they were saved with."""
    name, code = _clean_bank(name, short_code)
    with get_connection() as conn:
        if conn.execute("SELECT 1 FROM banks WHERE bank_name = ? COLLATE NOCASE AND id != ?", (name, bank_id)).fetchone():
            raise ValidationError(f"'{name}' is already in the Bank Registry.")
        if code and conn.execute("SELECT 1 FROM banks WHERE short_code = ? COLLATE NOCASE AND id != ?",
                                 (code, bank_id)).fetchone():
            raise ValidationError(f"Short code '{code}' is already used by another bank.")
        conn.execute("UPDATE banks SET bank_name = ?, short_code = ? WHERE id = ?", (name, code, bank_id))


def set_bank_active(bank_id, active):
    with get_connection() as conn:
        conn.execute("UPDATE banks SET is_active = ? WHERE id = ?", (1 if active else 0, bank_id))


def resolve_bank(text):
    """Turn what a cheque form sends (dropdown label, bank name or short code) into the registered bank name.
    Only ACTIVE banks are accepted — anything else is refused."""
    t = " ".join((text or "").split())
    if not t:
        raise ValidationError("Choose the bank from the list.")
    for b in get_banks(active_only=True):
        if t.lower() in (b["bank_name"].lower(), bank_label(b).lower()) or \
                (b["short_code"] and t.lower() == b["short_code"].lower()):
            return b["bank_name"]
    raise ValidationError(f"'{t}' is not an active bank in the Bank Registry.\n"
                          "Pick a bank from the list (add new banks in Settings › Manage Banks).")


# --------------------------------------------------------------------------- #
# Sales representatives
# --------------------------------------------------------------------------- #
def get_sales_reps(active_only=False):
    sql = """SELECT sr.*,
                    (SELECT COUNT(*) FROM routes WHERE default_sr_id = sr.id) AS route_count,
                    (SELECT COUNT(*) FROM sales_orders WHERE sr_id = sr.id AND status != 'CANCELLED') AS bill_count,
                    (SELECT GROUP_CONCAT(name, ', ') FROM routes WHERE default_sr_id = sr.id) AS routes
             FROM sales_reps sr"""
    if active_only:
        sql += " WHERE sr.active = 1"
    sql += " ORDER BY sr.name COLLATE NOCASE"
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(sql).fetchall()]


def add_sales_rep(name, phone="", notes="") -> str:
    name = clean_name(name, "Sales rep name")
    phone = clean_phone(phone)
    try:
        with get_connection() as conn:
            code = _next_code(conn, "sales_reps", "sr_code", "SR", 2)
            conn.execute("INSERT INTO sales_reps (sr_code, name, phone, notes) VALUES (?, ?, ?, ?)",
                         (code, name, (phone or "").strip(), (notes or "").strip()))
    except sqlite3.IntegrityError:
        raise ValidationError(f"A sales rep named '{name}' already exists.")
    return code


def update_sales_rep(sr_id, name, phone="", notes="", active=True):
    name = clean_name(name, "Sales rep name")
    phone = clean_phone(phone)
    try:
        with get_connection() as conn:
            conn.execute("UPDATE sales_reps SET name = ?, phone = ?, notes = ?, active = ? WHERE id = ?",
                         (name, (phone or "").strip(), (notes or "").strip(), 1 if active else 0, sr_id))
    except sqlite3.IntegrityError:
        raise ValidationError(f"A sales rep named '{name}' already exists.")


def delete_sales_rep(sr_id):
    with get_connection() as conn:
        n = conn.execute("SELECT COUNT(*) FROM sales_orders WHERE sr_id = ?", (sr_id,)).fetchone()[0]
        if n:
            raise ValidationError(f"This sales rep is on {n} bill(s), so it can't be deleted. "
                                  "Mark them inactive instead.")
        conn.execute("UPDATE routes SET default_sr_id = NULL WHERE default_sr_id = ?", (sr_id,))
        conn.execute("DELETE FROM sales_reps WHERE id = ?", (sr_id,))


def get_suppliers_simple():
    with get_connection() as conn:
        return [dict(r) for r in conn.execute("SELECT id, name FROM suppliers ORDER BY name COLLATE NOCASE")]
