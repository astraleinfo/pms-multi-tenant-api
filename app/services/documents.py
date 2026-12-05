"""Printable invoices and practice reports.

The consultation record lives in `pdf.py`; these two share its palette and
type so that everything a clinic prints looks like it came from one place.

Amounts are printed with the currency's symbol ("₹1,250.00") — the embedded
font has the rupee sign the built-in PDF fonts lacked. A currency with no
symbol, or one the font cannot draw, falls back to its ISO code
("CHF 1,250.00"), which reads the same on every printer.
"""

from __future__ import annotations

import io
from datetime import date
from decimal import Decimal

from reportlab.graphics.charts.barcharts import VerticalBarChart
from reportlab.graphics.shapes import Drawing, Rect, String
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    KeepTogether,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)

from app.core.brand import FULL_NAME
from app.models.enums import InvoiceStatus
from app.models.identity import User
from app.models.ops import Invoice
from app.models.tenancy import TenantConfig
from app.schemas.common import local_now
from app.services.pdf import (
    _ACCENT,
    _BODY,
    _BODY_SM,
    _FOOT,
    _HEADER_BG,
    _INK,
    _INK_2,
    _INK_3,
    _LABEL,
    _LINE,
    _ROW_ALT,
    _SECTION,
    _STYLES,
    _TD,
    _TH,
    _TITLE,
    PLATFORM_THEME,
    Theme,
    _logo_flowable,
    band_header,
    band_monogram,
    document,
    esc,
    letterhead,
    paged,
    person,
    platform_band_header,
    theme_for,
)
from app.services.pdf_fonts import CURRENCY_SYMBOLS, FONT, FONT_BOLD, has_glyph

_RIGHT = ParagraphStyle("Right", parent=_BODY, alignment=2)
_TD_RIGHT = ParagraphStyle("CellRight", parent=_TD, alignment=2)
_TH_RIGHT = ParagraphStyle("HeadRight", parent=_TH, alignment=2)
_TOTAL = ParagraphStyle(
    "Total", parent=_BODY, fontName=FONT_BOLD, fontSize=12, leading=15, alignment=2
)
_TOTAL_LABEL = ParagraphStyle(
    "TotalLabel", parent=_BODY, fontName=FONT_BOLD, fontSize=10.5, leading=15
)
_KPI_VALUE = ParagraphStyle(
    "KpiValue", parent=_STYLES["Normal"], fontName=FONT_BOLD, fontSize=15, leading=18,
    textColor=_INK,
)
_KPI_LABEL = ParagraphStyle(
    "KpiLabel", parent=_STYLES["Normal"], fontName=FONT_BOLD, fontSize=6.8, leading=9,
    textColor=_INK_3,
)
_KPI_HINT = ParagraphStyle(
    "KpiHint", parent=_STYLES["Normal"], fontSize=7.4, leading=9.5, textColor=_INK_2,
)

#: how an invoice's status is spelled on paper — always in words, never by colour alone
_STATUS_WORD = {
    InvoiceStatus.DRAFT: "DRAFT",
    InvoiceStatus.ISSUED: "ISSUED",
    InvoiceStatus.PARTIALLY_PAID: "PART PAID",
    InvoiceStatus.PAID: "PAID",
    InvoiceStatus.VOID: "VOID",
}


def money(amount: float | Decimal | int | None, code: str) -> str:
    value = float(amount or 0)
    symbol = CURRENCY_SYMBOLS.get(code, "")
    if symbol and has_glyph(symbol):
        return f"{'-' if value < 0 else ''}{symbol}{abs(value):,.2f}"
    return f"{code} {value:,.2f}".strip()


_esc = esc


def _plain(table: Table, extra: list | None = None) -> Table:
    table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
        *(extra or []),
    ]))
    return table


