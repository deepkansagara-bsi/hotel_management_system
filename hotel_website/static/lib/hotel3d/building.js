// The resort as a live building, generated from the hotel's own floors and rooms: one bay per room, floors stacked to the
// real count, a colour per room type. A floor slides out and opens into a furnished cut-away plan with room numbers.
import { THREE, createStage, can3D } from './kit.js';
import { mergeGeometries } from '../three/BufferGeometryUtils.js';
import { buildBay, createDaylight, palm } from './bay.js';
import { areca, bananaPlant, travellersPalm } from './decor.js';

export { can3D };
const { MathUtils: M, Color } = THREE;

const STOREY = 3.7, GROUND = 4.8, DEPTH = 11.6, LIFT = 46, PIER = .5, PARAPET = 1.6, CUT = .3;
// The opened floor: a furnished plan floating over the dimmed grounds. Metres: room width and depth, balcony, corridor, terrace edge, wall thickness and height, height and place over the grounds.
const PLAN = { B: 5, D: 6, BAL: 1, COR: 3.4, EDGE: .5, TH: .3, WALL: 1.2, Y: 12, Z: 7 };
const GOLD = new Color(1.5, 1.05, .5), WARM = new Color(1.12, .76, .4), SLATE = new Color(.07, .08, .2);
const NOON = { hills: new Color(0x4f8272), haze: new Color(0xb9d8ee), sun: new Color(0xfff1da) };
const calm = () => matchMedia('(prefers-reduced-motion: reduce)').matches;

