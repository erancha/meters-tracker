"""Billing on request: the bill card per meter from its billing start to an end reading, the
questions an end date or a missing reading raises, confirming or rejecting the card, two cards
racing for one apartment, the report and tariffs request a saved bill leads to, and cancelling
an apartment's latest bill."""

from datetime import date

from conftest import REGION
from engine_kit import ACCOUNT, Kit, edits, electricity, options, reading
from moto.core import DEFAULT_ACCOUNT_ID
from moto.ses.models import ses_backends

from common import billing, texts
from common.access import DELEGATE, User
from common.model import IntentResult
from common.notify import Mailer
from common.store import Store, reading_key

START = "2026-09-01"
HELPER = User(email="helper@x.com", account=ACCOUNT, role=DELEGATE)


def _key(day) -> str:
    return reading_key(day, f"{day}T08:00:00")


def _apartment(kit, water_readings=(), electricity_readings=(), priced=True):
    """An apartment with an electricity meter and a water meter, each first read on START and
    never billed, priced from January unless priced is False."""
    apartment = kit.apartment()
    if priced:
        kit.tariff("2026-01-01", 0.6432, 15.62)
    kit.meter(
        apartment,
        "E-392",
        "electricity",
        [reading(START, 392000), *electricity_readings],
        display_choice=0,
    )
    kit.meter(apartment, "W-1250", "water", [reading(START, 1200), *water_readings])
    return apartment


def _both(kit, **kwargs):
    """Water read 1,230 on 28/10 and electricity 392,600 on 29/10, after START."""
    return _apartment(
        kit,
        [reading("2026-10-28", 1230)],
        [reading("2026-10-29", 392600)],
        **kwargs,
    )


def _bill(kit, **fields):
    kit.model.queue(IntentResult(intent="bill", name="עורף", **fields))
    return kit.say("סכם את הצריכה לדירה עורף")


def _bills(kit, apartment):
    return kit.store.bills(ACCOUNT, apartment["id"])


def _sent():
    return ses_backends[DEFAULT_ACCOUNT_ID][REGION].sent_messages


def _text(card) -> str:
    return "\n".join([card["title"], *card["lines"]])


def test_bill_both_meters_to_latest_readings(env, ddb):
    """Electricity: 600 kWh at 0.6432 is 385.92. Water: 30 m3 at 15.62 is 468.60."""
    kit = Kit()
    apartment = _both(kit)
    card = _bill(kit).snapshot.card
    assert card["kind"] == "bill"
    assert options(card) == ["confirm"]
    shown = _text(card)
    for expected in (
        "392,000 (01/09/2026)",
        "392,600 (29/10/2026)",
        "600 קוט״ש",
        "0.6432",
        "385.92",
        "1,200 (01/09/2026)",
        "1,230 (28/10/2026)",
        "30 קוב",
        "15.62",
        "468.60",
        "854.52",
    ):
        assert expected in shown
    result = kit.choose("confirm")
    assert result.snapshot.card is None
    [bill] = _bills(kit, apartment)
    assert bill["total"] == 854.52
    assert [(m["serial"], m["start"], m["end"], m["units"]) for m in bill["meters"]] == [
        ("E-392", _key(START), _key("2026-10-29"), 600),
        ("W-1250", _key(START), _key("2026-10-28"), 30),
    ]
    assert kit.store.meter(ACCOUNT, "E-392")["billed_to"] == _key("2026-10-29")
    assert kit.store.meter(ACCOUNT, "W-1250")["billed_to"] == _key("2026-10-28")
    assert result.replies[0].text == texts.bill_saved("הגפן 7", "עורף", bill)
    assert len(_sent()) == 1
    assert kit.store.pending(ACCOUNT) == []


def test_a_bill_deducts_each_meters_allowance_and_rounds_down(env, ddb):
    kit = Kit()
    apartment = _both(kit)
    kit.store.update_apartment(ACCOUNT, apartment["id"], prepaid_electricity=100, prepaid_water=150)
    card = _bill(kit).snapshot.card
    electric = billing.allowance(100, START, "2026-10-29")
    water = billing.allowance(150, START, "2026-10-28")
    due = billing.due([billing.charged(385.92, electric), billing.charged(468.60, water)])
    assert texts.bill_to_pay_line(due, billing.to_pay(due)) in card["lines"]
    kit.choose("confirm")
    [bill] = _bills(kit, apartment)
    assert [(m["prepaid"], m["allowance"]) for m in bill["meters"]] == [
        (100, electric),
        (150, water),
    ]
    assert (bill["total"], bill["due"], bill["to_pay"]) == (854.52, due, 380)


