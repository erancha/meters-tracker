"""A delegate's requests that change what someone else added: cancelling or updating a bill and
marking an apartment vacant get the owner-only reply and change nothing."""

import pytest
from engine_kit import ACCOUNT, Kit, reading

from common import texts
from common.access import DELEGATE, User
from common.model import IntentResult

HELPER = User(email="helper@x.com", account=ACCOUNT, role=DELEGATE)


@pytest.mark.parametrize("intent", ["cancel_bill", "update_bill", "vacant"])
def test_a_delegate_is_refused_changing_a_bill_or_an_apartment(env, ddb, intent):
    owner = Kit()
    apartment = owner.apartment()
    owner.meter(apartment, "W-1", "water", [reading("2026-10-28", 10)])
    helper = Kit(user=HELPER, store=owner.store)
    helper.model.queue(IntentResult(intent=intent, name=apartment["name"]))
    result = helper.say("בקשה")
    assert [r.text for r in result.replies] == [texts.owner_only()]
    assert result.snapshot.card is None
    assert owner.store.apartments(ACCOUNT)[0]["vacant"] is False
