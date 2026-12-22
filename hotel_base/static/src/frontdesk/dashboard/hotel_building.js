import { Component } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { formatMoney, formatStay } from "../frontdesk_utils";
import { LanternString } from "../../widgets/lantern";

const ICONS = {
    vacant: "", arriving: "fa-sign-in", occupied: "fa-user", departing: "fa-sign-out", out_of_order: "fa-wrench",
    dirty: "fa-paint-brush", cleaning: "fa-refresh", clean: "fa-check", inspected: "fa-star",
    owing: "fa-money", settled: "fa-check", empty: "",
};
// Position in windows.webp: 0-2 lamps on, 3 dark, 4 welcome lantern, 5 closed shutters
const WINDOWS = { vacant: 3, arriving: 4, out_of_order: 5 };
const MAX_ROOMS_PER_ROW = 24;

/** The hotel floor by floor: every room is a window, lit when somebody is in. It answers the moment something happens. */
export class HotelBuilding extends Component {
    static template = "hotel_base.HotelBuilding";
    static components = { LanternString };
    static props = {
        house: Object,
        floors: Array,
        bookings: Object,
        roomTypes: Array,
        labels: Object,
        lens: String,
        legend: { optional: true }, // legend key the windows are filtered on
        highlight: { optional: true }, // Set of room ids; the other windows are dimmed
        selectedId: { optional: true },
        signals: Object, // room id -> {icon, tone, key}: what just happened there
        waiting: Object, // room id -> what waits for the staff there
        lanterns: Array, // of today's arrivals, over the entrance
        onLantern: Function,
        onLens: Function,
        onLegend: Function,
        onSelect: Function,
        onOpenSpace: Function,
        slots: { type: Object, optional: true }, // empty: shown while there are no rooms
    };

    setup() {
        this.lenses = [
            { key: "occupancy", label: _t("Occupancy") },
            { key: "housekeeping", label: _t("Housekeeping") },
            { key: "type", label: _t("Room type") },
            { key: "balance", label: _t("Balance") },
        ];
    }

    get storeys() {
        return this.props.floors.filter((floor) => floor.rooms.length).reverse();
    }

    /** The entrance level: the first floor of the list when it has no rooms, and what it holds. */
    get ground() {
        const floor = this.props.floors[0];
        const spaces = floor?.spaces || [];
        const middle = Math.ceil(spaces.length / 2);
        return { name: floor?.spaces ? floor.name : _t("Entrance"), left: spaces.slice(0, middle), right: spaces.slice(middle) };
    }

    get columns() {
        const widest = Math.max(1, ...this.storeys.map((floor) => floor.rooms.length));
        return Math.ceil(widest / Math.ceil(widest / MAX_ROOMS_PER_ROW));
    }

    get rows() {
        return this.storeys.reduce((sum, floor) => sum + Math.ceil(floor.rooms.length / this.columns), 0);
    }

    get style() {
        return `--cols: ${this.columns}; --rows: ${Math.max(this.rows, 1)}; --letters: ${this.props.house.hotel.length}`;
    }

    get legendItems() {
        const { lens, labels, roomTypes } = this.props;
        if (lens === "type") {
            return roomTypes.map((type, index) => ({ key: type.id, label: `${type.name} (${type.code})`, tone: `type_${index}` }));
        }
        const items = lens === "balance"
            ? [["owing", _t("Balance due")], ["settled", _t("Nothing due")], ["empty", _t("No guest")]]
            : labels[lens];
        return items.map(([key, label]) => ({ key, label, tone: key, icon: ICONS[key] }));
    }

    /** "8" from "Floor 8" or from rooms 801-810, else the start of the name. */
    shortName(floor) {
        const number = floor.name.match(/\d+/)?.[0] || floor.rooms[0].name.match(/^(\d+)\d\d$/)?.[1];
        return number || floor.name.slice(0, 2);
    }

    picture(room) {
        return WINDOWS[room.occupancy] ?? room.id % 3;
    }

    plateOf(room) {
        const { lens, roomTypes } = this.props;
        if (lens === "type") {
            const index = roomTypes.findIndex((type) => type.id === room.type_id);
            return { tone: `type_${index}`, code: roomTypes[index]?.code };
        }
        const key = HotelBuilding.legendKey(room, lens, this.props.bookings);
        return { tone: key, icon: ICONS[key] };
    }

    static legendKey(room, lens, bookings) {
        if (lens === "type") {
            return room.type_id;
        }
        if (lens === "balance") {
            const guest = bookings[room.stays[0]];
            return guest?.state !== "checked_in" ? "empty" : guest.amount_due > 0 ? "owing" : "settled";
        }
        return room[lens];
    }

    summary(room) {
        const { bookings, roomTypes, labels, house } = this.props;
        const label = (list, key) => list.find((item) => item[0] === key)[1];
        const due = bookings[room.stays[0]]?.amount_due;
        const summary = {
            name: room.name,
            type: roomTypes.find((type) => type.id === room.type_id)?.name || "",
            states: [room.occupancy, room.housekeeping].map((key, index) => ({
                tone: key, icon: ICONS[key], label: label(index ? labels.housekeeping : labels.occupancy, key),
            })),
            stays: room.stays.map((id) => ({ guest: bookings[id].guest, vip: bookings[id].vip, stay: formatStay(bookings[id]) })),
            due: due > 0 && _t("%s to pay", formatMoney(due, house.currency_id)),
            facts: [...(this.props.waiting[room.id] ? [{ icon: this.props.waiting[room.id].icon, text: this.props.waiting[room.id].title }] : []), ...room.facts],
        };
        return { ...summary, json: JSON.stringify(summary) }; // the tooltip service takes text
    }

    description(summary) {
        return [
            _t("Room %s", summary.name), summary.type, ...summary.states.map((state) => state.label),
            ...summary.stays.map((stay) => `${stay.guest} ${stay.stay}`), summary.due,
        ].filter(Boolean).join(", ");
    }

    /** Arrow keys walk over the facade to the nearest window that way; Tab leaves it. */
    onKeydown(ev) {
        const [dx, dy] = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[ev.key] || [0, 0];
        if (!dx && !dy) {
            return;
        }
        ev.preventDefault();
        const here = ev.target.getBoundingClientRect();
        let nearest;
        for (const el of ev.currentTarget.querySelectorAll(".o_hms_window")) {
            const { left, top } = el.getBoundingClientRect();
            const [ahead, aside] = dx ? [(left - here.left) * dx, top - here.top] : [(top - here.top) * dy, left - here.left];
            const distance = ahead + Math.abs(aside) * (dx ? 100 : 0.1);
            if (ahead > 5 && distance < (nearest?.distance ?? Infinity)) {
                nearest = { el, distance };
            }
        }
        nearest?.el.focus();
    }
}
