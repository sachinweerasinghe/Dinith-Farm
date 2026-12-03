"""Farm-only reports (Farm window › Farm Reports) with Excel and PDF / print export.

Reads only the farm_* tables (through farm_db). Files go to Reports\\Farm\\ — they are not part of the company
Reports Center or Month-End.

A report result is a dict:
  {title, subtitle, columns:[(key, header, kind, width)], rows:[{...}], summary:[(label, value, kind)],
   note, tables:[(title, result)]}
kinds: text · date · int · qty (fractions) · money · pct · weight
"""
import os
from datetime import date, datetime

import farm_db as fdb
from app_paths import REPORT_DIR

REPORTS = ("Batch Summary & Live Flock Status",
           "Daily Flock, Mortality & Average Weight History",
           "Booster Stock, Usage, Waste & Remaining Balance",
           "Farm Expenses, Receipts & Running Balance Ledger",
           "Farm Costs Breakdown by Category & Batch",
           "Full Batch Profitability Summary",
           "Farm Change History (Audit Trail)",
           "Farm Worker Batch Payments",
           "FCR Tracking (Day-by-day)")
SHEET_NAMES = ("Batch Summary", "Daily Flock History", "Booster Stock & Usage", "Expenses Receipts Ledger",
               "Costs by Category & Batch", "Batch Profitability", "Change History", "Worker Batch Payments",
               "FCR Tracking")
WORKER_PAY_INDEX = 7
PROFIT_INDEX = 5
FARM_DIR = os.path.join(REPORT_DIR, "Farm")
GREEN_HEX = "2E7D32"


def fmt(v, kind):
    if v is None or v == "":
        return ""
    if kind == "money":
        return f"{v:,.2f}"
    if kind == "int":
        return f"{int(v):,}"
    if kind == "qty":
        return fdb.fmt_qty(v)
    if kind == "kg":
        return f"{v:,.3f}".rstrip("0").rstrip(".")
    if kind == "pct":
        return f"{v:,.2f}%"
    if kind == "signed":
        return f"{int(v):+,}" if v else ""
    if kind == "fcr":
        return f"{v:.3f}"
    if kind == "fcr2":
        return f"{v:.2f}"
    if kind == "grams":
        return fdb.fmt_weight(v, "g")
    return str(v)


def _pct(a, b):
    return round(a * 100.0 / b, 2) if b else 0.0


def _batches(batch_id, date_to=None):
    bs = [b for b in fdb.get_batches() if not batch_id or b["id"] == batch_id]
    if date_to:
        bs = [b for b in bs if b["placement_date"] <= date_to]
    return sorted(bs, key=lambda b: (b["placement_date"], b["batch_code"]))


def _filters_text(batch_id, d_from, d_to):
    bname = "All Batches"
    if batch_id:
        b = fdb.get_batch(batch_id)
        bname = b["batch_code"] if b else "?"
    rng = f"{d_from or 'start'} to {d_to or 'today'}"
    return f"Batch: {bname} · Period: {rng} · Internal farm records — not company accounts"


# --------------------------------------------------------------------------- #
# 1. Batch Summary & Live Flock Status (as at the To date)
# --------------------------------------------------------------------------- #
def batch_summary(batch_id=None, d_from=None, d_to=None):
    to = d_to or date.today().isoformat()
    rows = []
    costs, _ = fdb.get_ledger_entries(None, None, to)
    for b in _batches(batch_id, to):
        lines = [r for r in fdb.get_ledger(b["id"]) if r["entry_date"] <= to]
        added = sum(r["added"] for r in lines)
        deaths = sum(r["deaths"] for r in lines)
        rem = sum(r["removals"] for r in lines)
        adj = sum(r["adjustment"] for r in lines)
        sold = sum(r["sold"] for r in lines)
        live = lines[-1]["closing_balance"] if lines else b["start_count"]
        w = [r for r in lines if r["avg_weight_g"]]
        ref = to
        if b["status"] == "Completed" and b["completed_date"] and b["completed_date"] < to:
            ref = b["completed_date"]
        age = (date.fromisoformat(ref) - date.fromisoformat(b["placement_date"])).days + 1
        bc = [r for r in costs if r["batch_id"] == b["id"]]
        cost = sum(r["outflow"] for r in bc)
        sales = fdb.get_sales(b["id"], date_to=to)
        revenue = sum(x["total_value"] for x in sales)
        rows.append({"batch": b["batch_code"], "placed": b["placement_date"], "status": b["status"],
                     "breed": b["breed"], "start": b["start_count"], "added": added, "deaths": deaths,
                     "removals": rem, "adjust": adj, "mortality": _pct(deaths, b["start_count"]),
                     "sold": sold, "live": live,
                     "weight": fdb.fmt_weight(w[-1]["avg_weight_g"], w[-1]["weight_unit"]) if w else "—",
                     "weight_date": w[-1]["entry_date"] if w else "", "age": age, "cost": cost, "revenue": revenue,
                     "net": revenue - cost})
    cols = [("batch", "Batch", "text", 12), ("placed", "Placed", "date", 11), ("status", "Status", "text", 10),
            ("breed", "Breed", "text", 12), ("start", "Starting Chicks", "int", 10), ("added", "Added", "int", 8),
            ("deaths", "Total Deaths", "int", 9), ("mortality", "Mortality %", "pct", 9),
            ("removals", "Other Removals", "int", 9), ("adjust", "Count Corrections", "signed", 10),
            ("sold", "Birds Sold", "int", 9), ("live", "Current Live Count", "int", 10),
            ("weight", "Latest Avg Weight", "text", 11), ("weight_date", "Weighed On", "date", 11),
            ("age", "Age (Days)", "int", 8), ("cost", "Total Batch Cost (Rs.)", "money", 14),
            ("revenue", "Bird Sales Billed (Rs.)", "money", 14), ("net", "Direct Net (Rs.)", "money", 13)]
    summ = [("Batches", len(rows), "int"), ("Starting chicks", sum(r["start"] for r in rows), "int"),
            ("Total deaths", sum(r["deaths"] for r in rows), "int"),
            ("Mortality %", _pct(sum(r["deaths"] for r in rows), sum(r["start"] for r in rows)), "pct"),
            ("Birds sold", sum(r["sold"] for r in rows), "int"),
            ("Current live birds", sum(r["live"] for r in rows), "int"),
            ("Total batch cost (Rs.)", sum(r["cost"] for r in rows), "money")]
    return {"title": REPORTS[0], "subtitle": _filters_text(batch_id, d_from, d_to), "columns": cols, "rows": rows,
            "summary": summ,
            "note": f"Status as at {to} (whole batch life up to that date). Mortality % = total deaths ÷ starting "
                    "chicks (birds sold are not losses). Total batch cost = Farm ledger expenses of the batch; Direct "
                    "Net = bird sales billed − batch cost.",
            "empty": "No batches placed on or before the To date."}


