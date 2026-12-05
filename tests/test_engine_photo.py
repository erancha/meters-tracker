"""A photo of a known meter: the reading card and its confirmation, duplicates, backdating,
lower readings, unreadable digits, typed corrections, the photo queue, the reading time
limit, and the photos a saved reading records as failed."""

import json
import logging
from datetime import timedelta

import pytest
from engine_kit import (
    ACCOUNT,
    MODEL_NUMBER,
    USER,
    Kit,
    candidate,
    edit,
    electricity,
    options,
    reading,
    water,
)

from common import dates, texts
from common.engine import AlreadyHandled, MessageFailed
from common.flows import READING, card_text, new_item
from common.model import IntentResult, MeterReadingResult, ModelRefused


def _electric_apartment(kit, display_choice):
    apartment = kit.apartment()
    kit.meter(
        apartment,
        "E-392",
        "electricity",
        [reading("2026-10-01", 392000)],
        display_choice=display_choice,
    )
    return apartment


def _water_apartment(kit, readings):
    apartment = kit.apartment()
    kit.meter(apartment, "W-1250", "water", readings)
    return apartment


def test_known_meter_shows_reading_card_with_saved_choice(env, ddb):
    kit = Kit()
    _electric_apartment(kit, display_choice=1)
    result = kit.send_photo(electricity())
    card = result.replies[-1].card
    assert card["kind"] == "reading"
    assert options(card) == ["confirm"]
    text = card_text(card)
    assert "392,693" in text and "392,691" not in text
    assert "עורף" in text
    assert result.snapshot.card == card


def test_confirm_saves_reading_and_replies_summary(env, ddb):
    kit = Kit()
    _electric_apartment(kit, display_choice=0)
    kit.send_photo(electricity())
    result = kit.choose("confirm")
    saved = kit.readings("E-392")[-1]
    assert (saved["value"], saved["date"], saved["recorded_by"]) == (392691, "2026-10-29", ACCOUNT)
    assert "עורף" in result.replies[-1].text
    assert "צריכה מאז הקריאה הקודמת: 691" in result.replies[-1].text
    assert result.snapshot.card is None
    assert kit.store.pending(USER.email) == []


def test_not_a_meter_leaves_no_pending(env, ddb):
    kit = Kit()
    not_a_meter = MeterReadingResult(
        meter_type="unknown",
        serials=[],
        candidates=[],
        handwritten_label=None,
        meter_model=None,
    )
    result = kit.send_photo(not_a_meter)
    assert [r.text for r in result.replies] == [texts.not_a_meter()]
    assert kit.store.pending(USER.email) == []
    assert result.snapshot.card is None


def test_duplicate_same_date_is_offered_not_saved(env, ddb):
    kit = Kit([IntentResult(intent="reject")])
    _electric_apartment(kit, display_choice=0)
    kit.store.put_reading(ACCOUNT, "E-392", reading("2026-10-29", 392691))
    kit.send_photo(electricity())
    result = kit.choose("confirm")
    card = result.snapshot.card
    assert card["kind"] == "duplicate"
    assert "392,691" in result.replies[-1].text
    assert options(card) == ["replace", "reject"]
    assert len(kit.readings("E-392")) == 2
    kit.say("לא")
    assert len(kit.readings("E-392")) == 2
    assert kit.store.pending(USER.email) == []


def _on_same_day(kit):
    _water_apartment(kit, [reading("2026-10-01", 1000), reading("2026-10-29", 1050)])
    kit.send_photo(water(1100))
    return kit.choose("confirm").snapshot.card


def test_the_same_day_card_replaces_on_its_button(env, ddb):
    kit = Kit()
    assert _on_same_day(kit)["kind"] == "duplicate"
    kit.choose("replace")
    assert [(r["date"], r["value"]) for r in kit.readings("W-1250")] == [
        ("2026-10-01", 1000),
        ("2026-10-29", 1100),
    ]


def test_the_same_day_card_cancels_on_its_button(env, ddb):
    kit = Kit()
    _on_same_day(kit)
    kit.choose("reject")
    assert [r["value"] for r in kit.readings("W-1250")] == [1000, 1050]
    assert kit.store.pending(USER.email) == []


def test_the_previous_reading_on_a_same_day_card_is_the_one_the_card_names(env, ddb):
    """The owner's message about "the previous" reading reaches the reading the card shows, so
    re-dating it frees the day and the new reading is saved beside it."""
    kit = Kit()
    card = _on_same_day(kit)
    existing = "reading|W-1250|2026-10-29#2026-10-29T08:00:00"
    assert card["about"] == existing
    kit.model.queue(edit("date", "2026-10-15", target=existing))
    kit.say("הקריאה הקודמת היתה מ-15/10")
    _, context = kit.model.classified[-1]
    assert f"{texts.ABOUT_TITLE}: {existing}" in context
    assert f"about={existing}" in context
    assert kit.choose("confirm").snapshot.card["kind"] == "reading"
    kit.choose("confirm")
    assert [(r["date"], r["value"]) for r in kit.readings("W-1250")] == [
        ("2026-10-01", 1000),
        ("2026-10-15", 1050),
        ("2026-10-29", 1100),
    ]


def test_a_photo_dated_the_day_it_was_sent_says_so(env, ddb):
    kit = Kit([edit("date", "2026-10-10")])
    _water_apartment(kit, [reading("2026-10-01", 1000)])
    kit.send_photo(water(1100))
    sent_day = texts.SENT_DAY_LINES[0].format("29/10/2026")
    assert kit.card()["lines"][-2:] == [sent_day, texts.SENT_DAY_LINES[1]]
    kit.say("צולם ב-10/10")
    assert kit.card()["lines"][-1] == texts.DATE_LINE.format("10/10/2026")


