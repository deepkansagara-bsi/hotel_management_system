// Furnishings of Lantern Bay shared by every room of the hotel. Each piece is a batch (geometry per material) that stands at the
// origin on the floor and faces +Z: ``room.put(sofa(kit), kit.at(x, 0, z, turn))`` for one, ``.scatter([…])`` for many.
import { THREE, random } from './kit.js';

const PI = Math.PI, TAU = PI * 2, lerp = THREE.MathUtils.lerp;
export const palette = {
    palm: [0x16291c, 0x4b7a43], areca: [0x17401f, 0x5d8f3c], banana: [0x1d4a2c, 0x6da552], dark: [0x143322, 0x3f7a48],
    navy: 0x1a2a6b, plum: 0x6d2f5b, coral: 0xc4503f, teal: 0x1c7a78, gold: 0xc8923e, ivory: 0xece6dc, champagne: [0xd9cdb8, 0xeee6d8],
};
export const tinted = (g, from, to, share) => { const a = new THREE.Color(from), b = new THREE.Color(to), n = g.attributes.position.count, c = new Float32Array(n * 3); for (let i = 0; i < n; i++) a.clone().lerp(b, share(i)).toArray(c, i * 3); return g.setAttribute('color', new THREE.BufferAttribute(c, 3)); };

// Thin leaves let light through: their normals lean upwards instead of following every fold
const soften = (g) => { const n = g.attributes.normal, v = new THREE.Vector3(); for (let i = 0; i < n.count; i++) { v.fromBufferAttribute(n, i); if (v.y < 0) v.negate(); v.y += .5; n.setXYZ(i, ...v.normalize()); } };

// ---------------------------------------------------------------- planting
/** Feather leaf: a curved rib with folded leaflets, growing from the origin towards +Z. */
export function frond({ length = 1.4, droop = 1, rise = .9, pairs = 12, leaf = .34, width = .034, color }) {
    const pos = [], share = [], rib = (t) => [0, Math.sin(rise) * length * t - droop * length * .42 * t * t, Math.cos(rise * .7) * length * t * (1 - .12 * t)];
    const add = (points, values) => { pos.push(...points.flat()); share.push(...values); };
    for (let i = 0; i < 6; i++) { const a = rib(i / 6), b = rib((i + 1) / 6), w = .014 * length * (1 - i / 7); add([[a[0] - w, a[1], a[2]], [a[0] + w, a[1], a[2]], b], [.2, .2, .3]); }
    for (let i = 0; i < pairs; i++) for (const s of [-1, 1]) {
        const t = .16 + .84 * i / (pairs - 1), p = rib(t), q = rib(Math.min(1.05, t + .04)), l = leaf * length * .5 * Math.sin(PI * (.16 + .8 * t)) ** .7, w = width * length * .6, dy = (q[1] - p[1]) / .04, dz = (q[2] - p[2]) / .04, n = Math.hypot(dy, dz) || 1, fy = dy / n, fz = dz / n;
        const tip = [s * l, p[1] + fy * l * .55 - l * .28, p[2] + fz * l * .55], mid = [s * l * .45, p[1] + fy * l * .2 + l * .05, p[2] + fz * l * .2];
        add([p, [mid[0], mid[1] + w * fy, mid[2] + w * fz], tip, p, tip, [mid[0], mid[1] - w * fy, mid[2] - w * fz]], [.15, .6, 1, .15, 1, .5]);
    }
    const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3)); g.setAttribute('uv', new THREE.Float32BufferAttribute(new Float32Array(pos.length / 3 * 2), 2)); g.computeVertexNormals(); soften(g);
    return tinted(g, ...color, (i) => share[i]);
}
/** Broad leaf with a folded rib and waving edges. */
const paddle = (kit, { length, width, rise, droop, color, stalk = .35 }) => tinted(kit.sheet(6, 9, (u, v) => {
    const x = (u - .5) * 2, t = v * length, w = width * .5 * Math.sin(PI * Math.min(1, v * .93 + .07)) ** .6, wave = Math.sin(v * 26 + x * 2) * .02 * Math.abs(x) * length * .5;
    return [x * w * .94, stalk * length * Math.sin(rise) + Math.sin(rise) * t - droop * length * .4 * v * v + Math.abs(x) * w * .32 + wave, Math.cos(rise) * (t + stalk * length)];
}), ...color, (i) => { const u = (i % 7) / 6; return Math.abs(u - .5) < .1 ? 1 : .25 + .5 * Math.abs(u - .5) + .2 * ((i / 7 | 0) % 2); });

export function areca(kit, { height = 2.2, fronds = kit.small ? 8 : 13, seed = 5, color = palette.areca } = {}) {
    const b = kit.batch(), r = random(seed);
    for (let i = 0; i < fronds; i++) { const k = i / fronds; b.add(kit.mat.leaf, frond({ length: height * (.62 + r() * .35), rise: 1.5 - k * .75, droop: .35 + k * .75, pairs: kit.small ? 9 : 16, leaf: .46, width: .038, color }).rotateY(i * 2.4 + r() * .4).translate(0, height * .12, 0)); }
    for (let i = 0; i < 5; i++) b.add(kit.mat.leaf, tinted(kit.cylinder(Math.cos(i * 1.3) * .06, 0, height * .36, Math.sin(i * 1.3) * .06, .02, .012, 6), 0x6f7a34, 0x9aa14a, () => r()));
    return b;
}
/** Traveller's palm: one flat fan of broad leaves. */
export function travellersPalm(kit, { height = 3, leaves = 11 } = {}) {
    const b = kit.batch();
    for (let i = 0; i < leaves; i++) {
        const a = (i / (leaves - 1) - .5) * 2.5, l = height * (.62 - .1 * Math.abs(a)), s = Math.sign(a) || 1;
        const g = kit.merge([paddle(kit, { length: l * .62, width: l * .24, rise: 1.5, droop: .35, color: palette.banana, stalk: .75 }), tinted(kit.cylinder(0, 0, l * .5, 0, .026, .012, 5), 0x6f7a34, 0x86a050, () => .5)]);
        b.add(kit.mat.leaf, g.rotateY(s * .25).rotateZ(-a * .72).translate(0, height * .12, 0));
    }
    return b;
}
export function bananaPlant(kit, { height = 2, leaves = 9, seed = 3 } = {}) {
    const b = kit.batch(), r = random(seed);
    for (let i = 0; i < leaves; i++) b.add(kit.mat.leaf, paddle(kit, { length: height * (.5 + r() * .2), width: height * .2, rise: 1.45 - i / leaves * .75, droop: .5 + i / leaves * .7, color: palette.dark, stalk: .55 }).rotateY(i * 2.4));
    return b;
}
export function urn(kit, { height = .8, radius = .34, mat = kit.mat.blue, rim = kit.mat.brass } = {}) {
    const h = height, r = radius;
    return kit.batch().add(mat, kit.lathe(0, 0, 0, [[r * .5, .06], [r * .55, .1], [r * .42, .14 * h + .05], [r * .62, .28 * h], [r * .98, .55 * h], [r, .7 * h], [r * .86, .86 * h], [r * .74, .93 * h], [r * .86, h], [r * .72, h], [r * .66, h - .06]], kit.seg(20), 18))
        .add(rim, kit.ring(0, h, 0, r * .85, .014), kit.ring(0, .15 * h + .04, 0, r * .44, .016), kit.box(-r * .6, r * .6, 0, .06, -r * .6, r * .6)).add(kit.mat.soil, kit.cylinder(0, h - .07, h - .05, 0, r * .7));
}
export const planted = (kit, pot, plant, height) => kit.batch().put(pot, kit.at(0, 0, 0)).put(plant, kit.at(0, height, 0));

