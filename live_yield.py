"""Live module — Processing Weight Difference & Recovery (live weight received vs final net meat output).

Read-only on top of the existing Live engine: every figure comes from what each run SAVED
(live_runs.live_kg / animals / supplier link / net_output_kg and the calc_json snapshot with ON / S/L net after ice).
No ON, S/L, ice, yield, cost, price, revenue or profit formula is used or changed here, and ice is never deducted
again — the saved net outputs already are after ice. Only live_* tables are read (no schema change).

Per run:
    Total Processed Output = ON net + S/L net (Chicken) / Σ category nets (Pork)  (= the run's saved Net Output)
    Processing Weight Difference = Total Live Weight Received − Total Processed Output   (negative = over-yield)
    Processing Recovery %       = Total Processed Output ÷ Total Live Weight Received × 100
    Avg Difference per Animal   = Processing Weight Difference ÷ Number of Animals
Totals over many runs are ALWAYS weight-weighted (Σ output ÷ Σ live) — never an average of run percentages.
"""
import json
import sqlite3
from contextlib import contextmanager

import live_db as ldb

UNASSIGNED = "Unassigned Supplier"
NOTE = ("Note: A higher recovery percentage does not automatically indicate better-quality animals. Animal size, "
        "breed, condition, and processing method also affect yield. Always compare suppliers within the same animal "
        "type (Chicken vs. Pork separately) and across multiple runs.")
EPS = 1e-9
ANIMAL_ARG = {"Chicken": "CHICKEN", "Pork": "PORK", "CHICKEN": "CHICKEN", "PORK": "PORK"}


@contextmanager
def _conn():
    c = sqlite3.connect(ldb.DB_PATH)
    c.row_factory = sqlite3.Row
    try:
        yield c
    finally:
        c.close()


def _div(a, b):
    return a / b if b else None


# --------------------------------------------------------------------------- #
# One run
# --------------------------------------------------------------------------- #
def compute(live_kg, animals, total_out, on_net=None, sl_net=None):
    """The difference figures for one run (or one set of totals)."""
    diff = (live_kg or 0) - (total_out or 0)
    return {"live": live_kg or 0.0, "animals": animals or 0, "on": on_net, "sl": sl_net, "out": total_out or 0.0,
            "diff": diff, "rec": _div(total_out, live_kg) * 100 if live_kg else None,
            "per_animal": _div(diff, animals), "over": (total_out or 0) > (live_kg or 0) + EPS}


def from_calc(run):
    """For a run dict with its calc (saved run via ldb.get_run, or the on-screen preview)."""
    c = run["calc"]
    if run["animal"] == "CHICKEN":
        return compute(run["live_kg"], run["animals"], c["net_output"], c["on_net"], c["sl_net"])
    m = compute(run["live_kg"], run["animals"], c["net_output"])
    m["cats"] = [(x["category"], x["net"]) for x in c["rows"]]
    return m


def _saved_nets(r):
    """ON / S/L net (Chicken) or category nets (Pork) from the run's saved calculation snapshot."""
    try:
        c = json.loads(r["calc_json"] or "{}")
    except ValueError:
        c = {}
    if r["animal"] == "CHICKEN":
        if "on_net" not in c or "sl_net" not in c:               # very old snapshot → recalc from its own inputs
            c = ldb.get_run(r["id"])["calc"]
        return c["on_net"], c["sl_net"], None
    rows = c.get("rows")
    if rows is None:
        rows = ldb.get_run(r["id"])["calc"]["rows"]
    return None, None, [(x.get("category", ""), x.get("net") or 0.0) for x in rows]


def _saved_sld(r):
    """S/L Difference (expected S/L − S/L net, the book's 300.4 − 291 = 9.4) from the run's saved calculation."""
    if r["animal"] != "CHICKEN":
        return None
    try:
        c = json.loads(r["calc_json"] or "{}")
    except ValueError:
        c = {}
    if "sl_expected" not in c or "sl_net" not in c:
        c = ldb.get_run(r["id"])["calc"]
    return c.get("sl_difference", c["sl_expected"] - c["sl_net"])


def _supplier(r, names):
    """(group key, display name) from the run's SAVED supplier link; runs without one → Unassigned Supplier."""
    if r["supplier_id"] and r["supplier_id"] in names:
        return f"id:{r['supplier_id']}", names[r["supplier_id"]]
    n = " ".join((r["supplier_name"] or "").split())
    if not n or n in ("—", "-"):
        return "unassigned", UNASSIGNED
    return f"name:{n.lower()}", n


