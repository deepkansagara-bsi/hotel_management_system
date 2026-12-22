// The people a visitor meets on the tour. They get on with their work, and look up, smile and greet when someone comes near.
import { THREE } from './kit.js';
import { Actor, footShadows, heading, lightPeople, dressed } from './people.js';
import { buildProps } from './props.js';

const V = (x = 0, y = 0, z = 0) => new THREE.Vector3(x, y, z), PI = Math.PI, { clamp, smoothstep } = THREE.MathUtils;
const face = (a) => V(Math.sin(a), 0, Math.cos(a)), left = (a) => V(Math.cos(a), 0, -Math.sin(a)), before = ({ pos, yaw }, far, aside, y) => pos.clone().addScaledVector(face(yaw), far).addScaledVector(left(yaw), aside).setY(y);
const FOREVER = [-1e9, 1e9], ROUND = 34; // the waiter's round, in seconds
/** The table that is taken: [table, seat]; buildRestaurant leaves the napkin away. */
export const TAKEN = [7, 3];
const SERVED = V(24.733, .775, -5.883);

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
    const barman = join('waiter', 'restaurant', 18.6, -14.62, .25, { notice: 6.5, seed: 3, look: { skin: [.5, .36, .28], cold: [3.4, .5, .9], crop: 1 } });
    barman.hand('L', ...FOREVER, () => before(barman.stance(0), .3, .07, 1.2), { fingers: [-.4, .5, .8], palm: [-.8, .3, -.2], grip: .7 }).hand('R', ...FOREVER, () => before(barman.stance(0), .31 + .015 * Math.cos(clock * 5) * work(barman), -.03 + .02 * Math.sin(clock * 5) * work(barman), 1.29), { fingers: [.5, .2, .8], palm: [.6, -.6, 0], grip: .45 }).look(...FOREVER, () => before(barman.stance(0), .3, .05, 1.2), .45, () => work(barman) * .8);
    // Dinner for two, at two tables
    const early = join('receptionist', 'restaurant', 17.31, -8.76, PI * .75, { notice: 2.6, seed: 8, look: { cold: [.4, 1.7, 1.5] } }), late = join('guest', 'restaurant', 25.1, -6.25, -PI / 4, { notice: 2.8, seed: 5, look: { skin: [.62, .5, .42], warm: [.9, .78, .52] } });
    for (const guest of [early, late]) { guest.sit(...FOREVER, .5); hands(guest, (s) => () => before(guest.stance(0), .38, s * .18, .785)); }
    // The waiter carries a plate from the bar to the table by the sea and goes back for the next
    const waiter = join('waiter', 'restaurant', 21.4, -11.7, .3, { notice: 3.4, round: ROUND }), table = heading(V(24.3, 0, -6.98), SERVED), LEFT = 16.5, CLEARED = 20, FETCHED = ROUND - 3, tray = (T) => before(waiter.stance(T), .4, .1, 1.12).lerp(SERVED, T < CLEARED ? smoothstep(T, 11.6, 12.5) : 0);
    waiter.walk(3.5, [[21.7, -9.6], [22.6, -7.9], [24.3, -6.98]], { face: table }); waiter.lean(11.5, 12.7, .46, .05, .6).look(11.4, 12.8, SERVED, .4).look(13, LEFT, late); waiter.walk(LEFT, [[22.6, -7.9], [21.7, -9.6], [21.4, -11.7]], { face: PI }); waiter.turn(26, .3);
    for (const [from, to] of [[-1, 12.5], [FETCHED, ROUND + 1]]) waiter.hand('L', from, to, (T) => tray(T).add(V(0, -.012, 0)).addScaledVector(left(waiter.stance(T).yaw), .1), { fingers: [-.5, 0, .9], palm: [0, 1, 0], grip: .12 }).hand('R', from, to, (T) => tray(T).add(V(0, .01, 0)).addScaledVector(left(waiter.stance(T).yaw), -.15), { fingers: [.5, 0, .9], palm: [.4, .7, 0], grip: .3 });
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
            glass.visible = barman.mesh.visible; if (glass.visible) glass.position.copy(before(barman.stance(0), .3, .02, 1.13));
        },
        /** The bell rings: the receptionist looks up and greets again. */
        ring() { clerk.since = clock; clerk.near = Math.max(clerk.near, .6); on.greet?.(clerk); },
    };
}
