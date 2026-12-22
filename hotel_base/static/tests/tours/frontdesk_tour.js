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
