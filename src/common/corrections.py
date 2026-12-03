"""Plans a correction of saved records with no I/O: the model's operations run on a copy of the
account, and the plan says what that copy changes before anything is written.

Core pieces:
- plan: takes the loaded account, the operations and the acting user's role, and returns a Plan:
  the changed copy, each field's old and new value, the figures that differ, and what is refused
  or warned about. An operation that cannot be applied raises UnknownTarget, UnknownField or
  InvalidValue. Deletes apply after plain sets, so a merge's moves empty what it deletes, and
  operations on a record's key apply last, so an id in one message names the record as the model
  read it
- REWRITES: per (record, field), what setting a field does when it reaches past its own attribute:
  a meter's serial, type, apartment or display, a reading's date or meter, a tariff's date
- DELETES: per record kind, what deleting a record does: an apartment goes with its meters and
  their readings, a property with its apartments; a delegate has none
- check: compares the two copies for refusals (no confirmation possible) and warnings (card lines),
  so a rewrite only moves records and the rules that forbid a result live in one place. A plan with
  a refusal compares no figures, since its copy may hold what the figures cannot be read from
- rebill / changed_bills / bill_figures / repriced: every bill recomputed from a copy's readings
  and tariffs, the bills that changed, what a bill's report states of its figures, and the figures
  a change of tariffs alone makes differ
- label: how a card names the record an operation's target names
- address_refusal / access_refusals: the one rule that reads the store, what a delegate's new
  address may already hold, which the flow applies to a plan

A bill's lines name their start and end readings by key and meter, so while a bill stands its edge
readings keep both: deleting, re-dating or moving one is refused, naming the bill, and so is a
change that leaves a bill's meter gone, merged away or in another apartment. A reading that comes
to a date on or before its meter's billing start is late, history no bill counts; one that comes
past it counts again. A value or reset changed inside a billed stretch recomputes that bill's
lines, each at the price and prepaid amount it was billed at, so only a line with no price takes
one from the tariffs.

The figures compared are each bill's lines and each meter's unbilled stretch, so a change reaches
the card wherever its effect lands. A renamed meter is compared with its own earlier self.
"""

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from itertools import pairwise

from common import account, billing, texts
from common.access import OWNER
from common.account import Account
from common.dates import parse_iso
from common.fields import (
    DISPLAY_POSITIONS,
    FIELDS,
    PREPAID_FIELDS,
    InvalidValue,
    Target,
    UnknownField,
    UnknownTarget,
    field_for,
    parse,
    parse_target,
    resolve,
)
from common.model import Operation
from common.store import MAX_TRANSACTION_ITEMS, reading_key


@dataclass(frozen=True)
class Change:
    """One field's change; old and new are worded as the card shows them."""

    record_label: str
    field_label: str
    old: str
    new: str

    @property
    def line(self) -> str:
        return texts.change_line(self.record_label, self.field_label, self.old, self.new)


@dataclass(frozen=True)
class Deletion:
    """One record a delete operation removes; line is the card's wording of it."""

    line: str


@dataclass(frozen=True)
class Figures:
    """A stretch's units, its charge and its prepaid allowance; amount is None when no tariff prices
    them, and allowance is None on a stretch no bill holds or whose apartment prepays nothing."""

    units: int
    amount: float | None
    allowance: float | None = None


@dataclass(frozen=True)
class FigureChange:
    """One meter's figures over one stretch, before and after the change: a line of a bill when
    billed, else the meter's unbilled stretch. start is the stretch's first day after the change
    and before_start its first day before it, None when the meter had no stretch then; before_type
    is the meter's type before the change, which a corrected type makes differ from meter_type."""

    property: str
    apartment: str
    meter_type: str
    serial: str
    start: str
    before_start: str | None
    billed: bool
    before_type: str
    before: Figures | None
    after: Figures | None

    @property
    def line(self) -> str:
        return texts.figure_line(
            self.property,
            self.apartment,
            self.meter_type,
            self.serial,
            parse_iso(self.start),
            None if self.before_start is None else parse_iso(self.before_start),
            self.billed,
            self.before_type,
            self.before,
            self.after,
        )

    @property
    def priced(self) -> str:
        """The stretch's figures after the change alone, for a tariff, which changes only the
        charge on units the line already names."""
        return texts.priced_line(
            self.property,
            self.apartment,
            self.meter_type,
            self.serial,
            parse_iso(self.start),
            self.billed,
            self.after,
        )


@dataclass(frozen=True)
class Plan:
    """What the operations would do; after is the changed copy, written only on confirmation."""

    after: Account
    changes: list[Change | Deletion]
    figures: list[FigureChange]
    refusals: list[str]
    warnings: list[str]


class _Refused(Exception):
    """A rewrite that cannot reach a state check could compare; its message is the refusal."""


# The stored attribute of each field a correction may set. A field missing here is one no
# correction reaches, even when the field table knows it. A reading's serial is none: it is the
# meter the reading is stored under.
_ATTRIBUTES = {
    ("property", "name"): "name",
    ("apartment", "name"): "name",
    ("apartment", "hint_months"): "hint_months",
    ("apartment", "prepaid_electricity"): "prepaid_electricity",
    ("apartment", "prepaid_water"): "prepaid_water",
    ("apartment", "property"): "property_id",
    ("reading", "value"): "value",
    ("reading", "resets"): "resets",
    ("reading", "date"): "date",
    ("reading", "serial"): None,
    ("meter", "serial"): "serial",
    ("meter", "type"): "type",
    ("meter", "apartment"): "apartment_id",
    ("meter", "display"): "display_choice",
    ("meter", "retired_at"): "retired_at",
    ("tariff", "electricity_price"): billing.PRICES["electricity"],
    ("tariff", "water_price"): billing.PRICES["water"],
    ("tariff", "effective_date"): "effective_date",
    ("delegate", "address"): "email",
}

