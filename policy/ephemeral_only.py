#!/usr/bin/env python3
"""strfry write policy: accept ephemeral events, the only kind Trystero sends, and refuse the rest.

strfry writes one JSON request per line and waits for one JSON answer per line.
Protocol: https://github.com/hoytech/strfry/blob/1.1.4/docs/plugins.md
"""

import json
import sys
from typing import Any

EPHEMERAL_KINDS = range(20_000, 30_000)
REFUSAL = "blocked: this relay only carries ephemeral events (kinds 20000-29999)"


def verdict(request: dict[str, Any]) -> dict[str, str]:
    """Return strfry's answer for one event."""
    event = request["event"]
    if event["kind"] in EPHEMERAL_KINDS:
        return {"id": event["id"], "action": "accept"}
    return {"id": event["id"], "action": "reject", "msg": REFUSAL}


def main() -> None:
    """Answer requests until strfry closes the pipe."""
    for line in sys.stdin:
        print(json.dumps(verdict(json.loads(line))), flush=True)


if __name__ == "__main__":
    main()
