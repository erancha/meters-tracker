"""The bill report: when the owner is emailed, once per bill after it is saved and fully priced,
what the attached PDF says, and how a failed send is marked on its bill and sent again. Each test
drives the engine and reads the raw message SES received, so the PDF checked is the one the
owner gets."""

import email
from datetime import date
from email import policy
from io import BytesIO

import boto3
from conftest import REGION, SES_SENDER
from engine_kit import ACCOUNT, Kit, electricity, reading
from moto.core import DEFAULT_ACCOUNT_ID
from moto.ses.models import ses_backends
from pypdf import PdfReader

from common import texts
from common.access import DELEGATE, User
from common.model import IntentResult

START = "2026-09-01"
END = "2026-10-29"
SUBJECT = "[הגפן 7 / עורף] קריאות מונים"
# The property, apartment and span every report line of the apartment's bill names.
SPAN = ("הגפן 7", "עורף", date(2026, 9, 1), date(2026, 10, 29))


def _sent():
    return ses_backends[DEFAULT_ACCOUNT_ID][REGION].sent_messages


def _messages():
    return [email.message_from_string(m.raw_data, policy=policy.default) for m in _sent()]


def _pdf_text(message) -> str:
    [attachment] = message.iter_attachments()
    assert attachment.get_content_type() == "application/pdf"
    return PdfReader(BytesIO(attachment.get_content())).pages[0].extract_text()


def _body(message) -> str:
    return message.get_body(("plain",)).get_content()


def _apartment(kit, priced=True):
    """An apartment whose electricity meter was read 392,000 on START and 392,600 on END, and
    whose water meter 1,200 on START and 1,230 on 28/10, priced unless priced is False."""
    apartment = kit.apartment()
    if priced:
        kit.tariff("2026-01-01", 0.6432, 15.62)
    kit.meter(
        apartment,
        "E-392",
        "electricity",
        [reading(START, 392000), reading(END, 392600)],
        display_choice=0,
    )
    kit.meter(apartment, "W-1250", "water", [reading(START, 1200), reading("2026-10-28", 1230)])
    return apartment


def _bill(kit, **fields):
    """Asks for the apartment's bill and confirms it; the confirming turn's result."""
    kit.model.queue(IntentResult(intent="bill", name="עורף", **fields))
    kit.say("סכם את הצריכה לדירה עורף")
    return kit.choose("confirm")


def _bills(kit):
    [apartment] = kit.store.apartments(ACCOUNT)
    return kit.store.bills(ACCOUNT, apartment["id"])


def test_a_saved_and_priced_bill_mails_the_owner_one_pdf(env, ddb):
    kit = Kit()
    _apartment(kit)
    _bill(kit)
    [sent] = _sent()
    assert sent.destinations == [ACCOUNT]
    assert sent.raw_data.isascii()
    [message] = _messages()
    assert message["From"] == SES_SENDER
    assert message["Subject"] == SUBJECT
    assert 'dir="rtl"' in message.get_body(("html",)).get_content()


def test_a_reading_sends_nothing(env, ddb):
    kit = Kit(today=date(2026, 10, 5))
    _apartment(kit)
    kit.send_photo(electricity(392300, 392302))
    kit.choose("confirm")
    assert _sent() == []


def test_the_report_shows_each_meters_figures_and_the_total(env, ddb):
    """Electricity: 600 units at 0.6432 is 385.92. Water: 30 units at 15.62 is 468.60."""
    kit = Kit()
    _apartment(kit)
    _bill(kit)
    [message] = _messages()
    text = _pdf_text(message)
    for expected in (
        "הגפן",
        "עורף",
        "01/09/2026",
        "29/10/2026",
        "E-392",
        "392,000",
        "392,600",
        "600",
        "0.6432",
        "385.92",
        "W-1250",
        "1,200",
        "1,230",
        "15.62",
        "468.60",
        "854.52",
        "קריאת סוף",
    ):
        assert expected in text
    assert "854.52" in _body(message)
    assert _bills(kit)[0]["report_sent_at"] is not None


def test_the_report_shows_each_allowance_and_the_rounded_amount(env, ddb):
    kit = Kit()
    apartment = _apartment(kit)
    kit.store.update_apartment(ACCOUNT, apartment["id"], prepaid_electricity=100, prepaid_water=150)
    _bill(kit)
    [bill] = _bills(kit)
    [message] = _messages()
    text = _pdf_text(message)
    for label in texts.REPORT_PREPAID_ROWS:
        assert label in text
    for bill_line in bill["meters"]:
        assert f"{bill_line['allowance']:,.2f}" in text
    assert f"{bill['due']:,.2f}" in text
    assert "לתשלום" in text
    assert f"{bill['to_pay']:,}" in text
    assert texts.bill_to_pay_line(bill["due"], bill["to_pay"]) in _body(message)


def test_a_report_with_no_prepaid_has_no_allowance_rows(env, ddb):
    kit = Kit()
    _apartment(kit)
    _bill(kit)
    [message] = _messages()
    text = _pdf_text(message)
    assert all(label not in text for label in texts.REPORT_PREPAID_ROWS)
    assert "850 :לתשלום" in text
    assert texts.bill_to_pay_line(854.52, 850) in _body(message)


def test_a_tariff_change_inside_the_stretch_is_named(env, ddb):
    kit = Kit()
    _apartment(kit)
    kit.tariff("2026-10-01", 0.7, 16)
    _bill(kit, meter_types=["water"])
    [message] = _messages()
    assert texts.tariff_changed_note("water") in _pdf_text(message)


