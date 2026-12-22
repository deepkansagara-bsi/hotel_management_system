import { Interaction } from "@web/public/interaction";
import { registry } from "@web/core/registry";
import { _t } from "@web/core/l10n/translation";
import { rpc } from "@web/core/network/rpc";

// One colour per room type, in the order the hotel lists them. Gold is kept for "your room".
const TYPE_COLORS = ["#4fd1c5", "#ff7f9a", "#9d8cff", "#5ab8ff", "#a6e07a", "#ff9a5a", "#e48cff", "#f0d56a"];
const calm = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/** Element with attributes and children: text is always inserted as text. */
function h(tag, attrs = {}, ...children) {
    const el = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs)) {
        if (value === false || value == null) {
            continue;
        }
        if (key === "class") {
            el.className = value;
        } else if (key === "vars") {
            Object.entries(value).forEach(([name, color]) => el.style.setProperty(name, color));
        } else {
            el.setAttribute(key, value === true ? "" : value);
        }
    }
    el.append(...children.flat().filter((child) => child != null && child !== false));
    return el;
}

/**
 * Choose the floor and the room of the stay in a live 3D model of the hotel (building.js), or in a flat plan when
 * there is no WebGL. The lists beside the model show the same choices, so everything works from the keyboard too.
 */
export class HotelPicker extends Interaction {
    static selector = ".hw-pick";
    dynamicContent = {
        ".hw-search": { "t-on-hotel-search": this.onSearch, "t-on-submit": this.onSubmit },
        _root: {
            "t-on-click": this.onClick,
            "t-on-pointerover": this.onOver,
            "t-on-pointerout": this.onOut,
            "t-on-focusin": this.onOver,
            "t-on-focusout": this.onOut,
            "t-on-change": this.onChange,
        },
        ".hw-pick__canvas": { "t-on-keydown": this.onKey },
        _document: { "t-on-keydown": this.onEscape, "t-on-hotel-sky": (ev) => this.building?.setSky(ev.detail) },
    };

    setup() {
        const $ = (selector) => this.el.querySelector(selector);
        this.ui = {
            stage: $(".hw-pick__stage"),
            canvas: $(".hw-pick__canvas"),
            facade: $(".hw-pick__facade"),
            tip: $(".hw-pick__tip"),
            hint: $(".hw-pick__hint"),
            back: $(".hw-pick__back"),
            wait: $(".hw-pick__wait"),
            mode: $(".hw-pick__mode"),
            chosen: $(".hw-pick__chosen"),
            status: $(".hw-pick__status"),
            types: $(".hw-pick__types"),
            typesBlock: $(".hw-pick__types-block"),
            floors: $(".hw-pick__floors"),
            floorsBlock: $(".hw-pick__floors-block"),
            planBlock: $(".hw-pick__plan-block"),
            rooms: $(".hw-pick__rooms"),
            room: $(".hw-pick__room"),
            search: $(".hw-search"),
        };
        // floor: the open floor (index), hover: floor or room under the pointer or focus, room / type / rate: the guest's choice
        this.state = { floor: null, hover: null, hoverRoom: null, room: null, type: null, rate: null };
        this.data = null;
    }

    start() {
        this.registerCleanup(() => this.building?.dispose());
        this.load();
        const observer = new IntersectionObserver((entries) => {
            if (entries.some((entry) => entry.isIntersecting)) {
                observer.disconnect();
                this.waitFor(this.start3D());
            }
        }, { rootMargin: "500px" });
        observer.observe(this.el);
        this.registerCleanup(() => observer.disconnect());
    }

    // ---------------------------------------------------------------- data
    get params() {
        return Object.fromEntries(new FormData(this.ui.search));
    }

