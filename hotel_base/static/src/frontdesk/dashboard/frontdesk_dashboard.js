import { Component, onWillStart, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { useSetupAction } from "@web/search/action_hook";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";
import { formatMoney, formatStay, trendInfo, useDesk, usePolling } from "../frontdesk_utils";
import { HotelBuilding } from "./hotel_building";
import { HotelChart, token } from "./hotel_chart";
import { HotelHero } from "./hotel_hero";
import { RoomPanel } from "./room_panel";

const { DateTime } = luxon;

/** D1: the hotel as a living picture, the figures of the day that filter it, and today's work lists. */
export class FrontDeskDashboard extends Component {
    static template = "hotel_base.FrontDeskDashboard";
    static components = { HotelHero, HotelBuilding, HotelChart, RoomPanel };
    static props = { ...standardActionServiceProps };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.desk = useDesk(() => this.load());
        this.state = useState({
            data: null,
            updatedAt: "",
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
