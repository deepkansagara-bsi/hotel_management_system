// Restaurant and bar, to the right of the lobby (x 12…28, z −16…0): a ribbed vault that ends in a great arch over the sea.
import { THREE, random } from './kit.js';
import * as D from './decor.js';

const PI = Math.PI, V = (x, y, z) => new THREE.Vector3(x, y, z), lerp = THREE.MathUtils.lerp;
const X0 = 12, X1 = 28, NORTH = -11.2, SOUTH = -3.8, MID = -7.5, SPRING = 3.05, RISE = 1.45, FLAT = 3.75, BAYS = 4, BAY = (X1 - X0) / BAYS; // the vault stands on two arcades

/** ``taken``: [table, seat] of a guest who is at dinner: no folded napkin on that plate. */
export function buildRestaurant(kit, { taken = [] } = {}) {
    const { mat, at } = kit, group = new THREE.Group(), b = kit.batch(), fine = kit.batch(), glow = kit.pools(), lights = [], blocks = [], sconces = [], r = random(23), hang = [], cords = [];
    const lamp = (x, y, z, power, range = 6, color) => lights.push({ at: [x, y, z], power, range, color }), right = (z) => at(X1, 0, z, -PI / 2), left = (z) => at(X0, 0, z, PI / 2), back = (x) => at(x, 0, -16), front = (x) => at(x, 0, 0, PI), bays = Array.from({ length: BAYS }, (_, i) => X0 + BAY * (i + .5)), silk = kit.silk(...D.palette.champagne), night = kit.silk(0x1c2a68, 0x31459a);

    // ---------------------------------------------------------------- floor, vault, aisles
    b.add(mat.hall, kit.sheet(40, 40, (u, v) => [lerp(X0, X1, u), 0, lerp(0, -16, v)], [16, 16])).add(mat.blue, ...[NORTH + .45, SOUTH - .45].map((z) => kit.box(X0, X1, 0, .004, z - .14, z + .14))).add(mat.brass, ...[NORTH + .62, SOUTH - .62].map((z) => kit.box(X0, X1, 0, .006, z - .012, z + .012)));
    const half = (SOUTH - NORTH) / 2 - .24, curve = (t, grow = 0) => { const a = PI * t; return [MID + Math.cos(a) * (half - grow), SPRING + .62 + Math.sin(a) * (RISE - grow)]; };
    b.add(mat.ivory, kit.sheet(28, 30, (u, v) => { const [z, y] = curve(u); return [lerp(X0, X1, v), y, z]; }, [11, 16]));
    // Painted coffers between the ribs
    const cells = kit.small ? 12 : 16; for (let i = 0; i < cells; i++) { const x0 = lerp(X0, X1, (i + .14) / cells), x1 = lerp(X0, X1, (i + .86) / cells); for (let j = 1; j < 9; j++) { const t0 = (j + .1) / 10, t1 = (j + .9) / 10; b.add((i + j) % 2 ? mat.navy : mat.carved, kit.sheet(2, 1, (u, v) => { const [z, y] = curve(lerp(t0, t1, u), .012); return [lerp(x0, x1, v), y, z]; }, [1, .72])); } }
    for (let i = 0; i <= cells; i++) b.add(mat.gilt, kit.sheet(28, 3, (u, v) => { const [dx, d] = [[-.07, 0], [-.05, .06], [.05, .06], [.07, 0]][Math.round(v * 3)], [z, y] = curve(u, d); return [Math.min(X1 - .01, Math.max(X0 + .01, lerp(X0, X1, i / cells))) + dx, y, z]; }, [11, .25]));
    for (const s of [-1, 1]) b.add(mat.cove, kit.box(X0, X1, SPRING + .66, SPRING + .69, MID + s * (half - .06) - .03, MID + s * (half - .06) + .03));
    for (const [z0, z1, size] of [[-16, NORTH - .24, 1.5], [SOUTH + .24, 0, 1.75]]) b.put(D.coffers(kit, { x0: X0, x1: X1, z0, z1, y: FLAT, size, deep: .2, panel: mat.gilt }).batch, at(0, 0, 0));
    group.add(D.column(kit, { height: 2.6, radius: .24, flutes: 16 }).scatter([NORTH, SOUTH].flatMap((z) => Array.from({ length: BAYS + 1 }, (_, i) => at(X0 + (i === 0 ? .26 : i === BAYS ? BAY * i - .26 : BAY * i), 0, z))), { reflect: true }));
    for (const z of [NORTH, SOUTH]) {
        // Low arches: the curve is squashed so that the aisles stay intimate
        const low = D.arch(kit, { width: BAY, open: BAY / 2 - .34, spring: 0, top: 1.15 * 1.66, z0: -.24, z1: .24, cusps: 7, soffit: mat.stucco }); b.put(low, ...bays.map((x) => new THREE.Matrix4().makeTranslation(x, 2.6, 0).multiply(new THREE.Matrix4().makeScale(1, .6, 1)).premultiply(new THREE.Matrix4().makeTranslation(0, 0, z))));
        const s = z === NORTH ? 1 : -1, m = at((X0 + X1) / 2, 0, z + s * .24, s > 0 ? 0 : PI); b.add(mat.gilt, D.rail(kit, -8, 8, SPRING + .62, 0, D.DADO).applyMatrix4(m)); for (const x of bays) { lamp(x, 2.9, z, 1, 4.6); hang.push(at(x, 3.35, z, x, .8)); cords.push(at(x, 3.35, z, 0, [1.4, .3, 1.4])); }
        for (let i = 0; i <= BAYS; i++) glow.dark(X0 + BAY * i, .012, z, 1.3, 1.3, .4);
    }
    for (let x = X0 + 1; x < X1; x += 2) for (const s of [-1, 1]) lamp(x, SPRING + .85, MID + s * (half - .3), .7, 4);

    // ---------------------------------------------------------------- walls
    const bay = (options) => D.wallBay(kit, { height: FLAT, wall: silk, width: 4, open: 1.3, spring: 1.95, foot: .95, ...options }), tile = kit.tiles(0x1c3f94, 0xe0a93c);
    b.put(bay({ fill: 'window', spring: 1.9 }), ...bays.map(front)); for (const [z, w] of [[-1.9, 3.8], [-13.6, 4.8]]) b.put(bay({ width: w, seed: 31 - w }), left(z)).put(bay({ width: w, open: 1.35, foot: 0, spring: 1.8, fill: 'none' }), right(z));
    for (const m of [left(MID), right(MID)]) b.add(mat.ivory, kit.sheet(28, 2, (u, v) => { const [z, y] = curve(u), top = 2.1 + SPRING - .9; return [(z - MID), lerp(y, Math.min(y, top + 1.2), v), .002]; }).applyMatrix4(m));
    // Great arch over the sea, and the archway back to the lobby seen from this side
    b.put(D.arch(kit, { width: 7.4, open: 2.75, spring: 1.75, top: 5.2, z0: -.3, z1: 0, wall: mat.ivory, cusps: 7, trims: 1, foot: 0 }), right(MID)).add(mat.ivory, ...[-1, 1].map((s) => kit.box(s * 3.225 - .475, s * 3.225 + .475, 0, 1.75, -.3, 0).applyMatrix4(right(MID)))).put(D.arch(kit, { width: 7.4, open: 2.05, spring: 2.35, top: 5.2, z0: -.02, z1: .05, wall: mat.ivory, trims: 1, foot: 0 }), left(MID)).add(mat.ivory, ...[-1, 1].map((s) => kit.box(s * 2.875 - .825, s * 2.875 + .825, 0, 2.35, -.02, .05).applyMatrix4(left(MID))));
    // Tile frieze round the side rooms
    for (const [m, x0, x1] of [[back(20), -8, 8], [front(20), -8, 8], [left(-13.6), -2.4, 2.4], [right(-13.6), -2.4, 2.4], [left(-1.9), -1.9, 1.9], [right(-1.9), -1.9, 1.9]]) b.add(tile, kit.sheet(Math.ceil((x1 - x0) * 2), 1, (u, v) => [lerp(x0, x1, u), lerp(3.36, 3.6, v), .008], [x1 - x0, .24]).applyMatrix4(m)).add(mat.gilt, D.rail(kit, x0, x1, 3.33, .004, D.DADO.map(([u, o]) => [u * .6, o * .6])).applyMatrix4(m), D.rail(kit, x0, x1, 3.6, .004, D.DADO.map(([u, o]) => [u * .6, o * .6])).applyMatrix4(m)).add(mat.cove, D.rail(kit, x0, x1, 3.68, .02, [[0, 0], [.012, .04]]).applyMatrix4(m));
    for (let x = X0 + 1.2; x < X1; x += 2.3) { lamp(x, 3.5, -.35, .5, 3); lamp(x, 3.5, -15.6, .5, 3); }
    const wallLamp = (m, face) => { const k = m.clone().multiply(at(0, 2.2, .03)), p = V(0, .1, .3).applyMatrix4(k); sconces.push(k); lamp(p.x, p.y, p.z, .7, 3.4); glow.light(p.x - (face === 'x' ? .28 : face === '-x' ? -.28 : 0), p.y, p.z - (face === 'z' ? .28 : face === '-z' ? -.28 : 0), 1.5, 2.2, .3, undefined, face); };
    for (let i = 1; i < BAYS; i++) wallLamp(front(X0 + BAY * i), '-z');

    // ---------------------------------------------------------------- round tables down the vault
    const tables = [], chairs = [], plates = [], glasses = [], lights2 = [], flowers = [], napkins = [], forks = [];
    for (const z of [-9.35, -5.65]) for (const x of [14.6, 17.9, 21.2, 24.5]) tables.push([x, z, 4]);
    const set = (x, z, seats, offset = PI / 4, chairsToo = true, busy = -1) => {
        glow.dark(x, .012, z, 2.1, 2.1, .62).light(x, .77, z, 1.3, 1.3, .2); blocks.push([x - .55, x + .55, .1, .74, z - .55, z + .55]); flowers.push(at(x, .755, z, x)); lamp(x, 1.6, z, .5, 3.4); lights2.push(at(x + .17, .755, z + .1), at(x - .16, .755, z - .12));
        for (let i = 0; i < seats; i++) { const a = offset + i * PI * 2 / seats, c = Math.cos(a), s = Math.sin(a), turn = -a - PI / 2; if (chairsToo) { chairs.push(at(x + c * .83, 0, z + s * .83, turn)); } plates.push(at(x + c * .33, .755, z + s * .33)); if (i !== busy) napkins.push(at(x + c * .33, .775, z + s * .33, turn)); forks.push(at(x + c * .33, .756, z + s * .33, turn)); glasses.push(at(x + c * .22 - s * .17, .755, z + s * .22 + c * .17), at(x + c * .3 - s * .23, .755, z + s * .3 + c * .23, 0, .82)); }
    };
    tables.forEach(([x, z, n], i) => { set(x, z, n, PI / 4, true, i === taken[0] ? taken[1] : -1); hang.push(at(x, 2.75, z, x, 1.5)); cords.push(at(x, 2.75, z, 0, [1.6, 2.3, 1.6])); lamp(x, 2.2, z, 1.5, 5); });
    // Booths under the garden windows: horseshoe benches
    const booths = bays.map((x) => [x, -1.55]); booths.forEach(([x, z], i) => {
        const fabric = kit.velvet(i % 2 ? D.palette.navy : D.palette.plum), R = 1.18, n = 84, ch = 21, wrap = (u) => lerp(1.12 * PI, -.12 * PI, u), row = (rows) => kit.sheet(n, rows.length - 1, (u, v) => { const a = wrap(u), [k, h, pinch] = rows[Math.round(v * (rows.length - 1))], q = k - (pinch ? .03 * Math.abs(Math.sin(u * ch * PI)) ** .6 - .03 : 0); return [x + Math.cos(a) * q, h, z + Math.sin(a) * q]; }, [4.6, 1]);
        b.add(fabric, row([[R, .0], [R, 1.1], [R - .04, 1.17], [R - .12, 1.19], [R - .17, 1.12, 1], [R - .17, .8, 1], [R - .14, .47, 1]]), row([[R - .12, .46], [R - .3, .49], [R - .54, .485], [R - .6, .45], [R - .61, .36]]), row([[R - .58, .36], [R - .58, .1]])).add(mat.brass, row([[R - .575, .1], [R - .575, .0]]), row([[R - .06, 1.195], [R - .1, 1.205], [R - .14, 1.19]]));
        set(x, z - .1, 4, .12 * PI, false); hang.push(at(x, 2.7, z, x, 1.25)); cords.push(at(x, 2.7, z, 0, [1.6, 1.1, 1.6])); lamp(x, 2.1, z, 1.3, 4.5); blocks.push([x - 1.1, x + 1.1, 0, .5, z - .2, z + 1.1]); chairs.push(at(x - .42, 0, z - 1, .25), at(x + .42, 0, z - 1, -.25));
    });
    const cloth = D.clothTable(kit), every = [...tables, ...booths.map(([x, z]) => [x, z - .1])].map(([x, z]) => at(x, 0, z, x));
    group.add(cloth.scatter(every), D.diningChair(kit, { fabric: kit.velvet(D.palette.coral) }).scatter(chairs));
    const lathe = (profile, n = 14) => kit.lathe(0, 0, 0, profile, kit.seg(n));
    group.add(kit.batch().add(mat.white, lathe([[0, .012], [.09, .012], [.13, .02], [.132, .016], [.09, .004]], 24)).add(mat.brass, kit.ring(0, .019, 0, .128, .0025, 28)).scatter(plates, { cast: false, reflect: false }), kit.batch().add(kit.linen(D.palette.coral), kit.lathe(0, 0, 0, [[.045, 0], [.03, .05], [.012, .07], [.04, .13], [0, .11]], 9)).scatter(napkins, { cast: false, reflect: false }), kit.batch().add(mat.brass, kit.box(-.17, -.162, 0, .003, -.09, .09), kit.box(-.19, -.182, 0, .003, -.08, .08), kit.box(.162, .17, 0, .003, -.09, .09)).scatter(forks, { cast: false, reflect: false }),
        kit.batch().add(mat.crystal, lathe([[.034, 0], [.032, .004], [.004, .01], [.004, .09], [.02, .105], [.036, .14], [.037, .175], [.03, .205]], 9)).scatter(glasses, { cast: false, reflect: false }), D.bouquet(kit, { radius: .13 }).scatter(flowers, { cast: false, reflect: false }), D.candle(kit).scatter(lights2, { cast: false, reflect: false }));

    // ---------------------------------------------------------------- bar: lit arches full of bottles, glowing onyx counter
    const BX = 19.4, W = 8.4, backBar = [-2.8, 0, 2.8], bottles = [[], [], [], []], tints = [[], [], [], []];
    for (const o of backBar) {
        const m = back(BX + o); b.put(D.arch(kit, { width: 2.8, open: 1.2, spring: 2.05, top: 3.75, z0: -.02, z1: .42, wall: mat.rosewood, soffit: mat.gilt, trims: 1, foot: .95 }), m).add(mat.rosewood, ...[-1, 1].map((s) => kit.box(s * 1.3 - .1, s * 1.3 + .1, 0, 2.05, 0, .42).applyMatrix4(m)), kit.box(-1.4, 1.4, 0, .95, 0, .5).applyMatrix4(m)).add(mat.black, kit.soft(-1.4, 1.4, .95, 1, 0, .56, .01).applyMatrix4(m)).add(kit.lookingGlass('bar'), new THREE.PlaneGeometry(2.4, 2.4).translate(0, 2.15, .02).applyMatrix4(m));
        for (const s of [-1, 1]) b.add(mat.brass, kit.cylinder(s * 1.3, 1, 2.1, .46, .035, .035, 12).applyMatrix4(m), kit.sphere(s * 1.3, 2.15, .46, .05, 10).applyMatrix4(m)).add(mat.cove, kit.box(s * 1.19 - .006, s * 1.19 + .006, 1.02, 2.05, .05, .08).applyMatrix4(m)); for (const s of [-.5, .5]) b.add(mat.rosewood, kit.frame(s - .42, s + .42, .12, .85, .5, D.PANEL).applyMatrix4(m));
        for (const y of [1, 1.42, 1.84, 2.26, 2.66]) { const wide = y < 2 ? 1.17 : Math.sqrt(Math.max(0, 1.2 ** 2 - (y + .12 - 2.05) ** 2)) - .05; if (y > 1) b.add(mat.glass, kit.box(-wide, wide, y - .012, y, .06, .36).applyMatrix4(m)).add(mat.cove, kit.box(-wide, wide, y - .018, y - .012, .06, .075).applyMatrix4(m)).add(mat.brass, kit.box(-wide, wide, y - .014, y + .004, .36, .37).applyMatrix4(m)); for (let x = -wide + .1; x < wide - .06; x += .105) { if (y === 1 && Math.abs(x) < .35) continue; const kind = r() * 4 | 0; if (y > 2.5 && kind === 2) continue; bottles[kind].push(at(BX + o + x, y, -16 + .16 + r() * .1, r() * 6)); tints[kind].push(D.SPIRITS[r() * 7 | 0]); } lamp(BX + o, y + .2, -15.45, .5, 2.2, 0xffb866); }
    }
    b.add(mat.gilt, D.rail(kit, -4.3, 4.3, 3.36, .44, D.DADO).applyMatrix4(back(BX))); bottles.forEach((spots, k) => group.add(D.bottle(kit, k).scatter(spots, { cast: false, reflect: false, tint: (i) => tints[k][i], tinted: mat.bottle })));
    b.put(bay({ wall: night, width: 3.2, open: 1, spring: 2, seed: 52 }), back(13.6)).put(bay({ wall: night, width: 4.4, open: 1.3, seed: 66 }), back(25.8));
    const path = [[BX + W / 2, 0, -14.1], ...Array.from({ length: 7 }, (_, i) => { const a = i / 6 * PI / 2; return [BX + W / 2 - .5 + .5 * Math.cos(a), 0, -13.6 + .5 * Math.sin(a)]; }), ...Array.from({ length: 7 }, (_, i) => { const a = PI / 2 + i / 6 * PI / 2; return [BX - W / 2 + .5 + .5 * Math.cos(a), 0, -13.6 + .5 * Math.sin(a)]; }), [BX - W / 2, 0, -14.1]], along = (profile) => kit.sweep(profile, path, [0, 1, 0]), top = new THREE.Shape(path.map(([x, , z]) => new THREE.Vector2(x, -z)));
    b.add(mat.black, along([[-.06, .14], [-.06, 0]]), along([[0, 1.14], [.13, 1.14], [.145, 1.12], [.13, 1.09], [0, 1.08]]), new THREE.ShapeGeometry(top).rotateX(-PI / 2).translate(0, 1.14, 0), kit.box(BX - W / 2 + .05, BX + W / 2 - .05, .8, .84, -14.4, -14)).add(mat.onyx, along([[0, 1.02], [0, .18]])).add(mat.brass, along([[0, 1.08], [.05, 1.07], [.05, 1.03], [0, 1.02]]), along([[0, .2], [.05, .19], [.05, .15], [-.06, .14]]), along([[.2, .235], [.215, .22], [.2, .205], [.185, .22], [.2, .235]])).add(mat.rosewood, kit.box(BX - W / 2, BX + W / 2, 0, 1.08, -14.14, -14.08)); blocks.push([BX - W / 2, BX + W / 2, 0, 1.1, -14.1, -13.15]);
    const line = new THREE.CatmullRomCurve3(path.map((p) => V(...p)), false, 'catmullrom', .05), ribs = []; for (let i = 0, n = kit.small ? 30 : 58; i <= n; i++) { const p = line.getPointAt(lerp(.01, .99, i / n)), q = line.getTangentAt(lerp(.01, .99, i / n)); ribs.push(at(p.x + q.z * .02, 0, p.z - q.x * .02)); }
    group.add(kit.batch().add(mat.brass, kit.lathe(0, 0, 0, [[.012, .2], [.02, .24], [.012, .3], [.012, .9], [.022, .97], [.012, 1.02]], 8)).scatter(ribs)); for (let i = 0; i < 6; i++) b.add(mat.brass, kit.box(BX - 3.6 + i * 1.44 - .01, BX - 3.6 + i * 1.44 + .01, .21, .23, -13.1, -12.9));
    for (let x = BX - 3.6; x <= BX + 3.7; x += 1.2) { lamp(x, .55, -12.75, .55, 2.8, 0xffa24e); glow.light(x, .013, -12.6, 2.2, 1.6, .34, 0xffa24e); }
    const stools = []; for (let i = 0; i < 8; i++) { const x = BX - 3.5 + i; stools.push(at(x, 0, -12.5, PI + (r() - .5) * .5)); glow.dark(x, .016, -12.5, .9, .9, .5); } group.add(D.barStool(kit).scatter(stools));
    for (let i = 0; i < 5; i++) { const x = BX - 3.2 + i * 1.6; hang.push(at(x, 2.55, -13.5, i, 1.05)); cords.push(at(x, 2.55, -13.5, 0, [1.4, 1.2, 1.4])); lamp(x, 2.1, -13.5, 1.2, 4); }
    fine.put(D.orchid(kit, { height: .6 }), at(BX + 3.6, 1.14, -13.55)).put(D.bouquet(kit, { radius: .15 }), at(BX - 3.7, 1.14, -13.5)).put(D.tableLamp(kit, { height: .5 }), at(BX - 2.6, 1, -15.7), at(BX + 2.6, 1, -15.7)).add(mat.brass, kit.lathe(BX, 1.0, -15.72, [[.13, 0], [.14, .02], [.16, .2], [.17, .24], [.15, .23], [.02, .06], [0, .06]], 24)); for (const x of [BX - 1.4, BX + .5, BX + 2.2]) fine.put(D.candle(kit), at(x, 1.14, -13.3)); const trayed = []; for (let i = 0; i < 9; i++) trayed.push(at(BX + 1 + (i % 3) * .1, 1.14, -13.75 + (i / 3 | 0) * .1, 0, .9)); group.add(kit.batch().add(mat.crystal, lathe([[.034, 0], [.004, .01], [.004, .1], [.05, .16], [.052, .165]], 14)).scatter(trayed, { cast: false, reflect: false }));
    // High tables between bar and vault are left free: guests walk here

    // ---------------------------------------------------------------- terrace outside the arches, planting, curtains
    b.add(mat.honey, kit.box(X1, X1 + 3.4, -.08, 0, -16, 0)).add(mat.ivory, kit.soft(X1 + 3.2, X1 + 3.45, .86, .95, -16, 0, .02), kit.box(X1 + 3.22, X1 + 3.42, 0, .1, -16, 0)); const posts = []; for (let z = -15.9; z < 0; z += .24) posts.push(at(X1 + 3.32, .1, z)); group.add(kit.batch().add(mat.ivory, kit.lathe(0, 0, 0, [[.05, 0], [.028, .08], [.06, .24], [.055, .34], [.026, .5], [.045, .68], [.05, .78]], 6, 8)).scatter(posts, { cast: false, reflect: false }));
    for (const [z, open] of [[MID, 2.75], [-13.6, 1.35], [-1.9, 1.35]]) for (const s of [-1, 1]) fine.put(D.curtain(kit, { width: z === MID ? .75 : .45, height: z === MID ? 3.3 : 2.6, folds: 8, depth: .06, fabric: kit.silk(0x6d1f3a, 0x9c3a50), tie: -s }), at(X1 - .12, 0, z + s * (open + .04), -PI / 2));
    const palms = D.planted(kit, D.urn(kit, { height: .8, radius: .34 }), D.areca(kit, { height: 2 }), .75), spots = [[12.7, -10.6], [12.7, -4.4], [27.2, -10.8], [27.2, -4.2], [27.2, -15.2], [12.7, -15.3], [27.3, -.7], [X1 + 2.6, -10.7], [X1 + 2.6, -4.3]]; group.add(palms.scatter(spots.map(([x, z], i) => at(x, 0, z, i * 1.3, .85 + (i % 3) * .1)))); spots.forEach(([x, z]) => glow.dark(x, .012, z, 1.2, 1.2, .5));
    for (const z of [-12.8, -9.2, -5.8, -2.2]) { hang.push(at(X1 + 1.6, 2.9, z, z, 1.1)); cords.push(at(X1 + 1.6, 2.9, z, 0, [1.4, 1.1, 1.4])); lamp(X1 + 1.6, 2.4, z, 1.6, 5); } b.add(mat.teak, kit.box(X1, X1 + 3.5, 3.95, 4.05, -16.2, .2), ...Array.from({ length: 11 }, (_, i) => kit.box(X1, X1 + 3.5, 3.8, 3.95, -15.8 + i * 1.56, -15.7 + i * 1.56)));

    group.add(D.lantern(kit, 'onion', true).scatter(hang, { cast: false }), kit.batch().add(mat.bronze, kit.cylinder(0, 0, 1, 0, .004, .004, 4)).scatter(cords, { cast: false, reflect: false }), D.sconce(kit).scatter(sconces, { cast: false }), glow.build(), b.build(), fine.build());
    kit.bake(group, { lights, blocks, rooms: [[X0, X1, 0, FLAT, -16, 0]], ambient: { up: 0x2c2b3a, down: 0x3a3538, side: 0x2b2a3a } });
    const mirrors = []; group.traverse((o) => { if (o.isMesh && o.material === mat.hall) mirrors.push(o); });
    return {
        group, mirrors, lamp: { pos: V(20, 4.9, MID), look: V(20, 0, MID), power: 22, angle: 1.3 }, glasses: [{ name: 'bar', from: V(BX, 1.7, -13.2), box: [X0, X1, 0, FLAT, -16, 0] }],
        anchors: { arch: V(12, 0, MID), table: V(17.9, 0, -5.65), bar: V(BX, 1.14, -13.1), barStaff: V(BX, 0, -14.7), sea: V(X1, 1.6, MID) },
        cameras: { restaurant: { pos: V(13.1, 1.62, -7.5), look: V(24, 1.95, -7.5), fov: 58 }, table: { pos: V(16.4, 1.35, -7.2), look: V(19.5, 1, -4.6), fov: 55 }, bar: { pos: V(15.2, 1.6, -11.6), look: V(20.2, 1.5, -15.3), fov: 60 } },
        update() {},
        dispose() { group.removeFromParent(); group.traverse((o) => { o.geometry?.dispose(); o.dispose?.(); }); },
    };
}
