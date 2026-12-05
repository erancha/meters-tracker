"""Every Hebrew string the chat and the emailed report show. Card texts return (title, lines);
replies return one string. Flows pass plain values in (names, numbers, dates) and never build
Hebrew themselves, so the owner's wording corrections touch this file only."""

from datetime import date

from common.access import OWNER
from common.billing import charged
from common.dates import fmt, parse_iso, stamp_day

OPTION_LABELS = {
    "confirm": "אישור",
    "top": "המספר העליון",
    "bottom": "המספר התחתון",
    "misread": "טעות בקריאה",
    "replaced": "המונה הוחלף",
    "reset": "המונה התאפס",
    "bill": "להפיק חשבון",
    "later": "לא עכשיו",
    "none": "אין קריאה חדשה",
    "replace": "להחליף",
    "all": "כל הדירות",
    "reject": "ביטול",
}

METER_KINDS = {"electricity": "חשמל", "water": "מים"}
UNITS = {"electricity": "קוט״ש", "water": "קוב"}
POSITION_NAMES = {"top": "עליון", "bottom": "תחתון"}
# How a photo was read, by the value of its kind field.
PHOTO_KIND_NAMES = {"statement": "חשבון קודם", "meter": "מונה"}


# What the classifier reads above a card's fields, buttons and the account's records, and what
# stands for a field with no value; the classifier's prompt names each.
FORM_TITLE = "שדות"
BUTTONS_TITLE = "כפתורים"
RECORDS_TITLE = "רשומות"
# Quote marks, Hebrew gershayim and geresh among them, a name may be written with or without.
QUOTE_MARKS = "\"'״׳"
# Names the field a card's last question asked for, which a bare answer then fills.
ASKED_TITLE = "שאלה"
# Names the saved record a card asks about, which "the existing one" in a message then means.
ABOUT_TITLE = "רשומה שבכרטיס"
# Names the user's previous typed request and its classification, which a follow-up narrows.
PREVIOUS_TITLE = "בקשה קודמת"
EMPTY_VALUE = "ריק"


def number(value) -> str:
    return f"{value:,}"


def rate(per_day: float) -> str:
    """A consumption per day: whole from 10 up, else to one decimal, so a water meter's fraction
    of a cubic metre a day does not read as zero."""
    return f"{per_day:,.0f}" if per_day >= 10 else f"{per_day:.1f}"


def meter_name(meter_type, serial) -> str:
    return f"מונה {METER_KINDS[meter_type]} {serial}"


DATE_LINE = "תאריך: {}"
# A photo with no date given is dated the day it was sent, which an old photo is not.
SENT_DAY_LINES = [
    "תאריך: {} (יום שליחת התמונה)",
    "אם התמונה צולמה ביום אחר, אפשר לכתוב את התאריך שלה.",
]
# A photo whose own metadata names the day it was taken is dated that day.
TAKEN_DAY_LINE = "תאריך: {} (תאריך הצילום)"


def reading_card(
    meter_type,
    serial,
    apartment,
    property_name,
    value,
    value_uncertain,
    d: date,
    sent_day: bool,
    taken_day: bool,
    alternatives,
    position,
):
    """sent_day marks a date no one gave: the day the photo was sent; taken_day marks the day the
    photo's metadata says it was taken."""
    title = f"{meter_name(meter_type, serial)} · {property_name} / {apartment}"
    doubt = [VALUE_DOUBT] if value_uncertain else []
    if sent_day:
        dated = [SENT_DAY_LINES[0].format(fmt(d)), SENT_DAY_LINES[1]]
    else:
        dated = [(TAKEN_DAY_LINE if taken_day else DATE_LINE).format(fmt(d))]
    if alternatives is None:
        value_line = f"קריאה: {number(value)} {UNITS[meter_type]}"
        return title, [value_line, *doubt, *dated]
    choices = [
        f"{POSITION_NAMES[p]}: {number(alternatives[p])}" + (" (מסומן)" if p == position else "")
        for p in POSITION_NAMES
        if p in alternatives
    ]
    return title, ["בצג שני מספרים. איזה מהם הקריאה?", *choices, *doubt, *dated]


VALUE_DOUBT = "ספרה בקריאה לא נקראה בוודאות. אם הקריאה שגויה, אפשר לכתוב את הקריאה הנכונה."


def not_a_meter() -> str:
    return "לא זיהיתי מונה בתמונה. אפשר לצלם שוב מונה מים או חשמל."


UNREADABLE_SERIAL = "המספר הסידורי"
# An electricity meter is told apart by the name written beside it.
UNREADABLE_LABEL = "השם שכתוב ליד המונה"
UNREADABLE_VALUE = "הקריאה"
UNREADABLE_PHOTO = "התמונה"
UNREADABLE_TYPE = "סוג המונה"


def unreadable(fields: list[str]):
    title = "לא הצלחתי לקרוא בוודאות: " + ", ".join(fields)
    if UNREADABLE_TYPE in fields:
        return title, ["אפשר לכתוב אם זה מונה מים או מונה חשמל."]
    if UNREADABLE_LABEL in fields:
        return title, ["אפשר לכתוב את השם שכתוב ליד המונה, או לצלם שוב כך שהשם ייראה בתמונה."]
    if UNREADABLE_SERIAL in fields or UNREADABLE_PHOTO in fields:
        return title, ["אפשר לצלם שוב, קרוב וישר מול המונה."]
    return title, ["אפשר לצלם שוב, קרוב וישר מול המונה, או לכתוב את הקריאה."]


def retired_meter(old_serial, new_serial) -> str:
    return (
        f"המונה {old_serial} הוחלף במונה {new_serial} ואינו פעיל. "
        f"הקריאה לא נשמרה; אפשר לצלם את המונה {new_serial}."
    )


def discarded() -> str:
    return "הקריאה לא נשמרה."


def duplicate_reading(value, d: date):
    return (
        f"קריאה של המונה הזה מ־{fmt(d)} כבר קיימת: {number(value)}",
        [
            "למונה נשמרת קריאה אחת ביום. אפשר להחליף אותה בקריאה החדשה.",
            "אם אחת הקריאות מיום אחר, אפשר לכתוב את התאריך הנכון שלה.",
        ],
    )


def value_is_serial(serial) -> str:
    return f"{serial} הוא המספר הסידורי של המונה, לא הקריאה."


def jump_reading(meter_type, prev: dict, value, per_day: float, average: float | None):
    unit = UNITS[meter_type]
    usual = (
        "הרבה מעל הרגיל בדירת מגורים"
        if average is None
        else f"לעומת ממוצע של {rate(average)} {unit} ביום במונה הזה עד כה"
    )
    return (
        (
            f"הקריאה {number(value)} גבוהה בהרבה מהקודמת ({number(prev['value'])}, "
            f"{fmt(parse_iso(prev['date']))})"
        ),
        [
            f"זו צריכה של {rate(per_day)} {unit} ביום, {usual}.",
            "אישור ישמור את הקריאה; אם זו טעות, אפשר לכתוב את הקריאה הנכונה.",
        ],
    )


def above_next(following: dict, value):
    """A reading dated before a lower one: the meter would run back between them."""
    return (
        (
            f"הקריאה {number(value)} גבוהה מהקריאה שאחריה ({number(following['value'])}, "
            f"{fmt(parse_iso(following['date']))})"
        ),
        ["כך המונה יורד בין שתי הקריאות. אם הקריאה או התאריך שגויים, אפשר לכתוב את הנכונים."],
    )


def lower_reading(prev: dict, value):
    return (
        (
            f"הקריאה {number(value)} נמוכה מהקודמת ({number(prev['value'])}, "
            f"{fmt(parse_iso(prev['date']))})"
        ),
        ["טעות בקריאה, או שהמונה הוחלף או התאפס?"],
    )


def retired_meter_alone(serial) -> str:
    return (
        f"המונה {serial} אינו פעיל, ולכן הקריאה לא נשמרה. אם הוא עדיין מותקן, אפשר לכתוב "
        f"שהמונה {serial} לא הוחלף; אם הוחלף, מצלמים את המונה החדש."
    )


def replaced_has_new_serial() -> str:
    return (
        "מונה שהוחלף מקבל מספר סידורי חדש, וזה אותו מספר. הקריאה לא נשמרה; "
        "אפשר לצלם את המונה החדש, או לבחור שהמונה התאפס."
    )


def misread() -> str:
    return "אפשר לצלם שוב, או לכתוב את הקריאה הנכונה."


