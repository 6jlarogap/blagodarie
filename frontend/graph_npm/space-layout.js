const axes = ['x', 'y', 'z'];
const padding = 195;
const singletonSteps = [0.6180339887498949, 0.4142135623730951, 0.7320508075688772];

function findRoot(entry) {
    while (entry.parent !== entry) {
        entry.parent = entry.parent.parent;
        entry = entry.parent;
    }
    return entry;
}

function endpointId(endpoint) {
    return endpoint !== null && typeof endpoint === 'object' ? endpoint.id : endpoint;
}

function readBounds(group) {
    group.min.fill(Infinity);
    group.max.fill(-Infinity);
    for (const node of group.nodes) {
        for (let i = 0; i < axes.length; i++) {
            const value = node[axes[i]];
            if (!Number.isFinite(value)) return false;
            group.min[i] = Math.min(group.min[i], value);
            group.max[i] = Math.max(group.max[i], value);
        }
    }
    return true;
}

export function createSpaceLayout(nodes, links = []) {
    const entries = new Map(nodes.map(node => {
        const entry = { node, size: 1 };
        entry.parent = entry;
        return [node.id, entry];
    }));

    for (const { source, target } of links) {
        const sourceEntry = entries.get(endpointId(source));
        const targetEntry = entries.get(endpointId(target));
        if (!sourceEntry || !targetEntry) continue;

        let left = findRoot(sourceEntry);
        let right = findRoot(targetEntry);
        if (left === right) continue;
        if (left.size < right.size) [left, right] = [right, left];
        right.parent = left;
        left.size += right.size;
    }

    const groupsByRoot = new Map();
    for (const entry of entries.values()) {
        const root = findRoot(entry);
        if (!groupsByRoot.has(root)) {
            groupsByRoot.set(root, {
                nodes: [],
                min: new Array(axes.length),
                max: new Array(axes.length),
            });
        }
        groupsByRoot.get(root).nodes.push(entry.node);
    }
    const groups = [...groupsByRoot.values()];
    const main = groups.reduce((largest, group) =>
        !largest || group.nodes.length > largest.nodes.length ? group : largest, null);

    return () => {
        if (groups.length < 2 || !readBounds(main)) return;
        for (let index = 0; index < groups.length; index++) {
            const group = groups[index];
            if (group === main || !readBounds(group)) continue;

            for (let i = 0; i < axes.length; i++) {
                const lower = main.min[i] - padding;
                const upper = main.max[i] + padding;
                const min = group.min[i];
                const max = group.max[i];
                if (min >= lower && max <= upper) continue;

                const axis = axes[i];
                if (group.nodes.length === 1) {
                    // Give displaced isolates distinct places inside the box.
                    const fraction = ((index + 1) * singletonSteps[i]) % 1;
                    group.nodes[0][axis] = lower + (upper - lower) * fraction;
                } else if (max - min > upper - lower) {
                    for (const node of group.nodes) {
                        const fraction = (node[axis] - min) / (max - min);
                        node[axis] = lower + (upper - lower) * fraction;
                    }
                } else {
                    const shift = min < lower ? lower - min : upper - max;
                    for (const node of group.nodes) node[axis] += shift;
                }
            }
        }
    };
}
