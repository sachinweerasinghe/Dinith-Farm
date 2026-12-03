"""Live module — Pork Processing reports (screen + .xlsx). Reads only the live_pork_* tables (through live_pork).

Same result layout as live_reports: {title, subtitle, columns:[(key, header, kind, width)], rows, summary, note}.
Files go to Reports\\Live\\ (Live-only — not part of the company Reports Center or Month-End).
"""
import live_pork as lp
import live_reports as lrep

REPORTS = ("Animal Intake & Primary Allocation Log", "Live Primary & Cut Stock Balances",
           "Pork Cutting Batch & Variance Report", "Pork Sales & Profit", "Pork Stock Movements")
SHEETS = ("Intake & Allocation", "Stock Balances", "Cutting & Variance", "Sales & Profit", "Stock Movements")
STAGES = {"All": None, "Primary (Leg / Shoulder / Loin / Head)": "PRIMARY", "Cuts (P/C/L / Nukal / Fat)": "CUT"}


def fmt(v, kind):
    return lrep.fmt(v, kind)


def _sub(d_from, d_to, extra=()):
    s = f"{d_from or 'start'} → {d_to or 'today'}"
    return " · ".join([s] + [x for x in extra if x])


def _total(cols, rows, label_key, sum_keys):
    t = {k: None for k, *_ in cols}
    t[label_key] = "TOTAL"
    for k in sum_keys:
        t[k] = round(sum((r.get(k) or 0) for r in rows), 3)
    t["_total"] = True
    return t


# 1 ------------------------------------------------------------------------- #
def intake_log(d_from=None, d_to=None, supplier=None, stage=None):
    rows = lp.get_intakes(d_from, d_to, supplier)
    cols = [("intake_no", "Intake Run ID", "text", 105), ("intake_date", "Date", "date", 90),
            ("supplier_name", "Live Supplier", "text", 140), ("farm_name", "Source Farm", "text", 120),
            ("animals", "Animals", "int", 65), ("live_kg", "Live Weight (kg)", "kg3", 100),
            ("rate", "Rate (Rs./kg)", "money", 90), ("purchase_cost", "Purchase Cost (Rs.)", "money", 120),
            ("direct_costs", "Direct Intake Costs (Rs.)", "money", 120), ("removal_pct", "Removal %", "pct", 75),
            ("removed_kg", "Removed (kg)", "kg3", 90), ("meat_kg", "Primary Meat (kg)", "kg3", 100),
            ("base_cpk_purchase", "Base Cost / kg (purchase only)", "money", 120),
            ("base_cpk", "Base Meat Cost / kg (stock)", "money", 120),
            ("leg_kg", "Leg kg", "kg3", 80), ("loin_kg", "Loin kg", "kg3", 80),
            ("shoulder_kg", "Shoulder kg", "kg3", 85),
            ("allocated3_kg", "Allocated (Leg + Loin + Shoulder) kg", "kg3", 120),
            ("remaining_txt", "Remaining / Unallocated kg", "text", 110), ("head_kg", "Head Amount kg", "kg3", 95),
            ("head_diff_txt", "Head Difference kg", "text", 100), ("head_status", "Head Difference Status", "text", 330),
            ("base_cpk2", "Base Meat Cost (Rs./kg)", "money", 115),
            ("alloc_cpk", "Primary Part Allocation Cost (Rs./kg)", "money", 135),
            ("alloc_diff_txt", "Cost Difference (Rs./kg)", "text", 120)]
    out = [dict(r) for r in rows]
    for r in out:
        r["farm_name"] = r["farm_name"] or "—"
        x = lp.calc_from_row(r)               # older intakes: derived the same way (no stored columns)
        r["allocated3_kg"], r["remaining_kg"], r["head_diff_kg"] = x["allocated_kg"], x["remaining_kg"], \
            x["head_diff_kg"]
        r["remaining_txt"], r["head_diff_txt"] = lp.sgn(x["remaining_kg"]), lp.sgn(x["head_diff_kg"])
        r["head_status"] = x["head_status"]
        r["base_cpk2"], r["alloc_cpk"], r["alloc_diff"] = r["base_cpk"], x["alloc_cpk"], x["alloc_diff"]
        r["alloc_diff_txt"] = lp.sgn_rs(x["alloc_diff"])
    sums = ("animals", "live_kg", "purchase_cost", "direct_costs", "removed_kg", "meat_kg", "leg_kg", "shoulder_kg",
            "loin_kg", "allocated3_kg", "head_kg")
    if out:
        t = _total(cols, out, "intake_no", sums)
        t["remaining_txt"] = lp.sgn(sum(x["remaining_kg"] for x in out if not x.get("_total")))
        t["head_diff_txt"] = lp.sgn(sum(x["head_diff_kg"] for x in out if not x.get("_total")))
        out.append(t)
    body = rows
    live = sum(r["live_kg"] for r in body)
    meat = sum(r["meat_kg"] for r in body)
    cost = sum(r["total_cost"] for r in body)
    return {"title": REPORTS[0], "subtitle": _sub(d_from, d_to, [supplier and f"supplier {supplier}"]),
            "columns": cols, "rows": out,
            "summary": [("Intakes", len(body), "int"), ("Live weight (kg)", live, "kg3"),
                        ("Primary meat (kg)", meat, "kg3"),
                        ("Total intake cost (Rs.)", cost, "money"),
                        ("Average base cost / kg (Rs.)", cost / meat if meat else None, "money")],
            "note": "Primary Meat = Live Weight − removal % (saved per intake). Base cost / kg = (purchase + direct "
                    "intake costs) ÷ primary meat kg; Leg, Loin, Shoulder and Head enter stock at that cost. "
                    "Remaining / Unallocated = Primary Meat − (Leg + Loin + Shoulder); Head Difference = Remaining − "
                    "Head Amount (weights are saved exactly as entered). Primary Part Allocation Cost = Total Cost "
                    "÷ (Leg + Loin + Shoulder) kg; Cost Difference = that − Base Meat Cost (shown for comparison — "
                    "stock is valued at the Base Meat Cost).",
            "row_tag": lambda r: "total" if r.get("_total") else
            (None if abs(r.get("head_diff_kg") or 0) <= lp.HEAD_TOL else "warn")}


