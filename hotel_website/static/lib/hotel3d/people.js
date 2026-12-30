// People of the hotel: photographed faces and clothes on a jointed body (people/, made by Microsoft Rocketbox, MIT) and actors whose
// pose is a pure function of story time, so the story runs forwards and backwards with the scroll. Walking is driven by distance: a planted foot never slides.
import { THREE } from './kit.js';

const { clamp, lerp, smoothstep } = THREE.MathUtils, V = (x = 0, y = 0, z = 0) => new THREE.Vector3(x, y, z);

// ---------------------------------------------------------------- light and skin
/**
 * Light on moving people. The sets carry baked light, which cannot follow someone around, so ``lightPeople(place)`` sets these:
 * ``sky`` / ``ground`` fill from above and below, ``key`` from ``keyDir``, ``rim`` from ``rimDir`` (all in world space).
 */
const peopleLight = Object.fromEntries(['sky', 'ground', 'key', 'rim'].map((k) => [k, { value: new THREE.Color() }]).concat(['keyDir', 'rimDir'].map((k) => [k, { value: V(0, 1, 0) }])));
const LIGHT = { // sky, ground, key, key direction, rim, rim direction
    garden: [0x6a62b0, .34, 0x5a3a3c, .25, 0xffc58e, .75, [-.2, .5, -1], 0xff9a6a, .9, [.5, .4, -1]],
    hall: [0xffe9d6, .44, 0x9a7c66, .24, 0xffeedd, .8, [.4, .8, .7], 0xffb877, .7, [-.2, .3, -1]],
    cab: [0xffe8d0, .42, 0xc09870, .3, 0xffecd4, .62, [0, 1, -.5], 0xffb060, .5, [0, .2, 1]],
    corridor: [0xffe8d2, .46, 0x8a6c58, .22, 0xffecd6, .75, [.2, .9, -.6], 0xffb877, .7, [0, .5, 1]],
    balcony: [0x8a78b8, .42, 0x9a6a58, .26, 0xffa468, .95, [.95, .25, .25], 0xffc08a, .8, [-.6, .5, 0]],
    dining: [0xffe6d0, .4, 0xa8846c, .3, 0xffe8d2, .8, [-.7, .55, .5], 0xa9b8f0, .7, [1, .4, -.3]],
    morning: [0xffe6d2, .5, 0xa8806a, .26, 0xffe0cc, .75, [.8, .6, .1], 0xffd0b0, .5, [-1, .4, .2]],
    dawn: [0xc4b4e0, .62, 0x7a5a5c, .3, 0xffd8c4, .8, [.2, .5, 1], 0xffbe88, .8, [0, .5, -1]],
    noon: [0xb8d4ff, .6, 0xb8a078, .4, 0xfff2da, 1, [-.4, .8, .7], 0xfff0d8, .5, [.5, .5, -1]],
    room: [0xffe8d4, .44, 0x9a7e6c, .22, 0xffecd8, .75, [-.7, .7, .2], 0xc9b4ea, .42, [1, .3, 0]],
};
/** The main light on everybody comes from ``dir``: whoever stands before a looking glass is lit by the lamps beside it. */
export const lightFrom = (dir) => { peopleLight.keyDir.value.copy(dir).normalize(); };
/** Lights everybody for a place of the hotel. */
export const lightPeople = (place) => {
    const [sky, a, ground, b, key, c, keyDir, rim, d, rimDir] = LIGHT[place];
    peopleLight.sky.value.set(sky).multiplyScalar(a); peopleLight.ground.value.set(ground).multiplyScalar(b); peopleLight.key.value.set(key).multiplyScalar(c);
    peopleLight.rim.value.set(rim).multiplyScalar(d); peopleLight.keyDir.value.set(...keyDir); peopleLight.rimDir.value.set(...rimDir);
};
const LIT = `{ vec3 N = geometryNormal, K = normalize((viewMatrix * vec4(keyDir, 0.)).xyz), R = normalize((viewMatrix * vec4(rimDir, 0.)).xyz), U = (viewMatrix * vec4(0., 1., 0., 0.)).xyz;
    float facing = dot(N, K), wrap = saturate(facing * .7 + .3), edge = pow(1. - saturate(dot(N, geometryViewDir)), 2.5);
    vec3 soft = mix(vec3(wrap * wrap), pow(vec3(wrap), vec3(1.1, 1.45, 1.6)), living); // light goes a little way into skin and comes out warm
    irradiance += PI * (mix(ground, sky, .5 + .5 * dot(N, U)) + key * soft + rim * (edge * 1.4 + .2) * saturate(dot(N, R) * .8 + .2));
    reflectedLight.directSpecular += key * saturate(facing) * BRDF_GGX(K, geometryViewDir, N, material) * PI; }`;

const FOLDER = new URL('people/', import.meta.url), ROLES = ['guest', 'receptionist', 'bellhop', 'waiter', 'housekeeper'];
const get = async (file) => { const response = await fetch(new URL(file, FOLDER)); if (!response.ok) throw new Error(`${file}: ${response.status}`); return response; };
/** A picture straight to the graphics card, ``size`` pixels at most; the unpacked copy in memory is let go at once. */
async function picture(name, size, colour) {
    const map = new THREE.Texture(await createImageBitmap(await (await get(`${name}.webp`)).blob(), { imageOrientation: 'flipY', premultiplyAlpha: 'none', colorSpaceConversion: 'none', resizeWidth: size, resizeHeight: size, resizeQuality: 'medium' }));
    if (colour) map.colorSpace = THREE.SRGBColorSpace;
    return Object.assign(map, { flipY: false, wrapS: THREE.ClampToEdgeWrapping, anisotropy: 4, needsUpdate: true, onUpdate: () => { map.image.close(); map.onUpdate = null; } });
}

