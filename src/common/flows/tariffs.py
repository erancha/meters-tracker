"""Tariffs flow: typed prices or a photo of a previous statement become a tariff row after its
card is confirmed; a bill that found no tariff in force asks for them.

Steps: ask -> confirm. ask follows a bill priced without a tariff. It waits on
standby, so it never blocks the queue: its card has no buttons and shows only when no other card
awaits, and typed text with nothing awaiting reaches it only as an edit of its prices or date
(moving it to confirm), a cancel or a question. A statement photo's card replaces any tariffs
item, so at most one waits at a time, and it leaves the queue when its photo is reopened as a
meter's.
confirm shows the prices, the VAT note and the effective date with where it came from (a bill's
end, the date the statement shows, the day its photo was sent); the prices and the date take a
typed edit on either step, and saving writes the row.

A price not given carries forward from the tariff in force on the effective date, recomputed
whenever the date or the given prices change. On a date before every saved tariff the price comes
from the earliest one instead, which the card names, since a saved tariff dated too late is the
usual reason a bill finds none in force; with no tariff saved at all, or one in force that leaves
the type unpriced, that meter type stays unpriced (None). A statement whose prices exclude VAT shows
them but offers no save until prices are typed. Saving reports each bill line and unbilled stretch
whose charge the new row changes, in the same comparison a correction's card shows. It prices each
bill line that had no price, and marks for its report each bill it leaves fully priced.
"""

from common import account, corrections, texts
from common.billing import PRICES, key_day, price_in, tariff_on
from common.dates import parse_iso
from common.flows import (
    AWAITING,
    STANDBY,
    CardGone,
    Reply,
    apply_edits,
    ask,
    card_reply,
    decide,
    drop,
    make_card,
    new_item,
    not_understood,
    price_on,
    tag_photo,
)
from common.model import StatementResult

KIND = "tariffs"
ASK = "ask"
CONFIRM = "confirm"
# The typed answers the standby ask item takes; any other request passes it by.
STANDBY_ANSWERS = ("edit", "set_tariffs", "reject", "explain")
# Card field -> the meter type it prices.
PRICE_FIELDS = {"electricity_price": "electricity", "water_price": "water"}
# Where a card's effective date came from, which the card names; None for a typed date.
FROM_BILL = "bill"
FROM_STATEMENT = "statement"
FROM_SENT_DAY = "sent_day"


def card(item) -> dict:
    data = item["data"]
    carried_from = None if data["carried_from"] is None else parse_iso(data["carried_from"])
    if item["step"] == ASK:
        return make_card(item, "tariffs_ask", texts.tariffs_ask(carried_from), [])
    text = texts.tariffs_card(
        data["prices"],
        parse_iso(data["effective_date"]),
        data["date_from"],
        data["source_image_key"] is not None,
        data["ex_vat"],
        carried_from,
    )
    labels = {"confirm": texts.SAVE_TARIFFS_LABEL}
    return make_card(item, KIND, text, _options(data), labels)


def form(item) -> dict:
    data = item["data"]
    prices = {field: data["prices"][kind] for field, kind in PRICE_FIELDS.items()}
    return {**prices, "effective_date": data["effective_date"]}


def default_field(item) -> str | None:
    """None: a bare number could be either price, so a typed value must name its field."""
    return None


def edit(engine, user, item, field, value):
    data = item["data"]
    if field == "effective_date":
        data.update(effective_date=value, date_from=None)
    else:
        data["ex_vat"] = None
        data["given"][PRICE_FIELDS[field]] = value


def after_edit(engine, user, item) -> list[Reply]:
    _resolve(engine, user, item["data"])
    return ask(engine, user, item, CONFIRM, card)


def refresh(engine, user, item):
    """A carried price is a copy of the tariff in force, and a date from a bill a copy of the
    earliest bill end date with no price, so a correction may change either. Raises CardGone for
    such a request once every one of those readings is priced."""
    data = item["data"]
    if data["date_from"] == FROM_BILL:
        unpriced = _earliest_unpriced(engine, user)
        if unpriced is None:
            raise CardGone(texts.tariffs_not_missing())
        data["effective_date"] = unpriced
    _resolve(engine, user, data)


