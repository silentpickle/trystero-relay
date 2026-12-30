#!/usr/bin/env python3
"""Once a minute, note what the relay is doing; serve the history as a small web page.

Runs in the relay's container (with_stats.sh), so it sees the relay's connections and processes without Docker.
Why: docs/DESIGN.md#stats
"""

import json
import os
import re
import sqlite3
import threading
import time
from contextlib import closing
from functools import lru_cache
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import NamedTuple
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen

RELAY_PORT = 7777
STATS_PORT = 7778
METRICS_URL = f"http://127.0.0.1:{RELAY_PORT}/metrics"
METRICS_TIMEOUT_S = 10
SAMPLE_SECONDS = 60
STARTUP_RETRY_SECONDS = 1
LONGEST_STEP_SECONDS = 2 * SAMPLE_SECONDS  # between two readings; longer means one was missed
KEEP_SECONDS = 90 * 24 * 3600
DATABASE = Path("/stats/stats.db")
PAGE_FOLDER = Path(__file__).parent
FRESH = "no-store"
FOR_A_YEAR = "max-age=31536000, immutable"  # its version is in its name
D3 = "vendor/d3-7.9.0.min.js"
PAGES = {
    "/": ("page.html", "text/html", FRESH),
    "/page.js": ("page.js", "text/javascript", FRESH),
    f"/{D3}": (D3, "text/javascript", FOR_A_YEAR),
}
CLIENT_TIMEOUT_S = 10
SAFETY_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; connect-src 'self'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}

EPHEMERAL_KINDS = range(20_000, 30_000)
METRIC_LINE = re.compile(r'^(\w+)\{\w+="([^"]*)"\} (\d+)$', re.MULTILINE)
PROC = Path("/proc")
TCP_TABLES = (PROC / "net/tcp", PROC / "net/tcp6")
TCP_ESTABLISHED = "01"
LOOPBACK = ("0100007F:", "00000000000000000000000001000000:", "0000000000000000FFFF00000100007F:")
HEX = 16
RELAY_PROCESSES = ("strfry", "ephemeral_only.")  # as the kernel names them, cut to 15 characters
CPU_TICKS_PER_S = os.sysconf("SC_CLK_TCK")
PAGE_BYTES = os.sysconf("SC_PAGE_SIZE")
BYTES_PER_MB = 1_000_000
PERCENT = 100
# Fields of /proc/<pid>/stat, counted from the one after the process name.
STAT_UTIME, STAT_STIME, STAT_RSS = 11, 12, 21

HOUR_S = 3600
DEFAULT_HOURS = 24
HOURS_OFFERED = (DEFAULT_HOURS, 7 * 24, 30 * 24, 90 * 24)
CHART_POINTS = 480

SCHEMA = """CREATE TABLE IF NOT EXISTS samples (
    at INTEGER PRIMARY KEY, connections INTEGER, events REAL, refused REAL, cpu REAL, memory REAL)"""
# Connections keep their peak when minutes are merged, so a short busy spell still shows on a long view.
HISTORY = """SELECT at / :bucket * :bucket AS at, MAX(connections) AS connections, AVG(events) AS events,
    AVG(refused) AS refused, AVG(cpu) AS cpu, AVG(memory) AS memory
    FROM samples WHERE at >= :since GROUP BY 1 ORDER BY 1"""
LATEST = "SELECT * FROM samples ORDER BY at DESC LIMIT 1"
# Each row is one minute's rate, so the rates add up to the count.
TOTALS = """SELECT COALESCE(SUM(events), 0) AS events, COALESCE(SUM(refused), 0) AS refused
    FROM samples WHERE at >= :since"""

Rows = list[dict[str, float]]


class Counters(NamedTuple):
    """Running totals since the relay started."""

    at: float
    events: int
    refused: int
    cpu_seconds: float


class Sample(NamedTuple):
    """One row of history. Events and refused are per minute; cpu is percent of one core; memory is MB."""

    at: int
    connections: int
    events: float
    refused: float
    cpu: float
    memory: float


def event_totals(metrics: str) -> tuple[int, int]:
    """Return (events carried, events refused). strfry counts events before the policy runs."""
    carried = refused = 0
    for name, label, value in METRIC_LINE.findall(metrics):
        if name != "nostr_events_total":
            continue
        if int(label) in EPHEMERAL_KINDS:
            carried += int(value)
        else:
            refused += int(value)
    return carried, refused


def open_connections(tcp_table: str) -> int:
    """Count established connections to the relay's port in a /proc/net/tcp table, but not the health check's own."""
    rows = [line.split() for line in tcp_table.splitlines()[1:]]
    return sum(
        state == TCP_ESTABLISHED and int(local.rsplit(":", 1)[1], HEX) == RELAY_PORT and not local.startswith(LOOPBACK)
        for _, local, _, state, *_ in rows
    )


def process_usage(stat: str) -> tuple[float, float]:
    """Return (CPU seconds, resident MB) from the text of a /proc/<pid>/stat file."""
    fields = stat.rpartition(")")[2].split()
    ticks = int(fields[STAT_UTIME]) + int(fields[STAT_STIME])
    return ticks / CPU_TICKS_PER_S, int(fields[STAT_RSS]) * PAGE_BYTES / BYTES_PER_MB


def relay_stat_files() -> list[str]:
    """Read /proc/<pid>/stat for strfry and its policy."""
    stats = []
    for folder in PROC.glob("[0-9]*"):
        try:
            stat = (folder / "stat").read_text()
        except (FileNotFoundError, ProcessLookupError):  # it ended while we were looking
            continue
        if stat.partition("(")[2].startswith(RELAY_PROCESSES):
            stats.append(stat)
    return stats


