import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import * as THREE from 'three';
import { DragControls } from 'three/examples/jsm/controls/DragControls.js';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { TrackballControls } from 'three/examples/jsm/controls/TrackballControls.js';
import { clearServiceGraph } from './service-participants.js';
import { mergeGraphLinks, mergeGraphNodes } from './progressive-graph.js';
import { createNetworkNodes, networkLinkColor, networkNodeRadius } from './network-visual.js';

globalThis.window = {};
const { default: ForceGraph3D } = await import('3d-force-graph');
const graph = ForceGraph3D({ controlType: 'orbit' });
assert.equal(typeof graph.enableNodeDrag, 'function');
const source = await readFile(new URL('./main.js', import.meta.url), 'utf8');
const html = await readFile(new URL('./index.html', import.meta.url), 'utf8');
assert.match(html, /id="reset-view-button"[^>]*title="Показать всех"[^>]*aria-label="Показать всех"/);
assert.match(html, /id="graph-search-input"[^>]*aria-label="Поиск среди загруженных"[^>]*aria-controls="graph-search-results"/);
assert.match(html, /id="graph-search-toggle"[^>]*aria-label="Открыть поиск"[^>]*aria-expanded="false"[^>]*aria-controls="graph-search-body"/);
assert.match(html, /id="graph-search-body" hidden[\s\S]*id="graph-search-input"[\s\S]*id="graph-search-results"/);
assert.match(html, /#graph-search\s*\{[^}]*left:\s*12px/);
assert.match(html, /#graph-search\s*\{[^}]*width:\s*fit-content/);
assert.match(html, /#graph-search-body\s*\{[^}]*width:\s*min\(260px/);
assert.match(source, /graph_search_body\.addEventListener\('keydown'/);
assert.match(source, /Graph = ForceGraph3D\(\{\s*controlType: trackball_controls \? 'trackball' : 'orbit'\s*\}\)/);
const trackballExpression = source.match(/const trackball_controls = ([^;]+);/)[1];
const useTrackball = new Function('network_view', 'trust_graph_route', `return ${trackballExpression};`);
assert.equal(useTrackball(true, false), true);
assert.equal(useTrackball(false, true), true);
assert.equal(useTrackball(false, false), false);
assert.doesNotMatch(html, /id="graph-layout-select"/);
assert.doesNotMatch(source, /get_parm\('layout'\)/);
assert.match(html, /<label><input id="graph-bright-arrows" type="checkbox"> Яркие стрелки<\/label>/);
assert.match(html, /id="graph-display-options" hidden/);
assert.match(html, /id="graph-layout-progress" aria-labelledby="graph-loading-text" hidden/);
assert.match(source, /await calculateNetworkLayout\([\s\S]*?apply_network_layout\(\);\s*mount_graph\(\);\s*set_graph_data\(data, true\);/);
assert.match(source, /Graph\.cooldownTicks\(network_view \|\| reduced_motion \? 0 : 60\)/);
assert.match(source, /if \(trackball_controls\) controls\.staticMoving = true;/);
assert.match(source, /\.onEngineStop\(\(\) => \{\s*if \(network_view\) sync_drag_objects\(\);\s*render_lifecycle\.idle\(\);/);
const trustRouteExpression = source.match(/trust_graph_route = (parm_dover[^;]+);/)[1];
const trustRoute = new Function('parm_dover', 'parm_rod', 'parm_withalone', 'parm_f', 'parm_q', `return ${trustRouteExpression};`);
assert.equal(trustRoute('on', '', '', NaN, NaN), true);
assert.equal(trustRoute('', '', '', NaN, NaN), false);
assert.equal(trustRoute('on', 'on', '', NaN, NaN), false);
assert.equal(trustRoute('on', '', 'on', NaN, NaN), false);
assert.equal(trustRoute('on', '', '', 1, NaN), false);
assert.equal(trustRoute('on', '', '', NaN, 1), false);
const viewerExpression = source.match(/const presentation_viewer = ([\s\S]*?) : null;/)[1];
const presentationViewer = new Function('trust_graph_route', 'embedded_group', 'service_mode', 'auth_data', `return ${viewerExpression} : null`);
assert.equal(presentationViewer(false, false, true, { user_id: 99 }), null, 'offer rosters never add a nonparticipant viewer');
assert.equal(presentationViewer(false, true, false, { user_id: 99 }), null, 'embedded groups use only the parent dataset');
assert.equal(presentationViewer(true, false, false, { user_id: 99 }), null, 'full trust graph uses only the response nodes');
assert.match(source, /else if \(embedded_group \|\| service_mode\) \{\s*set_graph_data\(data, true\);\s*\} else \{[\s\S]*?await append_graph_links\(snapshot_links\)/);
const compile = (text, env) => new Function('env', `with (env) { return (${text}); }`)(env);
const drawStart = source.indexOf('    function node_draw(node)');
const drawEnd = source.indexOf('\n    const presentation_viewer', drawStart);
assert(drawStart >= 0 && drawEnd > drawStart);
const labelSource = source.slice(source.indexOf('    function graph_node_label('), source.indexOf('    function refresh_node_photo('));
let labelsCreated = 0;
class LabelSprite extends THREE.Sprite {
    constructor(text, textHeight, color) {
        super(new THREE.SpriteMaterial({ color }));
        this.text = text;
        this.textHeight = textHeight;
        labelsCreated++;
    }
}
const drawEnvironment = {
    THREE,
    SpriteText: LabelSprite,
    neutral_node_texture: null,
    network_nodes: null,
    data: null,
    nodeSize: () => 10,
    node_text_color: () => '#000000',
    node_label_height: 0.2,
    graph_label_visible: () => true,
};
drawEnvironment.graph_node_label = compile(labelSource.trim(), drawEnvironment);
const drawNode = compile(source.slice(drawStart, drawEnd).trim(), drawEnvironment);
const depthNode = { first_name: 'Depth test', __photoTexture: new THREE.Texture() };
const depthSprite = drawNode(depthNode);
assert.equal(depthSprite.material.depthTest, true, 'portraits must respect nearer geometry');
assert.equal(depthSprite.material.depthWrite, true, 'near portraits must occlude far labels');
assert.equal(depthNode.__labelObj.material.depthTest, true, 'far labels must respect portrait depth');
assert.equal(depthNode.__labelObj.parent, depthSprite);
assert(depthNode.__labelObj.renderOrder > depthSprite.renderOrder);
assert.equal(labelsCreated, 1);
drawEnvironment.graph_label_visible = () => false;
const overviewSprite = drawNode(depthNode);
assert.equal(overviewSprite.children.length, 0);
assert.equal(depthNode.__labelObj, null);
assert.equal(labelsCreated, 1, 'mobile overview skips label allocation even on redraw');
const functionText = (name, next) => source.slice(source.indexOf(`    function ${name}()`), source.indexOf(`    function ${next}()`, source.indexOf(`    function ${name}()`))).trim();
const extract = (startMarker, endMarker) => source.slice(source.indexOf(startMarker), source.indexOf(endMarker, source.indexOf(startMarker))).trim();
{
    const theme = new EventTarget();
    const arrows = new EventTarget();
    const setup = extract("                const theme_select =", "                document.querySelector('#graph-display-options')");
    const body = { classList: { toggle() {} } };
    const document = { body, querySelector: id => id === '#graph-theme-select' ? theme : arrows };
    const testGraph = ForceGraph3D({ controlType: 'orbit' });
    compile(`() => { ${setup} }`, {
        document, Graph: testGraph, networkLinkColor, network_nodes: { setDark() {} },
        render_lifecycle: { resume() {} }, data: {}, apply_network_layout() {}, mount_graph() {}, set_graph_data() {},
    })();
    assert.equal(theme.value, 'light');
    assert.equal(arrows.checked, false);
    for (const [value, bright] of [['dark', true], ['light', false], ['dark', false], ['light', true]]) {
        theme.value = value;
        theme.dispatchEvent(new Event('change'));
        assert.equal(arrows.checked, bright);
        assert.equal(testGraph.linkOpacity(), bright ? 1 : 0.8);
        const colors = [{}, { is_child: true }];
        assert.deepEqual(colors.map(testGraph.linkColor()), colors.map(link => networkLinkColor(link, value === 'dark', bright)));
        assert.deepEqual(colors.map(testGraph.linkDirectionalArrowColor()), colors.map(testGraph.linkColor()));
        for (const link of colors) {
            assert.notEqual(networkLinkColor(link, value === 'dark', true), networkLinkColor(link, value === 'dark', false));
        }
        arrows.checked = !bright;
        arrows.dispatchEvent(new Event('change'));
        assert.equal(testGraph.linkOpacity(), bright ? 0.8 : 1);
    }
}
const findLoadedNodes = new Function(`return (${extract('    function find_loaded_nodes(', '    function set_graph_search_highlight(')})`)();
const setSearchHighlight = compile(extract('    function set_graph_search_highlight(', '    function clear_graph_search('), {
    mobile_trust_graph: false,
    network_nodes: null,
});
{
    const routeSource = extract('    let parm_tg_group_chat_id', '    const viewer_uuid');
    const networkExpression = source.match(/const network_view = ([^;]+);/)[1];
    const route = new Function('get_parm', 'service_mode', 'service_offer_sid', 'get_api_url', 'paginate_users_count',
        `${routeSource}\nreturn { network: ${networkExpression}, request: api_get_parms };`);
    const resolve = query => route(name => new URLSearchParams(query).get(name), false, '', () => '', 20);
    for (const flags of ['dover', 'rod', 'withalone', 'dover&rod', 'dover&withalone', 'rod&withalone', 'dover&rod&withalone']) {
        const enabled = flags.split('&');
        const result = resolve('photos=off&' + enabled.map(flag => flag + '=on').join('&'));
        assert.equal(result.network, true, flags);
        const request = new URL(result.request, 'https://test.invalid');
        assert.equal(request.pathname, '/api/profile_genesis/all');
        for (const flag of ['dover', 'rod', 'withalone']) {
            assert.equal(request.searchParams.get(flag), enabled.includes(flag) ? 'on' : '', flags);
        }
    }
    assert.equal(resolve('photos=off&f=0&q=20').network, true);
    assert.equal(resolve('dover=on&rod=on&withalone=on').network, false);
    const profile = resolve('user_trusts=person&dover=on&photos=off');
    assert.equal(profile.network, false);
    assert.match(profile.request, /^\/api\/profile_graph\?/);
}
{
    const isolated = { id: 1 };
    const trust = { id: 2 };
    const kinship = { id: 3 };
    const both = { id: 4 };
    const dual = { id: 5 };
    const network = createNetworkNodes(THREE);
    const trustLink = { source: trust.id, target: both, attitude: 0, is_child: false, thanks_count: 0 };
    const kinshipLink = { source: both, target: kinship.id, is_child: true, attitude: null, thanks_count: 0 };
    const dualLink = { source: dual.id, target: both.id, is_child: true, attitude: 0, thanks_count: 0 };
    const nodes = [isolated, trust, kinship, both, dual];
    const draw = compile(source.slice(drawStart, drawEnd).trim(), { network_nodes: network });
    const objects = nodes.map(draw);
    for (const links of [[trustLink, kinshipLink], [kinshipLink, trustLink]]) {
        network.update({ nodes, links });
        assert.equal(objects[3].material, objects[1].material);
    }
    network.update({ nodes, links: [trustLink, kinshipLink, dualLink] });
    assert.deepEqual(objects.map(object => object.material.uniforms.fill.value.getHexString()),
        ['168ad8', '087f5b', '7134a6', '087f5b', '087f5b']);
    network.setDark(true);
    assert.deepEqual(objects.map(object => object.material.uniforms.fill.value.getHexString()),
        ['7addff', '43d9a3', 'bf92f3', '43d9a3', '43d9a3']);
    assert.equal(networkLinkColor(kinshipLink, true), '#bf92f3');
    network.setDark(false);
    assert.equal(objects[4].material, objects[1].material);
    for (const object of objects) {
        assert.equal(object.geometry, objects[0].geometry);
        assert.equal(object.geometry.parameters.radius, networkNodeRadius);
        assert.equal(object.children.length, 0, 'network nodes have no label or portrait children');
        assert.equal(object.material.map, undefined);
    }
    assert.equal(networkLinkColor(trustLink), '#087f5b');
    assert.equal(networkLinkColor(kinshipLink), '#7134a6');
    assert.equal(networkLinkColor(dualLink), '#087f5b');
    assert.match(source, /\.linkColor\(link => network_view \? networkLinkColor\(link\)/);
    assert.match(source, /\.linkDirectionalArrowColor\(link => network_view \? networkLinkColor\(link\)/);
    assert.match(source, /\.nodeLabel\(network_view \? \(\) => '' : 'first_name'\)/);
    const highlight = compile(extract('    function set_graph_search_highlight(', '    function clear_graph_search('), {
        network_nodes: network,
    });
    const detail = compile(extract('    function show_node_detail(', '    function select_node('), { network_view: true });
    isolated.__threeObj = objects[0];
    const initialMaterial = objects[0].material;
    highlight(isolated, true);
    detail(isolated);
    assert.notEqual(objects[0].material, initialMaterial);
    assert.equal(objects[0].children.length, 0);
    highlight(isolated, false);
    assert.equal(objects[0].material, initialMaterial);
    network.update({ nodes, links: [] });
    assert(objects.every(object => object.material === initialMaterial));
    network.dispose();
}
{
    const labelNode = { first_name: 'Zoom', __threeObj: new THREE.Sprite() };
    const labelCamera = new THREE.PerspectiveCamera(50);
    const labels = {
        ...drawEnvironment, network_view: false, mobile_trust_graph: true, mobile_labels_visible: false,
        DEFAULT_NODE_SIZE: 25, hovered_node: null, node_current: null,
        Graph: {
            camera: () => labelCamera,
            controls: () => ({ target: new THREE.Vector3() }),
            height: () => 600,
            graphData: () => ({ nodes: [labelNode] }),
        },
    };
    labels.graph_label_visible = compile(extract('    function graph_label_visible(', '    function graph_node_label('), labels);
    const refreshMobileLabels = compile(functionText('refresh_mobile_labels', 'fit_graph_viewport'), labels);
    labelCamera.position.z = 200;
    refreshMobileLabels();
    const zoomLabel = labelNode.__labelObj;
    assert.equal(zoomLabel.visible, true);
    labelCamera.position.z = 1000;
    refreshMobileLabels();
    assert.equal(zoomLabel.visible, false);
    labelCamera.position.z = 200;
    refreshMobileLabels();
    assert.equal(labelNode.__labelObj, zoomLabel, 'zooming back in reuses the label');
    labelCamera.position.z = 1000;
    refreshMobileLabels();

    const searchNode = { first_name: 'Search', __threeObj: new THREE.Sprite() };
    const highlight = compile(extract('    function set_graph_search_highlight(', '    function clear_graph_search('), labels);
    highlight(searchNode, true);
    assert.equal(searchNode.__labelObj.visible, true);
    highlight(searchNode, false);
    assert.equal(searchNode.__labelObj.visible, false);
    const detailNode = { first_name: 'Detail', __threeObj: new THREE.Sprite() };
    const showDetail = compile(extract('    function show_node_detail(', '    function select_node('), labels);
    showDetail(detailNode, true);
    assert.equal(detailNode.__labelObj.visible, true);
}
const compileClearSearch = env => compile(extract('    function clear_graph_search()', '    function set_graph_search_open('), env);
const compileSearchOpen = env => compile(extract('    function set_graph_search_open(', '    function select_graph_search_result('), env);
const compileSelectSearch = env => compile(extract('    function select_graph_search_result(', '    function render_graph_search_results('), env);
const compileRenderSearch = env => compile(extract('    function render_graph_search_results()', '    function is_double_clicked()'), env);
const syncStart = source.indexOf('    function syncGraphDragObjects(');
const syncEnd = source.indexOf('    function bindGraphPointerGate(', syncStart);
const syncGraphDragObjects = new Function(`return (${source.slice(syncStart, syncEnd).trim()})`)();
const start = syncEnd;
const end = source.indexOf('\n    let pointer_gate', start);
assert(start >= 0 && end > start);
const bindGraphPointerGate = new Function(`return (${source.slice(start, end).trim()})`)();


const names = [
    { id: 1, first_name: 'Ada Lovelace' },
    { id: 2, name: 'ADA LOVELACE' },
    { id: 3, first_name: 'Ada Lovelace' },
    { id: 4, username: 'a+b.c' },
    { id: 5, aliases: ['Countess of Byron', 'Augusta'] },
    ...Array.from({ length: 12 }, (_, i) => ({ id: i + 10, first_name: `Ada ${i}` })),
    { id: 99 },
];
assert.deepEqual(findLoadedNodes(names, 'ada'), names.filter(node => [node.first_name, node.name].some(value => value?.toLowerCase().includes('ada'))).slice(0, 10), 'case-insensitive substring keeps duplicate names by ID and caps results');
assert.deepEqual(findLoadedNodes(names, 'a+b.'), [names[3]], 'punctuation is literal');
assert.deepEqual(findLoadedNodes(names, 'COUNTESS'), [names[4]], 'aliases are searchable');
assert.deepEqual(findLoadedNodes(names, ' '), [], 'blank query has no results');

class UiElement {
    value = ''; hidden = false; textContent = ''; children = []; attributes = {}; handlers = {};
    replaceChildren(...children) { this.children = children; }
    append(child) { this.children.push(child); }
    setAttribute(name, value) { this.attributes[name] = value; }
    addEventListener(name, fn) { this.handlers[name] = fn; }
    focus() { this.focused = true; }
}

const createGraphHistory = new Function(`return (${extract('    function create_graph_history(', '    const graph_history =')})`)();
class FakeStorage {
    values = new Map(); blocked = false;
    getItem(key) { if (this.blocked) throw new Error('storage blocked'); return this.values.get(key) || null; }
    setItem(key, value) { if (this.blocked) throw new Error('storage blocked'); this.values.set(key, value); }
    removeItem(key) { if (this.blocked) throw new Error('storage blocked'); this.values.delete(key); }
}
class FakeBrowser {
    entries; index = 0; backCalls = 0; sessionStorage;
    constructor(href, storage = new FakeStorage()) {
        this.entries = [{ href: new URL(href).href, state: null }];
        this.sessionStorage = storage;
        const browser = this;
        this.location = {
            get href() { return browser.entries[browser.index].href; },
            set href(value) {
                browser.entries.splice(browser.index + 1);
                browser.entries.push({ href: new URL(value, this.href).href, state: null });
                browser.index++;
            },
            get origin() { return new URL(this.href).origin; },
            get pathname() { return new URL(this.href).pathname; },
        };
        this.history = {
            get length() { return browser.entries.length; },
            get state() { return browser.entries[browser.index].state; },
            replaceState(state, _title, href) {
                browser.entries[browser.index].state = state;
                if (href) browser.entries[browser.index].href = new URL(href, browser.location.href).href;
            },
            back() { browser.backCalls++; browser.index = Math.max(0, browser.index - 1); },
        };
    }
}
const startUrl = 'https://app.test/graph/?offer_uuid=offer-1&mini_app=1&tg_poll_id=poll&user_genesis_path=a%2Cb&authdata_token=secret';
const historyBrowser = new FakeBrowser(startUrl);
const pageAButton = new UiElement();
const pageA = createGraphHistory(historyBrowser, pageAButton, false);
assert.equal(pageAButton.hidden, true, 'direct entry has no Back');
assert.equal(JSON.stringify(historyBrowser.history.state).includes('secret'), false, 'auth token is absent from history metadata');
assert.equal(pageA.navigate('user_trusts', 'B+Name'), true);
let target = new URL(historyBrowser.location.href);
assert.equal(target.searchParams.get('user_trusts'), 'B+Name');
assert.equal(target.searchParams.get('offer_uuid'), 'offer-1');
assert.equal(target.searchParams.get('mini_app'), '1');
for (const key of ['tg_poll_id', 'user_genesis_path', 'authdata_token']) assert.equal(target.searchParams.has(key), false);
// Simulate token cleanup by funcs.js before destination bootstrap; replaceState retains pending URL identity.
target.searchParams.set('authdata_token', 'one-time');
historyBrowser.history.replaceState(historyBrowser.history.state, '', target.href);
const pageBButton = new UiElement();
const pageB = createGraphHistory(historyBrowser, pageBButton, false);
assert.equal(pageBButton.hidden, false, 'exact pending internal navigation enables Back');
assert.equal(historyBrowser.history.state.__blagodarieGraphHistory.depth, 1);
assert.equal(historyBrowser.sessionStorage.getItem('blagodarie.graph-history.pending.v1'), null, 'landing consumes one pending handoff');
const cleaned = new URL(historyBrowser.location.href); cleaned.searchParams.delete('authdata_token');
historyBrowser.history.replaceState(historyBrowser.history.state, '', cleaned.href);
assert.equal(new URL(historyBrowser.location.href).searchParams.has('authdata_token'), false, 'auth token cleanup preserves graph entry metadata');
const reloadBButton = new UiElement(); createGraphHistory(historyBrowser, reloadBButton, false);
assert.equal(reloadBButton.hidden, false, 'reload preserves per-entry Back metadata');
pageB.navigate('user_genesis_tree', 'C/Name+Two');
target = new URL(historyBrowser.location.href);
assert.equal(target.searchParams.get('user_genesis_tree'), 'C/Name+Two');
assert.equal(target.searchParams.get('up'), 'on'); assert.equal(target.searchParams.get('down'), 'on');
assert.equal(target.searchParams.get('depth'), '2');
assert.equal(target.searchParams.has('user_trusts'), false);
const pageCButton = new UiElement();
createGraphHistory(historyBrowser, pageCButton, false);
assert.equal(pageCButton.hidden, false);
pageCButton.handlers.click();
assert.equal(historyBrowser.backCalls, 1);
assert.equal(new URL(historyBrowser.location.href).searchParams.get('user_trusts'), 'B+Name');
const returnedBButton = new UiElement(); createGraphHistory(historyBrowser, returnedBButton, false);
assert.equal(returnedBButton.hidden, false);
returnedBButton.handlers.click();
assert.equal(historyBrowser.backCalls, 2);
assert.equal(new URL(historyBrowser.location.href).searchParams.get('user_genesis_path'), 'a,b');
assert.equal(new URL(historyBrowser.location.href).searchParams.get('authdata_token'), null, 'back restores normalized root URL');

const mismatchBrowser = new FakeBrowser(startUrl);
createGraphHistory(mismatchBrowser, new UiElement(), false).navigate('user_trusts', 'Someone');
const mismatchedUrl = new URL(mismatchBrowser.location.href); mismatchedUrl.searchParams.set('offer_uuid', 'other-offer');
mismatchBrowser.history.replaceState(null, '', mismatchedUrl.href);
const mismatchButton = new UiElement(); createGraphHistory(mismatchBrowser, mismatchButton, false);
assert.equal(mismatchButton.hidden, true, 'mismatched offer context cannot inherit Back');

const lengthMismatchBrowser = new FakeBrowser(startUrl);
const lengthMismatchNavigation = createGraphHistory(lengthMismatchBrowser, new UiElement(), false);
lengthMismatchNavigation.navigate('user_trusts', 'Length mismatch');
const pending = JSON.parse(lengthMismatchBrowser.sessionStorage.getItem('blagodarie.graph-history.pending.v1'));
pending.expectedLength++;
lengthMismatchBrowser.sessionStorage.setItem('blagodarie.graph-history.pending.v1', JSON.stringify(pending));
const lengthMismatchButton = new UiElement(); createGraphHistory(lengthMismatchBrowser, lengthMismatchButton, false);
assert.equal(lengthMismatchButton.hidden, true, 'unexpected history length cannot inherit Back');
const unavailableBrowser = new FakeBrowser(startUrl);
unavailableBrowser.history.replaceState = () => { throw new Error('history state unavailable'); };
const unavailableButton = new UiElement();
const unavailableNavigation = createGraphHistory(unavailableBrowser, unavailableButton, false);
assert.equal(unavailableButton.hidden, true, 'unavailable history state hides Back');
assert.equal(unavailableNavigation.navigate('user_trusts', 'Still navigates'), true);
assert.equal(new URL(unavailableBrowser.location.href).searchParams.get('user_trusts'), 'Still navigates');

const blockedStorage = new FakeStorage(); blockedStorage.blocked = true;
const blockedBrowser = new FakeBrowser(startUrl, blockedStorage);
const blockedButton = new UiElement();
const blockedNavigation = createGraphHistory(blockedBrowser, blockedButton, false);
assert.equal(blockedButton.hidden, true);
assert.equal(blockedNavigation.navigate('user_trusts', 'Still navigates'), true, 'storage failure does not break profile navigation');
assert.equal(new URL(blockedBrowser.location.href).searchParams.get('user_trusts'), 'Still navigates');
const handlerBrowser = new FakeBrowser(startUrl);
const handlerBack = new UiElement();
const handlerHistory = createGraphHistory(handlerBrowser, handlerBack, false);
const trustGoto = new UiElement(), genGoto = new UiElement();
const menuState = { classList: { remove() {} } };
const buttonNodes = new Map([['.btn--goto-trust', trustGoto], ['.btn--goto-gen', genGoto]]);
const navigationHandlers = extract('    document.querySelector(".btn--goto-trust")', '    document.querySelector(".btn--parents")');
new Function('env', `with (env) { ${navigationHandlers} }`)({
    document: { querySelector: selector => buttonNodes.get(selector) }, window: handlerBrowser,
    service_mode: false, is_double_clicked: () => false, menu_wrapper: menuState,
    node_current: { username: 'Person + One' }, graph_history: handlerHistory,
    parm_user_trusts_name: 'user_trusts', parm_user_genesis_name: 'user_genesis_tree',
});
trustGoto.handlers.click();
let handlerTarget = new URL(handlerBrowser.location.href);
assert.equal(handlerTarget.searchParams.get('user_trusts'), 'Person + One', 'actual trust navigation encodes username');
const genBrowser = new FakeBrowser(startUrl);
const genHistory = createGraphHistory(genBrowser, new UiElement(), false);
new Function('env', `with (env) { ${navigationHandlers} }`)({
    document: { querySelector: selector => buttonNodes.get(selector) }, window: genBrowser,
    service_mode: false, is_double_clicked: () => false, menu_wrapper: menuState,
    node_current: { username: 'Gene Person' }, graph_history: genHistory,
    parm_user_trusts_name: 'user_trusts', parm_user_genesis_name: 'user_genesis_tree',
});
genGoto.handlers.click();
handlerTarget = new URL(genBrowser.location.href);
assert.deepEqual(['up', 'down', 'depth'].map(key => handlerTarget.searchParams.get(key)), ['on', 'on', '2']);

const serviceBrowser = new FakeBrowser(startUrl);
const serviceNavigation = createGraphHistory(serviceBrowser, new UiElement(), true);
assert.equal(serviceNavigation.navigate('user_trusts', 'Public'), false);
assert.equal(serviceBrowser.entries.length, 1, 'service graph never navigates to public profile');
new Function('env', `with (env) { ${navigationHandlers} }`)({
    document: { querySelector: selector => buttonNodes.get(selector) }, window: serviceBrowser,
    service_mode: true, is_double_clicked: () => false, menu_wrapper: menuState,
    node_current: { username: 'Public' }, graph_history: serviceNavigation,
    parm_user_trusts_name: 'user_trusts', parm_user_genesis_name: 'user_genesis_tree',
});
trustGoto.handlers.click();
assert.equal(serviceBrowser.entries.length, 1, 'actual guarded service handler stays on service graph');

const closeButton = new UiElement();
const menuWrapper = { classList: { removed: false, remove() { this.removed = true; } } };
const closeStatement = extract('    document.querySelector(".menu__close-wrap")', '    document.querySelector(".btn--add--relatives--close")');
new Function('env', `with (env) { ${closeStatement} }`)({
    document: { querySelector() { return closeButton; } }, service_mode: false, menu_wrapper: menuWrapper,
});
closeButton.handlers.click();
assert.equal(menuWrapper.classList.removed, true, 'card close only closes the card');
assert.equal(historyBrowser.backCalls, 2, 'card close never triggers browser Back');

const selectedSprite = new THREE.Sprite(new THREE.SpriteMaterial({ color: '#ffffff' }));
const selectedLabel = { color: '#112233', textHeight: 0.2, visible: false };
const selectedNode = { id: 1, x: 2, y: 3, z: 4, __threeObj: selectedSprite, __labelObj: selectedLabel };
const hiddenNode = { id: 2, x: 0, y: 0, z: 0 };
const input = new UiElement(), resultList = new UiElement(), status = new UiElement(), clearButton = new UiElement();
let cameraFocus, apiCalls = 0, renderCount = 0;
const searchEnv = {
    graph_loading_active: false,
    graph_search_input: input, graph_search_results_node: resultList, graph_search_status: status,
    graph_search_toggle: new UiElement(), graph_search_body: Object.assign(new UiElement(), { hidden: true }),
    graph_search_clear: clearButton, graph_search_results: [], graph_search_selected: null,
    set_graph_search_highlight: setSearchHighlight, find_loaded_nodes: findLoadedNodes,
    document: { createElement: () => new UiElement() },
    Graph: { graphData: () => ({ nodes: [selectedNode] }), cameraPosition(...args) { cameraFocus = args; } },
    render_lifecycle: { resume() {} }, api_request() { apiCalls++; },
};
searchEnv.clear_graph_search = compileClearSearch(searchEnv);
searchEnv.set_graph_search_open = compileSearchOpen(searchEnv);
searchEnv.select_graph_search_result = compileSelectSearch(searchEnv);
const renderResults = compileRenderSearch(searchEnv);
searchEnv.render_graph_search_results = renderResults;
assert.equal(searchEnv.graph_search_body.hidden, true, 'graph search starts collapsed');
searchEnv.set_graph_search_open(true);
assert.equal(searchEnv.graph_search_body.hidden, false);
assert.equal(searchEnv.graph_search_toggle.attributes['aria-expanded'], 'true');
assert.equal(searchEnv.graph_search_toggle.attributes['aria-label'], 'Закрыть поиск');
assert.equal(input.focused, true);
input.value = 'absent'; renderResults();
assert.equal(status.textContent, 'Не найдено среди загруженных');
assert.equal(resultList.children.length, 0);
searchEnv.Graph.graphData = () => ({ nodes: names });
input.value = 'ada'; renderResults();
assert.equal(searchEnv.graph_search_results.length, 10);
searchEnv.select_graph_search_result(hiddenNode);
assert.equal(cameraFocus, undefined, 'unrendered/non-displayed result cannot focus');
input.value = 'Ada';
searchEnv.Graph.graphData = () => ({ nodes: [selectedNode] });
renderResults();
searchEnv.select_graph_search_result(selectedNode);
assert.deepEqual(cameraFocus, [{ x: 2, y: 3, z: 104 }, { x: 2, y: 3, z: 4 }, 750]);
assert.equal(selectedLabel.visible, true);
assert.notEqual(selectedSprite.material.color.getHex(), 0xffffff, 'selected sprite is visibly highlighted');
const cameraBeforeClear = cameraFocus;
input.value = '';
renderResults();
assert.equal(searchEnv.graph_search_selected, null, 'empty input clears selected search node');
assert.deepEqual(searchEnv.graph_search_results, [], 'empty input clears dropdown source');
assert.equal(resultList.children.length, 0, 'empty input clears displayed results');
assert.equal(selectedSprite.material.color.getHex(), 0xffffff, 'empty input restores sprite color');
assert.equal(selectedLabel.color, '#112233');
assert.equal(selectedLabel.visible, false);
assert.equal(clearButton.hidden, true);
assert.equal(cameraFocus, cameraBeforeClear, 'clearing search leaves camera in place');
const unpositionedSprite = new THREE.Sprite(new THREE.SpriteMaterial({ color: '#ffffff' }));
const unpositioned = { id: 7, first_name: 'Ada Pending', __threeObj: unpositionedSprite,
    __labelObj: { color: '#112233', textHeight: 0.2, visible: false } };
searchEnv.Graph.graphData = () => ({ nodes: [unpositioned] });
input.value = 'Ada'; renderResults();
searchEnv.select_graph_search_result(unpositioned);
assert.equal(cameraFocus, cameraBeforeClear, 'non-finite layout coordinates never reach camera');
assert.equal(unpositioned.__labelObj.visible, true, 'node highlight still works before layout coordinates exist');
searchEnv.clear_graph_search();
const cameraBeforeClose = cameraFocus;
input.value = 'Ada'; renderResults();
searchEnv.set_graph_search_open(false);
assert.equal(searchEnv.graph_search_body.hidden, true);
assert.equal(searchEnv.graph_search_toggle.attributes['aria-expanded'], 'false');
assert.equal(searchEnv.graph_search_toggle.attributes['aria-label'], 'Открыть поиск');
assert.equal(input.value, '', 'closing graph search clears query and results');
assert.equal(cameraFocus, cameraBeforeClose, 'closing graph search preserves camera');
assert.equal(searchEnv.graph_search_toggle.focused, true);
assert.equal(apiCalls, 0, 'search, select, and clear make no API calls');
assert.equal(renderCount, 0);

class Element {
    listeners = new Map();
    lostCaptureEvents = 0;
    style = {};
    clientWidth = 100;
    clientHeight = 100;
    ownerDocument = { addEventListener() {}, removeEventListener() {} };
    getRootNode() { return this.ownerDocument; }
    addEventListener(type, fn, capture = false) {
        this.listeners.set(type, [...(this.listeners.get(type) || []), { fn, capture }]);
    }
    removeEventListener(type, fn) {
        this.listeners.set(type, (this.listeners.get(type) || []).filter(item => item.fn !== fn));
    }
    setPointerCapture() {}
    releasePointerCapture(pointerId) { this.dispatchEvent(new PointerEvent('lostpointercapture', { pointerId })); }
    getBoundingClientRect() { return { left: 0, top: 0, width: 100, height: 100 }; }
    dispatchEvent(event) {
        event.target = this;
        if (event.type === 'lostpointercapture') this.lostCaptureEvents++;
        const listeners = this.listeners.get(event.type) || [];
        for (const capture of [true, false]) for (const item of listeners) if (item.capture === capture) item.fn(event);
        return true;
    }
}
globalThis.PointerEvent = class { constructor(type, props = {}) { this.type = type; Object.assign(this, props); } };
const element = new Element();
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(60, 1, 0.1, 100);
camera.position.set(0, 0, 10); camera.lookAt(0, 0, 0); camera.updateMatrixWorld();
const orbit = new OrbitControls(camera, element);
orbit.touches.TWO = THREE.TOUCH.DOLLY_ROTATE;
const node = new THREE.Mesh(new THREE.SphereGeometry(1), new THREE.MeshBasicMaterial());
node.__data = { x: 0, y: 0, z: 0 };
scene.add(node); node.updateMatrixWorld(true);
const drag = new DragControls([node], camera, element);
let active = false, cancelled = 0;
drag.addEventListener('dragstart', () => { active = true; });
drag.addEventListener('dragend', () => { active = false; });
const gate = bindGraphPointerGate(element, orbit, drag, () => { active = false; cancelled++; });
let cardOpens = 0;
const openCardOnGraphClick = () => { if (!gate.consumeClick()) cardOpens++; };
const send = (type, pointerId, x, y, pointerType = 'touch', button = 0) => element.dispatchEvent(new PointerEvent(type, { pointerId, clientX: x, clientY: y, pageX: x, pageY: y, pointerType, button, isPrimary: pointerId === 1 }));

send('pointerdown', 1, 50, 50);
assert.equal(active, true, 'real DragControls picks a node');
send('pointermove', 1, 62, 50);
assert.notEqual(node.position.x, 0, 'real DragControls moves picked node');
send('pointercancel', 1, 62, 50);
assert.equal(active, false, 'pointer cancellation releases real node drag');
assert.equal(gate.consumeClick(), true, 'cancelled drag suppresses click');

const radius = camera.position.length();
const quaternion = camera.quaternion.clone();
send('pointerdown', 2, 30, 50);
send('pointerdown', 3, 70, 50);
assert.equal(drag.enabled, false, 'multitouch disables node drag');
send('pointermove', 2, 10, 50);
send('pointermove', 3, 80, 50);
assert.notEqual(camera.position.length(), radius, 'OrbitControls dolly changes camera distance');
assert.ok(1 - Math.abs(camera.quaternion.dot(quaternion)) > 1e-6, 'OrbitControls rotates camera');
send('pointerup', 2, 20, 50);
assert.equal(drag.enabled, false, '1→2→1 keeps node drag disabled');
assert.equal(gate.consumeClick(), true, 'first release remains click-suppressed');
send('pointercancel', 3, 80, 50);
assert.equal(drag.enabled, true, 'cancel releases final pointer');
assert.equal(gate.consumeClick(), true, 'suppression stays sticky after cancellation');
assert.equal(cancelled, 3, 'drag, second pointer and cancellation release drag state');

send('pointerdown', 4, 50, 50, 'mouse', 2);
assert.equal(drag.enabled, false, 'right mouse button cannot drag a node');
send('pointerup', 4, 50, 50, 'mouse', 2);
assert.equal(drag.enabled, true);

node.position.set(0, 0, 0);
node.updateMatrixWorld(true);
const lostCapturesBeforeTap = element.lostCaptureEvents;
send('pointerdown', 5, 50, 50);
send('pointermove', 5, 53, 52);
send('pointerup', 5, 53, 52);
assert.ok(element.lostCaptureEvents > lostCapturesBeforeTap, 'real controls release native pointer capture after pointerup');
openCardOnGraphClick();
assert.equal(cardOpens, 1, 'native lost capture after a short tap leaves the card click eligible once');

send('pointerdown', 6, 50, 50);
send('lostpointercapture', 6, 50, 50);
openCardOnGraphClick();
assert.equal(cardOpens, 1, 'lost capture during an active pointer suppresses node click');
send('pointerdown', 7, 50, 50);
send('pointerup', 7, 50, 50);
openCardOnGraphClick();
assert.equal(cardOpens, 2, 'a tap after active lost-capture cancellation is eligible');


for (const viewer of [null, { fx: 1, fy: 2, fz: 3 }]) {
    let resumed = 0, reheated = 0, fitted, cleared = 0, pressed;
    const env = {
        window: { matchMedia: () => ({ matches: false }) },
        viewer_anchor_active: true, viewer_anchor_distance: 9, viewer_node: viewer,
        trust_path_button: { setAttribute(_name, value) { pressed = value; } },
        render_lifecycle: { resume() { resumed++; } },
        Graph: { d3ReheatSimulation() { reheated++; }, zoomToFit(...args) { fitted = args; } },
        clear_trust_path_highlight() { cleared++; },
    };
    env.release_viewer_anchor = compile(functionText('release_viewer_anchor', 'reset_graph_view'), env);
    const reset = compile(functionText('reset_graph_view', 'clear_trust_path_highlight'), env);
    reset();
    assert.equal(env.viewer_anchor_active, false);
    assert.equal(pressed, 'false');
    assert.equal(resumed, 1, 'reset resumes engine even without an anchored viewer');
    assert.equal(reheated, 1, 'reset reheats engine even without an anchored viewer');
    assert.deepEqual(fitted, [750, 20], 'reset fits every node with 20px padding');
    assert.equal(cleared, 1);
    if (viewer) assert.deepEqual(Object.keys(viewer), [], 'reset releases viewer pins');
}

const fresh = new THREE.Object3D();
syncGraphDragObjects(drag, [{ __threeObj: fresh }, {}]);
assert.deepEqual(drag.objects, [fresh], 'control roster replaces obsolete node objects');

// Execute production set_graph_data while real DragControls owns an active pointer.
const replacementNode = new THREE.Mesh(new THREE.SphereGeometry(1), new THREE.MeshBasicMaterial());
scene.add(replacementNode); replacementNode.updateMatrixWorld(true); drag.objects = [replacementNode];
camera.position.set(0, 0, 10); camera.lookAt(0, 0, 0); camera.updateMatrixWorld(); orbit.update();
send('pointerdown', 10, 50, 50);
assert.equal(active, true, 'replacement starts with a real active node drag');
replacementNode.__data = { x: 0, y: 0, z: 0, fx: 1, fz: 3 };
const dragState = { obj: replacementNode, node: replacementNode.__data,
    fx: replacementNode.__data.fx, fy: undefined, fz: replacementNode.__data.fz, rotate: true, pan: true };
let graphData, dirty = false, resumed = 0, reheated = 0;
const staleSprite = new THREE.Sprite(new THREE.SpriteMaterial({ color: '#ffffff' }));
const staleNode = { __threeObj: staleSprite, __labelObj: { color: '#222222', textHeight: 0.2, visible: true } };
setSearchHighlight(staleNode, true);
const dataEnv = { render_lifecycle: { resume() { resumed++; } }, active_node_drag: dragState, drag_controls: drag,
    controls: orbit, rotateKey: 'enableRotate', panKey: 'enablePan',
    data: { nodes: [], links: [] }, presentation_viewer: null, confirmed_links: [], mergeGraphNodes, mergeGraphLinks,
    network_nodes: null,
    drag_objects_dirty: dirty, Graph: { graphData(data) { graphData = data; }, d3ReheatSimulation() { reheated++; } },
    graph_search_selected: staleNode, graph_search_results: [{ id: 88 }], graph_search_input: new UiElement(),
    graph_search_results_node: new UiElement(), graph_search_status: new UiElement(), graph_search_clear: new UiElement(),
    set_graph_search_highlight: setSearchHighlight };
dataEnv.graph_search_input.value = 'stale';
dataEnv.graph_search_clear.hidden = false;
dataEnv.clear_graph_search = compileClearSearch(dataEnv);
const finishStart = source.indexOf('        const finish_node_drag = () => {');
const finishEnd = source.indexOf("        drag_controls.addEventListener('dragend'", finishStart);
const finishText = source.slice(finishStart, finishEnd).replace(/^        const finish_node_drag = /, '').replace(/;\s*$/, '').trim();
const finish = compile(finishText, dataEnv);
drag.addEventListener('dragend', finish);
const setStart = source.indexOf('    const set_graph_data = (');
const setEnd = source.indexOf('\n    Graph = ForceGraph3D', setStart);
const setText = source.slice(setStart, setEnd).replace(/^    const set_graph_data = /, '').replace(/;\s*$/, '').trim();
const setGraphData = compile(setText, dataEnv);
const nextNode = { __threeObj: new THREE.Object3D() };
setGraphData({ nodes: [nextNode] });
assert.equal(active, false, 'native pointerleave releases active DragControls');
assert.equal(dataEnv.active_node_drag, null, 'native dragend clears node drag ownership');
assert.equal(replacementNode.__data.fx, 1);
assert.equal(replacementNode.__data.fy, undefined);
assert.equal(replacementNode.__data.fz, 3);
assert.equal(dataEnv.graph_search_selected, null, 'refresh clears selected search node');
assert.deepEqual(dataEnv.graph_search_results, [], 'refresh clears stale search results');
assert.equal(dataEnv.graph_search_input.value, '', 'refresh clears the old query');
assert.equal(staleSprite.material.color.getHex(), 0xffffff, 'refresh restores old node highlight');
assert.equal(graphData.nodes[0], nextNode);
assert.equal(dataEnv.drag_objects_dirty, true, 'new graph waits for rendered objects');
assert.equal(resumed, 1);
assert.equal(reheated, 1);
const liveNodes = dataEnv.data.nodes;
setGraphData(dataEnv.data, true);
assert.equal(graphData.nodes, liveNodes, 'live graph update reuses already merged nodes');
syncGraphDragObjects(drag, graphData.nodes);
assert.deepEqual(drag.objects, [nextNode.__threeObj], 'rendered roster replaces old draggable objects');
let viewerGraphData;
const viewerEnv = { data: { nodes: [{ id: 23 }], links: [] }, presentation_viewer: { id: 99, uuid: 'viewer' },
    mergeGraphNodes, mergeGraphLinks, confirmed_links: [], render_lifecycle: { resume() {} }, active_node_drag: null,
    network_nodes: null, Graph: { graphData(value) { viewerGraphData = value; } } };
compile(setText, viewerEnv)(viewerEnv.data, true);
assert(viewerGraphData.nodes.some(node => node.id === 99), 'live graph inserts the presentation viewer when enabled');
dataEnv.graph_search_selected = selectedNode;
const retainedNode = graphData.nodes[0];
retainedNode.id = 22;
setGraphData({ nodes: [{ ...retainedNode }], links: [] }, true);
assert.equal(graphData.nodes[0], retainedNode, 'incremental final snapshot keeps progressive node identity');
assert.equal(dataEnv.graph_search_selected, selectedNode, 'incremental final snapshot keeps active search selection');
const denialEnv = { service_denied: false, clearScopedServiceGraph: clearServiceGraph,
    presentation_viewer: null, mergeGraphNodes,
    clear_service_selection: dataEnv.clear_graph_search, setServiceOfferContext() {},
    service_context_node: new UiElement(), setData(value) { graphData = value; },
    graph_mounted: true, set_graph_data: setGraphData, trust_path_button: new UiElement(), document: { title: '' } };
const denyText = extract('    function clear_service_graph()', '    function apply_service_graph(');
compile(denyText, denialEnv)();
assert.equal(denialEnv.service_denied, true);
assert.deepEqual(graphData.nodes, [], 'denial empties displayed graph');
assert.equal(apiCalls, 0, 'empty/denial path makes no API calls');

const operationText = extract('    async function make_trust_operation()', '    document.querySelector(".menu__close-wrap")');
async function operationRace(operation, currentstate) {
    const original = { id: 2, uuid: 'target-1' }, changed = { id: 3, uuid: 'target-2' };
    let finishRequest, updated;
    const operationData = { links: [], bot_username: '' };
    const operationEnv = {
        service_mode: false, embedded_group: false, menu_wrapper: { classList: { remove() {} } },
        $: () => ({ val: () => operation }), trust_operations: { [operation]: { op: 1 } },
        auth_data: { user_id: 1, user_uuid: 'viewer', auth_token: 'token' }, node_current: original,
        data: operationData, confirmed_links: [], api_url: '', attitudes: { trust: 't' }, graph_container: { style: {} },
        api_request: () => new Promise(resolve => { finishRequest = resolve; }),
        set_graph_data(value, incremental) { updated = { value, incremental }; }, alert() {},
    };
    const run = compile(operationText, operationEnv)();
    operationEnv.node_current = changed;
    finishRequest({ ok: true, data: { currentstate } });
    await run;
    assert.equal(operationData.links[0].target, original.id, 'late operation response stays attached to the selected node');
    assert.equal(updated.incremental, true, 'confirmed operation preserves active search and drag state');
    return operationData.links[0];
}
const trusted = await operationRace('trust', { attitude: 't', thanks_count: 4 });
assert.equal(trusted.attitude, 't');
const thanked = await operationRace('thank', { attitude: 'a', thanks_count: 5 });
assert.equal(thanked.thanks_count, 5, 'thank overlay carries confirmed counter');
send('pointercancel', 10, 50, 50);
assert.equal(gate.consumeClick(), true, 'graph replacement cancellation remains click-suppressed');

gate.dispose(); drag.dispose(); orbit.dispose();

const trackballElement = new Element();
trackballElement.ownerDocument.documentElement = { clientLeft: 0, clientTop: 0 };
const previousWindow = globalThis.window;
globalThis.window = { pageXOffset: 0, pageYOffset: 0, addEventListener() {}, removeEventListener() {} };
const trackballCamera = new THREE.PerspectiveCamera(60, 1, 0.1, 100);
trackballCamera.position.set(0, 0, 10);
const trackball = new TrackballControls(trackballCamera, trackballElement);
trackball.staticMoving = true;
const trackballDrag = new DragControls([], trackballCamera, trackballElement);
const trackballGate = bindGraphPointerGate(trackballElement, trackball, trackballDrag, () => {});
const touch = (type, pointerId, x, y) => trackballElement.dispatchEvent(new PointerEvent(type, {
    pointerId, clientX: x, clientY: y, pageX: x, pageY: y, pointerType: 'touch', button: 0,
    isPrimary: pointerId === 1,
}));
const swipePositions = axis => {
    trackball.reset();
    const positions = [];
    for (let swipe = 0; swipe < 9; swipe++) {
        touch('pointerdown', 1, 50, 50);
        for (let coordinate = 55; coordinate <= 95; coordinate += 5) {
            touch('pointermove', 1, axis === 'x' ? coordinate : 50, axis === 'y' ? coordinate : 50);
            trackball.update();
            positions.push(trackballCamera.position.clone());
        }
        touch('pointerup', 1, axis === 'x' ? 95 : 50, axis === 'y' ? 95 : 50);
    }
    return positions;
};
const vertical = swipePositions('y').map(position => position.y);
assert.ok(Math.max(...vertical) > 9 && Math.min(...vertical) < -9, 'swipes pass both poles');
const horizontal = swipePositions('x');
assert.ok(horizontal.some(position => position.x > 9) && horizontal.some(position => position.x < -9) &&
    horizontal.some(position => position.z < -9), 'horizontal swipes make a full revolution');
const stopped = trackballCamera.position.clone();
trackball.update();
assert.ok(trackballCamera.position.distanceTo(stopped) < 1e-9, 'rotation stops when the swipe ends');
assert.equal(trackballGate.consumeClick(), true, 'a swipe suppresses the profile click');
touch('pointerdown', 1, 50, 50);
touch('pointerup', 1, 50, 50);
assert.equal(trackballGate.consumeClick(), false, 'a tap allows the profile click');
const distance = trackballCamera.position.length();
touch('pointerdown', 1, 30, 50);
touch('pointerdown', 2, 70, 50);
assert.equal(trackballDrag.enabled, false);
touch('pointermove', 2, 90, 50);
trackball.update();
assert.ok(trackballCamera.position.length() < distance, 'pinch changes the zoom');
touch('pointerup', 2, 90, 50);
touch('pointerup', 1, 30, 50);
assert.equal(trackballDrag.enabled, true);
trackballGate.dispose(); trackballDrag.dispose(); trackball.dispose();
globalThis.window = previousWindow;