export const blossom = (petals, size, color, heart, cup = .4) => {
    const pos = [], share = [];
    for (let i = 0; i < petals; i++) { const a = i / petals * TAU, w = PI / petals * .95, at = (ang, l, y) => [Math.cos(ang) * l * size, y * size, Math.sin(ang) * l * size]; pos.push(...[at(a, .05, 0), at(a + w, .62, cup * .6), at(a, 1, cup), at(a, .05, 0), at(a, 1, cup), at(a - w, .62, cup * .6)].flat()); share.push(0, .8, 1, 0, 1, .8); }
    const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3)); g.setAttribute('uv', new THREE.Float32BufferAttribute(new Float32Array(share.length * 2), 2)); g.computeVertexNormals();
    return tinted(g, heart, color, (i) => share[i]);
};
export const pad = (kit, radius) => tinted(new THREE.CircleGeometry(radius, 12, .3, 5.7).rotateX(-PI / 2).translate(.08, .002, .1), 0x2d5a35, 0x5c8f4a, (i) => i ? .3 : 1);
/** Round bunch of flowers in a small bowl. */
/** Garden rose: cupped petals round a tight heart, deeper in tone towards the inside. */
const rose = (kit, size, color, seed) => {
    const deep = new THREE.Color(color).multiplyScalar(.42), [nu, nv] = kit.small ? [2, 2] : [4, 3], petals = [];
    for (const [n, r, high, open] of [[3, .28, .62, .1], [4, .5, .66, .3], [5, .8, .56, .62]]) for (let i = 0; i < n; i++) {
        const turn = (i + r * 7 + seed) / n * TAU; petals.push(tinted(kit.sheet(nu, nv, (u, v) => { const a = turn - (u - .5) * TAU / n * 1.5, edge = 1 - .22 * (2 * u - 1) ** 2, out = (r * (.35 + .65 * v ** .7) + open * v * v * .35) * size; return [Math.cos(a) * out, (high * v * edge - open * .3 * v ** 3) * size, Math.sin(a) * out]; }), deep, color, (k) => (Math.floor(k / (nu + 1)) / nv) ** .8));
    }
    return kit.merge(petals);
};
export function bouquet(kit, { radius = .16, colors = [0xe9d6c4, 0xcf7a64, 0xa3344c], count = kit.small ? 14 : 24, vase = kit.mat.brass } = {}) {
    const b = kit.batch(), r = random(9), h = radius * .9;
    b.add(vase, kit.lathe(0, 0, 0, [[radius * .4, 0], [radius * .62, h * .25], [radius * .7, h * .6], [radius * .48, h]]));
    for (let i = 0; i < count; i++) { const y = 1 - i / count * 1.15, a = i * 2.4, l = Math.sqrt(Math.max(0, 1 - y * y)); b.add(kit.mat.petal, rose(kit, radius * (.3 + r() * .08), colors[i % colors.length], i).rotateZ(-Math.acos(y)).rotateY(-a).translate(Math.cos(a) * l * radius * .82, h + radius * .45 + y * radius * .75, Math.sin(a) * l * radius * .82)); }
    for (let i = 0; i < 9; i++) b.add(kit.mat.leaf, paddle(kit, { length: radius * .9, width: radius * .4, rise: .35, droop: .6, color: palette.dark, stalk: .2 }).rotateY(i * .7).translate(0, h, 0));
    return b;
}
/** Bougainvillea: a hanging spray of magenta bracts. */
export function bougainvillea(kit, { size = 1, color = 0xd8307a, seed = 4 } = {}) {
    const b = kit.batch(), r = random(seed);
    for (let i = 0; i < (kit.small ? 9 : 18); i++) { const a = r() * TAU, l = Math.sqrt(r()) * size * .5, y = -r() * size * .9 * (1 - l); b.add(kit.mat.petal, blossom(4, size * .13, color, 0xff8fb0, .8).rotateX(r() * 3).rotateY(a).translate(Math.cos(a) * l, y, Math.sin(a) * l * .5 + .05)); if (i % 3 === 0) b.add(kit.mat.leaf, blossom(3, size * .16, 0x3f7a48, 0x1c4426, .3).rotateX(r() * 3).rotateY(a).translate(Math.cos(a) * l, y - .03, Math.sin(a) * l * .5)); }
    return b;
}
/** Moth orchid with arching stems. */
export function orchid(kit, { height = .7, color = 0xfff2f2, pot = kit.mat.brass } = {}) {
    const b = kit.batch(); b.add(pot, kit.lathe(0, 0, 0, [[.06, 0], [.085, .03], [.1, .1], [.085, .14], [.095, .15]], kit.seg(16)));
    for (const [s, k] of [[1, 1], [-1, .86]]) {
        const at = (t) => [s * (.02 + .26 * t * t) * height * 1.4, .13 + height * k * (1.35 * t - .55 * t * t), .05 * t * s];
        b.add(kit.mat.leaf, tinted(kit.tube([0, .33, .66, 1].map(at), .006, 8, 4), 0x56703a, 0x7f9a4a, () => .5));
        for (let i = 0; i < 6; i++) { const t = .5 + i * .1, p = at(t), size = .055 * height * 1.5 * (1.1 - i * .09); b.add(kit.mat.petal, blossom(5, size, color, 0xe04a7a, .25).rotateX(1.25).rotateY(s * .4 + (i % 2 ? .5 : -.4)).translate(p[0], p[1] - .02, p[2] + .02)); }
    }
    for (let i = 0; i < 5; i++) b.add(kit.mat.leaf, paddle(kit, { length: .22, width: .075, rise: .5, droop: .9, color: palette.dark, stalk: .05 }).rotateY(i * 1.3).translate(0, .13, 0));
    return b;
}

