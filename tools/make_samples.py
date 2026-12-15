#!/usr/bin/env python3
"""Regenerate the small visual sample PDFs in ../samples.

Requires ReportLab (``python3-reportlab``); the app itself does not need it.
"""

from __future__ import annotations

import os

from reportlab.lib.colors import Color, HexColor, white
from reportlab.pdfgen import canvas

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLES = os.path.join(ROOT, "samples")

W, H = 595.0, 842.0
INK = HexColor("#17313b")
MUTED = HexColor("#657985")
TEAL = HexColor("#1f9aa0")
TEAL_DARK = HexColor("#176f7e")
MINT = HexColor("#e8f5f4")
PAPER = HexColor("#ffffff")
LINE = HexColor("#d9e3e6")
CORAL = HexColor("#e2574c")
AMBER = HexColor("#e3a04f")
BLUE = HexColor("#3d8fbd")
GREEN = HexColor("#3fa37c")


def _font(c: canvas.Canvas, name: str, size: float, color=INK) -> None:
    c.setFillColor(color)
    c.setFont(name, size)


def _footer(c: canvas.Canvas, page: int, total: int, label: str) -> None:
    _font(c, "Helvetica", 8.5, MUTED)
    c.drawString(44, 30, label)
    c.drawRightString(W - 44, 30, f"{page} / {total}")
    c.setStrokeColor(LINE)
    c.setLineWidth(0.7)
    c.line(44, 44, W - 44, 44)


def _header(c: canvas.Canvas, kicker: str, title: str, accent=TEAL) -> None:
    c.setFillColor(accent)
    c.rect(0, H - 148, W, 148, stroke=0, fill=1)
    c.setFillColor(HexColor("#ffffff"))
    c.circle(W - 62, H - 68, 94, stroke=0, fill=1)
    c.setFillColor(Color(1, 1, 1, alpha=0.16))
    c.circle(W - 124, H - 142, 68, stroke=0, fill=1)
    c.circle(W - 18, H - 148, 46, stroke=0, fill=1)
    _font(c, "Helvetica-Bold", 10, MINT)
    c.drawString(44, H - 56, kicker.upper())
    _font(c, "Helvetica-Bold", 29, white)
    c.drawString(44, H - 96, title)
    c.setFillColor(MINT)
    c.rect(44, H - 112, 46, 4, stroke=0, fill=1)


def _kpi(c: canvas.Canvas, x: float, y: float, w: float, value: str, label: str, note: str, accent) -> None:
    c.setFillColor(HexColor("#f6fafb"))
    c.setStrokeColor(LINE)
    c.roundRect(x, y, w, 94, 10, stroke=1, fill=1)
    c.setFillColor(accent)
    c.roundRect(x + 14, y + 60, 28, 5, 2.5, stroke=0, fill=1)
    _font(c, "Helvetica-Bold", 23, INK)
    c.drawString(x + 14, y + 33, value)
    _font(c, "Helvetica-Bold", 9, INK)
    c.drawString(x + 14, y + 19, label)
    _font(c, "Helvetica", 8, MUTED)
    c.drawString(x + 14, y + 7, note)