def suggest_bill(meter_type, start: date, apartment):
    """The question a reading asks when its meter has gone unbilled past the apartment's hint;
    start is the meter's billing start."""
    return (
        f"מונה ה{METER_KINDS[meter_type]} לא חויב מאז {fmt(start)}.",
        [f"להפיק עכשיו חשבון ל{apartment}? הקריאה תישמר בכל מקרה."],
    )


def _covered(bill_end: date) -> str:
    """Why a reading dated on or before its meter's billing start counts in no bill; bill_end is
    the end date of the bill that covers its date."""
    return (
        f"לא תיכלל בחשבון: התאריך שלה כבר מכוסה בחשבון שהסתיים ב־{fmt(bill_end)}. "
        "כדי לכלול אותה, צריך לבטל את החשבון הזה."
    )


def late_same_day(meter_type, serial, other: dict, bill_end: date) -> str:
    """The reply to a reading dated on or before its meter's billing start, on a day the meter
    already has a reading; other is that reading."""
    return (
        f"הקריאה לא נשמרה: ל{meter_name(meter_type, serial)} כבר יש קריאה באותו יום, "
        f"{dated_value(other)}, והתאריך מכוסה בחשבון שהסתיים ב־{fmt(bill_end)}. "
        "אפשר לתקן את הקריאה הקיימת, או לבטל קודם את החשבון הזה."
    )


def late_reading(bill_end: date) -> str:
    """The reply to a reading saved on or before its meter's billing start."""
    return f"הקריאה נשמרה, אבל {_covered(bill_end)}"


def reading_turns_late(meter_type, serial, d: date, bill_end: date) -> str:
    """A correction card's line for a reading it dates on or before its meter's billing start."""
    return f"הקריאה של {meter_name(meter_type, serial)} מ־{fmt(d)} {_covered(bill_end)}"


def _bill_named(apartment, start: date, end: date) -> str:
    return f"החשבון של {apartment} מ־{fmt(start)} עד {fmt(end)}"


def billed_reading_locked(meter_type, serial, d: date, apartment, start: date, end: date) -> str:
    """The refusal of a change to the date or meter of a reading that starts or ends a bill, or of
    its delete."""
    return (
        f"הקריאה של {meter_name(meter_type, serial)} מ־{fmt(d)} היא קריאת התחלה או סוף של "
        f"{_bill_named(apartment, start, end)}, ולכן אי אפשר למחוק אותה, לשנות את התאריך שלה "
        "או להעביר אותה למונה אחר. את הערך שלה אפשר לתקן. "
        "לשינוי אחר צריך לבטל קודם את החשבון הזה."
    )


def billed_reset_locked(meter_type, serial, d: date, apartment, start: date, end: date) -> str:
    """The refusal to take a reset that a bill counts out of that bill's stretch or meter."""
    return (
        f"הקריאה של {meter_name(meter_type, serial)} מ־{fmt(d)} מאפסת את המונה בתוך "
        f"{_bill_named(apartment, start, end)}, ולכן אי אפשר להעביר אותה מחוץ לחשבון הזה או "
        "למונה אחר. אפשר לתקן את הערך שלה או לשנות את התאריך שלה בתוך החשבון; "
        "לשינוי אחר צריך לבטל קודם את החשבון הזה."
    )


def billed_meter_locked(meter_type, serial, apartment, start: date, end: date) -> str:
    """The refusal of a change that takes a billed meter off its bill's apartment, merges it into
    another or deletes it."""
    return (
        f"{_bill_named(apartment, start, end)} כולל את {meter_name(meter_type, serial)}, ולכן "
        "אי אפשר למחוק אותו, לאחד אותו עם מונה אחר או להעביר אותו לדירה אחרת. "
        "אפשר לבטל קודם את החשבון הזה, ואז לבקש את השינוי שוב."
    )


def marked_vacant(apartment) -> str:
    return f"סימנתי את {apartment} כדירה ריקה: לא אציע לה חשבון עד שתישמר בה קריאה חדשה."


def no_previous_reading() -> str:
    return "אין עדיין קריאה קודמת, ולכן אין עדיין צריכה."


def no_reading_before() -> str:
    return "אין קריאה לפני התאריך הזה, ולכן אין צריכה עד אליו."


def dated_value(reading) -> str:
    return f"{number(reading['value'])} ({fmt(parse_iso(reading['date']))})"


def reading_line(label, reading) -> str:
    return f"{label}: {dated_value(reading)}"


def _shekels(amount) -> str:
    return f"{amount:,.2f} ₪"


def summary_after_save(
    property_name,
    apartment,
    meter_type,
    previous,
    current,
    following,
    since_previous,
    start: date | None,
    billed: bool,
    start_units,
    amount,
) -> str:
    """previous and following are the meter's readings on each side of current, None at either
    end; start is the meter's billing start, None when the reading is that start itself; billed
    tells the end of a bill from a first reading; amount is None when no tariff prices the
    units."""
    unit = UNITS[meter_type]
    head = f"{property_name} / {apartment} · {METER_KINDS[meter_type]}"
    after = [] if following is None else [reading_line("קריאה הבאה", following)]
    if previous is None:
        alone = no_previous_reading() if following is None else no_reading_before()
        return "\n".join([head, reading_line("קריאה נוכחית", current), *after, alone])
    lines = [
        head,
        reading_line("קריאה קודמת", previous),
        reading_line("קריאה נוכחית", current),
        *after,
    ]
    if since_previous is None:
        lines.append("המונה התאפס בקריאה הזו; הצריכה מתחילה ממנה מחדש.")
    else:
        lines.append(f"צריכה מאז הקריאה הקודמת: {number(since_previous)} {unit}")
    if start is None:
        return "\n".join(lines)
    since = "החשבון האחרון" if billed else "הקריאה הראשונה"
    lines.append(f"צריכה מאז {since} ({fmt(start)}): {number(start_units)} {unit}")
    if amount is None:
        lines.append("אין תעריף בתוקף, ולכן העלות לא חושבה.")
    else:
        lines.append(f"עלות: {_shekels(amount)}")
    return "\n".join(lines)


def report_gap(meter_type) -> str:
    """What a held bill report lacks: a price for a meter type on its end reading's date."""
    return f"חסר מחיר {METER_KINDS[meter_type]} בתאריך קריאת הסוף"


def _report_bill(property_name, apartment, start: date, end: date) -> str:
    return f"דוח החשבון של {property_name} / {apartment} מ־{fmt(start)} עד {fmt(end)}"


def report_sent(property_name, apartment, start: date, end: date, address) -> str:
    return f"{_report_bill(property_name, apartment, start, end)} נשלח במייל ל־{address}."


def report_held(property_name, apartment, start: date, end: date, gaps: list[str]) -> str:
    bill = _report_bill(property_name, apartment, start, end)
    return f"{bill} יישלח כשיושלם: {', '.join(gaps)}."


def report_failed(property_name, apartment, start: date, end: date, address) -> str:
    return (
        f"שליחת {_report_bill(property_name, apartment, start, end)} נכשלה. "
        "אנסה לשלוח אותו שוב בפתיחה הראשונה של הצ׳אט מחר; אם זה חוזר, כדאי לבדוק "
        f"שהכתובת {address} אומתה. אחרי האימות אפשר לכתוב כאן שהכתובת אומתה, והדוח יישלח מיד."
    )


def no_failed_reports() -> str:
    return "אין דוח שנכשל וממתין לשליחה, ולכן לא נשלח דבר."


def address_unverified(address) -> str:
    return (
        f"הכתובת {address} עדיין לא אומתה, ולכן הדוח לא נשלח. אפשר לאשר את הקישור במייל "
        "האימות שנשלח אליה, ואז לכתוב כאן שוב."
    )


def report_subject(property_name, apartment) -> str:
    return f"[{property_name} / {apartment}] קריאות מונים"


def report_ignore_note(d: date) -> str:
    return f"דוח מתוקן: יש להתעלם מהדוח מיום {fmt(d)}"


def report_heading(property_name, apartment, start: date, end: date, created: date) -> list:
    return [
        f"{property_name} / {apartment}",
        f"חשבון: {fmt(start)} - {fmt(end)}",
        f"תאריך החשבון: {fmt(created)}",
    ]


def report_total(total) -> str:
    return f"סה״כ: {_shekels(total)}"


def report_after_prepaid(due) -> str:
    return f"אחרי ניכוי הכלול בשכירות: {_shekels(due)}"


def report_exact(due) -> str:
    """The exact amount due, which the report draws struck through above the rounded amount."""
    return _shekels(due)


def report_to_pay(to_pay: int) -> str:
    return f"לתשלום: {number(to_pay)} ₪"