def test_a_photo_is_dated_the_day_it_was_taken_and_says_so(env, ddb):
    kit = Kit()
    _water_apartment(kit, [reading("2026-10-01", 1000)])
    kit.send_photo(water(1100), taken_on="2026-10-27")
    assert kit.card()["lines"][-1] == texts.TAKEN_DAY_LINE.format("27/10/2026")
    kit.choose("confirm")
    assert kit.readings("W-1250")[-1]["date"] == "2026-10-27"


def test_a_taken_date_after_the_day_it_was_sent_keeps_the_day_it_was_sent(env, ddb):
    kit = Kit()
    _water_apartment(kit, [reading("2026-10-01", 1000)])
    kit.send_photo(water(1100), taken_on="2026-10-30")
    sent_day = texts.SENT_DAY_LINES[0].format("29/10/2026")
    assert kit.card()["lines"][-2:] == [sent_day, texts.SENT_DAY_LINES[1]]


def test_backdated_reading_inserts_by_date(env, ddb):
    kit = Kit()
    _water_apartment(kit, [reading("2026-10-01", 1000), reading("2026-10-20", 1100)])
    kit.send_photo(water(1050), taken_on="2026-10-10")
    assert "10/10/2026" in "\n".join(kit.card()["lines"])
    kit.choose("confirm")
    assert [(r["date"], r["value"]) for r in kit.readings("W-1250")] == [
        ("2026-10-01", 1000),
        ("2026-10-10", 1050),
        ("2026-10-20", 1100),
    ]


def test_retired_serial_is_refused(env, ddb):
    kit = Kit()
    apartment = kit.apartment()
    kit.meter(
        apartment,
        "W-0999",
        "water",
        [reading("2026-09-01", 900)],
        retired_at="2026-10-01",
    )
    kit.meter(apartment, "W-1250", "water", [reading("2026-10-01", 1000)])
    result = kit.send_photo(water(950, serial="W-0999"))
    assert [r.text for r in result.replies] == [texts.retired_meter("W-0999", "W-1250")]
    assert kit.store.pending(USER.email) == []
    assert len(kit.readings("W-0999")) == 1


def test_lower_reading_asks_misread_or_replaced(env, ddb):
    kit = Kit()
    _water_apartment(kit, [reading("2026-10-01", 1300)])
    kit.send_photo(water(1250))
    result = kit.choose("confirm")
    assert result.snapshot.card["kind"] == "lower_reading"
    assert options(result.snapshot.card) == ["misread", "replaced", "reset"]
    assert result.snapshot.card["default"] == "misread"
    assert len(kit.readings("W-1250")) == 1
    kit.choose("reset")
    saved = kit.readings("W-1250")[-1]
    assert (saved["value"], saved["resets"]) == (1250, True)


def test_misread_keeps_display_choice_unsaved(env, ddb):
    kit = Kit()
    apartment = kit.apartment()
    kit.meter(apartment, "E-392", "electricity", [reading("2026-10-01", 392700)])
    kit.send_photo(electricity())
    kit.choose("top")
    result = kit.choose("misread")
    assert result.snapshot.card["kind"] == "unreadable"
    assert kit.store.meter(ACCOUNT, "E-392")["display_choice"] is None


def test_model_failure_leaves_no_pending(env, ddb):
    kit = Kit()

    def refuse(image, media_type):
        raise ModelRefused("refused")

    kit.model.read_meter = refuse
    with pytest.raises(MessageFailed):
        kit.send_photo(water())
    assert kit.store.pending(USER.email) == []


def test_retake_replaces_the_unreadable_card(env, ddb):
    kit = Kit()
    _water_apartment(kit, [reading("2026-10-01", 1000)])
    kit.send_photo(water(None, unreadable=True))
    result = kit.send_photo(water(1250))
    assert result.snapshot.card["kind"] == "reading"
    assert len(result.snapshot.queued) == 0
    assert len(kit.store.pending(USER.email)) == 1


def test_two_photos_show_oldest_first_and_confirm_pulls_next(env, ddb):
    kit = Kit()
    apartment = _electric_apartment(kit, display_choice=0)
    kit.meter(apartment, "W-1250", "water", [reading("2026-10-01", 1000)])
    first = kit.send_photo(electricity())
    second = kit.send_photo(water())
    assert second.snapshot.card == first.snapshot.card
    assert second.snapshot.queued == [second.replies[-1].card["pending"]]
    assert [r.card["pending"] for r in second.replies if r.card] == second.snapshot.queued
    result = kit.choose("confirm")
    assert result.snapshot.card == second.replies[-1].card
    assert len(result.snapshot.queued) == 0


def test_confirm_shows_the_next_card_again_at_the_end_of_the_chat(env, ddb):
    kit = Kit()
    apartment = _electric_apartment(kit, display_choice=0)
    kit.meter(apartment, "W-1250", "water", [reading("2026-10-01", 1000)])
    kit.send_photo(electricity())
    second = kit.send_photo(water()).replies[-1].card
    result = kit.choose("confirm")
    assert result.replies[-1].card == second
    [latest] = kit.store.messages(USER.email, kit.today.isoformat())[-1:]
    assert latest["card"] == second


def test_a_photo_card_names_its_photo(env, ddb):
    kit = Kit()
    _electric_apartment(kit, display_choice=0)
    result = kit.send_photo(electricity())
    assert result.snapshot.card["photo"] == result.image_key


