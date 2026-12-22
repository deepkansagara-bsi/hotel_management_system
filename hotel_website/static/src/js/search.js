import { Interaction } from "@web/public/interaction";
import { registry } from "@web/core/registry";
import { _t } from "@web/core/l10n/translation";
import { rpc } from "@web/core/network/rpc";

const MAX_DAYS_AHEAD = 540;
const MAX_NIGHTS = 30;
const { DateTime, Info } = luxon;

/** Search bar: date calendar, guests, and a full-screen step by step version on phones. */
export class HotelSearch extends Interaction {
    static selector = ".hw-search";
    dynamicContent = {
        "input[name=kind]": { "t-on-change": this.onKind },
        ".hw-search__btn": { "t-on-click": this.onToggle },
        ".hw-cal": { "t-on-click": this.onCalendar, "t-on-keydown": this.onCalendarKey },
        ".hw-stepper button": { "t-on-click": this.onStep },
        ".hw-guests input": { "t-on-change": this.refresh },
        "select": { "t-on-change": this.refresh },
        ".hw-search__open": { "t-on-click": this.openPanel },
        ".hw-search__close": { "t-on-click": this.closePanel },
        _root: { "t-on-submit": this.onSubmit },
        _document: { "t-on-click": this.onOutside, "t-on-keydown": this.onEscape },
    };

    setup() {
        this.lang = this.el.dataset.lang;
        this.today = DateTime.fromISO(this.el.dataset.today);
        this.phone = window.matchMedia("(max-width: 767.98px)");
        this.step = 0;
        const start = this.date("check_in") || this.today.plus({ days: 1 });
        this.checkIn = start < this.today ? this.today : start;
        this.checkOut = this.date("check_out") || this.checkIn.plus({ days: 1 });
        if (this.checkOut <= this.checkIn) {
            this.checkOut = this.checkIn.plus({ days: 1 });
        }
        this.day = this.date("date") || this.today.plus({ days: 1 });
        this.month = { range: this.checkIn.startOf("month"), single: this.day.startOf("month") };
    }

    start() {
        this.el.classList.add("is-ready");
        this.registerCleanup(() => {
            this.el.classList.remove("is-ready", "is-open");
            document.body.classList.remove("hw-noscroll");
        });
        this.closePops();
        this.refresh({ silent: true });
    }

    input(name) {
        return this.el.querySelector(`input[name=${name}]`);
    }
    date(name) {
        const value = this.input(name).value;
        return value ? DateTime.fromISO(value) : null;
    }
    get kind() {
        return this.el.querySelector("input[name=kind]:checked").value;
    }
    /** Dates read "Tue 22 Dec 2026" everywhere on the site, whatever the phone's locale. */
    fmt(date, options = "ccc d LLL yyyy") {
        date = date.setLocale(this.lang);
        return typeof options === "string" ? date.toFormat(options) : date.toLocaleString(options);
    }
    out(name, text) {
        this.el.querySelector(`[data-out=${name}]`).textContent = text;
    }

    /** Copy the state to the form fields and labels, and tell the page about the new search. */
    refresh({ silent } = {}) {
        this.input("check_in").value = this.checkIn.toISODate();
        this.input("check_out").value = this.checkOut?.toISODate() || "";
        this.input("date").value = this.day.toISODate();
        const adults = parseInt(this.input("adults").value) || 1;
        const children = parseInt(this.input("children").value) || 0;
        const nights = this.checkOut ? Math.round(this.checkOut.diff(this.checkIn, "days").days) : 0;
        const range = this.checkOut
            ? `${this.fmt(this.checkIn)} – ${this.fmt(this.checkOut)}, ${nights === 1 ? _t("1 night") : _t("%s nights", nights)}`
            : _t("%s – choose check-out", this.fmt(this.checkIn));
        let guests = adults === 1 ? _t("1 adult") : _t("%s adults", adults);
        guests += ", " + (children === 1 ? _t("1 child") : _t("%s children", children));
        const isNight = this.kind === "night";
        this.el.querySelector("[data-pop=range]").textContent = range;
        this.el.querySelector("[data-pop=single]").textContent = this.fmt(this.day);
        this.el.querySelector("[data-pop=guests]").textContent = guests;
        this.out("dates", isNight ? range : this.fmt(this.day));
        this.out("guests", guests);
        for (const stepper of this.el.querySelectorAll(".hw-stepper")) {
            const input = stepper.querySelector("input");
            stepper.querySelector("[data-add='-1']").disabled = +input.value <= +input.min;
            stepper.querySelector("[data-add='1']").disabled = +input.value >= +input.max;
        }
        if (!silent && (this.checkOut || !isNight)) {
            this.el.dispatchEvent(
                new CustomEvent("hotel-search", { bubbles: true, detail: Object.fromEntries(new FormData(this.el)) })
            );
        }
    }

    onKind() {
        this.el.dataset.kind = this.kind;
        this.closePops();
        this.refresh();
        if (this.el.classList.contains("is-open")) {
            this.showStep(0);
        }
    }