# The record kind whose id each referring field's value must be.
_REFERENCES = {
    ("apartment", "property"): "property",
    ("reading", "serial"): "meter",
    ("meter", "apartment"): "apartment",
}

# The meter type with one counter, so a display position means nothing on it.
_SINGLE_COUNTER = "water"


def _key(reading) -> str:
    return reading_key(reading["date"], reading["seq"])


def _record(state: Account, target: Target) -> dict:
    return account.records(state, target.record)[target.id]


def _apartment_name(state: Account, apartment_id) -> str:
    return account.records(state, "apartment")[apartment_id]["name"]


def _meter(state: Account, serial) -> dict:
    return account.records(state, "meter")[serial]


def _sort_readings(readings: list):
    readings.sort(key=_key)


def _set_display(state: Account, target: Target, value: str):
    _record(state, target)["display_choice"] = DISPLAY_POSITIONS.index(value)


def _remember_serials(meter, serials: list[str]):
    """A meter's serial is never among its former ones, so renaming it back leaves no loop."""
    former = [*meter["former_serials"], *serials]
    meter["former_serials"] = [serial for serial in former if serial != meter["serial"]]


def _bill_lines(state: Account, serial) -> list[tuple[str, dict, dict]]:
    """(apartment id, bill, line) of each bill line of the meter, oldest bill first."""
    return [
        (apartment_id, bill, bill_line)
        for apartment_id, bills in state.bills.items()
        for bill in bills
        for bill_line in bill["meters"]
        if bill_line["serial"] == serial
    ]


def _bill_named(state: Account, apartment_id, bill) -> tuple:
    """The apartment's name and the bill's first and last days, as a refusal names a bill."""
    return (_apartment_name(state, apartment_id), *billing.span(bill))


def _refuse_bill_edge(state: Account, serial, reading):
    """Refuses a change to the reading's key or meter while it is a bill's start or end, naming
    the latest such bill: an end reading also starts the meter's next bill."""
    edged = [
        (apartment_id, bill)
        for apartment_id, bill, bill_line in _bill_lines(state, serial)
        if _key(reading) in (bill_line["start"], bill_line["end"])
    ]
    if edged:
        apartment_id, bill = edged[-1]
        meter = _meter(state, serial)
        day = parse_iso(reading["date"])
        named = _bill_named(state, apartment_id, bill)
        raise _Refused(texts.billed_reading_locked(meter["type"], serial, day, *named))


def _billed_stretch(state: Account, serial, reading) -> tuple | None:
    """(apartment id, bill, line) of the bill line whose stretch counts the reading strictly
    between its edges; None for a late reading or one no bill counts. A meter's bills never
    overlap, so at most one does."""
    if not billing.counted([reading]):
        return None
    key = _key(reading)
    inside = [
        (apartment_id, bill, bill_line)
        for apartment_id, bill, bill_line in _bill_lines(state, serial)
        if bill_line["start"] < key < bill_line["end"]
    ]
    return next(iter(inside), None)


def _refuse_reset_leaving(state: Account, serial, reading, stretch):
    """A reset counted inside a bill ends one of its stretches, so it stays in that bill while the
    bill stands: leaving it, the bill would count the meter across the reset."""
    if reading["resets"]:
        apartment_id, bill, _ = stretch
        meter = _meter(state, serial)
        day = parse_iso(reading["date"])
        named = _bill_named(state, apartment_id, bill)
        raise _Refused(texts.billed_reset_locked(meter["type"], serial, day, *named))


def _set_late(state: Account, serial, reading):
    """Flags the reading late when its date falls on or before its meter's billing start, and
    clears the flag otherwise: absent is the stored form of a reading that counts."""
    meter = _meter(state, serial)
    if billing.is_late(meter, state.readings[serial], reading["date"]):
        reading["late"] = True
    else:
        reading.pop("late", None)


def _merge_meter(state: Account, gone, kept):
    """Moves gone's readings to kept and removes gone. The meter stays live if either was, and
    keeps gone's display choice and link when it has none. A moved reading is late by kept's
    billing start."""
    state.meters.remove(gone)
    moved = state.readings.pop(gone["serial"])
    readings = state.readings[kept["serial"]]
    readings.extend(moved)
    _sort_readings(readings)
    for r in moved:
        _set_late(state, kept["serial"], r)
    retired = (gone["retired_at"], kept["retired_at"])
    kept["retired_at"] = None if None in retired else max(retired)
    if kept["display_choice"] is None:
        kept["display_choice"] = gone["display_choice"]
    if kept["replaces"] is None:
        kept["replaces"] = gone["replaces"]
    _remember_serials(kept, [*gone["former_serials"], gone["serial"]])


def _set_serial(state: Account, target: Target, value: str):
    """A serial that names another meter merges into it, when the two share a type and apartment
    by now: plain sets run first, so that is where the plan leaves them. A renamed meter's bill
    lines take its new serial."""
    meters = account.records(state, "meter")
    meter = meters[target.id]
    if value in meters:
        kept = meters[value]
        if (meter["type"], meter["apartment_id"]) != (kept["type"], kept["apartment_id"]):
            raise _Refused(texts.serial_taken(value))
        _merge_meter(state, meter, kept)
        return
    for _, _, bill_line in _bill_lines(state, target.id):
        bill_line["serial"] = value
    state.readings[value] = state.readings.pop(target.id)
    meter["serial"] = value
    _remember_serials(meter, [target.id])


def _set_type(state: Account, target: Target, value: str):
    meter = _record(state, target)
    meter["type"] = value
    if value == _SINGLE_COUNTER:
        meter["display_choice"] = None


