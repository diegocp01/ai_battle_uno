from flask import Flask, render_template, jsonify, request
import random
from datetime import datetime
import time
import os

# Import the model functions
from openai_model_v1 import call_chatgpt_move
from anthropic_model_v1 import call_claude_move_with_thinking_flag

app = Flask(__name__)
app.secret_key = os.urandom(24)

# Server-side game state storage
GAME_STATE = {}

# UNO Card Configuration - Full Official Set
COLORS = ['red', 'blue', 'green', 'yellow']
NUMBERS = list(range(10))  # 0-9
SPECIAL_CARDS = ['skip', 'reverse', 'draw2']  # Per-color special cards
WILD_CARDS = ['wild', 'wild_draw4']  # Wild cards (no color)

# Card display emojis and symbols
COLOR_EMOJIS = {
    'red': '🔴',
    'blue': '🔵',
    'green': '🟢',
    'yellow': '🟡',
    'wild': '🌈'
}

CARD_SYMBOLS = {
    'skip': '🚫',
    'reverse': '🔄',
    'draw2': '+2',
    'wild': '🌈',
    'wild_draw4': '+4'
}

# Model name mappings
GPT_MODELS = {
    'gpt-5-mini': 'gpt-5-mini',
    'gpt-5.1-low': 'gpt-5.1',
    'gpt-5.1': 'gpt-5.1',
    'gpt-5.2': 'gpt-5.2',
    'gpt-5.2-high': 'gpt-5.2'
}

CLAUDE_MODELS = {
    'claude-haiku-4.5-standard': 'claude-haiku-4-5-20251001',
    'claude-haiku-4.5': 'claude-haiku-4-5-20251001',
    'claude-sonnet-4.5-standard': 'claude-sonnet-4-5-20250929',
    'claude-sonnet-4.5': 'claude-sonnet-4-5-20250929',
    'claude-opus-4.5': 'claude-opus-4-5-20251101'
}

GPT_DISPLAY_NAMES = {
    'gpt-5-mini': 'GPT 5 Mini',
    'gpt-5.1-low': 'GPT 5.1 Low',
    'gpt-5.1': 'GPT 5.1 Medium',
    'gpt-5.2': 'GPT 5.2 Medium',
    'gpt-5.2-high': 'GPT 5.2 High'
}

CLAUDE_DISPLAY_NAMES = {
    'claude-haiku-4.5-standard': 'Claude Haiku 4.5',
    'claude-haiku-4.5': 'Claude Haiku 4.5 Thinking',
    'claude-sonnet-4.5-standard': 'Claude Sonnet 4.5',
    'claude-sonnet-4.5': 'Claude Sonnet 4.5 Thinking',
    'claude-opus-4.5': 'Claude Opus 4.5 Thinking'
}


def create_deck():
    """Create a standard UNO deck (108 cards)."""
    deck = []
    
    for color in COLORS:
        # One 0 card per color
        deck.append({'color': color, 'value': '0', 'type': 'number'})
        
        # Two of each 1-9 per color
        for number in range(1, 10):
            deck.append({'color': color, 'value': str(number), 'type': 'number'})
            deck.append({'color': color, 'value': str(number), 'type': 'number'})
        
        # Two of each special card per color
        for special in SPECIAL_CARDS:
            deck.append({'color': color, 'value': special, 'type': 'action'})
            deck.append({'color': color, 'value': special, 'type': 'action'})
    
    # Four Wild cards and four Wild Draw 4 cards
    for _ in range(4):
        deck.append({'color': 'wild', 'value': 'wild', 'type': 'wild'})
        deck.append({'color': 'wild', 'value': 'wild_draw4', 'type': 'wild'})
    
    random.shuffle(deck)
    return deck


def draw_card(deck):
    """Draw a card from the deck. Returns None if deck is empty."""
    if deck:
        return deck.pop()
    return None


def draw_cards(deck, count):
    """Draw multiple cards from the deck."""
    cards = []
    for _ in range(count):
        card = draw_card(deck)
        if card:
            cards.append(card)
    return cards


def deal_cards(deck, count=7):
    """Deal a specified number of cards from the deck."""
    return draw_cards(deck, count)


def is_valid_play(card, top_card, chosen_color=None):
    """Check if a card can be played on top of the current top card."""
    # Wild cards can always be played
    if card['type'] == 'wild':
        return True
    
    # Check color match (use chosen_color if top card was wild)
    effective_color = chosen_color if top_card['type'] == 'wild' else top_card['color']
    if card['color'] == effective_color:
        return True
    
    # Check value match (number or action type)
    if card['value'] == top_card['value']:
        return True
    
    return False


def get_playable_cards(hand, top_card, chosen_color=None):
    """Get list of cards that can be played from a hand."""
    return [card for card in hand if is_valid_play(card, top_card, chosen_color)]