    // ---------------------------------------------------------------- popovers
    closePops() {
        for (const pop of this.el.querySelectorAll(".hw-pop")) {
            pop.hidden = true;
        }
        for (const button of this.el.querySelectorAll("[data-pop]")) {
            button.setAttribute("aria-expanded", "false");
        }
    }
    onToggle(ev) {
        const button = ev.currentTarget;
        const isOpen = button.getAttribute("aria-expanded") === "true";
        this.closePops();
        if (!isOpen) {
            this.openPop(button.dataset.pop, button);
        }
    }
    openPop(name, button) {
        const pop = this.el.querySelector(`[data-pop-for=${name}]`);
        if (name !== "guests") {
            this.renderCalendar(name);
        }
        pop.hidden = false;
        if (button) {
            button.setAttribute("aria-expanded", "true");
            const box = button.getBoundingClientRect();
            pop.classList.toggle("is-up", window.innerHeight - box.bottom < pop.offsetHeight + 12 && box.top > pop.offsetHeight + 12);
            pop.querySelector(".sel button, input, button:not(:disabled)")?.focus({ preventScroll: true });
        }
    }
    onOutside(ev) {
        if (!this.el.classList.contains("is-open") && ev.target.isConnected && !ev.target.closest(".hw-pop, [data-pop]")) {
            this.closePops();
        }
    }
    onEscape(ev) {
        if (ev.key !== "Escape") {
            return;
        }
        if (this.el.classList.contains("is-open")) {
            return this.closePanel();
        }
        const open = this.el.querySelector("[data-pop][aria-expanded=true]");
        this.closePops();
        open?.focus();
    }