def _grid(rows: list[list], widths: list[float], *, numeric_from: int | None = None) -> Table:
    """A zebra-striped data table with a shaded header row."""
    table = Table(rows, colWidths=widths, repeatRows=1)
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), _HEADER_BG),
        ("LINEBELOW", (0, 0), (-1, 0), 0.75, _LINE),
        ("LINEBELOW", (0, 1), (-1, -1), 0.5, _LINE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6), ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]
    style += [("BACKGROUND", (0, i), (-1, i), _ROW_ALT) for i in range(2, len(rows), 2)]
    table.setStyle(TableStyle(style))
    return table


# --- the invoice ----------------------------------------------------------------


def _head(text: str, theme: Theme, *, right: bool = False) -> Paragraph:
    """A column head: small bold type in the theme's dark step, over the tinted head row."""
    style = ParagraphStyle(
        "BrandHead", parent=_TH, textColor=theme.accent_dark, alignment=2 if right else 0,
    )
    return Paragraph(text, style)


def _branded_grid(rows: list[list], widths: list[float], theme: Theme) -> Table:
    """A table for the branded documents: a tinted head row, hairlines between rows, the
    head repeating when the table runs onto another page."""
    table = Table(rows, colWidths=widths, repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), theme.tint),
        ("LINEBELOW", (0, 0), (-1, 0), 0.75, theme.strip),
        ("LINEBELOW", (0, 1), (-1, -1), 0.5, _LINE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6), ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    return table


def _card(label: str, body: list, theme: Theme, width: float) -> Table:
    """A tinted card — a small label over a few lines — for who a bill is to and what it is."""
    heading = ParagraphStyle("CardLabel", parent=_LABEL, textColor=theme.accent_dark, spaceAfter=3)
    card = Table([[[Paragraph(label.upper(), heading), *body]]], colWidths=[width])
    card.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), theme.tint_soft),
        ("BOX", (0, 0), (-1, -1), 0.6, theme.strip),
        ("ROUNDEDCORNERS", [3, 3, 3, 3]),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 9), ("RIGHTPADDING", (0, 0), (-1, -1), 9),
        ("TOPPADDING", (0, 0), (-1, -1), 7), ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ]))
    return card


def _cards_row(doc, left: Table, right: Table) -> Table:
    row = Table([[left, "", right]], colWidths=[doc.width * 0.6, doc.width * 0.03, doc.width * 0.37])
    return _plain(row)


_BALANCE_LABEL = ParagraphStyle(
    "BalanceLabel", parent=_BODY, fontName=FONT_BOLD, fontSize=10.5, leading=14, textColor=colors.white,
)
_BALANCE_VALUE = ParagraphStyle("BalanceValue", parent=_BALANCE_LABEL, fontSize=12, alignment=2)


