"""Tests for :mod:`tft.server`: the API without a socket, then over real HTTP."""

from __future__ import annotations

import errno
import http.client
import io
import json
import logging
import re
import socket
import struct
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from datetime import UTC, datetime
from importlib.resources import files
from pathlib import Path
from typing import Any

import pytest

from tft import __version__
from tft import server as server_module
from tft.environment import Game, RoundId
from tft.errors import Refusal
from tft.items import Component
from tft.name import GAME_NAME
from tft.playtest import PlaytestLog
from tft.roster import CHAMPIONS, TRAITS
from tft.rules import Rules
from tft.server import (
    MAX_BODY,
    SEAT,
    STATIC,
    Api,
    ApiError,
    GameServer,
    Lobby,
    RequestHandler,
    Response,
    check_source,
    create_server,
    flag,
    host_name,
    is_address,
    json_response,
    linger,
    parse_action,
    parse_body,
    route_key,
    whole_number,
)

JSON = "application/json"
SHORT = Rules(stages=1)
NOW = datetime(2027, 1, 12, 14, 3, 59, tzinfo=UTC)


def call(api: Api, method: str, path: str, payload: Any = None) -> tuple[int, Any]:
    body = json.dumps(payload).encode() if payload is not None else b""
    response = api.handle(method, path, body, JSON)
    data = json.loads(response.body) if response.content_type == JSON else response.body
    return int(response.status), data


def new_match(api: Api, **options: Any) -> dict[str, Any]:
    status, data = call(api, "POST", "/api/matches", {"seed": 7, "bots": 2, **options})
    assert status == 201
    state: dict[str, Any] = data["state"]
    return state


@pytest.fixture
def api() -> Api:
    return Api(Lobby(SHORT))


# Parsing ----------------------------------------------------------------------


def test_parse_body() -> None:
    assert parse_body(b"", JSON) == {}
    assert parse_body(b'{"a": 1}', "application/json; charset=utf-8") == {"a": 1}
    # The JSON type is wanted even when there is nothing to parse.
    for body, content_type in ((b"{}", "text/plain"), (b"", "text/plain"), (b"", "")):
        with pytest.raises(ApiError, match="application/json") as wrong_type:
            parse_body(body, content_type)
        assert wrong_type.value.status == 415
    nested = b"[" * 60_000
    for bad in (b"[1]", b"{", b"\xff\xfe", nested):
        with pytest.raises(ApiError, match="must be a JSON object") as error:
            parse_body(bad, JSON)
        assert error.value.status == 400


def test_whole_number_and_flag() -> None:
    assert whole_number(3, 0, 5, "x") == 3
    for bad in (True, "3", 3.0, None, -1, 6):
        with pytest.raises(ApiError, match="x must be a whole number, 0 to 5"):
            whole_number(bad, 0, 5, "x")
    assert flag(False, "market") is False
    with pytest.raises(ApiError, match="market must be true or false"):
        flag(1, "market")


def test_parse_action() -> None:
    action = parse_action({"kind": "field", "args": [0, 3, 2]})
    assert (action.kind, action.args) == ("field", (0, 3, 2))
    assert parse_action({"kind": "reroll"}).args == ()
    for bad in ({}, {"kind": "dance"}, {"kind": ["buy"]}):
        with pytest.raises(ApiError, match="unknown action"):
            parse_action(bad)
    for bad_args in ("0", [0, 1, 2, 3, 4], [-1], ["0"], [True]):
        with pytest.raises(ApiError):
            parse_action({"kind": "buy", "args": bad_args})


def test_route_key() -> None:
    assert route_key(["health"]) == ("health", "")
    assert route_key(["matches"]) == ("matches", "")
    assert route_key(["matches", "abc"]) == ("match", "abc")
    assert route_key(["matches", "abc", "ready"]) == ("ready", "abc")
    assert route_key(["matches", "abc", "nope"]) == ("", "")
    assert route_key(["other", "abc"]) == ("", "")
    assert route_key([]) == ("", "")
    assert route_key(["a", "b", "c", "d"]) == ("", "")


# The API ----------------------------------------------------------------------


def test_health_and_catalog(api: Api) -> None:
    assert call(api, "GET", "/api/health") == (
        200,
        {"ok": True, "status": "ok", "name": GAME_NAME, "version": __version__},
    )
    status, data = call(api, "GET", "/api/catalog?x=1")
    assert status == 200
    assert len(data["champions"]) == 25
    assert data["ok"] is True


def test_create_a_match_with_defaults_and_options(api: Api) -> None:
    status, data = call(api, "POST", "/api/matches")
    assert status == 201
    state = data["state"]
    assert (state["phase"], state["mode"], state["spectator"], state["has_seat"]) == (
        "planning",
        "market",
        False,
        True,
    )
    assert state["seat"]["name"] == SEAT
    assert len(state["others"]) == 7
    assert state["round"]["label"] == "1-1"
    assert state["last"] == {"report": None, "summary": None}
    power = new_match(api, market=False)
    assert (power["mode"], power["pack"], len(power["others"])) == ("power", None, 2)


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        ({"seed": "7"}, "seed must be a whole number"),
        ({"seed": -1}, "seed must be a whole number"),
        ({"bots": 0}, "bots must be a whole number, 1 to 7"),
        ({"bots": 8}, "bots must be a whole number, 1 to 7"),
        ({"market": "yes"}, "market must be true or false"),
        ({"spectate": 1}, "spectate must be true or false"),
    ],
)
def test_create_rejects_bad_options(api: Api, payload: dict[str, Any], message: str) -> None:
    status, data = call(api, "POST", "/api/matches", payload)
    assert status == 400
    assert data["ok"] is False
    assert message in data["error"]


def test_a_post_is_only_taken_as_json(api: Api) -> None:
    for content_type in ("", "text/plain", "application/x-www-form-urlencoded"):
        response = api.handle("POST", "/api/matches", b"", content_type)
        assert int(response.status) == 415
        assert json.loads(response.body)["error"] == "send the body as application/json"
    assert call(api, "GET", "/api/matches")[1]["matches"] == []
    state = new_match(api)
    response = api.handle("POST", f"/api/matches/{state['id']}/ready", b"", "text/plain")
    assert int(response.status) == 415
    assert call(api, "GET", f"/api/matches/{state['id']}")[1]["state"]["round"]["label"] == "1-1"


