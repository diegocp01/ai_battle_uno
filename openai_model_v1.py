from openai import OpenAI
from pydantic import BaseModel, Field
from typing import Literal, Optional
from dotenv import load_dotenv
load_dotenv()
client = OpenAI()


# Structured response for UNO move
class UnoCard(BaseModel):
    color: Literal["red", "blue", "green", "yellow", "wild"]
    value: str  # "0"-"9", "skip", "reverse", "draw2", "wild", "wild_draw4"


class MoveAnswer(BaseModel):
    action: Literal["play", "draw"]
    card: Optional[UnoCard] = None
    color_choice: Optional[Literal["red", "blue", "green", "yellow"]] = None  # For wild cards


# Models that use minimal reasoning (fast, no displayed reasoning)
MINIMAL_REASONING_MODELS = {'gpt-5-mini'}

# Models that use low reasoning effort (reasoning displayed, but lower effort)
LOW_REASONING_MODELS = {'gpt-5.1-low'}

# Models that use high reasoning effort
HIGH_REASONING_MODELS = {'gpt-5.2-high'}


def call_chatgpt_move(user_prompt: str, model: str = "gpt-5.1", model_key: str = None) -> tuple[str, dict | None, str | None, str | None]:
    """
    Call ChatGPT to make an UNO move.
    Returns (action, card_dict, color_choice, reasoning_summary) where:
    - action is "play" or "draw"
    - card_dict is {"color": "red", "value": "5", "type": "number"} or None
    - color_choice is the chosen color for wild cards
    - reasoning_summary is the model's reasoning
    """
    # Use model_key if provided, otherwise infer from model name
    key = model_key or model
    use_full_reasoning = key not in MINIMAL_REASONING_MODELS
    use_low_reasoning = key in LOW_REASONING_MODELS
    use_high_reasoning = key in HIGH_REASONING_MODELS
    
    system_prompt = """You are playing UNO against another AI.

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

OUTPUT FORMAT:
- To play a number card: {"action": "play", "card": {"color": "red", "value": "5"}}
- To play a Skip: {"action": "play", "card": {"color": "blue", "value": "skip"}}
- To play Wild (choosing red): {"action": "play", "card": {"color": "wild", "value": "wild"}, "color_choice": "red"}
- To play Wild+4 (choosing green): {"action": "play", "card": {"color": "wild", "value": "wild_draw4"}, "color_choice": "green"}
- To draw: {"action": "draw", "card": null}

IMPORTANT: For Wild and Wild+4 cards, you MUST include color_choice (red, blue, green, or yellow)."""

    if use_full_reasoning:
        # Full reasoning model call (low, medium, or high effort, display reasoning)
        if use_high_reasoning:
            reasoning_effort = "high"
        elif use_low_reasoning:
            reasoning_effort = "low"
        else:
            reasoning_effort = "medium"
        response = client.responses.parse(
            model=model,
            input=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            text_format=MoveAnswer,
            reasoning={
                "effort": reasoning_effort,
                "summary": "auto"
            },
        )
        
        parsed = response.output_parsed
        action = parsed.action
        card = None
        color_choice = parsed.color_choice
        if parsed.card:
            card = {
                "color": parsed.card.color, 
                "value": parsed.card.value,
                "type": "wild" if parsed.card.color == "wild" else ("action" if parsed.card.value in ["skip", "reverse", "draw2"] else "number")
            }

        # Get reasoning summary
        reasoning_summary = None
        for item in response.output:
            if getattr(item, "type", None) == "reasoning":
                parts = []
                for s in (item.summary or []):
                    if getattr(s, "text", None):
                        parts.append(s.text)
                if parts:
                    reasoning_summary = "\n".join(parts)
                break

        return action, card, color_choice, reasoning_summary
    else:
        # Minimal reasoning for speed (don't display reasoning)
        response = client.responses.parse(
            model=model,
            input=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            text_format=MoveAnswer,
            reasoning={
                "effort": "minimal"
            },
        )
        
        parsed = response.output_parsed
        action = parsed.action
        card = None
        color_choice = parsed.color_choice
        if parsed.card:
            card = {
                "color": parsed.card.color, 
                "value": parsed.card.value,
                "type": "wild" if parsed.card.color == "wild" else ("action" if parsed.card.value in ["skip", "reverse", "draw2"] else "number")
            }
        return action, card, color_choice, None  # Don't return reasoning for mini model


# Test
if __name__ == "__main__":
    test_prompt = """You are GPT playing UNO.

CURRENT TOP CARD: 🔴 RED 5

YOUR HAND (4 cards):
  - 🔴 RED Skip 🚫
  - 🔵 BLUE 5
  - 🌈 WILD 🌈
  - 🟡 YELLOW +2

PLAYABLE CARDS:
  - 🔴 RED Skip 🚫
  - 🔵 BLUE 5
  - 🌈 WILD 🌈

Choose your action."""

    action, card, color, summary = call_chatgpt_move(test_prompt)
    print("Action:", action)
    print("Card:", card)
    print("Color choice:", color)
    print("\n🧠 Reasoning Summary:\n", summary or "No reasoning summary found.")
