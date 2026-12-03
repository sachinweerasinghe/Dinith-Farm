"""Live module reports — run history, single-run calculation summary, Supplier Quality & Yield Report,
with Excel (.xlsx) and PDF / print export. Reads only the live_* tables (through live_db).
Files go to Reports\\Live\\ — not part of the company Reports Center or Month-End.

A report result: {title, subtitle, columns:[(key, header, kind, width)], rows, summary:[(label, value, kind)], note,
                  tables:[(title, result)], row_tag}
kinds: text · date · int · kg · money · pct · signed_kg · signed_pct
"""
import os
from datetime import date, datetime

import live_db as ldb
from app_paths import REPORT_DIR

LIVE_DIR = os.path.join(REPORT_DIR, "Live")
COLOUR = "D84315"


def fmt(v, kind):
    if v is None or v == "":
        return ""
    if kind == "money":
        return f"{v:,.2f}"
    if kind == "int":
        return f"{int(round(v)):,}"
    if kind == "kg":
        return f"{v:,.3f}".rstrip("0").rstrip(".") if abs(v - round(v, 3)) < 1e-9 else f"{v:,.3f}"
    if kind == "pct":
        return f"{v:,.2f}%"
    if kind == "signed_kg":
        return f"{v:+,.1f}"
    if kind == "kg3":
        return f"{v:,.3f}"
    if kind == "signed_pct":
        return f"{v:+,.2f}%"
    return str(v)


def kg(v, d=1):
    return "" if v is None else f"{v:,.{d}f}"


def rs(v):
    return "" if v is None else f"Rs. {v:,.2f}"


def pc(v):
    return "" if v is None else f"{v * 100:g}%"


