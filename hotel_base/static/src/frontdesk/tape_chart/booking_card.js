import { Component } from "@odoo/owl";
import { formatCurrency } from "@web/core/currency";

/** Hover card of a tape-chart bar. */
export class BookingCard extends Component {
    static template = "hotel_base.TapeChartBookingCard";
    static props = {
        bar: Object,
        stateLabel: String,
        currencyId: Number,
        close: Function,
    };

    get price() {
        return formatCurrency(this.props.bar.price, this.props.currencyId);
    }

    get duration() {
        const { bar } = this.props;
        return bar.stay_type === "night" ? `${bar.nights} N` : `${bar.hours} h`;
    }
}
