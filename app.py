from __future__ import annotations

import os
import threading
import time
from collections import OrderedDict

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request

load_dotenv()

from engine import Game  # noqa: E402
from providers import (DEFAULT_EFFORT, DEFAULTS, EFFORTS, MODELS, PROVIDER_NAMES,  # noqa: E402
                       ProviderError, choose_move, provider_ready, resolve_player)

app = Flask(__name__)
app.config["TEMPLATES_AUTO_RELOAD"] = True

MAX_GAMES = 20
GAMES: "OrderedDict[str, Game]" = OrderedDict()
LOCKS: dict[str, threading.Lock] = {}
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
        "models": [{"key": key, "label": m["label"], "provider": m["provider"]}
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
    with REGISTRY_LOCK:
        GAMES[game.id] = game
        LOCKS[game.id] = threading.Lock()
        while len(GAMES) > MAX_GAMES:
            old_id, _ = GAMES.popitem(last=False)
            LOCKS.pop(old_id, None)
    return jsonify({"game": game.public_state()})


@app.get("/api/games/<game_id>")
def get_game(game_id: str):
    game = _get_game(game_id)
    if game is None:
        return jsonify({"error": "That game no longer exists."}), 404
    return jsonify({"game": game.public_state()})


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
        started = time.perf_counter()
        note = problem = None
        if data.get("autoplay"):
            # The person watching chose to skip a failing model call for this turn.
            decision, note = game.auto_decision(seat), "autoplay"
        else:
            try:
                decision = choose_move(game, seat)
            except ProviderError as error:
                return jsonify({"error": str(error), "seat": seat}), 502
            # An illegal answer gets one second try, told what was wrong, as a human
            # player would be. If that fails too, the engine plays a legal move instead.
            problem = game.problem(decision)
            if problem and game.players[seat]["meta"]["provider"] != "bot":
                game.players[seat]["stats"]["retries"] += 1
                try:
                    decision = choose_move(game, seat, feedback=problem)
                except ProviderError:
                    pass
        event = game.apply(decision, time.perf_counter() - started, note)
        event["retry"] = problem
        return jsonify({"event": event, "game": game.public_state(with_history=False)})
    finally:
        lock.release()


if __name__ == "__main__":
    app.run(debug=os.getenv("FLASK_DEBUG") == "1", port=int(os.getenv("PORT", "5001")), threaded=True)
