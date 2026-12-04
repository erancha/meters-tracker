"""Linking a new meter serial to a property and an apartment, a new apartment's hint, replacing a
meter of the same type, and two requests answering one link card."""

import pytest
from engine_kit import (
    ACCOUNT,
    USER,
    Kit,
    choice,
    edit,
    edits,
    electricity,
    options,
    reading,
    water,
)

from common import fields, texts
from common.engine import AlreadyHandled, Engine
from common.flows import card_text
from common.model import IntentResult


def test_property_answer_naming_the_apartment_skips_the_apartment_question(env, ddb):
    both = edits(("property", "לאונר 18"), ("apartment", "דירה קדמית"))
    kit = Kit([both])
    kit.send_photo(electricity())
    result = kit.say("לאונר 18, דירה קדמית")
    assert result.snapshot.card["kind"] == "hint"
    kit.choose("hint_2")
    kit.choose("top")
    [prop] = kit.store.properties(ACCOUNT)
    [apartment] = kit.store.apartments(ACCOUNT)
    assert (prop["name"], apartment["name"]) == ("לאונר 18", "דירה קדמית")


def test_asking_what_the_question_means_explains_it_and_repeats_it(env, ddb):
    kit = Kit([edit("property", "לאונר 18"), IntentResult(intent="explain")])
    kit.send_photo(electricity())
    kit.say("לאונר 18")
    result = kit.say("אני לא מבין מה זה מזהה דירה")
    assert result.replies[0].text == texts.EXPLANATIONS["apartment"]
    assert result.snapshot.card["kind"] == "apartment"
    assert "מהו מזהה הדירה?" in result.snapshot.card["lines"][-1]


def test_a_name_typed_on_the_hint_question_corrects_the_apartment(env, ddb):
    kit = Kit(
        [
            edit("property", "לאונר 18"),
            edit("apartment", "קדמיץ"),
            edit("apartment", "קדמית"),
        ]
    )
    kit.send_photo(electricity())
    kit.say("לאונר 18")
    kit.say("קדמיץ")
    result = kit.say("קדמית")
    assert result.snapshot.card["kind"] == "hint"
    assert "לאונר 18 / קדמית" in result.snapshot.card["title"]
    kit.choose("hint_2")
    kit.choose("top")
    [apartment] = kit.store.apartments(ACCOUNT)
    assert apartment["name"] == "קדמית"


def test_a_property_name_typed_on_the_summary_corrects_it_and_keeps_the_apartment(env, ddb):
    kit = Kit(
        [
            edit("property", "לאונר 81"),
            edit("apartment", "קדמית"),
            edit("property", "לאונר 18"),
        ]
    )
    kit.send_photo(electricity())
    kit.say("לאונר 81")
    kit.say("קדמית")
    kit.choose("hint_2")
    result = kit.say("לאונר 18")
    assert result.snapshot.card["kind"] == "link"
    assert "נכס חדש: לאונר 18" in result.snapshot.card["lines"]
    kit.choose("top")
    [prop] = kit.store.properties(ACCOUNT)
    [apartment] = kit.store.apartments(ACCOUNT)
    assert (prop["name"], apartment["name"]) == ("לאונר 18", "קדמית")


def test_new_serial_asks_property_then_apartment_then_hint(env, ddb):
    kit = Kit([edit("property", "הגפן 7"), edit("apartment", "עורף")])
    result = kit.send_photo(electricity())
    assert result.snapshot.card["kind"] == "property"
    # A question card is answered by typing; it offers no buttons.
    assert options(result.snapshot.card) == []
    result = kit.say("הגפן 7")
    assert result.snapshot.card["kind"] == "apartment"
    # The apartment question offers only the label written beside the meter as a new name.
    assert options(result.snapshot.card) == ["name_label"]
    result = kit.say("עורף")
    card = result.snapshot.card
    assert card["kind"] == "hint"
    assert "הגפן 7 / עורף" in card["title"]
    result = kit.choose("hint_2")
    assert result.snapshot.card["kind"] == "link"
    assert options(result.snapshot.card) == ["top", "bottom"]
    kit.choose("top")
    [prop] = kit.store.properties(ACCOUNT)
    [apartment] = kit.store.apartments(ACCOUNT)
    assert (prop["name"], apartment["name"], apartment["property_id"]) == (
        "הגפן 7",
        "עורף",
        prop["id"],
    )
    assert apartment["hint_months"] == 2
    meter = kit.store.meter(ACCOUNT, "E-392")
    assert (meter["apartment_id"], meter["type"], meter["display_choice"]) == (
        apartment["id"],
        "electricity",
        0,
    )


