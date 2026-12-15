"""Tests for tools/release_version.py (importable through pytest's ``pythonpath``)."""

from __future__ import annotations

from pathlib import Path

import pytest

import release_version
from release_version import (
    ReleaseTag,
    changelog_section,
    parse_tag,
    read_project_version,
    release_notes,
)

ROOT = Path(__file__).resolve().parents[1]

CHANGELOG = """# Changelog

All notable changes.

## [Unreleased]

### Added

- Something new.

## [1.0.0] - 2026-01-31

The first release.

### Added

- Everything.

## [0.9.0] - 2026-01-01

### Fixed

- A bug.

[Unreleased]: https://example.com/compare/v1.0.0...HEAD
[1.0.0]: https://example.com/compare/v0.9.0...v1.0.0
[0.9.0]: https://example.com/releases/tag/v0.9.0
"""


def write_pyproject(path: Path, version: str) -> Path:
    pyproject = path / "pyproject.toml"
    pyproject.write_text(f'[project]\nname = "demo"\nversion = "{version}"\n', encoding="utf-8")
    return pyproject


def write_changelog(path: Path, text: str = CHANGELOG) -> Path:
    changelog = path / "CHANGELOG.md"
    changelog.write_text(text, encoding="utf-8")
    return changelog


def notes_argv(pyproject: Path, changelog: Path, notes: Path, tag: str) -> list[str]:
    return [
        *("--tag", tag, "--pyproject", str(pyproject)),
        *("--changelog", str(changelog), "--notes", str(notes)),
    ]


def test_parse_stable_tag() -> None:
    assert parse_tag("v1.2.3") == ReleaseTag("1.2.3", prerelease=False)


@pytest.mark.parametrize("tag", ["v1.2.3-rc.1", "v1.2.3-beta", "v0.1.0-alpha.2"])
def test_parse_prerelease_tag(tag: str) -> None:
    assert parse_tag(tag).prerelease is True


@pytest.mark.parametrize(
    "tag", ["1.2.3", "v1.2", "v1.2.3.4", "stable", "v1.2.3-", "v1.2.3 ", "V1.2.3"]
)
def test_parse_rejects_malformed_tags(tag: str) -> None:
    with pytest.raises(ValueError, match="not of the form"):
        parse_tag(tag)


def test_read_project_version(tmp_path: Path) -> None:
    assert read_project_version(write_pyproject(tmp_path, "0.4.0")) == "0.4.0"


def test_read_project_version_requires_a_string(tmp_path: Path) -> None:
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text('[project]\nname = "demo"\n', encoding="utf-8")
    with pytest.raises(TypeError, match=r"project\.version"):
        read_project_version(pyproject)


