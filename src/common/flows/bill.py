"""Bill flow: bills chosen meters of one apartment, each from its billing start to an end reading,
once the owner confirms a summary card. A bill writes nothing before that confirmation.

Which meters: the apartment's live meters of the requested types, and its retired ones that still
have an unbilled stretch, each as its own line. A meter whose stretch would count negative units,
its value running back with no reset, is left out, named with the two readings where it falls,
so no bill ever counts a negative stretch. Where each ends: its latest reading when no end
date was named; with one, the reading on that day, else the one reading on either side of it, and
a question when there is one on each side. A relative span ends today unless an end date is
named, and its start (months back, by default the apartment's hint) serves only for the note a
card adds when a named start is not a meter's billing start, since a bill always starts there.

Steps, each for the first meter that needs it, then the summary:
- end_<serial>: the requested end date falls between two readings; the buttons pick one.
- newer_<serial>: the meter has no reading after its billing start, so it has nothing to bill. A
  photo of it, or a typed value, which becomes a reading card dated today, parks the card so the
  reading's card shows, and the confirmed reading brings the card back; none leaves the meter
  out, named as unbilled since its billing start.
- summary: each meter's start and end readings, units, price and amount, its prepaid allowance and
  charge after it, the total and the amount due when the bill has more than one line, the amount to
  pay rounded down to tens, and the meters left out. Typed text corrects the end date of every meter
  (an edit of date), or, as a bill request, keeps only the meter types it names or moves their end
  date.

Saving writes the bill and each meter's billed_to in one transaction conditioned on the
billed_to the card was computed from; a bill saved meanwhile for any of its meters drops the
card, as does a refresh that finds one. A saved bill clears the apartment's declined
suggestion, is marked for its report, and asks for tariffs when a meter has no price.

Cancelling: a cancel step card names the apartment's latest bill. Confirming deletes it and
moves each of its meters' billed_to back to the bill's start, or to None for a meter it billed
first, in one transaction conditioned on billed_to still being the bill's end. Only a bill that
is the latest for each of its meters can be cancelled, so a bill saved meanwhile for one of them
drops the card, naming the meter. A bill whose report was emailed gets an email saying it is
void; one never reported leaves nothing behind, its request for tariffs included.

Updating: an update step card compares, for each requested meter type, the apartment's latest bill
holding a line of that type with the same bill at the price in force on each such line's end date
and the apartment's current prepaid amount. Lines of other types keep their figures. Confirming
writes the changed figures and marks each bill's corrected report; with nothing to change no card
shows.

Building blocks:
- start / request: a new bill for an apartment, from the owner's request or a suggestion
- cancel: the card that cancels an apartment's latest bill
- update: the card that brings the latest bill to the current tariffs and prepaid amounts
- card / form / default_field / edit / after_edit / refresh / answer: the flow's interface
- park_waiting / resume / waiting_for: the newer question set aside while a photo is read,
  shown again after a reading of the apartment is saved
- due_for_bill / mark_vacant: the meters the daily greeting names, and the vacant mark that
  silences them
- _resolve: the meters' lines, or the question one of them raises, from the stored records
"""

from datetime import date

from common import report, texts
from common.billing import (
    allowance,
    apartment_meters,
    billing_start,
    end_choice,
    first_drop,
    key_day,
    line,
    past_hint,
    priced,
    span,
    sums,
    unbilled,
)
from common.dates import add_months, parse_iso, stamp_day
from common.fields import MAX_MONTHS, METER_TYPES, MIN_MONTHS, PREPAID_FIELDS
from common.flows import (
    AWAITING,
    PARKED,
    CardGone,
    Reply,
    apply_edits,
    ask,
    decide,
    drop,
    live_apartment,
    make_card,
    meter_photo,
    new_item,
    not_understood,
    place,
    place_question,
    tariffs,
)
from common.log import get_logger
from common.store import BillRaced, reading_key

logger = get_logger(__name__)

KIND = "bill"
SUMMARY = "summary"
END = "end_"
NEWER = "newer_"
CANCEL = "cancel"
UPDATE = "update"


