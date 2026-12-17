"""Tests for tools/playtest_report.py: the playtest logs and the verdict on milestone M3."""

from __future__ import annotations

import codecs
import json
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest

import playtest_report as tool
from tft.playtest import PlaytestLog, Setup

SETUP = Setup("0.5.0", "5c550ffc30673da2", "starter", 7, 7)
NOW = datetime(2027, 1, 12, 14, 3, tzinfo=UTC)
MATCH = {
    "format": 1,
    "kind": "match",
    "tester": "T01",
    "match": "abc",
    "at": "2027-01-12T14:03Z",
    "version": "0.5.0",
    "rules": "5c550ffc30673da2",
    "pack": "starter",
    "bots": 7,
    "bots_max": 7,
}
ROUND = {
    "format": 1,
    "kind": "round",
    "tester": "T01",
    "match": "abc",
    "round": "1-1",
    "seconds": 41.5,
    "actions": {"buy": 2},
    "place": None,
}


def play(
    folder: Path,
    code: str,
    lengths: list[float],
    *,
    setup: Setup = SETUP,
    place: int | None = 4,
    at: datetime = NOW,
) -> Path:
    """Write one tester's match with the server's own log: one round per length."""
    readings = [0.0]
    for seconds in lengths:
        readings.append(readings[-1] + seconds)
    log = PlaytestLog(folder / f"{code}.jsonl", clock=iter(readings).__next__, now=lambda: at)
    assert log.check() == 0
    watch = log.start(f"m-{code}", setup)
    for index in range(len(lengths)):
        ended = place if index == len(lengths) - 1 else None
        watch.lap(f"{index // 7 + 1}-{index % 7 + 1}", ["buy"] * (index % 2), ended)
    return log.path


def players(folder: Path, medians: list[float], rounds: int = 12) -> Path:
    """Write one tester per median, every round of a tester as long as the median."""
    for number, median in enumerate(medians, start=1):
        play(folder, f"T{number:02}", [median] * rounds)
    return folder


def text_of(folder: Path) -> str:
    return tool.report(tool.read_logs([folder]))


def verdict_of(text: str, criterion: str) -> str:
    """Return the last cell of a row of the criteria table."""
    line = next(line for line in text.splitlines() if line.startswith(criterion))
    return re.split(r"\s{2,}", line.strip())[-1]


def test_the_report_reads_what_the_server_writes(tmp_path: Path) -> None:
    path = play(tmp_path, "t07", [95.0, 41.5, 30.0], place=2)
    log = tool.read_logs([path])
    assert (log.files, log.skipped, len(log.starts)) == (1, 0, 1)
    assert log.starts[0] == tool.Start("T07", "m-t07", "2027-01-12T14:03Z", SETUP)
    assert [(lap.label, lap.seconds, dict(lap.actions), lap.place) for lap in log.laps] == [
        ("1-1", 95.0, {}, None),
        ("1-2", 41.5, {"buy": 1}, None),
        ("1-3", 30.0, {}, 2),
    ]


def test_a_byte_order_mark_does_not_hide_the_first_record(tmp_path: Path) -> None:
    odd = Setup("0.5.0", "5c550ffc30673da2", "starter", 3, 7)
    path = play(tmp_path, "T01", [40.0] * 10, setup=odd)
    path.write_bytes(codecs.BOM_UTF8 + path.read_bytes())
    log = tool.read_logs([tmp_path])
    assert (log.starts[0].setup, log.skipped) == (odd, 0)
    assert tool.select(log).counted == {}


def test_a_whole_record_is_read_and_anything_else_is_not() -> None:
    assert tool.parse_line(json.dumps(MATCH)) == tool.Start(
        "T01", "abc", "2027-01-12T14:03Z", SETUP
    )
    assert tool.parse_line(json.dumps(ROUND)) == tool.Lap(
        "T01", "abc", "1-1", 41.5, {"buy": 2}, None
    )
    assert tool.parse_line(json.dumps({**MATCH, "pack": None})) is not None
    assert tool.parse_line(json.dumps({**ROUND, "seconds": 0, "place": 1, "actions": {}}))
    assert tool.parse_line(json.dumps({**ROUND, "actions": {"buy": 300, "sell": 200}}))


