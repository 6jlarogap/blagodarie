export const PROFILE_NODE_SIZE = 50;
export const DEFAULT_NODE_SIZE = 25;

export function createPhotoTextureCache(loader) {
    const textures = new Map();
    return url => {
        if (!textures.has(url)) {
            textures.set(url, loader.loadAsync(url).catch(error => {
                textures.delete(url);
                throw error;
            }));
        }
        return textures.get(url);
    };
}

export function nodePhotoUrl(node) {
    if (node.photo) {
        if (typeof window !== 'undefined' && window.location) {
            const url = new URL(node.photo, window.location.href);
            if (window.location.hostname === '2.27.167.172' && url.origin === window.location.origin && url.pathname.startsWith('/thumb/')) {
                url.searchParams.set('v', 'ip-media-20261113');
                return url.href;
            }
        }
        return node.photo;
    }
    const gender = node.gender == 'm' || node.gender == 'f' ? node.gender : 'none';
    return `images/no-photo-gender-${gender}${node.is_dead ? '-dead' : ''}.jpg`;
}

function sameNodeIdentity(node, other) {
    if (!node || !other) return false;
    if (node.uuid && other.uuid) return node.uuid === other.uuid;
    return node.id != null && other.id != null && String(node.id) === String(other.id);
}

export function nodeSize(node, rootNode) {
    return sameNodeIdentity(node, rootNode) ? PROFILE_NODE_SIZE : DEFAULT_NODE_SIZE;
}