def test_a_photo_sent_before_an_unreadable_card_showed_is_no_retake_of_it(env, ddb):
    kit = Kit()
    _water_apartment(kit, [reading("2026-10-01", 1000)])
    first = kit.send_photo(water(None, unreadable=True)).snapshot.card
    # Several photos in flight together: the next one was sent before this card was shown.
    [item] = kit.store.pending(USER.email)
    item["data"]["unreadable_at"] = "2999-01-01T00:00:00.000000_0000"
    kit.store.put_pending(USER.email, item)
    kit.send_photo(water(None, unreadable=True))
    assert first["pending"] in {i["seq"] for i in kit.store.pending(USER.email)}
    assert len(kit.store.pending(USER.email)) == 2


def test_an_older_photo_read_during_a_turn_is_not_shown_again(env, ddb):
    kit = Kit()
    apartment = _electric_apartment(kit, display_choice=0)
    kit.meter(apartment, "W-1250", "water", [reading("2026-10-01", 1000)])
    shown = kit.send_photo(electricity()).snapshot.card
    [item] = kit.store.pending(USER.email)
    read = kit.model.read_meter

    def older_photo_finishes(image, media_type):
        # A photo sent before the shown one finishes its read while this turn runs.
        older = {**item, "seq": "2000-01-01T00:00:00.000000_0000", "data": dict(item["data"])}
        kit.store.put_pending(USER.email, older)
        return read(image, media_type)

    kit.model.read_meter = older_photo_finishes
    result = kit.send_photo(water())
    assert result.snapshot.card["pending"] != shown["pending"]
    assert [r.card["kind"] for r in result.replies if r.card] == ["reading"]
    assert result.replies[-1].card["pending"] not in (
        shown["pending"],
        result.snapshot.card["pending"],
    )


def test_unreadable_digit_asks_for_retake_or_value(env, ddb):
    kit = Kit([edit("value", "1251")])
    _water_apartment(kit, [reading("2026-10-01", 1000)])
    result = kit.send_photo(water(None, unreadable=True))
    assert result.snapshot.card["kind"] == "unreadable"
    assert options(result.snapshot.card) == []
    result = kit.say("1251")
    assert result.snapshot.card["kind"] == "reading"
    kit.choose("confirm")
    assert kit.readings("W-1250")[-1]["value"] == 1251


def test_second_confirm_of_a_reading_card_does_not_answer_the_duplicate_card(env, ddb):
    kit = Kit()
    _electric_apartment(kit, display_choice=0)
    kit.store.put_reading(ACCOUNT, "E-392", reading("2026-10-29", 392000))
    kit.send_photo(electricity())
    reading_card = kit.card()
    kit.choose_on(reading_card, "confirm")
    duplicate_card = kit.card()
    assert duplicate_card["kind"] == "duplicate"
    assert duplicate_card["version"] != reading_card["version"]
    with pytest.raises(AlreadyHandled):
        kit.choose_on(reading_card, "confirm")
    assert [(r["date"], r["value"], r["image_key"]) for r in kit.readings("E-392")] == [
        ("2026-10-01", 392000, "k"),
        ("2026-10-29", 392000, "k"),
    ]
    assert kit.card() == duplicate_card


def test_option_not_on_the_current_card_is_already_handled(env, ddb):
    kit = Kit()
    _electric_apartment(kit, display_choice=0)
    kit.send_photo(electricity())
    card = kit.card()
    with pytest.raises(AlreadyHandled):
        kit.choose_on(card, "reset")
    assert kit.card() == card
    assert len(kit.readings("E-392")) == 1


def _photo_being_read(kit, seconds_ago):
    started = dates.now() - timedelta(seconds=seconds_ago)
    seq = "2026-10-29T08:00:00.000000_aaaa"
    kit.store.append_message(USER.email, {"at": seq, "role": "user", "text": None})
    data = {
        "image_key": "owner@x.com/images/a.jpg",
        "message_at": seq,
        "read_started": started.isoformat(),
        "failed_photos": [],
    }
    kit.store.put_pending(USER.email, new_item(seq, "meter_photo", READING, None, data))


def test_photo_still_within_the_lambda_timeout_stays_in_the_queue(env, ddb):
    kit = Kit()
    _photo_being_read(kit, seconds_ago=kit.engine.lambda_timeout.total_seconds() - 5)
    snapshot = kit.engine.snapshot(USER)
    assert (snapshot.card, len(snapshot.queued)) == (None, 1)


def test_photo_read_past_the_lambda_timeout_asks_for_a_retake(env, ddb):
    kit = Kit()
    _photo_being_read(kit, seconds_ago=kit.engine.lambda_timeout.total_seconds() + 1)
    card = kit.card()
    assert (card["kind"], options(card)) == ("unreadable", [])
    assert card["title"] == texts.unreadable([texts.UNREADABLE_PHOTO])[0]
    _electric_apartment(kit, display_choice=0)
    kit.send_photo(electricity())
    assert kit.card()["kind"] == "reading"
    assert len(kit.store.pending(USER.email)) == 1


def test_typed_correction_on_a_reading_card_replaces_the_value(env, ddb):
    kit = Kit([edit("value", "392650")])
    _electric_apartment(kit, display_choice=0)
    kit.send_photo(electricity())
    result = kit.say("הקריאה היא 392650")
    card = result.snapshot.card
    assert (card["kind"], options(card)) == ("reading", ["confirm"])
    assert "392,650" in card_text(card)
    kit.choose("confirm")
    assert kit.readings("E-392")[-1]["value"] == 392650