def test_main_accepts_a_matching_stable_tag(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pyproject = write_pyproject(tmp_path, "1.0.0")
    output = tmp_path / "github_output"
    argv = ["--tag", "v1.0.0", "--pyproject", str(pyproject), "--github-output", str(output)]
    assert release_version.main(argv) == 0
    expected = "version=1.0.0\nprerelease=false\n"
    assert output.read_text(encoding="utf-8") == expected
    assert capsys.readouterr().out == expected


def test_main_flags_a_prerelease(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    pyproject = write_pyproject(tmp_path, "1.0.0")
    assert release_version.main(["--tag", "v1.0.0-rc.1", "--pyproject", str(pyproject)]) == 0
    assert "prerelease=true" in capsys.readouterr().out


def test_main_rejects_a_mismatch(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    pyproject = write_pyproject(tmp_path, "1.0.0")
    assert release_version.main(["--tag", "v1.1.0", "--pyproject", str(pyproject)]) == 1
    err = capsys.readouterr().err
    assert "1.1.0" in err
    assert "1.0.0" in err


def test_main_reports_usage_errors(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    pyproject = write_pyproject(tmp_path, "1.0.0")
    assert release_version.main(["--tag", "release-1", "--pyproject", str(pyproject)]) == 2
    assert (
        release_version.main(["--tag", "v1.0.0", "--pyproject", str(tmp_path / "none.toml")]) == 2
    )
    assert "error" in capsys.readouterr().err


def test_changelog_section_runs_to_the_next_heading() -> None:
    expected = "The first release.\n\n### Added\n\n- Everything."
    assert changelog_section(CHANGELOG, "1.0.0") == expected


@pytest.mark.parametrize("name", ["", "1.0.0]", "]"])
def test_changelog_section_refuses_a_name_no_heading_could_carry(name: str) -> None:
    with pytest.raises(ValueError, match="cannot name a changelog section"):
        changelog_section(CHANGELOG, name)


def test_changelog_section_of_the_oldest_release_stops_at_the_link_definitions() -> None:
    assert changelog_section(CHANGELOG, "0.9.0") == "### Fixed\n\n- A bug."


def test_changelog_section_of_unreleased() -> None:
    assert changelog_section(CHANGELOG, "Unreleased") == "### Added\n\n- Something new."


@pytest.mark.parametrize("name", ["2.0.0", "1.0", "0.0.0", "unreleased"])
def test_changelog_section_needs_a_heading_with_exactly_that_name(name: str) -> None:
    assert changelog_section(CHANGELOG, name) is None


def test_changelog_section_may_be_empty() -> None:
    assert changelog_section("## [1.0.0]\n\n## [0.9.0]\n\n- A bug.\n", "1.0.0") == ""


def test_changelog_section_keeps_footnotes_and_link_definitions_inside_a_section() -> None:
    text = (
        "## [1.1.0] - 2027-01-01\n\n### Added\n\n- A faster shop[^1], see the [guide].\n\n"
        "[^1]: Measured on the starter pack.\n[guide]: https://example.com/guide\n\n"
        "### Fixed\n\n- A crash on reroll.\n\n## [1.0.0] - 2026-01-31\n\n- Everything.\n"
    )
    section = changelog_section(text, "1.1.0")
    assert section is not None
    assert section.startswith("### Added")
    assert "[^1]: Measured on the starter pack." in section
    assert "[guide]: https://example.com/guide" in section
    assert section.endswith("- A crash on reroll.")


def test_changelog_section_of_the_last_release_keeps_a_footnote_before_the_links() -> None:
    text = "## [0.9.0]\n\n- A bug[^1].\n\n[^1]: Rare.\n\n[0.9.0]: https://example.com\n"
    assert changelog_section(text, "0.9.0") == "- A bug[^1].\n\n[^1]: Rare."


@pytest.mark.parametrize("fence", ["```", "~~~"])
def test_changelog_section_ignores_a_heading_inside_a_code_block(fence: str) -> None:
    text = (
        f"## [1.1.0]\n\n- The changelog format:\n\n{fence}markdown\n## [X.Y.Z] - date\n{fence}\n\n"
        "- And more.\n\n## [1.0.0]\n\n- Everything.\n"
    )
    section = changelog_section(text, "1.1.0")
    assert section is not None
    assert section.endswith("- And more.")
    assert changelog_section(text, "X.Y.Z") is None


def test_release_notes_of_a_stable_release(tmp_path: Path) -> None:
    notes = release_notes(write_changelog(tmp_path), ReleaseTag("1.0.0", prerelease=False))
    assert notes == "The first release.\n\n### Added\n\n- Everything.\n"


def test_release_notes_of_a_prerelease_take_the_section_of_its_version(tmp_path: Path) -> None:
    notes = release_notes(write_changelog(tmp_path), ReleaseTag("1.0.0", prerelease=True))
    assert notes.startswith("The first release.")


@pytest.mark.parametrize("prerelease", [False, True])
def test_release_notes_refuse_a_version_without_a_section(tmp_path: Path, prerelease: bool) -> None:
    with pytest.raises(LookupError, match=r"no entries under '## \[1\.1\.0\]'"):
        release_notes(write_changelog(tmp_path), ReleaseTag("1.1.0", prerelease=prerelease))


@pytest.mark.parametrize(
    "body",
    ["", "\n\n", "### Added\n\n### Fixed\n", "#### Notes\n\n"],
    ids=["nothing", "blank lines", "bare subheadings", "a bare deeper heading"],
)
def test_release_notes_refuse_a_section_without_entries(tmp_path: Path, body: str) -> None:
    changelog = write_changelog(
        tmp_path, f"## [Unreleased]\n\n- Next.\n\n## [1.0.0] - 2026-01-31\n\n{body}"
    )
    with pytest.raises(LookupError, match="move the Unreleased entries"):
        release_notes(changelog, ReleaseTag("1.0.0", prerelease=False))


def test_main_writes_the_release_notes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    pyproject = write_pyproject(tmp_path, "1.0.0")
    notes = tmp_path / "notes.md"
    argv = notes_argv(pyproject, write_changelog(tmp_path), notes, "v1.0.0")
    assert release_version.main(argv) == 0
    assert notes.read_text(encoding="utf-8").startswith("The first release.")
    assert capsys.readouterr().out == "version=1.0.0\nprerelease=false\n"


def test_main_refuses_a_stable_release_without_notes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pyproject = write_pyproject(tmp_path, "1.1.0")
    notes = tmp_path / "notes.md"
    assert (
        release_version.main(notes_argv(pyproject, write_changelog(tmp_path), notes, "v1.1.0")) == 2
    )
    assert not notes.exists()
    assert "move the Unreleased entries" in capsys.readouterr().err


def test_main_writes_no_notes_on_a_mismatch(tmp_path: Path) -> None:
    pyproject = write_pyproject(tmp_path, "0.9.0")
    notes = tmp_path / "notes.md"
    assert (
        release_version.main(notes_argv(pyproject, write_changelog(tmp_path), notes, "v1.0.0")) == 1
    )
    assert not notes.exists()


def test_main_reports_a_mismatch_before_it_looks_for_notes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pyproject = write_pyproject(tmp_path, "1.0.0")
    notes = tmp_path / "notes.md"
    output = tmp_path / "github_output"
    argv = [
        *notes_argv(pyproject, write_changelog(tmp_path), notes, "v1.1.0"),
        *("--github-output", str(output)),
    ]
    assert release_version.main(argv) == 1
    err = capsys.readouterr().err
    assert "bump one of them" in err
    assert "Unreleased" not in err
    assert not notes.exists()
    assert not output.exists()


def test_main_leaves_no_outputs_when_the_notes_are_missing(tmp_path: Path) -> None:
    pyproject = write_pyproject(tmp_path, "1.1.0")
    output = tmp_path / "github_output"
    argv = [
        *notes_argv(pyproject, write_changelog(tmp_path), tmp_path / "notes.md", "v1.1.0"),
        *("--github-output", str(output)),
    ]
    assert release_version.main(argv) == 2
    assert not output.exists()


def test_main_leaves_no_outputs_when_the_notes_cannot_be_written(tmp_path: Path) -> None:
    pyproject = write_pyproject(tmp_path, "1.0.0")
    output = tmp_path / "github_output"
    notes = tmp_path / "missing" / "notes.md"
    argv = [
        *notes_argv(pyproject, write_changelog(tmp_path), notes, "v1.0.0"),
        *("--github-output", str(output)),
    ]
    assert release_version.main(argv) == 2
    assert not output.exists()


def test_main_reports_notes_it_cannot_write(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pyproject = write_pyproject(tmp_path, "1.0.0")
    notes = tmp_path / "missing" / "notes.md"
    assert (
        release_version.main(notes_argv(pyproject, write_changelog(tmp_path), notes, "v1.0.0")) == 2
    )
    assert "error" in capsys.readouterr().err


def test_main_reports_a_missing_changelog(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pyproject = write_pyproject(tmp_path, "1.0.0")
    argv = notes_argv(pyproject, tmp_path / "none.md", tmp_path / "notes.md", "v1.0.0")
    assert release_version.main(argv) == 2
    assert "error" in capsys.readouterr().err


def test_the_changelog_has_notes_for_the_version_in_pyproject() -> None:
    version = read_project_version(ROOT / "pyproject.toml")
    notes = release_notes(ROOT / "CHANGELOG.md", ReleaseTag(version, prerelease=False))
    assert notes.strip()
