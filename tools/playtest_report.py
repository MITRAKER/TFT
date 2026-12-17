#!/usr/bin/env python3
"""Read the playtest logs and say whether the exit criteria of milestone M3 are met.

``tft serve --playtest playtest/T07.jsonl`` writes one file per tester, one JSON
line per match and per round (docs/PLAYTEST.md). This tool reads them and prints
the two exit criteria of docs/PRD.md section 11 and how sure the second one is,
two checks that compute the median another reasonable way, a row per tester, the
planning actions the testers used, what was left out and why, and warnings.

Usage::

    python tools/playtest_report.py PATH [PATH ...] [--format text|markdown]

A PATH is a ``.jsonl`` file or a folder whose ``.jsonl`` files are read. The
rules below were fixed before the first session; the output is ASCII only.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import statistics
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from balance_report import Table, render_markdown, render_text
from tft.playtest import FORMAT, LABEL, SUFFIX, Setup
from tft.replay import ACTIONS
from tft.server import MAX_ROUND_ACTIONS

ROUND_LIMIT = 60.0
"""Seconds: the median round must be under this."""

PLAYERS_NEEDED = 10
MIN_ROUNDS = 10
"""Rounds a tester needs to count: stages 1 and 2. No seat is knocked out before round 15."""

CONFIDENCE = 0.95
PAUSE = 300.0
"""Seconds: a round longer than this is counted in the tester table as a long round."""

FORMATS = ("text", "markdown")
ROUND_LABEL = re.compile(r"[1-9][0-9]*-[1-9][0-9]*")
ORDINALS = ("1st", "2nd", "3rd")
DEFINITION = (
    "A round runs from the moment the server opens it (the match is created, or the Fight "
    "before it is answered) to the moment the server has answered the Fight that ends it: "
    "watching the previous fight, reading its result, choosing an augment and planning. "
    f"A tester counts with {MIN_ROUNDS} rounds or more in matches with the default lobby "
    "(every bot, market on). Each tester counts once: the result is the median of the "
    "testers' own median rounds. These rules were fixed in docs/PLAYTEST.md before the "
    "first session."
)
CODES_NOTE = (
    "The log counts tester codes, not people: count only codes you gave to different people "
    "from outside the project."
)


@dataclass(frozen=True)
class Start:
    """A match record: the tester, the match, when it started (UTC) and how it was set up."""

    tester: str
    match: str
    at: str
    setup: Setup


@dataclass(frozen=True)
class Lap:
    """A round record: its label, its length, its planning actions and the final place."""

    tester: str
    match: str
    label: str
    seconds: float
    actions: Mapping[str, int]
    place: int | None


@dataclass(frozen=True)
class Log:
    """Every record read, and how many lines held no record."""

    files: int
    starts: tuple[Start, ...]
    laps: tuple[Lap, ...]
    skipped: int


@dataclass(frozen=True)
class Selection:
    """Each tester's rounds in default matches, split by :data:`MIN_ROUNDS`, and the rest."""

    counted: dict[str, list[Lap]]
    short: dict[str, list[Lap]]
    left_out: tuple[Start, ...]


@dataclass(frozen=True)
class Verdict:
    """The answer to the second criterion: the testers' own medians and their median."""

    medians: tuple[float, ...]
    median: float | None
    interval: tuple[float, float, float] | None
    word: str

    @property
    def met(self) -> bool:
        """Return whether the median round is under :data:`ROUND_LIMIT`."""
        return self.word.startswith("MET")


def text_field(record: Mapping[str, object], key: str) -> str:
    """Return the text at ``key``.

    Raises:
        ValueError: If it is missing, empty or not text.
    """
    value = record.get(key)
    if not isinstance(value, str) or not value:
        msg = f"{key} is not a text"
        raise ValueError(msg)
    return value


def count_field(record: Mapping[str, object], key: str) -> int:
    """Return the whole number at ``key``.

    Raises:
        ValueError: If it is missing, not a whole number or below 0.
    """
    value = record.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        msg = f"{key} is not a whole number"
        raise ValueError(msg)
    return value