def farm_of(r, farms):
    """(farm key, farm display) from the run's SAVED farm link; no farm → Unspecified / General Farm."""
    if r.get("farm_id"):
        return f"id:{r['farm_id']}", r.get("farm_name_snapshot") or farms.get(r["farm_id"], "farm")
    return "none", ldb.UNSPECIFIED_FARM


def runs(d_from=None, d_to=None, animal=None, supplier=None, farm=None):
    """Every run in the filter with its difference figures, oldest first. supplier = display name (or None);
    farm = None (all farms) · 'none' (Unspecified / General Farm) · 'id:N' (one farm)."""
    animal = ANIMAL_ARG.get(animal) if animal else None
    sql = "SELECT * FROM live_runs WHERE 1 = 1"
    p = []
    for cond, val in (("run_date >= ?", d_from), ("run_date <= ?", d_to), ("animal = ?", animal)):
        if val:
            sql += " AND " + cond
            p.append(val)
    with _conn() as c:
        names = {r["id"]: r["name"] for r in c.execute("SELECT id, name FROM live_suppliers")}
        farms = {r["id"]: r["farm_name"] for r in c.execute("SELECT id, farm_name FROM live_supplier_farms")}
        rows = [dict(r) for r in c.execute(sql + " ORDER BY run_date, run_no", p).fetchall()]
    out = []
    for r in rows:
        key, name = _supplier(r, names)
        if supplier and name.lower() != supplier.lower():
            continue
        fkey, fname = farm_of(r, farms)
        if farm and farm != fkey:
            continue
        on, sl, cats = _saved_nets(r)
        m = compute(r["live_kg"], r["animals"], r["net_output_kg"], on, sl)
        m.update(id=r["id"], run_no=r["run_no"], date=r["run_date"], animal=r["animal"],
                 animal_text=ldb.ANIMAL_TEXT[r["animal"]], key=key, supplier=name, cats=cats, farm_key=fkey,
                 farm=fname, sld=_saved_sld(r))
        out.append(m)
    return out


def totals(ms):
    """Weight-weighted totals of many runs."""
    t = compute(sum(m["live"] for m in ms), sum(m["animals"] for m in ms), sum(m["out"] for m in ms))
    t["runs"] = len(ms)
    ch = [m for m in ms if m["animal"] == "CHICKEN"]
    t["on"] = sum(m["on"] for m in ch) if ch else None
    t["sl"] = sum(m["sl"] for m in ch) if ch else None
    t["avg_live"] = _div(t["live"], t["animals"])
    t["per_run"] = _div(t["diff"], t["runs"])
    t["over_runs"] = sum(1 for m in ms if m["over"])
    sl = [m["sld"] for m in ms if m.get("sld") is not None]
    t["sld"] = round(sum(sl), 3) if sl else None
    return t


def summary_items(ms):
    """The three extra figures for the Main Live Summary."""
    t = totals(ms)
    return [("Processing Weight Difference (kg)", t["diff"], "kg3"), ("Processing Recovery (%)", t["rec"], "pct"),
            ("Avg Difference / Animal (kg)", t["per_animal"], "kg3")]


def supplier_names(d_from=None, d_to=None, animal=None):
    seen = {}
    for m in runs(d_from, d_to, animal):
        seen.setdefault(m["key"], m["supplier"])
    return sorted(seen.values(), key=lambda n: (n == UNASSIGNED, n.lower()))


def farm_label(farm):
    if not farm:
        return ""
    if farm == "none":
        return ldb.UNSPECIFIED_FARM
    with _conn() as c:
        r = c.execute("SELECT farm_name FROM live_supplier_farms WHERE id = ?", (int(farm[3:]),)).fetchone()
    return r[0] if r else farm


def _filters(d_from, d_to, animal, supplier, farm=None):
    return (f"Period: {d_from or 'start'} to {d_to or 'today'} · Animal: "
            f"{ldb.ANIMAL_TEXT.get(ANIMAL_ARG.get(animal or ''), 'All')} · Supplier: {supplier or 'All'}"
            + (f" · Farm: {farm_label(farm)}" if farm else ""))


