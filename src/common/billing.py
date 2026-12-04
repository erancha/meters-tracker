"""Billing arithmetic over a meter's stored readings; pure functions on the store's plain dicts.

Invariants:
- Readings arrive sorted by date, seq. A reading's key is "<date>#<seq>".
- A reading's value and every difference of values hold one decimal (reading_value), as the
  meter shows it.
- A meter's billing start is the reading its billed_to names (the end of its latest bill), or its
  earliest counted reading while it has never been billed.
- A reading flagged late was dated on or before the billing start; it is kept as history and no
  bill counts it.
- A reading flagged resets (meter replaced or reset) ends one accumulation stretch at the reading
  before it and starts a new stretch at itself; units are the sum over stretches.

Core pieces:
- reading_value: a value or a difference of values to one decimal, a whole one as an int
- counted / billing_start / unbilled / is_late: which readings count and where the next bill starts
- units / first_drop / end_choice: units over a stretch, the first place its value runs back
  with no reset, and the readings a requested end date can mean
- line / priced: one meter's units, price and amount on a bill, priced on its end reading's
  date
- unbilled_days / past_hint: how long a meter has gone unbilled, and whether a stretch has
  reached its apartment's hint
- tariff_on / price_in / charge / total / apartment_meters: tariffs, prices, a bill's total and
  its meters
- allowance / charged / due / to_pay / sums: a line's prepaid allowance for its stretch's days,
  its charge after it, and the bill's amount due and its amount to pay rounded down to tens
- span / covering_end / key_day: the days a stored bill covers, the end of the bill covering a
  late reading's date, and the date of a reading key
"""

import math
from dataclasses import dataclass
from datetime import date
from itertools import pairwise

from common.dates import add_months, parse_iso

PRICES = {"electricity": "electricity_per_kwh", "water": "water_per_m3"}


@dataclass(frozen=True)
class EndChoice:
    """The unbilled readings a requested end date can mean: the one dated that day, else the
    nearest on each side of it."""

    exact: dict | None
    before: dict | None
    after: dict | None


@dataclass(frozen=True)
class Line:
    """One meter's figures on a bill. price and amount are None when no tariff prices the meter;
    prepaid is the monthly amount the tenant prepays for its type and allowance the part of it the
    stretch's days take, both None when the apartment has none."""

    serial: str
    type: str
    start: dict
    end: dict
    units: float
    price: float | None
    amount: float | None
    tariff_changed: bool
    prepaid: int | None
    allowance: float | None


def _key(reading: dict) -> str:
    return f"{reading['date']}#{reading['seq']}"


def counted(readings: list) -> list:
    return [r for r in readings if not r.get("late")]


def billing_start(meter: dict, readings: list) -> dict | None:
    billed_to = meter["billed_to"]
    if billed_to is not None:
        for r in readings:
            if _key(r) == billed_to:
                return r
        raise ValueError(f"meter {meter['serial']} is billed to {billed_to}, which is no reading")
    return next(iter(counted(readings)), None)


def unbilled(meter: dict, readings: list) -> list:
    start = billing_start(meter, readings)
    if start is None:
        return []
    return [r for r in counted(readings) if _key(r) > _key(start)]


def is_late(meter: dict, readings: list, day: str) -> bool:
    return meter["billed_to"] is not None and day <= billing_start(meter, readings)["date"]


def reading_value(value: float) -> float:
    """value to one decimal, whole as an int: subtracting one-decimal floats leaves residue
    (725.4 - 700.1 is 25.299999999999955), and a whole value shows with no decimal."""
    kept = round(value, 1)
    return int(kept) if kept.is_integer() else kept


def units(readings: list, start: dict, end: dict) -> float:
    in_stretch = [r for r in counted(readings) if _key(start) <= _key(r) <= _key(end)]
    total = 0
    stretch_start = start
    for previous, current in pairwise(in_stretch):
        if current["resets"]:
            total += previous["value"] - stretch_start["value"]
            stretch_start = current
    return reading_value(total + end["value"] - stretch_start["value"])


def first_drop(readings: list, start: dict, end: dict) -> tuple[dict, dict] | None:
    """The first pair of consecutive counted readings of the stretch from start to end whose value
    falls with no reset at the later one; None when the value never runs back. A stretch with
    negative units has one, and no bill counts it."""
    in_stretch = [r for r in counted(readings) if _key(start) <= _key(r) <= _key(end)]
    for earlier, later in pairwise(in_stretch):
        if later["value"] < earlier["value"] and not later["resets"]:
            return earlier, later
    return None


def end_choice(readings: list, start: dict, day: str) -> EndChoice:
    later = [r for r in counted(readings) if _key(r) > _key(start)]
    exact = [r for r in later if r["date"] == day]
    if exact:
        return EndChoice(exact[-1], None, None)
    before = [r for r in later if r["date"] < day]
    after = [r for r in later if r["date"] > day]
    return EndChoice(None, before[-1] if before else None, after[0] if after else None)


