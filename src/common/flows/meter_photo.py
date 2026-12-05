"""Meter photo flow: a photo becomes a proposed reading, and a confirmed one becomes a saved
reading of a known meter. An electricity meter's serial is the label handwritten beside it, since
the number printed on one is often the model number rather than a unique serial number; a water
meter's is one of the numbers on it, which the model lists: the one a meter of the account holds,
else the one whose length the account's live meters of the same model share, else the one the
owner picks. A photo of no known meter family and no serial is read
again as a previous statement, and one that is a statement is handed to the tariffs flow, dated
like a reading. A water serial one character off exactly one live meter asks whether the photo is
that meter's, and any other unknown serial is handed to the link flow, marked uncertain when its
length differs from every live meter of the model the photo names. A read listing no number of
such a length is taken again, three reads at most, before any of this is decided. The value, date
and serial take a typed edit on every step. A value that is the meter's own serial is no reading,
so the card asks for the reading; one that is far above what the meter's history makes plausible
is questioned before it is saved.

Steps: serial_choice -> near_serial -> unreadable -> reading -> one of duplicate, lower_reading,
above_next, jump, suggest_bill -> saved.
- serial_choice: asked when several listed numbers are left, likeliest first; a meter linked
  meanwhile gives the question another pick (settle_serial).
- near_serial: near_match takes the known meter's serial, keeping the one read as read_serial so
  the saved reading records the misread; near_new keeps the serial read, for the link flow.
- A reading dated on or before a billed meter's billing start is late: the dates up to that start
  are billed already, so it is saved at once as history no bill counts, and its reply names the
  bill that covers its date. On a day the meter already has a reading it is not saved: that
  reading may be a bill's edge, which no card replaces, so the reply names it and the bill and
  says to correct it or cancel the bill. Every other check is for a reading a bill will count,
  so this one comes first.
- duplicate: a reading of the same meter on the same date; replace swaps it for the new one, so
  a reading is never saved twice for one meter and date, and a typed date for either reading
  moves it off that day.
- lower_reading / above_next / jump: a value below the previous reading, above the next one
  (a reading dated before a lower one, unless that one is a reset), or far above the meter's
  usual consumption.
- suggest_bill: the meter has gone unbilled for its apartment's hint or longer, measured from
  its billing start to this reading, so frequent readings never keep the question away. bill saves
  the reading and opens a bill of the apartment; later saves it and records the declined
  suggestion on the apartment. A vacant apartment, or one whose bill waits for this reading, is
  not asked.

A two-number display's choice becomes the meter's only when a reading is saved. A failed read
leaves no pending row, and a retake, a photo sent after the unreadable card was shown, replaces
that card, carrying its photos as the ones the model failed on. A photo sets aside a bill's
question for a newer reading while it is read; a saved reading brings it back.

A value typed on a bill's newer-reading question enters here too, as a reading card with no
photo dated today.

A photo the app dropped (cancelled, not a meter, a retired serial, a statement's) is reopened by a
typed correction: read again from its stored copy, as the kind the owner gives, its typed fields
applied, then routed as a new photo is. A photo the owner reopens as a meter's is never taken for
a statement or dropped as no meter, so a type the model cannot tell is asked for instead.
"""

import json
from dataclasses import dataclass
from datetime import datetime

from common import dates, texts
from common.account import reading_id
from common.billing import apartment_meters, billing_start, covering_end, is_late, past_hint
from common.dates import parse_iso
from common.fields import (
    METER_TYPES,
    PHOTO_KINDS,
    InvalidValue,
    UnknownField,
    field_for,
    normalize_serial,
    parse,
)
from common.flows import (
    AWAITING,
    FAILURE_FIELDS,
    POSITIONS,
    READING,
    SERIAL_CHOICE,
    CardGone,
    Reply,
    add_failed_photos,
    apply_edits,
    ask,
    bill,
    choose_position,
    decide,
    display_choice,
    drop,
    edit_read,
    end_vacancy,
    failure_record,
    known_meter,
    link_meter,
    make_card,
    new_item,
    not_understood,
    place,
    propose,
    reading_default,
    reading_options,
    reading_text,
    save_reading,
    summary,
    tariffs,
)
from common.log import get_logger
from common.model import MeterReadingResult, Operation, StatementResult

logger = get_logger(__name__)

