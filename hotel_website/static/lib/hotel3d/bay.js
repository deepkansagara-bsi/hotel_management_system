// The bay behind every window of the hotel: sky, sea, beach, palms, lantern-lit boats. At sunset, unless ``sky(hour)`` says otherwise.
// Built looking out to sea along −Z from the edge of the terrace (z 0, sand at y 0). Turn and lower the group to fit a set.
import { THREE, random } from './kit.js';
import { frond, palette } from './decor.js';

const SKY = /* glsl */`
float h2(vec2 p){ vec3 q = fract(vec3(p.xyx) * .1031); q += dot(q, q.yzx + 33.33); return fract((q.x + q.y) * q.z); }
float n2(vec2 p){ vec2 i = floor(p), f = fract(p); f = f*f*(3.-2.*f); return mix(mix(h2(i), h2(i+vec2(1,0)), f.x), mix(h2(i+vec2(0,1)), h2(i+vec2(1,1)), f.x), f.y); }
uniform vec3 lowAway, lowSun, midAway, midSun, high, cloudAway, cloudSun, deepSea, foamed, sun, moon; uniform float sunlight, moonlight, stars;
vec3 air(vec3 d){ float h = max(d.y, 0.), s = dot(normalize(d.xz), normalize(sun.xz)) * .5 + .5, s3 = s * s * s;
  vec3 c = mix(mix(lowAway, lowSun, s3), mix(midAway, midSun, s3), smoothstep(0., .17, h)); c = mix(c, high, smoothstep(.08, .62, h)); float near = max(dot(d, sun), 0.);
  return c + sunlight * (vec3(1.28, .5, .16) * pow(near, 60.) + vec3(.3, .125, .055) * pow(near, 9.)) + moonlight * vec3(.1, .13, .22) * pow(max(dot(d, moon), 0.), 24.); }`;
// The colours of the sky through the day, by the hour: away from the sun and towards it, near the horizon and above; then clouds, sea and foam;
// last the height of the sun and how strong sun, moon and stars are. In between they melt into each other.
const NIGHT = [[.035, .045, .13], [.05, .06, .17], [.014, .02, .08], [.018, .026, .1], [.005, .008, .04], [.02, .025, .07], [.05, .06, .15], [.004, .008, .035], [.09, .11, .2]];
const DAWN = [[.95, .5, .5], [1.15, .62, .5], [.4, .34, .62], [.62, .42, .6], [.1, .17, .46], [.75, .42, .55], [1.3, .75, .68], [.03, .07, .17], [.6, .5, .58]];
const DAY = [[.6, .78, 1], [.85, .92, 1.02], [.24, .46, .9], [.36, .56, .95], [.06, .2, .62], [.95, .98, 1.05], [1.15, 1.12, 1.08], [.012, .11, .22], [.85, .92, .95]];
const DUSK = [[.2, .11, .3], [1.5, .5, .2], [.09, .07, .26], [.62, .2, .34], [.022, .028, .12], [.14, .08, .27], [1.35, .42, .36], [.012, .02, .07], [.5, .34, .42]];
const HOURS = [[0, NIGHT, -.3, 0, 1, 1], [5, NIGHT, -.3, 0, .8, 1], [6.4, DAWN, -.3, 0, 0, .15], [8.6, DAWN, -.3, 0, 0, 0], [10.5, DAY, .9, 0, 0, 0], [15.5, DAY, .7, .3, 0, 0], [17.6, DUSK, .03, 1, 0, .4], [18.1, DUSK, .03, 1, 0, .4], [18.5, DUSK, -.03, .75, 0, .5], [19.6, NIGHT, -.2, 0, 1, 1], [24, NIGHT, -.3, 0, 1, 1]];
const COLOURS = ['lowAway', 'lowSun', 'midAway', 'midSun', 'high', 'cloudAway', 'cloudSun', 'deepSea', 'foamed'];
const WORLD = 'varying vec3 w; varying vec3 o; void main(){ o = position; vec4 p = modelMatrix * vec4(position, 1.); w = p.xyz; gl_Position = projectionMatrix * viewMatrix * p; }';
const OUT = '\n#include <tonemapping_fragment>\n#include <colorspace_fragment>\n';

