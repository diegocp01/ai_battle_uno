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
        self.assertTrue(game.is_playable(card("green", "7")))
        self.assertFalse(game.is_playable(card("red", "7")))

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
