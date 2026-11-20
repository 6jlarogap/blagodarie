import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';
import { adaptServiceParticipants, clearServiceGraph, clearServiceSelection, createServiceParticipantsReader,
  hasServiceOfferParameter } from './service-participants.js';

assert.equal(hasServiceOfferParameter('?service_offer_sid='), true, 'empty SID still enters scoped mode');
assert.equal(hasServiceOfferParameter('?service_offer_sid=&rod=on&viewer_uuid=forged'), true);
assert.equal(hasServiceOfferParameter('?rod=on'), false);

const payload = {
  offer: { offer_sid: 'abcdefghij', title: 'Офер', address: 'Адрес', latitude: 55, bank: 'private' },
  participants: [
    { id: 1, uuid: 'executor', first_name: 'Исполнитель', photo: '/avatar.jpg', gender: 'm', is_executor: true },
    { id: 2, uuid: 'requester', first_name: 'Участник', gender: 'unknown', is_viewer: true, meeting_point: { latitude: 1, longitude: 2 }, private_note: 'sentinel' },
    { id: 3, uuid: 'isolated', first_name: 'Без связей' },
  ],
  links: [
    { source: 1, target: 2, attitude: 't' },
    { source: 2, target: 1, attitude: 'mt' },
    { source: 1, target: 2, attitude: 'unknown' },
    { source: 1, target: 99, attitude: 'a' },
  ],
};

const adapted = adaptServiceParticipants(payload);
assert.deepEqual(adapted.nodes.map(node => node.id), [1, 2, 3], 'isolated participants remain visible');
assert.deepEqual(adapted.links, [
  { source: 1, target: 2, attitude: 't' },
  { source: 2, target: 1, attitude: 'mt' },
]);
assert.deepEqual(Object.keys(adapted.nodes[1]).sort(),
  ['gender', 'id', 'is_executor', 'is_viewer', 'first_name', 'photo', 'uuid'].sort());
assert.equal(JSON.stringify(adapted).includes('sentinel'), false);
assert.equal(JSON.stringify(adapted).includes('meeting_point'), false);
assert.deepEqual(Object.keys(adapted.offer).sort(), ['address', 'offer_sid', 'title']);

let graph = { nodes: [{ id: 1 }], links: [{ source: 1, target: 2 }] };
let selectedNode = { id: 7, first_name: 'Private Participant' };
let hoveredNode = selectedNode;
let selectionOpen = true;
const popupTitle = { textContent: 'Private Participant' };
const menuWrapper = { classList: { remove(name) { if (name === 'menu-wrapper--active') selectionOpen = false; } } };
let context = { textContent: 'Private Offer', hidden: false };
let graphWasSet = false;
let title = 'Private Offer · Благо Рода';
const clearStub = {
  clearSelection() {
    clearServiceSelection({
      nodeCurrent: selectedNode,
      showNodeDetail() {},
      setNodeCurrent(value) { selectedNode = value; },
      setHoveredNode(value) { hoveredNode = value; },
      menuWrapper,
      menuTitleSpan: popupTitle,
    });
  },
  setServiceOfferContext(value) { assert.equal(value, null); },
  serviceContextNode: context,
  setData(value) { graph = value; },
  graphMounted: () => true,
  setGraphData(value) { graph = value; graphWasSet = true; },
  trustPathButton: { hidden: false },
  document: { get title() { return title; }, set title(value) { title = value; } },
};
// Exercise the exact clear callback implementation used by main.js with small DOM/Graph stubs.
clearServiceGraph(clearStub);
assert.deepEqual(graph, { nodes: [], links: [] });
assert.equal(graphWasSet, true);
assert.deepEqual(selectedNode, {});
assert.equal(hoveredNode, null);
assert.equal(popupTitle.textContent, '');
assert.equal(selectionOpen, false);
assert.equal(context.textContent, 'Нет доступа к участникам этого офера.');
assert.equal(context.hidden, false);
assert.equal(title, 'Участники офера · Благо Рода');

// Run main.js's real wrappers too: a misspelled DOM binding must fail this check.
const mainSource = readFileSync(new URL('./main.js', import.meta.url), 'utf8');
const wrappers = mainSource.slice(mainSource.indexOf('    function clear_service_selection()'),
  mainSource.indexOf('    function apply_service_graph('));
const mainState = {
  clearScopedServiceSelection: clearServiceSelection, clearScopedServiceGraph: clearServiceGraph,
  node_current: { id: 7 }, hovered_node: { id: 7 }, show_node_detail() {},
  menu_wrapper: menuWrapper, menu__title_span: { textContent: 'Private Participant' },
  service_denied: false, service_offer_context: { title: 'Private Offer' },
  service_context_node: { textContent: 'Private Offer' }, data: { nodes: [{ id: 7 }], links: [] },
  graph_mounted: true, set_graph_data(value) { mainState.rendered = value; },
  trust_path_button: { hidden: false }, document: { title: 'Private Offer' },
};
runInNewContext(wrappers + '\nclear_service_graph();', mainState);
assert.equal(mainState.service_denied, true);
assert.equal(mainState.service_offer_context, null);
assert.equal(mainState.data.nodes.length, 0);
assert.equal(mainState.rendered.nodes.length, 0);
assert.equal(mainState.menu__title_span.textContent, '');
assert.equal(mainState.hovered_node, null);
assert.equal(mainState.document.title, 'Участники офера · Благо Рода');


