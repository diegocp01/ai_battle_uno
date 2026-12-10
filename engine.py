"""Pure UNO rules engine for a two-player match.

No web or model code lives here, so the rules can be unit-tested on their own.
"""
from __future__ import annotations

import random
import time
import uuid
from collections import Counter
from dataclasses import dataclass

COLORS = ("red", "yellow", "green", "blue")
ACTIONS = ("skip", "reverse", "draw2")
WILDS = ("wild", "wild_draw4")
HAND_SIZE = 7
MAX_TURNS = 400

VALUE_LABELS = {
    "skip": "Skip",
    "reverse": "Reverse",
    "draw2": "+2",
    "wild": "Wild",
    "wild_draw4": "Wild +4",
}


def card_type(value: str) -> str:
    if value in WILDS:
        return "wild"
    if value in ACTIONS:
        return "action"
    return "number"


def build_deck() -> list[dict]:
    """The standard 108-card deck, unshuffled, each card with a unique id."""
    cards: list[tuple[str, str]] = []
    for color in COLORS:
        cards.append((color, "0"))
        for value in [str(n) for n in range(1, 10)] + list(ACTIONS):
            cards += [(color, value)] * 2
    for value in WILDS:
        cards += [("wild", value)] * 4
    return [
        {"id": i, "color": color, "value": value, "type": card_type(value)}
        for i, (color, value) in enumerate(cards)
    ]


def card_label(card: dict) -> str:
    """'Red 7', 'Blue Skip', 'Wild +4'."""
    name = VALUE_LABELS.get(card["value"], card["value"])
    if card["type"] == "wild":
        return name
    return f"{card['color'].capitalize()} {name}"


@dataclass
class Decision:
    """What a player wants to do this turn."""

    action: str = "draw"  # "play" or "draw"
    color: str | None = None
    value: str | None = None
    wild_color: str | None = None
    comment: str = ""
    thinking: str = ""


