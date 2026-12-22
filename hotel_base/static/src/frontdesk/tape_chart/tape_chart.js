import { Component, markRaw, onWillStart, useEffect, useExternalListener, useRef, useState } from "@odoo/owl";
import { DateTimeInput } from "@web/core/datetime/datetime_input";
import { CheckboxItem } from "@web/core/dropdown/checkbox_item";
import { Dropdown } from "@web/core/dropdown/dropdown";
import { _t } from "@web/core/l10n/translation";
import { deserializeDateTime, serializeDate, serializeDateTime } from "@web/core/l10n/dates";
import { usePopover } from "@web/core/popover/popover_hook";
import { registry } from "@web/core/registry";
import { groupBy } from "@web/core/utils/arrays";
import { KeepLast } from "@web/core/utils/concurrency";
import { useService } from "@web/core/utils/hooks";
import { clamp } from "@web/core/utils/numbers";
import { useSetupAction } from "@web/search/action_hook";
import { Layout } from "@web/search/layout";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";
import { HOUSEKEEPING_STATES } from "../../shell/room_states";
import { useHotelLive } from "@hotel_base/live/hotel_live";
import { hourValues, openRecord, usePolling } from "../frontdesk_utils";
import { BookingCard } from "./booking_card";

const { DateTime } = luxon;

const DAY_WIDTH = { 7: 136, 14: 88, 30: 46 }; // at least; a wide screen is shared out between the days
const HOUR_WIDTH = 58;
const BAR_HEIGHT = 28;
const BAR_GAP = 4;
const HOUR_MS = 3600 * 1000;
const MOVABLE_STATES = ["draft", "confirmed", "checked_in"];

/** Give overlapping bars of a row their own track; return the row height. */
function stackBars(bars) {
    const trackEnds = [];
    for (const bar of [...bars].sort((a, b) => a.left - b.left)) {
        let track = trackEnds.findIndex((end) => end <= bar.left);
        track = track === -1 ? trackEnds.length : track;
        trackEnds[track] = bar.left + bar.width;
        bar.top = BAR_GAP + track * (BAR_HEIGHT + BAR_GAP);
    }
    return Math.max(trackEnds.length, 1) * (BAR_HEIGHT + BAR_GAP) + BAR_GAP;
}

/**
 * C5: rooms x dates availability chart with drag-to-move / drag-to-extend, plus a single-day hourly
 * view for day-use. Drag feedback is applied directly to the DOM so the grid never re-renders mid-drag.
 */