def test_an_unpriced_bill_shows_no_deduction_until_a_tariff_prices_it(env, ddb):
    kit = Kit()
    apartment = _both(kit, priced=False)
    kit.store.update_apartment(ACCOUNT, apartment["id"], prepaid_electricity=100, prepaid_water=150)
    card = _bill(kit).snapshot.card
    assert not any("כלול בשכירות" in line for line in card["lines"])


def test_a_bill_with_no_prepaid_still_rounds_down(env, ddb):
    kit = Kit()
    apartment = _both(kit)
    card = _bill(kit).snapshot.card
    assert texts.bill_to_pay_line(854.52, 850) in card["lines"]
    kit.choose("confirm")
    [bill] = _bills(kit, apartment)
    assert [(m["prepaid"], m["allowance"]) for m in bill["meters"]] == [(None, None)] * 2
    assert (bill["due"], bill["to_pay"]) == (854.52, 850)


def test_bill_one_meter_only(env, ddb):
    kit = Kit()
    apartment = _both(kit)
    card = _bill(kit, meter_types=["water"]).snapshot.card
    assert "W-1250" in _text(card) and "E-392" not in _text(card)
    kit.choose("confirm")
    [bill] = _bills(kit, apartment)
    assert [m["serial"] for m in bill["meters"]] == ["W-1250"]
    assert bill["total"] == 468.6
    assert kit.store.meter(ACCOUNT, "E-392")["billed_to"] is None


def test_typed_meter_types_on_the_card_drop_a_meter(env, ddb):
    kit = Kit()
    _both(kit)
    _bill(kit)
    kit.model.queue(IntentResult(intent="bill", meter_types=["water"]))
    card = kit.say("בלי חשמל").snapshot.card
    assert "W-1250" in _text(card) and "E-392" not in _text(card)


def test_named_start_differs_from_billing_start_says_so(env, ddb):
    kit = Kit()
    _apartment(
        kit,
        [reading("2026-09-12", 1210), reading("2026-10-28", 1230)],
        [reading("2026-10-29", 392600)],
    )
    kit.store.update_meter(ACCOUNT, "W-1250", billed_to=_key("2026-09-12"))
    card = _bill(kit, start_date="2026-09-15").snapshot.card
    shown = _text(card)
    assert texts.bill_start_note("water", date(2026, 9, 12), billed=True) in card["lines"]
    assert texts.bill_start_note("electricity", date(2026, 9, 1), billed=False) in card["lines"]
    assert "1,210 (12/09/2026)" in shown and "20 קוב" in shown


def test_named_start_on_the_billing_start_adds_no_note(env, ddb):
    kit = Kit()
    _both(kit)
    card = _bill(kit, start_date=START).snapshot.card
    assert not any("יתחיל" in line for line in card["lines"])


def test_relative_span_ends_today_and_notes_the_start_it_names(env, ddb):
    """The hint of 2 months back from 29/10 is 29/08, before the first readings on 01/09."""
    kit = Kit()
    _both(kit)
    card = _bill(kit, relative_span=True).snapshot.card
    assert card["kind"] == "bill"
    assert texts.bill_start_note("water", date(2026, 9, 1), billed=False) in card["lines"]
    assert "1,230 (28/10/2026)" in _text(card)


def test_a_named_end_date_wins_over_a_relative_spans_today(env, ddb):
    """Three months back from 04/11 is 04/08, before every reading, so both meters get a note."""
    kit = Kit(today=date(2026, 11, 4))
    _apartment(kit, [reading("2026-10-28", 1230), reading("2026-11-03", 1260)])
    card = _bill(
        kit, meter_types=["water"], relative_span=True, months_back=3, end_date="2026-10-28"
    ).snapshot.card
    assert card["kind"] == "bill"
    assert "1,230 (28/10/2026)" in _text(card) and "1,260" not in _text(card)
    assert texts.bill_start_note("water", date(2026, 9, 1), billed=False) in card["lines"]