# 2 ------------------------------------------------------------------------- #
def stock_balances(d_from=None, d_to=None, supplier=None, stage=None):
    st = lp.get_stock()
    if stage:
        st = [r for r in st if r["stage"] == stage]
    cols = [("item", "Item", "text", 110), ("stage_text", "Stage", "text", 90), ("kg", "On Hand (kg)", "kg3", 100),
            ("avg_cost", "Stock Cost / kg (Rs.)", "money", 120), ("sell_price", "Selling Price / kg (Rs.)", "money", 130),
            ("margin_pk", "Margin / kg (Rs.)", "money", 110), ("value", "Stock Value at Cost (Rs.)", "money", 140),
            ("sell_value", "Value at Selling Price (Rs.)", "money", 150)]
    out = []
    for r in st:
        x = dict(r)
        x["stage_text"] = "Primary" if r["stage"] == "PRIMARY" else "Cut"
        x["avg_cost"] = r["avg_cost"] if r["kg"] > lp.KG_EPS else None
        out.append(x)
    if out:
        out.append(_total(cols, out, "item", ("kg", "value", "sell_value")))
    prices = {r["item"]: r["sell_price"] for r in lp.get_stock()}
    warn = lp.price_order_warnings(prices)
    return {"title": REPORTS[1], "subtitle": "Balances now" + (f" · {stage.title()} only" if stage else ""),
            "columns": cols, "rows": out,
            "summary": [("Stock value at cost (Rs.)", sum(r["value"] for r in st), "money"),
                        ("On hand (kg)", sum(r["kg"] for r in st), "kg3")],
            "note": "Stock cost is the weighted average of every stock-in (intake, cutting output, opening stock). "
                    "Selling prices are separate and can be changed any time. Suggested price order: Head < Loin < "
                    "Shoulder < Leg." + ("  ⚠ Price order: " + "; ".join(warn) if warn else "")}