@pytest.mark.parametrize(
    "line",
    [
        "",
        "not json",
        "[1, 2]",
        "[" * 100_000,
        json.dumps({**MATCH, "format": 2}),
        json.dumps({**MATCH, "format": True}),
        json.dumps({**MATCH, "format": 1.0}),
        json.dumps({**MATCH, "format": "1"}),
        json.dumps({key: value for key, value in MATCH.items() if key != "format"}),
        json.dumps({**MATCH, "kind": "other"}),
        json.dumps({**MATCH, "tester": "T 01"}),
        json.dumps({**MATCH, "tester": ""}),
        json.dumps({**MATCH, "pack": 5}),
        json.dumps({**MATCH, "bots": True}),
        json.dumps({**MATCH, "bots_max": -1}),
        json.dumps({key: value for key, value in MATCH.items() if key != "rules"}),
        json.dumps({**ROUND, "round": "first"}),
        json.dumps({**ROUND, "seconds": -0.1}),
        json.dumps({**ROUND, "seconds": "41.5"}),
        json.dumps({**ROUND, "seconds": True}),
        json.dumps({**ROUND, "seconds": float("nan")}),
        json.dumps({**ROUND, "seconds": float("inf")}),
        json.dumps({**ROUND, "seconds": 10**400}),
        json.dumps({**ROUND, "place": 0}),
        json.dumps({**ROUND, "place": 2.5}),
        json.dumps({**ROUND, "actions": {"dance": 1}}),
        json.dumps({**ROUND, "actions": {"buy": -1}}),
        json.dumps({**ROUND, "actions": ["buy"]}),
        json.dumps({**ROUND, "actions": {"buy": 501}}),
        json.dumps({**ROUND, "actions": {"buy": 300, "sell": 201}}),
        json.dumps({**ROUND, "actions": {"buy": 10**4298}}),
        json.dumps({**ROUND, "match": 7}),
    ],
)
def test_a_line_that_is_not_a_whole_record_is_skipped(line: str) -> None:
    assert tool.parse_line(line) is None


@pytest.mark.parametrize(
    ("size", "expected"),
    [
        (5, None),
        (6, (1, 6, 0.96875)),
        (7, (1, 7, 0.984375)),
        (9, (2, 8, 0.9609375)),
        (10, (2, 9, 0.978515625)),
        (12, (3, 10, 1 - 158 / 4096)),
    ],
)
def test_the_interval_is_the_sign_test_interval(
    size: int, expected: tuple[float, float, float] | None
) -> None:
    values = [float(value) for value in range(size, 0, -1)]
    assert tool.median_interval(values) == expected


@pytest.mark.parametrize(
    ("median", "interval", "word"),
    [
        (59.9, None, "MET"),
        (60.0, None, "NOT MET"),
        (50.0, (40.0, 55.0, 0.97), "MET, clearly"),
        (50.0, (40.0, 60.0, 0.97), "MET, narrowly"),
        (70.0, (60.0, 80.0, 0.97), "NOT MET, clearly"),
        (70.0, (59.0, 80.0, 0.97), "NOT MET, narrowly"),
    ],
)
def test_the_verdict_says_how_clearly(
    median: float, interval: tuple[float, float, float] | None, word: str
) -> None:
    assert tool.verdict_word(median, interval) == word


