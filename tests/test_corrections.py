"""Planning a correction with no I/O: which operations reach which record on a copy, what the plan
reports as changed, which figures it compares (bill lines and unbilled stretches), and what it
warns about or refuses, the refusals that keep a bill's readings in place among them."""

from datetime import date

import pytest

from common import billing, texts
from common.access import DELEGATE, OWNER, User
from common.account import Account, diff, records
from common.billing import key_day
from common.corrections import bill_figures, plan
from common.fields import FIELDS, InvalidValue, UnknownField, UnknownTarget
from common.model import Operation

TODAY = date(2026, 10, 29)
# The day W1 was first read, and the day _two_tariffs' second tariff takes effect.
FIRST, SECOND = "2026-05-01", "2026-07-01"
# W1's readings after its first, by key.
LATE = "2026-05-20#s2"
JULY = "2026-07-01#s3"
LAST = "2026-08-15#s4"


HELPER, OTHER, FRESH = "helper@x.com", "other@x.com", "fresh@x.com"
OWNER_USER = User(email="owner@x.com", account="owner@x.com", role=OWNER)
HELPER_USER = User(email=HELPER, account="owner@x.com", role=DELEGATE)


def _delegate(address):
    return {"email": address, "account": "owner@x.com", "role": DELEGATE}


def _reading(day, seq, value):
    return {
        "date": day,
        "seq": seq,
        "value": value,
        "image_key": "k",
        "recorded_by": "u",
        "resets": False,
    }


def _apartment(apartment_id, property_id, name):
    return {
        "id": apartment_id,
        "property_id": property_id,
        "name": name,
        "hint_months": 2,
        "vacant": False,
        "bill_declined_on": None,
    }


def _account() -> Account:
    """One water and one electricity meter of apartment a1, never billed."""
    readings = [
        _reading("2026-05-01", "s1", 1000),
        _reading("2026-05-20", "s2", 1040),
        _reading("2026-07-01", "s3", 1100),
        _reading("2026-08-15", "s4", 1150),
    ]
    electricity = [_reading("2026-07-01", "e1", 500)]
    return Account(
        delegates=[
            _delegate(HELPER),
            _delegate(OTHER),
        ],
        properties=[{"id": "p1", "name": "הגפן 7"}, {"id": "p2", "name": "לאונר 18"}],
        apartments=[
            _apartment("a1", "p1", "עורף"),
            _apartment("a2", "p1", "קדמית"),
            _apartment("a3", "p2", "גג"),
        ],
        meters=[
            {**_meter("E1", "a1", "electricity"), "display_choice": 0},
            _meter("W1", "a1"),
        ],
        readings={"E1": electricity, "W1": readings},
        tariffs=[
            {
                "effective_date": "2026-01-01",
                "electricity_per_kwh": 0.5,
                "water_per_m3": 10,
                "source_image_key": None,
            }
        ],
        bills={"a1": [], "a2": [], "a3": []},
    )


def _set(target, field, value) -> Operation:
    return Operation(action="set", target=target, field=field, value=value)


def _delete(target) -> Operation:
    return Operation(action="delete", target=target, field=None, value=None)


def _plan(*operations, before=None, user=OWNER_USER):
    return plan(_account() if before is None else before, list(operations), TODAY, user)


def test_a_value_change_is_made_on_the_copy_and_reported():
    before = _account()
    planned = _plan(_set(f"reading|W1|{LATE}", "value", "1050"), before=before)
    assert before == _account()
    assert planned.after.readings["W1"][1]["value"] == 1050
    [change] = planned.changes
    assert (change.old, change.new) == ("1040", "1050")
    assert change.field_label == FIELDS[("reading", "value")].label
    assert "W1" in change.record_label and "20/05/2026" in change.record_label
    assert planned.refusals == [] and planned.warnings == []


def test_a_value_inside_a_stretch_changes_no_figure():
    assert _plan(_set(f"reading|W1|{LATE}", "value", "1050")).figures == []


def test_a_tariff_price_names_the_unbilled_stretch_of_that_meter_type_and_no_other():
    planned = _plan(_set("tariff|2026-01-01", "water_price", "12"))
    assert [(f.serial, f.start, f.billed) for f in planned.figures] == [("W1", FIRST, False)]
    assert planned.after.tariffs[0]["water_per_m3"] == 12
    assert planned.figures[0].after.amount == 1800.0


def test_a_reset_flag_restarts_the_stretch_and_shows_as_yes_and_no():
    planned = _plan(_set(f"reading|W1|{LAST}", "resets", "true"))
    assert planned.after.readings["W1"][3]["resets"] is True
    [change] = planned.changes
    assert (change.old, change.new) == ("לא", "כן")
    [changed] = planned.figures
    assert (changed.before.units, changed.after.units) == (150, 100)


@pytest.mark.parametrize(
    ("target", "field", "raw", "read", "expected"),
    [
        ("property|p1", "name", "הגפן 9", lambda a: a.properties[0]["name"], "הגפן 9"),
        ("apartment|a1", "name", "עורף 2", lambda a: a.apartments[0]["name"], "עורף 2"),
    ],
)
def test_a_plain_field_with_no_figure_sets_its_attribute(target, field, raw, read, expected):
    planned = _plan(_set(target, field, raw))
    assert read(planned.after) == expected
    assert planned.figures == []


def test_two_operations_apply_in_turn():
    planned = _plan(
        _set("property|p1", "name", "הגפן 9"), _set(f"reading|W1|{JULY}", "value", "1110")
    )
    assert len(planned.changes) == 2
    assert planned.after.properties[0]["name"] == "הגפן 9"


def test_a_value_equal_to_the_stored_one_is_no_change():
    planned = _plan(_set(f"reading|W1|{LATE}", "value", "1040"))
    assert planned.changes == []


def test_display_is_stored_as_the_choice_and_the_past_readings_are_listed():
    before = _account()
    before.readings["E1"].append(_reading("2026-08-01", "e2", 640))
    planned = _plan(_set("meter|E1", "display", "bottom"), before=before)
    assert planned.after.meters[0]["display_choice"] == 1
    [change] = planned.changes
    assert (change.old, change.new) == (texts.POSITION_NAMES["top"], texts.POSITION_NAMES["bottom"])
    lines = "\n".join(planned.warnings)
    assert "500 (01/07/2026)" in lines and "640 (01/08/2026)" in lines
    assert planned.refusals == []


def test_display_is_refused_on_a_single_counter_meter():
    planned = _plan(_set("meter|W1", "display", "top"))
    assert len(planned.refusals) == 1 and "W1" in planned.refusals[0]


def test_a_value_out_of_order_with_its_neighbors_is_a_warning_not_a_refusal():
    planned = _plan(_set(f"reading|W1|{LATE}", "value", "1200"))
    assert planned.refusals == []
    [warning] = planned.warnings
    assert "1,200" in warning and "1,100" in warning


def test_a_pair_already_out_of_order_is_not_warned_about_again():
    before = _account()
    before.readings["W1"][1]["value"] = 1200
    planned = _plan(_set("property|p1", "name", "הגפן 9"), before=before)
    assert planned.warnings == []


def test_a_reset_reading_may_be_lower_than_the_one_before():
    before = _account()
    before.readings["W1"][3]["resets"] = True
    planned = _plan(_set(f"reading|W1|{LAST}", "value", "3"), before=before)
    assert planned.warnings == []


def test_clearing_a_reset_warns_when_the_value_is_lower():
    before = _account()
    before.readings["W1"][3].update(resets=True, value=3)
    planned = _plan(_set(f"reading|W1|{LAST}", "resets", "false"), before=before)
    assert len(planned.warnings) == 1


def test_a_duplicate_property_name_is_refused():
    planned = _plan(_set("property|p1", "name", "לאונר 18"))
    assert planned.refusals == [texts.duplicate_property("לאונר 18")]


