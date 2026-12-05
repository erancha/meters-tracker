"""New-meter flow: a photo of an unknown serial is linked to an apartment before its reading is
saved as that meter's first reading, where its billing starts.

Steps: property -> apartment -> hint (only for a new apartment) -> link. The hint question asks
every how many months the owner usually bills the apartment, the length past which a meter's
unbilled stretch suggests a bill; its buttons offer one to three months, with the configured default
marked, and a typed number of months answers too. next_step derives the step from what is filled, so
a typed answer and a correction are the same thing on any step: an edit of a field, then next_step,
so a typo in a name is fixed by typing the name again rather than by cancelling. The property and
apartment questions offer the existing names as buttons, leaving out an apartment that has a live
meter of the photo's type, which only a typed name chooses; the apartment question also offers the
label handwritten beside the meter as a new apartment's name. A new typed name close to an existing
one first asks which was meant (property_near, apartment_near). The summary card of a new apartment
shows its hint and the configured monthly prepaid amounts, each of which a typed value changes.
Nothing is written until the final confirm, or a number pressed on a two-number display; then
the property and apartment are created as needed, the meter and its first reading are saved,
and a live meter of the same type in the apartment is retired as replaced on the reading's date;
each photo still asking which listed number is its serial then gets another pick. A serial that
another photo linked or a correction made known while this item waited, or that a meter held before
a correction renamed it, sends the item back to the meter photo flow as an ordinary reading of that
meter: at its next answer, and for a correction by the same person as soon as it is saved. The names
typed for a saved property or apartment follow that record when a correction renames it.
"""

from common import texts
from common.billing import apartment_meters
from common.dates import parse_iso
from common.fields import PREPAID_FIELDS, prepaid_amount
from common.flows import (
    POSITIONS,
    READING_KINDS,
    SERIAL_CHOICE,
    Reply,
    apply_edits,
    ask,
    choose_position,
    decide,
    display_choice,
    drop,
    edit_read,
    known_meter,
    make_card,
    meter_photo,
    not_understood,
    place,
    reading_default,
    reading_options,
    save_reading,
    summary,
)

KIND = "link_meter"
DEFAULT_FIELDS = {
    "property": "property",
    "property_near": "property",
    "apartment": "apartment",
    "apartment_near": "apartment",
    "hint": "hint_months",
    "link": "value",
}


def _link_text(d):
    return texts.link_confirm(
        d["meter_type"],
        d["serial"],
        d["property"],
        d["property_new"],
        d["apartment"],
        d["apartment_new"],
        d["value"],
        d["value_uncertain"],
        parse_iso(d["reading_date"]),
        d["date_is_sent_day"],
        d["date_is_taken_day"],
        d["alternatives"],
        d["position"],
        d["hint_months"] if d["apartment_new"] else None,
        d["prepaid"] if d["apartment_new"] else None,
        d["replaced_serial"],
    )


# Option id -> the hint in months its button answers with, in the order the card offers them.
HINT_OPTIONS = {f"hint_{months}": months for months in (1, 2, 3)}

NEAR_OPTIONS = ["near_match", "near_new"]
# A typed name this many letters from an existing one is taken for a slip of that one.
NEAR_EDITS = 2


def _name_options(d) -> dict[str, str]:
    """Option id -> the existing name its button answers the question with. The apartment
    question leaves out the apartments taken: an apartment has one live meter of a type, so
    choosing one means replacing its meter, which the owner does by typing its name."""
    offered = [name for name in d["choices"] if name not in d["taken"]]
    return {f"name_{i}": name for i, name in enumerate(offered)}


# The apartment question's button for the handwritten label, which the owner usually writes
# beside the meter to name the apartment. Its text names the label as a new apartment, so
# pressing it chooses the name as new.
LABEL_OPTION = "name_label"


def _label_name(d) -> str | None:
    """The handwritten label as a new apartment's name; None when the photo has no label or it
    already names an apartment of the property, whose own button offers it."""
    label = d["handwritten_label"]
    return None if label is None or label in d["choices"] else label