# --------------------------------------------------------------------------- #
# Single-run calculation summary
# --------------------------------------------------------------------------- #
def run_breakdown(run):
    """Step-by-step breakdown of one saved run (from its own saved inputs)."""
    c = run["calc"]
    ledger = run["rounding_mode"] == "LEDGER"
    used_hdr = "As used (Match Ledger)" if ledger else "As used (Full Precision)"
    rows = []

    def add(section, step, exact="", used="", note="", tag=None):
        rows.append({"section": section, "step": step, "exact": exact, "used": used, "note": note, "_tag": tag})

    add("Run", "Run ID / Date", run["run_no"], run["run_date"])
    add("Run", "Animal Type", ldb.ANIMAL_TEXT[run["animal"]], "")
    add("Run", "Live Supplier", run["supplier_name"] + ("" if run["supplier_id"] else "  (one-off)"),
        run["reference"], "Reference / batch note" if run["reference"] else "")
    add("Run", "Number of Animals", f"{run['animals']:,}", "")
    add("Run", "Total Live Weight (kg)", kg(run["live_kg"], 2), "", f"avg {run['live_kg'] / run['animals']:,.3f} kg "
                                                                     "per animal")
    add("Run", "Live Buying Rate (Rs./kg)", rs(run["rate"]), "")
    add("Run", "Live Purchase Cost", rs(c["purchase_cost"]), "", "Total Live Weight × Live Buying Rate")
    add("Run", "Rounding mode", ldb.MODES[run["rounding_mode"]], "")
    tables = []
    if run["animal"] == "CHICKEN":
        add("Settings", "ON / S/L Ice Weightage", f"{pc(run['on_ice'])} / {pc(run['sl_ice'])}", "",
            "saved with this run")
        add("Settings", "ON / S/L Expected Yield", f"{pc(run['on_yield'])} / {pc(run['sl_yield'])}", "")
        add("Settings", "Include Li/Gi & By-Products in Gross (ON and S/L)", "Yes" if run["include_bp"] else "No", "")
        # ON
        add("ON (Skin On)", "Sum of ON row weights", kg(c["on_rows_kg"]), "")
        bp = (f"Liver {kg(c['liver_kg'])} + Gizzard {kg(c['gizzard_kg'])} + Li/Gi {kg(c['ligi_kg'])} = "
              f"{kg(c['bp_kg'])} kg")
        add("ON (Skin On)", "By-products (Li / Gi)", kg(c["bp_kg"]), kg(c["bp_included_kg"]),
            bp + ("  → INCLUDED" if c["include_bp"] else "  → not included"))
        add("ON (Skin On)", "ON Gross Weight", kg(c["on_gross"]), "", "ON rows + included by-products")
        add("ON (Skin On)", f"ON Ice Deduction ({pc(run['on_ice'])})", kg(c["on_ice_kg"], 3), "")
        add("ON (Skin On)", "ON Net Output", kg(c["on_net_exact"], 3), kg(c["on_net"], 3 if not ledger else 0),
            f"{kg(c['on_gross'])} − {pc(run['on_ice'])} → whole kg (book)" if ledger else "", "bold")
        add("S/L (Skinless)", "Sum of S/L row weights", kg(c.get("sl_rows_kg", c["sl_gross"])), "")
        if c.get("sl_bp_kg"):
            add("S/L (Skinless)", "By-products (Li / Gi)", kg(c["sl_bp_kg"]), kg(c["sl_bp_included_kg"]),
                f"Liver {kg(c['sl_liver_kg'])} + Gizzard {kg(c['sl_gizzard_kg'])} + Li/Gi {kg(c['sl_ligi_kg'])} = "
                f"{kg(c['sl_bp_kg'])} kg" + ("  → INCLUDED" if c["include_bp"] else "  → not included"))
        add("S/L (Skinless)", "S/L Gross Weight", kg(c["sl_gross"]), "", "S/L rows + included by-products"
            if c.get("sl_bp_kg") else "")
        add("S/L (Skinless)", f"S/L Ice Deduction ({pc(run['sl_ice'])})", kg(c["sl_ice_kg"], 3), "")
        add("S/L (Skinless)", "S/L Net Output", kg(c["sl_net_exact"], 3), kg(c["sl_net"], 3 if not ledger else 0),
            f"{kg(c['sl_gross'])} − {pc(run['sl_ice'])} → whole kg (book)" if ledger else "", "bold")
        add("Yield", f"Live Weight Allocated to ON (ON net ÷ {pc(run['on_yield'])})", kg(c["on_alloc_exact"], 3),
            kg(c["on_alloc"], 3 if not ledger else 1),
            f"{kg(c['on_net'], 0 if ledger else 3)} × 100 ÷ {run['on_yield'] * 100:g}")
        add("Yield", "Live Weight Allocated to S/L (total live − ON allocation)", "", kg(c["sl_alloc"], 3 if not
                                                                                          ledger else 1),
            "NEGATIVE — check the weights" if c["sl_alloc"] < 0 else
            f"{run['live_kg']:,.1f} − {kg(c['on_alloc'], 1 if ledger else 3)}", "loss" if c["sl_alloc"] < 0 else None)
        add("Yield", "Implied ON Expected Output (ON allocation × ON yield)", "", kg(c["on_expected"], 3),
            f"difference from actual ON net: {c['on_diff']:+,.3f} kg")
        add("Yield", f"Expected S/L Output (S/L allocation × {pc(run['sl_yield'])})", kg(c["sl_expected"], 3),
            kg(c["sl_expected"], 1), f"{kg(c['sl_alloc'], 1)} × {run['sl_yield'] * 100:g} ÷ 100", "bold")
        sd = c.get("sl_difference", c["sl_expected"] - c["sl_net"])
        add("Yield", "S/L Difference (expected S/L − S/L net)", f"{sd:,.3f} kg", f"{sd:,.1f} kg",
            f"{kg(c['sl_expected'], 1)} − {kg(c['sl_net'], 0 if ledger else 3)}"
            + ("  (S/L short of expected)" if sd > 0 else "  (S/L above expected)" if sd < 0 else ""),
            "loss" if sd > 0 else "good")
        add("Yield", "Dressing yield (total net ÷ live)", "", f"{c['dressing_pct']:.2f}%",
            f"net output {kg(c['net_output'])} kg")
        # costs
        add("Costs", "Live Purchase Cost", rs(c["purchase_cost"]), "")
        add("Costs", "Transport / Waste / Other", f"{rs(run['transport'])} / {rs(run['waste'])} / {rs(run['other'])}",
            "")
        for w in run.get("labor_rows") or []:
            add("Costs", f"  Labor: {w['emp_code']} {w['employee_name']}", rs(w["wage"]), "", "daily wage for this run")
        add("Costs", "Total Processing Labor Cost", rs(c.get("labor", 0)), "",
            f"{len(run.get('labor_rows') or [])} worker(s) — also paid through Staff & Payroll")
        add("Costs", "Ancillary Costs (transport + waste + labor + other)", rs(c["ancillary"]), rs(c["ancillary"]))
        add("Costs", "Total Run Cost", rs(c["total_cost"]), "", "", "bold")
        add("Costs", "Ancillary Cost per Bird", rs(c["anc_per_bird"]), "",
            "(transport + waste + labor + other) ÷ animals")
        add("Costs", "Overall Average Cost per Bird", rs(c["avg_cost_per_bird"]), "")
        add("Costs", "ON / S/L Animal Count", f"{c['on_count']:,} / {c['sl_count']:,}", "",
            "must add up to the run's animals" + ("" if c["on_count"] + c["sl_count"] == run["animals"]
                                                  else "  ⚠ MISMATCH"),
            None if c["on_count"] + c["sl_count"] == run["animals"] else "loss")
        add("Costs", "ON Allocated Cost", rs(c["on_cost"]), "",
            f"{kg(c['on_alloc'], 3)} kg × {run['rate']:,.2f} + {c['on_count']:,} × {c['anc_per_bird']:,.2f}")
        add("Costs", "S/L Allocated Cost", rs(c["sl_cost"]), "",
            f"{kg(c['sl_alloc'], 3)} kg × {run['rate']:,.2f} + {c['sl_count']:,} × {c['anc_per_bird']:,.2f}")
        ok = abs(c["alloc_check_diff"]) < 0.005
        book = c.get("book_rounding") and abs(c["alloc_check_diff"]) < (c["on_count"] + c["sl_count"]) * 0.1 + 0.01
        add("Costs", "Check: ON + S/L Allocated = Total Run Cost", rs(c["on_cost"] + c["sl_cost"]),
            "✓ matches" if ok else ("≈ total (per-animal cost cut to 1 decimal, like the book)" if book else
                                    f"differs by {rs(c['alloc_check_diff'])}"), "", None if ok or book else "loss")
        add("Costs", "ON / S/L Cost per Bird",
            f"{rs(c['on_cost_per_bird'])} / {rs(c['sl_cost_per_bird'])}", "")
        for k, name in (("on", "ON"), ("sl", "S/L")):
            sec = f"{name} pricing"
            add(sec, "Pricing Weight (kg)", kg(c[f"{k}_net_exact"], 3), kg(c[f"{k}_price_w"], 0 if ledger else 3),
                "whole saleable kg (rounded down)" if ledger else "exact net weight")
            add(sec, "Allocated Style Cost", rs(c[f"{k}_cost"]), "")
            add(sec, "Cost Price per kg", f"{c[f'{k}_cpk_exact']:,.4f}" if c[f"{k}_cpk_exact"] is not None else "",
                (f"{c[f'{k}_cpk_display']:,}" if ledger else f"{c[f'{k}_cpk_display']:,.2f}")
                if c[f"{k}_cpk_display"] is not None else "", "displayed in whole rupees; profit uses the exact "
                                                               "price" if ledger else "")
            add(sec, "Selling Price per kg", rs(c[f"{k}_price"]) if c[f"{k}_price"] is not None else "not entered", "")
            if c[f"{k}_profit"] is not None:
                add(sec, "Profit per kg", f"{c[f'{k}_ppk']:,.4f}", "", "selling − exact cost price",
                    "loss" if c[f"{k}_ppk"] < 0 else None)
                add(sec, "Total Style Revenue", rs(c[f"{k}_revenue"]), "", "selling price × pricing weight")
                add(sec, "Total Style Profit", rs(c[f"{k}_profit"]), "", "LOSS" if c[f"{k}_profit"] < 0 else "",
                    "loss" if c[f"{k}_profit"] < 0 else "good")
        if c["profit"] is not None:
            add("Reconciliation", "Total Revenue", rs(c["revenue"]), "")
            add("Reconciliation", "Total Run Profit" + (" (total revenue − total run cost, like the book)"
                                                        if c.get("book_rounding") else " (ON profit + S/L profit)"),
                rs(c["profit"]), f"Rs. {c['profit']:,.0f}", f"{rs(c['revenue'])} − {rs(c['total_cost'])}"
                if c.get("book_rounding") else "", "loss" if c["profit"] < 0 else "good")
            add("Reconciliation", "Check: Total Revenue − Total Run Cost", rs(c["profit_check"]),
                "✓ reconciles" if abs(c["profit_check_diff"]) < 0.005 else f"difference {rs(c['profit_check_diff'])}",
                "a difference only appears when the ON / S/L counts don't add up to the run's animals",
                None if abs(c["profit_check_diff"]) < 0.005 else "loss")
        dest_cols = [("section", "Style", "text", 8), ("destination", "Destination / Buyer", "text", 24),
                     ("weight_kg", "Weight (kg)", "kg", 10), ("animals", "Animals", "int", 8),
                     ("liver_kg", "Liver (kg)", "kg", 9), ("gizzard_kg", "Gizzard (kg)", "kg", 9),
                     ("ligi_kg", "Li/Gi (kg)", "kg", 9)]
        drows = [dict(x, section="ON") for x in run["on_rows"]] + [dict(x, section="S/L") for x in run["sl_rows"]]
        for x in drows:
            for k in ("liver_kg", "gizzard_kg", "ligi_kg"):
                x[k] = x.get(k) or None
        tables.append(("Destination rows", {"columns": dest_cols, "rows": drows, "empty": "No rows."}))
    else:
        add("Settings", "Cost Allocation Method", ldb.PORK_METHODS.get(run["cost_method"], "—"), "", "", "bold")
        add("Output", "Gross output (kg)", kg(c["gross"], 3), "")
        add("Output", "Ice deduction (kg)", kg(c["ice_kg"], 3), "", "per-category Ice % (blank = none)")
        add("Output", "Net output (kg)", kg(sum(x["net_exact"] for x in c["rows"]), 3), kg(c["net_output"], 3),
            "", "bold")
        add("Output", "Dressing yield (net ÷ live)", "", f"{c['dressing_pct']:.2f}%")
        if c.get("alloc_live_total") is not None:
            add("Output", "Live weight allocated to categories", kg(c["alloc_live_total"], 3),
                f"unallocated {kg(c['unallocated_live'], 3)} kg", "net ÷ category expected yield")
        add("Costs", "Live Purchase Cost", rs(c["purchase_cost"]), "")
        add("Costs", "Transport / Waste / Other", f"{rs(run['transport'])} / {rs(run['waste'])} / {rs(run['other'])}",
            "")
        for w in run.get("labor_rows") or []:
            add("Costs", f"  Labor: {w['emp_code']} {w['employee_name']}", rs(w["wage"]), "", "daily wage for this run")
        add("Costs", "Total Processing Labor Cost", rs(c.get("labor", 0)), "",
            f"{len(run.get('labor_rows') or [])} worker(s) — also paid through Staff & Payroll")
        add("Costs", "Ancillary Costs (transport + waste + labor + other)", rs(c["ancillary"]), rs(c["ancillary"]))
        add("Costs", "Total Run Cost", rs(c["total_cost"]), "", "", "bold")
        add("Costs", "Ancillary / Average Cost per Animal", f"{rs(c['anc_per_animal'])} / "
                                                            f"{rs(c['avg_cost_per_animal'])}", "")
        add("Costs", "Average cost per saleable kg", rs(c["avg_cpk"]), "")
        if c["profit"] is not None:
            add("Result", "Total Revenue", rs(c["revenue"]), "")
            add("Result", "Total Run Profit (revenue − total run cost)", rs(c["profit"]), "", "",
                "loss" if c["profit"] < 0 else "good")
            if c.get("profit_check_diff") is not None:
                ok = abs(c["profit_check_diff"]) < 0.005
                add("Result", "Check: Σ category profits = run profit", rs(c["row_profit_sum"]),
                    "✓ reconciles" if ok else f"difference {rs(c['profit_check_diff'])}", "",
                    None if ok else "loss")
        else:
            add("Result", "Revenue / Profit", "enter a selling price on every row", "")
        pcols = [("category", "Category", "text", 14), ("destination", "Destination", "text", 16),
                 ("gross", "Gross kg", "kg", 9), ("ice", "Ice %", "text", 6), ("ice_kg", "Ice kg", "kg", 8),
                 ("net", "Net kg", "kg", 9), ("price_w", "Pricing kg", "kg", 9), ("yield", "Yield %", "text", 7),
                 ("alloc_live", "Alloc. live kg", "kg", 10), ("share", "Cost share", "pct", 8),
                 ("cost", "Allocated cost", "money", 12), ("cpk", "Cost/kg (exact)", "money", 10),
                 ("cpk_d", "Cost/kg shown", "text", 9), ("price", "Sell/kg", "money", 9),
                 ("revenue", "Revenue", "money", 12), ("profit", "Profit", "money", 12)]
        prow = []
        for x in c["rows"]:
            prow.append({"category": x["category"], "destination": x["destination"], "gross": x["gross"],
                         "ice": pc(x["ice_pct"]) if x["ice_pct"] is not None else "unset", "ice_kg": x["ice_kg"],
                         "net": x["net"], "price_w": x["price_w"],
                         "yield": pc(x["yield_pct"]) if x["yield_pct"] else "", "alloc_live": x.get("alloc_live"),
                         "share": x["share"] * 100 if x["share"] is not None else None, "cost": x["cost"],
                         "cpk": x["cpk_exact"], "cpk_d": (f"{x['cpk_display']:,}" if isinstance(x["cpk_display"], int)
                                                          else f"{x['cpk_display']:,.2f}")
                         if x["cpk_display"] is not None else "", "price": x["price"], "revenue": x["revenue"],
                         "profit": x["profit"], "_tag": "loss" if (x["profit"] or 0) < 0 else None})
        tables.append(("Category rows" + ("" if run["cost_method"] != "RUN" else " (run-level cost only — no "
                                                                                  "per-category cost)"),
                       {"columns": pcols, "rows": prow, "empty": "No rows.", "row_tag": lambda r: r.get("_tag")}))
    # processing weight difference (from this run's own net output — ice is not deducted again)
    import live_yield
    m = live_yield.from_calc(run)
    sec = "Processing Difference"
    add(sec, "Total Live Weight Received (kg)", kg(m["live"], 3), "", f"from {run['supplier_name'] or 'supplier'}")
    if run["animal"] == "CHICKEN":
        add(sec, "ON Net Output (kg)", kg(m["on"], 3), "", "after ON ice deduction (as above)")
        add(sec, "S/L Net Output (kg)", kg(m["sl"], 3), "", "after S/L ice deduction (as above)")
        add(sec, "Total Processed Output (kg)", kg(m["out"], 3), "", "ON net + S/L net", "bold")
    else:
        for cat, net in m.get("cats") or []:
            add(sec, f"  {cat} net (kg)", kg(net, 3), "", "after its ice %")
        add(sec, "Total Processed Output (kg)", kg(m["out"], 3), "", "sum of the category nets", "bold")
    add(sec, "Processing Weight Difference (kg)", kg(m["diff"], 3), "", "live received − total processed output"
        + ("  ⚠ OUTPUT IS MORE THAN LIVE WEIGHT — review this run" if m["over"] else ""),
        "loss" if m["over"] else "bold")
    add(sec, "Processing Recovery (%)", f"{m['rec']:.2f}%" if m["rec"] is not None else "", "",
        "total processed output ÷ live weight × 100")
    add(sec, "Average Processing Difference per Animal (kg)", kg(m["per_animal"], 3) if m["per_animal"] is not None
        else "", "", f"difference ÷ {run['animals']:,} animals")
    for w in c["warnings"]:
        add("Warnings", "⚠", w, "", "", "loss")
    cols = [("section", "Section", "text", 14), ("step", "Step", "text", 44), ("exact", "Exact", "text", 24),
            ("used", used_hdr, "text", 22), ("note", "Note", "text", 46)]
    summ = [("Total Run Cost", c["total_cost"], "money"), ("Net output (kg)", c["net_output"], "kg")]
    if c["profit"] is not None:
        summ += [("Revenue", c["revenue"], "money"), ("Profit", c["profit"], "money")]
    return {"title": f"Live Run {run['run_no']} — {ldb.ANIMAL_TEXT[run['animal']]} Calculation Summary",
            "subtitle": f"{run['run_date']} · {run['supplier_name']} · {ldb.MODES[run['rounding_mode']]}",
            "columns": cols, "rows": rows, "summary": summ, "tables": tables, "row_tag": lambda r: r.get("_tag"),
            "note": "Every figure is calculated from the inputs, percentages, prices and rounding mode saved with this "
                    "run — changing the Live defaults later never changes it."}


