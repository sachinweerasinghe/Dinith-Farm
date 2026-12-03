"""Employee payslips (PDF, one A5 page per employee) for Staff & Payroll.

Saved in Printouts/Payroll/<YYYY-MM>/ and opened in the default PDF viewer.
"""

import os
from datetime import datetime

import database as db
import payroll_db as pdb
import payroll_daily as pdd
import printing as pr


def build_payslips_pdf(month, employee_ids=None):
    pr._require()
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A5
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Table, TableStyle, Spacer, PageBreak

    rows = pdb.compute_payroll(month)
    if employee_ids:
        rows = [r for r in rows if r["employee_id"] in set(employee_ids)]
    if not rows:
        raise pr.PrintError("No employees to print.")
    status = pdb.month_status(month)
    settings = db.get_settings()
    folder = os.path.join(pr.PRINT_DIR, "Payroll", month)
    os.makedirs(folder, exist_ok=True)
    name = f"Payslip_{month}_{rows[0]['emp_code']}.pdf" if len(rows) == 1 else f"Payslips_{month}_all.pdf"
    path = os.path.join(folder, name)
    margin = 11 * mm
    doc = SimpleDocTemplate(path, pagesize=A5, leftMargin=margin, rightMargin=margin, topMargin=margin,
                            bottomMargin=margin, title=f"Payslips {month}")
    width = A5[0] - 2 * margin
    st = pr._styles()
    m = pr._fmt_money
    story = []
    for n, r in enumerate(rows):
        if n:
            story.append(PageBreak())
        story += [Paragraph(settings["company_name"] or "Dinith Farm", st["company"]),
                  Paragraph(" · ".join(x for x in (settings.get("company_address", ""), settings.get("company_phone", "")) if x),
                            st["small"]),
                  Spacer(1, 2 * mm),
                  Paragraph(f"PAYSLIP — {datetime.strptime(month, '%Y-%m'):%B %Y}", st["h1"]),
                  Paragraph(("Final (payroll month closed)" if status == "CLOSED" else "Provisional — month still open")
                            + f" · printed {datetime.now():%Y-%m-%d %H:%M}", st["small"]),
                  Spacer(1, 3 * mm)]
        info = [["Employee ID", r["emp_code"], "Position", r["position"]],
                ["Name", r["name"], "Location", r["location"]]]
        if r.get("nic") or r.get("sr_code"):
            info.append(["NIC", r.get("nic") or "—", "SR Code", r.get("sr_code") or "—"])
        t = Table(info, colWidths=[width * c for c in (0.18, 0.32, 0.17, 0.33)])
        t.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 8.5), ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
                               ("FONTNAME", (2, 0), (2, -1), "Helvetica-Bold"),
                               ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#999999")),
                               ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F7F7F7"))]))
        story += [t, Spacer(1, 3 * mm)]

        lines = [["Description", "Rs."]]
        if r["base"]:                                   # only months closed before daily-rate payroll
            lines.append(["Base Monthly Salary", m(r["base"])])
        di = r.get("daily_items", [])
        rates = sorted({x["rate"] for x in di})
        full = sum(1 for x in di if x.get("fraction", 1.0) >= 1.0)
        half = len(di) - full
        came = round(sum(x.get("fraction", 1.0) for x in di), 2)
        days_txt = (f"{full} Present + {half} Half Day = {pdd.fmt_days(came)} Days Came" if half
                    else f"{full} Present day(s)")
        lines.append([Paragraph(f"Regular Daily Salary — {days_txt}"
                                + (f" × Rs. {m(rates[0])}" if len(rates) == 1 else
                                   f" (rates {', '.join(m(x) for x in rates)})" if rates else "")
                                + (" (Half Day = 0.5 × rate)" if half else ""), st["small"]),
                      m(r.get("daily_salary", 0))])
        for c in r.get("comm_items", []):
            lines.append([Paragraph(f"+ Owner-Decided Commission {c['no']} ({c['date']})"
                                    + (f" · {c['notes']}" if c["notes"] else ""), st["small"]), m(c["amount"])])
        for b in r["bonus_items"]:
            lines.append([f"+ {b['label']}", m(b["amount"])])
        lw = r.get("live_items", [])
        if lw:
            runs = ", ".join(f"{w['run_no']} ({w['date']})" for w in lw)
            lines.append([Paragraph(f"+ Live Processing Wages — {len(lw)} run(s): {runs}", st["small"]),
                          m(r["live_wages"])])
        lines.append(["Total Gross Earnings", m(r.get("earnings", r["gross_pay"]))])
        gross_row = len(lines) - 1
        for x in r.get("pay_items", []):
            lines.append([f"− Salary Payment {x['no']} ({x['date']}, {'Bank' if x['method'] == 'BANK' else 'Cash'})",
                          m(x["amount"])])
        for a in r["advance_items"]:
            how = pdb.ADV_METHODS.get(a["method"], "carried forward")
            lines.append([f"− Salary Advance {a['adv_no']} ({a['date']}, {how})", m(a["amount"])])
        for li in r.get("loan_items", []):
            if li["deduct"] <= 0.004 and not li.get("override"):
                continue
            txt = (f"− Loan Installment Deducted {li['loan_no']} (loan Rs. {m(li['amount'])}) · Remaining Loan Balance "
                   f"Rs. {m(li['balance_after'])}")
            if li.get("override"):
                txt += " · paused this month" if li["deduct"] <= 0.004 else " · changed this month"
            elif li.get("detail"):
                txt += f" · {li['detail']}"          # e.g. 4 weekly installment(s) due 12-07, 12-14 … · skipped: …
            lines.append([Paragraph(txt, st["small"]), m(li["deduct"])])
        for x in r["shortage_items"]:
            if x.get("kind") == "ROUTECASH":
                txt = (f"− Route Cash Handover Shortage {x['shortage_no']}: {x['session_no']} · {x['day']} · "
                       f"route {x['route']} · actual shortage Rs. {m(x['value'])}, approved deduction")
            elif x.get("kind") == "SHOP":
                txt = (f"− Shop Cash Shortage {x['shortage_no']}: {x['route'].replace('Own Shop: ', '')} · session "
                       f"{x['session_no']} · {x['day']} · actual shortage Rs. {m(x['value'])}, manager-approved "
                       f"deduction")
            else:
                txt = (f"− SR Route Shortage {x['shortage_no']}: {x['session_no']} · {x['day']} · {x['route']} · "
                       f"{x['product']} {x['shortage_kg']:,.3f} kg")
                if x["waived"]:
                    txt += f" (Rs. {m(x['value'])}, waived {m(x['waived'])})"
            lines.append([Paragraph(txt, st["small"]), m(x["deduct"])])
        lines.append(["Total Payments & Deductions", m(r.get("salary_payments", 0) + r["advances"] + r.get("loans", 0)
                                                        + r["shortages"])])
        ded_row = len(lines) - 1
        lines.append(["NET PAYABLE SALARY", m(r["net"])])
        t = Table(lines, colWidths=[width * 0.74, width * 0.26], repeatRows=1)
        t.setStyle(TableStyle(pr._grid() + [
            ("ALIGN", (1, 0), (1, -1), "RIGHT"),
            ("FONTNAME", (0, gross_row), (-1, gross_row), "Helvetica-Bold"),
            ("LINEABOVE", (0, gross_row), (-1, gross_row), 0.6, colors.black),
            ("FONTNAME", (0, ded_row), (-1, ded_row), "Helvetica-Bold"),
            ("LINEABOVE", (0, ded_row), (-1, ded_row), 0.6, colors.black),
            ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"), ("FONTSIZE", (0, -1), (-1, -1), 11),
            ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#E8EAF6")),
            ("LINEABOVE", (0, -1), (-1, -1), 1.2, colors.black)]))
        story += [t, Spacer(1, 3 * mm)]
        if r["net"] < 0:
            story.append(Paragraph(f"Deductions exceed pay: Rs. {m(-r['net'])} is carried forward to next month as "
                                   "an advance.", st["small"]))
        story += [Spacer(1, 14 * mm),
                  Table([["......................................", "......................................"],
                         ["Prepared by", "Employee signature"]], colWidths=[width / 2] * 2,
                        style=[("ALIGN", (0, 0), (-1, -1), "CENTER"), ("FONTSIZE", (0, 0), (-1, -1), 8)])]
    try:
        doc.build(story)
    except PermissionError:
        raise pr.PrintError(f"Can't write {os.path.basename(path)} — is it open in another program? Close it first.")
    return path
