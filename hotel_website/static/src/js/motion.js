import { Interaction } from "@web/public/interaction";
import { _t } from "@web/core/l10n/translation";
import { browser } from "@web/core/browser/browser";
import { registry } from "@web/core/registry";

const calm = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const clamp = (value, low = 0, high = 1) => Math.min(Math.max(value, low), high);
const can3D = () => {
    if (calm() || navigator.connection?.saveData) {
        return false;
    }
    const gl = document.createElement("canvas").getContext("webgl2");
    gl?.getExtension("WEBGL_lose_context")?.loseContext();
    return Boolean(gl);
};

const STAY = 7000; // the guide at a stop, and at each of its closer looks (ms)
const LOOK = 5000;

/**
 * Home page: the hero is one screen until the visitor takes the tour (button or /#tour). Then scrolling walks through the hotel
 * in live 3D (lib/hotel3d/tour.js), one stop per place and room type; the scene says in ``state`` where the visitor is, and the
 * page around it follows. Tools: a guide who walks ahead, a map, sound, the lights and a postcard. Without WebGL, with data
 * saver or reduced motion the same stops are a strip of pictures. "Leave the tour" and Escape close it.
 */
export class HotelTour extends Interaction {
    static selector = ".hw-tour";
    dynamicContent = {
        _root: {
            "t-att-class": () => ({
                "is-open": this.isOpen,
                "is-live": this.isLive,
                "is-ready": Boolean(this.tour),
                "is-titled": this.greeting === "title",
                "is-hinted": this.greeting === "hint",
                "is-mapped": this.isMapOpen,
                "is-staying": this.isStaying,
            }),
            "t-on-click": this.onInput,
        },
        ".hw-stop": { "t-att-class": (el) => ({ "is-on": this.state.resting && !this.state.walking && this.cards.indexOf(el) + 1 === this.state.stop }) },
        ".hw-stop [data-view]": { "t-att-aria-pressed": (el) => String(el.dataset.view === this.view) },
        ".hw-tour__dock [role=group] button": {
            "t-att-aria-current": (el) => String(this.docks.indexOf(el) === this.state.stop),
            "t-on-click": (ev) => this.goTo(this.docks.indexOf(ev.currentTarget)),
        },
        ".hw-tour__step": { "t-on-click": (ev) => this.goTo(this.state.stop + Number(ev.currentTarget.dataset.step)) },
        ".hw-tour__enter": { "t-att-hidden": () => false, "t-att-aria-expanded": () => String(this.isOpen), "t-on-click": this.open },
        ".hw-tour__leave": { "t-on-click": this.close },
        ".hw-tour__guide": { "t-att-aria-pressed": () => String(this.isGuided), "t-on-click": () => this.guide(!this.isGuided) },
        ".hw-tour__map": { "t-att-aria-expanded": () => String(this.isMapOpen), "t-on-click": () => this.openMap(!this.isMapOpen) },
        ".hw-tour__sound": { "t-att-aria-pressed": () => String(Boolean(this.tour?.sound.on)), "t-on-click": () => this.setSound(!this.tour.sound.on) },
        ".hw-tour__lights": { "t-att-hidden": () => !this.isUpstairs() || !(this.state.resting || this.state.walking), "t-att-aria-pressed": () => String(this.state.lights !== false) },
        ".hw-tour__photo": { "t-on-click": this.takePhoto },
        ".hw-tour__skip": { "t-att-hidden": () => !this.isSlow, "t-on-click": () => this.tour.skip() },
        ".hw-tour__back": { "t-att-hidden": () => !this.state.walking, "t-on-click": () => this.goTo(this.state.stop) },
        ".hw-map__close": { "t-on-click": this.closeMap },
        ".hw-map figure": { "t-on-click": this.onMap },
        "[data-view]": { "t-on-click": this.onView },
        "[data-use]": { "t-on-click": this.onUse },
        // The label at the lift leads to the lift, and from there upstairs
        "[data-go]": { "t-on-click": (ev) => this.goTo(Number(ev.currentTarget.dataset.go) + (Number(ev.currentTarget.dataset.go) === this.state.stop)) },
        _window: { "t-on-hashchange": this.openFromLink },
        _document: { "t-on-keydown": this.onKey, "t-on-hotel-sky": (ev) => this.tour?.sky(ev.detail) },
    };

