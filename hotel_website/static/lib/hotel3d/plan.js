// The floor of a place, photographed from above by the graphics card: where a visitor can walk, the way round the furniture,
// and the picture for the map. Works for every set as it is built, nothing has to be drawn by hand.
import { THREE } from './kit.js';

const V = (x, y, z) => new THREE.Vector3(x, y, z), LOW = .24, HIGH = 1.85, LEAN = .12; // what stands between these heights is in the way
const FLOOR = .12, UNDER = -.04, CUT = 2.32; // where a floor may be (lawn and pools lie lower), and the height at which the map cuts the walls

/**
 * box: [x0, x1, z0, z1] in metres. ``hide``: objects that are not part of the building. ``ready()`` puts
 * everything on show that belongs to the place, ``done()`` puts it back. Returns {box, clear, seen, way, nearest, picture}.
 */
export function createPlan(renderer, scene, box, { hide = [], ready = () => {}, done = () => {}, cell = .1, body = .24, exposure = .8 } = {}) {
    const [x0, x1, z0, z1] = box, cols = Math.ceil((x1 - x0) / cell), rows = Math.ceil((z1 - z0) / cell), cx = (x0 + x1) / 2, cz = (z0 + z1) / 2;
    const above = (top, bottom) => { const eye = new THREE.OrthographicCamera(x0 - cx, x1 - cx, cz - z0, cz - z1, 0, top - bottom); eye.position.set(cx, top, cz); eye.rotation.x = -Math.PI / 2; eye.layers.enableAll(); eye.updateMatrixWorld(); eye.updateProjectionMatrix(); return eye; };
    /** Runs ``work`` with the building alone on a clear ground. */
    const alone = (work) => {
        ready(); const away = [...hide], { background } = scene, alpha = renderer.getClearAlpha(); scene.traverse((o) => { if (o.isSkinnedMesh) away.push(o); }); const back = away.filter((o) => o.visible); back.forEach((o) => { o.visible = false; });
        scene.background = null; renderer.setClearAlpha(0); work(); scene.background = background; renderer.setClearAlpha(alpha); back.forEach((o) => { o.visible = true; }); done();
    };
    const shoot = (eye, w, h, options, read) => {
        const target = new THREE.WebGLRenderTarget(w, h, options), data = new read(w * h * 4); renderer.setRenderTarget(target); renderer.clear(); renderer.render(scene, eye); renderer.readRenderTargetPixels(target, 0, 0, w, h, data); renderer.setRenderTarget(null); target.dispose(); return data;
    };

    // ---- heights: the top of whatever stands there. Walls are seen edge-on from straight above, so the view leans a little, each way once
    const height = new THREE.ShaderMaterial({ side: THREE.DoubleSide, vertexShader: 'void main(){ #include <begin_vertex>\n#include <project_vertex>\n}'.replace('{ #', '{\n#'), fragmentShader: 'void main(){ gl_FragColor = vec4(1. - gl_FragCoord.z, 1., 0., 1.); }' });
    const top = new Float32Array(cols * rows), floor = new Uint8Array(cols * rows);
    alone(() => {
        scene.overrideMaterial = height;
        for (const [a, b] of [[LEAN, 0], [-LEAN, 0], [0, LEAN], [0, -LEAN]]) {
            const eye = above(HIGH, LOW), e = eye.projectionMatrix.elements, middle = (HIGH - LOW) / 2; // x and y move with the depth, nothing at half height
            e[8] += a * e[0]; e[12] += a * e[0] * middle; e[9] += b * e[5]; e[13] += b * e[5] * middle;
            const seen = shoot(eye, cols, rows, {}, Uint8Array);
            for (let i = 0; i < top.length; i++) if (seen[i * 4 + 1]) top[i] = Math.max(top[i], LOW + seen[i * 4] / 255 * (HIGH - LOW));
        }
        const ground = shoot(above(FLOOR, UNDER), cols, rows, {}, Uint8Array); for (let i = 0; i < floor.length; i++) floor[i] = ground[i * 4 + 1] ? 1 : 0;
        scene.overrideMaterial = null; height.dispose();
    });

    // ---- the map: the same view in colour, cut open below the ceiling
    let sheet; const draw = () => {
        const across = 720, down = Math.round(across * rows / cols); sheet = Object.assign(document.createElement('canvas'), { width: across, height: down }); const pen = sheet.getContext('2d'), image = pen.createImageData(across, down);
        alone(() => {
            const colours = shoot(above(CUT, -.4), across, down, { type: THREE.FloatType, samples: 4 }, Float32Array);
            for (let y = 0; y < down; y++) for (let x = 0; x < across; x++) {
                const from = ((down - 1 - y) * across + x) * 4, to = (y * across + x) * 4; if (!colours[from + 3]) continue;
                for (let c = 0; c < 3; c++) { const v = colours[from + c] * exposure * 1.25; image.data[to + c] = 255 * THREE.MathUtils.clamp((v * (2.51 * v + .03)) / (v * (2.43 * v + .59) + .14), 0, 1) ** (1 / 2.2); }
                image.data[to + 3] = 255;
            }
        });
        pen.putImageData(image, 0, 0); return sheet;
    };

    // ---- free cells: floor, and room for a body
    const cellOf = (x, z) => { const i = Math.floor((x - x0) / cell), j = Math.floor((z - z0) / cell); return i < 0 || j < 0 || i >= cols || j >= rows ? -1 : (rows - 1 - j) * cols + i; }; // pictures start at the bottom
    const place = (k, y = 0) => V(x0 + (k % cols + .5) * cell, y, z0 + (rows - 1 - Math.floor(k / cols) + .5) * cell), free = new Uint8Array(cols * rows), r = Math.ceil(body / cell), disc = [];
    for (let i = -r; i <= r; i++) for (let j = -r; j <= r; j++) if (Math.hypot(i, j) * cell <= body) disc.push(j * cols + i);
    for (let j = r; j < rows - r; j++) for (let i = r; i < cols - r; i++) { const k = j * cols + i; free[k] = floor[k] && disc.every((d) => !top[k + d] && floor[k + d]) ? 1 : 0; }
    const clear = (x, z) => free[cellOf(x, z)] === 1;
    const straight = (a, b) => { const n = Math.ceil(Math.hypot(b.x - a.x, b.z - a.z) / cell * 1.5); for (let i = 1; i < n; i++) if (!clear(a.x + (b.x - a.x) * i / n, a.z + (b.z - a.z) * i / n)) return false; return true; };
    const nearest = (at, reach = 1.6) => { let best = null, far = reach; const n = Math.ceil(reach / cell); if (clear(at.x, at.z)) return V(at.x, 0, at.z); for (let i = -n; i <= n; i++) for (let j = -n; j <= n; j++) { const d = Math.hypot(i, j) * cell; if (d < far && clear(at.x + i * cell, at.z + j * cell)) { far = d; best = V(at.x + i * cell, 0, at.z + j * cell); } } return best; };
    return {
        box, clear, nearest, get picture() { return sheet || draw(); },
        /** Is the straight line between two points in the air free of furniture and walls? */
        seen(a, b) { const n = Math.ceil(Math.hypot(b.x - a.x, b.z - a.z) / cell); for (let i = 1; i < n - 2; i++) { const k = i / n, y = a.y + (b.y - a.y) * k; if (y < HIGH && top[cellOf(a.x + (b.x - a.x) * k, a.z + (b.z - a.z) * k)] > y + .02) return false; } return true; },
        /** The way on foot from a to b as a few points (b included), or null. */
        way(a, b) {
            const start = nearest(a), goal = nearest(b); if (!start || !goal) return null; if (straight(start, goal)) return [goal];
            const s = cellOf(start.x, start.z), g = cellOf(goal.x, goal.z), cost = new Float32Array(cols * rows).fill(Infinity), from = new Int32Array(cols * rows).fill(-1), buckets = [[s]]; cost[s] = 0;
            const gx = g % cols, gy = Math.floor(g / cols), left = (k) => { const dx = Math.abs(k % cols - gx), dy = Math.abs(Math.floor(k / cols) - gy); return Math.max(dx, dy) + .414 * Math.min(dx, dy); }, base = left(s);
            for (let level = 0; level < buckets.length; level++) for (const k of buckets[level] || []) { // A*, the open cells kept in steps of equal length
                if (k === g) { buckets.length = 0; break; }
                for (let dj = -1; dj <= 1; dj++) for (let di = -1; di <= 1; di++) {
                    const n = k + dj * cols + di; if (n === k || !free[n] || (di && dj && !(free[k + di] && free[k + dj * cols]))) continue;
                    const c = cost[k] + (di && dj ? 1.414 : 1); if (c + 1e-3 >= cost[n]) continue; cost[n] = c; from[n] = k; (buckets[Math.max(level, Math.floor(c + left(n) - base))] ??= []).push(n);
                }
            }
            if (from[g] < 0) return null;
            const cells = [goal]; for (let k = from[g]; k !== s && k >= 0; k = from[k]) cells.unshift(place(k));
            const short = []; let at = start; for (let i = 0; i < cells.length; i++) if (i === cells.length - 1 || !straight(at, cells[i + 1])) { at = cells[i]; short.push(at); } // pulled tight
            return short;
        },
    };
}
