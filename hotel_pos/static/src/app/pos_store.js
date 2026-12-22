import { patch } from "@web/core/utils/patch";
import { _t } from "@web/core/l10n/translation";
import { PosStore } from "@point_of_sale/app/services/pos_store";
import { makeAwaitable } from "@point_of_sale/app/utils/make_awaitable_dialog";
import { HotelRoomDialog } from "./hotel_room_dialog";

const roomName = (room) => _t("Room %s", room.name);

patch(PosStore.prototype, {
    async afterProcessServerData() {
        await super.afterProcessServerData(...arguments);
        // The order itself arrives with the open-order synchronisation; this tells the waiter about it.
        this.data.connectWebSocket("HOTEL_ROOM_SERVICE", ({ room }) =>
            this.notification.add(_t("New room-service order from %s.", roomName({ name: room })), {
                type: "warning",
                sticky: true,
            })
        );
    },
    getOrderData(order, reprint) {
        return { ...super.getOrderData(order, reprint), hotel_room: order.hotel_room_id?.name || "" };
    },
    get hotelChargeToRoom() {
        return this.config.payment_method_ids.some((method) => method.hotel_charge_to_room);
    },
    /**
     * Ask for an in-house room (fresh from the server) and link the order to it:
     * the booking guest becomes the customer, so a room charge lands on their account.
     * @returns {Promise<boolean>} whether the order now has a room
     */
    async selectHotelRoom(order = this.getOrder()) {
        const rows = await this.data.call("hotel.booking", "get_pos_in_house_rooms", []);
        const row = await makeAwaitable(this.dialog, HotelRoomDialog, {
            rows,
            roomId: order.hotel_room_id?.id || false,
        });
        if (row === null) {
            if (order.floating_order_name === roomName(order.hotel_room_id)) {
                order.floating_order_name = "";
            }
            order.update({ hotel_booking_id: false, hotel_room_id: false });
        }
        if (!row) {
            return false;
        }
        const [[booking], [room]] = await Promise.all([
            this.data.read("hotel.booking", [row.booking_id]),
            this.data.read("hotel.room", [row.room_id]),
        ]);
        order.setPartner(booking.partner_id);
        order.update({ hotel_booking_id: booking, hotel_room_id: room });
        if (!order.table_id) {
            // Room-service orders are named after the room on kitchen tickets and displays.
            order.floating_order_name = roomName(room);
        }
        return true;
    },
});
