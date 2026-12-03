"""Reports Center — data layer.

Each report takes a filter dict and returns:
    {"columns": [(key, header, kind, width)], "rows": [dict, ...], "summary": [(label, value, kind)],
     "note": str}
kinds: text, date, int, kg, money, pct.  Rows with "_subtotal": True are group subtotals
(shown bold, not counted again in the summary).

Filters (None = All): date_from, date_to, sr_id (0 = Unassigned), route_id, shop_id, supplier_id, category_id,
product_id, session_id (a session instead of the date range; the result then carries a "header":
'Session: SES-001 | Duration: 2026/11/20 to 2026/11/23')
"""

import os
from collections import OrderedDict

import database as db

UNASSIGNED = "Unassigned"


def _r(v, n=2):
    return round(v or 0, n)


# --------------------------------------------------------------------------- #
# Units: product rows carry "_unit" (KG / Packet) so every screen / Excel cell shows "15.500 kg" or "50 pkt".
# Totals never add kg and packets together: a total over both is shown as text "15.500 kg · 50 pkt", and the
# summaries list Total Weight (kg) and Total Packets (pkt) separately.
# --------------------------------------------------------------------------- #
def _mark_units(rows, unit_key=None):
    um = db.get_unit_map()
    for r in rows:
        if r.get("_subtotal") or r.get("_unit") or not r.get("product_id"):
            continue
        r["_unit"] = db.norm_unit((r.get(unit_key) if unit_key else None) or um.get(r["product_id"]))
    return rows


def _split(rows, key):
    """(kg total, packet total) of product rows (subtotal rows skipped)."""
    return db.split_unit_totals([r for r in rows if not r.get("_subtotal")], key, "_unit")


def _qty_total(rows, key):
    """A plain number when every row is kg; '12.500 kg · 30 pkt' text when packets are in it."""
    k, p = _split(rows, key)
    return _r(k, 3) if not p else db.fmt_unit_totals(k, p)


def _qty_summary(rows, key, what="Total"):
    """[(what Weight (kg), kg), (what Packets (pkt), pkt)] — the packet line only when there are packets."""
    k, p = _split(rows, key)
    out = [(f"{what} Weight (kg)", _r(k, 3), "kg")]
    if p:
        out.append((f"{what} Packets (pkt)", int(round(p)), "pkt"))
    return out


def _pct(part, whole):
    return round(part / whole * 100, 2) if whole else 0.0


# --------------------------------------------------------------------------- #
# 1. Current Live Stock
# --------------------------------------------------------------------------- #
def live_stock(f):
    rows = db.get_stock(category_id=f.get("category_id"))
    if f.get("product_id"):
        rows = [r for r in rows if r["product_id"] == f["product_id"]]
    _mark_units(rows)
    for r in rows:
        r["sell_value"] = r["sales_value"]
        r["potential"] = _r(r["sales_value"] - r["cost_value"])
        r["unit"] = db.price_unit(r["_unit"])
    return {
        "columns": [("product_id", "Product ID", "text", 92), ("name", "Product", "text", 190),
                    ("category", "Category", "text", 100), ("unit", "Unit", "text", 60),
                    ("buying_price", "Buying Price", "money", 95),
                    ("selling_price", "Selling Price", "money", 95), ("quantity_kg", "Available", "kg", 105),
                    ("cost_value", "Value @ Cost", "money", 115), ("sell_value", "Value @ Selling", "money", 120),
                    ("potential", "Potential Profit", "money", 115)],
        "rows": rows,
        "summary": [("Products", len(rows), "int"),
                    ("Out of stock", sum(1 for r in rows if r["quantity_kg"] <= 0), "int"),
                    *_qty_summary(rows, "quantity_kg"),
                    ("Stock Value @ Cost", _r(sum(r["cost_value"] for r in rows)), "money"),
                    ("Stock Value @ Selling", _r(sum(r["sell_value"] for r in rows)), "money")],
        "note": "Live figures right now — the date filters don't apply.",
    }


# --------------------------------------------------------------------------- #
# 2. Date-wise stock movement (from the Stock Log)
# --------------------------------------------------------------------------- #
def _time_window(f):
    """(t1, t2) timestamps: the session's start..end, or the whole days of the date range."""
    if f.get("session_id"):
        ses = db.get_session(f["session_id"])
        return ses["started_at"], ses["ended_at"] or "9999-12-31 23:59:59"
    return f["date_from"] + " 00:00:00", f["date_to"] + " 23:59:59"