def test_link_asks_hint_months(env, ddb):
    kit = Kit([edit("property", "הגפן 7"), edit("apartment", "עורף")])
    kit.send_photo(water())
    kit.say("הגפן 7")
    card = kit.say("עורף").snapshot.card
    assert card["kind"] == "hint"
    assert "הגפן 7 / עורף" in card["title"]
    assert [(o["id"], o["label"]) for o in card["options"]] == [
        ("hint_1", "כל חודש"),
        ("hint_2", "כל חודשיים"),
        ("hint_3", "כל 3 חודשים"),
    ]
    assert card["default"] == f"hint_{kit.default_hint_months}"
    card = kit.choose("hint_3").snapshot.card
    assert card["kind"] == "link"
    assert texts.hint_line(3) in card["lines"]
    kit.choose("confirm")
    [apartment] = kit.store.apartments(ACCOUNT)
    assert apartment["hint_months"] == 3
    [saved] = kit.readings("W-1250")
    assert saved["date"] == "2026-10-29"


def _on_new_apartment_summary(kit):
    kit.send_photo(water())
    kit.say("הגפן 7")
    kit.say("עורף")
    return kit.choose("hint_2").snapshot.card


def test_a_new_apartment_shows_and_saves_the_default_prepaid(env, ddb):
    kit = Kit([edit("property", "הגפן 7"), edit("apartment", "עורף")])
    card = _on_new_apartment_summary(kit)
    defaults = {t: fields.prepaid_amount(v) for t, v in kit.prepaid_defaults.items()}
    assert texts.prepaid_line(defaults) in card["lines"]
    kit.choose("confirm")
    [apartment] = kit.store.apartments(ACCOUNT)
    saved = (apartment["prepaid_electricity"], apartment["prepaid_water"])
    assert saved == (defaults["electricity"], defaults["water"])


def test_prepaid_typed_on_the_link_card_is_saved(env, ddb):
    typed = [edit("prepaid_electricity", "250"), edit("prepaid_water", "0")]
    kit = Kit([edit("property", "הגפן 7"), edit("apartment", "עורף"), *typed])
    _on_new_apartment_summary(kit)
    kit.say("250 לחודש על חשמל")
    card = kit.say("בלי תשלום מראש למים").snapshot.card
    assert texts.prepaid_line({"electricity": 250, "water": None}) in card["lines"]
    kit.choose("confirm")
    [apartment] = kit.store.apartments(ACCOUNT)
    assert (apartment["prepaid_electricity"], apartment["prepaid_water"]) == (250, None)


def test_a_typed_number_answers_the_hint_question(env, ddb):
    kit = Kit([edit("property", "הגפן 7"), edit("apartment", "עורף"), edit(None, "5")])
    kit.send_photo(water())
    kit.say("הגפן 7")
    kit.say("עורף")
    assert kit.say("5").snapshot.card["kind"] == "link"
    kit.choose("confirm")
    [apartment] = kit.store.apartments(ACCOUNT)
    assert apartment["hint_months"] == 5


