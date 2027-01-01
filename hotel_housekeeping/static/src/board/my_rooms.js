import { Component, onMounted, onWillStart, onWillUnmount, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { useHotkey } from "@web/core/hotkeys/hotkey_hook";
import { ConnectionLostError } from "@web/core/network/rpc";
import { deserializeDateTime } from "@web/core/l10n/dates";
import { _t } from "@web/core/l10n/translation";
import { TeamRequests } from "@hotel_base/requests/team_requests";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { useHotelLive } from "@hotel_base/live/hotel_live";
import { FoundSheet, ROOM_SALE_KINDS, RoomSaleSheet, shrinkPhoto } from "./room_sheets";
import { LINEN_STEPS, LinenSheet, RefillSheet } from "./stock_sheets";

const TASK_MODEL = "hotel.housekeeping.task";
const SUPPLY_MODEL = "hotel.room.supply";
const CHECKLIST_MODEL = "hotel.housekeeping.checklist.item";
const REFRESH_MS = 60000;
const RETRY_MS = 8000;
const UNDO_MS = 20000;
const GROUPS = {
    arriving: { title: _t("Arriving today"), hint: _t("Ready before the guests come"), icon: "fa-suitcase" },
    leaving: { title: _t("Departures"), hint: _t("Guest has left or leaves today"), icon: "fa-sign-out" },
    stayover: { title: _t("Stay-overs"), hint: _t("Guest stays another night"), icon: "fa-bed" },
    other: { title: _t("Other rooms"), hint: _t("Deep cleans and extras"), icon: "fa-star-o" },
};
const ISSUE_PRESETS = [
    _t("Not working"), _t("Leak or damp"), _t("Broken or damaged"), _t("Stain or smell"), _t("Missing item"),
];

/** One tap, sent twice by a phone with a weak signal, counts once; Undo names it. */
const newToken = () => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;

/**
 * "My rooms today": the housekeeper's home screen, made for a phone. Every change is applied on the screen at once and
 * sent through a queue that waits and retries while the connection is down, so nothing is lost in a dead corridor.
 */
export class MyRooms extends Component {
    static template = "hotel_housekeeping.MyRooms";
    static components = { FoundSheet, LinenSheet, RefillSheet, RoomSaleSheet, TeamRequests };
    static props = ["*"];

    setup() {
        this.orm = useService("orm");
        this.dialog = useService("dialog");
        this.groups = GROUPS;
        this.saleKinds = Object.entries(ROOM_SALE_KINDS).map(([key, kind]) => ({ key, ...kind }));
        this.presets = ISSUE_PRESETS;
        this.queue = [];
        this.state = useState({
            data: { name: "", open: [], finished: [], inspect: [], is_supervisor: false, today: "", catalog: {}, currency_id: 0, stock: { floors: [], take: [], linen: [] } },
            tab: "mine",
            expanded: {},
            pending: 0,
            offline: false,
            error: "",
            issue: null,
            sale: null, // { card, kind }
            found: null, // { card }, card false for a find outside the rooms
            stockSheet: "", // "refill" or "linen"
            receipt: null, // what was just sent, with Undo
        });
        useHotkey("escape", () => this.closeIssue());
        onWillStart(() => this.load());
        useHotelLive((event) => event.kind === "housekeeping" && this.load());
        onMounted(() => {
            this.timer = setInterval(() => !document.hidden && this.load(), REFRESH_MS);
            this.onOnline = () => this.flush();
            this.onLeave = (ev) => this.queue.length && ev.preventDefault();
            window.addEventListener("online", this.onOnline);
            window.addEventListener("beforeunload", this.onLeave);
        });
        onWillUnmount(() => {
            clearInterval(this.timer);
            clearTimeout(this.retry);
            clearTimeout(this.receiptTimer);
            window.removeEventListener("online", this.onOnline);
            window.removeEventListener("beforeunload", this.onLeave);
        });
    }

    // ------------------------------------------------------------------
    // Data
    // ------------------------------------------------------------------
    async load() {
        if (this.queue.length) {
            return; // the screen is ahead of the server until the queue is sent
        }
        try {
            this.state.data = await this.orm.call(TASK_MODEL, "get_my_rooms_data", []);
            this.state.offline = false;
        } catch (error) {
            if (!(error instanceof ConnectionLostError)) {
                throw error;
            }
            this.state.offline = true;
        }
    }

    /** Send a change in order; a lost connection keeps it queued and retries, any other failure is shown. */
    async send(label, model, method, args) {
        this.queue.push({ label, model, method, args });
        this.state.pending = this.queue.length;
        await this.flush();
    }

    async flush() {
        if (this.flushing) {
            return;
        }
        this.flushing = true;
        clearTimeout(this.retry);
        while (this.queue.length) {
            const { label, model, method, args } = this.queue[0];
            try {
                await this.orm.call(model, method, args);
                this.state.offline = false;
            } catch (error) {
                if (error instanceof ConnectionLostError) {
                    this.state.offline = true;
                    this.retry = setTimeout(() => this.flush(), RETRY_MS);
                    break;
                }
                this.state.error = _t("%(label)s was not saved: %(reason)s", {
                    label,
                    reason: error.data?.message || error.message,
                });
            }
            this.queue.shift();
            this.state.pending = this.queue.length;
        }
        this.flushing = false;
        if (!this.queue.length) {
            await this.load();
        }
    }

    get hasPending() {
        return this.state.pending > 0;
    }

    // ------------------------------------------------------------------
    // View helpers
    // ------------------------------------------------------------------
    get sections() {
        const rooms = this.state.data.open;
        return Object.entries(GROUPS)
            .map(([key, group]) => ({ key, ...group, cards: rooms.filter((card) => card.group === key) }))
            .filter((section) => section.cards.length);
    }

    get progress() {
        const done = this.state.data.finished.length;
        const total = done + this.state.data.open.length;
        return { done, total, share: total ? (100 * done) / total : 0 };
    }

    get nextId() {
        const list = this.state.tab === "mine" ? this.state.data.open : this.state.data.inspect;
        return list.find((card) => !card.dnd || card.state === "in_progress")?.id;
    }

    get today() {
        return deserializeDateTime(this.state.data.today + " 12:00:00").toLocaleString({
            weekday: "long",
            day: "numeric",
            month: "long",
        });
    }

    time(value) {
        return deserializeDateTime(value).toLocaleString({ hour: "2-digit", minute: "2-digit" });
    }

    day(value) {
        return deserializeDateTime(value).toLocaleString({ day: "numeric", month: "short" });
    }

    done(card) {
        return card.checklist.filter((item) => item.done).length;
    }

    checklistShare(card) {
        return card.checklist.length ? (100 * this.done(card)) / card.checklist.length : 0;
    }

    isOpen(card) {
        return this.state.expanded[card.id] ?? card.state === "in_progress";
    }

    toggleChecklist(card) {
        this.state.expanded[card.id] = !this.isOpen(card);
    }

    // ------------------------------------------------------------------
    // Actions
    // ------------------------------------------------------------------
    start(card) {
        card.state = "in_progress";
        this.state.expanded[card.id] = true;
        this.send(_t("Start of room %s", card.room), TASK_MODEL, "action_start", [[card.id]]);
    }

    finish(card) {
        if (this.done(card) < card.checklist.length || !card.checklist.length) {
            this.dialog.add(ConfirmationDialog, {
                title: _t("Room %s", card.room),
                body: card.checklist.length
                    ? _t("Not all checklist items are ticked. Mark the room as done anyway?")
                    : _t("This task has no checklist. Mark the room as done?"),
                confirmLabel: _t("Mark as done"),
                confirm: () => this.markDone(card),
                cancel: () => {},
            });
        } else {
            this.markDone(card);
        }
    }

    markDone(card) {
        const data = this.state.data;
        data.open = data.open.filter((c) => c.id !== card.id);
        data.finished = [{ ...card, state: "done", user_name: data.name }, ...data.finished];
        this.send(_t("Room %s done", card.room), TASK_MODEL, "action_done", [[card.id]]);
    }

    inspect(card) {
        const data = this.state.data;
        data.inspect = data.inspect.filter((c) => c.id !== card.id);
        this.send(_t("Inspection of room %s", card.room), TASK_MODEL, "action_inspect", [[card.id]]);
    }

    tick(card, item) {
        item.done = !item.done;
        this.send(_t("Checklist of room %s", card.room), CHECKLIST_MODEL, "write", [[item.id], { is_done: item.done }]);
    }

    toggleDnd(card) {
        card.dnd = !card.dnd;
        this.send(_t("Do not disturb in room %s", card.room), TASK_MODEL, "action_toggle_dnd", [[card.id], card.dnd]);
    }

    // ------------------------------------------------------------------
    // Minibar, laundry and finds
    // ------------------------------------------------------------------
    sendSale(items, total) {
        const { card, kind } = this.state.sale;
        const token = newToken();
        this.state.sale = null;
        const label = _t("%(kind)s of room %(room)s", { kind: ROOM_SALE_KINDS[kind].title, room: card.room });
        this.send(label, TASK_MODEL, "action_room_sale", [[card.id], items, token]);
        const text = card.in_house ? _t("%(label)s added: %(total)s", { label, total })
            : _t("%(label)s noted, %(total)s: not on a bill, the front desk is told.", { label, total });
        this.showReceipt({ text, undo: [_t("Undo in room %s", card.room), TASK_MODEL, "action_room_sale_undo", [[card.id], token]] });
    }

    /** Take back what the receipt on screen says. */
    undo() {
        const { undo } = this.state.receipt;
        this.state.receipt = null;
        this.send(...undo);
    }

    // ------------------------------------------------------------------
    // Minibar refills and linen
    // ------------------------------------------------------------------
    get refillRooms() {
        return this.state.data.stock.floors.reduce((sum, floor) => sum + floor.rooms.length, 0);
    }

    get linenAway() {
        return this.state.data.stock.linen.reduce((sum, item) => sum + item.laundry, 0);
    }

    refilled(rooms) {
        const stock = this.state.data.stock;
        for (const floor of stock.floors) {
            floor.rooms = floor.rooms.filter((room) => !rooms.includes(room));
        }
        stock.floors = stock.floors.filter((floor) => floor.rooms.length);
        for (const item of rooms.flatMap((room) => room.items)) {
            const total = stock.take.find((entry) => entry.name === item.name);
            total.quantity -= item.quantity;
        }
        stock.take = stock.take.filter((entry) => entry.quantity > 0);
        const names = rooms.map((room) => room.name).join(", ");
        const token = newToken();
        this.send(_t("Refill of room %s", names), SUPPLY_MODEL, "action_hotel_refilled", [rooms.flatMap((room) => room.sale_ids), token]);
        this.showReceipt({
            text: _t("Room %s refilled.", names),
            undo: [_t("Undo of the refill of room %s", names), SUPPLY_MODEL, "action_hotel_refill_undo", [token]],
        });
    }

    sendLinen(step, items) {
        const token = newToken();
        this.state.stockSheet = "";
        this.send(LINEN_STEPS[step].title, SUPPLY_MODEL, "action_hotel_linen", [step, items, token]);
        const pieces = items.reduce((sum, [, quantity]) => sum + quantity, 0);
        this.showReceipt({ text: _t("%(step)s: %(pieces)s piece(s) noted.", { step: LINEN_STEPS[step].title, pieces }) });
    }

    saveFind(values) {
        const { card } = this.state.found;
        this.state.found = null;
        this.send(_t("Found item"), TASK_MODEL, "action_found_item", [values, card ? card.id : false]);
        this.showReceipt({ text: _t("Saved to lost and found. The front desk is told.") });
    }

    showReceipt(receipt) {
        clearTimeout(this.receiptTimer);
        this.state.receipt = receipt;
        this.receiptTimer = setTimeout(() => (this.state.receipt = null), UNDO_MS);
    }

    // ------------------------------------------------------------------
    // Issue with photos
    // ------------------------------------------------------------------
    openIssue(card) {
        this.state.issue = { card, text: "", photos: [], block: false, busy: false };
    }

    closeIssue() {
        this.state.issue = null;
    }

    addPreset(text) {
        const issue = this.state.issue;
        issue.text = issue.text ? `${issue.text}. ${text}` : text;
    }

    async onPhotos(ev) {
        const issue = this.state.issue;
        issue.busy = true;
        try {
            for (const file of ev.target.files) {
                issue.photos.push(await shrinkPhoto(file));
            }
        } finally {
            issue.busy = false;
            ev.target.value = "";
        }
    }

    removePhoto(index) {
        this.state.issue.photos.splice(index, 1);
    }

    async sendIssue() {
        const { card, block } = this.state.issue;
        // null: no signal to ask who is hit, the server decides when the report gets through.
        const warning = block ? await this.orm.call(TASK_MODEL, "action_block_warning", [[card.id]]).catch(() => null) : "";
        if (warning) {
            this.dialog.add(ConfirmationDialog, {
                title: _t("Room %s has guests", card.room),
                body: warning,
                confirmLabel: _t("Block anyway"),
                confirm: () => this.postIssue(true),
                cancel: () => {},
            });
        } else {
            this.postIssue(warning === null ? null : false);
        }
    }

    postIssue(confirmBlock) {
        const { card, text, photos, block } = this.state.issue;
        card.issue_count++;
        this.send(_t("Issue in room %s", card.room), TASK_MODEL, "action_report_issue_photos", [
            [card.id],
            text,
            photos.map(({ name, datas }) => ({ name, datas })),
            block,
            confirmBlock,
        ]);
        this.closeIssue();
    }
}

registry.category("actions").add("hotel_housekeeping.my_rooms", MyRooms);
