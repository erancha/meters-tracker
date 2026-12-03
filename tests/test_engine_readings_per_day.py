"""The readings_per_day request in chat: its period (three months back by default, a span of
months back, or named dates), a person named by address, a place, and the replies that refuse a
period or a person it cannot count."""

from datetime import date

from engine_kit import ACCOUNT, Kit, options, reading

from common import texts
from common.access import DELEGATE, User
from common.model import IntentResult

TODAY = date(2026, 12, 3)


def _by(day, value, person, hour="08"):
    return {**reading(day, value), "seq": f"{day}T{hour}:00:00", "recorded_by": person}


def _ask(kit, **arguments) -> str:
    kit.model.queue(IntentResult(intent="readings_per_day", **arguments))
    return kit.say("כמה קריאות נרשמו בכל יום?").replies[-1].text


def _lines(kit, **arguments) -> list[str]:
    return _ask(kit, **arguments).split("\n")


def test_no_period_covers_three_months_back(env, ddb):
    kit = Kit(today=TODAY)
    kit.meter(kit.apartment(), "W-1", "water", [reading("2026-09-02", 1), reading("2026-09-03", 2)])
    assert _lines(kit) == [
        texts.per_day_header(date(2026, 9, 3), TODAY, 1),
        texts.per_day_line(date(2026, 9, 3), 1, [(ACCOUNT, 1)]),
    ]


def test_relative_span_uses_months_back(env, ddb):
    kit = Kit(today=TODAY)
    kit.meter(kit.apartment(), "W-1", "water", [reading("2026-10-02", 1), reading("2026-11-03", 2)])
    assert _lines(kit, relative_span=True, months_back=1) == [
        texts.per_day_header(date(2026, 11, 3), TODAY, 1),
        texts.per_day_line(date(2026, 11, 3), 1, [(ACCOUNT, 1)]),
    ]


def test_named_dates_bound_the_period(env, ddb):
    kit = Kit(today=TODAY)
    kit.meter(kit.apartment(), "W-1", "water", [reading("2026-01-10", 1), reading("2026-02-10", 2)])
    assert _lines(kit, start_date="2026-01-01", end_date="2026-01-31") == [
        texts.per_day_header(date(2026, 1, 1), date(2026, 1, 31), 1),
        texts.per_day_line(date(2026, 1, 10), 1, [(ACCOUNT, 1)]),
    ]
    assert _lines(kit, start_date="2026-02-01")[0] == texts.per_day_header(
        date(2026, 2, 1), TODAY, 1
    )


def test_months_back_out_of_range_is_refused(env, ddb):
    kit = Kit(today=TODAY)
    kit.apartment()
    assert _ask(kit, relative_span=True, months_back=25) == texts.per_day_months_invalid(25, 1, 24)


def test_reversed_dates_are_refused(env, ddb):
    kit = Kit(today=TODAY)
    kit.apartment()
    assert _ask(kit, start_date="2026-12-01", end_date="2026-10-01") == (
        texts.per_day_dates_reversed(date(2026, 12, 1), date(2026, 10, 1))
    )


def test_person_matches_ignoring_case_and_spaces(env, ddb):
    kit = Kit(today=TODAY)
    kit.meter(
        kit.apartment(),
        "W-1",
        "water",
        [_by("2026-11-10", 1, "dana@x.com"), reading("2026-11-11", 2)],
    )
    assert _lines(kit, address=" Dana@X.com ")[1:] == [
        texts.per_day_line(date(2026, 11, 10), 1, [("dana@x.com", 1)]),
    ]


def test_unknown_person_is_refused(env, ddb):
    kit = Kit(today=TODAY)
    kit.apartment()
    assert _ask(kit, address="nobody@x.com") == texts.per_day_unknown_person("nobody@x.com")


def test_a_delegate_with_no_readings_is_known(env, ddb):
    kit = Kit(today=TODAY)
    kit.apartment()
    kit.store.access_put_if_absent("dana@x.com", ACCOUNT, DELEGATE)
    assert _lines(kit, address="dana@x.com")[1:] == [texts.NO_READINGS_IN_PERIOD]