RUN_COLS = [("date", "Date", "date", 11), ("run_no", "Run ID", "text", 15), ("animal_text", "Animal Type", "text", 9),
            ("farm", "Source Farm", "text", 16),
            ("animals", "Number of Animals", "int", 9), ("live", "Live Weight Received (kg)", "kg3", 12),
            ("on", "ON Net Output (kg)", "kg3", 11), ("sl", "S/L Net Output (kg)", "kg3", 11),
            ("out", "Total Processed Output (kg)", "kg3", 12), ("diff", "Processing Weight Difference (kg)", "kg3", 13),
            ("rec", "Processing Recovery (%)", "pct", 11), ("per_animal", "Avg Diff / Animal (kg)", "kg3", 11),
            ("flag", "Review", "text", 16)]


def _run_row(m):
    return dict(m, flag="⚠ Over-yield — review" if m["over"] else "", _tag="loss" if m["over"] else None)


def _total_row(ms, label="TOTAL", first="date"):
    t = totals(ms)
    return {first: label, "run_no": f"{t['runs']} run(s)", "animals": t["animals"], "live": t["live"], "on": t["on"],
            "sl": t["sl"], "out": t["out"], "diff": t["diff"], "rec": t["rec"], "per_animal": t["per_animal"],
            "sld": t["sld"], "_total": True, "_subtotal": True}


def _perf_summary(t):
    return [("Runs", t["runs"], "int"), ("Animals", t["animals"], "int"), ("Live kg", t["live"], "kg3"),
            ("Processed output kg", t["out"], "kg3"), ("Weight difference kg", t["diff"], "kg3"),
            ("Recovery (weighted)", t["rec"], "pct"), ("Avg diff / animal kg", t["per_animal"], "kg3")]


# --------------------------------------------------------------------------- #
# Supplier performance (Live Suppliers section)
# --------------------------------------------------------------------------- #
def supplier_performance(supplier, d_from=None, d_to=None, animal=None, farm=None):
    """(card figures, detailed processing history result) for one supplier (or Unassigned Supplier), all its farms
    combined or one farm."""
    ms = runs(d_from, d_to, animal, supplier, farm)
    t = totals(ms)
    cards = [("Supplier Name", supplier + (f" — {farm_label(farm)}" if farm else ""), "text"),
             ("Total Processing Runs", t["runs"], "int"),
             ("Total Animals Received", t["animals"], "int"), ("Total Live Weight Received (kg)", t["live"], "kg3"),
             ("Total ON Net Output (kg)", t["on"], "kg3"), ("Total S/L Net Output (kg)", t["sl"], "kg3"),
             ("Total Processed Output (kg)", t["out"], "kg3"),
             ("Total Processing Weight Difference (kg)", t["diff"], "kg3"),
             ("Overall Processing Recovery (%)", t["rec"], "pct"),
             ("Average Live Weight per Animal (kg)", t["avg_live"], "kg3"),
             ("Average Processing Difference per Animal (kg)", t["per_animal"], "kg3"),
             ("Average Processing Difference per Run (kg)", t["per_run"], "kg3")]
    rows = [_run_row(m) for m in ms]
    if len(rows) > 1:
        rows.append(_total_row(ms))
    res = {"title": f"Processing History — {supplier}" + (f" — {farm_label(farm)}" if farm else ""),
           "subtitle": _filters(d_from, d_to, animal, supplier, farm),
           "columns": RUN_COLS, "rows": rows, "summary": _perf_summary(t), "row_tag": lambda r: r.get("_tag"),
           "note": "Every run of this supplier, oldest first, from each run's saved weights. Weight difference = "
                   "live weight received − total processed (net, after ice) output; a negative value means the "
                   "output was more than the live weight (flagged for review). Click a run for its full "
                   "calculation." + ("  ⚠ " + f"{t['over_runs']} run(s) flagged." if t["over_runs"] else ""),
           "empty": "No runs for this supplier in this period."}
    return cards, res


# --------------------------------------------------------------------------- #
# Reports
# --------------------------------------------------------------------------- #
def _groups(ms):
    g = {}
    for m in ms:
        g.setdefault((m["animal"], m["key"]), []).append(m)
    return g