/** ``part``: body, head (with eyes, teeth and most of the hair) or opacity (loose hair and lashes). */
async function material(role, part, size) {
    const hair = part === 'opacity', [map, normalMap, roughnessMap] = await Promise.all(hair ? [picture(`${role}-hair`, size, true)] : [picture(`${role}-${part}`, size, true), picture(`${role}-${part}-relief`, size), picture(`${role}-${part}-rough`, 256)]);
    const result = new THREE.MeshStandardMaterial({ name: `${role}-${part}`, map, roughness: hair ? .75 : 1, envMapIntensity: hair ? .25 : .6, ...(hair ? { alphaTest: .4, side: THREE.DoubleSide } : { normalMap, roughnessMap }) });
    return worn(result, part);
}
/** Somebody else with the same figure. skin: colour the skin is multiplied with; cold, warm: brightness to colour for the blue or the red cloth; crop: 1 for short black hair on a bald head. */
const DRESS = `
    {
        vec3 c = diffuseColor.rgb; float up = 1. - vMapUv.y, side = abs(vMapUv.x - .5), bright = dot(c, vec3(.3, .5, .2)), red = smoothstep(1.15, 1.6, c.r / max(c.b, .001));
        float cloth = (1. - living) * (cold.r + cold.g + cold.b > 0. ? smoothstep(1.3, 1.9, c.b / max(c.r, .001)) : warm.r + warm.g + warm.b > 0. ? red * (1. - step(up, .3) * step(.29, side)) : 0.);
        c = mix(mix(c, c * skin, red * (1. - cloth)), bright * (cold + warm), cloth);
        float stubble = fract(sin(dot(floor(vMapUv * 700.), vec2(12.9898, 78.233))) * 43758.5453);
        float hair = living * crop * smoothstep(.84, 1.3, stubble * .16 + length(vec2(side / .27, (up - .32) / .215))) * smoothstep(.44, .38, up) * (1. - smoothstep(.2, .22, side) * smoothstep(.3, .28, side) * smoothstep(.255, .275, up));
        diffuseColor.rgb = mix(c, vec3(.014, .011, .010), hair * (.72 + .2 * stubble));
    }`;
function worn(cloth, part, { skin = [1, 1, 1], cold = [0, 0, 0], warm = [0, 0, 0], crop = 0 } = {}) {
    cloth.onBeforeCompile = (shader) => {
        Object.assign(shader.uniforms, peopleLight, { living: { value: part === 'head' ? 1 : 0 }, skin: { value: V(...skin) }, cold: { value: V(...cold) }, warm: { value: V(...warm) }, crop: { value: crop } });
        shader.fragmentShader = shader.fragmentShader.replace('#include <common>', '#include <common>\nuniform vec3 sky, ground, key, rim, keyDir, rimDir, skin, cold, warm; uniform float living, crop;').replace('#include <map_fragment>', `#include <map_fragment>\n${DRESS}`).replace('#include <lights_fragment_maps>', `#include <lights_fragment_maps>\n${LIT}`);
    };
    return cloth;
}
export const dressed = (person, look) => ({ ...person, materials: person.materials.map((m, i) => person.parts[i][0] === 'opacity' ? m : worn(m.clone(), person.parts[i][0], look)) });

// ---------------------------------------------------------------- bodies
/** A person's file: length of the header, header (JSON), arrays. */
async function load(role, size) {
    const file = await (await get(`${role}.bin`)).arrayBuffer(), length = new DataView(file).getUint32(0, true), head = JSON.parse(new TextDecoder().decode(new Uint8Array(file, 4, length)));
    const read = (key, Type) => new Type(file, 4 + length + head.data[key][0], head.data[key][1]), geometry = new THREE.BufferGeometry();
    geometry.setAttribute('position', new THREE.BufferAttribute(Float32Array.from(read('position', Int16Array), (v) => v / 1e4), 3));
    geometry.setAttribute('normal', new THREE.BufferAttribute(read('normal', Int8Array), 4, true)); geometry.setAttribute('uv', new THREE.BufferAttribute(read('uv', Uint16Array), 2, true));
    geometry.setAttribute('skinIndex', new THREE.BufferAttribute(read('skinIndex', Uint8Array), 4)); geometry.setAttribute('skinWeight', new THREE.BufferAttribute(read('skinWeight', Uint8Array), 4, true));
    geometry.setIndex(new THREE.BufferAttribute(read('index', Uint16Array), 1)); geometry.morphTargetsRelative = true;
    geometry.morphAttributes.position = head.morphs.map((key) => { // the face: only the points that move are in the file
        const moved = new Float32Array(head.vertices * 3), by = read(key, Int16Array); read(`${key}At`, Uint16Array).forEach((at, i) => { for (let c = 0; c < 3; c++) moved[at * 3 + c] = by[i * 3 + c] / 1e5; });
        return Object.assign(new THREE.BufferAttribute(moved, 3), { name: key });
    });
    let start = 0; head.parts.forEach(([, count], i) => { geometry.addGroup(start, count, i); start += count; });
    return { ...head, geometry, materials: await Promise.all(head.parts.map(([part]) => material(role, part, size))) };
}
/** Everybody, with faces and clothes of ``size(role)`` pixels. */
export const loadPeople = async (size) => Object.fromEntries(await Promise.all(ROLES.map(async (role) => [role, await load(role, size(role))])));