class Game:
    def __init__(self, players: list[dict], starter: int = 0, rng: random.Random | None = None):
        self.id = uuid.uuid4().hex[:12]
        self.rng = rng or random.Random()
        self.deck = build_deck()
        self.rng.shuffle(self.deck)

        self.players = []
        for seat, meta in enumerate(players):
            self.players.append({
                "seat": seat,
                "meta": meta,
                "hand": [self.deck.pop() for _ in range(HAND_SIZE)],
                "stats": {"moves": 0, "plays": 0, "drawn": 0, "corrections": 0,
                          "time_total": 0.0, "time_last": 0.0},
            })

        # Open on a plain number card so the first turn needs no special handling.
        index = next(i for i in range(len(self.deck) - 1, -1, -1)
                     if self.deck[i]["type"] == "number")
        first = self.deck.pop(index)
        self.discard = [first]
        self.active_color = first["color"]

        self.current = starter
        self.starter = starter
        self.turn = 1
        self.over = False
        self.winner: int | None = None
        self.end_reason: str | None = None
        self.history: list[dict] = []
        self._passes = 0

    # ---- queries ---------------------------------------------------------

    @property
    def top(self) -> dict:
        return self.discard[-1]

    def is_playable(self, card: dict) -> bool:
        if card["type"] == "wild":
            return True
        return card["color"] == self.active_color or card["value"] == self.top["value"]

    def playable(self, seat: int) -> list[dict]:
        return [c for c in self.players[seat]["hand"] if self.is_playable(c)]

    def view(self, seat: int) -> dict:
        """Everything a player is allowed to know on their turn."""
        me, opponent = self.players[seat], self.players[1 - seat]
        return {
            "name": me["meta"]["label"],
            "opponent_name": opponent["meta"]["label"],
            "hand": list(me["hand"]),
            "playable": self.playable(seat),
            "top": self.top,
            "active_color": self.active_color,
            "opponent_cards": len(opponent["hand"]),
            "deck_count": len(self.deck),
            "recent": [
                {"mine": e["seat"] == seat, "action": e["action"], "card": e["card"],
                 "chosen_color": e["chosen_color"], "effect": e["effect"]}
                for e in self.history[-8:]
            ],
        }

    # ---- built-in strategy (House Bot and the fallback for bad moves) ----

    def auto_decision(self, seat: int) -> Decision:
        hand = self.players[seat]["hand"]
        options = self.playable(seat)
        if not options:
            return Decision("draw", comment="Nothing fits, so I draw.")

        opponent_cards = len(self.players[1 - seat]["hand"])
        color_counts = Counter(c["color"] for c in hand if c["type"] != "wild")

        def score(card: dict) -> float:
            if card["type"] == "wild":
                # Hold wilds for later unless the opponent is about to go out.
                if opponent_cards <= 2 and card["value"] == "wild_draw4":
                    return 90
                return 5 if card["value"] == "wild" else 4
            points = 10 + color_counts[card["color"]] * 3
            if card["type"] == "action":
                points += 25 if opponent_cards <= 3 else 6
            else:
                points += int(card["value"]) * 0.4
            return points

        card = max(options, key=score)
        wild_color = None
        comment = f"Playing {card_label(card)}."
        if card["type"] == "wild":
            wild_color = self._best_color(hand, exclude=card)
            comment = f"Switching the color to {wild_color}."
        elif card["type"] == "action" and opponent_cards <= 3:
            comment = f"You're getting close, so here's a {VALUE_LABELS[card['value']]}."
        elif color_counts[card["color"]] > 1:
            comment = f"Staying on {card['color']} while I still hold more of it."
        return Decision("play", card["color"], card["value"], wild_color, comment)

    def _best_color(self, hand: list[dict], exclude: dict | None = None) -> str:
        counts = Counter(c["color"] for c in hand if c["type"] != "wild" and c is not exclude)
        if counts:
            return counts.most_common(1)[0][0]
        return self.rng.choice(COLORS)

    # ---- applying a turn -------------------------------------------------

    def apply(self, decision: Decision, elapsed: float = 0.0, note: str | None = None) -> dict:
        """Resolve the current player's decision and return the event describing it."""
        if self.over:
            raise ValueError("The game is already over.")

        seat = self.current
        me, opponent = self.players[seat], self.players[1 - seat]
        hand = me["hand"]
        options = self.playable(seat)

        correction = note
        attempted = None
        card = None
        wild_color = decision.wild_color

        if decision.action == "play":
            card = self._match(options, decision)
            if card is None:
                attempted = self._describe_attempt(decision)
                correction = correction or ("illegal_card" if options else "nothing_playable")
                fallback = self.auto_decision(seat)
                wild_color = fallback.wild_color
                card = self._match(options, fallback) if fallback.action == "play" else None

        event = {
            "turn": self.turn, "seat": seat, "action": None, "card": None,
            "chosen_color": None, "effect": None, "drew": 0, "victim_drew": 0,
            "reshuffled": False, "correction": correction, "attempted": attempted,
            "comment": (decision.comment or "").strip()[:400],
            "thinking": (decision.thinking or "").strip()[:6000],
            "elapsed": round(elapsed, 2), "at": time.strftime("%H:%M:%S"),
        }
        extra_turn = False

        if card is not None:
            hand.remove(card)
            self.discard.append(card)
            event["action"], event["card"] = "play", card
            me["stats"]["plays"] += 1
            self._passes = 0
            if card["type"] == "wild":
                if wild_color not in COLORS:
                    wild_color = self._best_color(hand)
                self.active_color = wild_color
                event["chosen_color"] = wild_color
            else:
                self.active_color = card["color"]

            if not hand:
                self.over, self.winner, self.end_reason = True, seat, "emptied_hand"
            elif card["value"] in ("skip", "reverse"):
                event["effect"], extra_turn = "skip", True
            elif card["value"] in ("draw2", "wild_draw4"):
                count = 2 if card["value"] == "draw2" else 4
                drawn = self._draw(count, event)
                opponent["hand"].extend(drawn)
                opponent["stats"]["drawn"] += len(drawn)
                event["effect"], event["victim_drew"], extra_turn = "draw", len(drawn), True
        else:
            drawn = self._draw(1, event)
            if drawn:
                hand.extend(drawn)
                me["stats"]["drawn"] += 1
                event["action"], event["drew"] = "draw", 1
                self._passes = 0
            else:
                event["action"] = "pass"
                self._passes += 1

        stats = me["stats"]
        stats["moves"] += 1
        stats["time_last"] = round(elapsed, 2)
        stats["time_total"] = round(stats["time_total"] + elapsed, 2)
        if correction:
            stats["corrections"] += 1

        if not self.over:
            if self._passes >= 2:
                self._end_on_count("stalemate")
            elif self.turn >= MAX_TURNS:
                self._end_on_count("turn_limit")

        if not self.over and not extra_turn:
            self.current = 1 - seat
        self.turn += 1

        event["hand_sizes"] = [len(p["hand"]) for p in self.players]
        self.history.append(event)
        return event

    def _match(self, options: list[dict], decision: Decision) -> dict | None:
        value = decision.value
        for card in options:
            if card["value"] != value:
                continue
            if card["type"] == "wild" or card["color"] == decision.color:
                return card
        return None

    @staticmethod
    def _describe_attempt(decision: Decision) -> str:
        value = VALUE_LABELS.get(decision.value or "", decision.value or "?")
        if decision.value in WILDS:
            return value
        return f"{(decision.color or '?').capitalize()} {value}"

    def _draw(self, count: int, event: dict) -> list[dict]:
        drawn = []
        for _ in range(count):
            if not self.deck:
                if len(self.discard) <= 1:
                    break
                top = self.discard.pop()
                self.deck, self.discard = self.discard, [top]
                self.rng.shuffle(self.deck)
                event["reshuffled"] = True
            drawn.append(self.deck.pop())
        return drawn

    def _end_on_count(self, reason: str) -> None:
        sizes = [len(p["hand"]) for p in self.players]
        self.over, self.end_reason = True, reason
        self.winner = None if sizes[0] == sizes[1] else sizes.index(min(sizes))

    # ---- serialization ---------------------------------------------------

    def public_state(self, with_history: bool = True) -> dict:
        state = {
            "id": self.id,
            "turn": self.turn,
            "current": self.current,
            "starter": self.starter,
            "over": self.over,
            "winner": self.winner,
            "end_reason": self.end_reason,
            "active_color": self.active_color,
            "top": self.top,
            "discard_tail": self.discard[-5:],
            "deck_count": len(self.deck),
            "players": [
                {
                    "seat": p["seat"],
                    "label": p["meta"]["label"],
                    "provider": p["meta"]["provider"],
                    "effort": p["meta"].get("effort"),
                    "hand": p["hand"],
                    "playable": ([c["id"] for c in self.playable(p["seat"])]
                                 if not self.over and p["seat"] == self.current else []),
                    "stats": p["stats"],
                }
                for p in self.players
            ],
        }
        if with_history:
            state["history"] = self.history
        return state
