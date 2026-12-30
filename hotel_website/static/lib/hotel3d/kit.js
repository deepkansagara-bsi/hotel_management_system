// Shared 3D toolkit of the hotel website: one look, one running stage at a time.
import * as THREE from '../three/three.module.min.js';
import { createPainter } from './surfaces.js';

export { THREE };
export const PALETTE = {
    night: 0x0e1440, navy: 0x191c58, plum: 0x714b68, coral: 0xc2476f, gold: 0xffc27a, lilac: 0xefe6f1, teal: 0x1f7a7a,
    plaster: 0xe9e1dc, ivory: 0xf1e7d8, honey: 0xd9b27c, walnut: 0x5a3322, rosewood: 0x4a1d14, oak: 0x9a6a43, brass: 0xd8b068, marble: 0xe8e2df, leaf: 0x3d6b45, lamp: 0xffd9a0,
};
const lerp = THREE.MathUtils.lerp, clamp = THREE.MathUtils.clamp, V = (x, y, z) => new THREE.Vector3(x, y, z);
const ease = (k) => k < .5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2;
const GLOW = 12, LIGHT = 0xffecd8, WARM = 0xffb673; // largest baked light value; light that falls on things (so that marble and linen stay ivory); glow of the lanterns

export const can3D = () => {
    if (matchMedia('(prefers-reduced-motion: reduce)').matches || navigator.connection?.saveData) return false;
    const gl = document.createElement('canvas').getContext('webgl2');
    gl?.getExtension('WEBGL_lose_context')?.loseContext();
    return Boolean(gl);
};
/** Seeded: every visit looks the same. */
export const random = (seed) => () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };

// ---------------------------------------------------------------- light
// Every material also reads light that was worked out per vertex (kit.bake): dozens of lanterns cost nothing while drawing.
// ``bake`` = light colour + shade from near surfaces, ``bakeDir`` = where most of it comes from, so relief and gloss still react.
const swap = (code, chunk, more) => code.replace(`#include <${chunk}>`, `#include <${chunk}>\n${more}`);
function receiveLight(shader) {
    shader.uniforms.uSheen = { value: this.userData.sheen || 0 };
    Object.assign(shader.uniforms, this.userData.uniforms);
    shader.vertexShader = swap(swap(shader.vertexShader, 'common', 'attribute vec4 bake; attribute vec3 bakeDir; varying vec4 vBake; varying vec3 vBakeDir, vPlace;'),
        'project_vertex', `vBake = vec4(bake.rgb * bake.rgb * ${GLOW}. * PI, bake.a); vBakeDir = mat3(viewMatrix) * bakeDir; vec4 place = vec4(transformed, 1.);
        #ifdef USE_INSTANCING
            place = instanceMatrix * place;
        #endif
        vPlace = (modelMatrix * place).xyz;`);
    shader.fragmentShader = swap(swap(swap(swap(swap(shader.fragmentShader, 'common', `varying vec4 vBake; varying vec3 vBakeDir, vPlace; uniform float uSheen, lampLight;
        #ifdef MIRROR
            uniform sampler2D tMirror; uniform mat4 mirrorMatrix; uniform float mirrorOn;
        #endif
        #ifdef RIPPLE
            uniform float time;
            float swell(vec2 p, vec2 way, float speed){ return cos(dot(p, way) + time * speed); }
        #endif`), 'normal_fragment_maps', `
        #ifdef RIPPLE
            float calm = 1. / (1. + dot(vPlace - cameraPosition, vPlace - cameraPosition) * .008); vec2 pond = vPlace.xz + .3 * sin(vPlace.zx * 1.3 + time * vec2(.31, .23));
            vec2 slope = vec2(.8, .6) * swell(pond, vec2(4., 3.), 1.2) + vec2(-.4, .7) * swell(pond, vec2(-4.3, 7.4), -1.7) + vec2(.5, -.3) * swell(pond, vec2(12.6, -7.5), 2.3);
            vec3 ripple = normalize(vec3(slope * calm * .02, 1.).xzy); normal = normalize(mat3(viewMatrix) * ripple);
        #endif`), 'lights_fragment_maps', `{
            float aim = length(vBakeDir), facing; vec3 dir = vBakeDir / max(aim, .001); facing = dot(geometryNormal, dir);
            #ifdef USE_INSTANCING
                vec3 glow = lampLight * vBake.rgb * max(.12, .75 + aim * facing);
            #else
                vec3 glow = lampLight * vBake.rgb * max(.2, 1. + 1.5 * aim * (facing - dot(nonPerturbedNormal, dir)));
            #endif
            float rim = 1. - saturate(dot(geometryNormal, geometryViewDir));
            irradiance += glow * (1. + uSheen * rim * rim * 3.); iblIrradiance *= vBake.a * (1. + uSheen * rim * rim * 3.); radiance *= mix(1., vBake.a, .75);
            reflectedLight.directSpecular += glow * aim * .4 * saturate(facing) * BRDF_GGX(dir, geometryViewDir, geometryNormal, material);
            #ifdef MIRROR
                #ifdef RIPPLE
                    vec4 at = mirrorMatrix * vec4(vPlace + reflect(normalize(vPlace - cameraPosition), ripple) * 6., 1.); vec2 spot = at.xy / max(at.w, .001);
                #else
                    vec4 at = mirrorMatrix * vec4(vPlace, 1.); vec2 spot = at.xy / max(at.w, .001) + (geometryNormal - nonPerturbedNormal).xy * .05;
                #endif
                if (mirrorOn > .5) radiance = textureLod(tMirror, spot, material.roughness * 13.).rgb * 1.5;
            #endif
        }`), 'emissivemap_fragment', `
        #ifdef BACKLIT
            totalEmissiveRadiance *= diffuseColor.rgb;
        #endif
        #ifdef CORE
            totalEmissiveRadiance *= mix(.28, 1.25, pow(saturate(dot(normalize(vNormal), normalize(vViewPosition))), 1.6));
        #endif`), 'aomap_fragment', `
        #ifdef CLEAR // clear in the middle, bright at the edges and where a lamp is caught
            reflectedLight.directDiffuse *= .18; reflectedLight.indirectDiffuse *= .18;
            float clear = 1. - abs(dot(geometryNormal, geometryViewDir)); vec3 glint = reflectedLight.directSpecular + reflectedLight.indirectSpecular;
            diffuseColor.a = saturate(diffuseColor.a * mix(.16, 1., pow(clear, 1.9)) + max(glint.r, max(glint.g, glint.b)) * .8);
        #endif`);
}

