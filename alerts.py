"""Alert Center data: everything the Top Notification Bar and the Alert Center window show.

All functions read live from SQLite (via database / finance_db) — nothing is cached.

    cheque_alerts()   uncleared cheques (received and issued), sorted by maturity, with countdowns
    stock_alerts()    products OUT OF STOCK (0 kg) or LOW STOCK (below their Low Stock Alert Level)
    shop_due_alerts() unpaid shop bills with age in days (red when older than 'Credit Warning Days')
    supplier_alerts() unpaid / part-paid supplier GRNs with age in days and amount still payable
    route_alerts()    lorries out in the active session (flagged when out for over 24 hours)
    loan_alerts()     bank-loan installments overdue or due within the next 5 days
    summary()         the counts for the badges
"""

from datetime import date, datetime

import database as db
import finance_db as fd

ROUTE_HOURS = 24        # a lorry out longer than this is flagged
LOAN_DAYS = 5           # installments due within this many days are listed


def _int_setting(key, default):
    try:
        return max(int(float(db.get_settings().get(key, default))), 0)
    except (TypeError, ValueError):
        return default


def credit_warn_days():
    return _int_setting("credit_warn_days", 14)


def cheque_soon_days():
    return _int_setting("cheque_soon_days", 3)


def countdown(days):
    if days == 0:
        return "Due Today"
    if days < 0:
        return f"{-days} Day{'s' if days != -1 else ''} Overdue"
    return f"In {days} Day{'s' if days != 1 else ''}"


def _age(day):
    try:
        return (date.today() - date.fromisoformat(day[:10])).days
    except (TypeError, ValueError):
        return 0


# --------------------------------------------------------------------------- #
def cheque_alerts():
    soon = cheque_soon_days()
    rows = []
    for direction, label in (("IN", "Received (customer)"), ("OUT", "Issued (supplier)")):
        for c in fd.get_cheques(direction, status="PENDING"):
            d = c["days_left"]
            level = "red" if d < 0 or d == 0 else ("amber" if d <= soon else "")
            rows.append({"id": c["id"], "direction": direction, "type": label, "cheque_no": c["cheque_no"],
                         "bank": c.get("bank") or "", "party": (c.get("shop") if direction == "IN" else
                                                                 c.get("supplier")) or c.get("payee") or "—",
                         "amount": c["amount"], "cheque_date": c["cheque_date"], "days_left": d,
                         "countdown": countdown(d), "level": level})
    rows.sort(key=lambda r: (r["cheque_date"], r["cheque_no"]))
    return rows


def stock_alerts():
    stock = {s["product_id"]: s["quantity_kg"] for s in db.get_stock()}
    rows = []
    for p in db.get_products():
        q = round(stock.get(p["product_id"], 0.0), 3)
        level = p.get("low_stock_kg", 20) or 0
        if q <= 0.0005:
            status, lv = "OUT OF STOCK", "red"
        elif q < level:
            status, lv = "LOW STOCK", "amber"
        else:
            continue
        rows.append({"product_id": p["product_id"], "product": p["name"], "category": p["category"],
                     "stock_kg": q, "alert_kg": level, "short_kg": round(max(level - q, 0), 3),
                     "status": status, "level": lv})
    rows.sort(key=lambda r: (r["level"] != "red", r["stock_kg"], r["product_id"]))
    return rows


def shop_due_alerts():
    warn = credit_warn_days()
    rows = []
    for b in fd.get_bills():
        if b["due"] <= fd.EPS:
            continue
        age = _age(b["order_date"])
        rows.append({"id": b["id"], "bill_no": b["bill_no"], "shop": b["shop"], "shop_code": b["shop_code"],
                     "route": b["route"], "order_date": b["order_date"], "amount": b["amount"], "due": b["due"],
                     "age": age, "age_text": f"{age} day{'s' if age != 1 else ''} old",
                     "level": "red" if age > warn else ""})
    rows.sort(key=lambda r: (-r["age"], r["shop"].lower()))
    return rows


def supplier_alerts():
    rows = []
    for g in fd.get_grns():
        if g["due"] <= fd.EPS:
            continue
        age = _age(g["invoice_date"])
        rows.append({"id": g["id"], "grn_no": g["grn_no"], "supplier": g["supplier"],
                     "invoice_no": g.get("supplier_invoice_no") or "", "invoice_date": g["invoice_date"],
                     "total": g["total_amount"], "paid": g["paid"], "due": g["due"], "age": age,
                     "age_text": f"{age} day{'s' if age != 1 else ''} old",
                     "level": "red" if age > credit_warn_days() else ("amber" if g["paid"] > fd.EPS else "")})
    rows.sort(key=lambda r: -r["age"])
    return rows


def route_alerts():
    rows = []
    now = datetime.now()
    for t in db.get_route_trips(status="LOADED"):
        try:
            hours = (now - datetime.fromisoformat(t["opened_at"])).total_seconds() / 3600
        except ValueError:
            hours = 0
        rows.append({"route_id": t["route_id"], "route": t["route"], "sr": t["sr"] or "—",
                     "opened_at": t["opened_at"][:16], "hours": round(hours, 1),
                     "out_text": (f"{int(hours // 24)} day(s) {int(hours % 24)} h" if hours >= 24
                                  else f"{int(hours)} h {int((hours % 1) * 60)} min"),
                     "bills": t["bills"], "loaded_kg": t["loaded_kg"], "remaining_kg": t["remaining_kg"],
                     "loaded_pkt": t.get("loaded_pkt", 0), "remaining_pkt": t.get("remaining_pkt", 0),
                     "level": "red" if hours > ROUTE_HOURS else ""})
    rows.sort(key=lambda r: -r["hours"])
    return rows


def loan_alerts():
    rows = []
    today = date.today()
    for l in fd.get_loans():
        if not l.get("next_due"):
            continue
        d = (date.fromisoformat(l["next_due"]) - today).days
        if d > LOAN_DAYS:
            continue
        late = l.get("late_fees_accruing") or 0
        rows.append({"id": l["id"], "loan_no": l["loan_no"], "loan": l["name"], "bank": l.get("bank") or "",
                     "installment_no": l["next_no"], "due_date": l["next_due"],
                     "amount": round(l["installment"] + late, 2), "late_fee": late,
                     "days_left": d, "countdown": countdown(d) + (f" · late fee Rs. {late:,.2f} accruing" if late else ""),
                     "level": "red" if d <= 0 else "amber"})
    rows.sort(key=lambda r: r["due_date"])
    return rows


def summary():
    """Counts for the notification badges."""
    chq = cheque_alerts()
    soon = cheque_soon_days()
    stock = stock_alerts()
    dues = shop_due_alerts()
    sup = supplier_alerts()
    routes = route_alerts()
    loans = loan_alerts()
    return {
        "cheque_soon": sum(1 for c in chq if 0 <= c["days_left"] <= soon),
        "cheque_overdue": sum(1 for c in chq if c["days_left"] < 0),
        "stock_out": sum(1 for s in stock if s["level"] == "red"),
        "stock_low": sum(1 for s in stock if s["level"] == "amber"),
        "dues_overdue": sum(1 for d in dues if d["level"] == "red"),
        "dues_all": len(dues),
        "supplier_pending": len(sup),
        "routes_open": len(routes),
        "routes_late": sum(1 for r in routes if r["level"] == "red"),
        "loans_due": len(loans),
        "loans_overdue": sum(1 for l in loans if l["level"] == "red"),
    }