def tariff_on(tariffs: list, d: date) -> dict | None:
    effective = [t for t in tariffs if parse_iso(t["effective_date"]) <= d]
    return effective[-1] if effective else None


def charge(units: float, price: float) -> float:
    return round(units * price, 2)


def total(amounts: list) -> float | None:
    """A bill's total of its lines' amounts; None while a line has no price."""
    return None if None in amounts else round(sum(amounts), 2)


def allowance(monthly: int | None, start_day: str, end_day: str) -> float | None:
    """The part of a monthly prepaid amount a stretch's days take, as a year's twelve months
    spread over its days."""
    if monthly is None:
        return None
    days = (parse_iso(end_day) - parse_iso(start_day)).days
    return round(monthly * days * 12 / 365, 2)


def charged(amount: float | None, allowance: float | None) -> float | None:
    """A line's charge after its allowance: never below zero, so an unused allowance stays with
    the owner and never reduces another line."""
    if amount is None or allowance is None:
        return amount
    return round(max(0.0, amount - allowance), 2)


def due(charges: list) -> float | None:
    """A bill's sum of its lines' charges; None while a line has no price."""
    return total(charges)


def to_pay(due_amount: float | None) -> int | None:
    """The amount due rounded down to a multiple of 10, as the owner bills."""
    return None if due_amount is None else math.floor(due_amount / 10) * 10


def sums(lines: list[dict]) -> dict:
    """A bill's total, due and to_pay from its stored lines' amount and allowance."""
    owed = due([charged(bill_line["amount"], bill_line["allowance"]) for bill_line in lines])
    return {
        "total": total([bill_line["amount"] for bill_line in lines]),
        "due": owed,
        "to_pay": to_pay(owed),
    }


def apartment_meters(meters: list, apartment_id: str) -> list:
    return [m for m in meters if m["apartment_id"] == apartment_id and m["retired_at"] is None]


def price_in(tariffs: list, meter_type: str, d: date) -> float | None:
    """The price of meter_type in the tariff in force on d; None when no tariff is in force or
    that tariff leaves the type unpriced."""
    tariff = tariff_on(tariffs, d)
    return None if tariff is None else tariff[PRICES[meter_type]]


def priced(meter_type, units: float, start_day: str, end_day: str, tariffs: list) -> tuple:
    """(price, amount, tariff_changed) of a stretch's units: the price in force on end_day, None
    with its amount when none prices the type, and whether the type's price changed inside: a
    price was in force on start_day and differs from end_day's. A first tariff that starts inside
    the stretch is no change, since no earlier price was replaced."""
    price = price_in(tariffs, meter_type, parse_iso(end_day))
    amount = None if price is None else charge(units, price)
    opening = price_in(tariffs, meter_type, parse_iso(start_day))
    changed = opening is not None and opening != price
    return price, amount, changed


def line(
    meter: dict, readings: list, start: dict, end: dict, tariffs: list, prepaid: int | None
) -> Line:
    counted_units = units(readings, start, end)
    figures = priced(meter["type"], counted_units, start["date"], end["date"], tariffs)
    share = allowance(prepaid, start["date"], end["date"])
    return Line(meter["serial"], meter["type"], start, end, counted_units, *figures, prepaid, share)


def unbilled_days(meter: dict, readings: list, today: date) -> int | None:
    start = billing_start(meter, readings)
    return None if start is None else (today - parse_iso(start["date"])).days


def past_hint(start: date, hint_months: int, day: date) -> bool:
    """Whether day lies hint_months or more after start: the threshold the reading's suggestion,
    the daily greeting and the month-end reminder share."""
    return add_months(start, hint_months) <= day


def span(bill: dict) -> tuple[date, date]:
    """The stored bill's first start date and last end date over its meters."""
    starts = [key_day(bill_line["start"]) for bill_line in bill["meters"]]
    ends = [key_day(bill_line["end"]) for bill_line in bill["meters"]]
    return parse_iso(min(starts)), parse_iso(max(ends))


def covering_end(meter: dict, readings: list, bills: list, day: str) -> str:
    """The end date of the earliest of the apartment's bills that bills the meter up to day or
    later: the bill covering day, a date on or before the meter's billing start."""
    by_key = {_key(r): r for r in readings}
    ends = sorted(
        by_key[bill_line["end"]]["date"]
        for bill in bills
        for bill_line in bill["meters"]
        if bill_line["serial"] == meter["serial"]
    )
    return next(end for end in ends if day <= end)


def key_day(key: str) -> str:
    """The date of a reading key."""
    return key.partition("#")[0]
