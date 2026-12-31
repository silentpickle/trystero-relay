"""The stats helper's reading of strfry and /proc, on text captured from both."""

import json
import os
import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import closing
from http import HTTPStatus
from http.client import HTTPConnection, HTTPResponse
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest
import relay_stats as stats

METRICS = """# TYPE nostr_client_messages_total counter
nostr_client_messages_total{verb="EVENT"} 99
# TYPE nostr_events_total counter
nostr_events_total{kind="1"} 2
nostr_events_total{kind="19999"} 3
nostr_events_total{kind="20000"} 10
nostr_events_total{kind="29999"} 20
nostr_events_total{kind="30000"} 4
"""
CARRIED = 30
REFUSED = 9

# Port 1E61 is 7777. In order: listening, connected, closing, connected to another port,
# the health check on loopback.
TCP_TABLE = """  sl  local_address rem_address   st tx_queue rx_queue
   0: 00000000:1E61 00000000:0000 0A 00000000:00000000
   1: 020011AC:1E61 010011AC:C350 01 00000000:00000000
   2: 020011AC:1E61 010011AC:C351 06 00000000:00000000
   3: 020011AC:1E62 010011AC:C352 01 00000000:00000000
   4: 0100007F:1E61 0100007F:C353 01 00000000:00000000
"""

USER_TICKS, SYSTEM_TICKS, RESIDENT_PAGES = 150, 50, 1000


def test_events_split_by_kind() -> None:
    assert stats.event_totals(METRICS) == (CARRIED, REFUSED)


def test_only_open_connections_counted() -> None:
    assert stats.open_connections(TCP_TABLE) == 1


def test_process_name_with_spaces() -> None:
    before_cpu = "S 1 1 1 0 -1 4194560 100 0 0 0"
    stat = f"7 (a (b) c) {before_cpu} {USER_TICKS} {SYSTEM_TICKS} 0 0 20 0 1 0 5 999 {RESIDENT_PAGES} 0"
    cpu, memory = stats.process_usage(stat)
    assert cpu == (USER_TICKS + SYSTEM_TICKS) / os.sysconf("SC_CLK_TCK")
    assert memory == RESIDENT_PAGES * os.sysconf("SC_PAGE_SIZE") / stats.BYTES_PER_MB


def test_rates_are_per_minute() -> None:
    before = stats.Counters(at=0, events=100, refused=10, cpu_seconds=5)
    now = stats.Counters(at=120, events=300, refused=10, cpu_seconds=11)
    assert stats.make_sample(before, now, connections=3, memory=40) == stats.Sample(
        at=120, connections=3, events=100, refused=0, cpu=5, memory=40
    )


def test_relay_restart_counts_from_zero() -> None:
    before = stats.Counters(at=0, events=1000, refused=50, cpu_seconds=90)
    now = stats.Counters(at=60, events=7, refused=1, cpu_seconds=3)
    sample = stats.make_sample(before, now, connections=0, memory=0)
    assert (sample.events, sample.refused, sample.cpu) == (7, 1, 5)


@pytest.mark.parametrize(
    ("elapsed", "events", "cpu_seconds", "unseen"),
    [
        (stats.LONGEST_STEP_SECONDS + 1, 7, 95, True),
        (stats.LONGEST_STEP_SECONDS + 1, 1001, 3, True),
        (stats.LONGEST_STEP_SECONDS + 1, 1001, 95, False),
        (stats.LONGEST_STEP_SECONDS, 7, 3, False),
    ],
)
def test_restart_during_gap(elapsed: int, events: int, cpu_seconds: int, *, unseen: bool) -> None:
    before = stats.Counters(at=0, events=1000, refused=50, cpu_seconds=90)
    now = stats.Counters(at=elapsed, events=events, refused=50, cpu_seconds=cpu_seconds)
    assert stats.restarted_unseen(before, now) is unseen


class EnoughError(Exception):
    """Ends collect_forever."""


def collected(monkeypatch: pytest.MonkeyPatch, readings: list[stats.Counters | None]) -> list[stats.Sample]:
    """Run the collector over these readings, None being a relay that does not answer; return what it stored."""
    left = iter(readings)
    stored: list[stats.Sample] = []

    def measure() -> tuple[stats.Counters, int, float]:
        try:
            counters = next(left)
        except StopIteration:
            raise EnoughError from None
        if counters is None:
            raise ConnectionRefusedError
        return counters, 0, 0

    monkeypatch.setattr(stats, "measure", measure)
    monkeypatch.setattr(stats, "store", stored.append)
    monkeypatch.setattr(time, "sleep", lambda _: None)
    with pytest.raises(EnoughError):
        stats.collect_forever()
    return stored


def test_waits_for_relay(monkeypatch: pytest.MonkeyPatch) -> None:
    readings = [None, None, stats.Counters(0, 0, 0, 0), stats.Counters(60, 5, 0, 0)]
    assert [(sample.at, sample.events) for sample in collected(monkeypatch, readings)] == [(60, 5)]


def test_outage_starts_afresh(monkeypatch: pytest.MonkeyPatch) -> None:
    before, after, later = (stats.Counters(at, events, 0, 0) for at, events in [(0, 1000), (600, 30), (660, 40)])
    assert [(sample.at, sample.events) for sample in collected(monkeypatch, [before, None, after, later])] == [
        (660, 10)
    ]


