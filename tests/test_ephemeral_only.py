"""The write policy, driven the way strfry drives it: JSON lines in, JSON lines out."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN = Path(__file__).parent.parent / "policy" / "ephemeral_only.py"
TEXT_NOTE = 1
BELOW_RANGE = 19_999
FIRST_EPHEMERAL = 20_000
LAST_EPHEMERAL = 29_999
ABOVE_RANGE = 30_000


def answers(*kinds: int) -> list[dict[str, str]]:
    requests = [{"type": "new", "event": {"id": f"id-{kind}", "kind": kind}} for kind in kinds]
    lines = "".join(json.dumps(request) + "\n" for request in requests)
    done = subprocess.run([sys.executable, PLUGIN], input=lines, capture_output=True, text=True, check=True)
    return [json.loads(line) for line in done.stdout.splitlines()]


@pytest.mark.parametrize("kind", [FIRST_EPHEMERAL, LAST_EPHEMERAL])
def test_ephemeral_accepted(kind: int) -> None:
    assert answers(kind) == [{"id": f"id-{kind}", "action": "accept"}]


@pytest.mark.parametrize("kind", [TEXT_NOTE, BELOW_RANGE, ABOVE_RANGE])
def test_stored_kind_refused(kind: int) -> None:
    (answer,) = answers(kind)
    assert answer["id"] == f"id-{kind}"
    assert answer["action"] == "reject"
    assert answer["msg"].startswith("blocked: ")


def test_unknown_type_skipped() -> None:
    lines = json.dumps({"type": "later"}) + "\n" + json.dumps({"type": "new", "event": {"id": "a", "kind": 1}}) + "\n"
    done = subprocess.run([sys.executable, PLUGIN], input=lines, capture_output=True, text=True, check=True)
    assert [json.loads(line)["id"] for line in done.stdout.splitlines()] == ["a"]
    assert "later" in done.stderr


def test_named_for_stats() -> None:
    assert PLUGIN.read_text().startswith("#!/usr/bin/python3\n")


def test_one_answer_per_line() -> None:
    assert [answer["action"] for answer in answers(FIRST_EPHEMERAL, TEXT_NOTE, LAST_EPHEMERAL)] == [
        "accept",
        "reject",
        "accept",
    ]
