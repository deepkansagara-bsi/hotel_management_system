import { Component, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { useHotkey } from "@web/core/hotkeys/hotkey_hook";

export const LINEN_STEPS = {
    back: { title: _t("Back from the laundry"), icon: "fa-check" },
    damaged: { title: _t("Damaged"), icon: "fa-trash-o" },
    new: { title: _t("New from the store"), icon: "fa-archive" },
};

/** Which minibars wait for goods, floor by floor: one big tap per room, or per floor. */
export class RefillSheet extends Component {
    static template = "hotel_housekeeping.RefillSheet";
    static props = { floors: Array, take: Array, refilled: Function, close: Function };

    setup() {
        useHotkey("escape", () => this.props.close());
    }
}

/** Tap the linen pieces, then say what happened to them. */
export class LinenSheet extends Component {
    static template = "hotel_housekeeping.LinenSheet";
    static props = { items: Array, send: Function, close: Function };

    setup() {
        this.steps = Object.entries(LINEN_STEPS).map(([key, step]) => ({ key, ...step }));
        this.state = useState({ counts: {} });
        useHotkey("escape", () => this.props.close());
    }

    count(item) {
        return this.state.counts[item.id] || 0;
    }

    add(item, step) {
        this.state.counts[item.id] = Math.max(0, this.count(item) + step);
    }

    get pieces() {
        return Object.values(this.state.counts).reduce((sum, count) => sum + count, 0);
    }

    send(step) {
        const items = this.props.items.filter((item) => this.count(item)).map((item) => [item.id, this.count(item)]);
        this.props.send(step, items);
    }
}