# --------------------------------------------------------------------------- #
# 2. Daily Flock, Mortality & Average Weight History
# --------------------------------------------------------------------------- #
def daily_history(batch_id=None, d_from=None, d_to=None):
    rows = []
    for b in _batches(batch_id, d_to):
        cum = 0
        for r in fdb.get_ledger(b["id"]):
            cum += r["deaths"]
            if (d_from and r["entry_date"] < d_from) or (d_to and r["entry_date"] > d_to):
                continue
            daily = r["entry_type"] == "DAILY"
            rows.append({"batch": b["batch_code"], "date": r["entry_date"], "day": r["day_no"],
                         "weight": r["weight_text"], "prev": r["prev_balance"],
                         "added": r["added"] if daily else None, "deaths": r["deaths"] if daily else None,
                         "removals": r["removals"] if daily else None, "sold": r["sold"] or None,
                         "adjust": r["adjustment"] if r["entry_type"] == "ADJUST" else None,
                         "closing": r["closing_balance"],
                         "day_mort": _pct(r["deaths"], r["prev_balance"]) if daily else None,
                         "cum_deaths": cum, "cum_mort": _pct(cum, b["start_count"]), "notes": r["notes_text"],
                         "type": r["entry_type"]})
    cols = [("batch", "Batch", "text", 11), ("date", "Date", "date", 11), ("day", "Day #", "int", 6),
            ("weight", "Avg Weight", "text", 10), ("prev", "Previous Bal", "int", 10), ("added", "Added", "int", 7),
            ("deaths", "Deaths", "int", 7), ("removals", "Other Removals", "int", 9),
            ("sold", "Birds Sold", "int", 8), ("adjust", "Correction", "signed", 9),
            ("closing", "Closing Balance", "int", 11), ("day_mort", "Daily Mortality %", "pct", 10),
            ("cum_deaths", "Cumulative Deaths", "int", 10), ("cum_mort", "Cumulative Mortality %", "pct", 11),
            ("notes", "Notes", "text", 40)]
    summ = [("Lines", len(rows), "int"), ("Chicks added", sum(r["added"] or 0 for r in rows), "int"),
            ("Deaths", sum(r["deaths"] or 0 for r in rows), "int"),
            ("Other removals", sum(r["removals"] or 0 for r in rows), "int"),
            ("Birds sold", sum(r["sold"] or 0 for r in rows), "int"),
            ("Count corrections", sum(r["adjust"] or 0 for r in rows), "signed")]
    return {"title": REPORTS[1], "subtitle": _filters_text(batch_id, d_from, d_to), "columns": cols, "rows": rows,
            "summary": summ, "row_tag": lambda r: {"ADJUST": "adjust", "SALE": "sale"}.get(r["type"])
            or ("sale" if r["sold"] else None),
            "note": "Closing = Previous + Added − Deaths − Other Removals − Birds Sold. Daily mortality % = deaths ÷ "
                    "previous balance; cumulative mortality % = deaths so far ÷ starting chicks (sales are not "
                    "mortality). Correction lines are physical recounts (reason in Notes).",
            "empty": "No daily ledger lines in this period."}


# --------------------------------------------------------------------------- #
# 3. Booster Stock, Usage, Waste & Remaining Balance
# --------------------------------------------------------------------------- #
def booster_report(batch_id=None, d_from=None, d_to=None):
    lines = fdb.get_booster_ledger(batch_id, date_to=d_to)
    summ_rows = {}
    detail = []
    for r in lines:
        k = (r["batch_code"], r["booster_name"].lower())
        s = summ_rows.setdefault(k, {"batch": r["batch_code"], "name": r["booster_name"], "unit": r["unit"],
                                     "opening": 0.0, "received": 0.0, "used": 0.0, "wasted": 0.0, "balance": 0.0,
                                     "lines": 0})
        if d_from and r["entry_date"] < d_from:
            s["opening"] = r["balance"]
            s["balance"] = r["balance"]
            continue
        s["received"] += r["received"]
        s["used"] += r["used"]
        s["wasted"] += r["wasted"]
        s["balance"] = r["balance"]
        s["lines"] += 1
        detail.append({"batch": r["batch_code"], "date": r["entry_date"], "name": r["booster_name"],
                       "unit": r["unit"], "prev": r["prev_balance"], "received": r["received"], "used": r["used"],
                       "wasted": r["wasted"], "balance": r["balance"], "notes": r["notes"]})
    rows = sorted(summ_rows.values(), key=lambda s: (s["batch"], s["name"].lower()))
    for s in rows:
        s["waste_pct"] = _pct(s["wasted"], s["used"] + s["wasted"])
    cols = [("batch", "Batch", "text", 11), ("name", "Booster Name / Type", "text", 22), ("unit", "Unit", "text", 8),
            ("opening", "Opening Balance", "qty", 10), ("received", "Received / Filled", "qty", 10),
            ("used", "Used", "qty", 9), ("wasted", "Wasted", "qty", 9), ("waste_pct", "Waste %", "pct", 8),
            ("balance", "Remaining Balance", "qty", 11), ("lines", "Lines", "int", 6)]
    dcols = [("batch", "Batch", "text", 11), ("date", "Date", "date", 11), ("name", "Booster Name / Type", "text", 20),
             ("unit", "Unit", "text", 8), ("prev", "Previous Balance", "qty", 10),
             ("received", "Stock Received", "qty", 10), ("used", "Amount Used", "qty", 9),
             ("wasted", "Amount Wasted", "qty", 9), ("balance", "Remaining Balance", "qty", 11),
             ("notes", "Notes", "text", 34)]
    return {"title": REPORTS[2], "subtitle": _filters_text(batch_id, d_from, d_to), "columns": cols, "rows": rows,
            "summary": [("Boosters tracked", len(rows), "int"), ("Ledger lines in period", len(detail), "int")],
            "note": "Remaining Balance = Previous + Received − Used − Wasted, kept separately per batch and booster. "
                    "Amounts are in each booster's own unit (fractions such as 2 1/2 shown as written).",
            "tables": [("Booster ledger lines", {"columns": dcols, "rows": detail,
                                                 "empty": "No booster lines in this period."})],
            "empty": "No booster records in this period."}


