import { registry } from "@web/core/registry";

registry.category("web_tour.tours").add("hotel_frontdesk_tour", {
    steps: () => [
        { trigger: ".o_hms_dashboard .o_hms_kpi_arrivals .o_hms_kpi_value:contains(1)" },
        { trigger: ".o_hms_window[data-room='101']", run: "click" },
        { trigger: ".o_hms_panel:contains(Asha Verma) .o_hms_checkin" },
        { trigger: ".o_hms_tabs button:contains(Departures)", run: "click" },
        { trigger: ".o_hms_tabs [aria-selected=true]:contains(Departures)" },
        { trigger: ".o_hms_actions button:contains(Tape chart)", run: "click" },
        { trigger: ".o_hms_tape_chart .o_hms_tc_colhead.o_today" },
        { trigger: ".o_hms_tc_bar:contains(Asha Verma)" },
        { trigger: ".o_hms_tc_mode_hour", run: "click" },
        { trigger: ".o_hms_tc_mode_hour.active" },
        { trigger: ".o_hms_tc_colhead:contains(23:00)" },
        { trigger: ".o_control_panel button:contains(Walk-in)", run: "click" },
        { trigger: ".o_hms_walkin .o_hms_wi_type:contains(Deluxe)" },
        { trigger: ".o_hms_wi_submit:disabled" },
    ],
});

registry.category("web_tour.tours").add("hotel_day_view_tour", {
    steps: () => [
        { trigger: ".o_hpd_top p:contains(1 person booked)" },
        { trigger: ".o_hpd_card:contains(Tour Guest) .btn-link:contains(Cancel)", run: "click" },
        { trigger: ".modal:contains(Cancel this booking?) .modal-footer .btn-secondary", run: "click" },
        { trigger: "body:not(:has(.modal)) .o_hpd_card[data-state=confirmed]:contains(Tour Guest) .btn-link:contains(Cancel)", run: "click" },
        { trigger: ".modal .modal-footer .btn-primary", run: "click" },
        { trigger: ".o_hpd_card[data-state=cancelled]:contains(Tour Guest)" },
    ],
});
