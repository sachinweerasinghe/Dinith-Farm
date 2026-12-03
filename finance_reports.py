"""Financial reports (Finance & Accounts window).

Same result format as reports_center (so the same table, footer and Excel export are used):
    {"columns": [(key, header, kind, width)], "rows": [...], "summary": [(label, value, kind)], "note": str}
Filters: date_from, date_to, route_id, shop_id, supplier_id, category_id (expense), loan_id,
         cheque_dir ('IN'/'OUT'/None), cheque_status ('PENDING'/'CLEARED'/'BOUNCED'/None),
         session_id (a SESSION report instead of a date range), allocation ('SESSION'/'MONTHLY'/None)

Expenses are dual-mode:
  Current Session Expense  -> belongs to one session; reduces THAT session's profit
  Monthly Overhead Expense -> belongs to a month (MM-YYYY); never in a session report. In a date-range
                              report it is included only for months the range covers completely.
"""

from calendar import monthrange
from datetime import date

from collections import OrderedDict

import database as db
import finance_db as fd
import reports_center as rc

_r = rc._r


def _pct(part, whole):
    return round(part / whole * 100, 2) if whole else None


def covered_months(d1, d2):
    """Months (YYYY-MM) that lie completely inside d1..d2, and months only partly inside."""
    full, part = [], []
    a, b = date.fromisoformat(d1), date.fromisoformat(d2)
    y, m = a.year, a.month
    while (y, m) <= (b.year, b.month):
        first, last = date(y, m, 1), date(y, m, monthrange(y, m)[1])
        (full if a <= first and b >= last else part).append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return full, part


def _session_label(sid):
    s = db.get_session(sid)
    if not s:
        raise db.ValidationError("That session no longer exists.")
    end = s["ended_at"][:16] if s["ended_at"] else "still active"
    return s, f'{s["session_no"]} ({s["started_at"][:16]} → {end})'


def unload_losses(f):
    """Unload shrinkage and SR shortages for a P&L: by session, or by unload date for a date range.
    Recoveries: for a session, its shortages already recovered/deducted; for dates, recovered in the range."""
    sid = f.get("session_id")
    route = f.get("route_id")
    if sid:
        t = db.loss_totals(session_id=sid, route_id=route)
        rec = t["shortage_resolved"]
    else:
        t = db.loss_totals(date_from=f["date_from"], date_to=f["date_to"], route_id=route)
        rec = _r(sum(x["value"] for x in db.get_sr_shortages(route_id=route)
                     if x["status"] != "PENDING" and f["date_from"] <= (x["resolved_date"] or "") <= f["date_to"]))
    t["recovered"] = rec
    return t


def unload_loss_report(f):
    """Unload Shrinkage & SR Shortages: totals, by session, by SR (session-wise or for a date range)."""
    sid = f.get("session_id")
    q = {"session_id": sid} if sid else {"date_from": f["date_from"], "date_to": f["date_to"]}
    if f.get("sr_id") is not None:
        q["sr_id"] = f["sr_id"]
    if f.get("route_id"):
        q["route_id"] = f["route_id"]
    sh = db.get_shrinkage(**q)
    so = db.get_sr_shortages(**q)
    rows = []

    def head(text):
        rows.append({"what": text, "_subtotal": True})

    head("UNLOAD SHRINKAGE / LOSS (within threshold — at buying price)")
    by_ses = OrderedDict()
    for r in sh:
        k = r["session_no"]
        g = by_ses.setdefault(k, {"what": f"      Session {k}", "kg": 0.0, "value": 0.0, "count": 0})
        g["kg"] += r["shrink_kg"]
        g["value"] += r["value"]
        g["count"] += 1
    rows += list(by_ses.values()) or [{"what": "      none"}]
    rows.append({"what": "Total Shrinkage Loss", "kg": _r(sum(r["shrink_kg"] for r in sh), 3),
                 "value": _r(sum(r["value"] for r in sh)), "count": len(sh), "_subtotal": True})
    rows.append({"what": ""})
    head("SR SHORTAGES (above threshold — at selling price), by SR and Session")
    by_sr = OrderedDict()
    for r in sorted(so, key=lambda r: (r["sr"].lower(), r["session_id"])):
        k = (r["sr"], r["session_no"])
        g = by_sr.setdefault(k, {"what": f"      {r['sr']} · {r['session_no']}", "kg": 0.0, "value": 0.0, "count": 0,
                                 "pending": 0.0, "resolved": 0.0})
        g["kg"] += r["shortage_kg"]
        g["value"] += r["value"]
        g["count"] += 1
        g["pending" if r["status"] == "PENDING" else "resolved"] += r["value"]
    rows += list(by_sr.values()) or [{"what": "      none"}]
    rows.append({"what": "Total SR Shortages", "kg": _r(sum(r["shortage_kg"] for r in so), 3),
                 "value": _r(sum(r["value"] for r in so)), "count": len(so),
                 "pending": _r(sum(r["value"] for r in so if r["status"] == "PENDING")),
                 "resolved": _r(sum(r["value"] for r in so if r["status"] != "PENDING")), "_subtotal": True})
    for r in rows:
        for k in ("kg",):
            if r.get(k) is not None:
                r[k] = _r(r[k], 3)
        for k in ("value", "pending", "resolved"):
            if r.get(k) is not None:
                r[k] = _r(r[k])
    return {
        "columns": [("what", "Breakdown", "text", 470), ("count", "Lines", "int", 55), ("kg", "kg", "kg", 90),
                    ("value", "Value (Rs.)", "money", 130), ("pending", "Pending (Rs.)", "money", 120),
                    ("resolved", "Recovered (Rs.)", "money", 125)],
        "rows": rows,
        "summary": [("Shrinkage (kg)", _r(sum(r["shrink_kg"] for r in sh), 3), "kg"),
                    ("Shrinkage Loss (Rs.)", _r(sum(r["value"] for r in sh)), "money"),
                    ("SR Shortage (kg)", _r(sum(r["shortage_kg"] for r in so), 3), "kg"),
                    ("SR Shortage (Rs.)", _r(sum(r["value"] for r in so)), "money"),
                    ("Still to recover (Rs.)", _r(sum(r["value"] for r in so if r["status"] == "PENDING")), "money")],
        "note": ("Shrinkage = missing weight within the Allowable Unload Shrinkage Threshold, valued at buying price "
                 "(a session loss). SR Shortage = missing weight above the threshold, valued at selling price and "
                 "charged to the route's SR." + ("" if sid else " Date range = unload date.")),
    }