def test_ten_testers_with_short_rounds_meet_m3(tmp_path: Path) -> None:
    text = text_of(players(tmp_path, [30.0, 35, 38, 40, 42, 44, 45, 48, 50, 52]))
    criteria = text.split("== Exit criteria of milestone M3 ==\n")[1].split("\n\n")[0]
    note, *rows = criteria.splitlines()
    assert note == (
        "The log counts tester codes, not people: count only codes you gave to different "
        "people from outside the project."
    )
    assert [re.split(r"\s{2,}", row) for row in rows] == [
        ["Criterion", "Measured", "Verdict"],
        ["Ten external players", "10 testers with 10+ rounds", "MET"],
        [
            "Median round under 60 seconds",
            "43.0 s, the median of 10 testers' own medians",
            "MET, clearly",
        ],
        ["Milestone M3", "both rows above", "MET"],
    ]
    assert "lies between 35.0 s and 50.0 s (97.9% confidence)" in text
    assert "recruited.\nTesters' medians, fastest first (s): 30.0 35.0 38.0 40.0 42.0" in text
    assert "Testers under 60 s: 10 of 10." in text
    assert "Rounds with no planning action: 50%." in text
    assert "- (nothing)" in text
    assert "- (none)" in text


def test_nine_testers_or_long_rounds_do_not_meet_m3(tmp_path: Path) -> None:
    nine = text_of(players(tmp_path / "nine", [40.0] * 9))
    assert verdict_of(nine, "Ten external players") == "NOT MET"
    assert verdict_of(nine, "Median round under 60 seconds") == "MET, clearly"
    assert verdict_of(nine, "Milestone M3") == "NOT MET"
    slow = text_of(players(tmp_path / "slow", [55.0, 58, 61, 62, 64, 66, 70, 75, 80, 90]))
    assert verdict_of(slow, "Median round under 60 seconds") == "NOT MET, narrowly"
    assert verdict_of(slow, "Milestone M3") == "NOT MET"
    few = text_of(players(tmp_path / "few", [40.0, 41, 42]))
    assert verdict_of(few, "Median round under 60 seconds") == "MET"
    assert "How sure: fewer than six testers, too few for an interval." in few


def test_a_median_just_under_the_limit_is_not_printed_as_the_limit(tmp_path: Path) -> None:
    middle = text_of(players(tmp_path / "middle", [50.0, 52, 55, 57, 59.9, 60, 61, 62, 63, 70]))
    assert "59.95 s, the median of 10 testers' own medians" in middle
    assert verdict_of(middle, "Median round under 60 seconds") == "MET, narrowly"
    row = next(line for line in middle.splitlines() if line.startswith("Every round"))
    assert re.split(r"\s{2,}", row)[1:] == ["59.95 s", "same"]
    players(tmp_path / "edge", [40.0, 41, 42, 43, 44, 45, 46, 47])
    play(tmp_path / "edge", "T09", [59.9] * 6 + [60.0] * 6)
    play(tmp_path / "edge", "T10", [60.0] * 12)
    edge = text_of(tmp_path / "edge")
    assert verdict_of(edge, "Median round under 60 seconds") == "MET, clearly"
    assert "lies between 41.0 s and 59.95 s (97.9% confidence)" in edge
    assert "fastest first (s): 40.0 41.0 42.0 43.0 44.0 45.0 46.0 47.0 59.95 60.0\n" in edge
    assert "Testers under 60 s: 9 of 10." in edge
    assert [tool.seconds_text(value) for value in (59.94, 59.96, 60.0, 60.04)] == [
        "59.9",
        "59.96",
        "60.0",
        "60.0",
    ]


def test_a_tester_counts_from_the_tenth_round(tmp_path: Path) -> None:
    play(tmp_path, "T01", [40.0] * 10)
    play(tmp_path, "T02", [40.0] * 9)
    selection = tool.select(tool.read_logs([tmp_path]))
    assert (list(selection.counted), list(selection.short)) == (["T01"], ["T02"])


