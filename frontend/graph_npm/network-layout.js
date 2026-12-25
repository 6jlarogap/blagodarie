import { forceCenter, forceLink, forceManyBody, forceSimulation } from 'd3-force-3d';
import { createSpaceLayout } from './space-layout.js';

const ticks = 60;

export async function calculateNetworkLayout(data, nextFrame, report) {
    const nodes = data.nodes.map(({ id, x, y, z, fx, fy, fz }) => ({ id, x, y, z, fx, fy, fz }));
    const links = data.links.map(({ source, target }) => ({
        source: source?.id ?? source,
        target: target?.id ?? target,
    }));
    const simulation = forceSimulation(nodes, 3).stop().alphaDecay(0.08)
        .force('link', forceLink(links).id(node => node.id).distance(195))
        .force('charge', forceManyBody())
        .force('center', forceCenter());

    report(0, ticks);
    for (let completed = 0; completed < ticks;) {
        await nextFrame();
        const start = performance.now();
        do {
            simulation.tick();
            completed++;
        } while (completed < ticks && performance.now() - start < 8);
        report(completed, ticks);
    }

    const free = nodes.map(({ x, y, z }) => ({ x, y, z }));
    const radius = Math.max(195, Math.sqrt(nodes.length) * 12,
        Math.sqrt(nodes.reduce((sum, { x, y, z }) => sum + x * x + y * y + z * z, 0) / (nodes.length || 1)));
    return (mode, currentLinks = data.links) => {
        nodes.forEach((node, index) => Object.assign(node, free[index]));
        if (mode === 'space') createSpaceLayout(nodes, currentLinks)();
        if (mode === 'sphere') {
            for (const node of nodes) {
                const length = Math.hypot(node.x, node.y, node.z);
                const scale = length ? radius / length : 0;
                node.x *= scale;
                node.y *= scale;
                node.z = length ? node.z * scale : radius;
            }
        }
        nodes.forEach(({ x, y, z }, index) => {
            const node = data.nodes[index];
            Object.assign(node, { x, y, z, vx: 0, vy: 0, vz: 0 });
            if (node.fx != null) node.fx = x;
            if (node.fy != null) node.fy = y;
            if (node.fz != null) node.fz = z;
        });
        return mode === 'sphere' && nodes.length ? radius : 0;
    };
}
