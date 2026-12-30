#!/usr/bin/python3
"""strfry write policy: accept ephemeral events, the only kind Trystero sends, and refuse the rest.

strfry writes one JSON request per line and waits for one JSON answer per line.
Protocol: https://github.com/hoytech/strfry/blob/1.1.4/docs/plugins.md
Started without env, which would rename the process and hide it from the stats.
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
        request = json.loads(line)
        if request["type"] != "new":  # the only type strfry has so far
            print(f"write policy: unexpected request type {request['type']!r}", file=sys.stderr, flush=True)
            continue
        print(json.dumps(verdict(request)), flush=True)


if __name__ == "__main__":
    main()