/** Everything a set needs: materials by name, geometry helpers, the batcher and the light baker. Shared by all sets of one stage. */
export function createKit({ renderer, small = innerWidth < 768 } = {}) {
    const painter = createPainter(renderer, small ? .5 : 1), mats = {}, canvases = [], seg = (n) => small ? Math.max(6, Math.round(n * .6)) : n;
    const mirror = { tMirror: { value: null }, mirrorMatrix: { value: new THREE.Matrix4() }, mirrorOn: { value: 0 }, time: { value: 0 } }, lampLight = { value: 1 }; // how much the baked lamps give: less by day
    let fade;

    // ---- materials. A recipe from surfaces.js is painted when a set first asks for the material
    const material = (name, options = {}, skin) => {
        if (mats[name]) return mats[name];
        const { sheen, core, backlit, clear, mirrored, ripple, glow, shade, ...rest } = options, mat = mats[name] = new THREE.MeshStandardMaterial({ name, ...rest });
        if (skin) { Object.assign(mat, painter.paint(...skin)); if (glow) { mat.emissiveMap = mat.map; mat.map = null; mat.emissive.set(0xffffff); mat.emissiveIntensity = glow; } }
        mat.userData = { sheen, shade, uniforms: { lampLight, ...(mirrored && mirror) } };
        mat.defines = { ...mat.defines, ...(core && { CORE: 1 }), ...(backlit && { BACKLIT: 1 }), ...(clear && { CLEAR: 1 }), ...(mirrored && { MIRROR: 1 }), ...(ripple && { RIPPLE: 1 }) };
        mat.onBeforeCompile = receiveLight;
        return mat;
    };
    const stone = (name, A, B, C, options) => material(name, { roughness: 1, shade: true, ...options }, ['marble', { A, B, C, size: 1024, orm: true, repeat: .45 }]);
    const wood = (name, A, B, options) => material(name, { roughness: 1, ...options }, ['wood', { A, B, bump: .5, orm: true, repeat: [1.1, .6] }]);
    const mat = {}, MATERIALS = {
        plaster: () => material('plaster', { roughness: .92, shade: true }, ['plaster', { A: PALETTE.plaster, bump: .6, repeat: .5 }]),
        ivory: () => material('ivory', { roughness: .8, shade: true }, ['plaster', { A: 0xf0ebe2, bump: .35, repeat: .5 }]),
        navy: () => material('navy', { color: PALETTE.navy, roughness: .7, shade: true }),
        plum: () => material('plum', { color: PALETTE.plum, roughness: .8, shade: true }),
        walnut: () => wood('walnut', 0x3c2013, 0x69402a), rosewood: () => wood('rosewood', 0x33110a, 0x5c2415), teak: () => wood('teak', 0x6b4022, 0xa9713f),
        floor: () => material('floor', { roughness: 1, mirrored: true, shade: true }, ['parquet', { A: 0x4a2413, B: 0x9a5d33, size: 1024, bump: .25, orm: true, repeat: .4 }]),
        hall: () => material('hall', { roughness: 1, metalness: 1, mirrored: true, shade: true }, ['hall', { A: 0xf0ece5, B: 0xdbd4c9, C: 0x95897b, D: 0x10163f, size: 1024, orm: true, repeat: .42 }]),
        marble: () => stone('marble', 0xf1eeea, 0xdad5ce, 0x8d857c), honey: () => stone('honey', 0xd8b281, 0xc2945c, 0x7e5430), black: () => stone('black', 0x0d0c14, 0x1c1a28, 0xb9a98c), blue: () => stone('blue', 0x0f1742, 0x1c2862, 0xcaa46a),
        onyx: () => material('onyx', { color: 0x2a1a0c, roughness: .12, glow: 1.05 }, ['onyx', { A: 0xf7bf74, B: 0xcf7a30, C: 0x6a2a10, size: 1024, repeat: .55 }]),
        backlight: () => material('backlight', { color: 0x000000, glow: .62 }, ['onyx', { A: 0xffb25e, B: 0xe07f2e, C: 0xa04a18, size: 256, repeat: .3 }]),
        brass: () => material('brass', { color: PALETTE.brass, roughness: .24, metalness: 1 }), bronze: () => material('bronze', { color: 0x6b4a2a, roughness: .42, metalness: 1 }),
        gilt: () => material('gilt', { color: 0xffffff, roughness: 1, metalness: 1 }, ['relief', { A: 0x9a6a2c, B: 0xeec07a, K: 1, bump: 1.6, orm: true, repeat: 1.6 }]),
        carved: () => material('carved', { roughness: 1 }, ['relief', { A: 0x2a0f09, B: 0x7a3a22, bump: 1.8, orm: true, repeat: 1.8 }]),
        stucco: () => material('stucco', { roughness: .85 }, ['relief', { A: 0xd6cfc5, B: 0xf3efe8, bump: 1.3, repeat: 1.4 }]),
        jali: () => material('jali', { roughness: .45, alphaTest: .5, side: THREE.DoubleSide }, ['jali', { A: 0x3a150d, B: 0x8a4228, size: 512, bump: 2.6, repeat: 2.2 }]),
        screen: () => material('screen', { roughness: .3, metalness: .9, alphaTest: .5, side: THREE.DoubleSide }, ['jali', { A: 0xc08a3c, B: 0xf5ca7e, size: 512, bump: 2, repeat: 3 }]),
        cane: () => material('cane', { roughness: .6, alphaTest: .45, side: THREE.DoubleSide }, ['cane', { A: 0xe2bd82, bump: 1, repeat: 7 }]),
        azulejo: () => material('azulejo', { roughness: 1, shade: true }, ['azulejo', { A: 0xf4efe6, B: 0x1c3f94, C: 0xe0a93c, K: 1, size: 1024, bump: .8, orm: true, repeat: 2.5 }]),
        shell: () => material('shell', { color: 0x584a40, roughness: .25, glow: .6 }, ['shell', { A: 0xffcf98, B: 0xf09a86, C: 0x160a06, bump: .6, repeat: 1.15 }]),
        pearl: () => material('pearl', { color: 0x6a5140, roughness: .2, core: true, glow: 1.35, side: THREE.DoubleSide }, ['shell', { A: 0xffbd7c, B: 0xff9a58, C: 0x4a200a, size: 256, repeat: [2, 1] }]),
        roof: () => material('roof', { roughness: .85 }, ['roof', { A: 0x8a3a24, B: 0xc46a42, bump: 2.4, repeat: .5 }]),
        velvet: () => kit.velvet(PALETTE.coral), linen: () => kit.linen(0xf2f0ec),
        carpet: () => material('carpet', { roughness: 1, sheen: .4, shade: true }, ['silk', { A: 0x2a2352, B: 0x3d3470, bump: .6, repeat: 1 }]),
        leaf: () => material('leaf', { color: 0xffffff, roughness: .6, side: THREE.DoubleSide, vertexColors: true, sheen: .5 }),
        petal: () => material('petal', { color: 0xffffff, roughness: .7, side: THREE.DoubleSide, vertexColors: true, sheen: .6 }),
        dark: () => material('dark', { color: 0x15122a, roughness: .6 }), soil: () => material('soil', { color: 0x1c120c, roughness: 1 }),
        lamp: () => material('lamp', { color: PALETTE.lamp, emissive: 0xffc487, emissiveIntensity: 3 }),
        cove: () => material('cove', { color: 0x000000, emissive: 0xffb873, emissiveIntensity: 2.2 }),
        silkShade: () => material('silkShade', { color: 0x7a5a3c, roughness: .9, emissive: 0xffa95c, emissiveIntensity: .8, core: true, side: THREE.DoubleSide }),
        glass: () => material('glass', { color: 0xdfe4ff, roughness: .04, metalness: .2, transparent: true, opacity: .2, depthWrite: false }),
        crystal: () => material('crystal', { color: 0xe4ebf2, roughness: .03, transparent: true, opacity: .7, depthWrite: false, side: THREE.DoubleSide, clear: true }),
        bottle: () => material('bottle', { color: 0xffffff, roughness: .05, metalness: .1, vertexColors: true, emissive: 0xffffff, emissiveIntensity: .35, backlit: true }),
        label: () => material('label', { color: 0xbfa877, roughness: .8 }),
        white: () => material('white', { color: 0xf7f2ea, roughness: .16 }),
        bathwater: () => material('bathwater', { color: 0x9ccfcb, roughness: .04 }),
        water: () => material('water', { color: 0x050a1c, roughness: .05, metalness: .1, mirrored: true, ripple: !small }), lawn: () => material('lawn', { color: 0x1b3322, roughness: 1, shade: true }),
    };
    for (const name of Object.keys(MATERIALS)) Object.defineProperty(mat, name, { enumerable: true, get: () => mats[name] || MATERIALS[name]() });

    const SHY = new Set(['brass', 'gilt', 'leaf', 'petal', 'glass', 'crystal', 'bronze', 'screen', 'cane', 'soil', 'white', 'bottle', 'label', 'bark', 'hull']); // too fine to see in the blurred floor mirror

    // ---- geometry
    const size2 = (g) => new THREE.Float32BufferAttribute(g, 2);
    const merge = (list) => {
        const names = ['position', 'normal', 'uv', ...(list.some((g) => g.attributes.color) ? ['color'] : [])], out = new THREE.BufferGeometry(), count = list.reduce((n, g) => n + g.attributes.position.count, 0);
        for (const name of names) {
            const width = list.find((g) => g.attributes[name]).attributes[name].itemSize, data = new Float32Array(count * width).fill(name === 'color' ? 1 : 0); let at = 0;
            for (const g of list) { if (g.attributes[name]) data.set(g.attributes[name].array, at); at += g.attributes.position.count * width; }
            out.setAttribute(name, new THREE.BufferAttribute(data, width));
        }
        const index = new Uint32Array(list.reduce((n, g) => n + (g.index || g.attributes.position).count, 0)); let at = 0, base = 0;
        for (const g of list) { const own = g.index?.array, n = (g.index || g.attributes.position).count; for (let i = 0; i < n; i++) index[at + i] = base + (own ? own[i] : i); at += n; base += g.attributes.position.count; }
        out.setIndex(new THREE.BufferAttribute(index, 1));
        return out;
    };
    /** Surface from a function (u, v) => [x, y, z]; ``loop`` joins the ends of u. UV in metres: [across, along]. */
    const sheet = (nu, nv, at, [su, sv] = [1, 1], loop = false) => {
        const pos = [], uv = [], index = [], w = nu + 1;
        for (let j = 0; j <= nv; j++) for (let i = 0; i <= nu; i++) { pos.push(...at(i / nu, j / nv)); uv.push(i / nu * su, j / nv * sv); }
        for (let j = 0; j < nv; j++) for (let i = 0; i < nu; i++) { const a = j * w + i; index.push(a, a + 1, a + w, a + 1, a + w + 1, a + w); }
        const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3)); g.setAttribute('uv', size2(uv)); g.setIndex(index); g.computeVertexNormals();
        if (loop) { const n = g.attributes.normal; for (let j = 0; j <= nv; j++) { const a = j * w, b = a + nu, v = V(n.getX(a) + n.getX(b), n.getY(a) + n.getY(b), n.getZ(a) + n.getZ(b)).normalize(); n.setXYZ(a, ...v); n.setXYZ(b, ...v); } }
        return g;
    };
    const UP = V(0, 1, 0), smallBox = small ? 1.4 : .7;
    const kit = {
        small, mat, material, sheet, merge, seg, mirror, lampLight,
        /** Fabrics in any colour. */
        velvet: (color) => material(`velvet${color}`, { roughness: .8, sheen: 1 }, ['velvet', { A: color, size: 256, bump: .5, repeat: 1.5 }]),
        linen: (color) => material(`linen${color}`, { roughness: .95, sheen: .25 }, ['linen', { A: color, size: 256, bump: .9, repeat: 2.5 }]),
        silk: (A, B, repeat = 1.6) => material(`silk${A}-${B}`, { roughness: 1, sheen: .7, shade: true, side: THREE.DoubleSide }, ['silk', { A, B, bump: .7, orm: true, repeat }]),
        rug: (A, B, C, D) => material(`rug${A}-${B}`, { roughness: 1, sheen: .35, shade: true }, ['rug', { A, B, C, D, size: 1024, bump: .5, clamp: true }]),
        tiles: (B, C, K = 1) => material(`tiles${B}`, { roughness: 1, shade: true }, ['azulejo', { A: 0xf4efe6, B, C, K, size: 512, bump: .8, orm: true, repeat: 2.5 }]),
        medallion: () => material('medallion', { roughness: 1, metalness: 1, mirrored: true, shade: true, transparent: true, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2 }, ['medallion', { A: 0xf1ede6, B: 0xdcd5ca, C: 0x95897b, D: 0x10163f, size: small ? 1024 : 2048, orm: true, clamp: true }]),
        /** Looking glass. stage.reflect(name, from, box) fills it with the room around it; while it is ``on``, ``live`` is the part ``rect`` (of its own plane: middle, side) as it is now. */
        lookingGlass: (name) => mats[`glass-${name}`] ??= new THREE.ShaderMaterial({
            uniforms: { view: { value: null }, from: { value: V() }, low: { value: V() }, high: { value: V() }, live: { value: null }, on: { value: 0 }, middle: { value: V() }, side: { value: V() }, rect: { value: new THREE.Vector4() }, share: { value: new THREE.Vector2(1, 1) } },
            vertexShader: 'varying vec3 w, n; void main(){ vec4 p = modelMatrix * vec4(position, 1.); w = p.xyz; n = mat3(modelMatrix) * normal; gl_Position = projectionMatrix * viewMatrix * p; }',
            fragmentShader: `varying vec3 w, n; uniform samplerCube view; uniform sampler2D live; uniform vec3 from, low, high, middle, side; uniform vec4 rect; uniform vec2 share; uniform float on; void main(){ vec3 d = reflect(normalize(w - cameraPosition), normalize(n)), far = max((low - w) / d, (high - w) / d); vec3 at = w + d * min(far.x, min(far.y, far.z)) - from;
                vec2 p = (vec2(dot(w - middle, side), w.y - middle.y) - rect.xy) / (rect.zw - rect.xy); vec3 seen = textureCube(view, vec3(-at.x, at.yz)).rgb; if (on > 0.) seen = mix(seen, texture2D(live, clamp(p, .002, .998) * share).rgb, on);
                gl_FragColor = vec4(seen * vec3(.95, .93, .9), 1.);\n#include <tonemapping_fragment>\n#include <colorspace_fragment>\n }`,
        }),
        /** Picture drawn with the canvas: ``draw(g, size)``. */
        texture(size, draw, { repeat = 1, srgb = true, height = size } = {}) {
            const canvas = Object.assign(document.createElement('canvas'), { width: size, height });
            draw(canvas.getContext('2d'), size, random(size * 7 + 11));
            const map = new THREE.CanvasTexture(canvas); map.wrapS = map.wrapT = THREE.RepeatWrapping; map.repeat.setScalar(repeat); map.anisotropy = 8; if (srgb) map.colorSpace = THREE.SRGBColorSpace;
            canvases.push(map);
            return map;
        },
        /** Placement: position, turn around Y, scale (number or [x, y, z]). */
        at: (x, y, z, turn = 0, scale = 1) => new THREE.Matrix4().compose(V(x, y, z), new THREE.Quaternion().setFromAxisAngle(UP, turn), [].concat(scale).length > 1 ? V(...scale) : V(scale, scale, scale)),
        /** Box from ranges, with UVs in metres so every texture keeps its scale. Long sides are cut up so that baked light can vary. */
        box(x0, x1, y0, y1, z0, z1, step = smallBox) {
            const w = Math.abs(x1 - x0), h = Math.abs(y1 - y0), d = Math.abs(z1 - z0), [a, b, c] = [w, h, d].map((n) => n > 1.2 ? Math.ceil(n / step) : 1), g = new THREE.BoxGeometry(w, h, d, a, b, c);
            const uv = g.attributes.uv, span = [[d, h], [d, h], [w, d], [w, d], [w, h], [w, h]], sides = [[c, b], [c, b], [a, c], [a, c], [a, b], [a, b]]; let i = 0;
            sides.forEach(([p, q], side) => { for (const end = i + (p + 1) * (q + 1); i < end; i++) uv.setXY(i, uv.getX(i) * span[side][0], uv.getY(i) * span[side][1]); });
            return g.translate((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2);
        },
        /** Soft-edged box for cushions, mattresses and upholstery; ``puff`` swells its sides. */
        soft(x0, x1, y0, y1, z0, z1, radius = .06, puff = 0) {
            const half = [Math.abs(x1 - x0) / 2, Math.abs(y1 - y0) / 2, Math.abs(z1 - z0) / 2], r = Math.min(radius, ...half), flat = half.map((h) => h - r), n = puff ? 8 : 6;
            const g = new THREE.BoxGeometry(2, 2, 2, n, n, n), p = g.attributes.position, m = g.attributes.normal, uv = g.attributes.uv;
            // Rows: edge, middle of the rounding, end of the rounding, (halfway), centre
            const place = (t, k) => { const s = Math.sign(t), row = Math.round((1 - Math.abs(t)) * n / 2); return s * (row === n / 2 ? 0 : row === 3 ? flat[k] * .5 : half[k] - r * [0, .45, 1][row]); };
            for (let i = 0; i < p.count; i++) {
                const raw = [p.getX(i), p.getY(i), p.getZ(i)], own = [m.getX(i), m.getY(i), m.getZ(i)], out = raw.map(place), core = out.map((v, k) => clamp(v, -flat[k], flat[k])), dir = V(...out.map((v, k) => v - core[k]));
                if (dir.lengthSq() < 1e-12) dir.set(...own); dir.normalize();
                const swell = puff && own.map((o, k) => o * puff * out.reduce((f, v, q) => q === k ? f : f * Math.max(0, 1 - (v / half[q]) ** 2), 1));
                p.setXYZ(i, ...core.map((v, k) => v + dir.getComponent(k) * r + (swell ? swell[k] : 0))); m.setXYZ(i, ...dir);
                uv.setXY(i, Math.abs(own[0]) > .5 ? out[2] : out[0], Math.abs(own[1]) > .5 ? out[2] : out[1]);
            }
            if (puff) { g.computeVertexNormals(); weld(g); }
            return g.translate((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2);
        },
        cylinder(x, y0, y1, z, r, top = r, segments = seg(24)) { const g = new THREE.CylinderGeometry(top, r, y1 - y0, segments), uv = g.attributes.uv; for (let i = 0; i < (segments + 1) * 2; i++) uv.setXY(i, uv.getX(i) * r * 6.28, uv.getY(i) * (y1 - y0)); return g.translate(x, (y0 + y1) / 2, z); },
        sphere: (x, y, z, r, segments = seg(20)) => new THREE.SphereGeometry(r, segments, segments * .7 | 0).translate(x, y, z),
        /** Turned profile: [[radius, height], …]; ``round``: bend it into a smooth curve of so many steps. */
        lathe(x, y, z, profile, segments = seg(28), round = 0) {
            let points = profile.map(([r, h]) => new THREE.Vector2(r, h)); if (round) points = new THREE.SplineCurve(points).getPoints(round).map((p) => p.setX(Math.max(0, p.x)));
            if (points.reduce((sum, p, i) => sum + (i ? points[i - 1].x * p.y - p.x * points[i - 1].y : 0), 0) < 0) points.reverse(); // outside stays outside
            return new THREE.LatheGeometry(points, segments).translate(x, y, z);
        },
        ring: (x, y, z, r, thick, segments = seg(24), flat = true) => { const g = new THREE.TorusGeometry(r, thick, thick > .03 ? 8 : 5, segments); if (flat) g.rotateX(Math.PI / 2); return g.translate(x, y, z); },
        tube: (points, r, segments = seg(points.length * 4), sides = r > .02 ? seg(7) : 4) => new THREE.TubeGeometry(new THREE.CatmullRomCurve3(points.map((p) => V(...p))), segments, r, sides),
        /** Moulding: carries a profile [[out, up], …] along a path in the plane with the given normal. Corners are mitred. */
        sweep(profile, path, normal = [0, 0, 1], closed = false) {
            const pts = path.map((p) => V(...p)), n = V(...normal).normalize(), count = pts.length, list = [], frames = pts.map((p, i) => {
                const before = closed || i ? p.clone().sub(pts[(i - 1 + count) % count]).normalize() : null, after = closed || i < count - 1 ? pts[(i + 1) % count].clone().sub(p).normalize() : null, t = (before || after).clone().add(after || before).normalize();
                const side = V(0, 0, 0).crossVectors(n, t).normalize(), cos = Math.max(.35, t.dot(after || before)); return { p, side: side.multiplyScalar(1 / cos), sharp: cos < .97 };
            });
            const runs = []; let run = [frames[0]]; // a sharp corner starts a new piece, so its edge stays crisp
            for (let i = 1; i < count + (closed ? 1 : 0); i++) { const f = frames[i % count]; run.push(f); if (f.sharp && i < count + (closed ? 0 : -1)) { runs.push(run); run = [f]; } }
            if (run.length > 1) runs.push(run);
            for (const r of runs) for (let k = 0; k < profile.length - 1; k++) {
                const a = profile[k], b = profile[k + 1];
                list.push(sheet(r.length - 1, 1, (u, v) => { const f = r[Math.round(u * (r.length - 1))], o = lerp(a[0], b[0], v), h = lerp(a[1], b[1], v); return f.p.clone().addScaledVector(f.side, o).addScaledVector(n, h).toArray(); }, [r.length * .2, Math.hypot(b[0] - a[0], b[1] - a[1])]));
            }
            return merge(list);
        },
        /** Moulding around a rectangle on a wall that faces +Z. */
        frame: (x0, x1, y0, y1, z, profile) => kit.sweep(profile, [[x0, y0, z], [x0, y1, z], [x1, y1, z], [x1, y0, z]], [0, 0, 1], true),
        /** Collects geometry per material and turns it into one mesh each: few draw calls. */
        batch() {
            const parts = new Map(), one = (mat, mesh, { cast = true, receive = true, reflect }) => {
                mesh.castShadow = cast && !mat.transparent && !mat.emissiveMap && !(mat.emissiveIntensity > 1); mesh.receiveShadow = receive && !mat.emissiveMap;
                if (reflect ?? !SHY.has(mat.name)) mesh.layers.enable(1); if (mat.transparent) mesh.renderOrder = 2; return mesh;
            };
            return {
                parts,
                add(mat, ...geometries) { if (!parts.has(mat)) parts.set(mat, []); parts.get(mat).push(...geometries.flat()); return this; },
                /** Adds copies of another batch (a piece of furniture) at the given placements. */
                put(other, ...places) { for (const [mat, list] of other.parts) { const whole = merge(list); for (const m of places) this.add(mat, whole.clone().applyMatrix4(m)); } return this; },
                build(options = {}) {
                    const group = new THREE.Group();
                    for (const [mat, list] of parts) { group.add(one(mat, new THREE.Mesh(merge(list), mat), options)); list.forEach((g) => g.dispose()); }
                    return group;
                },
                /** The whole batch many times over, one draw call per material. ``tint(i)`` colours each copy. */
                scatter(places, options = {}) {
                    const group = new THREE.Group();
                    for (const [mat, list] of parts) {
                        const mesh = one(mat, new THREE.InstancedMesh(merge(list), mat, places.length), options); places.forEach((m, i) => mesh.setMatrixAt(i, m));
                        if (options.tint && (!options.tinted || options.tinted === mat)) places.forEach((m, i) => mesh.setColorAt(i, new THREE.Color(options.tint(i))));
                        group.add(mesh); list.forEach((g) => g.dispose());
                    }
                    return group;
                },
            };
        },
        /** Soft light pools and contact shadows, all in two draw calls. ``face``: the way the surface looks ('y', 'x', '-x', 'z', '-z'). */
        pools() {
            const quads = { dark: [], light: [] }, put = (kind) => (x, y, z, w, d, power = .5, color = kind === 'dark' ? 0 : WARM, face = 'y', turn = 0) => {
                const g = new THREE.PlaneGeometry(w, d), c = new THREE.Color(color); if (kind === 'light') c.multiplyScalar(power);
                if (face === 'y') g.rotateX(-Math.PI / 2).rotateY(turn); else if (face !== 'z') g.rotateY({ x: 1, '-x': -1, '-z': 2 }[face] * Math.PI / 2);
                g.setAttribute('color', new THREE.Float32BufferAttribute([0, 1, 2, 3].flatMap(() => kind === 'dark' ? [c.r, c.g, c.b, power] : [c.r, c.g, c.b, 1]), 4));
                quads[kind].push(g.translate(x, y, z)); return api;
            }, api = {
                dark: put('dark'), light: put('light'),
                build() {
                    const group = new THREE.Group(); fade ??= kit.texture(128, (g, s) => { const f = g.createRadialGradient(s / 2, s / 2, 0, s / 2, s / 2, s / 2); for (let i = 0; i <= 10; i++) f.addColorStop(i / 10, `rgba(255,255,255,${(1 - i / 10) ** 2 * (1 + .9 * i / 10)})`); g.fillStyle = f; g.fillRect(0, 0, s, s); });
                    for (const kind of ['dark', 'light']) if (quads[kind].length) {
                        const g = merge(quads[kind]);
                        const mesh = new THREE.Mesh(g, new THREE.MeshBasicMaterial({ map: fade, vertexColors: true, transparent: true, depthWrite: false, blending: kind === 'light' ? THREE.AdditiveBlending : THREE.NormalBlending, polygonOffset: true, polygonOffsetFactor: -3, polygonOffsetUnits: -3 }));
                        mesh.renderOrder = 1; group.add(mesh);
                    }
                    return group;
                },
            };
            return api;
        },
        pool: (x, y, z, width, depth, color = 0, opacity = .5) => { const p = kit.pools(); return (color ? p.light(x, y, z, width, depth, opacity, color) : p.dark(x, y, z, width, depth, opacity)).build(); },
        /** Text on a sign, a door number or a screen. ``deep`` stacks it into raised metal letters. */
        label(text, height, { color = '#ffe6bf', font = "600 120px 'Space Grotesk', sans-serif", glow = 0, deep = 0, spacing = 0 } = {}) {
            const canvas = document.createElement('canvas'), g = canvas.getContext('2d'), set = () => { g.font = font; g.letterSpacing = `${spacing}px`; };
            set(); canvas.width = Math.ceil(g.measureText(text).width) + 40; canvas.height = 170;
            set(); g.fillStyle = color; g.textBaseline = 'middle'; g.shadowColor = color; g.shadowBlur = glow; g.fillText(text, 20, 90);
            const face = new THREE.CanvasTexture(canvas), plane = () => new THREE.PlaneGeometry(height * canvas.width / canvas.height, height); face.colorSpace = THREE.SRGBColorSpace; face.anisotropy = 8; canvases.push(face);
            if (!deep) return new THREE.Mesh(plane(), new THREE.MeshBasicMaterial({ map: face, transparent: true, toneMapped: false, depthWrite: false }));
            const metal = new THREE.MeshStandardMaterial({ map: face, alphaTest: .35, metalness: 1, roughness: .25, emissive: 0xffb45c, emissiveMap: face, emissiveIntensity: .22 });
            return new THREE.Mesh(merge([0, .25, .5, .75, 1].map((k) => plane().translate(0, 0, deep * k))), metal);
        },
        /**
         * Works out the light of a set once, per vertex. lights: {at: [x, y, z], power, color, range}; ambient: {up, down, side} colours
         * (light falling on faces that look up, down, sideways); rooms / blocks: [x0, x1, y0, y1, z0, z1] boxes that shade their corners
         * and the floor around them, blocks also stop light. env: share of the surroundings' light that gets there.
         */
        bake(group, { lights = [], ambient = {}, rooms = [], blocks = [], shade = 1, env = 1 }) {
            const L = lights.map(({ at, power = 1, color = LIGHT, range = 7 }) => { const c = new THREE.Color(color).multiplyScalar(power); return [...at, c.r, c.g, c.b, range * range]; }), [up, down, side] = ['up', 'down', 'side'].map((k) => new THREE.Color(ambient[k] ?? 0x000000).toArray());
            const blocked = (p, l) => blocks.some((b) => { let t0 = .02, t1 = .96; for (let k = 0; k < 3; k++) { const o = p[k], d = l[k] - o; if (Math.abs(d) < 1e-5) { if (o < b[k * 2] || o > b[k * 2 + 1]) return false; } else { const a = (b[k * 2] - o) / d, c = (b[k * 2 + 1] - o) / d; t0 = Math.max(t0, Math.min(a, c)); t1 = Math.min(t1, Math.max(a, c)); if (t0 > t1) return false; } } return true; });
            const out = { c: [0, 0, 0], d: [0, 0, 0], a: 1 }, p = [0, 0, 0], n = [0, 0, 0];
            const light = (facing, stops) => {
                const { c, d } = out, uy = n[1] > 0 ? n[1] * n[1] : 0, dy = n[1] < 0 ? n[1] * n[1] : 0, s = 1 - uy - dy; d[0] = d[1] = d[2] = 0;
                for (let k = 0; k < 3; k++) c[k] = facing ? up[k] * uy + down[k] * dy + side[k] * s : (up[k] + down[k] + side[k] * 2) / 4;
                for (const l of L) {
                    const x = l[0] - p[0], y = l[1] - p[1], z = l[2] - p[2], q = x * x + y * y + z * z; if (q > l[6]) continue;
                    const r = Math.sqrt(q) || 1, win = 1 - q * q / (l[6] * l[6]), nl = facing ? Math.max(0, (n[0] * x + n[1] * y + n[2] * z) / r * .85 + .15) : .6; if (!nl || (stops && blocked(p, l))) continue;
                    const e = nl * win * win / (q + .12); c[0] += l[3] * e; c[1] += l[4] * e; c[2] += l[5] * e; const w = e * (l[3] + l[4] + l[5]) / r; d[0] += x * w; d[1] += y * w; d[2] += z * w;
                }
                const total = c[0] + c[1] + c[2], len = Math.hypot(...d), strong = len ? Math.min(.95, len / Math.max(total, .001)) / len : 0; for (let k = 0; k < 3; k++) d[k] *= strong;
                let a = 1;
                if (facing && shade) {
                    for (const b of rooms) { if (p[0] < b[0] - .06 || p[0] > b[1] + .06 || p[1] < b[2] - .06 || p[1] > b[3] + .06 || p[2] < b[4] - .06 || p[2] > b[5] + .06) continue; for (let k = 0; k < 3; k++) for (const q of [0, 1]) { const gap = Math.abs(p[k] - b[k * 2 + q]); if (gap < 1.3) { const f = 1 - gap / 1.3, own = Math.max(0, q ? -n[k] : n[k]); a *= 1 - .42 * f * f * (1 - own) * shade; } } break; }
                    if (stops) for (const b of blocks) { const x = clamp(p[0], b[0], b[1]) - p[0], z = clamp(p[2], b[4], b[5]) - p[2], y = clamp(p[1] + .35, b[2], b[3]) - p[1], r = Math.hypot(x, y, z) || .01; if (r < .95) { const cos = (x * n[0] + y * n[1] + z * n[2]) / r; if (cos > 0) a *= 1 - .85 * cos * (1 - r / .95) ** 1.5 * shade; } }
                }
                out.a = a;
            };
            group.updateMatrixWorld(true);
            const v = V(), m = V(), M = new THREE.Matrix4(), N = new THREE.Matrix3(), byte = (x) => Math.min(255, Math.sqrt(Math.max(0, x) / GLOW) * 255);
            group.traverse((mesh) => {
                if (!mesh.isMesh || !mesh.material.onBeforeCompile || mesh.material.isMeshBasicMaterial || mesh.material.isShaderMaterial || mesh.geometry.attributes.bake) return;
                const g = mesh.geometry, count = mesh.isInstancedMesh ? mesh.count : g.attributes.position.count, bake = new Uint8Array(count * 4), dir = new Int8Array(count * 4), save = (i) => { for (let k = 0; k < 3; k++) { bake[i * 4 + k] = byte(out.c[k] * (mesh.isInstancedMesh ? 1 : Math.sqrt(out.a))); dir[i * 4 + k] = out.d[k] * 127; } bake[i * 4 + 3] = out.a * env * 255; };
                if (mesh.isInstancedMesh) {
                    g.computeBoundingBox(); const mid = g.boundingBox.getCenter(V());
                    for (let i = 0; i < count; i++) { mesh.getMatrixAt(i, M); v.copy(mid).applyMatrix4(M).applyMatrix4(mesh.matrixWorld).toArray(p); light(false); save(i); }
                } else {
                    const P = g.attributes.position, Q = g.attributes.normal, stops = Boolean(mesh.material.userData.shade); N.getNormalMatrix(mesh.matrixWorld);
                    for (let i = 0; i < count; i++) { v.fromBufferAttribute(P, i).applyMatrix4(mesh.matrixWorld).toArray(p); m.fromBufferAttribute(Q, i).applyMatrix3(N).normalize().toArray(n); light(true, stops); save(i); }
                }
                const Kind = mesh.isInstancedMesh ? THREE.InstancedBufferAttribute : THREE.BufferAttribute; g.setAttribute('bake', new Kind(bake, 4, true)); g.setAttribute('bakeDir', new Kind(dir, 4, true));
            });
        },
        /** Wait for this before building a set, and nothing stutters. */
        ready: () => painter.prepare(),
        dispose() { painter.dispose(); canvases.forEach((m) => m.dispose()); Object.values(mats).forEach((m) => m.dispose()); },
    };
    return kit;
}
/** Same place, same normal: removes the seams between the faces of a swollen cushion. */
function weld(g) {
    const p = g.attributes.position, n = g.attributes.normal, sum = new Map(), key = (i) => `${p.getX(i).toFixed(4)},${p.getY(i).toFixed(4)},${p.getZ(i).toFixed(4)}`;
    for (let i = 0; i < p.count; i++) { const k = key(i), s = sum.get(k) || [0, 0, 0]; s[0] += n.getX(i); s[1] += n.getY(i); s[2] += n.getZ(i); sum.set(k, s); }
    for (let i = 0; i < p.count; i++) { const s = sum.get(key(i)), l = Math.hypot(...s) || 1; n.setXYZ(i, s[0] / l, s[1] / l, s[2] / l); }
}

/** First light for glossy materials, made from a few glowing panels. A set can replace it with its own surroundings: stage.surround(). */
function duskEnvironment(renderer) {
    const scene = new THREE.Scene(), panel = (color, power, w, h, x, y, z) => {
        const mesh = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial({ color: new THREE.Color(color).multiplyScalar(power), side: THREE.DoubleSide }));
        mesh.position.set(x, y, z); mesh.lookAt(0, 0, 0); scene.add(mesh);
    };
    scene.background = new THREE.Color(0x2a1c33);
    panel(0xffd2a0, 5, 7, 7, 0, 9, 0); panel(0xff9e7a, 3, 12, 5, 0, 1, -11); panel(0x5a5ad0, 1.6, 12, 7, 0, 3, 11); panel(0xffc27a, 2.4, 3, 6, 10, 3, 0); panel(0xd9607f, 1.4, 3, 6, -10, 3, 0);
    const generator = new THREE.PMREMGenerator(renderer), target = generator.fromScene(scene, .05);
    generator.dispose(); scene.traverse((o) => { o.geometry?.dispose(); o.material?.dispose(); });
    return target;
}