def _set_apartment(state: Account, target: Target, value: str):
    """Moves a meter never billed to another apartment. A billed meter is refused, naming its
    latest bill, so that a meter's bills stay under one apartment, the one a cancel reads them
    from. Check refuses an apartment that has a live meter of the type."""
    meter = _record(state, target)
    if meter["billed_to"] is not None:
        apartment_id, bill, _ = _bill_lines(state, target.id)[-1]
        named = _bill_named(state, apartment_id, bill)
        raise _Refused(texts.billed_meter_locked(meter["type"], target.id, *named))
    meter["apartment_id"] = value


def _set_reading_date(state: Account, target: Target, value: str):
    """A reading a bill counts inside its stretch keeps counting while it is re-dated within that
    stretch. Re-dated out of it, a reset is refused, and any other reading takes the late rule."""
    serial = target.parts[0]
    reading = _record(state, target)
    _refuse_bill_edge(state, serial, reading)
    stretch = _billed_stretch(state, serial, reading)
    stays_counted = False
    if stretch is not None:
        _, _, bill_line = stretch
        stays_counted = bill_line["start"] < reading_key(value, reading["seq"]) < bill_line["end"]
        if not stays_counted:
            _refuse_reset_leaving(state, serial, reading, stretch)
    reading["date"] = value
    _sort_readings(state.readings[serial])
    if not stays_counted:
        _set_late(state, serial, reading)


def _drop_empty_place(state: Account, apartment_id):
    """Removes an apartment left with no meter, then its property if it has no other apartment."""
    if any(m["apartment_id"] == apartment_id for m in state.meters):
        return
    apartment = account.records(state, "apartment")[apartment_id]
    state.apartments.remove(apartment)
    del state.bills[apartment_id]
    if not any(a["property_id"] == apartment["property_id"] for a in state.apartments):
        state.properties.remove(account.records(state, "property")[apartment["property_id"]])


def _replaced_meter(state: Account, meter) -> dict | None:
    """The retired meter of meter's place that its link replaced, under its serial or a former
    one. None when the link replaced none, or that meter has since left the place or come back."""
    place = (meter["apartment_id"], meter["type"])
    for other in state.meters:
        same_place = (other["apartment_id"], other["type"]) == place
        linked = meter["replaces"] in (other["serial"], *other["former_serials"])
        if same_place and linked and other["retired_at"] is not None:
            return other
    return None


def _drop_if_emptied(state: Account, meter):
    """The rule of a meter's last reading, undoing its link, once that reading has left it. A live
    meter's replacement of another is undone, found through the link rather than by date, since a
    corrected reading date leaves retired_at behind; then the apartment and property go when that
    empties them."""
    if state.readings[meter["serial"]]:
        return
    replaced = _replaced_meter(state, meter) if meter["retired_at"] is None else None
    if replaced is not None:
        replaced["retired_at"] = None
    state.meters.remove(meter)
    del state.readings[meter["serial"]]
    _drop_empty_place(state, meter["apartment_id"])


def _set_reading_serial(state: Account, target: Target, value: str):
    """Moves a reading to another meter, late there by that meter's billing start; a reset a bill
    counts is refused. A meter left with no reading follows the rule of a meter's last reading."""
    serial = target.parts[0]
    reading = _record(state, target)
    _refuse_bill_edge(state, serial, reading)
    stretch = _billed_stretch(state, serial, reading)
    if stretch is not None:
        _refuse_reset_leaving(state, serial, reading, stretch)
    state.readings[serial].remove(reading)
    joined = state.readings[value]
    joined.append(reading)
    _sort_readings(joined)
    _set_late(state, value, reading)
    _drop_if_emptied(state, _meter(state, serial))


def _set_tariff_date(state: Account, target: Target, value: str):
    _record(state, target)["effective_date"] = value
    state.tariffs.sort(key=lambda t: t["effective_date"])


# (record, field) -> sets a field whose change is more than its value in its own attribute. Every
# other field in _ATTRIBUTES takes the typed value as it is.
REWRITES: dict[tuple[str, str], Callable[[Account, Target, object], None]] = {
    ("meter", "display"): _set_display,
    ("meter", "serial"): _set_serial,
    ("meter", "type"): _set_type,
    ("meter", "apartment"): _set_apartment,
    ("reading", "date"): _set_reading_date,
    ("reading", "serial"): _set_reading_serial,
    ("tariff", "effective_date"): _set_tariff_date,
}


def _delete_reading(state: Account, target: Target):
    """A counted reset passes to the next reading, whose count would otherwise run back across it;
    a late reading's reset counts in no bill, so it passes nowhere. A reading moved to another
    meter takes its reset along, since it never happened on this one."""
    serial = target.parts[0]
    reading = _record(state, target)
    _refuse_bill_edge(state, serial, reading)
    readings = state.readings[serial]
    following = readings[readings.index(reading) + 1 : readings.index(reading) + 2]
    if reading["resets"] and following and billing.counted([reading]):
        following[0]["resets"] = True
    readings.remove(reading)
    _drop_if_emptied(state, _meter(state, serial))


def _sweep_meter(state: Account, meter):
    """Its readings go at once, so the meter goes by the rule of a meter's last reading."""
    state.readings[meter["serial"]].clear()
    _drop_if_emptied(state, meter)


def _delete_meter(state: Account, target: Target):
    _sweep_meter(state, _record(state, target))


def _remove_apartment(state: Account, apartment):
    """Its meters go with their readings, and the last one takes the apartment and a property it
    leaves empty, by the rule of a meter's last reading. An apartment with no meter goes alone and
    its property stays. The bills go with the apartment, so check refuses one that had any."""
    for meter in [m for m in state.meters if m["apartment_id"] == apartment["id"]]:
        _sweep_meter(state, meter)
    if apartment in state.apartments:
        state.apartments.remove(apartment)
        del state.bills[apartment["id"]]


def _delete_apartment(state: Account, target: Target):
    _remove_apartment(state, _record(state, target))


