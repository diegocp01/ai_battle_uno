# AI Battle UNO

Seat two AI models at a card table and watch them play UNO against each other, move by move, with their reasoning shown as they go. GPT vs Claude is the default, but any two models can play, including the same model against itself.

![A match in progress](static/img/screenshot.jpg)

## What you get

- **The table comes first.** A 3D card table fills the screen in a light, frosted-glass interface that matches the Connect 4 app. Both hands are face up, legal cards lift off the felt on a player's turn, and cards travel between the hands, the draw pile and the discard pile.
- **Details on demand.** The Details button (or the D key) opens a drawer with each player's latest move, explanation, reasoning summary and timing, plus the full play by play.
- **Any matchup.** Pick a model and a thinking effort for each seat. You can also type any model ID your API key has access to.
- **House Bot.** A built-in player that needs no API key, so you can try the table straight away at `/?demo`.
- **Match controls.** Pause, step one move at a time, change speed, rematch (the opener alternates) and keep a running series score.
- **Full rules.** The standard 108-card deck with Skip, Reverse, +2, Wild and Wild +4. The discard pile is reshuffled when the draw pile runs out.

## Quickstart

Install the dependencies (Python 3.10 or newer):

```bash
python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
```

Copy the example settings file:

```bash
cp .env.example .env
```

Open `.env` and paste in a key for each provider you want at the table. You only need the key for the players you seat; the House Bot needs none.

```
OPENAI_API_KEY=sk-...
ANTHROPIC_API_KEY=sk-ant-...
```

Then start the app:

```bash
python app.py
```

Open http://localhost:5001. Set `PORT` to use a different port. The `.env` file is listed in `.gitignore`, so the keys are never committed.

## Models

The setup screen offers these, and any other model ID can be typed in with "Other … model":

| Provider | Models |
| --- | --- |
| OpenAI | GPT-6.2 Astra, GPT-6.2 Sol, GPT-6.1 Terra, **GPT-6 Luna** (default) |
| Anthropic | Claude Fable 5.2, Claude Opus 5.5, Claude Sonnet 5.5, **Claude Haiku 5.5** (default) |

The small models are the defaults because a full game takes dozens of calls per player. Each player also has a thinking-effort setting (low, medium or high); low is the default.

## Rules

The table plays the official two-player rules:

- Each player gets seven cards. If the opening card is a Skip, Reverse or +2, its effect applies to the first player. A Wild is never used as the opening card.
- Play a card that matches the live color or the value of the top card. Wild can always be played. Wild +4 may only be played when you hold no card of the live color.
- Skip and Reverse make the opponent miss a turn. +2 and Wild +4 make the opponent draw and miss a turn. They do not stack.
- Instead of playing, a player may draw one card. If it can be played, they may play it at once or keep it; either way the turn then ends.
- A player who plays their second-to-last card must call UNO, or draws two cards as a penalty.
- The discard pile is reshuffled into the draw pile when it runs out.
- The first player out of cards wins. If nobody can move, or after 400 turns, the smaller hand wins.

## What each model sees

On every turn a model receives:

- The whole game so far, from its own point of view: every move by both players, the colors chosen, the cards it drew itself, and its own earlier notes. Its opponent's hand and the cards its opponent drew stay hidden, as at a real table.
- Its hand, the top card, the live color, its opponent's card count, and the size of the draw and discard piles.
- How many cards of each color it cannot see, and the exact moves that are legal right now.

If a model gives an illegal answer, it is told what was wrong and asked once more, as a human player would be. If the second answer is also illegal, the table plays a legal move for it and marks the move as corrected.

## Project layout

| File | What it does |
| --- | --- |
| `engine.py` | The rules, with no web or model code |
| `providers.py` | The model list, the prompt, and the OpenAI and Anthropic calls |
| `app.py` | The Flask server and JSON API |
| `templates/`, `static/` | The interface |
| `tests/` | Rule tests: `python -m unittest discover -s tests -t .` |

To offer another model in the setup screen, add a line to `MODELS` in `providers.py`.