// ---------------------------------------------------------------- lens: smooth edges, glow around lights, film curve, colour grading
// Every frame is drawn a fraction of a pixel off, with fewer pixels than the screen has (sizes.quality). ``mix`` puts each drawn point where it
// belongs in the full-size picture, on top of the frames before it (moved to the new camera position): sharp edges and fine patterns at full size.
// ``nook``: soft shade where things meet. Around every second pixel eight points of the depth picture are looked up; those that rise above
// the surface shade it. The points turn from pixel to pixel and from frame to frame: ``mix`` smooths that, and leaves what glows alone.
const SCREEN = 'varying vec2 v; void main(){ v = uv; gl_Position = vec4(position.xy, 0., 1.); }';
const halton = (i, base) => { let r = 0; for (let f = 1 / base; i; i = Math.floor(i / base), f /= base) r += f * (i % base); return r; }, SPREAD = Array.from({ length: 32 }, (_, i) => [halton(i + 1, 2) - .5, halton(i + 1, 3) - .5]);
if (innerWidth >= 768) for (const part of ['map_fragment', 'normal_fragment_maps', 'roughnessmap_fragment', 'metalnessmap_fragment']) THREE.ShaderChunk[part] = THREE.ShaderChunk[part].replace(/texture2D\( (\w+), (\w+) \)/g, 'texture2D( $1, $2, -.8 )'); // finer patterns than the drawn size asks for: the frames together show them
function createLens(renderer) {
    const pass = (fragmentShader, uniforms, extra) => new THREE.ShaderMaterial({ vertexShader: SCREEN, fragmentShader: `varying vec2 v; uniform sampler2D t; uniform vec2 px; ${fragmentShader}`, uniforms: { t: { value: null }, px: { value: new THREE.Vector2() }, ...uniforms }, depthTest: false, depthWrite: false, toneMapped: false, ...extra });
    const nook = pass(`uniform sampler2D depth; uniform mat4 view; uniform float turn, strength;
        vec3 spot(ivec2 p){ ivec2 size = textureSize(depth, 0); p = clamp(p, ivec2(0), size - 1); float z = view[3][2] / (texelFetch(depth, p, 0).r * 2. - 1. + view[2][2]); return vec3(((vec2(p) + .5) / vec2(size) * 2. - 1. + view[2].xy) * z / vec2(view[0][0], view[1][1]), -z); }
        void main(){ ivec2 q = ivec2(gl_FragCoord.xy), at = q * 2; vec3 p = spot(at); float z = -p.z, shade = 0.;
          if (z < 30.) {
            vec3 l = p - spot(at - ivec2(1, 0)), r = spot(at + ivec2(1, 0)) - p, d = p - spot(at - ivec2(0, 1)), u = spot(at + ivec2(0, 1)) - p, n = normalize(cross(abs(l.z) < abs(r.z) ? l : r, abs(d.z) < abs(u.z) ? d : u));
            float reach = min(.5, z * .3 / view[1][1]), wide = reach / z * view[1][1] * .5 * float(textureSize(depth, 0).y), start = (float(((q.x + q.y) & 3) * 4 + (q.x & 3)) / 16. + turn) * 6.283, step = fract(float((q.y - q.x) & 3) * .25 + turn * 4.);
            for (int i = 0; i < 8; i++) { float a = start + float(i) * 2.4; vec3 v = spot(at + ivec2(round(vec2(cos(a), sin(a)) * max(wide * (float(i) + step) / 8., 1.5)))) - p; float far = dot(v, v); shade += max(1. - far / (reach * reach), 0.) * max(dot(v, n) / sqrt(far + .0001) - .1, 0.); }
            shade = (1. - exp(-shade * .9)) * strength * smoothstep(30., 18., z);
          }
          gl_FragColor = vec4(1. - shade, z, 0., 1.); }`, { depth: { value: null }, view: { value: new THREE.Matrix4() }, turn: { value: 0 }, strength: { value: .7 } });
    const mix = pass(`uniform sampler2D depth, past, nook; uniform sampler2D live; uniform vec2 grain, jitter, share; uniform vec3 middle, side; uniform vec4 rect; uniform mat4 view, before, now, there, line; uniform float keep, on; vec3 low(vec3 c){ return c / (1. + max(c.r, max(c.g, c.b))); } vec3 back(vec3 c){ return c / max(1. - max(c.r, max(c.g, c.b)), .004); }
        vec3 sharp(vec2 at){ vec2 size = vec2(textureSize(past, 0)), p = at * size, c = floor(p - .5) + .5, f = p - c, a = f * (-.5 + f * (1. - .5 * f)), b = 1. + f * f * (-2.5 + 1.5 * f), d = f * (.5 + f * (2. - 1.5 * f)), e = f * f * (-.5 + .5 * f), m = b + d, near = (c - 1.) / size, mid = (c + d / m) / size, far = (c + 2.) / size;
          vec4 s = vec4(texture2D(past, mid).rgb, 1.) * m.x * m.y + vec4(texture2D(past, vec2(mid.x, near.y)).rgb, 1.) * m.x * a.y + vec4(texture2D(past, vec2(near.x, mid.y)).rgb, 1.) * a.x * m.y + vec4(texture2D(past, vec2(far.x, mid.y)).rgb, 1.) * e.x * m.y + vec4(texture2D(past, vec2(mid.x, far.y)).rgb, 1.) * m.x * e.y; return max(s.rgb / s.a, 0.); }
        vec3 inGlass(vec4 p){ vec3 d = p.xyz / p.w - middle; return vec3(dot(d, side), d.y, dot(d, cross(vec3(0., 1., 0.), side))); } // metres from the middle of the looking glass: along it, up, out of it
        void main(){ vec2 u = v - jitter; vec4 p = vec4(vec3(u, texture2D(depth, u).r) * 2. - 1., 1.); float z = view[3][2] / (p.z + view[2][2]), all = .001, shade = .001, least = 1., most = 0.; vec2 corner = floor(u / grain + .5);
          for (int i = 0; i < 4; i++) { vec2 n = texture2D(nook, (corner + vec2(i < 2 ? -1. : 1., (i & 1) == 0 ? -1. : 1.)) * grain).rg; float w = max(1. - abs(n.g - z) / (z * .05), 0.); shade += n.r * w; all += w; least = min(least, n.r); most = max(most, n.r); }
          shade /= all; ivec2 size = textureSize(t, 0), q = ivec2(floor(u * vec2(size))); float fine = float(textureSize(past, 0).x) / float(size.x), near = 0., front = 1.; fine *= fine;
          vec4 soft = vec4(0.), crisp = vec4(0.); vec3 m = vec3(0.), mm = m;
          for (int i = 0; i < 9; i++) { ivec2 o = q + ivec2(i % 3 - 1, i / 3 - 1), here = clamp(o, ivec2(0), size - 1); if ((i & 1) == 0) front = min(front, texelFetch(depth, here, 0).r); vec3 c = texelFetch(t, here, 0).rgb; c = low(c * mix(shade, 1., smoothstep(1., 2.5, max(c.r, max(c.g, c.b))))); m += c; mm += c * c;
            vec2 d = vec2(o) + .5 - u * vec2(size); float far = dot(d, d), w = exp(-2.3 * far), n = exp(-1.6 * fine * far); soft += vec4(c, 1.) * w; crisp += vec4(c, 1.) * (n + 1e-5 * w); near = max(near, n); }
          m /= 9.; vec3 spread = sqrt(max(mm / 9. - m * m, 0.)) * 1.5 + .003 + m * (most - least) * .5;
          p.z = front * 2. - 1.; vec4 a = before * p, b = now * p; vec2 step_ = (a.xy / a.w - b.xy / b.w) * .5, at = v + step_; float k = keep * step(0., at.x) * step(at.x, 1.) * step(0., at.y) * step(at.y, 1.);
          vec3 was = low(sharp(at)), held = clamp(was, m - spread, m + spread); soft /= soft.a; crisp /= crisp.a; // what moves, or was hidden before, comes smooth; what rests becomes crisp
          float rush = smoothstep(.1, 1.5, length(step_ * vec2(textureSize(past, 0)))), fresh = max(rush * .75, smoothstep(.03, .2, length(was - held))), part = mix((1. - k) * max(near, .15), .1 + .12 * (1. - rush), fresh);
          vec3 c = back(k > 0. ? mix(held, mix(crisp.rgb, soft.rgb, fresh), part) : soft.rgb);
          if (on > 0.) { // the looking glass has a picture of its own, laid in here at full size: what is in it moves by itself
            vec2 f = fract(u * vec2(size) - .5); ivec2 base = ivec2(floor(u * vec2(size) - .5)); float glass = 0.;
            for (int i = 0; i < 4; i++) { ivec2 o = ivec2(i & 1, i >> 1), here = clamp(base + o, ivec2(0), size - 1); vec3 at = inGlass(there * vec4(vec3((vec2(here) + .5) / vec2(size), texelFetch(depth, here, 0).r) * 2. - 1., 1.)); if (abs(at.z) < .003 && at.xy == clamp(at.xy, rect.xy, rect.zw)) glass += (o.x == 1 ? f.x : 1. - f.x) * (o.y == 1 ? f.y : 1. - f.y); }
            if (glass > 0.) { vec3 a = inGlass(line * vec4(v * 2. - 1., -1., 1.)), b = inGlass(line * vec4(v * 2. - 1., 1., 1.)), at = mix(a, b, a.z / (a.z - b.z)); c = mix(c, texture2D(live, clamp((at.xy - rect.xy) / (rect.zw - rect.xy), .002, .998) * share).rgb * vec3(.95, .93, .9), glass * on); }
          }
          gl_FragColor = vec4(c, 1.); }`, { live: { value: null }, on: { value: 0 }, middle: { value: V() }, side: { value: V() }, rect: { value: new THREE.Vector4() }, share: { value: new THREE.Vector2() }, there: { value: new THREE.Matrix4() }, line: { value: new THREE.Matrix4() }, depth: { value: null }, past: { value: null }, nook: { value: null }, grain: { value: new THREE.Vector2() }, jitter: { value: new THREE.Vector2() }, view: nook.uniforms.view, before: { value: new THREE.Matrix4() }, now: { value: new THREE.Matrix4() }, keep: { value: 0 } });
    const down = pass('uniform float cut; void main(){ vec3 c = vec3(0.); for (int i = 0; i < 4; i++) { vec2 o = vec2(i < 2 ? -1. : 1., (i & 1) == 0 ? -1. : 1.); c += min(texture2D(t, v + o * px).rgb, 24.); } c *= .25; float l = max(c.r, max(c.g, c.b)); gl_FragColor = vec4(c * (cut > 0. ? smoothstep(cut, cut * 3., l) : 1.), 1.); }', { cut: { value: 0 } });
    const up = pass('void main(){ vec3 c = texture2D(t, v).rgb * 4.; for (int i = 0; i < 4; i++) { vec2 o = vec2(i < 2 ? -1. : 1., (i & 1) == 0 ? -1. : 1.); c += texture2D(t, v + o * px).rgb * 2. ; } gl_FragColor = vec4(c / 12., 1.); }', {}, { blending: THREE.AdditiveBlending, transparent: true });
    const film = pass(`uniform sampler2D glow; uniform float exposure, dark, time, ratio;
        vec3 curve(vec3 x){ return clamp((x * (2.51 * x + .03)) / (x * (2.43 * x + .59) + .14), 0., 1.); }
        vec3 tap(vec2 o){ vec3 c = texture2D(t, v + o * px).rgb; return c / (1. + c); }
        void main(){ vec3 c = tap(vec2(0.)), l = tap(vec2(-1., 0.)), r = tap(vec2(1., 0.)), d = tap(vec2(0., -1.)), u = tap(vec2(0., 1.)), low = min(c, min(min(l, r), min(d, u))), high = max(c, max(max(l, r), max(d, u))), w = sqrt(clamp(min(low, 1. - high) / max(high, .001), 0., 1.)) * -.17;
          c = clamp((c + (l + r + d + u) * w) / (1. + 4. * w), 0., .995); c = c / (1. - c) + texture2D(glow, v).rgb * .14; c *= exposure; c *= pow(dot(c, vec3(.2126, .7152, .0722)) * 5. + .0001, .17); vec2 q = (v - .5) * vec2(min(ratio, 1.6) / 1.6, 1.); c *= 1. - .62 * dot(q, q) * 1.6;
          float grey = dot(c, vec3(.2126, .7152, .0722)); vec3 a = curve(c), b = c * (curve(vec3(grey)).r / max(grey, .0001)); c = mix(a, min(b, 1.), .3) * .97;
          grey = dot(c, vec3(.3, .59, .11)); c = mix(vec3(grey), c, 1.07); c = mix(c * vec3(.9, .95, 1.16), c, smoothstep(.02, .42, grey)) + vec3(.004, .004, .016) * (1. - smoothstep(0., .3, grey));
          c = mix(c, vec3(.022, .024, .1), dark); c = mix(c * 12.92, 1.055 * pow(max(c, .0031308), vec3(1. / 2.4)) - .055, step(.0031308, c));
          gl_FragColor = vec4(c + (fract(52.98 * fract(dot(gl_FragCoord.xy + time, vec2(.06711, .00584)))) - .5) / 200., 1.); }`, { glow: { value: null }, exposure: { value: 1 }, dark: { value: 0 }, time: { value: 0 }, ratio: { value: 1 } });
    const scene = new THREE.Scene(), camera = new THREE.Camera(), quad = new THREE.Mesh(new THREE.PlaneGeometry(2, 2)); quad.frustumCulled = false; scene.add(quad);
    const soft = { type: THREE.HalfFloatType, depthBuffer: false }, full = new THREE.WebGLRenderTarget(4, 4, { type: THREE.UnsignedInt101111Type, format: THREE.RGBFormat, internalFormat: 'R11F_G11F_B10F', depthTexture: new THREE.DepthTexture(4, 4) }), nooks = new THREE.WebGLRenderTarget(4, 4, { ...soft, format: THREE.RGFormat }), steps = [1, 2, 3, 4].map(() => new THREE.WebGLRenderTarget(4, 4, soft)), clean = [0, 1].map(() => new THREE.WebGLRenderTarget(4, 4, soft));
    const draw = (material, from, to) => { quad.material = material; material.uniforms.t.value = from.texture; material.uniforms.px.value.set(1 / from.width, 1 / from.height); renderer.setRenderTarget(to); renderer.render(scene, camera); };
    const sight = new THREE.Matrix4(), past = new THREE.Matrix4(), back = new THREE.Matrix4(); let count = 0;
    return {
        full, film, nook: nook.uniforms,
        resize(w, h, share = 1) {
            full.setSize(Math.round(w * share), Math.round(h * share)); nooks.setSize(full.width >> 1, full.height >> 1); mix.uniforms.grain.value.set(1 / nooks.width, 1 / nooks.height); if (clean[0].width === w && clean[0].height === h) return;
            clean.forEach((c) => c.setSize(w, h)); steps.forEach((s, i) => s.setSize(Math.max(2, w >> (i + 2)), Math.max(2, h >> (i + 2)))); film.uniforms.ratio.value = w / h; mix.uniforms.keep.value = 0;
        },
        /** ``glass``: uniforms of the looking glass that is alive, if there is one. */
        draw(world, eye, time, glass) {
            const [x, y] = SPREAD[count++ % SPREAD.length], project = eye.projectionMatrix, { before, now, keep } = mix.uniforms, [from, to] = count % 2 ? clean : [clean[1], clean[0]];
            sight.multiplyMatrices(project, eye.matrixWorldInverse); project.elements[8] += x * 2 / full.width; project.elements[9] += y * 2 / full.height; mix.uniforms.jitter.value.set(x / full.width, y / full.height); nook.uniforms.view.value.copy(project);
            renderer.setRenderTarget(full); renderer.render(world, eye);
            back.multiplyMatrices(project, eye.matrixWorldInverse).invert(); before.value.multiplyMatrices(past, back); now.value.multiplyMatrices(sight, back); past.copy(sight);
            mix.uniforms.on.value = 0; if (glass) { for (const name of ['live', 'on', 'middle', 'side', 'rect', 'share']) mix.uniforms[name].value = glass[name].value; mix.uniforms.there.value.copy(back); mix.uniforms.line.value.copy(sight).invert(); } eye.updateProjectionMatrix();
            nook.uniforms.depth.value = full.depthTexture; nook.uniforms.turn.value = (count % 8) / 8; draw(nook, full, nooks);
            mix.uniforms.nook.value = nooks.texture; mix.uniforms.depth.value = full.depthTexture; mix.uniforms.past.value = from.texture; draw(mix, full, to); keep.value = .9;
            steps.forEach((s, i) => { down.uniforms.cut.value = i ? 0 : 1.1; draw(down, i ? steps[i - 1] : to, s); });
            renderer.autoClear = false; for (let i = steps.length - 1; i; i--) draw(up, steps[i], steps[i - 1]); renderer.autoClear = true;
            film.uniforms.glow.value = steps[0].texture; film.uniforms.time.value = Math.floor(time * 24) % 64; film.uniforms.exposure.value = renderer.toneMappingExposure; draw(film, to, null);
        },
        dispose() { full.depthTexture.dispose(); [full, nooks, ...steps, ...clean].forEach((s) => s.dispose()); [nook, mix, down, up, film].forEach((m) => m.dispose()); quad.geometry.dispose(); },
    };
}