def _delete_property(state: Account, target: Target):
    """Its apartments go with what they hold; the last one that held a meter takes the property."""
    prop = _record(state, target)
    for apartment in [a for a in state.apartments if a["property_id"] == target.id]:
        _remove_apartment(state, apartment)
    if prop in state.properties:
        state.properties.remove(prop)


def _delete_tariff(state: Account, target: Target):
    state.tariffs.remove(_record(state, target))


# Record kind -> deletes a record of that kind.
DELETES: dict[str, Callable[[Account, Target], None]] = {
    "property": _delete_property,
    "apartment": _delete_apartment,
    "meter": _delete_meter,
    "reading": _delete_reading,
    "tariff": _delete_tariff,
}


def _typed(state: Account, target: Target, field, record, raw: str | None):
    """The field's value on record, in the form the field's parser returns; raw is the operation's
    value."""
    if field.kind == "display":
        return account.display_position(record)
    if (field.record, field.name) == ("reading", "serial"):
        return target.parts[0]
    return record[_ATTRIBUTES[(field.record, field.name)]]


def _worded(state: Account, field, value) -> str:
    """The value as the card shows it: a reference by the name of the record it holds the id of, a
    reading by its value and date."""
    if field.kind == "ref" and value is not None:
        reference = _REFERENCES[(field.record, field.name)]
        record = account.records(state, reference)[value]
        value = texts.dated_value(record) if reference == "reading" else record["name"]
    return texts.field_value(field.kind, value)


def _record_label(state: Account, target: Target, record) -> str:
    if target.record == "property":
        return texts.property_label(record["name"])
    if target.record == "apartment":
        return texts.apartment_label(record["name"])
    if target.record == "meter":
        return texts.meter_name(record["type"], record["serial"])
    if target.record == "reading":
        serial = target.parts[0]
        meter = account.records(state, "meter")[serial]
        return texts.reading_label(meter["type"], serial, parse_iso(record["date"]))
    if target.record == "delegate":
        return texts.delegate_label(record["email"])
    return texts.tariff_label(parse_iso(record["effective_date"]))


def label(state: Account, raw_target: str) -> str:
    """How a card names the record raw_target names. Raises UnknownTarget for one the account
    lacks."""
    target = parse_target(raw_target)
    if target.record not in account.RECORD_KINDS:
        raise UnknownTarget(raw_target)
    known = account.records(state, target.record)
    resolve(target, known)
    return _record_label(state, target, known[target.id])


def _located(state: Account, operation: Operation) -> tuple[Target, dict]:
    """A delegate is named by an address, stored lowercase, which the model may write in any case.
    It is the one id the owner types, so one missing is answered with a next step."""
    target = parse_target(operation.target)
    if target.record not in account.RECORD_KINDS:
        raise UnknownTarget(operation.target)
    known = account.records(state, target.record)
    if target.record == "delegate":
        target = parse_target(operation.target.lower())
        if target.id not in known:
            raise _Refused(texts.unknown_delegate(target.id))
    return resolve(target, known), known[target.id]


def _parsed(state: Account, field, operation: Operation, today: date, old):
    """The operation's value as the field's type, with a reference naming a record that exists.
    Raises InvalidValue with the value on record."""
    reference = _REFERENCES.get((field.record, field.name))
    try:
        value = parse(field, operation.value, today)
        if reference is not None and value not in account.records(state, reference):
            raise InvalidValue(field, operation.value)
    except InvalidValue as error:
        current = _worded(state, field, old)
        raise InvalidValue(field, error.raw, current, operation.target) from error
    return value


def _swept_readings(before: Account, operations: list[Operation]) -> Counter:
    """Serial -> how many of the meter's readings no operation deletes or moves by name: the
    readings that go with the meter when it is deleted, with no line of their own on the card. An
    operation whose target does not parse is left for its own application to refuse."""
    swept = Counter({m["serial"]: len(before.readings[m["serial"]]) for m in before.meters})
    for operation in operations:
        kind, _, rest = operation.target.partition("|")
        if kind == "reading" and (operation.action == "delete" or operation.field == "serial"):
            swept[rest.partition("|")[0]] -= 1
    return swept


def _deletion_line(state: Account, target: Target, record, swept: Counter) -> str:
    if target.record == "property":
        return texts.property_removed(record["name"])
    if target.record == "apartment":
        return texts.apartment_removed(record["name"])
    if target.record == "meter":
        return texts.meter_removed(record["type"], record["serial"], swept[record["serial"]])
    label = _record_label(state, target, record)
    if target.record == "reading":
        return texts.reading_removed(label, record["value"])
    return texts.tariff_removed(label)


def _deleted(before: Account, state: Account, operation: Operation, swept: Counter) -> Deletion:
    """Deletes the record the model named. One an earlier operation of the plan already removed
    counts as done and keeps its line, as a message naming a meter and its reading means both."""
    target, record = _located(before, operation)
    if target.record == "delegate":
        raise _Refused(texts.delegate_not_removable(target.id))
    if target.id in account.records(state, target.record):
        DELETES[target.record](state, target)
    return Deletion(_deletion_line(before, target, record, swept))


def _applied(
    before: Account, state: Account, operation: Operation, today: date, swept: Counter
) -> Change | Deletion | None:
    """Applies the operation to state; None for a set whose field already holds the value. swept
    is _swept_readings of the plan."""
    if operation.action == "delete":
        return _deleted(before, state, operation, swept)
    target, record = _located(state, operation)
    field = field_for(target.record, operation.field)
    if (field.record, field.name) not in _ATTRIBUTES:
        raise UnknownField(f"{field.record}.{field.name}")
    old = _typed(state, target, field, record, operation.value)
    value = _parsed(state, field, operation, today, old)
    if value == old:
        return None
    label = _record_label(state, target, record)
    worded_old = _worded(state, field, old)
    rewrite = REWRITES.get((field.record, field.name))
    if rewrite is None:
        record[_ATTRIBUTES[(field.record, field.name)]] = value
    else:
        rewrite(state, target, value)
    return Change(label, field.label, worded_old, _worded(state, field, value))


