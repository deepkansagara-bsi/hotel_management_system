// The grand piano of the lobby: 88 keys that sink when they are played, by the visitor or by the evening's music.
import { THREE } from './kit.js';

const V = (x = 0, y = 0, z = 0) => new THREE.Vector3(x, y, z), PI = Math.PI, LOWEST = 21, WIDE = .02346, BACK = .112, SINK = .062;
const isBlack = (midi) => [1, 3, 6, 8, 10].includes(midi % 12), KEYS = Array.from({ length: 88 }, (_, i) => LOWEST + i), WHITES = KEYS.filter((m) => !isBlack(m)), BLACKS = KEYS.filter(isBlack);
/** Middle of a key from left to right; a black one stands over the gap after the white one below it. */
const across = (midi) => (WHITES.indexOf(isBlack(midi) ? midi - 1 : midi) + (isBlack(midi) ? 1 : .5) - WHITES.length / 2) * WIDE;
const LONG = { white: .158, black: .1 }, TOP = { white: .752, black: .7635 };
/** The computer's keys, a hand's width on the piano: A is the middle C. By their place on the keyboard, whatever is printed on them. */
export const TYPED = Object.fromEntries(['KeyA', 'KeyW', 'KeyS', 'KeyE', 'KeyD', 'KeyF', 'KeyT', 'KeyG', 'KeyY', 'KeyH', 'KeyU', 'KeyJ', 'KeyK', 'KeyO', 'KeyL', 'KeyP', 'Semicolon'].map((code, i) => [code, 60 + i]));
/** Beethoven's Ode to Joy, for the first lesson. */
export const LESSON = [64, 64, 65, 67, 67, 65, 64, 62, 60, 60, 62, 64, 64, 62, 62, 64, 64, 65, 67, 67, 65, 64, 62, 60, 60, 62, 64, 62, 60, 60];

