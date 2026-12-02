"""The month-end reminder: on which day it goes out, and what it tells an owner.

An owner is told of each apartment that is not vacant and has gone without a reading of any of
its meters for its hint or longer, and of each meter whose bill the owner declined when the
app suggested one and which is still unbilled since. Apartments are ordered by property and
name, and the lines of the first kind come before those of the second. Only the second kind has
readings to bill, so the offer to ask for a bill follows them and appears only with them.

Core pieces:
- due_today: whether a day is the one the reminder goes out on
- lines: the reminder's lines for one account; none when nothing is due
"""

import calendar
from datetime import date

from common import texts
from common.billing import apartment_meters, billing_start, past_hint
from common.dates import parse_iso


def due_today(today: date, days_before: int) -> bool:
    """Whether today is the month's last day less days_before."""
    last_day = calendar.monthrange(today.year, today.month)[1]
    return today.day == last_day - days_before


def lines(store, account, today: date) -> list[str]:
    properties = {p["id"]: p["name"] for p in store.properties(account)}
    meters = store.meters(account)
    apartments = sorted(
        (a for a in store.apartments(account) if not a["vacant"]),
        key=lambda a: (properties[a["property_id"]], a["name"]),
    )
    unread, declined = [], []
    for apartment in apartments:
        place = (properties[apartment["property_id"]], apartment["name"])
        live = sorted(apartment_meters(meters, apartment["id"]), key=lambda m: m["type"])
        readings = {m["serial"]: store.readings(account, m["serial"]) for m in live}
        read_on = [r["date"] for serial_readings in readings.values() for r in serial_readings]
        # An apartment whose meters were never read has no reading date to remind of.
        if read_on:
            latest = parse_iso(max(read_on))
            if past_hint(latest, apartment["hint_months"], today):
                unread.append(texts.reminder_no_reading(*place, latest))
        declined_on = apartment["bill_declined_on"]
        if declined_on is None:
            continue
        for meter in live:
            start = billing_start(meter, readings[meter["serial"]])
            if start is not None and start["date"] <= declined_on:
                start_date = parse_iso(start["date"])
                declined.append(
                    texts.reminder_declined(*place, meter["type"], meter["serial"], start_date)
                )
    return unread + declined + ([texts.REMINDER_BILL_HINT] if declined else [])
