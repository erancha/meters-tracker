"""The readings recorded on each day, counted by the person who recorded them, as one plain reply
rendered from stored data.

- counts: the days of a period with readings on the chosen apartments' meters, newest first,
  each with its count per recorded_by address; a reading counts under its own date, the day
  the meter was read
- reply: the period's header and total, then a line per day
- request: a readings_per_day request, its period (named dates, or months back from its end),
  its person and its place, asking which apartment when the place names none
"""

from collections import Counter, defaultdict
from datetime import date

from common import account, texts
from common.account import Account
from common.dates import add_months, parse_iso
from common.fields import MAX_MONTHS, MIN_MONTHS
from common.flows import Reply, place_question


def counts(
    state: Account, apartments: list[dict], start: date, end: date, person: str | None
) -> list[tuple[date, list[tuple[str, int]]]]:
    """The days from start to end, both included, on which the apartments' meters, retired ones
    included, have readings; person None counts everyone."""
    chosen = {a["id"] for a in apartments}
    # Key: the day read; value: how many readings each address recorded on it
    days: dict[date, Counter] = defaultdict(Counter)
    for meter in state.meters:
        if meter["apartment_id"] not in chosen:
            continue
        for r in state.readings[meter["serial"]]:
            day = parse_iso(r["date"])
            if start <= day <= end and person in (None, r["recorded_by"]):
                days[day][r["recorded_by"]] += 1
    return [
        (day, sorted(days[day].items(), key=lambda pair: (-pair[1], pair[0])))
        for day in sorted(days, reverse=True)
    ]


def reply(rows: list[tuple[date, list[tuple[str, int]]]], start: date, end: date) -> str:
    totals = [sum(n for _, n in people) for _, people in rows]
    lines = [texts.per_day_header(start, end, sum(totals))]
    if not rows:
        lines.append(texts.NO_READINGS_IN_PERIOD)
    lines.extend(
        texts.per_day_line(day, total, people)
        for (day, people), total in zip(rows, totals, strict=True)
    )
    return "\n".join(lines)


def _period(engine, intent) -> tuple[date, date]:
    """The period a request names, ending on its end date or today: from its start date, or else
    months back from that end, the configured default when it names no number of months."""
    end = engine.clock() if intent.end_date is None else parse_iso(intent.end_date)
    if intent.relative_span is not True and intent.start_date is not None:
        return parse_iso(intent.start_date), end
    months = intent.months_back
    if months is None:
        months = engine.config["readings_per_day_default_months"]
    return add_months(end, -months), end


def _known_people(user, state: Account) -> set[str]:
    """The owner, the delegates, the user asking, and everyone who recorded a reading, a removed
    delegate included; the delegates are loaded only for an owner, so a delegate asking knows the
    others by their readings."""
    recorded = {r["recorded_by"] for readings in state.readings.values() for r in readings}
    return {user.account, user.email, *(d["email"] for d in state.delegates), *recorded}


def request(engine, user, intent) -> list[Reply]:
    """A readings_per_day request: the count of the places its name records over its period, or,
    when the name records none, a question offering every apartment and all of them."""
    state = account.load(engine.store, user.account, user.role)
    if not state.apartments:
        return [Reply(texts.no_apartments())]
    chosen = account.places_named(state, intent.name)
    if not chosen:
        return place_question.start(
            engine, user, intent, state.apartments, intent.name, allow_all=True
        )
    if intent.months_back is not None and not MIN_MONTHS <= intent.months_back <= MAX_MONTHS:
        return [Reply(texts.per_day_months_invalid(intent.months_back, MIN_MONTHS, MAX_MONTHS))]
    start, end = _period(engine, intent)
    if start > end:
        return [Reply(texts.per_day_dates_reversed(start, end))]
    person = None if intent.address is None else intent.address.strip().lower()
    if person is not None and person not in _known_people(user, state):
        return [Reply(texts.per_day_unknown_person(person))]
    return [Reply(reply(counts(state, chosen, start, end, person), start, end))]
