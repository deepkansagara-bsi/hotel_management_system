import { Component, onWillStart, useRef, useState } from "@odoo/owl";
import { deserializeDateTime } from "@web/core/l10n/dates";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { useDebounced } from "@web/core/utils/timing";
import { useHotelLive } from "@hotel_base/live/hotel_live";
import { useSetupAction } from "@web/search/action_hook";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";
import { formatMoney, formatStay, trendInfo, useDesk, usePolling } from "../frontdesk_utils";
import { HotelBuilding } from "./hotel_building";
import { HotelChart, token } from "./hotel_chart";
import { HotelHero } from "./hotel_hero";
import { NowStream, eventIcon } from "./now_stream";
import { RoomPanel } from "./room_panel";

const { DateTime } = luxon;

/** D1: the hotel as a living picture, the figures of the day that filter it, and today's work lists. */
export class FrontDeskDashboard extends Component {
    static template = "hotel_base.FrontDeskDashboard";
    static components = { HotelHero, HotelBuilding, HotelChart, NowStream, RoomPanel };
    static props = { ...standardActionServiceProps };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.command = useService("command");
        this.ask = useService("hotel_ask");
        this.main = useRef("main");
        this.desk = useDesk(() => this.load());
        this.state = useState({
            data: null,
            updatedAt: "",
            signals: {}, // room id -> what just happened there, for a few seconds
            view: {
                lens: "occupancy",
                tab: "arrivals",
                search: "",
                roomId: false, // open in the panel
                bookingId: false, // open in the panel, for a booking without a room
                typeId: false, // the filters on the building
                kpi: false,
                legend: false,
                ...this.props.state?.view,
            },
        });
        useSetupAction({ getLocalState: () => ({ view: this.state.view }) });
        onWillStart(() => this.load());
        usePolling(() => this.load(), 60000);
        const reload = useDebounced(() => this.load(), 250);
        useHotelLive((event) => {
            this.signal(event);
            reload();
            return this.main.el?.querySelector(".o_hms_now").getBoundingClientRect().bottom > 200; // the list of what happens is in sight
        });
    }

    /** Light up the windows of the rooms an event is about. */
    signal(event) {
        const { signals, data } = this.state;
        const signal = { icon: eventIcon(event), tone: event.tone, key: Date.now() };
        for (const id of new Set([event.room_id, ...(data.bookings[event.booking_id]?.lines.map((line) => line.room_id) || [])])) {
            if (id) {
                signals[id] = signal;
                setTimeout(() => signals[id]?.key === signal.key && delete signals[id], 9000);
            }
        }
    }

    async load() {
        this.state.data = await this.orm.silent.call("hotel.frontdesk", "get_dashboard_data", []);
        this.state.updatedAt = DateTime.local().toFormat("HH:mm");
        this.hours = this.hourChart();
    }

    // ------------------------------------------------------------------
    // Building: filters and the open room
    // ------------------------------------------------------------------
    get rooms() {
        return this.state.data.floors.flatMap((floor) => floor.rooms);
    }

    get filters() {
        const { data, view } = this.state;
        const { typeId, kpi, legend, search, lens } = view;
        const filters = [];
        if (typeId) {
            const type = data.room_types.find((type) => type.id === typeId);
            filters.push({ key: "typeId", label: type.name, has: (room) => room.type_id === typeId });
        }
        if (kpi) {
            const { label, room_ids: ids } = data.kpis.find((item) => item.key === kpi);
            filters.push({ key: "kpi", label, has: (room) => ids.includes(room.id) });
        }
        if (legend) {
            filters.push({
                key: "legend", label: legend.label,
                has: (room) => HotelBuilding.legendKey(room, lens, data.bookings) === legend.key,
            });
        }
        if (search.trim()) {
            const found = new Set(this.matches.flatMap((booking) => booking.lines.map((line) => line.room_id)));
            const term = search.trim().toLowerCase();
            filters.push({ key: "search", label: `“${search}”`, has: (room) => found.has(room.id) || room.name.toLowerCase() === term });
        }
        return filters;
    }

    get highlight() {
        const { filters } = this;
        return filters.length && new Set(
            this.rooms.filter((room) => filters.every((filter) => filter.has(room))).map((room) => room.id));
    }

    clear(...keys) {
        keys.forEach((key) => (this.state.view[key] = key === "search" ? "" : false));
    }

    toggle(key, value) {
        this.state.view[key] = this.state.view[key] === value ? false : value;
    }

    filterType(typeId) {
        this.toggle("typeId", typeId);
        this.main.el.scrollTo({ top: 0, behavior: "smooth" }); // up to the picture
    }

    toggleLegend(item) {
        this.state.view.legend = this.state.view.legend?.key === item.key ? false : { key: item.key, label: item.label };
    }

    setLens(lens) {
        Object.assign(this.state.view, { lens, legend: false });
    }

    get opened() {
        const { data, view } = this.state;
        const room = this.rooms.find((room) => room.id === view.roomId);
        const bookings = (room ? room.stays : [view.bookingId]).map((id) => data.bookings[id]).filter(Boolean);
        return (room || bookings.length) && {
            room, bookings,
            waiting: data.attention.filter((item) => (room && item.room_id === room.id) || bookings.some((booking) => booking.id === item.booking_id)),
            floorName: room && data.floors.find((floor) => floor.rooms.includes(room)).name,
            roomType: room && data.room_types.find((type) => type.id === room.type_id),
        };
    }

    openRoom(roomId) {
        Object.assign(this.state.view, { roomId, bookingId: false });
    }

    showBooking(booking) {
        const roomId = booking.lines.find((line) => line.room_id)?.room_id || false;
        Object.assign(this.state.view, { roomId, bookingId: booking.id });
    }

    /** Room id -> the most urgent thing that waits for the staff there. */
    get waiting() {
        const waiting = {};
        for (const item of this.state.data.attention) {
            waiting[item.room_id] ??= item;
        }
        return waiting;
    }

    /** Lanterns of the guests expected today, in the order they come; lit once they are in. */
    get lanterns() {
        const today = DateTime.local().endOf("day");
        return Object.values(this.state.data.bookings)
            .filter((booking) => {
                const arrival = deserializeDateTime(booking.check_in);
                return booking.state === "confirmed" || (arrival <= today && arrival >= today.startOf("day"));
            })
            .sort((a, b) => a.check_in.localeCompare(b.check_in) || a.id - b.id)
            .map((booking) => ({
                id: booking.id, url: booking.lantern.url, lit: booking.state === "checked_in", title: booking.guest,
                text: [booking.lantern.name, booking.state === "checked_in" ? _t("arrived") : booking.arrival_time || _t("still to come")].join(" · "),
            }));
    }

    /** Open what an item or event is about: its stay or room in the panel, else its record. */
    openItem(item) {
        const booking = this.state.data.bookings[item.booking_id];
        if (booking) {
            this.showBooking(booking);
        } else if (item.res_model === "hotel.room") {
            this.openRoom(item.room_id);
        } else if (item.res_model) {
            this.desk.openItem(item);
        }
    }

    openSpace(space) {
        this.action.doAction({ type: "ir.actions.act_url", url: space.url, target: "new" });
    }

    openAction(xmlId) {
        this.action.doAction(xmlId);
    }

    // ------------------------------------------------------------------
    // Figures
    // ------------------------------------------------------------------
    kpiValue(kpi) {
        return kpi.format === "monetary" ? this.money(kpi.value) : kpi.value;
    }

    kpiTrend(trend) {
        return trendInfo(trend);
    }

    money(amount) {
        return formatMoney(amount, this.state.data.house.currency_id);
    }

    // ------------------------------------------------------------------
    // Work lists
    // ------------------------------------------------------------------
    get tabs() {
        const { lists } = this.state.data;
        return [
            { key: "arrivals", label: _t("Arrivals"), ids: lists.arrivals, empty: _t("Everybody has arrived") },
            { key: "departures", label: _t("Departures"), ids: lists.departures, empty: _t("Nobody else leaves today") },
            { key: "in_house", label: _t("In house"), ids: lists.in_house, empty: _t("No guest in the house") },
        ];
    }

    /** Guests, rooms, phones and booking numbers matching the search, over all lists. */
    get matches() {
        const term = this.state.view.search.trim().toLowerCase();
        return Object.values(this.state.data.bookings).filter((booking) =>
            [booking.guest, booking.name, booking.phone, ...booking.lines.map((line) => line.room)].some((text) =>
                text.toLowerCase().includes(term)));
    }

    get rows() {
        const { data, view } = this.state;
        return view.search.trim() ? this.matches : this.tabs.find((tab) => tab.key === view.tab).ids.map((id) => data.bookings[id]);
    }

    get emptyText() {
        return this.state.view.search.trim()
            ? _t("No guest of today matches")
            : this.tabs.find((tab) => tab.key === this.state.view.tab).empty;
    }

    onSearchKeydown(ev) {
        if (ev.key === "Enter" && this.rows.length) {
            this.showBooking(this.rows[0]);
        } else if (ev.key === "Escape") {
            this.clear("search");
        }
    }

    stay(booking) {
        return formatStay(booking);
    }

    // ------------------------------------------------------------------
    // Today by the hour
    // ------------------------------------------------------------------
    hourChart() {
        const busy = this.state.data.hours.filter((hour) => hour.arrivals.length || hour.departures.length);
        if (!busy.length) {
            return false;
        }
        const first = Math.min(busy[0].hour, 8);
        const last = Math.max(busy.at(-1).hour, 20);
        const hours = this.state.data.hours.slice(first, last + 1);
        const label = (hour) => DateTime.fromObject({ hour: hour.hour }).toFormat("HH:mm");
        const dataset = (key, label, color, sign) => ({
            label, data: hours.map((hour) => hour[key].length * sign), ids: hours.map((hour) => hour[key]),
            backgroundColor: token(color), maxBarThickness: 18, borderRadius: 4, stack: "hour",
        });
        const step = Math.ceil(Math.max(...hours.flatMap((hour) => [hour.arrivals.length, hour.departures.length])) / 2);
        return {
            table: {
                head: [_t("Hour"), _t("Arrivals"), _t("Departures")],
                rows: busy.map((hour) => [label(hour), hour.arrivals.length, hour.departures.length]),
            },
            data: {
                labels: hours.map(label),
                datasets: [dataset("arrivals", _t("Arrivals"), "arriving", 1), dataset("departures", _t("Departures"), "departing", -1)],
            },
            options: {
                plugins: { tooltip: { callbacks: { label: (item) => ` ${item.dataset.label}: ${Math.abs(item.raw)}` } } },
                scales: {
                    x: { grid: { display: false } },
                    y: { min: -2 * step, max: 2 * step, ticks: { stepSize: step, callback: (value) => Math.abs(value) } },
                },
            },
        };
    }

    openHour(index) {
        const { labels, datasets } = this.hours.data;
        const ids = datasets.flatMap((dataset) => dataset.ids[index]);
        if (ids.length) {
            this.desk.openList(_t("Arrivals and departures at %s", labels[index]), "hotel.booking", ids);
        }
    }
}

registry.category("actions").add("hotel_frontdesk_dashboard", FrontDeskDashboard);
