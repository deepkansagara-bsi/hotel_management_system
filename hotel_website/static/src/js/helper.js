import { Interaction } from "@web/public/interaction";
import { _t } from "@web/core/l10n/translation";
import { rpc } from "@web/core/network/rpc";
import { registry } from "@web/core/registry";

/** "Ask the hotel" on any page: the button in the header opens a box, /hotel/ask answers one question at a time. */
export class HotelHelper extends Interaction {
    static selector = "dialog.hw-helper";
    dynamicContent = {
        _document: { "t-on-click": this.onOpen },
        _root: { "t-on-click": (ev) => ev.target === this.el && this.el.close() }, // a press beside the box
        ".hw-helper__close": { "t-on-click": () => this.el.close() },
        form: { "t-on-submit.prevent": () => this.ask(this.wish.value) },
        ".hw-helper__ideas button": { "t-on-click": (ev) => this.ask(ev.currentTarget.textContent) },
        ".hw-helper__answer": {
            "t-att-hidden": () => !this.reply,
            "t-att-class": () => ({ "is-looking": Boolean(this.reply?.looking) }),
        },
        ".hw-helper__answer strong": { "t-out": () => this.asked },
        ".hw-helper__answer p": { "t-out": () => this.reply?.text || "" },
        ".hw-helper__answer a": {
            "t-att-hidden": () => !this.reply?.more,
            "t-att-href": () => this.reply?.more?.url || "#",
            "t-out": () => this.reply?.more?.label || "",
        },
    };

    setup() {
        this.wish = this.el.querySelector("input");
        this.reply = null;
        this.asked = "";
    }
    onOpen(ev) {
        if (ev.target.closest(".hw-helper-open button")) {
            this.el.showModal();
        }
    }
    async ask(text) {
        const asked = text.trim();
        if (!asked) {
            return;
        }
        this.wish.value = "";
        this.asked = asked;
        this.reply = { text: _t("Looking it up…"), looking: true };
        this.updateContent(); // on slow Wi-Fi the answer takes a while: say so at once
        const reply = await this.waitFor(
            rpc("/hotel/ask", { text: asked }).catch(() => ({ text: _t("I cannot reach the hotel just now. Please try again.") }))
        );
        if (this.asked === asked) {
            this.reply = reply;
        }
    }
}
registry.category("public.interactions").add("hotel_website.helper", HotelHelper);
