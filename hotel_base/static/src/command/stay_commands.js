import { _t } from "@web/core/l10n/translation";
import { deserializeDateTime } from "@web/core/l10n/dates";
import { DefaultCommandItem } from "@web/core/commands/command_palette";
import { registry } from "@web/core/registry";
import { user } from "@web/core/user";
import { Component } from "@odoo/owl";
import { deskSteps, formatStay, leavesToday } from "../frontdesk/frontdesk_utils";
import { HOUSEKEEPING_STATES } from "../shell/room_states";

const MIN_LETTERS = 2;

/** A step of the front desk in the command bar: the guest's lantern, what happens, for whom. */
class StayCommand extends Component {
    static template = "hotel_base.StayCommand";
    static props = { ...DefaultCommandItem.props, label: String, detail: String, icon: String, lantern: { optional: true } };
}

/** What the desk can do for a stay now: what is due first, else opening it, so that Enter never starts an early check-out. */
function staySteps(desk, booking) {
    const steps = [];
    const open = () => step(_t("Open booking"), "fa-file-text-o", desk.openBooking);
    const today = luxon.DateTime.local().endOf("day");
    const due = booking.state === "confirmed" ? deserializeDateTime(booking.check_in) <= today : booking.state === "checked_in" && leavesToday(booking);
    const step = (label, icon, run) => steps.push({ label: label.toString(), icon, run: () => run(booking) });
    if (!due) {
        open();
    }
    if (booking.state === "confirmed") {
        if (booking.id_missing) {
            step(_t("Add ID"), "fa-id-card-o", desk.editGuest);
        } else if (!booking.lines.every((line) => line.room_id)) {
            step(_t("Assign a room"), "fa-key", desk.assignRooms);
        } else if (due) {
            step(_t("Check in"), "fa-sign-in", desk.checkIn);
        }
    } else if (booking.state === "checked_in") {
        step(_t("Check out"), "fa-sign-out", desk.checkOut);
        step(_t("New request"), "fa-bell-o", desk.request);
        step(_t("Add service"), "fa-cutlery", desk.addService);
        step(_t("Change dates"), "fa-calendar", () => desk.changeStay(booking.lines[0]));
        step(_t("Change room"), "fa-exchange", () => desk.moveRoom(booking.lines[0]));
    }
    if (booking.amount_to_pay > 0 && booking.state !== "draft") {
        step(_t("Take payment"), "fa-money", desk.pay);
    }
    if (["checked_in", "checked_out"].includes(booking.state)) {
        step(_t("Bill"), "fa-print", desk.bill);
    }
    if (due) {
        open();
    }
    return steps.map((item, index) => ({ ...item, main: due ? !index || item === steps.at(-1) : !index }));
}

/** Show what a step changed on the screen under the command bar. Only Odoo's own views start again: a half filled walk-in stays. */
function refreshScreen({ bus, services: { action } }) {
    if (action.currentController?.action.type === "ir.actions.act_window") {
        return action.doAction("soft_reload");
    }
    bus.trigger("hotel:step-done");
}

function roomSteps(desk, room) {
    const steps = [];
    if (room.occupancy === "vacant") {
        steps.push({ label: _t("Walk-in"), icon: "fa-user-plus", run: () => desk.walkIn(room) });
    }
    if (["dirty", "cleaning"].includes(room.housekeeping)) {
        steps.push({ label: _t("Mark clean"), icon: "fa-check", run: () => desk.markClean(room) });
    }
    steps.push({ label: _t("Open room"), icon: "fa-bed", run: () => desk.openRoom(room) });
    return steps;
}

/**
 * "402", "sharma", "check in 402", "bill of sharma", "new request for room 305": the words of a step choose the step, the
 * others find the stay or the room. Returns {target, chosen: labels of the steps meant, empty when none was said}.
 */
export function readCommand(text, labels) {
    const small = _t("of for to in the a room guest booking").split(" ");
    const split = (label) => label.toLowerCase().split(/[\s-]+/);
    const known = new Set(labels.flatMap(split));
    const words = text.toLowerCase().split(/\s+/).filter(Boolean);
    const said = words.filter((word) => known.has(word));
    const strong = said.filter((word) => !small.includes(word));
    const having = (wanted) => labels.filter((label) => wanted.every((word) => split(label).includes(word)));
    const exact = having(said);
    return {
        target: words.filter((word) => !known.has(word) && !small.includes(word)).join(" ") || text.trim(),
        chosen: !strong.length ? [] : exact.length ? exact : having(strong),
    };
}

const LABELS = [
    _t("Add ID"), _t("Assign a room"), _t("Check in"), _t("Check out"), _t("New request"), _t("Add service"), _t("Change dates"),
    _t("Change room"), _t("Take payment"), _t("Bill"), _t("Open booking"), _t("Walk-in"), _t("Mark clean"), _t("Open room"),
];

registry.category("command_provider").add("hotel_stays", {
    async provide(env, { searchValue = "" }) {
        const { target, chosen } = readCommand(searchValue, LABELS.map(String));
        if ((target.length < MIN_LETTERS && !/\d/.test(target)) || !(await user.hasGroup("hotel_base.group_hotel_receptionist"))) {
            return [];
        }
        const { bookings, rooms } = await env.services.orm.silent.call("hotel.frontdesk", "find_stays", [target]);
        const desk = deskSteps(env.services, () => refreshScreen(env));
        const items = [
            ...bookings.flatMap((booking) => {
                const numbers = booking.lines.map((line) => line.room).filter(Boolean).join(", ");
                const steps = staySteps(desk, booking);
                return steps.map((step) => ({
                    ...step, lantern: booking.lantern,
                    detail: [numbers, booking.guest, booking.name, formatStay(booking)].filter(Boolean).join(" · "),
                }));
            }),
            ...rooms.flatMap((room) => roomSteps(desk, room).map((step) => ({
                ...step, main: true, detail: `${room.name} · ${room.type} · ${HOUSEKEEPING_STATES[room.housekeeping].label}`,
            }))),
        ];
        // The step that was said; where it is not possible now only opening is offered, never another step in its place.
        // Without one every step of the only stay found, or the main ones of several.
        const said = items.filter((item) => chosen.includes(item.label.toString()));
        const harmless = [_t("Open booking"), _t("Open room")].map(String);
        const plain = (item) => (chosen.length ? harmless.includes(item.label.toString()) : item.main || bookings.length === 1);
        return (said.length ? said : items.filter(plain))
            .slice(0, 12)
            .map(({ label, icon, detail, lantern, run }) => ({
                Component: StayCommand,
                name: searchValue, // found by the server: the palette's own filter keeps all of them, in this order
                props: { label: label.toString(), icon, detail, lantern },
                async action() {
                    await run();
                },
            }));
    },
});

const setup = registry.category("command_setup");
setup.add("default", { ...setup.get("default"), placeholder: _t("Room, guest or booking, or say it: check in 402, bill of Sharma") }, { force: true });
