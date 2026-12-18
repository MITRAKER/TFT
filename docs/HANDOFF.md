# Handoff

Where the project stands and how its characters are built. This is for the
colleagues and the coding agent who take over the next piece of work: making
the champions more beautiful. It covers what the game is, what has shipped, the
rules of the repository, how the figures and portraits are made and drawn, the
limits the tests hold them to, and what is still open. It was written on
2026-12-17, when `main` was at `f68bb51` and v0.5.2 was the latest release, and
updated for v0.5.3 on 2026-12-18.

## 1. The task

Make the champions look better: more appealing, more distinct and more
polished. That covers their 3D figures in the browser and, where it helps, their
flat portraits. The game's rules, the engine and the API do not change.

The work is done when:

- every champion still has a figure and a portrait, and every check in
  section 7 passes;
- the figures still appear quickly. The page draws the standing pose of every
  figure right after it opens, and the browser tests wait at most 60 seconds for
  them, on software WebGL in CI;
- every piece of art is original (section 3);
- the change reaches `main` through a pull request the owner has approved
  (section 3).

## 2. The project

**Team Fight Tacticks** (Python package `tft`) is an original auto-battler
with a trading theme. Champions are trading archetypes: Hodl Hamster, Vol
Vampire, Black Swan. Their origins are asset classes, and their classes are
trading styles. Fights are decided by real historical market data, shipped as
"market packs". [PRD.md](PRD.md) is the product requirements document.

- **Engine:** Python 3.11 or newer, standard library only. It is deterministic
  and seeded, and it never reads a clock.
- **Server:** `tft serve` runs a standard-library HTTP server with a JSON API.
  It also serves the browser client at `http://127.0.0.1:8000/`; add `--open`
  to open a browser.
- **Browser client:** `src/tft/web/`. It uses plain ES modules, with no build
  step and no dependency at run time. A small WebGL renderer written for this
  project draws the 3D figures; there is no three.js. Keep the client free of
  dependencies.
- **Terminal client:** `tft play`. The CLI also has `tft sim`, `tft replay` and
  `tft rules`.

The other documents in this folder:

| Document | What it covers |
| --- | --- |
| [BALANCE.md](BALANCE.md) | How balance is measured, and where it stands |
| [PLAYTEST.md](PLAYTEST.md) | The playtest protocol for milestone M3 |
| [RELEASING.md](RELEASING.md) | How a release is cut |
| [STANDARDS.md](STANDARDS.md) | The code standards for Python and for the browser client |
| [REPOSITORY_SETTINGS.md](REPOSITORY_SETTINGS.md) | The GitHub-side settings |

## 3. Rules of the repository

**Approvals.**
- Nothing is merged and no tag is created without the owner's approval for
  that specific pull request or tag. Tags cannot be undone.
- Nobody pushes to `main`. A ruleset requires a pull request whose branch is
  up to date with `main`. The required checks are `CI passed`,
  `Standards passed`, `Analyze (python)`, `Analyze (actions)` and
  `Analyze (javascript-typescript)`.
- Pull requests are merged with a merge commit, and the merged branch is
  deleted automatically.

**Originality.**
- [PRD.md](PRD.md) section 3 makes it a principle: "every name, character,
  ability, icon and piece of art is ours".
- Section 12 lists Teamfight Tactics as Riot Games' property: nothing of it is
  copied.
- New art must be original. Do not copy or imitate the characters, art or look
  of Teamfight Tactics or of any other game or franchise.
- Do not add downloaded models, textures or asset packs unless the owner agrees
  and the license allows it.
- The characters are puns on market terms; keep new work in that spirit.

**Changelog and labels.**
- Every user-visible change adds a line under `## [Unreleased]` in
  `CHANGELOG.md`, in the Keep a Changelog format.
- Release notes are grouped by the pull request's label: `feature`, `fix`,
  `documentation`, `dependencies` and so on. Only release pull requests are
  labelled `skip-changelog`.

**Releases.** The owner decides when to release, and the steps are in
[RELEASING.md](RELEASING.md). Each release goes on a branch `release/vX.Y.Z`,
with:
- the version bumped in `pyproject.toml`;
- the Unreleased entries in `CHANGELOG.md` moved under the new, dated version;
- a pull request titled `release: vX.Y.Z`.

After the merge, wait for `main`'s own checks on the merge commit. Then run
`gh workflow run release.yml --ref main -f version=X.Y.Z`. The workflow creates
the tag, publishes the release with checksums and build attestations, and moves
the `stable` tag.

