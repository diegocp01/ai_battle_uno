"""Pure UNO rules engine for a two-player match.

No web or model code lives here, so the rules can be unit-tested on their own.

The rules follow the official two-player game:
- Match the live color or the value of the top card. Wild can always be played.
  Wild +4 can only be played when you hold no card of the live color.
- Skip and Reverse make the opponent miss a turn. +2 and Wild +4 make the
  opponent draw and miss a turn. There is no stacking.
- You may draw instead of playing. If the drawn card can be played, you may
  play it straight away or keep it; either way your turn then ends.
- Call UNO when you play your second-to-last card, or draw two cards.
- The opening card's effect applies to the first player. A Wild or Wild +4 is
  never used as the opening card.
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
UNO_PENALTY = 2
MAX_TURNS = 400
DECK_SIZE = 108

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
    """What a player wants to do.

    action is "play", "draw", or "keep" (keep the card just drawn and end the turn).
    """

    action: str = "draw"
    color: str | None = None
    value: str | None = None
    wild_color: str | None = None
    say_uno: bool = False
    comment: str = ""
    thinking: str = ""  # reasoning summary returned by the API, if any
    reasoning: str = ""  # reasoning the model wrote in its answer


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
                "stats": {"moves": 0, "plays": 0, "drawn": 0, "corrections": 0, "retries": 0,
                          "uno_calls": 0, "uno_penalties": 0, "time_total": 0.0, "time_last": 0.0},
            })

        self.starter = starter
        self.current = starter
        self.turn = 1
        self.over = False
        self.winner: int | None = None
        self.end_reason: str | None = None
        self.history: list[dict] = []
        self.pending: dict | None = None  # a card just drawn that may still be played
        self._passes = 0
        self.script: list[Decision] | None = None  # recorded moves, when replaying a log
        self.script_elapsed: list[float] = []

        # Turn over the opening card. Wild cards go back into the deck.
        first = self.deck.pop()
        while first["type"] == "wild":
            self.deck.insert(0, first)
            self.rng.shuffle(self.deck)
            first = self.deck.pop()
        self.discard = [first]
        self.active_color = first["color"]

        # The opening card's effect applies to the first player.
        self.opening = {"card": first, "seat": starter, "effect": None, "drawn": []}
        if first["value"] in ("skip", "reverse"):
            self.opening["effect"] = "skip"
            self.current = 1 - starter
        elif first["value"] == "draw2":
            drawn = [self.deck.pop() for _ in range(2)]
            self.players[starter]["hand"].extend(drawn)
            self.players[starter]["stats"]["drawn"] += 2
            self.opening.update(effect="draw", drawn=drawn)
            self.current = 1 - starter

    @classmethod
    def from_log(cls, start: dict, events: list[dict]) -> "Game":
        """Rebuild a logged game at its deal, ready to replay its recorded moves.

        start is the log's game_start record; events are its move events in order.
        The replay is exact until the discard pile is reshuffled, because the
        shuffle order of a reshuffle is not recorded.
        """
        game = cls.__new__(cls)
        game.id = f"replay-{start['game_id']}"
        game.rng = random.Random(0)
        game.deck = list(start["draw_pile_top_last"])
        game.players = [
            {"seat": seat, "meta": {**meta, "replay": True}, "hand": list(start["hands"][seat]),
             "stats": {"moves": 0, "plays": 0, "drawn": 0, "corrections": 0, "retries": 0,
                       "uno_calls": 0, "uno_penalties": 0, "time_total": 0.0, "time_last": 0.0}}
            for seat, meta in enumerate(start["players"])
        ]
        game.starter = start["starter"]
        game.current = start["first_to_move"]
        game.turn = 1
        game.over = False
        game.winner = None
        game.end_reason = None
        game.history = []
        game.pending = None
        game._passes = 0
        game.opening = start["opening"]
        game.discard = [start["opening"]["card"]]
        game.active_color = start["opening"]["card"]["color"]
        if start["opening"]["effect"] == "draw":
            game.players[game.starter]["stats"]["drawn"] += 2
        game.script = [Decision(
            action={"pass": "draw"}.get(e["action"], e["action"]),
            color=e["card"]["color"] if e["action"] == "play" else None,
            value=e["card"]["value"] if e["action"] == "play" else None,
            wild_color=e["chosen_color"], say_uno=e["uno"], comment=e["comment"],
            thinking=e.get("thinking") or "", reasoning=e.get("reasoning") or "",
        ) for e in events]
        game.script_elapsed = [e["elapsed"] for e in events]
        return game

    # ---- queries ---------------------------------------------------------

    @property
    def top(self) -> dict:
        return self.discard[-1]

    def _legal(self, card: dict, hand: list[dict]) -> bool:
        if card["value"] == "wild":
            return True
        if card["value"] == "wild_draw4":
            return not any(c["type"] != "wild" and c["color"] == self.active_color for c in hand)
        return card["color"] == self.active_color or card["value"] == self.top["value"]

    def playable(self, seat: int) -> list[dict]:
        """The cards this player may play right now."""
        hand = self.players[seat]["hand"]
        if self.pending is not None and seat == self.current:
            candidates = [c for c in hand if c["id"] == self.pending["id"]]
        else:
            candidates = hand
        return [c for c in candidates if self._legal(c, hand)]

    def unseen_counts(self, seat: int) -> dict[str, int]:
        """Per color, how many cards this player cannot see (draw pile plus opponent's hand)."""
        visible = self.players[seat]["hand"] + self.discard
        counts = Counter(c["color"] for c in build_deck())
        counts.subtract(Counter(c["color"] for c in visible))
        return {color: counts[color] for color in (*COLORS, "wild")}

    def view(self, seat: int) -> dict:
        """Everything a player is allowed to know on their turn."""
        me, opponent = self.players[seat], self.players[1 - seat]
        return {
            "seat": seat,
            "name": me["meta"]["label"],
            "opponent_name": opponent["meta"]["label"],
            "turn": self.turn,
            "hand": list(me["hand"]),
            "playable": self.playable(seat),
            "pending": self.pending if seat == self.current else None,
            "top": self.top,
            "active_color": self.active_color,
            "opponent_cards": len(opponent["hand"]),
            "deck_count": len(self.deck),
            "discard_count": len(self.discard),
            "unseen": self.unseen_counts(seat),
            "opening": self.opening,
            "history": self.history,
        }

    def problem(self, decision: Decision) -> str | None:
        """Why this decision is not a legal move, in words a player can act on, or None."""
        seat = self.current
        hand = self.players[seat]["hand"]
        if self.pending is not None:
            drawn = card_label(self.pending)
            if decision.action == "keep":
                return None
            if decision.action == "draw":
                return f"You already drew this turn. Play the {drawn} you drew, or keep it."
            if self._match(self.playable(seat), decision) is None:
                return f"Right after drawing, the only card you may play is the {drawn} you drew. Play it or keep it."
        elif decision.action == "keep":
            return "You can only keep a card right after drawing it. Play a legal card or draw."
        elif decision.action == "play":
            if self._match(self.playable(seat), decision) is None:
                return self._why_illegal(decision, hand)
        if decision.action == "play" and decision.value in WILDS and decision.wild_color not in COLORS:
            return "You played a wild card without choosing the next color. Set wild_color."
        return None

    def _why_illegal(self, decision: Decision, hand: list[dict]) -> str:
        attempt = self._describe_attempt(decision)
        held = [c for c in hand if c["value"] == decision.value
                and (c["type"] == "wild" or c["color"] == decision.color)]
        if not held:
            return f"You do not hold a {attempt}. Choose a card from your hand."
        if decision.value == "wild_draw4":
            return (f"Wild +4 may only be played when you hold no {self.active_color} card, "
                    f"and you do. Play another card or draw.")
        return (f"{attempt} does not match the live color ({self.active_color}) or the top card "
                f"({card_label(self.top)}). Play a legal card or draw.")

    # ---- built-in strategy (House Bot and the fallback for bad moves) ----

    def auto_decision(self, seat: int) -> Decision:
        hand = self.players[seat]["hand"]
        options = self.playable(seat)
        if not options:
            if self.pending is not None:
                return Decision("keep", comment="That card does not fit, so I keep it.")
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
        return Decision("play", card["color"], card["value"], wild_color,
                        say_uno=len(hand) == 2, comment=comment)

    def _best_color(self, hand: list[dict], exclude: dict | None = None) -> str:
        counts = Counter(c["color"] for c in hand if c["type"] != "wild" and c is not exclude)
        if counts:
            return counts.most_common(1)[0][0]
        return self.rng.choice(COLORS)

    # ---- applying a move -------------------------------------------------

    def apply(self, decision: Decision, elapsed: float = 0.0, note: str | None = None) -> dict:
        """Resolve the current player's decision and return the event describing it."""
        if self.over:
            raise ValueError("The game is already over.")

        seat = self.current
        me, opponent = self.players[seat], self.players[1 - seat]
        hand = me["hand"]
        options = self.playable(seat)
        pending = self.pending

        event = {
            "turn": self.turn, "seat": seat, "action": None, "card": None,
            "chosen_color": None, "effect": None, "drew": 0, "drawn_card": None,
            "can_play_drawn": False, "victim_drew": 0, "victim_cards": [],
            "uno": False, "uno_penalty": [], "reshuffled": False,
            "correction": note, "attempted": None, "retry": None,
            "comment": (decision.comment or "").strip()[:400],
            "thinking": (decision.thinking or "").strip()[:6000],
            "reasoning": (decision.reasoning or "").strip()[:4000],
            "elapsed": round(elapsed, 2), "at": time.strftime("%H:%M:%S"),
        }

        # Decide what actually happens, correcting anything illegal.
        action = decision.action
        card = None
        wild_color = decision.wild_color
        if action == "play":
            card = self._match(options, decision)
            if card is None:
                event["attempted"] = self._describe_attempt(decision)
                event["correction"] = event["correction"] or "illegal_card"
                fallback = self.auto_decision(seat)
                action, wild_color = fallback.action, fallback.wild_color
                card = self._match(options, fallback) if action == "play" else None
                if action != "play" and pending is None:
                    action = "draw"
        elif action == "keep" and pending is None:
            event["correction"] = event["correction"] or "illegal_keep"
            action = "draw"
        elif action == "draw" and pending is not None:
            event["correction"] = event["correction"] or "illegal_draw"
            action = "keep"

        self.pending = None
        turn_over = True

        if action == "play" and card is not None:
            turn_over = self._play(seat, card, wild_color, decision.say_uno, event)
        elif action == "keep":
            event["action"] = "keep"
            event["card"] = pending
        else:
            drawn = self._draw(1, event)
            if drawn:
                hand.extend(drawn)
                me["stats"]["drawn"] += 1
                event["action"], event["drew"], event["drawn_card"] = "draw", 1, drawn[0]
                self._passes = 0
                if self._legal(drawn[0], hand):
                    # The player may still play the card they just drew.
                    self.pending = drawn[0]
                    event["can_play_drawn"] = True
                    turn_over = False
            else:
                event["action"] = "pass"
                self._passes += 1

        stats = me["stats"]
        stats["moves"] += 1
        stats["time_last"] = round(elapsed, 2)
        stats["time_total"] = round(stats["time_total"] + elapsed, 2)
        if event["correction"]:
            stats["corrections"] += 1

        if not self.over:
            if self._passes >= 2:
                self._end_on_count("stalemate")
            elif self.turn >= MAX_TURNS:
                self._end_on_count("turn_limit")

        if self.over:
            # The final move still completes a turn, so turn counts stay consistent.
            self.pending = None
            self.turn += 1
        elif turn_over:
            if event["effect"] is None:
                self.current = 1 - seat
            self.turn += 1

        event["hand_sizes"] = [len(p["hand"]) for p in self.players]
        self.history.append(event)
        return event

    def _play(self, seat: int, card: dict, wild_color: str | None, say_uno: bool, event: dict) -> bool:
        me, opponent = self.players[seat], self.players[1 - seat]
        hand = me["hand"]
        hand.remove(card)
        self.discard.append(card)
        event["action"], event["card"] = "play", card
        me["stats"]["plays"] += 1
        self._passes = 0

        if card["type"] == "wild":
            if wild_color not in COLORS:
                wild_color = self._best_color(hand)
                event["correction"] = event["correction"] or "no_wild_color"
            self.active_color = wild_color
            event["chosen_color"] = wild_color
        else:
            self.active_color = card["color"]

        if not hand:
            self.over, self.winner, self.end_reason = True, seat, "emptied_hand"
            return True

        # UNO: a player down to one card must have called it, or draws two.
        if len(hand) == 1:
            if say_uno:
                event["uno"] = True
                me["stats"]["uno_calls"] += 1
            else:
                penalty = self._draw(UNO_PENALTY, event)
                hand.extend(penalty)
                me["stats"]["drawn"] += len(penalty)
                me["stats"]["uno_penalties"] += 1
                event["uno_penalty"] = penalty

        if card["value"] in ("skip", "reverse"):
            event["effect"] = "skip"
        elif card["value"] in ("draw2", "wild_draw4"):
            drawn = self._draw(2 if card["value"] == "draw2" else 4, event)
            opponent["hand"].extend(drawn)
            opponent["stats"]["drawn"] += len(drawn)
            event["effect"], event["victim_drew"], event["victim_cards"] = "draw", len(drawn), drawn
        return True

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
            "opening": self.opening,
            "pending": self.pending,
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