def _key(reading) -> str:
    return reading_key(reading["date"], reading["seq"])


def _reading(reading) -> dict:
    """A reading as a card holds it: what it shows, and the key a bill records."""
    return {"value": reading["value"], "date": reading["date"], "key": _key(reading)}


def card(item) -> dict:
    data = item["data"]
    step = item["step"]
    if step == UPDATE:
        text = texts.bill_update_card(data["property"], data["apartment"], data["changes"])
        return make_card(item, "bill_update", text, ["confirm"])
    if step == CANCEL:
        text = texts.bill_cancel_card(
            data["property"],
            data["apartment"],
            parse_iso(data["start"]),
            parse_iso(data["end"]),
            parse_iso(data["created_on"]),
            data["sums"],
            data["reported"],
        )
        return make_card(item, "bill_cancel", text, ["confirm"])
    if step == SUMMARY:
        text = texts.bill_card(
            data["property"],
            data["apartment"],
            data["lines"],
            _notes(data),
            _left_out(data),
            data["sums"],
        )
        return make_card(item, KIND, text, ["confirm"])
    question = data["question"]
    if step.startswith(END):
        before, after = question["before"], question["after"]
        text = texts.bill_end_card(
            question["type"], question["serial"], parse_iso(question["day"]), before, after
        )
        labels = texts.bill_end_labels(parse_iso(before["date"]), parse_iso(after["date"]))
        return make_card(item, "bill_end", text, ["before", "after"], labels)
    since = None if question["since"] is None else parse_iso(question["since"])
    text = texts.bill_newer_card(question["type"], question["serial"], since)
    return make_card(item, "bill_newer", text, ["none"])


def _notes(data) -> list[str]:
    return [
        texts.bill_start_note(meter_type, parse_iso(start), billed)
        for meter_type, start, billed in data["notes"]
    ]


def _left_out(data) -> list[str]:
    """The meters the bill leaves out: those it asked about and those whose value runs back."""
    return [
        *[
            texts.bill_left_out(meter_type, serial, None if since is None else parse_iso(since))
            for meter_type, serial, since in data["left"]
        ],
        *[
            texts.bill_runs_back(meter_type, serial, earlier, later)
            for meter_type, serial, earlier, later in data["fell"]
        ],
    ]


def form(item) -> dict:
    """The newer question takes the meter's reading; the cancel card nothing; any other step the
    end date of every meter included, shown when they share one."""
    if item["step"] in (CANCEL, UPDATE):
        return {}
    if item["step"].startswith(NEWER):
        return {"value": None}
    data = item["data"]
    ends = {data["end_dates"][t] for t in data["types"]}
    return {"date": ends.pop() if len(ends) == 1 else None}


def default_field(item) -> str | None:
    if item["step"] in (CANCEL, UPDATE):
        return None
    return "value" if item["step"].startswith(NEWER) else "date"


def edit(engine, user, item, field, value):
    data = item["data"]
    if field == "value":
        data["value"] = value
    else:
        _set_end(data, data["types"], value)


def _set_end(data, meter_types, day):
    """Moves the end date of meter_types; the ends chosen between two readings no longer apply."""
    for meter_type in meter_types:
        data["end_dates"][meter_type] = day
    data["ends"] = {}


def after_edit(engine, user, item) -> list[Reply]:
    """A value typed on the newer question becomes the meter's reading card; the bill waits,
    parked, until a reading of the apartment is saved."""
    if item["step"].startswith(NEWER):
        value = item["data"].pop("value")
        engine.store.put_pending(user.email, item)
        return meter_photo.typed(engine, user, item["data"]["question"]["serial"], value)
    return _advance(engine, user, item)


