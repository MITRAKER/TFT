"""The command-line client: play against bots, simulate, replay, or print the rules.

Examples::

    tft serve                              # the browser client at http://127.0.0.1:8000/
    tft play --seed 7                      # you against seven bots in the terminal
    tft play --seed 7 --no-market          # the same, decided by the power comparison instead
    tft sim --seed 7                       # bots only; prints the placements
    tft replay replays/match-7.json --verify
    tft rules > my-rules.toml              # the default rule set, ready to edit
    tft play --rules my-rules.toml --pack packs/live.json

The client is plain text and standard library only. Its input and output are
injectable, so the whole flow is covered by tests.
"""

from __future__ import annotations

import argparse
import webbrowser
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from tft import __version__
from tft.combat import CombatResult
from tft.environment import Game, Player, RoundId, RoundReport, SeatView, Unit
from tft.lessons import RoundSummary, summarize
from tft.market import MarketPack, load_builtin
from tft.name import GAME_NAME
from tft.playtest import PlaytestLog
from tft.replay import Action, Replay, apply_action, run_replay
from tft.roster import active_traits_for
from tft.rules import DEFAULT_RULES, Rules
from tft.server import Lobby, create_server

BOT_NAMES = ("ana", "bo", "cy", "di", "ed", "fay", "gus", "hal")
DEFAULT_SEAT = "you"
MAX_COMMANDS_PER_ROUND = 200
"""Safety rail: a planning phase ends after this many commands."""

ACTION_COMMANDS: dict[str, tuple[str, str]] = {
    "b": ("buy", "b <slot>    buy the champion in shop slot <slot>"),
    "s": ("sell", "s <unit>    sell unit number <unit>"),
    "r": ("reroll", "r           reroll the shop"),
    "x": ("xp", "x           buy experience"),
    "f": ("field", "f <unit> [row col]   move a bench unit to the board, onto a cell if given"),
    "m": ("move", "m <unit> <row> <col> move a board unit to another cell (row 0 is the front)"),
    "u": ("bench", "u <unit>    move a board unit to the bench"),
    "a": ("augment", "a <n>       take augment <n> from the offer"),
    "c": ("craft", "c <i> <j>   combine components <i> and <j> into an item"),
    "i": ("equip", "i <u> <k>   give inventory item <k> to unit <u>"),
}
"""Planning commands that become recorded actions."""

LOCAL_COMMANDS: dict[str, str] = {
    "o": "o           scout the other boards",
    "p": "p           preview your odds against each board on replayed market slices",
    "h": "h           show this help",
    "e": "e or Enter  end planning and fight",
    "q": "q           quit the match",
}
"""Commands handled by the client itself."""

MAX_COMMAND_WORDS = 4
MAX_PORT = 65535
OUTCOME_VERBS = {"won": "won", "lost": "lost", "draw": "drew"}


@dataclass(frozen=True)
class Console:
    """Where the client reads commands and writes text."""

    read: Callable[[str], str]
    write: Callable[[str], None]


def standard_console() -> Console:
    """Return a console on the terminal."""
    return Console(read=input, write=print)


def render_help() -> str:
    """Return the command list."""
    lines = ["Commands (unit numbers are shown in brackets, board first, then bench):"]
    lines += [f"  {text}" for _, text in ACTION_COMMANDS.values()]
    lines += [f"  {text}" for text in LOCAL_COMMANDS.values()]
    return "\n".join(lines)


def cell_label(unit: Unit) -> str:
    """Return ``@row,column`` for a fielded unit, and nothing for one that has no cell yet."""
    if unit.position is None:
        return ""
    return f"@{unit.position[0]},{unit.position[1]}"


