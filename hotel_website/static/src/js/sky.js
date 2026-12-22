import { Interaction } from "@web/public/interaction";
import { registry } from "@web/core/registry";
import { cookie } from "@web/core/browser/cookie";

const PICTURES = "/hotel_website/static/src/img/";
const wait = (ms) => new Promise((done) => setTimeout(done, ms));

/** The same picture under the other sky; the guest journey (img/journey/) runs through the day by itself. */
const twin = (address, sky) =>
    address.replace(new RegExp(`${PICTURES}(day/)?(?!journey/)`, "g"), PICTURES + (sky === "day" ? "day/" : ""));

/**
 * The day and night switch in the header. Colours hang on <html data-sky>, pictures have a twin in img/day/, and the 3D scenes
 * listen to "hotel-sky". The new sky opens as a circle from the switch. A cookie keeps the choice, so the server draws the
 * next page right from the start (website.hotel_sky()).
 */
export class HotelSky extends Interaction {
    static selector = ".hw-sky button";
    dynamicContent = { _root: { "t-on-click": this.onSwitch } };

    async onSwitch() {
        const root = document.documentElement;
        const sky = root.dataset.sky === "day" ? "night" : "day";
        cookie.set("hotel_sky", sky);
        // (a scene that shows both skies turns by itself, see pages.js)
        const pictures = [...document.querySelectorAll(`img[src*="${PICTURES}"]:not(.hw-heaven img), source[srcset*="${PICTURES}"], [style*="${PICTURES}"]`)].map(
            (el) => [el, ["src", "srcset", "style"].find((name) => el.getAttribute(name)?.includes(PICTURES))]
        );
        // Pictures on screen are fetched first, but a slow line does not hold up the switch
        const near = pictures.filter(([el, name]) => name === "src" && el.getBoundingClientRect().top < innerHeight && el.getBoundingClientRect().bottom > 0);
        await this.waitFor(Promise.race([wait(1500), Promise.allSettled(near.map(([el]) => {
            const picture = new Image();
            picture.src = twin(el.currentSrc || el.src, sky);
            return picture.decode();
        }))]));
        const paint = () => {
            root.dataset.sky = sky;
            for (const [el, name] of pictures) {
                el.setAttribute(name, twin(el.getAttribute(name), sky));
            }
            for (const button of document.querySelectorAll(HotelSky.selector)) {
                button.setAttribute("aria-checked", String(sky === "day"));
            }
            document.dispatchEvent(new CustomEvent("hotel-sky", { detail: sky }));
        };
        if (!document.startViewTransition || matchMedia("(prefers-reduced-motion: reduce)").matches) {
            return paint();
        }
        const { left, top, width, height } = this.el.getBoundingClientRect();
        const [x, y] = [left + width / 2, top + height / 2];
        const reach = Math.hypot(Math.max(x, innerWidth - x), Math.max(y, innerHeight - y));
        await this.waitFor(document.startViewTransition(paint).ready.catch(() => {})); // skipped when the tab is hidden: the new sky is simply there
        root.animate(
            { clipPath: [`circle(0 at ${x}px ${y}px)`, `circle(${reach}px at ${x}px ${y}px)`] },
            { duration: 1100, easing: "cubic-bezier(.5, 0, .2, 1)", pseudoElement: "::view-transition-new(root)" }
        );
    }
}
registry.category("public.interactions").add("hotel_website.sky", HotelSky);