def test_months_back_outside_one_to_twenty_four_is_refused(env, ddb):
    kit = Kit()
    _both(kit)
    result = _bill(kit, relative_span=True, months_back=0)
    assert [r.text for r in result.replies] == [texts.bill_months_invalid(0, 1, 24)]
    assert kit.store.pending(ACCOUNT) == []


def test_end_date_between_readings_asks(env, ddb):
    kit = Kit(today=date(2026, 11, 4))
    apartment = _apartment(kit, [reading("2026-10-28", 1230), reading("2026-11-03", 1260)])
    card = _bill(kit, meter_types=["water"], end_date="2026-11-01").snapshot.card
    assert card["kind"] == "bill_end"
    assert [(o["id"], o["label"]) for o in card["options"]] == [
        ("before", "עד 28/10"),
        ("after", "עד 3/11"),
    ]
    card = kit.choose("before").snapshot.card
    assert card["kind"] == "bill"
    assert "1,230 (28/10/2026)" in _text(card) and "1,260" not in _text(card)
    kit.choose("confirm")
    [bill] = _bills(kit, apartment)
    assert bill["meters"][0]["end"] == _key("2026-10-28")


def test_end_date_on_reading_no_question(env, ddb):
    kit = Kit(today=date(2026, 11, 4))
    _apartment(kit, [reading("2026-10-28", 1230), reading("2026-11-03", 1260)])
    card = _bill(kit, meter_types=["water"], end_date="2026-10-28").snapshot.card
    assert card["kind"] == "bill"
    assert "1,230 (28/10/2026)" in _text(card)


def test_a_typed_date_on_the_card_moves_every_end(env, ddb):
    kit = Kit(today=date(2026, 11, 4))
    _apartment(kit, [reading("2026-10-28", 1230), reading("2026-11-03", 1260)])
    _bill(kit, meter_types=["water"])
    kit.model.queue(edits(("date", "2026-10-28")))
    card = kit.say("עד 28/10").snapshot.card
    assert "1,230 (28/10/2026)" in _text(card) and "1,260" not in _text(card)


def test_meter_with_nothing_after_start_asks_for_newer_then_leaves_out(env, ddb):
    kit = Kit()
    apartment = _apartment(kit, [reading("2026-10-28", 1230)])
    card = _bill(kit).snapshot.card
    assert card["kind"] == "bill_newer"
    assert options(card) == ["none"]
    assert card["title"] == texts.bill_newer_card("electricity", "E-392", date(2026, 9, 1))[0]
    card = kit.choose("none").snapshot.card
    assert card["kind"] == "bill"
    assert texts.bill_left_out("electricity", "E-392", date(2026, 9, 1)) in card["lines"]
    kit.choose("confirm")
    [bill] = _bills(kit, apartment)
    assert [m["serial"] for m in bill["meters"]] == ["W-1250"]
    assert kit.store.meter(ACCOUNT, "E-392")["billed_to"] is None


def test_a_photo_of_the_missing_meter_answers_the_newer_question(env, ddb):
    kit = Kit(today=date(2026, 10, 20))
    _apartment(kit, [reading("2026-10-15", 1230)])
    assert _bill(kit).snapshot.card["kind"] == "bill_newer"
    kit.send_photo(electricity(top=392600, bottom=392602))
    assert kit.card()["kind"] == "reading"
    card = kit.choose("confirm").snapshot.card
    assert card["kind"] == "bill"
    assert "392,600 (20/10/2026)" in _text(card)


def test_a_typed_value_answers_the_newer_question(env, ddb):
    kit = Kit(today=date(2026, 10, 20))
    _apartment(kit, [reading("2026-10-15", 1230)])
    _bill(kit)
    kit.model.queue(edits(("value", "392600")))
    card = kit.say("392600").snapshot.card
    assert card["kind"] == "reading"
    assert card["photo"] is None
    [parked] = [i for i in kit.store.pending(ACCOUNT) if i["kind"] == "bill"]
    assert parked["status"] == "parked" and "value" not in parked["data"]
    assert len(kit.readings("E-392")) == 1
    card = kit.choose("confirm").snapshot.card
    assert card["kind"] == "bill"
    assert "392,600 (20/10/2026)" in _text(card)
    [_, typed] = kit.readings("E-392")
    assert (typed["value"], typed["image_key"]) == (392600, None)


