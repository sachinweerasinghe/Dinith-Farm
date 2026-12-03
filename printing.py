"""PDF printouts: shop bills and the daily loading list.

PDFs are saved in  Printouts/<date>/  next to main.py, then opened in the
default PDF viewer (or sent straight to the printer with print_file()).
Requires:  pip install reportlab
"""

import os
import sys
import subprocess
from datetime import datetime

import database as db

from app_paths import PRINT_DIR  # noqa: E402

REPORTLAB_OK = False


def _load():
    """Import reportlab into this module (again after an in-app install)."""
    global REPORTLAB_OK, colors, A4, A5, mm, getSampleStyleSheet, ParagraphStyle
    global SimpleDocTemplate, Paragraph, Table, TableStyle, Spacer, PageBreak, KeepTogether
    import importlib
    importlib.invalidate_caches()
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, A5
    from reportlab.lib.units import mm
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.platypus import (SimpleDocTemplate, Paragraph, Table, TableStyle, Spacer,
                                    PageBreak, KeepTogether)
    REPORTLAB_OK = True


try:
    _load()
except ImportError:  # handled in the UI, which offers to install it
    pass

BRAND_HEX = "#B3261E"


class PrintError(Exception):
    pass


class MissingPackage(PrintError):
    """A Python package needed for this feature isn't installed."""
    def __init__(self, message, package):
        super().__init__(message)
        self.package = package


def _require():
    if not REPORTLAB_OK:
        try:
            _load()
            return
        except ImportError:
            pass
        raise MissingPackage("Printing needs the 'reportlab' package.\n\n"
                         "Open a terminal in the Dinith Farm folder and run:\n"
                         "    python -m pip install -r requirements.txt", "reportlab")


def _out_path(day, filename):
    folder = os.path.join(PRINT_DIR, day)
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, filename)


def _fmt_money(v):
    return f"{v:,.2f}"


def _fmt_kg(v):
    return f"{v:,.3f}"


_UNITS = {}


def _unit(row_or_pid):
    """A line's saved unit (unit_type_at_time) or the product's registry unit."""
    if isinstance(row_or_pid, dict):
        if row_or_pid.get("unit_type_at_time") or row_or_pid.get("unit_type"):
            return row_or_pid.get("unit_type_at_time") or row_or_pid.get("unit_type")
        pid = row_or_pid.get("product_id")
    else:
        pid = row_or_pid
    if pid not in _UNITS:
        _UNITS.clear()
        _UNITS.update(db.get_unit_map())
    return _UNITS.get(pid, db.UNIT_KG)


def _fmt_q(v, unit):
    """15.500 kg / 120 pkt"""
    return db.fmt_qty(v or 0, unit)


def _unit_total(rows, key):
    """'15.500 kg · 120 pkt' — never one mixed number."""
    return db.fmt_unit_totals(*db.split_unit_totals(rows, key, unit_of=_unit))


def _styles():
    ss = getSampleStyleSheet()
    return {
        "company": ParagraphStyle("company", parent=ss["Title"], fontSize=16, leading=19, spaceAfter=0,
                                  textColor=colors.HexColor(BRAND_HEX), alignment=0),
        "small": ParagraphStyle("small", parent=ss["Normal"], fontSize=8, leading=10),
        "normal": ParagraphStyle("normal", parent=ss["Normal"], fontSize=9, leading=11.5),
        "bold": ParagraphStyle("bold", parent=ss["Normal"], fontSize=9, leading=11.5, fontName="Helvetica-Bold"),
        "h1": ParagraphStyle("h1", parent=ss["Heading1"], fontSize=15, leading=18, spaceAfter=4),
        "h2": ParagraphStyle("h2", parent=ss["Heading2"], fontSize=12, leading=15, spaceBefore=6, spaceAfter=4,
                             textColor=colors.HexColor(BRAND_HEX)),
        "right": ParagraphStyle("right", parent=ss["Normal"], fontSize=9, leading=11.5, alignment=2),
    }


