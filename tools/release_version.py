#!/usr/bin/env python3
"""Check that a release tag matches the version in pyproject.toml, and write its notes.

The Release workflow runs this before anything is built or published. A stable
tag ``vMAJOR.MINOR.PATCH`` must equal ``v`` plus ``project.version``. A tag with a
suffix, such as ``v1.2.0-rc.1``, is a pre-release of that same version: the
suffix is dropped before the comparison and ``prerelease=true`` is reported.

With ``--notes``, the script also writes the release notes: the version's
section of ``CHANGELOG.md`` (``## [X.Y.Z] - date``), without its heading. A
stable release must have that section. A pre-release uses it when it exists
and the ``## [Unreleased]`` section otherwise.

Usage::

    python tools/release_version.py --tag v1.2.0 [--pyproject PATH] [--github-output PATH]
                                    [--notes PATH] [--changelog PATH]

The script prints ``version=`` and ``prerelease=`` lines (and appends them to the
``--github-output`` file when given) and exits with 0 on a match, 1 on a
mismatch and 2 on a malformed tag, an unreadable pyproject.toml, or a
changelog without notes for the release.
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

LINK_DEFINITION = re.compile(r"^\[[^\]]+\]: ")
"""A link definition, such as ``[1.2.0]: https://...``; they close the file."""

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


def changelog_section(text: str, name: str) -> str | None:
    """Return the body of the ``## [name]`` section of a changelog, or ``None`` without one.

    The body runs from the line after the heading to the next ``## [`` heading,
    or to the link definitions that close the file, without the blank lines
    around it. It may be empty.

    Raises:
        ValueError: If ``name`` is empty or holds a ``]``: no heading could carry it.
    """
    if not name or "]" in name:
        msg = f"{name!r} cannot name a changelog section"
        raise ValueError(msg)
    body: list[str] | None = None
    for line in text.splitlines():
        heading = SECTION_HEADING.match(line)
        if body is not None and (heading is not None or LINK_DEFINITION.match(line)):
            break
        if body is not None:
            body.append(line)
        elif heading is not None and heading.group("name") == name:
            body = []
    return None if body is None else "\n".join(body).strip()


def release_notes(changelog: Path, release: ReleaseTag) -> str:
    """Return the notes for ``release`` from ``changelog``, ending with a newline.

    A stable release needs a section of its own. A pre-release uses its
    version's section when that has entries and the ``Unreleased`` one otherwise.

    Raises:
        LookupError: If no section fits or it has no entries.
        OSError: If the changelog cannot be read.
    """
    text = changelog.read_text(encoding="utf-8")
    names = (release.version, UNRELEASED) if release.prerelease else (release.version,)
    for name in names:
        section = changelog_section(text, name)
        if section:
            return section + "\n"
    msg = (
        f"{changelog} has no entries under '## [{release.version}]'; "
        f"move the {UNRELEASED} entries under that heading first"
    )
    raise LookupError(msg)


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


def compare(tag: str, release: ReleaseTag, version: str, github_output: Path | None) -> int:
    """Report a mismatch (status 1) or write the outputs (status 0)."""
    if version != release.version:
        print(
            f"release_version: tag {tag} names version {release.version} "
            f"but pyproject.toml says {version}; bump one of them",
            file=sys.stderr,
        )
        return 1
    write_outputs(release, github_output)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Run the check and return the exit status."""
    args = parse_args(argv)
    try:
        release = parse_tag(args.tag)
        version = read_project_version(args.pyproject)
        notes = None if args.notes is None else release_notes(args.changelog, release)
    except (TypeError, ValueError, OSError, LookupError) as error:
        return fail(error)
    status = compare(args.tag, release, version, args.github_output)
    return write_notes(args.notes, notes) if status == 0 and notes is not None else status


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