def stock_movement(f):
    d1, d2 = _time_window(f)
    cat = f.get("category_id")
    sql = """
        SELECT p.product_id, p.name, c.name AS category,
          COALESCE(SUM(CASE WHEN m.created_at < :d1 THEN m.change_kg END), 0) AS opening,
          COALESCE(SUM(CASE WHEN m.created_at BETWEEN :d1 AND :d2 AND m.movement_type = 'PURCHASE'
                            THEN m.change_kg END), 0) AS purchases,
          COALESCE(SUM(CASE WHEN m.created_at BETWEEN :d1 AND :d2
                             AND m.movement_type IN ('SALE','SALE_EDIT','SALE_CANCEL') THEN -m.change_kg END), 0)
              AS bills_out,
          COALESCE(SUM(CASE WHEN m.created_at BETWEEN :d1 AND :d2 AND m.movement_type = 'SALE_RETURN'
                            THEN m.change_kg END), 0) AS returns,
          COALESCE(SUM(CASE WHEN m.created_at BETWEEN :d1 AND :d2 AND m.movement_type = 'LORRY_LOAD'
                            THEN -m.change_kg END), 0) AS lorry_out,
          COALESCE(SUM(CASE WHEN m.created_at BETWEEN :d1 AND :d2 AND m.movement_type = 'ROUTE_UNLOAD'
                            THEN m.change_kg END), 0) AS unload,
          COALESCE(SUM(CASE WHEN m.created_at BETWEEN :d1 AND :d2 AND m.movement_type = 'OWN_SHOP_TRANSFER'
                            THEN -m.change_kg END), 0) AS to_shops,
          COALESCE(SUM(CASE WHEN m.created_at BETWEEN :d1 AND :d2
                             AND m.movement_type IN ('ADJ_DAMAGED','ADJ_EXPIRED') THEN -m.change_kg END), 0)
              AS written_off,
          COALESCE(SUM(CASE WHEN m.created_at BETWEEN :d1 AND :d2 AND m.movement_type IN ('ADJ_COUNT', 'COUNT_CORRECTION')
                            THEN m.change_kg END), 0) AS count_adj,
          COALESCE(SUM(CASE WHEN m.created_at <= :d2 THEN m.change_kg END), 0) AS closing
        FROM products p
        JOIN categories c ON c.id = p.category_id
        LEFT JOIN stock_movements m ON m.product_id = p.product_id
        WHERE (:cat IS NULL OR p.category_id = :cat) AND (:pid IS NULL OR p.product_id = :pid)
        GROUP BY p.product_id ORDER BY p.product_id"""
    with db.get_connection() as conn:
        rows = [dict(r) for r in conn.execute(sql, {"d1": d1, "d2": d2, "cat": cat,
                                                    "pid": f.get("product_id")}).fetchall()]
        # Free Issues inside those purchases (GRNs entered in the same window; the movement already includes them)
        free = dict(conn.execute(
            """SELECT pit.product_id, SUM(pit.free_qty) FROM purchase_items pit
               JOIN purchase_invoices pi ON pi.id = pit.invoice_id
               WHERE pit.free_qty > 0 AND pi.created_at BETWEEN ? AND ?
                 AND EXISTS (SELECT 1 FROM stock_movements m WHERE m.reference = pi.grn_no
                             AND m.product_id = pit.product_id AND m.movement_type = 'PURCHASE')
               GROUP BY pit.product_id""", (d1, d2)).fetchall())
    for r in rows:
        r["free_in"] = free.get(r["product_id"], 0.0)
        for k in ("opening", "purchases", "free_in", "lorry_out", "unload", "to_shops", "bills_out", "returns", "written_off",
                  "count_adj",
                  "closing"):
            r[k] = _r(r[k], 3)
    _mark_units(rows)
    s = lambda k: _qty_total(rows, k)   # noqa: E731
    return {
        "columns": [("product_id", "Product ID", "text", 92), ("name", "Product", "text", 180),
                    ("category", "Category", "text", 95), ("opening", "Opening", "kg", 100),
                    ("purchases", "+ Purchases (incl. Free)", "kg", 120), ("free_in", "of which Free Issue", "kg", 115),
                    ("lorry_out", "− Lorry Loading", "kg", 110),
                    ("unload", "+ Route Unload", "kg", 110), ("to_shops", "− To Own Shops", "kg", 115), ("bills_out", "− Direct Bills (old)", "kg", 125),
                    ("returns", "+ Shop Returns (old)", "kg", 130), ("written_off", "− Damaged/Expired", "kg", 125),
                    ("count_adj", "± Count Correction", "kg", 115), ("closing", "Closing", "kg", 100)],
        "rows": rows,
        "summary": [("Opening", s("opening"), "kg"), ("Purchases (incl. Free)", s("purchases"), "kg"),
                    ("Free Issues — Weight (kg)", _split(rows, "free_in")[0], "kg"),
                    ("Free Issues — Packets (pkt)", int(round(_split(rows, "free_in")[1])), "pkt"),
                    ("Lorry Loading", s("lorry_out"), "kg"), ("Route Unload", s("unload"), "kg"),
                    ("Old Bills/Returns", _qty_total([dict(r, _net=r["bills_out"] - r["returns"]) for r in rows],
                                                     "_net"), "kg"),
                    ("Damaged/Expired", s("written_off"), "kg"), ("Closing", s("closing"), "kg"),
                    *(_qty_summary(rows, "closing", "Closing")[1:])],
        "note": ("Movements entered during the session (start → end time)" if f.get("session_id") else
                 "Movements by the date they were entered (the Stock Log)") + (". Main Warehouse: Closing = Opening + Purchases (paid + free issues) − Lorry Loading "
                "+ Route Unload − Damaged/Expired ± Count corrections (old direct bills/returns shown separately). "
                "Stock out on a lorry is not in the warehouse until it is unloaded."),
    }


