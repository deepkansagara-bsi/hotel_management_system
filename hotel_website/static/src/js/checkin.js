import { Interaction } from "@web/public/interaction";
import { registry } from "@web/core/registry";

/** Online check-in form: passport and visa are asked only of guests from abroad. */
export class HotelCheckin extends Interaction {
    static selector = "form.hw-checkin";
    dynamicContent = {
        "select[name=nationality_id]": { "t-on-change": () => {} },
        ".hw-checkin__abroad": { "t-att-class": () => ({ "d-none": !this.isAbroad() }) },
    };

    start() {
        this.el.querySelector(".hw-note--bad")?.focus();
    }
    isAbroad() {
        const nationality = this.el.querySelector("select[name=nationality_id]").value;
        return Boolean(nationality) && nationality !== this.el.dataset.home;
    }
}
registry.category("public.interactions").add("hotel_website.checkin", HotelCheckin);