def refresh(engine, user, item):
    """Re-reads the apartment, its meters and their readings. A card is for the billing starts
    it was computed from: once another bill has moved one, it is done."""
    if item["step"] == CANCEL:
        _cancel_view(engine, user, item["data"])
        return
    if item["step"] == UPDATE:
        if not _update_view(engine, user, item["data"]):
            raise CardGone(texts.bill_up_to_date(item["data"]["apartment"]))
        return
    data = item["data"]
    apartment = live_apartment(engine, user, data["apartment_id"])
    billed_to = {m["serial"]: m["billed_to"] for m in engine.store.meters(user.account)}
    if any(
        serial in billed_to and billed_to[serial] != billed
        for serial, billed in data["billed_to"].items()
    ):
        raise CardGone(texts.bill_raced(apartment["name"]))
    _name(engine, user, data)
    _resolve(engine, user, item)
    if item["step"] == SUMMARY and not data["lines"]:
        raise CardGone(texts.bill_nothing(data["apartment"], _left_out(data)))


def _name(engine, user, data):
    apartment, prop = place(engine, user, data["apartment_id"])
    data.update(apartment=apartment["name"], property=prop["name"])


def _candidates(engine, user, apartment_id, meter_types) -> list[tuple[dict, list]]:
    """(meter, readings) of the apartment's live meters of meter_types and of its retired ones
    with an unbilled stretch, by type, then serial."""
    meters = [
        m
        for m in engine.store.meters(user.account)
        if m["apartment_id"] == apartment_id and m["type"] in meter_types
    ]
    found = []
    for meter in sorted(meters, key=lambda m: (m["type"], m["serial"])):
        readings = engine.store.readings(user.account, meter["serial"])
        if meter["retired_at"] is None or unbilled(meter, readings):
            found.append((meter, readings))
    return found


def _resolve(engine, user, item):
    """Sets the item's step and data from the stored records: the question the first meter that
    needs one raises, else the summary's lines. Records each meter's billed_to as read, which the
    save is conditioned on."""
    data = item["data"]
    tariff_rows = engine.store.tariffs(user.account)
    apartment = live_apartment(engine, user, data["apartment_id"])
    data["billed_to"] = {}
    lines, notes, left, fell = [], [], [], []
    for meter, readings in _candidates(engine, user, data["apartment_id"], data["types"]):
        serial, meter_type = meter["serial"], meter["type"]
        data["billed_to"][serial] = meter["billed_to"]
        start = billing_start(meter, readings)
        since = None if start is None else start["date"]
        if serial in data["left_out"]:
            left.append([meter_type, serial, since])
            continue
        later = unbilled(meter, readings)
        if not later:
            data["question"] = {"type": meter_type, "serial": serial, "since": since}
            item["step"] = NEWER + serial
            return
        end = _end(data, meter, readings, start, later)
        if end is None:
            item["step"] = END + serial
            return
        prepaid = apartment[PREPAID_FIELDS[meter_type]]
        bill_line = line(meter, readings, start, end, tariff_rows, prepaid)
        if bill_line.units < 0:
            earlier, later = first_drop(readings, start, end)
            fell.append([meter_type, serial, _reading(earlier), _reading(later)])
            continue
        lines.append(bill_line)
        named = data["named_start"]
        if named is not None and start["date"] != named:
            notes.append([meter_type, start["date"], meter["billed_to"] is not None])
    stored = [_line(bill_line) for bill_line in lines]
    data.update(lines=stored, notes=notes, left=left, fell=fell, sums=sums(stored))
    item["step"] = SUMMARY


def _end(data, meter, readings, start, later) -> dict | None:
    """The meter's end reading: one chosen between two readings, else its latest when no end date
    was named, else the reading the date means. None when the date falls between two readings,
    with the question about them in the data."""
    chosen = {_key(r): r for r in later}
    serial = meter["serial"]
    if serial in data["ends"] and data["ends"][serial] in chosen:
        return chosen[data["ends"][serial]]
    day = data["end_dates"][meter["type"]]
    if day is None:
        return later[-1]
    choice = end_choice(readings, start, day)
    if choice.exact is not None:
        return choice.exact
    if choice.before is not None and choice.after is not None:
        data["question"] = {
            "type": meter["type"],
            "serial": serial,
            "day": day,
            "before": _reading(choice.before),
            "after": _reading(choice.after),
        }
        return None
    return choice.after if choice.before is None else choice.before


