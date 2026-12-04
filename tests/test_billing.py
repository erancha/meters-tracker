"""Billing arithmetic: where a meter's next bill starts, which readings it can end on, the units
over a stretch, where a stretch's value runs back, and the line priced on its end date."""

from datetime import date

import pytest

from common import billing
from common.billing import (
    EndChoice,
    billing_start,
    counted,
    end_choice,
    first_drop,
    is_late,
    line,
    past_hint,
    unbilled,
    unbilled_days,
    units,
)

METER = {"serial": "W1", "type": "water", "billed_to": None}


def reading(day, value, seq="1", resets=False, late=False):
    r = {"date": day, "seq": seq, "value": value, "resets": resets}
    if late:
        r["late"] = True
    return r


def key(r):
    return f"{r['date']}#{r['seq']}"


A = reading("2026-09-01", 100)
B = reading("2026-10-01", 150)
C = reading("2026-11-01", 200)
D = reading("2026-12-01", 260)
READINGS = [A, B, C, D]


def test_billing_start_is_earliest_when_never_billed():
    assert billing_start(METER, READINGS) is A
    assert billing_start(METER, []) is None


def test_billing_start_follows_billed_to():
    meter = {**METER, "billed_to": key(C)}
    assert billing_start(meter, READINGS) is C
    assert unbilled(meter, READINGS) == [D]


def test_billed_to_naming_no_reading_raises():
    with pytest.raises(ValueError):
        billing_start({**METER, "billed_to": "2026-01-01#9"}, READINGS)


def test_late_reading_on_and_before_start():
    meter = {**METER, "billed_to": key(C)}
    assert is_late(meter, READINGS, "2026-11-01")
    assert is_late(meter, READINGS, "2026-10-15")
    assert not is_late(meter, READINGS, "2026-11-02")
    assert not is_late(METER, READINGS, "2026-01-01")


def test_late_readings_are_not_counted():
    stray = reading("2026-10-15", 160, late=True)
    readings = [A, B, stray, C]
    assert counted(readings) == [A, B, C]
    assert billing_start({**METER, "billed_to": key(B)}, readings) is B
    assert unbilled({**METER, "billed_to": key(B)}, readings) == [C]


def test_units_sum_reset_stretches():
    r1, r2 = reading("2026-01-01", 100), reading("2026-02-01", 150)
    r3, r4 = reading("2026-03-01", 5, resets=True), reading("2026-04-01", 20)
    assert units([r1, r2, r3, r4], r1, r4) == 65
    assert units([r1, r2, r3, r4], r1, r2) == 50


def test_units_keep_one_decimal_with_no_float_residue():
    r1, r2 = reading("2026-01-01", 700.1), reading("2026-02-01", 725.4)
    assert units([r1, r2], r1, r2) == 25.3
    r3 = reading("2026-03-01", 730.1)
    assert units([r1, r2, r3], r1, r3) == 30


def test_end_choice_exact():
    assert end_choice(READINGS, A, "2026-11-01") == EndChoice(C, None, None)


def test_end_choice_both_sides():
    assert end_choice(READINGS, A, "2026-10-20") == EndChoice(None, B, C)


def test_end_choice_one_side():
    assert end_choice(READINGS, A, "2027-01-01") == EndChoice(None, D, None)
    assert end_choice(READINGS, B, "2026-09-15") == EndChoice(None, None, C)


def test_end_choice_none_after_start():
    assert end_choice([A], A, "2026-10-01") == EndChoice(None, None, None)