def _line_chart(c: canvas.Canvas, x: float, y: float, w: float, h: float, title: str) -> None:
    c.setFillColor(HexColor("#f7fafb"))
    c.setStrokeColor(LINE)
    c.roundRect(x, y, w, h, 10, stroke=1, fill=1)
    _font(c, "Helvetica-Bold", 11, INK)
    c.drawString(x + 18, y + h - 24, title)
    _font(c, "Helvetica", 8, MUTED)
    c.drawRightString(x + w - 18, y + h - 24, "in thousands")

    px, py = x + 34, y + 30
    pw, ph = w - 58, h - 72
    c.setStrokeColor(HexColor("#e4ecef"))
    c.setLineWidth(0.6)
    for i in range(5):
        gy = py + i * ph / 4.0
        c.line(px, gy, px + pw, gy)
    vals = [34, 41, 38, 52, 49, 63, 58, 71, 66, 78, 84, 92]
    pts = []
    for i, val in enumerate(vals):
        px_i = px + i * pw / (len(vals) - 1)
        py_i = py + (val - 25) / 75.0 * ph
        pts.append((px_i, py_i))
    c.setFillColor(Color(0.12, 0.60, 0.63, alpha=0.16))
    p = c.beginPath()
    p.moveTo(px, py)
    for pt in pts:
        p.lineTo(*pt)
    p.lineTo(px + pw, py)
    p.close()
    c.drawPath(p, stroke=0, fill=1)
    c.setStrokeColor(TEAL)
    c.setLineWidth(2.2)
    c.setLineJoin(1)
    p = c.beginPath()
    p.moveTo(*pts[0])
    for pt in pts[1:]:
        p.lineTo(*pt)
    c.drawPath(p, stroke=1, fill=0)
    c.setFillColor(PAPER)
    c.setStrokeColor(TEAL)
    c.setLineWidth(2)
    for pt in pts:
        c.circle(pt[0], pt[1], 3.0, stroke=1, fill=1)
    for i, pt in enumerate(pts):
        if i % 2 == 0 or i == len(pts) - 1:
            _font(c, "Helvetica", 6.8, MUTED)
            c.drawCentredString(pt[0], py - 15, ("J F M A M J J A S O N D".split())[i])


def _bar_chart(c: canvas.Canvas, x: float, y: float, w: float, h: float, title: str) -> None:
    c.setFillColor(HexColor("#f7fafb"))
    c.setStrokeColor(LINE)
    c.roundRect(x, y, w, h, 10, stroke=1, fill=1)
    _font(c, "Helvetica-Bold", 11, INK)
    c.drawString(x + 18, y + h - 24, title)
    rows = [("North", 0.88, TEAL), ("West", 0.70, BLUE), ("Central", 0.56, GREEN), ("South", 0.41, AMBER)]
    row_h = (h - 58) / len(rows)
    for index, (name, ratio, color) in enumerate(rows):
        ry = y + h - 50 - (index + 1) * row_h
        _font(c, "Helvetica", 8.5, INK)
        c.drawString(x + 18, ry + row_h / 2.0 - 3, name)
        bar_x = x + 70
        bar_w = w - 102
        c.setFillColor(HexColor("#e6eef0"))
        c.roundRect(bar_x, ry + row_h / 2.0 - 6, bar_w, 11, 5.5, stroke=0, fill=1)
        c.setFillColor(color)
        c.roundRect(bar_x, ry + row_h / 2.0 - 6, bar_w * ratio, 11, 5.5, stroke=0, fill=1)
        _font(c, "Helvetica-Bold", 7.5, MUTED)
        c.drawRightString(x + w - 16, ry + row_h / 2.0 - 3, f"{int(ratio * 100)}")


def _bullets(c: canvas.Canvas, x: float, y: float, width: float, items: list[str], accent=TEAL) -> float:
    cursor = y
    for item in items:
        c.setFillColor(accent)
        c.circle(x + 4, cursor - 3.5, 3.2, stroke=0, fill=1)
        text = c.beginText(x + 16, cursor - 6)
        text.setFont("Helvetica", 9.6)
        text.setFillColor(INK)
        text.setLeading(13.5)
        # simple wrapping
        words = item.split()
        line = ""
        for word in words:
            trial = (line + " " + word).strip()
            if c.stringWidth(trial, "Helvetica", 9.6) > width - 16 and line:
                text.textLine(line)
                line = word
            else:
                line = trial
        if line:
            text.textLine(line)
        c.drawText(text)
        cursor -= 13.5 * max(1, len(_wrap_words(c, item, "Helvetica", 9.6, width - 16))) + 9
    return cursor


def _wrap_words(c: canvas.Canvas, paragraph: str, font: str, size: float, width: float) -> list[str]:
    lines, line = [], ""
    for word in paragraph.split():
        trial = (line + " " + word).strip()
        if c.stringWidth(trial, font, size) > width and line:
            lines.append(line)
            line = word
        else:
            line = trial
    if line:
        lines.append(line)
    return lines