def _line(bill_line) -> dict:
    return {
        "serial": bill_line.serial,
        "type": bill_line.type,
        "start": _reading(bill_line.start),
        "end": _reading(bill_line.end),
        "units": bill_line.units,
        "price": bill_line.price,
        "amount": bill_line.amount,
        "tariff_changed": bill_line.tariff_changed,
        "prepaid": bill_line.prepaid,
        "allowance": bill_line.allowance,
    }


def _advance(engine, user, item) -> list[Reply]:
    _resolve(engine, user, item)
    data = item["data"]
    if item["step"] == SUMMARY and not data["lines"]:
        nothing = texts.bill_nothing(data["apartment"], _left_out(data))
        return drop(engine, user, item, [Reply(nothing)])
    return ask(engine, user, item, item["step"], card)


def _waiting(engine, user, apartment_id) -> list[dict]:
    """The user's items making a bill of the apartment; a cancel card makes none."""
    return [
        i
        for i in engine.store.pending(user.email)
        if i["kind"] == KIND and i["step"] != CANCEL and i["data"]["apartment_id"] == apartment_id
    ]


def start(
    engine,
    user,
    apartment_id,
    types: list[str],
    start_date=None,
    end_date=None,
    relative_span=False,
    months_back=None,
) -> list[Reply]:
    """A bill of the apartment's meters of types. A relative span reaches months_back months
    back from today, the apartment's hint when None, and ends today unless an end date is named.
    A new bill replaces one the user still has waiting for the apartment."""
    apartment, _ = place(engine, user, apartment_id)
    if months_back is not None and not MIN_MONTHS <= months_back <= MAX_MONTHS:
        return [Reply(texts.bill_months_invalid(months_back, MIN_MONTHS, MAX_MONTHS))]
    if not _candidates(engine, user, apartment_id, types):
        return [Reply(texts.bill_no_meters(apartment["name"], types))]
    named_start = start_date
    if relative_span:
        today = engine.clock()
        months = apartment["hint_months"] if months_back is None else months_back
        named_start = add_months(today, -months).isoformat()
        if end_date is None:
            end_date = today.isoformat()
    for waiting in _waiting(engine, user, apartment_id):
        drop(engine, user, waiting, [])
    data = {
        "apartment_id": apartment_id,
        "types": [t for t in METER_TYPES if t in types],
        "named_start": named_start,
        "end_dates": {t: end_date for t in METER_TYPES},
        "ends": {},
        "left_out": [],
        "billed_to": {},
    }
    _name(engine, user, data)
    item = new_item(engine.stamp(), KIND, AWAITING, SUMMARY, data)
    return _advance(engine, user, item)


def request(engine, user, intent) -> list[Reply]:
    """A bill intent typed with no card pending; no meter types named means every type."""
    types = list(METER_TYPES) if intent.meter_types is None else intent.meter_types
    return place_question.with_apartment(
        engine,
        user,
        intent,
        lambda apartment: start(
            engine,
            user,
            apartment["id"],
            types,
            intent.start_date,
            intent.end_date,
            intent.relative_span is True,
            intent.months_back,
        ),
    )


def answer(engine, user, item, action) -> list[Reply]:
    if item["step"] == CANCEL:
        return _answer_cancel(engine, user, item, action)
    if item["step"] == UPDATE:
        return _answer_update(engine, user, item, action)
    key, intent = decide(engine, item, action)
    data = item["data"]
    step = item["step"]
    if key == "reject":
        return drop(engine, user, item, [Reply(texts.bill_cancelled())])
    if key == "edit":
        return apply_edits(engine, user, item, intent.operations)
    if key == "bill":
        _rescope(data, intent)
        return _advance(engine, user, item)
    if step == SUMMARY and key == "confirm":
        return _save(engine, user, item)
    if step.startswith(END) and key in ("before", "after"):
        question = data["question"]
        data["ends"][question["serial"]] = question[key]["key"]
        return _advance(engine, user, item)
    if step.startswith(NEWER) and key == "none":
        data["left_out"].append(data["question"]["serial"])
        return _advance(engine, user, item)
    return not_understood(card(item), key)