# --------------------------------------------------------------------------- #
# 3. Stock adjustments (Damaged / Expired)
# --------------------------------------------------------------------------- #
def adjustments(f):
    sql = """
        SELECT a.adj_date, a.adj_no, ai.product_id, p.name AS product, c.name AS category, ai.reason,
               -ai.change_kg AS qty, COALESCE(ai.buying_price_at_time, ai.unit_cost) AS unit_cost, -ai.value AS loss,
               COALESCE(NULLIF(ai.note, ''), a.notes) AS note
        FROM stock_adjustment_items ai
        JOIN stock_adjustments a ON a.id = ai.adjustment_id
        JOIN products p ON p.product_id = ai.product_id
        JOIN categories c ON c.id = p.category_id
        WHERE ai.reason IN ('DAMAGED', 'EXPIRED') AND {period}
          AND (? IS NULL OR p.category_id = ?) AND (? IS NULL OR p.product_id = ?)
        ORDER BY a.adj_date, a.adj_no, ai.id"""
    cat, pid = f.get("category_id"), f.get("product_id")
    if f.get("session_id"):
        sql, prm = sql.replace("{period}", "a.session_id = ?"), (f["session_id"],)
    else:
        sql, prm = sql.replace("{period}", "a.adj_date BETWEEN ? AND ?"), (f["date_from"], f["date_to"])
    with db.get_connection() as conn:
        rows = [dict(r) for r in conn.execute(sql, (*prm, cat, cat, pid, pid)).fetchall()]
    for r in rows:
        r["reason"] = r["reason"].title()
    _mark_units(rows, "unit_type_at_time")
    dmg = [r for r in rows if r["reason"] == "Damaged"]
    exp = [r for r in rows if r["reason"] == "Expired"]
    return {
        "columns": [("adj_date", "Date", "date", 95), ("adj_no", "Adj. No.", "text", 95),
                    ("product_id", "Product ID", "text", 92), ("product", "Product", "text", 170),
                    ("category", "Category", "text", 95), ("reason", "Reason", "text", 80),
                    ("qty", "Qty", "kg", 90), ("unit_cost", "Buying Price", "money", 95),
                    ("loss", "Loss (Rs.)", "money", 110), ("note", "Note", "text", 180)],
        "rows": rows,
        "summary": [("Lines", len(rows), "int"), *_qty_summary(rows, "qty"),
                    ("Damaged Loss", _r(sum(r["loss"] for r in dmg)), "money"),
                    ("Expired Loss", _r(sum(r["loss"] for r in exp)), "money"),
                    ("Total Financial Loss", _r(sum(r["loss"] for r in rows)), "money")],
        "note": "Loss is valued at the buying price when the adjustment was saved.",
    }