def seconds_of(raw: object) -> float:
    """Return a round's length in seconds.

    Raises:
        ValueError: Unless it is a finite number of at least 0 that fits in a float.
    """
    if (
        isinstance(raw, bool)
        or not isinstance(raw, int | float)
        or not 0 <= raw <= sys.float_info.max
    ):
        msg = "seconds is not a finite number of at least 0"
        raise ValueError(msg)
    return float(raw)


def counts_of(raw: object) -> dict[str, int]:
    """Return a round's planning actions by kind.

    Raises:
        ValueError: Unless every kind is a known action, every count a whole number, and
            the round holds no more actions than the server takes in one round.
    """
    if not isinstance(raw, dict) or not set(raw) <= set(ACTIONS):
        msg = "actions are not counts of known kinds"
        raise ValueError(msg)
    counts = {kind: count_field(raw, kind) for kind in raw}
    if sum(counts.values()) > MAX_ROUND_ACTIONS:
        msg = f"a round holds more than {MAX_ROUND_ACTIONS} actions"
        raise ValueError(msg)
    return counts


def start_of(record: Mapping[str, object]) -> Start:
    """Return a match record as a :class:`Start`.

    Raises:
        ValueError: If a field is missing or of the wrong type.
    """
    pack = record.get("pack")
    if pack is not None and not isinstance(pack, str):
        msg = "pack is neither text nor null"
        raise ValueError(msg)
    tester, match, at, version, rules = (
        text_field(record, key) for key in ("tester", "match", "at", "version", "rules")
    )
    setup = Setup(
        version, rules, pack, count_field(record, "bots"), count_field(record, "bots_max")
    )
    return Start(tester, match, at, setup)


def lap_of(record: Mapping[str, object]) -> Lap:
    """Return a round record as a :class:`Lap`.

    Raises:
        ValueError: If a field is missing or of the wrong type.
    """
    label = text_field(record, "round")
    place = None if record.get("place") is None else count_field(record, "place")
    if ROUND_LABEL.fullmatch(label) is None or place == 0:
        msg = "round is not a round label, or place is 0"
        raise ValueError(msg)
    return Lap(
        text_field(record, "tester"),
        text_field(record, "match"),
        label,
        seconds_of(record.get("seconds")),
        counts_of(record.get("actions")),
        place,
    )


def record_of(record: object) -> Start | Lap:
    """Return one decoded line as a :class:`Start` or a :class:`Lap`.

    Raises:
        ValueError: If it is not a record of this format.
    """
    if not isinstance(record, dict) or count_field(record, "format") != FORMAT:
        msg = f"not a record of format {FORMAT}"
        raise ValueError(msg)
    if LABEL.fullmatch(text_field(record, "tester")) is None:
        msg = "tester is not a tester code"
        raise ValueError(msg)
    if record.get("kind") == "match":
        return start_of(record)
    if record.get("kind") == "round":
        return lap_of(record)
    msg = "kind is neither match nor round"
    raise ValueError(msg)


def parse_line(text: str) -> Start | Lap | None:
    """Return the record on one line of a log, or ``None`` when the line holds none."""
    try:
        return record_of(json.loads(text))
    except (ValueError, RecursionError):
        return None


def files_in(paths: Sequence[Path]) -> list[Path]:
    """Return the files to read: every file given, and the ``.jsonl`` files in every folder.

    The suffix is matched in any case, as the server takes it, on every platform. A folder
    inside a folder is not read, even when its name ends in ``.jsonl``.
    """
    found: list[Path] = []
    for path in paths:
        found.extend(
            sorted(
                item for item in path.iterdir() if item.suffix.lower() == SUFFIX and item.is_file()
            )
            if path.is_dir()
            else [path]
        )
    return found


def read_logs(paths: Sequence[Path]) -> Log:
    """Read every record of the logs at ``paths``, file by file and line by line.

    A byte-order mark, which some editors write when they save a file, is dropped.

    Raises:
        OSError: If a file cannot be read.
        ValueError: If no file holds a single record of this format.
    """
    files = files_in(paths)
    starts: list[Start] = []
    laps: list[Lap] = []
    skipped = 0
    for file in files:
        for text in file.read_text(encoding="utf-8-sig", errors="replace").splitlines():
            record = parse_line(text)
            if isinstance(record, Start):
                starts.append(record)
            elif isinstance(record, Lap):
                laps.append(record)
            else:
                skipped += 1
    if not starts and not laps:
        msg = f"no playtest record of format {FORMAT} in {', '.join(map(str, paths))}"
        raise ValueError(msg)
    return Log(len(files), tuple(starts), tuple(laps), skipped)


