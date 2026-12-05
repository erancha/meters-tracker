"""The conversation's shared vocabulary and the helpers every flow uses.

A flow is a small state machine persisted as a pending item: {seq, kind, status, step, version,
data}. seq orders the queue of pending items and doubles as the reading's seq once one is saved;
kind names the flow module; status is "reading" while the model reads the photo, "awaiting" while a
card waits for the user, "parked" while a bill waits for a meter's newer reading and shows no card,
"standby" while a card waits that shows, and takes typed text, only when no card awaits; step is the
state within the flow; version grows every time the item shows a card or a choice claims it, so a
choice names the exact card it answers; data holds the flow's accumulated answers, enough to render
its card without another store read.

Every flow module offers form(item), the fields a typed edit may change with their current values,
in the order edits apply, None for a field not answered yet, and default_field(item), the field a
bare input fills, or None when there is none. A flow with fields also has edit(engine, user, item,
field, value), which changes one of them, and after_edit(engine, user, item), which shows the card
the edits lead to. A question card is a form whose asked field is empty, so its typed answer is an
edit too. A card that asked for one of its fields again, after a missing or unfitting value, holds
that field as asked until it is shown anew or a refresh moves it to another step, and a bare input
fills it in place of the default.

An item holds copies of saved records, which go stale when a correction lands, so every flow module
also offers refresh(engine, user, item), which re-reads them into the item in memory and may move
it to another step or kind. It raises CardGone when no card can stand on the records any more.

Building blocks:
- Action / Choice / Reply / Snapshot / TurnResult: what a turn takes and returns
- new_item / make_card / ask / drop / decide: a new pending item, card rendering, the pending
  write, reading a choice or text
- tag_photo: the reading field on a photo's message, kept current by ask and drop
- classify_context / form_context / listed_fields / message_context: what the classifier is given
  with typed text (a card's text, the saved record it asks about, its fields, asked field and
  buttons, then the previous request or the waiting cards and dropped photos)
- ask_back / not_understood: the reply to a message that is no change the app can make, with no
  card or on one; never a bare "not understood", always what can be done or a question
- on_card / apply_edits: what tells a card's operation from a saved record's,
  and the one path of a typed edit on a card, whatever the flow and the step
- propose / edit_read / choose_position: the value a photo proposes and the changes to what the
  photo read
- save_reading / end_vacancy / summary / price_on: the reading record, the vacant mark a saved
  reading clears, the reply that follows a save, and the price it is charged at
- add_failed_photos / failed_photos / failure_record: the photos the model failed on, each once,
  recorded with the reading
- known_meter / live_apartment: the records a refresh re-reads a card from
- dated_rows: card rows with parsed dates
"""

import copy
from dataclasses import dataclass

from common import account, billing, corrections, texts
from common.dates import parse_iso
from common.fields import (
    DISPLAY_POSITIONS,
    FIELDS,
    InvalidValue,
    UnknownField,
    UnknownTarget,
    field_for,
    parse,
)
from common.model import IntentResult

READING = "reading"
AWAITING = "awaiting"
PARKED = "parked"
STANDBY = "standby"
POSITIONS = DISPLAY_POSITIONS
FAILURE_FIELDS = ("failed_photos", "model")
# The flows a meter photo's pending item passes through.
READING_KINDS = ("meter_photo", "link_meter")
# The meter photo's step asking which of the numbers listed on the meter is its serial; a link
# saved meanwhile may settle it.
SERIAL_CHOICE = "serial_choice"
# The target of an edit on the card on screen.
CARD_TARGET = "card"
# The item key holding the field a card asked for again; absent while it asks for none.
ASKED = "asked"
# The kind of the question flow's item, which a newer card replaces.
QUESTION = "question"
# The kind of the place question flow's item, which a newer card replaces too.
PLACE = "place"
# The kinds that ask about the message just sent, so a newer card drops a waiting one.
ASKING_KINDS = (QUESTION, PLACE)
# The intents answered the same on any card or none, since none of them changes anything.
ASK_BACK_INTENTS = ("how_to", "which", "not_offered")


