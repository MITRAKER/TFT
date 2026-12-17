# Playtest

The protocol for the playtest that closes milestone M3. It fixes the measures
before the first session, says what is recorded, and takes the study from
recruiting to the verdict. `tft serve --playtest` records the rounds and
`tools/playtest_report.py` reads them and gives the verdict.

## 1. What this decides

[PRD.md](PRD.md) section 11 closes milestone M3 with two exit criteria:

1. a playtest with ten external players;
2. a median round under 60 seconds.

This file fixes how both are measured before any data exists. Commit it
before session 1. If a rule here changes after any data has been seen, report
the number under the old rule and the number under the new one.

Section 2 records the owner's decision of 2026-12-15: a round is the whole
cycle the player goes through, not planning alone.

## 2. Definitions and edge cases

These definitions are committed before session 1; if a rule changes after any
data is seen, the old and the new numbers are both reported.

- **Timed match.** A match with the player seat `you`, created on a server started with `tft serve --playtest FILE`. Never timed: bots-only matches (Watch bots play, `/step`, auto-play) and `tft play`.
- **Round.** One Fight that the server accepts in a timed match, that is, a `POST /api/matches/{id}/ready` for which `Match.ready()` runs.
  - Its label is the round fought (`RoundId.label`, for example `2-4`).
  - Every round type (PvE, PvP, carousel, augment) ends only with Fight.
- **Round time.** Seconds on the server's monotonic clock from the moment the server opened the round to the moment it has fought it and opened the next one. Rounded to 0.1 s.
  - The clock is read once in `Lobby.create`, right after `game.start_round()`, for round 1.
  - It is read once at the end of every `Match.ready()`. That reading ends this round and starts the next.
  - A round holds, in the player's order: the previous fight's scene (7.6 to 11.1 s unless skipped or reduced motion), its result dialog with lessons, an augment pick on 2-1, 3-2 and 4-2, planning, and Fight. It also holds network transit and the server's own compute (25 ms or less).
  - Every second from match creation to the last accepted Fight falls in exactly one round. The last fight's scene, its result and the final placements fall in none.
- **Owner's decision, 2026-12-15.** The median round of PRD section 11 is the whole cycle, and this kit measures it. That is the round as the player lives it, and the least flattering reading. Planning time alone is not measured; measuring it would need client code, which is out of scope.
- **Tester.** The code in the playtest file's name (`playtest/T07.jsonl` gives `T07`).
  - The owner gives each code to one person from outside the project and never reuses it.
  - One server process and one file per session.
- **Default lobby.** A timed match with every bot the server seats (`bots == bots_max`, 7 under the built-in rules) and market on (`pack` not null). A playtest server always runs the built-in rules and the starter pack: `--playtest` refuses `--rules` and `--pack`.
- **Counted tester.** A tester with at least 10 rounds (1-1 to 2-7) in default-lobby matches. Under the built-in rules no seat is knocked out before round 15, even one that fields nothing, so fewer than 10 rounds means the tester stopped.
- **Ten external players.** Met when at least 10 testers count. "External" and "different people" are recruiting rules the data cannot check; the owner attests them in Results.
- **Median round.** For each counted tester, the median of all their round times across all their default-lobby matches. The result is the median of those medians, and it is met when it is under 60.0 s (strictly below).
- **How sure.** The sign-test interval: from the k-th smallest to the k-th largest tester median, with the largest k that keeps coverage at 95 % or more. Coverage(k) = 1 - 2 * sum over i < k of C(n,i) / 2^n.

  | Counted testers | Interval | Coverage |
  | --- | --- | --- |
  | fewer than 6 | none | |
  | 6, 7, 8 | smallest to largest | 96.9 / 98.4 / 99.2 % |
  | 9 | 2nd to 8th | 96.1 % |
  | 10 | 2nd to 9th | 97.9 % |
  | 11 | 2nd to 10th | 98.8 % |
  | 12 | 3rd to 10th | 96.1 % |
  | 13 | 3rd to 11th | 97.8 % |

  The interval covers chance in who came, not bias in how they were recruited.