// ---------------------------------------------------------------- lanterns and lamps
const ribs = (kit, profile, count, r) => Array.from({ length: count }, (_, i) => kit.tube(profile.map(([x, y]) => [x * 1.02, y, 0]), r, profile.length, 3).rotateY(i / count * TAU));
/** Hangs from the origin. kind: 'onion', 'drum', 'star' (the paper star of Goan verandas). ``fine``: more detail for near lanterns. */
export function lantern(kit, kind = 'onion', fine = false) {
    const b = kit.batch(), { brass, pearl } = kit.mat, s = fine ? 2 : 1;
    if (kind === 'onion') {
        const body = [[.07, -.56], [.155, -.48], [.197, -.37], [.175, -.26], [.07, -.145]];
        b.add(pearl, kit.lathe(0, 0, 0, body, 8 * s, fine ? 9 : 0)).add(brass, kit.lathe(0, 0, 0, [[.085, -.15], [.075, -.11], [.03, -.06], [.012, -.02], [.012, 0]], 6 * s), kit.lathe(0, 0, 0, [[0, -.66], [.018, -.63], [.03, -.585], [.078, -.56]], 6 * s), ...ribs(kit, body, fine ? 10 : 5, fine ? .0055 : .008));
        if (fine) b.add(brass, kit.ring(0, -.37, 0, .2, .008, 20), kit.ring(0, .02, 0, .03, .006, 10, false));
    } else if (kind === 'drum') {
        b.add(pearl, kit.lathe(0, 0, 0, [[.115, -.5], [.115, -.14]], 6)).add(kit.mat.screen, kit.lathe(0, 0, 0, [[.135, -.5], [.135, -.14]], 6));
        b.add(brass, kit.lathe(0, 0, 0, [[.16, -.15], [.15, -.13], [.1, -.09], [.04, -.05], [.015, -.02], [.015, 0]], 6), kit.lathe(0, 0, 0, [[0, -.58], [.05, -.55], [.15, -.515], [.15, -.49]], 6), ...Array.from({ length: 6 }, (_, i) => kit.cylinder(0, -.5, -.14, .14, .007, .007, 4).rotateY(i / 6 * TAU)));
    } else {
        const g = new THREE.IcosahedronGeometry(1, 0), p = g.attributes.position, pos = [], uv = [], v = (i) => new THREE.Vector3().fromBufferAttribute(p, i);
        for (let i = 0; i < p.count; i += 3) { const [a, c, d] = [v(i), v(i + 1), v(i + 2)], tip = a.clone().add(c).add(d).normalize().multiplyScalar(.3); for (const q of [a, c, d]) q.multiplyScalar(.125); for (const [x, y] of [[a, c], [c, d], [d, a]]) { pos.push(...x, ...y, ...tip); uv.push(0, 0, 1, 0, .5, 1); } }
        const body = new THREE.BufferGeometry(); body.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3)); body.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2)); body.computeVertexNormals();
        b.add(pearl, body.translate(0, -.34, 0)).add(brass, kit.cylinder(0, -.1, 0, 0, .008, .008, 4));
    }
    return b;
}
/** Lantern on a scrolled wall arm; the wall is behind it. */
export function sconce(kit) {
    const b = kit.batch(), { brass } = kit.mat;
    b.add(brass, kit.soft(-.06, .06, -.2, .2, 0, .03, .02), kit.sphere(0, -.2, .02, .03, 6), kit.sphere(0, .2, .02, .03, 6), kit.tube([[0, -.1, .03], [0, -.17, .12], [0, -.05, .22], [0, .12, .24], [0, .2, .2], [0, .17, .15]], .011, 12, 4));
    return b.put(lantern(kit, 'onion'), kit.at(0, .13, .24, 0, .62));
}
export function tableLamp(kit, { height = .62, base = kit.mat.brass, shade = kit.mat.silkShade } = {}) {
    const h = height, pleats = kit.seg(48);
    return kit.batch().add(base, kit.lathe(0, 0, 0, [[.1, 0], [.1, .02], [.05, .05], [.035, .09], [.085, .18 * h / .62], [.1, .24 * h / .62], [.06, .32 * h / .62], [.022, .36 * h / .62], [.018, .42 * h / .62]], kit.seg(18), 18))
        .add(kit.mat.brass, kit.cylinder(0, .4 * h / .62, h * 1.02, 0, .008), kit.sphere(0, h * 1.04, 0, .016, 8), kit.ring(0, h * .62, 0, .205, .005))
        .add(shade, kit.sheet(pleats, 3, (u, v) => { const r = lerp(.205, .125, v) + (Math.round(u * pleats) % 2) * .009, a = -u * TAU; return [Math.cos(a) * r, lerp(.62, 1, v) * h, Math.sin(a) * r]; }, [1, 1], true));
}
export const candle = (kit, h = .09) => kit.batch().add(kit.mat.crystal, kit.lathe(0, 0, 0, [[.035, 0], [.042, .02], [.04, h]], kit.seg(12))).add(kit.mat.white, kit.cylinder(0, .006, h * .55, 0, .026, .026, 10)).add(kit.mat.lamp, kit.lathe(0, 0, 0, [[.001, h * .6], [.006, h * .75], [.001, h * 1.1]], 6));

