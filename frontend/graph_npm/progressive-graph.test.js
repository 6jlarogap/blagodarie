import assert from 'node:assert/strict';
import { mergeGraphLinks, mergeGraphNodes } from './progressive-graph.js';

const viewer = { id: 1, uuid: 'u1', first_name: 'Вы', tree_links: [], parents: {}, presentationOnly: true };
const first = mergeGraphNodes([], [{ id: 2, uuid: 'u2', first_name: 'B' }], viewer);
assert.deepEqual(first.map(node => node.id), [1, 2]);
const identity = first[0];
identity.x = 22; identity.fx = 22;
const second = mergeGraphNodes(first, [{ id: 1, uuid: 'u1', first_name: 'A', x: 900, __threeObj: {} }], viewer);
assert.equal(second[0], identity);
assert.equal(second[0].first_name, 'A');
assert.equal(second[0].x, 22);
assert.equal(second[0].fx, 22);
assert.equal(second[0].presentationOnly, undefined);
assert.equal(second.length, 2, 'incoming nodes dedupe against viewer and prior batches');
const hydrated = mergeGraphNodes(second, [{ id: 1, uuid: 'u1', first_name: 'Real name', photo: '/real.jpg' }], viewer)[0];
assert.equal(hydrated, identity, 'presentation viewer keeps its object identity');
assert.equal(hydrated.first_name, 'Real name', 'viewer placeholder never overwrites hydrated profile');
assert.equal(hydrated.photo, '/real.jpg');

let many = [];
const records = Array.from({ length: 1000 }, (_, i) => ({ id: i + 10, uuid: `person-${i}` }));
let size = 32;
for (let offset = 0; offset < records.length;) {
    const consumed = Math.min(size, records.length - offset);
    many = mergeGraphNodes(many, records.slice(offset, offset + consumed));
    offset += consumed;
    size = Math.min(256, size + 32);
}
assert.equal(many.length, 1000, 'adaptive batching delivers every record exactly once');

const one = { source: 1, target: 2, attitude: 't' };
const links = mergeGraphLinks([], [one, { source: 2, target: 99 }, one], second);
assert.deepEqual(links, [one], 'drop missing endpoints and duplicate directional edges');
assert.deepEqual(mergeGraphLinks(links, [{ source: 1, target: 2, attitude: 't' }], second), links,
  'late snapshot keeps confirmed edge without duplication');
const confirmed = { source: 1, target: 2, attitude: 't' };
assert.deepEqual(mergeGraphLinks([confirmed], [{ source: 1, target: 2, attitude: 'a' }], second),
    [confirmed], 'late snapshot cannot downgrade confirmed trust');
const acquaintance = { source: 1, target: 2, attitude: 'a' };
assert.deepEqual(mergeGraphLinks([confirmed], [acquaintance], second),
    [confirmed], 'confirmed trust remains authoritative over a late snapshot');
const thanked = { source: 1, target: 2, attitude: 't', thanks_count: 3 };
assert.equal(mergeGraphLinks([confirmed], [thanked], second)[0].thanks_count, 3, 'snapshot fills missing edge metadata');
const kinship = { source: 1, target: 2, is_child: true };
assert.equal(mergeGraphLinks([confirmed], [kinship], second).length, 2, 'kinship remains a separate edge');
const treeNode = { id: 99, x: 12, y: 13, z: 14, collapsed: true };
assert.equal(mergeGraphNodes([], [treeNode])[0], treeNode, 'tree replacement preserves mutable node identity');
assert.equal(treeNode.x, 12, 'existing layout coordinates survive seeding');
console.log('progressive graph tests passed');
