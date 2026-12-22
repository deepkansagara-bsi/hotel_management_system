import { _t } from "@web/core/l10n/translation";

/** Housekeeping state of a room: label and icon, so that no screen shows it by colour alone. */
export const HOUSEKEEPING_STATES = {
    dirty: { label: _t("Dirty"), icon: "fa-exclamation-circle" },
    cleaning: { label: _t("Cleaning"), icon: "fa-refresh" },
    clean: { label: _t("Clean"), icon: "fa-check-circle" },
    inspected: { label: _t("Inspected"), icon: "fa-star" },
};