def _rescope(data, intent):
    """A bill request typed on the card: with an end date, it moves the end of the types it names,
    or of every type included, and includes them; else the types it names are the ones kept."""
    if intent.end_date is not None:
        named = data["types"] if intent.meter_types is None else intent.meter_types
        _set_end(data, named, intent.end_date)
        data["types"] = [t for t in METER_TYPES if t in data["types"] or t in named]
    elif intent.meter_types is not None:
        data["types"] = [t for t in METER_TYPES if t in intent.meter_types]


def _save(engine, user, item) -> list[Reply]:
    """Writes the bill the card shows, conditioned on the billed_to it was computed from."""
    data = item["data"]
    lines = data["lines"]
    created = engine.stamp()
    bill = {
        "created": created,
        "meters": [
            {
                "serial": bill_line["serial"],
                "type": bill_line["type"],
                "start": bill_line["start"]["key"],
                "end": bill_line["end"]["key"],
                "units": bill_line["units"],
                "price": bill_line["price"],
                "amount": bill_line["amount"],
                "tariff_changed": bill_line["tariff_changed"],
                "prepaid": bill_line["prepaid"],
                "allowance": bill_line["allowance"],
            }
            for bill_line in lines
        ],
        **data["sums"],
        "report_sent_at": None,
    }
    starts = {bill_line["serial"]: data["billed_to"][bill_line["serial"]] for bill_line in lines}
    ends = {bill_line["serial"]: bill_line["end"]["key"] for bill_line in lines}
    apartment_id = data["apartment_id"]
    try:
        engine.store.save_bill(user.account, apartment_id, bill, starts, ends)
    except BillRaced:
        return drop(engine, user, item, [Reply(texts.bill_raced(data["apartment"]))])
    engine.store.update_apartment(user.account, apartment_id, bill_declined_on=None)
    engine.report_due(apartment_id, created)
    saved = texts.bill_saved(data["property"], data["apartment"], data["sums"])
    replies = drop(engine, user, item, [Reply(saved)])
    return [*replies, *tariffs.ask_after_bill(engine, user, lines)]


def cancel(engine, user, intent) -> list[Reply]:
    """A cancel_bill intent typed with no card pending: the card naming the apartment's latest
    bill."""

    def ask_cancel(apartment):
        bills = engine.store.bills(user.account, apartment["id"])
        if not bills:
            return [Reply(texts.no_bills(apartment["name"]))]
        latest = max(bills, key=lambda b: b["created"])
        data = {"apartment_id": apartment["id"], "created": latest["created"]}
        _cancel_view(engine, user, data)
        item = new_item(engine.stamp(), KIND, AWAITING, CANCEL, data)
        return ask(engine, user, item, CANCEL, card)

    return place_question.with_apartment(engine, user, intent, ask_cancel)


def _cancel_view(engine, user, data):
    """Sets what the cancel card shows from the stored bill. Raises CardGone when the bill is gone,
    or when another bill of one of its meters was saved after it."""
    apartment = live_apartment(engine, user, data["apartment_id"])
    bills = engine.store.bills(user.account, data["apartment_id"])
    named = [b for b in bills if b["created"] == data["created"]]
    if not named:
        raise CardGone(texts.bill_cancel_raced(apartment["name"]))
    [bill] = named
    later = _serials(b for b in bills if b["created"] > bill["created"])
    for bill_line in bill["meters"]:
        if bill_line["serial"] in later:
            raise CardGone(texts.bill_not_latest(bill_line["type"], bill_line["serial"]))
    _name(engine, user, data)
    start, end = span(bill)
    data.update(
        start=start.isoformat(),
        end=end.isoformat(),
        created_on=report.created_on(bill).isoformat(),
        sums={key: bill[key] for key in ("total", "due", "to_pay")},
        reported=bill["report_sent_at"] is not None,
    )