/**
 * A figure: {mesh, bones, rest, ...}. Bones are named and placed for a stance with arms and legs straight down, which is what the acting
 * below reckons with; ``pos`` and ``q`` say how the photographed body really stood. The skeleton lives in world space: put the mesh in the scene itself.
 */
function figure({ geometry, materials, bones: list, ankle, back, front }, tall) {
    const bones = {}, rest = {}, mesh = new THREE.SkinnedMesh(geometry, materials), one = V(1, 1, 1);
    for (const { n, p, at } of list) {
        bones[n] = Object.assign(new THREE.Bone(), { name: n }); bones[n].position.fromArray(at); rest[n] = V(...at);
        if (p) { bones[p].add(bones[n]); rest[n].add(rest[p]); }
    }
    mesh.add(bones.hips);
    mesh.bind(new THREE.Skeleton(Object.values(bones), list.map(({ pos, q }) => new THREE.Matrix4().compose(V(...pos), new THREE.Quaternion(...q), one).invert())), new THREE.Matrix4());
    mesh.scale.setScalar(tall); mesh.frustumCulled = false; mesh.castShadow = true; mesh.receiveShadow = true; mesh.layers.enable(1);
    return { mesh, bones, rest, tall, shoe: { ankle, back, front } };
}

// ---------------------------------------------------------------- acting
const soft = (k) => { k = clamp(k, 0, 1); return k * k * k * (k * (k * 6 - 15) + 10); };
const wrap = (a) => Math.atan2(Math.sin(a), Math.cos(a));
/** 0 → 1 → 0 around [from, to], with soft shoulders of ``ease`` seconds (after ``from`` and after ``to``). */
const hold = (T, from, to, ease = .5) => soft((T - from) / ease) * (1 - soft((T - to) / ease));
/** How much of a gesture, look or lean there is now: between its seconds, or whatever its own ``amount()`` says (for people who react to the visitor). */
const much = (T, g) => g.amount ? g.amount() : hold(T, g.from, g.to, g.ease);
export const heading = (from, to) => Math.atan2(to.x - from.x, to.z - from.z);
const turnBy = (q, parent, world) => q.copy(parent).invert().multiply(world);
const frame = (dir, axis) => { const y = dir.clone().normalize(), x = axis.clone().addScaledVector(y, -axis.dot(y)).normalize(); return new THREE.Matrix4().makeBasis(x, y, V().crossVectors(x, y)); };
/** World rotation that takes a rest direction and a rest side axis to the wanted ones. */
const aim = (restDir, restAxis, dir, axis) => new THREE.Quaternion().setFromRotationMatrix(frame(dir, axis).multiply(frame(restDir, restAxis).transpose()));
const face = (a) => V(Math.sin(a), 0, Math.cos(a)), side = (a) => V(Math.cos(a), 0, -Math.sin(a)); // forwards, and towards the figure's left
const turned = (x, y, z) => new THREE.Quaternion().setFromEuler(new THREE.Euler(x, y, z, 'YXZ'));

/** How each of them carries themself: height against the photographed body, smile at rest, walking speed (m/s), step (m), and how much the hips and arms move. */
const MANNER = {
    guest: { tall: .965, smile: .7, speed: 1.28, step: .7, sway: 1.15, swing: 1, bob: 1, lean: .035, chin: 0 }, // relaxed
    bellhop: { tall: .97, smile: .8, speed: 1.32, step: .69, sway: .7, swing: .88, bob: 1, lean: -.005, chin: -.04 }, // brisk and upright
    receptionist: { tall: .965, smile: 1, speed: 1.15, step: .66, sway: .75, swing: .7, bob: .8, lean: 0, chin: -.02 }, // poised
    waiter: { tall: .965, smile: .8, speed: 1.12, step: .68, sway: .55, swing: .5, bob: .55, lean: .01, chin: -.02 }, // smooth, nothing may spill
    housekeeper: { tall: .95, smile: .6, speed: 1.15, step: .67, sway: 1, swing: .95, bob: 1, lean: .06, chin: .03 },
};
/**
 * How a hand holds a thing. ``at``: where the thing is in the hand, in metres out of the palm, along the fingers and towards the thumb.
 * ``joints``: thumb to little finger, each [sideways, turn, close, close, close], worked out so that the pads touch what they hold.
 */
