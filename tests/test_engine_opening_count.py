"""The first load of a new day, the first visit's after its welcome, opens with a question for
the readings count of the last seven days, today included, and its reply: over the whole account
for the owner and a delegate alike, over every account for the admin; once a day, and never on an
earlier day or for an account with no apartments."""

from datetime import date

from engine_kit import ACCOUNT, ADMIN, Kit, reading

from common import texts
from common.access import DELEGATE, OWNER, User
from common.model import IntentResult

# The kit's first day, then the new day whose first load opens with the count.
FIRST_DAY, NEW_DAY = date(2026, 10, 29), date(2026, 10, 30)
START = date(2026, 10, 24)
HELPER = User(email="helper@x.com", account=ACCOUNT, role=DELEGATE)


def _by(day, value, person):
    return {**reading(day, value), "recorded_by": person}


def _texts_of_new_day(kit) -> list[str]:
    """The messages of the first load of NEW_DAY, after a message on the day before."""
    kit.model.queue(IntentResult(intent="unknown"))
    kit.say("שלום")
    kit.today = NEW_DAY
    messages, _ = kit.engine.load(kit.user)
    return [m["text"] for m in messages]


def _seeded(kit):
    kit.meter(
        kit.apartment(hint_months=24),
        "W-1",
        "water",
        [
            _by("2026-10-23", 1, ACCOUNT),
            _by("2026-10-24", 2, "dana@x.com"),
            _by("2026-10-30", 3, ACCOUNT),
        ],
    )


def _expected(lines, total) -> list[str]:
    """The question and the reply that open a day."""
    return [texts.opening_question(7), "\n".join([texts.opening_header(7, total), *lines])]


def test_the_new_day_opens_with_the_last_seven_days_count(env, ddb):
    kit = Kit()
    _seeded(kit)
    assert _texts_of_new_day(kit) == _expected(
        [
            *texts.per_day_lines(NEW_DAY, 1, [(ACCOUNT, 1)]),
            *texts.per_day_lines(START, 1, [("dana@x.com", 1)]),
        ],
        2,
    )


def test_the_count_is_written_once_a_day(env, ddb):
    kit = Kit()
    _seeded(kit)
    first = _texts_of_new_day(kit)
    messages, _ = kit.engine.load(kit.user)
    assert [m["text"] for m in messages] == first


def test_the_first_visit_opens_with_the_welcome_then_the_count(env, ddb):
    kit = Kit()
    _seeded(kit)
    messages, _ = kit.engine.load(kit.user)
    lines = [
        *texts.per_day_lines(START, 1, [("dana@x.com", 1)]),
        *texts.per_day_lines(date(2026, 10, 23), 1, [(ACCOUNT, 1)]),
    ]
    assert [m["text"] for m in messages] == [texts.welcome(OWNER, ACCOUNT), *_expected(lines, 2)]


def test_the_admins_first_visit_opens_with_every_account(env, ddb):
    admin = Kit(user=ADMIN)
    admin.store.access_put_if_absent("a@x.com", "a@x.com", OWNER)
    owner = Kit(user=User(email="a@x.com", account="a@x.com", role=OWNER), store=admin.store)
    owner.meter(owner.apartment(), "W-1", "water", [_by("2026-10-25", 1, "a@x.com")])
    messages, _ = admin.engine.load(admin.user)
    day_lines = texts.per_day_lines(date(2026, 10, 25), 1, [("a@x.com", 1)])
    header = texts.per_day_account_header("a@x.com", 1)
    opening = "\n".join([texts.opening_header(7, 1), "", header, *day_lines])
    assert [m["text"] for m in messages] == [texts.admin_only(), texts.opening_question(7), opening]


def test_an_earlier_day_gets_no_count(env, ddb):
    kit = Kit()
    _seeded(kit)
    _texts_of_new_day(kit)
    earlier, _ = kit.engine.load(kit.user, FIRST_DAY.isoformat())
    assert [m["role"] for m in earlier] == ["user", "assistant"]


def test_no_readings_in_the_seven_days_still_opens_with_the_count(env, ddb):
    kit = Kit()
    kit.apartment()
    assert _texts_of_new_day(kit) == _expected([], 0)


def test_an_account_with_no_apartments_gets_no_count(env, ddb):
    assert _texts_of_new_day(Kit()) == []


def test_a_delegate_opens_with_everyone_in_the_account(env, ddb):
    owner = Kit()
    _seeded(owner)
    helper = Kit(user=HELPER, store=owner.store)
    assert _texts_of_new_day(helper) == _texts_of_new_day(owner)


def test_the_admin_opens_with_every_account_and_nothing_else(env, ddb):
    admin = Kit(user=ADMIN)
    # The admin's own account holds a meter unbilled past its hint, whose reminder stays unsent.
    admin.meter(admin.apartment(hint_months=1), "W-0", "water", [_by("2026-08-01", 1, ADMIN.email)])
    for address in ("a@x.com", "b@x.com"):
        admin.store.access_put_if_absent(address, address, OWNER)
        owner = Kit(user=User(email=address, account=address, role=OWNER), store=admin.store)
        owner.meter(owner.apartment(), "W-1", "water", [_by("2026-10-25", 1, address)])
    lines = [texts.opening_header(7, 2)]
    for address in ("a@x.com", "b@x.com"):
        day_lines = texts.per_day_lines(date(2026, 10, 25), 1, [(address, 1)])
        lines.extend(["", texts.per_day_account_header(address, 1), *day_lines])
    assert _texts_of_new_day(admin) == [texts.opening_question(7), "\n".join(lines)]


def test_a_follow_up_to_the_opening_is_classified_with_its_question(env, ddb):
    kit = Kit()
    _seeded(kit)
    _texts_of_new_day(kit)
    kit.model.queue(IntentResult(intent="unknown"))
    kit.say("ובחודשיים האחרונים?")
    _, context = kit.model.classified[-1]
    asked = IntentResult(
        intent="readings_per_day", start_date=START.isoformat(), end_date=NEW_DAY.isoformat()
    )
    assert texts.previous_request(texts.opening_question(7), asked) in context