# --------------------------------------------------------------------------- #
# 3b. Count Correction (physical stocktake) — separate from Damaged/Expired and from sessions
# --------------------------------------------------------------------------- #
def count_corrections(f):
    sql = """SELECT c.cc_no, c.cc_date, c.created_at, i.product_id, p.name AS product, cat.name AS category,
                    i.system_kg, i.actual_kg, i.diff_kg, COALESCE(i.buying_price_at_time, i.unit_cost) AS unit_cost, i.value, c.notes
             FROM count_correction_items i JOIN count_corrections c ON c.id = i.correction_id
             JOIN products p ON p.product_id = i.product_id JOIN categories cat ON cat.id = p.category_id
             WHERE c.cc_date BETWEEN ? AND ? AND (? IS NULL OR c.cc_no = ?)
               AND (? IS NULL OR p.category_id = ?) AND (? IS NULL OR p.product_id = ?)"""
    batch, cat, pid = f.get("batch_no"), f.get("category_id"), f.get("product_id")
    prm = [f["date_from"], f["date_to"], batch, batch, cat, cat, pid, pid]
    if not batch:      # physical counts saved with the old Stock Adjustments screen (before Count Correction)
        sql += """ UNION ALL
             SELECT a.adj_no, a.adj_date, a.created_at, ai.product_id, p.name, cat.name, ai.system_kg,
                    ai.system_kg + ai.change_kg, ai.change_kg, COALESCE(ai.buying_price_at_time, ai.unit_cost), ai.value,
                    TRIM(COALESCE(NULLIF(ai.note, ''), a.notes) || ' (old adjustment)')
             FROM stock_adjustment_items ai JOIN stock_adjustments a ON a.id = ai.adjustment_id
             JOIN products p ON p.product_id = ai.product_id JOIN categories cat ON cat.id = p.category_id
             WHERE ai.reason = 'COUNT' AND a.adj_date BETWEEN ? AND ?
               AND (? IS NULL OR p.category_id = ?) AND (? IS NULL OR p.product_id = ?)"""
        prm += [f["date_from"], f["date_to"], cat, cat, pid, pid]
    with db.get_connection() as conn:
        rows = [dict(r) for r in conn.execute(f"SELECT * FROM ({sql}) ORDER BY created_at, cc_no, product_id",
                                              prm).fetchall()]
    _mark_units(rows)
    for r in rows:
        r["when"] = r["created_at"][:16]
        r["_tag"] = "pos" if r["diff_kg"] > 0 else "neg"
    surplus = _r(sum(r["value"] for r in rows if r["value"] > 0))
    deficit = _r(sum(r["value"] for r in rows if r["value"] < 0))
    return {
        "columns": [("cc_no", "Batch ID", "text", 90), ("cc_date", "Count Date", "date", 92),
                    ("when", "Saved At", "text", 125), ("product_id", "Product ID", "text", 88),
                    ("product", "Product", "text", 160), ("category", "Category", "text", 90),
                    ("system_kg", "System Stock Before", "kg", 130), ("actual_kg", "Actual Counted", "kg", 120),
                    ("diff_kg", "Difference (±)", "kg", 110), ("unit_cost", "Buying Price", "money", 120),
                    ("value", "Total Variance (Rs.)", "money", 125), ("notes", "Notes", "text", 170)],
        "rows": rows,
        "summary": [("Batches", len({r["cc_no"] for r in rows}), "int"), ("Lines", len(rows), "int"),
                    ("Net Difference", _qty_total(rows, "diff_kg"), "kg"),
                    ("Total Surplus Value (+Rs.)", surplus, "money"),
                    ("Total Deficit Value (−Rs.)", deficit, "money"),
                    ("Net Count Correction Value", _r(surplus + deficit), "money")],
        "note": "Physical stocktake corrections of Main Warehouse stock, valued at the buying price when saved. They "
                "are kept apart from Damaged/Expired write-offs and are never part of session loss, unload "
                "shrinkage or session P&L.",
    }


# --------------------------------------------------------------------------- #
# Sales base: one row per bill line, with returns and cost
# --------------------------------------------------------------------------- #
def _sales_lines(f):
    if f.get("session_id"):
        where = ["so.status != 'CANCELLED'", "so.session_id = :sid"]
        p = {"sid": f["session_id"]}
    else:
        where = ["so.status != 'CANCELLED'", "so.order_date BETWEEN :d1 AND :d2"]
        p = {"d1": f["date_from"], "d2": f["date_to"]}
    if f.get("sr_id") is not None:
        if f["sr_id"] == 0:
            where.append("so.sr_id IS NULL")
        else:
            where.append("so.sr_id = :sr")
            p["sr"] = f["sr_id"]
    for key, col in (("route_id", "so.route_id"), ("shop_id", "so.shop_id"), ("category_id", "pr.category_id"),
                     ("product_id", "si.product_id")):
        if f.get(key):
            where.append(f"{col} = :{key}")
            p[key] = f[key]
    sql = f"""
        SELECT so.id AS order_id, so.bill_no, so.order_date, so.status, sh.name AS shop, sh.shop_code,
               r.name AS route, COALESCE(sr.name, '{UNASSIGNED}') AS sr, si.product_id, pr.name AS product,
               c.name AS category, si.quantity_kg AS qty, si.unit_price,
               COALESCE(si.unit_type_at_time, pr.unit_type, 'KG') AS _unit,
               si.discount_amount + si.bill_disc_share AS discount,
               ROUND(si.line_total - si.bill_disc_share, 2) AS line_total,
               COALESCE(si.buying_price_at_time, si.unit_cost, 0) AS unit_cost,
               COALESCE((SELECT SUM(quantity_kg) FROM sales_return_items WHERE sales_item_id = si.id), 0) AS ret_kg,
               COALESCE((SELECT SUM(value) FROM sales_return_items WHERE sales_item_id = si.id), 0) AS ret_value
        FROM sales_items si
        JOIN sales_orders so ON so.id = si.order_id
        JOIN shops sh ON sh.id = so.shop_id
        JOIN routes r ON r.id = so.route_id
        LEFT JOIN sales_reps sr ON sr.id = so.sr_id
        JOIN products pr ON pr.product_id = si.product_id
        JOIN categories c ON c.id = pr.category_id
        WHERE {' AND '.join(where)}
        ORDER BY so.order_date, so.bill_no, si.id"""
    with db.get_connection() as conn:
        rows = [dict(r) for r in conn.execute(sql, p).fetchall()]
    for r in rows:
        r["_unit"] = db.norm_unit(r["_unit"])
        r["gross"] = _r(r["qty"] * r["unit_price"])
        r["net_kg"] = _r(r["qty"] - r["ret_kg"], 3)
        r["net_sale"] = _r(r["line_total"] - r["ret_value"])
        r["cost"] = _r(r["net_kg"] * r["unit_cost"])
        r["profit"] = _r(r["net_sale"] - r["cost"])
    return rows