def tariff_changed_note(meter_type) -> str:
    return (
        f"תעריף ה{METER_KINDS[meter_type]} השתנה בין קריאת ההתחלה לקריאת הסוף של החשבון; "
        "העלות לפי התעריף בתאריך קריאת הסוף."
    )


def _report_column(line: dict) -> list[str]:
    meter_type = line["type"]
    return [
        dated_value(line["start"]),
        dated_value(line["end"]),
        f"{number(line['units'])} {UNITS[meter_type]}",
        price_text(meter_type, line["price"]),
        _shekels(line["amount"]),
    ]


# The report rows a bill with a prepaid allowance adds: the allowance, and the charge after it.
REPORT_PREPAID_ROWS = ("כלול בשכירות", "לחיוב")


def _prepaid_cells(line: dict) -> list[str]:
    if line["allowance"] is None:
        return ["—", _shekels(line["amount"])]
    return [_shekels(line["allowance"]), _shekels(charged(line["amount"], line["allowance"]))]


def report_table(lines: list[dict]) -> list[list[str]]:
    """The report's rows: a header naming each meter of the bill, then one row per figure with a
    column per meter, the prepaid rows only when a line has an allowance. A line is a bill line
    whose start and end are readings."""
    labels = ["קריאת התחלה", "קריאת סוף", "צריכה", "תעריף", "עלות"]
    columns = [_report_column(line) for line in lines]
    if any(line["allowance"] is not None for line in lines):
        labels.extend(REPORT_PREPAID_ROWS)
        columns = [[*column, *_prepaid_cells(line)] for column, line in zip(columns, lines)]
    header = ["", *[meter_name(line["type"], line["serial"]) for line in lines]]
    return [header, *[list(row) for row in zip(labels, *columns)]]


def _day_month(d: date) -> str:
    """A date as day/month with no leading zeros, as the owner writes one ("3/11")."""
    return f"{d.day}/{d.month}"


def _bill_line(line: dict) -> list[str]:
    """One meter's figures on a bill card or reply. A line holds its start and end readings,
    units, price (None when no tariff prices it), amount and whether a tariff changed inside."""
    meter_type = line["type"]
    unit = UNITS[meter_type]
    charge = "העלות תחושב כשיוזן תעריף" if line["amount"] is None else _shekels(line["amount"])
    text = (
        f"{meter_name(meter_type, line['serial'])}: {dated_value(line['start'])} עד "
        f"{dated_value(line['end'])} · {number(line['units'])} {unit} · "
        f"{price_text(meter_type, line['price'])} · {charge}"
    )
    changed = [tariff_changed_note(meter_type)] if line["tariff_changed"] else []
    return [text, *_allowance_lines(line), *changed]


def _deducts(amount: float | None, allowance: float | None) -> bool:
    """Whether a prepaid allowance is shown: only against a priced charge, since a deduction from
    a charge no tariff prices yet reads as a charge of its own."""
    return amount is not None and allowance is not None


def _allowance_lines(line: dict) -> list[str]:
    """A line's prepaid allowance and its charge after it; none when the apartment prepays
    nothing for the line's type or no tariff prices the line."""
    if not _deducts(line["amount"], line["allowance"]):
        return []
    days = (parse_iso(line["end"]["date"]) - parse_iso(line["start"]["date"])).days
    after = _shekels(charged(line["amount"], line["allowance"]))
    head = f"בניכוי הכלול בשכירות ({number(days)} ימים × {prepaid_text(line['prepaid'])} לחודש)"
    return [f"{head}: {_shekels(line['allowance'])} · לחיוב {after}"]


def bill_start_note(meter_type, start: date, billed: bool) -> str:
    """The line a bill card adds when the start the owner named is not the meter's billing
    start: the end of its latest bill, or its first reading when it was never billed."""
    kind = METER_KINDS[meter_type]
    if billed:
        return f"החשבון האחרון של ה{kind} הסתיים ב־{_day_month(start)}; החשבון יתחיל משם."
    return f"ל{kind} אין חשבון קודם; החשבון יתחיל מהקריאה הראשונה, ב־{_day_month(start)}."


def bill_left_out(meter_type, serial, since: date | None) -> str:
    name = meter_name(meter_type, serial)
    if since is None:
        return f"{name} לא נכלל: אין לו עדיין קריאה."
    return f"{name} לא נכלל: לא חויב מאז {fmt(since)}."


def _dropped_reading(reading) -> str:
    return f"{number(reading['value'])} ב־{fmt(parse_iso(reading['date']))}"


def bill_runs_back(meter_type, serial, earlier: dict, later: dict) -> str:
    """A meter left out of a bill because its value runs back from earlier to later with no reset
    in the stretch, which would bill negative units."""
    return (
        f"{meter_name(meter_type, serial)} לא נכלל: הקריאה יורדת מ־{_dropped_reading(earlier)} "
        f"ל־{_dropped_reading(later)} בלי איפוס. אפשר לתקן אחת מהקריאות, או לסמן איפוס בקריאה "
        "השנייה, ואז לבקש את החשבון שוב."
    )


def bill_line_runs_back(
    meter_type, serial, apartment, start: date, end: date, earlier: dict, later: dict
) -> str:
    """The refusal of a correction that would leave a saved bill counting negative units."""
    fall = f"מ־{_dropped_reading(earlier)} ל־{_dropped_reading(later)}"
    advice = "אפשר לתקן גם את הקריאה השנייה או לסמן בה איפוס, או לבטל קודם את החשבון הזה."
    return (
        f"אחרי התיקון {_bill_named(apartment, start, end)} היה סופר את "
        f"{meter_name(meter_type, serial)} בצריכה שלילית: הקריאה יורדת {fall} בלי איפוס. "
        f"{advice}"
    )


# A number's separators stay without a stroke: a mark after one makes it no longer a single
# separator between two digits, and a right-to-left line then splits the number and swaps its
# halves.
_BARE_IN_STRUCK = ",."


def struck(text: str) -> str:
    """text drawn struck through, with a combining long stroke on every character but a number's
    separators."""
    return "".join(c if c in _BARE_IN_STRUCK else f"{c}\u0336" for c in text)


def bill_to_pay_line(due: float, to_pay: int) -> str:
    """The amount to pay, after the exact amount due struck through when rounding changed it."""
    rounded = f"{number(to_pay)} ₪"
    if to_pay == due:
        return f"לתשלום: {rounded}"
    return f"לתשלום: {struck(_shekels(due))} {rounded}"


def sums_lines(sums: dict) -> list[str]:
    """sums: the bill's total, due and to_pay, all None while a meter has no price."""
    if sums["total"] is None:
        return ["סה״כ יחושב כשיוזנו התעריפים."]
    after = [] if sums["due"] == sums["total"] else [report_after_prepaid(sums["due"])]
    return [report_total(sums["total"]), *after, bill_to_pay_line(sums["due"], sums["to_pay"])]


def _bill_sums(lines: list[dict], sums: dict) -> list[str]:
    """The bill's sums under its lines. A single line already shows its amount and its charge
    after the prepaid allowance, so only the amount to pay follows it."""
    if len(lines) > 1:
        return sums_lines(sums)
    if sums["total"] is None:
        return []
    return [bill_to_pay_line(sums["due"], sums["to_pay"])]


def _bill_lines(lines: list[dict], notes: list[str], left_out: list[str], sums) -> list[str]:
    figures = [text for line in lines for text in _bill_line(line)]
    return [*notes, *figures, *left_out, *_bill_sums(lines, sums)]


def bill_card(property_name, apartment, lines: list[dict], notes, left_out, sums):
    """notes and left_out are worded by bill_start_note and bill_left_out; sums holds the total,
    due and to_pay, all None while a meter has no price."""
    title = f"חשבון {property_name} / {apartment}"
    return title, _bill_lines(lines, notes, left_out, sums)


def bill_end_card(meter_type, serial, day: date, before: dict, after: dict):
    """The question a requested end date between two readings asks; before and after are the
    readings on each side of it."""
    title = (
        f"מונה ה{METER_KINDS[meter_type]}: לכלול עד {_day_month(parse_iso(before['date']))} "
        f"או עד {_day_month(parse_iso(after['date']))}?"
    )
    nearest = f"{dated_value(before)}, {dated_value(after)}"
    name = meter_name(meter_type, serial)
    return title, [f"ל{name} אין קריאה ב־{fmt(day)}. הקריאות הקרובות: {nearest}."]


def bill_end_labels(before: date, after: date) -> dict[str, str]:
    return {"before": f"עד {_day_month(before)}", "after": f"עד {_day_month(after)}"}