def test_retake_after_unreadable_is_recorded_on_the_saved_reading(env, ddb):
    kit = Kit()
    _water_apartment(kit, [reading("2026-10-01", 1000)])
    kit.send_photo(water(None, unreadable=True))
    kit.send_photo(water(1250))
    kit.choose("confirm")
    saved = kit.readings("W-1250")[-1]
    assert saved["failed_photos"] == kit.photo_keys()[:1]
    assert saved["model"] == "anthropic:claude-opus-5-5"


def test_two_failures_then_success_keep_both_keys_in_order(env, ddb):
    kit = Kit()
    _water_apartment(kit, [reading("2026-10-01", 1000)])
    kit.send_photo(water(None, unreadable=True))
    kit.send_photo(water(None, unreadable=True))
    kit.send_photo(water(1250))
    kit.choose("confirm")
    assert kit.readings("W-1250")[-1]["failed_photos"] == kit.photo_keys()[:2]


def test_a_crash_while_absorbing_a_card_keeps_its_photo_on_the_new_item(env, ddb, monkeypatch):
    kit = Kit()
    _water_apartment(kit, [reading("2026-10-01", 1000)])
    kit.send_photo(water(None, unreadable=True))
    [first] = kit.store.pending(USER.email)

    def crash(user, seq):
        raise RuntimeError("crash")

    monkeypatch.setattr(kit.store, "delete_pending", crash)
    with pytest.raises(MessageFailed):
        kit.send_photo(water(1250))
    [newer] = [i for i in kit.store.pending(USER.email) if i["seq"] != first["seq"]]
    assert newer["data"]["failed_photos"] == [first["data"]["image_key"]]


def test_reading_confirmed_as_proposed_carries_no_record(env, ddb):
    kit = Kit()
    _water_apartment(kit, [reading("2026-10-01", 1000)])
    kit.send_photo(water(1250))
    kit.choose("confirm")
    saved = kit.readings("W-1250")[-1]
    assert "failed_photos" not in saved and "model" not in saved


def test_typed_value_marks_the_saved_photo_as_failed(env, ddb):
    kit = Kit([edit("value", "1260")])
    _water_apartment(kit, [reading("2026-10-01", 1000)])
    kit.send_photo(water(1250))
    kit.say("הקריאה היא 1260")
    kit.choose("confirm")
    saved = kit.readings("W-1250")[-1]
    assert saved["failed_photos"] == [saved["image_key"]]
    assert saved["model"] == "anthropic:claude-opus-5-5"


def test_choosing_the_other_display_number_is_not_a_failure(env, ddb):
    kit = Kit()
    _electric_apartment(kit, display_choice=None)
    kit.send_photo(electricity())
    kit.choose("bottom")
    assert "failed_photos" not in kit.readings("E-392")[-1]


def test_unreadable_card_of_another_serial_stays_out_of_the_chain(env, ddb):
    kit = Kit()
    apartment = _water_apartment(kit, [reading("2026-10-01", 1000)])
    kit.meter(apartment, "W-2", "water", [reading("2026-10-01", 500)])
    kit.send_photo(water(None, serial="W-2", unreadable=True))
    result = kit.send_photo(water(1250))
    kit.choose_on(result.replies[-1].card, "confirm")
    assert "failed_photos" not in kit.readings("W-1250")[-1]
    assert len(kit.store.pending(USER.email)) == 1


def test_duplicate_replace_saves_the_chain(env, ddb):
    kit = Kit()
    _water_apartment(kit, [reading("2026-10-29", 1200)])
    kit.send_photo(water(None, unreadable=True))
    kit.send_photo(water(1250))
    kit.choose("confirm")
    kit.choose("replace")
    replaced = kit.readings("W-1250")[-1]
    assert replaced["value"] == 1250
    assert replaced["failed_photos"] == kit.photo_keys()[:1]


def test_clean_duplicate_replace_clears_the_replaced_record(env, ddb):
    kit = Kit()
    _water_apartment(kit, [reading("2026-10-01", 1000)])
    kit.send_photo(water(None, unreadable=True))
    kit.send_photo(water(1250))
    kit.choose("confirm")
    assert "failed_photos" in kit.readings("W-1250")[-1]
    kit.send_photo(water(1251))
    kit.choose("confirm")
    kit.choose("replace")
    replaced = kit.readings("W-1250")[-1]
    assert replaced["value"] == 1251
    assert "failed_photos" not in replaced and "model" not in replaced


def test_choice_message_names_the_card_it_answered(env, ddb):
    kit = Kit([IntentResult(intent="unknown")])
    _electric_apartment(kit, display_choice=0)
    kit.send_photo(electricity())
    card = kit.card()
    kit.choose("confirm")
    kit.say("שלום")
    user_messages = [m for m in kit.engine.load(USER)[0] if m["role"] == "user"]
    assert [m["choice"] for m in user_messages] == [
        None,
        {"pending": card["pending"], "version": card["version"]},
        None,
    ]


def test_typed_serial_on_unreadable_card_moves_the_photo_to_that_serial(env, ddb):
    kit = Kit([edit("serial", "2721058")])
    unreadable_serial = MeterReadingResult(
        meter_type="electricity",
        serials=[],
        candidates=[candidate(392691, "top", "kWh")],
        handwritten_label=None,
        meter_model=None,
    )
    result = kit.send_photo(unreadable_serial)
    assert result.snapshot.card["kind"] == "unreadable"
    card = kit.say("המספר הסידורי הוא 2721058").snapshot.card
    assert card["kind"] == "property"
    assert "2721058" in card_text(card)


