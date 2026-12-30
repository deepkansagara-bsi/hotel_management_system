// What stands on a table: glasses, plates, cutlery, food and drinks. The restaurant is laid with it, the waiter serves it in the
// guest's story, and the tour puts whatever is picked from the menu in front of the visitor. Origins on the table top, metres.
import { THREE, random } from './kit.js';
import { tinted } from './decor.js';

const { lerp } = THREE.MathUtils, PI = Math.PI, TAU = PI * 2;
const food = (kit) => kit.material('food', { roughness: .48, vertexColors: true, sheen: .15, side: THREE.DoubleSide }), glaze = (kit) => kit.material('glaze', { roughness: .12, vertexColors: true });
const silver = (kit) => kit.material('silver', { color: 0xe9e6e2, roughness: .14, metalness: 1 });
/** Food colour: from one tone to the other, patchy, never flat. */
const cooked = (g, from, to, seed = 3) => { const r = random(seed), p = g.attributes.position; return tinted(g, from, to, (i) => { const k = 900; return Math.min(1, Math.max(0, .5 + .3 * Math.sin(p.getX(i) * k * .37 + seed) * Math.cos(p.getZ(i) * k * .31) + .25 * Math.sin(p.getY(i) * k * .5) + (r() - .5) * .35)); }); };
/** Lumpy: pushes every point out or in a little, the same for points that share a place. */
const rough = (g, by, scale = 60) => { const p = g.attributes.position; for (let i = 0; i < p.count; i++) { const [x, y, z] = [p.getX(i), p.getY(i), p.getZ(i)], k = 1 + by * (Math.sin(x * scale + 1) * Math.cos(z * scale * 1.3) + .6 * Math.sin((y + z) * scale * 1.9)); p.setXYZ(i, x * k, y * k, z * k); } g.computeVertexNormals(); return g; };
const onto = (g, x, y, z, turn = 0) => g.rotateY(turn).translate(x, y, z);

// ---------------------------------------------------------------- the laid table
/** Stemware: 21 cm, held at the stem (``STEM`` above the foot). */
export const STEM = .062;
const BOWL = [[.0035, .096], [.018, .104], [.036, .125], [.043, .152], [.0405, .182], [.0345, .212]], FOOT = [[.036, .0005], [.03, .003], [.01, .0065], [.0038, .014], [.0033, .05], [.0035, .096]];
export const wineGlass = (kit, wine) => {
    const b = kit.batch().add(kit.mat.crystal, kit.lathe(0, 0, 0, [...FOOT, ...BOWL.slice(1)], kit.seg(24), kit.seg(30)));
    return wine === undefined ? b : b.add(glaze(kit), tinted(kit.lathe(0, 0, 0, [[.001, .0985], [.016, .105], [.0345, .1265], [.0405, .146], [.0405, .149], [.001, .149]], kit.seg(24)), wine, wine, () => 0));
};
export const plate = (kit, r = .15) => kit.batch().add(kit.mat.white, kit.lathe(0, 0, 0, [[.001, .004], [r * .62, .004], [r * .7, .007], [r * .97, .0165], [r, .0165], [r * .72, .002], [r * .5, 0]], kit.seg(40))).add(kit.mat.brass, kit.ring(0, .017, 0, r * .975, .0011, kit.seg(40)));
/** A fork (``at`` metres to the guest's left) and a knife and spoon to the right. */
export function cutlery(kit, at = .185) {
    const b = kit.batch(), metal = silver(kit), handle = (x) => kit.sheet(4, 8, (u, v) => { const w = lerp(.0058, .0026, Math.min(1, v * 1.4)), a = (u - .5) * PI; return [x - Math.sin(a) * w, .0015 + Math.cos(a) * .0022 + .004 * Math.sin(v * PI), lerp(-.095, .02, v)]; });
    b.add(metal, handle(-at), handle(-at - .026), kit.sheet(4, 6, (u, v) => { const w = lerp(.003, .0105, Math.sin(v * PI * .5)), x = (u - .5) * 2; return [at - x * w, .0015 + .003 * Math.sin(v * PI) - .001 * x * x, lerp(.018, .052, v)]; }), ...[-1.5, -.5, .5, 1.5].map((i) => kit.box(at + i * .0056 - .0013, at + i * .0056 + .0013, .0012, .0028, .05, .094)), handle(at));
    b.add(metal, kit.sheet(1, 6, (u, v) => [-at - .007 + u * .013 * Math.sin(PI * (.25 + v * .75)) ** .5, .003, lerp(.018, .105, v)]), kit.sphere(0, 0, 0, .016, 10).scale(.85, .22, 1.35).translate(-at - .026, .004, .04));
    return b;
}
/** Linen drawn through a brass ring, lying on the plate. */
export const napkin = (kit, cloth) => kit.batch().add(cloth, kit.sheet(kit.small ? 18 : 36, 10, (u, v) => { const w = lerp(.012, .062, Math.abs(v - .42) ** .8 * 1.6), x = (u - .5) * 2; return [-x * w, .012 + .011 * (1 - x * x) * (1 - Math.abs(v - .42)) + .0045 * Math.sin(u * 9 * PI) * (.4 + w * 10), lerp(-.075, .105, v)]; }, [.5, .6])).add(kit.mat.brass, kit.ring(0, .015, 0, .0145, .0022, 16, false).translate(0, 0, 0));

