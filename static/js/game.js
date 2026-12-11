(() => {
    'use strict';

    // ---------- small helpers ----------
    const $ = (selector, root = document) => root.querySelector(selector);
    const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
    const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
    const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

    function el(tag, className, text) {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined) node.textContent = text;
        return node;
    }

    async function api(path, body) {
        const response = await fetch(path, body === undefined ? {} : {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
        });
        let data = {};
        try { data = await response.json(); } catch (_) { /* non-JSON error page */ }
        if (!response.ok) throw new Error(data.error || `The server answered ${response.status}.`);
        return data;
    }

    const store = {
        get(key, fallback) {
            try { return JSON.parse(localStorage.getItem(key)) ?? fallback; } catch (_) { return fallback; }
        },
        set(key, value) {
            try { localStorage.setItem(key, JSON.stringify(value)); } catch (_) { /* private mode */ }
        },
    };

    // ---------- cards ----------
    const ICONS = {
        skip: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3.2" stroke-linecap="round"><circle cx="12" cy="12" r="8.5"/><path d="M6 18 18 6"/></svg>',
        reverse: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><path d="M4 9h13l-3.5-4M20 15H7l3.5 4"/></svg>',
        bot: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="8" width="16" height="11" rx="3"/><path d="M12 8V4M9 13v2M15 13v2"/><circle cx="12" cy="3.5" r="1"/></svg>',
    };
    const COLOR_ORDER = ['red', 'yellow', 'green', 'blue', 'wild'];
    const VALUE_ORDER = ['0', '1', '2', '3', '4', '5', '6', '7', '8', '9', 'skip', 'reverse', 'draw2', 'wild', 'wild_draw4'];
    const VALUE_NAMES = { skip: 'Skip', reverse: 'Reverse', draw2: '+2', wild: 'Wild', wild_draw4: 'Wild +4' };
    const capitalize = (word) => word.charAt(0).toUpperCase() + word.slice(1);

    function cardLabel(card) {
        const name = VALUE_NAMES[card.value] || card.value;
        return card.type === 'wild' ? name : `${capitalize(card.color)} ${name}`;
    }

    function fillGlyph(node, value, corner) {
        if (ICONS[value]) node.innerHTML = ICONS[value];
        else if (value === 'draw2') node.textContent = '+2';
        else if (value === 'wild_draw4') node.textContent = '+4';
        else if (value === 'wild') node.textContent = corner ? 'W' : '';
        else node.textContent = value;
    }

    function makeCard(card) {
        const node = el('div', `card c-${card.color}`);
        node.dataset.id = card.id;
        node.setAttribute('role', 'img');
        node.setAttribute('aria-label', cardLabel(card));
        const face = el('span', 'face' + (card.value === 'draw2' || card.value === 'wild_draw4' ? ' small' : ''));
        const glyph = el('span');
        fillGlyph(glyph, card.value, false);
        face.append(glyph);
        const topLeft = el('span', 'idx tl');
        const bottomRight = el('span', 'idx br');
        fillGlyph(topLeft, card.value, true);
        fillGlyph(bottomRight, card.value, true);
        node.append(topLeft, face, bottomRight);
        return node;
    }

    function makeChip(card) {
        return el('span', `chip c-${card.color}`, cardLabel(card));
    }

    function makeAvatar(target, provider) {
        target.replaceChildren();
        if (provider === 'openai' || provider === 'anthropic') {
            const img = el('img');
            img.src = `/static/img/mascot-${provider === 'openai' ? 'codex' : 'claude'}.png`;
            img.alt = '';
            target.append(img);
        } else {
            target.innerHTML = ICONS.bot;
        }
    }

    // Stable, slightly messy rotation so the discard pile looks hand-thrown.
    const tilt = (id) => ((id * 37) % 23) - 11;

    // ---------- elements ----------
    const setupEl = $('#setup');
    const arenaEl = $('#arena');
    const tableEl = $('.table');
    const deckEl = $('#deck');
    const discardEl = $('#discard');
    const surfaceEl = $('#surface');
    // Each player appears twice: a side of the scoreboard pill and a detail panel.
    const seats = [0, 1].map((index) => {
        const side = $(`.side[data-seat="${index}"]`);
        const panel = $(`.panel[data-seat="${index}"]`);
        return {
            root: panel,
            roots: [side, panel],
            hand: $(`.hand[data-hand="${index}"]`),
            plate: $(`[data-plate="${index}"]`),
            plateAvatar: $(`[data-plate="${index}"] [data-plate-avatar]`),
            plateName: $(`[data-plate="${index}"] [data-plate-name]`),
            plateCount: $(`[data-plate="${index}"] [data-plate-count]`),
            plateThinking: $(`[data-plate="${index}"] [data-plate-thinking]`),
            plateUno: $(`[data-plate="${index}"] [data-plate-uno]`),
            avatar: $('[data-avatar]', side),
            name: $('[data-name]', side),
            status: $('[data-status]', side),
            thinking: $('[data-thinking]', side),
            timer: $('[data-timer]', side),
            lastCard: $('[data-lastcard]', side),
            sub: $('[data-sub]', panel),
            panelName: $('[data-panel-name]', panel),
            count: $('[data-count]', panel),
            lastMove: $('[data-lastmove]', panel),
            explain: $('[data-explain]', panel),
            reasoning: $('[data-reasoning]', panel),
            wins: $('[data-wins]', panel),
            drawn: $('[data-drawn]', panel),
            corrected: $('[data-corrected]', panel),
            last: $('[data-last]', panel),
            avg: $('[data-avg]', panel),
            total: $('[data-total]', panel),
        };
    });
    const feedList = $('#feed-list');
    const btnPause = $('#btn-pause');
    const btnStep = $('#btn-step');
    const alertEl = $('#alert');

    // ---------- match state ----------
    const SPEEDS = { slow: 2200, normal: 1100, fast: 250 };
    let config = null;
    let state = null;
    let matchup = null;          // the two player choices sent to the server
    let scores = [0, 0];
    let gamesPlayed = 0;
    let loopToken = 0;
    let paused = false;
    let stepOnce = false;
    let speed = store.get('uno.speed', 'normal');
    let timerHandle = null;
    let alertResolve = null;
    let logFile = null;
    let replayLog = null; // a log file name ('' = newest) when replaying a recorded game

    // ---------- card sounds ----------
    const btnSound = $('#btn-sound');
    const AudioContext = window.AudioContext || window.webkitAudioContext;
    const SOUND_VOLUME = 0.45;
    let soundEnabled = store.get('uno.sound', true);
    let audioContext;
    let soundVolume;
    let cardSounds;

    async function loadCardSound(name) {
        const response = await fetch(`/static/audio/card-${name}.wav`);
        if (!response.ok) return null;
        return audioContext.decodeAudioData(await response.arrayBuffer());
    }

    function unlockCardSounds() {
        if (!soundEnabled || !AudioContext) return;
        if (!audioContext) {
            audioContext = new AudioContext();
            soundVolume = audioContext.createGain();
            soundVolume.gain.value = SOUND_VOLUME;
            soundVolume.connect(audioContext.destination);
            cardSounds = {
                draw: loadCardSound('draw').catch(() => null),
                play: loadCardSound('play').catch(() => null),
            };
        }
        if (audioContext.state !== 'running') audioContext.resume().catch(() => {});
    }

    async function playCardSound(name) {
        if (!soundEnabled || !cardSounds) return;
        const match = loopToken;
        const requested = performance.now();
        const buffer = await cardSounds[name];
        // Skip late cues if a sound is still loading or the player has left the match.
        if (!buffer || !soundEnabled || match !== loopToken || performance.now() - requested > 250) return;
        if (audioContext.state !== 'running') return;
        const source = audioContext.createBufferSource();
        source.buffer = buffer;
        source.connect(soundVolume);
        source.start();
    }

    function updateSoundControl() {
        btnSound.setAttribute('aria-pressed', String(soundEnabled));
        btnSound.title = soundEnabled ? 'Mute sound effects' : 'Unmute sound effects';
        if (soundVolume) soundVolume.gain.value = soundEnabled ? SOUND_VOLUME : 0;
    }

    btnSound.hidden = !AudioContext;
    updateSoundControl();
    btnSound.addEventListener('click', () => {
        soundEnabled = !soundEnabled;
        store.set('uno.sound', soundEnabled);
        updateSoundControl();
    });
    // Auto-started demos and replays can play audio once their viewer interacts.
    document.addEventListener('click', unlockCardSounds);
    document.addEventListener('keydown', unlockCardSounds);

    // ---------- setup screen ----------
    const corners = $$('.corner').map((root) => ({
        root,
        avatar: $('[data-avatar]', root),
        select: $('[data-model]', root),
        customField: $('[data-custom]', root),
        customInput: $('[data-custom-id]', root),
        effortField: $('[data-effort-field]', root),
        effort: $('[data-effort]', root),
        hint: $('[data-hint]', root),
    }));

    const providerOf = (key) => {
        if (key.startsWith('custom-')) return key.slice(7);
        return config.models.find((m) => m.key === key).provider;
    };

    function buildSetup() {
        const saved = store.get('uno.matchup', null);
        corners.forEach((corner, seat) => {
            for (const provider of config.providers) {
                const group = el('optgroup');
                group.label = provider.name;
                for (const model of config.models.filter((m) => m.provider === provider.key)) {
                    const option = el('option', '', model.label);
                    option.value = model.key;
                    group.append(option);
                }
                if (provider.key !== 'bot') {
                    const option = el('option', '', `Other ${provider.name} model…`);
                    option.value = `custom-${provider.key}`;
                    group.append(option);
                }
                corner.select.append(group);
            }
            const preferred = seat === 0 ? 'openai' : 'anthropic';
            const ready = config.providers.find((p) => p.key === preferred).ready;
            let choice = { model: ready ? config.defaults[preferred] : config.defaults.bot, effort: config.default_effort };
            const previous = saved && saved[seat];
            if (previous && [...corner.select.options].some((o) => o.value === previous.model)) choice = previous;

            corner.select.value = choice.model;
            corner.customInput.value = choice.custom_id || '';
            corner.effortValue = choice.effort;
            corner.customInput.addEventListener('input', () => refreshCorner(corner));
            corner.select.addEventListener('change', () => refreshCorner(corner));
            refreshCorner(corner);
        });
    }

    function setEffort(corner, effort) {
        for (const button of corner.effort.children) {
            button.setAttribute('aria-checked', String(button.dataset.value === effort));
        }
        corner.effortValue = effort;
    }

    function refreshCorner(corner) {
        const key = corner.select.value;
        const provider = providerOf(key);
        const info = config.providers.find((p) => p.key === provider);
        corner.root.dataset.provider = provider;
        makeAvatar(corner.avatar, provider);
        corner.customField.hidden = !key.startsWith('custom-');
        const id = key.startsWith('custom-') ? corner.customInput.value.trim() : key;
        const model = config.models.find((m) => m.key === id && m.provider === provider);
        const efforts = model?.efforts || [];
        corner.effortField.hidden = efforts.length === 0;
        corner.effort.replaceChildren(...efforts.map((effort) => {
            const button = el('button', '', effort === 'xhigh' ? 'XHigh' : effort);
            button.type = 'button';
            button.setAttribute('role', 'radio');
            button.dataset.value = effort;
            button.addEventListener('click', () => setEffort(corner, effort));
            return button;
        }));
        const fallback = efforts.length ? config.default_effort : null;
        setEffort(corner, efforts.includes(corner.effortValue) ? corner.effortValue : fallback);
        corner.hint.classList.toggle('warn', !info.ready);
        if (provider === 'bot') corner.hint.textContent = 'Plays a simple built-in strategy. No API key needed.';
        else if (!info.ready) corner.hint.textContent = `No ${info.name} API key found in .env, so this player's moves will fail.`;
        else corner.hint.textContent = '';
    }

    function readMatchup() {
        return corners.map((corner) => ({
            model: corner.select.value,
            effort: corner.effortValue,
            custom_id: corner.customInput.value.trim(),
        }));
    }

    $('#setup-form').addEventListener('submit', async (event) => {
        event.preventDefault();
        matchup = readMatchup();
        store.set('uno.matchup', matchup);
        scores = [0, 0];
        gamesPlayed = 0;
        await startGame();
    });

    async function startGame() {
        const errorEl = $('#setup-error');
        const startButton = $('#btn-start');
        errorEl.hidden = true;
        startButton.disabled = true;
        try {
            const data = replayLog !== null
                ? await api('/api/replays', { log: replayLog })
                : await api('/api/games', { players: matchup, starter: gamesPlayed % 2 });
            beginMatch(data.game);
        } catch (error) {
            showSetup();
            errorEl.textContent = error.message;
            errorEl.hidden = false;
        } finally {
            startButton.disabled = false;
        }
    }

    function showSetup() {
        replayLog = null;
        loopToken++;
        stopTimer();
        $('#result').hidden = true;
        arenaEl.hidden = true;
        drawerEl.hidden = true;
        setupEl.hidden = false;
    }

    // ---------- arena rendering ----------
    function beginMatch(game) {
        state = game;
        logFile = game.log_file;
        $('#replay-badge').hidden = !game.replay_of;
        $('#replay-badge').title = game.replay_of ? `Replay of logs/${game.replay_of}` : '';
        paused = false;
        stepOnce = false;
        setupEl.hidden = true;
        $('#result').hidden = true;
        arenaEl.hidden = false;
        hideAlert();

        const sameProvider = game.players[0].provider === game.players[1].provider;
        game.players.forEach((player, seat) => {
            const ui = seats[seat];
            const providerName = config.providers.find((p) => p.key === player.provider).name;
            for (const node of [...ui.roots, ui.plate]) {
                node.dataset.provider = player.provider;
                node.dataset.alt = String(sameProvider && seat === 1);
            }
            ui.name.textContent = player.label;
            ui.panelName.textContent = player.label;
            ui.sub.textContent = player.effort ? `${providerName} · ${capitalize(player.effort)} effort` : providerName;
            makeAvatar(ui.avatar, player.provider);
            makeAvatar(ui.plateAvatar, player.provider);
            ui.plateName.textContent = player.label;
            ui.hand.replaceChildren();
            ui.lastMove.replaceChildren('–');
            ui.explain.textContent = 'Waiting for the first move.';
            ui.reasoning.hidden = true;
            $(`[data-result-name="${seat}"]`).textContent = player.label;
        });

        feedList.replaceChildren();
        $('#feed-empty').hidden = false;
        $('#feed-count').textContent = '0 moves';
        $('#callout-main').textContent = `${game.players[game.current].label} opens.`;
        $('#callout-sub').textContent = openingText(game);
        updateControls();
        renderScores();
        render();
        setDrawer(store.get('uno.details', false) && innerWidth >= 1100);

        const token = ++loopToken;
        playCardSound('draw');
        runLoop(token);
    }

    function openingText(game) {
        const { opening } = game;
        const first = `The first card is ${cardLabel(opening.card)}.`;
        const victim = game.players[opening.seat].label;
        if (opening.effect === 'skip') return `${first} ${victim} misses the first turn.`;
        if (opening.effect === 'draw') return `${first} ${victim} draws 2 and misses the first turn.`;
        return first;
    }

    function renderScores() {
        scores.forEach((score, seat) => {
            $(`[data-score="${seat}"]`).textContent = score;
            seats[seat].wins.textContent = score;
        });
    }

    const seconds = (value) => `${value.toFixed(1)}s`;

    function render() {
        state.players.forEach((player, seat) => {
            const ui = seats[seat];
            const { stats } = player;
            const isTurn = !state.over && state.current === seat;
            ui.count.textContent = player.hand.length;
            ui.drawn.textContent = stats.drawn;
            ui.corrected.textContent = stats.corrections;
            ui.last.textContent = stats.moves ? seconds(stats.time_last) : '–';
            ui.avg.textContent = stats.moves ? seconds(stats.time_total / stats.moves) : '–';
            ui.total.textContent = stats.moves ? seconds(stats.time_total) : '–';
            ui.lastCard.hidden = player.hand.length !== 1 || state.over;
            const cards = `${player.hand.length} card${player.hand.length === 1 ? '' : 's'}`;
            if (state.over) ui.status.textContent = state.winner === seat ? 'Winner' : `${cards} left`;
            else ui.status.textContent = isTurn ? `${cards} · its turn` : cards;
            for (const node of [...ui.roots, ui.plate]) node.classList.toggle('is-turn', isTurn);
            ui.plateCount.textContent = cards;
            ui.plateUno.hidden = player.hand.length !== 1 || state.over;
            layoutHand(seat);
        });
        renderPiles();
        $('#turn-label').textContent = state.over ? 'Game over' : `Turn ${state.turn}`;
    }

    // The detail panel keeps the player's most recent move, explanation and reasoning.
    function showLatest(event) {
        const ui = seats[event.seat];
        if (event.action === 'play') ui.lastMove.replaceChildren(makeChip(event.card));
        else ui.lastMove.replaceChildren({ draw: 'Drew a card', keep: 'Kept the drawn card' }[event.action] || 'Passed');
        ui.explain.textContent = event.comment || correctionText(event) || 'No explanation given.';
        ui.reasoning.hidden = !(event.reasoning || event.thinking);
        ui.reasoning.open = false;
        $('pre', ui.reasoning).textContent = reasoningText(event);
    }

    function renderPiles() {
        $('#deck-count').textContent = state.deck_count;
        deckEl.style.opacity = state.deck_count ? '1' : '0.25';
        discardEl.replaceChildren(...state.discard_tail.map((card, index, all) => {
            const node = makeCard(card);
            const isTop = index === all.length - 1;
            node.style.transform = `rotate(${isTop ? tilt(card.id) / 2 : tilt(card.id)}deg)`;
            return node;
        }));
        $('#color-dot').style.background = `var(--c-${state.active_color})`;
        $('#color-name').textContent = `${capitalize(state.active_color)} is live`;
    }

    // Position of an element on the table surface, before the 3D tilt is applied.
    function localBox(node) {
        let x = 0;
        let y = 0;
        for (let current = node; current && current !== surfaceEl; current = current.offsetParent) {
            x += current.offsetLeft;
            y += current.offsetTop;
        }
        return { x, y, width: node.offsetWidth, height: node.offsetHeight };
    }

    const HAND_PAD = 16;

    function handOrigin(handEl, cw) {
        const box = localBox(handEl);
        return { x: box.x + box.width / 2 - cw / 2, y: box.y + HAND_PAD };
    }

    const poseTransform = (pose) => `translate3d(${pose.x}px, ${pose.y}px, ${pose.z}px) rotate(${pose.rotate}deg)`;

    function layoutHand(seat) {
        const player = state.players[seat];
        const handEl = seats[seat].hand;
        const cards = [...player.hand].sort((a, b) =>
            COLOR_ORDER.indexOf(a.color) - COLOR_ORDER.indexOf(b.color) ||
            VALUE_ORDER.indexOf(a.value) - VALUE_ORDER.indexOf(b.value) || a.id - b.id);
        const existing = new Map([...handEl.children].map((node) => [Number(node.dataset.id), node]));
        const playable = new Set(player.playable);
        const cw = deckEl.offsetWidth;
        const count = cards.length;
        const step = count > 1 ? Math.min(cw * 0.86, (handEl.clientWidth - cw - 12) / (count - 1)) : 0;
        const middle = (count - 1) / 2;
        const towardCenter = seat === 0 ? 1 : -1;
        const fresh = [];

        cards.forEach((card, index) => {
            let node = existing.get(card.id);
            existing.delete(card.id);
            const offset = index - middle;
            const spread = middle ? offset / middle : 0;
            const raised = playable.has(card.id);
            const pose = {
                x: offset * step,
                y: spread * spread * 7 * -towardCenter + (raised ? 9 * towardCenter : 0),
                z: raised ? 22 : 0,
                rotate: spread * Math.min(7, count) * -towardCenter,
            };

            if (!node) {
                // New cards start on the draw pile and slide into the hand.
                node = makeCard(card);
                const origin = handOrigin(handEl, cw);
                const deck = localBox(deckEl);
                node.style.transition = 'none';
                node.style.transform = `translate3d(${deck.x - origin.x}px, ${deck.y - origin.y}px, 10px)`;
                handEl.append(node);
                fresh.push(node);
            }
            node.pose = pose;
            node.style.zIndex = index + 1;
            node.classList.toggle('playable', raised);
            if (!fresh.includes(node)) node.style.transform = poseTransform(pose);
        });

        existing.forEach((node) => node.remove());
        handEl.classList.toggle('choosing', playable.size > 0);

        if (fresh.length) {
            handEl.getBoundingClientRect(); // commit the starting position before animating
            fresh.forEach((node, index) => {
                node.style.transition = '';
                node.style.transitionDelay = `${index * 110}ms`;
                node.style.transform = poseTransform(node.pose);
                setTimeout(() => { node.style.transitionDelay = ''; }, 800 + index * 110);
            });
        }
    }

    async function flyToDiscard(seat, card) {
        const handEl = seats[seat].hand;
        const source = $(`[data-id="${card.id}"]`, handEl);
        if (!source || reducedMotion) { if (source) source.remove(); return; }
        const origin = handOrigin(handEl, deckEl.offsetWidth);
        const pile = localBox(discardEl);
        const from = source.pose || { x: 0, y: 0, z: 0, rotate: 0 };
        const to = { x: pile.x - origin.x, y: pile.y - origin.y, z: 4, rotate: tilt(card.id) / 2 };
        const peak = { x: (from.x + to.x) / 2, y: (from.y + to.y) / 2, z: 90, rotate: (from.rotate + to.rotate) / 2 };

        const flyer = makeCard(card);
        flyer.classList.add('flyer');
        flyer.style.left = `${origin.x}px`;
        flyer.style.top = `${origin.y}px`;
        surfaceEl.append(flyer);
        source.remove();

        const flight = flyer.animate([
            { transform: poseTransform(from), easing: 'cubic-bezier(0.3, 0, 0.6, 1)' },
            { transform: poseTransform(peak), easing: 'cubic-bezier(0.3, 0, 0.4, 1)' },
            { transform: poseTransform(to) },
        ], { duration: 520, fill: 'forwards' });
        // Background tabs stop producing frames, so never let the game wait on the animation alone.
        await Promise.race([flight.finished.catch(() => {}), sleep(760)]);
        flyer.remove();
    }

    // ---------- narration ----------
    function describe(event, players) {
        const me = players[event.seat].label;
        const other = players[1 - event.seat].label;
        const parts = [];
        if (event.uno) parts.push(`${me} calls UNO!`);
        if (event.uno_penalty.length) parts.push(`${me} forgot to call UNO and draws ${event.uno_penalty.length}.`);
        if (event.chosen_color) parts.push(`Color is now ${event.chosen_color}.`);
        if (event.effect === 'skip') parts.push(`${other} misses a turn.`);
        if (event.effect === 'draw') parts.push(`${other} draws ${event.victim_drew} and misses a turn.`);
        if (event.reshuffled) parts.push('The discard pile was reshuffled into the draw pile.');
        const sub = parts.join(' ');
        if (event.action === 'play') return { main: `${me} played ${cardLabel(event.card)}.`, sub };
        if (event.action === 'draw') {
            return { main: `${me} drew a card${event.can_play_drawn ? ' that fits' : ''}.`, sub };
        }
        if (event.action === 'keep') return { main: `${me} kept the drawn card.`, sub };
        return { main: `${me} passed.`, sub: 'There are no cards left to draw.' };
    }

    // The reasoning the model wrote in its answer, then the summary its API returned, if any.
    function reasoningText(event) {
        const parts = [];
        if (event.reasoning) parts.push(event.reasoning);
        if (event.thinking) parts.push(`Reasoning summary from the API:\n${event.thinking}`);
        return parts.join('\n\n');
    }

    function correctionText(event) {
        const notes = [];
        if (event.retry) notes.push(`First answer was not legal, so it was asked again: ${event.retry}`);
        if (event.correction === 'illegal_card') {
            const fix = event.card ? `played ${cardLabel(event.card)}` : (event.action === 'keep' ? 'kept the drawn card' : 'drew a card');
            notes.push(`Still asked for ${event.attempted}, which was not legal, so the table ${fix} instead.`);
        }
        if (event.correction === 'illegal_keep') notes.push('Tried to keep a card without drawing first, so it drew instead.');
        if (event.correction === 'illegal_draw') notes.push('Tried to draw a second card, so it kept the one it drew.');
        if (event.correction === 'no_wild_color') notes.push(`Did not choose a color, so the table chose ${event.chosen_color}.`);
        if (event.correction === 'autoplay') notes.push('The model call failed, so the table auto-played this turn.');
        return notes.join(' ');
    }

    function addFeedItem(event, players) {
        const player = players[event.seat];
        const item = el('li', 'ev');
        item.dataset.provider = player.provider;
        item.dataset.alt = seats[event.seat].root.dataset.alt;

        const body = el('div', 'ev-body');
        if (event.action === 'play') {
            body.append('Played', makeChip(event.card));
            if (event.chosen_color) body.append(el('span', `chip c-${event.chosen_color}`, `→ ${capitalize(event.chosen_color)}`));
            if (event.effect === 'skip') body.append(el('span', 'tag', 'opponent skipped'));
            if (event.effect === 'draw') body.append(el('span', 'tag', `opponent +${event.victim_drew}`));
        } else if (event.action === 'draw') {
            body.append(event.can_play_drawn ? 'Drew a card that fits' : 'Drew a card');
        } else {
            body.append(event.action === 'keep' ? 'Kept the drawn card' : 'Passed');
        }
        if (event.uno) body.append(el('span', 'chip chip-uno', 'UNO!'));
        if (event.uno_penalty.length) body.append(el('span', 'tag', `forgot UNO, +${event.uno_penalty.length}`));
        body.append(el('span', 'tag', `${event.hand_sizes[event.seat]} left`));
        item.append(el('span', 'ev-turn', `#${event.turn}`), el('span', 'ev-who', player.label), body,
            el('span', 'ev-time', seconds(event.elapsed)));

        const more = el('div', 'ev-more');
        if (event.comment) more.append(el('p', 'ev-comment', event.comment));
        const note = correctionText(event);
        if (note) more.append(el('p', 'ev-note', note));
        if (event.reasoning || event.thinking) {
            const details = el('details');
            details.append(el('summary', '', 'Reasoning'), el('pre', '', reasoningText(event)));
            more.append(details);
        }
        if (more.children.length) item.append(more);

        feedList.prepend(item);
        $('#feed-empty').hidden = true;
        const total = feedList.children.length;
        $('#feed-count').textContent = `${total} move${total === 1 ? '' : 's'}`;
    }

    // ---------- game loop ----------
    function startTimer(seat) {
        stopTimer();
        const ui = seats[seat];
        const started = performance.now();
        ui.status.hidden = true;
        ui.thinking.hidden = false;
        ui.plateThinking.hidden = false;
        ui.plateCount.hidden = true;
        ui.timer.textContent = '0.0s';
        timerHandle = setInterval(() => {
            ui.timer.textContent = seconds((performance.now() - started) / 1000);
        }, 100);
    }

    function stopTimer() {
        clearInterval(timerHandle);
        seats.forEach((ui) => {
            ui.thinking.hidden = true;
            ui.status.hidden = false;
            ui.plateThinking.hidden = true;
            ui.plateCount.hidden = false;
        });
    }

    function showAlert(message) {
        $('#alert-text').textContent = message;
        alertEl.hidden = false;
        return new Promise((resolve) => { alertResolve = resolve; });
    }

    function hideAlert() {
        alertEl.hidden = true;
        alertResolve = null;
    }

    $('#btn-retry').addEventListener('click', () => { const done = alertResolve; hideAlert(); if (done) done('retry'); });
    $('#btn-autoplay').addEventListener('click', () => { const done = alertResolve; hideAlert(); if (done) done('autoplay'); });

    async function runLoop(token) {
        let autoplay = false;
        await sleep(reducedMotion ? 200 : 900);
        while (token === loopToken && !state.over) {
            while (paused && !stepOnce && token === loopToken) await sleep(120);
            if (token !== loopToken) return;

            const players = state.players;
            startTimer(state.current);
            let data;
            try {
                data = await api(`/api/games/${state.id}/move`, { autoplay });
            } catch (error) {
                if (token !== loopToken) return;
                stopTimer();
                $('#callout-main').textContent = `${players[state.current].label} could not move.`;
                $('#callout-sub').textContent = '';
                autoplay = (await showAlert(error.message)) === 'autoplay';
                continue;
            }
            if (token !== loopToken) return;
            autoplay = false;
            stopTimer();

            const { event } = data;
            if (event.action === 'play') {
                await flyToDiscard(event.seat, event.card);
                if (token !== loopToken) return;
                playCardSound('play');
            }
            if (event.drew || event.victim_drew || event.uno_penalty?.length) playCardSound('draw');
            state = { ...data.game, log_file: logFile };
            render();
            const text = describe(event, players);
            $('#callout-main').textContent = text.main;
            $('#callout-sub').textContent = text.sub;
            addFeedItem(event, players);
            showLatest(event);

            if (stepOnce) { stepOnce = false; paused = true; updateControls(); }
            if (!state.over) await sleep(SPEEDS[speed]);
        }
        if (token === loopToken && state.over) finishMatch();
    }

    // ---------- result ----------
    function finishMatch() {
        gamesPlayed++;
        const winner = state.winner;
        if (winner !== null) scores[winner]++;
        renderScores();
        updateControls();

        const card = $('.result-card');
        const reasons = {
            emptied_hand: `Out of cards after ${state.turn - 1} turns.`,
            stalemate: 'Nobody could move, so the smaller hand takes it.',
            turn_limit: 'Turn limit reached, so the smaller hand takes it.',
        };
        if (winner === null) {
            card.dataset.provider = 'bot';
            card.dataset.alt = 'false';
            $('#result-avatar').hidden = true;
            $('#result-kicker').textContent = 'Draw';
            $('#result-title').textContent = 'Dead even';
            $('#result-sub').textContent = 'Both players finished with the same number of cards.';
        } else {
            const player = state.players[winner];
            card.dataset.provider = player.provider;
            card.dataset.alt = seats[winner].root.dataset.alt;
            $('#result-avatar').hidden = false;
            makeAvatar($('#result-avatar'), player.provider);
            $('#result-kicker').textContent = 'Winner';
            $('#result-title').textContent = player.label;
            $('#result-sub').textContent = reasons[state.end_reason] || '';
            $('#callout-main').textContent = `${player.label} wins.`;
            $('#callout-sub').textContent = reasons[state.end_reason] || '';
        }

        const rows = [
            ['Cards left', (p) => p.hand.length],
            ['Cards played', (p) => p.stats.plays],
            ['Cards drawn', (p) => p.stats.drawn],
            ['UNO calls', (p) => p.stats.uno_calls],
            ['UNO penalties', (p) => p.stats.uno_penalties],
            ['Illegal answers retried', (p) => p.stats.retries],
            ['Corrected moves', (p) => p.stats.corrections],
            ['Avg move time', (p) => (p.stats.moves ? `${(p.stats.time_total / p.stats.moves).toFixed(1)}s` : '–')],
            ['Total move time', (p) => `${p.stats.time_total.toFixed(1)}s`],
        ];
        $('#result-body').replaceChildren(...rows.map(([label, read]) => {
            const row = el('tr');
            row.append(el('td', '', label), ...state.players.map((p) => el('td', '', String(read(p)))));
            return row;
        }));

        $('#result-log').textContent = state.log_file ? `Full log: ${state.log_file}` : '';
        $('#result').hidden = false;
        $('#btn-rematch').focus();
    }

    // ---------- controls ----------
    function updateControls() {
        const over = state && state.over;
        btnPause.textContent = over ? 'Rematch' : paused ? 'Resume' : 'Pause';
        btnPause.classList.toggle('primary', Boolean(over || paused));
        btnPause.classList.toggle('secondary', !(over || paused));
        btnStep.hidden = over || !paused;
        for (const button of $('#speed').children) {
            button.setAttribute('aria-checked', String(button.dataset.speed === speed));
        }
    }

    function togglePause() {
        if (!state) return;
        if (state.over) { startGame(); return; }
        paused = !paused;
        updateControls();
    }

    const drawerEl = $('#drawer');
    const btnDetails = $('#btn-details');

    function setDrawer(open) {
        drawerEl.hidden = !open;
        btnDetails.setAttribute('aria-expanded', String(open));
        store.set('uno.details', open);
        // The table changes width when the drawer opens beside it, so fan the hands again.
        if (state && !arenaEl.hidden) requestAnimationFrame(() => [0, 1].forEach(layoutHand));
    }

    btnDetails.addEventListener('click', () => setDrawer(drawerEl.hidden));
    $('#btn-drawer-close').addEventListener('click', () => { setDrawer(false); btnDetails.focus(); });

    btnPause.addEventListener('click', togglePause);
    btnStep.addEventListener('click', () => { stepOnce = true; });
    $('#btn-new').addEventListener('click', showSetup);
    $('#btn-result-new').addEventListener('click', showSetup);
    $('#btn-rematch').addEventListener('click', startGame);
    $('#btn-result-close').addEventListener('click', () => { $('#result').hidden = true; });
    $('#speed').addEventListener('click', (event) => {
        const button = event.target.closest('[data-speed]');
        if (!button) return;
        speed = button.dataset.speed;
        store.set('uno.speed', speed);
        updateControls();
    });

    document.addEventListener('keydown', (event) => {
        if (arenaEl.hidden || event.target.closest('input, select, button, summary')) return;
        if (event.code === 'Space') { event.preventDefault(); togglePause(); }
        if (event.code === 'KeyD') setDrawer(drawerEl.hidden);
        if (event.code === 'Escape') setDrawer(false);
    });

    let resizeHandle = null;
    window.addEventListener('resize', () => {
        clearTimeout(resizeHandle);
        resizeHandle = setTimeout(() => { if (state && !arenaEl.hidden) [0, 1].forEach(layoutHand); }, 120);
    });

    // ---------- boot ----------
    (async () => {
        try {
            config = await api('/api/config');
        } catch (error) {
            const errorEl = $('#setup-error');
            errorEl.textContent = `Could not load the model list: ${error.message}`;
            errorEl.hidden = false;
            return;
        }
        if (!SPEEDS[speed]) speed = 'normal';
        buildSetup();
        const params = new URLSearchParams(location.search);
        // /?replay plays back the newest game log; /?replay=<file> a given one.
        if (params.has('replay')) {
            replayLog = params.get('replay') || '';
            startGame();
            return;
        }
        // /?demo starts a House Bot match straight away.
        if (params.has('demo')) {
            matchup = [{ model: 'house-bot' }, { model: 'house-bot' }];
            startGame();
        }
    })();
})();