def build_invoice_pdf(
    invoice: Invoice,
    totals: dict[str, float],
    *,
    clinic: str,
    config: TenantConfig | None,
    currency: str,
    logo: bytes | None = None,
    doctor: User | None = None,
) -> bytes:
    """One invoice, as the patient is handed it: the clinic's own coloured band across
    the top, who it is billed to and when, the lines, and a totals box that ends in
    what is still owed. `doctor` is the clinician of the visit it bills, if it
    bills one; with none, no doctor line is printed."""
    buf = io.BytesIO()
    doc = document(buf, title=f"Invoice {invoice.number}", author=clinic)
    theme = theme_for(config)
    status = InvoiceStatus(invoice.status)
    label = _STATUS_WORD[status]
    story: list = band_header(
        doc, theme=theme, clinic=clinic, config=config, logo=logo, title="Invoice",
        reference=invoice.number,
    )

    patient = invoice.patient
    counter = invoice.department.value.title() if invoice.department else "Clinic"
    billed_to = [
        Paragraph(f"<b>{_esc(patient.full_name)}</b>", _BODY),
        Paragraph(
            " · ".join(v for v in (f"Record {_esc(patient.mrn)}", _esc(patient.phone)) if v), _BODY_SM,
        ),
        Paragraph(f"Counter: {counter}", _BODY_SM),
    ]
    if doctor is not None and (doctor.name or "").strip():
        billed_to.append(Paragraph(f"Doctor: <b>{_esc(doctor.name.strip())}</b>", _BODY_SM))
    details = [
        Paragraph(f"Issued: <b>{invoice.issued_at.strftime('%d %b %Y')}</b>", _BODY_SM),
        Paragraph(f"Due: <b>{invoice.due_at.strftime('%d %b %Y')}</b>", _BODY_SM),
        Paragraph(f"Status: <b>{label}</b>", _BODY_SM),
    ]
    story.append(_cards_row(
        doc, _card("Billed to", billed_to, theme, doc.width * 0.6),
        _card("Details", details, theme, doc.width * 0.37),
    ))
    story.append(Spacer(1, 14))

    # --- lines
    rows: list[list] = [[
        _head("#", theme), _head("Description", theme), _head("Qty", theme, right=True),
        _head("Unit price", theme, right=True), _head("Tax", theme, right=True),
        _head("Amount", theme, right=True),
    ]]
    for n, line in enumerate(invoice.line_items, start=1):
        amount = Decimal(line.qty) * Decimal(line.unit_price)
        rows.append([
            Paragraph(str(n), _TD),
            Paragraph(_esc(line.description), _TD),
            Paragraph(str(line.qty), _TD_RIGHT),
            Paragraph(money(line.unit_price, currency), _TD_RIGHT),
            Paragraph(f"{float(line.tax_pct):g}%", _TD_RIGHT),
            Paragraph(money(amount, currency), _TD_RIGHT),
        ])
    if len(rows) == 1:
        rows.append([Paragraph("", _TD), Paragraph("No lines on this invoice.", _TD), "", "", "", ""])
    widths = [doc.width * w for w in (0.06, 0.42, 0.08, 0.16, 0.10, 0.18)]
    story.append(_branded_grid(rows, widths, theme))
    story.append(Spacer(1, 10))

    # --- totals: the last row is what is still owed, filled in the clinic's colour
    discount = totals.get("discount", 0) or 0
    total_rows = [
        [Paragraph("Subtotal", _BODY), Paragraph(money(totals["subtotal"], currency), _RIGHT)],
        [Paragraph("Tax", _BODY), Paragraph(money(totals["tax"], currency), _RIGHT)],
        # only on a bill that has one: nobody else's invoice grows a row
        *(
            [[Paragraph("Discount", _BODY), Paragraph("− " + money(discount, currency), _RIGHT)]]
            if discount else []
        ),
        [Paragraph("Total", _TOTAL_LABEL), Paragraph(money(totals["total"], currency), _TOTAL)],
        [Paragraph("Paid", _BODY), Paragraph(money(totals["paid"], currency), _RIGHT)],
        # a void invoice owes nothing: the headline row says so instead of repeating what it would have been
        [Paragraph("Void — not payable", _BALANCE_LABEL), Paragraph("—", _BALANCE_VALUE)]
        if status == InvoiceStatus.VOID
        else [
            Paragraph("Balance due", _BALANCE_LABEL),
            Paragraph(money(totals["balance"], currency), _BALANCE_VALUE),
        ],
    ]
    totals_table = Table(total_rows, colWidths=[doc.width * 0.2, doc.width * 0.22])
    last = len(total_rows) - 1  # the headline row: balance due
    totals_table.setStyle(TableStyle([
        ("LINEABOVE", (0, last - 2), (-1, last - 2), 0.75, theme.strip),
        ("BACKGROUND", (0, last), (-1, last), theme.accent),
        ("LEFTPADDING", (0, 0), (-1, -1), 7), ("RIGHTPADDING", (0, 0), (-1, -1), 7),
        ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, last), (-1, last), 6), ("BOTTOMPADDING", (0, last), (-1, last), 6),
    ]))
    story.append(_plain(
        Table([["", totals_table]], colWidths=[doc.width * 0.58, doc.width * 0.42]),
    ))

    # --- payments
    if invoice.payments:
        heading = ParagraphStyle(
            "PaymentsLabel", parent=_LABEL, textColor=theme.accent_dark, spaceBefore=16, spaceAfter=5,
        )
        story.append(Paragraph("PAYMENTS RECEIVED", heading))
        pay_rows: list[list] = [[
            _head("Date", theme), _head("Method", theme), _head("Reference", theme),
            _head("Amount", theme, right=True),
        ]]
        for p in invoice.payments:
            pay_rows.append([
                Paragraph(p.at.strftime("%d %b %Y") if p.at else "—", _TD),
                Paragraph(p.method.value.upper() if p.method else "—", _TD),
                Paragraph(_esc(p.reference) or "—", _TD),
                Paragraph(money(p.amount, currency), _TD_RIGHT),
            ])
        pay_widths = [doc.width * w for w in (0.22, 0.2, 0.36, 0.22)]
        story.append(_branded_grid(pay_rows, pay_widths, theme))

    # --- terms
    story.append(Spacer(1, 18))
    terms = []
    if status == InvoiceStatus.VOID:
        terms.append("This invoice has been voided and is not payable.")
    elif totals["balance"] > 0:
        terms.append(
            f"Please settle the balance of {money(totals['balance'], currency)} "
            f"by {invoice.due_at.strftime('%d %b %Y')}."
        )
    else:
        terms.append("Paid in full — thank you.")
    if config is not None and config.contact_phone:
        terms.append(f"Questions about this invoice: {_esc(config.contact_phone)}.")
    story.append(KeepTogether([Paragraph(" ".join(terms), _FOOT)]))

    doc.build(story, canvasmaker=paged(f"{clinic} · Invoice {invoice.number}", band=theme.accent))
    return buf.getvalue()


