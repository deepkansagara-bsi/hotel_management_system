// Arrival, reception and lobby: from the lantern-lit garden through the front doors to the desk. Plan: Hotel_UI_Build_Brief.md.
import { THREE, random } from './kit.js';
import * as D from './decor.js';
import { palm } from './bay.js';

const PI = Math.PI, V = (x, y, z) => new THREE.Vector3(x, y, z), lerp = THREE.MathUtils.lerp;
const NAVE = 3.9, BAY = 3.72, FIRST = -.7, SPRING = 3.35, DOME = -6.28; // arcades beside the axis, their spacing, middle of the dome
const bays = [0, 1, 2, 3].map((i) => FIRST - BAY * (i + .5)), columns = [0, 1, 2, 3, 4].map((i) => FIRST - BAY * i);

export function buildLobby(kit, { name = '', place = '' } = {}) {
    const { mat, at } = kit, group = new THREE.Group(), inside = new THREE.Group(), outside = new THREE.Group(), near = new THREE.Group(), room = kit.batch(), fine = kit.batch(), glow = kit.pools(), r = random(41), lights = [], blocks = [], sconces = [];
    group.add(inside, outside);
    const faces = { left: (z) => at(-12, 0, z, PI / 2), right: (z) => at(12, 0, z, -PI / 2), back: (x) => at(x, 0, -16, 0), front: (x) => at(x, 0, 0, PI) };
    const lamp = (x, y, z, power, range = 6, color) => lights.push({ at: [x, y, z], power, range, color });
    const wallLamp = (m, y = 2.35, out = .02) => { const k = m.clone().multiply(at(0, y, out)), p = V(0, 0, .3).applyMatrix4(k); sconces.push(k); lamp(p.x, p.y + .05, p.z, .75, 3.6); const w = V(0, .1, .02).applyMatrix4(k), n = V(0, 0, 1).transformDirection(m); glow.light(w.x, w.y, w.z, 1.7, 2.5, .34, undefined, Math.abs(n.x) > .5 ? (n.x > 0 ? 'x' : '-x') : n.z > 0 ? 'z' : '-z'); };

    // ---------------------------------------------------------------- floor and ceiling
    room.add(mat.hall, kit.sheet(60, 40, (u, v) => [lerp(-12, 12, u), 0, lerp(0, -16, v)], [24, 16]));
    const star = new THREE.PlaneGeometry(5.9, 5.9, 12, 12).rotateX(-PI / 2).translate(0, .003, DOME);
    for (const s of [-1, 1]) room.add(mat.blue, kit.box(s * (NAVE - .42) - .16, s * (NAVE - .42) + .16, 0, .004, -16, 0)).add(mat.brass, kit.box(s * (NAVE - .62) - .012, s * (NAVE - .62) + .012, 0, .006, -16, 0));
    const field = (x0, x1, z0, z1, size, panel) => { const c = D.coffers(kit, { x0, x1, z0, z1, y: 6, size, panel }); room.put(c.batch, at(0, 0, 0)); };
    field(-NAVE + .28, NAVE - .28, -3.8, -.2, 1.2); field(-NAVE + .28, NAVE - .28, -15.8, -8.76, 1.2); field(-NAVE + .28, -2.48, -8.76, -3.8, 1.2); field(2.48, NAVE - .28, -8.76, -3.8, 1.2);
    for (const s of [-1, 1]) field(...(s < 0 ? [-12, -NAVE - .28] : [NAVE + .28, 12]), -16, 0, 2, mat.carved);
    // Dome: square opening, drum with hidden light, ribs on a night-blue vault
    room.add(mat.ivory, kit.sheet(48, 2, (u, v) => { const a = u * PI * 2, c = Math.cos(a), s = Math.sin(a), k = 2.48 / Math.max(Math.abs(c), Math.abs(s)), q = lerp(k, 2.2, v); return [c * q, 6, DOME + s * q]; }));
    const drum = (rad, y0, y1) => kit.sheet(48, 1, (u, v) => { const a = u * PI * 2; return [Math.cos(a) * rad, lerp(y0, y1, v), DOME + Math.sin(a) * rad]; }, [rad * 6.28, y1 - y0]), ring = (rad, y, t) => kit.ring(0, y, DOME, rad, t, 64);
    room.add(mat.gilt, ring(2.2, 6, .07), ring(2.14, 6.32, .05)).add(mat.cove, drum(2.235, 6.1, 6.2)).add(mat.ivory, drum(2.25, 6, 6.36));
    room.add(mat.navy, kit.sheet(48, 10, (u, v) => { const a = u * PI * 2, b = v * PI / 2; return [Math.cos(a) * 2.2 * Math.cos(b), 6.34 + 1.75 * Math.sin(b), DOME + Math.sin(a) * 2.2 * Math.cos(b)]; }));
    for (let i = 0; i < 16; i++) room.add(mat.gilt, kit.tube(Array.from({ length: 7 }, (_, k) => { const b = k / 6 * 1.45; return [2.17 * Math.cos(b), 6.34 + 1.72 * Math.sin(b), 0]; }), .035, 10, 5).rotateY(i / 16 * PI * 2).translate(0, 0, DOME));
    room.add(mat.gilt, kit.lathe(0, 7.75, DOME, [[0, .1], [.1, .12], [.34, .25], [.4, .32]], 24));
    for (let i = 0; i < 8; i++) lamp(Math.cos(i * PI / 4) * 1.9, 6.55, DOME + Math.sin(i * PI / 4) * 1.9, .3, 3);

    // ---------------------------------------------------------------- arcades
    const shaft = D.column(kit, { height: SPRING, radius: .29 });
    inside.add(shaft.scatter([-1, 1].flatMap((s) => columns.map((z) => at(s * NAVE, 0, z))), { reflect: true }));
    const vault = D.arch(kit, { width: BAY, open: BAY / 2 - .36, spring: SPRING, top: 5.32, z0: -.25, z1: .25, cusps: 5, wall: mat.ivory, soffit: mat.stucco });
    const spandrel = kit.batch().add(mat.gilt, kit.lathe(0, 0, 0, [[0, .05], [.1, .04], [.13, .06], [.2, .02], [.24, 0]], 20).rotateX(PI / 2));
    for (const s of [-1, 1]) {
        room.put(vault, ...bays.map((z) => at(s * NAVE, 0, z, PI / 2)));
        room.put(spandrel, ...columns.slice(1, 4).flatMap((z) => [at(s * NAVE - .25, 4.72, z, -PI / 2), at(s * NAVE + .25, 4.72, z, PI / 2)]));
        room.add(mat.ivory, kit.box(s * NAVE - .25, s * NAVE + .25, 5.3, 6, -16, -.2));
        for (const side of [-1, 1]) { const turn = kit.at(s * NAVE + side * .25, 0, -8.1, side * PI / 2); room.add(mat.ivory, D.rail(kit, -7.9, 7.9, 6, 0, D.CROWN).applyMatrix4(turn)).add(mat.gilt, D.rail(kit, -7.9, 7.9, 5.28, 0, D.DADO).applyMatrix4(turn), D.rail(kit, -7.9, 7.9, 5.64, .005, D.DADO.map(([a, b]) => [a * .6, b * .6])).applyMatrix4(turn)).add(mat.stucco, D.rail(kit, -7.9, 7.9, 5.36, .004, [[0, 0], [.28, 0]]).applyMatrix4(turn)); }
        for (const z of columns.slice(1, 4)) blocks.push([s * NAVE - .3, s * NAVE + .3, 0, 3.3, z - .3, z + .3]);
        for (const z of bays) for (const x of [s * NAVE]) lamp(x, 3.85, z, 1.5, 5.5);
        for (const z of columns) for (const side of [-1, 1]) glow.dark(s * NAVE, .012, z, 1.5, 1.5, .34);
    }

    // ---------------------------------------------------------------- walls
    const damask = kit.silk(...D.palette.champagne), bay = (options) => D.wallBay(kit, { height: 6, wall: damask, ...options });
    room.put(bay({ seed: 3 }), faces.left(bays[2])).put(bay({ fill: 'window' }), faces.left(bays[1])).put(bay({ seed: 8 }), faces.left(bays[0]));
    const narrow = { width: 3, open: 1 }; room.put(bay({ ...narrow, seed: 5 }), faces.right(-14.5)).put(bay({ ...narrow, seed: 11 }), faces.right(-11.5)).put(bay({ width: 2.5, open: .85, fill: 'window' }), faces.right(-3.75), faces.right(-1.25));
    room.put(bay({ width: 5, open: 2.05, spring: 2.35, foot: 0, fill: 'none' }), faces.right(-7.5)); // to the restaurant
    const flank = { width: 4.05, open: 1.25, spring: 3 }; room.put(bay({ ...flank, seed: 14 }), faces.back(-9.975)).put(bay({ ...flank, seed: 17 }), faces.back(9.975)).put(bay({ ...flank, fill: 'window' }), ...[-9.975, -5.925, 5.925, 9.975].map(faces.front)).put(bay({ ...flank, seed: 21 }), faces.back(-5.925), faces.back(5.925));
    room.put(bay({ width: 7.8, open: 1.7, spring: 2.75, foot: 0, fill: 'none', cusps: 5 }), faces.front(0));
    for (const [z0, z1] of [[-16, -15.58], [-.7, 0]]) room.add(damask, kit.box(-12.25, -12, 0, 6, z0, z1));
    // Around the lift
    room.add(damask, kit.box(-12.25, -12, 0, 6, -15.58, -14.62), kit.box(-12.25, -12, 0, 6, -13.18, -11.86), kit.box(-12.25, -12, 2.5, 6, -14.62, -13.18)).add(mat.honey, kit.frame(-.71, .71, 0, 2.4, 0, [[0, 0], [.01, .05], [.1, .06], [.12, .09], [.2, .09], [.22, 0]]).applyMatrix4(faces.left(-13.9)));
    const doors = new THREE.Group(), leaf = (s) => { const b = kit.batch(), x0 = s < 0 ? -.7 : .004, x1 = s < 0 ? -.004 : .7, c = (x0 + x1) / 2; b.add(mat.brass, kit.box(x0, x1, 0, 2.4, -.1, -.06)).add(mat.gilt, kit.frame(x0 + .07, x1 - .07, .1, 2.3, -.06, D.PANEL.map(([o, h]) => [o * .7, h * .7]))).add(mat.screen, kit.sheet(1, 1, (u, v) => [lerp(x0 + .08, x1 - .08, u), lerp(.12, 2.28, v), -.052], [.56, 2.16])).put(D.lantern(kit, 'onion', true), at(c, 1.62, -.06, 0, [1, 1.4, .18])); const g = b.build(); g.name = s < 0 ? 'left' : 'right'; return g; };
    doors.add(leaf(-1), leaf(1)); doors.applyMatrix4(faces.left(-13.9)); inside.add(doors); lamp(-11.2, 2.9, -13.9, 1, 4); wallLamp(faces.left(-12.5)); wallLamp(faces.left(-15.2));
    room.add(mat.brass, kit.box(-.09, .09, 1, 1.25, 0, .02).applyMatrix4(faces.left(-12.9))).add(mat.lamp, kit.cylinder(0, 0, .012, 0, .022).rotateX(PI / 2).translate(0, 1.12, .02).applyMatrix4(faces.left(-12.9)), kit.box(-.2, .2, 2.66, 2.72, 0, .02).applyMatrix4(faces.left(-13.9)));
    for (const [m, x0, x1] of [[faces.left(0), 0, 16], [faces.right(0), -16, 0], [faces.back(0), -12, 12], [faces.front(0), -12, 12]]) { room.add(mat.ivory, D.rail(kit, x0, x1, 6, 0, D.CROWN).applyMatrix4(m)).add(mat.cove, D.rail(kit, x0, x1, 5.68, .02, [[0, 0], [.012, .05]]).applyMatrix4(m)); }
    for (let z = -15; z < 0; z += 2.4) for (const s of [-1, 1]) lamp(s * 11.6, 5.75, z, .7, 4); for (let x = -10.5; x < 12; x += 3) { lamp(x, 5.75, -15.6, .7, 4); lamp(x, 5.75, -.5, .6, 4); }
    for (const z of [FIRST - BAY, FIRST - 2 * BAY, FIRST - 3 * BAY]) wallLamp(faces.left(z)); for (const z of [-13, -10.15, -4.85, -2.5]) wallLamp(faces.right(z)); for (const x of [-7.95, 7.95]) { wallLamp(faces.back(x)); wallLamp(faces.front(x)); } for (const x of [-2.75, 2.75]) wallLamp(faces.front(x));

    // ---------------------------------------------------------------- reception: desk, glowing screen, keys
    const front = [[3, 0, -13.5], ...Array.from({ length: 6 }, (_, i) => { const a = i / 5 * PI / 2; return [3 - .35 + .35 * Math.cos(a), 0, -12.98 + .35 * Math.sin(a)]; }), ...Array.from({ length: 15 }, (_, i) => { const x = lerp(2.45, -2.45, i / 14); return [x, 0, -12.63 + .15 * (1 - (x / 2.65) ** 2)]; }), ...Array.from({ length: 6 }, (_, i) => { const a = PI / 2 + i / 5 * PI / 2; return [-3 + .35 + .35 * Math.cos(a), 0, -12.98 + .35 * Math.sin(a)]; }), [-3, 0, -13.5]];
    const along = (profile, y = 0) => kit.sweep(profile, front.map(([x, , z]) => [x, y, z]), [0, 1, 0]), curve = new THREE.CatmullRomCurve3(front.map((p) => V(...p)), false, 'catmullrom', .1);
    const counterTop = (y, grow) => { const s = new THREE.Shape(front.map(([x, , z]) => new THREE.Vector2(x * (1 + grow / 3), -(z + grow * (z > -13.2 ? 1 : 0))))), g = new THREE.ShapeGeometry(s); return g.rotateX(-PI / 2).translate(0, y, 0); };
    room.add(mat.black, along([[-.09, .13], [-.09, 0]])).add(mat.cove, along([[-.02, .15], [-.05, .135]])).add(mat.brass, along([[-.1, .17], [.035, .17], [.045, .155], [.035, .14], [-.1, .14]]), along([[.0, 1.03], [.05, 1.03], [.06, 1], [.04, .975], [.05, .95], [0, .94]]))
        .add(mat.onyx, along([[0, .95], [0, .17]])).add(mat.marble, along([[.02, 1.1], [.1, 1.1], [.115, 1.085], [.112, 1.06], [.085, 1.045], [.07, 1.03], [0, 1.03]]), counterTop(1.1, .03)).add(mat.walnut, kit.box(-2.95, 2.95, 0, 1.03, -13.5, -13.44), kit.box(-2.9, 2.9, .74, .78, -13.85, -13.44));
    const rods = []; for (let i = 0, n = kit.small ? 46 : 84; i <= n; i++) { const p = curve.getPointAt(lerp(.005, .995, i / n)), q = curve.getTangentAt(i / n); rods.push(at(p.x - q.z * -.02, 0, p.z + q.x * -.02)); }
    inside.add(kit.batch().add(mat.brass, kit.cylinder(0, .16, .96, 0, .015, .015, 8)).scatter(rods));
    const medal = kit.batch().add(mat.brass, kit.lathe(0, 0, 0, [[0, .05], [.25, .045], [.3, .03], [.33, .05], [.37, .03], [.39, 0]], 40).rotateX(PI / 2)).put(D.lantern(kit, 'onion', true), at(0, .27, .05, 0, [.82, .82, .3])); room.put(medal, at(0, .56, -12.46));
    blocks.push([-3, 3, 0, 1.08, -13.5, -12.5]);
    for (let x = -2.6; x <= 2.6; x += 1.3) { lamp(x, .55, -12.15, .55, 2.6, 0xffa24e); glow.light(x, .012, -12.0, 2.6, 1.5, .34, 0xffa24e); }
    // On the desk
    for (const s of [-1, 1]) { fine.put(D.tableLamp(kit, { height: .68 }), at(s * 2.45, 1.1, -13.0)); lamp(s * 2.45, 1.72, -12.85, 1.2, 4); glow.light(s * 2.45, 1.106, -13, 1.1, .9, .5); fine.put(D.orchid(kit, { height: .62 }), at(s * 1.75, 1.1, -13.12, s * .6)); }
    fine.add(mat.brass, kit.lathe(.55, 1.1, -12.85, [[.075, 0], [.075, .012], [.06, .02], [.055, .04], [.035, .062], [.008, .07], [.012, .085], [0, .09]], 24)).add(mat.walnut, kit.soft(-.42, -.02, 1.1, 1.135, -13.05, -12.74, .01)).add(mat.white, kit.soft(-.4, -.225, 1.135, 1.15, -13.03, -12.76, .008), kit.soft(-.215, -.04, 1.135, 1.15, -13.03, -12.76, .008)).add(mat.brass, kit.cylinder(0, 0, .16, 0, .005, .003, 6).rotateZ(1.2).rotateY(.5).translate(-.02, 1.152, -12.86));
    fine.put(D.bouquet(kit, { radius: .13 }), at(1.15, 1.1, -13)).add(mat.dark, ...[-.9, 1.6].map((x) => kit.soft(x - .26, x + .26, .98, 1.28, -13.6, -13.58, .01)), ...[-.9, 1.6].map((x) => kit.box(x - .03, x + .03, .78, 1, -13.62, -13.6)));
    // Screen: five carved leaves between pilasters, light behind, the name on a dark band
    const X = [-3.58, -2.15, -.0, 2.15, 3.58]; room.add(mat.ivory, ...[-1, 1].map((e) => kit.box(e * 3.78 - .18, e * 3.78 + .18, 0, 6, -16.2, -15.7)), kit.box(-3.9, 3.9, 5.4, 6, -16.2, -15.75)).add(mat.backlight, kit.sheet(12, 10, (u, v) => [lerp(-3.6, 3.6, u), lerp(0, 5.3, v), -15.96], [7.2, 5.3]));
    for (const z of [-15.8, -15.85]) room.add(mat.jali, kit.sheet(14, 12, (u, v) => [lerp(-3.58, 3.58, u), lerp(.3, 5.3, v), z], [7.16, 5]));
    for (const x of [-3.5, -2.1, 2.1, 3.5]) room.add(mat.rosewood, kit.box(x - .11, x + .11, 0, 5.3, -15.9, -15.68), ...[-.06, 0, .06].map((o) => kit.cylinder(x + o, .5, 4.7, -15.68, .022, .022, 8))).add(mat.gilt, kit.box(x - .15, x + .15, 4.75, 5, -15.9, -15.6), kit.box(x - .14, x + .14, .25, .45, -15.9, -15.62));
    room.add(mat.rosewood, kit.box(-3.62, 3.62, 0, .3, -15.9, -15.64), kit.box(-3.62, 3.62, 5.15, 5.42, -15.9, -15.62)).add(mat.carved, kit.sheet(12, 1, (u, v) => [lerp(-3.5, 3.5, u), lerp(5.17, 5.4, v), -15.615], [7, .23])).add(mat.gilt, D.rail(kit, -3.7, 3.7, 5.42, -15.62, D.DADO));
    const band = kit.batch(); band.add(mat.blue, kit.soft(-1.98, 1.98, 3.02, 4.12, -15.74, -15.66, .02)).add(mat.brass, kit.frame(-1.93, 1.93, 3.07, 4.07, -15.66, D.PANEL.map(([o, h]) => [o * .7, h * .7]))); room.put(band, at(0, 0, 0));
    if (name) { const size = Math.min(.36, 3.5 / (name.length * .62)), sign = kit.label(name, size * 1.5, { deep: .03 }); sign.position.set(0, place ? 3.66 : 3.57, -15.655); inside.add(sign); if (place) { const line = kit.label(place.toUpperCase(), .25, { deep: .012, spacing: 16, font: "700 120px 'Space Grotesk', sans-serif" }); line.position.set(0, 3.28, -15.655); inside.add(line); } glow.light(0, 3.6, -15.64, 4.6, 1.8, .22, undefined, 'z'); }
    // Pigeon holes for keys
    const keys = [];
    for (const s of [-1, 1]) {
        const x0 = s < 0 ? -3.36 : 2.24, w = 1.12; room.add(mat.rosewood, kit.box(x0, x0 + w, 1.2, 2.72, -15.84, -15.8), kit.frame(x0, x0 + w, 1.2, 2.72, -15.66, [[0, -.14], [0, .02], [.05, .03], [.07, 0], [.07, -.14]])).add(mat.gilt, kit.frame(x0, x0 + w, 1.2, 2.72, -15.65, [[.02, .02], [.03, .03], [.04, .02]]));
        for (let i = 0; i <= 5; i++) room.add(mat.rosewood, kit.box(x0 + i * w / 5 - .008, x0 + i * w / 5 + .008, 1.2, 2.72, -15.8, -15.66)); for (let j = 0; j <= 8; j++) room.add(mat.rosewood, kit.box(x0, x0 + w, 1.2 + j * .19 - .008, 1.2 + j * .19 + .008, -15.8, -15.66));
        for (let i = 0; i < 5; i++) for (let j = 0; j < 8; j++) if (r() > .25) keys.push(at(x0 + (i + .5) * w / 5, 1.2 + (j + .86) * .19, -15.7)); lamp(x0 + w / 2, 2.3, -15.3, .35, 2);
    }
    near.add(kit.batch().add(mat.brass, kit.ring(0, -.025, 0, .016, .003, 10, false), kit.box(-.004, .004, -.1, -.04, -.002, .002), kit.box(.002, .016, -.1, -.085, -.002, .002)).add(kit.velvet(D.palette.coral), kit.cylinder(.022, -.13, -.05, .01, .012, .005, 6)).scatter(keys, { reflect: false, cast: false }));
    for (const x of [-2.8, 0, 2.8]) for (const y of [1.6, 4.6]) lamp(x, y, -15.2, .5, 3, 0xffa552);

    // ---------------------------------------------------------------- the lantern cascade under the dome
    const cascade = { onion: [], drum: [], star: [] }, cords = [], total = kit.small ? 80 : 148;
    for (let i = 0; i < total; i++) {
        const t = i / total, y = lerp(7.35, 3.05, t ** .85), R = 1.95 * Math.sin(PI * (.22 + .6 * (1 - t))) ** 1.2 * (.4 + .6 * (1 - t)) + .12, a = i * 2.39996 + t * 3, q = R * (i % 3 ? 1 : .55), x = Math.cos(a) * q, z = DOME + Math.sin(a) * q, s = .5 + r() * .55, kind = i % 7 === 3 ? 'star' : i % 4 === 1 ? 'drum' : 'onion';
        cascade[kind].push(at(x, y, z, a, s)); const top = 6.34 + 1.7 * Math.sqrt(Math.max(0, 1 - (q / 2.2) ** 2)); cords.push(at(x, y, z, 0, [1, Math.max(.05, top - y), 1]));
    }
    for (const [kind, spots] of Object.entries(cascade)) inside.add(D.lantern(kit, kind).scatter(spots, { cast: false }));
    const big = [...bays.flatMap((z) => [at(-NAVE, 4.5, z, 0, 1.15), at(NAVE, 4.5, z, 0, 1.15)])]; cords.push(...bays.flatMap((z) => [-1, 1].map((s) => at(s * NAVE, 4.5, z, 0, [1.5, .35, 1.5]))));
    for (const [x, z] of [[-8.3, -8.9], [-8.3, -3.4], [8.3, -13]]) for (let i = 0; i < 3; i++) { const a = i * 2.1 + x, px = x + Math.cos(a) * .42, pz = z + Math.sin(a) * .42, y = 3.9 - i * .42; big.push(at(px, y, pz, a, 1.25)); cords.push(at(px, y, pz, 0, [1.5, 6.2 - y, 1.5])); lamp(px, y - .4, pz, 1.1, 6); }
    inside.add(D.lantern(kit, 'onion', true).scatter(big, { cast: false }), kit.batch().add(mat.bronze, kit.cylinder(0, 0, 1, 0, .004, .004, 4)).scatter(cords, { cast: false, reflect: false }));
    for (let i = 0; i < 7; i++) lamp(Math.cos(i * 2.4) * .9, lerp(6.6, 2.9, i / 6), DOME + Math.sin(i * 2.4) * .9, 2.2, 8.5); glow.light(0, .014, DOME, 7, 7, .16);

    // ---------------------------------------------------------------- waiting area
    const cushion = kit.silk(0xb4782e, 0xeec88a), seatGroup = (z, fabric, chair, rugColors, seed) => {
        const x = -8.35; room.put(D.rug(kit, 4.3, 3.5, rugColors), at(x, 0, z, PI / 2)); fine.put(D.sofa(kit, { fabric, accents: [cushion, chair] }), at(-10.55, 0, z, PI / 2)); blocks.push([-11.1, -10.1, .1, .7, z - 1.15, z + 1.15]);
        chairs.get(chair).push(at(-6.35, 0, z - .75, -PI / 2 + .22), at(-6.35, 0, z + .75, -PI / 2 - .22)); for (const o of [-.75, .75]) { blocks.push([-6.7, -6, .2, .5, z + o - .3, z + o + .3]); glow.dark(-6.35, .022, z + o, 1.2, 1.2, .5); }
        fine.put(D.roundTable(kit, { radius: .55, height: .42 }), at(x - .25, 0, z + .12)).put(D.roundTable(kit, { radius: .34, height: .52, top: mat.honey }), at(x + .42, 0, z - .42)).put(D.bouquet(kit, { radius: .17 }), at(x - .3, .42, z + .2)); glow.dark(x, .022, z, 1.9, 1.7, .5);
        fine.add(mat.white, kit.soft(x - .02, x + .16, .42, .44, z + .1, z + .34, .006)).add(kit.linen(D.palette.coral), kit.soft(x - .01, x + .15, .44, .455, z + .11, z + .33, .006)).put(D.candle(kit), at(x + .36, .52, z - .5), at(x + .52, .52, z - .36));
        for (const s of [-1, 1]) { fine.put(D.sideTable(kit), at(-10.75, 0, z + s * 1.48)).put(D.tableLamp(kit, { height: .6 }), at(-10.75, .56, z + s * 1.48)); lamp(-10.65, 1.14, z + s * 1.48, .95, 3.6); glow.light(-11.96, 1.35, z + s * 1.48, 1.5, 1.5, .3, undefined, 'x').dark(-10.75, .022, z + s * 1.48, .9, .9, .5); }
        glow.dark(-10.55, .022, z, 1.9, 3, .6).light(x, .03, z, 3.6, 3.6, .1);
    };
    const chairs = new Map([[kit.velvet(D.palette.plum), []], [kit.velvet(D.palette.teal), []]]), [plum, teal] = chairs.keys();
    seatGroup(-9.1, kit.velvet(D.palette.navy), plum, [0x1a2352, 0x6d2438, 0xd8c4a0, 0xc99a52], 1); seatGroup(-3.3, kit.velvet(0x7a3160), teal, [0x54203f, 0x1d2a5c, 0xdac8a6, 0xc99a52], 2);
    for (const [fabric, spots] of chairs) near.add(D.armchair(kit, { fabric, accent: cushion }).scatter(spots));

    // ---------------------------------------------------------------- planting
    const pot = D.urn(kit, { height: .85, radius: .36 }), tall = D.planted(kit, pot, D.areca(kit, { height: 2.5 }), .8), trees = [[-11.2, -6.2, 0, 1], [-5.2, -14.9, 1, 1], [5.2, -14.9, 2, 1], [11.2, -10.1, 3, .95], [11.2, -4.7, 1, 1], [-11.2, -.9, 2, .95], [-4.9, -.9, 1, .8], [4.9, -.9, 4, .8], [5.3, -10.9, 5, .85], [11.1, -15.1, 3, 1]];
    near.add(tall.scatter(trees.map(([x, z, a, s]) => at(x, 0, z, a, s)))); trees.forEach(([x, z]) => { glow.dark(x, .012, z, 1.3, 1.3, .55); blocks.push([x - .3, x + .3, 0, .8, z - .3, z + .3]); });

    // ---------------------------------------------------------------- reflecting pool
    const pool = kit.batch(), px = 8.1, pz = -2.75; room.add(mat.black, kit.sweep([[-.26, .3], [.0, .3], [.02, .28], [-.0, .25], [-.03, .22], [-.03, .04], [.02, .02], [.02, 0]], [[px + 2.5, 0, pz - 1.7], [px + 2.5, 0, pz + 1.7], [px - 2.5, 0, pz + 1.7], [px - 2.5, 0, pz - 1.7]].reverse(), [0, 1, 0], true)).add(mat.brass, kit.sweep([[-.27, .302], [-.24, .306], [-.235, .3]], [[px + 2.5, 0, pz - 1.7], [px + 2.5, 0, pz + 1.7], [px - 2.5, 0, pz + 1.7], [px - 2.5, 0, pz - 1.7]].reverse(), [0, 1, 0], true)).add(mat.cove, kit.box(px - 2.46, px + 2.46, .005, .02, pz - 1.66, pz + 1.66));
    pool.add(mat.water, new THREE.PlaneGeometry(4.6, 3, 8, 6).rotateX(-PI / 2).translate(px, .25, pz)); const lily = kit.batch(), floats = []; lily.add(mat.petal, ...[[7, .13, .35], [6, .09, .75]].map(([n, s, cup]) => D.blossom(n, s, 0xffe9ef, 0xffc45a, cup))).add(mat.leaf, D.pad(kit, .2)); for (let i = 0; i < 16; i++) floats.push(at(px + (r() - .5) * 3.9, .258, pz + (r() - .5) * 2.4, r() * 6, .7 + r() * .7));
    const flames = []; for (let i = 0; i < 14; i++) flames.push(at(px + (r() - .5) * 4, .252, pz + (r() - .5) * 2.5, 0, 1)); near.add(lily.scatter(floats, { cast: false, reflect: false }), D.candle(kit, .07).scatter(flames, { cast: false }));
    room.add(mat.gilt, kit.lathe(px, .2, pz, [[.1, 0], [.08, .3], [.16, .42], [.5, .62], [.55, .66], [.5, .65], [.1, .52], [.05, .8], [.22, .95], [.26, .98], [.2, .97], [0, .9]], 40)); for (const [x, z] of [[-1.4, -.8], [1.4, .8], [-1.4, .8], [1.4, -.8], [0, 0]]) lamp(px + x, .55, pz + z, .45, 3); lamp(px, 1.4, pz, .6, 4); blocks.push([px - 2.5, px + 2.5, 0, .3, pz - 1.7, pz + 1.7]);
    const stars = []; for (let i = 0; i < 9; i++) { const a = i * 2.4, q = .35 + i * .12, y = 4.6 - (i % 5) * .38; stars.push(at(px + Math.cos(a) * q, y, pz + Math.sin(a) * q, a, 1.2 + (i % 3) * .35)); } inside.add(D.lantern(kit, 'star').scatter(stars, { cast: false })); lamp(px, 3.6, pz, 2.2, 6.5);
    inside.add(kit.batch().add(mat.bronze, kit.cylinder(0, 0, 1, 0, .004, .004, 4)).scatter(stars.map((m) => at(m.elements[12], m.elements[13], m.elements[14], 0, [1, 6.2 - m.elements[13], 1])), { cast: false, reflect: false }));

    // ---------------------------------------------------------------- grand piano
    const piano = kit.batch(), lacquer = kit.material('lacquer', { color: 0x0b0a12, roughness: .06 }), outline = [[-.75, .1], [-.75, -.5], [-.74, -1.3], [-.6, -1.72], [-.3, -1.9], [.02, -1.8], [.2, -1.45], [.32, -1.05], [.6, -.75], [.74, -.45], [.75, .1]], shape = new THREE.Shape(outline.map(([x, z]) => new THREE.Vector2(x, -z))), body = new THREE.ExtrudeGeometry(shape, { depth: .27, bevelEnabled: false }).rotateX(-PI / 2).translate(0, .68, 0);
    piano.add(lacquer, body, kit.box(-.75, .75, .62, .72, .08, .42), ...[[-.6, .1], [.6, .1], [-.3, -1.6]].map(([x, z]) => kit.lathe(x, 0, z, [[.03, .06], [.045, .1], [.04, .2], [.08, .5], [.09, .66]], 12)), new THREE.ExtrudeGeometry(shape, { depth: .02, bevelEnabled: false }).rotateX(-PI / 2).rotateZ(.62).translate(-.14, 1.4, 0), kit.box(-.42, .42, .95, 1.2, -.12, -.1).rotateX(-.16)).add(mat.brass, kit.cylinder(.3, .95, 1.42, -.9, .008), ...[[-.6, .1], [.6, .1], [-.3, -1.6]].map(([x, z]) => kit.sphere(x, .035, z, .035, 10))).add(mat.gilt, new THREE.ShapeGeometry(shape).scale(.94, .94, 1).rotateX(-PI / 2).translate(0, .958, -.05)).add(mat.white, kit.box(-.66, .66, .72, .74, .12, .36)).add(mat.dark, ...Array.from({ length: 24 }, (_, i) => i % 7 === 2 || i % 7 === 6 ? null : kit.box(-.62 + i * .054, -.6 + i * .054, .74, .752, .12, .27)).filter(Boolean)).add(kit.velvet(D.palette.plum), kit.soft(-.38, .38, .44, .52, .72, 1.06, .03, .012)).add(lacquer, ...[[-.32, .76], [.32, .76], [-.32, 1.02], [.32, 1.02]].map(([x, z]) => kit.cylinder(x, 0, .45, z, .018, .025, 8)));
    fine.put(piano, at(8.4, 0, -12.6, -.7)).put(D.candle(kit, .12), at(8.2, .97, -12.9)); glow.dark(8.6, .012, -13.1, 3, 3, .6); blocks.push([7.6, 9.6, .4, .95, -14, -12.2]);

    near.add(D.sconce(kit).scatter(sconces, { cast: false }), fine.build()); inside.add(glow.build(), room.build(), near);
    const floorStar = kit.batch().add(kit.medallion(), star).build({ cast: false }); inside.add(floorStar, pool.build({ cast: false }));
    kit.bake(inside, { lights, blocks, rooms: [[-12, 12, 0, 6, -16, 0]], ambient: { up: 0x33323f, down: 0x403a3c, side: 0x312f3e } });

    outside.add(buildArrival(kit, r)); const garden = outside.getObjectByName('garden'); // out of sight from the lobby
    const mirrors = [floorStar, ...[inside, outside].flatMap((g) => { const found = []; g.traverse((o) => { if (o.isMesh && (o.material === mat.hall || o.material === mat.water)) found.push(o); }); return found; })];
    const [left, right] = ['left', 'right'].map((n) => doors.getObjectByName(n));
    return {
        group, inside, outside, near, garden, mirrors, lamp: { pos: V(.5, 5.6, DOME), look: V(0, 0, DOME - .5), power: 60, angle: 1.15 },
        /** 0 closed … 1 open. */
        openLift(k) { left.position.x = -.68 * k; right.position.x = .68 * k; },
        anchors: {
            dropOff: V(0, 0, 11), door: V(0, 0, 0), deskGuest: V(0, 0, -12), deskStaff: V(0, 0, -14.2), bell: V(.55, 1.2, -12.85), liftDoor: V(-12, 0, -13.9), liftCall: V(-11.9, 1.12, -12.9), sofa: V(-10.2, .46, -9.1), armchair: V(-6.35, .46, -8.35),
            pool: V(px, .3, pz), piano: V(8.4, .5, -11.9), restaurantArch: V(12, 0, -7.5), cascade: V(0, 4.5, DOME), name: V(0, 3.6, -15.65),
        },
        cameras: {
            arrival: { pos: V(-2.2, 1.75, 21.5), look: V(-6.2, 4.7, 0), fov: 48 }, garden: { pos: V(0, 1.62, 18.4), look: V(0, 2.55, 0), fov: 54 }, entrance: { pos: V(0, 1.7, 3), look: V(0, 2.2, -10), fov: 58 },
            reception: { pos: V(1.05, 1.62, -9.1), look: V(-.2, 1.9, -15), fov: 56 }, desk: { pos: V(1.35, 1.6, -10.9), look: V(.1, 1.35, -13.2), fov: 54 }, lobby: { pos: V(3.1, 1.66, -11.3), look: V(-5.6, 2.35, -3.6), fov: 64 }, pool: { pos: V(7.2, 1.75, -.45), look: V(8.2, .75, -10), fov: 60 }, waiting: { pos: V(-5.1, 1.5, -11.6), look: V(-9, 1.3, -5), fov: 60 }, lift: { pos: V(-8.2, 1.6, -12.6), look: V(-12, 1.5, -13.9), fov: 55 },
        },
        update(t) { garden.userData.update(t); },
        dispose() { group.removeFromParent(); group.traverse((o) => { o.geometry?.dispose(); o.dispose?.(); }); },
    };
}