def test_the_number_of_bots_follows_the_rules() -> None:
    assert call(Api(), "GET", "/api/catalog")[1]["bots"] == {"min": 1, "max": 7}
    small = Api(Lobby(Rules(stages=1, lobby_size=4)))
    assert call(small, "GET", "/api/catalog")[1]["bots"] == {"min": 1, "max": 3}
    status, data = call(small, "POST", "/api/matches", {})
    assert (status, len(data["state"]["others"])) == (201, 3)
    status, data = call(small, "POST", "/api/matches", {"bots": 7})
    assert (status, data["error"]) == (400, "bots must be a whole number, 1 to 3")
    crowded = Lobby(Rules(stages=1, min_players=4))
    assert crowded.bots_range() == (3, 7)
    with pytest.raises(Refusal, match="bots must be 3 to 7"):
        crowded.create(1, 2, market=True, spectate=False)
    assert len(crowded.create(1, 3, market=True, spectate=True).game.players) == 4


def test_buying_a_sold_out_card_is_refused_with_the_reason(api: Api) -> None:
    state = new_match(api)
    match = api.lobby.get(state["id"])
    slot, card = next(
        (slot, card) for slot, card in enumerate(state["seat"]["shop"]) if card is not None
    )
    pool = match.game.pool
    pool.take(card["name"], pool.remaining(card["name"]))
    path = f"/api/matches/{state['id']}/actions"
    status, data = call(api, "POST", path, {"kind": "buy", "args": [slot]})
    assert (status, data["error"]) == (400, f"no copy of {card['name']} is left in the pool")
    after = call(api, "GET", f"/api/matches/{state['id']}")[1]["state"]["seat"]
    assert (after["gold"], after["bench"]) == (state["seat"]["gold"], state["seat"]["bench"])


def test_actions_refusals_and_bad_requests(api: Api) -> None:
    match_id = new_match(api)["id"]
    actions = f"/api/matches/{match_id}/actions"
    status, data = call(api, "POST", actions, {"kind": "buy", "args": [0]})
    assert status == 200
    assert data["message"].startswith("bought shop slot 0")
    assert len(data["state"]["seat"]["bench"]) == 1
    status, data = call(api, "POST", actions, {"kind": "field", "args": [0, 3, 2]})
    assert data["state"]["seat"]["board"][0]["cell"] == [3, 2]
    status, data = call(api, "POST", actions, {"kind": "move", "args": [0, 0, 0]})
    assert data["message"].endswith("row 0, column 0")
    assert call(api, "POST", actions, {"kind": "buy", "args": [99]}) == (
        400,
        {"ok": False, "error": "shop slot 99 does not exist"},
    )
    assert call(api, "POST", actions, {"kind": "dance"}) == (
        400,
        {"ok": False, "error": "unknown action"},
    )
    response = api.handle("POST", actions, b'{"kind": "buy"}', "text/plain")
    assert response.status == 415
    assert call(api, "POST", "/api/matches/nope/actions", {"kind": "reroll"}) == (
        404,
        {"ok": False, "error": "no such match"},
    )


def test_ready_fights_summarises_and_opens_the_next_round(api: Api) -> None:
    match_id = new_match(api)["id"]
    _ = call(api, "POST", f"/api/matches/{match_id}/actions", {"kind": "buy", "args": [0]})
    _ = call(api, "POST", f"/api/matches/{match_id}/actions", {"kind": "field", "args": [0]})
    status, data = call(api, "POST", f"/api/matches/{match_id}/ready")
    assert status == 200
    state = data["state"]
    assert state["round"]["label"] == "1-2"
    report, summary = state["last"]["report"], state["last"]["summary"]
    assert report["round"] == "1-1"
    assert len(report["fights"]) == 3
    assert summary["opponent"] == "The Market"
    assert summary["units"][0]["closes"][0] == 100.0
    status, listing = call(api, "GET", "/api/matches")
    assert listing["matches"][0]["id"] == match_id
    assert listing["matches"][0]["round"] == "1-2"
    seat = listing["matches"][0]["seats"][0]
    assert (seat["name"], seat["alive"]) == ("you", True)
    assert 0 < seat["health"] <= 100


def test_a_match_played_to_the_end_keeps_its_replay(api: Api) -> None:
    match_id = new_match(api)["id"]
    state: dict[str, Any] = {}
    for _ in range(SHORT.max_rounds):
        _, data = call(api, "POST", f"/api/matches/{match_id}/ready")
        state = data["state"]
    assert state["phase"] == "finished"
    assert sorted(state["placements"]) == ["ana", "bo", "you"]
    assert state["round"] is None
    conflict = (409, {"ok": False, "error": "the match is not waiting for actions"})
    assert call(api, "POST", f"/api/matches/{match_id}/ready") == conflict
    assert call(api, "POST", f"/api/matches/{match_id}/actions", {"kind": "reroll"}) == conflict
    assert call(api, "GET", f"/api/matches/{match_id}/preview") == conflict
    status, data = call(api, "GET", f"/api/matches/{match_id}/replay")
    assert status == 200
    replay = data["replay"]
    assert (replay["format"], replay["seat"], replay["pack"]) == (3, "you", "starter")
    assert replay["result"] == state["placements"]
    assert len(replay["rounds"]) == SHORT.max_rounds
    assert call(api, "GET", "/api/matches")[1]["matches"][0]["finished"] is True


def test_the_seat_can_be_eliminated_and_the_bots_finish_the_match() -> None:
    api = Api(Lobby(Rules(stages=3, starting_health=3)))
    match_id = new_match(api, bots=3)["id"]
    state: dict[str, Any] = {"phase": "planning"}
    for _ in range(20):
        if state["phase"] == "finished":
            break
        _, data = call(api, "POST", f"/api/matches/{match_id}/ready")
        state = data["state"]
    assert state["phase"] == "finished"
    assert state["seat"]["alive"] is False
    assert state["placements"][-1] == "you" or "you" in state["placements"]
    assert state["last"]["summary"]["outcome"] == "lost"