def render_status(player: Player, round_id: RoundId) -> str:
    """Return the seat's situation: health, economy, board, bench, traits, items, shop and offers.

    Raises:
        ValueError: If the shop has not been rolled for this round.
    """
    if len(player.shop) != player.rules.shop_size:
        msg = f"{player.name}'s shop has not been rolled"
        raise ValueError(msg)
    kind = "PvE" if round_id.is_pve else "PvP"
    units = player.units
    board = [
        f"[{i}] {u.describe()} {cell_label(u)}" for i, u in enumerate(units) if u in player.board
    ]
    bench = [f"[{i}] {u.describe()}" for i, u in enumerate(units) if u in player.bench]
    traits = sorted(active_traits_for(player.board_entries()).items())
    shop = [
        f"[{i}] {c.name} {c.cost}g" if c is not None else f"[{i}] -"
        for i, c in enumerate(player.shop)
    ]
    components = [f"[{i}] {c}" for i, c in enumerate(player.components)]
    inventory = [f"[{i}] {item.name}" for i, item in enumerate(player.items)]
    lines = [
        f"== Round {round_id.label} ({kind}) ==",
        (
            f"{player.name}: {player.health} hp | {player.gold} gold | level {player.level}, "
            f"{player.xp} xp | streak {player.streak:+d}"
        ),
        f"Board ({len(player.board)}/{player.board_limit}): {', '.join(board) or 'empty'}",
        f"Bench: {', '.join(bench) or 'empty'}",
        f"Traits: {', '.join(f'{name} {tier}' for name, tier in traits) or 'none'}",
        f"Components: {', '.join(components) or 'none'} | Items: {', '.join(inventory) or 'none'}",
        f"Shop: {', '.join(shop)}",
    ]
    if player.pending_augments:
        offers = " | ".join(
            f"[{i}] {a.name}: {a.text}" for i, a in enumerate(player.pending_augments)
        )
        lines.append(f"Augment offer: {offers}")
    return "\n".join(lines)


def render_scout(views: Sequence[SeatView]) -> str:
    """Return the other seats' public boards."""
    if not views:
        return "Nobody else is left."
    lines = []
    for view in views:
        units = ", ".join(view.units) or "empty"
        traits = ", ".join(view.traits) or "no traits"
        lines.append(
            f"{view.name}: {view.health} hp, level {view.level}, {view.gold} gold, "
            f"streak {view.streak:+d} | {units} | {traits}"
        )
    return "\n".join(lines)


def render_odds(odds: Sequence[tuple[str, float]]) -> str:
    """Return the preview odds, one opponent per entry."""
    if not odds:
        return "Nobody else is left to fight."
    parts = ", ".join(f"{name} {probability:.0%}" for name, probability in odds)
    return f"Odds of winning on replayed market slices: {parts}"


def describe_result(result: CombatResult) -> str:
    """Return one fight's outcome in a line."""
    if result.is_draw:
        return "a draw"
    return f"{result.winner} beat {result.loser} with {result.survivors} unit(s) left"


def render_report(report: RoundReport) -> str:
    """Return the round's market slice, combat results and eliminations."""
    lines = [f"-- Round {report.round_id.label} results --"]
    if report.slice_label is not None:
        lines.append(f"Market slice: {report.slice_label}")
    lines += [describe_result(result) for result in report.results]
    if report.eliminated:
        lines.append(f"Eliminated: {', '.join(report.eliminated)}")
    return "\n".join(lines)


def render_summary(summary: RoundSummary) -> str:
    """Return the seat's result for the round and what the round teaches."""
    if summary.outcome == "none":
        headline = "You did not fight this round."
    else:
        versus = f" against {summary.opponent}" if summary.opponent else ""
        cost = f", -{summary.damage} hp" if summary.damage else ""
        headline = f"You {OUTCOME_VERBS[summary.outcome]}{versus}{cost}."
    lessons = [f"Lesson: {lesson}" for lesson in summary.lessons]
    return "\n".join([headline, *lessons])


def render_placements(game: Game) -> str:
    """Return the final standings."""
    lines = ["== Final placements =="]
    for place, name in enumerate(game.placements, start=1):
        player = game.player(name)
        lines.append(f"{place}. {name}: {player.health} hp, level {player.level}")
    return "\n".join(lines)


def parse_command(line: str) -> tuple[str, tuple[int, ...]]:
    """Split a command line into its key and up to three numbers; an empty line ends planning.

    Raises:
        ValueError: If there are more than three arguments or one is not a whole number.
    """
    parts = line.split()
    if not parts:
        return ("e", ())
    key, rest = parts[0].lower(), parts[1:]
    if len(parts) > MAX_COMMAND_WORDS or not all(part.lstrip("-").isdigit() for part in rest):
        msg = "a command takes up to three whole numbers"
        raise ValueError(msg)
    return (key, tuple(int(part) for part in rest))


