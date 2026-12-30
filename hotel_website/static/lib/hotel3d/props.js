// Things that move through the story: the hotel car, the suitcase, both trolleys, dinner, telephone, key card and bill.
// Each is a group with its origin where it is held or stands; long sides and noses point to +Z.
import { THREE } from './kit.js';
import { dish, lamplit, steam, wineGlass } from './table.js';

const { lerp, smoothstep } = THREE.MathUtils;

/** A saloon of the old school: pontoon wings, ivory roof, brass grille, warm headlamps. 4.5 m long, nose to +Z. */
function car(kit) {
    const b = kit.batch(), { brass, lamp, dark } = kit.mat, seg = kit.seg, paint = kit.material('carPaint', { color: 0x1b2a80, roughness: .18, metalness: .3 }), cream = kit.material('carRoof', { color: 0xefe2cb, roughness: .22 }), pane = kit.material('carGlass', { color: 0x141026, roughness: .04, metalness: .6 }), tyre = kit.material('tyre', { color: 0x0c0b10, roughness: .85 });
    // Shell: ``half`` width and ``top`` height along the length, a squarish arch across
    const shell = (z0, z1, half, low, top, { from = 0, to = 1, grow = 0, n = 3, nu = 18, nv = 22 } = {}) => kit.sheet(seg(nu), seg(nv), (u, v) => {
        const a = Math.PI * lerp(from, to, u), c = Math.cos(a), s = Math.sin(a), z = lerp(z0, z1, v), w = half(z) + grow, h = top(z) + grow - low;
        return [Math.sign(c) * Math.pow(Math.abs(c), 2 / n) * w, low + Math.pow(Math.max(s, 0), 2 / n) * h, z];
    }, [2, 4]);
    const ends = (z, a, b, k = 4) => Math.pow(Math.max(1 - Math.pow(Math.abs((z - (a + b) / 2) / ((b - a) / 2)), k), 0), 1 / k);
    b.add(paint, shell(-2.2, 2.2, (z) => .74 * ends(z, -2.2, 2.2, 5), .3, (z) => .3 + (z > .7 ? lerp(.66, .6, (z - .7) / 1.5) : z < -1.2 ? lerp(.66, .5, (-1.2 - z) / 1) : .66) * ends(z, -2.2, 2.2, 7)));
    const roofline = (z) => .9 + .58 * smoothstep(z, -1.75, -.95) * (1 - smoothstep(z, .3, .98)), cabin = (z) => .64 - .05 * smoothstep(Math.abs(z + .3), .5, 1.3);
    b.add(pane, shell(-1.66, .95, cabin, .86, roofline, { n: 2.7 }));
    b.add(cream, shell(-1.2, .42, cabin, .86, roofline, { from: .24, to: .76, grow: .014, n: 2.7 }));
    for (const [a, c] of [[-1.68, -1.2], [-.42, -.34], [.4, .5]]) b.add(paint, shell(a, c, cabin, .86, roofline, { grow: .01, n: 2.7, nv: 4 }));
    for (const s of [-1, 1]) {
        for (const z of [-1.32, 1.36]) { // wing, tyre, hub
            b.add(paint, kit.sheet(seg(18), 6, (u, v) => { const a = lerp(-.28, Math.PI + .28, u), r = .43 - .05 * v ** 3 + (Math.cos(a) * (z > 0 ? -1 : 1) > 0 ? .16 * Math.cos(a) ** 2 : 0); return [s * lerp(.46, .84, v), .36 + Math.sin(a) * .43 * (1 - .1 * v ** 3), z + Math.cos(a) * r]; }, [2, .4]), kit.sheet(seg(18), 1, (u, v) => { const a = lerp(-.28, Math.PI + .28, u), r = lerp(.345, .38 + (Math.cos(a) * (z > 0 ? -1 : 1) > 0 ? .16 * Math.cos(a) ** 2 : 0), v); return [s * .838, .36 + Math.sin(a) * lerp(.345, .387, v), z + Math.cos(a) * r]; }));
            const wheel = (g) => g.rotateZ(Math.PI / 2).translate(s * .74, .33, z); b.add(tyre, wheel(new THREE.CylinderGeometry(.33, .33, .17, seg(28)))).add(cream, wheel(new THREE.RingGeometry(.17, .265, seg(28)).rotateX(s > 0 ? Math.PI / 2 : -Math.PI / 2).translate(0, s > 0 ? -.087 : .087, 0))).add(brass, new THREE.SphereGeometry(.15, seg(18), 10).scale(.3, 1, 1).translate(s * .825, .33, z));
        }
        b.add(brass, kit.box(s * .735, s * .752, .72, .735, -1.9, 1.7), kit.box(s * .735, s * .775, .3, .33, -.82, .84), kit.box(s * .737, s * .765, .79, .805, -.62, -.48), kit.box(s * .737, s * .765, .79, .805, .28, .42));
        b.add(brass, kit.lathe(0, 0, 0, [[.001, -.16], [.06, -.12], [.098, -.02], [.1, 0]], seg(20)).rotateX(Math.PI / 2).translate(s * .56, .78, 2.02)).add(lamp, new THREE.SphereGeometry(.088, 14, 8).scale(1, 1, .35).translate(s * .56, .78, 2.02));
        b.add(kit.material('tailLamp', { color: 0x3a0508, emissive: 0xff2a1c, emissiveIntensity: 1.6 }), new THREE.SphereGeometry(.055, 12, 8).scale(1, 1.3, .6).translate(s * .56, .66, -2.14));
        b.add(dark, kit.box(s * .734, s * .739, .36, .86, -.4, -.39), kit.box(s * .734, s * .739, .36, .86, .5, .51), kit.box(s * .734, s * .739, .36, .86, -1.02, -1.01));
    }
    for (const [z, y] of [[2.28, .42], [-2.27, .42]]) b.add(brass, kit.tube([[-.8, y, z - Math.sign(z) * .22], [-.6, y, z - Math.sign(z) * .04], [0, y, z], [.6, y, z - Math.sign(z) * .04], [.8, y, z - Math.sign(z) * .22]], .035, seg(20), 8));
    b.add(brass, ...Array.from({ length: 11 }, (_, i) => kit.box((i - 5) * .042 - .008, (i - 5) * .042 + .008, .46, .82 - Math.abs(i - 5) * .012, 2.17, 2.215)), kit.sweep([[0, 0], [0, .05], [.03, .05], [.03, 0]], [[-.25, .44, 2.17], [-.25, .78, 2.17], [-.12, .86, 2.17], [.12, .86, 2.17], [.25, .78, 2.17], [.25, .44, 2.17]], [0, 0, 1], true), kit.sphere(0, 1.0, 1.95, .03, 10));
    return b;
}