KIND = "meter_photo"
# The reads one photo gets at most, the first included.
MAX_READS = 3
# The steps whose card rests on data["other"], a copy of a saved reading.
OTHER_STEPS = ("duplicate", "lower_reading", "above_next", "jump")
STATEMENT, METER = PHOTO_KINDS
# The fields a typed correction may give a dropped photo, in the order they apply: an unreadable
# card's, since the photo has no card until it is read again.
PHOTO_FIELDS = ("value", "date", "serial", "meter_type")


@dataclass(frozen=True)
class Reopen:
    """What a typed correction asks of a dropped photo: the kind to read it as, and the (field,
    typed value) pairs to apply, in PHOTO_FIELDS order; a statement has none."""

    kind: str
    edits: list[tuple[str, object]]


def _photo_value(field, operation: Operation, today, current=texts.EMPTY_VALUE):
    """current is the value on record as a question words it: the photo holds no field of a
    reading before it is read again, only the kind it was read as."""
    try:
        return parse(field, operation.value, today)
    except InvalidValue as error:
        raise InvalidValue(field, error.raw, current, operation.target) from error


def reopening(operations: list[Operation], today, kind: str) -> Reopen:
    """The Reopen a message's operations on one dropped photo ask for; kind is how the photo was
    read. A field given makes it a meter's photo. Raises UnknownField for an operation a photo
    cannot take, two kinds or a statement given a meter's field among them, and InvalidValue for
    a value that does not fit."""
    kinds, edits = set(), []
    for operation in operations:
        if operation.action != "set":
            raise UnknownField(f"{operation.action} on {operation.target}")
        if operation.field == "kind":
            field = field_for("photo", "kind")
            current = texts.field_value(field.kind, kind)
            kinds.add(_photo_value(field, operation, today, current))
        elif operation.field in PHOTO_FIELDS:
            field = field_for("card", operation.field)
            edits.append((operation.field, _photo_value(field, operation, today)))
        else:
            raise UnknownField(f"photo.{operation.field}")
    if len(kinds) > 1 or (STATEMENT in kinds and edits):
        raise UnknownField(f"photo kinds {sorted(kinds)} with {len(edits)} fields")
    [kind] = kinds or {METER}
    return Reopen(kind, sorted(edits, key=lambda edit: PHOTO_FIELDS.index(edit[0])))


def _date(data, key):
    return parse_iso(data[key]["date"])


STEPS = {
    "unreadable": (lambda d: texts.unreadable(d["unreadable"]), lambda d: []),
    "reading": (reading_text, reading_options),
    "duplicate": (
        lambda d: texts.duplicate_reading(d["other"]["value"], _date(d, "other")),
        lambda d: ["replace", "reject"],
    ),
    "lower_reading": (
        lambda d: texts.lower_reading(d["other"], d["value"]),
        lambda d: ["misread", "replaced", "reset"],
    ),
    "above_next": (
        lambda d: texts.above_next(d["other"], d["value"]),
        lambda d: ["misread", "reject"],
    ),
    "jump": (
        lambda d: texts.jump_reading(
            d["meter_type"], d["other"], d["value"], d["jump"]["per_day"], d["jump"]["average"]
        ),
        lambda d: ["confirm"],
    ),
    "suggest_bill": (
        lambda d: texts.suggest_bill(
            d["meter_type"], parse_iso(d["unbilled_since"]), d["apartment"]
        ),
        lambda d: ["bill", "later"],
    ),
    "near_serial": (
        lambda d: texts.near_serial(d["meter_type"], d["serial"], d["near_serial"]),
        lambda d: link_meter.NEAR_OPTIONS,
    ),
    SERIAL_CHOICE: (lambda d: texts.serial_choice(), lambda d: list(_serial_options(d))),
}


def _serial_options(d) -> dict[str, str]:
    """Option id -> the listed number its button picks as the serial."""
    return {f"serial_{i}": serial for i, serial in enumerate(d["serial_options"])}


# The answer each question card expects, which the browser shows as its primary button; a card
# not listed offers confirm, or options with no usual answer.
DEFAULTS = {"lower_reading": "misread", "suggest_bill": "bill", SERIAL_CHOICE: "serial_0"}


def card(item) -> dict:
    data, step = item["data"], item["step"]
    text, options = STEPS[step]
    default = reading_default(data) if step == "reading" else DEFAULTS.get(step)
    about = f"reading|{reading_id(data['serial'], data['other'])}" if step in OTHER_STEPS else None
    # The suggestion and the near-serial question ask yes-or-no questions whose yes is one button.
    yes = {"suggest_bill": "bill", "near_serial": "near_match"}.get(step)
    labels = _serial_options(data) if step == SERIAL_CHOICE else None
    if step == "near_serial":
        labels = {
            "near_match": texts.meter_name(data["meter_type"], data["near_serial"]),
            "near_new": texts.new_meter(data["serial"]),
        }
    return make_card(
        item, step, text(data), options(data), labels, default=default, about=about, yes=yes
    )