def test_a_typed_value_below_the_last_reading_is_questioned_before_saving(env, ddb):
    kit = Kit(today=date(2026, 10, 20))
    _apartment(kit, [reading("2026-10-15", 1230)])
    _bill(kit)
    kit.model.queue(edits(("value", "391000")))
    kit.say("391000")
    assert kit.choose("confirm").snapshot.card["kind"] == "lower_reading"
    assert len(kit.readings("E-392")) == 1


def test_never_billed_single_reading_has_nothing_to_bill(env, ddb):
    kit = Kit()
    apartment = _apartment(kit)
    card = _bill(kit, meter_types=["water"]).snapshot.card
    assert card["kind"] == "bill_newer"
    assert "W-1250" in card["title"] and "01/09/2026" in card["title"]
    assert "0 קוב" not in _text(card)
    result = kit.choose("none")
    assert result.snapshot.card is None
    assert texts.bill_left_out("water", "W-1250", date(2026, 9, 1)) in result.replies[-1].text
    assert _bills(kit, apartment) == []
    assert kit.store.pending(ACCOUNT) == []


def test_retired_meter_billed_beside_successor(env, ddb):
    kit = Kit()
    apartment = kit.apartment()
    kit.tariff("2026-01-01", 0.6432, 15.62)
    kit.meter(
        apartment,
        "W-OLD",
        "water",
        [reading(START, 1200), reading("2026-10-10", 1250)],
        retired_at="2026-10-10",
    )
    kit.meter(apartment, "W-NEW", "water", [reading("2026-10-10", 5), reading("2026-10-28", 25)])
    card = _bill(kit, meter_types=["water"]).snapshot.card
    assert "50 קוב" in _text(card) and "20 קוב" in _text(card)
    kit.choose("confirm")
    [bill] = _bills(kit, apartment)
    assert [(m["serial"], m["units"]) for m in bill["meters"]] == [("W-NEW", 20), ("W-OLD", 50)]
    assert kit.store.meter(ACCOUNT, "W-OLD")["billed_to"] == _key("2026-10-10")


def test_second_card_after_race_writes_nothing(env, ddb):
    owner = Kit()
    apartment = _both(owner)
    helper = Kit(user=HELPER, store=owner.store)
    _bill(owner)
    _bill(helper)
    owner.choose("confirm")
    result = helper.choose("confirm")
    assert [r.text for r in result.replies] == [texts.bill_raced("עורף")]
    assert result.snapshot.card is None
    assert len(_bills(owner, apartment)) == 1
    assert len(_sent()) == 1


def test_a_bill_raced_at_save_writes_nothing(env, ddb, monkeypatch):
    """Another bill lands between the card's refresh and its save, so the save's condition on
    billed_to fails."""
    kit = Kit()
    apartment = _both(kit)
    _bill(kit)
    save = Store.save_bill

    def racing(store, account, apartment_id, bill, starts, ends):
        store.update_meter(account, "W-1250", billed_to=_key(START))
        return save(store, account, apartment_id, bill, starts, ends)

    monkeypatch.setattr(Store, "save_bill", racing)
    result = kit.choose("confirm")
    assert [r.text for r in result.replies] == [texts.bill_raced("עורף")]
    assert _bills(kit, apartment) == []
    assert kit.store.meter(ACCOUNT, "E-392")["billed_to"] is None
    assert kit.store.pending(ACCOUNT) == []


def test_bill_clears_declined(env, ddb):
    kit = Kit()
    apartment = _both(kit)
    kit.store.update_apartment(ACCOUNT, apartment["id"], bill_declined_on="2026-10-01")
    _bill(kit)
    kit.choose("confirm")
    [stored] = kit.store.apartments(ACCOUNT)
    assert stored["bill_declined_on"] is None


def test_rejecting_the_card_writes_nothing(env, ddb):
    kit = Kit()
    apartment = _both(kit)
    _bill(kit)
    kit.model.queue(IntentResult(intent="reject"))
    result = kit.say("בטל")
    assert [r.text for r in result.replies] == [texts.bill_cancelled()]
    assert _bills(kit, apartment) == []


