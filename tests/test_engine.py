import random
import unittest

from engine import Decision, Game, build_deck


def new_game(seed=1):
    players = [{"label": "A", "provider": "bot"}, {"label": "B", "provider": "bot"}]
    return Game(players, rng=random.Random(seed))


def card(color, value, id=900):
    kind = "wild" if color == "wild" else ("number" if value.isdigit() else "action")
    return {"id": id, "color": color, "value": value, "type": kind}


def setup(game, hand_a, hand_b, top):
    game.players[0]["hand"] = list(hand_a)
    game.players[1]["hand"] = list(hand_b)
    game.discard = [top]
    game.active_color = top["color"]
    game.current = 0


class EngineTests(unittest.TestCase):
    def test_deck_and_deal(self):
        self.assertEqual(len(build_deck()), 108)
        game = new_game()
        self.assertEqual([len(p["hand"]) for p in game.players], [7, 7])
        self.assertEqual(game.top["type"], "number")
        self.assertEqual(len(game.deck), 108 - 15)

    def test_number_play_passes_turn(self):
        game = new_game()
        setup(game, [card("red", "5", 1), card("blue", "1", 2)], [card("red", "9", 3)], card("red", "2"))
        event = game.apply(Decision("play", "red", "5"))
        self.assertEqual(event["action"], "play")
        self.assertEqual(game.current, 1)
        self.assertEqual(game.active_color, "red")

    def test_skip_and_draw2_keep_the_turn(self):
        game = new_game()
        setup(game, [card("red", "skip", 1), card("red", "draw2", 2), card("blue", "1", 4)],
              [card("green", "9", 3)], card("red", "2"))
        self.assertEqual(game.apply(Decision("play", "red", "skip"))["effect"], "skip")
        self.assertEqual(game.current, 0)
        event = game.apply(Decision("play", "red", "draw2"))
        self.assertEqual((event["effect"], event["victim_drew"]), ("draw", 2))
        self.assertEqual(len(game.players[1]["hand"]), 3)
        self.assertEqual(game.current, 0)

    def test_wild_sets_color(self):
        game = new_game()
        setup(game, [card("wild", "wild_draw4", 1), card("green", "1", 2)], [card("red", "9", 3)], card("red", "2"))
        event = game.apply(Decision("play", "wild", "wild_draw4", "green"))
        self.assertEqual(event["chosen_color"], "green")
        self.assertEqual(game.active_color, "green")
        self.assertEqual(len(game.players[1]["hand"]), 5)
        self.assertTrue(game._legal(card("green", "7"), []))
        self.assertFalse(game._legal(card("red", "7"), []))

    def test_illegal_card_is_corrected_with_effects(self):
        game = new_game()
        setup(game, [card("red", "skip", 1), card("blue", "1", 2)], [card("green", "9", 3)], card("red", "2"))
        event = game.apply(Decision("play", "blue", "1"))
        self.assertEqual(event["correction"], "illegal_card")
        self.assertEqual(event["attempted"], "Blue 1")
        self.assertEqual(event["card"]["value"], "skip")
        self.assertEqual(event["effect"], "skip")
        self.assertEqual(game.current, 0)

    def test_win(self):
        game = new_game()
        setup(game, [card("red", "5", 1)], [card("red", "9", 3)], card("red", "2"))
        game.apply(Decision("play", "red", "5"))
        self.assertTrue(game.over)
        self.assertEqual(game.winner, 0)
        with self.assertRaises(ValueError):
            game.apply(Decision("draw"))

    def test_draw_reshuffles_discard(self):
        game = new_game()
        setup(game, [card("blue", "1", 1)], [card("blue", "9", 3)], card("red", "2"))
        game.discard = [card("green", "4", 10), card("green", "5", 11), card("red", "2", 12)]
        game.deck = []
        event = game.apply(Decision("draw"))
        self.assertTrue(event["reshuffled"])
        self.assertEqual(event["action"], "draw")
        self.assertEqual(len(game.discard), 1)
        self.assertEqual(len(game.deck), 1)

    def test_stalemate_ends_game(self):
        game = new_game()
        setup(game, [card("blue", "1", 1)], [card("blue", "9", 3), card("blue", "8", 4)], card("red", "2"))
        game.deck = []
        self.assertEqual(game.apply(Decision("draw"))["action"], "pass")
        game.apply(Decision("draw"))
        self.assertTrue(game.over)
        self.assertEqual((game.end_reason, game.winner), ("stalemate", 0))

    def test_bot_games_always_finish_with_108_cards(self):
        for seed in range(60):
            game = new_game(seed)
            while not game.over:
                game.apply(game.auto_decision(game.current))
                total = len(game.deck) + len(game.discard) + sum(len(p["hand"]) for p in game.players)
                self.assertEqual(total, 108)
            self.assertIsNotNone(game.end_reason)