def form(item) -> dict:
    """The fields of the photo. A known meter's type and place are saved records, so only an
    unreadable card, whose meter is not settled yet, takes the type."""
    data = item["data"]
    fields = {
        "value": data["value"],
        "date": data["reading_date"],
        "serial": None if _no_serial(data) else data["serial"],
    }
    if item["step"] == "unreadable":
        known_type = data["meter_type"] != "unknown"
        fields["meter_type"] = data["meter_type"] if known_type else None
    return fields


def default_field(item) -> str:
    """The serial on an unreadable card that lacks one and on the question which listed number is
    the serial, else the reading."""
    if item["step"] == SERIAL_CHOICE:
        return "serial"
    return "serial" if item["step"] == "unreadable" and _no_serial(item["data"]) else "value"


def edit(engine, user, item, field, value):
    edit_read(item["data"], field, value)


def refresh(engine, user, item):
    """Follows the meter the photo's serial names. A step whose reason no longer holds returns to
    the reading card, whose confirm runs every check again."""
    data = item["data"]
    if data["serial"] is None:
        return
    meter = known_meter(engine, user, data)
    if item["step"] in ("unreadable", "near_serial"):
        return
    if meter is None:
        link_meter.take_over(engine, user, item)
        return
    if meter["retired_at"] is not None:
        raise CardGone(_retired_reply(engine, user, meter))
    _name_meter(engine, user, data, meter)
    if not _step_holds(engine, user, item, meter):
        item["step"] = "reading"


def _step_holds(engine, user, item, meter) -> bool:
    data, step = item["data"], item["step"]
    if step in OTHER_STEPS:
        return data["other"] in engine.store.readings(user.account, meter["serial"])
    if step == "suggest_bill":
        return _unbilled_since(engine, user, meter, data) == data["unbilled_since"]
    return True


def _name_meter(engine, user, data, meter):
    apartment, prop = place(engine, user, meter["apartment_id"])
    data.update(meter_type=meter["type"], apartment=apartment["name"], property=prop["name"])


def start(
    engine,
    user,
    seq,
    image_key,
    image,
    media_type,
    sent_on,
    taken_on,
    message_at,
    reopen=None,
) -> list[Reply]:
    """reopen is None for a photo as it arrives, else the Reopen of a dropped photo read again.
    taken_on is the day the photo's metadata says it was taken, None when it names none. The
    data's as_meter marks a photo the owner says is a meter's."""
    bill.park_waiting(engine, user)
    kind = None if reopen is None else reopen.kind
    data = {
        "image_key": image_key,
        "message_at": message_at,
        "read_started": dates.now().isoformat(),
        "failed_photos": [],
        "as_meter": kind == METER,
    }
    item = new_item(seq, KIND, READING, None, data)
    engine.store.put_pending(user.email, item)
    try:
        result, statement = _read(engine, user, image, media_type, kind)
        reading_date, date_is_sent_day, date_is_taken_day = _reading_date(sent_on, taken_on)
    except Exception:
        engine.store.delete_pending(user.email, seq)
        raise
    if statement is not None:
        return tariffs.from_statement(engine, user, item, statement, reading_date, date_is_sent_day)
    _set_read(item, result, reading_date, date_is_sent_day, date_is_taken_day)
    data = item["data"]
    asking = _choose_serial(engine, user, data)
    if reopen is not None:
        _log_read(result, data, None)
        return _reopened(engine, user, item, reopen)
    _absorb_superseded(engine, user, item)
    if asking:
        _log_read(result, data, None)
        data["serial_options"] = asking
        return ask(engine, user, item, SERIAL_CHOICE, card)
    near, replies = _after_serial(engine, user, item)
    _log_read(result, data, near)
    return replies


def _after_serial(engine, user, item) -> tuple[str | None, list[Reply]]:
    """Routes a photo whose serial the model's read settled: the near serial it is asked about,
    if any, and the replies."""
    data = item["data"]
    _doubt_unusual_length(engine, user, data)
    near = _near_serial(engine, user, data)
    if near is not None:
        data["near_serial"] = near
        return near, ask(engine, user, item, "near_serial", card)
    return None, route(engine, user, item)


