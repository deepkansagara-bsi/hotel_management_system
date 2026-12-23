import { Component, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { formatCurrency } from "@web/core/currency";
import { useHotkey } from "@web/core/hotkeys/hotkey_hook";

const PHOTO_SIDE = 1600;

/** Shrink a phone photo so that it uploads quickly, also on a weak connection. */
export async function shrinkPhoto(file) {
    const bitmap = await createImageBitmap(file);
    const scale = Math.min(1, PHOTO_SIDE / Math.max(bitmap.width, bitmap.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(bitmap.width * scale);
    canvas.height = Math.round(bitmap.height * scale);
    canvas.getContext("2d").drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    const url = canvas.toDataURL("image/jpeg", 0.8);
    return { name: file.name.replace(/\.\w+$/, "") + ".jpg", datas: url.split(",")[1], url };
}

export const ROOM_SALE_KINDS = {
    minibar: { title: _t("Minibar"), icon: "fa-glass", hint: _t("Tap once for each thing used") },
    laundry: { title: _t("Laundry"), icon: "fa-tint", hint: _t("Tap once for each piece handed over") },
};

/** Minibar or laundry of one room: big picture tiles, tap to count, one button to send. */
export class RoomSaleSheet extends Component {
    static template = "hotel_housekeeping.RoomSaleSheet";
    static props = {
        card: Object,
        kind: String,
        items: Array,
        currencyId: Number,
        close: Function,
        send: Function,
    };

    setup() {
        this.kinds = ROOM_SALE_KINDS;
        this.state = useState({ counts: {} });
        useHotkey("escape", () => this.props.close());
    }

    price(item) {
        return item.prices[this.props.card.tax_key] ?? item.prices[0];
    }

    money(amount) {
        return formatCurrency(amount, this.props.currencyId);
    }

    count(item) {
        return this.state.counts[item.id] || 0;
    }

    add(item, step) {
        this.state.counts[item.id] = Math.max(0, this.count(item) + step);
    }

    get pieces() {
        return Object.values(this.state.counts).reduce((sum, count) => sum + count, 0);
    }

    get total() {
        return this.props.items.reduce((sum, item) => sum + this.count(item) * this.price(item), 0);
    }

    send() {
        const items = this.props.items.filter((item) => this.count(item)).map((item) => [item.id, this.count(item)]);
        this.props.send(items, this.money(this.total));
    }
}

const FINDS = [
    { category: "electronics", label: _t("Phone or charger"), icon: "fa-plug" },
    { category: "clothing", label: _t("Clothing"), icon: "fa-shopping-bag" },
    { category: "documents", label: _t("Papers or card"), icon: "fa-id-card-o" },
    { category: "jewellery", label: _t("Watch or jewellery"), icon: "fa-diamond" },
    { category: "money", label: _t("Money"), icon: "fa-money" },
    { category: "keys", label: _t("Keys"), icon: "fa-key" },
    { category: "toys", label: _t("Toy"), icon: "fa-futbol-o" },
    { category: "bags", label: _t("Bag"), icon: "fa-suitcase" },
    { category: "toiletries", label: _t("Toiletries"), icon: "fa-bath" },
    { category: "other", label: _t("Something else"), icon: "fa-question" },
];
const PLACES = [_t("Housekeeping office"), _t("Front desk"), _t("Safe")];

/** "Found something": photo and one tap on Save; the rest is optional. */
export class FoundSheet extends Component {
    static template = "hotel_housekeeping.FoundSheet";
    static props = {
        card: { type: Object, optional: true },
        close: Function,
        save: Function,
    };

    setup() {
        this.finds = FINDS;
        this.places = PLACES;
        useHotkey("escape", () => this.props.close());
        this.state = useState({ photo: null, busy: false, name: "", category: "other", room: "", location: PLACES[0] });
    }

    async onPhoto(ev) {
        const [file] = ev.target.files;
        if (!file) {
            return;
        }
        this.state.busy = true;
        try {
            this.state.photo = await shrinkPhoto(file);
        } finally {
            this.state.busy = false;
            ev.target.value = "";
        }
    }

    save() {
        const { photo, name, category, room, location } = this.state;
        const chosen = FINDS.find((find) => find.category === category);
        this.props.save({
            name: name.trim() || (category === "other" ? "" : String(chosen.label)),
            category,
            room,
            location: String(location),
            photo: photo?.datas || false,
        });
    }
}