def test_relay_processes_found(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for pid, name in [("1", "tini"), ("8", "strfry"), ("10", "python3"), ("67", "ephemeral_only.")]:
        (tmp_path / pid).mkdir()
        (tmp_path / pid / "stat").write_text(f"{pid} ({name}) S")
    (tmp_path / "99").mkdir()  # ended while we were looking
    monkeypatch.setattr(stats, "PROC", tmp_path)
    assert sorted(stats.relay_stat_files()) == ["67 (ephemeral_only.) S", "8 (strfry) S"]


@pytest.mark.parametrize(
    ("query", "hours"),
    [
        ("", 24),
        ("hours=168", 168),
        ("hours=2160", 2160),
        ("hours=25", 24),
        ("hours=x", 24),
        ("hours=-5", 24),
    ],
)
def test_only_offered_hours(query: str, hours: int) -> None:
    assert stats.hours_asked(query) == hours


NOW = 1_000_000


@pytest.fixture
def _empty_history(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(stats, "DATABASE", tmp_path / "stats.db")
    monkeypatch.setattr(time, "time", lambda: NOW)
    with closing(sqlite3.connect(stats.DATABASE)) as database, database:
        database.execute(stats.SCHEMA)


def rows(answer: dict[str, int | stats.Rows], key: str) -> stats.Rows:
    found = answer[key]
    assert isinstance(found, list)
    return found


@pytest.mark.usefixtures("_empty_history")
def test_totals_across_buckets() -> None:
    """A few minutes either side of a bucket's edge count as those minutes, not as two whole buckets."""
    ninety_days = max(stats.HOURS_OFFERED)
    bucket = ninety_days * stats.HOUR_S // stats.CHART_POINTS
    edge = NOW // bucket * bucket
    for minute in range(-7, 8):
        stats.store(stats.Sample(edge + minute * 60, connections=1, events=5, refused=2, cpu=1, memory=1))
    answer = stats.history(ninety_days)
    assert len(rows(answer, "merged")) == len(["before", "after"])
    assert rows(answer, "totals") == [{"events": 75, "refused": 30}]


@pytest.mark.usefixtures("_empty_history")
def test_totals_of_nothing() -> None:
    assert stats.history(stats.DEFAULT_HOURS) == {
        "now": NOW,
        "latest": [],
        "totals": [{"events": 0, "refused": 0}],
        "merged": [],
    }


@pytest.mark.usefixtures("_empty_history")
def test_history_merges_old_minutes() -> None:
    stats.store(stats.Sample(at=1, connections=1, events=1, refused=0, cpu=1, memory=1))
    for at, connections, events in [(999_000, 2, 10), (999_060, 8, 30)]:
        stats.store(stats.Sample(at, connections, events, refused=0, cpu=1, memory=1))
    answer = stats.history(stats.DEFAULT_HOURS * 7)
    assert [(row["connections"], row["events"]) for row in rows(answer, "merged")] == [(8, 20)]
    assert [(row["at"], row["events"]) for row in rows(answer, "latest")] == [(999_060, 30)]


def test_history_kept_for_a_minute(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[int] = []

    def slow_history(hours: int) -> dict[str, int | stats.Rows]:
        asked.append(hours)
        return {}

    monkeypatch.setattr(stats, "history", slow_history)
    stats.history_page.cache_clear()
    for minute in (1, 1, 1, 2):
        stats.history_page(stats.DEFAULT_HOURS, minute)
    assert asked == [stats.DEFAULT_HOURS] * 2


@pytest.fixture
def _served(_empty_history: None, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    stats.history_page.cache_clear()
    with ThreadingHTTPServer(("127.0.0.1", 0), stats.Handler) as server:
        monkeypatch.setattr(stats, "STATS_PORT", server.server_port)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield
        server.shutdown()


def get(path: str) -> tuple[HTTPResponse, bytes]:
    with closing(HTTPConnection("127.0.0.1", stats.STATS_PORT)) as connection:
        connection.request("GET", path)
        response = connection.getresponse()
        return response, response.read()


@pytest.mark.usefixtures("_served")
@pytest.mark.parametrize(
    ("path", "content_type", "keep"),
    [
        ("/", "text/html; charset=utf-8", stats.FRESH),
        ("/page.js", "text/javascript; charset=utf-8", stats.FRESH),
        (f"/{stats.D3}", "text/javascript; charset=utf-8", stats.FOR_A_YEAR),
        ("/samples.json?hours=24", "application/json", stats.FRESH),
    ],
)
def test_pages_served(path: str, content_type: str, keep: str) -> None:
    response, body = get(path)
    assert response.status == HTTPStatus.OK
    assert body
    expected = {"Content-Type": content_type, "Cache-Control": keep, **stats.SAFETY_HEADERS}
    assert {name: response.getheader(name) for name in expected} == expected


@pytest.mark.usefixtures("_served")
def test_samples_are_json() -> None:
    _, body = get("/samples.json")
    assert json.loads(body) == stats.history(stats.DEFAULT_HOURS)


@pytest.mark.usefixtures("_served")
@pytest.mark.parametrize("path", ["/relay_stats.py", "/../stats.db", "/vendor/", "/samples"])
def test_other_paths_missing(path: str) -> None:
    response, _ = get(path)
    assert response.status == HTTPStatus.NOT_FOUND