def session_collections(sid, route_id=None, shop_id=None):
    """Money side of a session: on this session's (reconciled) bills — cash collected, cheques received,
    shop dues added — plus receipts recorded during the session against OLDER bills."""
    bills = fd.get_bills(route_id=route_id, shop_id=shop_id, session_id=sid)
    out = {"bills": len(bills), "amount": _r(sum(b["amount"] for b in bills)),
           "cash": _r(sum(b["paid_cash"] for b in bills)), "cheque": _r(sum(b["paid_cheque"] for b in bills)),
           "cheque_pending": _r(sum(b["cheque_pending"] for b in bills)), "due": _r(sum(b["due"] for b in bills))}
    with db.get_connection() as conn:
        q = """SELECT COALESCE(SUM(CASE WHEN rc.method = 'CASH' THEN a.amount END), 0),
                      COALESCE(SUM(CASE WHEN rc.method = 'CHEQUE' THEN a.amount END), 0)
               FROM shop_receipt_allocations a JOIN shop_receipts rc ON rc.id = a.receipt_id
               JOIN sales_orders so ON so.id = a.order_id
               WHERE rc.session_id = ? AND rc.status = 'OK' AND COALESCE(so.session_id, -1) != ?"""
        p = [sid, sid]
        if route_id:
            q += " AND so.route_id = ?"
            p.append(route_id)
        if shop_id:
            q += " AND so.shop_id = ?"
            p.append(shop_id)
        old_cash, old_chq = conn.execute(q, p).fetchone()
    out["old_cash"], out["old_cheque"] = _r(old_cash), _r(old_chq)
    return out


def _payroll_salaries(months):
    """Per payroll month and work location: staff, gross (basic + bonuses) and net paid. Closed months use the
    locked payroll; the open payroll month uses the current figures."""
    out, note = [], ""
    if not months:
        return out, note
    import payroll_db
    for m in months:
        with db.get_connection() as conn:
            st = conn.execute("SELECT status, pay_date FROM payroll_months WHERE month = ?", (m,)).fetchone()
        if not st:
            continue
        try:
            rows = payroll_db.compute_payroll(m)
        except db.ValidationError:
            continue
        groups = OrderedDict()
        for r in sorted(rows, key=lambda r: (r["location"] != payroll_db.WAREHOUSE, r["location"])):
            g = groups.setdefault(r["location"], {"month": m, "location": r["location"], "staff": 0, "gross": 0.0,
                                                  "net": 0.0, "closed": st["status"] == "CLOSED",
                                                  "pay_date": st["pay_date"]})
            if r["gross_pay"] or r["net"]:
                g["staff"] += 1
            g["gross"] += r["gross_pay"]
            g["net"] += r["net"]
        out += [g for g in groups.values() if g["gross"] or g["net"]]
        if st["status"] != "CLOSED":
            note += f" Payroll {m} is still open, so its salary lines use the current (not yet final) figures."
    return out, note


def _expenses_for(f):
    """Expense rows for a report, following the dual-mode rules. Returns (session_rows, overhead_rows, note)."""
    cat = f.get("category_id")
    alloc = f.get("allocation")
    if f.get("session_id"):
        rows = fd.get_expenses(category_id=cat, allocation="SESSION", session_id=f["session_id"])
        return rows, [], "Session report: only Current Session Expenses of this session (monthly overheads excluded)."
    ses = [] if alloc == "MONTHLY" else fd.get_expenses(f["date_from"], f["date_to"], cat, allocation="SESSION")
    full, part = covered_months(f["date_from"], f["date_to"])
    over = [] if alloc == "SESSION" else fd.get_expenses(category_id=cat, months=full)
    note = ""
    if alloc != "SESSION":
        if full:
            note = "Monthly overheads included for " + ", ".join(fd.month_label(m) for m in full) + "."
        if part:
            note += (" Overheads of " + ", ".join(fd.month_label(m) for m in part) +
                     " are NOT included because the range covers only part of that month.")
    return ses, over, note.strip()