    async load(params = this.params) {
        const request = (this.request = {});
        this.ui.stage.classList.add("is-loading");
        let data;
        try {
            data = await this.waitFor(rpc("/book/rooms", { params }));
        } catch {
            this.ui.status.textContent = _t("We could not load the rooms. Please try again in a moment.");
            this.ui.status.classList.add("is-bad");
            this.ui.wait.hidden = true;
            return;
        }
        if (request !== this.request) {
            return;
        }
        this.ui.stage.classList.remove("is-loading");
        this.apply(data);
    }

    onSearch(ev) {
        this.load(ev.detail);
    }
    onSubmit(ev) {
        ev.preventDefault();
        this.load();
    }

    apply(data) {
        this.data = data;
        this.types = new Map(data.types.map((type, index) => [type.id, { ...type, color: TYPE_COLORS[index % TYPE_COLORS.length] }]));
        this.floors = data.floors;
        this.rooms = new Map();
        this.floors.forEach((floor, index) => floor.rooms.forEach((room) => this.rooms.set(room.id, { ...room, floor: index })));
        const { state } = this;
        if (state.room && !this.rooms.get(state.room)?.free) {
            const gone = this.rooms.get(state.room);
            state.room = null;
            this.say(gone ? _t("Room %s is not available for these dates.", gone.number) : "", true);
        }
        if (state.floor != null && !this.floors[state.floor]?.rooms.length) {
            state.floor = null;
        }
        state.type = this.types.has(state.type) ? state.type : null;
        const offered = this.rooms.get(state.room) && this.types.get(this.rooms.get(state.room).type).rates;
        if (!offered?.some((rate) => rate.id === state.rate)) {
            state.rate = offered?.[0]?.id ?? null;
        }
        this.render();
        this.building?.setData({ ...data, colors: this.colors, types: [...this.types.values()] });
        this.sync();
        this.summary();
    }

    get colors() {
        return Object.fromEntries([...this.types.values()].map((type) => [type.id, type.color]));
    }

    summary() {
        const free = [...this.rooms.values()].filter((room) => room.free).length;
        let text;
        if (this.data.error) {
            text = this.data.error;
        } else if (!this.types.size) {
            text = _t("Rooms cannot be chosen online yet. Please contact the hotel.");
        } else if (!free) {
            text = _t("No room is free for %(dates)s. Try other dates.", { dates: this.data.dates });
        } else {
            text = _t("%(rooms)s free for %(dates)s, %(guests)s.", {
                rooms: free === 1 ? _t("1 room is") : _t("%s rooms are", free),
                dates: this.data.dates,
                guests: this.data.guests,
            });
        }
        this.ui.status.textContent = text;
        this.ui.status.classList.toggle("is-bad", Boolean(this.data.error) || !free);
    }

    // ---------------------------------------------------------------- 3D model
    async start3D() {
        try {
            const model = (this.model ??= await import(this.el.dataset.model));
            if (this.isDestroyed || !model.can3D()) {
                this.model = null;
                return this.flat();
            }
            this.building = model.createBuilding(this.ui.canvas, {
                name: this.el.dataset.hotel,
                place: this.el.dataset.place,
                sky: document.documentElement.dataset.sky,
                on: {
                    hover: (floor) => this.hover({ floor }),
                    hoverRoom: (room) => this.hover({ hoverRoom: room }),
                    move: (point) => this.place(point),
                    open: (floor) => this.open(floor),
                    pick: (room) => this.pick(room),
                    back: () => this.back(),
                },
            });
            if (this.data) {
                this.building.setData({ ...this.data, colors: this.colors, types: [...this.types.values()] });
            }
            this.setMode("3d");
        } catch (error) {
            console.error(error);
            this.flat();
        }
    }

