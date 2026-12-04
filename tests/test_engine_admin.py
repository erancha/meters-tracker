"""The admin's chat: only a readings count is answered, every other message and any photo gets the
admin reply, and an account the admin also owns never shows its cards to the admin."""

from dataclasses import replace
from datetime import date

import pytest
from engine_kit import ADMIN, Kit, edit, options, reading, water

from common import texts
from common.access import OWNER, User
from common.engine import Action, MessageFailed
from common.flows import AlreadyHandled
from common.model import IntentResult, ModelRefused


def _say(kit, intent: IntentResult) -> str:
    kit.model.queue(intent)
    return kit.say("הודעה").replies[-1].text


def test_an_admin_photo_is_refused_and_not_stored(env, ddb):
    kit = Kit(user=ADMIN)
    result = kit.send_photo(water())
    assert result.replies[-1].text == texts.admin_only()
    assert kit.photo_keys() == []
    assert kit.store.pending(ADMIN.email) == []


def test_an_admin_message_other_than_a_count_gets_the_admin_reply(env, ddb):
    kit = Kit(user=ADMIN)
    kit.apartment()
    for intent in (
        IntentResult(intent="unknown"),
        IntentResult(intent="how_to"),
        IntentResult(intent="bill", name="עורף"),
        IntentResult(intent="list_readings"),
        edit("value", "5"),
    ):
        assert _say(kit, intent) == texts.admin_only()
    assert kit.store.pending(ADMIN.email) == []


def test_an_admin_who_owns_an_account_never_sees_its_cards(env, ddb):
    owner = Kit(user=replace(ADMIN, admin=False))
    owner.send_photo(water())
    assert owner.card() is not None
    kit = Kit(user=ADMIN, store=owner.store)
    assert kit.card() is None
    assert _say(kit, IntentResult(intent="readings_per_day")) != texts.admin_only()
    assert kit.card() is None


TODAY = date(2026, 12, 3)
START = date(2026, 9, 3)


def _owner(admin_kit, address) -> Kit:
    """An owner account on the admin's store, with the owner row that lists it."""
    admin_kit.store.access_put_if_absent(address, address, OWNER)
    return Kit(user=User(email=address, account=address, role=OWNER), store=admin_kit.store)


def _by(day, value, person):
    return {**reading(day, value), "recorded_by": person}


def _seeded():
    kit = Kit(user=ADMIN, today=TODAY)
    a = _owner(kit, "a@x.com")
    a.meter(a.apartment("קדמית"), "W-1", "water", [_by("2026-11-10", 1, "a@x.com")])
    b = _owner(kit, "b@x.com")
    b.meter(
        b.apartment("קדמית"),
        "W-2",
        "water",
        [_by("2026-11-10", 1, "b@x.com"), _by("2026-11-12", 2, "dana@x.com")],
    )
    return kit


def _count(kit, **arguments) -> list[str]:
    kit.model.queue(IntentResult(intent="readings_per_day", **arguments))
    return kit.say("כמה קריאות נרשמו בכל יום?").replies[-1].text.split("\n")


def test_the_admin_counts_every_account_in_sections(env, ddb):
    assert _count(_seeded()) == [
        texts.per_day_header(START, TODAY, 3),
        "",
        texts.per_day_account_header("a@x.com", 1),
        *texts.per_day_lines(date(2026, 11, 10), 1, [("a@x.com", 1)]),
        "",
        texts.per_day_account_header("b@x.com", 2),
        *texts.per_day_lines(date(2026, 11, 12), 1, [("dana@x.com", 1)]),
        *texts.per_day_lines(date(2026, 11, 10), 1, [("b@x.com", 1)]),
    ]


def test_an_account_with_no_readings_in_the_period_is_left_out(env, ddb):
    kit = _seeded()
    c = _owner(kit, "c@x.com")
    c.meter(c.apartment(), "W-3", "water", [_by("2026-01-01", 1, "c@x.com")])
    _owner(kit, "d@x.com").apartment()
    lines = _count(kit)
    assert lines[0] == texts.per_day_header(START, TODAY, 3)
    assert [line for line in lines if line.startswith(("c@x.com", "d@x.com"))] == []