def update(engine, user, intent) -> list[Reply]:
    """An update_bill intent: the card comparing the latest bill of each named meter type, or of
    every type, with the same bill at the current tariffs and prepaid amounts."""

    def ask_update(apartment):
        data = {
            "apartment_id": apartment["id"],
            "types": list(METER_TYPES if intent.meter_types is None else intent.meter_types),
        }
        _name(engine, user, data)
        latest = _latest_by_type(engine.store.bills(user.account, apartment["id"]), data["types"])
        covered = {t for types in latest.values() for t in types}
        missing = [t for t in data["types"] if t not in covered]
        replies = [Reply(texts.no_bill_to_update(apartment["name"], missing))] if missing else []
        if not latest:
            return replies
        if not _update_view(engine, user, data):
            return [*replies, Reply(texts.bill_up_to_date(apartment["name"]))]
        item = new_item(engine.stamp(), KIND, AWAITING, UPDATE, data)
        return [*replies, *ask(engine, user, item, UPDATE, card)]

    return place_question.with_apartment(engine, user, intent, ask_update)


def _latest_by_type(bills: list, types: list) -> dict[str, list[str]]:
    """Key: the created stamp of the latest bill holding a line of a type
    Value: the types whose latest bill it is"""
    found: dict[str, list[str]] = {}
    for meter_type in types:
        holding = [b for b in bills if any(m["type"] == meter_type for m in b["meters"])]
        if holding:
            latest = max(holding, key=lambda b: b["created"])
            found.setdefault(latest["created"], []).append(meter_type)
    return found


def _updated(bill: dict, types: list, apartment: dict, tariff_rows: list) -> dict:
    """The bill with the lines of types at the price in force on their end date and the
    apartment's current prepaid amount; its other lines as they are."""
    lines = []
    for bill_line in bill["meters"]:
        if bill_line["type"] in types:
            start, end = key_day(bill_line["start"]), key_day(bill_line["end"])
            price, amount, changed = priced(
                bill_line["type"], bill_line["units"], start, end, tariff_rows
            )
            prepaid = apartment[PREPAID_FIELDS[bill_line["type"]]]
            bill_line = {
                **bill_line,
                "price": price,
                "amount": amount,
                "tariff_changed": changed,
                "prepaid": prepaid,
                "allowance": allowance(prepaid, start, end),
            }
        lines.append(bill_line)
    return {**bill, "meters": lines, **sums(lines)}


def _update_view(engine, user, data) -> bool:
    """Sets the changes the update card shows, (before, after) per bill whose shown figures
    change; False when none does, so the card never shows a bill with nothing under it."""
    apartment = live_apartment(engine, user, data["apartment_id"])
    tariff_rows = engine.store.tariffs(user.account)
    bills = engine.store.bills(user.account, data["apartment_id"])
    by_created = {b["created"]: b for b in bills}
    changes = []
    for created, types in _latest_by_type(bills, data["types"]).items():
        before = by_created[created]
        after = _updated(before, types, apartment, tariff_rows)
        if texts.update_lines(before, after):
            changes.append([before, after])
    data["changes"] = changes
    return bool(changes)


def _answer_update(engine, user, item, action) -> list[Reply]:
    key, _ = decide(engine, item, action)
    if key == "reject":
        return drop(engine, user, item, [Reply(texts.bill_not_updated())])
    if key == "confirm":
        return _save_update(engine, user, item)
    return not_understood(card(item), key)


def _save_update(engine, user, item) -> list[Reply]:
    """Writes each changed bill's figures, which the refresh before this answer recomputed, and
    marks its corrected report, naming the report it replaces."""
    data = item["data"]
    for _, after in data["changes"]:
        figures = {key: after[key] for key in ("meters", "total", "due", "to_pay")}
        engine.store.update_bill(user.account, data["apartment_id"], after["created"], **figures)
        sent = after["report_sent_at"]
        engine.report_due(
            data["apartment_id"], after["created"], None if sent is None else stamp_day(sent)
        )
    reply = texts.bill_updated(data["property"], data["apartment"])
    return drop(engine, user, item, [Reply(reply)])


def _serials(bills) -> set[str]:
    """The serials of the meters the bills cover."""
    return {bill_line["serial"] for bill in bills for bill_line in bill["meters"]}


def _answer_cancel(engine, user, item, action) -> list[Reply]:
    key, _ = decide(engine, item, action)
    if key == "reject":
        return drop(engine, user, item, [Reply(texts.bill_kept())])
    if key == "confirm":
        return _cancel(engine, user, item)
    return not_understood(card(item), key)


