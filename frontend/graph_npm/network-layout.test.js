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

applyLayout('free');
const free = structuredClone(data);
assert.equal(data.nodes[2].x, 10000, 'free layout preserves a fixed axis');
applyLayout('space');
assert(data.nodes[2].x <= Math.max(data.nodes[0].x, data.nodes[1].x) + 195);
applyLayout('space', [...data.links, { source: 2, target: 3 }]);
assert.equal(data.nodes[2].x, free.nodes[2].x, 'a new connection puts its node in the main group');
const sphereRadius = applyLayout('sphere');
const radii = data.nodes.map(({ x, y, z }) => Math.hypot(x, y, z));
assert(radii.every(radius => Math.abs(radius - sphereRadius) < 1e-8));
assert.equal(data.nodes[2].fx, data.nodes[2].x, 'a fixed axis follows the projection');
applyLayout('free');
assert.deepEqual(data, free, 'mode switches preserve graph membership and reproduce the free layout');

for (const nodes of [[], [{ id: 1 }]]) {
    const apply = await calculateNetworkLayout({ nodes, links: [] }, async () => {}, () => {});
    apply('sphere');
    assert(nodes.every(({ x, y, z }) => Number.isFinite(Math.hypot(x, y, z))));
}

await assert.rejects(calculateNetworkLayout(data, async () => {
    throw new Error('cancelled');
}, () => {}), /cancelled/);
assert.deepEqual(data, free);