// ---------------------------------------------------------------- food. Each builder fills a batch on the plate, ``y`` = its floor
const HERB = [0x3d6b2a, 0x7fae4a];
const leaf = (kit, size, x, y, z, turn, tones = HERB, lift = .5) => cooked(onto(kit.sheet(4, 5, (u, v) => { const w = Math.sin(PI * Math.min(1, v * .9 + .08)) * size * .3, k = (u - .5) * 2; return [k * w, Math.sin(v * 2) * size * .25 * lift + Math.abs(k) * w * .5, v * size]; }), x, y, z, turn), ...tones, 5);
const fries = (kit, x, z, count, seed) => { const r = random(seed); return Array.from({ length: count }, (_, i) => cooked(kit.box(-.0045, .0045, -.0045, .0045, -.03 - r() * .008, .03).rotateX((r() - .5) * .5).rotateY(r() * PI).translate(x + (r() - .5) * .045, .012 + (i / count) * .03, z + (r() - .5) * .045), 0xd9932f, 0xf6cf70, i)); };
const tomato = (kit, r, x, y, z) => cooked(kit.sphere(0, 0, 0, r, 12).translate(x, y + r * .85, z), 0xb81e12, 0xe2462a, 2);
const lemon = (x, y, z, turn = 0) => [tinted(onto(new THREE.CylinderGeometry(.021, .021, .005, 20), x, y, z, turn), 0xe8b820, 0xf4cf3c, () => .5), tinted(onto(new THREE.CircleGeometry(.0185, 16).rotateX(-PI / 2), x, y + .0028, z, turn), 0xfff3b8, 0xf0d24e, (i) => i % 2)];
const maki = (kit, x, y, z, heart) => [tinted(kit.cylinder(x, y, y + .026, z, .0165, .0165, 16), 0x10180f, 0x1d2a1a, () => .4), cooked(onto(kit.lathe(0, 0, 0, [[.001, .002], [.012, .0025], [.0158, 0]], 14), x, y + .026, z), 0xf2eee4, 0xffffff, 4), cooked(kit.sphere(x, y + .0265, z, .0065, 8).scale(1, 1, 1), ...heart, 3)];
const DISHES = {
    fish: (kit, b, y) => { // seared salmon on greens, asparagus, lemon, sauce
        const fillet = kit.sheet(18, 22, (u, v) => { const a = u * TAU, w = .029 * (1 - .35 * v) * Math.sin(PI * (v * .94 + .03)) ** .3; return [Math.cos(a) * w, .014 + Math.max(-.012, Math.sin(a) * .015) * (1 - .3 * v), lerp(-.06, .06, v)]; });
        const p = fillet.attributes.position; b.add(food(kit), tinted(fillet, 0xe8825a, 0x8a3a18, (i) => (Math.sin(p.getZ(i) * 420 + p.getX(i) * 260) > .72 ? .9 : .12) + (p.getY(i) > .024 ? .12 : 0)).rotateY(.5).translate(.004, y + .006, -.002));
        for (let i = 0; i < 5; i++) b.add(food(kit), cooked(kit.tube([[-.055 + i * .009, y + .005, -.055], [-.045 + i * .009, y + .008, 0], [-.05 + i * .008, y + .005, .055]], .0036, 10, 6), 0x4f7f2c, 0x9cc25a, i), cooked(kit.sphere(0, 0, 0, .0052, 8).scale(.9, .8, 2).translate(-.05 + i * .008, y + .006, .06), 0x3c5f2a, 0x6c8f45, i));
        for (let i = 0; i < 7; i++) b.add(food(kit), leaf(kit, .03, .03 + .012 * Math.cos(i * 2), y + .004, -.035 + .012 * Math.sin(i * 2), i * .9));
        b.add(food(kit), ...lemon(.052, y + .009, .012, .4), tomato(kit, .0085, .045, y, .038), tomato(kit, .0085, .06, y, .036)); for (const [x, z, r] of [[.02, .062, .008], [.038, .064, .0055], [.052, .06, .004], [.0, .064, .0045]]) b.add(glaze(kit), tinted(kit.sphere(0, 0, 0, r, 10).scale(1, .3, 1).translate(x, y + .001, z), 0xc7770f, 0xe9a92c, () => .4));
    },
    pasta: (kit, b, y, name) => { const r = random(6), red = /bolog|pomod|arrab/i.test(name), n = kit.small ? 26 : 46;
        for (let i = 0; i < n; i++) { const h = i / n, a = r() * TAU, R = (.062 - .04 * h) * (.75 + r() * .3), c = [(r() - .5) * .014, (r() - .5) * .014]; b.add(food(kit), cooked(kit.tube(Array.from({ length: 9 }, (_, k) => [c[0] + Math.cos(a + k * .72) * R * (1 + .1 * Math.sin(k * 2 + i)), y + .004 + h * .036 + .004 * Math.sin(k * 1.7 + i), c[1] + Math.sin(a + k * .72) * R]), .0024, 26, 5), 0xe8bd62, 0xf6dc98, i)); }
        b.add(food(kit), cooked(rough(kit.sphere(0, 0, 0, .034, 18).scale(1, .42, 1), .09, 170).translate(0, y + .038, 0), ...(red ? [0x7a1f0d, 0xc2451f] : [0xf2e3b6, 0xfff6da]), 8)); for (let i = 0; i < 3; i++) b.add(food(kit), leaf(kit, .026, 0, y + .052, 0, i * 2.1)); for (let i = 0; i < 14; i++) b.add(food(kit), tinted(kit.box(-.003, .003, 0, .0012, -.0015, .0015).rotateY(r() * 6).translate((r() - .5) * .07, y + .05 - r() * .014, (r() - .5) * .07), 0xfff0c0, 0xfff0c0, () => 0)); },
    pizza: (kit, b, y, name) => { const r = random(12), R = .125, veg = /veg|funghi/i.test(name); b.add(food(kit), cooked(rough(kit.lathe(0, y, 0, [[.001, .004], [R * .84, .004], [R * .9, .012], [R * .97, .013], [R, .006], [R * .96, 0]], kit.seg(44)), .012, 90), 0xb9722e, 0xeec07c, 4), cooked(kit.lathe(0, y, 0, [[.001, .0065], [R * .86, .0065]], kit.seg(40)).translate(0, 0, 0), 0xa82a10, 0xd8542a, 5));
        for (let i = 0; i < 16; i++) { const a = i * 2.4, l = Math.sqrt((i + .5) / 16) * R * .74; b.add(food(kit), cooked(rough(kit.sphere(0, 0, 0, .014 + r() * .007, 12).scale(1, .22, 1), .12, 150).translate(Math.cos(a) * l, y + .0075, Math.sin(a) * l), 0xf6e6bf, 0xfffaec, i)); if (i % 3 === 0) b.add(food(kit), leaf(kit, .03, Math.cos(a + .5) * l * .8, y + .012, Math.sin(a + .5) * l * .8, r() * 6, HERB, .3)); if (veg && i % 2) b.add(food(kit), cooked(kit.ring(Math.cos(a + 1) * l, y + .012, Math.sin(a + 1) * l, .009, .0028, 12), 0x201a22, 0x3f7a2c, i)); }
        for (let i = 0; i < 4; i++) b.add(food(kit), tinted(kit.box(-.0009, .0009, y + .0065, y + .0145, -R, R).rotateY(i * PI / 4), 0x6d3413, 0x6d3413, () => 0)); },
    burger: (kit, b, y, name) => { const r = random(3), x = -.028, bun = [0xa9591c, 0xe0963f]; b.add(food(kit), cooked(kit.lathe(x, y, 0, [[.001, 0], [.042, 0], [.046, .007], [.043, .015], [.001, .015]], kit.seg(28)), ...bun, 1), cooked(rough(kit.lathe(0, 0, 0, [[.001, 0], [.046, 0], [.049, .007], [.045, .014], [.001, .014]], kit.seg(28)), .02, 200).translate(x, y + .018, 0), 0x3a1a0d, 0x6c3518, 6));
        b.add(food(kit), cooked(kit.sheet(kit.seg(48), 3, (u, v) => { const a = u * TAU, l = lerp(.03, .056, v); return [x + Math.cos(a) * l, y + .0345 + .005 * Math.sin(a * 11) * v - .004 * v, Math.sin(a) * l]; }, [1, 1], true), 0x5f9a35, 0xa6d066, 2), tinted(kit.box(-.041, .041, 0, .003, -.041, .041).rotateY(.5).translate(x, y + .0325, 0), 0xf3a321, 0xf7bb45, (i) => i % 2), cooked(kit.cylinder(x, y + .037, y + .043, 0, .041, .041, 24), 0xc02a16, 0xe25a38, 3));
        if (/bacon/i.test(name)) for (const z of [-.016, .016]) b.add(food(kit), cooked(kit.sheet(12, 1, (u, v) => [x + lerp(-.06, .06, u), y + .046 + .003 * Math.sin(u * 16), z + (v - .5) * .02]), 0x7c1f12, 0xd98a5e, 4));
        b.add(glaze(kit), cooked(kit.lathe(x, y + .046, 0, [[.001, 0], [.044, .0], [.049, .008], [.044, .022], [.027, .034], [.001, .038]], kit.seg(28), 18), 0xa8541a, 0xd98a34, 7)); for (let i = 0; i < 26; i++) { const a = i * 2.4, l = Math.sqrt(i / 26) * .035; b.add(food(kit), tinted(kit.sphere(0, 0, 0, .002, 5).scale(1, .6, 1.6).rotateY(a).translate(x + Math.cos(a) * l, y + .085 - l * l * 13, Math.sin(a) * l), 0xfbeecb, 0xfbeecb, () => 0)); }
        b.add(food(kit), ...fries(kit, .058, .0, 20, 8)); },
    sushi: (kit, b, y, name) => { const roe = [0xe0521a, 0xff9a4a]; if (/temaki/i.test(name)) { for (let i = 0; i < 3; i++) { const x = (i - 1) * .055; b.add(food(kit), tinted(new THREE.ConeGeometry(.026, .085, 18, 1, true).rotateX(-PI / 2 + .35).translate(x, y + .026, .012), 0x10180f, 0x22301d, () => .4), cooked(rough(kit.sphere(0, 0, 0, .022, 12).scale(1, .8, .7), .06, 200).translate(x, y + .04, -.026), 0xf2eee4, 0xffffff, i), cooked(kit.box(-.006, .006, 0, .012, -.03, .01).rotateX(.4).translate(x, y + .046, -.02), 0xf07a4a, 0xffb48c, i), leaf(kit, .03, x + .008, y + .045, -.03, PI)); } }
        else { const nigiri = !/maki/i.test(name); for (let i = 0; i < (nigiri ? 6 : 12); i++) b.add(food(kit), ...maki(kit, -.066 + (i % 6) * .0265 * 1, y, (nigiri ? .038 : .014 + (i / 6 | 0) * .036), i % 2 ? [0xf07a4a, 0xffb48c] : [0x6fa53a, 0xb7d877]));
            if (nigiri) for (let i = 0; i < 4; i++) { const x = -.056 + i * .037, z = -.022, m = i % 2 ? [0xd9442a, 0xf0806a] : [0xf0814c, 0xffc3a0]; b.add(food(kit), cooked(rough(kit.soft(-.013, .013, 0, .018, -.028, .028, .009), .025, 260).translate(x, y, z), 0xeeeae0, 0xffffff, i)); b.add(glaze(kit), tinted(kit.sheet(6, 14, (u, v) => [x - (u - .5) * .031, y + .0205 + .0035 * Math.cos((u - .5) * 3) - .017 * Math.abs(v - .5) ** 3 * 5, z + lerp(-.037, .037, v)]), ...m, (k) => (Math.sin((k / 7 | 0) * 1.7 + (k % 7) * .6) > .45 ? 1 : .1))); } }
        b.add(food(kit), cooked(rough(kit.sphere(.082, y + .007, -.04, .011, 10), .03, 200), 0x7fae3c, 0xa8cf62, 1), cooked(rough(kit.sphere(0, 0, 0, .013, 10).scale(1, .5, 1), .1, 260).translate(.086, y + .006, -.012), 0xf3a08a, 0xffd3c2, 2), leaf(kit, .035, .075, y, .02, .3)); },
    salad: (kit, b, y) => { const r = random(4); for (let i = 0; i < 34; i++) { const a = i * 2.4, l = Math.sqrt(i / 34) * .062; b.add(food(kit), leaf(kit, .03 + r() * .022, Math.cos(a) * l, y + .004 + .03 * (1 - l / .062) + r() * .006, Math.sin(a) * l, r() * TAU, i % 5 ? [0x4b7d2b, 0xa9cf66] : [0x5a1f3a, 0x9a4a5c], .9)); }
        for (let i = 0; i < 6; i++) { const a = i * 1.05 + .3; b.add(glaze(kit), tomato(kit, .0105, Math.cos(a) * .045, y + .015, Math.sin(a) * .045)); } for (let i = 0; i < 8; i++) { const a = i * .8, l = .026 + (i % 2) * .02; b.add(food(kit), cooked(onto(kit.sheet(6, 6, (u, v) => { const t = (u - .5) * 1.9; return [Math.sin(t) * .021, .007 + .004 * Math.cos(v * 3), (v - .5) * .017 + Math.cos(t) * .013]; }), Math.cos(a) * l, y + .03, Math.sin(a) * l, a), ...(i % 2 ? [0xf07a4a, 0xffb48c] : [0x8fb84a, 0xe6e690]), i)); } },
    sandwich: (kit, b, y, name) => { const r = random(7), fill = /tuna/i.test(name) ? [0xc99a80, 0xeccdb8] : /curry|chick/i.test(name) ? [0xd99a2a, 0xf2cd6e] : /mozz/i.test(name) ? [0xf4eee0, 0xffffff] : [0xc26a4e, 0xe9a88e], tri = (h0, h1, k = 1, tone) => { const s = new THREE.Shape([[-.05, -.026], [.05, -.026], [0, .038]].map(([a, c]) => new THREE.Vector2(a * k, c * k))), g = new THREE.ExtrudeGeometry(s, { depth: h1 - h0, bevelEnabled: true, bevelSize: .002, bevelThickness: .0015, bevelSegments: 2 }); return cooked(g.translate(0, 0, h0), ...tone, 2); };
        for (const [x, z, turn] of [[-.04, -.028, .3], [-.03, .038, 3.3]]) for (const [h0, h1, k, tone] of [[0, .011, 1, [0xd9a25a, 0xf3d9a6]], [.013, .017, 1.05, [0x5f9a35, 0xa6d066]], [.018, .029, .98, fill], [.03, .034, 1.02, [0xc02a16, 0xe25a38]], [.036, .047, 1, [0xb9742e, 0xe2ad66]]]) b.add(food(kit), tri(h0, h1, k, tone).rotateX(-PI / 2).rotateY(turn).translate(x, y + .002, z));
        b.add(food(kit), ...fries(kit, .062, .0, 18, 5)); for (const [x, z] of [[-.04, -.028], [-.03, .038]]) b.add(kit.mat.brass, kit.cylinder(x, y + .04, y + .078, z, .0011, .0011, 5), kit.sphere(x, y + .08, z, .0042, 8)); },
    soup: (kit, b, y) => { b.add(kit.mat.white, kit.lathe(0, y, 0, [[.03, 0], [.034, .006], [.06, .022], [.074, .05], [.071, .05], [.056, .024], [.001, .012]], kit.seg(32), 26)); b.add(glaze(kit), cooked(kit.lathe(0, y, 0, [[.001, .04], [.0685, .04]], 28), 0xc0531a, 0xe07c2e, 3)); b.add(food(kit), tinted(kit.tube(Array.from({ length: 22 }, (_, i) => [Math.cos(i * .62) * i * .0019, y + .0405, Math.sin(i * .62) * i * .0019]), .0021, 60, 5), 0xfff3dc, 0xfff3dc, () => 0), leaf(kit, .024, .004, y + .042, 0, .8), leaf(kit, .02, -.006, y + .042, 0, 3.4)); },
    dessert: (kit, b, y) => { b.add(food(kit), cooked(kit.soft(-.036, .036, 0, .016, -.024, .024, .003).translate(-.01, y, 0), 0x3a1a0d, 0x5c2c16, 2), cooked(kit.soft(-.036, .036, .016, .026, -.024, .024, .003).translate(-.01, y, 0), 0xf0dcb8, 0xfff2d8, 3), cooked(kit.soft(-.036, .036, .026, .04, -.024, .024, .003).translate(-.01, y, 0), 0x3a1a0d, 0x5c2c16, 4)); b.add(glaze(kit), tinted(kit.soft(-.037, .037, .04, .045, -.025, .025, .002).translate(-.01, y, 0), 0x1c0a05, 0x1c0a05, () => 0), ...[[-.02, .0], [-.004, .007], [-.006, -.009]].map(([x, z], i) => cooked(rough(kit.sphere(0, 0, 0, .0085, 10), .06, 500).translate(x, y + .052, z), 0xa8102c, 0xe03a52, i))); b.add(food(kit), leaf(kit, .02, -.014, y + .056, 0, 1), leaf(kit, .02, -.012, y + .056, 0, 3.6), cooked(rough(kit.sphere(0, 0, 0, .019, 14), .02, 240).translate(.052, y + .014, .012), 0xf3e2bd, 0xfffaf0, 5)); },
};
const WORDS = [['pizza', /pizza|funghi|calzone|focaccia/i], ['burger', /burger/i], ['sandwich', /sandwich|toast|panini|wrap|croque/i], ['pasta', /pasta|spaghet|penne|lasagn|gnocchi|noodle|tagliat|risotto/i], ['sushi', /maki|sushi|temaki|nigiri|sashimi|lunch salmon/i], ['salad', /salad|avocado|caprese|bowl|poke/i], ['soup', /soup|curry|dal|stew|masala|broth/i], ['dessert', /cake|tart|dessert|ice cream|tiramisu|brownie|mousse|pudding|chocolate|cheesecake/i]];
const PORTION = { fish: 1.25, pasta: 1.4, salad: 1.45, sushi: 1.2, sandwich: 1.2, burger: 1.18, dessert: 1.5 };
/** A plate with what ``name`` sounds like. */
export function dish(kit, name = '') {
    const kind = WORDS.find(([, word]) => word.test(name))?.[0] || 'fish', b = plate(kit, .16), course = kit.batch(); DISHES[kind](kit, course, 0, name); return b.put(course, kit.at(0, .0045, 0, 0, PORTION[kind] || 1));
}