    setup() {
        this.cards = [...this.el.querySelectorAll(".hw-stop")];
        this.docks = [...this.el.querySelectorAll(".hw-tour__dock [role=group] button")];
        this.canvas = this.el.querySelector("canvas");
        this.enterButton = this.el.querySelector(".hw-tour__enter");
        this.status = this.el.querySelector(".hw-tour__status");
        this.plate = this.el.querySelector(".hw-map figure");
        this.reset();
    }
    reset() {
        this.state = { stop: 0 }; // {stop, resting, walking, area, lights}
        this.at = 0;
        this.view = this.greeting = "";
        this.isOpen = this.isLive = this.isGuided = this.isStaying = this.isMapOpen = this.isSlow = false;
    }
    start() {
        this.el.style.setProperty("--hw-stops", this.cards.length);
        this.addListener(document, "scroll", () => this.follow(), { capture: true, passive: true });
        for (const type of ["wheel", "touchmove", "keydown"]) {
            this.addListener(window, type, this.onInput, { passive: true });
        }
        this.registerCleanup(() => this.shut());
        this.openFromLink();
    }

    openFromLink() {
        if (window.location.hash === "#tour") {
            this.open();
        }
    }
    open() {
        if (this.isOpen) {
            return;
        }
        this.isOpen = true;
        this.isLive = can3D();
        this.updateContent();
        this.el.scrollIntoView({ behavior: "instant", block: "start" });
        this.el.querySelector(".hw-tour__leave").focus({ preventScroll: true });
        this.status.textContent = this.isLive
            ? _t("Tour open. Scroll to walk through the hotel, press Escape to leave.")
            : _t("Tour open with pictures of each place, press Escape to leave.");
        if (!this.isLive) {
            return;
        }
        this.greeting = "title";
        this.canvas.tabIndex = 0;
        // The 3D scene takes the graphics memory only while the visitor is near
        this.observer = new IntersectionObserver(([entry]) => (entry.isIntersecting ? this.waitForTimeout(() => this.load(), 250) : this.unload()), { rootMargin: "60%" });
        this.observer.observe(this.el);
        this.follow();
    }
    /** Back to the one-screen hero. */
    shut() {
        this.observer?.disconnect();
        this.unload();
        this.reset();
    }
    close() {
        this.shut();
        this.updateContent();
        if (window.location.hash === "#tour") {
            history.replaceState(history.state, "", window.location.pathname + window.location.search);
        }
        this.el.scrollIntoView({ behavior: "instant", block: "start" });
        this.enterButton.focus({ preventScroll: true });
        this.status.textContent = _t("Tour closed.");
    }