def test_without_a_counted_tester_there_is_no_median(tmp_path: Path) -> None:
    text = text_of(players(tmp_path, [40.0], rounds=9))
    assert verdict_of(text, "Median round under 60 seconds") == "NOT MET"
    assert "no tester has 10 rounds yet" in text
    assert "How sure" not in text
    assert "== Checks ==" not in text
    assert "== Planning actions ==" not in text
    assert "- Tester T01: 9 round(s), the last 2-2: fewer than 10." in text


def test_odd_lobbies_and_early_stoppers_are_left_out_and_checked(tmp_path: Path) -> None:
    players(tmp_path, [50.0, 55, 58, 61.5, 70, 75])
    play(tmp_path, "T07", [90.0] * 9, place=None)
    play(tmp_path, "T08", [20.0] * 12, setup=Setup("0.5.0", "5c550ffc30673da2", "starter", 3, 7))
    play(tmp_path, "T09", [20.0] * 12, setup=Setup("0.5.1", "0" * 16, None, 7, 7))
    text = text_of(tmp_path)
    assert verdict_of(text, "Median round under 60 seconds") == "MET, narrowly"
    assert "59.8 s, the median of 6 testers' own medians" in text
    assert "Rounds with no planning action: 50%." in text
    assert text.endswith("Warnings (read them before quoting the result):\n- (none)")
    rows = [line for line in text.splitlines() if line.startswith(("Every round", "With the"))]
    assert [re.split(r"\s{2,}", row)[1:] for row in rows] == [
        ["59.8 s", "same"],
        ["61.5 s", "DIFFERENT"],
    ]
    assert "- Tester T07: 9 round(s), the last 2-2: fewer than 10." in text
    assert "- Tester T08, match m-T08: 3 of 7 bots, market pack starter: not the default" in text
    assert "- Tester T09, match m-T09: 7 of 7 bots, power mode: not the default lobby" in text


def test_the_tester_table_shows_how_each_session_went(tmp_path: Path) -> None:
    # 300.0 s is the edge of a long round and does not count as one; 400.0 s does.
    play(tmp_path, "T01", [95.0, *[40.0] * 8, 300.0, 400.0, 30.0], place=1)
    play(tmp_path, "T02", [50.0] * 4, place=None)
    play(tmp_path, "T03", [59.6] * 12)
    text = text_of(tmp_path)
    table = text.split("== Testers ==")[1].split("\n\n")[0].splitlines()
    rows = {line.split()[0]: re.split(r"\s{2,}", line) for line in table if line.startswith("T0")}
    assert rows["T01"][1:] == ["yes", "1", "12", "95", "40.0", "400", "1", "6", "placed 1st"]
    assert rows["T02"][1:] == ["no", "1", "4", "50", "50.0", "50", "0", "2", "left after 1-4"]
    # Counted as under 60 s, so its median must not read 60 as a whole number would.
    assert rows["T03"][4:7] == ["60", "59.6", "60"]
    assert [tool.ordinal(place) for place in (1, 2, 3, 4, 8)] == ["1st", "2nd", "3rd", "4th", "8th"]


def test_the_actions_table_counts_testers_and_times(tmp_path: Path) -> None:
    text = text_of(players(tmp_path, [40.0, 45.0]))
    table = text.split("== Planning actions ==")[1].splitlines()
    assert re.split(r"\s{2,}", next(row for row in table if row.startswith("buy"))) == [
        "buy",
        "2",
        "12",
    ]
    assert re.split(r"\s{2,}", next(row for row in table if row.startswith("sell"))) == [
        "sell",
        "0",
        "0",
    ]


