// The running back office never names the software it is built on: menus, dialog titles, settings pictures, chart purple.
import { getColors } from "@web/core/colors/colors";
import { Dialog } from "@web/core/dialog/dialog";
import { ClientErrorDialog, ErrorDialog, NetworkErrorDialog, RPCErrorDialog, WarningDialog } from "@web/core/errors/error_dialogs";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { user } from "@web/core/user";
import { patch } from "@web/core/utils/patch";
import { SettingsFormCompiler } from "@web/webclient/settings_form_view/settings_form_compiler";

// The stock chart palette (dashboard graphs) is purple: indigo, brass and sand instead.
for (const scheme of ["bright", "dark"]) {
    getColors(scheme, "odoo").splice(0, 3, "#2c3075", "#b5893f", "#d9cfc0");
}

// Vendor support and vendor account links
for (const item of ["support", "odoo_account"]) {
    registry.category("user_menuitems").remove(item);
}

Dialog.defaultProps.title = "";
ErrorDialog.title = _t("Something went wrong");
ClientErrorDialog.title = _t("Something went wrong on this screen");
NetworkErrorDialog.title = _t("Connection problem");

patch(RPCErrorDialog.prototype, {
    inferTitle() {
        super.inferTitle();
        const titles = { server: _t("Something went wrong on the server"), script: ClientErrorDialog.title, network: NetworkErrorDialog.title };
        if (String(this.title).startsWith("Odoo")) {
            this.title = titles[this.props.type];
        }
    },
});
patch(WarningDialog.prototype, {
    inferTitle() {
        const title = super.inferTitle();
        return String(title).startsWith("Odoo") ? _t("Please check") : title;
    },
});

patch(SettingsFormCompiler.prototype, {
    compileApp(el, params) {
        el.setAttribute("logo", `/hotel_base/static/img/apps/${el.getAttribute("name")}.svg`);
        return super.compileApp(el, params);
    },
});

// The browser tab carries the hotel's name, before the name of the page.
registry.category("services").add("hotel_title", {
    dependencies: ["title"],
    start(env, { title }) {
        title.setParts({ hotel: user.activeCompany.name });
    },
});