    /** No WebGL, or the guest prefers the plan: the facade as HTML with the same choices. */
    flat() {
        this.setMode("flat");
    }
    setMode(mode) {
        this.mode = mode;
        this.el.classList.toggle("is-3d", mode === "3d");
        this.ui.canvas.hidden = mode !== "3d";
        this.ui.facade.hidden = mode !== "flat";
        this.ui.wait.hidden = true;
        this.ui.mode.hidden = !this.model;
        if (mode === "flat") {
            this.renderFacade();
        }
        this.sync();
    }
    toggleMode() {
        if (this.mode === "3d") {
            this.setMode("flat");
        } else if (this.building) {
            this.setMode("3d");
        } else {
            this.ui.wait.hidden = false;
            this.waitFor(this.start3D());
        }
    }

    // ---------------------------------------------------------------- choices
    open(index) {
        const floor = this.floors[index];
        if (!floor?.rooms.length) {
            return;
        }
        this.state.floor = index;
        this.state.hover = null;
        const free = floor.rooms.filter((room) => room.free).length;
        this.say(_t("%(floor)s: %(free)s of %(total)s rooms free.", { floor: floor.name, free, total: floor.rooms.length }));
        this.sync();
        if (document.activeElement !== this.ui.canvas) {
            this.ui.rooms.querySelector("button")?.focus({ preventScroll: true });
        }
    }
    back() {
        if (this.state.floor == null) {
            return;
        }
        const floor = this.floors[this.state.floor];
        this.state.floor = null;
        this.state.hoverRoom = null;
        this.sync();
        if (document.activeElement !== this.ui.canvas) {
            this.ui.floors.querySelector(`[data-floor="${this.floors.indexOf(floor)}"]`)?.focus({ preventScroll: true });
        }
    }
    pick(id) {
        const room = this.rooms.get(id);
        if (!room?.free) {
            return room && this.say(_t("Room %s is not available for these dates.", room.number));
        }
        const { state } = this;
        state.room = id;
        state.floor = room.floor;
        if (!this.types.get(room.type).rates.some((rate) => rate.id === state.rate)) {
            state.rate = this.types.get(room.type).rates[0]?.id ?? null;
        }
        this.say(_t("Room %(number)s chosen.", { number: room.number }));
        this.sync();
    }
    hover({ floor, hoverRoom }) {
        const { state } = this;
        if (floor !== undefined) {
            state.hover = floor;
        }
        if (hoverRoom !== undefined) {
            state.hoverRoom = hoverRoom;
        }
        this.sync();
    }
    best() {
        const free = [...this.rooms.values()].filter((room) => room.free);
        if (!free.length) {
            return;
        }
        // The top of the range that is free, as high up as possible, from the middle of the floor outwards.
        const price = (room) => this.types.get(room.type).price;
        const middle = (room) => {
            const rooms = this.floors[room.floor].rooms;
            return Math.abs(rooms.findIndex((other) => other.id === room.id) - (rooms.length - 1) / 2);
        };
        free.sort((a, b) => price(b) - price(a) || b.floor - a.floor || middle(a) - middle(b));
        this.pick(free[0].id);
        this.ui.room.scrollIntoView({ block: "nearest", behavior: calm() ? "auto" : "smooth" });
    }
    say(text, replace = false) {
        if (replace || text) {
            this.ui.status.textContent = text;
        }
    }