/** Leather case with brass corners. Origin in the handle, long side along Z. */
function suitcase(kit) {
    const b = kit.batch(), { brass } = kit.mat, hide = kit.material('hide', { color: 0x7a3f20, roughness: .42 }), dark = kit.material('strap', { color: 0x3c1c10, roughness: .5 }), [y0, y1, x, z] = [-.5, -.075, .075, .31];
    b.add(hide, kit.soft(-x, x, y0, y1, -z, z, .035)).add(dark, ...[-.17, .17].map((k) => kit.box(-x - .006, x + .006, y0 - .004, y1 + .006, k - .02, k + .02)), kit.box(-.004, .004, y0 - .003, y1 + .003, -z - .003, z + .003), kit.tube([[0, -.075, -.085], [0, -.02, -.075], [0, 0, -.045], [0, 0, .045], [0, -.02, .075], [0, -.075, .085]], .013, 18, 8));
    for (const i of [-1, 1]) for (const k of [-1, 1]) for (const y of [y0 + .03, y1 - .03]) b.add(brass, kit.soft(i * (x - .045), i * (x + .006), y - .036, y + .036, k * (z - .05), k * (z + .006), .012));
    b.add(brass, ...[-.17, .17].map((k) => kit.box(-x - .012, -x - .004, -.2, -.14, k - .026, k + .026)), ...[-.17, .17].map((k) => kit.box(x + .004, x + .012, -.2, -.14, k - .026, k + .026)), ...[-.085, .085].map((k) => kit.sphere(0, -.074, k, .014, 8)));
    return b;
}