def test_a_duplicate_apartment_name_in_one_property_is_refused():
    planned = _plan(_set("apartment|a1", "name", "קדמית"))
    assert planned.refusals == [texts.duplicate_apartment("קדמית", "הגפן 7")]


def test_an_apartment_name_may_repeat_in_another_property():
    assert _plan(_set("apartment|a1", "name", "גג")).refusals == []


def test_a_duplicate_already_on_record_does_not_block_another_change():
    before = _account()
    before.properties[1]["name"] = "הגפן 7"
    assert _plan(_set("apartment|a1", "hint_months", "3"), before=before).refusals == []


@pytest.mark.parametrize(
    "target",
    [
        "reading|W1|2026-01-01#nope",
        "meter|W9",
        "tariff|2020-01-01",
        # An id of another record kind.
        "property|a1",
        "apartment|p1",
        "photo|2026-10-01",
        "card|2026-10-01",
        "nonsense|x",
        "reading|W1",
    ],
)
def test_a_target_outside_the_account_raises_unknown_target(target):
    with pytest.raises(UnknownTarget):
        _plan(_set(target, "value", "1"))


@pytest.mark.parametrize(
    ("target", "field"),
    [
        ("property|p1", "color"),
        ("property|p1", None),
    ],
)
def test_a_field_with_no_correction_yet_raises_unknown_field(target, field):
    with pytest.raises(UnknownField):
        _plan(_set(target, field, "1"))


def test_a_delete_of_an_unknown_target_raises():
    with pytest.raises(UnknownTarget):
        _plan(_delete("property|nope"))


@pytest.mark.parametrize(
    ("target", "field", "raw", "current"),
    [
        (f"reading|W1|{LATE}", "value", "abc", "1040"),
        (f"reading|W1|{LATE}", "value", None, "1040"),
        (f"reading|W1|{LATE}", "resets", "maybe", "לא"),
        ("meter|E1", "display", "left", texts.POSITION_NAMES["top"]),
        ("meter|W1", "display", "left", texts.EMPTY_VALUE),
        ("tariff|2026-01-01", "water_price", "0", "10"),
    ],
)
def test_an_invalid_value_raises_with_the_value_on_record(target, field, raw, current):
    with pytest.raises(InvalidValue) as raised:
        _plan(_set(target, field, raw))
    assert raised.value.current == current


def _meter(serial, apartment_id, meter_type="water", retired_at=None):
    return {
        "serial": serial,
        "apartment_id": apartment_id,
        "type": meter_type,
        "display_choice": None,
        "label_hint": None,
        "retired_at": retired_at,
        "former_serials": [],
        "replaces": None,
        "billed_to": None,
    }


def _with_meter(meter, readings) -> Account:
    state = _account()
    state.meters.append(meter)
    state.readings[meter["serial"]] = readings
    return state


def test_serial_rename_keeps_readings_and_records_former_serial():
    before = _account()
    planned = _plan(_set("meter|W1", "serial", "W2"), before=before)
    assert "W1" not in planned.after.readings
    assert planned.after.readings["W2"] == before.readings["W1"]
    assert records(planned.after, "meter")["W2"]["former_serials"] == ["W1"]
    [change] = planned.changes
    assert (change.old, change.new) == ("W1", "W2")
    assert planned.figures == [] and planned.refusals == [] and planned.warnings == []
    writes = diff(before, planned.after)
    assert [record["serial"] for _, record in writes.deletes["meters"]] == ["W1"]
    assert len(writes.deletes["readings"]) == len(writes.puts["readings"]) == 4


def test_a_serial_renamed_back_is_not_among_its_former_serials():
    before = _account()
    records(before, "meter")["W1"]["former_serials"] = ["W2"]
    planned = _plan(_set("meter|W1", "serial", "W2"), before=before)
    assert records(planned.after, "meter")["W2"]["former_serials"] == ["W1"]


def test_serial_onto_existing_meter_merges_readings():
    other = _meter("W2", "a1", retired_at="2026-08-15")
    other["former_serials"] = ["W0"]
    before = _with_meter(other, [_reading("2026-06-01", "s5", 1070)])
    planned = _plan(_set("meter|W1", "serial", "W2"), before=before)
    assert planned.refusals == []
    assert "W1" not in records(planned.after, "meter")
    assert "W1" not in planned.after.readings
    assert [r["date"] for r in planned.after.readings["W2"]] == [
        "2026-05-01",
        "2026-05-20",
        "2026-06-01",
        "2026-07-01",
        "2026-08-15",
    ]
    merged = records(planned.after, "meter")["W2"]
    assert merged["former_serials"] == ["W0", "W1"]
    assert merged["retired_at"] is None


def test_a_merged_meters_own_former_serials_pass_to_the_kept_meter():
    before = _with_meter(_meter("W2", "a1"), [])
    records(before, "meter")["W1"]["former_serials"] = ["W0"]
    planned = _plan(_set("meter|W1", "serial", "W2"), before=before)
    assert planned.refusals == []
    assert records(planned.after, "meter")["W2"]["former_serials"] == ["W0", "W1"]


def test_a_merge_compares_the_kept_meters_figures():
    before = _with_meter(
        _meter("W2", "a1", retired_at="2026-08-20"),
        [_reading("2026-08-20", "s5", 1160)],
    )
    planned = _plan(_set("meter|W2", "serial", "W1"), before=before)
    assert [(f.serial, f.start) for f in planned.figures] == [("W1", FIRST)]
    [changed] = planned.figures
    assert (changed.before.units, changed.after.units) == (150, 160)


def test_serial_onto_existing_meter_refused_on_same_day_clash():
    before = _with_meter(_meter("W2", "a1"), [_reading("2026-05-20", "s5", 1070)])
    planned = _plan(_set("meter|W1", "serial", "W2"), before=before)
    assert planned.refusals == [texts.same_day_clash("W2", date(2026, 5, 20))]


@pytest.mark.parametrize(
    ("meter", "readings"),
    [
        (_meter("W2", "a1", "electricity"), []),
        (_meter("W2", "a2"), []),
    ],
    ids=["other type", "other apartment"],
)
def test_serial_onto_a_meter_of_another_type_or_apartment_is_refused(meter, readings):
    before = _with_meter(meter, readings)
    planned = _plan(_set("meter|W1", "serial", "W2"), before=before)
    assert texts.serial_taken("W2") in planned.refusals


def test_an_operation_on_a_renamed_meters_reading_applies_whatever_the_order():
    planned = _plan(_set("meter|W1", "serial", "W2"), _set(f"reading|W1|{LAST}", "value", "1160"))
    assert planned.refusals == []
    assert planned.after.readings["W2"][3]["value"] == 1160


def test_reassign_refused_on_a_live_meter_of_that_type():
    before = _with_meter(_meter("W2", "a2"), [])
    planned = _plan(_set("meter|W1", "apartment", "a2"), before=before)
    assert planned.refusals == [texts.live_meter_exists("water", "קדמית")]


def test_reassign_to_an_unknown_apartment_is_an_invalid_value():
    with pytest.raises(InvalidValue) as raised:
        _plan(_set("meter|W1", "apartment", "a9"))
    assert raised.value.current == "עורף"


def test_meter_type_refused_on_a_live_meter_of_that_type():
    planned = _plan(_set("meter|W1", "type", "electricity"))
    assert planned.refusals == [texts.live_meter_exists("electricity", "עורף")]


def test_meter_type_reprices_its_stretch_and_a_single_counter_keeps_no_display():
    before = _account()
    records(before, "meter")["W1"]["retired_at"] = "2026-08-15"
    planned = _plan(_set("meter|E1", "type", "water"), before=before)
    assert planned.refusals == []
    meter = records(planned.after, "meter")["E1"]
    assert (meter["type"], meter["display_choice"]) == ("water", None)


