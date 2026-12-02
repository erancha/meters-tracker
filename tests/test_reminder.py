"""The month-end reminder: the day it acts on, the apartments it lists for each owner, and the
handler that emails each owner who has any."""

import email
from datetime import date
from email import policy

import pytest
from conftest import REGION
from engine_kit import ACCOUNT, Kit, reading
from moto.core import DEFAULT_ACCOUNT_ID
from moto.ses.models import ses_backends

from common import dates, reminder, texts
from common.access import DELEGATE, OWNER
from handlers import reminder as reminder_handler

TODAY = date(2026, 11, 30)


def _sent():
    return ses_backends[DEFAULT_ACCOUNT_ID][REGION].sent_messages


def _apartment(kit, latest, hint_months=2, **fields):
    """An apartment whose electricity meter was read on 01/06 and last on latest, never billed."""
    apartment = kit.apartment(hint_months=hint_months)
    kit.meter(
        apartment, "E-392", "electricity", [reading("2026-06-01", 1000), reading(latest, 1500)]
    )
    if fields:
        kit.store.update_apartment(ACCOUNT, apartment["id"], **fields)
    return apartment


@pytest.mark.parametrize(
    ("today", "days_before", "due"),
    [
        (date(2026, 11, 30), 0, True),
        (date(2026, 11, 29), 0, False),
        (date(2026, 2, 28), 0, True),
        (date(2026, 11, 23), 7, True),
        (date(2026, 11, 30), 7, False),
    ],
)
def test_due_today_last_day_and_days_before(today, days_before, due):
    assert reminder.due_today(today, days_before) is due


def test_no_reading_past_hint_listed(env, ddb):
    kit = Kit(today=TODAY)
    _apartment(kit, "2026-09-29")
    assert reminder.lines(kit.store, ACCOUNT, TODAY) == [
        texts.reminder_no_reading("הגפן 7", "עורף", date(2026, 9, 29))
    ]


def test_reading_exactly_the_hint_ago_listed(env, ddb):
    kit = Kit(today=TODAY)
    _apartment(kit, "2026-09-30")
    assert reminder.lines(kit.store, ACCOUNT, TODAY) == [
        texts.reminder_no_reading("הגפן 7", "עורף", date(2026, 9, 30))
    ]


def test_reading_within_hint_not_listed(env, ddb):
    kit = Kit(today=TODAY)
    _apartment(kit, "2026-10-01")
    assert reminder.lines(kit.store, ACCOUNT, TODAY) == []


def test_declined_and_unbilled_listed(env, ddb):
    kit = Kit(today=TODAY)
    _apartment(kit, "2026-11-20", bill_declined_on="2026-11-20")
    assert reminder.lines(kit.store, ACCOUNT, TODAY) == [
        texts.reminder_declined("הגפן 7", "עורף", "electricity", "E-392", date(2026, 6, 1)),
        texts.REMINDER_BILL_HINT,
    ]


def test_declined_then_billed_after_not_listed(env, ddb):
    kit = Kit(today=TODAY)
    _apartment(kit, "2026-11-20", bill_declined_on="2026-11-10")
    kit.store.update_meter(ACCOUNT, "E-392", billed_to="2026-11-20#2026-11-20T08:00:00")
    assert reminder.lines(kit.store, ACCOUNT, TODAY) == []


def test_vacant_not_listed(env, ddb):
    kit = Kit(today=TODAY)
    _apartment(kit, "2026-08-01", vacant=True, bill_declined_on="2026-08-01")
    assert reminder.lines(kit.store, ACCOUNT, TODAY) == []


def test_accounts_lists_owner_rows_only(store):
    store.access_put_if_absent("b@x.com", "b@x.com", OWNER)
    store.access_put_if_absent("a@x.com", "a@x.com", OWNER)
    store.access_put_if_absent("helper@x.com", "a@x.com", DELEGATE)
    assert store.accounts() == ["a@x.com", "b@x.com"]


def _run(monkeypatch, event, today=TODAY):
    monkeypatch.setattr(dates, "today", lambda: today)
    reminder_handler.handler(event, None)


def test_empty_sends_nothing(env, ddb, monkeypatch):
    kit = Kit(today=TODAY)
    kit.store.access_put_if_absent(ACCOUNT, ACCOUNT, OWNER)
    _apartment(kit, "2026-11-20")
    _run(monkeypatch, {"force": True})
    assert _sent() == []


def test_owner_with_lines_gets_one_email(env, ddb, monkeypatch):
    kit = Kit(today=TODAY)
    kit.store.access_put_if_absent(ACCOUNT, ACCOUNT, OWNER)
    _apartment(kit, "2026-09-01")
    _run(monkeypatch, {})
    [sent] = _sent()
    assert sent.destinations == [ACCOUNT]
    message = email.message_from_string(sent.raw_data, policy=policy.default)
    assert message["Subject"] == texts.reminder_subject()
    body = message.get_body(("plain",)).get_content().rstrip("\n")
    assert body == texts.reminder_email(
        [texts.reminder_no_reading("הגפן 7", "עורף", date(2026, 9, 1))]
    )
    # Only an unread apartment: there is nothing to bill, so the email offers no bill.
    assert "חשבון" not in body.splitlines()[-1]


def test_other_days_send_nothing_unless_forced(env, ddb, monkeypatch):
    kit = Kit(today=TODAY)
    kit.store.access_put_if_absent(ACCOUNT, ACCOUNT, OWNER)
    _apartment(kit, "2026-09-01")
    _run(monkeypatch, {}, today=date(2026, 11, 29))
    assert _sent() == []
    _run(monkeypatch, {"force": True}, today=date(2026, 11, 29))
    assert len(_sent()) == 1


def test_one_owners_failure_mails_the_rest_then_fails_the_run(env, ddb, monkeypatch):
    kit = Kit(today=TODAY)
    kit.store.access_put_if_absent("broken@x.com", "broken@x.com", OWNER)
    kit.store.access_put_if_absent(ACCOUNT, ACCOUNT, OWNER)
    _apartment(kit, "2026-09-01")
    listed = reminder.lines

    def failing_for_broken(store, account, today):
        if account == "broken@x.com":
            raise RuntimeError("broken account")
        return listed(store, account, today)

    monkeypatch.setattr(reminder, "lines", failing_for_broken)
    with pytest.raises(RuntimeError, match="broken@x.com") as failed:
        _run(monkeypatch, {})
    assert ACCOUNT not in str(failed.value)
    assert [sent.destinations for sent in _sent()] == [[ACCOUNT]]