/** The bellhop's brass birdcage. Pushed from −Z by a rail at 1 m. */
function luggageTrolley(kit) {
    const b = kit.batch(), { brass } = kit.mat, plush = kit.velvet(0x8e2f4e), tyre = kit.material('tyre'), [x, z] = [.28, .44];
    b.add(plush, kit.soft(-x, x, .245, .3, -z, z, .02)).add(brass, kit.box(-x - .012, x + .012, .2, .255, -z - .012, z + .012));
    for (const i of [-1, 1]) {
        for (const k of [-1, 1]) {
            b.add(brass, kit.cylinder(i * x, .25, 1.35, k * z, .016, .016, 10), kit.sphere(i * x, 1.35, k * z, .024, 10), kit.sphere(i * x, .3, k * z, .027, 10), kit.cylinder(i * (x - .05), .1, .2, k * (z - .07), .012, .012, 8));
            b.add(tyre, new THREE.CylinderGeometry(.075, .075, .035, kit.seg(16)).rotateZ(Math.PI / 2).translate(i * (x - .05), .075, k * (z - .07))).add(brass, new THREE.CylinderGeometry(.04, .04, .04, 10).rotateZ(Math.PI / 2).translate(i * (x - .05), .075, k * (z - .07)));
            b.add(brass, kit.tube([[i * x, 1.35, k * z], [i * x * .96, 1.56, k * z * .94], [i * x * .6, 1.74, k * z * .58], [0, 1.8, 0]], .014, 14, 8));
        }
        b.add(brass, kit.cylinder(0, -z, z, 0, .011, .011, 8).rotateX(Math.PI / 2).translate(i * x, .62, 0));
    }
    b.add(brass, kit.cylinder(0, -x, x, 0, .014, .014, 10).rotateZ(Math.PI / 2).translate(0, 1.0, -z), kit.cylinder(0, -x, x, 0, .011, .011, 8).rotateZ(Math.PI / 2).translate(0, .62, z), kit.sphere(0, 1.83, 0, .035, 12), kit.lathe(0, 1.85, 0, [[.012, 0], [.02, .03], [.004, .08]], 10));
    return b;
}

/** Room service: linen to the floor, silver, a flower and a coffee pot. Plate and cloche are things of their own: they are served in the restaurant too. */
function dinnerTrolley(kit) {
    const b = kit.batch(), { brass, white, crystal, dark, petal } = kit.mat, linen = kit.linen(0xf7f1e8), silver = kit.material('silver', { color: 0xe9e6e2, roughness: .14, metalness: 1 }), [x, z, top] = [.27, .42, .8];
    const edge = (u) => { const t = (u % 1) * 4, i = Math.floor(t), f = t - i, c = [[-x, -z], [x, -z], [x, z], [-x, z], [-x, -z]]; return [lerp(c[i][0], c[i + 1][0], f), lerp(c[i][1], c[i + 1][1], f)]; };
    b.add(linen, kit.soft(-x - .005, x + .005, top - .02, top, -z - .005, z + .005, .012), kit.sheet(kit.seg(120), 5, (u, v) => { const [px, pz] = edge(u), fold = .016 * Math.sin(u * 150) * v + .02 * v, l = Math.hypot(px, pz) || 1; return [px * (1 + fold / l * 1.6), lerp(top - .01, .16, v), pz * (1 + fold / l * 1.6)]; }, [3, .6], true));
    for (const i of [-1, 1]) for (const k of [-1, 1]) b.add(brass, new THREE.TorusGeometry(.055, .014, 8, 16).rotateY(Math.PI / 2).translate(i * (x - .04), .07, k * (z - .06)), kit.cylinder(i * (x - .04), .11, .2, k * (z - .06), .01, .01, 8));
    b.add(brass, kit.tube([[-x + .04, top - .05, -z], [-x + .04, top + .1, -z - .1], [x - .04, top + .1, -z - .1], [x - .04, top - .05, -z]], .013, 24, 8));
    b.add(white, kit.lathe(-.17, top, -.26, [[.001, 0], [.03, .002], [.035, .05], [.02, .09], [.024, .13]], 14), kit.lathe(.17, top, -.16, [[.001, .004], [.03, .006], [.058, .012], [.03, .002]], 18), kit.lathe(.17, top + .01, -.16, [[.02, 0], [.034, .02], [.04, .055], [.037, .055], [.001, .045]], 18));
    b.add(silver, kit.box(-.2, -.185, top, top + .004, -.05, .15), kit.box(.185, .2, top, top + .004, -.05, .15), kit.box(.212, .222, top, top + .004, -.05, .13)).add(crystal, kit.lathe(.15, top, .3, [[.028, 0], [.032, .09]], 14)); // and the coffee pot
    b.add(silver, kit.lathe(-.13, top, .3, [[.001, .002], [.045, .002], [.05, .012], [.062, .05], [.058, .1], [.036, .15], [.032, .185], [.04, .195], [.03, .21], [.012, .222], [.008, .232], [.014, .244], [.001, .252]], kit.seg(24)), kit.tube([[-.075, top + .06, .3], [-.045, top + .09, .3], [-.035, top + .15, .3], [-.015, top + .18, .3]], .009, 14, 8)).add(dark, kit.tube([[-.165, top + .175, .3], [-.225, top + .17, .3], [-.225, top + .08, .3], [-.19, top + .06, .3]], .008, 14, 8));
    const tint = (g, c) => { const k = new THREE.Color(c), n = g.attributes.position.count, a = new Float32Array(n * 3); for (let i = 0; i < n; i++) k.toArray(a, i * 3); return g.setAttribute('color', new THREE.BufferAttribute(a, 3)); };
    for (let i = 0; i < 5; i++) { const a = i * 1.26, r = i ? .035 : 0; b.add(petal, tint(new THREE.SphereGeometry(.03, 8, 6).scale(1, .75, 1).translate(-.17 + Math.cos(a) * r, top + .16 + (i ? 0 : .02), -.26 + Math.sin(a) * r), i % 2 ? 0xf6dfe6 : 0xd9506f)); }
    const cover = kit.batch().add(silver, kit.lathe(0, 0, 0, [[.128, 0], [.13, .008], [.126, .04], [.108, .085], [.075, .117], [.035, .131], [.004, .134]], kit.seg(48), 28), kit.ring(0, .004, 0, .129, .0032, kit.seg(48)), kit.lathe(0, 0, 0, [[.012, .133], [.006, .138], [.005, .146], [.012, .151], [.0155, .16], [.012, .17], [.001, .173]], kit.seg(18), 14)) // the knob is what the waiter holds: .16 up;
    return { table: b, cover };
}