class AlreadyHandled(Exception):
    """A choice names a card its pending item no longer shows, or an option that card lacks; or
    a retry names a message that is not marked failed."""


class MessageFailed(Exception):
    """Handling a stored text or photo failed, so the message is marked failed and can be
    retried. The original exception is the cause."""


class CardGone(Exception):
    """A waiting card's records can no longer carry it; text tells the person why."""

    def __init__(self, text: str):
        super().__init__(text)
        self.text = text


@dataclass
class Choice:
    pending: str
    version: int
    option: str


@dataclass
class Action:
    text: str | None = None
    image: bytes | None = None
    media_type: str | None = None
    note: str | None = None
    # The day a photo was taken, YYYY-MM-DD, as the browser read it from the photo's metadata.
    taken_on: str | None = None
    choice: Choice | None = None
    retry: str | None = None
    # What the model made of text; the engine sets it before a flow sees the action.
    intent: IntentResult | None = None


@dataclass
class Reply:
    text: str
    card: dict | None = None
    image_key: str | None = None


@dataclass
class Snapshot:
    card: dict | None
    # The seqs of the queued items behind the card, in queue order; every queued item when no
    # card shows.
    queued: list[str]
    tariffs_missing: bool


@dataclass
class TurnResult:
    replies: list[Reply]
    snapshot: Snapshot
    # The stored key of the photo the turn sent, so the browser can pair it with its own copy.
    image_key: str | None


def new_item(seq, kind, status, step, data) -> dict:
    return {"seq": seq, "kind": kind, "status": status, "step": step, "version": 0, "data": data}


def make_card(
    item,
    kind,
    text: tuple[str, list[str]],
    options: list[str],
    labels: dict[str, str] | None = None,
    default: str | None = None,
    about: str | None = None,
    yes: str | None = None,
) -> dict:
    """labels names the options whose label depends on the item (a date); the rest take their
    fixed label. default is the option the browser highlights as the expected answer, confirm
    when the card offers it and none is given. photo is the stored photo a meter photo's card
    answers, so several photos sent at once each show beside their own reply; None on any
    other card. about is the id of the saved record the card asks about, as a correction names
    it, so a message about "the existing one" reaches that record; None when it asks about
    none. yes is the option a typed yes takes on a card with no confirm button, set only where
    yes can mean nothing else; None leaves a yes to the card's not-understood answer."""
    title, lines = text
    if default is None and "confirm" in options:
        default = "confirm"
    assert default is None or default in options, (default, options)
    labels = {
        **{o: texts.OPTION_LABELS[o] for o in options if o in texts.OPTION_LABELS},
        **(labels or {}),
    }
    return {
        "kind": kind,
        "pending": item["seq"],
        "version": item["version"],
        "title": title,
        "lines": lines,
        "options": [{"id": option, "label": labels[option]} for option in options],
        "default": default,
        "photo": item["data"]["image_key"] if item["kind"] in READING_KINDS else None,
        "about": about,
        "yes": yes,
    }


def card_text(card) -> str:
    return "\n".join([card["title"], *card["lines"]])


def listed_fields(card, form: dict) -> dict:
    """A waiting card's fields as its line in the records block lists them, with the saved record
    the card asks about as about."""
    return form if card["about"] is None else {**form, "about": card["about"]}


def form_context(form: dict) -> str:
    """A card's fields as the classifier is given them, one per line under their title, each by
    the name an edit gives it."""
    lines = [f"{name}: {texts.EMPTY_VALUE if v is None else v}" for name, v in form.items()]
    return "\n".join([f"{texts.FORM_TITLE}:", *lines])


def asked_field(item) -> str | None:
    return item.get(ASKED)