// ------------------------------------------------------------------ geometry helpers
/** Box from ranges; UVs in metres so textures keep their scale. */
function box(x0, x1, y0, y1, z0, z1) {
    const w = x1 - x0, h = y1 - y0, d = z1 - z0, g = new THREE.BoxGeometry(w, h, d), uv = g.attributes.uv, span = [[d, h], [d, h], [w, d], [w, d], [w, h], [w, h]];
    for (let i = 0; i < 24; i++) { const [u, v] = span[i >> 2]; uv.setXY(i, uv.getX(i) * u, uv.getY(i) * v); }
    return g.translate((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2);
}
const arch = (w, h, y = 0, shape = new THREE.Shape()) => {
    const r = w / 2;
    shape.moveTo(-r, y); shape.lineTo(r, y); shape.lineTo(r, y + h - r); shape.absarc(0, y + h - r, r, 0, Math.PI, false); shape.lineTo(-r, y);
    return shape;
};
const extrude = (shape, depth) => new THREE.ExtrudeGeometry(shape, { depth, bevelEnabled: false, curveSegments: 10 });
const rand = (seed) => () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
const paintGeometry = (geometry, color, size = 3, alpha = 1) => {
    const count = geometry.attributes.position.count, data = new Float32Array(count * size);
    for (let i = 0; i < count; i++) { data[i * size] = color.r; data[i * size + 1] = color.g; data[i * size + 2] = color.b; if (size === 4) data[i * size + 3] = alpha; }
    return geometry.setAttribute('color', new THREE.BufferAttribute(data, size));
};

/** Collects geometry per material and merges it into few meshes. Tags remember where a room's parts are, to recolour them. */
function collector() {
    const lists = new Map();
    const api = {
        add(mat, ...items) {
            const tag = typeof items.at(-1) === 'string' ? items.pop() : undefined;
            for (const geometry of items) {
                const g = geometry.index ? geometry.toNonIndexed() : geometry;
                if (g !== geometry) geometry.dispose();
                for (const name of Object.keys(g.attributes)) if (!['position', 'normal', 'uv', 'color'].includes(name)) g.deleteAttribute(name);
                const count = g.attributes.position.count;
                if (!g.attributes.uv) g.setAttribute('uv', new THREE.BufferAttribute(new Float32Array(count * 2), 2));
                if (mat.vertexColors && !g.attributes.color) paintGeometry(g, new Color(1, 1, 1));
                const entry = lists.get(mat) || lists.set(mat, { geos: [], count: 0, tags: {} }).get(mat);
                if (tag !== undefined) (entry.tags[tag] ??= []).push([entry.count, count]);
                entry.count += count; entry.geos.push(g);
            }
            return api;
        },
        build({ shadows = true } = {}) {
            const group = new THREE.Group(), parts = new Map();
            for (const [mat, entry] of lists) {
                const mesh = new THREE.Mesh(mergeGeometries(entry.geos), mat);
                entry.geos.forEach((g) => g.dispose());
                const lit = mat.isMeshStandardMaterial;
                mesh.castShadow = shadows && lit; mesh.receiveShadow = shadows && lit;
                group.add(mesh); parts.set(mat, { mesh, tags: entry.tags });
            }
            return { group, parts };
        },
    };
    return api;
}
function recolour(part, tag, color, alpha) {
    const attribute = part?.mesh.geometry.attributes.color;
    if (!attribute) return;
    for (const [start, count] of part.tags[tag] || []) {
        for (let i = start; i < start + count; i++) { attribute.setXYZ(i, color.r, color.g, color.b); if (attribute.itemSize === 4) attribute.setW(i, alpha); }
    }
    attribute.needsUpdate = true;
}
function canvasTexture(draw, size = 256, { w = size, h = size, srgb = true } = {}) {
    const canvas = Object.assign(document.createElement('canvas'), { width: w, height: h });
    draw(canvas.getContext('2d'), w, h);
    const map = new THREE.CanvasTexture(canvas);
    map.wrapS = map.wrapT = THREE.RepeatWrapping; map.anisotropy = 4;
    if (srgb) map.colorSpace = THREE.SRGBColorSpace;
    return map;
}

// ------------------------------------------------------------------ materials
function makeMaterials() {
    const std = (options) => new THREE.MeshStandardMaterial(options), r = rand(5);
    const tiles = canvasTexture((g, s) => {
        g.fillStyle = '#c9623f'; g.fillRect(0, 0, s, s);
        for (let row = 0; row < 8; row++) for (let col = -1; col < 5; col++) {
            const x = col * 64 + (row % 2) * 32, y = row * 32, shade = 150 + r() * 70, fill = g.createLinearGradient(0, y, 0, y + 32);
            fill.addColorStop(0, `rgb(${shade * .78},${shade * .34},${shade * .2})`); fill.addColorStop(1, `rgb(${shade},${shade * .46},${shade * .3})`);
            g.fillStyle = fill; g.beginPath(); g.moveTo(x, y); g.lineTo(x + 64, y); g.lineTo(x + 64, y + 22); g.arc(x + 32, y + 22, 32, 0, Math.PI); g.fill();
            g.strokeStyle = 'rgba(40,10,5,.45)'; g.lineWidth = 2; g.stroke();
        }
    });
    const plaster = canvasTexture((g, s) => {
        g.fillStyle = '#f7efe4'; g.fillRect(0, 0, s, s);
        for (let n = 0; n < 1400; n++) { g.fillStyle = `rgba(${r() < .5 ? '120,90,60' : '255,255,255'},${r() * .07})`; g.fillRect(r() * s, r() * s, 1 + r() * 4, 1 + r() * 4); }
    });
    const glow = canvasTexture((g, s) => {
        const f = g.createRadialGradient(s / 2, s / 2, 0, s / 2, s / 2, s / 2);
        f.addColorStop(0, 'rgba(255,255,255,1)'); f.addColorStop(.25, 'rgba(255,255,255,.35)'); f.addColorStop(1, 'rgba(255,255,255,0)');
        g.fillStyle = f; g.fillRect(0, 0, s, s);
    }, 128);
    const planks = canvasTexture((g, s) => {
        for (let row = 0; row < 8; row++) {
            const shade = 150 + r() * 60; g.fillStyle = `rgb(${shade},${shade * .74},${shade * .5})`; g.fillRect(0, row * 32, s, 30);
            g.fillStyle = 'rgba(40,20,5,.3)'; g.fillRect((row * 97) % 256, row * 32, 2, 30);
        }
    });
    const lawnMap = canvasTexture((g, s) => {
        g.fillStyle = '#244a33'; g.fillRect(0, 0, s, s);
        for (let n = 0; n < 2600; n++) { const v = r(); g.fillStyle = `rgba(${14 + v * 30},${50 + v * 50},${34 + v * 24},.55)`; g.fillRect(r() * s, r() * s, 1.5, 4 + r() * 5); }
    });
    const azulejo = canvasTexture((g, s) => {
        g.fillStyle = '#f6f2e6'; g.fillRect(0, 0, s, s);
        for (let row = 0; row < 2; row++) for (let col = 0; col < 2; col++) {
            const x = col * 128, y = row * 128, blue = (row + col) % 2 ? '#2a5fa8' : '#1d8a96';
            g.strokeStyle = 'rgba(60,70,90,.4)'; g.lineWidth = 3; g.strokeRect(x + 1.5, y + 1.5, 125, 125);
            g.fillStyle = blue;
            for (let k = 0; k < 4; k++) { g.save(); g.translate(x + 64, y + 64); g.rotate(k * Math.PI / 2); g.beginPath(); g.ellipse(0, -28, 13, 28, 0, 0, 6.3); g.fill(); g.restore(); }
            g.fillStyle = '#e9b84e'; g.beginPath(); g.arc(x + 64, y + 64, 9, 0, 6.3); g.fill();
            for (const [dx, dy] of [[10, 10], [102, 10], [10, 102], [102, 102]]) g.fillRect(x + dx, y + dy, 16, 16);
        }
    });
    const veins = canvasTexture((g, s) => {
        g.fillStyle = '#efe8dd'; g.fillRect(0, 0, s, s);
        for (let n = 0; n < 16; n++) {
            g.strokeStyle = `rgba(${r() < .3 ? '190,150,90' : '110,100,100'},${.12 + r() * .2})`; g.lineWidth = .6 + r() * 1.8; g.beginPath();
            let x = r() * s, y = 0; g.moveTo(x, y);
            for (let k = 0; k < 6; k++) { x += (r() - .5) * 70; y += s / 6; g.lineTo(x, y); }
            g.stroke();
        }
    });
    return {
        ivory: std({ color: 0xf4e9d6, roughness: .92, map: plaster }),
        brass: std({ color: 0xd4a64e, metalness: 1, roughness: .28 }),
        wall: std({ color: 0xe0987a, roughness: .9, map: plaster }),
        trim: new THREE.MeshBasicMaterial({ vertexColors: true, toneMapped: false }),
        dome: std({ color: 0x24366e, roughness: .38, metalness: .35 }),
        lawn: std({ color: 0xffffff, map: lawnMap, roughness: 1 }),
        hedge: std({ color: 0x1f4a2c, roughness: 1 }),
        glass: new THREE.MeshBasicMaterial({ vertexColors: true }),
        lamp: new THREE.MeshBasicMaterial({ color: new Color(1.8, 1.15, .5) }),
        tile: std({ color: 0xffffff, map: tiles, roughness: .78 }),
        dark: std({ color: 0x1b1630, roughness: .7 }),
        plum: std({ color: 0x714b68, roughness: .95 }),
        navy: std({ color: 0x232a78, roughness: .9 }),
        linen: std({ color: 0xfbf4ec, roughness: 1 }),
        walnut: std({ color: 0x6a3d28, roughness: .5 }),
        oak: std({ color: 0xf0dcc0, map: planks, roughness: .5 }),
        tilework: std({ color: 0xffffff, map: azulejo, roughness: .3 }),
        marble: std({ color: 0xffffff, map: veins, roughness: .2 }),
        teal: std({ color: 0x2f8f98, roughness: .15 }),
        rug: std({ vertexColors: true, roughness: 1 }),
        halo: new THREE.MeshBasicMaterial({ map: glow, vertexColors: true, transparent: true, blending: THREE.AdditiveBlending, depthWrite: false, toneMapped: false }),
        lid: new THREE.MeshBasicMaterial({ vertexColors: true, transparent: true, depthWrite: false, side: THREE.DoubleSide }),
        parquet: std({ color: 0x8a6a52, map: planks, roughness: .4 }),
        stone: std({ color: 0xcdb698, roughness: .9 }),
        deck: std({ color: 0xffffff, map: planks, roughness: .6 }),
    };
}

/** A crossed pair of glowing planes: a lantern's halo from any side. */
function halo(size, color) {
    const g = mergeGeometries([new THREE.PlaneGeometry(size, size), new THREE.PlaneGeometry(size, size).rotateY(Math.PI / 2)].map((p) => p.toNonIndexed()));
    return paintGeometry(g, color);
}
function lantern(c, m, x, y, z, scale = 1) {
    c.add(m.lamp, new THREE.CylinderGeometry(.1 * scale, .075 * scale, .3 * scale, 8).translate(x, y, z));
    c.add(m.brass, new THREE.ConeGeometry(.15 * scale, .16 * scale, 8).translate(x, y + .23 * scale, z));
    c.add(m.brass, new THREE.CylinderGeometry(.02, .02, .35, 4).translate(x, y + .5 * scale, z));
    c.add(m.brass, new THREE.SphereGeometry(.05 * scale, 6, 4).translate(x, y - .18 * scale, z));
    c.add(m.halo, halo(1.7 * scale, new Color(1, .6, .26)).translate(x, y, z));
}

// ------------------------------------------------------------------ the shells of the building
function wallShape(w, h) {
    const s = new THREE.Shape();
    s.moveTo(-w / 2, 0); s.lineTo(w / 2, 0); s.lineTo(w / 2, h); s.lineTo(-w / 2, h); s.lineTo(-w / 2, 0);
    return s;
}
/** Outer shell of a storey with rooms, in storey coordinates (y from the floor of the storey). */
function roomShell(c, m, { W, N, bay, slots, H }) {
    const winW = Math.min(1.9, bay - 1.3), winH = H - .72, pane = winH - .15;
    c.add(m.ivory, box(-W / 2 - .35, W / 2 + .35, -.3, 0, -DEPTH, .4));
    c.add(m.wall, box(-W / 2 - PIER, -W / 2, 0, H, -DEPTH, .22), box(W / 2, W / 2 + PIER, 0, H, -DEPTH, .22), box(-W / 2, W / 2, 0, H, -DEPTH, -DEPTH + .3));
    for (let i = 0; i <= N; i++) {
        const x = -W / 2 + i * bay;
        c.add(m.ivory, box(x - PIER / 2, x + PIER / 2, 0, H, -.35, .22));
        c.add(m.ivory, box(x - PIER / 2 - .07, x + PIER / 2 + .07, 0, .42, -.35, .3));
        c.add(m.brass, box(x - PIER / 2 - .04, x + PIER / 2 + .04, H - .72, H - .56, -.35, .27));
        lantern(c, m, x, H - .66, .5);
    }
    for (let i = 0; i < N; i++) {
        const cx = -W / 2 + (i + .5) * bay, room = slots[i], tag = room && `r${room.id}`, wall = wallShape(bay - PIER, H);
        wall.holes = [arch(winW, pane, .15, new THREE.Path())];
        c.add(m.wall, extrude(wall, .35).translate(cx, 0, -.35));
        const ring = arch(winW + .2, pane + .1, .1); ring.holes = [arch(winW, pane, .15, new THREE.Path())];
        c.add(m.brass, extrude(ring, .1).translate(cx, 0, -.06));
        const glass = new THREE.ShapeGeometry(arch(winW, pane, .15), 10).translate(cx, 0, -.2);
        if (room) c.add(m.glass, glass, tag); else c.add(m.glass, paintGeometry(glass, SLATE));
        c.add(m.brass, box(cx - .018, cx + .018, .15, winH, -.14, -.1), box(cx - winW / 2, cx + winW / 2, 1.55, 1.6, -.14, -.1), box(cx - winW / 2, cx + winW / 2, 2.45, 2.5, -.14, -.1));
        c.add(m.plum, box(cx - winW / 2 + .02, cx - winW / 2 + .3, .15, winH - .45, -.12, -.04), box(cx + winW / 2 - .3, cx + winW / 2 - .02, .15, winH - .45, -.12, -.04));
        if (!room) continue;
        const band = arch(winW + .5, pane + .26, .02); band.holes = [arch(winW + .26, pane + .14, .09, new THREE.Path())];
        c.add(m.trim, extrude(band, .04).translate(cx, 0, -.03), `t${room.id}`);                           // a glowing arch in the room type's colour
        c.add(m.trim, new THREE.SphereGeometry(.11, 10, 8).translate(cx, winH + .24, .1), `t${room.id}`);
        c.add(m.trim, box(cx - 1.3, cx + 1.3, .16, .2, 1.07, 1.13), `t${room.id}`);
        c.add(m.ivory, box(cx - 1.35, cx + 1.35, 0, .16, 0, 1.15), box(cx - 1.3, cx + 1.3, .2, .8, 1.0, 1.1));
        c.add(m.brass, box(cx - 1.38, cx + 1.38, .96, 1.02, .98, 1.12), box(cx - 1.38, cx - 1.32, .96, 1.02, 0, 1.12), box(cx + 1.32, cx + 1.38, .96, 1.02, 0, 1.12));
        for (let k = 0; k <= 10; k++) c.add(m.brass, box(cx - 1.27 + k * .254, cx - 1.23 + k * .254, .8, .96, 1.03, 1.07));
        for (const side of [-1, 1]) c.add(m.brass, box(cx + side * 1.34 - .02, cx + side * 1.34 + .02, .16, .96, 1.0, 1.12));
    }
}
/** A floor without rooms: tall lit arches and a porch on the axis. */
function arcadeShell(c, m, { W, N, bay, H }) {
    const aw = Math.min(bay - .8, 3.2), ah = H - .8, wall = wallShape(bay - PIER, H);
    c.add(m.ivory, box(-W / 2 - .35, W / 2 + .35, -.3, 0, -DEPTH, .4));
    c.add(m.wall, box(-W / 2 - PIER, -W / 2, 0, H, -DEPTH, .22), box(W / 2, W / 2 + PIER, 0, H, -DEPTH, .22), box(-W / 2, W / 2, 0, H, -DEPTH, -DEPTH + .3));
    for (let i = 0; i <= N; i++) {
        const x = -W / 2 + i * bay;
        c.add(m.ivory, box(x - PIER / 2, x + PIER / 2, 0, H, -.35, .3), box(x - PIER / 2 - .08, x + PIER / 2 + .08, 0, .5, -.35, .38));
        c.add(m.brass, box(x - PIER / 2 - .05, x + PIER / 2 + .05, H - .75, H - .55, -.35, .36));
        lantern(c, m, x, H - 1.1, .6, 1.2);
    }
    wall.holes = [arch(aw, ah, 0, new THREE.Path())];
    for (let i = 0; i < N; i++) {
        const cx = -W / 2 + (i + .5) * bay;
        c.add(m.wall, extrude(wall, .35).translate(cx, 0, -.35));
        const ring = arch(aw + .24, ah + .12, 0); ring.holes = [arch(aw, ah, 0, new THREE.Path())];
        c.add(m.brass, extrude(ring, .1).translate(cx, 0, -.06));
        const pane = new THREE.ShapeGeometry(arch(aw, ah, 0), 10).translate(cx, 0, -.2), p = pane.attributes.position, col = new Float32Array(p.count * 3);
        for (let k = 0; k < p.count; k++) { const lit = .45 + .75 * p.getY(k) / ah; col[k * 3] = 1.3 * lit; col[k * 3 + 1] = .85 * lit; col[k * 3 + 2] = .46 * lit; }
        c.add(m.glass, pane.setAttribute('color', new THREE.BufferAttribute(col, 3)));
        c.add(m.brass, box(cx - .02, cx + .02, 0, ah * .8, -.14, -.1), box(cx - aw / 2, cx + aw / 2, 1.1, 1.15, -.14, -.1));
        c.add(m.dark, box(cx - aw / 2 + .1, cx + aw / 2 - .1, 0, 1.1, -.16, -.12));
    }
    const px = Math.min(bay * .95, 4);
    for (const s of [-1, 1]) {
        c.add(m.ivory, new THREE.CylinderGeometry(.3, .34, H - .2, 16).translate(s * px, (H - .2) / 2, 2.3));
        c.add(m.brass, new THREE.CylinderGeometry(.42, .38, .22, 16).translate(s * px, H - .3, 2.3));
        lantern(c, m, s * px, 3.0, 2.75, 1.4);
    }
    c.add(m.ivory, box(-px - .6, px + .6, H - .22, H + .2, -.4, 3.0));
    c.add(m.brass, box(-px - .64, px + .64, H - .06, H, 2.98, 3.06), box(-px - .6, px + .6, H + .2, H + .26, -.4, 3.04));
}
/** The top of a storey: slab and cornice. It lifts away when the floor opens. */
function ceilShell(c, m, { W, H }) {
    c.add(m.ivory, box(-W / 2 - .5, W / 2 + .5, H - .3, H, -DEPTH - .1, .6), box(-W / 2 - .56, W / 2 + .56, H - .52, H - .3, -DEPTH - .1, .46));
    c.add(m.brass, box(-W / 2 - .58, W / 2 + .58, H - .34, H - .3, -DEPTH - .1, .5));
    for (let x = -W / 2 - .4; x < W / 2 + .4; x += .38) c.add(m.ivory, box(x, x + .2, H - .66, H - .52, .1, .4));
}
/** Hip roof of terracotta tiles, parapet, domes and the glow behind the name. */
function roofShell(c, m, { W, N, bay, plaque }) {
    const e = .55, w = W / 2 + e, zf = e, zb = -DEPTH - e, inset = Math.min(8, W * .28), deckH = 2.6, base = PARAPET;
    const a = [[-w, base, zf], [w, base, zf], [w, base, zb], [-w, base, zb]], t = [[-w + inset, base + deckH, zf - 3.2], [w - inset, base + deckH, zf - 3.2], [w - inset, base + deckH, zb + 3.2], [-w + inset, base + deckH, zb + 3.2]];
    const pos = [], uv = [], tri = (p, q, s, ua, ub, uc) => { pos.push(...p, ...q, ...s); uv.push(...ua, ...ub, ...uc); };
    for (let i = 0; i < 4; i++) {
        const j = (i + 1) % 4, len = Math.hypot(a[j][0] - a[i][0], a[j][2] - a[i][2]), rise = 3.2;
        tri(a[i], a[j], t[j], [0, 0], [len, 0], [len * .8, rise]); tri(a[i], t[j], t[i], [0, 0], [len * .8, rise], [len * .2, rise]);
    }
    tri(t[0], t[2], t[1], [0, 0], [1, 1], [1, 0]); tri(t[0], t[3], t[2], [0, 0], [0, 1], [1, 1]);
    const roof = new THREE.BufferGeometry();
    roof.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3)); roof.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2)); roof.computeVertexNormals();
    c.add(m.tile, roof);
    c.add(m.ivory, box(-W / 2 - .45, W / 2 + .45, 0, base, .1, .55), box(-W / 2 - .45, W / 2 + .45, 0, base, -DEPTH - .25, -DEPTH + .1), box(-W / 2 - .45, -W / 2 - .05, 0, base, -DEPTH, .55), box(W / 2 + .05, W / 2 + .45, 0, base, -DEPTH, .55));
    c.add(m.brass, box(-W / 2 - .52, W / 2 + .52, base, base + .1, -.05, .62));
    c.add(m.tile, new THREE.BoxGeometry(W + 1.4, .12, .9).rotateX(.35).translate(0, base + .32, .45));
    for (let i = 0; i <= N; i++) {
        const x = -W / 2 + i * bay;
        c.add(m.ivory, box(x - .22, x + .22, 0, base + .5, .5, .72));
        c.add(m.brass, new THREE.SphereGeometry(.17, 8, 6).translate(x, base + .68, .62));
    }
    if (plaque) {
        c.add(m.walnut, box(-plaque / 2 - .5, plaque / 2 + .5, .12, base - .1, .55, .78));
        c.add(m.brass, box(-plaque / 2 - .56, plaque / 2 + .56, .08, .16, .5, .82), box(-plaque / 2 - .56, plaque / 2 + .56, base - .14, base - .06, .5, .82), box(-plaque / 2 - .56, -plaque / 2 - .48, .08, base - .06, .5, .82), box(plaque / 2 + .48, plaque / 2 + .56, .08, base - .06, .5, .82));
    }
    const dome = (x, z, r, y) => {
        c.add(m.ivory, new THREE.CylinderGeometry(r * .98, r * 1.05, r * .7, 24).translate(x, y + r * .35, z));
        c.add(m.dome, new THREE.SphereGeometry(r, 28, 14, 0, Math.PI * 2, 0, Math.PI / 2).translate(x, y + r * .7, z));
        c.add(m.lamp, new THREE.CylinderGeometry(.16 * r, .22 * r, .55 * r, 10).translate(x, y + r * 1.95, z));
        c.add(m.brass, new THREE.ConeGeometry(.3 * r, .3 * r, 10).translate(x, y + r * 2.35, z));
        c.add(m.halo, halo(r * 4, new Color(1, .68, .3)).translate(x, y + r * 1.95, z));
        c.add(m.brass, new THREE.TorusGeometry(r * 1.02, .06, 6, 32).rotateX(Math.PI / 2).translate(x, y + r * .7, z), new THREE.CylinderGeometry(.04, .07, r * .5, 6).translate(x, y + r * 1.55, z));
        for (let k = 0; k < 8; k++) { const th = k * Math.PI / 4; c.add(m.lamp, box(-.14, .14, 0, r * .46, 0, .04).rotateY(th).translate(x + Math.sin(th) * r * 1.0, y + r * .12, z + Math.cos(th) * r * 1.0)); }
        c.add(m.halo, halo(r * 3.2, new Color(1, .6, .3)).translate(x, y + r * .8, z));
    };
    const deck = base + deckH;
    dome(0, -DEPTH / 2, Math.min(3.2, bay), deck);
    if (W > 24) for (const s of [-1, 1]) dome(s * (W / 2 - 4.2), -DEPTH / 2, 1.5, deck - .9);
}
/** The hotel's name in glowing brass, with its place under it. */
function sign(name, place, W) {
    const title = name.toUpperCase(), canvas = document.createElement('canvas'), g = canvas.getContext('2d'), font = "600 150px 'Space Grotesk', sans-serif";
    g.font = font;
    const width = Math.ceil(g.measureText(title).width) + 140, height = place ? 270 : 200;
    canvas.width = width; canvas.height = height;
    g.font = font; g.textBaseline = 'middle'; g.textAlign = 'center';
    g.shadowColor = 'rgba(255,170,70,.95)'; g.shadowBlur = 40; g.fillStyle = '#ffe2a8'; g.fillText(title, width / 2, 100);
    g.shadowBlur = 0; g.fillStyle = '#fff1d2'; g.fillText(title, width / 2, 100);
    if (place) {
        g.font = "500 64px 'Space Grotesk', sans-serif"; g.fillStyle = '#ffd6a0'; g.shadowColor = 'rgba(255,170,70,.8)'; g.shadowBlur = 20;
        g.fillText(place.toUpperCase().split('').join(' '), width / 2, 220);
    }
    const map = new THREE.CanvasTexture(canvas);
    map.colorSpace = THREE.SRGBColorSpace; map.anisotropy = 8;
    const tall = Math.min(1.35, W * .78 * height / width), mesh = new THREE.Mesh(new THREE.PlaneGeometry(tall * width / height, tall), new THREE.MeshBasicMaterial({ map, transparent: true, toneMapped: false, depthWrite: false }));
    mesh.position.set(0, PARAPET * .55, .84); mesh.renderOrder = 2;
    return mesh;
}