if __name__ == "__main__":
    unittest.main()


class OfficialRuleTests(unittest.TestCase):
    def test_wild_draw4_only_without_live_color(self):
        game = new_game()
        setup(game, [card("wild", "wild_draw4", 1), card("red", "9", 2), card("blue", "1", 4)],
              [card("green", "9", 3)], card("red", "2"))
        self.assertNotIn(1, [c["id"] for c in game.playable(0)])
        self.assertIn("Wild +4 may only be played", game.problem(Decision("play", "wild", "wild_draw4", "blue")))
        game.players[0]["hand"] = [card("wild", "wild_draw4", 1), card("blue", "1", 4)]
        self.assertIn(1, [c["id"] for c in game.playable(0)])
        self.assertIsNone(game.problem(Decision("play", "wild", "wild_draw4", "blue")))

    def test_drawn_card_can_be_played_in_the_same_turn(self):
        game = new_game()
        setup(game, [card("blue", "1", 1), card("blue", "2", 2)], [card("green", "9", 3)], card("red", "2"))
        game.deck = [card("red", "7", 50)]
        event = game.apply(Decision("draw"))
        self.assertTrue(event["can_play_drawn"])
        self.assertEqual((game.current, game.turn), (0, 1))
        self.assertEqual([c["id"] for c in game.playable(0)], [50])
        self.assertIn("already drew", game.problem(Decision("draw")))
        self.assertIn("only card you may play", game.problem(Decision("play", "blue", "1")))
        event = game.apply(Decision("play", "red", "7"))
        self.assertEqual(event["card"]["id"], 50)
        self.assertEqual((game.current, game.turn, event["turn"]), (1, 2, 1))

    def test_keep_the_drawn_card(self):
        game = new_game()
        setup(game, [card("blue", "1", 1)], [card("green", "9", 3)], card("red", "2"))
        game.deck = [card("red", "7", 50)]
        game.apply(Decision("draw"))
        event = game.apply(Decision("keep"))
        self.assertEqual(event["action"], "keep")
        self.assertEqual(len(game.players[0]["hand"]), 2)
        self.assertEqual(game.current, 1)
        self.assertIsNone(game.pending)

    def test_unplayable_drawn_card_ends_the_turn(self):
        game = new_game()
        setup(game, [card("blue", "1", 1)], [card("green", "9", 3)], card("red", "2"))
        game.deck = [card("green", "7", 50)]
        event = game.apply(Decision("draw"))
        self.assertFalse(event["can_play_drawn"])
        self.assertEqual(game.current, 1)
        self.assertIn("only keep a card right after drawing", game.problem(Decision("keep")))

    def test_uno_call_and_penalty(self):
        game = new_game()
        setup(game, [card("red", "5", 1), card("red", "6", 2)], [card("red", "9", 3)], card("red", "2"))
        event = game.apply(Decision("play", "red", "5", say_uno=True))
        self.assertTrue(event["uno"])
        self.assertEqual(len(game.players[0]["hand"]), 1)

        game = new_game()
        setup(game, [card("red", "5", 1), card("red", "6", 2)], [card("red", "9", 3)], card("red", "2"))
        event = game.apply(Decision("play", "red", "5"))
        self.assertEqual(len(event["uno_penalty"]), 2)
        self.assertEqual(len(game.players[0]["hand"]), 3)
        self.assertEqual(game.players[0]["stats"]["uno_penalties"], 1)

    def test_wild_without_color_is_a_problem(self):
        game = new_game()
        setup(game, [card("wild", "wild", 1), card("blue", "1", 2), card("blue", "3", 4)],
              [card("green", "9", 3)], card("red", "2"))
        self.assertIn("without choosing", game.problem(Decision("play", "wild", "wild")))
        event = game.apply(Decision("play", "wild", "wild"))
        self.assertEqual(event["correction"], "no_wild_color")
        self.assertEqual(game.active_color, "blue")

    def test_card_not_in_hand_is_a_problem(self):
        game = new_game()
        setup(game, [card("red", "5", 1), card("blue", "1", 2)], [card("green", "9", 3)], card("red", "2"))
        self.assertIn("do not hold", game.problem(Decision("play", "green", "4")))
        self.assertIn("does not match", game.problem(Decision("play", "blue", "1")))
        self.assertIsNone(game.problem(Decision("play", "red", "5")))

    def test_opening_effects(self):
        seen = set()
        for seed in range(400):
            game = new_game(seed)
            effect = game.opening["effect"]
            seen.add(effect)
            self.assertNotEqual(game.top["type"], "wild")
            self.assertEqual(game.active_color, game.top["color"])
            if effect is None:
                self.assertEqual(game.current, 0)
            else:
                self.assertEqual(game.current, 1)
            if effect == "draw":
                self.assertEqual(len(game.players[0]["hand"]), 9)
            total = len(game.deck) + len(game.discard) + sum(len(p["hand"]) for p in game.players)
            self.assertEqual(total, 108)
        self.assertEqual(seen, {None, "skip", "draw"})