const HOLDS = {
    stem: { at: [.04, .1, .018], joints: [[.13, .67, -.43, .32, .37], [.2, -.01, .53, 1.34, .77], [-.22, -.04, .48, 1.37, .83], [.03, -.09, .61, 1.09, .66], [-.22, -.05, .42, 1.09, .65]] }, // a wine glass, or anything thin across the fingers
    knob: { at: [.034, .116, .018], joints: [[.25, 1, -.67, .17, .18], [.25, -.08, -.1, .87, .93], [.21, -.12, -.1, 1.08, 1.1], [-.22, .03, -.07, 1.22, .74], [-.19, -.1, .32, .83, .5]] }, // from above, with the fingertips
    rim: { at: [.017, .112, .012], joints: [[.29, .11, -.7, .31, .3], [-.03, .1, -.03, 0, .01], [.01, -.02, -.08, .09, .02], [.01, .04, -.1, .1, 0], [.13, -.12, -.1, 0, 0]] }, // a plate or a card: thumb on top, fingers below
    pen: { at: [.038, .112, .022], joints: [[0, 1.12, -.42, .21, .13], [.24, -.06, .14, 1.1, .66], [-.23, .06, .1, 1.44, .86], [-.09, -.04, .39, 1.36, .83], [0, -.1, .15, 1.38, .82]] },
};
/* Gait, in steps walked (b). The foot that takes step j strikes with its heel at j - STRIKE, stands flat while the body
   passes over it, peels its heel and leaves the toe at j + OFF, then swings to step j + 2. Both feet are down between
   j + 1 - STRIKE and j + OFF: that is where a walker comes to rest. */
const STRIKE = .45, OFF = .7, HEEL_UP = .86, TOE_UP = .3;
const resting = (b, N) => b <= 0 || b >= N ? b : clamp(Math.round(b - (OFF + 1 - STRIKE) / 2) + (OFF + 1 - STRIKE) / 2, 0, N);

/**
 * Someone with a script. ``walk`` / ``turn`` move the feet; ``hand`` / ``carry`` / ``look`` / ``lean`` / ``talk`` are laid
 * over it. Everything takes story seconds; ``pose(T, clock)`` puts the whole body where it is at that moment (``clock`` keeps
 * breathing and blinking alive while the story stands still) and ``settle`` (0…1) lets a walker come down on both feet.
 */
export class Actor {
    constructor(person, role, x, z, face_ = 0, seed = role.length) {
        Object.assign(this, figure(person, MANNER[role].tall), { role, seed, manner: MANNER[role], settle: 0, moves: [], gestures: { L: [], R: [] }, carries: { L: [], R: [] }, looks: [], leans: [], talks: [], shows: [], seats: [] });
        this.leg = [this.rest.thighL.distanceTo(this.rest.shinL), this.rest.shinL.distanceTo(this.rest.footL)].map((v) => v * this.tall);
        this.reach = [this.rest.armL.distanceTo(this.rest.foreL), this.rest.foreL.distanceTo(this.rest.handL)].map((v) => v * this.tall);
        this.place(-1e3, x, z, face_);
    }
    get last() { return this.moves.at(-1); }
    /** Cut: stand somewhere else from this second on. */
    place(t, x, z, to) { const at = V(x, 0, z); this.moves.push({ t0: t, t1: t, N: 0, at: () => at, yaw: () => to, end: at, face: to, lead: 0 }); return t; }
    /** Walk along points (the current place is added in front); returns the time of arrival. */
    walk(t, points, { speed = this.manner.speed, face: final, step = this.manner.step } = {}) {
        const { end, face: from } = this.last, path = [end, ...points.map(([x, z]) => V(x, 0, z))], curve = path.length > 2 ? new THREE.CatmullRomCurve3(path, false, 'centripetal') : new THREE.LineCurve3(...path);
        const length = curve.getLength(), N = Math.max(1, Math.round(length / (step * this.tall))), ramp = Math.min(.9, length / speed * .5), seconds = length / speed + ramp;
        const tangent = (b) => { const d = curve.getTangentAt(clamp(b / N, .001, .999)); return Math.atan2(d.x, d.z); }, to = final ?? tangent(N);
        const yaw = (b) => { const along = tangent(b), start = from + wrap(along - from) * soft(b / Math.min(1.6, N)); return final === undefined ? start : start + wrap(to - start) * soft((b - N + 1.6) / 1.6); };
        this.moves.push({ t0: t, t1: t + seconds, N, walks: true, at: (b) => curve.getPointAt(clamp(b / N, 0, 1)), yaw, end: path.at(-1), face: to, lead: wrap(tangent(.5) - from) > 0 ? 1 : 0,
            progress: (T) => { const u = clamp(T - t, 0, seconds); return N / length * (u < ramp ? speed * u * u / (2 * ramp) : u > seconds - ramp ? length - speed * (seconds - u) ** 2 / (2 * ramp) : speed * (u - ramp / 2)); } });
        return t + seconds;
    }
    /** Turn on the spot by stepping round. */
    turn(t, to) {
        const { end, face: from } = this.last, by = wrap(to - from), N = Math.max(2, Math.ceil(Math.abs(by) / .85)), seconds = .4 * N + .2;
        this.moves.push({ t0: t, t1: t + seconds, N, at: () => end, yaw: (b) => from + by * soft(b / N) * .5 + by * clamp(b / N, 0, 1) * .5, end, face: from + by, lead: by > 0 ? 1 : 0, progress: (T) => N * clamp((T - t) / seconds, 0, 1) });
        return t + seconds;
    }
    /** Lead a hand to ``target`` (Vector3 or f(T), world). ``palm`` / ``fingers``: directions in the body's frame, ``grip`` 0…1 or ``hold``: see HOLDS (then the thing itself is at ``target``), ``pole``: where the elbow goes. */
    hand(at, from, to, target, options = {}) { this.gestures[at].push({ from, to, target, ease: .6, grip: .35, ...options }); return this; }
    /** Carry something heavy that hangs from this hand: see ``palm`` for where it is. */
    carry(at, from, to, ease = .45) { this.carries[at].push({ from, to, ease }); return this; }
    /** Hold a plate at both sides of its rim while ``middle(T)`` moves. */
    bear(from, to, middle, r = .16) { for (const [at, s] of [['L', 1], ['R', -1]]) this.hand(at, from, to, (T) => middle(T).clone().addScaledVector(side(this.stance(T).yaw), s * (r - .014)).add(V(0, .016, 0)), { hold: 'rim', fingers: [-s, -.05, .62], palm: [0, 1, 0], pole: [s * .5, -1, -.35] }); return this; }
    /** Stand like a waiter who has done his part: this arm behind the back. */
    behind(at, from, to, ease = .6) { const s = at === 'L' ? 1 : -1; return this.hand(at, from, to, () => this.joint('spine', V(s * .03, 0, -.175)), { fingers: [-s * .8, -.3, 0], palm: [0, 0, -1], grip: .4, ease }); }
    look(from, to, target, ease = .45, amount) { this.looks.push({ from, to, target, ease, amount }); return this; }
    /** Bend forward by ``angle`` at the hips and sink on bent knees by ``dip`` metres. */
    lean(from, to, angle, dip = 0, ease = .55) { this.leans.push({ from, to, angle, dip, ease }); return this; }
    /** In conversation: ``speaking`` moves a hand with the words, a listener nods. */
    talk(from, to, speaking = false, amount) { this.talks.push({ from, to, speaking, amount, ease: .5 }); return this; }
    /** Palms together. */
    namaste(from, to, options) { for (const [at, s] of [['L', 1], ['R', -1]]) this.hand(at, from, to, () => this.joint('chest', V(s * .014, .07, .24)), { fingers: [0, 1, .2], palm: [-s, 0, 0], grip: .02, pole: [s, -.6, -.1], ease: .55, ...options }); return this; }
    /** On a chair: ``place`` them where the chair stands. */
    sit(from, to, seat = .5) { this.seats.push([from, to, seat]); return this; }
    /** On stage only between these seconds. */
    show(from, to) { this.shows.push([from, to]); return this; }
    /** World position of a joint, or of a point that moves with it. Valid after pose(). */
    joint(name, offset) { return (offset ? offset.clone() : V()).applyMatrix4(this.bones[name].matrixWorld); }
    /** Where the fingers close. Valid after pose(). */
    palm(at) { return this.joint('hand' + at, V(0, -.075, 0)); }
    /** Between the eyes, upright: known without posing the body, so people can look at each other in any order. */
    eye(T) { return this.stance(T).pos.setY(this.rest.eyeL.y * this.tall); }
    /** Ground position and heading at T. */
    stance(T) {
        let m = this.moves[0];
        for (const move of this.moves) if (move.t0 <= T) m = move;
        let b = m.progress ? m.progress(T) : 0;
        if (this.settle) b = lerp(b, resting(b, m.N), this.settle);
        return { m, b, pos: m.at(b).clone(), yaw: m.yaw(b) };
    }

