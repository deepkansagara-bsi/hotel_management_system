import { Interaction } from "@web/public/interaction";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";

/**
 * Home page: a guest's stay, step by step. The section is small until the visitor asks for it. Then the picture stays in
 * view and scrolling moves the story forwards and back: the scroll position is the time in the story. Without WebGL, with
 * reduced motion or data saver the same button shows the pictures with their text.
 */
export class HotelJourney extends Interaction {
    static selector = ".hw-journey";
    dynamicContent = {
        _root: {
            "t-att-class": () => ({ "is-open": this.isOpen, "is-live": this.isOpen && this.canPlay, "is-ready": this.film }),
            "t-on-keydown": (ev) => ev.key === "Escape" && this.isOpen && this.close(),
        },
        ".hw-journey__open": { "t-att-aria-expanded": () => String(this.isOpen), "t-on-click": () => this.open() },
        ".hw-journey__close": { "t-on-click": () => this.close() },
        ".hw-journey__wait": { "t-att-hidden": () => !this.isLoading },
        ".hw-journey__rail button": { "t-on-click": (ev) => this.goTo(this.buttons.indexOf(ev.currentTarget)) },
    };

    setup() {
        this.canPlay = !window.matchMedia("(prefers-reduced-motion: reduce)").matches && !navigator.connection?.saveData;
        this.isOpen = false;
        this.steps = [...this.el.querySelectorAll(".hw-step")];
        this.buttons = [...this.el.querySelectorAll(".hw-journey__rail button")];
        this.track = this.el.querySelector(".hw-journey__track");
        this.pin = this.el.querySelector(".hw-journey__pin");
        this.clock = this.el.querySelector(".hw-journey__clock");
    }
    start() {
        const follow = () => this.isOpen && this.film?.seek(this.scrolledTo());
        this.addListener(document, "scroll", follow, { capture: true, passive: true });
        this.addListener(window, "resize", follow);
        // far away: give the memory of the graphics card back; near again: take it up where the page is
        const near = new IntersectionObserver(([entry]) => (entry.isIntersecting ? this.load() : this.unload()), { rootMargin: "150% 0px" });
        near.observe(this.el);
        this.registerCleanup(() => near.disconnect());
        this.registerCleanup(() => this.film?.dispose());
    }

    open() {
        this.isOpen = true;
        this.updateContent();
        this.track.scrollIntoView({ behavior: "instant" });
        this.buttons[0].focus({ preventScroll: true });
        this.load();
    }
    close() {
        this.unload();
        this.isOpen = false;
        this.updateContent();
        this.el.scrollIntoView({ behavior: "instant" });
        this.el.querySelector(".hw-journey__open").focus({ preventScroll: true });
    }

    /** Pixels of scrolling that the whole story takes, and how far into it the page is. */
    span() {
        const top = parseFloat(getComputedStyle(this.pin).top) || 0;
        return { length: this.track.offsetHeight - this.pin.offsetHeight, done: top - this.track.getBoundingClientRect().top, top };
    }
    scrolledTo() {
        const { length, done } = this.span();
        return Math.min(Math.max(done / length, 0), 1) * this.duration;
    }
    goTo(index) {
        if (!this.canPlay) {
            return;
        }
        const { length, done } = this.span();
        const time = (this.chapters?.[index] ?? 0) + 0.8;
        window.scrollBy({ top: (time / this.duration) * length - done, behavior: "instant" });
        this.film?.jump(time);
    }

    async load() {
        if (!this.isOpen || !this.canPlay || this.film || this.isLoading) {
            return;
        }
        this.isLoading = true;
        this.updateContent();
        try {
            const { sign: name, rooms, scenes, ...data } = this.el.dataset;
            const { can3D, createJourney, CHAPTERS, END } = await import(`${scenes}journey.js`);
            this.canPlay = can3D();
            if (this.canPlay && this.isOpen && !this.isDestroyed) {
                this.chapters = CHAPTERS;
                this.duration = END;
                const film = await createJourney(this.el.querySelector("canvas"), { ...data, name, rooms: rooms.split(",") }, { onTime: (time, hour) => this.onTime(time, hour) });
                if (this.isDestroyed || !this.isOpen) {
                    film.dispose();
                    this.freshCanvas();
                } else {
                    this.film = film;
                    film.jump(this.scrolledTo());
                }
            }
        } catch (error) {
            console.warn("The story could not start in 3D; the pictures stay.", error);
            this.canPlay = false;
        }
        this.isLoading = false;
        if (!this.isDestroyed) {
            this.updateContent();
        }
    }
    unload() {
        if (!this.film) {
            return;
        }
        this.film.dispose();
        this.film = null;
        this.freshCanvas();
        this.updateContent();
    }
    freshCanvas() {
        const canvas = this.el.querySelector("canvas");
        canvas.replaceWith(canvas.cloneNode()); // a canvas gets a WebGL context only once
    }

    /** The text, the card and the clock follow the picture. ``hour``: hours since the midnight before arrival. */
    onTime(time, hour) {
        const index = this.chapters.findLastIndex((start) => start <= time);
        if (index !== this.index) {
            this.index = index;
            this.steps.forEach((step, i) => step.classList.toggle("is-on", i === index));
            this.buttons.forEach((button, i) => button.setAttribute("aria-current", String(i === index)));
            this.el.querySelector(".hw-journey__now").textContent = this.buttons[index].textContent;
        }
        const minutes = Math.floor(hour * 12) * 5; // the clock moves on every five minutes
        if (minutes !== this.minutes) {
            this.minutes = minutes;
            const two = (number) => String(number).padStart(2, "0");
            this.clock.textContent = _t("Day %(day)s, %(time)s", { day: Math.floor(minutes / 1440) + 1, time: `${two(Math.floor(minutes / 60) % 24)}:${two(minutes % 60)}` });
        }
        this.pin.style.setProperty("--k", time / this.duration);
    }
}
registry.category("public.interactions").add("hotel_website.journey", HotelJourney);
