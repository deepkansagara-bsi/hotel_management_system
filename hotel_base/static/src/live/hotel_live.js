import { useEffect } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { _t } from "@web/core/l10n/translation";
import { user } from "@web/core/user";
import { useService } from "@web/core/utils/hooks";

/**
 * What happens in the hotel, the moment it happens. The server sends it with hotel.frontdesk._hotel_live(); this service
 * shows a note to the staff member, wherever they are in the system, and hands the event to the screens that listen.
 */
const hotelLiveService = {
    dependencies: ["bus_service", "notification", "action"],
    start(env, { bus_service, notification, action }) {
        const listeners = new Set();
        bus_service.subscribe("hotel.live", (event) => {
            if (!user.activeCompanies.some((company) => company.id === event.company_id)) {
                return;
            }
            const onScreen = [...listeners].map((listener) => listener(event)).includes(true);
            if (event.quiet || onScreen) {
                return;
            }
            notification.add(event.text || event.room, {
                title: event.title,
                type: event.tone,
                sticky: event.tone === "danger",
                buttons: event.res_model ? [{
                    name: _t("Open"),
                    onClick: () => action.doAction({
                        type: "ir.actions.act_window", res_model: event.res_model, res_id: event.res_id, views: [[false, "form"]],
                    }),
                }] : [],
            });
        });
        bus_service.start();
        return { listen: (listener) => (listeners.add(listener), () => listeners.delete(listener)) };
    },
};
registry.category("services").add("hotel_live", hotelLiveService);

/** Call `callback(event)` for every live event while the component is on screen. It returns true when its user sees the event there: no note then. */
export function useHotelLive(callback) {
    const live = useService("hotel_live");
    useEffect(() => live.listen(callback), () => []);
}
