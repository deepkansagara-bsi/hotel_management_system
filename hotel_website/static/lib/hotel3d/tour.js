// A visit to the hotel in the hero of the home page. The tour itself runs on rails: ``go(at)`` leads along the stops (0 the garden,
// 1 reception, 2 lobby, 3 restaurant, 4 bar, 5 the lift, then one stop per room type) without a cut, lift ride included. At any time the
// visitor can step off, by pressing on the floor or with W A S D, and walk where they like. Places are built while they look at the one before.
import { THREE, createStage } from './kit.js';
import { buildBay, createDaylight } from './bay.js';
import { buildCorridor } from './corridor.js';
import { buildLift } from './lift.js';
import { buildLobby } from './lobby.js';
import { buildRestaurant } from './restaurant.js';
import { buildRoom, roomStyle } from './room.js';
import { createLife, createVisitor, TAKEN } from './life.js';
import { createPlan } from './plan.js';
import { LESSON, TYPED } from './piano.js';
import { createSound } from './sound.js';
import { loadPeople } from './people.js';
import { createService, isDrink } from './table.js';

const V = (x = 0, y = 0, z = 0) => new THREE.Vector3(x, y, z), PI = Math.PI, { clamp, smoothstep, smootherstep, lerp } = THREE.MathUtils;
const HOLD = .24, EYE = 1.62; // share of the way between two stops on which the camera rests; height of the eyes (m)
// ``seconds``: how long the way to the next stop takes; ``via``: points on that way, each with the point looked at
const HOTEL = [
    { set: 'lobby', camera: 'garden', seconds: 8, via: [[V(0, 1.7, 11), V(0, 2.6, 0)], [V(0, 1.68, 4), V(0, 2.2, -10)], [V(0, 1.66, -3), V(0, 2.1, -13)]] },
    { set: 'lobby', camera: 'reception', seconds: 4.5, via: [[V(2.5, 1.64, -8.6), V(-3.5, 2.3, -9)]] },
    { set: 'lobby', camera: 'lobby', seconds: 6, via: [[V(5.2, 1.65, -9.4), V(7, 1.9, -5)], [V(9.5, 1.66, -7.6), V(20, 1.8, -7.4)]] },
    { set: 'restaurant', camera: 'restaurant', seconds: 4, via: [[V(14.2, 1.64, -9.4), V(20, 1.6, -13)]] },
    { set: 'restaurant', camera: 'bar', seconds: 9, via: [[V(14, 1.64, -8.8), V(9, 1.7, -7.4)], [V(9, 1.64, -7.7), V(0, 1.7, -9)], [V(1.5, 1.64, -9), V(-6, 1.6, -11.5)], [V(-5.4, 1.62, -11.4), V(-12, 1.5, -13.6)]] },
    { set: 'lobby', camera: 'lift', seconds: 15 },
];
const RIDE = HOTEL.length - 1, ROOM_SECONDS = 5.5;
/** The glide over the water that opens the tour: [seconds, eye, looks at]; it starts where the still picture was taken. */
const GLIDE = [[0, V(-2.2, 1.75, 21.5), V(-6.2, 4.7, 0)], [2.4, V(-6.6, .5, 17), V(-3, 2.6, 2)], [4.8, V(-6.2, .42, 11.4), V(.4, 2, 3)], [6.6, V(-4, 1.5, 11.6), V(.6, 2.3, 1)], [8, V(-1.6, 2.55, 14.4), V(.2, 2.6, 0)], [9.8, V(0, 1.62, 18.4), V(0, 2.75, 0)]], GLIDING = GLIDE.at(-1)[0];
const glide = ['x', 'y'].map((_, i) => new THREE.CatmullRomCurve3(GLIDE.map((g) => g[i + 1]), false, 'catmullrom', .5));
const ARCHWAY = new THREE.Box3(V(11.7, 0, -10), V(12.3, 4.6, -5)), FRONT = new THREE.Box3(V(-12, 0, .1), V(12, 6, .5));
// Upstairs, seen from the room: its door at the origin, the corridor along +X behind it, the lift at the corridor's end
const LIFT_DOWN = [V(-12.16, 0, -13.9), PI / 2], LIFT_UP = [V(10, 0, 1.12), PI * 1.5], DOORSTEP = [V(.12, 1.6, 1.5), V(0, 1.3, -1.4)], ALONG = { pos: [V(9.3, 1.6, 1.12), V(5, 1.6, 1.05), V(1.3, 1.6, 1.3), DOORSTEP[0]], look: [V(0, 1.45, 1.1), V(-3, 1.4, 1.1), V(-1.5, 1.35, .2), DOORSTEP[1]] };
const idle = () => new Promise((done) => (window.requestIdleCallback || ((f) => setTimeout(f, 120)))(done, { timeout: 1200 }));
const angles = (from, to) => { const d = V().subVectors(to, from); return { yaw: Math.atan2(d.x, d.z), pitch: Math.atan2(d.y, Math.hypot(d.x, d.z)) }; }, ahead = (pos, yaw, pitch) => V(pos.x + Math.sin(yaw) * Math.cos(pitch) * 4, pos.y + Math.sin(pitch) * 4, pos.z + Math.cos(yaw) * Math.cos(pitch) * 4), short = (a) => Math.atan2(Math.sin(a), Math.cos(a));