SUM_COLS = [("animal_text", "Animal Type", "text", 9), ("supplier", "Supplier Name", "text", 22),
            ("runs", "Runs", "int", 6), ("animals", "Total Animals", "int", 9),
            ("avg_live", "Avg Live Weight / Animal (kg)", "kg3", 11),
            ("live", "Total Live Weight Received (kg)", "kg3", 13), ("on", "Total ON Net Output (kg)", "kg3", 12),
            ("sl", "Total S/L Net Output (kg)", "kg3", 12), ("out", "Total Processed Output (kg)", "kg3", 13),
            ("diff", "Total Processing Weight Difference (kg)", "kg3", 13),
            ("rec", "Overall Processing Recovery (%)", "pct", 11),
            ("per_animal", "Avg Difference per Animal (kg)", "kg3", 11),
            ("per_run", "Avg Difference per Run (kg)", "kg3", 11)]


def supplier_summary(d_from=None, d_to=None, animal=None, supplier=None, farm=None):
    """Supplier-Wise Summary Report: one line per supplier per animal type, with animal-type subtotals."""
    ms = runs(d_from, d_to, animal, supplier, farm)
    rows = []
    for a in ldb.ANIMALS:
        part = []
        for (an, _), lst in sorted(_groups(ms).items(), key=lambda kv: kv[1][0]["supplier"].lower()):
            if an != a:
                continue
            t = totals(lst)
            part.append(dict(t, animal_text=ldb.ANIMAL_TEXT[a], supplier=lst[0]["supplier"],
                             _tag="loss" if t["over_runs"] else None))
        if part:
            rows += part
            sub = [m for m in ms if m["animal"] == a]
            t = totals(sub)
            rows.append(dict(t, animal_text=f"{ldb.ANIMAL_TEXT[a]} TOTAL", supplier=f"{len(part)} supplier(s)",
                             _total=True, _subtotal=True))
    t = totals(ms)
    return {"title": "Supplier-Wise Processing Summary", "subtitle": _filters(d_from, d_to, animal, supplier, farm),
            "columns": SUM_COLS, "rows": rows, "summary": _perf_summary(t), "row_tag": lambda r: r.get("_tag"),
            "note": "Weighted totals: recovery = Σ processed output ÷ Σ live weight × 100 (never an average of run "
                    "percentages); per-animal difference = Σ weight difference ÷ Σ animals. Chicken and Pork are "
                    "totalled separately. Runs without a supplier are under 'Unassigned Supplier'.",
            "empty": "No runs in this period."}


def supplier_history(d_from=None, d_to=None, animal=None, supplier=None, farm=None):
    """Supplier-Wise Detailed Processing History: every run, grouped by supplier (subtotal per supplier)."""
    ms = runs(d_from, d_to, animal, supplier, farm)
    cols = [("supplier", "Supplier Name", "text", 20)] + RUN_COLS
    rows = []
    for (a, _), lst in sorted(_groups(ms).items(), key=lambda kv: (kv[0][0], kv[1][0]["supplier"].lower())):
        rows += [dict(_run_row(m)) for m in lst]
        rows.append(dict(_total_row(lst, first="supplier", label=f"{lst[0]['supplier']} — {ldb.ANIMAL_TEXT[a]}"),
                         date="SUBTOTAL"))
    t = totals(ms)
    return {"title": "Supplier-Wise Detailed Processing History",
            "subtitle": _filters(d_from, d_to, animal, supplier, farm),
            "columns": cols, "rows": rows, "summary": _perf_summary(t), "row_tag": lambda r: r.get("_tag"),
            "note": "Each run's saved live weight, ON / S/L (Chicken) or category (Pork) net output after ice, weight "
                    "difference, recovery % and per-animal difference. Subtotals are weight-weighted. Red = output "
                    "above live weight (over-yield, review the run).", "empty": "No runs in this period."}


CMP_COLS = [("rank", "Rank", "int", 5), ("animal_text", "Animal Type", "text", 9),
            ("supplier", "Supplier Name", "text", 22), ("runs", "Runs", "int", 6),
            ("animals", "Total Animals", "int", 9), ("avg_live", "Avg Live Weight / Animal (kg)", "kg3", 11),
            ("live", "Total Live Weight Received (kg)", "kg3", 13), ("out", "Total Processed Output (kg)", "kg3", 13),
            ("diff", "Total Processing Weight Difference (kg)", "kg3", 13),
            ("rec", "Overall Processing Recovery (%)", "pct", 11),
            ("per_animal", "Average Processing Difference per Animal (kg)", "kg3", 13),
            ("indicator", "Indicator", "text", 22)]
IND = {"good": "● Higher recovery / lower loss", "warn": "● Mixed", "loss": "● Lower recovery / higher loss"}