# --------------------------------------------------------------------------- #
# 4. Farm Expenses, Receipts & Running Balance Ledger
# --------------------------------------------------------------------------- #
def ledger_report(batch_id=None, d_from=None, d_to=None):
    entries, brought = fdb.get_ledger_entries(batch_id, d_from, d_to)
    key = "batch_balance" if batch_id else "farm_balance"
    rows = [{"date": d_from or "", "scope": "", "category": "", "description": "Balance brought forward"
             if d_from else "Farm Opening Balance" if not batch_id else "Batch start", "qty": None,
             "price": None, "out": None, "in": None, "balance": brought, "note": ""}]
    for r in entries:
        rows.append({"date": r["entry_date"], "scope": r["scope_text"], "category": r["category"],
                     "description": r["description"], "qty": r["qty"], "price": r["unit_price"],
                     "out": r["outflow"] or None, "in": r["inflow"] or None, "balance": r[key],
                     "note": r["payment_note"]})
    out = sum(r["outflow"] for r in entries)
    inn = sum(r["inflow"] for r in entries)
    cols = [("date", "Date", "date", 11), ("scope", "Batch / Scope", "text", 12), ("category", "Category", "text", 20),
            ("description", "Description", "text", 32), ("qty", "Qty", "qty", 7),
            ("price", "Unit Price", "money", 10), ("out", "Expense / Outflow (Rs.)", "money", 14),
            ("in", "Receipt / Inflow (Rs.)", "money", 14),
            ("balance", ("Batch" if batch_id else "Farm") + " Running Balance (Rs.)", "money", 15),
            ("note", "Payment Note / Method", "text", 20)]
    summ = [("Brought forward", brought, "money"), ("Expenses", out, "money"), ("Receipts", inn, "money"),
            ("Closing balance", round(brought + inn - out, 2), "money")]
    return {"title": REPORTS[3], "subtitle": _filters_text(batch_id, d_from, d_to), "columns": cols, "rows": rows,
            "summary": summ,
            "note": "Internal Farm Ledger Balance — Not Synced to Company Finance. "
                    + ("Batch running balance = this batch's receipts − expenses." if batch_id else
                       "Running balance = Farm Opening Balance + receipts − expenses (all batches and farm overall). "
                       "A negative balance means expenses so far exceed receipts.")}


# --------------------------------------------------------------------------- #
# 5. Farm Costs Breakdown by Category & Batch
# --------------------------------------------------------------------------- #
def breakdown_report(batch_id=None, d_from=None, d_to=None):
    entries, _ = fdb.get_ledger_entries(batch_id, d_from, d_to)
    scopes = []
    for r in entries:
        if r["scope_text"] not in scopes:
            scopes.append(r["scope_text"])
    scopes.sort(key=lambda s: (s == "Farm Overall", s))
    keys = {s: f"s{i}" for i, s in enumerate(scopes)}

    def pivot(field):
        cats = {}
        for r in entries:
            if not r[field]:
                continue
            row = cats.setdefault(r["category"], {"category": r["category"], "total": 0.0})
            row[keys[r["scope_text"]]] = row.get(keys[r["scope_text"]], 0.0) + r[field]
            row["total"] += r[field]
        rows = sorted(cats.values(), key=lambda x: -x["total"])
        grand = sum(x["total"] for x in rows)
        for x in rows:
            x["share"] = _pct(x["total"], grand)
        if rows:
            tot = {"category": "TOTAL", "total": grand, "share": 100.0}
            for s in scopes:
                tot[keys[s]] = sum(x.get(keys[s], 0.0) for x in rows)
            rows.append(tot)
        cols = ([("category", "Category", "text", 26)] + [(keys[s], s, "money", 13) for s in scopes] +
                [("total", "Total (Rs.)", "money", 14), ("share", "Share %", "pct", 8)])
        return cols, rows

    cols, rows = pivot("outflow")
    rcols, rrows = pivot("inflow")
    by_batch = []
    for b in _batches(batch_id):
        mine = [r for r in entries if r["batch_id"] == b["id"]]
        if not mine:
            continue
        o = sum(r["outflow"] for r in mine)
        i = sum(r["inflow"] for r in mine)
        by_batch.append({"batch": b["batch_code"], "status": b["status"], "start": b["start_count"],
                         "live": b["live_count"], "out": o, "in": i, "net": i - o,
                         "per_start": round(o / b["start_count"], 2) if b["start_count"] else 0.0,
                         "per_live": round(o / b["live_count"], 2) if b["live_count"] else 0.0})
    if not batch_id:
        fo = [r for r in entries if not r["batch_id"]]
        if fo:
            o = sum(r["outflow"] for r in fo)
            i = sum(r["inflow"] for r in fo)
            by_batch.append({"batch": "Farm Overall", "status": "", "start": None, "live": None, "out": o, "in": i,
                             "net": i - o, "per_start": None, "per_live": None})
    bcols = [("batch", "Batch / Scope", "text", 13), ("status", "Status", "text", 10),
             ("start", "Starting Chicks", "int", 10), ("live", "Current Live", "int", 10),
             ("out", "Expenses (Rs.)", "money", 14), ("in", "Receipts (Rs.)", "money", 14),
             ("net", "Net (Rs.)", "money", 14), ("per_start", "Cost / Chick Placed", "money", 11),
             ("per_live", "Cost / Live Bird", "money", 11)]
    return {"title": REPORTS[4], "subtitle": _filters_text(batch_id, d_from, d_to), "columns": cols, "rows": rows,
            "summary": [("Total expenses (Rs.)", sum(r["outflow"] for r in entries), "money"),
                        ("Total receipts (Rs.)", sum(r["inflow"] for r in entries), "money")],
            "row_tag": lambda r: "total" if r["category"] == "TOTAL" else None,
            "note": "Expenses by category (rows) and batch / farm overall (columns) for the period.",
            "tables": [("Receipts by category & batch", {"columns": rcols, "rows": rrows,
                                                          "empty": "No receipts in this period."}),
                       ("Totals by batch", {"columns": bcols, "rows": by_batch, "empty": "No entries."})],
            "empty": "No farm expenses in this period."}


# --------------------------------------------------------------------------- #
# 6. Full Batch Profitability Summary
# --------------------------------------------------------------------------- #
DIRECT_GROUPS = (("Chicks", ("chick",)), ("Feed", ("feed",)), ("Medicine", ("medicine", "beheth")),
                 ("Vaccine / Booster", ("vaccine", "booster")), ("Paddy Husk / Dahaiya", ("husk", "litter", "dahaiya")),
                 ("Utilities", ("water", "utilit", "electric")), ("Labor", ("labor", "labour", "wage")))


def _group(category):
    low = category.lower()
    for name, keys in DIRECT_GROUPS:
        if any(k in low for k in keys):
            return name
    return "Other"


def _active_in(b, d_from, d_to):
    end = b["completed_date"] if b["status"] == "Completed" and b["completed_date"] else None
    return (not d_to or b["placement_date"] <= d_to) and (not d_from or not end or end >= d_from)


