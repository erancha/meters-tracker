"""The readings recorded on each day, counted by the person who recorded them, as one plain reply
rendered from stored data.

- counts: the days of a period with readings on the chosen apartments' meters, newest first,
  each with its count per recorded_by address; a reading counts under its own date, the day
  the meter was read
- reply / admin_reply: the period's header and total, then a line per day; the admin's in one
  section per account, under its owner's address
- request: a readings_per_day request, its period (named dates, or months back from its end),
  its person and its place, asking which apartment when the place names none; the owner sees
  everyone in the account, a delegate only their own readings and the owner's, and the admin
  every account, its place question naming each apartment's owner
"""

from collections import Counter, defaultdict
from datetime import date

from common import account, texts
from common.access import OWNER
from common.account import Account
from common.dates import add_months, parse_iso
from common.fields import MAX_MONTHS, MIN_MONTHS
from common.flows import Reply, place_question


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
    """The rows' total and a line per day."""
    totals = [sum(n for _, n in people) for _, people in rows]
    lines = [
        texts.per_day_line(day, total, people)
        for (day, people), total in zip(rows, totals, strict=True)
    ]
    return sum(totals), lines


def reply(rows: list[tuple[date, list[tuple[str, int]]]], start: date, end: date) -> str:
    total, lines = _day_lines(rows)
    empty = [] if rows else [texts.NO_READINGS_IN_PERIOD]
    return "\n".join([texts.per_day_header(start, end, total), *empty, *lines])


def admin_reply(sections: list[tuple[str, list]], start: date, end: date) -> str:
    """The admin's count: the overall header, then per account that has readings in the period
    a blank line, its owner's header and its day lines; sections pairs each owner with its rows."""
    blocks = [(owner, *_day_lines(rows)) for owner, rows in sections if rows]
    lines = [texts.per_day_header(start, end, sum(total for _, total, _ in blocks))]
    if not blocks:
        lines.append(texts.NO_READINGS_IN_PERIOD)
    for owner, total, day_lines in blocks:
        lines.extend(["", texts.per_day_account_header(owner, total), *day_lines])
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
    """The reply refusing a named person the user may not count: for the owner, one nobody in the
    account is; for a delegate, anyone but themselves and the owner."""
    if user.role == OWNER:
        known = person == user.account or person in _known_people(state)
        return None if known else Reply(texts.per_day_unknown_person(person))
    return None if person in (user.email, user.account) else Reply(texts.per_day_delegate_limit())


def _people(user, person: str | None) -> set[str] | None:
    """Whose readings the count keeps: the named person; else everyone, None, for the owner, and
    only their own and the owner's for a delegate."""
    if person is not None:
        return {person}
    return None if user.role == OWNER else {user.email, user.account}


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
    state = account.load(engine.store, user.account, user.role)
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
    people = _people(user, person)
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


def _admin_request(engine, user, intent) -> list[Reply]:
    """The admin's count over every account that holds apartments, one section per account."""
    loaded = {owner: account.load(engine.store, owner, OWNER) for owner in engine.store.accounts()}
    states = {owner: state for owner, state in loaded.items() if state.apartments}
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