def test_warnings_name_what_to_check_before_quoting(tmp_path: Path) -> None:
    play(tmp_path, "T01", [40.0] * 12)
    play(tmp_path / "again", "T01", [40.0] * 3, setup=Setup("0.5.1", "0" * 16, "starter", 7, 7))
    stray = json.dumps({**ROUND, "tester": "T02", "match": "lost"})
    (tmp_path / "T02.jsonl").write_bytes(f"{stray}\nnot a record\n".encode())
    text = tool.report(tool.read_logs([tmp_path, tmp_path / "again"]))
    warnings = text.split("Warnings (read them before quoting the result):\n")[1].splitlines()
    assert warnings == [
        "- The counted matches were not all played on one build, rules and pack.",
        "- 1 round(s) have no match record; they are counted as played.",
        "- 1 line(s) held no record and were skipped.",
        "- Tester T01 has 2 matches: check the session sheet.",
    ]
    assert "- Tester T02: 1 round(s), the last 1-1: fewer than 10." in text
    assert text.startswith("Read 3 file(s): 2 match(es) and 16 round(s), 2027-01-12 to 2027-01-12")


def test_a_folder_is_read_without_its_other_files_and_markdown_is_ascii(tmp_path: Path) -> None:
    players(tmp_path, [40.0])
    (tmp_path / "notes.txt").write_text("not a log", encoding="utf-8")
    odd = {**MATCH, "tester": "T02", "match": "caf\u00e9", "bots": 3}
    (tmp_path / "T02.jsonl").write_bytes(f"{json.dumps(odd, ensure_ascii=False)}\n".encode())
    upper = PlaytestLog(tmp_path / "T03.JSONL", clock=iter([0.0, 40.0]).__next__, now=lambda: NOW)
    upper.start("m-T03", SETUP).lap("1-1", [], None)
    (tmp_path / "T09.jsonl").mkdir()
    log = tool.read_logs([tmp_path])
    assert log.files == 3
    text = tool.report(log, "markdown")
    assert "### Exit criteria of milestone M3" in text
    assert "| Criterion | Measured | Verdict |" in text
    assert "too few for an interval.\n\nTesters' medians, fastest first (s): 40.0\n\n" in text
    assert "- Tester T02, match caf?: 3 of 7 bots, market pack starter: not the default" in text
    assert "- Tester T03: 1 round(s), the last 1-1: fewer than 10." in text
    assert text.isascii()
    with pytest.raises(ValueError, match="the format must be one of text, markdown"):
        tool.report(log, "html")


def test_main_prints_the_report_or_says_why_not(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    players(tmp_path / "logs", [40.0])
    assert tool.main([str(tmp_path / "logs")]) == 0
    assert "== Exit criteria of milestone M3 ==" in capsys.readouterr().out
    assert tool.main([str(tmp_path / "missing.jsonl")]) == 2
    assert capsys.readouterr().err.startswith("playtest_report: ")
    (tmp_path / "empty").mkdir()
    assert tool.main([str(tmp_path / "empty")]) == 2
    assert "no playtest record of format 1" in capsys.readouterr().err


def test_the_heading_gives_the_first_and_the_last_day_played(tmp_path: Path) -> None:
    play(tmp_path, "T01", [40.0] * 10, at=datetime(2027, 1, 14, 9, 30, tzinfo=UTC))
    play(tmp_path, "T02", [40.0] * 10)
    play(tmp_path, "T03", [40.0] * 10, at=datetime(2027, 1, 13, 18, 0, tzinfo=UTC))
    assert text_of(tmp_path).startswith(
        "Read 3 file(s): 3 match(es) and 30 round(s), 2027-01-12 to 2027-01-14 (UTC)."
    )


def test_a_log_with_impossible_action_counts_still_gets_a_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = play(tmp_path, "T01", [40.0] * 10)
    # 4300 digits is the most Python turns into text; ten such counts add up to more.
    huge = json.dumps({**ROUND, "round": "2-1", "match": "m-T01", "actions": {"buy": 10**4299}})
    with path.open("a", encoding="ascii") as stream:
        _ = stream.write(f"{huge}\n" * 10)
    assert tool.main([str(tmp_path)]) == 0
    text = capsys.readouterr().out
    assert "- 10 line(s) held no record and were skipped." in text