def test_preview_needs_a_market(api: Api) -> None:
    market_id = new_match(api)["id"]
    _ = call(api, "POST", f"/api/matches/{market_id}/actions", {"kind": "buy", "args": [0]})
    _ = call(api, "POST", f"/api/matches/{market_id}/actions", {"kind": "field", "args": [0]})
    status, data = call(api, "GET", f"/api/matches/{market_id}/preview")
    assert status == 200
    assert [entry["name"] for entry in data["odds"]] == ["ana", "bo"]
    assert all(0 <= entry["probability"] <= 1 for entry in data["odds"])
    power_id = new_match(api, market=False)["id"]
    assert call(api, "GET", f"/api/matches/{power_id}/preview") == (
        400,
        {"ok": False, "error": "the preview needs a market pack"},
    )


def test_spectating_shows_public_state_only(api: Api) -> None:
    match_id = new_match(api)["id"]
    _ = call(api, "POST", f"/api/matches/{match_id}/ready")
    status, data = call(api, "GET", f"/api/matches/{match_id}/spectate")
    assert status == 200
    state = data["state"]
    assert (state["spectator"], state["has_seat"], state["seat"]) == (True, True, None)
    assert [seat["name"] for seat in state["others"]] == ["you", "ana", "bo"]
    assert "shop" not in state["others"][0]
    assert state["last"]["summary"] is None
    assert state["last"]["report"]["round"] == "1-1"
    own = call(api, "GET", f"/api/matches/{match_id}")[1]["state"]
    assert own["seat"]["name"] == "you"
    assert own["last"]["summary"] is not None


def test_bot_matches_are_stepped_and_have_no_seat(api: Api) -> None:
    state = new_match(api, spectate=True, bots=3)
    match_id = state["id"]
    assert (state["spectator"], state["has_seat"], state["phase"]) == (
        True,
        False,
        "between rounds",
    )
    assert len(state["others"]) == 4
    status, data = call(api, "POST", f"/api/matches/{match_id}/step")
    assert status == 200
    assert data["state"]["last"]["report"]["round"] == "1-1"
    no_seat = (409, {"ok": False, "error": "this match has no player seat"})
    assert call(api, "POST", f"/api/matches/{match_id}/ready") == no_seat
    assert call(api, "POST", f"/api/matches/{match_id}/actions", {"kind": "reroll"}) == no_seat
    assert call(api, "GET", f"/api/matches/{match_id}/replay") == no_seat
    for _ in range(SHORT.max_rounds - 1):
        _ = call(api, "POST", f"/api/matches/{match_id}/step")
    assert call(api, "POST", f"/api/matches/{match_id}/step") == (
        409,
        {"ok": False, "error": "the match is finished"},
    )
    seat_id = new_match(api)["id"]
    assert call(api, "POST", f"/api/matches/{seat_id}/step") == (
        409,
        {"ok": False, "error": "only bot matches can be stepped"},
    )


def test_delete_and_unknown_routes(api: Api) -> None:
    match_id = new_match(api)["id"]
    assert call(api, "DELETE", f"/api/matches/{match_id}") == (200, {"ok": True})
    assert call(api, "DELETE", f"/api/matches/{match_id}") == (200, {"ok": True})
    missing = (404, {"ok": False, "error": "no such match"})
    assert call(api, "GET", f"/api/matches/{match_id}") == missing
    not_found = (404, {"ok": False, "error": "not found"})
    assert call(api, "GET", "/api/nope") == not_found
    assert call(api, "GET", f"/api/matches/{match_id}/nope") == not_found
    assert call(api, "GET", "/api/") == not_found
    not_allowed = (405, {"ok": False, "error": "method not allowed"})
    assert call(api, "PUT", "/api/health") == not_allowed
    assert call(api, "GET", f"/api/matches/{match_id}/ready") == not_allowed


def test_static_files(api: Api) -> None:
    script = "text/javascript; charset=utf-8"
    expected = {
        "/": "text/html; charset=utf-8",
        "/index.html": "text/html; charset=utf-8",
        "/app.js": script,
        "/logic.js": script,
        "/art.js": script,
        "/dom.js": script,
        "/figures.js": script,
        "/models.js": script,
        "/studio.js": script,
        "/pieces.js": script,
        "/scene.js": script,
        "/arena.js": script,
        "/battle.js": script,
        "/style.css": "text/css; charset=utf-8",
        "/favicon.svg": "image/svg+xml",
    }
    assert {path: kind for path, (_, kind) in STATIC.items()} == expected
    for path, content_type in expected.items():
        response = api.handle("GET", path)
        assert (int(response.status), response.content_type) == (200, content_type)
        assert response.body
    packaged = {entry.name for entry in files("tft").joinpath("web").iterdir() if entry.is_file()}
    assert {name for name, _ in STATIC.values()} == packaged
    assert api.handle("GET", "/?seed=3").status == 200
    page = api.handle("GET", "/").body.decode("utf-8")
    assert f"<title>{GAME_NAME}</title>" in page
    assert f'class="brand">{GAME_NAME}</h1>' in page
    assert api.handle("GET", "/../pyproject.toml").status == 404
    assert api.handle("GET", "/nope.js").status == 404
    assert api.handle("POST", "/app.js").status == 405


def keys_missing_from(script: str, names: list[str]) -> list[str]:
    """Return the ``names`` that are not keys of a table in the client script ``script``."""
    return [
        name
        for name in names
        if not re.search(rf'^  "?{re.escape(name)}"?: \[', script, flags=re.MULTILINE)
    ]


def test_the_art_covers_the_roster_the_traits_and_the_components(api: Api) -> None:
    art = api.handle("GET", "/art.js").body.decode("utf-8")
    names = [champion.name for champion in CHAMPIONS]
    names += list(TRAITS)
    names += [str(component) for component in Component]
    assert keys_missing_from(art, names) == []
    assert keys_missing_from(art, ["Nobody"]) == ["Nobody"]