# --------------------------------------------------------------------------- #
# Run history
# --------------------------------------------------------------------------- #
def _filters(d_from, d_to, animal, supplier):
    return (f"Period: {d_from or 'start'} to {d_to or 'today'} · Animal: "
            f"{ldb.ANIMAL_TEXT.get(animal, 'All')} · Supplier: {supplier or 'All'} · Live records only")


def run_history(d_from=None, d_to=None, animal=None, supplier=None, farm=None):
    import clean_report
    return clean_report.trim(_run_history(d_from, d_to, animal, supplier, farm), "live", "history")


def supplier_report(d_from=None, d_to=None, animal=None, supplier=None):
    import clean_report
    return clean_report.trim(_supplier_report(d_from, d_to, animal, supplier), "live", "supplier")


def _run_history(d_from=None, d_to=None, animal=None, supplier=None, farm=None):
    runs = ldb.get_runs(d_from, d_to, animal, supplier, farm)
    status = {d["live_date"]: d["status"] for d in ldb.get_days(d_from, d_to)}
    rows = []
    for r in runs:
        rows.append({"id": r["id"], "run_no": r["run_no"], "date": r["run_date"],
                     "day": status.get(r["run_date"], "Before day tracking"), "animal": ldb.ANIMAL_TEXT[r["animal"]],
                     "supplier": r["supplier_name"], "ref": r["reference"], "animals": r["animals"],
                     "farm": (r.get("farm_name_snapshot") or ldb.UNSPECIFIED_FARM) if r.get("farm_id") else "",
                     "live": r["live_kg"], "rate": r["rate"], "labor": r.get("labor") or 0.0, "cost": r["total_cost"],
                     "net": r["net_output_kg"],
                     "dress": r["net_output_kg"] / r["live_kg"] * 100 if r["live_kg"] else None,
                     "var": (-r["sl_variance_kg"]) if r["sl_variance_kg"] is not None else None,
                     "revenue": r["revenue"] or None,
                     "profit": r["profit"] if r["revenue"] else None,
                     "mode": "Ledger" if r["rounding_mode"] == "LEDGER" else "Precision",
                     "method": ldb.PORK_METHODS.get(r["cost_method"] or "", "")})
    cols = [("run_no", "Run ID", "text", 15), ("date", "Date", "date", 11), ("day", "Day Status", "text", 13),
            ("animal", "Animal", "text", 8),
            ("supplier", "Live Supplier", "text", 20), ("farm", "Source Farm", "text", 16),
            ("ref", "Reference", "text", 12),
            ("animals", "Animals", "int", 8), ("live", "Live kg", "kg", 10), ("rate", "Rate Rs./kg", "money", 10),
            ("labor", "Labor (Rs.)", "money", 11), ("cost", "Total Cost (Rs.)", "money", 13),
            ("net", "Net Output kg", "kg", 11),
            ("dress", "Yield %", "pct", 8), ("var", "S/L Difference kg", "kg", 10),
            ("revenue", "Revenue (Rs.)", "money", 13), ("profit", "Profit (Rs.)", "money", 13),
            ("mode", "Rounding", "text", 9), ("method", "Pork Cost Method", "text", 18)]
    summ = [("Runs", len(rows), "int"), ("Animals", sum(r["animals"] for r in rows), "int"),
            ("Live kg", sum(r["live"] for r in rows), "kg"), ("Net output kg", sum(r["net"] for r in rows), "kg"),
            ("Processing labor", sum(r["labor"] for r in rows), "money"),
            ("Total cost", sum(r["cost"] for r in rows), "money"),
            ("Revenue", sum(r["revenue"] or 0 for r in rows), "money"),
            ("Profit", sum(r["profit"] or 0 for r in rows), "money")]
    import live_yield                    # weight-weighted (Σ live − Σ net), never an average of run percentages
    ids = {r["id"] for r in rows if r.get("id")}   # exactly the runs listed in this history
    summ += live_yield.summary_items([m for m in live_yield.runs(d_from, d_to, animal) if m["id"] in ids])
    if farm:
        import live_yield
        subtitle = _filters(d_from, d_to, animal, supplier) + f" · Farm: {live_yield.farm_label(farm)}"
    else:
        subtitle = _filters(d_from, d_to, animal, supplier)
    return {"title": "Live Run History", "subtitle": subtitle, "columns": cols,
            "rows": rows, "summary": summ, "row_tag": lambda r: "loss" if (r["profit"] or 0) < 0 else None,
            "note": "Click a run to see its full calculation summary.", "empty": "No runs in this period."}


