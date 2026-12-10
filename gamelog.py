"""Write a complete, append-only record of each game to logs/<game>.jsonl.

Every line is one JSON object with a "type":
- game_start: players, the deal, the opening card, the full shuffled draw pile,
  the system prompt and the answer schema
- model_call: one request to a model and what came back: the exact prompt,
  the request settings, the raw response, the parsed move, the reasoning the
  API returned, token usage, request id and timing (or the error)
- move: what the engine did with the answer, and the table right after it
- error / autoplay: a failed turn and how it was resolved
- game_end: the result and final statistics

API keys are never written: requests are logged from the settings we send,
not from the HTTP layer.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path

LOG_DIR = Path(os.getenv("UNO_LOG_DIR", Path(__file__).resolve().parent / "logs"))

# Opaque fields that only make sense to the API that produced them.
_DROP_KEYS = {"signature", "encrypted_content"}


def _clean(value):
    """Make a value JSON-safe and drop opaque blobs."""
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items() if k not in _DROP_KEYS}
    if isinstance(value, (list, tuple)):
        return [_clean(v) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _git_commit() -> str | None:
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=Path(__file__).parent,
                             capture_output=True, text=True, timeout=2)
        return out.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


class GameLog:
    def __init__(self, game, extra: dict | None = None):
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        names = "-vs-".join(re.sub(r"[^A-Za-z0-9.]+", "", p["meta"]["label"]) or "player"
                            for p in game.players)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        self.path = LOG_DIR / f"{stamp}_{names}_{game.id}.jsonl"
        self._lock = threading.Lock()
        self._started = time.perf_counter()
        self.write("game_start", **(extra or {}))

    @property
    def relative_path(self) -> str:
        try:
            return str(self.path.relative_to(Path(__file__).resolve().parent))
        except ValueError:
            return str(self.path)

    def write(self, kind: str, **data) -> None:
        record = {"type": kind, "time": datetime.now().isoformat(timespec="milliseconds"),
                  "elapsed_s": round(time.perf_counter() - self._started, 3), **_clean(data)}
        line = json.dumps(record, ensure_ascii=False)
        with self._lock, self.path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")


def start_log(game, system_prompt: str, move_schema: dict) -> GameLog:
    return GameLog(game, {
        "game_id": game.id,
        "app_commit": _git_commit(),
        "players": [{"seat": p["seat"], **p["meta"]} for p in game.players],
        "starter": game.starter,
        "first_to_move": game.current,
        "opening": game.opening,
        "hands": [list(p["hand"]) for p in game.players],
        "draw_pile_top_last": list(game.deck),
        "system_prompt": system_prompt,
        "move_schema": move_schema,
    })


def table_snapshot(game) -> dict:
    """The full table, including both hands, for the audit trail."""
    return {
        "turn": game.turn,
        "current": game.current,
        "over": game.over,
        "winner": game.winner,
        "top": game.top,
        "active_color": game.active_color,
        "pending_drawn_card": game.pending,
        "hands": [list(p["hand"]) for p in game.players],
        "deck_count": len(game.deck),
        "discard_count": len(game.discard),
    }
