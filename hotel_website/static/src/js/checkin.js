import { Interaction } from "@web/public/interaction";
import { registry } from "@web/core/registry";
import { skyRibbon } from "@hotel_base/stay/sky_ribbon";

/**
 * Online check-in. The page works without this script; with it, boxes that do not apply step aside (visa papers without
 * a visa, the journey of someone travelling together) and a chosen passport photo is shown before it is sent.
 */
export class HotelCheckin extends Interaction {
    static selector = "form.hw-checkin";
    dynamicContent = {
        "select[name=visa_type]": { "t-on-change": () => {} },
        "input[name=together]": { "t-on-change": () => {} },
        ".hw-field--visa": { "t-att-class": () => ({ "d-none": this.value("select[name=visa_type]") === "free" }) },
        ".hw-field--journey": { "t-att-class": (field) => ({ "d-none": this.together && !field.querySelector(".is-invalid") }) },
        ".hw-scan input": { "t-on-change": this.onPhoto },
    };

    start() {
        this.el.querySelector(".hw-note--bad")?.focus();
    }
    value(selector) {
        return this.el.querySelector(selector)?.value;
    }
    get together() {
        return this.el.querySelector("input[name=together]")?.checked;
    }
    onPhoto(ev) {
        const [file] = ev.target.files;
        const preview = ev.target.parentElement.querySelector(".hw-scan__preview");
        URL.revokeObjectURL(preview.src);
        preview.classList.toggle("d-none", !file?.type.startsWith("image/"));
        if (file?.type.startsWith("image/")) {
            preview.src = URL.createObjectURL(file);
        }
    }
}
registry.category("public.interactions").add("hotel_website.checkin", HotelCheckin);

/** The real sky of the guest's dates above the check-in; without the script the same facts are read as a sentence. */
export class HotelCheckinSky extends Interaction {
    static selector = ".hw-checkin-sky";

    start() {
        const ribbon = skyRibbon(this.el, JSON.parse(this.el.dataset.story), { height: 150 });
        this.registerCleanup(ribbon.destroy);
    }
}
registry.category("public.interactions").add("hotel_website.checkin_sky", HotelCheckinSky);