def classify_context(card, form: dict, asked: str | None = None) -> str:
    """The card as the classifier is given it: its text, the saved record it asks about, its
    fields when it has any, so an edit can name one, and the field it asked for again, then its
    button labels when it has any, so a message can name a button."""
    parts = [card_text(card)]
    if card["about"] is not None:
        parts.append(f"{texts.ABOUT_TITLE}: {card['about']}")
    if form:
        parts.append(form_context(form))
    if asked is not None:
        parts.append(f"{texts.ASKED_TITLE}: {asked}")
    labels = [option["label"] for option in card["options"]]
    if labels:
        parts.append(f"{texts.BUTTONS_TITLE}: " + " | ".join(labels))
    return "\n".join(parts)


def message_context(
    records: str, card_context: str | None = None, previous: str | None = None
) -> str:
    """The context of typed text: the waiting card's classify_context when a card takes the text,
    else the previous request's line when there is one, then the block of waiting cards and
    dropped photos, so a change can name one by its id."""
    parts = [part for part in (card_context, previous) if part is not None]
    if records:
        parts.append(records)
    return "\n".join(parts)


def card_reply(card) -> Reply:
    return Reply(card_text(card), card)


def ask(engine, user, item, step, render) -> list[Reply]:
    """Shows the item's card for step, under a new version, which asks for no field. An item's
    first card drops a question still waiting, since the person has moved on to something newer
    and the question's answer must not take text meant for the new card."""
    if item["version"] == 0 and item["kind"] not in ASKING_KINDS:
        for waiting in engine.store.pending(user.email):
            if waiting["kind"] in ASKING_KINDS:
                drop(engine, user, waiting, [])
    item.update(step=step, status=AWAITING, version=item["version"] + 1)
    item.pop(ASKED, None)
    engine.store.put_pending(user.email, item)
    tag_photo(engine, user, item, "awaiting")
    return [card_reply(render(item))]


def drop(engine, user, item, replies: list[Reply], state="dropped") -> list[Reply]:
    tag_photo(engine, user, item, state)
    engine.store.delete_pending(user.email, item["seq"])
    return replies


def tag_photo(engine, user, item, state):
    """Records on a meter photo's message what the photo read and where it stands: awaiting,
    saved or dropped. The meter type and the place are None until the flow knows them. A reading
    typed with no photo has no photo message to tag."""
    if item["kind"] not in READING_KINDS or item["data"]["image_key"] is None:
        return
    data = item["data"]
    reading = {key: data.get(key) for key in ("meter_type", "apartment", "property")}
    engine.store.set_message_reading(user.email, data["message_at"], {"state": state, **reading})


def decide(engine, item, action) -> tuple[str, IntentResult | None]:
    """Returns the option id of a choice, or the intent name of typed text with its arguments.
    The engine has already checked that a choice's option is on the card. A confirm typed on a
    card that names a yes option takes that option."""
    if action.choice is not None:
        return action.choice.option, None
    intent = action.intent
    card = engine.flow(item).card(item)
    labels = {option["label"]: option["id"] for option in card["options"]}
    if intent.intent == "confirm" and card["yes"] is not None:
        return card["yes"], None
    # A typed button label answers as the button does; a label the card lacks gets what the
    # card takes.
    if intent.intent == "choose_option" and intent.name in labels:
        return labels[intent.name], None
    return intent.intent, intent


def not_understood(card, key) -> list[Reply]:
    """The reply to an answer the card cannot take, then the card again: what the card asks when
    the owner asked that and the card has an explanation, else what the card takes."""
    explain = key == "explain" and card["kind"] in texts.EXPLANATIONS
    labels = [option["label"] for option in card["options"]]
    text = texts.EXPLANATIONS[card["kind"]] if explain else texts.card_help(labels)
    return [Reply(text), card_reply(card)]


def _how_to(operations) -> str | None:
    """The how-to text of the field the first operation names, or None when it names none."""
    if not operations:
        return None
    key = (operations[0].target.partition("|")[0], operations[0].field)
    return FIELDS[key].how_to if key in FIELDS else None


