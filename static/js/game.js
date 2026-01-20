// DOM Elements
const modalOverlay = document.getElementById('modal-overlay');
const gptModelSelect = document.getElementById('gpt-model');
const claudeModelSelect = document.getElementById('claude-model');
const btnRun = document.getElementById('btn-run');
const gameContainer = document.getElementById('game-container');
const statsSection = document.getElementById('stats-section');
const phaseIndicator = document.getElementById('phase-indicator');

// Model name display elements
const gptModelNameEl = document.getElementById('gpt-model-name');
const claudeModelNameEl = document.getElementById('claude-model-name');

// Turn display elements
const turnNumberEl = document.getElementById('turn-number');
const gameStatusEl = document.getElementById('game-status');
const resultDisplayEl = document.getElementById('result-display');
const currentPlayerIndicator = document.getElementById('current-player-indicator');

// Card display elements
const topCardEl = document.getElementById('top-card');
const deckRemainingEl = document.getElementById('deck-remaining');

// GPT elements
const gptThinkingEl = document.getElementById('gpt-thinking');
const gptCardsEl = document.getElementById('gpt-cards');
const gptHandEl = document.getElementById('gpt-hand');
const gptReasoningEl = document.getElementById('gpt-reasoning');
const gptTimerEl = document.getElementById('gpt-timer');
const gptLastTimeEl = document.getElementById('gpt-last-time');
const gptTotalTimeEl = document.getElementById('gpt-total-time');

// Claude elements
const claudeThinkingEl = document.getElementById('claude-thinking');
const claudeCardsEl = document.getElementById('claude-cards');
const claudeHandEl = document.getElementById('claude-hand');
const claudeReasoningEl = document.getElementById('claude-reasoning');
const claudeTimerEl = document.getElementById('claude-timer');
const claudeLastTimeEl = document.getElementById('claude-last-time');
const claudeTotalTimeEl = document.getElementById('claude-total-time');

// Stats table
const statsBody = document.getElementById('stats-body');

// Card symbol mapping
const CARD_SYMBOLS = {
    'skip': '⊘',
    'reverse': '⟲',
    'draw2': '+2',
    'wild': '★',
    'wild_draw4': '+4'
};

// Game state
let isRunning = false;
let timerInterval = null;
let timerStartTime = null;

// Initialize
btnRun.addEventListener('click', startGame);

function startTimer(player) {
    stopTimer();
    timerStartTime = Date.now();

    const timerEl = player === 'gpt' ? gptTimerEl : claudeTimerEl;
    timerEl.textContent = '0.0s';

    timerInterval = setInterval(() => {
        const elapsed = (Date.now() - timerStartTime) / 1000;
        timerEl.textContent = elapsed.toFixed(1) + 's';
    }, 100);
}

function stopTimer() {
    if (timerInterval) {
        clearInterval(timerInterval);
        timerInterval = null;
    }
}

function getCardDisplayValue(card) {
    if (card.type === 'wild') {
        return CARD_SYMBOLS[card.value] || '★';
    } else if (card.type === 'action') {
        return CARD_SYMBOLS[card.value] || card.value;
    } else {
        return card.value;
    }
}

function createCardElement(card, isSmall = false) {
    const cardDiv = document.createElement('div');
    const colorClass = card.color === 'wild' ? 'card-wild' : `card-${card.color}`;
    const displayValue = getCardDisplayValue(card);

    cardDiv.className = `uno-card ${colorClass}${isSmall ? ' card-small' : ''}`;

    if (card.type === 'action' || card.type === 'wild') {
        cardDiv.classList.add('card-special');
    }

    cardDiv.innerHTML = `
        <div class="card-corner top-left">${displayValue}</div>
        <div class="card-center">${displayValue}</div>
        <div class="card-corner bottom-right">${displayValue}</div>
        <div class="card-oval"></div>
    `;
    return cardDiv;
}

function renderHand(handEl, cards) {
    handEl.innerHTML = '';
    cards.forEach((card, index) => {
        const cardEl = createCardElement(card, true);
        cardEl.style.animationDelay = `${index * 0.05}s`;
        handEl.appendChild(cardEl);
    });
}

