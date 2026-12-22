import { Component } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { user } from "@web/core/user";
import { useService } from "@web/core/utils/hooks";
import { formatMoney, trendInfo } from "../frontdesk_utils";

const { DateTime } = luxon;

/** Opens the three dashboards: the day and the choice of view on top, tonight in figures beside the page's large card. */
export class HotelHero extends Component {
    static template = "hotel_base.HotelHero";
    static props = {
        house: Object,
        view: { validate: (view) => ["desk", "manager", "forecast"].includes(view) },
        updatedAt: String,
        onRefresh: Function,
        slots: Object,
    };

    setup() {
        this.action = useService("action");
        // Only managers get the revenue, and only they can open the other dashboard.
        this.views = "revenue" in this.props.house ? [
            { key: "desk", label: _t("Front desk"), icon: "fa-bell-o", action: "hotel_base.action_hotel_frontdesk_dashboard" },
            { key: "manager", label: _t("Performance"), icon: "fa-line-chart", action: "hotel_base.action_hotel_manager_dashboard" },
            { key: "forecast", label: _t("Forecast"), icon: "fa-binoculars", action: "hotel_base.action_hotel_forecast" },
        ] : [];
    }

    get today() {
        return DateTime.local().toFormat("cccc d LLLL");
    }

    get greeting() {
        const { hour } = DateTime.local();
        // An account named like its login ("recep") has no real name to greet.
        const name = user.name === user.login ? "" : user.name.split(" ")[0];
        const greeting = hour < 12 ? _t("Good morning") : hour < 17 ? _t("Good afternoon") : _t("Good evening");
        return name ? `${greeting}, ${name}` : greeting;
    }

    get occupancyTrend() {
        return trendInfo(this.props.house.occupancy_trend, _t(" pts"));
    }

    get facts() {
        const { house } = this.props;
        const facts = [
            { label: _t("Still to arrive"), value: house.arrivals },
            { label: _t("Still to leave"), value: house.departures },
        ];
        if ("revenue" in house) {
            facts.push({
                label: _t("Room revenue"), value: formatMoney(house.revenue, house.currency_id),
                trend: trendInfo(house.revenue_trend, "%"),
            });
        }
        return facts;
    }

    open(view) {
        if (view.key !== this.props.view) {
            this.action.doAction(view.action, { clearBreadcrumbs: true });
        }
    }
}
