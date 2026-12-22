import { Component, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { browser } from "@web/core/browser/browser";
import { _t } from "@web/core/l10n/translation";
import { useService } from "@web/core/utils/hooks";
import { standardFieldProps } from "@web/views/fields/standard_field_props";

/** A foreign guest record in the order the government portal asks for it: one press copies one box. */
export class HotelCopySheet extends Component {
    static template = "hotel_base.CopySheet";
    static props = { ...standardFieldProps };

    setup() {
        this.notification = useService("notification");
        this.state = useState({ copied: {} });
    }
    get groups() {
        return this.props.record.data[this.props.name] || [];
    }
    get progress() {
        const rows = this.groups.flatMap((group) => group.rows).filter((row) => row.value);
        const done = rows.filter((row) => this.isCopied(row)).length;
        return { done, total: rows.length, share: rows.length ? done / rows.length : 0 };
    }
    /** A box stays ticked only while the value it was copied from has not changed. */
    isCopied(row) {
        return this.state.copied[row.label] === row.value;
    }
    async copy(row, ev) {
        const button = ev.currentTarget;
        try {
            await browser.navigator.clipboard.writeText(row.value);
        } catch {
            this.notification.add(_t("The browser does not allow copying here: select the text instead."), { type: "warning" });
            return;
        }
        this.state.copied[row.label] = row.value;
        // Keyboard: on to the next box still to be typed
        const buttons = [...button.closest(".o_hms_sheet").querySelectorAll("button.o_hms_sheet_row:not(:disabled)")];
        buttons[buttons.indexOf(button) + 1]?.focus();
    }
}
registry.category("fields").add("hotel_copy_sheet", { component: HotelCopySheet, supportedTypes: ["json"] });