def test_a_retired_meter_with_no_live_meter_of_its_type_is_refused_naming_none(env, ddb):
    kit = Kit()
    apartment = kit.apartment()
    rows = [reading("2026-09-01", 1000)]
    kit.meter(apartment, "W-1", "water", rows, retired_at="2026-09-10")
    result = kit.send_photo(water(1300, serial="W-1"))
    assert [r.text for r in result.replies] == [texts.retired_meter_alone("W-1")]
    assert result.snapshot.card is None
    assert len(kit.readings("W-1")) == 1


def _labelled_apartment(kit, label):
    apartment = kit.apartment()
    kit.meter(
        apartment,
        label,
        "electricity",
        [reading("2026-10-01", 392000)],
        display_choice=0,
    )


def test_an_electricity_photo_is_identified_by_its_handwritten_label(env, ddb):
    kit = Kit()
    _labelled_apartment(kit, "כניסה_מזרח")
    result = kit.send_photo(electricity(label="כניסה מזרח"))
    assert result.snapshot.card["kind"] == "reading"
    [item] = kit.store.pending(USER.email)
    assert (item["data"]["serial"], item["data"]["handwritten_label"]) == (
        "כניסה_מזרח",
        "כניסה מזרח",
    )
    kit.choose("confirm")
    assert [r["value"] for r in kit.readings("כניסה_מזרח")] == [392000, 392691]


def test_an_electricity_photo_with_no_label_asks_for_the_label(env, ddb):
    kit = Kit()
    result = kit.send_photo(electricity(label=None))
    card = result.snapshot.card
    assert card["kind"] == "unreadable"
    assert texts.UNREADABLE_LABEL in card["title"]
    assert "אפשר לכתוב את השם" in card["lines"][-1]
    [item] = kit.store.pending(USER.email)
    assert (item["data"]["serial"], item["data"]["unreadable"]) == (
        None,
        [texts.UNREADABLE_LABEL],
    )


def test_a_water_photo_with_no_serial_asks_for_the_serial(env, ddb):
    kit = Kit()
    result = kit.send_photo(water(serial=None))
    assert result.snapshot.card["kind"] == "unreadable"
    [item] = kit.store.pending(USER.email)
    assert item["data"]["unreadable"] == [texts.UNREADABLE_SERIAL]


def test_an_electricity_label_one_character_off_a_live_meter_is_a_new_meter(env, ddb):
    kit = Kit()
    _labelled_apartment(kit, "דירה_2")
    result = kit.send_photo(electricity(label="דירה 3"))
    assert result.snapshot.card["kind"] == "property"
    [item] = kit.store.pending(USER.email)
    assert item["data"]["serial"] == "דירה_3"


def test_the_read_log_line_carries_the_handwritten_label(env, ddb, caplog):
    kit = Kit()
    with caplog.at_level(logging.INFO, logger="common.flows.meter_photo"):
        kit.send_photo(electricity(label="כניסה מזרח"))
    [line] = [json.loads(r.message) for r in caplog.records if '"meter_read"' in r.message]
    assert line["serials"] == [{"serial": MODEL_NUMBER, "uncertain": False}]
    assert (line["serial"], line["handwritten_label"]) == ("כניסה_מזרח", "כניסה מזרח")


def _near_question(kit, serial="W-1256", serial_uncertain=False):
    """Sends a photo whose serial is one digit off the seeded W-1250 and returns its card."""
    _water_apartment(kit, [reading("2026-10-01", 1000)])
    return kit.send_photo(
        water(1250, serial=serial, serial_uncertain=serial_uncertain)
    ).snapshot.card


def test_a_serial_one_digit_off_a_live_meter_asks_whether_it_is_that_meter(env, ddb):
    kit = Kit()
    card = _near_question(kit)
    assert card["kind"] == "near_serial"
    assert options(card) == ["near_match", "near_new"]
    title, lines = texts.near_serial("water", "W-1256", "W-1250")
    assert card_text(card).startswith("\n".join([title, *lines]))
    [item] = kit.store.pending(USER.email)
    assert item["data"]["serial"] == "W-1256"
    assert [r["value"] for r in kit.readings("W-1250")] == [1000]


def test_choosing_the_known_meter_reads_the_photo_as_that_meter_and_records_the_misread(env, ddb):
    kit = Kit()
    _near_question(kit)
    assert kit.choose("near_match").snapshot.card["kind"] == "reading"
    kit.choose("confirm")
    saved = kit.readings("W-1250")[-1]
    assert saved["value"] == 1250
    assert saved["failed_photos"] == [saved["image_key"]]


def test_choosing_a_new_meter_keeps_the_serial_read_and_links_it(env, ddb):
    kit = Kit()
    _near_question(kit)
    assert kit.choose("near_new").snapshot.card["kind"] == "property"
    [item] = kit.store.pending(USER.email)
    assert item["data"]["serial"] == "W-1256"


def test_choosing_the_known_meter_drops_the_serial_doubt(env, ddb):
    kit = Kit()
    _near_question(kit, serial_uncertain=True)
    kit.choose("near_match")
    [item] = kit.store.pending(USER.email)
    assert (item["data"]["serial"], item["data"]["serial_uncertain"]) == ("W-1250", False)