function updateCardDisplay(card, chosenColor = null) {
    if (!card) return;

    // Remove all color classes
    topCardEl.classList.remove('card-red', 'card-blue', 'card-green', 'card-yellow', 'card-wild');
    topCardEl.classList.remove('card-special');

    // Add the correct color class
    if (card.color === 'wild') {
        topCardEl.classList.add('card-wild');
        // Show chosen color indicator
        if (chosenColor) {
            topCardEl.dataset.chosenColor = chosenColor;
        }
    } else {
        topCardEl.classList.add(`card-${card.color}`);
    }

    if (card.type === 'action' || card.type === 'wild') {
        topCardEl.classList.add('card-special');
    }

    // Update display value
    const displayValue = getCardDisplayValue(card);
    topCardEl.querySelector('.card-corner.top-left').textContent = displayValue;
    topCardEl.querySelector('.card-center').textContent = displayValue;
    topCardEl.querySelector('.card-corner.bottom-right').textContent = displayValue;

    // Add animation
    topCardEl.classList.add('card-played');
    setTimeout(() => topCardEl.classList.remove('card-played'), 500);
}

async function startGame() {
    const gptModel = gptModelSelect.value;
    const claudeModel = claudeModelSelect.value;

    try {
        const response = await fetch('/api/start-games', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                gpt_model: gptModel,
                claude_model: claudeModel
            })
        });

        const data = await response.json();
        if (data.success) {
            modalOverlay.classList.add('hidden');
            gameContainer.classList.remove('hidden');
            statsSection.classList.remove('hidden');

            updateUI(data.game_state);
            runGameLoop();
        }
    } catch (error) {
        console.error('Error starting game:', error);
        alert('Failed to start game. Check console for details.');
    }
}

async function runGameLoop() {
    if (isRunning) return;
    isRunning = true;

    while (isRunning) {
        // Get current state
        const stateResponse = await fetch('/api/game-state');
        const state = await stateResponse.json();

        if (state.game_over) {
            // Show winner
            const winner = state.winner === 'gpt' ? 'GPT' : 'Claude';
            resultDisplayEl.textContent = `🏆 ${winner} Wins!`;
            resultDisplayEl.className = `result-display winner-${state.winner}`;
            gameStatusEl.textContent = `🎉 ${winner} played all their cards!`;
            phaseIndicator.textContent = 'Game Over';
            isRunning = false;
            break;
        }

        const currentPlayer = state.current_player;
        const playerName = currentPlayer === 'gpt' ? 'GPT' : 'Claude';

        // Update turn indicator
        currentPlayerIndicator.textContent = `${playerName}'s Turn`;
        currentPlayerIndicator.className = `current-player ${currentPlayer}-turn`;
        phaseIndicator.textContent = `Turn ${state.turn_number}`;

        await sleep(800);

        // Show thinking indicator for current player
        const thinkingEl = currentPlayer === 'gpt' ? gptThinkingEl : claudeThinkingEl;
        thinkingEl.classList.remove('hidden');
        gameStatusEl.textContent = `${playerName} is thinking...`;
        resultDisplayEl.textContent = '🤔 Choosing a card...';
        startTimer(currentPlayer);

        // Make the move
        try {
            const moveResponse = await fetch('/api/next-move', { method: 'POST' });
            const moveData = await moveResponse.json();

            stopTimer();
            thinkingEl.classList.add('hidden');

            if (moveData.success) {
                // Show the move result
                const action = moveData.action;
                const card = moveData.card;
                const effect = moveData.effect;
                const player = moveData.player;
                const pName = player === 'gpt' ? 'GPT' : 'Claude';

                if (action === 'play' && card) {
                    let cardText = formatCardForDisplay(card);
                    resultDisplayEl.textContent = `${pName} played ${cardText}`;
                    resultDisplayEl.className = `result-display card-${card.color === 'wild' ? 'wild' : card.color}-text`;

                    if (effect) {
                        gameStatusEl.textContent = effect;
                    } else {
                        gameStatusEl.textContent = `Card played!`;
                    }
                    updateCardDisplay(card, moveData.game_state.chosen_color);
                } else {
                    resultDisplayEl.textContent = `${pName} drew a card`;
                    resultDisplayEl.className = 'result-display draw-action';
                    gameStatusEl.textContent = 'No playable cards - drew from deck';
                }

                updateUI(moveData.game_state);

                // Wait before next turn
                await sleep(1500);
            } else {
                console.error('Move error:', moveData.error);
                gameStatusEl.textContent = 'Error: ' + moveData.error;
                isRunning = false;
                break;
            }
        } catch (error) {
            console.error('API error:', error);
            gameStatusEl.textContent = 'API Error - check console';
            stopTimer();
            gptThinkingEl.classList.add('hidden');
            claudeThinkingEl.classList.add('hidden');
            isRunning = false;
            break;
        }

        await sleep(300);
    }
}