def typed(engine, user, serial, value) -> list[Reply]:
    """A reading of the known meter serial typed with no photo, dated today: it shows the reading
    card and passes the same checks as a photo's on confirm. A bill's newer-reading question is
    set aside meanwhile, and the saved reading brings it back."""
    bill.park_waiting(engine, user)
    data = {
        "image_key": None,
        "message_at": None,
        "read_started": dates.now().isoformat(),
        "failed_photos": [],
        "as_meter": True,
        "meter_type": engine.store.meter(user.account, serial)["type"],
        "serial": serial,
        "serial_unreadable": False,
        "serial_uncertain": False,
        "candidates": [],
        "handwritten_label": None,
        "meter_model": None,
        "reading_date": engine.clock().isoformat(),
        "date_is_sent_day": False,
        "date_is_taken_day": False,
        "value": value,
        "value_uncertain": False,
        "resets": False,
        "position": None,
        "alternatives": None,
    }
    return route(engine, user, new_item(engine.stamp(), KIND, AWAITING, None, data))


def _log_read(result: MeterReadingResult, data, near: str | None):
    """One JSON line with "event": "meter_read" per photo read as a meter: what the model read,
    with its doubt flags, the serial picked among the numbers it listed (null while the owner is
    asked which), and the known serial one character off it that the owner is asked about, else
    null."""
    line = {
        "event": "meter_read",
        "meter_type": result.meter_type,
        "serials": _listed(result),
        "serial": data["serial"],
        "candidates": [c.model_dump(exclude={"note"}) for c in result.candidates],
        "handwritten_label": result.handwritten_label,
        "meter_model": result.meter_model,
        "near_serial": near,
    }
    logger.info(json.dumps(line))


def _read(
    engine, user, image, media_type, kind
) -> tuple[MeterReadingResult, None] | tuple[None, StatementResult]:
    """The meter the model reads in the photo, or the statement: kind forces one, and with none a
    photo of no known meter family and no serial that the model reads as a statement is one."""
    if kind == STATEMENT:
        return None, engine.model.read_statement(image, media_type)
    result = _read_meter(engine, user, image, media_type)
    if kind is None and result.meter_type == "unknown" and not result.serials:
        statement = engine.model.read_statement(image, media_type)
        if statement.is_statement:
            return None, statement
    return result, None


def _read_meter(engine, user, image, media_type) -> MeterReadingResult:
    """The model's read of the photo, taken again while it lists numbers none of which has a
    length the account's live meters of its model share, up to MAX_READS reads: a language model
    picks its answer with some randomness that no setting removes, so it can read one photo
    differently from one call to the next, and a digit it adds or drops shows in the length. The
    first read with a number of an expected length stands, else the last one."""
    for _ in range(MAX_READS - 1):
        result = engine.model.read_meter(image, media_type)
        if not _lengths_all_unexpected(engine, user, result):
            return result
        logger.info(json.dumps({"event": "meter_reread", "serials": _listed(result)}))
    return engine.model.read_meter(image, media_type)


def _lengths_all_unexpected(engine, user, result: MeterReadingResult) -> bool:
    """Whether a water photo lists numbers and none has a length the account's live meters of its
    model share; never when the account has no such meter."""
    if result.meter_type == "electricity" or not result.serials:
        return False
    lengths = _model_lengths(engine, user, result.model_dump())
    return bool(lengths) and all(len(s.serial) not in lengths for s in result.serials)


def _listed(result: MeterReadingResult) -> list[dict]:
    return [s.model_dump() for s in result.serials]


def _reopened(engine, user, item, reopen: Reopen) -> list[Reply]:
    """Routes a dropped photo reopened as a meter's with its typed fields. A model that read no
    meter type failed on the photo, so it counts among the failed photos once. A statement card
    read from the same photo leaves the queue."""
    data = item["data"]
    if data["meter_type"] == "unknown":
        add_failed_photos(data, [data["image_key"]])
    for field, value in reopen.edits:
        edit_read(data, field, value)
    tariffs.drop_read_from(engine, user, data["image_key"])
    return route(engine, user, item)


def _near_serial(engine, user, data) -> str | None:
    """The one live meter of the photo's type whose serial differs from a read serial that names
    no meter in a single character, since a misread digit is the model's usual serial error; None
    when there is no such meter or more than one. The owner is asked whether the photo is that
    meter's, since a serial a digit away can as well be another meter. Only the model's read of a
    printed serial is compared: a typed serial stands, and labels a character apart name
    different apartments."""
    if data["meter_type"] == "electricity" or _new_serial(engine, user, data) is None:
        return None
    near = [
        m["serial"]
        for m in _live_meters(engine, user, data["meter_type"])
        if _one_character_apart(m["serial"], data["serial"])
    ]
    return near[0] if len(near) == 1 else None


