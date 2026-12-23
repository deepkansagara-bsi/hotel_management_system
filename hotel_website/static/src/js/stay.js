import { ms, moonPath, skyColours, skyRibbon, sunHeight } from "@hotel_base/stay/sky_ribbon";
import { rpc } from "@web/core/network/rpc";
import { registry } from "@web/core/registry";
import { Interaction } from "@web/public/interaction";

const HOUR = 3600e3;
const HORIZON = 0.3; // of the height of the sky, from below
const iso = (time) => new Date(time).toISOString().slice(0, 10);
const format = (options) => new Intl.DateTimeFormat(document.documentElement.lang || "en", { timeZone: "UTC", ...options });
const CLOCK = { hour: "2-digit", minute: "2-digit", hourCycle: "h23" };
const clockWords = format(CLOCK);
/** A date in the order the page writes it: weekday, day, month, year. */
const dayWords = (time, options) => {
    const parts = format(options).formatToParts(time);
    return ["weekday", "day", "month", "year"].map((type) => parts.find((part) => part.type === type)?.value).filter(Boolean).join(" ");
};
const hourWords = (time, length) => `${dayWords(time, { weekday: length, day: "numeric", month: length })}, ${clockWords.format(time)}`;
const still = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

// ---------------------------------------------------------------- the painted sky
const VERTEX = "attribute vec2 at; void main() { gl_Position = vec4(at, 0., 1.); }";
const FRAGMENT = `
precision highp float;
uniform vec2 size, sunAt, moonAt;
uniform vec3 high, middle, low;
uniform float clock, dark, lit, side;
const float H = ${HORIZON.toFixed(2)};
float random(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
vec3 air(vec2 p) {
    float up = clamp((p.y - H) / (1. - H), 0., 1.);
    vec3 colour = mix(mix(low, middle, smoothstep(0., .5, up)), high, smoothstep(.35, 1., up));
    float sun = distance(p, sunAt);
    vec3 warm = mix(vec3(1., .62, .36), vec3(1., .96, .8), smoothstep(H, H + .3, sunAt.y));
    colour = mix(colour, warm, min(exp(-sun * 6.) * .5 + exp(-sun * sun * 420.), 1.) * smoothstep(H - .16, H + .02, sunAt.y));
    float moon = distance(p, moonAt);
    colour += vec3(.99, .95, .84) * lit * exp(-moon * 9.) * .3 * (.25 + .75 * dark);
    vec2 q = (p - moonAt) / .034;
    float disc = smoothstep(1.03, .97, length(q));
    float shape = smoothstep(-.06, .06, side * q.x - (1. - 2. * lit) * sqrt(max(1. - q.y * q.y, 0.)));
    float marks = 1. - .16 * smoothstep(.55, .1, distance(q, vec2(-.3, .3))) - .12 * smoothstep(.45, .1, distance(q, vec2(.25, -.05))) - .1 * smoothstep(.35, .05, distance(q, vec2(-.15, -.5)));
    return mix(colour, vec3(.99, .96, .86) * marks, disc * shape * (.35 + .65 * dark));
}
void main() {
    vec2 p = gl_FragCoord.xy / size.y;
    vec3 colour;
    if (p.y >= H) {
        colour = air(p);
        vec2 grid = p * 62., cell = floor(grid);
        float star = random(cell);
        if (star > .9) {
            vec2 place = vec2(random(cell + 3.), random(cell + 7.)) * .7 + .15;
            float shine = smoothstep(.13, .0, distance(fract(grid), place)) * (.55 + .45 * sin(clock * (.6 + star) + star * 90.));
            colour += shine * (star - .9) * 11. * dark * smoothstep(H, H + .35, p.y) * smoothstep(.04, .1, distance(p, moonAt));
        }
    } else {
        // The sea gives back the sky, broken by waves that get wider towards the shore
        float deep = (H - p.y) / H;
        float rows = 7. / (deep + .06);
        float wave = sin(rows * 9. + clock * .9 + sin(p.x * 7. + clock * .3) * 1.4) + sin(p.x * 26. * (1.3 - deep) + rows * 5. - clock * 1.2) * .6;
        vec2 seen = vec2(p.x + wave * .014 * (deep + .12), H + (H - p.y) * 1.5 + wave * .035 * (deep + .1));
        colour = mix(air(seen), mix(vec3(.03, .15, .36), vec3(.16, .52, .7), smoothstep(H + .04, H + .22, sunAt.y)), .34 + deep * .22);
        colour = mix(colour, air(vec2(p.x, H)), .55 * exp(-deep * 26.)); // haze where the sea meets the sky
        colour += low * pow(max(wave * .5, 0.), 4.) * .16;
    }
    colour += (random(gl_FragCoord.xy) - .5) / 128.;
    gl_FragColor = vec4(colour, 1.);
}`;
const channels = (rgb) => rgb.match(/\d+/g).map((value) => value / 255);