const requests = [];
let published = [];
let denied = 0;
let auth = { auth_token: 'token' };
const successReader = createServiceParticipantsReader({
  request: async (url, options) => {
    requests.push({ url, options });
    return { ok: true, status: 200, data: payload };
  },
  apiUrl: 'https://api.example/', offerSid: 'abcdefghij', getAuth: async () => auth,
  onData: data => published.push(data), onDenied: () => denied++,
});
await successReader.refresh();
assert.equal(new URL(requests[0].url).pathname, '/api/service/participants');
assert.deepEqual(requests[0].options.params, { offer_sid: 'abcdefghij' });
assert.equal(requests[0].options.auth_token, 'token');

let staleGraph = { nodes: [{ id: 9 }], links: [] };
let staleDenied = 0;
let unauthenticatedRequests = 0;
let recoveryAuth = null;
const authRecoveryReader = createServiceParticipantsReader({
  request: async (url, options) => {
    unauthenticatedRequests++;
    assert.equal(options.auth_token, 'recovered');
    return { ok: true, status: 200, data: payload };
  },
  apiUrl: 'https://api.example', offerSid: 'abcdefghij', getAuth: async () => recoveryAuth,
  onData: data => { staleGraph = data; },
  onDenied: () => { staleDenied++; staleGraph = { nodes: [], links: [] }; },
});
await authRecoveryReader.refresh();
assert.equal(unauthenticatedRequests, 0, 'missing auth never makes an unauthenticated request');
assert.equal(staleDenied, 1);
assert.deepEqual(staleGraph, { nodes: [], links: [] }, 'missing auth clears previously loaded graph');
recoveryAuth = { auth_token: 'recovered' };
await authRecoveryReader.refresh();
assert.deepEqual(staleGraph.nodes.map(node => node.id), [1, 2, 3], 'later authenticated refresh recovers');
assert.equal(unauthenticatedRequests, 1);

for (const status of [401, 403, 404]) {
  const reader = createServiceParticipantsReader({
    request: async () => ({ ok: false, status }), apiUrl: 'https://api.example',
    offerSid: 'abcdefghij', getAuth: async () => null, onData: () => assert.fail('denied response published'),
    onDenied: () => denied++,
  });
  await reader.refresh();
}
assert.equal(denied, 3);

let resolveOld;
let calls = 0;
const staleReader = createServiceParticipantsReader({
  request: () => {
    calls++;
    if (calls === 1) return new Promise(resolve => { resolveOld = resolve; });
    return Promise.resolve({ ok: false, status: 403 });
  },
  apiUrl: 'https://api.example', offerSid: 'abcdefghij', getAuth: async () => auth,
  onData: data => published.push(data), onDenied: () => denied++,
});
const oldRefresh = staleReader.refresh();
await Promise.resolve();
await staleReader.refresh();
const publishedAfterDenial = published.length;
resolveOld({ ok: true, status: 200, data: payload });
await oldRefresh;
assert.equal(published.length, publishedAfterDenial, 'stale success cannot restore data after denial');

let allowed = false;
const recoveringReader = createServiceParticipantsReader({
  request: async (url, options) => {
    assert.equal(options.auth_token, allowed ? 'renewed' : null);
    return allowed ? { ok: true, status: 200, data: payload } : { ok: false, status: 401 };
  },
  apiUrl: 'https://api.example', offerSid: 'abcdefghij',
  getAuth: async () => allowed ? { auth_token: 'renewed' } : null,
  onData: data => published.push(data), onDenied: () => denied++,
});
await recoveringReader.refresh();
allowed = true;
assert.equal((await recoveringReader.refresh()).nodes.length, 3, 'later authenticated refresh recovers');

let rejectOldRequest;
let refreshCalls = 0;
let latestRoster = null;
const errorRaceReader = createServiceParticipantsReader({
  request: () => {
    refreshCalls++;
    return refreshCalls === 1
      ? new Promise((resolve, reject) => { rejectOldRequest = reject; })
      : Promise.resolve({ ok: true, status: 200, data: payload });
  },
  apiUrl: 'https://api.example', offerSid: 'abcdefghij', getAuth: async () => auth,
  onData: data => { latestRoster = data; }, onDenied: () => { latestRoster = null; },
});
const oldFailedRefresh = errorRaceReader.refresh();
await Promise.resolve();
await errorRaceReader.refresh();
rejectOldRequest(new Error('late network failure'));
assert.equal(await oldFailedRefresh, null, 'older initial-load error cannot override newer successful refresh');
assert.equal(latestRoster.nodes.length, 3);