def _choose_serial(engine, user, data) -> list[str]:
    """Picks the serial among the several numbers the model listed on a water photo: the one a
    meter of the account holds, else the one whose length the live meters of the photo's model
    share. Returns the numbers still in question when more than one is left, likeliest first, for
    the owner to choose: those whose every digit is certain, then in the model's order, nearest
    the counter first. Nothing when one was picked or the model listed fewer than two."""
    listed = sorted(data["serials"], key=lambda s: s["uncertain"])
    if data["meter_type"] == "electricity" or len(listed) < 2:
        return []
    known = [s for s in listed if known_meter(engine, user, {"serial": s["serial"]}) is not None]
    left = known or listed
    if not known:
        lengths = _model_lengths(engine, user, data)
        left = [s for s in listed if len(s["serial"]) in lengths] or listed
    if len(left) > 1:
        return [s["serial"] for s in left]
    [chosen] = left
    data.update(
        serial=chosen["serial"], serial_unreadable=False, serial_uncertain=chosen["uncertain"]
    )
    return []


def settle_serial(engine, user, item) -> list[Reply]:
    """Picks the serial of a photo still asking which listed number is its serial, when a meter
    linked since then settles it, and routes the photo on; nothing when the question stands."""
    if _choose_serial(engine, user, item["data"]):
        return []
    _, replies = _after_serial(engine, user, item)
    return replies


def _model_lengths(engine, user, data) -> set[int]:
    """The serial lengths of the account's live meters of the model the photo names; none when it
    names no model. A meter row whose model is null or absent has none."""
    model = data["meter_model"]
    if model is None:
        return set()
    return {
        len(m["serial"])
        for m in _live_meters(engine, user, data["meter_type"])
        if _same_model(m.get("meter_model"), model)
    }


def _doubt_unusual_length(engine, user, data):
    """Marks a read serial that names no meter uncertain when the account has live meters of the
    model the photo names and none of them has its length: the serials of one meter model share a
    length, so another length is likely a digit misread, added or dropped."""
    serial = _new_serial(engine, user, data)
    if data["meter_type"] == "electricity" or serial is None:
        return
    lengths = _model_lengths(engine, user, data)
    if lengths and len(serial) not in lengths:
        data["serial_uncertain"] = True


def _new_serial(engine, user, data) -> str | None:
    """The serial the model read when it names no meter, else None."""
    if _no_serial(data) or engine.store.meter(user.account, data["serial"]) is not None:
        return None
    return data["serial"]


def _live_meters(engine, user, meter_type) -> list[dict]:
    return [
        m
        for m in engine.store.meters(user.account)
        if m["retired_at"] is None and m["type"] == meter_type
    ]


def _same_model(a: str | None, b: str) -> bool:
    """Compares models as printed, ignoring case, spaces and punctuation ("ARAD M20", "Arad
    M-20")."""
    return a is not None and _model_key(a) == _model_key(b)


def _model_key(model: str) -> str:
    return "".join(ch for ch in model.casefold() if ch.isalnum())


def _one_character_apart(a: str, b: str) -> bool:
    return len(a) == len(b) and sum(x != y for x, y in zip(a, b)) == 1


def meter_identity(result: MeterReadingResult) -> dict:
    """The serial fields a photo identifies its meter by. An electricity photo goes by its
    handwritten label, stored as a typed serial is, and is unreadable when it has none; the
    printed number plays no part. Any other photo goes by the one number the model listed, with
    its doubt; with none its serial is unreadable, and with several it is None until
    _choose_serial picks one."""
    if result.meter_type != "electricity":
        listed = result.serials
        one = listed[0] if len(listed) == 1 else None
        return {
            "serial": None if one is None else one.serial,
            "serial_unreadable": not listed,
            "serial_uncertain": one is not None and one.uncertain,
        }
    label = result.handwritten_label
    return {
        "serial": None if label is None else normalize_serial(label),
        "serial_unreadable": label is None,
        "serial_uncertain": False,
    }


def _set_read(
    item, result: MeterReadingResult, reading_date, date_is_sent_day: bool, date_is_taken_day: bool
):
    item["data"].update(
        result.model_dump(),
        **meter_identity(result),
        reading_date=reading_date,
        date_is_sent_day=date_is_sent_day,
        date_is_taken_day=date_is_taken_day,
        value=None,
        value_uncertain=False,
        resets=False,
    )


