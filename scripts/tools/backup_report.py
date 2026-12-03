"""Renders a backup folder's rows as one Markdown page. The logic behind
scripts/tools/backup-report.sh, which passes the folder that scripts/tools/backup-restore.sh
wrote; nothing is read from a deployed stack.

The page names the stack and when the backup was taken, then holds a section per app table: its
rows ordered by key, a column per attribute any row has, the key columns first. A value that is
not text is written as JSON writes it, so a nested record stays readable in its cell, and text
is escaped so Markdown shows it as stored. The photos of files.tar.gz are not on the page.

- render: the page of a backup folder
- main: the command line; writes the page into the folder, or where --out names
"""

import argparse
import gzip
import json
import re
import sys
from decimal import Decimal
from html import escape
from pathlib import Path

from boto3.dynamodb.types import TypeDeserializer

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from backup_restore import TABLES_DIR, read_metadata

from common.store import TABLE_NAMES

REPORT = "report.md"
# Every app table's key attributes, the first columns of its section.
KEYS = ("pk", "sk")
# The characters Markdown would read as formatting or as a table's column border.
_MARKDOWN_SPECIAL = re.compile(r"([\\`*_\[\]|])")


def _json_value(value):
    """A DynamoDB number or set as the JSON value it stands for."""
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, set):
        return sorted(_json_value(member) for member in value)
    raise TypeError(f"{type(value).__name__} has no JSON form")


def _cell(value) -> str:
    """The value as one table cell's text: shown as stored, a line break kept as a break."""
    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=False, default=_json_value)
    escaped = _MARKDOWN_SPECIAL.sub(r"\\\1", escape(value, quote=False))
    return escaped.replace("\n", "<br>")


def _line(cells: list[str]) -> str:
    return f"| {' | '.join(cells)} |"


def _rows(folder: Path, name: str) -> list[dict]:
    """The table's rows as plain values, ordered by key."""
    deserialize = TypeDeserializer().deserialize
    with gzip.open(folder / TABLES_DIR / f"{name}.jsonl.gz", "rt", encoding="utf-8") as lines:
        rows = [
            {key: deserialize(value) for key, value in json.loads(line).items()} for line in lines
        ]
    return sorted(rows, key=lambda row: [str(row.get(key, "")) for key in KEYS])


def _section(name: str, rows: list[dict]) -> str:
    heading = f"## {name}\n\n{len(rows)} rows\n"
    if not rows:
        return heading
    attributes = {attribute for row in rows for attribute in row}
    columns = [k for k in KEYS if k in attributes] + sorted(attributes.difference(KEYS))
    lines = [
        _line([_cell(column) for column in columns]),
        _line(["---"] * len(columns)),
        *(_line([_cell(row[c]) if c in row else "" for c in columns]) for row in rows),
    ]
    return "\n".join([heading, *lines, ""])


def render(folder: Path) -> str:
    """The page of the backup in folder; exits when the folder is not a complete backup."""
    metadata = read_metadata(folder, TABLE_NAMES)
    tables = {name: _rows(folder, name) for name in TABLE_NAMES}
    total = sum(len(rows) for rows in tables.values())
    return "\n".join(
        [
            f"# Backup of {metadata['stack']}\n",
            f"Taken at {metadata['created_at']} · {total} rows · {metadata['files']} files\n",
            f"**Contents:** {' · '.join(f'[{name}](#{name})' for name in tables)}\n",
            *(_section(name, rows) for name, rows in tables.items()),
        ]
    )


def main(argv=None) -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    out = args.folder / REPORT if args.out is None else args.out
    out.write_text(render(args.folder), encoding="utf-8")
    print(out)


if __name__ == "__main__":
    main()
