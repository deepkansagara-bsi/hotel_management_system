// Surfaces of the hotel, painted by the graphics card when a set first needs them: no picture files to download.
// Each recipe gives colour, height (becomes a normal map), roughness, metal and cut-out (alpha) for one tile, u = 0…1.
import * as THREE from '../three/three.module.min.js';

const COMMON = /* glsl */`
precision highp float;
varying vec2 vUv; uniform vec3 A, B, C, D; uniform float K; uniform int pass;
#define PI 3.14159265
float h12(vec2 p){ vec3 q = fract(vec3(p.xyx) * .1031); q += dot(q, q.yzx + 33.33); return fract((q.x + q.y) * q.z); }
float vn(vec2 p, vec2 per){ vec2 i = floor(p), f = fract(p); f = f*f*(3.-2.*f); vec2 a = mod(i, per), b = mod(i + 1., per);
  return mix(mix(h12(a), h12(vec2(b.x, a.y)), f.x), mix(h12(vec2(a.x, b.y)), h12(b), f.x), f.y); }
float fbm(vec2 p, vec2 per){ float s = 0., a = .5; for (int i = 0; i < 5; i++) { s += a * vn(p, per); p = p * 2. + 0.; per *= 2.; a *= .5; } return s / .97; }
mat2 rot(float a){ float c = cos(a), s = sin(a); return mat2(c, -s, s, c); }
float line(float d, float w){ return 1. - smoothstep(w * .6, w * 1.4, abs(d)); }
float fill(float d, float e){ return 1. - smoothstep(-e, e, d); }
float star(vec2 p, float n, float r1, float r2){ float an = PI / n, b = mod(atan(p.x, p.y), 2. * an) - an; p = length(p) * vec2(cos(b), abs(sin(b)));
  vec2 e0 = vec2(r2, 0.), e1 = r1 * vec2(cos(an), sin(an)), d = e1 - e0; return ((p.x - e0.x) * d.y - (p.y - e0.y) * d.x) / length(d); }
// Stone: clouds plus two sets of veins that bend with the clouds
vec4 stone(vec2 u, float n, vec3 a, vec3 b, vec3 c){
  vec2 p = u * n, per = vec2(n), w = vec2(fbm(p, per), fbm(p + 7.3, per)); float cloud = fbm(p + 1.9 * w, per), k = fbm(p * 2. + 3.1 * w, per * 2.);
  float v = pow(1. - clamp(abs(cloud - .5) * 13., 0., 1.), 2.) * smoothstep(.35, .7, k), fine = pow(1. - clamp(abs(k - .52) * 16., 0., 1.), 3.) * .45;
  return vec4(mix(mix(a, b, smoothstep(.3, .75, k)), c, clamp(v + fine, 0., 1.) * .85), v); }
float grain(vec2 u, vec2 per){ float bend = fbm(vec2(u.x * per.x * .5, u.y * per.y), vec2(per.x * .5, per.y));
  return .55 * (.5 + .5 * sin(u.x * per.x * 6.2832 + bend * 13.)) * bend * 1.5 + .45 * fbm(vec2(u.x * per.x * 16., u.y * per.y * 2.), per * vec2(16., 2.)); }
float ogee(vec2 u){ return cos(u.x * 2. * PI) + cos(u.y * 2. * PI); }
// Woven flower in an ogee frame: the pattern of old Goan silks
float damask(vec2 u){ vec2 p = abs(fract(u) - .5), q = abs(fract(u + .5) - .5); float m = 0.;
  for (int i = 0; i < 2; i++) { vec2 s = i == 0 ? (fract(u) - .5) : (fract(u + .5) - .5); float a = atan(s.x, s.y), l = length(s * vec2(1.25, 1.));
    m = max(m, fill(l - .155 - .055 * cos(a * 8.) * smoothstep(.02, .16, l), .008) * smoothstep(.0, .012, abs(l - .095) - .008)); m = max(m, fill(star(s - vec2(0., .0), 8., .02, .06), .006));
    m = max(m, line(l - .245 - .012 * cos(a * 24.), .007)); }
  m = max(m, line(ogee(u), .16) * (.55 + .45 * step(.0, cos((u.x - u.y) * 24. * PI)))); return m; }
`;
// c colour, h height, r roughness, m metal, a alpha
const RECIPE = {
    marble: `vec4 s = stone(u, 4., A, B, C); c = s.rgb; r = .13 + .14 * s.a;`,
    onyx: `vec2 p = u * 3., per = vec2(3.); vec2 w = vec2(fbm(p, per), fbm(p + 4.7, per)); float t = fbm(p + 2.2 * w, per), b = .5 + .5 * sin(t * 34. + u.y * 12.566);
        c = mix(mix(A, B, smoothstep(.25, .7, t)), C, pow(b, 5.) * .6 + smoothstep(.55, .75, t) * .45); c = mix(c, vec3(1., .86, .62), pow(1. - b, 9.) * .35); r = .1;`,
    wood: `float g = grain(u, vec2(5., 2.)); c = mix(A, B, smoothstep(.15, .85, g)); c *= .9 + .2 * h12(floor(u * vec2(512., 24.))); h = g * .25; r = .3 + .18 * g;`,
    // Hungarian point floor
    parquet: `float n = 4., col = floor(u.x * n), x = fract(u.x * n), y = u.y * 16. + (mod(col, 2.) < 1. ? x : 1. - x) * 3., id = mod(floor(y), 16.), s = h12(vec2(col, id) + 3.);
        vec2 q = rot(mod(col, 2.) < 1. ? -.65 : .65) * u; float g = fbm(vec2(dot(q, vec2(1., 0.)) * 14. + s * 40., q.y * 260. + s * 90.), vec2(512.));
        float j = min(min(fract(y), 1. - fract(y)) * .9, min(x, 1. - x) * 3.); c = mix(A, B, g * .7 + s * .5) * (.72 + .5 * s) * mix(.35, 1., smoothstep(.02, .09, j)); h = smoothstep(.0, .08, j); r = .2 + .16 * g;`,
    // Ivory slabs, navy corner stones and brass strips
    hall: `vec2 p = u * 2., id = floor(p), f = fract(p) - .5; vec2 off = vec2(h12(id + 2.), h12(id + 9.)); vec4 s = stone(fract(u * .5 + off), 5., A, B, C);
        vec2 k = .5 - abs(f); float corner = k.x + k.y - .17, e = .0035; c = s.rgb * (.96 + .08 * off.x); r = .1 + .1 * s.a;
        vec4 n = stone(u, 6., D, D * 1.7, D * 3.); c = mix(c, n.rgb, fill(corner, e)); m = max(line(corner, .011), line(min(k.x, k.y), .007) * step(.0, corner));
        c = mix(c, vec3(.82, .58, .27), m); r = mix(r, .26, m); h = .5 + .5 * smoothstep(.0, .006, min(k.x, k.y));`,
    // Lantern star laid into the lobby floor
    medallion: `vec2 p = (u - .5) * 2.; float l = length(p), e = .0022, a = atan(p.x, p.y); vec4 s = stone(u, 5., A, B, C), n = stone(u, 7., D, D * 1.7, D * 3.2), y = stone(u + .3, 5., vec3(.74, .5, .27), vec3(.84, .64, .4), vec3(.5, .3, .16));
        float side = step(0., sin(a * 8.)), g = 0.; c = y.rgb; c = mix(c, n.rgb, fill(.86 - l, e)); float bead = length(vec2(mod(a, PI / 16.) - PI / 32., (l - .915) / .915)); c = mix(c, s.rgb, fill(bead - .034, e)); g = max(g, line(bead - .034, .004));
        float s16 = star(p, 16., .46, .84), s8 = star(p, 8., .3, .74), sb = star(rot(PI / 8.) * p, 8., .2, .4); c = mix(c, s.rgb, fill(l - .84, e)); c = mix(c, mix(y.rgb, n.rgb, side), fill(s16, e)); g = max(g, line(s16, .0045));
        c = mix(c, mix(y.rgb * .8, n.rgb * 1.6 + .01, side), fill(s8, e)); g = max(g, line(s8, .005)); c = mix(c, mix(y.rgb, s.rgb, step(0., sin(a * 8. + PI))), fill(sb, e)); g = max(g, line(sb, .0045));
        g = max(g, max(line(l - .86, .006), line(l - .972, .007))); g = max(g, fill(l - .075, e)); c = mix(c, s.rgb, step(.98, l)); c = mix(c, vec3(.84, .6, .28), g); m = g; r = mix(.11, .24, g); h = .5; a_ = fill(l - .985, .004);`,
    // Hand-painted tile, 2 x 2 per repeat. K: share of yellow
    azulejo: `vec2 p = u * 2., id = floor(p), f = fract(p), q = abs(fract(u) - .5) * 2.; vec2 w = f + .012 * (vec2(vn(u * 40., vec2(40.)), vn(u * 40. + 9., vec2(40.))) - .5); q = abs(fract(floor(p) * .5 + w * .5) - .5) * 2.;
        float l = length(q), l2 = length(q - 1.), an = atan(q.y, q.x), an2 = atan(1. - q.y, 1. - q.x), b = 0., y = 0.;
        b = max(b, line(l - .86, .035)); b = max(b, line(l - .77, .012)); b = max(b, fill(l - .5 - .17 * cos(an * 8.), .015) * .55); b = max(b, line(l - .5 - .17 * cos(an * 8.), .02)); y = max(y, fill(l - .22, .02)); b = max(b, line(l - .22, .022));
        b = max(b, fill(l2 - .42 - .15 * cos(an2 * 8. + PI), .015) * .8); y = max(y, fill(l2 - .2, .02)); b = max(b, line(l2 - .2, .02)); b = max(b, line(l2 - .64, .016)); b = max(b, fill(length(q - vec2(.0, 1.)) - .0, .02));
        b = max(b, fill(star(q - vec2(.74, .74), 4., .03, .1), .01)); float wash = .68 + .5 * fbm(u * 14., vec2(14.)), j = min(min(f.x, 1. - f.x), min(f.y, 1. - f.y));
        c = mix(A * (.95 + .07 * h12(id + 4.)), B, clamp(b * wash, 0., 1.)); c = mix(c, C, y * K * wash); c = mix(c * .5, c, smoothstep(.004, .014, j)); h = smoothstep(.0, .03, j) + .12 * fbm(u * 8., vec2(8.)); r = mix(.5, .09, smoothstep(.004, .014, j));`,
    // Pierced screen
    jali: `vec2 p = (fract(u) - .5) * 2.; float d = 9.; for (int i = 0; i < 5; i++) { vec2 o = i == 4 ? vec2(0.) : vec2(i < 2 ? -1. : 1., (i == 0 || i == 2) ? -1. : 1.); d = min(d, abs(length(p - o) - 1.)); d = min(d, abs(length(p - o) - .42)); d = min(d, abs(star(p - o, 8., .2, .3)) + .035); }
        d = min(d, min(1. - abs(p.x), 1. - abs(p.y)) + .02); float w = .085; a_ = 1. - smoothstep(w - .012, w + .012, d); h = sqrt(clamp(1. - d * d / (w * w), 0., 1.)); c = mix(A, B, fbm(u * vec2(24., 6.), vec2(24., 6.))) * (.45 + .6 * h); r = .42;`,
    // Window of oyster-shell panes in thin wooden bars
    shell: `vec2 p = u * vec2(4., 3.), id = floor(p), f = fract(p) - .5; float s = h12(id + 5.), bar = max(abs(f.x) - .445, (abs(f.y) - .455) * 1.1); vec2 o = vec2(s - .5, h12(id) - .5) * 1.4;
        float ring = fbm(vec2(length(f - o) * 12., atan(f.x - o.x, f.y - o.y) * 1.5) + s * 20., vec2(64.)), t = ring * 5. + s * 6.; vec3 pearl = mix(A, B, ring) + .07 * cos(t + vec3(0., 2.1, 4.2));
        float light = .62 + .5 * s * s; c = mix(pearl * light * (.75 + .5 * ring), C, smoothstep(-.012, .012, bar)); h = smoothstep(-.03, .03, bar) + ring * .12; r = mix(.2, .5, step(0., bar));`,
    silk: `float k = damask(u); c = mix(A, B, k); m = 0.; r = mix(.62, .34, k); h = k * .35 + .25 * vn(u * vec2(240., 480.), vec2(240., 480.));`,
    // Carved or cast ornament
    relief: `vec2 s = fract(u) - .5, q = abs(s) - .5; float l = length(s), a = atan(s.x, s.y), k = abs(cos(a * 4.)), l2 = length(q), k2 = abs(cos(atan(q.x, q.y) * 4.));
        h = fill(l - .15 - .17 * pow(k, .7), .02) * (.35 + .65 * pow(k, .6)) * (1. - .5 * line(1. - k, .004)); h = max(h, fill(l - .13 - .05 * k2, .015) * .85); h = max(h, sqrt(max(0., 1. - l * l / .0036))); h = max(h, .55 * line(l - .4, .016));
        h = max(h, fill(l2 - .06 - .16 * pow(k2, .7), .02) * (.4 + .6 * k2)); h = max(h, .5 * line(.5 - max(abs(s.x), abs(s.y)), .016)); c = mix(A, B, .25 + .75 * h); r = .42 - .16 * h; m = K;`,
    velvet: `float n = fbm(u * 5., vec2(5.)), f = h12(floor(u * 512.)); c = A * (.78 + .36 * n + .1 * f); r = .85; h = .2 * f + .6 * n;`,
    linen: `vec2 p = u * 72.; float o = mod(floor(p.x) + floor(p.y), 2.), t = o < 1. ? abs(sin(p.x * PI)) : abs(sin(p.y * PI)); h = t * (.7 + .5 * vn(p * vec2(.5, 2.), vec2(36., 144.))); c = A * (.82 + .2 * t); r = .95;`,
    cane: `vec2 p = u * 8.; vec2 f = abs(fract(p) - .5), g = abs(fract(p + .5) - .5); float d = min(min(abs(f.x - .12), abs(f.y - .12)), .0 + min(abs(fract(p.x + p.y) - .5), abs(fract(p.x - p.y) - .5)) * .72); a_ = 1. - smoothstep(.05, .085, d); h = 1. - d * 10.; c = A * (.6 + .5 * h) ; r = .55;`,
    // One whole rug: borders, corner fans, lantern medallion
    rug: `vec2 p = (u - .5) * 2., q = abs(p); float edge = max(q.x, q.y), e = .006; vec2 t = u * vec2(22., 22.); c = mix(A, A * .7, damask(u * 6.) * .55); float l = length(p), an = atan(p.x, p.y);
        float f = fill(l - .5 - .045 * cos(an * 12.), e); c = mix(c, C, f); c = mix(c, D, line(l - .5 - .045 * cos(an * 12.), .009)); c = mix(c, B, fill(star(p, 12., .2, .42), e)); c = mix(c, D, line(star(p, 12., .2, .42), .007)); c = mix(c, A, fill(l - .16 - .03 * cos(an * 8.), e)); c = mix(c, D, fill(star(p, 8., .05, .11), e));
        vec2 k = q - .78; float fan = length(k); c = mix(c, C, fill(fan - .3 - .02 * cos(atan(k.x, k.y) * 20.), e)); c = mix(c, D, line(fan - .3 - .02 * cos(atan(k.x, k.y) * 20.), .007)); c = mix(c, B, fill(fan - .16, e));
        if (edge > .78) { c = B; vec2 s = fract(t) - .5; float fl = fill(length(s) - .25 - .1 * cos(atan(s.x, s.y) * 6.), .03); c = mix(c, D, fl * step(edge, .955) * step(.8, edge)); c = mix(c, C, fill(length(s) - .1, .03) * step(edge, .95)); }
        c = mix(c, D, line(edge - .785, .008) + line(edge - .955, .006)); c *= .78 + .34 * vn(u * vec2(300., 500.), vec2(600.)); r = .95; h = .5 * vn(u * vec2(300., 500.), vec2(600.));`,
    plaster: `float n = fbm(u * 6., vec2(6.)), f = fbm(u * 40., vec2(40.)); c = A * (.93 + .1 * n); h = f * .5; r = .86 + .1 * f;`,
    roof: `vec2 p = u * vec2(8., 4.); float row = floor(p.y), x = fract(p.x) - .5, y = fract(p.y), s = h12(vec2(mod(floor(p.x), 8.), row)); h = sqrt(max(0., 1. - x * x * 4.)) * .8 + (1. - y) * .45; c = mix(A, B, s) * (.35 + .65 * h); r = .8;`,
};

