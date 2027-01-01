import { Component, onWillStart, useState } from "@odoo/owl";
import { AutoComplete } from "@web/core/autocomplete/autocomplete";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { formatCurrency } from "@web/core/currency";
import { DateTimeInput } from "@web/core/datetime/datetime_input";
import { useHotkey } from "@web/core/hotkeys/hotkey_hook";
import { _t } from "@web/core/l10n/translation";
import { serializeDateTime } from "@web/core/l10n/dates";
import { RecordSelector } from "@web/core/record_selectors/record_selector";
import { registry } from "@web/core/registry";
import { KeepLast } from "@web/core/utils/concurrency";
import { useAutofocus, useService } from "@web/core/utils/hooks";
import { useDebounced } from "@web/core/utils/timing";
import { Layout } from "@web/search/layout";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";
import { HOUSEKEEPING_STATES } from "../../shell/room_states";
import { hourValues, openRecord } from "../frontdesk_utils";

const { DateTime } = luxon;
const GUEST_FIELDS = [
    "name", "phone", "email", "hotel_id_type", "hotel_id_number", "hotel_is_vip",
    "hotel_is_blacklisted", "hotel_blacklist_reason",
];

/** D2: one-screen walk-in: guest -> stay -> room -> add-ons -> payment -> confirm & check in. */
export class WalkIn extends Component {
    static template = "hotel_base.WalkIn";
    static components = { Layout, AutoComplete, DateTimeInput, RecordSelector };
    static props = { ...standardActionServiceProps };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");
        this.dialog = useService("dialog");
        this.housekeepingStates = HOUSEKEEPING_STATES;
        this.keepLast = new KeepLast();
        this.state = useState({
            guest: null, // existing res.partner (read with GUEST_FIELDS)
            newGuest: null, // quick-create values
            stayType: "night",
            nights: 1,
            hours: 0,
            adults: 1,
            children: 0,
            pricelistId: false,
            roomId: this.props.action.context.room_id || false, // picked on the dashboard
            services: {}, // product id -> quantity
            amount: null, // null: follow the estimated total
            journalId: false,
            options: null,
            saving: false,
        });
        useAutofocus();
        this.reloadOptions = useDebounced(() => this.loadOptions(), 250);
        useHotkey("control+enter", () => this.confirm(), { bypassEditableProtection: true });
        onWillStart(() => this.loadOptions());
    }

    // ------------------------------------------------------------------
    // Stay & options
    // ------------------------------------------------------------------
    get checkIn() {
        return DateTime.local().set({ second: 0, millisecond: 0 });
    }

    get checkOut() {
        const { stayType, nights, hours, options } = this.state;
        if (stayType === "day_use") {
            return this.checkIn.plus({ hours });
        }
        return this.checkIn.startOf("day").plus({ days: nights }).set(hourValues(options?.checkout_hour ?? 12));
    }

    async loadOptions() {
        const { guest, stayType, adults, children, pricelistId, hours } = this.state;
        const options = await this.keepLast.add(
            this.orm.call("hotel.frontdesk", "get_walkin_options", [
                serializeDateTime(this.checkIn), serializeDateTime(this.checkOut),
            ], { stay_type: stayType, adults, children, pricelist_id: pricelistId, hours, partner_id: guest?.id || false })
        );
        if (stayType === "day_use" && !options.slab_hours.includes(hours) && options.slab_hours.length) {
            this.state.hours = options.slab_hours[0];
            return this.loadOptions();
        }
        this.state.options = options;
        this.state.pricelistId = options.pricelist_id;
        this.state.journalId ||= options.journals[0]?.id || false;
        if (!this.selectedType) {
            this.state.roomId = false;
        }
    }

    update(values) {
        Object.assign(this.state, values);
        this.reloadOptions();
    }

    setStayType(stayType) {
        this.update({ stayType, roomId: false });
    }

    step(field, delta, min) {
        this.update({ [field]: Math.max(this.state[field] + delta, min) });
    }

    onDepartureChange(date) {
        const nights = Math.round(date.startOf("day").diff(this.checkIn.startOf("day"), "days").days);
        this.update({ nights: Math.max(nights, 1) });
    }

    // ------------------------------------------------------------------
    // Guest
    // ------------------------------------------------------------------
    get guestSources() {
        return [{ optionSlot: "guestOption", options: (term) => this.searchGuests(term) }];
    }

    async searchGuests(term) {
        term = term.trim();
        const partners = term.length < 2 ? [] : await this.orm.searchRead(
            "res.partner",
            ["|", "|", "|", ["name", "ilike", term], ["phone", "ilike", term],
             ["email", "ilike", term], ["hotel_id_number", "ilike", term]],
            GUEST_FIELDS,
            { limit: 7 }
        );
        return [
            ...partners.map((partner) => ({
                label: partner.name, data: partner, onSelect: () => this.selectGuest(partner),
            })),
            {
                label: term ? _t('Create "%s"', term) : _t("New guest"),
                data: { create: true },
                onSelect: () => this.newGuest(term),
            },
        ];
    }

    selectGuest(partner) {
        // The guest decides the taxes, and their loyalty tier the rate plan (server default).
        this.update({ guest: partner, newGuest: null, pricelistId: false });
    }

    newGuest(name = "") {
        const looksLikePhone = /^[+\d][\d\s-]{4,}$/.test(name);
        this.update({
            guest: null,
            newGuest: {
                name: looksLikePhone ? "" : name, phone: looksLikePhone ? name : "", email: "",
                hotel_id_type: "", hotel_id_number: "", hotel_nationality_id: false,
            },
        });
    }

    get guestDetails() {
        const { phone, email, hotel_id_number: idNumber } = this.state.guest;
        return [phone, email, idNumber].filter(Boolean).join(" · ");
    }

    clearGuest() {
        this.update({ guest: null, newGuest: null, pricelistId: false });
    }

    // ------------------------------------------------------------------
    // Room, add-ons, totals
    // ------------------------------------------------------------------
    get selectedType() {
        return this.state.options?.room_types.find((type) => type.rooms.some((room) => room.id === this.state.roomId));
    }

    get selectedRoom() {
        return this.selectedType?.rooms.find((room) => room.id === this.state.roomId);
    }

    /** A room type whose stay rules refuse this stay; only a manager may sell it anyway. */
    isClosed(type) {
        return Boolean(type.rule) && !this.state.options.can_override;
    }

    /** One click on a room type takes its first room that is ready. */
    pickRoom(type) {
        const ready = type.rooms.find((room) => ["inspected", "clean"].includes(room.housekeeping));
        this.state.roomId = (ready || type.rooms[0]).id;
    }

    get addonLines() {
        return this.state.options.services
            .filter((service) => this.state.services[service.id])
            .map((service) => {
                const qty = this.state.services[service.id];
                return {
                    ...service, qty, total: service.price * qty * service.multiplier, taxed: service.total_taxed * qty,
                };
            });
    }

    get total() {
        return (this.selectedType?.quote_taxed || 0) + this.addonLines.reduce((sum, line) => sum + line.taxed, 0);
    }

    get taxes() {
        const untaxed = (this.selectedType?.quote || 0) + this.addonLines.reduce((sum, line) => sum + line.total, 0);
        return Math.round((this.total - untaxed) * 100) / 100;
    }

    get payAmount() {
        return this.state.amount ?? this.total;
    }

    onPricelistChange(ev) {
        this.update({ pricelistId: parseInt(ev.target.value) });
    }

    onAmountChange(ev) {
        this.state.amount = Math.max(parseFloat(ev.target.value) || 0, 0);
    }

    setServiceQty(serviceId, qty) {
        this.state.services[serviceId] = Math.max(qty, 0);
    }

    format(amount) {
        return formatCurrency(amount, this.state.options.currency_id);
    }

    get stayLabel() {
        const { stayType, nights, hours } = this.state;
        return stayType === "night" ? _t("%s night(s)", nights) : _t("%s hours", hours);
    }

    // ------------------------------------------------------------------
    // Confirm
    // ------------------------------------------------------------------
    get missing() {
        const { guest, newGuest, roomId, journalId } = this.state;
        return [
            !guest && !newGuest?.name && _t("guest"),
            !roomId && _t("room"),
            this.payAmount > 0 && !journalId && _t("payment method"),
            this.shiftMissing && _t("open shift"),
        ].filter(Boolean);
    }

    /** Cash needs somebody who answers for the drawer. */
    get shiftMissing() {
        const { options, journalId } = this.state;
        return this.payAmount > 0 && !options.shift_open && options.journals.find((journal) => journal.id === journalId)?.type === "cash";
    }

    openShift() {
        this.action.doAction("hotel_base.action_hotel_shift_wizard", {
            additionalContext: { default_step: "open" }, onClose: () => this.loadOptions(),
        });
    }

    get notReady() {
        const room = this.selectedRoom;
        return room && ["dirty", "cleaning"].includes(room.housekeeping) ? room : false;
    }

    /** A room that is not clean yet can be sold, but only after the receptionist confirmed it. */
    confirm() {
        if (this.missing.length || this.state.saving) {
            return;
        }
        const room = this.notReady;
        if (!room) {
            return this.save();
        }
        this.dialog.add(ConfirmationDialog, {
            title: _t("Room %s is not ready", room.name),
            body: _t("Housekeeping status: %s. Check the guest in anyway?", this.housekeepingStates[room.housekeeping].label),
            confirmLabel: _t("Check in anyway"),
            confirm: () => this.save(),
            cancel: () => {},
        });
    }

    async save() {
        const { guest, newGuest, stayType, adults, children, pricelistId, roomId, journalId } = this.state;
        this.state.saving = true;
        try {
            const result = await this.orm.call("hotel.frontdesk", "create_walkin", [{
                partner_id: guest?.id || false,
                guest: newGuest,
                room_id: roomId,
                stay_type: stayType,
                check_in: serializeDateTime(this.checkIn),
                check_out: serializeDateTime(this.checkOut),
                dayuse_product_id: this.selectedType.dayuse_product_id,
                adults,
                children,
                pricelist_id: pricelistId,
                override_rules: Boolean(this.selectedType.rule),
                services: this.addonLines.map((line) => ({ product_id: line.id, qty: line.qty })),
                payment: { amount: this.payAmount, journal_id: journalId },
            }]);
            if (result.error) {
                return this.notification.add(result.error, { type: "danger", title: _t("Walk-in not saved") });
            }
            this.notification.add(
                _t("%(booking)s checked in to room %(room)s", { booking: result.name, room: this.selectedRoom.name }),
                { type: "success" }
            );
            openRecord(this.action, "hotel.booking", result.booking_id);
        } finally {
            this.state.saving = false;
        }
    }
}

registry.category("actions").add("hotel_walkin", WalkIn);