def _paragraph(c: canvas.Canvas, x: float, y: float, width: float, text: str, size=9.6, leading=13.5, color=INK) -> float:
    text_obj = c.beginText(x, y)
    text_obj.setFont("Helvetica", size)
    text_obj.setFillColor(color)
    text_obj.setLeading(leading)
    for line in _wrap_words(c, text, "Helvetica", size, width):
        text_obj.textLine(line)
    c.drawText(text_obj)
    return y - leading * len(_wrap_words(c, text, "Helvetica", size, width))


def make_quarterly_report(path: str) -> None:
    c = canvas.Canvas(path, pagesize=(W, H))
    c.setTitle("Quarterly Report — Q4 2026")
    c.setAuthor("Print PDFs sample")

    # Page 1 — overview
    _header(c, "Northwind Studio · Q4 2026", "Quarterly Report")
    _font(c, "Helvetica-Bold", 15, INK)
    c.drawString(44, 660, "A strong finish to the year")
    _paragraph(c, 44, 640, W - 88,
               "Revenue grew across every region this quarter, led by recurring "
               "subscriptions and a busy print season. The team shipped three major "
               "releases and improved turnaround time on every project.", size=9.8)
    cw = (W - 88 - 24) / 3.0
    _kpi(c, 44, 500, cw, "€1.84M", "Total revenue", "+18% vs Q3", TEAL)
    _kpi(c, 44 + cw + 12, 500, cw, "4,210", "Active customers", "+312 this quarter", BLUE)
    _kpi(c, 44 + 2 * (cw + 12), 500, cw, "96%", "On-time delivery", "best quarter yet", GREEN)
    _line_chart(c, 44, 190, W - 88, 285, "Revenue by month")
    _footer(c, 1, 3, "Northwind Studio · Quarterly Report")
    c.showPage()

    # Page 2 — highlights
    _header(c, "Quarterly Report · Q4 2026", "Highlights & regions", accent=HexColor("#237f9b"))
    _font(c, "Helvetica-Bold", 15, INK)
    c.drawString(44, 660, "What moved the needle")
    left_x, right_x = 44, 312
    col_w = 240
    _font(c, "Helvetica-Bold", 10.5, TEAL_DARK)
    c.drawString(left_x, 632, "Operational wins")
    _bullets(c, left_x, 618, col_w, [
        "Launched same-day dispatch for print orders received before 11:00.",
        "Reduced paper waste by 14% after switching to smarter N-up defaults.",
        "Onboarded 46 new studio accounts across four countries.",
        "Support response time fell to under two hours on average.",
    ])
    _font(c, "Helvetica-Bold", 10.5, TEAL_DARK)
    c.drawString(right_x, 632, "Customer voice")
    _paragraph(c, right_x, 616, col_w,
               "“The new ordering flow is quick, clear and reliable. Our team "
               "can prepare a week of handouts in a single afternoon.”", size=9.6)
    _font(c, "Helvetica-Oblique", 8.8, MUTED)
    c.drawString(right_x, 544, "— Priya N., Studio Manager")
    c.setFillColor(MINT)
    c.roundRect(right_x, 425, col_w, 98, 10, stroke=0, fill=1)
    _font(c, "Helvetica-Bold", 22, TEAL_DARK)
    c.drawString(right_x + 16, 488, "4.8 / 5")
    _font(c, "Helvetica-Bold", 8.5, INK)
    c.drawString(right_x + 16, 472, "Average satisfaction")
    _font(c, "Helvetica", 8.5, MUTED)
    c.drawString(right_x + 16, 457, "Based on 612 responses")
    c.drawString(right_x + 16, 444, "collected in December")
    _bar_chart(c, 44, 190, W - 88, 215, "Regional performance")
    _footer(c, 2, 3, "Northwind Studio · Quarterly Report")
    c.showPage()

    # Page 3 — outlook
    _header(c, "Quarterly Report · Q4 2026", "Outlook & next steps", accent=HexColor("#2d8890"))
    _font(c, "Helvetica-Bold", 15, INK)
    c.drawString(44, 660, "Priorities for Q1")
    rows = [
        ("01", "Expand the studio partner programme", "Target: 60 active partners", TEAL),
        ("02", "Simplify multi-file ordering", "Rollout: February", BLUE),
        ("03", "Launch carbon-neutral paper line", "Pilot: three regions", GREEN),
        ("04", "Open the Lisbon fulfilment hub", "Go-live: March 18", AMBER),
    ]
    y = 610
    for number, heading, detail, accent in rows:
        c.setFillColor(HexColor("#f7fafb"))
        c.setStrokeColor(LINE)
        c.roundRect(44, y, W - 88, 54, 9, stroke=1, fill=1)
        c.setFillColor(accent)
        c.roundRect(58, y + 13, 36, 28, 7, stroke=0, fill=1)
        _font(c, "Helvetica-Bold", 11, white)
        c.drawCentredString(76, y + 23, number)
        _font(c, "Helvetica-Bold", 10.5, INK)
        c.drawString(108, y + 29, heading)
        _font(c, "Helvetica", 8.8, MUTED)
        c.drawString(108, y + 15, detail)
        y -= 64
    _font(c, "Helvetica-Bold", 12, INK)
    c.drawString(44, 318, "A note on the numbers")
    _paragraph(c, 44, 300, W - 88,
               "Figures in this report are unaudited and rounded. Growth rates compare "
               "Q4 2026 with Q3 2026 unless noted. The regional chart on page 2 shows "
               "revenue against the quarterly target for each region. Thank you to "
               "every studio that printed with us this year.", size=9.4, color=MUTED)
    _footer(c, 3, 3, "Northwind Studio · Quarterly Report")
    c.save()