    // ---------------------------------------------------------------- events
    onClick(ev) {
        const target = ev.target.closest("[data-act], [data-floor], [data-room], [data-type]");
        if (!target || !this.el.contains(target) || target.closest(".hw-search")) {
            return;
        }
        const { dataset } = target;
        if (dataset.act === "best") {
            this.best();
        } else if (dataset.act === "back") {
            this.back();
        } else if (dataset.act === "mode") {
            this.toggleMode();
        } else if (dataset.act === "clear") {
            this.state.room = null;
            this.sync();
        } else if (dataset.room) {
            this.pick(+dataset.room);
        } else if (dataset.floor) {
            this.open(+dataset.floor);
        } else if (dataset.type) {
            this.state.type = this.state.type === +dataset.type ? null : +dataset.type;
            this.sync();
        }
    }
    onChange(ev) {
        if (ev.target.name === "pick_rate") {
            this.state.rate = +ev.target.value;
            this.sync();
        }
    }
    onOver(ev) {
        const { dataset } = ev.target.closest?.("[data-floor], [data-room]") || {};
        this.overCanvas = false;
        if (dataset?.room) {
            this.hover({ hoverRoom: +dataset.room });
        } else if (dataset?.floor) {
            this.hover({ floor: +dataset.floor });
        }
    }
    onOut(ev) {
        const target = ev.target.closest?.("[data-floor], [data-room]");
        if (target && !target.contains(ev.relatedTarget)) {
            this.hover({ floor: null, hoverRoom: null });
        }
    }
    onEscape(ev) {
        if (ev.key === "Escape" && this.state.floor != null && this.el.contains(document.activeElement)) {
            this.back();
        }
    }
    /** Arrow keys on the model do what the pointer does: up and down choose a floor, left and right a room. */
    onKey(ev) {
        const { state } = this;
        const lodging = this.floors.map((floor, index) => (floor.rooms.length ? index : -1)).filter((index) => index >= 0);
        const move = (list, from, step) => list[Math.min(Math.max(list.indexOf(from) + step, 0), list.length - 1)];
        if (state.floor == null) {
            const step = { ArrowUp: 1, ArrowDown: -1 }[ev.key];
            if (step) {
                state.hover = state.hover == null ? lodging[step > 0 ? lodging.length - 1 : 0] : move(lodging, state.hover, step);
                const floor = this.floors[state.hover];
                this.say(`${floor.name}: ${_t("%(free)s of %(total)s rooms free.", { free: floor.rooms.filter((r) => r.free).length, total: floor.rooms.length })}`);
            } else if ((ev.key === "Enter" || ev.key === " ") && state.hover != null) {
                this.open(state.hover);
            } else {
                return;
            }
        } else {
            const floor = this.floors[state.floor];
            const ids = floor.rooms.map((room) => room.id);
            const step = { ArrowRight: 1, ArrowLeft: -1 }[ev.key];
            if (step) {
                state.hoverRoom = state.hoverRoom == null ? ids[0] : move(ids, state.hoverRoom, step);
                this.say(_t("Room %s", this.rooms.get(state.hoverRoom).number));
            } else if (ev.key === "ArrowUp" || ev.key === "ArrowDown") {
                this.open(move(lodging, state.floor, ev.key === "ArrowUp" ? 1 : -1));
            } else if ((ev.key === "Enter" || ev.key === " ") && state.hoverRoom != null) {
                this.pick(state.hoverRoom);
            } else if (ev.key === "Escape") {
                this.back();
            } else {
                return;
            }
        }
        ev.preventDefault();
        this.sync();
    }
    // ---------------------------------------------------------------- drawing the lists
    typeLine(type) {
        return [`${type.size} m²`, type.bed, _t("up to %s adults", type.adults)].filter(Boolean).join(" · ");
    }
    typeStatus(type) {
        if (type.bookable) {
            return type.left === 1 ? _t("1 room left") : _t("%s rooms left", type.left);
        }
        if (type.rule && type.fits && type.left) {
            return type.rule;
        }
        return type.fits ? _t("Fully booked") : _t("Too small for your party");
    }
    floorInfo(floor) {
        const types = [...new Set(floor.rooms.map((room) => room.type))].map((id) => this.types.get(id));
        const free = floor.rooms.filter((room) => room.free).length;
        const cheapest = types.filter((type) => type.price_label).sort((a, b) => a.price - b.price)[0];
        return { types, free, total: floor.rooms.length, cheapest };
    }

