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

## House rules

- Two players, seven cards each. The first card turned over is always a number card.
- Play a card that matches the live color or the value of the top card. Wilds always play.
- Skip and Reverse both give the player another turn. +2 and Wild +4 make the opponent draw and miss a turn.
- A player who draws takes one card and the turn passes. Drawing by choice is allowed.
- If a model asks for a card it cannot legally play, the table plays a legal card for it and marks the move as corrected. Corrected moves are counted in the end-of-game stats.
- If a model call fails, the game stops on that turn and lets you retry or auto-play it.
- The game ends when a hand is empty. If nobody can move, or after 400 turns, the smaller hand wins.

## Project layout

| File | What it does |
| --- | --- |
| `engine.py` | The rules, with no web or model code |
| `providers.py` | The model list, the prompt, and the OpenAI and Anthropic calls |
| `app.py` | The Flask server and JSON API |
| `templates/`, `static/` | The interface |
| `tests/` | Rule tests: `python -m unittest discover -s tests -t .` |

To offer another model in the setup screen, add a line to `MODELS` in `providers.py`.