- **Verdict words for the median.**
  - `MET, clearly`: the whole interval is under 60 s.
  - `MET, narrowly`: the result is under 60 s but the interval reaches 60 s.
  - `NOT MET, narrowly`: the result is 60 s or more but the interval goes below 60 s.
  - `NOT MET, clearly`: the whole interval is 60 s or more.
  - Plain `MET` or `NOT MET` with 1 to 5 counted testers; `NOT MET` with none.
- **Checks.** They never decide the verdict:
  - the pooled median of every counted round;
  - the median of the testers' own medians including the testers who stopped before 10 rounds.

  Each check is flagged `DIFFERENT` when it falls on the other side of 60 s.

### Edge cases

| Case | Rule |
| --- | --- |
| First round | Counted. It includes the first look at the board; the lobby and How to play come before Play. The report shows it per tester. |
| Last round | Counted, ending at its Fight. Its record carries the final place. Rounds the bots play after the seat is out (`game.run()`) are not timed. |
| Abandoned match (tab closed, left in the lobby, server stopped, match deleted or evicted) | Finished rounds count. The open round has no end and is never written. The report shows "left after X". At the time box the owner lets the round in progress finish. |
| Walked away or long pause | Counted in full; no exclusion. The median absorbs it; the report counts rounds over 5 min and the session sheet says why. |
| Reduced motion, or skipped scene | Counted as played. The session sheet records "scene: played / skipped / not shown", and Results say how many testers saw no scene. |
| Refused Fight (409) | Not a round. |
| Two tabs, or a second Fight | Ends the next round, as in the game (a round of about 0 s). |
| Server restart | The tester starts a new match on the same file; both matches count; the report warns "has 2 matches". |
| Lobby options changed | The terminal says "not the default lobby, the report leaves it out". The owner asks the tester to press Play again with the defaults. |

## 3. What is recorded and what is not

A server started with `tft serve --playtest FILE` appends one line to FILE for
every timed match and one for every round:

- **A match line**, written when the match is created: the tester's code, the
  match id, the minute the match was created (UTC), the package version, the
  rules digest, the market pack (null in power mode), the number of bots in
  the match and the most bots the server seats.
- **A round line**, written when the server accepts a Fight: the tester's
  code, the match id, the round's label (for example `2-4`), its time in
  seconds to a tenth, how many of each planning action the engine accepted in
  the round (`{}` when none), and the seat's final place on the round that
  ended the match for the seat (null on every other round).

```text
{"format":1,"kind":"match","tester":"T07","match":"Qh3x7_pZr2aB","at":"2027-01-12T14:03Z","version":"0.5.0","rules":"5c550ffc30673da2","pack":"starter","bots":7,"bots_max":7}
{"format":1,"kind":"round","tester":"T07","match":"Qh3x7_pZr2aB","round":"1-1","seconds":41.5,"actions":{"buy":2,"field":1},"place":null}
```

The file is JSON Lines, format 1: one compact ASCII object per line, keys in
the order shown, LF line endings, appended to and never rewritten. It never
grows past 1 MiB, about 7,000 rounds; a session writes about 5 KB. When the
file is full, or a line cannot be written, the terminal says so (section 14).

Every value comes from the server: the code from the owner's command line, the
match id from the server's random generator, the label and the place from the
engine, the seconds from the server's clock, and the action kinds from the
actions the engine accepted. Nothing the browser sends is written. The file
holds no IP address, user agent, name or free text, and no time finer than the
minute. `--verbose`, which would log every request with the tester's IP
address, is refused together with `--playtest`.

The files live in the `playtest` folder of the clone, which git ignores. They
hold data about people from outside the project: never commit them, upload
them or attach them to an issue. No route of the server reads them; only
`tools/playtest_report.py` does, on the owner's machine.

## 4. Before the study

The commands in this file are for PowerShell 5.1, the shell Windows opens by
default, unless a block says Git Bash. PowerShell does not expand cmd.exe
variables such as `%USERPROFILE%`; it needs `$env:USERPROFILE`. The `tft serve`
and report commands use forward slashes in their paths, so they work unchanged
in both shells; Git Bash would drop an unquoted backslash.