def bill_newer_card(meter_type, serial, since: date | None):
    """The question for a meter with no reading after its billing start, dated since; None for a
    meter with no reading at all."""
    name = meter_name(meter_type, serial)
    if since is None:
        title = f"ל{name} אין עדיין קריאה, ולכן אין מה לחייב."
    else:
        title = f"ל{name} אין קריאה אחרי {fmt(since)}, ולכן אין מה לחייב."
    return title, ["יש קריאה חדשה יותר? אפשר לצלם את המונה או להקליד את הקריאה."]


def bill_months_invalid(months, least, most) -> str:
    return f"אפשר לסכם בין {least} ל־{most} חודשים אחורה, ולא {months}. כמה חודשים לסכם?"


def bill_saved(property_name, apartment, sums) -> str:
    """The reply to a confirmed bill card, which stays in the chat above it with every line."""
    head = f"החשבון של {property_name} / {apartment} נשמר."
    if sums["total"] is None:
        return f"{head} הסכום לתשלום יחושב כשיוזנו התעריפים."
    return f"{head} {bill_to_pay_line(sums['due'], sums['to_pay'])}"


def bill_nothing(apartment, left_out: list[str]) -> str:
    return "\n".join([f"אין מה לחייב בדירה {apartment}.", *left_out])


def bill_no_meters(apartment, meter_types: list[str]) -> str:
    kinds = " ו".join(METER_KINDS[t] for t in meter_types)
    return f"לדירה {apartment} אין מונה {kinds}, ולכן אין מה לחייב."


def bill_cancelled() -> str:
    return "החשבון לא נשמר."


def bill_raced(apartment) -> str:
    return (
        f"בינתיים נשמר חשבון אחר לדירה {apartment}, ולכן החשבון הזה לא נשמר. אפשר לבקש חשבון חדש."
    )


def bill_cancel_card(
    property_name, apartment, start: date, end: date, created: date, sums, reported: bool
):
    """The card confirming the cancel of an apartment's latest bill; sums holds its total, due
    and to_pay, None while a meter has no price, and reported says the bill's report was
    emailed."""
    title = f"לבטל את החשבון של {property_name} / {apartment}?"
    _, *span = report_heading(property_name, apartment, start, end, created)
    effect = "הביטול מוחק את החשבון, והחשבון הבא של המונים שבו יתחיל שוב מתחילתו."
    emailed = ["הדוח שלו כבר נשלח במייל, ולכן יישלח מייל שהחשבון בטל."] if reported else []
    return title, [*span, *sums_lines(sums), effect, *emailed]


def bill_not_latest(meter_type, serial) -> str:
    return (
        f"ל{meter_name(meter_type, serial)} נשמר בינתיים חשבון מאוחר יותר, ולכן החשבון לא בוטל. "
        "אפשר לבטל רק את החשבון האחרון."
    )


def no_bills(apartment) -> str:
    return f"לדירה {apartment} אין חשבון, ולכן אין מה לבטל."


def bill_cancel_raced(apartment) -> str:
    return f"בינתיים השתנו החשבונות של דירה {apartment}, ולכן החשבון לא בוטל. אפשר לבקש שוב."


# The readings list indents with no-break spaces, which a chat line keeps where it would
# collapse plain ones.
LIST_INDENT = "\u00a0\u00a0\u00a0"
NO_METERS = "אין מונים"
NO_READINGS = "אין קריאות"
BILL_START_MARK = "תחילת חשבון"
BILL_END_MARK = "סוף חשבון"
RESET_MARK = "המונה התאפס"
LATE_MARK = "לא נכללת בחשבון"


def list_meter_line(meter_type, serial, retired_at) -> str:
    replaced = "" if retired_at is None else f" · הוחלף ב־{fmt(parse_iso(retired_at))}"
    return f"{LIST_INDENT}{meter_name(meter_type, serial)}{replaced}:"


def list_reading_line(reading: dict, marks: list[str]) -> str:
    noted = "".join(f" · {mark}" for mark in marks)
    return f"{LIST_INDENT * 2}{fmt(parse_iso(reading['date']))}: {number(reading['value'])}{noted}"


NO_READINGS_IN_PERIOD = "לא נרשמו קריאות בתקופה הזו."


def per_day_months_invalid(months, least, most) -> str:
    return f"אפשר לספור קריאות בין {least} ל־{most} חודשים אחורה, ולא {months}. כמה חודשים לספור?"


def per_day_dates_reversed(start: date, end: date) -> str:
    return f"התאריך {fmt(start)} מאוחר מ־{fmt(end)}. מאיזה תאריך ועד איזה תאריך לספור?"


def per_day_unknown_person(address) -> str:
    return f"{address} לא עובד בחשבון ולא רשם בו קריאות."


def admin_only() -> str:
    return (
        "כמנהל המערכת אפשר לשאול כאן רק כמה קריאות נרשמו בכל יום בכל החשבונות, "
        'למשל: "כמה קריאות נרשמו בכל יום בחודש האחרון?"'
    )


def per_day_header(start: date, end: date, total: int) -> str:
    return f"קריאות בין {fmt(start)} ל־{fmt(end)}: {total}"


def opening_question(days: int) -> str:
    return f"כמה קריאות נרשמו בכל יום ב־{days} הימים האחרונים?"


def opening_header(days: int, total: int) -> str:
    return f"קריאות ב־{days} הימים האחרונים: {total}"


def per_day_account_header(owner, total: int) -> str:
    return f"{owner}: {total}"


def per_day_lines(day: date, total: int, people: list) -> list[str]:
    """A day's lines: its date and count, naming the one person who read that day, else followed
    by a line per person; people holds (address, count) pairs in the order shown. No address
    sits between two numbers, which a right-to-left line would show side by side."""
    counted = "קריאה אחת" if total == 1 else f"{total} קריאות"
    if len(people) == 1:
        [(address, _)] = people
        return [f"{fmt(day)} — {counted} ({address})"]
    return [f"{fmt(day)} — {counted}", *(f"• {address}: {count}" for address, count in people)]


def previous_request(text: str, intent) -> str:
    """The previous request's context line: what was typed, then its intent and arguments."""
    arguments = intent.model_dump(exclude_none=True, exclude={"intent", "operations"})
    shown = "; ".join(f"{name}={value}" for name, value in arguments.items())
    return f"{PREVIOUS_TITLE}: {text}\n{intent.intent}: {shown}"


def no_bill_to_update(apartment, meter_types: list) -> str:
    """meter_types: the requested types no bill of the apartment holds."""
    kinds = " ו".join(METER_KINDS[t] for t in meter_types)
    return f"לדירה {apartment} אין חשבון {kinds}, ולכן אין מה לעדכן בו."


def bill_up_to_date(apartment) -> str:
    return (
        f"החשבון האחרון של {apartment} כבר תואם את התעריפים ואת הסכומים הכלולים בשכירות, "
        "ולא נשלח שוב."
    )


def bill_not_updated() -> str:
    return "החשבון לא עודכן."


def bill_updated(property_name, apartment) -> str:
    return f"החשבון של {property_name} / {apartment} עודכן, והדוח המתוקן יישלח."


def update_change(label, new, old) -> str:
    return f"{label}: {new} במקום {old}"


def _prepaid_share(bill_line: dict) -> str:
    """A line's monthly prepaid amount and the allowance it gives the line."""
    if bill_line["allowance"] is None:
        return prepaid_text(None)
    return f"{prepaid_text(bill_line['prepaid'])} לחודש ({_shekels(bill_line['allowance'])})"


def _money(amount) -> str:
    return "—" if amount is None else _shekels(amount)


def _yes_no(flag: bool) -> str:
    return "כן" if flag else "לא"


def update_lines(before: dict, after: dict) -> list[str]:
    """What an update changes in one bill, as its card lists it: each line's price, prepaid
    amount with its allowance and tariff-change note, then the total and the amount to pay;
    empty when none changes."""
    lines = []
    for bill_line, was in zip(after["meters"], before["meters"], strict=True):
        meter_type = bill_line["type"]
        name = meter_name(meter_type, bill_line["serial"])
        if bill_line["price"] != was["price"]:
            new, old = (
                price_text(meter_type, bill_line["price"]),
                price_text(meter_type, was["price"]),
            )
            lines.append(update_change(f"{name} · תעריף", new, old))
        if _prepaid_share(bill_line) != _prepaid_share(was):
            label = f"{name} · כלול בשכירות"
            lines.append(update_change(label, _prepaid_share(bill_line), _prepaid_share(was)))
        if bill_line["tariff_changed"] != was["tariff_changed"]:
            new, old = (_yes_no(bill_line["tariff_changed"]), _yes_no(was["tariff_changed"]))
            lines.append(update_change(f"{name} · תעריף השתנה בתוך התקופה", new, old))
    if after["total"] != before["total"]:
        lines.append(update_change("סה״כ", _money(after["total"]), _money(before["total"])))
    if after["to_pay"] != before["to_pay"]:
        new = "—" if after["to_pay"] is None else f"{number(after['to_pay'])} ₪"
        old = "—" if before["to_pay"] is None else f"{number(before['to_pay'])} ₪"
        lines.append(update_change("לתשלום", new, old))
    return lines