def profitability(batch_id=None, d_from=None, d_to=None, opts=None):
    """Revenue (every partial harvest) vs direct batch costs from Day 1, KPIs, and optional shared Farm Overall
    overheads (equal split across the batches active in the period, or a % of them)."""
    opts = opts or {}
    overhead_on = bool(opts.get("overhead"))
    method = opts.get("method", "equal")
    pct = float(opts.get("percent") or 0)
    entries, _ = fdb.get_ledger_entries(None, d_from, d_to)
    farm_overall = sum(r["outflow"] for r in entries if not r["batch_id"])
    batches = [b for b in _batches(batch_id, d_to)]
    sharing = [b for b in fdb.get_batches() if _active_in(b, d_from, d_to)] or batches
    per_batch_share = (farm_overall / len(sharing) if method == "equal" else farm_overall * pct / 100.0) \
        if overhead_on and sharing else 0.0
    summary_rows, revenue_rows, cost_rows = [], [], {}
    totals = {"rev": 0.0, "cash": 0.0, "pending": 0.0, "cost": 0.0, "over": 0.0, "birds": 0, "kg": 0.0}
    for b in batches:
        sales = fdb.get_sales(b["id"], date_from=d_from, date_to=d_to)
        rev = sum(x["total_value"] for x in sales)
        cash = sum(x["paid"] for x in sales)
        birds = sum(x["birds"] for x in sales)
        kg = sum(x["weight_kg"] or 0 for x in sales)
        for x in sales:
            revenue_rows.append({"batch": b["batch_code"], "no": x["sale_no"], "date": x["sale_date"],
                                 "day": x["day_no"], "buyer": x["buyer"], "birds": x["birds"],
                                 "kg": x["weight_kg"], "avg": x["avg_kg"],
                                 "rate": x["rate"] if x["rate_basis"] == "KG" else None,
                                 "rate_bird": x["rate"] if x["rate_basis"] == "BIRD" else None,
                                 "value": x["total_value"], "paid": x["paid"], "due": x["due"]})
        direct = [r for r in entries if r["batch_id"] == b["id"] and r["outflow"]]
        cost = sum(r["outflow"] for r in direct)
        for r in direct:
            g = cost_rows.setdefault(_group(r["category"]), {})
            g[b["batch_code"]] = g.get(b["batch_code"], 0.0) + r["outflow"]
        lines = [r for r in fdb.get_ledger(b["id"]) if not d_to or r["entry_date"] <= d_to]
        deaths = sum(r["deaths"] for r in lines)
        added = sum(r["added"] for r in lines)
        share = per_batch_share if overhead_on and any(x["id"] == b["id"] for x in sharing) else 0.0
        net = rev - cost
        true_net = net - share
        total_cost = cost + share
        summary_rows.append({
            "batch": b["batch_code"], "status": b["status"], "placed": b["start_count"] + added, "sold": birds,
            "deaths": deaths, "mort": _pct(deaths, b["start_count"]), "kg": kg,
            "avg": round(kg / birds, 3) if birds and kg else None, "rev": rev, "cash": cash, "pending": rev - cash,
            "cost": cost, "net": net, "over": share if overhead_on else None,
            "true_net": true_net if overhead_on else None,
            "cost_kg": round(total_cost / kg, 2) if kg else None,
            "profit_bird": round((true_net if overhead_on else net) / birds, 2) if birds else None})
        for k, v in (("rev", rev), ("cash", cash), ("pending", rev - cash), ("cost", cost), ("over", share),
                     ("birds", birds), ("kg", kg)):
            totals[k] += v
    cols = [("batch", "Batch", "text", 11), ("status", "Status", "text", 9), ("placed", "Birds Placed", "int", 9),
            ("sold", "Birds Sold", "int", 9), ("deaths", "Deaths", "int", 7), ("mort", "Mortality %", "pct", 9),
            ("kg", "Live Weight Sold (kg)", "kg", 11), ("avg", "Avg Weight at Sale (kg)", "kg", 10),
            ("rev", "Sales Revenue (Rs.)", "money", 14), ("cash", "Cash Collected (Rs.)", "money", 14),
            ("pending", "Pending Buyer Credit (Rs.)", "money", 14), ("cost", "Direct Batch Costs (Rs.)", "money", 14),
            ("net", "Direct Net Profit / Loss (Rs.)", "money", 15)]
    if overhead_on:
        cols += [("over", "Shared Farm Overheads (Rs.)", "money", 14),
                 ("true_net", "True Net After Overheads (Rs.)", "money", 15)]
    cols += [("cost_kg", "Cost per kg Produced (Rs./kg)", "money", 12),
             ("profit_bird", "Net Profit per Bird Sold (Rs.)", "money", 12)]
    for r in summary_rows:
        r["kg"] = r["kg"] or None
    net_all = totals["rev"] - totals["cost"]
    true_all = net_all - totals["over"]
    summ = [("Revenue", totals["rev"], "money"), ("Direct costs", totals["cost"], "money"),
            ("Direct Net", net_all, "money")]
    if overhead_on:
        summ.append(("True Net after overheads", true_all, "money"))
    placed = sum(r["placed"] for r in summary_rows)
    deaths = sum(r["deaths"] for r in summary_rows)
    starts = sum(b["start_count"] for b in batches)
    all_cost = totals["cost"] + (totals["over"] if overhead_on else 0)
    final = true_all if overhead_on else net_all
    kpi = [("Revenue", "Total Billed Sales Revenue (Rs.)", totals["rev"], "money"),
           ("Revenue", "Total Cash Collected (Rs.)", totals["cash"], "money"),
           ("Revenue", "Pending Buyer Credit (Rs.)", totals["pending"], "money"),
           ("Costs", "Total Direct Batch Costs (Rs.)", totals["cost"], "money")]
    if overhead_on:
        kpi.append(("Costs", "Shared Farm Overall Costs Allocated (Rs.)", totals["over"], "money"))
    kpi.append(("Profit", "Direct Batch Net Profit / Loss (Rs.)", net_all, "money"))
    if overhead_on:
        kpi.append(("Profit", "True Net Batch Profit After Farm Overheads (Rs.)", true_all, "money"))
    kpi += [("KPI", "Total Birds Placed", placed, "int"), ("KPI", "Total Birds Sold", totals["birds"], "int"),
            ("KPI", "Total Deaths", deaths, "int"), ("KPI", "Mortality % (deaths ÷ starting chicks)",
                                                     _pct(deaths, starts), "pct"),
            ("KPI", "Total Live Weight Sold (kg)", round(totals["kg"], 3) or None, "kg"),
            ("KPI", "Average Bird Weight at Sale (kg)",
             round(totals["kg"] / totals["birds"], 3) if totals["birds"] and totals["kg"] else None, "kg"),
            ("KPI", "Cost per kg Produced (Rs./kg)" + (" — incl. overheads" if overhead_on else ""),
             round(all_cost / totals["kg"], 2) if totals["kg"] else None, "money"),
            ("KPI", "Net Profit per Bird Sold (Rs.)", round(final / totals["birds"], 2) if totals["birds"] else None,
             "money")]
    kpi_rows = [{"section": sec, "metric": m, "value": v, "_kind": k} for sec, m, v, k in kpi]
    kpi_cols = [("section", "Section", "text", 12), ("metric", "Profitability & KPI Summary", "text", 46),
                ("value", "Value", "auto", 20)]
    rcols = [("batch", "Batch", "text", 11), ("no", "Sale ID", "text", 8), ("date", "Harvest Date", "date", 11),
             ("day", "Day #", "int", 6), ("buyer", "Buyer", "text", 16), ("birds", "Birds Sold", "int", 8),
             ("kg", "Live Weight (kg)", "kg", 10), ("avg", "Avg kg / Bird", "kg", 8),
             ("rate", "Rate (Rs./kg)", "money", 10), ("rate_bird", "Rate (Rs./bird)", "money", 10),
             ("value", "Billed (Rs.)", "money", 13), ("paid", "Collected (Rs.)", "money", 13),
             ("due", "Pending Credit (Rs.)", "money", 13)]
    bcodes = [b["batch_code"] for b in batches]
    order = [g for g, _ in DIRECT_GROUPS] + ["Other"]
    crow = []
    for g in order:
        if g in cost_rows:
            row = {"category": g, "total": sum(cost_rows[g].values())}
            for i_, code in enumerate(bcodes):
                row[f"b{i_}"] = cost_rows[g].get(code)
            crow.append(row)
    if crow:
        tot = {"category": "TOTAL", "total": sum(r["total"] for r in crow)}
        for i_, code in enumerate(bcodes):
            tot[f"b{i_}"] = sum(r.get(f"b{i_}") or 0 for r in crow)
        crow.append(tot)
    ccols = ([("category", "Cost Category", "text", 22)] + [(f"b{i_}", code, "money", 13)
                                                           for i_, code in enumerate(bcodes)]
             + [("total", "Total (Rs.)", "money", 14)])
    tables = [("Revenue — every partial harvest", {"columns": rcols, "rows": revenue_rows,
                                                    "empty": "No bird sales in this period."}),
              ("Direct batch costs by category", {"columns": ccols, "rows": crow,
                                                  "empty": "No batch costs recorded."}),
              ("Per-batch comparison", {"columns": cols, "rows": summary_rows, "empty": "No batches."})]
    note = ("Direct Net = bird sales billed − expenses recorded against the batch (from Day 1"
            + (f", within {d_from or 'start'} – {d_to or 'today'}" if d_from or d_to else "") + "). "
            "Mortality % = deaths ÷ starting chicks. Cost per kg = costs ÷ live kg sold.")
    if overhead_on:
        how = (f"split equally across the {len(sharing)} batch(es) active in the period"
               if method == "equal" else f"{pct:g}% of them charged to each batch")
        note += (f" Shared overheads: Farm Overall expenses in the period Rs. {farm_overall:,.2f}, {how} "
                 f"(Rs. {per_batch_share:,.2f} per batch).")
    return {"title": REPORTS[PROFIT_INDEX], "subtitle": _filters_text(batch_id, d_from, d_to), "columns": kpi_cols,
            "rows": kpi_rows if batches else [], "summary": summ, "note": note, "tables": tables,
            "row_tag": lambda r: "total" if r["section"] == "Profit" else None,
            "empty": "No batches in this period."}


