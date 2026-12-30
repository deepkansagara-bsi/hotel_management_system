import { Interaction } from "@web/public/interaction";
import { registry } from "@web/core/registry";
import { _t } from "@web/core/l10n/translation";
import { rpc } from "@web/core/network/rpc";
import { setElementContent } from "@web/core/utils/html";
import { markup } from "@odoo/owl";

/** Phone: the booking summary is a bar at the bottom that opens. */
export class HotelSummary extends Interaction {
    static selector = ".hw-summary";
    dynamicContent = { ".hw-summary__toggle": { "t-on-click": this.onToggle } };

    onToggle(ev) {
        const isOpen = this.el.classList.toggle("is-open");
        ev.currentTarget.setAttribute("aria-expanded", String(isOpen));
    }
}
registry.category("public.interactions").add("hotel_website.summary", HotelSummary);

/** The sky of the dates in the search bar, on pages where the ribbon follows it (drawn by static/lib/hotel3d/ribbon.js). */
export class HotelLiveRibbon extends Interaction {
    static selector = "#wrap:has(.hw-ribbon[data-live]):has(.hw-search)";
    dynamicContent = { _root: { "t-on-hotel-search": this.debounced(this.onSearch, 200) } };

    async onSearch(ev) {
        const request = (this.request = {});
        const story = await this.waitFor(rpc("/book/sky", { params: ev.detail }));
        if (request === this.request) {
            this.el.querySelector(".hw-ribbon[data-live]").ribbon?.update(story);
        }
    }
}
registry.category("public.interactions").add("hotel_website.live_ribbon", HotelLiveRibbon);

const MAIL_HOSTS = ["gmail.com", "yahoo.com", "hotmail.com", "outlook.com", "icloud.com", "live.com", "proton.me", "rediffmail.com"];

/** Number of letters to add, drop or change to get from `a` to `b`. */
function distance(a, b) {
    let row = Array.from({ length: b.length + 1 }, (_, i) => i);
    for (let i = 1; i <= a.length; i++) {
        row = row.reduce((next, up, j) => [...next, j ? Math.min(up + 1, next[j - 1] + 1, row[j - 1] + (a[i - 1] !== b[j - 1])) : i], []);
    }
    return row[b.length];
}

/** A form that names mistakes at once, with the same checks as on the server, and is sent only once. */
export class HotelCheckedForm extends Interaction {
    static selector = "form.hw-checked";
    dynamicContent = {
        "input[required], select[required]": { "t-on-blur": (ev) => this.check(ev.currentTarget), "t-on-input": this.onInput },
        "[name=accept_terms]": { "t-on-change": (ev) => this.check(ev.currentTarget) },
        ".hw-suggest": { "t-on-click": this.onSuggestion },
        _root: { "t-on-submit": this.onSubmit },
        _window: { "t-on-pageshow": this.onShow },
    };