def bill_update_card(property_name, apartment, changes: list):
    """changes: (before, after) of each bill the update changes."""
    title = f"לעדכן את החשבון של {property_name} / {apartment} ולשלוח אותו שוב?"
    lines = []
    for before, after in changes:
        lines.append(f"החשבון מיום {fmt(parse_iso(stamp_day(after['created'])))}:")
        lines.extend(update_lines(before, after))
    return title, lines


def bill_kept() -> str:
    return "החשבון לא בוטל."


def bill_voided(property_name, apartment, start: date, end: date) -> str:
    return f"החשבון של {property_name} / {apartment} מ־{fmt(start)} עד {fmt(end)} בוטל."


def bill_void_sent(address) -> str:
    return f"נשלח מייל ל־{address} שהחשבון בטל."


def bill_void_failed(address) -> str:
    return (
        f"שליחת המייל על ביטול החשבון ל־{address} נכשלה. "
        "כדאי להודיע בעצמך למי שקיבל את הדוח שלו שהחשבון בטל."
    )


def bill_void_email(
    property_name, apartment, start: date, end: date, created: date, to_pay: int
) -> str:
    """to_pay is the cancelled bill's amount to pay; a bill is reported, and so voided by email,
    only once every line is priced."""
    return (
        f"החשבון של {property_name} / {apartment} מ־{fmt(start)} עד {fmt(end)}, מיום "
        f"{fmt(created)}, על סך {number(to_pay)} ₪, בוטל.\nיש להתעלם מהדוח שנשלח עליו."
    )


def link_property(meter_type, serial, serial_uncertain, property_names):
    title = f"{meter_name(meter_type, serial)} עדיין לא מקושר לדירה. לאיזה נכס הוא שייך?"
    doubt = [serial_doubt(serial)] if serial_uncertain else []
    if property_names:
        return title, [*doubt, "אפשר לבחור נכס קיים, או לכתוב כתובת של נכס חדש."]
    return title, [*doubt, "אין עדיין נכסים. מהי כתובת הנכס?"]


def near_serial(meter_type, read, known):
    return f"האם זה {meter_name(meter_type, known)}?", [
        f"המספר הסידורי נקרא כ־{read}, ספרה אחת שונה ממנו.",
        "אם זה מונה אחר, אפשר לבחור מונה חדש או לכתוב את המספר הנכון.",
    ]


def serial_choice():
    return "איזה מספר הוא המספר הסידורי של המונה?", [
        "במונה יש כמה מספרים שכל אחד מהם יכול להיות המספר הסידורי. אפשר גם לכתוב את המספר הנכון."
    ]


def new_meter(serial) -> str:
    return f"מונה חדש: {serial}"


def serial_doubt(serial) -> str:
    return (
        f"ספרה במספר הסידורי {serial} לא נקראה בוודאות. אם המספר שגוי, אפשר לכתוב את המספר הנכון."
    )


def link_apartment(property_name, apartment_names):
    title = f"לאיזו דירה ב{property_name}?"
    if apartment_names:
        return title, ["אפשר לבחור דירה קיימת, או לכתוב מזהה של דירה חדשה."]
    return title, ["אין עדיין דירות בנכס. מהו מזהה הדירה?"]


# By the link question's field: the noun for the record it asks about, and "new" in that noun's
# gender, for the button that keeps a typed name as new.
NAME_KINDS = {"property": ("נכס", "חדש"), "apartment": ("דירה", "חדשה")}


def near_name(field, typed, match):
    noun, _ = NAME_KINDS[field]
    return f"האם התכוונת ל{noun} {match}?", [f"לא מצאתי {noun} בשם {typed}."]


def new_name(field, typed) -> str:
    noun, new = NAME_KINDS[field]
    return f"{noun} {new}: {typed}"


# What a question card asks, for an owner who says they do not understand it; by card kind.
EXPLANATIONS = {
    "property": 'כתובת הנכס, למשל "לאונר 18". אם הנכס כבר קיים, אפשר לכתוב את הכתובת שלו.',
    "apartment": 'מזהה הדירה הוא מספר הדירה, או זיהוי מילולי לפי בחירתך, למשל "דירה קדמית".',
    "hint": (
        "כל כמה חודשים בדרך כלל מפיקים חשבון לדירה. כשמונה לא חויב זמן רב יותר, "
        "אציע להפיק חשבון. אפשר לבחור באחד הכפתורים או לכתוב מספר חודשים בין 1 ל־24."
    ),
    "tariffs": (
        "אלה המחירים לקוט״ש חשמל ולקוב מים, כולל מע״מ, שלפיהם תחושב העלות מהתאריך שבכרטיס. "
        "אפשר לאשר, להקליד מחיר או תאריך אחרים, או לבטל."
    ),
    "tariffs_ask": (
        "כדי לחשב עלות בכסף צריך את המחיר לקוט״ש חשמל ולקוב מים, כולל מע״מ. "
        'אפשר להקליד אותם, למשל "חשמל 0.64, מים 15.6", או לצלם חשבון קודם שהם מופיעים בו.'
    ),
    "correction": (
        "זה תיקון של נתונים שכבר נשמרו: הכרטיס מראה מה ישתנה ואיך ישתנו הצריכה והעלות. "
        "אישור ישמור את התיקון, וביטול ישאיר הכול כפי שהיה."
    ),
}


SAVE_TARIFFS_LABEL = "אישור ושמירה"


def price_text(meter_type, price) -> str:
    """A price per unit, with as many decimals as it was given (up to four)."""
    if price is None:
        return f"{METER_KINDS[meter_type]}: אין תעריף"
    shown = f"{price:.4f}".rstrip("0").rstrip(".")
    return f"{METER_KINDS[meter_type]}: ₪ {shown} ל{UNITS[meter_type]}"


TARIFFS_HOW = "אפשר להקליד אותם, או לצלם חשבון קודם."

# Where a tariffs card's effective date came from -> the reason the card gives beside it.
TARIFF_DATE_REASONS = {
    "bill": " (תאריך הסוף של חשבון)",
    "statement": " (לפי התאריך בחשבון)",
    "sent_day": " (יום שליחת התמונה)",
    None: "",
}


def tariffs_ask(later: date | None):
    """later is the effective date of the earliest saved tariff when every saved tariff starts
    after the date the request needs prices for, else None."""
    lines = [TARIFFS_HOW]
    if later is not None:
        lines.insert(
            0,
            f"התעריף השמור בתוקף רק מ־{fmt(later)}. "
            "כדי להחיל אותו גם לפני כן, אפשר לכתוב מאיזה תאריך.",
        )
    return "חסרים תעריפים", lines


def tariffs_card(
    prices: dict,
    effective: date,
    date_from: str | None,
    from_statement: bool,
    ex_vat: dict | None,
    carried_from: date | None,
):
    """prices and ex_vat map a meter type to its price; date_from names where the effective date
    came from (a key of TARIFF_DATE_REASONS); from_statement marks a card read from a statement
    photo; carried_from is the effective date of the later tariff a price was carried from, None
    when none was. The lines follow METER_KINDS, whatever order a stored map holds its keys in."""
    if ex_vat is None:
        lines = [price_text(t, prices[t]) for t in METER_KINDS if t in prices]
        lines.append("כולל מע״מ.")
        if all(price is None for price in prices.values()):
            lines.append(f"אין מחירים לשמירה. {TARIFFS_HOW}")
    else:
        lines = [price_text(t, ex_vat[t]) + " (בלי מע״מ)" for t in METER_KINDS if t in ex_vat]
        lines.append(
            "המחירים בחשבון אינם כוללים מע״מ, ולכן לא יישמרו. אפשר להקליד את התעריפים כולל מע״מ."
        )
    lines.append(f"בתוקף מ־{fmt(effective)}{TARIFF_DATE_REASONS[date_from]}")
    if date_from == "sent_day":
        lines.append("אם התעריפים בתוקף מתאריך מוקדם יותר, אפשר לכתוב אותו.")
    if carried_from is not None:
        lines.append(f"מחיר שלא הוזן נלקח מהתעריף השמור, שבתוקף מ־{fmt(carried_from)}.")
    title = "תעריפים מחשבון קודם" if from_statement else "תעריפים"
    return title, lines