def _which(engine, user, operations, names) -> str:
    state = account.load(engine.store, user.account, user.role)
    try:
        labels = [corrections.label(state, operation.target) for operation in operations]
    except UnknownTarget:
        return texts.unknown_record(names)
    if not labels:
        return texts.options_reply(names)
    return texts.which_record(list(dict.fromkeys(labels)))


def ask_back(engine, user, intent) -> list[Reply]:
    """The reply to a message that is no change the app can make: a how-to question gets the
    field's how-to text, a message fitting several records lists them, a request the app lacks
    says so, a bare value with no card to take it is asked about, and anything else gets what the
    assistant can do, with the account's own apartment names. Nothing is written."""
    names = [a["name"] for a in engine.store.apartments(user.account)]
    if intent.intent == "how_to":
        how_to = _how_to(intent.operations)
        return [Reply(texts.options_reply(names) if how_to is None else texts.how_to_reply(how_to))]
    if intent.intent == "which":
        return [Reply(_which(engine, user, intent.operations, names))]
    if intent.intent == "not_offered":
        return [Reply(texts.not_offered(names))]
    values = [o.value for o in intent.operations if on_card(o) and o.value is not None]
    if intent.intent == "edit" and values:
        return [Reply(texts.bare_input(values[0]))]
    return [Reply(texts.options_reply(names))]


def on_card(operation) -> bool:
    """True for an operation on a waiting card, as opposed to a saved record."""
    return operation.target.partition("|")[0] == CARD_TARGET


def _typed_edit(flow, item, form, operation, today) -> tuple[str, object]:
    """The (field name, typed value) of a set on the card on screen. A field the operation leaves
    out is the card's default field. Raises UnknownField for anything else the card cannot take,
    and InvalidValue for a value that does not fit the field."""
    if operation.action != "set" or operation.target != CARD_TARGET:
        raise UnknownField(f"{operation.action} on {operation.target}")
    name = operation.field
    if name is None:
        asked = asked_field(item)
        name = flow.default_field(item) if asked is None else asked
    if name not in form:
        raise UnknownField(name)
    return name, parse(field_for("card", name), operation.value, today)


def apply_edits(engine, user, item, operations) -> list[Reply]:
    """Applies a message's operations to the item and shows the card its flow arrives at. Every
    operation is checked before the first is applied, so an edit the card cannot take leaves the
    item as it was and shows the card again: with the field's question when the value is missing
    or invalid, and the card then holds that field as asked, else with what the card takes. Edits
    apply in the order of the form's fields, so a message means one thing whatever order the model
    lists its operations in. An edit that leaves the item as it was says so and shows the card
    again."""
    flow = engine.flow(item)
    card = flow.card(item)
    form = flow.form(item)
    if not operations:
        return not_understood(card, "edit")
    edits = []
    for operation in operations:
        try:
            edits.append(_typed_edit(flow, item, form, operation, engine.clock()))
        except UnknownField:
            return not_understood(card, "edit")
        except InvalidValue as error:
            item[ASKED] = error.field.name
            engine.store.put_pending(user.email, item)
            current = texts.field_value(error.field.kind, form[error.field.name])
            return [Reply(error.field.question.format(current=current)), card_reply(card)]
    fields = list(form)
    before = copy.deepcopy(item["data"])
    for name, value in sorted(edits, key=lambda edit: fields.index(edit[0])):
        flow.edit(engine, user, item, name, value)
    if item["data"] == before:
        return [Reply(texts.nothing_changed()), card_reply(card)]
    return flow.after_edit(engine, user, item)


def readable(candidate) -> bool:
    """A candidate the model read a value for. A value with a doubtful digit counts: it is
    proposed with the doubt named, so the owner checks it rather than typing every digit."""
    return candidate["value"] is not None