// ---------------------------------------------------------------- drinks
const GLASSES = { // profile of the glass, then the drink inside: [radius, height] from the bottom to the surface
    martini: [[...FOOT.slice(0, 4), [.0033, .09], [.0045, .1], [.054, .152]], [[.001, .103], [.0465, .146]], 0],
    coupe: [[...FOOT.slice(0, 4), [.0033, .085], [.006, .094], [.036, .106], [.047, .128], [.0465, .143]], [[.001, .0965], [.034, .1085], [.0445, .127], [.0445, .132]], 0],
    high: [[[.001, .001], [.029, .001], [.031, .006], [.0335, .148]], [[.001, .008], [.0288, .008], [.0318, .128]], 1],
    rocks: [[[.001, .001], [.037, .001], [.039, .008], [.0415, .088]], [[.001, .011], [.0365, .011], [.0385, .054]], 1],
    hurricane: [[...FOOT.slice(0, 3), [.006, .02], [.012, .035], [.032, .062], [.036, .09], [.029, .13], [.035, .178]], [[.001, .037], [.0295, .063], [.0338, .09], [.0275, .128], [.0305, .152]], 1],
    wine: [[...FOOT, ...BOWL.slice(1)], [[.001, .0985], [.016, .105], [.0345, .1265], [.0405, .146], [.0405, .152]], 1],
};
const DRINKS = [ // name, glass, colour from the bottom to the top, garnish
    [/cosmo/i, 'martini', 0xc41f45, 0xf0647c, 'peel'], [/martini|gimlet|daiquiri/i, 'martini', 0xdfe6cf, 0xf2f4e2, 'olive'], [/margarita/i, 'coupe', 0xb9cc62, 0xe4ecb0, 'lime salt'], [/whisk[e]?y sour|sour/i, 'coupe', 0xe0a02c, 0xfff0d0, 'cherry'], [/negroni/i, 'rocks', 0xa8180e, 0xe0401c, 'orange'], [/old fashion/i, 'rocks', 0x9c4308, 0xdf8a26, 'orange cherry'],
    [/mai tai/i, 'rocks', 0xb8420e, 0xf2b04a, 'lime mint'], [/mule/i, 'mug', 0xd9c58e, 0xf2e4ba, 'lime mint'], [/mojito/i, 'high', 0x9dbb6a, 0xe6efd2, 'mint lime'], [/colada/i, 'hurricane', 0xf3e2b0, 0xfffaee, 'pine cherry'], [/spritz|aperol/i, 'wine', 0xe0480c, 0xff9a32, 'orange'],
    [/espresso|coffee|cappuc|latte|americano/i, 'cup', 0x2a1206, 0xb5733a], [/tea$|green tea|chai/i, 'cup', 0x7a6a1c, 0xc2b050], [/ice.?tea/i, 'high', 0x8a3c0c, 0xd98a30, 'lemon'], [/milkshake|shake|lassi/i, 'hurricane', 0xf0d68c, 0xfff4d0, 'cherry'], [/cola|coke|pepsi/i, 'high', 0x200a05, 0x4a1c0c, 'lemon'], [/fanta|orange|maid|juice/i, 'high', 0xe67a08, 0xffb42a, 'orange'], [/water|soda|schweppes|tonic|sprite/i, 'high', 0xcfdde0, 0xeef6f6, 'lime'],
    [/red wine|merlot|cabernet|shiraz/i, 'wine', 0x3a0410, 0x6e0c22], [/wine|chardon|sauvignon|prosecco|champagne/i, 'wine', 0xd9b64a, 0xf2dc8a], [/beer|lager|ale|pils/i, 'high', 0xc47a10, 0xf0b63a],
];
/** Is it drunk? What is served ``atBar`` is, unless it sounds like food. */
export const isDrink = (name, atBar) => !WORDS.some(([, word]) => word.test(name)) && (atBar || DRINKS.some(([word]) => word.test(name)));
/** A glass of what ``name`` sounds like. */
export function drink(kit, name = '') {
    const [, kind, low, high, extras = ''] = DRINKS.find(([word]) => word.test(name)) || [0, 'coupe', 0xb03a6a, 0xf0a06a, 'lime'], b = kit.batch(), { white, crystal } = kit.mat, wet = kit.material('drink', { roughness: .06, vertexColors: true, emissive: 0xffffff, emissiveIntensity: .22, backlit: true }), bits = food(kit);
    const wheel = (colour, x, y, z, r = .019) => b.add(bits, ...[tinted(new THREE.CylinderGeometry(r, r, .0035, 22), colour[0], colour[0], () => 0), tinted(new THREE.CylinderGeometry(r * .88, r * .88, .0039, 18), colour[1], colour[2], (i) => i % 3 / 2)].map((g) => g.rotateX(PI / 2).rotateY(.5).translate(x, y, z)));
    if (kind === 'cup') { b.add(white, kit.lathe(0, 0, 0, [[.001, .003], [.05, .006], [.068, .013], [.068, .0145], [.03, .005]], kit.seg(32)), kit.lathe(0, .006, 0, [[.02, 0], [.024, .004], [.034, .022], [.0385, .05], [.0365, .05], [.03, .02], [.001, .008]], kit.seg(28), 22), kit.tube([[.034, .046, 0], [.054, .046, 0], [.056, .03, 0], [.032, .022, 0]], .0034, 16, 7)).add(kit.mat.brass, kit.ring(0, .0145, 0, .067, .0008, 32)).add(wet, tinted(kit.lathe(0, 0, 0, [[.001, .048], [.022, .048], [.0362, .0482]], 26), low, high, (i) => (i % 3) / 2)); return b; }
    if (kind === 'mug') { const copper = kit.material('copper', { color: 0xc9733f, roughness: .2, metalness: 1 }); b.add(copper, kit.lathe(0, 0, 0, [[.001, .001], [.036, .001], [.04, .006], [.041, .09], [.039, .09], [.038, .01]], kit.seg(28)), kit.tube([[.04, .078, 0], [.066, .072, 0], [.066, .03, 0], [.04, .022, 0]], .0042, 18, 7)); b.add(wet, tinted(kit.lathe(0, 0, 0, [[.001, .08], [.0388, .08]], 24), low, high, () => .7)); }
    const [shell, inside, ice] = GLASSES[kind] || [null, [[.03, .07], [.034, .08]], 1], top = inside.at(-1);
    if (shell) { const y0 = inside[0][1], liquid = kit.lathe(0, 0, 0, [...inside, [.001, top[1]]], kit.seg(26)), p = liquid.attributes.position; b.add(crystal, kit.lathe(0, 0, 0, shell, kit.seg(28))).add(wet, tinted(liquid, low, high, (i) => Math.max(0, (p.getY(i) - y0) / (top[1] - y0)) ** 1.3)); }
    const cubes = kit.material('ice', { color: 0xf4fbff, roughness: .08, transparent: true, opacity: .55 }), R = top[0]; if (ice) for (const [x, z, turn] of [[-.34, .1, .3], [.38, .32, 1.1], [.1, -.42, .7]]) b.add(cubes, kit.soft(-.0125, .0125, -.0125, .0125, -.0125, .0125, .003).rotateX(turn).rotateY(turn * 2).translate(x * R, top[1] - .001, z * R));
    const rim = shell ? shell.at(-1) : [.04, .09];
    if (/salt/.test(extras)) b.add(bits, cooked(rough(kit.ring(0, rim[1], 0, rim[0], .0016, 40), .004, 900), 0xffffff, 0xe8e8e8, 1));
    if (/lime/.test(extras)) wheel([0x4c8a1e, 0xdff0b0, 0xa4cf58], rim[0] * .95, rim[1] + .006, .004); if (/lemon/.test(extras)) wheel([0xe8b820, 0xfff3b8, 0xf0d24e], rim[0] * .95, rim[1] + .006, .004); if (/orange/.test(extras)) wheel([0xe07a10, 0xffd58a, 0xf59a22], rim[0] * .8, rim[1] + .004, .004, .023);
    if (/mint/.test(extras)) for (let i = 0; i < 7; i++) b.add(bits, leaf(kit, .026, -.012, top[1] + .008 + (i > 3 ? .008 : 0), 0, i * .9, [0x2f7a2c, 0x7fc25a], 1.2)); if (/cherry/.test(extras)) b.add(glaze(kit), tinted(kit.sphere(-.012, top[1] + .008, .012, .0085, 12), 0x7a0614, 0xc01a2a, (i) => (i % 5) / 5)).add(bits, tinted(kit.tube([[-.012, top[1] + .015, .012], [-.02, top[1] + .032, .008], [-.034, top[1] + .042, .004]], .0008, 8, 4), 0x4a5a1c, 0x4a5a1c, () => 0));
    if (/olive/.test(extras)) b.add(kit.mat.brass, kit.cylinder(0, -.05, .05, 0, .0009, .0009, 5).rotateZ(1.05).translate(.004, top[1] + .012, 0)).add(bits, ...[-.012, .008].map((x) => cooked(kit.sphere(x, top[1] + .014 - x * .57, 0, .0085, 10), 0x5c6e1e, 0x93a83c, 2)));
    if (/peel/.test(extras)) b.add(bits, tinted(kit.tube(Array.from({ length: 16 }, (_, i) => [rim[0] * .92 + Math.cos(i * .8) * .007, rim[1] + .008 - i * .0022, Math.sin(i * .8) * .007]), .0018, 50, 5), 0xf08a1c, 0xf7b24a, (i) => i % 2)); if (/pine/.test(extras)) b.add(bits, cooked(new THREE.CylinderGeometry(.034, .034, .006, 5, 1, false, 0, 1.1).rotateX(PI / 2).translate(rim[0] * .4, rim[1] - .006, .006), 0xe0a81c, 0xffe27a, 3), ...[0, 1, 2].map((i) => leaf(kit, .06, rim[0] * .7, rim[1], 0, 1 + i * .5, HERB, 2.6)));
    if (kind === 'high' || kind === 'hurricane') b.add(kit.mat.brass, kit.tube([[-.008, top[1] - .08, 0], [-.02, rim[1] + .05, -.008]], .0022, 4, 7));
    return b;
}