/** ``body``: the still parts, a batch; ``keys``: the moving ones, a group that has to stand at ``place`` too. */
export function buildPiano(kit, { velvet, place, name }) {
    const { mat } = kit, body = kit.batch(), keys = new THREE.Group(), lacquer = kit.material('lacquer', { color: 0x0b0a12, roughness: .06 }), ivory = kit.material('keys', { color: 0xf3ecdd, roughness: .22 });
    const outline = [[-.75, .1], [-.75, -.5], [-.74, -1.3], [-.6, -1.72], [-.3, -1.9], [.02, -1.8], [.2, -1.45], [.32, -1.05], [.6, -.75], [.74, -.45], [.75, .1]], shape = new THREE.Shape(outline.map(([x, z]) => new THREE.Vector2(x, -z))), feet = [[-.6, .1], [.6, .1], [-.3, -1.6]], half = WHITES.length / 2 * WIDE + .003;
    const slab = (depth) => new THREE.ExtrudeGeometry(shape, { depth, bevelEnabled: false }).rotateX(-PI / 2);
    body.add(lacquer, slab(.27).translate(0, .68, 0), kit.box(-.75, .75, .62, .728, .08, .34), kit.soft(-half, half, .7, .742, BACK + LONG.white + .003, .335, .006), ...[-1, 1].map((s) => kit.soft(s < 0 ? -.75 : half, s < 0 ? -half : .75, .7, .79, .08, .34, .01)), ...feet.map(([x, z]) => kit.lathe(x, 0, z, [[.03, .06], [.045, .1], [.04, .2], [.08, .5], [.09, .66]], 12)), slab(.02).rotateZ(.62).translate(-.14, 1.4, 0), kit.box(-.42, .42, .95, 1.2, -.12, -.1).rotateX(-.16), ...[[-.32, .76], [.32, .76], [-.32, 1.02], [.32, 1.02]].map(([x, z]) => kit.cylinder(x, 0, .45, z, .018, .025, 8)))
        .add(mat.brass, kit.cylinder(.3, .95, 1.42, -.9, .008), kit.box(-half, half, .7425, .7465, BACK - .012, BACK - .008), ...feet.map(([x, z]) => kit.sphere(x, .035, z, .035, 10))).add(mat.gilt, new THREE.ShapeGeometry(shape).scale(.94, .94, 1).rotateX(-PI / 2).translate(0, .958, -.05)).add(velvet, kit.soft(-.38, .38, .44, .52, .72, 1.06, .03, .012));
    // every key turns about its back end
    const rows = [[WHITES, ivory, kit.soft(-WIDE / 2 + .0009, WIDE / 2 - .0009, -.019, 0, 0, LONG.white, .0016)], [BLACKS, lacquer, kit.soft(-.0056, .0056, -.03, 0, 0, LONG.black, .0022)]].map(([list, look, shape_]) => { const mesh = new THREE.InstancedMesh(shape_, look, list.length); mesh.layers.enableAll(); mesh.frustumCulled = false; keys.add(mesh); return mesh; });
    const down = new Float32Array(88), held = new Map(), M = new THREE.Matrix4(), put = (midi) => { const black = isBlack(midi); M.makeRotationX(down[midi - LOWEST] * SINK * (black ? 1.25 : 1)).setPosition(across(midi), TOP[black ? 'black' : 'white'], BACK); rows[Number(black)].setMatrixAt((black ? BLACKS : WHITES).indexOf(midi), M); rows[Number(black)].instanceMatrix.needsUpdate = true; };
    KEYS.forEach(put);
    // what the visitor needs to play: the computer's keys written on the piano's, and the light that shows the next one
    const letters = new THREE.Group(), typed = Object.entries(TYPED), from = across(60) - WIDE / 2, wide = across(76) + WIDE / 2 - from, written = (black, z, color) => {
        const map = kit.texture(2048, (g, w) => { g.textAlign = 'center'; g.textBaseline = 'middle'; g.font = `700 84px 'Space Grotesk', sans-serif`; g.fillStyle = color; for (const [code, midi] of typed) if (isBlack(midi) === black) g.fillText(code === 'Semicolon' ? ';' : code.at(-1), (across(midi) - from) / wide * w, 64); }, { height: 128 });
        const mesh = new THREE.Mesh(new THREE.PlaneGeometry(wide, wide / 16).rotateX(-PI / 2).translate(from + wide / 2, TOP[black ? 'black' : 'white'] + .0008, BACK + z), new THREE.MeshBasicMaterial({ map, transparent: true, depthWrite: false, toneMapped: false })); mesh.renderOrder = 2; letters.add(mesh);
    };
    written(false, .144, '#2a1c52'); written(true, .084, '#ffdca6');
    const light = new THREE.Mesh(new THREE.CircleGeometry(.0068, 28).rotateX(-PI / 2), new THREE.MeshBasicMaterial({ color: new THREE.Color(0xff5a30).multiplyScalar(1.4), toneMapped: false, polygonOffset: true, polygonOffsetFactor: -4, polygonOffsetUnits: -10 }));
    const plate = kit.label(name, .034, { color: '#e8bd74' }); plate.position.set(0, .845, .102); letters.visible = light.visible = false; keys.add(letters, light, plate); keys.applyMatrix4(place);
    const inside = place.clone().invert(), ray = new THREE.Ray(), at = V();
    return {
        body, keys, letters,
        /** The key a ray (THREE.Ray, world) points at, or null. The black ones stand higher and come first. */
        under(world) {
            ray.copy(world).applyMatrix4(inside); if (ray.direction.y > -.01) return null;
            for (const kind of ['black', 'white']) {
                at.copy(ray.origin).addScaledVector(ray.direction, (TOP[kind] - ray.origin.y) / ray.direction.y); if (at.z < BACK || at.z > BACK + LONG[kind]) continue;
                const key = (kind === 'black' ? BLACKS : WHITES).find((m) => Math.abs(across(m) - at.x) <= (kind === 'black' ? .0068 : WIDE / 2)); if (key) return key;
            }
            return null;
        },
        /** Down after ``wait`` seconds, for ``seconds``. */
        press(midi, seconds = Infinity, wait = 0) { held.set(midi, [wait, wait + seconds]); },
        release(midi) { held.delete(midi); },
        /** The next key of the lesson; null puts the light out. */
        show(midi) { light.visible = Boolean(midi); if (midi) light.position.set(across(midi), TOP[isBlack(midi) ? 'black' : 'white'] + .001, BACK + (isBlack(midi) ? .07 : .108)); },
        update(dt, t) {
            light.scale.setScalar(1 + .16 * Math.sin(t * 5));
            for (const [midi, times] of held) { times[0] -= dt; times[1] -= dt; if (times[1] <= 0) held.delete(midi); }
            KEYS.forEach((midi, i) => { const goal = held.has(midi) && held.get(midi)[0] <= 0 ? 1 : 0; if (down[i] === goal) return; down[i] += (goal - down[i]) * (1 - Math.exp(-dt * (goal ? 45 : 18))); if (Math.abs(goal - down[i]) < .01) down[i] = goal; put(midi); });
        },
    };
}