SUMS = ("qty", "gross", "discount", "line_total", "ret_kg", "ret_value", "net_kg", "net_sale", "cost", "profit")
QTY_SUMS = ("qty", "ret_kg", "net_kg")


def _group(lines, keyfn, init):
    groups = OrderedDict()
    for l in lines:
        k = keyfn(l)
        g = groups.get(k)
        if g is None:
            g = groups[k] = dict(init(l), **{s: 0.0 for s in SUMS}, _bills=set(), _shops=set(), _units=set(),
                                 **{s + "_pkt": 0.0 for s in QTY_SUMS})
        for s in SUMS:
            g[s] += l[s]
        g["_units"].add(l["_unit"])
        if db.is_packet(l["_unit"]):
            for s in QTY_SUMS:
                g[s + "_pkt"] += l[s]
        g["_bills"].add(l["bill_no"])
        g["_shops"].add(l["shop_code"])
    out = []
    for g in groups.values():
        for s in SUMS:
            g[s] = _r(g[s], 3 if s in ("qty", "ret_kg", "net_kg") else 2)
        g["bills"] = len(g.pop("_bills"))
        g["shops"] = len(g.pop("_shops"))
        units = g.pop("_units")
        pkts = {s: g.pop(s + "_pkt") for s in QTY_SUMS}
        if len(units) == 1:
            g["_unit"] = units.pop()                    # one unit: keep the numbers, shown as kg or pkt
        else:
            for s in QTY_SUMS:                          # kg and packets together: never one mixed number
                g[s] = db.fmt_unit_totals(g[s] - pkts[s], pkts[s])
        g["margin"] = _pct(g["profit"], g["net_sale"])
        g["ret_pct"] = _pct(g["ret_value"], g["line_total"])
        out.append(g)
    return out


def _sales_summary(lines):
    t = {s: sum(l[s] for l in lines) for s in SUMS}
    return [*_qty_summary(lines, "net_kg", "Net Sold —"), ("Gross Billed", _r(t["gross"]), "money"),
            ("Discounts", _r(t["discount"]), "money"), ("Returns", _r(t["ret_value"]), "money"),
            ("Net Revenue", _r(t["net_sale"]), "money"), ("Profit", _r(t["profit"]), "money"),
            ("Margin %", _pct(t["profit"], t["net_sale"]), "pct")]


SALES_COLS = [("qty", "Billed", "kg", 110), ("gross", "Gross (Rs.)", "money", 110),
              ("discount", "Discount", "money", 90), ("ret_kg", "Returned", "kg", 100),
              ("ret_value", "Returns (Rs.)", "money", 105), ("net_sale", "Net Sale (Rs.)", "money", 115),
              ("cost", "Buying Cost", "money", 105), ("profit", "Profit (Rs.)", "money", 105),
              ("margin", "Margin %", "pct", 80)]
PROFIT_NOTE = ("Net Sale = billed − discounts − returns. Profit = Net Sale − buying cost of the quantity kept "
               "(billed − returned). Bills not yet reconciled have no returns yet. Packet items are counted in "
               "packets (pkt), never added to kg.")


# --------------------------------------------------------------------------- #
# 4. Sales report (by product)
# --------------------------------------------------------------------------- #
def sales(f):
    lines = _sales_lines(f)
    rows = _group(lines, lambda l: l["product_id"],
                  lambda l: {"product_id": l["product_id"], "product": l["product"], "category": l["category"]})
    rows.sort(key=lambda r: r["product_id"])
    return {"columns": [("product_id", "Product ID", "text", 92), ("product", "Product", "text", 170),
                        ("category", "Category", "text", 90), ("bills", "Bills", "int", 55)] + SALES_COLS,
            "rows": rows, "summary": _sales_summary(lines), "note": PROFIT_NOTE}


