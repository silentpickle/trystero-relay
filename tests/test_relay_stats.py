"""The stats helper's reading of strfry and /proc, on text captured from both."""

import os
import sqlite3
import time
from contextlib import closing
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

# Port 1E61 is 7777. In order: listening, connected, closing, connected to another port.
TCP_TABLE = """  sl  local_address rem_address   st tx_queue rx_queue
   0: 00000000:1E61 00000000:0000 0A 00000000:00000000
   1: 020011AC:1E61 010011AC:C350 01 00000000:00000000
   2: 020011AC:1E61 010011AC:C351 06 00000000:00000000
   3: 020011AC:1E62 010011AC:C352 01 00000000:00000000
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


def test_history_merges_old_minutes(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(stats, "DATABASE", tmp_path / "stats.db")
    monkeypatch.setattr(time, "time", lambda: 1_000_000)
    with closing(sqlite3.connect(stats.DATABASE)) as database, database:
        database.execute(stats.SCHEMA)
    stats.store(stats.Sample(at=1, connections=1, events=1, refused=0, cpu=1, memory=1))
    for at, connections, events in [(999_000, 2, 10), (999_060, 8, 30)]:
        stats.store(stats.Sample(at, connections, events, refused=0, cpu=1, memory=1))
    answer = stats.history(stats.DEFAULT_HOURS * 7)
    assert [(row["connections"], row["events"]) for row in answer["merged"]] == [(8, 20)]
    assert [(row["at"], row["events"]) for row in answer["latest"]] == [(999_060, 30)]


def test_history_kept_for_a_minute(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[int] = []

    def slow_history(hours: int) -> dict[str, list[dict[str, float]]]:
        asked.append(hours)
        return {}

    monkeypatch.setattr(stats, "history", slow_history)
    stats.history_page.cache_clear()
    for minute in (1, 1, 1, 2):
        stats.history_page(stats.DEFAULT_HOURS, minute)
    assert asked == [stats.DEFAULT_HOURS] * 2