# --------------------------------------------------------------------------- #
# Layered profit & loss
# --------------------------------------------------------------------------- #
def profit_layers(f):
    sid = f.get("session_id")
    d1, d2 = f.get("date_from"), f.get("date_to")
    lines = rc._sales_lines({"date_from": d1, "date_to": d2, "session_id": sid, "route_id": f.get("route_id"),
                             "shop_id": f.get("shop_id")})
    gross = _r(sum(l["gross"] for l in lines))
    disc = _r(sum(l["discount"] for l in lines))
    ret = _r(sum(l["ret_value"] for l in lines))
    net_sales = _r(gross - disc - ret)
    cogs = _r(sum(l["cost"] for l in lines))
    gp = _r(net_sales - cogs)
    unreconciled = len({l["bill_no"] for l in lines if l["status"] == "OPEN"})

    with db.get_connection() as conn:
        if sid:
            q, p = "a.session_id = ?", (sid,)
        else:
            q, p = "a.adj_date BETWEEN ? AND ?", (d1, d2)
        adj = {r[0]: r[1] for r in conn.execute(
            f"""SELECT ai.reason, COALESCE(SUM(ai.value), 0) FROM stock_adjustment_items ai
               JOIN stock_adjustments a ON a.id = ai.adjustment_id
               WHERE {q} GROUP BY ai.reason""", p).fetchall()}
    # adjustment values are negative for losses; show losses as positive deductions
    dmg, exp_ = -_r(adj.get("DAMAGED", 0)), -_r(adj.get("EXPIRED", 0))
    # A SESSION shows route values only: Damaged / Expired stock write-offs are warehouse losses, not part of a
    # session's profit — they are kept for date periods (Profit & Loss by dates, Month-End) and shown as a memo.
    stock_memo = None
    if sid:
        stock_memo, dmg, exp_ = _r(dmg + exp_), 0.0, 0.0
    # Count Corrections (physical stocktake) are deliberately NOT part of any profit layer or session loss —
    # shown only as a memo line for date periods (see Count Correction Report).
    cnt_memo = None
    if not sid:
        with db.get_connection() as conn:
            cnt_memo = _r(conn.execute("SELECT COALESCE(SUM(net_value), 0) FROM count_corrections "
                                       "WHERE cc_date BETWEEN ? AND ?", (d1, d2)).fetchone()[0]
                          + adj.get("COUNT", 0))
    lt = unload_losses(f)
    hf = {"session_id": sid, "date_from": d1, "date_to": d2, "route_id": f.get("route_id")}
    handover = fd.handover_report(hf)
    ho = {k: v for k, v, _ in handover["summary"][1:]}
    cash_var = _r(ho.get("Unrecovered Company Cash Variance", 0))
    writeoffs = _r(dmg + exp_ + lt["shrink_value"] + lt["shortage_cost"] - lt["recovered"] + cash_var)
    np_before = _r(gp - writeoffs)

    ses_rows, over_rows, exp_note = _expenses_for(f)

    def by_category(rows):
        out = OrderedDict()
        for e in sorted(rows, key=lambda e: e["category"].lower()):
            out[e["category"]] = out.get(e["category"], 0) + e["amount"]
        return out

    ses_cat, over_cat = by_category(ses_rows), by_category(over_rows)
    # Staff salaries (Staff & Payroll) of every full month in the period — basic + bonuses per payroll month.
    salaries, sal_note = ([], "") if sid or f.get("allocation") == "SESSION" or f.get("category_id") else \
        _payroll_salaries(covered_months(d1, d2)[0])
    if salaries:
        import payroll_db
        posted = over_cat.pop(payroll_db.SALARY_CATEGORY, None)
        if posted:
            sal_note += (f" The '{payroll_db.SALARY_CATEGORY}' expense posted to Finance (Rs. {posted:,.2f}, net pay) "
                         "is replaced here by the payroll line, so salaries are not counted twice.")
    total_sal = _r(sum(x["gross"] for x in salaries))
    total_ses = _r(sum(ses_cat.values()))
    total_over = _r(sum(over_cat.values()))
    np_after_ses = _r(np_before - total_ses)
    np_after_exp = _r(np_after_ses - total_over - total_sal)

    by_loan, late = OrderedDict(), OrderedDict()
    if not sid:
        for pmt in fd.get_loan_payments(d1, d2):          # pre-system installments are not in the software's money
            k = f'{pmt["loan_no"]} {pmt["loan"]}'
            by_loan[k] = by_loan.get(k, 0) + pmt["amount"]
            if pmt["penalty"]:
                late[k] = late.get(k, 0) + pmt["penalty"]
    total_loans = _r(sum(by_loan.values()) + sum(late.values()))
    final = _r(np_after_exp - total_loans)

    rows = []

    def add(line, amount, sub=False, indent=0):
        rows.append({"line": ("      " * indent) + line, "amount": amount,
                     "pct": _pct(amount, net_sales) if amount is not None else None, "_subtotal": sub})

    add("SALES", None, True)
    add("Gross Route Sales (billed)", gross, indent=1)
    add("less Discounts", -disc, indent=1)
    add("less Route Returns", -ret, indent=1)
    add("Net Sales", net_sales, True)
    add("less Buying Cost of goods sold (GRN cost)", -cogs, indent=1)
    add("1. GROSS PRODUCT PROFIT", gp, True)
    if not sid:
        add("less Damaged stock (at cost)", -dmg, indent=1)
        add("less Expired stock (at cost)", -exp_, indent=1)
    add(f"less Unload Shrinkage / Loss {lt['shrink_kg']:,.3f} kg (at buying price)", -lt["shrink_value"], indent=1)
    add(f"less SR Shortage stock {lt['shortage_kg']:,.3f} kg (at buying price)", -lt["shortage_cost"], indent=1)
    add("plus SR Shortages recovered / deducted (at selling price)", lt["recovered"], indent=1)
    add("less Unrecovered route cash variance (cash handover shortages not charged to SR salary)", -cash_var,
        indent=1)
    add("2. NET PROFIT (before Expenses & Loans)", np_before, True)
    for cat, amt in ses_cat.items():
        add(f"less {cat} (session expense)", -_r(amt), indent=1)
    if not ses_cat:
        add("less Current Session Expenses (none recorded)", 0, indent=1)
    if sid:
        add("3. FINAL SESSION NET PROFIT (after Session-Only Operating Expenses)", np_after_ses, True)
        if stock_memo:
            rows.append({"line": "      Memo: Damaged / Expired stock recorded in this session (NOT deducted here — "
                                 "counted in Month-End and date-period Profit & Loss)", "amount": -stock_memo,
                         "pct": None, "_subtotal": False})
        c = session_collections(sid, f.get("route_id"), f.get("shop_id"))
        rows.append({"line": "", "amount": None, "pct": None, "_subtotal": False})

        def money_line(line, amount, sub=False, indent=0):
            rows.append({"line": ("      " * indent) + line, "amount": amount,
                         "pct": _pct(amount, c["amount"]) if amount is not None and c["amount"] else None,
                         "_subtotal": sub})

        money_line("COLLECTIONS ON THIS SESSION'S BILLS (% = share of reconciled bill value)", None, True)
        money_line(f"Reconciled bill value ({c['bills']} bill(s), after returns)", c["amount"], indent=1)
        money_line("Cash Collected", c["cash"], indent=1)
        money_line("Cheques Received", c["cheque"], indent=1)
        if c["cheque_pending"]:
            money_line("(of which cheques not yet cleared)", c["cheque_pending"], indent=2)
        money_line("Shop Dues Added (credit)", c["due"], True)
        if c["old_cash"] or c["old_cheque"]:
            money_line("Also collected in this session against older bills — cash", c["old_cash"], indent=1)
            money_line("Also collected in this session against older bills — cheques", c["old_cheque"], indent=1)
        rows.append({"line": "", "amount": None, "pct": None, "_subtotal": False})
        add("ROUTE CASH HANDOVER (SR's physical cash — detail table below)", None, True)
        add("Expected Cash to Hand Over", ho.get("Expected Cash", 0), indent=1)
        add("Actual Cash Handed Over by SRs", ho.get("Actual Handed Over", 0), indent=1)
        add("Actual Cash Shortage", ho.get("Actual Cash Shortage", 0), indent=1)
        add("Charged to SR Salary (Staff & Payroll)", ho.get("Charged to SR Salary", 0), indent=1)
        add("Unrecovered Company Cash Variance", cash_var, True)
        summary = [("Gross Sales", gross, "money"), ("Returns", ret, "money"), ("Net Sales", net_sales, "money"),
                   ("Product Cost (GRN)", cogs, "money"), ("Session Expenses", total_ses, "money"),
                   ("Session Net Profit", np_after_ses, "money"), ("Cash Collected", c["cash"], "money"),
                   ("Cheques Received", c["cheque"], "money"), ("Shop Dues Added", c["due"], "money"),
                   ("Cash Shortage", ho.get("Actual Cash Shortage", 0), "money"),
                   ("Charged to SR Salary", ho.get("Charged to SR Salary", 0), "money")]
        note = ("Sales = bills of this session (cancelled excluded); write-offs and expenses = those recorded in this "
                "session (Session-Only Operating Expenses). Monthly overheads and bank-loan installments are NOT part "
                "of a session's profit. Collections: bounced cheques count as due. % = share of Net Sales.")
    else:
        add("3a. NET PROFIT after Session Expenses", np_after_ses, True)
        for cat, amt in over_cat.items():
            add(f"less {cat} (monthly overhead)", -_r(amt), indent=1)
        if not over_cat:
            add("less Monthly Overheads (none for fully covered months)", 0, indent=1)
        for x in salaries:
            when = f"paid {x['pay_date']}" if x["closed"] else "open — current figures"
            add(f"less Staff Salaries — {x['location']}, {x['staff']} staff (payroll {x['month']}, {when})",
                -_r(x["gross"]), indent=1)
        if not salaries:
            add("less Staff Salaries (no payroll for the full months of this period)", 0, indent=1)
        add("3. NET PROFIT (after all Operating Expenses, without Bank Loans)", np_after_exp, True)
        for ln, amt in by_loan.items():
            add(f"less Loan installment — {ln}", -_r(amt), indent=1)
            if late.get(ln):
                add(f"less Late payment penalty (bank fee) — {ln}", -_r(late[ln]), indent=1)
        if not by_loan:
            add("less Loan installments (none paid in this period)", 0, indent=1)
        add("4. FINAL NET PROFIT (after Expenses AND Loan Installments)", final, True)
        rows.append({"line": "", "amount": None, "pct": None, "_subtotal": False})
        add("MEMO (not in the profit above): Count Corrections — physical stocktake, net surplus (+) / deficit (−) "
            "at buying price · see Count Correction Report", cnt_memo, indent=0)
        for x in salaries:
            add(f"MEMO: Net salary {'paid' if x['closed'] else 'payable'} — {x['location']} (payroll {x['month']}: "
                "salaries − advances − staff loans − shortage deductions)", x["net"], indent=0)
        summary = [("Gross Route Sales", gross, "money"), ("Gross Product Profit", gp, "money"),
                   ("Net Profit (before Exp.)", np_before, "money"), ("Staff Salaries", total_sal, "money"),
                   ("After Expenses", np_after_exp, "money"), ("FINAL NET PROFIT", final, "money")]
        note = ("Sales = bills dated in the period (cancelled bills excluded). Buying cost is the GRN buying price of "
                "the kg the shops kept. Session expenses by expense date; loan installments by the date paid. "
                + exp_note + " Staff salaries = basic + bonuses of each full payroll month in the period (advances "
                "were part of that pay; shortage deductions are already counted as SR shortages recovered)."
                + sal_note + " % column = share of Net Sales.")
    if unreconciled:
        note += (f" ⚠ {unreconciled} bill(s) aren't route-reconciled yet, so their returns aren't known"
                 + (" and they aren't in the collections yet." if sid else "."))
    return {
        "columns": [("line", "Profit & Loss", "text", 430), ("amount", "Amount (Rs.)", "money", 160),
                    ("pct", "% of Net Sales", "pct", 120)],
        "rows": rows, "summary": summary, "note": note,
        "tables": [("Route Cash Handover & Shortages", handover)],
    }