/** Where sun and moon stand at `time`, as [across 0..1, up 0..1]: east on the left, noon in the middle. The moon follows the
 *  sun by its age: a new moon walks with it, a full moon rises as it sets. */
function heavens(story, time) {
    const at = (moment) => {
        const day = story.days.find((d) => moment < ms(d.date) + 24 * HOUR) || story.days.at(-1);
        const clockOf = (text, fallback) => (text ? +text.slice(0, 2) + +text.slice(3) / 60 : fallback);
        const noon = (clockOf(day.sunrise, 6) + clockOf(day.sunset, 18)) / 2;
        let hours = (moment % (24 * HOUR)) / HOUR - noon;
        hours = hours > 12 ? hours - 24 : hours < -12 ? hours + 24 : hours;
        return [0.5 + hours * 0.066, HORIZON + sunHeight(story, moment) * 0.52];
    };
    const day = story.days.findLast((d) => ms(d.date) + 12 * HOUR <= time) || story.days[0];
    const half = Math.acos(1 - 2 * day.moon) / (2 * Math.PI);
    const age = day.waxing ? half : 1 - half;
    return { sun: at(time), moon: at(time - age * 24 * HOUR), lit: day.moon, side: day.waxing ? 1 : -1 };
}

/** Paints the sky over the hotel on `canvas`: paint(story, time, seconds). Plain colours without WebGL. */
function skyPainter(canvas) {
    const gl = canvas.getContext("webgl", { antialias: false, powerPreference: "low-power" });
    if (!gl) {
        const plain = canvas.getContext("2d");
        return (story, time) => {
            const [high, middle, low] = skyColours(story, time);
            const fill = plain.createLinearGradient(0, 0, 0, canvas.height);
            [[0, high], [0.4, middle], [1 - HORIZON, low], [1 - HORIZON, "#24467c"], [1, "#0d2350"]].forEach(([stop, colour]) => fill.addColorStop(stop, colour));
            plain.fillStyle = fill;
            plain.fillRect(0, 0, canvas.width, canvas.height);
        };
    }
    const program = gl.createProgram();
    for (const [type, source] of [[gl.VERTEX_SHADER, VERTEX], [gl.FRAGMENT_SHADER, FRAGMENT]]) {
        const shader = gl.createShader(type);
        gl.shaderSource(shader, source);
        gl.compileShader(shader);
        gl.attachShader(program, shader);
    }
    gl.linkProgram(program);
    gl.useProgram(program);
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0);
    gl.bindAttribLocation(program, 0, "at");
    gl.vertexAttribPointer(gl.getAttribLocation(program, "at"), 2, gl.FLOAT, false, 0, 0);
    const set = (name, ...values) => gl[`uniform${values.length}f`](gl.getUniformLocation(program, name), ...values);
    return (story, time, seconds) => {
        const { sun, moon, lit, side } = heavens(story, time);
        const wide = canvas.width / canvas.height;
        gl.viewport(0, 0, canvas.width, canvas.height);
        set("size", canvas.width, canvas.height);
        skyColours(story, time).forEach((colour, i) => set(["high", "middle", "low"][i], ...channels(colour)));
        set("sunAt", sun[0] * wide, sun[1]);
        set("moonAt", moon[0] * wide, moon[1]);
        set("lit", lit);
        set("side", side);
        set("dark", Math.min(Math.max(-sunHeight(story, time) * 2.4, 0), 1));
        set("clock", seconds);
        gl.drawArrays(gl.TRIANGLES, 0, 3);
    };
}