def _apartment_options(d) -> dict[str, str]:
    """Option id -> the name its button answers the apartment question with."""
    options = _name_options(d)
    if _label_name(d) is not None:
        options[LABEL_OPTION] = _label_name(d)
    return options


def _near_text(d):
    field, typed, match = d["near"]
    return texts.near_name(field, typed, match)


STEPS = {
    "property": (
        lambda d: texts.link_property(
            d["meter_type"], d["serial"], d["serial_uncertain"], d["choices"]
        ),
        lambda d: list(_name_options(d)),
    ),
    "property_near": (_near_text, lambda d: NEAR_OPTIONS),
    "apartment": (
        lambda d: texts.link_apartment(d["property"], d["choices"]),
        lambda d: list(_apartment_options(d)),
    ),
    "apartment_near": (_near_text, lambda d: NEAR_OPTIONS),
    "hint": (
        lambda d: texts.link_hint(d["apartment"], d["property"]),
        lambda d: list(HINT_OPTIONS),
    ),
    "link": (_link_text, reading_options),
}


def card(item) -> dict:
    data, step = item["data"], item["step"]
    kind = "replaced" if step == "link" and data["replaced_serial"] is not None else step
    text, options = STEPS[step]
    default = reading_default(data) if step == "link" else None
    if step == "hint":
        labels = {option: texts.every_months(months) for option, months in HINT_OPTIONS.items()}
        default = f"hint_{data['default_hint']}"
    elif step == "property":
        labels = _name_options(data)
    elif step == "apartment":
        labels = _name_options(data)
        if _label_name(data) is not None:
            labels[LABEL_OPTION] = texts.new_name("apartment", _label_name(data))
            default = LABEL_OPTION
    elif step in ("property_near", "apartment_near"):
        field, typed, match = data["near"]
        labels = {"near_match": match, "near_new": texts.new_name(field, typed)}
        default = "near_match"
    else:
        labels = None
    # "Did you mean X?" is the only question here whose yes is one button.
    yes = "near_match" if step in ("property_near", "apartment_near") else None
    return make_card(item, kind, text(data), options(data), labels, default, yes=yes)


def form(item) -> dict:
    """The place and the photo's fields, then the hint while the link creates the apartment; an
    existing apartment's hint is a saved record."""
    data = item["data"]
    fields = {
        "property": data["property"],
        "apartment": data["apartment"],
        "value": data["value"],
        "date": data["reading_date"],
        "serial": data["serial"],
        "meter_type": data["meter_type"],
    }
    if data["apartment_new"]:
        fields["hint_months"] = data["hint_months"]
        fields.update({PREPAID_FIELDS[t]: data["prepaid"][t] for t in PREPAID_FIELDS})
    return fields


def default_field(item) -> str:
    return DEFAULT_FIELDS[item["step"]]


def edit(engine, user, item, field, value):
    data = item["data"]
    prepaid_types = {name: meter_type for meter_type, name in PREPAID_FIELDS.items()}
    if field in ("property", "apartment", "hint_months"):
        data[field] = value
    elif field in prepaid_types:
        data["prepaid"][prepaid_types[field]] = value
    else:
        edit_read(data, field, value)


def refresh(engine, user, item):
    data = item["data"]
    if known_meter(engine, user, data) is not None:
        item.update(kind=meter_photo.KIND, step="reading")
        meter_photo.refresh(engine, user, item)
        return
    _follow_renames(engine, user, data)
    item["step"] = _question(engine, user, data)


def _follow_renames(engine, user, data):
    """A matched name's id still names the record after a rename, when its typed name no longer
    does. An id that is gone leaves the name, which the card then shows as new."""
    properties = {p["id"]: p for p in engine.store.properties(user.account)}
    apartments = {a["id"]: a for a in engine.store.apartments(user.account)}
    if data["property_id"] in properties:
        data["property"] = properties[data["property_id"]]["name"]
    if data["apartment_id"] in apartments:
        data["apartment"] = apartments[data["apartment_id"]]["name"]


def take_over(engine, user, item):
    """Turns a photo's card into a link's, for a meter a correction deleted while it waited."""
    _begin(engine, item)
    refresh(engine, user, item)


