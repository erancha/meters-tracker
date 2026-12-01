"""An apartment a request names that matches none or several: a card asks which, holding the
request, and a tap or a typed name completes it."""

from engine_kit import Kit, edit, options, reading

from common import texts
from common.model import IntentResult


def _apartments(kit):
    for name, prop in (("קדמית", "לאונר 18"), ("עורף", "לאונר 18"), ("קדמית", "הגפן 7")):
        apartment = kit.apartment(name, prop)
        kit.meter(apartment, f"E-{name}-{prop}", "electricity", [reading("2026-09-01", 500)])


def _ask(kit, intent: IntentResult):
    kit.model.queue(intent)
    return kit.say("בקשה").snapshot.card


def _labels(card) -> list[str]:
    return [o["label"] for o in card["options"]]


def test_an_unknown_name_asks_which_apartment_among_all(env, ddb):
    kit = Kit()
    _apartments(kit)
    card = _ask(kit, IntentResult(intent="vacant", name="מרתף"))
    assert card["kind"] == "place"
    assert card["title"] == texts.which_place("מרתף")
    assert _labels(card) == ["הגפן 7 / קדמית", "לאונר 18 / עורף", "לאונר 18 / קדמית"]


def test_a_name_two_apartments_share_asks_between_them(env, ddb):
    kit = Kit()
    _apartments(kit)
    card = _ask(kit, IntentResult(intent="vacant", name="קדמית"))
    assert _labels(card) == ["הגפן 7 / קדמית", "לאונר 18 / קדמית"]


def test_a_tap_completes_the_held_request(env, ddb):
    kit = Kit()
    _apartments(kit)
    _ask(kit, IntentResult(intent="vacant", name="קדמית"))
    kit.choose("place_1")
    vacant = {(a["name"], a["vacant"]) for a in kit.store.apartments(kit.account)}
    assert ("קדמית", True) in vacant and ("קדמית", False) in vacant


def test_a_typed_name_completes_the_held_request(env, ddb):
    kit = Kit()
    _apartments(kit)
    _ask(kit, IntentResult(intent="vacant", name="מרתף"))
    kit.model.queue(edit(None, "לאונר 18 / עורף"))
    kit.say("עורף")
    assert [a["vacant"] for a in kit.store.apartments(kit.account) if a["name"] == "עורף"] == [True]
    assert kit.store.pending(kit.account) == []


def test_a_typed_name_that_matches_none_asks_again(env, ddb):
    kit = Kit()
    _apartments(kit)
    _ask(kit, IntentResult(intent="vacant", name="מרתף"))
    kit.model.queue(edit(None, "מחסן"))
    result = kit.say("מחסן")
    assert result.snapshot.card["kind"] == "place"
    assert not any(a["vacant"] for a in kit.store.apartments(kit.account))


def test_the_readings_list_offers_every_apartment(env, ddb):
    kit = Kit()
    _apartments(kit)
    card = _ask(kit, IntentResult(intent="list_readings", name="מרתף"))
    assert options(card)[-1] == "all"
    reply = kit.choose("all").replies[-1].text
    assert "לאונר 18 / עורף" in reply and "הגפן 7 / קדמית" in reply


def test_a_typed_button_name_without_its_property_completes_the_request(env, ddb):
    kit = Kit()
    _apartments(kit)
    _ask(kit, IntentResult(intent="vacant", name="מרתף"))
    kit.model.queue(IntentResult(intent="choose_option", name="עורף"))
    kit.say("עורף")
    assert [a["vacant"] for a in kit.store.apartments(kit.account) if a["name"] == "עורף"] == [True]


def test_the_request_retyped_with_a_name_completes_it(env, ddb):
    kit = Kit()
    _apartments(kit)
    _ask(kit, IntentResult(intent="vacant", name="מרתף"))
    kit.model.queue(IntentResult(intent="vacant", name="עורף"))
    kit.say("הדירה עורף ריקה")
    assert [a["vacant"] for a in kit.store.apartments(kit.account) if a["name"] == "עורף"] == [True]
    assert kit.store.pending(kit.account) == []


def test_the_readings_list_of_an_account_with_no_apartments_says_so(env, ddb):
    kit = Kit()
    kit.model.queue(IntentResult(intent="list_readings"))
    result = kit.say("הצג את כל הקריאות")
    assert result.snapshot.card is None
    assert result.replies[-1].text == texts.no_apartments()
