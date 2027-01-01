// The guest app: the service worker, "Add to phone", messages on the phone, and the facts of the stay the phone keeps for
// when there is no internet (shown by static/src/app/offline.js). They leave the phone at log out.
import { _t } from "@web/core/l10n/translation";
import { rpc } from "@web/core/network/rpc";
import { registry } from "@web/core/registry";
import { Interaction } from "@web/public/interaction";

const SAVED = "hotel_app_saved";
const NO_HINT = "hotel_app_hint_off";
const PUSH_GUEST = "hotel_app_push_guest";

let installPrompt; // Android and desktop offer it once, early; kept for the button
window.addEventListener("beforeinstallprompt", (event) => {
    event.preventDefault();
    installPrompt = event;
    document.dispatchEvent(new CustomEvent("hotel-installable"));
});

const standalone = () => matchMedia("(display-mode: standalone)").matches || navigator.standalone;
const isIos = () => /iPhone|iPad|iPod/.test(navigator.userAgent);
const bytes = (base64) => Uint8Array.from(atob(base64.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));

export class HotelApp extends Interaction {
    static selector = "#wrapwrap[data-hotel-guest]";
    dynamicContent = {
        "a[href^='/web/session/logout']": { "t-on-click.prevent": this.onLogout },
        ".hw-app-add__go": { "t-on-click": this.onInstall },
        ".hw-app-add__no": { "t-on-click": this.onNoHint },
        ".hw-app-msg__yes": { "t-on-click": this.locked(this.onMessagesOn) },
        ".hw-app-msg__stop": { "t-on-click": this.locked(this.onMessagesOff) },
        _document: { "t-on-hotel-installable": this.showHint },
    };

    setup() {
        this.guest = this.el.dataset.hotelGuest;
        this.keep();
        this.showHint();
        // Not inside the website editor's frame
        if ("serviceWorker" in navigator && window.top === window) {
            navigator.serviceWorker.register("/app-sw.js", { scope: "/" }).catch((error) => console.warn(error));
        }
    }

    async willStart() {
        if (this.guest && "PushManager" in window && "Notification" in window && this.el.querySelector(".hw-app-msg")) {
            const registration = await navigator.serviceWorker?.getRegistration("/");
            const subscription = await registration?.pushManager.getSubscription();
            this.messages = Boolean(subscription) && localStorage.getItem(PUSH_GUEST) === this.guest;
        }
    }

    start() {
        if (this.messages !== undefined) {
            this.showMessages(this.messages);
        }
    }

    keep() {
        const element = this.el.querySelector("[data-hotel-save]");
        if (!this.guest) {
            localStorage.removeItem(SAVED);
        } else if (element) {
            const facts = JSON.parse(element.dataset.hotelSave);
            if (facts) {
                localStorage.setItem(SAVED, JSON.stringify({ ...facts, guest: this.guest, at: Date.now() }));
            } else {
                localStorage.removeItem(SAVED);
            }
        } else if (JSON.parse(localStorage.getItem(SAVED) || "null")?.guest !== this.guest) {
            localStorage.removeItem(SAVED);
        }
    }

    showHint() {
        const box = this.el.querySelector(".hw-app-add");
        if (!box || standalone() || localStorage.getItem(NO_HINT) || !(installPrompt || isIos())) {
            return;
        }
        box.hidden = false;
        box.querySelector(".hw-app-add__prompt").hidden = !installPrompt;
        box.querySelector(".hw-app-add__go").hidden = !installPrompt;
        box.querySelector(".hw-app-add__ios").hidden = Boolean(installPrompt);
    }

    async onInstall() {
        installPrompt.prompt();
        await this.waitFor(installPrompt.userChoice);
        installPrompt = undefined;
        this.el.querySelector(".hw-app-add").hidden = true;
    }

    onNoHint() {
        localStorage.setItem(NO_HINT, "1");
        this.el.querySelector(".hw-app-add").hidden = true;
    }

    showMessages(on, says = "") {
        const box = this.el.querySelector(".hw-app-msg");
        box.hidden = false;
        for (const element of box.querySelectorAll(".hw-app-msg__on, .hw-app-msg__off")) {
            element.hidden = element.classList.contains("hw-app-msg__on") !== on;
        }
        box.querySelector(".hw-app-msg__says").textContent = says;
    }

    async onMessagesOn() {
        if ((await Notification.requestPermission()) !== "granted") {
            return this.showMessages(false, _t("Your phone does not allow messages from this site. You can change that in its settings."));
        }
        try {
            const key = await this.waitFor(rpc("/app/push/key"));
            const { pushManager } = await navigator.serviceWorker.ready;
            await (await pushManager.getSubscription())?.unsubscribe(); // one made with an old key would be refused
            const subscription = await pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: bytes(key) });
            const { endpoint, keys } = subscription.toJSON();
            await this.waitFor(rpc("/app/push/subscribe", { endpoint, keys, vapid_public_key: key }));
            localStorage.setItem(PUSH_GUEST, this.guest);
            this.showMessages(true);
        } catch (error) {
            console.warn(error);
            this.showMessages(false, _t("Messages could not be turned on. Please try again later."));
        }
    }

    async onMessagesOff() {
        await this.forgetMessages();
        this.showMessages(false);
    }

    async forgetMessages() {
        const registration = await navigator.serviceWorker?.getRegistration("/");
        const subscription = await registration?.pushManager?.getSubscription();
        if (subscription) {
            await rpc("/app/push/unsubscribe", { endpoint: subscription.endpoint });
            await subscription.unsubscribe();
        }
        localStorage.removeItem(PUSH_GUEST);
    }

    async onLogout(event) {
        const href = event.target.closest("a").getAttribute("href");
        localStorage.removeItem(SAVED);
        // Without internet the phone still logs out as far as it can
        await Promise.race([this.forgetMessages().catch(() => {}), new Promise((done) => setTimeout(done, 3000))]);
        window.location.assign(href);
    }
}
registry.category("public.interactions").add("hotel_website.app", HotelApp);
