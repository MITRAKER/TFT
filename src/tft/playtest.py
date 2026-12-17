"""Playtest timing: how long each round takes a person playing on ``tft serve --playtest FILE``.

This module and :mod:`tft.server` are the only places that read a clock while a
match is played, and what they read never reaches the engine, a replay or a
response. A :class:`Stopwatch` lives on a match with a player seat and times
each round from the moment the server opens it to the moment the server has
answered the Fight that ends it. Every record is one JSON line appended to the
tester's own file, whose name is the tester's code (``playtest/T07.jsonl``);
the file never grows past :data:`MAX_LOG_BYTES` and no route reads it.

The module imports nothing from the engine: the server hands it plain values.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

FORMAT = 1
"""The version of the record format; the report reads only this one."""

SUFFIX = ".jsonl"
LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,15}")
"""A tester code: 1 to 16 letters, digits or hyphens, starting with a letter or a digit."""

MAX_LOG_BYTES = 1024 * 1024
"""The most a tester's file may hold: about 7,000 rounds; a session writes about 5 KB."""

MINUTE = "%Y-%m-%dT%H:%MZ"

Clock = Callable[[], float]
Wall = Callable[[], datetime]
Notify = Callable[[str], None]


def utc_now() -> datetime:
    """Return the current time in UTC: the default wall clock for the match records."""
    return datetime.now(UTC)


def ignore(message: str) -> None:
    """Drop a message for the owner: the default when nobody is listening."""
    del message


def label_of(path: Path) -> str:
    """Return the tester's code: the file's name without ``.jsonl``, in capitals.

    Raises:
        ValueError: If the file does not end in ``.jsonl`` or its name is not a tester code.
    """
    if path.suffix.lower() != SUFFIX or LABEL.fullmatch(path.stem) is None:
        msg = (
            f"the playtest file must be named after the tester's code and end in {SUFFIX}, "
            "for example playtest/T07.jsonl (1 to 16 letters, digits or hyphens)"
        )
        raise ValueError(msg)
    return path.stem.upper()


@dataclass(frozen=True)
class Setup:
    """How a timed match was set up: the build, the rules, the pack and the bots."""

    version: str
    rules: str
    pack: str | None
    bots: int
    bots_max: int

    @property
    def default(self) -> bool:
        """Return whether the match is the lobby's default: every bot, fights on the market."""
        return self.pack is not None and self.bots == self.bots_max

    def describe(self) -> str:
        """Return the setup in words for the owner's terminal."""
        arena = f"market pack {self.pack}" if self.pack is not None else "power mode"
        text = f"{self.bots} of {self.bots_max} bots, {arena}"
        return text if self.default else f"{text}: not the default lobby, the report leaves it out"


class PlaytestLog:
    """Appends the records of one tester's session to one file, from any thread."""

    def __init__(
        self,
        path: Path,
        *,
        clock: Clock = time.monotonic,
        now: Wall = utc_now,
        notify_owner: Notify = ignore,
        limit: int = MAX_LOG_BYTES,
    ) -> None:
        """Keep the settings; the file is not touched until :meth:`check` or the first record.

        Raises:
            ValueError: If the file is not named after a tester code or ``limit`` is not positive.
        """
        if limit <= 0:
            msg = "the playtest log's limit must be positive"
            raise ValueError(msg)
        self.path = path
        self.tester = label_of(path)
        self.clock = clock
        self.now = now
        self.notify_owner = notify_owner
        self.limit = limit
        self.lock = threading.Lock()
        self.problem: str | None = None
        self.full = False

    def check(self) -> int:
        """Create the folder and the file if needed; return how many bytes the file already holds.

        Raises:
            OSError: If the folder or the file cannot be created or opened for appending.
            ValueError: If the file has reached its limit.
        """
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("ab") as stream:
            size = os.fstat(stream.fileno()).st_size
        if size >= self.limit:
            msg = f"{self.path} is full ({size} bytes); give this tester a new file"
            raise ValueError(msg)
        return size

    def start(self, match: str, setup: Setup) -> Stopwatch:
        """Start timing match ``match``, whose first round has just opened, and record it."""
        opened = self.clock()
        stamp = self.now().strftime(MINUTE)
        self.write(
            {"kind": "match", "tester": self.tester, "match": match, "at": stamp, **asdict(setup)}
        )
        self.notify_owner(f"playtest {self.tester}: match {match} started, {setup.describe()}")
        return Stopwatch(self, match, opened)

    def write(self, record: Mapping[str, object]) -> None:
        """Append ``record`` as one JSON line; a failure costs that line and the owner is told.

        Once the file is full nothing more is appended to it while the server runs.
        """
        line = json.dumps({"format": FORMAT, **record}, separators=(",", ":")) + "\n"
        with self.lock:
            problem = self.full_message() if self.full else self.append(line.encode("ascii"))
            changed, self.problem = problem != self.problem, problem
        if changed:
            self.notify_owner(f"playtest: {problem or f'{self.path} is written again'}")

    def append(self, data: bytes) -> str | None:
        """Append ``data`` unless the file would pass its limit; return what went wrong, or None.

        The caller holds the lock, so the size check and the write are one step. The
        first line that would pass the limit makes the file full for the rest of the
        run: a shorter line after it is refused too, so the file ends where the
        recording stopped and never resumes after a gap.
        """
        try:
            with self.path.open("ab") as stream:
                if os.fstat(stream.fileno()).st_size + len(data) > self.limit:
                    self.full = True
                    return self.full_message()
                _ = stream.write(data)
        except OSError as error:
            return f"cannot write {self.path} ({error.strerror or error}); a line is lost"
        return None

    def full_message(self) -> str:
        """Return what the owner is told when the file is full: once, before the round it costs."""
        return f"{self.path} is full; nothing from here on is recorded in it"


@dataclass
class Stopwatch:
    """Times the rounds of one match; it lives on the match and changes only under its lock."""

    log: PlaytestLog
    match: str
    opened: float

    def lap(self, label: str, played: Sequence[str], place: int | None) -> None:
        """End round ``label`` now and record it; the next round, if any, opens now.

        ``played`` are the kinds of the planning actions the engine accepted in the
        round; ``place`` is the seat's final place when the round ended its match.
        """
        now = self.log.clock()
        seconds = round(max(now - self.opened, 0.0), 1)
        self.opened = now
        actions = dict(sorted(Counter(played).items()))
        record = {"kind": "round", "tester": self.log.tester, "match": self.match, "round": label}
        self.log.write({**record, "seconds": seconds, "actions": actions, "place": place})
        ending = f", final place {place}" if place is not None else ""
        self.log.notify_owner(
            f"playtest {self.log.tester}: round {label} took {seconds:.1f} s{ending}"
        )