/** Steam over something hot, ``high`` metres; it always faces the visitor. */
export function steam(kit, high = .2) {
    const mesh = new THREE.Mesh(new THREE.PlaneGeometry(high * .8, high).translate(0, high / 2, 0), new THREE.ShaderMaterial({ transparent: true, depthWrite: false, uniforms: { time: kit.mirror.time, strength: { value: 1 } },
        vertexShader: 'varying vec2 at; void main(){ at = uv; vec3 o = modelMatrix[3].xyz, d = cameraPosition - o, side = normalize(vec3(d.z, 0., -d.x)); gl_Position = projectionMatrix * viewMatrix * vec4(o + side * position.x + vec3(0., position.y, 0.), 1.); }',
        fragmentShader: `varying vec2 at; uniform float time, strength; float n(vec2 p){ vec2 i = floor(p), f = fract(p); f = f * f * (3. - 2. * f); vec4 h = fract(sin(vec4(0., 1., 57., 58.) + dot(i, vec2(1., 57.))) * 43758.5453); return mix(mix(h.x, h.y, f.x), mix(h.z, h.w, f.x), f.y); }
            void main(){ vec2 p = at; p.x += (n(vec2(1.7, p.y * 3. - time * .5)) - .5) * .45 * p.y; float wisp = n(vec2(p.x * 7., p.y * 3.2 - time * .8)) * .6 + n(vec2(p.x * 15. + 4., p.y * 6. - time * 1.3)) * .4;
                gl_FragColor = vec4(1., .97, .93, strength * .5 * smoothstep(.42, .8, wisp) * smoothstep(.5, .12, abs(p.x - .5)) * smoothstep(0., .14, at.y) * smoothstep(1., .3, at.y)); }` }));
    mesh.renderOrder = 3; return mesh;
}

