// @odoo-module ignore
// In-room dining page: a cart per outlet, the order sent with the room's QR token, and the status of the stay's orders.
(() => {
    "use strict";

    const main = document.querySelector(".o_hrs_main[data-token]");
    if (!main) {
        return;
    }
    const $ = (selector, root = document) => root.querySelector(selector);
    const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
    const token = main.dataset.token;
    const money = JSON.parse(main.dataset.money);
    const storageKey = `hotel-room-service:${token}`;
    const bar = $(".o_hrs_bar");
    const cart = $(".o_hrs_cart");
    const track = $(".o_hrs_track");
    const sendButton = $(".o_hrs_send");
    const error = $(".o_hrs_error");
    const live = $(".o_hrs_live");
    const finalStates = ["served", "cancelled"];
    const steps = ["received", "preparing", "served"];

    // {outletId: {productId: qty}}, kept while the page is open in this tab
    const carts = JSON.parse(sessionStorage.getItem(storageKey) || "{}");
    let outlet = $(".o_hrs_menu:not([hidden])");
    let pollTimer = null;

    const format = (amount) => {
        const value = amount.toLocaleString(undefined, {
            minimumFractionDigits: money.digits,
            maximumFractionDigits: money.digits,
        });
        return money.after ? `${value}${money.symbol}` : `${money.symbol}${value}`;
    };
    const uuid = () =>
        "10000000-1000-4000-8000-100000000000".replace(/[018]/g, (c) =>
            (c ^ (crypto.getRandomValues(new Uint8Array(1))[0] & (15 >> (c / 4)))).toString(16)
        );
    const dish = (productId) => $(`.o_hrs_dish[data-id="${productId}"]`, outlet);
    const currentCart = () => (carts[outlet.dataset.outlet] ||= {});
    const save = () => sessionStorage.setItem(storageKey, JSON.stringify(carts));

    async function rpc(path, params = {}) {
        const response = await fetch(`/room-service/${token}${path}`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ jsonrpc: "2.0", method: "call", params }),
        });
        const data = await response.json();
        if (data.error) {
            throw Object.assign(new Error(data.error.data?.message || data.error.message), { refused: true });
        }
        return data.result;
    }

    function setQty(productId, qty) {
        const lines = currentCart();
        if (qty > 0) {
            lines[productId] = Math.min(qty, 20);
        } else {
            delete lines[productId];
        }
        save();
        render();
    }

    function render() {
        const lines = currentCart();
        let count = 0;
        let total = 0;
        for (const card of $$(".o_hrs_dish", outlet)) {
            const qty = lines[card.dataset.id] || 0;
            card.classList.toggle("o_hrs_picked", qty > 0);
            const output = $("output", card);
            if (output) {
                output.textContent = qty;
                output.hidden = !qty;
                $(".o_hrs_less", card).hidden = !qty;
            }
        }
        const list = $(".o_hrs_cart_lines");
        list.replaceChildren();
        for (const [productId, qty] of Object.entries(lines)) {
            const card = dish(productId);
            if (!card) {
                delete lines[productId]; // no longer on the menu
                continue;
            }
            const lineTotal = JSON.parse(card.dataset.totals)[qty - 1]; // as the till computes the line
            count += qty;
            total += lineTotal;
            const row = $("#hrs-line").content.firstElementChild.cloneNode(true);
            row.dataset.id = productId;
            $(".o_hrs_line_name", row).textContent = card.dataset.name;
            $(".o_hrs_line_total", row).textContent = format(lineTotal);
            $("output", row).textContent = qty;
            list.append(row);
        }
        bar.hidden = !count || !outlet.dataset.open;
        $(".o_hrs_bar_count").textContent = count;
        $(".o_hrs_bar_total").textContent = format(total);
        $(".o_hrs_cart_total strong").textContent = format(total);
        $(".o_hrs_cart_from").textContent = outlet.dataset.name;
        if (!count && cart.open) {
            cart.close();
        }
    }

    function renderOrders(orders) {
        track.hidden = !orders.length;
        const list = $(".o_hrs_orders");
        list.replaceChildren(
            ...orders.map((order) => {
                const card = $("#hrs-order").content.firstElementChild.cloneNode(true);
                $(".o_hrs_order_where", card).textContent = `${order.outlet} · ${order.time}`;
                $(".o_hrs_order_total", card).textContent = order.total;
                $(".o_hrs_order_items", card).textContent = order.items.join(", ");
                const reached = steps.indexOf(order.status);
                $$(".o_hrs_steps li", card).forEach((step, index) => {
                    step.classList.toggle("o_hrs_done", index <= reached);
                    step.classList.toggle("o_hrs_now", index === reached && order.status !== "served");
                    if (index === reached) {
                        step.setAttribute("aria-current", "step");
                    }
                });
                $(".o_hrs_steps", card).hidden = order.status === "cancelled";
                $(".o_hrs_cancelled", card).hidden = order.status !== "cancelled";
                return card;
            })
        );
        clearTimeout(pollTimer);
        if (orders.some((order) => !finalStates.includes(order.status))) {
            pollTimer = setTimeout(refreshOrders, 20000);
        }
    }

    async function refreshOrders() {
        if (document.hidden) {
            pollTimer = setTimeout(refreshOrders, 20000);
            return;
        }
        try {
            renderOrders((await rpc("/orders")).orders);
        } catch (err) {
            if (err.refused) {
                window.location.reload(); // checked out or the card was renewed: the page says why
            } else {
                pollTimer = setTimeout(refreshOrders, 20000); // offline for a moment
            }
        }
    }

    async function send() {
        const lines = currentCart();
        sendButton.disabled = true;
        error.textContent = "";
        sendButton.dataset.uuid ||= uuid();
        try {
            const result = await rpc("/order", {
                outlet_id: Number(outlet.dataset.outlet),
                items: Object.entries(lines).map(([productId, qty]) => ({ product_id: Number(productId), qty })),
                note: $("#hrs-note").value,
                uuid: sendButton.dataset.uuid,
            });
            carts[outlet.dataset.outlet] = {};
            save();
            $("#hrs-note").value = "";
            delete sendButton.dataset.uuid;
            cart.close();
            render();
            renderOrders(result.orders);
            live.textContent = $("#hrs-sent").textContent;
            track.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
        } catch (err) {
            error.textContent = err.message;
        } finally {
            sendButton.disabled = false;
        }
    }

    document.addEventListener("click", (ev) => {
        const step = ev.target.closest(".o_hrs_qty [data-step]");
        if (step) {
            const productId = (step.closest(".o_hrs_dish") || step.closest("li[data-id]")).dataset.id;
            setQty(productId, (currentCart()[productId] || 0) + Number(step.dataset.step));
            return;
        }
        const tab = ev.target.closest(".o_hrs_outlet");
        if (tab) {
            for (const other of $$(".o_hrs_outlet")) {
                other.setAttribute("aria-selected", other === tab ? "true" : "false");
            }
            for (const menu of $$(".o_hrs_menu")) {
                menu.hidden = menu.dataset.outlet !== tab.dataset.outlet;
            }
            outlet = $(`.o_hrs_menu[data-outlet="${tab.dataset.outlet}"]`);
            render();
        }
    });
    $(".o_hrs_open_cart").addEventListener("click", () => cart.showModal());
    sendButton.addEventListener("click", send);
    cart.addEventListener("click", (ev) => ev.target === cart && cart.close()); // tap outside the sheet

    if (outlet) {
        render();
    }
    refreshOrders();
})();