def stalled(engine, item) -> bool:
    """True when the photo has been read for longer than an api invocation may live, so the
    invocation reading it was killed."""
    started = datetime.fromisoformat(item["data"]["read_started"])
    return dates.now() - started > engine.lambda_timeout


def ask_retake(engine, user, item) -> list[Reply]:
    """Shows a stalled photo as an unreadable card with nothing read, which the next photo
    replaces."""
    nothing_read = MeterReadingResult(
        meter_type="unknown",
        serials=[],
        candidates=[],
        handwritten_label=None,
        meter_model=None,
    )
    _set_read(item, nothing_read, engine.clock().isoformat(), True, False)
    return _ask_unreadable(engine, user, item, texts.UNREADABLE_PHOTO)


def _ask_unreadable(engine, user, item, missing: str) -> list[Reply]:
    """Shows the unreadable card naming what could not be read, stamped with when it was shown:
    only a photo sent after that moment can be the retake it asks for."""
    item["data"].update(unreadable=[missing], unreadable_at=engine.stamp())
    return ask(engine, user, item, "unreadable", card)


def _unreadable_identity(data) -> str:
    """What the photo lacks to tell its meter apart: an electricity meter's handwritten label,
    else the printed serial."""
    return (
        texts.UNREADABLE_LABEL if data["meter_type"] == "electricity" else texts.UNREADABLE_SERIAL
    )


def _no_serial(data) -> bool:
    return data["serial_unreadable"] or data["serial"] is None


def _absorb_superseded(engine, user, item):
    """A new photo is the retake an unreadable card asked for when it was sent after the card was
    shown and that card has no serial or the same one, so the old card leaves the queue and its
    photos join the new one's failed photos, oldest first. The new item is stored with the joined
    photos before the old cards are deleted, so a crash in between leaves the joined photos on a
    card rather than losing them."""
    absorbed = [
        other
        for other in engine.store.pending(user.email)
        if other["kind"] == KIND
        and other["step"] == "unreadable"
        and other["data"]["unreadable_at"] < item["seq"]
        and (_no_serial(other["data"]) or other["data"]["serial"] == item["data"]["serial"])
    ]
    if not absorbed:
        return
    for other in absorbed:
        add_failed_photos(
            item["data"], [*other["data"]["failed_photos"], other["data"]["image_key"]]
        )
    engine.store.put_pending(user.email, item)
    for other in absorbed:
        drop(engine, user, other, [])


def _reading_date(sent_on, taken_on) -> tuple[str, bool, bool]:
    """The reading's date, then whether it is sent_on and whether it is the taken day: the day
    the photo was taken, else sent_on, the day it was sent and not the day it is read, since a
    retry may read a photo days later. A taken day after sent_on is no real one and leaves
    sent_on; the card shows the date, which a typed date corrects."""
    if taken_on is not None and taken_on <= sent_on:
        return taken_on, False, True
    return sent_on, True, False


def route(engine, user, item) -> list[Reply]:
    data = item["data"]
    meter = None if data["serial"] is None else known_meter(engine, user, data)
    unknown_type = data["meter_type"] == "unknown" and meter is None
    if unknown_type and not data["as_meter"]:
        return drop(engine, user, item, [Reply(texts.not_a_meter())])
    if _no_serial(data):
        return _ask_unreadable(engine, user, item, _unreadable_identity(data))
    if meter is not None and meter["retired_at"] is not None:
        return drop(engine, user, item, [Reply(_retired_reply(engine, user, meter))])
    if unknown_type:
        return _ask_unreadable(engine, user, item, texts.UNREADABLE_TYPE)
    if data["value"] is None and not propose(
        data, None if meter is None else meter["display_choice"]
    ):
        return _ask_unreadable(engine, user, item, texts.UNREADABLE_VALUE)
    if meter is None:
        return link_meter.start(engine, user, item)
    if str(data["value"]) == meter["serial"]:
        data["value"] = None
        reply = Reply(texts.value_is_serial(meter["serial"]))
        return [reply, *_ask_unreadable(engine, user, item, texts.UNREADABLE_VALUE)]
    _name_meter(engine, user, data, meter)
    return ask(engine, user, item, "reading", card)


# An edit on any step returns to route, so a changed value or date goes through the reading card
# and its checks run again on confirm.
after_edit = route


