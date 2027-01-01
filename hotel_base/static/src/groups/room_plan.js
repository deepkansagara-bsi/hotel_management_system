import { Component, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { KeepLast } from "@web/core/utils/concurrency";
import { useService } from "@web/core/utils/hooks";
import { useRecordObserver } from "@web/model/relational_model/utils";
import { standardFieldProps } from "@web/views/fields/standard_field_props";

/** Rooms and group price per room type: the table behind hotel.group.room_plan. */
export class RoomPlanField extends Component {
    static template = "hotel_base.RoomPlanField";
    static props = { ...standardFieldProps };

    setup() {
        this.orm = useService("orm");
        this.state = useState({ types: [] });
        this.keepLast = new KeepLast();
        useRecordObserver((record) => this.load(record)); // also while the dates are typed, before the group is saved
    }

    async load({ resId, data }) {
        this.state.types = await this.keepLast.add(this.orm.call("hotel.group", "get_room_board", [
            resId || false, data.arrival ? data.arrival.toISODate() : false,
            data.departure ? data.departure.toISODate() : false, data.company_id?.id || false]));
    }

    entry(type) {
        return (this.props.record.data[this.props.name] || []).find((entry) => entry.type === type.id) || { rooms: 0, price: 0 };
    }

    get total() {
        return this.state.types.reduce((total, type) => total + this.entry(type).rooms, 0);
    }

    /** A confirmed group's agreed price stays; single rooms are changed on their bookings. */
    priceLocked(type) {
        return this.props.record.data.state === "confirmed" && type.blocked > 0;
    }

    update(type, key, value) {
        const number = Math.max(key === "rooms" ? Math.round(Number(value)) || 0 : Number(value) || 0, 0);
        const plan = this.state.types
            .map((each) => ({ type: each.id, ...this.entry(each), ...(each.id === type.id ? { [key]: number } : {}) }))
            .filter((entry) => entry.rooms || entry.price);
        return this.props.record.update({ [this.props.name]: plan });
    }
}

registry.category("fields").add("hotel_room_plan", { component: RoomPlanField, supportedTypes: ["json"] });
