#!/usr/bin/env python3
"""Check that a release tag matches the version in pyproject.toml, and write its notes.

The Release workflow runs this before anything is built or published. A stable
tag ``vMAJOR.MINOR.PATCH`` must equal ``v`` plus ``project.version``. A tag with a
suffix, such as ``v1.2.0-rc.1``, is a pre-release of that same version: the
suffix is dropped before the comparison and ``prerelease=true`` is reported.

With ``--notes``, the script also writes the release notes: the version's
section of ``CHANGELOG.md`` (``## [X.Y.Z] - date``), without its heading. Every
release needs that section with at least one entry, a pre-release too: it
takes the section of the version it is a candidate for.

Usage::

    python tools/release_version.py --tag v1.2.0 [--pyproject PATH] [--github-output PATH]
                                    [--notes PATH] [--changelog PATH]

The script prints ``version=`` and ``prerelease=`` lines (and appends them to the
``--github-output`` file when given) and exits with 0 on a match, 1 on a
mismatch and 2 on a malformed tag, an unreadable pyproject.toml, or a
changelog without notes for the release. A mismatch is reported before the
changelog is read, and on any failure nothing is written.
"""

from __future__ import annotations

import argparse
import re
import sys
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

TAG_PATTERN = re.compile(r"^v(?P<version>\d+\.\d+\.\d+)(?P<suffix>-[0-9A-Za-z.]+)?$")

SECTION_HEADING = re.compile(r"^## \[(?P<name>[^\]]+)\]")
"""A Keep a Changelog section heading, such as ``## [1.2.0] - 2026-01-31``."""

LINK_DEFINITION = re.compile(r"^\[(?!\^)[^\]]+\]: ")
"""A link definition, such as ``[1.2.0]: https://...``, but not a ``[^1]:`` footnote."""

FENCES = ("```", "~~~")
"""What opens and closes a fenced code block, in which a ``## [`` line is no heading."""

UNRELEASED = "Unreleased"
"""The changelog section that collects changes before they have a version."""


@dataclass(frozen=True)
class ReleaseTag:
    """The version a tag names and whether the tag marks a pre-release."""

    version: str
    prerelease: bool


def parse_tag(tag: str) -> ReleaseTag:
    """Split a tag such as ``v1.2.0`` or ``v1.2.0-rc.1`` into its parts.

    Raises:
        ValueError: If ``tag`` is not of the form ``vMAJOR.MINOR.PATCH[-label]``.
    """
    match = TAG_PATTERN.match(tag)
    if match is None:
        msg = f"tag {tag!r} is not of the form vMAJOR.MINOR.PATCH or vMAJOR.MINOR.PATCH-label"
        raise ValueError(msg)
    return ReleaseTag(match.group("version"), match.group("suffix") is not None)


def read_project_version(pyproject: Path) -> str:
    """Return ``project.version`` from ``pyproject``.

    Raises:
        TypeError: If the file has no string ``project.version``.
        OSError: If the file cannot be read.
    """
    data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    version = data.get("project", {}).get("version")
    if not isinstance(version, str):
        msg = f"{pyproject} has no string project.version"
        raise TypeError(msg)
    return version


def section_headings(lines: Sequence[str]) -> list[tuple[int, str]]:
    """Return the line number and the name of every ``## [name]`` heading outside code blocks."""
    headings: list[tuple[int, str]] = []
    fenced = False
    for number, line in enumerate(lines):
        if line.lstrip().startswith(FENCES):
            fenced = not fenced
        heading = None if fenced else SECTION_HEADING.match(line)
        if heading is not None:
            headings.append((number, heading.group("name")))
    return headings


def without_closing_definitions(lines: list[str]) -> list[str]:
    """Return ``lines`` without the link definitions and blank lines at their end."""
    end = len(lines)
    for number in range(len(lines) - 1, -1, -1):
        if lines[number].strip() and not LINK_DEFINITION.match(lines[number]):
            break
        end = number
    return lines[:end]


def changelog_section(text: str, name: str) -> str | None:
    """Return the body of the ``## [name]`` section of a changelog, or ``None`` without one.

    The body runs from the line after the heading to the next ``## [`` heading
    outside a code block, without the blank lines around it. The last section
    also leaves out the link definitions that close the file; link definitions
    and footnotes inside a section stay in it. The body may be empty.

    Raises:
        ValueError: If ``name`` is empty or holds a ``]``: no heading could carry it.
    """
    if not name or "]" in name:
        msg = f"{name!r} cannot name a changelog section"
        raise ValueError(msg)
    lines = text.splitlines()
    headings = section_headings(lines)
    for position, (start, heading) in enumerate(headings):
        if heading != name:
            continue
        if position + 1 < len(headings):
            return "\n".join(lines[start + 1 : headings[position + 1][0]]).strip()
        return "\n".join(without_closing_definitions(lines[start + 1 :])).strip()
    return None


