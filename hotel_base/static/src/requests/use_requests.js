import { onMounted, onPatched, onWillPatch, onWillStart, onWillUnmount, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { useBus, useService } from "@web/core/utils/hooks";
import { usePolling } from "../frontdesk/frontdesk_utils";

/** Call `callback` as soon as a guest request is made or moves on, on any screen. */
export function useRequestChanges(callback) {
    const bus = useService("bus_service");
    onMounted(() => bus.subscribe("hotel.request", callback));
    onWillUnmount(() => bus.unsubscribe("hotel.request", callback));
    useBus(bus, "BUS:RECONNECT", callback); // what was missed while the connection was down
}

/**
 * The open requests and those done today, always up to date, and the steps on them. `team` limits them to one team;
 * `onNew(requests)` hears about new ones.
 */
export function useRequests({ team = false, onNew = () => {} } = {}) {
    const orm = useService("orm");
    const notification = useService("notification");
    const state = useState({ requests: [], doneToday: 0, average: false, story: false, now: 0, fresh: [] });
    let known, skew = 0, turn = 0;
    const tick = () => (state.now = Date.now() + skew);

    async function load() {
        const mine = ++turn;
        const data = await orm.silent.call("hotel.request", "get_board_data", [team]);
        if (mine !== turn) {
            return; // a later reading is on its way
        }
        skew = data.now - Date.now();
        const fresh = known ? data.requests.filter((request) => request.state === "new" && !known.has(request.id)) : [];
        known = new Set([...(known || []), ...data.requests.map((request) => request.id)]);
        Object.assign(state, {
            requests: data.requests, doneToday: data.done_today, average: data.average, story: data.story,
            fresh: fresh.map((request) => request.id),
        });
        tick();
        if (fresh.length) {
            onNew(fresh);
        }
    }

    async function step(request, method, ...args) {
        try {
            await orm.call("hotel.request", method, [[request.id], ...args]);
        } finally {
            await load(); // also when a colleague was faster
        }
        const undo = { action_accept: "action_release", action_done: !request.price && "action_reopen" }[method];
        if (undo) {
            const text = method === "action_done" ? _t("%(what)s for room %(room)s is done", { what: request.name, room: request.room })
                : _t("%(what)s for room %(room)s is yours", { what: request.name, room: request.room });
            const close = notification.add(text, {
                type: "success",
                buttons: [{ name: _t("Undo"), onClick: () => (close(), step(request, undo)) }],
            });
        }
    }

    onWillStart(load);
    useRequestChanges(load);
    usePolling(load, 60000);
    usePolling(tick, 5000);
    return { state, load, step };
}

/** Cards glide to their new place instead of jumping. Each has `data-id`. */
export function useGlide(ref, selector) {
    const places = new Map();
    onWillPatch(() => {
        places.clear();
        ref.el?.querySelectorAll(selector).forEach((el) => places.set(el.dataset.id, el.getBoundingClientRect()));
    });
    onPatched(() => {
        if (matchMedia("(prefers-reduced-motion: reduce)").matches) {
            return;
        }
        ref.el?.querySelectorAll(selector).forEach((el) => {
            const from = places.get(el.dataset.id), to = el.getBoundingClientRect();
            const [x, y] = from ? [from.x - to.x, from.y - to.y] : [0, 0];
            if (Math.abs(x) + Math.abs(y) > 2) {
                el.animate([{ transform: `translate(${x}px, ${y}px)` }, { transform: "none" }], { duration: 420, easing: "cubic-bezier(.22, .8, .2, 1)" });
            }
        });
    });
}
