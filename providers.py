"""Model registry and the code that asks each provider for a move."""
from __future__ import annotations

import os
import random
import time
from functools import lru_cache
from typing import Literal

from pydantic import BaseModel, ValidationError

from engine import COLORS, VALUE_LABELS, Decision, Game, card_label

EFFORTS = ("low", "medium", "high")
DEFAULT_EFFORT = "low"

# key -> what the setup screen offers. Add a line here to offer another model.
MODELS: dict[str, dict] = {
    "gpt-6.2-astra": {"provider": "openai", "label": "GPT-6.2 Astra", "model_id": "gpt-6.2-astra"},
    "gpt-6.2-sol": {"provider": "openai", "label": "GPT-6.2 Sol", "model_id": "gpt-6.2-sol"},
    "gpt-6.1-terra": {"provider": "openai", "label": "GPT-6.1 Terra", "model_id": "gpt-6.1-terra"},
    "gpt-6-luna": {"provider": "openai", "label": "GPT-6 Luna", "model_id": "gpt-6-luna"},
    "claude-fable-5-2": {"provider": "anthropic", "label": "Claude Fable 5.2",
                         "model_id": "claude-fable-5-2", "fallbacks": True},
    "claude-opus-5-5": {"provider": "anthropic", "label": "Claude Opus 5.5",
                        "model_id": "claude-opus-5-5", "fallbacks": True},
    "claude-sonnet-5-5": {"provider": "anthropic", "label": "Claude Sonnet 5.5",
                          "model_id": "claude-sonnet-5-5", "fallbacks": True},
    "claude-haiku-5-5": {"provider": "anthropic", "label": "Claude Haiku 5.5",
                         "model_id": "claude-haiku-5-5"},
    "house-bot": {"provider": "bot", "label": "House Bot", "model_id": None},
}
# The small, fast models are the defaults: a full game takes dozens of calls per player.
DEFAULTS = {"openai": "gpt-6-luna", "anthropic": "claude-haiku-5-5", "bot": "house-bot"}
PROVIDER_NAMES = {"openai": "OpenAI", "anthropic": "Anthropic", "bot": "Built in"}


class ProviderError(RuntimeError):
    """A model call failed in a way worth showing to the person watching."""