def tariffs_saved(effective: date) -> str:
    return f"התעריפים נשמרו, בתוקף מ־{fmt(effective)}."


def tariffs_not_missing() -> str:
    return (
        "כל החשבונות כבר מתומחרים, ולכן בקשת התעריפים בוטלה. "
        "תעריפים חדשים אפשר להקליד בכל עת, והם יחולו מהיום."
    )


def tariffs_cancelled() -> str:
    return "התעריפים לא נשמרו."


def every_months(months: int) -> str:
    if months == 1:
        return "כל חודש"
    if months == 2:
        return "כל חודשיים"
    return f"כל {months} חודשים"


def link_hint(apartment, property_name):
    return (
        f"כל כמה חודשים בדרך כלל מפיקים חשבון ל{property_name} / {apartment}?",
        ["אפשר לבחור, או לכתוב מספר חודשים."],
    )


def hint_line(months: int) -> str:
    return f"הצעה להפיק חשבון: {every_months(months)}"


def link_confirm(
    meter_type,
    serial,
    property_name,
    property_new,
    apartment,
    apartment_new,
    value,
    value_uncertain,
    d: date,
    sent_day: bool,
    taken_day: bool,
    alternatives,
    position,
    hint_months,
    prepaid,
    replaced_serial,
):
    """hint_months and prepaid are None when the apartment exists, since its hint and amounts
    are set already."""
    title, reading_lines = reading_card(
        meter_type,
        serial,
        apartment,
        property_name,
        value,
        value_uncertain,
        d,
        sent_day,
        taken_day,
        alternatives,
        position,
    )
    lines = []
    if property_new:
        lines.append(f"נכס חדש: {property_name}")
    if apartment_new:
        lines.append(f"דירה חדשה: {apartment}")
    lines += reading_lines
    if hint_months is not None:
        lines.append(hint_line(hint_months))
    if prepaid is not None:
        lines.append(prepaid_line(prepaid))
    if replaced_serial is not None:
        lines.append(f"המונה {replaced_serial} יוחלף במונה הזה ויסומן כלא פעיל.")
    return f"סיכום לפני שמירה: {title}", lines


def property_label(name) -> str:
    return f"נכס {name}"


def apartment_label(name) -> str:
    return f"דירה {name}"


def reading_label(meter_type, serial, d: date) -> str:
    return f"קריאה של {meter_name(meter_type, serial)} מ־{fmt(d)}"


def tariff_label(effective: date) -> str:
    return f"התעריף מ־{fmt(effective)}"


def change_line(record_label, field_label, old, new) -> str:
    return f"{record_label} · {field_label}: {new} במקום {old}"


# A stretch whose later reading is lower than its earlier one, with no reset between: no
# consumption, but a sign that a reading's value or date is wrong.
READINGS_RUN_BACK = "הקריאות יורדות, אין צריכה תקינה"


def _figures_text(meter_type, figures) -> str:
    """A stretch's units, its charge and, against a priced charge, its prepaid allowance; None is
    a meter with no unbilled use."""
    if figures is None:
        return "אין צריכה שלא חויבה"
    if figures.units < 0:
        return READINGS_RUN_BACK
    unit = UNITS[meter_type]
    parts = [f"{number(figures.units)} {unit}"]
    parts.append("אין תעריף" if figures.amount is None else f"עלות {_shekels(figures.amount)}")
    if _deducts(figures.amount, figures.allowance):
        parts.append(f"בניכוי הכלול בשכירות {_shekels(figures.allowance)}")
    return ", ".join(parts)


def _stretch(billed: bool, start: date) -> str:
    return f"החשבון מ־{fmt(start)}" if billed else f"הצריכה שלא חויבה מ־{fmt(start)}"


def priced_line(
    property_name, apartment, meter_type, serial, start: date, billed: bool, figures
) -> str:
    """One meter's stretch, a bill's line when billed, else its unbilled use, as the tariffs now
    price it."""
    return (
        f"{property_name} / {apartment} · {meter_name(meter_type, serial)}, "
        f"{_stretch(billed, start)}: {_figures_text(meter_type, figures)}"
    )


def _side(label, start: date | None, meter_type, figures) -> str:
    since = "" if figures is None or start is None else f"מ־{fmt(start)}, "
    return f"{label}: {since}{_figures_text(meter_type, figures)}"


def figure_line(
    property_name,
    apartment,
    meter_type,
    serial,
    start: date,
    before_start: date | None,
    billed: bool,
    before_type,
    before,
    after,
) -> str:
    """One meter's stretch whose figures a correction changes, a line each for before and after
    the change; before and after are its Figures, each worded in the units of that side's meter
    type, and before_start is None when the meter had no stretch before."""
    stretch = "החשבון" if billed else "הצריכה שלא חויבה"
    return "\n".join(
        [
            f"{property_name} / {apartment} · {meter_name(meter_type, serial)}, {stretch}:",
            _side("לפני התיקון", before_start, before_type, before),
            _side("אחרי התיקון", start, meter_type, after),
        ]
    )


def correction_card(lines: list[str]):
    return "תיקון נתונים שמורים", lines


def correction_saved() -> str:
    return "התיקון נשמר."


def correction_cancelled() -> str:
    return "התיקון בוטל, ודבר לא השתנה."


def correction_changed() -> str:
    return "הנתונים השתנו מאז שהוצג התיקון, ולכן הוא לא נשמר. זה התיקון לפי הנתונים הנוכחיים:"


def card_changed() -> str:
    return "הנתונים השתנו מאז שהוצג הכרטיס, ולכן הפעולה לא בוצעה. זה הכרטיס לפי הנתונים הנוכחיים:"


def card_gone() -> str:
    return "הרשומה שהכרטיס הזה נשען עליה כבר לא קיימת, ולכן הוא בוטל. אפשר לכתוב את הבקשה מחדש."


def correction_replaced() -> str:
    return "התיקון הקודם בוטל, וזה התיקון החדש:"


def correction_gone() -> str:
    return (
        "הרשומה שביקשת לתקן כבר לא קיימת, ולכן התיקון לא נשמר. "
        "אפשר לכתוב אותו מחדש לפי הנתונים הנוכחיים."
    )


def nothing_to_correct() -> str:
    return "הערכים האלה כבר רשומים, ולכן אין מה לתקן. אם הכוונה לרשומה אחרת, אפשר לכתוב לאיזו."


def duplicate_property(name) -> str:
    return (
        f"כבר קיים נכס בשם {name}, ולכן התיקון לא נשמר. אפשר לבחור שם אחר, או לאחד את שני הנכסים."
    )


def duplicate_apartment(name, property_name) -> str:
    return (
        f"ב{property_name} כבר קיימת דירה בשם {name}, ולכן התיקון לא נשמר. "
        "אפשר לבחור שם אחר, או לאחד את שתי הדירות."
    )


def same_day_clash(serial, d: date) -> str:
    return (
        f"למונה {serial} כבר יש קריאה מ־{fmt(d)}, ולכן התיקון לא נשמר. "
        "אפשר לבחור תאריך אחר, או למחוק קודם את הקריאה הקיימת."
    )


def serial_taken(serial) -> str:
    return (
        f"המספר {serial} שייך למונה מסוג אחר או בדירה אחרת, ולכן התיקון לא נשמר. "
        "אפשר לבדוק את המספר ולכתוב אותו שוב."
    )


def live_meter_exists(meter_type, apartment) -> str:
    return (
        f"בדירה {apartment} כבר יש מונה {METER_KINDS[meter_type]} פעיל, ולכן התיקון לא נשמר. "
        "אפשר להוציא קודם את המונה הפעיל משימוש, ואז לתקן שוב."
    )


def one_serial_at_a_time() -> str:
    return (
        "ההודעה משנה מספר סידורי של מונה קיים יחד עם מספר של מונה אחר, ולכן התיקון לא נשמר. "
        "אפשר לתקן מספר אחד, לאשר, ואז לתקן את הבא."
    )


def duplicate_tariff(effective: date) -> str:
    return (
        f"כבר קיים תעריף מ־{fmt(effective)}, ולכן התיקון לא נשמר. "
        "אפשר לתקן את התעריף הקיים, או לבחור תאריך אחר."
    )