def test_meter_type_shows_each_figure_in_its_own_unit():
    before = _account()
    records(before, "meter")["E1"]["retired_at"] = "2026-08-15"
    [stretch] = _plan(_set("meter|W1", "type", "electricity"), before=before).figures
    assert (stretch.before_type, stretch.meter_type) == ("water", "electricity")
    assert (stretch.before.amount, stretch.after.amount) == (1500.0, 75.0)


def test_a_reading_date_keeps_the_meters_readings_in_order():
    planned = _plan(_set(f"reading|W1|{LATE}", "date", "2026-07-20"))
    assert [r["seq"] for r in planned.after.readings["W1"]] == ["s1", "s3", "s2", "s4"]


def test_reading_date_same_day_clash_refused():
    planned = _plan(_set(f"reading|W1|{LATE}", "date", "2026-07-01"))
    assert planned.refusals == [texts.same_day_clash("W1", date(2026, 7, 1))]


def test_a_reading_date_after_today_is_an_invalid_value():
    with pytest.raises(InvalidValue):
        _plan(_set(f"reading|W1|{LATE}", "date", "2026-10-30"))


def test_reading_moved_to_another_meter():
    before = _with_meter(
        _meter("W2", "a2"), [_reading("2026-04-01", "s5", 7), _reading("2026-06-01", "s6", 9)]
    )
    planned = _plan(_set(f"reading|W1|{LATE}", "serial", "W2"), before=before)
    assert planned.refusals == []
    assert [r["seq"] for r in planned.after.readings["W1"]] == ["s1", "s3", "s4"]
    assert [r["seq"] for r in planned.after.readings["W2"]] == ["s5", "s2", "s6"]
    [change] = planned.changes
    assert (change.old, change.new) == ("W1", "W2")


def test_a_reading_moved_onto_a_day_the_meter_has_is_refused():
    before = _with_meter(_meter("W2", "a2"), [_reading("2026-05-20", "s5", 7)])
    planned = _plan(_set(f"reading|W1|{LATE}", "serial", "W2"), before=before)
    assert planned.refusals == [texts.same_day_clash("W2", date(2026, 5, 20))]


def test_a_reading_moved_to_an_unknown_meter_is_an_invalid_value():
    with pytest.raises(InvalidValue) as raised:
        _plan(_set(f"reading|W1|{LATE}", "serial", "W9"))
    assert raised.value.current == "W1"


def _two_tariffs() -> Account:
    before = _account()
    before.tariffs.append({**before.tariffs[0], "effective_date": SECOND, "water_per_m3": 20})
    return before


def test_tariff_date_moves_and_names_changed_stretches():
    planned = _plan(_set(f"tariff|{SECOND}", "effective_date", "2026-08-20"), before=_two_tariffs())
    assert [t["effective_date"] for t in planned.after.tariffs] == ["2026-01-01", "2026-08-20"]
    [changed] = planned.figures
    assert (changed.serial, changed.start) == ("W1", FIRST)
    assert (changed.before.amount, changed.after.amount) == (3000.0, 1500.0)


def test_a_tariff_moved_before_another_keeps_them_sorted_by_date():
    planned = _plan(_set(f"tariff|{SECOND}", "effective_date", "2025-12-01"), before=_two_tariffs())
    assert [t["effective_date"] for t in planned.after.tariffs] == ["2025-12-01", "2026-01-01"]


def test_a_tariff_moved_onto_another_tariffs_date_is_refused():
    planned = _plan(_set(f"tariff|{SECOND}", "effective_date", "2026-01-01"), before=_two_tariffs())
    assert planned.refusals == [texts.duplicate_tariff(date(2026, 1, 1))]


def test_apartment_moves_to_another_property():
    planned = _plan(_set("apartment|a2", "property", "p2"))
    assert planned.refusals == []
    assert records(planned.after, "apartment")["a2"]["property_id"] == "p2"
    [change] = planned.changes
    assert (change.old, change.new) == ("הגפן 7", "לאונר 18")


def test_an_apartment_moved_to_a_property_holding_its_name_is_refused():
    before = _account()
    records(before, "apartment")["a2"]["name"] = "גג"
    planned = _plan(_set("apartment|a2", "property", "p2"), before=before)
    assert planned.refusals == [texts.duplicate_apartment("גג", "לאונר 18")]


def test_an_apartment_moved_to_an_unknown_property_is_an_invalid_value():
    with pytest.raises(InvalidValue) as raised:
        _plan(_set("apartment|a2", "property", "p9"))
    assert raised.value.current == "הגפן 7"


def test_a_correction_over_one_transaction_is_refused_naming_its_size():
    before = _with_meter(
        _meter("W2", "a2"),
        [_reading(f"2026-0{1 + i % 9}-{1 + i // 9:02}", f"x{i}", i) for i in range(60)],
    )
    planned = _plan(_set("meter|W2", "serial", "W3"), before=before)
    assert planned.refusals == [texts.correction_too_large(122)]
    assert diff(before, planned.after).size() == 122


def test_a_retired_meter_may_move_to_an_apartment_with_a_live_meter_of_its_type():
    before = _with_meter(_meter("W2", "a2"), [])
    records(before, "meter")["W1"]["retired_at"] = "2026-08-15"
    assert _plan(_set("meter|W1", "apartment", "a2"), before=before).refusals == []


def test_a_retired_meter_and_its_live_successor_may_move_together():
    before = _with_meter(_meter("W2", "a1", retired_at="2026-05-01"), [])
    planned = _plan(
        _set("meter|W2", "apartment", "a2"), _set("meter|W1", "apartment", "a2"), before=before
    )
    assert planned.refusals == []


def test_a_retired_meter_may_take_the_type_of_a_live_meter():
    before = _account()
    records(before, "meter")["W1"]["retired_at"] = "2026-08-15"
    assert _plan(_set("meter|W1", "type", "electricity"), before=before).refusals == []


def test_a_merge_keeps_the_gone_meters_display_when_the_kept_meter_has_none():
    before = _with_meter(_meter("E2", "a1", "electricity"), [])
    planned = _plan(_set("meter|E1", "serial", "E2"), before=before)
    assert records(planned.after, "meter")["E2"]["display_choice"] == 0
    assert planned.warnings == []


def test_a_merge_of_two_displays_keeps_the_kept_meters_and_says_so():
    before = _with_meter({**_meter("E2", "a1", "electricity"), "display_choice": 1}, [])
    planned = _plan(_set("meter|E1", "serial", "E2"), before=before)
    assert records(planned.after, "meter")["E2"]["display_choice"] == 1
    assert planned.warnings == [texts.merged_display_differs("electricity", "E2", "bottom")]


def test_a_chain_of_serials_in_one_message_is_followed():
    planned = _plan(_set("meter|W1", "serial", "W2"), _set("meter|W2", "serial", "W3"))
    assert planned.refusals == [] and planned.figures == []
    assert records(planned.after, "meter")["W3"]["former_serials"] == ["W1", "W2"]


def _linked_alone() -> Account:
    """Meter N, read once, is all that apartment a4 and property p3 hold."""
    state = _with_meter(_meter("N", "a4"), [_reading("2026-08-20", "n1", 7)])
    state.properties.append({"id": "p3", "name": "הים 1"})
    state.apartments.append({**state.apartments[0], "id": "a4", "property_id": "p3", "name": "גן"})
    state.bills["a4"] = []
    return state


