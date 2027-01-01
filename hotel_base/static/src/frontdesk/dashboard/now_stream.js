import { Component, useState } from "@odoo/owl";
import { deserializeDateTime } from "@web/core/l10n/dates";
import { groupBy } from "@web/core/utils/arrays";
import { dueInfo } from "../frontdesk_utils";

// What the event is about, by a word in its kind (hotel.frontdesk._hotel_live)
const ICONS = [
    ["ready", "fa-check"], ["check_in", "fa-sign-in"], ["checkin", "fa-sign-in"], ["check_out", "fa-sign-out"], ["checkout", "fa-sign-out"],
    ["pay", "fa-money"], ["wake", "fa-clock-o"], ["lost", "fa-suitcase"], ["found", "fa-suitcase"], ["date", "fa-calendar"],
    ["offer", "fa-gift"], ["upsell", "fa-gift"], ["minibar", "fa-glass"], ["laundry", "fa-shopping-basket"], ["wait", "fa-hourglass-half"],
    ["foreign", "fa-globe"], ["shift", "fa-calculator"], ["book", "fa-calendar-plus-o"], ["cancel", "fa-times"],
];
export const eventIcon = (event) => ICONS.find(([word]) => event.kind.includes(word))?.[1] || "fa-bell-o";

/** One thing that waits for the staff: whose it is, how late, and its one step, or its record when there is none. */
export class WaitingItem extends Component {
    static template = "hotel_base.WaitingItem";
    static props = { item: Object, desk: Object, first: { type: Boolean, optional: true }, onOpen: { type: Function, optional: true } };

    get when() {
        return this.props.item.due && dueInfo(this.props.item.due);
    }

    open() {
        const { item, desk, onOpen } = this.props;
        onOpen ? onOpen(item) : desk.openItem(item);
    }
}

/** What waits for the staff by kind, the most urgent of each in sight, and below it what happened in the hotel today. */
export class NowStream extends Component {
    static template = "hotel_base.NowStream";
    static components = { WaitingItem };
    static props = { attention: Array, events: Array, desk: Object, onOpen: Function };

    setup() {
        this.state = useState({}); // group -> shown in full
        this.eventIcon = eventIcon;
        this.seen = this.props.events[0]?.id || 0; // later ones arrive while the screen is open: they slide in
    }

    get groups() {
        return Object.entries(groupBy(this.props.attention, (item) => item.group)).map(([label, items]) => ({
            label, count: items.length, items: this.state[label] ? items : items.slice(0, 1),
        }));
    }

    clock(event) {
        return deserializeDateTime(event.at).toFormat("HH:mm");
    }
}