    render() {
        const { ui } = this;
        const has = this.types.size > 0;
        ui.typesBlock.hidden = ui.floorsBlock.hidden = !has;
        ui.types.replaceChildren(
            ...[...this.types.values()].map((type) =>
                h("li", {}, h("button", { type: "button", class: "hw-pick__type", "data-type": type.id, "aria-pressed": "false", vars: { "--c": type.color } },
                    h("i", { class: "hw-pick__swatch", "aria-hidden": "true" }),
                    h("span", { class: "hw-pick__type-text" }, h("strong", {}, type.name), h("small", {}, this.typeLine(type))),
                    h("span", { class: "hw-pick__type-price hw-num" },
                        type.price_label ? [h("small", {}, _t("from")), h("strong", {}, type.rate), h("small", {}, type.unit)] : "",
                        h("em", { class: type.bookable ? "" : "is-out" }, this.typeStatus(type))))))
        );
        ui.floors.replaceChildren(
            ...this.floors.map((floor, index) => {
                const info = this.floorInfo(floor);
                if (!floor.rooms.length) {
                    return h("li", { class: "hw-pick__floor is-public" }, h("span", { class: "hw-pick__floor-main" }, h("strong", {}, floor.name), h("small", {}, _t("No guest rooms"))));
                }
                return h("li", { class: "hw-pick__floor" }, h("button", { type: "button", "data-floor": index },
                    h("span", { class: "hw-pick__floor-main" },
                        h("strong", {}, floor.name),
                        h("small", {}, info.types.map((type) => type.name).join(", "))),
                    h("span", { class: "hw-pick__dots", "aria-hidden": "true" },
                        floor.rooms.map((room) => h("i", { class: room.free ? "" : "is-busy", vars: { "--c": this.types.get(room.type).color } }))),
                    h("span", { class: "hw-pick__floor-free hw-num" }, h("strong", {}, info.free), ` / ${info.total} `, h("small", {}, _t("free")))));
            }).reverse()
        );
        this.renderPlan();
        if (this.mode === "flat") {
            this.renderFacade();
        }
    }

    renderPlan() {
        const floor = this.floors[this.state.floor];
        this.ui.rooms.replaceChildren(
            ...(floor?.rooms || []).map((room) => {
                const type = this.types.get(room.type);
                return h("li", {}, h("button", { type: "button", class: "hw-pick__tile", "data-room": room.id, "aria-disabled": room.free ? false : "true", "aria-pressed": "false", vars: { "--c": type.color } },
                    h("strong", { class: "hw-num" }, room.number),
                    h("small", {}, type.name),
                    h("span", { class: "hw-pick__tile-state" }, room.free ? _t("Free") : _t("Not available"))));
            })
        );
    }

    /** Flat plan of the building for guests without WebGL: one window per room, top floor first. */
    renderFacade() {
        const rows = this.floors.map((floor, index) => {
            const name = h("button", { type: "button", class: "hw-pick__row-name", "data-floor": floor.rooms.length ? index : false, disabled: floor.rooms.length ? false : true }, floor.name);
            const windows = floor.rooms.length
                ? floor.rooms.map((room) => h("button", { type: "button", class: "hw-pick__window", "data-room": room.id, "aria-disabled": room.free ? false : "true", vars: { "--c": this.types.get(room.type).color }, "aria-label": `${_t("Room %s", room.number)}, ${this.types.get(room.type).name}, ${room.free ? _t("free") : _t("not available")}` }, room.number))
                : [h("span", { class: "hw-pick__arcade", "aria-hidden": "true" })];
            return h("div", { class: "hw-pick__row" }, name, h("div", { class: "hw-pick__bays" }, windows));
        });
        this.ui.facade.replaceChildren(
            h("p", { class: "hw-pick__roof" }, h("strong", {}, this.el.dataset.hotel), h("small", {}, this.el.dataset.place)),
            h("div", { class: "hw-pick__rows" }, rows.reverse())
        );
    }