def test_moving_a_meters_last_reading_undoes_its_link_and_the_replacement():
    old = _meter("E0", "a1", "electricity", retired_at="2026-07-01")
    rows = [
        _reading("2026-05-01", "e0", 400),
        _reading("2026-06-30", "e9", 450),
    ]
    before = _with_meter(old, rows)
    records(before, "meter")["E1"]["replaces"] = "E0"
    planned = _plan(_set("reading|E1|2026-07-01#e1", "serial", "E0"), before=before)
    assert planned.refusals == []
    meters = records(planned.after, "meter")
    assert "E1" not in meters and "E1" not in planned.after.readings
    assert meters["E0"]["retired_at"] is None
    assert [r["seq"] for r in planned.after.readings["E0"]] == ["e0", "e9", "e1"]
    assert texts.meter_removed("electricity", "E1") in planned.warnings
    assert texts.replacement_undone("electricity", "E0") in planned.warnings


def test_moving_a_meters_last_reading_removes_the_place_made_for_it():
    before = _linked_alone()
    planned = _plan(_set("reading|N|2026-08-20#n1", "serial", "W1"), before=before)
    assert planned.refusals == []
    assert "a4" not in records(planned.after, "apartment")
    assert "p3" not in records(planned.after, "property")
    assert "a4" not in planned.after.bills
    for line in (
        texts.apartment_removed("גן"),
        texts.property_removed("הים 1"),
    ):
        assert line in planned.warnings
    writes = diff(before, planned.after)
    assert [record["id"] for _, record in writes.deletes["apartments"]] == ["a4"]


def test_a_property_holding_another_apartment_stays():
    before = _linked_alone()
    before.apartments.append({**before.apartments[0], "id": "a5", "property_id": "p3"})
    before.bills["a5"] = []
    planned = _plan(_set("reading|N|2026-08-20#n1", "serial", "W1"), before=before)
    assert "p3" in records(planned.after, "property")


@pytest.mark.parametrize(
    "serials",
    [
        [("W1", "E1"), ("E1", "Z")],
        [("W1", "W2"), ("W2", "Z")],
        [("W2", "Z"), ("W1", "W2")],
        [("W1", "W2"), ("W2", "W1")],
    ],
    ids=["through another type", "through another apartment", "rotation", "swap"],
)
def test_renaming_onto_a_serial_the_same_message_renames_is_refused(serials):
    before = _with_meter(_meter("W2", "a2"), [])
    operations = [_set(f"meter|{old}", "serial", new) for old, new in serials]
    planned = _plan(*operations, before=before)
    assert planned.refusals == [texts.one_serial_at_a_time()]


def test_a_meter_renamed_to_its_own_serial_beside_a_merge_is_no_collision():
    before = _with_meter(_meter("W2", "a1"), [])
    planned = _plan(
        _set("meter|W1", "serial", "W2"), _set("meter|W2", "serial", " W2 "), before=before
    )
    assert planned.refusals == []


def _replaced_on(retired_at, replaces="E0") -> Account:
    """E1 linked as the replacement of E0, which holds a reading; E1 has one reading."""
    old = _meter("E0", "a1", "electricity", retired_at=retired_at)
    before = _with_meter(old, [_reading("2026-05-01", "e0", 400)])
    records(before, "meter")["E1"]["replaces"] = replaces
    return before


def test_the_link_finds_the_replaced_meter_whatever_the_readings_date_became():
    before = _replaced_on("2026-06-01")
    planned = _plan(_set("reading|E1|2026-07-01#e1", "serial", "W1"), before=before)
    assert records(planned.after, "meter")["E0"]["retired_at"] is None


def test_the_link_finds_a_replaced_meter_under_a_former_serial():
    before = _replaced_on("2026-06-01", replaces="E00")
    records(before, "meter")["E0"]["former_serials"] = ["E00"]
    planned = _plan(_set("reading|E1|2026-07-01#e1", "serial", "W1"), before=before)
    assert records(planned.after, "meter")["E0"]["retired_at"] is None


def test_a_meter_with_no_link_undoes_no_replacement_even_on_the_same_date():
    before = _replaced_on("2026-07-01", replaces=None)
    planned = _plan(_set("reading|E1|2026-07-01#e1", "serial", "W1"), before=before)
    assert records(planned.after, "meter")["E0"]["retired_at"] == "2026-07-01"


def test_a_merge_keeps_the_gone_meters_link_when_the_kept_meter_has_none():
    before = _with_meter(_meter("E2", "a1", "electricity"), [])
    records(before, "meter")["E1"]["replaces"] = "E0"
    planned = _plan(_set("meter|E1", "serial", "E2"), before=before)
    assert records(planned.after, "meter")["E2"]["replaces"] == "E0"


def test_deleting_an_ordinary_reading_removes_it_and_recomputes():
    planned = _plan(_delete(f"reading|W1|{LATE}"))
    assert planned.refusals == []
    assert [r["seq"] for r in planned.after.readings["W1"]] == ["s1", "s3", "s4"]
    [deleted] = planned.changes
    label = texts.reading_label("water", "W1", date(2026, 5, 20))
    assert deleted.line == texts.reading_removed(label, 1040)


def test_deleting_a_retired_meters_last_reading_leaves_other_meters_alone():
    old = _meter("W0", "a1", retired_at="2026-07-01")
    before = _with_meter(old, [_reading("2026-05-01", "w0", 5)])
    records(before, "meter")["W1"]["replaces"] = "W0"
    planned = _plan(_delete("reading|W0|2026-05-01#w0"), before=before)
    assert planned.refusals == []
    assert "W0" not in records(planned.after, "meter")
    assert records(planned.after, "meter")["W1"]["retired_at"] is None


def test_deleting_a_meters_last_reading_undoes_the_link_and_the_replacement():
    old = _meter("E0", "a1", "electricity", retired_at="2026-07-01")
    before = _with_meter(old, [_reading("2026-05-01", "e0", 400)])
    records(before, "meter")["E1"]["replaces"] = "E0"
    planned = _plan(_delete("reading|E1|2026-07-01#e1"), before=before)
    assert planned.refusals == []
    meters = records(planned.after, "meter")
    assert "E1" not in meters and "E1" not in planned.after.readings
    assert meters["E0"]["retired_at"] is None
    assert texts.meter_removed("electricity", "E1") in planned.warnings
    assert texts.replacement_undone("electricity", "E0") in planned.warnings


def test_deleting_a_meters_last_reading_removes_the_place_made_for_it():
    before = _linked_alone()
    planned = _plan(_delete("reading|N|2026-08-20#n1"), before=before)
    assert planned.refusals == []
    assert "a4" not in records(planned.after, "apartment")
    assert "p3" not in records(planned.after, "property")
    for line in (
        texts.meter_removed("water", "N"),
        texts.apartment_removed("גן"),
        texts.property_removed("הים 1"),
    ):
        assert line in planned.warnings


def test_merging_two_properties_moves_the_apartment_then_deletes_the_emptied_property():
    planned = _plan(_delete("property|p2"), _set("apartment|a3", "property", "p1"))
    assert planned.refusals == []
    assert "p2" not in records(planned.after, "property")
    assert records(planned.after, "apartment")["a3"]["property_id"] == "p1"
    assert texts.property_removed("לאונר 18") in planned.warnings


def test_merging_two_apartments_reassigns_the_meters_then_deletes_the_emptied_apartment():
    before = _account()
    planned = _plan(
        _delete("apartment|a1"),
        _set("meter|E1", "apartment", "a2"),
        _set("meter|W1", "apartment", "a2"),
        before=before,
    )
    assert planned.refusals == []
    assert "a1" not in records(planned.after, "apartment")
    assert "a1" not in planned.after.bills
    assert {m["apartment_id"] for m in planned.after.meters} == {"a2"}
    assert texts.apartment_removed("עורף") in planned.warnings
    deleted = diff(before, planned.after).deletes["apartments"]
    assert [record["id"] for _, record in deleted] == ["a1"]


def test_a_merge_onto_a_live_meter_of_the_type_is_refused():
    before = _with_meter(_meter("W2", "a2"), [_reading("2026-05-01", "w", 5)])
    planned = _plan(
        _set("meter|W1", "apartment", "a2"),
        _set("meter|E1", "apartment", "a2"),
        _delete("apartment|a1"),
        before=before,
    )
    assert planned.refusals == [texts.live_meter_exists("water", "קדמית")]


