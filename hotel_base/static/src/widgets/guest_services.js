import { Component } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardFieldProps } from "@web/views/fields/standard_field_props";

/** Smart buttons for the guest services a booking really has: [{model, icon, label, count}]. */
export class GuestServicesField extends Component {
    static template = "hotel_base.GuestServicesField";
    static props = { ...standardFieldProps };

    setup() {
        this.action = useService("action");
    }

    open(service) {
        this.action.doAction({
            type: "ir.actions.act_window", name: service.label, res_model: service.model,
            domain: [["booking_id", "=", this.props.record.resId]], views: [[false, "list"], [false, "form"]],
            context: { default_booking_id: this.props.record.resId },
        });
    }
}

registry.category("fields").add("hotel_guest_services", {
    component: GuestServicesField,
    displayName: _t("Guest services"),
    supportedTypes: ["json"],
});