// ---------------------------------------------------------------- seating
const leg = (kit, x, z, h = .14) => kit.lathe(x, 0, z, [[.014, 0], [.02, .015], [.016, h * .4], [.03, h * .75], [.034, h]], kit.seg(10));
/** Sofa with a channel-stitched back that wraps around the seat. */
export function sofa(kit, { width = 2.3, depth = .95, fabric = kit.velvet(palette.navy), accents = [kit.silk(0xc8923e, 0xf0cf94), kit.velvet(palette.coral)], seats = 3 } = {}) {
    const b = kit.batch(), w = width / 2, d = depth / 2, r = .3, inner = .17, channels = Math.round(width * 9 + 12);
    b.add(kit.mat.brass, ...[-1, 1].flatMap((s) => [leg(kit, s * (w - .18), d - .14), leg(kit, s * (w - .18), -d + .14)]), kit.soft(-w + .06, w - .06, .13, .155, -d + .06, d - .06, .01));
    b.add(fabric, kit.soft(-w + .03, w - .03, .15, .31, -d + .03, d - .02, .05));
    // Horseshoe: front of one arm, round the back, front of the other arm
    const path = (t) => { const side = depth - r, round = r * PI / 2, back = width - 2 * r, total = 2 * side + 2 * round + back; let s = t * total;
        if (s < side) return [-w, d - s, -1, 0]; s -= side; if (s < round) { const a = s / r; return [-w + r - r * Math.cos(a), -d + r - r * Math.sin(a), -Math.cos(a), -Math.sin(a)]; } s -= round;
        if (s < back) return [-w + r + s, -d, 0, -1]; s -= back; if (s < round) { const a = s / r; return [w - r + r * Math.sin(a), -d + r - r * Math.cos(a), Math.sin(a), -Math.cos(a)]; } s -= round; return [w, -d + r + s, 1, 0]; };
    const high = (z) => lerp(.6, .84, THREE.MathUtils.smoothstep(-z, -d + .25, d - .25)), n = kit.small ? channels * 2 : channels * 4;
    b.add(fabric, kit.sheet(n, 8, (u, v) => {
        const [x, z, nx, nz] = path(u), top = high(z), rows = [[.0, .16], [.0, .4], [.0, .8], [.03, .96], [.085, 1], [.14, .96], [inner, .84], [inner, .6], [inner, .3]], [o, h] = rows[Math.round(v * 8)], pinch = .022 * Math.abs(Math.sin(u * channels * PI)) ** .6, out = v > .4 ? o + (v > .7 ? pinch - .02 : 0) : o - pinch + .02;
        return [x - nx * out, h < .2 ? .15 : h * top, z - nz * out];
    }, [width * 2.4, 1.2]));
    for (const s of [-1, 1]) b.add(fabric, kit.soft(s * w - s * inner, s * w, .15, .595, d - .05, d + .03, .03));
    const each = (width - inner * 2 - .02) / seats; for (let i = 0; i < seats; i++) b.add(fabric, kit.soft(-w + inner + .01 + i * each, -w + inner + .01 + (i + 1) * each - .012, .3, .46, -d + inner, d + .03, .055, .025));
    const pillow = (x, mat, turn, size = .42) => b.add(mat, kit.soft(-size / 2, size / 2, -size / 2, size / 2, -.05, .05, .05, .045).rotateX(-.28).rotateY(turn).translate(x, .68, -d + inner + .14));
    pillow(-w + .48, accents[0], .3); pillow(-w + .8, accents[1], -.15, .36); pillow(w - .5, accents[0], -.3); return b;
}
/** Carved planter's chair with a cane back. */
export function armchair(kit, { fabric = kit.velvet(palette.plum), wood = kit.mat.rosewood, accent = kit.silk(0xc8923e, 0xf0cf94) } = {}) {
    const b = kit.batch();
    for (const s of [-1, 1]) {
        b.add(wood, kit.lathe(s * .33, 0, .3, [[.016, 0], [.024, .03], [.018, .07], [.032, .12], [.02, .2], [.03, .27], [.026, .36], [.02, .5], [.03, .58], [.026, .62]], kit.seg(10)), kit.tube([[s * .31, 0, -.36], [s * .31, .3, -.3], [s * .31, .62, -.36], [s * .3, .98, -.47]], .024, 12, 7));
        b.add(wood, kit.tube([[s * .31, .66, -.36], [s * .36, .67, -.1], [s * .37, .645, .18], [s * .345, .62, .36], [s * .345, .56, .4]], .03, 14, 8), kit.soft(s * .33 - .018, s * .33 + .018, .25, .33, -.3, .3, .012));
        b.add(kit.mat.brass, kit.ring(s * .33, .12, .3, .031, .006, 12), kit.sphere(s * .33, .015, .3, .022, 8));
    }
    b.add(wood, kit.soft(-.33, .33, .25, .33, .28, .32, .015), kit.soft(-.31, .31, .25, .33, -.33, -.29, .015), kit.tube([[-.3, .98, -.47], [-.16, 1.03, -.485], [0, 1.06, -.49], [.16, 1.03, -.485], [.3, .98, -.47]], .03, 14, 8), kit.box(-.29, .29, .42, .455, -.335, -.3));
    b.add(kit.mat.cane, kit.sheet(6, 4, (u, v) => [lerp(-.29, .29, u), lerp(.45, 1.02, v), lerp(-.32, -.48, v * v * .5 + v * .5) - .03 * Math.sin(u * PI)], [.58, .58]));
    b.add(fabric, kit.soft(-.31, .31, .32, .46, -.29, .33, .05, .03), kit.soft(-.25, .25, -.2, .2, -.05, .05, .05, .04).rotateX(-.24).translate(0, .66, -.27));
    b.add(accent, kit.soft(-.2, .2, -.09, .09, -.045, .045, .045, .02).rotateX(-.24).translate(0, .57, -.17));
    return b;
}
/** Dining chair: round cane medallion back, velvet seat. */
export function diningChair(kit, { fabric = kit.velvet(palette.teal), wood = kit.mat.rosewood } = {}) {
    const b = kit.batch();
    for (const s of [-1, 1]) b.add(wood, kit.lathe(s * .2, 0, .19, [[.012, 0], [.018, .03], [.014, .08], [.02, .3], [.028, .36], [.022, .42]], 7), kit.tube([[s * .19, 0, -.25], [s * .18, .25, -.2], [s * .17, .46, -.2], [s * .13, .6, -.235]], .016, 7, 5));
    b.add(wood, kit.ring(0, 0, 0, .215, .018, kit.seg(24), false).scale(1, 1.1, 1).rotateX(-.16).translate(0, .79, -.265), kit.cylinder(0, .38, .44, 0, .235, .24, kit.seg(18)));
    b.add(kit.mat.cane, new THREE.CircleGeometry(.21, kit.seg(20)).scale(1, 1.1, 1).rotateX(-.16).translate(0, .79, -.265));
    b.add(fabric, kit.lathe(0, 0, 0, [[0, .5], [.14, .497], [.215, .475], [.235, .445], [.225, .43]], kit.seg(18)));
    return b;
}
export function barStool(kit, { fabric = kit.velvet(palette.navy) } = {}) {
    const b = kit.batch(), { brass } = kit.mat;
    b.add(brass, kit.lathe(0, 0, 0, [[.21, 0], [.21, .015], [.07, .035], [.026, .07], [.026, .38], [.04, .4], [.026, .42], [.026, .66], [.1, .7]], kit.seg(18)), kit.ring(0, .28, 0, .17, .011), ...[0, 1, 2, 3].map((i) => kit.box(.02, .17, .272, .288, -.007, .007).rotateY(i * PI / 2)));
    b.add(fabric, kit.lathe(0, 0, 0, [[.17, .69], [.205, .72], [.21, .77], [.18, .8], [0, .81]], kit.seg(20)), kit.sheet(kit.seg(30), 6, (u, v) => { const a = lerp(.35, PI - .35, u), rows = [[.2, .7], [.22, .84], [.215, 1.02], [.19, 1.05], [.165, 1.02], [.165, .84], [.17, .72]], [r, h] = rows[Math.round(v * 6)]; return [Math.cos(a) * r, h, -Math.sin(a) * r]; }));
    return b.add(brass, kit.tube(Array.from({ length: 9 }, (_, i) => { const a = lerp(.35, PI - .35, i / 8); return [Math.cos(a) * .222, .845, -Math.sin(a) * .222]; }), .007, 18, 5));
}
export const ottoman = (kit, { radius = .34, fabric = kit.velvet(palette.coral) } = {}) => kit.batch()
    .add(fabric, kit.sheet(kit.seg(72), 6, (u, v) => { const [k, h] = [[.94, .08], [1, .2], [1, .34], [.95, .4], [.7, .43], [.35, .44], [0, .44]][Math.round(v * 6)], a = -u * TAU, r = radius * k * (1 - .035 * Math.abs(Math.sin(u * 18 * PI)) * (v < .7 ? 1 : 0)); return [Math.cos(a) * r, h, Math.sin(a) * r]; }, [2, .6], true))
    .add(kit.mat.brass, kit.cylinder(0, 0, .08, 0, radius * .88), kit.ring(0, .085, 0, radius * .95, .008));

// ---------------------------------------------------------------- tables
export function roundTable(kit, { radius = .5, height = .44, top = kit.mat.marble } = {}) {
    const r = radius, h = height, b = kit.batch().add(top, kit.lathe(0, 0, 0, [[0, h], [r * .97, h], [r, h - .008], [r, h - .022], [r * .95, h - .036], [0, h - .036]], kit.seg(40)));
    b.add(kit.mat.brass, kit.ring(0, h - .034, 0, r * .955, .008, 40), kit.lathe(0, 0, 0, [[r * .58, 0], [r * .6, .012], [r * .5, .03], [r * .24, .05], [r * .14, .12], [r * .1, h * .5], [r * .16, h * .82], [r * .4, h - .04]], kit.seg(24)), ...Array.from({ length: 8 }, (_, i) => kit.tube([[r * .5, .02, 0], [r * .3, h * .35, 0], [r * .28, h * .6, 0], [r * .62, h - .045, 0]], .009, 10, 5).rotateY(i * PI / 4)));
    return b;
}
export function sideTable(kit, { radius = .24, height = .56, top = kit.mat.honey } = {}) {
    return kit.batch().add(top, kit.lathe(0, 0, 0, [[0, height], [radius, height], [radius, height - .02], [0, height - .02]], kit.seg(28))).add(kit.mat.brass, kit.ring(0, height - .01, 0, radius + .004, .011), kit.lathe(0, 0, 0, [[radius * .75, 0], [radius * .75, .012], [.03, .035], [.016, .08], [.016, height * .45], [.03, height * .5], [.016, height * .55], [.016, height - .06], [.07, height - .02]], kit.seg(18)));
}
/** Long table or chest with turned legs. */
export function consoleTable(kit, { width = 1.6, depth = .42, height = .84, wood = kit.mat.rosewood, top = kit.mat.marble, drawers = 3 } = {}) {
    const b = kit.batch(), w = width / 2, d = depth / 2, h = height;
    b.add(top, kit.soft(-w - .02, w + .02, h - .035, h, -d - .01, d + .02, .012)).add(wood, kit.box(-w, w, h - .2, h - .035, -d, d), kit.box(-w + .05, w - .05, .12, .15, -d + .04, d - .04));
    for (const x of [-1, 1]) for (const z of [-1, 1]) b.add(wood, kit.lathe(x * (w - .05), 0, z * (d - .05), [[.02, 0], [.034, .04], [.022, .09], [.034, .13], [.034, .16], [.02, .2], [.036, .34], [.024, .5], [.034, .56], [.034, h - .2]], kit.seg(12)));
    for (let i = 0; i < drawers; i++) { const x0 = lerp(-w, w, i / drawers) + .025, x1 = lerp(-w, w, (i + 1) / drawers) - .025; b.add(wood, kit.frame(x0 + .015, x1 - .015, h - .175, h - .06, d, [[-.0, .002], [.004, .01], [.012, .008], [.015, 0]])).add(kit.mat.brass, kit.sphere((x0 + x1) / 2, h - .118, d + .014, .014, 8)); }
    return b;
}
/** Linen cloth that falls in folds over a round table. */
export function clothTable(kit, { radius = .5, height = .75, cloth = kit.linen(0xf2f0ec) } = {}) {
    const n = kit.seg(72);
    return kit.batch().add(cloth, kit.sheet(n, 8, (u, v) => {
        const a = u * TAU, [k, h] = [[0, 0], [.6, 0], [.97, 0], [1.01, -.012], [1.03, -.05], [1.05, -.2], [1.08, -.38], [1.11, -.56], [1.13, -.7]][Math.round(v * 8)], fold = v > .4 ? (v - .4) * .16 * (Math.sin(a * 9) + .5 * Math.sin(a * 5 + 1)) : 0, r = radius * (k + fold);
        return [Math.cos(a) * r, height + h, Math.sin(a) * r];
    }, [3, 1.5], true));
}