# The way out of a state two operations of one message reach together and neither alone.
ONE_PER_MESSAGE = "אפשר לתקן דבר אחד בכל הודעה, ולאשר כל אחד בנפרד."


def owner_only() -> str:
    return "את השינוי הזה יכול לעשות רק בעל החשבון, אז אפשר לבקש ממנו."


def delegate_label(address) -> str:
    return f"המורשה {address}"


def access_lost(address) -> str:
    return f"הגישה של {address} לחשבון תיפסק."


def access_gained(address) -> str:
    return f"הגישה לחשבון תינתן ל־{address}."


def signup_not_allowed(address, admin) -> str:
    return (
        f"הכתובת {address} אינה ברשימת הכתובות המורשות להירשם."
        f" לקבלת גישה פנו למנהל המערכת: {admin}."
    )


def waiting_card_lost(address) -> str:
    return f"כרטיס שממתין אצל {address} יימחק."


def unknown_delegate(address) -> str:
    return f"לא מצאתי מורשה בכתובת {address}. אפשר לכתוב את הכתובת כפי שהמורשה נכנס איתה."


def delegate_exists(address) -> str:
    return f"{address} כבר מורשה בחשבון הזה. אפשר לכתוב כתובת אחרת."


def address_taken() -> str:
    return "הכתובת הזו כבר בשימוש בחשבון אחר. אפשר לכתוב אחרת."


def delegate_not_removable(address) -> str:
    return (
        f"מורשה לא נמחק כתיקון, ולכן {address} נשאר. "
        f'אפשר לבקש להסיר אותו, למשל "הסר את המורשה {address}".'
    )


def delegate_add_card(address) -> tuple[str, list[str]]:
    return (
        "הוספת מורשה",
        [f"הכתובת {address} תוכל לצלם מונים, לשאול ולתקן נתונים בחשבון הזה."],
    )


def delegate_remove_card(address) -> tuple[str, list[str]]:
    return ("הסרת מורשה", [access_lost(address)])


def delegate_added(address) -> str:
    return f"הכתובת {address} נוספה. בכניסה עם Google היא תגיע ישר לחשבון הזה."


def delegate_removed(address) -> str:
    return f"הכתובת {address} הוסרה. בכניסה הבאה שלה ייפתח לה חשבון ריק משלה."


def delegates_list(addresses: list[str]) -> str:
    return f"המורשים בחשבון: {', '.join(addresses)}."


def no_delegates() -> str:
    return f"אין מורשים בחשבון. {DELEGATE_HINT}"


def delegates_unchanged() -> str:
    return "המורשים לא השתנו."


def own_address() -> str:
    return "זו הכתובת שלך, בעלת החשבון. אפשר לכתוב כתובת אחרת."


def delegate_gone(address) -> str:
    return f"{address} כבר לא מורשה בחשבון, ולכן אין מה להסיר. אפשר לבקש את רשימת המורשים."


def delegate_ask_card() -> tuple[str, list[str]]:
    return ("איזו כתובת להוסיף כמורשה?", [FIELD_HOW_TO["delegate_address"]])


def ask_delegate_address() -> str:
    return f"איזו כתובת? {FIELD_HOW_TO['delegate_address']}"


def delegate_address_changed() -> str:
    return "הגישה של אחת הכתובות השתנתה בינתיים, ולכן התיקון לא נשמר. אפשר לכתוב אותו שוב."


def correction_too_large(size) -> str:
    return (
        f"התיקון נוגע ב־{number(size)} רשומות, יותר ממה שאפשר לשמור בבת אחת, ולכן לא נשמר. "
        "אפשר לחלק אותו לכמה הודעות."
    )


def merged_display_differs(meter_type, serial, position) -> str:
    return (
        f"שימו לב: ב{meter_name(meter_type, serial)} נשאר המספר {POSITION_NAMES[position]}, "
        "ולא זה של המונה שמתמזג אליו."
    )


def meter_removed(meter_type, serial, swept=0) -> str:
    """swept is how many readings go with the meter without a line of their own on the card; with
    none, the meter goes because the change took its last reading."""
    name = meter_name(meter_type, serial)
    if swept == 0:
        return f"{name} יימחק, כי לא נשארו לו קריאות."
    if swept == 1:
        return f"{name} יימחק, עם הקריאה שלו."
    return f"{name} יימחק, עם {number(swept)} הקריאות שלו."


def replacement_undone(meter_type, serial) -> str:
    return f"{meter_name(meter_type, serial)} יחזור להיות פעיל."


def reading_removed(label, value) -> str:
    return f"{label}, {number(value)}, תימחק."


def tariff_removed(label) -> str:
    return f"{label} יימחק."


def apartment_removed(name) -> str:
    return f"דירה {name} תימחק."


def property_removed(name) -> str:
    return f"נכס {name} יימחק."


def single_counter_display(serial) -> str:
    return (
        f"למונה {serial} יש מספר אחד בלבד, ולכן אין מה לבחור בתצוגה שלו. אפשר לתקן את הקריאה עצמה."
    )


def out_of_order(serial, earlier, later) -> str:
    return (
        f"שימו לב: במונה {serial} הקריאה {dated_value(later)} "
        f"נמוכה מהקריאה שלפניה, {dated_value(earlier)}."
    )


def display_past_readings(meter_type, serial, readings: list[dict]) -> list[str]:
    """The readings a display change leaves as they are, each still correctable by its value."""
    head = (
        f"השינוי ישפיע על צילומים הבאים בלבד. הקריאות שכבר נשמרו ב{meter_name(meter_type, serial)} "
        "נשארות כפי שהן, ואפשר לתקן כל אחת מהן בנפרד:"
    )
    return [head, *[dated_value(r) for r in readings]]


# How an account with no apartment starts.
START_HINT = "אפשר להתחיל בצילום של מונה מים או חשמל: אזהה אותו ואציע לאיזו דירה לשייך."


# How an owner adds a delegate, for an owner told there are none.
DELEGATE_HINT = 'אפשר גם להוסיף מורשה שיצלם במקומך: כותבים "הוסף מורשה name@example.com".'


def welcome(role, account) -> str:
    """A new address's first message: an owner's account is its own, new and empty; a delegate
    is told whose account it works in, and that reports go to that owner."""
    if role == OWNER:
        return f"שלום. החשבון חדש ועדיין ריק.\n{START_HINT}"
    return (
        f"שלום. נוספת כמורשה בחשבון של {account}: אפשר לצלם מונים, לשאול ולתקן נתונים. "
        f"דוחות החשבונות נשלחים במייל ל־{account}."
    )


def greeting(unbilled: list[tuple[str, str, date, bool]], today: date) -> str:
    """unbilled lists (apartment, meter type, billing start, has a reading after it) of each
    meter unbilled past its apartment's hint. The greeting offers a bill only when one of them has
    a reading to bill; otherwise it says to photograph the meters first."""
    lines = [
        f"{name}: מונה ה{METER_KINDS[meter_type]} לא חויב מאז {fmt(start)} "
        f"({(today - start).days} ימים)."
        for name, meter_type, start, _ in unbilled
    ]
    billable = any(newer for *_, newer in unbilled)
    closing = (
        "אפשר לבקש חשבון, או לצלם את המונים."
        if billable
        else "אפשר לצלם את המונים, ואז להפיק חשבון."
    )
    return "\n".join(["ברוך הבא.", *lines, closing])


def reminder_subject() -> str:
    return "תזכורת לסוף החודש: קריאות מונים וחשבונות"


def reminder_no_reading(property_name, apartment, latest: date) -> str:
    return f"{property_name} / {apartment}: אין קריאה מאז {fmt(latest)}. כדאי לצלם את המונים."


def reminder_declined(property_name, apartment, meter_type, serial, start: date) -> str:
    return (
        f"{property_name} / {apartment}: {meter_name(meter_type, serial)} לא חויב מאז "
        f"{fmt(start)}, וההצעה להפיק חשבון נדחתה."
    )


# Closes the reminder's declined lines, whose meters each have a reading to bill.
REMINDER_BILL_HINT = "אפשר לבקש חשבון בצ׳אט."


def reminder_email(lines: list[str]) -> str:
    return "\n".join(["תזכורת לסוף החודש:", *lines])


def which_place(unknown) -> str:
    """The place question's title; unknown is the name that matched no apartment, or None."""
    if unknown is None:
        return "לאיזו דירה הכוונה?"
    return f"לא מצאתי דירה בשם {unknown}. לאיזו דירה הכוונה?"