def test_every_champion_has_a_3d_figure(api: Api) -> None:
    models = api.handle("GET", "/models.js").body.decode("utf-8")
    assert keys_missing_from(models, [champion.name for champion in CHAMPIONS]) == []


# The lobby --------------------------------------------------------------------


def test_the_lobby_evicts_finished_matches_first_then_the_least_recently_used() -> None:
    lobby = Lobby(SHORT, max_matches=2)
    first = lobby.create(1, 1, market=False, spectate=True)
    second = lobby.create(2, 1, market=False, spectate=True)
    _ = second.game.run()
    third = lobby.create(3, 1, market=False, spectate=True)
    assert set(lobby.matches) == {first.id, third.id}
    _ = lobby.get(first.id)
    fourth = lobby.create(4, 1, market=False, spectate=True)
    assert set(lobby.matches) == {first.id, fourth.id}
    assert [card["id"] for card in lobby.cards()] == [fourth.id, first.id]
    lobby.remove("unknown")
    with pytest.raises(ApiError, match="no such match"):
        lobby.get(third.id)


def test_the_lobby_validates_its_arguments() -> None:
    with pytest.raises(ValueError, match="max_matches"):
        Lobby(max_matches=0)
    with pytest.raises(ValueError, match="a slice of 61 bars does not fit the pack's 60 dates"):
        Lobby(Rules(stages=1, slice_bars=61))
    with pytest.raises(ValueError, match="need 10 players, the server seats at most 8"):
        Lobby(Rules(stages=1, lobby_size=12, min_players=10))
    lobby = Lobby(SHORT)
    for bots in (0, 8):
        with pytest.raises(ValueError, match="bots must be 1 to 7"):
            lobby.create(1, bots, market=True, spectate=False)
    assert json_response(200, {"a": 1}) == Response(200, b'{"a": 1}', JSON)


# Over HTTP --------------------------------------------------------------------


@pytest.fixture
def server() -> Iterator[GameServer]:
    game_server = create_server("127.0.0.1", 0, lobby=Lobby(SHORT))
    thread = threading.Thread(target=game_server.serve_forever, daemon=True)
    thread.start()
    yield game_server
    game_server.shutdown()
    game_server.server_close()
    thread.join(timeout=5)