def _grid():
    """Common table style (built on demand so the app starts even without reportlab)."""
    return [
    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
    ("FONTSIZE", (0, 0), (-1, -1), 8.5),
    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F1E4E3")),
    ("LINEBELOW", (0, 0), (-1, 0), 0.8, colors.HexColor(BRAND_HEX)),
    ("LINEBELOW", (0, 1), (-1, -1), 0.25, colors.HexColor("#CCCCCC")),
    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ("TOPPADDING", (0, 0), (-1, -1), 3),
    ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
]


# --------------------------------------------------------------------------- #
# Shop bills
# --------------------------------------------------------------------------- #
def _bill_story(order, settings, st, width):
    story = []
    # header: company left, bill details right
    company = [Paragraph(settings["company_name"] or "Dinith Farm", st["company"])]
    for line in (settings["company_address"] or "").splitlines():
        if line.strip():
            company.append(Paragraph(line.strip(), st["small"]))
    if settings["company_phone"]:
        company.append(Paragraph(f"Tel: {settings['company_phone']}", st["small"]))
    info = [Paragraph("<b>INVOICE</b>", ParagraphStyle("inv", parent=st["right"], fontSize=13, leading=16)),
            Paragraph(f"<b>{order['bill_no']}</b>", st["right"]),
            Paragraph(f"Date: {order['order_date']}", st["right"])]
    head = Table([[company, info]], colWidths=[width * 0.62, width * 0.38])
    head.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                              ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    story += [head, Spacer(1, 3 * mm)]

    shop = db.get_shops(order["shop_code"])
    shop = next((s for s in shop if s["shop_code"] == order["shop_code"]), None)
    to_lines = [f"<b>Bill to:</b> {order['shop']} ({order['shop_code']})", f"Route: {order['route']}"]
    if shop:
        if shop["address"]:
            to_lines.append(shop["address"].replace("\n", ", "))
        if shop["owner_name"] or shop["phone"]:
            to_lines.append(f"{shop['owner_name']}  {shop['phone']}".strip())
    box = Table([[Paragraph("<br/>".join(to_lines), st["normal"])]], colWidths=[width])
    box.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#999999")),
                             ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#FAF6F5"))]))
    story += [box, Spacer(1, 3 * mm)]

    # items
    has_returns = any(i["returned_kg"] for i in order["items"])
    head_row = ["#", "Item", "Qty", "Price", "Discount", "Amount"]
    rows = [head_row]
    for n, it in enumerate(order["items"], 1):
        disc = ""
        if it["discount_amount"]:
            disc = (f"{it['discount_pct']:g}%" if it["discount_pct"] is not None else "") + \
                   (" " if it["discount_pct"] is not None else "") + _fmt_money(it["discount_amount"])
        rows.append([n, Paragraph(f"{it['name']}<br/><font size=7 color='#777777'>{it['product_id']}</font>",
                                  st["normal"]),
                     _fmt_q(it["quantity_kg"], _unit(it)),
                     f'{_fmt_money(it["unit_price"])} /{db.unit_abbr(_unit(it))}', disc.strip(),
                     _fmt_money(it["line_total"])])
    cw = [0.06, 0.34, 0.15, 0.14, 0.15, 0.16]
    t = Table(rows, colWidths=[width * c for c in cw], repeatRows=1)
    t.setStyle(TableStyle(_grid() + [("ALIGN", (2, 0), (-1, -1), "RIGHT"), ("ALIGN", (0, 0), (0, -1), "CENTER")]))
    story += [t, Spacer(1, 1 * mm)]
    kg_t, pkt_t = db.split_unit_totals(order["items"], "quantity_kg", unit_of=_unit)
    qty_line = []
    if kg_t or not pkt_t:
        qty_line.append(f"Total Weight: <b>{_fmt_q(kg_t, db.UNIT_KG)}</b>")
    if pkt_t:
        qty_line.append(f"Total Packets: <b>{_fmt_q(pkt_t, db.UNIT_PACKET)}</b>")
    story += [Paragraph(" &nbsp;&nbsp;·&nbsp;&nbsp; ".join(qty_line), st["small"]), Spacer(1, 2 * mm)]

    # returns
    if has_returns:
        rrows = [["Returned item", "Qty", "Value"]]
        for it in order["items"]:
            if it["returned_kg"]:
                rrows.append([it["name"], _fmt_q(it["returned_kg"], _unit(it)), "-" + _fmt_money(it["returned_value"])])
        rt = Table(rrows, colWidths=[width * 0.55, width * 0.2, width * 0.25])
        rt.setStyle(TableStyle(_grid() + [("ALIGN", (1, 0), (-1, -1), "RIGHT")]))
        story += [Paragraph("Returns", st["bold"]), rt, Spacer(1, 2 * mm)]

    # totals
    sub = order.get("subtotal")
    sub = sub if sub is not None else order["net_total"]
    bdisc = order.get("overall_bill_discount") or 0
    tot = [["Gross", _fmt_money(order["gross_total"])],
           ["Item Discounts", "-" + _fmt_money(order["discount_total"])],
           ["Subtotal (after item discounts)", _fmt_money(sub)]]
    if bdisc:
        label = (f"Bill Discount ({order['bill_disc_value']:g}%)" if order.get("bill_disc_type") == "PCT"
                 else "Bill Discount")
        tot.append([label, "-" + _fmt_money(bdisc)])
    tot.append(["Net Bill Total", _fmt_money(order["net_total"])])
    net_row = len(tot) - 1
    if has_returns:
        tot += [["Less Returns", "-" + _fmt_money(order["returned_value"])],
                ["Amount Due", _fmt_money(order["final_total"])]]
    tt = Table(tot, colWidths=[width * 0.36, width * 0.2], hAlign="RIGHT")
    style = [("ALIGN", (1, 0), (1, -1), "RIGHT"), ("FONTSIZE", (0, 0), (-1, -1), 9),
             ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
             ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"), ("FONTSIZE", (0, -1), (-1, -1), 11),
             ("LINEABOVE", (0, -1), (-1, -1), 0.8, colors.black)]
    if has_returns:
        style.append(("FONTNAME", (0, net_row), (-1, net_row), "Helvetica-Bold"))
    tt.setStyle(TableStyle(style))
    story += [tt]

    if order["status"] == "CANCELLED":
        story += [Spacer(1, 3 * mm), Paragraph("<font color='#C62828' size=14><b>*** CANCELLED ***</b></font>",
                                               st["normal"])]
    if order["notes"]:
        story += [Spacer(1, 2 * mm), Paragraph(f"<i>Note: {order['notes']}</i>", st["small"])]

    # signatures + footer
    sig = Table([["......................................", "......................................"],
                 ["Customer signature", "Sales Rep"]], colWidths=[width / 2, width / 2])
    sig.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 8), ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                             ("TOPPADDING", (0, 0), (-1, 0), 14)]))
    story += [Spacer(1, 4 * mm), KeepTogether([sig])]
    if settings["bill_footer"]:
        story += [Spacer(1, 2 * mm), Paragraph(f"<para alignment='center'>{settings['bill_footer']}</para>",
                                               st["small"])]
    return story