def route_cash_handovers(f):
    return fd.handover_report(f)


def cash_bank_flow(f):
    return fd.cash_bank_flow(f["date_from"], f["date_to"])


def staff_loan_flows(f):
    """Staff Loan Disbursements (OUT) and Direct Repayments (IN) recorded in Finance."""
    rows = fd.get_cash_flows(f["date_from"], f["date_to"])
    out = [{"date": r["flow_date"], "no": r["flow_no"], "kind": r["kind_label"], "employee": r["party"],
            "loan": r["reference"], "method": r["method_label"],
            "out": r["amount"] if r["direction"] == "OUT" else 0.0, "in": r["amount"] if r["direction"] == "IN" else 0.0,
            "status": "Bounced cheque" if r["status"] == "BOUNCED" else "OK", "notes": r["notes"]} for r in rows]
    ok = [r for r in out if r["status"] == "OK"]
    T_out, T_in = _r(sum(r["out"] for r in ok)), _r(sum(r["in"] for r in ok))
    return {"columns": [("date", "Date", "date", 90), ("no", "Flow No.", "text", 85), ("kind", "Type", "text", 260),
                        ("employee", "Employee", "text", 160), ("loan", "Loan / Repayment", "text", 140),
                        ("method", "Payment Method", "text", 170), ("out", "Disbursed (Rs.)", "money", 115),
                        ("in", "Repaid (Rs.)", "money", 110), ("status", "Status", "text", 110),
                        ("notes", "Notes", "text", 180)],
            "rows": out,
            "summary": [("Movements", len(ok), "int"), ("Loans Disbursed", T_out, "money"),
                        ("Direct Repayments", T_in, "money"), ("Net Staff Loan Outflow", _r(T_out - T_in), "money")],
            "note": "Balance-sheet movements only: not operating expenses and not income. Installments deducted in "
                    "payroll are in Staff & Payroll › Employee Loans."}