// ------------------------------------------------------------------ the furnished plan of a floor
const bedWidths = (type) => ({ single: [1.0], double: [1.45], queen: [1.65], king: [1.95], twin: [1.0, 1.0] }[type.bed_type] || [1.65]);
/** Rooms of a floor in two rows facing a corridor (one row for three or fewer). Each room has its own frame: x across, z from the
 *  corridor wall to the balcony; the far row is turned round. Only the layout is drawn: numbers, types and states are the hotel's. */
function planCells(shown) {
    const { B, D, BAL, COR, EDGE, TH } = PLAN, n = shown.length, rows = n > 3 ? 2 : 1, cols = Math.ceil(n / rows), Wp = cols * B, reach = D + TH + BAL + EDGE;
    const cells = shown.map((room, i) => {
        const row = rows === 2 && i >= cols ? 1 : 0, col = row ? i - cols : i, x0 = -Wp / 2 + col * B;
        return {
            room, row, x0, x1: x0 + B, z0: row ? -COR / 2 - D : COR / 2, z1: row ? -COR / 2 : COR / 2 + D, last: col === (row ? n - cols : Math.min(cols, n)) - 1,
            turn: row ? new THREE.Matrix4().makeRotationY(Math.PI).setPosition(x0 + B, 0, -COR / 2) : new THREE.Matrix4().makeTranslation(x0, 0, COR / 2),
        };
    });
    return { cells, Wp, rows, zMin: -COR / 2 - (rows === 2 ? reach : EDGE + TH), zMax: COR / 2 + reach };
}
/** What a room is furnished and floored like, from its own data: suite, family, deluxe or standard. */
const roomKind = (type) => type.rank > .66 ? 'suite' : (type.bed_type === 'twin' || type.adults >= 4) ? 'family' : type.rank > .3 ? 'deluxe' : 'standard';