def _retired_reply(engine, user, meter) -> str:
    """Names the live meter of the type in the apartment; a correction can leave none."""
    live = [
        m
        for m in apartment_meters(engine.store.meters(user.account), meter["apartment_id"])
        if m["type"] == meter["type"]
    ]
    if not live:
        return texts.retired_meter_alone(meter["serial"])
    [successor] = live
    return texts.retired_meter(meter["serial"], successor["serial"])


def answer(engine, user, item, action) -> list[Reply]:
    data, step = item["data"], item["step"]
    key, intent = decide(engine, item, action)
    if key == "reject":
        return drop(engine, user, item, [Reply(texts.discarded())])
    if key == "edit":
        return apply_edits(engine, user, item, intent.operations)
    if step == SERIAL_CHOICE and key in _serial_options(data):
        chosen = _serial_options(data)[key]
        [listed] = [s for s in data["serials"] if s["serial"] == chosen]
        data.update(serial=chosen, serial_unreadable=False, serial_uncertain=listed["uncertain"])
        _, replies = _after_serial(engine, user, item)
        return replies
    if step == "near_serial" and key == "near_match":
        data.update(read_serial=data["serial"], serial=data["near_serial"], serial_uncertain=False)
        return route(engine, user, item)
    if step == "near_serial" and key == "near_new":
        return route(engine, user, item)
    if step == "reading" and key in POSITIONS:
        choose_position(data, key)
        return _check(engine, user, item)
    if step == "reading" and key == "confirm":
        return _check(engine, user, item)
    if step == "duplicate" and key == "replace":
        return _replace(engine, user, item)
    if step in ("lower_reading", "above_next") and key == "misread":
        data["value"] = None
        return [
            Reply(texts.misread()),
            *_ask_unreadable(engine, user, item, texts.UNREADABLE_VALUE),
        ]
    if step == "lower_reading" and key == "replaced":
        return drop(engine, user, item, [Reply(texts.replaced_has_new_serial())])
    if step == "lower_reading" and key == "reset":
        data["resets"] = True
        return _check(engine, user, item, lower_checked=True)
    if step == "jump" and key == "confirm":
        return _check(engine, user, item, jump_checked=True)
    if step == "suggest_bill" and key == "bill":
        apartment_id = _meter(engine, user, data)["apartment_id"]
        return _save(
            engine,
            user,
            item,
            then=lambda: bill.start(engine, user, apartment_id, list(METER_TYPES)),
        )
    if step == "suggest_bill" and key == "later":
        apartment_id = _meter(engine, user, data)["apartment_id"]
        today = engine.clock().isoformat()
        engine.store.update_apartment(user.account, apartment_id, bill_declined_on=today)
        return _save(engine, user, item)
    return not_understood(card(item), key)


def _meter(engine, user, data) -> dict:
    return engine.store.meter(user.account, data["serial"])


def _check(engine, user, item, lower_checked=False, jump_checked=False) -> list[Reply]:
    data = item["data"]
    meter = _meter(engine, user, data)
    day = data["reading_date"]
    readings = engine.store.readings(user.account, meter["serial"])
    same_day = [r for r in readings if r["date"] == day]
    if is_late(meter, readings, day):
        if same_day:
            return _refuse_late_same_day(engine, user, item, meter, readings, same_day[-1])
        return _save_late(engine, user, item, meter, readings)
    if same_day:
        data["other"] = same_day[-1]
        return ask(engine, user, item, "duplicate", card)
    earlier = [r for r in readings if r["date"] < day]
    if not lower_checked and earlier and data["value"] < earlier[-1]["value"]:
        data["other"] = earlier[-1]
        return ask(engine, user, item, "lower_reading", card)
    later = [r for r in readings if r["date"] > day]
    if later and not later[0]["resets"] and data["value"] > later[0]["value"]:
        data["other"] = later[0]
        return ask(engine, user, item, "above_next", card)
    if not jump_checked and earlier and not data["resets"]:
        jump = _jump(data, earlier, meter["type"], engine.config)
        if jump is not None:
            data.update(other=earlier[-1], jump=jump)
            return ask(engine, user, item, "jump", card)
    since = _unbilled_since(engine, user, meter, data)
    if since is not None:
        data["unbilled_since"] = since
        return ask(engine, user, item, "suggest_bill", card)
    return _save(engine, user, item)


