// The room floor: a vaulted corridor with carved panelling, silk walls, lantern sconces and a patterned runner.
// x −1…1, z −14…0 (lift at z 0, guest's door in the right wall at z −10), springing of the vault at 2.5 m.
import { THREE } from './kit.js';
import { LANTERN } from './lift.js';

const V = (...a) => new THREE.Vector3(...a), LONG = 14, SPRING = 2.5, RISE = .62, DOOR = { w: .52, h: 2.16 }, HOME = -10;
const trim = [[0, 0], [0, .022], [.014, .036], [.04, .034], [.058, .014], [.058, 0]];

export function buildCorridor(kit, { number = '', numbers = [] } = {}) {
    const group = new THREE.Group(), { brass, gilt, rosewood, walnut, ivory, stucco, marble, carved, cove, pearl, jali, dark, black } = kit.mat, set = kit.batch(), silk = kit.silk(0x1a2154, 0x2b3472, 2.2), LIGHT = 0xffd3a6, pools = kit.pools();
    const doors = [[1, HOME], [1, -5], [-1, -3.2], [-1, -8.2], [-1, -12.4]]; // side and place along the way, the guest's door first
    const ribs = [-.45, -1.95, -4.1, -6.6, -8.7, -11.4, -13.5];

    // ---- floor: marble border, brass line, runner of navy and gold silk
    set.add(marble, kit.box(-1, -.66, -.1, 0, -LONG, 0), kit.box(.66, 1, -.1, 0, -LONG, 0)).add(brass, kit.box(-.67, -.655, -.01, .004, -LONG, 0), kit.box(.655, .67, -.01, .004, -LONG, 0));
    const runner = kit.silk(0x1a1f58, 0xb98a48, [.95, .95]), border = kit.silk(0x5c2440, 0xd3a45e, 4);
    set.add(runner, kit.box(-.5, .5, -.01, .012, -LONG, 0)).add(border, kit.box(-.63, -.5, -.01, .013, -LONG, 0), kit.box(.5, .63, -.01, .013, -LONG, 0));

    // ---- walls: dado of rosewood with carved fields, silk above, brass rails. Each stretch between doors is one run
    const wall = (s, from, to) => {
        const b = kit.batch(), w = from - to, n = Math.max(1, Math.round(w / .78)), step = w / n;
        b.add(walnut, kit.box(0, w, 0, .98, -.1, 0), kit.box(0, w, 0, .14, 0, .028), kit.box(0, w, .94, 1.0, 0, .035)).add(brass, kit.box(0, w, 1.0, 1.014, -.02, .042), kit.box(0, w, .14, .15, 0, .03), kit.box(0, w, 2.36, 2.372, 0, .03)).add(silk, kit.box(0, w, 1.0, SPRING, -.1, 0)).add(stucco, kit.box(0, w, 2.372, SPRING, -.02, .03));
        for (let i = 0; i < n; i++) {
            const a = i * step + .07, c = (i + 1) * step - .07;
            b.add(carved, kit.box(a + .06, c - .06, .26, .82, 0, .008)).add(walnut, kit.frame(a, c, .2, .88, 0, trim)).add(brass, kit.frame(a + .075, c - .075, .275, .805, .004, trim.map(([o, u]) => [o * .25, u * .4])));
            b.add(brass, kit.frame(a, c, 1.1, 2.28, 0, trim.map(([o, u]) => [o * .42, u * .5])));
        }
        set.put(b, s > 0 ? kit.at(1, 0, to, -Math.PI / 2, [1, 1, 1]) : kit.at(-1, 0, from, Math.PI / 2, [1, 1, 1]));
    };
    for (const s of [-1, 1]) {
        const gaps = doors.filter(([side]) => side === s).map(([, z]) => z).sort((a, b) => b - a); let from = 0;
        for (const z of gaps) { wall(s, from, z + DOOR.w + .16); from = z - DOOR.w - .16; } wall(s, from, -LONG);
    }

    // ---- doors: brass-edged marble frame, shell fan light, panelled leaf, number plate with its own lantern
    const leafOf = () => {
        const b = kit.batch(), w = DOOR.w - .01; b.add(walnut, kit.box(-w, w, .008, DOOR.h - .01, -.045, 0));
        for (const [y0, y1] of [[.14, .86], [1.02, 2.02]]) b.add(rosewood, kit.frame(-w + .1, w - .1, y0, y1, 0, trim)).add(carved, kit.box(-w + .18, w - .18, y0 + .08, y1 - .08, 0, .006)).add(brass, kit.frame(-w + .165, w - .165, y0 + .065, y1 - .065, 0, trim.map(([o, u]) => [o * .22, u * .4])));
        b.add(brass, kit.box(-w, w, .008, .1, 0, .004), kit.box(w - .115, w - .055, .9, 1.16, 0, .012), kit.tube([[w - .085, 1.0, .01], [w - .085, 1.0, .055], [w - .2, 1.0, .06]], .009, 8, 8), kit.box(w - .105, w - .065, 1.18, 1.25, 0, .016));
        return b;
    };
    const surround = (b) => {
        const w = DOOR.w, h = DOOR.h;
        b.add(marble, kit.box(-w - .16, -w, 0, h + .02, -.1, .05), kit.box(w, w + .16, 0, h + .02, -.1, .05), kit.box(-w - .16, w + .16, h + .02, h + .16, -.1, .06)).add(brass, kit.box(-w - .002, -w + .01, 0, h, -.1, .056), kit.box(w - .01, w + .002, 0, h, -.1, .056), kit.box(-w, w, h - .01, h + .022, -.1, .056), kit.box(-w - .18, w + .18, h + .16, h + .18, 0, .08), kit.box(-w - .165, -w - .15, 0, h + .16, 0, .058), kit.box(w + .15, w + .165, 0, h + .16, 0, .058));
        b.add(silk, kit.box(-w - .16, w + .16, h + .18, SPRING, -.1, 0)).add(gilt, new THREE.CircleGeometry(.1, kit.seg(20), 0, Math.PI).translate(0, h + .18, .012)).add(brass, new THREE.TorusGeometry(.1, .008, 6, kit.seg(18), Math.PI).translate(0, h + .18, .014));
        b.add(dark, kit.box(-w, w, -.004, .014, -.1, .0));
        b.add(kit.mat.white, kit.box(w + .215, w + .385, 1.46, 1.6, 0, .014)).add(brass, kit.frame(w + .205, w + .395, 1.45, 1.61, .008, trim.map(([o, u]) => [o * .25, u * .4])));
    };
    const place = ([s, z]) => kit.at(s, 0, z, -s * Math.PI / 2), leaf = new THREE.Group(), plates = [];
    doors.forEach((door, i) => {
        const b = kit.batch(), home = !i; surround(b); if (!home) b.put(leafOf(), kit.at(0, 0, -.05)); set.put(b, place(door));
        const at = new THREE.Matrix4().multiplyMatrices(place(door), kit.at(DOOR.w + .3, 1.53, .0165)); for (const text of home ? [number].flat() : [numbers[i - 1] ?? '']) { const plate = kit.label(String(text), .085, { color: '#2a1206' }); plate.applyMatrix4(at); group.add(plate); if (home) { plate.visible = !plates.length; plates.push(plate); } }
        if (home) { const swing = new THREE.Group(), panel = leafOf().build({ cast: false }); panel.position.x = DOOR.w; panel.position.z = -.05; swing.add(panel); swing.position.x = -DOOR.w; swing.name = 'swing'; leaf.add(swing); leaf.applyMatrix4(place(door)); group.add(leaf); }
    });

    // ---- vault: ivory stucco between gilded ribs, light running along its foot
    const bow = (a, k = 1) => [Math.cos(a) * k, SPRING + Math.sin(a) * RISE * k];
    set.add(ivory, kit.sheet(kit.seg(20), 16, (u, v) => { const [x, y] = bow(u * Math.PI); return [x, y, -v * LONG]; }, [2.4, LONG]));
    const rib = kit.batch(); rib.add(stucco, kit.sheet(kit.seg(20), 1, (u, v) => { const [x, y] = bow(u * Math.PI, .955); return [x, y, (v - .5) * .2]; }, [2.4, .2]), ...[-1, 1].map((s) => kit.sheet(kit.seg(20), 1, (u, v) => { const [x, y] = bow(u * Math.PI, v ? 1 : .955); return [x, y, s * .1]; }, [2.4, .05])));
    rib.add(gilt, kit.sheet(kit.seg(20), 1, (u, v) => { const [x, y] = bow(u * Math.PI, .948); return [x, y, (v - .5) * .09]; }, [2.4, .09]));
    for (const s of [-1, 1]) rib.add(walnut, kit.box(s * .955, s, 0, SPRING - .12, -.11, .11)).add(brass, kit.box(s * .95, s, SPRING - .12, SPRING - .1, -.12, .12), kit.box(s * .95, s, 1.0, 1.02, -.12, .12), kit.box(s * .947, s * .955, .2, SPRING - .2, -.055, -.048), kit.box(s * .947, s * .955, .2, SPRING - .2, .048, .055)).add(gilt, kit.box(s * .915, s, SPRING - .1, SPRING, -.14, .14));
    set.put(rib, ...ribs.map((z) => kit.at(0, 0, z)));
    for (const s of [-1, 1]) set.add(stucco, kit.box(s * .9, s, SPRING, SPRING + .035, -LONG, 0)).add(brass, kit.box(s * .895, s * .9, SPRING - .004, SPRING + .05, -LONG, 0)).add(cove, kit.box(s * .915, s * .95, SPRING + .036, SPRING + .046, -LONG, 0));

    // ---- lanterns: one under every other rib, a pair of sconces on the pilasters
    const lantern = (size, b = kit.batch()) => {
        const shape = LANTERN.map(([r, h]) => [r * size, h * size]); b.add(pearl, kit.lathe(0, 0, 0, shape.slice(4, 10), kit.seg(16))).add(brass, kit.lathe(0, 0, 0, shape.slice(0, 5), kit.seg(12)), kit.lathe(0, 0, 0, shape.slice(9), kit.seg(12)), kit.ring(0, .42 * size, 0, .312 * size, .009 * size, kit.seg(20)));
        for (let i = 0; i < 8; i++) { const a = i / 8 * Math.PI * 2; b.add(brass, kit.tube(shape.slice(4, 10).map(([r, h]) => [Math.cos(a) * r * 1.01, h, Math.sin(a) * r * 1.01]), .007 * size, kit.seg(10), 4)); }
        return b;
    };
    const lights = [], hang = lantern(.42); hang.add(brass, kit.cylinder(0, .38, .62, 0, .004, .004, 6));
    const middle = [-1.1, -3.0, -5.35, -7.65, -10, -12.45]; group.add(hang.scatter(middle.map((z) => kit.at(0, SPRING + RISE - .66, z)), { cast: false }));
    middle.forEach((z) => { lights.push({ at: [0, 2.45, z], power: .95, range: 5, color: LIGHT }); pools.light(0, .016, z, 1.5, 1.7, .3); });
    const sconce = lantern(.25); sconce.add(brass, kit.tube([[-.09, -.04, 0], [-.04, -.08, 0], [0, -.03, 0], [0, .01, 0]], .008, 10, 6), kit.lathe(0, 0, 0, [[.001, 0], [.045, .004], [.04, .012], [.001, .016]], 14).rotateZ(-Math.PI / 2).translate(-.095, -.03, 0));
    group.add(sconce.scatter(ribs.flatMap((z) => [kit.at(-.855, 1.62, z), kit.at(.855, 1.62, z, Math.PI)]), { cast: false }));
    ribs.forEach((z) => [-1, 1].forEach((s) => { lights.push({ at: [s * .8, 1.74, z], power: .4, range: 3, color: LIGHT }); pools.light(s * .99, 1.95, z - .01, 1.1, 1.5, .34, undefined, s > 0 ? '-x' : 'x'); }));

    // ---- far end: a niche with a glowing screen, a marble console, orchids in a tall vase
    const end = -LONG, lunette = new THREE.CircleGeometry(1, kit.seg(24), 0, Math.PI).scale(1, RISE, 1); set.add(stucco, lunette.clone().rotateY(Math.PI).translate(0, SPRING, -.002)).add(silk, kit.box(-1, -.72, 0, SPRING, -.002, .05), kit.box(.72, 1, 0, SPRING, -.002, .05)); set.add(black, kit.box(-1, 1, 0, SPRING, end - .1, end)).add(stucco, lunette.translate(0, SPRING, end + .002));
    const arch = (r, y0, y1) => { const p = []; p.push([-r, y0, 0]); for (let i = 0; i <= 16; i++) { const a = Math.PI * (1 - i / 16); p.push([Math.cos(a) * r, y1 + Math.sin(a) * r, 0]); } p.push([r, y0, 0]); return p; };
    const opening = new THREE.Shape(arch(.6, .9, 1.75).map(([x, y]) => new THREE.Vector2(x, y))), flat = (z) => { const g = new THREE.ShapeGeometry(opening, 10), uv = g.attributes.uv, p = g.attributes.position; for (let i = 0; i < p.count; i++) uv.setXY(i, p.getX(i), p.getY(i)); return g.translate(0, 0, z); };
    const glow = kit.material('niche', { color: 0x1a0e06, emissive: 0xff9a4a, emissiveIntensity: .9 });
    set.add(glow, flat(end + .01)).add(jali, flat(end + .055)).add(gilt, kit.sweep([[-.02, 0], [-.02, .07], [.09, .09], [.11, 0]], arch(.6, .9, 1.75).map(([x, y]) => [x, y, end]), [0, 0, 1]));
    set.add(marble, kit.box(-.72, .72, .82, .87, end + .02, end + .42)).add(rosewood, kit.box(-.66, .66, .68, .82, end + .04, end + .38)).add(brass, kit.box(-.67, .67, .675, .69, end + .04, end + .39), ...[-1, 1].flatMap((s) => [kit.cylinder(s * .58, 0, .68, end + .33, .012, .022, 10), kit.sphere(s * .58, .03, end + .33, .028, 10)]));
    set.add(kit.mat.azulejo, kit.lathe(0, .87, end + .23, [[.001, 0], [.06, .005], [.09, .06], [.12, .15], [.1, .25], [.05, .31], [.06, .34]], kit.seg(20)));
    const petals = kit.batch(); for (let k = 0; k < 5; k++) { const a = k * 1.3 + .4, lean = .16 + k * .035, stem = [0, .25, .5, .75, 1].map((t) => [Math.cos(a) * lean * t * t * 1.6, 1.18 + t * (.62 + k * .05) - t ** 3 * .16, end + .25 + Math.sin(a) * lean * t * t * .7]); petals.add(kit.material('stalk', { color: 0x3d5a36, roughness: .6 }), kit.tube(stem, .004, 10, 5)); for (let i = 1; i < 5; i++) for (let q = 0; q < 2; q++) { const p = stem[i]; petals.add(kit.material(q ? 'orchid' : 'orchidHeart', { color: q ? 0xf2d9e6 : 0xc2476f, roughness: .7, side: THREE.DoubleSide }), q ? new THREE.CircleGeometry(.034, 5).rotateZ(i + k).translate(p[0], p[1], p[2] + .012) : new THREE.SphereGeometry(.009, 6, 5).translate(p[0], p[1], p[2] + .018)); } }
    group.add(petals.build({ cast: false })); lights.push({ at: [0, 1.7, end + .5], power: 1, range: 4, color: LIGHT });

    group.add(set.build({ cast: false }), pools.build());
    group.traverse((o) => { o.receiveShadow = o.isMesh && !o.material.transparent; });
    kit.bake(group, { rooms: [[-1, 1, 0, SPRING + RISE, -LONG, 0]], ambient: { up: 0x4c3a34, down: 0x6a5244, side: 0x46383a }, env: .75, lights: [...lights, ...Array.from({ length: 7 }, (_, i) => [-1, 1].map((s) => ({ at: [s * .86, SPRING + .1, -1 - i * 2], power: .22, range: 2.4, color: LIGHT }))).flat()] });
    const swing = leaf.getObjectByName('swing'), HALF = Math.PI * .56;
    return {
        group, anchors: { lift: V(0, 0, -.9), door: V(1, 0, HOME), number: V(1, 1.53, HOME + DOOR.w + .3), handle: V(1, 1, HOME + DOOR.w * .8) },
        cameras: { long: { pos: V(.25, 1.6, -1), look: V(-.05, 1.35, -9), fov: 55 } },
        /** The guest's door: 0 closed, 1 open into the room. */
        open(k) { swing.rotation.y = k * HALF; },
        /** Which of its numbers the guest's door wears, when ``number`` is a list. */
        plate(n) { plates.forEach((p, i) => { p.visible = i === n; }); },
        update() {}, dispose() { group.removeFromParent(); group.traverse((o) => { o.geometry?.dispose(); o.dispose?.(); }); },
    };
}