# --------------------------------------------------------------------------- #
# Live Days (daily continuity by calendar date)
# --------------------------------------------------------------------------- #
def live_days(d_from=None, d_to=None, animal=None, supplier=None):
    """Every Live working date (Open / Closed / Closed - No Runs) with its runs, live kg, cost and profit."""
    days = ldb.get_days(d_from, d_to)
    rows = [{"date": d["live_date"], "status": d["status"], "runs": d["runs"], "live": d["live_kg"],
             "cost": d["cost"], "profit": d["profit"] if d["runs"] else None,
             "closed": (d["closed_at"] or "")[:16], "notes": d["notes"]} for d in days]
    gaps = []
    for a, b in zip(days, days[1:]):
        from datetime import date as _d
        if (_d.fromisoformat(b["live_date"]) - _d.fromisoformat(a["live_date"])).days > 1:
            gaps.append(f"{a['live_date']} → {b['live_date']}")
    cols = [("date", "Date", "date", 11), ("status", "Day Status", "text", 16), ("runs", "Runs", "int", 6),
            ("live", "Live kg", "kg", 10), ("cost", "Total Cost (Rs.)", "money", 14),
            ("profit", "Profit (Rs.)", "money", 13), ("closed", "Closed At", "text", 16), ("notes", "Notes", "text", 20)]
    summ = [("Days", len(rows), "int"), ("Closed", sum(1 for r in rows if r["status"] == "Closed"), "int"),
            ("Closed - No Runs", sum(1 for r in rows if r["status"] == "Closed - No Runs"), "int"),
            ("Open", sum(1 for r in rows if r["status"] == "Open"), "int"),
            ("Runs", sum(r["runs"] for r in rows), "int"), ("Profit", sum(r["profit"] or 0 for r in rows), "money")]
    return {"title": "Live Days (Daily Continuity)", "subtitle": _filters(d_from, d_to, None, None), "columns": cols,
            "rows": rows, "summary": summ,
            "row_tag": lambda r: "good" if r["status"] == "Open" else None,
            "note": "One row per Live working date since day tracking started (Close Live Day)."
                    + (f" Missing dates: {', '.join(gaps)}." if gaps else " No gaps — every date is accounted for."),
            "empty": "No Live days tracked in this period yet."}