export class TapeChart extends Component {
    static template = "hotel_base.TapeChart";
    static components = { Layout, DateTimeInput, Dropdown, CheckboxItem };
    static props = { ...standardActionServiceProps };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");
        this.popover = usePopover(BookingCard, {
            position: "top",
            closeOnClickAway: true,
            setActiveElement: false,
            popoverClass: "o_hms_tc_popover",
        });
        this.housekeepingStates = HOUSEKEEPING_STATES;
        this.keepLast = new KeepLast();
        const saved = this.props.state || {};
        const today = DateTime.local().startOf("day");
        this.state = useState({
            mode: saved.mode || "day",
            range: saved.range || 14,
            start: saved.start ? DateTime.fromISO(saved.start) : today.minus({ days: 1 }),
            day: saved.day ? DateTime.fromISO(saved.day) : today,
            roomTypeIds: saved.roomTypeIds || [],
            floorIds: saved.floorIds || [],
            view: null,
        });
        useSetupAction({
            getLocalState: () => ({
                mode: this.state.mode,
                range: this.state.range,
                start: this.state.start.toISODate(),
                day: this.state.day.toISODate(),
                roomTypeIds: this.state.roomTypeIds,
                floorIds: this.state.floorIds,
            }),
        });
        // bring the current hour into view when the hourly view opens or the period changes
        const scrollRef = useRef("scroll");
        useEffect(
            () => {
                const { hourly, nowX } = this.state.view;
                scrollRef.el.scrollLeft = hourly && nowX !== null ? Math.max(nowX - 240, 0) : 0;
            },
            () => [this.state.view.title]
        );
        this.interaction = null; // current drag / resize / selection (not reactive on purpose)
        useExternalListener(window, "pointermove", this.onPointerMove);
        useExternalListener(window, "pointerup", this.onPointerUp);
        onWillStart(() => this.load());
        const refresh = () => !this.interaction && this.load(true);
        usePolling(refresh, 60000);
        useHotelLive(refresh);
    }

    // ------------------------------------------------------------------
    // Data
    // ------------------------------------------------------------------
    async load(silent = false) {
        const { mode, range, start, day, roomTypeIds, floorIds } = this.state;
        const orm = silent ? this.orm.silent : this.orm;
        const kwargs = { room_type_ids: roomTypeIds, floor_ids: floorIds };
        const data = await this.keepLast.add(
            mode === "hour"
                ? orm.call("hotel.frontdesk", "get_dayuse_timeline", [serializeDate(day)], kwargs)
                : orm.call("hotel.frontdesk", "get_tape_chart_data", [serializeDate(start), range], kwargs)
        );
        this.state.view = markRaw(this.buildView(data));
    }

    buildView(data) {
        const hourly = this.state.mode === "hour";
        const start = hourly ? this.state.day : this.state.start;
        const count = hourly ? 24 : this.state.range;
        const labelWidth = window.innerWidth < 992 ? 84 : 198;
        const spare = window.innerWidth - labelWidth - 50; // page margins and scrollbar
        const colWidth = Math.max(hourly ? HOUR_WIDTH : DAY_WIDTH[count], Math.floor(spare / count));
        const unitMs = hourly ? HOUR_MS : 24 * HOUR_MS;
        const end = start.plus({ days: hourly ? 1 : count });
        const toX = (dt) => ((dt.toMillis() - start.toMillis()) / unitMs) * colWidth;
        const now = DateTime.local();
        const columns = Array.from({ length: count }, (_, index) => {
            const dt = start.plus(hourly ? { hours: index } : { days: index });
            return {
                dt,
                title: dt.toFormat(hourly ? "HH:mm" : "ccc"),
                subtitle: hourly ? "" : dt.toFormat("d LLL"),
                today: dt.hasSame(now, hourly ? "hour" : "day"),
                weekend: !hourly && data.weekend_days.includes(dt.weekday),
            };
        });
        const place = (item, from, to) => {
            if (to <= start || from >= end) {
                return null;
            }
            const left = Math.max(toX(from), 0);
            const width = Math.max(Math.min(toX(to), count * colWidth) - left, 8);
            return { ...item, from, to, left, width, cutStart: from < start, cutEnd: to > end };
        };
        const bars = data.lines
            .map((line) =>
                place(
                    {
                        ...line,
                        tone: line.stay_type === "day_use" ? "day_use" : line.state,
                        movable: MOVABLE_STATES.includes(line.state),
                        rowKey: line.room_id ? `r${line.room_id}` : `t${line.room_type_id}`,
                    },
                    deserializeDateTime(line.check_in),
                    deserializeDateTime(line.check_out)
                )
            )
            .filter(Boolean);
        const blocks = data.blocks
            .map((block) =>
                place({ ...block, rowKey: `r${block.room_id}` }, deserializeDateTime(block.date_from), deserializeDateTime(block.date_to))
            )
            .filter(Boolean);
        const barsByRow = groupBy(bars, "rowKey");
        const blocksByRow = groupBy(blocks, "rowKey");
        // Free rooms per column: rooms not covered by a bar or block at the probe time (the night, or mid-hour)
        const probeOffset = hourly ? HOUR_MS / 2 : 22 * HOUR_MS;
        const rows = [];
        for (const group of data.groups) {
            const roomIds = new Set(group.rooms.map((room) => room.id));
            const groupBars = bars.filter((bar) => roomIds.has(bar.room_id) || (!bar.room_id && bar.room_type_id === group.id));
            const groupBlocks = blocks.filter((block) => roomIds.has(block.room_id));
            const free = columns.map((column) => {
                const probe = column.dt.toMillis() + probeOffset;
                const covers = (item) => item.from.toMillis() <= probe && probe < item.to.toMillis();
                const busy = new Set(groupBlocks.filter(covers).map((block) => block.room_id));
                const covering = groupBars.filter(covers);
                covering.filter((bar) => bar.room_id).forEach((bar) => busy.add(bar.room_id));
                return group.rooms.length - busy.size - covering.filter((bar) => !bar.room_id).length;
            });
            rows.push({ key: `g${group.id}`, kind: "group", typeId: group.id, name: group.name, count: group.rooms.length, free });
            const unassigned = barsByRow[`t${group.id}`];
            if (unassigned) {
                rows.push({
                    key: `t${group.id}`, kind: "unassigned", roomTypeId: group.id, name: _t("Unassigned"),
                    bars: unassigned, blocks: [], height: stackBars(unassigned),
                });
            }
            for (const room of group.rooms) {
                const key = `r${room.id}`;
                const roomBars = barsByRow[key] || [];
                rows.push({
                    key, kind: "room", roomId: room.id, roomTypeId: group.id, name: room.name,
                    floor: room.floor, housekeeping: room.housekeeping,
                    bars: roomBars, blocks: blocksByRow[key] || [], height: stackBars(roomBars),
                });
            }
        }
        return {
            hourly,
            labelWidth,
            colWidth,
            columns,
            rows,
            nowX: now >= start && now < end ? toX(now) : null,
            title: hourly
                ? start.toFormat("cccc d LLLL yyyy")
                : `${start.toFormat("d LLL")} – ${end.minus({ days: 1 }).toFormat("d LLL yyyy")}`,
            filters: data.filters,
            stateLabels: Object.fromEntries(data.states),
            checkinHour: data.checkin_hour,
            checkoutHour: data.checkout_hour,
            currencyId: data.currency_id,
        };
    }

    // ------------------------------------------------------------------
    // Toolbar
    // ------------------------------------------------------------------
    get anchor() {
        return this.state.mode === "hour" ? this.state.day : this.state.start;
    }

    setAnchor(date) {
        if (this.state.mode === "hour") {
            this.state.day = date;
        } else {
            this.state.start = date;
        }
        this.load();
    }

    shift(direction) {
        const today = DateTime.local().startOf("day");
        const hourly = this.state.mode === "hour";
        const step = hourly ? 1 : this.state.range === 30 ? 15 : 7;
        if (!direction) {
            this.setAnchor(hourly ? today : today.minus({ days: 1 }));
        } else {
            this.setAnchor(this.anchor.plus({ days: direction * step }));
        }
    }

    setMode(mode) {
        this.state.mode = mode;
        this.load();
    }

    setRange(range) {
        this.state.range = range;
        this.load();
    }

    toggleFilter(key, id) {
        const ids = this.state[key];
        this.state[key] = ids.includes(id) ? ids.filter((other) => other !== id) : [...ids, id];
        this.load();
    }

    get legend() {
        const { stateLabels } = this.state.view;
        return [
            ...["draft", "confirmed", "checked_in", "checked_out"].map((state) => [state, stateLabels[state]]),
            ["day_use", _t("Day use")],
        ];
    }

    // ------------------------------------------------------------------
    // Pointer interactions
    // ------------------------------------------------------------------
    columnAt(clientX, rect) {
        const { colWidth, columns } = this.state.view;
        return clamp(Math.floor((clientX - rect.left) / colWidth), 0, columns.length - 1);
    }

    onBarEnter(ev, bar) {
        if (!this.interaction) {
            const { stateLabels, currencyId } = this.state.view;
            this.popover.open(ev.currentTarget, { bar, stateLabel: stateLabels[bar.state], currencyId });
        }
    }

    onBarPointerDown(ev, bar) {
        if (ev.button !== 0) {
            return;
        }
        ev.stopPropagation();
        this.popover.close();
        const resize = ev.target.classList.contains("o_hms_tc_handle");
        this.interaction = {
            type: resize ? "resize" : "move", bar, el: ev.currentTarget,
            x: ev.clientX, y: ev.clientY, moved: false, delta: 0, target: null,
        };
    }

    onLanePointerDown(ev, row) {
        if (ev.button !== 0 || ev.target !== ev.currentTarget) {
            return;
        }
        ev.preventDefault();
        const rect = ev.currentTarget.getBoundingClientRect();
        const ghost = document.createElement("div");
        ghost.className = "o_hms_tc_ghost";
        ev.currentTarget.append(ghost);
        const column = this.columnAt(ev.clientX, rect);
        this.interaction = { type: "select", row, rect, ghost, from: column, to: column };
        this.paintGhost();
    }

    paintGhost() {
        const { ghost, from, to } = this.interaction;
        const { colWidth } = this.state.view;
        ghost.style.left = `${Math.min(from, to) * colWidth}px`;
        ghost.style.width = `${(Math.abs(to - from) + 1) * colWidth}px`;
    }

    onPointerMove(ev) {
        const it = this.interaction;
        if (!it) {
            return;
        }
        if (it.type === "select") {
            it.to = this.columnAt(ev.clientX, it.rect);
            return this.paintGhost();
        }
        const dx = ev.clientX - it.x;
        const dy = ev.clientY - it.y;
        if (!it.bar.movable || (!it.moved && Math.abs(dx) + Math.abs(dy) < 5)) {
            return;
        }
        it.moved = true;
        it.el.classList.add("o_hms_tc_dragging");
        const { colWidth, hourly } = this.state.view;
        const snap = hourly ? 0.5 : 1;
        const delta = Math.round(dx / colWidth / snap) * snap;
        const { bar } = it;
        if (it.type === "resize") {
            // keep at least one night (night stay) or half an hour
            const minDelta = hourly ? 0.5 - bar.hours : bar.stay_type === "night" ? 1 - bar.nights : 0;
            it.delta = Math.max(delta, minDelta);
            it.el.style.width = `${bar.width + it.delta * colWidth}px`;
            return;
        }
        it.delta = bar.state === "checked_in" ? 0 : delta; // in-house guests can only change room
        it.el.style.transform = `translate(${it.delta * colWidth}px, ${dy}px)`;
        const lane = document.elementFromPoint(ev.clientX, ev.clientY)?.closest(".o_hms_tc_lane[data-room-id]");
        if (lane !== it.target) {
            it.target?.classList.remove("o_hms_tc_drop");
            lane?.classList.add("o_hms_tc_drop");
            it.target = lane;
        }
    }

    onPointerUp() {
        const it = this.interaction;
        if (!it) {
            return;
        }
        this.interaction = null;
        if (it.type === "select") {
            it.ghost.remove();
            return this.createBooking(it.row, Math.min(it.from, it.to), Math.max(it.from, it.to));
        }
        it.target?.classList.remove("o_hms_tc_drop");
        const { bar, el } = it;
        if (!it.moved) {
            return openRecord(this.action, "hotel.booking", bar.booking_id);
        }
        const roomId = it.type === "move" && it.target ? Number(it.target.dataset.roomId) : bar.room_id;
        if (!it.delta && roomId === bar.room_id) {
            return this.snapBack(el, bar);
        }
        const shift = this.state.view.hourly ? { minutes: it.delta * 60 } : { days: it.delta };
        const from = it.type === "move" ? bar.from.plus(shift) : bar.from;
        this.moveLine(el, bar, roomId, from, bar.to.plus(shift));
    }

    snapBack(el, bar) {
        el.classList.remove("o_hms_tc_dragging");
        el.classList.add("o_hms_tc_snap");
        el.style.transform = "";
        el.style.width = `${bar.width}px`;
        setTimeout(() => el.classList.remove("o_hms_tc_snap"), 250);
    }

    async moveLine(el, bar, roomId, from, to) {
        el.classList.add("o_hms_tc_saving");
        const result = await this.orm.call("hotel.frontdesk", "move_line", [
            bar.id, roomId || false, serializeDateTime(from), serializeDateTime(to),
        ]);
        el.classList.remove("o_hms_tc_saving");
        if (result.error) {
            this.notification.add(result.error, { type: "danger", title: _t("Booking not moved") });
            return this.snapBack(el, bar);
        }
        await this.load(true);
        el.classList.remove("o_hms_tc_dragging");
        this.notification.add(_t("%s updated", bar.booking), { type: "success" });
    }

    createBooking(row, first, last) {
        const { columns, hourly, checkinHour, checkoutHour } = this.state.view;
        const from = hourly ? columns[first].dt : columns[first].dt.set(hourValues(checkinHour));
        const to = hourly
            ? columns[last].dt.plus({ hours: 1 })
            : columns[last].dt.plus({ days: 1 }).set(hourValues(checkoutHour));
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "hotel.booking",
            views: [[false, "form"]],
            context: {
                default_line_ids: [
                    [0, 0, {
                        room_type_id: row.roomTypeId,
                        room_id: row.roomId || false,
                        stay_type: hourly ? "day_use" : "night",
                        check_in: serializeDateTime(from),
                        check_out: serializeDateTime(to),
                    }],
                ],
            },
        });
    }
}

registry.category("actions").add("hotel_tape_chart", TapeChart);