    /** Ankle target of one foot: {at, yaw, pitch (+ heel up), planted: step it stands on or null}. */
    foot(m, b, index) {
        const { N } = m, { tall, shoe } = this, s = index ? -1 : 1, first = (1 + m.lead) % 2 === index ? 1 : 2, steps = [0];
        for (let j = first; j <= N + 1 && N; j += 2) steps.push(j);
        const strike = (j) => Math.min(j - STRIKE, N), off = (i) => i === steps.length - 1 ? Infinity : Math.max(i ? steps[i] + OFF : first - 2 + OFF, 0);
        const plant = (i) => {
            const j = clamp(steps[i], 0, N), yaw = m.yaw(j), wide = lerp(.092, .062, m.walks ? clamp(Math.min(j, N - j), 0, 1) : 0);
            return { at: m.at(j).clone().addScaledVector(side(yaw), s * wide * tall), yaw: yaw + s * .09 };
        };
        // how hard heel and toe work at a footfall depends on how far the foot travels
        const big = (i, k) => i < 0 || k >= steps.length ? 0 : clamp(plant(i).at.distanceTo(plant(k).at) / .9, 0, 1);
        const toeAt = (i) => HEEL_UP * big(i, i + 1) * clamp(off(i) / .6, 0, 1), heelAt = (i) => i && steps[i] <= N ? TOE_UP * big(i - 1, i) : 0;
        const rolled = (p, pitch) => { // the ankle rolls about the toe or the heel, which stays where it is on the floor
            const pivot = pitch > 0 ? shoe.front * .8 : shoe.back, c = Math.cos(pitch), n = Math.sin(pitch);
            return p.at.clone().addScaledVector(face(p.yaw), (pivot + shoe.ankle * n - pivot * c) * tall).setY((shoe.ankle * c + pivot * n) * tall);
        };
        for (let i = 0; i < steps.length; i++) {
            if (b <= off(i)) {
                const p = plant(i), pitch = (i ? -heelAt(i) * (1 - smoothstep(b - strike(steps[i]), 0, .24)) : 0) + (off(i) === Infinity ? 0 : toeAt(i) * clamp((b - off(i) + .75) / .75, 0, 1) ** 3);
                return { at: rolled(p, pitch), yaw: p.yaw, pitch, planted: steps[i] };
            }
            const from = off(i), to = strike(steps[i + 1]);
            if (b < to) {
                const w = clamp((b - from) / (to - from), 0, 1), A = plant(i), B = plant(i + 1), P = toeAt(i), Q = -heelAt(i + 1), k = w * w * (3 - 2 * w), a = rolled(A, P), c = rolled(B, Q);
                const at = a.clone().lerp(c, k); at.y = lerp(a.y, c.y, k) + .07 * big(i, i + 1) * Math.sin(Math.PI * w) * (1.2 - .7 * w) * tall;
                return { at, yaw: A.yaw + wrap(B.yaw - A.yaw) * k, pitch: lerp(P, Q, smoothstep(w, .02, .85)), planted: null };
            }
        }
    }