def test_deleting_an_apartment_deletes_its_meters_and_their_readings():
    before = _account()
    planned = _plan(_delete("apartment|a1"), before=before)
    assert planned.refusals == []
    assert "a1" not in records(planned.after, "apartment")
    assert "a1" not in planned.after.bills
    assert planned.after.meters == []
    assert planned.after.readings == {}
    assert "p1" in records(planned.after, "property")
    [deleted] = planned.changes
    assert deleted.line == texts.apartment_removed("עורף")
    assert texts.meter_removed("electricity", "E1", 1) in planned.warnings
    assert texts.meter_removed("water", "W1", 4) in planned.warnings


def test_a_reading_deleted_by_name_is_not_counted_on_its_meters_line():
    planned = _plan(_delete("apartment|a1"), _delete(f"reading|W1|{LAST}"))
    assert planned.refusals == []
    assert texts.meter_removed("water", "W1", 3) in planned.warnings


def test_deleting_a_property_deletes_its_apartments_and_what_they_hold():
    before = _account()
    planned = _plan(_delete("property|p1"), before=before)
    assert planned.refusals == []
    assert [p["id"] for p in planned.after.properties] == ["p2"]
    assert [a["id"] for a in planned.after.apartments] == ["a3"]
    assert planned.after.meters == []
    assert planned.after.readings == {}
    for line in (
        texts.property_removed("הגפן 7"),
        texts.apartment_removed("עורף"),
        texts.apartment_removed("קדמית"),
        texts.meter_removed("water", "W1", 4),
    ):
        assert line in [c.line for c in planned.changes] + planned.warnings


def test_deleting_an_apartment_whose_meter_replaced_another_deletes_both():
    old = _meter("E0", "a1", "electricity", retired_at="2026-07-01")
    before = _with_meter(old, [_reading("2026-05-01", "e0", 400)])
    records(before, "meter")["E1"]["replaces"] = "E0"
    planned = _plan(_delete("apartment|a1"), before=before)
    assert planned.refusals == []
    assert planned.after.meters == []
    assert texts.replacement_undone("electricity", "E0") not in planned.warnings


def test_deleting_an_apartment_with_a_bill_is_refused_naming_the_bill():
    planned = _billed_plan(_delete("apartment|a1"))
    assert _locked_water() in planned.refusals
    assert planned.changes != [] and planned.figures == []


def test_deleting_a_property_with_a_billed_apartment_is_refused_naming_the_bill():
    planned = _billed_plan(_delete("property|p1"))
    assert _locked_water() in planned.refusals


def test_a_delegate_cannot_delete_an_apartment_with_what_it_holds():
    planned = _plan(_delete("apartment|a1"), user=HELPER_USER)
    assert planned.refusals == [texts.owner_only()]


def test_deleting_an_empty_apartment_keeps_its_property():
    before = _account()
    planned = _plan(_delete("apartment|a3"), before=before)
    assert planned.refusals == []
    assert "a3" not in records(planned.after, "apartment")
    assert "a3" not in planned.after.bills
    assert "p2" in records(planned.after, "property")
    [deleted] = planned.changes
    assert deleted.line == texts.apartment_removed("גג")


def test_deleting_an_empty_property():
    before = _account()
    before.properties.append({"id": "p3", "name": "הים 1"})
    planned = _plan(_delete("property|p3"), before=before)
    assert planned.refusals == []
    assert "p3" not in records(planned.after, "property")


def test_deleting_a_tariff_names_the_stretches_whose_charge_changes():
    before = _account()
    before.tariffs.append({**before.tariffs[0], "effective_date": "2026-06-01", "water_per_m3": 20})
    planned = _plan(_delete("tariff|2026-06-01"), before=before)
    assert planned.refusals == []
    assert [t["effective_date"] for t in planned.after.tariffs] == ["2026-01-01"]
    [deleted] = planned.changes
    assert deleted.line == texts.tariff_removed(texts.tariff_label(date(2026, 6, 1)))
    changed = {(f.serial, f.start): (f.before.amount, f.after.amount) for f in planned.figures}
    assert changed[("W1", FIRST)] == (3000, 1500)


def test_a_meter_retired_by_hand_keeps_its_date():
    planned = _plan(_set("meter|W1", "retired_at", "2026-08-20"))
    assert planned.refusals == []
    assert records(planned.after, "meter")["W1"]["retired_at"] == "2026-08-20"
    [change] = planned.changes
    assert (change.old, change.new) == (texts.EMPTY_VALUE, "20/08/2026")


def test_clearing_retired_at_brings_the_meter_back():
    old = _meter("W0", "a2", retired_at="2026-07-01")
    before = _with_meter(old, [_reading("2026-05-01", "w0", 5)])
    planned = _plan(_set("meter|W0", "retired_at", None), before=before)
    assert planned.refusals == []
    assert records(planned.after, "meter")["W0"]["retired_at"] is None
    assert texts.replacement_undone("water", "W0") in planned.warnings


def test_clearing_retired_at_is_refused_while_a_live_meter_of_the_type_stands():
    old = _meter("W0", "a1", retired_at="2026-07-01")
    before = _with_meter(old, [_reading("2026-05-01", "w0", 5)])
    planned = _plan(_set("meter|W0", "retired_at", None), before=before)
    assert planned.refusals == [texts.live_meter_exists("water", "עורף")]


def test_a_replacement_undone_with_the_new_meter_retired_in_one_message():
    old = _meter("W0", "a1", retired_at="2026-07-01")
    before = _with_meter(old, [_reading("2026-05-01", "w0", 5)])
    planned = _plan(
        _set("meter|W0", "retired_at", None),
        _set("meter|W1", "retired_at", "2026-08-20"),
        before=before,
    )
    assert planned.refusals == []


def test_deletes_run_after_plain_sets_and_before_key_changes():
    planned = _plan(
        _set("meter|W1", "serial", "W2"),
        _delete(f"reading|W1|{LATE}"),
        _set(f"reading|W1|{LAST}", "value", "1160"),
    )
    assert planned.refusals == []
    assert [r["value"] for r in planned.after.readings["W2"]] == [1000, 1100, 1160]


def test_deleting_a_reset_reading_passes_the_reset_to_the_next_reading():
    before = _account()
    before.readings["W1"][1].update(value=5, resets=True)
    before.readings["W1"].insert(2, _reading("2026-06-01", "s25", 9))
    before.readings["W1"][3]["value"] = 70
    before.readings["W1"][4]["value"] = 120
    planned = _plan(_delete(f"reading|W1|{LATE}"), before=before)
    readings = planned.after.readings["W1"]
    assert readings[1]["resets"] is True
    assert billing.units(readings, readings[0], readings[2]) == 61


def test_deleting_a_meter_with_no_readings_removes_its_row_and_undoes_its_link():
    old = _meter("E0", "a1", "electricity", retired_at="2026-07-01")
    before = _with_meter(old, [_reading("2026-05-01", "e0", 400)])
    before.meters.append({**_meter("E9", "a1", "electricity"), "replaces": "E0"})
    before.readings["E9"] = []
    records(before, "meter")["E1"]["retired_at"] = "2026-07-02"
    planned = _plan(_delete("meter|E9"), before=before)
    assert planned.refusals == []
    assert "E9" not in records(planned.after, "meter")
    assert "E9" not in planned.after.readings
    assert records(planned.after, "meter")["E0"]["retired_at"] is None


