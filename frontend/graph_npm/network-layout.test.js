import assert from 'node:assert/strict';
import { calculateNetworkLayout } from './network-layout.js';

const data = {
    nodes: [
        { id: 1, x: -40, y: 1, z: 1 },
        { id: 2, x: 40, y: 1, z: 1 },
        { id: 3, x: 10000, y: 1, z: 1, fx: 10000, presentationOnly: true },
    ],
    links: [{ source: 1, target: 2 }],
};
const before = structuredClone(data);
const progress = [];
let frames = 0;
const applyLayout = await calculateNetworkLayout(data, async () => { frames++; }, (value, max) => {
    assert.equal(max, 60);
    progress.push(value);
});
assert.deepEqual(data, before, 'calculation leaves the published graph untouched');
assert.equal(progress[0], 0);
assert.equal(progress.at(-1), 60);
assert.equal(frames, progress.length - 1);
assert(progress.every((value, index) => !index || value > progress[index - 1]));

applyLayout();
const free = structuredClone(data);
assert.equal(data.nodes[2].x, 10000, 'free layout preserves a fixed axis');
assert.equal(data.nodes[2].fx, 10000);
assert.equal(data.nodes[2].presentationOnly, true);
assert.deepEqual(data.links, before.links);

for (const nodes of [[], [{ id: 1 }]]) {
    const apply = await calculateNetworkLayout({ nodes, links: [] }, async () => {}, () => {});
    apply();
    assert(nodes.every(({ x, y, z }) => Number.isFinite(Math.hypot(x, y, z))));
}

await assert.rejects(calculateNetworkLayout(data, async () => {
    throw new Error('cancelled');
}, () => {}), /cancelled/);
assert.deepEqual(data, free);
