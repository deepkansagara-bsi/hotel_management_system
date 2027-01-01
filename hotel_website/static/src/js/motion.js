import { Interaction } from "@web/public/interaction";
import { _t } from "@web/core/l10n/translation";
import { browser } from "@web/core/browser/browser";
import { registry } from "@web/core/registry";
import { rpc } from "@web/core/network/rpc";
import { ideas, readHotel, understand } from "./concierge";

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

const Listener = window.SpeechRecognition || window.webkitSpeechRecognition;
const STAY = 7000; // the guide at a stop, and at each of its closer looks (ms)
const LOOK = 5000;

/**
 * Home page: the hero is one screen until the visitor takes the tour (button or /#tour, /#tour=3 for a stop). Then scrolling
 * walks through the hotel in live 3D (lib/hotel3d/tour.js), one stop per place and room type; the scene says in ``state`` where
 * the visitor is, and the page around it follows. At the restaurant and the bar the menu opens and what is picked is served in
 * the scene. Tools: a concierge for typed or spoken wishes (concierge.js), a guide who walks ahead, a map, sound, the lights and
 * a postcard. Without WebGL, with data saver or reduced motion the same stops are a strip of pictures. "Leave the tour" and
 * Escape close it.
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
                "is-playing": this.state.playing,
                "is-mirrored": this.state.mirror && !this.dish,
                "is-learning": this.state.lesson > 0,
                "is-bravo": this.state.lesson === 0,
                "is-served": Boolean(this.dish),
                "is-asking": this.isAsking,
                "is-listening": Boolean(this.ear),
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
        ".hw-map .hw-map__close": { "t-on-click": this.closeMap },
        ".hw-stop__menu": { "t-att-aria-expanded": () => String(this.isMenuOpen), "t-on-click": () => (this.isMenuOpen = !this.isMenuOpen) },
        ".hw-menu": { "t-att-class": (el) => ({ "is-on": this.isMenuOpen && this.state.resting && !this.state.walking && Number(el.dataset.stop) === this.state.stop }) },
        ".hw-menu .hw-map__close": { "t-on-click": () => (this.isMenuOpen = false) },
        ".hw-menu__tabs button": { "t-att-aria-pressed": (el) => String(this.partOf(el) === this.part), "t-on-click": (ev) => (this.part = this.partOf(ev.currentTarget)) },
        ".hw-menu ul": { "t-att-hidden": (el) => el.parentElement.querySelectorAll("ul")[this.part] !== el },
        "[data-dish]": { "t-att-aria-pressed": (el) => String(el === this.dish), "t-on-click": (ev) => (ev.currentTarget === this.dish ? this.press("") : this.serve(ev.currentTarget)) },
        ".hw-served strong": { "t-out": () => this.dish?.dataset.dish || "" },
        ".hw-served span": { "t-out": () => this.dish?.querySelector("b").textContent || "" },
        ".hw-served [data-turn]": { "t-on-click": (ev) => this.serveNext(Number(ev.currentTarget.dataset.turn)) },
        ".hw-served__back": { "t-on-click": () => this.press("") },
        ".hw-tour__ask": { "t-att-aria-expanded": () => String(this.isAsking), "t-on-click": () => this.openAsk(!this.isAsking) },
        ".hw-ask form": { "t-on-submit.prevent": () => this.ask(this.wish.value) },
        ".hw-ask__voice": { "t-att-hidden": () => !Listener, "t-att-aria-pressed": () => String(Boolean(this.ear)), "t-on-click": this.listen },
        ".hw-ask__answer": { "t-att-hidden": () => !this.reply, "t-att-class": () => ({ "is-looking": Boolean(this.reply?.looking) }) },
        ".hw-ask__answer p": { "t-out": () => this.reply?.say || "" },
        ".hw-ask__answer a": { "t-att-hidden": () => !this.reply?.more, "t-att-href": () => this.reply?.more?.url || "#", "t-out": () => this.reply?.more?.label || "" },
        ".hw-ask__ideas button": { "t-out": (el) => ideas(this.hotel, this.state.stop, document.documentElement.dataset.sky)[[...el.parentElement.children].indexOf(el)] || "", "t-on-click": (ev) => this.ask(ev.currentTarget.textContent) },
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
        this.wish = this.el.querySelector(".hw-ask input");
        this.hotel = readHotel(this.el);
        this.reset();
    }
    reset() {
        this.state = { stop: 0 }; // see onState in tour.js
        this.at = 0;
        this.view = this.greeting = "";
        this.dish = null; // the button of what stands on the table
        this.part = 0; // of the menu
        this.reply = this.errand = this.ear = null; // the concierge: the last answer, what to do on arrival, the open microphone
        this.isAsking = window.innerWidth >= 992;
        this.isOpen = this.isLive = this.isGuided = this.isStaying = this.isMapOpen = this.isMenuOpen = this.isSlow = false;
    }
    start() {
        this.el.style.setProperty("--hw-stops", this.cards.length);
        // whichever element the theme scrolls, but not the lists inside the tour
        this.addListener(document, "scroll", (ev) => this.el.contains(ev.target) || this.follow(), { capture: true, passive: true });
        for (const type of ["wheel", "touchmove", "keydown"]) {
            this.addListener(window, type, this.onInput, { passive: true });
        }
        this.registerCleanup(() => this.shut());
        this.openFromLink();
    }

    openFromLink() {
        const [name, stop] = window.location.hash.split("="); // #tour, or #tour=3 for the restaurant
        if (name === "#tour") {
            this.open();
            if (stop) {
                this.goTo(Number(stop) || 0);
            }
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
        this.hush();
        this.unload();
        this.reset();
    }
    close() {
        this.shut();
        this.updateContent();
        if (window.location.hash.startsWith("#tour")) {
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
            this.isMenuOpen = window.innerWidth >= 992; // on a phone the card has a button for it
            this.part = 0;
            this.reply = this.errand && this.reply;
        }
        if (this.errand && state.resting && !state.walking && state.stop === this.errand.stop) {
            const { run } = this.errand;
            this.errand = null;
            this.waitForTimeout(run, 0);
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
        const { view } = ev.currentTarget.dataset;
        if (view === "piano" && !this.tour.sound.on) {
            this.setSound(true);
        }
        this.press(view === this.view ? "" : view);
    }
    press(view) {
        if (view !== this.view) {
            this.view = view;
            this.dish = null;
            this.tour?.look(view);
        }
    }

    // ---------------------------------------------------------------- the menu
    partOf(tab) {
        return [...tab.parentElement.children].indexOf(tab);
    }
    /** The dish or drink of this button of the menu, in 3D before the visitor. */
    serve(button) {
        this.dish = button;
        this.view = "menu";
        this.isMenuOpen &&= window.innerWidth >= 992; // on a phone the sheet would hide the dish
        this.tour?.serve(button.dataset.dish);
        button.scrollIntoView({ block: "nearest", behavior: "smooth" });
    }
    serveNext(by) {
        const dishes = [...this.dish.closest("ul").querySelectorAll("[data-dish]")];
        this.serve(dishes.at((dishes.indexOf(this.dish) + by) % dishes.length));
    }
    onKey(ev) {
        if (ev.key !== "Escape" || !this.isOpen) {
            return;
        }
        if (this.isMapOpen) {
            this.closeMap();
        } else if (ev.target === this.wish) {
            this.hush();
            this.wish.blur();
        } else if (this.view) {
            this.press(""); // first step back from the closer look
        } else if (!ev.target.closest("header, .modal, .offcanvas") && this.el.getBoundingClientRect().bottom > window.innerHeight / 2) {
            this.close();
        }
    }

    // ---------------------------------------------------------------- the concierge
    openAsk(on) {
        this.isAsking = on;
        if (on) {
            this.updateContent();
            this.wish.focus({ preventScroll: true });
        } else {
            this.hush();
        }
    }
    /** Answers in words (aloud as well when it was asked ``aloud``) and does what was asked, once the visitor is there. */
    async ask(text, aloud = false) {
        if (!text.trim()) {
            return;
        }
        this.hush();
        let todo = understand(text, this.hotel, this.state.stop);
        if (todo.ask) {
            // the hotel's answers and the guest's own stay live on the server
            this.reply = { say: _t("Looking it up…"), looking: true };
            this.updateContent();
            const told = await this.waitFor(rpc("/hotel/ask", { text, quiet: !todo.unknown }).catch(() => null));
            if (told?.known && !todo.link) {
                todo = { say: told.text, more: told.more };
            } else if (told?.more?.url?.startsWith("/book?")) {
                todo.more = told.more;
            }
        }
        if (todo.close) {
            this.close();
            return;
        }
        this.wish.value = "";
        this.wish.placeholder = text;
        this.reply = todo;
        this.guide(false);
        if (window.innerWidth < 992) {
            this.wish.blur(); // the keyboard of the phone makes room
        }
        if (aloud && window.speechSynthesis) {
            speechSynthesis.speak(Object.assign(new SpeechSynthesisUtterance(todo.say), { lang: document.documentElement.lang }));
        }
        if (todo.tool) {
            ({ guide: () => this.guide(true), map: () => this.openMap(true), photo: () => this.takePhoto() })[todo.tool]();
        } else if (todo.sky && todo.sky !== document.documentElement.dataset.sky) {
            document.querySelector(".hw-sky button").click();
        } else if ("sound" in todo) {
            this.setSound(todo.sound);
        } else if (todo.stop !== undefined) {
            this.errand = { stop: todo.stop, run: () => this.fulfil(todo) };
            if (todo.stop !== this.state.stop || !this.state.resting || this.state.walking) {
                this.goTo(todo.stop);
            } else {
                this.onState(this.state);
            }
        }
        this.updateContent();
        this.el.querySelector(".hw-ask__answer").animate({ opacity: [0, 1], filter: ["blur(10px)", "none"], transform: ["translateY(.6rem)", "none"] }, { duration: 700, easing: "cubic-bezier(.2, .8, .2, 1)" });
    }
    /** The visitor has arrived: the closer look, the dish, the piano or the lights that were asked for. */
    fulfil({ view, use, dish, menu, lights }) {
        if (dish) {
            this.part = [...dish.button.closest(".hw-menu").querySelectorAll("ul")].indexOf(dish.button.closest("ul"));
            this.serve(dish.button);
        } else {
            this.press(view || "");
        }
        if (menu) {
            this.isMenuOpen = true;
        }
        if (use) {
            this.setSound(true);
            this.waitForTimeout(() => this.view === view && this.tour?.use(use), 2600); // once the visitor sits at the keys
        }
        if (lights !== undefined && lights !== (this.state.lights !== false)) {
            this.tour.use("lights");
        }
        this.updateContent();
    }
    /** Opens the microphone, or closes it. The words appear while they are spoken. */
    listen() {
        if (this.ear) {
            this.hush();
            return;
        }
        this.hush();
        const ear = (this.ear = Object.assign(new Listener(), { lang: document.documentElement.lang || "en", interimResults: true }));
        ear.onresult = ({ results }) => {
            this.wish.value = results[0][0].transcript;
            if (results[0].isFinal && this.ear === ear) {
                this.ask(this.wish.value, true);
            }
        };
        ear.onerror = ({ error }) => {
            if (this.ear === ear && error !== "aborted") {
                this.reply = { say: error === "not-allowed" ? _t("The microphone is closed to this page. Type it instead.") : _t("I did not hear you. Try again, or type it.") };
            }
        };
        ear.onend = () => {
            if (this.ear === ear) {
                this.ear = null;
                this.updateContent();
            }
        };
        ear.start();
    }
    hush() {
        const { ear } = this;
        this.ear = null;
        ear?.abort();
        window.speechSynthesis?.cancel();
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
        const views = [...(this.cards[stop - 1]?.querySelectorAll("[data-view]") || []), ...[...this.el.querySelectorAll(`.hw-menu[data-stop="${stop}"] ul:first-of-type [data-dish]`)].slice(0, 2)];
        this.el.style.setProperty("--hw-stay", `${STAY + views.length * LOOK}ms`);
        const next = () => {
            if (views.length) {
                const button = views.shift();
                button.dataset.dish ? this.serve(button) : this.press(button.dataset.view);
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
        const isTool = ev.target.closest?.(".hw-tour__tools, .hw-ask");
        if (["wheel", "touchmove"].includes(ev.type)) {
            this.errand = null; // the visitor has changed their mind
        }
        if (this.isGuided && !isTool && (ev.type !== "click" || ev.target.closest(".hw-tour__dock, .hw-stop, .hw-spot, .hw-menu, .hw-served"))) {
            this.guide(false);
        }
    }

    onUse(ev) {
        const { use } = ev.currentTarget.dataset;
        if (["bell", "lesson", "music"].includes(use) && !this.tour.sound.on) {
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