@pytest.mark.parametrize("serial", ["W-1266", "W-12560", "W-125"])
def test_a_serial_further_off_is_a_new_meter(env, ddb, serial):
    kit = Kit()
    _water_apartment(kit, [reading("2026-10-01", 1000)])
    result = kit.send_photo(water(1250, serial=serial))
    assert result.replies[-1].card["kind"] == "property"
    [item] = kit.store.pending(USER.email)
    assert item["data"]["serial"] == serial


def test_a_serial_one_digit_off_two_live_meters_is_a_new_meter(env, ddb):
    kit = Kit()
    _water_apartment(kit, [reading("2026-10-01", 1000)])
    other = kit.apartment(name="אחורית")
    kit.meter(other, "W-1251", "water", [reading("2026-10-01", 500)])
    kit.send_photo(water(1250, serial="W-1259"))
    [item] = kit.store.pending(USER.email)
    assert item["data"]["serial"] == "W-1259"


def test_a_serial_one_digit_off_a_retired_meter_is_not_matched(env, ddb):
    kit = Kit()
    apartment = kit.apartment()
    kit.meter(apartment, "W-0999", "water", [reading("2026-09-01", 900)], retired_at="2026-10-01")
    kit.meter(apartment, "W-1250", "water", [reading("2026-10-01", 1000)])
    kit.send_photo(water(1250, serial="W-0998"))
    [item] = kit.store.pending(USER.email)
    assert item["data"]["serial"] == "W-0998"


def test_a_serial_one_digit_off_a_meter_of_another_type_is_not_matched(env, ddb):
    kit = Kit()
    _electric_apartment(kit, display_choice=0)
    kit.send_photo(water(1250, serial="E-393"))
    [item] = kit.store.pending(USER.email)
    assert item["data"]["serial"] == "E-393"


@pytest.mark.parametrize("uncertain", [True, False])
def test_an_uncertain_serial_of_a_new_meter_says_so_on_the_first_question(env, ddb, uncertain):
    kit = Kit()
    card = kit.send_photo(water(1250, serial="2721056", serial_uncertain=uncertain)).snapshot.card
    assert card["kind"] == "property"
    assert (texts.serial_doubt("2721056") in card_text(card)) is uncertain


@pytest.mark.parametrize(
    ("serial", "photo_model", "meter_model", "doubted"),
    [
        # The case it is for: the model's meters have 7-digit serials, the photo's has 8.
        ("27720792", "ARAD M20", "ARAD M20", True),
        # The model is compared as printed, ignoring case, spaces and punctuation.
        ("27720792", "Arad M-20", "ARAD M20", True),
        ("2721056", "ARAD M20", "ARAD M20", False),
        # Another model's lengths say nothing about this one's.
        ("27720792", "SENSUS 620", "ARAD M20", False),
        # With no model on either side there is nothing to compare.
        ("27720792", None, "ARAD M20", False),
        ("27720792", "ARAD M20", None, False),
    ],
)
def test_a_new_serial_of_a_length_no_meter_of_its_model_has_is_doubted(
    env, ddb, serial, photo_model, meter_model, doubted
):
    kit = Kit()
    kit.meter(kit.apartment(), "2720792", "water", [], meter_model=meter_model)
    photo = water(1250, serial=serial, meter_model=photo_model)
    card = kit.send_photo(photo).snapshot.card
    assert card["kind"] == "property"
    assert (texts.serial_doubt(serial) in card_text(card)) is doubted


# A photo of an ARAD M20 whose model lists both the number on its dial and the one on its ring.
DIAL_AND_RING = [("2720792", False), ("17-20065890", True)]


def test_of_the_numbers_listed_the_one_of_a_known_meter_is_its_serial(env, ddb):
    kit = Kit()
    kit.meter(kit.apartment(), "2720792", "water", [reading("2026-10-01", 700)])
    card = kit.send_photo(water(725, serials=DIAL_AND_RING)).snapshot.card
    assert card["kind"] == "reading"
    assert "2720792" in card["title"]


def test_of_the_numbers_listed_the_one_of_its_models_length_is_its_serial(env, ddb):
    kit = Kit()
    kit.meter(kit.apartment(), "2720842", "water", [], meter_model="ARAD M20")
    card = kit.send_photo(water(725, serials=DIAL_AND_RING, meter_model="ARAD M20")).snapshot.card
    assert card["kind"] == "property"
    [item] = kit.store.pending(USER.email)
    assert (item["data"]["serial"], item["data"]["serial_uncertain"]) == ("2720792", False)


def test_numbers_listed_that_nothing_tells_apart_ask_which_is_the_serial(env, ddb):
    kit = Kit()
    card = kit.send_photo(water(725, serials=DIAL_AND_RING, meter_model="ARAD M20")).snapshot.card
    assert card["kind"] == "serial_choice"
    assert [o["label"] for o in card["options"]] == ["2720792", "17-20065890"]
    title, _ = texts.serial_choice()
    assert card["title"] == title
    assert kit.choose("serial_1").snapshot.card["kind"] == "property"
    [item] = kit.store.pending(USER.email)
    assert (item["data"]["serial"], item["data"]["serial_uncertain"]) == ("17-20065890", True)


@pytest.mark.parametrize(
    ("listed", "buttons"),
    [
        # Certain numbers first, whatever the model's order.
        ([("17-20065890", True), ("2720792", False)], ["2720792", "17-20065890"]),
        # Among numbers of equal certainty, the model's order: nearest the counter first.
        ([("2720792", False), ("17-20065890", False)], ["2720792", "17-20065890"]),
        ([("17-20065890", False), ("2720792", False)], ["17-20065890", "2720792"]),
    ],
)
def test_the_serial_question_offers_the_likeliest_number_first_as_its_default(
    env, ddb, listed, buttons
):
    card = Kit().send_photo(water(725, serials=listed)).snapshot.card
    assert [o["label"] for o in card["options"]] == buttons
    assert card["default"] == "serial_0"


