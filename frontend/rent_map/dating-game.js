(function () {
    'use strict';

    const genderLabels = {female: 'Женщина', male: 'Мужчина'};
    const pairSigns = {yin: '◐', yang: '◑'};
    const endMessages = {
        round_timeout: 'Время подтверждения вышло.',
        followup_declined: 'Повторная встреча отменена.',
        participant_cancelled: 'Встреча отменена.',
        unavailable: 'Встреча больше недоступна.'
    };
    const overlapDuration = 5000;

    function element(tag, label, className) {
        const node = document.createElement(tag);
        if (label) node.textContent = label;
        if (className) node.className = className;
        return node;
    }

    function button(label, action) {
        const node = element('button', label);
        node.type = 'button';
        node.addEventListener('click', action);
        return node;
    }

    function field(label, control) {
        const node = element('label', '', 'dating-field');
        node.append(element('span', label), control);
        return node;
    }

    function timeLabel(value) {
        return new Date(value).toLocaleString('ru-RU', {day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'});
    }

    function mount({body, status, api, getMapCenter, subscribe, invitationToken, invite, openProfilePointPicker, ownPointPopup, saveProfileDetails, sharedMap, hostOwnMarker, onVisibleParticipants, onCancelPoint, onBack,
        getParticipantPhotos, filters = {category: 'all', minAge: '', maxAge: ''}}) {
        const mapNode = sharedMap ? sharedMap.getContainer() : element('div', '', 'dating-game-map');
        const content = element('section', '', 'dating-game-sheet');
        const trustArrows = sharedMap && document.getElementById('groupTrustArrows');
        const trustArrowsHidden = trustArrows?.hidden;
        if (trustArrows) trustArrows.hidden = true;
        const lobby = element('dialog', '', 'dating-card dating-game-person-dialog');
        const lobbyBody = element('div', '', 'dating-game-lobby-section');
        const lobbyResult = element('div', '', 'dating-game-lobby-section');
        const lobbyButton = button('Лобби', () => {
            lobby.showModal();
            refresh();
        });
        lobby.setAttribute('aria-label', 'Лобби');
        const lobbyError = element('div');
        lobby.append(lobbyBody, lobbyResult, lobbyError);
        const lobbyInvite = trustArrows && appendGameActions(lobby, lobby);
        const lobbyClose = button('К карте', () => lobby.close());
        const lobbyBack = button('Назад', () => (onBack || onCancelPoint)?.());
        lobby.append(lobbyBack);
        lobby.addEventListener('cancel', event => {
            if (mode !== 'lobby') event.preventDefault();
        });
        lobbyClose.hidden = true;
        if (trustArrows) {
            lobby.append(lobbyClose);
            content.classList.add('dating-game-sheet-lobby');
            lobbyButton.className = 'button secondary dating-game-lobby-control';
            lobbyButton.hidden = true;
            trustArrows.parentElement.insertBefore(lobbyButton, trustArrows);
        }
        const marker = element('div', '', 'dating-game-crosshair');
        const inviterHint = element('span');
        const entranceHint = element('p');
        entranceHint.append(inviterHint, element('span', 'Войдите в лобби, отметьте симпатии - и получите приглашение!'));
        marker.setAttribute('aria-hidden', 'true');
        const wrapper = element('div', '', 'dating-game');
        if (sharedMap) wrapper.classList.add('dating-game-shared');
        else wrapper.append(mapNode);
        const lobbyRoundLabel = element('p', '', 'dating-game-round-label');
        const lobbyDialogRoundLabel = element('p');
        lobbyRoundLabel.hidden = true;
        wrapper.append(marker, content, lobbyRoundLabel, lobby);
        body.replaceChildren(wrapper);

        let state, map, layers, resizeObserver, unsubscribe, fallback, clock, active = true;
        let queue = Promise.resolve();
        let mutationCount = 0;
        let mutationUncertain = false;
        let profileSaveUncertain = false;
        let requestVersion = 0;
        let pendingRefresh;
        const cancelRequests = new Set();
        function request(path, method, data, timeoutMs = 30000) {
            const controller = new window.AbortController();
            let cancel;
            let timer;
            const timeout = new Promise((_, reject) => {
                cancel = () => {
                    reject(new Error('timeout'));
                    controller.abort();
                };
                timer = window.setTimeout(cancel, timeoutMs);
            });
            cancelRequests.add(cancel);
            const response = Promise.resolve().then(() => {
                if (!controller.signal.aborted) return api(path, method, data, undefined, controller.signal);
            });
            return Promise.race([response, timeout]).finally(() => {
                window.clearTimeout(timer);
                cancelRequests.delete(cancel);
            });
        }
        let serverOffset = 0;
        const now = () => Date.now() + serverOffset;
        const refreshOnVisible = () => {
            if (document.visibilityState === 'visible') refresh();
        };
        let countdownEnd = 0;
        let point;
        let framedPair;
        let selectedPerson;
        let lobbyFilter = filters.category, minAge = filters.minAge, maxAge = filters.maxAge;
        const filtersHost = element('div', '', 'group-map-filters dating-map-filters');
        const filtersPanel = element('details', '', 'group-map-sources');
        const filterToggle = element('summary', 'Фильтры');
        const filtersOptions = element('div', '', 'group-map-filter-options');
        filtersPanel.append(filterToggle, filtersOptions);
        filtersHost.append(filtersPanel);
        buildFilters();
        let closePointPicker;

        let personClickTimer;
        let mode;
        let modeKey;
        let profileForm;
        let roundLabel;
        let clockLabel;
        let lastRender;
        let lastMarkers;
        let lastStage;
        let selectedSlots;
        let acceptedInvite = false;
        let inviteAcceptanceUncertain = false;
        let actionErrorTarget;
        let invitationDetails;
        const previewInvite = invitationToken && request('invite/' + encodeURIComponent(invitationToken) + '/').then(details => {
            invitationDetails = details;
            acceptedInvite = details?.accepted === true;
            if (details?.inviter?.pseudonym) inviterHint.textContent = 'Приглашает ' + details.inviter.pseudonym + '. ';
            return true;
        }, () => {
            if (active) status.textContent = 'Приглашение недоступно. Вы можете войти в игру.';
            return false;
        });

        const validPoint = value => value && Number.isFinite(value.latitude) && Number.isFinite(value.longitude);
        const coords = value => [value.latitude, value.longitude];
        const centerPoint = () => {
            const center = map.getCenter().wrap();
            return {latitude: center.lat, longitude: center.lng};
        };

        function initMap() {
            if (!window.L) {
                mapNode.textContent = 'Карта недоступна. Откройте игру ещё раз.';
                return;
            }
            if (sharedMap) {
                map = sharedMap;
            } else {
                const camera = getMapCenter?.();
                const center = camera?.center || camera;
                map = window.L.map(mapNode, {zoomControl: false});
                map.attributionControl.setPrefix('<a href="https://leafletjs.com" target="_blank" rel="noopener">Leaflet</a>');
                map.setView(center || [20, 0], camera?.zoom ?? (center ? 14 : 2));
                window.L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
                    maxZoom: 19, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
                }).addTo(map);
                window.L.control.zoom({position: 'topright'}).addTo(map);
            }
            layers = window.L.layerGroup().addTo(map);
            map.on('click', onMapClick);
            mapNode.addEventListener('keydown', onMapKey, true);
            if (window.ResizeObserver) {
                resizeObserver = new window.ResizeObserver(() => {
                    map.invalidateSize();
                });
                resizeObserver.observe(mapNode);
            }
            window.requestAnimationFrame(() => { if (active) map.invalidateSize(); });
        }

        function onMapKey(event) {
            if (event.target !== mapNode || event.key !== 'Enter' || event.repeat || event.altKey || event.ctrlKey || event.metaKey) return;
            if (placePairPoint(centerPoint())) event.preventDefault();
        }

        function onMapClick(event) {
            if (event.originalEvent?.detail > 1) return;
            const location = event.latlng.wrap();
            placePairPoint({latitude: location.lat, longitude: location.lng});
        }

        function placePairPoint(location) {
            const pair = state?.pair;
            if (content.hidden || mutationCount || !pair || pair.places?.length || pair.matched_place_id || !['place', 'time'].includes(pair.stage) || !validPoint(location)) return false;
            if (location.latitude === pair.my_position?.latitude && location.longitude === pair.my_position?.longitude) return false;
            pairAction('position', location, pair.id);
            return true;
        }

        function applyState(next, preserveLobby = false) {
            if (!active) return;
            const initial = !state;
            state = next;
            const serverTime = Date.parse(state.server_now);
            if (Number.isFinite(serverTime)) serverOffset = serverTime - Date.now();
            point = state.game_point;
            const initialPoint = point || state.pair?.place || state.pair?.my_position;
            if (initial && !getMapCenter && map && validPoint(initialPoint)) {
                map.setView(coords(initialPoint), 16, {animate: false});
            }
            render(preserveLobby);
            const pair = state.pair;
            if (map && mode === 'pair' && framedPair !== pair.id && validPoint(pair.my_position) && validPoint(pair.other_position)) {
                framedPair = pair.id;
                const places = (pair.places || []).map(({lat, lon}) => ({latitude: lat, longitude: lon})).filter(validPoint);
                map.fitBounds([coords(pair.my_position), coords(pair.other_position), ...places.map(coords)], {
                    maxZoom: 16, paddingTopLeft: [32, 64], paddingBottomRight: [32, content.offsetHeight + 24], animate: false,
                });
            }
        }

        function getActionErrorTarget() {
            if (!actionErrorTarget) {
                actionErrorTarget = document.createElement('div');
                actionErrorTarget.className = 'dating-action-error';
                (status.parentElement || wrapper).append(actionErrorTarget);
            }
            return actionErrorTarget;
        }

        function refresh() {
            if (!active || mutationCount) return;
            if (pendingRefresh?.version === requestVersion) return pendingRefresh.promise;
            const promise = readLobby().finally(() => {
                if (pendingRefresh?.promise === promise) pendingRefresh = undefined;
            });
            pendingRefresh = {version: requestVersion, promise};
            return promise;
        }

        async function readLobby() {
            const version = ++requestVersion;
            try {
                const next = await request('lobby/', undefined, undefined, state ? 30000 : 10000);
                if (!active || version !== requestVersion) return false;
                if (!next || typeof next !== 'object') throw new Error('lobby response unavailable');
                window.clearMiniAppError(lobbyError);
                const errorTarget = status.nextElementSibling;
                if (errorTarget?.classList.contains('dating-lobby-error')) {
                    window.clearMiniAppError(errorTarget);
                }
                const roundEnded = trustArrows && state?.joined && state.round_closes_at !== next.round_closes_at &&
                    !next.joined && (!next.pair || next.pair.stage === 'closed');
                applyState(next, roundEnded);
                mutationUncertain = false;
                profileSaveUncertain = false;
                if (roundEnded && !lobby.open) lobby.showModal();
                return true;
            } catch (error) {
                if (active && version === requestVersion) {
                    if (!state) lobbyResult.replaceChildren();
                    let errorTarget = lobby.open ? lobbyError : status.nextElementSibling;
                    if (!lobby.open && !errorTarget?.classList.contains('dating-lobby-error')) {
                        errorTarget = document.createElement('div');
                        errorTarget.className = 'dating-lobby-error';
                        status.after(errorTarget);
                    }
                    window.showMiniAppError(errorTarget, {
                        title: 'Не удалось загрузить лобби',
                        operation: 'Загрузка лобби',
                        error,
                        retry: state && !mutationUncertain ? undefined : refresh,
                        background: Boolean(state) && !mutationUncertain
                    });
                }
                return false;
            }
        }

        function action(actionName, data) {
            if (mutationUncertain || (mutationCount && ['join', 'leave'].includes(actionName))) return;
            if (actionErrorTarget) window.clearMiniAppError(actionErrorTarget);
            mutationCount += 1;
            requestVersion += 1;
            queue = queue.then(async () => {
                if (!active || mutationUncertain) return;
                try {
                    if (actionName === 'join' && invitationToken && inviteAcceptanceUncertain) {
                        const inviteState = await request('invite/' + encodeURIComponent(invitationToken) + '/');
                        if (!active) return;
                        if (!inviteState || typeof inviteState.accepted !== 'boolean') throw new Error('invitation state unavailable');
                        acceptedInvite = inviteState.accepted;
                        inviteAcceptanceUncertain = false;
                    }
                    if (actionName === 'join' && !acceptedInvite && await previewInvite) {
                        if (!active) return;
                        inviteAcceptanceUncertain = true;
                        try {
                            await request('invite/' + encodeURIComponent(invitationToken) + '/', 'POST');
                            acceptedInvite = true;
                            inviteAcceptanceUncertain = false;
                        } catch (error) {
                            const statusCode = Number(error && (error.httpStatus || error.status));
                            if (statusCode >= 400 && statusCode < 500) inviteAcceptanceUncertain = false;
                            throw error;
                        }
                    }
                    if (!active || mutationUncertain) return;
                    if (actionName === 'position') {
                        await request('lobby/', 'POST', {action: 'movement_started', pair_id: data.pair_id});
                        if (!active) return;
                    }
                    const next = await request('lobby/', 'POST', {action: actionName, ...data});
                    if (!next || typeof next !== 'object') throw new Error('lobby response unavailable');
                    if (mutationCount === 1) applyState(next);
                    status.textContent = '';
                } catch (error) {
                    if (!active) return;
                    const statusCode = Number(error && (error.httpStatus || error.status));
                    mutationUncertain = !(statusCode >= 400 && statusCode < 500);
                    window.showMiniAppError(getActionErrorTarget(), {
                        title: 'Не удалось выполнить действие.', operation: 'Изменение в знакомствах', error
                    });
                }
            }).finally(() => {
                mutationCount -= 1;
                if (!mutationCount) refresh();
            });
        }

        function pairAction(name, data = {}, pairId = state.pair.id) {
            action(name, {pair_id: pairId, ...data});
        }

        function lobbyAction(name, data = {}) {
            action(name, {round_closes_at: state.round_closes_at, ...data});
        }

        const profileVisibility = 'Другие участники увидят ваш пол, дату рождения, возраст в полных годах и примерную точку на карте.';

        function renderProfile(result) {
            if (profileForm) { result.append(profileForm); return; }
            profileForm = element('section', '', 'dating-game-profile');
            roundLabel = element('p');
            const join = button('Войти', () => {
                if (mutationCount || mutationUncertain) return;
                if (!validPoint(point)) {
                    if (openProfilePointPicker) openPointEditor();
                    return;
                }
                openProfileForm(lobby, join, true);
            });
            join.className = 'dating-game-join';
            profileForm.append(roundLabel, entranceHint);
            if (lobbyInvite) {
                lobbyInvite.remove();
                profileForm.append(lobbyInvite);
            }
            profileForm.append(join);
            result.append(profileForm);
        }

        function updateRoundLabel() {
            const closesAt = Date.parse(state.round_closes_at);
            const hasRound = Number.isFinite(closesAt);
            lobbyRoundLabel.hidden = mode !== 'lobby' || !hasRound;
            lobbyDialogRoundLabel.hidden = !hasRound;
            const seconds = Math.max(0, Math.ceil((closesAt - now()) / 1000));
            const remaining = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`;
            const labels = mode === 'lobby' ? [lobbyRoundLabel, lobbyDialogRoundLabel] : [roundLabel];
            const label = !hasRound ? '' : mode === 'lobby'
                ? `До конца раунда · ${remaining}`
                : `Следующий раунд в ${timeLabel(state.round_closes_at)} · через ${remaining}`;
            for (const node of labels) {
                if (node && node.textContent !== label) node.textContent = label;
            }
        }

        function openProfileForm(host, opener, joining) {
            const profile = state.profile || {};
            const knownGender = Object.hasOwn(genderLabels, profile.gender) ? profile.gender : '';
            const [year, month, day] = String(profile.dob || '').split('-').map(Number);
            if (joining && knownGender && year && month && day) {
                lobbyAction('join', {...point});
                return;
            }
            if (wrapper.querySelector('.dating-game-profile-completion')) return;

            const form = element('form', '', 'dating-game-sheet dating-game-profile-completion');
            form.setAttribute('aria-label', joining ? 'Вход в игру' : 'Мой профиль');
            if (!joining) form.append(element('h3', 'Мой профиль'), element('p', profileVisibility));
            const gender = !joining || !knownGender ? element('select') : null;
            if (gender) {
                gender.required = joining;
                gender.append(new Option('Выберите', ''));
                Object.entries(genderLabels).forEach(([value, name]) => gender.append(new Option(name, value)));
                gender.value = knownGender;
                form.append(field('Пол', gender));
            }
            const birthday = [];
            if (!joining || !(year && month && day)) {
                const dateFields = element('fieldset', '', 'dating-game-date-fields');
                dateFields.append(element('legend', 'Дата рождения'));
                for (const [label, value, limit] of [
                    ['Год', year, new Date().getFullYear()],
                    ['Месяц', month, 12],
                    ['День', day, 31],
                ]) {
                    if (joining && value) {
                        birthday.push(value);
                        continue;
                    }
                    const input = element('input');
                    input.type = 'number';
                    input.inputMode = 'numeric';
                    input.min = '1';
                    input.max = String(limit);
                    input.required = joining || label === 'Год';
                    input.value = value || '';
                    dateFields.append(field(input.required ? label : label + ' (необязательно)', input));
                    birthday.push(input);
                }
                if (!joining) {
                    const [, monthInput, dayInput] = birthday;
                    const updateDay = () => {
                        dayInput.disabled = !Number(monthInput.value);
                        if (dayInput.disabled) dayInput.value = '';
                    };
                    monthInput.addEventListener('input', updateDay);
                    updateDay();
                }
                form.append(dateFields);
            }

            const feedback = element('p');
            let profileWriteBlocked = profileSaveUncertain;
            feedback.setAttribute('role', 'status');
            if (profileWriteBlocked) window.showMiniAppError(feedback, {
                title: 'Не удалось подтвердить сохранение профиля.', operation: 'Проверка профиля',
                error: new Error('profile state unavailable'), retry: refresh
            });
            const editProfile = joining && wrapper.querySelector('.dating-game-edit-profile');
            if (editProfile) editProfile.hidden = true;
            const close = () => {
                if (!form.parentElement) return;
                if (host === lobby) lobby.removeEventListener('close', close);
                form.remove();
                opener.hidden = false;
                if (editProfile) editProfile.hidden = false;
                if (host !== lobby || lobby.open) opener.focus();
            };
            const save = button(joining ? 'Сохранить и войти' : 'Сохранить', () => {});
            save.type = 'submit';
            const cancel = button('Отмена', () => { if (!save.disabled && (!joining || !mutationCount)) close(); });
            form.append(feedback, save, cancel);
            form.addEventListener('submit', async event => {
                event.preventDefault();
                if (save.disabled || profileWriteBlocked || (joining && (mutationCount || !validPoint(point)))) return;
                const data = {};
                if (gender && (joining || gender.value !== knownGender)) data.gender = gender.value || null;
                if (birthday.length) {
                    const parts = birthday.map(part => Number(part.value ?? part));
                    if (joining && !parts.every(Boolean)) {
                        feedback.textContent = 'Укажите день, месяц и год рождения.';
                        return;
                    }
                    if (!parts[0] || (!parts[1] && parts[2])) {
                        feedback.textContent = !parts[0] ? 'Укажите год рождения.' : 'Для дня укажите месяц.';
                        return;
                    }
                    const dob = parts.filter(Boolean).map((part, index) => String(part).padStart(index === 0 ? 4 : 2, '0')).join('-');
                    if (joining || dob !== (profile.dob || '')) data.dob = dob;
                }
                if (joining) {
                    lobbyAction('join', {...point, ...data});
                    return;
                }
                if (!Object.keys(data).length) { close(); return; }
                window.clearMiniAppError(feedback);
                save.disabled = true;
                cancel.disabled = true;
                try {
                    await saveProfileDetails(data);
                    if (!active) return;
                    await refresh();
                    close();
                    status.textContent = 'Профиль сохранён.';
                } catch (error) {
                    const statusCode = Number(error && (error.httpStatus || error.status));
                    const uncertain = !(statusCode >= 400 && statusCode < 500);
                    profileWriteBlocked = uncertain;
                    profileSaveUncertain = uncertain;
                    if (uncertain) await refresh();
                    window.showMiniAppError(feedback, {
                        title: uncertain ? 'Не удалось подтвердить сохранение профиля.' : 'Не удалось сохранить профиль.',
                        operation: 'Сохранение профиля знакомств', error, retry: profileSaveUncertain ? refresh : undefined
                    });
                } finally {
                    save.disabled = false;
                    cancel.disabled = false;
                }
            });
            opener.hidden = true;
            host.append(form);
            if (host === lobby) lobby.addEventListener('close', close, {once: true});
            (gender || birthday.find(part => typeof part !== 'number'))?.focus();
        }

        function filteredParticipants() {
            return (state.participants || []).filter(person =>
                (lobbyFilter !== 'new' || !person.opened) &&
                (lobbyFilter !== 'liked' || person.liked) &&
                (!minAge || person.age >= Number(minAge)) && (!maxAge || person.age <= Number(maxAge)));
        }

        function drawMarkers() {
            if (!layers) return;
            const pair = state.pair;
            const participants = mode === 'lobby' ? filteredParticipants() : [];
            const photosByUuid = participants.length ? getParticipantPhotos?.() : undefined;
            const photos = participants.map(person => person.profile_uuid && photosByUuid?.get(person.profile_uuid));
            const pairPoints = pair ? [pair.my_position, pair.other_position].filter(validPoint) : [];
            const visiblePoints = mode === 'pair' ? pairPoints : participants;
            onVisibleParticipants?.(participants.map(person => person.profile_uuid).filter(Boolean), visiblePoints.filter(validPoint).map(coords), validPoint(point) ? point : null);
            const snapshot = JSON.stringify([mode, point, participants, photos, pair?.stage, pair?.my_position, pair?.other_position, pair?.overlap_place, pair?.place, pair?.places, pair?.lit_place_ids, pair?.matched_place_id]);
            if (snapshot === lastMarkers) return;
            lastMarkers = snapshot;
            layers.clearLayers();
            if (mode !== 'pair' && !hostOwnMarker && validPoint(point)) {
                const icon = window.L.divIcon({
                    className: 'dating-game-pin dating-game-own-point',
                    html: element('span', 'Вы'), iconSize: [48, 48],
                });
                const ownMarker = window.L.marker(coords(point), {icon, title: 'Вы', alt: 'Вы', zIndexOffset: 1000}).addTo(layers);
                if (ownPointPopup) ownMarker.bindPopup(() => ownPointPopup(openPointEditor));
                else ownMarker.on('click', openPointEditor);
            }
            if (mode === 'lobby') {
                for (const [index, person] of participants.entries()) {
                    if (!validPoint(person)) continue;
                    const mark = genderLabels[person.gender] || 'Участник';
                    const label = [mark, person.age].filter(Boolean).join(', ');
                    const initials = (person.pseudonym || '').trim().split(/\s+/).slice(0, 2)
                        .map(name => Array.from(name)[0] || '').join('').toUpperCase() || '?';
                    const avatar = element('span', initials, 'dating-game-avatar');
                    if (photos[index]) {
                        const image = element('img');
                        image.alt = '';
                        image.addEventListener('load', () => avatar.replaceChildren(image));
                        image.addEventListener('error', () => { avatar.textContent = initials; });
                        image.src = photos[index];
                    }
                    const icon = window.L.divIcon({className: 'dating-game-pin' + (person.liked ? ' dating-game-liked' : ''), html: avatar, iconSize: [48, 48]});
                    const personMarker = window.L.marker(coords(person), {icon, title: label, alt: label, bubblingMouseEvents: false}).addTo(layers);
                    personMarker.on('click', () => {
                        window.clearTimeout(personClickTimer);
                        personClickTimer = window.setTimeout(() => {
                            selectedPerson = person.person_id;
                            lastRender = undefined;
                            render();
                            lobbyAction('open', {person_id: person.person_id});
                        }, 300);
                    });
                    personMarker.on('dblclick', event => {
                        window.clearTimeout(personClickTimer);
                        event.originalEvent?.stopPropagation();
                        toggleLike(person);
                    });
                }
            }
            if (mode !== 'pair' || !pair) return;
            const otherSymbol = pairSigns[pair.other_symbol] || pairSigns[pair.my_symbol === 'yin' ? 'yang' : 'yin'];
            if (pair.stage === 'place' && !pair.places?.length && validPoint(pair.overlap_place)) {
                window.L.circle(coords(pair.overlap_place), {radius: 30, color: '#236649', fillOpacity: 0.12, interactive: false}).addTo(layers);
            }
            const pins = [
                [pair.my_position, pairSigns[pair.my_symbol], 'Ваш знак', [34, 17]],
                [pair.other_position, otherSymbol, 'Знак партнёра', [0, 17]],
                [pair.matched_place_id ? null : pair.place, '☯', 'Место встречи', [17, 34]],
            ];
            for (const [location, sign, label, iconAnchor] of pins) {
                if (!validPoint(location)) continue;
                const icon = window.L.divIcon({className: 'dating-game-symbol', html: element('span', sign), iconSize: [34, 34], iconAnchor});
                window.L.marker(coords(location), {icon, title: label, alt: label, interactive: false, keyboard: false}).addTo(layers);
            }
            const choosing = pair.stage === 'place' && !pair.matched_place_id;
            const matchedPlace = pair.places?.find(place => place.id === pair.matched_place_id);
            const selectedPlaces = matchedPlace ? [matchedPlace] : [];
            if (pair.matched_place_id && !matchedPlace && validPoint(pair.place)) {
                selectedPlaces.push({id: pair.matched_place_id, title: pair.place.title, lat: pair.place.latitude, lon: pair.place.longitude});
            }
            for (const place of choosing ? (pair.places || []) : selectedPlaces) {
                const location = {latitude: place.lat, longitude: place.lon};
                if (!validPoint(location)) continue;
                const lit = pair.lit_place_ids?.includes(place.id);
                const likedEvent = choosing && place.kind === 'event' && place.liked;
                const label = choosing ? place.title + (likedEvent ? ' · Вам нравится' : '') : 'Место встречи' + (place.title ? ': ' + place.title : '');
                const symbol = likedEvent ? '♥' : place.kind === 'event' ? '★' : '◇';
                const mark = element(choosing ? 'button' : 'span', choosing ? symbol : '☯');
                mark.setAttribute('aria-label', label);
                if (choosing) {
                    mark.type = 'button';
                    mark.setAttribute('aria-pressed', String(Boolean(lit)));
                    mark.setAttribute('style', 'position:relative;min-width:48px;min-height:48px;border:0;border-radius:inherit;background:transparent;color:inherit;font:inherit;cursor:pointer');
                    const title = element('span', place.title);
                    title.setAttribute('aria-hidden', 'true');
                    title.setAttribute('style', 'position:absolute;top:100%;left:50%;transform:translateX(-50%);width:max-content;max-width:128px;padding:2px 6px;border-radius:4px;background:#214e3b;color:white;font:600 12px/1.2 sans-serif;overflow-wrap:anywhere;pointer-events:none');
                    mark.append(title);
                    mark.addEventListener('click', event => {
                        event.stopPropagation();
                        if (!mutationCount && !mutationUncertain && state.pair?.id === pair.id && state.pair.stage === 'place' && !state.pair.matched_place_id) {
                            pairAction('toggle_place', {place_id: place.id}, pair.id);
                        }
                    });
                }
                const size = choosing ? 48 : 60;
                const icon = window.L.divIcon({
                    className: 'dating-game-pin' + (lit || !choosing ? ' dating-game-liked' : ''),
                    html: mark, iconSize: [size, size],
                });
                window.L.marker(coords(location), {
                    icon, title: label, alt: label, keyboard: false, interactive: choosing,
                    bubblingMouseEvents: false, zIndexOffset: choosing ? 0 : 1000,
                }).addTo(layers);
            }
        }

        function openPointEditor() {
            if (!openProfilePointPicker) return;
            if (lobby.open) lobby.close();
            if (!validPoint(point) && validPoint(invitationDetails?.inviter?.area)) map.setView(coords(invitationDetails.inviter.area), 15, {animate: false});
            closePointPicker = openProfilePointPicker({
                coords: validPoint(point) ? coords(point) : null,
                onSave(next) {
                    if (!active) return;
                    state.game_point = next;
                    point = next;
                    drawMarkers();
            if (mode === 'profile' && !lobby.open) lobby.showModal();
                },
                onCancel() { if (active && mode === 'profile' && !lobby.open) lobby.showModal(); },
            }) || closePointPicker;
        }
        function safetyButtons(section, send) {
            section.append(button('Заблокировать', () => {
                if (window.confirm('Заблокировать участника?')) send('block');
            }));
        }

        function toggleLike(person) {
            const liked = !person.liked;
            person.liked = liked;
            lastMarkers = undefined;
            lastRender = undefined;
            render();
            lobbyAction(liked ? 'like' : 'unlike', {person_id: person.person_id});
        }

        function appendGameActions(host, profileHost) {
            if (saveProfileDetails) {
                const editProfile = button('Мой профиль', () => openProfileForm(profileHost, editProfile, false));
                editProfile.className = 'dating-game-edit-profile';
                host.append(editProfile);
            }
            if (invite) {
                const inviteButton = button('Пригласить', invite);
                host.append(inviteButton);
                return inviteButton;
            }
        }

        function buildFilters() {
            const filter = element('select');
            [['all', 'Все'], ['new', 'Новые'], ['liked', 'Симпатии']].forEach(([value, label]) => filter.append(new Option(label, value)));
            filter.value = lobbyFilter;
            const ageFrom = element('input'), ageTo = element('input');
            ageFrom.type = ageTo.type = 'number';
            ageFrom.min = ageTo.min = '1';
            ageFrom.max = ageTo.max = '120';
            ageFrom.value = minAge;
            ageTo.value = maxAge;
            function changeFilter() {
                filters.category = lobbyFilter = filter.value;
                filters.minAge = minAge = ageFrom.value;
                filters.maxAge = maxAge = ageTo.value;
                const filterActive = lobbyFilter !== 'all' || Boolean(minAge || maxAge);
                filterToggle.classList.toggle('filters-active', filterActive);
                filterToggle.setAttribute('aria-label', filterActive ? 'Фильтры, есть активные' : 'Фильтры');
                if (state) {
                    lastRender = undefined;
                    lastMarkers = undefined;
                    render();
                }
            }
            filter.addEventListener('change', changeFilter);
            ageFrom.addEventListener('change', changeFilter);
            ageTo.addEventListener('change', changeFilter);
            const reset = button('Сбросить', () => {
                filter.value = 'all';
                ageFrom.value = ageTo.value = '';
                changeFilter();
            });
            reset.className = 'button secondary';
            filtersOptions.append(field('Показывать', filter), field('Возраст от', ageFrom),
                field('Возраст до', ageTo), reset);
            changeFilter();
        }

        function renderLobby() {
            const participants = state.participants || [];
            const children = [element('h3', 'Лобби'), lobbyDialogRoundLabel,
                element('p', participants.length ? 'Откройте карточку участника на карте.' : 'Пока нет других участников.'),
                button('Выйти из лобби', () => lobbyAction('leave'))];
            if (lobbyInvite) {
                lobbyInvite.remove();
                children.push(lobbyInvite);
            }
            if (!trustArrows) children.push(lobbyClose);
            lobbyBody.replaceChildren(...children);
            if (!trustArrows) content.append(lobbyButton);
            const person = participants.find(candidate => candidate.person_id === selectedPerson);
            if (person) {
                const card = element('dialog', '', 'dating-card dating-game-person-dialog');
                card.setAttribute('aria-label', 'Профиль участника');
                card.addEventListener('close', () => { selectedPerson = undefined; });
                card.append(element('h4', [person.pseudonym, genderLabels[person.gender], person.age].filter(Boolean).join(', ')));
                if (person.dob) card.append(element('p', 'Дата рождения ' + person.dob.split('-').reverse().join('.')));
                card.append(button(person.liked ? 'Убрать симпатию' : 'Симпатия', () => toggleLike(person)));
                for (const [label, url] of [['Профиль Telegram', person.telegram_profile_url], ['Профиль доверия', person.bot_profile_url]]) {
                    if (!url || !/^(?:tg:\/\/user\?id=\d+|https:\/\/(?:t\.me|telegram\.me)\/[\w+/-]+(?:\?[^\s]*)?)$/i.test(url)) continue;
                    const link = element('a', label);
                    link.href = url;
                    link.target = '_blank';
                    link.rel = 'noopener noreferrer';
                    card.append(link);
                }
                safetyButtons(card, name => lobbyAction(name, {person_id: person.person_id}));
                card.append(button('Закрыть', () => card.close()));
                content.append(card);
                card.showModal();
            }
        }

        function renderTime(pair) {
            const slots = element('fieldset', '', 'dating-game-slots');
            slots.append(element('legend', 'Выберите время встречи'));
            selectedSlots ||= new Set(pair.my_slots || []);
            for (const slot of pair.available_slots || []) {
                const check = element('input');
                check.type = 'checkbox';
                check.checked = selectedSlots.has(slot);
                check.addEventListener('change', () => {
                    if (check.checked) selectedSlots.add(slot);
                    else selectedSlots.delete(slot);
                });
                const partnerSelected = (pair.other_slots || []).includes(slot);
                slots.append(field(timeLabel(slot) + (partnerSelected ? ' · выбрано партнёром' : ''), check));
            }
            content.append(slots, button('Сохранить время', () => pairAction('select_slots', {slots: [...selectedSlots]})));
            if (pair.earliest_slot && pair.my_confirmed) content.append(element('p', 'Вы подтвердили. Ждём партнёра.'));
            else if (pair.earliest_slot) {
                const time = new Date(pair.earliest_slot).toLocaleTimeString('ru-RU', {hour: '2-digit', minute: '2-digit'});
                content.append(button('Пойти в ' + time, () => pairAction('confirm', {place: pair.place, slot: pair.earliest_slot})));
            } else content.append(element('p', 'Пока нет общего времени.'));
        }

        function renderPair() {
            const pair = state.pair;
            content.append(element('h3', 'Ваша встреча'));
            if (pair.deadline_at && ['place', 'time'].includes(pair.stage)) {
                content.append(element('p', 'Подтвердите встречу до ' + timeLabel(pair.deadline_at)));
            }
            if (pair.stage === 'place') {
                if (pair.places?.length) {
                    content.append(
                        element('p', 'Зажгите места, где хотите встретиться. Пока ваш выбор не совпал, каждый видит только свои отметки.'),
                        element('p', '◇ Место · ★ Событие · ♥ Вам нравится · розовый круг — зажжено'),
                    );
                } else {
                    content.append(element('p', 'Коснитесь карты, чтобы поставить свой знак. Когда оба знака будут в пределах 30 м, подождите 5 секунд.'));
                    clockLabel = element('p');
                    clockLabel.setAttribute('role', 'status');
                    content.append(clockLabel);
                    updateClock();
                }
            }
            if (pair.stage === 'time') {
                const chosenPlace = pair.places?.find(place => place.id === pair.matched_place_id);
                const title = chosenPlace?.title || pair.place?.title;
                const placeText = pair.matched_place_id ? (title ? '☯ Место встречи: ' + title : '☯ Место выбрано.') : '☯ Место выбрано. Коснитесь карты, чтобы предложить новое место.';
                content.append(element('p', placeText));
                renderTime(pair);
            }
            if (pair.earliest_slot && ['confirmed', 'followup'].includes(pair.stage)) {
                content.append(element('p', 'Встреча подтверждена · ' + timeLabel(pair.earliest_slot)));
            }
            if (pair.stage === 'followup') {
                content.append(element('p', 'Пока вы ждёте, играть с другими нельзя.'));
                if (pair.my_showed_interest) content.append(element('p', 'Ваш ответ сохранён.'));
                else content.append(button('Хочу ещё встретиться', () => pairAction('answer', {yes: true})));
                content.append(button('Нет, в лобби', () => pairAction('answer', {yes: false})));
                const cancel = button('Отменить встречу', () => {
                    if (content.querySelector('.dating-game-cancel')) return;
                    const warning = element('div', '', 'dating-game-cancel');
                    warning.setAttribute('role', 'group');
                    warning.setAttribute('aria-label', 'Отмена встречи');
                    const keep = button('Оставить встречу', () => {
                        warning.remove();
                        cancel.focus();
                    });
                    warning.append(
                        element('p', 'Если отмените встречу, второй участник увидит ваш профиль'),
                        button('Отменить встречу', () => pairAction('cancel', {confirm_disclosure: true})),
                        keep,
                    );
                    cancel.after(warning);
                    keep.focus();
                });
                content.append(cancel);
            } else {
                content.append(button('Выйти из встречи', () => {
                    if (window.confirm('Выйти из встречи?')) pairAction('cancel');
                }));
            }
            safetyButtons(content, name => pairAction(name));
        }

        function updateClock() {
            if (mode && mode !== 'pair') updateRoundLabel();
            if (!clockLabel) return;
            const seconds = countdownEnd ? Math.max(0, Math.ceil((countdownEnd - now()) / 1000)) : 0;
            const label = seconds ? `Осталось ${seconds} с` : '';
            if (clockLabel.textContent !== label) clockLabel.textContent = label;
        }

        function render(preserveLobby = false) {
            const pair = state.pair;
            const previousMode = mode;
            mode = pair && pair.stage !== 'closed' ? 'pair' : state.joined ? 'lobby' : 'profile';
            lobbyRoundLabel.hidden = mode !== 'lobby';
            const showLobbyControl = trustArrows && mode === 'lobby';
            if (trustArrows) trustArrows.hidden = mode !== 'lobby';
            if (pair?.stage !== lastStage) {
                lastStage = pair?.stage;
                selectedSlots = undefined;
            }
            const nextModeKey = pair && mode === 'pair' ? `pair:${pair.id}` : mode;
            if (nextModeKey !== modeKey) {
                modeKey = nextModeKey;
                profileForm = undefined;
                selectedSlots = undefined;
                point = state.game_point;
            }
            marker.textContent = content.hidden ? '📍' : '';
            countdownEnd = pair?.overlap_started_at && pair.stage === 'place'
                ? new Date(pair.overlap_started_at).getTime() + overlapDuration : 0;
            drawMarkers();
            const renderKey = JSON.stringify([mode, mode === 'profile' ? pair : state, selectedPerson]);
            if (renderKey === lastRender) {
                if (mode !== 'pair') updateRoundLabel();
                return;
            }
            lastRender = renderKey;
            clockLabel = undefined;
            content.replaceChildren();
            if (trustArrows) {
                lobbyButton.hidden = !showLobbyControl || content.hidden === true;
                content.classList.toggle('dating-game-sheet-lobby', mode !== 'pair');
            }
            if (lobby.open && previousMode !== mode && mode !== 'profile' && !preserveLobby) lobby.close();
            if (mode === 'profile' && !lobby.open && !content.hidden) lobby.showModal();
            lobbyBack.hidden = mode === 'lobby';
            if (mode === 'pair' || !trustArrows) appendGameActions(content, wrapper);
            if (mode === 'lobby') {
                if (!filtersHost.parentElement) (trustArrows ? trustArrows.parentElement : wrapper).append(filtersHost);
            } else {
                filtersPanel.open = false;
                if (filtersHost.parentElement) filtersHost.remove();
            }
            lobbyClose.hidden = trustArrows ? !showLobbyControl : mode !== 'lobby';
            if (mode !== 'lobby') lobbyBody.replaceChildren();
            lobbyResult.replaceChildren();
            const result = mode === 'pair' ? content : lobbyResult;
            if (pair?.stage === 'closed') {
                result.append(element('p', endMessages[pair.close_reason] || 'Встреча завершена.'));
                if (/^https:\/\/(?:t\.me|telegram\.me)\/[\w+/-]+(?:\?[^\s]*)?$/i.test(pair.cancelled_profile_url || '')) {
                    const profile = element('a', 'Профиль доверия в Telegram');
                    profile.href = pair.cancelled_profile_url;
                    profile.target = '_blank';
                    profile.rel = 'noopener noreferrer';
                    profile.addEventListener('click', event => {
                        const webApp = window.Telegram?.WebApp;
                        if (!webApp?.openTelegramLink) return;
                        try {
                            webApp.openTelegramLink(profile.href);
                            event.preventDefault();
                        } catch {
                            // Keep browser navigation available.
                        }
                    });
                    result.append(profile);
                }
            }
            if (mode === 'profile') {
                renderProfile(result);
                updateRoundLabel();
            } else if (mode === 'lobby') {
                renderLobby();
                updateRoundLabel();
            }
            else renderPair();
        }

        initMap();
        lobbyResult.append(element('p', 'Открываем игру…'));
        lobby.showModal();
        refresh();
        window.addEventListener?.('online', refresh);
        document.addEventListener?.('visibilitychange', refreshOnVisible);
        unsubscribe = subscribe?.(() => pendingRefresh ? pendingRefresh.promise.then(refresh) : refresh());
        fallback = window.setInterval(refresh, 5000);
        clock = window.setInterval(() => {
            updateClock();
            if (countdownEnd && now() >= countdownEnd && !mutationCount) {
                countdownEnd = 0;
                refresh();
            }
        }, 200);
        return () => {
            active = false;
            for (const cancel of cancelRequests) cancel();
            window.removeEventListener?.('online', refresh);
            document.removeEventListener?.('visibilitychange', refreshOnVisible);
            closePointPicker?.();
            if (trustArrows) {
                trustArrows.hidden = trustArrowsHidden;
                lobbyButton.remove();
            }
            if (filtersHost.parentElement) filtersHost.remove();
            body.replaceChildren();
            unsubscribe?.();
            resizeObserver?.disconnect();
            window.clearInterval(fallback);
            window.clearInterval(clock);
            window.clearTimeout(personClickTimer);
            const camera = map && {center: map.getCenter(), zoom: map.getZoom?.()};
            if (sharedMap && map) {
                map.off('click', onMapClick);
                mapNode.removeEventListener('keydown', onMapKey, true);
                map.removeLayer(layers);
            } else map?.remove();
            return camera;
        };
    }

    window.datingGame = {mount};
}());
