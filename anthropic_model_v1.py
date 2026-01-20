import json
import time
import logging
import anthropic
from dotenv import load_dotenv

load_dotenv()
client = anthropic.Anthropic()

# Retry configuration for handling thinking-only responses
MAX_RETRIES = 3
RETRY_DELAY_BASE = 1  # seconds (exponential backoff: 1s, 2s, 4s)

# Models that DON'T use thinking (standard models)
NON_THINKING_MODELS = {'claude-haiku-4.5-standard'}

MOVE_SYSTEM_PROMPT = """You are playing UNO against another AI.

CARD TYPES:
- Number cards (0-9): Match by color or number
- Skip (🚫): Next player loses their turn - value: "skip"
- Reverse (🔄): Reverses direction (acts like Skip in 2-player) - value: "reverse"
- Draw Two (+2): Next player draws 2 and loses turn - value: "draw2"
- Wild (🌈): Play anytime, choose next color - color: "wild", value: "wild"
- Wild Draw Four (+4): Play anytime, opponent draws 4, choose color - color: "wild", value: "wild_draw4"

RULES:
- Play a card matching the top card's COLOR or VALUE
- Wild cards can be played anytime
- If you have no playable cards, you must draw
- First player to empty their hand wins

OUTPUT FORMAT (strict JSON):
To play a number card: {"action": "play", "card": {"color": "red", "value": "5"}}
To play a Skip: {"action": "play", "card": {"color": "blue", "value": "skip"}}
To play Wild (choosing red): {"action": "play", "card": {"color": "wild", "value": "wild"}, "color_choice": "red"}
To play Wild+4 (choosing green): {"action": "play", "card": {"color": "wild", "value": "wild_draw4"}, "color_choice": "green"}
To draw: {"action": "draw", "card": null}

Valid colors: "red", "blue", "green", "yellow", "wild" (for wild cards)
Valid values: "0"-"9", "skip", "reverse", "draw2", "wild", "wild_draw4"
IMPORTANT: For Wild and Wild+4 cards, include color_choice (red, blue, green, or yellow).
No extra text. Output only valid JSON.""".strip()


MOVE_SCHEMA = {
    "type": "object",
    "properties": {
        "action": {
            "type": "string",
            "enum": ["play", "draw"]
        },
        "card": {
            "type": ["object", "null"],
            "properties": {
                "color": {
                    "type": "string",
                    "enum": ["red", "blue", "green", "yellow", "wild"]
                },
                "value": {
                    "type": "string"
                }
            },
            "required": ["color", "value"],
            "additionalProperties": False
        },
        "color_choice": {
            "type": "string",
            "enum": ["red", "blue", "green", "yellow"]
        }
    },
    "required": ["action"],
    "additionalProperties": False
}


def call_claude_move(user_prompt: str, model: str = "claude-haiku-4-5-20251001") -> tuple[str, dict | None, str | None, str | None]:
    """
    Call Claude to make an UNO move.
    Returns (action, card_dict, color_choice, reasoning_summary).
    """
    use_thinking = model != "claude-haiku-4-5-20251001" or "standard" not in str(model).lower()
    
    for attempt in range(MAX_RETRIES):
        if use_thinking:
            response = client.beta.messages.create(
                model=model,
                max_tokens=2048,
                thinking={
                    "type": "enabled",
                    "budget_tokens": 1024,
                },
                betas=["structured-outputs-2025-11-13"],
                system=MOVE_SYSTEM_PROMPT,
                messages=[
                    {"role": "user", "content": user_prompt}
                ],
                output_format={
                    "type": "json_schema",
                    "schema": MOVE_SCHEMA
                }
            )

            thinking_summary = None
            thinking_parts = []
            for block in response.content:
                if getattr(block, "type", None) == "thinking":
                    s = getattr(block, "thinking", None) or getattr(block, "summary", None) or ""
                    if s:
                        thinking_parts.append(s)
            if thinking_parts:
                thinking_summary = "\n".join(thinking_parts).strip()

            json_text = ""
            for block in response.content:
                if getattr(block, "type", None) == "text":
                    t = getattr(block, "text", "") or ""
                    if t.strip():
                        json_text += t

            if not json_text.strip():
                if attempt < MAX_RETRIES - 1:
                    delay = RETRY_DELAY_BASE * (2 ** attempt)
                    logging.warning(f"Claude move returned thinking-only response, retry {attempt+1}/{MAX_RETRIES} in {delay}s")
                    time.sleep(delay)
                    continue
                raise RuntimeError(f"No text response from Claude model after {MAX_RETRIES} attempts.")

            try:
                data = json.loads(json_text)
            except json.JSONDecodeError:
                raise RuntimeError(f"Expected JSON from model, got:\n{json_text}")

            action = data["action"]
            card = data.get("card")
            color_choice = data.get("color_choice")
            
            # Add type to card
            if card:
                if card['color'] == 'wild':
                    card['type'] = 'wild'
                elif card['value'] in ['skip', 'reverse', 'draw2']:
                    card['type'] = 'action'
                else:
                    card['type'] = 'number'
            
            return action, card, color_choice, thinking_summary
        else:
            response = client.beta.messages.create(
                model=model,
                max_tokens=2048,
                betas=["structured-outputs-2025-11-13"],
                system=MOVE_SYSTEM_PROMPT,
                messages=[
                    {"role": "user", "content": user_prompt}
                ],
                output_format={
                    "type": "json_schema",
                    "schema": MOVE_SCHEMA
                }
            )

            json_text = ""
            for block in response.content:
                if getattr(block, "type", None) == "text":
                    t = getattr(block, "text", "") or ""
                    if t.strip():
                        json_text += t

            if not json_text.strip():
                if attempt < MAX_RETRIES - 1:
                    delay = RETRY_DELAY_BASE * (2 ** attempt)
                    logging.warning(f"Claude move returned empty response, retry {attempt+1}/{MAX_RETRIES} in {delay}s")
                    time.sleep(delay)
                    continue
                raise RuntimeError(f"No text response from Claude model after {MAX_RETRIES} attempts.")

            try:
                data = json.loads(json_text)
            except json.JSONDecodeError:
                raise RuntimeError(f"Expected JSON from model, got:\n{json_text}")

            action = data["action"]
            card = data.get("card")
            color_choice = data.get("color_choice")
            
            # Add type to card
            if card:
                if card['color'] == 'wild':
                    card['type'] = 'wild'
                elif card['value'] in ['skip', 'reverse', 'draw2']:
                    card['type'] = 'action'
                else:
                    card['type'] = 'number'
            
            return action, card, color_choice, None
    
    raise RuntimeError("Unexpected error in call_claude_move")


