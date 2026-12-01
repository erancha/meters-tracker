"""The correction matrix's billing checks, on hand-made states: a stretch between two consecutive
counted readings of a meter is reported when more than one bill line covers it, and a meter's
bills must chain, name its readings with their units, and end where its billed_to says."""

from test_correction_matrix import STATES, invariant_faults, unbilled_stretches


def _billed():
    """W and E billed from 05-01 to 06-30, W reset inside the bill, then both read on 07-20 and
    08-10."""
    return STATES["billed"].build(0)


def _water_line(state):
    [bill] = state.bills["a1"]
    return bill["meters"][0]


def test_a_billed_state_holds_every_invariant():
    assert invariant_faults(_billed()) == []


def test_a_stretch_two_bills_cover_is_reported():
    state = _billed()
    [bill] = state.bills["a1"]
    again = {**bill, "created": "2026-07-02T09:00:00.000000_0003", "meters": [_water_line(state)]}
    state.bills["a1"].append(again)
    assert unbilled_stretches(state) == [
        "W 2026-05-01->2026-05-20 billed 2x",
        "W 2026-05-20->2026-06-30 billed 2x",
    ]


def test_a_line_whose_units_its_stretch_does_not_have_is_reported():
    state = _billed()
    _water_line(state)["units"] = 29
    assert invariant_faults(state) == ["W: line 2026-05-01#2026-05-01T08:00:00 has 29, not 30"]


def test_a_line_with_negative_units_is_reported():
    """Without its reset, W runs back from 10 to 5 across the bill, which counts -5 units."""
    state = _billed()
    state.readings["W"][1]["resets"] = False
    state.readings["W"][2]["value"] = 5
    _water_line(state)["units"] = -5
    assert invariant_faults(state) == ["W: line 2026-05-01#2026-05-01T08:00:00 has -5 units"]


def test_a_billed_to_short_of_the_last_bill_is_reported():
    state = _billed()
    state.meters[0]["billed_to"] = None
    end = "2026-06-30#2026-06-30T08:00:00"
    assert invariant_faults(state) == [f"W: billed_to None, its last bill ends {end}"]