const BOTTLES = [[[.036, 0], [.038, .16], [.03, .2], [.013, .235], [.012, .3], [.015, .305]], [[.045, 0], [.047, .12], [.034, .17], [.014, .19], [.013, .25], [.016, .255]], [[.032, 0], [.034, .21], [.014, .26], [.013, .33], [.016, .335]], [[.05, 0], [.034, .1], [.014, .14], [.013, .22], [.022, .25]]];
export const bottle = (kit, kind, color = 0xffffff) => kit.batch().add(kit.mat.bottle, tinted(kit.lathe(0, 0, 0, [[0, 0], ...BOTTLES[kind % 4]], 8), color, color, () => 0)).add(kit.mat.brass, kit.cylinder(0, BOTTLES[kind % 4].at(-1)[1] - .035, BOTTLES[kind % 4].at(-1)[1] + .02, 0, .0155, .0155, 8)).add(kit.mat.label, kit.cylinder(0, .06, .11, 0, BOTTLES[kind % 4][1][0] + .0008, BOTTLES[kind % 4][1][0] + .0008, 8));
export const SPIRITS = [0xa8611c, 0x5a1a12, 0x274a30, 0xcdb88c, 0x2a3c62, 0x8a4216, 0xb58f52];
/** Arched, backlit shelf with a few bottles; stands against a wall behind it. */
export function bottleShelf(kit, { width = 1, height = 1.1, rows = 3, seed = 5 } = {}) {
    const b = kit.batch(), w = width / 2, r = random(seed); b.add(kit.mat.backlight, kit.sheet(2, 2, (u, v) => [(u - .5) * width, v * height, .012])).put(arch(kit, { width: width + .16, open: w, spring: height - w, top: height + .1, z0: 0, z1: .16, wall: kit.mat.rosewood, soffit: kit.mat.brass, trims: 1, foot: 0 }), kit.at(0, 0, 0));
    for (let j = 0; j < rows; j++) { const y = j * (height - .12) / rows; b.add(kit.mat.brass, kit.box(-w, w, y, y + .012, .01, .15)); for (let i = 0; i < width * 9; i++) { const x = -w + .07 + i * .105; if (x > w - .06 || (y > height - w && Math.hypot(x, y + .25 - height + w) > w)) continue; b.put(bottle(kit, r() * 4 | 0, SPIRITS[r() * 7 | 0]), kit.at(x, y + .012, .085)); } }
    return b;
}

