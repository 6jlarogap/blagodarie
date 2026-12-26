const assert = require("node:assert/strict");
const { launch, settle } = require("./test_video_vote_notice.js");

const videoId = "abcdefghijk";

async function checkYouTube() {
    const recording = launch("recording", { videoId, position: 0, consent: false });
    recording.snapshot.counts = [{ second: 9, yes: 2, no: 1, unclear: 0 }];
    await settle();
    assert.equal(recording.get("panel").hidden, true);
    assert.equal(recording.get("recording-consent").open, true);
    assert.equal(recording.get("video-frame").children.length, 0);
    recording.get("recording-consent-cancel").click();
    assert.equal(recording.get("panel").hidden, true);
    recording.get("recording-consent-open").click();
    recording.get("recording-consent-confirm").click();
    await settle();
    assert.equal(recording.get("panel").hidden, false);
    assert.match(recording.get("chart-detail").textContent, /0:09/);
    assert.equal(recording.get("recording-consent").open, false);
    assert.equal(recording.get("start").hidden, true);
    assert.equal(recording.get("close").hidden, true);
    assert.equal(recording.get("video-link").href, `https://www.youtube.com/watch?v=${videoId}`);
    assert.equal(recording.get("clock").textContent, "—");
    assert.equal(recording.buttons.yes.disabled, true);
    recording.ready();
    assert.equal(recording.get("clock").textContent, "0:00");
    assert.equal(recording.get("history").max, "180");
    assert.equal(recording.writes.length, 0);
    recording.buttons.yes.click();
    await settle();
    assert.equal(recording.get("vote-notice").open, false);
    recording.state(3);
    assert.equal(recording.buttons.no.disabled, true);
    recording.seek(74.9);
    recording.buttons.no.click();
    assert.equal(recording.writes.length, 1);
    recording.state(2);
    assert.equal(recording.get("clock").textContent, "1:14");
    const slider = recording.get("history");
    assert.equal(slider.max, "180");
    slider.value = "120";
    slider.dispatchEvent(new Event("input"));
    assert.deepEqual(recording.seeks, [120]);
    assert.equal(recording.buttons.no.disabled, true);
    recording.seek(119);
    assert.equal(recording.buttons.no.disabled, true);
    recording.state(3);
    recording.seek(120);
    assert.equal(recording.buttons.no.disabled, true);
    recording.state(2);
    assert.equal(recording.buttons.no.disabled, false);
    recording.seek(74.9);
    recording.buttons.no.click();
    await settle();
    assert.deepEqual(recording.writes, [
        { choice: "yes", position_seconds: 0 },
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
    recording.get("recording-consent-toggle").click();
    await settle();
    assert.equal(recording.get("panel").hidden, true);
    assert.equal(recording.get("recording-consent").open, false);
    assert.equal(recording.get("video-frame").children.length, 0);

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