def start(engine, user, item) -> list[Reply]:
    _begin(engine, item)
    return next_step(engine, user, item)


def _begin(engine, item):
    """default_hint is the hint the hint question marks as the usual answer."""
    item["kind"] = KIND
    item["data"].update(
        property=None,
        property_new=True,
        property_id=None,
        choices=[],
        taken=[],
        apartment=None,
        apartment_new=True,
        apartment_id=None,
        replaced_serial=None,
        hint_months=None,
        default_hint=engine.config["default_hint_months"],
        prepaid={t: prepaid_amount(v) for t, v in engine.config["prepaid_defaults"].items()},
        near=None,
        accepted_new=[],
    )


def next_step(engine, user, item) -> list[Reply]:
    """Shows the first question the item has no answer to, or the summary, matching the typed
    names against the account as they stand now. A serial that became known goes back to the meter
    photo flow."""
    data = item["data"]
    if known_meter(engine, user, data) is not None:
        item["kind"] = meter_photo.KIND
        return meter_photo.route(engine, user, item)
    return ask(engine, user, item, _question(engine, user, data), card)


def _question(engine, user, data) -> str:
    """The step of the first question with no answer, else the summary, matching the names. A
    typed name close to an existing one asks which was meant before it counts as new."""
    data["near"] = None
    _match_property(engine, user, data)
    if data["property"] is None:
        return "property"
    if data["near"] is not None:
        return "property_near"
    if data["apartment"] is None:
        return "apartment"
    _match_apartment(engine, user, data)
    if data["near"] is not None:
        return "apartment_near"
    return "hint" if data["apartment_new"] and data["hint_months"] is None else "link"


def _close_name(typed: str, names: list[str]) -> str | None:
    """The existing name a typed one most likely slipped from: one it is a prefix of, else one
    within NEAR_EDITS letters of it; None when nothing is that close."""
    prefixed = [n for n in names if n.startswith(typed)]
    if prefixed:
        return prefixed[0]
    distances = {n: _edit_distance(typed, n) for n in names}
    near = [n for n in names if distances[n] <= NEAR_EDITS]
    return min(near, key=distances.__getitem__) if near else None


def _edit_distance(a: str, b: str) -> int:
    """The fewest single-letter insertions, deletions and substitutions turning a into b."""
    row = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        previous, row[0] = row[0], i
        for j, cb in enumerate(b, 1):
            previous, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, previous + (ca != cb))
    return row[-1]


def _mark_near(data, field, names):
    """Holds the existing name a new typed name slipped from, unless the owner already chose
    the typed name as new."""
    typed = data[field]
    if typed in data["accepted_new"]:
        return
    match = _close_name(typed, names)
    if match is not None:
        data["near"] = [field, typed, match]


after_edit = next_step


def answer(engine, user, item, action) -> list[Reply]:
    data, step = item["data"], item["step"]
    key, intent = decide(engine, item, action)
    if key == "reject":
        return drop(engine, user, item, [Reply(texts.discarded())])
    if key == "edit":
        return apply_edits(engine, user, item, intent.operations)
    if step == "property" and key in _name_options(data):
        edit(engine, user, item, step, _name_options(data)[key])
        return next_step(engine, user, item)
    if step == "apartment" and key in _apartment_options(data):
        name = _apartment_options(data)[key]
        if key == LABEL_OPTION:
            data["accepted_new"].append(name)
        edit(engine, user, item, step, name)
        return next_step(engine, user, item)
    if step in ("property_near", "apartment_near") and key in NEAR_OPTIONS:
        field, typed, match = data["near"]
        if key == "near_match":
            edit(engine, user, item, field, match)
        else:
            data["accepted_new"].append(typed)
        return next_step(engine, user, item)
    if step == "hint" and key in HINT_OPTIONS:
        data["hint_months"] = HINT_OPTIONS[key]
        return next_step(engine, user, item)
    if step == "link" and key in POSITIONS:
        choose_position(data, key)
        return _link(engine, user, item)
    if step == "link" and key == "confirm":
        return _link(engine, user, item)
    return not_understood(card(item), key)