def audit_report(batch_id=None, d_from=None, d_to=None):
    rows = []
    for r in fdb.get_audit(batch_id, limit=100000):
        day = r["at"][:10]
        if (d_from and day < d_from) or (d_to and day > d_to):
            continue
        rows.append({"at": r["at"], "action": r["action"], "details": r["details"]})
    return {"title": REPORTS[6], "subtitle": _filters_text(batch_id, d_from, d_to),
            "columns": [("at", "When", "text", 18), ("action", "Action", "text", 22), ("details", "Details", "text", 90)],
            "rows": rows, "summary": [("Changes", len(rows), "int")],
            "row_tag": lambda r: "adjust" if r["action"].startswith("Count correction") else None,
            "note": "Every Farm change (batches, daily lines, count corrections with reason, boosters, ledger).",
            "empty": "No changes recorded in this period."}


# --------------------------------------------------------------------------- #
# 8. Farm Worker Batch Payments (farm-only — never part of company payroll)
# --------------------------------------------------------------------------- #
PAY_COLUMNS = [("pay_no", "Pay Sheet", "text", 9), ("batch_code", "Batch ID", "text", 10),
               ("worker", "Worker Name", "text", 20), ("placement_date", "Placement Date", "date", 11),
               ("final_sale_date", "Final Sale Date", "date", 11), ("eligible", "Eligible Bird Count", "int", 10),
               ("final_w", "Final Avg Weight", "grams", 10), ("final_alive", "Alive Birds (final FCR day)", "int", 10),
               ("final_live", "Total Live Weight (kg)", "kg", 11), ("final_boost", "Cumulative Booster Used (kg)", "kg", 12),
               ("final_fcr", "Final FCR", "fcr2", 7), ("rate", "Rate per 1,000 Birds (Rs.)", "money", 12),
               ("share", "Share %", "pct", 7), ("amount", "Total Payable Amount (Rs.)", "money", 13)]