def test_second_meter_of_apartment_skips_hint_question(env, ddb):
    kit = Kit([edit("property", "הגפן 7"), edit("apartment", "עורף")])
    apartment = kit.apartment()
    kit.meter(
        apartment,
        "E-392",
        "electricity",
        [reading("2026-10-01", 392000)],
        display_choice=0,
    )
    kit.send_photo(water())
    kit.say("הגפן 7")
    result = kit.say("עורף")
    assert result.snapshot.card["kind"] == "link"
    assert options(result.snapshot.card) == ["confirm"]
    kit.choose("confirm")
    assert kit.store.meter(ACCOUNT, "W-1250")["apartment_id"] == apartment["id"]
    assert [r["date"] for r in kit.readings("W-1250")] == ["2026-10-29"]


def test_a_linked_meter_keeps_the_model_its_photo_names(env, ddb):
    kit = Kit([edit("property", "הגפן 7"), edit("apartment", "עורף")])
    apartment = kit.apartment()
    kit.meter(apartment, "E-392", "electricity", [reading("2026-10-01", 392000)], display_choice=0)
    kit.send_photo(water(meter_model="ARAD M20"))
    kit.say("הגפן 7")
    kit.say("עורף")
    kit.choose("confirm")
    assert kit.store.meter(ACCOUNT, "W-1250")["meter_model"] == "ARAD M20"


def test_same_type_meter_proposes_replacement_and_retires_old(env, ddb):
    kit = Kit([edit("property", "הגפן 7"), edit("apartment", "עורף")])
    apartment = kit.apartment()
    kit.meter(apartment, "W-0999", "water", [reading("2026-10-01", 900)])
    kit.send_photo(water())
    kit.say("הגפן 7")
    result = kit.say("עורף")
    card = result.snapshot.card
    assert card["kind"] == "replaced"
    assert "W-0999" in card_text(card)
    kit.choose("confirm")
    assert kit.store.meter(ACCOUNT, "W-0999")["retired_at"] == "2026-10-29"
    assert kit.store.meter(ACCOUNT, "W-1250")["retired_at"] is None


def test_link_saves_the_first_reading_on_the_photos_date(env, ddb):
    kit = Kit([edit("property", "הגפן 7"), edit("apartment", "עורף")])
    kit.send_photo(electricity())
    kit.say("הגפן 7")
    kit.say("עורף")
    assert kit.choose("hint_2").snapshot.card["kind"] == "link"
    result = kit.choose("bottom")
    [saved] = kit.readings("E-392")
    assert (saved["date"], saved["value"]) == ("2026-10-29", 392693)
    assert kit.store.meter(ACCOUNT, "E-392")["display_choice"] == 1
    assert texts.no_previous_reading() in result.replies[-1].text


def test_link_after_a_retake_saves_the_chain(env, ddb):
    kit = Kit(
        [
            edit("property", "הגפן 7"),
            edit("apartment", "עורף"),
            edit("hint_months", "2"),
        ]
    )
    kit.send_photo(water(None, serial=None, unreadable=True))
    kit.send_photo(electricity())
    kit.say("הגפן 7")
    kit.say("עורף")
    kit.say("כל חודשיים")
    kit.choose("bottom")
    [saved] = kit.readings("E-392")
    assert saved["failed_photos"] == kit.photo_keys()[:1]


class _QueueReadBefore:
    """A store whose pending queue reads as it stood before another request answered it, as
    when two requests carrying the same card read the queue before either claims the item."""

    def __init__(self, store, queue):
        self._store = store
        self._queue = queue

    def pending(self, user):
        return self._queue

    def __getattr__(self, name):
        return getattr(self._store, name)