# --------------------------------------------------------------------------- #
# Collections: Cash vs Cheque vs Due
# --------------------------------------------------------------------------- #
def collections(f):
    if f.get("session_id"):
        bills = fd.get_bills(route_id=f.get("route_id"), shop_id=f.get("shop_id"), session_id=f["session_id"])
    else:
        bills = fd.get_bills(f["date_from"], f["date_to"], f.get("route_id"), f.get("shop_id"))
    shops = OrderedDict()
    for b in sorted(bills, key=lambda b: (b["route"].lower(), b["shop"].lower())):
        s = shops.setdefault(b["shop_id"], {"shop": b["shop"], "route": b["route"], "bills": 0, "amount": 0.0,
                                            "cash": 0.0, "cheque": 0.0, "pending": 0.0, "due": 0.0})
        s["bills"] += 1
        for k, v in (("amount", b["amount"]), ("cash", b["paid_cash"]), ("cheque", b["paid_cheque"]),
                     ("pending", b["cheque_pending"]), ("due", b["due"])):
            s[k] += v
    rows = []
    for s in shops.values():
        for k in ("amount", "cash", "cheque", "pending", "due"):
            s[k] = _r(s[k])
        s["collected_pct"] = _pct(s["cash"] + s["cheque"], s["amount"])
        rows.append(s)
    t = {k: _r(sum(s[k] for s in rows)) for k in ("amount", "cash", "cheque", "pending", "due")}
    return {
        "columns": [("shop", "Shop", "text", 180), ("route", "Route", "text", 110), ("bills", "Bills", "int", 55),
                    ("amount", "Bill Amount", "money", 120), ("cash", "Cash", "money", 110),
                    ("cheque", "Cheque", "money", 110), ("pending", "of which Cheques Pending", "money", 150),
                    ("due", "Due (credit)", "money", 115), ("collected_pct", "Collected %", "pct", 90)],
        "rows": rows,
        "summary": [("Bill Amount", t["amount"], "money"), ("Cash", t["cash"], "money"),
                    ("Cheque", t["cheque"], "money"), ("Due", t["due"], "money"),
                    ("Collected %", _pct(t["cash"] + t["cheque"], t["amount"]) or 0, "pct")],
        "note": ("Finalized (route-reconciled) bills " + ("of the session" if f.get("session_id") else
                 "dated in the period") + ", after returns. Bounced cheques count as Due."),
    }