def _earliest_unpriced(engine, user) -> str | None:
    """The earliest date of a bill line's end reading with no price in force for its meter's
    type."""
    tariffs = engine.store.tariffs(user.account)
    billed = [
        (bill_line["type"], key_day(bill_line["end"]))
        for _, bill in _bills(engine, user)
        for bill_line in bill["meters"]
    ]
    dates = [
        day for meter_type, day in billed if price_in(tariffs, meter_type, parse_iso(day)) is None
    ]
    return min(dates, default=None)


def _bills(engine, user) -> list[tuple[str, dict]]:
    """(apartment id, bill) of every bill in the account."""
    return [
        (apartment["id"], bill)
        for apartment in engine.store.apartments(user.account)
        for bill in engine.store.bills(user.account, apartment["id"])
    ]


def _options(data) -> list[str]:
    priced = any(price is not None for price in data["prices"].values())
    return ["confirm"] if data["ex_vat"] is None and priced else []


def _data(effective_date, date_from, image_key=None) -> dict:
    """date_from names where the effective date came from (FROM_BILL, FROM_STATEMENT or
    FROM_SENT_DAY), None once a typed date replaces it. image_key is the statement photo's key,
    so only a card read from a statement has one. carried_from is the effective date of the
    later tariff a price was carried from, None when none was."""
    return {
        "given": {meter_type: None for meter_type in PRICES},
        "prices": {meter_type: None for meter_type in PRICES},
        "effective_date": effective_date,
        "date_from": date_from,
        "source_image_key": image_key,
        "ex_vat": None,
        "carried_from": None,
    }


def _give(data, prices: dict):
    """Takes each price that was given; a None leaves the earlier one."""
    for meter_type, price in prices.items():
        if price is not None:
            data["given"][meter_type] = price


def _resolve(engine, user, data):
    """Sets the prices the card shows: each given price, else the one carried from the tariff in
    force on the effective date, or from the earliest tariff when the date precedes them all."""
    tariffs = engine.store.tariffs(user.account)
    effective = parse_iso(data["effective_date"])
    source = tariff_on(tariffs, effective)
    earliest = None if source is not None or not tariffs else tariffs[0]
    if earliest is not None:
        source = earliest
    data["prices"] = {}
    carried = False
    for meter_type, price in data["given"].items():
        if price is None and source is not None:
            price = source[PRICES[meter_type]]
            carried = carried or price is not None
        data["prices"][meter_type] = price
    data["carried_from"] = earliest["effective_date"] if earliest and carried else None


def _intent_prices(intent) -> dict:
    return {"electricity": intent.electricity_price, "water": intent.water_price}


def request(engine, user, intent) -> list[Reply]:
    """A set_tariffs intent typed with no card pending: a card effective today."""
    data = _data(engine.clock().isoformat(), date_from=None)
    item = new_item(engine.stamp(), KIND, AWAITING, CONFIRM, data)
    return _typed(engine, user, item, intent)


def _typed(engine, user, item, intent) -> list[Reply]:
    data = item["data"]
    data["ex_vat"] = None
    _give(data, _intent_prices(intent))
    return after_edit(engine, user, item)


def ask_after_bill(engine, user, lines) -> list[Reply]:
    """Asks for tariffs when a line of a saved bill has no price in force on its end date."""
    return _ask_unpriced(engine, user, [(line["type"], line["end"]["date"]) for line in lines])


def _ask_unpriced(engine, user, dated) -> list[Reply]:
    """Asks for tariffs when a (meter type, ISO date) pair of dated has no price in force, unless a
    tariffs item already waits, effective from the earliest date with no price in the account.
    The request is stored on standby."""
    unpriced = any(price_on(engine, user, t, parse_iso(day)) is None for t, day in dated)
    if not unpriced or _pending(engine, user):
        return []
    effective = _earliest_unpriced(engine, user)
    data = _data(effective, FROM_BILL)
    _resolve(engine, user, data)
    item = new_item(engine.stamp(), KIND, STANDBY, ASK, data)
    engine.store.put_pending(user.email, item)
    return [card_reply(card(item))]


def drop_unneeded_ask(engine, user):
    """Drops a waiting request for tariffs once no bill line lacks a price, as when the bill it
    was asked for is cancelled."""
    if _earliest_unpriced(engine, user) is not None:
        return
    for item in _pending(engine, user):
        if item["step"] == ASK:
            drop(engine, user, item, [])


