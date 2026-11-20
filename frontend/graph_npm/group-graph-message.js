export function isGroupGraphMessage(event, parent, origin) {
    return event.origin === origin && event.source === parent && event.data &&
        event.data.type === 'group-graph-data' && event.data.data &&
        Array.isArray(event.data.data.nodes) && Array.isArray(event.data.data.links);
}

export function applyGroupGraphAccessibility(document) {
    const style = document.createElement('style');
    style.textContent = 'button, [role="button"] { min-width: 48px; min-height: 48px; }';
    document.head.appendChild(style);
}