# --- the practice report ----------------------------------------------------------


def _kpis(doc, items: list[tuple[str, str, str]]) -> Table:
    """A row of figure tiles: label, value, a one-line hint."""
    per_row = 4
    cells = [
        [Paragraph(label.upper(), _KPI_LABEL), Paragraph(value, _KPI_VALUE), Paragraph(hint, _KPI_HINT)]
        for label, value, hint in items
    ]
    while len(cells) % per_row:
        cells.append("")
    rows = [cells[i:i + per_row] for i in range(0, len(cells), per_row)]
    width = doc.width / per_row
    table = Table(rows, colWidths=[width] * per_row)
    table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOX", (0, 0), (-1, -1), 0.6, _LINE),
        ("INNERGRID", (0, 0), (-1, -1), 0.6, _LINE),
        ("LEFTPADDING", (0, 0), (-1, -1), 9), ("RIGHTPADDING", (0, 0), (-1, -1), 9),
        ("TOPPADDING", (0, 0), (-1, -1), 8), ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
    ]))
    return table


def _bar_chart(width: float, series: list[dict]) -> Drawing:
    """Encounters per day. A drawing, so it stays sharp at any zoom and prints clean."""
    height = 150
    drawing = Drawing(width, height)
    values = [int(p.get("value", 0)) for p in series] or [0]
    chart = VerticalBarChart()
    chart.x, chart.y = 28, 22
    chart.width, chart.height = width - 40, height - 40
    chart.data = [values]
    chart.bars[0].fillColor = _ACCENT
    chart.bars[0].strokeColor = None
    chart.barSpacing = 1
    chart.valueAxis.valueMin = 0
    top = max(values)
    chart.valueAxis.valueMax = max(4, top + (top // 4 or 1))
    chart.valueAxis.labels.fontName = FONT
    chart.valueAxis.labels.fontSize = 6.5
    chart.valueAxis.labels.fillColor = _INK_3
    chart.valueAxis.strokeColor = _LINE
    chart.valueAxis.gridStrokeColor = _LINE
    chart.valueAxis.visibleGrid = True
    step = max(1, len(values) // 8)
    chart.categoryAxis.categoryNames = [
        (p.get("date", "")[5:] if i % step == 0 else "") for i, p in enumerate(series)
    ] or [""]
    chart.categoryAxis.labels.fontName = FONT
    chart.categoryAxis.labels.fontSize = 6.5
    chart.categoryAxis.labels.fillColor = _INK_3
    chart.categoryAxis.strokeColor = _LINE
    drawing.add(chart)
    if not any(values):
        # On a white plate: centred on the plot, the note would otherwise sit
        # on a gridline and read as struck through.
        note = "No encounters in this period"
        plate_w, cx, cy = 150, chart.x + chart.width / 2, chart.y + chart.height / 2
        drawing.add(Rect(cx - plate_w / 2, cy - 8, plate_w, 18, fillColor=colors.white,
                         strokeColor=_LINE, strokeWidth=0.5, rx=3, ry=3))
        drawing.add(String(cx, cy - 2, note, textAnchor="middle", fontName=FONT, fontSize=8,
                           fillColor=_INK_3))
    return drawing


def _ranked(doc, title: str, rows: list[dict], *, value_label: str, fmt=str) -> list:
    if not rows:
        return []
    data: list[list] = [[Paragraph(title, _TH), Paragraph(value_label, _TH_RIGHT)]]
    data += [
        [Paragraph(_esc(str(r.get("label", "—")).replace("_", " ").capitalize()), _TD),
         Paragraph(fmt(r.get("value", 0)), _TD_RIGHT)]
        for r in rows
    ]
    return [_grid(data, [doc.width * 0.7, doc.width * 0.3])]


def build_report_pdf(
    data: dict,
    *,
    clinic: str,
    config: TenantConfig | None,
    currency: str,
    generated_by: str,
    tz: str | None = None,
    logo: bytes | None = None,
) -> bytes:
    """The practice report for one window — the figures the reports page shows,
    in a form that can be filed, emailed to an owner, or printed for a meeting."""
    buf = io.BytesIO()
    doc = document(buf, title=f"Practice report — {clinic}", author=clinic)
    rng = data["range"]
    start, end = date.fromisoformat(rng["from"]), date.fromisoformat(rng["to"])
    core = data["core"]
    modules = data.get("modules") or {}
    #: false for a role without `revenue:read` — see `analytics.without_revenue`
    money_shown = data.get("revenue_visible", True)
    cash = lambda v: money(v, currency)  # noqa: E731 - a one-line formatter

    story: list = letterhead(
        doc, clinic=clinic, config=config, logo=logo,
        kind="Practice report",
        ref=f"{start.strftime('%d %b')} – {end.strftime('%d %b %Y')}",
        facts=[f"{rng['days']} days", f"Generated {local_now(tz).strftime('%d %b %Y, %H:%M')}"],
        gap=4,
    )
    story.append(Paragraph("How the practice ran", _TITLE))
    story.append(Spacer(1, 12))

    story.append(_kpis(doc, [
        ("Patients", f"{core.get('patients', 0):,}", f"{core.get('new_patients', 0)} new this month"),
        ("Encounters", f"{core.get('encounters', 0):,}", "recorded in the period"),
        ("Prescriptions", f"{core.get('prescriptions', 0):,}", "written in the period"),
        # the takings are the practice admin's; anyone else's report has the day instead
        ("Collected", cash(core.get("revenue", 0)), "payments received") if money_shown
        else ("Seen today", f"{core.get('seen_today', 0):,}", "patients"),
        ("No-shows", f"{core.get('no_shows', 0):,}", "booked and missed"),
        ("Average wait", f"{core.get('avg_wait_minutes', 0):g} min",
         f"longest {core.get('max_wait_minutes', 0):g} min"),
        ("Consultation", f"{core.get('avg_consultation_minutes', 0):g} min", "average length"),
        ("Never visited", f"{core.get('never_visited', 0):,}", "registered, not yet seen"),
    ]))

    story.append(Paragraph("VISITS PER DAY", _SECTION))
    story.append(_bar_chart(doc.width, core.get("visits_series") or []))

    top = core.get("top_diagnoses") or []
    if top:
        story.append(Paragraph("MOST COMMON DIAGNOSES", _SECTION))
        story += _ranked(doc, "Diagnosis", top, value_label="Encounters")

    billing = modules.get("billing")
    if billing:
        story.append(Paragraph("BILLING", _SECTION))
        story.append(_kpis(doc, [
            ("Billed", cash(billing["billed"]), f"{billing['count']} live invoices"),
            ("Paid", cash(billing["paid"]), "against those invoices"),
            ("Outstanding", cash(billing["outstanding"]), f"{billing['unpaid']} unpaid"),
            ("Drafts", f"{billing['drafts']}", "not yet issued"),
        ] if money_shown else [
            ("Invoices", f"{billing['count']}", "live"),
            ("Unpaid", f"{billing['unpaid']}", "issued or part paid"),
            ("Drafts", f"{billing['drafts']}", "not yet issued"),
        ]))
        if billing.get("revenue_mix"):
            story.append(Spacer(1, 8))
            story += _ranked(doc, "Revenue by source", billing["revenue_mix"],
                             value_label="Billed", fmt=cash)

    pharmacy = modules.get("pharmacy")
    if pharmacy:
        story.append(Paragraph("PHARMACY", _SECTION))
        story.append(_kpis(doc, [
            ("Units dispensed", f"{pharmacy['dispensed_units']:,}", "in the period"),
            *(
                [("Dispensed value", cash(pharmacy["dispensed_value"]), "at selling price")]
                if money_shown else []
            ),
            ("Waiting", f"{pharmacy['prescriptions_waiting']}", "prescriptions at the counter"),
            ("Fully dispensed", f"{pharmacy['fully_dispensed']}", "prescriptions"),
        ]))

    lab = modules.get("lab")
    if lab:
        story.append(Paragraph("LAB", _SECTION))
        story.append(_kpis(doc, [
            ("Orders", f"{lab['total']}", f"{lab['ordered']} not started"),
            ("In progress", f"{lab['pending']}", f"{lab['resulted']} awaiting verification"),
            ("Verified", f"{lab['verified']}", "released to clinicians"),
            ("Abnormal", f"{lab['abnormal']}", "with a flagged result"),
        ]))

    inventory = modules.get("inventory")
    if inventory:
        story.append(Paragraph("INVENTORY", _SECTION))
        low = inventory.get("below_reorder") or []
        expiring = inventory.get("expiring_soon") or []
        story.append(Paragraph(
            f"{inventory.get('items', 0)} stock lines · {len(low)} below reorder level · "
            f"{len(expiring)} batches expiring soon", _BODY,
        ))
        if low:
            story.append(Spacer(1, 6))
            rows = [[Paragraph("Below reorder level", _TH), Paragraph("On hand", _TH_RIGHT),
                     Paragraph("Reorder at", _TH_RIGHT)]]
            rows += [[Paragraph(_esc(r["name"]), _TD), Paragraph(str(r["on_hand"]), _TD_RIGHT),
                      Paragraph(str(r["reorder_level"]), _TD_RIGHT)] for r in low[:15]]
            story.append(_grid(rows, [doc.width * 0.6, doc.width * 0.2, doc.width * 0.2]))

    advanced = modules.get("advanced_reports")
    if advanced and advanced.get("clinicians"):
        story.append(Paragraph("CLINICIANS", _SECTION))
        head = [Paragraph("Clinician", _TH), Paragraph("Encounters", _TH_RIGHT),
                Paragraph("Prescriptions", _TH_RIGHT)]
        if money_shown:
            head.append(Paragraph("Billed", _TH_RIGHT))
        rows = [head]
        for c in advanced["clinicians"]:
            row = [Paragraph(_esc(c["name"]), _TD), Paragraph(str(c["encounters"]), _TD_RIGHT),
                   Paragraph(str(c["prescriptions"]), _TD_RIGHT)]
            if money_shown:
                row.append(Paragraph(cash(c["revenue"]), _TD_RIGHT))
            rows.append(row)
        widths = (0.4, 0.18, 0.2, 0.22) if money_shown else (0.5, 0.25, 0.25)
        story.append(_grid(rows, [doc.width * w for w in widths]))

    story.append(Spacer(1, 16))
    story.append(Paragraph(
        f"Prepared for {_esc(person(generated_by))}. Figures are computed from the clinic's own records "
        "for the period shown; totals on other screens for the same period will match.",
        _FOOT,
    ))

    note = f"{clinic} · Practice report {start.strftime('%d %b %Y')} – {end.strftime('%d %b %Y')}"
    doc.build(story, canvasmaker=paged(note))
    return buf.getvalue()


# --- the platform's own bill to a clinic ---------------------------------------------


def build_subscription_invoice_pdf(
    bill, *, clinic: str, hold_on: date, clinic_logo: bytes | None = None,
    platform_logo: bytes | None = None,
) -> bytes:
    """The monthly subscription bill, from the platform to one clinic. The band is the
    platform's — it is the one sending the bill, so it carries the platform's logo
    (`services/platform_logo.py`) — and the clinic it is addressed to carries its own
    mark in the billed-to card."""
    buf = io.BytesIO()
    doc = document(buf, title=f"Subscription bill {bill.number}", author=FULL_NAME)
    status = str(getattr(bill.status, "value", bill.status))
    label = {"open": "DUE", "paid": "PAID", "void": "VOID"}[status]
    theme = PLATFORM_THEME
    code = bill.currency
    story: list = platform_band_header(
        doc, logo=platform_logo, title="Subscription bill", reference=bill.number,
    )

    card_width = doc.width * 0.6
    mark = _logo_flowable(clinic_logo, size=12 * mm) or band_monogram(clinic, theme, size=12 * mm)
    addressee = _plain(Table([[mark, [
        Paragraph(f"<b>{_esc(clinic)}</b>", _BODY),
        Paragraph(
            f"Period {bill.period_start.strftime('%d %b %Y')} – {bill.period_end.strftime('%d %b %Y')}",
            _BODY_SM,
        ),
    ]]], colWidths=[16 * mm, card_width - 18 - 16 * mm]))
    details = [
        Paragraph(f"Issued: <b>{bill.issued_on.strftime('%d %b %Y')}</b>", _BODY_SM),
        Paragraph(f"Due: <b>{bill.due_on.strftime('%d %b %Y')}</b>", _BODY_SM),
        Paragraph(f"Status: <b>{label}</b>", _BODY_SM),
    ]
    story.append(_cards_row(
        doc, _card("Billed to", [addressee], theme, card_width),
        _card("Details", details, theme, doc.width * 0.37),
    ))
    story.append(Spacer(1, 14))

    rows: list[list] = [[_head("Item", theme), _head("Monthly", theme, right=True)]]
    rows += [
        [Paragraph(_esc(line["name"]), _TD), Paragraph(money(line["amount"], code), _TD_RIGHT)]
        for line in bill.lines or []
    ]
    story.append(_branded_grid(rows, [doc.width * 0.7, doc.width * 0.3], theme))
    story.append(Spacer(1, 10))

    total = Table(
        [[Paragraph("Total", _BALANCE_LABEL), Paragraph(money(bill.amount, code), _BALANCE_VALUE)]],
        colWidths=[doc.width * 0.2, doc.width * 0.22],
    )
    total.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), theme.accent),
        ("LEFTPADDING", (0, 0), (-1, -1), 7), ("RIGHTPADDING", (0, 0), (-1, -1), 7),
        ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(_plain(Table([["", total]], colWidths=[doc.width * 0.58, doc.width * 0.42])))
    story.append(Spacer(1, 18))

    if status == "paid":
        note = "Paid — thank you."
        if bill.payment_reference:
            note += f" Reference {_esc(bill.payment_reference)}."
    elif status == "void":
        note = "This bill has been withdrawn and is not payable."
    else:
        note = (
            f"Please pay by {bill.due_on.strftime('%d %b %Y')}. If it is still unpaid on "
            f"{hold_on.strftime('%d %b %Y')}, the clinic is put on hold until it is settled."
        )
    story.append(Paragraph(note, _FOOT))

    note = f"{FULL_NAME} · Subscription bill {bill.number} · {clinic}"
    doc.build(story, canvasmaker=paged(note, band=theme.accent))
    return buf.getvalue()