def receipts(f):
    rows = []
    for r in fd.get_shop_receipts():
        if f.get("session_id"):
            if r.get("session_id") != f["session_id"]:
                continue
        elif not (f["date_from"] <= r["receipt_date"] <= f["date_to"]):
            continue
        if f.get("shop_id") and r["shop_id"] != f["shop_id"]:
            continue
        r = dict(r)
        r["method_label"] = "Cash" if r["method"] == "CASH" else "Cheque"
        r["status_label"] = "Bounced" if r["status"] == "BOUNCED" else (r["cheque_status"] or "OK").title()
        rows.append(r)
    rows.sort(key=lambda r: (r["receipt_date"], r["receipt_no"]))
    ok = [r for r in rows if r["status"] == "OK"]
    return {
        "columns": [("receipt_date", "Date", "date", 92), ("receipt_no", "Receipt", "text", 95),
                    ("shop", "Shop", "text", 170), ("method_label", "Method", "text", 75),
                    ("cheque_no", "Cheque No.", "text", 95), ("bank", "Bank", "text", 90),
                    ("amount", "Amount (Rs.)", "money", 115), ("status_label", "Status", "text", 80),
                    ("applied", "Applied to Bills", "text", 230)],
        "rows": rows,
        "summary": [("Receipts", len(rows), "int"),
                    ("Cash Received", _r(sum(r["amount"] for r in ok if r["method"] == "CASH")), "money"),
                    ("Cheques Received", _r(sum(r["amount"] for r in ok if r["method"] == "CHEQUE")), "money"),
                    ("Bounced", _r(sum(r["amount"] for r in rows if r["status"] == "BOUNCED")), "money")],
        "note": "Every payment received from shops in the period.",
    }


# --------------------------------------------------------------------------- #
# Cheques (pending / cleared / bounced)
# --------------------------------------------------------------------------- #
def cheques(f):
    rows = []
    for d in ([f["cheque_dir"]] if f.get("cheque_dir") else ["IN", "OUT"]):
        for c in fd.get_cheques(d, f.get("cheque_status")):
            if f["date_from"] <= c["cheque_date"] <= f["date_to"]:
                c["dir_label"] = "Received" if d == "IN" else "Issued"
                c["countdown"] = (("DUE TODAY" if c["days_left"] == 0 else
                                   f'{-c["days_left"]} d overdue' if c["days_left"] < 0 else f'in {c["days_left"]} d')
                                  if c["status"] == "PENDING" else "")
                c["status_label"] = c["status"].title()
                rows.append(c)
    rows.sort(key=lambda c: (c["cheque_date"], c["dir_label"]))
    pend = [c for c in rows if c["status"] == "PENDING"]
    return {
        "columns": [("cheque_date", "Cheque Date", "date", 95), ("dir_label", "Type", "text", 80),
                    ("cheque_no", "Cheque No.", "text", 95), ("bank", "Bank", "text", 95),
                    ("party", "Shop / Payee", "text", 190), ("amount", "Amount (Rs.)", "money", 115),
                    ("status_label", "Status", "text", 80), ("countdown", "Countdown", "text", 105),
                    ("status_date", "Cleared/Bounced", "date", 110), ("for", "For", "text", 170)],
        "rows": rows,
        "summary": [("Cheques", len(rows), "int"),
                    ("Pending In", _r(sum(c["amount"] for c in pend if c["direction"] == "IN")), "money"),
                    ("Pending Out", _r(sum(c["amount"] for c in pend if c["direction"] == "OUT")), "money"),
                    ("Cleared", _r(sum(c["amount"] for c in rows if c["status"] == "CLEARED")), "money"),
                    ("Bounced", _r(sum(c["amount"] for c in rows if c["status"] == "BOUNCED")), "money")],
        "note": "Cheques whose cheque (maturity) date is in the period.",
    }


# --------------------------------------------------------------------------- #
# Supplier payment history
# --------------------------------------------------------------------------- #
def supplier_payments(f):
    rows = []
    for p in fd.get_supplier_payments(supplier_id=f.get("supplier_id")):
        if (p.get("session_id") == f["session_id"] if f.get("session_id")
                else f["date_from"] <= p["payment_date"] <= f["date_to"]):
            p = dict(p)
            p["method_label"] = "Cash" if p["method"] == "CASH" else "Cheque"
            p["status_label"] = "Bounced" if p["status"] == "BOUNCED" else (p["cheque_status"] or "OK").title()
            rows.append(p)
    rows.sort(key=lambda p: (p["payment_date"], p["payment_no"]))
    ok = [p for p in rows if p["status"] == "OK"]
    payable = fd.get_supplier_payables()
    if f.get("supplier_id"):
        payable = [s for s in payable if s["supplier_id"] == f["supplier_id"]]
    return {
        "columns": [("payment_date", "Date", "date", 92), ("payment_no", "Payment", "text", 95),
                    ("supplier", "Supplier", "text", 170), ("method_label", "Method", "text", 75),
                    ("cheque_no", "Cheque No.", "text", 95), ("bank", "Bank", "text", 90),
                    ("cheque_date", "Cheque Date", "date", 95), ("amount", "Amount (Rs.)", "money", 120),
                    ("status_label", "Status", "text", 80), ("applied", "Applied to GRNs", "text", 220)],
        "rows": rows,
        "summary": [("Payments", len(rows), "int"),
                    ("Paid in Cash", _r(sum(p["amount"] for p in ok if p["method"] == "CASH")), "money"),
                    ("Paid by Cheque", _r(sum(p["amount"] for p in ok if p["method"] == "CHEQUE")), "money"),
                    ("Bounced", _r(sum(p["amount"] for p in rows if p["status"] == "BOUNCED")), "money"),
                    ("Payable Due now", _r(sum(s["due"] for s in payable)), "money")],
        "note": "Payments made to suppliers in the period. 'Payable Due now' is today's balance.",
    }


# --------------------------------------------------------------------------- #
# Expenses
# --------------------------------------------------------------------------- #
def _alloc_label(e):
    if e["allocation"] == "SESSION":
        return f'Session {e["session_no"]}' if e.get("session_no") else "Session"
    return f'Overhead {fd.month_label(e["period_month"])}'