/** The furnished plan: terrace, corridor, and per room thick walls, a floor of its kind, bed, rug, bath, lamps and balcony. */
function planShell(c, m, { cells, Wp, rows, zMin, zMax, typeOf }) {
    const { B, D, BAL, COR, EDGE, TH, WALL } = PLAN, half = Wp / 2, navy = new Color(.1, .1, .3), warm = new Color(.9, .6, .3);
    c.add(m.stone, box(-half - EDGE, half + EDGE, -.7, 0, zMin, zMax));
    c.add(m.brass, box(-half - EDGE - .03, half + EDGE + .03, -.14, -.02, zMin - .03, zMax + .03));
    c.add(m.marble, box(-half, half, 0, .03, -COR / 2, COR / 2));
    c.add(m.rug, paintGeometry(box(-half + .4, half - .4, .03, .05, -.55, .55), navy));
    c.add(m.brass, box(-half + .4, half - .4, .05, .06, -.58, -.55), box(-half + .4, half - .4, .05, .06, .55, .58));
    c.add(m.ivory, box(-half - TH, -half, 0, WALL, -COR / 2 - TH, COR / 2 + TH), box(half, half + TH, 0, WALL, -COR / 2 - TH, COR / 2 + TH));
    if (rows === 1) c.add(m.ivory, box(-half - TH, half + TH, 0, WALL, -COR / 2 - TH, -COR / 2));
    for (let x = -half + 3.6; x < half; x += 7.2) lantern(c, m, x, 1.1, 0, 1.1);
    for (const cell of cells) {
        const { room } = cell, type = typeOf(room), tone = new Color(type.color), kind = roomKind(type), id = room.id, front = D + TH;
        const A = (mat, ...items) => { const tag = typeof items.at(-1) === 'string' ? items.pop() : undefined; items.forEach((g) => c.add(mat, g.applyMatrix4(cell.turn), ...(tag ? [tag] : []))); };
        const X = B / 2;
        // floor of its kind, walls with their brass caps, the door to the corridor and the way out to the balcony
        A({ suite: m.marble, family: m.tilework, deluxe: m.parquet, standard: m.oak }[kind], box(0, B, 0, .03, 0, D));
        if (kind === 'suite') A(m.brass, box(.35, B - .35, .03, .045, .35, .39), box(.35, B - .35, .03, .045, D - .39, D - .35), box(.35, .39, .03, .045, .35, D - .35), box(B - .39, B - .35, .03, .045, .35, D - .35));
        A(m.ivory, box(-TH / 2, TH / 2, 0, WALL, -TH, front), box(TH / 2, 2.5, 0, WALL, -TH, 0), box(3.5, B - TH / 2, 0, WALL, -TH, 0), box(TH / 2, .9, 0, WALL, D, front), box(B - .9, B - TH / 2, 0, WALL, D, front));
        if (cell.last) A(m.ivory, box(B - TH / 2, B + TH / 2, 0, WALL, -TH, front));
        A(m.brass, box(2.46, 2.54, 0, WALL + .03, -TH - .02, .02), box(3.46, 3.54, 0, WALL + .03, -TH - .02, .02), box(.86, .94, 0, WALL + .03, D - .02, front + .02), box(B - .94, B - .86, 0, WALL + .03, D - .02, front + .02));
        A(m.walnut, box(3.5, 3.56, 0, WALL - .1, 0, 1.0));
        // balcony: deck, brass rail, bistro table and two chairs
        const out = front + BAL, mid = front + BAL / 2;
        A(m.deck, box(.3, B - .3, 0, .04, front, out));
        A(m.brass, box(.26, B - .26, .92, .98, out - .08, out), box(.26, .32, .92, .98, front, out), box(B - .32, B - .26, .92, .98, front, out));
        for (let k = 0; k <= 8; k++) A(m.brass, box(.3 + k * (B - .6) / 8 - .02, .3 + k * (B - .6) / 8 + .02, .04, .92, out - .06, out - .02));
        A(m.marble, new THREE.CylinderGeometry(.28, .28, .04, 14).translate(X, .6, mid));
        A(m.brass, new THREE.CylinderGeometry(.03, .03, .6, 6).translate(X, .3, mid));
        A(m.navy, box(X - .75, X - .4, 0, .45, mid - .2, mid + .2), box(X + .4, X + .75, 0, .45, mid - .2, mid + .2));
        // bath: marble floor, screen, tub with water, toilet, vanity and basin
        A(m.marble, box(.1, 1.8, 0, .035, .1, 2.1));
        A(m.ivory, box(.1, 1.8, 0, WALL, 2.0, 2.1), box(1.7, 1.8, 0, WALL, .9, 2.1));
        A(m.linen, box(.15, 1.65, 0, .5, .15, .85));
        A(m.teal, box(.3, 1.5, .5, .52, .27, .73));
        A(m.linen, box(.3, .75, 0, .4, 1.25, 1.75));
        A(m.walnut, box(1.05, 1.62, 0, .8, 1.3, 1.9));
        A(m.marble, new THREE.CylinderGeometry(.17, .15, .06, 14).translate(1.33, .82, 1.6));
        // wardrobe; desk and chair along the left wall, in all but the suite
        A(m.walnut, box(B - .72, B - .12, 0, 1.0, .15, 1.5));
        if (kind !== 'suite') {
            A(m.walnut, box(.12, .74, 0, .76, 2.5, 3.6));
            A(m.navy, box(.85, 1.3, 0, .5, 2.8, 3.3));
            A(m.lamp, new THREE.SphereGeometry(.09, 8, 6).translate(.35, .86, 2.75));
            A(m.halo, paintGeometry(new THREE.PlaneGeometry(1.8, 1.8).rotateX(-Math.PI / 2).translate(.6, .08, 2.75), warm), `l${id}`);
        }
        // beds with the headboard on the right wall, a rug and a throw in the room type's colour, bedside lamps
        const widths = bedWidths(type), zc = 3.45, span = widths.reduce((sum, v) => sum + v, 0) + (widths.length - 1) * .65;
        let z = zc - span / 2;
        A(m.rug, paintGeometry(box(B - 3.3, B - .15, .03, .055, zc - span / 2 - .5, zc + span / 2 + .5), tone.clone().multiplyScalar(.5).lerp(new Color(.8, .7, .6), .2)));
        for (const bw of widths) {
            const at = z + bw / 2;
            A(m.walnut, box(B - .3, B - .15, 0, 1.0, at - bw / 2 - .05, at + bw / 2 + .05), box(B - 2.45, B - .3, 0, .3, at - bw / 2, at + bw / 2));
            A(m.linen, box(B - 2.4, B - .32, .3, .58, at - bw / 2 + .03, at + bw / 2 - .03), box(B - 1.0, B - .4, .58, .76, at - bw / 2 + .12, at - .04), box(B - 1.0, B - .4, .58, .76, at + .04, at + bw / 2 - .12));
            A(m.rug, paintGeometry(box(B - 1.7, B - 2.4, .58, .63, at - bw / 2 + .03, at + bw / 2 - .03), tone.clone().multiplyScalar(.9)));
            z += bw + .65;
        }
        for (const side of [-1, 1]) {
            const zs = zc + side * (span / 2 + .38);
            A(m.walnut, box(B - .6, B - .15, 0, .5, zs - .22, zs + .22));
            A(m.lamp, new THREE.SphereGeometry(.11, 8, 6).translate(B - .38, .66, zs));
            A(m.halo, paintGeometry(new THREE.PlaneGeometry(2.1, 2.1).rotateX(-Math.PI / 2).translate(B - .8, .08, zs), warm), `l${id}`);
        }
        A(m.halo, paintGeometry(new THREE.PlaneGeometry(B - .3, D - .2).rotateX(-Math.PI / 2).translate(X, .07, D / 2), warm), `g${id}`);
        // the rest of the furniture by kind
        const armchair = (x, zz) => A(m.plum, box(x, x + .65, 0, .45, zz, zz + .65), box(x, x + .65, .45, .85, zz + .55, zz + .65));
        if (kind === 'deluxe') {
            armchair(.35, 4.65); armchair(1.85, 4.65);
            A(m.marble, new THREE.CylinderGeometry(.28, .28, .04, 16).translate(1.5, .55, 5.0));
            A(m.brass, new THREE.CylinderGeometry(.03, .03, .55, 6).translate(1.5, .27, 5.0));
        } else if (kind === 'family') {
            A(m.plum, box(.35, 2.3, 0, .45, 4.65, 5.4), box(.35, 2.3, .45, .85, 5.3, 5.4));
        } else if (kind === 'suite') {
            A(m.plum, box(.35, 2.3, 0, .45, 4.6, 5.35), box(.35, 2.3, .45, .85, 5.25, 5.35));
            A(m.lamp, box(.1, .8, 0, .75, 2.4, 3.5));
            A(m.linen, new THREE.CylinderGeometry(.5, .5, .55, 20).scale(1.55, 1, .75).translate(3.8, .28, 5.6));
            A(m.teal, new THREE.CylinderGeometry(.4, .4, .03, 20).scale(1.5, 1, .66).translate(3.8, .56, 5.6));
            for (const sz of [zc - span / 2 - .1, zc + span / 2 + .1]) A(m.brass, new THREE.CylinderGeometry(.03, .03, 1.1, 6).translate(B - 2.4, .55, sz));
        } else {
            armchair(1.85, 4.9);
        }
    }
}