def test_unpriced_bill_asks_tariffs_then_sends_report(env, ddb):
    kit = Kit()
    apartment = _both(kit, priced=False)
    _bill(kit)
    result = kit.choose("confirm")
    assert _sent() == []
    held = texts.report_held(
        "הגפן 7",
        "עורף",
        date(2026, 9, 1),
        date(2026, 10, 29),
        [texts.report_gap("electricity"), texts.report_gap("water")],
    )
    assert held in [r.text for r in result.replies]
    assert result.snapshot.card["kind"] == "tariffs_ask"
    kit.model.queue(edits(("electricity_price", "0.6432"), ("water_price", "15.62")))
    kit.say("חשמל 0.6432 מים 15.62")
    result = kit.choose("confirm")
    [bill] = _bills(kit, apartment)
    assert bill["total"] == 854.52
    assert [m["amount"] for m in bill["meters"]] == [385.92, 468.6]
    assert len(_sent()) == 1
    assert bill["report_sent_at"] is not None
    sent = texts.report_sent("הגפן 7", "עורף", date(2026, 9, 1), date(2026, 10, 29), ACCOUNT)
    assert result.replies[-1].text == sent


def test_bill_report_pdf_one_meter(env, ddb):
    from test_report import _messages, _pdf_text

    kit = Kit()
    _both(kit)
    _bill(kit, meter_types=["water"])
    kit.choose("confirm")
    [message] = _messages()
    text = _pdf_text(message)
    for expected in ("W-1250", "1,200", "1,230", "30", "15.62", "468.60"):
        assert expected in text
    assert "E-392" not in text


def test_a_request_for_an_apartment_without_meters_of_the_type_says_so(env, ddb):
    kit = Kit()
    apartment = kit.apartment()
    kit.meter(apartment, "W-1250", "water", [reading(START, 1200)])
    result = _bill(kit, meter_types=["electricity"])
    assert [r.text for r in result.replies] == [texts.bill_no_meters("עורף", ["electricity"])]
    assert kit.store.pending(ACCOUNT) == []


# Water read 1,260 and electricity 393,000 on 20/11, after the first bill's ends.
SECOND = "2026-11-20"


def _cancel(kit, name="עורף"):
    kit.model.queue(IntentResult(intent="cancel_bill", name=name))
    return kit.say(f"בטל את החשבון האחרון לדירה {name}")


def _two_bills(kit):
    """The apartment billed to 28/10 and 29/10, then, on 25/11, billed again to SECOND."""
    apartment = _both(kit)
    _bill(kit)
    kit.choose("confirm")
    kit.store.put_reading(ACCOUNT, "W-1250", reading(SECOND, 1260))
    kit.store.put_reading(ACCOUNT, "E-392", reading(SECOND, 393000))
    kit.today = date(2026, 11, 25)
    _bill(kit)
    kit.choose("confirm")
    return apartment


def _void_body() -> str:
    from test_report import _body, _messages

    last = _messages()[-1]
    assert list(last.iter_attachments()) == []
    return _body(last)


def test_cancel_latest_bill_restores_starts_and_emails(env, ddb):
    kit = Kit()
    apartment = _two_bills(kit)
    first, second = _bills(kit, apartment)
    assert len(_sent()) == 2
    card = _cancel(kit).snapshot.card
    assert card["kind"] == "bill_cancel"
    assert options(card) == ["confirm"]
    shown = texts.bill_cancel_card(
        "הגפן 7",
        "עורף",
        date(2026, 10, 28),
        date(2026, 11, 20),
        date(2026, 11, 25),
        {key: second[key] for key in ("total", "due", "to_pay")},
        reported=True,
    )
    assert (card["title"], card["lines"]) == (shown[0], shown[1])
    assert texts.report_total(second["total"]) in card["lines"]
    result = kit.choose("confirm")
    assert result.snapshot.card is None
    assert _bills(kit, apartment) == [first]
    assert kit.store.meter(ACCOUNT, "E-392")["billed_to"] == _key("2026-10-29")
    assert kit.store.meter(ACCOUNT, "W-1250")["billed_to"] == _key("2026-10-28")
    assert len(_sent()) == 3
    void = texts.bill_void_email(
        "הגפן 7",
        "עורף",
        date(2026, 10, 28),
        date(2026, 11, 20),
        date(2026, 11, 25),
        second["to_pay"],
    )
    assert _void_body().rstrip("\n") == void
    replies = [r.text for r in result.replies]
    assert replies == [
        texts.bill_voided("הגפן 7", "עורף", date(2026, 10, 28), date(2026, 11, 20)),
        texts.bill_void_sent(ACCOUNT),
    ]
    assert kit.store.pending(ACCOUNT) == []