def call_claude_move_with_thinking_flag(user_prompt: str, model: str, use_thinking: bool) -> tuple[str, dict | None, str | None, str | None]:
    """
    Call Claude to make an UNO move with explicit thinking flag.
    Returns (action, card_dict, color_choice, reasoning_summary).
    """
    for attempt in range(MAX_RETRIES):
        if use_thinking:
            response = client.beta.messages.create(
                model=model,
                max_tokens=2048,
                thinking={
                    "type": "enabled",
                    "budget_tokens": 1024,
                },
                betas=["structured-outputs-2025-11-13"],
                system=MOVE_SYSTEM_PROMPT,
                messages=[
                    {"role": "user", "content": user_prompt}
                ],
                output_format={
                    "type": "json_schema",
                    "schema": MOVE_SCHEMA
                }
            )

            thinking_summary = None
            thinking_parts = []
            for block in response.content:
                if getattr(block, "type", None) == "thinking":
                    s = getattr(block, "thinking", None) or getattr(block, "summary", None) or ""
                    if s:
                        thinking_parts.append(s)
            if thinking_parts:
                thinking_summary = "\n".join(thinking_parts).strip()

            json_text = ""
            for block in response.content:
                if getattr(block, "type", None) == "text":
                    t = getattr(block, "text", "") or ""
                    if t.strip():
                        json_text += t

            if not json_text.strip():
                if attempt < MAX_RETRIES - 1:
                    delay = RETRY_DELAY_BASE * (2 ** attempt)
                    time.sleep(delay)
                    continue
                raise RuntimeError(f"No text response from Claude model after {MAX_RETRIES} attempts.")

            data = json.loads(json_text)
            action = data["action"]
            card = data.get("card")
            color_choice = data.get("color_choice")
            
            # Add type to card
            if card:
                if card['color'] == 'wild':
                    card['type'] = 'wild'
                elif card['value'] in ['skip', 'reverse', 'draw2']:
                    card['type'] = 'action'
                else:
                    card['type'] = 'number'
            
            return action, card, color_choice, thinking_summary
        else:
            response = client.beta.messages.create(
                model=model,
                max_tokens=2048,
                betas=["structured-outputs-2025-11-13"],
                system=MOVE_SYSTEM_PROMPT,
                messages=[
                    {"role": "user", "content": user_prompt}
                ],
                output_format={
                    "type": "json_schema",
                    "schema": MOVE_SCHEMA
                }
            )

            json_text = ""
            for block in response.content:
                if getattr(block, "type", None) == "text":
                    t = getattr(block, "text", "") or ""
                    if t.strip():
                        json_text += t

            if not json_text.strip():
                if attempt < MAX_RETRIES - 1:
                    delay = RETRY_DELAY_BASE * (2 ** attempt)
                    time.sleep(delay)
                    continue
                raise RuntimeError(f"No text response from Claude model after {MAX_RETRIES} attempts.")

            data = json.loads(json_text)
            action = data["action"]
            card = data.get("card")
            color_choice = data.get("color_choice")
            
            # Add type to card
            if card:
                if card['color'] == 'wild':
                    card['type'] = 'wild'
                elif card['value'] in ['skip', 'reverse', 'draw2']:
                    card['type'] = 'action'
                else:
                    card['type'] = 'number'
            
            return action, card, color_choice, None
    
    raise RuntimeError("Unexpected error in call_claude_move_with_thinking_flag")


# Test
if __name__ == "__main__":
    test_prompt = """You are Claude playing UNO.

CURRENT TOP CARD: 🔵 BLUE 3

YOUR HAND (5 cards):
  - 🔴 RED Reverse 🔄
  - 🔵 BLUE 7
  - 🌈 WILD +4
  - 🟡 YELLOW Skip 🚫
  - 🔴 RED 0

PLAYABLE CARDS:
  - 🔵 BLUE 7
  - 🌈 WILD +4

Choose your action."""

    action, card, color, summary = call_claude_move(test_prompt)
    print("Action:", action)
    print("Card:", card)
    print("Color choice:", color)
    print("\n🧠 Reasoning Summary:\n", summary or "No reasoning summary found.")