@pytest.mark.parametrize(
    "targets",
    [
        ("reading|N|2026-08-20#n1", "meter|N"),
        ("meter|N", "apartment|a4"),
        ("meter|N", "apartment|a4", "property|p3"),
        ("reading|N|2026-08-20#n1", "meter|N", "apartment|a4", "property|p3"),
    ],
)
def test_deletes_that_reach_the_same_record_read_alike_in_any_order(targets):
    plans = [
        _plan(*[_delete(target) for target in order], before=_linked_alone())
        for order in (targets, targets[::-1])
    ]
    for planned in plans:
        assert planned.refusals == []
        assert "N" not in records(planned.after, "meter")
        assert "a4" not in records(planned.after, "apartment")
        assert "p3" not in records(planned.after, "property")
        assert len(planned.changes) == len(targets)
    assert plans[0].after == plans[1].after
    assert {c.line for c in plans[0].changes} == {c.line for c in plans[1].changes}


def test_a_delete_of_a_record_absent_from_the_account_still_raises():
    with pytest.raises(UnknownTarget):
        _plan(_delete("meter|E1"), _delete("meter|nope"))


def test_a_merge_of_a_meter_the_message_moves_away_is_refused():
    retired = _meter("W2", "a1", retired_at="2026-05-02")
    before = _with_meter(retired, [_reading("2026-05-01", "x", 5)])
    planned = _plan(
        _set("meter|W2", "apartment", "a2"), _set("meter|W2", "serial", "W1"), before=before
    )
    assert planned.refusals == [texts.serial_taken("W1")]


def test_a_merge_of_a_meter_the_message_moves_in_is_judged_where_it_lands():
    retired = _meter("W2", "a2", retired_at="2026-05-02")
    before = _with_meter(retired, [_reading("2026-05-02", "x", 1001)])
    planned = _plan(
        _set("meter|W2", "apartment", "a1"), _set("meter|W2", "serial", "W1"), before=before
    )
    assert planned.refusals == []
    assert "W2" not in records(planned.after, "meter")


@pytest.mark.parametrize("target", ["apartment|a3", "property|p2"])
def test_a_delegate_is_refused_deleting_an_apartment_or_a_property(target):
    before = _account()
    planned = _plan(_delete(target), before=before, user=HELPER_USER)
    assert planned.refusals == [texts.owner_only()]
    assert planned.changes == []


def test_a_refused_delete_refuses_the_whole_message_of_a_delegate():
    planned = _plan(
        _set(f"reading|W1|{LATE}", "value", "1050"), _delete("apartment|a3"), user=HELPER_USER
    )
    assert planned.refusals == [texts.owner_only()]


@pytest.mark.parametrize(
    "operation",
    [_set(f"reading|W1|{LATE}", "value", "1050"), _delete("tariff|2026-01-01")],
)
def test_a_delegate_is_refused_another_persons_reading_and_a_tariff(operation):
    assert _plan(operation, user=HELPER_USER).refusals == [texts.owner_only()]


def _helper_reading(day) -> tuple[Account, str]:
    """The account with a reading of W1 the helper saved on day, and its target."""
    before = _account()
    seq = f"{day}T09:00:00_h1"
    before.readings["W1"].append({**_reading(day, seq, 1200), "recorded_by": HELPER})
    return before, f"reading|W1|{day}#{seq}"


def test_a_delegate_corrects_and_deletes_their_own_reading_of_today():
    before, target = _helper_reading(TODAY.isoformat())
    assert _plan(_set(target, "value", "1210"), before=before, user=HELPER_USER).refusals == []
    assert _plan(_delete(target), before=before, user=HELPER_USER).refusals == []


def test_a_delegate_is_refused_their_own_reading_of_an_earlier_day():
    before, target = _helper_reading("2026-10-28")
    planned = _plan(_set(target, "value", "1210"), before=before, user=HELPER_USER)
    assert planned.refusals == [texts.owner_only()]


def _address(old, new) -> Operation:
    return _set(f"delegate|{old}", "address", new)


def test_a_corrected_address_moves_the_delegate_and_names_who_gains_and_loses():
    before = _account()
    planned = _plan(_address(HELPER, " Fresh@X.com "), before=before)
    assert planned.refusals == []
    assert [d["email"] for d in planned.after.delegates] == [FRESH, OTHER]
    [change] = planned.changes
    assert (change.old, change.new) == (HELPER, FRESH)
    assert change.record_label == texts.delegate_label(HELPER)
    assert change.field_label == FIELDS[("delegate", "address")].label
    assert planned.warnings == [texts.access_lost(HELPER), texts.access_gained(FRESH)]
    assert diff(before, planned.after).size() == 2


def test_a_delegate_is_refused_correcting_a_delegate_address():
    planned = _plan(_address(HELPER, FRESH), user=HELPER_USER)
    assert planned.refusals == [texts.owner_only()]


def test_an_address_of_another_delegate_of_the_account_is_refused():
    planned = _plan(_address(HELPER, OTHER))
    assert planned.refusals == [texts.delegate_exists(OTHER)]


def test_an_address_that_is_no_address_asks_again_with_the_one_on_record():
    with pytest.raises(InvalidValue) as raised:
        _plan(_address(HELPER, "not an address"))
    assert raised.value.current == HELPER


def test_the_same_address_changes_nothing():
    assert _plan(_address(HELPER, HELPER.upper())).changes == []


def test_an_unknown_delegate_is_refused_naming_the_address():
    planned = _plan(_address("Nobody@x.com", FRESH))
    assert planned.refusals == [texts.unknown_delegate("nobody@x.com")]


def test_a_delegate_target_in_another_case_finds_the_delegate():
    planned = _plan(_address(HELPER.upper(), FRESH))
    assert planned.refusals == []
    assert [d["email"] for d in planned.after.delegates] == [FRESH, OTHER]


def test_deleting_a_delegate_is_refused_saying_what_can_be_done():
    planned = _plan(_delete(f"delegate|{HELPER}"))
    assert planned.refusals == [texts.delegate_not_removable(HELPER)]
    assert planned.after.delegates == _account().delegates


def _with_tariffs(count) -> tuple[Account, list[Operation]]:
    before = _account()
    days = [f"2020-{month:02}-{day:02}" for month in range(1, 13) for day in range(1, 11)]
    tariff = before.tariffs[0]
    before.tariffs = [{**tariff, "effective_date": day} for day in days[:count]]
    return before, [_set(f"tariff|{day}", "water_price", "11") for day in days[:count]]


def test_the_access_delete_and_put_count_towards_the_row_limit():
    before, prices = _with_tariffs(98)
    assert _plan(*prices, _address(HELPER, FRESH), before=before).refusals == []
    before, prices = _with_tariffs(99)
    planned = _plan(*prices, _address(HELPER, FRESH), before=before)
    assert planned.refusals == [texts.correction_too_large(101)]


def test_a_delegate_asking_to_remove_a_delegate_is_told_the_owner_can():
    assert _plan(_delete(f"delegate|{OTHER}"), user=HELPER_USER).refusals == [texts.owner_only()]


def test_a_delegate_is_refused_deleting_a_meter_with_more_than_one_reading():
    planned = _plan(_delete("meter|W1"), user=HELPER_USER)
    assert planned.refusals == [texts.owner_only()]


def test_a_delegate_is_refused_deleting_each_reading_of_a_meter_in_one_message():
    before = _account()
    ids = [f"reading|E1|{r['date']}#{r['seq']}" for r in before.readings["E1"]]
    before.readings["E1"].append(_reading("2026-08-01", "e2", 600))
    ids.append("reading|E1|2026-08-01#e2")
    planned = _plan(*[_delete(i) for i in ids], before=before, user=HELPER_USER)
    assert planned.refusals == [texts.owner_only()]


def test_a_delegate_still_undoes_a_link_they_made_today():
    before = _linked_alone()
    seq = f"{TODAY}T09:00:00_n1"
    before.readings["N"] = [{**_reading(TODAY.isoformat(), seq, 7), "recorded_by": HELPER}]
    planned = _plan(_delete(f"reading|N|{TODAY}#{seq}"), before=before, user=HELPER_USER)
    assert planned.refusals == []
    assert "a4" not in records(planned.after, "apartment")