# 3 ------------------------------------------------------------------------- #
def cutting_report(d_from=None, d_to=None, supplier=None, stage=None):
    rows = lp.get_cuttings(d_from, d_to)
    cols = [("cut_no", "Cutting Batch", "text", 105), ("cut_date", "Date", "date", 90),
            ("source_item", "Source Part", "text", 85), ("gross_kg", "Gross Issued (kg)", "kg3", 100),
            ("source_cpk", "Source Cost / kg", "money", 100), ("source_cost", "Source Cost (Rs.)", "money", 115),
            ("water_pct", "Water-Loss %", "pct", 80), ("water_kg", "Expected Water Loss (kg)", "kg3", 110),
            ("outputs_kg", "Total Outputs (kg)", "kg3", 100), ("diff_kg", "Total Difference (kg)", "kg3", 100),
            ("unexplained_kg", "Unexplained Variance (kg)", "kg3", 115),
            ("variance_note", "Operator Note", "text", 200),
            ("pcl_kg", "P/C/L kg", "kg3", 80), ("nukal_kg", "Nukal kg", "kg3", 80), ("fat_kg", "Fat kg", "kg3", 75),
            ("return_kg", "Return Mass kg (waste)", "kg3", 100), ("pf_kg", "P/F kg (waste)", "kg3", 85),
            ("nukal_credit", "Nukal Credit (Rs.)", "money", 100), ("fat_credit", "Fat Credit (Rs.)", "money", 100),
            ("cut_expenses", "Cutting Expenses (Rs.)", "money", 110),
            ("base_pcl_cpk", "Base P/C/L Cost / kg", "money", 110), ("pcl_cpk", "Net P/C/L Cost / kg", "money", 110),
            ("pcl_sell", "P/C/L Selling Price / kg", "money", 110), ("pcl_profit", "P/C/L Net Profit (Rs.)", "money", 120)]
    out = [dict(r) for r in rows]
    if out:
        out.append(_total(cols, out, "cut_no", ("gross_kg", "source_cost", "water_kg", "outputs_kg", "diff_kg",
                                                "unexplained_kg", "pcl_kg", "nukal_kg", "fat_kg", "return_kg",
                                                "pf_kg", "nukal_credit", "fat_credit", "cut_expenses",
                                                "pcl_profit")))
    flagged = [r for r in rows if r["variance_flag"]]
    g = sum(r["gross_kg"] for r in rows)
    res = {"title": REPORTS[2], "subtitle": _sub(d_from, d_to), "columns": cols, "rows": out,
           "summary": [("Cutting batches", len(rows), "int"), ("Gross issued (kg)", g, "kg3"),
                       ("P/C/L produced (kg)", sum(r["pcl_kg"] for r in rows), "kg3"),
                       ("Waste — Return Mass + P/F (kg)", sum(r["waste_kg"] for r in rows), "kg3"),
                       ("Unexplained variance (kg)", sum(r["unexplained_kg"] for r in rows), "kg3"),
                       ("Batches flagged for review", len(flagged), "int"),
                       ("Expected P/C/L profit (Rs.)", sum(r["pcl_profit"] or 0 for r in rows), "money")],
           "note": "Unexplained Variance = (Gross − Total Outputs) − Gross × Water-Loss % (the % saved on each batch). "
                   "Net P/C/L Cost / kg = (Source Cost + Cutting Expenses − Nukal Credit − Fat Credit) ÷ P/C/L kg; "
                   "Return Mass and P/F are waste and get no credit.",
           "row_tag": lambda r: "total" if r.get("_total") else ("warn" if r.get("variance_flag") else None)}
    return res


