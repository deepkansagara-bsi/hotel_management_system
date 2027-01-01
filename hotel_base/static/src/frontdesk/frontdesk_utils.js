import { onMounted, onWillUnmount, useEnv, useState } from "@odoo/owl";
import { formatCurrency } from "@web/core/currency";
import { deserializeDateTime } from "@web/core/l10n/dates";
import { _t } from "@web/core/l10n/translation";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { useBus, useService } from "@web/core/utils/hooks";
import { NewRequestDialog } from "../requests/new_request_dialog";

const { DateTime } = luxon;

export function openRecord(action, resModel, resId) {
    return action.doAction({
        type: "ir.actions.act_window",
        res_model: resModel,
        res_id: resId,
        views: [[false, "form"]],
    });
}

/** Call `callback` every `delay` ms while the browser tab is visible, and after a step of the command bar (hotel:step-done). */
export function usePolling(callback, delay) {
    let interval;
    useBus(useEnv().bus, "hotel:step-done", () => callback());
    onMounted(() => {
        interval = setInterval(() => !document.hidden && callback(), delay);
    });
    onWillUnmount(() => clearInterval(interval));
}

/** The desk's one-click steps for a component, see deskSteps. `state.busy` is true while one runs. */
export function useDesk(reload) {
    const [orm, action, dialog, notification] = ["orm", "action", "dialog", "notification"].map((name) => useService(name));
    return deskSteps({ orm, action, dialog, notification }, reload, useState({ busy: false }));
}

/**
 * The desk's one-click steps on bookings and rooms, shared by the work lists, the room panel and the command bar.
 * `reload` runs after each step, also when it needed a dialog (e.g. the payment before a check-out).
 */
export function deskSteps({ orm, action, dialog: dialogs, notification }, reload = () => {}, state = {}) {
    async function run(model, method, id, message) {
        state.busy = true;
        try {
            const result = await orm.call(model, method, [[id]]);
            if (result && typeof result === "object" && result.type !== "ir.actions.report") {
                return action.doAction(result, { onClose: reload });
            }
            if (result) {
                await action.doAction(result); // e.g. the signed registration card after an online check-in
            }
            await reload();
            notification.add(message, { type: "success" });
        } finally {
            state.busy = false;
        }
    }
    const dialog = (xmlId, context) => action.doAction(xmlId, { additionalContext: context, onClose: reload });
    const rooms = (booking) => booking.lines.map((line) => line.room).filter(Boolean).join(", ");

    return {
        state,
        /** The step of an item that waits for the staff (hotel.frontdesk._attention). */
        settle: (item) => run(item.res_model, item.action.method, item.res_id, item.action.done),
        openItem: (item) => openRecord(action, item.res_model, item.res_id),
        checkIn: (booking) =>
            run("hotel.booking", "action_check_in", booking.id,
                _t("%(guest)s checked in to %(rooms)s", { guest: booking.guest, rooms: rooms(booking) })),
        checkOut: (booking) => {
            const confirm = () => run("hotel.booking", "action_check_out", booking.id, _t("%s checked out", booking.guest));
            if (leavesToday(booking)) {
                return confirm();
            }
            dialogs.add(ConfirmationDialog, {
                title: _t("Check out early?"),
                body: _t("%(guest)s is booked until %(date)s. All nights of the stay are charged; change the dates first to charge fewer.", {
                    guest: booking.guest, date: deserializeDateTime(booking.check_out).toFormat("cccc d LLLL"),
                }),
                confirmLabel: _t("Check out now"),
                confirm,
                cancel: () => {},
            });
        },
        assignRooms: (booking) =>
            run("hotel.booking", "action_auto_assign_rooms", booking.id, _t("Room assigned to %s", booking.guest)),
        markClean: (room) => run("hotel.room", "action_mark_clean", room.id, _t("Room %s is clean", room.name)),
        pay: (booking) => dialog("hotel_base.action_hotel_payment_wizard", { default_booking_id: booking.id }),
        addService: (booking) => dialog("hotel_base.action_hotel_add_service_wizard", { default_booking_id: booking.id }),
        moveRoom: (line) => dialog("hotel_base.action_hotel_room_move_wizard", { default_line_id: line.id }),
        changeStay: (line) => dialog("hotel_base.action_hotel_stay_change_wizard", { default_line_id: line.id }),
        bill: (booking) => action.doAction("hotel_base.action_report_hotel_bill", { additionalContext: { active_ids: [booking.id] } }),
        request: (booking) => dialogs.add(NewRequestDialog, { roomId: booking.lines[0].room_id }, { onClose: reload }),
        editGuest: (booking) => action.doAction("hotel_base.action_hotel_guest_id", { props: { resId: booking.partner_id }, onClose: reload }),
        walkIn: (room) => action.doAction("hotel_base.action_hotel_walkin", { additionalContext: { room_id: room?.id } }),
        /** The cash of the desk: the open shift, or the count that opens one. */
        shift: (shift) =>
            shift ? openRecord(action, "hotel.shift", shift.id) : dialog("hotel_base.action_hotel_shift_wizard", { default_step: "open" }),
        openBooking: (booking) => openRecord(action, "hotel.booking", booking.id),
        openRoom: (room) => openRecord(action, "hotel.room", room.id),
        openList: (name, resModel, ids) =>
            action.doAction({
                type: "ir.actions.act_window", name, res_model: resModel, domain: [["id", "in", ids]],
                views: [[false, "list"], [false, "form"]],
            }),
    };
}