def comparison(d_from=None, d_to=None, animal="Chicken", supplier=None, farm=None):
    """Supplier Comparison Report — ranked by weighted recovery WITHIN each animal type. The indicator compares
    each supplier with the weighted figures of all suppliers of that animal type in the period."""
    farm = None                        # supplier level — farms are compared in the Supplier & Farm report
    all_ms = runs(d_from, d_to, animal)
    rows = []
    for a in ldb.ANIMALS:
        part = [m for m in all_ms if m["animal"] == a]
        if not part:
            continue
        grp = totals(part)
        clean = [m for m in part if not m["over"]]
        bench = totals(clean) if clean else grp            # over-yield runs never set the green / red benchmark
        lines = []
        for (_, _), lst in _groups(part).items():
            t = totals(lst)
            lines.append(dict(t, animal_text=ldb.ANIMAL_TEXT[a], supplier=lst[0]["supplier"], _animal=a))
        lines.sort(key=lambda r: (-(r["rec"] or 0), r["per_animal"] or 0))
        for i, r in enumerate(lines, 1):
            r["rank"] = i
            if r["over_runs"]:
                r["_tag"], r["indicator"] = "warn", f"⚠ {r['over_runs']} over-yield run(s) — review"
            elif len(lines) < 2:
                r["_tag"], r["indicator"] = None, "only supplier"
            else:
                hi = (r["rec"] or 0) >= (bench["rec"] or 0) - EPS
                lo = (r["per_animal"] or 0) <= (bench["per_animal"] or 0) + EPS
                r["_tag"] = "good" if hi and lo else "loss" if not hi and not lo else "warn"
                r["indicator"] = IND[r["_tag"]]
        shown = [r for r in lines if not supplier or r["supplier"].lower() == supplier.lower()]
        rows += shown
        if len(shown) > 1:
            rows.append(dict(grp, rank=None, animal_text=f"{ldb.ANIMAL_TEXT[a]} — all suppliers",
                             supplier=f"{len(lines)} supplier(s)", indicator="(weighted benchmark)", _total=True,
                             _subtotal=True))
        elif supplier and shown:
            rows.append(dict(grp, rank=None, animal_text=f"{ldb.ANIMAL_TEXT[a]} benchmark",
                             supplier=f"all {len(lines)} supplier(s)", indicator="(weighted benchmark)",
                             _total=True, _subtotal=True))
    body = [r for r in rows if not r.get("_total")]
    return {"title": "Supplier Comparison Report", "subtitle": _filters(d_from, d_to, animal, supplier, farm),
            "columns": CMP_COLS, "rows": rows,
            "summary": [("Suppliers compared", len(body), "int"), ("Runs", sum(r["runs"] for r in body), "int"),
                        ("Live kg", sum(r["live"] for r in body), "kg3"),
                        ("Processed output kg", sum(r["out"] for r in body), "kg3")],
            "row_tag": lambda r: r.get("_tag"),
            "note": "Ranked by Overall Processing Recovery % (Σ output ÷ Σ live weight) within each animal "
                           "type. Green = recovery at/above AND loss per animal at/below the animal type's weighted "
                           "benchmark (runs flagged as over-yield are left out of the benchmark); red = below on both; amber = mixed or "
                           "a supplier with an over-yield run to review. Select a supplier to see its trend.",
            "empty": "No runs in this period.", "banner": NOTE}


def trend(supplier, d_from=None, d_to=None, animal=None, farm=None):
    """An individual supplier's recovery % and difference per animal across dates (one line per date)."""
    ms = runs(d_from, d_to, animal, supplier, farm)
    by = {}
    for m in ms:
        by.setdefault((m["date"], m["animal"]), []).append(m)
    rows = []
    for (d, a), lst in sorted(by.items()):
        t = totals(lst)
        rows.append(dict(t, date=d, animal_text=ldb.ANIMAL_TEXT[a], run_no=", ".join(m["run_no"] for m in lst),
                         _tag="loss" if t["over"] else None))
    cols = [("date", "Date", "date", 11), ("animal_text", "Animal", "text", 8), ("run_no", "Run ID(s)", "text", 22),
            ("runs", "Runs", "int", 6), ("animals", "Animals", "int", 8), ("live", "Live kg", "kg3", 11),
            ("out", "Processed kg", "kg3", 11), ("diff", "Difference kg", "kg3", 11),
            ("rec", "Recovery %", "pct", 9), ("per_animal", "Diff / Animal kg", "kg3", 10)]
    return {"title": f"Recovery Trend — {supplier}" + (f" — {farm_label(farm)}" if farm else ""),
            "subtitle": _filters(d_from, d_to, animal, supplier, farm),
            "columns": cols, "rows": rows, "summary": _perf_summary(totals(ms)), "row_tag": lambda r: r.get("_tag"),
            "note": "Day by day (several runs on one day are weight-weighted).", "empty": "No runs."}