def no_apartments() -> str:
    return "אין עדיין דירות. אפשר להתחיל בצילום של מונה."


def options_reply(names: list[str]) -> str:
    """What the assistant can do, with the account's own apartment names; names is empty for an
    account with no apartment yet."""
    if not names:
        return START_HINT
    return (
        "אני יכול לעזור כך: לקרוא צילום של מונה; להפיק חשבון, "
        f'למשל "סכם את הצריכה לדירה {names[0]}"; לבטל את החשבון האחרון של דירה; לרשום שדירה '
        "ריקה; לשמור מחירי חשמל ומים; ולתקן כל נתון שנשמר, "
        f'למשל "הקריאה הקודמת היא 843". הדירות בחשבון: {", ".join(names)}.'
    )


def not_offered(names: list[str]) -> str:
    return f"את זה עוד אי אפשר לעשות כאן. {options_reply(names)}"


def unknown_record(names: list[str]) -> str:
    return f"לא מצאתי את מה שביקשת לשנות, ולכן דבר לא השתנה. {options_reply(names)}"


def bare_input(value) -> str:
    return (
        f'על מה "{value}"? אין כרטיס שמחכה לתשובה, ולכן דבר לא נשמר. '
        'אפשר לכתוב משפט שלם, למשל "הקריאה הקודמת היא 843", או לצלם את המונה.'
    )


def how_to_reply(how_to) -> str:
    return f"{how_to} אפשר לכתוב את זה כאן, ואציג מה ישתנה לפני שמירה."


def which_record(labels: list[str]) -> str:
    return f"לאיזו מהן הכוונה? {'; '.join(labels)}. אפשר לכתוב שוב ולציין אחת מהן."


def nothing_changed() -> str:
    return "זה כבר מה שרשום בכרטיס, ולכן לא שיניתי דבר."


def card_help(labels: list[str]) -> str:
    """What a card takes, for an answer it cannot; labels are its buttons'."""
    if not labels:
        return 'בכרטיס הזה אפשר לכתוב את התשובה, לתקן במילים כל פרט שמופיע בו, או לכתוב "בטל".'
    return (
        f"בכרטיס הזה אפשר לבחור: {' / '.join(labels)}; לתקן במילים כל פרט שמופיע בו; "
        'או לכתוב "בטל".'
    )


def photo_help() -> str:
    return (
        "על צילום שלא נשמר אפשר לכתוב את המספר הסידורי, את הקריאה, את התאריך או את סוג המונה, "
        "או לכתוב שזה חשבון קודם, והצילום ייקרא שוב."
    )


def photo_not_reopenable() -> str:
    return (
        "את הצילום הזה אי אפשר לקרוא שוב: הוא כבר שמור בקריאה, בתעריף או בכרטיס שממתין, "
        "או שצולם בחשבון אחר. אפשר לתקן את הרשומה השמורה בכתיבה, למשל "
        '"הקריאה האחרונה היא 845", או לשלוח צילום חדש.'
    )


def question_cancelled() -> str:
    return "השאלה בוטלה, ודבר לא השתנה."


def prepaid_line(prepaid: dict) -> str:
    """An apartment's monthly prepaid amount per meter type."""
    return (
        f"כלול בשכירות בכל חודש: חשמל {prepaid_text(prepaid['electricity'])} · "
        f"מים {prepaid_text(prepaid['water'])}"
    )


def prepaid_text(monthly: int | None) -> str:
    """A monthly prepaid amount, or that there is none."""
    return "ללא" if monthly is None else f"{number(monthly)} ₪"


def field_value(kind: str, value) -> str:
    """A card field's current value as a question names it; kind is the field's value kind."""
    if kind == "prepaid":
        return prepaid_text(value)
    if value is None:
        return EMPTY_VALUE
    if kind in ("date", "future_date", "optional_date"):
        return fmt(parse_iso(value))
    if kind == "meter_type":
        return METER_KINDS[value]
    if kind == "flag":
        return "כן" if value else "לא"
    if kind == "display":
        return POSITION_NAMES[value]
    if kind == "photo_kind":
        return PHOTO_KIND_NAMES[value]
    return str(value)


# Editable fields, keyed by the concept a field stands for; record variants that mean the same
# thing (a card's date and a reading's date) share one entry. Every question carries {current},
# the value on record.
FIELD_LABELS = {
    "value": "הקריאה",
    "date": "התאריך",
    "serial": "המספר הסידורי",
    "meter_type": "סוג המונה",
    "property": "הנכס",
    "apartment": "הדירה",
    "hint_months": "כל כמה חודשים מפיקים חשבון",
    "prepaid_electricity": "סכום החשמל הכלול בשכירות לחודש",
    "prepaid_water": "סכום המים הכלול בשכירות לחודש",
    "electricity_price": "מחיר החשמל",
    "water_price": "מחיר המים",
    "resets": "איפוס המונה",
    "display": "המספר בתצוגה",
    "retired_at": "תאריך הוצאת המונה משימוש",
    "property_name": "שם הנכס",
    "apartment_name": "שם הדירה",
    "effective_date": "תאריך תחילת התעריף",
    "delegate_address": "כתובת המייל",
    "photo_kind": "סוג התמונה",
}

FIELD_QUESTIONS = {
    "value": "מה הקריאה הנכונה? (רשומה: {current})",
    "date": "מה התאריך הנכון? (רשום: {current})",
    "serial": "מה המספר הסידורי הנכון? (רשום: {current})",
    "meter_type": "האם זה מונה מים או מונה חשמל? (רשום: {current})",
    "property": "לאיזה נכס זה שייך? (רשום: {current})",
    "apartment": "לאיזו דירה זה שייך? (רשומה: {current})",
    "hint_months": "כל כמה חודשים בדרך כלל מפיקים חשבון לדירה? (רשום: {current})",
    "prepaid_electricity": "איזה סכום לחשמל כלול בשכירות בכל חודש? (רשום: {current})",
    "prepaid_water": "איזה סכום למים כלול בשכירות בכל חודש? (רשום: {current})",
    "electricity_price": "מה מחיר החשמל לקוט״ש? (רשום: {current})",
    "water_price": "מה מחיר המים לקוב? (רשום: {current})",
    "resets": "האם המונה התאפס בקריאה הזו? (רשום: {current})",
    "display": "איזה מספר בתצוגה הוא הקריאה של המונה, העליון או התחתון? (רשום: {current})",
    "retired_at": "מתי הוצא המונה משימוש? (רשום: {current})",
    "property_name": "מה שם הנכס? (רשום: {current})",
    "apartment_name": "מה שם הדירה? (רשום: {current})",
    "effective_date": "מאיזה תאריך התעריף בתוקף? (רשום: {current})",
    "delegate_address": "מה כתובת המייל הנכונה של המורשה? (רשומה: {current})",
    "photo_kind": "האם בתמונה מונה או חשבון קודם? (רשום: {current})",
}

FIELD_HOW_TO = {
    "value": "כותבים את המספר שעל המונה, עם הספרה שאחרי הנקודה.",
    "date": "כותבים תאריך שלא אחרי היום, למשל 31/10/2026.",
    "serial": "כותבים את המספר הסידורי כפי שהוא מופיע על המונה.",
    "meter_type": 'כותבים "מים" או "חשמל".',
    "property": "כותבים את שם הנכס.",
    "apartment": "כותבים את שם הדירה.",
    "hint_months": "כותבים מספר חודשים בין 1 ל־24.",
    "prepaid_electricity": "כותבים סכום שלם בשקלים, או 0 אם השכירות אינה כוללת חשמל.",
    "prepaid_water": "כותבים סכום שלם בשקלים, או 0 אם השכירות אינה כוללת מים.",
    "electricity_price": "כותבים מחיר בשקלים לקוט״ש, גדול מאפס.",
    "water_price": "כותבים מחיר בשקלים לקוב, גדול מאפס.",
    "resets": 'כותבים "כן" אם המונה התאפס, או "לא" אם לא.',
    "display": 'כותבים "עליון" או "תחתון".',
    "retired_at": "כותבים את התאריך שבו הוצא המונה משימוש, או משאירים ריק.",
    "property_name": "כותבים את השם החדש של הנכס.",
    "apartment_name": "כותבים את השם החדש של הדירה.",
    "effective_date": "כותבים את התאריך שממנו התעריף בתוקף, גם אם הוא עוד לא הגיע.",
    "delegate_address": "כותבים את כתובת המייל המלאה של המורשה, למשל name@example.com.",
    "photo_kind": 'כותבים "מונה" אם בתמונה מונה, או "חשבון" אם זה חשבון קודם.',
}