# --------------------------------------------------------------------------- #
# 5. Bill-wise detailed report
# --------------------------------------------------------------------------- #
def bill_wise(f):
    lines = _sales_lines(f)
    rows = _group(lines, lambda l: l["bill_no"],
                  lambda l: {"order_date": l["order_date"], "bill_no": l["bill_no"], "shop": l["shop"],
                             "route": l["route"], "sr": l["sr"], "status": l["status"].title()})
    cols = [("order_date", "Date", "date", 90), ("bill_no", "Bill No.", "text", 95), ("shop", "Shop", "text", 160),
            ("route", "Route", "text", 95), ("sr", "SR", "text", 105), ("status", "Status", "text", 75)]
    return {"columns": cols + SALES_COLS, "rows": rows, "summary": [("Bills", len(rows), "int")] + _sales_summary(lines),
            "note": PROFIT_NOTE}


# --------------------------------------------------------------------------- #
# 6/7. SR performance and Route-wise sales
# --------------------------------------------------------------------------- #
PERF_COLS = [("bills", "Bills", "int", 55), ("shops", "Shops", "int", 55), ("qty", "Billed", "kg", 130),
             ("gross", "Gross (Rs.)", "money", 110), ("discount", "Discount", "money", 90),
             ("ret_value", "Returns (Rs.)", "money", 105), ("ret_pct", "Return %", "pct", 75),
             ("net_sale", "Net Revenue", "money", 115), ("profit", "Profit (Rs.)", "money", 105),
             ("margin", "Margin %", "pct", 75)]


def _perf_summary(lines, rows, label):
    t = {s: sum(l[s] for l in lines) for s in SUMS}
    return [(label, len(rows), "int"), *_qty_summary(lines, "net_kg"),
            ("Gross Billed", _r(t["gross"]), "money"), ("Returns", _r(t["ret_value"]), "money"),
            ("Return %", _pct(t["ret_value"], t["line_total"]), "pct"), ("Net Revenue", _r(t["net_sale"]), "money"),
            ("Profit", _r(t["profit"]), "money")]


def sr_performance(f):
    lines = _sales_lines(f)
    rows = _group(lines, lambda l: l["sr"], lambda l: {"sr": l["sr"]})
    rows.sort(key=lambda r: -r["net_sale"])
    return {"columns": [("sr", "Sales Rep", "text", 170)] + PERF_COLS, "rows": rows,
            "summary": _perf_summary(lines, rows, "Sales Reps"),
            "note": "Return % = returns ÷ net billed. Ranked by net revenue. 'Unassigned' = bills with no SR."}


def route_sales(f):
    lines = _sales_lines(f)
    rows = _group(lines, lambda l: l["route"], lambda l: {"route": l["route"]})
    rows.sort(key=lambda r: -r["net_sale"])
    return {"columns": [("route", "Route", "text", 170)] + PERF_COLS, "rows": rows,
            "summary": _perf_summary(lines, rows, "Routes"),
            "note": "Return % = returns ÷ net billed. Ranked by net revenue."}