def grown(now: float, before: float) -> float:
    """Return how much a counter grew; one that went down restarted from zero."""
    return now - before if now >= before else now


def measure() -> tuple[Counters, int, float]:
    """Read the relay now: its totals, its open connections and its memory."""
    connections = sum(open_connections(table.read_text()) for table in TCP_TABLES if table.exists())
    with urlopen(METRICS_URL, timeout=METRICS_TIMEOUT_S) as response:
        events, refused = event_totals(response.read().decode())
    usage = [process_usage(stat) for stat in relay_stat_files()]
    counters = Counters(time.time(), events, refused, sum(cpu for cpu, _ in usage))
    return counters, connections, sum(memory for _, memory in usage)


def try_measure() -> tuple[Counters, int, float] | None:
    """Read the relay, or return None if it is not answering."""
    try:
        return measure()
    except OSError as error:
        print(f"stats: no answer from the relay: {error}", flush=True)
        return None


def restarted_unseen(before: Counters, now: Counters) -> bool:
    """Say whether the relay restarted while readings were missed, so its totals cover an unknown time."""
    went_down = now.events < before.events or now.refused < before.refused or now.cpu_seconds < before.cpu_seconds
    return went_down and now.at - before.at > LONGEST_STEP_SECONDS


def make_sample(before: Counters, now: Counters, connections: int, memory: float) -> Sample:
    """Turn two readings of the totals into one row of history."""
    elapsed = now.at - before.at
    per_minute = SAMPLE_SECONDS / elapsed
    return Sample(
        at=int(now.at),
        connections=connections,
        events=grown(now.events, before.events) * per_minute,
        refused=grown(now.refused, before.refused) * per_minute,
        cpu=grown(now.cpu_seconds, before.cpu_seconds) / elapsed * PERCENT,
        memory=memory,
    )


def store(sample: Sample) -> None:
    """Add a sample and drop those past their keeping time."""
    with closing(sqlite3.connect(DATABASE)) as database, database:
        database.execute("INSERT OR REPLACE INTO samples VALUES (?, ?, ?, ?, ?, ?)", sample)
        database.execute("DELETE FROM samples WHERE at < ?", (sample.at - KEEP_SECONDS,))


def history(hours: int) -> dict[str, int | Rows]:
    """Return the time, the latest sample as taken, and the last hours: added up, and merged to about CHART_POINTS."""
    now = int(time.time())
    since = now - hours * HOUR_S
    bucket = max(SAMPLE_SECONDS, hours * HOUR_S // CHART_POINTS)
    with closing(sqlite3.connect(DATABASE)) as database:
        database.row_factory = sqlite3.Row
        database.execute("PRAGMA temp_store = MEMORY")  # the container's disk is read-only
        return {
            "now": now,
            "latest": [dict(row) for row in database.execute(LATEST)],
            "totals": [dict(row) for row in database.execute(TOTALS, {"since": since})],
            "merged": [dict(row) for row in database.execute(HISTORY, {"bucket": bucket, "since": since})],
        }


@lru_cache(maxsize=len(HOURS_OFFERED))
def history_page(hours: int, minute: int) -> bytes:  # noqa: ARG001  the minute is what makes a kept answer go stale
    """Return the history as JSON, worked out once a minute at most, however many people ask."""
    return json.dumps(history(hours)).encode()


def collect_forever() -> None:
    """Sample until the process ends."""
    while (first := try_measure()) is None:  # the relay starts at the same moment as this
        time.sleep(STARTUP_RETRY_SECONDS)
    before = first[0]
    while True:
        time.sleep(SAMPLE_SECONDS)
        reading = try_measure()
        if reading is None:  # the relay is restarting: leave a gap in the history
            continue
        now, connections, memory = reading
        if not restarted_unseen(before, now):
            store(make_sample(before, now, connections, memory))
        before = now


def hours_asked(query: str) -> int:
    """Return ?hours=N if the page offers it. Anything else would be work for us at a stranger's choosing."""
    asked = parse_qs(query).get("hours", [""])[0]
    return next((hours for hours in HOURS_OFFERED if str(hours) == asked), DEFAULT_HOURS)


class Handler(BaseHTTPRequestHandler):
    """Serves the page, its scripts and the samples. Read-only."""

    timeout = CLIENT_TIMEOUT_S

    def do_GET(self) -> None:
        """Answer one request."""
        url = urlsplit(self.path)
        if url.path == "/samples.json":
            minute = int(time.time()) // SAMPLE_SECONDS
            self.reply(history_page(hours_asked(url.query), minute), "application/json", FRESH)
        elif url.path in PAGES:
            name, content_type, keep = PAGES[url.path]
            self.reply((PAGE_FOLDER / name).read_bytes(), f"{content_type}; charset=utf-8", keep)
        else:
            self.send_error(HTTPStatus.NOT_FOUND)

    def reply(self, body: bytes, content_type: str, keep: str) -> None:
        """Send a whole answer."""
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", keep)
        for name, value in SAFETY_HEADERS.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def log_request(self, code: int | str = "-", size: int | str = "-") -> None:
        """Keep ordinary requests out of the log."""


def main() -> None:
    """Serve the page from a background thread while sampling; if sampling dies, so does the process."""
    with closing(sqlite3.connect(DATABASE)) as database, database:
        database.execute(SCHEMA)
        database.execute("PRAGMA journal_mode = WAL")  # remembered in the file: readers and the writer don't wait
    server = ThreadingHTTPServer(("0.0.0.0", STATS_PORT), Handler)  # noqa: S104  compose publishes it on 127.0.0.1 only
    threading.Thread(target=server.serve_forever, daemon=True).start()
    collect_forever()


if __name__ == "__main__":
    main()
