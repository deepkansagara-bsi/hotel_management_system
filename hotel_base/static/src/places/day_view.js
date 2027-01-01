import { Component, onWillStart, useState } from "@odoo/owl";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { useSetupAction } from "@web/search/action_hook";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";
import { useHotelLive } from "../live/hotel_live";

const { DateTime } = luxon;

/** One day of tables, treatments, trips and cars by time, for one outlet or all of them. */
export class HotelDayView extends Component {
    static template = "hotel_base.DayView";
    static props = { ...standardActionServiceProps };

    setup() {
        this.action = useService("action");
        this.orm = useService("orm");
        this.dialog = useService("dialog");
        this.view = useState({ day: this.props.state?.day || false, activity: this.props.state?.activity || false });
        this.state = useState({ data: null });
        useSetupAction({ getLocalState: () => ({ ...this.view }) });
        useHotelLive((event) => {
            if (event.res_model === "hotel.reservation") {
                this.load();
            }
        });
        onWillStart(() => this.load());
    }

    async load() {
        this.state.data = await this.orm.call("hotel.reservation", "get_day_data", [this.view.day, this.view.activity]);
        this.view.day = this.state.data.day;
    }

    show(changes) {
        Object.assign(this.view, changes);
        return this.load();
    }

    step(days) {
        return this.show({ day: DateTime.fromISO(this.view.day).plus({ days }).toISODate() });
    }

    /** The booking form in a dialog: a new one (for a guest or a walk-in name), or one to move or change. */
    open(id) {
        const context = id ? {} : { default_start: this.state.data.new_start };
        if (this.state.data.active) {
            context.default_activity_id = this.state.data.active;
        }
        return this.action.doAction(
            {
                type: "ir.actions.act_window",
                name: id ? _t("Booking") : _t("New booking"),
                res_model: "hotel.reservation",
                res_id: id || false,
                views: [[false, "form"]],
                target: "new",
                context,
            },
            { onClose: () => this.load() }
        );
    }

    /** A tap beside "Move" must not cancel a guest's table: ask first. */
    confirm(body, method, id) {
        this.dialog.add(ConfirmationDialog, { body, confirm: () => this.run(method, id), cancel: () => {} });
    }

    cancelBooking(id) {
        this.confirm(_t("Cancel this booking?"), "action_cancel", id);
    }

    giveBack(id) {
        this.confirm(_t("Give the whole price back?"), "action_give_back", id);
    }

    async run(method, id) {
        await this.orm.call("hotel.reservation", method, [[id]]);
        await this.load();
    }
}

registry.category("actions").add("hotel_day_view", HotelDayView);