def select(log: Log) -> Selection:
    """Group the rounds of default matches by tester and split them by :data:`MIN_ROUNDS`.

    A round whose match record is missing is kept: its setup is unknown, not wrong.
    """
    left_out = tuple(start for start in log.starts if not start.setup.default)
    excluded = {start.match for start in left_out}
    rounds: dict[str, list[Lap]] = {}
    for lap in log.laps:
        if lap.match not in excluded:
            rounds.setdefault(lap.tester, []).append(lap)
    counted = {code: laps for code, laps in rounds.items() if len(laps) >= MIN_ROUNDS}
    short = {code: laps for code, laps in rounds.items() if len(laps) < MIN_ROUNDS}
    return Selection(counted, short, left_out)


def own_medians(groups: Mapping[str, Sequence[Lap]]) -> list[float]:
    """Return each tester's median round, fastest first."""
    return sorted(statistics.median(lap.seconds for lap in laps) for laps in groups.values())


def median_interval(values: Sequence[float]) -> tuple[float, float, float] | None:
    """Return the sign-test interval for the median of ``values``: low, high and coverage.

    It runs from the k-th smallest to the k-th largest value, with the largest k that
    keeps the coverage at :data:`CONFIDENCE` or more; ``None`` for fewer than six values.
    """
    ordered = sorted(values)
    size = len(ordered)
    best = None
    for k in range(1, size // 2 + 1):
        coverage = 1 - 2 * sum(math.comb(size, below) for below in range(k)) / 2**size
        if coverage < CONFIDENCE:
            break
        best = (ordered[k - 1], ordered[size - k], coverage)
    return best


def verdict_word(median: float, interval: tuple[float, float, float] | None) -> str:
    """Return MET or NOT MET for ``median`` and, when there is an interval, how clearly."""
    word = "MET" if median < ROUND_LIMIT else "NOT MET"
    if interval is None:
        return word
    low, high, _ = interval
    clear = high < ROUND_LIMIT if median < ROUND_LIMIT else low >= ROUND_LIMIT
    return f"{word}, {'clearly' if clear else 'narrowly'}"


def judge(selection: Selection) -> Verdict:
    """Answer the second criterion from the counted testers' own medians."""
    values = tuple(own_medians(selection.counted))
    if not values:
        return Verdict(values, None, None, "NOT MET")
    median = statistics.median(values)
    interval = median_interval(values)
    return Verdict(values, median, interval, verdict_word(median, interval))


def met(passed: bool) -> str:
    """Return the verdict word for a criterion that has ``passed`` or not."""
    return "MET" if passed else "NOT MET"


def seconds_text(value: float) -> str:
    """Return seconds to a tenth, or to a hundredth where a tenth would cross the limit.

    A median of 59.95 s is under :data:`ROUND_LIMIT`, so it is printed as 59.95, not as
    60.0. The server writes tenths, so every median is a multiple of 0.025 s and a
    hundredth is always enough.
    """
    text = f"{value:.1f}"
    return text if (float(text) < ROUND_LIMIT) == (value < ROUND_LIMIT) else f"{value:.2f}"


def criteria_table(selection: Selection, verdict: Verdict) -> Table:
    """Build the table of the two exit criteria and the milestone."""
    counted = len(selection.counted)
    players = counted >= PLAYERS_NEEDED
    measured = (
        f"no tester has {MIN_ROUNDS} rounds yet"
        if verdict.median is None
        else f"{seconds_text(verdict.median)} s, the median of {counted} testers' own medians"
    )
    rows = (
        ("Ten external players", f"{counted} testers with {MIN_ROUNDS}+ rounds", met(players)),
        (f"Median round under {ROUND_LIMIT:.0f} seconds", measured, verdict.word),
        ("Milestone M3", "both rows above", met(players and verdict.met)),
    )
    head = ("Criterion", "Measured", "Verdict")
    return Table("Exit criteria of milestone M3", CODES_NOTE, head, rows)


def how_sure(interval: tuple[float, float, float] | None) -> str:
    """Return the line that says how sure the median is."""
    if interval is None:
        return "How sure: fewer than six testers, too few for an interval."
    low, high, coverage = interval
    return (
        "How sure: for players like these testers, the median round lies between "
        f"{seconds_text(low)} s and {seconds_text(high)} s ({coverage:.1%} confidence). "
        "This covers chance in who came, not how they were recruited."
    )


def sureness(selection: Selection, verdict: Verdict) -> list[str]:
    """Return the lines under the criteria: how sure the median is and what it rests on."""
    if not verdict.medians:
        return []
    laps = [lap for group in selection.counted.values() for lap in group]
    idle = sum(not lap.actions for lap in laps) / len(laps)
    under = sum(value < ROUND_LIMIT for value in verdict.medians)
    return [
        how_sure(verdict.interval),
        f"Testers' medians, fastest first (s): {' '.join(map(seconds_text, verdict.medians))}",
        f"Testers under {ROUND_LIMIT:.0f} s: {under} of {len(verdict.medians)}.",
        (
            f"Rounds with no planning action: {idle:.0%}. A short round is good news only "
            "if the players were playing."
        ),
    ]


def check_row(name: str, values: Sequence[float], verdict: Verdict) -> tuple[str, str, str]:
    """Return one check: its median and whether it agrees with the verdict."""
    value = statistics.median(values)
    agrees = (value < ROUND_LIMIT) == verdict.met
    return (name, f"{seconds_text(value)} s", "same" if agrees else "DIFFERENT")


def checks_table(selection: Selection, verdict: Verdict) -> Table:
    """Build the checks: the median computed two other reasonable ways."""
    pooled = [lap.seconds for group in selection.counted.values() for lap in group]
    candidates = [(f"Every round counted once ({len(pooled)} rounds)", pooled)]
    if selection.short:
        everyone = own_medians({**selection.counted, **selection.short})
        name = f"With the {len(selection.short)} tester(s) who stopped early"
        candidates.append((name, everyone))
    rows = tuple(check_row(name, values, verdict) for name, values in candidates)
    note = "Quote the verdict above; if a line says DIFFERENT, quote that line too."
    return Table("Checks", note, ("Check", "Median", "Verdict"), rows)


def ordinal(place: int) -> str:
    """Return ``1st``, ``2nd``, ``3rd``, ``4th`` and so on, for the places of a lobby."""
    return ORDINALS[place - 1] if place <= len(ORDINALS) else f"{place}th"


def endings(laps: Sequence[Lap]) -> str:
    """Return how each match of a tester ended: the final place, or the last round played."""
    last = {lap.match: lap for lap in laps}
    return "; ".join(
        f"placed {ordinal(lap.place)}" if lap.place is not None else f"left after {lap.label}"
        for lap in last.values()
    )


def person_row(code: str, laps: Sequence[Lap], *, counted: bool) -> tuple[str, ...]:
    """Return one tester's row of the testers table."""
    seconds = [lap.seconds for lap in laps]
    return (
        code,
        "yes" if counted else "no",
        str(len({lap.match for lap in laps})),
        str(len(laps)),
        f"{seconds[0]:.0f}",
        seconds_text(statistics.median(seconds)),
        f"{max(seconds):.0f}",
        str(sum(value > PAUSE for value in seconds)),
        str(sum(not lap.actions for lap in laps)),
        endings(laps),
    )


def people_table(selection: Selection) -> Table:
    """Build the table with a row per tester, counted or not."""
    groups = {**selection.short, **selection.counted}
    rows = tuple(
        person_row(code, groups[code], counted=code in selection.counted) for code in sorted(groups)
    )
    head: tuple[str, ...] = ("Tester", "Counted", "Matches", "Rounds", "First round", "Median")
    head += ("Longest", f"Over {PAUSE / 60:.0f} min", "No action", "Ended")
    limit = f"{ROUND_LIMIT:.0f}"
    note = (
        f"Seconds. A median keeps its tenths, so a median under {limit} s never shows as "
        f"{limit}. The first round includes the first look at the game."
    )
    return Table("Testers", note, head, rows)


def actions_table(selection: Selection) -> Table:
    """Build the planning actions: how many counted testers used each kind, and how often."""
    used = [
        [sum(lap.actions.get(kind, 0) for lap in laps) for laps in selection.counted.values()]
        for kind in ACTIONS
    ]
    rows = tuple(
        (kind, str(sum(times > 0 for times in counts)), str(sum(counts)))
        for kind, counts in zip(ACTIONS, used, strict=True)
    )
    note = "Accepted actions of the counted testers. A kind few used is a finding for the debrief."
    return Table("Planning actions", note, ("Action", "Testers", "Times"), rows)


def left_out_lines(selection: Selection) -> list[str]:
    """Return what the verdict leaves out, and why."""
    lines = [
        f"- Tester {code}: {len(laps)} round(s), the last {laps[-1].label}: "
        f"fewer than {MIN_ROUNDS}."
        for code, laps in sorted(selection.short.items())
    ]
    lines += [
        f"- Tester {start.tester}, match {start.match}: {start.setup.describe()}."
        for start in selection.left_out
    ]
    return lines or ["- (nothing)"]


def warning_lines(log: Log) -> list[str]:
    """Return what to check before quoting the result."""
    setups = {(s.setup.version, s.setup.rules, s.setup.pack) for s in log.starts if s.setup.default}
    known = {start.match for start in log.starts}
    orphans = sum(lap.match not in known for lap in log.laps)
    matches = Counter(start.tester for start in log.starts)
    found = [
        (len(setups) > 1, "The counted matches were not all played on one build, rules and pack."),
        (orphans > 0, f"{orphans} round(s) have no match record; they are counted as played."),
        (log.skipped > 0, f"{log.skipped} line(s) held no record and were skipped."),
        *(
            (count > 1, f"Tester {code} has {count} matches: check the session sheet.")
            for code, count in sorted(matches.items())
        ),
    ]
    return [f"- {text}" for shown, text in found if shown] or ["- (none)"]


def heading(log: Log) -> str:
    """Return the report's first lines: what was read, when and on what, and the definition."""
    dates = sorted(start.at[:10] for start in log.starts)
    when = f", {dates[0]} to {dates[-1]} (UTC)" if dates else ""
    setups = sorted({f"tft {s.setup.version}, rules {s.setup.rules}" for s in log.starts})
    read = (
        f"Read {log.files} file(s): {len(log.starts)} match(es) and {len(log.laps)} round(s)"
        f"{when}. Played on: {'; '.join(setups) or 'unknown'}."
    )
    return f"{read}\n\n{DEFINITION}"


def report(log: Log, style: str = "text") -> str:
    """Return the whole report as ASCII text or Markdown.

    Raises:
        ValueError: If ``style`` is not a known format.
    """
    if style not in FORMATS:
        msg = f"the format must be one of {', '.join(FORMATS)}"
        raise ValueError(msg)
    render = render_markdown if style == "markdown" else render_text
    selection = select(log)
    verdict = judge(selection)
    parts = [
        heading(log),
        render(criteria_table(selection, verdict)),
        ("\n\n" if style == "markdown" else "\n").join(sureness(selection, verdict)),
        render(checks_table(selection, verdict)) if verdict.medians else "",
        render(people_table(selection)),
        render(actions_table(selection)) if selection.counted else "",
        "Left out:\n" + "\n".join(left_out_lines(selection)),
        "Warnings (read them before quoting the result):\n" + "\n".join(warning_lines(log)),
    ]
    text = "\n\n".join(part for part in parts if part)
    return text.encode("ascii", "replace").decode("ascii")


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    """Parse the command line."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("paths", nargs="+", type=Path, metavar="PATH", help="a log or a folder")
    parser.add_argument("--format", choices=FORMATS, default="text", help="output format")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """Print the playtest report; return 0, or 2 when nothing could be read."""
    args = parse_args(argv)
    try:
        print(report(read_logs(args.paths), args.format))
    except (OSError, ValueError) as error:
        print(f"playtest_report: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
