import { Interaction } from "@web/public/interaction";
import { registry } from "@web/core/registry";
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

/** Extras and details: the summary follows what the guest chooses; taxes depend on the country. */
export class HotelLiveForm extends Interaction {
    static selector = "form.hw-live";
    dynamicContent = {
        "input[name^=extra_], select[name=country_id]": { "t-on-change": this.update },
        ".hw-stepper button": { "t-on-click": this.onStep },
        _root: { "t-on-submit": this.onSubmit },
        _window: { "t-on-pageshow": this.onShow },
    };

    start() {
        this.el.querySelector(".is-invalid, .hw-note--bad")?.focus();
        for (const stepper of this.el.querySelectorAll(".hw-stepper")) {
            this.refreshStepper(stepper);
        }
    }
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
        this.update();
    }
    async update() {
        const isPost = this.el.method === "post";
        const params = Object.fromEntries(isPost ? new URL(this.el.action).searchParams : new FormData(this.el));
        const summary = this.el.querySelector(".hw-summary");
        const request = (this.request = {});
        summary.classList.add("is-loading");
        const quote = await this.waitFor(
            rpc("/book/quote", { params, country_id: this.el.querySelector("[name=country_id]")?.value || null })
        );
        if (request !== this.request) {
            return;
        }
        summary.classList.remove("is-loading");
        if (quote.html) {
            setElementContent(summary.querySelector(".hw-summary__body"), markup(quote.html));
            summary.querySelector("[data-out=total]").textContent = quote.total;
        }
    }
    onSubmit(ev) {
        if (this.sent) {
            ev.preventDefault();
        }
        this.sent = true;
    }
    onShow() {
        this.sent = false;
    }
}
registry.category("public.interactions").add("hotel_website.live_form", HotelLiveForm);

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
