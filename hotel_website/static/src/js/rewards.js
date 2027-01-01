import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { Interaction } from "@web/public/interaction";

/** "Copy the link" of the friend's link on My points. */
export class HotelShareLink extends Interaction {
    static selector = ".hw-share";
    dynamicContent = { _root: { "t-on-click": this.copy } };

    async copy() {
        await this.waitFor(navigator.clipboard?.writeText(this.el.dataset.share));
        this.el.textContent = _t("Copied");
    }
}
registry.category("public.interactions").add("hotel_website.share_link", HotelShareLink);
