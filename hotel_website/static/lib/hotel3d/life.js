// The people a visitor meets on the tour. They get on with their work, and look up, smile and greet when someone comes near.
import { THREE } from './kit.js';
import { Actor, footShadows, heading, lightFrom, lightPeople, dressed } from './people.js';
import { buildProps } from './props.js';
import { STEM } from './table.js';

const V = (x = 0, y = 0, z = 0) => new THREE.Vector3(x, y, z), PI = Math.PI, { clamp, smoothstep } = THREE.MathUtils;
const face = (a) => V(Math.sin(a), 0, Math.cos(a)), left = (a) => V(Math.cos(a), 0, -Math.sin(a)), before = ({ pos, yaw }, far, aside, y) => pos.clone().addScaledVector(face(yaw), far).addScaledVector(left(yaw), aside).setY(y);
const FOREVER = [-1e9, 1e9], ROUND = 34; // the waiter's round, in seconds
/** The table that is taken: [table, seat]; buildRestaurant leaves the napkin away. */
export const TAKEN = [7, 3];
const SERVED = V(24.733, .756, -5.883);

/** ``people`` from loadPeople. ``on.greet(name, actor)``: someone has noticed the visitor. Returns {cast, update, ring}. */
export function createLife(kit, scene, people, { on = {} } = {}) {
    const cast = [], shades = footShadows(kit, scene, 20), { dish, glass } = buildProps(kit, ['dish', 'glass']); scene.add(dish, glass);
    let clock = 0; const eye = V(), look = V(), frustum = new THREE.Frustum(), sight = new THREE.Matrix4(), ball = new THREE.Sphere(V(), 1.1);
    /** notice: how near (m) the visitor has to be. ``near`` rises from 0 to 1 while they are noticed, ``bow`` during the greeting. */
    const join = (role, area, x, z, yaw, { notice = 7, seed, round = 0, look: own } = {}) => {
        const actor = new Actor(own ? dressed(people[role], own) : people[role], role, x, z, yaw, seed); Object.assign(actor, { area, notice, round, near: 0, bow: 0, since: -99, met: false }); scene.add(actor.mesh); actor.mesh.visible = actor.mesh.castShadow = false; cast.push(actor);
        actor.look(...FOREVER, () => look, .45, () => smoothstep(actor.near, 0, 1)).talk(...FOREVER, true, () => actor.bow * .8);
        return actor;
    };
    const hands = (actor, at, options = {}, sides = ['L', 'R']) => { for (const side of sides) actor.hand(side, ...FOREVER, at(side === 'L' ? 1 : -1, side), { palm: [0, -1, 0], fingers: [side === 'L' ? -.3 : .3, -.1, 1], grip: .25, ...options }); };
    const work = (actor) => 1 - smoothstep(actor.near, 0, 1);

    // At the desk: typing, then a namaste for whoever comes up
    const clerk = join('receptionist', 'lobby', -.45, -14.02, .06, { notice: 7.6 });
    hands(clerk, (s) => () => V(-.72 + s * .1 + .012 * Math.sin(clock * 9 + s), .99 + .012 * Math.max(0, Math.sin(clock * 13 + s * .8)), -13.72), { amount: () => work(clerk) }); clerk.look(...FOREVER, V(-.75, 1.12, -13.6), .45, () => work(clerk)).namaste(...FOREVER, { amount: () => clerk.bow });
    // At the front door: shows the way in
    const porter = join('bellhop', 'garden', 1.62, 2.15, -.5, { notice: 8.5 });
    porter.hand('L', ...FOREVER, () => before(porter.stance(0), .36, .42, 1.06), { fingers: [.6, .1, .8], palm: [-.2, 1, .1], grip: .06, amount: () => porter.bow }).hand('R', ...FOREVER, () => porter.joint('spine', V(-.02, .02, -.17)), { fingers: [.8, -.3, 0], palm: [0, 0, -1], grip: .4 });
    // On the sofa, with time to spare
    const reader = join('guest', 'lobby', -10.42, -9.62, PI / 2, { notice: 5 }); reader.sit(...FOREVER, .46); hands(reader, (s) => () => before(reader.stance(0), .36, s * .1, .66), { grip: .3 });
    // Behind the bar: polishing a glass
    const barman = join('waiter', 'restaurant', 18.6, -14.62, .25, { notice: 6.5, seed: 3, look: { skin: [.86, .72, .62], cold: [3.4, .5, .9], crop: 1 } });
const polished = () => before(barman.stance(0), .32, .06, 1.13);
    barman.hand('L', ...FOREVER, () => polished().add(V(0, STEM, 0)), { hold: 'stem', fingers: [-.5, .05, 1], palm: [-1, 0, 0], pole: [.5, -1, -.2] }).hand('R', ...FOREVER, () => before(barman.stance(0), .33 + .02 * Math.cos(clock * 5) * work(barman), .015 + .02 * Math.sin(clock * 5) * work(barman), 1.315), { fingers: [.6, -.35, .7], palm: [.5, -.8, 0], grip: .6 }).look(...FOREVER, () => before(barman.stance(0), .3, .05, 1.2), .45, () => work(barman) * .8);
    // Dinner for two, at two tables
    const early = join('receptionist', 'restaurant', 17.31, -8.76, PI * .75, { notice: 2.6, seed: 8, look: { cold: [.4, 1.7, 1.5] } }), late = join('guest', 'restaurant', 25.1, -6.25, -PI / 4, { notice: 2.8, seed: 5, look: { skin: [.62, .5, .42], warm: [.9, .78, .52] } });
    for (const guest of [early, late]) { guest.sit(...FOREVER, .5); hands(guest, (s) => () => before(guest.stance(0), .38, s * .18, .785)); }
    // The waiter carries a plate from the bar to the table by the sea and goes back for the next
    const waiter = join('waiter', 'restaurant', 21.4, -11.7, .3, { notice: 3.4, round: ROUND }), STAND = [24.44, -6.66], table = heading(V(STAND[0], 0, STAND[1]), SERVED), LEFT = 16.5, CLEARED = 20, FETCHED = ROUND - 3, tray = (T) => before(waiter.stance(T), .36, 0, 1.08).lerp(SERVED, T < CLEARED ? smoothstep(T, 11.6, 12.5) : 0);
    waiter.walk(3.5, [[21.7, -9.6], [22.6, -7.9], STAND], { face: table }); waiter.lean(11.5, 12.7, .42, .04, .6).look(11.4, 12.8, SERVED, .4).look(13, LEFT, late); waiter.walk(LEFT, [[22.6, -7.9], [21.7, -9.6], [21.4, -11.7]], { face: PI }); waiter.turn(26, .3);
    waiter.bear(-1, 12.4, tray).bear(FETCHED, ROUND + 1, tray).behind('L', 12.8, LEFT);
    waiter.talk(13.2, 15.6, true); late.talk(...FOREVER, false, () => clock % ROUND > 13 && clock % ROUND < 16 ? 1 : 0);
    // Upstairs: housekeeping steps aside
    const maid = join('housekeeper', 'corridor', 7.4, .42, PI * .5, { notice: 5 }); hands(maid, (s) => () => maid.joint('spine', V(s * .03, -.02, .17)), { fingers: [0, -.7, .5], palm: [0, 0, -1], grip: .4 });

    return {
        cast,
        /** Everybody at this moment. ``areas``: which places are on screen; ``light``: of the place, see people.js. */
        update(dt, camera, areas, light) {
            clock += dt; lightPeople(light); camera.getWorldPosition(eye); look.copy(eye).setY(eye.y - .04); shades.clear(); frustum.setFromProjectionMatrix(sight.multiplyMatrices(camera.projectionMatrix, camera.matrixWorldInverse));
            for (const actor of cast) {
                const T = actor.round ? clock % actor.round : 0, { pos, yaw } = actor.stance(T); ball.center.copy(pos).setY(.9); const far = pos.distanceTo(eye), here = areas.includes(actor.area);
                actor.mesh.visible = here && far < 26 && frustum.intersectsSphere(ball); if (!here) { actor.near = 0; actor.met = false; continue; }
                const turn = Math.abs(Math.atan2(Math.sin(heading(pos, eye) - yaw), Math.cos(heading(pos, eye) - yaw))), seen = far < actor.notice && far > .5 && turn < 1.9; actor.near = clamp(actor.near + (seen ? dt * 1.6 : -dt * .9), 0, 1);
                if (seen && !actor.met && actor.near > .5) { actor.met = true; actor.since = clock; on.greet?.(actor); } else if (far > actor.notice + 2.5) actor.met = false;
                const ago = clock - actor.since; actor.bow = smoothstep(ago, 0, .7) * (1 - smoothstep(ago, 2.5, 3.3)); if (!actor.mesh.visible) continue;
                actor.pose(T, clock); shades.feet(actor);
                if (actor === waiter) { dish.position.copy(tray(T)); dish.rotation.y = yaw; }
            }
            const T = clock % ROUND; dish.visible = areas.includes('restaurant') && (T < CLEARED || T > FETCHED);
            glass.visible = barman.mesh.visible; if (glass.visible) glass.position.copy(polished());
        },
        /** The bell rings: the receptionist looks up and greets again. */
        ring() { clerk.since = clock; clerk.near = Math.max(clerk.near, .6); on.greet?.(clerk); },
    };
}

