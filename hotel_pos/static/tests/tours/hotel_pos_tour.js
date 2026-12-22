import * as Chrome from "@point_of_sale/../tests/pos/tours/utils/chrome_util";
import * as Dialog from "@point_of_sale/../tests/generic_helpers/dialog_util";
import * as PaymentScreen from "@point_of_sale/../tests/pos/tours/utils/payment_screen_util";
import * as ProductScreen from "@point_of_sale/../tests/pos/tours/utils/product_screen_util";
import * as ReceiptScreen from "@point_of_sale/../tests/pos/tours/utils/receipt_screen_util";
import { registry } from "@web/core/registry";

function pickRoom(search) {
    return [
        {
            content: "search the in-house room",
            trigger: ".modal-header input",
            run: `edit ${search}`,
        },
        {
            content: "the guest is listed with a VIP badge",
            trigger: ".o_hotel_pos_room_row:contains('Hotel Guest') .badge:contains('VIP')",
        },
        {
            content: "choose room 204",
            trigger: ".o_hotel_pos_room_row:contains('204')",
            run: "click",
        },
    ];
}

registry.category("web_tour.tours").add("hotel_pos_charge_to_room", {
    steps: () =>
        [
            Chrome.startPoS(),
            Dialog.confirm("Open Register"),
            ProductScreen.clickDisplayedProduct("Desk Organizer"),
            // Room service: tag the order with the room first.
            {
                content: "open the room picker",
                trigger: ".o_hotel_pos_room_button",
                run: "click",
            },
            {
                content: "unknown search shows the empty state",
                trigger: ".modal-header input",
                run: "edit 999",
            },
            {
                content: "friendly empty state",
                trigger: ".modal-body:contains('Only checked-in guests can charge to their room')",
            },
            pickRoom("Hotel"),
            {
                content: "the order shows the room",
                trigger: ".o_hotel_pos_room_button:contains('Room 204')",
            },
            ProductScreen.clickPayButton(),
            PaymentScreen.clickPaymentMethod("Charge to Room"),
            pickRoom("204"),
            PaymentScreen.clickValidate(),
            ReceiptScreen.receiptIsThere(),
            {
                content: "the receipt shows the room",
                trigger: ".pos-receipt .o_hotel_pos_receipt_room:contains('Room 204')",
            },
        ].flat(),
});

registry.category("web_tour.tours").add("hotel_pos_room_service_qr", {
    steps: () =>
        [
            Chrome.startPoS(),
            {
                content: "the room-service order from the QR code waits in the till",
                trigger: ".pos-topheader .floating-order-container:contains('Room 204')",
                run: "click",
            },
            {
                content: "it holds what the guest ordered",
                trigger: ".orderline:contains('Desk Organizer')",
            },
            ProductScreen.clickPayButton(),
            PaymentScreen.clickPaymentMethod("Charge to Room"),
            PaymentScreen.clickValidate(),
            ReceiptScreen.receiptIsThere(),
            {
                content: "the receipt shows the room",
                trigger: ".pos-receipt .o_hotel_pos_receipt_room:contains('Room 204')",
            },
        ].flat(),
});