def card_in_hand(card, hand):
    """Check if a specific card is in a hand."""
    for h_card in hand:
        if h_card['color'] == card['color'] and h_card['value'] == card['value']:
            return True
    return False


def remove_card_from_hand(card, hand):
    """Remove a specific card from hand. Returns True if successful."""
    for i, h_card in enumerate(hand):
        if h_card['color'] == card['color'] and h_card['value'] == card['value']:
            hand.pop(i)
            return True
    return False


def format_card(card):
    """Format a card for display."""
    if card['type'] == 'wild':
        symbol = CARD_SYMBOLS.get(card['value'], card['value'])
        return f"🌈 WILD {symbol}"
    elif card['type'] == 'action':
        symbol = CARD_SYMBOLS.get(card['value'], card['value'])
        emoji = COLOR_EMOJIS.get(card['color'], '⚪')
        return f"{emoji} {card['color'].upper()} {symbol}"
    else:
        emoji = COLOR_EMOJIS.get(card['color'], '⚪')
        return f"{emoji} {card['color'].upper()} {card['value']}"


def init_game_state(gpt_model='gpt-5.1', claude_model='claude-haiku-4.5'):
    """Initialize a fresh UNO game state."""
    deck = create_deck()
    
    # Deal 7 cards to each player
    gpt_hand = deal_cards(deck, 7)
    claude_hand = deal_cards(deck, 7)
    
    # Draw the first card for the discard pile (ensure it's not a Wild Draw 4)
    top_card = draw_card(deck)
    while top_card['value'] == 'wild_draw4':
        deck.insert(0, top_card)
        random.shuffle(deck)
        top_card = draw_card(deck)
    
    return {
        'deck': deck,
        'gpt_hand': gpt_hand,
        'claude_hand': claude_hand,
        'discard_pile': [top_card],
        'top_card': top_card,
        'chosen_color': None,  # Color chosen when wild card is played
        
        # Turn management
        'current_player': 'gpt',  # GPT goes first
        'direction': 1,  # 1 = normal, -1 = reversed
        'turn_number': 1,
        'move_in_progress': False,
        'game_over': False,
        'winner': None,
        'skip_next': False,  # Flag to skip next player
        
        # Last move info
        'last_action': None,  # 'play' or 'draw'
        'last_card': None,
        'last_player': None,
        
        # History
        'move_history': [],  # List of {turn, player, action, card, cards_remaining}
        
        # Reasoning
        'gpt_reasoning': '',
        'claude_reasoning': '',
        
        # Timing
        'gpt_total_time': 0.0,
        'claude_total_time': 0.0,
        'gpt_last_time': 0.0,
        'claude_last_time': 0.0,
        
        # Model settings
        'gpt_model': gpt_model,
        'claude_model': claude_model,
        'gpt_model_id': GPT_MODELS.get(gpt_model, 'gpt-5.1'),
        'claude_model_id': CLAUDE_MODELS.get(claude_model, 'claude-haiku-4-5-20251001'),
        'gpt_display_name': GPT_DISPLAY_NAMES.get(gpt_model, 'GPT 5.1 Medium'),
        'claude_display_name': CLAUDE_DISPLAY_NAMES.get(claude_model, 'Claude Haiku 4.5 Thinking'),
    }


def generate_move_prompt(player_name: str, hand: list, top_card: dict, 
                         move_history: list, opponent_cards: int, deck_remaining: int,
                         chosen_color: str = None) -> str:
    """Generate prompt for AI to make an UNO move."""
    
    # Format hand
    hand_str = "\n".join([f"  - {format_card(card)}" for card in hand])
    
    # Get playable cards
    playable = get_playable_cards(hand, top_card, chosen_color)
    if playable:
        playable_str = "\n".join([f"  - {format_card(card)}" for card in playable])
    else:
        playable_str = "  (No playable cards - you must draw)"
    
    # Format top card with chosen color if wild
    if top_card['type'] == 'wild' and chosen_color:
        top_card_str = f"{format_card(top_card)} (current color: {chosen_color.upper()})"
    else:
        top_card_str = format_card(top_card)
    
    # Format recent history (last 5 moves)
    if move_history:
        recent = move_history[-5:]
        history_lines = []
        for m in recent:
            if m['action'] == 'play':
                history_lines.append(f"Turn {m['turn']}: {m['player']} played {format_card(m['card'])}")
            else:
                history_lines.append(f"Turn {m['turn']}: {m['player']} drew a card")
        history_text = "\n".join(history_lines)
    else:
        history_text = "No moves yet - you're going first!"
    
    return f"""You are {player_name} playing UNO.

CURRENT TOP CARD: {top_card_str}

YOUR HAND ({len(hand)} cards):
{hand_str}

PLAYABLE CARDS:
{playable_str}

GAME STATE:
- Opponent has {opponent_cards} cards
- Deck has {deck_remaining} cards remaining

RECENT MOVES:
{history_text}

UNO RULES:
- Play a card matching the top card's COLOR or VALUE
- Number cards (0-9): Match by color or number
- Skip (🚫): Next player loses their turn
- Reverse (🔄): Reverses play direction (in 2-player, acts like Skip)
- Draw Two (+2): Next player draws 2 cards and loses their turn
- Wild (🌈): Can be played anytime, you choose the next color
- Wild Draw Four (+4): Next player draws 4 cards, you choose the color
- If you have no playable cards, you must draw from the deck
- First player to empty their hand wins!

IMPORTANT: If you play a Wild or Wild+4 card, you MUST specify a color (red, blue, green, or yellow).

Choose your action: play a valid card (with color choice if wild), or draw if no valid plays."""