def worker_payments(batch_id=None, d_from=None, d_to=None):
    sheets = fdb.get_pay_sheets(batch_id, d_from, d_to)
    rows = []
    for p in sheets:
        for ln in p["lines"]:
            rows.append({"pay_no": p["pay_no"], "batch_code": p["batch_code"], "worker": ln["worker_name"]
                         + (f" ({ln['emp_code']})" if ln["emp_code"] else ""),
                         "placement_date": p["placement_date"], "final_sale_date": p["final_sale_date"] or "",
                         "eligible": p["eligible_birds"], "final_w": p["final_avg_weight_g"],
                         "final_alive": p.get("final_alive_birds"), "final_live": p.get("final_live_weight_kg"),
                         "final_boost": p.get("final_booster_kg"), "final_fcr": p["final_fcr"],
                         "rate": p["rate_per_1000"], "share": ln["share_pct"], "amount": ln["amount"]})
    total = round(sum(p["total_amount"] for p in sheets), 2)
    workers = {}
    for r in rows:
        workers[r["worker"]] = round(workers.get(r["worker"], 0) + r["amount"], 2)
    by_worker = {"columns": [("worker", "Worker", "text", 24), ("amount", "Total Paid (Rs.)", "money", 14)],
                 "rows": [{"worker": k, "amount": v} for k, v in sorted(workers.items())], "summary": []}
    sheet_rows = [{"pay_no": p["pay_no"], "batch_code": p["batch_code"], "pay_date": p["pay_date"],
                   "basis": "Birds sold" if p["eligible_basis"] == "SOLD" else "Chicks placed",
                   "eligible": p["eligible_birds"], "table_fcr": p["table_fcr"], "ref_fcr": p["reference_fcr"],
                   "final_fcr": p["final_fcr"], "how": ("override: " + p["override_reason"]) if p["fcr_overridden"]
                   else "automatic FCR (FCR Tracking)", "rate": p["rate_per_1000"], "base": p["base_amount"],
                   "adj": p["adjustment"], "adj_notes": p["adjustment_notes"], "total": p["total_amount"]}
                  for p in sheets]
    by_sheet = {"columns": [("pay_no", "Pay Sheet", "text", 9), ("batch_code", "Batch ID", "text", 10),
                            ("pay_date", "Pay Date", "date", 10), ("basis", "Eligible Basis", "text", 11),
                            ("eligible", "Eligible Birds", "int", 9), ("table_fcr", "FCR Table (final day)", "fcr", 9),
                            ("ref_fcr", "Feed kg ÷ Live kg", "fcr", 9), ("final_fcr", "Final FCR Used", "fcr2", 8),
                            ("how", "Final FCR From", "text", 18), ("rate", "Rate / 1,000 (Rs.)", "money", 11),
                            ("base", "Base Payout (Rs.)", "money", 11), ("adj", "Bonus / Adj. (Rs.)", "money", 10),
                            ("adj_notes", "Adjustment Notes", "text", 16), ("total", "Total (Rs.)", "money", 11)],
                "rows": sheet_rows, "summary": []}
    return {"title": REPORTS[WORKER_PAY_INDEX], "subtitle": _filters_text(batch_id, d_from, d_to),
            "columns": PAY_COLUMNS, "rows": rows,
            "summary": [("Pay sheets", len(sheets), "int"), ("Workers paid", len(workers), "int"),
                        ("Birds paid for", sum(p["eligible_birds"] for p in sheets), "int"),
                        ("Total worker batch payments", total, "money")],
            "tables": [("By pay sheet", by_sheet), ("By worker", by_worker)],
            "note": "Batch worker pay = (Eligible Birds ÷ 1,000) × the Rate per 1,000 Birds for the Final FCR (from "
                    "the FCR Worker Payment Rates chart in Farm Settings, snapshotted on each pay sheet) + any bonus "
                    "/ adjustment. Each payment is a 'Labor / Wages' cost of its batch in Farm Costs & Balance — "
                    "farm records only, never sent to the company Staff & Payroll.",
            "empty": "No batch worker pay sheets in this period."}


def fcr_report(batch_id=None, d_from=None, d_to=None):
    """Every weighed day: Alive Birds, Avg Weight, Total Live Weight, Cumulative Booster Used, FCR (automatic)."""
    rows, left = [], []
    for b in _batches(batch_id):
        for r in fdb.get_fcr_table(b["id"]):
            if r["avg_weight_g"] is None:
                continue
            if (d_from and r["date"] < d_from) or (d_to and r["date"] > d_to):
                continue
            vs = (r["fcr"] - r["bench_fcr"]) if (r["fcr"] is not None and r["bench_fcr"]) else None
            rows.append({"batch": b["batch_code"], "day": r["day"], "date": r["date"], "alive": r["alive"],
                         "w": r["avg_weight_g"], "live": r["live_kg"], "boost": r["booster_kg"], "fcr": r["fcr"],
                         "fcr2": round(r["fcr"], 2) if r["fcr"] is not None else None, "bw": r["bench_w"],
                         "bf": r["bench_fcr"], "vs": vs})
        left += [f"{b['batch_code']}: {n} {q:g} {u}" for n, u, q in fdb.booster_units_left_out(b["id"])]
    cols = [("batch", "Batch ID", "text", 10), ("day", "Day Number", "int", 7), ("date", "Date", "date", 11),
            ("alive", "Alive Birds", "int", 9), ("w", "Avg Weight (g)", "grams", 10),
            ("live", "Total Live Weight (kg)", "kg", 12), ("boost", "Cumulative Booster Used (kg)", "kg", 13),
            ("fcr", "FCR", "fcr", 7), ("fcr2", "FCR (pay chart, 2 dp)", "fcr2", 9),
            ("bw", "Guide Weight (g)", "grams", 10), ("bf", "Guide FCR", "fcr2", 8), ("vs", "vs Guide", "fcr", 8)]
    last = [r for r in rows if r["fcr"] is not None]
    return {"title": REPORTS[8], "subtitle": _filters_text(batch_id, d_from, d_to), "columns": cols, "rows": rows,
            "summary": [("Weighed days", len(rows), "int"),
                        ("Latest FCR", last[-1]["fcr"] if last else None, "fcr")],
            "note": "Total Live Weight = Avg Weight (g) ÷ 1,000 × Alive Birds (closing chick balance that date). "
                    "Cumulative Booster Used = all Booster 'used' lines up to that date (kg; g ÷ 1,000). FCR = "
                    "Cumulative Booster Used ÷ Total Live Weight. Guide = approximate broiler curve."
                    + ("  Not counted (unit not kg / g): " + "; ".join(left) if left else ""),
            "empty": "No weighed days in this period."}


BUILDERS = (batch_summary, daily_history, booster_report, ledger_report, breakdown_report, profitability,
            audit_report, worker_payments, fcr_report)


def build(index, batch_id=None, d_from=None, d_to=None, opts=None):
    import clean_report
    if index == PROFIT_INDEX:
        res = profitability(batch_id, d_from or None, d_to or None, opts)
    else:
        res = BUILDERS[index](batch_id, d_from or None, d_to or None)
    return clean_report.trim(res, "farm", REPORTS[index])


# --------------------------------------------------------------------------- #
# Excel
# --------------------------------------------------------------------------- #
def _write_sheet(ws, res):
    """The clean report layout (clean_report.write_sheet) — same look in every module."""
    import clean_report
    clean_report.write_sheet(ws, "Dinith Farm — " + res["title"], [("Showing", res.get("subtitle"))], res)


def _stamp(batch_id, d_from, d_to):
    b = fdb.get_batch(batch_id)["batch_code"] if batch_id else "All_Batches"
    return f"{b}_{d_from or 'start'}_to_{d_to or date.today().isoformat()}"


