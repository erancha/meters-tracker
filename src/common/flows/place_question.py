"""Place question flow: a request whose apartment matches none or several, held as a card that asks
which, with a button per candidate place, so a tap or a typed name completes the request.

The item's data holds the request as the model classified it, the candidate places as the owner
names them ("property / apartment", with the owner's address before them for the admin), the name
that matched none, and whether every apartment is an answer, as for the readings list. The answer
sets the request's name and sends it on as the message would have gone; a typed name that names
no candidate asks again, and the admin's typed name goes to the request, which looks it up in
every account. Like the question flow, at most one waits, it comes first in the queue, and a
newer card drops it. It holds no record: the request resolves its apartment again from a fresh
read once answered.

- with_apartment: runs a request on the one apartment its name records, else asks which
- start / ask_among / answer: the card, over the user's apartments or over places already
  named, and its answer
"""

from common import account, texts
from common.flows import (
    AWAITING,
    PLACE,
    Reply,
    ask,
    decide,
    drop,
    make_card,
    new_item,
    not_understood,
)
from common.model import IntentResult

KIND = PLACE
ASK = "which"
ALL = "all"


def _option(index: int) -> str:
    return f"place_{index}"


def card(item) -> dict:
    data = item["data"]
    places = data["places"]
    options = [_option(i) for i in range(len(places))] + ([ALL] if data["allow_all"] else [])
    labels = {_option(i): name for i, name in enumerate(places)}
    return make_card(item, KIND, (texts.which_place(data["unknown"]), []), options, labels)


def form(item) -> dict:
    return {"apartment": None}


def default_field(item) -> str:
    return "apartment"


def refresh(engine, user, item):
    """Holds no record."""


def start(engine, user, intent: IntentResult, candidates: list[dict], unknown, allow_all: bool):
    """Shows the card asking which apartment the request means, with a button per apartment
    of candidates (apartments of the user's account) and, when allow_all, one for all of them;
    unknown is the name that matched no apartment, None when it matched several."""
    state = account.load(engine.store, user.account, user.role)
    places = [account.place_name(state, a) for a in candidates]
    return ask_among(engine, user, intent, places, unknown, allow_all)


def ask_among(engine, user, intent: IntentResult, places: list[str], unknown, allow_all: bool):
    """Shows the card asking which place the request means, with a button per name in places
    (each as the request's name would record it), replacing any place question already waiting;
    unknown and allow_all as for start."""
    data = {
        "intent": intent.model_dump(),
        "places": sorted(places),
        "unknown": unknown,
        "allow_all": allow_all,
    }
    item = new_item(engine.stamp(), KIND, AWAITING, ASK, data)
    replaced = [i for i in engine.store.pending(user.email) if i["kind"] == KIND]
    shown = ask(engine, user, item, ASK, card)
    for old in replaced:
        drop(engine, user, old, [])
    return shown


def with_apartment(engine, user, intent: IntentResult, act) -> list[Reply]:
    """act on the one apartment intent's name records, or on the only apartment when it names
    none; otherwise asks which, among the apartments it records or else all of them."""
    state = account.load(engine.store, user.account, user.role)
    if not state.apartments:
        return [Reply(texts.no_apartments())]
    if intent.name is None and len(state.apartments) == 1:
        return act(state.apartments[0])
    matches = [] if intent.name is None else account.places_named(state, intent.name)
    if len(matches) == 1:
        return act(matches[0])
    unknown = None if matches or intent.name is None else intent.name
    return start(engine, user, intent, matches or state.apartments, unknown, allow_all=False)


def _typed_name(item, key, intent) -> str | None:
    """The name a typed answer gives: an edit's one value, a button name the labels do not hold
    as written (the apartment's name without its property), or the held request retyped with a
    name; None for any other answer."""
    if key == "edit" and len(intent.operations) == 1:
        return intent.operations[0].value
    if key in ("choose_option", item["data"]["intent"]["intent"]):
        return intent.name
    return None


def _named(engine, user, item, typed: str) -> str | None:
    """The candidate place typed names, or None when it names no single one."""
    state = account.load(engine.store, user.account, user.role)
    places = item["data"]["places"]
    found = {account.place_name(state, a) for a in account.places_named(state, typed)}
    chosen = [p for p in places if p in found]
    return chosen[0] if len(chosen) == 1 else None


def answer(engine, user, item, action) -> list[Reply]:
    key, intent = decide(engine, item, action)
    data = item["data"]
    if key == "reject":
        return drop(engine, user, item, [Reply(texts.question_cancelled())])
    if key == ALL and data["allow_all"]:
        name = None
    elif key.startswith("place_"):
        name = data["places"][int(key.removeprefix("place_"))]
    else:
        typed = None if intent is None else _typed_name(item, key, intent)
        if typed is None:
            name = None
        elif user.admin:
            # The admin's places span every account, which the request itself searches.
            name = typed
        else:
            name = _named(engine, user, item, typed)
        if name is None:
            return not_understood(card(item), key)
    drop(engine, user, item, [])
    return engine.request(user, IntentResult(**{**data["intent"], "name": name}))