function telephone(kit) {
    const { brass, white } = kit.mat, ivory = kit.material('bakelite', { color: 0xf0e4cf, roughness: .22 });
    const base = kit.batch().add(ivory, kit.lathe(0, 0, 0, [[.001, 0], [.085, 0], [.085, .012], [.05, .05], [.03, .06], [.001, .06]], kit.seg(20))).add(brass, kit.cylinder(0, .05, .085, 0, .012, .02, 10), kit.box(-.05, .05, .085, .092, -.008, .008), kit.ring(0, .032, .05, .028, .004)).add(white, kit.sphere(0, .03, .052, .024, 10));
    const handset = kit.batch().add(ivory, kit.tube([[0, -.085, .022], [0, -.07, -.005], [0, 0, -.016], [0, .07, -.005], [0, .085, .022]], .012, 18, 8)).add(brass, ...[-.086, .086].map((y) => new THREE.CylinderGeometry(.026, .02, .03, 14).rotateX(Math.PI / 2).translate(0, y, .028)));
    return { base, handset };
}

const INDOORS = ['dinner', 'dish', 'breakfast', 'phone', 'handset', 'card', 'bill'];
/** Builds the props once (``wanted``: only these). They share materials, so each is two to six draw calls. */
export function buildProps(kit, wanted) {
    const dinner = dinnerTrolley(kit), phone = telephone(kit), { brass } = kit.mat, card = kit.batch().add(kit.mat.white, kit.soft(-.034, .034, -.002, .002, -.054, .054, .0018)).add(brass, kit.box(-.034, .034, -.0026, .0026, -.042, -.028), kit.box(-.01, .01, -.0026, .0026, .012, .032));
    const bill = kit.batch().add(kit.mat.navy, kit.box(-.11, .11, 0, .006, -.155, .155)).add(kit.mat.white, kit.box(-.095, .095, .006, .009, -.14, .14)).add(brass, kit.box(-.11, .11, .006, .012, -.155, -.13));
    // the pen lies as the hand holds it: its origin is between the fingers, its point ahead of them
    const nib = new THREE.Vector3(.018, -.072, -.024).normalize(), pen = (y0, y1, r0, r1) => new THREE.CylinderGeometry(r1, r0, y1 - y0, 12).translate(0, (y0 + y1) / 2, 0).applyQuaternion(new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, -1, 0), nib));
    const hot = () => { const wisp = steam(kit); return { build: () => new THREE.Group().add(wisp) }; };
    const parts = { car: () => car(kit), suitcase: () => suitcase(kit), trolley: () => luggageTrolley(kit), dinner: () => dinner.table, dish: () => dish(kit), breakfast: () => dish(kit, 'Salmon and Avocado'), cloche: () => dinner.cover, glass: () => wineGlass(kit, 0x7a0a20), phone: () => phone.base, handset: () => phone.handset, pen: () => kit.batch().add(kit.mat.navy, pen(-.022, .1, .0042, .0038)).add(brass, pen(-.036, -.022, .0008, .0034), pen(.03, .033, .0045, .0045), pen(.1, .104, .0036, .002)), steam: hot, card: () => card, bill: () => bill };
    return Object.fromEntries((wanted || Object.keys(parts)).map((name) => { const group = parts[name]().build(); group.name = name; group.visible = false; if (INDOORS.includes(name)) lamplit(group); return [name, group]; }));
}
