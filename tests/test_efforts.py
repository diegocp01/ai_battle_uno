import unittest
from unittest.mock import patch

from app import app
import providers


class EffortTests(unittest.TestCase):
    def test_config_and_validation_agree_for_each_model(self):
        config = app.test_client().get("/api/config").get_json()
        for model in config["models"]:
            key = model["key"]
            levels = ["low", "medium", "high", "xhigh", "max"]
            if key in ("gpt-6.1-terra", "gpt-6-luna"):
                levels.insert(0, "none")
            elif key == "house-bot":
                levels = []
            with self.subTest(model=key):
                self.assertEqual(model["efforts"], levels)
                for level in levels:
                    player = providers.resolve_player({"model": key, "effort": level})
                    self.assertEqual(player["effort"], level)
                self.assertEqual(providers.resolve_player({"model": key})["effort"],
                                 "low" if levels else None)

    def test_explicit_unsupported_effort_is_rejected_before_start(self):
        response = app.test_client().post("/api/games", json={"players": [
            {"model": "gpt-6.2-astra", "effort": "none"}, {"model": "house-bot"}]})
        self.assertEqual(response.status_code, 400)
        self.assertIn("none", response.get_json()["error"])

    def test_custom_models(self):
        known = {"model": "custom-openai", "custom_id": "gpt-6-luna", "effort": "none"}
        self.assertEqual(providers.resolve_player(known)["effort"], "none")
        unknown = {"model": "custom-openai", "custom_id": "unlisted"}
        self.assertIsNone(providers.resolve_player(unknown)["effort"])

    def test_sdk_requests_receive_the_selected_effort(self):
        class RequestCaptured(Exception):
            pass

        with patch.dict("os.environ", {"OPENAI_API_KEY": "test"}), \
                patch.object(providers, "_openai_client") as client:
            send = client.return_value.responses.parse
            send.side_effect = RequestCaptured
            for key, level in [("gpt-6.2-astra", "max"), ("gpt-6-luna", "none")]:
                player = providers.resolve_player({"model": key, "effort": level})
                with self.assertRaises(RequestCaptured):
                    providers._openai_move(player, "test", {})
                self.assertEqual(send.call_args.kwargs["reasoning"]["effort"], level)

        with patch.object(providers, "_anthropic_client") as client:
            send = client.return_value.beta.messages.create
            send.side_effect = RequestCaptured
            player = providers.resolve_player({"model": "claude-fable-5-2", "effort": "xhigh"})
            with self.assertRaises(RequestCaptured):
                providers._anthropic_move(player, "test", {})
            self.assertEqual(send.call_args.kwargs["output_config"]["effort"], "xhigh")
