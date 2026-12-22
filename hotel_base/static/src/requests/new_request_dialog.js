import { Component, onWillStart, useState } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { useAutofocus, useService } from "@web/core/utils/hooks";

/**
 * What a guest asks for by phone or at the desk: room, wish, send. With `roomId` the room is chosen already.
 *     dialog.add(NewRequestDialog, { roomId })
 */
export class NewRequestDialog extends Component {
    static template = "hotel_base.NewRequestDialog";
    static components = { Dialog };
    static props = { close: Function, roomId: { type: Number, optional: true } };

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.state = useState({ search: "", room: null, types: [], type: null, quantity: 1, note: "", wantedAt: "", busy: false });
        useAutofocus({ refName: "search" });
        useAutofocus({ refName: "note" });
        onWillStart(async () => {
            this.rooms = await this.orm.call("hotel.request", "get_rooms_in_house");
            const room = this.rooms.find((each) => each.id === this.props.roomId);
            if (room) {
                await this.pickRoom(room);
            }
        });
    }

    get found() {
        const search = this.state.search.trim().toLowerCase();
        return this.rooms.filter((room) => room.name.toLowerCase().startsWith(search) || room.guest.toLowerCase().includes(search));
    }

    async pickRoom(room) {
        const { types, story } = await this.orm.call("hotel.request", "get_offered", [room.booking_id]);
        this.hotelNow = story.now;
        Object.assign(this.state, { room, types, type: null });
    }

    pickType(type) {
        const day = this.hotelNow.slice(0, 10), next = new Date(Date.parse(day) + 864e5).toISOString().slice(0, 10);
        Object.assign(this.state, {
            type, quantity: 1, note: "",
            wantedAt: !type.ask_time ? "" : !type.rings ? this.hotelNow : this.hotelNow.slice(11) < "07:00" ? `${day}T07:00` : `${next}T07:00`,
        });
    }

    async save() {
        const { room, type, quantity, note, wantedAt } = this.state;
        this.state.busy = true;
        try {
            await this.orm.call("hotel.request", "create_for_guest", [room.booking_id, room.id, type.id, quantity, note, wantedAt || false]);
            this.props.close();
        } finally {
            this.state.busy = false;
        }
    }
}