    async load() {
        if (this.loading || !this.isOpen || this.isDestroyed) {
            return;
        }
        const turn = (this.loading = Symbol());
        const canvas = this.canvas.cloneNode(); // a canvas cannot get a second WebGL context after the first is freed
        this.canvas.replaceWith(canvas);
        this.canvas = canvas;
        try {
            const { createTour } = await import(`${this.el.dataset.scenes}tour.js`);
            const tour = await createTour(canvas, {
                name: this.el.dataset.hotel,
                place: this.el.dataset.place,
                floors: Number(this.el.dataset.floors),
                sky: document.documentElement.dataset.sky,
                rooms: this.cards.filter((card) => card.dataset.bed).map(({ dataset }) => ({ bed: dataset.bed, size: Number(dataset.size) })),
                spots: [...this.el.querySelectorAll(".hw-spot")].map((el) => ({ el, stop: el.dataset.stop === "room" ? null : el.dataset.stop.split(" ").map(Number), anchor: el.dataset.anchor })),
                says: [...this.el.querySelectorAll(".hw-say")].map((el) => ({ el, role: el.dataset.role })),
                onFade: (dark) => canvas.style.setProperty("--hw-dark", dark.toFixed(3)),
                onState: (state) => this.onState(state),
            });
            if (this.loading !== turn) {
                tour.dispose();
                return;
            }
            this.tour = tour;
            if (browser.localStorage.getItem("hotel_sound") && navigator.userActivation?.hasBeenActive !== false) {
                tour.sound.toggle(true); // browsers allow it only after a click, which opened the tour
            }
            this.follow();
            this.track();
            this.waitForTimeout(() => this.greeting === "title" && this.greet(""), 7000); // before the glide over the water ends
        } catch (error) {
            console.warn("The 3D tour could not start, pictures stay in place.", error);
            this.greet("");
        }
        this.updateContent();
    }
    unload() {
        this.loading = null;
        clearTimeout(this.turn);
        clearTimeout(this.slow);
        cancelAnimationFrame(this.frame);
        this.tour?.dispose();
        this.tour = this.plan = null;
    }

    // ---------------------------------------------------------------- where the visitor is
    /** The page was scrolled: the scene sets off for the next stop. Until it is there, the pictures follow the page. */
    follow() {
        if (!this.isLive) {
            return;
        }
        const at = clamp(-this.el.getBoundingClientRect().top / (this.el.offsetHeight - window.innerHeight)) * this.cards.length;
        if (Math.abs(at - this.at) > 0.04) {
            this.at = at;
            this.press("");
            this.greet("");
            this.knowsHow = true;
        }
        if (this.tour) {
            this.tour.go(at);
        } else {
            this.onState({ stop: Math.round(at), resting: Math.abs(at - Math.round(at)) < 0.36 });
        }
    }
    onState(state) {
        const was = this.state;
        this.state = state;
        if (state.stop !== was.stop) {
            const button = this.docks[state.stop];
            const bar = button.parentElement;
            bar.scrollTo({ left: button.offsetLeft - (bar.clientWidth - button.offsetWidth) / 2, behavior: "smooth" });
            this.status.textContent = button.textContent;
        }
        if (this.tour && (state.stop !== was.stop || state.resting !== was.resting || state.walking !== was.walking || !was.area)) {
            if (state.walking) {
                this.isGuided = false;
                this.knowsHow = true;
            }
            if (state.walking || state.resting) {
                this.greet(this.knowsHow || this.isGuided || state.stop ? "" : "hint");
            }
            clearTimeout(this.slow);
            this.isSlow = false;
            if (!state.walking && !state.resting) {
                this.slow = this.waitForTimeout(() => (this.isSlow = true), 1500);
            }
            this.stay();
        }
        this.updateContent();
    }
    /** "title": the hotel's name over the glide across the water. "hint": how to get around, until the first step. */
    greet(part) {
        this.greeting = part;
        this.updateContent();
    }
    isUpstairs() {
        return Boolean(this.state.area) && this.state.area !== "house";
    }
    goTo(stop) {
        const goal = clamp(stop, 0, this.cards.length);
        const mark = document.createElement("span"); // scrolls whichever element the theme scrolls
        mark.style.cssText = `position:absolute;top:${(goal / this.cards.length) * (this.el.offsetHeight - window.innerHeight)}px`;
        this.el.append(mark);
        mark.scrollIntoView({ behavior: Math.abs(goal - this.state.stop) > 1 ? "instant" : "smooth", block: "start" });
        mark.remove();
        if (this.state.walking) {
            this.tour.rejoin();
        }
    }
    /** A closer look inside the stop; pressing the same button again steps back. */
    onView(ev) {
        this.press(ev.currentTarget.dataset.view === this.view ? "" : ev.currentTarget.dataset.view);
    }
    press(view) {
        if (view !== this.view) {
            this.view = view;
            this.tour?.look(view);
        }
    }
    onKey(ev) {
        if (ev.key !== "Escape" || !this.isOpen) {
            return;
        }
        if (this.isMapOpen) {
            this.closeMap();
        } else if (this.view) {
            this.press(""); // first step back from the closer look
        } else if (!ev.target.closest("header, .modal, .offcanvas") && this.el.getBoundingClientRect().bottom > window.innerHeight / 2) {
            this.close();
        }
    }