# The record kinds only the owner deletes, the widest deletes in the app. A delegate is not told of
# a step that is the owner's to take.
_OWNER_ONLY_DELETES = ("apartment", "property", "delegate")

# The order deletes run in, so a record is emptied before what holds it is deleted.
_DELETE_ORDER = ("reading", "meter", "tariff", "apartment", "property")


def _application_rank(operation: Operation) -> tuple[int, int]:
    """Plain sets, then deletes by kind, then operations that change their target's id. A field or
    a kind outside the tables ranks anywhere, and fails when it is applied."""
    kind = operation.target.partition("|")[0]
    if operation.action == "delete":
        return 1, _DELETE_ORDER.index(kind) if kind in _DELETE_ORDER else 0
    field = FIELDS.get((kind, operation.field))
    return (2, 0) if field is not None and field.key else (0, 0)


def _in_application_order(operations: list[Operation]) -> list[Operation]:
    """Deletes of one kind run from the highest id down, so a meter's readings go latest first and
    the message's order of its deletes changes nothing. Sets keep the message's order."""
    deletes = [o for o in operations if o.action == "delete"]
    sets = [o for o in operations if o.action != "delete"]
    latest_first = sorted(deletes, key=lambda o: o.target, reverse=True)
    return sorted([*sets, *latest_first], key=_application_rank)


def _earlier_row(earlier: dict, meter) -> dict:
    """The meter's row before the change, from the rows by serial; a renamed meter's is under its
    latest former serial that had a row."""
    serials = [meter["serial"], *reversed(meter["former_serials"])]
    return earlier[next(serial for serial in serials if serial in earlier)]


def _rebilled_line(state: Account, bill_line) -> dict:
    """The line recomputed from its meter's readings at the price and prepaid amount it was billed
    at; a line with no price, or whose meter changed type, takes the price in force on its end
    date, and a changed type takes the apartment's prepaid amount for the new type."""
    serial = bill_line["serial"]
    meter = _meter(state, serial)
    readings = state.readings[serial]
    by_key = {_key(r): r for r in readings}
    computed = billing.line(
        meter, readings, by_key[bill_line["start"]], by_key[bill_line["end"]], state.tariffs, None
    )
    price, amount, changed = computed.price, computed.amount, computed.tariff_changed
    same_type = bill_line["type"] == meter["type"]
    if bill_line["price"] is not None and same_type:
        price = bill_line["price"]
        amount = billing.charge(computed.units, price)
        changed = bill_line["tariff_changed"]
    prepaid = bill_line["prepaid"]
    if not same_type:
        apartment = account.records(state, "apartment")[meter["apartment_id"]]
        prepaid = apartment[PREPAID_FIELDS[meter["type"]]]
    return {
        **bill_line,
        "type": meter["type"],
        "units": computed.units,
        "price": price,
        "amount": amount,
        "tariff_changed": changed,
        "prepaid": prepaid,
        "allowance": billing.allowance(prepaid, computed.start["date"], computed.end["date"]),
    }


def rebill(state: Account):
    """Recomputes every bill of state in place from its readings and tariffs. A bill nothing
    touched comes out as it was stored."""
    for bills in state.bills.values():
        for bill in bills:
            bill["meters"] = [_rebilled_line(state, bill_line) for bill_line in bill["meters"]]
            bill.update(billing.sums(bill["meters"]))


def changed_bills(
    before: Account, after: Account, shown=lambda bill: bill
) -> list[tuple[str, dict]]:
    """(apartment id, bill of after) of each bill whose shown(row) after changes, the whole row by
    default."""
    return [
        (apartment_id, bill)
        for apartment_id, bills in after.bills.items()
        for bill, was in zip(bills, before.bills[apartment_id], strict=True)
        if shown(bill) != shown(was)
    ]


def bill_figures(bill) -> tuple:
    """What a bill's report states of its figures: each line's type, units, price, amount and
    allowance, and the total and amount to pay. A renamed meter changes its lines' serial and none
    of these."""
    lines = [
        (line["type"], line["units"], line["price"], line["amount"], line["allowance"])
        for line in bill["meters"]
    ]
    return (*lines, (bill["total"], bill["to_pay"]))


def _bill_figures(state: Account) -> dict:
    """Key: (apartment id, bill created, the line's position on the bill)
    Value: (the line, its Figures)"""
    return {
        (apartment_id, bill["created"], index): (
            bill_line,
            Figures(bill_line["units"], bill_line["amount"], bill_line["allowance"]),
        )
        for apartment_id, bills in state.bills.items()
        for bill in bills
        for index, bill_line in enumerate(bill["meters"])
    }


def _unbilled_figures(state: Account, key_of) -> dict:
    """Key: key_of(meter)
    Value: (the meter, the ISO day its unbilled stretch starts or None, its Figures or None)"""
    found = {}
    for meter in state.meters:
        readings = state.readings[meter["serial"]]
        start = billing.billing_start(meter, readings)
        rest = billing.unbilled(meter, readings)
        figures = None
        if rest:
            stretch = billing.line(meter, readings, start, rest[-1], state.tariffs, None)
            figures = Figures(stretch.units, stretch.amount)
        found[key_of(meter)] = (meter, None if start is None else start["date"], figures)
    return found


def _shown_figures(f: Figures | None) -> tuple | None:
    """The figures as the card compares them, so two that bill the same are not a change: a zero
    charge bills what no charge does, as a stretch with no use yet shows."""
    if f is None:
        return None
    return f.units, None if f.amount == 0 else f.amount, f.allowance