// ------------------------------------------------------------------ the grounds: lawns, causeway over the lagoon, lantern paths, planting
/** Shadow-less ground around the building. The bay (bay.js) brings sky, sea, lagoon, beach and boats. */
function garden(kit, m, W, small) {
    const group = new THREE.Group(), g = collector(), r = rand(23), P = kit.at, X = W / 2 + 3;
    const plane = (x0, x1, z0, z1, y) => {
        const p = new THREE.PlaneGeometry(x1 - x0, z1 - z0).rotateX(-Math.PI / 2), uv = p.attributes.uv;
        for (let i = 0; i < uv.count; i++) uv.setXY(i, uv.getX(i) * (x1 - x0) / 9, uv.getY(i) * (z1 - z0) / 9);
        return p.translate((x0 + x1) / 2, y, (z0 + z1) / 2);
    };
    const reach = W / 2 + 120;
    g.add(m.lawn, plane(-reach, reach, -150, -.5, .1), plane(-reach, -19.6, -.5, 3.2, .1), plane(19.6, reach, -.5, 3.2, .1));
    g.add(m.stone, box(-X, X, -.3, .2, -.5, 3.2), box(-2.6, 2.6, -.6, .1, 3.2, 15.4), box(-X - 28, -X, -.3, .14, .4, 3.0), box(X, X + 28, -.3, .14, .4, 3.0));
    for (let z = 3.2; z < 15.4; z += 1.6) g.add(m.dark, box(-2.6, 2.6, .095, .105, z, z + .04));
    g.add(m.brass, box(-2.66, -2.6, .05, .14, 3.2, 15.4), box(2.6, 2.66, .05, .14, 3.2, 15.4));
    g.add(m.hedge, box(-X - 28, -X, .14, .7, 2.5, 3.2), box(X, X + 28, .14, .7, 2.5, 3.2), box(-X - 28, -X, .1, .6, -.5, .2), box(X, X + 28, .1, .6, -.5, .2));
    const post = (x, z, y = .14, scale = 1.2) => { g.add(m.brass, new THREE.CylinderGeometry(.04, .06, 1.5, 6).translate(x, y + .75, z)); lantern(g, m, x, y + 1.75, z, scale); };
    for (let z = 4.6; z < 15; z += 2.4) { post(-2.9, z, .1); post(2.9, z, .1); }
    for (let k = 0; k < 7; k++) for (const s of [-1, 1]) post(s * (X + 2 + k * 4), 1.6);
    // deck, loungers and parasols along the lagoon
    g.add(m.deck, box(-W / 2 - 4, W / 2 + 4, -.25, .05, 15.4, 20.4));
    const towels = [new Color(.85, .2, .3), new Color(.1, .55, .6), new Color(.95, .65, .25), new Color(.25, .3, .75)];
    for (let i = 0; i < 9; i++) {
        const x = (i - 4) * Math.min(4.4, W / 9), z = 17.4 + (i % 2) * .4;
        g.add(m.walnut, box(x - .4, x + .4, .05, .3, z - .9, z + .5), new THREE.BoxGeometry(.8, .08, .9).rotateX(-.9).translate(x, .5, z - .75));
        g.add(m.rug, paintGeometry(box(x - .36, x + .36, .3, .36, z - .85, z + .45), towels[i % 4].clone().lerp(new Color(1, 1, 1), .35)));
        if (i % 2) {
            g.add(m.brass, new THREE.CylinderGeometry(.03, .03, 2.4, 6).translate(x + 1.05, 1.25, z - .2));
            const cone = new THREE.ConeGeometry(1.7, .55, 14).translate(x + 1.05, 2.65, z - .2), n = cone.attributes.position.count, col = new Float32Array(n * 3);
            for (let k = 0; k < n; k++) { const c = (Math.atan2(cone.attributes.position.getZ(k) + .2 - z, cone.attributes.position.getX(k) - x - 1.05) * 2.4 | 0) % 2 ? towels[(i + 1) % 4] : new Color(1, .94, .86); col.set([c.r, c.g, c.b], k * 3); }
            g.add(m.rug, cone.setAttribute('color', new THREE.BufferAttribute(col, 3)));
        }
    }
    group.add(g.build({ shadows: false }).group);
    // planting: instanced, so each kind costs a few draw calls however many there are
    const spots = { areca: [], banana: [], traveller: [], palm: [[], [], []] };
    for (let i = 0; i < (small ? 40 : 90); i++) {
        const s = i % 2 ? 1 : -1, x = s * (W / 2 + 3 + r() * 40), z = 1.4 - r() * 38, kind = ['areca', 'banana', 'traveller'][i % 3];
        spots[kind].push(P(x, .1, z, r() * 6.28, .85 + r() * .6));
    }
    for (let i = 0; i < (small ? 12 : 26); i++) { const s = i % 2 ? 1 : -1; spots.palm[i % 3].push(P(s * (W / 2 + 4 + r() * 34), .1, -1 - r() * 26, r() * 6.28, .9 + r() * .5)); }
    for (let i = 0; i < 14; i++) { const x = -W / 2 + (i + .5) * W / 14; spots.areca.push(P(x, .2, 2.6 - (i % 2) * .5, r() * 6.28, .7)); }
    const kinds = { areca: areca(kit, { height: 1.7, seed: 2 }), banana: bananaPlant(kit, { height: 2.2 }), traveller: travellersPalm(kit, { height: 3.4 }) };
    for (const [k, batch] of Object.entries(kinds)) if (spots[k].length) group.add(batch.scatter(spots[k], { cast: false }));
    spots.palm.forEach((list, i) => list.length && group.add(palm(kit, 41 + i).scatter(list, { cast: false })));
    // the hills behind the building, with a few lights of a village
    const hills = new THREE.MeshBasicMaterial({ color: 0x140f2e });
    for (const [x, z, w, h, seed] of [[-120, -300, 380, 46, 2], [160, -330, 420, 58, 5], [0, -380, 600, 34, 7]]) {
        const shape = new THREE.Shape(); shape.moveTo(x - w / 2, -2);
        for (let k = 0; k <= 40; k++) { const u = k / 40; shape.lineTo(x - w / 2 + u * w, h * Math.sin(Math.PI * u) ** .8 * (.7 + .2 * Math.sin(u * 13 + seed) + .06 * Math.sin(u * 71 + seed))); }
        shape.lineTo(x + w / 2, -2);
        group.add(new THREE.Mesh(new THREE.ShapeGeometry(shape).translate(0, 0, z), hills));
    }
    const afterglow = canvasTexture((g, w, h) => {
        const f = g.createLinearGradient(0, h, 0, 0);
        f.addColorStop(0, 'rgba(255,150,90,.95)'); f.addColorStop(.25, 'rgba(238,96,130,.6)'); f.addColorStop(.6, 'rgba(120,60,150,.22)'); f.addColorStop(1, 'rgba(60,40,130,0)');
        g.fillStyle = f; g.fillRect(0, 0, w, h);
    }, 0, { w: 4, h: 256, srgb: true });
    afterglow.wrapS = afterglow.wrapT = THREE.ClampToEdgeWrapping;
    const glowBand = new THREE.Mesh(new THREE.PlaneGeometry(2600, 330), new THREE.MeshBasicMaterial({ map: afterglow, transparent: true, depthWrite: false, fog: false, toneMapped: false }));
    glowBand.position.set(0, 120, -395); glowBand.renderOrder = -1; group.add(glowBand);
    const lights = Array.from({ length: 90 }, () => [(r() - .5) * 460, 1 + r() * r() * 26, -296 - r() * 4]).flat();
    const village = new THREE.Points(new THREE.BufferGeometry().setAttribute('position', new THREE.Float32BufferAttribute(lights, 3)), new THREE.PointsMaterial({ color: 0xffc27a, size: 2.4, sizeAttenuation: false, toneMapped: false, transparent: true })); group.add(village);
    /** From dusk (0) to noon (1): the hills turn green, the afterglow and the village lights go out. */
    const brighten = (day) => { hills.color.set(0x140f2e).lerp(NOON.hills, day); for (const { material } of [glowBand, village]) material.opacity = 1 - day; };
    return { group, brighten };
}

