"""The previous request in the classifier's context: a typed request's classification is stored
on its message, and the next typed message with no card waiting is classified with it, so a
follow-up that only narrows it ("רק בדירה הקדמית") can repeat it."""

from datetime import timedelta

from engine_kit import Kit, edit, reading

from common import texts
from common.model import IntentResult

LISTED = IntentResult(intent="list_readings", name="לאונר 18")


def _setup(kit):
    apartment = kit.apartment("קדמית", "לאונר 18")
    kit.meter(apartment, "E-1", "electricity", [reading("2026-09-01", 500)])


def _context_after(kit, first: IntentResult, first_text: str) -> str:
    kit.model.queue(first)
    kit.say(first_text)
    kit.model.queue(IntentResult(intent="unknown"))
    kit.say("רק בדירה הקדמית")
    _, context = kit.model.classified[-1]
    return context


def test_the_next_message_is_classified_with_the_previous_request(env, ddb):
    kit = Kit()
    _setup(kit)
    context = _context_after(kit, LISTED, "הצג את כל הקריאות בלאונר 18")
    assert texts.previous_request("הצג את כל הקריאות בלאונר 18", LISTED) in context


def test_a_message_that_was_no_request_leaves_no_previous_request(env, ddb):
    kit = Kit()
    _setup(kit)
    context = _context_after(kit, edit(None, "5"), "5")
    assert texts.PREVIOUS_TITLE not in context


def test_a_request_of_an_earlier_day_is_not_shown(env, ddb):
    kit = Kit()
    _setup(kit)
    kit.model.queue(LISTED)
    kit.say("הצג את כל הקריאות בלאונר 18")
    kit.today += timedelta(days=1)
    kit.model.queue(IntentResult(intent="unknown"))
    kit.say("רק בדירה הקדמית")
    _, context = kit.model.classified[-1]
    assert texts.PREVIOUS_TITLE not in context


def test_a_vacant_request_is_not_followed(env, ddb):
    """Marking vacant writes at once, so a question after it must never repeat it."""
    kit = Kit()
    _setup(kit)
    context = _context_after(kit, IntentResult(intent="vacant", name="קדמית"), "קדמית ריקה")
    assert texts.PREVIOUS_TITLE not in context