def _compared(before: Account, after: Account) -> list[FigureChange]:
    """Each bill line, then each meter's unbilled stretch, whose figures differ. A meter is matched
    by its serial before the change, so a rename is compared with itself; a stretch only one side
    has reads as no figures on the other."""
    earlier = account.records(before, "meter")

    def change(
        state: Account,
        apartment_id,
        meter_type,
        serial,
        start,
        before_start,
        billed,
        before_type,
        was,
        now,
    ) -> FigureChange:
        apartment = account.records(state, "apartment")[apartment_id]
        prop = account.records(state, "property")[apartment["property_id"]]
        return FigureChange(
            prop["name"],
            apartment["name"],
            meter_type,
            serial,
            start,
            before_start,
            billed,
            before_type,
            was,
            now,
        )

    changes = []
    old_lines = _bill_figures(before)
    for key, (bill_line, now) in _bill_figures(after).items():
        was_line, was = old_lines[key]
        if _shown_figures(was) != _shown_figures(now):
            start = billing.key_day(bill_line["start"])
            changes.append(
                change(
                    after,
                    key[0],
                    bill_line["type"],
                    bill_line["serial"],
                    start,
                    start,
                    True,
                    was_line["type"],
                    was,
                    now,
                )
            )
    old = _unbilled_figures(before, lambda m: m["serial"])
    new = _unbilled_figures(after, lambda m: _earlier_row(earlier, m)["serial"])
    for key, (meter, start, now) in new.items():
        before_type, was_start, was = meter["type"], None, None
        if key in old:
            before_type, was_start, was = old[key][0]["type"], old[key][1], old[key][2]
        if _shown_figures(was) != _shown_figures(now):
            changes.append(
                change(
                    after,
                    meter["apartment_id"],
                    meter["type"],
                    meter["serial"],
                    start if now is not None else was_start,
                    was_start,
                    False,
                    before_type,
                    was,
                    now,
                )
            )
    for key, (meter, start, was) in old.items():
        if key not in new and was is not None:
            changes.append(
                change(
                    before,
                    meter["apartment_id"],
                    meter["type"],
                    meter["serial"],
                    start,
                    start,
                    False,
                    meter["type"],
                    was,
                    None,
                )
            )
    return changes


def _negative_line_refusals(state: Account) -> list[str]:
    """A bill line the rebill leaves with negative units, its value running back with no reset:
    no bill counts such a stretch, so the change is refused, naming the bill and the fall."""
    refusals = []
    for apartment_id, bills in state.bills.items():
        for bill in bills:
            for bill_line in bill["meters"]:
                if bill_line["units"] >= 0:
                    continue
                readings = state.readings[bill_line["serial"]]
                by_key = {_key(r): r for r in readings}
                start, end = by_key[bill_line["start"]], by_key[bill_line["end"]]
                earlier, later = billing.first_drop(readings, start, end)
                named = _bill_named(state, apartment_id, bill)
                refusals.append(
                    texts.bill_line_runs_back(
                        bill_line["type"], bill_line["serial"], *named, earlier, later
                    )
                )
    return refusals


def repriced(before: Account, after: Account) -> list[FigureChange]:
    """The figures that differ in after, a copy of before whose tariffs alone changed; rebills
    after."""
    rebill(after)
    return _compared(before, after)


def _addresses(state: Account) -> set[str]:
    return {d["email"] for d in state.delegates}


def _repeated_delegates(state: Account) -> set[str]:
    addresses = Counter(d["email"] for d in state.delegates)
    return {address for address, count in addresses.items() if count > 1}


def lost_and_gained(before: Account, after: Account) -> tuple[list[str], list[str]]:
    """The addresses that leave the account and those that join it, judged by the two sets, so that
    a message moving one delegate onto an address another leaves names only the two affected."""
    was, now = _addresses(before), _addresses(after)
    return sorted(was - now), sorted(now - was)


def _access_lines(before: Account, after: Account) -> list[str]:
    lost, gained = lost_and_gained(before, after)
    return [
        *[texts.access_lost(address) for address in lost],
        *[texts.access_gained(address) for address in gained],
    ]


def _clashing_names(state: Account) -> set[tuple]:
    """(property id or None, name) pairs held by two records: a name repeats neither among the
    properties nor among one property's apartments."""
    names = Counter((None, p["name"]) for p in state.properties)
    names.update((a["property_id"], a["name"]) for a in state.apartments)
    return {key for key, count in names.items() if count > 1}


def _name_refusals(before: Account, after: Account) -> list[str]:
    properties = account.records(after, "property")
    refusals = []
    for parent, name in sorted(
        _clashing_names(after) - _clashing_names(before), key=lambda clash: clash[1]
    ):
        if parent is None:
            refusals.append(texts.duplicate_property(name))
        else:
            refusals.append(texts.duplicate_apartment(name, properties[parent]["name"]))
    return refusals


def _out_of_order(readings: list) -> list[tuple[dict, dict]]:
    """Neighboring readings whose value falls with no reset between them."""
    return [
        (earlier, later)
        for earlier, later in pairwise(readings)
        if later["value"] < earlier["value"] and not later["resets"]
    ]


def _order_warnings(before: Account, after: Account) -> list[str]:
    """Only pairs the change brought about, since an earlier fall is not this change's doing."""
    known = [pair for readings in before.readings.values() for pair in _out_of_order(readings)]
    return [
        texts.out_of_order(serial, earlier, later)
        for serial, readings in after.readings.items()
        for earlier, later in _out_of_order(readings)
        if (earlier, later) not in known
    ]


