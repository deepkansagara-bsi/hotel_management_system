import { registry } from "@web/core/registry";

registry.category("web_tour.tours").add("hotel_shell_tour", {
    steps: () => [
        { trigger: ".o_navbar_apps_menu button", run: "click" },
        { trigger: ".o-dropdown--menu .o_app[data-menu-xmlid='hotel_base.menu_hotel_root'] img", run: "click" },
        { trigger: ".o_menu_sections [data-menu-xmlid='hotel_base.menu_hotel_reservations']", run: "click" },
        { trigger: ".o-dropdown--menu [data-menu-xmlid='hotel_base.menu_hotel_booking_arrivals']", run: "click" },
        { trigger: ".o_last_breadcrumb_item:contains(Arrivals)" },
        { trigger: ".o_data_row:contains(Asha Verma) .o_data_cell:first", run: "click" },
        { trigger: ".o_form_view .o_hms_hero" },
        { trigger: ".o_form_statusbar .o_statusbar_status .o_arrow_button_current" },
    ],
});