def provider_ready() -> dict[str, bool]:
    return {
        "openai": bool(os.getenv("OPENAI_API_KEY")),
        "anthropic": bool(os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN")),
        "bot": True,
    }


def resolve_player(choice: dict) -> dict:
    """Turn a setup-screen choice into the player record the game keeps."""
    key = choice.get("model")
    effort = choice.get("effort") if choice.get("effort") in EFFORTS else DEFAULT_EFFORT
    if key in ("custom-openai", "custom-anthropic"):
        model_id = (choice.get("custom_id") or "").strip()
        if not model_id or len(model_id) > 100:
            raise ValueError("Enter a model ID for the custom model.")
        return {"provider": key.split("-", 1)[1], "label": model_id, "model_id": model_id,
                "effort": effort}
    if key not in MODELS:
        raise ValueError(f"Unknown model: {key!r}")
    entry = dict(MODELS[key])
    entry["effort"] = None if entry["provider"] == "bot" else effort
    return entry


# ---- the prompt ----------------------------------------------------------

SYSTEM_PROMPT = """You are playing a two-player game of UNO against another AI, and you want to win.

Rules in this match:
- You may play a card that matches the active color or the value of the top card. Wild cards can always be played.
- Skip and Reverse both make your opponent miss their turn, so you play again.
- +2 makes your opponent draw two cards and miss their turn. Wild +4 does the same with four cards.
- When you play Wild or Wild +4 you choose the next active color.
- If you draw, you take one card and your turn ends. You may draw even when you could play.
- The first player to empty their hand wins.

Each turn you are shown your hand and which of your cards are legal to play right now. Choose only from the legal cards, or draw.

Answer with these fields:
- action: "play" or "draw".
- card_color and card_value: the card you play, exactly as listed. Use "wild" as the color for Wild and Wild +4. Use "none" for both when you draw.
- wild_color: the color you choose when you play Wild or Wild +4, otherwise "none".
- comment: one short sentence, in first person, on why you made this move. It is shown to spectators."""


def _card_line(card: dict) -> str:
    return f'- {card_label(card)}  (card_color="{card["color"]}", card_value="{card["value"]}")'


def build_prompt(view: dict) -> str:
    top = card_label(view["top"])
    if view["top"]["type"] == "wild":
        top += f" (active color: {view['active_color']})"

    if view["playable"]:
        legal = "\n".join(_card_line(c) for c in view["playable"])
    else:
        legal = "(none: you have to draw)"

    lines = []
    for move in view["recent"]:
        who = "You" if move["mine"] else "Opponent"
        if move["action"] == "play":
            text = f"{who} played {card_label(move['card'])}"
            if move["chosen_color"]:
                text += f" and chose {move['chosen_color']}"
        elif move["action"] == "draw":
            text = f"{who} drew a card"
        else:
            text = f"{who} passed (no cards left to draw)"
        lines.append("- " + text)
    recent = "\n".join(lines) or "(no moves yet, you open the game)"

    return f"""Top card: {top}
Active color: {view['active_color']}

Your hand ({len(view['hand'])} cards):
{chr(10).join(_card_line(c) for c in view['hand'])}

Legal cards right now:
{legal}

Your opponent holds {view['opponent_cards']} cards. The draw pile has {view['deck_count']} cards.

Most recent moves, oldest first:
{recent}

Your move."""


# ---- structured answer ---------------------------------------------------

CARD_VALUES = tuple(str(n) for n in range(10)) + tuple(VALUE_LABELS)


class Move(BaseModel):
    action: Literal["play", "draw"]
    card_color: Literal["red", "yellow", "green", "blue", "wild", "none"]
    card_value: Literal["0", "1", "2", "3", "4", "5", "6", "7", "8", "9",
                        "skip", "reverse", "draw2", "wild", "wild_draw4", "none"]
    wild_color: Literal["red", "yellow", "green", "blue", "none"]
    comment: str


MOVE_SCHEMA = {
    "type": "object",
    "properties": {
        "action": {"type": "string", "enum": ["play", "draw"]},
        "card_color": {"type": "string", "enum": [*COLORS, "wild", "none"]},
        "card_value": {"type": "string", "enum": [*CARD_VALUES, "none"]},
        "wild_color": {"type": "string", "enum": [*COLORS, "none"]},
        "comment": {"type": "string"},
    },
    "required": ["action", "card_color", "card_value", "wild_color", "comment"],
    "additionalProperties": False,
}


def _to_decision(move: Move, thinking: str) -> Decision:
    def clean(value: str) -> str | None:
        return None if value == "none" else value

    return Decision(move.action, clean(move.card_color), clean(move.card_value),
                    clean(move.wild_color), move.comment, thinking)


# ---- OpenAI --------------------------------------------------------------

@lru_cache(maxsize=1)
def _openai_client():
    from openai import OpenAI
    return OpenAI()


def _openai_move(player: dict, prompt: str) -> Decision:
    import openai

    if not os.getenv("OPENAI_API_KEY"):
        raise ProviderError("OPENAI_API_KEY is not set. Add it to your .env file and restart.")

    request = {
        "model": player["model_id"],
        "input": [{"role": "system", "content": SYSTEM_PROMPT},
                  {"role": "user", "content": prompt}],
        "text_format": Move,
        "reasoning": {"effort": player["effort"], "summary": "auto"},
    }
    try:
        try:
            response = _openai_client().responses.parse(**request)
        except openai.BadRequestError as error:
            # Reasoning summaries are not enabled for every account or model.
            if "summary" not in str(error).lower():
                raise
            request["reasoning"] = {"effort": player["effort"]}
            response = _openai_client().responses.parse(**request)
    except openai.AuthenticationError:
        raise ProviderError("OpenAI rejected the API key. Check OPENAI_API_KEY.") from None
    except openai.NotFoundError:
        raise ProviderError(f"OpenAI does not know the model '{player['model_id']}'.") from None
    except openai.RateLimitError:
        raise ProviderError("OpenAI rate limit or quota reached. Wait a moment and retry.") from None
    except openai.APIConnectionError:
        raise ProviderError("Could not reach OpenAI. Check your connection.") from None
    except openai.APIStatusError as error:
        raise ProviderError(f"OpenAI error {error.status_code}: {error.message}") from None

    move = response.output_parsed
    if move is None:
        raise ProviderError("OpenAI returned no move.")

    summaries = []
    for item in response.output:
        if getattr(item, "type", None) == "reasoning":
            summaries += [part.text for part in (item.summary or []) if getattr(part, "text", None)]
    return _to_decision(move, "\n\n".join(summaries))


# ---- Anthropic -----------------------------------------------------------

@lru_cache(maxsize=1)
def _anthropic_client():
    import anthropic
    return anthropic.Anthropic()


def _anthropic_move(player: dict, prompt: str) -> Decision:
    import anthropic

    request = {
        "model": player["model_id"],
        "max_tokens": 16000,
        "system": SYSTEM_PROMPT,
        "messages": [{"role": "user", "content": prompt}],
        # "summarized" returns a readable summary of the thinking for the feed.
        "thinking": {"type": "adaptive", "display": "summarized"},
        "output_config": {"effort": player["effort"],
                          "format": {"type": "json_schema", "schema": MOVE_SCHEMA}},
    }
    client = _anthropic_client()
    try:
        if player.get("fallbacks"):
            # If a safety classifier declines the request, the API re-runs it on
            # a fallback model inside the same call instead of failing the turn.
            response = client.beta.messages.create(
                betas=["server-side-fallback-2026-07-01"], fallbacks="default", **request)
        else:
            response = client.messages.create(**request)
    except anthropic.AuthenticationError:
        raise ProviderError("Anthropic rejected the credentials. Check ANTHROPIC_API_KEY.") from None
    except anthropic.NotFoundError:
        raise ProviderError(f"Anthropic does not know the model '{player['model_id']}'.") from None
    except anthropic.RateLimitError:
        raise ProviderError("Anthropic rate limit reached. Wait a moment and retry.") from None
    except anthropic.APIConnectionError:
        raise ProviderError("Could not reach Anthropic. Check your connection.") from None
    except anthropic.APIStatusError as error:
        raise ProviderError(f"Anthropic error {error.status_code}: {error.message}") from None
    except TypeError:
        # The SDK raises this before any request when it cannot find credentials.
        raise ProviderError("No Anthropic credentials found. Add ANTHROPIC_API_KEY to your "
                            ".env file and restart.") from None

    if response.stop_reason == "refusal":
        raise ProviderError("Claude declined to answer this turn.")
    if response.stop_reason == "max_tokens":
        raise ProviderError("Claude ran out of output tokens before choosing a move.")

    text = "".join(block.text for block in response.content if block.type == "text")
    thinking = "\n\n".join(block.thinking for block in response.content
                           if block.type == "thinking" and block.thinking)
    try:
        move = Move.model_validate_json(text)
    except ValidationError:
        raise ProviderError("Claude returned a move that could not be read.") from None
    return _to_decision(move, thinking)


# ---- entry point ---------------------------------------------------------

def choose_move(game: Game, seat: int) -> Decision:
    player = game.players[seat]["meta"]
    if player["provider"] == "bot":
        time.sleep(random.uniform(0.35, 0.8))  # a beat so the table is watchable
        return game.auto_decision(seat)
    prompt = build_prompt(game.view(seat))
    if player["provider"] == "openai":
        return _openai_move(player, prompt)
    return _anthropic_move(player, prompt)