def build_bills_pdf(order_ids, filename=None):
    """One PDF with each bill on its own page. Returns the file path."""
    _require()
    if not order_ids:
        raise PrintError("No bills to print.")
    settings = db.get_settings()
    page = A4 if settings["bill_paper"] == "A4" else A5
    orders = [db.get_sales_order(int(i)) for i in order_ids]
    orders = [o for o in orders if o]
    if not orders:
        raise PrintError("Those bills no longer exist.")
    day = orders[0]["order_date"]
    if not filename:
        filename = f"{orders[0]['bill_no']}.pdf" if len(orders) == 1 else \
            f"Bills_{day}_{datetime.now():%H%M%S}.pdf"
    path = _out_path(day, filename)
    margin = 10 * mm
    doc = SimpleDocTemplate(path, pagesize=page, leftMargin=margin, rightMargin=margin,
                            topMargin=margin, bottomMargin=margin,
                            title=f"{settings['company_name']} bills", author=settings["company_name"])
    width = page[0] - 2 * margin
    st = _styles()
    story = []
    for n, o in enumerate(orders):
        if n:
            story.append(PageBreak())
        story += _bill_story(o, settings, st, width)
    try:
        doc.build(story)
    except PermissionError:
        raise PrintError(f"Can't write {os.path.basename(path)} — is it open in another program? Close it and try again.")
    return path