**The playtest freeze. Read this before changing anything visible.** The
playtest for milestone M3 has not started yet (section 9).
[PLAYTEST.md](PLAYTEST.md) requires every session to run one frozen release. So
visual changes must ship in a release before the first session, or wait until
the last session is over. Ask the owner which.

**Privacy.** No personal data (names, email addresses, IP addresses) goes into
commits, code, logs or requests to outside services.

**Commits.** Conventional Commits (`feat:`, `fix:`, `test:`, `docs:`, `build:`,
`ci:`), with a body that says why.

## 4. Where things stand

| Release | Date | What it delivered |
| --- | --- | --- |
| v0.1.0 | 2026-11-02 | M0: the repository pipeline, the PRD, a mock of the game environment |
| v0.2.0 | 2026-11-02 | M1: the playable command-line version |
| v0.3.0 | 2026-11-02 | M2: combat decided by real market history |
| v0.4.0 | 2026-12-15 | M3: the game in a browser (board, lobby, spectating, round summaries, 3D figures) |
| v0.5.0 | 2026-12-16 | The playtest kit for M3: server-side round timing, the report tool, the protocol |
| v0.5.1 | 2026-12-16 | The server never prints a client's IP address when a connection breaks |
| v0.5.2 | 2026-12-17 | A full playtest log stays full; the report survives a damaged log |
| v0.5.3 | 2026-12-18 | The game is called Team Fight Tacticks; the server no longer loses an answer it gives before a request's body arrives; this handoff. **The latest release, and `stable`.** |

M3's exit criterion is a median round under 60 seconds. It is **not met yet**,
because the playtest has not been run. On 2026-12-15 the owner decided that a
round is the whole round as the player lives it, not the planning phase alone.

The merged pull requests, oldest first:

| Pull request | What it did |
| --- | --- |
| #1 | Professional repository setup, the PRD, the game environment mock |
| #3 | A Windows bootstrap script for the repository settings |
| #4 | M1, the playable command-line version |
| #5 | M2, combat decided by real market history |
| #7, #8, #18 | Dependency updates |
| #9 | M3, the game in a browser |
| #17 | Release v0.4.0 |
| #19 | The repository settings tool names the settings GitHub leaves off |
| #20 | Four edge cases in the release notes taken from the changelog |
| #21 | The browser tests start each match once the figures are drawn, which fixed a flaky arrival-animation test |
| #22 | The playtest kit: `tft serve --playtest FILE`, `tools/playtest_report.py`, [PLAYTEST.md](PLAYTEST.md) |
| #23 | Release v0.5.0 |
| #24 | `GameServer.handle_error` never prints the client's address |
| #25 | Release v0.5.1 |
| #26 | The playtest log's edge cases, with tests for the size limit, the lock order and the clock order |
| #27 | Release v0.5.2 |
| #28 | This handoff |
| #29 | The lingering close: the server no longer loses an answer it gives before a request's body arrives, which also fixed the flaky HTTP tests on Windows |
| #30 | The game is renamed Team Fight Tacticks |
| #32 | The dependency audit leaves the package itself out: the name `tft` on PyPI belongs to an unrelated project, whose releases pip-audit looked up instead of ours |
| #31 | Release v0.5.3 |

The checks behind every pull request:

| Workflow | What it runs |
| --- | --- |
| CI | Python 3.11 to 3.14 on Linux and 3.13 on Windows, with 95 % branch coverage required; the client's lint, unit tests and browser tests |
| Standards | ruff, `mypy --strict`, and a NASA/JPL "Power of Ten" checker |
| CodeQL | Security analysis of the Python, the JavaScript and the workflows |
| Security | pip-audit and dependency review |
| Scorecard | OpenSSF supply-chain checks |

Dependabot opens grouped dependency updates every week. Every GitHub Action is
pinned to a commit SHA, and releases carry SLSA provenance attestations.

## 5. How the characters work

There are two layers, both in `src/tft/web/`.

### 5.1 Art direction

[PRD.md](PRD.md) section 8 sets it. The art is stylised and readable at board
scale. Each origin has its own palette:

| Origin | Colour | CSS variable |
| --- | --- | --- |
| Equities | blue `#4a8cf7` | `--equities` |
| Tech | violet `#a070ff` | `--tech` |
| Crypto | orange `#ff9a3d` | `--crypto` |
| Commodities | bronze `#c98a5a` | `--commodities` |
| Bonds | green `#36c98f` | `--bonds` |
| Forex | teal `#2ec7c9` | `--forex` |