def test_removed_delegate_with_readings_is_known(env, ddb):
    kit = Kit(today=TODAY)
    kit.meter(kit.apartment(), "W-1", "water", [_by("2026-11-10", 1, "gone@x.com")])
    assert _lines(kit, address="gone@x.com")[1:] == [
        texts.per_day_line(date(2026, 11, 10), 1, [("gone@x.com", 1)]),
    ]


def test_a_delegate_sees_only_their_own_and_the_owners_readings(env, ddb):
    kit = Kit(today=TODAY, user=User(email="dana@x.com", account=ACCOUNT, role=DELEGATE))
    kit.meter(
        kit.apartment(),
        "W-1",
        "water",
        [
            _by("2026-11-10", 1, "dana@x.com", hour="09"),
            _by("2026-11-10", 2, "eli@x.com", hour="10"),
            _by("2026-11-11", 3, "eli@x.com"),
            reading("2026-11-10", 4),
        ],
    )
    assert _lines(kit)[1:] == [
        texts.per_day_line(date(2026, 11, 10), 2, [("dana@x.com", 1), (ACCOUNT, 1)]),
    ]
    assert _lines(kit, address=ACCOUNT)[1:] == [
        texts.per_day_line(date(2026, 11, 10), 1, [(ACCOUNT, 1)]),
    ]


def test_a_delegate_naming_another_delegate_is_refused(env, ddb):
    kit = Kit(today=TODAY, user=User(email="dana@x.com", account=ACCOUNT, role=DELEGATE))
    kit.meter(kit.apartment(), "W-1", "water", [_by("2026-11-11", 3, "eli@x.com")])
    assert _ask(kit, address="eli@x.com") == texts.per_day_delegate_limit()


def test_the_owner_sees_every_delegate(env, ddb):
    kit = Kit(today=TODAY)
    kit.meter(
        kit.apartment(),
        "W-1",
        "water",
        [_by("2026-11-10", 1, "dana@x.com", hour="09"), _by("2026-11-10", 2, "eli@x.com")],
    )
    assert _lines(kit)[1:] == [
        texts.per_day_line(date(2026, 11, 10), 2, [("dana@x.com", 1), ("eli@x.com", 1)]),
    ]


def test_unknown_place_asks_which_apartment(env, ddb):
    kit = Kit(today=TODAY)
    kit.meter(kit.apartment("עורף"), "W-1", "water", [reading("2026-11-10", 1)])
    kit.meter(kit.apartment("קדמית"), "W-2", "water", [reading("2026-11-11", 1)])
    kit.model.queue(IntentResult(intent="readings_per_day", name="מרתף"))
    card = kit.say("כמה קריאות נרשמו במרתף?").snapshot.card
    assert card["kind"] == "place" and options(card)[-1] == "all"
    assert kit.choose("all").replies[-1].text.split("\n")[0] == texts.per_day_header(
        date(2026, 9, 3), TODAY, 2
    )


def test_a_place_keeps_only_its_apartments(env, ddb):
    kit = Kit(today=TODAY)
    kit.meter(kit.apartment("עורף"), "W-1", "water", [reading("2026-11-10", 1)])
    kit.meter(kit.apartment("קדמית"), "W-2", "water", [reading("2026-11-11", 1)])
    assert _lines(kit, name="קדמית")[1:] == [
        texts.per_day_line(date(2026, 11, 11), 1, [(ACCOUNT, 1)]),
    ]


def test_no_apartments_replies_so(env, ddb):
    kit = Kit(today=TODAY)
    assert _ask(kit) == texts.no_apartments()


def test_an_end_date_alone_counts_the_months_before_it(env, ddb):
    kit = Kit(today=TODAY)
    kit.apartment()
    assert _lines(kit, end_date="2026-06-01")[0] == texts.per_day_header(
        date(2026, 3, 1), date(2026, 6, 1), 0
    )
    assert _lines(kit, relative_span=True, months_back=2, end_date="2026-11-01")[0] == (
        texts.per_day_header(date(2026, 9, 1), date(2026, 11, 1), 0)
    )


def test_a_delegate_asking_about_themselves_with_no_readings_is_known(env, ddb):
    kit = Kit(today=TODAY, user=User(email="dana@x.com", account=ACCOUNT, role=DELEGATE))
    kit.apartment()
    assert _lines(kit, address="dana@x.com")[1:] == [texts.NO_READINGS_IN_PERIOD]