// ---------------------------------------------------------------- the page
export class HotelCompanion extends Interaction {
    static selector = ".hw-comp";
    dynamicContent = {
        _root: { "t-on-submit": this.onSubmit, "t-on-click": this.onClick, "t-on-input": this.onInput, "t-on-change": this.onChange, "t-on-hotel-requests": this.onRequests },
        ".hw-comp__lantern": { "t-on-pointerdown": () => this.push(2.4) },
        ".hw-comp__ribbon": { "t-on-pointermove": this.onRibbon, "t-on-pointerleave": this.backToNow },
        _document: { "t-on-visibilitychange": this.onVisible },
        _window: { "t-on-scroll": this.onScroll, "t-on-resize": this.throttled(this.measure) },
    };

    setup() {
        this.stage = this.el.querySelector(".hw-comp__sky");
        this.canvas = this.stage.querySelector("canvas");
        this.lantern = this.stage.querySelector(".hw-comp__lantern");
        this.paint = skyPainter(this.canvas);
        this.swing = { angle: 0, speed: 0 };
        this.seen = true;
    }

    start() {
        this.read();
        this.measure();
        this.push(1.1);
        this.watcher = new IntersectionObserver(([entry]) => (this.seen = entry.isIntersecting));
        this.watcher.observe(this.stage);
        this.registerCleanup(() => this.watcher.disconnect());
        const ribbonEl = this.el.querySelector(".hw-comp__ribbon");
        this.ribbon = skyRibbon(ribbonEl, this.story, { height: 210 });
        this.registerCleanup(() => this.ribbon.destroy());
        // On a phone the finger moves the ribbon itself: the hour in the middle is the one shown above
        this.addListener(ribbonEl, "scroll", () => this.touched && this.show(this.ribbon.timeAt(innerWidth / 2)), { capture: true });
        this.addListener(ribbonEl, "touchstart", () => (this.touched = true), { passive: true });
        this.fill();
        let frame, last = 0;
        const tick = (at) => {
            frame = requestAnimationFrame(tick);
            if (at - last > 32 && this.seen && !document.hidden) {
                this.move(Math.min((at - last) / 1000, 0.05));
                this.draw(at);
                last = at;
            }
        };
        frame = requestAnimationFrame(tick);
        this.registerCleanup(() => cancelAnimationFrame(frame));
    }

    /** The story of the stay, and the days before it down to today, so "now" has its sky too. */
    read() {
        this.story = JSON.parse(this.stage.dataset.story);
        this.sky = { ...this.story, days: JSON.parse(this.stage.dataset.days) };
        this.loaded = Date.now();
        this.shown = this.now();
    }

    now() {
        return ms(this.story.now) + Date.now() - this.loaded;
    }

    measure() {
        const sharp = Math.min(devicePixelRatio || 1, 1.5);
        this.canvas.width = this.stage.clientWidth * sharp;
        this.canvas.height = this.stage.clientHeight * sharp;
        this.painted = null;
    }

    // -- the sky ---------------------------------------------------------
    show(time) {
        clearTimeout(this.back);
        this.target = Math.min(Math.max(time, ms(this.story.start)), ms(this.story.end));
        this.back = setTimeout(() => this.backToNow(), 3500);
    }

    backToNow() {
        clearTimeout(this.back);
        this.target = null;
        this.touched = false;
    }

    /** What was asked for, or has just been done, is pinned on the sky too (guest_requests.js). */
    onRequests({ detail: { story } }) {
        if (JSON.stringify(story.moments) !== JSON.stringify(this.story.moments)) {
            this.story = story;
            this.loaded = Date.now();
            this.ribbon.update(story);
        }
    }

    onRibbon(ev) {
        if (ev.pointerType === "mouse") {
            this.show(this.ribbon.timeAt(ev.clientX));
        }
    }

