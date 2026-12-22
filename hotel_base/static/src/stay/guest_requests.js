/**
 * Guest requests on the phone (template hotel_base.guest_requests, which also describes the server's side): tap a tile, choose
 * how many or when, send, and follow it until it is done. The chosen time is set on the real sky over the hotel.
 */
import { skyColours, sunHeight } from "./sky_ribbon";
import { timeRing } from "./time_ring";

const POLL = 6000; // while something is on its way
const POLL_IDLE = 45000;
const DAY = 1440;
const ms = (iso) => Date.parse(iso + "Z"); // hotel time read as UTC, like the sky ribbon
const clock = (minute) => `${String(Math.floor(minute / 60)).padStart(2, "0")}:${String(minute % 60).padStart(2, "0")}`;
const minuteOf = (value) => +value.slice(0, 2) * 60 + +value.slice(3, 5);
const icon = (node, name) => (node.className = `fa ${name}`);
const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

export function guestRequests(root) {
    const $ = (selector, from = root) => from.querySelector(selector);
    const text = (key) => $(`[data-text=${key}]`).textContent;
    const sheet = $(".o_hgr_sheet");
    const hours = $(".o_hgr_hours"), time = $(".o_hgr_clock"), words = $(".o_hgr_words textarea");
    const language = document.documentElement.lang || "en";
    const cards = new Map();
    let page = JSON.parse(root.dataset.page);
    let received = Date.now();
    let choice = null; // {tile, quantity, room, day, minute}
    let timer = null;

    const now = () => page.now + Date.now() - received;
    const hotelNow = () => ms(page.story.now) + Date.now() - received;

    async function post(path = "", params = {}) {
        const response = await fetch(root.dataset.url + path, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ jsonrpc: "2.0", method: "call", params }),
        });
        const { error, result } = await response.json();
        if (error) {
            throw Object.assign(new Error(error.data?.message || error.message), { refused: true });
        }
        page = result;
        received = Date.now();
        follow();
        root.dispatchEvent(new CustomEvent("hotel-requests", { bubbles: true, detail: page }));
    }

    // ------------------------------------------------------------------
    // Following what was asked
    // ------------------------------------------------------------------
    function follow(first = false) {
        const list = $(".o_hgr_list");
        $(".o_hgr_follow").hidden = !page.requests.length;
        const shown = page.requests.map((request) => {
            let card = cards.get(request.id);
            if (!card) {
                card = $(".o_hgr_card").content.firstElementChild.cloneNode(true);
                card.classList.toggle("is-new", !first);
                $(".o_hgr_cancel", card).addEventListener("click", (ev) => cancel(request.id, ev.currentTarget));
                cards.set(request.id, card);
            } else if (card.request.state !== request.state || card.request.reply !== request.reply) {
                card.classList.remove("is-new", "is-changed");
                void card.offsetWidth; // plays the glow again
                card.classList.add("is-changed");
                navigator.vibrate?.(40);
                $(".o_hgr_live").textContent = [request.name, request.status, request.reply].filter(Boolean).join(". ");
            }
            card.request = request;
            card.dataset.state = request.state;
            icon($(".o_hgr_ring i", card), request.state === "done" ? "fa-check" : request.icon);
            $("h3", card).textContent = page.rooms.length ? `${request.name} · ${request.room}` : request.name;
            $(".o_hgr_status", card).textContent = request.status;
            $(".o_hgr_said", card).textContent = request.note;
            $(".o_hgr_reply", card).textContent = request.reply;
            const reached = ["new", "accepted", "done"].indexOf(request.state);
            $(".o_hgr_steps", card).replaceChildren(...request.steps.map((label, index) => {
                const step = document.createElement("li");
                step.textContent = label;
                step.className = index < reached || request.state === "done" ? "is-done" : index === reached ? "is-now" : "";
                if (index === reached) {
                    step.setAttribute("aria-current", "step");
                }
                return step;
            }));
            $(".o_hgr_cancel", card).hidden = request.state !== "new";
            return card;
        });
        if (shown.some((card, index) => list.children[index] !== card) || list.children.length !== shown.length) {
            list.replaceChildren(...shown);
        }
        tick();
        clearTimeout(timer);
        timer = setTimeout(poll, page.requests.some((request) => ["new", "accepted"].includes(request.state)) ? POLL : POLL_IDLE);
    }

    function tick() {
        for (const card of cards.values()) {
            const { request } = card;
            const ring = timeRing(request, now());
            const open = ["new", "accepted"].includes(request.state);
            card.style.setProperty("--share", open ? ring.share : 1);
            $(".o_hgr_left", card).textContent = open && !ring.planned && ring.minutes > 0 ? `${ring.minutes} ${text("minutes")}` : "";
        }
    }

    async function poll() {
        clearTimeout(timer);
        if (document.hidden) {
            return; // visibilitychange continues
        }
        try {
            await post();
        } catch (error) {
            if (!error.refused) {
                timer = setTimeout(poll, POLL); // no connection for a moment
            } // refused: the stay has ended
        }
    }

    async function cancel(id, button) {
        if (!button.dataset.sure) {
            const label = button.textContent;
            button.dataset.sure = "1";
            button.textContent = text("sure");
            setTimeout(() => {
                delete button.dataset.sure;
                button.textContent = label;
            }, 4000);
            return;
        }
        button.disabled = true;
        try {
            await post("/cancel", { request_id: id });
        } catch (error) {
            $(".o_hgr_status", cards.get(id)).textContent = error.refused ? error.message : text("offline");
        }
        button.disabled = false;
    }

    // ------------------------------------------------------------------
    // Asking
    // ------------------------------------------------------------------
    function open(tile) {
        const { day, minute } = tile.ask_time ? startTime(tile) : {};
        choice = { tile, quantity: 1, room: page.rooms[0]?.id, day, minute };
        icon($("header i", sheet), tile.icon);
        $("h2", sheet).textContent = tile.name;
        $(".o_hgr_about", sheet).textContent = tile.description;
        $(".o_hgr_sky").hidden = $(".o_hgr_when").hidden = !tile.ask_time;
        time.disabled = !tile.ask_time; // a hidden required field would block the form
        $(".o_hgr_qty").hidden = !tile.ask_quantity;
        $(".o_hgr_words span").textContent = tile.note_hint || text("note");
        words.value = "";
        words.required = tile.ask_note;
        $(".o_hgr_fine").hidden = !tile.prices.length;
        $(".o_hgr_error").textContent = "";
        $(".o_hgr_rooms").hidden = !page.rooms.length;
        sheet.showModal();
        draw();
        $(".o_hgr_send").focus({ preventScroll: true });
    }

    /** The days of the stay that are still ahead. */
    function days() {
        const today = new Date(hotelNow()).toISOString().slice(0, 10);
        const ahead = page.story.days.map((day) => day.date).filter((date) => date >= today).slice(0, 7);
        return ahead.length ? ahead : [today];
    }

    const earliest = (day) => Math.max(0, Math.ceil((hotelNow() - ms(day)) / 60e3) + 2);

    function startTime(tile) {
        const [today, next] = days();
        if (tile.rings) {
            return earliest(today) <= 420 || !next ? { day: today, minute: Math.max(420, earliest(today)) } : { day: next, minute: 420 };
        }
        return later(30);
    }

    function later(minutes) {
        const [today, next] = days();
        const minute = Math.ceil((earliest(today) + minutes) / 5) * 5;
        return minute < DAY ? { day: today, minute } : next ? { day: next, minute: minute - DAY } : { day: today, minute: DAY - 5 };
    }

    /** A time that has passed today means tomorrow, as people say it. */
    function setTime(day, minute) {
        const [today, next] = days();
        if (day === today && minute < earliest(today)) {
            [day, minute] = next ? [next, minute] : [today, earliest(today)];
        }
        Object.assign(choice, { day, minute });
        draw();
    }

    function dayName(day) {
        const distance = Math.round((ms(day) - ms(days()[0])) / (DAY * 60e3));
        const name = distance < 2
            ? new Intl.RelativeTimeFormat(language, { numeric: "auto" }).format(distance, "day")
            : new Intl.DateTimeFormat(language, { timeZone: "UTC", weekday: "short", day: "numeric" }).format(ms(day));
        return name.charAt(0).toUpperCase() + name.slice(1);
    }

    function chips(selector, items) {
        $(selector).replaceChildren(...items.map(({ label, picked, pick }) => {
            const chip = document.createElement("button");
            chip.type = "button";
            chip.textContent = label;
            chip.setAttribute("aria-pressed", picked);
            chip.addEventListener("click", () => {
                const index = [...chip.parentNode.children].indexOf(chip);
                pick();
                $(selector).children[index]?.focus();
            });
            return chip;
        }));
    }

    function draw() {
        const { tile, quantity, day, minute } = choice;
        $(".o_hgr_qty output").textContent = quantity;
        $(".o_hgr_total").textContent = tile.prices[quantity - 1] || "";
        $(".o_hgr_qty [data-step='-1']").disabled = quantity < 2;
        $(".o_hgr_qty [data-step='1']").disabled = quantity > 9;
        chips(".o_hgr_rooms", page.rooms.map((room) => ({
            label: room.name, picked: choice.room === room.id, pick: () => ((choice.room = room.id), draw()),
        })));
        if (!tile.ask_time) {
            return;
        }
        const list = days();
        const first = day === list[0] ? Math.ceil(earliest(day) / 5) * 5 : 0;
        const at = (value) => ({ picked: value.day === day && value.minute === minute, pick: () => setTime(value.day, value.minute) });
        const sun = page.story.days.find((each) => each.date === day);
        chips(".o_hgr_days", list.length < 2 ? [] : list.map((date) => ({
            label: dayName(date), picked: date === day, pick: () => setTime(date, minute),
        })));
        chips(".o_hgr_times", [
            ...(tile.rings ? [] : [["soon", 30], ["hour", 60]].map(([key, wait]) => ({ label: text(key), ...at(later(wait)) }))),
            ...["sunrise", "sunset"].filter((key) => sun?.[key] && (key === "sunrise" || !tile.rings) && minuteOf(sun[key]) > first)
                .map((key) => ({ label: `${text(key)} ${sun[key]}`, ...at({ day, minute: minuteOf(sun[key]) }) })),
            ...(tile.rings ? [360, 420, 480] : []).map((value) => ({ label: clock(value), ...at({ day, minute: value }) })),
        ]);
        hours.min = first;
        hours.value = minute;
        hours.setAttribute("aria-valuetext", `${dayName(day)}, ${clock(minute)}`);
        time.value = $(".o_hgr_digits").textContent = clock(minute);
        $(".o_hgr_day").textContent = dayName(day);
        // The slider is the sky of that day; above it the sky at the chosen minute, with the sun or the moon where it stands
        const moment = (value) => ms(day) + value * 60e3;
        const stops = Array.from({ length: 25 }, (_, i) => skyColours(page.story, moment(first + ((DAY - 5 - first) * i) / 24))[1]);
        hours.style.setProperty("--track", `linear-gradient(90deg, ${stops.join(",")})`);
        const window_ = $(".o_hgr_sky");
        const height = sunHeight(page.story, moment(minute));
        window_.style.background = `linear-gradient(${skyColours(page.story, moment(minute)).join(",")})`;
        $(".o_hgr_stars").style.opacity = Math.min(Math.max(-height * 1.8, 0), 1);
        const orb = $(".o_hgr_orb");
        orb.classList.toggle("is-moon", height < 0);
        orb.style.transform = `translate(${(minute / DAY) * (window_.clientWidth - 44)}px, ${(1 - Math.abs(height)) * (window_.clientHeight - 56)}px)`;
    }

    async function send(ev) {
        ev.preventDefault();
        const button = $(".o_hgr_send");
        if (button.disabled) {
            return;
        }
        button.disabled = true;
        $(".o_hgr_error").textContent = "";
        const { tile, quantity, room, day, minute } = choice;
        try {
            await post("/submit", {
                type_id: tile.id, quantity, note: words.value, room_id: room || null, wanted_at: day ? `${day}T${clock(minute)}` : null,
            });
            sheet.close();
            navigator.vibrate?.(20);
            $(".o_hgr_live").textContent = text("sent");
            $(".o_hgr_follow").scrollIntoView({ block: "nearest", behavior: calm() ? "auto" : "smooth" });
        } catch (error) {
            $(".o_hgr_error").textContent = error.refused ? error.message : text("offline");
        } finally {
            button.disabled = false;
        }
    }

    root.addEventListener("click", (ev) => {
        const tile = ev.target.closest(".o_hgr_tile"), step = ev.target.closest("[data-step]");
        if (tile) {
            open(page.types.find((type) => type.id === +tile.dataset.type));
        } else if (step) {
            choice.quantity += +step.dataset.step;
            draw();
        } else if (ev.target === sheet || ev.target.closest(".o_hgr_close")) {
            sheet.close(); // also a tap beside the sheet
        }
    });
    hours.addEventListener("input", () => setTime(choice.day, +hours.value));
    time.addEventListener("click", () => time.showPicker?.());
    time.addEventListener("change", () => time.value && setTime(choice.day, minuteOf(time.value)));
    $("form", sheet).addEventListener("submit", send);
    document.addEventListener("visibilitychange", () => document.hidden || poll());
    setInterval(tick, 10000);
    follow(true);
}

document.querySelectorAll(".o_hgr").forEach(guestRequests);