Each class has a silhouette rule: for example, Scalpers are small and quick,
and Whales large and slow.

How the colours are used today:
- The CSS variables are at the top of `style.css`.
- Every unit token carries `data-origin` and `data-cost`. The origin colour
  fills the disc behind a portrait. The cost colour rings it, from grey for
  1-cost to gold for 5-cost (`--cost1` to `--cost5`).
- The 3D figures pick their own colours, part by part, in `models.js`. Only
  some of them echo their origin's palette, as an accent.

### 5.2 Flat portraits: `art.js`

- Every picture is hand-written vector data on a 48 by 48 grid, drawn as SVG.
  A shape is a string: `"<kind>[.<tone>] <numbers>"`.
- The shape kinds are circle, ellipse, rectangle, line, polygon and path.
- Tones map to CSS colours: ink, accent, hole and several strokes.
- The tables in the file:
  - `CHAMPIONS`: one portrait per champion;
  - `TRAITS`: 14 trait glyphs;
  - `COMPONENTS`: item glyphs;
  - `ICONS`.
- A portrait shows wherever a figure cannot: in a browser without WebGL, and
  until the figures are ready. `likeness(name)` in `dom.js` returns the figure
  when it is ready and the portrait in its disc otherwise.

### 5.3 3D figures: `models.js`, `studio.js`, `figures.js`

**`models.js`** holds the figures:
- `MODELS`: one figure per champion.
- `PROPS`: the things around the arena (Bull Statue, Bear Statue, Bell, Coin,
  Pylon).

A figure is a list of solid parts, each written as a string:

```
"<kind> x y z | sx sy sz | #colour [| rx ry rz]"
```

Each part gives where its centre is, its half-sizes, its colour and,
optionally, its turn in degrees about x, then y, then z. The kinds:

| Letter | Part |
| --- | --- |
| `s` | ball (an ellipsoid) |
| `c` | cylinder, along y |
| `k` | cone, tip up |
| `b` | box |
| `t` | ring, lying flat |
| `e` | eye: a white ball, an iris in the part's colour, a pupil and a point of light; a lid in the frame where the figure blinks |

The rest of the notation:
- A **capital letter** adds the part's mirror image across x = 0. It is used
  for ears, eyes, arms and legs.
- A colour followed by `!` shines by itself and is not shaded.
- A kind followed by a motion makes the part a limb that moves by itself. The
  motions are `:arm`, `:leg`, `:ear`, `:wing`, `:wag`, `:bob` and `:tip`.
- A kind followed by `+` moves with the limb before it, as a hand follows its
  arm.
- A figure stands on the ground at y = 0, faces +z and is about two units
  tall.
- Shared colours are named at the top of the file: `SKIN`, `INK`, `WHITE`,
  `GOLD`, `BRONZE`, `STEEL` and others.

The figures are simple today: each champion has 10 to 15 parts, and the tests
allow up to 40.

**`studio.js`** is the renderer: a small WebGL engine written for this project.
- Each frame is 192 by 256 pixels, drawn in three passes:
  1. a soft shadow on the ground;
  2. every part drawn a little larger, inside out and in a dark shade of its
     own colour, which leaves an outline;
  3. every part lit like a vinyl toy: two soft bands of light, cool shadows, a
     rim of light and a darker foot.
- A clip is a short motion, made of frames:

  | Clip | Frames | Motion |
  | --- | --- | --- |
  | `idle` | 8 | breathes, sways and blinks once (frame 5) |
  | `back` | 8 | runs away from the camera |
  | `charge` | 8 | runs towards the camera |
  | `spin` | 12 | jumps and spins |

  The props have one still picture, or a slow turn of 12 frames.
- The frames of a clip are drawn side by side into one strip, and `style.css`
  plays the strip back.
- Without WebGL the renderer returns `null`, and the client keeps the flat
  portraits.

**`figures.js`** draws everything once into sprite sheets, in two passes:
1. Right after the page is up, the standing clip of every figure.
2. Then, in the background and one figure at a time, the arena's props and
   the fight clips.

When the first pass is done, `app.js` adds the class `has-figures` to `<body>`
and draws the screen again.

The figures appear on the board and bench tokens, on the shop cards, in the
fight scene (`scene.js`, `battle.js`) and around the arena (`arena.js`). Under
`prefers-reduced-motion`, `style.css` stops the motion.

### 5.4 The roster: 25 champions, 6 origins, 8 classes

