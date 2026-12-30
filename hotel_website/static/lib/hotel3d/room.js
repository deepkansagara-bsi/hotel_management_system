// A guest room in four styles, one for each kind of room type. Own origin at the door; you walk in along −Z towards the balcony and the bay.
import { THREE } from './kit.js';
import * as D from './decor.js';

const PI = Math.PI, V = (x, y, z) => new THREE.Vector3(x, y, z), lerp = THREE.MathUtils.lerp, TOP = 2.8, DEEP = 9, BATH = -.62;
const STYLES = {
    standard: { wall: (k) => k.silk(0x1c6a76, 0x2f8b95), dado: (k) => k.mat.rosewood, main: 0x1d6f6e, second: 0xefe3d0, silk: [0x1d6f6e, 0x3f9a94], accent: 0xc8923e, rug: [0xe9dcc4, 0x1d6f6e, 0x8fb8a8, 0xc99a52], tile: [0x1c6f7a, 0xe0a93c], beds: [[-5, 1.6]], art: 5 },
    deluxe: { wall: (k) => k.silk(0x22358a, 0x3a52b4), dado: (k) => k.mat.walnut, main: 0x1a2a6b, second: 0xe9d9bd, silk: [0x17235c, 0x3a4fa0], accent: 0xd09a44, rug: [0x1a2352, 0x7a5a2c, 0xdac8a6, 0xc99a52], tile: [0x1c3f94, 0xe0a93c], beds: [[-5, 1.95]], art: 12 },
    family: { wall: (k) => k.silk(0xc4563f, 0xdd7a5c), dado: (k) => k.tiles(0x1c7a78, 0xe2644a), main: 0xd0604a, throw: 0x1f7f78, second: 0x1f7f78, silk: [0xc4503f, 0xea8a68], accent: 0x2a8a86, rug: [0xf0dfc6, 0xd0604a, 0x2a8a86, 0xe9a94e], tile: [0x1c7a78, 0xe2644a], beds: [[-4.12, 1.36], [-6.12, 1.36]], art: 9 },
    suite: { wall: (k) => k.silk(0x743063, 0x98508a), dado: (k) => k.mat.rosewood, main: 0x6d2f5b, second: 0xf0e2c6, silk: [0x5a2249, 0x8f4a78], accent: 0xd8a24a, rug: [0x54203f, 0xc99a52, 0xead9b8, 0xd8a24a], tile: [0x6d2f5b, 0xe0a93c], beds: [[-5, 2]], art: 16 },
};
/** The set that fits a room type: bed as in hotel.room.type, size in m². */
export const roomStyle = (bed, size) => bed === 'twin' ? 'family' : bed !== 'king' ? 'standard' : size >= 45 ? 'suite' : 'deluxe';

/** Made-up bed, head against the wall behind it (z 0), foot towards +Z. */
function bed(kit, { width, length = 2.12, style, bench = true }) {
    const b = kit.batch(), w = width / 2, L = length, white = kit.linen(0xf2f0ec), main = kit.velvet(style.main), silk = kit.silk(...style.silk), gold = kit.silk(0xb98a3e, 0xeccb8c);
    b.add(kit.mat.rosewood, kit.soft(-w - .05, w + .05, .1, .34, .04, L + .05, .03), ...[-1, 1].flatMap((s) => [.12, L - .06].map((z) => kit.lathe(s * (w - .04), 0, z, [[.025, 0], [.04, .03], [.03, .07], [.045, .12]], 10)))).add(kit.mat.brass, kit.box(-w - .052, w + .052, .31, .325, L + .03, L + .055), ...[-1, 1].map((s) => kit.box(s * (w + .045) - .01, s * (w + .045) + .01, .31, .325, .06, L)));
    b.add(white, kit.soft(-w, w, .32, .58, .05, L, .09, .01));
    // Quilt: rests on the mattress and hangs over three sides in soft folds
    const quilt = (mat, z0, z1, lift, drop, wave, uv = 1) => b.add(mat, kit.sheet(28, 16, (u, v) => {
        const across = (.5 - u) * 2, side = Math.max(0, Math.abs(across) - .78) / .22, foot = Math.max(0, v - .82) / .18 * (z1 > L ? 1 : 0), sx = Math.sign(across), along = lerp(z0, Math.min(z1, L + .03), Math.min(1, v / (z1 > L ? .82 : 1)));
        const fall = Math.max(Math.sin(Math.min(1, side) * PI / 2) ** 1.4, Math.sin(Math.min(1, foot) * PI / 2) ** 1.4), x = sx * Math.min(Math.abs(across) / .78, 1) * (w + .01 * side) + sx * side * (.02 + lift + wave * Math.sin(along * 24) * side), z = along + foot * (.02 + lift + wave * Math.sin(u * 37) * foot);
        return [x, .6 + lift - fall * drop + .006 * Math.sin(u * 23) * Math.sin(v * 17) * (1 - fall), z];
    }, [width * uv, (z1 - z0) * uv]));
    quilt(white, .62, L + .1, .02, .3, .012); quilt(white, .5, .86, .035, .24, .008); quilt(kit.velvet(style.throw || style.main), L * .62, L * .9, .032, .34, .01); quilt(gold, L * .645, L * .665, .036, .34, .01); quilt(gold, L * .855, L * .875, .036, .34, .01);
    const pillow = (x, y, z, pw, ph, mat, tilt, turn = 0, thick = .085) => b.add(mat, kit.soft(-pw / 2, pw / 2, -ph / 2, ph / 2, -thick / 2, thick / 2, .04, .05).rotateX(tilt).rotateY(turn).translate(x, y, z));
    for (const s of [-1, 1]) { const x = s * w * .5, pw = Math.min(.8, width * .46); pillow(x, .86, .17, pw, .5, white, -.22); pillow(x, .84, .31, pw * .92, .46, white, -.32); pillow(x * .95, .81, .45, pw * .66, .42, main, -.4, s * -.06); }
    pillow(0, .77, .57, Math.min(.8, width * .5), .26, gold, -.45, 0, .1);
    if (bench) { b.add(main, kit.soft(-w + .12, w - .12, .34, .48, L + .14, L + .56, .05, .02)).add(gold, kit.cylinder(0, -.17, .17, 0, .07).rotateX(PI / 2).translate(-w + .26, .55, L + .35), kit.cylinder(0, -.17, .17, 0, .07).rotateX(PI / 2).translate(w - .26, .55, L + .35)).add(kit.mat.rosewood, kit.soft(-w + .14, w - .14, .28, .35, L + .16, L + .54, .015), ...[-1, 1].flatMap((s) => [.2, .5].map((z) => kit.lathe(s * (w - .2), 0, L + z, [[.015, 0], [.026, .03], [.018, .1], [.03, .2], [.034, .28]], 9)))); }
    return b;
}
/** Channel-stitched headboard panel with a brass edge. */
const headboard = (kit, width, height, mat) => kit.batch()
    .add(mat, kit.sheet(Math.round(width * 8) * (kit.small ? 3 : 6), 5, (u, v) => { const n = Math.round(width * 8), [h, out] = [[.3, .05], [.6, .075], [height - .08, .075], [height - .03, .065], [height, .03], [height, 0]][Math.round(v * 5)]; return [(u - .5) * width, h, out + .035 * Math.abs(Math.sin(u * n * PI)) ** .6 * (v < .9 ? 1 : 0)]; }, [width, height]))
    .add(kit.mat.brass, kit.frame(-width / 2, width / 2, .28, height + .01, 0, [[0, 0], [0, .1], [.02, .1], [.024, .09], [.024, 0]]));