def test_a_delegate_is_refused_when_a_place_holds_two_single_reading_meters():
    before = _linked_alone()
    before.meters.append({**_meter("M", "a4"), "type": "electricity"})
    before.readings["M"] = [_reading("2026-08-21", "m1", 9)]
    planned = _plan(
        _delete("reading|N|2026-08-20#n1"),
        _delete("reading|M|2026-08-21#m1"),
        before=before,
        user=HELPER_USER,
    )
    assert planned.refusals == [texts.owner_only()]


def test_a_delegate_renaming_a_meter_is_refused():
    assert _plan(_set("meter|W1", "serial", "W9"), user=HELPER_USER).refusals == [
        texts.owner_only()
    ]


def test_the_owner_deletes_a_meter_with_its_readings():
    assert _plan(_delete("meter|W1")).refusals != [texts.owner_only()]


# ---------------------------------------------------------------------------------------------
# Corrections of billed data

BILL_CREATED = "2026-07-02T10:00:00.000000_ab12"
BILL_SENT = "2026-07-02T10:00:05.000000_cd34"
BILL_START, BILL_END = "2026-05-01#s1", "2026-07-01#s3"


def _billed() -> Account:
    """Apartment a1's water meter W1 billed from 1/5 to 1/7 at 10 per m3 and read once since,
    and its electricity meter E1 billed over the same days with no electricity price in force."""
    plain = {"image_key": "k", "recorded_by": "u", "resets": False}
    water = [
        {"date": "2026-05-01", "seq": "s1", "value": 1000, **plain},
        {"date": "2026-05-20", "seq": "s2", "value": 1040, **plain},
        {"date": "2026-07-01", "seq": "s3", "value": 1100, **plain},
        {"date": "2026-08-15", "seq": "s4", "value": 1150, **plain},
    ]
    electricity = [
        {"date": "2026-05-01", "seq": "e0", "value": 400, **plain},
        {"date": "2026-07-01", "seq": "e1", "value": 500, **plain},
    ]

    def meter(serial, meter_type, billed_to):
        return {
            "serial": serial,
            "apartment_id": "a1",
            "type": meter_type,
            "display_choice": None,
            "label_hint": None,
            "retired_at": None,
            "former_serials": [],
            "replaces": None,
            "billed_to": billed_to,
        }

    def line(serial, meter_type, start, end, units, price, prepaid=None):
        amount = None if price is None else round(units * price, 2)
        share = billing.allowance(prepaid, key_day(start), key_day(end))
        return {
            "serial": serial,
            "type": meter_type,
            "start": start,
            "end": end,
            "units": units,
            "price": price,
            "amount": amount,
            "tariff_changed": False,
            "prepaid": prepaid,
            "allowance": share,
        }

    bill = {
        "created": BILL_CREATED,
        "meters": [
            line("W1", "water", BILL_START, BILL_END, 100, 10, prepaid=150),
            line("E1", "electricity", "2026-05-01#e0", "2026-07-01#e1", 100, None),
        ],
        "total": None,
        "due": None,
        "to_pay": None,
        "report_sent_at": BILL_SENT,
    }
    return Account(
        properties=[{"id": "p1", "name": "הגפן 7"}],
        apartments=[
            {
                "id": "a1",
                "property_id": "p1",
                "name": "עורף",
                "hint_months": 2,
                "prepaid_electricity": 250,
                "prepaid_water": 300,
                "vacant": False,
                "bill_declined_on": None,
            },
            {
                "id": "a2",
                "property_id": "p1",
                "name": "קדמית",
                "hint_months": 2,
                "prepaid_electricity": None,
                "prepaid_water": None,
                "vacant": False,
                "bill_declined_on": None,
            },
        ],
        meters=[meter("W1", "water", BILL_END), meter("E1", "electricity", "2026-07-01#e1")],
        readings={"W1": water, "E1": electricity},
        tariffs=[
            {
                "effective_date": "2026-01-01",
                "electricity_per_kwh": None,
                "water_per_m3": 10,
                "source_image_key": None,
            }
        ],
        delegates=[],
        bills={"a1": [bill], "a2": []},
    )


def _billed_plan(*operations):
    return plan(_billed(), list(operations), TODAY, OWNER_USER)


def test_hint_months_correction():
    planned = _billed_plan(_set("apartment|a1", "hint_months", "3"))
    assert planned.refusals == []
    [apartment, _] = planned.after.apartments
    assert apartment["hint_months"] == 3
    [change] = planned.changes
    assert (change.field_label, change.old, change.new) == (
        FIELDS[("apartment", "hint_months")].label,
        "2",
        "3",
    )
    assert planned.figures == []
    with pytest.raises(InvalidValue):
        _billed_plan(_set("apartment|a1", "hint_months", "0"))


@pytest.mark.parametrize(
    "operation",
    [
        _delete(f"reading|W1|{BILL_END}"),
        _set(f"reading|W1|{BILL_END}", "date", "2026-07-03"),
        _set(f"reading|W1|{BILL_END}", "serial", "E1"),
        _delete(f"reading|W1|{BILL_START}"),
    ],
)
def test_delete_bill_edge_reading_refused(operation):
    planned = _billed_plan(operation)
    day = date(2026, 7, 1) if BILL_END in operation.target else date(2026, 5, 1)
    assert planned.refusals == [
        texts.billed_reading_locked("water", "W1", day, "עורף", date(2026, 5, 1), date(2026, 7, 1))
    ]
    assert planned.figures == []


def test_a_billed_meter_cannot_move_to_another_apartment():
    planned = _billed_plan(_set("meter|W1", "apartment", "a2"))
    assert planned.refusals == [
        texts.billed_meter_locked("water", "W1", "עורף", date(2026, 5, 1), date(2026, 7, 1))
    ]


def test_a_never_billed_meter_moves_freely():
    before = _billed()
    before.meters.append({**before.meters[0], "serial": "W2", "billed_to": None})
    before.readings["W2"] = [{**before.readings["W1"][0], "seq": "w2"}]
    planned = plan(before, [_set("meter|W2", "apartment", "a2")], TODAY, OWNER_USER)
    assert planned.refusals == []
    assert records(planned.after, "meter")["W2"]["apartment_id"] == "a2"


def test_redate_into_billed_time_marks_late():
    planned = _billed_plan(_set("reading|W1|2026-08-15#s4", "date", "2026-06-10"))
    assert planned.refusals == []
    moved = records(planned.after, "reading")["W1|2026-06-10#s4"]
    assert moved["late"] is True
    assert texts.reading_turns_late("water", "W1", date(2026, 6, 10), date(2026, 7, 1)) in (
        planned.warnings
    )
    assert planned.after.bills == _billed().bills
    [stretch] = planned.figures
    assert (stretch.serial, stretch.billed, stretch.after) == ("W1", False, None)
    back = plan(
        planned.after, [_set("reading|W1|2026-06-10#s4", "date", "2026-08-16")], TODAY, OWNER_USER
    )
    assert "late" not in records(back.after, "reading")["W1|2026-08-16#s4"]


def test_value_change_inside_bill_recomputes_the_bill_and_the_stretch_after_it():
    planned = _billed_plan(_set(f"reading|W1|{BILL_END}", "value", "1110"))
    assert planned.refusals == []
    [bill] = planned.after.bills["a1"]
    water = bill["meters"][0]
    assert (water["units"], water["price"], water["amount"]) == (110, 10, 1100)
    assert [(f.serial, f.billed) for f in planned.figures] == [("W1", True), ("W1", False)]
    billed, unbilled = planned.figures
    assert (billed.before.units, billed.after.units) == (100, 110)
    assert (unbilled.before.units, unbilled.after.units) == (50, 40)


