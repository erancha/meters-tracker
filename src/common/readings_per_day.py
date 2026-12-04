"""The readings recorded on each day, counted by the person who recorded them, as one plain reply
rendered from stored data.

- counts: the days of a period with readings on the chosen apartments' meters, newest first,
  each with its count per recorded_by address; a reading counts under its own date, the day
  the meter was read
- reply / admin_reply: the period's header and total, then each day's lines; the admin's in one
  section per account, under its owner's address
- request: a readings_per_day request, its period (named dates, or months back from its end),
  its person and its place, asking which apartment when the place names none; the owner and a
  delegate see everyone in the account, and the admin every account, its place question naming
  each apartment's owner
- opening: a new day's first exchange, a question for the count of its last opening_count_days
  days and its reply
"""

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, timedelta

from common import account, texts
from common.access import OWNER
from common.account import Account
from common.dates import add_months, parse_iso
from common.fields import MAX_MONTHS, MIN_MONTHS
from common.flows import Reply, place_question
from common.model import IntentResult


def counts(
    state: Account, apartments: list[dict], start: date, end: date, people: set[str] | None
) -> list[tuple[date, list[tuple[str, int]]]]:
    """The days from start to end, both included, on which the apartments' meters, retired ones
    included, have readings recorded by people; people None counts everyone."""
    chosen = {a["id"] for a in apartments}
    # Key: the day read; value: how many readings each address recorded on it
    days: dict[date, Counter] = defaultdict(Counter)
    for meter in state.meters:
        if meter["apartment_id"] not in chosen:
            continue
        for r in state.readings[meter["serial"]]:
            day = parse_iso(r["date"])
            if start <= day <= end and (people is None or r["recorded_by"] in people):
                days[day][r["recorded_by"]] += 1
    return [
        (day, sorted(days[day].items(), key=lambda pair: (-pair[1], pair[0])))
        for day in sorted(days, reverse=True)
    ]


def _day_lines(rows: list[tuple[date, list[tuple[str, int]]]]) -> tuple[int, list[str]]:
    """The rows' total and each day's lines."""
    totals = [sum(n for _, n in people) for _, people in rows]
    lines = [
        line
        for (day, people), total in zip(rows, totals, strict=True)
        for line in texts.per_day_lines(day, total, people)
    ]
    return sum(totals), lines


def reply(rows: list[tuple[date, list[tuple[str, int]]]], start: date, end: date) -> str:
    total, lines = _day_lines(rows)
    empty = [] if rows else [texts.NO_READINGS_IN_PERIOD]
    return "\n".join([texts.per_day_header(start, end, total), *empty, *lines])


def _section_lines(sections: list[tuple[str, list]]) -> tuple[int, list[str]]:
    """The sections' total and, per account that has readings, a blank line, its owner's header
    and its day lines; sections pairs each owner with its rows."""
    blocks = [(owner, *_day_lines(rows)) for owner, rows in sections if rows]
    lines = []
    for owner, total, day_lines in blocks:
        lines.extend(["", texts.per_day_account_header(owner, total), *day_lines])
    return sum(total for _, total, _ in blocks), lines


def admin_reply(sections: list[tuple[str, list]], start: date, end: date) -> str:
    """The admin's count: the overall header, then _section_lines."""
    total, sections_lines = _section_lines(sections)
    lines = [texts.per_day_header(start, end, total)]
    if not sections_lines:
        lines.append(texts.NO_READINGS_IN_PERIOD)
    lines.extend(sections_lines)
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


def _known_people(state: Account) -> set[str]:
    """The delegates, which the account holds only for the owner, and everyone who recorded a
    reading, a removed delegate included."""
    recorded = {r["recorded_by"] for readings in state.readings.values() for r in readings}
    return {*(d["email"] for d in state.delegates), *recorded}


def _refusal(user, state: Account, person: str) -> Reply | None:
    """The reply refusing a named person nobody in the account is: not the owner, the asker or
    anyone _known_people names."""
    known = person in (user.account, user.email) or person in _known_people(state)
    return None if known else Reply(texts.per_day_unknown_person(person))


def _period_refusal(engine, intent) -> Reply | None:
    """The reply refusing the request's period: months back out of range, or a start after its
    end."""
    if intent.months_back is not None and not MIN_MONTHS <= intent.months_back <= MAX_MONTHS:
        return Reply(texts.per_day_months_invalid(intent.months_back, MIN_MONTHS, MAX_MONTHS))
    start, end = _period(engine, intent)
    return Reply(texts.per_day_dates_reversed(start, end)) if start > end else None