- **A frozen release.** Use a release that contains `--playtest`, installed in
  its own virtual environment, so that every session runs the same build.
  Replace `vX.Y.Z` with the release's tag.

  ```powershell
  python -m venv "$env:USERPROFILE\tft-playtest"
  & "$env:USERPROFILE\tft-playtest\Scripts\pip.exe" install "git+https://github.com/MITRAKER/TFT.git@vX.Y.Z"
  ```

  In Git Bash:

  ```bash
  python -m venv ~/tft-playtest
  ~/tft-playtest/Scripts/pip install "git+https://github.com/MITRAKER/TFT.git@vX.Y.Z"
  ```

- **Two terminals.** Run `tft serve` from that venv in the root of the clone,
  so that the files land in the clone's `playtest` folder, which git ignores
  and the report reads. Open a terminal there and put the venv first on its
  path; `tft --version` then names the frozen release.

  ```powershell
  $env:Path = "$env:USERPROFILE\tft-playtest\Scripts;$env:Path"
  tft --version
  ```

  In Git Bash:

  ```bash
  export PATH="$HOME/tft-playtest/Scripts:$PATH"
  tft --version
  ```

  Run the report in another terminal, from the dev venv (`.venv`, activated
  as in the README's Development section).
- **A pilot.** Pilot with a friendly person under `playtest/pilot/T00.jsonl`.
  The report on `playtest` does not look into the folders inside it, so the
  pilot is never counted.

  ```powershell
  tft serve --playtest playtest/pilot/T00.jsonl --open
  ```

  Check that the terminal lines appear, that the file grows, that the report
  reads it, and, for remote sessions, that the tunnel works (section 6). The
  terminal shows a line at start-up, one per match and one per round:

  ```text
  Playtest: tester T00. Every round is recorded in C:\Users\owner\TFT\playtest\pilot\T00.jsonl
  Team Fight Tackticktics 0.5.0 is serving at http://127.0.0.1:8000/ (Ctrl+C stops it)
  playtest T00: match Qh3x7_pZr2aB started, 7 of 7 bots, market pack starter
  playtest T00: round 1-1 took 41.5 s
  ```

  In the dev venv:

  ```powershell
  python tools/playtest_report.py playtest/pilot
  ```

- **Recruiting.** Recruit 12 to 13 people for 10 counted testers. All must be
  adults (18+) and external: not the owner, a contributor, a household member,
  or anyone who saw the game during development. Aim for a mix: auto-battler
  players, people who trade or invest, and people who do neither.
- **Codes.** Keep the scheduling contacts outside the repo. Prepare codes
  T01, T02, ... and never reuse one.

## 5. Consent text

Read it aloud or hand it over on paper. Consent is recorded as code, date and
ticked box; no name is written down.

```text
Playtest of Team Fight Tackticktics.

I'm testing the game, not you. You will play one match in your browser for up
to 50 minutes, then answer a short questionnaire and talk with me for a few
minutes.

What is recorded: under your tester code {CODE}, never your name, the game
server notes the minute your match started, how long each round took, how
many of each game action you used, and your final place; I take notes on how
you play and what you say, under the same code; the questionnaire asks closed
questions about the game and how often you play games or trade.

What is not recorded: your name, IP address, device, browser, screen or voice;
nothing is filmed.

[Remote: the video call service and Cloudflare, which carries the game
connection, handle your connection under their own terms; I keep nothing from
them.]

Your data stays on my computer, is never shared, and is deleted by {DATE+90};
only totals such as 'the median round took 48 s' are published.

Taking part is voluntary and you can stop at any time without a reason. Until
{DATE}, you can have everything under your code deleted: write to {CONTACT}
and quote your code.

You must be 18 or older.

[ ] I agree. Code {CODE}. Date ____.
```

Before session 1, fix the date of the last session you plan, with room to
spare. `{DATE}`, the withdrawal date, is 30 days after it, and `{DATE+90}`,
the day the data is deleted, is 90 days after it (section 13). Write the same
two dates on every form and card; if the study runs longer, each tester's data
is still deleted by the date on their form. Fill in `{CODE}`, the tester's
code, and `{CONTACT}`, where withdrawal requests go. Keep the bracketed
sentence for a remote session and leave it out otherwise.

The tester leaves with a card: code, withdrawal date, contact.

## 6. Hosting

One server per session, started in the session terminal (section 4). The
server has no accounts: everybody who can reach it can play on it, and every
match they play and every Fight they press is recorded under the tester's
code. Let nobody but the tester reach it.

- **In person (preferred).** Keep the terminal out of the tester's sight.

  ```powershell
  tft serve --playtest playtest/T03.jsonl --open
  ```

- **LAN.** Use it only on a network where you trust every device, such as
  your home network; anywhere else, use the remote setup. Add
  `--host 0.0.0.0`, allow Python on private networks only when Windows asks,
  and give the tester `http://<IP>:8000/`, where `<IP>` is this machine's
  address on the network. Stop the server as soon as play ends.

  ```powershell
  tft serve --playtest playtest/T03.jsonl --host 0.0.0.0
  ```

- **Remote.**
  1. Turn off recording, transcription and AI notes in the call service
     before the call. The consent text says that screen and voice are not
     recorded.
  2. Run `cloudflared tunnel --url http://127.0.0.1:8000` and note the
     address it prints, `https://<words>.trycloudflare.com`.
  3. Start the server with that name. Here `quick-brown-fox` stands for the
     words cloudflared printed:

     ```powershell
     tft serve --playtest playtest/T03.jsonl --allow-host quick-brown-fox.trycloudflare.com
     ```

  4. Send the URL to the tester alone, in the call chat, and ask them not to
     pass it on: anyone who has it can play on this server. `--allow-host`
     only lets the server answer to that name; it keeps no one out. The
     tester shares their screen.
  5. Stop cloudflared and the server with Ctrl+C as soon as play ends. Every
     session gets a new tunnel and a new URL.

Never press Play on a playtest server: a smoke test means opening the lobby
page only.

## 7. Session checklist

- **Before.** The next unused code. The file does not exist. The session
  terminal runs the frozen venv. The terminal shows `Playtest: tester T0N`.
  The lobby page opens. The sheet, the consent text, the survey and the card
  are ready. For a remote session, recording, transcription and AI notes are
  off in the call service.
- **During.** The tester keeps the default settings. Watch the terminal for
  `not the default lobby` lines. A `match ... started` line that the tester
  did not cause means someone else is on the server: stop the server, and the
  tunnel if there is one, and note it on the sheet.
- **After.** Stop the server with Ctrl+C, and after a remote session
  cloudflared too. Run the report (section 11) and check the tester's row.

## 8. Session script, 75 minutes

- **0 to 5:** welcome and consent.
- **5 to 8:** briefing. Verbatim: "I'm testing the game, not you. Play as you
  would at home, at your own pace; there's no clock to beat. Keep the settings
  as they are and press Play. I won't explain the game; the lobby has How to
  play. Please play quietly; I'll ask afterwards. If you're stuck, ask."
- **8 to 58:** play box, observed silently.
  - Help rule: after 2 minutes stuck, or when asked, first "What are you
    looking for?", then a minimal hint, noted as H with the round label.
  - Stop rule: at 50 minutes, "please finish this round", then stop.
  - One match only; if the match ends earlier, play ends.
- **58 to 66:** survey.
- **66 to 73:** debrief.
- **73 to 75:** hand over the card.

## 9. Observation sheet

One sheet per session, under the tester's code. Like the logs, it is never
committed.

- **Header:** code, date, venue (in person / LAN / remote), fight scene
  (played / skipped / not shown), consent given, how the match ended (place /
  left after round / time box), restarts.
- **Rows:** time, round label, code letter, note.

| Time | Round | Code | Note |
| --- | --- | --- | --- |
| | | | |

Codes: C confused, Q question, H help given, B bug or error message, P pause
away from the game, S scene skipped, D delight, X other.

## 10. Survey

Closed questions only, keyed by the tester's code. A statement in quotes is
rated from 1 (do not agree at all) to 5 (agree completely).

1. Round length felt: much too short / a bit short / about right / a bit long
   / much too long.
2. The fight scene: watched to the end / sometimes skipped / mostly skipped /
   did not see one.
3. "While planning I knew what to do next" (1 to 5).
4. "After a fight I understood why my units won or lost" (1 to 5; PRD section
   14 question 2).
5. "The scores (profit, drawdown, result) were easy to read" (1 to 5;
   question 2).
6. The trading words were: too many / about right / too few / did not notice
   (question 3).
7. I would rather the game used: game words with trading words in tooltips /
   trading words / no preference (question 3).
8. Next I would rather play: a campaign alone through market periods / more
   matches against bots / matches against friends / no preference
   (question 4).
9. "I would play this again" (1 to 5).
10. Before today I played auto-battlers: never / once or twice / sometimes /
    often.
11. I trade or invest: never / a little / regularly.

Debrief questions, spoken; the owner notes the answers in their own words:

- What is the game about?
- When did a round feel long, and what were you doing?
- What confused you most?
- What would you change first?

## 11. After each session

```powershell
python tools/playtest_report.py playtest
```

Check Counted, Rounds and Ended in the tester's row, then file the sheet.

## 12. After all sessions

- Save the Markdown report. PowerShell 5.1 writes UTF-16 with `>`, so the
  report goes through `Out-File`:

  ```powershell
  python tools/playtest_report.py playtest --format markdown | Out-File -Encoding utf8 playtest/report.md
  ```

  In Git Bash:

  ```bash
  python tools/playtest_report.py playtest --format markdown > playtest/report.md
  ```

- Fill Results (section 15): the criteria table; from the lines under it, the
  How sure line, the line of testers under 60 s and the share of rounds with
  no planning action; any DIFFERENT check; how many testers saw no fight
  scene; and the attestation that the codes went to different people from
  outside the project. Leave out the line of the testers' own medians: the
  consent text promises that only totals are published.
- Update PRD section 11 and BALANCE.md. In the PRD row, "Not met yet: ..."
  becomes "Met on <date>: N testers, median round S s (interval L to H s,
  <verdict>), see PLAYTEST.md Results", or "Not met on <date>: ...".
