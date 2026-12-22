import { Interaction } from "@web/public/interaction";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { rpc } from "@web/core/network/rpc";
import { moonPath, skyColours, skyRibbon, sunHeight } from "@hotel_base/stay/sky_ribbon";

const HOUR = 3600e3;
const calm = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const clamp = (value, low = 0, high = 1) => Math.min(Math.max(value, low), high);
const smooth = (value, from, to) => ((t) => t * t * (3 - 2 * t))(clamp((value - from) / (to - from)));
const ms = (iso) => Date.parse(iso + "Z"); // hotel time, read as UTC like the ribbon does
const words = (options) => new Intl.DateTimeFormat(document.documentElement.lang || "en", { timeZone: "UTC", ...options });
/** The ribbon shows an hour and a half around the stay. */
const edges = (story) => [ms(story.start) - 1.5 * HOUR, ms(story.end) + 1.5 * HOUR];

/** What the sky is doing at `time`. */
function phase(story, time) {
    const height = sunHeight(story, time);
    const rising = sunHeight(story, time + HOUR / 4) > height;
    if (height > 0.2) {
        return _t("Daylight");
    }
    if (height > 0) {
        return rising ? _t("The sun is up") : _t("The sun goes down");
    }
    if (height > -0.2) {
        return rising ? _t("First light") : _t("The lanterns are lit");
    }
    const evening = new Date(time - 12 * HOUR).toISOString().slice(0, 10);
    const day = story.days.find((day) => day.date === evening) || story.days[0];
    return _t("Night, %s", day.moon_name.toLowerCase());
}

/** Calls `step(0..1)` on every frame for `time` ms; the returned function stops it. */
function glide(time, step) {
    const start = performance.now();
    let frame = requestAnimationFrame(function next(now) {
        const t = clamp((now - start) / time);
        step(t * t * (3 - 2 * t));
        frame = t < 1 && requestAnimationFrame(next);
    });
    return () => cancelAnimationFrame(frame);
}

/**
 * The real sky over a stay (hotel_website.sky_scene, .sky_band). In a scene the visitor drags through the hours: the day and
 * the night picture of the place melt into each other as the sun of that date goes down. Follows the dates of the search bar.
 */
export class HotelHeaven extends Interaction {
    static selector = ".hw-heaven";
    dynamicContent = {
        "input": { "t-on-input": this.onDrag },
        _document: { "t-on-hotel-search": this.debounced(this.onSearch, 250), "t-on-hotel-sky": (ev) => this.toSky(ev.detail) },
    };

