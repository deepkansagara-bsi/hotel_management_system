// The lift: marble portal with a brass dial, lantern doors, and a mirrored cab. Origin in the middle of the doorway at
// floor level; the hall is at +Z, the cab behind it at −Z. One lift serves both floors of the story: move its group.
import { THREE } from './kit.js';

const PI = Math.PI, V = (...a) => new THREE.Vector3(...a), W = .7, H = 2.3, DEEP = [-2.22, -.12], SIDE = 1.05, TOP = 2.62;
/** Outline of the house lantern, [half width, height] for a lantern one metre tall. Also used by the corridor. */
export const LANTERN = [[0, 0], [.03, .02], [.045, .06], [.02, .09], [.1, .13], [.24, .26], [.31, .42], [.3, .55], [.22, .68], [.1, .78], [.12, .8], [.06, .84], [.03, .9], [.035, .94], [0, .95]];

export function buildLift(kit, { floors = 8 } = {}) {
    const group = new THREE.Group(), { brass, gilt, ivory, blue, walnut, onyx, pearl, lamp, cove, dark } = kit.mat, mirror = kit.lookingGlass('lift'), fixed = kit.batch(), levels = floors + 1, LIGHT = 0xffd3a6;
    const satin = kit.material('satinBrass', { color: 0xc99a56, roughness: .4, metalness: .72 }); // large brass sheets: takes light, not only reflections
    const angle = (level) => Math.PI * (1.08 - 1.16 * level / floors); // dial: ground floor on the left
    const trim = [[0, 0], [0, .02], [.012, .032], [.034, .03], [.05, .012], [.05, 0]];

    // ---- portal: stepped marble, a brass line, and the dial in an onyx half moon
    const portal = (x, top, z, mat, wide) => fixed.add(mat, kit.box(-x - wide, -x, 0, top, 0, z), kit.box(x, x + wide, 0, top, 0, z), kit.box(-x - wide, x + wide, top, top + wide, 0, z));
    portal(W, H, .05, brass, .035); portal(W + .035, H + .035, .09, blue, .16); portal(W + .195, H + .035, .12, brass, .018); portal(W + .213, H + .053, .07, ivory, .09);
    for (const s of [-1, 1]) fixed.add(brass, kit.box(s * (W + .115) - .01, s * (W + .115) + .01, .25, H - .1, .09, .098), kit.lathe(s * (W + .115), H - .06, .1, LANTERN.map(([r, h]) => [r * .2, h * .22]), kit.seg(12)));
    fixed.add(dark, kit.box(-W, W, -.004, .002, -.12, .05), kit.box(-W - .1, W + .1, -.08, -.005, -.14, .2)).add(brass, kit.box(-W, W, 0, .006, -.075, -.055), kit.box(-W, W, 0, .006, .035, .05));
    // half moon above the door, a number per floor
    const at = (g) => g.translate(0, H + .4, .02), half = (r0, r1, z) => at(new THREE.RingGeometry(r0, r1, kit.seg(40), 1, -.1, Math.PI + .2).translate(0, 0, z)), arc = (r, thick, z) => at(new THREE.TorusGeometry(r, thick, 6, kit.seg(40), Math.PI + .2).rotateZ(-.1).translate(0, 0, z));
    fixed.add(onyx, half(.001, .27, .022)).add(gilt, half(.27, .31, .03)).add(brass, arc(.31, .011, .03), arc(.175, .004, .026), at(new THREE.SphereGeometry(.03, 12, 8).scale(1, 1, .6).translate(0, 0, .035)));
    for (let i = 0; i < levels; i++) fixed.add(brass, at(new THREE.SphereGeometry(.0075, 8, 6).translate(Math.cos(angle(i)) * .255, Math.sin(angle(i)) * .255, .026)));
    const numbers = new THREE.MeshBasicMaterial({ transparent: true, depthWrite: false, map: kit.texture(512, (g, s) => {
        g.clearRect(0, 0, s, s); g.font = "600 34px 'Space Grotesk', sans-serif"; g.textAlign = 'center'; g.textBaseline = 'middle'; g.fillStyle = '#3a1708';
        for (let i = 0; i < levels; i++) g.fillText(i || 'G', s / 2 + Math.cos(angle(i)) * .213 * s / .7, s / 2 - Math.sin(angle(i)) * .213 * s / .7);
    }) });
    const hand = new THREE.Mesh(kit.merge([new THREE.ConeGeometry(.014, .2, 4).scale(1, 1, .4).translate(0, .12, 0), new THREE.TorusGeometry(.017, .004, 5, 14).translate(0, .19, 0)]), brass); hand.position.set(0, H + .4, .066);
    group.add(hand, new THREE.Mesh(at(new THREE.PlaneGeometry(.7, .7).translate(0, 0, .034)), numbers));

    // ---- doors: one lantern across both leaves, rays behind it
    const leaves = [-1, 1].map((s) => {
        const leaf = kit.batch(), x = (a, b) => s > 0 ? [a, b] : [-b, -a], face = -.028, panel = (a, b, y0, y1) => leaf.add(gilt, kit.box(...x(a, b), y0, y1, face - .004, face + .004)).add(brass, kit.frame(...x(a, b), y0, y1, face, trim));
        leaf.add(satin, kit.box(...x(0, W + .01), 0, H, -.07, face));
        panel(.07, W - .07, .12, .5); panel(.07, W - .07, H - .34, H - .1);
        const shape = LANTERN.map(([r, h]) => new THREE.Vector2(r * .98, h * 1.12)), relief = (deep, back = 0) => new THREE.LatheGeometry(shape, kit.seg(14), (s > 0 ? back : -1 - back) * PI / 2, PI / 2).scale(1, 1, deep).translate(0, .66, back ? -.07 : face); // a quarter of the lantern on each side of each leaf
        leaf.add(satin, relief(.16), relief(.12, 1));
        for (let k = 0; k <= 4; k++) { const a = k / 4 * Math.PI / 2 * s; leaf.add(brass, kit.tube(LANTERN.slice(4, 10).map(([r, h]) => [Math.sin(a) * r * .99, .66 + h * 1.12, face + Math.cos(a) * r * .99 * .165]), .006, kit.seg(18), 5)); }
        for (let k = 1; k < 12; k++) { // rays of light, cut at the edge of the panel
            const a = k / 12 * Math.PI, dx = Math.sin(a), dy = Math.cos(a), far = Math.min((W - .075) / dx, dy > 0 ? .56 / dy : 9, dy < 0 ? -.62 / dy : 9), near = .4;
            if (far > near + .03) leaf.add(brass, new THREE.BoxGeometry(.012, far - near, .008).translate(0, (far + near) / 2, 0).rotateZ(-a * s).translate(0, 1.16, face + .003));
        }
        leaf.add(brass, ...[[.12, .5], [.56, H - .4], [H - .34, H - .1]].map(([y0, y1]) => kit.frame(...x(.07, W - .07), y0, y1, 0, trim).rotateY(PI).translate(s * W, 0, -.07)));
        leaf.add(brass, kit.frame(...x(.045, W - .045), .56, H - .4, face, trim.map(([o, u]) => [o * .7, u * .7])), kit.box(...x(.004, .014), 0, H, face, face + .02));
        const built = leaf.build({ cast: false }); group.add(built);
        return built;
    });

    // ---- cab: navy marble floor with a brass star, onyx behind brass, marble above a lit handrail, a looking glass at the back
    const [z0, z1] = DEEP, zc = (z0 + z1) / 2, room = [-SIDE, SIDE, 0, TOP, z0, z1];
    fixed.add(blue, kit.box(-SIDE, SIDE, -.04, 0, z0, z1, .35)).add(brass, ...[[.9, .02], [.82, .008]].flatMap(([r, w]) => [[-r, r, -r, -r + w], [-r, r, r - w, r], [-r, -r + w, -r, r], [r - w, r, -r, r]].map(([a, b, c, d]) => kit.box(a, b, 0, .002, zc + c * 1.02, zc + d * 1.02))));
    const star = new THREE.Shape(); for (let i = 0; i < 32; i++) { const r = i % 2 ? .24 : i % 4 ? .42 : .6, a = i / 32 * Math.PI * 2; star[i ? 'lineTo' : 'moveTo'](Math.sin(a) * r, Math.cos(a) * r); }
    fixed.add(kit.mat.marble, new THREE.ShapeGeometry(star).rotateX(-Math.PI / 2).translate(0, .0025, zc)).add(brass, kit.ring(0, .003, zc, .3, .008), kit.cylinder(0, .001, .005, zc, .1));
    const wall = (w, fill, at) => { // a wall of width w facing +Z around its own origin
        const b = kit.batch(), n = 3, step = (w - .12) / n;
        b.add(walnut, kit.box(-w / 2, w / 2, 0, .1, 0, .035), kit.box(-w / 2, w / 2, .1, TOP, -.02, 0), kit.box(-w / 2, w / 2, 1.0, 1.09, 0, .03), kit.box(-w / 2, w / 2, 2.2, 2.3, 0, .03)).add(brass, kit.box(-w / 2, w / 2, .1, .112, 0, .04), kit.box(-w / 2, w / 2, 1.09, 1.1, 0, .036), kit.box(-w / 2, w / 2, 2.19, 2.2, 0, .036));
        for (let i = 0; i < n; i++) {
            const a = -w / 2 + .06 + i * step + .035, c = a + step - .07;
            b.add(onyx, kit.box(a, c, .19, .92, 0, .008)).add(brass, kit.frame(a, c, .19, .92, .004, trim.map(([o, u]) => [o * .6, u * .6])));
            b.add(fill, kit.box(a, c, 1.16, 2.13, 0, .008)).add(brass, kit.frame(a, c, 1.16, 2.13, .004, trim.map(([o, u]) => [o * .6, u * .6])));
        }
        for (let i = 0; i <= n; i++) b.add(brass, kit.cylinder(-w / 2 + .06 + i * step, .1, 2.2, .012, .009, .009, 8));
        b.add(brass, kit.tube([[-w / 2 + .12, .97, .1], [w / 2 - .12, .97, .1]], .017, 2, 10), ...[-1, 0, 1].map((k) => kit.tube([[k * (w / 2 - .22), .97, .1], [k * (w / 2 - .22), .945, .06], [k * (w / 2 - .22), .95, 0]], .009, 6, 6))).add(cove, kit.box(-w / 2 + .12, w / 2 - .12, .938, .946, .03, .06));
        fixed.put(b, at);
    };
    wall(SIDE * 2, mirror, kit.at(0, 0, z0)); wall(z1 - z0, kit.mat.marble, kit.at(-SIDE, 0, zc, Math.PI / 2)); wall(z1 - z0, kit.mat.marble, kit.at(SIDE, 0, zc, -Math.PI / 2));
    for (const s of [-1, 1]) fixed.add(walnut, kit.box(s * W, s * SIDE, 0, TOP, z1 - .03, z1)).add(brass, kit.box(s * W, s * (W + .02), 0, H, z1 - .045, z1)); // front returns
    fixed.add(walnut, kit.box(-W, W, H, TOP, z1 - .03, z1), kit.box(-SIDE, SIDE, TOP, TOP + .1, z0, z1)).add(brass, kit.box(-W, W, H, H + .02, z1 - .045, z1));
    // ceiling: cove around a gilded frame, pearl lantern bowl
    fixed.add(cove, kit.box(-SIDE + .03, SIDE - .03, TOP - .05, TOP - .035, z0 + .03, z0 + .06), kit.box(-SIDE + .03, SIDE - .03, TOP - .05, TOP - .035, z1 - .09, z1 - .06), ...[-1, 1].map((s) => kit.box(s * (SIDE - .06), s * (SIDE - .03), TOP - .05, TOP - .035, z0, z1)))
        .add(gilt, kit.box(-.86, .86, TOP - .09, TOP - .06, zc - .86, zc + .86)).add(brass, kit.ring(0, TOP - .095, zc, .36, .018), kit.sphere(0, TOP - .262, zc, .016, 8)).add(pearl, kit.lathe(0, TOP - .25, zc, [[.001, 0], [.12, .012], [.24, .055], [.32, .11], [.35, .16]]));
    // control plate with a button per floor, beside the door on the right when you look out
    const px = -W - .18, pz = z1 - .034; fixed.add(satin, kit.box(px - .1, px + .1, .98, 1.72, pz - .012, pz));
    for (let i = 0; i < levels; i++) fixed.add(i === 0 ? cove : lamp, kit.cylinder(0, 0, .012, 0, .017, .015, 12).rotateX(-Math.PI / 2).translate(px + (i % 2 ? -.038 : .038), 1.08 + Math.floor(i / 2) * .085, pz - .012));
    fixed.add(dark, kit.box(-.2, .2, H + .04, TOP - .06, z1 - .05, z1 - .03)); // floor display above the door
    const plates = Array.from({ length: levels }, (_, i) => { const plate = kit.label(i ? String(i) : 'G', .25, { glow: 18, color: '#ffd28a' }); plate.position.set(0, (H + TOP) / 2 + .005, z1 - .053); plate.rotation.y = Math.PI; group.add(plate); return plate; });

    group.add(fixed.build({ cast: false }), kit.pools().light(0, .004, zc, 2, 2, .25).build());
    kit.bake(group, { rooms: [room], shade: .8, env: .8, ambient: { up: 0x5a3c22, down: 0x6a4526, side: 0x4c3220 }, lights: [
        { at: [0, TOP - .35, zc], power: 1.35, range: 5, color: LIGHT }, ...[-1, 1].flatMap((s) => [-.5, .5].map((z) => ({ at: [s * .85, .9, zc + z], power: .16, range: 2 }))), ...[-.5, .5].map((x) => ({ at: [x, .9, z0 + .2], power: .16, range: 2 })),
        { at: [0, 2.5, 1.7], power: 2.2, range: 6, color: LIGHT }, { at: [-.8, 1.7, 1.2], power: .7, range: 4, color: LIGHT }, { at: [.8, 1.7, 1.2], power: .7, range: 4, color: LIGHT }, { at: [0, H + .75, .35], power: .35, range: 2 },
    ] });

    return {
        group, glass: { name: 'lift', from: V(0, 1.6, zc), box: room, at: V(0, 1.645, z0 + .008), to: V(0, 0, 1), w: SIDE, h: .485 },
        anchors: { middle: V(0, 0, zc), outside: V(0, 0, 1.1), panel: V(px, 1.15, pz) },
        cameras: { front: { pos: V(0, 1.55, 3.6), look: V(0, 1.35, 0), fov: 46 }, inside: { pos: V(.85, 1.75, z0 + .2), look: V(-.3, 1.35, z1), fov: 70 } },
        /** open 0…1, level 0…floors (fractions while it moves). */
        set(open, level) {
            leaves.forEach((leaf, i) => { leaf.position.x = (i ? 1 : -1) * open * (W - .03); });
            hand.rotation.z = angle(level) - Math.PI / 2;
            plates.forEach((plate, i) => { plate.visible = i === Math.round(level); });
        },
        update() {}, dispose() { group.removeFromParent(); group.traverse((o) => o.geometry?.dispose()); numbers.dispose(); },
    };
}
