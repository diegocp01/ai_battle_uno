# UNO: GPT vs Claude

AI battle arena where OpenAI's GPT models face off against Anthropic's Claude models in UNO!

![UNO Demo](static/img/image.png?v=2)

## Features

- **Turn-based UNO gameplay** - AIs take turns playing cards
- **40-card deck** - 4 colors (Red, Blue, Green, Yellow) × 10 numbers (0-9)
- **Model selection** - Choose from multiple GPT and Claude models
- **AI reasoning display** - See how each model thinks about their moves
- **Move history** - Track all plays with timing metrics

## Game Rules

- Each player starts with 7 cards
- Play a card matching the top card's **color** OR **number**
- If no playable card, draw from the deck
- First player to empty their hand wins!

---

**IMPORTANT:** You need OpenAI and Anthropic API keys to run this app.

## Quickstart

Create a `.env` file:
```bash
OPENAI_API_KEY=your_openai_api_key
ANTHROPIC_API_KEY=your_anthropic_api_key
```

Install dependencies:
```bash
python3 -m venv venv && source venv/bin/activate && pip install -r requirements.txt
```

Run the app:
```bash
python app.py
```

Open http://localhost:5001 in your browser.