    setup() {
        this.checks = {
            name: [(value) => value.trim().length > 1, _t("Enter your full name.")],
            email: [(value) => /^[^\s@,;]+@[^\s@,;]+\.[^\s@.,;]{2,}$/.test(value.trim()), _t("Enter a valid email address, like name@example.com.")],
            phone: [(value) => value.replace(/\D/g, "").length > 5, _t("Enter a phone number we can reach you on.")],
            country_id: [(value) => value, _t("Choose your country.")],
            accept_terms: [(value, box) => box.checked, _t("Please accept the cancellation terms to continue.")],
        };
    }
    start() {
        this.el.noValidate = true; // the browser's own messages are for pages without scripts
        this.el.querySelector(".is-invalid, .hw-note--bad")?.focus();
    }
    /** Show or clear the mistake of a field. An empty field is only named when the guest wants to go on (`strict`). */
    check(field, strict = false) {
        const [isGood, message] = this.checks[field.name] || [];
        if (!isGood) {
            return true;
        }
        const ok = Boolean(isGood(field.value, field));
        const silent = !ok && !strict && !field.value;
        field.classList.toggle("is-invalid", !ok && !silent);
        field.setAttribute("aria-invalid", String(!ok && !silent));
        field.closest(".hw-field")?.classList.toggle("is-good", ok);
        this.el.querySelector(`#err_${field.name}`).textContent = ok || silent ? "" : message;
        if (field.name === "email") {
            this.suggest(ok && !field.readOnly ? field.value.trim() : "");
        }
        return ok;
    }
    onInput(ev) {
        if (ev.currentTarget.matches(".is-invalid")) {
            this.check(ev.currentTarget);
        }
    }
    /** "gmial.com": ask before the confirmation goes nowhere. */
    suggest(address) {
        const button = this.el.querySelector(".hw-suggest");
        const [, host = ""] = address.toLowerCase().split("@");
        const near = !MAIL_HOSTS.includes(host) && MAIL_HOSTS.find((known) => distance(host, known) < 3 && Math.abs(host.length - known.length) < 3);
        button.hidden = !near;
        button.dataset.address = near ? `${address.split("@")[0]}@${near}` : "";
        button.textContent = near ? _t("Did you mean %s?", button.dataset.address) : "";
    }
    onSuggestion(ev) {
        const field = this.el.querySelector("[name=email]");
        field.value = ev.currentTarget.dataset.address;
        this.check(field);
        field.focus();
    }
    onSubmit(ev) {
        const wrong = ev.submitter?.name === "apply_code" ? [] : [...this.el.elements].filter((field) => (field.required || field.type === "checkbox") && !this.check(field, true));
        if (wrong.length) {
            ev.preventDefault();
            wrong[0].focus({ preventScroll: true });
            wrong[0].scrollIntoView({ block: "center", behavior: "smooth" });
            return;
        }
        if (this.sent) {
            ev.preventDefault();
        }
        this.sent = true;
    }
    onShow() {
        this.sent = false;
    }
}
registry.category("public.interactions").add("hotel_website.checked_form", HotelCheckedForm);

/** Extras and details: summary and sky follow what the guest chooses; taxes depend on the country. */
export class HotelLiveForm extends HotelCheckedForm {
    static selector = "form.hw-live";
    dynamicContent = {
        ...this.dynamicContent,
        "input[name^=extra_]": { "t-on-change": this.onExtra },
        "select[name=country_id], select[name=arrival_time]": { "t-on-change": () => this.update() },
        ".hw-stepper button": { "t-on-click": this.onStep },
    };

    start() {
        this.ribbon = document.querySelector(".hw-stage .hw-ribbon");
        super.start();
        for (const stepper of this.el.querySelectorAll(".hw-stepper")) {
            this.refreshStepper(stepper);
        }
    }

