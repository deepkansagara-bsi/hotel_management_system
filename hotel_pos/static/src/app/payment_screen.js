import { patch } from "@web/core/utils/patch";
import { PaymentScreen } from "@point_of_sale/app/screens/payment_screen/payment_screen";

patch(PaymentScreen.prototype, {
    async addNewPaymentLine(paymentMethod) {
        const order = this.currentOrder;
        // A room-service order from the room's QR code already carries its room: no need to ask again.
        const roomFromQr = order.source === "mobile" && order.hotel_booking_id;
        if (paymentMethod.hotel_charge_to_room && !roomFromQr && !(await this.pos.selectHotelRoom(order))) {
            return false;
        }
        return super.addNewPaymentLine(...arguments);
    },
});