# --------------------------------------------------------------------------- #
# Loading list
# --------------------------------------------------------------------------- #
def build_loading_pdf(order_date=None, route_id=None, route_name=None, session_id=None, session_no=None,
                      only_open=False, lines=None):
    """Loading list for a session (and optionally one day / one route). Pass `lines` to print exactly
    what is on screen."""
    _require()
    if lines is None:
        lines = db.get_loading_lines(order_date, route_id, session_id=session_id)
        if only_open:
            lines = [l for l in lines if l["status"] == "OPEN"]
    if not lines:
        raise PrintError("No bills for this session/date/route.")
    routes = db.summarise_loading(lines)
    settings = db.get_settings()
    suffix = (route_name or "AllRoutes").replace(" ", "_").replace("/", "-")
    tag = "_".join(x for x in (session_no, order_date) if x) or datetime.now().strftime("%Y-%m-%d")
    path = _out_path(datetime.now().strftime("%Y-%m-%d"), f"LoadingList_{tag}_{suffix}.pdf")
    dates = sorted({l["order_date"] for l in lines if l.get("order_date")})
    span = order_date or (dates[0] if len(dates) == 1 else f"{dates[0]} to {dates[-1]}" if dates else "")
    margin = 12 * mm
    doc = SimpleDocTemplate(path, pagesize=A4, leftMargin=margin, rightMargin=margin,
                            topMargin=margin, bottomMargin=margin, title=f"Loading list {tag}")
    width = A4[0] - 2 * margin
    st = _styles()
    printed = f"Printed {datetime.now():%Y-%m-%d %H:%M}"
    story = []

    def header(title):
        return [Paragraph(f"{settings['company_name']} — {title}", st["h1"]),
                Paragraph((f"Session: <b>{session_no}</b> &nbsp;&nbsp; " if session_no else "")
                          + f"Bill date(s): <b>{span}</b> &nbsp;&nbsp; {printed}", st["small"]), Spacer(1, 3 * mm)]

    # grand summary when more than one route
    if len(routes) > 1:
        story += header("Loading List (All Routes)")
        products = {}
        for r in routes.values():
            for p in r["products"]:
                g = products.setdefault(p["product_id"], {"product": p["product"], "category": p["category"],
                                                          "per_route": {}, "total": 0.0})
                g["per_route"][r["route"]] = p["quantity_kg"]
                g["total"] = round(g["total"] + p["quantity_kg"], 3)
        rnames = list(routes)
        rows = [["ID", "Product"] + rnames + ["Total"]]
        for pid in sorted(products):
            g = products[pid]
            u = _unit(pid)
            rows.append([pid, g["product"]] + [_fmt_q(g["per_route"][r], u) if r in g["per_route"] else "—"
                                               for r in rnames] + [_fmt_q(g["total"], u)])
        all_p = [p for r in routes.values() for p in r["products"]]
        rows.append(["", "TOTAL"] + [_unit_total(routes[r]["products"], "quantity_kg") for r in rnames]
                    + [_unit_total(all_p, "quantity_kg")])
        fixed = 0.10 + 0.24 + 0.13
        each = (1 - fixed) / max(len(rnames), 1)
        cw = [0.10, 0.24] + [each] * len(rnames) + [0.13]
        t = Table(rows, colWidths=[width * c for c in cw], repeatRows=1)
        t.setStyle(TableStyle(_grid() + [("ALIGN", (2, 0), (-1, -1), "RIGHT"),
                                      ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                                      ("LINEABOVE", (0, -1), (-1, -1), 0.8, colors.black)]))
        story += [Paragraph("Store summary — total to pick per product", st["h2"]), t]

    for n, r in enumerate(routes.values()):
        if story:
            story.append(PageBreak())
        story += header(f"Loading List · {r['route']}")
        story.append(Paragraph(
            f"Route <b>{r['route']}</b> ({r['route_code']}) &nbsp;·&nbsp; {len(r['bills'])} bill(s) &nbsp;·&nbsp; "
            f"{len(r['shops'])} drop(s) &nbsp;·&nbsp; <b>{_unit_total(r['products'], 'quantity_kg')}</b> &nbsp;·&nbsp; "
            f"value Rs. {_fmt_money(r['total_value'])}", st["normal"]))
        rows = [["#", "ID", "Product", "Category", "Shops", "Total", "Loaded"]]
        for i, p in enumerate(r["products"], 1):
            rows.append([i, p["product_id"], p["product"], p["category"], len(p["shops"]),
                         _fmt_q(p["quantity_kg"], _unit(p)), ""])
        rows.append(["", "", "TOTAL", "", "", _unit_total(r["products"], "quantity_kg"), ""])
        cw = [0.05, 0.09, 0.32, 0.15, 0.08, 0.14, 0.17]
        t = Table(rows, colWidths=[width * c for c in cw], repeatRows=1)
        t.setStyle(TableStyle(_grid() + [("ALIGN", (4, 0), (5, -1), "RIGHT"), ("ALIGN", (0, 0), (0, -1), "CENTER"),
                                      ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                                      ("FONTSIZE", (5, 1), (5, -1), 10),
                                      ("LINEABOVE", (0, -1), (-1, -1), 0.8, colors.black),
                                      ("GRID", (6, 1), (6, -2), 0.4, colors.HexColor("#999999"))]))
        story += [Paragraph("Products to load", st["h2"]), t]

        # shop-wise breakdown (for the sales rep's deliveries)
        rows = [["Shop", "Bill", "Product", "Qty"]]
        spans = []
        for (shop, bill), items in r["shops"].items():
            start = len(rows)
            for k, it in enumerate(items):
                rows.append([shop if k == 0 else "", bill if k == 0 else "",
                             f"{it['product_id']}  {it['product']}", _fmt_q(it["quantity_kg"], _unit(it))])
            spans.append((start, len(rows) - 1))
        cw = [0.30, 0.15, 0.40, 0.15]
        t = Table(rows, colWidths=[width * c for c in cw], repeatRows=1)
        style = _grid() + [("ALIGN", (3, 0), (3, -1), "RIGHT")]
        for a, b in spans:
            style.append(("LINEBELOW", (0, b), (-1, b), 0.8, colors.HexColor("#888888")))
            style.append(("VALIGN", (0, a), (1, b), "TOP"))
        t.setStyle(TableStyle(style))
        story += [Spacer(1, 3 * mm), Paragraph("Delivery breakdown by shop", st["h2"]), t,
                  Spacer(1, 8 * mm),
                  Table([["......................................"] * 3, ["Storekeeper", "Driver", "Sales Rep"]],
                        colWidths=[width / 3] * 3,
                        style=[("ALIGN", (0, 0), (-1, -1), "CENTER"), ("FONTSIZE", (0, 0), (-1, -1), 8)])]
    try:
        doc.build(story)
    except PermissionError:
        raise PrintError(f"Can't write {os.path.basename(path)} — is it open in another program? Close it and try again.")
    return path


