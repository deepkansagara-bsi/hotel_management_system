// A guest's whole stay, told by scrolling. Every frame is worked out from the story time alone, so it runs forwards
// and backwards; the page says where in the story it should be and a light spring carries the picture there, never faster than people move. Three places: "down" (garden, lobby, desk, lift), "up" (lift, corridor, room, balcony) and the restaurant.
import { can3D, createStage, THREE } from './kit.js';
import { Actor, dressed, footShadows, heading, lightPeople, loadPeople } from './people.js';
import { buildProps } from './props.js';
import { buildLift } from './lift.js';
import { buildCorridor } from './corridor.js';
import { buildLobby } from './lobby.js';
import { buildRestaurant } from './restaurant.js';
import { STEM } from './table.js';
import { buildRoom, roomStyle } from './room.js';
import { buildBay } from './bay.js';

const { clamp, lerp } = THREE.MathUtils, V = (x = 0, y = 0, z = 0) => new THREE.Vector3(x, y, z), PI = Math.PI;
const soft = (k) => { k = clamp(k, 0, 1); return k * k * (3 - 2 * k); };
const ramp = (T, from, seconds = 1) => soft((T - from) / seconds);
const last = (list, T) => list.reduce((found, item) => item[0] <= T ? item : found, list[0]);

export { can3D };
/** Chapters start here (seconds); the last number is the end. The page reads them for its rail. */
export const CHAPTERS = [0, 10, 23.4, 31.4, 41, 54, 64, 82, 94, 107, 115.6, 126], END = 138;
/** What the clock says (hours since the midnight before arrival) at a moment of the story. Two nights pass between dinner and breakfast. */
const CLOCK = [[0, 17.6], [10, 17.75], [54, 18.05], [63.9, 18.4], [64, 20], [81.9, 21], [82, 22.5], [93.9, 54.7], [94, 54.8], [106.9, 55.2], [107, 55.8], [126, 56.4], [126.1, 57.4], [END, 58]];
const hourAt = (T) => { const i = Math.max(CLOCK.findIndex(([t]) => t >= T), 1), [a, from] = CLOCK[i - 1], [b, to] = CLOCK[i]; return lerp(from, to, clamp((T - a) / (b - a), 0, 1)); };