// ---------------------------------------------------------------- walls, openings, textiles
/** Fluted column with a brass capital of curling leaves. */
export function column(kit, { height = 3.6, radius = .3, shaft = kit.mat.ivory, flutes = 20 } = {}) {
    const b = kit.batch(), R = radius, base = .34, cap = .46, h0 = base, h1 = height - cap, rows = [0, .015, .05, .2, .4, .6, .8, .96, .99, 1], n = kit.small ? flutes * 3 : flutes * 4;
    b.add(kit.mat.honey, kit.box(-R * 1.45, R * 1.45, 0, .14, -R * 1.45, R * 1.45)).add(kit.mat.marble, kit.lathe(0, 0, 0, [[R * 1.4, .14], [R * 1.42, .18], [R * 1.36, .22], [R * 1.14, .25], [R * 1.12, .28], [R * 1.2, .31], [R * 1.12, .34]])).add(kit.mat.brass, kit.ring(0, .265, 0, R * 1.13, .012));
    b.add(shaft, kit.sheet(n, rows.length - 1, (u, v) => { const t = rows[Math.round(v * (rows.length - 1))], a = -u * TAU, cut = THREE.MathUtils.smoothstep(t, .01, .05) * (1 - THREE.MathUtils.smoothstep(t, .96, .99)), r = R * (1 - .13 * t ** 1.6) * (1 - .085 * cut * (1 - Math.abs(Math.cos(u * flutes * PI)) ** 3)); return [Math.cos(a) * r, lerp(h0, h1, t), Math.sin(a) * r]; }, [R * 6.28, h1 - h0], true));
    const c = R * .9, g = kit.mat.gilt, brass = kit.mat.brass;
    b.add(brass, kit.ring(0, h1 + .01, 0, c, .022), kit.lathe(0, h1, 0, [[c * .96, 0], [c * .98, .15], [c * 1.12, .3], [c * 1.5, .39]]));
    const acanthus = (size, lean) => kit.sheet(2, 4, (u, v) => { const x = (u - .5) * 2, w = size * .42 * Math.sin(PI * (.2 + .75 * v)) ** .6 * (1 - .2 * Math.abs(Math.sin(v * 12))); return [x * w, size * Math.sin(v * 1.9) / .95, c * .98 + lean * v ** 2.6 + (1 - x * x) * .02]; }, [.2, .3]);
    for (let i = 0; i < 8; i++) b.add(brass, acanthus(.19, .1).rotateY(i * PI / 4).translate(0, h1 + .02, 0), acanthus(.31, .17).rotateY((i + .5) * PI / 4).translate(0, h1 + .02, 0));
    b.add(g, kit.box(-c * 1.62, c * 1.62, height - .07, height, -c * 1.62, c * 1.62));
    return b;
}
const archPoint = (a, spring, t, cusps) => { const th = PI * (1 - t), r = a * (cusps ? .9 + .13 * Math.abs(Math.sin(th * cusps)) ** .75 : 1); return [Math.cos(th) * r, spring + Math.sin(th) * r]; };
export const archPath = (a, spring, { z = 0, n = 24, legs = true, cusps = 0, foot = 0 } = {}) => [...(legs ? [[-a, foot, z]] : []), ...Array.from({ length: n + 1 }, (_, i) => [...archPoint(a, spring, i / n, cusps), z]), ...(legs ? [[a, foot, z]] : [])];
/** Wall above an arched opening, centred on x 0, from z0 (back) to z1 (front), plus a moulding around the arch on both sides. */
export function arch(kit, { width, open, spring, top, z0 = -.2, z1 = .2, wall = kit.mat.ivory, soffit = wall, trim = kit.mat.brass, cusps = 0, trims = 2, foot = null }) {
    const b = kit.batch(), n = cusps ? cusps * 12 : 24, half = width / 2, q = n / 6, outer = (i) => i <= q ? [-half, lerp(spring, top, i / q)] : i >= n - q ? [half, lerp(spring, top, (n - i) / q)] : [lerp(-half, half, (i - q) / (n - 2 * q)), top];
    const face = (z) => { const g = kit.sheet(n, 4, (u, v) => { const i = Math.round(u * n), p = archPoint(open, spring, u, cusps), o = outer(i); return [lerp(p[0], o[0], v), lerp(p[1], o[1], v), z]; }), p = g.attributes.position; for (let i = 0; i < p.count; i++) g.attributes.uv.setXY(i, p.getX(i), p.getY(i)); return g; };
    b.add(wall, face(z1), face(-z0).rotateY(PI)).add(soffit, kit.sheet(n, 2, (u, v) => [...archPoint(open, spring, u, cusps), lerp(z0, z1, v)], [open * PI, z1 - z0]));
    const moulding = [[0, 0], [.006, .036], [.04, .04], [.05, .022], [.09, 0]];
    if (trims) b.add(trim, kit.sweep(moulding, archPath(open, spring, { z: z1, n, legs: foot !== null, foot, cusps })));
    if (trims > 1) b.add(trim, kit.sweep(moulding, archPath(open, spring, { z: -z0, n, legs: foot !== null, foot, cusps })).rotateY(PI));
    return b;
}
/** Ceiling field with stepped, gilded coffers between x0…x1, z0…z1; ``skip(x, z)`` leaves holes for domes. */
export function coffers(kit, { x0, x1, z0, z1, y, size = 1.35, deep = .26, beam = kit.mat.ivory, panel = kit.mat.navy, trim = kit.mat.gilt, skip = () => false }) {
    const b = kit.batch(), nx = Math.round((x1 - x0) / size), nz = Math.round((z1 - z0) / size), w = (x1 - x0) / nx, d = (z1 - z0) / nz, k = .13, spots = [];
    for (let i = 0; i < nx; i++) for (let j = 0; j < nz; j++) {
        const cx = x0 + (i + .5) * w, cz = z0 + (j + .5) * d; if (skip(cx, cz)) continue;
        const steps = [[0, 0], [k, 0], [k, deep * .5], [k + .1, deep * .5], [k + .12, deep], [k + .17, deep]];
        steps.slice(1).forEach(([b1, h1], s) => { const [b0, h0] = steps[s], a = [w / 2 - b0, d / 2 - b0], c = [w / 2 - b1, d / 2 - b1], mat = s === 0 || s === 1 ? beam : trim;
            b.add(mat, ...[0, 1, 2, 3].map((e) => kit.sheet(1, 1, (u, v) => { const [p, q] = e % 2 ? [0, 1] : [1, 0], o = lerp(a[p], c[p], v), l = lerp(a[q], c[q], v), t = (u * 2 - 1) * l, g = [t, -o]; const [gx, gz] = [[g[0], g[1]], [-g[1], g[0]], [-g[0], -g[1]], [g[1], -g[0]]][e]; return [cx + gx, y + lerp(h0, h1, v), cz + gz]; }, [1.3, Math.hypot(b1 - b0, h1 - h0)]))); });
        const m = k + .17; b.add(panel, new THREE.PlaneGeometry(w - 2 * m, d - 2 * m).rotateX(PI / 2).translate(cx, y + deep, cz)); spots.push(kit.at(cx, y + deep, cz));
    }
    return { batch: b, spots };
}
/** Hanging curtain in deep folds; the wall is behind it. ``tie`` gathers it towards its outer edge (-1 left, 1 right). */
export const curtain = (kit, { width = .7, height = 2.6, folds = 9, depth = .07, tie = 0, fabric = kit.silk(0x1a2a6b, 0x2c4193) } = {}) => {
    const n = folds * (kit.small ? 4 : 7), b = kit.batch();
    b.add(fabric, kit.sheet(n, 14, (u, v) => { const k = tie ? .42 + .58 * Math.abs((v - .42) / (v > .42 ? .58 : .42)) ** 1.5 : 1, x = (u - .5) * width, edge = tie * width / 2; return [edge + (x - edge) * k, v * height, depth * (1 + (tie ? (1 - k) * .5 : 0)) * Math.sin(u * folds * TAU + Math.sin(v * 3) * .3) * (.75 + .25 * Math.sin(v * 2 + u * 9))]; }, [width * 2, height]));
    if (tie) b.add(kit.mat.gilt, kit.ring(0, 0, 0, width * .23, .016, 20).scale(1, 1, .75).translate(tie * width * .29, height * .42, 0));
    return b;
};
export const rug = (kit, w, d, colors) => kit.batch().add(kit.rug(...colors), kit.sheet(Math.ceil(w * 3), Math.ceil(d * 3), (u, v) => [(u - .5) * w, .014, (.5 - v) * d]));
/** Panelled wall part facing +Z: field, raised mouldings. panels: [[x0, x1, y0, y1], …]. */
export const PANEL = [[-.05, .001], [-.044, .018], [-.028, .026], [-.014, .02], [-.008, .03], [0, .012], [0, 0]];
/** Moulding along a wall that faces +Z at height y; profile [[up, out], …]. */
export const rail = (kit, x0, x1, y, z, profile) => kit.sheet(Math.max(1, Math.ceil((x1 - x0) / .7)), profile.length - 1, (u, v) => { const [up, out] = profile[Math.round(v * (profile.length - 1))]; return [lerp(x0, x1, u), y + up, z + out]; }, [x1 - x0, .2]);
export const SKIRT = [[0, .03], [.14, .03], [.17, .02], [.19, .025], [.2, 0]], DADO = [[0, 0], [.01, .03], [.03, .045], [.05, .035], [.06, 0]], CROWN = [[-.34, 0], [-.32, .03], [-.26, .035], [-.2, .07], [-.12, .16], [-.06, .19], [-.05, .24], [0, .25]];

/**
 * One bay of a palace wall, facing +Z: panelled dado, piers and an arched niche with a tile picture, a shell window or nothing
 * (an open arch). Sits on x −width/2 … width/2 and is 25 cm thick.
 */
export function wallBay(kit, { width = 3.72, height = 6, open = 1.2, spring = 3, foot = .95, fill = 'mural', seed = 3, wall = kit.mat.ivory, dado = kit.mat.walnut, cusps = 0, frames = true }) {
    const b = kit.batch(), w = width / 2, back = -.25;
    if (foot) {
        b.add(dado, kit.box(-w, w, 0, foot, back, .02), rail(kit, -w, w, 0, .02, SKIRT)).add(kit.mat.brass, rail(kit, -w, w, foot - .05, .02, DADO));
        const n = Math.max(2, Math.round(width / 1.1)); for (let i = 0; i < n; i++) b.add(dado, kit.frame(lerp(-w, w, i / n) + .12, lerp(-w, w, (i + 1) / n) - .12, .3, foot - .14, .02, PANEL));
    }
    b.add(wall, kit.box(-w, -open, foot, spring, back, 0), kit.box(open, w, foot, spring, back, 0)).put(arch(kit, { width, open, spring, top: height, z0: back, z1: 0, wall, cusps, trims: 1, foot }), kit.at(0, 0, 0));
    if (frames) for (const s of [-1, 1]) b.add(kit.mat.gilt, kit.frame(s * (open + w) / 2 - (w - open) * .28, s * (open + w) / 2 + (w - open) * .28, foot + .25, spring - .1, 0, PANEL.map(([o, h]) => [o * .6, h * .6])));
    if (fill === 'mural') b.put(mural(kit, open * 2, spring + open - foot, { seed }), kit.at(0, foot, -.14));
    if (fill === 'window') {
        b.add(kit.mat.shell, kit.sheet(4, 6, (u, v) => [(u - .5) * open * 2, lerp(foot, spring + open, v), -.14], [open * 2, spring + open - foot]));
        b.add(kit.mat.rosewood, kit.box(-.03, .03, foot, spring + open, -.15, -.1), kit.box(-open, open, spring - .03, spring + .03, -.15, -.1), ...[-.5, .5].map((x) => kit.box(x * open - .018, x * open + .018, foot, spring, -.15, -.11)), ...[.3, .6, .9, 1.2, 1.5, 1.8].slice(0, 4).map((a) => kit.box(-.015, .015, .1, open, -.15, -.11).rotateZ((a - .75) * 1.5).translate(0, spring, 0)), kit.soft(-open, open, foot, foot + .05, -.15, .1, .02));
    }
    return b;
}