# --------------------------------------------------------------------------- #
# Live Supplier Finance ledger (Excel statement)
# --------------------------------------------------------------------------- #
def supplier_ledger(supplier_id):
    """The supplier's statement in the paper-book columns, with TOTAL and a 3-line summary."""
    sup = next((s for s in ldb.supplier_balances() if s["id"] == supplier_id), None)
    if not sup:
        raise ldb.ValidationError("Choose a Live Supplier.")
    rows = [{"id": x["id"], "date": x["entry_date"], "details": x["text"], "owe": x["owe"] or None,
             "paid": x["paid"] or None, "balance": x["balance"], "run_id": x["run_id"]} for x in ldb.get_ledger(supplier_id)]
    s = ldb.ledger_summary(supplier_id)
    if rows:
        rows.append({"date": "TOTAL", "details": f"{len(rows)} entries", "owe": s["owe"], "paid": s["paid"],
                     "balance": s["balance"], "_total": True})
    cols = [("date", "Date", "date", 11), ("details", "Details (KG × Price / Payment Note)", "text", 42),
            ("owe", "(+) Amount We Owe (Rs.)", "money", 17), ("paid", "(−) Amount We Pay (Rs.)", "money", 17),
            ("balance", "Balance (Rs.)", "money", 16)]
    return {"title": f"Live Supplier Ledger — {sup['name']} ({sup['code']})",
            "subtitle": f"Statement as of {date.today().isoformat()}", "columns": cols, "rows": rows,
            "summary": [("Total Purchased / Owed (+)", s["owe"], "money"), ("Total Paid (−)", s["paid"], "money"),
                        ("Outstanding Balance Due to Supplier", s["balance"], "money")],
            "note": "Live module only — not part of the company Finance accounts. Balance = previous balance + "
                    "(+) Amount We Owe − (−) Amount We Pay, in date order.",
            "empty": "No ledger entries for this supplier yet.", "supplier": sup}


def supplier_ledger_xlsx(supplier_id, path=None):
    res = supplier_ledger(supplier_id)
    if not path:
        os.makedirs(LIVE_DIR, exist_ok=True)
        clean = "".join(ch if ch.isalnum() else "_" for ch in res["supplier"]["name"]).strip("_")
        path = os.path.join(LIVE_DIR, f"Live_Supplier_Ledger_{clean}_{datetime.now():%Y-%m-%d_%H%M%S}.xlsx")
    _require_openpyxl()
    from openpyxl import Workbook
    import clean_report
    wb = Workbook()
    ws = wb.active
    ws.title = "Supplier_Ledger"
    clean_report.write_sheet(ws, "Dinith Farm — " + res["title"],
                             [("Supplier", f"{res['supplier']['name']} ({res['supplier']['code']})"),
                              ("Statement as of", date.today().isoformat())], res)
    try:
        wb.save(path)
    except PermissionError:
        raise ldb.ValidationError(f"Can't save {os.path.basename(path)} — is it open in Excel?")
    return path