def test_cancel_a_meters_first_bill_leaves_it_never_billed(env, ddb):
    kit = Kit()
    apartment = _both(kit)
    _bill(kit)
    kit.choose("confirm")
    _cancel(kit)
    kit.choose("confirm")
    assert _bills(kit, apartment) == []
    assert kit.store.meter(ACCOUNT, "E-392")["billed_to"] is None
    assert kit.store.meter(ACCOUNT, "W-1250")["billed_to"] is None
    assert len(_sent()) == 2


def test_cancel_refused_when_a_meter_has_later_bill(env, ddb):
    """The owner's card is for the bill to 28/10 and 29/10; meanwhile the helper bills water
    again, so that bill is no longer the latest for the water meter."""
    owner = Kit()
    apartment = _both(owner)
    _bill(owner)
    owner.choose("confirm")
    helper = Kit(user=HELPER, store=owner.store, today=date(2026, 11, 25))
    _cancel(owner)
    owner.store.put_reading(ACCOUNT, "W-1250", reading(SECOND, 1260))
    helper.model.queue(IntentResult(intent="bill", name="עורף", meter_types=["water"]))
    helper.say("חשבון מים לדירה עורף")
    helper.choose("confirm")
    result = owner.choose("confirm")
    assert [r.text for r in result.replies] == [texts.bill_not_latest("water", "W-1250")]
    assert len(_bills(owner, apartment)) == 2
    assert owner.store.meter(ACCOUNT, "W-1250")["billed_to"] == _key(SECOND)
    assert owner.store.pending(ACCOUNT) == []


def test_cancel_raced_at_save_writes_nothing(env, ddb, monkeypatch):
    """Another bill moves the water meter between the card's refresh and the cancel, so the
    cancel's condition on billed_to fails."""
    kit = Kit()
    apartment = _both(kit)
    _bill(kit)
    kit.choose("confirm")
    _cancel(kit)
    cancel = Store.cancel_bill

    def racing(store, account, apartment_id, bill, restored):
        store.update_meter(account, "W-1250", billed_to=_key(START))
        return cancel(store, account, apartment_id, bill, restored)

    monkeypatch.setattr(Store, "cancel_bill", racing)
    result = kit.choose("confirm")
    assert [r.text for r in result.replies] == [texts.bill_cancel_raced("עורף")]
    assert len(_bills(kit, apartment)) == 1
    assert kit.store.meter(ACCOUNT, "E-392")["billed_to"] == _key("2026-10-29")
    assert len(_sent()) == 1


def test_cancel_an_unreported_bill_sends_nothing_and_drops_the_tariffs_request(env, ddb):
    kit = Kit()
    apartment = _both(kit, priced=False)
    _bill(kit)
    assert kit.choose("confirm").snapshot.card["kind"] == "tariffs_ask"
    _cancel(kit)
    result = kit.choose("confirm")
    assert [r.text for r in result.replies] == [
        texts.bill_voided("הגפן 7", "עורף", date(2026, 9, 1), date(2026, 10, 29))
    ]
    assert result.snapshot.card is None
    assert _bills(kit, apartment) == []
    assert _sent() == []
    assert kit.store.pending(ACCOUNT) == []


def test_rejecting_the_cancel_card_keeps_the_bill(env, ddb):
    kit = Kit()
    apartment = _both(kit)
    _bill(kit)
    kit.choose("confirm")
    _cancel(kit)
    kit.model.queue(IntentResult(intent="reject"))
    result = kit.say("לא")
    assert [r.text for r in result.replies] == [texts.bill_kept()]
    assert len(_bills(kit, apartment)) == 1
    assert len(_sent()) == 1


def test_cancel_with_no_bill_says_so(env, ddb):
    kit = Kit()
    _both(kit)
    result = _cancel(kit)
    assert [r.text for r in result.replies] == [texts.no_bills("עורף")]
    assert kit.store.pending(ACCOUNT) == []


