// Draws the sky ribbons of a website page at once: a plain module, because the page's script bundle arrives much later. The
// interaction in static/src/js/booking.js then changes them through `element.ribbon.update(story)`.
const version = import.meta.url.match(/\/3d\/(\d+)\//)[1]; // changes with the file, so browsers never keep an old one
const { skyRibbon, skyColours } = await import(`/hotel_base/static/src/stay/sky_ribbon.js?v=${version}`);

for (const el of document.querySelectorAll(".hw-ribbon:not(.o_sky)")) {
    const height = +el.dataset.height, top = +el.dataset.top, stage = el.closest(".hw-stage");
    let story = JSON.parse(el.dataset.story);
    /** Beside the ribbon hangs the lantern: the sky at the edge of the ribbon goes on behind it, also when a long stay is moved sideways.
     *  How much stays in view follows from the pins. */
    const paint = () => {
        if (!stage) {
            return;
        }
        const [high, middle, low] = skyColours(story, ribbon.timeAt(el.getBoundingClientRect().right));
        const horizon = top + height * 0.74, sky = top + height, sea = `color-mix(in srgb, ${low}, #0a2a6b 42%)`;
        stage.style.setProperty("--sky-end", `linear-gradient(${high} ${top}px, ${middle} ${top + height * 0.4}px, ${low} ${horizon}px, ${sea} ${horizon}px ${sky}px, #0b1036 ${sky}px)`);
        const pins = el.querySelector(".o_sky_moments").offsetHeight;
        document.documentElement.style.setProperty("--hw-stuck", `${pins + 34}px`);
    };
    const ribbon = skyRibbon(el, story, { height, top, dayWidth: 200 }); // a day is as wide as a pin, so they stay on one line
    el.ribbon = { update(next) { ribbon.update((story = next)); paint(); } };
    new ResizeObserver(paint).observe(el);
    if (stage) {
        el.addEventListener("scroll", paint, { capture: true, passive: true });
        new IntersectionObserver(([entry]) => stage.classList.toggle("is-stuck", entry.intersectionRatio < 0.6), { threshold: 0.6 }).observe(stage);
    }
}
