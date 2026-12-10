"""Print a game log as a readable timeline.

Usage:
    python scripts/read_log.py                 # the newest log in logs/
    python scripts/read_log.py logs/<file>.jsonl
    python scripts/read_log.py --prompts       # also print every prompt sent
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

LOGS = Path(__file__).resolve().parent.parent / "logs"
LABELS = {"skip": "Skip", "reverse": "Reverse", "draw2": "+2", "wild": "Wild", "wild_draw4": "Wild +4"}


def card(c: dict | None) -> str:
    if not c:
        return ""
    name = LABELS.get(c["value"], c["value"])
    return name if c["color"] == "wild" else f"{c['color'].capitalize()} {name}"


def hand(cards: list[dict]) -> str:
    return ", ".join(card(c) for c in cards)


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    show_prompts = "--prompts" in sys.argv
    path = Path(args[0]) if args else max(LOGS.glob("*.jsonl"), key=lambda p: p.stat().st_mtime)
    records = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    names = {}
    for r in records:
        kind = r["type"]
        if kind == "game_start":
            names = {p["seat"]: p["label"] for p in r["players"]}
            print(f"Game {r['game_id']}  ({path.name}, app {r.get('app_commit')})")
            for p in r["players"]:
                print(f"  Seat {p['seat']}: {p['label']}  {p['provider']} {p.get('model_id') or ''} effort={p.get('effort')}")
            o = r["opening"]
            print(f"  Opening card: {card(o['card'])}  effect={o['effect']}  first to move: {names[r['first_to_move']]}")
            for seat, cards in enumerate(r["hands"]):
                print(f"  Dealt to {names[seat]}: {hand(cards)}")
            print()
        elif kind == "model_call":
            usage = r.get("usage") or {}
            tokens = f"in {usage.get('input_tokens')} out {usage.get('output_tokens')}"
            status = f"ERROR {r['error']}" if r.get("error") else f"{r.get('latency_s')}s, {tokens}"
            print(f"    call #{r['attempt']} {r['model']} ({status}) request {r.get('request_id')}")
            if r.get("retry_feedback"):
                print(f"      told: {r['retry_feedback']}")
            if show_prompts:
                print("      ---- prompt ----\n      " + r["user_prompt"].replace("\n", "\n      "))
            move = r.get("parsed_move") or {}
            if move.get("reasoning"):
                print(f"      reasoning: {move['reasoning']}")
            if r.get("api_reasoning"):
                print("      API reasoning summary: " + r["api_reasoning"].replace("\n", " ")[:600])
            elif not r.get("error"):
                print("      API reasoning summary: (none returned)")
        elif kind == "illegal_answer":
            print(f"    ILLEGAL: {r['problem']}")
        elif kind == "move":
            e = r["event"]
            what = e["action"] + (f" {card(e['card'])}" if e["card"] else "")
            if e.get("drawn_card"):
                what += f" ({card(e['drawn_card'])})"
            extras = [f"chose {e['chosen_color']}" if e["chosen_color"] else "",
                      "UNO" if e["uno"] else "", f"UNO penalty +{len(e['uno_penalty'])}" if e["uno_penalty"] else "",
                      f"opponent +{e['victim_drew']}" if e["victim_drew"] else "",
                      "opponent skipped" if e["effect"] == "skip" else "",
                      f"CORRECTED ({e['correction']})" if e["correction"] else ""]
            t = r["table"]
            print(f"  Turn {e['turn']:>3}  {names[e['seat']]:<18} {what:<28} {'  '.join(x for x in extras if x)}")
            print(f"           says: {e['comment']}")
            print(f"           table after: top {card(t['top'])}, live {t['active_color']}, "
                  f"hands {[len(h) for h in t['hands']]}, draw pile {t['deck_count']}\n")
        elif kind in ("error", "autoplay"):
            print(f"  !! {kind}: {r.get('message') or r.get('decision')}")
        elif kind == "game_end":
            winner = names.get(r["winner"], "nobody")
            print(f"Game over after {r['turns']} turns: {winner} wins ({r['end_reason']})")
            for p in r["players"]:
                s = p["stats"]
                print(f"  {p['label']}: {p['cards_left']} cards left, moves {s['moves']}, retries {s['retries']}, "
                      f"corrections {s['corrections']}, UNO calls {s['uno_calls']}, UNO penalties {s['uno_penalties']}, "
                      f"time {s['time_total']}s")


if __name__ == "__main__":
    main()