# --------------------------------------------------------------------------- #
# Supplier Quality & Yield Report
# --------------------------------------------------------------------------- #
def _supplier_report(d_from=None, d_to=None, animal=None, supplier=None):
    runs = ldb.get_runs(d_from, d_to, animal, supplier)
    groups = {}
    for r in runs:
        k = (r["supplier_name"].lower(), r["animal"])
        g = groups.setdefault(k, {"supplier": r["supplier_name"], "animal": r["animal"], "runs": 0, "animals": 0,
                                  "live": 0.0, "net": 0.0, "waste": 0.0, "var": [], "var_pct": [],
                                  "p_profit": 0.0, "p_net": 0.0, "p_animals": 0, "priced": 0})
        g["runs"] += 1
        g["animals"] += r["animals"]
        g["live"] += r["live_kg"]
        g["net"] += r["net_output_kg"]
        g["waste"] += r["waste"]
        if r["sl_variance_kg"] is not None:
            g["var"].append(r["sl_variance_kg"])
        if r["sl_variance_pct"] is not None:
            g["var_pct"].append(r["sl_variance_pct"])
        if r["revenue"]:
            g["priced"] += 1
            g["p_profit"] += r["profit"]
            g["p_net"] += r["net_output_kg"]
            g["p_animals"] += r["animals"]
    rows = []
    for g in groups.values():
        rows.append({"supplier": g["supplier"], "animal": ldb.ANIMAL_TEXT[g["animal"]], "_animal": g["animal"],
                     "runs": g["runs"], "animals": g["animals"], "live": g["live"],
                     "avg_live": g["live"] / g["animals"] if g["animals"] else None, "net": g["net"],
                     "yield": g["net"] / g["live"] * 100 if g["live"] else None,
                     "var": sum(g["var"]) / len(g["var"]) if g["var"] else None,
                     "var_pct": sum(g["var_pct"]) / len(g["var_pct"]) if g["var_pct"] else None,
                     "waste": g["waste"] / g["animals"] if g["animals"] else None,
                     "ppk": g["p_profit"] / g["p_net"] if g["p_net"] else None,
                     "ppa": g["p_profit"] / g["p_animals"] if g["p_animals"] else None,
                     "priced": g["priced"]})
    # rank within each animal type by dressing yield; the top third (at least one) are highlighted green
    for a in ldb.ANIMALS:
        grp = sorted([r for r in rows if r["_animal"] == a], key=lambda r: -(r["yield"] or 0))
        top = max(1, len(grp) // 3) if grp else 0
        for i, r in enumerate(grp, 1):
            r["rank"] = i
            r["top"] = i <= top and len(grp) > 1 or (len(grp) == 1 and (r["var"] or 0) >= 0 and r["runs"] > 0)
    rows.sort(key=lambda r: (r["_animal"], r["rank"]))
    cols = [("rank", "Rank", "int", 5), ("supplier", "Supplier Name", "text", 20), ("animal", "Animal", "text", 8),
            ("runs", "Runs", "int", 6), ("animals", "Animals", "int", 8), ("live", "Live kg Purchased", "kg", 12),
            ("avg_live", "Avg Live kg / Animal", "kg", 10), ("net", "Net Meat Output kg", "kg", 12),
            ("yield", "Meat Recovery / Dressing %", "pct", 11), ("var", "Avg S/L Variance kg", "signed_kg", 10),
            ("var_pct", "Avg S/L Variance %", "signed_pct", 10), ("waste", "Avg Waste Cost / Animal", "money", 11),
            ("ppk", "Avg Net Profit / kg", "money", 10), ("ppa", "Avg Net Profit / Animal", "money", 11)]
    return {"title": "Supplier Quality & Yield Report", "subtitle": _filters(d_from, d_to, animal, supplier),
            "columns": cols, "rows": rows,
            "summary": [("Suppliers", len(rows), "int"), ("Runs", sum(r["runs"] for r in rows), "int")],
            "row_tag": lambda r: "good" if r["top"] else ("loss" if (r["var"] or 0) < 0 else None),
            "note": "Ranked by Meat Recovery / Dressing Yield % (total net output ÷ total live weight) within each "
                    "animal type; green = top performers. S/L variance (Chicken) = actual S/L net − expected at the "
                    "run's S/L yield (positive beats the expected yield, red = average shortfall). Profit per kg / "
                    "animal uses priced runs only.", "empty": "No runs in this period."}


# --------------------------------------------------------------------------- #
# Excel / PDF
# --------------------------------------------------------------------------- #
def _write_sheet(ws, res):
    """The clean report layout (clean_report.write_sheet) — same look in every module."""
    import clean_report
    clean_report.write_sheet(ws, "Dinith Farm — " + res["title"],
                             [("Showing", res.get("subtitle")), ("Note", "Live module (not linked to company accounts)")],
                             res)


def _require_openpyxl():
    try:
        import openpyxl  # noqa: F401
    except ImportError:
        raise ldb.ValidationError("Excel export needs the 'openpyxl' package (python -m pip install -r "
                                  "requirements.txt).")


def export_excel(sheets, name, path=None):
    """sheets: [(sheet name, result)]"""
    _require_openpyxl()
    from openpyxl import Workbook
    wb = Workbook()
    wb.remove(wb.active)
    for sname, res in sheets:
        _write_sheet(wb.create_sheet(sname[:31]), res)
    if not path:
        os.makedirs(LIVE_DIR, exist_ok=True)
        path = os.path.join(LIVE_DIR, f"{name}_{datetime.now():%Y-%m-%d_%H%M%S}.xlsx")
    wb.save(path)
    return path


def run_sheet_pdf(run, path=None):
    """Run PDF — one short page like the hand-written sheet: where the meat went (per shop / destination, ON and
    S/L kg, Li/Gi, animals, totals and the ice deduction line), what was sold (cost price, selling price, revenue,
    profit) and a small summary. The full step-by-step working stays on screen and in Run Excel."""
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.units import mm
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Table, TableStyle, Spacer
    except ImportError:
        raise ldb.ValidationError("Printing needs the 'reportlab' package (python -m pip install -r requirements.txt).")
    if not path:
        os.makedirs(LIVE_DIR, exist_ok=True)
        path = os.path.join(LIVE_DIR, f"Live_{run['run_no']}_{datetime.now():%Y-%m-%d_%H%M%S}.pdf")
    c = run["calc"]
    ledger = run["rounding_mode"] == "LEDGER"
    st = getSampleStyleSheet()
    colour = colors.HexColor("#" + COLOUR)
    band = colors.HexColor("#D9E2EC")
    grid = colors.HexColor("#9E9E9E")
    page = A4
    avail = page[0] - 24 * mm
    cell = ParagraphStyle("c", parent=st["Normal"], fontSize=10, leading=12)
    cell_r = ParagraphStyle("cr", parent=cell, alignment=2)
    cell_c = ParagraphStyle("cc", parent=cell, alignment=1)
    bold = ParagraphStyle("b", parent=cell, fontName="Helvetica-Bold")
    bold_r = ParagraphStyle("br", parent=bold, alignment=2)
    bold_c = ParagraphStyle("bc", parent=bold, alignment=1)
    head = ParagraphStyle("h", parent=bold_c, textColor=colors.white)
    h3 = ParagraphStyle("h3", parent=st["Heading3"], textColor=colour, spaceBefore=8, spaceAfter=4)

    def k1(v):
        return "" if v in (None, 0) else f"{v:,.1f}"

    def esc(t):
        return str(t).replace("&", "&amp;").replace("<", "&lt;")

    animal = ldb.ANIMAL_TEXT[run["animal"]]
    story = [Paragraph(f"<b>Dinith Farm — Live Run {run['run_no']} ({animal})</b>",
                       ParagraphStyle("t", parent=st["Title"], textColor=colour, fontSize=16, spaceAfter=2)),
             Paragraph(f"{run['run_date']} &nbsp;·&nbsp; Supplier: <b>{esc(run['supplier_name'])}</b>"
                       + (f" &nbsp;·&nbsp; {esc(run['reference'])}" if run["reference"] else "")
                       + f" &nbsp;·&nbsp; {run['animals']:,} animals &nbsp;·&nbsp; {run['live_kg']:,.1f} kg live "
                         f"@ Rs. {run['rate']:,.2f}/kg", ParagraphStyle("s", parent=cell, alignment=1)),
             Spacer(1, 4 * mm)]

    base = [("GRID", (0, 0), (-1, -1), 0.5, grid), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]

    if run["animal"] == "CHICKEN":
        # ---------- where it went (one line per shop / destination) ----------
        sl_bp = bool(c.get("sl_bp_kg"))
        dest = {}
        for sec, rows in (("on", run["on_rows"]), ("sl", run["sl_rows"])):
            for x in rows:
                d = dest.setdefault((x["destination"] or "—").strip(), {"on": 0.0, "on_n": 0, "on_bp": [],
                                                                       "on_bpkg": 0.0, "sl": 0.0, "sl_n": 0,
                                                                       "sl_bp": [], "sl_bpkg": 0.0})
                d[sec] += x["weight_kg"] or 0
                d[sec + "_n"] += x["animals"] or 0
                for key, short in (("liver_kg", "Li"), ("gizzard_kg", "Gi"), ("ligi_kg", "Li/Gi")):
                    if x.get(key):
                        d[sec + "_bp"].append(f"{short} {x[key]:,.1f}")
                        d[sec + "_bpkg"] += x[key]
        hdr1 = ["Shop / Destination", "ON (Skin On)", "", "", "S/L (Skinless)", ""] + ([""] if sl_bp else [])
        hdr2 = ["", "kg", "Li / Gi", "Animals", "kg"] + (["Li / Gi"] if sl_bp else []) + ["Animals"]
        data = [[Paragraph(h, head) for h in hdr1], [Paragraph(h, head) for h in hdr2]]
        for name, d in dest.items():
            row = [Paragraph(esc(name), cell), Paragraph(k1(d["on"]), cell_r),
                   Paragraph(" · ".join(d["on_bp"]), cell_c), Paragraph(f"{d['on_n']:,}" if d["on_n"] else "", cell_r),
                   Paragraph(k1(d["sl"]), cell_r)]
            if sl_bp:
                row.append(Paragraph(" · ".join(d["sl_bp"]), cell_c))
            row.append(Paragraph(f"{d['sl_n']:,}" if d["sl_n"] else "", cell_r))
            data.append(row)
        tot = [Paragraph("TOTAL", bold), Paragraph(f"{c['on_rows_kg']:,.1f}", bold_r),
               Paragraph(f"{c['bp_kg']:,.1f}" if c["bp_kg"] else "", bold_c),
               Paragraph(f"{c['on_count']:,}", bold_r), Paragraph(f"{c['sl_rows_kg']:,.1f}", bold_r)]
        if sl_bp:
            tot.append(Paragraph(f"{c['sl_bp_kg']:,.1f}", bold_c))
        tot.append(Paragraph(f"{c['sl_count']:,}", bold_r))
        data.append(tot)
        # the ice line, as on the sheet:  (113.3 + 8.9) − 3% = 118.5      238.1 − 2% = 233.3
        on_in = (f"({c['on_rows_kg']:,.1f} + {c['bp_included_kg']:,.1f})" if c["bp_included_kg"]
                 else f"{c['on_rows_kg']:,.1f}")
        sl_in = (f"({c['sl_rows_kg']:,.1f} + {c['sl_bp_included_kg']:,.1f})" if c.get("sl_bp_included_kg")
                 else f"{c['sl_rows_kg']:,.1f}")
        net_row = [Paragraph("Net after ice", bold),
                   Paragraph(f"{on_in} − {pc(run['on_ice'])} ice = <b>{c['on_net']:,.1f} kg</b>", cell_c), "", "",
                   Paragraph(f"{sl_in} − {pc(run['sl_ice'])} ice = <b>{c['sl_net']:,.1f} kg</b>", cell_c)]
        net_row += [""] * (len(hdr1) - len(net_row))
        data.append(net_row)
        n = len(hdr1)
        sl0 = 4
        w = [0.30] + [0.13, 0.17, 0.10] + ([0.12, 0.10, 0.08] if sl_bp else [0.18, 0.12])
        last = len(data) - 1
        style = base + [("BACKGROUND", (0, 0), (-1, 1), colour), ("SPAN", (1, 0), (3, 0)), ("SPAN", (sl0, 0), (n - 1, 0)),
                        ("SPAN", (0, 0), (0, 1)), ("BACKGROUND", (0, last - 1), (-1, last), band),
                        ("SPAN", (1, last), (3, last)), ("SPAN", (sl0, last), (n - 1, last)),
                        ("LINEBEFORE", (sl0, 0), (sl0, -1), 1.5, colour), ("LINEBEFORE", (1, 0), (1, -1), 1.5, colour)]
        tb = Table(data, colWidths=[avail * x for x in w], repeatRows=2)
        tb.setStyle(TableStyle(style))
        story += [Paragraph("Where it went", h3), tb]
        if c["bp_kg"] and not c["include_bp"]:
            story.append(Paragraph("<i>Li / Gi is listed but not added to the ON weight for this run.</i>",
                                   ParagraphStyle("i", parent=cell, fontSize=8, textColor=colors.grey)))
        sd = c.get("sl_difference", c["sl_expected"] - c["sl_net"])
        g = (lambda v: f"{v:,.1f}".rstrip("0").rstrip(".")) if ledger else (lambda v: f"{v:,.3f}")
        story.append(Paragraph(f"<b>S/L Difference: {g(c['sl_expected'])} − {g(c['sl_net'])} = {g(sd)} kg</b>"
                               f" &nbsp;<font size=8 color='grey'>(expected S/L − S/L net)</font>",
                               ParagraphStyle("sld", parent=cell, fontSize=10, spaceBefore=6)))

        # ---------- what was sold ----------
        def money_cell(v, b=False):
            return Paragraph("" if v is None else f"{v:,.2f}", bold_r if b else cell_r)

        def cpk(k):
            v = c[f"{k}_cpk_display"]
            return "" if v is None else (f"{v:,}" if ledger else f"{v:,.2f}")
        sold = [[Paragraph(h, head) for h in ("Product", "Net kg", "Sold kg", "Cost price / kg", "Selling price / kg",
                                              "Revenue (Rs.)", "Profit (Rs.)")]]
        for k, name in (("on", "ON (Skin On)"), ("sl", "S/L (Skinless)")):
            priced = c[f"{k}_price"] is not None
            sold.append([Paragraph(name, cell), Paragraph(f"{c[f'{k}_net']:,.1f}", cell_r),
                         Paragraph(f"{c[f'{k}_price_w']:,.0f}" if ledger else f"{c[f'{k}_price_w']:,.1f}", cell_r),
                         Paragraph(cpk(k), cell_r),
                         Paragraph(f"{c[f'{k}_price']:,.2f}" if priced else "not priced", cell_r),
                         money_cell(c[f"{k}_revenue"]), money_cell(c[f"{k}_profit"])])
        sold.append([Paragraph("TOTAL", bold), Paragraph(f"{c['net_output']:,.1f}", bold_r),
                     Paragraph(f"{(c['on_price_w'] or 0) + (c['sl_price_w'] or 0):,.0f}" if ledger else "", bold_r),
                     "", "", money_cell(c["revenue"], True), money_cell(c["profit"], True)])
        tb = Table(sold, colWidths=[avail * x for x in (0.20, 0.11, 0.11, 0.14, 0.15, 0.15, 0.14)])
        tb.setStyle(TableStyle(base + [("BACKGROUND", (0, 0), (-1, 0), colour),
                                       ("BACKGROUND", (0, -1), (-1, -1), band)]))
        story += [Paragraph("What was sold", h3), tb]
    else:
        # pork: one line per category row
        data = [[Paragraph(h, head) for h in ("Category", "Shop / Destination", "Net kg", "Selling price / kg",
                                              "Revenue (Rs.)", "Profit (Rs.)")]]
        for x in c["rows"]:
            data.append([Paragraph(esc(x["category"]), cell), Paragraph(esc(x["destination"] or ""), cell),
                         Paragraph(f"{x['net']:,.1f}", cell_r),
                         Paragraph(f"{x['price']:,.2f}" if x["price"] is not None else "not priced", cell_r),
                         Paragraph("" if x["revenue"] is None else f"{x['revenue']:,.2f}", cell_r),
                         Paragraph("" if x["profit"] is None else f"{x['profit']:,.2f}", cell_r)])
        data.append([Paragraph("TOTAL", bold), "", Paragraph(f"{c['net_output']:,.1f}", bold_r), "",
                     Paragraph("" if c["revenue"] is None else f"{c['revenue']:,.2f}", bold_r),
                     Paragraph("" if c["profit"] is None else f"{c['profit']:,.2f}", bold_r)])
        tb = Table(data, colWidths=[avail * x for x in (0.20, 0.24, 0.12, 0.15, 0.15, 0.14)], repeatRows=1)
        tb.setStyle(TableStyle(base + [("BACKGROUND", (0, 0), (-1, 0), colour),
                                       ("BACKGROUND", (0, -1), (-1, -1), band)]))
        story += [Paragraph("Where it went & what was sold", h3), tb]

    # ---------- summary ----------
    lines = [("Animals", f"{run['animals']:,}"), ("Live weight", f"{run['live_kg']:,.1f} kg"),
             ("Net output", f"{c['net_output']:,.1f} kg"), ("Yield", f"{c['dressing_pct']:.2f}%"),
             ("Total cost", f"Rs. {c['total_cost']:,.2f}"),
             ("Revenue", "" if c["revenue"] is None else f"Rs. {c['revenue']:,.2f}"),
             ("Profit", "" if c["profit"] is None else f"Rs. {c['profit']:,.2f}"),
             ("Cost made of", f"live Rs. {c['purchase_cost']:,.0f} + transport {run['transport']:,.0f} + waste "
                              f"{run['waste']:,.0f}" + (f" + labor {c.get('labor', 0):,.0f}" if c.get("labor") else "")
                              + (f" + other {run['other']:,.0f}" if run["other"] else ""))]
    half = (len(lines) + 1) // 2
    sdata = []
    for i in range(half):
        row = []
        for j in (i, i + half):
            if j < len(lines):
                row += [Paragraph(lines[j][0], bold), Paragraph(lines[j][1], cell_r if j != len(lines) - 1 else cell)]
            else:
                row += ["", ""]
        sdata.append(row)
    tb = Table(sdata, colWidths=[avail * x for x in (0.16, 0.26, 0.16, 0.42)])
    tb.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.8, grid), ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F5F7FA")),
                            ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                            ("LINEBEFORE", (2, 0), (2, -1), 0.5, grid), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    story += [Paragraph("Summary", h3), tb]
    if c["profit"] is not None and c["profit"] < 0:
        story.append(Paragraph("<font color='#C62828'><b>This run made a loss.</b></font>", cell))
    for wmsg in c["warnings"]:
        story.append(Paragraph(f"<font color='#C62828'>⚠ {esc(wmsg)}</font>", cell))
    story.append(Spacer(1, 5 * mm))
    story.append(Paragraph(f"<i>Generated {datetime.now():%Y-%m-%d %H:%M} · Live module (not part of company "
                           "accounts). The full step-by-step calculation is in Run Excel.</i>",
                           ParagraphStyle("n", parent=cell, fontSize=8, textColor=colors.grey)))
    SimpleDocTemplate(path, pagesize=page, leftMargin=12 * mm, rightMargin=12 * mm, topMargin=12 * mm,
                      bottomMargin=12 * mm, title=f"Live Run {run['run_no']}").build(story)
    return path


