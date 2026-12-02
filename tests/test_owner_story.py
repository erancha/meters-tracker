"""The owner's story: linking an electricity meter to a new apartment billed every month, the
bill the next reading suggests, pricing the bill by typed tariffs, correcting its end reading
and so its report, cancelling a statement's tariffs, linking a water meter after a blurry photo,
and later readings within the hint.

Each test replays the story up to its scenario through the phase helpers, which assert every card
and reply on the way. The Owner drives the engine the way the browser does: a choice answers only
the snapshot's card, and typed text is checked to be classified against that same card, since the
engine sends it to the oldest awaiting item, the one the snapshot shows.
"""

import sys
from pathlib import Path

from engine_kit import (
    ACCOUNT,
    NOT_STATEMENT,
    UNKNOWN,
    USER,
    Kit,
    edit,
    edits,
    electricity,
    options,
    statement,
    water,
)

from common import billing, texts
from common.access import OWNER
from common.flows import card_text, classify_context, message_context
from common.model import IntentResult

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts" / "tools"))
from owner_story import (
    APARTMENT,
    BOTTOM_OFFSET,
    CANCEL,
    CLOSING,
    FIRST_DAY,
    LABEL,
    LABEL_READ,
    LATER,
    OPENING,
    PLACE,
    PRICES,
    PROPERTY,
    TODAY,
    TYPED_PRICES,
    WATER_OPENING,
    WATER_SERIAL,
)

# The monthly electricity amount the owner types on the link card.
PREPAID_ELECTRICITY = 250


def _electricity(top, label):
    """The story's two-number electricity meter, identified by the label written beside it."""
    return electricity(top, top + BOTTOM_OFFSET, label)


def _water(value, unreadable=False):
    return water(value, WATER_SERIAL, unreadable)


def _sent_on(day):
    """A card's date lines for a photo dated the day it was sent."""
    return [texts.SENT_DAY_LINES[0].format(day), texts.SENT_DAY_LINES[1]]


def _labelled(card):
    return [(o["id"], o["label"]) for o in card["options"]]


class Owner:
    """The browser over a Kit: every turn's snapshot must equal what a refetch of the chat shows,
    and a reply's card naming the snapshot's item must show the version its buttons answer."""

    def __init__(self):
        self.kit = Kit(today=TODAY)

    def load(self):
        return self.kit.engine.load(USER)

    def card(self):
        return self.kit.card()

    def photo(self, result, as_statement=NOT_STATEMENT):
        return self._checked(self.kit.send_photo(result, as_statement=as_statement))

    def say(self, text, intent):
        """Types text that the model classifies as intent, against the card the owner sees, with
        the account's records."""
        shown = self.card()
        context = self._context(shown)
        self.kit.model.queue(intent)
        result = self._checked(self.kit.say(text))
        assert self.kit.model.classified[-1] == (text, context)
        return result

    def _context(self, shown) -> str:
        records, _, _ = self.kit.engine.records(USER)
        card = None if shown is None else classify_context(shown, self.kit.form())
        return message_context(records, card)

    def choose(self, option):
        assert option in options(self.card())
        return self._checked(self.kit.choose(option))

    def _checked(self, result):
        assert result.snapshot == self.kit.engine.snapshot(USER)
        shown = result.snapshot.card
        for reply in result.replies:
            if (
                shown is not None
                and reply.card is not None
                and reply.card["pending"] == shown["pending"]
            ):
                assert reply.card == shown
        return result


def _texts(result):
    return [reply.text for reply in result.replies]


def _apartment(owner):
    [apartment] = owner.kit.store.apartments(ACCOUNT)
    return apartment


def _welcome(owner):
    messages, snapshot = owner.load()
    assert [m["text"] for m in messages] == [texts.welcome(OWNER, ACCOUNT)]
    assert (snapshot.card, len(snapshot.queued)) == (None, 0)


def _ask_property(owner, result, serial):
    card = result.snapshot.card
    assert card["kind"] == "property"
    assert card["title"] == f"מונה חשמל {serial} עדיין לא מקושר לדירה. לאיזה נכס הוא שייך?"
    assert card["lines"] == ["אין עדיין נכסים. מהי כתובת הנכס?"]
    assert card["options"] == []
    assert _texts(result) == [card_text(card)]


def _ask_hint(result):
    card = result.snapshot.card
    assert card["kind"] == "hint"
    assert card["title"] == f"כל כמה חודשים בדרך כלל מפיקים חשבון ל{PROPERTY} / {APARTMENT}?"
    assert _labelled(card) == [
        ("hint_1", "כל חודש"),
        ("hint_2", "כל חודשיים"),
        ("hint_3", "כל 3 חודשים"),
    ]
    assert card["default"] == "hint_2"


