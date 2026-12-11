from __future__ import annotations

import json
import os
import threading
import time
from collections import OrderedDict

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request

load_dotenv()

from engine import Game  # noqa: E402
import gamelog  # noqa: E402
from gamelog import GameLog, start_log, table_snapshot  # noqa: E402
from providers import (DEFAULT_EFFORT, DEFAULTS, EFFORTS, MODELS, MOVE_SCHEMA,  # noqa: E402
                       PROVIDER_NAMES, SYSTEM_PROMPT, ProviderError, choose_move,
                       provider_ready, resolve_player)

app = Flask(__name__)
app.config["TEMPLATES_AUTO_RELOAD"] = True

MAX_GAMES = 20
GAMES: "OrderedDict[str, Game]" = OrderedDict()
LOCKS: dict[str, threading.Lock] = {}
LOGS: dict[str, GameLog] = {}
REGISTRY_LOCK = threading.Lock()


def _get_game(game_id: str) -> Game | None:
    with REGISTRY_LOCK:
        return GAMES.get(game_id)


@app.route("/")
def index():
    return render_template("index.html")


@app.get("/api/config")
def config():
    ready = provider_ready()
    return jsonify({
        "models": [{"key": key, "label": m["label"], "provider": m["provider"], "efforts": m["efforts"]}
                   for key, m in MODELS.items()],
        "providers": [{"key": key, "name": name, "ready": ready[key]}
                      for key, name in PROVIDER_NAMES.items()],
        "defaults": DEFAULTS,
        "efforts": list(EFFORTS),
        "default_effort": DEFAULT_EFFORT,
    })


@app.post("/api/games")
def create_game():
    data = request.get_json(silent=True) or {}
    choices = data.get("players")
    if not isinstance(choices, list) or len(choices) != 2:
        return jsonify({"error": "Choose exactly two players."}), 400
    try:
        players = [resolve_player(choice or {}) for choice in choices]
    except ValueError as error:
        return jsonify({"error": str(error)}), 400

    if players[0]["label"] == players[1]["label"]:
        players[0]["label"] += " (1)"
        players[1]["label"] += " (2)"

    game = Game(players, starter=1 if data.get("starter") == 1 else 0)
    log = start_log(game, SYSTEM_PROMPT, MOVE_SCHEMA)
    _register(game, log)
    return jsonify({"game": _state(game)})


def _state(game: Game, with_history: bool = True) -> dict:
    state = game.public_state(with_history)
    log = LOGS.get(game.id)
    state["log_file"] = log.relative_path if log else None
    state["replay_of"] = getattr(game, "replay_of", None)
    return state


def _register(game: Game, log: GameLog | None) -> None:
    with REGISTRY_LOCK:
        GAMES[game.id] = game
        LOCKS[game.id] = threading.Lock()
        if log:
            LOGS[game.id] = log
        while len(GAMES) > MAX_GAMES:
            old_id, _ = GAMES.popitem(last=False)
            LOCKS.pop(old_id, None)
            LOGS.pop(old_id, None)


def _log_files() -> list:
    return sorted(gamelog.LOG_DIR.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)


@app.get("/api/logs")
def list_logs():
    return jsonify({"logs": [p.name for p in _log_files()]})


@app.post("/api/replays")
def create_replay():
    """Play back a logged game move by move, without calling any model."""
    data = request.get_json(silent=True) or {}
    files = {p.name: p for p in _log_files()}
    name = data.get("log") or next(iter(files), None)
    if name not in files:  # only files listed in logs/, never an arbitrary path
        return jsonify({"error": "That log file was not found in logs/."}), 404
    records = [json.loads(line) for line in files[name].read_text().splitlines() if line.strip()]
    start = next((r for r in records if r["type"] == "game_start"), None)
    if start is None:
        return jsonify({"error": "That log has no game_start record."}), 400
    game = Game.from_log(start, [r["event"] for r in records if r["type"] == "move"])
    game.replay_of = name
    _register(game, None)
    return jsonify({"game": _state(game)})


@app.get("/api/games/<game_id>")
def get_game(game_id: str):
    game = _get_game(game_id)
    if game is None:
        return jsonify({"error": "That game no longer exists."}), 404
    return jsonify({"game": _state(game)})


@app.post("/api/games/<game_id>/move")
def move(game_id: str):
    game = _get_game(game_id)
    if game is None:
        return jsonify({"error": "That game no longer exists."}), 404

    data = request.get_json(silent=True) or {}
    lock = LOCKS[game_id]
    if not lock.acquire(blocking=False):
        return jsonify({"error": "A move is already in progress."}), 409
    try:
        if game.over:
            return jsonify({"error": "The game is over."}), 409
        seat = game.current
        log = LOGS.get(game_id)
        attempts = []

        def record_call(record: dict) -> None:
            record["attempt"] = len(attempts) + 1
            attempts.append(record)
            if log:
                log.write("model_call", **record)

        started = time.perf_counter()
        note = problem = None
        if game.script is not None:
            # Replaying a log: apply the next recorded move, at roughly its recorded pace.
            if not game.script:
                return jsonify({"error": "The recorded game has no more moves."}), 409
            decision, elapsed = game.script.pop(0), game.script_elapsed.pop(0)
            time.sleep(min(elapsed, 1.2))
            event = game.apply(decision, elapsed)
            return jsonify({"event": event, "game": _state(game, with_history=False)})
        if data.get("autoplay"):
            # The person watching chose to skip a failing model call for this turn.
            decision, note = game.auto_decision(seat), "autoplay"
            if log:
                log.write("autoplay", seat=seat, turn=game.turn, decision=decision.__dict__)
        else:
            try:
                decision = choose_move(game, seat, log=record_call)
            except ProviderError as error:
                if log:
                    log.write("error", seat=seat, turn=game.turn, message=str(error))
                return jsonify({"error": str(error), "seat": seat}), 502
            # An illegal answer gets one second try, told what was wrong, as a human
            # player would be. If that fails too, the engine plays a legal move instead.
            problem = game.problem(decision)
            if problem and game.players[seat]["meta"]["provider"] != "bot":
                game.players[seat]["stats"]["retries"] += 1
                if log:
                    log.write("illegal_answer", seat=seat, turn=game.turn, problem=problem,
                              decision=decision.__dict__ | {"thinking": None})
                try:
                    decision = choose_move(game, seat, feedback=problem, log=record_call)
                except ProviderError as error:
                    if log:
                        log.write("error", seat=seat, turn=game.turn, message=str(error),
                                  during="retry")
        event = game.apply(decision, time.perf_counter() - started, note)
        event["retry"] = problem
        if log:
            log.write("move", event=event, model_calls=len(attempts), table=table_snapshot(game))
            if game.over:
                log.write("game_end", winner=game.winner, end_reason=game.end_reason,
                          turns=game.turn - 1,
                          players=[{"seat": p["seat"], "label": p["meta"]["label"],
                                    "cards_left": len(p["hand"]), "stats": p["stats"]}
                                   for p in game.players])
        return jsonify({"event": event, "game": _state(game, with_history=False)})
    finally:
        lock.release()


if __name__ == "__main__":
    app.run(debug=os.getenv("FLASK_DEBUG") == "1", port=int(os.getenv("PORT", "5001")), threaded=True)
