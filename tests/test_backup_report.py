"""The Markdown report behind scripts/tools/backup-report.sh: a backup folder's rows rendered as
one page, a table per app table, and the refusal of a folder that is not a complete backup."""

import gzip
import json
import re
import sys
from decimal import Decimal
from pathlib import Path

import pytest
from boto3.dynamodb.types import TypeSerializer

from common.store import TABLE_NAMES

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts" / "tools"))
import backup_report
from backup_restore import FILES_ARCHIVE, FILES_MANIFEST, METADATA, TABLES_DIR

READING = {
    "pk": "owner@x.com",
    "sk": "W-1#2026-09-01#s",
    "value": Decimal(843),
    "resets": False,
    "note": None,
}
APARTMENTS = [
    {"pk": "owner@x.com", "sk": "b2", "name": "קדמית <b>", "prepaid": {"water": Decimal(150)}},
    {"pk": "owner@x.com", "sk": "a1", "name": "עורף", "hint_months": Decimal(2)},
]


def _backup(folder: Path, rows: dict) -> Path:
    """A backup folder holding rows per table, every other app table empty."""
    (folder / TABLES_DIR).mkdir(parents=True)
    serialize = TypeSerializer().serialize
    for name in TABLE_NAMES:
        with gzip.open(folder / TABLES_DIR / f"{name}.jsonl.gz", "wt", encoding="utf-8") as out:
            for row in rows.get(name, []):
                typed = {key: serialize(value) for key, value in row.items()}
                out.write(json.dumps(typed, ensure_ascii=False) + "\n")
    (folder / FILES_ARCHIVE).write_bytes(b"")
    (folder / FILES_MANIFEST).write_text("{}")
    metadata = {
        "created_at": "2026-12-03T18:17:01+00:00",
        "stack": "meters-tracker",
        "rows": {name: len(rows.get(name, [])) for name in TABLE_NAMES},
        "files": 0,
    }
    (folder / METADATA).write_text(json.dumps(metadata))
    return folder


def _table(page: str, name: str) -> list[list[str]]:
    """The cells of the table under that name's heading, a list per line, the rule line left
    out."""
    section = page.split(f"## {name}\n", 1)[1].split("\n## ", 1)[0]
    lines = [line for line in section.split("\n") if line.startswith("|")]
    rows = [re.split(r"(?<!\\)\|", line)[1:-1] for line in lines]
    return [[cell.strip() for cell in row] for row in (rows[0], *rows[2:])]


def test_the_page_names_the_stack_and_when_the_backup_was_taken(tmp_path):
    page = backup_report.render(_backup(tmp_path / "b", {"apartments": APARTMENTS}))
    assert page.startswith("# Backup of meters-tracker\n")
    assert "Taken at 2026-12-03T18:17:01+00:00 · 2 rows · 0 files" in page


def test_a_contents_line_links_every_app_table(tmp_path):
    page = backup_report.render(_backup(tmp_path / "b", {}))
    links = " · ".join(f"[{name}](#{name})" for name in TABLE_NAMES)
    assert f"**Contents:** {links}" in page


def test_every_app_table_has_a_section_with_its_row_count(tmp_path):
    page = backup_report.render(_backup(tmp_path / "b", {"apartments": APARTMENTS}))
    for name in TABLE_NAMES:
        count = 2 if name == "apartments" else 0
        assert f"## {name}\n\n{count} rows\n" in page


def test_a_tables_columns_are_its_keys_then_every_attribute_by_name(tmp_path):
    page = backup_report.render(_backup(tmp_path / "b", {"apartments": APARTMENTS}))
    assert _table(page, "apartments")[0] == ["pk", "sk", "hint\\_months", "name", "prepaid"]


def test_rows_are_ordered_by_key_and_a_missing_attribute_is_an_empty_cell(tmp_path):
    page = backup_report.render(_backup(tmp_path / "b", {"apartments": APARTMENTS}))
    assert _table(page, "apartments")[1:] == [
        ["owner@x.com", "a1", "2", "עורף", ""],
        ["owner@x.com", "b2", "", "קדמית &lt;b&gt;", '{"water": 150}'],
    ]


def test_a_number_a_flag_and_a_null_are_written_as_json_writes_them(tmp_path):
    page = backup_report.render(_backup(tmp_path / "b", {"readings": [READING]}))
    header, row = _table(page, "readings")
    assert header == ["pk", "sk", "note", "resets", "value"]
    assert row[2:] == ["null", "false", "843"]


def test_text_that_markdown_would_format_or_break_a_table_on_is_escaped(tmp_path):
    message = {"pk": "owner@x.com", "sk": "1", "text": "שורה *אחת*\nE_1 | [x] `y`"}
    page = backup_report.render(_backup(tmp_path / "b", {"messages": [message]}))
    assert "| שורה \\*אחת\\*<br>E\\_1 \\| \\[x\\] \\`y\\` |" in page


def test_a_folder_missing_a_backup_file_is_refused_naming_it(tmp_path):
    folder = _backup(tmp_path / "b", {})
    (folder / METADATA).unlink()
    with pytest.raises(SystemExit, match=METADATA):
        backup_report.render(folder)


def test_main_writes_the_page_into_the_backup_folder_and_prints_its_path(tmp_path, capsys):
    folder = _backup(tmp_path / "b", {"apartments": APARTMENTS})
    backup_report.main([str(folder)])
    written = folder / backup_report.REPORT
    assert written.read_text(encoding="utf-8") == backup_report.render(folder)
    assert capsys.readouterr().out.strip() == str(written)


def test_main_writes_the_page_where_out_names(tmp_path):
    folder = _backup(tmp_path / "b", {})
    backup_report.main([str(folder), "--out", str(tmp_path / "page.md")])
    assert (tmp_path / "page.md").read_text(encoding="utf-8") == backup_report.render(folder)
    assert not (folder / backup_report.REPORT).exists()