// ---------------------------------------------------------------- camera: [start, place, light, from, to, exposure] with views as [x, y, z, looks at x, y, z, field of view]
const ROOM = V(1.12, 0, -10), inRoom = (x, y, z) => [ROOM.x - z, y, ROOM.z + x]; // the room set is turned a quarter: its −Z is +X here
const view = (from, at, fov) => [...inRoom(...from), ...inRoom(...at), fov];
const SHOTS = [
    [0, 'garden', 'garden', [-3.5, 1.15, 20.5, -.2, 2.2, 4, 46], [-2.9, 1.45, 16.8, -.1, 1.75, 4, 42]],
    [4.5, 'garden', 'garden', [-.95, 1.5, 3.0, .75, 1.15, 9, 36], [-.75, 1.52, 2.2, .5, 1.3, 8, 34]],
    [7.3, 'hall', 'hall', [-1.75, 1.4, -5.0, .35, 1.4, 1, 46], [-1.6, 1.45, -6.2, .3, 1.3, 0, 43], .8],
    [10, 'hall', 'hall', [2.9, 1.75, -6.9, -.2, 1.55, -13.6, 46], [2.2, 1.6, -8.4, -.1, 1.4, -13.4, 42]],
    [13.4, 'hall', 'hall', [1.15, 1.62, -10.75, -.25, 1.28, -13.9, 34], [1.05, 1.6, -11.0, -.35, 1.27, -13.9, 32]],
    [16.8, 'hall', 'hall', [.55, 1.5, -12.5, -.62, 1.2, -13.95, 44], [.4, 1.48, -12.6, -.6, 1.22, -13.95, 40]],
    [19.3, 'hall', 'hall', [1.75, 1.5, -11.25, .05, 1.2, -13.0, 34], [1.6, 1.46, -11.5, .05, 1.2, -12.95, 30]],
    [23.4, 'hall', 'hall', [-1.7, 1.45, -8.7, 1.05, .85, -11.6, 42], [-1.2, 1.4, -8.9, 1.2, .85, -11.4, 40]],
    [28, 'hall', 'hall', [-5.2, 1.45, -10.0, -.6, 1.25, -11.2, 46], [-6.3, 1.5, -10.2, -2.2, 1.15, -10.9, 44]],
    [31.4, 'hall', 'hall', [-8.0, 1.55, -11.9, -12.1, 1.3, -13.8, 46], [-8.5, 1.55, -12.2, -12.4, 1.3, -13.85, 42]],
    [34.9, 'cab', 'cab', [.05, 1.42, .16, 0, 1.36, 2.2, 78], [-.05, 1.45, .2, 0, 1.4, 2.2, 74]],
    [37, 'cab', 'cab', [0, 1.62, 2.12, 0, 1.78, 0, 70], [0, 1.62, 2.08, 0, 1.62, 0, 66]],
    [39.2, 'corridor', 'corridor', [.3, 1.35, -4.4, -.02, 1.4, 0, 46], [.4, 1.4, -5.2, -.02, 1.25, 0, 44]],
    [41, 'corridor', 'corridor', [.12, 1.3, -8.4, 0, 1.3, -3, 46], [.05, 1.35, -11.2, .02, 1.2, -5, 42]],
    [44.4, 'corridor', 'corridor', [-.72, 1.55, -12.3, .75, 1.2, -9.7, 46], [-.7, 1.55, -12.0, .85, 1.2, -9.8, 44]],
    [47.4, 'room', 'room', view([-.75, 1.5, -7.4], [.15, 1.2, 0], 50), view([-.7, 1.5, -7.9], [.2, 1.1, -1], 50)],
    [51, 'room', 'room', view([.1, 1.6, -1.5], [.15, 1.15, -9], 56), view([-.1, 1.6, -2.5], [.1, 1.2, -9], 54)],
    [54, 'room', 'balcony', view([.35, 1.5, -5.3], [-.05, 1.35, -11], 50), view([.2, 1.52, -7.1], [-.15, 1.4, -11], 46)],
    [57.6, 'room', 'balcony', view([-1.5, 1.62, -9.35], [1.35, 1.42, -14], 56), view([-1.35, 1.6, -9.4], [1.15, 1.45, -14], 50)],
    [61, 'room', 'balcony', view([1.1, 1.5, -10.6], [-.3, 1.47, -10.42], 40), view([.95, 1.52, -10.75], [-.3, 1.5, -10.45], 36)],
    [64, 'dining', 'dining', [12.7, 1.75, -8.1, 24, 1.95, -7.4, 58], [14.9, 1.65, -8.1, 24, 1.8, -7.3, 52]],
    [68.4, 'dining', 'dining', [15.9, 1.55, -8.35, 18.3, 1.3, -7.0, 44], [16.2, 1.52, -8.3, 18.4, 1.32, -6.9, 40]],
    [71.4, 'dining', 'dining', [22.3, 1.52, -5.35, 25, 1.02, -6.2, 48], [22.65, 1.5, -5.5, 25, 1.0, -6.22, 44]],
    [76.4, 'dining', 'dining', [23.3, 1.46, -5.5, 24.95, .98, -6.22, 52], [23.42, 1.44, -5.55, 24.95, .97, -6.2, 47]],
    [79.2, 'dining', 'dining', [23.7, 1.42, -5.5, 25.05, 1.02, -6.2, 46], [23.82, 1.38, -5.55, 25.05, 1.05, -6.22, 41]],
    [82, 'room', 'balcony', view([.35, 1.62, -9.3], [.9, 2.3, -16], 60), view([-.1, 1.7, -10.3], [.7, 2.9, -16], 56)],
    [94, 'room', 'morning', view([-.1, 1.55, -3.55], [-1.75, 1.22, -5.1], 46), view([-.3, 1.52, -3.8], [-1.75, 1.28, -5.1], 42)],
    [98, 'room', 'morning', view([-.85, 1.55, -8.4], [.15, 1.1, -2], 50), view([-.8, 1.5, -8.2], [.1, 1.05, -3], 46)],
    [102.4, 'room', 'morning', view([.5, 1.6, -4.5], [.45, 1.05, -7.4], 48), view([.5, 1.5, -4.9], [.45, 1.05, -7.4], 44)],
    [107, 'hall', 'hall', [-1.35, 1.66, -10.15, .1, 1.18, -12.9, 39], [-1.1, 1.6, -10.3, .1, 1.18, -12.9, 36]],
    [111.6, 'hall', 'hall', [.9, 1.5, -8.2, 0, 1.5, 4, 44], [.6, 1.55, -6.4, 0, 1.45, 6, 40], .74],
    [115.6, 'garden', 'dawn', [-1.2, 1.55, 13.0, -.75, 1.3, 6, 40], [-1.25, 1.5, 12.3, -.9, 1.3, 6.5, 36]],
    [119, 'garden', 'dawn', [-.2, 1.6, 2.0, .05, 1.45, 14, 42], [-.05, 1.65, 2.7, .05, 1.6, 20, 38]],
    [122.6, 'garden', 'dawn', [.45, 1.45, 8.3, .02, 1.36, 4, 38], [.3, 1.55, 10.4, 0, 1.6, 4, 40]],
    [126, 'room', 'morning', view([-.75, 1.5, -6.3], [1.0, .9, -4.05], 46), view([-.6, 1.45, -6.1], [1.0, .9, -4.05], 42)],
    [130.6, 'room', 'morning', view([-1.0, 1.6, -8.3], [.55, 1.0, -2], 56), view([-.75, 1.55, -8.0], [.5, 1.02, -2], 52)],
    [134.4, 'corridor', 'corridor', [-.72, 1.5, -7.7, .85, 1.25, -9.9, 46], [-.05, 1.53, -9.0, 1, 1.5, -9.3, 34]],
];
const FRONT = [7.3, 28, 111.6]; // indoor shots that look out of the front doors
const HIGH = [13.4, 16.8, 19.3, 57.6, 61, 71.4, 76.4, 79.2, 82, 94, 107]; // shots that do not show the floor: no need to mirror it
const FADES = [10, 34.9, 47.4, 64, 82, 94, 98, 107, 115.6, 126, 134.4], DIP = .32; // dip to dusk between places; the story never comes to rest inside one

/**
 * Builds the story on a canvas. ``data``: {name, place, room, rooms, floor, floors}. Returns
 * {duration, time, seek, jump, dispose}; ``seek`` glides to a moment and cuts nearer when it is far off, ``jump`` cuts to it.
 * Waits between the heavy steps so that the page stays usable while it loads.
 */