def _pending(engine, user) -> list[dict]:
    return [i for i in engine.store.pending(user.email) if i["kind"] == KIND]


def from_statement(
    engine, user, item, statement: StatementResult, photo_date, date_is_sent_day: bool
) -> list[Reply]:
    """Turns a photo's pending item into a tariffs card holding the statement's prices, effective
    from the earliest date the statement shows them in force, else from photo_date (the day the
    photo was taken, or the day it was sent). It replaces the tariffs item already waiting; when that
    item's date came from a bill, the card takes the earliest bill end date still unpriced, if
    any, unless the statement's own date is earlier still, since the prices were in force from
    that date on. The replaced item leaves the queue once the card is stored."""
    replaced = _pending(engine, user)
    dated = statement.in_force_on
    if dated is not None:
        effective_date, date_from = dated, FROM_STATEMENT
    else:
        effective_date, date_from = photo_date, FROM_SENT_DAY if date_is_sent_day else None
    if replaced:
        [old] = replaced
        from_bill = old["data"]["date_from"] == FROM_BILL
        unpriced = _earliest_unpriced(engine, user) if from_bill else None
        if unpriced is not None and (dated is None or unpriced < dated):
            effective_date, date_from = unpriced, FROM_BILL
    read = {
        "electricity": statement.electricity_per_kwh,
        "water": statement.water_per_m3,
    }
    data = _data(effective_date, date_from, item["data"]["image_key"])
    if statement.includes_vat:
        _give(data, read)
    else:
        data["ex_vat"] = read
    _resolve(engine, user, data)
    tag_photo(engine, user, item, "dropped")
    item.update(kind=KIND, data=data)
    replies = ask(engine, user, item, CONFIRM, card)
    for old in replaced:
        engine.store.delete_pending(user.email, old["seq"])
    return replies


def drop_read_from(engine, user, image_key):
    """Takes the card read from a statement photo out of the queue, once the owner says the photo
    shows a meter."""
    for item in _pending(engine, user):
        if item["data"]["source_image_key"] == image_key:
            drop(engine, user, item, [])


def answer(engine, user, item, action) -> list[Reply]:
    key, intent = decide(engine, item, action)
    return _apply(engine, user, item, key, intent)


def answer_standby(engine, user, item, intent) -> list[Reply]:
    """Typed text, already classified, that the standby ask item takes (STANDBY_ANSWERS)."""
    return _apply(engine, user, item, intent.intent, intent)


def _apply(engine, user, item, key, intent) -> list[Reply]:
    data = item["data"]
    if key == "reject":
        return drop(engine, user, item, [Reply(texts.tariffs_cancelled())])
    if key == "edit":
        return apply_edits(engine, user, item, intent.operations)
    # Prices on a card are edits; prices read as a request still land on this card, since a
    # second tariffs item would break the one-at-a-time rule.
    if key == "set_tariffs":
        return _typed(engine, user, item, intent)
    if key == "confirm" and _options(data):
        return _save(engine, user, item)
    return not_understood(card(item), key)


def _save(engine, user, item) -> list[Reply]:
    data = item["data"]
    row = {
        "effective_date": data["effective_date"],
        **{column: data["prices"][meter_type] for meter_type, column in PRICES.items()},
        "source_image_key": data["source_image_key"],
    }
    before = account.load(engine.store, user.account, user.role)
    engine.store.put_tariff(user.account, row)
    after = before.copy()
    after.tariffs = engine.store.tariffs(user.account)
    changes = corrections.repriced(before, after)
    _price_bills(engine, user, corrections.changed_bills(before, after))
    lines = [texts.tariffs_saved(parse_iso(data["effective_date"])), *(c.priced for c in changes)]
    return drop(engine, user, item, [Reply("\n".join(lines))])


def _price_bills(engine, user, bills: list[tuple[str, dict]]):
    """Writes each (apartment id, bill) a new tariff repriced, which prices only lines that had no
    price, and marks for its report each bill every line of which is then priced. A bill already
    reported had every line priced, so none is marked twice."""
    for apartment_id, bill in bills:
        sums = {key: bill[key] for key in ("total", "due", "to_pay")}
        engine.store.update_bill(
            user.account, apartment_id, bill["created"], meters=bill["meters"], **sums
        )
        if bill["total"] is not None:
            engine.report_due(apartment_id, bill["created"])