    draw(at) {
        const goal = this.target ?? this.now();
        const away = goal - this.shown;
        // Far away the days in between are skipped, near by the sky turns
        this.shown = still() || Math.abs(away) < 60e3 ? goal : this.shown + (Math.abs(away) > 20 * HOUR ? away - Math.sign(away) * 20 * HOUR : away * 0.14);
        const key = still() && `${this.shown}`.slice(0, -5);
        if (key && key === this.painted) {
            return;
        }
        this.painted = key;
        this.paint(this.sky, this.shown, at / 1000);
        const height = sunHeight(this.sky, this.shown);
        this.el.dataset.light = height > 0.1 ? "day" : "night";
        const glow = this.el.dataset.stage === "off" ? 0 : 0.35 + 0.65 * Math.min(Math.max(0.5 - height * 1.6, 0), 1);
        this.stage.style.setProperty("--lit", glow.toFixed(2));
        this.stage.style.setProperty("--veil", Math.min(Math.max(1.6 + height * 3, 0.3), 1).toFixed(2)); // the night needs none
        this.el.querySelector(".hw-comp__clock time").textContent = clockWords.format(this.now());
        const words = this.el.querySelector(".hw-comp__hour");
        words.classList.toggle("is-on", this.target != null);
        if (this.target != null) {
            words.textContent = hourWords(this.target, "short");
        }
    }

    // -- the lantern: a damped pendulum ------------------------------------
    push(strength) {
        if (!still()) {
            this.swing.speed += strength * (this.swing.speed < 0 ? -1 : 1);
        }
    }

    move(seconds) {
        const swing = this.swing;
        swing.speed += (-9 * swing.angle - 0.75 * swing.speed) * seconds;
        swing.angle = Math.min(Math.max(swing.angle + swing.speed * seconds, -0.6), 0.6);
        this.lantern.style.transform = `rotate(${swing.angle.toFixed(4)}rad)`;
    }

    onScroll() {
        const down = scrollY - (this.scrolled ?? scrollY);
        this.scrolled = scrollY;
        if (!still()) {
            this.swing.speed += Math.max(Math.min(down / 220, 0.4), -0.4);
        }
        const links = [...this.el.querySelectorAll(".hw-comp__dock a")];
        const here = links.findLast((link) => this.el.querySelector(link.hash)?.getBoundingClientRect().top < innerHeight * 0.45);
        links.forEach((link) => (link === here ? link.setAttribute("aria-current", "true") : link.removeAttribute("aria-current")));
    }

    async onVisible() {
        // A phone taken out of the pocket shows the stay as it is now
        if (!document.hidden && Date.now() - this.loaded > 60e3 && !this.el.contains(document.activeElement?.closest("input, textarea, dialog"))) {
            await this.swap(await this.waitFor(fetch(location.href.split("#")[0])));
        }
    }

    // -- forms without leaving the page --------------------------------------
    async onSubmit(ev) {
        const form = ev.target.closest("form[data-live]");
        if (!form || form.dataset.sent) {
            return form && ev.preventDefault();
        }
        ev.preventDefault();
        if (form.matches(".hw-moons__form")) {
            return this.quote();
        }
        form.dataset.sent = "1";
        const button = form.querySelector("[type=submit]");
        button.setAttribute("aria-busy", "true");
        try {
            await this.swap(await this.waitFor(fetch(form.action, { method: "POST", body: new FormData(form) })), true);
        } catch {
            HTMLFormElement.prototype.submit.call(form); // the plain way
        }
    }