    // ---------------------------------------------------------------- calendar
    renderCalendar(name, focusDay) {
        const pop = this.el.querySelector(`[data-pop-for=${name}]`);
        const last = this.today.plus({ days: MAX_DAYS_AHEAD });
        const first = this.month[name];
        const inRange = name === "range";
        const weekdays = Info.weekdays("narrow", { locale: this.lang });
        const longDays = Info.weekdays("long", { locale: this.lang });
        const month = (start) => {
            const table = document.createElement("table");
            table.createCaption().textContent = this.fmt(start, { month: "long", year: "numeric" });
            const head = table.createTHead().insertRow();
            weekdays.forEach((day, index) => {
                const cell = document.createElement("th");
                cell.scope = "col";
                cell.abbr = longDays[index];
                cell.textContent = day;
                head.append(cell);
            });
            const body = table.createTBody();
            let row = body.insertRow();
            for (let blank = 1; blank < start.weekday; blank++) {
                row.insertCell();
            }
            for (let day = start; day.month === start.month; day = day.plus({ days: 1 })) {
                if (row.cells.length === 7) {
                    row = body.insertRow();
                }
                const cell = row.insertCell();
                const button = document.createElement("button");
                button.type = "button";
                button.dataset.day = day.toISODate();
                button.textContent = day.day;
                button.disabled = day < this.today || day > last;
                const selected = inRange ? +day === +this.checkIn || +day === +this.checkOut : +day === +this.day;
                let label = this.fmt(day, { weekday: "long", day: "numeric", month: "long", year: "numeric" });
                if (selected) {
                    cell.className = "sel";
                    label += inRange ? (+day === +this.checkIn ? `, ${_t("check-in")}` : `, ${_t("check-out")}`) : `, ${_t("selected")}`;
                } else if (inRange && this.checkOut && day > this.checkIn && day < this.checkOut) {
                    cell.className = "in";
                }
                button.setAttribute("aria-label", label);
                cell.append(button);
            }
            return table;
        };
        const head = document.createElement("div");
        head.className = "hw-cal__head";
        const nav = (delta, label, text, disabled) => {
            const button = Object.assign(document.createElement("button"), { type: "button", textContent: text, disabled });
            button.dataset.month = delta;
            button.setAttribute("aria-label", label);
            return button;
        };
        const hint = document.createElement("p");
        hint.setAttribute("aria-live", "polite");
        hint.textContent = !inRange ? _t("Choose a date") : this.checkOut ? _t("Choose your check-in date") : _t("Now choose your check-out date");
        head.append(
            nav(-1, _t("Earlier months"), "‹", first <= this.today.startOf("month")), hint,
            nav(1, _t("Later months"), "›", first.plus({ months: 1 }) > last)
        );
        const months = document.createElement("div");
        months.className = "hw-cal__months";
        months.append(month(first), month(first.plus({ months: 1 })));
        pop.replaceChildren(head, months);
        if (focusDay) {
            pop.querySelector(`[data-day="${focusDay}"]`)?.focus();
        }
    }
    onCalendar(ev) {
        const name = ev.currentTarget.dataset.popFor;
        const button = ev.target.closest("button");
        if (!button) {
            return;
        }
        if (button.dataset.month) {
            this.month[name] = this.month[name].plus({ months: +button.dataset.month });
            this.renderCalendar(name);
            ev.currentTarget.querySelector(`[data-month="${button.dataset.month}"]`)?.focus();
            return;
        }
        const day = DateTime.fromISO(button.dataset.day);
        let done = true;
        if (name === "single") {
            this.day = day;
        } else if (this.checkOut || day <= this.checkIn) {
            this.checkIn = day;
            this.checkOut = null;
            done = false;
        } else {
            this.checkOut = DateTime.min(day, this.checkIn.plus({ days: MAX_NIGHTS }));
        }
        this.refresh();
        this.renderCalendar(name, button.dataset.day);
        if (done && !this.el.classList.contains("is-open")) {
            this.closePops();
            this.el.querySelector(`[data-pop=${name}]`).focus();
        }
    }
    onCalendarKey(ev) {
        const days = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 }[ev.key];
        const from = ev.target.dataset.day;
        if (!days || !from) {
            return;
        }
        ev.preventDefault();
        const name = ev.currentTarget.dataset.popFor;
        const day = DateTime.fromISO(from).plus({ days });
        if (day < this.today) {
            return;
        }
        if (day < this.month[name] || day >= this.month[name].plus({ months: 2 })) {
            this.month[name] = this.month[name].plus({ months: Math.sign(days) });
            this.renderCalendar(name);
        }
        ev.currentTarget.querySelector(`[data-day="${day.toISODate()}"]`)?.focus();
    }
    onStep(ev) {
        const input = ev.currentTarget.parentElement.querySelector("input");
        input.value = Math.min(Math.max((+input.value || 0) + +ev.currentTarget.dataset.add, +input.min), +input.max);
        this.refresh();
    }

    // ---------------------------------------------------------------- phone panel
    get steps() {
        return this.kind === "night" ? ["dates", "guests"] : ["dates", "time", "guests"];
    }
    openPanel() {
        this.el.classList.add("is-open");
        this.el.setAttribute("role", "dialog");
        document.body.classList.add("hw-noscroll");
        this.showStep(0);
        this.el.querySelector(".hw-search__close").focus();
    }
    closePanel() {
        this.el.classList.remove("is-open", "is-last");
        this.el.removeAttribute("role");
        document.body.classList.remove("hw-noscroll");
        this.setSubmit(this.submitLabel);
        this.closePops();
        this.el.querySelector(".hw-search__open").focus();
    }
    setSubmit(text) {
        const button = this.el.querySelector("[type=submit]");
        this.submitLabel ??= button.textContent;
        button.textContent = text || this.submitLabel;
    }
    showStep(index) {
        this.step = index;
        const name = this.steps[index];
        const isLast = index === this.steps.length - 1;
        this.el.classList.toggle("is-last", isLast);
        for (const field of this.el.querySelectorAll("[data-step]")) {
            field.classList.toggle("is-step", field.dataset.step === name);
        }
        this.closePops();
        if (name === "dates") {
            this.openPop(this.kind === "night" ? "range" : "single");
        } else if (name === "guests") {
            this.openPop("guests");
        }
        this.out("step", { dates: _t("When?"), time: _t("What time?"), guests: _t("Who is coming?") }[name]);
        this.setSubmit(isLast ? "" : _t("Next"));
        this.el.scrollTop = 0;
    }

    onSubmit(ev) {
        if (this.el.classList.contains("is-open") && this.step < this.steps.length - 1) {
            ev.preventDefault();
            if (this.checkOut || this.kind === "day_use") {
                this.showStep(this.step + 1);
            }
            return;
        }
        if (this.kind === "night" && !this.checkOut) {
            ev.preventDefault();
            return this.openPop("range", this.el.querySelector("[data-pop=range]"));
        }
        // Keep only the fields of this kind of stay in the address
        const unused = this.kind === "night" ? ["date", "start", "hours"] : ["check_in", "check_out"];
        for (const name of unused) {
            this.el.querySelector(`[name=${name}]`).disabled = true;
        }
        const button = this.el.querySelector("[type=submit]");
        button.setAttribute("aria-busy", "true");
        button.textContent = _t("Searching…");
        // Restore the form when the guest comes back with the browser's Back button
        this.addListener(window, "pageshow", () => {
            this.el.querySelectorAll(":disabled[name]").forEach((field) => (field.disabled = false));
            this.setSubmit("");
            button.removeAttribute("aria-busy");
        });
    }
}
registry.category("public.interactions").add("hotel_website.search", HotelSearch);

/** Room cards show whether the room is free, and its price, for the dates in the search bar. */
export class HotelLiveRooms extends Interaction {
    static selector = "#wrap:has([data-hw-room]):has(.hw-search)";
    dynamicContent = { _root: { "t-on-hotel-search": this.debounced(this.onSearch, 250) } };

    async onSearch(ev) {
        const request = (this.request = {});
        const { rooms, error } = await this.waitFor(rpc("/book/availability", { params: ev.detail }));
        if (request !== this.request) {
            return;
        }
        for (const line of this.el.querySelectorAll("[data-hw-room]")) {
            const room = rooms[line.dataset.hwRoom];
            line.textContent = error || !room ? "" : room.label;
            line.classList.toggle("is-off", !room?.ok);
        }
    }
}
registry.category("public.interactions").add("hotel_website.live_rooms", HotelLiveRooms);
