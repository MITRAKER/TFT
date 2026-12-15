# Releasing

## Versions and tags

- Versions follow [Semantic Versioning](https://semver.org): `MAJOR.MINOR.PATCH`.
- A release is a git tag `vMAJOR.MINOR.PATCH` on `main`, for example `v0.1.0`. These tags are **immutable**: a repository ruleset blocks updating or deleting them. To fix a bad release, ship the next patch version.
- A pre-release is a tag with a suffix, for example `v0.2.0-rc.1`. The package version stays `0.2.0`; the suffix only marks the candidate.
- `stable` is a **moving** tag that the Release workflow points at the newest stable release. `pip install "git+https://github.com/MITRAKER/TFT.git@stable"` always installs that release; pin `@v0.1.0` for an exact version.
- The single source of truth for the version is `project.version` in `pyproject.toml`. `tft.__version__` reads it from the installed metadata, and the Release workflow refuses a tag that does not match it.

## Cutting a release

1. Make sure `main` is green: CI, Standards, CodeQL and Security. CI includes the `web` job, the only place where the browser client is linted and tested (ESLint, the unit tests, the browser tests).
2. On a branch, set `version` in `pyproject.toml`, move the **Unreleased** entries in `CHANGELOG.md` under a new `## [X.Y.Z] - YYYY-MM-DD` heading, and open a pull request titled `release: vX.Y.Z`. If a rule, a strategy or the market pack changed, paste the new tables into `docs/BALANCE.md` (`python tools/balance_report.py --matches 60 --format markdown`).
3. Merge it. Then tag the merge commit and push the tag:

   ```bash
   git checkout main
   git pull
   git tag -a vX.Y.Z -m "Release vX.Y.Z"
   git push origin vX.Y.Z
   ```

4. Watch the **Release** workflow. It:
   - checks that the tag matches `pyproject.toml` and takes the version's section of `CHANGELOG.md` as the release notes (`tools/release_version.py --notes`). A release whose version has no section, or a section without a single entry (blank lines and bare headings do not count), stops here; so does a pre-release, which takes the section of the version it is a candidate for. A tag that names another version than `pyproject.toml` is reported as that mismatch first. A test (`test_the_changelog_has_notes_for_the_version_in_pyproject`) checks the section on every pull request, so a missing one shows up before anything is tagged;
   - runs the Python gate again: formatting, lint, `mypy`, Power of Ten, tests. It does not run the client's checks; step 1 covers them;
   - builds the sdist and the wheel, checks their metadata and writes `SHA256SUMS.txt`. The browser client ships inside the package (`web/*` in `pyproject.toml`);
   - signs a SLSA build provenance attestation for the artifacts;
   - creates the GitHub Release: the changelog's section first, then the list of merged pull requests that GitHub generates (categories in `.github/release.yml`);
   - for a stable release, moves the `stable` tag to the release commit and marks the release as *Latest*.

**Without a local git push:** open the Release workflow under Actions, press *Run workflow*,
choose `main` and type the version (for example `0.2.0`). The workflow creates the tag
itself and continues exactly as above. The version must already match `pyproject.toml`.

For a release candidate, tag `vX.Y.Z-rc.N` instead. The workflow marks it as a
pre-release and leaves `stable` where it is.

## Verifying a release

```bash
gh release download vX.Y.Z --repo MITRAKER/TFT
sha256sum --check SHA256SUMS.txt
gh attestation verify tft-X.Y.Z-py3-none-any.whl --repo MITRAKER/TFT
```

## If something goes wrong

- A failed **verify** job means the tag and `pyproject.toml` disagree, `CHANGELOG.md` has no entries for the version, or the Python gate failed. Fix `main`, bump the version, and tag again with the next number. Do not move or delete the tag.
- A failed **publish** job after the release exists: re-run the job. `gh release create` fails on an existing release, so delete the half-made release (not the tag) in the GitHub UI first.
