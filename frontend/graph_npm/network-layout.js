import { forceCenter, forceLink, forceManyBody, forceSimulation } from 'd3-force-3d';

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

    return () => {
        nodes.forEach(({ x, y, z }, index) => {
            const node = data.nodes[index];
            Object.assign(node, { x, y, z, vx: 0, vy: 0, vz: 0 });
            if (node.fx != null) node.fx = x;
            if (node.fy != null) node.fy = y;
            if (node.fz != null) node.fz = z;
        });
    };
}