@app.route('/')
def index():
    return render_template('index.html')


@app.route('/api/start-games', methods=['POST'])
def start_games():
    """Start a new UNO game."""
    global GAME_STATE
    data = request.get_json()
    
    gpt_model = data.get('gpt_model', 'gpt-5.1')
    claude_model = data.get('claude_model', 'claude-haiku-4.5')
    
    state = init_game_state(gpt_model=gpt_model, claude_model=claude_model)
    GAME_STATE = state
    
    return jsonify({
        'success': True,
        'game_state': get_client_state(state)
    })


@app.route('/api/game-state', methods=['GET'])
def get_game_state_route():
    """Get current game state."""
    global GAME_STATE
    if not GAME_STATE:
        GAME_STATE = init_game_state()
    return jsonify(get_client_state(GAME_STATE))


@app.route('/api/next-move', methods=['POST'])
def next_move():
    """Execute the next move - current player makes a choice."""
    global GAME_STATE
    state = GAME_STATE
    if not state:
        return jsonify({'error': 'No game in progress'}), 400
    
    if state['game_over']:
        return jsonify({'error': 'Game is over'}), 400
    
    state['move_in_progress'] = True
    current_player = state['current_player']
    
    # Get current player's hand and opponent info
    if current_player == 'gpt':
        hand = state['gpt_hand']
        opponent_hand = state['claude_hand']
        opponent_cards = len(opponent_hand)
        player_name = "GPT"
    else:
        hand = state['claude_hand']
        opponent_hand = state['gpt_hand']
        opponent_cards = len(opponent_hand)
        player_name = "Claude"
    
    # Generate prompt
    prompt = generate_move_prompt(
        player_name,
        hand,
        state['top_card'],
        state['move_history'],
        opponent_cards,
        len(state['deck']),
        state['chosen_color']
    )
    
    # Call the appropriate AI
    if current_player == 'gpt':
        start_time = time.time()
        try:
            action, card, color_choice, reasoning = call_chatgpt_move(
                prompt, 
                state['gpt_model_id'], 
                model_key=state['gpt_model']
            )
        except Exception as e:
            state['move_in_progress'] = False
            return jsonify({'error': f'GPT API error: {str(e)}'}), 500
        elapsed = time.time() - start_time
        
        state['gpt_reasoning'] = reasoning or 'Move made.'
        state['gpt_last_time'] = round(elapsed, 2)
        state['gpt_total_time'] = round(state['gpt_total_time'] + elapsed, 2)
    else:
        use_thinking = state['claude_model'] not in ('claude-haiku-4.5-standard', 'claude-sonnet-4.5-standard')
        
        start_time = time.time()
        try:
            action, card, color_choice, reasoning = call_claude_move_with_thinking_flag(
                prompt, 
                state['claude_model_id'], 
                use_thinking
            )
        except Exception as e:
            state['move_in_progress'] = False
            return jsonify({'error': f'Claude API error: {str(e)}'}), 500
        elapsed = time.time() - start_time
        
        state['claude_reasoning'] = reasoning or 'Move made.'
        state['claude_last_time'] = round(elapsed, 2)
        state['claude_total_time'] = round(state['claude_total_time'] + elapsed, 2)
    
    # Process the move
    playable = get_playable_cards(hand, state['top_card'], state['chosen_color'])
    effect_message = None
    
    if action == 'play' and card:
        # Validate the card is in hand and playable
        if card_in_hand(card, hand) and is_valid_play(card, state['top_card'], state['chosen_color']):
            remove_card_from_hand(card, hand)
            state['discard_pile'].append(card)
            state['top_card'] = card
            state['last_action'] = 'play'
            state['last_card'] = card
            
            # Handle wild card color choice
            if card['type'] == 'wild':
                state['chosen_color'] = color_choice if color_choice in COLORS else random.choice(COLORS)
            else:
                state['chosen_color'] = None
            
            # Handle special card effects
            if card['value'] == 'skip':
                state['skip_next'] = True
                effect_message = "Next player is skipped!"
            elif card['value'] == 'reverse':
                state['direction'] *= -1
                # In 2-player, reverse acts like skip
                state['skip_next'] = True
                effect_message = "Direction reversed!"
            elif card['value'] == 'draw2':
                # Opponent draws 2 cards
                drawn = draw_cards(state['deck'], 2)
                opponent_hand.extend(drawn)
                state['skip_next'] = True
                effect_message = f"Opponent draws 2 cards!"
            elif card['value'] == 'wild_draw4':
                # Opponent draws 4 cards
                drawn = draw_cards(state['deck'], 4)
                opponent_hand.extend(drawn)
                state['skip_next'] = True
                effect_message = f"Opponent draws 4 cards!"
                
        elif playable:
            # AI made invalid choice, play first valid card
            card = playable[0]
            remove_card_from_hand(card, hand)
            state['discard_pile'].append(card)
            state['top_card'] = card
            state['last_action'] = 'play'
            state['last_card'] = card
            if card['type'] == 'wild':
                state['chosen_color'] = random.choice(COLORS)
            else:
                state['chosen_color'] = None
        else:
            # No valid play, must draw
            drawn = draw_card(state['deck'])
            if drawn:
                hand.append(drawn)
            state['last_action'] = 'draw'
            state['last_card'] = None
    else:
        # Draw action
        if not playable:
            drawn = draw_card(state['deck'])
            if drawn:
                hand.append(drawn)
            state['last_action'] = 'draw'
            state['last_card'] = None
        elif playable:
            # AI chose to draw but has playable cards - play first valid
            card = playable[0]
            remove_card_from_hand(card, hand)
            state['discard_pile'].append(card)
            state['top_card'] = card
            state['last_action'] = 'play'
            state['last_card'] = card
            if card['type'] == 'wild':
                state['chosen_color'] = random.choice(COLORS)
            else:
                state['chosen_color'] = None
    
    state['last_player'] = current_player
    
    # Add to history
    state['move_history'].append({
        'turn': state['turn_number'],
        'time': datetime.now().strftime('%H:%M:%S'),
        'player': current_player,
        'action': state['last_action'],
        'card': state['last_card'],
        'cards_remaining': len(hand),
        'move_time': state['gpt_last_time'] if current_player == 'gpt' else state['claude_last_time'],
        'effect': effect_message
    })
    
    # Check for win
    if len(hand) == 0:
        state['game_over'] = True
        state['winner'] = current_player
    
    # Switch player (handle skip)
    if state['skip_next']:
        state['skip_next'] = False
        # In 2-player game, skip means current player goes again (already set)
        # Actually, skip means opponent loses turn, so current player stays
    else:
        state['current_player'] = 'claude' if current_player == 'gpt' else 'gpt'
    
    state['turn_number'] += 1
    state['move_in_progress'] = False
    
    GAME_STATE = state
    
    return jsonify({
        'success': True,
        'player': current_player,
        'action': state['last_action'],
        'card': state['last_card'],
        'effect': effect_message,
        'game_state': get_client_state(state)
    })


