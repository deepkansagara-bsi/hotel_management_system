import { patch } from "@web/core/utils/patch";
import { PosOrder } from "@point_of_sale/app/models/pos_order";
import "@pos_loyalty/app/models/pos_order"; // patched first: this one builds on it

const isStayPoints = (program) => program?.hotel_kind === "points";
const round = (order, points) => order.models["decimal.precision"].find((dp) => dp.name === "Product Price").round(points);

patch(PosOrder.prototype, {
    /** Stay points are given for what the guest pays, so not for the part paid with stay points. */
    pointsForPrograms(programs) {
        const result = super.pointsForPrograms(...arguments);
        for (const program of programs.filter(isStayPoints)) {
            const used = this._get_reward_lines()
                .filter((line) => line.reward_id?.program_id?.id === program.id)
                .reduce((sum, line) => sum + line.prices.total_included, 0);
            for (const entry of result[program.id].filter((each) => each.points > 0)) {
                entry.points = Math.max(0, round(this, entry.points + used * program.rule_ids[0].reward_point_amount));
            }
        }
        return result;
    },
    /** What this bill gives can be used from the next one on: it is not the guest's before the bill is paid. */
    _getRealCouponPoints(couponId) {
        const points = super._getRealCouponPoints(...arguments);
        const given = Object.values(this.uiState.couponPointChanges).find((change) => change.coupon_id === couponId);
        const isOurs = given && isStayPoints(this.models["loyalty.program"].get(given.program_id));
        return isOurs ? round(this, points - given.points) : points;
    },
});