def _link_electricity(owner):
    """A new two-number meter linked to a new apartment billed every month, its reading dated
    1/9, its misread label corrected and a monthly electricity prepaid amount typed."""
    first = owner.photo(_electricity(OPENING, LABEL_READ))
    _ask_property(owner, first, LABEL_READ)
    both = edits(("property", PROPERTY), ("apartment", APARTMENT))
    _ask_hint(owner.say(PLACE, both))
    assert owner.choose("hint_1").snapshot.card["kind"] == "link"

    result = owner.say("1/9", edit("date", "2026-09-01"))
    card = result.snapshot.card
    assert card["kind"] == "link"
    assert card["title"] == f"סיכום לפני שמירה: מונה חשמל {LABEL_READ} · {PROPERTY} / {APARTMENT}"
    assert card["lines"] == [
        f"נכס חדש: {PROPERTY}",
        f"דירה חדשה: {APARTMENT}",
        "בצג שני מספרים. איזה מהם הקריאה?",
        "עליון: 37,937 (מסומן)",
        "תחתון: 37,940",
        "תאריך: 01/09/2026",
        "הצעה להפיק חשבון: כל חודש",
        texts.prepaid_line({"electricity": None, "water": None}),
    ]
    assert _labelled(card) == [("top", "המספר העליון"), ("bottom", "המספר התחתון")]
    assert card["default"] == "top"

    corrected = owner.say(f"המונה הוא {LABEL}", edit("serial", LABEL)).snapshot.card
    assert corrected["kind"] == "link"
    assert LABEL in corrected["title"] and LABEL_READ not in corrected["title"]
    assert corrected["lines"] == card["lines"]

    prepaid = edit("prepaid_electricity", str(PREPAID_ELECTRICITY))
    prepaid_card = owner.say(f"{PREPAID_ELECTRICITY} לחודש על חשמל", prepaid).snapshot.card
    typed = texts.prepaid_line({"electricity": PREPAID_ELECTRICITY, "water": None})
    assert prepaid_card["lines"] == [*card["lines"][:-1], typed]

    top = IntentResult(intent="choose_option", name="המספר העליון")
    result = owner.say("העליון", top)
    assert result.snapshot.card is None
    assert _texts(result) == [
        f"{PROPERTY} / {APARTMENT} · חשמל\nקריאה נוכחית: 37,937 (01/09/2026)\n"
        + texts.no_previous_reading()
    ]
    [saved] = owner.kit.readings(LABEL)
    assert (saved["date"], saved["value"]) == ("2026-09-01", OPENING)
    assert saved["failed_photos"] == [first.image_key]
    assert _apartment(owner)["hint_months"] == 1
    meter = owner.kit.store.meter(ACCOUNT, LABEL)
    assert (meter["display_choice"], meter["label_hint"]) == (0, LABEL_READ)
    assert owner.kit.store.meter(ACCOUNT, LABEL_READ) is None


def _bill_by_suggestion(owner):
    """The next reading leaves the meter unbilled past the month the owner bills by, so its card
    suggests a bill; the bill, saved with no tariff, asks for tariffs."""
    result = owner.photo(_electricity(CLOSING, LABEL))
    card = result.snapshot.card
    # The display choice is the meter's now, so the photo asks no which-number question.
    assert card["kind"] == "reading"
    assert card["title"] == f"מונה חשמל {LABEL} · {PROPERTY} / {APARTMENT}"
    assert card["lines"] == ["קריאה: 39,269 קוט״ש", *_sent_on("29/10/2026")]
    assert options(card) == ["confirm"]

    card = owner.choose("confirm").snapshot.card
    assert card["kind"] == "suggest_bill"
    assert (card["title"], card["lines"]) == texts.suggest_bill("electricity", FIRST_DAY, APARTMENT)
    assert _labelled(card) == [("bill", "להפיק חשבון"), ("later", "לא עכשיו")]

    result = owner.choose("bill")
    summary, bill = result.replies
    assert "קריאה נוכחית: 39,269 (29/10/2026)" in summary.text
    assert "צריכה מאז הקריאה הראשונה (01/09/2026): 1,332 קוט״ש" in summary.text
    assert bill.card["kind"] == "bill"
    assert result.snapshot.card == bill.card

    result = owner.choose("confirm")
    ask = result.replies[-2]
    assert result.replies[0].text.startswith(f"החשבון של {PROPERTY} / {APARTMENT} נשמר.")
    assert ask.card["kind"] == "tariffs_ask"
    assert (result.snapshot.card, len(result.snapshot.queued)) == (ask.card, 0)
    assert owner.kit.readings(LABEL)[-1]["value"] == CLOSING
    [saved] = owner.kit.store.bills(ACCOUNT, _apartment(owner)["id"])
    assert [line["units"] for line in saved["meters"]] == [CLOSING - OPENING]


