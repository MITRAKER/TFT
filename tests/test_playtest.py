"""Tests for :mod:`tft.playtest`: the playtest log and the stopwatch, on fake clocks."""

from __future__ import annotations

import ast
import json
import threading
import time
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from importlib.resources import files
from pathlib import Path

import pytest

from tft.playtest import (
    MAX_LOG_BYTES,
    PlaytestLog,
    Setup,
    Stopwatch,
    ignore,
    label_of,
    utc_now,
)

NOW = datetime(2027, 1, 12, 14, 3, 59, tzinfo=UTC)
SETUP = Setup("0.5.0", "5c550ffc30673da2", "starter", 7, 7)


def clock(*readings: float) -> Callable[[], float]:
    """A clock that gives these readings and fails the test on one more."""
    return iter(readings).__next__


def lines(path: Path) -> list[dict[str, object]]:
    return [json.loads(line) for line in path.read_text(encoding="ascii").splitlines()]


def test_the_file_name_is_the_tester_code() -> None:
    assert label_of(Path("playtest/T07.jsonl")) == "T07"
    assert label_of(Path("t-07.JSONL")) == "T-07"
    for bad in ("T07.txt", "T 07.jsonl", "a.b.jsonl", ".jsonl", "-T07.jsonl", "X" * 17 + ".jsonl"):
        with pytest.raises(ValueError, match="named after the tester's code"):
            label_of(Path(bad))


def test_the_log_checks_its_settings_and_its_file(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="limit must be positive"):
        PlaytestLog(tmp_path / "T01.jsonl", limit=0)
    log = PlaytestLog(tmp_path / "new" / "T01.jsonl", limit=100)
    assert log.check() == 0
    assert log.path.is_file()
    log.path.write_bytes(b"x" * 40)
    assert log.check() == 40
    log.path.write_bytes(b"x" * 100)
    with pytest.raises(ValueError, match="is full"):
        log.check()
    folder = tmp_path / "T02.jsonl"
    folder.mkdir()
    with pytest.raises(OSError, match="T02"):
        PlaytestLog(folder).check()


def test_a_match_and_its_rounds_are_recorded_line_by_line(tmp_path: Path) -> None:
    told: list[str] = []
    path = tmp_path / "t07.jsonl"
    log = PlaytestLog(
        path, clock=clock(100.0, 141.5, 150.0), now=lambda: NOW, notify_owner=told.append
    )
    watch = log.start("Qh3x7_pZr2aB", SETUP)
    watch.lap("1-1", ["field", "buy", "buy"], None)
    watch.lap("1-2", [], 4)
    assert path.read_text(encoding="ascii").splitlines() == [
        (
            '{"format":1,"kind":"match","tester":"T07","match":"Qh3x7_pZr2aB",'
            '"at":"2027-01-12T14:03Z","version":"0.5.0","rules":"5c550ffc30673da2",'
            '"pack":"starter","bots":7,"bots_max":7}'
        ),
        (
            '{"format":1,"kind":"round","tester":"T07","match":"Qh3x7_pZr2aB","round":"1-1",'
            '"seconds":41.5,"actions":{"buy":2,"field":1},"place":null}'
        ),
        (
            '{"format":1,"kind":"round","tester":"T07","match":"Qh3x7_pZr2aB","round":"1-2",'
            '"seconds":8.5,"actions":{},"place":4}'
        ),
    ]
    assert told == [
        "playtest T07: match Qh3x7_pZr2aB started, 7 of 7 bots, market pack starter",
        "playtest T07: round 1-1 took 41.5 s",
        "playtest T07: round 1-2 took 8.5 s, final place 4",
    ]


def test_the_owner_hears_when_a_match_is_not_the_default_lobby(tmp_path: Path) -> None:
    told: list[str] = []
    log = PlaytestLog(tmp_path / "T01.jsonl", clock=clock(1.0), notify_owner=told.append)
    _ = log.start("m", Setup("0.5.0", "d", None, 3, 7))
    assert told == [
        (
            "playtest T01: match m started, 3 of 7 bots, power mode: not the default lobby, "
            "the report leaves it out"
        )
    ]
    assert Setup("0.5.0", "d", "starter", 7, 7).default
    assert not Setup("0.5.0", "d", "starter", 6, 7).default


def test_a_round_never_lasts_less_than_nothing(tmp_path: Path) -> None:
    log = PlaytestLog(tmp_path / "T01.jsonl", clock=clock(99.0))
    Stopwatch(log, "m", 100.0).lap("1-1", [], None)
    assert lines(log.path)[0]["seconds"] == 0.0


