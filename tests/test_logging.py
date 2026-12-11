import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import app as server
import gamelog
import providers
from engine import Decision


def fake_openai(player, prompt, record):
    """Stands in for the OpenAI call: answers like a model, first illegally, then legally."""
    record.update(request={"model": player["model_id"]}, response={"fake": True},
                  usage={"input_tokens": 10, "output_tokens": 5}, request_id="req_test",
                  api_reasoning="summary text")
    if "not a legal move" not in prompt:
        return Decision("play", "green", "4", reasoning="bad idea", comment="oops")
    return Decision("draw", reasoning="drawing instead", comment="I draw.", thinking="summary text")


class LoggingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patches = [mock.patch.object(gamelog, "LOG_DIR", Path(self.tmp.name)),
                        mock.patch.object(providers.time, "sleep", lambda _s: None)]
        for p in self.patches:
            p.start()
        self.client = server.app.test_client()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def records(self, game):
        path = Path(self.tmp.name) / Path(game["log_file"]).name
        return [json.loads(line) for line in path.read_text().splitlines()]

    def test_bot_game_is_logged_from_deal_to_result(self):
        game = self.client.post("/api/games", json={"players": [{"model": "house-bot"}] * 2}).get_json()["game"]
        for _ in range(1000):
            data = self.client.post(f"/api/games/{game['id']}/move", json={}).get_json()
            if data["game"]["over"]:
                break
        records = self.records(game)
        kinds = [r["type"] for r in records]
        self.assertEqual(kinds[0], "game_start")
        self.assertEqual(kinds[-1], "game_end")
        start = records[0]
        self.assertIn("UNO", start["system_prompt"])
        self.assertEqual(len(start["hands"]), 2)
        total = len(start["draw_pile_top_last"]) + 1 + sum(len(h) for h in start["hands"])
        self.assertEqual(total, 108)
        moves = [r for r in records if r["type"] == "move"]
        self.assertEqual(len(moves), sum(p["stats"]["moves"] for p in data["game"]["players"]))
        self.assertTrue(all("table" in m and len(m["table"]["hands"]) == 2 for m in moves))

    def test_model_calls_log_prompt_response_reasoning_and_retry(self):
        with mock.patch.object(providers, "_openai_move", fake_openai), \
                mock.patch.dict("os.environ", {"OPENAI_API_KEY": "sk-fake-key-123"}):
            game = self.client.post("/api/games", json={"players": [
                {"model": "gpt-6-luna"}, {"model": "house-bot"}]}).get_json()["game"]
            # Make sure seat 0 moves and has no green 4 to play.
            g = server.GAMES[game["id"]]
            g.current = 0
            g.players[0]["hand"] = [c for c in g.players[0]["hand"] if not (c["color"] == "green" and c["value"] == "4")]
            data = self.client.post(f"/api/games/{game['id']}/move", json={}).get_json()
        self.assertTrue(data["event"]["retry"])
        records = self.records(game)
        calls = [r for r in records if r["type"] == "model_call"]
        self.assertEqual([c["attempt"] for c in calls], [1, 2])
        self.assertIsNone(calls[0]["retry_feedback"])
        self.assertIn("not a legal move", calls[1]["user_prompt"])
        for call in calls:
            self.assertIn("Your hand", call["user_prompt"])
            self.assertEqual(call["request_id"], "req_test")
            self.assertEqual(call["api_reasoning"], "summary text")
            self.assertIn("reasoning", call["parsed_move"])
        self.assertIn("illegal_answer", [r["type"] for r in records])
        move = next(r for r in records if r["type"] == "move")
        self.assertEqual(move["event"]["reasoning"], "drawing instead")
        self.assertEqual(move["model_calls"], 2)
        self.assertNotIn("sk-fake-key-123", json.dumps(records))  # the key never reaches the log


if __name__ == "__main__":
    unittest.main()


class ReplayTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patches = [mock.patch.object(gamelog, "LOG_DIR", Path(self.tmp.name)),
                        mock.patch.object(providers.time, "sleep", lambda _s: None),
                        mock.patch.object(server.time, "sleep", lambda _s: None)]
        for p in self.patches:
            p.start()
        self.client = server.app.test_client()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def play_to_end(self, game_id):
        events = []
        for _ in range(1000):
            data = self.client.post(f"/api/games/{game_id}/move", json={}).get_json()
            events.append(data["event"])
            if data["game"]["over"]:
                return events, data["game"]
        self.fail("game did not finish")

    def test_replay_reproduces_a_logged_game_without_calling_models(self):
        for _ in range(5):
            game = self.client.post("/api/games", json={"players": [{"model": "house-bot"}] * 2}).get_json()["game"]
            original, final = self.play_to_end(game["id"])
            if not any(e["reshuffled"] for e in original):
                break
        name = Path(game["log_file"]).name
        self.assertIn(name, self.client.get("/api/logs").get_json()["logs"])

        with mock.patch.object(providers, "choose_move", side_effect=AssertionError("no model calls in a replay")):
            replay = self.client.post("/api/replays", json={"log": name}).get_json()["game"]
            self.assertEqual(replay["replay_of"], name)
            self.assertEqual([p["hand"] for p in replay["players"]], [p["hand"] for p in game["players"]])
            replayed, replay_final = self.play_to_end(replay["id"])

        keys = ("turn", "seat", "action", "card", "chosen_color", "drawn_card", "uno", "uno_penalty",
                "victim_cards", "comment", "hand_sizes")
        self.assertEqual([{k: e[k] for k in keys} for e in replayed], [{k: e[k] for k in keys} for e in original])
        self.assertEqual((replay_final["winner"], replay_final["turn"]), (final["winner"], final["turn"]))
        self.assertEqual(len(list(Path(self.tmp.name).glob("*.jsonl"))), 1)  # a replay writes no new log

    def test_replay_only_opens_files_in_the_log_folder(self):
        for name in ("../app.py", "/etc/passwd", "missing.jsonl"):
            self.assertEqual(self.client.post("/api/replays", json={"log": name}).status_code, 404)