- Turn findings into issues labelled `playtest`:
  - A finding is a theme seen in at least 2 testers, or any blocker.
  - Severity: S1 blocks play or crashes; S2 costs most testers a round or
    confuses them; S3 cosmetic.
  - Never put codes or quotes in public issues; write "3 of 10 testers".

## 13. Data handling and withdrawal

- The scheduling contacts link people to codes. Calendar entries and call or
  chat history that name a tester count as scheduling contacts too: their
  time matches the minute in the tester's match line. All of them are deleted
  on `{DATE}`, the withdrawal date (section 5).
- The whole `playtest` folder (the logs, the pilot and `report.md`), the
  sheets and the surveys are deleted by `{DATE+90}`; the aggregate Results
  stay.
- Withdrawal: delete `playtest/T0N.jsonl`, the sheet and the survey row,
  rerun the report, save the Markdown report again (section 12), and update
  Results.

## 14. Troubleshooting

| Problem | What to do |
| --- | --- |
| A refusal at start-up | Read the message; remove `--verbose`, `--rules` or `--pack`, or fix the file name. |
| "is full" | Nothing more is written to that file until the server stops, not even the round or match the terminal shows next. Use the next code. |
| "already holds" | Stop unless it is the same tester after a restart. |
| "cannot write" | Close any program that has the file open (Excel locks files). Every round until the terminal says "is written again" is lost, although its round line still appears; note which rounds. |
| Crash | Run the same command again; the tester reloads and presses Play; the report will show 2 matches. |
| New tunnel URL | Restart `tft serve` with the new `--allow-host`, same file. |

## 15. Results

Empty until the study is done.