# --------------------------------------------------------------------------- #
# Ex-van: Storekeeper Loading Sheet (one lorry load) and Route Unload sheet
# --------------------------------------------------------------------------- #
def _signatures(width, who=("Storekeeper", "Driver", "Sales Rep")):
    return Table([["......................................"] * len(who), list(who)],
                 colWidths=[width / len(who)] * len(who),
                 style=[("ALIGN", (0, 0), (-1, -1), "CENTER"), ("FONTSIZE", (0, 0), (-1, -1), 8)])


def build_lorry_load_pdf(load_id):
    """Storekeeper Loading Sheet for one lorry load (initial or top-up)."""
    _require()
    l = db.get_lorry_load(load_id)
    if not l:
        raise PrintError("That lorry load no longer exists.")
    settings = db.get_settings()
    path = _out_path(l["load_date"], f"LoadingSheet_{l['load_no']}_{l['route'].replace(' ', '_').replace('/', '-')}.pdf")
    margin = 14 * mm
    doc = SimpleDocTemplate(path, pagesize=A4, leftMargin=margin, rightMargin=margin, topMargin=margin,
                            bottomMargin=margin, title=f"Loading sheet {l['load_no']}")
    width = A4[0] - 2 * margin
    st = _styles()
    kind = {"INITIAL": "Initial Load", "TOPUP": "Top-Up Load", "MIGRATED": "Automatic load"}[l["load_type"]]
    story = [Paragraph(f"{settings['company_name']} — Storekeeper Loading Sheet", st["h1"]),
             Paragraph(f"<b>{l['load_no']}</b> · {kind} &nbsp;&nbsp; Session <b>{l['session_no']}</b> &nbsp;&nbsp; "
                       f"Date {l['load_date']} &nbsp;&nbsp; Printed {datetime.now():%Y-%m-%d %H:%M}", st["small"]),
             Spacer(1, 3 * mm),
             Paragraph(f"Route <b>{l['route']}</b> ({l['route_code']}) &nbsp;·&nbsp; Sales Rep <b>{l['sr'] or '—'}</b>"
                       f" &nbsp;·&nbsp; <b>{_unit_total(l['items'], 'quantity_kg')}</b>", st["normal"])]
    if l["notes"]:
        story.append(Paragraph(f"Notes: {l['notes']}", st["small"]))
    rows = [["#", "ID", "Product", "Category", "Qty", "Checked"]]
    for i, it in enumerate(l["items"], 1):
        rows.append([i, it["product_id"], it["name"], it["category"], _fmt_q(it["quantity_kg"], _unit(it)), ""])
    rows.append(["", "", "TOTAL", "", _unit_total(l["items"], "quantity_kg"), ""])
    t = Table(rows, colWidths=[width * c for c in (0.06, 0.11, 0.36, 0.17, 0.15, 0.15)], repeatRows=1)
    t.setStyle(TableStyle(_grid() + [("ALIGN", (4, 0), (4, -1), "RIGHT"), ("ALIGN", (0, 0), (0, -1), "CENTER"),
                                     ("FONTSIZE", (4, 1), (4, -1), 10.5),
                                     ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                                     ("LINEABOVE", (0, -1), (-1, -1), 0.8, colors.black),
                                     ("GRID", (5, 1), (5, -2), 0.4, colors.HexColor("#999999"))]))
    story += [Paragraph("Products to load onto the lorry", st["h2"]), t, Spacer(1, 12 * mm), _signatures(width)]
    try:
        doc.build(story)
    except PermissionError:
        raise PrintError(f"Can't write {os.path.basename(path)} — is it open in another program? Close it and try again.")
    return path


