import { Component } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardFieldProps } from "@web/views/fields/standard_field_props";
import { openRecord } from "../frontdesk/frontdesk_utils";

/** The lantern of a booking, hanging: <field name="guest_lantern" widget="hotel_lantern"/>. Dark until the stay is confirmed. */
export class LanternField extends Component {
    static template = "hotel_base.LanternField";
    static props = { ...standardFieldProps };

    get lantern() {
        return this.props.record.data[this.props.name];
    }
}

registry.category("fields").add("hotel_lantern", {
    component: LanternField,
    displayName: _t("Lantern of the stay"),
    supportedTypes: ["json"],
    listViewWidth: 48,
});

/** Lanterns on a string: [{id, url, lit, title, text}]. One that gets lit takes its time to glow. */
export class LanternString extends Component {
    static template = "hotel_base.LanternString";
    static props = { lanterns: Array, gap: { type: Number, optional: true }, onPick: Function };
    static defaultProps = { gap: 1 }; // the most room for one lantern, as a share of the string: fewer hang together in the middle

    get hung() {
        const { lanterns } = this.props;
        const gap = Math.min(1 / lanterns.length, this.props.gap);
        return lanterns.map((lantern, i) => {
            const at = 0.5 + (i - (lanterns.length - 1) / 2) * gap;
            const tip = JSON.stringify({ title: lantern.title, text: lantern.text }); // the tooltip service takes text
            return { ...lantern, tip, style: `--at: ${at * 100}%; --drop: ${4 * at * (1 - at)}; --i: ${i % 5}` };
        });
    }
}

/** Every stay of a guest as a string of lights: <field name="hotel_lanterns" widget="hotel_lantern_string"/>. */
export class LanternStringField extends Component {
    static template = "hotel_base.LanternStringField";
    static components = { LanternString };
    static props = { ...standardFieldProps };

    setup() {
        this.action = useService("action");
    }

    open(lantern) {
        openRecord(this.action, "hotel.booking", lantern.id);
    }
}

registry.category("fields").add("hotel_lantern_string", {
    component: LanternStringField,
    displayName: _t("Lanterns of all stays"),
    supportedTypes: ["json"],
});