def test_a_failed_void_email_is_said_in_the_chat(env, ddb, monkeypatch):
    kit = Kit()
    apartment = _both(kit)
    _bill(kit)
    kit.choose("confirm")
    _cancel(kit)

    def failing(mailer, recipient, subject, body):
        raise RuntimeError("SES is down")

    monkeypatch.setattr(Mailer, "send_text", failing)
    result = kit.choose("confirm")
    assert [r.text for r in result.replies][-1] == texts.bill_void_failed(ACCOUNT)
    assert _bills(kit, apartment) == []
    assert kit.store.pending(ACCOUNT) == []


def test_a_meter_whose_value_runs_back_is_left_out_and_named(env, ddb):
    """Electricity falls from 392,000 to 391,000 with no reset, which would bill -1,000 kWh: it
    is left out, naming the fall, and water is billed alone."""
    kit = Kit()
    apartment = _apartment(kit, [reading("2026-10-28", 1230)], [reading("2026-10-29", 391000)])
    card = _bill(kit).snapshot.card
    fall = texts.bill_runs_back(
        "electricity",
        "E-392",
        {"value": 392000, "date": START},
        {"value": 391000, "date": "2026-10-29"},
    )
    assert fall in card["lines"]
    kit.choose("confirm")
    [bill] = _bills(kit, apartment)
    assert [line["serial"] for line in bill["meters"]] == ["W-1250"]
    assert kit.store.meter(ACCOUNT, "E-392")["billed_to"] is None


def _billed_both(kit, electricity=100, water=150):
    """Both meters billed from START at the given monthly prepaid amounts, the report sent."""
    apartment = _both(kit)
    kit.store.update_apartment(
        ACCOUNT, apartment["id"], prepaid_electricity=electricity, prepaid_water=water
    )
    _bill(kit)
    kit.choose("confirm")
    return apartment


def _update(kit, meter_types=None):
    kit.model.queue(IntentResult(intent="update_bill", name="עורף", meter_types=meter_types))
    return kit.say("עדכן ושלח שוב את החשבון האחרון לדירה עורף")


def _lines(kit, apartment) -> dict:
    [bill] = _bills(kit, apartment)
    return {bill_line["type"]: bill_line for bill_line in bill["meters"]}


def test_update_applies_a_changed_prepaid_and_resends(env, ddb):
    kit = Kit()
    apartment = _billed_both(kit)
    assert len(_sent()) == 1
    kit.store.update_apartment(ACCOUNT, apartment["id"], prepaid_electricity=200)
    card = _update(kit).snapshot.card
    assert card["kind"] == "bill_update"
    shown = _text(card)
    electric = billing.allowance(200, START, "2026-10-29")
    assert f"{electric:,.2f}" in shown
    kit.choose("confirm")
    lines = _lines(kit, apartment)
    assert (lines["electricity"]["prepaid"], lines["electricity"]["allowance"]) == (200, electric)
    [bill] = _bills(kit, apartment)
    assert bill["to_pay"] == billing.sums(bill["meters"])["to_pay"]
    assert len(_sent()) == 2


def test_updating_water_leaves_the_electricity_line(env, ddb):
    kit = Kit()
    apartment = _billed_both(kit)
    kit.store.update_apartment(ACCOUNT, apartment["id"], prepaid_electricity=200, prepaid_water=50)
    _update(kit, ["water"])
    kit.choose("confirm")
    lines = _lines(kit, apartment)
    assert (lines["electricity"]["prepaid"], lines["water"]["prepaid"]) == (100, 50)


def test_update_takes_a_corrected_tariff_but_not_a_later_one(env, ddb):
    kit = Kit()
    apartment = _billed_both(kit)
    kit.tariff("2026-11-01", 0.9, 20.0)
    result = _update(kit)
    assert result.snapshot.card is None
    assert result.replies[-1].text == texts.bill_up_to_date("עורף")
    kit.tariff("2026-01-01", 0.7, 15.62)
    _update(kit)
    kit.choose("confirm")
    lines = _lines(kit, apartment)
    assert (lines["electricity"]["price"], lines["electricity"]["amount"]) == (0.7, 420.0)
    assert lines["water"]["price"] == 15.62