| Champion | Cost | Origin | Class |
| --- | --- | --- | --- |
| Pip Squeak | 1 | Forex | Scalper |
| Index Drone | 1 | Equities | Quant |
| Hodl Hamster | 1 | Crypto | Contrarian |
| Barrel Bo | 1 | Commodities | Swing |
| Coupon Clerk | 1 | Bonds | Hedger |
| Candle Reader | 1 | Tech | Momentum |
| Gap Gazelle | 2 | Equities | Momentum |
| Mean Reverend | 2 | Equities | Contrarian |
| Spread Spider | 2 | Forex | Arbitrageur |
| Gold Bug | 2 | Commodities | Hedger |
| Stable Coin | 2 | Crypto | Hedger |
| Yield Yeti | 2 | Bonds | Swing |
| Breakout Bull | 3 | Equities | Momentum |
| Bear Baron | 3 | Equities | Contrarian |
| Vol Vampire | 3 | Tech | Quant |
| Carry Caravan | 3 | Forex | Swing |
| Miner Mole | 3 | Crypto | Scalper |
| Crude Colossus | 3 | Commodities | Momentum |
| Market Maker | 4 | Equities | Arbitrageur |
| Fed Whisperer | 4 | Bonds | Quant |
| Flash Crash | 4 | Tech | Scalper |
| Whale Watcher | 4 | Crypto | Whale |
| Black Swan | 5 | Equities | Contrarian |
| Central Banker | 5 | Bonds | Whale |
| Algo Overlord | 5 | Tech | Quant |

The engine's source of truth is `src/tft/roster.py`, and [PRD.md](PRD.md)
section 8 lists each champion's ability. Names must match exactly across
`roster.py`, `art.js` and `models.js`. Do not rename a champion: the names are
stored in replays, playtest logs and market packs.

### 5.5 The limits the tests hold the figures to

The checks are in `tests/web/models.test.js` and `tests/web/studio.test.js`,
and in `tests/test_server.py` for coverage.

**Coverage**
- Every champion has both a figure and a portrait. The two tables have the
  same names.
- `art.js` also covers every trait and item component.

**Parts and size**
- A figure has 6 to 40 parts. The test calls more than 40 "slow to draw". The
  cap may be raised, but measure the drawing time first and say why in the
  pull request.
- Every half-size is above 0 and at most 1. Every colour channel is between 0
  and 1.
- Nothing sinks below y = −0.75.
- The top of a figure is between 1.1 and 2.45, and its half-width is under
  1.3.

**Eyes**
- They are open in every frame but the blink, where a lid takes their place.
- The iris is not dark, and a pupil shows in it.
- The two eyes look towards each other, with their points of light on the same
  side.

**Limbs**
- Every limb names a motion the studio knows, and turns about the end it hangs
  or stands on.
- Every champion has something that moves, except Index Drone.

**Clips**
- Every clip loops back to where it started, and moves a little from one frame
  to the next.
- No clip sinks a figure into the ground, or flattens or stretches it too far.

**Props**
- There are exactly the five named props. Each has at least 6 parts, and none
  moves.

Do not loosen or delete a check just to make new art pass. If a limit has to
change, change it on purpose and say why in the pull request.

The client's code also has its own standards ([STANDARDS.md](STANDARDS.md),
"The browser client"):
- ESLint complexity of 12 or less, blocks nested at most 3 deep, and functions
  of at most 70 lines.
- No `eval` and no `innerHTML`.
- The server's content security policy allows scripts and styles only from the
  server itself.

## 6. Directions worth trying

These are suggestions, not requirements.

- **Follow the art direction more closely.** Carry each origin's palette into
  the figure itself, not only the disc behind it. Give each class the
  silhouette cue the PRD asks for, so that traits read at a glance on a
  crowded board.
- **Show the cost tier.** Keep 1-cost figures simple. Give 4- and 5-cost
  figures more detail, trims, glowing (`!`) accents and a stronger silhouette.
  There is room: today's figures use 10 to 15 of their 40 parts.
- **Better light and materials in `studio.js`.** For example:
  - specular highlights that differ from part to part;
  - a soft darkening where parts meet;
  - a warmer bounce light;
  - an outline whose thickness follows the size of the part.

  Keep the three passes, and keep the renderer free of dependencies.
- **Faces with more expression.** Eyes are already their own kind of part.
  Brows, mouths and cheeks can add personality, within the eye tests above.
- **Portraits that match.** Update `art.js` so each portrait matches its new
  figure. Players without WebGL see only the portraits.