def _unbilled_since(engine, user, meter, data) -> str | None:
    """The meter's billing start when the reading would leave it unbilled for the apartment's
    hint or longer and the apartment is to be asked: it is not vacant and has no bill waiting for
    this reading. None otherwise, as for a reading that would itself become the billing start."""
    apartment, _ = place(engine, user, meter["apartment_id"])
    if apartment["vacant"] or bill.waiting_for(engine, user, apartment["id"]):
        return None
    start = billing_start(meter, engine.store.readings(user.account, meter["serial"]))
    day = data["reading_date"]
    if start is None or day <= start["date"]:
        return None
    due = past_hint(parse_iso(start["date"]), apartment["hint_months"], parse_iso(day))
    return start["date"] if due else None


def _jump(data, earlier, meter_type, config) -> dict | None:
    """The reading's consumption per day since the meter's latest earlier reading, with the
    meter's own daily average, when it is implausibly high; None for a plausible reading. The
    average runs from the meter's last reset over its earlier readings, and the reading is
    implausible above reading_jump_multiple times it. A meter with fewer than two earlier
    readings since its reset, or no consumption between them, has no average (None) and is
    judged against its type's reading_jump_ceiling_per_day instead."""
    previous = earlier[-1]
    per_day = (data["value"] - previous["value"]) / _days(previous, data["reading_date"])
    resets = [i for i, r in enumerate(earlier) if r["resets"]]
    history = earlier[resets[-1] :] if resets else earlier
    used = history[-1]["value"] - history[0]["value"]
    if len(history) >= 2 and used > 0:
        average = used / _days(history[0], history[-1]["date"])
        limit = config["reading_jump_multiple"] * average
    else:
        average = None
        limit = config["reading_jump_ceiling_per_day"][meter_type]
    if per_day <= limit:
        return None
    return {"per_day": per_day, "average": average}


def _days(reading, day) -> int:
    return (parse_iso(day) - parse_iso(reading["date"])).days


def _save(engine, user, item, then=None) -> list[Reply]:
    meter = _meter(engine, user, item["data"])
    apartment, _ = place(engine, user, meter["apartment_id"])
    reading = save_reading(engine, user, item, apartment)
    return _done(engine, user, item, reading, then=then)


def _save_late(engine, user, item, meter, readings) -> list[Reply]:
    """Saves a reading dated into billed time as late, replying with the end of the bill covering
    its date."""
    apartment, _ = place(engine, user, meter["apartment_id"])
    reading = save_reading(engine, user, item, apartment, late=True)
    bills = engine.store.bills(user.account, meter["apartment_id"])
    covering = covering_end(meter, readings, bills, reading["date"])
    _settle(engine, user, item)
    return [Reply(texts.late_reading(parse_iso(covering))), *bill.resume(engine, user, meter)]


def _refuse_late_same_day(engine, user, item, meter, readings, other) -> list[Reply]:
    """Drops a reading dated into billed time on a day the meter already has a reading: a meter
    holds one reading a day, and the one it has may be a bill's edge, which no card replaces."""
    bills = engine.store.bills(user.account, meter["apartment_id"])
    covering = covering_end(meter, readings, bills, other["date"])
    text = texts.late_same_day(meter["type"], meter["serial"], other, parse_iso(covering))
    return drop(engine, user, item, [Reply(text)])


def _replace(engine, user, item) -> list[Reply]:
    data = item["data"]
    other = data["other"]
    record = failure_record(engine, data)
    fields = {"value": data["value"], "image_key": data["image_key"], **record}
    stale = () if record else FAILURE_FIELDS
    engine.store.update_reading(
        user.account, data["serial"], other["date"], other["seq"], remove=stale, **fields
    )
    replaced = {k: v for k, v in {**other, **fields}.items() if k not in stale}
    apartment, _ = place(engine, user, _meter(engine, user, data)["apartment_id"])
    end_vacancy(engine, user, apartment)
    return _done(engine, user, item, replaced)


def _settle(engine, user, item) -> dict:
    """Ends a saved reading's item: a two-number display's choice becomes the meter's and the item
    leaves the queue. Returns the meter."""
    data = item["data"]
    meter = _meter(engine, user, data)
    if meter["display_choice"] is None and display_choice(data) is not None:
        engine.store.update_meter(
            user.account, meter["serial"], display_choice=display_choice(data)
        )
    drop(engine, user, item, [], state="saved")
    return meter


def _done(engine, user, item, reading, then=None) -> list[Reply]:
    """Finishes a saved reading with its summary. then, a step that writes more, runs once the
    item has left the queue; its replies follow the summary. A bill waiting for this reading
    shows again last."""
    meter = _settle(engine, user, item)
    later = [] if then is None else then()
    return [summary(engine, user, meter, reading), *later, *bill.resume(engine, user, meter)]