/** Who the visitor can be in the looking glass. */
const SELVES = [['guest'], ['waiter', { cold: [.42, .62, 1.25], crop: 1 }], ['guest', { skin: [.62, .5, .42], warm: [.4, .62, 1.05] }], ['receptionist', { cold: [1.9, .5, .75] }]];
/**
 * The visitor themself, whom only looking glasses show (layer 2). The body goes wherever the camera goes: it steps along the way really walked, turns on
 * its feet when the visitor turns far, and looks where they look. {update(dt, camera, glass), wave(), change()}
 */
export function createVisitor(kit, scene, people) {
    const REST = .625, trail = [], at = V(), going = V(), way = V(), to = V(), eye = V(), up = [0, 1, 0], bodies = [], shades = footShadows(kit, scene, 2, 2); // REST: the point of a step on which both feet are down
    let b = 0, yaw = 0, effort = 0, speed = 0, walking = false, turning = false, clock = 0, hello = -99, self = 0;
    const when = (j) => { let i = trail.length - 1; while (i > 0 && trail[i].b > j) i--; const p = trail[i], q = trail[i + 1]; return [p, q, q ? clamp((j - p.b) / (q.b - p.b), 0, 1) : 0]; };
    const move = { t0: -1e9, t1: 1e9, N: 4, lead: 0, walks: true, effort: 0, progress: () => b, at: (j) => { if (j >= b || !trail.length) return to.copy(at).addScaledVector(going, Math.max(0, j - b)); const [p, q, k] = when(j); return q ? to.lerpVectors(p.at, q.at, k) : to.copy(p.at); }, yaw: (j) => { if (j >= b || !trail.length) return yaw; const [p, q, k] = when(j); return q ? p.yaw + (q.yaw - p.yaw) * k : p.yaw; } };
    const body = () => bodies[self] ??= (() => {
        const [role, look] = SELVES[self], actor = new Actor(look ? dressed(people[role], look) : people[role], role, 0, 0, 0, 4); actor.moves = [move]; actor.mesh.layers.set(2); actor.mesh.castShadow = false; scene.add(actor.mesh);
        const waving = () => smoothstep(clock - hello, 0, .45) * (1 - smoothstep(clock - hello, 2.5, 3.1));
        return actor.look(...FOREVER, () => eye, .45, () => 1).hand('R', ...FOREVER, () => { const swing = Math.sin(clock * 9.5); up[0] = -.12 + swing * .38; return actor.joint('chest', V(-.34 - swing * .035, .3, .2)); }, { palm: [0, 0, 1], fingers: up, grip: .03, pole: [-.7, -1, -.1], amount: waving });
    })();
    return {
        /** ``glass``: the looking glass that shows the place, if there is one. */
        update(dt, camera, glass) {
            clock += dt; camera.getWorldDirection(way); const wanted = Math.atan2(way.x, way.z), aim = camera.position.clone().addScaledVector(face(wanted), -.09).setY(0), far = aim.distanceTo(at); eye.copy(camera.position).addScaledVector(way, 5);
            if (far > .9) { at.copy(aim); yaw = wanted; b = speed = 0; trail.length = 0; walking = turning = false; } // a cut
            walking = walking ? far > .02 || speed > .06 : far > .17; const step = walking ? aim.sub(at).multiplyScalar(1 - Math.exp(-dt * 12)) : aim.set(0, 0, 0), gone = step.length(); at.add(step); speed += ((dt ? gone / dt : 0) - speed) * (1 - Math.exp(-dt * 8));
            const off = Math.atan2(Math.sin(wanted - yaw), Math.cos(wanted - yaw)); turning = Math.abs(off) > (turning ? .04 : walking ? .08 : .55); const by = turning ? off * (1 - Math.exp(-dt * 5)) : 0; yaw += by;
            const stride = clamp(speed * .5, .3, .9), before = b; b += gone / stride + Math.abs(by) / .9; going.copy(step).setLength(gone ? Math.min(speed, 1.8) / 1.8 * stride : 0); effort += (Math.max(smoothstep(speed, .1, 1), turning ? .12 : 0) - effort) * (1 - Math.exp(-dt * 7)); move.effort = effort;
            if (!walking && !turning && b) b = Math.min(Math.ceil(b - REST - .02) + REST, b + dt * 2.2); move.N = Math.ceil(b) + 4; // comes down on both feet
            if (b > before) { trail.push({ b, at: at.clone(), yaw }); while (trail.length > 2 && trail[1].b < b - 4) trail.shift(); }
            bodies.forEach((actor, i) => { actor.mesh.visible = Boolean(glass) && i === self; }); if (!glass) return; lightFrom(V(0, .5, 0).sub(glass.to)); const actor = body(); actor.pose(clock, clock); shades.clear(); shades.feet(actor);
        },
        wave() { hello = clock; },
        /** Another face and other clothes. */
        change() { self = (self + 1) % SELVES.length; hello = clock + .3; },
    };
}
