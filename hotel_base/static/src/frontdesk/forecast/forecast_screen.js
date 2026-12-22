import { Component, onWillStart, useState } from "@odoo/owl";
import { deserializeDate } from "@web/core/l10n/dates";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { KeepLast } from "@web/core/utils/concurrency";
import { useService } from "@web/core/utils/hooks";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";
import { HotelChart, token } from "../dashboard/hotel_chart";
import { HotelHero } from "../dashboard/hotel_hero";
import { formatMoney, trendInfo, usePolling } from "../frontdesk_utils";

const { DateTime } = luxon;

/** The next 30, 60 and 90 days: what is on the books, how it compares, and an estimate of where it ends. */
export class ForecastScreen extends Component {
    static template = "hotel_base.ForecastScreen";
    static components = { HotelHero, HotelChart };
    static props = { ...standardActionServiceProps };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");
        this.keepLast = new KeepLast();
        this.state = useState({ data: null, updatedAt: "", sending: false });
        onWillStart(() => this.load());
        usePolling(() => this.load(), 600000);
    }

    async load() {
        const data = await this.keepLast.add(this.orm.silent.call("hotel.owner.report", "get_forecast_data", []));
        this.chart = this.buildChart(data);
        Object.assign(this.state, { data, updatedAt: DateTime.local().toFormat("HH:mm") });
    }

    money(amount) {
        return formatMoney(amount, this.state.data.house.currency_id);
    }

    day(value) {
        return deserializeDate(value).toFormat("d LLL");
    }

    get hasBookings() {
        return this.state.data.horizons.some((horizon) => horizon.nights);
    }

    /** Change in percent against an earlier time, or a plain reason when there is nothing to compare with. */
    paceOf(figure) {
        if (!figure) {
            return { text: _t("No history yet") };
        }
        return {
            text: _t("%s room nights then", figure.nights),
            trend: trendInfo({ value: figure.change, label: "" }, "%"),
        };
    }

    expectedOf(horizon) {
        return horizon.expected ? `${horizon.expected.occupancy}%` : _t("Not enough history");
    }

    get rows() {
        const { horizons, pickup_days: pickupDays, month_days: monthDays } = this.state.data;
        const row = (label, cell) => ({ label, cells: horizons.map(cell) });
        return [
            row(_t("Room nights on the books"), (horizon) => ({ text: horizon.nights })),
            row(_t("Room revenue on the books"), (horizon) => ({ text: this.money(horizon.revenue) })),
            row(_t("Same time last year"), (horizon) => this.paceOf(horizon.year)),
            row(_t("%s weeks ago", monthDays / 7), (horizon) => this.paceOf(horizon.month)),
            row(_t("Picked up in the last %s days", pickupDays), (horizon) => ({
                text: _t("%s nights", `${horizon.pickup.nights > 0 ? "+" : ""}${horizon.pickup.nights}`),
                sub: this.money(horizon.pickup.revenue),
            })),
            row(_t("Expected final occupancy"), (horizon) => ({
                text: this.expectedOf(horizon), strong: Boolean(horizon.expected),
                sub: horizon.expected ? _t("about %s nights (estimate)", horizon.expected.nights) : "",
            })),
        ];
    }

    buildChart({ curve }) {
        const labels = curve.days.map((day) => this.day(day));
        const percent = (value) => `${value}%`;
        const dataset = (label, data, color, extra) => ({
            label, data, borderColor: color, backgroundColor: color + "22", borderWidth: 2, tension: 0.3, pointRadius: 0,
            pointHoverRadius: 5, ...extra,
        });
        return {
            data: {
                labels,
                datasets: [
                    dataset(_t("On the books"), curve.booked, "#4b3fc0", { fill: true }),
                    dataset(_t("Expected final (estimate)"), curve.expected, "#d9607f", { borderDash: [6, 4], spanGaps: false }),
                ],
            },
            options: {
                plugins: {
                    legend: { display: true, position: "bottom", labels: { color: token("text-muted"), usePointStyle: true } },
                    tooltip: { callbacks: { label: (item) => ` ${item.dataset.label}: ${percent(item.raw)}` } },
                },
                scales: {
                    x: { grid: { display: false } },
                    y: { beginAtZero: true, max: 100, ticks: { callback: percent, maxTicksLimit: 5 }, afterFit: (scale) => (scale.width = 56) },
                },
            },
            table: {
                head: [_t("Night"), _t("On the books"), _t("Expected final")],
                rows: curve.days.map((day, index) => [
                    this.day(day), percent(curve.booked[index]),
                    curve.expected[index] === null ? "-" : percent(curve.expected[index]),
                ]),
            },
        };
    }

    async preview() {
        this.action.doAction(await this.orm.call("hotel.owner.report", "action_preview", []));
    }

    async sendNow() {
        this.state.sending = true;
        try {
            this.action.doAction(await this.orm.call("hotel.owner.report", "action_send_now", []));
        } finally {
            this.state.sending = false;
        }
    }

    openSettings() {
        this.action.doAction("hotel_base.action_hotel_company_settings");
    }

    openAnalysis() {
        this.action.doAction("hotel_base.action_hotel_booking_report");
    }
}

registry.category("actions").add("hotel_forecast", ForecastScreen);
