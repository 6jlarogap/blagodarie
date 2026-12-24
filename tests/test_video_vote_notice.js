const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const template = path.join(__dirname, "../app/templates/video_vote");
const script = readFileSync(path.join(template, "code.js"), "utf8");
const html = readFileSync(path.join(template, "index.html"), "utf8");

class Element extends EventTarget {
    dataset = {};
    style = {};
    open = false;

    setAttribute() {}
    toggleAttribute() {}
    children = [];
    append(...children) { this.children.push(...children); }
    replaceChildren(...children) { this.children = children; }
    showModal() { this.open = true; }
    close() {
        this.open = false;
        queueMicrotask(() => this.dispatchEvent(new Event("close")));
    }
    click() { this.dispatchEvent(new Event("click")); }
}

function launch(initData, { videoId, live = false, position, preload = true } = {}) {
    const elements = new Map([...html.matchAll(/<[^<>]+\bid="([^"]+)"[^<>]*>/g)].map(([tag, id]) => [
        id, Object.assign(new Element(), { hidden: tag.includes(" hidden") }),
    ]));
    const get = (id) => elements.get(id);
    elements.set("event-id", { textContent: '"event-id"' });
    const buttons = Object.fromEntries([...html.matchAll(/data-choice="([^"]+)"/g)].map(([, choice]) => {
        const button = new Element();
        button.dataset.choice = choice;
        return [choice, button];
    }));
    get("choices").querySelectorAll = () => Object.values(buttons);

    const writes = [];
    const snapshot = {
        status: "live",
        starts_at: "2026-12-01T10:00:00Z",
        server_now: "2026-12-01T10:00:12Z",
        revision: 1,
        counts: [],
        marks: [],
        youtube_id: videoId,
        youtube_live: live,
    };
    const document = Object.assign(new EventTarget(), {
        head: new Element(),
        getElementById: get,
        createElement: () => new Element(),
        hidden: true,
    });
    let events;
    let tick;
    function Player(_iframe, options) {
        events = options.events;
        this.getCurrentTime = () => {
            if (position instanceof Error) throw position;
            return position;
        };
    }
    const window = {
        location: { origin: "https://example.test" },
        Telegram: { WebApp: { initData, ready() {}, expand() {} } },
        YT: preload ? { Player } : undefined,
    };
    vm.runInNewContext(script, {
        AbortSignal,
        URL,
        URLSearchParams,
        clearTimeout() {},
        WebSocket: EventTarget,
        document,
        fetch: async (route, options) => {
            if (route !== "snapshot/") {
                assert.equal(route, "votes/");
                assert.equal(options.method, "POST");
                assert.equal(options.headers["X-Telegram-Init-Data"], initData);
                writes.push(JSON.parse(options.body));
            }
            return { ok: true, json: async () => ({ ...snapshot }) };
        },
        performance,
        setInterval(callback) { tick = callback; },
        setTimeout() {},
        window,
    });
    return {
        get, buttons, writes, snapshot, document,
        ready() { events.onReady(); },
        fail(code) { events.onError({ data: code }); },
        seek(next) {
            position = next;
            document.hidden = false;
            tick();
            document.hidden = true;
        },
    };
}

const settle = () => new Promise(setImmediate);

async function checkNotice() {
    const { get, buttons, writes, snapshot, document } = launch("first-account");
    await settle();
    const dialog = get("vote-notice");
    const confirm = get("vote-notice-confirm");
    const history = get("history");
    history.value = "3";
    history.dispatchEvent(new Event("input"));

    buttons.yes.click();
    assert.equal(dialog.open, true);
    assert.match(get("vote-notice-choice").textContent, /«Да»/);
    assert.equal(history.value, "3");
    assert.deepEqual(writes, []);
    get("vote-notice-cancel").click();
    assert.equal(dialog.open, false);
    confirm.click();
    assert.deepEqual(writes, []);

    buttons.no.click();
    dialog.close(); // Native dismissal also closes the dialog without confirming.
    confirm.click();
    assert.deepEqual(writes, []);

    buttons.unclear.click();
    assert.equal(dialog.open, true);
    confirm.click();
    confirm.click();
    await settle();
    assert.deepEqual(writes, [{ choice: "unclear" }]);
    assert.equal(history.value, "3");

    buttons.yes.click();
    assert.equal(dialog.open, false);
    await settle();
    assert.deepEqual(writes, [{ choice: "unclear" }, { choice: "yes" }]);

    const fresh = launch("second-account");
    await settle();
    fresh.buttons.yes.click();
    assert.equal(fresh.get("vote-notice").open, true);
    assert.deepEqual(fresh.writes, []);

    fresh.snapshot.status = "closed";
    fresh.snapshot.revision++;
    fresh.document.hidden = false;
    fresh.document.dispatchEvent(new Event("visibilitychange"));
    await settle();
    fresh.get("vote-notice-confirm").click();
    assert.deepEqual(fresh.writes, []);
    assert.equal(fresh.get("vote-notice").open, false);
    assert.match(fresh.get("vote-status").textContent, /недоступно/);
}

if (require.main === module) {
    checkNotice().catch((error) => {
        console.error(error);
        process.exitCode = 1;
    });
}

module.exports = { launch, settle };
