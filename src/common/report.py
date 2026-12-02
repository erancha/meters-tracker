"""A bill's report: each of its meters' figures as the bill recorded them, as a PDF emailed to
the owner once every meter on the bill is priced.

Building blocks:
- created_on: the day a bill was saved
- missing: what a bill still lacks before its report is due, empty once it is
- BillReport: one report's plain values
- build: reads a due bill's readings and names from the store
- render: draws the report as a one-page right-to-left PDF
- send: mails the PDF under the apartment's fixed subject
- send_void: mails, under the same subject, that a cancelled bill's report is void
"""

from dataclasses import dataclass
from datetime import date
from pathlib import Path

from common import texts
from common.billing import span
from common.dates import parse_iso, stamp_day
from common.flows import place
from common.store import reading_key

FONTS = Path(__file__).parent / "fonts"
FONT = "DejaVu"
TITLE_SIZE = 16
BODY_SIZE = 11
LINE_HEIGHT = 8
ALERT_RGB = (176, 0, 32)


@dataclass(frozen=True)
class BillReport:
    property_name: str
    apartment: str
    start: date
    end: date
    created: date
    # The bill's lines in its order, each with its start and end as readings
    lines: list[dict]
    total: float
    due: float
    to_pay: int
    ignored: date | None

    def heading(self) -> list[str]:
        return texts.report_heading(
            self.property_name, self.apartment, self.start, self.end, self.created
        )

    def notes(self) -> list[str]:
        changed = [line["type"] for line in self.lines if line["tariff_changed"]]
        return [texts.tariff_changed_note(meter_type) for meter_type in changed]

    def body(self) -> str:
        note = [] if self.ignored is None else [texts.report_ignore_note(self.ignored)]
        sums = texts.sums_lines({"total": self.total, "due": self.due, "to_pay": self.to_pay})
        return "\n".join([*note, *self.heading(), *self.notes(), *sums])


def created_on(bill) -> date:
    """The day the bill was saved, the date part of its created stamp."""
    return parse_iso(stamp_day(bill["created"]))


def missing(bill) -> list[str]:
    """The meter types of the bill with no price on their end reading's date, each once, in the
    bill's order; empty once its report is due."""
    unpriced = [line["type"] for line in bill["meters"] if line["price"] is None]
    return list(dict.fromkeys(unpriced))


def _reading(engine, user, serial, key) -> dict:
    [found] = [
        r
        for r in engine.store.readings(user.account, serial)
        if reading_key(r["date"], r["seq"]) == key
    ]
    return found


def build(engine, user, apartment_id, bill, ignored) -> BillReport:
    """The report of a bill that missing found due; ignored is the ISO date of the report this
    one replaces, or None."""
    apartment, prop = place(engine, user, apartment_id)
    lines = [
        {
            **line,
            "start": _reading(engine, user, line["serial"], line["start"]),
            "end": _reading(engine, user, line["serial"], line["end"]),
        }
        for line in bill["meters"]
    ]
    start, end = span(bill)
    return BillReport(
        prop["name"],
        apartment["name"],
        start,
        end,
        created_on(bill),
        lines,
        bill["total"],
        bill["due"],
        bill["to_pay"],
        None if ignored is None else parse_iso(ignored),
    )


def render(report: BillReport) -> bytes:
    # Imported here so the requests that send no report do not pay for it on a cold start.
    from fpdf import FPDF

    pdf = FPDF(format="A4")
    pdf.add_page()
    pdf.add_font(FONT, fname=FONTS / "DejaVuSans.ttf")
    pdf.add_font(FONT, style="B", fname=FONTS / "DejaVuSans-Bold.ttf")
    pdf.set_text_shaping(use_shaping_engine=True, direction="rtl", script="hebr", language="he")

    def line(text, style="", size=BODY_SIZE):
        pdf.set_font(FONT, style=style, size=size)
        pdf.cell(0, LINE_HEIGHT, text, align="R", new_x="LMARGIN", new_y="NEXT")

    title, *details = report.heading()
    line(title, "B", TITLE_SIZE)
    if report.ignored is not None:
        pdf.set_text_color(*ALERT_RGB)
        line(texts.report_ignore_note(report.ignored), "B", TITLE_SIZE)
        pdf.set_text_color(0)
    for detail in details:
        line(detail)
    pdf.ln(LINE_HEIGHT)
    pdf.set_font(FONT, size=BODY_SIZE)
    with pdf.table(text_align="RIGHT") as table:
        for row in texts.report_table(report.lines):
            cells = table.row()
            # The first column reads first, so in a right-to-left table it is drawn last.
            for cell in reversed(row):
                cells.cell(cell)
    pdf.ln(LINE_HEIGHT)
    for note in report.notes():
        line(note)
    # A single line's rows in the table already hold its amount and its charge after the prepaid
    # allowance, so the sums would repeat them.
    if len(report.lines) > 1:
        line(texts.report_total(report.total), "B")
        if report.due != report.total:
            line(texts.report_after_prepaid(report.due))
    if report.to_pay != report.due:
        exact = texts.report_exact(report.due)
        pdf.set_font(FONT, size=BODY_SIZE)
        right, middle = pdf.w - pdf.r_margin, pdf.get_y() + LINE_HEIGHT / 2
        pdf.line(right - pdf.get_string_width(exact), middle, right, middle)
        line(exact)
    line(texts.report_to_pay(report.to_pay), "B", TITLE_SIZE)
    return bytes(pdf.output())


def send(report: BillReport, mailer, recipient):
    mailer.send(
        recipient,
        texts.report_subject(report.property_name, report.apartment),
        report.body(),
        render(report),
        f"meters-{report.end.isoformat()}.pdf",
    )


def send_void(mailer, recipient, property_name, apartment, bill):
    mailer.send_text(
        recipient,
        texts.report_subject(property_name, apartment),
        texts.bill_void_email(
            property_name, apartment, *span(bill), created_on(bill), bill["to_pay"]
        ),
    )