def datewise(d_from=None, d_to=None, animal=None, supplier=None, farm=None):
    """Date-Wise Processing Weight Difference Report: every run in date order, a subtotal for days with 2+ runs."""
    ms = runs(d_from, d_to, animal, supplier, farm)
    cols = RUN_COLS[:3] + [("supplier", "Supplier Name", "text", 18)] + RUN_COLS[3:-1] \
        + [("sld", "S/L Difference (kg)", "kg3", 12), RUN_COLS[-1]]
    by = {}
    for m in ms:
        by.setdefault(m["date"], []).append(m)
    rows = []
    for d in sorted(by):
        lst = by[d]
        rows += [_run_row(m) for m in lst]
        if len(lst) > 1:
            rows.append(dict(_total_row(lst, label=d), supplier="day total", run_no=f"{len(lst)} run(s)"))
    t = totals(ms)
    if ms:
        rows.append(dict(_total_row(ms), supplier=f"{len(by)} day(s)"))
    return {"title": "Date-Wise Processing Weight Difference",
            "subtitle": _filters(d_from, d_to, animal, supplier, farm),
            "columns": cols, "rows": rows,
            "summary": _perf_summary(t) + ([("S/L Difference kg", t["sld"], "kg3")] if t["sld"] is not None else []),
            "row_tag": lambda r: r.get("_tag"),
            "note": "Chronological. Day and period totals are weight-weighted (Σ output ÷ Σ live). Pork runs have no "
                    "ON / S/L split — their processed output is the sum of the category nets. S/L Difference = "
                    "expected S/L − S/L net (e.g. 300.4 − 291 = 9.4 kg); its total is the sum of the runs.",
            "empty": "No runs in this period."}


FARM_COLS = [("rank", "Rank", "int", 5), ("animal_text", "Animal Type", "text", 9),
             ("supplier", "Supplier Name", "text", 20), ("farm", "Farm Name", "text", 20),
             ("sup_rank", "Rank within Supplier", "text", 10), ("runs", "Runs", "int", 6),
             ("animals", "Total Animals", "int", 9), ("live", "Total Live Weight (kg)", "kg3", 13),
             ("out", "Total Processed Output (kg)", "kg3", 13),
             ("diff", "Processing Weight Difference (kg)", "kg3", 13),
             ("rec", "Overall Processing Recovery (%)", "pct", 11),
             ("per_animal", "Avg Difference per Animal (kg)", "kg3", 11), ("indicator", "Indicator", "text", 22)]