def export_excel(indexes, batch_id=None, d_from=None, d_to=None, path=None, opts=None):
    try:
        from openpyxl import Workbook
    except ImportError:
        raise fdb.ValidationError("Excel export needs the 'openpyxl' package (python -m pip install -r "
                                  "requirements.txt).")
    wb = Workbook()
    wb.remove(wb.active)
    for i in indexes:
        _write_sheet(wb.create_sheet(SHEET_NAMES[i][:31]), build(i, batch_id, d_from, d_to, opts))
    if not path:
        os.makedirs(FARM_DIR, exist_ok=True)
        name = ("Farm_Reports_All" if len(indexes) > 1 else "Farm_" + SHEET_NAMES[indexes[0]].replace(" & ", "_")
                .replace(" ", "_"))
        path = os.path.join(FARM_DIR, f"{name}_{_stamp(batch_id, d_from, d_to)}_{datetime.now():%H%M%S}.xlsx")
    wb.save(path)
    return path


# --------------------------------------------------------------------------- #
# PDF (for printing)
# --------------------------------------------------------------------------- #
def export_pdf(index, batch_id=None, d_from=None, d_to=None, path=None, opts=None):
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.lib.units import mm
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Table, TableStyle, Spacer
    except ImportError:
        raise fdb.ValidationError("Printing needs the 'reportlab' package (python -m pip install -r requirements.txt).")
    res = build(index, batch_id, d_from, d_to, opts)
    if not path:
        os.makedirs(FARM_DIR, exist_ok=True)
        path = os.path.join(FARM_DIR, f"Farm_{SHEET_NAMES[index].replace(' & ', '_').replace(' ', '_')}_"
                                      f"{_stamp(batch_id, d_from, d_to)}_{datetime.now():%H%M%S}.pdf")
    st = getSampleStyleSheet()
    green = colors.HexColor("#" + GREEN_HEX)
    page = landscape(A4)
    avail = page[0] - 20 * mm
    story = [Paragraph(f"<b>Dinith Farm — {res['title']}</b>", ParagraphStyle("t", parent=st["Title"],
                                                                                 textColor=green, fontSize=15)),
             Paragraph(res.get("subtitle", ""), st["Normal"]),
             Paragraph(f"Generated {datetime.now():%Y-%m-%d %H:%M}", st["Normal"]), Spacer(1, 4 * mm)]
    if res.get("summary"):
        story.append(Paragraph(" &nbsp;·&nbsp; ".join(f"<b>{l}:</b> {fmt(v, k)}" for l, v, k in res["summary"]),
                               st["Normal"]))
        story.append(Spacer(1, 3 * mm))

    def table(res_t, title=None):
        if title:
            story.append(Spacer(1, 4 * mm))
            story.append(Paragraph(f"<b>{title}</b>", ParagraphStyle("h", parent=st["Heading3"], textColor=green)))
        cols = res_t["columns"]
        fs = 8 if len(cols) <= 10 else 6.5 if len(cols) <= 14 else 5.5
        cell = ParagraphStyle("c", parent=st["Normal"], fontSize=fs, leading=fs + 1.5)
        head = ParagraphStyle("hd", parent=cell, textColor=colors.white, fontName="Helvetica-Bold")
        if not res_t["rows"]:
            story.append(Paragraph(f"<i>{res_t.get('empty', 'No records.')}</i>", st["Normal"]))
            return
        total_w = sum(c[3] for c in cols)
        widths = [avail * c[3] / total_w for c in cols]
        data = [[Paragraph(c[1], head) for c in cols]]
        for r in res_t["rows"]:
            data.append([Paragraph(fmt(r.get(k), r.get("_kind", "text") if kind == "auto" else kind)
                                   .replace("&", "&amp;").replace("<", "&lt;"), cell) for k, _, kind, _ in cols])
        t = Table(data, colWidths=widths, repeatRows=1)
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), green),
                               ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#BDBDBD")),
                               ("VALIGN", (0, 0), (-1, -1), "TOP"),
                               ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F1F8E9")])]))
        story.append(t)

    table(res)
    for title, sub in res.get("tables", []):
        table(sub, title)
    if res.get("note"):
        story.append(Spacer(1, 4 * mm))
        story.append(Paragraph(f"<i>{res['note']}</i>", ParagraphStyle("n", parent=st["Normal"], fontSize=8,
                                                                        textColor=colors.grey)))
    SimpleDocTemplate(path, pagesize=page, leftMargin=10 * mm, rightMargin=10 * mm, topMargin=10 * mm,
                      bottomMargin=10 * mm, title=res["title"]).build(story)
    return path


# --------------------------------------------------------------------------- #
# The Farm Batch Worker Pay Sheet (one batch) — printable PDF and .xlsx
# --------------------------------------------------------------------------- #
def pay_sheet_result(payment_id):
    p = fdb.get_pay_sheet(payment_id)
    if not p:
        raise fdb.ValidationError("That pay sheet no longer exists.")
    rows = [{"pay_no": p["pay_no"], "batch_code": p["batch_code"], "worker": ln["worker_name"]
             + (f" ({ln['emp_code']})" if ln["emp_code"] else ""), "placement_date": p["placement_date"],
             "final_sale_date": p["final_sale_date"] or "", "eligible": p["eligible_birds"],
             "final_w": p["final_avg_weight_g"], "final_alive": p.get("final_alive_birds"),
             "final_live": p.get("final_live_weight_kg"), "final_boost": p.get("final_booster_kg"),
             "final_fcr": p["final_fcr"],
             "rate": p["rate_per_1000"], "share": ln["share_pct"], "amount": ln["amount"]} for ln in p["lines"]]
    basis = "Total Birds Sold" if p["eligible_basis"] == "SOLD" else "Starting Chicks Placed"
    summary = [("Batch ID", p["batch_code"], "text"), ("Pay Date", p["pay_date"], "text"),
               ("Eligible Bird Count", f"{p['eligible_birds']:,} ({basis})", "text"),
               ("Final FCR", f"{p['final_fcr']:.2f}" + (" (override)" if p["fcr_overridden"] else ""), "text"),
               ("Automatic FCR (final day)", (f"Day {p['final_day']} · {fmt(p['table_fcr'], 'fcr')}"
                                              + (f" = {p['final_booster_kg']:,.3f} kg booster ÷ "
                                                 f"{p['final_live_weight_kg']:,.2f} kg live"
                                                 if p.get("final_live_weight_kg") else "")
                                              if p["table_fcr"] is not None else "—"), "text"),
               ("Feed kg ÷ Live kg sold (reference)", fmt(p["reference_fcr"], "fcr") or "—", "text"),
               ("Rate per 1,000 Birds (Rs.)", p["rate_per_1000"], "money"),
               ("Base payout (Rs.)", p["base_amount"], "money")]
    if p["adjustment"]:
        summary.append((f"Bonus / adjustment — {p['adjustment_notes']}", p["adjustment"], "money"))
    summary.append(("TOTAL PAYABLE (Rs.)", p["total_amount"], "money"))
    note = (f"Rate rule: {p['rate_rule']} (rate snapshotted on {p['created_at'][:10]}; later chart edits never "
            f"change this sheet). Total = ({p['eligible_birds']:,} ÷ 1,000) × Rs. {p['rate_per_1000']:,.2f}"
            + (f" + Rs. {p['adjustment']:,.2f}" if p["adjustment"] else "") + ". Posted to Farm Costs & Balance as "
            "'Labor / Wages' of the batch. Farm records only — not company payroll.")
    if p["fcr_overridden"]:
        note += f" Final FCR override reason: {p['override_reason']}."
    return {"title": f"Farm Batch Worker Pay Sheet {p['pay_no']}",
            "subtitle": f"{p['batch_code']} · placed {p['placement_date']} · final sale {p['final_sale_date'] or '—'}",
            "columns": PAY_COLUMNS[1:], "rows": rows, "summary": summary, "note": note, "empty": "No workers."}, p