/** Blue-and-white tile picture of the bay: palms, sails, scalloped border. Aspect = width / height. */
export function mural(kit, width, height, { seed = 3, across = Math.round(width / .15) } = {}) {
    const name = `mural${seed}-${width}-${height}`, H = 1024, W = Math.round(H * Math.min(1, width / height)), tall = Math.round(W * height / width);
    const draw = (g, w) => {
        const h = tall, r = random(seed * 991), blue = (a, d = 0) => `rgba(${18 - d},${50 - d},${140 - d},${Math.min(1, a * 1.35)})`, horizon = h * .56; g.fillStyle = '#f3eee4'; g.fillRect(0, 0, w, h);
        for (let i = 0; i < 26; i++) { const y = horizon * (.1 + i / 30), x = r() * w, l = w * (.2 + r() * .4); g.strokeStyle = blue(.05 + r() * .09); g.lineWidth = 4 + r() * 14; g.beginPath(); g.moveTo(x - l, y); g.bezierCurveTo(x - l / 2, y - 14, x + l / 2, y + 14, x + l, y); g.stroke(); }
        g.fillStyle = blue(.12); g.beginPath(); g.arc(w * .62, horizon - h * .05, h * .075, 0, 7); g.fill(); g.strokeStyle = blue(.5); g.lineWidth = 3; g.stroke();
        for (let i = 0; i < 16; i++) { const a = i / 16 * TAU; g.beginPath(); g.moveTo(w * .62 + Math.cos(a) * h * .085, horizon - h * .05 + Math.sin(a) * h * .085); g.lineTo(w * .62 + Math.cos(a) * h * .11, horizon - h * .05 + Math.sin(a) * h * .11); g.stroke(); }
        g.fillStyle = blue(.3); g.beginPath(); g.moveTo(0, horizon); for (let x = 0; x <= w; x += 12) g.lineTo(x, horizon - h * .035 * (1 + Math.sin(x * .011 + seed) + .4 * Math.sin(x * .043))); g.lineTo(w, horizon); g.fill();
        for (let i = 0; i < 150; i++) { const t = r(), y = horizon + t * (h - horizon) * .62, x = r() * w, l = 14 + t * 60; g.strokeStyle = blue(.16 + r() * .4); g.lineWidth = 1.5 + t * 4; g.beginPath(); g.moveTo(x, y); g.quadraticCurveTo(x + l / 2, y - 7 - t * 8, x + l, y); g.stroke(); }
        const sail = (x, y, s) => { g.fillStyle = blue(.85); g.beginPath(); g.moveTo(x - 60 * s, y); g.quadraticCurveTo(x, y + 34 * s, x + 66 * s, y - 8 * s); g.lineTo(x + 54 * s, y + 4 * s); g.quadraticCurveTo(x, y + 40 * s, x - 50 * s, y + 16 * s); g.fill(); g.fillStyle = blue(.45); g.beginPath(); g.moveTo(x, y - 4 * s); g.lineTo(x - 6 * s, y - 130 * s); g.quadraticCurveTo(x + 62 * s, y - 70 * s, x + 50 * s, y - 14 * s); g.fill(); g.strokeStyle = blue(.95); g.lineWidth = 3 * s; g.stroke(); };
        sail(w * .36, horizon + h * .05, h / 1000); sail(w * .8, horizon + h * .015, h / 2100); sail(w * .16, horizon + h * .02, h / 2400);
        const palmTree = (x, y, s, lean) => { g.strokeStyle = blue(.92, 10); g.lineWidth = 13 * s; g.beginPath(); g.moveTo(x, y); const tx = x + lean * 150 * s, ty = y - 400 * s; g.quadraticCurveTo(x + lean * 20 * s, y - 220 * s, tx, ty); g.stroke(); for (let i = 0; i < 11; i++) { const a = -PI * .5 + (i - 5) * .52, l = (150 + r() * 40) * s; for (let k = 0; k < 18; k++) { const t = k / 17, px = tx + Math.cos(a) * l * t, py = ty + Math.sin(a) * l * t * .8 + 120 * s * t * t; g.lineWidth = 4.2 * s; g.strokeStyle = blue(.55 + .4 * r()); g.beginPath(); g.moveTo(px, py); g.lineTo(px + Math.cos(a + .5) * 34 * s * (1 - t * .6), py + 34 * s * (1.1 - t * .5)); g.stroke(); } } };
        palmTree(w * .12, h * .93, h / 820, .5); palmTree(w * .9, h * .95, h / 760, -.45); palmTree(w * .74, h * .86, h / 1250, .3);
        g.fillStyle = blue(.6); g.beginPath(); g.moveTo(0, h); for (let x = 0; x <= w; x += 10) g.lineTo(x, h * .9 - 18 * Math.sin(x * .013 + 2) - 8 * Math.sin(x * .05)); g.lineTo(w, h); g.fill();
        for (let i = 0; i < 60; i++) { const x = r() * w, y = h * (.89 + r() * .1), s = 16 + r() * 26; g.strokeStyle = r() > .4 ? blue(.95, 14) : '#e9e4da'; g.lineWidth = 3; for (let k = -2; k < 3; k++) { g.beginPath(); g.moveTo(x, y); g.quadraticCurveTo(x + k * s * .3, y - s * .8, x + k * s * .7, y - s); g.stroke(); } }
        const m = h * .045; g.fillStyle = blue(.92); g.fillRect(0, 0, w, m); g.fillRect(0, h - m, w, m); g.fillRect(0, 0, m, h); g.fillRect(w - m, 0, m, h); g.fillStyle = '#efe9dd';
        for (let x = m * .9; x < w; x += m * .9) for (const y of [m / 2, h - m / 2]) { g.beginPath(); g.arc(x, y, m * .27, 0, 7); g.fill(); } for (let y = m * .9; y < h; y += m * .9) for (const x of [m / 2, w - m / 2]) { g.beginPath(); g.arc(x, y, m * .27, 0, 7); g.fill(); }
        g.strokeStyle = '#d9a83c'; g.lineWidth = m * .12; g.strokeRect(m * 1.15, m * 1.15, w - m * 2.3, h - m * 2.3); g.strokeStyle = blue(.8); g.lineWidth = m * .08; g.strokeRect(m * 1.4, m * 1.4, w - m * 2.8, h - m * 2.8);
        const t = w / across; for (let x = 0; x < w; x += t) for (let y = 0; y < h; y += t) { g.fillStyle = `rgba(${r() > .5 ? '255,250,235' : '70,80,120'},${r() * .075})`; g.fillRect(x, y, t, t); } g.strokeStyle = 'rgba(70,74,96,.34)'; g.lineWidth = 1.3; for (let x = 0; x < w; x += t) { g.beginPath(); g.moveTo(x, 0); g.lineTo(x, h); g.stroke(); } for (let y = 0; y < h; y += t) { g.beginPath(); g.moveTo(0, y); g.lineTo(w, y); g.stroke(); }
    };
    const mat = kit.material(name, { roughness: .13, shade: true }); mat.map ??= kit.texture(W, draw, { height: tall });
    return kit.batch().add(mat, kit.sheet(Math.ceil(width * 2), Math.ceil(height * 2), (u, v) => [(u - .5) * width, v * height, 0]));
}

