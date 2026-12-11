"""Model registry and the code that asks each provider for a move."""
from __future__ import annotations

import os
import random
import time
from functools import lru_cache
from typing import Literal

from pydantic import BaseModel, ValidationError

from engine import COLORS, VALUE_LABELS, Decision, Game, card_label

EFFORTS = ("low", "medium", "high", "xhigh", "max")
EFFORTS_WITH_NONE = ("none", *EFFORTS)
DEFAULT_EFFORT = "low"

# key -> what the setup screen offers. Add a line here to offer another model.
MODELS: dict[str, dict] = {
    "gpt-6.2-astra": {"provider": "openai", "label": "GPT-6.2 Astra", "model_id": "gpt-6.2-astra",
                      "efforts": EFFORTS},
    "gpt-6.2-sol": {"provider": "openai", "label": "GPT-6.2 Sol", "model_id": "gpt-6.2-sol",
                      "efforts": EFFORTS},
    "gpt-6.1-terra": {"provider": "openai", "label": "GPT-6.1 Terra", "model_id": "gpt-6.1-terra",
                      "efforts": EFFORTS_WITH_NONE},
    "gpt-6-luna": {"provider": "openai", "label": "GPT-6 Luna", "model_id": "gpt-6-luna",
                      "efforts": EFFORTS_WITH_NONE},
    "claude-fable-5-2": {"provider": "anthropic", "label": "Claude Fable 5.2",
                         "model_id": "claude-fable-5-2", "fallbacks": True, "efforts": EFFORTS},
    "claude-opus-5-5": {"provider": "anthropic", "label": "Claude Opus 5.5",
                        "model_id": "claude-opus-5-5", "fallbacks": True, "efforts": EFFORTS},
    "claude-sonnet-5-5": {"provider": "anthropic", "label": "Claude Sonnet 5.5",
                          "model_id": "claude-sonnet-5-5", "fallbacks": True, "efforts": EFFORTS},
    "claude-haiku-5-5": {"provider": "anthropic", "label": "Claude Haiku 5.5",
                         "model_id": "claude-haiku-5-5", "efforts": EFFORTS},
    "house-bot": {"provider": "bot", "label": "House Bot", "model_id": None, "efforts": ()},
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
    if key in ("custom-openai", "custom-anthropic"):
        model_id = (choice.get("custom_id") or "").strip()
        if not model_id or len(model_id) > 100:
            raise ValueError("Enter a model ID for the custom model.")
        provider = key.split("-", 1)[1]
        entry = {"provider": provider, "label": model_id, "model_id": model_id}
        known = MODELS.get(model_id, {})
        efforts = known.get("efforts", ()) if known.get("provider") == provider else ()
    else:
        if key not in MODELS:
            raise ValueError(f"Unknown model: {key!r}")
        entry = dict(MODELS[key])
        efforts = entry.pop("efforts")

    effort = choice.get("effort")
    if effort is None and efforts:
        effort = DEFAULT_EFFORT
    if entry["provider"] == "bot":
        effort = None
    elif effort is not None and effort not in efforts:
        raise ValueError(f"Unsupported thinking effort {effort!r} for {entry['model_id']}.")
    entry["effort"] = effort
    return entry


# ---- the prompt ----------------------------------------------------------

SYSTEM_PROMPT = """You are playing a two-player game of UNO against another AI, and you want to win.

Rules in this match (the official two-player rules):
- Play a card that matches the live color or the value of the top card. Wild can always be played.
- Wild +4 may only be played when you hold no card of the live color.
- Skip and Reverse both make your opponent miss their turn, so you play again.
- +2 makes your opponent draw two cards and miss their turn. Wild +4 does the same with four cards. These do not stack.
- When you play Wild or Wild +4 you choose the next live color.
- Instead of playing you may draw one card. If the card you drew can be played, you may play it at once or keep it; either way your turn then ends.
- When you play your second-to-last card you must call UNO (say_uno: true). If you forget, you draw two cards as a penalty.
- The first player to empty their hand wins.

Each turn you get the whole game so far, your hand, and the moves that are legal right now. Only your own hand is shown to you; your opponent's cards are hidden, as in a real game. Track what has been played to judge what your opponent may hold.

Answer with these fields:
- reasoning: think the move through before choosing: what the live color and top card allow, what the game so far suggests about your opponent's hand, and which play gives you the best chances. A few sentences.
- action: "play" a card, "draw" a card, or "keep" (only right after drawing, to keep the drawn card and end your turn).
- card_color and card_value: the card you play, exactly as listed. Use "wild" as the color for Wild and Wild +4. Use "none" for both when you draw or keep.
- wild_color: the next live color when you play Wild or Wild +4, otherwise "none".
- say_uno: true when this play leaves you with one card, otherwise false.
- comment: one short sentence, in first person, on why you made this move. It is shown to spectators and to you on later turns."""


def _card_line(card: dict) -> str:
    return f'- {card_label(card)}  (card_color="{card["color"]}", card_value="{card["value"]}")'


def _cards(cards: list[dict]) -> str:
    return ", ".join(card_label(c) for c in cards)


def _history_line(event: dict, seat: int) -> str:
    """One past move, from this player's point of view. The opponent's hidden cards stay hidden."""
    mine = event["seat"] == seat
    who = "You" if mine else "Opponent"
    other = "your opponent" if mine else "you"
    action = event["action"]
    if action == "play":
        text = f"{who} played {card_label(event['card'])}"
        if event["chosen_color"]:
            text += f" and chose {event['chosen_color']}"
        if event["uno"]:
            text += " and called UNO"
        if event["uno_penalty"]:
            drawn = f" ({_cards(event['uno_penalty'])})" if mine else ""
            text += f", forgot to call UNO and drew {len(event['uno_penalty'])} as a penalty{drawn}"
        if event["effect"] == "skip":
            text += f"; {other} missed a turn"
        elif event["effect"] == "draw":
            drawn = f" ({_cards(event['victim_cards'])})" if not mine else ""
            text += f"; {other} drew {event['victim_drew']}{drawn} and missed a turn"
    elif action == "draw":
        text = f"{who} drew a card"
        if mine and event["drawn_card"]:
            text = f"You drew {card_label(event['drawn_card'])}"
        if event["can_play_drawn"]:
            text += " that could be played"
    elif action == "keep":
        text = f"{who} kept the drawn card" + (f" ({card_label(event['card'])})" if mine and event["card"] else "")
    else:
        text = f"{who} passed (no cards left to draw)"
    if event["reshuffled"]:
        text += "; the discard pile was reshuffled into the draw pile"
    line = f"Turn {event['turn']}. {text}."
    if mine and event["comment"]:
        line += f' Your note: "{event["comment"]}"'
    return line


def build_prompt(view: dict, feedback: str | None = None) -> str:
    seat = view["seat"]
    opening = view["opening"]
    first = card_label(opening["card"])
    if opening["effect"] == "skip":
        starter = "you" if opening["seat"] == seat else "your opponent"
        first += f"; it made {starter} miss the first turn"
    elif opening["effect"] == "draw":
        if opening["seat"] == seat:
            first += f"; you drew {_cards(opening['drawn'])} and missed the first turn"
        else:
            first += "; your opponent drew 2 and missed the first turn"
    log = "\n".join(_history_line(e, seat) for e in view["history"]) or "(no moves yet)"

    top = card_label(view["top"])
    if view["top"]["type"] == "wild":
        top += f" (the live color chosen for it is {view['active_color']})"
    opponent = f"{view['opponent_cards']} cards"
    if view["opponent_cards"] == 1:
        opponent = "1 card. They are one card away from winning"
    unseen = ", ".join(f"{n} {color}" for color, n in view["unseen"].items())

    if view["pending"]:
        drawn = card_label(view["pending"])
        options = (f"You just drew {drawn}, and it can be played.\n"
                   f"{_card_line(view['pending'])}\n"
                   f'Play it now (action "play"), or keep it and end your turn (action "keep").')
    elif view["playable"]:
        lines = []
        for c in view["playable"]:
            line = _card_line(c)
            if c["value"] == "wild_draw4":
                # Spell out why it is legal: models otherwise second-guess the rule.
                line += f"  (allowed: you hold no {view['active_color']} card)"
            lines.append(line)
        options = ("Cards you may play:\n" + "\n".join(lines)
                   + '\nOr draw a card instead (action "draw").')
    else:
        options = 'None of your cards can be played, so you must draw (action "draw").'

    sections = [
        f"You are {view['name']}. Your opponent is {view['opponent_name']}.",
        f"Opening card: {first}.",
        f"Game so far, oldest first:\n{log}",
        f"Now it is turn {view['turn']}, and it is your move.",
        f"Top card: {top}\nLive color: {view['active_color']}",
        f"Your hand ({len(view['hand'])} cards):\n" + "\n".join(_card_line(c) for c in view["hand"]),
        f"Your opponent holds {opponent}.\n"
        f"Draw pile: {view['deck_count']} cards. Discard pile: {view['discard_count']} cards.\n"
        f"Cards you cannot see (in the draw pile or your opponent's hand): {unseen}.",
        options,
    ]
    if feedback:
        sections.append(f"Your previous answer this turn was not a legal move: {feedback} Answer again.")
    return "\n\n".join(sections)


# ---- structured answer ---------------------------------------------------

CARD_VALUES = tuple(str(n) for n in range(10)) + tuple(VALUE_LABELS)


class Move(BaseModel):
    reasoning: str
    action: Literal["play", "draw", "keep"]
    card_color: Literal["red", "yellow", "green", "blue", "wild", "none"]
    card_value: Literal["0", "1", "2", "3", "4", "5", "6", "7", "8", "9",
                        "skip", "reverse", "draw2", "wild", "wild_draw4", "none"]
    wild_color: Literal["red", "yellow", "green", "blue", "none"]
    say_uno: bool
    comment: str


MOVE_SCHEMA = {
    "type": "object",
    "properties": {
        "reasoning": {"type": "string"},
        "action": {"type": "string", "enum": ["play", "draw", "keep"]},
        "card_color": {"type": "string", "enum": [*COLORS, "wild", "none"]},
        "card_value": {"type": "string", "enum": [*CARD_VALUES, "none"]},
        "wild_color": {"type": "string", "enum": [*COLORS, "none"]},
        "say_uno": {"type": "boolean"},
        "comment": {"type": "string"},
    },
    "required": ["reasoning", "action", "card_color", "card_value", "wild_color", "say_uno", "comment"],
    "additionalProperties": False,
}


def _to_decision(move: Move, thinking: str) -> Decision:
    def clean(value: str) -> str | None:
        return None if value == "none" else value

    return Decision(move.action, clean(move.card_color), clean(move.card_value),
                    clean(move.wild_color), move.say_uno, move.comment, thinking, move.reasoning)


# ---- OpenAI --------------------------------------------------------------

@lru_cache(maxsize=1)
def _openai_client():
    from openai import OpenAI
    return OpenAI()


def _openai_move(player: dict, prompt: str, record: dict) -> Decision:
    import openai

    if not os.getenv("OPENAI_API_KEY"):
        raise ProviderError("OPENAI_API_KEY is not set. Add it to your .env file and restart.")

    request = {
        "model": player["model_id"],
        "input": [{"role": "system", "content": SYSTEM_PROMPT},
                  {"role": "user", "content": prompt}],
        "text_format": Move,
    }
    if player["effort"] is not None:
        request["reasoning"] = {"effort": player["effort"]}
        if player["effort"] != "none":
            request["reasoning"]["summary"] = "auto"
    record["request"] = {**request, "text_format": "Move (the schema in game_start.move_schema)"}
    try:
        try:
            response = _openai_client().responses.parse(**request)
        except openai.BadRequestError as error:
            # Reasoning summaries are not enabled for every account or model.
            if "summary" not in request.get("reasoning", {}) or "summary" not in str(error).lower():
                raise
            record["note"] = f"Retried without reasoning summaries: {error}"
            request["reasoning"] = {"effort": player["effort"]}
            record["request"]["reasoning"] = request["reasoning"]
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

    raw = response.model_dump(mode="json")
    raw.pop("output_parsed", None)
    record.update(response=raw, request_id=getattr(response, "_request_id", None),
                  usage=raw.get("usage"), output_text=response.output_text)

    move = response.output_parsed
    if move is None:
        raise ProviderError("OpenAI returned no move.")

    summaries = []
    for item in response.output:
        if getattr(item, "type", None) == "reasoning":
            summaries += [part.text for part in (item.summary or []) if getattr(part, "text", None)]
    record["api_reasoning"] = "\n\n".join(summaries) or None
    return _to_decision(move, "\n\n".join(summaries))


# ---- Anthropic -----------------------------------------------------------

@lru_cache(maxsize=1)
def _anthropic_client():
    import anthropic
    return anthropic.Anthropic()


def _anthropic_move(player: dict, prompt: str, record: dict) -> Decision:
    import anthropic

    request = {
        "model": player["model_id"],
        "max_tokens": 16000,
        "system": SYSTEM_PROMPT,
        "messages": [{"role": "user", "content": prompt}],
        # "summarized" returns a readable summary of the thinking, when the model thinks.
        "thinking": {"type": "adaptive", "display": "summarized"},
        "output_config": {"format": {"type": "json_schema", "schema": MOVE_SCHEMA}},
    }
    if player["effort"] is not None:
        request["output_config"]["effort"] = player["effort"]
    record["request"] = request
    client = _anthropic_client()
    try:
        if player.get("fallbacks"):
            # If a safety classifier declines the request, the API re-runs it on
            # a fallback model inside the same call instead of failing the turn.
            record["request"] = {**request, "betas": ["server-side-fallback-2026-07-01"],
                                 "fallbacks": "default"}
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

    raw = response.model_dump(mode="json")
    text = "".join(block.text for block in response.content if block.type == "text")
    thinking = "\n\n".join(block.thinking for block in response.content
                           if block.type == "thinking" and block.thinking)
    record.update(response=raw, request_id=getattr(response, "_request_id", None),
                  usage=raw.get("usage"), output_text=text, stop_reason=response.stop_reason,
                  served_by=response.model, api_reasoning=thinking or None)

    if response.stop_reason == "refusal":
        raise ProviderError("Claude declined to answer this turn.")
    if response.stop_reason == "max_tokens":
        raise ProviderError("Claude ran out of output tokens before choosing a move.")
    try:
        move = Move.model_validate_json(text)
    except ValidationError:
        raise ProviderError("Claude returned a move that could not be read.") from None
    return _to_decision(move, thinking)


# ---- entry point ---------------------------------------------------------

def choose_move(game: Game, seat: int, feedback: str | None = None, log=None) -> Decision:
    """Ask the player in this seat for a decision.

    feedback explains why their last answer was illegal. log, if given, receives
    one record per model call with the full request, the response and timing.
    """
    player = game.players[seat]["meta"]
    if player["provider"] == "bot":
        time.sleep(random.uniform(0.35, 0.8))  # a beat so the table is watchable
        return game.auto_decision(seat)

    prompt = build_prompt(game.view(seat), feedback)
    record = {"seat": seat, "turn": game.turn, "provider": player["provider"],
              "model": player["model_id"], "effort": player["effort"], "retry_feedback": feedback,
              "system_prompt_ref": "game_start.system_prompt", "user_prompt": prompt}
    started = time.perf_counter()
    try:
        call = _openai_move if player["provider"] == "openai" else _anthropic_move
        decision = call(player, prompt, record)
        record["parsed_move"] = decision.__dict__ | {"thinking": None}
        return decision
    except ProviderError as error:
        record["error"] = str(error)
        raise
    except Exception as error:  # anything unexpected still reaches the log and the table
        record["error"] = f"{type(error).__name__}: {error}"
        raise ProviderError(f"Unexpected error from {player['provider']}: {error}") from error
    finally:
        record["latency_s"] = round(time.perf_counter() - started, 3)
        if log:
            log(record)