def _price_by_typing(owner):
    """The tariffs request explained, then answered by typed prices that price the bill, whose
    report is then sent."""
    ask = owner.card()
    result = owner.say("מה זה?", IntentResult(intent="explain"))
    assert _texts(result) == [texts.EXPLANATIONS["tariffs_ask"], card_text(ask)]
    assert result.snapshot.card == ask

    prices = edits(
        ("electricity_price", str(PRICES["electricity"])),
        ("water_price", str(PRICES["water"])),
    )
    card = owner.say(TYPED_PRICES, prices).snapshot.card
    assert card["kind"] == "tariffs"
    assert card["title"] == "תעריפים"
    assert card["lines"] == [
        "חשמל: ₪ 0.6432 לקוט״ש",
        "מים: ₪ 15.62 לקוב",
        "כולל מע״מ.",
        "בתוקף מ־29/10/2026 (תאריך הסוף של חשבון)",
    ]
    assert _labelled(card) == [("confirm", "אישור ושמירה")]

    result = owner.choose("confirm")
    assert result.snapshot.card is None
    sent = texts.report_sent(PROPERTY, APARTMENT, FIRST_DAY, TODAY, ACCOUNT)
    # The owner typed an electricity prepaid amount, so the billed line shows its allowance.
    allowance = billing.allowance(PREPAID_ELECTRICITY, FIRST_DAY.isoformat(), TODAY.isoformat())
    priced = (
        f"{PROPERTY} / {APARTMENT} · מונה חשמל {LABEL}, החשבון מ־01/09/2026: "
        f"1,332 קוט״ש, חיוב 856.74 ₪, בניכוי הכלול בשכירות {allowance:,.2f} ₪"
    )
    assert _texts(result) == [f"התעריפים נשמרו, בתוקף מ־29/10/2026.\n{priced}", sent]
    [bill] = owner.kit.store.bills(ACCOUNT, _apartment(owner)["id"])
    assert (bill["total"], bill["report_sent_at"] is not None) == (856.74, True)
    [tariff] = owner.kit.tariffs()
    assert tariff["effective_date"] == "2026-10-29"
    assert (tariff["electricity_per_kwh"], tariff["water_per_m3"]) == tuple(PRICES.values())


def _correct_the_end_reading(owner):
    """The bill's end reading was 39,279, not 39,269: the correction card shows the bill's line
    before and after, and confirming rewrites the bill and sends its corrected report."""
    [row] = [r for r in owner.kit.readings(LABEL) if r["value"] == CLOSING]
    target = f"reading|{LABEL}|{row['date']}#{row['seq']}"
    card = owner.say("הקריאה מ־29/10 היא 39279", edit("value", "39279", target)).snapshot.card
    assert card["kind"] == "correction"
    assert "1,342 קוט״ש" in card_text(card) and "1,332 קוט״ש" in card_text(card)
    result = owner.choose("confirm")
    assert result.snapshot.card is None
    sent = texts.report_sent(PROPERTY, APARTMENT, FIRST_DAY, TODAY, ACCOUNT)
    assert _texts(result)[-1] == sent
    [bill] = owner.kit.store.bills(ACCOUNT, _apartment(owner)["id"])
    assert [line["units"] for line in bill["meters"]] == [CLOSING + 10 - OPENING]
    assert bill["total"] == round((CLOSING + 10 - OPENING) * PRICES["electricity"], 2)


def _link_water(owner):
    """A blurry water photo, then its retake linked to the existing apartment, whose hint is set
    already."""
    blurry = owner.photo(_water(WATER_OPENING, unreadable=True))
    card = blurry.snapshot.card
    assert card["kind"] == "unreadable"
    assert card["title"] == "לא הצלחתי לקרוא בוודאות: הקריאה"
    assert card["options"] == []

    result = owner.photo(_water(WATER_OPENING))
    card = result.snapshot.card
    assert (card["kind"], len(result.snapshot.queued)) == ("property", 0)
    assert card["title"] == f"מונה מים {WATER_SERIAL} עדיין לא מקושר לדירה. לאיזה נכס הוא שייך?"
    assert card["lines"] == ["אפשר לבחור נכס קיים, או לכתוב כתובת של נכס חדש."]
    assert _labelled(card) == [("name_0", PROPERTY)]

    both = edits(("property", PROPERTY), ("apartment", APARTMENT))
    card = owner.say(PLACE, both).snapshot.card
    assert card["kind"] == "link"
    assert card["lines"] == ["קריאה: 1,251 קוב", *_sent_on("29/10/2026")]
    assert options(card) == ["confirm"]

    result = owner.choose("confirm")
    assert result.snapshot.card is None
    [saved] = owner.kit.readings(WATER_SERIAL)
    assert saved["date"] == "2026-10-29"
    assert saved["failed_photos"] == [blurry.image_key]