def propose(data, display_choice) -> bool:
    """Sets data's value, position and alternatives from the photo's candidates: the saved
    display position, else both numbers of a two-number display with the top one preselected,
    else the single counter. A two-number display showing one number twice offers no choice, so
    it reads as a single counter with no position to remember. value_uncertain is set when a
    number offered has a digit the model is not certain of. Returns False when a needed number
    is unreadable."""
    values = {c["position"]: c["value"] for c in data["candidates"] if readable(c)}
    if display_choice is None:
        wanted = [c["position"] for c in data["candidates"]]
    else:
        wanted = [POSITIONS[display_choice]]
    if not wanted or any(position not in values for position in wanted):
        return False
    data["value_uncertain"] = any(
        c["unreadable_digits"] for c in data["candidates"] if c["position"] in wanted
    )
    if len(wanted) == 1:
        data.update(value=values[wanted[0]], position=wanted[0], alternatives=None)
    elif len({values[position] for position in wanted}) == 1:
        data.update(value=values[wanted[0]], position=None, alternatives=None)
    else:
        alternatives = {position: values[position] for position in POSITIONS}
        data.update(value=values["top"], position="top", alternatives=alternatives)
    return True


def display_choice(data) -> int | None:
    return POSITIONS.index(data["position"]) if data["position"] in POSITIONS else None


def edit_read(data, field, value):
    """Changes a field the photo read. A typed value replaces the numbers the display offered and
    settles any doubt about them. A typed value, date or serial takes back a reset chosen for the
    earlier reading, since the lower-reading check runs again on the changed reading. A typed
    serial settles the serial and its doubt, and the one the model read is kept as read_serial,
    so the saved reading records the misread."""
    if field == "value":
        data.update(
            value=value, position=None, alternatives=None, value_uncertain=False, resets=False
        )
    elif field == "date":
        data.update(
            reading_date=value, date_is_sent_day=False, date_is_taken_day=False, resets=False
        )
    elif field == "serial":
        data.setdefault("read_serial", data["serial"])
        data.update(serial=value, serial_unreadable=False, serial_uncertain=False, resets=False)
    else:
        data["meter_type"] = value


def choose_position(data, position):
    """The alternatives stay, so a later step that returns to the reading card shows both
    numbers again with the chosen one marked."""
    data.update(value=data["alternatives"][position], position=position)


def reading_text(data):
    return texts.reading_card(
        data["meter_type"],
        data["serial"],
        data["apartment"],
        data["property"],
        data["value"],
        data["value_uncertain"],
        parse_iso(data["reading_date"]),
        data["date_is_sent_day"],
        data["date_is_taken_day"],
        data["alternatives"],
        data["position"],
    )


def reading_options(data) -> list[str]:
    return ["confirm"] if data["alternatives"] is None else list(POSITIONS)


def reading_default(data) -> str:
    return "confirm" if data["alternatives"] is None else data["position"]


def by_id(records, record_id) -> dict:
    return {r["id"]: r for r in records}[record_id]


def place(engine, user, apartment_id) -> tuple[dict, dict]:
    apartment = by_id(engine.store.apartments(user.account), apartment_id)
    return apartment, by_id(engine.store.properties(user.account), apartment["property_id"])


def live_apartment(engine, user, apartment_id) -> dict:
    """The apartment a card names. Raises CardGone when a correction deleted it."""
    apartments = {a["id"]: a for a in engine.store.apartments(user.account)}
    if apartment_id not in apartments:
        raise CardGone(texts.card_gone())
    return apartments[apartment_id]


def known_meter(engine, user, data) -> dict | None:
    """The meter data's serial names, setting that serial to the meter's current one when a
    correction renamed it; None when no meter holds or held it. The serial the model read stays as
    read_serial, as a typed serial keeps it, so the saved reading counts the photo as misread. A
    row has former_serials only once it was renamed. Should two meters have held the serial, the
    card shows the first one's, so the person sees which it took."""
    meter = engine.store.meter(user.account, data["serial"])
    if meter is None:
        renamed = (
            m
            for m in engine.store.meters(user.account)
            if data["serial"] in m.get("former_serials", ())
        )
        meter = next(renamed, None)
        if meter is not None:
            data.setdefault("read_serial", data["serial"])
            data["serial"] = meter["serial"]
    return meter


