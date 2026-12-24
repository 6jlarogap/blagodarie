const assert = require("node:assert/strict");
const { launch, settle } = require("./test_video_vote_notice.js");

const videoId = "abcdefghijk";

async function checkYouTube() {
    const recording = launch("recording", { videoId, position: 13.8 });
    await settle();
    assert.equal(recording.get("video-link").href, `https://www.youtube.com/watch?v=${videoId}`);
    assert.equal(recording.get("clock").textContent, "—");
    assert.equal(recording.buttons.yes.disabled, true);
    recording.ready();
    assert.equal(recording.get("clock").textContent, "0:13");
    recording.buttons.yes.click();
    assert.match(recording.get("vote-notice-choice").textContent, /0:13/);
    recording.seek(74.9);
    assert.equal(recording.get("clock").textContent, "1:14");
    recording.get("vote-notice-confirm").click();
    await settle();
    recording.buttons.no.click();
    await settle();
    assert.deepEqual(recording.writes, [
        { choice: "yes", position_seconds: 13 },
        { choice: "no", position_seconds: 74 },
    ]);

    recording.seek(undefined);
    assert.equal(recording.buttons.yes.disabled, true);
    recording.seek(new Error("Detached player"));
    assert.equal(recording.get("video-warning").hidden, false);
    assert.equal(recording.get("video-link").href, `https://www.youtube.com/watch?v=${videoId}`);
    recording.fail(150);
    assert.equal(recording.get("video-frame").children.length, 0);
    recording.buttons.yes.click();
    assert.equal(recording.writes.length, 2);

    const live = launch("live", { videoId, live: true, position: 97 });
    await settle();
    live.ready();
    assert.equal(live.get("clock").textContent, "0:12");
    live.buttons.yes.click();
    live.get("vote-notice-confirm").click();
    await settle();
    live.fail(153);
    assert.equal(live.get("video-warning").hidden, false);
    assert.equal(live.buttons.no.disabled, false);
    live.buttons.no.click();
    await settle();
    assert.deepEqual(live.writes, [{ choice: "yes", position_seconds: 97 }, { choice: "no" }]);

    const noPlayer = launch("missing", { videoId, preload: false });
    await settle();
    noPlayer.document.head.children[0].dispatchEvent(new Event("error"));
    assert.equal(noPlayer.get("video-warning").hidden, false);
    assert.equal(noPlayer.buttons.yes.disabled, true);
}

checkYouTube().catch((error) => {
    console.error(error);
    process.exitCode = 1;
});
