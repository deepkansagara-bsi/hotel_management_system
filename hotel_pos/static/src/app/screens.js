import { patch } from "@web/core/utils/patch";
import { _t } from "@web/core/l10n/translation";
import { LoginScreen } from "@point_of_sale/app/screens/login_screen/login_screen";
import { SaverScreen } from "@point_of_sale/app/screens/saver_screen/saver_screen";

const { DateTime } = luxon;

/** "22 December 2026" on the start and idle screens of the till. */
const hotelDate = {
    get hotelDate() {
        return DateTime.now().toFormat("d LLLL y");
    },
};

patch(SaverScreen.prototype, hotelDate);
patch(LoginScreen.prototype, hotelDate);
patch(LoginScreen.prototype, {
    get backBtnName() {
        return _t("Back office");
    },
});
