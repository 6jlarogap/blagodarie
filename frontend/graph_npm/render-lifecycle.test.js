import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';

import { createPhotoTextureCache, nodePhotoUrl } from './node-visual.js';
import {
    nodeSize,
    PROFILE_NODE_SIZE,
} from './node-visual.js';
import { allTrustPathLinks } from './trust-path-button.js';
import { bindRenderLifecycle, capGraphFrameRate } from './render-lifecycle.js';

test('mobile photo cache shares in-flight and completed textures and retries failures', async () => {
    const texture = {};
    let requests = 0;
    const load = createPhotoTextureCache({
        async loadAsync() {
            if (++requests === 1) throw new Error('load failed');
            return texture;
        },
    });
    const first = load('photo.jpg');
    assert.equal(load('photo.jpg'), first);
    await assert.rejects(first, /load failed/);
    assert.equal(await load('photo.jpg'), texture);
    assert.equal(await load('photo.jpg'), texture);
    assert.equal(requests, 2);
});

test('mobile frame cap preserves the first frame and resumes a full draw after idle', context => {
    let now = 0;
    context.mock.method(performance, 'now', () => now);
    const composer = {
        frames: [],
        render(frame) { this.frames.push(frame); },
    };
    capGraphFrameRate(composer);
    for (now = 0; now < 1000; now++) composer.render(now);
    assert.equal(composer.frames[0], 0);
    assert.equal(composer.frames.length, 30);
    now = 2500;
    composer.render(now);
    assert.equal(composer.frames.at(-1), now);
});

test('only same-origin IP-host thumbnails carry the deployed media version', context => {
    const originalWindow = Object.getOwnPropertyDescriptor(globalThis, 'window');
    context.after(() => {
        if (originalWindow) Object.defineProperty(globalThis, 'window', originalWindow);
        else delete globalThis.window;
    });
    globalThis.window = { location: new URL('http://2.27.167.172/?dover=on') };
    const photo = '/thumb/person.jpg?size=128&v=old';
    assert.equal(nodePhotoUrl({ photo }), 'http://2.27.167.172/thumb/person.jpg?size=128&v=ip-media-20261113');
    assert.equal(nodePhotoUrl({ photo: '/media/person.jpg' }), '/media/person.jpg');
    const externalPhoto = 'https://d3.doverabot.ru/thumb/person.jpg';
    assert.equal(nodePhotoUrl({ photo: externalPhoto }), externalPhoto);
    globalThis.window.location = new URL('https://d3.doverabot.ru/?dover=on');
    assert.equal(nodePhotoUrl({ photo }), photo);
});