def test_linking_a_meter_settles_the_waiting_serial_questions_its_length_decides(env, ddb):
    kit = Kit([edit("property", "הגפן 7"), edit("apartment", "עורף")])
    kit.send_photo(water(725, serials=DIAL_AND_RING, meter_model="ARAD M20"))
    other = [("2720756", False), ("17-20065889", True)]
    kit.send_photo(water(785, serials=other, meter_model="ARAD M20"))
    kit.choose("serial_0")
    kit.say("הגפן 7")
    kit.say("עורף")
    kit.choose("hint_2")
    kit.choose("confirm")
    [item] = kit.store.pending(USER.email)
    assert (item["step"], item["data"]["serial"]) == ("property", "2720756")


def test_a_typed_serial_answers_which_is_the_serial(env, ddb):
    kit = Kit([edit("serial", "2720792")])
    kit.send_photo(water(725, serials=DIAL_AND_RING))
    assert kit.say("2720792").snapshot.card["kind"] == "property"
    [item] = kit.store.pending(USER.email)
    assert item["data"]["serial"] == "2720792"


def test_a_photo_listing_no_number_has_an_unreadable_serial(env, ddb):
    kit = Kit()
    card = kit.send_photo(water(725, serials=[])).snapshot.card
    assert card["kind"] == "unreadable"


def test_a_new_serial_of_a_length_only_a_retired_meter_has_is_doubted(env, ddb):
    kit = Kit()
    apartment = kit.apartment()
    kit.meter(apartment, "2720792", "water", [], meter_model="ARAD M20")
    kit.meter(apartment, "27207921", "water", [], retired_at="2026-10-01", meter_model="ARAD M20")
    card = kit.send_photo(water(1250, serial="27720792", meter_model="ARAD M20")).snapshot.card
    assert texts.serial_doubt("27720792") in card_text(card)


# Reads of one ARAD M20 photo: the dial's number with a digit doubled, and read right.
STUTTERED = water(752, serials=[("27720735", False), ("20065883", True)], meter_model="ARAD M20")
READ_RIGHT = water(752, serials=[("2720735", False), ("20065883", True)], meter_model="ARAD M20")


def test_a_read_listing_no_number_of_its_models_length_is_read_again(env, ddb):
    kit = Kit()
    kit.meter(kit.apartment(), "2720842", "water", [], meter_model="ARAD M20")
    card = kit.send_photo([STUTTERED, READ_RIGHT]).snapshot.card
    assert card["kind"] == "property"
    [item] = kit.store.pending(USER.email)
    assert item["data"]["serial"] == "2720735"
    assert kit.model.meter_reads == 2


def test_a_single_number_of_another_length_is_read_again(env, ddb):
    kit = Kit()
    kit.meter(kit.apartment(), "2720842", "water", [], meter_model="ARAD M20")
    stuttered = water(752, serial="27720735", meter_model="ARAD M20")
    card = kit.send_photo([stuttered, water(752, serial="2720735", meter_model="ARAD M20")])
    assert texts.serial_doubt("2720735") not in card_text(card.snapshot.card)
    [item] = kit.store.pending(USER.email)
    assert item["data"]["serial"] == "2720735"


def test_a_photo_is_read_three_times_at_most_and_the_last_read_stands(env, ddb):
    kit = Kit()
    kit.meter(kit.apartment(), "2720842", "water", [], meter_model="ARAD M20")
    last = water(752, serials=[("27207355", False), ("20065883", True)], meter_model="ARAD M20")
    card = kit.send_photo([STUTTERED, STUTTERED, last, READ_RIGHT]).snapshot.card
    assert card["kind"] == "serial_choice"
    assert [o["label"] for o in card["options"]] == ["27207355", "20065883"]
    assert kit.model.meter_reads == 3


@pytest.mark.parametrize(
    ("photo", "meter_model"),
    [
        # A number of the model's length is listed.
        (READ_RIGHT, "ARAD M20"),
        # The account has no meter of the photo's model, so no length is expected.
        (STUTTERED, "SENSUS 620"),
        (STUTTERED, None),
        # A photo listing no number is unreadable, not misread.
        (water(752, serials=[], meter_model="ARAD M20"), "ARAD M20"),
    ],
)
def test_a_read_no_expected_length_contradicts_is_read_once(env, ddb, photo, meter_model):
    kit = Kit()
    kit.meter(kit.apartment(), "2720842", "water", [], meter_model=meter_model)
    kit.send_photo(photo)
    assert kit.model.meter_reads == 1


def test_an_uncertain_value_is_proposed_with_its_doubt(env, ddb):
    kit = Kit()
    _water_apartment(kit, [reading("2026-10-01", 1000)])
    card = kit.send_photo(water(1250, uncertain=True)).snapshot.card
    assert card["kind"] == "reading"
    assert "1,250" in card_text(card) and texts.VALUE_DOUBT in card_text(card)
    kit.choose("confirm")
    assert [r["value"] for r in kit.readings("W-1250")] == [1000, 1250]