export async function createJourney(canvas, data, { onTime } = {}) {
    let T = 0, goal = 0, speed = 0, clock = 0, idle = 0, settled = 0, show = () => {};
    const stage = createStage(canvas, { frame: (time, dt) => {
        const step = Math.min(dt, 1 / 30);
        clock = time;
        const far = goal - T, most = far < 0 ? 3 : lerp(1.35, 4, clamp((far - 6) / 14, 0, 1)); // forwards at walking pace, brisk when the page is well ahead; backwards is for finding a place again
        speed = clamp(speed + ((goal - T) * 30 - speed * 11) * step, -most, most); // a spring, damped just short of bouncing
        T = clamp(T + speed * step, 0, END);
        idle = Math.abs(speed) > .08 || Math.abs(goal - T) > .03 ? 0 : idle + dt;
        if (idle > .2) {
            const dip = FADES.find((f) => Math.abs(goal - f) < DIP + .1);
            if (dip !== undefined) goal = dip + (goal < dip ? -1 : 1) * (DIP + .1);
        }
        settled = clamp(settled + (idle > .2 ? dt * 1.8 : -dt * 3), 0, 1); // standing still: whoever is mid-step puts the foot down
        show(T);
        onTime?.(T, hourAt(T));
    } });
    const { kit, scene, small } = stage, pause = () => new Promise((done) => setTimeout(done, 16)), floor = Number(data.floor) || 1;
    const [people] = await Promise.all([loadPeople(() => small ? 512 : 1024), kit.ready(), document.fonts?.load("600 120px 'Space Grotesk'").catch(() => {})]);
    const lobby = buildLobby(kit, data); await pause();
    const restaurant = buildRestaurant(kit, { taken: TABLE.taken }); await pause();
    const lift = buildLift(kit, { floors: Math.max(Number(data.floors) || 1, floor) }), corridor = buildCorridor(kit, { number: data.room, numbers: data.rooms }); await pause();
    // The marks of the actors fit the standard and the deluxe room
    const style = roomStyle(data.bed, Number(data.size)), room = buildRoom(kit, { style: style === 'standard' ? style : 'deluxe' }); room.group.position.copy(ROOM); room.group.rotation.y = -PI / 2; await pause();
    const bay = buildBay(kit, { palms: small ? 12 : 26 }), up = new THREE.Group(); up.add(corridor.group, room.group); scene.add(lobby.group, restaurant.group, up, lift.group, bay.group); room.door.visible = false; await pause(); // the corridor has the door of this room
    scene.traverse((o) => { o.castShadow = false; }); // their light is baked; only people and props throw shadows

    // ---------------------------------------------------------------- cast and props
    const cast = {}, role = (name, ...at) => { const actor = cast[name] = new Actor(LOOKS[name] ? dressed(people[name], LOOKS[name]) : people[name], name, ...at); scene.add(actor.mesh); return actor; };
    const guest = role('guest', 1.28, 8.9, PI), clerk = role('receptionist', -.45, -14.02, 0), porter = role('bellhop', 2.2, -10.9, -1.9), waiter = role('waiter', ...R(0, 1.4), PI / 2), maid = role('housekeeper', ...R(0, .5), PI / 2);
    const extra = (name, x, z, yaw, seed) => { const actor = cast[`${name}2`] = new Actor(people[name], name, x, z, yaw, seed); scene.add(actor.mesh); return actor; }, barman = extra('waiter', 18.6, -14.62, .25, 3), diner = extra('receptionist', 17.31, -8.76, PI * .75, 8); // two more people at dinner
    const prop = buildProps(kit); scene.add(...Object.values(prop));
    const shades = footShadows(kit, scene);
    const sun = new THREE.DirectionalLight(0xffdfbd, .7); sun.castShadow = !small; sun.shadow.mapSize.set(1024, 1024); sun.shadow.bias = -.0006; sun.shadow.normalBias = .025; Object.assign(sun.shadow.camera, { left: -2.6, right: 2.6, top: 2.6, bottom: -2.6, near: .5, far: 9 }); scene.add(sun, sun.target);

    // a lit screen closes the way to the restaurant, which the film does not visit
    const screen = kit.batch().add(kit.mat.backlight, kit.box(12.5, 12.54, 0, 5, -10, -5)).add(kit.mat.jali, kit.sheet(6, 6, (u, v) => [12.4, v * 5, -10 + u * 5], [5, 5])).build({ cast: false }); kit.bake(screen, { ambient: { side: 0x6a4526 } });
    // glass doors of the entrance: they slide into the hollow front wall
    const entry = [-1, 1].map((s) => { const [a, c] = s < 0 ? [-1.76, -.006] : [.006, 1.76], leaf = kit.batch().add(kit.mat.glass, kit.box(a, c, .05, 4.3, -.006, .006)).add(kit.mat.brass, kit.frame(a, c, 0, 4.3, 0, [[0, -.02], [0, .02], [.05, .02], [.05, -.02]]), ...[1.0, 2.7].map((y) => kit.box(a, c, y - .02, y + .02, -.018, .018)), kit.box((a + c) / 2 - .015, (a + c) / 2 + .015, 0, 4.3, -.014, .014), kit.cylinder(s * .14, .9, 1.5, .05, .014), kit.cylinder(s * .14, .9, 1.5, -.05, .014)).build({ cast: false }); leaf.position.z = .15; return leaf; });
    lobby.group.add(screen, ...entry);

    const film = script({ guest, clerk, porter, waiter, maid, barman, diner, lobby, lift, corridor, entry, prop, floor });

    // ---------------------------------------------------------------- one frame
    const places = { garden: { floor: -.05, from: [0, 2, 8] }, hall: { floor: 0, from: [0, 2, -9] }, cab: { floor: null, from: [0, 1.5, 1.2], glasses: [lift] }, corridor: { floor: null, from: [0, 1.6, -6] }, room: { floor: 0, from: inRoom(-.2, 1.5, -5.2), glasses: [room] }, dining: { floor: 0, from: [20, 1.8, -7.5], glasses: [restaurant] } };
    const eye = V(), aim = V();
    let shown = null;
    const set = (place) => {
        const isDown = place === 'garden' || place === 'hall', dining = place === 'dining'; lobby.group.visible = isDown; restaurant.group.visible = dining; up.visible = !isDown && !dining; room.group.visible = place === 'room';
        lift.group.position.set(isDown ? -12.16 : 0, 0, isDown ? -13.9 : 0); lift.group.rotation.y = isDown ? PI / 2 : PI; lift.group.visible = ['hall', 'cab', 'corridor'].includes(place); scene.background.set(isDown ? 0x0e1440 : 0x04040a);
        bay.group.visible = place !== 'corridor' && place !== 'cab'; bay.group.position.set(...(isDown ? [0, -.1, 26] : dining ? [31.6, -.5, -9.2] : [ROOM.x + 11, -7, ROOM.z])); bay.group.rotation.y = isDown ? PI : -PI / 2;
        stage.floor = small || HIGH.includes(shown) ? null : places[place].floor; stage.mirrors = (isDown ? lobby : dining ? restaurant : room).mirrors;
        if (places[place].env) scene.environment = places[place].env;
        lobby.near.visible = place === 'hall'; lobby.outside.visible = place === 'garden' || FRONT.includes(shown); // the garden shows only through the front doors
    };
    show = (t) => {
        const [start, place, light, from, to, exposure = 1] = last(SHOTS, t), next = SHOTS[SHOTS.findIndex((s) => s[0] === start) + 1]?.[0] ?? END, k = soft((t - start) / (next - start)) * .5 + (t - start) / (next - start) * .5, at = from.map((v, i) => lerp(v, to[i], k));
        const { aspect } = stage.camera, wide = aspect < 1.6 ? Math.atan(Math.tan(at[6] * PI / 360) * Math.min(1.6 / aspect, 1.3)) * 360 / PI / (aspect < 1 ? 1.25 : 1) : at[6]; // narrow pictures keep the action in frame
        eye.set(at[0], at[1], at[2]); aim.set(at[3], at[4], at[5]);
        if (shown !== start) { shown = start; set(place); lightPeople(light); kit.mat.water.emissive.set(light === 'dawn' ? 0x4a3f66 : 0); stage.place({ pos: eye, look: aim, fov: wide }); } else stage.follow(eye, aim, wide);
        for (const actor of Object.values(cast)) { actor.settle = soft(settled); actor.pose(t, clock); }
        film(t);
        lobby.update(clock || t); bay.update(clock || t); bay.sky(hourAt(t));
        // contact shadows under feet and wheels, and the one real shadow light over the action
        const middle = V(); let count = 0; shades.clear();
        for (const actor of Object.values(cast)) if (actor.mesh.visible) shades.feet(actor, (p) => { middle.add(p); count++; });
        for (const [name, w, d] of [['car', 2.4, 5.2], ['trolley', .85, 1.2], ['dinner', .95, 1.25], ['suitcase', .4, .75]]) { const { visible, position, rotation } = prop[name]; if (visible) shades.add(position.x, position.z, w, d, rotation.y); }
        if (count) middle.divideScalar(count); sun.target.position.set(middle.x, 0, middle.z); sun.position.set(middle.x + .7, 5, middle.z + .9);
        // dips between places, and the lamp that comes on in the room
        const dark = FADES.reduce((d, f) => Math.max(d, 1 - Math.abs(t - f) / DIP), 0), lamp = place === 'room' && t < 51 ? lerp(.22, 1, ramp(t, 48.1, .9)) : 1;
        stage.renderer.toneMappingExposure = 1.05 * exposure * lamp * (stage.film ? 1 : 1 - clamp(dark, 0, 1)); if (stage.film) stage.film.dark.value = clamp(dark, 0, 1);
    };
    for (const [name, place] of Object.entries(places)) { // reflections and shaders of every place, before the first picture
        T = SHOTS.find((s) => s[1] === name)[0]; shown = null; show(T); await stage.prepare(); place.env = stage.surround(V(...place.from));
        for (const { group, glass, glasses } of place.glasses || []) for (const mirror of glasses || [glass]) { // looking glasses work in world space
            const [x0, x1, y0, y1, z0, z1] = mirror.box, a = group.localToWorld(V(x0, y0, z0)), b = group.localToWorld(V(x1, y1, z1));
            stage.reflect(mirror.name, group.localToWorld(mirror.from.clone()), [Math.min(a.x, b.x), Math.max(a.x, b.x), y0, y1, Math.min(a.z, b.z), Math.max(a.z, b.z)]);
        }
        await pause();
    }
    T = 0; shown = null;
    const draw = () => { show(T); stage.render(); onTime?.(T, hourAt(T)); };
    return {
        stage, cast, duration: END,
        get time() { return T; },
        seek(t) { goal = clamp(t, 0, END); const far = goal - T; if (far > 26 || far < -13) { T = clamp(goal - Math.sign(far) * 4, 0, END); speed = 0; shown = null; } },
        jump(t) { T = goal = clamp(t, 0, END); speed = 0; settled = 0; shown = null; draw(); },
        dispose() { stage.dispose(); },
    };
}
const R = (x, z) => [ROOM.x - z, ROOM.z + x]; // a spot on the floor of the room, [x, z] as Actor.walk takes them
const spot = (x, y, z) => V(...inRoom(x, y, z));
const TABLE = { x: 24.5, z: -5.65, taken: [7, 3] }; // by the arch over the sea; her seat is the one that looks inland