def test_concurrent_confirms_of_one_link_card_create_one_property(env, ddb):
    kit = Kit([edit("property", "הגפן 7"), edit("apartment", "עורף")])
    kit.send_photo(water())
    kit.say("הגפן 7")
    kit.say("עורף")
    kit.choose("hint_2")
    card = kit.card()
    assert card["kind"] == "link"
    queue_before = kit.store.pending(USER.email)
    late = Engine(
        _QueueReadBefore(kit.store, queue_before),
        kit.model,
        kit.engine.files,
        kit.engine.mailer,
        kit.engine.config,
        kit.engine.lambda_timeout,
        kit.engine.model_name,
        clock=kit.engine.clock,
    )
    kit.choose_on(card, "confirm")
    with pytest.raises(AlreadyHandled):
        late.turn(USER, choice(card, "confirm"))
    assert len(kit.store.properties(ACCOUNT)) == 1
    assert len(kit.store.apartments(ACCOUNT)) == 1
    assert len(kit.readings("W-1250")) == 1


def test_second_photo_of_a_serial_linked_meanwhile_becomes_a_reading_card(env, ddb):
    kit = Kit(
        [
            edit("property", "הגפן 7"),
            edit("apartment", "עורף"),
        ]
    )
    kit.send_photo(water())
    kit.send_photo(water())
    kit.say("הגפן 7")
    kit.say("עורף")
    kit.choose("hint_2")
    assert kit.choose("confirm").snapshot.card["kind"] == "reading"
    kit.choose("confirm")
    assert kit.card()["kind"] == "duplicate"
    assert kit.store.meter(ACCOUNT, "W-1250")["retired_at"] is None
    assert len(kit.readings("W-1250")) == 1


def test_a_typed_serial_corrects_a_new_meter_and_records_the_misread(env, ddb):
    kit = Kit(
        [
            edit("property", "הגפן 7"),
            edit("apartment", "עורף"),
            edit("serial", "W-1258"),
        ]
    )
    kit.send_photo(water())
    kit.say("הגפן 7")
    kit.say("עורף")
    kit.choose("hint_2")
    result = kit.say("הספרה האחרונה במספר המונה היא 8")
    card = result.snapshot.card
    assert card["kind"] == "link" and "W-1258" in card["title"]
    kit.choose("confirm")
    assert kit.store.meter(ACCOUNT, "W-1250") is None
    [saved] = kit.readings("W-1258")
    assert saved["failed_photos"] == kit.photo_keys()


def test_a_typed_serial_of_a_known_meter_turns_the_photo_into_its_reading(env, ddb):
    kit = Kit([edit("property", "הגפן 7"), edit("serial", "W-7")])
    apartment = kit.apartment()
    kit.meter(apartment, "W-7", "water", [reading("2026-10-01", 1200)])
    kit.send_photo(water())
    kit.say("הגפן 7")
    result = kit.say("המספר הסידורי הוא W-7")
    assert result.snapshot.card["kind"] == "reading"
    assert "W-7" in result.snapshot.card["title"]


def test_a_typed_button_label_picks_the_display_number_and_saves_the_choice(env, ddb):
    typed_top = IntentResult(intent="choose_option", name="המספר העליון")
    kit = Kit([edit("property", "הגפן 7"), edit("apartment", "עורף"), typed_top])
    kit.send_photo(electricity(top=392691, bottom=392693))
    kit.say("הגפן 7")
    kit.say("עורף")
    result = kit.choose("hint_2")
    assert "עליון: 392,691 (מסומן)" in card_text(result.snapshot.card)
    assert "תחתון: 392,693 (מסומן)" not in card_text(result.snapshot.card)
    kit.say("העליון")
    assert "\nכפתורים: המספר העליון | המספר התחתון\n" in kit.model.classified[-1][1]
    assert kit.store.meter(ACCOUNT, "E-392")["display_choice"] == 0


def test_property_correction_on_apartment_question_keeps_asking_apartment(env, ddb):
    kit = Kit([edit("property", "הגפן 7"), edit("property", "לאונר 18")])
    kit.send_photo(electricity())
    kit.say("הגפן 7")
    result = kit.say("לאונר 18")
    card = result.snapshot.card
    assert card["kind"] == "apartment"
    assert "לאונר 18" in card_text(card)


