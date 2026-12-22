import { Component } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { standardWidgetProps } from "@web/views/widgets/standard_widget_props";

const { DateTime } = luxon;
const MAX_NIGHTS = 31;

/** The stay of a booking as a row of windows, one per night: past nights lit, tonight glowing, the rest to come. */
export class StayLights extends Component {
    static template = "hotel_base.StayLights";
    static props = { ...standardWidgetProps };

    get stay() {
        const { check_in, check_out, state } = this.props.record.data;
        if (!check_in || !check_out) {
            return null;
        }
        const start = check_in.startOf("day");
        const nights = Math.round(check_out.startOf("day").diff(start, "days").days);
        const inHouse = state === "checked_in";
        const tonight = Math.round(DateTime.local().startOf("day").diff(start, "days").days) + 1;
        return {
            check_in,
            check_out,
            start,
            nights,
            tonight: inHouse && tonight > 0 && tonight <= nights && tonight,
            shown: Math.min(nights, MAX_NIGHTS),
            closed: ["cancelled", "no_show"].includes(state),
            inHouse,
            hours: Math.round(check_out.diff(check_in, "hours").hours * 10) / 10,
        };
    }

    /** One row per room; a single row without a label when the booking has one room. */
    get rows() {
        const { start, shown, inHouse, closed } = this.stay;
        const today = DateTime.local().startOf("day");
        const lines = this.props.record.data.line_ids.records.filter((line) => line.data.check_in && line.data.check_out);
        return lines.map((line) => {
            const { check_in, check_out, room_id, room_type_id } = line.data;
            const from = check_in.startOf("day");
            const to = check_out.startOf("day");
            return {
                key: line.id,
                label: lines.length > 1 && (room_id?.display_name || room_type_id?.display_name),
                nights: [...Array(shown).keys()].map((offset) => {
                    const day = start.plus({ days: offset });
                    const booked = day >= from && day < to;
                    return {
                        title: day.toFormat("ccc d LLL"),
                        light: !booked || closed ? "off" : day < today ? "past" : inHouse && day.equals(today) ? "now" : "next",
                    };
                }),
            };
        });
    }
}

registry.category("view_widgets").add("hotel_stay_lights", {
    component: StayLights,
    fieldDependencies: [
        { name: "check_in", type: "datetime" },
        { name: "check_out", type: "datetime" },
    ],
});
