import { Component, onMounted, onWillStart, onWillUnmount, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { useHotelLive } from "@hotel_base/live/hotel_live";
import { useSetupAction } from "@web/search/action_hook";
import { Layout } from "@web/search/layout";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";
import { HOUSEKEEPING_STATES } from "@hotel_base/shell/room_states";

const TASK_MODEL = "hotel.housekeeping.task";
const REFRESH_MS = 30000;

export class HousekeepingBoard extends Component {
    static template = "hotel_housekeeping.HousekeepingBoard";
    static components = { Layout };
    static props = { ...standardActionServiceProps };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.housekeepingStates = HOUSEKEEPING_STATES;
        this.states = Object.entries(HOUSEKEEPING_STATES).map(([key, values]) => ({ key, ...values }));
        this.state = useState({
            rooms: [],
            isSupervisor: false,
            uid: false,
            busyRoomId: false,
            updatedAt: "",
            filters: { floor: "", state: "", mine: false, ...this.props.state?.filters },
        });
        useSetupAction({ getLocalState: () => ({ filters: this.state.filters }) });
        onWillStart(() => this.load());
        useHotelLive(() => this.load());
        onMounted(() => (this.timer = setInterval(() => !document.hidden && this.load(), REFRESH_MS)));
        onWillUnmount(() => clearInterval(this.timer));
    }

    async load() {
        const data = await this.orm.call(TASK_MODEL, "get_board_data", []);
        Object.assign(this.state, {
            rooms: data.rooms,
            isSupervisor: data.is_supervisor,
            uid: data.uid,
            updatedAt: luxon.DateTime.local().toFormat("HH:mm"), // same 24-hour format as the dashboards
        });
    }

    get floors() {
        const floors = new Map();
        for (const room of this.state.rooms) {
            floors.set(room.floor_id, room.floor);
        }
        return [...floors].map(([id, name]) => ({ id, name }));
    }

    /** Rooms matching floor and "my tasks": the state counts are computed on these. */
    get scopedRooms() {
        const { floor, mine } = this.state.filters;
        return this.state.rooms.filter(
            (room) =>
                (!floor || String(room.floor_id) === floor) &&
                (!mine || room.task?.user_id === this.state.uid)
        );
    }

    get counts() {
        const counts = Object.fromEntries(this.states.map((s) => [s.key, 0]));
        for (const room of this.scopedRooms) {
            counts[room.state]++;
        }
        return counts;
    }

    get ready() {
        const { clean, inspected } = this.counts;
        const total = this.scopedRooms.length;
        return { count: clean + inspected, total, share: total && (100 * (clean + inspected)) / total };
    }

    get groups() {
        const stateFilter = this.state.filters.state;
        const rooms = this.scopedRooms.filter((room) => !stateFilter || room.state === stateFilter);
        return this.floors
            .map((floor) => ({ ...floor, rooms: rooms.filter((room) => room.floor_id === floor.id) }))
            .filter((group) => group.rooms.length);
    }

    toggleState(key) {
        this.state.filters.state = this.state.filters.state === key ? "" : key;
    }

    canStart(room) {
        return room.task ? room.task.state === "todo" && room.task.can_edit : room.state === "dirty";
    }

    async run(room, method) {
        this.state.busyRoomId = room.id;
        try {
            if (room.task) {
                await this.orm.call(TASK_MODEL, method, [[room.task.id]]);
            } else {
                await this.orm.call("hotel.room", "action_start_housekeeping", [[room.id]]);
            }
            await this.load();
        } finally {
            this.state.busyRoomId = false;
        }
    }

    async reportIssue(room) {
        const action = room.task
            ? await this.orm.call(TASK_MODEL, "action_report_issue", [[room.task.id]])
            : {
                  type: "ir.actions.act_window",
                  res_model: "maintenance.request",
                  views: [[false, "form"]],
                  context: { default_hotel_room_id: room.id },
              };
        this.action.doAction(action);
    }

    async openIssues(room) {
        this.action.doAction(await this.orm.call("hotel.room", "action_view_maintenance_requests", [[room.id]]));
    }

    openTask(room) {
        if (room.task) {
            this.action.doAction({
                type: "ir.actions.act_window",
                res_model: TASK_MODEL,
                res_id: room.task.id,
                views: [[false, "form"]],
            });
        }
    }
}

registry.category("actions").add("hotel_housekeeping.board", HousekeepingBoard);