def test_the_admin_names_a_person_of_any_account(env, ddb):
    kit = _seeded()
    assert _count(kit, address="dana@x.com")[1:] == [
        "",
        texts.per_day_account_header("b@x.com", 1),
        *texts.per_day_lines(date(2026, 11, 12), 1, [("dana@x.com", 1)]),
    ]
    assert _count(kit, address="nobody@x.com") == [texts.per_day_unknown_person("nobody@x.com")]


def test_the_admin_names_a_place_of_any_account(env, ddb):
    kit = _seeded()
    lines = _count(kit, name="b@x.com / הגפן 7 / קדמית")
    assert lines[0] == texts.per_day_header(START, TODAY, 2)
    assert lines[1:3] == ["", texts.per_day_account_header("b@x.com", 2)]


def test_an_unknown_place_asks_with_owner_labelled_buttons(env, ddb):
    kit = _seeded()
    kit.model.queue(IntentResult(intent="readings_per_day", name="מרתף"))
    card = kit.say("כמה קריאות במרתף?").snapshot.card
    assert [o["label"] for o in card["options"]][:2] == [
        "a@x.com / הגפן 7 / קדמית",
        "b@x.com / הגפן 7 / קדמית",
    ]
    assert options(card)[-1] == "all"
    assert kit.choose(options(card)[0]).replies[-1].text.split("\n") == [
        texts.per_day_header(START, TODAY, 1),
        "",
        texts.per_day_account_header("a@x.com", 1),
        *texts.per_day_lines(date(2026, 11, 10), 1, [("a@x.com", 1)]),
    ]


def test_the_admin_with_no_account_holding_apartments_is_told_so(env, ddb):
    kit = Kit(user=ADMIN, today=TODAY)
    _owner(kit, "a@x.com")
    assert _count(kit) == [texts.no_apartments()]


def _asked(kit):
    kit.model.queue(IntentResult(intent="readings_per_day", name="מרתף"))
    return kit.say("כמה קריאות במרתף?").snapshot.card


def test_a_count_typed_while_the_place_question_waits_is_answered(env, ddb):
    kit = _seeded()
    _asked(kit)
    assert _count(kit)[0] == texts.per_day_header(START, TODAY, 3)


def test_a_typed_owner_and_property_answers_the_place_question(env, ddb):
    kit = _seeded()
    _asked(kit)
    kit.model.queue(IntentResult(intent="choose_option", name="b@x.com / הגפן 7"))
    lines = kit.say("של b").replies[-1].text.split("\n")
    assert lines[:3] == [
        texts.per_day_header(START, TODAY, 2),
        "",
        texts.per_day_account_header("b@x.com", 2),
    ]


def test_an_owner_named_in_another_letter_case_keeps_that_account(env, ddb):
    lines = _count(_seeded(), name="B@X.com / הגפן 7 / קדמית")
    assert lines[:3] == [
        texts.per_day_header(START, TODAY, 2),
        "",
        texts.per_day_account_header("b@x.com", 2),
    ]


def test_a_choice_on_a_card_of_the_admins_own_account_is_refused(env, ddb):
    owner = Kit(user=replace(ADMIN, admin=False))
    owner.send_photo(water())
    card = owner.card()
    kit = Kit(user=ADMIN, store=owner.store)
    with pytest.raises(AlreadyHandled):
        kit.choose_on(card, "confirm")


def test_a_new_admin_is_welcomed_with_what_it_can_ask(env, ddb):
    messages, _ = Kit(user=ADMIN).engine.load(ADMIN)
    assert [m["text"] for m in messages] == [texts.admin_only()]


def test_an_admin_retrying_a_photo_of_its_own_account_gets_the_admin_reply(env, ddb):
    owner = Kit(user=replace(ADMIN, admin=False))

    def down(*args):
        raise ModelRefused("refused")

    owner.model.read_meter = down
    with pytest.raises(MessageFailed):
        owner.send_photo(water())
    [failed] = [m for m in owner.store.messages(ADMIN.email, "2026") if m["role"] == "user"]
    kit = Kit(user=ADMIN, store=owner.store)
    result = kit.engine.turn(ADMIN, Action(retry=failed["at"]))
    assert result.replies[-1].text == texts.admin_only()
    assert kit.store.pending(ADMIN.email) == []