    pose(T, clock = T) {
        const { bones, rest, tall, manner, seed } = this;
        this.mesh.visible = !this.shows.length || this.shows.some(([a, z]) => T >= a && T < z);
        if (!this.mesh.visible) return;
        const { m, b, pos, yaw } = this.stance(T), facing = turned(0, yaw, 0);
        const moving = m.effort ?? (m.N ? smoothstep(Math.min(b, m.N - b), 0, .8) : 0), pace = m.walks ? moving : moving * .15, still = 1 - moving;
        // which leg is forward (+1 left, -1 right) and which one the body is over
        const s = m.lead ? 1 : -1, forward = s * Math.sin(Math.PI * b) * pace, over = -s * Math.cos(Math.PI * b) * pace, twist = forward * (.8 + .2 * manner.sway);
        const seat = this.seats.find(([a, z]) => T >= a && T < z)?.[2];
        const breathe = Math.sin(clock * 1.75 + seed * 2.1), rests = seat ? 0 : clamp(Math.sin(clock * .33 + seed * 1.9) * 2.6, -1, 1) * still; // weight on one leg
        const leaning = this.leans.reduce((sum, l) => { const k = much(T, l); return { angle: sum.angle + l.angle * k, dip: sum.dip + l.dip * k }; }, { angle: 0, dip: 0 });
        const upright = 1 - clamp(leaning.angle * 3 + leaning.dip * 6, 0, 1), free = rests * upright;
        const load = (at) => this.carries[at].reduce((w, c) => Math.max(w, hold(T, c.from, c.to, c.ease)), 0), heavy = load('L') - load('R');
        // pelvis: over the standing foot, turning with the leg that leads, the free side a little low
        const hips = pos.clone().addScaledVector(side(yaw), (over * .02 * manner.sway + free * .034) * tall).addScaledVector(face(yaw), -Math.sin(leaning.angle) * .2 - leaning.dip * .25);
        const pelvis = turned(.02 + leaning.angle * .42 + leaning.dip * .25, yaw - twist * .082, over * .055 * manner.sway + free * .045);
        const feet = [0, 1].map((i) => this.foot(m, b, i));
        if (seat) feet.forEach(({ at }, i) => at.addScaledVector(face(yaw), .4 - i * .07).addScaledVector(side(yaw), i ? -.03 : .03));
        // height: highest as the body passes over the foot, and never more than a leg can reach
        const limit = (this.leg[0] + this.leg[1]) * .9975, high = (seat ? (seat + .1) / tall : rest.hips.y - .017 + (.015 * Math.cos(Math.PI * 2 * b) * manner.bob - .006) * pace) * tall - leaning.dip;
        let low = 0;
        const reachable = [0, 1].map((i) => {
            const joint = rest[i ? 'thighR' : 'thighL'].clone().sub(rest.hips).multiplyScalar(tall).applyQuaternion(pelvis), ankle = feet[i].at, flat = Math.hypot(ankle.x - hips.x - joint.x, ankle.z - hips.z - joint.z);
            return ankle.y + Math.sqrt(Math.max(limit ** 2 - flat ** 2, .04)) - joint.y;
        });
        for (const h of [high, ...reachable]) low += Math.exp(-(h - high) / .004);
        hips.y = high - .004 * Math.log(low); // a soft minimum: no kink when a leg becomes the limit
        this.mesh.position.set(0, 0, 0);
        bones.hips.position.copy(hips).divideScalar(tall);
        bones.hips.quaternion.copy(pelvis);
        // trunk: the chest turns against the pelvis and leans into the walk
        const talk = this.talks.reduce((t, c) => { const k = much(T, c); return c.speaking ? { say: t.say + k, hear: t.hear } : { say: t.say, hear: t.hear + k }; }, { say: 0, hear: 0 });
        const gaze = { yaw: 0, pitch: 0 }, eye = V(pos.x, hips.y + (rest.eyeL.y - rest.hips.y) * tall, pos.z);
        for (const l of this.looks) {
            const k = much(T, l); if (!k) continue;
            const to = (typeof l.target === 'function' ? l.target(T) : l.target.isVector3 ? l.target : l.target.eye(T)).clone().sub(eye);
            gaze.yaw = lerp(gaze.yaw, clamp(wrap(Math.atan2(to.x, to.z) - yaw), -1.35, 1.35), k); gaze.pitch = lerp(gaze.pitch, clamp(-Math.atan2(to.y, Math.hypot(to.x, to.z)), -.5, .65), k);
        }
        const leads = m.N ? clamp(wrap(m.yaw(Math.min(b + 1.3, m.N)) - yaw), -.8, .8) * moving : 0; // head and shoulders lead a turn
        bones.spine.quaternion.copy(turned(leaning.angle * .34 + manner.lean * pace - leaning.dip * .1, twist * .087 + gaze.yaw * .08 + leads * .15, -over * .044 - free * .035 + heavy * .035));
        bones.chest.quaternion.copy(turned(leaning.angle * .28 + breathe * .011, twist * .11 + gaze.yaw * .14 + leads * .2, -over * .042 - free * .025 + heavy * .045));
        this.mesh.updateMatrixWorld(true);
        // head: level, looking where the person goes or at whom they speak with, nodding in conversation
        const nod = .075 * Math.max(0, Math.sin(clock * 2.9 + seed)) ** 4 * talk.hear + .03 * Math.sin(clock * 4.3 + seed) * talk.say;
        const head = turned(gaze.pitch + leaning.angle * .22 + manner.chin * (1 - Math.min(1, Math.abs(gaze.pitch) * 3)) + nod + Math.sin(clock * .9 + seed) * .012,
            yaw + gaze.yaw + leads * .7 * (1 - Math.min(1, Math.abs(gaze.yaw))) + Math.sin(clock * .53 + seed * 3) * .035 * still + Math.sin(clock * 1.9) * .03 * talk.say, -free * .02);
        const chest = bones.chest.getWorldQuaternion(new THREE.Quaternion());
        turnBy(bones.neck.quaternion, chest, chest.clone().slerp(head, .45));
        bones.neck.updateMatrixWorld(true);
        turnBy(bones.head.quaternion, bones.neck.getWorldQuaternion(new THREE.Quaternion()), head);
        // face: blinking, words on the lips, a smile that warms up in company, eyes a little ahead of the head
        const blink = (clock + seed * 1.37) % 3.9, word = talk.say * (.5 + .5 * Math.sin(clock * 1.7 + seed)) ** .5, glance = Math.sin(Math.floor(clock * .7 + seed) * 12.9) * .07 * still;
        this.mesh.morphTargetInfluences = [blink < .17 ? Math.sin(blink / .17 * Math.PI) : 0, word * Math.max(0, Math.sin(clock * 11.3) * .3 + Math.sin(clock * 7.1 + 1) * .18), word * Math.max(0, Math.sin(clock * 5.3 + 2)) * .45, manner.smile * (.75 + .5 * Math.max(talk.hear, talk.say * .6))];
        for (const L of ['L', 'R']) bones['eye' + L].rotation.set(clamp(gaze.pitch * .15, -.1, .1), clamp(gaze.yaw * .2, -.2, .2) + glance, 0, 'YXZ');
        // legs
        feet.forEach(({ at, yaw: toe, pitch }, i) => {
            const L = i ? 'R' : 'L', s_ = i ? -1 : 1;
            this.limb('thigh' + L, 'shin' + L, at, face(toe).multiplyScalar(.5).add(face(yaw)).addScaledVector(side(yaw), s_ * .06), this.leg, 1);
            turnBy(bones['foot' + L].quaternion, bones['shin' + L].getWorldQuaternion(new THREE.Quaternion()), turned(pitch, toe, 0));
        });
        // arms: hanging or swinging against the legs, then carrying, then whatever the script asks for
        for (const [s_, L] of [[1, 'L'], [-1, 'R']]) {
            const shoulder = this.joint('arm' + L), heft = load(L), lag = s * Math.sin(Math.PI * (b - .14)) * pace;
            const swing = -s_ * lag * manner.swing * (1 - heft * .85), a = .39 * swing - .035 * pace + .02 * still; // as far behind the body as in front
            const bend = .1 + breathe * .008 + .14 * pace * (1 + swing) - heft * .14, out = .17 + heft * .38; // the elbow folds as the hand comes forward
            const local = V(s_ * out, -Math.cos(a), Math.sin(a)).normalize().multiplyScalar(this.reach[0]).add(V(-s_ * (.03 - heft * .1), -Math.cos(a + bend), Math.sin(a + bend)).normalize().multiplyScalar(this.reach[1]));
            const offset = local.applyQuaternion(facing), pole = V(s_ * .45, -.2, -1);
            let grip = lerp(.22, .95, heft), palm = V(-s_, 0, -.25).applyQuaternion(facing), fingers = null, turnIn = 0, joints = null, closed = 0;
            const reaches = [...this.gestures[L]];
            if (talk.say && s_ < 0 && !heft) reaches.unshift({ amount: () => talk.say, fingers: [.25, .45, 1], palm: [.4, .9, -.2], grip: .15, pole: [-.9, -.7, -.3],
                target: () => this.joint('chest', V(-.14 + .045 * Math.sin(clock * 2.2), -.02 + .05 * Math.sin(clock * 3.4 + 1), .3)) });
            for (const g of reaches) {
                const k = much(T, g); if (!k) continue;
                const goal = (typeof g.target === 'function' ? g.target(T) : g.target).clone();
                if (g.hold) { // the wrist goes where the thing lies between the fingers
                    const along = V(...g.fingers).normalize(), out = V(...g.palm).addScaledVector(along, -along.dot(V(...g.palm))).normalize(), [x, y, z] = HOLDS[g.hold].at;
                    goal.sub(out.clone().multiplyScalar(x).addScaledVector(along, y).addScaledVector(V().crossVectors(out, along), z * s_).multiplyScalar(tall).applyQuaternion(facing)); joints = HOLDS[g.hold].joints; closed = k;
                } else { closed *= 1 - k; if (g.fingers) goal.addScaledVector(V(...g.fingers).normalize().applyQuaternion(facing), -.075 * tall); } // the palm goes to the target, not the wrist
                goal.sub(shoulder);
                const from = offset.clone(), far = lerp(from.length(), goal.length(), k), spin = new THREE.Quaternion().setFromUnitVectors(from.clone().normalize(), goal.clone().normalize());
                offset.applyQuaternion(new THREE.Quaternion().slerp(spin, k)).setLength(far);
                grip = lerp(grip, g.grip, k); if (g.pole) pole.lerp(V(...g.pole), k);
                if (g.palm) palm = palm.clone().lerp(V(...g.palm).normalize().applyQuaternion(facing), k);
                if (g.fingers) { fingers = V(...g.fingers).normalize().applyQuaternion(facing); turnIn = k; } else turnIn *= 1 - k;
            }
            const wrist = offset.add(shoulder), raised = clamp((wrist.y - shoulder.y) / this.reach[0] + .55, 0, 1.4);
            bones['clav' + L].rotation.set(0, 0, s_ * (raised * .16 - .05)); bones['clav' + L].updateMatrixWorld(true);
            this.limb('arm' + L, 'fore' + L, wrist, pole.clone().applyQuaternion(facing), this.reach, -1);
            const fore = wrist.clone().sub(this.joint('fore' + L)).normalize(), dir = fingers ? fore.lerp(fingers, turnIn) : fore;
            turnBy(bones['hand' + L].quaternion, bones['fore' + L].getWorldQuaternion(new THREE.Quaternion()), aim(V(0, -1, 0), V(-s_, 0, 0), dir, palm));
            const wring = bones['hand' + L].quaternion, roll = 2 * Math.atan2(wring.y, wring.w); bones['roll' + L].rotation.y = wrap(roll) * .85; // the forearm turns with the hand
            for (let f = 0; f < 5; f++) for (let j = 0; j < 3; j++) { // each finger closes joint by joint, the little one first
                const curl = f ? grip * [1.15, 1.35, .8][j] * (.86 + f * .07) + .06 : grip * [.25, .45, .5][j], [aside, turn, ...close] = joints?.[f] || [0, 0, 0, 0, 0];
                bones[`f${f}${j}${L}`].rotation.set(j ? 0 : lerp(f ? (2.5 - f) * .09 : grip * .35, aside, closed), j ? 0 : -s_ * turn * closed, -s_ * lerp(curl, close[j], closed));
            }
        }
        this.mesh.updateMatrixWorld(true);
    }
    /** Two-bone reach: ``sign`` 1 bends like a knee, -1 like an elbow (joint towards ``pole``). */
    limb(upper, lower, target, pole, [l1, l2], sign) {
        const { bones, rest } = this, start = this.joint(upper), line = target.clone().sub(start), d = clamp(line.length(), .05, (l1 + l2) * .9995), dir = line.normalize();
        const side = pole.clone().addScaledVector(dir, -pole.dot(dir)).normalize(), along = (l1 * l1 - l2 * l2 + d * d) / (2 * d), out = Math.sqrt(Math.max(l1 * l1 - along * along, 0)), middle = dir.clone().multiplyScalar(along).addScaledVector(side, out);
        const axis = V().crossVectors(side, dir).multiplyScalar(sign), tip = upper.at(-1) === 'L' ? 'L' : 'R', end = (upper.startsWith('arm') ? 'hand' : 'foot') + tip, X = V(1, 0, 0);
        turnBy(bones[upper].quaternion, bones[upper].parent.getWorldQuaternion(new THREE.Quaternion()), aim(rest[lower].clone().sub(rest[upper]), X, middle, axis));
        bones[upper].updateMatrixWorld(true);
        turnBy(bones[lower].quaternion, bones[upper].getWorldQuaternion(new THREE.Quaternion()), aim(rest[end].clone().sub(rest[lower]), X, dir.multiplyScalar(d).sub(middle), axis));
        bones[lower].updateMatrixWorld(true);
    }
}