/**
 * rooms: [{bed, size}] in the order of their stops; floors: of the lift. spots: [{el, stop, anchor}] elements that stay on a point of the hotel
 * (stop: a list of stops, or null for every room); says: [{el, role}] what people say when they notice the visitor. sky: 'night' or 'day', later changed with ``sky()``.
 * onFade(0…1): how dark the picture should be. onState({stop, resting, walking, area, lights, playing, lesson, mirror}): whenever one of these changes; lesson: notes still to play, or null; mirror: the visitor sees themself.
 * The promise resolves when the garden is on screen.
 */
export async function createTour(canvas, { name, place, rooms, floors = 8, spots = [], says = [], sky, onFade, onState }) {
    let frame = () => {}; // until the sets are built
    const stage = createStage(canvas, { frame: (t, dt) => frame(t, dt) }), { kit, scene, camera } = stage, sound = createSound({ onKey: (...key) => sets.lobby?.piano.press(...key) });
    const key = new THREE.SpotLight(0xffe9d2, 0, 14, 1.15, .8, 1.6); key.castShadow = !stage.small; key.shadow.mapSize.set(2048, 2048); key.shadow.bias = -.0004; key.shadow.normalBias = .02; key.layers.enableAll();
    scene.add(key, key.target); stage.renderer.shadowMap.autoUpdate = false; stage.floor = 0;
    await Promise.all([kit.ready(), document.fonts?.load("600 120px 'Space Grotesk'").catch(() => {})]);
    const bay = buildBay(kit); scene.add(bay.group); const daylight = createDaylight(kit, scene, sky, { onSettled: () => Object.values(sets).forEach((s) => { s.dated = true; }) }); daylight.update(bay, 1);
    const stops = [...HOTEL, ...rooms.map(({ bed, size }) => ({ set: roomStyle(bed, size), camera: 'entry', room: true, seconds: ROOM_SECONDS }))];
    const sets = {}, eyes = { lobby: V(0, 2.2, -9), restaurant: V(19, 1.8, -8.5), corridor: V(5, 1.6, 1.12) }, plans = {};
    const frustum = new THREE.Frustum(), sight = new THREE.Matrix4(), path = [], here = { pos: V(), look: V(), fov: 50 }, eye = { pos: V(), look: V(), fov: 50 };
    let now = 0, target = 0, asked = 0, cut = null, dark = 1, shown, lit, dead = false, placed = false, life, visitor, service, lift, upper, glasses, dim = 0, dimmed = false, opened = 0, state = '', told = null, walked = 0, sway = 0; const stood = V();

    // ---------------------------------------------------------------- sets: built one at a time, compiled in the background, then their reflections are taken
    const make = {
        lobby: () => buildLobby(kit, { name, place }), restaurant: () => buildRestaurant(kit, { taken: TAKEN }),
        corridor: () => { // and the lift, which serves both floors
            const corridor = buildCorridor(kit, { number: rooms.map((_, i) => floors * 100 + i + 1) }); upper = new THREE.Group(); upper.add(corridor.group); upper.position.set(10, 0, 1.12); upper.rotation.y = PI / 2; lift = buildLift(kit, { floors }); lift.group.visible = false; scene.add(lift.group); lift.set(0, 0); return { ...corridor, group: upper };
        },
    };
    const isRoom = (set) => set !== 'lobby' && set !== 'restaurant';
    const liftTo = ([at, turn]) => { lift.group.position.copy(at); lift.group.rotation.y = turn; lift.group.updateMatrixWorld(true); if (glasses) Object.entries(glasses.get(at)).forEach(([k, v]) => { kit.lookingGlass('lift').uniforms[k].value = v; }); };
    const arrange = (set) => { // the bay is shared: east of the hotel, or below the balcony
        const up = isRoom(set); bay.group.rotation.y = up ? 0 : -PI / 2; bay.group.position.set(...(up ? [0, -10, -13] : [31.6, -.5, -9.2]));
        for (const [other, s] of Object.entries(sets)) s.group.visible = up ? other === set : !isRoom(other); if (lift) { lift.group.visible = false; liftTo(up ? LIFT_UP : LIFT_DOWN); } scene.updateMatrixWorld(true); bay.update(0);
    };
    const light = (set) => { if (lit === set) return; const s = sets[set]; lit = set; if (s.lamp) { key.position.copy(s.lamp.pos); key.target.position.copy(s.lamp.look); key.angle = s.lamp.angle; key.target.updateMatrixWorld(); } key.intensity = s.lamp?.power || 0; scene.environment = s.surroundings || stage.dusk; stage.renderer.shadowMap.needsUpdate = true; };
    const surround = (set) => { arrange(set); light(set); const s = sets[set]; s.surroundings = stage.surround(eyes[set] || V(0, 1.5, -5.5), s.surroundings); s.dated = false; }; // its own lamp and shadows must be on before its reflections are taken
    const restore = () => { lit = null; if (shown) { arrange(shown); light(shown); } };
    const build = async (set) => {
        if (sets[set] || dead) return; const s = (make[set] || (() => buildRoom(kit, { style: set })))(); s.group.visible = false; scene.add(s.group); await stage.prepare(); if (dead) return;
        sets[set] = s; surround(set); if (s.serving) service = createService(kit, scene); (s.glasses || []).forEach((g) => stage.reflect(g.name, g.from, g.box, 256)); // seen from afar only: near, a glass is alive
        if (set === 'corridor') { // the mirror of the lift, once for each floor
            lift.group.visible = true; const u = kit.lookingGlass('lift').uniforms, { from, box: [a, b, c, d, e, f] } = lift.glass, of = new Map();
            for (const spot of [LIFT_DOWN, LIFT_UP]) { liftTo(spot); const p = lift.group.localToWorld(V(a, c, e)), q = lift.group.localToWorld(V(b, d, f)); stage.reflect('lift', lift.group.localToWorld(from.clone()), [Math.min(p.x, q.x), Math.max(p.x, q.x), c, d, Math.min(p.z, q.z), Math.max(p.z, q.z)], 256); of.set(spot[0], { view: u.view.value, from: u.from.value.clone(), low: u.low.value.clone(), high: u.high.value.clone() }); }
            glasses = of; const { at, to } = lift.glass; s.glasses = [{ ...lift.glass, get at() { return lift.group.localToWorld(at.clone()); }, get to() { return to.clone().transformDirection(lift.group.matrixWorld); }, shown: () => lift.group.visible && opened > .05 }];
        }
        stage.mirrors = [...stage.mirrors, ...s.mirrors || []]; stage.glasses.push(...(s.glasses || []).map((g) => Object.assign(g, { shown: g.shown || (() => s.group.visible) }))); s.ready = true; restore();
    };
    const queue = [...new Set(['lobby', 'people', 'restaurant', 'corridor', ...stops.map((s) => s.set)])];
    const populate = async () => { const people = await loadPeople((role) => !stage.small && ['receptionist', 'bellhop'].includes(role) ? 1024 : 512); if (dead) return; const all = createLife(kit, scene, people, { on: { greet: (actor) => { told = { actor, until: performance.now() + 3800 }; } } }); await stage.prepare(); life = all; visitor = createVisitor(kit, scene, people); };
    const stock = async () => {
        while (queue.length && !dead) {
            const wanted = stops[Math.round(target)].set, next = queue.includes(wanted) ? wanted : queue[0]; queue.splice(queue.indexOf(next), 1);
            await (next === 'people' ? populate().catch((error) => console.warn('The people of the hotel could not come.', error)) : build(next)); await idle(); while (!dead && document.hidden) await new Promise((done) => setTimeout(done, 500));
        }
    };

    // ---------------------------------------------------------------- the rails: where the camera is between two stops
    const pose = (i) => sets[stops[i].set]?.cameras[stops[i].camera], bend = (points) => new THREE.CatmullRomCurve3(points, false, 'catmullrom', .6);
    const walk = (i) => path[i] ??= (() => { const a = pose(i), b = pose(i + 1), via = stops[i].via || []; return { pos: bend([a.pos, ...via.map((v) => v[0]), b.pos]), look: bend([a.look, ...via.map((v) => v[1]), b.look]) }; })();
    const along = { pos: bend(ALONG.pos), look: bend(ALONG.look) }, put = (pos, look, fov) => { here.pos.copy(pos); here.look.copy(look); here.fov = fov; };
    const inCab = (from, to, k, yaw, pitch, fov) => { const p = V(...from).lerp(V(...to), k); lift.group.localToWorld(here.look.copy(ahead(p, yaw, pitch))); lift.group.localToWorld(here.pos.copy(p)); here.fov = fov; };
    const enter = (i, k) => { const to = pose(i); here.pos.lerpVectors(DOORSTEP[0], to.pos, k); here.pos.x = lerp(DOORSTEP[0].x, to.pos.x, smoothstep(-here.pos.z, Math.max(1.2, -to.pos.z - 1.15), -to.pos.z)); here.look.lerpVectors(DOORSTEP[1], to.look, smoothstep(k, .1, 1)); here.fov = lerp(62, to.fov, k); }; // past the bathroom wall before it turns aside
    /** Fills ``here``. {place: where that is, set, fade, door, open: lift doors, level: of the lift} */
    const locate = () => {
        const i = Math.min(Math.floor(now), stops.length - 1), f = clamp((now - i - HOLD) / (1 - 2 * HOLD), 0, 1), j = Math.min(i + 1, stops.length - 1), from = pose(i), to = pose(j), at = { set: stops[i].set, place: stops[i].room ? 'room' : 'hall', fade: 0, door: 0, open: i === RIDE ? 1 : 0, level: 0 };
        if (!from) return { ...at, fade: 1 };
        if (f === 0 || i === j) { put(from.pos, from.look, from.fov); return at; }
        if (i !== RIDE && f === 1 && to) { put(to.pos, to.look, to.fov); return { ...at, set: stops[j].set, place: stops[j].room ? 'room' : 'hall', open: j === RIDE ? 1 : 0 }; }
        if (i === RIDE) { // into the cab, up, along the corridor and through the door
            if (!lift || !glasses) { put(from.pos, from.look, from.fov); return { ...at, fade: smoothstep(f, 0, .2) }; }
            const turn = smootherstep(f, .13, .24), up = f > .44; if (up !== (lift.group.position.x > 0)) liftTo(up ? LIFT_UP : LIFT_DOWN);
            if (f < .13) { const k = smootherstep(f, 0, .13); inCab([0, 1.6, .9], [0, 1.6, -1.5], k, PI, 0, lerp(from.fov, 68, k)); here.pos.lerp(from.pos, 1 - Math.min(1, k * 1.15)); here.look.lerp(from.look, 1 - smoothstep(k, 0, .6)); return at; }
            if (f < .66) { inCab([0, 1.6, -1.5], [0, 1.6, -1.96], turn, PI + turn * PI, .07 * smoothstep(f, .2, .3) * (1 - smoothstep(f, .56, .64)), 68); return { set: up ? 'corridor' : 'lobby', place: up ? 'cab' : 'hall', fade: 0, door: 0, open: up ? smootherstep(f, .59, .66) : 1 - smootherstep(f, .2, .27), level: floors * smootherstep(f, .27, .57), ride: smoothstep(f, .26, .3) * (1 - smoothstep(f, .54, .58)) }; }
            const k = clamp((f - .66) / .24, 0, 1), start = V(); lift.group.localToWorld(start.set(0, 1.6, -1.96)); const s = smoothstep(k, 0, .22) * .22 + Math.max(0, k - .22);
            if (k < 1) { along.pos.getPoint(clamp((s - .12) / .88, 0, 1), here.pos); along.look.getPoint(clamp((s - .12) / .88, 0, 1), here.look); if (s < .12) here.pos.lerpVectors(start, ALONG.pos[0], s / .12); here.fov = lerp(68, 62, k); } else if (to) enter(j, smootherstep(f, .9, 1)); else put(...DOORSTEP, 62);
            return { set: 'corridor', beyond: stops[j].set, place: f > .985 && to ? 'room' : 'corridor', fade: to ? 0 : smoothstep(f, .84, .9), door: smootherstep(f, .84, .94), number: 0, open: 1 - smoothstep(f, .74, .8), level: floors };
        }
        if (stops[i].room) { // out of one room, and through the door of the next
            if (f < .3) { put(from.pos, from.look, from.fov); here.pos.addScaledVector(V().subVectors(from.look, from.pos).setY(0).normalize(), -f * 1.2); return { ...at, fade: smoothstep(f, .02, .28) }; }
            if (!to || !upper) return { ...at, set: stops[j].set, fade: 1 }; const door = smootherstep(f, .36, .66); enter(j, smootherstep(f, .5, 1)); if (f < .5) put(DOORSTEP[0].clone().setZ(lerp(1.75, 1.5, smoothstep(f, .3, .5))), DOORSTEP[1], 62);
            return { set: 'corridor', beyond: stops[j].set, place: f > .94 ? 'room' : 'corridor', fade: 1 - smoothstep(f, .31, .42), door, number: j - RIDE - 1, open: 0, level: floors };
        }
        if (!to) { put(from.pos, from.look, from.fov); return { ...at, fade: smoothstep(f, 0, .3) }; }
        const k = smootherstep(f, 0, 1), w = walk(i); w.pos.getPoint(k, here.pos); w.look.getPoint(k, here.look); here.fov = lerp(from.fov, to.fov, k); return { ...at, set: here.pos.x > 12 ? 'restaurant' : 'lobby', open: j === RIDE ? smootherstep(f, .8, 1) : 0 };
    };

    // ---------------------------------------------------------------- off the rails: the opening glide, a closer look, or on foot. Going over from one to the next is a flight, or a blink where a wall is between
    let over = null, change = null; const foot = { pos: V(), look: V(), fov: 62, yaw: 0, pitch: 0, way: [], going: V(), keys: new Set() };
    const switchTo = (next, { dip = false, seconds = 1.7 } = {}) => { if (playing() !== (next?.view === 'piano')) sitDown(!playing()); change = { from: { pos: eye.pos.clone(), look: eye.look.clone(), fov: eye.fov }, to: next, k: 0, dip, seconds: dip ? 1 : seconds }; over = next; stage.turn.tx = stage.turn.ty = 0; };
    const back = (options) => { if (over) switchTo(null, options); };
    const area = () => over === foot ? foot.area : isRoom(stops[Math.round(now)].set) ? stops[Math.round(now)].set : 'house';
    const survey = () => { // the plan of the floor the visitor is on: taken when it is first needed
        const at = area(), house = at === 'house'; if (plans[at] || !sets.restaurant?.ready || !sets[house ? 'lobby' : at]?.ready) return plans[at];
        const ready = () => { arrange(house ? 'lobby' : at); sets.lobby.outside.visible = sets.lobby.near.visible = sets.lobby.garden.visible = true; };
        plans[at] = createPlan(stage.renderer, scene, house ? [-12.6, 30.6, -16.6, 23.4] : [at === 'suite' ? -7.9 : -2.8, 2.8, -11, .3], { hide: [bay.group, ring], ready, done: restore, body: house ? .26 : .2, cell: house ? .1 : .05 }); return plans[at];
    };
    const stepOff = (at) => { // from the rails to the floor
        if (over === foot) return true; const plan = survey(), start = plan?.nearest(at || eye.pos, 3); if (!plan || !start || cut) return false; const { yaw, pitch } = angles(eye.pos, eye.look);
        Object.assign(foot, { area: area(), yaw, pitch: clamp(pitch, -.35, .3), way: [] }); foot.pos.copy(start).setY(EYE); foot.going.set(0, 0, 0); switchTo(foot, { dip: Boolean(at) || start.distanceTo(eye.pos.clone().setY(0)) > 2.5, seconds: .9 }); return true;
    };
    const walkTo = (at) => { const goal = survey()?.nearest(at, 1.2); if (!goal || !stepOff()) return false; const way = plans[foot.area].way(foot.pos, goal); if (!way) return false; foot.way = way; foot.long = way.reduce((sum, p, i) => sum + p.distanceTo(i ? way[i - 1] : foot.pos.clone().setY(0)), 0); return true; };
    const onFoot = (dt) => {
        const plan = plans[foot.area], { keys, pos, going } = foot, wish = V(), turn = stage.turn; foot.yaw += turn.tx; foot.pitch = clamp(foot.pitch + turn.ty, -.75, .75); if (Math.abs(turn.tx) > .002) foot.free = 1.2; turn.x = turn.y = turn.tx = turn.ty = 0; foot.free = Math.max(0, (foot.free || 0) - dt);
        if (keys.size) { foot.way = []; const f = keys.has('w') - keys.has('s'), s = keys.has('a') - keys.has('d'); wish.set(Math.sin(foot.yaw) * f + Math.cos(foot.yaw) * s, 0, Math.cos(foot.yaw) * f - Math.sin(foot.yaw) * s).normalize().multiplyScalar(2.2); } else if (foot.way.length) {
            const [next] = foot.way, last = foot.way.length === 1, d = Math.hypot(next.x - pos.x, next.z - pos.z); if (d < (last ? .06 : .3)) foot.way.shift(); else wish.set(next.x - pos.x, 0, next.z - pos.z).multiplyScalar((last ? Math.min(clamp(foot.long / 4, 1.7, 3.4), d * 2.6 + .1) : clamp(foot.long / 4, 1.7, 3.4)) / d);
            const heading = Math.atan2(next.x - pos.x, next.z - pos.z); if (d > .5 && !foot.free) { foot.yaw += short(heading - foot.yaw) * (1 - Math.exp(-dt * 2.4)); foot.pitch *= Math.exp(-dt * 1.2); }
        }
        going.lerp(wish, 1 - Math.exp(-dt * 8)); const x = pos.x + going.x * dt, z = pos.z + going.z * dt, free = plan.clear(x, z) || !plan.clear(pos.x, pos.z) || foot.way.length; // along a found way the corners may be cut
        if (free || plan.clear(x, pos.z)) pos.x = x; if (free || plan.clear(pos.x, z)) pos.z = z; pos.y = EYE + Math.sin(walked * 4.4) * .011 * Math.min(1, going.length()); foot.look.copy(ahead(pos, foot.yaw, foot.pitch));
    };

    // ---- pointing at the floor
    const ring = new THREE.Group(), flat = (color) => new THREE.MeshBasicMaterial({ color, transparent: true, depthWrite: false, toneMapped: false, polygonOffset: true, polygonOffsetFactor: -8, polygonOffsetUnits: -40 }), glow = flat(0xff5a30), edge = flat(0x14103c), pointer = { at: null, down: null }, ray = new THREE.Raycaster();
    for (const [shape, look] of [[new THREE.RingGeometry(.19, .24, 48), glow], [new THREE.RingGeometry(.24, .27, 48), edge], [new THREE.CircleGeometry(.055, 24), glow]]) ring.add(new THREE.Mesh(shape.rotateX(-PI / 2), look)); ring.visible = false; ring.position.y = .02; ring.renderOrder = 3; scene.add(ring);
    const floorAt = ({ x, y }) => { // the free spot under the pointer, unless something stands in front of it
        const plan = survey(); if (!plan) return null; const box = canvas.getBoundingClientRect(); ray.setFromCamera(new THREE.Vector2((x - box.left) / box.width * 2 - 1, 1 - (y - box.top) / box.height * 2), camera); const { origin, direction } = ray.ray; if (direction.y > -.02) return null;
        const hit = origin.clone().addScaledVector(direction, origin.y / -direction.y); return hit.distanceTo(origin) < 26 && plan.clear(hit.x, hit.z) && plan.seen(origin, hit) ? hit : null;
    };
    const gone = new AbortController(), on = (el, type, fn) => el.addEventListener(type, fn, { signal: gone.signal });

    // ---- at the piano: a finger or the mouse on the keys (gliding from one to the next), or the computer's own keys
    const fingers = new Map(), playing = () => over?.view === 'piano'; let lesson = null; // fingers: who holds which key; lesson: the notes still to play
    const teach = (notes) => { lesson = notes; sets.lobby.piano.show(notes?.[0]); };
    const letGo = (who) => { const f = fingers.get(who); if (!f) return; fingers.delete(who); f.stop(); if (f.midi && ![...fingers.values()].some((o) => o.midi === f.midi)) sets.lobby.piano.release(f.midi); };
    const strike = (who, midi, strength = .3) => {
        if (fingers.get(who)?.midi === midi) return; const known = fingers.has(who); letGo(who); if (!midi) { if (known) fingers.set(who, { midi: null, stop() {} }); return; } sound.makeRoom(true); fingers.set(who, { midi, stop: sound.note(midi, strength) }); sets.lobby.piano.press(midi);
        if (lesson && midi === lesson[0]) { teach(lesson.slice(1)); if (!lesson.length) { sets.lobby.piano.show(null); sound.applause(); } }
    };
    const keyAt = ({ clientX, clientY }) => { const box = canvas.getBoundingClientRect(); ray.setFromCamera(new THREE.Vector2((clientX - box.left) / box.width * 2 - 1, 1 - (clientY - box.top) / box.height * 2), camera); return sets.lobby.piano.under(ray.ray); };
    on(canvas, 'pointerdown', (ev) => { if (playing()) { canvas.setPointerCapture(ev.pointerId); fingers.set(ev.pointerId, { midi: null, stop() {} }); strike(ev.pointerId, keyAt(ev)); } }); on(canvas, 'pointermove', (ev) => { if (!playing()) return; if (fingers.has(ev.pointerId)) strike(ev.pointerId, keyAt(ev)); canvas.style.cursor = keyAt(ev) ? 'pointer' : ''; });
    for (const type of ['pointerup', 'pointercancel']) on(canvas, type, (ev) => letGo(ev.pointerId)); on(window, 'blur', () => [...fingers.keys()].forEach(letGo)); on(window, 'keyup', (ev) => letGo(ev.code));
    on(window, 'keydown', (ev) => { const midi = playing() && TYPED[ev.code]; if (!midi || ev.repeat || ev.ctrlKey || ev.metaKey || ev.altKey || ev.target.closest('input, textarea, select, [contenteditable]')) return; ev.preventDefault(); strike(ev.code, midi, ev.shiftKey ? .42 : .3); });
    const sitDown = (yes) => { const { piano } = sets.lobby; stage.held = yes; canvas.style.touchAction = yes ? 'none' : 'pan-y'; canvas.style.cursor = ''; piano.letters.visible = yes && !stage.small; if (!yes) { [...fingers.keys()].forEach(letGo); teach(null); sound.makeRoom(false); } };

    on(canvas, 'pointermove', (ev) => { pointer.at = ev.pointerType === 'mouse' ? { x: ev.clientX, y: ev.clientY } : null; if (pointer.down && Math.hypot(ev.clientX - pointer.down.x, ev.clientY - pointer.down.y) > 7) pointer.down = null; }); on(canvas, 'pointerleave', () => { pointer.at = null; });
    on(canvas, 'pointerdown', (ev) => { pointer.down = { x: ev.clientX, y: ev.clientY }; if (over?.glide) back({ seconds: 1.4 }); }); on(canvas, 'pointerup', () => { const spot = pointer.down && steady() && !playing() && floorAt(pointer.down); pointer.down = null; if (spot && walkTo(spot)) { ring.position.set(spot.x, .02, spot.z); ring.ping = 1; } });
    const KEYS = { KeyW: 'w', KeyA: 'a', KeyS: 's', KeyD: 'd' }; on(window, 'keydown', (ev) => { const k = KEYS[ev.code]; if (k && !playing() && !ev.ctrlKey && !ev.metaKey && !ev.altKey && !ev.target.closest('input, textarea, select, [contenteditable]') && steady() && stepOff()) foot.keys.add(k); }); on(window, 'keyup', (ev) => foot.keys.delete(KEYS[ev.code])); on(window, 'blur', () => foot.keys.clear());

    // ---------------------------------------------------------------- one frame
    const screen = V(), level = { pearl: 1.35, lamp: 3, cove: kit.mat.cove.emissiveIntensity }, steady = () => !cut && now === target && dark < .1 && sets.lobby.ready;
    frame = (t, dt) => {
        if (!sets.lobby?.ready) return;
        if (Math.abs(target - now) > 1.3) cut ??= { k: 0 }; // far jump: go dark, change place, light up again
        if (!cut) { const i = Math.min(Math.floor(Math.min(now, target)), stops.length - 1), part = now - Math.floor(now), rest = part < HOLD || part > 1 - HOLD, most = rest ? 1.1 : (1 - 2 * HOLD) / stops[i].seconds; now += clamp((target - now) * 6, -most, most) * dt; } else if (cut.k < 1) { cut.k = Math.min(cut.k + dt * 2.6, 1); if (cut.k === 1) { now = target; service?.serve(); if (playing()) sitDown(false); over = change = null; } } else if (sets[stops[Math.round(now)].set]?.ready) cut = null;
        if (Math.abs(target - now) < .002) now = target;
        const at = locate(), resting = now === target && !cut; let want = cut ? cut.k : at.fade;
        if (over?.glide) { over.k = Math.min(over.k + dt / GLIDING, 1); const u = GLIDE.findLastIndex(([s]) => s <= over.k * GLIDING), p = u + 1 < GLIDE.length ? (u + (over.k * GLIDING - GLIDE[u][0]) / (GLIDE[u + 1][0] - GLIDE[u][0])) / (GLIDE.length - 1) : 1; glide[0].getPoint(p, over.pos); glide[1].getPoint(p, over.look); if (over.k === 1) over = null; }
        if (over === foot) onFoot(dt);
        const goal = over || here; if (change) { change.k = Math.min(change.k + dt / change.seconds, 1); const k = change.dip ? (change.k < .5 ? 0 : 1) : smootherstep(change.k, 0, 1), { from } = change; eye.pos.lerpVectors(from.pos, goal.pos, k); eye.look.lerpVectors(from.look, goal.look, k); eye.fov = lerp(from.fov, goal.fov, k); if (change.dip) want = Math.max(want, 1 - smoothstep(Math.abs(change.k - .5), .08, .42)); if (change.k === 1) change = null; } else { eye.pos.copy(goal.pos); eye.look.copy(goal.look); eye.fov = goal.fov; }
        const down = at.place === 'hall', set = down ? (eye.pos.x > 12 ? 'restaurant' : 'lobby') : at.place === 'room' ? at.beyond || at.set : at.set, ready = sets[set]?.ready; if (!ready) want = 1;
        dark = cut ? want : want > dark ? Math.min(want, dark + dt * 5) : Math.max(want, dark - dt * 2.6); onFade?.(dark);
        if (!ready) return;
        if (set !== shown) { if (isRoom(set) || isRoom(shown || 'corridor')) arrange(set); shown = set; } light(set);
        if (sets[set].dated) { surround(set); restore(); } // reflections of the new sky

        // light: the hour, and the lamps of the hotel, which the visitor can put out
        const outside = down ? smoothstep(eye.pos.z, -1, 4) : 0, flicker = Math.sin(t * 9) * Math.sin(t * 5.3); daylight.update(bay, outside); dim = clamp(dim + (dimmed && !down ? dt : -dt) * 1.6, 0, 1); const on_ = 1 - dim * .93; kit.lampLight.value *= on_; key.intensity = (sets[set].lamp?.power || 0) * on_;
        stage.renderer.toneMappingExposure = lerp(.8, .74, daylight.level) * (1 + dim * .5); kit.mat.pearl.emissiveIntensity = level.pearl * on_ * (1 + .04 * Math.sin(t * 3.1) * Math.sin(t * 1.7)); kit.mat.lamp.emissiveIntensity = level.lamp * on_ * (1 + .12 * flicker); kit.mat.cove.emissiveIntensity = level.cove * on_;

        // camera: a slow sway while it rests, a step while it walks; the picture moves aside for the text
        const strolling = over === foot, side = strolling || over?.glide || playing() || !resting ? 0 : clamp(now, 0, 1), wide = camera.aspect > 1.25, ease_ = 1 - Math.exp(-dt * 2.2); const menu = over?.view === 'dish' || over?.view === 'drink'; stage.shift.x = lerp(stage.shift.x, wide ? (menu ? -.12 : .085 * side) : 0, ease_); stage.shift.y = lerp(stage.shift.y, wide ? 0 : (menu ? .02 : .13) * side, ease_);
        if (!resting && !over) { stage.turn.tx *= Math.exp(-dt * 3); stage.turn.ty *= Math.exp(-dt * 3); } const moved = Math.hypot(eye.pos.x - stood.x, eye.pos.z - stood.z); stood.copy(eye.pos); if (moved < .5 && !change && !over?.glide && at.place !== 'cab') { const before = Math.floor(walked / .74); walked += moved; if (Math.floor(walked / .74) > before) sound.step(); }
        const aside = V(eye.look.z - eye.pos.z, 0, eye.pos.x - eye.look.x).normalize(), rest = resting && !over && !change ? 1 : 0; sway = lerp(sway, rest, 1 - Math.exp(-dt * .8)); const from = eye.pos.clone().addScaledVector(aside, Math.sin(t * .24) * .11 * sway).setY(eye.pos.y + Math.sin(t * .5) * .014 + (at.place === 'cab' ? .002 * Math.sin(t * 40) * (at.ride || 0) : 0));
        stage.follow(from, eye.look, eye.fov); bay.update(t); sets.lobby.update(t, dt); camera.position.copy(from); camera.lookAt(eye.look); camera.rotateY(stage.turn.x); camera.rotateX(stage.turn.y); camera.updateMatrixWorld();

        // draw only what can be seen from here
        frustum.setFromProjectionMatrix(sight.multiplyMatrices(camera.projectionMatrix, camera.matrixWorldInverse)); stage.floor = at.place === 'corridor' || at.place === 'cab' ? null : 0;
        if (down) {
            const { x, z } = eye.pos, through = frustum.intersectsBox(ARCHWAY); sets.lobby.group.visible = x < 12 || through; if (sets.restaurant?.ready) sets.restaurant.group.visible = x > 12 || (through && z < 2); sets.lobby.outside.visible = z > -1 || frustum.intersectsBox(FRONT); sets.lobby.near.visible = z < 11; sets.lobby.garden.visible = z > .5; stage.unmirrored = z > 5 ? [sets.lobby.inside] : []; bay.group.visible = z > -1 || x > 4 || sets.lobby.outside.visible;
            sets.lobby.openLift(at.open); if (lift && glasses) { lift.group.visible = x < 2 && z < 0; lift.set(at.open, at.level); }
        } else {
            const landing = at.place !== 'room', door = at.door || 0, next = sets[at.beyond || set]; if (upper) upper.visible = landing; if (lift) { lift.group.visible = landing; lift.set(at.open, at.level); }
            for (const [other, s] of Object.entries(sets)) if (isRoom(other) && other !== 'corridor') s.group.visible = s === next && s.ready && (!landing || door > 0); if (sets.corridor) { sets.corridor.open(door); if (at.number !== undefined) sets.corridor.plate(at.number); } if (next?.door) next.door.visible = !landing; bay.group.visible = !landing || door > 0; stage.unmirrored = [];
        }
        service?.update(t, dt); life?.update(dt, camera, down ? (outside > 0 || sets.lobby.outside.visible ? ['garden', 'lobby', 'restaurant'] : ['lobby', 'restaurant']) : at.place === 'corridor' ? ['corridor'] : [], down ? (outside > .5 ? (daylight.level > .5 ? 'noon' : 'garden') : set === 'restaurant' ? 'dining' : 'hall') : at.place);
        opened = at.place === 'cab' ? 1 : at.open; const glass = stage.glass, close = glass && !over?.glide && glass.at.distanceTo(eye.pos) < 3.4; visitor?.update(dt, camera, glass);
        const sea = down ? smoothstep(eye.pos.x, 12, 30) + outside * .5 : at.place === 'room' ? smoothstep(-eye.pos.z, 4, 10.5) * .9 + .12 : 0, grand = Math.hypot(eye.pos.x - 8.4, eye.pos.z + 12.6); sound.update({ sea, open: down ? Math.max(outside, smoothstep(eye.pos.x, 24, 31)) : at.place === 'room' ? smoothstep(-eye.pos.z, 7.5, 10) : 0, piano: down ? clamp(1.15 - grand / 26, 0, 1) * (1 - outside * .7) : 0, motor: at.ride || 0, day: daylight.level });

        // labels on things, and what people say
        const calm = dark < .05 && !change && (resting && !over || strolling), nearest = Math.round(now);
        for (const spot of spots) {
            const p = calm && !told && (strolling ? spot.stop ? !isRoom(foot.area) : isRoom(foot.area) : !spot.stop ? stops[nearest].room : spot.stop.includes(nearest)) && sets[spot.stop ? stops[spot.stop[0]].set : stops[nearest].set]?.anchors[spot.anchor]; let seen = false;
            if (p) { screen.copy(p).project(camera); seen = screen.z < 1 && Math.abs(screen.x) < .92 && Math.abs(screen.y) < .8 && (!strolling || (p.distanceTo(eye.pos) < 7 && plans[foot.area].seen(eye.pos, p))); if (seen) pin(spot.el); } spot.el.classList.toggle('is-on', Boolean(seen));
        }
        if (told && performance.now() > told.until) told = null;
        for (const { el, role } of says) { let seen = false; if (told && told.actor.role === role && told.actor.mesh.visible && !over?.glide) { screen.copy(told.actor.joint('head', V(0, .3, 0))).project(camera); seen = screen.z < 1 && Math.abs(screen.x) < .9; if (seen) pin(el); } el.classList.toggle('is-on', seen); }

        // the ring under the pointer
        const spot = pointer.at && !pointer.down && steady() && !change && !over?.glide && !playing() ? floorAt(pointer.at) : null; ring.ping = Math.max(0, (ring.ping || 0) - dt * 1.4); if (spot && !ring.ping) ring.position.set(spot.x, .02, spot.z); ring.visible = Boolean(spot || ring.ping); ring.scale.setScalar(Math.max(1, ring.position.distanceTo(eye.pos) / 4) * (1 + ring.ping * 1.2 + .05 * Math.sin(t * 4))); glow.opacity = edge.opacity = ring.ping || .9; if (!playing()) canvas.style.cursor = spot ? 'pointer' : '';
        const is = { stop: Math.round(target), resting: resting && !over?.glide, walking: strolling, area: area(), lights: !dimmed, playing: playing(), lesson: lesson && lesson.length, mirror: Boolean(visitor && close && !change && dark < .1 && (resting || strolling)) }, words = JSON.stringify(is); if (words !== state) { state = words; onState?.(is); }
    };
    const pin = (el) => { el.style.translate = `${((screen.x + 1) / 2 * canvas.clientWidth).toFixed(1)}px ${((1 - screen.y) / 2 * canvas.clientHeight).toFixed(1)}px`; };

    await build('lobby'); queue.splice(queue.indexOf('lobby'), 1); dark = 0; over = { glide: true, k: 0, pos: GLIDE[0][1].clone(), look: GLIDE[0][2].clone(), fov: 48 }; eye.pos.copy(over.pos); stage.start();
    idle().then(stock);
    return {
        stage, stops, sound,
        /**
         * ``at``: how far the page is scrolled, in stops. The camera sets off once it is clearly on the way to another stop, and then
         * walks all the way. Only the way the page moves decides: one that lies still between two stops keeps the stop it has.
         */
        go(at) {
            if (placed && Math.abs(at - asked) < .04) return;
            const near = Math.round(at), goal = !placed || Math.abs(at - near) < .1 ? near : at > asked ? Math.max(target, Math.ceil(at - .32)) : Math.min(target, Math.floor(at + .32)); target = clamp(goal, 0, stops.length - 1);
            if (!placed) { now = target; placed = true; if (target) over = null; } else if (over) this.rejoin(); asked = at;
        },
        /** From wherever the visitor wandered back to the stop. */
        rejoin() { service?.serve(); back(over === foot ? { dip: eye.pos.distanceTo(here.pos) > 5 } : { seconds: 1.4 }); },
        /** Straight to the stop that is being walked to. */
        skip() { if (now !== target) cut ??= { k: 0 }; else if (over?.glide) back({ seconds: 1 }); },
        /** A closer look inside the stop; '' steps back. */
        look(view) { if (view !== 'dish' && view !== 'drink') service?.serve(); const to = view && sets[stops[Math.round(target)].set]?.cameras[view]; if (to) switchTo({ ...to, view }, { dip: [over?.view, view].includes('bath') }); else if (over?.view) back({ dip: over.view === 'bath' }); },
        /** Puts a dish (in the restaurant) or a drink (at the bar) of this name in front of the visitor; a hotel has its own menu, so the name says what it is. */
        serve(name) { const { camera: at } = stops[Math.round(target)], spot = sets.restaurant?.serving[at]; if (!spot) return; service.serve(name, spot, isDrink(name, at === 'bar')); const view = at === 'bar' ? 'drink' : 'dish'; if (over?.view !== view) this.look(view); },
        /** Things that can be used: 'bell', 'lights', and at the piano 'lesson' and 'music' (the hotel plays), at a looking glass 'wave' and 'change' (who one is). */
        use(thing) { if (thing === 'wave' || thing === 'change') visitor?.[thing](); if (thing === 'bell') { sound.bell(); life?.ring(); } if (thing === 'lesson') { sound.makeRoom(true); teach(LESSON); } if (thing === 'music') { teach(null); sound.play(); } if (thing === 'lights') dimmed = !dimmed; },
        /** The floor plan of this place: {picture, box}, and where the visitor stands on it. */
        plan: survey, get where() { return { x: eye.pos.x, z: eye.pos.z, yaw: Math.atan2(eye.look.x - eye.pos.x, eye.look.z - eye.pos.z) + stage.turn.x }; },
        /** To a point of the plan: on foot when it is near, otherwise in a blink. */
        visit(x, z) { const goal = survey()?.nearest(V(x, 0, z), 2.5); if (!goal || !steady()) return; if (over === foot && goal.distanceTo(foot.pos) > 9) { over = null; stepOff(goal); } else if (over !== foot) stepOff(goal); else walkTo(goal); },
        sky: daylight.set, get at() { return now; }, get ready() { return Object.keys(sets).filter((s) => sets[s].ready); }, get life() { return life; }, dispose() { dead = true; gone.abort(); sound.dispose(); stage.dispose(); },
    };
}