    // ---------------------------------------------------------------- keeping the screen in step with the choices
    sync() {
        const { state, ui } = this;
        if (!this.data) {
            return;
        }
        const open = state.floor != null && this.floors[state.floor];
        const chosen = this.rooms.get(state.room);
        this.el.classList.toggle("is-open", Boolean(open));
        ui.back.hidden = !open;
        ui.mode.textContent = this.mode === "3d" ? _t("Show the plan") : _t("Show the 3D model");
        ui.hint.textContent = !this.types.size ? "" : open ? _t("Choose a room. Escape goes back to the building.") : _t("Point at a floor, click to open it.");
        for (const button of ui.types.querySelectorAll("[data-type]")) {
            const on = state.type === +button.dataset.type;
            button.setAttribute("aria-pressed", String(on));
            button.classList.toggle("is-dim", state.type != null && !on);
        }
        for (const button of this.el.querySelectorAll(".hw-pick__floors [data-floor], .hw-pick__row-name[data-floor]")) {
            const index = +button.dataset.floor;
            button.classList.toggle("is-open", index === state.floor);
            button.classList.toggle("is-hover", index === state.hover);
            button.classList.toggle("is-dim", state.type != null && !this.floors[index].rooms.some((room) => room.type === state.type));
            if (index === state.floor) {
                button.setAttribute("aria-current", "true");
            } else {
                button.removeAttribute("aria-current");
            }
        }
        // the plan list follows the open floor
        ui.planBlock.hidden = !open;
        if (open) {
            if (ui.planBlock.dataset.floor !== String(state.floor)) {
                ui.planBlock.dataset.floor = state.floor;
                this.renderPlan();
            }
            const info = this.floorInfo(open);
            ui.planBlock.querySelector("h3").textContent = `${open.name}: ${_t("%(free)s of %(total)s free", { free: info.free, total: info.total })}`;
        } else {
            delete ui.planBlock.dataset.floor;
        }
        for (const button of this.el.querySelectorAll("[data-room]")) {
            const id = +button.dataset.room;
            const room = this.rooms.get(id);
            button.classList.toggle("is-mine", id === state.room);
            button.classList.toggle("is-busy", !room.free);
            button.classList.toggle("is-hover", id === state.hoverRoom);
            button.classList.toggle("is-dim", state.type != null && room.type !== state.type);
            if (button.matches(".hw-pick__tile")) {
                button.setAttribute("aria-pressed", String(id === state.room));
            }
        }
        this.card(chosen);
        this.building?.setView({ floor: state.floor, hover: state.hover, hoverRoom: state.hoverRoom, room: state.room, type: state.type });
        ui.canvas.toggleAttribute("data-open", Boolean(open));
        this.tip();
    }

