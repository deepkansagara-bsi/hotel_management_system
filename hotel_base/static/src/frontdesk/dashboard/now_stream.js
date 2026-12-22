import { Component, useState } from "@odoo/owl";
import { deserializeDateTime } from "@web/core/l10n/dates";
import { dueInfo } from "../frontdesk_utils";

const SHORT = 3; // so that what happens stays in sight below what waits

// What the event is about, by a word in its kind (hotel.frontdesk._hotel_live)
const ICONS = [
    ["ready", "fa-check"], ["check_in", "fa-sign-in"], ["checkin", "fa-sign-in"], ["check_out", "fa-sign-out"], ["checkout", "fa-sign-out"],
    ["pay", "fa-money"], ["wake", "fa-clock-o"], ["lost", "fa-suitcase"], ["found", "fa-suitcase"], ["date", "fa-calendar"],
    ["offer", "fa-gift"], ["upsell", "fa-gift"], ["minibar", "fa-glass"], ["laundry", "fa-shopping-basket"], ["wait", "fa-hourglass-half"],
    ["foreign", "fa-globe"], ["book", "fa-calendar-plus-o"], ["cancel", "fa-times"],
];
export const eventIcon = (event) => ICONS.find(([word]) => event.kind.includes(word))?.[1] || "fa-bell-o";

/** What waits for the staff, each with its one step, and below it what happened in the hotel today. */
export class NowStream extends Component {
    static template = "hotel_base.NowStream";
    static props = { attention: Array, events: Array, desk: Object, onOpen: Function };

    setup() {
        this.state = useState({ all: false });
        this.due = dueInfo;
        this.eventIcon = eventIcon;
        this.seen = this.props.events[0]?.id || 0; // later ones arrive while the screen is open: they slide in
    }

    get waiting() {
        return this.state.all ? this.props.attention : this.props.attention.slice(0, SHORT);
    }

    get hidden() {
        return this.props.attention.length - SHORT;
    }

    clock(event) {
        return deserializeDateTime(event.at).toFormat("HH:mm");
    }
}