def make_invoice(path: str) -> None:
    c = canvas.Canvas(path, pagesize=(W, H))
    c.setTitle("Invoice 1042")
    c.setAuthor("Print PDFs sample")
    c.setFillColor(TEAL)
    c.rect(0, H - 18, W, 18, stroke=0, fill=1)
    c.setFillColor(HexColor("#f7fafb"))
    c.roundRect(44, 700, 92, 80, 14, stroke=0, fill=1)
    c.setFillColor(TEAL)
    c.roundRect(56, 730, 36, 36, 8, stroke=0, fill=1)
    _font(c, "Helvetica-Bold", 18, white)
    c.drawCentredString(74, 741, "N")
    _font(c, "Helvetica-Bold", 8.5, MUTED)
    c.drawCentredString(90, 712, "NORTHWIND")
    _font(c, "Helvetica-Bold", 28, INK)
    c.drawRightString(W - 44, 748, "INVOICE")
    _font(c, "Helvetica", 9.5, MUTED)
    c.drawRightString(W - 44, 732, "Invoice number")
    _font(c, "Helvetica-Bold", 10.5, INK)
    c.drawRightString(W - 44, 718, "NW-1042")
    c.setStrokeColor(LINE)
    c.setLineWidth(1)
    c.line(44, 682, W - 44, 682)

    _font(c, "Helvetica-Bold", 8.5, TEAL_DARK)
    c.drawString(44, 654, "BILLED TO")
    _font(c, "Helvetica-Bold", 11, INK)
    c.drawString(44, 636, "Harbour Lane Design Co.")
    _font(c, "Helvetica", 9.5, MUTED)
    c.drawString(44, 620, "18 Harbour Lane")
    c.drawString(44, 606, "Brighton BN1 4TQ")
    _font(c, "Helvetica-Bold", 8.5, TEAL_DARK)
    c.drawString(330, 654, "ISSUED")
    _font(c, "Helvetica-Bold", 11, INK)
    c.drawString(330, 636, "12 December 2026")
    _font(c, "Helvetica", 9.5, MUTED)
    c.drawString(330, 620, "Due 26 December 2026")
    c.drawString(330, 606, "PO reference: HL-8821")

    table_x, table_y, table_w = 44, 570, W - 88
    c.setFillColor(INK)
    c.roundRect(table_x, table_y - 26, table_w, 30, 6, stroke=0, fill=1)
    _font(c, "Helvetica-Bold", 8.5, white)
    c.drawString(table_x + 14, table_y - 16, "DESCRIPTION")
    c.drawRightString(table_x + 310, table_y - 16, "QTY")
    c.drawRightString(table_x + 410, table_y - 16, "RATE")
    c.drawRightString(table_x + table_w - 14, table_y - 16, "AMOUNT")
    rows = [
        ("Brand identity workshop — half day", "1", "€480.00", "€480.00"),
        ("Autumn catalogue layout (24 pages)", "24", "€18.50", "€444.00"),
        ("Print production & paper stock", "1", "€310.00", "€310.00"),
        ("Delivery and handling", "1", "€45.00", "€45.00"),
    ]
    y = table_y - 60
    for desc, qty, rate, amount in rows:
        c.setStrokeColor(LINE)
        c.setLineWidth(0.6)
        c.line(table_x, y - 12, table_x + table_w, y - 12)
        _font(c, "Helvetica", 9.6, INK)
        c.drawString(table_x + 14, y, desc)
        c.drawRightString(table_x + 310, y, qty)
        c.drawRightString(table_x + 410, y, rate)
        c.drawRightString(table_x + table_w - 14, y, amount)
        y -= 42
    c.setFillColor(MINT)
    c.roundRect(330, 235, W - 374, 104, 10, stroke=0, fill=1)
    _font(c, "Helvetica", 9.5, MUTED)
    c.drawString(346, 316, "Subtotal")
    c.drawRightString(W - 60, 316, "€1,279.00")
    c.drawString(346, 294, "VAT (20%)")
    c.drawRightString(W - 60, 294, "€255.80")
    c.setStrokeColor(HexColor("#b9dfdd"))
    c.line(346, 280, W - 60, 280)
    _font(c, "Helvetica-Bold", 13, TEAL_DARK)
    c.drawString(346, 255, "Total due")
    c.drawRightString(W - 60, 255, "€1,534.80")
    _font(c, "Helvetica-Bold", 10, INK)
    c.drawString(44, 300, "Payment details")
    _font(c, "Helvetica", 9, MUTED)
    c.drawString(44, 283, "Bank: Monzo Business · Sort 04-00-04 · Account 1837 4420")
    c.drawString(44, 268, "Reference: NW-1042")
    c.setFillColor(HexColor("#f7fafb"))
    c.setStrokeColor(LINE)
    c.roundRect(44, 168, W - 88, 58, 9, stroke=1, fill=1)
    _font(c, "Helvetica-Bold", 9, INK)
    c.drawString(58, 206, "Thank you for working with Northwind.")
    _font(c, "Helvetica", 8.6, MUTED)
    c.drawString(58, 191, "Payment is due within 14 days of the invoice date. Questions? billing@northwind.example")
    _footer(c, 1, 1, "Northwind Studio · Invoice NW-1042")
    c.save()