def _cancel(engine, user, item) -> list[Reply]:
    """Deletes the bill the card names, which the refresh before this answer found the latest for
    each of its meters, so any other bill of one of them is earlier."""
    data = item["data"]
    apartment_id = data["apartment_id"]
    bills = engine.store.bills(user.account, apartment_id)
    [bill] = [b for b in bills if b["created"] == data["created"]]
    earlier = _serials(b for b in bills if b["created"] != bill["created"])
    restored = {
        bill_line["serial"]: bill_line["start"] if bill_line["serial"] in earlier else None
        for bill_line in bill["meters"]
    }
    try:
        engine.store.cancel_bill(user.account, apartment_id, bill, restored)
    except BillRaced:
        return drop(engine, user, item, [Reply(texts.bill_cancel_raced(data["apartment"]))])
    tariffs.drop_unneeded_ask(engine, user)
    voided = texts.bill_voided(
        data["property"], data["apartment"], parse_iso(data["start"]), parse_iso(data["end"])
    )
    replies = [Reply(voided)]
    if bill["report_sent_at"] is not None:
        replies.append(_send_void(engine, user, data, bill))
    return drop(engine, user, item, replies)


def _send_void(engine, user, data, bill) -> Reply:
    """Emails the owner that the cancelled bill's report is void. The bill is already gone, so a
    failure is said in the chat for the owner to pass on by hand, and the turn goes on."""
    try:
        report.send_void(engine.mailer, user.account, data["property"], data["apartment"], bill)
    except Exception:
        logger.exception(
            "sending a void bill email failed apartment=%s bill=%s",
            data["apartment_id"],
            bill["created"],
        )
        return Reply(texts.bill_void_failed(user.account))
    return Reply(texts.bill_void_sent(user.account))


def waiting_for(engine, user, apartment_id) -> bool:
    """True when the user has a bill of the apartment waiting, whose card a saved reading of the
    apartment shows again."""
    return bool(_waiting(engine, user, apartment_id))


def park_waiting(engine, user):
    """Hides every newer question again, as a new photo arrives, so the photo's card shows."""
    for item in engine.store.pending(user.email):
        if item["kind"] == KIND and item["step"].startswith(NEWER) and item["status"] == AWAITING:
            item["status"] = PARKED
            engine.store.put_pending(user.email, item)


def resume(engine, user, meter) -> list[Reply]:
    """Shows again the user's parked bill of the apartment of meter, whose reading was just
    saved, at the step the records now lead to."""
    replies = []
    for item in _waiting(engine, user, meter["apartment_id"]):
        if item["status"] != PARKED:
            continue
        try:
            refresh(engine, user, item)
        except CardGone as gone:
            replies += drop(engine, user, item, [Reply(gone.text)])
            continue
        replies += ask(engine, user, item, item["step"], card)
    return replies


def due_for_bill(engine, user) -> list[tuple[str, str, date, bool]]:
    """(apartment name, meter type, billing start, has a reading after it) of each live meter of a
    non-vacant apartment whose billing start lies the apartment's hint or longer before today."""
    today = engine.clock()
    meters = engine.store.meters(user.account)
    due = []
    for apartment in engine.store.apartments(user.account):
        if apartment["vacant"]:
            continue
        for meter in sorted(apartment_meters(meters, apartment["id"]), key=lambda m: m["type"]):
            readings = engine.store.readings(user.account, meter["serial"])
            start = billing_start(meter, readings)
            if start is None:
                continue
            start_date = parse_iso(start["date"])
            if past_hint(start_date, apartment["hint_months"], today):
                newer = bool(unbilled(meter, readings))
                due.append((apartment["name"], meter["type"], start_date, newer))
    return due


def mark_vacant(engine, user, intent) -> list[Reply]:
    """A vacant intent: the apartment's meters are not suggested for a bill until its next saved
    reading."""

    def mark(apartment):
        engine.store.update_apartment(user.account, apartment["id"], vacant=True)
        return [Reply(texts.marked_vacant(apartment["name"]))]

    return place_question.with_apartment(engine, user, intent, mark)