/** The facade's lights shimmering in the lagoon: columns of warm light, one per bay, fading away from the building. */
function reflection(m, N, W) {
    const w = Math.min(W, 36), map = canvasTexture((g, cw, ch) => {
        for (let i = 0; i < N; i++) {
            const x = (i + .5) / N * cw, f = g.createLinearGradient(0, 0, 0, ch);
            f.addColorStop(0, 'rgba(255,170,90,.95)'); f.addColorStop(.5, 'rgba(255,150,110,.35)'); f.addColorStop(1, 'rgba(255,140,130,0)');
            g.fillStyle = f; g.fillRect(x - cw / N * .22, 0, cw / N * .44, ch);
        }
        for (let k = 0; k < 90; k++) { g.fillStyle = 'rgba(0,10,30,.55)'; g.fillRect(Math.random() * cw, Math.random() * ch, cw * .06, 2 + Math.random() * 3); }
    }, 0, { w: 1024, h: 256 });
    map.wrapS = THREE.ClampToEdgeWrapping;
    const mesh = new THREE.Mesh(new THREE.PlaneGeometry(w, 11).rotateX(-Math.PI / 2).translate(0, -.08, 8.8), new THREE.MeshBasicMaterial({ map, transparent: true, opacity: .6, blending: THREE.AdditiveBlending, depthWrite: false, toneMapped: false }));
    mesh.renderOrder = 1;
    return { mesh, update: (t) => { map.offset.x = Math.sin(t * .5) * .004; mesh.material.opacity = .5 + .08 * Math.sin(t * 1.3); } };
}

// ------------------------------------------------------------------ the building
/**
 * ``canvas``: where to draw. ``sky``: 'night' or 'day', later changed with ``setSky``. ``on``: {hover(floor, [x, y]), hoverRoom(room, [x, y]), open(floor), pick(room), back()}, floors are
 * indexes into the data. Returns {setData, setView, stats, dispose}.
 */
