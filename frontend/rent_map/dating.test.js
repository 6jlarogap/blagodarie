const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, 'dating.js'), 'utf8');

function node(tag, content = '') {
    return {
        tag,
        children: [],
        textContent: content,
        open: false,
        classList: { add() {} },
        append(...children) { this.children.push(...children); },
        add(option) {
            if (!this.children.length) this.value = option.value;
            this.children.push(option);
        },
        replaceChildren(...children) { this.children = children; },
        setAttribute() {},
        reportValidity() { return true; },
        addEventListener(event, listener) { this[event] = listener; },
        showModal() { this.open = true; },
        close() { this.open = false; }
    };
}

function find(root, predicate) {
    if (predicate(root)) return root;
    for (const child of root.children) {
        const found = find(child, predicate);
        if (found) return found;
    }
}

function mount(request, startParam, onClose) {
    const body = node('body');
    const copied = [];
    const shared = [];
    const mounted = [];
    let releases = 0;
    const window = {
        clearMiniAppError() {},
        showMiniAppError() {},
        datingGame: { mount(options) { mounted.push(options); return () => { releases += 1; }; } },
        Telegram: { WebApp: { openTelegramLink: link => shared.push(link) } }
    };
    vm.runInNewContext(source, {
        window, navigator: { clipboard: { writeText: async value => copied.push(value) } },
        document: { body, createElement: node, createTextNode: value => node('#text', value) },
        Option: function (label, value) { Object.assign(this, node('option', label), { value: String(value) }); }
    });
    const dating = window.datingMap.attach({ request, startParam, standalone: true, onClose });
    return { dating, body, copied, shared, mounted, releases: () => releases };
}

test('invite opens immediately with the same QR, copy, share and revocation URL', async () => {
    const requests = [];
    const invite = { qr: 'data:image/png;base64,abc', url: 'https://t.me/DoveraBot?start=dating_example' };
    let respond;
    const pending = new Promise(resolve => { respond = resolve; });
    const { dating, body, copied, shared } = mount((url, options) => {
        requests.push([url, options.method, JSON.stringify(options.json || options.params)]);
        if (options.method === 'POST') return pending;
    }, 'invite');
    dating.openInviteOnly();
    const dialog = find(body, item => item.tag === 'dialog');
    assert.equal(dialog.open, true);
    assert.equal(find(dialog, item => item.tag === 'img'), undefined);
    respond(invite);
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(find(dialog, item => item.tag === 'img').src, invite.qr);
    assert.equal(find(dialog, item => item.tag === 'input').value, invite.url);
    await find(dialog, item => item.textContent === 'Скопировать').click();
    find(dialog, item => item.textContent === 'Поделиться').click();
    assert.deepEqual(copied, [invite.url]);
    assert.deepEqual(shared, ['https://t.me/share/url?url=' + encodeURIComponent(invite.url)]);
    await find(dialog, item => item.textContent === 'Отозвать ссылку').click();
    assert.equal(find(dialog, item => item.tag === 'img'), undefined);
    assert.deepEqual(requests, [
        ['/api/group/evening/dating/invite/', 'POST', '{"current_lobby":true}'],
        ['/api/group/evening/dating/invite/', 'DELETE', '{"current_lobby":1}']
    ]);
});

test('opening a personal invitation gives the same token to the game', () => {
    const { dating, mounted, releases } = mount(() => {}, 'dating_example');
    dating.open();
    dating.open();
    assert.equal(mounted.length, 1);
    assert.equal(mounted[0].invitationToken, 'dating_example');
    dating.close();
    assert.equal(releases(), 1);
});

test('closing the panel distinguishes going back from choosing another map tab', () => {
    const restored = [];
    const { dating, body, releases } = mount(() => {}, '', (_camera, restoreTab) => restored.push(restoreTab));
    const panel = body.children.find(child => child.className === 'dating-panel');
    dating.open();
    assert.equal(panel.hidden, false);
    dating.close();
    dating.open();
    dating.close(false);
    assert.equal(panel.hidden, true);
    assert.deepEqual(restored, [true, false]);
    assert.equal(releases(), 2);
});

test('opening an invitation from the game offers no date control', async () => {
    const { dating, body, mounted } = mount(async () => ({ date: '2026-12-15', qr: 'qr', url: 'invite' }));
    dating.open();
    await mounted[0].invite();
    assert.equal(find(body, item => item.type === 'date'), undefined);
    assert.equal(find(body, item => item.type === 'url').value, 'invite');
});
