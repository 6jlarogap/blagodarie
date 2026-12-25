const TRUST = 1;
const KINSHIP = 2;
const trustColor = '#087f5b';
const kinshipColor = '#7134a6';
const nodeColors = ['#64748b', trustColor, kinshipColor];

export const networkNodeRadius = 4;

function linkMembership(link) {
    if (link.is_child !== true) return TRUST;
    return link.attitude != null ? KINSHIP | TRUST : KINSHIP;
}

export function networkLinkColor(link) {
    return linkMembership(link) & TRUST ? trustColor : kinshipColor;
}

export function networkMembership(links = []) {
    const membership = new Map();
    for (const link of links) {
        const mask = linkMembership(link);
        for (const endpoint of [link.source, link.target]) {
            const id = typeof endpoint === 'object' ? endpoint.id : endpoint;
            membership.set(id, (membership.get(id) || 0) | mask);
        }
    }
    return membership;
}

export function createNetworkNodes(THREE) {
    const geometry = new THREE.SphereGeometry(networkNodeRadius, 12, 8);
    const outline = new THREE.Color('#172554');
    const materials = [...nodeColors, '#d97706'].map(color => new THREE.ShaderMaterial({
        uniforms: { fill: { value: new THREE.Color(color) }, outline: { value: outline } },
        vertexShader: `
            varying vec3 viewNormal;
            varying vec3 viewPosition;
            void main() {
                vec4 positionInView = modelViewMatrix * vec4(position, 1.0);
                viewNormal = normalMatrix * normal;
                viewPosition = positionInView.xyz;
                gl_Position = projectionMatrix * positionInView;
            }
        `,
        fragmentShader: `
            uniform vec3 fill;
            uniform vec3 outline;
            varying vec3 viewNormal;
            varying vec3 viewPosition;
            void main() {
                float facing = dot(normalize(viewNormal), normalize(-viewPosition));
                gl_FragColor = vec4(mix(outline, fill, smoothstep(0.39, 0.53, facing)), 1.0);
                #include <colorspace_fragment>
            }
        `,
    }));
    const meshes = new WeakMap();
    const highlighted = new WeakSet();
    let membership = new Map();

    function material(node) {
        if (highlighted.has(node)) return materials[nodeColors.length];
        const mask = membership.get(node.id) || 0;
        return materials[mask & TRUST ? TRUST : mask];
    }

    return {
        draw(node) {
            const mesh = new THREE.Mesh(geometry, material(node));
            meshes.set(node, mesh);
            return mesh;
        },
        update(data) {
            membership = networkMembership(data.links);
            for (const node of data.nodes) {
                const mesh = meshes.get(node);
                if (mesh) mesh.material = material(node);
            }
        },
        highlight(node, selected) {
            if (!node) return;
            if (selected) highlighted.add(node);
            else highlighted.delete(node);
            const mesh = meshes.get(node);
            if (mesh) mesh.material = material(node);
        },
        dispose() {
            geometry.dispose();
            for (const material of materials) material.dispose();
        },
    };
}
