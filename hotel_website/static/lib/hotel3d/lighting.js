// The confirmation page: the guest lights the lantern of their booking under the sky of their arrival night, and it rises over the bay.
// Raw WebGL (one shader, no library); without it the same scene plays over a still sky. Page: hotel_website.confirmed.
const version = import.meta.url.match(/\/3d\/(\d+)\//)[1];
const { skyColours, sunHeight } = await import(`/hotel_base/static/src/stay/sky_ribbon.js?v=${version}`);

const HOLD = 1400, RISE = 7000; // ms to light the lantern, and for its way up
const clamp = (v, low = 0, high = 1) => Math.min(Math.max(v, low), high), mix = (a, b, t) => a + (b - a) * t;
const smooth = (t) => { t = clamp(t); return t * t * (3 - 2 * t); };
const rgb = (colour) => (colour[0] === "#" ? [1, 3, 5].map((i) => parseInt(colour.slice(i, i + 2), 16)) : colour.match(/\d+/g).map(Number)).map((v) => v / 255);

const SHADER = `precision highp float;
uniform vec2 size, lamp, moonAt; uniform vec3 top, middle, low, glass; uniform float time, light, flash, dark, lampSize, moonLit, moonSide, line;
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
void main() {
    vec2 p = gl_FragCoord.xy / size.y; float wide = size.x / size.y, x = gl_FragCoord.x / size.x; vec3 c;
    vec2 toLamp = p - lamp; float far = length(toLamp) / lampSize;
    if (p.y > line) {
        c = air(p); float up = (p.y - line) / (1. - line);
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
            c += vec3(1., .68, .32) * step(.9, house) * smoothstep(.34, .05, length(fract(g) - .5)) * step(p.y, land - .012) * mix(.35, 1., dark);
        }
    } else {
        float depth = (line - p.y) / line, wave = (noise(vec2(p.x * 9. / (.12 + depth) + time * .35, depth * 46. - time * .9)) - .5) + .5 * (noise(vec2(p.x * 26. / (.12 + depth) - time * .5, depth * 120. - time * 1.4)) - .5);
        vec2 mirror = vec2(p.x + wave * .05 * (.3 + depth), line + (line - p.y) * 1.35 + wave * .07);
        c = air(mirror) * mix(.74, .4, depth); c += wave * .06 * low;
        float shade = 1. - smoothstep(0., .05 + .1 * pow(abs(x - .5) * 2., 2.), line - p.y); c *= 1. - shade * .5 * smoothstep(.36, .75, abs(x - .5) * 2.);
        float spread = .012 + depth * .075, glint = smoothstep(-.12, .42, wave);
        c += glass * light * exp(-pow((p.x - lamp.x + wave * .05) / (spread * 1.5), 2.)) * (glint * 1.15 + .12) * exp(-depth * .8);
        c += vec3(1., .94, .78) * dark * moonLit * exp(-pow((p.x - moonAt.x + wave * .04) / spread, 2.)) * glint * .62;
    }
    c += glass * light * (exp(-far * 1.15) * .85 + .1 / (1. + far * far * .5));
    c += mix(glass, vec3(1., .92, .75), .55) * flash * (exp(-far * .33) * 1.7 + .16);
    c *= 1. - .3 * pow(length(vec2(x, gl_FragCoord.y / size.y) - .5) * 1.25, 3.);
    c += (hash(gl_FragCoord.xy + fract(time)) - .5) / 160.;
    gl_FragColor = vec4(c, 1);
}`;

/** Function that paints one picture of the scene, or null without WebGL. */
function painter(canvas) {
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

/** Palms at the edges, near the eye: dark against the sky, with a rim of the lantern's light. */
function palms(ctx, width, height, sway = 0) {
    const unit = Math.min(height, width * 1.3);
    for (const [left, base, tall, lean, side] of [[-0.02, 1.02, 0.78, 0.16, 1], [0.07, 1.04, 0.5, 0.1, 1], [1.03, 1.02, 0.7, -0.13, -1]].filter(([left]) => width > height || left !== 0.07)) {
        const foot = [left * width, base * height], head = [foot[0] + (lean + sway * 0.012 * side) * unit, foot[1] - tall * unit];
        const bend = [foot[0] + lean * 0.1 * unit, foot[1] - tall * 0.6 * unit];
        ctx.strokeStyle = ctx.fillStyle = "#04061a";
        ctx.lineCap = "round";
        ctx.lineWidth = unit * 0.017;
        ctx.beginPath(); ctx.moveTo(...foot); ctx.quadraticCurveTo(...bend, ...head); ctx.stroke();
        for (let i = 0; i < 10; i++) {
            const angle = Math.PI * (1.08 - (i / 9) * 1.16) + sway * 0.02 * (1 + (i % 3)), long = unit * (0.2 + 0.03 * ((i * 7) % 4));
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

function lighting(root) {
    const $ = (name) => root.querySelector(`[data-part=${name}]`);
    const story = JSON.parse(root.dataset.story), [evening] = story.days, still = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const [canvas, front, lamp, svg] = [$("sky"), $("front"), $("lamp"), $("lamp").querySelector("svg")];
    const glass = rgb(svg.querySelector("[id^=h] stop").getAttribute("stop-color"));
    const dark = lamp.insertBefore(svg.cloneNode(true), null); // the same lantern before it burns, laid over the lit one
    dark.classList.add("is-out");
    const paint = painter(canvas), memory = `hw-lit-${root.dataset.key}`;
    const dusk = Date.parse(`${evening.date}T${evening.sunset || "18:00"}Z`) + 22 * 60e3, night = Math.max(Date.parse(`${evening.date}T22:00Z`), dusk + 36e5);
    let held = 0, holding = false, auto = false, taps = 0, litAt = null, last = 0, seen = true, running = false, sound = null, share = 1, slow = 0, box;

    /** Everything the scene needs at `t`: 0 = just lit, 1 = at its place in the sky. */
    function state(now, width, height) {
        const age = litAt === null ? -1 : now - litAt, up = still && age >= 0 ? 1 : smooth(age / RISE), wide = width > height * 1.1;
        const time = mix(dusk, night, up), [top, middle, low] = skyColours(story, time).map(rgb);
        const flicker = 1 + 0.05 * Math.sin(now / 90) * Math.sin(now / 237), tall = Math.min(height * (wide ? 0.46 : 0.33), 440);
        const x = wide ? mix(0.68, 0.62, up) + Math.sin(now / 2600) * 0.004 * up : 0.5, y = wide ? mix(0.5, 0.32, up) : mix(0.31, 0.27, up);
        return {
            age, up, tall, x: x * width, y: (y + Math.sin(now / 1900) * 0.006 * up) * height, scale: mix(1, 0.5, up) * (1 + held * 0.03),
            uniforms: {
                top, middle, low, glass, time: still ? 8 : now / 1000, line: wide ? 0.27 : 0.4, dark: clamp(-sunHeight(story, time) * 2.4),
                lamp: [(x * width) / height, 1 - y], lampSize: (tall * mix(1, 0.5, up) * 0.36) / height,
                light: (age < 0 ? held * 0.55 : 1) * flicker, flash: age < 0 || still ? 0 : Math.exp(-age / 420) * smooth(age / 110),
                moonAt: [((wide ? 0.86 : 0.8) * width) / height, wide ? 0.8 : 0.83], moonLit: evening.moon, moonSide: evening.waxing ? 1 : -1,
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
        const s = state(now, box.width, box.height);
        lamp.style.transform = `translate(-50%, -52%) translate(${s.x}px, ${s.y}px) scale(${s.scale}) rotate(${Math.sin(now / 1700) * (still ? 0 : 0.9)}deg)`;
        dark.style.opacity = s.age < 0 ? 1 - held * 0.6 : 1 - smooth(s.age / 500);
        if (paint) {
            paint(s.uniforms);
            if (slow > 26 && share > 0.4) { // a slow graphics card paints fewer pixels
                share *= 0.8;
                slow = 0;
                fit();
            }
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
    function fit() {
        box = root.getBoundingClientRect();
        const ratio = Math.min(devicePixelRatio, 1.5, Math.sqrt(1.6e6 / (box.width * box.height))) * share;
        [canvas.width, canvas.height] = [Math.round(box.width * ratio), Math.round(box.height * ratio)];
        lamp.style.height = `${state(0, box.width, box.height).tall}px`;
        const sharp = Math.min(devicePixelRatio, 2);
        [front.width, front.height] = [box.width * sharp, box.height * sharp];
        const ctx = front.getContext("2d");
        ctx.scale(sharp, sharp);
        palms(ctx, box.width, box.height);
        wake();
    }
    function light(now, before = false) {
        litAt = before ? now - RISE : now;
        root.classList.remove("is-waiting");
        root.classList.add(before ? "is-still" : "is-lit");
        try { localStorage.setItem(memory, "1"); } catch { /* private window: the guest may light it again */ }
        if (!before) {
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
        const draw = painter(sky);
        if (draw) {
            draw({ ...s.uniforms, lamp: [0.4, 0.62], lampSize: 0.15, light: 1, flash: 0, line: 0.3 });
            ctx.drawImage(sky, 0, 0);
        } else {
            const fill = ctx.createLinearGradient(0, 0, 0, height);
            skyColours(story, night).forEach((colour, i) => fill.addColorStop(i / 2, colour));
            ctx.fillStyle = fill;
            ctx.fillRect(0, 0, width, height);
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
    if (!paint) {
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