# --------------------------------------------------------------------------- #
# 8. Supplier inward purchases
# --------------------------------------------------------------------------- #
def supplier_purchases(f):
    """One row per GRN line: Paid Qty (billed), Free Qty (bonus, Rs. 0.00), Total Received, Buying Price and
    Total Purchase Cost (= Paid × Buying Price). Grouped by supplier with subtotals."""
    if f.get("session_id"):
        where, p = ["pi.session_id = :sid"], {"sid": f["session_id"]}
    else:
        where = ["pi.invoice_date BETWEEN :d1 AND :d2"]
        p = {"d1": f["date_from"], "d2": f["date_to"]}
    if f.get("supplier_id"):
        where.append("pi.supplier_id = :sup")
        p["sup"] = f["supplier_id"]
    if f.get("category_id"):
        where.append("pr.category_id = :cat")
        p["cat"] = f["category_id"]
    if f.get("product_id"):
        where.append("pit.product_id = :pid")
        p["pid"] = f["product_id"]
    sql = f"""
        SELECT pi.invoice_date, pi.grn_no, s.name AS supplier, pi.supplier_invoice_no, pit.product_id,
               pr.name AS product, pit.quantity_kg AS paid, COALESCE(pit.free_qty, 0) AS free,
               pit.unit_cost, pit.line_total AS cost,
               COALESCE(pit.unit_type_at_time, pr.unit_type, 'KG') AS _unit
        FROM purchase_items pit
        JOIN purchase_invoices pi ON pi.id = pit.invoice_id
        JOIN suppliers s ON s.id = pi.supplier_id
        JOIN products pr ON pr.product_id = pit.product_id
        WHERE {' AND '.join(where)}
        ORDER BY s.name COLLATE NOCASE, pi.invoice_date, pi.grn_no, pit.id"""
    with db.get_connection() as conn:
        lines = [dict(r) for r in conn.execute(sql, p).fetchall()]
    by_sup = OrderedDict()
    for r in lines:
        r["_unit"] = db.norm_unit(r["_unit"])
        r["paid"], r["free"] = _r(r["paid"], 3), _r(r["free"], 3)
        r["received"] = _r(r["paid"] + r["free"], 3)
        r["free_value"] = _r(r["free"] * r["unit_cost"])          # what the free stock would have cost
        if r["free"]:
            r["_tag"] = "pos"
        by_sup.setdefault(r["supplier"], []).append(r)
    rows = []
    for sup, lst in by_sup.items():
        rows += lst
        if len(by_sup) > 1 or len(lst) > 1:
            sub = {"_subtotal": True, "invoice_date": "", "grn_no": "", "supplier": f"{sup} — subtotal",
                   "supplier_invoice_no": f"{len({x['grn_no'] for x in lst})} GRN(s)", "product": "",
                   "cost": _r(sum(x["cost"] for x in lst)), "free_value": _r(sum(x["free_value"] for x in lst))}
            for k in ("paid", "free", "received"):          # kg and packets never added together
                sub[k] = _qty_total(lst, k)
            units = {x["_unit"] for x in lst}
            if len(units) == 1:
                sub["_unit"] = units.pop()
            rows.append(sub)
    k_free, p_free = _split(lines, "free")
    return {
        "columns": [("invoice_date", "Date", "date", 90), ("grn_no", "GRN No.", "text", 95),
                    ("supplier", "Supplier", "text", 160), ("supplier_invoice_no", "Supplier Inv.", "text", 105),
                    ("product_id", "Product ID", "text", 80), ("product", "Product", "text", 170),
                    ("paid", "Paid Qty", "kg", 100), ("free", "Free Qty", "kg", 90),
                    ("received", "Total Received", "kg", 110), ("unit_cost", "Buying Price (Rs.)", "money", 110),
                    ("cost", "Total Purchase Cost (Rs.)", "money", 140)],
        "rows": rows,
        "summary": [("GRNs", len({r["grn_no"] for r in lines}), "int"), ("Suppliers", len(by_sup), "int"),
                    *_qty_summary(lines, "paid", "Paid —"),
                    ("Free Issues — Weight (kg)", _r(k_free, 3), "kg"),
                    ("Free Issues — Packets (pkt)", int(round(p_free)), "pkt"),
                    *_qty_summary(lines, "received", "Total Received —"),
                    ("Total Purchase Cost", _r(sum(r["cost"] for r in lines)), "money"),
                    ("Free stock value @ buying price (not charged)", _r(sum(r["free_value"] for r in lines)),
                     "money")],
        "note": "Total Purchase Cost = Paid Qty × Buying Price — Free Issues add stock at Rs. 0.00 and are never "
                "part of the supplier payable. Total Received (Paid + Free) is what went into Main Stock. "
                "Grouped by supplier with subtotals."
                + (" Category/Product filter: only those items are counted." if f.get("category_id")
                   or f.get("product_id") else ""),
    }


# --------------------------------------------------------------------------- #
# Registry: name -> (function, filters it uses)
# --------------------------------------------------------------------------- #
def unload_losses(f):
    """Unload Shrinkage & SR Shortages: every line, per session / date range (unload date)."""
    q = {"session_id": f["session_id"]} if f.get("session_id") else {"date_from": f["date_from"],
                                                                      "date_to": f["date_to"]}
    for k in ("sr_id", "route_id", "product_id"):
        if f.get(k) is not None:
            q[k] = f[k]
    rows = []
    for r in db.get_shrinkage(**q):
        rows.append({"type": "Shrinkage", "session": r["session_no"], "unload": r["unload_no"],
                     "date": r["created_at"][:10], "month": f'{r["period_month"][5:]}-{r["period_month"][:4]}',
                     "route": r["route"], "sr": r["sr"], "product_id": r["product_id"], "product": r["product"],
                     "expected": r["expected_kg"], "actual": r["actual_kg"], "kg": r["shrink_kg"],
                     "rate": r["unit_cost"], "basis": "Buying", "value": r["value"], "status": "Session loss"})
    for r in db.get_sr_shortages(**q):
        rows.append({"type": "SR Shortage", "session": r["session_no"], "unload": r["unload_no"],
                     "date": r["created_at"][:10], "month": f'{r["period_month"][5:]}-{r["period_month"][:4]}',
                     "route": r["route"], "sr": r["sr"], "product_id": r["product_id"], "product": r["product"],
                     "expected": None, "actual": None, "kg": r["shortage_kg"], "rate": r["unit_price"],
                     "basis": "Selling", "value": r["value"], "status": r["status_label"]})
    rows.sort(key=lambda r: (r["session"], r["unload"], r["type"], r["product_id"]))
    _mark_units(rows)
    sh = [r for r in rows if r["type"] != "SR Shortage"]
    so = [r for r in rows if r["type"] == "SR Shortage"]
    return {
        "columns": [("type", "Type", "text", 100), ("session", "Session", "text", 75), ("unload", "Unload No.", "text", 100),
                    ("date", "Date", "text", 88), ("route", "Route", "text", 100), ("sr", "SR", "text", 100),
                    ("product_id", "ID", "text", 60), ("product", "Product", "text", 130),
                    ("expected", "Expected", "kg", 90), ("actual", "Actual", "kg", 85), ("kg", "Loss", "kg", 80),
                    ("rate", "Rate", "money", 85), ("value", "Value (Rs.)", "money", 105),
                    ("status", "Status", "text", 120)],
        "rows": rows,
        "summary": [("Shrinkage", _qty_total(sh, "kg"), "kg"),
                    ("Shrinkage Loss (Rs.)", _r(sum(r["value"] for r in sh)), "money"),
                    ("SR Shortage", _qty_total(so, "kg"), "kg"),
                    ("SR Shortage (Rs.)", _r(sum(r["value"] for r in so)), "money"),
                    ("Still to recover (Rs.)", _r(sum(r["value"] for r in so if r["status"] == "Pending")), "money")],
        "note": ("Missing weight at Route Unload: within the Allowable Unload Shrinkage Threshold it is Shrinkage "
                 "(valued at buying price), above it it is the SR's Shortage (valued at selling price). "
                 f"Current threshold: {db.shrink_rule_text()}."),
    }