def _display_checks(before: Account, after: Account) -> tuple[list[str], list[str]]:
    """A photo's number is looked up by the meter's display choice, so a single counter, which
    has no such position, must keep none. On a two-number display, the other number was never
    stored, so the card lists the readings the change leaves as they are. A merge is no such
    change: the card only says which of two different choices stays."""
    refusals, warnings = [], []
    earlier = account.records(before, "meter")
    merged = _merged(before, after)
    for meter in after.meters:
        serial = meter["serial"]
        taken = [gone["display_choice"] for gone, kept in merged if kept["serial"] == serial]
        if meter["display_choice"] in [_earlier_row(earlier, meter)["display_choice"], *taken]:
            continue
        if meter["type"] != _SINGLE_COUNTER:
            warnings.extend(
                texts.display_past_readings(meter["type"], serial, after.readings[serial])
            )
        elif meter["display_choice"] is not None:
            refusals.append(texts.single_counter_display(serial))
    for gone, kept in merged:
        if None not in (gone["display_choice"], kept["display_choice"]) and (
            gone["display_choice"] != kept["display_choice"]
        ):
            warnings.append(
                texts.merged_display_differs(
                    kept["type"], kept["serial"], account.display_position(kept)
                )
            )
    return refusals, warnings


def _same_day_clashes(state: Account) -> set[tuple]:
    """(serial, date) pairs a meter holds two readings on."""
    days = Counter(
        (serial, r["date"]) for serial, readings in state.readings.items() for r in readings
    )
    return {day for day, count in days.items() if count > 1}


def _repeated_tariffs(state: Account) -> set[str]:
    dates = Counter(t["effective_date"] for t in state.tariffs)
    return {effective for effective, count in dates.items() if count > 1}


def _new(find, before: Account, after: Account) -> list:
    """What find sees in after and not in before, since a fault already on record is not this
    change's doing and must not block it."""
    return sorted(find(after) - find(before))


def _live_meter_refusals(before: Account, after: Account) -> list[str]:
    """A live meter that comes to another apartment or type, or back from retirement, where
    another live meter of that type stands. A retired meter holds no such place, so it moves
    freely."""
    earlier = account.records(before, "meter")
    apartments = account.records(after, "apartment")
    live = [m for m in after.meters if m["retired_at"] is None]
    refusals = []
    for meter in live:
        place = (meter["apartment_id"], meter["type"])
        was = _earlier_row(earlier, meter)
        if was["retired_at"] is None and place == (was["apartment_id"], was["type"]):
            continue
        if place in [(m["apartment_id"], m["type"]) for m in live if m is not meter]:
            refusals.append(texts.live_meter_exists(meter["type"], apartments[place[0]]["name"]))
    return refusals


def _merged(before: Account, after: Account) -> list[tuple[dict, dict]]:
    """(gone row, kept row), both from before, for each meter that took another's readings: one
    that gained a former serial still in use before."""
    earlier = account.records(before, "meter")
    pairs = []
    for meter in after.meters:
        if meter["serial"] in earlier:
            kept = earlier[meter["serial"]]
            new_serials = set(meter["former_serials"]) - set(kept["former_serials"])
            pairs.extend((earlier[s], kept) for s in sorted(new_serials & earlier.keys()))
    return pairs


def _bill_refusals(before: Account, after: Account) -> list[str]:
    """Each bill of before whose lines no longer stand in after: the bill gone with its apartment,
    or a line whose meter is gone, merged away or moved, or lacks one of its edge readings. A meter
    named on two bills is refused once, naming the latest."""
    refusals = {}
    for apartment_id, bills in before.bills.items():
        now = {b["created"]: b for b in after.bills.get(apartment_id, [])}
        for was in bills:
            bill = now.get(was["created"], was)
            for bill_line in bill["meters"]:
                if bill is was or not _line_stands(after, apartment_id, bill_line):
                    named = _bill_named(before, apartment_id, was)
                    refusals[bill_line["serial"]] = texts.billed_meter_locked(
                        bill_line["type"], bill_line["serial"], *named
                    )
    return list(refusals.values())


def _line_stands(state: Account, apartment_id, bill_line) -> bool:
    meters = account.records(state, "meter")
    serial = bill_line["serial"]
    if serial not in meters or meters[serial]["apartment_id"] != apartment_id:
        return False
    keys = {_key(r) for r in state.readings[serial]}
    return {bill_line["start"], bill_line["end"]} <= keys


def _late_warnings(before: Account, after: Account) -> list[str]:
    """A reading the change makes late, named with the end of the bill that covers its date. A row
    is followed by its seq, so a renamed meter's late readings read as they were."""
    was_late = {r["seq"] for rows in before.readings.values() for r in rows if r.get("late")}
    warnings = []
    for meter in after.meters:
        readings = after.readings[meter["serial"]]
        for r in readings:
            if r.get("late") and r["seq"] not in was_late:
                bills = after.bills[meter["apartment_id"]]
                end = billing.covering_end(meter, readings, bills, r["date"])
                warnings.append(
                    texts.reading_turns_late(
                        meter["type"], meter["serial"], parse_iso(r["date"]), parse_iso(end)
                    )
                )
    return warnings


def _removal_lines(before: Account, after: Account, swept: Counter) -> list[str]:
    """Every record the change removes rather than renames, and every replacement it undoes."""
    earlier = account.records(before, "meter")
    known = {s for m in after.meters for s in (m["serial"], *m["former_serials"])}
    lines = [
        texts.meter_removed(m["type"], m["serial"], swept[m["serial"]])
        for m in before.meters
        if m["serial"] not in known
    ]
    for meter in after.meters:
        was = earlier.get(meter["serial"])
        if (
            was is not None
            and was["retired_at"] is not None
            and meter["retired_at"] is None
            and was["former_serials"] == meter["former_serials"]
        ):
            lines.append(texts.replacement_undone(meter["type"], meter["serial"]))
    apartments_left = account.records(after, "apartment")
    properties_left = account.records(after, "property")
    lines.extend(
        texts.apartment_removed(a["name"])
        for a in before.apartments
        if a["id"] not in apartments_left
    )
    lines.extend(
        texts.property_removed(p["name"])
        for p in before.properties
        if p["id"] not in properties_left
    )
    return lines