def test_update_with_nothing_changed_says_so(env, ddb):
    kit = Kit()
    _billed_both(kit)
    result = _update(kit)
    assert result.snapshot.card is None
    assert result.replies[-1].text == texts.bill_up_to_date("עורף")
    assert len(_sent()) == 1


def test_update_with_no_bill_says_so(env, ddb):
    kit = Kit()
    _both(kit)
    result = _update(kit)
    assert result.snapshot.card is None
    assert result.replies[-1].text == texts.no_bill_to_update("עורף", ["water", "electricity"])


def test_the_update_card_lists_the_total_and_the_old_prepaid(env, ddb):
    kit = Kit()
    apartment = _billed_both(kit)
    [before] = _bills(kit, apartment)
    kit.store.update_apartment(ACCOUNT, apartment["id"], prepaid_electricity=200)
    kit.tariff("2026-01-01", 0.7, 15.62)
    lines = _update(kit).snapshot.card["lines"]
    [after_total] = [line for line in lines if line.startswith("סה״כ")]
    assert f"{before['total']:,.2f} ₪" in after_total
    assert any(
        texts.prepaid_text(200) in line and texts.prepaid_text(100) in line for line in lines
    )


def test_updating_a_type_with_no_bill_names_it(env, ddb):
    kit = Kit()
    _both(kit)
    _bill(kit, meter_types=["electricity"])
    kit.choose("confirm")
    result = _update(kit, ["water"])
    assert result.snapshot.card is None
    assert result.replies[-1].text == texts.no_bill_to_update("עורף", ["water"])
    both = _update(kit)
    assert texts.no_bill_to_update("עורף", ["water"]) in [r.text for r in both.replies]


def test_an_update_clears_a_tariff_note_that_no_longer_holds(env, ddb):
    kit = Kit()
    apartment = _billed_both(kit)
    [bill] = _bills(kit, apartment)
    noted = [{**bill_line, "tariff_changed": True} for bill_line in bill["meters"]]
    kit.store.update_bill(ACCOUNT, apartment["id"], bill["created"], meters=noted)
    card = _update(kit).snapshot.card
    assert card["kind"] == "bill_update"
    kit.choose("confirm")
    assert [m["tariff_changed"] for m in _bills(kit, apartment)[0]["meters"]] == [False, False]


def test_a_bill_of_two_lines_shows_its_total_and_the_amount_after_the_rents_share(env, ddb):
    kit = Kit()
    apartment = _apartment(kit, [reading("2026-10-28", 1230)], [reading("2026-10-29", 392600)])
    kit.store.update_apartment(ACCOUNT, apartment["id"], prepaid_electricity=100)
    text = _text(_bill(kit).snapshot.card)
    assert "סה״כ: 854.52 ₪" in text and "אחרי ניכוי הכלול בשכירות:" in text


def test_a_bill_of_one_line_shows_only_the_amount_to_pay_under_it(env, ddb):
    """The line already shows its amount and its charge after the prepaid allowance, so a total
    and an amount due would repeat them."""
    kit = Kit()
    apartment = _apartment(kit, electricity_readings=[reading("2026-10-29", 392600)])
    kit.store.update_apartment(ACCOUNT, apartment["id"], prepaid_electricity=100)
    card = _bill(kit, meter_types=["electricity"]).snapshot.card
    assert not any(line.startswith(("סה״כ", "אחרי ניכוי")) for line in card["lines"])
    assert card["lines"][-1].startswith("לתשלום:")
    result = kit.choose("confirm")
    [bill] = _bills(kit, apartment)
    assert result.replies[0].text == (
        f"החשבון של הגפן 7 / עורף נשמר. {texts.bill_to_pay_line(bill['due'], bill['to_pay'])}"
    )


def test_a_saved_bill_with_no_price_says_its_amount_waits_for_tariffs(env, ddb):
    kit = Kit()
    apartment = _apartment(kit, [reading("2026-10-28", 1230)], priced=False)
    _bill(kit, meter_types=["water"])
    result = kit.choose("confirm")
    assert result.replies[0].text == (
        "החשבון של הגפן 7 / עורף נשמר. הסכום לתשלום יחושב כשיוזנו התעריפים."
    )
    assert [m["serial"] for m in _bills(kit, apartment)[0]["meters"]] == ["W-1250"]
