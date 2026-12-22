import { Component, onMounted, onWillUpdateProps, onWillUnmount, useEffect, useRef, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardFieldProps } from "@web/views/fields/standard_field_props";
import { skyColours, skyRibbon } from "@hotel_base/stay/sky_ribbon";

const HOUR = 3600e3;
const time = (iso) => Date.parse(iso + "Z"); // hotel time, see sky_ribbon.js

/** The sky ribbon (stay/sky_ribbon.js) as a component. */
export class SkyRibbon extends Component {
    static template = "hotel_base.SkyRibbon";
    static props = { story: Object, height: { type: Number, optional: true }, compact: { type: Boolean, optional: true } };

    setup() {
        const root = useRef("root");
        let ribbon;
        useEffect(
            () => {
                const { story, height, compact } = this.props;
                ribbon ? ribbon.update(story) : (ribbon = skyRibbon(root.el, story, { height, compact, ...(compact && { dayWidth: 0 }) })); // small ones always fit
            },
            () => [JSON.stringify(this.props.story)]
        );
        onWillUnmount(() => ribbon?.destroy());
    }
}

/** Lantern and sky of a booking, fetched when it is shown: room panel, tape chart. */
export class StaySky extends Component {
    static template = "hotel_base.StaySky";
    static components = { SkyRibbon };
    static props = { bookingId: Number };

    setup() {
        this.orm = useService("orm");
        this.state = useState({ stay: null });
        onMounted(() => this.load(this.props.bookingId));
        onWillUpdateProps(({ bookingId }) => bookingId !== this.props.bookingId && this.load(bookingId));
    }

    async load(bookingId) {
        [this.state.stay] = await this.orm.silent.read("hotel.booking", [bookingId], ["guest_lantern", "sky_story"]);
    }
}

/** <field name="sky_story" widget="hotel_sky_ribbon" options="{'height': 150}"/> */
export class SkyRibbonField extends Component {
    static template = "hotel_base.SkyRibbonField";
    static components = { SkyRibbon };
    static props = { ...standardFieldProps, height: { type: Number, optional: true } };
}

registry.category("fields").add("hotel_sky_ribbon", {
    component: SkyRibbonField,
    displayName: _t("Sky of the stay"),
    supportedTypes: ["json"],
    extractProps: ({ options }) => ({ height: options.height }),
});

/** Days and nights of a stay in one small strip, light enough for a long list: nights are dark, tonight is marked. */
export class SkyStripField extends Component {
    static template = "hotel_base.SkyStripField";
    static props = { ...standardFieldProps };

    get strip() {
        const story = this.props.record.data[this.props.name];
        if (!story) {
            return false;
        }
        const start = time(story.start), end = time(story.end), now = time(story.now);
        const at = (moment) => ((moment - start) / (end - start)) * 100;
        const stops = Math.min(Math.ceil((end - start) / (2 * HOUR)), 90);
        const colours = Array.from({ length: stops + 1 }, (_, i) => skyColours(story, start + ((end - start) * i) / stops));
        const band = (index) => `linear-gradient(90deg, ${colours.map((sky) => sky[index]).join(",")})`;
        const nights = story.days.length - 1;
        return {
            nights,
            style: `--sky: ${band(0)}; --glow: ${band(2)}`,
            moons: nights > 10 ? [] : story.days.slice(0, -1).map((day) => at(time(day.date) + 24 * HOUR)),
            now: now > start && now < end && at(now),
            title: nights === 1 ? _t("1 night") : nights ? _t("%s nights", nights) : _t("Day use"),
        };
    }
}

registry.category("fields").add("hotel_sky_strip", {
    component: SkyStripField,
    displayName: _t("Nights of the stay"),
    supportedTypes: ["json"],
    listViewWidth: [120, 150],
});
