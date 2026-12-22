import { Component, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { imageUrl } from "@web/core/utils/urls";
import { standardWidgetProps } from "@web/views/widgets/standard_widget_props";

/** Picture of the first record behind a relational field, or of the record itself for any other field. */
export function recordImage(record, fieldName, image) {
    const { relation } = record.fields[fieldName] || {};
    if (!relation) {
        return record.resId && imageUrl(record.resModel, record.resId, image);
    }
    const value = record.data[fieldName];
    const id = value?.currentIds ? value.currentIds[0] : value?.id;
    return id && imageUrl(relation, id, image);
}

/**
 * Picture for form headers and kanban cards, of a linked record or (without `field`) of the record itself:
 * <widget name="hotel_photo" options="{'field': 'room_type_id', 'image': 'image_1024'}"/>
 */
export class RecordPhoto extends Component {
    static template = "hotel_base.RecordPhoto";
    static props = { ...standardWidgetProps, field: { type: String, optional: true }, image: String };

    setup() {
        this.state = useState({ brokenUrl: "" });
    }

    get url() {
        const url = recordImage(this.props.record, this.props.field, this.props.image);
        return url !== this.state.brokenUrl && url;
    }
}

registry.category("view_widgets").add("hotel_photo", {
    component: RecordPhoto,
    extractProps: ({ options }) => ({ field: options.field, image: options.image || "image_1024" }),
});