// ---------------------------------------------------------------- garden
/** Small leaves all over a form: ``form(r)`` gives a point and the way out, [x, y, z, nx, ny, nz]. They share the light of the form, so a clipped hedge reads as one body. */
const foliage = (count, form, { size = .135, color = [0x2a5f30, 0x7ab356], seed = 6 } = {}) => {
    const pos = [], nor = [], share = [], r = random(seed), V = (...p) => new THREE.Vector3(...p);
    for (let i = 0; i < count; i++) {
        const q = form(r), p = V(...q.slice(0, 3)), n = V(...q.slice(3)).normalize(), t = V(r() - .5, r() - .3, r() - .5).cross(n).normalize(), s = V().crossVectors(n, t), l = size * (.7 + r() * .6), light = .15 + r() * .55 + .3 * Math.max(0, n.y), lean = V(r() - .5, r() - .1, r() - .5).multiplyScalar(.9).add(n).normalize();
        const tip = p.clone().addScaledVector(t, l).addScaledVector(n, l * .55), edge = (k) => p.clone().addScaledVector(t, l * .45).addScaledVector(s, k * l * .3).addScaledVector(n, l * .35);
        for (const v of [p, tip, edge(1), p, edge(-1), tip]) { pos.push(...v); nor.push(...lean); share.push(v === p ? light * .4 : light); }
    }
    const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3)); g.setAttribute('normal', new THREE.Float32BufferAttribute(nor, 3)); g.setAttribute('uv', new THREE.Float32BufferAttribute(new Float32Array(share.length * 2), 2));
    return tinted(g, ...color, (i) => share[i]);
};
/** One length of clipped hedge along X. */
export function hedge(kit, { width = 1.2, height = .55, depth = .5, leaves = kit.small ? 80 : 120 } = {}) {
    const w = width / 2, d = depth / 2, h = height, top = depth / (depth + 2 * height);
    return kit.batch().add(kit.mat.leaf, tinted(kit.box(-w, w, 0, h - .03, -d + .03, d - .03), 0x193c20, 0x193c20, () => 0), foliage(leaves, (r) => { const x = (r() * 2 - 1) * w, s = r() > .5 ? 1 : -1; return r() < top ? [x, h - .03, (r() * 2 - 1) * d, 0, 1, 0] : [x, r() * h, s * (d - .03), 0, .1, s]; }));
}
/** Round shrub full of flowers; ``tint`` of scatter colours them. */
export function shrub(kit, { radius = .5, leaves = kit.small ? 60 : 100, flowers = kit.small ? 12 : 20, seed = 8 } = {}) {
    const b = kit.batch(), r = random(seed), dome = (q, out = 1) => { const y = q() ** .8, a = q() * TAU, l = Math.sqrt(1 - y * y), k = radius * out * (.9 + .12 * Math.sin(a * 3 + y * 5)); return [Math.cos(a) * l * k, y * k * .95 + radius * .12, Math.sin(a) * l * k, Math.cos(a) * l, y + .1, Math.sin(a) * l]; };
    b.add(kit.mat.leaf, tinted(kit.sphere(0, radius * .1, 0, radius * .84, 8), 0x193c20, 0x193c20, () => 0), foliage(leaves, dome, { size: radius * .34, seed }));
    for (let i = 0; i < flowers; i++) { const [x, y, z, nx, ny, nz] = dome(r, 1.1); b.add(kit.mat.petal, blossom(5, radius * .2, 0xffffff, 0xffc86a, .35).applyQuaternion(new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), new THREE.Vector3(nx, ny + .2, nz).normalize())).translate(x, y, z)); }
    return b;
}
export function fern(kit, { size = .9, fronds = kit.small ? 7 : 10, seed = 12 } = {}) {
    const b = kit.batch(), r = random(seed);
    for (let i = 0; i < fronds; i++) b.add(kit.mat.leaf, frond({ length: size * (.8 + r() * .35), rise: 1.25 - (i % 3) * .3, droop: 1.15, pairs: 10, leaf: .42, width: .06, color: palette.areca }).rotateY(i * 2.4));
    return b;
}
/** Lotus in flower with its two pads, floating at the origin. */
export function lotus(kit, { size = .17, color = 0xffd9e4 } = {}) {
    const b = kit.batch().add(kit.mat.leaf, pad(kit, size * 1.5), pad(kit, size * 1.05).rotateY(2.4).translate(-size * 1.5, .001, size * .6));
    return b.add(kit.mat.petal, ...[[9, 1, .3], [8, .8, .75], [6, .5, 1.3]].map(([n, k, cup], i) => blossom(n, size * k, color, 0xffc45a, cup).rotateY(i * .4).translate(0, .012, 0)));
}
/** Stone fountain: a wide bowl on a turned foot, a small one above, both brim full, with a thin veil of water between them. */
export function fountain(kit, { radius = .95, height = 1.55, stone = kit.mat.honey } = {}) {
    const r = radius, h = height, disc = (k, y) => new THREE.CircleGeometry(r * k, 28).rotateX(-PI / 2).translate(0, h * y, 0);
    return kit.batch().add(stone, kit.lathe(0, 0, 0, [[r * .5, 0], [r * .5, h * .05], [r * .4, h * .08], [r * .2, h * .13], [r * .16, h * .2], [r * .25, h * .27], [r * .6, h * .33], [r * .92, h * .42], [r * 1.05, h * .47], [r * 1.05, h * .5], [r * .97, h * .5], [r * .94, h * .44]], kit.seg(36)),
        kit.lathe(0, 0, 0, [[r * .17, h * .46], [r * .1, h * .52], [r * .07, h * .62], [r * .13, h * .7], [r * .34, h * .76], [r * .43, h * .82], [r * .43, h * .84], [r * .38, h * .84], [r * .36, h * .8]], kit.seg(24)), kit.lathe(0, 0, 0, [[r * .07, h * .8], [r * .04, h * .88], [r * .08, h * .93], [0, h]], 10))
        .add(kit.mat.water, disc(.96, .475), disc(.38, .825)).add(kit.mat.glass, kit.lathe(0, 0, 0, [[r * .43, h * .84], [r * .48, h * .78], [r * .52, h * .66], [r * .54, h * .48]], 24));
}
/** Fireflies over the planting, only at night: ``spots`` [[x, y, z], …]. Their clock is material.uniforms.time. */
export function fireflies(kit, spots) {
    const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.Float32BufferAttribute(spots.flat(), 3));
    return new THREE.Points(g, new THREE.ShaderMaterial({
        transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, uniforms: { time: { value: 0 }, lampLight: kit.lampLight },
        vertexShader: `uniform float time, lampLight; varying float shine; void main(){ float k = fract(sin(dot(position.xz, vec2(12.99, 78.23))) * 437.5), t = time * (.25 + k * .3) + k * 40.;
            vec4 p = modelViewMatrix * vec4(position + vec3(sin(t) + sin(t * 2.3) * .4, sin(t * 1.7) * .4, cos(t * .8) + sin(t * 1.9) * .3) * .6, 1.); float beat = sin(time * (.9 + k) + k * 60.);
            shine = smoothstep(-.1, .8, beat) * smoothstep(.35, 1., lampLight); gl_Position = projectionMatrix * p; gl_PointSize = clamp(projectionMatrix[1][1] * 34. / -p.z, 2., 26.) * step(.01, shine); }`,
        fragmentShader: 'varying float shine; void main(){ float d = length(gl_PointCoord - .5) * 2., glow = max(0., 1. - d); gl_FragColor = vec4((vec3(1.5, 1.15, .35) * glow * glow + vec3(5., 4.4, 2.2) * smoothstep(.7, 1., glow)) * shine, 1.);\n#include <tonemapping_fragment>\n#include <colorspace_fragment>\n }',
    }));
}
