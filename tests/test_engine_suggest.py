"""What a saved reading leads to beyond its reply: the bill a meter unbilled past its apartment's
hint suggests, a reading dated into billed time, an apartment marked vacant, and the daily
greeting naming the meters unbilled too long, which offers a bill only when one of them has a
reading to bill."""

from datetime import date

from engine_kit import ACCOUNT, Kit, edit, options, reading, water

from common import texts
from common.model import IntentResult
from common.store import reading_key

# Kit's today is 29/10/2026 and the default hint is two months: a meter first read on 1/8 is
# unbilled past its hint, one first read on 1/9 is not.
PAST_HINT = "2026-08-01"
WITHIN_HINT = "2026-09-01"


def _key(day) -> str:
    return reading_key(day, f"{day}T08:00:00")


def _water(kit, first_day, vacant=False):
    apartment = kit.apartment()
    if vacant:
        kit.store.update_apartment(ACCOUNT, apartment["id"], vacant=True)
    kit.meter(apartment, "W-1250", "water", [reading(first_day, 1200)])
    return apartment


def _apartment(kit, apartment):
    return {a["id"]: a for a in kit.store.apartments(ACCOUNT)}[apartment["id"]]


def test_reading_past_hint_suggests_bill(env, ddb):
    kit = Kit()
    _water(kit, PAST_HINT)
    kit.send_photo(water(1250))
    card = kit.choose("confirm").snapshot.card
    assert card["kind"] == "suggest_bill"
    assert options(card) == ["bill", "later"]
    assert card["default"] == "bill"
    assert texts.suggest_bill("water", date(2026, 8, 1), "עורף")[0] == card["title"]
    assert [r["value"] for r in kit.readings("W-1250")] == [1200]


def test_suggest_bill_starts_bill_flow(env, ddb):
    kit = Kit()
    _water(kit, PAST_HINT)
    kit.send_photo(water(1250))
    kit.choose("confirm")
    result = kit.choose("bill")
    assert [r["value"] for r in kit.readings("W-1250")] == [1200, 1250]
    assert "צריכה מאז הקריאה הקודמת: 50" in result.replies[0].text
    card = result.snapshot.card
    assert card["kind"] == "bill"
    assert "1,250 (29/10/2026)" in "\n".join(card["lines"])


def test_a_yes_typed_on_the_suggestion_takes_its_highlighted_button(env, ddb):
    """The suggestion has no confirm button; "כן, תפיק חשבון" is its highlighted answer, bill."""
    kit = Kit()
    _water(kit, PAST_HINT)
    kit.send_photo(water(1250))
    kit.choose("confirm")
    kit.model.queue(IntentResult(intent="confirm"))
    result = kit.say("כן, תפיק חשבון")
    assert [r["value"] for r in kit.readings("W-1250")] == [1200, 1250]
    assert result.snapshot.card["kind"] == "bill"


def test_suggest_later_sets_declined(env, ddb):
    kit = Kit()
    apartment = _water(kit, PAST_HINT)
    kit.send_photo(water(1250))
    kit.choose("confirm")
    result = kit.choose("later")
    assert [r["value"] for r in kit.readings("W-1250")] == [1200, 1250]
    assert result.snapshot.card is None
    assert _apartment(kit, apartment)["bill_declined_on"] == "2026-10-29"


def test_reading_within_hint_saves_plainly(env, ddb):
    kit = Kit()
    _water(kit, WITHIN_HINT)
    kit.send_photo(water(1250))
    result = kit.choose("confirm")
    assert result.snapshot.card is None
    assert [r["value"] for r in kit.readings("W-1250")] == [1200, 1250]
    assert "צריכה מאז הקריאה הראשונה (01/09/2026): 50 קוב" in result.replies[0].text


def test_the_hint_is_measured_from_the_billing_start_not_the_previous_reading(env, ddb):
    kit = Kit()
    apartment = _water(kit, PAST_HINT)
    kit.store.put_reading(ACCOUNT, "W-1250", reading("2026-10-20", 1240))
    kit.send_photo(water(1250))
    assert kit.choose("confirm").snapshot.card["kind"] == "suggest_bill"
    assert _apartment(kit, apartment)["bill_declined_on"] is None


def _billed(kit):
    """A water meter read on 1/8 and 15/9 and billed between them, then read on 10/10."""
    apartment = kit.apartment()
    days = [(PAST_HINT, 1200), ("2026-09-15", 1300), ("2026-10-10", 1350)]
    kit.meter(apartment, "W-1250", "water", [reading(day, value) for day, value in days])
    bill = {
        "created": "2026-09-16T10:00:00",
        "meters": [
            {
                "serial": "W-1250",
                "type": "water",
                "start": _key(PAST_HINT),
                "end": _key("2026-09-15"),
                "units": 100,
                "price": None,
                "amount": None,
                "tariff_changed": False,
            }
        ],
        "total": None,
        "report_sent_at": None,
    }
    end = {"W-1250": _key("2026-09-15")}
    kit.store.save_bill(ACCOUNT, apartment["id"], bill, {"W-1250": None}, end)
    return apartment