def _read_both_later(owner):
    """A reading of each meter within the month since the bill and the water meter's link, saved
    with no suggestion."""
    owner.kit.today = LATER
    for result, value in ((_electricity(39500, LABEL), 39500), (_water(1262), 1262)):
        card = owner.photo(result).snapshot.card
        assert card["kind"] == "reading"
        assert f"קריאה: {value:,}" in card["lines"][0]
        assert owner.choose("confirm").snapshot.card is None


def _through_tariffs(owner):
    _welcome(owner)
    _link_electricity(owner)
    _bill_by_suggestion(owner)
    _price_by_typing(owner)


def test_first_load_of_an_empty_account_welcomes(env, ddb):
    _welcome(Owner())


def test_a_new_meter_is_linked_from_typed_answers(env, ddb):
    owner = Owner()
    _welcome(owner)
    _link_electricity(owner)


def test_asking_about_the_apartment_question_explains_it(env, ddb):
    owner = Owner()
    _ask_property(owner, owner.photo(_electricity(OPENING, LABEL)), LABEL)
    result = owner.say(PROPERTY, edit("property", PROPERTY))
    card = result.snapshot.card
    assert card["kind"] == "apartment"
    assert card["title"] == f"לאיזו דירה ב{PROPERTY}?"
    assert card["lines"] == ["אין עדיין דירות בנכס. מהו מזהה הדירה?"]
    assert _labelled(card) == [("name_label", f"דירה חדשה: {LABEL}")]
    result = owner.say("מה זה?", IntentResult(intent="explain"))
    assert _texts(result) == [texts.EXPLANATIONS["apartment"], card_text(card)]
    assert result.snapshot.card == card
    _ask_hint(owner.say(APARTMENT, edit("apartment", APARTMENT)))


def test_the_next_reading_suggests_a_bill_that_asks_for_tariffs(env, ddb):
    owner = Owner()
    _welcome(owner)
    _link_electricity(owner)
    _bill_by_suggestion(owner)


def test_a_photo_sent_while_tariffs_are_asked_is_shown_ahead_of_the_request(env, ddb):
    owner = Owner()
    _link_electricity(owner)
    _bill_by_suggestion(owner)
    ask = owner.card()
    result = owner.photo(_water(WATER_OPENING))
    assert (result.snapshot.card["kind"], len(result.snapshot.queued)) == ("property", 1)
    result = owner.say(CANCEL, IntentResult(intent="reject"))
    # The request for tariffs, shown before the photo, is shown again at the end of the chat.
    assert [r.card for r in result.replies] == [None, ask]
    assert result.replies[0].text == texts.discarded()
    assert (result.snapshot.card, len(result.snapshot.queued)) == (ask, 0)


def test_typed_tariffs_price_the_bill(env, ddb):
    _through_tariffs(Owner())


def test_a_corrected_end_reading_rewrites_the_bill_and_resends_its_report(env, ddb):
    owner = Owner()
    _through_tariffs(owner)
    _correct_the_end_reading(owner)


def test_a_statement_photo_shows_its_tariffs_and_a_cancel_drops_them(env, ddb):
    owner = Owner()
    _through_tariffs(owner)
    card = owner.photo(UNKNOWN, as_statement=statement()).snapshot.card
    assert card["kind"] == "tariffs"
    assert card["title"] == "תעריפים מחשבון קודם"
    assert card["lines"] == [
        "חשמל: ₪ 0.6432 לקוט״ש",
        "מים: ₪ 15.62 לקוב",
        "כולל מע״מ.",
        "בתוקף מ־29/10/2026 (יום שליחת התמונה)",
        "אם התעריפים בתוקף מתאריך מוקדם יותר, אפשר לכתוב אותו.",
    ]
    result = owner.say(CANCEL, IntentResult(intent="reject"))
    assert _texts(result) == [texts.tariffs_cancelled()]
    assert result.snapshot.card is None
    assert len(owner.kit.tariffs()) == 1


def test_a_water_meter_is_linked_after_a_blurry_photo(env, ddb):
    owner = Owner()
    _through_tariffs(owner)
    _link_water(owner)


def test_later_readings_within_the_hint_save_without_a_suggestion(env, ddb):
    owner = Owner()
    _through_tariffs(owner)
    _link_water(owner)
    _read_both_later(owner)