class PromptTests(unittest.TestCase):
    def test_prompt_has_full_memory_and_hides_the_opponent_hand(self):
        from providers import build_prompt

        game = new_game(5)
        while not game.over and len(game.history) < 30:
            decision = game.auto_decision(game.current)
            decision.comment = f"note {len(game.history)}"
            game.apply(decision)
        seat = game.current
        prompt = build_prompt(game.view(seat))
        # Every move so far is listed, not just the last few.
        for event in game.history:
            self.assertIn(f"Turn {event['turn']}.", prompt)
        # Only this player's own notes are repeated back to it.
        for event in game.history:
            line = f'Your note: "{event["comment"]}"'
            self.assertEqual(line in prompt, event["seat"] == seat)
        # The opponent's hand never appears.
        hand_section = prompt.split("Your hand")[1].split("Your opponent holds")[0]
        for c in game.players[seat]["hand"]:
            self.assertIn(f'card_color="{c["color"]}", card_value="{c["value"]}"', hand_section)
        self.assertEqual(hand_section.count("card_color="), len(game.players[seat]["hand"]))
        self.assertIn(f"Your opponent holds {len(game.players[1 - seat]['hand'])} card", prompt)
        self.assertIn(f"Live color: {game.active_color}", prompt)

    def test_opponent_draws_stay_hidden(self):
        from providers import _history_line

        game = new_game()
        setup(game, [card("blue", "1", 1)], [card("green", "9", 3)], card("red", "2"))
        game.deck = [card("green", "7", 50)]
        event = game.apply(Decision("draw"))
        self.assertIn("You drew Green 7", _history_line(event, 0))
        self.assertNotIn("Green 7", _history_line(event, 1))
        self.assertIn("Opponent drew a card", _history_line(event, 1))


class TurnCountTests(unittest.TestCase):
    def test_turn_count_includes_the_winning_move(self):
        game = new_game()
        setup(game, [card("red", "5", 1), card("red", "6", 2)], [card("blue", "9", 3), card("blue", "8", 4)], card("red", "2"))
        game.apply(Decision("play", "red", "5", say_uno=True))   # turn 1
        game.apply(Decision("draw"))                              # turn 2
        event = game.apply(Decision("play", "red", "6"))          # turn 3, wins
        self.assertTrue(game.over)
        self.assertEqual(event["turn"], 3)
        self.assertEqual(game.turn - 1, 3)

    def test_prompt_explains_why_wild_draw4_is_legal(self):
        from providers import build_prompt
        game = new_game()
        setup(game, [card("wild", "wild_draw4", 1), card("blue", "1", 2)], [card("green", "9", 3)], card("red", "2"))
        self.assertIn("Wild +4", build_prompt(game.view(0)).split("Cards you may play:")[1])
        self.assertIn("(allowed: you hold no red card)", build_prompt(game.view(0)))