def local_command(game: Game, player: Player, key: str) -> str | None:
    """Return the text a client-side command prints, or ``None`` when ``key`` is not one."""
    if key == "h":
        return render_help()
    if key == "o":
        return render_scout(game.scout(player.name))
    if key == "p":
        try:
            return render_odds(game.preview_odds(player.name))
        except ValueError as error:
            return f"cannot: {error}"
    return None


def handle_command(
    game: Game,
    player: Player,
    command: tuple[str, tuple[int, ...]],
    console: Console,
    actions: list[Action],
) -> str:
    """Run one planning command; return ``continue``, ``end`` or ``quit``.

    Raises:
        ValueError: If the command key is empty.
    """
    key, args = command
    if not key:
        msg = "empty command"
        raise ValueError(msg)
    if key in ("e", "q"):
        return "end" if key == "e" else "quit"
    text = local_command(game, player, key)
    if text is not None:
        console.write(text)
        return "continue"
    if key not in ACTION_COMMANDS:
        console.write(f"unknown command {key!r}; h shows the commands")
        return "continue"
    action = Action(ACTION_COMMANDS[key][0], args)
    try:
        message = apply_action(game, player, action)
    except ValueError as error:
        console.write(f"cannot: {error}")
        return "continue"
    actions.append(action)
    console.write(message)
    return "continue"


def play_round(game: Game, player: Player, console: Console) -> tuple[list[Action], bool]:
    """Play one round for the outside seat; return its actions and whether to go on.

    Raises:
        ValueError: If ``player`` is a bot seat.
    """
    if game.policies[player.name] is not None:
        msg = f"{player.name} is a bot seat"
        raise ValueError(msg)
    round_id = game.start_round()
    console.write(render_status(player, round_id))
    actions: list[Action] = []
    for _ in range(MAX_COMMANDS_PER_ROUND):
        try:
            line = console.read("> ")
        except EOFError:
            line = "q"
        try:
            command = parse_command(line)
        except ValueError as error:
            console.write(f"cannot: {error}")
            continue
        outcome = handle_command(game, player, command, console, actions)
        if outcome == "quit":
            return actions, False
        if outcome == "end":
            break
    report = game.finish_round()
    console.write(render_report(report))
    console.write(render_summary(summarize(game, player.name, report)))
    return actions, True


def load_rules(path: str | None) -> Rules:
    """Return the default rules, or the rule set in the TOML file at ``path``."""
    return DEFAULT_RULES if path is None else Rules.from_toml(Path(path))


def load_pack(path: str | None, *, market: bool) -> MarketPack | None:
    """Return the market pack to fight on: none, the file at ``path``, or the built-in starter."""
    if not market:
        return None
    return load_builtin() if path is None else MarketPack.load(Path(path))


def replay_pack(replay: Replay, path: str | None) -> MarketPack | None:
    """Return the pack a replay was recorded with: the file given, the built-in pack, or none.

    Raises:
        ValueError: If the replay names a pack that is neither built in nor given.
    """
    if replay.pack is None:
        return None
    if path is not None:
        return MarketPack.load(Path(path))
    try:
        return load_builtin(replay.pack)
    except ValueError as error:
        msg = f"this replay was recorded with market pack {replay.pack!r}; pass it with --pack"
        raise ValueError(msg) from error


def save_replay(replay: Replay, path: str | None) -> Path:
    """Write the replay to ``path`` or to a timestamped file under ``replays/``; return the path."""
    if path is None:
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        target = Path("replays") / f"match-{replay.seed}-{stamp}.json"
    else:
        target = Path(path)
    replay.save(target)  # noqa: JPL07 - acts by side effect
    return target


def play(args: argparse.Namespace, console: Console) -> int:
    """Play a match against bots on the console and save its replay.

    Raises:
        ValueError: If the number of bots does not fit the lobby.
    """
    rules = load_rules(args.rules)
    if not 1 <= args.bots < rules.lobby_size:
        msg = f"bots must be 1 to {rules.lobby_size - 1}"
        raise ValueError(msg)
    names = [args.name, *BOT_NAMES[: args.bots]]
    pack = load_pack(args.pack, market=not args.no_market)
    game = Game(names, seed=args.seed, rules=rules, policies={args.name: None}, pack=pack)
    seat = game.player(args.name)
    replay = Replay(
        args.seed, names, args.name, rules.digest(), None if pack is None else pack.name
    )
    arena = f"market pack {pack.name}" if pack is not None else "power comparison"
    console.write(
        f"{GAME_NAME} {__version__} | seed {args.seed} | {len(names)} seats | {arena} | h for help"
    )
    for _ in range(len(game.rounds)):
        if game.finished or not seat.alive:
            break
        actions, keep_going = play_round(game, seat, console)
        replay.rounds.append(actions)
        if not keep_going:
            console.write("Match abandoned; no replay saved.")
            return 1
    replay.result = game.run()
    console.write(render_placements(game))
    console.write(f"Replay saved to {save_replay(replay, args.replay)}")
    return 0