def expense_breakdown(f):
    ses_rows, over_rows, exp_note = _expenses_for(f)
    ex = ses_rows + over_rows
    cats = OrderedDict()
    for e in sorted(ex, key=lambda e: e["category"].lower()):
        c = cats.setdefault(e["category"], {"category": e["category"], "count": 0, "cash": 0.0, "cheque": 0.0,
                                             "bank": 0.0, "total": 0.0, "session_amt": 0.0, "overhead_amt": 0.0})
        c["count"] += 1
        c["session_amt" if e["allocation"] == "SESSION" else "overhead_amt"] += e["amount"]
        c[{"CASH": "cash", "CHEQUE": "cheque", "BANK": "bank"}[e["method"]]] += e["amount"]
        c["total"] += e["amount"]
    total = sum(c["total"] for c in cats.values())
    rows = []
    for c in cats.values():
        for k in ("cash", "cheque", "bank", "total", "session_amt", "overhead_amt"):
            c[k] = _r(c[k])
        c["share"] = _pct(c["total"], total)
        rows.append(c)
    rows.sort(key=lambda c: -c["total"])
    return {
        "columns": [("category", "Category", "text", 220), ("count", "Entries", "int", 70),
                    ("session_amt", "Session Exp.", "money", 115), ("overhead_amt", "Monthly Overhead", "money", 130),
                    ("cash", "Cash", "money", 115), ("cheque", "Cheque", "money", 115),
                    ("bank", "Bank Transfer", "money", 120), ("total", "Total (Rs.)", "money", 130),
                    ("share", "Share %", "pct", 80)],
        "rows": rows,
        "summary": [("Categories", len(rows), "int"), ("Entries", len(ex), "int"),
                    ("Session Expenses", _r(sum(e["amount"] for e in ses_rows)), "money"),
                    ("Monthly Overheads", _r(sum(e["amount"] for e in over_rows)), "money"),
                    ("Total Expenses", _r(total), "money")],
        "note": "Operating expenses by category, largest first. " + exp_note,
    }


def expense_list(f):
    ses_rows, over_rows, exp_note = _expenses_for(f)
    ex = ses_rows + over_rows
    for e in ex:
        e["method_label"] = fd.METHOD_LABEL.get(e["method"], e["method"])
        e["alloc_label"] = _alloc_label(e)
    ex.sort(key=lambda e: (e["expense_date"], e["expense_no"]))
    return {
        "columns": [("expense_date", "Date", "date", 92), ("expense_no", "Expense No.", "text", 100),
                    ("category", "Category", "text", 190), ("alloc_label", "Allocation", "text", 150),
                    ("amount", "Amount (Rs.)", "money", 120),
                    ("method_label", "Method", "text", 105), ("cheque_no", "Cheque No.", "text", 95),
                    ("notes", "Notes", "text", 240)],
        "rows": ex,
        "summary": [("Entries", len(ex), "int"),
                    ("Session Expenses", _r(sum(e["amount"] for e in ses_rows)), "money"),
                    ("Monthly Overheads", _r(sum(e["amount"] for e in over_rows)), "money"),
                    ("Total Expenses", _r(sum(e["amount"] for e in ex)), "money")],
        "note": exp_note,
    }


# --------------------------------------------------------------------------- #
# Loans
# --------------------------------------------------------------------------- #
def loan_schedules(f):
    rows = []
    loans = [l for l in fd.get_loans() if not f.get("loan_id") or l["id"] == f["loan_id"]]
    for l in loans:
        for s in fd.loan_schedule(l["id"]):
            if f["date_from"] <= s["due_date"] <= f["date_to"]:
                rows.append(s)
    rows.sort(key=lambda s: (s["due_date"], s["loan_no"]))
    return {
        "columns": [("due_date", "Due Date", "date", 95), ("loan_no", "Loan", "text", 70),
                    ("loan", "Bank / Loan", "text", 180), ("no", "Installment #", "int", 95),
                    ("penalty_start", "Penalty From", "date", 95), ("paid_date", "Paid Date", "date", 95),
                    ("installment", "Regular Installment (Rs.)", "money", 140),
                    ("late_fee", "Extra Late Fee Paid (Rs.)", "money", 140),
                    ("total_paid", "Total Paid (Rs.)", "money", 120),
                    ("accruing", "Late Fee Accruing (unpaid)", "money", 145), ("method", "Method", "text", 95),
                    ("balance", "Balance After", "money", 120), ("status", "Status", "text", 160)],
        "rows": rows,
        "summary": [("Installments", len(rows), "int"),
                    ("Scheduled", _r(sum(s["installment"] for s in rows)), "money"),
                    ("Paid (regular)", _r(sum(s["paid"] for s in rows)), "money"),
                    ("Extra Late Fees Paid", _r(sum(s["late_fee"] for s in rows)), "money"),
                    ("Late Fees Accruing Now", _r(sum(s["accruing"] for s in rows)), "money"),
                    ("Overdue", sum(1 for s in rows if s["status"].startswith("Overdue")), "int")],
        "note": "Installments falling due in the period. Late fee = the bank's penalty, frozen on the day the "
                "installment was marked paid; unpaid overdue installments show the fee accruing up to today. "
                "'Paid (Pre-System)' = paid before the software (no late fee, not in the cash flow).",
    }