const LOOKS = { waiter: { crop: 1, skin: [.82, .84, .9] } }; // in this story he has hair, unlike the barman

/** Who does what when. Returns film(T), which places the props that follow from it. */
function script({ guest, clerk, porter, waiter, maid, barman, diner, lobby, lift, corridor, entry, prop, floor }) {
    const face = (a) => V(Math.sin(a), 0, Math.cos(a)), left = (a) => V(Math.cos(a), 0, -Math.sin(a));
    const held = { fingers: [0, -1, 0], grip: .95, ease: .45, pole: [-.5, -.3, -1] }, pushed = (side) => ({ fingers: [side === 'L' ? -.15 : .15, -.25, 1], palm: [0, -1, .1], grip: .85, ease: .4, pole: [side === 'L' ? .7 : -.7, -.8, -.5] });
    const ahead = (actor, far) => (T) => { const { pos, yaw } = actor.stance(T); return { pos: pos.addScaledVector(face(yaw), far), yaw }; };
    const push = (actor, from, to, far, rail, y, half) => { for (const side of ['L', 'R']) actor.hand(side, from, to, (T) => { const { pos, yaw } = ahead(actor, far - rail)(T); return pos.addScaledVector(left(yaw), side === 'L' ? half : -half).setY(y); }, pushed(side)); };

    // 1 Arrive
    guest.walk(4.3, [[1.15, 7.2], [.5, 4.6]]); guest.place(7.3, .05, 2.3, PI); guest.walk(7.3, [[0, -3.6]]);
    guest.show(4.4, 82).show(94, 119); guest.look(5.2, 6.9, V(-3, 4.2, 0)).look(8.2, 9.8, V(-1.5, 4.6, -6));
    // 2 Book at the desk
    guest.place(10, -.35, -8.2, PI); guest.walk(10, [[-.1, -10.4], [.12, -12.2]], { face: PI });
    const bag = V(.45, .5, -12.06), putDown = 14.1;
    guest.carry('R', 4.2, putDown - .6).hand('R', putDown - .8, putDown + .15, bag, held).lean(putDown - .85, putDown + .05, .42, .3, .65);
    guest.look(11, 16.8, clerk).look(putDown - .8, putDown + .05, bag, .3).look(17, 20.2, clerk).look(22.9, 23.4, clerk);
    guest.talk(11.3, 12.9, true).talk(15.6, 20).talk(21.8, 23.3, true);
    clerk.talk(11.3, 13).talk(16.2, 18.4, true).talk(20.4, 21.6, true).talk(21.9, 23.3);
    clerk.namaste(13.3, 14.9);
    clerk.lean(13.8, 14.5, .14, 0, .45).look(10, 15.6, guest).look(15.6, 18.8, V(-.9, 1.12, -13.6)).look(18.8, 34, guest);
    const keys = (side) => (T) => V(-.72 + (side === 'L' ? .1 : -.1) + .012 * Math.sin(T * 9 + (side === 'L' ? 0 : 2)), .99 + .012 * Math.max(0, Math.sin(T * 13 + (side === 'L' ? 0 : 1.6))), -13.72);
    for (const side of ['L', 'R']) clerk.hand(side, 15.5, 18.6, keys(side), { fingers: [-.2, -.25, 1], palm: [0, -1, 0], grip: .25 }); clerk.turn(15.2, -.3); clerk.turn(18.8, .1);
    const card = (T) => V(lerp(-.3, .12, ramp(T, 20.35, .7)), 1.106, lerp(-13.42, -12.74, ramp(T, 20.35, .7))), handover = 21.35;
    const shownCard = (T) => { const { pos, yaw } = guest.stance(T); return pos.addScaledVector(left(yaw), -.1).addScaledVector(face(yaw), .3).setY(1.2); };
    guest.hand('R', 20.7, 21.6, (T) => card(T).add(V(0, .025, 0)), { fingers: [-.15, -.2, 1], palm: [.2, -1, 0], grip: .35, ease: .55 }).hand('R', handover, 23.4, shownCard, { hold: 'rim', fingers: [.35, .25, 1], palm: [.55, .8, -.1], ease: .8 }).lean(20.7, 21.4, .3, 0, .6).look(20.3, 22.9, (T) => T < handover + .2 ? card(T) : shownCard(T), .3);
    clerk.hand('R', 18.9, 20.35, (T) => V(-.2, 1.3, -13.62).lerp(card(T).add(V(0, .03, -.02)), ramp(T, 19.4, .7)), { fingers: [.1, -.2, 1], palm: [0, -1, .1], grip: .2, ease: .5 }).lean(19.4, 20.8, .46, 0, .6);
    // 3 Bags
    const deck = { x: 1.18, z: -11.55, yaw: 1.1 - PI / 2 }, pick = 25.0, stow = 27.4, onDeck = V(deck.x, .8, deck.z);
    porter.place(22.3, .85, -10.4, PI); porter.walk(22.3, [[.8, -11.1], [.78, -11.75]], { speed: 1.25, face: -2.0 }); porter.turn(25.7, 1.1);
    porter.lean(24.3, 25.0, .6, .3, .65).lean(26.7, 27.4, .5, .14, .6).look(22, 24.2, guest).look(24.2, 25.4, bag, .3).look(25.6, 27.4, onDeck).look(28.2, 31, guest);
    const lifted = (T) => { const { pos, yaw } = porter.stance(T); return pos.addScaledVector(left(yaw), -.3).addScaledVector(face(yaw), .24).setY(.86); };
    porter.hand('R', 24.3, stow + .1, (T) => T < pick ? bag : T < 26.2 ? bag.clone().lerp(lifted(T), ramp(T, pick, .8)) : lifted(T).lerp(onDeck, ramp(T, 26.2, stow - 26.2)).add(V(0, .22 * Math.sin(PI * ramp(T, 26.2, stow - 26.2)), 0)), held);
    guest.look(23.4, 26.6, porter).turn(25.4, PI * .62); guest.talk(23.6, 24.6, true); porter.talk(23.6, 24.6);
    porter.place(28, -.9, -11.2, -1.4); porter.walk(28, [[-2.6, -10.8], [-4.2, -10.75]], { speed: 1.1 }); push(porter, 27.6, 34.9, .8, .44, 1.0, .17);
    guest.place(28, -.5, -10.3, -1.4); guest.walk(28.1, [[-2.2, -9.9], [-3.7, -9.85]], { speed: 1.1 }); guest.look(28.4, 31, porter).talk(29, 30.8, true); porter.talk(29, 30.8);
    // 4 Lift
    porter.place(31.4, -9.1, -13.98, -PI / 2); porter.walk(32.1, [[-12.78, -13.98]], { speed: 1.25 }); guest.place(31.4, -8.55, -13.15, -1.75); guest.walk(32.5, [[-10.6, -13.6], [-12.4, -13.75]]);
    guest.place(34.9, -.46, 1.2, PI); porter.place(34.9, .46, 1.24, PI); guest.look(35.2, 36.6, porter).look(36.9, 39, V(0, 2.5, .1)); porter.look(35.5, 36.8, guest).look(37, 39, V(0, 2.5, .1));
    porter.talk(35.6, 36.8, true); guest.talk(35.6, 36.8);
    porter.behind('L', 34.9, 39.18, .02).behind('R', 34.9, 39.18, .02);
    porter.place(39.2, -.28, 1.5, PI); porter.walk(39.9, [[-.36, -2.6]], { speed: 1.15 }); push(porter, 39, 45.4, .8, .44, 1.0, .17); guest.place(39.2, .5, 1.35, PI); guest.walk(40.2, [[.5, -2]], { speed: 1.15 });
    // 5 Your room
    porter.place(41, -.36, -3.2, PI); porter.walk(41, [[-.38, -7.4]], { speed: 1.2 }); guest.place(41, .46, -3.5, PI); guest.walk(41, [[.46, -7.9]], { speed: 1.2 }); guest.look(41.8, 44, porter).look(44.9, 46.2, V(1, 1.1, -9.6)); porter.look(42.2, 43.8, guest);
    porter.talk(42, 43.8, true); guest.talk(42, 43.8);
    porter.place(44.4, -.38, -7.1, PI); porter.walk(44.4, [[-.4, -7.7]], { speed: .8 }); guest.place(44.4, .42, -8.6, PI); guest.walk(44.4, [[.5, -9.62]], { speed: 1.1, face: PI * .52 });
    const lock = V(.95, 1.14, -9.6); guest.hand('R', 45.2, 46.1, lock, { hold: 'rim', fingers: [0, .05, 1], palm: [1, .25, 0], ease: .5 }).lean(45.2, 46.1, .12); guest.walk(46.4, [[1.5, -10.02], [2.6, -10.05]], { speed: 1.1 });
    guest.place(47.4, ...R(0, .2), PI / 2); guest.walk(47.6, [R(-.1, -1.7), R(-.45, -3.6)], { speed: 1.15 }); guest.look(48.4, 50.6, spot(.5, 1.5, -8)); porter.place(47.4, ...R(.05, 1.0), PI / 2); porter.walk(47.4, [R(.4, -1.0), R(.95, -2.75)], { speed: 1.35, face: PI / 2 });
    const rest = spot(1.24, .5, -2.83), drop = 52.2; porter.carry('R', 47.4, drop - .7).hand('R', drop - .85, drop + .2, rest, held).lean(drop - .9, drop + .1, .5, .28, .65).look(drop - .8, drop + .2, rest, .3).look(drop + .5, 54, guest); porter.show(22.6, 54).show(115.6, 126);
    porter.talk(52.9, 53.9, true); guest.talk(52.9, 53.9);
    guest.place(51, ...R(-.62, -4.2), PI / 2); guest.walk(51, [R(-.7, -5.9), R(-.05, -7.5)], { face: PI / 2 }); guest.look(51.4, 54, spot(0, 1.4, -12));
    // 6 Sea view
    guest.walk(54.2, [R(.0, -9), R(-.25, -10.48)], { face: PI / 2 }); guest.look(54.4, 60.4, spot(2.4, 1.2, -20), .8).look(61.3, 64, spot(1.2, 1.35, -14), .9).lean(57, 64, .12, 0, .8);
    for (const side of ['L', 'R']) guest.hand(side, 57, 64, spot(side === 'L' ? -.44 : -.06, 1.075, -10.84), { fingers: [side === 'L' ? -.2 : .2, -.12, 1], palm: [0, -1, .1], grip: .3, ease: .7 });
    // 7 Dinner: shown in, then seated at the table by the sea
    guest.place(64, 13.7, -7.45, PI / 2); guest.walk(64, [[17.1, -7.45]]); guest.look(64.6, 67, V(20, 3.6, -7.5), .7).look(67, 71.4, waiter); guest.talk(68, 70.6).talk(70.5, 71.3, true);
    waiter.place(64, 18.5, -7.0, -PI / 2 - .15); waiter.look(64, 71.4, guest).talk(68.6, 70.8, true); waiter.namaste(67, 68.5); waiter.hand('L', 69.3, 71.4, (T) => { const { pos, yaw } = waiter.stance(T); return pos.addScaledVector(left(yaw), .52).addScaledVector(face(yaw), .2).setY(1.12); }, { fingers: [.9, .05, .35], palm: [0, 1, .3], grip: .06, ease: .7 });
    barman.show(64, 71.4).look(64, 68, guest).lean(64, 71.4, .1); for (const side of ['L', 'R']) barman.hand(side, 64, 71.4, (T) => V(18.75 + (side === 'L' ? .14 : -.14) + (side === 'R' ? .05 * Math.sin(T * 5) : 0), 1.17, -14.05), { fingers: [side === 'L' ? -.4 : .4, -.2, 1], palm: [0, -1, 0], grip: .3 });
    diner.show(64, 71.4).sit(64, 71.4).talk(64, 71.4); for (const side of ['L', 'R']) diner.hand(side, 64, 71.4, () => { const { pos, yaw } = diner.stance(64); return pos.addScaledVector(face(yaw), .37).addScaledVector(left(yaw), side === 'L' ? .17 : -.17).setY(.79); }, { fingers: [side === 'L' ? -.4 : .4, 0, 1], palm: [0, -1, 0], grip: .25 });
    const inland = -PI / 4, seat = V(TABLE.x + .6, 0, TABLE.z - .6), served = V(TABLE.x + .233, .756, TABLE.z - .233), at = (far, aside, y) => seat.clone().addScaledVector(face(inland), far).addScaledVector(left(inland), aside).setY(y);
    guest.place(71.4, seat.x, seat.z, inland); guest.sit(71.4, 82); guest.look(71.6, 74.8, waiter).look(74.9, 76, served, .4).look(76.4, 77.3, waiter).look(77.3, 78.6, served, .4).look(78.6, 79.4, waiter).look(79.5, 80.2, at(.5, -.2, .9), .3).look(80.4, 82, V(23.4, 1.3, -5.3)); guest.talk(72.6, 74.6).talk(78.4, 79.2, true).talk(80.4, 82);
    const glassAt = at(.47, -.24, .756), toast = (T) => { const up = ramp(T, 79.9, 1.1); return glassAt.clone().lerp(at(.42, -.22, 1.04 + .012 * Math.sin(T * 2.2)), up).add(V(0, .05 * Math.sin(up * PI), 0)); }; // her glass
    guest.hand('L', 71.4, 82, at(.36, .19, .775), { fingers: [-.5, 0, 1], palm: [0, -1, 0], grip: .25 }).hand('R', 71.4, 79, at(.34, -.2, .775), { fingers: [.5, 0, 1], palm: [0, -1, 0], grip: .25 }).hand('R', 79, 83, (T) => toast(T).add(V(0, STEM, 0)), { hold: 'stem', fingers: [.3, .08, 1], palm: [1, 0, 0], pole: [-.55, -1, -.2], ease: .8 }).lean(79.1, 80.1, .16, 0, .5);
    // the plate comes covered, is set down with both hands, and the cover goes up
    const stand = [24.44, -6.66], table = heading(V(stand[0], 0, stand[1]), served), before = (actor, T, far, aside, y) => { const { pos, yaw } = actor.stance(T); return pos.addScaledVector(face(yaw), far).addScaledVector(left(yaw), aside).setY(y); }, KNOB = V(0, .16, 0);
    const plate = (T) => before(waiter, T, .36, 0, 1.08).lerp(served, ramp(T, 75, 1)).add(V(0, .05 * Math.sin(PI * ramp(T, 75, 1)), 0));
    const cover = (T, on, from, side) => { const up = ramp(T, from, 1.25); return on.clone().add(V(0, .013, 0)).lerp(before(waiter, T, .26, side, .94), up).add(V(0, .2 * Math.sin(PI * Math.min(1, up * 1.15)) ** 2, 0)); }, lid = (T) => cover(T, plate(T), 77.3, -.27);
    const uncover = (from, to, where) => waiter.hand('R', from, to, (T) => where(T).add(KNOB), { hold: 'knob', fingers: [.25, -.1, 1], palm: [0, -1, 0], pole: [-.8, -.6, -.4], ease: .55 }).behind('L', from, to, .7);
    waiter.place(71.4, 21.6, -7.75, PI / 2); waiter.walk(71.4, [[23.4, -7.6], stand], { face: table }); waiter.look(72.4, 74.8, guest).look(74.9, 76, served, .3).look(76, 76.8, guest).look(76.8, 78.3, served, .3).look(78.3, 79.2, guest);
    waiter.bear(71, 75.9, plate).lean(74.9, 76, .42, .04, .6).lean(76.7, 77.7, .3, .02, .6); uncover(76.5, 80, lid); waiter.talk(76, 76.8, true).talk(78.3, 79.2, true);
    // 8 Night: nobody about, the bay goes round
    // 9 Breakfast
    const desk = { base: spot(-2.14, .762, -4.66), stand: [-1.68, -4.95] }, ear = () => guest.joint('head', V(.086, .058, .05)); guest.place(94, ...R(...desk.stand), heading(spot(desk.stand[0], 0, desk.stand[1]), desk.base));
    const answer = (T) => desk.base.clone().add(V(0, .098, 0)).lerp(ear(), ramp(T, 94.75, .75) * (1 - ramp(T, 97.1, .7)));
    guest.hand('L', 94, 97.9, (T) => answer(T).add(V(.034, 0, 0).applyAxisAngle(V(0, 1, 0), guest.stance(T).yaw)), { fingers: [-.05, .9, -.3], palm: [-1, 0, 0], grip: .72, ease: .4, pole: [.6, -1, .1] }).lean(94, 94.75, .55, .12, .5).lean(97.3, 97.8, .55, .12, .5).look(94, 94.8, desk.base).look(95, 97.2, spot(-2.27, 1.5, -3.57)).hand('R', 95.2, 96.8, (T) => { const { pos, yaw } = guest.stance(T); return pos.addScaledVector(left(yaw), -.2).addScaledVector(face(yaw), .2).setY(1.03 + .03 * Math.sin(T * 4)); }, { fingers: [.2, .5, 1], palm: [.2, .9, .2], grip: .2 });
    guest.place(98, ...R(.3, -7.1), -PI / 2); guest.place(102.4, ...R(-.35, -7.35), 0); guest.look(98.4, 107, waiter).look(103.6, 105.4, spot(.5, .9, -7.3)); waiter.show(64, 79.2).show(98, 107); waiter.place(98, ...R(.1, .5), PI / 2); waiter.walk(98.2, [R(.05, -1.6), R(-.05, -3.4)], { speed: 1.1 }); push(waiter, 97.6, 102.9, .86, .52, .9, .15);
    waiter.look(98.6, 103, guest).look(103, 104.6, spot(.5, .9, -7.3)).look(104.8, 107, guest); waiter.place(102.4, ...R(1.03, -7.22), PI);
    const BREAKFAST = { x: .5, z: -7.25, yaw: -PI / 2 }, tray = spot(BREAKFAST.x, .8, BREAKFAST.z + .06), opened = (T) => cover(T, tray, 103.5, -.29);
    uncover(102.8, 107, opened); waiter.lean(102.8, 104.2, .4, .04, .6).lean(104.3, 106.6, .06);
    waiter.talk(104.8, 106.4, true); guest.talk(103, 104.4, false); guest.talk(104.8, 106.6); guest.namaste(105.3, 106.5);
    // 10 Check out
    guest.place(107, .12, -12.2, PI); clerk.place(107, -.1, -13.98, .05); clerk.show(0, 39).show(107, 115.6).show(119, 126); clerk.look(107, 116, guest).look(107.6, 109, V(.05, 1.1, -13.0)); guest.look(107, 108, clerk).look(108, 110.2, V(.05, 1.1, -13.0)).look(110.2, 111.6, clerk);
    const bill = (T) => V(.16, 1.104, lerp(-13.42, -12.8, ramp(T, 107.9, .5))); clerk.hand('R', 107, 107.9, (T) => bill(T).add(V(-.06, .05, -.1)), { fingers: [.2, -.1, 1], palm: [0, -1, 0], grip: .2 }).lean(107, 108.8, .5, 0, .6); guest.hand('R', 108.1, 110.3, (T) => bill(T).add(V(.03 + .035 * Math.sin(T * 1.6) + .008 * Math.sin(T * 13), .043 + .02 * (1 - ramp(T, 108.3, .4)), .05 + .008 * Math.cos(T * 11))), { hold: 'pen', fingers: [.45, -.42, 1], palm: [.75, -.65, 0], pole: [-.8, -.8, -.4], ease: .5 }).lean(108.2, 110.2, .3, 0, .5);
    clerk.talk(108.8, 110.2, true); guest.talk(108.8, 110).talk(110.3, 110.9, true);
    clerk.namaste(110.4, 111.8);
    const leave = 111.3; guest.hand('R', leave - .8, 111.6, bag, held).lean(leave - .85, leave + .1, .42, .3, .6).carry('R', leave, 116, .25);
    guest.place(111.6, .1, -5.2, 0); guest.walk(111.6, [[0, .4]]);
    maid.show(126, END + 1); maid.place(126, ...R(-.1, -3.1), 0); maid.look(126, 130, spot(1.15, .6, -4.5)); maid.walk(126.1, [R(1.0, -3.78)], { face: PI / 2 }); maid.lean(127.6, 129.9, .8, .16, .8);
    for (const side of ['L', 'R']) maid.hand(side, 127.7, 129.9, (T) => spot(1.07 + (side === 'L' ? -1 : 1) * (.2 + .15 * Math.sin((T - 127.4) * 2.4)), .7, -4.2 - .05 * Math.sin((T - 127.4) * 2.4)), { fingers: [0, -.3, 1], palm: [0, -1, 0], grip: .05, ease: .6 });

    // 11 Goodbye: to the car, and a wave from the porch
    const wave = (actor, from, to, pace) => actor.hand('R', from, to, (T) => { const { pos, yaw } = actor.stance(T); return pos.addScaledVector(left(yaw), -.36 + .09 * Math.sin(T * pace)).addScaledVector(face(yaw), .24).setY(1.63); }, { fingers: [.12, 1, .1], palm: [0, 0, 1], grip: .04, pole: [-1, -.7, 0], ease: .7 });
    guest.place(115.6, -.3, 3.9, 0); guest.walk(115.6, [[-.7, 5.8], [-.98, 7.9]]); guest.look(116, 119, porter); guest.talk(117.6, 118.8, true);
    porter.place(115.6, -1.62, 9.1, 2.6); porter.look(115.6, 119, guest).talk(116.6, 119); porter.namaste(116.2, 117.8);
    porter.place(119, -1.05, 5.1, 0); clerk.place(119, 1.0, 4.95, 0); wave(porter, 120, 125.4, 8); wave(clerk, 120.5, 125.6, 7); const gone = (T) => 9.4 + 1.1 * Math.max(0, T - 119.4) ** 1.75; for (const actor of [porter, clerk]) actor.look(119, 126, (T) => V(.1, 1.2, gone(T))); clerk.talk(123, 126).talk(123.4, 124.4, true);
    // 12 Ready again: a last look round, and the door closes
    maid.look(130.6, 132, spot(1.15, .7, -4.6)); maid.place(130.6, ...R(.1, -3.7), 0); maid.turn(131.7, -PI / 2); maid.walk(132.7, [R(0, -1)], { speed: 1 });
    maid.place(134.4, ...R(0, .35), -PI / 2); maid.walk(134.4, [[.25, -10.15], [-.15, -11.2], [-.3, -14]], { speed: 1.2 });

    // ---------------------------------------------------------------- props follow
    const put = (name, pos, yaw = 0) => { const p = prop[name]; p.visible = true; p.position.copy(pos); p.rotation.set(0, yaw, 0); return p; }, hidden = Object.values(prop);
    const inPalm = (name, actor, side, offset, turn) => { const p = prop[name]; p.visible = true; actor.bones[`hand${side}`].matrixWorld.decompose(p.position, p.quaternion, V()); p.position.copy(actor.joint(`hand${side}`, offset)); p.quaternion.multiply(new THREE.Quaternion().setFromEuler(new THREE.Euler(...turn))); };
    return (T) => {
        hidden.forEach((p) => { p.visible = false; });
        if (T < 10) { const k = clamp(T / 4.4, 0, 1); put('car', V(0, 0, T < 7.3 ? lerp(25, 10.1, 1 - (1 - k) ** 2.2) : 12.5), PI); }
        if (T >= 111.6 && T < 126) put('car', V(.1, 0, gone(T)), 0);
        // suitcase: in somebody's hand, or where it was left
        if (T >= 4.4 && T < 23.4) put('suitcase', T < putDown ? guest.palm('R') : bag, T < putDown ? guest.stance(T).yaw : PI);
        else if (T >= 23.4 && T < 28) put('suitcase', T < pick ? bag : T < stow ? porter.palm('R') : onDeck, T < 25.7 ? PI : lerp(PI, deck.yaw + PI, ramp(T, 25.7, 1.1)));
        else if (T >= 47.4 && T < 54) put('suitcase', T < drop ? porter.palm('R') : rest, PI / 2);
        else if (T >= 107 && T < 119) put('suitcase', T < leave ? bag : guest.palm('R'), T < leave ? PI : guest.stance(T).yaw);
        // luggage trolley, with the case on it
        if (T >= 23.4 && T < 28) put('trolley', V(deck.x, 0, deck.z), deck.yaw);
        else if (T >= 28 && T < 47.4) {
            const { pos, yaw } = T >= 34.9 && T < 39.2 ? { pos: V(0, 0, 1.86), yaw: PI / 2 } : ahead(porter, .8)(T); put('trolley', pos, yaw); put('suitcase', pos.clone().setY(.8), yaw);
        }
        // key card: clerk, guest, lock
        if (T >= 19 && T < 20.1) inPalm('card', clerk, 'R', V(.024, -.09, .01), [PI / 2, 0, PI / 2]); else if (T >= 20.1 && T < handover) put('card', card(T), PI + .3); else if ((T >= handover && T < 23.4) || (T >= 44.6 && T < 46.6)) inPalm('card', guest, 'R', V(.018, -.142, .012), [PI / 2, 0, PI / 2]);
        if (T >= 107 && T < 111.6) put('bill', bill(T).setY(1.103), PI);
        if (T >= 108.2 && T < 110.6) inPalm('pen', guest, 'R', V(.038, -.112, .022), [0, 0, 0]);
        // telephone
        if (T >= 94 && T < 107) {
            put('phone', desk.base, -PI / 2); const up = ramp(T, 94.75, .75) * (1 - ramp(T, 97.1, .7)), h = put('handset', desk.base.clone().add(V(0, .098, 0)), 0); h.rotation.set(PI / 2, 0, PI / 2);
            if (up > 0) { const q = h.quaternion.clone(), head = guest.bones.head.getWorldQuaternion(new THREE.Quaternion()).multiply(new THREE.Quaternion().setFromEuler(new THREE.Euler(-.95, -PI / 2 - .3, 0))); h.position.copy(answer(T)); h.quaternion.copy(q.slerp(head, up)); }
        }
        // dinner in the restaurant, breakfast in the room
        if (T >= 71.4 && T < 82) { put('dish', plate(T), inland); if (T < 79.2) put('cloche', lid(T)); put('glass', toast(T)).rotation.z = -.07 * ramp(T, 80.2, .8); if (T > 77.4) put('steam', plate(T).add(V(0, .03, 0))); }
        if (T >= 98 && T < 107) { const { pos, yaw } = T < 102.4 ? ahead(waiter, .86)(T) : { pos: spot(BREAKFAST.x, 0, BREAKFAST.z), yaw: BREAKFAST.yaw }; put('dinner', pos, yaw); const on = pos.clone().addScaledVector(face(yaw), .06).setY(.8); put('breakfast', on, yaw); put('cloche', T < 102.4 ? on.clone().add(V(0, .013, 0)) : opened(T)); if (T > 103.6) put('steam', on.add(V(0, .03, 0))); }
        // doors
        const slide = 1.7 * (ramp(T, 7.5, 1.2) * (1 - ramp(T, 10, .1)) + ramp(T, 112, 1.2)); entry[0].position.x = -slide; entry[1].position.x = slide;
        lift.set(T < 39 ? (T < 34.9 ? 1 : 0) : ramp(T, 39.1, 1.1), T < 34.9 ? 0 : lerp(0, floor, soft((T - 35.3) / 3.3)));
        lobby.openLift(ramp(T, 31.6, 1) * (1 - ramp(T, 34.7, .8))); corridor.open(ramp(T, 46, 1.2) * (1 - ramp(T, 53, 1)) + (T >= 98 ? 1 - ramp(T, 136, 1.1) : 0));
    };
}
