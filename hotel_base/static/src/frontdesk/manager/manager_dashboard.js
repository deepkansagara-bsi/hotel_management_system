import { Component, onWillStart, useState } from "@odoo/owl";
import { deserializeDate } from "@web/core/l10n/dates";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { KeepLast } from "@web/core/utils/concurrency";
import { useService } from "@web/core/utils/hooks";
import { useSetupAction } from "@web/search/action_hook";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";
import { HotelChart, token } from "../dashboard/hotel_chart";
import { HotelHero } from "../dashboard/hotel_hero";
import { formatMoney, trendInfo, usePolling } from "../frontdesk_utils";

const { DateTime } = luxon;

/** K1: occupancy, rates and revenue of a period against the one before, and the nights booked ahead. */
export class ManagerDashboard extends Component {
    static template = "hotel_base.ManagerDashboard";
    static components = { HotelHero, HotelChart };
    static props = { ...standardActionServiceProps };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.keepLast = new KeepLast();
        this.periods = [
            { key: "7", label: _t("7 days") },
            { key: "14", label: _t("14 days") },
            { key: "30", label: _t("30 days") },
            { key: "month", label: _t("This month") },
        ];
        this.state = useState({ data: null, updatedAt: "", period: this.props.state?.period || "14" });
        useSetupAction({ getLocalState: () => ({ period: this.state.period }) });
        onWillStart(() => this.load());
        usePolling(() => this.load(), 300000);
    }

    async load(period = this.state.period) {
        this.state.period = period;
        const data = await this.keepLast.add(
            this.orm.silent.call("hotel.frontdesk", "get_manager_dashboard_data", [], { period }));
        this.charts = this.buildCharts(data);
        Object.assign(this.state, { data, updatedAt: DateTime.local().toFormat("HH:mm") });
    }

    money(amount) {
        return formatMoney(amount, this.state.data.house.currency_id);
    }

    day(value) {
        return deserializeDate(value).toFormat("d LLL");
    }

    get figures() {
        const { figures } = this.state.data;
        const figure = (key, label, value, hint, unit = "%") => ({
            key, label, value, hint, trend: trendInfo({ value: figures[key].change, label: _t("vs the period before") }, unit),
        });
        return [
            figure("revenue", _t("Room revenue"), this.money(figures.revenue.value), _t("All nights sold, before taxes")),
            figure("occupancy", _t("Occupancy"), `${figures.occupancy.value}%`, _t("Rooms sold out of rooms available"), _t(" pts")),
            figure("adr", _t("Average rate (ADR)"), this.money(figures.adr.value), _t("Revenue per room sold")),
            figure("revpar", _t("RevPAR"), this.money(figures.revpar.value), _t("Revenue per room available")),
            figure("nights", _t("Nights sold"), figures.nights.value, ""),
        ];
    }

    // ------------------------------------------------------------------
    // Charts
    // ------------------------------------------------------------------
    buildCharts({ trend, by_type: byType, by_source: bySource, date_to: today, house }) {
        const money = (value) => formatMoney(value, house.currency_id);
        const ahead = trend.days.map((day) => day > today);
        const fade = (color, alpha) => color + alpha; // hex
        const nights = (values, color, axis, format, type) => ({
            table: {
                head: [_t("Night"), axis], rows: trend.days.map((day, index) => [this.day(day), format(values[index])]),
            },
            data: {
                labels: trend.days.map((day) => this.day(day)),
                datasets: [{
                    label: axis, data: values, maxBarThickness: 22, borderRadius: 4, borderColor: color, borderWidth: type === "line" ? 2 : 0,
                    backgroundColor: type === "line" ? fade(color, "22") : ahead.map((later) => (later ? fade(color, "73") : color)),
                    fill: true, tension: 0.3, pointRadius: trend.days.map((day) => (day === today ? 5 : 0)), pointHoverRadius: 6,
                    pointBackgroundColor: color, pointBorderColor: "#fff", pointBorderWidth: 2,
                    segment: { borderDash: (ctx) => (ahead[ctx.p1DataIndex] ? [5, 4] : undefined) },
                }],
            },
            options: {
                plugins: {
                    tooltip: {
                        callbacks: {
                            title: ([item]) => ahead[item.dataIndex] ? _t("%s, booked so far", item.label) : item.label,
                            label: (item) => ` ${format(item.raw)} · ${_t("%s rooms", trend.sold[item.dataIndex])}`,
                        },
                    },
                },
                scales: {
                    x: { offset: true, grid: { display: false } },
                    y: { beginAtZero: true, max: type === "line" ? 100 : undefined, ticks: { callback: format, maxTicksLimit: 5 }, afterFit: (scale) => (scale.width = 64) },
                },
            },
        });
        const split = (items, color) => items.length && {
            height: 46 * items.length + 10,
            table: {
                head: [_t("Name"), _t("Nights"), _t("Room revenue")],
                rows: items.map((item) => [item.name, item.nights, money(item.revenue)]),
            },
            data: {
                labels: items.map((item) => item.name),
                datasets: [{ data: items.map((item) => item.revenue), backgroundColor: color, maxBarThickness: 18, borderRadius: 4 }],
            },
            options: {
                indexAxis: "y",
                layout: { padding: { right: 84 } },
                interaction: { mode: "index", axis: "y", intersect: false },
                plugins: {
                    tipValues: { format: money },
                    tooltip: { callbacks: { label: (item) => ` ${money(item.raw)} · ${_t("%s nights", items[item.dataIndex].nights)}` } },
                },
                scales: {
                    x: { display: false, beginAtZero: true },
                    y: { grid: { display: false }, ticks: { color: token("ink"), font: { size: 13 } } },
                },
            },
        };
        return {
            hasNights: trend.sold.some(Boolean),
            occupancy: nights(trend.occupancy, "#4b3fc0", _t("Occupancy"), (value) => `${value}%`, "line"),
            revenue: nights(trend.revenue, "#e0567e", _t("Room revenue"), money, "bar"),
            byType: split(byType, "#4b3fc0"),
            bySource: split(bySource, "#4b3fc0"),
        };
    }

    async openStays(first, last, filter = {}) {
        this.action.doAction(await this.orm.call("hotel.frontdesk", "open_sold_bookings", [first, last], filter));
    }

    openNight(index) {
        const day = this.state.data.trend.days[index];
        this.openStays(day, day);
    }

    openSplit(key, index) {
        const { data } = this.state;
        const filter = key === "by_type" ? { room_type_id: data.by_type[index].id } : { source: data.by_source[index].id };
        this.openStays(data.date_from, data.date_to, filter);
    }

    openAnalysis() {
        this.action.doAction("hotel_base.action_hotel_booking_report");
    }
}

registry.category("actions").add("hotel_manager_dashboard", ManagerDashboard);