def test_late_reading_on_a_day_with_a_reading_is_not_saved(env, ddb):
    """Dated on the bill's end day: the end reading already stands for that day, and no card may
    replace a bill's edge."""
    kit = Kit([edit("date", "2026-09-15")])
    _billed(kit)
    before = kit.readings("W-1250")
    kit.send_photo(water(1290))
    kit.say("15/9")
    result = kit.choose("confirm")
    end = {"date": "2026-09-15", "value": 1300}
    expected = texts.late_same_day("water", "W-1250", end, date(2026, 9, 15))
    assert [r.text for r in result.replies] == [expected]
    assert result.snapshot.card is None
    assert kit.readings("W-1250") == before
    assert kit.store.meter(ACCOUNT, "W-1250")["billed_to"] == _key("2026-09-15")


def test_reading_before_the_billing_start_names_the_bill_covering_it(env, ddb):
    kit = Kit([edit("date", "2026-08-20")])
    _billed(kit)
    kit.send_photo(water(1250))
    kit.say("20/8")
    result = kit.choose("confirm")
    assert result.replies[0].text == texts.late_reading(date(2026, 9, 15))
    late = [r for r in kit.readings("W-1250") if r["date"] == "2026-08-20"]
    assert [(r["value"], r.get("late")) for r in late] == [(1250, True)]
    assert kit.store.meter(ACCOUNT, "W-1250")["billed_to"] == _key("2026-09-15")


def test_vacant_silences_suggestion(env, ddb):
    kit = Kit()
    _water(kit, PAST_HINT, vacant=True)
    kit.send_photo(water(1250))
    assert kit.choose("confirm").snapshot.card is None
    assert [r["value"] for r in kit.readings("W-1250")] == [1200, 1250]


def test_reading_clears_vacant(env, ddb):
    kit = Kit()
    apartment = _water(kit, WITHIN_HINT, vacant=True)
    kit.send_photo(water(1250))
    kit.choose("confirm")
    assert _apartment(kit, apartment)["vacant"] is False


def test_vacant_intent_marks_the_apartment(env, ddb):
    kit = Kit([IntentResult(intent="vacant", name="עורף")])
    apartment = _water(kit, PAST_HINT)
    result = kit.say("הדירה עורף ריקה")
    assert [r.text for r in result.replies] == [texts.marked_vacant("עורף")]
    assert _apartment(kit, apartment)["vacant"] is True


def _greeting(kit):
    """The messages of the first load of a new day, after a message on the day before, past the
    question for the readings count that opens it and its reply."""
    kit.say("שלום")
    kit.today = date(2026, 10, 30)
    messages, _ = kit.engine.load(kit.user)
    question, opening, *rest = [m["text"] for m in messages]
    assert question == texts.opening_question(7)
    assert opening.split("\n")[0] == texts.opening_header(7, 0)
    return rest


def test_greeting_names_unbilled(env, ddb):
    kit = Kit([IntentResult(intent="unknown")])
    _water(kit, PAST_HINT)
    expected = texts.greeting([("עורף", "water", date(2026, 8, 1), False)], date(2026, 10, 30))
    assert "90 ימים" in expected
    assert _greeting(kit) == [expected]


def test_greeting_with_no_newer_reading_asks_for_photos_not_a_bill(env, ddb):
    kit = Kit([IntentResult(intent="unknown")])
    _water(kit, PAST_HINT)
    [greeting] = _greeting(kit)
    assert greeting.splitlines()[-1] == "אפשר לצלם את המונים, ואז להפיק חשבון."


def test_greeting_with_a_newer_reading_offers_a_bill(env, ddb):
    kit = Kit([IntentResult(intent="unknown")])
    apartment = kit.apartment()
    kit.meter(apartment, "W-1250", "water", [reading(PAST_HINT, 1200), reading("2026-10-20", 1250)])
    [greeting] = _greeting(kit)
    assert greeting.splitlines()[-1] == "אפשר לבקש חשבון, או לצלם את המונים."


def test_greeting_leaves_out_vacant_and_recent(env, ddb):
    kit = Kit([IntentResult(intent="unknown")])
    _water(kit, PAST_HINT, vacant=True)
    other = kit.apartment(name="קדמית", property_name="הגפן 9")
    kit.meter(other, "W-2000", "water", [reading(WITHIN_HINT, 10)])
    assert _greeting(kit) == []