test('shared graph renderer always creates visible photo nodes', async () => {
    const thumbnail = 'https://api.example/thumbnail/128x128.jpg';
    assert.equal(nodePhotoUrl({ photo: thumbnail }), thumbnail);
    assert.equal(
        nodePhotoUrl({ photo: '', gender: 'f', is_dead: true }),
        'images/no-photo-gender-f-dead.jpg',
    );

    const source = await readFile(new URL('./main.js', import.meta.url), 'utf8');
    assert.match(source, /ForceGraph3D\(\{\s*controlType: trust_graph_route \? 'trackball' : 'orbit'\s*\}\)[\s\S]*?\.nodeThreeObject\(node => node_draw\(node\)\)/);
    assert.match(source, /const neutral_node_texture = \(\(\) => \{[\s\S]*new THREE\.CanvasTexture\(canvas\)/);
    assert.match(source, /context\.arc\(32, 32, 29, 0, Math\.PI \* 2\)/);
    assert.match(source, /sprite\.add\(label\);\s*node\.__labelObj = label;/);
    assert.match(source, /const load_node_photos = !trust_graph_route \|\| get_parm\('photos'\) !== 'off';/);
    assert.match(source, /if \(load_node_photos && !node\.__photoTexture && !node\.__photoFailed\) \{\s*const url = nodePhotoUrl\(node\);/);
    const showNodeDetail = source.match(/function show_node_detail[\s\S]*?\n    }/)[0];
    assert.doesNotMatch(showNodeDetail, /new SpriteText/);
    assert.match(showNodeDetail, /graph_node_label\(node, show \|\| graph_label_visible\(node\)\)/);
});

test('Schema renderer exposes a mobile reset-view control', async () => {
    const html = await readFile(new URL('./index.html', import.meta.url), 'utf8');
    const source = await readFile(new URL('./main.js', import.meta.url), 'utf8');
    const apiSource = await readFile(new URL('../common/js/funcs.js', import.meta.url), 'utf8');
    assert.match(html, /<button id="reset-view-button"[^>]*title="Показать всех"[^>]*aria-label="Показать всех"/);
    assert.match(html, /#reset-view-button\s*\{[\s\S]*position: fixed;[\s\S]*top: 12px;[\s\S]*right: 12px;/);
    assert.match(source, /querySelector\('#reset-view-button'\)[\s\S]*?reset_graph_view\(\)/);
    assert.match(source, /function reset_graph_view\(\)[\s\S]*?clear_trust_path_highlight\(\);[\s\S]*?Graph\.zoomToFit\(750, 20\)/);
    assert.match(html, /<button id="show-trust-path-button"[^>]*title="Подсветить все пути доверия"[^>]*aria-label="Подсветить все пути доверия"[^>]*aria-pressed="false"[^>]*hidden>/);
    assert.match(html, /id="show-trust-path-button"[^>]*>↝<\/button>/);
    assert.match(html, /id="graph-loading"[^>]*role="status"[^>]*aria-live="polite"/);
    assert.match(html, /#graph-loading\s*\{[\s\S]*background: rgba\(255, 255, 255, 0\.96\);[\s\S]*color: #000;[\s\S]*font: 700 16px\/1\.4 sans-serif;/);
    assert.match(html, /#show-trust-path-button\s*\{[\s\S]*top: 64px;[\s\S]*right: 12px;/);
    assert.match(source, /allTrustPathLinks\(\s*data\.nodes, data\.links, viewer_uuid, data\.root_node && data\.root_node\.uuid/);
    assert.match(source, /linkColor\(link => highlighted_trust_path_links\.has\(link\)/);
    assert.match(source, /linkWidth\(link => highlighted_trust_path_links\.has\(link\)/);
    assert.match(source, /linkWidth\(link => highlighted_trust_path_links\.has\(link\) \? 3 : 1\)/);
    assert.doesNotMatch(source, /trustPathUrl|window\.location\.assign\(path\)/);
    assert.match(source, /screen2GraphCoords\(\s*width \/ 2,[\s\S]*distance/);
    assert.match(source, /node\.x = node\.fx = anchor\.x/);
    assert.match(source, /function toggle_trust_path\(\)/);
    assert.match(source, /delete viewer_node\.fx/);
    assert.match(source, /trust_path_button\.setAttribute\('aria-pressed', 'true'\)/);
    assert.match(source, /trust_path_button\.setAttribute\('aria-pressed', 'false'\)/);
    assert.match(source, /trust_path_button\.hidden = !parm_user_trusts \|\| !viewer_loaded \|\| trust_path_links\.length === 0/);
    assert.match(source, /Graph\.controls\(\)\.addEventListener\('change', refresh_viewer_anchor\)/);
    assert.match(source, /linkCurvature\(link => viewer_anchor_active && is_viewer_link\(link\) \? 0 : 0\.25\)/);
    assert.match(source, /function fit_graph_viewport\(\)/);
    assert.match(source, /Graph\.width\(width\)\.height\(height\)/);
    assert.match(source, /window\.addEventListener\('orientationchange', fit_graph_viewport/);
    assert.match(source, /viewport\.offsetTop \+ viewport\.height/);
    assert.match(source, /function refresh_viewer_links\(\)/);
    assert.match(source, /link\.__lineObj/);
    assert.match(source, /link\.__arrowObj/);
    assert.match(source, /line\.scale\.z = distance/);
    assert.match(source, /arrow\.lookAt\(head\)/);
    const refreshAnchor = source.match(/refresh_viewer_anchor = \(\) => \{[\s\S]*?\n        };/)[0];
    assert.match(refreshAnchor, /requestAnimationFrame/);
    assert.match(refreshAnchor, /viewer_anchor_refresh_frame/);
    assert.match(refreshAnchor, /refresh_viewer_links\(\)/);
    assert.doesNotMatch(refreshAnchor, /Graph\.refresh/);
    assert.match(refreshAnchor, /anchor_viewer_node\(viewer_node\.__threeObj, viewer_node\)/);
    assert.doesNotMatch(refreshAnchor, /d3ReheatSimulation/);
    assert.match(source, /function refresh_viewer_links\(\)/);
    assert.match(source, /render_lifecycle\.resume\(\)/);
    assert.match(source, /Graph\.onEngineTick\(\(\) => \{[\s\S]*hide_graph_loading\(\)/);
    assert.match(source, /onProgress: update_graph_loading/);
    assert.match(source, /function refresh_node_photo\(node, material, texture\)/);
    assert.match(source, /load_mobile_photo\(url\)\.then\(show_photo, keep_fallback\)/);
    assert.match(source, /new THREE\.TextureLoader\(\)\.load\(url, show_photo, undefined, keep_fallback\)/);
    assert.match(source, /new THREE\.SpriteMaterial\(\{[\s\S]*map: photo_texture/);
    assert.match(apiSource, /content-length/);
    assert.match(apiSource, /response\.body[\s\S]*getReader\(\)/);
    assert.match(apiSource, /onProgress/);
});

test('Schema highlights all loaded directed trust paths', () => {
    const nodes = ['viewer', 'left', 'right', 'root', 'outside'].map((uuid, id) => ({id, uuid}));
    const direct = {source: 0, target: 3, attitude: 't'};
    assert.deepEqual(allTrustPathLinks(nodes, [direct], 'viewer', 'root'), [direct]);

    const links = [
        {source: 0, target: 1, attitude: 't'},
        {source: 0, target: 2, attitude: 'a'},
        {source: 1, target: 3, attitude: 'a'},
        {source: 2, target: 3, attitude: 't'},
        {source: 1, target: 0, attitude: 't'}, // cycle
        {source: 4, target: 3, attitude: 't'}, // wrong direction
        {source: 0, target: 3, attitude: 'mt'},
    ];
    assert.deepEqual(allTrustPathLinks(nodes, links, 'viewer', 'root'), links.slice(0, 4));
    assert.deepEqual(allTrustPathLinks(nodes, links, 'root', 'viewer'), []);
    assert.deepEqual(allTrustPathLinks(nodes, links, 'viewer', 'outside'), []);
    assert.deepEqual(allTrustPathLinks(nodes, links, 'viewer', 'viewer'), []);
});

test('Schema keeps longer alternatives and excludes cycles that cannot reach root', () => {
    const nodes = ['viewer', 'branch', 'root'].map((uuid, id) => ({id, uuid}));
    const links = [
        {source: 0, target: 2, attitude: 't'},
        {source: 0, target: 1, attitude: 'a'},
        {source: 1, target: 2, attitude: 't'},
        {source: 1, target: 0, attitude: 't'},
    ];
    assert.deepEqual(allTrustPathLinks(nodes, links, 'viewer', 'root'), links.slice(0, 3));

    const cycleLinks = [
        {source: 0, target: 1, attitude: 't'},
        {source: 1, target: 0, attitude: 't'},
        {source: 1, target: 2, attitude: 'a'},
    ];
    assert.deepEqual(allTrustPathLinks(nodes, cycleLinks, 'viewer', 'root'), [cycleLinks[0], cycleLinks[2]]);
});

test('root profile remains the larger Schema node', () => {
    const own = {id: 7, uuid: 'own'};
    const root = {id: 9, uuid: 'root'};
    assert.equal(nodeSize(root, root), PROFILE_NODE_SIZE);
    assert.equal(nodeSize(own, root), 25);
});

test('Род renderer uses explicit wider link spacing', async () => {
    const source = await readFile(new URL('./main.js', import.meta.url), 'utf8');
    assert.match(
        source,
        /const ROD_LINK_DISTANCE = 195;\s*Graph\.d3Force\('link'\)\.distance\(parm_user_genesis_tree \? ROD_LINK_DISTANCE : 195\)/,
    );
});

test('rendering pauses when idle or hidden and resumes on interaction', async () => {
    const target = new EventTarget();
    target.hidden = false;
    const calls = { pause: 0, resume: 0 };
    const lifecycle = bindRenderLifecycle({
        pauseAnimation: () => calls.pause++,
        resumeAnimation: () => calls.resume++,
    }, target, 10);

    lifecycle.resume();
    lifecycle.keepAlive();
    await new Promise(resolve => setTimeout(resolve, 20));
    assert.deepEqual(calls, { pause: 0, resume: 1 });

    lifecycle.idle();
    await new Promise(resolve => setTimeout(resolve, 20));
    assert.deepEqual(calls, { pause: 1, resume: 1 });

    target.hidden = true;
    target.dispatchEvent(new Event('visibilitychange'));
    target.dispatchEvent(new Event('pointerdown'));
    assert.deepEqual(calls, { pause: 2, resume: 1 });

    target.hidden = false;
    target.dispatchEvent(new Event('visibilitychange'));
    await new Promise(resolve => setTimeout(resolve, 20));
    assert.deepEqual(calls, { pause: 3, resume: 2 });
});