export function buildBay(kit, { palms = 26, pool = true } = {}) {
    const group = new THREE.Group(), r = random(77), far = new THREE.Group();
    const uniforms = Object.fromEntries([...COLOURS, 'sun', 'moon'].map((k) => [k, { value: new THREE.Vector3() }]).concat(['time', 'sunlight', 'moonlight', 'stars'].map((k) => [k, { value: 0 }]), [['turn', { value: new THREE.Matrix3() }]]));
    const own = (fragmentShader, options) => new THREE.ShaderMaterial({ vertexShader: WORLD, fragmentShader, uniforms, ...options });

    const sky = new THREE.Mesh(new THREE.SphereGeometry(420, 32, 20), own(`varying vec3 w, o; uniform float time; ${SKY}
        void main(){ vec3 d = normalize(o); vec3 c = air(d); vec2 p = d.xz / (max(d.y, 0.) + .16) * vec2(1.1, 3.4); p.x += time * .004;
          float f = 0., a = .5; for (int i = 0; i < 5; i++) { f += a * n2(p); p = p * 2.07 + 3.1; a *= .5; } float s = dot(normalize(d.xz), normalize(sun.xz)) * .5 + .5;
          float cloud = smoothstep(.46, .78, f) * smoothstep(.0, .06, d.y) * (1. - smoothstep(.45, .9, d.y)); c = mix(c, mix(cloudAway, cloudSun, s * s) * (.55 + .7 * (1. - f)), cloud * .75);
          c += sunlight * vec3(7., 3.3, 1.2) * smoothstep(.99955, .9997, dot(d, sun)) + moonlight * vec3(2.4, 2.6, 2.9) * smoothstep(.99965, .99975, dot(d, moon)) * (.75 + .25 * n2(d.xy * 90.)); vec2 q = d.xz / (d.y + .3) * 230.; float st = h2(floor(q)); c += step(.9975, st) * smoothstep(mix(.42, .02, stars), mix(1., .3, stars), d.y) * (1. - cloud) * 2. * stars * (1. - smoothstep(.1, .4, length(fract(q) - .5)));
          gl_FragColor = vec4(c, 1.); ${OUT} }`, { side: THREE.BackSide, depthWrite: false }));
    sky.renderOrder = -2; sky.layers.enable(1); far.add(sky); // layer 1: seen in polished floors and pools

    const water = (x0, x1, z0, z1, y, lagoon) => {
        const g = new THREE.PlaneGeometry(x1 - x0, z1 - z0).rotateX(-Math.PI / 2).translate((x0 + x1) / 2, y, (z0 + z1) / 2);
        return new THREE.Mesh(g, own(`varying vec3 w, o; uniform float time; uniform mat3 turn; ${SKY}
            float wave(vec2 p){ return n2(p + time * .35) + .5 * n2(p * 2.3 - time * .5) + .25 * n2(p * 5.1 + time * .8); }
            void main(){ vec3 v = turn * normalize(w - cameraPosition); float dist = distance(w, cameraPosition), k = ${lagoon ? '.05' : '.2'} / (1. + dist * .02); vec2 p = o.xz * vec2(${lagoon ? '1.3, 1.6' : '.5, .9'}); float a = wave(p);
              vec3 n = normalize(vec3((a - wave(p + vec2(.12, 0.))) * k * 8., 1., (a - wave(p + vec2(0., .12))) * k * 8.)), q = reflect(v, n); q.y = abs(q.y); float f = .03 + .97 * pow(1. - max(dot(-v, n), 0.), 5.);
              vec3 deep = ${lagoon ? 'vec3(.015, .1, .13) + vec3(.06, .34, .36) * (.6 + .4 * a) * exp(-min(min(o.x - (' + x0.toFixed(1) + '), ' + x1.toFixed(1) + ' - o.x), min(o.z - (' + z0.toFixed(1) + '), ' + z1.toFixed(1) + ' - o.z)) * .8)' : 'deepSea'};
              vec3 c = mix(deep, air(normalize(q)), clamp(f, 0., 1.)); c += vec3(3.4, 1.3, .45) * (sunlight * pow(max(dot(normalize(q), normalize(sun + vec3(0., .03, 0.))), 0.), 220.) * .8); vec3 m = normalize(q); c += moonlight * vec3(.6, .7, .95) * pow(max(1. - length(vec2((m.x - moon.x) * 1.4, (m.y - moon.y) * .45)), 0.), 30.) * (.3 + a);
              ${lagoon ? '' : 'float shore = smoothstep(-34., -27.5, o.z), foam = smoothstep(.62, .9, n2(vec2(o.x * .5, o.z * 1.5 + time * .4)) + shore * .45 - .1) * smoothstep(-44., -29., o.z); c = mix(c, foamed, foam * .7); c = mix(c, air(normalize(vec3(v.x, .012, v.z))), smoothstep(90., 330., dist) * .85);'}
              gl_FragColor = vec4(c, 1.); ${OUT} }`));
    };
    far.add(water(-380, 380, -400, -27, -.35));
    if (pool) far.add(water(-19, 19, -15, -3.2, -.12, true));

    // Sand, terrace edge, headlands
    const land = kit.batch(), sand = kit.material('sand', { color: 0x8a6a58, roughness: 1 }), hill = kit.material('hill', { color: 0x15122e, roughness: 1 }), bark = kit.material('bark', { color: 0x4a3527, roughness: .95 });
    land.add(sand, kit.sheet(40, 10, (u, v) => [(u - .5) * 260, -.18 - .5 * v * v + .1 * Math.sin(u * 60) * Math.sin(v * 7), -15 - v * 18]));
    for (const s of [-1, 1]) land.add(sand, kit.sheet(6, 4, (u, v) => [s * (19 + (s < 0 ? 1 - u : u) * 110), -.05 + .1 * Math.sin(u * 9), 4 - v * 20]));
    for (const [x, z, w, h, seed] of [[-150, -190, 170, 26, 3], [175, -210, 150, 20, 9], [-250, -120, 120, 34, 5], [270, -130, 130, 30, 2]]) {
        land.add(hill, kit.sheet(40, 3, (u, v) => [x + (u - .5) * w, -1 + (1 - v) * h * Math.sin(Math.PI * u) ** .8 * (.75 + .18 * Math.sin(u * 11 + seed) + .05 * Math.sin(u * 67 + seed) + .04 * Math.sin(u * 131)), z + v * 14]));
    }
    if (pool) land.add(kit.mat.honey, kit.box(-19.6, 19.6, -.3, 0, -3.2, .5), kit.box(-19.6, 19.6, -.3, 0, -15.6, -15), kit.box(-19.6, -19, -.3, 0, -15, -3), kit.box(19, 19.6, -.3, 0, -15, -3));
    far.add(land.build({ cast: false }));

    // Palms: three shapes, many places
    const places = [[], [], []]; let left = palms;
    while (left > 0) { const x = (r() - .5) * 110, z = -15.5 - r() * 9; if (Math.abs(x - 5) < 6.5) continue; places[left % 3].push(kit.at(x, -.35, z, r() * 6.28, .8 + r() * .5)); left--; }
    for (const [x, z, k, s] of [[-12, -16.5, 0, 1.15], [-9.4, -17.6, 1, .95], [15.5, -16.6, 2, 1.1], [18, -18, 0, 1.2], [-21, -2, 1, 1], [21.5, -3, 2, 1]]) places[k].push(kit.at(x, -.3, z, x, s));
    places.forEach((spots, i) => far.add(palm(kit, 31 + i).scatter(spots, { cast: false, reflect: false })));

    // Boats with a lantern at the mast
    const boat = kit.batch(), hull = kit.material('hull', { color: 0x2c1a1c, roughness: .8, side: THREE.DoubleSide });
    boat.add(hull, kit.sheet(14, 6, (u, v) => { const t = u * 2 - 1, w = .75 * (1 - t ** 4) ** .8, a = v * Math.PI; return [t * 3.6, -.45 * Math.sin(a) * (1 - t * t * .5) + .9 * t ** 4 + .2, Math.cos(a) * w]; }), kit.cylinder(.3, 0, 3.4, 0, .045), kit.box(-1.5, .9, .95, 1.02, -.6, .6), ...[-1.4, .8].flatMap((x) => [-.55, .55].map((z) => kit.cylinder(x, 0, 1, z, .03))));
    boat.add(kit.mat.lamp, kit.sphere(.3, 2.5, 0, .17, 8), kit.sphere(3.3, 1.35, 0, .11, 6));
    const boats = [[-11, -46, .4], [7, -62, 2.7], [24, -52, .2], [-30, -78, 3], [40, -95, .5], [2, -120, 2.9], [-60, -110, .1]], fleet = boat.scatter(boats.map(([x, z, a]) => kit.at(x, -.35, z, a)), { cast: false });
    far.add(fleet);
    // Lantern posts along the sand, and lights on the far shore
    const post = kit.batch().add(bark, kit.cylinder(0, 0, 1.5, 0, .03, .03, 6)).add(kit.mat.lamp, kit.sphere(0, 1.62, 0, .12, 8)), glow = kit.pools(), spots = [];
    for (let x = -44; x <= 44; x += 5.5) { const z = -17.2 + Math.sin(x) * .8; spots.push(kit.at(x, -.3, z)); glow.light(x, -.12, z, 3.4, 3.4, .5); }
    far.add(post.scatter(spots, { cast: false }), glow.build());
    const shore = new THREE.Points(new THREE.BufferGeometry().setAttribute('position', new THREE.Float32BufferAttribute(Array.from({ length: 70 }, (_, i) => { const s = i % 2 ? 1 : -1; return [s * (80 + r() * 130), .4 + r() * r() * 7, -176 - r() * 10]; }).flat(), 3)), new THREE.PointsMaterial({ color: new THREE.Color(0xffb066).multiplyScalar(2.2), size: 1.1, transparent: true, opacity: .9 }));
    far.add(shore);

    /** The sky at this hour (0…24, more for the days after): colours, sun, moon and stars. */
    const paint = (hour) => {
        const h = ((hour % 24) + 24) % 24, i = HOURS.findLastIndex(([from]) => from <= h), [from, a, ...x] = HOURS[i], [to, b, ...y] = HOURS[i + 1], k = THREE.MathUtils.smoothstep(h, from, to), [height, sunlight, moonlight, stars] = x.map((v, j) => THREE.MathUtils.lerp(v, y[j], k));
        COLOURS.forEach((name, j) => uniforms[name].value.set(...a[j].map((v, c) => THREE.MathUtils.lerp(v, b[j][c], k))));
        uniforms.sun.value.set(.2183, height, -.9754).normalize(); uniforms.sunlight.value = sunlight; uniforms.moonlight.value = moonlight; uniforms.stars.value = stars;
        const night = ((h + 5) % 24) / 11; uniforms.moon.value.set(.75 - 1.1 * night, .1 + .42 * Math.sin(Math.PI * Math.min(1, night * .9 + .08)), -1).normalize(); // 19:00 … 06:00, across the sea
    };
    paint(18);
    group.add(far);
    kit.bake(far, { ambient: { up: 0x3a2c58, down: 0x1a1226, side: 0x4a2c48 }, lights: [{ at: [60, 22, -260], power: 26000, color: 0xff7a4a, range: 700 }, ...spots.filter((_, i) => i % 2).map((m) => ({ at: [m.elements[12], 1.3, m.elements[14]], power: 1.6, range: 6 }))], env: .12 });
    return {
        group, sky: paint,
        anchors: { boat: new THREE.Vector3(-11, 1, -46) },
        cameras: { sea: { pos: new THREE.Vector3(0, 1.7, 0), look: new THREE.Vector3(4, 1.7, -30), fov: 50 } },
        update(t) { uniforms.time.value = t; fleet.position.y = Math.sin(t * .7) * .07; uniforms.turn.value.setFromMatrix4(group.matrixWorld).invert(); },
        dispose() { group.removeFromParent(); group.traverse((o) => { o.geometry?.dispose(); if (o.material?.isShaderMaterial) o.material.dispose(); o.dispose?.(); }); },
    };
}

