import { Component, onWillStart, onWillUnmount, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { user } from "@web/core/user";
import { useService } from "@web/core/utils/hooks";
import { chime } from "./chime";
import { useRequestChanges } from "./use_requests";

const REPEAT = 4000;

/**
 * Wake-up calls ring on every screen of the front desk, wherever its user is in the system, at the second the guest chose, until
 * someone has called. Made small it is silent and out of the way until the next call is due. The screen keeps the time itself; a change by a colleague stops it everywhere.
 */
export class HotelCalls extends Component {
    static template = "hotel_base.HotelCalls";
    static props = {};

    setup() {
        this.orm = useService("orm");
        this.state = useState({ calls: [], ringing: [], small: false });
        this.load = this.load.bind(this);
        useRequestChanges(() => this.isDesk && this.load());
        onWillStart(async () => {
            this.isDesk = await user.hasGroup("hotel_base.group_hotel_receptionist");
            if (this.isDesk) {
                this.load(); // not awaited: the web client does not wait for it
            }
        });
        onWillUnmount(() => (clearTimeout(this.timer), clearInterval(this.bell)));
    }

    async load() {
        const { now, calls } = await this.orm.silent.call("hotel.request", "get_calls");
        this.skew = now - Date.now();
        this.state.calls = calls;
        this.check();
    }

    check() {
        clearTimeout(this.timer);
        const now = Date.now() + this.skew;
        const ringing = this.state.calls.filter((call) => call.start <= now);
        if (ringing.some((call) => !this.state.ringing.some((known) => known.id === call.id))) {
            this.state.small = false;
        }
        this.state.ringing = ringing;
        const next = this.state.calls.find((call) => call.start > now);
        // Read again at the latest every hour: calls of the next 24 hours are known here
        this.timer = setTimeout(() => (next && next.start <= Date.now() + this.skew ? this.check() : this.load()), Math.min(next ? next.start - now + 50 : 36e5, 36e5));
        clearInterval(this.bell);
        if (ringing.length) {
            this.sound();
            this.bell = setInterval(() => this.sound(), REPEAT);
        }
    }

    sound() {
        if (!this.state.small) {
            chime.call();
        }
    }

    async step(call, method) {
        this.state.calls = this.state.calls.filter((each) => each.id !== call.id);
        this.check();
        try {
            await this.orm.call("hotel.request", method, [[call.id]]);
        } finally {
            await this.load();
        }
    }
}

registry.category("main_components").add("HotelCalls", { Component: HotelCalls });