/** Soft dark spots on the floor under feet and wheels, set anew every frame. ``layer``: who sees them, see createVisitor. */
export function footShadows(kit, scene, most = 24, layer = 0) {
    const mesh = new THREE.InstancedMesh(new THREE.PlaneGeometry(1, 1).rotateX(-Math.PI / 2), kit.pool(0, 0, 0, 1, 1).children[0].material.clone(), most), M = new THREE.Matrix4(), q = new THREE.Quaternion(), up = V(0, 1, 0);
    Object.assign(mesh.material, { vertexColors: false, opacity: .5 }).color.set(0); mesh.frustumCulled = false; mesh.renderOrder = 1; mesh.layers.set(layer); scene.add(mesh);
    const shades = {
        clear() { mesh.count = 0; mesh.instanceMatrix.needsUpdate = true; },
        add(x, z, width, depth, yaw = 0) { if (mesh.count < most) mesh.setMatrixAt(mesh.count++, M.compose(V(x, .012, z), q.setFromAxisAngle(up, yaw), V(width, 1, depth))); },
        feet({ bones }, each) { for (const at of ['L', 'R']) { const p = V().setFromMatrixPosition(bones[`foot${at}`].matrixWorld); shades.add(p.x, p.z, .34 - p.y * .4, .42 - p.y * .4); each?.(p); } },
    };
    return shades;
}
