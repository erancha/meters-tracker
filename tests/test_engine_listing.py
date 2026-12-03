"""Listing the saved readings: every apartment's monthly amounts included in the rent and its
meters with their readings newest first, a recorded apartment or property name that keeps only
its apartments, meter types that filter the meters, and marks on a bill's edges and a reset."""

from engine_kit import Kit, reading

from common import texts
from common.model import IntentResult, Operation


def _list(kit, name=None, meter_types=None) -> list[str]:
    kit.model.queue(IntentResult(intent="list_readings", name=name, meter_types=meter_types))
    return kit.say("הצג את כל הקריאות").replies[-1].text.split("\n")


def _two_apartments(kit):
    back = kit.apartment("עורפית", "לאונר 18")
    kit.meter(
        back, "עורפית", "electricity", [reading("2025-12-25", 54176), reading("2026-11-26", 56756)]
    )
    front = kit.apartment("קדמית", "הגפן 7")
    kit.meter(front, "W-1", "water", [reading("2026-10-01", 900)])
    return back, front


def test_lists_every_apartment_with_its_meters_and_readings_newest_first(env, ddb):
    kit = Kit()
    _two_apartments(kit)
    indent = texts.LIST_INDENT
    assert _list(kit) == [
        "1. הגפן 7 / קדמית",
        f"{indent}{texts.meter_name('water', 'W-1')}:",
        f"{indent * 2}01/10/2026: 900",
        "",
        "2. לאונר 18 / עורפית",
        f"{indent}{texts.meter_name('electricity', 'עורפית')}:",
        f"{indent * 2}26/11/2026: 56,756",
        f"{indent * 2}25/12/2025: 54,176",
    ]


def test_each_apartment_shows_what_its_rent_includes(env, ddb):
    kit = Kit()
    kit.apartment("עורפית", "לאונר 18", prepaid={"electricity": 300, "water": 80})
    listed = _list(kit)
    assert listed[1] == f"{texts.LIST_INDENT}כלול בשכירות בכל חודש: חשמל 300 ₪ · מים 80 ₪"


def test_an_apartment_whose_rent_includes_one_type_shows_both(env, ddb):
    kit = Kit()
    kit.apartment("עורפית", "לאונר 18", prepaid={"electricity": 300, "water": None})
    assert _list(kit)[1] == f"{texts.LIST_INDENT}כלול בשכירות בכל חודש: חשמל 300 ₪ · מים ללא"


def test_a_recorded_apartment_name_lists_that_apartment(env, ddb):
    kit = Kit()
    _two_apartments(kit)
    listed = _list(kit, name="עורפית")
    assert listed[0] == "לאונר 18 / עורפית"
    assert "הגפן 7 / קדמית" not in listed


def test_a_property_name_lists_its_apartments(env, ddb):
    kit = Kit()
    _two_apartments(kit)
    listed = _list(kit, name="לאונר 18")
    assert listed[0] == "לאונר 18 / עורפית"
    assert "הגפן 7 / קדמית" not in listed


def test_a_name_with_gershayim_matches_one_recorded_with_quotes(env, ddb):
    kit = Kit()
    apartment = kit.apartment("קדמית", 'לאונר 18 ראשל"צ')
    kit.meter(apartment, "E-1", "electricity", [reading("2026-10-01", 500)])
    assert _list(kit, name="לאונר 18 ראשל״צ")[0] == 'לאונר 18 ראשל"צ / קדמית'


def test_meter_types_keep_only_those_meters(env, ddb):
    kit = Kit()
    _two_apartments(kit)
    listed = _list(kit, meter_types=["water"])
    assert texts.meter_name("electricity", "עורפית") + ":" not in [line.strip() for line in listed]
    assert "2. לאונר 18 / עורפית" in listed
    assert f"{texts.LIST_INDENT}{texts.NO_METERS}" in listed


def test_a_bills_edges_and_a_reset_are_marked(env, ddb):
    kit = Kit()
    apartment = kit.apartment("עורפית", "לאונר 18")
    reset = {**reading("2026-11-26", 10), "resets": True}
    kit.meter(
        apartment,
        "E-1",
        "electricity",
        [reading("2026-09-01", 500), reading("2026-10-01", 600), reset],
    )
    kit.model.queue(IntentResult(intent="bill", name="עורפית", end_date="2026-10-01"))
    kit.say("סכם את הצריכה לדירה עורפית עד 1/10")
    kit.choose("confirm")
    indent = texts.LIST_INDENT * 2
    assert _list(kit)[-3:] == [
        f"{indent}26/11/2026: 10 · {texts.RESET_MARK}",
        f"{indent}01/10/2026: 600 · {texts.BILL_END_MARK}",
        f"{indent}01/09/2026: 500 · {texts.BILL_START_MARK}",
    ]


def test_a_name_lists_only_the_apartment_recorded_under_it(env, ddb):
    kit = Kit()
    front = kit.apartment("קדמית", "לאונר 18")
    kit.meter(front, "E-1", "electricity", [reading("2026-10-01", 500)])
    upper = kit.apartment("קדמית עליונה", "לאונר 18")
    kit.meter(upper, "E-2", "electricity", [reading("2026-10-01", 700)])
    listed = _list(kit, name="קדמית")
    assert "לאונר 18 / קדמית עליונה" not in listed


def test_a_listing_asked_while_a_card_waits_is_answered_then_the_card_shows_again(env, ddb):
    kit = Kit()
    back, _ = _two_apartments(kit)
    delete = Operation(action="delete", target=f"apartment|{back['id']}", field=None, value=None)
    kit.model.queue(IntentResult(intent="edit", operations=[delete]))
    waiting = kit.say("מחק את הדירה העורפית").snapshot.card
    kit.model.queue(IntentResult(intent="list_readings"))
    result = kit.say("הצג את כל הדירות")
    listing, shown = result.replies
    assert listing.text.split("\n")[0] == "1. הגפן 7 / קדמית"
    assert shown.card == waiting
    assert result.snapshot.card == waiting