def loan_summary(f):
    rows = [l for l in fd.get_loans() if not f.get("loan_id") or l["id"] == f["loan_id"]]
    for l in rows:
        l["pre"] = l["pre_system_count"]
    breakdown = []
    for l in rows:
        for s in fd.loan_schedule(l["id"]):
            if s["paid_date"]:
                breakdown.append({"loan": f'{l["loan_no"]} {l["name"]}', "no": s["no"], "due": s["due_date"],
                                  "paid": s["paid_date"], "inst": s["paid"], "late": s["late_fee"],
                                  "total": s["total_paid"], "status": s["status"]})
    TL = _r(sum(b["late"] for b in breakdown))
    if breakdown:
        breakdown.append({"loan": "TOTAL", "no": None, "inst": _r(sum(b["inst"] for b in breakdown)), "late": TL,
                          "total": _r(sum(b["total"] for b in breakdown)), "_subtotal": True})
    table = {"columns": [("loan", "Loan", "text", 200), ("no", "Installment #", "int", 95),
                         ("due", "Due Date", "date", 95), ("paid", "Paid Date", "date", 95),
                         ("inst", "Regular Installment (Rs.)", "money", 140),
                         ("late", "Extra Late Fee Paid (Rs.)", "money", 140), ("total", "Total Paid (Rs.)", "money", 120),
                         ("status", "Status", "text", 130)],
             "rows": breakdown,
             "summary": [("Installments paid", len([b for b in breakdown if not b.get("_subtotal")]), "int"),
                         ("Total Extra Paid Due to Late Penalties", TL, "money")]}
    return {
        "columns": [("loan_no", "Loan", "text", 70), ("name", "Bank / Loan", "text", 170),
                    ("principal", "Principal", "money", 115), ("installment", "Monthly", "money", 100),
                    ("months", "Months", "int", 62), ("total", "Total Payable", "money", 120),
                    ("interest", "Interest (Extra)", "money", 120), ("paid_count", "Paid", "int", 52),
                    ("pre", "of which Pre-System", "int", 110), ("remaining_months", "Left", "int", 52),
                    ("remaining_balance", "Remaining Balance", "money", 130), ("next_due", "Next Due", "date", 95),
                    ("late_fees_paid", "Total Extra Paid Due to Late Penalties", "money", 190),
                    ("late_fees_accruing", "Late Fee Accruing Now", "money", 130), ("rule_text", "Penalty Rule", "text", 300),
                    ("status", "Status", "text", 75)],
        "rows": rows,
        "summary": [("Loans", len(rows), "int"), ("Principal", _r(sum(l["principal"] for l in rows)), "money"),
                    ("Total Interest", _r(sum(l["interest"] for l in rows)), "money"),
                    ("Paid so far", _r(sum(l["paid_amount"] for l in rows)), "money"),
                    ("Remaining", _r(sum(l["remaining_balance"] for l in rows)), "money"),
                    ("Total Extra Paid Due to Late Penalties", _r(sum(l["late_fees_paid"] for l in rows)), "money"),
                    ("Late Fees Accruing Now", _r(sum(l["late_fees_accruing"] for l in rows)), "money")],
        "note": "All loans as of today (the date range doesn't apply). Late penalties are extra money paid to the bank "
                "on top of the regular installments (not part of the loan balance).",
        "tables": [("Installment breakdown — Due Date · Paid Date · Regular Installment · Extra Late Fee · Total Paid",
                    table)],
    }


REPORTS = OrderedDict([
    ("Session Financial Report", (profit_layers, {"dates", "session", "session_only", "route", "shop"})),
    ("Profit & Loss (Layered)", (profit_layers, {"dates", "session", "route", "shop"})),
    ("Collections: Cash vs Cheque vs Due", (collections, {"dates", "session", "route", "shop"})),
    ("Payments Received (Receipts)", (receipts, {"dates", "session", "shop"})),
    ("Unload Shrinkage & SR Shortages", (unload_loss_report, {"dates", "session", "route", "sr"})),
    ("Route Cash Handover & Shortages", (route_cash_handovers, {"dates", "session", "route", "sr"})),
    ("Cash & Bank Flow", (cash_bank_flow, {"dates"})),
    ("Staff Loan Disbursements & Repayments", (staff_loan_flows, {"dates"})),
    ("Cheques: Pending / Cleared / Bounced", (cheques, {"dates", "cheque_dir", "cheque_status"})),
    ("Supplier Payment History", (supplier_payments, {"dates", "session", "supplier"})),
    ("Expense Breakdown by Category", (expense_breakdown, {"dates", "session", "category", "allocation"})),
    ("Expense List", (expense_list, {"dates", "session", "category", "allocation"})),
    ("Loan Schedules", (loan_schedules, {"dates", "loan"})),
    ("Loan Summary", (loan_summary, {"loan"})),
])


def run(name, filters):
    """Run one report and keep only its essential columns (clean_report.ESSENTIAL)."""
    import clean_report
    return clean_report.trim(_run(name, filters), "fin", name)


def _run(name, filters):
    fn, used = REPORTS[name]
    f = dict(filters)
    for key, need in (("route_id", "route"), ("shop_id", "shop"), ("sr_id", "sr"), ("supplier_id", "supplier"),
                      ("category_id", "category"), ("loan_id", "loan"), ("allocation", "allocation"),
                      ("cheque_dir", "cheque_dir"), ("cheque_status", "cheque_status")):
        if need not in used:
            f.pop(key, None)            # a filter the report doesn't use must not affect it
    if "session_only" in used and not f.get("session_id"):
        raise db.ValidationError(f"'{name}' needs a session — pick one in 'Select Session'.")
    if f.get("session_id"):
        if "session" not in used:
            raise db.ValidationError(f"'{name}' isn't available per session — choose Daily, Monthly or Custom dates.")
        res = fn(f)
        res["header"] = db.session_header(f["session_id"])
        return res
    f.pop("session_id", None)
    if "dates" in used:
        for k in ("date_from", "date_to"):
            db._check_date(f.get(k))
        if f["date_from"] > f["date_to"]:
            raise db.ValidationError("'From' date is after the 'To' date.")
    return fn(f)
