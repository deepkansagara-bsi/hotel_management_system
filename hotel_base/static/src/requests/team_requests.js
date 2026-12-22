import { Component, useRef } from "@odoo/owl";
import { chime } from "./chime";
import { RequestCard } from "./request_card";
import { useGlide, useRequests } from "./use_requests";

/** The open guest requests of one team, for a work screen of that team (e.g. the housekeepers' phone). Nothing when there are none. */
export class TeamRequests extends Component {
    static template = "hotel_base.TeamRequests";
    static components = { RequestCard };
    static props = { team: String };

    setup() {
        this.requests = useRequests({
            team: this.props.team,
            onNew: () => {
                navigator.vibrate?.([80, 60, 80]);
                chime.play();
            },
        });
        this.data = this.requests.state;
        this.root = useRef("root");
        useGlide(this.root, "[data-id]");
    }

    get open() {
        return this.data.requests.filter((request) => request.state !== "done");
    }
}