/** The garden front: a paved walk between two still pools to the arcaded porch, tiled roofs and a curved gable, borders and palms lit from below, the room wing behind. */
function buildArrival(kit, r) {
    const { mat, at } = kit, group = new THREE.Group(), garden = new THREE.Group(), b = kit.batch(), glow = kit.pools(), lights = [], lamp = (x, y, z, power, range = 7, color = 0xffdcb6) => lights.push({ at: [x, y, z], power, range, color }), stone = mat.plaster, hang = [], cords = [], rnd = (a, c) => a + r() * (c - a), both = (f) => [-1, 1].flatMap(f), ambient = { up: 0x201e48, down: 0x1c1428, side: 0x1f1b3c };
    // Ground: every slab is cut from another part of the stone; tile bands from lantern to lantern
    const slab = (x0, x1, z0, z1) => { const g = kit.sheet(2, 2, (u, v) => [lerp(x0 + .006, x1 - .006, u), 0, lerp(z1 - .006, z0 + .006, v)], [x1 - x0, z1 - z0]), uv = g.attributes.uv, [p, q] = [rnd(0, 9), rnd(0, 9)]; for (let i = 0; i < uv.count; i++) uv.setXY(i, uv.getX(i) + p, uv.getY(i) + q); return g; };
    const pave = (x0, x1, z0, z1, nx, nz) => { for (let i = 0; i < nx; i++) for (let j = 0; j < nz; j++) b.add(mat.honey, slab(lerp(x0, x1, i / nx), lerp(x0, x1, (i + 1) / nx), lerp(z0, z1, j / nz), lerp(z0, z1, (j + 1) / nz))); };
    const rows = [0, 1, 2, 3, 4, 5].map((k) => 6.6 + k * 2.9);
    pave(-12.4, 12.4, 0, 5.2, 20, 4); pave(-1.84, 1.84, 5.2, 6.43, 3, 1); rows.forEach((z) => { b.add(mat.azulejo, kit.sheet(8, 1, (u, v) => [lerp(-1.84, 1.84, u), 0, lerp(z + .165, z - .165, v)], [3.68, .33])); pave(-1.84, 1.84, z + .17, Math.min(z + 2.73, 23), 3, 2); }); pave(-7.2, 7.2, 23, 30.2, 10, 5);
    b.add(mat.soil, kit.box(-12.4, 12.4, -.1, -.004, 0, 5.2), kit.box(-1.9, 1.9, -.1, -.004, 5.2, 23), kit.box(-7.2, 7.2, -.1, -.004, 23, 30.2)).add(mat.lawn, kit.sheet(40, 20, (u, v) => [lerp(-60, 60, u), -.09, lerp(40, -30, v)], [120, 70]));
    mat.lawn.map ??= kit.texture(512, (g, s, q) => { g.fillStyle = '#b4b4b4'; g.fillRect(0, 0, s, s); for (let i = 0; i < 9000; i++) { const x = q() * s, y = q() * s, k = 90 + q() * 165 | 0; g.strokeStyle = `rgba(${k},${k},${k * .8 | 0},.55)`; g.lineWidth = 1 + q(); g.beginPath(); g.moveTo(x, y); g.lineTo(x + (q() - .5) * 9, y - 5 - q() * 9); g.stroke(); } }, { repeat: .5 });
    for (const s of [-1, 1]) {
        b.add(mat.blue, kit.box(s * 1.9 - .06, s * 1.9 + .06, 0, .012, .2, 23)).add(mat.honey, kit.box(...(s < 0 ? [-10.6, -2] : [2, 10.6]), -.1, .02, 5.2, 5.6), kit.box(...(s < 0 ? [-2.25, -1.9] : [1.9, 2.25]), -.1, .02, 5.2, 23), kit.box(...(s < 0 ? [-10.9, -10.5] : [10.5, 10.9]), -.1, .02, 5.2, 23), kit.box(...(s < 0 ? [-10.9, -7.2] : [7.2, 10.9]), -.1, .02, 23, 23.4)).add(mat.water, kit.sheet(6, 10, (u, v) => [s * 6.35 + (u - .5) * 8.3, -.05, lerp(23, 5.6, v)]));
    }
    // Porch: five arches on columns, timber ceiling, terracotta roof
    const n = 5, w = 3.6, z = 4.4, spring = 2.7, half = n * w / 2, posts = Array.from({ length: n + 1 }, (_, i) => -half + i * w), front = z + .2;
    group.add(D.column(kit, { height: spring, radius: .24, shaft: mat.ivory, flutes: 16 }).scatter(posts.map((x) => at(x, 0, z))));
    b.put(D.arch(kit, { width: w, open: w / 2 - .3, spring, top: 4.75, z0: -.2, z1: .2, wall: stone, soffit: mat.stucco, trim: mat.honey, cusps: 5 }), ...Array.from({ length: n }, (_, i) => at(-half + (i + .5) * w, 0, z)));
    b.add(stone, kit.box(-half - .3, half + .3, 4.7, 5.15, z - .2, front), ...both((s) => kit.box(s * half - .2, s * half + .2, 4.7, 5.15, .2, z)), ...Array.from({ length: 62 }, (_, i) => kit.box(-.07, .07, 4.84, 4.97, front, front + .07).translate(lerp(-half - .15, half + .15, i / 61), 0, 0))).put(D.arch(kit, { width: z, open: z / 2 - .4, spring, top: 4.75, z0: -.2, z1: .2, wall: stone, soffit: mat.stucco, trim: mat.honey }), ...both((s) => at(s * half, 0, z / 2, PI / 2))).add(mat.gilt, D.rail(kit, -half - .3, half + .3, 5.16, front, D.CROWN)).add(mat.honey, D.rail(kit, -half - .3, half + .3, 4.74, front, D.DADO));
    b.add(mat.teak, kit.box(-half, half, 4.9, 5, .2, z - .2), ...Array.from({ length: 16 }, (_, i) => kit.box(lerp(-half + .4, half - .4, i / 15) - .06, lerp(-half + .4, half - .4, i / 15) + .06, 4.72, 4.9, .2, z - .2)));
    const roof = (x0, x1, y0, y1, z0, z1, inset) => {
        const slope = Math.hypot(y1 - y0, z1 - z0), rise = (v) => lerp(y0, y1, v ** 1.08); b.add(mat.roof, kit.sheet(Math.ceil((x1 - x0) / .8), 6, (u, v) => [lerp(x0 + inset * v, x1 - inset * v, u), rise(v), lerp(z0, z1, v)], [x1 - x0, slope]));
        b.add(mat.roof, ...both((s) => kit.sheet(4, 6, (u, v) => [s < 0 ? x0 + inset * v : x1 - inset * v, rise(v), lerp(z1, lerp(z0, z1, v), s < 0 ? u : 1 - u)], [z0 - z1, slope]))).add(mat.teak, kit.box(x0, x1, y0 - .1, y0 - .02, z0 - .05, z0 + .12));
    };
    roof(-half - .9, half + .9, 5.1, 6.9, z + .75, .2, 1.4);
    // Pavilion: the lobby's front wall seen from the garden, upper floor with shell windows between shutters and pilasters
    const bayOut = D.wallBay(kit, { width: 4.05, open: 1.25, spring: 3, height: 6.6, fill: 'window', foot: .95, dado: mat.honey, wall: stone, frames: false }), uppers = Array.from({ length: 10 }, (_, i) => -11.025 + i * 2.45), piers = Array.from({ length: 11 }, (_, i) => -12.25 + i * 2.45); b.put(bayOut, ...[-9.975, 9.975, -5.925, 5.925].map((x) => at(x, 0, .3)));
    b.put(D.wallBay(kit, { width: 7.8, open: 1.7, spring: 2.75, height: 6.6, foot: 0, fill: 'none', wall: stone, cusps: 5, frames: false }), at(0, 0, .3)).put(D.wallBay(kit, { width: 2.45, open: .7, spring: 1.9, height: 3.2, foot: .55, fill: 'window', wall: stone, dado: stone, frames: false }), ...uppers.map((x) => at(x, 6.6, .3)));
    const shutter = kit.batch().add(kit.material('shutter', { color: 0x3d5f9c, roughness: .6 }), kit.frame(-.17, .17, 0, 1.36, 0, [[0, 0], [0, .05], [-.045, .05], [-.045, 0]]), ...Array.from({ length: 9 }, (_, i) => kit.sheet(1, 1, (u, v) => [lerp(-.13, .13, u), .04 + (i + v) * .142, .045 - v * .04])));
    b.put(shutter, ...uppers.flatMap((x) => both((s) => at(x + s * .9, 7.15, .31))));
    const pier = kit.batch().add(mat.ivory, kit.box(-.11, .11, .24, 2.72, 0, .1), kit.box(-.16, .16, 0, .24, 0, .14), kit.box(-.14, .14, 2.72, 2.78, 0, .13), kit.box(-.17, .17, 2.78, 2.9, 0, .17)); b.put(pier, ...piers.map((x) => at(x, 6.66, .3)));
    b.add(mat.honey, D.rail(kit, -12.4, 12.4, 6.62, .3, D.DADO), ...uppers.map((x) => kit.box(x - .8, x + .8, 7.07, 7.15, .3, .42))).add(mat.gilt, D.rail(kit, -12.4, 12.4, 9.62, .3, D.DADO)).add(mat.ivory, D.rail(kit, -12.6, 12.6, 10, .3, D.CROWN.map(([up, out]) => [up, out * 1.9])), kit.box(-12.6, 12.6, 9.98, 10, 0, .78));
    // Balustrade with urns, and a curved gable around a shell window over the middle
    const crest = (x) => { const a = Math.abs(x); return a < 1.05 ? 10.72 + Math.sqrt(1.1025 - a * a) * .98 : a < 2.5 ? 10.72 - .42 * Math.sin((a - 1.05) / 1.45 * PI / 2) : 10.3 - .24 * THREE.MathUtils.smoothstep(a, 2.5, 3.1); }, ridge = Array.from({ length: 61 }, (_, i) => { const x = 3.4 * Math.sin((i / 30 - 1) * PI / 2); return [x, crest(x), .62]; });
    b.add(stone, kit.sheet(60, 3, (u, v) => { const [x, y] = ridge[Math.round(u * 60)]; return [x, lerp(9.98, y, v), .62]; }, [6.8, 1.6])).add(mat.honey, kit.sweep([[-.05, 0], [-.03, .05], [0, .09], [.06, .09], [.1, .06], [.1, -.3]], ridge), kit.ring(0, 0, 0, .52, .06, 40, false).translate(0, 10.92, .64)).add(mat.shell, new THREE.CircleGeometry(.5, 32).translate(0, 10.92, .635)).add(mat.rosewood, ...[0, 1, 2, 3].map((i) => kit.box(-.5, .5, -.014, .014, -.01, .03).rotateZ(i * PI / 4).translate(0, 10.92, .64)));
    b.add(mat.honey, ...both((s) => kit.tube(Array.from({ length: 22 }, (_, i) => { const a = i * .42, q = .34 * (1 - i / 25); return [s * (2.75 - Math.cos(a) * q), 10.36 + Math.sin(a) * q * .8, .66]; }), .045, 28, 5)));
    const finial = kit.lathe(0, 0, 0, [[.12, 0], [.07, .06], [.17, .2], [.18, .3], [.08, .38], [.05, .44], [.07, .5], [0, .66]], 14), baluster = kit.batch().add(mat.ivory, kit.lathe(0, 0, 0, [[.05, 0], [.035, .06], [.07, .2], [.03, .38], [.05, .46]], 5)), balusters = []; b.add(mat.honey, finial.clone().scale(.8, .7, .8).translate(0, 11.8, .6));
    for (const s of [-1, 1]) for (const [i, x] of [3.55, 6.125, 8.575, 11.025, 12.35].entries()) {
        b.add(mat.ivory, kit.box(s * x - .16, s * x + .16, 10, 10.72, .34, .66), kit.box(s * x - .2, s * x + .2, 10.72, 10.78, .3, .7)).add(mat.honey, finial.clone().translate(s * x, 10.78, .5)); if (!i) continue;
        const from = [3.55, 6.125, 8.575, 11.025][i - 1] + .16, to = x - .16, m = Math.round((to - from) / .24); b.add(mat.ivory, ...[[10, 10.08], [10.54, 10.66]].map(([y0, y1]) => kit.box(...(s < 0 ? [-to, -from] : [from, to]), y0, y1, .4, .6))); for (let k = 0; k < m; k++) balusters.push(at(s * lerp(from, to, (k + .5) / m), 10.08, .5));
    }
    b.put(baluster, ...balusters); roof(-12.7, 12.7, 10.2, 16.6, .1, -6, 5);
    for (const s of [-1, 1]) { // glass doors, folded back
        const door = kit.batch().add(mat.brass, kit.frame(0, 1.5, .02, 2.72, 0, [[-.07, -.02], [-.07, .02], [0, .02], [0, -.02]]), kit.box(.1, 1.4, 1, 1.04, -.02, .02), kit.cylinder(1.3, 1.1, 1.5, .05, .014)).add(mat.glass, kit.box(.06, 1.44, .08, 2.66, -.004, .004)); b.put(door, at(s * 1.64, 0, -.1, s < 0 ? PI / 2 - .12 : PI / 2 + .12));
    }
    // Light on the walls: a lantern on an arm over every column and on every second pilaster, washers hidden on the cornices
    const roundel = kit.batch().add(mat.azulejo, new THREE.CircleGeometry(.24, 24)).add(mat.honey, kit.ring(0, 0, .01, .26, .035, 24, false)), arms = posts.map((x) => at(x, 3.42, front, 0, 1.35)); b.put(roundel, ...posts.map((x) => at(x, 4.36, front + .012)));
    posts.forEach((x) => { lamp(x, 3.7, front + .75, 1.5, 4); glow.light(x, 3.75, front + .02, 2.1, 2, .3, undefined, 'z'); });
    piers.forEach((x, i) => { lamp(x, 7.05, 1.15, 1.5, 3.6, 0xffc58a); lamp(x, 9.1, 1.2, .7, 3); if (i % 2) { arms.push(at(x, 8.3, .4, 0, 1.1)); lamp(x, 8.45, 1, .7, 3); glow.light(x, 8.3, .425, 1.7, 2.3, .28, undefined, 'z'); } }); b.put(kit.batch().add(mat.brass, kit.box(-.05, .05, -.2, .2, 0, .025), kit.tube([[0, -.12, .02], [0, -.17, .12], [0, -.05, .22], [0, .12, .24], [0, .13, .24]], .011, 10, 4)).put(D.lantern(kit), at(0, .13, .24, 0, .62)), ...arms);
    for (const x of [-1.7, 1.7]) lamp(x, 10.2, 1.7, 1.5, 3.5, 0xffc58a); for (const x of [-10, -7.3, -4.8, 4.8, 7.3, 10]) lamp(x, 10.3, 1.5, .8, 3, 0xffc58a); for (let x = -10.5; x < 11; x += 3) lamp(x, 12.6, .6, 3, 6, 0xffb878);
    // Room wing behind, eight floors of loggias: some lit, some asleep
    const floors = 8, cols = 15, wx = 12, wz = -42, eaves = floors * 3.3 + 6.5, wing = kit.batch(), facade = kit.batch(), room = kit.batch(), plate = (x0, x1, y0, y1, z) => kit.sheet(1, 1, (u, v) => [lerp(x0, x1, u), lerp(y0, y1, v), z]), curve = D.archPath(1.72, 1.25, { n: 10, legs: false }), cells = [];
    wing.add(stone, kit.box(wx, wx + cols * 4, 0, eaves, wz - 12, wz, 4), ...both((s) => kit.box(s < 0 ? wx - .4 : wx + cols * 4 - .4, s < 0 ? wx + .4 : wx + cols * 4 + .4, 0, eaves, wz, wz + 1.7, 4)), kit.box(wx, wx + cols * 4, 5.2, 5.6, wz, wz + 1.7, 4), D.rail(kit, wx - .4, wx + cols * 4 + .4, eaves, wz + 1.6, D.CROWN.map(([up, out]) => [up * 2, out * 3]))); roof(wx - 1.5, wx + cols * 4 + 1.5, eaves, eaves + 5.5, wz + 2.4, wz - 6, 6);
    facade.add(stone, plate(-2, 2, -.3, 0, 1.55), kit.box(-2.24, -1.76, 0, 3, 1, 1.5, 9), kit.sheet(10, 1, (u, v) => { const [x, y] = curve[Math.round(u * 10)]; return [x, lerp(y, 3, v), 1.45]; }, [3.4, 1]), kit.box(-1.8, 1.8, .84, .98, 1.22, 1.48, 9), plate(-1.8, 1.8, 0, .14, 1.42), ...[-1.5, -1, -.5, 0, .5, 1, 1.5].map((x) => plate(x - .1, x + .1, .14, .84, 1.4)));
    room.add(stone, kit.sheet(10, 1, (u, v) => { const [x, y] = curve[Math.round(u * 10)]; return [x, y, v * 1.45]; }), plate(-2, 2, 0, 3, .02));
    for (let j = 0; j < floors; j++) for (let i = 0; i < cols; i++) cells.push([wx + i * 4 + 2, 5.9 + j * 3.3]); const shine = cells.map(() => r() < .3 ? .1 : rnd(.45, .9)), tone = shine.map((k) => k < .2 ? new THREE.Color(0x8f86c8) : new THREE.Color(0xff9a4a).lerp(new THREE.Color(0xffd6a0), r())), places = cells.map(([x, y]) => at(x, y, wz));
    const pane = kit.batch().add(kit.material('window', { color: 0xffffff, roughness: .4, emissive: 0xffffff, backlit: true }), ...both((s) => kit.sheet(1, 1, (u, v) => [s * .46 + (u - .5) * .82, lerp(.05, 1.72, v), .06])), kit.sheet(10, 1, (u, v) => { const [x, y] = D.archPath(.87, 1.8, { n: 10, legs: false })[Math.round(u * 10)]; return [x, lerp(1.8, y, v), .06]; })), night = kit.material('window'), house = new THREE.Group();
    const rooms = room.scatter(places, { cast: false, reflect: false }); kit.bake(rooms, { lights: cells.map(([x, y], i) => ({ at: [x, y + 2.1, wz + .7], power: .06 + .3 * shine[i], range: 2.8, color: 0xffb673 })), ambient, env: .25 });
    house.add(rooms, wing.build({ cast: false }), facade.scatter(places, { cast: false, reflect: false }), pane.scatter(places, { cast: false, reflect: true, tint: (i) => tone[i].clone().multiplyScalar(shine[i]) })); garden.add(house);
    kit.bake(house, { lights: Array.from({ length: 16 }, (_, i) => [[eaves - 1, 5, 9], [17, 6, 13], [3.2, 7, 14]].map(([y, power, range]) => ({ at: [wx + i * 4, y, wz + 3.6], power, range, color: 0xffc58a }))).flat(), ambient, env: .25 });
    // Lanterns: one in every porch arch, pairs along the walk
    for (let i = 0; i < n; i++) { const x = -half + (i + .5) * w; hang.push(at(x, 3.95, z, 0, 1.5), at(x, 4.1, 2.3, 0, 1.2)); cords.push(at(x, 3.95, z, 0, [1.5, .3, 1.5]), at(x, 4.1, 2.3, 0, [1.5, .7, 1.5])); lamp(x, 3.3, z, 2.6, 8); lamp(x, 3.5, 2.3, 2, 7); glow.light(x, .015, z - .3, 4, 4.4, .24); }
    const post = kit.batch().add(mat.honey, kit.box(-.14, .14, 0, .5, -.14, .14), kit.box(-.18, .18, .5, .55, -.18, .18)).put(D.lantern(kit, 'drum'), at(0, 1.2, 0, 0, 1.15)), walk = [];
    for (const pz of rows) for (const s of [-1, 1]) { walk.push(at(s * 2.08, .02, pz)); lamp(s * 2.08, .95, pz, 1.1, 5); glow.light(s * 1.4, .014, pz, 2.8, 2.8, .34); }
    for (const s of [-1, 1]) { b.add(mat.honey, kit.box(s * 2.75 - .3, s * 2.75 + .3, -.1, 1.5, 23.5, 24.1), kit.box(s * 2.75 - .37, s * 2.75 + .37, 1.5, 1.6, 23.43, 24.17), kit.box(s * 2.75 - .36, s * 2.75 + .36, 0, .2, 23.44, 24.16)); walk.push(at(s * 2.75, 1.08, 23.8, 0, 1)); lamp(s * 2.75, 2, 23.2, 2, 6); lamp(s * 2.75, 1.6, 24.8, 1.6, 6); glow.light(s * 2.4, .014, 23.4, 4, 4, .3); }
    group.add(post.scatter(walk, { cast: false }), D.lantern(kit, 'onion', true).scatter(hang, { cast: false }), kit.batch().add(mat.bronze, kit.cylinder(0, 0, 1, 0, .004, .004, 4)).scatter(cords, { cast: false }));
    const stars = []; for (let i = 0; i < 14; i++) stars.push(at(rnd(-8.4, 8.4), rnd(3.9, 4.5), rnd(.9, 3.4), i, rnd(.9, 1.5))); group.add(D.lantern(kit, 'star').scatter(stars, { cast: false }));
    // Palms with a light at the foot and one in the crown. Those at the far end of the drive close the view from the front doors, so they stay when the garden is hidden
    const trees = kit.batch(), far = kit.batch(), bark = kit.material('trunk', { color: 0x7d6a58, roughness: .95 }), kinds = [51, 52, 53, 54, 55, 56].map((seed, i) => palm(kit, seed, i < 3 ? 14 : 11, bark)); // the last three: lighter, for further away
    kinds.forEach((kind) => kind.parts.get(mat.leaf).forEach((g) => { const c = g.attributes.color; for (let i = 0; i < c.count * 3; i++) c.array[i] *= 1.7; })); // fresher than those on the beach
    const grove = (into, spots, near, towards) => spots.forEach(([x, pz, s], i) => {
        const kind = kinds[i % 3 + (i < near ? 0 : 3)], m = at(x, -.1, pz, i * 2.3, s), crown = kind.parts.get(bark).at(-1); into.put(kind, m);
        crown.computeBoundingBox(); const top = crown.boundingBox.getCenter(V()).applyMatrix4(m); lamp(top.x, top.y + 1.5, top.z + towards, 7, 7, 0xffb878); lamp(x + .8, 1.7, pz + towards * 1.3, 1.8, 5, 0xffb878); lamp(lerp(x, top.x, .4) + .7, 3, pz + towards, 1.6, 4, 0xffb878); glow.light(x, -.07, pz, 3.4, 3.4, .5);
    });
    grove(trees, [[-12.7, 5.6, 1.15], [12.7, 5.4, 1.2], [-13.7, 10.7, 1.25], [13.6, 10.4, 1.15], [-12.5, 16, 1.1], [12.5, 15.6, 1.25], [-17, 1, 1.3], [17, 0, 1.3], [-19, 8, 1.4], [20, 7, 1.2], [-24, -4, 1.4], [25, -5, 1.4], [-30, 3, 1.5], [30, 4, 1.5]], 8, .9);
    grove(far, [[-9, 27, 1.3], [-4.8, 31.5, 1.45], [.5, 34, 1.35], [5, 31, 1.4], [9.5, 26.5, 1.3], [-14, 24, 1.25]], 6, -.9);
    // Borders beside the pools, low in front and high behind: clipped hedge, flowering shrubs, ferns, arecas, bananas, travellers' palms, and a tall hedge that hides the horizon
    const hedges = [], shrubs = [], ferns = [], arecas = [], bananas = [], urns = [], bloom = [0xd8395c, 0xfff3ea, 0xff7d5a, 0xe23c8a, 0xffc04a], hue = [];
    const flower = (x, y, pz, s, k) => { shrubs.push(at(x, y, pz, r() * 6, s)); hue.push(bloom[k % 5]); };
    for (const s of [-1, 1]) {
        for (let i = 0; i < 14; i++) hedges.push(at(s * 11.3, -.09, 6.3 + i * 1.19, PI / 2)); for (let i = 0; i < 8; i++) { hedges.push(at(s * 16.6, -.09, 23.3 - i * 3.5, PI / 2, [3, 3, 2])); lamp(s * 15.2, 1.3, 23.3 - i * 3.5, 1.5, 3.5); } for (let i = 0; i < 3; i++) hedges.push(at(s * (13.6 + i * 1.19), -.09, 3.3));
        for (let i = 0; i < 15; i++) flower(s * (12.05 + rnd(-.1, .1)), -.12, 5.7 + i * 1.18, rnd(.85, 1.25), i / 3 | 0); for (let i = 0; i < 7; i++) flower(s * rnd(13.1, 13.7), -.1, 6.4 + i * 2.5, rnd(1.4, 1.9), i + 1);
        for (let i = 0; i < 8; i++) { (i % 2 ? arecas : bananas).push(at(s * rnd(13.8, 15.2), -.1, 5 + i * 2.35, r() * 6, rnd(.95, 1.3))); ferns.push(at(s * rnd(12.6, 13.2), -.05, 6.9 + i * 2.2, r() * 6, rnd(.8, 1.1))); }
        trees.put(D.travellersPalm(kit, { height: 4.2, leaves: 10 }), ...[[14.9, 8.2], [14.6, 13.4], [15, 19]].map(([x, pz]) => at(s * x, -.1, pz, s * -.7, rnd(.9, 1.15)))); for (const pz of [8.2, 13.4, 19]) { lamp(s * 13.6, 3.6, pz + .8, 3.5, 4.5, 0xffc58a); lamp(s * 13.2, 1.7, pz, 1.6, 3.5); }
        for (let i = 0; i < 6; i++) { const pz = 7 + i * 2.9; b.add(mat.brass, kit.cylinder(s * 10.7, .02, .42, pz, .018), kit.lathe(s * 10.7, .4, pz, [[.13, 0], [.11, .05], [.03, .09], [0, .1]], 14)).add(mat.lamp, kit.cylinder(s * 10.7, .37, .4, pz, .045, .06, 10)); lamp(s * 10.75, .5, pz, .9, 3.2); glow.light(s * 10.8, .03, pz, 1.8, 1.8, .5); }
        urns.push([s * 3.6, 0, 4.95], [s * 7.2, 0, 4.95], [s * 10.7, .02, 5.4], [s * 10.7, .02, 23.2]); for (const x of [3.75, 7.95]) { b.put(D.urn(kit, { height: .6, radius: .36 }), at(s * x, 0, 1)); arecas.push(at(s * x, .5, 1, x, .72)); lamp(s * x, .9, 1.9, .8, 2.5); }
    }
    b.put(D.urn(kit), ...urns.map(([x, y, pz]) => at(x, y, pz))); urns.forEach(([x, y, pz], i) => { flower(x, y + .78, pz, .8, i & 1 ? 3 : 1); lamp(x, 1.5, pz + .9, .8, 2.6); });
    garden.add(D.hedge(kit).scatter(hedges, { cast: false }), D.shrub(kit).scatter(shrubs, { cast: false, tinted: mat.petal, tint: (i) => hue[i] }), D.fern(kit).scatter(ferns, { cast: false }), D.areca(kit, { height: 2.2, fronds: 11 }).scatter(arecas, { cast: false }), D.bananaPlant(kit, { height: 2.2, leaves: 8 }).scatter(bananas, { cast: false }), trees.build({ cast: false, reflect: true }));
    // The end of the drive: hedges beside the gate and a round bed in the middle
    far.put(D.hedge(kit), ...both((s) => Array.from({ length: 9 }, (_, i) => at(s * (3.9 + i * 1.5), -.09, 24.2, 0, [1.27, 3, 1.4])))).put(D.shrub(kit), ...both((s) => [0, 1, 2, 3, 4, 5].map((i) => at(s * (8 + i * 1.3), -.1, 25.4 + (i % 2) * .5, i, 1.8))), ...Array.from({ length: 8 }, (_, i) => at(Math.cos(i * PI / 4) * .95, .42, 27.4 + Math.sin(i * PI / 4) * .95, i, 1)));
    b.add(mat.honey, kit.lathe(0, 0, 27.4, [[1.75, 0], [1.75, .08], [1.62, .12], [1.62, .42], [1.72, .46], [1.72, .54], [1.5, .54], [1.5, .4]], 40)).add(mat.soil, kit.cylinder(0, .38, .42, 27.4, 1.5)).put(D.urn(kit, { height: 1.3, radius: .5, mat: mat.honey }), at(0, .4, 27.4)); far.put(D.areca(kit, { height: 2, fronds: 11 }), at(0, 1.6, 27.4)).put(D.travellersPalm(kit, { height: 4.6, leaves: 10 }), ...both((s) => at(s * 12.4, -.1, 25.6, PI + s * .4))); for (const s of [-1, 1]) lamp(s * 12, 3.4, 24.4, 3.5, 4.5, 0xffc58a); for (let i = 0; i < 4; i++) lamp(Math.cos(i * PI / 2) * 2.4, .9, 27.4 + Math.sin(i * PI / 2) * 2.4, 2, 4.5);
    group.add(far.build({ cast: false }));
    // Bougainvillea: down the outer columns and in from the corners, thinning out
    const sprays = [], drape = (x, y, pz, long, fall, count) => both((s) => Array.from({ length: count }, () => { const t = r() ** 1.5; sprays.push(at(s * (x - t * long), y - r() * (.25 + fall * (1 - t) ** 3), pz + r() * .3, rnd(-.6, .6), rnd(.7, 1.3) * (1 - t * .3))); }));
    drape(9.6, 5.35, 4.9, 4.4, 2.6, 30); drape(12.6, 10.75, .72, 3.6, 2.2, 16); garden.add(D.bougainvillea(kit).scatter(sprays, { cast: false, tint: () => [0xffffff, 0xffd0e4, 0xffb0c0][r() * 3 | 0] }));
    // Pools: a stone fountain on the axis of each, lotus and floating candles near the walk
    const lilies = [], flames = []; for (const s of [-1, 1]) {
        b.put(D.fountain(kit), at(s * 6.35, -.08, 7.5)); lamp(s * 6.35, 2.2, 8.8, 1.4, 3.5); lamp(s * 6.35, .25, 8.9, 1, 3); glow.light(s * 6.35, .66, 7.5, 1.9, 1.9, .7); glow.light(s * 6.35, 1.18, 7.5, .8, .8, .7); glow.light(s * 6.35, -.04, 7.9, 4, 3.6, .3);
        for (let i = 0; i < 15; i++) { const [x, pz] = i < 11 ? [rnd(2.7, 3.5) + (i % 3 ? 0 : .5), 6.3 + i * 1.5 + rnd(-.4, .4)] : [rnd(9.3, 10.1), 7 + (i - 11) * 4.4 + r()]; lilies.push(at(s * x, -.045, pz, r() * 6, rnd(.8, 1.35))); if (i % 2) { const [fx, fz] = [s * (x + .5), pz + .6]; flames.push(at(fx, -.045, fz, 0, 1.7)); glow.light(fx, -.042, fz, 1.1, 1.1, .5); } }
    }
    garden.add(D.lotus(kit).scatter(lilies, { cast: false }), D.candle(kit, .07).scatter(flames, { cast: false }));
    for (const x of [-9.975, -5.925, 5.925, 9.975]) lamp(x, 1.4, 1.6, 1.4, 5);
    const flies = D.fireflies(kit, both((s) => Array.from({ length: 70 }, (_, i) => [s * (i % 5 ? rnd(10.6, 15.5) : rnd(3, 10)), rnd(.5, i % 5 ? 2.8 : 1.3), rnd(4.5, 23)]))); garden.add(flies);
    garden.name = 'garden'; garden.userData.update = (t) => { flies.material.uniforms.time.value = t; night.emissiveIntensity = kit.lampLight.value; }; group.add(b.build({ cast: false }), glow.build(), garden);
    // Brass and gilding live on what they mirror, leaves, lawn and tiles lie open to the sky: they see more of it than the walls do
    group.updateMatrixWorld(true); const open = new Set([mat.leaf, mat.petal, mat.roof, mat.lawn, bark]); group.traverse((o) => { if (o.material?.metalness === 1 || open.has(o.material)) kit.bake(o, { lights, ambient, env: .85 }); }); kit.bake(group, { lights, ambient, env: .25 });
    return group;
}