# 4 ------------------------------------------------------------------------- #
def sales_report(d_from=None, d_to=None, supplier=None, stage=None):
    rows = lp.get_sales(d_from, d_to, stage)
    cols = [("sale_no", "Sale ID", "text", 105), ("sale_date", "Date", "date", 90), ("item", "Item", "text", 85),
            ("stage_text", "Stage", "text", 70), ("buyer", "Buyer", "text", 150), ("kg", "kg Sold", "kg3", 85),
            ("price", "Selling Price / kg", "money", 110), ("revenue", "Revenue (Rs.)", "money", 115),
            ("cost_pk", "Cost / kg at Sale", "money", 110), ("cost", "Cost (Rs.)", "money", 110),
            ("profit", "Profit (Rs.)", "money", 110)]
    out = []
    for r in rows:
        x = dict(r)
        x["stage_text"] = "Primary" if r["stage"] == "PRIMARY" else "Cut"
        out.append(x)
    if out:
        out.append(_total(cols, out, "sale_no", ("kg", "revenue", "cost", "profit")))
    rev = sum(r["revenue"] for r in rows)
    pro = sum(r["profit"] for r in rows)
    return {"title": REPORTS[3], "subtitle": _sub(d_from, d_to, [stage and stage.title()]), "columns": cols,
            "rows": out,
            "summary": [("Sales", len(rows), "int"), ("kg sold", sum(r["kg"] for r in rows), "kg3"),
                        ("Revenue (Rs.)", rev, "money"), ("Profit (Rs.)", pro, "money"),
                        ("Margin %", pro / rev * 100 if rev else None, "pct")],
            "note": "Profit = (Selling Price − the item's stock cost / kg saved at the moment of sale) × kg.",
            "row_tag": lambda r: "total" if r.get("_total") else ("loss" if (r.get("profit") or 0) < 0 else None)}


# 5 ------------------------------------------------------------------------- #
KIND_TEXT = {"INTAKE": "Intake", "ISSUE": "Issued to cutting", "CUT_OUT": "Cutting output", "SALE": "Sale",
             "ADJUST": "Opening / adjustment"}


def moves_report(d_from=None, d_to=None, supplier=None, stage=None):
    rows = lp.get_moves(None, d_from, d_to)
    if stage:
        keep = lp.PRIMARY if stage == "PRIMARY" else lp.CUTS
        rows = [r for r in rows if r["item"] in keep]
    cols = [("move_date", "Date", "date", 90), ("ref_no", "Record", "text", 105), ("item", "Item", "text", 85),
            ("kind_text", "Movement", "text", 130), ("kg_in", "In (kg)", "kg3", 85), ("kg_out", "Out (kg)", "kg3", 85),
            ("unit_cost", "Cost / kg (Rs.)", "money", 100), ("kg_after", "Balance (kg)", "kg3", 95),
            ("cost_after", "Avg Cost after (Rs./kg)", "money", 120)]
    out = []
    for r in rows:
        x = dict(r)
        x["kind_text"] = KIND_TEXT.get(r["kind"], r["kind"])
        x["kg_in"] = r["kg_in"] or None
        x["kg_out"] = r["kg_out"] or None
        out.append(x)
    return {"title": REPORTS[4], "subtitle": _sub(d_from, d_to, [stage and stage.title()]), "columns": cols,
            "rows": out, "summary": [("Movements", len(out), "int")],
            "note": "Every stock-in / stock-out with the balance and weighted-average cost after it."}


BUILDERS = (intake_log, stock_balances, cutting_report, sales_report, moves_report)


def build(name, d_from=None, d_to=None, supplier=None, stage=None):
    return BUILDERS[REPORTS.index(name)](d_from, d_to, supplier, stage)


def export(names, d_from=None, d_to=None, supplier=None, stage=None, path=None):
    sheets = [(SHEETS[REPORTS.index(n)], build(n, d_from, d_to, supplier, stage)) for n in names]
    return lrep.export_excel(sheets, "Pork_Reports" if len(names) > 1 else SHEETS[REPORTS.index(names[0])]
                             .replace(" ", "_").replace("&", "and"), path)
