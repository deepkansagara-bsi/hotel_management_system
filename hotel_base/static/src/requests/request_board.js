import { Component, useEffect, useRef, useState } from "@odoo/owl";
import { useHotkey } from "@web/core/hotkeys/hotkey_hook";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { useHotelLive } from "../live/hotel_live";
import { useSetupAction } from "@web/search/action_hook";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";
import { openRecord } from "../frontdesk/frontdesk_utils";
import { skyRibbon } from "../stay/sky_ribbon";
import { timeRing } from "../stay/time_ring";
import { chime } from "./chime";
import { NewRequestDialog } from "./new_request_dialog";
import { RequestCard } from "./request_card";
import { useGlide, useRequests } from "./use_requests";

const { DateTime } = luxon;

/** Every guest request of the house, live: what waits, who is on the way, what is done today. */
export class RequestBoard extends Component {
    static template = "hotel_base.RequestBoard";
    static components = { RequestCard };
    static props = { ...standardActionServiceProps };

    setup() {
        this.action = useService("action");
        this.dialog = useService("dialog");
        this.teams = [
            { key: "", label: _t("All") },
            { key: "front_desk", label: _t("Front desk") },
            { key: "housekeeping", label: _t("Housekeeping") },
            { key: "maintenance", label: _t("Maintenance") },
        ];
        this.view = useState({ team: this.props.state?.team || "", column: "new", chime: chime.isOn });
        this.requests = useRequests({ onNew: () => chime.play() });
        this.data = this.requests.state;
        useHotelLive((event) => event.res_model === "hotel.request"); // its card is right here
        useSetupAction({ getLocalState: () => ({ team: this.view.team }) });

        this.root = useRef("root");
        useGlide(this.root, "[data-id]");
        const sky = useRef("sky");
        useEffect((el, story) => {
            if (el && story) {
                const ribbon = skyRibbon(el, story, { height: 84, dayWidth: 640 });
                return () => ribbon.destroy();
            }
        }, () => [sky.el, this.data.story]);

        useHotkey("n", () => this.addRequest());
        useHotkey("m", () => this.toggleChime());
        this.teams.forEach((team, index) => useHotkey(String(index + 1), () => (this.view.team = team.key)));
        for (const [key, across, down] of [["arrowleft", -1, 0], ["arrowright", 1, 0], ["arrowup", 0, -1], ["arrowdown", 0, 1]]) {
            useHotkey(key, () => this.moveFocus(across, down), { allowRepeat: true });
        }
        useHotkey("enter", () => this.focused?.querySelector(".o_hrq_step")?.click(), {
            isAvailable: () => document.activeElement.matches(".o_hrq_card"),
        });
    }

    // ------------------------------------------------------------------
    // What is shown
    // ------------------------------------------------------------------
    get shown() {
        return this.data.requests.filter((request) => !this.view.team || request.team === this.view.team);
    }

    isPlanned(request) {
        return request.state === "new" && timeRing(request, this.data.now).planned;
    }

    get columns() {
        const shown = this.shown;
        return [
            { key: "new", title: _t("New"), empty: _t("Nobody is waiting."), requests: shown.filter((r) => r.state === "new" && !this.isPlanned(r)) },
            { key: "accepted", title: _t("On the way"), empty: _t("Nobody is on the way right now."), requests: shown.filter((r) => r.state === "accepted") },
            { key: "done", title: _t("Done today"), empty: _t("What is done today is listed here."), requests: shown.filter((r) => r.state === "done") },
        ];
    }

    get planned() {
        return this.shown.filter((request) => this.isPlanned(request));
    }

    waiting(team) {
        return this.data.requests.filter((r) => r.state === "new" && !this.isPlanned(r) && (!team || r.team === team)).length;
    }

    get summary() {
        const late = this.shown.filter((r) => r.state !== "done" && timeRing(r, this.data.now).late).length;
        return [
            late && (late === 1 ? _t("1 is late") : _t("%s are late", late)),
            this.data.doneToday ? _t("%s done today", this.data.doneToday) : _t("Nothing done yet today"),
            this.data.average !== false && _t("%s min on average", this.data.average),
        ].filter(Boolean);
    }

    doneTime(request) {
        return DateTime.fromMillis(request.done_at).toFormat("HH:mm");
    }

    doneMinutes(request) {
        return Math.max(Math.round((request.done_at - request.start) / 60e3), 0);
    }

    // ------------------------------------------------------------------
    // Steps
    // ------------------------------------------------------------------
    addRequest() {
        this.dialog.add(NewRequestDialog, {});
    }

    toggleChime() {
        this.view.chime = chime.toggle();
    }

    openRequest(request) {
        openRecord(this.action, "hotel.request", request.id);
    }

    get focused() {
        return this.root.el?.contains(document.activeElement) && document.activeElement.closest(".o_hrq_card");
    }

    moveFocus(across, down) {
        const columns = [...this.root.el.querySelectorAll(".o_hrq_column")]
            .map((column) => [...column.querySelectorAll(".o_hrq_card")]).filter((cards) => cards.length);
        const current = this.focused;
        const column = Math.max(columns.findIndex((cards) => cards.includes(current)), 0);
        const row = columns[column]?.indexOf(current) ?? -1;
        const next = columns[Math.min(Math.max(column + (current ? across : 0), 0), columns.length - 1)];
        next?.[Math.min(Math.max(row + (current ? down : 1), 0), next.length - 1)].focus();
    }
}

registry.category("actions").add("hotel_request_board", RequestBoard);