def export_pay_sheet_excel(payment_id, path=None):
    from openpyxl import Workbook
    res, p = pay_sheet_result(payment_id)
    wb = Workbook()
    _write_sheet(wb.active, res)
    wb.active.title = p["pay_no"]
    if not path:
        os.makedirs(os.path.join(FARM_DIR, "Worker Pay Sheets"), exist_ok=True)
        path = os.path.join(FARM_DIR, "Worker Pay Sheets", f"{p['pay_no']}_{p['batch_code']}.xlsx")
    wb.save(path)
    return path


def export_pay_sheet_pdf(payment_id, path=None):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Table, TableStyle, Spacer
    res, p = pay_sheet_result(payment_id)
    if not path:
        os.makedirs(os.path.join(FARM_DIR, "Worker Pay Sheets"), exist_ok=True)
        path = os.path.join(FARM_DIR, "Worker Pay Sheets", f"{p['pay_no']}_{p['batch_code']}.pdf")
    st = getSampleStyleSheet()
    green = colors.HexColor("#" + GREEN_HEX)
    cell = ParagraphStyle("c", parent=st["Normal"], fontSize=9, leading=11)
    story = [Paragraph("<b>Dinith Farm — Farm Batch Worker Pay Sheet</b>",
                       ParagraphStyle("t", parent=st["Title"], textColor=green, fontSize=16)),
             Paragraph(f"<b>{p['pay_no']}</b> · {res['subtitle']} · printed {datetime.now():%Y-%m-%d %H:%M}",
                       st["Normal"]), Spacer(1, 5 * mm)]
    head = [["Batch ID", p["batch_code"], "Placement Date", p["placement_date"]],
            ["Final Sale Date", p["final_sale_date"] or "—", "Eligible Bird Count",
             f"{p['eligible_birds']:,} ({'birds sold' if p['eligible_basis'] == 'SOLD' else 'chicks placed'})"],
            ["Final Avg Weight", fmt(p["final_avg_weight_g"], "grams") or "—", "Alive Birds (final FCR day)",
             f"{p['final_alive_birds']:,}" if p.get("final_alive_birds") is not None else "—"],
            ["Total Live Weight", f"{p['final_live_weight_kg']:,.2f} kg" if p.get("final_live_weight_kg") else "—",
             "Cumulative Booster Used",
             f"{p['final_booster_kg']:,.3f} kg" if p.get("final_booster_kg") is not None else
             ((fmt(p["final_cum_food_g"], "grams") + " food per bird") if p["final_cum_food_g"] else "—")],
            ["Final FCR", f"{p['final_fcr']:.2f}" + (" (override)" if p["fcr_overridden"] else ""),
             "Rate per 1,000 Birds", f"Rs. {p['rate_per_1000']:,.2f}"]]
    t = Table(head, colWidths=[38 * mm, 52 * mm, 42 * mm, 58 * mm])
    t.setStyle(TableStyle([("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"), ("FONTNAME", (2, 0), (2, -1),
                           "Helvetica-Bold"), ("FONTSIZE", (0, 0), (-1, -1), 9),
                           ("BOX", (0, 0), (-1, -1), 0.5, colors.grey), ("INNERGRID", (0, 0), (-1, -1), 0.25,
                                                                         colors.HexColor("#DDDDDD")),
                           ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F1F8E9"))]))
    story += [t, Spacer(1, 5 * mm)]
    data = [["Worker Name", "Share %", "Total Payable Amount (Rs.)"]]
    for ln in p["lines"]:
        data.append([Paragraph(ln["worker_name"] + (f" ({ln['emp_code']})" if ln["emp_code"] else ""), cell),
                     f"{ln['share_pct']:g}%", f"{ln['amount']:,.2f}"])
    calc = [["Base payout", f"({p['eligible_birds']:,} ÷ 1,000) × Rs. {p['rate_per_1000']:,.2f}",
             f"{p['base_amount']:,.2f}"]]
    if p["adjustment"]:
        calc.append(["Bonus / adjustment", Paragraph(p["adjustment_notes"], cell), f"{p['adjustment']:,.2f}"])
    calc.append(["TOTAL PAYABLE", "", f"{p['total_amount']:,.2f}"])
    t = Table(data + calc, colWidths=[80 * mm, 60 * mm, 50 * mm])
    n = len(data)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), green), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                           ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
                           ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#BDBDBD")),
                           ("LINEABOVE", (0, n), (-1, n), 1, colors.black),
                           ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"), ("FONTSIZE", (0, -1), (-1, -1), 11),
                           ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#E8F5E9"))]))
    story += [t, Spacer(1, 4 * mm),
              Paragraph(f"<i>{res['note']}</i>", ParagraphStyle("n", parent=st["Normal"], fontSize=8,
                                                                textColor=colors.grey)),
              Spacer(1, 16 * mm),
              Table([["......................................", "......................................"],
                     ["Prepared by (Farm)", "Worker signature"]], colWidths=[95 * mm, 95 * mm],
                    style=[("ALIGN", (0, 0), (-1, -1), "CENTER"), ("FONTSIZE", (0, 0), (-1, -1), 8)])]
    SimpleDocTemplate(path, pagesize=A4, leftMargin=12 * mm, rightMargin=12 * mm, topMargin=12 * mm,
                      bottomMargin=12 * mm, title=f"Pay Sheet {p['pay_no']}").build(story)
    return path
