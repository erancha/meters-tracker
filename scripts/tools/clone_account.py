"""Copies one account's places, meters, readings and photos into another account of a deployed
stack, with a clean chat. The logic behind scripts/tools/clone-account.sh, which passes the app
stack's name; the tables and the files bucket are resolved from that stack.

The chat is rebuilt, not copied: the source's opening message, then for each reading its photo,
the link card it was confirmed on, the confirm and the reply, so the target's chat holds the
shortest path to its meters and none of the source's noise. A source whose readings were not each
confirmed on a link card, or that holds bills, tariffs or waiting cards, is refused.

- gather: the source's rows to copy and the photos they name
- chat: the rebuilt chat, or Unfit naming what does not fit it
- readdress: a row with the source's address swapped for the target's, in keys and photo keys
- clone: prints the plan; when confirmed resets the target, writes the copy and makes the target
  the owner of its account
- main: clone, confirmed only by --yes
"""

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path

import boto3
from boto3.dynamodb.conditions import Attr

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import reset_account

from common.access import OWNER
from common.paging import scan_all

NOT_CONFIRMED = "Nothing was written; run again with --yes to reset the target and clone."
# The exit status of a refusal, apart from 1, which a run without --yes exits with.
REFUSED = 2
# The rows the clone copies; the chat is rebuilt from messages.
DATA = ("properties", "apartments", "meters", "readings")
# The rows a cloneable source has none of: the clean chat cannot account for them.
NONE_ALLOWED = ("bills", "tariffs", "pending")


class Unfit(Exception):
    """The source holds what a clean clone cannot carry."""


@dataclass
class Source:
    # Key: one of DATA; value: the source's rows of that table
    rows: dict[str, list[dict]]
    messages: list[dict]
    # Photo keys under the source's prefix that the copied rows and chat name
    files: set[str]


def _owned(table, address) -> list[dict]:
    owned = Attr("pk").eq(address) | Attr("pk").begins_with(f"{address}#")
    return scan_all(table, FilterExpression=owned, ConsistentRead=True)


def _files_in(value, prefix: str, found: set[str]):
    if isinstance(value, str) and value.startswith(prefix):
        found.add(value)
    elif isinstance(value, list):
        for item in value:
            _files_in(item, prefix, found)
    elif isinstance(value, dict):
        for item in value.values():
            _files_in(item, prefix, found)


def chat(messages: list[dict], readings: list[dict]) -> list[dict]:
    """The source's opening message, then per reading, in the order they were saved, its photo,
    the link card its confirm answered, the confirm and the reply. Raises Unfit when the chat
    lacks one of them."""
    messages = sorted(messages, key=lambda m: m["sk"])
    if not messages or messages[0]["role"] != "assistant" or messages[0].get("card") is not None:
        raise Unfit("the chat does not open with the app's message")
    by_photo = {m["image_key"]: m for m in messages if m.get("image_key")}
    rebuilt = [messages[0]]
    for reading in sorted(readings, key=lambda r: r["seq"]):
        label = f"reading {reading['pk']} {reading['sk']}"
        if reading.get("image_key") not in by_photo:
            raise Unfit(f"{label} has no photo in the chat")
        confirms = [
            i
            for i, m in enumerate(messages)
            if (m.get("choice") or {}).get("pending") == reading["seq"]
        ]
        if not confirms or confirms[-1] + 1 >= len(messages):
            raise Unfit(f"{label} was not confirmed in the chat")
        i = confirms[-1]
        card, confirm, reply = messages[i - 1], messages[i], messages[i + 1]
        if (card.get("card") or {}).get("kind") != "link" or reply.get("card") is not None:
            raise Unfit(f"{label} was not confirmed on a link card")
        rebuilt += [by_photo[reading["image_key"]], card, confirm, reply]
    return rebuilt


def gather(tables: dict, source: str) -> Source:
    for name in NONE_ALLOWED:
        if _owned(tables[name], source):
            raise Unfit(f"the source holds {name}")
    rows = {name: _owned(tables[name], source) for name in DATA}
    messages = chat(_owned(tables["messages"], source), rows["readings"])
    files: set[str] = set()
    _files_in([rows, messages], f"{source}/", files)
    return Source(rows, messages, files)


def readdress(value, source: str, target: str):
    """value with every string that is the source's address, or starts with it and a "#" or a
    "/", moved to the target."""
    if isinstance(value, str):
        if value == source:
            return target
        if value.startswith((f"{source}#", f"{source}/")):
            return target + value[len(source) :]
        return value
    if isinstance(value, list):
        return [readdress(item, source, target) for item in value]
    if isinstance(value, dict):
        return {key: readdress(item, source, target) for key, item in value.items()}
    return value


def clone(stack: str, source: str, target: str, confirmed: bool) -> bool:
    """Prints what would be copied and what the target holds, then, when confirmed, resets the
    target and writes the copy; returns whether it wrote. Raises Unfit before writing anything."""
    if source == target:
        raise Unfit("the source and the target are one account")
    tables, bucket = reset_account.resources(stack)
    s3 = boto3.client("s3")
    copied = gather(tables, source)
    rows = {name: readdress(r, source, target) for name, r in copied.rows.items()}
    rows["messages"] = readdress(copied.messages, source, target)
    print(f"{stack}: {source} -> {target}")
    for name, items in rows.items():
        print(f"  {name}: {len(items)}")
    print(f"  files: {len(copied.files)}")
    held = reset_account.plan(tables, s3, bucket, target)
    print(f"Target {target} holds now:")
    print(reset_account.describe(held, target))
    if not confirmed:
        return False
    reset_account.execute(held, tables, s3, bucket)
    for key in sorted(copied.files):
        copy = {"Bucket": bucket, "Key": key}
        s3.copy_object(Bucket=bucket, Key=readdress(key, source, target), CopySource=copy)
    for name, items in rows.items():
        with tables[name].batch_writer() as batch:
            for item in items:
                batch.put_item(Item=item)
    # The admin's count finds accounts by their owner rows, which the reset removed; the app
    # would write this one only at the target's next sign-in.
    tables["access"].put_item(
        Item={"pk": target, "email": target, "account": target, "role": OWNER}
    )
    print(f"Cloned {source} into {target}.")
    return True


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="clone-account.sh", usage="%(prog)s <source> <target> [--yes]"
    )
    parser.add_argument("stack")
    parser.add_argument("source")
    parser.add_argument("target")
    parser.add_argument("--yes", action="store_true")
    args = parser.parse_args()
    source = reset_account.account_address(args.source)
    target = reset_account.account_address(args.target)
    try:
        cloned = clone(args.stack, source, target, args.yes)
    except Unfit as refusal:
        print(f"Cannot clone: {refusal}.", file=sys.stderr)
        sys.exit(REFUSED)
    if not cloned:
        print(NOT_CONFIRMED, file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