export function buildRoom(kit, { style: key = 'deluxe' } = {}) {
    const style = STYLES[key], { mat, at } = kit, suite = key === 'suite', family = key === 'family', LEFT = suite ? -7.6 : -2.5, group = new THREE.Group(), b = kit.batch(), fine = kit.batch(), glow = kit.pools(), lights = [], blocks = [], wall = style.wall(kit), dado = style.dado(kit);
    const lamp = (x, y, z, power, range = 5, color) => lights.push({ at: [x, y, z], power, range, color }), right = (z) => at(2.5, 0, z, -PI / 2), left = (z, x = LEFT) => at(x, 0, z, PI / 2), silk = kit.silk(...style.silk), velvet = kit.velvet(style.main), gold = kit.silk(0xb98a3e, 0xeccb8c), hang = [], cords = [], small = [];

    // ---------------------------------------------------------------- shell
    b.add(mat.floor, kit.sheet(Math.ceil((2.5 - LEFT) * 3), 27, (u, v) => [lerp(LEFT, 2.5, u), 0, lerp(0, -DEEP, v)], [2.5 - LEFT, DEEP]));
    const pale = kit.silk(...D.palette.champagne), panelled = (m, width, skin = pale, height = 1, frames = Math.max(1, Math.round(width / .85))) => {
        b.add(dado, kit.box(-width / 2, width / 2, 0, height, -.05, .012).applyMatrix4(m)).add(family ? mat.white : dado, D.rail(kit, -width / 2, width / 2, 0, .01, D.SKIRT.map(([u, o]) => [u * .7, o])).applyMatrix4(m)).add(family ? mat.white : mat.brass, D.rail(kit, -width / 2, width / 2, height - .04, .012, D.DADO).applyMatrix4(m));
        if (!family) for (let i = 0; i < frames; i++) b.add(dado, kit.frame(-width / 2 + i * width / frames + .09, -width / 2 + (i + 1) * width / frames - .09, .22, height - .11, .012, D.PANEL.map(([o, h]) => [o * .8, h * .8])).applyMatrix4(m));
        b.add(skin, kit.box(-width / 2, width / 2, height, TOP, -.05, 0).applyMatrix4(m));
    };
    panelled(right(-4.5), DEEP, wall);
    for (const [x0, x1] of [[BATH, -.5], [.5, 2.5]]) panelled(at((x0 + x1) / 2, 0, 0, PI), x1 - x0); b.add(wall, kit.box(-.5, .5, 2.12, TOP, 0, .05));
    if (!suite) panelled(left(-6.1), 6); panelled(left(-1.55, BATH), 3.1); panelled(at((LEFT + BATH) / 2, 0, -3.1, PI), BATH - LEFT);
    if (suite) { panelled(left(-6.05), 5.9); for (const [z0, z1] of [[-9, -8.2], [-4.4, -3.1]]) { panelled(left((z0 + z1) / 2, -2.4), z1 - z0); panelled(at(-2.6, 0, (z0 + z1) / 2, -PI / 2), z1 - z0); } b.put(D.arch(kit, { width: 3.8, open: 1.75, spring: .75, top: TOP, z0: -.1, z1: .1, wall, foot: 0 }), at(-2.5, 0, -6.3, PI / 2)); b.add(wall, kit.box(-2.6, -2.4, 0, TOP, -4.55, -4.4), kit.box(-2.6, -2.4, 0, TOP, -8.2, -8.05)); }
    // Ceiling: dropped rim with hidden light around a gilded field
    const ceiling = (x0, x1, z0, z1) => {
        const rim = .5, y = 2.58; b.add(mat.ivory, kit.box(x0, x0 + rim, y, TOP, z0, z1), kit.box(x1 - rim, x1, y, TOP, z0, z1), kit.box(x0 + rim, x1 - rim, y, TOP, z0, z0 + rim), kit.box(x0 + rim, x1 - rim, y, TOP, z1 - rim, z1), kit.sheet(6, 8, (u, v) => [lerp(x0, x1, u), TOP, lerp(z0, z1, v)], [x1 - x0, z1 - z0]));
        const a = [x0 + rim, x1 - rim, z0 + rim, z1 - rim], path = [[a[0], y, a[2]], [a[0], y, a[3]], [a[1], y, a[3]], [a[1], y, a[2]]];
        b.add(mat.gilt, kit.sweep([[.05, .0], [.0, -.012], [-.03, .02], [-.03, .05]], path, [0, 1, 0], true)).add(mat.cove, kit.box(a[0] - .02, a[1] + .02, y + .085, y + .1, a[2] - .05, a[2] + .0), kit.box(a[0] - .02, a[1] + .02, y + .085, y + .1, a[3], a[3] + .05), kit.box(a[0] - .05, a[0], y + .085, y + .1, a[2], a[3]), kit.box(a[1], a[1] + .05, y + .085, y + .1, a[2], a[3]));
        for (let z = z0 + 1; z < z1; z += 1.6) for (const x of [x0 + rim + .25, x1 - rim - .25]) lamp(x, 2.66, z, .22, 2.4); for (let z = a[2] + .55; z < a[3] - .2; z += .95) b.add(key === 'standard' ? mat.teak : dado === mat.walnut ? mat.walnut : family ? mat.teak : mat.rosewood, kit.box(a[0], a[1], TOP - .09, TOP, z - .045, z + .045));
        const cx = (x0 + x1) / 2, cz = (z0 + z1) / 2; b.add(mat.gilt, kit.lathe(cx, TOP, cz, [[0, -.07], [.1, -.06], [.16, -.09], [.28, -.05], [.36, -.06], [.42, 0]], 32)); for (let i = 0; i < 3; i++) { const q = i * 2.1, px = cx + Math.cos(q) * .16, pz = cz + Math.sin(q) * .16, py = 2.6 - i * .13; hang.push(at(px, py, pz, q, .62)); cords.push(at(px, py, pz, 0, [1, TOP - py, 1])); } lamp(cx, 2.15, cz, 1.5, 5.5); glow.light(cx, TOP - .004 - .1, cz, 2.4, 2.4, .1);
        for (const [m, w] of [[at(cx, 0, z0, 0), x1 - x0], [at(x1, 0, cz, -PI / 2), z1 - z0], [at(x0, 0, cz, PI / 2), z1 - z0]]) b.add(mat.ivory, D.rail(kit, -w / 2, w / 2, y, 0, D.CROWN.map(([u, o]) => [u * .5, o * .5])).applyMatrix4(m));
    };
    ceiling(suite ? -2.5 : LEFT, 2.5, -DEEP, -3.1); if (suite) ceiling(LEFT, -2.5, -DEEP, -3.1); b.add(mat.ivory, kit.box(BATH, 2.5, 2.5, TOP, -3.1, 0)); for (const z of [-.9, -2.2]) { hang.push(at(1, 2.48, z, 0, .55)); cords.push(at(1, 2.48, z, 0, [1, .05, 1])); lamp(1, 2.1, z, .8, 3.6); }

    // ---------------------------------------------------------------- arched doors to the balcony
    const span = 2.5 - LEFT, doors = suite ? 6 : 3, wide = span / doors, arcs = Array.from({ length: doors }, (_, i) => LEFT + wide * (i + .5)), open = wide / 2 - .16;
    for (const x of arcs) {
        b.put(D.arch(kit, { width: wide, open, spring: 2.5 - open, top: TOP, z0: -.12, z1: .12, wall: mat.ivory, foot: 0 }), at(x, 0, -DEEP)).add(mat.ivory, ...[-1, 1].map((s) => kit.box(x + s * (open + .08) - .08, x + s * (open + .08) + .08, 0, 2.5 - open, -DEEP - .12, -DEEP + .12)));
        const frame = D.archPath(open - .02, 2.5 - open, { n: 16 }).map(([px, py]) => [px + x, py, -DEEP - .05]); b.add(mat.rosewood, kit.sweep([[-.06, -.02], [-.06, .03], [0, .03], [0, -.02]], frame), kit.box(x - open, x + open, 2.5 - open - .025, 2.5 - open + .025, -DEEP - .07, -DEEP - .02), ...[-1, 0, 1].map((s) => kit.box(-.012, .012, 0, open, -DEEP - .065, -DEEP - .03).translate(0, 0, DEEP).rotateZ(s * .7).translate(x, 2.5 - open, -DEEP)));
        for (const s of [-1, 1]) fine.put(D.curtain(kit, { width: .34, height: 2.5, folds: 5, depth: .035, fabric: silk, tie: s }), at(x + s * (open + .02), 0, -DEEP + .24));
        fine.put(D.curtain(kit, { width: wide + .02, height: .42, folds: Math.round(wide * 9), depth: .035, fabric: silk }), at(x, 2.17, -DEEP + .27));
    }
    b.add(mat.ivory, kit.box(LEFT, 2.5, 2.56, TOP, -DEEP, -DEEP + .38)).add(mat.gilt, D.rail(kit, LEFT, 2.5, 2.56, -DEEP + .38, D.DADO));
    const sheer = kit.batch().add(kit.material('sheer', { color: 0xfff4e6, roughness: 1, transparent: true, opacity: .3, side: THREE.DoubleSide, depthWrite: false }), ...arcs.flatMap((x) => [-1, 1].map((s) => kit.sheet(40, 4, (u, v) => [x + s * (open - .18) + (u - .5) * .36, v * 2.5, -DEEP + .17 + .025 * Math.sin(u * 44)]))));
    // Balcony
    b.add(mat.hall, kit.sheet(12, 4, (u, v) => [lerp(LEFT - .2, 2.7, u), -.02, lerp(-DEEP, -DEEP - 1.9, v)], [span + .4, 1.9])).add(mat.ivory, kit.soft(LEFT - .2, 2.7, .95, 1.03, -DEEP - 1.98, -DEEP - 1.74, .02), kit.box(LEFT - .2, 2.7, 0, .12, -DEEP - 1.95, -DEEP - 1.77), ...[LEFT - .1, 2.6].map((x) => kit.box(x - .14, x + .14, -.1, TOP, -DEEP - 2, -DEEP - 1.72)), kit.box(LEFT - .3, 2.8, TOP - .02, TOP + .2, -DEEP - 2.1, -DEEP));
    const posts = []; for (let x = LEFT + .12; x < 2.5; x += .185) posts.push(at(x, .12, -DEEP - 1.86)); group.add(kit.batch().add(mat.ivory, kit.lathe(0, 0, 0, [[.05, 0], [.05, .05], [.028, .09], [.06, .26], [.055, .36], [.026, .52], [.024, .66], [.045, .74], [.05, .84]], 7, 10)).scatter(posts, { cast: false, reflect: false }));
    const chair = D.armchair(kit, { fabric: kit.linen(0xefe3d0), wood: mat.teak, accent: silk }), seats = [at(1.9, 0, -DEEP - .85, -.9), at(.45, 0, -DEEP - .75, .5 + PI * 2)]; fine.put(D.sideTable(kit, { top: mat.marble }), at(1.2, 0, -DEEP - .75)).put(D.candle(kit, .12), at(1.15, .56, -DEEP - .8)); hang.push(at(0, 2.5, -DEEP - .95, 0, .9)); cords.push(at(0, 2.5, -DEEP - .95, 0, [1, .3, 1])); lamp(0, 1.9, -DEEP - .95, 1.3, 4);
    small.push([D.planted(kit, D.urn(kit, { height: .5, radius: .24 }), D.areca(kit, { height: 1.5, fronds: 10 }), .46), [at(LEFT + .35, 0, -DEEP - 1.4), at(LEFT + .4, 0, -DEEP + .62, 1, .9)]]);

    // ---------------------------------------------------------------- bed wall
    const z = style.beds.length > 1 ? -5.12 : style.beds[0][0], halfWall = style.beds.length > 1 ? 2 : 1.75, feature = right(z);
    b.put(headboard(kit, halfWall * 2, 1.32, velvet), feature); b.add(mat.gilt, D.rail(kit, -halfWall - .05, halfWall + .05, 1.33, .0, D.DADO).applyMatrix4(feature));
    const picture = D.arch(kit, { width: 1.5, open: .66, spring: 1.5, top: 2.45, z0: -.02, z1: .05, wall: mat.stucco, trims: 1, foot: 1.36 }); b.put(picture, feature.clone().multiply(at(0, 0, 0))).put(D.mural(kit, 1.32, .84, { seed: style.art, across: 10 }), feature.clone().multiply(at(0, 1.37, .015)));
    for (const s of [-1, 1]) {
        const m = feature.clone().multiply(at(s * 1.28, 0, 0)); b.put(D.arch(kit, { width: 1.02, open: .4, spring: 1.72, top: 2.45, z0: -.02, z1: .04, wall: mat.stucco, trims: 1, foot: 1.36 }), m).add(mat.backlight, kit.sheet(1, 1, (u, v) => [lerp(-.4, .4, u), lerp(1.36, 2.14, v), .004]).applyMatrix4(m)).add(mat.jali, kit.sheet(1, 1, (u, v) => [lerp(-.4, .4, u), lerp(1.36, 2.14, v), .022], [.8, .78]).applyMatrix4(m));
        b.add(mat.stucco, kit.box(s < 0 ? -1.79 : .75, s < 0 ? -.75 : 1.79, 1.36, 1.5, 0, .012).applyMatrix4(feature));
    }
    b.add(mat.gilt, kit.frame(-1.82, 1.82, 1.36, 2.46, 0, [[0, .01], [.0, .05], [.03, .05], [.05, .02], [.05, 0]]).applyMatrix4(feature));
    for (const [bz, width] of style.beds) { b.put(bed(kit, { width, style, bench: !family }), right(bz).multiply(at(0, 0, .1))); blocks.push([.05, 2.4, .1, .6, bz - width / 2, bz + width / 2]); glow.dark(1.2, .012, bz, 3, width + .9, .55); }
    const stands = family ? [-5.12] : [z - style.beds[0][1] / 2 - .42, z + style.beds[0][1] / 2 + .42];
    for (const sz of stands) {
        fine.put(D.consoleTable(kit, { width: .56, depth: .42, height: .58, drawers: 1 }), right(sz).multiply(at(0, 0, .3))).put(D.candle(kit), right(sz).multiply(at(.15, .58, .38))); glow.dark(2.2, .012, sz, .8, .9, .5);
        for (const [q, y] of [[-.06, 1.62], [.09, 1.34]]) { const p = right(sz).multiply(at(q, y, .3)), e = p.elements; hang.push(at(e[12], y, e[14], 0, .6)); cords.push(at(e[12], y, e[14], 0, [1, 2.6 - y, 1])); } lamp(2.15, 1.2, sz, 1, 3.6); glow.light(2.4, 1.2, sz, 1.5, 1.6, .22, undefined, '-x');
    }
    if (suite) { // canopy
        const [bz, width] = style.beds[0], w = width / 2 + .1, x0 = .12, x1 = 2.36; b.add(mat.rosewood, ...[x0, x1].flatMap((x) => [-w, w].map((o) => kit.lathe(x, 0, bz + o, [[.05, 0], [.06, .05], [.04, .12], [.05, .3], [.035, .5], [.045, .9], [.03, 1.3], [.04, 1.8], [.05, 2.3], [.06, 2.38]], 12, 26))), kit.box(x0 - .05, x1 + .05, 2.34, 2.44, bz - w - .04, bz - w + .04), kit.box(x0 - .05, x1 + .05, 2.34, 2.44, bz + w - .04, bz + w + .04), kit.box(x0 - .04, x0 + .04, 2.34, 2.44, bz - w, bz + w)).add(mat.gilt, ...[x0].flatMap((x) => [-w, w].map((o) => kit.sphere(x, 2.5, bz + o, .05, 10))));
        for (const o of [-w, w]) { fine.put(D.curtain(kit, { width: .5, height: 2.34, folds: 7, depth: .04, fabric: gold, tie: 1 }), at(x1 - .28, 0, bz + o, 0)).put(D.curtain(kit, { width: .26, height: 2.34, folds: 4, depth: .03, fabric: gold, tie: -1 }), at(x0 + .14, 0, bz + o, 0)); fine.put(D.curtain(kit, { width: x1 - x0, height: .26, folds: 20, depth: .03, fabric: silk }), at((x0 + x1) / 2, 2.12, bz + o)); } fine.put(D.curtain(kit, { width: w * 2, height: .26, folds: 18, depth: .03, fabric: silk }), at(x0, 2.12, bz, PI / 2));
    }
    b.put(D.rug(kit, 3.1, family ? 4.2 : 3.4, style.rug), at(.35, 0, z));

    // ---------------------------------------------------------------- desk, screen, lounge
    const deskWall = suite ? at(-5.2, 0, -3.1, PI) : left(-4.35), on = (x, y, o, turn = 0, s = 1) => deskWall.clone().multiply(at(x, y, o, turn, s)), world = (x, y, o) => V(x, y, o).applyMatrix4(deskWall);
    fine.put(D.consoleTable(kit, { width: 1.5, depth: .56, height: .76 }), on(0, 0, .32)).put(D.tableLamp(kit, { height: .52 }), on(-.55, .76, .26)).put(D.orchid(kit, { height: .42 }), on(.56, .76, .24)); seats.push(on(.05, 0, .98, PI)); let p = world(-.55, 1.22, .32); lamp(p.x, p.y, p.z, .9, 3.2);
    fine.add(mat.dark, kit.soft(-.16, .16, .762, .775, .26, .48, .005).applyMatrix4(deskWall)).add(mat.white, kit.box(-.02, .2, .775, .777, .28, .44).applyMatrix4(deskWall)).add(kit.lookingGlass(`desk-${key}`), new THREE.CircleGeometry(.42, 40).translate(0, 1.72, .03).applyMatrix4(deskWall)).add(mat.gilt, kit.ring(0, 1.72, .03, .44, .032, 48, false).applyMatrix4(deskWall), ...Array.from({ length: 24 }, (_, i) => kit.box(-.008, .008, .47, i % 2 ? .56 : .62, -.004, .004).rotateZ(i / 24 * PI * 2).translate(0, 1.72, .025).applyMatrix4(deskWall)));
    const framed = (m, width, open, spring, foot, seed) => b.put(D.arch(kit, { width, open, spring, top: 2.45, z0: -.02, z1: .05, wall: mat.stucco, trims: 1, foot }), m).put(D.mural(kit, open * 2, spring + open - foot, { seed, across: Math.round(open * 14) }), m.clone().multiply(at(0, foot, .012))).add(mat.stucco, ...[-1, 1].map((s) => kit.box(s * (open + width / 2) / 2 - (width / 2 - open) / 2, s * (open + width / 2) / 2 + (width / 2 - open) / 2, foot, spring, 0, .05).applyMatrix4(m))).add(mat.gilt, kit.frame(-width / 2, width / 2, foot, 2.45, 0, [[0, .05], [.02, .07], [.05, .05], [.06, 0]]).applyMatrix4(m));
    const table = (x, tz) => { fine.put(D.roundTable(kit, { radius: .36, height: .5 }), at(x, 0, tz)).put(D.bouquet(kit, { radius: .1 }), at(x - .05, .5, tz + .05)).put(D.candle(kit), at(x + .16, .5, tz - .1)); glow.dark(x, .02, tz, 1, 1, .5); };
    if (suite) {
        fine.put(D.sofa(kit, { fabric: velvet, accents: [gold, kit.velvet(0xb8506a)] }), left(-6.2).multiply(at(0, 0, .62))); blocks.push([-7.5, -6.5, .1, .6, -7.4, -5]); b.put(D.rug(kit, 3.2, 2.9, style.rug), at(-5.4, 0, -6.2)); table(-5.5, -6.2); seats.push(at(-4, 0, -6.95, -PI / 2 + .3), at(-4, 0, -5.5, -PI / 2 - .3));
        for (const o of [-7.75, -4.65]) { fine.put(D.sideTable(kit), at(-7.2, 0, o)).put(D.tableLamp(kit), at(-7.2, .56, o)); lamp(-7.1, 1.15, o, .9, 3.4); } framed(left(-6.2), 2.5, 1, 1.36, 1.02, 22);
        // Onyx bar
        b.add(mat.onyx, kit.box(-3.9, -2.95, .12, .98, -3.62, -3.58)).add(mat.black, kit.soft(-3.98, -2.87, 1, 1.05, -3.72, -3.2, .012), kit.box(-3.92, -2.93, 0, .12, -3.6, -3.2)).add(mat.brass, ...Array.from({ length: 15 }, (_, i) => kit.cylinder(-3.88 + i * .065, .12, .98, -3.63, .01, .01, 6)));
        fine.put(D.bottleShelf(kit, { width: 1.1, height: 1.1, rows: 3 }), at(-3.42, 1.2, -3.12, PI)); lamp(-3.4, .6, -4, .5, 2.2, 0xffa552); lamp(-3.4, 1.7, -3.5, .5, 2.4);
        // Free-standing bath by the window
        const tub = kit.batch().add(mat.marble, kit.sheet(40, 12, (u, v) => { const a = -u * PI * 2, rows = [[.62, 0], [.66, .05], [.72, .25], [.86, .5], [.93, .57], [.95, .6], [.9, .61], [.86, .57], [.8, .4], [.7, .2], [.5, .13], [.2, .12], [0, .12]], [k, h] = rows[Math.round(v * 12)]; return [Math.cos(a) * .8 * k, h + .05 * Math.abs(Math.cos(a)) ** 4 * (v > .2 && v < .65 ? 1 : 0), Math.sin(a) * .4 * k]; }, [3, 1], true)).add(mat.bathwater, new THREE.CircleGeometry(1, 30).scale(.68, .33, 1).rotateX(-PI / 2).translate(0, .46, 0)).add(mat.brass, kit.tube([[0, 0, -.48], [0, .85, -.48], [0, .96, -.4], [0, .9, -.3]], .014), kit.sphere(0, .7, -.48, .03, 8)); fine.put(tub, at(-1.45, 0, -7.95, .2)).put(D.sideTable(kit, { radius: .18, height: .5 }), at(-.4, 0, -8.15)).put(D.candle(kit, .12), at(-.45, .5, -8.15), at(-.35, .5, -8.1)); glow.dark(-1.45, .012, -7.95, 2, 1.2, .5);
    } else if (family) {
        fine.put(D.sofa(kit, { width: 2, fabric: kit.velvet(style.second), accents: [kit.velvet(style.main), kit.silk(0xe0a24a, 0xf4d292)], seats: 2 }), left(-6.95).multiply(at(0, 0, .56))); blocks.push([-2.45, -1.5, .1, .6, -8, -5.9]); lamp(-2.2, 1.15, -8.2, .8, 3); fine.put(D.ottoman(kit, { radius: .28, fabric: kit.velvet(style.main) }), at(-1.1, 0, -7.4)).put(D.sideTable(kit, { radius: .2 }), at(-2.2, 0, -8.25)).put(D.tableLamp(kit, { height: .5 }), at(-2.2, .56, -8.25));
        framed(left(-6.95), 2, .8, 1.5, 1.06, 25);
    } else {
        seats.push(at(-1.75, 0, -6.35, PI / 2 + .5)); if (key === 'deluxe') seats.push(at(-1.75, 0, -8, PI / 2 - .35)); table(-1.5, -7.2); framed(left(-7.1), 2, .8, 1.5, 1.06, style.art + 1);
        fine.put(D.sideTable(kit, { radius: .2, height: .6 }), at(-2.2, 0, -5.65)).put(D.tableLamp(kit), at(-2.2, .6, -5.65)); lamp(-2.05, 1.2, -5.65, 1, 3.4);
    }
    group.add(D.armchair(kit, { fabric: key === 'standard' ? kit.velvet(0x1d6f6e) : velvet, accent: gold }).scatter(seats.slice(2)), chair.scatter(seats.slice(0, 2), { cast: false })); for (const m of seats) { glow.dark(m.elements[12], .02, m.elements[14], 1.05, 1.05, .5); }

    // ---------------------------------------------------------------- entrance: wardrobe, door
    b.add(dado === mat.walnut ? mat.walnut : mat.rosewood, kit.box(1.9, 2.5, 0, 2.5, -2.75, -.75)).add(mat.gilt, kit.box(1.88, 2.5, 2.42, 2.5, -2.77, -.73)); for (const i of [0, 3]) b.add(mat.rosewood, kit.frame(-.2, .2, .2, 2.28, 0, D.PANEL).applyMatrix4(at(1.9, 0, -1 - i * .5, -PI / 2))).add(mat.jali, kit.sheet(1, 1, (u, v) => [lerp(-.16, .16, u), lerp(1.3, 2.2, v), .006], [.32, .9]).applyMatrix4(at(1.9, 0, -1 - i * .5, -PI / 2))).add(mat.brass, kit.cylinder(1.86, 1, 1.22, -1 - i * .5 + (i % 2 ? .2 : -.2), .008, .008, 6)); blocks.push([1.9, 2.5, 0, 2.5, -2.75, -.75]);
    const pane = [[-.43, .14, 0], ...D.archPath(.43, 1.85, { n: 28, legs: false }).map(([x, y]) => [x, Math.min(y, 2.28), 0]), [.43, .14, 0]], hung = at(1.88, 0, -1.75, -PI / 2); // a full-length looking glass between the doors
    b.add(kit.lookingGlass(`dressing-${key}`), new THREE.ShapeGeometry(new THREE.Shape(pane.map(([x, y]) => new THREE.Vector2(x, y)))).applyMatrix4(hung)).add(mat.gilt, kit.sweep([[-.05, -.02], [-.05, .025], [-.03, .04], [0, .02], [0, -.02]], pane).applyMatrix4(hung), kit.box(-.48, .48, .09, .14, -.02, .035).applyMatrix4(hung)); for (const s of [-1, 1]) { small.push([D.sconce(kit), [hung.clone().multiply(at(s * .68, 1.62, .01, 0, .8))]]); lamp(1.62, 1.7, -1.75 + s * .68, .9, 3); } lamp(.7, 2, -1.75, .7, 3);
    const hinge = new THREE.Group(), door = kit.batch().add(mat.rosewood, kit.box(-.94, 0, 0, 2.1, -.025, .025), kit.frame(-.82, -.12, .16, .9, .025, D.PANEL), kit.frame(-.82, -.12, 1.05, 1.96, .025, D.PANEL), kit.frame(-.82, -.12, .16, .9, .025, D.PANEL).rotateY(PI).translate(-.94, 0, 0), kit.frame(-.82, -.12, 1.05, 1.96, .025, D.PANEL).rotateY(PI).translate(-.94, 0, 0)).add(mat.brass, ...[-1, 1].flatMap((s) => [kit.soft(-.9, -.86, .95, 1.15, s * .03 - .005, s * .03 + .005, .004), kit.cylinder(0, -.12, 0, 0, .01).rotateZ(PI / 2).translate(-.88, 1.05, s * .06)]));
    hinge.add(door.build()); hinge.position.set(.47, 0, .02); hinge.rotation.y = 0; group.add(hinge); b.add(mat.rosewood, kit.sweep([[0, 0], [.0, .04], [.09, .04], [.1, 0]], [[-.48, 0, 0], [-.48, 2.12, 0], [.48, 2.12, 0], [.48, 0, 0]]).rotateY(PI).translate(0, 0, -.0));

    // ---------------------------------------------------------------- marble bathroom, on the left as you come in
    const tile = kit.tiles(...style.tile), inner = [-2.5, BATH - .1, 0, 2.5, -3, -.1];
    b.add(mat.marble, kit.box(-2.55, -2.5, 0, 2.5, -3.05, 0), kit.box(-2.5, BATH, 0, 2.5, -.1, -.05), kit.box(-2.5, BATH, 0, 2.5, -3.05, -3), kit.box(BATH - .12, BATH - .1, 0, 2.5, -1.15, -.1), kit.box(BATH - .12, BATH - .1, 0, 2.5, -3, -2.05), kit.box(BATH - .12, BATH - .1, 2.1, 2.5, -2.05, -1.15)).add(mat.hall, kit.sheet(6, 8, (u, v) => [lerp(-2.5, BATH - .1, u), .006, lerp(-.1, -3, v)], [3.3, 5.3])).add(mat.ivory, kit.sheet(4, 6, (u, v) => [lerp(-2.5, BATH, u), 2.5, lerp(-3, -.1, v)]));
    for (const [m, w] of [[at(-2.498, 0, -1.55, PI / 2), 2.9], [at(-1.6, 0, -2.998, 0), 1.8], [at(-1.6, 0, -.102, PI), 1.8]]) b.add(tile, kit.sheet(6, 2, (u, v) => [(u - .5) * w, lerp(.06, 1.06, v), .004], [w, 1]).applyMatrix4(m)).add(mat.brass, D.rail(kit, -w / 2, w / 2, 1.06, .004, D.DADO.map(([u, o]) => [u * .5, o * .5])).applyMatrix4(m));
    b.add(mat.ivory, kit.box(BATH - .1, BATH - .05, 0, 2.5, -1.15, -.05), kit.box(BATH - .1, BATH - .05, 0, 2.5, -3.05, -2.05)).add(mat.marble, kit.soft(-2.5, -1.95, .8, .85, -2.15, -.95, .012)).add(mat.rosewood, kit.box(-2.48, -1.99, .36, .8, -2.1, -1), kit.frame(-.5, 0, .42, .74, 0, D.PANEL.map(([o, h]) => [o * .7, h * .7])).applyMatrix4(at(-1.99, 0, -1.6, PI / 2)), kit.frame(0, .5, .42, .74, 0, D.PANEL.map(([o, h]) => [o * .7, h * .7])).applyMatrix4(at(-1.99, 0, -1.5, PI / 2))).add(mat.white, kit.lathe(-2.2, .85, -1.55, [[.1, 0], [.19, .05], [.22, .12], [.21, .125], [.17, .06], [.02, .03], [0, .03]], 32)).add(mat.brass, kit.tube([[-2.42, .85, -1.55], [-2.42, 1.1, -1.55], [-2.36, 1.16, -1.55], [-2.28, 1.12, -1.55]], .012), kit.ring(0, 1.65, .03, .37, .02, 40, false).applyMatrix4(at(-2.5, 0, -1.55, PI / 2))).add(kit.lookingGlass(`bath-${key}`), new THREE.CircleGeometry(.36, 36).translate(0, 1.65, .028).applyMatrix4(at(-2.5, 0, -1.55, PI / 2)));
    for (const o of [-2.12, -.98]) { const k = at(-2.5, 1.6, o, PI / 2, .8); small.push([D.sconce(kit), [k]]); lamp(-2.2, 1.75, o, .75, 3); glow.light(-2.49, 1.75, o, 1, 1.3, .3, undefined, 'x'); } lamp(-1.5, 2.2, -1.6, .9, 4); hang.push(at(-1.5, 2.48, -1.6, 0, .6)); cords.push(at(-1.5, 2.48, -1.6, 0, [1, .03, 1]));
    b.add(mat.white, kit.soft(-2.42, BATH - .16, .0, .56, -2.96, -2.3, .05)).add(mat.bathwater, kit.box(-2.32, BATH - .26, .5, .565, -2.88, -2.38)).add(mat.brass, kit.tube([[-2.45, .7, -2.63], [-2.3, .74, -2.63], [-2.26, .66, -2.63]], .014), kit.cylinder(-1.6, 2.28, 2.5, -2.63, .01), kit.cylinder(-1.6, 2.26, 2.28, -2.63, .13)).add(kit.linen(0xf2f0ec), kit.soft(-1, -.76, .56, .68, -2.9, -2.4, .04), kit.soft(-2.44, -2.12, .4, .46, -2.05, -1.8, .02)); fine.put(D.orchid(kit, { height: .4 }), at(-2.25, .85, -1.1)).put(D.candle(kit), at(-2.2, .85, -2.02)); lamp(-1.6, 1.9, -2.5, .7, 3);
    framed(at(-1.58, 0, -2.995), 1.3, .5, 1.78, 1.16, style.art + 3); // tile picture in an arch above the bath

    // ---------------------------------------------------------------- build
    group.add(D.lantern(kit, 'onion', true).scatter(hang, { cast: false }), kit.batch().add(mat.bronze, kit.cylinder(0, 0, 1, 0, .004, .004, 4)).scatter(cords, { cast: false }), glow.build(), b.build(), fine.build(), sheer.build({ cast: false }), ...small.map(([piece, spots]) => piece.scatter(spots)));
    kit.bake(group, { lights, blocks, rooms: [inner, [BATH, 2.5, 0, 2.5, -3.1, 0], [LEFT, 2.5, 0, TOP, -DEEP, -3.1]], ambient: { up: 0x32313f, down: 0x3c373b, side: 0x3a3848 } });
    const mirrors = []; group.traverse((o) => { if (o.isMesh && [mat.floor, mat.hall, mat.water].includes(o.material)) mirrors.push(o); });
    const [bz, width] = style.beds[0];
    return {
        group, mirrors, door: hinge, glasses: [
            { name: `desk-${key}`, from: V(.6, 1.5, -5), box: [LEFT, 2.5, 0, TOP, -DEEP, -2.6], at: world(0, 1.72, .03), to: world(0, 0, 1).sub(world(0, 0, 0)), w: .42, h: .42 },
            { name: `bath-${key}`, from: V(-1.5, 1.5, -1.5), box: inner, at: V(-2.472, 1.65, -1.55), to: V(1, 0, 0), w: .36, h: .36 },
            { name: `dressing-${key}`, from: V(.3, 1.4, -1.75), box: [BATH, 1.9, 0, 2.5, -3.1, 0], at: V(1.88, 1.21, -1.75), to: V(-1, 0, 0), w: .43, h: 1.07 }], lamp: { pos: V(.1, 2.7, -5.6), look: V(.2, 0, -5.7), power: 7, angle: 1.25 },
        /** 0 closed … 1 open. */
        openDoor(k) { hinge.rotation.y = -k * 1.55; },
        anchors: { mirror: V(1.86, 1.5, -1.75), roomDoor: V(0, 0, 0), bedside: V(.6, 0, bz + width / 2 + .45), bed: V(1.2, .62, bz), desk: world(.05, 0, 1), luggage: V(1.4, 0, -3.2), window: V(0, 0, -8.3), balcony: V(0, 0, -DEEP - .9), phone: right(stands[0]).multiply(at(-.12, .6, .34)).elements.slice(12, 15).reduce((v, n, i) => v.setComponent(i, n), V()) },
        cameras: {
            entry: suite ? { pos: V(-1.1, 1.64, -3.9), look: V(.35, 1.08, -7.8), fov: 66 } : { pos: V(.75, 1.62, -2.55), look: V(.1, 1.12, -8), fov: 66 }, bed: { pos: V(-2.05, 1.55, -5.75), look: V(2.2, .98, -4.9), fov: 62 }, lounge: suite ? { pos: V(-3.1, 1.55, -8.2), look: V(-6.3, .95, -5), fov: 66 } : { pos: V(.9, 1.5, -3.6), look: V(-2.1, .95, -6.6), fov: 60 },
            mirror: { pos: V(.62, 1.58, -1.75), look: V(1.9, kit.small ? 1.35 : 1.27, -1.75), fov: kit.small ? 60 : 50 }, bath: { pos: V(-.98, 1.66, -1.5), look: V(-2.35, 1.26, -1.72), fov: 76 }, balcony: { pos: V(-.55, 1.62, -9.2), look: V(1.2, .95, -16), fov: 60 },
        },
        update() {},
        dispose() { group.removeFromParent(); group.traverse((o) => { o.geometry?.dispose(); o.dispose?.(); }); },
    };
}
