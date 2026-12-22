import { Component, useState } from "@odoo/owl";
import { Dropdown } from "@web/core/dropdown/dropdown";
import { DropdownItem } from "@web/core/dropdown/dropdown_item";
import { user } from "@web/core/user";
import { useAutofocus, useService } from "@web/core/utils/hooks";
import { openRecord } from "../frontdesk/frontdesk_utils";
import { timeRing } from "../stay/time_ring";

/** One open request for the people who do it: how long is left, where, what, for whom, and its next step. */
export class RequestCard extends Component {
    static template = "hotel_base.RequestCard";
    static components = { Dropdown, DropdownItem };
    static props = {
        request: Object,
        now: Number,
        step: Function, // (request, method, ...args)
        fresh: { type: Boolean, optional: true },
        desk: { type: Boolean, optional: true }, // the front desk also answers the guest and opens the stay
    };

    setup() {
        this.action = useService("action");
        this.state = useState({ busy: false, answering: false, answer: "" });
        useAutofocus({ refName: "answer" });
    }

    get ring() {
        return timeRing(this.props.request, this.props.now);
    }

    /** Green while there is time, amber in the second half, red when it is late. */
    get tone() {
        const { share, late } = this.ring;
        if (late) {
            return "var(--hms-no-show)";
        }
        return share < 0.5
            ? `color-mix(in srgb, var(--hms-tentative) ${Math.round(share * 200)}%, var(--hms-vacant))`
            : `color-mix(in srgb, var(--hms-no-show) ${Math.round((share - 0.5) * 120)}%, var(--hms-tentative))`;
    }

    get isMine() {
        return this.props.request.user_id === user.userId;
    }

    async step(method, ...args) {
        this.state.busy = true;
        try {
            await this.props.step(this.props.request, method, ...args);
        } finally {
            this.state.busy = false;
        }
    }

    answer() {
        this.state.answering = false;
        this.step("action_reply", this.state.answer);
    }

    startAnswer() {
        Object.assign(this.state, { answering: true, answer: this.props.request.reply });
    }

    open(model, id) {
        openRecord(this.action, model, id);
    }
}
