import { Component, useState } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { AlertDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { deserializeDateTime } from "@web/core/l10n/dates";
import { _t } from "@web/core/l10n/translation";
import { normalize } from "@web/core/l10n/utils";
import { useService } from "@web/core/utils/hooks";
import { Input } from "@point_of_sale/app/components/inputs/input/input";

/** Picks an in-house room (checked-in booking) for the current order. */
export class HotelRoomDialog extends Component {
    static template = "hotel_pos.HotelRoomDialog";
    static components = { Dialog, Input };
    static props = {
        rows: Array,
        roomId: { type: [Number, { value: false }], optional: true },
        getPayload: Function,
        close: Function,
    };

    setup() {
        this.ui = useService("ui");
        this.dialog = useService("dialog");
        this.state = useState({ query: "" });
    }

    get filteredRows() {
        const query = normalize(this.state.query.trim());
        return this.props.rows.filter(
            (row) => !query || normalize(`${row.room} ${row.guest}`).includes(query)
        );
    }

    stay(row) {
        const format = (value) => deserializeDateTime(value).toFormat("d LLL");
        return `${format(row.check_in)} → ${format(row.check_out)}`;
    }

    select(row) {
        if (row.blacklisted) {
            this.dialog.add(AlertDialog, {
                title: _t("Room charge not allowed"),
                body: _t("%(guest)s is blacklisted. %(reason)s Please ask for another payment method.", {
                    guest: row.guest,
                    reason: row.blacklist_reason,
                }),
            });
            return;
        }
        this.confirm(row);
    }

    confirm(payload) {
        this.props.getPayload(payload);
        this.props.close();
    }
}