let running; // the one stage that is drawing
/**
 * Renderer, scene, camera and loop on a canvas. ``frame(t, dt)`` runs per drawn frame. The stage draws only while it is
 * on screen; starting one pauses any other. Camera: ``fly(pose, seconds)`` moves it, drag / arrow keys look around.
 * ``held``: the caller wants the pointer for itself. ``lens``: bloom and grading (off on phones). ``stage.floor = height`` switches on the polished-floor mirror.
 * ``stage.glasses``: looking glasses that may come alive, {name, at: middle, to: normal, w, h: half its size, reach, shown()}; ``stage.glass``: the one that is.
 */
export function createStage(canvas, { frame, look = true, background = PALETTE.night, lens: wantsLens = true } = {}) {
    const small = innerWidth < 768, renderer = new THREE.WebGLRenderer({ canvas, antialias: small || !wantsLens, powerPreference: 'high-performance' });
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = .8;
    renderer.shadowMap.enabled = !small;
    renderer.shadowMap.type = THREE.PCFShadowMap;
    renderer.info.autoReset = false;
    const scene = new THREE.Scene(), camera = new THREE.PerspectiveCamera(50, 1, .05, 600), timer = { last: performance.now() }, kit = createKit({ renderer, small }), lens = wantsLens && !small ? createLens(renderer) : null;
    const first = duskEnvironment(renderer), surroundings = [first];
    scene.background = new THREE.Color(background);
    scene.environment = first.texture;
    scene.environmentIntensity = .55;
    const pose = { pos: V(0, 1.6, 6), look: V(0, 1.4, 0), fov: 50 }, turn = { x: 0, y: 0, tx: 0, ty: 0 }, sizes = { w: 0, h: 0, quality: 1, slow: 0, last: 0, count: 0, wait: 4 };
    let flight, visible = false, dead = false, time = 0, compiling = Promise.resolve();
    const apply = () => {
        camera.position.copy(pose.pos); camera.fov = camera.aspect > 1.78 ? THREE.MathUtils.radToDeg(Math.atan(Math.tan(THREE.MathUtils.degToRad(pose.fov / 2)) * 1.78 / camera.aspect)) * 2 : pose.fov * (camera.aspect < 1 ? 1.25 : 1);
        camera.view = { enabled: true, fullWidth: 1, fullHeight: 1, width: 1, height: 1, offsetX: -stage.shift.x, offsetY: stage.shift.y }; camera.updateProjectionMatrix(); camera.lookAt(pose.look); // the offset keeps the subject clear of a panel
        camera.rotateY(turn.x); camera.rotateX(turn.y); camera.updateMatrixWorld();
    };
    // ---- floor mirror: the scene once more from below, at half size, blurred by its mip levels. Taken every second frame while the
    // camera moves (it stays matched to the view it was taken from) and every fourth while it rests (only lanterns flicker in it).
    let mirrorTarget, age = 0; const below = new THREE.PerspectiveCamera(), taken = new THREE.Matrix4(); below.layers.set(1);
    const reflect = () => {
        const on = stage.floor !== null && !small; kit.mirror.mirrorOn.value = on ? 1 : 0;
        if (!on) return;
        mirrorTarget ??= new THREE.WebGLRenderTarget(4, 4, { type: THREE.HalfFloatType, generateMipmaps: true, minFilter: THREE.LinearMipmapLinearFilter });
        const w = Math.round(sizes.w * sizes.quality / 2), h = Math.round(sizes.h * sizes.quality / 2), a = camera.matrixWorld.elements, b = taken.elements;
        const still = Math.hypot(a[12] - b[12], a[13] - b[13], a[14] - b[14]) < .03 && Math.hypot(a[8] - b[8], a[9] - b[9], a[10] - b[10]) < .004;
        if (++age % (still ? 4 : 2) && mirrorTarget.width === w && mirrorTarget.height === h) return;
        age = 0; taken.copy(camera.matrixWorld); if (mirrorTarget.width !== w || mirrorTarget.height !== h) mirrorTarget.setSize(w, h);
        const y = stage.floor, dir = camera.getWorldDirection(V()); dir.y *= -1;
        below.position.copy(camera.position); below.position.y = 2 * y - below.position.y; below.lookAt(below.position.clone().add(dir)); below.projectionMatrix.copy(camera.projectionMatrix); below.updateMatrixWorld();
        kit.mirror.mirrorMatrix.value.set(.5, 0, 0, .5, 0, .5, 0, .5, 0, 0, .5, .5, 0, 0, 0, 1).multiply(below.projectionMatrix).multiply(below.matrixWorldInverse);
        const hidden = [...stage.mirrors, ...stage.unmirrored].filter((m) => m.visible); hidden.forEach((m) => { m.visible = false; });
        kit.mirror.mirrorOn.value = 0; kit.mirror.tMirror.value = null; renderer.setRenderTarget(mirrorTarget); renderer.render(scene, below); renderer.setRenderTarget(null);
        kit.mirror.mirrorOn.value = 1; kit.mirror.tMirror.value = mirrorTarget.texture; hidden.forEach((m) => { m.visible = true; });
    };
    // ---- looking glasses: the one the visitor is looking into shows the place as it is now, with themself (layer 2) in it. The eye stands behind the
    // glass, whose edge is the edge of the picture: so a point of the glass is a point of the picture, also when the camera has moved a little since.
    const GLASS = small ? 512 : 1024, UP = V(0, 1, 0), behind = new THREE.PerspectiveCamera(), corner = V(), side = V(); behind.layers.enable(2); let glassTarget, glassAge = 0;
    /** What the camera sees of a glass: {far, rect: that part in metres from its middle, wide, high: its share of the picture}, or null. */
    const facing = ({ at, to, w, h, reach = 4.5, shown }) => {
        const far = corner.subVectors(camera.position, at).dot(to); if (far < .12 || corner.length() > reach + w || shown?.() === false) return null;
        side.crossVectors(to, UP); const N = 8, part = [1, 1, -1, -1], seen = [1, 1, -1, -1];
        for (let i = 0; i <= N; i++) for (let j = 0; j <= N; j++) {
            const u = i / N * 2 - 1, v = j / N * 2 - 1; corner.copy(at).addScaledVector(side, u * w).addScaledVector(UP, v * h).project(camera); if (corner.z > 1 || Math.abs(corner.x) > 1.1 || Math.abs(corner.y) > 1.1) continue;
            for (const [list, a, b] of [[part, u, v], [seen, corner.x, corner.y]]) { list[0] = Math.min(list[0], a); list[1] = Math.min(list[1], b); list[2] = Math.max(list[2], a); list[3] = Math.max(list[3], b); }
        }
        if (part[2] < part[0]) return null; const more = 2 / N, rect = part.map((v, i) => clamp(v + (i < 2 ? -more : more), -1, 1) * (i % 2 ? h : w));
        return { far, rect, wide: (seen[2] - seen[0]) / 2, high: (seen[3] - seen[1]) / 2 };
    };
    const lookIntoGlass = (dt) => {
        let best = null; for (const glass of stage.glasses) { const seen = facing(glass); if (seen && seen.high > .16 && seen.wide * seen.high > (best ? best.seen.wide * best.seen.high : .008)) best = { glass, seen }; }
        const now = best?.glass || null, before = stage.glass; if (before && before !== now) Object.assign(kit.lookingGlass(before.name).uniforms.on, { value: 0 }); stage.glass = now; if (!now) return;
        const u = kit.lookingGlass(now.name).uniforms; u.on.value = Math.min(1, u.on.value + dt * 3); if (before === now && ++glassAge % 2) return;
        glassTarget ??= new THREE.WebGLRenderTarget(GLASS, GLASS, { type: THREE.UnsignedInt101111Type, format: THREE.RGBFormat, internalFormat: 'R11F_G11F_B10F', samples: small ? 0 : 4 }); const { far, rect: [x0, y0, x1, y1], wide, high } = best.seen, share = u.share.value, crisp = .5 + sizes.quality / 2;
        share.set(clamp(wide * sizes.w * crisp / GLASS, .1, 1), clamp(high * sizes.h * crisp / GLASS, .1, 1)); for (const box of [glassTarget.viewport, glassTarget.scissor]) box.set(0, 0, Math.round(GLASS * share.x), Math.round(GLASS * share.y)); glassTarget.scissorTest = true; share.set(glassTarget.viewport.z / GLASS, glassTarget.viewport.w / GLASS);
        side.crossVectors(now.to, UP); corner.subVectors(camera.position, now.at); const x = corner.dot(side), y = corner.y;
        behind.position.copy(camera.position).addScaledVector(now.to, -2 * far); behind.lookAt(corner.copy(behind.position).add(now.to)); behind.updateMatrixWorld(); behind.projectionMatrix.makePerspective(x0 - x, x1 - x, y1 - y, y0 - y, far, far + 90); behind.projectionMatrixInverse.copy(behind.projectionMatrix).invert();
        const { mirrorOn } = kit.mirror, floor = mirrorOn.value; mirrorOn.value = 0; u.live.value = null; renderer.setRenderTarget(glassTarget); renderer.render(scene, behind); renderer.setRenderTarget(null); mirrorOn.value = floor;
        u.live.value = glassTarget.texture; u.middle.value.copy(now.at); u.side.value.copy(side); u.rect.value.set(x0, y0, x1, y1);
    };
    const render = (dt = 1) => { renderer.info.reset(); kit.mirror.time.value = time; apply(); reflect(); lookIntoGlass(dt); lens ? lens.draw(scene, camera, time, stage.glass && kit.lookingGlass(stage.glass.name).uniforms) : renderer.render(scene, camera); };
    const resize = () => {
        const { clientWidth: w, clientHeight: h } = canvas; if (!w || !h) return false;
        const ratio = Math.min(devicePixelRatio, 2, Math.sqrt(4.2e6 / (w * h))), first = !sizes.w; sizes.w = Math.round(w * ratio); sizes.h = Math.round(h * ratio);
        if (first) sizes.quality = lens ? THREE.MathUtils.clamp(Math.round(Math.sqrt(1.1e6 / (sizes.w * sizes.h)) * 8) / 8, .5, 1) : 1; // the scene is drawn with about a million pixels; the lens makes the full size of them
        const share = lens ? 1 : sizes.quality, [x, y] = [Math.round(sizes.w * share), Math.round(sizes.h * share)]; if (canvas.width !== x || canvas.height !== y) { renderer.setPixelRatio(1); renderer.setSize(x, y, false); }
        lens?.resize(sizes.w, sizes.h, sizes.quality); camera.aspect = w / h; return true;
    };
    // A machine that cannot keep up draws fewer pixels; when it has time again, more. After every step back it waits longer before it tries. A single hitch does not count.
    const pace = (dt) => {
        const hitch = dt > .05 && sizes.last < .05; sizes.last = dt; if (hitch) return; sizes.count++; sizes.slow = lerp(sizes.slow, dt, .06);
        const step = sizes.count > 90 && sizes.slow > .026 && sizes.quality > .5 ? -.125 : sizes.count > 60 * sizes.wait && sizes.slow < .019 && sizes.quality < 1 ? .125 : 0; if (!step) return;
        if (step < 0) sizes.wait = Math.min(sizes.wait * 2, 120); sizes.quality += step; sizes.count = 0; resize();
    };
    const draw = () => {
        const now = performance.now(), real = (now - timer.last) / 1000, dt = Math.min(real, .05); timer.last = now; time += dt; pace(Math.min(real, .1));
        if (flight) {
            flight.k = Math.min(flight.k + dt / flight.seconds, 1);
            const k = ease(flight.k);
            if (flight.curve) flight.curve.getPoint(k, pose.pos); else pose.pos.lerpVectors(flight.from.pos, flight.to.pos, k);
            pose.look.lerpVectors(flight.from.look, flight.to.look, k); pose.fov = lerp(flight.from.fov, flight.to.fov, k);
            if (flight.k === 1) { const { done } = flight; flight = null; done(true); }
        }
        turn.x = lerp(turn.x, turn.tx, 1 - Math.exp(-dt * 9)); turn.y = lerp(turn.y, turn.ty, 1 - Math.exp(-dt * 9));
        frame?.(time, dt); render(dt);
    };
    const stage = {
        THREE, kit, scene, camera, renderer, canvas, small, turn, pose, sizes, lens, film: lens?.film.uniforms,
        dusk: first.texture, floor: null, mirrors: [], unmirrored: [], glasses: [], glass: null, held: false, shift: { x: 0, y: 0 },
        get flying() { return Boolean(flight); },
        /** Move the camera to {pos, look, fov}; ``via``: points to pass. Resolves true on arrival, false when interrupted. */
        fly(to, seconds = 1.8, via = []) {
            flight?.done(false);
            turn.tx = turn.ty = 0;
            return new Promise((done) => {
                const from = { pos: pose.pos.clone(), look: pose.look.clone(), fov: pose.fov };
                flight = { k: 0, seconds: Math.max(seconds, .001), from, to: { fov: 50, ...to }, done, curve: via.length ? new THREE.CatmullRomCurve3([from.pos, ...via, to.pos]) : null };
            });
        },
        place(to) { flight?.done(false); flight = null; pose.pos.copy(to.pos); pose.look.copy(to.look); pose.fov = to.fov || 50; turn.x = turn.y = turn.tx = turn.ty = 0; },
        /** Position set by the caller every frame (following someone). */
        follow(pos, lookAt, fov = pose.fov) { pose.pos.copy(pos); pose.look.copy(lookAt); pose.fov = fov; },
        /** Reflections of the real surroundings as seen from a point: call once per set, keep the result, put it on scene.environment. ``old``: the one it replaces. */
        surround(from, old) {
            const cube = new THREE.WebGLCubeRenderTarget(256, { type: THREE.HalfFloatType }), eye = new THREE.CubeCamera(.1, 400, cube), generator = new THREE.PMREMGenerator(renderer), on = kit.mirror.mirrorOn.value;
            kit.mirror.mirrorOn.value = 0; eye.position.copy(from); eye.layers.set(1); eye.children.forEach((c) => c.layers.set(1)); eye.update(renderer, scene); kit.mirror.mirrorOn.value = on;
            const result = generator.fromCubemap(cube.texture); surroundings.push(result); cube.dispose(); const spent = surroundings.findIndex((s) => s.texture === old); if (spent >= 0) surroundings.splice(spent, 1)[0].dispose(); generator.dispose();
            return result.texture;
        },
        /** Compiles what is in the scene in the background, so that the first picture does not hang the page. */
        async prepare() { renderer.setRenderTarget(lens?.full || null); const done = compiling = renderer.compileAsync(scene, camera); renderer.setRenderTarget(null); await done; },
        /** Fills a looking glass (kit.lookingGlass) with the room: ``box`` = [x0, x1, y0, y1, z0, z1] of that room. */
        reflect(name, from, box, size = small ? 256 : 512) {
            const cube = new THREE.WebGLCubeRenderTarget(size, { type: THREE.HalfFloatType, generateMipmaps: true, minFilter: THREE.LinearMipmapLinearFilter }), eye = new THREE.CubeCamera(.1, 400, cube), u = kit.lookingGlass(name).uniforms;
            u.view.value = null; kit.mirror.mirrorOn.value = 0; eye.position.copy(from); eye.update(renderer, scene); surroundings.push(cube); u.view.value = cube.texture; u.from.value.copy(from); u.low.value.set(box[0], box[2], box[4]); u.high.value.set(box[1], box[3], box[5]);
        },
        start() { if (dead || !visible || document.hidden) return; if (running && running !== stage) running.stop(); running = stage; timer.last = performance.now(); sizes.count = 0; renderer.setAnimationLoop(draw); },
        stop() { renderer.setAnimationLoop(null); if (running === stage) running = null; },
        /** Draws one frame outside the loop. */
        render: () => render(),
        /** Still picture of the current view. */
        still(type = 'image/webp', quality = .86) { const before = sizes.quality; sizes.quality = 1; resize(); for (let i = 0; i < (lens ? 32 : 1); i++) render(); const picture = canvas.toDataURL(type, quality); sizes.quality = before; resize(); return picture; },
        dispose() {
            if (dead) return;
            dead = true; stage.stop(); abort.abort(); seen.disconnect(); sized.disconnect(); compiling.then(() => { // shaders still being compiled need their materials
            scene.traverse((o) => { o.geometry?.dispose(); o.dispose?.(); [].concat(o.material || []).forEach((m) => { m.map?.dispose(); m.dispose(); }); });
            surroundings.forEach((s) => s.dispose()); mirrorTarget?.dispose(); glassTarget?.dispose(); lens?.dispose(); kit.dispose(); renderer.dispose(); renderer.forceContextLoss(); });
        },
    };
    const abort = new AbortController(), on = (target, type, fn, options) => target.addEventListener(type, fn, { signal: abort.signal, ...options });
    const seen = new IntersectionObserver(([entry]) => { visible = entry.isIntersecting; visible ? stage.start() : stage.stop(); }, { threshold: .15 });
    const sized = new ResizeObserver(() => { if (!dead && resize() && running !== stage) render(); });
    seen.observe(canvas); sized.observe(canvas);
    on(document, 'visibilitychange', () => document.hidden ? stage.stop() : stage.start());
    if (look) {
        let last;
        canvas.style.touchAction = 'pan-y';
        on(canvas, 'pointerdown', (ev) => { if (stage.held) return; last = [ev.clientX, ev.clientY]; canvas.setPointerCapture(ev.pointerId); });
        on(canvas, 'pointermove', (ev) => {
            if (!last || flight) return;
            turn.tx = clamp(turn.tx + (ev.clientX - last[0]) * .0032, -1.9, 1.9); turn.ty = clamp(turn.ty + (ev.clientY - last[1]) * .0022, -.5, .5); last = [ev.clientX, ev.clientY];
        });
        for (const type of ['pointerup', 'pointercancel']) on(canvas, type, () => { last = null; });
        on(canvas, 'keydown', (ev) => {
            const step = { ArrowLeft: [.16, 0], ArrowRight: [-.16, 0], ArrowUp: [0, .1], ArrowDown: [0, -.1] }[ev.key];
            if (step) { ev.preventDefault(); turn.tx = clamp(turn.tx + step[0], -1.9, 1.9); turn.ty = clamp(turn.ty + step[1], -.5, .5); }
        });
    }
    return stage;
}
