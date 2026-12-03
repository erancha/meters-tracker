"""The saved readings listed for the owner: every apartment a request names, with the monthly
amounts its rent includes, when it includes any, and each meter of it with its readings newest
first, as one plain reply rendered from stored data.

- request / readings_reply: a list_readings request, asking which apartment when its name records
  none, and the listing of the apartments it names, filtered by meter types and numbered by
  their order in the reply when there are several
- marks: what a reading is to the bills, a bill's start or end, a reset, or late history
"""

from common import account, texts
from common.account import Account
from common.fields import METER_TYPES, PREPAID_FIELDS
from common.flows import Reply, place_question
from common.store import reading_key


def _bill_edges(state: Account, apartment_id: str) -> tuple[set, set]:
    """The reading keys that start and that end a bill of the apartment."""
    lines = [line for bill in state.bills[apartment_id] for line in bill["meters"]]
    return {line["start"] for line in lines}, {line["end"] for line in lines}


def marks(reading: dict, starts: set, ends: set) -> list[str]:
    key = reading_key(reading["date"], reading["seq"])
    found = []
    if key in ends:
        found.append(texts.BILL_END_MARK)
    if key in starts:
        found.append(texts.BILL_START_MARK)
    if reading["resets"]:
        found.append(texts.RESET_MARK)
    if reading.get("late"):
        found.append(texts.LATE_MARK)
    return found


def _apartment_lines(state: Account, apartment: dict, meter_types: list) -> list[str]:
    meters = [
        m for m in state.meters if m["apartment_id"] == apartment["id"] and m["type"] in meter_types
    ]
    # Live meters first, then the ones they replaced.
    meters.sort(key=lambda m: (m["retired_at"] is not None, m["type"], m["serial"]))
    prepaid = {kind: apartment[field] for kind, field in PREPAID_FIELDS.items()}
    lines = [account.place_name(state, apartment)]
    if any(prepaid.values()):
        lines.append(f"{texts.LIST_INDENT}{texts.prepaid_line(prepaid)}")
    if not meters:
        return [*lines, f"{texts.LIST_INDENT}{texts.NO_METERS}"]
    starts, ends = _bill_edges(state, apartment["id"])
    for meter in meters:
        lines.append(texts.list_meter_line(meter["type"], meter["serial"], meter["retired_at"]))
        readings = sorted(
            state.readings[meter["serial"]], key=lambda r: (r["date"], r["seq"]), reverse=True
        )
        if not readings:
            lines.append(f"{texts.LIST_INDENT * 2}{texts.NO_READINGS}")
        lines.extend(texts.list_reading_line(r, marks(r, starts, ends)) for r in readings)
    return lines


def request(engine, user, intent) -> list[Reply]:
    """A list_readings request: the list of the places its name records, or, when it records
    none, a question offering every apartment and all of them."""
    state = account.load(engine.store, user.account, user.role)
    if not state.apartments:
        return [Reply(texts.no_apartments())]
    chosen = account.places_named(state, intent.name)
    if not chosen:
        return place_question.start(
            engine, user, intent, state.apartments, intent.name, allow_all=True
        )
    return [Reply(readings_reply(state, chosen, intent.meter_types))]


def readings_reply(state: Account, chosen: list[dict], meter_types: list | None) -> str:
    """The listing of chosen apartments, numbered when more than one; meter_types None lists
    every type."""
    chosen = list(chosen)
    types = list(METER_TYPES) if meter_types is None else meter_types
    chosen.sort(key=lambda a: account.place_name(state, a))
    blocks = [_apartment_lines(state, a, types) for a in chosen]
    if len(blocks) > 1:
        for position, block in enumerate(blocks, start=1):
            block[0] = f"{position}. {block[0]}"
    return "\n".join(line for i, block in enumerate(blocks) for line in ([""] if i else []) + block)