def simulate(args: argparse.Namespace, console: Console) -> int:
    """Run a bots-only match and print the placements."""
    rules = load_rules(args.rules)
    pack = load_pack(args.pack, market=not args.no_market)
    game = Game(BOT_NAMES[: args.players], seed=args.seed, rules=rules, pack=pack)
    _ = game.run()
    console.write(render_placements(game))
    return 0


def verify_outcome(replay: Replay, placements: list[str], console: Console) -> int:
    """Compare a replay's playback with its recorded result; return the exit status."""
    if replay.result is None:
        console.write("The replay has no recorded result to verify against.")
        return 1
    if placements == replay.result:
        console.write("Replay verified: the match reproduced exactly.")
        return 0
    console.write("MISMATCH: the replay did not reproduce the recorded result.")
    return 1


def replay_command(args: argparse.Namespace, console: Console) -> int:
    """Play a replay back and, with ``--verify``, compare it with the recorded result."""
    rules = load_rules(args.rules)
    replay = Replay.load(Path(args.file))
    placements = run_replay(replay, rules, replay_pack(replay, args.pack))
    console.write("Placements: " + ", ".join(placements))
    if not args.verify:
        return 0
    return verify_outcome(replay, placements, console)


def rules_command(args: argparse.Namespace, console: Console) -> int:
    """Print the default rule set as TOML, or check a rule file."""
    if args.check is None:
        console.write(DEFAULT_RULES.to_toml().rstrip("\n"))
        return 0
    rules = Rules.from_toml(Path(args.check))
    console.write(
        f"ok: {args.check} is a valid rule set, {rules.max_rounds} rounds, digest {rules.digest()}"
    )
    return 0