def test_the_log_fills_to_its_limit_and_says_so_once(tmp_path: Path) -> None:
    told: list[str] = []
    log = PlaytestLog(tmp_path / "T01.jsonl", notify_owner=told.append, limit=204)
    for number in range(6):
        log.write({"kind": "round", "n": number})
    # Six lines of 34 bytes end exactly on the limit, and the limit itself is allowed.
    assert log.path.stat().st_size == 204
    assert told == []
    for number in range(6, 10):
        log.write({"kind": "round", "n": number})
    assert len(lines(log.path)) == 6
    assert told == [f"playtest: {log.path} is full; nothing from here on is recorded in it"]


def test_a_full_log_stays_full_even_for_a_shorter_line(tmp_path: Path) -> None:
    told: list[str] = []
    log = PlaytestLog(tmp_path / "T01.jsonl", notify_owner=told.append, limit=210)
    for number in range(5):
        log.write({"kind": "round", "n": number})
    log.write({"kind": "round", "n": 5, "note": "x" * 20})
    assert log.full
    # 34 more bytes would fit under 210, but a line after the gap would be misleading.
    log.write({"kind": "round", "n": 6})
    assert [line["n"] for line in lines(log.path)] == [0, 1, 2, 3, 4]
    assert told == [f"playtest: {log.path} is full; nothing from here on is recorded in it"]


def test_a_failed_write_loses_one_line_and_the_owner_hears_of_it(tmp_path: Path) -> None:
    told: list[str] = []
    held: list[bool] = []

    def notify(message: str) -> None:
        told.append(message)
        held.append(log.lock.locked())

    path = tmp_path / "T01.jsonl"
    log = PlaytestLog(path, notify_owner=notify)
    path.mkdir()
    log.write({"kind": "round", "n": 1})
    log.write({"kind": "round", "n": 2})
    path.rmdir()
    log.write({"kind": "round", "n": 3})
    log.write({"kind": "round", "n": 4})
    assert [line["n"] for line in lines(path)] == [3, 4]
    assert len(told) == 2
    assert told[0].startswith(f"playtest: cannot write {path} (")
    assert told[0].endswith("); a line is lost")
    assert told[1] == f"playtest: {path} is written again"
    # The owner is told outside the log's lock, so a slow terminal never holds up a write.
    assert held == [False, False]


def test_the_defaults_are_the_monotonic_clock_utc_and_silence(tmp_path: Path) -> None:
    log = PlaytestLog(tmp_path / "T01.jsonl")
    assert log.clock is time.monotonic
    assert log.now is utc_now
    assert log.notify_owner is ignore
    assert log.limit == MAX_LOG_BYTES
    assert utc_now().tzinfo is UTC
    ignore("nobody listens")
    assert not log.path.exists()


def test_many_threads_write_whole_lines(tmp_path: Path) -> None:
    log = PlaytestLog(tmp_path / "T01.jsonl")

    def write_many(thread: int) -> None:
        for number in range(50):
            log.write({"kind": "round", "thread": thread, "n": number})

    threads = [threading.Thread(target=write_many, args=(index,)) for index in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(lines(log.path)) == 400


ENGINE_EXEMPT = {"server.py", "playtest.py", "cli.py", "__main__.py"}
CLOCK_CALLS = {"now", "utcnow", "today", "time", "monotonic", "perf_counter", "process_time"}
CLOCK_MODULES = {"time", "tft.playtest", "tft.server", "tft.cli"}


def imported(tree: ast.Module) -> Iterable[str]:
    """Every module a tree imports, also as ``package.name`` for ``from package import name``."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            yield module
            yield from (f"{module}.{alias.name}" for alias in node.names)


def called(tree: ast.Module) -> Iterable[str]:
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            function = node.func
            if isinstance(function, ast.Attribute):
                yield function.attr
            elif isinstance(function, ast.Name):
                yield function.id


def test_the_engine_never_reads_a_clock() -> None:
    package = Path(str(files("tft")))
    modules = sorted(path for path in package.glob("*.py") if path.name not in ENGINE_EXEMPT)
    assert len(modules) >= 12
    for module in modules:
        tree = ast.parse(module.read_text(encoding="utf-8"))
        assert not set(imported(tree)) & CLOCK_MODULES, module.name
        clocks = {name.removesuffix("_ns") for name in called(tree)} & CLOCK_CALLS
        assert not clocks, f"{module.name} calls {clocks}"
