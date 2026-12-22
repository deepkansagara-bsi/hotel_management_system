import { Component } from "@odoo/owl";
import { deserializeDateTime } from "@web/core/l10n/dates";
import { useHotkey } from "@web/core/hotkeys/hotkey_hook";
import { _t } from "@web/core/l10n/translation";
import { formatMoney, formatStay, leavesToday, nightsOf } from "../frontdesk_utils";

const { DateTime } = luxon;

/** What the desk needs to know about a room (or a booking still without one) and the next steps for it. */
export class RoomPanel extends Component {
    static template = "hotel_base.RoomPanel";
    static props = {
        room: { optional: true },
        floorName: { type: String, optional: true },
        roomType: { optional: true },
        bookings: Array, // the guest in the room before the one still to come
        labels: Object,
        currencyId: Number,
        desk: Object, // see useDesk
        onClose: Function,
    };

    setup() {
        useHotkey("escape", () => this.props.onClose(), { bypassEditableProtection: true });
    }

    get states() {
        const { room, labels } = this.props;
        return [["occupancy", "occupancy"], ["housekeeping", "housekeeping"]].map(([field, list]) => ({
            tone: room[field], label: labels[list].find((item) => item[0] === room[field])[1],
        }));
    }

    get needsCleaning() {
        return ["dirty", "cleaning"].includes(this.props.room?.housekeeping);
    }

    money(amount) {
        return formatMoney(amount, this.props.currencyId);
    }

    stay(booking) {
        return formatStay(booking);
    }

    /** Nights slept out of the nights booked, as separate marks on the stay bar. */
    nights(booking) {
        const today = DateTime.local().startOf("day");
        const start = deserializeDateTime(booking.check_in).startOf("day");
        const slept = booking.state === "checked_in" ? today.diff(start, "days").days : 0;
        return Array.from({ length: Math.min(nightsOf(booking), 21) }, (_, index) => index < slept);
    }

    /** The line of the booking for this room: what a move or an extension applies to. */
    line(booking) {
        return booking.lines.find((line) => line.room_id === this.props.room?.id) || booking.lines[0];
    }

    guests(booking) {
        const adults = booking.adults === 1 ? _t("1 adult") : _t("%s adults", booking.adults);
        const children = booking.children === 1 ? _t("1 child") : _t("%s children", booking.children);
        return booking.children ? `${adults}, ${children}` : adults;
    }

    otherRooms(booking) {
        return booking.lines.filter((line) => line.room_id && line.room_id !== this.props.room?.id).map((line) => line.room);
    }

    isLeaving(booking) {
        return leavesToday(booking);
    }
}