def test_the_place_questions_offer_existing_names_as_buttons(env, ddb):
    kit = Kit()
    kit.apartment(name="קדמית", property_name="לאונר 18")
    card = kit.send_photo(water(serial="W-9")).snapshot.card
    assert [o["label"] for o in card["options"]] == ["לאונר 18"]
    card = kit.choose("name_0").snapshot.card
    assert card["kind"] == "apartment"
    assert [o["label"] for o in card["options"]] == ["קדמית"]
    assert kit.choose("name_0").snapshot.card["kind"] == "link"


def _two_apartments_one_with_a_water_meter(kit, retired_at=None):
    prop = kit.store.put_property(ACCOUNT, "לאונר 18")
    prepaid = {"electricity": None, "water": None}
    front = kit.store.put_apartment(ACCOUNT, prop["id"], "קדמית", 2, prepaid)
    kit.store.put_apartment(ACCOUNT, prop["id"], "אחורית", 2, prepaid)
    kit.meter(front, "W-1", "water", [reading("2026-10-01", 10)], retired_at=retired_at)
    kit.meter(front, "E-1", "electricity", [reading("2026-10-01", 10)])


def test_the_apartment_buttons_leave_out_apartments_with_a_live_meter_of_the_type(env, ddb):
    kit = Kit()
    _two_apartments_one_with_a_water_meter(kit)
    kit.send_photo(water(serial="X-777"))
    card = kit.choose("name_0").snapshot.card
    assert [o["label"] for o in card["options"]] == ["אחורית"]


def test_an_apartment_whose_meter_of_the_type_is_retired_is_offered(env, ddb):
    kit = Kit()
    _two_apartments_one_with_a_water_meter(kit, retired_at="2026-10-15")
    kit.send_photo(water(serial="X-777"))
    card = kit.choose("name_0").snapshot.card
    assert [o["label"] for o in card["options"]] == ["אחורית", "קדמית"]


def test_typing_an_apartment_left_off_the_buttons_replaces_its_meter(env, ddb):
    kit = Kit([edit("apartment", "קדמית")])
    _two_apartments_one_with_a_water_meter(kit)
    kit.send_photo(water(serial="X-777"))
    kit.choose("name_0")
    assert kit.say("קדמית").snapshot.card["kind"] == "replaced"
    [item] = kit.store.pending(USER.email)
    assert item["data"]["replaced_serial"] == "W-1"


def test_the_place_questions_offer_the_existing_names_in_alphabetical_order(env, ddb):
    kit = Kit()
    first = kit.store.put_property(ACCOUNT, "נחמיה")
    kit.store.put_property(ACCOUNT, "לאונר 18")
    prepaid = {"electricity": None, "water": None}
    for name in ("קדמי מרתף", "אחורי כניסה", "נחמיה", "אחורי מרפסת"):
        kit.store.put_apartment(ACCOUNT, first["id"], name, 2, prepaid)
    card = kit.send_photo(water(serial="W-9")).snapshot.card
    assert [o["label"] for o in card["options"]] == ["לאונר 18", "נחמיה"]
    card = kit.choose("name_1").snapshot.card
    assert [o["label"] for o in card["options"]] == [
        "אחורי כניסה",
        "אחורי מרפסת",
        "נחמיה",
        "קדמי מרתף",
    ]


def test_the_apartment_question_offers_the_label_written_beside_the_meter(env, ddb):
    kit = Kit([edit("property", "לאונר 18")])
    kit.apartment(name="קדמית", property_name="לאונר 18")
    kit.send_photo(water(serial="W-9", label="כניסה מזרח"))
    card = kit.say("לאונר 18").snapshot.card
    assert [o["label"] for o in card["options"]] == ["קדמית", "דירה חדשה: כניסה מזרח"]
    assert card["default"] == "name_label"
    assert kit.choose("name_label").snapshot.card["kind"] == "hint"
    kit.choose("hint_2")
    kit.choose("confirm")
    names = {a["name"] for a in kit.store.apartments(ACCOUNT)}
    assert names == {"קדמית", "כניסה מזרח"}