def has_entries(section: str) -> bool:
    """Return whether ``section`` holds a line that is neither blank nor a heading."""
    return any(line.strip() and not line.lstrip().startswith("#") for line in section.splitlines())


def release_notes(changelog: Path, release: ReleaseTag) -> str:
    """Return the notes for ``release`` from ``changelog``, ending with a newline.

    The notes are the section of the release's version; a pre-release takes the
    section of the version it is a candidate for.

    Raises:
        LookupError: If the changelog has no section for the version, or the
            section holds no entry, only blank lines and headings.
        OSError: If the changelog cannot be read.
    """
    section = changelog_section(changelog.read_text(encoding="utf-8"), release.version)
    if section is None or not has_entries(section):
        msg = (
            f"{changelog} has no entries under '## [{release.version}]'; "
            f"move the {UNRELEASED} entries under that heading first"
        )
        raise LookupError(msg)
    return section + "\n"


def write_outputs(release: ReleaseTag, github_output: Path | None) -> None:
    """Print the outputs and append them to ``github_output`` when a path is given."""
    text = f"version={release.version}\nprerelease={'true' if release.prerelease else 'false'}\n"
    if github_output is not None:
        with github_output.open("a", encoding="utf-8") as handle:
            handle.write(text)
    print(text, end="")


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    """Parse the command line."""
    parser = argparse.ArgumentParser(
        prog="release_version",
        description="Check that a release tag matches the version in pyproject.toml.",
    )
    parser.add_argument("--tag", required=True, help="the git tag being released, e.g. v1.2.0")
    parser.add_argument(
        "--pyproject",
        type=Path,
        default=Path("pyproject.toml"),
        help="path to pyproject.toml (default: ./pyproject.toml)",
    )
    parser.add_argument(
        "--github-output",
        type=Path,
        default=None,
        help="file to append version= and prerelease= lines to (use $GITHUB_OUTPUT)",
    )
    parser.add_argument(
        "--notes",
        type=Path,
        default=None,
        help="file to write the release notes to: the version's section of the changelog",
    )
    parser.add_argument(
        "--changelog",
        type=Path,
        default=Path("CHANGELOG.md"),
        help="path to the changelog the notes come from (default: ./CHANGELOG.md)",
    )
    return parser.parse_args(argv)


def compare(tag: str, release: ReleaseTag, version: str) -> int:
    """Return 0 when ``release`` names ``version``; report the mismatch and return 1 otherwise."""
    if version == release.version:
        return 0
    print(
        f"release_version: tag {tag} names version {release.version} "
        f"but pyproject.toml says {version}; bump one of them",
        file=sys.stderr,
    )
    return 1


def publish(args: argparse.Namespace, release: ReleaseTag) -> int:
    """Write the notes when asked for, then the outputs; return the exit status.

    The outputs come last, so a run that fails on the notes leaves no version
    behind for the steps after it.
    """
    try:
        notes = None if args.notes is None else release_notes(args.changelog, release)
    except (ValueError, OSError, LookupError) as error:
        return fail(error)
    status = 0 if notes is None else write_notes(args.notes, notes)
    if status == 0:
        write_outputs(release, args.github_output)
    return status


def main(argv: Sequence[str] | None = None) -> int:
    """Run the check and return the exit status."""
    args = parse_args(argv)
    try:
        release = parse_tag(args.tag)
        version = read_project_version(args.pyproject)
    except (TypeError, ValueError, OSError) as error:
        return fail(error)
    status = compare(args.tag, release, version)
    return status if status != 0 else publish(args, release)


def fail(error: Exception) -> int:
    """Report an error that stops the release and return its exit status, 2."""
    print(f"release_version: error: {error}", file=sys.stderr)
    return 2


def write_notes(path: Path, notes: str) -> int:
    """Write ``notes`` to ``path``; return 0, or 2 when the file cannot be written."""
    try:
        _ = path.write_text(notes, encoding="utf-8")
    except OSError as error:
        return fail(error)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