    /** Put the new state of the stay into the page; the sky and the lantern stay as they are. */
    async swap(response, spoken = false) {
        if (!response.ok || new URL(response.url).pathname !== location.pathname) {
            if (spoken) {
                location.href = response.url;
            }
            return;
        }
        const page = new DOMParser().parseFromString(await this.waitFor(response.text()), "text/html").querySelector(".hw-comp");
        const interactions = this.services["public.interactions"];
        const changed = this.el.dataset.stage !== page.dataset.stage;
        for (const part of [".hw-comp__say", ".hw-comp__thread", ".hw-comp__dock"]) {
            const old = this.el.querySelector(part), fresh = document.importNode(page.querySelector(part), true);
            interactions.stopInteractions(old);
            old.replaceWith(fresh);
            interactions.startInteractions(fresh);
        }
        this.el.dataset.stage = page.dataset.stage;
        Object.assign(this.stage.dataset, { ...page.querySelector(".hw-comp__sky").dataset });
        this.read();
        this.painted = null;
        this.ribbon.update(this.story);
        this.fill();
        this.push(changed ? 3 : 1.2);
        this.el.querySelector(".hw-comp__live").textContent = this.el.querySelector(".hw-comp__says")?.textContent || "";
        if (changed && spoken) {
            this.lantern.classList.add("is-rising");
            this.waitForTimeout(() => this.lantern.classList.remove("is-rising"), 2600);
            scrollTo({ top: 0, behavior: still() ? "auto" : "smooth" });
        }
    }

    onClick(ev) {
        const copy = ev.target.closest("[data-copy]");
        if (copy) {
            navigator.clipboard?.writeText(copy.dataset.copy).then(() => copy.classList.add("is-copied"));
        }
        const step = ev.target.closest(".hw-moons [data-step]");
        if (step) {
            this.month = new Date(Date.UTC(this.month.getUTCFullYear(), this.month.getUTCMonth() + +step.dataset.step, 1));
            this.nights();
        }
        const night = ev.target.closest(".hw-moons__grid button");
        if (night) {
            this.pick(night.value);
        }
        const post = ev.target.closest("[data-post]");
        if (post) {
            this.send(post.dataset.post);
        }
        this.hold(ev);
    }

    // -- checking out: press and hold, so a slip of the finger does nothing. Keyboard and screen readers press as usual.
    hold(ev) {
        const button = ev.target.closest(".hw-press");
        if (button && ev.detail && !button.dataset.held) {
            ev.preventDefault();
        }
    }

    holdable(button) {
        let timer;
        const stop = () => {
            clearTimeout(timer);
            button.classList.remove("is-held");
        };
        this.addListener(button, "pointerdown", (ev) => {
            if (ev.button === 0) {
                button.classList.add("is-held");
                timer = setTimeout(() => {
                    button.dataset.held = "1";
                    navigator.vibrate?.(30);
                    button.form.requestSubmit(button);
                }, 1100);
            }
        });
        this.addListener(button, "contextmenu", (ev) => ev.preventDefault());
        ["pointerup", "pointerleave", "pointercancel"].forEach((name) => this.addListener(button, name, stop));
    }

    /** What needs JavaScript inside the thread; again after every swap. */
    fill() {
        // What was done is said where the guest is looking, then goes back to its place above the first knot
        const says = this.el.querySelector(".hw-comp__says");
        says && this.waitForTimeout(() => says.classList.add("is-read"), 7000);
        this.el.querySelectorAll(".hw-press").forEach((button) => this.holdable(button));
        const moons = this.el.querySelector(".hw-moons");
        if (moons) {
            moons.querySelector(".hw-moons__sky").hidden = false;
            this.month = new Date(`${moons.querySelector("[name=first]").value.slice(0, 7)}-01T00:00Z`);
            if (moons.dataset.mode === "extend") {
                this.month = new Date(`${moons.querySelector("[name=last]").value.slice(0, 7)}-01T00:00Z`);
            }
            const day = format({ weekday: "narrow" });
            moons.querySelector(".hw-moons__week").replaceChildren(...Array.from({ length: 7 }, (_, i) => {
                const name = document.createElement("span");
                name.textContent = day.format(Date.UTC(2024, 0, 1 + i)); // a Monday
                return name;
            }));
            this.waitFor(new Promise((done) => {
                const near = new IntersectionObserver(([entry]) => entry.isIntersecting && (near.disconnect(), done()), { rootMargin: "400px" });
                near.observe(moons);
                this.registerCleanup(() => near.disconnect());
            })).then(() => this.nights());
        }
        const hour = this.el.querySelector("#post_hour");
        if (hour) {
            this.el.querySelector(".hw-post").hidden = false;
            const first = this.story.days[0];
            const start = ms(this.story.start), end = ms(this.story.end);
            hour.value = Math.max(((ms(`${first.date}T${first.sunset || "18:00"}`) + 0.2 * HOUR - start) / (end - start)) * 1000, 0);
            const lantern = this.lantern.querySelector("svg").cloneNode(true);
            lantern.setAttribute("width", 480);
            lantern.setAttribute("height", 720);
            this.picture = new Image();
            this.picture.src = "data:image/svg+xml," + encodeURIComponent(new XMLSerializer().serializeToString(lantern));
            this.postSky = document.createElement("canvas");
            Object.assign(this.postSky, { width: 1080, height: 1350 });
            this.paintPost = skyPainter(this.postSky);
            this.waitFor(Promise.all([this.picture.decode(), document.fonts.load("600 80px 'Space Grotesk'")])).then(() => this.postcard());
            this.el.querySelector("[data-post=share]").hidden = !navigator.canShare?.({ files: [new File([], "stay.jpg", { type: "image/jpeg" })] });
        }
    }

