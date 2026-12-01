"""Scheduled handler that emails each owner, on the reminder's day of the month, the apartments
that wait for a reading or a bill.

A daily schedule invokes it; it acts only on the day common.reminder.due_today names, from the
config's reminder_days_before_month_end, unless the event holds {"force": true}, which a hand-run
test on a stack sends. An owner with nothing to be told gets no email. One owner's failure is
logged and the run goes on to the next owner; once every owner is tried, the run fails naming
each account that failed, so the failure shows in the function's errors. The template turns off
retries of the run, since a retry would mail again the owners already sent.
"""

from common import config, dates, reminder, texts
from common.log import get_logger
from common.notify import Mailer
from common.store import Store

logger = get_logger(__name__)


def handler(event, context):
    today = dates.today()
    # The scheduled event is empty; only a hand-run test sends force.
    forced = event.get("force") is True
    days_before = config.load()["reminder_days_before_month_end"]
    if not forced and not reminder.due_today(today, days_before):
        logger.info("reminder not due today=%s", today)
        return
    store = Store.from_env()
    mailer = Mailer.from_env()
    failed = []
    for account in store.accounts():
        try:
            lines = reminder.lines(store, account, today)
            if lines:
                mailer.send_text(account, texts.reminder_subject(), texts.reminder_email(lines))
        except Exception:
            logger.exception("sending the month-end reminder failed account=%s", account)
            failed.append(account)
    if failed:
        raise RuntimeError(f"the month-end reminder failed for {', '.join(failed)}")
