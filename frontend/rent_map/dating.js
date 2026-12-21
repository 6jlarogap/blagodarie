(function () {
    'use strict';

    const apiBase = '/api/group/evening/dating/';

    function element(tag, text, className) {
        const node = document.createElement(tag);
        if (text) node.textContent = text;
        if (className) node.className = className;
        return node;
    }

    function button(text, action, className) {
        const node = element('button', text, className);
        node.type = 'button';
        node.addEventListener('click', action);
        return node;
    }

    function inviteButton(action) {
        const node = button('', action, 'dating-invite-button');
        const icon = element('span', '', 'dating-qr-icon');
        icon.setAttribute('aria-hidden', 'true');
        node.append(icon, document.createTextNode('Пригласить'));
        return node;
    }

    function field(label, control) {
        const wrapper = element('label', '', 'dating-field');
        wrapper.append(element('span', label), control);
        return wrapper;
    }

    function input(type, value) {
        const node = element('input');
        node.type = type;
        node.value = value;
        return node;
    }

    function shareInvitation(url) {
        const share = 'https://t.me/share/url?url=' + encodeURIComponent(url);
        const telegram = window.Telegram?.WebApp;
        if (telegram?.openTelegramLink) telegram.openTelegramLink(share);
        else window.open(share, '_blank', 'noopener');
    }

    function attach({request, startParam, standalone = false, getMapCenter, subscribe, openProfilePointPicker, ownPointPopup, saveProfileDetails, sharedMap, hostOwnMarker, onVisibleParticipants, onCancelPoint, onClose, getParticipantPhotos}) {
        const panel = element('section', '', 'dating-panel');
        const dialog = element('dialog', '', 'dating-dialog');
        const body = element('div', '', 'dating-body');
        const status = element('p', '', 'dating-status');
        const dialogHeading = element('h2', 'Приглашение');
        const inviteBody = element('div', '', 'dating-invite-body');
        const inviteStatus = element('p', '', 'dating-status');
        const toolbar = element('div', '', 'dating-toolbar');
        const invitationToken = /^dating_[\w-]+$/.test(startParam || '') ? startParam : '';
        let invitePending = false;
        let inviteCreationBlocked = false;
        let inviteRevocationBlocked = false;
        let releaseGame;

        panel.hidden = true;
        panel.setAttribute('aria-label', 'Знакомства');
        status.setAttribute('role', 'status');
        inviteStatus.setAttribute('role', 'status');
        dialogHeading.id = 'dating-invite-heading';
        dialog.setAttribute('aria-labelledby', dialogHeading.id);
        panel.append(toolbar, status, body);
        dialog.append(dialogHeading, inviteBody, inviteStatus, button('Закрыть', () => dialog.close()));
        document.body.append(panel, dialog);
        if (standalone) document.body.classList.add('dating-standalone');

        function api(path, method = 'GET', data, params, signal) {
            const options = {method, signal};
            if (data !== undefined) options.json = data;
            if (params !== undefined) options.params = params;
            return request(apiBase + path, options);
        }

        function close(restoreTab = true) {
            if (panel.hidden) return;
            panel.hidden = true;
            const camera = releaseGame?.();
            releaseGame = undefined;
            onClose?.(camera, restoreTab !== false);
        }

        const filters = {category: 'all', minAge: '', maxAge: ''};

        function open() {
            panel.hidden = false;
            if (releaseGame) return;
            status.textContent = '';
            releaseGame = window.datingGame.mount({body, status, api, getMapCenter, subscribe, invitationToken, openProfilePointPicker, ownPointPopup, saveProfileDetails, sharedMap, hostOwnMarker, onVisibleParticipants, onCancelPoint, getParticipantPhotos,
                filters, onBack: close, invite: () => openInvitation()});
        }

        function openInviteOnly(openGame = open) {
            panel.hidden = false;
            body.replaceChildren(inviteButton(openInvitation), button('К знакомствам', openGame));
            openInvitation();
        }

        async function openInvitation() {
            if (!dialog.open) dialog.showModal();
            if (invitePending || inviteCreationBlocked) return;
            invitePending = true;
            window.clearMiniAppError(inviteStatus);
            inviteStatus.textContent = 'Загрузка приглашения…';
            try {
                const invite = await api('invite/', 'POST', {current_lobby: true});
                const qr = element('img', '', 'dating-qr');
                qr.src = invite.qr;
                qr.alt = 'QR-код ссылки приглашения';
                qr.width = 224;
                qr.height = 224;
                const url = input('url', invite.url);
                url.readOnly = true;
                const actions = element('div', '', 'dating-actions');
                actions.append(
                    button('Скопировать', async () => {
                        try {
                            await navigator.clipboard.writeText(invite.url);
                            inviteStatus.textContent = 'Ссылка скопирована.';
                        } catch {
                            url.select();
                            inviteStatus.textContent = 'Выделена ссылка для копирования.';
                        }
                    }),
                    button('Поделиться', () => shareInvitation(invite.url)),
                    button('Отозвать ссылку', async () => {
                        if (invitePending || inviteRevocationBlocked) return;
                        invitePending = true;
                        window.clearMiniAppError(inviteStatus);
                        try {
                            await api('invite/', 'DELETE', undefined, {current_lobby: 1});
                            inviteBody.replaceChildren(button('Создать приглашение', openInvitation));
                            inviteStatus.textContent = 'Ссылка отозвана.';
                        } catch (error) {
                            const status = Number(error && (error.httpStatus || error.status));
                            if (!(status >= 400 && status < 500)) inviteRevocationBlocked = true;
                            window.showMiniAppError(inviteStatus, {
                                title: status >= 400 && status < 500 ? 'Не удалось отозвать приглашение.' : 'Не удалось подтвердить отзыв приглашения.',
                                operation: 'Отзыв приглашения', error
                            });
                        } finally {
                            invitePending = false;
                        }
                    })
                );
                inviteBody.replaceChildren();
                inviteBody.append(qr, field('Ссылка приглашения', url), actions);
                inviteStatus.textContent = '';
            } catch (error) {
                const status = Number(error && (error.httpStatus || error.status));
                if (!(status >= 400 && status < 500)) inviteCreationBlocked = true;
                window.showMiniAppError(inviteStatus, {
                    title: status >= 400 && status < 500 ? 'Не удалось создать приглашение.' : 'Не удалось подтвердить создание приглашения.',
                    operation: 'Создание приглашения', error
                });
            } finally {
                invitePending = false;
            }
        }

        return {open, close, openInviteOnly};
    }

    window.datingMap = {attach};
}());