    onInput(ev) {
        if (ev.target.closest(".hw-peek")) {
            ev.target.closest(".hw-peek__rooms").style.setProperty("--at", `${ev.target.value}%`);
        } else if (ev.target.id === "post_hour") {
            this.postcard();
        }
    }

    onChange(ev) {
        if (ev.target.closest(".hw-moons__form")) {
            this.mark();
            this.quote();
        }
    }

    // -- other dates: every night with its moon --------------------------------
    get dates() {
        return ["first", "last"].map((name) => this.el.querySelector(`.hw-moons__form [name=${name}]`));
    }

    async nights() {
        const grid = this.el.querySelector(".hw-moons__grid");
        const days = await this.waitFor(rpc(`/my/bookings/${this.el.dataset.id}/nights`, { access_token: this.el.dataset.token, month: iso(this.month) }));
        this.el.querySelector(".hw-moons__head strong").textContent = format({ month: "long", year: "numeric" }).format(this.month);
        const today = iso(ms(this.story.now));
        this.el.querySelector(".hw-moons [data-step='-1']").disabled = iso(this.month) <= today;
        const monday = iso(ms(today) - ((new Date(ms(today)).getUTCDay() + 6) % 7) * 24 * HOUR); // weeks that are over take no room
        grid.replaceChildren(...days.filter((day) => day.date >= monday).map((day, i) => {
            const button = document.createElement("button");
            Object.assign(button, { type: "button", value: day.date, disabled: day.date < today });
            button.classList.toggle("is-full", !day.free);
            button.style.gridColumnStart = i ? "" : ((new Date(ms(day.date)).getUTCDay() + 6) % 7) + 1;
            button.innerHTML = `<svg viewBox="-12 -12 24 24" aria-hidden="true"><circle r="9"/><path d="${moonPath(day.moon, day.waxing, 9)}"/></svg><b></b>`;
            button.querySelector("b").textContent = +day.date.slice(8);
            button.setAttribute("aria-label", `${dayWords(ms(day.date), { weekday: "long", day: "numeric", month: "long" })}, ${day.moon_name}`);
            button.title = day.moon_name;
            return button;
        }));
        this.mark();
    }

    pick(day) {
        const [first, last] = this.dates;
        if (first.readOnly) {
            last.value = day;
        } else if (this.half && day > first.value) {
            last.value = day;
            this.half = false;
        } else {
            first.value = day;
            this.half = true;
            return this.mark();
        }
        this.mark();
        this.quote();
    }

    mark() {
        const [first, last] = this.dates.map((input) => input.value);
        for (const button of this.el.querySelectorAll(".hw-moons__grid button")) {
            const day = button.value;
            button.classList.toggle("is-first", day === first);
            button.classList.toggle("is-last", !this.half && day === last);
            button.classList.toggle("is-between", !this.half && day > first && day < last);
            button.setAttribute("aria-pressed", String(day === first || (!this.half && day === last)));
        }
    }