/**
 * The switch between night and day over a scene. ``set(sky)`` lets the hours run on to that sky, through the night and the dawn or through
 * the sunset; ``update(bay, open)`` moves the clock (in real time, also when the computer draws slowly), ``open`` tells how much daylight reaches the camera (1 outside). ``level``: 0 at dusk, 1 at noon.
 */
export function createDaylight(kit, scene, sky, { onSettled = () => {} } = {}) {
    const HOUR = { night: 18, day: 11.5 }, { smoothstep, clamp, lerp } = THREE.MathUtils, air = new THREE.HemisphereLight(0xd6eaff, 0xe6d3b0, 0), sun = new THREE.DirectionalLight(0xfff0d6, 0);
    const turns = [[kit.mat.lawn, 0x5a8f3f], [kit.mat.water, 0x1f7d93]].map(([mat, noon]) => ({ mat, night: mat.color.clone(), noon: new THREE.Color(noon) }));
    sun.position.set(-14, 26, 24); for (const light of [air, sun]) light.layers.enableAll(); scene.add(air, sun);
    let from = HOUR[sky] ?? HOUR.night, to = from, k = 1, start = 0;
    const light = {
        level: 0, get hour() { return lerp(from, to, k * k * (3 - 2 * k)); },
        set(next) { from = light.hour % 24; to = HOUR[next] < from ? HOUR[next] + 24 : HOUR[next]; k = 0; start = performance.now(); },
        update(bay, open) {
            const moving = k < 1; if (moving) k = clamp((performance.now() - start) / (to - from > 12 ? 4200 : 2600), 0, 1); const h = light.hour % 24; light.level = smoothstep(h, 7, 10.5) * (1 - smoothstep(h, 15.5, 17.6)); bay.sky(h);
            kit.lampLight.value = 1 - light.level * lerp(.25, .75, open); for (const { mat, night, noon } of turns) mat.color.lerpColors(night, noon, light.level);
            air.intensity = light.level * lerp(.1, .55, open); sun.intensity = light.level * 2.6 * open; if (moving && k === 1) onSettled();
        },
    };
    return light;
}