def make_meeting_notes(path: str) -> None:
    c = canvas.Canvas(path, pagesize=(W, H))
    c.setTitle("Meeting Notes — Print Planning")
    c.setAuthor("Print PDFs sample")
    for page in (1, 2):
        _header(
            c,
            f"Studio sync · 9 December 2026 · page {page} of 2",
            "Print Planning Notes" if page == 1 else "Decisions & Next Steps",
            accent=HexColor("#1c8a86") if page == 1 else HexColor("#217f99"),
        )
        _font(c, "Helvetica", 9, MUTED)
        c.drawString(44, 670, "Present: Maya, Jonas, Priya, Sam · Chair: Maya · Notes: Sam")
        c.setStrokeColor(LINE)
        c.line(44, 660, W - 44, 660)
        if page == 1:
            _font(c, "Helvetica-Bold", 13.5, INK)
            c.drawString(44, 632, "Agenda")
            agenda = [
                ("01", "Review last month's print volumes", "Maya"),
                ("02", "Choose defaults for the new print dialog", "Jonas"),
                ("03", "Paper stock and sustainability update", "Priya"),
                ("04", "Customer handouts for the January workshop", "Sam"),
            ]
            y = 594
            for number, item, owner in agenda:
                c.setFillColor(MINT)
                c.circle(62, y + 6, 16, stroke=0, fill=1)
                _font(c, "Helvetica-Bold", 9, TEAL_DARK)
                c.drawCentredString(62, y + 3, number)
                _font(c, "Helvetica-Bold", 10.5, INK)
                c.drawString(92, y + 6, item)
                _font(c, "Helvetica", 8.5, MUTED)
                c.drawString(92, y - 8, f"Owner: {owner}")
                y -= 52
            _font(c, "Helvetica-Bold", 13.5, INK)
            c.drawString(44, 344, "Discussion")
            _paragraph(c, 44, 322, W - 88,
                       "Print volumes rose 12% last month, mostly from workshop handouts and "
                       "client proposals. The team agreed that the new dialog should make "
                       "two-up and duplex printing obvious without hiding the simple path.", size=9.6)
            _paragraph(c, 44, 264, W - 88,
                       "Jonas demonstrated the draft layout with a live preview. Everyone "
                       "liked that every PDF begins on a fresh page or sheet front, so separate "
                       "documents never merge into one another. Priya confirmed the recycled "
                       "stock is now available in A4 and A3.", size=9.6)
            c.setFillColor(HexColor("#fff7ea"))
            c.setStrokeColor(HexColor("#f0d6a6"))
            c.roundRect(44, 122, W - 88, 68, 10, stroke=1, fill=1)
            _font(c, "Helvetica-Bold", 9.5, HexColor("#9a6420"))
            c.drawString(60, 170, "Open question")
            _font(c, "Helvetica", 9.2, INK)
            c.drawString(60, 154, "Should the print dialog remember the last used printer per user?")
            c.drawString(60, 140, "Jonas to prototype and bring a recommendation to the next sync.")
        else:
            decisions = [
                ("Default to duplex when available", "The dialog falls back to simplex automatically on single-sided printers.", TEAL),
                ("Each PDF starts on a new sheet", "If a file ends on a front side, a blank back keeps the next file on a fresh front.", BLUE),
                ("Offer 1, 2, 3 and 4 pages per side", "Portrait and landscape each choose a readable grid automatically.", GREEN),
                ("Use a single combined print job", "Multiple selected PDFs are sent in name order as one job with clear boundaries.", AMBER),
            ]
            y = 618
            for heading, body, accent in decisions:
                c.setFillColor(HexColor("#f7fafb"))
                c.setStrokeColor(LINE)
                c.roundRect(44, y - 74, W - 88, 82, 10, stroke=1, fill=1)
                c.setFillColor(accent)
                c.roundRect(44, y - 74, 6, 82, 3, stroke=0, fill=1)
                _font(c, "Helvetica-Bold", 10.8, INK)
                c.drawString(64, y - 16, heading)
                _font(c, "Helvetica", 9.2, MUTED)
                lines = _wrap_words(c, body, "Helvetica", 9.2, W - 88 - 36)
                ty = y - 34
                for line in lines[:2]:
                    c.drawString(64, ty, line)
                    ty -= 13
                y -= 94
            _font(c, "Helvetica-Bold", 13.5, INK)
            c.drawString(44, 192, "Actions before next sync")
            _bullets(c, 44, 174, W - 88, [
                "Jonas: share the prototype and printer fallback matrix by 16 December.",
                "Priya: confirm A3 recycled stock lead time with the supplier.",
                "Sam: prepare two sample handouts using two pages per side and duplex.",
                "Maya: add a short testing checklist to the January workshop plan.",
            ])
        _footer(c, page, 2, "Studio sync · Print Planning Notes")
        c.showPage()
    c.save()


def main() -> int:
    os.makedirs(SAMPLES, exist_ok=True)
    targets = [
        (os.path.join(SAMPLES, "Quarterly-Report.pdf"), make_quarterly_report),
        (os.path.join(SAMPLES, "Invoice-1042.pdf"), make_invoice),
        (os.path.join(SAMPLES, "Meeting-Notes.pdf"), make_meeting_notes),
    ]
    for path, builder in targets:
        builder(path)
        print(f"Wrote {os.path.relpath(path, ROOT)} ({os.path.getsize(path)} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