    async quote() {
        const [first, last] = this.dates.map((input) => input.value);
        const box = this.el.querySelector(".hw-change");
        if (!first || !last) {
            return;
        }
        box.classList.add("is-waiting");
        const answer = await this.waitFor(rpc(`/my/bookings/${this.el.dataset.id}/dates/quote`, { access_token: this.el.dataset.token, first, last }));
        box.innerHTML = answer.html; // rendered by the server
        box.classList.remove("is-waiting");
        const ribbon = this.el.querySelector(".hw-moons__ribbon");
        ribbon.hidden = !answer.story;
        if (answer.story) {
            skyRibbon(ribbon, answer.story, { height: 64, compact: true });
        }
    }

    // -- the postcard ------------------------------------------------------------
    postcard() {
        const box = this.el.querySelector(".hw-post"), canvas = box.querySelector("canvas"), pen = canvas.getContext("2d");
        const start = ms(this.story.start), end = ms(this.story.end);
        const time = start + ((end - start) * box.querySelector("input").value) / 1000;
        this.paintPost(this.sky, time, 3);
        pen.drawImage(this.postSky, 0, 0);
        const shade = pen.createLinearGradient(0, 760, 0, 1350);
        shade.addColorStop(0, "rgba(8, 12, 48, 0)");
        shade.addColorStop(0.45, "rgba(8, 12, 48, .62)");
        shade.addColorStop(1, "rgba(8, 12, 48, .86)");
        pen.fillStyle = shade;
        pen.fillRect(0, 760, 1080, 590);
        pen.strokeStyle = "#c79a4b";
        pen.lineWidth = 5;
        pen.beginPath();
        pen.moveTo(790, 0);
        pen.lineTo(790, 150);
        pen.stroke();
        pen.drawImage(this.picture, 550, 90, 480, 720);
        const { name, place, city } = box.dataset;
        const fit = (text, size, weight = 600) => {
            do {
                pen.font = `${weight} ${size}px 'Space Grotesk', sans-serif`;
                size -= 4;
            } while (pen.measureText(text).width > 920 && size > 24);
        };
        pen.fillStyle = "#fff";
        fit(name, 104);
        pen.fillText(name, 78, 1120);
        pen.fillStyle = "#ffd49b";
        const first = iso(start).slice(0, 7) === iso(end).slice(0, 7) ? { day: "numeric" } : { day: "numeric", month: "long" };
        const dates = `${dayWords(start, first)} – ${dayWords(end, { day: "numeric", month: "long", year: "numeric" })}`;
        fit(dates, 46, 500);
        pen.fillText(dates, 80, 1192);
        pen.fillStyle = "#e6def5";
        const from = [place, place.includes(city) ? "" : city].filter(Boolean).join(", ");
        fit(from, 38, 500);
        pen.fillText(from, 80, 1262);
        box.querySelector("output").textContent = hourWords(time, "long");
    }

    async send(how) {
        const canvas = this.el.querySelector(".hw-post canvas");
        const blob = await this.waitFor(new Promise((done) => canvas.toBlob(done, "image/jpeg", 0.93)));
        const file = new File([blob], `${this.el.querySelector(".hw-post").dataset.place}.jpg`, { type: "image/jpeg" });
        if (how === "share") {
            return navigator.share({ files: [file] }).catch(() => {}); // closed by the guest
        }
        const link = document.createElement("a");
        link.href = URL.createObjectURL(file);
        link.download = file.name;
        link.click();
        setTimeout(() => URL.revokeObjectURL(link.href), 10e3);
    }
}
registry.category("public.interactions").add("hotel_website.companion", HotelCompanion);

/** The sky over each stay in the list of bookings. */
export class HotelStaySky extends Interaction {
    static selector = ".hw-stay__sky";
    start() {
        const ribbon = skyRibbon(this.el, JSON.parse(this.el.dataset.story), { height: 60, compact: true });
        this.registerCleanup(() => ribbon.destroy());
    }
}
registry.category("public.interactions").add("hotel_website.stay_sky", HotelStaySky);
