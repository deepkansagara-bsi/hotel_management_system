import { Component, onWillStart, useExternalListener, useState } from "@odoo/owl";
import { formatCurrency } from "@web/core/currency";
import { DateTimeInput } from "@web/core/datetime/datetime_input";
import { _t } from "@web/core/l10n/translation";
import { serializeDate } from "@web/core/l10n/dates";
import { registry } from "@web/core/registry";
import { KeepLast } from "@web/core/utils/concurrency";
import { useService } from "@web/core/utils/hooks";
import { Layout } from "@web/search/layout";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";

const { DateTime } = luxon;
const RANGES = [7, 14, 28];

/**
 * Managers' rate calendar: per room type and night, the price of the chosen rate plan (demand steps included),
 * how full the night is and its stay rules. Select cells (click, shift-click or drag) to set rules for a range.
 */
export class RateCalendar extends Component {
    static template = "hotel_base.RateCalendar";
    static components = { Layout, DateTimeInput };
    static props = { ...standardActionServiceProps };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");
        this.keepLast = new KeepLast();
        this.ranges = RANGES;
        this.state = useState({
            start: DateTime.local().startOf("day"),
            days: 14,
            pricelistId: false,
            data: null,
            anchor: null, // {row, col} where the selection started
            focus: null, // {row, col} where it ends
            dragging: false,
            editor: null, // {minStay, closedArrival, closedDeparture}
            saving: false,
        });
        useExternalListener(window, "pointerup", () => (this.state.dragging = false));
        onWillStart(() => this.load());
    }

    async load() {
        const { start, days, pricelistId } = this.state;
        const data = await this.keepLast.add(
            this.orm.call("hotel.stay.rule", "get_rate_calendar", [serializeDate(start)], {
                days, pricelist_id: pricelistId,
            })
        );
        this.state.data = data;
        this.state.pricelistId = data.pricelist_id;
    }

    // ------------------------------------------------------------------
    // Navigation
    // ------------------------------------------------------------------
    get title() {
        const first = this.state.start;
        const last = first.plus({ days: this.state.days - 1 });
        return first.hasSame(last, "month")
            ? `${first.toFormat("d")} – ${last.toFormat("d LLLL yyyy")}`
            : `${first.toFormat("d LLL")} – ${last.toFormat("d LLL yyyy")}`;
    }

    shift(direction) {
        const { start, days } = this.state;
        this.state.start = direction ? start.plus({ days: direction * days }) : DateTime.local().startOf("day");
        this.clearSelection();
        this.load();
    }

    setStart(date) {
        if (date) {
            this.state.start = date.startOf("day");
            this.clearSelection();
            this.load();
        }
    }

    setRange(days) {
        this.state.days = days;
        this.clearSelection();
        this.load();
    }

    setPricelist(ev) {
        this.state.pricelistId = parseInt(ev.target.value);
        this.load();
    }

    get days() {
        const today = this.state.data.today;
        return this.state.data.dates.map((date, index) => {
            const day = DateTime.fromISO(date);
            return {
                date, index, today: date === today, weekend: [6, 7].includes(day.weekday),
                weekday: day.toFormat("ccc"), number: day.toFormat("d"), month: day.toFormat("LLL"),
                house: this.state.data.house[index],
            };
        });
    }

    // ------------------------------------------------------------------
    // Cells
    // ------------------------------------------------------------------
    money(amount) {
        return formatCurrency(amount, this.state.data.currency_id, { digits: [69, 0] });
    }

    change(cell) {
        if (!cell.base || Math.abs(cell.price - cell.base) < 0.5) {
            return "";
        }
        const percent = Math.round((cell.price / cell.base - 1) * 100);
        return percent > 0 ? `+${percent}%` : `${percent}%`;
    }

    level(cell) {
        return cell.occupancy >= 85 ? "high" : cell.occupancy >= 60 ? "mid" : "low";
    }

    cellLabel(row, cell) {
        const day = DateTime.fromISO(cell.date).toFormat("cccc d LLLL");
        const parts = [`${row.name}, ${day}`, this.money(cell.price), _t("%s booked", `${cell.occupancy}%`)];
        if (cell.min_stay > 1) {
            parts.push(_t("minimum stay %s nights", cell.min_stay));
        }
        if (cell.closed_arrival) {
            parts.push(_t("closed to arrival"));
        }
        if (cell.closed_departure) {
            parts.push(_t("closed to departure"));
        }
        return parts.join(", ");
    }

    // ------------------------------------------------------------------
    // Selection and editing
    // ------------------------------------------------------------------
    get selection() {
        const { anchor, focus, data } = this.state;
        if (!anchor || !data) {
            return null;
        }
        const rows = data.rows.slice(Math.min(anchor.row, focus.row), Math.max(anchor.row, focus.row) + 1);
        const [first, last] = [Math.min(anchor.col, focus.col), Math.max(anchor.col, focus.col)];
        return {
            rows, first, last,
            from: data.dates[first],
            to: data.dates[last],
            nights: last - first + 1,
        };
    }

    isSelected(rowIndex, col) {
        const { anchor, focus } = this.state;
        return Boolean(anchor) && rowIndex >= Math.min(anchor.row, focus.row) && rowIndex <= Math.max(anchor.row, focus.row)
            && col >= Math.min(anchor.col, focus.col) && col <= Math.max(anchor.col, focus.col);
    }

    select(row, col, extend) {
        if (!this.state.data.can_edit) {
            return;
        }
        if (!extend || !this.state.anchor) {
            this.state.anchor = { row, col };
            const cell = this.state.data.rows[row].cells[col];
            this.state.editor = {
                minStay: cell.min_stay || 1, closedArrival: cell.closed_arrival, closedDeparture: cell.closed_departure,
            };
        }
        this.state.focus = { row, col };
    }

    onPointerDown(ev, row, col) {
        if (ev.button === 0) {
            this.select(row, col, ev.shiftKey);
            this.state.dragging = !ev.shiftKey;
        }
    }

    onPointerEnter(row, col) {
        if (this.state.dragging) {
            this.select(row, col, true);
        }
    }

    onKeydown(ev, row, col) {
        if (["Enter", " "].includes(ev.key)) {
            ev.preventDefault();
            this.select(row, col, ev.shiftKey);
        }
    }

    clearSelection() {
        Object.assign(this.state, { anchor: null, focus: null, editor: null });
    }

    get selectionLabel() {
        const { selection } = this;
        const day = (date) => DateTime.fromISO(date).toFormat("ccc d LLL");
        const dates = selection.nights > 1 ? `${day(selection.from)} – ${day(selection.to)}` : day(selection.from);
        const types = selection.rows.length === this.state.data.rows.length && selection.rows.length > 1
            ? _t("All room types") : selection.rows.map((row) => row.name).join(", ");
        return { dates, types, nights: selection.nights };
    }

    stepMinStay(delta) {
        this.state.editor.minStay = Math.min(Math.max(this.state.editor.minStay + delta, 1), 30);
    }

    async apply(clear = false) {
        const { selection } = this;
        const { minStay, closedArrival, closedDeparture } = this.state.editor;
        this.state.saving = true;
        try {
            await this.orm.call("hotel.stay.rule", "set_rate_calendar_rules", [
                selection.rows.map((row) => row.id), selection.from, selection.to,
            ], clear ? {} : { min_stay: minStay, closed_arrival: closedArrival, closed_departure: closedDeparture });
            this.notification.add(
                clear ? _t("Stay rules cleared for %s", this.selectionLabel.dates)
                    : _t("Stay rules saved for %s", this.selectionLabel.dates),
                { type: "success" }
            );
            this.clearSelection();
            await this.load();
        } finally {
            this.state.saving = false;
        }
    }

    openRatePlan() {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "product.pricelist",
            res_id: this.state.pricelistId,
            views: [[this.state.data.plan_view_id, "form"]],
        });
    }
}

registry.category("actions").add("hotel_rate_calendar", RateCalendar);