    // ---------------------------------------------------------------- tools
    /** The guide shows every stop and its closer looks, then walks on to the next. Whoever takes a step of their own takes over. */
    guide(on) {
        this.isGuided = on;
        if (on) {
            this.press("");
            this.greet("");
            if (this.state.walking) {
                this.tour.rejoin();
            } else if (this.state.stop === this.cards.length) {
                this.goTo(0);
            }
        }
        this.stay();
    }
    stay() {
        clearTimeout(this.turn);
        const { stop, resting, walking } = this.state;
        this.isStaying = Boolean(this.isGuided && resting && !walking);
        if (!this.isStaying) {
            return;
        }
        const views = [...(this.cards[stop - 1]?.querySelectorAll("[data-view]") || [])].map((button) => button.dataset.view);
        this.el.style.setProperty("--hw-stay", `${STAY + views.length * LOOK}ms`);
        const next = () => {
            if (views.length) {
                this.press(views.shift());
                this.turn = this.waitForTimeout(next, LOOK);
            } else if (stop === this.cards.length) {
                this.press("");
                this.guide(false);
            } else {
                this.goTo(stop + 1);
            }
        };
        this.turn = this.waitForTimeout(next, STAY);
    }
    onInput(ev) {
        const isTool = ev.target.closest?.(".hw-tour__tools");
        if (this.isGuided && !isTool && (ev.type !== "click" || ev.target.closest(".hw-tour__dock, .hw-stop, .hw-spot"))) {
            this.guide(false);
        }
    }

    onUse(ev) {
        const { use } = ev.currentTarget.dataset;
        if (use !== "lights" && !this.tour.sound.on) {
            this.setSound(true);
        }
        this.tour.use(use);
    }
    setSound(on) {
        browser.localStorage.setItem("hotel_sound", on ? "on" : "");
        this.tour.sound.toggle(on);
    }

    openMap(on) {
        this.isMapOpen = on;
        cancelAnimationFrame(this.frame);
        if (on) {
            this.waitForTimeout(() => this.track(), this.plan ? 0 : 450); // the first plan is drawn once the panel has opened
        }
    }
    closeMap() {
        this.openMap(false);
        this.el.querySelector(".hw-tour__map").focus({ preventScroll: true });
    }
    /** Every frame while the map is open: the plan of the place, and the visitor on it. */
    track() {
        cancelAnimationFrame(this.frame);
        if (!this.isMapOpen || !this.tour) {
            return;
        }
        this.frame = requestAnimationFrame(() => this.track());
        const { area, resting, walking, stop } = this.state;
        if (area !== this.plan?.area && (resting || walking)) {
            const plan = this.tour.plan();
            if (plan) {
                this.plan = { ...plan, area };
                this.plate.querySelector("canvas")?.remove();
                this.plate.prepend(plan.picture);
                this.plate.classList.toggle("is-house", !this.isUpstairs());
                this.plate.closest("section").querySelector("h2").textContent = this.isUpstairs() ? this.docks[stop].textContent : this.el.dataset.hotel;
                this.plate.querySelectorAll("button").forEach((name) => this.pin(name, name.dataset));
            }
        }
        const me = this.plate.querySelector(".hw-map__me");
        me.classList.toggle("is-on", area === this.plan?.area && (resting || walking || !this.isUpstairs())); // not on the way through the corridor
        if (this.plan) {
            const { where } = this.tour;
            this.pin(me, where);
            me.style.rotate = `${-where.yaw}rad`;
        }
    }
    pin(el, { x, z }) {
        const [x0, x1, z0, z1] = this.plan.box;
        el.style.left = `${((x - x0) / (x1 - x0)) * 100}%`;
        el.style.top = `${((z - z0) / (z1 - z0)) * 100}%`;
    }
    onMap(ev) {
        if (!this.plan) {
            return;
        }
        const name = ev.target.closest("button");
        const { left, top, width, height } = this.plan.picture.getBoundingClientRect();
        const [x0, x1, z0, z1] = this.plan.box;
        this.tour.visit(
            name ? Number(name.dataset.x) : x0 + ((ev.clientX - left) / width) * (x1 - x0),
            name ? Number(name.dataset.z) : z0 + ((ev.clientY - top) / height) * (z1 - z0)
        );
    }