def export_pdf(res, name, path=None):
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.lib.units import mm
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Table, TableStyle, Spacer
    except ImportError:
        raise ldb.ValidationError("Printing needs the 'reportlab' package (python -m pip install -r requirements.txt).")
    if not path:
        os.makedirs(LIVE_DIR, exist_ok=True)
        path = os.path.join(LIVE_DIR, f"{name}_{datetime.now():%Y-%m-%d_%H%M%S}.pdf")
    st = getSampleStyleSheet()
    colour = colors.HexColor("#" + COLOUR)
    page = landscape(A4)
    avail = page[0] - 20 * mm
    story = [Paragraph(f"<b>Dinith Farm — {res['title']}</b>", ParagraphStyle("t", parent=st["Title"],
                                                                                 textColor=colour, fontSize=15)),
             Paragraph(res.get("subtitle", ""), st["Normal"]),
             Paragraph(f"Generated {datetime.now():%Y-%m-%d %H:%M}", st["Normal"]), Spacer(1, 4 * mm)]
    if res.get("summary"):
        story.append(Paragraph(" &nbsp;·&nbsp; ".join(f"<b>{l}:</b> {fmt(v, k)}" for l, v, k in res["summary"]),
                               st["Normal"]))
        story.append(Spacer(1, 3 * mm))

    def table(t, title=None):
        if title:
            story.append(Spacer(1, 4 * mm))
            story.append(Paragraph(f"<b>{title}</b>", ParagraphStyle("h", parent=st["Heading3"], textColor=colour)))
        cols = t["columns"]
        if not t["rows"]:
            story.append(Paragraph(f"<i>{t.get('empty', 'No records.')}</i>", st["Normal"]))
            return
        fs = 8 if len(cols) <= 8 else 6.5 if len(cols) <= 13 else 5.5
        cell = ParagraphStyle("c", parent=st["Normal"], fontSize=fs, leading=fs + 1.5)
        head = ParagraphStyle("hd", parent=cell, textColor=colors.white, fontName="Helvetica-Bold")
        total_w = sum(c_[3] for c_ in cols)
        data = [[Paragraph(c_[1], head) for c_ in cols]]
        styles = [("BACKGROUND", (0, 0), (-1, 0), colour), ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#BDBDBD")),
                  ("VALIGN", (0, 0), (-1, -1), "TOP")]
        tagger = t.get("row_tag")
        for i, r in enumerate(t["rows"], start=1):
            data.append([Paragraph(fmt(r.get(k), kind).replace("&", "&amp;").replace("<", "&lt;"), cell)
                         for k, _, kind, _ in cols])
            tag = tagger(r) if tagger else None
            if tag == "good":
                styles.append(("BACKGROUND", (0, i), (-1, i), colors.HexColor("#E8F5E9")))
            elif tag == "loss":
                styles.append(("BACKGROUND", (0, i), (-1, i), colors.HexColor("#FFEBEE")))
        tb = Table(data, colWidths=[avail * c_[3] / total_w for c_ in cols], repeatRows=1)
        tb.setStyle(TableStyle(styles))
        story.append(tb)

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


def runs_workbook(d_from=None, d_to=None, animal=None, supplier=None, path=None, farm=None):
    """Run History + Supplier report + one calculation sheet per run (newest first, up to 60)."""
    sheets = [("Run History", run_history(d_from, d_to, animal, supplier, farm)),
              ("Supplier Quality & Yield", supplier_report(d_from, d_to, animal, supplier))]
    for r in ldb.get_runs(d_from, d_to, animal, supplier, farm)[:60]:
        sheets.append((r["run_no"], run_breakdown(ldb.get_run(r["id"]))))
    return export_excel(sheets, "Live_Runs", path)