def _match_property(engine, user, data):
    """Sets what the typed property name means in the account, and the names the next question
    lists, in alphabetical order: the account's properties until one is named, then that
    property's apartments, with taken naming those that have a live meter of the photo's type."""
    properties = engine.store.properties(user.account)
    data["taken"] = []
    if data["property"] is None:
        data["choices"] = sorted(p["name"] for p in properties)
        return
    matches = [p for p in properties if p["name"] == data["property"]]
    data.update(property_new=not matches, property_id=None, choices=[])
    if not matches:
        _mark_near(data, "property", [p["name"] for p in properties])
    if matches:
        [prop] = matches
        data["property_id"] = prop["id"]
        apartments = [
            a for a in engine.store.apartments(user.account) if a["property_id"] == prop["id"]
        ]
        data["choices"] = sorted(a["name"] for a in apartments)
        meters = engine.store.meters(user.account)
        data["taken"] = sorted(
            a["name"]
            for a in apartments
            if any(m["type"] == data["meter_type"] for m in apartment_meters(meters, a["id"]))
        )


def _match_apartment(engine, user, data):
    """Sets what the typed apartment name means in the account: whether it is new, and the meter
    the link replaces in an existing one."""
    matches = [
        a
        for a in engine.store.apartments(user.account)
        if a["property_id"] == data["property_id"] and a["name"] == data["apartment"]
    ]
    if not matches:
        _mark_near(data, "apartment", data["choices"])
    data.update(apartment_new=not matches, apartment_id=None, replaced_serial=None)
    if matches:
        apartment = matches[0]
        data["apartment_id"] = apartment["id"]
        same_type = [
            m
            for m in apartment_meters(engine.store.meters(user.account), apartment["id"])
            if m["type"] == data["meter_type"] and m["serial"] != data["serial"]
        ]
        if same_type:
            [data["replaced_serial"]] = [m["serial"] for m in same_type]


def hand_over_known(engine, user) -> list[Reply]:
    """Sends each waiting link of a serial that a saved correction made known to the meter photo
    flow at once, rather than on its next answer."""
    replies = []
    links = [i for i in engine.store.pending(user.email) if i["kind"] == KIND]
    for item in links:
        if known_meter(engine, user, item["data"]) is not None:
            replies.extend(next_step(engine, user, item))
    return replies


def _link(engine, user, item) -> list[Reply]:
    data = item["data"]
    account = user.account
    if data["property_new"]:
        data["property_id"] = engine.store.put_property(account, data["property"])["id"]
    if data["apartment_new"]:
        data["apartment_id"] = engine.store.put_apartment(
            account,
            data["property_id"],
            data["apartment"],
            data["hint_months"],
            data["prepaid"],
        )["id"]
    meter = {
        "serial": data["serial"],
        "apartment_id": data["apartment_id"],
        "type": data["meter_type"],
        "display_choice": display_choice(data),
        "label_hint": data["handwritten_label"],
        "meter_model": data["meter_model"],
        "retired_at": None,
        "billed_to": None,
        "replaces": data["replaced_serial"],
    }
    engine.store.put_meter(account, meter)
    apartment, _ = place(engine, user, data["apartment_id"])
    reading = save_reading(engine, user, item, apartment)
    if data["replaced_serial"] is not None:
        engine.store.update_meter(account, data["replaced_serial"], retired_at=data["reading_date"])
    saved = drop(engine, user, item, [summary(engine, user, meter, reading)], state="saved")
    return [*saved, *_settle_serial_questions(engine, user)]


def _settle_serial_questions(engine, user) -> list[Reply]:
    """Gives each photo still asking which listed number is its serial another pick, since the
    meter just linked may settle it by its model's serial length."""
    replies = []
    for waiting in engine.store.pending(user.email):
        if waiting["kind"] in READING_KINDS and waiting["step"] == SERIAL_CHOICE:
            replies.extend(engine.flow(waiting).settle_serial(engine, user, waiting))
    return replies