/** Coconut palm, about 7 m high. */
export function palm(kit, seed, pairs = 10, bark = kit.material('bark', { color: 0x4a3527, roughness: .95 }), leaf = kit.mat.leaf) {
    const r = random(seed), b = kit.batch(), bend = .6 + r() * 1.3, h = 6 + r() * 1.6, top = (v) => [bend * v * v, h * v, 0];
    b.add(bark, kit.sheet(kit.seg(7), 9, (u, v) => { const [x, y] = top(v), w = (.17 - .07 * v) * (1 + .12 * (Math.round(v * 9) % 2)) + .1 * (1 - v) ** 8; return [x + Math.cos(-u * 6.2832) * w, y, Math.sin(-u * 6.2832) * w]; }, [1, 8], true));
    const [x, y] = top(1), n = 15;
    for (let i = 0; i < n; i++) b.add(leaf, frond({ length: 2.5 + r() * .8, droop: .5 + (i % 3) * .42 + r() * .25, rise: 1.1 - (i % 3) * .5, pairs: kit.small ? 8 : pairs, leaf: .62, width: .36 / pairs, color: palette.palm }).rotateY(i / n * 6.2832 + r() * .3).translate(x, y, 0));
    for (let i = 0; i < 4; i++) b.add(bark, kit.sphere(x + Math.cos(i * 1.6) * .2, y - .18, Math.sin(i * 1.6) * .2, .11, 6));
    return b;
}