def test_an_unpriced_bill_is_held_with_what_it_lacks(env, ddb, caplog):
    kit = Kit()
    _apartment(kit, priced=False)
    result = _bill(kit, meter_types=["water"])
    assert _sent() == []
    gaps = [texts.report_gap("water")]
    held = texts.report_held("הגפן 7", "עורף", date(2026, 9, 1), date(2026, 10, 28), gaps)
    assert held in [r.text for r in result.replies]
    assert "bill report held" in caplog.text


def test_a_sent_report_adds_a_line_naming_the_address(env, ddb):
    kit = Kit()
    _apartment(kit)
    result = _bill(kit)
    assert result.replies[-1].text == texts.report_sent(*SPAN, ACCOUNT)


def test_failed_send_is_logged_without_failing_the_turn(env, ddb, caplog):
    kit = Kit()
    _apartment(kit)
    boto3.client("ses", region_name=REGION).delete_identity(Identity=SES_SENDER)
    result = _bill(kit)
    [bill] = _bills(kit)
    assert bill["report_failed"] is True and bill["report_sent_at"] is None
    assert result.replies[-1].text == texts.report_failed(*SPAN, ACCOUNT)
    assert _sent() == []
    assert "sending a bill report failed" in caplog.text


def test_a_failed_report_reaches_both_chats_and_goes_out_on_the_next_days_load(env, ddb):
    helper = User(email="helper@x.com", account=ACCOUNT, role=DELEGATE)
    kit = Kit(user=helper)
    _apartment(kit)
    ses = boto3.client("ses", region_name=REGION)
    ses.delete_identity(Identity=SES_SENDER)
    result = _bill(kit)
    failed = texts.report_failed(*SPAN, ACCOUNT)
    assert result.replies[-1].text == failed
    owner = [m["text"] for m in kit.store.messages(ACCOUNT, "2026-10-29")]
    assert failed in owner
    ses.verify_email_identity(EmailAddress=SES_SENDER)
    kit.today = date(2026, 10, 30)
    messages, _ = kit.engine.load(helper)
    assert texts.report_sent(*SPAN, ACCOUNT) in [m["text"] for m in messages]
    assert len(_sent()) == 1
    assert "report_failed" not in _bills(kit)[0]
    kit.engine.load(helper, "2026-10-30")
    assert len(_sent()) == 1


RESEND = IntentResult(intent="resend_reports")
VERIFIED_NOW = "אימתתי את כתובת המייל שלי."


def _failed_report(kit):
    """Saves a bill while SES refuses the send, then lets SES accept it again; the owner's
    address is verified only when the test says so."""
    _apartment(kit)
    ses = boto3.client("ses", region_name=REGION)
    ses.delete_identity(Identity=SES_SENDER)
    _bill(kit)
    ses.verify_email_identity(EmailAddress=SES_SENDER)
    return ses


def test_a_message_that_the_address_is_verified_sends_the_failed_report_at_once(env, ddb):
    kit = Kit()
    ses = _failed_report(kit)
    ses.verify_email_identity(EmailAddress=ACCOUNT)
    kit.model.queue(RESEND)
    result = kit.say(VERIFIED_NOW)
    assert [r.text for r in result.replies] == [texts.report_sent(*SPAN, ACCOUNT)]
    assert len(_sent()) == 1
    assert "report_failed" not in _bills(kit)[0]


def test_asking_to_resend_with_the_address_still_unverified_names_it_and_sends_nothing(env, ddb):
    kit = Kit()
    _failed_report(kit)
    kit.model.queue(RESEND)
    result = kit.say(VERIFIED_NOW)
    assert [r.text for r in result.replies] == [texts.address_unverified(ACCOUNT)]
    assert _sent() == []
    assert _bills(kit)[0]["report_failed"] is True


def test_asking_to_resend_with_no_failed_report_says_there_is_nothing_to_send(env, ddb):
    kit = Kit([RESEND])
    result = kit.say(VERIFIED_NOW)
    assert [r.text for r in result.replies] == [texts.no_failed_reports()]


def test_asking_to_resend_while_a_card_is_shown_answers_and_shows_the_card_again(env, ddb):
    kit = Kit()
    ses = _failed_report(kit)
    ses.verify_email_identity(EmailAddress=ACCOUNT)
    kit.send_photo(electricity())
    card = kit.card()
    kit.model.queue(RESEND)
    result = kit.say(VERIFIED_NOW)
    assert result.replies[0].text == texts.report_sent(*SPAN, ACCOUNT)
    assert result.replies[-1].card == card
    assert len(_sent()) == 1


def test_a_struck_amount_leaves_its_separators_bare_so_its_digits_stay_in_order():
    """A stroke after "." or "," makes the separator no longer one between two digits, so a
    right-to-left line splits the number and swaps its halves (384.43 read as 43.384)."""
    struck = texts.struck("1,384.43 ₪")
    assert struck.replace("̶", "") == "1,384.43 ₪"
    for separator in ",.":
        assert f"{separator}̶" not in struck
    assert struck.count("̶") == len("1384.43 ₪".replace(".", ""))


def test_a_report_of_one_line_has_no_total_or_amount_after_the_rents_share(env, ddb):
    kit = Kit()
    apartment = _apartment(kit)
    kit.store.update_apartment(ACCOUNT, apartment["id"], prepaid_electricity=100)
    _bill(kit, meter_types=["electricity"])
    [message] = _messages()
    text = _pdf_text(message)
    assert "סה״כ" not in text and "אחרי ניכוי" not in text
    assert "לתשלום" in text
    assert all(label in text for label in texts.REPORT_PREPAID_ROWS)


def test_a_report_of_two_lines_has_its_total(env, ddb):
    kit = Kit()
    _apartment(kit)
    _bill(kit)
    [message] = _messages()
    assert "854.52" in _pdf_text(message) and "סה״כ" in _pdf_text(message)