export function formatMoney(amount, currencyId) {
    return formatCurrency(amount, currencyId, { digits: [69, 0] });
}

export function leavesToday(booking) {
    return deserializeDateTime(booking.check_out) < DateTime.local().endOf("day");
}

export function nightsOf(booking) {
    const [start, end] = [booking.check_in, booking.check_out].map((value) => deserializeDateTime(value).startOf("day"));
    return Math.round(end.diff(start, "days").days);
}

export function formatStay(booking) {
    const checkIn = deserializeDateTime(booking.check_in);
    const checkOut = deserializeDateTime(booking.check_out);
    const nights = nightsOf(booking);
    if (!nights) {
        return `${checkIn.toFormat("d LLL · HH:mm")}–${checkOut.toFormat("HH:mm")}`;
    }
    return `${checkIn.toFormat("d LLL")} → ${checkOut.toFormat("d LLL")} · ${
        nights === 1 ? _t("1 night") : _t("%s nights", nights)}`;
}

/** Change against an earlier period -> what to show for it; nothing when there is nothing to compare with. */
export function trendInfo(trend, unit = "") {
    if (!trend || trend.value === false) {
        return false;
    }
    const direction = Math.sign(trend.value);
    return {
        icon: { "-1": "fa-caret-down", 0: "fa-minus", 1: "fa-caret-up" }[direction],
        tone: { "-1": "down", 0: "flat", 1: "up" }[direction],
        text: `${direction > 0 ? "+" : ""}${trend.value}${unit}`,
        label: trend.label,
    };
}

/** "in 12 min", "due now", "3 h late": how a moment (server format) stands to now. */
export function dueInfo(due) {
    const minutes = Math.round(deserializeDateTime(due).diffNow("minutes").minutes);
    const size = Math.abs(minutes);
    const amount = size < 60 ? _t("%s min", size) : size < 1440 ? _t("%s h", Math.round(size / 60)) : _t("%s d", Math.round(size / 1440));
    if (!size) {
        return { late: false, text: _t("due now") };
    }
    return { late: minutes < 0, text: minutes < 0 ? _t("%s late", amount) : _t("in %s", amount) };
}

/** Float hour of the hotel settings (e.g. 14.5) -> luxon `set()` values. */
export function hourValues(floatHour) {
    return { hour: Math.floor(floatHour), minute: Math.round((floatHour % 1) * 60), second: 0, millisecond: 0 };
}