def add_failed_photos(data, keys):
    """Adds to the photos the model failed on each key not listed yet, so each is listed once."""
    for key in keys:
        if key not in data["failed_photos"]:
            data["failed_photos"].append(key)


def failed_photos(data) -> list[str]:
    """The photos the model failed on along the way to this reading: the superseded unreadable
    ones, then this one when the confirmed value is not among the values it read or the owner
    corrected its serial. A reopened photo the model read no meter type in is listed already. A
    reading typed with no photo has no photo of its own to list."""
    if data["image_key"] is None:
        return data["failed_photos"]
    read_values = [c["value"] for c in data["candidates"] if readable(c)]
    serial_corrected = "read_serial" in data and data["read_serial"] != data["serial"]
    listed = data["image_key"] in data["failed_photos"]
    if listed or (data["value"] in read_values and not serial_corrected):
        return data["failed_photos"]
    return [*data["failed_photos"], data["image_key"]]


def failure_record(engine, data) -> dict:
    """The reading row's failed photos and the model that failed on them, or nothing when the
    model read the reading right from its first photo."""
    failed = failed_photos(data)
    return dict(zip(FAILURE_FIELDS, (failed, engine.model_name))) if failed else {}


def save_reading(engine, user, item, apartment, late=False) -> dict:
    """Writes the item's reading of a meter of apartment, flagged late when its date falls on or
    before the meter's billing start. A saved reading ends the apartment's vacancy."""
    data = item["data"]
    reading = {
        "date": data["reading_date"],
        "seq": item["seq"],
        "value": data["value"],
        "image_key": data["image_key"],
        "recorded_by": user.email,
        "resets": data["resets"],
        **({"late": True} if late else {}),
        **failure_record(engine, data),
    }
    engine.store.put_reading(user.account, data["serial"], reading)
    end_vacancy(engine, user, apartment)
    return reading


def end_vacancy(engine, user, apartment):
    """A saved reading shows the apartment is lived in again, so its vacant mark goes."""
    if apartment["vacant"]:
        engine.store.update_apartment(user.account, apartment["id"], vacant=False)


def price_on(engine, user, meter_type, d) -> float | None:
    return billing.price_in(engine.store.tariffs(user.account), meter_type, d)


def summary(engine, user, meter, reading) -> Reply:
    """The reply to a saved reading: the consumption since the meter's previous reading and since
    its billing start, priced at the tariff in force on the reading's date."""
    apartment, prop = place(engine, user, meter["apartment_id"])
    readings = engine.store.readings(user.account, meter["serial"])
    index = [r["seq"] for r in readings].index(reading["seq"])
    reading = readings[index]
    previous = readings[index - 1] if index > 0 else None
    following = readings[index + 1] if index + 1 < len(readings) else None
    since_previous = None
    if previous is not None and not reading["resets"]:
        since_previous = billing.reading_value(reading["value"] - previous["value"])
    start = billing.billing_start(meter, readings)
    start_date = start_units = amount = None
    if start["seq"] != reading["seq"]:
        start_date = parse_iso(start["date"])
        start_units = billing.units(readings, start, reading)
        tariffs = engine.store.tariffs(user.account)
        _, amount, _ = billing.priced(
            meter["type"], start_units, start["date"], reading["date"], tariffs
        )
    return Reply(
        texts.summary_after_save(
            prop["name"],
            apartment["name"],
            meter["type"],
            previous,
            reading,
            following,
            since_previous,
            start_date,
            meter["billed_to"] is not None,
            start_units,
            amount,
        )
    )


def dated_rows(rows) -> list[tuple]:
    """(type, serial, value, ISO date) rows as stored in an item, with the date parsed."""
    return [(t, serial, value, parse_iso(d)) for t, serial, value, d in rows]