def test_the_label_button_names_a_new_apartment_even_close_to_an_existing_one(env, ddb):
    kit = Kit([edit("property", "לאונר 18")])
    kit.apartment(name="ראשונה מזרח", property_name="לאונר 18")
    kit.send_photo(water(serial="W-9", label="ראשונה מערב"))
    kit.say("לאונר 18")
    card = kit.choose("name_label").snapshot.card
    assert card["kind"] == "hint"
    assert "לאונר 18 / ראשונה מערב" in card["title"]


def test_naming_the_apartment_the_card_holds_changes_nothing_and_says_so(env, ddb):
    kit = Kit(
        [
            edit("property", "לאונר 18"),
            edit("apartment", "קדמית"),
            edit("apartment", "קדמית"),
        ]
    )
    kit.send_photo(water(serial="W-9"))
    kit.say("לאונר 18")
    asked = kit.say("קדמית").snapshot.card
    result = kit.say("קדמית")
    assert [r.text for r in result.replies if r.card is None] == [texts.nothing_changed()]
    assert result.snapshot.card["kind"] == "hint"
    assert result.snapshot.card["version"] == asked["version"]


def test_naming_the_apartment_on_the_summary_keeps_the_answered_hint(env, ddb):
    kit = Kit(
        [
            edit("property", "לאונר 18"),
            edit("apartment", "קדמית"),
            edit("apartment", "קדמית"),
        ]
    )
    kit.send_photo(water(serial="W-9"))
    kit.say("לאונר 18")
    kit.say("קדמית")
    assert kit.choose("hint_2").snapshot.card["kind"] == "link"
    result = kit.say("קדמית")
    assert result.replies[0].text == texts.nothing_changed()
    assert result.snapshot.card["kind"] == "link"


def test_a_label_naming_an_existing_apartment_adds_no_button(env, ddb):
    kit = Kit([edit("property", "לאונר 18")])
    kit.apartment(name="קדמית", property_name="לאונר 18")
    kit.send_photo(water(serial="W-9", label="קדמית"))
    card = kit.say("לאונר 18").snapshot.card
    assert options(card) == ["name_0"]


def test_a_typed_name_close_to_an_existing_one_asks_which_was_meant(env, ddb):
    kit = Kit([edit("property", "לאונר"), edit("apartment", "קדמת")])
    kit.apartment(name="קדמית", property_name="לאונר 18")
    kit.send_photo(water(serial="W-9"))
    card = kit.say("לאונר").snapshot.card
    assert card["kind"] == "property_near"
    assert [(o["id"], o["label"]) for o in card["options"]] == [
        ("near_match", "לאונר 18"),
        ("near_new", "נכס חדש: לאונר"),
    ]
    assert card["default"] == "near_match"
    assert kit.choose("near_match").snapshot.card["kind"] == "apartment"
    assert kit.say("קדמת").snapshot.card["kind"] == "apartment_near"
    card = kit.choose("near_new").snapshot.card
    assert card["kind"] == "hint"
    assert "לאונר 18 / קדמת" in card["title"]


def test_a_typed_name_close_to_nothing_is_new_at_once(env, ddb):
    kit = Kit([edit("property", "הגפן 7")])
    kit.apartment(name="קדמית", property_name="לאונר 18")
    kit.send_photo(water(serial="W-9"))
    assert kit.say("הגפן 7").snapshot.card["kind"] == "apartment"


def test_an_uncertain_value_of_a_new_meter_names_its_doubt_on_the_summary(env, ddb):
    kit = Kit([edits(("property", "לאונר 18"), ("apartment", "דירה קדמית"))])
    kit.send_photo(water(843, serial="2721058", uncertain=True))
    kit.say("לאונר 18, דירה קדמית")
    card = kit.choose("hint_2").snapshot.card
    assert card["kind"] == "link"
    assert texts.VALUE_DOUBT in card_text(card)