const VERTEX = 'varying vec2 vUv; void main(){ vUv = uv; gl_Position = vec4(position.xy, 0., 1.); }';
const FRAGMENT = (body) => `${COMMON}
void main(){ vec2 u = vUv; vec3 c = vec3(1.); float h = 0., r = .5, m = 0., a_ = 1.; { ${body} }
  gl_FragColor = pass == 0 ? vec4(max(c, 0.), a_) : pass == 1 ? vec4(h) : vec4(1., clamp(r, .04, 1.), m, 1.); }`;
const NORMAL = `varying vec2 vUv; uniform sampler2D relief; uniform float size, bump; void main(){ float e = 1. / size, h = texture2D(relief, vUv).r;
  gl_FragColor = vec4(normalize(vec3(h - texture2D(relief, vUv + vec2(e, 0.)).r, h - texture2D(relief, vUv + vec2(0., e)).r, 1. / (bump * size * .012))) * .5 + .5, 1.); }`;

/** Paints recipes on demand: ``paint(name, {A, B, C, D, K, size, bump, orm, repeat})`` returns the maps of a material. */
export function createPainter(renderer, scale = 1) {
    const scene = new THREE.Scene(), camera = new THREE.Camera(), quad = new THREE.Mesh(new THREE.PlaneGeometry(2, 2)), programs = {}, targets = [];
    const shader = (fragmentShader) => new THREE.ShaderMaterial({ vertexShader: VERTEX, fragmentShader, depthTest: false, depthWrite: false, toneMapped: false,
        uniforms: Object.fromEntries(['A', 'B', 'C', 'D'].map((k) => [k, { value: new THREE.Color() }]).concat(['K', 'size', 'bump', 'pass', 'relief'].map((k) => [k, { value: k === 'relief' ? null : 0 }]))) });
    const program = (name) => programs[name] ??= shader(name === 'normal' ? NORMAL : FRAGMENT(RECIPE[name]));
    scene.add(quad); quad.frustumCulled = false;
    return {
        /** Lets the graphics driver compile every recipe in the background. */
        async prepare() {
            const all = new THREE.Scene(), target = new THREE.WebGLRenderTarget(4, 4), before = renderer.getRenderTarget(); for (const name of ['normal', ...Object.keys(RECIPE)]) all.add(new THREE.Mesh(quad.geometry, program(name)));
            renderer.setRenderTarget(target); const ready = renderer.compileAsync(all, camera); renderer.setRenderTarget(before); await ready; target.dispose();
        },
        paint(name, { A = 0xffffff, B = 0xffffff, C = 0xffffff, D = 0x000000, K = 0, size = 512, bump = 0, orm = false, repeat = 1, clamp = false } = {}) {
            const px = Math.max(128, size * scale), before = renderer.getRenderTarget(), wrap = clamp ? THREE.ClampToEdgeWrapping : THREE.RepeatWrapping;
            const draw = (target, material, values) => { Object.entries(values).forEach(([k, v]) => { const u = material.uniforms[k]; u.value?.isColor ? u.value.set(v) : u.value = v; }); quad.material = material; renderer.setRenderTarget(target); renderer.render(scene, camera); return target; };
            const keep = (srgb) => { const t = new THREE.WebGLRenderTarget(px, px, { depthBuffer: false, generateMipmaps: true, minFilter: THREE.LinearMipmapLinearFilter, anisotropy: 8, colorSpace: srgb ? THREE.SRGBColorSpace : THREE.NoColorSpace, wrapS: wrap, wrapT: wrap }); t.texture.repeat.set(...(repeat.length ? repeat : [repeat, repeat])); targets.push(t); return t; };
            const values = { A, B, C, D, K, size: px }, maps = { map: draw(keep(true), program(name), { ...values, pass: 0 }).texture };
            if (bump) {
                const relief = draw(new THREE.WebGLRenderTarget(px, px, { depthBuffer: false, type: THREE.HalfFloatType, format: THREE.RedFormat, wrapS: wrap, wrapT: wrap }), program(name), { ...values, pass: 1 });
                maps.normalMap = draw(keep(), program('normal'), { relief: relief.texture, size: px, bump }).texture; relief.dispose();
            }
            if (orm) maps.roughnessMap = maps.metalnessMap = draw(keep(), program(name), { ...values, pass: 2 }).texture;
            renderer.setRenderTarget(before);
            return maps;
        },
        dispose() { targets.forEach((t) => t.dispose()); Object.values(programs).forEach((p) => p.dispose()); quad.geometry.dispose(); },
    };
}
