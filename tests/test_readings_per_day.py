"""Counting the readings of each day by the person who recorded them, over an inclusive period and
the chosen apartments, and the reply that lists the days newest first."""

from datetime import date

from engine_kit import ACCOUNT, Kit, reading

from common import account, readings_per_day, texts

START, END = date(2026, 11, 1), date(2026, 12, 3)


def _by(day, value, person, hour="08"):
    return {**reading(day, value), "seq": f"{day}T{hour}:00:00", "recorded_by": person}


def _state(kit):
    return account.load(kit.store, kit.account, kit.user.role)


def test_counts_group_by_day_and_person_newest_first(env, ddb):
    kit = Kit()
    apartment = kit.apartment()
    kit.meter(
        apartment,
        "E-1",
        "electricity",
        [_by("2026-11-28", 1, "b@x.com"), _by("2026-12-03", 2, "b@x.com")],
    )
    kit.meter(
        apartment,
        "W-1",
        "water",
        [_by("2026-12-03", 1, "a@x.com"), _by("2026-12-03", 2, "a@x.com", hour="09")],
    )
    state = _state(kit)
    assert readings_per_day.counts(state, state.apartments, START, END, None) == [
        (date(2026, 12, 3), [("a@x.com", 2), ("b@x.com", 1)]),
        (date(2026, 11, 28), [("b@x.com", 1)]),
    ]


def test_counts_keep_the_period_inclusive(env, ddb):
    kit = Kit()
    days = ["2026-10-31", "2026-11-01", "2026-12-03", "2026-12-04"]
    kit.meter(kit.apartment(), "W-1", "water", [reading(d, i) for i, d in enumerate(days)])
    state = _state(kit)
    assert readings_per_day.counts(state, state.apartments, START, END, None) == [
        (date(2026, 12, 3), [(ACCOUNT, 1)]),
        (date(2026, 11, 1), [(ACCOUNT, 1)]),
    ]


def test_counts_keep_only_the_people_given(env, ddb):
    kit = Kit()
    kit.meter(
        kit.apartment(),
        "W-1",
        "water",
        [_by("2026-11-10", 1, "a@x.com"), _by("2026-11-11", 2, "b@x.com")],
    )
    state = _state(kit)
    assert readings_per_day.counts(state, state.apartments, START, END, {"b@x.com"}) == [
        (date(2026, 11, 11), [("b@x.com", 1)]),
    ]


def test_counts_keep_only_the_chosen_apartments_retired_meters_included(env, ddb):
    kit = Kit()
    front = kit.apartment("קדמית")
    kit.meter(front, "W-1", "water", [reading("2026-11-10", 1)], retired_at="2026-11-15")
    kit.meter(front, "W-2", "water", [reading("2026-11-20", 1)])
    kit.meter(kit.apartment("עורף"), "W-3", "water", [reading("2026-11-12", 1)])
    state = _state(kit)
    chosen = account.places_named(state, "קדמית")
    assert readings_per_day.counts(state, chosen, START, END, None) == [
        (date(2026, 11, 20), [(ACCOUNT, 1)]),
        (date(2026, 11, 10), [(ACCOUNT, 1)]),
    ]


def test_reply_lists_header_then_a_line_per_day():
    rows = [
        (date(2026, 12, 3), [("a@x.com", 2), ("b@x.com", 1)]),
        (date(2026, 11, 28), [("b@x.com", 1)]),
    ]
    assert readings_per_day.reply(rows, START, END).split("\n") == [
        texts.per_day_header(START, END, 4),
        *texts.per_day_lines(date(2026, 12, 3), 3, [("a@x.com", 2), ("b@x.com", 1)]),
        *texts.per_day_lines(date(2026, 11, 28), 1, [("b@x.com", 1)]),
    ]
    assert texts.per_day_lines(date(2026, 12, 3), 3, [("a@x.com", 2), ("b@x.com", 1)]) == [
        "03/12/2026 — 3 קריאות",
        "• a@x.com: 2",
        "• b@x.com: 1",
    ]
    assert texts.per_day_lines(date(2026, 11, 28), 12, [("b@x.com", 12)]) == [
        "28/11/2026 — 12 קריאות (b@x.com)"
    ]
    assert texts.per_day_lines(date(2026, 11, 28), 1, [("b@x.com", 1)]) == [
        "28/11/2026 — קריאה אחת (b@x.com)"
    ]


def test_reply_says_so_when_the_period_is_empty():
    assert readings_per_day.reply([], START, END).split("\n") == [
        texts.per_day_header(START, END, 0),
        texts.NO_READINGS_IN_PERIOD,
    ]
