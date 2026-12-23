// The confirmation page: the guest lights the lantern of their booking under the sky of their arrival night. Its glass throws its own pattern
// over the bay, then the cord lets go and it rises while the night falls.
// Raw WebGL (one shader, no library); without it the same scene plays over a still sky. Page: hotel_website.confirmed.
const version = import.meta.url.match(/\/3d\/(\d+)\//)[1];
const { skyColours, sunHeight } = await import(`/hotel_base/static/src/stay/sky_ribbon.js?v=${version}`);

const HOLD = 1400, BURN = 2300, RISE = 7500; // ms to light the lantern, to look at it, and for its way up
const clamp = (v, low = 0, high = 1) => Math.min(Math.max(v, low), high), mix = (a, b, t) => a + (b - a) * t;
const smooth = (t) => { t = clamp(t); return t * t * (3 - 2 * t); }, gentle = (t) => { t = clamp(t); return t ** 3 * (t * (6 * t - 15) + 10); };
const rgb = (colour) => (colour[0] === "#" ? [1, 3, 5].map((i) => parseInt(colour.slice(i, i + 2), 16)) : colour.match(/\d+/g).map(Number)).map((v) => v / 255);

const SHADER = `precision highp float;
uniform vec2 size, lamp, moonAt; uniform vec3 top, middle, low, glass; uniform float time, light, flash, dark, lampSize, moonLit, moonSide, line, thrown, reach, turn; uniform sampler2D glasswork;
float hash(vec2 p) { p = fract(p * vec2(123.34, 456.21)); p += dot(p, p + 45.32); return fract(p.x * p.y); }
float noise(vec2 p) { vec2 i = floor(p), f = fract(p); f *= f * (3. - 2. * f); return mix(mix(hash(i), hash(i + vec2(1, 0)), f.x), mix(hash(i + vec2(0, 1)), hash(i + vec2(1, 1)), f.x), f.y); }
float cloud(vec2 p) { float v = 0., a = .5; for (int i = 0; i < 4; i++) { v += a * noise(p); p = p * 2.03 + 17.; a *= .5; } return v; }
vec3 air(vec2 p) {
    float h = clamp((p.y - line) / (1. - line), 0., 1.);
    vec3 c = mix(low, middle, smoothstep(0., .42, h)); c = mix(c, top, smoothstep(.3, 1., h));
    float veil = smoothstep(.48, .82, cloud(vec2(p.x * 1.5 + time * .006, p.y * 4.6 - time * .002))) * (1. - h * .55);
    return mix(c, mix(low, middle, .35) * 1.08, veil * .34);
}
float shore(float x) { float side = abs(x - .5) * 2.; return line + pow(clamp(side - .3, 0., 1.), 1.5) * (.11 + .05 * noise(vec2(x * 7., 2.))) + .006 * noise(vec2(x * 60., 5.)) * step(.32, side) - .002; }
// The lantern's glass as light in the air: its rosette, drawn out from the flame and softer the farther it falls
vec3 pattern(vec2 d) {
    d = mat2(cos(turn), sin(turn), -sin(turn), cos(turn)) * d / reach; float r = length(d), s = 1.; vec3 c = vec3(0);
    for (int i = 0; i < 6; i++) { c += texture2D(glasswork, d * s * .5 + .5, .6 + r * 2.2).rgb * (1. - float(i) * .13); s *= .91; }
    c = max(mix(vec3(dot(c, vec3(.3, .5, .2))), c, 1.9), 0.); // full colour: air washes it out
    return c * thrown * smoothstep(1., .3, r) * (.35 + .65 * smoothstep(0., .22, r));
}
void main() {
    vec2 p = gl_FragCoord.xy / size.y; float wide = size.x / size.y, x = gl_FragCoord.x / size.x; vec3 c, l;
    vec2 toLamp = p - lamp; float far = length(toLamp) / lampSize;
    if (p.y > line) {
        c = air(p); l = pattern(toLamp) * .3; float up = (p.y - line) / (1. - line);
        vec2 cell = floor(p * 95.), at = fract(p * 95.) - .5; float star = hash(cell);
        c += dark * smoothstep(.05, .5, up) * step(.965, star) * smoothstep(.32 * fract(star * 91.) + .06, 0., length(at - .5 * vec2(hash(cell + 3.) - .5, hash(cell + 7.) - .5))) * (.55 + .45 * sin(time * (1. + 2. * fract(star * 57.)) + star * 90.));
        vec2 q = (p - moonAt) / .034; float r = length(q);
        if (moonLit > .01) {
            float edge = sqrt(max(1. - q.y * q.y, 0.)) * (1. - 2. * moonLit), lit = smoothstep(-.06, .06, q.x * moonSide - edge) * smoothstep(1.02, .96, r);
            c = mix(c, vec3(.16, .17, .3), smoothstep(1.02, .96, r) * .55 * dark);
            c = mix(c, vec3(1., .96, .85) * (.86 + .14 * noise(q * 3.)), lit * mix(.35, 1., dark));
            c += vec3(1., .93, .75) * exp(-r * .55) * moonLit * .3 * dark;
        }
        float land = shore(x);
        if (p.y < land) {
            c = mix(low * .16, vec3(.02, .025, .09), .55);
            vec2 g = vec2(p.x * 70., (p.y - line) * 85.); float house = hash(floor(g) + 11.);
            c += vec3(1., .68, .32) * step(.9, house) * smoothstep(.34, .05, length(fract(g) - .5)) * step(p.y, land - .012) * mix(.35, 1., dark); l *= .5;
        }
    } else {
        float depth = (line - p.y) / line, wave = (noise(vec2(p.x * 9. / (.12 + depth) + time * .35, depth * 46. - time * .9)) - .5) + .5 * (noise(vec2(p.x * 26. / (.12 + depth) - time * .5, depth * 120. - time * 1.4)) - .5);
        vec2 mirror = vec2(p.x + wave * .05 * (.3 + depth), line + (line - p.y) * 1.35 + wave * .07);
        c = air(mirror) * mix(.74, .4, depth); c += wave * .06 * low;
        float shade = 1. - smoothstep(0., .05 + .1 * pow(abs(x - .5) * 2., 2.), line - p.y); c *= 1. - shade * .5 * smoothstep(.36, .75, abs(x - .5) * 2.);
        float spread = .012 + depth * .075, glint = smoothstep(-.12, .42, wave);
        l = glass * light * exp(-pow((p.x - lamp.x + wave * .05) / (spread * 1.5), 2.)) * (glint * 1.15 + .12) * exp(-depth * .8);
        l += pattern(vec2(mirror.x + wave * .12, line + (line - p.y) * 1.9 + wave * .2) - lamp) * (.1 + glint * .3);
        c += vec3(1., .94, .78) * dark * moonLit * exp(-pow((p.x - moonAt.x + wave * .04) / spread, 2.)) * glint * .62;
    }
    l += glass * light * (exp(-far * 1.15) * .95 + .12 / (1. + far * far * .4));
    l += mix(glass, vec3(1., .9, .7), .6) * flash * (exp(-far * .45) * 1.5 + .12);
    c += (1. - c) * (1. - exp(-l)); // light fills up, it never burns out to white
    c *= 1. - .3 * pow(length(vec2(x, gl_FragCoord.y / size.y) - .5) * 1.25, 3.);
    c += (hash(gl_FragCoord.xy + fract(time)) - .5) / 160.;
    gl_FragColor = vec4(c, 1);
}`;

/** The panes of the lantern alone, on black: what its light looks like when it falls through them. */
async function glasswork(svg) {
    const size = 512, sheet = Object.assign(document.createElement("canvas"), { width: size, height: size }), ctx = sheet.getContext("2d");
    const image = new Image(size, size), panes = svg.querySelector("g g").cloneNode(true);
    panes.setAttribute("stroke", "#000");
    image.src = `data:image/svg+xml,${encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="-2 66 244 244" width="${size}" height="${size}">${new XMLSerializer().serializeToString(panes)}</svg>`)}`;
    await image.decode();
    ctx.fillRect(0, 0, size, size);
    ctx.drawImage(image, 0, 0);
    return sheet;
}

/** Function that paints one picture of the scene, or null without WebGL. `glass`: the canvas of glasswork(). */
function painter(canvas, glass) {
    const gl = canvas.getContext("webgl", { antialias: false, alpha: false, powerPreference: "high-performance" });
    if (!gl) {
        return null;
    }
    const program = gl.createProgram();
    for (const [type, source] of [[gl.VERTEX_SHADER, "attribute vec2 at; void main() { gl_Position = vec4(at, 0, 1); }"], [gl.FRAGMENT_SHADER, SHADER]]) {
        const shader = gl.createShader(type);
        gl.shaderSource(shader, source);
        gl.compileShader(shader);
        gl.attachShader(program, shader);
    }
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
        console.warn(gl.getProgramInfoLog(program));
        return null;
    }
    gl.useProgram(program);
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0);
    gl.vertexAttribPointer(gl.getAttribLocation(program, "at"), 2, gl.FLOAT, false, 0, 0);
    gl.bindTexture(gl.TEXTURE_2D, gl.createTexture());
    gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, true);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGB, gl.RGB, gl.UNSIGNED_BYTE, glass);
    gl.generateMipmap(gl.TEXTURE_2D);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    const places = {};
    return (values) => {
        gl.viewport(0, 0, canvas.width, canvas.height);
        for (const [name, value] of Object.entries({ size: [canvas.width, canvas.height], ...values })) {
            const list = [value].flat();
            gl[`uniform${list.length}fv`]((places[name] ??= gl.getUniformLocation(program, name)), list);
        }
        gl.drawArrays(gl.TRIANGLES, 0, 3);
    };
}

/** Palms at the edges, near the eye: dark against the sky, or in the `colour` of the light that falls on them. */
function palms(ctx, width, height, colour = "#04061a") {
    const unit = Math.min(height, width * 1.3);
    const places = width > height ? [[-0.02, 1.02, 0.78, 0.16], [0.07, 1.04, 0.5, 0.1], [1.03, 1.02, 0.7, -0.13]] : [[-0.24, 1.02, 0.98, 0.16], [1.26, 1.02, 0.72, -0.14]];
    for (const [left, base, tall, lean] of places) {
        const foot = [left * width, base * height], head = [foot[0] + lean * unit, foot[1] - tall * unit];
        const bend = [foot[0] + lean * 0.1 * unit, foot[1] - tall * 0.6 * unit];
        ctx.strokeStyle = ctx.fillStyle = colour;
        ctx.lineCap = "round";
        ctx.lineWidth = unit * 0.017;
        ctx.beginPath(); ctx.moveTo(...foot); ctx.quadraticCurveTo(...bend, ...head); ctx.stroke();
        for (let i = 0; i < 10; i++) {
            const angle = Math.PI * (1.08 - (i / 9) * 1.16), long = unit * (0.2 + 0.03 * ((i * 7) % 4));
            const arch = [head[0] + Math.cos(angle) * long * 0.55, head[1] - Math.sin(angle) * long * 0.62 - long * 0.12];
            const tip = [head[0] + Math.cos(angle) * long, head[1] - Math.sin(angle) * long * 0.45 + long * 0.34];
            ctx.lineWidth = unit * 0.0028;
            ctx.beginPath();
            for (let s = 2; s <= 34; s++) { // leaflets grow from both sides of the rib and hang
                const t = s / 34, u = 1 - t;
                const x = u * u * head[0] + 2 * u * t * arch[0] + t * t * tip[0], y = u * u * head[1] + 2 * u * t * arch[1] + t * t * tip[1];
                const along = [u * (arch[0] - head[0]) + t * (tip[0] - arch[0]), u * (arch[1] - head[1]) + t * (tip[1] - arch[1])];
                const size = (long * 0.3 * Math.sin(Math.PI * (0.12 + t * 0.8)) ** 0.7) / Math.hypot(...along);
                for (const way of [-1, 1]) {
                    const [dx, dy] = [(along[0] * 0.7 - along[1] * way * 0.62) * size, (along[1] * 0.7 + along[0] * way * 0.62) * size];
                    ctx.moveTo(x, y);
                    ctx.quadraticCurveTo(x + dx * 0.6, y + dy * 0.6, x + dx, y + dy + long * 0.09);
                }
            }
            ctx.stroke();
            ctx.lineWidth = unit * 0.0045;
            ctx.beginPath(); ctx.moveTo(...head); ctx.quadraticCurveTo(...arch, ...tip); ctx.stroke();
        }
    }
}

async function lighting(root) {
    const $ = (name) => root.querySelector(`[data-part=${name}]`), add = (parent, tag, part, before = null) => {
        const node = document.createElement(tag);
        node.dataset.part = part;
        return parent.insertBefore(node, before);
    };
    const story = JSON.parse(root.dataset.story), [evening] = story.days, still = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const [canvas, front, lamp] = [$("sky"), $("front"), $("lamp")], svg = lamp.querySelector("svg");
    const colour = svg.querySelector("[id^=h] stop").getAttribute("stop-color"), glass = rgb(colour), panes = await glasswork(svg);
    const out = lamp.insertBefore(svg.cloneNode(true), svg); // the same lantern before it burns; the lit one fades in over it
    out.classList.add("is-out");
    const [cord, flame] = [add(lamp, "i", "cord", out), add(lamp, "i", "flame")], rim = add(root, "canvas", "rim", front.nextSibling);
    root.style.setProperty("--glass", colour);
    const paint = painter(canvas, panes), memory = `hw-lit-${root.dataset.key}`;
    const dusk = Date.parse(`${evening.date}T${evening.sunset || "18:00"}Z`) + 22 * 60e3, night = Math.max(Date.parse(`${evening.date}T22:00Z`), dusk + 36e5);
    let held = 0, holding = false, auto = false, taps = 0, litAt = null, last = 0, seen = true, running = false, sound = null, share = 1, slow = 0, box;

    /** Everything the scene needs at `now`. `up`: 0 = hanging, 1 = at its place in the sky. The eye follows: the bay sinks as it rises. */
    function state(now, width, height) {
        const age = litAt === null ? -1 : now - litAt, isLit = age >= 0, up = still && isLit ? 1 : gentle((age - BURN) / RISE), wide = width > height * 1.1;
        const [top, middle, low] = skyColours(story, mix(dusk, night, up)).map(rgb), time = still ? 8e3 : now;
        const lit = isLit ? 1 : held * held * 0.6, flicker = 1 + 0.05 * Math.sin(time / 90) * Math.sin(time / 237);
        const tall = Math.min(height * (wide ? 0.5 : 0.34), 500), swing = Math.sin(time / 1700) * 0.014, scale = mix(1, wide ? 0.56 : 0.62, up);
        const x = wide ? mix(0.7, 0.66, up) : 0.5, y = wide ? mix(0.46, 0.35, up) : mix(0.3, 0.26, up), line = wide ? mix(0.29, 0.2, up) : mix(0.42, 0.37, up);
        const [px, py] = [x * width - swing * height * 0.6, (y + Math.sin(time / 1900) * 0.006 * up) * height];
        const spread = mix(mix(0.3, wide ? 1.75 : 1.15, isLit ? 1 - Math.exp(-age / 620) : 0) + held * 0.12 * !isLit, wide ? 0.62 : 0.5, gentle((age - BURN * 0.7) / 5200));
        return {
            age, up, lit, tall, scale, swing, x: px, y: py, sink: (wide ? 0.09 : 0.05) * up,
            uniforms: {
                top, middle, low, glass, line, time: time / 1000, dark: clamp(-sunHeight(story, mix(dusk, night, up)) * 2.4),
                lamp: [px / height, 1 - py / height], lampSize: (tall * scale * 0.36) / height, light: lit * flicker,
                flash: !isLit || still ? 0 : Math.exp(-age / 520) * smooth(age / 160), thrown: (isLit ? mix(1.15, 0.42, smooth((age - BURN * 0.7) / 5200)) : lit * 0.5) * flicker,
                reach: spread, turn: time / 26e3, moonAt: [((wide ? 0.88 : 0.84) * width) / height, wide ? mix(0.74, 0.8, up) : 0.74], moonLit: evening.moon, moonSide: evening.waxing ? 1 : -1,
            },
        };
    }
    function frame(now) {
        running = seen && !document.hidden;
        if (!running) {
            return;
        }
        const step = Math.min(now - last, 60);
        slow = mix(slow, now - last, 0.05);
        last = now;
        if (litAt === null) {
            held = clamp(held + (holding || auto ? step / HOLD : -step / 700));
            root.style.setProperty("--held", held);
            if (held === 1) {
                light(now);
            }
        }
        const s = state(now, box.width, box.height), burst = s.uniforms.flash;
        lamp.style.transform = `translate(-50%, -52%) translate(${s.x}px, ${s.y}px) scale(${s.scale * (1 + burst * 0.04)}) rotate(${still ? 0 : s.swing}rad)`;
        svg.style.opacity = s.age < 0 ? s.lit : mix(0.6, 1, smooth(s.age / 260));
        flame.style.transform = `translate(-50%, -50%) scale(${s.age < 0 ? held * 0.7 : 0.62 + burst * 0.9})`;
        flame.style.opacity = s.age < 0 ? held : 0.55 + burst * 0.45;
        cord.style.opacity = 1 - smooth((s.age - BURN * 0.8) / 900); // it lets go
        rim.style.opacity = s.lit * 0.1 + burst * 0.3 + (s.age < 0 ? 0 : 0.18 * (1 - s.up));
        front.style.transform = rim.style.transform = `translateY(${s.sink * 100}%)`;
        if (s.up > 0.3) {
            root.classList.add("is-risen");
        }
        if (paint) {
            paint(s.uniforms);
            if (slow > 26 && share > 0.4) { // a slow graphics card paints fewer pixels
                share *= 0.8;
                slow = 0;
                grain();
            }
        } else {
            const { thrown, reach, turn } = s.uniforms;
            panes.style.transform = `translate(-50%, -50%) translate(${s.x}px, ${s.y}px) scale(${(reach * box.height * 2) / panes.width}) rotate(${turn}rad)`;
            panes.style.opacity = thrown * 0.4;
        }
        sound?.update({ sea: 0.9, open: 1, day: 0 });
        if (!still || litAt === null) {
            requestAnimationFrame(frame);
        } else {
            running = false;
        }
    }
    const wake = () => {
        if (!running) {
            running = true;
            last = performance.now();
            requestAnimationFrame(frame);
        }
    };
    function grain() {
        const ratio = Math.min(devicePixelRatio, 1.5, Math.sqrt(1.6e6 / (box.width * box.height))) * share;
        [canvas.width, canvas.height] = [Math.round(box.width * ratio), Math.round(box.height * ratio)];
    }
    function fit() {
        box = root.getBoundingClientRect();
        grain();
        const s = state(0, box.width, box.height), sharp = Math.min(devicePixelRatio, 2);
        lamp.style.height = `${s.tall}px`;
        root.style.setProperty("--drop", `${$("light").parentElement.offsetHeight - $("light").offsetHeight - 12}px`);
        for (const sheet of [front, rim]) {
            [sheet.width, sheet.height] = [box.width * sharp, box.height * sharp];
            const ctx = sheet.getContext("2d");
            ctx.scale(sharp, sharp);
            palms(ctx, box.width, box.height, sheet === rim ? colour : undefined);
            if (sheet === rim) { // brightest near the lantern
                const near = ctx.createRadialGradient(s.x, s.y, 0, s.x, s.y, Math.max(box.width, box.height) * 0.75);
                near.addColorStop(0.1, "#000");
                near.addColorStop(1, "#0000");
                ctx.globalCompositeOperation = "destination-in";
                ctx.fillStyle = near;
                ctx.fillRect(0, 0, box.width, box.height);
            }
        }
        wake();
    }
    function light(now, before = false) {
        litAt = before ? now - BURN - RISE : now;
        root.classList.remove("is-waiting");
        root.classList.add(before ? "is-still" : "is-lit");
        try { localStorage.setItem(memory, "1"); } catch { /* private window: the guest may light it again */ }
        if (!before) {
            navigator.vibrate?.([14, 50, 40]);
            $("said").textContent = $("name").textContent;
            sound?.ding();
            sound?.play();
            if (root.contains(document.activeElement)) {
                $("name").focus({ preventScroll: true });
            }
        }
    }

    // ---------------------------------------------------------------- the guest's hand
    const button = $("light");
    const press = (on) => () => { holding = on; root.classList.toggle("is-held", on); wake(); };
    button.addEventListener("pointerdown", (ev) => { if (!ev.button) { button.setPointerCapture(ev.pointerId); press(true)(); } });
    for (const name of ["pointerup", "pointercancel", "lostpointercapture"]) {
        button.addEventListener(name, press(false));
    }
    button.addEventListener("contextmenu", (ev) => ev.preventDefault());
    // A key, a screen reader or a second short tap is enough
    button.addEventListener("click", (ev) => { auto = !ev.detail || ++taps > 1; wake(); });
    $("sound").addEventListener("click", async (ev) => {
        const on = ev.currentTarget.getAttribute("aria-pressed") !== "true";
        ev.currentTarget.setAttribute("aria-pressed", on);
        sound ??= (await import("./sound.js")).createSound();
        sound.toggle(on);
    });
    $("share").addEventListener("click", async () => {
        const file = new File([await picture()], "my-lantern.png", { type: "image/png" });
        if (matchMedia("(pointer: coarse)").matches && navigator.canShare?.({ files: [file] })) {
            await navigator.share({ files: [file], title: $("name").textContent }).catch(() => {}); // the guest closed the share sheet
            return;
        }
        const link = Object.assign(document.createElement("a"), { href: URL.createObjectURL(file), download: file.name });
        link.click();
        setTimeout(() => URL.revokeObjectURL(link.href), 1e4);
    });

    /** The scene as a picture of 1080 x 1350: the lantern, its name, the place and the night. Nothing about the guest or the booking. */
    async function picture() {
        const [width, height] = [1080, 1350], sheet = Object.assign(document.createElement("canvas"), { width, height }), ctx = sheet.getContext("2d");
        const s = state(performance.now(), width, height), sky = Object.assign(document.createElement("canvas"), { width, height });
        const draw = painter(sky, panes);
        if (draw) {
            draw({ ...s.uniforms, lamp: [0.4, 0.62], lampSize: 0.15, light: 1, flash: 0, thrown: 1, reach: 0.78, turn: 0, line: 0.3 });
            ctx.drawImage(sky, 0, 0);
        } else {
            const fill = ctx.createLinearGradient(0, 0, 0, height);
            skyColours(story, night).forEach((colour, i) => fill.addColorStop(i / 2, colour));
            ctx.fillStyle = fill;
            ctx.fillRect(0, 0, width, height);
            ctx.globalAlpha = 0.4;
            ctx.globalCompositeOperation = "screen";
            ctx.drawImage(panes, width / 2 - 900, 513 - 900, 1800, 1800);
            ctx.globalAlpha = 1;
            ctx.globalCompositeOperation = "source-over";
        }
        palms(ctx, width, height);
        const image = new Image(400, 600), source = svg.cloneNode(true);
        source.setAttribute("width", 400);
        source.setAttribute("height", 600);
        image.src = `data:image/svg+xml,${encodeURIComponent(new XMLSerializer().serializeToString(source))}`;
        await image.decode();
        ctx.drawImage(image, 340, 210, 400, 600);
        const shade = ctx.createLinearGradient(0, 930, 0, height);
        shade.addColorStop(0, "rgba(6, 8, 34, 0)");
        shade.addColorStop(0.5, "rgba(6, 8, 34, .82)");
        ctx.fillStyle = shade;
        ctx.fillRect(0, 930, width, height - 930);
        ctx.fillStyle = "#fff";
        ctx.textAlign = "center";
        const lines = [[$("name").textContent, 600, 76, 1125], [root.dataset.place, 500, 36, 1195], [root.dataset.night, 400, 30, 1250]];
        for (const [text, weight, size, y] of lines) {
            ctx.font = `${weight} ${size}px "Space Grotesk", sans-serif`;
            ctx.fillText(text, width / 2, y, width - 120);
        }
        return new Promise((done) => sheet.toBlob(done, "image/png"));
    }

    root.classList.add("is-ready");
    root.classList.toggle("is-flat", !paint);
    if (!paint) { // the glass still throws its light, as a plain picture
        panes.dataset.part = "thrown";
        root.insertBefore(panes, front);
        root.style.setProperty("--flat", `linear-gradient(${skyColours(story, (dusk + night) / 2).join(", ")} 73%, #0b1a4a 73%, #070b2c)`);
    }
    box = root.getBoundingClientRect();
    if (!root.classList.contains("is-waiting")) {
        light(performance.now(), true);
    }
    fit();
    new ResizeObserver(fit).observe(root);
    new IntersectionObserver(([entry]) => { seen = entry.isIntersecting; if (seen) wake(); }).observe(root);
    document.addEventListener("visibilitychange", wake);
}
document.querySelectorAll(".hw-lighting").forEach(lighting);