def check(before: Account, after: Account, swept: Counter) -> tuple[list[str], list[str]]:
    """The refusals and warnings of the change from before to after. A value out of order is a
    warning, because fixing two wrong readings passes through an out-of-order state. The bills'
    check speaks only where no other rule did, and a reading turned late is named only when
    nothing is refused, since only then do its bills stand."""
    display_refusals, display_warnings = _display_checks(before, after)
    refusals = [
        *_name_refusals(before, after),
        *display_refusals,
        *[
            texts.same_day_clash(serial, parse_iso(day))
            for serial, day in _new(_same_day_clashes, before, after)
        ],
        *_live_meter_refusals(before, after),
        *[texts.duplicate_tariff(parse_iso(d)) for d in _new(_repeated_tariffs, before, after)],
        *[texts.delegate_exists(a) for a in _new(_repeated_delegates, before, after)],
    ]
    refusals = refusals or _bill_refusals(before, after)
    warnings = [
        *_order_warnings(before, after),
        *display_warnings,
        *([] if refusals else _late_warnings(before, after)),
        *_removal_lines(before, after, swept),
        *_access_lines(before, after),
    ]
    return refusals, warnings


def _refuse_crossing_serials(before: Account, operations: list[Operation]):
    """Refuses a rename onto a serial that exists when the same operations rename the meter holding
    it: chains through it, rotations and swaps read differently in each order. A chain through a
    new serial holds no such meter."""
    renames = [
        (o.target.partition("|")[2], o.value.strip())
        for o in operations
        if o.target.startswith("meter|") and o.field == "serial" and o.value is not None
    ]
    existing = account.records(before, "meter")
    renamed = {old for old, new in renames if old != new}
    if any(new in existing and new in renamed for _, new in renames):
        raise _Refused(texts.one_serial_at_a_time())


def address_refusal(store, address: str) -> str | None:
    """Why the address cannot become a delegate, or None. One access row cannot hold two roles, so
    an address keeps a delegate row it has elsewhere and an account that holds records or delegates
    of its own. An owner row of an empty account, which any sign-in leaves, is free to replace. One
    text answers both, so an owner learns nothing of what another account holds.

    This is a read, not a condition of the write: a transaction cannot test that an account holds
    nothing. Records that arrive between it and the write stay under that address, recoverable."""
    row = store.access_get(address.lower())
    if row is None:
        return None
    if row["role"] != OWNER:
        return texts.address_taken()
    reads = (store.properties, store.apartments, store.meters, store.tariffs, store.delegates)
    return texts.address_taken() if any(read(row["account"]) for read in reads) else None


def access_refusals(store, before: Account, after: Account) -> list[str]:
    """address_refusal of each address the change gives the account to."""
    found = [address_refusal(store, a) for a in lost_and_gained(before, after)[1]]
    return [refusal for refusal in found if refusal is not None]


def _needs_owner(operation: Operation) -> bool:
    kind = operation.target.partition("|")[0]
    if operation.action == "delete":
        return kind in _OWNER_ONLY_DELETES
    field = FIELDS.get((kind, operation.field))
    return field is not None and field.owner_only


def _refuse_for_role(operations: list[Operation], role: str):
    if role != OWNER and any(_needs_owner(o) for o in operations):
        raise _Refused(texts.owner_only())


def _removes_history(before: Account, after: Account) -> bool:
    """True when after lacks a property, an apartment or a meter that held more than one reading.
    A renamed or merged meter stays known by its former serial. One reading is a link its maker
    undoes, and the place made for it goes with it, by the rule of a meter's last reading."""
    known = {s for m in after.meters for s in (m["serial"], *m["former_serials"])}
    apartments_left = account.records(after, "apartment")
    properties_left = account.records(after, "property")
    held = {a["id"]: len(account.apartment_readings(before, a["id"])) for a in before.apartments}
    counts = [len(before.readings[m["serial"]]) for m in before.meters if m["serial"] not in known]
    counts.extend(count for a, count in held.items() if a not in apartments_left)
    counts.extend(
        sum(held[a["id"]] for a in before.apartments if a["property_id"] == p["id"])
        for p in before.properties
        if p["id"] not in properties_left
    )
    return any(count > 1 for count in counts)


def _refuse_removal_for_role(before: Account, after: Account, role: str):
    """Judged on the result, so no wider delete or cascade gets past a delegate."""
    if role != OWNER and _removes_history(before, after):
        raise _Refused(texts.owner_only())


def plan(before: Account, operations: list[Operation], today: date, role: str) -> Plan:
    """Applies the operations to a copy of before, by _in_application_order, for a user of the
    role, then rebills the copy. Raises UnknownTarget, UnknownField or InvalidValue for an
    operation that cannot be applied; before is never changed. A change over one transaction's
    rows is a refusal naming its size."""
    after = before.copy()
    ordered = _in_application_order(operations)
    swept = _swept_readings(before, ordered)
    try:
        _refuse_for_role(ordered, role)
        _refuse_crossing_serials(before, ordered)
        applied = [_applied(before, after, operation, today, swept) for operation in ordered]
        _refuse_removal_for_role(before, after, role)
    except _Refused as refused:
        return Plan(after, [], [], [str(refused)], [])
    changes = [change for change in applied if change is not None]
    refusals, warnings = check(before, after, swept)
    if refusals:
        return Plan(after, changes, [], refusals, warnings)
    rebill(after)
    negative = _negative_line_refusals(after)
    if negative:
        return Plan(after, changes, [], negative, warnings)
    size = account.diff(before, after).size()
    if size > MAX_TRANSACTION_ITEMS:
        return Plan(after, changes, [], [texts.correction_too_large(size)], warnings)
    return Plan(after, changes, _compared(before, after), [], warnings)