function formatCardForDisplay(card) {
    if (card.type === 'wild') {
        return card.value === 'wild_draw4' ? 'Wild +4' : 'Wild';
    } else if (card.type === 'action') {
        const symbols = { 'skip': 'Skip', 'reverse': 'Reverse', 'draw2': '+2' };
        return `${card.color.toUpperCase()} ${symbols[card.value] || card.value}`;
    } else {
        return `${card.color.toUpperCase()} ${card.value}`;
    }
}

function updateUI(state) {
    // Update turn number
    turnNumberEl.textContent = state.turn_number;

    // Update card counts
    gptCardsEl.textContent = state.gpt_cards;
    claudeCardsEl.textContent = state.claude_cards;
    deckRemainingEl.textContent = state.deck_remaining;

    // Update hands
    if (state.gpt_hand) {
        renderHand(gptHandEl, state.gpt_hand);
    }
    if (state.claude_hand) {
        renderHand(claudeHandEl, state.claude_hand);
    }

    // Update top card
    if (state.top_card) {
        updateCardDisplay(state.top_card, state.chosen_color);
    }

    // Update timing
    gptLastTimeEl.textContent = state.gpt_last_time + 's';
    gptTotalTimeEl.textContent = state.gpt_total_time + 's';
    claudeLastTimeEl.textContent = state.claude_last_time + 's';
    claudeTotalTimeEl.textContent = state.claude_total_time + 's';

    // Update reasoning
    if (state.gpt_reasoning) {
        gptReasoningEl.textContent = state.gpt_reasoning;
    }
    if (state.claude_reasoning) {
        claudeReasoningEl.textContent = state.claude_reasoning;
    }

    // Update move history table (reversed - newest first)
    updateStatsTable(state.move_history);

    // Update model display names
    if (state.gpt_display_name) {
        gptModelNameEl.textContent = state.gpt_display_name;
    }
    if (state.claude_display_name) {
        claudeModelNameEl.textContent = state.claude_display_name;
    }
}

function updateStatsTable(history) {
    statsBody.innerHTML = '';

    // Reverse the array to show newest first
    const reversedHistory = [...history].reverse();

    reversedHistory.forEach(move => {
        const row = document.createElement('tr');

        const playerClass = move.player === 'gpt' ? 'player-gpt' : 'player-claude';
        const playerName = move.player === 'gpt' ? 'GPT' : 'Claude';

        let cardDisplay = '-';
        let cardClass = '';
        if (move.card) {
            cardDisplay = formatCardForDisplay(move.card);
            cardClass = `card-${move.card.color === 'wild' ? 'wild' : move.card.color}-text`;
        }

        const actionText = move.action === 'play' ? '🎴 Play' : '📥 Draw';

        row.innerHTML = `
            <td>${move.turn}</td>
            <td>${move.time}</td>
            <td class="${playerClass}">${playerName}</td>
            <td>${actionText}</td>
            <td class="${cardClass}">${cardDisplay}</td>
            <td>${move.cards_remaining}</td>
            <td>${move.move_time || 0}s</td>
        `;

        statsBody.appendChild(row);
    });
}

function sleep(ms) {
    return new Promise(resolve => setTimeout(resolve, ms));
}
