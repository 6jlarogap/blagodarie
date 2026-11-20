const runtimeFields = new Set(['x', 'y', 'z', 'fx', 'fy', 'fz']);

function key(node) { return node && node.id != null ? String(node.id) : ''; }
function seed(node) {
    if (Number.isFinite(node.x) && Number.isFinite(node.y) && Number.isFinite(node.z)) return;
    let hash = 2166136261;
    for (const ch of String(node.id ?? node.uuid ?? '')) hash = Math.imul(hash ^ ch.charCodeAt(0), 16777619);
    const angle = (hash >>> 0) / 4294967296 * Math.PI * 2;
    const radius = 80 + Math.sqrt((hash >>> 0) % 10000) * 8;
    node.x = Math.cos(angle) * radius;
    node.y = Math.sin(angle) * radius;
    node.z = Math.sin(angle * 0.7) * radius;
}

export function mergeGraphNodes(current, incoming, viewer) {
    const nodes = current.slice();
    const byId = new Map(nodes.map(node => [key(node), node]).filter(([id]) => id));
    const byUuid = new Map(nodes.filter(node => node.uuid).map(node => [String(node.uuid), node]));
    const merge = (source, presentation = false) => {
        if (!source) return;
        let target = (key(source) && byId.get(key(source))) || (source.uuid && byUuid.get(String(source.uuid)));
        if (!target) {
            target = presentation ? { ...source } : source;
            seed(target);
            nodes.push(target);
        } else {
            for (const [field, value] of Object.entries(source)) {
                if (!runtimeFields.has(field) && !field.startsWith('__')) target[field] = value;
            }
        }
        if (!presentation) delete target.presentationOnly;
        if (key(target)) byId.set(key(target), target);
        if (target.uuid) byUuid.set(String(target.uuid), target);
    };
    if (viewer && !(key(viewer) && byId.has(key(viewer))) && !(viewer.uuid && byUuid.has(String(viewer.uuid)))) merge(viewer, true);
    incoming.forEach(node => { if (!node.presentationOnly) merge(node); });
    return nodes;
}

export function mergeGraphLinks(current, incoming, nodes) {
    const ids = new Set(nodes.map(key));
    const links = current.slice();
    const seen = new Map(links.map((link, index) => [linkKey(link), index]));
    for (const link of incoming) {
        const source = String(typeof link.source === 'object' ? link.source.id : link.source);
        const target = String(typeof link.target === 'object' ? link.target.id : link.target);
        if (!ids.has(source) || !ids.has(target)) continue;
        const k = linkKey(link);
        if (seen.has(k)) {
            const existing = links[seen.get(k)];
            for (const [field, value] of Object.entries(link)) {
                if (field !== 'attitude' && existing[field] == null && value != null) existing[field] = value;
            }
            continue;
        }
        seen.set(k, links.length);
        links.push(link);
    }
    return links;
}

function linkKey(link) {
    const source = String(typeof link.source === 'object' ? link.source.id : link.source);
    const target = String(typeof link.target === 'object' ? link.target.id : link.target);
    return `${source}>${target}:${link.is_child ? 'r' : ''}`;
}
