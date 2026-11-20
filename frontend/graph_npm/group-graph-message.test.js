import assert from 'node:assert/strict';
import { isGroupGraphMessage } from './group-graph-message.js';

const parent = {};
const message = { origin: 'https://example.test', source: parent, data: { type: 'group-graph-data', data: { nodes: [], links: [] } } };
assert.ok(isGroupGraphMessage(message, parent, 'https://example.test'));
assert.ok(!isGroupGraphMessage({ ...message, origin: 'https://other.test' }, parent, 'https://example.test'));
assert.ok(!isGroupGraphMessage({ ...message, source: {} }, parent, 'https://example.test'));
assert.ok(!isGroupGraphMessage({ ...message, data: { type: 'group-graph-data', data: {} } }, parent, 'https://example.test'));