    /** The view as a postcard: cream paper, the hotel's name, and its own icon as the stamp. */
    async takePhoto() {
        const { hotel, place } = this.el.dataset;
        const spot = this.state.walking && !this.isUpstairs() ? place || hotel : this.docks[this.state.stop].textContent;
        const [picture, stamp] = [new Image(), new Image()];
        picture.src = this.tour.stage.still("image/jpeg", 0.92);
        stamp.src = document.querySelector("link[rel~=icon]")?.href || "";
        const [, stamped] = await this.waitFor(Promise.allSettled([picture.decode(), stamp.decode()]));
        this.canvas.animate({ filter: ["brightness(4)", "none"] }, { duration: 700, easing: "ease-out" });
        const { width, height } = picture;
        const edge = Math.round(Math.min(width, height) * 0.045);
        const foot = edge * 3.4;
        const card = Object.assign(document.createElement("canvas"), { width: width + edge * 2, height: height + edge + foot });
        const pen = card.getContext("2d");
        pen.fillStyle = "#fbf6ec";
        pen.fillRect(0, 0, card.width, card.height);
        pen.drawImage(picture, edge, edge);
        const middle = edge + height + foot / 2;
        const room = width - edge * 3;
        pen.fillStyle = "#1a1038";
        pen.font = `600 ${edge * 1.05}px 'Space Grotesk', sans-serif`;
        pen.fillText(hotel, edge, middle, room);
        pen.globalAlpha = 0.65;
        pen.font = `500 ${edge * 0.6}px 'Space Grotesk', sans-serif`;
        pen.fillText([...new Set([spot, place])].filter(Boolean).join(", "), edge, middle + edge * 0.95, room);
        pen.globalAlpha = 1;
        if (stamped.status === "fulfilled") {
            pen.drawImage(stamp, edge + width - edge * 2.1, middle - edge * 1.05, edge * 2.1, edge * 2.1);
        }
        const file = await this.waitFor(new Promise((done) => card.toBlob(done, "image/jpeg", 0.92)));
        const href = URL.createObjectURL(file);
        Object.assign(document.createElement("a"), { href, download: `${hotel} - ${spot}.jpg` }).click();
        const print = Object.assign(new Image(), { src: href, alt: "", className: "hw-tour__print" });
        print.addEventListener("animationend", () => {
            print.remove();
            URL.revokeObjectURL(href);
        });
        this.insert(print, this.canvas.parentElement);
    }
}
registry.category("public.interactions").add("hotel_website.tour", HotelTour);

/** Blocks below the fold rise into place when they are reached. */
export class HotelRise extends Interaction {
    static selector = ".hw-rise";

    start() {
        if (calm() || this.el.getBoundingClientRect().top < window.innerHeight) {
            return;
        }
        this.el.classList.add("is-waiting");
        const observer = new IntersectionObserver(([entry]) => {
            if (entry.isIntersecting) {
                this.el.classList.remove("is-waiting");
                observer.disconnect();
            }
        }, { rootMargin: "0px 0px -8% 0px" });
        observer.observe(this.el);
        this.registerCleanup(() => {
            observer.disconnect();
            this.el.classList.remove("is-waiting");
        });
    }
}
registry.category("public.interactions").add("hotel_website.rise", HotelRise);