def get_client_state(state):
    """Get state formatted for the client."""
    return {
        'top_card': state['top_card'],
        'chosen_color': state['chosen_color'],
        'gpt_cards': len(state['gpt_hand']),
        'claude_cards': len(state['claude_hand']),
        'gpt_hand': state['gpt_hand'],
        'claude_hand': state['claude_hand'],
        'deck_remaining': len(state['deck']),
        
        'current_player': state['current_player'],
        'turn_number': state['turn_number'],
        'move_in_progress': state.get('move_in_progress', False),
        'game_over': state['game_over'],
        'winner': state['winner'],
        
        'last_action': state['last_action'],
        'last_card': state['last_card'],
        'last_player': state['last_player'],
        
        'move_history': state['move_history'],
        
        'gpt_reasoning': state['gpt_reasoning'][:500] if state['gpt_reasoning'] else '',
        'claude_reasoning': state['claude_reasoning'][:500] if state['claude_reasoning'] else '',
        
        'gpt_total_time': state.get('gpt_total_time', 0.0),
        'claude_total_time': state.get('claude_total_time', 0.0),
        'gpt_last_time': state.get('gpt_last_time', 0.0),
        'claude_last_time': state.get('claude_last_time', 0.0),
        
        'gpt_display_name': state.get('gpt_display_name', 'GPT 5.1 Medium'),
        'claude_display_name': state.get('claude_display_name', 'Claude Haiku 4.5 Thinking'),
    }


if __name__ == '__main__':
    app.run(debug=True, port=5001)