export function createBuilding(canvas, { name = '', place = '', sky, on = {} } = {}) {
    const m = makeMaterials(), snap = calm();
    let model = null, data = null, key = '', view = { floor: null, hover: null, hoverRoom: null, room: null, type: null }, dirty = true, active = null;
    const cam = { x: 0, y: 12, z: -6, yaw: .38, pitch: .16, dist: 80 }, goal = { ...cam }, stage = createStage(canvas, { look: false, frame });
    const { scene, camera, small } = stage, ray = new THREE.Raycaster(), pin = makePin();
    camera.far = 4000;
    const daylight = createDaylight(stage.kit, scene, sky);
    scene.fog = new THREE.FogExp2(0x7a3f78, .0032);
    scene.add(new THREE.HemisphereLight(0x6a6ac8, 0x30242e, .55));
    const key1 = new THREE.DirectionalLight(0xffbd85, 1.8); key1.position.set(-60, 26, 70);
    const fill = new THREE.DirectionalLight(0x7284ff, .6); fill.position.set(50, 40, 40);
    scene.add(key1, key1.target, fill);
    if (!small) { key1.castShadow = true; key1.shadow.mapSize.set(2048, 2048); key1.shadow.bias = -.0004; key1.shadow.normalBias = .04; }
    const backdrop = { update: () => {}, dispose: () => {} };
    // the one light: on the facade for the building, overhead and warm over the opened floor
    const sun = { mix: 0, tint: new Color(0xffe2c2), far: new THREE.Vector3(), aim: new THREE.Vector3(), near: new THREE.Vector3(-16, PLAN.Y + 46, PLAN.Z + 26), over: new THREE.Vector3(0, PLAN.Y, PLAN.Z) };
    const hoverFrame = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), new THREE.MeshBasicMaterial({ color: new Color(1.4, .9, .4), transparent: true, opacity: .16, blending: THREE.AdditiveBlending, depthWrite: false, toneMapped: false }));
    hoverFrame.visible = false; scene.add(hoverFrame);

    function makePin() {
        const g = new THREE.Group(), mat = new THREE.MeshBasicMaterial({ color: new Color(1.6, 1.15, .5), toneMapped: false });
        g.add(new THREE.Mesh(new THREE.OctahedronGeometry(.5, 0), mat));
        const beam = new THREE.Mesh(new THREE.CylinderGeometry(.04, .04, 5, 6), new THREE.MeshBasicMaterial({ color: new Color(1.6, 1.15, .5), transparent: true, opacity: .55, toneMapped: false, depthWrite: false }));
        beam.position.y = -2.7; g.add(beam); g.visible = false;
        return g;
    }

    // -------------------------------------------------------------- building the model from the data
    function layout(next) {
        const floors = next.floors, counts = floors.map((f) => f.rooms.length), most = Math.max(6, ...counts);
        const bay = most > 14 ? Math.max(2.4, 50 / most) : 3.6, N = most, W = N * bay, byId = new Map(next.types.map((type) => [type.id, type]));
        const ranked = [...next.types].sort((a, b) => a.price - b.price);
        const typeOf = (room) => {
            const type = byId.get(room.type), rank = ranked.length > 1 ? ranked.indexOf(type) / (ranked.length - 1) : 0;
            return { ...type, rank, color: next.colors[room.type] };
        };
        return { floors, N, bay, W, typeOf };
    }
    function build(next) {
        dispose3d();
        const { floors, N, bay, W, typeOf } = layout(next), ctx = { W, N, bay };
        const root = new THREE.Group(), tower = new THREE.Group(), storeys = [], rooms = new Map();
        tower.position.y = .12; root.add(tower);
        let y = 0;
        const entries = floors.map((floor, index) => ({ floor, index }));
        if (!floors.length || floors[0].rooms.length) entries.unshift({ floor: { rooms: [] }, index: -1 });
        for (const { floor, index } of entries) {
            const hasRooms = floor.rooms.length > 0, H = hasRooms ? STOREY : GROUND, offset = Math.floor((N - floor.rooms.length) / 2);
            const slots = Array.from({ length: N }, (_, i) => floor.rooms[i - offset] && { ...floor.rooms[i - offset], bay: i });
            const shell = collector(), ceil = collector();
            if (hasRooms) roomShell(shell, m, { ...ctx, slots, H }); else arcadeShell(shell, m, { ...ctx, H });
            ceilShell(ceil, m, { ...ctx, H });
            const built = shell.build({ shadows: !small }), top = ceil.build({ shadows: !small }), group = new THREE.Group();
            group.add(built.group, top.group); group.position.y = y; tower.add(group);
            const storey = { index: storeys.length, floor: index, hasRooms, H, y0: y, group, shell: built.group, ceil: top.group, parts: built.parts, slots, offY: 0, offZ: 0, open: 0, tY: 0, tZ: 0, tOpen: 0, plan: null, planParts: null, ctx: { ...ctx, slots, typeOf } };
            slots.forEach((slot, i) => { if (slot) rooms.set(slot.id, { ...slot, storey, cx: -W / 2 + (i + .5) * bay }); });
            storeys.push(storey); y += H;
        }
        const text = sign(name || '', place, W), roofC = collector();
        roofShell(roofC, m, { ...ctx, plaque: name ? text.geometry.parameters.width : 0 });
        const built = roofC.build({ shadows: !small }), roof = new THREE.Group();
        roof.add(built.group); roof.position.y = y;
        if (name) roof.add(text);
        tower.add(roof);
        const glow = new THREE.Mesh(new THREE.PlaneGeometry(W * .8, 3.2), new THREE.MeshBasicMaterial({ map: m.halo.map, color: new Color(1, .55, .22), transparent: true, blending: THREE.AdditiveBlending, depthWrite: false, toneMapped: false }));
        glow.position.set(0, PARAPET * .5, .9); if (name) roof.add(glow);
        const bayScene = buildBay(stage.kit, { palms: small ? 14 : 30, pool: true });
        bayScene.group.rotation.y = Math.PI;
        const shimmer = reflection(m, N, W), dim = new THREE.Mesh(new THREE.PlaneGeometry(2400, 2400).rotateX(-Math.PI / 2), new THREE.MeshBasicMaterial({ color: 0x070618, transparent: true, opacity: 0, depthWrite: false }));
        dim.renderOrder = 1; dim.position.y = -80;
        const grounds = garden(stage.kit, m, W, small); root.add(bayScene.group, grounds.group, shimmer.mesh, dim);
        scene.add(root);
        backdrop.update = (t) => {
            bayScene.update(t); shimmer.update(t); daylight.update(bayScene, 1); const day = daylight.level;
            grounds.brighten(day); m.halo.opacity = (.86 + .1 * Math.sin(t * 2.1) + .04 * Math.sin(t * 7.3)) * (1 - .8 * day); m.lawn.color.setScalar(1 + 1.6 * day); shimmer.mesh.material.opacity *= 1 - day; scene.fog.color.set(0x7a3f78).lerp(NOON.haze, day); scene.fog.density = M.lerp(.0032, .0016, day);
        };
        backdrop.dispose = () => bayScene.dispose();
        const shadow = key1.shadow.camera, reach = Math.max(W, y) * .75 + 12;
        Object.assign(shadow, { left: -reach, right: reach, top: reach, bottom: -reach, near: 1, far: 260 }); shadow.updateProjectionMatrix();
        sun.aim.set(0, y * .4, -DEPTH / 2); sun.far.set(-W * .9 - 20, 26 + y * .3, 70);
        model = { root, dim, shimmer: shimmer.mesh, storeys, rooms, roof: { group: roof, y0: y, tY: 0, offY: 0 }, W, N, bay, typeOf, height: y };
        fit();
    }
    function dispose3d() {
        if (!model) return;
        backdrop.dispose();
        scene.remove(model.root);
        model.root.traverse((o) => { o.geometry?.dispose(); });
        model = null; pin.visible = false; hoverFrame.visible = false;
    }

    // -------------------------------------------------------------- the plan of a floor, built when it is first opened
    function buildPlan(storey) {
        const { slots, typeOf } = storey.ctx, shown = slots.filter(Boolean), layoutPlan = planCells(shown), c = collector(), { B, COR, TH, WALL } = PLAN;
        planShell(c, m, { ...layoutPlan, typeOf });
        const cols = Math.min(6, Math.ceil(Math.sqrt(shown.length))), rows = Math.ceil(shown.length / cols), cw = 576, ch = 208;
        const atlas = canvasTexture((g) => {
            g.textAlign = 'center'; g.textBaseline = 'middle';
            shown.forEach((room, i) => {
                const x = (i % cols + .5) * cw, y = (Math.floor(i / cols) + .5) * ch;
                g.font = "700 150px 'Space Grotesk', sans-serif";
                g.font = `700 ${Math.min(150, 150 * (cw - 150) / g.measureText(room.number).width)}px 'Space Grotesk', sans-serif`;
                g.fillStyle = 'rgba(10,8,40,.93)'; g.beginPath(); g.roundRect(x - cw / 2 + 6, y - ch / 2 + 6, cw - 12, ch - 12, 90); g.fill();
                g.strokeStyle = 'rgba(255,255,255,.6)'; g.lineWidth = 6; g.stroke();
                g.fillStyle = '#fff'; g.fillText(room.number, x, y + 10);
            });
        }, 0, { w: cols * cw, h: rows * ch });
        atlas.wrapS = atlas.wrapT = THREE.ClampToEdgeWrapping; atlas.anisotropy = 8;
        const numbers = new THREE.MeshBasicMaterial({ map: atlas, vertexColors: true, transparent: true, depthWrite: false, side: THREE.DoubleSide, toneMapped: false });
        const quad = (x0, x1, z0, z1, y, uv, size = 4) => {
            const g = new THREE.BufferGeometry();
            g.setAttribute('position', new THREE.Float32BufferAttribute([x0, y, z1, x1, y, z1, x1, y, z0, x0, y, z1, x1, y, z0, x0, y, z0], 3));
            g.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2));
            g.setAttribute('normal', new THREE.Float32BufferAttribute(new Array(6).fill([0, 1, 0]).flat(), 3));
            return paintGeometry(g, new Color(1, 1, 1), size);
        };
        const unit = [0, 0, 1, 0, 1, 1, 0, 0, 1, 1, 0, 1], lid = WALL + .08, tall = 1.3, pill = B - 1;
        layoutPlan.cells.forEach((cell, i) => {
            const { room, x0, x1, z0, z1 } = cell, id = room.id, mid = (x0 + x1) / 2, nz = (cell.row ? -1 : 1) * (COR / 2 - TH - .05 - tall / 2);
            c.add(m.lid, quad(x0 + TH / 2, x1 - TH / 2, z0, z1, lid, unit), `f${id}`);
            for (const [a, b, e, f] of [[x0 + TH / 2, x1 - TH / 2, z0, z0 + .09], [x0 + TH / 2, x1 - TH / 2, z1 - .09, z1], [x0 + TH / 2, x0 + TH / 2 + .09, z0, z1], [x1 - TH / 2 - .09, x1 - TH / 2, z0, z1]]) c.add(m.lid, quad(a, b, e, f, lid + .02, unit), `b${id}`);
            const u0 = (i % cols) / cols, u1 = (i % cols + 1) / cols, v1 = 1 - Math.floor(i / cols) / rows, v0 = 1 - (Math.floor(i / cols) + 1) / rows;
            c.add(numbers, quad(mid - pill / 2, mid + pill / 2, nz - tall / 2, nz + tall / 2, lid + .2, [u0, v0, u1, v0, u1, v1, u0, v0, u1, v1, u0, v1], 3), `n${id}`);
            model.rooms.get(id).cell = { x0, x1, z0, z1, cx: mid, cz: (z0 + z1) / 2 };
        });
        const built = c.build({ shadows: !small }), group = built.group;
        for (const mesh of group.children) {
            if (mesh.material === m.halo) mesh.renderOrder = 2;
            else if (mesh.material === m.lid || mesh.material === numbers) { mesh.renderOrder = 3; mesh.castShadow = mesh.receiveShadow = false; }
        }
        group.visible = false; group.position.y = .06;
        storey.group.add(group);
        storey.plan = group; storey.planParts = { parts: built.parts, numbers }; storey.planSize = layoutPlan;
    }

    // -------------------------------------------------------------- colours: the state of every room, on the facade and on the plan
    const tone = (id) => new Color(data.colors[id] || '#ffffff');
    function paintAll() {
        if (!model) return;
        const { room: chosen, type, hover, hoverRoom } = view;
        for (const room of model.rooms.values()) {
            const { storey } = room, base = tone(room.type), dim = type != null && room.type !== type, mine = room.id === chosen;
            const lit = hoverRoom === room.id || (view.floor == null && hover != null && hover === storey.floor);
            const glass = room.free ? WARM.clone().lerp(base, .12).multiplyScalar(.85 + (room.id * 7919 % 13) / 13 * .5) : SLATE.clone().lerp(WARM, .07);
            const accent = room.free ? base.clone().multiplyScalar(1.7) : base.clone().multiplyScalar(.07);
            if (lit) { glass.multiplyScalar(1.6); accent.multiplyScalar(1.6); } else if (view.floor == null && hover != null) { glass.multiplyScalar(.45); accent.multiplyScalar(.4); }
            if (mine) { glass.copy(GOLD); accent.copy(GOLD).multiplyScalar(1.4); }
            if (dim) { glass.multiplyScalar(.3); accent.multiplyScalar(.3); }
            recolour(storey.parts.get(m.glass), `r${room.id}`, glass);
            recolour(storey.parts.get(m.trim), `t${room.id}`, accent);
            const plan = storey.planParts;
            if (!plan) continue;
            const warm = new Color(.9, .6, .3), on = room.free ? (dim ? .25 : lit || mine ? 1.7 : 1) : 0;
            recolour(plan.parts.get(m.lid), `f${room.id}`, mine ? GOLD : room.free ? base : SLATE, mine ? .3 : room.free ? (lit ? .16 : .04) : .88);
            recolour(plan.parts.get(m.lid), `b${room.id}`, mine ? GOLD : room.free ? base.clone().multiplyScalar(lit ? 1.9 : 1.05) : lit ? new Color(.4, .42, .8) : new Color(.12, .13, .28), dim ? .3 : 1);
            recolour(plan.parts.get(m.halo), `l${room.id}`, warm.clone().multiplyScalar(on * 1.1));
            recolour(plan.parts.get(m.halo), `g${room.id}`, (mine ? GOLD.clone().multiplyScalar(.5) : warm.clone().multiplyScalar(.4 * on)));
            recolour(plan.parts.get(plan.numbers), `n${room.id}`, mine ? GOLD : room.free ? new Color(lit ? 1.7 : 1, lit ? 1.7 : 1, lit ? 1.7 : 1) : new Color(.42, .44, .6), dim ? .35 : 1);
        }
        dirty = false;
    }

    // -------------------------------------------------------------- camera
    function fit() {
        if (!model) return;
        const aspect = camera.aspect || 1, tan = Math.tan(M.degToRad(50 * (aspect < 1 ? 1.25 : 1)) / 2), { W } = model;
        if (!active) {
            const height = model.height + 16;
            Object.assign(goal, { x: 0, y: height * .42, z: -DEPTH / 2 + 8, pitch: .13, dist: Math.max((height / 2 + 2) / tan, (W / 2 + 4) / (aspect * tan)) * 1.1 });
            goal.yaw = M.clamp(goal.yaw, -.95, .95);
            return;
        }
        const { Wp, zMin, zMax } = active.planSize, pitch = 1.3, rim = Wp + 2 * PLAN.EDGE, deep = (zMax - zMin) * Math.sin(pitch) + 1.2;
        const wide = M.clamp(canvas.clientWidth / 24, PLAN.B * 3.4, rim / .84);
        model.view = { wide, range: Math.max(0, rim / 2 - wide / 2 + .5) };
        const room = model.rooms.get(view.room), focus = room?.storey === active ? room : model.rooms.get(view.hoverRoom);
        Object.assign(goal, { y: PLAN.Y + .3, z: PLAN.Z + (zMin + zMax) / 2 + (view.room != null ? deep * .06 : 0), pitch, yaw: 0, dist: Math.max(wide / 2 / (aspect * tan), deep / .86 / 2 / tan) });
        if (focus?.cell && Math.abs(focus.cell.cx - goal.x) > wide / 2 - PLAN.B) goal.x = focus.cell.cx;
        goal.x = M.clamp(goal.x, -model.view.range, model.view.range);
    }
    const ease = (x) => x * x * (3 - 2 * x);
    function frame(t, dt) {
        backdrop.update(t);
        if (!model) return;
        const k = snap ? 1000 : 1, damp = (a, b, rate) => M.damp(a, b, rate * k, dt);
        for (const s of model.storeys) {
            s.offY = damp(s.offY, s.tY, 2.6); s.offZ = damp(s.offZ, s.tZ, 3.4); s.open = damp(s.open, s.tOpen, 3.2);
            s.group.position.set(0, s.y0 + s.offY, s.offZ);
            s.shell.scale.y = M.lerp(1, CUT, ease(s.open));
            s.shell.visible = s.open < .55;
            s.ceil.visible = s.open < .12;
            if (s.plan) { s.plan.visible = s.open > .04; s.plan.scale.y = Math.max(.001, ease(Math.max(s.open - .2, 0) / .8)); }
        }
        const roof = model.roof, away = model.storeys.some((s) => s.open > .5), shown = active || model.opened;
        for (const s of model.storeys) s.group.visible = !away || s.open > .01;
        roof.group.visible = !away; model.shimmer.visible = !away;
        if (active) model.opened = active;
        model.dim.position.y = shown ? shown.group.position.y - .6 : -80;
        model.dim.material.opacity = shown ? .3 * ease(shown.open) : 0;
        if (shown && !active && shown.open < .02) model.opened = null;
        sun.mix = damp(sun.mix, active ? 1 : 0, 2.5);
        key1.position.lerpVectors(sun.far, sun.near, sun.mix); key1.target.position.lerpVectors(sun.aim, sun.over, sun.mix); key1.intensity = M.lerp(1.8, 1.9, sun.mix); key1.color.setHex(0xffbd85).lerp(sun.tint, sun.mix).lerp(NOON.sun, daylight.level);
        roof.offY = damp(roof.offY, roof.tY, 2.6); roof.group.position.y = roof.y0 + roof.offY;
        if (dirty) paintAll();
        for (const key of ['x', 'y', 'z', 'yaw', 'pitch', 'dist']) cam[key] = damp(cam[key], goal[key], key === 'dist' ? 2.4 : 3);
        const sway = active || snap ? 0 : Math.sin(t * .17) * .035, yaw = cam.yaw + sway, flat = Math.cos(cam.pitch);
        stage.follow(new THREE.Vector3(cam.x + cam.dist * Math.sin(yaw) * flat, cam.y + cam.dist * Math.sin(cam.pitch), cam.z + cam.dist * Math.cos(yaw) * flat), new THREE.Vector3(cam.x, cam.y, cam.z));
        const hovered = !active && view.hover != null ? model.storeys.find((s) => s.floor === view.hover) : null;
        hoverFrame.visible = Boolean(hovered);
        if (hovered) {
            hoverFrame.scale.set(model.W + 1.2, hovered.H, 1);
            hoverFrame.position.set(0, hovered.group.position.y + hovered.H / 2, hovered.group.position.z + 1.4);
        }
        const room = model.rooms.get(view.room);
        pin.visible = Boolean(room);
        if (room) {
            if (pin.parent !== room.storey.group) room.storey.group.add(pin);
            const inside = active === room.storey;
            const spot = inside && room.cell ? room.cell : null;
            pin.position.set(spot ? spot.cx : room.cx, (inside ? 2.6 : STOREY + .9) + Math.sin(t * 2.2) * .12, spot ? spot.cz : 1.4);
            pin.rotation.y = t * 1.2; pin.scale.setScalar(inside ? 1.1 : 1.5);
        }
    }

    // -------------------------------------------------------------- pointer
    const abort = new AbortController(), listen = (type, fn) => canvas.addEventListener(type, fn, { signal: abort.signal });
    const pointer = { down: false, moved: 0, x: 0, y: 0, last: { floor: null, room: null } };
    function cast(ev) {
        if (!model || (active && active.open < .85)) return {};
        const r = canvas.getBoundingClientRect(), target = new THREE.Vector3(), box = new THREE.Box3();
        ray.setFromCamera(new THREE.Vector2(((ev.clientX - r.left) / r.width) * 2 - 1, -((ev.clientY - r.top) / r.height) * 2 + 1), camera);
        let best = {}, bestDistance = Infinity;
        const test = (item) => { if (ray.ray.intersectBox(box, target)) { const d = ray.ray.origin.distanceTo(target); if (d < bestDistance) { bestDistance = d; best = item; } } };
        if (active) {
            const g = active.group.position;
            for (const room of model.rooms.values()) if (room.storey === active && room.cell) { const { cell } = room; box.min.set(cell.x0, g.y, g.z + cell.z0); box.max.set(cell.x1, g.y + 1.5, g.z + cell.z1); test({ room }); }
        } else {
            for (const s of model.storeys) if (s.hasRooms) { const g = s.group.position; box.min.set(-model.W / 2, g.y, g.z - DEPTH); box.max.set(model.W / 2, g.y + s.H, g.z + 1.2); test({ floor: s.floor }); }
        }
        return best;
    }
    listen('pointermove', (ev) => {
        if (pointer.down) {
            const dx = ev.clientX - pointer.x, dy = ev.clientY - pointer.y;
            pointer.moved += Math.abs(dx) + Math.abs(dy); pointer.x = ev.clientX; pointer.y = ev.clientY;
            if (active && model.view) goal.x = M.clamp(goal.x - dx * model.view.wide / canvas.clientWidth, -model.view.range, model.view.range);
            else { goal.yaw = M.clamp(goal.yaw - dx * .005, -.95, .95); goal.pitch = M.clamp(goal.pitch + dy * .003, .04, .5); }
            return;
        }
        if (ev.pointerType !== 'mouse') return;
        const { floor = null, room = null } = cast(ev), point = [ev.clientX, ev.clientY], id = room?.id ?? null;
        canvas.style.cursor = floor != null || room ? 'pointer' : '';
        if (floor !== pointer.last.floor) on.hover?.(floor, point);
        if (id !== pointer.last.room) on.hoverRoom?.(id, point);
        on.move?.(point);
        pointer.last = { floor, room: id };
    });
    listen('pointerleave', () => { if (pointer.down) return; pointer.last = { floor: null, room: null }; on.hover?.(null); on.hoverRoom?.(null); });
    listen('pointerdown', (ev) => { pointer.down = true; pointer.moved = 0; pointer.x = ev.clientX; pointer.y = ev.clientY; canvas.setPointerCapture(ev.pointerId); });
    const release = (ev) => {
        if (!pointer.down) return;
        pointer.down = false;
        if (ev.type === 'pointerup' && pointer.moved < 8) {
            const { floor, room } = cast(ev);
            if (active && room) on.pick?.(room.id); else if (!active && floor != null) on.open?.(floor);
        }
    };
    listen('pointerup', release); listen('pointercancel', release);

    // -------------------------------------------------------------- data in, view in
    const sizeWatch = new ResizeObserver(() => fit());
    sizeWatch.observe(canvas);
    const ready = Promise.all(["600 100px 'Space Grotesk'", "700 80px 'Space Grotesk'", "500 60px 'Space Grotesk'"].map((font) => document.fonts?.load(font))).catch(() => {});
    let loaded = false;
    function apply() {
        if (!data) return;
        const next = JSON.stringify([data.floors.map((f) => [f.id, f.rooms.map((r) => [r.id, r.type])]), data.types.map((type) => type.id), data.colors, name, place]);
        if (!model || next !== key) { key = next; build(data); } else {
            const free = new Map(data.floors.flatMap((f) => f.rooms.map((r) => [r.id, r.free])));
            for (const room of model.rooms.values()) room.free = free.get(room.id);
        }
        dirty = true; setView(view);
    }
    function setView(next) {
        view = { ...next };
        if (!model) return;
        const open = view.floor == null ? null : model.storeys.find((s) => s.floor === view.floor && s.hasRooms) || null;
        if (open && !open.plan) buildPlan(open);
        active = open;
        const hovered = !open && view.hover != null ? model.storeys.find((s) => s.floor === view.hover) : null;
        for (const s of model.storeys) {
            s.tY = s === open ? PLAN.Y - s.y0 : open && s.index > open.index ? LIFT : 0;
            s.tZ = s === open ? PLAN.Z : s === hovered ? 2 : 0;
            s.tOpen = s === open ? 1 : 0;
        }
        model.roof.tY = open ? LIFT : 0;
        dirty = true; fit();
    }
    ready.then(() => { loaded = true; apply(); });
    return {
        setData(next) { data = next; if (loaded) apply(); },
        setView, setSky: daylight.set,
        stats: () => ({ calls: stage.renderer.info.render.calls, triangles: stage.renderer.info.render.triangles, geometries: stage.renderer.info.memory.geometries, textures: stage.renderer.info.memory.textures }),
        dispose() { abort.abort(); sizeWatch.disconnect(); stage.dispose(); },
    };
}
