import assert from 'node:assert/strict';
import test from 'node:test';
import { createSpaceLayout } from './space-layout.js';

const axes = ['x', 'y', 'z'];
const point = (id, x, y = 0, z = 0) => ({ id, x, y, z });

function assertContained(main, secondary) {
    for (const axis of axes) {
        const values = main.map(node => node[axis]);
        const lower = Math.min(...values) - 195;
        const upper = Math.max(...values) + 195;
        for (const node of secondary) {
            assert.ok(node[axis] >= lower && node[axis] <= upper, `${node.id} ${axis}`);
        }
    }
}

test('confines secondary components around the moving largest component', () => {
    const main = [point(1, -30), point('1', 10, 40, 50), point(3, 80)];
    const pair = [point(4, -800, 700, 800), point(5, -750, 740, 830)];
    const singles = [point(6, 600, 700, -800), point(7, 600, 700, -800)];
    const nodes = [...main, ...pair, ...singles];
    const links = [
        { source: 1, target: { id: '1' } },
        { source: 3, target: main[1] },
        { source: pair[1], target: 4 },
    ];
    const originalMain = structuredClone(main);
    const originalLinks = links.map(link => ({ ...link }));
    const originalIds = nodes.map(node => node.id);
    const tick = createSpaceLayout(nodes, links);

    tick();
    assert.deepEqual(main, originalMain);
    assert.deepEqual(links, originalLinks);
    for (const [index, original] of originalLinks.entries()) {
        assert.equal(links[index].source, original.source);
        assert.equal(links[index].target, original.target);
    }
    assert.deepEqual(nodes.map(node => node.id), originalIds);
    assertContained(main, [...pair, ...singles]);
    assert.deepEqual(axes.map(axis => pair[1][axis] - pair[0][axis]), [50, 40, 30]);
    assert.ok(axes.some(axis => singles[0][axis] !== singles[1][axis]));
    const settled = structuredClone(nodes);
    tick();
    assert.deepEqual(nodes, settled);

    for (const node of main) node.z += 2000;
    tick();
    assertContained(main, [...pair, ...singles]);
    assert.deepEqual(main.map(node => node.z), [2000, 2050, 2000]);
    assert.deepEqual(axes.map(axis => pair[1][axis] - pair[0][axis]), [50, 40, 30]);
});

test('compresses only the oversized axis around a degenerate main component', () => {
    const main = [point('main-a', 0), point('main-b', 0)];
    const secondary = [point('a', -1000, 20, -40), point('b', 1000, 30, -20)];
    const tick = createSpaceLayout([...main, ...secondary], [
        { source: 'main-a', target: 'main-b' },
        { source: 'a', target: 'b' },
    ]);

    tick();
    assert.deepEqual(secondary, [point('a', -195, 20, -40), point('b', 195, 30, -20)]);
    assertContained(main, secondary);
});

test('handles empty graphs, isolates and coordinates that are not ready', () => {
    createSpaceLayout([], [])();
    const anchor = point('anchor', NaN);
    const isolate = point('isolate', 600);
    const pending = point('pending', 900, Infinity);
    const tick = createSpaceLayout([anchor, isolate, pending]);

    tick();
    assert.equal(isolate.x, 600);
    anchor.x = 0;
    tick();
    assertContained([anchor], [isolate]);
    assert.equal(pending.x, 900);
    pending.y = 0;
    tick();
    assertContained([anchor], [isolate, pending]);
});