    // ---------------------------------------------------------------- choices
    refreshStepper(stepper) {
        const input = stepper.querySelector("input");
        stepper.querySelector("[data-add='-1']").disabled = +input.value <= +input.min;
        stepper.querySelector("[data-add='1']").disabled = +input.value >= +input.max;
    }
    onStep(ev) {
        const stepper = ev.currentTarget.parentElement;
        const input = stepper.querySelector("input");
        input.value = Math.min(Math.max((+input.value || 0) + +ev.currentTarget.dataset.add, +input.min), +input.max);
        this.refreshStepper(stepper);
        this.onExtra({ currentTarget: input });
    }
    /** The object leaves its card and lands on the stay. */
    onExtra({ currentTarget: input }) {
        const card = input.closest(".hw-extra");
        const isOn = input.type === "checkbox" ? input.checked : +input.value > 0;
        const isNew = isOn && !card.classList.contains("is-on");
        card.classList.toggle("is-on", isOn);
        const flight = isNew && !matchMedia("(prefers-reduced-motion: reduce)").matches ? this.fly(card) : null;
        this.update(flight, card.dataset.key);
    }
    async fly(card) {
        const from = card.querySelector(".hw-extra__art").getBoundingClientRect();
        const to = this.ribbon.getBoundingClientRect();
        const token = Object.assign(document.createElement("span"), { className: "hw-fly", ariaHidden: "true" });
        token.append(card.querySelector(".hw-extra__art").firstElementChild.cloneNode(true));
        this.insert(token, document.body);
        const [x, y] = [from.left + from.width / 2 - 28, from.top + from.height / 2 - 28];
        const [endX, endY] = [to.left + to.width * (card.matches(".hw-extra--departure") ? 0.92 : 0.12), to.bottom - 60];
        await token.animate(
            [
                { transform: `translate(${x}px, ${y}px) scale(.6)`, opacity: 0 },
                { transform: `translate(${x}px, ${y - 40}px) scale(1.15)`, opacity: 1, offset: 0.25, easing: "cubic-bezier(.5, 0, .2, 1)" },
                { transform: `translate(${endX}px, ${endY}px) scale(.5)`, opacity: 1 },
            ],
            { duration: 620, fill: "both" }
        ).finished;
        token.remove();
    }
    async update(flight, key) {
        const isPost = this.el.method === "post";
        const params = Object.fromEntries(isPost ? new URL(this.el.action).searchParams : new FormData(this.el));
        const value = (name) => this.el.querySelector(`[name=${name}]`)?.value || null;
        const summary = this.el.querySelector(".hw-summary");
        const request = (this.request = {});
        summary.classList.add("is-loading");
        const [quote] = await this.waitFor(Promise.all([
            rpc("/book/quote", { params, country_id: value("country_id"), arrival_time: value("arrival_time") }), flight,
        ]));
        if (request !== this.request) {
            return;
        }
        summary.classList.remove("is-loading");
        if (quote.html) {
            setElementContent(summary.querySelector(".hw-summary__body"), markup(quote.html));
            summary.querySelector("[data-out=total]").textContent = quote.total;
            this.ribbon.closest(".hw-stage").classList.add("is-drawn");
            this.ribbon.ribbon?.update(quote.story);
            for (const pin of this.ribbon.querySelectorAll(`[data-key="${key || "eta"}"]`)) {
                pin.classList.add("is-new");
            }
        }
    }
}
registry.category("public.interactions").add("hotel_website.live_form", HotelLiveForm);

/** Payment: how long the room is still held. When the time is over the guest is told, and nothing they typed is lost. */
export class HotelHold extends Interaction {
    static selector = ".hw-hold";

    start() {
        const end = Date.now() + this.el.dataset.minutes * 60e3;
        const tick = () => {
            const left = Math.ceil((end - Date.now()) / 60e3);
            this.el.querySelector("strong").textContent = Math.max(left, 1);
            if (left <= 0) {
                clearInterval(timer);
                this.el.hidden = true;
                this.el.parentElement.querySelector(".hw-hold__over").hidden = false;
            }
        };
        const timer = setInterval(tick, 10e3);
        this.registerCleanup(() => clearInterval(timer));
    }
}
registry.category("public.interactions").add("hotel_website.hold", HotelHold);

/** Room pictures: scroll, swipe or use the buttons. */
export class HotelGallery extends Interaction {
    static selector = ".hw-gallery";
    dynamicContent = {
        "[data-go]": { "t-on-click": this.onGo },
        ".hw-gallery__track": { "t-on-scroll": this.throttled(this.refresh) },
    };

    start() {
        this.track = this.el.querySelector(".hw-gallery__track");
        this.refresh();
    }
    get at() {
        const end = this.track.scrollWidth - this.track.clientWidth;
        if (this.track.scrollLeft >= end - 2 && end > 0) {
            return this.track.children.length - 1;
        }
        return [...this.track.children].findIndex(
            (image) => image.offsetLeft - this.track.offsetLeft + image.offsetWidth / 2 > this.track.scrollLeft
        );
    }
    onGo(ev) {
        const images = this.track.children;
        const image = images[Math.min(Math.max(this.at + +ev.currentTarget.dataset.go, 0), images.length - 1)];
        const isCalm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
        this.track.scrollTo({ left: image.offsetLeft - this.track.offsetLeft, behavior: isCalm ? "auto" : "smooth" });
    }
    refresh() {
        const out = this.el.querySelector("[data-out=at]");
        if (!out) {
            return;
        }
        const at = Math.max(this.at, 0);
        out.textContent = at + 1;
        this.el.querySelector("[data-go='-1']").disabled = this.track.scrollLeft < 2;
        this.el.querySelector("[data-go='1']").disabled = at === this.track.children.length - 1;
    }
}
registry.category("public.interactions").add("hotel_website.gallery", HotelGallery);