def farm_comparison(d_from=None, d_to=None, animal=None, supplier=None, farm=None):
    """Supplier & Farm Yield Comparison: every supplier's farms side by side, ranked by weighted recovery within
    each animal type (Chicken and Pork separately), with each farm's rank inside its own supplier."""
    ms = runs(d_from, d_to, animal, supplier, farm)
    rows = []
    for a in ldb.ANIMALS:
        part = [m for m in ms if m["animal"] == a]
        if not part:
            continue
        grp = totals(part)
        clean = [m for m in part if not m["over"]]
        bench = totals(clean) if clean else grp
        g = {}
        for m in part:
            g.setdefault((m["key"], m["farm_key"]), []).append(m)
        lines = []
        for lst in g.values():
            t = totals(lst)
            lines.append(dict(t, animal_text=ldb.ANIMAL_TEXT[a], supplier=lst[0]["supplier"], farm=lst[0]["farm"],
                              _skey=lst[0]["key"], _fkey=lst[0]["farm_key"]))
        lines.sort(key=lambda r: (-(r["rec"] or 0), r["per_animal"] or 0))
        per_sup = {}
        for r in lines:                                   # rank of each farm inside its own supplier
            per_sup.setdefault(r["_skey"], []).append(r)
        for lst in per_sup.values():
            for i, r in enumerate(lst, 1):
                r["sup_rank"] = (f"{i} of {len(lst)}" + (" ★ best" if i == 1 else "")) if len(lst) > 1 else "only farm"
        for i, r in enumerate(lines, 1):
            r["rank"] = i
            if r["over_runs"]:
                r["_tag"], r["indicator"] = "warn", f"⚠ {r['over_runs']} over-yield run(s) — review"
            elif len(lines) < 2:
                r["_tag"], r["indicator"] = None, "only farm"
            else:
                hi = (r["rec"] or 0) >= (bench["rec"] or 0) - EPS
                lo = (r["per_animal"] or 0) <= (bench["per_animal"] or 0) + EPS
                r["_tag"] = "good" if hi and lo else "loss" if not hi and not lo else "warn"
                r["indicator"] = IND[r["_tag"]]
        rows += lines
        rows.append(dict(grp, rank=None, animal_text=f"{ldb.ANIMAL_TEXT[a]} — all", supplier=f"{len(per_sup)} supplier(s)",
                         farm=f"{len(lines)} farm(s)", sup_rank="", indicator="(weighted benchmark)", _total=True,
                         _subtotal=True))
    body = [r for r in rows if not r.get("_total")]
    return {"title": "Supplier & Farm Yield Comparison", "subtitle": _filters(d_from, d_to, animal, supplier, farm),
            "columns": FARM_COLS, "rows": rows,
            "summary": [("Farms compared", len(body), "int"), ("Runs", sum(r["runs"] for r in body), "int"),
                        ("Live kg", sum(r["live"] for r in body), "kg3"),
                        ("Processed output kg", sum(r["out"] for r in body), "kg3")],
            "row_tag": lambda r: r.get("_tag"),
            "note": "Each farm of each supplier, ranked by Overall Processing Recovery % (Σ output ÷ Σ live weight) "
                    "within its animal type; 'Rank within Supplier' shows which of a supplier's farms recovers the "
                    "most. Runs without a farm are under 'Unspecified / General Farm'. Colours compare with the animal "
                    "type's weighted benchmark (over-yield runs left out of the benchmark).",
            "empty": "No runs in this period.", "banner": NOTE}


# --------------------------------------------------------------------------- #
# Excel
# --------------------------------------------------------------------------- #
REPORTS = {"Supplier-Wise Summary": supplier_summary, "Supplier-Wise Processing History": supplier_history,
           "Supplier Comparison": comparison, "Supplier & Farm Yield Comparison": farm_comparison,
           "Date-Wise Weight Difference": datewise}
FILL = {"● Higher recovery / lower loss": "C8E6C9", "● Mixed": "FFE0B2", "● Lower recovery / higher loss": "FFCDD2",
        "⚠": "FFE0B2"}


def export(names, d_from=None, d_to=None, animal=None, supplier=None, path=None, farm=None):
    """Save the chosen processing-weight reports (one sheet each) to one .xlsx. Comparison: within each animal type,
    green / amber / red rows and the analytical note."""
    import live_reports as lrep
    sheets = []
    for n in names:
        sheets.append((n, REPORTS[n](d_from, d_to, animal, supplier, farm)))
    if len(names) == 1:
        file = "Live_" + names[0].replace(" ", "_").replace("-", "")
    else:
        file = "Live_Processing_Weight_Reports"
    p = lrep.export_excel(sheets, file, path)
    for n in ("Supplier Comparison", "Supplier & Farm Yield Comparison"):
        if n in names:
            _colour(p, n)
    return p


def _colour(path, sheet):
    from openpyxl import load_workbook
    from openpyxl.styles import PatternFill, Font, Alignment
    wb = load_workbook(path)
    ws = wb[sheet[:31]]
    for row in ws.iter_rows():
        for cell in row:
            v = cell.value if isinstance(cell.value, str) else ""
            key = v if v in FILL else "⚠" if v.startswith("⚠") and "over-yield" in v else None
            if key:
                fill = PatternFill("solid", start_color=FILL[key])
                for c in row:
                    c.fill = fill
                break
    r = ws.max_row + 2                                    # the analytical note, bold, under the table
    ws.cell(row=r, column=1, value=NOTE).font = Font(name="Arial", bold=True, color="8A4B00")
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=min(ws.max_column, 12))
    ws.cell(row=r, column=1).alignment = Alignment(wrap_text=True, vertical="top")
    ws.row_dimensions[r].height = 36
    wb.save(path)
