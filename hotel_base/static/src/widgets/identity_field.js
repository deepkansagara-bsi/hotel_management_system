import { Component } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { standardFieldProps } from "@web/views/fields/standard_field_props";
import { recordImage } from "./record_photo";

const formatters = registry.category("formatters");

/**
 * List cell with a picture, the value in bold and a quiet second line, so one column says what three did:
 * <field name="partner_id" widget="hotel_identity" options="{'image': 'avatar_128', 'sub': ['name'], 'star': 'guest_is_vip'}"/>
 * `image_of` takes the picture from another relational field, or the lantern of a stay from `guest_lantern`; a plain char
 * field uses the record's own picture.
 */
export class IdentityField extends Component {
    static template = "hotel_base.IdentityField";
    static props = {
        ...standardFieldProps,
        image: String,
        imageOf: { type: String, optional: true },
        sub: Array,
        star: { type: String, optional: true },
        placeholder: { type: String, optional: true },
    };

    text(name) {
        const { record } = this.props;
        const value = record.data[name];
        const field = record.fields[name];
        if (value?.records) {
            return value.records.map((linked) => linked.data.display_name).join(", ");
        }
        return value ? formatters.get(field.type)(value, { field, data: record.data }) : "";
    }

    get title() {
        return this.text(this.props.name);
    }

    get subtitle() {
        return this.props.sub.map((name) => this.text(name)).filter(Boolean).join(" · ");
    }

    get isLantern() {
        return this.props.record.fields[this.props.imageOf]?.type === "json";
    }

    get url() {
        const { record, name, image, imageOf } = this.props;
        return this.isLantern ? record.data[imageOf]?.url : recordImage(record, imageOf || name, image);
    }
}

registry.category("fields").add("hotel_identity", {
    component: IdentityField,
    displayName: _t("Picture, name and details"),
    supportedTypes: ["many2one", "many2many", "char"],
    listViewWidth: [170, 340],
    relatedFields: [{ name: "display_name", type: "char" }],
    // the picture, the second line and the star load their values although their own column is hidden
    fieldDependencies: ({ options }) => [...(options.sub || []), options.star, options.image_of].filter(Boolean).map((name) => ({ name })),
    extractProps: ({ options, placeholder }) => ({
        image: options.image || "image_128",
        imageOf: options.image_of,
        sub: options.sub || [],
        star: options.star,
        placeholder,
    }),
});