def test_line_prices_on_end_date_and_flags_tariff_change():
    tariffs = [
        {"effective_date": "2026-01-01", "water_per_m3": 10.0, "electricity_per_kwh": 1.0},
        {"effective_date": "2026-10-15", "water_per_m3": 12.0, "electricity_per_kwh": 1.0},
    ]
    changed = line(METER, READINGS, A, C, tariffs, None)
    assert (changed.serial, changed.type, changed.units) == ("W1", "water", 100)
    assert (changed.price, changed.amount, changed.tariff_changed) == (12.0, 1200.0, True)
    steady = line(METER, READINGS, C, D, tariffs, None)
    assert (steady.price, steady.tariff_changed) == (12.0, False)
    early = line(METER, READINGS, A, B, tariffs, None)
    assert (early.price, early.amount, early.tariff_changed) == (10.0, 500.0, False)
    unpriced = line(METER, READINGS, A, B, [], None)
    assert (unpriced.price, unpriced.amount) == (None, None)


def test_allowance_counts_the_stretch_days():
    assert billing.allowance(250, "2026-03-15", "2026-11-26") == round(250 * 256 * 12 / 365, 2)
    assert billing.allowance(None, "2026-03-15", "2026-11-26") is None


def test_allowance_of_a_zero_day_stretch_is_zero():
    assert billing.allowance(250, "2026-11-26", "2026-11-26") == 0


def test_charged_never_goes_below_zero_or_offsets():
    assert billing.charged(2488.54, 2104.11) == 384.43
    assert billing.charged(180.0, 1263.16) == 0
    assert billing.charged(180.0, None) == 180.0
    assert billing.charged(None, 100.0) is None
    assert billing.due([384.43, 0]) == 384.43
    assert billing.due([384.43, None]) is None


def test_to_pay_rounds_down_to_tens():
    assert billing.to_pay(2488.54) == 2480
    assert billing.to_pay(9.99) == 0
    assert billing.to_pay(None) is None


def test_a_line_carries_its_prepaid_and_allowance():
    tariffs = [{"effective_date": "2026-01-01", "water_per_m3": 10.0, "electricity_per_kwh": 1.0}]
    got = line(METER, READINGS, A, C, tariffs, 150)
    assert (got.prepaid, got.allowance) == (150, billing.allowance(150, A["date"], C["date"]))
    none = line(METER, READINGS, A, C, tariffs, None)
    assert (none.prepaid, none.allowance) == (None, None)


def test_unbilled_days():
    assert unbilled_days(METER, READINGS, date(2026, 9, 11)) == 10
    assert unbilled_days(METER, [], date(2026, 9, 11)) is None


def test_first_drop_is_the_first_fall_with_no_reset():
    fall = reading("2026-10-01", 90)
    late_fall = reading("2026-10-15", 10, late=True)
    rows = [A, fall, late_fall, reading("2026-11-01", 80), D]
    assert first_drop(rows, A, D) == (A, fall)
    assert units(rows, A, D) == 160
    assert first_drop(rows, rows[1], rows[3]) == (fall, rows[3])


def test_first_drop_skips_a_reset_and_a_steady_stretch():
    reset = reading("2026-10-01", 5, resets=True)
    assert first_drop([A, reset, C], A, C) is None
    assert first_drop(READINGS, A, D) is None


@pytest.mark.parametrize(
    ("day", "past"),
    [(date(2026, 9, 30), False), (date(2026, 10, 1), True), (date(2026, 10, 2), True)],
)
def test_past_hint_at_the_hint_or_longer(day, past):
    assert past_hint(date(2026, 8, 1), 2, day) is past


def test_a_first_tariff_starting_inside_a_stretch_is_no_change():
    """No price was in force at the stretch's start, so nothing changed; the tariff of the end
    date prices it."""
    first = [{"effective_date": "2026-10-15", "water_per_m3": 12.0, "electricity_per_kwh": 1.0}]
    got = line(METER, READINGS, A, C, first, None)
    assert (got.price, got.tariff_changed) == (12.0, False)


def test_a_new_tariff_with_the_same_price_is_no_change():
    same = [
        {"effective_date": "2026-01-01", "water_per_m3": 12.0, "electricity_per_kwh": 1.0},
        {"effective_date": "2026-10-15", "water_per_m3": 12.0, "electricity_per_kwh": 2.0},
    ]
    assert line(METER, READINGS, A, C, same, None).tariff_changed is False