REPORTS = OrderedDict([
    ("Current Live Stock", (live_stock, {"category", "product"})),
    ("Date-Wise Stock Movement (Stock Log)", (stock_movement, {"dates", "category", "product"})),
    ("Stock Adjustments (Damaged/Expired)", (adjustments, {"dates", "category", "product"})),
    ("Count Correction Report", (count_corrections, {"dates_only", "batch", "category", "product"})),
    ("Sales Report (Net Sales & Returns)", (sales, {"dates", "sr", "route", "shop", "category", "product"})),
    ("Bill-Wise Detailed Report", (bill_wise, {"dates", "sr", "route", "shop", "category", "product"})),
    ("SR Performance Report", (sr_performance, {"dates", "sr", "route", "shop", "category", "product"})),
    ("Route-Wise Sales Report", (route_sales, {"dates", "sr", "route", "shop", "category", "product"})),
    ("Supplier Inward Purchase Report", (supplier_purchases, {"dates", "supplier", "category", "product"})),
    ("Unload Shrinkage & SR Shortages", (unload_losses, {"dates", "sr", "route", "product"})),
])


def run(report_name, filters):
    """Run one report and keep only its essential columns (clean_report.ESSENTIAL)."""
    import clean_report
    return clean_report.trim(_mark_result(_run(report_name, filters)), "rc", report_name)


def _mark_result(res):
    """Any product row still without a unit gets the registry one (its saved unit is used where the report has it)."""
    _mark_units(res.get("rows") or [], "unit_type_at_time")
    return res


def _run(report_name, filters):
    fn, used = REPORTS[report_name]
    f = dict(filters)
    if "dates" not in used:
        f.pop("session_id", None)
    if f.get("session_id"):
        header = db.session_header(f["session_id"])
        res = fn(f)
        res["header"] = header
        return res
    f.pop("session_id", None)
    if "dates" in used or "dates_only" in used:
        for k in ("date_from", "date_to"):
            db._check_date(f.get(k))
        if f["date_from"] > f["date_to"]:
            raise db.ValidationError("'From' date is after the 'To' date.")
    return fn(f)


# --------------------------------------------------------------------------- #
# Excel export of exactly what is on screen
# --------------------------------------------------------------------------- #
def export_xlsx(path, report_name, filter_text, result):
    return export_multi(path, [(report_name, result)], filter_text)


def export_multi(path, reports_list, filter_text):
    """One workbook, one sheet per (report_name, result)."""
    import reports as xl   # shares openpyxl loading (and the in-app installer)
    xl._require()
    from openpyxl import Workbook
    wb = Workbook()
    for i, (name, result) in enumerate(reports_list):
        ws = wb.active if i == 0 else wb.create_sheet()
        title = "".join(ch for ch in name if ch not in '[]:*?/\\')[:31]
        ws.title = title if len(reports_list) > 1 else "Report"
        _write_sheet(ws, name, filter_text, result)
    try:
        wb.save(path)
    except PermissionError:
        raise xl.ReportError(f"Can't save {os.path.basename(path)} — is it open in Excel? Close it and try again.")
    return path


def _write_sheet(ws, report_name, filter_text, result):
    """The clean report layout (clean_report.write_sheet) — same look in every module."""
    import clean_report
    company = db.get_settings()["company_name"] or "Dinith Farm"
    info = [("Session", result.get("header")), ("Showing", filter_text)]
    clean_report.write_sheet(ws, f"{company} — {report_name}", info, result)
