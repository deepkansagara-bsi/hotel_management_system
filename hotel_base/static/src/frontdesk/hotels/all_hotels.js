import { Component, onWillStart, useState } from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { user } from "@web/core/user";
import { useService } from "@web/core/utils/hooks";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";
import { formatMoney, trendInfo, usePolling } from "../frontdesk_utils";

const { DateTime } = luxon;

/** The manager's hotels side by side, with a total in one currency; a click opens the hotel. */
export class AllHotels extends Component {
    static template = "hotel_base.AllHotels";
    static props = { ...standardActionServiceProps };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = useState({ data: null, updatedAt: "" });
        onWillStart(() => this.load());
        usePolling(() => this.load(), 300000);
    }

    async load() {
        const data = await this.orm.silent.call("hotel.owner.report", "get_hotels_data", []);
        Object.assign(this.state, { data, updatedAt: DateTime.local().toFormat("HH:mm") });
    }

    money(amount, currencyId = this.state.data.currency_id) {
        return formatMoney(amount, currencyId);
    }

    trend(change) {
        return trendInfo({ value: change, label: _t("vs the same days last month") }, "%");
    }

    get totals() {
        const { total } = this.state.data;
        return [
            { label: _t("Occupancy tonight"), value: `${total.occupancy}%`, hint: _t("%(sold)s of %(rooms)s rooms", { sold: total.sold, rooms: total.available }) },
            { label: _t("Average price"), value: this.money(total.adr), hint: _t("per room sold tonight") },
            { label: _t("Per available room"), value: this.money(total.revpar), hint: _t("revenue tonight (RevPAR)") },
            { label: _t("Revenue today"), value: this.money(total.revenue), hint: _t("rooms, before taxes") },
            { label: _t("Revenue this month"), value: this.money(total.month), trend: this.trend(total.change) },
            { label: _t("Arriving today"), value: total.arrivals, hint: _t("still to come") },
            { label: _t("Leaving today"), value: total.departures, hint: _t("still to go") },
            { label: _t("In house"), value: total.in_house, hint: _t("bookings") },
            { label: _t("Open problems"), value: total.problems, hint: _t("waiting for staff") },
        ];
    }

    /** Make the hotel the current company, the way the company switcher does, and open its front desk. */
    async open(hotel) {
        await user.activateCompanies([hotel.id], { includeChildCompanies: false, reload: false });
        browser.location.assign("/odoo/front-desk");
    }

    openCompanies() {
        this.action.doAction("base.action_res_company_form");
    }
}

registry.category("actions").add("hotel_all_hotels", AllHotels);