def _person(intent) -> str | None:
    return None if intent.address is None else intent.address.strip().lower()


def request(engine, user, intent) -> list[Reply]:
    """A readings_per_day request: the count of the places its name records over its period, or,
    when the name records none, a question offering every apartment and all of them; the admin's
    count covers every account."""
    if user.admin:
        return _admin_request(engine, user, intent)
    # Loaded as the owner, so a delegate's count knows the account's delegates too.
    state = account.load(engine.store, user.account, OWNER)
    if not state.apartments:
        return [Reply(texts.no_apartments())]
    chosen = account.places_named(state, intent.name)
    if not chosen:
        return place_question.start(
            engine, user, intent, state.apartments, intent.name, allow_all=True
        )
    refusal = _period_refusal(engine, intent)
    if refusal is not None:
        return [refusal]
    start, end = _period(engine, intent)
    person = _person(intent)
    refusal = None if person is None else _refusal(user, state, person)
    if refusal is not None:
        return [refusal]
    people = None if person is None else {person}
    return [Reply(reply(counts(state, chosen, start, end, people), start, end))]


def _admin_label(owner: str, state: Account, apartment: dict) -> str:
    """An apartment as the admin's place question names it: its owner, then its place name."""
    return f"{owner}{account.PLACE_SEPARATOR}{account.place_name(state, apartment)}"


def _admin_places(states: dict[str, Account], name: str | None) -> dict[str, list[dict]]:
    """Per owner, the apartments name records: every one when name is None. A name that opens
    with an owner's address and the place separator, in any letter case, keeps that account
    alone; any other name is looked up in each account."""
    for owner, state in states.items():
        prefix = f"{owner}{account.PLACE_SEPARATOR}"
        if name is not None and name.casefold().startswith(prefix):
            return {owner: account.places_named(state, name[len(prefix) :])}
    return {owner: account.places_named(state, name) for owner, state in states.items()}


def _admin_states(engine) -> dict[str, Account]:
    """Every account that holds apartments, by its owner's address, in address order."""
    loaded = {owner: account.load(engine.store, owner, OWNER) for owner in engine.store.accounts()}
    return {owner: state for owner, state in loaded.items() if state.apartments}


def _admin_request(engine, user, intent) -> list[Reply]:
    """The admin's count over every account that holds apartments, one section per account."""
    states = _admin_states(engine)
    if not states:
        return [Reply(texts.no_apartments())]
    chosen = _admin_places(states, intent.name)
    if not any(chosen.values()):
        labels = [_admin_label(o, s, a) for o, s in states.items() for a in s.apartments]
        return place_question.ask_among(engine, user, intent, labels, intent.name, allow_all=True)
    refusal = _period_refusal(engine, intent)
    if refusal is not None:
        return [refusal]
    start, end = _period(engine, intent)
    person = _person(intent)
    known = set(states) | {p for state in states.values() for p in _known_people(state)}
    if person is not None and person not in known:
        return [Reply(texts.per_day_unknown_person(person))]
    people = None if person is None else {person}
    sections = [
        (owner, counts(states[owner], apartments, start, end, people))
        for owner, apartments in sorted(chosen.items())
    ]
    return [Reply(admin_reply(sections, start, end))]


@dataclass(frozen=True)
class Opening:
    """A new day's first exchange: the question as the user's message, the request it stands
    for, kept on that message so a follow-up narrows it, and the reply."""

    question: str
    asked: IntentResult
    reply: str


def opening(engine, user) -> Opening | None:
    """The question for the count of the last opening_count_days days, today included, and its
    reply over the whole account, or every account for the admin: a header naming the days and the
    total, then the day lines, with no line when there are none; None when no account holds
    apartments."""
    days = engine.config["opening_count_days"]
    end = engine.clock()
    start = end - timedelta(days=days - 1)
    if user.admin:
        states = _admin_states(engine)
        if not states:
            return None
        sections = [(o, counts(s, s.apartments, start, end, None)) for o, s in states.items()]
        total, lines = _section_lines(sections)
    else:
        state = account.load(engine.store, user.account, user.role)
        if not state.apartments:
            return None
        total, lines = _day_lines(counts(state, state.apartments, start, end, None))
    asked = IntentResult(
        intent="readings_per_day", start_date=start.isoformat(), end_date=end.isoformat()
    )
    reply = "\n".join([texts.opening_header(days, total), *lines])
    return Opening(texts.opening_question(days), asked, reply)
