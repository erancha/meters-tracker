"""The account clone behind scripts/tools/clone-account.sh: the rebuilt chat, the readdressed rows
and photos written into the target over what it held, the dry run, and the refusals."""

import sys
from pathlib import Path

import boto3
import pytest
from conftest import FILES_BUCKET, REGION
from engine_kit import ACCOUNT, USER, Kit, edit, water

from common.access import OWNER as OWNER_ROLE
from common.model import IntentResult
from common.store import TABLE_NAMES

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts" / "tools"))
import clone_account
from clone_account import Unfit, chat, clone, readdress

TARGET = "target@x.com"


@pytest.fixture
def stack(monkeypatch, ddb):
    """clone reaches the mocked tables and bucket under any stack name."""
    tables = {name: ddb.Table(name) for name in TABLE_NAMES}
    monkeypatch.setattr(
        clone_account.reset_account, "resources", lambda stack: (tables, FILES_BUCKET)
    )
    return "meters-tracker"


def _linked_source(noise=True):
    """The source account after its opening message and one meter linked from a photo, with a
    message the clean chat leaves out."""
    kit = Kit([edit("property", "הגפן 7"), edit("apartment", "עורף")])
    kit.engine.load(USER)
    kit.send_photo(water(725.4, serial="2720792"))
    kit.say("הגפן 7")
    kit.say("עורף")
    kit.choose("hint_2")
    if noise:
        kit.model.queue(IntentResult(intent="unknown"))
        kit.say("מה?")
    kit.choose("confirm")
    return kit


def _files(prefix):
    s3 = boto3.client("s3", region_name=REGION)
    listed = s3.list_objects_v2(Bucket=FILES_BUCKET, Prefix=prefix).get("Contents", [])
    return [o["Key"] for o in listed]


def test_the_clone_copies_the_rows_and_photos_with_a_clean_chat(env, ddb, stack):
    kit = _linked_source()
    kit.store.put_meter(TARGET, {"serial": "OLD", "apartment_id": "x", "type": "water"})
    assert clone(stack, ACCOUNT, TARGET, confirmed=True)
    assert kit.store.meter(TARGET, "OLD") is None
    [meter] = kit.store.meters(TARGET)
    assert meter["serial"] == "2720792"
    [saved] = kit.store.readings(TARGET, "2720792")
    assert saved["value"] == 725.4
    assert saved["image_key"].startswith(f"{TARGET}/")
    assert _files(f"{TARGET}/") == [saved["image_key"]]
    roles = [m["role"] for m in kit.store.messages(TARGET, "2026")]
    assert roles == ["assistant", "user", "assistant", "user", "assistant"]
    assert kit.store.access_get(TARGET) == {
        "email": TARGET,
        "account": TARGET,
        "role": OWNER_ROLE,
    }


def test_the_dry_run_writes_nothing(env, ddb, stack):
    kit = _linked_source()
    assert not clone(stack, ACCOUNT, TARGET, confirmed=False)
    assert kit.store.meters(TARGET) == []
    assert _files(f"{TARGET}/") == []


def test_a_source_with_a_waiting_card_is_refused_before_writing(env, ddb, stack):
    kit = Kit()
    kit.store.access_put_if_absent(ACCOUNT, ACCOUNT, OWNER_ROLE)
    kit.engine.load(USER)
    kit.send_photo(water(serial="2720792"))
    with pytest.raises(Unfit, match="pending"):
        clone(stack, ACCOUNT, TARGET, confirmed=True)
    assert kit.store.messages(TARGET, "2026") == []


def test_one_account_is_no_clone(env, ddb, stack):
    with pytest.raises(Unfit, match="one account"):
        clone(stack, ACCOUNT, ACCOUNT, confirmed=True)


def test_a_reading_confirmed_on_no_link_card_is_refused():
    messages = [{"sk": "1", "role": "assistant"}, {"sk": "2", "role": "user", "image_key": "p"}]
    readings = [{"pk": "a#s", "sk": "d#1", "seq": "1", "image_key": "p"}]
    with pytest.raises(Unfit, match="not confirmed"):
        chat(messages, readings)


def test_readdress_moves_keys_and_photo_paths_only():
    row = {"pk": "a@x.com#S", "key": "a@x.com/images/1.jpg", "by": "a@x.com", "other": "a@x.co"}
    assert readdress(row, "a@x.com", "b@x.com") == {
        "pk": "b@x.com#S",
        "key": "b@x.com/images/1.jpg",
        "by": "b@x.com",
        "other": "a@x.co",
    }