def fetch(
    server: GameServer,
    method: str,
    path: str,
    body: bytes | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    request = urllib.request.Request(  # noqa: S310 - a local test server
        server.url.rstrip("/") + path, data=body, method=method, headers=headers or {}
    )
    try:
        with opener.open(request, timeout=10) as response:
            return response.status, dict(response.headers), response.read()
    except urllib.error.HTTPError as error:
        with error:
            return error.code, dict(error.headers), error.read()


def test_http_round_trip_with_security_headers(server: GameServer) -> None:
    assert server.url.startswith("http://127.0.0.1:")
    status, headers, body = fetch(server, "GET", "/api/health")
    assert (status, json.loads(body)["status"]) == (200, "ok")
    assert headers["Content-Type"] == JSON
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["Cache-Control"] == "no-store"
    policy = headers["Content-Security-Policy"]
    assert "default-src 'self'" in policy
    assert "img-src 'self' data: blob:" in policy
    assert "unsafe" not in policy
    assert headers["Referrer-Policy"] == "no-referrer"
    status, headers, body = fetch(server, "GET", "/")
    assert status == 200
    assert headers["Content-Type"] == "text/html; charset=utf-8"
    payload = json.dumps({"seed": 3, "bots": 1}).encode()
    status, _, body = fetch(server, "POST", "/api/matches", payload, {"Content-Type": JSON})
    assert status == 201
    match_id = json.loads(body)["state"]["id"]
    ready = f"/api/matches/{match_id}/ready"
    assert fetch(server, "POST", ready, b"", {})[0] == 415
    status, _, body = fetch(server, "POST", ready, b"", {"Content-Type": JSON})
    assert (status, json.loads(body)["state"]["round"]["label"]) == (200, "1-2")
    status, _, body = fetch(server, "DELETE", f"/api/matches/{match_id}")
    assert (status, json.loads(body)) == (200, {"ok": True})


def test_http_rejects_oversized_and_malformed_bodies(server: GameServer) -> None:
    big = b"x" * (MAX_BODY + 1)
    status, _, body = fetch(server, "POST", "/api/matches", big, {"Content-Type": JSON})
    assert (status, json.loads(body)["error"]) == (413, "the request body is too large")
    status, _, body = fetch(server, "POST", "/api/matches", b"{", {"Content-Type": JSON})
    assert (status, json.loads(body)["error"]) == (400, "the request body must be a JSON object")
    status, _, body = fetch(server, "GET", "/api/health", None, {"Content-Length": "abc"})
    assert (status, json.loads(body)["error"]) == (400, "bad Content-Length")


def test_http_hides_unexpected_errors_and_logs_them(
    server: GameServer, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def boom(*_args: object, **_kwargs: object) -> Response:
        message = "secret detail"
        raise RuntimeError(message)

    monkeypatch.setattr(server.api, "handle", boom)
    with caplog.at_level(logging.ERROR, logger="tft.server"):
        status, _, body = fetch(server, "GET", "/api/health")
    assert status == 500
    assert json.loads(body) == {"ok": False, "error": "internal error"}
    assert b"secret" not in body
    # The person who runs the server gets the whole story, also on a quiet server.
    record = next(record for record in caplog.records if record.name == "tft.server")
    assert record.getMessage() == "unhandled error while answering a GET request"
    assert record.exc_info is not None
    assert "secret detail" in str(record.exc_info[1])


def test_a_broken_connection_is_logged_without_the_client_address(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def broken(_handler: RequestHandler) -> None:
        raise OSError(errno.ENOBUFS, "No buffer space available")

    monkeypatch.setattr(RequestHandler, "handle_one_request", broken)
    game_server = create_server("127.0.0.1", 0, lobby=Lobby(SHORT))
    ours, theirs = socket.socketpair()
    try:
        with caplog.at_level(logging.ERROR, logger="tft.server"):
            # The path every handler thread takes: an error that escapes the handler ends here.
            game_server.process_request_thread(ours, ("203.0.113.7", 50123))
    finally:
        theirs.close()
        game_server.server_close()
    printed = capsys.readouterr()
    # The standard library would print the address with the traceback, also on a quiet server.
    assert "203.0.113.7" not in printed.out + printed.err + caplog.text
    record = next(record for record in caplog.records if record.name == "tft.server")
    assert record.getMessage() == "unhandled error while serving a connection"
    assert record.exc_info is not None
    assert isinstance(record.exc_info[1], OSError)


def test_check_source_and_host_name() -> None:
    assert host_name("LocalHost:8000") == "localhost"
    assert host_name(" 127.0.0.1 ") == "127.0.0.1"
    assert host_name("[::1]:8000") == "[::1]"
    assert host_name("") == ""
    assert [is_address(name) for name in ("127.0.0.1", "[::1]", "::1", "192.168.1.20")] == [
        True
    ] * 4
    assert [is_address(name) for name in ("localhost", "evil.example", "", "1.2.3")] == [False] * 4
    # The server answers to localhost and to plain addresses, on whatever address it listens.
    for host in ("localhost:8000", "127.0.0.1:8000", "[::1]:8000", "192.168.1.20:8000"):
        check_source("GET", host, None)
        check_source("POST", host, f"http://{host}")
        check_source("DELETE", host, f"https://{host}")
    # A page that points its own name at this machine gives itself away, also with its own origin.
    for host in ("evil.example", "evil.example:8000", "", "127.0.0.1.evil.example"):
        with pytest.raises(ApiError, match="does not answer to that name") as rebound:
            check_source("GET", host, None)
        assert rebound.value.status == 403
        with pytest.raises(ApiError, match="does not answer to that name"):
            check_source("POST", host, f"http://{host}")
    # A request that changes something must not come from another site's page.
    for origin in ("http://evil.example", "null", "http://127.0.0.1:9", "ftp://127.0.0.1:8000"):
        with pytest.raises(ApiError, match="another site") as foreign:
            check_source("POST", "127.0.0.1:8000", origin)
        assert foreign.value.status == 403
    # A read changes nothing, and the browser keeps its answer from the other site.
    check_source("GET", "127.0.0.1:8000", "http://evil.example")


def test_check_source_with_names_the_server_was_told_to_allow() -> None:
    allowed = frozenset({"game.example", "supercom"})
    check_source("GET", "Game.Example", None, allowed)
    check_source("GET", "supercom:8000", None, allowed)
    check_source("POST", "game.example", "https://game.example", allowed)
    # Behind a proxy that rewrites the Host, the browser still sends the public origin.
    check_source("POST", "127.0.0.1:8000", "https://game.example", allowed)
    check_source("POST", "127.0.0.1:8000", "http://supercom:8000", allowed)
    with pytest.raises(ApiError, match="does not answer to that name"):
        check_source("GET", "other.example", None, allowed)
    for origin in ("https://other.example", "https://game.example.evil.test", "ftp://game.example"):
        with pytest.raises(ApiError, match="another site"):
            check_source("POST", "127.0.0.1:8000", origin, allowed)


def test_http_refuses_what_another_site_sends(server: GameServer) -> None:
    own = server.url.rstrip("/")
    port = int(server.server_address[1])
    payload = json.dumps({"seed": 3, "bots": 1}).encode()
    for origin in ("http://evil.example", "null"):
        headers = {"Content-Type": JSON, "Origin": origin}
        status, _, body = fetch(server, "POST", "/api/matches", payload, headers)
        assert (status, json.loads(body)["error"]) == (
            403,
            "requests from another site are refused",
        )
    # The form another site can post without asking has no JSON type.
    form = {"Content-Type": "application/x-www-form-urlencoded"}
    assert fetch(server, "POST", "/api/matches", b"", form)[0] == 415
    status, _, body = fetch(
        server, "POST", "/api/matches", payload, {"Content-Type": JSON, "Origin": own}
    )
    assert status == 201
    match_id = json.loads(body)["state"]["id"]
    foreign = {"Origin": "http://evil.example"}
    assert fetch(server, "DELETE", f"/api/matches/{match_id}", None, foreign)[0] == 403
    # A page that points its own name at this machine gives itself away in the Host header.
    status, _, body = fetch(server, "GET", "/api/matches", None, {"Host": f"evil.example:{port}"})
    assert (status, json.loads(body)["error"]) == (403, "this server does not answer to that name")
    status, _, body = fetch(server, "GET", "/api/matches", None, {"Host": f"localhost:{port}"})
    assert (status, len(json.loads(body)["matches"])) == (200, 1)


def serving(game_server: GameServer) -> threading.Thread:
    """Start serving in the background and return the thread to join after shutdown."""
    thread = threading.Thread(target=game_server.serve_forever, daemon=True)
    thread.start()
    return thread


def test_a_server_for_the_network_still_refuses_a_rebound_name() -> None:
    shared = create_server("0.0.0.0", 0, lobby=Lobby(SHORT))  # noqa: S104 - the case under test
    thread = serving(shared)
    port = int(shared.server_address[1])
    try:
        # It says where it can be opened, not the address it listens on.
        assert shared.url == f"http://127.0.0.1:{port}/"
        assert fetch(shared, "GET", "/api/health")[0] == 200
        payload = json.dumps({"seed": 3, "bots": 1}).encode()
        rebound = {"Host": f"evil.example:{port}", "Origin": f"http://evil.example:{port}"}
        status, _, body = fetch(
            shared, "POST", "/api/matches", payload, {"Content-Type": JSON, **rebound}
        )
        assert (status, json.loads(body)["error"]) == (
            403,
            "this server does not answer to that name",
        )
        assert (
            fetch(shared, "GET", "/api/matches", None, {"Host": f"evil.example:{port}"})[0] == 403
        )
        assert json.loads(fetch(shared, "GET", "/api/matches")[2])["matches"] == []
    finally:
        shared.shutdown()
        shared.server_close()
        thread.join(timeout=5)


def test_a_server_answers_to_the_names_it_was_told_to_allow() -> None:
    named = create_server("127.0.0.1", 0, lobby=Lobby(SHORT), allowed_hosts=["Game.Example "])
    thread = serving(named)
    try:
        assert fetch(named, "GET", "/api/health", None, {"Host": "game.example"})[0] == 200
        assert fetch(named, "GET", "/api/health", None, {"Host": "other.example"})[0] == 403
        # A proxy in front rewrote the Host; the browser's origin is the public name.
        payload = json.dumps({"seed": 3, "bots": 1}).encode()
        headers = {"Content-Type": JSON, "Origin": "https://game.example"}
        assert fetch(named, "POST", "/api/matches", payload, headers)[0] == 201
        headers["Origin"] = "https://other.example"
        assert fetch(named, "POST", "/api/matches", payload, headers)[0] == 403
    finally:
        named.shutdown()
        named.server_close()
        thread.join(timeout=5)


def test_a_server_listens_on_an_ipv6_address() -> None:
    try:
        modern = create_server("::1", 0, lobby=Lobby(SHORT))
    except OSError:
        pytest.skip("this machine has no IPv6 loopback")
    thread = serving(modern)
    try:
        port = int(modern.server_address[1])
        assert modern.url == f"http://[::1]:{port}/"
        status, headers, body = fetch(modern, "GET", "/api/health")
        assert (status, json.loads(body)["status"]) == (200, "ok")
        assert headers["X-Content-Type-Options"] == "nosniff"
    finally:
        modern.shutdown()
        modern.server_close()
        thread.join(timeout=5)


def test_a_round_takes_a_limited_number_of_actions(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(server_module, "MAX_ROUND_ACTIONS", 3)
    state = new_match(api)
    path = f"/api/matches/{state['id']}/actions"
    slot = next(slot for slot, card in enumerate(state["seat"]["shop"]) if card is not None)
    assert call(api, "POST", path, {"kind": "buy", "args": [slot]})[0] == 200
    unit = call(api, "GET", f"/api/matches/{state['id']}")[1]["state"]["seat"]["bench"][0]["index"]
    assert call(api, "POST", path, {"kind": "field", "args": [unit, 0, 0]})[0] == 200
    assert call(api, "POST", path, {"kind": "move", "args": [unit, 0, 1]})[0] == 200
    status, data = call(api, "POST", path, {"kind": "move", "args": [unit, 0, 2]})
    assert (status, data["error"]) == (409, "too many actions this round: press Fight")
    # The fight is still open to the player, and the next round starts from nothing.
    assert call(api, "POST", f"/api/matches/{state['id']}/ready")[0] == 200
    assert call(api, "POST", path, {"kind": "move", "args": [unit, 0, 2]})[0] == 200


def exchange(port: int, request: bytes, *, late: bytes = b"") -> bytes:
    """Send raw bytes to a local server and return everything it answers before it hangs up.

    ``late`` is sent half a second after ``request``, when the server has answered it.
    """
    with socket.create_connection(("127.0.0.1", port), timeout=5) as raw:
        raw.sendall(request)
        if late:
            time.sleep(0.5)
            raw.sendall(late)
        chunks = []
        while chunk := raw.recv(4096):
            chunks.append(chunk)
    return b"".join(chunks)


def test_http_answers_every_method_in_its_own_shape(server: GameServer) -> None:
    port = int(server.server_address[1])
    status, headers, body = fetch(server, "HEAD", "/")
    assert (status, body) == (200, b"")
    assert int(headers["Content-Length"]) > 0
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["Server"] == "tft"
    status, headers, body = fetch(server, "PUT", "/api/health", b"{}", {"Content-Type": JSON})
    assert (status, json.loads(body)) == (501, {"ok": False, "error": "not implemented"})
    assert headers["Content-Type"] == JSON
    assert headers["Content-Security-Policy"].startswith("default-src 'self'")
    assert fetch(server, "HEAD", "/api/nowhere")[::2] == (404, b"")
    # What the standard library rejects by itself is answered the same way and never repeated.
    answer = exchange(port, b"<svg/onload=alert(1)> / HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
    head, _, body = answer.partition(b"\r\n\r\n")
    assert head.startswith(b"HTTP/1.0 501 ")
    assert b"X-Content-Type-Options: nosniff" in head
    assert json.loads(body) == {"ok": False, "error": "not implemented"}
    assert b"svg" not in answer
    # A line that is no request at all: before Python 3.13 the standard library answers it as
    # HTTP/0.9, the body alone; since then with a status line and the headers.
    answer = exchange(port, b"NONSENSE\r\n\r\n")
    head, _, body = answer.rpartition(b"\r\n\r\n")
    assert json.loads(body) == {"ok": False, "error": "bad request"}
    assert head == b"" or head.startswith(b"HTTP/1.0 400 ")
    assert head == b"" or b"Content-Security-Policy: default-src 'self'" in head
    assert b"NONSENSE" not in answer


def test_http_wants_a_length_with_a_body(server: GameServer) -> None:
    connection = http.client.HTTPConnection("127.0.0.1", int(server.server_address[1]), timeout=5)
    try:
        connection.putrequest("POST", "/api/matches")
        connection.putheader("Content-Type", JSON)
        connection.putheader("Transfer-Encoding", "chunked")
        connection.endheaders()
        connection.send(b"0\r\n\r\n")
        response = connection.getresponse()
        error = json.loads(response.read())["error"]
    finally:
        connection.close()
    assert (response.status, error) == (411, "send the body with a Content-Length")
    assert json.loads(fetch(server, "GET", "/api/matches")[2])["matches"] == []


def test_http_gives_a_whole_request_a_limited_time(monkeypatch: pytest.MonkeyPatch) -> None:
    # Every byte arrives well within the socket's own timeout; the request as a whole is too slow.
    monkeypatch.setattr(RequestHandler, "timeout", 5)
    monkeypatch.setattr(RequestHandler, "deadline", 0.4)
    slow = create_server("127.0.0.1", 0, lobby=Lobby(SHORT))
    thread = serving(slow)
    started = time.monotonic()
    try:
        with socket.create_connection(("127.0.0.1", int(slow.server_address[1])), timeout=5) as raw:
            answer = b""
            try:
                for byte in b"GET /api/health HTTP/1.1\r\nHost: 127.0.0.1\r\nX-Slow: yes":
                    raw.sendall(bytes([byte]))
                    time.sleep(0.05)
                answer = raw.recv(64)
            except OSError:
                answer = b""
        assert answer == b""
        assert time.monotonic() - started < 4
        assert fetch(slow, "GET", "/api/health")[0] == 200
    finally:
        slow.shutdown()
        slow.server_close()
        thread.join(timeout=5)


def test_http_answers_a_refused_upload_instead_of_breaking_it_off(server: GameServer) -> None:
    large = b"x" * (600 * 1024)
    status, _, body = fetch(server, "POST", "/api/matches", large, {"Content-Type": JSON})
    assert (status, json.loads(body)["error"]) == (413, "the request body is too large")
    headers = {"Content-Type": JSON, "Origin": "http://evil.example"}
    status, _, body = fetch(server, "POST", "/api/matches", large, headers)
    assert (status, json.loads(body)["error"]) == (403, "requests from another site are refused")
    assert json.loads(fetch(server, "GET", "/api/matches")[2])["matches"] == []


@pytest.mark.parametrize(
    ("head", "body", "status", "error"),
    [
        (
            b"PUT /api/health HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 2\r\n\r\n",
            b"{}",
            501,
            "not implemented",
        ),
        (
            (
                b"POST /api/matches HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Content-Type: application/json\r\nTransfer-Encoding: chunked\r\n\r\n"
            ),
            b"0\r\n\r\n",
            411,
            "send the body with a Content-Length",
        ),
    ],
)
def test_an_answer_given_before_the_body_arrives_still_reaches_the_client(
    server: GameServer, head: bytes, body: bytes, status: int, error: str
) -> None:
    # The server answers these from their headers alone. Python's HTTP clients send the body
    # in a write of its own; if it reaches a connection the server has closed, the server's
    # system answers it with a reset, and on Windows a reset throws away the answer the
    # client has not read yet. Here the body comes once the server has answered.
    answer = exchange(int(server.server_address[1]), head, late=body)
    response_head, _, response_body = answer.partition(b"\r\n\r\n")
    assert response_head.startswith(f"HTTP/1.0 {status} ".encode())
    assert json.loads(response_body) == {"ok": False, "error": error}


def test_a_reader_whose_time_is_up_reads_nothing() -> None:
    ours, theirs = socket.socketpair()
    with ours, theirs:
        theirs.sendall(b"too late")
        reader = server_module.DeadlineReader(ours, 0, 5)
        with pytest.raises(TimeoutError, match="the request took too long"):
            reader.readinto(bytearray(8))


def test_linger_reads_what_is_left_until_the_client_closes() -> None:
    ours, theirs = socket.socketpair()
    with ours, theirs:
        theirs.sendall(b"a body the server never read")
        theirs.shutdown(socket.SHUT_WR)
        started = time.monotonic()
        linger(ours)
        assert time.monotonic() - started < 1
        assert theirs.recv(1) == b""  # the server's side is shut: the answer is complete


def test_linger_gives_up_on_a_client_that_stays(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(server_module, "LINGER_SECONDS", 0.2)
    ours, theirs = socket.socketpair()
    with ours, theirs:
        started = time.monotonic()
        linger(ours)  # the client neither sends nor closes
        assert 0.1 < time.monotonic() - started < 2


def test_linger_reads_no_more_than_its_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(server_module, "DRAIN_LIMIT", 0)
    ours, theirs = socket.socketpair()
    with ours, theirs:
        theirs.sendall(b"more than the limit")
        started = time.monotonic()
        linger(ours)  # one read, then it stops although the client is still there
        assert time.monotonic() - started < 1


def test_linger_takes_a_client_that_has_gone_in_its_stride() -> None:
    ours, theirs = socket.socketpair()
    theirs.close()
    ours.close()
    linger(ours)  # every call on a closed socket fails, and none of it escapes


def test_a_client_that_resets_the_connection_leaves_no_traceback(
    server: GameServer, capfd: pytest.CaptureFixture[str]
) -> None:
    linger = struct.pack("ii", 1, 0)
    for _ in range(3):
        raw = socket.create_connection(("127.0.0.1", int(server.server_address[1])), timeout=5)
        raw.sendall(b"GET /api/he")
        raw.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, linger)
        raw.close()
    # The server has dealt with them by the time it answers the next requests.
    for _ in range(3):
        assert fetch(server, "GET", "/api/health")[0] == 200
    time.sleep(0.2)
    assert "Traceback" not in capfd.readouterr().err


def test_http_drops_a_connection_that_stays_silent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(RequestHandler, "timeout", 0.2)
    quiet = create_server("127.0.0.1", 0, lobby=Lobby(SHORT))
    port = int(quiet.server_address[1])
    thread = threading.Thread(target=quiet.serve_forever, daemon=True)
    thread.start()
    try:
        assert exchange(port, b"") == b""
        # A body that stops half-way gets no answer either: there is nobody left to read it.
        head = b"POST /api/matches HTTP/1.1\r\nHost: 127.0.0.1\r\n"
        half = head + b"Content-Type: application/json\r\nContent-Length: 10\r\n\r\n{"
        assert exchange(port, half) == b""
        assert json.loads(fetch(quiet, "GET", "/api/matches")[2])["matches"] == []
    finally:
        quiet.shutdown()
        quiet.server_close()
        thread.join(timeout=5)


def test_a_client_that_has_left_is_not_an_error(server: GameServer) -> None:
    class Gone(io.BytesIO):
        def write(self, _data: Any, /) -> int:
            raise BrokenPipeError

    handler = RequestHandler.__new__(RequestHandler)
    handler.server = server
    handler.request_version = "HTTP/1.1"
    handler.requestline = "GET / HTTP/1.1"
    handler.client_address = ("127.0.0.1", 1)
    handler.command = "GET"
    handler.close_connection = False
    handler.wfile = Gone()
    with socket.socket() as unused:
        handler.connection = unused
        handler.send(json_response(200, {"ok": True}))
    assert handler.close_connection is True


def test_verbose_servers_log_requests(capfd: pytest.CaptureFixture[str]) -> None:
    loud = create_server("127.0.0.1", 0, lobby=Lobby(SHORT), verbose=True)
    thread = threading.Thread(target=loud.serve_forever, daemon=True)
    thread.start()
    try:
        assert fetch(loud, "GET", "/api/health")[0] == 200
    finally:
        loud.shutdown()
        loud.server_close()
        thread.join(timeout=5)
    assert "GET /api/health" in capfd.readouterr().err


# Playtest timing -----------------------------------------------------------------


def playtest_api(path: Path, *readings: float, rules: Rules = SHORT) -> Api:
    """An API whose lobby times its seated matches on a clock that gives exactly ``readings``."""
    log = PlaytestLog(path, clock=iter(readings).__next__, now=lambda: NOW)
    return Api(Lobby(rules, playtest=log))


def records(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="ascii").splitlines()]


def test_a_playtest_server_times_every_round_of_a_seated_match(tmp_path: Path) -> None:
    path = tmp_path / "T03.jsonl"
    api = playtest_api(path, 100.0, 130.0, 142.5, 150.0)
    match_id = new_match(api, bots=7)["id"]
    statuses = [
        call(api, "POST", f"/api/matches/{match_id}/actions", {"kind": kind, "args": [arg]})[0]
        for kind, arg in (("buy", 0), ("field", 0), ("field", 9))
    ]
    assert statuses == [200, 200, 400]
    for _ in range(SHORT.max_rounds):
        _ = call(api, "POST", f"/api/matches/{match_id}/ready")
    start, *rounds = records(path)
    assert start == {
        "format": 1,
        "kind": "match",
        "tester": "T03",
        "match": match_id,
        "at": "2027-01-12T14:03Z",
        "version": __version__,
        "rules": SHORT.digest(),
        "pack": "starter",
        "bots": 7,
        "bots_max": 7,
    }
    assert [(r["round"], r["seconds"], r["actions"]) for r in rounds] == [
        ("1-1", 30.0, {"buy": 1, "field": 1}),
        ("1-2", 12.5, {}),
        ("1-3", 7.5, {}),
    ]
    replay = call(api, "GET", f"/api/matches/{match_id}/replay")[1]["replay"]
    assert [r["place"] for r in rounds] == [None, None, replay["result"].index("you") + 1]


def test_only_seated_matches_are_timed_and_a_refused_fight_is_not(tmp_path: Path) -> None:
    path = tmp_path / "T03.jsonl"
    api = playtest_api(path, 1.0, 2.0, 3.0, 4.0)
    bots_only = new_match(api, spectate=True)["id"]
    _ = call(api, "POST", f"/api/matches/{bots_only}/step")
    assert not path.exists()
    match_id = new_match(api)["id"]
    for _ in range(SHORT.max_rounds):
        _ = call(api, "POST", f"/api/matches/{match_id}/ready")
    assert call(api, "POST", f"/api/matches/{match_id}/ready")[0] == 409
    assert len(records(path)) == 1 + SHORT.max_rounds


def test_a_seat_knocked_out_early_gets_its_place_and_the_bots_are_not_timed(
    tmp_path: Path,
) -> None:
    path = tmp_path / "T03.jsonl"
    rules = Rules(stages=3, starting_health=3)
    api = playtest_api(path, *(float(second) for second in range(0, 300, 10)), rules=rules)
    match_id = new_match(api, bots=3)["id"]
    state: dict[str, Any] = {"phase": "planning"}
    for _ in range(rules.max_rounds):
        state = call(api, "POST", f"/api/matches/{match_id}/ready")[1]["state"]
        if state["phase"] == "finished":
            break
    assert state["phase"] == "finished"
    rounds = records(path)[1:]
    assert state["seat"]["alive"] is False
    assert [r["place"] for r in rounds[:-1]] == [None] * (len(rounds) - 1)
    assert rounds[-1]["place"] == state["placements"].index("you") + 1
    assert len(rounds) < state["rounds_played"]


def test_timing_changes_nothing_a_client_sees(tmp_path: Path) -> None:
    timed = playtest_api(tmp_path / "T03.jsonl", *(float(second) for second in range(10)))
    plain = Api(Lobby(SHORT))
    answers: list[list[Any]] = [[], []]
    for api, seen in zip((timed, plain), answers, strict=True):
        state = new_match(api)
        match_id = state.pop("id")
        seen.append(state)
        _ = call(api, "POST", f"/api/matches/{match_id}/actions", {"kind": "buy", "args": [0]})
        for _ in range(SHORT.max_rounds):
            status, data = call(api, "POST", f"/api/matches/{match_id}/ready")
            data["state"].pop("id")
            seen.append((status, data))
        seen.append(call(api, "GET", f"/api/matches/{match_id}/replay"))
    assert answers[0] == answers[1]
    assert "T03" not in json.dumps(answers[0])


def test_a_round_is_timed_once_the_next_is_open_and_told_outside_every_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    events: list[str] = []
    held: list[tuple[bool, bool]] = []
    open_round = Game.start_round

    def start_round(game: Game) -> RoundId:
        events.append("open")
        return open_round(game)

    def clock() -> float:
        events.append("clock")
        return float(len(events))

    def notify(message: str) -> None:
        del message
        held.append((lobby.lock.locked(), log.lock.locked()))

    monkeypatch.setattr(Game, "start_round", start_round)
    log = PlaytestLog(tmp_path / "T03.jsonl", clock=clock, now=lambda: NOW, notify_owner=notify)
    lobby = Lobby(SHORT, playtest=log)
    api = Api(lobby)
    match_id = new_match(api)["id"]
    for _ in range(SHORT.max_rounds):
        assert call(api, "POST", f"/api/matches/{match_id}/ready")[0] == 200
    # A round's clock starts once the engine has opened it and stops once the engine has
    # opened the next, just before the Fight is answered; the last Fight opens none.
    assert events == ["open", "clock"] * SHORT.max_rounds + ["clock"]
    # File and terminal output never happen under the lobby's lock or the log's lock.
    assert held == [(False, False)] * (1 + SHORT.max_rounds)