def test_a_reading_keeps_one_decimal_from_card_to_consumption(env, ddb):
    kit = Kit()
    _water_apartment(kit, [reading("2026-10-01", 700.1)])
    card = kit.send_photo(water(725.4)).snapshot.card
    assert "725.4" in card_text(card)
    reply = kit.choose("confirm").replies[0].text
    assert [r["value"] for r in kit.readings("W-1250")] == [700.1, 725.4]
    assert "25.3" in reply


def test_a_certain_value_names_no_doubt(env, ddb):
    kit = Kit()
    _water_apartment(kit, [reading("2026-10-01", 1000)])
    card = kit.send_photo(water(1250)).snapshot.card
    assert texts.VALUE_DOUBT not in card_text(card)


def _meter_read_lines(caplog):
    return [json.loads(r.getMessage()) for r in caplog.records if '"meter_read"' in r.getMessage()]


def test_a_read_logs_what_the_model_read_and_the_known_serial_it_is_near(env, ddb, caplog):
    caplog.set_level("INFO")
    kit = Kit()
    _water_apartment(kit, [reading("2026-10-01", 1000)])
    photo = water(1250, serial="W-1256", serial_uncertain=True, uncertain=True, meter_model="ARAD")
    kit.send_photo(photo)
    assert _meter_read_lines(caplog) == [
        {
            "event": "meter_read",
            "meter_type": "water",
            "serials": [{"serial": "W-1256", "uncertain": True}],
            "serial": "W-1256",
            "candidates": [
                {"value": 1250, "position": "single", "unit": "m3", "unreadable_digits": True}
            ],
            "handwritten_label": None,
            "meter_model": "ARAD",
            "near_serial": "W-1250",
        }
    ]


def test_a_read_of_a_known_serial_logs_no_near_serial(env, ddb, caplog):
    caplog.set_level("INFO")
    kit = Kit()
    _water_apartment(kit, [reading("2026-10-01", 1000)])
    kit.send_photo(water(1250))
    [line] = _meter_read_lines(caplog)
    assert line["near_serial"] is None


def test_typing_the_serial_as_the_reading_asks_for_the_reading(env, ddb):
    kit = Kit([edit("value", "2721058")])
    apartment = kit.apartment()
    kit.meter(apartment, "2721058", "water", [reading("2026-10-01", 843)])
    kit.send_photo(water(None, serial="2721058", unreadable=True))
    result = kit.say("2721058")
    assert "2721058" in result.replies[0].text
    assert result.snapshot.card["kind"] == "unreadable"
    assert kit.form()["value"] is None
    assert len(kit.readings("2721058")) == 1


def test_a_reading_far_above_any_apartment_is_questioned_before_it_is_saved(env, ddb):
    kit = Kit()
    _water_apartment(kit, [reading("2026-10-01", 843)])
    kit.send_photo(water(8431))
    result = kit.choose("confirm")
    card = result.snapshot.card
    assert (card["kind"], options(card)) == ("jump", ["confirm"])
    assert "8,431" in card_text(card) and "271" in card_text(card)
    assert len(kit.readings("W-1250")) == 1
    kit.choose("confirm")
    assert kit.readings("W-1250")[-1]["value"] == 8431


def test_a_jump_is_judged_against_the_meters_own_daily_average(env, ddb):
    kit = Kit()
    _water_apartment(kit, [reading("2026-10-01", 1000), reading("2026-10-15", 1014)])
    kit.send_photo(water(1100))
    result = kit.choose("confirm")
    assert result.snapshot.card["kind"] == "jump"
    assert "6.1" in card_text(result.snapshot.card) and "1.0" in card_text(result.snapshot.card)


def test_a_reading_within_the_meters_usual_consumption_is_saved_with_one_press(env, ddb):
    kit = Kit()
    _water_apartment(kit, [reading("2026-10-01", 1000), reading("2026-10-15", 1014)])
    kit.send_photo(water(1070))
    result = kit.choose("confirm")
    assert result.snapshot.card is None
    assert kit.readings("W-1250")[-1]["value"] == 1070


def test_a_backdated_reading_above_the_next_one_is_questioned(env, ddb):
    """56,756 dated before a saved 54,176 would make the meter run back between them."""
    kit = Kit()
    _water_apartment(kit, [reading("2026-10-20", 1100)])
    kit.send_photo(water(1150), taken_on="2026-10-10")
    card = kit.choose("confirm").snapshot.card
    assert card["kind"] == "above_next"
    assert options(card) == ["misread", "reject"]
    assert card["about"] == "reading|W-1250|2026-10-20#2026-10-20T08:00:00"
    assert "1,100" in card_text(card)
    kit.choose("reject")
    assert [r["value"] for r in kit.readings("W-1250")] == [1100]


def test_a_reading_dated_before_every_other_names_the_next_one(env, ddb):
    kit = Kit()
    _water_apartment(kit, [reading("2026-10-20", 1100)])
    kit.send_photo(water(1050), taken_on="2026-10-10")
    reply = kit.choose("confirm").replies[-1].text
    assert texts.no_previous_reading() not in reply
    assert texts.reading_line("קריאה הבאה", reading("2026-10-20", 1100)) in reply


def test_a_yes_on_the_lower_reading_question_takes_no_button(env, ddb):
    """ "כן" there could mean "yes, misread" or "yes, it is right": it answers no button."""
    kit = Kit()
    _water_apartment(kit, [reading("2026-10-01", 1300)])
    kit.send_photo(water(1250))
    assert kit.choose("confirm").snapshot.card["kind"] == "lower_reading"
    kit.model.queue(IntentResult(intent="confirm"))
    assert kit.say("כן").snapshot.card["kind"] == "lower_reading"