/** Things that are carried about cannot have the baked light of one place: they get that of an evening lamp above. */
export const lamplit = (group) => { group.traverse(({ geometry }) => { const n = geometry?.attributes.position.count; if (n) geometry.setAttribute('bake', new THREE.BufferAttribute(new Float32Array(n * 4).map((_, i) => [.24, .22, .195, 1][i % 4]), 4)).setAttribute('bakeDir', new THREE.BufferAttribute(new Float32Array(n * 3).map((_, i) => i % 3 === 1 ? 1 : 0), 3)); }); return group; };

/**
 * What the visitor picks from the menu appears in a column of light and turns slowly in front of them. ``serve(name, at, drunk)``: at = the point
 * on the table or the counter; without a name it goes. ``update(t, dt)`` every frame.
 */
export function createService(kit, scene) {
    const group = new THREE.Group(), turning = new THREE.Group(), GOLD = '1., .66, .32', wisp = steam(kit, .24), light = (geometry, fragment) => new THREE.Mesh(geometry, new THREE.ShaderMaterial({ transparent: true, depthWrite: false, side: THREE.DoubleSide, blending: THREE.AdditiveBlending, uniforms: { time: kit.mirror.time, k: { value: 0 } }, vertexShader: 'varying vec2 at; void main(){ at = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.); }', fragmentShader: `varying vec2 at; uniform float time, k; void main(){ ${fragment} }` }));
    const beam = light(new THREE.CylinderGeometry(1, 1, 1, 48, 1, true).translate(0, .5, 0), `float lines = .5 + .5 * sin(at.y * 90. - time * 9.), edge = smoothstep(k * 1.25 - .3, k * 1.25, at.y) * (1. - smoothstep(k * 1.25, k * 1.25 + .02, at.y)), fade = 1. - at.y; gl_FragColor = vec4(${GOLD}, (edge * .9 + lines * fade * .16) * sin(3.1416 * clamp(k, 0., 1.)) + fade * fade * fade * .035 * smoothstep(.6, 1., k));`);
    const ring = light(new THREE.CircleGeometry(1, 64).rotateX(-PI / 2), `float r = length(at - .5) * 2., a = atan(at.y - .5, at.x - .5), line = smoothstep(.035, .0, abs(r - .84)), marks = smoothstep(.03, .0, abs(r - .95)) * step(.4, fract(a * 9.55 + time * .35)); gl_FragColor = vec4(${GOLD}, (line + marks * .8 + smoothstep(.84, .2, r) * .12) * smoothstep(0., .4, k));`);
    ring.position.y = .003; group.add(turning, beam, ring, wisp); group.visible = false; scene.add(group); let k = 1, wanted, leaving = 0, shown;
    const clear = () => { turning.traverse((o) => o.geometry?.dispose()); turning.clear(); };
    const set = () => { clear(); if (!(shown = wanted)) { group.visible = false; return; } const { name, at, drunk } = wanted, r = drunk ? .1 : .19; turning.add(lamplit((drunk ? drink : dish)(kit, name).build({ cast: false }))); group.position.copy(at); beam.scale.set(r, drunk ? .34 : .4, r); ring.scale.setScalar(r * 1.12); wisp.visible = !/ice|cola|water|sushi|maki|temaki|salmon|avocado|cake|salad/i.test(name) && (!drunk || /espresso|coffee|green tea|cappuc|latte/i.test(name)); wisp.position.y = drunk ? .06 : .05; group.visible = true; k = 0; };
    return {
        serve(name, at, drunk) { wanted = name ? { name, at, drunk } : null; if (!shown) set(); else leaving = 1; },
        update(t, dt) {
            if (!group.visible) return; if (leaving) { leaving = Math.max(0, leaving - dt * 4.5); if (!leaving) set(); } else k = Math.min(1, k + dt * .8);
            const grown = 1 - (1 - Math.min(1, k * 1.7)) ** 3, size = leaving ? leaving : .35 + .65 * grown; turning.scale.setScalar(size); turning.position.y = .002 + .075 * (1 - grown); turning.rotation.y = t * .28 + (1 - grown) * 5; beam.material.uniforms.k.value = ring.material.uniforms.k.value = leaving ? leaving * .5 : k; wisp.material.uniforms.strength.value = leaving ? 0 : smooth(k);
        },
        get name() { return wanted?.name || ''; }, dispose: clear,
    };
}
const smooth = (k) => { k = Math.min(1, Math.max(0, (k - .6) / .4)); return k * k * (3 - 2 * k); };