    setup() {
        this.story = JSON.parse(this.el.dataset.story);
        this.range = this.el.querySelector("input");
        this.hand = this.el.querySelector(".hw-heaven__hand");
        this.clock = words({ hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
        this.weekday = words({ weekday: "short", day: "numeric", month: "short" });
    }
    start() {
        const element = this.el.querySelector(".hw-heaven__ribbon");
        this.height = this.range && innerWidth > 767 ? 190 : 150;
        this.ribbon = skyRibbon(element, this.story, { height: this.height, dayWidth: 200 });
        this.registerCleanup(() => {
            this.halt?.();
            this.ribbon.destroy();
            element.replaceChildren();
        });
        if (!this.range) {
            return;
        }
        this.setRange();
        this.show(calm() ? this.sunset() : edges(this.story)[0] + 1.5 * HOUR);
        this.addListener(window, "resize", () => this.show(this.time));
        const observer = new IntersectionObserver(([entry]) => {
            if (entry.isIntersecting) {
                observer.disconnect();
                this.toSunset();
            }
        }, { threshold: 0.45 });
        observer.observe(this.el);
        this.registerCleanup(() => observer.disconnect());
    }

    setRange() {
        const [start, end] = edges(this.story);
        this.range.max = Math.round((end - start) / 60e3);
    }
    /** Just after the first sunset of the stay, or its last hour when the guest leaves by daylight. */
    sunset() {
        const [start, end] = edges(this.story);
        const times = this.story.days.map((day) => ms(`${day.date}T${day.sunset || "18:00"}`) + HOUR / 5);
        return times.find((time) => time > start && time < end) || end - 1.5 * HOUR;
    }
    moveTo(time, length = 5200) {
        this.halt?.();
        if (calm()) {
            return this.show(time);
        }
        const from = this.time;
        this.halt = glide(length, (t) => this.show(from + (time - from) * t));
    }
    toSunset() {
        this.moveTo(this.sunset());
    }
    /** The switch in the header turns this sky too. */
    toSky(sky) {
        if (!this.range) {
            return;
        }
        const noon = Math.max(edges(this.story)[0] + 1.5 * HOUR, ms(`${this.story.days[0].date}T12:00`));
        this.moveTo(sky === "day" ? noon : this.sunset() + 1.5 * HOUR, 1600);
    }

    onDrag() {
        this.halt?.();
        this.show(edges(this.story)[0] + this.range.valueAsNumber * 60e3);
    }

    show(time) {
        const [start, end] = edges(this.story);
        this.time = time = clamp(time, start, end);
        const height = sunHeight(this.story, time);
        const [top, middle, low] = skyColours(this.story, time);
        const part = (time - start) / (end - start);
        const { style } = this.el;
        style.setProperty("--day", smooth(height, -0.12, 0.3).toFixed(3));
        style.setProperty("--deep", (smooth(-height, 0.12, 0.6) * 0.62).toFixed(3));
        style.setProperty("--dusk", (1 - smooth(Math.abs(height - 0.02), 0, 0.3)).toFixed(3));
        style.setProperty("--sky-1", top);
        style.setProperty("--sky-2", middle);
        style.setProperty("--sky-3", low);
        // The hand moves over the part of the ribbon in view; a long stay scrolls along under it
        const ribbon = this.el.querySelector(".o_sky_scroll");
        const width = this.range.clientWidth;
        if (ribbon) {
            ribbon.scrollLeft = part * (ribbon.scrollWidth - ribbon.clientWidth);
        }
        const horizon = this.height * 0.74;
        this.hand.style.transform = `translateX(${part * width}px)`;
        this.hand.firstElementChild.style.transform = `translateY(${Math.min(horizon - height * horizon * 0.6, this.height - 12)}px)`;
        this.hand.classList.toggle("is-night", height < 0);
        const moment = new Date(time);
        const state = phase(this.story, time);
        this.range.value = Math.round((time - start) / 60e3);
        this.range.setAttribute("aria-valuetext", `${this.weekday.format(moment)}, ${this.clock.format(moment)}, ${state}`);
        this.el.querySelector("[data-out=clock]").textContent = this.clock.format(moment);
        this.el.querySelector("[data-out=phase]").textContent = `${this.weekday.format(moment)} · ${state}`;
    }

    async onSearch(ev) {
        const request = (this.request = {});
        const { story, words } = await this.waitFor(rpc("/hotel/sky", { params: ev.detail }));
        if (!story || request !== this.request) {
            return;
        }
        this.story = story;
        this.ribbon.update(story);
        const say = this.el.querySelector(".hw-heaven__say");
        say.innerHTML = words; // rendered by the server
        for (const link of this.el.querySelectorAll("[data-book]")) {
            link.href = `/book?${new URLSearchParams(ev.detail)}`;
        }
        if (this.range) {
            this.setRange();
            this.time = edges(story)[0] + 1.5 * HOUR;
            this.toSunset();
        }
    }
}
registry.category("public.interactions").add("hotel_website.heaven", HotelHeaven);

/**
 * One little scene of a service. It plays once when it is on screen, step after step (data-beats); then, or as soon as a
 * button in it is pressed, it is the visitor's. data-from / data-until say in which steps an element is there.
 */
export class HotelScene extends Interaction {
    static selector = ".hw-scene";
    dynamicContent = {
        _root: { "t-att-class": () => ({ "is-live": true }), "t-att-data-step": () => String(this.step) },
        "[data-from], [data-until]": {
            "t-att-class": (el) => ({ "is-on": this.step >= Number(el.dataset.from || 0) && this.step < Number(el.dataset.until || 99) }),
            "t-att-inert": (el) => this.step < Number(el.dataset.from || 0) || this.step >= Number(el.dataset.until || 99),
        },
        "[data-pick]": { "t-att-aria-pressed": (el) => String(this.step > 0 && el === this.picked), "t-on-click": (ev) => this.pick(ev.currentTarget) },
        "[data-next]": { "t-on-click": () => this.play(this.step + 1) },
        "button[data-step]": { "t-on-click": (ev) => this.halt(Number(ev.currentTarget.dataset.step)) },
        "[data-nights]": {
            "t-on-click": (ev) => this.setNights(this.nights + Number(ev.currentTarget.dataset.nights)),
            "t-att-disabled": (el) => this.nights + Number(el.dataset.nights) < 1 || this.nights + Number(el.dataset.nights) > 5,
        },
        "[data-count]": { "t-att-hidden": (el) => Number(el.dataset.count) !== this.nights },
    };

    setup() {
        this.step = 0;
        this.nights = 2;
        this.beats = this.el.dataset.beats.split(" ").map(Number);
        this.picked = this.el.querySelector("[data-pick]");
    }
    start() {
        const sky = this.el.querySelector(".hw-scene__sky");
        if (sky) {
            const { days, ...story } = JSON.parse(this.el.closest("[data-story]").dataset.story);
            this.story = { ...story, days, moments: [], now: "2000-01-01T00:00", start: `${days[1].date}T14:00` };
            this.ribbon = skyRibbon(sky, this.stayStory(), { height: 74, compact: true });
            this.registerCleanup(() => {
                this.ribbon.destroy();
                sky.replaceChildren();
            });
        }
        const observer = new IntersectionObserver(([entry]) => {
            if (entry.isIntersecting && !this.isTouched) {
                this.play(0);
            }
        }, { threshold: 0.6 });
        observer.observe(this.el);
        this.registerCleanup(() => {
            observer.disconnect();
            clearTimeout(this.timer);
        });
        this.addListener(this.el, "pointerdown", () => (this.isTouched = true));
    }

    halt(step) {
        clearTimeout(this.timer);
        this.step = step;
    }
    /** Show `step`, and go on by itself from there. */
    play(step) {
        this.halt(calm() ? this.beats.length : step);
        if (this.ribbon) {
            this.setNights(step && !this.isTouched ? 3 : 2);
        }
        if (this.step < this.beats.length) {
            this.timer = this.waitForTimeout(() => this.play(this.step + 1), this.beats[this.step]);
        }
        this.updateContent();
    }
    pick(button) {
        this.picked = button;
        this.el.querySelector("[data-out=pick]").textContent = button.dataset.pick;
        this.play(1);
    }

    // ---------------------------------------------------------------- the scene about dates
    stayStory() {
        return { ...this.story, end: `${this.story.days[Math.min(1 + this.nights, this.story.days.length - 1)].date}T12:00` };
    }
    setNights(nights) {
        this.nights = nights;
        this.ribbon.update(this.stayStory());
        this.el.querySelector("[data-out=leave]").textContent = this.el.querySelector(`b[data-count="${nights}"]`).dataset.leave;
    }
}
registry.category("public.interactions").add("hotel_website.scene", HotelScene);

/** 16 hex digits from a text, always the same ones: the key of the preview lantern. Not a secret, only a picture. */
function lanternKey(text) {
    let [a, b] = [0xdeadbeef, 0x41c6ce57];
    for (const sign of text.trim().toLowerCase()) {
        a = Math.imul(a ^ sign.codePointAt(0), 2654435761);
        b = Math.imul(b ^ sign.codePointAt(0), 1597334677);
    }
    a = Math.imul(a ^ (a >>> 16), 2246822507) ^ Math.imul(b ^ (b >>> 13), 3266489909);
    b = Math.imul(b ^ (b >>> 16), 2246822507) ^ Math.imul(a ^ (a >>> 13), 3266489909);
    return [a, b].map((part) => (part >>> 0).toString(16).padStart(8, "0")).join("");
}

/**
 * /your-stay: one example stay. The sky behind it follows the scroll from the day before arrival to the last evening, with the real
 * sun and moon of those dates. The visitor's lantern hangs large in the first and the last chapter, and in between over the phone,
 * which shows the scene of the chapter being read. On small screens the scenes stay under their text.
 */
export class YourStay extends Interaction {
    static selector = ".hw-ys";
    dynamicContent = {
        _root: { "t-att-class": () => ({ "is-live": true, "is-first": this.chapter === this.chapters[0], "is-phone": this.isPhone, "is-lit": this.isLit }) },
        _document: { "t-on-hotel-sky": (ev) => this.setOpening(ev.detail) || this.follow() },
        ".hw-ys__name input": { "t-on-input": this.debounced(this.onName, 350) },
        ".hw-ys__line a": { "t-att-aria-current": (el) => (el.hash === `#${this.chapter.id}` ? "step" : null) },
    };

    setup() {
        this.story = JSON.parse(this.el.dataset.story);
        this.chapters = [...this.el.querySelectorAll(".hw-ys__chapter")];
        this.chapter = this.chapters[0];
        this.scenes = this.chapters.map((chapter) => chapter.querySelector(".hw-scene"));
        this.slot = this.el.querySelector(".hw-phone__slot");
        this.stage = this.el.querySelector(".hw-ys__stage");
        this.wide = window.matchMedia("(min-width: 992px)");
        this.isLit = true;
        this.isPhone = false;
        this.clock = words({ weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
    }
    start() {
        this.times = this.chapters.map((chapter) => chapter.dataset.at && ms(chapter.dataset.at));
        this.setOpening(document.documentElement.dataset.sky);
        const line = this.el.querySelector(".hw-ys__ribbon");
        const ribbon = skyRibbon(line, { ...this.story, moments: [] }, { height: 46, compact: true, dayWidth: 1 });
        const [start, end] = edges(this.story);
        this.el.querySelectorAll(".hw-ys__line a").forEach((link, index) => {
            link.style.left = `${((ms(this.story.moments[index].at) - start) / (end - start)) * 100}%`;
        });
        this.place();
        this.addListener(this.wide, "change", this.place);
        const follow = this.throttled(this.follow);
        this.addListener(document, "scroll", follow, { capture: true, passive: true });
        this.addListener(window, "resize", follow);
        this.registerCleanup(() => {
            ribbon.destroy();
            line.replaceChildren();
            this.scenes.forEach((scene, index) => scene && this.chapters[index].append(scene));
        });
        this.name("");
    }

    /** The first screen opens under the sky chosen in the header: before dawn, or in the morning. */
    setOpening(sky) {
        this.times[0] = this.times[1] - (sky === "day" ? 1 : 5) * HOUR;
    }

    /** Wide: the scenes are on the phone. Narrow: each one is under its text. */
    place() {
        this.scenes.forEach((scene, index) => scene && (this.wide.matches && this.slot ? this.slot : this.chapters[index]).append(scene));
        this.follow();
    }

    follow() {
        const middle = innerHeight * 0.55;
        const places = this.chapters.map((chapter) => chapter.getBoundingClientRect());
        const centres = places.map(({ top, height }) => top + height / 2);
        // Narrow: the lantern belongs to the first and the last screen and passes by with them
        const [first, last] = [places[0].top, places.at(-1).top];
        this.stage.style.setProperty("--lift", `${Math.abs(first) < Math.abs(last) ? Math.min(first, 0) : Math.max(last, 0)}px`);
        const next = centres.findIndex((centre) => centre > middle);
        const [a, b] = next < 0 ? [centres.length - 1, centres.length - 1] : [Math.max(next - 1, 0), next];
        const between = a === b ? 0 : clamp((middle - centres[a]) / (centres[b] - centres[a]));
        const index = between > 0.5 ? b : a;
        this.chapter = this.chapters[index];
        // The hours stand still while a chapter is read and run between two chapters
        this.paint(this.times[a] + (this.times[b] - this.times[a]) * smooth(between, 0.12, 0.88));
        const label = this.story.moments.find((moment) => moment.key === this.chapter.id)?.label;
        this.el.querySelector("[data-out=chapter]").textContent = label || "";
        this.isPhone = Boolean(this.scenes[index]);
        for (const scene of this.scenes) {
            scene?.classList.toggle("is-now", scene === this.scenes[index]);
        }
        this.updateContent();
    }

    paint(time) {
        if (time === this.time) {
            return;
        }
        this.time = time;
        const { story } = this;
        const height = sunHeight(story, time);
        const [top, middle, low] = skyColours(story, time);
        const [start, end] = edges(story);
        const { style } = this.stage;
        style.setProperty("--sky-1", top);
        style.setProperty("--sky-2", middle);
        style.setProperty("--sky-3", low);
        style.setProperty("--night", smooth(-height, 0.05, 0.5).toFixed(3));
        style.setProperty("--now", ((time - start) / (end - start)).toFixed(5));
        // Sun and moon cross the sky from left to right, on wide screens in the gap between the text and the phone
        const hour = (time / HOUR) % 24;
        const [sun, moon] = [(hour - 6) / 12, ((hour + 6) % 24) / 12];
        const [left, room, deep] = this.wide.matches ? [0.5, 0.18, 0.46] : [0.12, 0.76, 0.22];
        const at = (part, lift) => `translate(${(left + clamp(part) * room) * this.stage.clientWidth}px, ${(deep - lift * (deep - 0.16)) * innerHeight}px)`;
        style.setProperty("--light", smooth(height, -0.15, 0.1).toFixed(3));
        this.el.querySelector(".hw-ys__sun").style.transform = at(sun, height);
        const disc = this.el.querySelector(".hw-ys__moon");
        disc.style.transform = at(moon, -height);
        const evening = new Date(time - 12 * HOUR).toISOString().slice(0, 10);
        const day = story.days.find((day) => day.date === evening) || story.days[0];
        disc.lastElementChild.setAttribute("d", moonPath(day.moon, day.waxing, 40));
        this.el.querySelector(".hw-ys__dock [data-out=clock]").textContent = this.clock.format(new Date(time));
        const hello = this.el.querySelector("[data-out=hello]");
        if (hello) {
            hello.textContent = hour < 5 || hour >= 17 ? _t("Good evening") : hour < 12 ? _t("Good morning") : _t("Good afternoon");
        }
    }

    // ---------------------------------------------------------------- the lantern
    onName(ev) {
        this.name(ev.target.value);
    }
    /** What is typed stays here: only the key made from it goes out, for the picture and the lantern's name. */
    async name(typed) {
        const name = typed.trim();
        const example = this.el.querySelector(".hw-ys__name input").placeholder;
        const key = name ? lanternKey(name) : this.el.dataset.lantern;
        const request = (this.request = {});
        for (const guest of this.el.querySelectorAll("[data-guest]")) {
            guest.textContent = name || example;
        }
        this.isLit = false;
        this.updateContent();
        const picture = new Image();
        picture.src = `/hotel/lantern/${key}.svg`;
        const [label] = await this.waitFor(Promise.all([
            rpc("/your-stay/lantern", { key }).catch(() => ""),
            picture.decode().catch(() => {}),
            new Promise((done) => setTimeout(done, calm() ? 0 : 420)),
        ]));
        if (request !== this.request) {
            return;
        }
        this.el.querySelector(".hw-ys__lantern img").src = picture.src;
        this.el.querySelector("[data-out=lantern]").textContent = label;
        this.isLit = true;
        this.updateContent();
    }
}
registry.category("public.interactions").add("hotel_website.your_stay", YourStay);