def test_tariff_prices_unpriced_bill_line_only():
    planned = _billed_plan(
        _set("tariff|2026-01-01", "electricity_price", "0.5"),
        _set("tariff|2026-01-01", "water_price", "12"),
    )
    assert planned.refusals == []
    [bill] = planned.after.bills["a1"]
    water, electricity = bill["meters"]
    assert (water["price"], water["amount"]) == (10, 1000)
    assert (electricity["price"], electricity["amount"]) == (0.5, 50)
    assert bill["total"] == 1050
    assert [(f.serial, f.billed) for f in planned.figures] == [("E1", True), ("W1", False)]


def _locked_water() -> str:
    return texts.billed_meter_locked("water", "W1", "עורף", date(2026, 5, 1), date(2026, 7, 1))


def test_rebill_keeps_the_stored_prepaid():
    """The apartment's water amount is 300 now; the bill was made at 150, and a corrected end
    value keeps it."""
    planned = _billed_plan(_set(f"reading|W1|{BILL_END}", "value", "1110"))
    assert planned.refusals == []
    water = planned.after.bills["a1"][0]["meters"][0]
    assert (water["units"], water["amount"], water["prepaid"]) == (110, 1100, 150)
    assert water["allowance"] == billing.allowance(150, "2026-05-01", "2026-07-01")


def test_a_type_change_takes_the_new_types_amount():
    before = _billed()
    records(before, "meter")["W1"]["retired_at"] = "2026-08-15"
    planned = plan(before, [_set("meter|E1", "type", "water")], TODAY, OWNER_USER)
    assert planned.refusals == []
    electric = planned.after.bills["a1"][0]["meters"][1]
    assert (electric["type"], electric["prepaid"]) == ("water", 300)
    assert electric["allowance"] == billing.allowance(300, "2026-05-01", "2026-07-01")


def test_a_rebilled_bill_recomputes_its_amount_to_pay():
    planned = _billed_plan(_set("tariff|2026-01-01", "electricity_price", "0.5"))
    [bill] = planned.after.bills["a1"]
    assert (bill["total"], bill["due"], bill["to_pay"]) == (
        billing.sums(bill["meters"])["total"],
        billing.sums(bill["meters"])["due"],
        billing.sums(bill["meters"])["to_pay"],
    )
    assert bill["to_pay"] is not None


def test_bill_figures_name_each_lines_allowance_and_the_amount_to_pay():
    bill = _billed().bills["a1"][0]
    figures = bill_figures(bill)
    assert figures[0] == ("water", 100, 10, 1000, bill["meters"][0]["allowance"])
    assert figures[-1] == (None, None)


def test_a_billed_meter_cannot_be_deleted():
    assert _billed_plan(_delete("meter|W1")).refusals == [_locked_water()]


def test_a_billed_meter_cannot_merge_into_another():
    before = _billed()
    before.meters.append({**before.meters[0], "serial": "W2", "billed_to": None})
    before.readings["W2"] = [{**before.readings["W1"][-1], "date": "2026-08-20", "seq": "w2"}]
    planned = plan(before, [_set("meter|W1", "serial", "W2")], TODAY, OWNER_USER)
    assert planned.refusals == [_locked_water()]


def test_a_renamed_billed_meter_keeps_its_bill_lines():
    planned = _billed_plan(_set("meter|W1", "serial", "W9"))
    assert planned.refusals == []
    [bill] = planned.after.bills["a1"]
    assert [line["serial"] for line in bill["meters"]] == ["W9", "E1"]
    assert planned.figures == []


def _billed_reset() -> Account:
    """_billed with W1 reset to 5 at its 20/05 reading, which counts inside the bill: no reading
    lies between the bill's start and the reset, so the bill counts the 60 units after it."""
    state = _billed()
    state.readings["W1"][1].update(value=5, resets=True)
    state.readings["W1"][2]["value"] = 65
    state.bills["a1"][0]["meters"][0].update(units=60, amount=600)
    return state


def _reset_locked() -> str:
    return texts.billed_reset_locked(
        "water", "W1", date(2026, 5, 20), "עורף", date(2026, 5, 1), date(2026, 7, 1)
    )


def test_a_reset_redated_within_its_bill_stays_counted():
    before = _billed_reset()
    planned = plan(
        before, [_set("reading|W1|2026-05-20#s2", "date", "2026-05-25")], TODAY, OWNER_USER
    )
    assert planned.refusals == []
    moved = records(planned.after, "reading")["W1|2026-05-25#s2"]
    assert "late" not in moved and moved["resets"] is True
    assert planned.after.bills == before.bills
    assert planned.figures == []


@pytest.mark.parametrize(
    "operation",
    [
        _set("reading|W1|2026-05-20#s2", "date", "2026-07-10"),
        _set("reading|W1|2026-05-20#s2", "date", "2026-04-20"),
        _set("reading|W1|2026-05-20#s2", "serial", "E1"),
    ],
)
def test_a_reset_a_bill_counts_cannot_leave_it(operation):
    planned = plan(_billed_reset(), [operation], TODAY, OWNER_USER)
    assert planned.refusals == [_reset_locked()]


@pytest.mark.parametrize(
    ("operation", "moved_id"),
    [
        (_set("reading|W1|2026-05-20#s2", "date", "2026-04-20"), "W1|2026-04-20#s2"),
        (_set("reading|W1|2026-05-20#s2", "serial", "E1"), "E1|2026-05-20#s2"),
    ],
)
def test_a_counted_reading_without_a_reset_may_leave_its_bill(operation, moved_id):
    before = _billed()
    planned = plan(before, [operation], TODAY, OWNER_USER)
    assert planned.refusals == []
    assert records(planned.after, "reading")[moved_id]["late"] is True
    [bill] = planned.after.bills["a1"]
    assert bill["meters"][0]["units"] == 100


def test_deleting_a_late_reset_changes_no_bill():
    before = _billed()
    before.readings["W1"][1].update(late=True, resets=True)
    planned = plan(before, [_delete("reading|W1|2026-05-20#s2")], TODAY, OWNER_USER)
    assert planned.refusals == []
    assert planned.after.readings["W1"][1]["resets"] is False
    assert planned.after.bills == before.bills
    assert planned.figures == []


def test_a_value_correction_leaving_a_bill_negative_is_refused():
    """W1's bill start raised to 1150 would make the bill count 1100 - 1150, the value falling to
    1040 on 20/05 with no reset."""
    planned = _billed_plan(_set(f"reading|W1|{BILL_START}", "value", "1150"))
    assert planned.refusals == [
        texts.bill_line_runs_back(
            "water",
            "W1",
            "עורף",
            date(2026, 5, 1),
            date(2026, 7, 1),
            {"value": 1150, "date": "2026-05-01"},
            {"value": 1040, "date": "2026-05-20"},
        )
    ]


def test_a_figure_change_names_the_stretch_before_and_after_on_lines_of_their_own():
    """E1 reads 700 on 1/6 and 500 on 1/7, so its values run back; moving the 500 to 1/5 puts
    them in order."""
    before = _account()
    before.readings["E1"] = [_reading("2026-06-01", "e0", 700), *before.readings["E1"]]
    planned = plan(
        before, [_set("reading|E1|2026-07-01#e1", "date", "2026-05-01")], TODAY, OWNER_USER
    )
    [figure] = planned.figures
    meter = texts.meter_name("electricity", "E1")
    assert figure.line.split("\n") == [
        f"הגפן 7 / עורף · {meter}, הצריכה שלא חויבה:",
        f"לפני התיקון: מ־01/06/2026, {texts.READINGS_RUN_BACK}",
        "אחרי התיקון: מ־01/05/2026, 200 קוט״ש, עלות 100.00 ₪",
    ]