def build_unload_pdf(trip_id):
    """Route Unload sheet: loaded / sold / unloaded per product for a closed route."""
    _require()
    trip = next((t for t in db.get_closed_trips() if t["id"] == trip_id), None)
    if not trip:
        raise PrintError("That route isn't closed yet.")
    items = db.get_unload_items(trip_id)
    settings = db.get_settings()
    path = _out_path(trip["closed_at"][:10], f"RouteUnload_{trip['unload_no']}_{trip['route'].replace(' ', '_')}.pdf")
    margin = 14 * mm
    doc = SimpleDocTemplate(path, pagesize=A4, leftMargin=margin, rightMargin=margin, topMargin=margin,
                            bottomMargin=margin, title=f"Route unload {trip['unload_no']}")
    width = A4[0] - 2 * margin
    st = _styles()
    story = [Paragraph(f"{settings['company_name']} — Route Unload &amp; Close", st["h1"]),
             Paragraph(f"<b>{trip['unload_no']}</b> &nbsp;&nbsp; Session <b>{trip['session_no']}</b> &nbsp;&nbsp; "
                       f"Closed {trip['closed_at'][:16]} &nbsp;&nbsp; Printed {datetime.now():%Y-%m-%d %H:%M}",
                       st["small"]), Spacer(1, 3 * mm),
             Paragraph(f"Route <b>{trip['route']}</b> &nbsp;·&nbsp; Sales Rep <b>{trip['sr'] or '—'}</b> &nbsp;·&nbsp; "
                       f"{trip['bills']} bill(s), Rs. {_fmt_money(trip['billed'])}", st["normal"])]
    def v(it, k, fallback=None):
        x = it.get(k)
        return x if x is not None else (it.get(fallback) if fallback else 0)
    rows = [["ID", "Product", "Loaded", "Sold", "Expected", "Actual", "Shrinkage", "SR Short."]]
    for it in items:
        q = lambda x, _u=_unit(it): _fmt_q(x, _u)
        rows.append([it["product_id"], it["product"], q(it["loaded_kg"]), q(it["sold_kg"]),
                     q(v(it, "expected_kg", "unload_kg")), q(v(it, "actual_kg", "unload_kg")),
                     q(v(it, "shrink_kg")), q(v(it, "shortage_kg"))])
    rows.append(["", "TOTAL"] + [db.fmt_unit_totals(*db.split_unit_totals(
        [{"q": v(i, k, f), "u": _unit(i)} for i in items], "q", "u")).replace(" · ", "\n") for k, f in
        (("loaded_kg", None), ("sold_kg", None), ("expected_kg", "unload_kg"),
         ("actual_kg", "unload_kg"), ("shrink_kg", None), ("shortage_kg", None))])
    t = Table(rows, colWidths=[width * c for c in (0.09, 0.23, 0.11, 0.11, 0.12, 0.12, 0.11, 0.11)], repeatRows=1)
    t.setStyle(TableStyle(_grid() + [("ALIGN", (2, 0), (-1, -1), "RIGHT"), ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                                     ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                                     ("LINEABOVE", (0, -1), (-1, -1), 0.8, colors.black)]))
    if trip.get("shortage_kg"):
        story.append(Paragraph(f"SR Shortage charged to <b>{trip['sr'] or 'Unassigned'}</b>: "
                               f"{db.fmt_unit_totals(trip['shortage_kg'] - trip.get('shortage_pkt', 0), trip.get('shortage_pkt', 0))} = Rs. {_fmt_money(trip['shortage_value'])} "
                               f"(at selling price)", st["normal"]))
    if trip.get("shrink_kg"):
        story.append(Paragraph(f"Allowed shrinkage ({trip.get('rule_text') or ''}): {db.fmt_unit_totals(trip['shrink_kg'] - trip.get('shrink_pkt', 0), trip.get('shrink_pkt', 0))} = "
                               f"Rs. {_fmt_money(trip['shrink_value'])} (at buying price)", st["small"]))
    story += [Paragraph("Lorry stock returned to the Main Warehouse (Actual = weighed on the warehouse scale; "
                        "packet items counted in whole packets)",
                        st["h2"]), t, Spacer(1, 12 * mm),
              _signatures(width)]
    try:
        doc.build(story)
    except PermissionError:
        raise PrintError(f"Can't write {os.path.basename(path)} — is it open in another program? Close it and try again.")
    return path


# --------------------------------------------------------------------------- #
# Open / print
# --------------------------------------------------------------------------- #
def open_file(path):
    """Open the PDF in the default viewer (the user can print from there)."""
    if sys.platform.startswith("win"):
        os.startfile(path)  # noqa: S606 (Windows only)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


def print_file(path):
    """Send straight to the default printer when the PDF app supports it,
    otherwise open the PDF so the user can press Ctrl+P. Returns True if sent directly."""
    if sys.platform.startswith("win"):
        try:
            os.startfile(path, "print")  # noqa: S606
            return True
        except OSError:
            pass
    open_file(path)
    return False