- **Measure the cost.** More parts, larger frames or more frames all slow the
  first drawing pass. Time how long `has-figures` takes to appear, before and
  after the change. Measure it also with software WebGL: Chromium's
  SwiftShader is what CI's headless browser uses.

Small pull requests are easier to review: one for the renderer, then the
figures, one origin or one cost tier at a time. Each pull request should show
screenshots from before and after.

## 7. How to run and check

```bash
git clone https://github.com/MITRAKER/TFT.git && cd TFT
python -m venv .venv
# Windows: .venv\Scripts\activate      macOS/Linux: source .venv/bin/activate
python -m pip install -e . -r requirements-dev.txt
pre-commit install
tft serve --open                  # play in the browser at http://127.0.0.1:8000/
```

The Python gate, the same as CI's:

```bash
ruff format --check .
ruff check .
mypy
python tools/jpl_check.py --root .
python -m pytest                  # 95 % branch coverage required
```

The client's checks, which need Node 22 or newer:

```bash
npm ci
npm run lint                      # ESLint
npm test                          # unit tests on Node's test runner: tests/web/*.test.js
npx playwright install chromium   # once
npm run test:e2e                  # Playwright; starts `python -m tft serve` on port 8765 itself
```

Run the browser tests with the virtual environment active, because Playwright
starts the Python server itself. The tests use `tests/web/e2e/short-rules.toml`,
one worker and reduced motion, and CI retries a failed test once.

### On Windows

- Windows PowerShell 5.1 splits arguments to native programs at embedded double
  quotes:
  - Write commit messages and pull request bodies to a file, and pass the file
    with `git commit -F <file>` or `gh pr create --body-file <file>`.
  - Run `gh --jq` expressions that contain quotes from Git Bash.
- The repository uses LF line endings only (`.gitattributes`). Python's
  `Path.write_text` writes CRLF on Windows, so a script that edits files should
  use `write_bytes` or `newline="\n"`.
- After a version bump, run `pip install -e . --no-deps` again, or
  `tests/test_version.py` fails.

## 8. Key files

| Path | What it is |
| --- | --- |
| `src/tft/web/models.js` | The 3D figures (`MODELS`) and the arena's props (`PROPS`) |
| `src/tft/web/studio.js` | The WebGL renderer: meshes, light, outline, clips |
| `src/tft/web/figures.js` | Draws the figures into sprite sheets, in two passes |
| `src/tft/web/art.js` | Flat SVG portraits, trait and item glyphs, icons |
| `src/tft/web/dom.js` | `likeness()`: the figure, or the portrait in its disc |
| `src/tft/web/style.css` | Origin and cost colours, layout, sprite playback, animation, reduced motion |
| `src/tft/web/scene.js`, `battle.js` | The fight scene and its script |
| `src/tft/web/arena.js` | The skyline, beams, platform and props around the boards |
| `src/tft/web/app.js` | The client: screens, state, `has-figures` |
| `src/tft/roster.py` | Champions and traits: the engine's source of truth |
| `tests/web/models.test.js`, `studio.test.js`, `figures.test.js`, `art.test.js` | The client's unit tests for the art |
| `tests/web/e2e/` | The Playwright browser tests |
| `tests/test_server.py` | Includes the checks that the art and the figures cover the roster |

## 9. Open items

**The M3 playtest.** It is the owner's task and has not started. The steps
are in [PLAYTEST.md](PLAYTEST.md):
- a pilot session first;
- 12 to 13 adult testers, so that 10 count;
- every session installs
  `git+https://github.com/MITRAKER/TFT.git@v0.5.3`, the first release named
  Team Fight Tacticks, or a later release if visual changes ship first (see
  "The playtest freeze" in section 3).

**Flaky HTTP tests on Windows: fixed in v0.5.3.** Some of the server's HTTP
tests failed now and then on Windows.
- **The cause.** The server answers some requests from their headers alone.
  Python's HTTP clients send the body in a write of its own. When the body
  reached a connection the server had already closed, the client's system got a
  reset, and on Windows a reset throws away the answer the client has not read.
- **The fix.** The server now ends every connection with a lingering close
  (`linger` in `server.py`).
- **The test.**
  `test_an_answer_given_before_the_body_arrives_still_reaches_the_client`
  reproduced the old failure every time.

**Smaller items, deferred.**
- The date rule for the consent forms in [PLAYTEST.md](PLAYTEST.md) section 5
  does not say how to re-plan if the study runs more than 30 days late.
- A hand-edited log value such as 59.999 seconds prints as 60.00 next to
  "MET" in the report.
- The LAN setup listens on `0.0.0.0` instead of a single address.