    /** The chosen room: its facts, the rate, the total and the way on. */
    card(room) {
        const { ui, state } = this;
        ui.room.hidden = ui.chosen.hidden = !room;
        ui.stage.classList.toggle("has-chosen", Boolean(room));
        if (!room) {
            ui.room.replaceChildren();
            ui.chosen.replaceChildren();
            return;
        }
        const type = this.types.get(room.type);
        const floor = this.floors[room.floor];
        const rate = type.rates.find((item) => item.id === state.rate) || type.rates[0];
        const query = new URLSearchParams({ ...this.data.params, room: type.id, rate: rate.id, unit: room.id });
        const tour = new URL(type.url, location.origin);
        ui.chosen.replaceChildren(
            h("p", { vars: { "--c": type.color } }, h("strong", {}, _t("Room %s", room.number)), h("span", {}, `${type.name}, ${floor.name}`), h("em", { class: "hw-num" }, `${rate.total} · ${this.data.length}`)),
            h("a", { class: "btn btn-primary", href: `/book/extras?${query}`, rel: "nofollow" }, _t("Book")),
            h("button", { type: "button", class: "hw-pick__x", "data-act": "clear", "aria-label": _t("Choose another room") }, "×")
        );
        ui.room.replaceChildren(
            h("div", { class: "hw-pick__room-head", vars: { "--c": type.color } },
                type.image ? h("img", { src: type.image, alt: "", loading: "lazy", width: 512, height: 341 }) : null,
                h("div", {}, h("p", { class: "hw-pick__room-no hw-num" }, _t("Room %s", room.number)), h("h3", {}, type.name), h("p", {}, floor.name))),
            type.tagline ? h("p", { class: "hw-pick__tag" }, type.tagline) : null,
            h("ul", { class: "hw-pick__facts" },
                h("li", {}, `${type.size} m²`),
                type.bed ? h("li", {}, type.bed) : null,
                h("li", {}, type.children ? _t("Up to %(adults)s adults and %(children)s children", { adults: type.adults, children: type.children }) : _t("Up to %s adults", type.adults)),
                h("li", {}, floor.name)),
            type.rates.length > 1
                ? h("fieldset", { class: "hw-pick__rates" }, h("legend", {}, _t("Rate")),
                    type.rates.map((item) => h("label", {}, h("input", { type: "radio", name: "pick_rate", value: item.id, checked: item.id === rate.id }),
                        h("span", {}, h("strong", {}, item.name), h("small", {}, `${item.breakfast ? _t("Breakfast included") : _t("Room only")}, ${item.refundable ? _t("free cancellation") : _t("non-refundable")}`)),
                        h("b", { class: "hw-num" }, item.total))))
                : null,
            h("p", { class: "hw-pick__total hw-num" }, h("small", {}, `${rate.name}, ${this.data.length}, ${_t("before tax")}`), h("strong", {}, rate.total)),
            h("div", { class: "hw-actions" },
                h("a", { class: "btn btn-primary hw-go", href: `/book/extras?${query}`, rel: "nofollow" }, _t("Book room %s", room.number)),
                h("a", { class: "hw-link", href: tour.pathname + tour.search }, _t("Tour this room"))),
            h("button", { type: "button", class: "hw-pick__clear", "data-act": "clear" }, _t("Choose another room"))
        );
    }

    /** Floor or room under the pointer: what it is and what it costs. */
    tip() {
        const { state, ui } = this;
        let content = null;
        if (state.floor == null && state.hover != null && this.floors[state.hover]?.rooms.length) {
            const floor = this.floors[state.hover];
            const info = this.floorInfo(floor);
            content = [
                h("strong", {}, floor.name),
                h("span", {}, info.types.map((type) => h("i", { vars: { "--c": type.color } }, type.name))),
                h("small", {}, [
                    info.cheapest && `${_t("from")} ${info.cheapest.rate} ${info.cheapest.unit}`,
                    _t("%(free)s of %(total)s rooms free", { free: info.free, total: info.total }),
                ].filter(Boolean).join(" · ")),
            ];
        } else if (state.floor != null && state.hoverRoom != null && this.rooms.get(state.hoverRoom)) {
            const room = this.rooms.get(state.hoverRoom);
            const type = this.types.get(room.type);
            content = [
                h("strong", {}, _t("Room %s", room.number)),
                h("span", {}, h("i", { vars: { "--c": type.color } }, type.name)),
                h("small", {}, room.free ? `${type.rate} ${type.unit}` : _t("Not available for your dates")),
            ];
        }
        ui.tip.hidden = !content || !this.overCanvas;
        if (content) {
            ui.tip.replaceChildren(...content);
        }
    }
    place([x, y]) {
        const { tip, stage } = this.ui;
        if (!this.overCanvas) {
            this.overCanvas = true;
            this.tip();
        }
        if (!tip.hidden) {
            const box = stage.getBoundingClientRect();
            const left = Math.min(Math.max(x - box.left + 16, 8), Math.max(box.width - tip.offsetWidth - 8, 8));
            const top = Math.min(Math.max(y - box.top + 18, 8), Math.max(box.height - tip.offsetHeight - 8, 8));
            tip.style.transform = `translate(${left}px, ${top}px)`;
        }
    }
}
registry.category("public.interactions").add("hotel_website.picker", HotelPicker);
