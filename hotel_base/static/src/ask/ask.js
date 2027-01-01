import { Component, onWillStart, useState } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { user } from "@web/core/user";
import { useAutofocus, useService } from "@web/core/utils/hooks";

const FIRST = 6; // ready questions shown before "More"

/** The question box of the back office (hotel.assistant): one question at a time, the answers of this session kept. */
class AskDialog extends Component {
    static template = "hotel_base.AskDialog";
    static components = { Dialog };
    static props = { history: Array, close: Function };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.title = _t("Ask the hotel");
        this.input = useAutofocus();
        this.history = useState(this.props.history);
        this.state = useState({ text: "", ready: [], all: false, busy: false });
        onWillStart(async () => {
            this.state.ready = await this.orm.silent.call("hotel.assistant", "ready_questions", []);
        });
    }

    get ready() {
        return this.state.all ? this.state.ready : this.state.ready.slice(0, FIRST);
    }

    async ask(text) {
        const question = text.trim();
        if (!question || this.state.busy) {
            return;
        }
        this.state.busy = true;
        this.state.text = "";
        try {
            const card = await this.orm.silent.call("hotel.assistant", "ask", [question]);
            this.history.unshift({ ...card, question, id: this.history.length + 1 });
        } catch (error) {
            this.state.text = question; // not lost: it can be sent again
            throw error;
        } finally {
            this.state.busy = false;
            this.input.el?.focus();
        }
    }

    open(card) {
        this.props.close();
        this.action.doAction(card.action);
    }
}

export const hotelAskService = {
    dependencies: ["dialog"],
    start(env, { dialog }) {
        const history = []; // of this session, newest first
        return { open: () => dialog.add(AskDialog, { history }) };
    },
};
registry.category("services").add("hotel_ask", hotelAskService);

class AskSystray extends Component {
    static template = "hotel_base.AskSystray";
    static props = {};

    setup() {
        this.ask = useService("hotel_ask");
        this.state = useState({ shown: false });
        onWillStart(async () => (this.state.shown = await user.hasGroup("hotel_base.group_hotel_receptionist")));
    }
}
registry.category("systray").add("hotel_base.ask", { Component: AskSystray }, { sequence: 30 });