def serve(args: argparse.Namespace, console: Console) -> int:
    """Serve the browser client and its API until interrupted.

    The playtest log is checked before the rules and the pack are loaded, so a
    refusal names its real cause; the errors of :func:`playtest_log` propagate.

    Raises:
        ValueError: If the port is not between 0 and 65535, or ``--playtest`` is refused.
        OSError: If the playtest file cannot be created or opened for appending.
    """
    if not 0 <= args.port <= MAX_PORT:
        msg = f"port must be 0 to {MAX_PORT}"
        raise ValueError(msg)
    playtest = playtest_log(args, console)
    lobby = Lobby(load_rules(args.rules), load_pack(args.pack, market=True), playtest=playtest)
    server = create_server(
        args.host,
        args.port,
        lobby=lobby,
        verbose=args.verbose,
        allowed_hosts=args.allow_host or (),
    )
    console.write(f"{GAME_NAME} {__version__} is serving at {server.url} (Ctrl+C stops it)")
    if args.open:
        _ = webbrowser.open(server.url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        console.write("Stopped.")
    finally:
        server.server_close()
    return 0


def playtest_log(args: argparse.Namespace, console: Console) -> PlaytestLog | None:
    """Return the playtest log ``--playtest`` names, checked and announced; ``None`` without it.

    Raises:
        ValueError: If ``--verbose``, ``--rules`` or ``--pack`` is given too, the file is
            not named after a tester code with ``.jsonl``, or the file is full.
        OSError: If the file cannot be created or opened for appending.
    """
    if args.playtest is None:
        return None
    if args.verbose or args.rules is not None or args.pack is not None:
        msg = (
            "--playtest takes neither --verbose, which logs every tester's IP address, nor "
            "--rules or --pack: a playtest measures the game as it ships"
        )
        raise ValueError(msg)
    log = PlaytestLog(Path(args.playtest), notify_owner=console.write)
    held = log.check()
    console.write(f"Playtest: tester {log.tester}. Every round is recorded in {log.path.resolve()}")
    if held > 0:
        console.write(
            f"That file already holds {held} bytes from an earlier run; new rounds are added to "
            "them. If this is a new tester, stop with Ctrl+C and give a new file."
        )
    return log


def add_market_options(parser: argparse.ArgumentParser) -> None:
    """Add the ``--pack`` and ``--no-market`` options."""
    parser.add_argument("--pack", help="market pack file (default: the built-in starter pack)")
    parser.add_argument(
        "--no-market", action="store_true", help="decide fights by power, not market replay"
    )


def add_record_options(parser: argparse.ArgumentParser) -> None:
    """Add what ``tft serve`` writes down: ``--verbose`` and ``--playtest``."""
    parser.add_argument("--verbose", action="store_true", help="log every request")
    parser.add_argument(
        "--playtest",
        metavar="FILE",
        help="record how long each round of a match with a player seat takes, in FILE, named "
        "after the tester's code, for example playtest/T07.jsonl (see docs/PLAYTEST.md)",
    )


def add_play_command(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Add ``tft play``."""
    parser = commands.add_parser("play", help="play a match against bots")
    parser.add_argument("--seed", type=int, default=0, help="match seed (default 0)")
    parser.add_argument("--name", default=DEFAULT_SEAT, help="your seat name")
    parser.add_argument("--bots", type=int, default=7, help="number of bots (default 7)")
    parser.add_argument("--rules", help="TOML rule file (default: built-in rules)")
    add_market_options(parser)
    parser.add_argument("--replay", help="where to save the replay (default: replays/)")
    parser.set_defaults(func=play)


def add_sim_command(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Add ``tft sim``."""
    parser = commands.add_parser("sim", help="run a bots-only match")
    parser.add_argument("--seed", type=int, default=0, help="match seed (default 0)")
    parser.add_argument("--players", type=int, default=8, help="number of bots (default 8)")
    parser.add_argument("--rules", help="TOML rule file (default: built-in rules)")
    add_market_options(parser)
    parser.set_defaults(func=simulate)


def add_replay_command(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Add ``tft replay``."""
    parser = commands.add_parser("replay", help="play a replay back")
    parser.add_argument("file", help="a replay JSON file")
    parser.add_argument("--verify", action="store_true", help="compare with the recorded result")
    parser.add_argument("--rules", help="TOML rule file the replay was recorded with")
    parser.add_argument("--pack", help="market pack file the replay was recorded with")
    parser.set_defaults(func=replay_command)


def add_serve_command(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Add ``tft serve``."""
    parser = commands.add_parser("serve", help="serve the browser client")
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="IPv4 or IPv6 address to listen on (default 127.0.0.1); 0.0.0.0 is every address",
    )
    parser.add_argument(
        "--allow-host",
        action="append",
        metavar="NAME",
        help="a DNS name the server may be reached by, besides localhost and plain addresses: "
        "the machine's name on the network or a proxy's public name (repeat for more)",
    )
    parser.add_argument(
        "--port", type=int, default=8000, help="port to listen on; 0 picks a free one"
    )
    parser.add_argument("--rules", help="TOML rule file (default: built-in rules)")
    parser.add_argument("--pack", help="market pack file (default: the built-in starter pack)")
    parser.add_argument(
        "--open", action="store_true", help="open the client in the default browser"
    )
    add_record_options(parser)
    parser.set_defaults(func=serve)


def add_rules_command(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Add ``tft rules``."""
    parser = commands.add_parser("rules", help="print the default rules or check a rule file")
    parser.add_argument("--check", metavar="FILE", help="validate this TOML rule file")
    parser.set_defaults(func=rules_command)


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line parser."""
    parser = argparse.ArgumentParser(
        prog="tft", description=f"{GAME_NAME}, the trading auto-battler."
    )
    parser.add_argument("--version", action="version", version=f"tft {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    adders = (
        add_serve_command,
        add_play_command,
        add_sim_command,
        add_replay_command,
        add_rules_command,
    )
    for add_command in adders:
        add_command(commands)
    return parser


def main(argv: Sequence[str] | None = None, console: Console | None = None) -> int:
    """Run the client and return the exit status."""
    args = build_parser().parse_args(argv)
    active = console if console is not None else standard_console()
    try:
        return int(args.func(args, active))
    except (ValueError, OSError, RuntimeError) as error:
        active.write(f"error: {error}")
        return 2
